"""HTTP dos servidores remotos do usuário (ADD-10).

``addon_fetch`` só faz ``GET`` e lê a resposta inteira. Um servidor de mídia
precisa de ``POST`` (login, progresso), de ``PROPFIND`` (WebDAV) e de repassar
um filme sem guardá-lo. As defesas são as mesmas, e o código delas também:
``https`` em host público, rede local e ``http`` só para host que o dono
liberou em ``STREAMWORKS_ADDON_ALLOWED_HOSTS``, DNS conferido uma vez com a
conexão presa ao endereço conferido, redirecionamento conferido a cada salto,
teto de tamanho e prazo total.

A credencial vai sempre em cabeçalho, nunca na URL, e só ao servidor do
usuário: um redirecionamento para outro servidor segue sem ela. A falha sai
como ``AddonFetchError``, com uma categoria que não leva URL nem credencial.
"""

from __future__ import annotations

import http.client
import io
import json
import socket
import time
from collections.abc import Callable, Mapping
from typing import Any, cast
from urllib.parse import urljoin, urlsplit

import addon_fetch
from addon_fetch import AddonFetchError

AUTH = "remote_auth"
INVALID = "remote_invalid"
JSON_LIMIT = 8 * 1024 * 1024
#: Do pedido até o cabeçalho da resposta de um fluxo; a conversão demora a sair.
OPEN_SECONDS = 30.0
#: Sem nenhum byte por este tempo, o fluxo acaba.
IDLE_SECONDS = 60.0
_REDIRECTS = {301, 302, 303, 307, 308}


class _Reader(addon_fetch._DeadlineReader):
    """Prazo total até ``idle`` ser definido; depois, prazo por leitura."""

    idle: float | None = None

    def readinto(self, buffer: Any) -> int | None:
        if self.idle is not None:
            self._deadline = self._clock() + self.idle
        return super().readinto(buffer)


class _Socket:
    """O que ``HTTPResponse`` usa do socket: só ``makefile``."""

    def __init__(self, reader: _Reader) -> None:
        self._reader = reader

    def makefile(self, _mode: str) -> io.BufferedReader:
        return io.BufferedReader(self._reader)


class Exchange:
    """Uma resposta aberta. Quem pede fecha (``with``)."""

    def __init__(
        self,
        connection: http.client.HTTPConnection,
        response: http.client.HTTPResponse,
        reader: _Reader,
        url: str,
    ) -> None:
        self._connection = connection
        self._response = response
        self._reader = reader
        #: Endereço que respondeu, depois dos redirecionamentos.
        self.url = url
        self.status = response.status

    def header(self, name: str) -> str:
        return self._response.getheader(name) or ""

    def keep_open(self) -> None:
        """Daqui em diante vale o prazo por leitura: é um fluxo."""
        self._reader.idle = IDLE_SECONDS

    def read(self, size: int) -> bytes:
        try:
            chunk = self._response.read(size)
        except TimeoutError as exc:
            raise AddonFetchError("timeout") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise AddonFetchError("network") from exc
        if not chunk and self._response.length:
            # ``http.client`` trata a conexão cortada no meio como fim do corpo.
            raise AddonFetchError("network")
        return chunk

    def body(self, limit: int) -> bytes:
        """O corpo inteiro, ou ``too_large``."""
        declared = self.header("Content-Length")
        if declared.isdigit() and int(declared) > limit:
            raise AddonFetchError("too_large")
        chunks: list[bytes] = []
        left = limit + 1
        while left > 0 and (chunk := self.read(min(64 * 1024, left))):
            chunks.append(chunk)
            left -= len(chunk)
        if left <= 0:
            raise AddonFetchError("too_large")
        return b"".join(chunks)

    def close(self) -> None:
        self._response.close()
        self._connection.close()

    def __enter__(self) -> Exchange:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _send(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    deadline: float,
    *,
    allowed: frozenset[str],
    resolver: addon_fetch.Resolver,
    clock: Callable[[], float],
) -> Exchange:
    host, port, addresses, tls = addon_fetch.checked_address(
        url,
        allowed=allowed,
        resolver=lambda name, number: addon_fetch._resolve_within(
            resolver, name, number, deadline - clock()
        ),
    )
    remaining = deadline - clock()
    if remaining <= 0:
        raise AddonFetchError("timeout")
    parsed = urlsplit(url)
    target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    pinned = (
        addon_fetch._PinnedHTTPSConnection if tls else addon_fetch._PinnedHTTPConnection
    )
    connection: http.client.HTTPConnection = pinned(host, port, addresses, remaining)
    readers: list[_Reader] = []

    def respond(
        sock: socket.socket, *args: Any, **options: Any
    ) -> http.client.HTTPResponse:
        readers.append(_Reader(sock, deadline, clock))
        return http.client.HTTPResponse(
            cast(socket.socket, _Socket(readers[-1])), *args, **options
        )

    connection.response_class = respond  # type: ignore[assignment]
    try:
        connection.request(
            method,
            target,
            body=body,
            headers={
                "User-Agent": addon_fetch.USER_AGENT,
                "Accept": "*/*",
                "Accept-Encoding": "identity",
                **headers,
            },
        )
        response = connection.getresponse()
    except UnicodeError as exc:
        # ``Location`` com acento sem codificar: não cabe na linha do pedido.
        connection.close()
        raise AddonFetchError("blocked") from exc
    except TimeoutError as exc:
        connection.close()
        raise AddonFetchError("timeout") from exc
    except (OSError, http.client.HTTPException) as exc:
        connection.close()
        raise AddonFetchError("network") from exc
    return Exchange(connection, response, readers[-1], url)


