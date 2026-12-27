"""T1-PIPELINE: ramos de iptv_pipeline sem cobertura (helpers e erros)."""

from __future__ import annotations

import gzip
import json
import subprocess
from pathlib import Path

import iptv_pipeline as pipeline
import pytest


def _source(name: str = "br-test", url: str = "http://x.test/a.m3u"):
    return pipeline.SourceSpec(name, url, "Brasil", "", "fetch")


def test_feedback_uses_journal_priority(monkeypatch, capsys) -> None:
    monkeypatch.setattr(pipeline, "_USE_JOURNAL", None)
    monkeypatch.setenv("JOURNAL_STREAM", "8:1")
    pipeline.feedback("oi", level="warn")
    assert capsys.readouterr().err.startswith("<4>[warn] oi")
    monkeypatch.setattr(pipeline, "_USE_JOURNAL", None)


def test_feedback_outside_systemd_has_no_priority(monkeypatch, capsys) -> None:
    # O runner do GitHub roda sob systemd: sem isto o ramo só passava local.
    monkeypatch.setattr(pipeline, "_USE_JOURNAL", None)
    monkeypatch.delenv("JOURNAL_STREAM", raising=False)
    pipeline.feedback("oi", level="warn")
    assert capsys.readouterr().err == "[warn] oi\n"


def test_extract_auth_reads_bearer_from_env(monkeypatch) -> None:
    monkeypatch.setenv("IPTV_BEARER_TV_EXAMPLE_TEST", "tok")
    assert pipeline.extract_auth("http://tv.example-test/a") == (
        "http://tv.example-test/a",
        "Bearer tok",
    )


def test_unexpired_legacy_ttl() -> None:
    row = ("u", "k", 1, "", 100.0, None, None)
    assert pipeline.ValidationCache._unexpired(row, 150.0, 60) is True
    assert pipeline.ValidationCache._unexpired(row, 200.0, 60) is False
    assert pipeline.ValidationCache._unexpired(row, 150.0, 0) is False


def test_catalog_mode_rejects_typo(monkeypatch) -> None:
    monkeypatch.setenv("IPTV_CATALOG_MODE", "actve")
    with pytest.raises(ValueError):
        pipeline.catalog_mode()
    monkeypatch.setenv("IPTV_CATALOG_MODE", "0")
    assert pipeline.catalog_mode() == "off"


def test_text_helpers_handle_missing_and_invalid(tmp_path) -> None:
    missing = tmp_path / "nada.txt"
    assert list(pipeline.iter_text_lines(missing)) == []
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert pipeline.read_json_file(bad, {"d": 1}) == {"d": 1}
    assert pipeline.parse_source_line("nome|") is None
    assert pipeline.parse_source_line("só-nome") is None


@pytest.mark.parametrize(
    ("value", "expected_float", "expected_int"),
    [("x", 0.0, 0), (object(), 0.0, 0), ("", 0.0, 0), ("3", 3.0, 3)],
)
def test_coerce_numbers(value, expected_float, expected_int) -> None:
    assert pipeline._coerce_float(value) == expected_float
    assert pipeline._coerce_int(value) == expected_int


def test_latest_discovered_file_without_dir(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "DISCOVERY_DIR", tmp_path / "nada")
    assert pipeline.latest_discovered_file() is None


def test_memory_helpers(monkeypatch) -> None:
    def broken_open(*_args, **_kwargs):
        raise OSError("sem proc")

    monkeypatch.setattr("builtins.open", broken_open)
    assert pipeline._memory_available_mib() is None
    monkeypatch.undo()
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MIN_AVAILABLE_MIB", 0)
    assert pipeline._await_probe_memory_headroom() is True


def test_memory_available_without_meminfo_line(monkeypatch, tmp_path) -> None:
    fake = tmp_path / "meminfo"
    fake.write_text("MemTotal: 1 kB\n", encoding="utf-8")
    real_open = open
    monkeypatch.setattr(
        "builtins.open",
        lambda path, *a, **k: real_open(
            fake if path == "/proc/meminfo" else path, *a, **k
        ),
    )
    assert pipeline._memory_available_mib() is None


def test_xmltv_prefix_handles_corrupt_gzip() -> None:
    assert pipeline._xmltv_payload_prefix(b"\x1f\x8b\x00garbage") == (b"", True)
    good = gzip.compress(b"<tv></tv>")
    assert pipeline._xmltv_payload_prefix(good) == (b"<tv></tv>", True)


def test_profiles_and_tokens(monkeypatch, tmp_path) -> None:
    (tmp_path / "profiles.json").write_text('{"slug": "x"}', encoding="utf-8")
    monkeypatch.setattr(pipeline, "CONFIG_DIR", tmp_path)
    assert pipeline.load_profiles() == []
    assert pipeline.match_tokens("qualquer", []) is True


def test_playlist_sniffers_handle_oserror_and_xml(tmp_path) -> None:
    assert pipeline._looks_like_hls_manifest(tmp_path / "nada") is False
    assert pipeline._looks_like_playlist_content(tmp_path / "nada") is False
    xspf = tmp_path / "a.xspf"
    xspf.write_text('<?xml version="1.0"?><playlist/>', encoding="utf-8")
    assert pipeline._looks_like_playlist_content(xspf) is True


def test_mirror_and_cached_raw_edges(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "DEFAULT_MIRROR_MAX_AGE_DAYS", 0)
    assert pipeline._mirror_oldest_allowed_day("2026-11-14") == ""
    monkeypatch.setattr(pipeline, "DEFAULT_MIRROR_MAX_AGE_DAYS", 7)
    assert pipeline._mirror_oldest_allowed_day("ontem") == ""
    monkeypatch.setattr(pipeline, "RAW_DIR", tmp_path / "raw")
    assert pipeline._newest_cached_raw("g", "n", "2026-11-14") is None


