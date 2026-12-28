"""Trakt e SIMKL sintéticos em loopback, com um defeito por vez.

``mode`` escolhe o defeito da próxima resposta de cada rota; sem ele, o serviço
se comporta como a documentação oficial descreve. Nada aqui é credencial real.
"""

import json
import threading
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ACCESS = "acesso-sintetico-1"
REFRESH = "renovacao-sintetica-1"
DEVICE = "dispositivo-sintetico"
SECRET = "segredo-sintetico-do-aplicativo"
CLIENT = "aplicativo-sintetico"
SECRETS = (ACCESS, REFRESH, DEVICE, SECRET)

MOVIE = {"title": "Lua", "year": 2020, "ids": {"imdb": "tt1234567", "tmdb": 603}}
SHOW = {"title": "Maré", "year": 2021, "ids": {"imdb": "tt7654321"}}


class Service:
    def __init__(self):
        self.requests = []
        self.scrobbles = []
        #: ``prefixo da rota -> lista de (status, corpo, cabeçalhos)``.
        self.plan = {}
        self.approved = False
        self.access = ACCESS
        self.refresh = REFRESH
        self.expires_in = 604800
        #: Conta que responde pelo token; ``None`` imita resposta sem o id.
        self.account = "conta-sintetica-a"
        self.release = threading.Event()
        self.url = ""

    def fail(self, prefix, *answers):
        self.plan.setdefault(prefix, []).extend(answers)

    def planned(self, path):
        for prefix, answers in self.plan.items():
            if path.startswith(prefix) and answers:
                return answers.pop(0)
        return None

    def answer(self, method, path, body, bearer):
        if path == "/oauth/device/code":
            return 200, {
                "device_code": DEVICE,
                "user_code": "AB12CD34",
                "verification_url": "https://trakt.tv/activate",
                "expires_in": 600,
                "interval": 5,
            }
        if path == "/oauth/device/token":
            return (200, self.tokens()) if self.approved else (400, None)
        if path == "/oauth/token":
            if body.get("refresh_token") != self.refresh:
                return 400, {"error": "invalid_grant"}
            # A renovação troca os dois tokens, e o anterior deixa de valer.
            self.access += "x"
            self.refresh += "x"
            return 200, self.tokens()
        if path == "/oauth/pin":
            return 200, {
                "result": "OK",
                "device_code": "DEVICE_CODE",
                "user_code": "ABCDE",
                "verification_uri": "https://simkl.com/pin",
                "expires_in": 900,
                "interval": 5,
            }
        if path == "/oauth/pin/ABCDE":
            if not self.approved:
                return 200, {"result": "KO", "message": "Authorization pending"}
            return 200, {"result": "OK", "access_token": self.access}
        if bearer != f"Bearer {self.access}":
            return 401, None
        if path == "/users/settings":
            if method == "POST":
                number = sum((self.account or "").encode())
                return 200, {"account": {"id": number or None}}
            return 200, {"user": {"ids": {"slug": "pessoa", "uuid": self.account}}}
        if path.startswith("/scrobble/"):
            self.scrobbles.append((path.rsplit("/", 1)[1], body))
            return 201, {"action": "scrobble"}
        return 200, {
            "/sync/watchlist/movies": [{"type": "movie", "movie": MOVIE}, 3],
            "/sync/watchlist/shows": [{"type": "show", "show": SHOW}],
            "/sync/all-items/movies/plantowatch": {"movies": [{"movie": MOVIE}]},
            "/sync/all-items/shows/plantowatch": {"shows": [{"show": SHOW}]},
            "/sync/all-items/anime/plantowatch": None,
        }[path]

    def tokens(self):
        return {
            "access_token": self.access,
            "refresh_token": self.refresh,
            "expires_in": self.expires_in,
        }


@contextmanager
def tracking_server():
    service = Service()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _serve(self):
            path = urlsplit(self.path).path
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.loads(raw) if raw else {}
            service.requests.append((self.command, self.path, dict(self.headers), body))
            headers = {}
            planned = service.planned(path)
            if planned == "slow":
                service.release.wait(5)
                planned = (200, {}, {})
            if planned == "drop":
                # Recebeu, processou e caiu antes de responder.
                service.answer(
                    self.command, path, body, self.headers.get("Authorization")
                )
                self.close_connection = True
                return
            if planned:
                status, answer, headers = planned
            else:
                status, answer = service.answer(
                    self.command, path, body, self.headers.get("Authorization")
                )
            data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            with suppress(ConnectionError):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        do_GET = do_POST = _serve

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = False
        worker = threading.Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        service.url = f"http://127.0.0.1:{server.server_port}"
        try:
            yield service
        finally:
            service.release.set()
            server.shutdown()
            worker.join()
