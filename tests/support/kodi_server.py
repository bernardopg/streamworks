"""Control Room sintético para o addon do Kodi.

Responde com os exemplos de ``tests/fixtures/contracts/``, que
``tests/test_contract_clients.py`` confere contra o servidor de verdade. Só
stdlib: o mesmo arquivo roda dentro do contêiner com o Kodi 21.
"""

import copy
import gzip
import hashlib
import json
import re
import threading
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/contracts"
TOKEN = "swd_token-sintetico-do-aparelho"
ROUTES = {
    "/api/categories": "categories",
    "/api/channel-groups": "channel-groups",
    "/api/channel-groups/lookup": "channel-groups-lookup",
    "/api/guide": "guide",
    "/api/preferences": "preferences",
    "/api/vod/summary": "vod-summary",
    "/api/vod/movies": "vod-movies",
    "/api/vod/series": "vod-series",
    "/api/vod/series/series_358771498bcb5680fb9e/episodes": "vod-series-episodes",
    "/api/vod/sources": "vod-sources",
}
#: Rotas que o servidor real responde com ETag (as do índice de canais).
TAGGED = ("/api/categories", "/api/channel-groups")


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class ControlRoom:
    def __init__(self):
        self.base = ""
        #: ``caminho -> corpo`` no lugar do exemplo: dict, bytes, código HTTP
        #: ou função que recebe ``(handler, query)`` e responde sozinha.
        self.answers = {}
        #: ``caminho -> (código, tipo, bytes)`` das mídias, com ou sem corpo.
        self.media = {}
        #: Todos os pedidos: ``(caminho, query, cabeçalhos)``.
        self.calls = []
        self.token = TOKEN
        #: Encerra as respostas lentas quando o teste acaba.
        self.release = threading.Event()

    def document(self, path):
        return copy.deepcopy(self.answers.get(path) or fixture(ROUTES[path]))

    def paths(self):
        return [path for path, _query, _headers in self.calls]


def _respond(handler, room):
    parts = urlsplit(handler.path)
    query = {key: values[0] for key, values in parse_qs(parts.query).items()}
    room.calls.append((parts.path, query, dict(handler.headers)))
    answer = room.answers.get(parts.path)
    if callable(answer):
        answer(handler, query)
        return
    if parts.path in room.media:
        status, kind, body = room.media[parts.path]
        _send(handler, status, body, {"Content-Type": kind})
        return
    if handler.headers.get("Authorization") != f"Bearer {room.token}":
        _send(handler, 401, b'{"ok": false, "error": "credencial"}')
        return
    if isinstance(answer, int):
        _send(handler, answer, b'{"ok": false}')
        return
    if answer is None and parts.path not in ROUTES:
        _send(handler, 404, b"Not found")
        return
    body = answer
    if not isinstance(body, bytes):
        body = json.dumps(room.document(parts.path)).encode()
    headers = {}
    if re.match("|".join(TAGGED), parts.path):
        headers["ETag"] = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
        if handler.headers.get("If-None-Match") == headers["ETag"]:
            _send(handler, 304, b"", headers)
            return
    if "gzip" in handler.headers.get("Accept-Encoding", ""):
        headers["Content-Encoding"] = "gzip"
        body = gzip.compress(body)
    _send(handler, 200, body, headers)


def _send(handler, status, body, headers=None):
    handler.send_response(status)
    for name, value in (headers or {}).items():
        handler.send_header(name, value)
    if status != 304:
        handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


@contextmanager
def control_room(host="127.0.0.1", port=0):
    room = ControlRoom()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            with suppress(ConnectionError):
                _respond(self, room)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    room.base = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield room
    finally:
        room.release.set()
        server.shutdown()
        server.server_close()
        thread.join()
