"""PIPE-05: servidor de loopback e decoder sintético, sem DNS externo."""

import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import aiohttp
import pytest

from conftest import make_m3u
import iptv_pipeline as pipeline
import iptv_http


@pytest.fixture
def origin(monkeypatch):
    events = []

    class Server(ThreadingHTTPServer):
        request_queue_size = 128

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            events.append(("get", self.path, time.monotonic()))
            if self.path == "/slow":
                time.sleep(0.25)
            if self.path == "/timeout":
                time.sleep(1.4)
            status = {"/limited": 429, "/denied": 403}.get(self.path, 200)
            self.send_response(status)
            if status == 429:
                self.send_header("Retry-After", "1")
            self.send_header("Content-Type", "video/mp2t")
            self.end_headers()
            try:
                self.wfile.write(b"x" * 512)
            except ConnectionError:
                pass
            events.append(("end", self.path, time.monotonic()))

    class Resolver(aiohttp.abc.AbstractResolver):
        async def resolve(self, host, port=0, family=socket.AF_INET):
            if host == "dns.test":
                raise OSError("dns")
            return [
                dict(
                    hostname=host,
                    host="127.0.0.1",
                    port=port,
                    family=socket.AF_INET,
                    proto=0,
                    flags=0,
                )
            ]

        async def close(self):
            pass

    def probe(url, *_args, **kwargs):
        path = "/" + url.rsplit("/", 1)[1]
        events.append(("probe", path, time.monotonic()))
        time.sleep(0.075)
        if path in {"/dns", "/limited", "/timeout"}:
            return False, "timeout", 75.0
        return True, "stream=ok", 75.0

    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setattr(iptv_http, "build_dns_resolver", Resolver)
    for key, value in dict(
        DEFAULT_HTTP_PREFLIGHT=True,
        DEFAULT_ASYNC_HTTP=True,
        DEFAULT_HTTP_RETRIES=0,
        DEFAULT_ACTIVE_PROBE=True,
        DEFAULT_HOST_PREFILTER=False,
        DEFAULT_ACTIVE_DEFERRED_RETRIES=False,
        validate_stream_timed=probe,
        _DEFAULT_VALIDATE_STREAM_TIMED=probe,
        socks_proxy_configured=lambda: False,
    ).items():
        monkeypatch.setattr(pipeline, key, value)
    with Server(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield server.server_port, events
        finally:
            server.shutdown()
            thread.join()


def run_case(
    project_env, monkeypatch, origin, paths, stream, workers=4, cache=False, **options
):
    port, events = origin
    events.clear()
    monkeypatch.setenv("IPTV_HTTP_PREFLIGHT_STREAM", str(int(stream)))
    source = project_env["current"] / "normalized.m3u"
    source.write_text(
        make_m3u(
            *[
                (str(i), f"Canal {i}", f"http://{name}.test:{port}/{name}")
                for i, name in enumerate(paths)
            ]
        )
    )
    return pipeline.validate_playlist(
        source,
        timeout=1,
        workers=workers,
        use_cache=cache,
        include_auxiliary=False,
        ignore_vault=True,
        **options,
    )


def test_live_before_tail(project_env, monkeypatch, origin):
    report = run_case(project_env, monkeypatch, origin, ["fast", "slow"], True)
    events = origin[1]
    assert next(t for e, p, t in events if (e, p) == ("probe", "/fast")) < next(
        t for e, p, t in events if (e, p) == ("end", "/slow")
    )
    assert report["valid"] == report["total_checked"] == 2
    assert report["validation_stages"]["active_probe"]["count"] == 2


def test_same_verdicts_and_retry_after(project_env, monkeypatch, origin):
    paths = ["fast", "slow", "limited", "denied", "timeout", "dns"]
    reports = []
    for stream in (False, True):
        reports.append(run_case(project_env, monkeypatch, origin, paths, stream))
        events = origin[1]
        assert sum(e == "get" and p == "/limited" for e, p, _ in events) == 1
        assert not any(e == "probe" and p == "/denied" for e, p, _ in events)
    at = {e: t for e, p, t in events if p == "/limited"}
    assert at["probe"] - at["get"] >= 1
    for key in (
        "total_checked",
        "valid",
        "invalid",
        "inconclusive",
        "transient_deferred",
        "top_failures",
    ):
        assert reports[0][key] == reports[1][key]
    assert reports[1]["valid"] == 2
    assert reports[1]["transient_deferred"] == 3
    assert {k: v["count"] for k, v in reports[0]["validation_stages"].items()} == {
        k: v["count"] for k, v in reports[1]["validation_stages"].items()
    }


@pytest.mark.parametrize("stream", [False, True])
def test_deadline_does_not_duplicate_live(project_env, monkeypatch, origin, stream):
    """Quem não respondeu no prazo vai ao probe ativo, com ou sem janela.

    Sem a janela, a URL lenta saía reprovada como ``CancelledError`` (PIPE-10).
    """
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT_BATCH_DEADLINE", 0.15)
    report = run_case(project_env, monkeypatch, origin, ["fast", "slow"], stream)
    assert report["valid"] == report["total_checked"] == 2
    assert report["async_http"]["deadline_deferred"] == 1
    assert sorted(p for e, p, _ in origin[1] if e == "probe") == ["/fast", "/slow"]


def test_interrupt_resume(project_env, monkeypatch, origin):
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_FLUSH_BATCH_SIZE", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT_BATCH_SIZE", 2)
    paths = [f"fast{i}" for i in range(12)]
    original = pipeline.run_http_validation_batch

    def interrupt(**kwargs):
        if sum(e == "probe" for e, _, _ in origin[1]) >= 4:
            raise KeyboardInterrupt()
        return original(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "run_http_validation_batch", interrupt)
        with pytest.raises(KeyboardInterrupt):
            run_case(
                project_env, monkeypatch, origin, paths, True, workers=1, cache=True
            )
    first = [p for e, p, _ in origin[1] if e == "probe"]
    report = run_case(
        project_env, monkeypatch, origin, paths, True, workers=1, cache=True
    )
    assert report["valid"] == report["total_checked"] == len(paths)
    # Quantos resultados estavam a caminho do cache na interrupção depende da
    # máquina. O contrato é aproveitar o que foi gravado e não testar de novo.
    assert 0 < report["cache_hits"] <= len(first)
    assert (
        len([p for e, p, _ in origin[1] if e == "probe"])
        == len(paths) - report["cache_hits"]
    )


