from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import iptv_pipeline
from iptv_http import AdaptiveHostController, AsyncHttpClient
from iptv_pipeline import (
    CacheTtlPolicy,
    Entry,
    ValidationCache,
    classify_validation_outcome,
    entry_playback_headers,
    entry_request_context,
    validate_playlist,
    validate_stream,
    write_playlist,
)


def _entry(url: str = "https://media.example/live.m3u8", *, extra=None) -> Entry:
    return Entry(
        source="test-source",
        source_url="https://source.example/list.m3u",
        source_group="tests",
        source_notes="",
        url=url,
        title="Canal",
        extra=list(extra or []),
    )


def test_entry_headers_are_sanitized_and_fingerprinted() -> None:
    entry = _entry(
        extra=[
            "#EXTVLCOPT:http-user-agent=Custom Player",
            "#EXTVLCOPT:http-referrer=https://portal.example/",
            "#EXTVLCOPT:http-origin=https://portal.example",
            "#EXTVLCOPT:http-extra-headers=Cookie=session%3Dabc&Host=evil.test",
            "#EXTVLCOPT:http-extra-headers=Authorization=Bearer+secret",
        ]
    )

    assert entry_playback_headers(entry) == {
        "User-Agent": "Custom Player",
        "Referer": "https://portal.example/",
        "Origin": "https://portal.example",
        "Cookie": "session=abc",
    }
    assert len(entry_request_context(entry)) == 16
    assert entry_request_context(entry) != entry_request_context(_entry())


def test_write_playlist_places_playback_options_between_extinf_and_url(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        iptv_pipeline, "load_epg_urls", lambda _groups=None, **_kwargs: []
    )
    path = tmp_path / "ordered.m3u"
    entry = _entry(extra=["# source comment", "#EXTVLCOPT:http-user-agent=UA"])

    write_playlist(path, [entry], "test", "test")

    lines = path.read_text(encoding="utf-8").splitlines()
    comment = lines.index("# source comment")
    extinf = next(i for i, line in enumerate(lines) if line.startswith("#EXTINF"))
    option = lines.index("#EXTVLCOPT:http-user-agent=UA")
    url = lines.index(entry.url)
    assert comment < extinf < option < url


def test_validation_cache_separates_same_url_by_header_context(tmp_path: Path) -> None:
    cache = ValidationCache(
        path=tmp_path / "cache.db",
        policy=CacheTtlPolicy(60, 60, 60, 60, 60),
    )
    url = "https://media.example/live.m3u8"
    cache.set(url, False, "http=403", 4.0)
    cache.set(url, True, "ok", 8.0, context="headers-a")

    assert cache.get_many([url])[url][0] is False
    assert cache.get_many([url], {url: "headers-a"})[url][0] is True
    assert cache.get_many([url], {url: "headers-b"}) == {}


def test_async_validator_forwards_entry_headers(monkeypatch) -> None:
    seen: list[dict[str, str]] = []

    async def exercise():
        client = AsyncHttpClient(timeout_seconds=1, user_agent="global")
        controller = AdaptiveHostController(failure_threshold=20)

        async def fake_get(_url, _controller, _state, *, headers=None):
            seen.append(dict(headers or {}))
            return 200, "video/mp2t", b"stream-bytes", 1.0

        monkeypatch.setattr(client, "get_with_retries", fake_get)
        return await client.validate_url(
            "https://media.example/live.ts",
            controller,
            request_headers={
                "User-Agent": "entry",
                "Referer": "https://portal.example/",
            },
        )

    result = asyncio.run(exercise())
    assert result.ok
    assert seen == [{"User-Agent": "entry", "Referer": "https://portal.example/"}]


def test_ffmpeg_probe_receives_per_entry_headers(monkeypatch) -> None:
    captured: list[str] = []

    def fake_which(name: str):
        return f"/usr/bin/{name}" if name == "ffmpeg" else None

    def fake_run(command, **_kwargs):
        captured.extend(command)
        return SimpleNamespace(
            returncode=0, stderr="", stdout="out_time_us=6000000\nprogress=end"
        )

    monkeypatch.setattr(iptv_pipeline.shutil, "which", fake_which)
    monkeypatch.setattr(iptv_pipeline.subprocess, "run", fake_run)
    monkeypatch.setattr(iptv_pipeline, "_await_probe_memory_headroom", lambda: None)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_PROBE", True)

    ok, _detail = validate_stream(
        "https://media.example/live.m3u8",
        10,
        "global",
        preflighted=True,
        headers={
            "User-Agent": "entry-agent",
            "Referer": "https://portal.example/",
            "Origin": "https://portal.example",
        },
    )

    assert ok
    assert captured[captured.index("-user_agent") + 1] == "entry-agent"
    header_blob = captured[captured.index("-headers") + 1]
    assert "Referer: https://portal.example/\r\n" in header_blob
    assert "Origin: https://portal.example\r\n" in header_blob


