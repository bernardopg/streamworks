"""Prova de mídia e recuperação de servidores de partida lenta."""

from types import SimpleNamespace

import pytest

import iptv_pipeline as pipeline
from conftest import make_m3u


@pytest.mark.parametrize(
    ("progress", "expected"),
    [
        ("", False),
        ("out_time_us=N/A\nprogress=end", False),
        ("out_time_us=2999999\nprogress=end", False),
        ("frame=0\nout_time_us=6000000\nprogress=end", False),
        ("frame=155\nout_time_us=6000000\nprogress=continue", False),
        ("frame=155\nout_time_us=5500000\nprogress=end", True),
        ("out_time_us=6000000\nprogress=end", True),
    ],
)
def test_media_proof(monkeypatch, progress, expected):
    monkeypatch.setattr(
        pipeline.shutil, "which", lambda n: n if n == "ffmpeg" else None
    )
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "_await_probe_memory_headroom", lambda: None)
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        return SimpleNamespace(returncode=0, stdout=progress, stderr="")

    monkeypatch.setattr(pipeline.subprocess, "run", run)
    ok, detail = pipeline.validate_stream(
        "https://example.test/live", 14, "UA", preflighted=True
    )
    assert ok is expected
    assert detail == ("ok" if expected else "[transient] ffmpeg_incomplete")
    assert commands[0][commands[0].index("-progress") + 1] == "pipe:1"
    assert commands[0][commands[0].index("-t") + 1] == "6"


@pytest.mark.parametrize(
    ("diagnosis", "label"),
    [
        ("HTTP error 404 Not Found", "http=404"),
        ("Server returned 503 Service Unavailable", "http=503"),
        ("Failed to resolve hostname", "failed to resolve"),
        ("Connection timed out", "timeout"),
        ("Connection refused", "connection refused"),
        ("TLS handshake failed", "transient tls"),
        ("non-existing PPS 0 referenced", "decoder pps"),
        ("Invalid data found when processing input", "decoder invalid data"),
        ("opaque", "ffmpeg_failure"),
    ],
)
def test_no_private_input_in_failure(monkeypatch, diagnosis, label):
    monkeypatch.setattr(
        pipeline.shutil, "which", lambda n: n if n == "ffmpeg" else None
    )
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "_await_probe_memory_headroom", lambda: None)
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=1,
            stderr=f"https://example.test/live?private=x {diagnosis}",
            stdout="",
        ),
    )
    assert pipeline.validate_stream(
        "https://example.test/live", 14, "UA", preflighted=True
    ) == (False, label)


def test_retry_without_success_history_only_for_repeated_slow_starts(
    project_env, monkeypatch
):
    urls = [f"https://slow.test/{i}" for i in range(3)] + [
        "https://single.test/x",
        "https://slow.test/dead",
    ]
    (project_env["current"] / "normalized.m3u").write_text(
        make_m3u(*[(str(i), "TV", u) for i, u in enumerate(urls)])
    )
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_TRANSIENT_RETRIES", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT", 14)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_MIN_GAP", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_THIRD_PASS", False)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(
        pipeline,
        "_load_functional_grace",
        lambda: {"misses": {}, "published": {pipeline._grace_key(u): 0 for u in urls}},
    )
    calls = {u: [] for u in urls}

    def probe(url, timeout, *args):
        calls[url].append(timeout)
        if url.endswith("dead"):
            return False, "http=404", 10.0
        if timeout >= 26:
            return True, "ok", 22000.0
        return False, "timeout", 14000.0

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", probe)
    result = pipeline.validate_playlist(workers=1, timeout=14, use_cache=False)
    assert result["valid"] == 3
    assert calls[urls[0]] == [14, 26]
    assert calls[urls[-2]] == [14, 14]
    assert calls[urls[-1]] == [14]


@pytest.mark.skipif(not pipeline.shutil.which("ffmpeg"), reason="FFmpeg ausente")
def test_real_ffmpeg_decodes_radio_but_rejects_early_eof(tmp_path, monkeypatch):
    import wave
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "USE_TORSOCKS_FOR_FFMPEG", False)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MEMORY_LIMIT_MIB", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MIN_AVAILABLE_MIB", 0)
    for seconds in (1, 7):
        with wave.open(str(tmp_path / f"{seconds}.wav"), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 8000 * seconds)
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    ) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,))
        worker.start()
        try:
            for seconds, expected in ((1, False), (7, True)):
                url = f"http://127.0.0.1:{server.server_port}/{seconds}.wav"
                ok, _ = pipeline.validate_stream(url, 14, "test", preflighted=True)
                assert ok is expected
        finally:
            server.shutdown()
            worker.join()
