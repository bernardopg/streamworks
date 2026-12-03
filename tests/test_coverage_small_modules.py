"""Ramos de borda dos módulos pequenos que a suíte principal não exercitava."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

import iptv_diagnostics
import iptv_live
import iptv_predictive
import iptv_qos
import iptv_vod
from iptv_playback_headers import playback_headers


def test_live_guide_report_uses_explicit_reports_dir(tmp_path):
    assert iptv_live.load_live_guide_report("2026-12-02", tmp_path) == {}
    report = tmp_path / "2026-12-02" / "live_guide.json"
    report.parent.mkdir()
    report.write_text(json.dumps({"channels": 3}), encoding="utf-8")
    assert iptv_live.load_live_guide_report("2026-12-02", tmp_path) == {"channels": 3}


def test_prediction_report_uses_explicit_reports_dir(tmp_path):
    assert iptv_predictive.load_prediction_report("2026-12-02", tmp_path) == {}


def test_kodi_stream_headers_drop_unsafe_nested_headers():
    headers = playback_headers(
        [
            "#KODIPROP:inputstream.adaptive.stream_headers="
            "User-Agent=Player&X-Unknown=1&Referer=https%3A%2F%2Fsite.example%2F"
        ]
    )
    assert headers == {"User-Agent": "Player", "Referer": "https://site.example/"}


@pytest.mark.parametrize("module", [iptv_qos, iptv_predictive])
def test_history_skips_archived_days_without_urls(tmp_path, module):
    for day, body in (
        ("2026-12-01", "#EXTM3U\n# só comentários\n\n"),
        ("2026-11-30", "#EXTM3U\nhttps://a.example/live.m3u8\n"),
    ):
        path = tmp_path / day / "functional.m3u"
        path.parent.mkdir()
        path.write_text(body, encoding="utf-8")
    history = module._load_historical_urls(tmp_path, "2026-12-02", 3)
    assert history == [{"https://a.example/live.m3u8"}]


def test_static_video_without_labels_keeps_structural_kind():
    entry = SimpleNamespace(
        source="lista",
        source_group="geral",
        url="https://cdn.example/arquivos/Algo.mp4",
        title="Algo",
        attrs={},
    )
    assert iptv_vod.classify_vod(entry) == iptv_vod.VodClassification(
        "movie", "static-video"
    )


def test_vod_database_refuses_corrupt_catalog(tmp_path, monkeypatch):
    real_connect = sqlite3.connect

    class Corrupt:
        def __init__(self, connection):
            self._connection = connection

        def execute(self, sql, *args):
            if sql.startswith("PRAGMA integrity_check"):
                return SimpleNamespace(fetchone=lambda: ("page 2 corrompida",))
            return self._connection.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._connection, name)

    monkeypatch.setattr(
        iptv_vod.sqlite3, "connect", lambda path: Corrupt(real_connect(path))
    )
    target = tmp_path / "vod.db"
    with pytest.raises(RuntimeError, match="catálogo VOD inválido: page 2"):
        iptv_vod.build_vod_database([], target)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_slos_ignore_non_object_files(tmp_path):
    path = tmp_path / "slo.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert iptv_diagnostics.load_slos(path) == iptv_diagnostics.DEFAULT_SLOS


def test_api_stage_counts_requests_without_duration():
    report = iptv_diagnostics.build_api_stage(
        [
            {"stage": "api", "path": "/api/state", "duration_ms": 12},
            {"stage": "api", "path": "/api/state", "ok": False},
        ]
    )
    endpoint = report.metrics["endpoints"]["/api/state"]
    assert endpoint["requests"] == 2
    assert endpoint["failures"] == 1


def test_cache_stage_ignores_catalog_statuses_other_than_200_and_304():
    report = iptv_diagnostics.build_cache_stage(
        [
            {"stage": "api", "path": "/api/catalog", "status": 304},
            {"stage": "api", "path": "/api/catalog-v2/chunk", "status": 500},
            {"stage": "api", "path": "/api/catalog", "status": 200},
        ]
    )
    assert report.metrics["hits"] == 1
    assert report.metrics["misses"] == 1


def test_snapshot_facts_without_hash_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_diagnostics, "PLAYLISTS_DIR", tmp_path)
    (tmp_path / "current.json").write_text(
        json.dumps({"run_id": "r1", "sha256": "não é dict"}), encoding="utf-8"
    )
    facts = iptv_diagnostics.snapshot_facts()
    assert facts["run_id"] == "r1"
    assert "snapshot_files" not in facts
    assert facts["snapshot_local"] is False
