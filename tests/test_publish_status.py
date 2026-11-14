"""Testes do snapshot operacional publicado pelo droplet."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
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


def test_build_status_reports_queued_full_validation(tmp_path: Path) -> None:
    queue = tmp_path / "data/pipeline-queue"
    queue.mkdir(parents=True)
    (queue / "current.json").write_text(
        json.dumps(
            {
                "id": "request-1",
                "kind": "full",
                "preset": "overpowered",
                "status": "pending",
                "requested_at": "2026-09-04T12:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    payload = publish_status.build_status(tmp_path, process_commands=[])

    assert payload["active_job"] == {
        "kind": "full-validation",
        "status": "pending",
        "preset": "overpowered",
        "requested_at": "2026-09-04T12:00:00+00:00",
        "started_at": None,
        "request_id": "request-1",
        "attempt": 0,
    }


def test_build_status_reports_active_full_validation(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    logs = root / "logs"
    logs.mkdir(parents=True)
    (logs / "full-validation-runner-20260714-040506.log").write_text(
        """started_at=2026-07-14T04:05:10
preset=overpowered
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
        process_commands=[
            "bash /opt/streamworks/tools/ci/run_full_validation_remote.sh"
        ],
    )

    assert payload["active_job"]["kind"] == "full-validation"
    assert payload["active_job"]["preset"] == "overpowered"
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

    # A lista de processos vem explícita: sem isso o teste lê a tabela real e
    # falha quando outro teste ainda tem um `run_pipeline_remote.sh` saindo.
    payload = publish_status.write_status(root, output, process_commands=[])

    assert output.is_file()
    assert output.stat().st_mode & 0o777 == 0o644
    assert '"schema_version": 1' in output.read_text(encoding="utf-8")
    assert payload["active_job"] is None


