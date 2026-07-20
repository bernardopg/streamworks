"""Testes do snapshot operacional publicado pelo droplet."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "ci" / "publish_status.py"
SPEC = importlib.util.spec_from_file_location("publish_status", MODULE_PATH)
assert SPEC and SPEC.loader
publish_status = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish_status)


def _write_m3u(path: Path, count: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    for index in range(count):
        lines.extend((f"#EXTINF:-1,Canal {index}", f"https://example.test/{index}"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_build_status_reports_active_full_validation(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    logs = root / "logs"
    logs.mkdir(parents=True)
    (logs / "full-validation-runner-20260714-040506.log").write_text(
        """started_at=2026-07-14T04:05:10
[info] validate: 750/40687 (1.84%) valid=151 invalid=599 [ativos 750/40687]
""",
        encoding="utf-8",
    )
    (logs / "pipeline-2026-07-14.log").write_text(
        """início: 2026-07-14 02:00:02 CEST
fim: 2026-07-14 02:09:09 CEST | status: ok | duração: 0h09m
""",
        encoding="utf-8",
    )
    _write_m3u(root / "playlists/current/functional.m3u", 5826)
    _write_m3u(root / "playlists/current/normalized.m3u", 40687)
    active_pointer = root / "playlists" / "catalog-active.json"
    active_pointer.write_text(
        json.dumps(
            {
                "mode": "active",
                "run_id": "run-new",
                "previous_pointer": {"mode": "active", "run_id": "run-old"},
            }
        ),
        encoding="utf-8",
    )
    cache = root / "data/validation_cache.db"
    cache.parent.mkdir(parents=True)
    conn = sqlite3.connect(cache)
    conn.execute("CREATE TABLE stream_cache (url TEXT PRIMARY KEY, ok INTEGER)")
    conn.executemany(
        "INSERT INTO stream_cache VALUES (?, ?)",
        ((f"https://example.test/{index}", index % 2) for index in range(10)),
    )
    conn.commit()
    conn.close()

    payload = publish_status.build_status(
        root,
        now=datetime(2026, 7, 14, 2, 10, tzinfo=timezone.utc),
        process_commands=["python streamworks cli full-validation --preset overnight"],
    )

    assert payload["active_job"]["kind"] == "full-validation"
    active_started = datetime.fromisoformat(payload["active_job"]["started_at"])
    assert active_started.utcoffset() is not None
    assert payload["active_job"]["progress"] == {
        "completed": 750,
        "total": 40687,
        "percent": 1.84,
        "valid": 151,
        "invalid": 599,
    }
    assert payload["catalog"]["functional"] == 5826
    assert payload["catalog"]["normalized"] == 40687
    assert payload["catalog"]["active_canaries"] == 2
    assert payload["catalog"]["canary_ready"] is False
    assert payload["cache"] == {"entries": 10, "valid": 5, "invalid": 5}
    assert payload["last_pipeline"]["status"] == "ok"
    assert payload["last_pipeline"]["started_at"] == "2026-07-14T02:00:02+02:00"
    assert payload["last_pipeline"]["finished_at"] == "2026-07-14T02:09:09+02:00"


def test_last_pipeline_pairs_latest_run_when_log_has_two_crons(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    logs = root / "logs"
    logs.mkdir(parents=True)
    (logs / "pipeline-2026-07-20.log").write_text(
        """início: 2026-07-20 02:00:01 CEST
