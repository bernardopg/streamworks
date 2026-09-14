"""P4-FEAT-019: testes de QoS/clustering e playlist recomendada."""

from __future__ import annotations

import json
from unittest.mock import patch


from conftest import make_m3u
import iptv_pipeline
import iptv_qos
from iptv_pipeline import Entry, ValidationCache, build_stats, validate_playlist


def _entry(title: str, url: str, source: str = "src", tvg_id: str = "") -> Entry:
    return Entry(
        source=source,
        source_url=f"https://sources.example/{source}.m3u",
        source_group="test",
        source_notes="",
        url=url,
        title=title,
        attrs={"tvg-id": tvg_id} if tvg_id else {},
        extra=[],
        raw_extinf=f'#EXTINF:-1 tvg-id="{tvg_id}",{title}'
        if tvg_id
        else f"#EXTINF:-1,{title}",
    )


class TestQosReport:
    def test_scores_valid_streams_and_recommends_best_duplicate_by_qos(
        self, project_env
    ):
        old_archive = project_env["archive"] / "2026-05-27"
        old_archive.mkdir(parents=True)
        (old_archive / "functional.m3u").write_text(
            "#EXTM3U\n#EXTINF:-1,Canal A\nhttp://fast.example/a.m3u8\n",
            encoding="utf-8",
        )

        fast = _entry(
            "Canal A HD", "http://fast.example/a.m3u8", source="fast", tvg_id="canal-a"
        )
        slow = _entry(
            "Canal A SD", "http://slow.example/a.m3u8", source="slow", tvg_id="canal-a"
        )
        dead = _entry("Canal Morto", "http://dead.example/a.m3u8", source="dead")

        report = iptv_qos.build_qos_report(
            today="2026-05-28",
            results=[(fast, True, "ok"), (slow, True, "ok"), (dead, False, "timeout")],
            latency_map={fast.url: 300.0, slow.url: 6000.0},
            reports_dir=project_env["reports"],
            archive_dir=project_env["archive"],
            history_days=3,
        )

        assert report["scored"] == 2
        assert report["with_latency"] == 2
        assert report["history_days_used"] == 1
        assert report["tiers"] == {"excellent": 1, "good": 0, "marginal": 0, "poor": 1}
        assert report["streams"][0]["url"] == fast.url
        assert report["recommendations"][0]["best_url"] == fast.url
        assert report["recommendations"][0]["candidates"] == 2
        assert report["recommendations"][0]["alternatives"] == [slow.url]

    def test_write_qos_playlist_preserves_extinf_and_deduplicates_best_urls(
        self, project_env
    ):
        fast = _entry(
            "Canal A HD", "http://fast.example/a.m3u8", source="fast", tvg_id="canal-a"
        )
        slow = _entry(
            "Canal A SD", "http://slow.example/a.m3u8", source="slow", tvg_id="canal-a"
        )
        solo = _entry(
            "Canal B", "http://solo.example/b.m3u8", source="solo", tvg_id="canal-b"
        )
        report = {
            "recommendations": [
                {"best_url": fast.url, "qos_score": 92.5, "tier": "excellent"},
                {"best_url": solo.url, "qos_score": 70.0, "tier": "good"},
            ]
        }

        out = iptv_qos.write_qos_playlist(
            report=report,
            results=[(slow, True, "ok"), (fast, True, "ok"), (solo, True, "ok")],
            output_path=project_env["current"] / "qos_best.m3u",
        )

        content = out.read_text(encoding="utf-8")
        assert content.startswith("#EXTM3U")
        assert fast.raw_extinf in content
        assert solo.raw_extinf in content
        assert slow.url not in content
        assert "#EXTGRP:QoS excellent score=92.5" in content
        assert content.count("http://") == 2

    def test_does_not_merge_materially_distinct_titles_with_same_tvg_id(
        self, project_env
    ):
        sp = _entry("Globo SP HD", "http://sp.example/live.m3u8", tvg_id="globo")
        rio = _entry("Globo Rio HD", "http://rio.example/live.m3u8", tvg_id="globo")
        report = iptv_qos.build_qos_report(
            today="2026-05-28",
            results=[(sp, True, "ok"), (rio, True, "ok")],
            latency_map={},
            reports_dir=project_env["reports"],
            archive_dir=project_env["archive"],
        )
        assert report["ambiguous_tvg_ids"] == ["globo"]
        assert len(report["recommendations"]) == 2
        assert all(
            item["channel_strategy"] == "composite" for item in report["streams"]
        )

    def test_load_qos_report_returns_empty_on_missing_or_invalid_json(
        self, project_env
    ):
        assert iptv_qos.load_qos_report("2026-05-28", project_env["reports"]) == {}
        day = project_env["reports"] / "2026-05-28"
        day.mkdir(parents=True)
        (day / "qos.json").write_text("{broken", encoding="utf-8")
        assert iptv_qos.load_qos_report("2026-05-28", project_env["reports"]) == {}

    def test_qos_helpers_default_io_and_playlist_fallback(
        self, project_env, monkeypatch
    ):
        assert iptv_qos._latency_score(None) is None
        assert iptv_qos._latency_score(0) == 100.0
        assert iptv_qos._latency_score(99_000) == 0.0
        assert iptv_qos._percentile([], 50) == 0.0
        assert iptv_qos._percentile([7.0], 95) == 7.0
        assert (
            iptv_qos._load_historical_urls(project_env["archive"], "inválida", 3) == []
        )

        monkeypatch.setattr(
            iptv_qos,
            "_pipeline_globals",
            lambda: (project_env["reports"], project_env["archive"]),
        )
        path = iptv_qos.write_qos_report({"scored": 4}, "2026-05-28")
        assert path.exists()
        assert iptv_qos.load_qos_report("2026-05-28") == {"scored": 4}

        entry = _entry("Fallback", "https://fallback.example/live.m3u8")
        entry.raw_extinf = ""
        monkeypatch.setattr(
            iptv_pipeline,
            "render_extinf",
            lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("falha")),
        )
        out = iptv_qos.write_qos_playlist(
            {
                "recommendations": [
                    None,
                    {"best_url": ""},
                    {
                        "best_url": entry.url,
                        "qos_score": 70,
                        "tier": "good",
                    },
                ]
            },
            [(entry, True, "ok")],
            project_env["current"] / "qos-fallback.m3u",
            run_id="run-qos",
        )
        content = out.read_text(encoding="utf-8")
        assert "# RUN_ID: run-qos" in content
        assert "#EXTINF:-1,Fallback" in content
        missing = iptv_qos.write_qos_playlist(
            {"recommendations": [{"best_url": "https://absent.test/x"}]},
            [],
            project_env["current"] / "qos-missing.m3u",
        )
        assert "absent.test" not in missing.read_text(encoding="utf-8")

    def test_qos_history_ignores_unreadable_day(self, tmp_path, monkeypatch):
        day = tmp_path / "2026-05-27"
        day.mkdir()
        path = day / "functional.m3u"
        path.write_text("https://example.test/live\n", encoding="utf-8")
        original = type(path).read_text

        def read_text(self, *args, **kwargs):
            if self == path:
                raise OSError("negado")
            return original(self, *args, **kwargs)

        monkeypatch.setattr(type(path), "read_text", read_text)
        assert iptv_qos._load_historical_urls(tmp_path, "2026-05-28", 1) == []

    def test_build_stats_includes_qos_summary_for_dashboard_latest_json(
        self, project_env
    ):
        today = iptv_pipeline.today_str()
        day = project_env["reports"] / today
        day.mkdir(parents=True)
        (day / "qos.json").write_text(
            json.dumps(
                {
                    "scored": 2,
                    "with_latency": 2,
                    "tiers": {"excellent": 1, "good": 1, "marginal": 0, "poor": 0},
                    "recommendations": [{"best_url": "http://fast.example/a.m3u8"}],
                }
            ),
            encoding="utf-8",
        )

        stats = build_stats()

        assert stats["qos"]["scored"] == 2
        assert stats["metrics"]["qos_recommendations"] == 1
        assert stats["metrics"]["qos_excellent"] == 1


