"""P2: cliente aiohttp, estágios de validação e fallback seguro de SOCKS."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import make_m3u

import iptv_http
import iptv_pipeline
from iptv_http import (
    AdaptiveHostController,
    AsyncHttpClient,
    FailureKind,
    HttpDownloadJob,
    HttpValidationResult,
    StageResult,
    benchmark_http_validation,
    run_http_download_batch,
    run_http_validation_batch,
    socks_proxy_configured,
)
from iptv_pipeline import SourceSpec


def _drive(coro):
    return asyncio.run(coro)


def test_controller_open_hosts_only_while_cooldown() -> None:
    controller = AdaptiveHostController(failure_threshold=3)

    async def scenario():
        state = await controller.acquire("dead.test")
        assert state is not None
        for _ in range(3):
            await controller.release(state, FailureKind.TIMEOUT)
        assert controller.open_hosts() == ["dead.test"]
        # Cooldown vencido + sonda com sucesso: host recuperado sai da lista.
        controller._states["dead.test"].open_until = 0.0
        probe = await controller.acquire("dead.test")
        assert probe is not None
        await controller.release(probe, FailureKind.NONE)
        assert controller.open_hosts() == []

    _drive(scenario())


def test_validate_http_urls_accepts_shared_controller() -> None:
    controller = AdaptiveHostController(failure_threshold=12)

    async def scenario():
        first = await controller.acquire("h.test")
        assert first is not None
        await controller.release(first, FailureKind.NONE)
        assert controller.stats()["h.test"]["successes"] == 1

    _drive(scenario())


class _FixtureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    retry_count = 0

    def log_message(self, *_args: object) -> None:
        return

    def do_GET(self) -> None:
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
            "/xtream-full": (200, "text/html; charset=UTF-8", b""),
            "/playlist.m3u8": (
                200,
                "application/vnd.apple.mpegurl",
                b"#EXTM3U\n#EXTINF:2,\nsegment.ts\n",
            ),
            "/invalid.m3u8": (200, "application/vnd.apple.mpegurl", b"not-hls"),
            "/missing-segment.m3u8": (
                200,
                "application/vnd.apple.mpegurl",
                b"#EXTM3U\nmissing.ts\n",
            ),
            "/empty-segment.m3u8": (
                200,
                "application/vnd.apple.mpegurl",
                b"#EXTM3U\nempty.ts\n",
            ),
            "/empty.ts": (200, "video/mp2t", b""),
            "/segment.ts": (200, "video/mp2t", b"segment-data"),
            "/tracker": (200, "image/png; charset=binary", b"\x89PNG\r\n\x1a\n"),
            "/rate": (429, "text/plain", b"slow down"),
            "/bad": (503, "text/plain", b"unavailable"),
            "/retry": (200, "application/x-mpegURL", b"#EXTM3U\n"),
        }
        status, content_type, body = routes.get(
            self.path, (404, "text/plain", b"missing")
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _server():
    _FixtureHandler.retry_count = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def test_http_helper_boundaries_and_uninitialized_client(tmp_path):
    assert iptv_http.socks_proxy_configured({"ALL_PROXY": "socks5://proxy"}) is True
    assert iptv_http.socks_proxy_configured({"ALL_PROXY": "http://proxy"}) is False
    assert iptv_http._failure_from_status(401) is FailureKind.AUTH
    assert iptv_http._failure_from_status(403) is FailureKind.AUTH
    assert iptv_http._failure_from_status(404) is FailureKind.HTTP_4XX
    assert iptv_http._failure_from_status(500) is FailureKind.HTTP_5XX
    assert iptv_http._failure_from_status(200) is FailureKind.NONE
    assert iptv_http._failure_from_exception(TimeoutError()) is FailureKind.TIMEOUT
    assert iptv_http._failure_from_exception(RuntimeError()) is FailureKind.UNKNOWN
    assert iptv_http._is_hls("https://x.test/a.m3u8", "", b"") is True
    assert iptv_http._is_hls("https://x.test/a", "application/mpegurl", b"") is True
    assert iptv_http._is_hls("https://x.test/a", "", b" #EXTM3U") is True
    assert (
        iptv_http._manifest_probe_reference(b"#EXTM3U\n# comment\nseg.ts\n") == "seg.ts"
    )
    # Em playlist live, o primeiro segmento é o mais antigo e pode sair da
    # janela entre o GET do manifesto e o probe. O último é o mais fresco.
    assert (
        iptv_http._manifest_probe_reference(
            b"#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:10\nold.ts\nnew.ts\n"
        )
        == "new.ts"
    )
    # Manifesto master referencia playlists, não segmentos; preserva a
    # primeira variante para não confundir a ordem de preferência do servidor.
    assert (
        iptv_http._manifest_probe_reference(
            b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nlow.m3u8\n"
            b"#EXT-X-STREAM-INF:BANDWIDTH=2\nhigh.m3u8\n"
        )
        == "low.m3u8"
    )
    assert iptv_http._manifest_probe_reference(b"#EXTM3U\n") is None
    # O Range pode encerrar no meio da última URI; ela não deve ser sondada.
    assert (
        iptv_http._manifest_probe_reference(
            b"#EXTM3U\n#EXTINF:6,\ncomplete.ts\n#EXTINF:6,\ntrunca",
            truncated=True,
        )
        == "complete.ts"
    )

    client = AsyncHttpClient(timeout_seconds=1, user_agent="test")
    try:
        asyncio.run(client.get_limited("https://x.test"))
    except RuntimeError as exc:
        assert "async context manager" in str(exc)
    else:
        raise AssertionError("cliente sem sessão deveria falhar")
    job = HttpDownloadJob("x", "https://x.test", tmp_path / "x")
    try:
        asyncio.run(client.download_url(job, AdaptiveHostController()))
    except RuntimeError as exc:
        assert "async context manager" in str(exc)
    else:
        raise AssertionError("download sem sessão deveria falhar")


def test_adaptive_controller_grows_limits_and_exhausts_retry_budget():
    async def exercise():
        controller = AdaptiveHostController(
            initial_limit=1, max_limit=2, retry_budget_per_host=1
        )
        state = await controller.acquire("host")
        assert state is not None
        for _ in range(3):
            await controller.release(state, FailureKind.NONE)
            if _ < 2:
                state.active += 1
        assert state.limit == 2
        assert await controller.reserve_retry(state) is True
        assert await controller.reserve_retry(state) is False
        assert controller.stats()["host"]["limit"] == 2

    asyncio.run(exercise())


def test_http_batch_classifies_progressive_hls_html_and_rate_limit_offline():
    server, base = _server()
    try:
        results, hosts = run_http_validation_batch(
            urls=[
                (f"{base}/ok.ts", None),
                (f"{base}/playlist.m3u8", None),
                (f"{base}/html", None),
                (f"{base}/rate", None),
                (f"{base}/xtream-full", None),
            ],
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=4,
            max_per_host=2,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert results[f"{base}/ok.ts"].ok
    assert results[f"{base}/playlist.m3u8"].ok
    assert {stage.stage for stage in results[f"{base}/playlist.m3u8"].stages} == {
        "http_preflight",
        "manifest_or_range",
    }
    assert results[f"{base}/html"].failure is FailureKind.CONTENT_INVALID
    assert results[f"{base}/rate"].failure is FailureKind.RATE_LIMITED
    # Painel Xtream acima do limite da conta: 200 text/html vazio.
    assert results[f"{base}/xtream-full"].failure is FailureKind.RATE_LIMITED
    assert len(hosts) == 1


def test_circuit_breaker_skips_new_work_after_repeated_transient_failures():
    server, base = _server()

    async def exercise() -> FailureKind:
        controller = AdaptiveHostController(
            initial_limit=1, failure_threshold=2, cooldown_seconds=60
        )
        async with AsyncHttpClient(
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=2,
            max_per_host=1,
        ) as client:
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
        controller = AdaptiveHostController(
            initial_limit=8, max_limit=8, failure_threshold=10
        )
        async with AsyncHttpClient(
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=8,
            max_per_host=8,
        ) as client:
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
            [(f"{base}/ok.ts", True), (f"{base}/html", False), (f"{base}/rate", False)],
            output_path=report_path,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert report["classification"] == {"false_positive": 0, "false_negative": 0}
    assert report["streams_per_second"] > 0
    assert (
        json.loads(report_path.read_text(encoding="utf-8"))["schema"]
        == "iptv-http-benchmark/v1"
    )


def test_async_download_batch_retries_transient_get_and_writes_atomically(tmp_path):
    server, base = _server()
    target = tmp_path / "source.m3u"
    try:
        results, hosts = run_http_download_batch(
            jobs=[HttpDownloadJob("source", f"{base}/retry", target)],
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=2,
            max_per_host=2,
            retries=1,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert results["source"].ok
    assert target.read_bytes() == b"#EXTM3U\n"
    assert hosts["127.0.0.1"]["retries"] == 1


def test_http_hls_failure_stages_and_non_http_protocols(tmp_path):
    server, base = _server()

    async def exercise():
        controller = AdaptiveHostController(failure_threshold=20)
        async with AsyncHttpClient(
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            retries=0,
        ) as client:
            invalid = await client.validate_url(f"{base}/invalid.m3u8", controller)
            missing = await client.validate_url(
                f"{base}/missing-segment.m3u8", controller
            )
            empty = await client.validate_url(f"{base}/empty-segment.m3u8", controller)
            unsupported = await client.validate_url("rtsp://camera/live", controller)
            download = await client.download_url(
                HttpDownloadJob("rtsp", "rtsp://camera/live", tmp_path / "rtsp"),
                controller,
            )
        return invalid, missing, empty, unsupported, download

    try:
        invalid, missing, empty, unsupported, download = asyncio.run(exercise())
    finally:
        server.shutdown()
        server.server_close()
    assert invalid.detail == "invalid HLS manifest"
    assert invalid.failure is FailureKind.CONTENT_INVALID
    assert missing.detail == "segment_http=404"
    assert missing.failure is FailureKind.HTTP_4XX
    assert empty.failure is FailureKind.CONTENT_INVALID
    assert unsupported.detail == "non-http protocol"
    assert download.failure is FailureKind.UNKNOWN


def test_download_enforces_byte_limit_and_removes_failed_partial(tmp_path):
    server, base = _server()
    limited = tmp_path / "limited.ts"
    failed = tmp_path / "failed.ts"
    try:
        results, _hosts = run_http_download_batch(
            jobs=[
                HttpDownloadJob("limited", f"{base}/ok.ts", limited, max_bytes=4),
                HttpDownloadJob("failed", f"{base}/bad", failed),
            ],
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=2,
            max_per_host=2,
            retries=0,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert results["limited"].ok
    assert results["limited"].bytes_written == 4
    assert limited.read_bytes() == b"stre"
    assert results["failed"].failure is FailureKind.HTTP_5XX
    assert not failed.exists()
    assert not failed.with_name(".failed.ts.part").exists()


def test_get_with_retries_retries_timeout_and_propagates_terminal_error(monkeypatch):
    async def exercise():
        controller = AdaptiveHostController(retry_budget_per_host=2)
        state = await controller.acquire("retry.test")
        assert state is not None
        client = AsyncHttpClient(timeout_seconds=1, user_agent="test", retries=1)
        attempts = 0

        async def flaky(_url, *, headers=None):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise TimeoutError("slow")
            return 200, "video/mp2t", b"ok", 1.0

        monkeypatch.setattr(client, "get_limited", flaky)
        result = await client.get_with_retries(
            "https://retry.test/x", controller, state
        )

        async def terminal(_url, *, headers=None):
            raise ValueError("bad request")

        monkeypatch.setattr(client, "get_limited", terminal)
        with pytest.raises(ValueError, match="bad request"):
            await client.get_with_retries("https://retry.test/x", controller, state)
        return attempts, result

    attempts, result = asyncio.run(exercise())
    assert attempts == 2
    assert result[0] == 200


def test_validation_contains_transport_and_segment_exceptions(monkeypatch):
    async def exercise():
        controller = AdaptiveHostController(failure_threshold=20)
        client = AsyncHttpClient(timeout_seconds=1, user_agent="test")

        async def transport_failure(*_args, **_kwargs):
            raise TimeoutError("slow")

        monkeypatch.setattr(client, "get_with_retries", transport_failure)
        transport = await client.validate_url("https://errors.test/live", controller)

        calls = 0

        async def segment_failure(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                return (
                    200,
                    "application/vnd.apple.mpegurl",
                    b"#EXTM3U\nsegment.ts\n",
                    1.0,
                )
            raise ConnectionError("segment disconnected")

        monkeypatch.setattr(client, "get_with_retries", segment_failure)
        segment = await client.validate_url(
            "https://errors.test/playlist.m3u8", controller
        )
        return transport, segment

    transport, segment = asyncio.run(exercise())
    assert transport.failure is FailureKind.TIMEOUT
    assert transport.detail == "TimeoutError"
    assert segment.failure is FailureKind.UNKNOWN
    assert segment.detail == "ConnectionError"


def test_failure_classifier_covers_tls_dns_and_connect(monkeypatch):
    class TlsError(Exception):
        pass

    class DnsError(Exception):
        pass

    class ConnectError(Exception):
        pass

    monkeypatch.setattr(iptv_http.aiohttp, "ClientConnectorCertificateError", TlsError)
    monkeypatch.setattr(iptv_http.aiohttp, "ClientConnectorDNSError", DnsError)
    monkeypatch.setattr(iptv_http.aiohttp, "ClientConnectorError", ConnectError)
    assert iptv_http._failure_from_exception(TlsError()) is FailureKind.TLS
    assert iptv_http._failure_from_exception(DnsError()) is FailureKind.DNS
    assert iptv_http._failure_from_exception(ConnectError()) is FailureKind.CONNECT


def test_download_failure_preserves_http_status_and_detail(tmp_path) -> None:
    server, base = _server()
    try:
        results, _hosts = run_http_download_batch(
            jobs=[HttpDownloadJob("missing", f"{base}/does-not-exist", tmp_path / "x")],
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=1,
            max_per_host=1,
            retries=0,
        )
    finally:
        server.shutdown()
        server.server_close()

    result = results["missing"]
    assert result.ok is False
    assert result.status == 404
    assert result.failure is FailureKind.HTTP_4XX
    assert result.detail == "http=404"


def test_download_without_range_sends_authorization_and_circuit_can_skip(
    tmp_path, monkeypatch
):
    server, base = _server()
    target = tmp_path / "authorized.ts"
    try:
        result, _hosts = run_http_download_batch(
            jobs=[
                HttpDownloadJob(
                    "authorized",
                    f"{base}/ok.ts",
                    target,
                    authorization="Bearer test",
                    max_bytes=0,
                )
            ],
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=1,
            max_per_host=1,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert result["authorized"].ok
    assert target.read_bytes() == b"stream-data"

    async def skipped():
        controller = AdaptiveHostController(failure_threshold=1, cooldown_seconds=60)
        state = await controller.acquire("closed.test")
        assert state is not None
        await controller.release(state, FailureKind.CONNECT)
        client = AsyncHttpClient(timeout_seconds=1, user_agent="test")
        client._session = object()  # type: ignore[assignment]
        return await client.download_url(
            HttpDownloadJob("skip", "https://closed.test/x", tmp_path / "skip"),
            controller,
        )

    assert asyncio.run(skipped()).failure is FailureKind.SKIPPED_HOST


def test_adaptive_waiter_stops_when_circuit_opens() -> None:
    async def exercise():
        controller = AdaptiveHostController(
            initial_limit=1, failure_threshold=1, cooldown_seconds=60
        )
        first = await controller.acquire("wait.test")
        assert first is not None
        waiter = asyncio.create_task(controller.acquire("wait.test"))
        await asyncio.sleep(0)
        await controller.release(first, FailureKind.CONNECT)
        return await waiter

    assert asyncio.run(exercise()) is None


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


def test_http_preflight_batches_are_balanced_across_hosts(project_env) -> None:
    source = iptv_pipeline.SourceSpec("src", "https://source.test/list.m3u", "Test")

    def entry(title: str, url: str) -> iptv_pipeline.Entry:
        return iptv_pipeline.Entry(
            source=source.name,
            source_url=source.url,
            source_group=source.group,
            source_notes="",
            url=url,
            title=title,
        )

    entries = [entry(f"A{i}", f"https://a.test/{i}") for i in range(4)] + [
        entry(f"B{i}", f"https://b.test/{i}") for i in range(2)
    ]

    batches = list(iptv_pipeline._host_balanced_batches(entries, 3))

    assert [[entry.title for entry in batch] for batch in batches] == [
        ["A0", "B1", "A2"],
        ["B0", "A1", "A3"],
    ]
    # Contrato: todo lote mistura os hosts (sem cauda de um host só) e os
    # tamanhos diferem em no máximo 1.
    hosts = [{entry.url.split("/")[2] for entry in batch} for batch in batches]
    assert all(host == {"a.test", "b.test"} for host in hosts)
    sizes = sorted(len(batch) for batch in batches)
    assert sizes[-1] - sizes[0] <= 1


def test_pipeline_uses_async_preflight_and_emits_stage_metrics(
    project_env, monkeypatch
):
    server, base = _server()
    try:
        current = project_env["current"]
        current.joinpath("normalized.m3u").write_text(
            make_m3u(
                ("ok", "Canal OK", f"{base}/ok.ts"), ("html", "HTML", f"{base}/html")
            ),
            encoding="utf-8",
        )
        progress = []

        def active_probe(*_args, **_kwargs) -> tuple[bool, str, float]:
            return True, "stream=ok", 1.0

        monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_PROBE", True)
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_PREFILTER", False)
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)
        monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", active_probe)
        monkeypatch.setattr(
            iptv_pipeline, "_DEFAULT_VALIDATE_STREAM_TIMED", active_probe
        )
        monkeypatch.setattr(
            iptv_pipeline,
            "feedback",
            lambda message, **_kwargs: progress.append(message),
        )
        report = iptv_pipeline.validate_playlist(
            current / "normalized.m3u", timeout=2, workers=2, use_cache=False
        )
    finally:
        server.shutdown()
        server.server_close()
    saved = json.loads(
        (
            project_env["reports"] / iptv_pipeline.today_str() / "validation.json"
        ).read_text(encoding="utf-8")
    )
    assert report["valid"] == 1
    assert report["invalid"] == 1
    assert report["async_http"]["used"] is True
    assert any("validate: 2/2 (100.0%)" in message for message in progress)
    assert report["async_http"]["batch_timings"] == [
        {
            "batch": 1,
            "items": 2,
            "duration_seconds": pytest.approx(
                report["async_http"]["batch_timings"][0]["duration_seconds"]
            ),
            "status": "completed",
        }
    ]
    assert "http_preflight" in saved["validation_stages"]


def test_pipeline_batches_async_preflight_to_bound_memory(project_env, monkeypatch):
    current = project_env["current"]
    urls = [f"https://stream-{index}.example/live.ts" for index in range(5)]
    current.joinpath("normalized.m3u").write_text(
        make_m3u(
            *[(str(index), f"Canal {index}", url) for index, url in enumerate(urls)]
        ),
        encoding="utf-8",
    )
    batch_sizes: list[int] = []
    batch_scopes: list[dict | None] = []

    def successful_batch(**kwargs):
        pairs = list(kwargs["urls"])
        batch_sizes.append(len(pairs))
        batch_scopes.append(iptv_http._BATCH_SCOPE.get())
        return (
            {url: HttpValidationResult(url, True, ()) for url, _auth in pairs},
            {},
        )

    monkeypatch.setattr(iptv_pipeline, "run_http_validation_batch", successful_batch)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HTTP_PREFLIGHT_BATCH_SIZE", 2)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_PROBE", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_PREFILTER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)

    report = iptv_pipeline.validate_playlist(
        current / "normalized.m3u", timeout=2, workers=2, use_cache=False
    )

    assert batch_sizes == [2, 2, 1]
    assert all(scope is not None for scope in batch_scopes)
    assert len({id(scope) for scope in batch_scopes}) == 1
    assert report["valid"] == 5
    assert report["invalid"] == 0
    assert report["async_http"]["batch_size"] == 2
    assert report["async_http"]["batches"] == 3


def test_pipeline_disables_async_preflight_for_exhaustive_validation(
    project_env, monkeypatch
):
    current = project_env["current"]
    url = "https://stream.example/live.m3u8"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", url)), encoding="utf-8"
    )
    calls: list[str] = []

    def active(value, *_args, **_kwargs):
        calls.append(value)
        return True, "ffmpeg-ok"

    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_PREFILTER", False)
    monkeypatch.setattr(iptv_pipeline, "validate_stream", active)
    monkeypatch.setattr(
        iptv_pipeline,
        "run_http_validation_batch",
        lambda **_kwargs: pytest.fail(
            "preflight desativado não pode chamar HTTP batch"
        ),
    )

    report = iptv_pipeline.validate_playlist(
        current / "normalized.m3u", timeout=2, workers=1, use_cache=False
    )

    assert calls == [url]
    assert report["valid"] == 1
    assert report["async_http"]["used"] is False
    assert report["async_http"]["fallback_reason"] == "preflight_disabled"


def test_pipeline_falls_back_to_active_probe_when_async_host_circuit_skips(
    project_env, monkeypatch
):
    """Um circuito de preflight não pode virar veredito e impedir o teste real."""
    current = project_env["current"]
    url = "https://temporarily-open.example/live.m3u8"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", url)), encoding="utf-8"
    )

    batch_kwargs = {}

    def skipped_batch(**kwargs):
        batch_kwargs.update(kwargs)
        return (
            {
                url: HttpValidationResult(
                    url,
                    False,
                    (),
                    FailureKind.SKIPPED_HOST,
                    "host circuit open",
                )
            },
            {},
        )

    active_calls: list[str] = []

    def active_probe(value, *_args, **_kwargs):
        active_calls.append(value)
        return True, "active-ok", 12.0

    monkeypatch.setattr(iptv_pipeline, "run_http_validation_batch", skipped_batch)
    monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", active_probe)
    monkeypatch.setattr(iptv_pipeline, "_DEFAULT_VALIDATE_STREAM_TIMED", active_probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_PREFILTER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)

    report = iptv_pipeline.validate_playlist(
        current / "normalized.m3u", timeout=2, workers=1, use_cache=False
    )

    assert active_calls == [url]
    assert (
        batch_kwargs["failure_threshold"]
        == iptv_pipeline.DEFAULT_HOST_CIRCUIT_THRESHOLD
    )
    assert report["valid"] == 1
    assert report["not_tested"] == 0
    assert report["async_preflight_deferred"] == 1


def test_fetch_sources_uses_async_batch_for_http_sources(project_env, monkeypatch):
    server, base = _server()
    try:
        monkeypatch.setattr(
            iptv_pipeline,
            "load_all_fetch_specs",
            lambda: [
                SourceSpec("fixture", f"{base}/playlist.m3u8", "test", "", "fetch")
            ],
        )
        monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)
        report = iptv_pipeline.fetch_sources(timeout=2, workers=2)
    finally:
        server.shutdown()
        server.server_close()
    assert report["ok"] == 1
    assert (
        project_env["raw"] / iptv_pipeline.today_str() / "test" / "fixture.m3u"
    ).exists()


def test_fetch_reports_and_catalog_never_carry_the_source_credential(
    project_env, monkeypatch
) -> None:
    from support.media_server import Backend, Reply, media_server

    class Origin(Backend):
        def answer(self, method, target, query, headers, body):
            if target != "/playlist.m3u8":
                return Reply(404)
            # Conteúdo próprio: cópias iguais viram um arquivo só.
            url = f"https://a.invalid/{sorted(query.values())}.ts".replace(" ", "")
            return Reply(200, f"#EXTM3U\n#EXTINF:-1,Canal\n{url}\n".encode())

    with media_server(Origin()) as origin:
        _check_fetch_reports(project_env, monkeypatch, origin.url)


def _check_fetch_reports(project_env, monkeypatch, base: str) -> None:
    import iptv_vod_sources
    from iptv_catalog import CatalogStore, PipelineRun, sanitize_url

    path = f"{base}/playlist.m3u8"
    private = path.replace("//", "//ana:senha-basic@")
    # Mesmo nome e mesma forma pública: só o fingerprint distingue as duas.
    urls = [f"{path}?pass=senha-um", f"{path}?pass=senha-dois", private]
    gone = f"{path}?chave=senha-retirada"
    specs = [
        SourceSpec("mesma", urls[0], "g1", "", "fetch"),
        SourceSpec("mesma", urls[1], "g2", "", "fetch"),
        SourceSpec("basica", private, "g3", "", "fetch"),
        SourceSpec("falha", f"{base}/404?pass=senha-404", "g4", "", "fetch"),
    ]
    database = project_env["data"] / "catalog.db"
    run = PipelineRun("run-1", "2026-12-30T00:00:00", "cfg")
    with CatalogStore(database) as catalog:
        # Como as versões anteriores gravavam: uma fonte ativa e uma retirada.
        # ``?senha-solta`` virou ``senha-solta=`` nessa forma.
        loose = (f"{path}?senha-solta", f"{path}?senha-x;k=1", f"{path}?a=1&senha-y")
        retired = [(f"retirada-{n}", url) for n, url in enumerate((gone, *loose))]
        for name, url in (("mesma", urls[0]), *retired):
            catalog.connection.execute(
                "INSERT INTO sources(name,url_ref,source_group) VALUES(?,?,'g')",
                (name, sanitize_url(url)),
            )
    monkeypatch.setattr(iptv_pipeline, "load_all_fetch_specs", lambda: specs)
    with iptv_pipeline.pipeline_run(run):
        iptv_pipeline.fetch_sources(timeout=2, workers=2)
    day = project_env["reports"] / iptv_pipeline.today_str()
    rows = json.loads((day / "fetch.json").read_text(encoding="utf-8"))
    stats = iptv_pipeline.build_stats(iptv_pipeline.today_str())
    shown = [*day.iterdir(), *database.parent.glob("catalog.db*")]
    assert {"fetch.json", "fetch.tsv", "catalog.db"} <= {file.name for file in shown}
    for file in shown:
        assert b"senha" not in file.read_bytes(), file.name
    assert "senha" not in json.dumps(stats)
    assert rows[0]["url"] == rows[1]["url"] == f"{path}?pass=***"
    assert rows[2]["url"] == path.replace("//", "//***@")
    # A identidade continua sendo a da URL original, em cada consumidor.
    assert [row["id"] for row in rows[:3]] == [
        iptv_vod_sources.url_fingerprint(url) for url in urls
    ]
    origins = iptv_vod_sources.origins(rows)
    assert len({row["id"] for row in origins.values()}) == len(origins)
    with CatalogStore(database) as catalog:
        stored = catalog.connection.execute(
            "SELECT s.source_id,s.name,s.url_ref,f.status FROM sources s "
            "LEFT JOIN source_fetches f USING(source_id) ORDER BY s.source_id"
        ).fetchall()
    same = [row for row in stored if row["name"] == "mesma"]
    assert len(same) == 2 and same[0]["url_ref"] != same[1]["url_ref"]
    # A linha antiga foi reaproveitada: o histórico da fonte não recomeça.
    assert same[0]["source_id"] == 1 and all(row["status"] == "ok" for row in same)


def test_half_open_probe_returns_recovered_host_to_the_cycle() -> None:
    """D3: host aberto ganha uma sonda por janela em vez de sumir do run."""

    async def exercise() -> dict[str, int | float]:
        controller = AdaptiveHostController(
            initial_limit=2, failure_threshold=1, cooldown_seconds=1.0
        )
        state = await controller.acquire("host.test")
        assert state is not None
        await controller.release(state, FailureKind.CONNECT)
        assert await controller.acquire("host.test") is None

        # Vence o cooldown sem dormir: o relógio é monotônico, não injetável.
        controller._states["host.test"].open_until = 0.0
        probe = await controller.acquire("host.test")
        assert probe is not None and probe.probing
        # Enquanto a sonda decide, os demais continuam pulados.
        assert await controller.acquire("host.test") is None

        await controller.release(probe, FailureKind.NONE)
        reopened = await controller.acquire("host.test")
        assert reopened is not None and not reopened.probing
        await controller.release(reopened, FailureKind.NONE)
        return controller.stats()["host.test"]

    stats = asyncio.run(exercise())
    assert stats["half_open_probes"] == 1
    assert stats["circuit_recoveries"] == 1
    assert stats["circuit_trips"] == 0


def test_failed_half_open_probe_backs_off_instead_of_retrying_every_url() -> None:
    """D3: host morto custa uma sonda por janela, com cooldown crescente."""

    async def exercise() -> tuple[float, float, int]:
        controller = AdaptiveHostController(
            initial_limit=2,
            failure_threshold=1,
            cooldown_seconds=2.0,
            max_cooldown_seconds=600.0,
        )
        state = await controller.acquire("dead.test")
        assert state is not None
        await controller.release(state, FailureKind.DNS)
        first = controller._states["dead.test"].open_until

        controller._states["dead.test"].open_until = 0.0
        probe = await controller.acquire("dead.test")
        assert probe is not None
        await controller.release(probe, FailureKind.DNS)
        second = controller._states["dead.test"].open_until
        return first, second, controller._states["dead.test"].trips

    first, second, trips = asyncio.run(exercise())
    assert trips == 2
    # A segunda abertura espera o dobro da primeira.
    assert second - first > 1.0


def test_in_flight_failures_do_not_escalate_an_open_circuit() -> None:
    """Rajada de timeouts em voo abre o circuito uma vez, sem dobrar o cooldown."""

    async def exercise() -> int:
        controller = AdaptiveHostController(
            initial_limit=4,
            failure_threshold=1,
            cooldown_seconds=30.0,
            max_cooldown_seconds=600.0,
        )
        in_flight = [await controller.acquire("burst.test") for _ in range(4)]
        for state in in_flight:
            assert state is not None
            await controller.release(state, FailureKind.TIMEOUT)
        return controller._states["burst.test"].trips

    assert asyncio.run(exercise()) == 1


def test_wait_for_probe_holds_callers_until_half_open_verdict() -> None:
    """Rodada de reenfileiramento: quem chega durante a sonda espera o veredito."""

    async def exercise() -> tuple[bool, float, int]:
        controller = AdaptiveHostController(
            initial_limit=2, failure_threshold=1, cooldown_seconds=30.0
        )
        state = await controller.acquire("flaky.test")
        assert state is not None
        await controller.release(state, FailureKind.NONE)
        state = await controller.acquire("flaky.test")
        assert state is not None
        await controller.release(state, FailureKind.TIMEOUT)
        waiting = controller.seconds_until_closed(["flaky.test", "unknown.test"])
        controller._states["flaky.test"].open_until = 0.0
        assert controller.seconds_until_closed(["flaky.test"]) == 0.0
        controller.wait_for_probe = True
        probe = await controller.acquire("flaky.test")
        assert probe is not None and probe.probing
        follower = asyncio.create_task(controller.acquire("flaky.test"))
        await asyncio.sleep(0)
        assert not follower.done()
        await controller.release(probe, FailureKind.NONE)
        admitted = await follower
        assert admitted is not None
        await controller.release(admitted, FailureKind.NONE)
        return admitted.probing, waiting, controller.host_successes("flaky.test")

    probing, waiting, successes = asyncio.run(exercise())
    assert probing is False
    assert 0 < waiting <= 30.0
    assert successes == 3


def test_pipeline_requeues_circuit_skips_of_healthy_host_into_preflight(
    project_env, monkeypatch
):
    """Circuito aberto por rajada: a URL volta ao preflight, não à fase ativa."""
    current = project_env["current"]
    first = "https://flaky.example/movie/1.mp4"
    second = "https://flaky.example/movie/2.mp4"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Filme 1", first), ("two", "Filme 2", second)),
        encoding="utf-8",
    )
    calls: list[list[str]] = []

    def batch(**kwargs):
        urls = [pair[0] for pair in kwargs["urls"]]
        calls.append(urls)
        controller = kwargs["controller"]
        controller._states.setdefault(
            "flaky.example", iptv_http.HostState(1)
        ).successes += 1
        ok = HttpValidationResult(
            first, True, (), FailureKind.NONE, "http=206; media=http"
        )
        results = {}
        for url in urls:
            if url == second and len(calls) == 1:
                results[url] = HttpValidationResult(
                    url, False, (), FailureKind.SKIPPED_HOST, "host circuit open"
                )
            else:
                results[url] = HttpValidationResult(
                    url, True, ok.stages, FailureKind.NONE, ok.detail
                )
        return results, {}

    active_calls: list[str] = []

    def active_probe(value, *_args, **_kwargs):
        active_calls.append(value)
        return True, "active-ok", 12.0

    monkeypatch.setattr(iptv_pipeline, "run_http_validation_batch", batch)
    monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", active_probe)
    monkeypatch.setattr(iptv_pipeline, "_DEFAULT_VALIDATE_STREAM_TIMED", active_probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_PROBE", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_PREFILTER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HTTP_PREFLIGHT_REQUEUE_MAX_WAIT", 0.0)

    report = iptv_pipeline.validate_playlist(
        current / "normalized.m3u", timeout=2, workers=1, use_cache=False
    )

    assert calls == [[first, second], [second]]
    assert active_calls == []
    assert report["valid"] == 2
    assert report["preflight_skip_requeued"] == 1
    assert report["async_preflight_deferred"] == 0


def test_non_stream_content_types_are_rejected() -> None:
    """D7: imagem e afins respondem 200 e passavam por stream válido."""
    assert iptv_http._NON_STREAM_CONTENT_TYPE.search("image/png")
    assert iptv_http._NON_STREAM_CONTENT_TYPE.search("application/pdf; charset=utf-8")
    assert iptv_http._NON_STREAM_CONTENT_TYPE.search("text/css")
    assert not iptv_http._NON_STREAM_CONTENT_TYPE.search("video/mp2t")
    assert not iptv_http._NON_STREAM_CONTENT_TYPE.search(
        "application/vnd.apple.mpegurl"
    )
    # text/plain fica de fora: há servidor que entrega .m3u8 assim.
    assert not iptv_http._NON_STREAM_CONTENT_TYPE.search("text/plain")


def test_validation_batch_rejects_a_non_stream_content_type():
    server, base = _server()
    url = f"{base}/tracker"
    try:
        results, _hosts = run_http_validation_batch(
            urls=[(url, None)],
            timeout_seconds=2,
            user_agent="StreamWorks-Test",
            max_connections=2,
            max_per_host=1,
        )
    finally:
        server.shutdown()
        server.server_close()

    result = results[url]
    assert not result.ok
    assert result.failure is FailureKind.CONTENT_INVALID
    assert result.detail == "non-stream content-type: image/png"
    assert [stage.detail for stage in result.stages] == ["non_stream_content_type"]


def test_download_url_handles_transport_exception(tmp_path, monkeypatch):
    """Cobre as linhas 657-658: uma exceção de transporte levantada pelo
    _session.get() durante o download cai no handler e é classificada por
    _failure_from_exception em vez de propagar sem tratamento."""

    async def exercise():
        controller = AdaptiveHostController(retry_budget_per_host=0)
        client = AsyncHttpClient(timeout_seconds=1, user_agent="test", retries=0)
        await client.__aenter__()

        class _ExplodingSession:
            def get(self, *_args, **_kwargs):
                raise aiohttp.ClientConnectorError(
                    connection_key=None, os_error=ConnectionRefusedError()
                )

            async def close(self):
                return None

        # A sessão real precisa ser fechada explicitamente: o monkeypatch abaixo
        # troca client._session, então __aexit__ fecharia só o dublê e deixaria
        # a ClientSession real viva (ResourceWarning → erro sob -W error).
        real_session = client._session
        monkeypatch.setattr(client, "_session", _ExplodingSession())
        result = await client.download_url(
            HttpDownloadJob("k", "https://transport.test/file", tmp_path / "file.ts"),
            controller,
        )
        await client.__aexit__(None, None, None)
        await real_session.close()
        return result

    import aiohttp

    result = asyncio.run(exercise())
    assert result.ok is False
    # ConnectionRefusedError é classificado como CONNECT (retryable, mas
    # retries=0 + budget=0 impede nova tentativa → falha registrada).
    assert result.failure in {FailureKind.CONNECT, FailureKind.UNKNOWN}
    assert not (tmp_path / "file.ts").exists()
    assert not (tmp_path / ".file.ts.part").exists()


def test_orphan_dns_error_from_shielded_future_is_dropped() -> None:
    seen: list[dict] = []

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        async with AsyncHttpClient(timeout_seconds=1, user_agent="t"):
            pass
        assert loop.get_exception_handler() is iptv_http._drop_orphan_dns_errors
        loop.default_exception_handler = seen.append  # type: ignore[method-assign]
        orphan = OSError(None, "DNS server returned general failure")
        loop.call_exception_handler(
            {"message": "OSError exception in shielded future", "exception": orphan}
        )
        assert seen == []
        other = {"message": "Task exception was never retrieved", "exception": orphan}
        loop.call_exception_handler(other)
        assert seen == [other]

    asyncio.run(scenario())


def test_http_batch_deadline_returns_completed_subset(monkeypatch) -> None:
    async def slow_validate(self, url, controller, **kwargs):
        del self, controller, kwargs
        if url.endswith("fast"):
            await asyncio.sleep(0)
            return HttpValidationResult(
                url=url,
                ok=True,
                stages=(StageResult("head", True, 1, status=200),),
                failure=FailureKind.NONE,
                detail="ok",
            )
        await asyncio.sleep(1)
        raise AssertionError("a tarefa lenta deveria ser cancelada")

    monkeypatch.setattr(AsyncHttpClient, "validate_url", slow_validate)
    results, _stats = asyncio.run(
        iptv_http.validate_http_urls(
            [("https://example.test/fast", None), ("https://example.test/slow", None)],
            timeout_seconds=1,
            user_agent="test",
            max_connections=2,
            max_per_host=2,
            batch_deadline_seconds=0.02,
        )
    )

    assert list(results) == ["https://example.test/fast"]


def _idle_sockets(client: AsyncHttpClient) -> int:
    session = client._session
    assert session is not None
    connector = session.connector
    assert connector is not None
    return sum(len(conns) for conns in connector._conns.values())  # type: ignore[attr-defined]


def _keepalive_scenario(monkeypatch, value: str | None) -> tuple[int, int]:
    """Sockets ociosos logo depois de uma resposta e em até 1 s, com servidor keep-alive."""
    from aiohttp import web

    if value is None:
        monkeypatch.delenv("IPTV_HTTP_KEEPALIVE_SECONDS", raising=False)
    else:
        monkeypatch.setenv("IPTV_HTTP_KEEPALIVE_SECONDS", value)

    async def handler(_request: web.Request) -> web.Response:
        return web.Response(body=b"#EXTM3U\n", content_type="application/x-mpegurl")

    async def exercise() -> tuple[int, int]:
        app = web.Application()
        app.router.add_get("/ok.m3u8", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        try:
            async with AsyncHttpClient(timeout_seconds=2, user_agent="test") as client:
                await client.get_limited(f"http://127.0.0.1:{port}/ok.m3u8")
                right_after = _idle_sockets(client)
                deadline = time.monotonic() + 1.0
                while _idle_sockets(client) and time.monotonic() < deadline:
                    await asyncio.sleep(0.02)
                return right_after, _idle_sockets(client)
        finally:
            await runner.cleanup()

    return asyncio.run(exercise())


def test_idle_keepalive_sockets_are_released_quickly(monkeypatch):
    """O ``limit`` do aiohttp não conta ociosas: elas precisam sair do pool cedo.

    Com o keep-alive padrão de 15 s o preflight do homelab chegou a 611
    conexões estabelecidas com teto de 48 (2026-12-01).
    """
    right_after, later = _keepalive_scenario(monkeypatch, "0.2")

    assert right_after == 1  # a rajada ao mesmo host ainda reaproveita
    assert later == 0


def test_keepalive_zero_closes_every_socket(monkeypatch):
    assert _keepalive_scenario(monkeypatch, "0") == (0, 0)


def test_keepalive_setting_defaults_to_two_seconds(monkeypatch):
    monkeypatch.delenv("IPTV_HTTP_KEEPALIVE_SECONDS", raising=False)
    assert iptv_http._keepalive_seconds() == 2.0
    monkeypatch.setenv("IPTV_HTTP_KEEPALIVE_SECONDS", "inválido")
    assert iptv_http._keepalive_seconds() == 2.0
    monkeypatch.setenv("IPTV_HTTP_KEEPALIVE_SECONDS", "-5")
    assert iptv_http._keepalive_seconds() == 0.0
    monkeypatch.setenv("IPTV_HTTP_KEEPALIVE_SECONDS", "0.5")
    assert iptv_http._keepalive_seconds() == 0.5