def _origin(url: str) -> tuple[str, str, int | None]:
    """``(esquema, host, porta)``; endereço malformado é recusado aqui."""
    try:
        parsed = urlsplit(url)
        default = {"http": 80, "https": 443}.get(parsed.scheme)
        return parsed.scheme, (parsed.hostname or "").lower(), parsed.port or default
    except ValueError as exc:
        raise AddonFetchError("blocked") from exc


class Client:
    """Pedidos a um servidor: a base do usuário e a credencial dele."""

    def __init__(
        self,
        base: str,
        headers: Mapping[str, str] | None = None,
        *,
        allowed: frozenset[str] | None = None,
        resolver: addon_fetch.Resolver = addon_fetch._resolve,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base = base.rstrip("/")
        self.headers = dict(headers or {})
        self._allowed = allowed
        self._resolver = resolver
        self.clock = clock

    def deadline(self, seconds: float) -> float:
        return self.clock() + seconds

    def exchange(
        self,
        method: str,
        path: str,
        deadline: float,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
    ) -> Exchange:
        """Uma resposta aberta de ``base + path``, com os saltos conferidos.

        Só leitura segue redirecionamento: repetir um login ou um progresso em
        outro endereço entregaria a senha a quem o usuário não digitou.

        A permissão de rede local é do endereço que o usuário conectou, não da
        lista inteira do dono: um salto para outra origem (esquema, host ou
        porta) só vale se for ``https`` em endereço público. Senão, um servidor
        comprometido alcançaria os vizinhos liberados para outros fins.
        """
        permitted = (
            addon_fetch.allowed_hosts() if self._allowed is None else self._allowed
        )
        sent = {**self.headers, **(headers or {})}
        url = self.base + path
        home = _origin(self.base)
        for _hop in range(addon_fetch.MAX_REDIRECTS + 1):
            answer = _send(
                method,
                url,
                sent,
                body,
                deadline,
                allowed=permitted if _origin(url) == home else frozenset(),
                resolver=self._resolver,
                clock=self.clock,
            )
            if answer.status not in _REDIRECTS:
                return answer
            location = answer.header("Location")
            answer.close()
            if method != "GET":
                raise AddonFetchError("remote_moved")
            try:
                following = urljoin(url, location)
                if not addon_fetch._same_service(url, following):
                    sent = {
                        name: value
                        for name, value in (headers or {}).items()
                        if name.lower() == "range"
                    }
            except ValueError as exc:
                raise AddonFetchError("blocked") from exc
            url = following
        raise AddonFetchError("redirect")

    def request(
        self,
        method: str,
        path: str,
        deadline: float,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        limit: int = JSON_LIMIT,
        accept: tuple[int, ...] = (200, 201, 204),
    ) -> bytes:
        """O corpo da resposta; status fora de ``accept`` vira ``AddonFetchError``."""
        with self.exchange(
            method, path, deadline, headers=headers, body=body
        ) as answer:
            if answer.status in accept:
                return answer.body(limit)
            raise AddonFetchError(category(answer.status))

    def json(
        self, method: str, path: str, deadline: float, payload: object = None
    ) -> Any:
        """Pedido com resposta JSON (e corpo JSON, se houver ``payload``)."""
        headers = {"Accept": "application/json"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        raw = self.request(method, path, deadline, headers=headers, body=body)
        try:
            return json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise AddonFetchError(INVALID) from exc


def category(status: int) -> str:
    """Categoria de falha de um status HTTP; credencial recusada tem a sua."""
    return AUTH if status in {401, 403} else f"http_{status}"
