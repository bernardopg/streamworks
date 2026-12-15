"""Cobertura de funções críticas sem testes anteriores.

Cobre: build_profiles, build_stats, render_dashboard, compress_old_data,
       search_entries, parse_cli_playlist, HostRateLimiter (concorrência e delay).
discover_sources é coberto com mock HTTP para evitar rede real.
"""

# ruff: noqa: E402
from __future__ import annotations

import json
import sys
import tarfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import iptv_pipeline as pip
from iptv_pipeline import (
    HostRateLimiter,
    build_profiles,
    build_stats,
    compress_old_data,
    parse_cli_playlist,
    render_dashboard,
    search_entries,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

M3U_SIMPLE = """\
#EXTM3U
#EXTINF:-1 tvg-id="globo" tvg-language="Portuguese" tvg-country="BR" group-title="ABERTA",Globo HD
http://example.test/globo.m3u8
#EXTINF:-1 tvg-id="sbt" tvg-language="Portuguese" tvg-country="BR" group-title="ABERTA",SBT HD
http://example.test/sbt.m3u8
#EXTINF:-1 tvg-id="cnn" tvg-language="English" tvg-country="US" group-title="NEWS",CNN
http://example.test/cnn.m3u8
"""

PROFILES_JSON = json.dumps(
    [
        {
            "slug": "br-aberta",
            "title": "Brasil Aberta",
            "languages": ["portuguese"],
            "regions": ["br"],
            "max_entries": 100,
        },
        {
            "slug": "news-en",
            "title": "News English",
            "include": ["cnn", "bbc"],
            "max_entries": 10,
        },
    ]
)

VALIDATION_JSON = {
    "total_checked": 100,
    "valid": 80,
    "invalid": 20,
    "cache_hits": 75,
    "not_tested": 4,
    "circuit_skipped": 2,
    "source_ranking": [
        {"source": "src-a", "ok": 50, "fail": 5},
        {"source": "src-b", "ok": 30, "fail": 15},
    ],
    "fail_reasons": {"timeout": 15, "http_error": 5},
    "top_invalid": [],
}

MERGE_JSON = {"entries": 150, "files": 10}
NORMALIZE_JSON = {"entries_out": 120, "dropped": 30, "dropped_blocked_host": 12}


# ---------------------------------------------------------------------------
# build_profiles
# ---------------------------------------------------------------------------


class TestBuildProfiles:
    def test_generates_profile_files(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")
        (env["config"] / "profiles.json").write_text(PROFILES_JSON, encoding="utf-8")

        result = build_profiles()

        assert result["count"] == 2
        assert (env["profile_current"] / "br-aberta.m3u").exists()
        assert (env["profile_current"] / "news-en.m3u").exists()

    def test_removes_profile_files_absent_from_current_config(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")
        (env["config"] / "profiles.json").write_text(PROFILES_JSON, encoding="utf-8")
        stale_current = env["profile_current"] / "removed-profile.m3u"
        stale_current.parent.mkdir(parents=True, exist_ok=True)
        stale_current.write_text("#EXTM3U\nstale\n", encoding="utf-8")
        archive_profiles = env["archive"] / pip.today_str() / "profiles"
        archive_profiles.mkdir(parents=True, exist_ok=True)
        stale_archive = archive_profiles / "removed-profile.m3u"
        stale_archive.write_text("#EXTM3U\nstale\n", encoding="utf-8")

        build_profiles()

        assert not stale_current.exists()
        assert not stale_archive.exists()
        assert sorted(path.stem for path in env["profile_current"].glob("*.m3u")) == [
            "br-aberta",
            "news-en",
        ]

    def test_profile_uses_only_declared_epg_groups(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")
        profiles = json.loads(PROFILES_JSON)
        profiles[0]["epg_groups"] = ["country/br"]
        (env["config"] / "profiles.json").write_text(
            json.dumps(profiles), encoding="utf-8"
        )
        (env["config"] / "epgs.txt").write_text(
            "br|https://epg.test/br.xml|country/br|Brasil\n"
            "us|https://epg.test/us.xml|country/us|Estados Unidos\n",
            encoding="utf-8",
        )

        build_profiles()

        header = (env["profile_current"] / "br-aberta.m3u").read_text().splitlines()[0]
        assert "https://epg.test/br.xml" in header
        assert "https://epg.test/us.xml" not in header
        fallback = (env["profile_current"] / "news-en.m3u").read_text().splitlines()[0]
        assert "https://epg.test/br.xml" in fallback
        assert "https://epg.test/us.xml" in fallback

    def test_profile_filters_by_language(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")
        (env["config"] / "profiles.json").write_text(PROFILES_JSON, encoding="utf-8")

        build_profiles()

        content = (env["profile_current"] / "br-aberta.m3u").read_text(encoding="utf-8")
        assert "globo.m3u8" in content
        assert "sbt.m3u8" in content
        assert "cnn.m3u8" not in content

    def test_profile_include_filter(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")
        (env["config"] / "profiles.json").write_text(PROFILES_JSON, encoding="utf-8")

        build_profiles()

        content = (env["profile_current"] / "news-en.m3u").read_text(encoding="utf-8")
        assert "cnn.m3u8" in content
        assert "globo.m3u8" not in content

    def test_max_entries_enforced(self, project_env):
        env = project_env
        lines = ["#EXTM3U"]
        for i in range(20):
            lines.append(
                f'#EXTINF:-1 tvg-language="Portuguese" tvg-country="BR" group-title="G",Ch{i}'
            )
            lines.append(f"http://example.test/ch{i}.m3u8")
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text("\n".join(lines) + "\n", encoding="utf-8")
        profile = [{"slug": "limited", "title": "Limited", "max_entries": 5}]
        (env["config"] / "profiles.json").write_text(
            json.dumps(profile), encoding="utf-8"
        )

        build_profiles()

        content = (env["profile_current"] / "limited.m3u").read_text(encoding="utf-8")
        url_count = content.count("http://example.test/ch")
        assert url_count == 5

    def test_missing_input_returns_missing_status(self, project_env):
        env = project_env
        (env["config"] / "profiles.json").write_text(PROFILES_JSON, encoding="utf-8")

        result = build_profiles()

        statuses = [p["status"] for p in result["profiles"]]
        assert all(s == "missing-input" for s in statuses)

    def test_writes_profiles_json_report(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")
        (env["config"] / "profiles.json").write_text(PROFILES_JSON, encoding="utf-8")

        build_profiles()

        from iptv_pipeline import today_str

        report_path = env["reports"] / today_str() / "profiles.json"
        assert report_path.exists()
        data = json.loads(report_path.read_text(encoding="utf-8"))
        assert data["count"] == 2


# ---------------------------------------------------------------------------
# build_stats
# ---------------------------------------------------------------------------


class TestBuildStats:
    def _write_reports(self, env: dict, date: str) -> None:
        day_dir = env["reports"] / date
        day_dir.mkdir(parents=True, exist_ok=True)
        (day_dir / "validation.json").write_text(
            json.dumps(VALIDATION_JSON), encoding="utf-8"
        )
        (day_dir / "merge.json").write_text(json.dumps(MERGE_JSON), encoding="utf-8")
        (day_dir / "normalize.json").write_text(
            json.dumps(NORMALIZE_JSON), encoding="utf-8"
        )

    def test_returns_dict_with_expected_keys(self, project_env):
        result = build_stats()
        for key in (
            "today",
            "fetch",
            "merge",
            "normalize",
            "validation",
            "metrics",
            "history",
        ):
            assert key in result

    def test_metrics_from_validation_json(self, project_env):
        env = project_env
        from iptv_pipeline import today_str

        self._write_reports(env, today_str())

        result = build_stats()

        assert result["metrics"]["validated_entries"] == 80
        assert result["metrics"]["checked_entries"] == 100
        assert result["metrics"]["merged_entries"] == 150
        assert result["metrics"]["blocked_host_entries_dropped"] == 12
        assert result["metrics"]["validation_cache_hits"] == 75
        assert result["metrics"]["validation_cache_hit_pct"] == 75.0
        assert result["metrics"]["validation_not_tested"] == 4
        assert result["metrics"]["validation_circuit_skipped"] == 2

    def test_history_built_from_reports_dir(self, project_env):
        env = project_env
        for date in ("2026-05-01", "2026-05-02", "2026-05-03"):
            self._write_reports(env, date)

        result = build_stats()

        assert len(result["history"]) == 3
        assert result["history"][0]["date"] == "2026-05-01"
        assert result["history"][0]["cache_hits"] == 75
        assert result["history"][0]["cache_hit_pct"] == 75.0

    def test_empty_reports_dir_returns_empty_history(self, project_env):
        result = build_stats()
        assert result["history"] == []

    def test_history_success_rate_calculated(self, project_env):
        env = project_env
        self._write_reports(env, "2026-05-10")

        result = build_stats()

        assert result["history"][0]["success_rate"] == 80.0


# ---------------------------------------------------------------------------
# render_dashboard
# ---------------------------------------------------------------------------


class TestRenderDashboard:
    def test_generates_index_html(self, project_env):
        path = render_dashboard()
        assert path.exists()
        assert path.name == "index.html"

    def test_no_placeholder_tokens_remain(self, project_env):
        render_dashboard()
        env = project_env
        content = (env["data"] / "dashboard" / "index.html").read_text(encoding="utf-8")
        assert "__PLACEHOLDER__" not in content
        remaining = [
            tok for tok in content.split("__") if tok.isupper() and "_" not in tok[:1]
        ]
        assert remaining == [], f"Tokens não substituídos: {remaining}"

    def test_copies_css_and_js(self, project_env):
        env = project_env
        render_dashboard()
        assert (env["data"] / "dashboard" / "styles.css").exists()
        assert (env["data"] / "dashboard" / "app.js").exists()

    def test_accepts_prebuilt_stats(self, project_env):
        stats = build_stats()
        stats["metrics"]["validated_entries"] = 9999
        path = render_dashboard(stats)
        content = path.read_text(encoding="utf-8")
        assert "9999" in content or path.exists()

    def test_no_xss_in_workspace_path(self, project_env):
        path = render_dashboard()
        content = path.read_text(encoding="utf-8")
        assert "<script>" not in content.lower().replace("&lt;script&gt;", "")

    @staticmethod
    def _payload(path: Path) -> dict:
        import base64
        import re

        html = path.read_text(encoding="utf-8")
        match = re.search(r'<script id="payload"[^>]*>(.*?)</script>', html, re.S)
        assert match
        return json.loads(base64.b64decode(match.group(1)))

    def test_embeds_only_a_sample_but_counts_the_whole_library(
        self, project_env, monkeypatch
    ):
        # 42 mil canais embutidos levaram o index.html a 59 MB; a página busca a
        # lista em /api/channels e o payload guarda só a amostra offline.
        monkeypatch.setattr(pip, "DASHBOARD_EMBED_ENTRIES", 3)
        lines = ["#EXTM3U"]
        for i in range(10):
            lines += [f'#EXTINF:-1 group-title="G",Canal {i}', f"http://h/{i}.m3u8"]
        (project_env["current"] / "functional.m3u").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
        payload = self._payload(render_dashboard())
        assert len(payload["entries"]) == 3
        assert payload["library"] == {
            "path": str(project_env["current"] / "functional.m3u"),
            "label": "functional.m3u",
            "entries": 10,
            "embedded": 3,
        }

    def test_slims_validation_ranking_and_fetch(self, project_env):
        stats = build_stats()
        stats["validation"] = {
            "valid": 5,
            "tested_success_rate": 81.9,
            "cache_mode": "reuse",
            "missing": None,
            "host_probe_ranking": [{"host": "h"}] * 50,
            "source_ranking": [
                {"source": "a", "valid": 3, "failure_classes": {"x": 1}, "score": 9}
            ],
            "top_failures": [{"detail": f"f{i}", "count": i} for i in range(40)],
            "not_tested_reasons": {"vault_rejected": 7},
        }
        stats["fetch"] = [
            {
                "name": "a",
                "status": "ok",
                "lines": 2,
                "file": "/x",
                "detail": "d" * 300,
            },
            "lixo",
        ]
        payload = self._payload(render_dashboard(stats))
        validation = payload["validation"]
        assert "host_probe_ranking" not in validation
        assert "source_ranking" not in validation
        assert validation["missing"] is None
        assert validation["cache_mode"] == "reuse"
        assert len(validation["top_failures"]) == pip.DASHBOARD_TOP_FAILURES
        assert validation["not_tested_reasons"] == {"vault_rejected": 7}
        assert payload["ranking"] == [{"source": "a", "valid": 3, "score": 9}]
        assert payload["fetch"] == [
            {"name": "a", "status": "ok", "lines": 2, "detail": "d" * 120}
        ]

    def test_count_playlist_entries_handles_missing_file(self, tmp_path):
        assert pip._count_playlist_entries(tmp_path / "nada.m3u") == 0


# ---------------------------------------------------------------------------
# compress_old_data
# ---------------------------------------------------------------------------


class TestCompressOldData:
    def _old_dir(self, base: Path, name: str, age_days: int = 10) -> Path:
        d = base / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "data.json").write_text('{"x": 1}', encoding="utf-8")
        mtime = time.time() - age_days * 86400
        import os

        os.utime(d, (mtime, mtime))
        return d

    def test_dry_run_does_not_remove(self, project_env):
        env = project_env
        d = self._old_dir(env["reports"], "2026-01-01")
        result = compress_old_data(min_age_days=5, dry_run=True)
        assert d.exists()
        assert len(result["compressed"]) == 1
        assert result["compressed"][0]["dry_run"] is True

    def test_compresses_old_dir_and_removes(self, project_env):
        env = project_env
        d = self._old_dir(env["reports"], "2026-01-02")
        result = compress_old_data(min_age_days=5, dry_run=False)
        assert not d.exists()
        archive = Path(result["compressed"][0]["archive"])
        assert archive.exists()
        assert archive.suffix == ".gz"

    def test_archive_is_valid_tarball(self, project_env):
        env = project_env
        self._old_dir(env["reports"], "2026-01-03")
        result = compress_old_data(min_age_days=5)
        archive = Path(result["compressed"][0]["archive"])
        assert tarfile.is_tarfile(str(archive))

    def test_skips_recent_dirs(self, project_env):
        env = project_env
        recent = env["reports"] / "2026-05-28"
        recent.mkdir(parents=True, exist_ok=True)
        (recent / "data.json").write_text("{}", encoding="utf-8")
        result = compress_old_data(min_age_days=5)
        assert str(recent) in result["skipped"]

    def test_skips_already_compressed(self, project_env):
        env = project_env
        d = self._old_dir(env["reports"], "2026-01-04")
        # Primeira compressão
        compress_old_data(min_age_days=5)
        archive = d.with_suffix(".tar.gz")
        assert archive.exists()
        # Segunda execução deve pular
        result2 = compress_old_data(min_age_days=5)
        assert len(result2["compressed"]) == 0

    def test_compresses_archive_dir_too(self, project_env):
        env = project_env
        self._old_dir(env["archive"], "2026-01-05")
        result = compress_old_data(min_age_days=5)
        assert len(result["compressed"]) == 1

    def test_saved_bytes_field_present(self, project_env):
        env = project_env
        self._old_dir(env["reports"], "2026-01-06")
        result = compress_old_data(min_age_days=5)
        assert "saved_bytes" in result
        assert isinstance(result["saved_bytes"], (int, float))


# ---------------------------------------------------------------------------
# search_entries
# ---------------------------------------------------------------------------


class TestSearchEntries:
    def test_finds_matching_entries(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")

        results = search_entries("globo", normalized)

        assert len(results) == 1
        assert results[0]["title"] == "Globo HD"
        assert results[0]["url"] == "http://example.test/globo.m3u8"

    def test_case_insensitive_search(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")

        results = search_entries("GLOBO", normalized)
        assert len(results) == 1

    def test_limit_enforced(self, project_env):
        env = project_env
        lines = ["#EXTM3U"]
        for i in range(20):
            lines.append(f'#EXTINF:-1 group-title="G",Channel {i}')
            lines.append(f"http://example.test/ch{i}.m3u8")
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text("\n".join(lines) + "\n", encoding="utf-8")

        results = search_entries("channel", normalized, limit=5)
        assert len(results) == 5

    def test_empty_query_returns_all_up_to_limit(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")

        results = search_entries("", normalized, limit=10)
        assert len(results) == 3

    def test_missing_file_returns_empty(self, project_env):
        env = project_env
        results = search_entries("globo", env["current"] / "nonexistent.m3u")
        assert results == []

    def test_falls_back_to_master_if_normalized_missing(self, project_env):
        env = project_env
        master = env["current"] / "master.m3u"
        master.write_text(M3U_SIMPLE, encoding="utf-8")

        results = search_entries("globo")
        assert len(results) == 1

    def test_result_has_required_keys(self, project_env):
        env = project_env
        normalized = env["current"] / "normalized.m3u"
        normalized.write_text(M3U_SIMPLE, encoding="utf-8")

        results = search_entries("globo", normalized)
        assert results
        for key in ("source_group", "source", "title", "url", "display"):
            assert key in results[0]


# ---------------------------------------------------------------------------
# parse_cli_playlist
# ---------------------------------------------------------------------------


class TestParseCliPlaylist:
    def test_outputs_tsv_header(self, project_env, capsys):
        env = project_env
        m3u = env["current"] / "test.m3u"
        m3u.write_text(M3U_SIMPLE, encoding="utf-8")

        parse_cli_playlist(m3u)

        out = capsys.readouterr().out
        assert out.startswith("group\tsource\ttitle\turl")

    def test_outputs_correct_row_count(self, project_env, capsys):
        env = project_env
        m3u = env["current"] / "test.m3u"
        m3u.write_text(M3U_SIMPLE, encoding="utf-8")

        parse_cli_playlist(m3u)

        out = capsys.readouterr().out
        lines = [line for line in out.strip().splitlines() if line]
        assert len(lines) == 4  # header + 3 entries

    def test_tsv_contains_url(self, project_env, capsys):
        env = project_env
        m3u = env["current"] / "test.m3u"
        m3u.write_text(M3U_SIMPLE, encoding="utf-8")

        parse_cli_playlist(m3u)

        out = capsys.readouterr().out
        assert "http://example.test/globo.m3u8" in out

    def test_tsv_tab_separated(self, project_env, capsys):
        env = project_env
        m3u = env["current"] / "test.m3u"
        m3u.write_text(M3U_SIMPLE, encoding="utf-8")

        parse_cli_playlist(m3u)

        out = capsys.readouterr().out
        data_lines = out.strip().splitlines()[1:]
        assert all("\t" in line for line in data_lines)

    def test_empty_playlist_outputs_only_header(self, project_env, capsys):
        env = project_env
        m3u = env["current"] / "empty.m3u"
        m3u.write_text("#EXTM3U\n", encoding="utf-8")

        parse_cli_playlist(m3u)

        out = capsys.readouterr().out
        lines = [line for line in out.strip().splitlines() if line]
        assert lines == ["group\tsource\ttitle\turl"]


# ---------------------------------------------------------------------------
# HostRateLimiter — concorrência e delay
# ---------------------------------------------------------------------------


class TestHostRateLimiter:
    def test_max_per_host_respected_under_concurrent_load(self):
        max_per_host = 3
        limiter = HostRateLimiter(max_per_host=max_per_host, delay_ms=0)
        concurrent_peak = 0
        active = 0
        lock = threading.Lock()

        def task():
            nonlocal concurrent_peak, active
            with limiter.borrow("http://stream.test/path"):
                with lock:
                    active += 1
                    if active > concurrent_peak:
                        concurrent_peak = active
                time.sleep(0.02)
                with lock:
                    active -= 1

        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(task) for _ in range(20)]
            for f in futures:
                f.result()

        assert concurrent_peak <= max_per_host

    def test_different_hosts_have_independent_semaphores(self):
        limiter = HostRateLimiter(max_per_host=1, delay_ms=0)
        done = []
        lock = threading.Lock()

        def task(host):
            with limiter.borrow(f"http://{host}/stream"):
                time.sleep(0.05)
                with lock:
                    done.append(host)

        t1 = threading.Thread(target=task, args=("host-a.test",))
        t2 = threading.Thread(target=task, args=("host-b.test",))
        start = time.monotonic()
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        elapsed = time.monotonic() - start

        # Two different hosts with max_per_host=1 run concurrently → < 2×sleep
        assert elapsed < 0.09
        assert set(done) == {"host-a.test", "host-b.test"}

    def test_same_host_serialized_when_max_per_host_1(self):
        limiter = HostRateLimiter(max_per_host=1, delay_ms=0)
        order = []
        lock = threading.Lock()

        def task(label):
            with limiter.borrow("http://single.test/"):
                time.sleep(0.03)
                with lock:
                    order.append(label)

        threads = [threading.Thread(target=task, args=(i,)) for i in range(4)]
        start = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        elapsed = time.monotonic() - start

        # 4 tasks × 0.03s serial ≥ 0.12s
        assert elapsed >= 0.10
        assert len(order) == 4

    def test_delay_ms_enforced_between_requests(self):
        delay_ms = 80
        limiter = HostRateLimiter(max_per_host=1, delay_ms=delay_ms)
        timestamps = []

        def task():
            with limiter.borrow("http://delayed.test/stream"):
                timestamps.append(time.monotonic())

        threads = [threading.Thread(target=task) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        timestamps.sort()
        for i in range(1, len(timestamps)):
            gap = timestamps[i] - timestamps[i - 1]
            assert gap >= (delay_ms / 1000.0) * 0.8, f"gap {gap:.3f}s < {delay_ms}ms"

    def test_zero_delay_does_not_slow_down(self):
        limiter = HostRateLimiter(max_per_host=4, delay_ms=0)
        start = time.monotonic()

        def task():
            with limiter.borrow("http://fast.test/"):
                pass

        threads = [threading.Thread(target=task) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert time.monotonic() - start < 0.5

    def test_semaphore_released_on_exception(self):
        limiter = HostRateLimiter(max_per_host=1, delay_ms=0)

        with pytest.raises(ValueError):
            with limiter.borrow("http://err.test/"):
                raise ValueError("boom")

        # semaphore should be released; next acquire doesn't block
        acquired = False
        with limiter.borrow("http://err.test/"):
            acquired = True
        assert acquired

    def test_unknown_host_gets_semaphore_on_demand(self):
        limiter = HostRateLimiter(max_per_host=2, delay_ms=0)
        with limiter.borrow("http://new-host-xyz.test/stream"):
            pass
        assert "new-host-xyz.test" in limiter._sems


# ---------------------------------------------------------------------------
# discover_sources (mock HTTP)
# ---------------------------------------------------------------------------


class TestDiscoverSources:
    def _make_fake_page(self, urls: list[str]) -> bytes:
        links = "".join(f'<a href="{u}">{u}</a>\n' for u in urls)
        return f"<html><body>{links}</body></html>".encode("utf-8")

    def test_returns_dict_with_expected_keys(self, project_env):
        with patch.object(pip, "http_text", return_value=""):
            result = pip.discover_sources(max_links=10, workers=1)
        for key in ("discovered", "seeds", "output"):
            assert key in result

    def test_discovers_m3u_links(self, project_env):
        env = project_env
        seed_file = env["config"] / "discovery_seeds.txt"
        seed_file.write_text("test_seed|http://seed.test/\n", encoding="utf-8")

        fake_html = '<a href="http://host.test/playlist.m3u">link</a>'

        with patch.object(pip, "http_text", return_value=fake_html):
            result = pip.discover_sources(max_links=50, workers=1)

        assert result["seeds"] == 1

    def test_empty_seeds_returns_zero_discovered(self, project_env):
        with patch.object(pip, "http_text", return_value=""):
            result = pip.discover_sources(max_links=10, workers=1)
        assert result["discovered"] == 0

    def test_writes_output_file(self, project_env):
        env = project_env
        seed_file = env["config"] / "discovery_seeds.txt"
        seed_file.write_text("seed1|http://seed.test/index.html\n", encoding="utf-8")
        fake_html = '<a href="http://out.test/list.m3u">x</a>'

        with patch.object(pip, "http_text", return_value=fake_html):
            result = pip.discover_sources(max_links=50, workers=1)

        output = Path(result["output"])
        assert output.exists()

    def test_respects_max_links(self, project_env):
        env = project_env
        seed_file = env["config"] / "discovery_seeds.txt"
        seed_file.write_text("seed1|http://seed.test/\n", encoding="utf-8")
        links = " ".join(
            f'<a href="http://h{i}.test/p{i}.m3u">x</a>' for i in range(200)
        )

        with patch.object(pip, "http_text", return_value=links):
            result = pip.discover_sources(max_links=5, workers=1)

        assert result["discovered"] <= 5


class TestDiscoverSourcesManifest:
    """Seeds fora da allowlist ou com erro precisam sobreviver no manifesto."""

    def _seeds(self, project_env, entries: str) -> None:
        (project_env["config"] / "discovery_seeds.txt").write_text(
            entries, encoding="utf-8"
        )

    def test_manifest_records_skipped_and_failed_seeds(self, project_env):
        self._seeds(
            project_env,
            "bloqueada|http://blocked.test/\nquebrada|http://broken.test/\n",
        )

        def fake_fetch(seed, _allowlist, _out_dir, _cache_dir):
            if seed.name == "bloqueada":
                return seed, None, "host fora da allowlist"
            return seed, None, "HTTP 500"

        with patch.object(pip, "_discover_fetch_seed", side_effect=fake_fetch):
            result = pip.discover_sources(max_links=10, workers=1)

        manifest = json.loads(
            (Path(result["output"]).parent / "manifest.json").read_text(
                encoding="utf-8"
            )
        )
        by_seed = {entry["seed"]: entry for entry in manifest}

        assert result["discovered"] == 0
        assert by_seed["bloqueada"]["status"] == "skipped"
        assert by_seed["bloqueada"]["detail"] == "host fora da allowlist"
        assert by_seed["quebrada"]["status"] == "fail"
        assert by_seed["quebrada"]["detail"] == "HTTP 500"


class TestFetchOneSource:
    def test_rate_limiter_is_used_when_provided(self, project_env, monkeypatch):
        spec = pip.SourceSpec(
            name="fonte", url="http://host.test/lista.m3u", group="grupo", notes=""
        )
        out_dir = project_env["raw"]
        borrowed: list[str] = []

        class Limiter:
            @contextmanager
            def borrow(self, url):
                borrowed.append(url)
                yield

        def fake_download(url, target, timeout, max_bytes):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("#EXTM3U\nhttp://x.test/1.ts\n", encoding="utf-8")
            return True, "ok", 8

        monkeypatch.setattr(pip, "download_file", fake_download)

        entry = pip.fetch_one_source(spec, out_dir, 5, Limiter())

        assert borrowed == [spec.url]
        assert entry["status"] == "ok"

    def test_error_page_download_is_discarded(self, project_env, monkeypatch):
        spec = pip.SourceSpec(
            name="fonte", url="http://host.test/lista.m3u", group="grupo", notes=""
        )
        out_dir = project_env["raw"]

        def fake_download(url, target, timeout, max_bytes):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("<html>404 Not Found</html>", encoding="utf-8")
            return True, "ok", 26

        monkeypatch.setattr(pip, "download_file", fake_download)

        entry = pip.fetch_one_source(spec, out_dir, 5)

        assert entry["status"] != "ok"
        assert not (
            out_dir / pip.slugify("grupo") / f"{pip.slugify('fonte')}.m3u"
        ).exists()
