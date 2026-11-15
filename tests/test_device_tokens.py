"""HUB-F5-ANDROID: credencial por aparelho para catálogo e preferências."""

from __future__ import annotations

import argparse
import json
import os
import stat
from http import HTTPStatus
from pathlib import Path

import control_room_server as crs
import device_tokens
import iptv_ops
import pytest
from test_control_room_http_contracts import request, server_for


def payload(data: bytes) -> dict:
    return json.loads(data.decode("utf-8"))


def test_create_stores_only_hash_and_lists_without_secret(tmp_path: Path) -> None:
    device, token = device_tokens.create(tmp_path, "  TV   da sala ")

    assert token.startswith("swd_") and len(token) > 40
    assert device["label"] == "TV da sala"
    assert device["scopes"] == ["catalog", "preferences"]
    raw = device_tokens.path_for(tmp_path).read_text(encoding="utf-8")
    assert token not in raw
    assert stat.S_IMODE(os.stat(device_tokens.path_for(tmp_path)).st_mode) == 0o600
    listed = device_tokens.list_devices(tmp_path)
    assert listed == [device]
    assert "token_sha256" not in json.dumps(listed)


@pytest.mark.parametrize(
    ("label", "scopes", "message"),
    [
        ("", ("catalog",), "nome"),
        ("x" * 65, ("catalog",), "nome"),
        ("tv<script>", ("catalog",), "nome"),
        ("tv", (), "escopos"),
        ("tv", ("admin",), "escopos"),
    ],
)
def test_create_rejects_invalid_input(tmp_path: Path, label, scopes, message) -> None:
    with pytest.raises(device_tokens.DeviceTokenError, match=message):
        device_tokens.create(tmp_path, label, scopes)


def test_create_enforces_active_device_limit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(device_tokens, "MAX_DEVICES", 1)
    first, _ = device_tokens.create(tmp_path, "a")
    with pytest.raises(device_tokens.DeviceTokenError, match="limite"):
        device_tokens.create(tmp_path, "b")
    assert device_tokens.revoke(tmp_path, first["id"]) is True
    device_tokens.create(tmp_path, "b")


def test_verify_checks_scope_revocation_and_format(tmp_path: Path) -> None:
    assert device_tokens.verify(tmp_path, "swd_x", "catalog") is None  # sem arquivo
    catalog_only, token = device_tokens.create(tmp_path, "leitor", ("catalog",))
    assert device_tokens.verify(tmp_path, token, "catalog") == catalog_only["id"]
    assert device_tokens.verify(tmp_path, token, "preferences") is None
    assert device_tokens.verify(tmp_path, token, "admin") is None
    assert device_tokens.verify(tmp_path, "outro-formato", "catalog") is None
    assert device_tokens.verify(tmp_path, "swd_" + "x" * 600, "catalog") is None
    assert device_tokens.verify(tmp_path, "swd_errado", "catalog") is None
    assert device_tokens.revoke(tmp_path, catalog_only["id"]) is True
    assert device_tokens.revoke(tmp_path, catalog_only["id"]) is False
    assert device_tokens.revoke(tmp_path, "abcdef123456") is False
    assert device_tokens.verify(tmp_path, token, "catalog") is None
    with pytest.raises(device_tokens.DeviceTokenError):
        device_tokens.revoke(tmp_path, "../x")


def test_verify_updates_last_used_at_most_hourly(tmp_path: Path, monkeypatch) -> None:
    clock = [1_000_000]
    monkeypatch.setattr(device_tokens, "_now", lambda: clock[0])
    device, token = device_tokens.create(tmp_path, "tv")
    device_tokens.verify(tmp_path, token, "catalog")
    assert device_tokens.list_devices(tmp_path)[0]["last_used_at"] == 1_000_000
    clock[0] += 60
    device_tokens.verify(tmp_path, token, "catalog")
    assert device_tokens.list_devices(tmp_path)[0]["last_used_at"] == 1_000_000
    clock[0] += 3600
    device_tokens.verify(tmp_path, token, "catalog")
    assert device_tokens.list_devices(tmp_path)[0]["last_used_at"] == 1_003_660
    assert device["id"]


def test_touch_failure_does_not_deny_valid_token(tmp_path: Path, monkeypatch) -> None:
    _device, token = device_tokens.create(tmp_path, "tv")

    def broken(*_args, **_kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(device_tokens, "_write", broken)
    assert device_tokens.verify(tmp_path, token, "catalog") is not None


def test_corrupted_store_is_treated_as_empty(tmp_path: Path) -> None:
    path = device_tokens.path_for(tmp_path)
    path.write_text("[]", encoding="utf-8")
    assert device_tokens.list_devices(tmp_path) == []
    path.write_text('{"devices": "x"}', encoding="utf-8")
    assert device_tokens.list_devices(tmp_path) == []
    path.write_text('{"devices": [1, {"id": "a"}]}', encoding="utf-8")
    assert [row["id"] for row in device_tokens.list_devices(tmp_path)] == ["a"]


def test_write_failure_cleans_temporary(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        device_tokens.json,
        "dump",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("disco cheio")),
    )
    with pytest.raises(OSError):
        device_tokens.create(tmp_path, "tv")
    assert not [
        p
        for p in tmp_path.iterdir()
        if p.name.startswith(".device-tokens.") and not p.name.endswith(".lock")
    ]