fim: 2026-07-20 02:58:31 CEST | status: ok | duração: 0h58m
início: 2026-07-20 14:00:01 CEST
fim: 2026-07-20 15:06:35 CEST | status: ok | duração: 1h06m
""",
        encoding="utf-8",
    )

    payload = publish_status.build_status(
        root,
        now=datetime(2026, 7, 20, 15, 10, tzinfo=timezone.utc),
        process_commands=[],
    )

    assert payload["last_pipeline"]["started_at"] == "2026-07-20T14:00:01+02:00"
    assert payload["last_pipeline"]["finished_at"] == "2026-07-20T15:06:35+02:00"
    assert payload["last_pipeline"]["duration"] == "1h06m"


def test_write_status_is_valid_json(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    root.mkdir()
    output = tmp_path / "public" / "pipeline-status.json"

    payload = publish_status.write_status(root, output)

    assert output.is_file()
    assert output.stat().st_mode & 0o777 == 0o644
    assert '"schema_version": 1' in output.read_text(encoding="utf-8")
    assert payload["active_job"] is None


def test_stats_snapshot_keeps_only_compact_fields(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "latest.json").write_text(
        json.dumps(
            {
                "today": "2026-07-14",
                "metrics": {"sources_total": 238, "validated_entries": 20154},
                "history": [
                    {"date": f"2026-05-{day:02d}", "success_rate": 50.0}
                    for day in range(1, 31)
                ]
                + [
                    {"date": f"2026-06-{day:02d}", "success_rate": 51.0}
                    for day in range(1, 31)
                ]
                + [{"date": "2026-07-14", "success_rate": 49.5}],
                "validation": {
                    "today": "2026-07-14",
                    "total_checked": 40687,
                    "valid": 20160,
                    "invalid": 20527,
                    "source_ranking": [{"source": f"s{i}"} for i in range(60)],
                    "qos": {"huge": "x" * 1000},
                    "predictions": {"huge": "x" * 1000},
                    "live_guide": {"huge": "x" * 1000},
                    "invalid_samples": ["x"] * 100,
                },
                "qos": {"huge": True},
                "predictions": {"huge": True},
                "live_guide": {"huge": True},
            }
        ),
        encoding="utf-8",
    )

    snapshot = publish_status.build_stats_snapshot(root)

    assert snapshot["ok"] is True
    assert snapshot["stats"]["today"] == "2026-07-14"
    assert snapshot["stats"]["metrics"]["validated_entries"] == 20154
    assert len(snapshot["stats"]["history"]) == 60
    assert snapshot["stats"]["history"][-1]["date"] == "2026-07-14"
    validation = snapshot["latest_validation"]
    assert validation["total_checked"] == 40687
    assert len(validation["source_ranking"]) == 40
    assert set(validation) == {
        "today",
        "total_checked",
        "valid",
        "invalid",
        "source_ranking",
    }
    assert "qos" not in json.dumps(snapshot)


def test_write_stats_snapshot_skips_when_latest_unchanged(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    output = dashboard / "stats.json"
    assert publish_status.write_stats_snapshot(root, output) is False
    (dashboard / "latest.json").write_text(
        json.dumps({"today": "2026-07-14", "metrics": {}, "history": []}),
        encoding="utf-8",
    )
    assert publish_status.write_stats_snapshot(root, output) is True
    assert output.stat().st_mode & 0o777 == 0o644
    assert publish_status.write_stats_snapshot(root, output) is False


def test_dashboard_health_accepts_fresh_coherent_snapshot(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    now = datetime(2026, 7, 20, 12, tzinfo=timezone.utc)
    (dashboard / "stats.json").write_text(
        json.dumps(
            {
                "generated_at": (now - timedelta(hours=2)).isoformat(),
                "stats": {"metrics": {"validated_entries": 80}},
            }
        ),
        encoding="utf-8",
    )
    _write_m3u(root / "playlists" / "current" / "functional.m3u", 80)

    health = publish_status.dashboard_health(root, now=now)

    assert health["ready"] is True
    assert health["validated_entries"] == 80
    assert health["functional_entries"] == 80


def test_dashboard_health_rejects_stale_or_zero_snapshot(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    now = datetime(2026, 7, 20, 12, tzinfo=timezone.utc)
    (dashboard / "stats.json").write_text(
        json.dumps(
            {
                "generated_at": (now - timedelta(hours=30)).isoformat(),
                "stats": {"metrics": {"validated_entries": 0}},
            }
        ),
        encoding="utf-8",
    )
    _write_m3u(root / "playlists" / "current" / "functional.m3u", 10)

    health = publish_status.dashboard_health(root, now=now)

    assert health["ready"] is False
    assert "stats_stale" in str(health["reason"])
    assert "validated_zero" in str(health["reason"])
