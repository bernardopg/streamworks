"""E7: mesma série lida do diretório quente e do ``.tar.gz`` da retenção."""

from __future__ import annotations

import argparse
import io
import json
import tarfile
from pathlib import Path

import iptv_ops
import iptv_pipeline
from iptv_report_archive import (
    available_report_days,
    read_report_json,
    read_report_text,
    report_location,
    report_series,
)


def _hot(reports: Path, day: str, name: str, payload: object) -> None:
    folder = reports / day
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(payload), encoding="utf-8")


def _archive(reports: Path, day: str, files: dict[str, bytes]) -> None:
    reports.mkdir(parents=True, exist_ok=True)
    with tarfile.open(reports / f"{day}.tar.gz", "w:gz") as tar:
        folder = tarfile.TarInfo(day)
        folder.type = tarfile.DIRTYPE
        tar.addfile(folder)
        for name, data in files.items():
            info = tarfile.TarInfo(f"{day}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def test_hot_and_archived_reports_yield_the_same_series(tmp_path: Path) -> None:
    hot = tmp_path / "hot"
    cold = tmp_path / "cold"
    for day, value in (("2026-11-01", 1), ("2026-11-02", 2)):
        payload = {"status": "published", "valid": value}
        _hot(hot, day, "daily.json", payload)
        _archive(cold, day, {"daily.json": json.dumps(payload).encode()})

    hot_series = report_series(hot, "daily.json", days=3, end="2026-11-03")
    cold_series = report_series(cold, "daily.json", days=3, end="2026-11-03")

    assert [row["payload"] for row in hot_series] == [
        row["payload"] for row in cold_series
    ]
    assert [row["location"] for row in hot_series] == ["hot", "hot", "missing"]
    assert [row["location"] for row in cold_series] == ["archive", "archive", "missing"]
    assert available_report_days(cold) == ["2026-11-01", "2026-11-02"]
    (hot / "notas.txt").write_text("x", encoding="utf-8")
    (hot / "compare").mkdir()
    assert available_report_days(hot) == ["2026-11-01", "2026-11-02"]


def test_reader_rejects_unsafe_names_and_broken_archives(tmp_path: Path) -> None:
    _archive(tmp_path, "2026-11-01", {"daily.json": b"{nao-json", "bin.json": b"\xff"})
    assert read_report_text(tmp_path, "2026-11-01", "../segredo") is None
    assert read_report_text(tmp_path, "data-ruim", "daily.json") is None
    assert report_location(tmp_path, "2026-11-01", "../x") == "missing"
    assert read_report_json(tmp_path, "2026-11-01", "daily.json") is None
    assert read_report_text(tmp_path, "2026-11-01", "bin.json") is None
    assert read_report_text(tmp_path, "2026-11-01", "ausente.json") is None
    assert report_location(tmp_path, "2026-11-01", "ausente.json") == "missing"
    (tmp_path / "2026-11-05.tar.gz").write_bytes(b"corrompido")
    assert read_report_text(tmp_path, "2026-11-05", "daily.json") is None
    assert report_location(tmp_path, "2026-11-05", "daily.json") == "missing"
    assert available_report_days(tmp_path / "inexistente") == []


def test_reader_handles_directory_member_and_unreadable_hot_file(
    tmp_path: Path,
) -> None:
    with tarfile.open(tmp_path / "2026-11-01.tar.gz", "w:gz") as tar:
        info = tarfile.TarInfo("2026-11-01/pasta")
        info.type = tarfile.DIRTYPE
        tar.addfile(info)
    assert read_report_text(tmp_path, "2026-11-01", "pasta") is None
    (tmp_path / "2026-11-02" / "daily.json").mkdir(parents=True)
    assert read_report_text(tmp_path, "2026-11-02", "daily.json") is None


def test_fresh_stability_reads_archived_days(project_env) -> None:
    reports = project_env["reports"]
    row = {"source": "fonte", "fresh_tested": 20, "fresh_valid": 10}
    _archive(
        reports,
        "2026-11-01",
        {"validation.json": json.dumps({"source_ranking": [row]}).encode()},
    )

    result = iptv_pipeline.source_fresh_stability(
        [{"source": "fonte", "fresh_tested": 20, "fresh_valid": 20}],
        today="2026-11-14",
    )

    assert result["fonte"]["fresh_days_30d"] == 2
    assert result["fonte"]["fresh_uptime_30d"] == 75.0
    assert result["fonte"]["fresh_days_7d"] == 1


def test_compare_loads_archived_validation(project_env) -> None:
    reports = project_env["reports"]
    _archive(
        reports,
        "2026-11-01",
        {"validation.json": json.dumps({"valid": 1, "total_checked": 2}).encode()},
    )
    assert iptv_pipeline._load_validation("2026-11-01")["valid"] == 1


def test_report_series_command(monkeypatch, tmp_path: Path) -> None:
    _hot(tmp_path, "2026-11-02", "daily.json", {"status": "published", "run_id": "r"})
    _archive(tmp_path, "2026-11-01", {"daily.json": b'["lista"]'})
    monkeypatch.setattr(iptv_ops, "REPORTS_DIR", tmp_path)

    result = iptv_ops._cmd_report_series(
        argparse.Namespace(name="daily.json", days=3, end="2026-11-03")
    )

    assert (result["hot"], result["archive"], result["missing"]) == (
        1,
        1,
        ["2026-11-03"],
    )
    assert result["rows"][1] == {
        "date": "2026-11-02",
        "location": "hot",
        "status": "published",
        "run_id": "r",
    }
    assert result["rows"][0]["status"] is None
