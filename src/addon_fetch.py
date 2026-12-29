"""Busca HTTP de addons com guarda de SSRF.

O Control Room busca URLs que o usuário digitou, então cada pedido passa por:

- só ``https``; ``http`` apenas para host que o dono liberou em
  ``STREAMWORKS_ADDON_ALLOWED_HOSTS`` (addon próprio na LAN);
- DNS resolvido uma vez e conferido: endereço privado, loopback, link-local,
  CGNAT/tailnet, multicast ou reservado é recusado, salvo host liberado. A
  conexão usa o endereço conferido, então uma segunda resposta de DNS não
  desvia o pedido (rebinding);
- redirecionamento seguido no máximo três vezes, e cada salto passa pelas
  mesmas checagens do primeiro (catálogos de addons oficiais redirecionam
  para um CDN em outro host);
- limite de tamanho e prazo total, não só por leitura.

A falha sai como :class:`AddonFetchError` com uma categoria curta. A URL nunca
entra na mensagem: URL de addon configurado costuma carregar token.
"""

from __future__ import annotations

import http.client
import io
import ipaddress
import os
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, BinaryIO, NamedTuple, cast
from urllib.parse import urljoin, urlsplit

USER_AGENT = "StreamWorks-addons/1"
MAX_REDIRECTS = 3
CONNECT_ATTEMPT_SECONDS = 3.0
_CHUNK = 64 * 1024
_MAX_AGE_RE = re.compile(r"(?:^|[,\s])max-age\s*=\s*(\d{1,9})", re.IGNORECASE)

#: Mensagens em pt-BR para cada categoria de falha (a UI mostra o texto).
ERROR_MESSAGES = {
    "blocked": "endereço do addon bloqueado (rede privada ou http sem permissão)",
    "timeout": "o addon não respondeu a tempo",
    "too_large": "a resposta do addon passou do limite de tamanho",
    "redirect": "o addon redirecionou vezes demais",
    "network": "não foi possível conectar ao addon",
    "invalid": "o addon respondeu algo que não é o esperado",
    "circuit": "addon em pausa depois de falhas seguidas",
    # Portal Stalker (ADD-09): quem fala com ele é ``addon_stalker``.
    "portal_refused": "o portal recusou este MAC ou a conta está bloqueada",
    "portal_invalid": "o portal respondeu algo que não é o esperado",
    "portal_short_token": "o portal usa um token de sessão com menos de 8 caracteres",
    # Servidores remotos (ADD-10): quem fala com eles é ``remote_servers``.
    "remote_auth": "o servidor recusou a credencial; entre de novo",
    "remote_invalid": "o endereço não respondeu como o servidor escolhido",
    "remote_moved": "o servidor redirecionou para outro endereço; use o endereço final",
    "remote_user": "informe o nome de um usuário do servidor para a chave de API",
    "remote_plex_unreachable": "nenhum endereço deste servidor Plex respondeu; na "
    "rede local, libere o IP dele em STREAMWORKS_ADDON_ALLOWED_HOSTS",
}

Resolver = Callable[[str, int], list[str]]


class AddonFetchError(Exception):
    """Falha de rede ou de política; ``category`` é segura para log e API.

    Em :func:`exchange`, ``sent`` diz se o pedido pode ter chegado ao servidor e
    ``status`` traz o HTTP quando a falha veio depois dele.
    """

    def __init__(self, category: str) -> None:
        super().__init__(category)
        self.category = category
        self.sent = False
        self.status = 0


def error_message(category: str) -> str:
    if category.startswith("http_"):
        return f"o addon respondeu HTTP {category[5:]}"
    return ERROR_MESSAGES.get(category, ERROR_MESSAGES["network"])


def allowed_hosts(raw: str | None = None) -> frozenset[str]:
    """Hosts que o dono liberou para ``http`` e para rede privada."""
    value = (
        os.environ.get("STREAMWORKS_ADDON_ALLOWED_HOSTS", "") if raw is None else raw
    )
    return frozenset(
        item.strip().lower() for item in re.split(r"[,\s]+", value) if item.strip()
    )


