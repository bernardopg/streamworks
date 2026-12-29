"""Origem FAST sintética em HTTP local: catálogo, boot e canais com sessão."""

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

TOKEN = "TOKEN-SINTETICO-0001"


class Origin:
    def __init__(self):
        self.base = ""
        #: ``caminho -> resposta``: valor JSON, ``bytes`` crus, código HTTP ou
        #: ``"lento"``, que segura a resposta até o servidor fechar.
        self.answers = {}
        #: Todos os pedidos: ``(caminho, Authorization)``.
        self.calls = []


@contextmanager
def fast_origin():
    origin = Origin()
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            origin.calls.append((path, self.headers.get("Authorization")))
            answer = origin.answers.get(path, 404)
            if answer == "lento":
                release.wait(10)
                self.close_connection = True
                return
            status = answer if isinstance(answer, int) else 200
            body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass  # o cliente desistiu (resposta enorme)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    origin.base = f"http://127.0.0.1:{server.server_port}"
    try:
        yield origin
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join()