def test_bearer_from_header() -> None:
    assert device_tokens.bearer_from_header("Bearer  swd_x ") == "swd_x"
    assert device_tokens.bearer_from_header("Basic abc") == ""
    assert device_tokens.bearer_from_header("") == ""


def test_device_token_grants_preferences_but_not_control(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    _device, token = device_tokens.create(tmp_path, "android")
    _reader, reader = device_tokens.create(tmp_path, "leitor", ("catalog",))
    document = {"updated_at": 7, "favorites": [{"key": "globo"}]}
    with server_for() as (port, _store):
        status, _, data = request(
            port, "POST", "/api/preferences", {"preferences": document}, bearer=token
        )
        assert status == 200 and payload(data)["saved"] is True
        status, headers, data = request(port, "GET", "/api/preferences", bearer=token)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert payload(data)["preferences"]["favorites"] == [{"key": "globo"}]
        # Escopo só de catálogo, token revogado ou ausente: 401.
        assert request(port, "GET", "/api/preferences", bearer=reader)[0] == 401
        assert request(port, "GET", "/api/preferences", bearer="swd_x")[0] == 401
        # O bearer do aparelho não autoriza nenhuma outra mutação.
        assert request(port, "POST", "/api/stop", {}, bearer=token)[0] == 401
        assert request(port, "GET", "/api/devices", bearer=token)[0] == 401
        assert (
            request(port, "POST", "/api/devices", {"label": "x"}, bearer=token)[0]
            == 401
        )


def test_device_management_endpoints_require_control(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    with server_for() as (port, _store):
        status, headers, data = request(
            port, "POST", "/api/devices", {"label": "Pixel"}, token=True
        )
        created = payload(data)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert created["token"].startswith("swd_")
        device_id = created["device"]["id"]

        status, _, data = request(port, "GET", "/api/devices", token=True)
        listed = payload(data)["devices"]
        assert status == 200 and [row["id"] for row in listed] == [device_id]
        assert created["token"] not in data.decode()

        status, _, data = request(
            port, "POST", "/api/devices", {"label": "", "scopes": ["x"]}, token=True
        )
        assert status == 400
        status, _, _ = request(
            port,
            "POST",
            "/api/devices",
            {"label": "só catálogo", "scopes": ["catalog"]},
            token=True,
        )
        assert status == 200

        assert (
            request(port, "POST", "/api/devices/revoke", {"id": device_id}, token=True)[
                0
            ]
            == 200
        )
        assert (
            request(port, "POST", "/api/devices/revoke", {"id": device_id}, token=True)[
                0
            ]
            == HTTPStatus.NOT_FOUND
        )
        assert (
            request(port, "POST", "/api/devices/revoke", {"id": "../x"}, token=True)[0]
            == HTTPStatus.BAD_REQUEST
        )
        assert request(port, "GET", "/api/devices")[0] == 401


def test_catalog_read_accepts_device_token_in_required_mode(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ())
    with server_for() as (port, _store):
        # Sem tokens globais nem aparelhos: configuração inválida, falha fechado.
        assert request(port, "GET", "/api/catalog-v2/manifest")[0] == 503
        _device, token = device_tokens.create(tmp_path, "tv", ("catalog",))
        _prefs, prefs_only = device_tokens.create(tmp_path, "p", ("preferences",))
        assert request(port, "GET", "/api/catalog-v2/manifest")[0] == 401
        assert (
            request(port, "GET", "/api/catalog-v2/manifest", bearer=prefs_only)[0]
            == 401
        )
        status, _, data = request(port, "GET", "/api/catalog-v2/manifest", bearer=token)
        # Passou da autenticação: o 503 restante é "sem snapshot publicado".
        assert status != 401
        assert b"credencial" not in data and b"mal configurada" not in data


def test_verify_survives_unreadable_store(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        crs.device_tokens,
        "verify",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("io")),
    )

    class Handler:
        headers = {crs.CATALOG_TOKEN_HEADER: "Bearer swd_x"}

    assert crs._device_authorized(Handler(), "preferences") is False


def test_device_token_command(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(iptv_ops, "DATA_DIR", tmp_path)
    created = iptv_ops._cmd_device_token(
        argparse.Namespace(action="create", label="TV", scope=None, id=None)
    )
    assert created["token"].startswith("swd_")
    listed = iptv_ops._cmd_device_token(
        argparse.Namespace(action="list", label=None, scope=None, id=None)
    )
    assert listed["devices"][0]["label"] == "TV"
    revoked = iptv_ops._cmd_device_token(
        argparse.Namespace(
            action="revoke", label=None, scope=None, id=created["device"]["id"]
        )
    )
    assert revoked["revoked"] is True


def test_touch_ignores_device_removed_meanwhile(tmp_path: Path) -> None:
    device_tokens.create(tmp_path, "tv")
    before = device_tokens.path_for(tmp_path).read_text(encoding="utf-8")
    device_tokens._touch(device_tokens.path_for(tmp_path), "000000000000")
    assert device_tokens.path_for(tmp_path).read_text(encoding="utf-8") == before
