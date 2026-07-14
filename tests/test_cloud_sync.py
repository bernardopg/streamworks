"""Contratos do bundle de sincronização cloud/rclone."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

import iptv_ops


def _patch_sync_paths(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    monkeypatch.setattr(iptv_ops, "ROOT", root)
    monkeypatch.setattr(iptv_ops, "CURRENT_DIR", root / "playlists" / "current")
    monkeypatch.setattr(iptv_ops, "DASHBOARD_DIR", root / "data" / "dashboard")


def test_cloud_sync_export_writes_manifest_and_core_files(tmp_path, monkeypatch):
    _patch_sync_paths(monkeypatch, tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "playlists" / "current").mkdir(parents=True)
    (tmp_path / "data" / "dashboard").mkdir(parents=True)
    (tmp_path / "config" / "sources.txt").write_text(
        "br|http://example.test/list.m3u|br|ok\n", encoding="utf-8"
    )
    (tmp_path / "config" / "filters.txt").write_text("# filtros\n", encoding="utf-8")
    (tmp_path / "playlists" / "current" / "functional.m3u").write_text(
        "#EXTM3U\n", encoding="utf-8"
    )
    (tmp_path / "playlists" / "current" / "qos_best.m3u").write_text(
        "#EXTM3U\n", encoding="utf-8"
    )
    (tmp_path / "data" / "dashboard" / "latest.json").write_text(
        '{"metrics": {}}\n', encoding="utf-8"
    )

    result = iptv_ops.create_cloud_sync_bundle(tmp_path / "out")
    bundle = Path(result["bundle"])

    assert bundle.exists()
    with zipfile.ZipFile(bundle) as zf:
        names = set(zf.namelist())
        assert "sync-manifest.json" in names
        assert "config/sources.txt" in names
        assert "config/filters.txt" in names
        assert "playlists/current/functional.m3u" in names
        assert "playlists/current/qos_best.m3u" in names
        assert "data/dashboard/latest.json" in names
        manifest = json.loads(zf.read("sync-manifest.json"))

    assert manifest["schema"] == "iptv-cloud-sync/v1"
    assert manifest["files"]["config/sources.txt"]["sha256"]
    assert result["files"] == len(manifest["files"])


def test_cloud_sync_import_rejects_zip_slip(tmp_path, monkeypatch):
    _patch_sync_paths(monkeypatch, tmp_path)
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../evil.txt", "owned")

    with pytest.raises(ValueError, match="caminho inseguro"):
        iptv_ops.import_cloud_sync_bundle(bad_zip)

    assert not (tmp_path.parent / "evil.txt").exists()


def test_cloud_sync_push_builds_rclone_copy_command(tmp_path, monkeypatch):
    _patch_sync_paths(monkeypatch, tmp_path)
    bundle = tmp_path / "bundle.zip"
    bundle.write_text("fake", encoding="utf-8")
    calls = []

    def fake_run(cmd, capture_output, text, check):
        calls.append(cmd)

        class Proc:
            returncode = 0
            stdout = "ok"
            stderr = ""

        return Proc()

    monkeypatch.setattr(iptv_ops.subprocess, "run", fake_run)
    result = iptv_ops.push_cloud_sync_bundle("remote:iptv", bundle, dry_run=True)

    assert calls == [["rclone", "copy", str(bundle), "remote:iptv", "--dry-run"]]
    assert result["remote"] == "remote:iptv"
    assert result["dry_run"] is True