def test_discover_backoff_ignores_malformed_rows(monkeypatch, tmp_path) -> None:
    path = tmp_path / "backoff.json"
    monkeypatch.setattr(pipeline, "_discover_fetch_backoff_path", lambda: path)
    path.write_text(json.dumps({"sources": []}), encoding="utf-8")
    assert pipeline._load_discover_fetch_backoff() == {}
    path.write_text(
        json.dumps(
            {
                "sources": {
                    "a": "x",
                    "b": {"consecutive_failures": "z"},
                    "c": {"consecutive_failures": 0},
                    "d": {"consecutive_failures": 2, "remaining_runs": 1},
                }
            }
        ),
        encoding="utf-8",
    )
    assert pipeline._load_discover_fetch_backoff() == {
        "d": {"consecutive_failures": 2, "remaining_runs": 1}
    }


def test_parse_xspf_and_pls_edges(tmp_path) -> None:
    source = _source()
    xspf = tmp_path / "a.xspf"
    xspf.write_text(
        '<playlist xmlns="http://xspf.org/ns/0/"><trackList>'
        "<track><location>http://x.test/1.m3u8</location>"
        "<image>http://x.test/l.png</image><creator>Canal</creator></track>"
        "<track><location>nada</location></track>"
        "</trackList></playlist>",
        encoding="utf-8",
    )
    [entry] = pipeline.parse_xspf(xspf, source)
    assert entry.attrs["tvg-logo"].endswith("l.png")
    assert entry.attrs["tvg-name"] == "Canal"
    bad = tmp_path / "bad.xspf"
    bad.write_text("<playlist", encoding="utf-8")
    assert pipeline.parse_xspf(bad, source) == []

    pls = tmp_path / "a.pls"
    pls.write_text(
        "[playlist]\nFile1=http://x.test/1\nTitle1=Um\nFile2=relativo/sem-esquema\n",
        encoding="utf-8",
    )
    assert [e.title for e in pipeline.parse_pls(pls, source)] == ["Um"]
    gap = tmp_path / "gap.pls"
    gap.write_text("[playlist]\nNumberOfEntries=3\nFile1=http://x.test/1\n")
    assert len(pipeline.parse_pls(gap, source)) == 1
    nosec = tmp_path / "nosec.pls"
    nosec.write_text("[outra]\nFile1=http://x.test/1\n", encoding="utf-8")
    assert pipeline.parse_pls(nosec, source) == []


def test_logo_country_and_identity_edges(monkeypatch) -> None:
    source = _source("global-agg")
    entry = pipeline._make_entry(
        source, "http://x.test/1", "Canal", {"tvg-country": "Brazil"}
    )
    country = pipeline._entry_logo_country(entry)
    assert country in {"br", ""}
    blank = pipeline._make_entry(source, "http://x.test/2", "Canal", {})
    monkeypatch.setattr(pipeline, "normalize_channel_title", lambda _t: "")
    assert pipeline._logo_identity(blank) == ("", "")
    monkeypatch.setattr(pipeline, "normalize_channel_title", lambda t: t)
    monkeypatch.setattr(pipeline, "_denoise_logo_title", lambda *_a: "")
    assert pipeline._logo_identity(blank) == ("", "")
    assert pipeline._safe_logo_source_label("http://u:p@x.test/a").startswith("source-")
    assert pipeline._safe_logo_source_label("br-ok") == "br-ok"


def test_host_fair_order_and_json_helpers() -> None:
    items = ["http://a.test/1", "http://a.test/2", "http://[::1/x", "http://b/1"]
    ordered = pipeline._host_fair_order(items, lambda url: url)
    assert sorted(ordered) == sorted(items)
    assert ordered[0] == "http://a.test/1" and ordered[1] != "http://a.test/2"
    assert pipeline._json_size({1: object()}) > 0
    circular: list = []
    circular.append(circular)
    assert pipeline._json_size(circular) == 0
    assert pipeline._catalog_json_list("{") == []
    assert pipeline._catalog_json_list('{"a": 1}') == []
    assert pipeline._catalog_json_attrs("[") == {}
    assert pipeline._catalog_json_attrs("[1]") == {}


def test_validate_stream_timed_compat_retries_legacy(monkeypatch) -> None:
    calls: list[dict] = []

    def legacy(url, timeout, user_agent, *, auth=None, limiter=None):
        calls.append({"auth": auth})
        return True, "ok", 1.0

    monkeypatch.setattr(pipeline, "validate_stream_timed", legacy)
    assert pipeline._validate_stream_timed_compat(
        "u", 1, "ua", {"auth": "a", "headers": {"X": "1"}}
    ) == (True, "ok", 1.0)
    assert calls == [{"auth": "a"}]

    def broken(*_a, **_k):
        raise TypeError("outra coisa")

    monkeypatch.setattr(pipeline, "validate_stream_timed", broken)
    with pytest.raises(TypeError):
        pipeline._validate_stream_timed_compat("u", 1, "ua", {})


@pytest.mark.parametrize(
    ("row", "kind"),
    [
        ({"status": "failed", "detail": "mirror cache expirado"}, "mirror_expired"),
        ({"detail": "could not resolve host"}, "dns"),
        ({"detail": "timed out"}, "timeout"),
        ({"detail": "http=404"}, "http_4xx"),
        ({"detail": "http=503"}, "http_5xx"),
        ({"detail": "x"}, "other"),
    ],
)
def test_source_failure_kind(row, kind) -> None:
    assert pipeline._source_failure_kind(row) == kind


def test_resolve_profile_input_prefers_validated(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "CURRENT_DIR", tmp_path)
    assert pipeline.resolve_profile_input({}) == tmp_path / "master.m3u"
    (tmp_path / "functional.m3u").write_text("#" * 300, encoding="utf-8")
    assert (
        pipeline.resolve_profile_input({"prefer_validated": True})
        == tmp_path / "functional.m3u"
    )


def test_runs_list_without_catalog(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    assert pipeline.runs_list() == []


def test_http_text_raises_curl_detail(monkeypatch) -> None:
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: "/usr/bin/curl")
    seen: list[list[str]] = []

    def fake_run(cmd, **_kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 22, b"", b"curl: (22) 404")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="404"):
        pipeline.http_text("http://u:p@x.test/a", extra_headers={"Referer": "r"})
    assert any(arg.startswith("Authorization: Basic ") for arg in seen[0])
    assert "Referer: r" in seen[0]


