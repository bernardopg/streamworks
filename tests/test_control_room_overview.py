from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import control_room_overview as overview

CRON = """\
SHELL=/bin/bash
CRON_TZ=America/Sao_Paulo
# comentário
0 2 * * * root /opt/streamworks/tools/ci/run_pipeline_remote.sh >> /opt/streamworks/logs/cron.log 2>&1
0 14 * * * root /opt/streamworks/tools/ci/run_pipeline_remote.sh >> /opt/streamworks/logs/cron.log 2>&1
30 6 * * 6 root /opt/streamworks/tools/ci/run_full_validation_remote.sh >> /opt/streamworks/logs/full-cron.log 2>&1
*/15 * * * 1-5 root /opt/streamworks/tools/ci/watchdog.sh
0 3 * * 0 root /opt/streamworks/tools/ci/watchdog.sh
* * * * * root python3 tools/ci/publish_status.py
linha quebrada
"""
NOW = datetime(2026, 9, 22, 18, 0, tzinfo=timezone.utc)  # 15:00 em São Paulo


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8"
    )


def test_parse_and_describe_cron() -> None:
    zone, entries = overview.parse_cron(CRON)
    assert zone == "America/Sao_Paulo"
    assert len(entries) == 6
    fields = [entry["fields"] for entry in entries]
    assert overview.describe_schedule(fields[0]) == "todo dia, 02:00"
    assert overview.describe_schedule(["0", "2,14", "*", "*", "*"]) == (
        "todo dia, 02:00, 14:00"
    )
    assert overview.describe_schedule(fields[2]) == "sábado, 06:30"
    assert overview.describe_schedule(fields[5]) == "a cada minuto"
    assert overview.describe_schedule(["5", "*", "*", "*", "*"]) == (
        "a cada hora, no minuto 05"
    )
    assert overview.describe_schedule(["0", "*", "*", "*", "0"]) == (
        "domingo, a cada hora, no minuto 00"
    )


def test_next_run_handles_steps_ranges_and_sunday_seven() -> None:
    now = datetime(2026, 9, 22, 15, 7)  # terça
    assert overview.next_run(["*/15", "*", "*", "*", "1-5"], now) == datetime(
        2026, 9, 22, 15, 15
    )
    assert overview.next_run(["0", "11", "*", "*", "7"], now) == datetime(
        2026, 9, 27, 11, 0
    )
    assert overview.next_run(["0", "0", "31", "2", "*"], now) is None


def test_schedule_overview_marks_configured_and_missing_jobs(tmp_path: Path) -> None:
    _write(tmp_path / overview.CRON_RELATIVE, CRON)
    _write(tmp_path / "logs" / "cron.log", "ok")
    os.utime(tmp_path / "logs" / "cron.log", (NOW.timestamp(), NOW.timestamp()))
    _write(
        tmp_path / "data/run-state/latest-daily.json",
        {"status": "success", "preset": "sweet-daily", "connection": "x"},
    )
    _write(tmp_path / "data/run-state/latest-vod.json", "{quebrado")
    result = overview.schedule_overview(tmp_path, NOW)
    assert result["available"] is True
    jobs = {job["id"]: job for job in result["jobs"]}
    daily = jobs["daily"]
    assert daily["scheduled"] is True
    assert daily["when"] == "todo dia, 02:00, 14:00"
    assert daily["cron"] == "0 2 * * *; 0 14 * * *"
    assert daily["next_run"] == "2026-09-23T02:00:00-03:00"
    assert daily["last_activity"] == "2026-09-22T15:00:00-03:00"
    assert daily["last_run"] == {"status": "success", "preset": "sweet-daily"}
    assert "last_activity" not in jobs["full"]  # log ainda não existe
    assert jobs["watchdog"]["when"].endswith("; domingo, 03:00")
    assert "last_activity" not in jobs["status"]  # sem redirecionamento
    assert jobs["vod"]["scheduled"] is False
    assert jobs["vod-enrich"]["scheduled"] is False


def test_schedule_overview_without_cron_or_with_bad_zone(tmp_path: Path) -> None:
    assert overview.schedule_overview(tmp_path, NOW) == {
        "available": False,
        "timezone": None,
        "jobs": [],
    }
    _write(tmp_path / overview.CRON_RELATIVE, "CRON_TZ=Nada/Aqui\n")
    result = overview.schedule_overview(tmp_path)
    assert result["timezone"] == "UTC"
    assert not any(job["scheduled"] for job in result["jobs"])


