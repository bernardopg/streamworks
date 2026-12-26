"""Addon HTTP descartável. Cada prefixo seleciona um comportamento de rede."""

import json
import threading
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from addon_contract import MANIFEST_MAX_BYTES

MANIFEST = {
    "id": "org.invalid.cinema",
    "version": "1.0.0",
    "name": "Cinema",
    "resources": ["catalog", "meta", "stream", "subtitles"],
    "types": ["movie"],
    "catalogs": [
        {
            "id": "filmes",
            "type": "movie",
            "name": "Filmes",
            "extra": [{"name": "search"}],
        }
    ],
}
MOVIE = {"id": "tt1234567", "type": "movie", "name": "Lua"}
RESOURCES = {
    "manifest.json": MANIFEST,
    "catalog": {"metas": [MOVIE]},
    "meta": {"meta": MOVIE},
    "stream": {"streams": [{"url": "https://video.invalid/lua.mp4", "title": "Lua"}]},
    "subtitles": {
        "subtitles": [{"url": "https://video.invalid/lua.srt", "lang": "pt"}]
    },
}


@contextmanager
def addon_server():
    release = threading.Event()
    paths = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            paths.append(self.path)
            mode, _, resource = self.path.lstrip("/").partition("/")
            body = json.dumps(RESOURCES.get(resource.split("/")[0])).encode()
            if mode == "slow":
                release.wait(1)
            elif mode in {"large", "unknown-size"}:
                body = b" " * (MANIFEST_MAX_BYTES + 1)
            elif mode == "invalid":
                body = b"{"
            elif mode == "deep":
                body = b"[" * 3000 + b"]" * 3000
            with suppress(ConnectionError):
                if mode in {"redirect", "malformed"}:
                    self.send_response(302)
                    self.send_header(
                        "Location",
                        "https://internal.invalid/"
                        if mode == "redirect"
                        else "https://[",
                    )
                else:
                    self.send_response(200)
                if mode != "unknown-size":
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = False
        worker = threading.Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", paths
        finally:
            release.set()
            server.shutdown()
            worker.join()