def test_download_file_failure_removes_partial(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: "/usr/bin/curl")
    target = tmp_path / "a.m3u"

    def fake_run(cmd, **_kw):
        target.write_text("parcial", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 28, "", "timeout")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    result = pipeline.download_file("http://u:p@x.test/a", target, retries=1)
    assert result[0] is False and not target.exists()


def test_record_stage_durations_updates_run(monkeypatch, tmp_path) -> None:
    path = tmp_path / "perf.json"
    monkeypatch.setattr(pipeline, "PERFORMANCE_HISTORY_PATH", path)
    monkeypatch.setattr(
        pipeline,
        "_load_performance_history",
        lambda: [{"run_id": "a"}, {"run_id": "b"}],
    )
    history = pipeline._record_stage_durations("b", {"fetch": 1.5})
    assert history[1]["stage_durations_seconds"] == {"fetch": 1.5}
    assert json.loads(path.read_text(encoding="utf-8"))["runs"] == history


def test_slim_dashboard_stats_compacts_heavy_keys(monkeypatch) -> None:
    monkeypatch.setattr(
        pipeline, "compact_daily_report", lambda value, key: {"slim": key}
    )
    slim = pipeline._slim_dashboard_stats({"qos": {"a": 1}, "metrics": {"m": 1}})
    assert slim == {"qos": {"slim": "qos"}, "metrics": {"m": 1}}