def test_drm_is_not_counted_as_dead_stream(project_env) -> None:
    current = project_env["current"]
    (current / "normalized.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 iptv-source="drm-source",DRM\n'
        "#KODIPROP:inputstream.adaptive.license_type=com.widevine.alpha\n"
        "#KODIPROP:inputstream.adaptive.license_key=https://license.example/\n"
        "https://media.example/manifest.mpd\n",
        encoding="utf-8",
    )

    report = validate_playlist(use_cache=False, workers=1)

    assert report["unsupported_drm"] == 1
    assert report["not_tested_reasons"] == {"unsupported_drm": 1}
    assert report["failure_classes"]["unsupported_drm"] == 1
    assert report["invalid"] == 0


def test_transient_retry_runs_after_first_pass(project_env, monkeypatch) -> None:
    current = project_env["current"]
    urls = ["http://one.example/live", "http://two.example/live"]
    (current / "normalized.m3u").write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-source="source-{index}",Canal {index}\n{url}\n'
            for index, url in enumerate(urls)
        ),
        encoding="utf-8",
    )
    calls: list[str] = []
    attempts: dict[str, int] = {}

    def flaky(url, _timeout, _user_agent, **_kwargs):
        calls.append(url)
        attempts[url] = attempts.get(url, 0) + 1
        if url == urls[0] and attempts[url] == 1:
            return False, "timeout"
        return True, "ok"

    monkeypatch.setattr(iptv_pipeline, "validate_stream", flaky)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_TRANSIENT_RETRIES", 1)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_LIMIT", 10)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)

    report = validate_playlist(use_cache=False, workers=1)

    assert calls == [urls[0], urls[1], urls[0]]
    assert report["valid"] == 2
    assert report["deferred_retries_attempted"] == 1
    assert report["deferred_retries_recovered"] == 1
    assert classify_validation_outcome(_entry(), False, "timeout") == "transient"


def test_deferred_retry_gives_up_on_host_that_keeps_timing_out(
    project_env, monkeypatch
) -> None:
    current = project_env["current"]
    dead = [f"http://dead.example/{index}" for index in range(6)]
    flaky_url = "http://alive.example/live"
    (current / "normalized.m3u").write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-source="source-{index}",Canal {index}\n{url}\n'
            for index, url in enumerate([*dead, flaky_url])
        ),
        encoding="utf-8",
    )
    attempts: dict[str, int] = {}

    def probe(url, _timeout, _user_agent, **_kwargs):
        attempts[url] = attempts.get(url, 0) + 1
        if url == flaky_url:
            return attempts[url] > 1, "timeout" if attempts[url] == 1 else "ok"
        return False, "timeout"

    monkeypatch.setattr(iptv_pipeline, "validate_stream", probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_TRANSIENT_RETRIES", 1)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_LIMIT", 50)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 2)
    monkeypatch.setenv("IPTV_ACTIVE_DEFERRED_RETRY_WORKERS", "1")

    report = validate_playlist(use_cache=False, workers=1)

    # 1ª passagem testa tudo; a 2ª desiste do host após 2 timeouts seguidos.
    assert sum(attempts[url] for url in dead) == len(dead) + 2
    assert attempts[flaky_url] == 2
    assert report["deferred_retries_attempted"] == len(dead) + 1
    assert report["deferred_retries_recovered"] == 1
    # As 4 URLs que o breaker pulou na 2ª passagem só tiveram um timeout, que
    # não é veredito: terminam não testadas (AUD-03). Testadas de fato: o
    # flaky e as 2 retestadas antes de o breaker abrir.
    assert report["fresh_tested"] == 3
    assert report["not_tested_reasons"] == {"retry_circuit": len(dead) - 2}


def test_host_answered_preflight_marks_slow_host_not_down() -> None:
    assert iptv_pipeline._host_answered_preflight("timeout | preflight=http=206")
    assert iptv_pipeline._host_answered_preflight("timeout | preflight=http=302")
    assert not iptv_pipeline._host_answered_preflight("timeout | preflight=http=000")
    assert not iptv_pipeline._host_answered_preflight("timeout")


def test_breaker_skip_in_second_pass_stays_untested(project_env, monkeypatch) -> None:
    """AUD-03: pulo do breaker na 2ª passagem não vira falha testada.

    O prefixo ``[transient]`` escondia o marcador ``[circuit-breaker]``; o
    catálogo gravava ``failed`` e o cofre e o auto-block contavam falhas que
    nunca foram testadas.
    """
    current = project_env["current"]
    dead = [f"http://dead.example/{index}" for index in range(6)]
    (current / "normalized.m3u").write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-source="source-{index}",Canal {index}\n{url}\n'
            for index, url in enumerate(dead)
        ),
        encoding="utf-8",
    )

    def probe(_url, _timeout, _user_agent, **_kwargs):
        return False, "timeout"

    monkeypatch.setattr(iptv_pipeline, "validate_stream", probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_TRANSIENT_RETRIES", 1)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_LIMIT", 50)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 2)
    monkeypatch.setenv("IPTV_ACTIVE_DEFERRED_RETRY_WORKERS", "1")

    report = validate_playlist(use_cache=False, workers=1)

    skipped = report["not_tested_reasons"].get("retry_circuit", 0)
    # 2 retestadas de fato falham; as outras 4 o breaker pulou sem testar.
    assert skipped == len(dead) - 2
    assert report["invalid"] == 2
    assert report["failure_classes"].get("transient", 0) == 2