def _resolve(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


#: Resoluções de nome ao mesmo tempo. ``getaddrinfo`` não aceita prazo: a
#: thread que ficou para trás termina quando o sistema desiste, e até lá ocupa
#: uma destas vagas.
MAX_RESOLVING = 16
_RESOLVING = threading.BoundedSemaphore(MAX_RESOLVING)


def _resolve_within(
    resolver: Resolver, host: str, port: int, seconds: float
) -> list[str]:
    """``resolver`` com prazo: passou de ``seconds``, a espera acaba."""
    limit = time.monotonic() + seconds
    slots = _RESOLVING
    if seconds <= 0 or not slots.acquire(timeout=seconds):
        raise AddonFetchError("timeout")
    found: list[list[str]] = []
    failed: list[BaseException] = []
    done = threading.Event()

    def work() -> None:
        try:
            found.append(resolver(host, port))
        except BaseException as exc:  # vai para quem espera
            failed.append(exc)
        finally:
            slots.release()
            done.set()

    try:
        threading.Thread(target=work, name="addon-dns", daemon=True).start()
    except RuntimeError as exc:  # sem thread para abrir: a vaga volta
        slots.release()
        raise AddonFetchError("network") from exc
    if not done.wait(max(limit - time.monotonic(), 0)):
        raise AddonFetchError("timeout")
    if failed:
        raise failed[0]
    return found[0]


def _public_address(raw: str) -> bool:
    try:
        address = ipaddress.ip_address(raw.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


def checked_address(
    url: str,
    *,
    allowed: frozenset[str],
    resolver: Resolver = _resolve,
    allow_http: bool = False,
) -> tuple[str, int, list[str], bool]:
    """Confere a URL e devolve ``(host, porta, endereços, tls)`` para conectar.

    ``allow_http`` aceita ``http`` em host público (lista M3U do usuário, que
    quase sempre é ``http``); rede privada continua só para host liberado.
    """
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise AddonFetchError("blocked") from exc
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        raise AddonFetchError("blocked")
    trusted = host in allowed
    if parsed.scheme == "http" and not (trusted or allow_http):
        raise AddonFetchError("blocked")
    tls = parsed.scheme == "https"
    port = port or (443 if tls else 80)
    try:
        addresses = resolver(host, port)
    except OSError as exc:
        raise AddonFetchError("network") from exc
    except UnicodeError as exc:
        # Nome que o DNS não representa: parte vazia ou com mais de 63 letras.
        raise AddonFetchError("blocked") from exc
    if not addresses:
        raise AddonFetchError("network")
    if not trusted and not all(_public_address(address) for address in addresses):
        raise AddonFetchError("blocked")
    # IPv4 primeiro: em rede com IPv6 anunciado e lento, cada pedido levava
    # 1,2 s contra 0,2 s (notebook do dono, 2026-12-08). A ordem dentro de
    # cada família é a do resolvedor.
    ordered = sorted(addresses, key=lambda address: ":" in address)
    return host, port, ordered, tls


def stream_url_allowed(
    url: str,
    *,
    allowed: frozenset[str] | None = None,
    resolver: Resolver = _resolve,
) -> bool:
    """Um stream de addon pode passar pela sonda e pelo proxy do servidor?

    O player pede ao servidor para sondar e, às vezes, retransmitir o stream.
    Sem esta checagem um addon apontaria o servidor para a rede interna. Vale
    ``http`` (stream costuma ser), mas o host precisa ser público ou liberado.
    """
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        return False
    if host in (allowed_hosts() if allowed is None else allowed):
        return True
    try:
        addresses = resolver(host, port or (443 if parsed.scheme == "https" else 80))
    except OSError:
        return False
    return bool(addresses) and all(_public_address(address) for address in addresses)


def _connect_any(
    addresses: list[str], port: int, timeout: float | None
) -> socket.socket:
    """Conecta no primeiro endereço conferido que responder.

    Um host com IPv6 anunciado e sem rota (comum em rede doméstica) falhava
    no primeiro endereço mesmo tendo IPv4 bom.
    """
    failure: OSError = OSError("sem endereço para conectar")
    # Com mais de um endereço, nenhum pode gastar o prazo inteiro sozinho.
    deadline = None if timeout is None else time.monotonic() + timeout
    for address in addresses:
        # O prazo é do conjunto: três endereços mudos não somam três prazos.
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left <= 0:
            raise TimeoutError
        attempt = left
        if left is not None and len(addresses) > 1:
            attempt = min(left, CONNECT_ATTEMPT_SECONDS)
        try:
            connection = socket.create_connection((address, port), attempt)
        except OSError as exc:
            failure = exc
            continue
        if deadline is not None:
            connection.settimeout(max(deadline - time.monotonic(), 0.001))
        return connection
    raise failure


class _DeadlineReader(io.RawIOBase):
    """Leitura do socket em que cada espera vale só o que resta do prazo.

    O timeout do socket recomeça a cada byte: um servidor que manda um byte de
    vez em quando segurava a leitura muito além do prazo, no cabeçalho, no
    tamanho de cada bloco ou no corpo.
    """

    def __init__(
        self, sock: socket.socket, deadline: float, clock: Callable[[], float]
    ) -> None:
        self._sock = sock
        self._raw = sock.makefile("rb", buffering=0)
        self._deadline = deadline
        self._clock = clock

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int | None:
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            raise TimeoutError
        self._sock.settimeout(remaining)
        return cast(io.RawIOBase, self._raw).readinto(buffer)

    def close(self) -> None:
        self._raw.close()
        super().close()


class _DeadlineSocket:
    """O que ``HTTPResponse`` usa do socket: só ``makefile``."""

    def __init__(
        self, sock: socket.socket, deadline: float, clock: Callable[[], float]
    ) -> None:
        self._reader = _DeadlineReader(sock, deadline, clock)

    def makefile(self, _mode: str) -> io.BufferedReader:
        return io.BufferedReader(self._reader)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(
        self, host: str, port: int, addresses: list[str], timeout: float
    ) -> None:
        super().__init__(host, port, timeout=timeout)
        self._addresses = addresses

    def connect(self) -> None:
        self.sock = _connect_any(self._addresses, self.port, self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(
        self, host: str, port: int, addresses: list[str], timeout: float
    ) -> None:
        self._tls = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=self._tls)
        self._addresses = addresses

    def connect(self) -> None:  # pragma: no cover - TLS real; coberto pelo E2E
        raw = _connect_any(self._addresses, self.port, self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


def parse_max_age(cache_control: str | None) -> int | None:
    """``max-age`` em segundos; ``no-store``/``no-cache`` valem zero."""
    if not cache_control:
        return None
    lowered = cache_control.lower()
    if "no-store" in lowered or "no-cache" in lowered:
        return 0
    match = _MAX_AGE_RE.search(cache_control)
    return int(match.group(1)) if match else None


def _same_service(url: str, other: str) -> bool:
    """``other`` é o mesmo servidor de ``url``, sem perder o TLS?"""
    first, second = urlsplit(url), urlsplit(other)
    if first.hostname != second.hostname:
        return False
    return (first.scheme, first.port) == (second.scheme, second.port) or (
        first.scheme == "http"
        and second.scheme == "https"
        and first.port in {None, 80}
        and second.port in {None, 443}
    )


def _pinned_connection(
    host: str,
    port: int,
    addresses: list[str],
    tls: bool,
    *,
    deadline: float,
    clock: Callable[[], float],
) -> http.client.HTTPConnection:
    """Conexão no endereço já conferido, com a resposta lida dentro do prazo."""
    remaining = max(deadline - clock(), 0.001)
    connection: http.client.HTTPConnection = (
        _PinnedHTTPSConnection(host, port, addresses, remaining)
        if tls
        else _PinnedHTTPConnection(host, port, addresses, remaining)
    )
    connection.response_class = lambda sock, *args, **options: (  # type: ignore[assignment]
        http.client.HTTPResponse(
            cast(socket.socket, _DeadlineSocket(sock, deadline, clock)),
            *args,
            **options,
        )
    )
    return connection


def _get(
    url: str,
    sink: Callable[[bytes], object],
    *,
    limit: int,
    timeout: float,
    allowed: frozenset[str] | None,
    resolver: Resolver,
    clock: Callable[[], float],
    allow_http: bool,
    accept: str,
    headers: Mapping[str, str] | None = None,
) -> int | None:
    """``GET url`` entregando o corpo a ``sink``; devolve o ``max-age``.

    ``headers`` pode levar credencial (portal Stalker): só vai ao servidor de
    ``url``, e um redirecionamento para outro perde esses cabeçalhos.
    """
    hosts = allowed_hosts() if allowed is None else allowed
    deadline = clock() + timeout
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        host, port, addresses, tls = checked_address(
            current,
            allowed=hosts,
            resolver=lambda name, number: _resolve_within(
                resolver, name, number, deadline - clock()
            ),
            allow_http=allow_http,
        )
        remaining = deadline - clock()
        if remaining <= 0:
            raise AddonFetchError("timeout")
        parsed = urlsplit(current)
        target = parsed.path or "/"
        if parsed.query:
            target += f"?{parsed.query}"
        connection = _pinned_connection(
            host, port, addresses, tls, deadline=deadline, clock=clock
        )
        response: http.client.HTTPResponse | None = None
        try:
            connection.request(
                "GET",
                target,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": accept,
                    "Accept-Encoding": "identity",
                    **(headers or {}),
                },
            )
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                # O destino é conferido no próximo giro como qualquer URL:
                # https, DNS público e conexão no endereço conferido.
                try:
                    previous = current
                    current = urljoin(current, response.getheader("Location") or "")
                    if headers and not _same_service(previous, current):
                        headers = None
                except ValueError as exc:
                    # Location malformado pode falhar antes de checked_address.
                    raise AddonFetchError("blocked") from exc
                continue
            if response.status != 200:
                raise AddonFetchError(f"http_{response.status}")
            declared = response.getheader("Content-Length") or ""
            if declared.isdigit() and int(declared) > limit:
                raise AddonFetchError("too_large")
            total = 0
            # ``_DeadlineReader`` confere o prazo ao ler; aqui entra o tempo de
            # quem grava, inclusive o do último bloco.
            while True:
                chunk = response.read(min(_CHUNK, limit + 1 - total))
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise AddonFetchError("too_large")
                sink(chunk)
                if clock() > deadline:
                    raise AddonFetchError("timeout")
            return parse_max_age(response.getheader("Cache-Control"))
        except UnicodeError as exc:
            # ``Location`` com acento sem codificar: não cabe na linha do pedido.
            raise AddonFetchError("blocked") from exc
        except TimeoutError as exc:
            raise AddonFetchError("timeout") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise AddonFetchError("network") from exc
        finally:
            # Sem ``keep-alive`` o socket é da resposta: fechar só a conexão o
            # deixava aberto até o coletor passar, quando o corpo não foi lido.
            if response is not None:
                response.close()
            connection.close()
    raise AddonFetchError("redirect")


def fetch(
    url: str,
    *,
    limit: int,
    timeout: float,
    allowed: frozenset[str] | None = None,
    resolver: Resolver = _resolve,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[bytes, int | None]:
    """``GET url`` e devolve ``(corpo, max_age)`` dentro do prazo e do limite."""
    chunks: list[bytes] = []
    max_age = _get(
        url,
        chunks.append,
        limit=limit,
        timeout=timeout,
        allowed=allowed,
        resolver=resolver,
        clock=clock,
        allow_http=False,
        accept="application/json",
    )
    return b"".join(chunks), max_age


def download(
    url: str,
    target: BinaryIO,
    *,
    limit: int,
    timeout: float,
    allowed: frozenset[str] | None = None,
    resolver: Resolver = _resolve,
    clock: Callable[[], float] = time.monotonic,
    headers: Mapping[str, str] | None = None,
) -> None:
    """``GET url`` gravando em ``target``, sem guardar o corpo na memória.

    Para a lista M3U do usuário, que passa de 100 MB e quase sempre é
    ``http``: vale ``http`` em host público, com as mesmas checagens de DNS,
    redirecionamento, tamanho e prazo de :func:`fetch`. Um redirecionamento
    no meio não deixa lixo: só a resposta 200 escreve.
    """
    _get(
        url,
        target.write,
        limit=limit,
        timeout=timeout,
        allowed=allowed,
        resolver=resolver,
        clock=clock,
        allow_http=True,
        accept="*/*",
        headers=headers,
    )


class Reply(NamedTuple):
    """Resposta de uma API, com qualquer status; nomes de cabeçalho minúsculos."""

    status: int
    headers: dict[str, str]
    body: bytes


def exchange(
    method: str,
    url: str,
    *,
    limit: int,
    timeout: float,
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    allowed: frozenset[str] | None = None,
    resolver: Resolver = _resolve,
    clock: Callable[[], float] = time.monotonic,
) -> Reply:
    """Um pedido a uma API com credencial do usuário (debrid, ADD-07; Trakt e SIMKL, ADD-11).

    Mesma guarda de :func:`fetch` (https, DNS público, conexão no endereço
    conferido, tamanho e prazo total), com duas diferenças: o status de erro
    volta para quem chamou, que precisa do corpo e do ``Retry-After``, e
    nenhum redirecionamento é seguido, porque o pedido leva a chave.
    """
    deadline = clock() + timeout
    host, port, addresses, tls = checked_address(
        url,
        allowed=allowed_hosts() if allowed is None else allowed,
        resolver=lambda name, number: _resolve_within(
            resolver, name, number, deadline - clock()
        ),
    )
    connection = _pinned_connection(
        host, port, addresses, tls, deadline=deadline, clock=clock
    )
    parsed = urlsplit(url)
    target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    response: http.client.HTTPResponse | None = None
    sent = False

    def failure(category: str) -> AddonFetchError:
        error = AddonFetchError(category)
        error.sent = sent
        error.status = response.status if response is not None else 0
        return error

    try:
        # Separado do pedido: conexão recusada é certeza de que nada chegou.
        connection.connect()
        sent = True
        connection.request(
            method,
            target,
            body=body,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                **(headers or {}),
            },
        )
        response = connection.getresponse()
        if response.status in {301, 302, 303, 307, 308}:
            raise failure("redirect")
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise failure("too_large")
        return Reply(
            response.status,
            {name.lower(): value for name, value in response.getheaders()},
            raw,
        )
    except TimeoutError as exc:
        raise failure("timeout") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise failure("network") from exc
    except ValueError:
        # Caractere proibido num cabeçalho: a mensagem do Python cita o valor,
        # que é a chave, então a causa não segue adiante.
        raise failure("invalid") from None
    finally:
        if response is not None:
            response.close()
        connection.close()