def test_snapshot_rollback_rejects_broken_manifests(monkeypatch, tmp_path) -> None:
    snaps = tmp_path / "snapshots"
    for name, manifest in (
        ("a", None),
        ("b", {"run_id": "b"}),
        ("c", {"run_id": "c", "sha256": {"x.m3u": "0"}}),
    ):
        folder = snaps / name
        folder.mkdir(parents=True)
        if manifest is not None:
            (folder / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", snaps)
    monkeypatch.setattr(pipeline, "CURRENT_SNAPSHOT_POINTER", tmp_path / "cur.json")
    with pytest.raises(RuntimeError, match="nenhum snapshot anterior"):
        pipeline.snapshot_rollback()
    with pytest.raises(RuntimeError, match="ausente"):
        pipeline.snapshot_rollback("c")
    with pytest.raises(FileNotFoundError):
        pipeline.snapshot_rollback("z")


def test_catalog_commands_validate_preconditions(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", tmp_path / "snaps")
    monkeypatch.setattr(pipeline, "CANDIDATES_DIR", tmp_path / "cands")
    monkeypatch.setattr(pipeline, "CATALOG_ACTIVE_POINTER", tmp_path / "act.json")
    with pytest.raises(ValueError):
        pipeline.catalog_export_candidate(" ")
    with pytest.raises(FileNotFoundError):
        pipeline.catalog_export_candidate("r1")
    with pytest.raises(ValueError):
        pipeline.catalog_backfill_structure("")
    with pytest.raises(FileNotFoundError):
        pipeline.catalog_backfill_structure("r1")
    with pytest.raises(FileNotFoundError):
        pipeline.catalog_backfill_legacy_structure("r1")
    snap = tmp_path / "snaps" / "r1"
    snap.mkdir(parents=True)
    (snap / "normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="catalog.db"):
        pipeline.catalog_backfill_legacy_structure("r1")
    with pytest.raises(FileNotFoundError):
        pipeline.catalog_compare_candidate("r1")
    assert pipeline.catalog_active_status()["reason"] == "active_pointer_missing"
    assert pipeline.catalog_cutover_status()["ready"] is False
    pruned = pipeline.catalog_prune()
    assert isinstance(pruned, dict)


def test_full_run_quality_without_reports(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "REPORTS_DIR", tmp_path / "nada")
    assert pipeline._full_run_quality("r") is None


def test_resource_snapshot_counts_ffmpeg_children() -> None:
    import time

    proc = subprocess.Popen(["sh", "-c", "sleep 5; :", "ffmpeg"])
    cmdline = Path(f"/proc/{proc.pid}/cmdline")
    deadline = time.monotonic() + 5
    # Entre fork e exec o filho ainda carrega a cmdline do pytest.
    while b"ffmpeg" not in cmdline.read_bytes() and time.monotonic() < deadline:
        time.sleep(0.01)
    try:
        signal = pipeline._validation_resource_snapshot(active_probes=-1)
    finally:
        proc.kill()
        proc.wait()
    assert signal["active_probes"] == 0
    assert signal["ffmpeg_processes"] >= 1


def test_resource_snapshot_ignores_process_that_just_exited(
    monkeypatch, tmp_path
) -> None:
    alive = tmp_path / "2"
    alive.mkdir()
    (alive / "cmdline").write_bytes(b"ffmpeg\0-i\0entrada")
    (alive / "status").write_text("Name:\tffmpeg\nVmRSS:\t 512 kB\n")
    real_glob = pipeline.Path.glob

    def glob(self, pattern):
        if str(self) == "/proc":
            return iter([tmp_path / "1", alive])
        return real_glob(self, pattern)

    monkeypatch.setattr(pipeline.Path, "glob", glob)
    signal = pipeline._validation_resource_snapshot()
    assert (signal["ffmpeg_processes"], signal["ffmpeg_rss_kib"]) == (1, 512)


def test_resource_snapshot_without_proc(monkeypatch) -> None:
    real_iterdir = pipeline.Path.iterdir

    def iterdir(self):
        if str(self) == "/proc/self/fd":
            raise OSError("sem proc")
        return real_iterdir(self)

    monkeypatch.setattr(pipeline.Path, "iterdir", iterdir)
    signal = pipeline._validation_resource_snapshot(queued_probes=3)
    assert signal == {
        "active_probes": 0,
        "queued_probes": 3,
        "ffmpeg_processes": 0,
        "ffmpeg_rss_kib": 0,
    }


def _write_playlist(current, urls, *, extra=None) -> None:
    lines = ["#EXTM3U"]
    for index, url in enumerate(urls):
        lines.append(f'#EXTINF:-1 iptv-source="s",Canal {index}')
        if extra and index == 0:
            lines.append(extra)
        lines.append(url)
    (current / "normalized.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_validate_playlist_missing_input(project_env, tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        pipeline.validate_playlist(tmp_path / "nada.m3u", workers=1)


def test_validate_playlist_disables_broken_cache_and_logs_progress(
    project_env, monkeypatch
) -> None:
    urls = [f"http://h{n}.example/{n}.m3u8" for n in range(2001)]
    _write_playlist(project_env["current"], urls, extra="#EXTVLCOPT:http-referrer=r")

    def broken_cache(*_a, **_k):
        raise RuntimeError("disco cheio")

    logs: list[str] = []
    monkeypatch.setattr(pipeline, "ValidationCache", broken_cache)
    monkeypatch.setattr(
        pipeline, "validate_stream_timed", lambda url, *_a, **_k: (True, "ok", 0.1)
    )
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )
    monkeypatch.setattr(
        pipeline,
        "_validation_resource_signal",
        lambda _top: {"eagain": 3},
    )
    report = pipeline.validate_playlist(use_cache=True, workers=4)
    assert report["valid"] == 2001
    assert report["resource_signal"] == {"eagain": 3}
    assert any("cache desativado" in line for line in logs)
    assert any("leitura 2000/" in line for line in logs)


def test_validate_playlist_auto_quarantine_failure_is_reported(
    project_env, monkeypatch
) -> None:
    urls = [f"http://dead.example/{n}.m3u8" for n in range(40)]
    _write_playlist(project_env["current"], urls)
    monkeypatch.setattr(
        pipeline,
        "validate_stream_timed",
        lambda url, *_a, **_k: (False, "[transient] timeout", 0.1),
    )
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", True)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 3)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(pipeline, "DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS", True)

    def broken_apply(*_a, **_k):
        raise OSError("somente leitura")

    monkeypatch.setattr(pipeline, "apply_blocked_hosts", broken_apply)
    report = pipeline.validate_playlist(use_cache=False, workers=1)
    assert report["auto_quarantine_applied"] == 0


def test_validate_vod_playlist_missing_input(project_env, tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        pipeline.validate_vod_playlist(tmp_path / "nada.m3u")


def test_suggestions_without_catalog_or_functional(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "CURRENT_DIR", tmp_path / "current")
    assert pipeline.source_reliability() == []
    assert pipeline.suggest_blocked_hosts() == []
    assert pipeline.suggest_collapsed_hosts() == []
    assert pipeline.host_concentration_alerts() == []
    assert pipeline.catalog_stability_stats() == {}


def test_compress_old_data_skips_existing_archive_and_reports_errors(
    monkeypatch, tmp_path
) -> None:
    import os

    reports = tmp_path / "reports"
    archive = tmp_path / "archive"
    old = 0
    for name in ("2026-01-01", "2026-01-02", "2026-01-03"):
        folder = reports / name
        folder.mkdir(parents=True)
        (folder / "r.json").write_text("{}", encoding="utf-8")
        os.utime(folder, (old, old))
    (reports / "2026-01-01.tar.gz").write_bytes(b"x")
    archive.mkdir()
    monkeypatch.setattr(pipeline, "REPORTS_DIR", reports)
    monkeypatch.setattr(pipeline, "ARCHIVE_DIR", archive)
    import tarfile

    def flaky_open(path, *args, **kwargs):
        if "2026-01-03" in str(path):
            raise OSError("disco cheio")
        return tarfile.TarFile.open(path, *args, **kwargs)

    monkeypatch.setattr(tarfile, "open", flaky_open)
    result = pipeline.compress_old_data(min_age_days=1)
    assert str(reports / "2026-01-01") in result["skipped"]
    assert [row["path"] for row in result["compressed"]] == [
        str(reports / "2026-01-02")
    ]
    assert result["errors"][0]["error"] == "disco cheio"


def test_full_run_history_merges_queue_state_and_vod(monkeypatch, tmp_path) -> None:
    data = tmp_path / "data"
    (data / "pipeline-queue" / "history").mkdir(parents=True)
    (data / "run-state").mkdir()
    (data / "reports" / "2026-11-14").mkdir(parents=True)
    (data / "pipeline-queue" / "history" / "q.json").write_text(
        json.dumps({"id": "v1", "kind": "vod", "log": "logs/v1.log"})
    )
    (data / "run-state" / "run-x.json").write_text(json.dumps({"status": "?"}))
    (data / "run-state" / "run-v1.json").write_text(
        json.dumps({"run_id": "v1", "status": "completed"})
    )
    (data / "reports" / "2026-11-14" / "quality-v1.json").write_text("{}")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "v1.log").write_text(
        "validate: concluido total=3 valid=2 publicados=2 invalid=1 cache_hits=0\n"
    )
    (tmp_path / "playlists").mkdir()
    (tmp_path / "playlists" / "vod-current.json").write_text(
        json.dumps({"run_id": "v1"})
    )
    monkeypatch.setattr(pipeline, "DATA_DIR", data)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "CURRENT_SNAPSHOT_POINTER", tmp_path / "c.json")
    [row] = pipeline.full_run_history()
    assert row["status"] == "completed"
    assert row["results"]["valid"] == 2
    assert row["is_active"] is True and row["has_snapshot"] is False


def test_dedup_fetch_manifest_edge_cases(monkeypatch, tmp_path) -> None:
    a = tmp_path / "a.m3u"
    b = tmp_path / "b.m3u"
    c = tmp_path / "c.m3u"
    for path in (a, b, c):
        path.write_text("#EXTM3U\nhttp://x.test/1\n", encoding="utf-8")
    unreadable = tmp_path / "u.m3u"
    unreadable.write_text("x", encoding="utf-8")
    manifest = [
        {"name": "a", "status": "ok", "file": str(a)},
        {"name": "a-alias", "status": "ok", "file": str(a)},
        {"name": "b", "status": "ok", "file": str(b)},
        {"name": "c", "status": "ok", "file": str(c)},
        {"name": "sumiu", "status": "ok", "file": str(tmp_path / "nada")},
        {"name": "u", "status": "ok", "file": str(unreadable)},
        {"name": "falhou", "status": "failed", "file": str(a)},
    ]
    real_open = pipeline.Path.open
    real_unlink = pipeline.Path.unlink

    def guarded_open(self, *args, **kwargs):
        if self == unreadable:
            raise OSError("sem permissão")
        return real_open(self, *args, **kwargs)

    def guarded_unlink(self, *args, **kwargs):
        if self == c:
            raise OSError("ocupado")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(pipeline.Path, "open", guarded_open)
    monkeypatch.setattr(pipeline.Path, "unlink", guarded_unlink)
    stats = pipeline._dedup_fetch_manifest(manifest)
    assert stats["duplicate_files_skipped"] == 1
    assert stats["duplicate_groups"][0]["duplicates"] == ["b"]
    assert a.exists() and not b.exists() and c.exists()


def test_normalize_drops_blocked_hosts_and_logs_reopened(
    project_env, monkeypatch
) -> None:
    master = project_env["current"] / "master.m3u"
    master.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 group-title="Brasil",Canal Bloqueado\n'
        "http://cdn.blocked.example/live.m3u8\n"
        '#EXTINF:-1 group-title="Brasil",Canal Livre\n'
        "http://ok.example/live.m3u8\n",
        encoding="utf-8",
    )
    logs: list[str] = []
    monkeypatch.setattr(pipeline, "expire_blocked_hosts", lambda: ["velho.example"])
    monkeypatch.setattr(
        pipeline, "load_blocked_hosts", lambda **_kw: {"blocked.example"}
    )
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    report = pipeline.normalize_playlist()
    assert report["entries_out"] == 1
    assert report.get("dropped_blocked_host", 1) == 1
    assert any("velho.example" in line for line in logs)


def test_build_stats_survives_vault_and_stability_failures(
    project_env, monkeypatch
) -> None:
    def broken_vault():
        raise pipeline.sqlite3.OperationalError("locked")

    def broken_stability():
        raise RuntimeError("catálogo corrompido")

    logs: list[str] = []
    monkeypatch.setattr(pipeline, "stream_vault_report", broken_vault)
    monkeypatch.setattr(pipeline, "catalog_stability_stats", broken_stability)
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )
    stats = pipeline.build_stats()
    assert stats["stream_vault"] == {} and stats["stability"] == {}
    assert any("cofre indisponivel" in line for line in logs)
    assert any("estabilidade indisponivel" in line for line in logs)


