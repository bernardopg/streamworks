"""Quedas de conexão controladas sem acesso a fontes reais."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import time

import pytest

import iptv_pipeline as pipeline
from iptv_http import HttpDownloadJob, run_http_download_batch

DATA = b"#EXTM3U\n" + b"#EXTINF:-1,Canal\nhttps://live.example/stream\n" * 8000
CUT = 131072


@pytest.mark.parametrize(
    "mode", ["resume", "changed", "invalid", "weak", "no_retry", "short", "wrong_etag"]
)
def test_truncated_fetch_is_atomic(tmp_path, mode):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.headers.get("Range"), self.headers.get("If-Range")))
            if len(requests) == 1:
                self.send_response(200)
                self.send_header("ETag", 'W/"old"' if mode == "weak" else '"old"')
                self.send_header("Content-Length", str(len(DATA)))
                self.end_headers()
                self.wfile.write(DATA[:CUT])
                self.wfile.flush()
                # Sob carga, o aiohttp pode receber o EOF antes de consumir o
                # primeiro bloco. Simule a queda só depois de gravar o prefixo.
                partial = tmp_path / ".catalog.m3u.part"
                until = time.monotonic() + 2
                while time.monotonic() < until:
                    if partial.exists() and partial.stat().st_size >= CUT // 2:
                        break
                    time.sleep(0.005)
                self.close_connection = True
                return
            if mode in {"resume", "invalid", "short", "wrong_etag"}:
                self.send_response(206)
                self.send_header("ETag", '"bad"' if mode == "wrong_etag" else '"old"')
                start = CUT - 1 if mode == "invalid" else CUT
                self.send_header(
                    "Content-Range", f"bytes {start}-{len(DATA) - 1}/{len(DATA)}"
                )
                data = DATA[start:-1] if mode == "short" else DATA[start:]
            else:
                self.send_response(200)
                self.send_header("ETag", '"new"')
                data = DATA + b"#novo\n"
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    target = tmp_path / "catalog.m3u"
    target.write_bytes(b"anterior")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            result, stats = run_http_download_batch(
                jobs=[
                    HttpDownloadJob(
                        "k", f"http://127.0.0.1:{server.server_port}/lista", target
                    )
                ],
                timeout_seconds=3,
                user_agent="test",
                max_connections=1,
                max_per_host=1,
                retries=1,
                retry_budget_per_host=int(mode != "no_retry"),
            )
        finally:
            server.shutdown()
            thread.join()
    assert not list(tmp_path.glob("*.part"))
    assert stats["127.0.0.1"]["retries"] == int(mode != "no_retry")
    if mode != "no_retry":
        assert requests[1] == (
            (None, None) if mode == "weak" else (f"bytes={CUT}-", '"old"')
        )
    if mode in {"invalid", "no_retry", "short", "wrong_etag"}:
        assert not result["k"].ok
        assert target.read_bytes() == b"anterior"
    else:
        expected = DATA if mode == "resume" else DATA + b"#novo\n"
        assert result["k"].ok
        assert result["k"].bytes_written == len(expected)
        assert target.read_bytes() == expected


@pytest.mark.parametrize("backoff", [False, True])
def test_corrupt_cache_never_masks_last_healthy_download(project_env, backoff):
    spec = pipeline.SourceSpec("x", "https://source.example/test", "group")
    for day, body in [("2026-12-20", DATA), ("2026-12-21", b"<html>error</html>")]:
        f = pipeline.RAW_DIR / day / "group/x.m3u"
        f.parent.mkdir(parents=True)
        f.write_bytes(body)
    target = pipeline.RAW_DIR / "2026-12-22/group/x.m3u"
    restore = (
        pipeline._recover_backoff_fetch if backoff else pipeline._recover_failed_fetch
    )
    result = restore(spec, target, "2026-12-22", 1)
    assert result and result["recovered_from"] == "2026-12-20"
    assert target.read_bytes() == DATA
    assert pipeline._raw_origin_day(target) == "2026-12-20"
