from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import control_room_server as crs
import runtime_settings as rs
from test_control_room_http_contracts import payload, request, server_for

ROOT = Path(__file__).resolve().parents[1]


def test_validate_normalizes_types_and_rejects_unknown_or_out_of_range() -> None:
    clean, errors = rs.validate(
        {
            "IPTV_PRESET_WORKERS": "48",
            "IPTV_ACTIVE_FIRST_PASS_TIMEOUT": 10,
            "IPTV_LOGO_SCAN": False,
            "IPTV_HOST_CIRCUIT_BREAKER": "on",
            "IPTV_FULL_GATE_MODE": "audit",
            "IPTV_HTTP_MAX_CONNECTIONS": "",
            "IPTV_FFMPEG_THREADS": None,
        }
    )
    assert clean == {
        "IPTV_PRESET_WORKERS": "48",
        "IPTV_ACTIVE_FIRST_PASS_TIMEOUT": "10.0",
        "IPTV_LOGO_SCAN": "0",
        "IPTV_HOST_CIRCUIT_BREAKER": "1",
        "IPTV_FULL_GATE_MODE": "audit",
    }
    assert errors == {}

    _, errors = rs.validate(
        {
            "TELEGRAM_BOT_TOKEN": "x",
            "IPTV_PRESET_WORKERS": 999,
            "IPTV_FFMPEG_THREADS": 0,
            "IPTV_LOGO_CONCURRENCY": 2.5,
            "IPTV_LOGO_SCAN": "talvez",
            "IPTV_FULL_GATE_MODE": "off",
            "IPTV_SOURCE_FAILURE_STREAK": True,
            "IPTV_CACHE_REVALIDATE_SAMPLE_PCT": "abc",
        }
    )
    assert set(errors) == {
        "TELEGRAM_BOT_TOKEN",
        "IPTV_PRESET_WORKERS",
        "IPTV_FFMPEG_THREADS",
        "IPTV_LOGO_CONCURRENCY",
        "IPTV_LOGO_SCAN",
        "IPTV_FULL_GATE_MODE",
        "IPTV_SOURCE_FAILURE_STREAK",
        "IPTV_CACHE_REVALIDATE_SAMPLE_PCT",
    }
    assert rs.validate([1]) == ({}, {"_": "esperado objeto chave→valor"})


def test_save_load_and_shell_export_round_trip(tmp_path: Path) -> None:
    assert rs.load(tmp_path) == {}
    bad = rs.save(tmp_path, {"IPTV_PRESET_WORKERS": 0})
    assert bad["ok"] is False and "IPTV_PRESET_WORKERS" in bad["error"]
    assert not rs.settings_path(tmp_path).exists()

    saved = rs.save(
        tmp_path, {"IPTV_PRESET_WORKERS": 32, "STREAMWORKS_PIPELINE_PRESET": "fast"}
    )
    assert saved == {
        "ok": True,
        "env": {"IPTV_PRESET_WORKERS": "32", "STREAMWORKS_PIPELINE_PRESET": "fast"},
    }
    assert rs.load(tmp_path) == saved["env"]
    exports = rs.shell_exports(tmp_path)
    assert "export IPTV_PRESET_WORKERS=32\n" in exports

    # Um valor adulterado à mão é descartado na leitura; o resto continua valendo.
    rs.settings_path(tmp_path).write_text(
        json.dumps(
            {"env": {"IPTV_PRESET_WORKERS": "1; rm -rf /", "IPTV_LOGO_SCAN": "1"}}
        )
    )
    assert rs.load(tmp_path) == {"IPTV_LOGO_SCAN": "1"}
    rs.settings_path(tmp_path).write_text("{corrompido")
    assert rs.load(tmp_path) == {}


def test_payload_exposes_schema_saved_values_and_env_base(tmp_path: Path) -> None:
    rs.save(tmp_path, {"IPTV_LOGO_SCAN": True})
    data = rs.payload(tmp_path, {"IPTV_LOGO_SCAN": "0", "TELEGRAM_BOT_TOKEN": "s"})
    assert data["values"] == {"IPTV_LOGO_SCAN": "1"}
    assert data["base"] == {"IPTV_LOGO_SCAN": "0"}
    keys = {item["key"] for item in data["settings"]}
    assert "TELEGRAM_BOT_TOKEN" not in keys and "IPTV_PRESET_WORKERS" in keys


