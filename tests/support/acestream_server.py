"""Motor AceStream num servidor descartável (ADD-21).

Segue os exemplos da documentação do motor (sessão em JSON, lista HLS com
endereço completo, estado e parada), citada em ``docs/architecture/addons.md``.
Não fala com ninguém: os segmentos são bytes fixos.

``faults["<rota>"] = (status, cabeçalhos, corpo)`` troca uma resposta; as rotas
são ``version``, ``start``, ``playlist``, ``segment``, ``stat`` e ``stop``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

ACE_ID = "c" * 40
SEGMENT = b"\x47" + b"segmento-sintetico" * 20
Answer = tuple[int, dict[str, str], Any]


class Engine:
    def __init__(self) -> None:
        self.origin = ""
        self.peers = 4
        #: Listas vazias que o motor devolve antes do primeiro segmento.
        self.buffering = 0
        self.sessions: set[str] = set()
        self.stopped: list[str] = []
        #: ``(rota, consulta)`` de cada pedido.
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.faults: dict[str, Answer] = {}
        self.release = threading.Event()

    def routes(self) -> list[str]:
        return [route for route, _ in self.calls]

    def playlist(self) -> str:
        lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:4"]
        if self.buffering > 0:
            self.buffering -= 1
        else:
            lines += ["#EXTINF:4.0,", f"{self.origin}/ace/c/sessao/1.ts"]
            lines += ["#EXTINF:4.0,", "/ace/c/sessao/2.ts?parte=1"]
        return "\n".join(lines) + "\n"

    def answer(self, path: str, query: dict[str, str]) -> tuple[str, Answer]:
        ok: dict[str, Any] = {"error": None}
        if path == "/webui/api/service":
            assert query["method"] == "get_version"
            result = {"version": "3.2.3", "code": 3020300, "platform": "linux"}
            return "version", (200, {}, {**ok, "result": result})
        if path == "/ace/manifest.m3u8":
            assert query["format"] == "json"
            key = f"{query['content_id']}/{query['pid']}"
            self.sessions.add(query["pid"])
            response = {
                "playback_url": f"{self.origin}/ace/m/{key}.m3u8",
                "stat_url": f"{self.origin}/ace/stat/{key}",
                "command_url": f"{self.origin}/ace/cmd/{key}",
                "playback_session_id": query["pid"],
                "is_live": 1,
            }
            return "start", (200, {}, {**ok, "response": response})
        name = path.rsplit("/", 1)[1]
        if path.startswith("/ace/m/"):
            kind = {"Content-Type": "application/vnd.apple.mpegurl"}
            return "playlist", (200, kind, self.playlist().encode())
        if path.startswith("/ace/c/"):
            return "segment", (200, {"Content-Type": "video/mp2t"}, SEGMENT)
        if path.startswith("/ace/stat/"):
            response = {"status": "prebuf", "peers": self.peers}
            return "stat", (200, {}, {**ok, "response": response})
        assert path.startswith("/ace/cmd/") and query == {"method": "stop"}
        self.sessions.discard(name)
        self.stopped.append(name)
        return "stop", (200, {}, {**ok, "response": "ok"})


@contextmanager
def acestream_server() -> Iterator[Engine]:
    state = Engine()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(parts.query).items()}
            route, answer = state.answer(parts.path, query)
            state.calls.append((route, query))
            status, headers, payload = state.faults.get(route, answer)
            if status == 0:
                # Motor mudo: só responde quando o teste termina.
                state.release.wait(10)
                return
            raw = (
                payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            )
            with suppress(ConnectionError):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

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
