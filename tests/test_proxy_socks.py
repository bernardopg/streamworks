"""Regressões para a lógica de proxy HTTP/SOCKS/Tor e proteção de DNS.

Cobre:
- normalização anti-DNS-leak (socks5:// → socks5h://, socks4:// → socks4a://);
- detecção de proxy SOCKS e parsing de host/porta;
- isenção de loopback/rede privada/NO_PROXY;
- desligamento automático do probe ffmpeg sob SOCKS (anti-vazamento de IP) e
  override explícito via IPTV_ACTIVE_PROBE.
"""

from __future__ import annotations

import importlib
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import iptv_pipeline  # noqa: E402

_PROXY_VARS = (
    "ALL_PROXY",
    "all_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "HTTPS_PROXY",
    "https_proxy",
    "NO_PROXY",
    "no_proxy",
    "IPTV_ACTIVE_PROBE",
    "IPTV_HTTP_PREFLIGHT_TIMEOUT",
)


def _reload_with_env(monkeypatch, **env):
    """Recarrega o módulo com um ambiente de proxy controlado.

    As globais de proxy (_ALL_PROXY, DEFAULT_ACTIVE_PROBE, ...) são resolvidas em
    tempo de import, então a cobertura exige reimportar o módulo. Restauramos o
    módulo original no teardown do monkeypatch.
    """
    torsocks = env.pop("_torsocks", None)
    # O reload com SOCKS no ambiente troca socket.create_connection global;
    # o monkeypatch devolve o original no teardown para não vazar o patch
    # (e o proxy 127.0.0.1:9050) para os testes seguintes.
    monkeypatch.setattr(socket, "create_connection", socket.create_connection)
    for var in _PROXY_VARS:
        monkeypatch.delenv(var, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    if torsocks is not None:
        import shutil

        real_which = shutil.which

        def fake_which(name):
            if name == "torsocks":
                return "/usr/bin/torsocks" if torsocks else None
            return real_which(name)

        monkeypatch.setattr(shutil, "which", fake_which)
    return importlib.reload(iptv_pipeline)


def _restore(module_backup) -> None:
    importlib.reload(module_backup)


# --------------------------------------------------------------------------- #
# _harden_socks_dns — normalização anti-DNS-leak
# --------------------------------------------------------------------------- #


def test_socks5_rewritten_to_socks5h(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, ALL_PROXY="socks5://127.0.0.1:9050")
    try:
        assert mod._ALL_PROXY == "socks5h://127.0.0.1:9050"
    finally:
        _restore(iptv_pipeline)


def test_socks4_rewritten_to_socks4a(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, all_proxy="socks4://127.0.0.1:9050")
    try:
        assert mod._ALL_PROXY == "socks4a://127.0.0.1:9050"
    finally:
        _restore(iptv_pipeline)


def test_socks5h_left_untouched(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, ALL_PROXY="socks5h://10.0.0.1:1080")
    try:
        assert mod._ALL_PROXY == "socks5h://10.0.0.1:1080"
    finally:
        _restore(iptv_pipeline)


def test_http_proxy_scheme_not_rewritten(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, HTTP_PROXY="http://proxy.lan:3128")
    try:
        assert mod._HTTP_PROXY == "http://proxy.lan:3128"
    finally:
        _restore(iptv_pipeline)


# --------------------------------------------------------------------------- #
# is_socks_proxy_configured + _socks_settings
# --------------------------------------------------------------------------- #


def test_socks_detected_and_parsed(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, ALL_PROXY="socks5h://127.0.0.1:9050")
    try:
        assert mod.is_socks_proxy_configured() is True
        assert mod._socks_settings() == (5, "127.0.0.1", 9050)
    finally:
        _restore(iptv_pipeline)


def test_socks4_type_parsed(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, ALL_PROXY="socks4a://198.51.100.9:1080")
    try:
        ptype, host, port = mod._socks_settings()
        assert (ptype, host, port) == (4, "198.51.100.9", 1080)
    finally:
        _restore(iptv_pipeline)


def test_no_socks_when_only_http_proxy(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, HTTP_PROXY="http://proxy.lan:3128")
    try:
        assert mod.is_socks_proxy_configured() is False
        assert mod._socks_settings() is None
    finally:
        _restore(iptv_pipeline)


# --------------------------------------------------------------------------- #
# _is_no_proxy_host — isenção de loopback / privado / NO_PROXY
# --------------------------------------------------------------------------- #


def test_loopback_and_private_are_bypassed(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, ALL_PROXY="socks5h://127.0.0.1:9050")
    try:
        assert mod._is_no_proxy_host("127.0.0.1") is True
        assert mod._is_no_proxy_host("localhost") is True
        assert mod._is_no_proxy_host("::1") is True
        assert mod._is_no_proxy_host("192.168.1.10") is True
        assert mod._is_no_proxy_host("10.0.0.5") is True
        assert mod._is_no_proxy_host("") is True
    finally:
        _restore(iptv_pipeline)


def test_public_host_not_bypassed(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, ALL_PROXY="socks5h://127.0.0.1:9050")
    try:
        assert mod._is_no_proxy_host("example.com") is False
        assert mod._is_no_proxy_host("1.2.3.4") is False
    finally:
        _restore(iptv_pipeline)


def test_no_proxy_suffix_match(monkeypatch) -> None:
    mod = _reload_with_env(
        monkeypatch,
        ALL_PROXY="socks5h://127.0.0.1:9050",
        NO_PROXY="corp.example",
    )
    try:
        assert mod._is_no_proxy_host("corp.example") is True
        assert mod._is_no_proxy_host("api.corp.example") is True
        assert mod._is_no_proxy_host("corp.example.evil.com") is False
    finally:
        _restore(iptv_pipeline)


# --------------------------------------------------------------------------- #
# DEFAULT_ACTIVE_PROBE — anti-vazamento de IP via ffmpeg
# --------------------------------------------------------------------------- #


def test_active_probe_disabled_under_socks_without_torsocks(monkeypatch) -> None:
    # sob SOCKS e SEM torsocks: probe desligado (ffmpeg vazaria o IP real)
    mod = _reload_with_env(
        monkeypatch, ALL_PROXY="socks5h://127.0.0.1:9050", _torsocks=False
    )
    try:
        assert mod.USE_TORSOCKS_FOR_FFMPEG is False
        assert mod.DEFAULT_ACTIVE_PROBE is False
    finally:
        _restore(iptv_pipeline)


def test_active_probe_enabled_under_socks_with_torsocks(monkeypatch) -> None:
    # sob SOCKS e COM torsocks: probe permanece ativo (tunelado, sem vazar)
    mod = _reload_with_env(
        monkeypatch, ALL_PROXY="socks5h://127.0.0.1:9050", _torsocks=True
    )
    try:
        assert mod.USE_TORSOCKS_FOR_FFMPEG is True
        assert mod.DEFAULT_ACTIVE_PROBE is True
    finally:
        _restore(iptv_pipeline)


def test_active_probe_enabled_without_proxy(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch)
    try:
        assert mod.DEFAULT_ACTIVE_PROBE is True
    finally:
        _restore(iptv_pipeline)


def test_active_probe_override_forces_on_under_socks(monkeypatch) -> None:
    mod = _reload_with_env(
        monkeypatch,
        ALL_PROXY="socks5h://127.0.0.1:9050",
        IPTV_ACTIVE_PROBE="1",
    )
    try:
        assert mod.DEFAULT_ACTIVE_PROBE is True
    finally:
        _restore(iptv_pipeline)


def test_active_probe_override_forces_off_without_proxy(monkeypatch) -> None:
    mod = _reload_with_env(monkeypatch, IPTV_ACTIVE_PROBE="0")
    try:
        assert mod.DEFAULT_ACTIVE_PROBE is False
    finally:
        _restore(iptv_pipeline)


# --------------------------------------------------------------------------- #
# _install_socks_patch sob importlib.reload
# --------------------------------------------------------------------------- #


def test_reload_under_socks_keeps_true_original_connection(monkeypatch) -> None:
    """Reimportar com SOCKS não pode tratar o patch anterior como original.

    Antes, o segundo reload recapturava o closure patchado em
    _ORIG_CREATE_CONNECTION; como o closure lê esse global, conexões de
    loopback recursavam até RecursionError (visto com PySocks instalado).
    """
    original = socket.create_connection
    fake_socks = type(sys)("socks")
    fake_socks.SOCKS5 = 5
    fake_socks.SOCKS4 = 4
    fake_socks.socksocket = object
    monkeypatch.setitem(sys.modules, "socks", fake_socks)
    try:
        _reload_with_env(monkeypatch, ALL_PROXY="socks5h://127.0.0.1:9050")
        first_patch = socket.create_connection
        assert first_patch is not original
        mod = importlib.reload(iptv_pipeline)
        assert mod._ORIG_CREATE_CONNECTION is original
        assert socket.create_connection._streamworks_original is original
    finally:
        _restore(iptv_pipeline)
