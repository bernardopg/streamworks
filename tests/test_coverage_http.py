"""Ramos de borda do cliente HTTP assíncrono (DNS, escopo de lote e prazos)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import iptv_http
from iptv_http import (
    AdaptiveHostController,
    AsyncHttpClient,
    FailureKind,
    benchmark_http_validation,
    download_http_jobs,
    http_batch_scope,
    run_http_validation_batch,
    validate_http_urls,
)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen_headers: list[dict[str, str]] = []

    def log_message(self, *_args: object) -> None:
        return

    def do_GET(self) -> None:
        type(self).seen_headers.append(dict(self.headers.items()))
        if self.path == "/slow.ts":
            time.sleep(1.0)
        routes = {
            "/busy": (503, "text/plain", b"busy"),
            "/live.m3u8": (
                200,
                "application/vnd.apple.mpegurl",
                b"#EXTM3U\n#EXTINF:5,\nok.ts\n",
            ),
            "/ok.ts": (200, "video/mp2t", b"stream-data"),
            "/slow.ts": (200, "video/mp2t", b"late"),
            # Manifesto válido sem segmento nem variante: nada para sondar.
            "/noref.m3u8": (
                200,
                "application/vnd.apple.mpegurl",
                b"#EXTM3U\n#EXT-X-VERSION:3\n",
            ),
        }
        status, content_type, body = routes.get(self.path, (404, "text/plain", b"no"))
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def base():
    _Handler.seen_headers = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


BATCH = {
    "timeout_seconds": 2,
    "user_agent": "test",
    "max_connections": 2,
    "max_per_host": 2,
}


class _FakeResolver:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = False

    async def close(self):
        self.closed = True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("auto", {}),
        (" 1.1.1.1 , 9.9.9.9 ", {"nameservers": ["1.1.1.1", "9.9.9.9"]}),
    ],
)
def test_dns_resolver_from_environment(monkeypatch, raw, expected):
    monkeypatch.setattr(iptv_http.aiohttp, "AsyncResolver", _FakeResolver)
    monkeypatch.setenv("IPTV_DNS_NAMESERVERS", raw)
    resolver = iptv_http.build_dns_resolver()
    assert isinstance(resolver, _FakeResolver)
    assert resolver.kwargs == expected


def test_dns_resolver_degrades_to_default(monkeypatch):
    monkeypatch.setenv("IPTV_DNS_NAMESERVERS", " , ")
    assert iptv_http.build_dns_resolver() is None

    def missing(**_kwargs):
        raise RuntimeError("aiodns ausente")

    monkeypatch.setattr(iptv_http.aiohttp, "AsyncResolver", missing)
    monkeypatch.setenv("IPTV_DNS_NAMESERVERS", "auto")
    assert iptv_http.build_dns_resolver() is None


def test_client_keeps_existing_loop_handler_and_closes_own_resolver(monkeypatch):
    resolver = _FakeResolver()
    monkeypatch.setattr(iptv_http, "build_dns_resolver", lambda: resolver)

    def handler(_loop, _context):
        return None

    async def scenario():
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(handler)
        async with AsyncHttpClient(timeout_seconds=1, user_agent="t"):
            assert loop.get_exception_handler() is handler
        assert resolver.closed is True

    asyncio.run(scenario())


def test_non_probe_success_closes_circuit_without_counting_recovery():
    controller = AdaptiveHostController(failure_threshold=1)

    async def scenario():
        state = await controller.acquire("h.test")
        await controller.release(state, FailureKind.TIMEOUT)
        assert state.trips == 1
        # Uma requisição já em voo termina depois, sem ser a sonda.
        state.active += 1
        await controller.release(state, FailureKind.CONTENT_INVALID)
        assert state.trips == 0
        assert state.recoveries == 0

    asyncio.run(scenario())


def test_validation_sends_authorization_and_per_url_headers(base):
    results, _ = run_http_validation_batch(
        urls=[
            (f"{base}/ok.ts", "Bearer t0k"),
            (f"{base}/noref.m3u8", None, {"Referer": "https://site.example/"}),
        ],
        **BATCH,
    )
    assert results[f"{base}/ok.ts"].ok is True
    hls = results[f"{base}/noref.m3u8"]
    assert hls.ok is True
    assert [stage.stage for stage in hls.stages] == ["http_preflight"]
    assert any(h.get("Authorization") == "Bearer t0k" for h in _Handler.seen_headers)
    assert any(
        h.get("Referer") == "https://site.example/" for h in _Handler.seen_headers
    )


def test_batch_scope_reuses_runner_and_replaces_client_on_new_config(base):
    with http_batch_scope():
        empty, _ = run_http_validation_batch(urls=[], **BATCH)
        assert empty == {}
        first, _ = run_http_validation_batch(urls=[(f"{base}/ok.ts", None)], **BATCH)
        second, _ = run_http_validation_batch(
            urls=[(f"{base}/ok.ts", None)], **{**BATCH, "timeout_seconds": 3}
        )
    assert first[f"{base}/ok.ts"].ok and second[f"{base}/ok.ts"].ok


async def _with_mute_server(scenario):
    """Servidor que responde ``/ok*`` e fica mudo no resto.

    ``/live*`` devolve um manifesto cujo segmento cai no lado mudo. Devolve o
    resultado de ``scenario(base, pedidos)`` e a lista de caminhos pedidos.
    """
    requested: list[str] = []
    released = asyncio.Event()

    async def handle(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        path = head.split(b" ", 2)[1].decode()
        requested.append(path)
        body = b""
        if path.startswith("/ok"):
            body = b"stream-data"
        elif path.startswith("/live"):
            body = b"#EXTM3U\n#EXTINF:5,\nmudo-segmento.ts\n"
        if body:
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: video/mp2t\r\n"
                b"Connection: close\r\nContent-Length: %d\r\n\r\n%b" % (len(body), body)
            )
            await writer.drain()
        else:
            await released.wait()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        return await scenario(f"http://127.0.0.1:{port}"), requested
    finally:
        released.set()
        server.close()


@pytest.mark.parametrize("mute", ["/mudo", "/live.m3u8?"])
def test_batch_deadline_without_on_live_stops_the_whole_queue(mute):
    """O prazo do lote encerra a chamada com a fila ainda cheia (PIPE-10).

    Sem ``on_live`` o cancelamento virava falha da URL e o worker pegava a
    próxima: com 2 conexões e 10 URLs mudas, a volta levava 40 s.
    """

    async def scenario(base):
        started = time.monotonic()
        results, hosts = await validate_http_urls(
            [(f"{base}/ok.ts", None)] + [(f"{base}{mute}{n}", None) for n in range(10)],
            batch_deadline_seconds=0.5,
            **{**BATCH, "timeout_seconds": 5},
        )
        return base, results, hosts, time.monotonic() - started

    (base, results, hosts, elapsed), requested = asyncio.run(
        _with_mute_server(scenario)
    )
    # Um único prazo de rede já levaria 5 s.
    assert elapsed < 4
    # O que respondeu fica; o que não respondeu sai ausente, e não como falha:
    # quem chama trata a ausência como inconclusiva e sonda a URL de novo.
    assert list(results) == [f"{base}/ok.ts"]
    assert results[f"{base}/ok.ts"].ok is True
    # Só as duas URLs em voo saíram para a rede, e a vaga do host foi devolvida.
    assert sorted({path for path in requested if path.startswith(mute)}) == [
        f"{mute}0",
        f"{mute}1",
    ]
    assert hosts["127.0.0.1"]["active"] == 0


def test_inner_cancellation_without_deadline_is_a_failure_of_one_url(base, monkeypatch):
    """Future interno cancelado (resolvedor DNS) não pode derrubar o lote."""
    get = AsyncHttpClient.get_limited

    async def flaky(self, url, **kwargs):
        if url.endswith("/slow.ts"):
            raise asyncio.CancelledError
        return await get(self, url, **kwargs)

    monkeypatch.setattr(AsyncHttpClient, "get_limited", flaky)
    results, _ = run_http_validation_batch(
        urls=[(f"{base}/slow.ts", None), (f"{base}/ok.ts", None)], **BATCH
    )
    failed = results[f"{base}/slow.ts"]
    assert (failed.ok, failed.detail) == (False, "CancelledError")
    assert results[f"{base}/ok.ts"].ok is True


def test_empty_download_batch():
    results, hosts = asyncio.run(
        download_http_jobs(
            [], timeout_seconds=1, user_agent="t", max_connections=1, max_per_host=1
        )
    )
    assert results == {}
    assert hosts == {}


def test_benchmark_without_output_file(base):
    report = benchmark_http_validation([(f"{base}/ok.ts", True)])
    assert report["cases"] == 1
    assert json.dumps(report)


def test_client_exit_without_enter_is_noop():
    client = AsyncHttpClient(timeout_seconds=1, user_agent="t")
    asyncio.run(client.__aexit__(None, None, None))


def test_batch_scope_closes_runner_without_client():
    with http_batch_scope():
        scope = iptv_http._BATCH_SCOPE.get()
        assert scope is not None
        runner = asyncio.Runner()
        runner.run(asyncio.sleep(0))
        scope["runner"] = runner
    # Runner fechado não aceita mais corrotinas.
    probe = asyncio.sleep(0)
    with pytest.raises(RuntimeError, match="closed"):
        runner.run(probe)
    probe.close()
    assert iptv_http._BATCH_SCOPE.get() is None


def test_worker_error_cancels_remaining_workers(monkeypatch):
    cancelled: list[str] = []

    async def fake_validate(self, url, controller, **_kwargs):
        if url.endswith("/boom"):
            raise RuntimeError("falha inesperada")
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.append(url)
            raise

    monkeypatch.setattr(AsyncHttpClient, "validate_url", fake_validate)

    async def scenario():
        return await validate_http_urls(
            [("http://h.test/slow", None), ("http://h.test/boom", None)], **BATCH
        )

    with pytest.raises(RuntimeError, match="falha inesperada"):
        asyncio.run(scenario())
    assert cancelled == ["http://h.test/slow"]


def test_download_below_limit_keeps_whole_body(base, tmp_path):
    target = tmp_path / "ok.ts"
    results, _hosts = asyncio.run(
        download_http_jobs(
            [iptv_http.HttpDownloadJob("ok", f"{base}/ok.ts", target, max_bytes=1024)],
            timeout_seconds=2,
            user_agent="t",
            max_connections=1,
            max_per_host=1,
        )
    )
    assert results["ok"].ok is True
    assert target.read_bytes() == b"stream-data"


def test_streaming_get_without_controller_returns_busy_status(base):
    async def exercise():
        async with AsyncHttpClient(
            timeout_seconds=2, user_agent="t", streaming=True
        ) as client:
            status, _, body, _ = await client.get_limited(base + "/busy")
            assert (status, body) == (503, b"busy")

    asyncio.run(exercise())


def test_streaming_segment_cancellation_propagates(base, monkeypatch):
    async def exercise():
        async with AsyncHttpClient(
            timeout_seconds=2, user_agent="t", streaming=True
        ) as client:
            get = client.get_limited

            async def cancellable(url, **kwargs):
                if url.endswith("/ok.ts"):
                    raise asyncio.CancelledError
                return await get(url, **kwargs)

            monkeypatch.setattr(client, "get_limited", cancellable)
            with pytest.raises(asyncio.CancelledError):
                await client.validate_url(base + "/live.m3u8", AdaptiveHostController())

    asyncio.run(exercise())
