"""Contratos de snapshots e comparação visual do dashboard operacional."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import iptv_ops


def _patch_paths(monkeypatch, tmp_path: Path) -> tuple[Path, Path, Path]:
    dashboard = tmp_path / "dashboard"
    snapshots = dashboard / "snapshots"
    comparisons = dashboard / "comparisons"
    monkeypatch.setattr(iptv_ops, "DASHBOARD_DIR", dashboard)
    monkeypatch.setattr(iptv_ops, "DASHBOARD_SNAPSHOTS_DIR", snapshots)
    monkeypatch.setattr(iptv_ops, "DASHBOARD_COMPARE_DIR", comparisons)
    return dashboard, snapshots, comparisons


def _write_snapshot(path: Path, metrics: dict) -> None:
    path.mkdir(parents=True)
    (path / "index.html").write_text("<html></html>", encoding="utf-8")
    (path / "latest.json").write_text(
        json.dumps({"metrics": metrics}), encoding="utf-8"
    )
    (path / "metadata.json").write_text(
        json.dumps({"snapshot": path.name, "metrics": metrics}), encoding="utf-8"
    )


def test_create_and_list_dashboard_snapshot(monkeypatch, tmp_path: Path) -> None:
    dashboard, snapshots, _ = _patch_paths(monkeypatch, tmp_path)
    dashboard.mkdir()
    for name in ("index.html", "styles.css", "app.js"):
        (dashboard / name).write_text(name, encoding="utf-8")
    (dashboard / "latest.json").write_text(
        json.dumps({"metrics": {"valid": 10}}), encoding="utf-8"
    )
    monkeypatch.setattr(
        iptv_ops, "render_dashboard", lambda _stats: dashboard / "index.html"
    )
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {"metrics": {"valid": 10}})
    monkeypatch.setattr(iptv_ops.time, "strftime", lambda _fmt: "20260722-120000")

    created = iptv_ops.create_dashboard_snapshot(" Release 1! ")
    assert Path(created["snapshot_dir"]).name == "20260722-120000-release-1"
    assert created["files"] == ["index.html", "styles.css", "app.js", "latest.json"]
    assert created["metadata"]["metrics"] == {"valid": 10}
    listed = iptv_ops.list_dashboard_snapshots()
    assert listed[0]["snapshot"] == "20260722-120000-release-1"
    assert listed[0]["path"] == str(snapshots / "20260722-120000-release-1")


def test_list_snapshots_fallback_metadata(monkeypatch, tmp_path: Path) -> None:
    _, snapshots, _ = _patch_paths(monkeypatch, tmp_path)
    assert iptv_ops.list_dashboard_snapshots() == []
    directory = snapshots / "20260722-100000"
    directory.mkdir(parents=True)
    listed = iptv_ops.list_dashboard_snapshots()
    assert listed == [
        {
            "snapshot": "20260722-100000",
            "created_at": "20260722-100000",
            "path": str(directory),
        }
    ]


def test_compare_dashboard_snapshots_and_non_numeric_delta(
    monkeypatch, tmp_path: Path
) -> None:
    _, snapshots, comparisons = _patch_paths(monkeypatch, tmp_path)
    left = snapshots / "20260721"
    right = snapshots / "20260722"
    _write_snapshot(left, {"valid": 10, "status": "old"})
    _write_snapshot(right, {"valid": 15, "status": "new"})

    compared = iptv_ops.compare_dashboard_snapshots()
    assert compared["left"] == str(left)
    assert compared["right"] == str(right)
    assert ("valid", 10, 15, 5) in compared["rows"]
    assert ("status", "old", "new", "n/a") in compared["rows"]
    output = Path(compared["compare_path"])
    assert output.parent == comparisons
    assert "Comparador visual" in output.read_text(encoding="utf-8")

    explicit = iptv_ops.compare_dashboard_snapshots(left.name, right.name)
    assert explicit["compare_path"] == compared["compare_path"]


def test_compare_dashboard_snapshots_validates_selection(
    monkeypatch, tmp_path: Path
) -> None:
    _, snapshots, _ = _patch_paths(monkeypatch, tmp_path)
    with pytest.raises(FileNotFoundError, match="ao menos dois"):
        iptv_ops.compare_dashboard_snapshots()
    _write_snapshot(snapshots / "only", {"valid": 1})
    with pytest.raises(FileNotFoundError, match="não encontrado"):
        iptv_ops.compare_dashboard_snapshots("missing", "only")


def test_tee_writes_and_flushes_all_streams() -> None:
    class Stream:
        def __init__(self):
            self.value = ""
            self.flushed = False

        def write(self, data):
            self.value += data

        def flush(self):
            self.flushed = True

    first, second = Stream(), Stream()
    tee = iptv_ops.Tee((first, second))
    assert tee.write("abc") == 3
    tee.flush()
    assert first.value == second.value == "abc"
    assert first.flushed is second.flushed is True