def test_cli_export_is_sourceable_by_bash(tmp_path: Path) -> None:
    rs.save(tmp_path, {"IPTV_FULL_GATE_MODE": "audit"})
    script = ROOT / "src" / "runtime_settings.py"
    out = subprocess.run(
        [
            "bash",
            "-c",
            f'eval "$({sys.executable} {script} --export {tmp_path})"; '
            'echo "$IPTV_FULL_GATE_MODE"',
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == "audit"
    assert rs.main(["--bad"]) == 2


def test_runtime_settings_http_endpoints(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    with server_for() as (port, _store):
        got = payload(request(port, "GET", "/api/runtime-settings")[2])
        assert got["ok"] is True and got["values"] == {}
        status, _, body = request(
            port, "POST", "/api/runtime-settings", {"env": {"IPTV_LOGO_SCAN": "1"}}
        )
        assert status == 401  # mutação exige token de controle
        saved = payload(
            request(
                port,
                "POST",
                "/api/runtime-settings",
                {"env": {"IPTV_LOGO_SCAN": "1"}},
                token=True,
            )[2]
        )
        assert saved["env"] == {"IPTV_LOGO_SCAN": "1"}
        status, _, body = request(
            port,
            "POST",
            "/api/runtime-settings",
            {"env": {"IPTV_LOGO_SCAN": "x"}},
            token=True,
        )
        assert status == 400 and "IPTV_LOGO_SCAN" in payload(body)["errors"]
    assert rs.load(tmp_path) == {"IPTV_LOGO_SCAN": "1"}


def test_runtime_generation_and_compose(tmp_path, monkeypatch):
    key = "IPTV_LOG_REQUESTS"
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    monkeypatch.setenv(key, "0")
    assert not crs._log_requests_enabled()
    with server_for() as (port, _):
        assert (
            payload(request(port, "GET", "/api/runtime-settings")[2])["version"] == ""
        )
        saved = payload(
            request(
                port, "POST", "/api/runtime-settings", {"env": {key: "1"}}, token=True
            )[2]
        )
        assert crs._log_requests_enabled()
        first = rs.shell_exports(tmp_path)
        assert saved["env"] == {key: "1"}
        version = rs.payload(tmp_path, {})["version"]
        assert version and version in first and f"export {key}=1" in first
        rs.save(tmp_path, {key: "0"})
        info = payload(request(port, "GET", "/api/runtime-settings")[2])
        assert info["version"] != info["run_version"] == version
        assert info["updated_at"] and not crs._log_requests_enabled()
        assert f"export {key}=0" in rs.shell_exports(tmp_path)
        audit = payload(
            request(port, "GET", "/api/config-items?kind=runtime-settings&audit=1")[2]
        )
        assert audit["changes"][0]["id"] == key


def test_private_config(tmp_path, monkeypatch, caplog, capsys):
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(crs, "DASHBOARD_FILE", tmp_path / "index.html")
    crs.DASHBOARD_FILE.write_text("<html>teste</html>")
    key = "TMDB_API_TOKEN"
    monkeypatch.setenv(key, "synthetic-env-value")
    monkeypatch.setenv("IPTV_LOG_REQUESTS", "1")
    for name in crs.secret_store.SECRETS:
        if name != key:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STREAMWORKS_PUBLIC_BASE_URL", "https://gateway.example")
    monkeypatch.setenv("PLAYLIST_TOKEN", "synthetic-playlist-base")
    values = ["synthetic-env-value", "synthetic-playlist-base"]
    responses = []
    with server_for() as (port, _):

        def call(method, path, data=None, expected=200):
            status, headers, body = request(port, method, path, data, token=True)
            responses.append(repr((headers, body)))
            assert status == expected
            if path == "/api/playlists":
                # Exceção de propósito: "Copiar link" leva o endereço do
                # gateway, com o token do ambiente e nunca o da interface.
                responses[-1] = responses[-1].replace("/p/synthetic-playlist-base/", "")
            return payload(body) if path != "/" else body

        assert request(port, "POST", "/api/secrets", {})[0] == 401
        call("POST", "/api/secrets", {}, 400)
        call("POST", "/api/secrets", {"action": "set", "key": key, "value": " "}, 400)
        call(
            "POST",
            "/api/secrets",
            {"action": "revoke", "key": "IPTV_CONTROL_TOKEN"},
            400,
        )
        assert (
            call("POST", "/api/secrets", {"action": "revoke", "key": key})["secret"][
                "source"
            ]
            == "env"
        )
        for row in call("GET", "/api/secrets")["secrets"]:
            name = row["key"]
            value = f"synthetic-private-{name}"
            values.append(value)
            saved = call(
                "POST", "/api/secrets", {"action": "set", "key": name, "value": value}
            )["secret"]
            assert saved["defined"] and saved["source"] == "ui" and saved["updated_at"]
            call("GET", "/api/secrets")
            call("GET", "/api/runtime-settings")
            call("GET", "/api/playlists")
            call("GET", "/")
            if name == "IPTV_CONTROL_TOKEN":
                assert not saved["revocable"]
                break
            if name == key:
                assert value in rs.shell_exports(crs.CONFIG_DIR)
            result = call("POST", "/api/secrets", {"action": "revoke", "key": name})[
                "secret"
            ]
            assert result["source"] == (
                "env" if name in {key, "PLAYLIST_TOKEN"} else ""
            )
        assert (
            tmp_path / "data" / "runtime_secrets.json"
        ).stat().st_mode & 0o777 == 0o600
        call("GET", "/api/secrets")
        call("GET", "/api/runtime-settings")
        call("GET", "/api/playlists")
        call("GET", "/")
        audit = call("GET", "/api/config-items?kind=secrets&audit=1")
        assert audit["changes"][0]["after"]["value"] == "definido"
        assert request(port, "POST", "/api/secrets", {}, token=True)[0] == 401
    logs = str(capsys.readouterr())
    assert all(value not in str(responses) + caplog.text + logs for value in values)


def test_job_loader_and_frozen_run(tmp_path):
    from test_container_env import _load, render

    key = "IPTV_PRESET_WORKERS"
    (tmp_path / ".env").write_text(f"{key}=56\n")
    snapshot = tmp_path / "container-env.sh"
    snapshot.write_text(render({key: "24"}))
    base = _load(tmp_path, snapshot, key)
    assert base[key] == "24"
    config = tmp_path / "config"
    rs.save(config, {key: 12})
    first = base | rs.job_environment(config)
    rs.save(config, {key: 13})
    second = base | rs.job_environment(config)
    assert first[key] == "12" and second[key] == "13"
    assert (
        first["STREAMWORKS_SETTINGS_VERSION"] != second["STREAMWORKS_SETTINGS_VERSION"]
    )
    assert rs.payload(config, base)["base"][key] == "24"


def test_secret_rotation_session_and_catalog(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("synthetic-old",))
    with server_for() as (port, store):
        store.snapshot = {
            "contract": "streamworks_catalog_snapshot_v1",
            "run_id": "r",
            "snapshot": {"groupsByCategory": {}, "brandsByCategory": {}},
        }
        assert (
            request(
                port,
                "POST",
                "/api/secrets",
                {
                    "key": "IPTV_CATALOG_READ_TOKENS",
                    "action": "set",
                    "value": "synthetic-first,synthetic-second",
                },
                token=True,
            )[0]
            == 200
        )
        assert (
            request(port, "GET", "/api/catalog-snapshot", bearer="synthetic-old")[0]
            == 401
        )
        assert (
            request(port, "GET", "/api/catalog-snapshot", bearer="synthetic-second")[0]
            == 200
        )
        status, headers, _ = request(
            port,
            "POST",
            "/api/secrets",
            {
                "action": "set",
                "key": "IPTV_CONTROL_TOKEN",
                "value": "synthetic-new-control",
            },
            token=True,
        )
        assert status == 200
        handler = SimpleNamespace(headers={"Cookie": headers["Set-Cookie"]})
        assert crs._authorized_control(handler)
        assert crs._control_token() == "synthetic-new-control"
        assert crs._authorized_control(
            SimpleNamespace(headers={crs.CONTROL_TOKEN_HEADER: "synthetic-new-control"})
        )


def test_failed_secret_save_preserves_existing(tmp_path, monkeypatch):
    config = tmp_path / "config"
    monkeypatch.setattr(crs, "CONFIG_DIR", config)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    store = crs.secret_store.path_for(config)
    store.parent.mkdir()
    store.write_text("[]")
    with server_for() as (port, _):
        assert (
            request(port, "POST", "/api/secrets", ["unexpected"], token=True)[0] == 400
        )
        assert (
            request(
                port,
                "POST",
                "/api/secrets",
                {"key": "PLAYLIST_TOKEN", "action": "set", "value": "synthetic"},
                token=True,
            )[0]
            == 400
        )
        assert store.read_text() == "[]"
    assert not crs.secret_store.change(
        config, {"key": "PLAYLIST_TOKEN", "action": "bad"}
    )["ok"]


def test_reloads_atomically_and_keeps_valid_values_on_marker_failure(
    tmp_path, monkeypatch
):
    import os
    import runtime_config

    key = "IPTV_LOG_REQUESTS"
    config = tmp_path / "config"
    rs.save(config, {key: "0"})
    path = rs.settings_path(config)
    stamp = path.stat().st_mtime_ns
    assert rs.get(config, key) == "0"
    rs.save(config, {key: "1"})
    os.utime(path, ns=(stamp, stamp))
    assert rs.get(config, key) == "1"

    def fail(*args):
        raise PermissionError

    monkeypatch.setattr(runtime_config, "write", fail)
    assert rs.job_environment(config)[key] == "1"
    path.write_text(json.dumps({"env": {key: "invalid"}}))
    monkeypatch.setenv(key, "0")
    assert rs.get(config, key) == "0"


def test_job_excludes_non_pipeline_secrets_and_invalid_numbers(tmp_path):
    config = tmp_path / "config"
    for key in ("IPTV_CONTROL_TOKEN", "IPTV_CATALOG_READ_TOKENS", "PLAYLIST_TOKEN"):
        assert crs.secret_store.change(
            config, {"action": "set", "key": key, "value": "synthetic-private"}
        )["ok"]
    assert "synthetic-private" not in rs.shell_exports(config)
    invalid = rs.save(config, {"IPTV_PRESET_WORKERS": "1e999"})
    assert invalid["errors"] == {"IPTV_PRESET_WORKERS": "esperado número finito"}
    assert not rs.settings_path(config).exists()


def test_hub_desktop_keeps_its_own_control_token(tmp_path, monkeypatch):
    """O Electron sorteia o token a cada início; um valor salvo o trancaria fora."""
    config = tmp_path / "config"
    monkeypatch.setattr(crs, "CONFIG_DIR", config)
    change = {"action": "set", "key": "IPTV_CONTROL_TOKEN", "value": "synthetic-saved"}
    monkeypatch.delenv("IPTV_BOOT_ID", raising=False)
    assert crs.secret_store.change(config, change)["ok"]
    assert crs._control_token() == "synthetic-saved"

    monkeypatch.setenv("IPTV_BOOT_ID", "hub")
    assert crs._control_token() == crs.CONTROL_TOKEN
    refused = crs.secret_store.change(config, change)
    assert not refused["ok"] and "Hub desktop" in refused["error"]
    with server_for() as (port, _):
        rows = payload(request(port, "GET", "/api/secrets", token=True)[2])["secrets"]
    assert "IPTV_CONTROL_TOKEN" not in {row["key"] for row in rows}


def test_inherited_origin_only_for_catalog(tmp_path):
    cfg = tmp_path / "config"
    (tmp_path / ".env").write_text(
        "IPTV_LOGO_SCAN='1' # padrão\nIPTV_PRESET_WORKERS=32\n"
    )
    data = rs.payload(
        cfg, {"IPTV_LOGO_SCAN": "1", "IPTV_PRESET_WORKERS": "64", "OTHER": "x"}
    )
    assert data["origins"] == {
        "IPTV_LOGO_SCAN": ".env",
        "IPTV_PRESET_WORKERS": "compose",
    }


def test_origins_leave_ambiguous_shell_values_unresolved(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# comentário\nIGNORADO=1\nA='aberto\nB=$A\nC=dois termos\nexport D=4\n"
    )
    assert rs._origins(path, dict.fromkeys("ABCD", "4")) == {
        "A": ".env ou compose",
        "B": ".env ou compose",
        "C": ".env ou compose",
        "D": ".env",
    }
