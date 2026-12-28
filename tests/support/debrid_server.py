"""As quatro APIs debrid num servidor descartável (ADD-07).

Cada serviço fica em ``/<serviço>/…``, com conta, torrents e cache próprios, e
guarda estado como o de verdade: o que se acrescenta aparece na lista, e o que
se remove some. O formato das respostas segue a documentação citada em
``docs/architecture/addons.md``; nada aqui foi copiado de uma conta real.

``faults`` troca a resposta de uma rota: ``faults["torbox/user/me"] = (401, {},
{...})``. Uma lista é gasta uma resposta por pedido, e ``None`` nela é a
resposta normal.
"""

from __future__ import annotations

import email
import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

#: Chaves sintéticas; os testes procuram por elas onde não podem aparecer.
KEYS = {
    name: f"chave-sintetica-{name}-0123456789"
    for name in ("realdebrid", "alldebrid", "premiumize", "torbox")
}
READY = "a" * 40
MISSING = "b" * 40
#: Na ordem do torrent: o índice 0 não é vídeo e o 1 é a amostra.
FILES = [
    ("Lua/leia.txt", 10),
    ("Lua/amostra.mp4", 1_000),
    ("Lua/lua.mkv", 900_000),
    ("Lua/lua.mp4", 500_000),
]
RD_READY, RD_WAITING = "downloaded", "waiting_files_selection"

Answer = tuple[int, dict[str, str], Any]


class Debrid:
    """Estado das contas; ``accounts[serviço]`` é ``{id: torrent}``."""

    def __init__(self) -> None:
        self.origin = ""
        self.cached = {READY}
        self.files = {READY: FILES, MISSING: FILES}
        self.accounts: dict[str, dict[str, dict[str, Any]]] = {k: {} for k in KEYS}
        self.premium = True
        self.faults: dict[str, Any] = {}
        #: ``(serviço/rota, parâmetros)`` de cada pedido, sem a chave.
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.release = threading.Event()
        self._next = 100

    def routes(self, service: str = "") -> list[str]:
        return [path for path, _ in self.calls if path.startswith(service)]

    def add(self, service: str, info_hash: str, **extra: Any) -> str:
        self._next += 1
        self.accounts[service][str(self._next)] = {"hash": info_hash, **extra}
        return str(self._next)

    def link(self, name: str) -> str:
        return f"{self.origin}/cdn/{name}?assinatura=segredo-do-link"

    # -- serviços -------------------------------------------------------------

    def realdebrid(self, route: str, data: dict[str, Any]) -> Answer:
        account = self.accounts["realdebrid"]
        head, _, item = route.rpartition("/")
        if route == "user":
            left = 86_400 if self.premium else 0
            return 200, {}, {"premium": left, "expiration": "2032-06-06T04:42:42.000Z"}
        if route == "torrents":
            if not account:
                return 204, {}, None
            return 200, {}, [{"id": i, **self._rd(i)} for i in account]
        if route == "torrents/addMagnet":
            info_hash = data["magnet"].rsplit(":", 1)[1]
            return 201, {}, {"id": self.add("realdebrid", info_hash, status=RD_WAITING)}
        if route == "unrestrict/link":
            name = data["link"].rsplit("/", 1)[1]
            return 200, {}, {"download": self.link(name)}
        if item not in account:
            return 404, {}, {"error": "unknown_ressource", "error_code": 7}
        if head == "torrents/info":
            return 200, {}, self._rd(item)
        if head == "torrents/selectFiles":
            chosen = {int(part) for part in data["files"].split(",")}
            ready = account[item]["hash"] in self.cached
            account[item] |= {
                "selected": chosen,
                "status": RD_READY if ready else "downloading",
            }
            return 204, {}, None
        assert head == "torrents/delete"
        del account[item]
        return 204, {}, None

    def _rd(self, item: str) -> dict[str, Any]:
        torrent = self.accounts["realdebrid"][item]
        chosen = torrent.get("selected", set())
        files = [
            {"id": n, "path": f"/{path}", "bytes": size, "selected": int(n in chosen)}
            for n, (path, size) in enumerate(self.files[torrent["hash"]], 1)
        ]
        links = [
            f"https://hoster.example.test/d/{row['path'].rsplit('/', 1)[1]}"
            for row in files
            if row["selected"] and torrent["status"] == RD_READY
        ]
        return {
            "id": item,
            "hash": torrent["hash"],
            "status": torrent["status"],
            "files": files,
            "links": torrent.get("links", links),
        }

    def alldebrid(self, route: str, data: dict[str, Any]) -> Answer:
        account = self.accounts["alldebrid"]
        answer: dict[str, Any] = {}
        if route == "v4/user":
            answer = {
                "user": {"isPremium": self.premium, "premiumUntil": 1_970_000_000}
            }
        elif route == "v4.1/magnet/status":
            rows = [
                {
                    "id": int(i),
                    "hash": t["hash"],
                    "statusCode": 4 if t["hash"] in self.cached else 1,
                }
                for i, t in account.items()
            ]
            answer = {"magnets": rows}
        elif route == "v4/magnet/upload":
            info_hash = data["magnets[]"].rsplit(":", 1)[1]
            # O serviço devolve o mesmo id para um magnet que já está na conta.
            same = [i for i, t in account.items() if t["hash"] == info_hash]
            item = same[0] if same else self.add("alldebrid", info_hash)
            ready = info_hash in self.cached
            answer = {"magnets": [{"id": int(item), "hash": info_hash, "ready": ready}]}
        elif route == "v4/magnet/files":
            rows = [
                {"n": path.rsplit("/", 1)[1], "s": size, "l": f"https://ad.test/{path}"}
                for path, size in self.files[account[data["id[]"]]["hash"]]
            ]
            answer = {"magnets": [{"id": data["id[]"], "files": [_folder(rows)]}]}
        elif route == "v4/magnet/delete":
            del account[data["id"]]
        else:
            assert route == "v4/link/unlock"
            answer = {"link": self.link(data["link"].rsplit("/", 1)[1])}
        return 200, {}, {"status": "success", "data": answer}

    def premiumize(self, route: str, data: dict[str, Any]) -> Answer:
        answer: dict[str, Any]
        if route == "account/info":
            answer = {"premium_until": 1_970_000_000 if self.premium else None}
        elif route == "cache/check":
            items = data["items[]"]
            items = items if isinstance(items, list) else [items]
            answer = {"response": [i.rsplit(":", 1)[1] in self.cached for i in items]}
        else:
            assert route == "transfer/directdl"
            files = self.files[data["src"].rsplit(":", 1)[1]]
            answer = {
                "content": [
                    {"path": p, "size": s, "link": self.link(p.rsplit("/", 1)[1])}
                    for p, s in files
                ]
            }
        return 200, {}, {"status": "success", **answer}

    def torbox(self, route: str, data: dict[str, Any]) -> Answer:
        account = self.accounts["torbox"]
        answer: Any = None
        if route == "user/me":
            answer = {
                "plan": 2 if self.premium else 0,
                "premium_expires_at": "2032-06-06T04:42:42Z",
            }
        elif route == "torrents/checkcached":
            answer = [{"hash": h} for h in data["hashes"] if h in self.cached]
        elif route == "torrents/mylist":
            rows = [
                {
                    "id": int(i),
                    "hash": t["hash"],
                    "download_present": t["hash"] in self.cached,
                    "files": [
                        {"id": n, "name": path, "size": size}
                        for n, (path, size) in enumerate(self.files[t["hash"]])
                    ],
                }
                for i, t in account.items()
            ]
            answer = rows
            if "id" in data:
                answer = next(row for row in rows if str(row["id"]) == data["id"])
        elif route == "torrents/createtorrent":
            assert data["add_only_if_cached"] == "true"
            info_hash = data["magnet"].rsplit(":", 1)[1]
            if info_hash not in self.cached:
                return 404, {}, _torbox_error("DOWNLOAD_NOT_CACHED")
            answer = {"torrent_id": int(self.add("torbox", info_hash))}
        elif route == "torrents/requestdl":
            path, _ = self.files[account[data["torrent_id"]]["hash"]][
                int(data["file_id"])
            ]
            answer = self.link(path.rsplit("/", 1)[1])
        else:
            assert route == "torrents/controltorrent"
            assert data["operation"] == "delete"
            del account[str(data["torrent_id"])]
        return 200, {}, {"success": True, "error": None, "detail": "", "data": answer}

    def denied(self, service: str) -> Answer:
        """Chave errada, do jeito de cada serviço."""
        if service == "realdebrid":
            return 401, {}, {"error": "bad_token", "error_code": 8}
        if service == "alldebrid":
            error = {"code": "AUTH_BAD_APIKEY", "message": "The auth apikey is invalid"}
            return 200, {}, {"status": "error", "error": error}
        if service == "premiumize":
            return 200, {}, {"status": "error", "message": "Not logged in."}
        return 401, {}, _torbox_error("BAD_TOKEN")

    def fault(self, path: str) -> Answer | None:
        found = self.faults.get(path)
        if isinstance(found, list):
            return found.pop(0) if found else None
        return found


