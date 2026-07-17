"""P2: cliente aiohttp, estágios de validação e fallback seguro de SOCKS."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import iptv_pipeline
from conftest import make_m3u
from iptv_pipeline import SourceSpec
from iptv_http import (
    AdaptiveHostController,
    AsyncHttpClient,
    FailureKind,
    HttpDownloadJob,
    HttpValidationResult,
    benchmark_http_validation,
    run_http_download_batch,
    run_http_validation_batch,
    socks_proxy_configured,
)


class _FixtureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    retry_count = 0

    def log_message(self, *_args: object) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/retry":
            type(self).retry_count += 1
            if type(self).retry_count == 1:
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        routes = {
            "/ok.ts": (200, "video/mp2t", b"stream-data"),
            "/html": (200, "text/html", b"<!doctype html><html>nope</html>"),
            "/playlist.m3u8": (200, "application/vnd.apple.mpegurl", b"#EXTM3U\n#EXTINF:2,\nsegment.ts\n"),
            "/segment.ts": (200, "video/mp2t", b"segment-data"),
            "/rate": (429, "text/plain", b"slow down"),
            "/bad": (503, "text/plain", b"unavailable"),
            "/retry": (200, "application/x-mpegURL", b"#EXTM3U\n"),
        }
        status, content_type, body = routes.get(self.path, (404, "text/plain", b"missing"))
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _server():
    _FixtureHandler.retry_count = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def test_http_batch_classifies_progressive_hls_html_and_rate_limit_offline():
    server, base = _server()
    try:
        results, hosts = run_http_validation_batch(
            urls=[(f"{base}/ok.ts", None), (f"{base}/playlist.m3u8", None), (f"{base}/html", None), (f"{base}/rate", None)],
            timeout_seconds=2, user_agent="StreamWorks-Test", max_connections=4, max_per_host=2,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert results[f"{base}/ok.ts"].ok
    assert results[f"{base}/playlist.m3u8"].ok
    assert {stage.stage for stage in results[f"{base}/playlist.m3u8"].stages} == {"http_preflight", "manifest_or_range"}
    assert results[f"{base}/html"].failure is FailureKind.CONTENT_INVALID
    assert results[f"{base}/rate"].failure is FailureKind.RATE_LIMITED
    assert len(hosts) == 1


def test_circuit_breaker_skips_new_work_after_repeated_transient_failures():
    server, base = _server()

    async def exercise() -> FailureKind:
        controller = AdaptiveHostController(initial_limit=1, failure_threshold=2, cooldown_seconds=60)
        async with AsyncHttpClient(timeout_seconds=2, user_agent="StreamWorks-Test", max_connections=2, max_per_host=1) as client:
            await client.validate_url(f"{base}/bad", controller)
            await client.validate_url(f"{base}/bad", controller)
            return (await client.validate_url(f"{base}/bad", controller)).failure

    try:
        assert asyncio.run(exercise()) is FailureKind.SKIPPED_HOST
    finally:
        server.shutdown()
        server.server_close()


def test_rate_limit_reduces_adaptive_host_budget():
    server, base = _server()

    async def exercise() -> int:
        controller = AdaptiveHostController(initial_limit=8, max_limit=8, failure_threshold=10)
        async with AsyncHttpClient(timeout_seconds=2, user_agent="StreamWorks-Test", max_connections=8, max_per_host=8) as client:
            await client.validate_url(f"{base}/rate", controller)
        return int(controller.stats()["127.0.0.1"]["limit"])

    try:
        assert asyncio.run(exercise()) == 4
    finally:
        server.shutdown()
        server.server_close()


def test_socks_is_detected_for_privacy_preserving_legacy_fallback():
    assert socks_proxy_configured({"ALL_PROXY": "socks5h://127.0.0.1:9050"})
    assert not socks_proxy_configured({"HTTPS_PROXY": "http://proxy.example:8080"})


def test_offline_benchmark_writes_comparable_report(tmp_path):
    server, base = _server()
    report_path = tmp_path / "benchmark.json"
    try:
        report = benchmark_http_validation(
            [(f"{base}/ok.ts", True), (f"{base}/html", False), (f"{base}/rate", False)], output_path=report_path,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert report["classification"] == {"false_positive": 0, "false_negative": 0}
    assert report["streams_per_second"] > 0
    assert json.loads(report_path.read_text(encoding="utf-8"))["schema"] == "iptv-http-benchmark/v1"


def test_async_download_batch_retries_transient_get_and_writes_atomically(tmp_path):
    server, base = _server()
    target = tmp_path / "source.m3u"
    try:
        results, hosts = run_http_download_batch(
            jobs=[HttpDownloadJob("source", f"{base}/retry", target)],
            timeout_seconds=2, user_agent="StreamWorks-Test", max_connections=2,
            max_per_host=2, retries=1,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert results["source"].ok
    assert target.read_bytes() == b"#EXTM3U\n"
    assert hosts["127.0.0.1"]["retries"] == 1


def test_async_validation_bounds_live_tasks_to_global_connection_budget(monkeypatch):
    active = 0
    maximum = 0

    async def fake_validate(self, url, controller, *, authorization=None):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.01)
        active -= 1
        return HttpValidationResult(url, True, ())

    monkeypatch.setattr(AsyncHttpClient, "validate_url", fake_validate)
    urls = [(f"https://{index}.example.test/live", None) for index in range(20)]
    results, _hosts = run_http_validation_batch(
        urls=urls,
        timeout_seconds=2,
        user_agent="StreamWorks-Test",
        max_connections=3,
        max_per_host=3,
    )
    assert len(results) == len(urls)
    assert maximum == 3


def test_pipeline_uses_async_preflight_and_emits_stage_metrics(project_env, monkeypatch):
    server, base = _server()
    try:
        current = project_env["current"]
        current.joinpath("normalized.m3u").write_text(
            make_m3u(("ok", "Canal OK", f"{base}/ok.ts"), ("html", "HTML", f"{base}/html")), encoding="utf-8",
        )
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_PROBE", False)
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_PREFILTER", False)
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)
        report = iptv_pipeline.validate_playlist(current / "normalized.m3u", timeout=2, workers=2, use_cache=False)
    finally:
        server.shutdown()
        server.server_close()
    saved = json.loads((project_env["reports"] / iptv_pipeline.today_str() / "validation.json").read_text(encoding="utf-8"))
    assert report["valid"] == 1
    assert report["invalid"] == 1
    assert report["async_http"]["used"] is True
    assert "http_preflight" in saved["validation_stages"]


def test_fetch_sources_uses_async_batch_for_http_sources(project_env, monkeypatch):
    server, base = _server()
    try:
        monkeypatch.setattr(
            iptv_pipeline,
            "load_all_fetch_specs",
            lambda: [SourceSpec("fixture", f"{base}/playlist.m3u8", "test", "", "fetch")],
        )
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)
        report = iptv_pipeline.fetch_sources(timeout=2, workers=2)
    finally:
        server.shutdown()
        server.server_close()
    assert report["ok"] == 1
    assert (project_env["raw"] / iptv_pipeline.today_str() / "test" / "fixture.m3u").exists()
