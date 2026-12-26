"""Static contracts for the production catalog deployment boundary."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_auth_preflight_fails_closed() -> None:
    path = ROOT / "tools/ci/check_catalog_auth_env.py"
    spec = importlib.util.spec_from_file_location("check_catalog_auth_env", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.validate("", "")
    assert module.validate("local-open", "a" * 64)
    assert module.validate("required", "replace-me")
    assert module.validate("required", "short")
    assert module.validate("required", "a" * 64) is None
    assert module.validate("required", f"{'a' * 64},{'b' * 64}") is None


def test_caddy_only_proxies_catalog_read_contract() -> None:
    config = (ROOT / "tools/ci/Caddyfile").read_text(encoding="utf-8")
    assert "/catalog/api/catalog-snapshot" in config
    assert "/catalog/api/catalog-v2/manifest" in config
    assert "/catalog/api/catalog-v2/chunks/*" in config
    assert "/catalog/api/catalog-v3/manifest" in config
    assert "/catalog/api/catalog-v3/parts/*" in config
    assert "uri strip_prefix /catalog" in config
    assert "reverse_proxy 127.0.0.1:8472" in config
    assert "header_up Host 127.0.0.1:8472" in config
    assert "/catalog/api/*" not in config


def test_docker_gateway_marks_app_reads_and_drops_control_credentials() -> None:
    config = (ROOT / "deploy/docker/Caddyfile").read_text(encoding="utf-8")
    # AUD-39: o cliente de fora só lê o v3 se as duas rotas passarem.
    assert "/catalog/api/catalog-v3/manifest" in config
    assert "/catalog/api/catalog-v3/parts/*" in config
    start = config.index("@app_read {")
    block = config[start : config.index("handle /healthz", start)]
    assert "path /catalog/api/vod/* /catalog/api/stats /catalog/api/guide" in block
    for route in ("categories", "channel-groups", "category-brands"):
        assert f"/catalog/api/{route}" in block
    # Caminho exato, não curinga: o que vier depois de channel-groups/ não sai.
    assert "/catalog/api/channel-groups/lookup" in block.split()
    assert "/catalog/api/channel-groups/*" not in config
    assert "method GET" in block
    assert "header_up X-StreamWorks-Gateway 1" in block
    for removed in ("-Cookie", "-X-IPTV-Control-Token", "-Origin"):
        assert f"header_up {removed}" in block
    # Nunca um curinga que exponha o resto da API (operações, devices).
    assert "/catalog/api/*" not in config


def test_control_room_service_is_loopback_and_auth_gated() -> None:
    unit = (ROOT / "tools/ci/streamworks-control-room.service").read_text(
        encoding="utf-8"
    )
    assert "EnvironmentFile=/opt/streamworks/.env" in unit
    assert "ExecStartPre=" in unit and "check_catalog_auth_env.py" in unit
    assert "--host 127.0.0.1 --port 8472" in unit
    assert "--host 0.0.0.0" not in unit
