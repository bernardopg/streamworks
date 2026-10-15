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
