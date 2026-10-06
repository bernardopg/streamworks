#!/usr/bin/env python3
"""Origem HTTP controlada para smoke Android; não acessa fontes ou Docker reais.

Uso: python tools/android_fixture_server.py /tmp/android-fixture.mp4
Depois: adb reverse tcp:8765 tcp:8765
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def serve(video: Path, port: int = 8765) -> None:
    """Serve um catálogo mínimo e vídeo que exige Referer por item."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            pass  # Não registrar URLs ou credenciais.

        def do_GET(self) -> None:
            route = urlsplit(self.path).path
            if route == "/fixture.mp4":
                if self.headers.get("Referer") != "https://fixture.invalid/":
                    self.send_error(403)
                    return
                content = video.read_bytes()
                start, end = 0, len(content) - 1
                partial = self.headers.get("Range", "").startswith("bytes=")
                if partial:
                    try:
                        limits = self.headers["Range"].removeprefix("bytes=").split("-")
                        start = int(limits[0])
                        end = min(int(limits[1]) if limits[1] else end, end)
                    except (ValueError, IndexError):
                        self.send_error(416)
                        return
                if start < 0 or start > end:
                    self.send_error(416)
                    return
                self.send_response(206 if partial else 200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                if partial:
                    self.send_header(
                        "Content-Range", f"bytes {start}-{end}/{len(content)}"
                    )
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                self.wfile.write(content[start : end + 1])
                return
            item = {
                "id": "fixture",
                "title": "Filme Fixture",
                "url": f"http://127.0.0.1:{port}/fixture.mp4",
                "headers": {"Referer": "https://fixture.invalid/"},
                "source": "Origem de teste",
                "genre": "Teste",
            }
            if route in {"/api/vod/movies", "/api/vod/recordings"}:
                payload = {"ok": True, "available": True, "total": 1, "items": [item]}
            elif route == "/api/validate/status":
                payload = {"ok": True, "running": False, "log": ["Origem de teste"]}
            else:
                self.send_error(404)
                return
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    serve(Path(sys.argv[1]))
