"""Testes do snapshot operacional publicado pelo droplet."""

from __future__ import annotations

import importlib.util
import sqlite3
from datetime import datetime, timezone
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
    assert payload["cache"] == {"entries": 10, "valid": 5, "invalid": 5}
    assert payload["last_pipeline"]["status"] == "ok"
    assert payload["last_pipeline"]["started_at"] == "2026-07-14T02:00:02+02:00"
    assert payload["last_pipeline"]["finished_at"] == "2026-07-14T02:09:09+02:00"


def test_write_status_is_valid_json(tmp_path: Path) -> None:
    root = tmp_path / "streamworks"
    root.mkdir()
    output = tmp_path / "public" / "pipeline-status.json"

    payload = publish_status.write_status(root, output)

    assert output.is_file()
    assert output.stat().st_mode & 0o777 == 0o644
    assert '"schema_version": 1' in output.read_text(encoding="utf-8")
    assert payload["active_job"] is None
