"""Rede de loopback e documentos sintéticos, sem resolução externa."""

import io
import json
import socket
from functools import partial

import addon_contract as contract
import addon_fetch
import addon_hub
import control_room_server as crs
import pytest
from addon_registry import AddonRegistry
from support.addon_server import MANIFEST, addon_server
from test_control_room_http_contracts import request, server_for


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",
        "127.0.0.1",
        "169.254.1.1",
        "100.64.0.0",
        "100.127.255.255",
        "::1",
        "fd00::1",
        "fe80::1",
        "::ffff:100.64.0.1",
        "::ffff:127.0.0.1",
    ],
)
def test_rejects_mixed_dns(address):
    def resolve(host, port):
        return ["11.0.0.1", address]

    url = "https://addon.invalid/"
    with pytest.raises(addon_fetch.AddonFetchError, match="blocked"):
        addon_fetch.checked_address(url, allowed=frozenset(), resolver=resolve)
    assert not addon_fetch.stream_url_allowed(
        url, allowed=frozenset(), resolver=resolve
    )


def test_connection_uses_checked_ip(monkeypatch):
    calls = []
    connect = socket.create_connection

    def resolve(host, port):
        calls.append(host)
        return ["11.0.0.1" if len(calls) == 1 else "127.0.0.1"]

    def local(address, timeout):
        assert address == ("11.0.0.1", 80)
        return connect(("127.0.0.1", port), timeout)

    with addon_server() as (base, paths):
        port = int(base.rsplit(":", 1)[1])
        monkeypatch.setattr(socket, "create_connection", local)
        out = io.BytesIO()
        addon_fetch.download(
            "http://addon.invalid/ok/manifest.json",
            out,
            limit=4096,
            timeout=2,
            resolver=resolve,
            allowed=frozenset(),
        )
        assert calls == ["addon.invalid"]
        assert json.loads(out.getvalue()) == MANIFEST
        assert paths == ["/ok/manifest.json"]


@pytest.mark.parametrize(
    ("mode", "error"),
    [
        ("slow", "timeout"),
        ("large", "too_large"),
        ("unknown-size", "too_large"),
        ("redirect", "blocked"),
        ("malformed", "blocked"),
    ],
)
def test_fetch_limits(mode, error):
    def resolve(host, port):
        assert host in {"127.0.0.1", "internal.invalid"}
        return ["127.0.0.1"]

    with addon_server() as (base, paths):
        with pytest.raises(addon_fetch.AddonFetchError, match=error):
            addon_fetch.fetch(
                f"{base}/{mode}/manifest.json",
                limit=contract.MANIFEST_MAX_BYTES,
                timeout=0.1 if mode == "slow" else 2,
                allowed=frozenset({"127.0.0.1"}),
                resolver=resolve,
            )
        assert paths == [f"/{mode}/manifest.json"]


def test_control_room_recovers_after_bad_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr("addon_registry.MANIFEST_TIMEOUT_SECONDS", 0.4)
    fetch = partial(
        addon_fetch.fetch,
        allowed=frozenset({"127.0.0.1"}),
        resolver=lambda *_: ["127.0.0.1"],
    )
    hub = addon_hub.AddonHub(AddonRegistry(tmp_path, fetch=fetch), fetch=fetch)
    monkeypatch.setattr(crs, "_ADDON_HUB", (crs.DATA_DIR, hub))
    try:
        with addon_server() as (base, _), server_for() as (port, _store):
            for mode in (
                "invalid",
                "large",
                "deep",
                "malformed",
                "redirect",
                "slow",
                "ok",
            ):
                status, _, raw = request(
                    port, "POST", "/api/addons", {"url": f"{base}/{mode}"}, token=True
                )
                assert json.loads(raw)["ok"] is (mode == "ok")
                assert status == (200 if mode == "ok" else 400), (mode, status, raw)
                assert request(port, "GET", "/api/addons")[0] == 200
    finally:
        hub.close()
