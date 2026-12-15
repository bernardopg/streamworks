"""P1-TEST-002: Testes para validate_playlist() com validate_stream mockado."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from conftest import make_m3u
import iptv_pipeline
from iptv_catalog import CatalogStore
from iptv_pipeline import PipelineRun, pipeline_run, validate_playlist, ValidationCache

# ─────────────────────────────────── helpers ─────────────────────────────────

GOOD_URLS = [
    "http://live.provider.net/ch1.m3u8",
    "http://live.provider.net/ch2.m3u8",
    "http://live.provider.net/ch3.m3u8",
]
BAD_URLS = [
    "http://dead.provider.net/ch1.m3u8",
    "http://dead.provider.net/ch2.m3u8",
]


def _mock_validate(url, timeout, user_agent, *, auth=None, limiter=None):
    if "dead.provider" in url:
        return False, "http=404"
    return True, "http=200"


def _write_input(current: Path, urls: list[str]) -> Path:
    entries = [(f"id{i}", f"Canal {i}", u) for i, u in enumerate(urls, 1)]
    path = current / "normalized.m3u"
    path.write_text(make_m3u(*entries), encoding="utf-8")
    return path


class _FakeHttpResponse:
    def __init__(self, code: int) -> None:
        self.code = code
        self.bytes_read = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def getcode(self) -> int:
        return self.code

    def read(self, size: int) -> bytes:
        self.bytes_read += size
        return b"x"


def test_validate_stream_uses_stdlib_when_external_probes_are_absent():
    response = _FakeHttpResponse(200)
    opener = Mock()
    opener.open.return_value = response

    with (
        patch.object(iptv_pipeline.shutil, "which", return_value=None),
        patch.object(iptv_pipeline, "_build_urllib_opener", return_value=opener),
    ):
        ok, detail = iptv_pipeline.validate_stream(
            "https://example.test/live.m3u8",
            timeout=3,
            user_agent="StreamWorks-Test",
        )

    assert ok is True
    assert detail == "http=200 (urllib)"
    assert response.bytes_read == 1
    request = opener.open.call_args.args[0]
    assert request.get_header("User-agent") == "StreamWorks-Test"


def test_validate_stream_reports_stdlib_network_errors():
    opener = Mock()
    opener.open.side_effect = OSError("network unavailable")

    with (
        patch.object(iptv_pipeline.shutil, "which", return_value=None),
        patch.object(iptv_pipeline, "_build_urllib_opener", return_value=opener),
    ):
        ok, detail = iptv_pipeline.validate_stream(
            "https://example.test/live.m3u8",
            timeout=3,
            user_agent="StreamWorks-Test",
        )

    assert ok is False
    assert detail == "urllib=network unavailable"


# ──────────────────────────────── testes básicos ──────────────────────────────


class TestValidatePlaylistBasic:
    def test_all_pass(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        assert report["valid"] == len(GOOD_URLS)
        assert report["invalid"] == 0
        assert report["total_checked"] == len(GOOD_URLS)

    def test_some_fail(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS + BAD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        assert report["valid"] == len(GOOD_URLS)
        assert report["invalid"] == len(BAD_URLS)

    def test_all_fail(self, project_env):
        current = project_env["current"]
        _write_input(current, BAD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        assert report["valid"] == 0
        assert report["invalid"] == len(BAD_URLS)

    def test_empty_playlist(self, project_env):
        current = project_env["current"]
        path = current / "normalized.m3u"
        path.write_text("#EXTM3U\n", encoding="utf-8")

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(path, timeout=5, workers=1, use_cache=False)

        assert report["valid"] == 0
        assert report["total_checked"] == 0

    def test_limit_respected(self, project_env):
        current = project_env["current"]
        urls = [f"http://stream.example.com/ch{i}.m3u8" for i in range(10)]
        _write_input(current, urls)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u",
                timeout=5,
                workers=2,
                limit=4,
                use_cache=False,
            )

        assert report["total_checked"] == 4

    def test_active_validation_reports_bounded_inflight(self, project_env):
        current = project_env["current"]
        urls = [f"http://stream.example.com/ch{i}.m3u8" for i in range(10)]
        _write_input(current, urls)

        with (
            patch.object(iptv_pipeline, "DEFAULT_VALIDATION_INFLIGHT_FACTOR", 1),
            patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate),
        ):
            report = validate_playlist(
                current / "normalized.m3u",
                timeout=5,
                workers=2,
                use_cache=False,
            )

        assert report["total_checked"] == 10
        assert report["max_inflight"] == 2
        assert report["validation_inflight_factor"] == 1


# ─────────────────────────────── outputs gerados ─────────────────────────────


class TestValidateOutputFiles:
    def test_functional_m3u_written(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS + BAD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        functional = current / "functional.m3u"
        assert functional.exists(), "functional.m3u deve ser criado"
        content = functional.read_text(encoding="utf-8")
        # Streams válidos aparecem no arquivo
        for url in GOOD_URLS:
            assert url in content
        # Streams inválidos não aparecem
        for url in BAD_URLS:
            assert url not in content

    def test_validation_report_json_written(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        today = iptv_pipeline.today_str()
        report_path = project_env["reports"] / today / "validation.json"
        assert report_path.exists(), "validation.json deve ser criado"
        data = json.loads(report_path.read_text(encoding="utf-8"))
        assert data["valid"] == report["valid"]
        assert data["invalid"] == report["invalid"]

    def test_ranking_csv_written(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS + BAD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        today = iptv_pipeline.today_str()
        csv_path = project_env["reports"] / today / "ranking.csv"
        assert csv_path.exists(), "ranking.csv deve ser criado"
        lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
        assert lines[0].startswith("source"), "CSV deve ter header"
        assert "unique_valid_contribution" in lines[0]
        assert "probe_cost_per_fresh_valid_seconds" in lines[0]
        assert "status_churn_30d_pct" in lines[0]
        assert len(lines) >= 2

    def test_report_has_source_ranking(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS + BAD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        assert "source_ranking" in report
        assert len(report["source_ranking"]) > 0
        row = report["source_ranking"][0]
        assert all(
            k in row
            for k in (
                "source",
                "total",
                "valid",
                "invalid",
                "success_rate",
                "unique_valid_contribution",
                "stability_30d_pct",
                "status_churn_30d_pct",
                "probe_cost_per_fresh_valid_seconds",
            )
        )

    def test_top_failures_in_report(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS + BAD_URLS)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        assert "top_failures" in report
        # Deve ter pelo menos uma razão de falha (http=404)
        assert len(report["top_failures"]) >= 1
        assert report["top_failures"][0]["count"] == len(BAD_URLS)

    def test_resource_sampler_records_peak_queue_and_ffmpeg_metrics(self, monkeypatch):
        snapshots = iter(
            [
                {
                    "open_fds": 10,
                    "ffmpeg_processes": 1,
                    "active_probes": 2,
                    "queued_probes": 5,
                },
                {
                    "open_fds": 14,
                    "ffmpeg_processes": 3,
                    "active_probes": 3,
                    "queued_probes": 0,
                },
            ]
        )
        monkeypatch.setattr(
            iptv_pipeline,
            "_validation_resource_snapshot",
            lambda **_kwargs: next(snapshots),
        )
        sampler = iptv_pipeline._ValidationResourceSampler(interval_seconds=0)

        sampler.sample(active_probes=2, queued_probes=5, force=True)
        sampler.sample(active_probes=3, queued_probes=0, force=True)
        summary = sampler.summary()

        assert len(summary["samples"]) == 2
        assert summary["maxima"] == {
            "open_fds": 14,
            "ffmpeg_processes": 3,
            "active_probes": 3,
            "queued_probes": 5,
        }

    def test_resource_sampler_keeps_late_peak_after_series_limit(self, monkeypatch):
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_RESOURCE_MAX_SAMPLES", 2)
        snapshots = iter(
            [
                {"open_fds": 10},
                {"open_fds": 12},
                {"open_fds": 99},
            ]
        )
        monkeypatch.setattr(
            iptv_pipeline,
            "_validation_resource_snapshot",
            lambda **_kwargs: next(snapshots),
        )
        sampler = iptv_pipeline._ValidationResourceSampler(interval_seconds=0)

        sampler.sample(active_probes=0, queued_probes=2)
        sampler.sample(active_probes=1, queued_probes=1)
        sampler.sample(active_probes=0, queued_probes=0, force=True)
        summary = sampler.summary()

        assert len(summary["samples"]) == 2
        assert summary["sample_count"] == 3
        assert summary["samples_truncated"] is True
        assert summary["maxima"]["open_fds"] == 99
        assert summary["samples"][-1]["open_fds"] == 99

    def test_resource_signal_is_conditional_and_sanitized(self):
        assert iptv_pipeline._validation_resource_signal([("http=404", 1)]) is None

        signal = iptv_pipeline._validation_resource_signal(
            [("Error while filtering: Resource temporarily unavailable", 1)]
        )

        assert signal is not None
        assert signal["open_fds"] > 0
        assert signal["open_sockets"] >= 0
        assert all("url" not in key for key in signal)


# ──────────────────────────────────── cache ──────────────────────────────────


class TestValidateCache:
    def test_cache_hit_skips_retest(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS)
        call_count = 0

        def counting_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            nonlocal call_count
            call_count += 1
            return True, "http=200"

        cache = ValidationCache(path=project_env["cache"])
        for url in GOOD_URLS:
            cache.set(url, True, "pre-cached")

        with (
            patch.object(iptv_pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 0.0),
            patch.object(
                iptv_pipeline, "validate_stream", side_effect=counting_validate
            ),
            patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
        ):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=True
            )

        assert call_count == 0, (
            "validate_stream não deve ser chamado para URLs em cache"
        )
        assert report["cache_hits"] == len(GOOD_URLS)
        assert report["valid"] == len(GOOD_URLS)
        assert report["fresh_tested"] == 0
        assert report["cached_valid"] == len(GOOD_URLS)

    def test_full_mode_retests_cached_invalid_entries(self, project_env):
        current = project_env["current"]
        url = "https://recovered.example/live.m3u8"
        _write_input(current, [url])
        calls: list[str] = []

        def recovered_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            calls.append(url)
            return True, "http=200"

        cache = ValidationCache(path=project_env["cache"])
        cache.set(url, False, "preflight_http=403; failure=auth")
        with (
            patch.object(iptv_pipeline, "DEFAULT_CACHE_REUSE_INVALID", False),
            patch.object(iptv_pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 0.0),
            patch.object(
                iptv_pipeline, "validate_stream", side_effect=recovered_validate
            ),
            patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
        ):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=1, use_cache=True
            )

        assert calls == [url]
        assert report["cache_hits"] == 0
        assert report["fresh_tested"] == 1
        assert report["fresh_valid"] == 1
        assert report["valid"] == 1

    def test_cache_revalidation_sample_tests_cached_entries(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS)
        calls: list[str] = []

        def recording_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            calls.append(url)
            return True, "http=200"

        cache = ValidationCache(path=project_env["cache"])
        for url in GOOD_URLS:
            cache.set(url, True, "pre-cached")

        with (
            patch.object(iptv_pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 100.0),
            patch.object(
                iptv_pipeline, "validate_stream", side_effect=recording_validate
            ),
            patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
        ):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=True
            )

        assert sorted(calls) == sorted(GOOD_URLS)
        assert report["cache_hits"] == 0
        assert report["fresh_tested"] == len(GOOD_URLS)
        assert report["fresh_valid"] == len(GOOD_URLS)
        assert report["cached_valid"] == 0
        assert report["cache_revalidation"] == {
            "enabled": True,
            "sample_pct": 100.0,
            "selected": len(GOOD_URLS),
            "tested": len(GOOD_URLS),
            "valid": len(GOOD_URLS),
            "invalid": 0,
            "priority_selected": len(GOOD_URLS),
        }

    def test_cache_adaptation_shortens_only_degraded_hosts(self, project_env):
        cache = ValidationCache(path=project_env["cache"])
        cache.set("https://degraded.example/live.m3u8", True, "ok")
        cache.set("https://healthy.example/live.m3u8", True, "ok")

        changed = cache.shorten_valid_hosts({"degraded.example"}, ttl_seconds=0)

        assert changed == 1
        assert cache.get("https://degraded.example/live.m3u8") is None
        assert cache.get("https://healthy.example/live.m3u8") is not None

    def test_nocache_always_tests(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS)
        call_count = 0

        def counting_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            nonlocal call_count
            call_count += 1
            return True, "http=200"

        with patch.object(
            iptv_pipeline, "validate_stream", side_effect=counting_validate
        ):
            validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

        assert call_count == len(GOOD_URLS)

    def test_results_written_to_cache(self, project_env, monkeypatch):
        current = project_env["current"]
        _write_input(current, GOOD_URLS + BAD_URLS)
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_CACHE_FLUSH_BATCH_SIZE", 1)

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=True
            )

        assert report["async_http"]["cache_checkpoint_flushes"] == len(
            GOOD_URLS + BAD_URLS
        )
        cache = ValidationCache(path=project_env["cache"])
        for url in GOOD_URLS:
            result = cache.get(url)
            assert result is not None and result[0] is True, (
                f"{url} deve estar em cache como válido"
            )
        for url in BAD_URLS:
            result = cache.get(url)
            assert result is not None and result[0] is False, (
                f"{url} deve estar em cache como inválido"
            )

    def test_cache_miss_tested(self, project_env):
        current = project_env["current"]
        urls = GOOD_URLS[:2]
        _write_input(current, urls)
        tested = []

        def recording_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            tested.append(url)
            return True, "http=200"

        with patch.object(
            iptv_pipeline, "validate_stream", side_effect=recording_validate
        ):
            validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=True
            )

        assert sorted(tested) == sorted(urls)


# ──────────────────────────── robustez (erros em validate_stream) ─────────────


class TestValidateRobustness:
    def test_exception_in_validate_stream_counted_as_invalid(self, project_env):
        current = project_env["current"]
        _write_input(current, GOOD_URLS[:2])

        def exploding_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            raise ConnectionResetError("connection reset")

        with patch.object(
            iptv_pipeline, "validate_stream", side_effect=exploding_validate
        ):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=1, use_cache=False
            )

        assert report["invalid"] == 2
        assert report["valid"] == 0

    def test_missing_input_raises(self, project_env):
        current = project_env["current"]
        missing = current / "nao_existe.m3u"

        with pytest.raises(FileNotFoundError):
            validate_playlist(missing, timeout=5, workers=1, use_cache=False)

    def test_fallback_to_master_when_normalized_missing(self, project_env):
        current = project_env["current"]
        master = current / "master.m3u"
        master.write_text(make_m3u(("id1", "Canal", GOOD_URLS[0])), encoding="utf-8")

        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(None, timeout=5, workers=1, use_cache=False)

        assert report["total_checked"] == 1


class TestValidateSpeedFeatures:
    def test_host_prefilter_skips_dead_high_volume_host(self, project_env):
        current = project_env["current"]
        dead_urls = [f"http://dead.big.provider.net/ch{i}.m3u8" for i in range(10)]
        good_urls = [f"http://live.good.provider.net/ch{i}.m3u8" for i in range(2)]
        _write_input(current, dead_urls + good_urls)
        calls: list[str] = []

        def selective_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            calls.append(url)
            if urlparse(url).hostname == "dead.big.provider.net":
                return False, "http=404"
            return True, "http=200"

        with (
            patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER", True),
            patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_MIN_URLS", 5),
            patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_SAMPLE", 3),
            patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT", 1.0),
            patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_TIMEOUT", 2),
            patch.object(
                iptv_pipeline, "validate_stream", side_effect=selective_validate
            ),
        ):
            report = validate_playlist(
                current / "normalized.m3u",
                timeout=5,
                workers=2,
                use_cache=False,
            )

        assert report["host_prefilter_skipped"] == len(dead_urls)
        assert report["valid"] == len(good_urls)
        assert report["invalid"] == 0
        assert report["not_tested"] == len(dead_urls)
        assert len(calls) == 3 + len(good_urls)

    def test_prefilter_threshold_fits_the_real_catalog(self):
        """Limiar acima do maior host transforma o prefiltro em código morto.

        Em 2026-08-03 o catálogo tinha 5341 hosts, o maior com 442 URLs e apenas
        8 acima de 150. Com o padrão anterior (5000) todo run de produção
        reportava ``host_prefilter_skipped: 0``.
        """
        assert iptv_pipeline.DEFAULT_HOST_PREFILTER_MIN_URLS <= 442


# ─────────────────────────── F1: circuit-breaker por host ──────────────────────


def test_is_host_down_failure_classifies_connection_vs_http():
    assert iptv_pipeline._is_host_down_failure("timeout")
    assert iptv_pipeline._is_host_down_failure("preflight_timeout")
    assert iptv_pipeline._is_host_down_failure("preflight_http=000")
    assert iptv_pipeline._is_host_down_failure("exception: Connection refused")
    # respostas HTTP reais provam que o host vive
    assert not iptv_pipeline._is_host_down_failure("http=404")
    assert not iptv_pipeline._is_host_down_failure("http=200")


def _mock_dead_host(
    url, timeout, user_agent, *, auth=None, limiter=None, preflighted=False
):
    return False, "timeout"


def test_circuit_breaker_trips_and_skips_dead_host(project_env):
    current = project_env["current"]
    dead = [f"http://dead.provider.net/ch{i}.m3u8" for i in range(8)]
    _write_input(current, dead)

    with (
        patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_dead_host),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 3),
    ):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=1, use_cache=False
        )

    assert report["valid"] == 0
    assert report["circuit_skipped"] >= 1
    assert report["circuit_tripped_hosts"] == ["dead.provider.net"]


def test_circuit_breaker_stays_closed_on_http_errors(project_env):
    current = project_env["current"]
    # 404 é resposta rápida: host vivo, circuito nunca abre.
    urls = [f"http://dead.provider.net/ch{i}.m3u8" for i in range(8)]
    _write_input(current, urls)

    with (
        patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 3),
    ):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=1, use_cache=False
        )

    assert report["circuit_skipped"] == 0
    assert report["circuit_tripped_hosts"] == []


def test_source_ranking_excludes_untested_circuit_skips(project_env):
    current = project_env["current"]
    urls = [
        "http://alive.provider.net/live.m3u8",
        "http://skipped.provider.net/live.m3u8",
    ]
    _write_input(current, urls)

    def classify(url, *_args, **_kwargs):
        if "skipped" in url:
            return False, "[circuit-breaker] host=skipped.provider.net down"
        return True, "ok"

    with patch.object(iptv_pipeline, "validate_stream", side_effect=classify):
        report = validate_playlist(
            current / "normalized.m3u", timeout=2, workers=1, use_cache=False
        )

    row = report["source_ranking"][0]
    assert {
        key: row[key]
        for key in (
            "source",
            "total",
            "tested",
            "not_tested",
            "valid",
            "invalid",
            "success_rate",
        )
    } == {
        "source": "normalized",
        "total": 2,
        "tested": 1,
        "not_tested": 1,
        "valid": 1,
        "invalid": 0,
        "success_rate": 100.0,
    }
    assert row["fresh_tested"] == 1
    assert row["fresh_valid"] == 1
    assert row["cached_valid"] == 0
    assert row["unique_streams"] == 2
    assert row["host_diversity"] == 2
    assert row["net_contribution"] == 1.0


def test_report_fresh_valid_is_not_shadowed_by_last_source_row(project_env):
    current = project_env["current"]
    playlist = current / "normalized.m3u"
    playlist.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 iptv-source="good-source",Good\n'
        "https://alive.provider.net/live.m3u8\n"
        '#EXTINF:-1 iptv-source="bad-source",Bad\n'
        "https://dead.provider.net/live.m3u8\n",
        encoding="utf-8",
    )

    with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
        report = validate_playlist(playlist, timeout=2, workers=1, use_cache=False)

    assert report["valid"] == 1
    assert report["fresh_valid"] == 1
    assert report["fresh_success_rate"] == 50.0


# ───────────────── proveniência e resiliência no catálogo ─────────────────


def _recording_cache(**overrides):
    cache = Mock()
    cache.get_many.return_value = {}
    cache.get.return_value = None
    cache.get_latency.return_value = None
    cache.maintain.return_value = {"removed": 0, "vacuum_pages": 0}
    cache.shorten_valid_hosts.return_value = 0
    for name, value in overrides.items():
        setattr(cache, name, value)
    return cache


def test_validate_playlist_records_provenance_in_catalog(project_env):
    current = project_env["current"]
    urls = GOOD_URLS + BAD_URLS
    _write_input(current, urls)

    run = PipelineRun.create([])
    with pipeline_run(run):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=False
        )

    assert report["total_checked"] == len(urls)
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        row = catalog.connection.execute(
            "SELECT COUNT(*) FROM validation_results"
        ).fetchone()
    assert row[0] == len(urls)


def test_validate_playlist_provenance_failure_is_not_fatal(project_env, monkeypatch):
    current = project_env["current"]
    _write_input(current, GOOD_URLS)
    warnings: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )

    def broken_preload(self, *_args, **_kwargs):
        raise RuntimeError("catálogo indisponível")

    monkeypatch.setattr(CatalogStore, "preload_identity_caches", broken_preload)

    run = PipelineRun.create([])
    with pipeline_run(run):
        with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
            report = validate_playlist(
                current / "normalized.m3u", timeout=5, workers=2, use_cache=False
            )

    assert report["valid"] == len(GOOD_URLS)
    assert any("nao foi possivel registrar validacao" in w for w in warnings)


def test_metrics_contract_violation_fails_validation(project_env, monkeypatch):
    current = project_env["current"]
    _write_input(current, GOOD_URLS)
    monkeypatch.setattr(
        iptv_pipeline,
        "_validation_metric_contract",
        lambda _report: {
            "schema": "streamworks-validation-metrics/v1",
            "valid": False,
            "errors": ["cache_hits negativo"],
        },
    )

    with pytest.raises(ValueError, match="contrato de métricas"):
        validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=False
        )


# ────────────────────── preflight HTTP assíncrono ──────────────────────


def test_preflight_batch_without_http_urls_stays_in_active_probe(
    project_env, monkeypatch
):
    current = project_env["current"]
    urls = ["rtsp://cam.invalid/stream1", "rtsp://cam.invalid/stream2"]
    _write_input(current, urls)

    batch_calls: list[list[str]] = []

    def recording_batch(**kwargs):
        batch_calls.append([pair[0] for pair in kwargs["urls"]])
        return {}, {}

    monkeypatch.setattr(iptv_pipeline, "run_http_validation_batch", recording_batch)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HTTP_PREFLIGHT_BATCH_SIZE", 1)
    warnings: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )
    with patch.object(iptv_pipeline.shutil, "which", return_value=None):
        report = validate_playlist(
            current / "normalized.m3u", timeout=2, workers=1, use_cache=False
        )

    assert batch_calls == []
    assert report["total_checked"] == 2
    assert any("sem URLs HTTP" in w for w in warnings)


def test_preflight_http_batch_failure_falls_back_to_active_probe(
    project_env, monkeypatch
):
    current = project_env["current"]
    urls = ["http://dead.invalid/a.m3u8", "http://dead.invalid/b.m3u8"]
    _write_input(current, urls)

    def exploding_batch(**_kwargs):
        raise RuntimeError("event loop quebrado")

    monkeypatch.setattr(iptv_pipeline, "run_http_validation_batch", exploding_batch)
    warnings: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )
    with patch.object(iptv_pipeline.shutil, "which", return_value=None):
        report = validate_playlist(
            current / "normalized.m3u", timeout=2, workers=1, use_cache=False
        )

    assert report["total_checked"] == 2
    assert report["async_http"]["batches"] == 0
    assert report["async_http"]["batch_timings"][0]["status"] == "fallback"
    assert any("indisponivel" in w for w in warnings)


# ───────────────────────── resiliência do cache ─────────────────────────


def test_cache_checkpoint_failure_disables_cache(project_env, monkeypatch):
    current = project_env["current"]
    _write_input(current, GOOD_URLS)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_CACHE_FLUSH_BATCH_SIZE", 1)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_CACHE_BATCHED", False)
    warnings: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )

    cache = _recording_cache(set=Mock(side_effect=RuntimeError("disco cheio")))
    with (
        patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
        patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate),
    ):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=True
        )

    assert report["valid"] == len(GOOD_URLS)
    assert any("erro gravando checkpoint" in w for w in warnings)
    cache.set.assert_called()


def test_cache_maintenance_failure_at_end_is_contained(project_env, monkeypatch):
    current = project_env["current"]
    _write_input(current, GOOD_URLS)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_CACHE_FLUSH_BATCH_SIZE", 1)
    warnings: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )

    cache = _recording_cache(
        maintain=Mock(
            side_effect=[
                {"removed": 0, "vacuum_pages": 0},
                RuntimeError("vacuo travou"),
            ]
        )
    )
    with (
        patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
        patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate),
    ):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=True
        )

    assert report["valid"] == len(GOOD_URLS)
    assert any("erro mantendo cache" in w for w in warnings)


# ─────────────────── classificação e contexto de entrada ───────────────────


def _entry(url: str, *, extra: list[str] | None = None) -> iptv_pipeline.Entry:
    return iptv_pipeline.Entry(
        source="s",
        source_url="https://fonte.test/lista.m3u",
        source_group="g",
        source_notes="",
        url=url,
        title="T",
        extra=extra or [],
    )


def test_entry_playback_headers_parse_safe_extras_only():
    entry = _entry(
        "https://stream.test/live",
        extra=[
            "#EXTVLCOPT:http-user-agent=AgenteDeTeste/1.0",
            "#EXTVLCOPT:http-extra-headers=Referer=https://origem.test",
            "#KODIPROP:inputstream.adaptive.stream_headers=Referer=https://origem2.test",
        ],
    )

    headers = iptv_pipeline.entry_playback_headers(entry)

    assert headers["User-Agent"] == "AgenteDeTeste/1.0"
    assert headers["Referer"] == "https://origem2.test"
    forbidden = {"Cookie", "Authorization", "Cookie2"}
    assert not forbidden & set(headers)


def test_entry_host_normalizes_and_tolerates_garbage():
    assert iptv_pipeline.entry_host(_entry("https://Host.Example:8443/live")) == (
        "host.example"
    )
    assert iptv_pipeline.entry_host(_entry("sem esquema")) == ""
    assert iptv_pipeline.entry_host(_entry("http://[::1/quebrada")) == ""


def test_classify_validation_outcome_buckets():
    entry = _entry("https://stream.test/live")
    drm_entry = _entry(
        "https://stream.test/drm",
        extra=["#KODIPROP:inputstream.adaptive.license_type=clearkey"],
    )
    classify = iptv_pipeline.classify_validation_outcome

    assert classify(entry, True, "http=200") == "functional"
    assert classify(drm_entry, False, "qualquer") == "unsupported_drm"
    assert (
        classify(entry, False, "[host-prefilter] host=h sample_success=0.00%")
        == "not_tested"
    )
    assert classify(entry, False, "http=429") == "transient"
    assert classify(entry, False, "http=401") == "auth_required"
    assert classify(entry, False, "http=403") == "headers_or_geo_blocked"
    assert classify(entry, False, "http=451 geo") == "geo_blocked"
    assert classify(entry, False, "html response recebida") == "content_invalid"
    assert classify(entry, False, "http=404") == "dead_http"
    assert classify(entry, False, "ffmpeg morreu") == "decoder_failure"
    assert classify(entry, False, "motivo desconhecido") == "other_failure"


def test_cache_read_failure_continues_without_cache(project_env, monkeypatch):
    current = project_env["current"]
    _write_input(current, GOOD_URLS)
    warnings: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )

    cache = _recording_cache(
        get_many=Mock(side_effect=RuntimeError("cache travado na leitura"))
    )
    with (
        patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
        patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate),
    ):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=True
        )

    assert report["valid"] == len(GOOD_URLS)
    assert any("erro lendo cache" in w for w in warnings)


def test_best_effort_summaries_never_break_validation(project_env, monkeypatch):
    current = project_env["current"]
    _write_input(current, GOOD_URLS)
    warnings: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )

    def broken_module(name: str):
        return type(name, (), {})

    def _boom(*_args, **_kwargs):
        raise RuntimeError("serviço auxiliar indisponível")

    for module, builder in (
        ("iptv_qos", "build_qos_report"),
        ("iptv_predictive", "build_prediction_report"),
        ("iptv_live", "build_live_guide_report"),
    ):
        broken = type(module, (), {})
        setattr(broken, builder, staticmethod(_boom))
        monkeypatch.setitem(iptv_pipeline.sys.modules, module, broken)

    with patch.object(iptv_pipeline, "validate_stream", side_effect=_mock_validate):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=False
        )

    assert report["valid"] == len(GOOD_URLS)
    assert report["qos"] == {}
    assert report["predictions"] == {}
    assert report["live_guide"] == {}
    assert any("analise de QoS falhou" in w for w in warnings)
    assert any("predicao de falha falhou" in w for w in warnings)
    assert any("guia live falhou" in w for w in warnings)


def test_normalize_playlist_drops_unusable_schemes_and_assets(project_env):
    current = project_env["current"]
    entries = [
        ("id1", "Bom", "https://stream.test/live.m3u8"),
        ("id2", "Esquema estranho", "ftp://arquivos.test/file.m3u8"),
        ("id3", "Asset de site", "https://site.test/logo.png"),
    ]
    (current / "master.m3u").write_text(make_m3u(*entries), encoding="utf-8")

    result = iptv_pipeline.normalize_playlist()

    normalized = (current / "normalized.m3u").read_text(encoding="utf-8")
    assert "stream.test" in normalized
    assert "ftp://" not in normalized
    assert "logo.png" not in normalized
    assert result["dropped"] >= 2
    assert result["dropped_non_stream"] == 1


def test_recover_failed_fetch_uses_mirror_and_gives_up_cleanly(project_env):
    today = iptv_pipeline.today_str()
    target = project_env["raw"] / "g" / "fonte.m3u"
    spec = iptv_pipeline.SourceSpec(
        name="fonte",
        url="https://fonte.test/x.m3u",
        group="g",
        mirror="https://espelho.test/x.m3u",
    )

    def fake_download(_url, path, timeout=10):
        del timeout
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#EXTM3U\nhttps://espelho.test/1.ts\n", encoding="utf-8")
        return True, "http=200", path.stat().st_size

    with patch.object(iptv_pipeline, "download_file", side_effect=fake_download):
        recovered = iptv_pipeline._recover_failed_fetch(spec, target, today, 10)

    assert recovered is not None
    assert recovered["status"] == "recovered"
    assert recovered["recovered_from"] == "mirror"

    orfa = iptv_pipeline.SourceSpec(
        name="orfa", url="https://fonte.test/y.m3u", group="g"
    )
    assert (
        iptv_pipeline._recover_failed_fetch(
            orfa, project_env["raw"] / "y.m3u", today, 10
        )
        is None
    )


def test_normalize_repairs_or_drops_garbage_titles(project_env):
    """AUD-20: título lixo não ganhava card no índice, mas seguia publicado."""
    current = project_env["current"]
    entries = [
        ("id1", '-1 tvg-id="",Real Crime Uncovered (720p)', "https://a.test/1.m3u8"),
        (
            "id2",
            'Show Ao Vivo 2023",Show Ao Vivo 2023",Show Ao',
            "https://a.test/2.m3u8",
        ),
        (
            "id3",
            "Mozilla/5.0 (X11; Linux) like Gecko) Chrome/1",
            "https://a.test/3.m3u8",
        ),
        ("id4", "Globo HD", "https://a.test/4.m3u8"),
    ]
    (current / "master.m3u").write_text(make_m3u(*entries), encoding="utf-8")

    result = iptv_pipeline.normalize_playlist()

    # O título publicado ganha o sufixo editorial; o nome fica em ``tvg-name``.
    titles = {
        entry.attrs["tvg-name"]
        for entry in iptv_pipeline.parse_playlist_file(current / "normalized.m3u")
    }
    assert titles == {"Real Crime Uncovered (720p)", "Show Ao Vivo 2023", "Globo HD"}
    assert result["dropped_garbage_title"] == 1
    assert result["repaired_titles"] == 2
    assert all(not iptv_pipeline.is_garbage_title(title) for title in titles)


def test_garbage_title_rule_is_shared_with_the_hub_index():
    import control_room_server as crs

    for title in ("Globo HD", 'x tvg-logo="y"', "a" * 300, "Chrome/129 Safari"):
        assert crs._is_garbage_title(title) is iptv_pipeline.is_garbage_title(title)
    assert iptv_pipeline.repair_garbage_title("Globo HD") is None
    assert iptv_pipeline.repair_garbage_title('a",tvg-id="b') is None
    # Aspas e vírgula com espaço depois são título de verdade.
    legit = 'Haruki Murakami, de "Underground" à "1Q84", o atentado'
    assert not iptv_pipeline.is_garbage_title(legit)
    assert (
        iptv_pipeline.repair_garbage_title('",The Walking Dead') == "The Walking Dead"
    )


def test_full_run_connection_context_carries_run_id_and_preset():
    """AUD-20: o contexto da full era coletado antes do export do run_id."""
    script = (
        Path(__file__).resolve().parents[1]
        / "tools"
        / "ci"
        / "run_full_validation_remote.sh"
    ).read_text(encoding="utf-8")
    call = script.index('tools/ci/connection_context.py" --out "$CONTEXT_FILE"')
    prefix = script[script.rindex("CONTEXT_FILE=", 0, call) : call]
    assert 'STREAMWORKS_RUN_ID="$RUN_UUID"' in prefix
    assert "STREAMWORKS_RUN_KIND=full" in prefix
    assert 'STREAMWORKS_RUN_PRESET="$FULL_PRESET"' in prefix