@pytest.mark.skipif(os.getenv("PIPE05_BENCH") != "1", reason="medição manual em Linux")
def test_measure_stream(project_env, monkeypatch, origin):
    """PIPE05_BENCH=1 taskset -c 0 .venv/bin/python -m pytest -s -k measure_stream."""
    from pathlib import Path

    paths = [
        "slow",
        "limited",
        "denied",
        "timeout",
        "dns",
        *(f"fast{i}" for i in range(128)),
    ]
    monkeypatch.setattr(pipeline, "feedback", lambda *_a, **_kw: None)
    for workers in (48, 56, 64):
        for _ in range(3):
            for stream in (False, True):
                samples = []
                stop = threading.Event()

                def sample():
                    while not stop.is_set():
                        rss = int(Path("/proc/self/statm").read_text().split()[1])
                        samples.append(
                            (
                                len(os.listdir("/proc/self/fd")),
                                rss * os.sysconf("SC_PAGE_SIZE"),
                            )
                        )
                        stop.wait(0.002)

                sampler = threading.Thread(target=sample)
                sampler.start()
                try:
                    start = time.monotonic()
                    report = run_case(
                        project_env, monkeypatch, origin, paths, stream, workers=workers
                    )
                    duration = time.monotonic() - start
                finally:
                    stop.set()
                    sampler.join()
                limited = sum(e == "get" and p == "/limited" for e, p, _ in origin[1])
                assert limited == 1
                assert report["valid"] == report["fresh_valid"] == 129
                assert report["total_checked"] == len(paths)
                print(
                    "PIPE05",
                    workers,
                    int(stream),
                    round(duration, 3),
                    report["valid"],
                    limited,
                    max(f for f, _ in samples),
                    round(max(r for _, r in samples) / 2**20, 2),
                    flush=True,
                )


def test_retry_after_get_and_invalid_header(project_env, monkeypatch, origin):
    # O cabeçalho só admite segundos inteiros: o relógio da espera anda 5× mais
    # rápido, e o caminho cabeçalho -> prazo -> espera continua o de produção.
    real_delay = iptv_http._retry_delay
    asked = []

    def faster(value):
        asked.append(value)
        return real_delay(value) / 5

    monkeypatch.setattr(iptv_http, "_retry_delay", faster)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_RETRIES", 1)
    report = run_case(project_env, monkeypatch, origin, ["limited"], True)
    monkeypatch.setattr(iptv_http, "_retry_delay", real_delay)
    assert asked == ["1", "1"]
    attempts = [t for e, _, t in origin[1] if e == "get"]
    assert len(attempts) == 2
    assert attempts[1] - attempts[0] >= 0.2
    assert report["total_checked"] == report["invalid"] == 1
    assert iptv_http._retry_delay("invalid") == 0
    monkeypatch.setattr(time, "time", lambda: 0)
    assert iptv_http._retry_delay("Thu, 01 Jan 1970 00:01:00 GMT") == 60


