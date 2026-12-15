"""Branches defensivos de proxy, discovery, desktop e reidratação do catálogo."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import iptv_pipeline as pipeline
import pytest


def test_install_socks_patch_routes_public_and_bypasses_private(monkeypatch) -> None:
    events: list[tuple] = []

    class FakeSocket:
        def set_proxy(self, *args, **kwargs) -> None:
            events.append(("proxy", args, kwargs))

        def settimeout(self, timeout) -> None:
            events.append(("timeout", timeout))

        def connect(self, address) -> None:
            events.append(("connect", address))

    fake_socks = SimpleNamespace(SOCKS5=5, SOCKS4=4, socksocket=FakeSocket)
    monkeypatch.setitem(sys.modules, "socks", fake_socks)
    monkeypatch.setattr(pipeline, "_SOCKET_PATCHED", False)
    monkeypatch.setattr(pipeline, "_socks_settings", lambda: (5, "proxy.test", 1080))
    monkeypatch.setattr(
        pipeline,
        "_ORIG_CREATE_CONNECTION",
        lambda address, timeout, source: ("direct", address, timeout, source),
    )
    monkeypatch.setattr(pipeline, "_is_no_proxy_host", lambda host: host == "localhost")
    # O patch troca socket.create_connection global; sem isto o proxy falso
    # vazava para os testes seguintes que abrem conexões HTTP reais.
    monkeypatch.setattr(
        pipeline.socket, "create_connection", pipeline.socket.create_connection
    )

    pipeline._install_socks_patch()

    assert pipeline._SOCKET_PATCHED is True
    assert pipeline.socket.create_connection(("localhost", 80), 1, None)[0] == "direct"
    result = pipeline.socket.create_connection(("public.test", 443), 2, None)
    assert isinstance(result, FakeSocket)
    assert events == [
        ("proxy", (5, "proxy.test", 1080), {"rdns": True}),
        ("timeout", 2),
        ("connect", ("public.test", 443)),
    ]
    pipeline._install_socks_patch()


def test_install_socks_patch_noops_without_settings_or_dependency(monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "_SOCKET_PATCHED", False)
    monkeypatch.setattr(pipeline, "_socks_settings", lambda: None)
    pipeline._install_socks_patch()
    assert pipeline._SOCKET_PATCHED is False

    monkeypatch.setattr(pipeline, "_socks_settings", lambda: (5, "proxy", 1080))
    monkeypatch.delitem(sys.modules, "socks", raising=False)
    real_import = __import__

    def reject_socks(name, *args, **kwargs):
        if name == "socks":
            raise ImportError("missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", reject_socks)
    pipeline._install_socks_patch()
    assert pipeline._SOCKET_PATCHED is False


def test_urllib_opener_uses_only_http_proxies(monkeypatch) -> None:
    handlers: list[object] = []
    monkeypatch.setattr(pipeline, "_HTTP_PROXY", "http://proxy.test:8080")
    monkeypatch.setattr(pipeline, "_HTTPS_PROXY", "socks5://proxy.test:1080")
    monkeypatch.setattr(pipeline, "_NO_PROXY", "localhost")
    monkeypatch.setattr(
        pipeline, "build_opener", lambda handler: handlers.append(handler) or "opener"
    )
    assert pipeline._build_urllib_opener() == "opener"
    assert handlers

    monkeypatch.setattr(pipeline, "_HTTP_PROXY", "")
    monkeypatch.setattr(pipeline, "_HTTPS_PROXY", "")
    monkeypatch.setattr(pipeline, "_NO_PROXY", "")
    assert pipeline._build_urllib_opener() is None


def test_desktop_notification_disabled_missing_success_and_failure(monkeypatch) -> None:
    monkeypatch.setenv("IPTV_NO_NOTIFY", "1")
    assert pipeline.notify_desktop("title") is False
    monkeypatch.delenv("IPTV_NO_NOTIFY")
    monkeypatch.setattr(pipeline.shutil, "which", lambda _name: None)
    assert pipeline.notify_desktop("title") is False
    monkeypatch.setattr(pipeline.shutil, "which", lambda _name: "/usr/bin/notify-send")
    commands: list[list[str]] = []
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda command, **_kwargs: commands.append(command),
    )
    assert pipeline.notify_desktop("title", "body", urgency="critical") is True
    assert "--urgency=critical" in commands[0]
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("session gone")),
    )
    assert pipeline.notify_desktop("title") is False


def test_discover_seed_allowlist_cache_network_and_write_failures(
    tmp_path: Path, monkeypatch
) -> None:
    seed = pipeline.SourceSpec(
        "Seed", "https://seed.test/index.html", "group", "", "fetch"
    )
    out = tmp_path / "out"
    cache = tmp_path / "cache"
    out.mkdir()
    cache.mkdir()
    denied = pipeline._discover_fetch_seed(seed, ["other.test"], out, cache)
    assert denied[2] == "host fora da allowlist"

    monkeypatch.setattr(pipeline, "_DISCOVER_CACHE_TTL", 3600)
    cache.joinpath("seed.html").write_text("cached", encoding="utf-8")
    cache.joinpath("seed.meta").write_text(str(pipeline.time.time()), encoding="utf-8")
    assert pipeline._discover_fetch_seed(seed, ["seed.test"], out, cache)[1] == "cached"

    cache.joinpath("seed.meta").write_text("invalid", encoding="utf-8")
    monkeypatch.setattr(
        pipeline,
        "http_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("offline")),
    )
    assert (
        pipeline._discover_fetch_seed(seed, ["seed.test"], out, cache)[2] == "offline"
    )

    monkeypatch.setattr(pipeline, "http_text", lambda *_args, **_kwargs: "fresh")
    result = pipeline._discover_fetch_seed(seed, ["seed.test"], out, cache)
    assert result[1:] == ("fresh", None)
    assert out.joinpath("seed.html").read_text(encoding="utf-8") == "fresh"


@pytest.mark.parametrize(
    ("content", "marker"),
    [
        ("<!doctype html><html>", "<!doctype html"),
        ("#EXTM3U\nhttps://stream.test/x", None),
        ('<?xml version="1.0"?><playlist></playlist>', None),
        ("[playlist]\nFile1=https://stream.test/x", None),
        ("plain text", None),
    ],
)
def test_error_page_detection_formats(
    tmp_path: Path, content: str, marker: str | None
) -> None:
    path = tmp_path / "source"
    path.write_text(content, encoding="utf-8")
    assert pipeline._looks_like_error_page(path) == marker
    assert pipeline._looks_like_error_page(tmp_path / "missing") is None


def test_discovery_link_extraction_limits_filters_and_resolves_relative() -> None:
    seed = pipeline.SourceSpec("seed", "https://seed.test/path/index.html", "g")
    page = """
      <a href="relative.m3u">relative</a>
      https://allowed.test/live.m3u8
      https://allowed.test/nsfw/list.m3u
      ftp://allowed.test/file.m3u
      https://blocked.test/list.m3u
    """
    valid, raw = pipeline._discover_extract_links(
        seed, page, 20, ["seed.test", "allowed.test"]
    )
    assert raw >= 4
    assert valid == {
        "https://seed.test/path/relative.m3u",
        "https://allowed.test/live.m3u8",
    }


def test_discovery_is_deterministic_when_duplicate_seed_finishes_first(
    project_env, monkeypatch
) -> None:
    first = pipeline.SourceSpec("seed-a", "https://seed-a.test", "group-a")
    second = pipeline.SourceSpec("seed-b", "https://seed-b.test", "group-b")
    shared = "https://allowed.test/shared.m3u"
    monkeypatch.setattr(pipeline, "load_seed_specs", lambda: [first, second])
    monkeypatch.setattr(pipeline, "load_allowlist", lambda: [])

    def fetched(seed, *_args):
        if seed is first:
            time.sleep(0.03)
        return seed, shared, None

    monkeypatch.setattr(pipeline, "_discover_fetch_seed", fetched)
    report = pipeline.discover_sources(workers=2)
    discovered = Path(report["output"]).read_text(encoding="utf-8")

    assert "disc_seed-a_001|" in discovered
    assert "|group-a|" in discovered
    assert "disc_seed-b" not in discovered


def test_failed_discovery_seed_keeps_its_previous_candidates(
    project_env, monkeypatch
) -> None:
    latest = project_env["data"] / "discovered" / "latest"
    latest.mkdir(parents=True)
    latest.joinpath("discovered_sources.txt").write_text(
        "disc_seed-a_001|https://old.test/a.m3u|group-a|seed=seed-a;host=old.test|fetch\n",
        encoding="utf-8",
    )
    first = pipeline.SourceSpec("seed-a", "https://seed-a.test", "group-a")
    second = pipeline.SourceSpec("seed-b", "https://seed-b.test", "group-b")
    monkeypatch.setattr(pipeline, "load_seed_specs", lambda: [first, second])
    monkeypatch.setattr(pipeline, "load_allowlist", lambda: [])

    def fetched(seed, *_args):
        if seed is first:
            return seed, None, "offline"
        return seed, "https://new.test/b.m3u", None

    monkeypatch.setattr(pipeline, "_discover_fetch_seed", fetched)
    report = pipeline.discover_sources(workers=2)
    output = Path(report["output"]).read_text(encoding="utf-8")

    assert report["preserved_from_previous"] == 1
    assert "https://old.test/a.m3u" in output
    assert "https://new.test/b.m3u" in output


def test_empty_discovery_preserves_last_known_good_inventory(
    project_env, monkeypatch
) -> None:
    latest = project_env["data"] / "discovered" / "latest"
    latest.mkdir(parents=True)
    previous = "old|https://old.test/list.m3u|old|stable|fetch\n"
    latest.joinpath("discovered_sources.txt").write_text(previous, encoding="utf-8")
    seed = pipeline.SourceSpec("seed", "https://seed.test", "group")
    monkeypatch.setattr(pipeline, "load_seed_specs", lambda: [seed])
    monkeypatch.setattr(pipeline, "load_allowlist", lambda: [])
    monkeypatch.setattr(
        pipeline, "_discover_fetch_seed", lambda *_args: (seed, "sem links", None)
    )

    report = pipeline.discover_sources(workers=1)

    assert report["discovered"] == 0
    assert report["latest_updated"] is False
    assert latest.joinpath("discovered_sources.txt").read_text() == previous


def test_discovery_link_extraction_normalizes_github_and_placeholders() -> None:
    """Links de repositório do GitHub e entidades HTML geravam fetch garantido inútil.

    A página do GitHub linka `blob/`, que devolve HTML, e o índice de playlists
    do iptv-org escreve o placeholder `&lt;FILENAME&gt;`. Ambos eram aceitos como
    fonte, falhavam todo dia e só eram contidos pelo backoff de discovery.
    """
    seed = pipeline.SourceSpec("seed", "https://github.com/owner/repo", "g")
    page = """
      <a href="/owner/repo/blob/main/lista.m3u">lista</a>
      https://github.com/Free-TV/IPTV/blob/master/playlist.m3u8
      https://iptv-org.github.io/iptv/raw/&lt;FILENAME&gt;.m3u
      https://raw.githubusercontent.com/owner/repo/main/COUNTRY.m3u
      https://raw.githubusercontent.com/owner/repo/main/{country}.m3u8
      https://raw.githubusercontent.com/owner/repo/main/ok.m3u
    """
    valid, _ = pipeline._discover_extract_links(
        seed,
        page,
        20,
        ["github.com", "raw.githubusercontent.com", "iptv-org.github.io"],
    )
    assert valid == {
        "https://raw.githubusercontent.com/owner/repo/main/lista.m3u",
        "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8",
        "https://raw.githubusercontent.com/owner/repo/main/ok.m3u",
    }


def test_fetch_manifest_rejects_http_200_without_playlist_content(
    tmp_path: Path,
) -> None:
    spec = pipeline.SourceSpec("fake", "https://source.test/list.m3u", "group")
    target = tmp_path / "fake.m3u"
    target.write_text("service temporarily unavailable", encoding="utf-8")

    manifest = pipeline._fetch_manifest_entry(
        spec, target, True, "http=200", target.stat().st_size
    )

    assert manifest["status"] == "fail"
    assert manifest["lines"] == 0
    assert not target.exists()


def test_direct_hls_source_is_materialized_as_one_stream(tmp_path: Path) -> None:
    spec = pipeline.SourceSpec(
        "direct-live", "https://stream.test/live.m3u8?token=x", "country/br/direct"
    )
    target = tmp_path / "direct.m3u"
    target.write_text(
        "#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\nsegment-1.ts\n",
        encoding="utf-8",
    )

    manifest = pipeline._fetch_manifest_entry(
        spec, target, True, "http=200", target.stat().st_size
    )
    entries = list(pipeline.iter_playlist_file(target, spec))

    assert manifest["status"] == "ok"
    assert manifest["direct_stream"] is True
    assert len(entries) == 1
    assert entries[0].url == spec.url
    assert entries[0].title == "direct-live"


def test_channel_list_with_hls_metadata_is_not_materialized(tmp_path: Path) -> None:
    spec = pipeline.SourceSpec("channels", "https://source.test/list.m3u8", "group")
    target = tmp_path / "channels.m3u"
    target.write_text(
        '#EXTM3U\n#EXT-X-SESSION-DATA:DATA-ID="x",VALUE="y"\n'
        '#EXTINF:-1 tvg-name="Canal",Canal\nhttps://stream.test/live.m3u8\n',
        encoding="utf-8",
    )

    manifest = pipeline._fetch_manifest_entry(
        spec, target, True, "http=200", target.stat().st_size
    )

    assert manifest["direct_stream"] is False
    assert [entry.url for entry in pipeline.iter_playlist_file(target, spec)] == [
        "https://stream.test/live.m3u8"
    ]


def test_hls_master_is_materialized_as_one_stream(tmp_path: Path) -> None:
    spec = pipeline.SourceSpec("master", "https://stream.test/master.m3u8", "group")
    target = tmp_path / "master.m3u"
    target.write_text(
        "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000000\nlow.m3u8\n",
        encoding="utf-8",
    )

    manifest = pipeline._fetch_manifest_entry(
        spec, target, True, "http=200", target.stat().st_size
    )

    assert manifest["direct_stream"] is True
    assert [entry.url for entry in pipeline.iter_playlist_file(target, spec)] == [
        spec.url
    ]


def test_async_fetch_removes_inline_basic_auth_from_request_url(
    project_env, monkeypatch
) -> None:
    spec = pipeline.SourceSpec(
        "private",
        "https://user:password@source.test/list.m3u",
        "private",
    )
    captured = []
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: [spec])
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", True)

    def download_batch(**kwargs):
        job = kwargs["jobs"][0]
        captured.append(job)
        job.target.parent.mkdir(parents=True, exist_ok=True)
        job.target.write_text(
            "#EXTM3U\n#EXTINF:-1,Canal\nhttps://stream.test/live.m3u8\n",
            encoding="utf-8",
        )
        return {
            job.key: pipeline.HttpDownloadResult(
                job.key, True, 200, job.target.stat().st_size, "audio/x-mpegurl"
            )
        }, {}

    monkeypatch.setattr(pipeline, "run_http_download_batch", download_batch)
    report = pipeline.fetch_sources(workers=1)

    assert report["ok"] == 1
    assert captured[0].url == "https://source.test/list.m3u"
    assert captured[0].authorization.startswith("Basic ")
    assert "password" not in captured[0].url


def test_catalog_snapshot_url_metadata_indices_detect_ambiguity(tmp_path: Path) -> None:
    snapshot = tmp_path / "normalized.m3u"
    snapshot.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-logo="https://logo.test/one.png",One\n'
        "https://stream.test/live.m3u8\n"
        "#KODIPROP:inputstream.adaptive.license_key=https://license.test/one\n"
        '#EXTINF:-1 tvg-logo="https://logo.test/two.png",Two\n'
        "https://stream.test/live.m3u8\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="atributo ambígua"):
        pipeline._catalog_snapshot_attribute_url_index(snapshot)

    snapshot.write_text(
        "#EXTM3U\n"
        "#KODIPROP:license=https://license.test/one\n"
        "#EXTINF:-1,One\nhttps://stream.test/live.m3u8\n"
        "#KODIPROP:license=https://license.test/two\n"
        "#EXTINF:-1,Two\nhttps://stream.test/live.m3u8\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="extra ambígua"):
        pipeline._catalog_snapshot_extra_url_index(snapshot)


def test_fetch_sources_async_mixed_results_limit_and_auth(
    project_env, monkeypatch
) -> None:
    specs = [
        pipeline.SourceSpec(
            "good", "https://user:secret@source.test/good.m3u", "group"
        ),
        pipeline.SourceSpec("bad", "https://source.test/bad.m3u", "group"),
        pipeline.SourceSpec("limited", "https://source.test/third.m3u", "group"),
    ]
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: specs)
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", True)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)

    def download_batch(*, jobs, **_kwargs):
        jobs[0].target.parent.mkdir(parents=True, exist_ok=True)
        jobs[0].target.write_text(
            "#EXTM3U\nhttps://stream.test/live\n", encoding="utf-8"
        )
        assert jobs[0].authorization is not None
        return {
            "0": pipeline.HttpDownloadResult(
                "0", True, 200, jobs[0].target.stat().st_size, "audio/x-mpegurl"
            ),
            "1": pipeline.HttpDownloadResult(
                "1",
                False,
                None,
                0,
                "",
                pipeline.FailureKind.HTTP_5XX,
                "unavailable",
            ),
        }, {}

    monkeypatch.setattr(pipeline, "run_http_download_batch", download_batch)
    result = pipeline.fetch_sources(workers=2, progress_every=1, limit=2)
    assert result["total"] == 2
    assert result["ok"] == 1
    assert result["fail"] == 1
    assert result["limit"] == 2
    assert (
        project_env["reports"] / pipeline.today_str() / "fetch-limit-2.tsv"
    ).exists()


def test_fetch_sources_removes_same_day_stale_raw_before_download(
    project_env, monkeypatch
) -> None:
    """Segundo daily no mesmo dia não pode reingerir fonte agora exaustiva."""
    today_raw = project_env["raw"] / pipeline.today_str()
    stale = today_raw / "exhaustive" / "giant.m3u"
    stale.parent.mkdir(parents=True)
    stale.write_text(
        "#EXTM3U\n#EXTINF:-1,Giant stale\nhttps://stale.test/live.m3u8\n",
        encoding="utf-8",
    )
    spec = pipeline.SourceSpec("daily", "https://source.test/daily.m3u", "daily")
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: [spec])
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", True)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)

    def download_batch(*, jobs, **_kwargs):
        target = jobs[0].target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            "#EXTM3U\n#EXTINF:-1,Daily\nhttps://daily.test/live.m3u8\n",
            encoding="utf-8",
        )
        return {
            jobs[0].key: pipeline.HttpDownloadResult(
                jobs[0].key,
                True,
                200,
                target.stat().st_size,
                "audio/x-mpegurl",
            )
        }, {}

    monkeypatch.setattr(pipeline, "run_http_download_batch", download_batch)

    report = pipeline.fetch_sources(workers=1)
    merged = pipeline.merge_playlists(today_raw)

    assert report["ok"] == 1
    assert report["replaced_raw_files"] == 1
    assert not stale.exists()
    assert merged["entries"] == 1
    normalized = (project_env["current"] / "master.m3u").read_text(encoding="utf-8")
    assert "stale.test" not in normalized
    assert "daily.test" in normalized


def test_fetch_sources_async_failure_falls_back_to_legacy(
    project_env, monkeypatch
) -> None:
    spec = pipeline.SourceSpec("source", "https://source.test/list.m3u", "group")
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: [spec])
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", True)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(
        pipeline,
        "run_http_download_batch",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("aiohttp unavailable")),
    )

    def legacy(current, out_dir, _timeout, _limiter):
        target = out_dir / current.group / f"{current.name}.m3u"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("#EXTM3U\n", encoding="utf-8")
        return {
            "name": current.name,
            "group": current.group,
            "url": current.url,
            "file": str(target),
            "status": "ok",
            "bytes": target.stat().st_size,
            "detail": "legacy",
            "mode": current.mode,
            "lines": 1,
        }

    monkeypatch.setattr(pipeline, "fetch_one_source", legacy)
    monkeypatch.setattr(pipeline, "_DEFAULT_FETCH_ONE_SOURCE", legacy)
    result = pipeline.fetch_sources(workers=1)
    assert result["ok"] == 1


def test_fetch_sources_contains_legacy_worker_exception(
    project_env, monkeypatch
) -> None:
    spec = pipeline.SourceSpec("broken", "https://source.test/list.m3u", "group")
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: [spec])
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", False)
    monkeypatch.setattr(
        pipeline,
        "fetch_one_source",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk error")),
    )
    result = pipeline.fetch_sources(workers=1, progress_every=0)
    assert result["fail"] == 1
    manifest = (project_env["reports"] / pipeline.today_str() / "fetch.json").read_text(
        encoding="utf-8"
    )
    assert "exception: disk error" in manifest


def test_discovered_fetch_backoff_skips_then_retries_without_persisting_url(
    project_env, monkeypatch
) -> None:
    secret_url = "https://user:very-secret@source.test/discovered.m3u?token=hidden"
    spec = pipeline.SourceSpec(
        "discovered",
        secret_url,
        "discovery",
        discovered=True,
    )
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: [spec])
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", False)
    monkeypatch.setattr(pipeline, "DEFAULT_DISCOVER_FETCH_BACKOFF", True)
    monkeypatch.setattr(pipeline, "DEFAULT_DISCOVER_FETCH_BACKOFF_MIN_FAILURES", 3)
    monkeypatch.setattr(pipeline, "DEFAULT_DISCOVER_FETCH_BACKOFF_MAX_RUNS", 14)
    calls = 0

    def fail_fetch(current, out_dir, *_args, **_kwargs):
        nonlocal calls
        calls += 1
        target = out_dir / current.group / f"{current.name}.m3u"
        return {
            "name": current.name,
            "group": current.group,
            "url": current.url,
            "file": str(target),
            "status": "fail",
            "bytes": 0,
            "detail": "offline",
            "mode": current.mode,
            "lines": 0,
        }

    monkeypatch.setattr(pipeline, "fetch_one_source", fail_fetch)
    for _ in range(3):
        report = pipeline.fetch_sources(workers=1, progress_every=0)
        assert report["fail"] == 1
    assert calls == 3

    cached = project_env["raw"] / "2026-07-01" / "discovery" / "discovered.m3u"
    cached.parent.mkdir(parents=True)
    cached.write_text("#EXTM3U\nhttps://stream.test/live\n", encoding="utf-8")
    monkeypatch.setattr(pipeline, "DEFAULT_MIRROR_MAX_AGE_DAYS", 365)

    skipped = pipeline.fetch_sources(workers=1, progress_every=0)
    assert skipped["backoff_skipped"] == 1
    assert skipped["recovered"] == 1
    assert skipped["fail"] == 0
    assert calls == 3

    retried = pipeline.fetch_sources(workers=1, progress_every=0)
    assert retried["backoff_skipped"] == 0
    assert retried["fail"] == 0  # tentativa real falhou, mas o cache recuperou
    assert calls == 4
    state_raw = pipeline._discover_fetch_backoff_path().read_text(encoding="utf-8")
    assert secret_url not in state_raw
    assert "very-secret" not in state_raw
    assert "hidden" not in state_raw
    assert json.loads(state_raw)["sources"] == {}


def test_fetch_backoff_never_skips_versioned_source(project_env, monkeypatch) -> None:
    spec = pipeline.SourceSpec("versioned", "https://source.test/list.m3u", "main")
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: [spec])
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", False)
    monkeypatch.setattr(pipeline, "DEFAULT_DISCOVER_FETCH_BACKOFF", True)
    pipeline._save_discover_fetch_backoff(
        {
            pipeline._discover_fetch_backoff_key(spec): {
                "consecutive_failures": 10,
                "remaining_runs": 14,
            }
        }
    )
    calls = 0

    def ok_fetch(current, out_dir, *_args, **_kwargs):
        nonlocal calls
        calls += 1
        target = out_dir / current.group / f"{current.name}.m3u"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("#EXTM3U\nhttps://source.test/1.ts\n", encoding="utf-8")
        return pipeline._fetch_manifest_entry(
            current, target, True, "ok", target.stat().st_size
        )

    monkeypatch.setattr(pipeline, "fetch_one_source", ok_fetch)
    report = pipeline.fetch_sources(workers=1, progress_every=0)
    assert calls == 1
    assert report["ok"] == 1
    assert report["backoff_skipped"] == 0


def test_async_fetch_preserves_manifest_indexes_when_backoff_has_no_cache(
    project_env, monkeypatch
) -> None:
    skipped = pipeline.SourceSpec(
        "skipped",
        "https://discovery.test/list.m3u",
        "discovery",
        discovered=True,
    )
    active = pipeline.SourceSpec("active", "https://source.test/list.m3u", "main")
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: [skipped, active])
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", True)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "DEFAULT_DISCOVER_FETCH_BACKOFF", True)
    pipeline._save_discover_fetch_backoff(
        {
            pipeline._discover_fetch_backoff_key(skipped): {
                "consecutive_failures": 3,
                "remaining_runs": 1,
            }
        }
    )

    def batch(*, jobs, **_kwargs):
        assert [job.key for job in jobs] == ["1"]
        jobs[0].target.parent.mkdir(parents=True, exist_ok=True)
        jobs[0].target.write_text(
            "#EXTM3U\nhttps://source.test/1.ts\n", encoding="utf-8"
        )
        return {
            "1": pipeline.HttpDownloadResult(
                "1", True, 200, jobs[0].target.stat().st_size, "audio/x-mpegurl"
            )
        }, {}

    monkeypatch.setattr(pipeline, "run_http_download_batch", batch)
    report = pipeline.fetch_sources(workers=1, progress_every=0)
    manifest = json.loads(
        (project_env["reports"] / pipeline.today_str() / "fetch.json").read_text(
            encoding="utf-8"
        )
    )

    assert report["total"] == 2
    assert report["ok"] == 1
    assert report["fail"] == 0
    assert report["backoff_skipped"] == 1
    assert [row["name"] for row in manifest] == ["skipped", "active"]
    assert manifest[0]["status"] == "backoff"
    assert manifest[1]["status"] == "ok"


def test_quarantine_suggestions_classify_low_rate_and_high_volume(project_env) -> None:
    day = "2026-07-22"
    report = project_env["reports"] / day
    report.mkdir(parents=True)
    report.joinpath("ranking.csv").write_text(
        "source,total,valid,success_rate\n"
        "low,100,1,1\n"
        "volume,2000,100,10\n"
        "healthy,100,99,99\n"
        "invalid,bad,row,value\n",
        encoding="utf-8",
    )
    project_env["config"].joinpath("sources.txt").write_text(
        "# comment\n"
        "invalid-line\n"
        "low | https://source.test/low.m3u\n"
        "volume | https://source.test/volume.m3u\n"
        "healthy | https://source.test/healthy.m3u\n",
        encoding="utf-8",
    )
    suggestions = pipeline.suggest_quarantine(
        day,
        min_success_pct=5,
        min_total=20,
        volume_success_pct=15,
        volume_min_invalid=1000,
    )
    assert [(item["source"], item["reason"]) for item in suggestions] == [
        ("low", "low_rate"),
        ("volume", "high_volume"),
    ]


def test_quarantine_missing_ranking_and_no_low_health(project_env) -> None:
    with pytest.raises(FileNotFoundError, match="ranking.csv"):
        pipeline.suggest_quarantine("2026-01-01")
    report = project_env["reports"] / "2026-01-02"
    report.mkdir(parents=True)
    report.joinpath("ranking.csv").write_text(
        "source,total,valid,success_rate\nhealthy,100,100,100\n", encoding="utf-8"
    )
    assert pipeline.suggest_quarantine("2026-01-02") == []


def test_apply_blocked_hosts_deduplicates_and_preserves_existing_file(
    project_env,
) -> None:
    blocked = project_env["config"] / "blocked_hosts.txt"
    blocked.write_text("existing.test", encoding="utf-8")
    assert pipeline.apply_blocked_hosts([]) == 0
    assert (
        pipeline.apply_blocked_hosts(
            [{"host": "existing.test", "streams": 10}, {"host": "", "streams": 2}]
        )
        == 0
    )
    assert (
        pipeline.apply_blocked_hosts(
            [
                {"host": ".NEW.test.", "streams": 42},
                {"host": "new.test", "streams": 42},
            ]
        )
        == 1
    )
    content = blocked.read_text(encoding="utf-8")
    assert content.startswith("existing.test\n")
    assert content.count("new.test") == 1


def test_is_host_blocked_matches_exact_and_label_suffix_only() -> None:
    blocked = {"dead.test", "1.2.3.4"}
    assert pipeline.is_host_blocked("dead.test", blocked)
    assert pipeline.is_host_blocked("cdn.a.dead.test", blocked)
    assert pipeline.is_host_blocked("1.2.3.4", blocked)
    assert not pipeline.is_host_blocked("notdead.test", blocked)
    assert not pipeline.is_host_blocked("dead.test.example", blocked)


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("", "URL vazia"),
        ("ftp://example.test/guide.xml", "esquema invalido"),
        ("https:///guide.xml", "hostname ausente"),
        ("https://example.test/a guide.xml", "URL contem espacos"),
        ("https://example.test/guide.xml", None),
    ],
)
def test_epg_url_validation(url: str, reason: str | None) -> None:
    result = pipeline._validate_epg_url(url)
    if reason is None:
        assert result is None
    else:
        assert reason in result


def test_catalog_rollback_rejects_invalid_and_restores_both_pointer_shapes(
    tmp_path: Path, monkeypatch
) -> None:
    pointer = tmp_path / "active.json"
    monkeypatch.setattr(pipeline, "CATALOG_ACTIVE_POINTER", pointer)
    monkeypatch.setattr(pipeline, "CURRENT_SNAPSHOT_POINTER", tmp_path / "current.json")
    with pytest.raises(FileNotFoundError):
        pipeline.catalog_rollback()
    pointer.write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError, match="inválido"):
        pipeline.catalog_rollback()
    pointer.write_text("[]", encoding="utf-8")
    with pytest.raises(RuntimeError, match="inválido"):
        pipeline.catalog_rollback()

    pointer.write_text(
        '{"run_id":"new","previous_pointer":{"mode":"active","run_id":"old"}}',
        encoding="utf-8",
    )
    assert pipeline.catalog_rollback() == {
        "status": "rolled_back",
        "mode": "active",
        "run_id": "old",
    }
    pointer.write_text('{"run_id":"new"}', encoding="utf-8")
    assert pipeline.catalog_rollback() == {
        "status": "rolled_back",
        "mode": "shadow",
        "run_id": "",
    }
