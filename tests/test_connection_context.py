"""Testes do diagnóstico best-effort de conexão dos runners."""

from __future__ import annotations

import importlib.util
from pathlib import Path


MODULE_PATH = Path(__file__).parents[1] / "tools" / "ci" / "connection_context.py"
SPEC = importlib.util.spec_from_file_location("connection_context", MODULE_PATH)
assert SPEC and SPEC.loader
connection_context = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(connection_context)


def test_proxy_info_removes_credentials_path_and_query(monkeypatch) -> None:
    monkeypatch.setenv(
        "HTTPS_PROXY",
        "https://user:secret@proxy.example:8443/private?token=hidden",
    )

    info = connection_context._proxy_info()

    assert info["https_proxy"] == "https://proxy.example:8443"
    assert "secret" not in info["https_proxy"]
    assert "hidden" not in info["https_proxy"]


def test_proxy_info_formats_ipv6_authority(monkeypatch) -> None:
    monkeypatch.setenv("ALL_PROXY", "socks5://user:secret@[2001:db8::1]:9050/path")
    monkeypatch.setattr(connection_context, "_run", lambda *_args, **_kwargs: "")

    info = connection_context._proxy_info()

    assert info["all_proxy"] == "socks5://[2001:db8::1]:9050"


def test_egress_info_retries_non_json_answer(monkeypatch) -> None:
    answers = iter(["<html>busy</html>", '{"ip": "1.2.3.4", "mullvad_exit_ip": true}'])
    monkeypatch.setattr(connection_context, "_run", lambda *_a, **_k: next(answers))
    monkeypatch.setattr(connection_context.time, "sleep", lambda _s: None)

    info = connection_context._egress_info()

    assert info["mullvad_exit_ip"] is True
    assert info["ip"] == "1.2.3.4"