class TestQosValidationIntegration:
    def test_validate_playlist_writes_qos_report_playlist_and_latency_cache(
        self, project_env
    ):
        current = project_env["current"]
        urls = [
            "http://fast.example/a.m3u8",
            "http://slow.example/a.m3u8",
            "http://dead.example/a.m3u8",
        ]
        (current / "normalized.m3u").write_text(
            make_m3u(
                ("canal-a", "Canal A HD", urls[0]),
                ("canal-a", "Canal A SD", urls[1]),
                ("dead", "Canal Morto", urls[2]),
            ),
            encoding="utf-8",
        )

        def fake_timed(url, timeout, user_agent, *, auth=None, limiter=None):
            if "dead" in url:
                return False, "timeout", 9000.0
            if "fast" in url:
                return True, "http=200", 300.0
            return True, "http=200", 6000.0

        cache = ValidationCache(path=project_env["cache"])
        with (
            patch.object(
                iptv_pipeline, "validate_stream_timed", side_effect=fake_timed
            ),
            patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
        ):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=True
            )

        today = iptv_pipeline.today_str()
        validation_path = project_env["reports"] / today / "validation.json"
        qos_path = project_env["reports"] / today / "qos.json"
        qos_playlist = current / "qos_best.m3u"
        validation_json = json.loads(validation_path.read_text(encoding="utf-8"))
        qos_json = json.loads(qos_path.read_text(encoding="utf-8"))

        assert report["qos"]["scored"] == 2
        assert report["qos_playlist"] == str(qos_playlist)
        assert validation_json["qos"]["scored"] == 2
        assert validation_json["qos_playlist"] == str(qos_playlist)
        assert qos_json["recommendations"][0]["best_url"] == urls[0]
        assert qos_playlist.exists()
        playlist_content = qos_playlist.read_text(encoding="utf-8")
        assert urls[0] in playlist_content
        assert urls[1] not in playlist_content
        assert cache.get_latency(urls[0]) == 300.0


def test_qos_cold_start_cannot_reach_excellent(tmp_path) -> None:
    """Sem histórico, disponibilidade neutra (50) trava o teto em 77.5 < 80.

    Documenta o quirk observado nos runs 2026-09-03/04 (excellent=0): não foi
    mudança de critério — o tier excellent exige histórico arquivado.
    """
    entry = _entry("Canal A", "http://fast.example/a.m3u8", tvg_id="CanalA.br")
    report = iptv_qos.build_qos_report(
        "2026-09-04",
        [(entry, True, "ok")],
        {"http://fast.example/a.m3u8": 100.0},
        reports_dir=tmp_path / "reports",
        archive_dir=tmp_path / "archive",
    )
    assert report["history_days_used"] == 0
    assert report["tiers"]["excellent"] == 0
    assert max(s["qos_score"] for s in report["streams"]) < 80.0