def test_integrations_expose_only_booleans() -> None:
    items = overview.integrations_overview(
        {"TELEGRAM_BOT_TOKEN": "segredo", "TMDB_API_TOKEN": "t", "OMDB_API_KEY": " "}
    )
    by_id = {item["id"]: item for item in items}
    assert by_id["tmdb"]["configured"] is True
    assert by_id["telegram"] == {
        **by_id["telegram"],
        "configured": False,
        "missing": ["TELEGRAM_CHAT_ID"],
    }
    assert by_id["omdb"]["configured"] is False
    assert "segredo" not in json.dumps(items)


def test_network_overview_picks_newest_connection(tmp_path: Path) -> None:
    assert overview.network_overview(tmp_path) == {"observed": False}
    old = {"collected_at": "2026-09-01T00:00:00+00:00", "summary": "VPN: velha"}
    new = {
        "collected_at": "2026-09-22T17:00:03+00:00",
        "run_id": "r1",
        "run_kind": "full",
        "summary": "VPN: Mullvad ON (conectado) · Egress: 1.2.3.4",
        "vpn": {"active": False},
        "egress": {"ip": "1.2.3.4", "city": "", "mullvad_exit_ip": True},
        "dns": {"unbound": True, "resolv_conf": ["127.0.0.11"]},
        "proxy": {"tor_socks": True, "https_proxy": "http://p"},
    }
    _write(tmp_path / "data/run-state/latest-daily.json", {"connection": old})
    _write(tmp_path / "data/run-state/latest-full.json", {"connection": new})
    result = overview.network_overview(tmp_path)
    assert result["vpn_on"] is True
    assert result["vpn_label"] == "Mullvad ON (conectado)"
    assert result["egress"] == {"ip": "1.2.3.4"}
    assert result["dns"] == {"unbound": True, "resolvers": ["127.0.0.11"]}
    assert result["tor_socks"] is True and result["http_proxy"] is True
    assert result["run_kind"] == "full"


def test_network_overview_tolerates_partial_snapshot(tmp_path: Path) -> None:
    _write(
        tmp_path / "data/run-state/latest-vod.json",
        {
            "connection": {
                "collected_at": "2026-09-22",
                "summary": "Egress: x",
                "vpn": 1,
            }
        },
    )
    result = overview.network_overview(tmp_path)
    assert result["vpn_on"] is False
    assert result["vpn_label"] == "desligada"
    assert result["egress"] == {}
    assert result["http_proxy"] is False


def test_queue_overview_reports_only_active_job(tmp_path: Path) -> None:
    path = tmp_path / "data/pipeline-queue/state.json"
    assert overview.queue_overview(tmp_path) is None
    _write(path, {"status": "done", "id": "a"})
    assert overview.queue_overview(tmp_path) is None
    _write(path, {"status": "running", "id": "a", "kind": "full", "preset": None})
    assert overview.queue_overview(tmp_path) == {
        "id": "a",
        "kind": "full",
        "status": "running",
    }
    _write(path, [1, 2])
    assert overview.queue_overview(tmp_path) is None


def test_preset_catalog_uses_benchmark_and_extrapolates(tmp_path: Path) -> None:
    presets = {
        "ref": {"workers": 16, "timeout": 20},
        "fast": {"workers": 32, "timeout": 10},
    }
    history = tmp_path / "performance_history.json"
    stages = {"validate": 1000, "fetch": 100}
    _write(
        history,
        {
            "runs": [
                {
                    "preset": "ref",
                    "run_kind": "daily",
                    "date": "2026-09-01",
                    "total": 100,
                    "valid": 40,
                    "success_rate": 40.0,
                    "stage_durations_seconds": stages,
                },
                {
                    "preset": "ref",
                    "run_kind": "full",
                    "date": "2026-09-02",
                    "stage_durations_seconds": {"validate": 2000},
                },
                {"preset": "fast", "stage_durations_seconds": {"fetch": 1}},
                "lixo",
            ]
        },
    )
    catalog = {
        item["id"]: item for item in overview.preset_catalog(presets, {}, history)
    }
    ref = catalog["ref"]
    assert ref["label"] == "Ref"
    assert ref["estimate_basis"] == "benchmark"
    assert ref["benchmark"]["runs"] == 2
    assert ref["benchmark"]["validate_seconds"] == 1500.0
    assert ref["benchmark"]["total_seconds"] == 1550.0
    assert ref["benchmark"]["kinds"] == ["daily", "full"]
    assert ref["benchmark"]["last_date"] == "2026-09-02"
    fast = catalog["fast"]
    assert fast["benchmark"] is None
    assert fast["estimate_basis"] == "ref"
    assert fast["estimate_seconds"] == 375.0  # 1500 * (16/32) * (10/20)
    assert fast["description"]