def test_build_status_reports_pipeline_lock_skip(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    logs = root / "logs"
    logs.mkdir(parents=True)
    (logs / "pipeline-2026-08-24.log").write_text(
        "\n".join(
            (
                "início: 2026-08-24 02:00:01 CEST",
                "2026-08-24 02:00:01 CEST pipeline ignorado: outra execução está ativa",
                "fim: 2026-08-24 02:00:01 CEST | status: skipped_lock | duração: 0h00m",
            )
        ),
        encoding="utf-8",
    )

    payload = publish_status.build_status(root, process_commands=[])

    assert payload["last_pipeline"]["status"] == "skipped_lock"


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
                    "fresh_tested": 10000,
                    "fresh_valid": 6000,
                    "fresh_success_rate": 60.0,
                    "cached_valid": 14160,
                    "cache_hits": 20000,
                    "not_tested": 687,
                    "cache_revalidation": {"sample_pct": 5, "tested": 1000},
                    "cache_adaptation": {"stale_cache_invalidations": 50},
                    "source_ranking": [{"source": f"s{i}"} for i in range(60)],
                    "qos": {"huge": "x" * 1000},
                    "predictions": {"huge": "x" * 1000},
                    "invalid_samples": ["x"] * 100,
                },
                "qos": {"huge": True},
                "predictions": {"huge": True},
                "live_guide": {"huge": True},
                "performance": {"status": "healthy", "quality_score": 100},
                "source_health": {"fetch_total": 238, "fetch_failed": 0},
            }
        ),
        encoding="utf-8",
    )

    snapshot = publish_status.build_stats_snapshot(root)

    assert snapshot["ok"] is True
    assert snapshot["stats"]["today"] == "2026-07-14"
    assert snapshot["stats"]["metrics"]["validated_entries"] == 20154
    assert snapshot["stats"]["performance"]["status"] == "healthy"
    assert snapshot["stats"]["source_health"]["fetch_failed"] == 0
    assert len(snapshot["stats"]["history"]) == 60
    assert snapshot["stats"]["history"][-1]["date"] == "2026-07-14"
    validation = snapshot["latest_validation"]
    assert validation["total_checked"] == 40687
    assert validation["fresh_tested"] == 10000
    assert validation["fresh_success_rate"] == 60.0
    assert validation["cache_revalidation"] == {"sample_pct": 5, "tested": 1000}
    assert len(validation["source_ranking"]) == 40
    assert set(validation) == {
        "today",
        "total_checked",
        "valid",
        "invalid",
        "fresh_tested",
        "fresh_valid",
        "fresh_success_rate",
        "cached_valid",
        "cache_hits",
        "not_tested",
        "cache_revalidation",
        "cache_adaptation",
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


def test_stats_snapshot_rejects_non_object_and_sanitizes_collections(
    tmp_path: Path,
) -> None:
    root = tmp_path / "streamworks"
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    latest = dashboard / "latest.json"
    latest.write_text("[]", encoding="utf-8")
    assert publish_status.build_stats_snapshot(root) is None

    latest.write_text(
        json.dumps(
            {
                "history": "não-é-lista",
                "validation": {"source_ranking": "não-é-ranking"},
            }
        ),
        encoding="utf-8",
    )
    snapshot = publish_status.build_stats_snapshot(root)
    assert snapshot["stats"]["history"] == []
    assert snapshot["latest_validation"]["source_ranking"] == []


def test_dashboard_health_handles_malformed_nested_stats(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    now = datetime(2026, 7, 20, 12, tzinfo=timezone.utc)
    (dashboard / "stats.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "stats": ["inválido"]}),
        encoding="utf-8",
    )
    _write_m3u(root / "playlists/current/functional.m3u", 2)
    health = publish_status.dashboard_health(root, now=now)
    assert health["ready"] is False
    assert "validated_zero" in health["reason"]

    (dashboard / "stats.json").write_text(
        json.dumps(
            {
                "generated_at": now.isoformat(),
                "stats": {"metrics": {"validated_entries": "desconhecido"}},
            }
        ),
        encoding="utf-8",
    )
    assert publish_status.dashboard_health(root, now=now)["validated_entries"] == 0


def test_full_failure_daily_job_and_helpers(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    logs = root / "logs"
    logs.mkdir(parents=True)
    full_log = logs / "full-validation-runner-20260720.log"
    full_log.write_text(
        "started_at=2026-07-20T10:00:00+00:00\nfalha rc=9 duration=3m; erro\n",
        encoding="utf-8",
    )
    failed = publish_status._full_job(root, False)
    assert failed["status"] == "failed"
    assert failed["exit_code"] == 9
    assert failed["duration"] == "3m"

    pipeline_log = logs / "pipeline-2026-07-20.log"
    pipeline_log.write_text(
        "início: 2026-07-20 14:00:00 CEST\n"
        "[info] validate: 5/10 (50.0%) valid=4 invalid=1\n",
        encoding="utf-8",
    )
    daily = publish_status._daily_job(root, True)
    assert daily["status"] == "running"
    assert daily["progress"]["completed"] == 5
    assert publish_status._daily_job(root, False) is None
    assert publish_status._local_iso("valor inválido") == "valor inválido"


def test_main_check_dashboard_exit_codes(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        publish_status,
        "dashboard_health",
        lambda _root: {"ready": False, "reason": "teste"},
    )
    monkeypatch.setattr(
        sys, "argv", ["publish_status.py", "--root", str(tmp_path), "--check-dashboard"]
    )
    assert publish_status.main() == 1
    assert '"reason": "teste"' in capsys.readouterr().out


def test_read_process_cache_and_pointer_error_paths(
    tmp_path: Path, monkeypatch
) -> None:
    assert publish_status._read_text(None) == ""
    unreadable = tmp_path / "unreadable"
    unreadable.write_text("x", encoding="utf-8")
    original_read_text = Path.read_text

    def read_text(self, *args, **kwargs):
        if self == unreadable:
            raise OSError("negado")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    assert publish_status._read_text(unreadable) == ""

    class ProcFile:
        def __init__(self, value):
            self.value = value

        def read_bytes(self):
            if isinstance(self.value, Exception):
                raise self.value
            return self.value

    monkeypatch.setattr(
        Path,
        "glob",
        lambda *_a: [ProcFile(OSError("sumiu")), ProcFile(b"python\0worker\0")],
    )
    assert publish_status._process_commands() == ["python worker "]

    invalid_db = tmp_path / "invalid.db"
    invalid_db.write_text("não-sqlite", encoding="utf-8")
    assert publish_status._cache_counts(invalid_db) == {
        "entries": 0,
        "valid": 0,
        "invalid": 0,
    }
    pointer = tmp_path / "playlists/catalog-active.json"
    pointer.parent.mkdir()
    pointer.write_text('{"mode":"active"}', encoding="utf-8")
    assert publish_status._catalog_active_summary(tmp_path)["active_canaries"] == 0


def test_full_success_and_dashboard_invalid_shapes(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "full-validation-runner-1.log").write_text(
        "started_at=2026-07-22T01:00:00Z\n"
        "[info] validate: 50/200 (25.0%) valid=40 invalid=10\n"
        "[info] validate: concluido total=200 valid=120 publicados=123 "
        "invalid=80 cache_hits=0\n"
        "sucesso duration=4m functional=123\n",
        encoding="utf-8",
    )
    success = publish_status._full_job(tmp_path, False)
    assert success["status"] == "success"
    assert success["exit_code"] == 0
    assert success["progress"] == {
        "completed": 200,
        "total": 200,
        "percent": 100.0,
        "valid": 120,
        "invalid": 80,
    }

    dashboard = tmp_path / "data/dashboard"
    dashboard.mkdir(parents=True)
    stats = dashboard / "stats.json"
    assert (
        publish_status.dashboard_health(tmp_path)["reason"]
        == "stats_missing_or_invalid"
    )
    stats.write_text("[]", encoding="utf-8")
    assert publish_status.dashboard_health(tmp_path)["reason"] == "stats_invalid"
    stats.write_text('{"generated_at":"inválido"}', encoding="utf-8")
    assert publish_status.dashboard_health(tmp_path)["reason"] == "generated_at_invalid"
    stats.write_text(
        json.dumps(
            {
                "generated_at": "2026-07-22T01:00:00",
                "stats": {"metrics": ["inválido"]},
            }
        ),
        encoding="utf-8",
    )
    assert (
        publish_status.dashboard_health(
            tmp_path, now=datetime(2026, 7, 22, 1, tzinfo=timezone.utc)
        )["validated_entries"]
        == 0
    )


def test_main_publish_route(tmp_path: Path, monkeypatch, capsys) -> None:
    output = tmp_path / "public/status.json"
    monkeypatch.setattr(
        publish_status,
        "write_status",
        lambda root, target: {"active_job": {"kind": "daily", "status": "running"}},
    )
    written = []
    monkeypatch.setattr(
        publish_status,
        "write_stats_snapshot",
        lambda root, target: written.append(target) or True,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "publish_status.py",
            "--root",
            str(tmp_path),
            "--output",
            str(output),
        ],
    )
    assert publish_status.main() == 0
    assert written == [output.parent / "stats.json"]
    assert "job=daily state=running" in capsys.readouterr().out


def test_public_dashboard_access_adds_only_traversal_bits(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    (data_dir / "dashboard").mkdir(parents=True)
    data_dir.chmod(0o700)

    assert publish_status.ensure_public_dashboard_access(tmp_path) is True
    assert data_dir.stat().st_mode & 0o777 == 0o711

    missing = tmp_path / "missing"
    assert publish_status.ensure_public_dashboard_access(missing) is False


def test_queue_running_status_overrides_unknown_full_log(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    queue = root / "data" / "pipeline-queue"
    queue.mkdir(parents=True)
    queue.joinpath("current.json").write_text(
        json.dumps(
            {
                "id": "job-1",
                "kind": "full",
                "preset": "sweet-full",
                "status": "running",
                "requested_at": "2026-09-10T00:00:00+00:00",
                "started_at": "2026-09-10T00:00:01+00:00",
            }
        ),
        encoding="utf-8",
    )
    logs = root / "logs"
    logs.mkdir(parents=True)
    logs.joinpath("full-validation-runner-20260909-210000.log").write_text(
        "[info] validate: 100/1000 (10.0%) valid=20 invalid=80\n",
        encoding="utf-8",
    )

    status = publish_status.build_status(root, process_commands=[])

    assert status["active_job"]["status"] == "running"
    assert status["last_full_validation"]["status"] == "running"
    assert status["last_full_validation"]["request_id"] == "job-1"
    assert status["last_full_validation"]["progress"]["completed"] == 100


def test_build_status_exposes_sanitized_telegram_health(tmp_path: Path) -> None:
    """E6/R9: o Hub mostra a queda do Telegram por um canal que não é ele."""
    assert (
        publish_status.build_status(tmp_path, process_commands=[])["telegram"] is None
    )
    health = tmp_path / "data" / "run-state" / "telegram-health.json"
    health.parent.mkdir(parents=True, exist_ok=True)
    health.write_text(
        json.dumps(
            {
                "status": "outage",
                "consecutive_failures": 7,
                "total_retries": 30,
                "last_error_class": "network",
                "outage_since": "2026-11-14T03:00:00+00:00",
                "next_retry_in": 300,
                "segredo": "nao-vaza",
            }
        ),
        encoding="utf-8",
    )

    telegram = publish_status.build_status(tmp_path, process_commands=[])["telegram"]

    assert telegram["status"] == "outage"
    assert telegram["consecutive_failures"] == 7
    assert "segredo" not in telegram and "next_retry_in" not in telegram