def _approved_candidate(root, run_id: str = "r1") -> None:
    folder = root / "cands" / run_id
    folder.mkdir(parents=True)
    (folder / "normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    (folder / "compare.json").write_text(
        json.dumps({"run_id": run_id, "status": "accepted"})
    )
    (folder / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "exporter": "catalog-direct-v3", "sha256": "abc"})
    )


def test_catalog_promote_and_activate_refuse_without_evidence(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(pipeline, "CANDIDATES_DIR", tmp_path / "cands")
    monkeypatch.setattr(pipeline, "CATALOG_PROMOTION_POINTER", tmp_path / "p.json")
    monkeypatch.setattr(pipeline, "CATALOG_ACTIVE_POINTER", tmp_path / "a.json")
    ok_gate = {"ready": True}
    ok_verify = {"snapshot_valid": True}
    _approved_candidate(tmp_path)
    with pytest.raises(RuntimeError, match="gate de cutover"):
        pipeline.catalog_promote("r1", gate={"ready": False}, verify=ok_verify)
    _approved_candidate(tmp_path, "r2")
    (tmp_path / "cands" / "r2" / "compare.json").write_text('{"status": "x"}')
    with pytest.raises(RuntimeError, match="candidato não aprovado"):
        pipeline.catalog_promote("r2", gate=ok_gate, verify=ok_verify)
    with pytest.raises(FileNotFoundError, match="catalog-promotion"):
        pipeline.catalog_activate("r1", gate=ok_gate, verify=ok_verify)
    (tmp_path / "p.json").write_text(json.dumps({"run_id": "outro"}))
    with pytest.raises(RuntimeError, match="pré-condições"):
        pipeline.catalog_activate("r1", gate=ok_gate, verify=ok_verify)
    pipeline.catalog_promote("r1", gate=ok_gate, verify=ok_verify)
    (tmp_path / "a.json").write_text(
        json.dumps({"run_id": "r0", "previous_pointer": {"x": 1}})
    )
    result = pipeline.catalog_activate("r1", gate=ok_gate, verify=ok_verify)
    assert result["status"] == "active"
    saved = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert saved["previous_pointer"] == {"run_id": "r0"}


def test_catalog_candidate_rejects_incomplete_evidence(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "CANDIDATES_DIR", tmp_path / "cands")
    _approved_candidate(tmp_path)
    (tmp_path / "cands" / "r1" / "normalized.m3u").unlink()
    with pytest.raises(RuntimeError, match="candidato não aprovado"):
        pipeline._catalog_candidate_approved("r1")


def test_catalog_commands_against_empty_catalog(monkeypatch, tmp_path) -> None:
    from iptv_catalog import CatalogStore

    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", tmp_path / "snaps")
    monkeypatch.setattr(pipeline, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(pipeline, "CURRENT_SNAPSHOT_POINTER", tmp_path / "cur.json")
    with CatalogStore(tmp_path / "catalog.db"):
        pass
    with pytest.raises(FileNotFoundError, match="snapshot normalizado"):
        pipeline.catalog_export_candidate("r1")
    snap = tmp_path / "snaps" / "r1"
    snap.mkdir(parents=True)
    (snap / "normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    with pytest.raises(ValueError, match="não concluído"):
        pipeline.catalog_export_candidate("r1")
    with pytest.raises(ValueError, match="inexistente no catálogo"):
        pipeline.catalog_backfill_structure("r1")
    with pytest.raises(ValueError, match="inexistente no catálogo"):
        pipeline.catalog_backfill_legacy_structure("r1")
    (tmp_path / "cur.json").write_text("[]", encoding="utf-8")
    ticks = iter([0.0, 0.0, 120.0, 120.0, 121.0, 122.0, 123.0, 124.0])
    monkeypatch.setattr(pipeline.time, "monotonic", lambda: next(ticks, 200.0))
    logs: list[str] = []
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )
    real_verify = CatalogStore.verify_integrity

    def verify_with_progress(self, *, progress=None):
        if progress is not None:
            progress()
            progress()
        return real_verify(self, progress=progress)

    monkeypatch.setattr(CatalogStore, "verify_integrity", verify_with_progress)
    result = pipeline.catalog_verify(deep=True)
    assert result["integrity_mode"] == "deep"
    assert result["snapshot_valid"] is False


def test_slow_lane_hosts_skip_healthy_and_hostless_rows(monkeypatch) -> None:
    slow = {
        "host": "Slow.Example",
        "fresh_tested": 50,
        "fresh_valid": 0,
        "wasted_probe_seconds": 1000,
        "fresh_success_rate": 0,
    }
    healthy = {**slow, "host": "ok.example", "fresh_success_rate": 99}
    hostless = {**slow, "host": ""}
    monkeypatch.setattr(pipeline, "DEFAULT_SLOW_LANE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_SLOW_LANE_RUNS", 2)
    monkeypatch.setattr(pipeline, "DEFAULT_SLOW_LANE_MIN_FAILS", 5)
    monkeypatch.setattr(pipeline, "DEFAULT_SLOW_LANE_MIN_AVG_SECONDS", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_SLOW_LANE_MAX_SUCCESS_PCT", 10)
    monkeypatch.setattr(
        pipeline,
        "_recent_full_host_rankings",
        lambda _n: [[slow, healthy, hostless], [slow]],
    )
    assert pipeline._load_slow_lane_hosts() == {"slow.example"}


def test_record_performance_run_keeps_stage_durations(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pipeline, "PERFORMANCE_HISTORY_PATH", tmp_path / "p.json")
    monkeypatch.setattr(
        pipeline,
        "_load_performance_history",
        lambda: [{"run_id": "r", "stage_durations_seconds": {"fetch": 2.0}}],
    )
    [row] = pipeline._record_performance_run({"run_id": "r", "valid": 1})
    assert row["stage_durations_seconds"] == {"fetch": 2.0}


def test_archive_outputs_replaces_profiles(monkeypatch, tmp_path) -> None:
    current = tmp_path / "current"
    profiles = current / "profiles"
    profiles.mkdir(parents=True)
    (profiles / "a.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(pipeline, "CURRENT_DIR", current)
    monkeypatch.setattr(pipeline, "PROFILE_CURRENT_DIR", profiles)
    monkeypatch.setattr(pipeline, "ARCHIVE_DIR", tmp_path / "archive")
    stale = tmp_path / "archive" / "2026-11-14" / "profiles"
    stale.mkdir(parents=True)
    (stale / "velho.m3u").write_text("x", encoding="utf-8")
    result = pipeline.archive_outputs("2026-11-14")
    assert result["files"] == ["profiles/"]
    assert sorted(p.name for p in stale.iterdir()) == ["a.m3u"]


def test_prune_snapshots_apply_removes_old(monkeypatch, tmp_path) -> None:
    import os

    snaps = tmp_path / "snaps"
    for index, name in enumerate(("a", "b", "c")):
        folder = snaps / name
        folder.mkdir(parents=True)
        os.utime(folder, (index, index))
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", snaps)
    monkeypatch.setattr(pipeline, "_pointer_run_ids", lambda: {"a"})
    result = pipeline.prune_snapshots(keep=1, apply=True)
    assert result["removed"] == ["b"]
    assert sorted(p.name for p in snaps.iterdir()) == ["a", "c"]


def test_host_concentration_alerts_attribute_multiple_drops(
    monkeypatch, tmp_path
) -> None:
    current = tmp_path / "current"
    current.mkdir()
    (current / "functional.m3u").write_text(
        "#EXTM3U\n"
        + "".join(f"http://a.example/{n}\n" for n in range(10))
        + "http:///sem-host\nrtmp://ignorado/1\n",
        encoding="utf-8",
    )
    (tmp_path / "host_counts.json").write_text(
        json.dumps(
            {
                "a.example": 600,
                "b.example": 900,
                "pequeno.example": 10,
                "cdn.bloqueado.example": 700,
                "a2.example": 600,
            }
        )
    )
    monkeypatch.setattr(pipeline, "CURRENT_DIR", current)
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        pipeline, "load_blocked_hosts", lambda **_kw: {"bloqueado.example"}
    )
    alerts = pipeline.host_concentration_alerts()
    assert alerts[0].startswith("Degradação: -")
    assert len(alerts) == 4
    saved = json.loads((tmp_path / "host_counts.json").read_text(encoding="utf-8"))
    assert saved == {"a.example": 10}


def test_validate_stream_timed_forwards_flags_and_bad_env(monkeypatch) -> None:
    seen: list[dict] = []

    def fake_validate(url, timeout, user_agent, **kwargs):
        seen.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(pipeline, "validate_stream", fake_validate)
    monkeypatch.setenv("IPTV_ACTIVE_TRANSIENT_RETRIES", "muitos")
    ok, detail, _latency = pipeline.validate_stream_timed(
        "http://x.test/a", 3, "ua", preflighted=True, headers={"Referer": "r"}
    )
    assert ok and detail == "ok"
    assert seen[0]["preflighted"] is True
    assert seen[0]["headers"] == {"Referer": "r"}


def test_validate_stream_sends_headers_and_names_unknown_signal(monkeypatch) -> None:
    commands: list[list[str]] = []
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", True)

    def fake_run(cmd, **_kwargs):
        commands.append(cmd)
        if "curl" in cmd[0] or cmd[0].endswith("curl"):
            return subprocess.CompletedProcess(cmd, 0, "200", "")
        return subprocess.CompletedProcess(cmd, -99, "", "")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    monkeypatch.setattr(pipeline, "_await_probe_memory_headroom", lambda: True)
    ok, detail = pipeline.validate_stream(
        "http://x.test/live.m3u8", 3, "ua", headers={"Referer": "r"}
    )
    assert ok is False and detail == "[transient] ffmpeg_signal=SIG99"
    assert "Referer: r" in commands[0]


def test_run_report_helpers_tolerate_missing_run_and_bad_manifest(
    project_env, monkeypatch
) -> None:
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: None)
    pipeline.record_run_stage("fetch", {"ok": True})
    pipeline.record_run_timing("fetch", {"seconds": 1})
    run = pipeline.PipelineRun.create([])
    path = project_env["reports"] / pipeline.today_str() / f"run-{run.run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"stages": [], "stage_timings": []}))
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: run)
    pipeline.record_run_stage("fetch", {"ok": True})
    path.write_text(json.dumps({"stages": [], "stage_timings": []}))
    pipeline.record_run_timing("fetch", {"seconds": 1})
    assert json.loads(path.read_text())["stage_timings"] == {"fetch": {"seconds": 1}}
    path.write_text(json.dumps({"stages": []}))
    pipeline._finish_run_report(run, "completed")
    assert json.loads(path.read_text())["stages"] == {}
    path.write_text("[]")
    pipeline.record_run_timing("merge", {"seconds": 2})
    assert json.loads(path.read_text()) == {"stage_timings": {"merge": {"seconds": 2}}}


def test_daily_workspace_without_current_and_grace_roundtrip(
    monkeypatch, tmp_path
) -> None:
    current = tmp_path / "playlists" / "current"
    grace = tmp_path / "grace.json"
    grace.write_text('{"v": 1}', encoding="utf-8")
    monkeypatch.setattr(pipeline, "CURRENT_DIR", current)
    monkeypatch.setattr(pipeline, "PROFILE_CURRENT_DIR", current / "profiles")
    monkeypatch.setattr(pipeline, "FUNCTIONAL_GRACE_PATH", grace)
    run = pipeline.PipelineRun.create([])
    with pipeline.daily_workspace(run) as (stage, legacy):
        assert stage.is_dir() and legacy == current
        pipeline.FUNCTIONAL_GRACE_PATH.write_text('{"v": 2}', encoding="utf-8")
    assert json.loads(grace.read_text(encoding="utf-8")) == {"v": 2}
    assert pipeline.CURRENT_DIR == current


def test_sync_legacy_current_replaces_profiles(tmp_path) -> None:
    source = tmp_path / "snap"
    (source / "profiles").mkdir(parents=True)
    (source / "profiles" / "novo.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    legacy = tmp_path / "legacy"
    (legacy / "profiles").mkdir(parents=True)
    (legacy / "profiles" / "velho.m3u").write_text("x", encoding="utf-8")
    pipeline.sync_legacy_current(source, legacy)
    assert [p.name for p in (legacy / "profiles").iterdir()] == ["novo.m3u"]


def test_quarantine_helpers_edges(monkeypatch, tmp_path) -> None:
    lines = [
        "# cabeçalho | http sem spec",
        "#|http://sem-nome.example/a.m3u",
        "# nome|ftp://x.example/a|g",
        "ativo|http://x.example/a.m3u|g",
    ]
    found = list(pipeline._iter_quarantined_lines(lines))
    assert [spec.url for _i, _l, spec in found] == ["http://sem-nome.example/a.m3u"]
    monkeypatch.setattr(pipeline, "CONFIG_DIR", tmp_path)
    assert pipeline.suggest_revival() == []


def test_load_discovered_specs_without_active_quarantine(monkeypatch, tmp_path) -> None:
    discovery = tmp_path / "discovered" / "2026-11-14"
    discovery.mkdir(parents=True)
    (discovery / "discovered_sources.txt").write_text(
        "disc-a|http://a.example/a.m3u|discovered\n", encoding="utf-8"
    )
    monkeypatch.setattr(pipeline, "DISCOVERY_DIR", tmp_path / "discovered")
    monkeypatch.setattr(
        pipeline, "DISCOVERED_QUARANTINE_PATH", tmp_path / "quarantine.json"
    )
    import iptv_source_triage

    url = "http://a.example/a.m3u"
    monkeypatch.setattr(
        iptv_source_triage,
        "active_discovered_quarantine",
        lambda *_a: {"outra-coisa"},
    )
    assert [spec.url for spec in pipeline.load_discovered_specs()] == [url]


def test_suggest_quarantine_skips_rows_without_source(monkeypatch, tmp_path) -> None:
    day = tmp_path / "2026-11-14"
    day.mkdir()
    (day / "ranking.csv").write_text(
        "source,total,tested,valid,success_rate\n,100,100,0,0\n", encoding="utf-8"
    )
    monkeypatch.setattr(pipeline, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "CONFIG_DIR", tmp_path)
    (tmp_path / "sources.txt").write_text("", encoding="utf-8")
    assert pipeline.suggest_quarantine("2026-11-14") == []


def test_pls_without_count_uses_file_keys_and_epg_rejects_bad_url(tmp_path) -> None:
    pls = tmp_path / "nocount.pls"
    pls.write_text(
        "[playlist]\nFile1=http://x.test/1\nFile2=http://x.test/2\n",
        encoding="utf-8",
    )
    assert len(pipeline.parse_pls(pls, _source())) == 2
    assert pipeline._looks_like_hls_manifest(pls) is False
    hls = tmp_path / "live.m3u8"
    hls.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:6\n", encoding="utf-8")
    assert pipeline._looks_like_hls_manifest(hls) is True


def test_suggest_transient_hosts_requires_volume_and_rate() -> None:
    rows = pipeline.suggest_transient_hosts(
        {"pouco.example", "estavel.example", "caiu.example"},
        {"estavel.example": 10, "caiu.example": 150},
        min_urls=100,
        total_by_host={"pouco.example": 5, "estavel.example": 500, "caiu.example": 200},
    )
    assert [row["host"] for row in rows] == ["caiu.example"]


def test_record_rendered_structure_without_catalog(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    pipeline._record_rendered_structure(tmp_path / "normalized.m3u")


def test_invalid_float_setting_uses_default(monkeypatch):
    monkeypatch.setenv("IPTV_TEST_SECONDS", "inválido")
    assert pipeline._env_float("IPTV_TEST_SECONDS", 2.5) == 2.5


@pytest.mark.parametrize(
    ("title", "attrs", "reviewed"),
    [
        ("Globo SP", {}, False),
        ("Canal", {"tvg-country": "BR", "tvg-id": "canal.sp"}, True),
        ("Canal", {"tvg-country": "BR", "group-title": "SP"}, False),
        ("Globo SP USA", {"tvg-country": "BR"}, True),
        ("Globo SP", {"tvg-country": "BR", "group-title": "PT"}, True),
    ],
)
def test_local_state_rejects_weak_or_conflicting_evidence(title, attrs, reviewed):
    entry = pipeline.Entry("lista", "", "", "", "https://tv.test/a", title, attrs)
    assert pipeline._local_state(entry, reviewed) == ""


@pytest.mark.parametrize(
    ("attrs", "source", "classified", "expected"),
    [
        ({"tvg-country": "all", "tvg-id": "canal.us@US"}, "lista", "unknown", "us"),
        ({"tvg-id": "canal.br@regional"}, "lista", "br", "unknown"),
        ({}, "br-lista", "br", "unknown"),
    ],
)
def test_edition_requires_consistent_channel_evidence(
    attrs, source, classified, expected
):
    entry = pipeline.Entry(
        source, "", "", "", "https://tv.test/a", "Canal Sintético", attrs
    )
    assert pipeline._linear_edition(entry, classified) == expected


def test_classify_sources_finds_archive_before_incomplete_newer_days(project_env):
    root = project_env["reports"]
    archive = root / "2026-12-01" / "runs" / "anterior"
    archive.mkdir(parents=True)
    (archive / "merge.json").write_text(
        json.dumps({"source_files": [{}, {"file": "teste.m3u", "linear": 4, "vod": 0}]})
    )
    for day in ("2026-12-01", "2026-12-02"):
        folder = root / day
        folder.mkdir(exist_ok=True)
        (folder / "validation.json").write_text("{}")
    result = pipeline.classify_sources(as_json=True)
    assert result["date"] == "2026-12-01"
    assert [item["source"] for item in result["linear"]] == ["teste"]


def test_sources_cli_reports_missing_merge(project_env, monkeypatch, capsys):
    import sys

    monkeypatch.setattr(sys, "argv", ["streamworks", "sources", "classify"])
    assert pipeline.main() == 1
    assert "nenhum relatório de merge" in capsys.readouterr().err


def test_stats_before_first_report_have_empty_history(project_env, monkeypatch):
    monkeypatch.setattr(pipeline, "REPORTS_DIR", project_env["tmp"] / "missing")
    assert pipeline.build_stats()["history"] == []


def test_archive_tolerates_another_worker_moving_the_owner(project_env, monkeypatch):
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "daily")
    day = project_env["reports"] / pipeline.today_str()
    day.mkdir(exist_ok=True, parents=True)
    owner = day / "run.json"
    owner.write_text('{"run_id":"previous"}')
    read = pipeline.read_json_file

    def read_then_move(path, default):
        data = read(path, default)
        if path == owner:
            path.rename(day / "run-previous.json")
        return data

    monkeypatch.setattr(pipeline, "read_json_file", read_then_move)
    assert pipeline._preserve_previous_run_reports("next") == 0
    assert json.loads((day / "run-previous.json").read_text())["run_id"] == "previous"


def test_probe_without_hostname_reports_timeout(monkeypatch):
    monkeypatch.setattr(
        pipeline, "_validate_stream_timed_compat", lambda *args: (False, "timeout", 0.0)
    )
    limiter = pipeline._ProbeConcurrency(1)
    assert limiter.probe("http:///live", 1, "teste", {}) == (False, "timeout", 0.0)


def test_prefilter_cuts_two_unreachable_hosts(project_env, monkeypatch):
    urls = [f"https://{name}.test/{i}" for name in ("a", "b") for i in range(3)]
    _write_playlist(project_env["current"], urls)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER", True)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER_MIN_URLS", 3)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER_SAMPLE", 2)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT", 1)
    monkeypatch.setattr(
        pipeline, "validate_stream", lambda *args, **kwargs: (False, "timeout")
    )
    report = pipeline.validate_playlist(workers=1, use_cache=False)
    assert report["host_prefilter_skipped"] == report["not_tested"] == 6