def test_preset_catalog_without_history(tmp_path: Path) -> None:
    items = overview.preset_catalog(
        {"fast": {"workers": 8, "timeout": 5}}, {"fast": "Rápido"}, tmp_path / "x.json"
    )
    assert items[0]["label"] == "Rápido"
    assert items[0]["estimate_seconds"] is None


def test_operations_overview_bundles_sections(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TMDB_API_TOKEN", "t")
    _write(tmp_path / "data/run-state/latest-full.json", {"status": "running"})
    payload = overview.operations_overview(tmp_path)
    assert payload["ok"] is True
    assert payload["runs"] == {"full": {"status": "running"}}
    assert {item["id"]: item["configured"] for item in payload["integrations"]}["tmdb"]
    assert payload["queue"] is None


def test_schedule_prefers_the_systemd_timers_of_the_compute_machine(
    tmp_path: Path,
) -> None:
    """AUD-33: o host mostrava o cron antigo do contêiner, não os timers."""
    (tmp_path / "deploy/docker").mkdir(parents=True)
    (tmp_path / "deploy/docker/streamworks.cron").write_text(
        "CRON_TZ=America/Sao_Paulo\n"
        "0 0 * * * streamworks /opt/streamworks/tools/ci/run_pipeline_remote.sh\n",
        encoding="utf-8",
    )
    timers = tmp_path / "deploy/systemd/laptop"
    timers.mkdir(parents=True)
    (timers / "streamworks-job@daily.timer").write_text(
        "[Timer]\nOnCalendar=*-*-* 04:00\n", encoding="utf-8"
    )
    (timers / "streamworks-job@backup.timer").write_text(
        "[Timer]\nOnCalendar=Sun *-*-* 10:00\n", encoding="utf-8"
    )
    _write(
        tmp_path / "data/run-state/schedule.json",
        {
            "source": "systemd",
            "generated_at": "2026-12-11T01:00:00+00:00",
            "jobs": [
                {"job": "daily", "next": "2026-12-11T07:00:00+00:00"},
                {"job": "backup", "next": "2026-12-13T13:00:00+00:00"},
                {"job": "vod", "next": "2026-12-13T15:00:00+00:00"},
                {"job": "publish", "next": "2026-12-11T01:05:00+00:00"},
                "lixo",
            ],
        },
    )
    _write(tmp_path / "data/run-state/latest-daily.json", {"status": "completed"})

    result = overview.schedule_overview(tmp_path, NOW)

    jobs = {job["id"]: job for job in result["jobs"]}
    assert result["source"] == "systemd"
    assert jobs["daily"]["when"] == "todo dia, 04:00"
    assert jobs["daily"]["next_run"] == "2026-12-11T07:00:00+00:00"
    assert jobs["daily"]["last_run"] == {"status": "completed"}
    assert jobs["backup"]["when"] == "dom 10:00"
    assert jobs["vod-enrich"]["when"] == "junto com o job vod"
    assert jobs["status"]["next_run"] == "2026-12-11T01:05:00+00:00"
    # VOD sem arquivo de timer: tem próximo disparo, sem descrição.
    assert "when" not in jobs["vod"]
    assert jobs["full"]["scheduled"] is False


def test_schedule_falls_back_to_cron_without_systemd_snapshot(tmp_path: Path) -> None:
    _write(tmp_path / "data/run-state/schedule.json", {"source": "outra", "jobs": []})
    assert overview.systemd_schedule(tmp_path) is None
    assert overview.schedule_overview(tmp_path, NOW)["available"] is False


def test_describe_calendar_handles_lists_and_unknown_specs() -> None:
    assert overview.describe_calendar("*-*-* 01,07,13,19:30") == (
        "todo dia, 01:30, 07:30, 13:30, 19:30"
    )
    assert overview.describe_calendar("Wed *-*-* 12:00") == "qua 12:00"
    assert overview.describe_calendar("hourly") == "hourly"
    assert overview.describe_calendar("*-*-* xx:00") == "*-*-* xx:00"
    assert overview.describe_calendar("") == ""


def test_revision_does_not_use_another_packed_branch(tmp_path):
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "packed-refs").write_text("a" * 40 + " refs/heads/other\n")
    assert overview.code_revision(tmp_path, {}) is None