def _folder(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"n": "Lua", "e": rows}


def _torbox_error(code: str) -> dict[str, Any]:
    return {"success": False, "error": code, "detail": "texto", "data": None}


def _parameters(content_type: str, body: bytes, query: str) -> dict[str, Any]:
    fields = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(query).items()}
    if content_type.startswith("application/json"):
        return {**fields, **json.loads(body)}
    if content_type.startswith("multipart/form-data"):
        head = f"Content-Type: {content_type}\r\n\r\n".encode()
        for part in email.message_from_bytes(head + body).walk():
            name = part.get_param("name", header="content-disposition")
            if isinstance(name, str):
                fields[name] = part.get_payload()
        return fields
    form = parse_qs(body.decode())
    return {**fields, **{k: v[0] if len(v) == 1 else v for k, v in form.items()}}


@contextmanager
def debrid_server() -> Iterator[Debrid]:
    state = Debrid()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def _answer(self) -> None:
            parts = urlsplit(self.path)
            path = parts.path.strip("/")
            service, _, route = path.partition("/")
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            data = _parameters(
                self.headers.get("Content-Type") or "", body, parts.query
            )
            token = data.pop("token", None)
            state.calls.append((path, data))
            key = self.headers.get("Authorization", "").removeprefix("Bearer ")
            allowed = key == KEYS[service] and token in {None, key}
            answer = state.fault(path)
            if answer is None:
                handle = getattr(state, service)
                answer = handle(route, data) if allowed else state.denied(service)
            status, headers, payload = answer
            if status == 0:
                # Servidor mudo: só responde quando o teste termina.
                state.release.wait(10)
                return
            raw = payload if isinstance(payload, bytes) else json.dumps(payload)
            raw = raw if isinstance(raw, bytes) else raw.encode()
            with suppress(ConnectionError):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                if status != 204:
                    self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                if status != 204:
                    self.wfile.write(raw)

        do_GET = do_POST = do_DELETE = _answer

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = False
        state.origin = f"http://127.0.0.1:{server.server_port}"
        worker = threading.Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        try:
            yield state
        finally:
            state.release.set()
            server.shutdown()
            worker.join()


class FakeTime:
    """Relógio que só anda quando alguém dorme."""

    def __init__(self) -> None:
        self.now = time.monotonic()

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