def test_long_retry_after_never_probes_early(project_env, monkeypatch, origin):
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT_BATCH_DEADLINE", 0.25)
    report = run_case(project_env, monkeypatch, origin, ["limited"], True)
    assert report["not_tested"] == 1
    assert report["invalid"] == 0
    assert not any(e == "probe" for e, _, _ in origin[1])


def test_requeue_and_limit(project_env, monkeypatch, origin):
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_MAX_PER_HOST", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS", 1)
    original = iptv_http.AsyncHttpClient.validate_url
    skipped = []

    async def skip_once(self, url, controller, **kwargs):
        if url.endswith("/skip") and not skipped:
            skipped.append(url)
            return iptv_http.HttpValidationResult(
                url, False, (), iptv_http.FailureKind.SKIPPED_HOST
            )
        return await original(self, url, controller, **kwargs)

    monkeypatch.setattr(iptv_http.AsyncHttpClient, "validate_url", skip_once)
    monkeypatch.setenv("IPTV_HTTP_PREFLIGHT_STREAM", "1")
    source = project_env["current"] / "normalized.m3u"
    paths = ["a", "b", "skip", "c", "d"]
    source.write_text(
        make_m3u(
            *[
                (str(i), f"Canal {i}", f"http://same.test:{origin[0]}/{path}")
                for i, path in enumerate(paths)
            ],
            ("x", "Outro", f"http://other.test:{origin[0]}/x"),
        )
    )
    report = pipeline.validate_playlist(
        source,
        timeout=1,
        workers=4,
        use_cache=False,
        include_auxiliary=False,
        ignore_vault=True,
    )
    assert report["preflight_skip_requeued"] == 1
    assert report["valid"] == report["total_checked"] == 6
    assert report["async_http"]["stream_probes"] == 6
    probes = [(p, t) for e, p, t in origin[1] if e == "probe"]
    assert "/x" in [p for p, _ in probes[:2]]
    times = [t for p, t in probes if p != "/x"]
    assert all(b - a >= 0.075 for a, b in zip(times, times[1:]))


def test_consumer_interruption_is_not_http_fallback(project_env, monkeypatch, origin):
    def fail(*_args, **_kwargs):
        raise TimeoutError("rede indisponível")

    monkeypatch.setattr(pipeline._ValidationResourceSampler, "sample", fail)
    with pytest.raises(TimeoutError, match="rede indisponível"):
        run_case(
            project_env,
            monkeypatch,
            origin,
            ["a", "b", "c", "d", "slow"],
            True,
            workers=1,
        )
    assert len([e for e, _, _ in origin[1] if e == "probe"]) == 1


def test_streaming_checks_network_even_with_progress_disabled(
    project_env, monkeypatch, origin
):
    import daily_network

    monitor = daily_network.DailyNetwork(project_env["tmp"] / "health.json")
    monkeypatch.setattr(daily_network, "_probe", lambda url: "ok")
    report = run_case(
        project_env,
        monkeypatch,
        origin,
        ["fast"],
        True,
        progress_every=0,
        network=monitor,
    )
    assert report["valid"] == report["async_http"]["stream_probes"] == 1
    assert "validate.results" in monitor.path.read_text()


def test_duplicate_live_notification_does_not_repeat_probe(
    project_env, monkeypatch, origin
):
    original = pipeline.run_http_validation_batch

    def batch(**kwargs):
        notify = kwargs["on_live"]

        async def duplicate(result):
            await notify(result)
            await notify(result)

        kwargs["on_live"] = duplicate
        return original(**kwargs)

    monkeypatch.setattr(pipeline, "run_http_validation_batch", batch)
    report = run_case(project_env, monkeypatch, origin, ["fast"], True)
    assert report["valid"] == report["async_http"]["stream_probes"] == 1
    assert [path for event, path, _ in origin[1] if event == "probe"] == ["/fast"]


def test_live_host_in_cooldown_waits_for_normal_queue(project_env, monkeypatch, origin):
    # O prazo ainda existe na admissão, mas vence antes de a fila consumi-lo.
    monkeypatch.setattr(
        iptv_http.AdaptiveHostController, "retry_delay", lambda self, host: 1e-9
    )
    report = run_case(project_env, monkeypatch, origin, ["fast"], True)
    assert report["async_http"]["stream_probes"] == 0
    assert report["valid"] == 1
    assert [path for event, path, _ in origin[1] if event == "probe"] == ["/fast"]
