"""P4-FEAT-020: detecção de livestreams e guia dinâmico."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import patch

from conftest import make_m3u
import iptv_live
import iptv_pipeline
from iptv_pipeline import Entry, build_stats, validate_playlist


def _entry(title: str, url: str, group: str = "TV", tvg_id: str = "") -> Entry:
    return Entry(
        source="src",
        source_url="https://sources.example/list.m3u",
        source_group=group,
        source_notes="",
        url=url,
        title=title,
        attrs={"tvg-id": tvg_id, "group-title": group}
        if tvg_id
        else {"group-title": group},
        extra=[],
        raw_extinf=f'#EXTINF:-1 tvg-id="{tvg_id}" group-title="{group}",{title}',
    )


class TestLiveGuideReport:
    def test_detects_live_candidates_and_builds_rolling_guide(self):
        now = datetime(2026, 5, 28, 19, 20, tzinfo=timezone.utc)
        live = _entry(
            "Globo SP Ao Vivo - Futebol",
            "https://cdn.example/globo/live.m3u8",
            "Esportes",
            "globo-sp",
        )
        vod = _entry(
            "Filme VOD 2024", "https://cdn.example/movie.mp4", "Movies", "movie"
        )
        backup = _entry(
            "Globo SP backup",
            "https://backup.example/globo/live.m3u8",
            "Esportes",
            "globo-sp",
        )

        report = iptv_live.build_live_guide_report(
            today="2026-05-28",
            results=[(vod, True, "ok"), (backup, True, "ok"), (live, True, "ok")],
            now=now,
            slot_minutes=60,
        )

        assert report["live_count"] == 2
        assert report["channels"] == 1
        assert report["categories"] == {"sports": 2}
        assert report["slots"][0]["starts_at"] == "2026-05-28T19:00:00+00:00"
        assert (
            report["slots"][0]["programs"][0]["title"] == "Globo SP Ao Vivo - Futebol"
        )
        assert report["slots"][0]["programs"][0]["alternatives"] == [backup.url]
        assert all(
            "Filme" not in program["title"]
            for slot in report["slots"]
            for program in slot["programs"]
        )

    def test_write_live_playlist_preserves_only_live_valid_streams(self, project_env):
        live = _entry(
            "Band News Live", "https://cdn.example/band/live.m3u8", "News", "band-news"
        )
        vod = _entry(
            "Série Episódio 1", "https://cdn.example/serie.mp4", "Series", "serie"
        )
        report = iptv_live.build_live_guide_report(
            today="2026-05-28",
            results=[(live, True, "ok"), (vod, True, "ok")],
            now=datetime(2026, 5, 28, 20, 0, tzinfo=timezone.utc),
        )

        out = iptv_live.write_live_playlist(
            report,
            [(live, True, "ok"), (vod, True, "ok")],
            project_env["current"] / "live.m3u",
        )

        content = out.read_text(encoding="utf-8")
        assert "Band News Live" in content
        assert live.url in content
        assert vod.url not in content
        assert "#EXTGRP:Live sports/news guide" in content


class TestLiveGuideIntegration:
    def test_validate_playlist_writes_live_guide_report_playlist_and_latest_metrics(
        self, project_env
    ):
        current = project_env["current"]
        current.joinpath("normalized.m3u").write_text(
            make_m3u(
                (
                    "globo",
                    "Globo Ao Vivo Futebol",
                    "https://cdn.example/globo/live.m3u8",
                ),
                ("filme", "Filme VOD", "https://cdn.example/filme.mp4"),
            ),
            encoding="utf-8",
        )

        def fake_timed(url, timeout, user_agent, *, auth=None, limiter=None):
            return True, "http=200", 200.0

        with patch.object(
            iptv_pipeline, "validate_stream_timed", side_effect=fake_timed
        ):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=1, use_cache=False
            )

        today = iptv_pipeline.today_str()
        live_path = project_env["reports"] / today / "live_guide.json"
        live_playlist = current / "live.m3u"
        live_json = json.loads(live_path.read_text(encoding="utf-8"))
        stats = build_stats()

        assert report["live_guide"]["live_count"] == 1
        assert report["live_playlist"] == str(live_playlist)
        assert live_json["live_count"] == 1
        assert live_playlist.exists()
        assert "Globo Ao Vivo Futebol" in live_playlist.read_text(encoding="utf-8")
        assert stats["metrics"]["live_channels"] == 1
        assert stats["metrics"]["live_programs_now"] == 1
