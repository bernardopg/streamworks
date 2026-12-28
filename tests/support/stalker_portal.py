"""Portal Stalker sintético em HTTP local, com token que vence e defeitos."""

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

MAC = "00:1A:79:AB:CD:EF"
NOW = 1_800_000_000
PAGE_SIZE = 2


def channel(number, name, genre="1", **extra):
    return {
        "id": str(number),
        "name": name,
        "number": str(number),
        "tv_genre_id": genre,
        "cmd": f"ffmpeg http://localhost/ch/{number}_",
        **extra,
    }


class Portal:
    def __init__(self):
        self.path = "/stalker_portal/server/load.php"
        self.tokens = 0
        #: Token aceito agora; ``None`` recusa todos.
        self.valid = ""
        #: ``ação -> resposta``: valor de ``js``, ``bytes`` crus ou código HTTP.
        self.answers = {}
        #: Quantas vezes ``answers`` vale antes de voltar ao normal, por ação.
        self.times = {}
        #: Todos os pedidos: ``(ação, parâmetros, cabeçalhos)``.
        self.calls = []
        self.profile = {"id": "1", "status": 0, "blocked": "0"}
        self.genres = [
            {"id": "*", "title": "All"},
            {"id": "1", "title": "Notícias"},
            {"id": "2", "title": "Noite", "censored": "1"},
        ]
        self.channels = [
            channel(1, "Canal Um HD", xmltv_id="um.br"),
            channel(2, "Canal Dois"),
            channel(3, "Canal Reservado", "2"),
            channel(720, "Canal Três"),
            channel(5, "Canal Cinco"),
        ]
        self.guide = {
            "1": [
                {
                    "name": "Jornal <Um>",
                    "descr": "Notícias & tempo",
                    "start_timestamp": NOW - 600,
                    "stop_timestamp": str(NOW + 600),
                }
            ],
            "720": [
                {
                    "name": "Filme",
                    "start_timestamp": NOW - 60,
                    "stop_timestamp": NOW + 60,
                }
            ],
        }

    def actions(self):
        return [action for action, _query, _headers in self.calls]

    def expire(self):
        """O portal esquece o token sem avisar."""
        self.valid = "outro"

    def answer(self, action, query, authorization):
        if action in self.answers and self.times.get(action, 1) > 0:
            if action in self.times:
                self.times[action] -= 1
            return self.answers[action]
        if action == "handshake":
            self.tokens += 1
            self.valid = f"TOKEN-{self.tokens:04d}"
            return {"token": self.valid}
        if authorization != f"Bearer {self.valid}":
            return b"Authorization failed."
        if action == "get_profile":
            return self.profile
        if action == "get_genres":
            return self.genres
        if action == "get_ordered_list":
            first = (int(query["p"]) - 1) * PAGE_SIZE
            return {
                "total_items": len(self.channels),
                "max_page_items": PAGE_SIZE,
                "data": self.channels[first : first + PAGE_SIZE],
            }
        if action == "create_link":
            number = query["cmd"].rsplit("/", 1)[1].rstrip("_")
            return {
                "cmd": f"ffmpeg http://live.exemplo.invalid/play/{number}"
                f"?play_token={len(self.calls)}"
            }
        return {"data": self.guide}


@contextmanager
def stalker_portal():
    portal = Portal()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parsed = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(parsed.query).items()}
            action = query.get("action", "")
            portal.calls.append((action, query, dict(self.headers)))
            status, body = 404, b"<html>nada aqui</html>"
            if parsed.path == portal.path:
                status = 200
                found = portal.answer(action, query, self.headers.get("Authorization"))
                if type(found) is int:
                    status = found
                elif isinstance(found, bytes):
                    body = found
                else:
                    # ``{token}`` numa resposta vira o token de quem pediu.
                    token = self.headers.get("Authorization", "").removeprefix(
                        "Bearer "
                    )
                    body = json.dumps({"js": found}).replace("{token}", token).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    portal.url = f"http://127.0.0.1:{server.server_address[1]}/stalker_portal/c/"
    try:
        yield portal
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