def test_logo_scan_without_external_index_or_extended_ttl(project_env, monkeypatch):
    _write_playlist(project_env["current"], ["https://tv.test/live"])
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_CHANNEL_INDEX", False)
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_TTL", 0)
    report = pipeline.scan_logos(project_env["current"] / "normalized.m3u")
    assert report["channel_logo_index_source"] == "disabled"
    assert report["without_declared_logo"] == 1


@pytest.mark.parametrize("scope", ["vod", "linear"])
def test_normalization_keeps_only_requested_kind(project_env, scope):
    source = project_env["current"] / "master.m3u"
    source.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-name="Mozilla/5.0 (X11; Linux) like Gecko) Chrome/1",-1 tvg-id="",Real Crime Uncovered (720p)\nhttps://tv.test/live.m3u8\n#EXTINF:-1 group-title="Filmes",Filme (2020)\nhttps://vod.test/movie/a/b/12.mp4\n'
    )
    pipeline.normalize_playlist(source, scope=scope)
    output = "vod-normalized.m3u" if scope == "vod" else "normalized.m3u"
    text = (source.parent / output).read_text()
    assert ("vod.test" in text) == (scope == "vod")
    assert ("Real Crime Uncovered" in text) == (scope == "linear")
    assert "Mozilla" not in text


def test_profile_exclusion_respects_explicit_entry_notes(project_env):
    (project_env["current"] / "normalized.m3u").write_text(
        '#EXTM3U\n#EXTINF:-1 iptv-notes="ocultar",Canal A\nhttps://tv.test/a\n#EXTINF:-1,Canal B\nhttps://tv.test/b\n'
    )
    (project_env["config"] / "profiles.json").write_text(
        json.dumps([{"slug": "teste", "include": ["Canal"], "exclude": ["ocultar"]}])
    )
    pipeline.build_profiles()
    text = (project_env["profile_current"] / "teste.m3u").read_text()
    assert "tv.test/b" in text and "tv.test/a" not in text
