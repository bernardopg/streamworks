"""Busca HTTP de addons com guarda de SSRF.

O Control Room busca URLs que o usuário digitou, então cada pedido passa por:

- só ``https``; ``http`` apenas para host que o dono liberou em
  ``STREAMWORKS_ADDON_ALLOWED_HOSTS`` (addon próprio na LAN);
- DNS resolvido uma vez e conferido: endereço privado, loopback, link-local,
  CGNAT/tailnet, multicast ou reservado é recusado, salvo host liberado. A
  conexão usa o endereço conferido, então uma segunda resposta de DNS não
  desvia o pedido (rebinding);
- redirecionamento só para a mesma origem, no máximo três vezes;
- limite de tamanho e prazo total, não só por leitura.

A falha sai como :class:`AddonFetchError` com uma categoria curta. A URL nunca
entra na mensagem: URL de addon configurado costuma carregar token.
"""

from __future__ import annotations

import http.client
import ipaddress
import os
import re
import socket
import ssl
import time
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

USER_AGENT = "StreamWorks-addons/1"
MAX_REDIRECTS = 3
_CHUNK = 64 * 1024
_MAX_AGE_RE = re.compile(r"(?:^|[,\s])max-age\s*=\s*(\d{1,9})", re.IGNORECASE)

#: Mensagens em pt-BR para cada categoria de falha (a UI mostra o texto).
ERROR_MESSAGES = {
    "blocked": "endereço do addon bloqueado (rede privada ou http sem permissão)",
    "timeout": "o addon não respondeu a tempo",
    "too_large": "a resposta do addon passou do limite de tamanho",
    "redirect": "o addon redirecionou para outro endereço",
    "network": "não foi possível conectar ao addon",
    "invalid": "o addon respondeu algo que não é o esperado",
    "circuit": "addon em pausa depois de falhas seguidas",
}

Resolver = Callable[[str, int], list[str]]


class AddonFetchError(Exception):
    """Falha de rede ou de política; ``category`` é segura para log e API."""

    def __init__(self, category: str) -> None:
        super().__init__(category)
        self.category = category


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


def _public_address(raw: str) -> bool:
    try:
        address = ipaddress.ip_address(raw.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


def checked_address(
    url: str, *, allowed: frozenset[str], resolver: Resolver = _resolve
) -> tuple[str, int, str, bool]:
    """Confere a URL e devolve ``(host, porta, endereço, tls)`` para conectar."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise AddonFetchError("blocked") from exc
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        raise AddonFetchError("blocked")
    trusted = host in allowed
    if parsed.scheme == "http" and not trusted:
        raise AddonFetchError("blocked")
    tls = parsed.scheme == "https"
    port = port or (443 if tls else 80)
    try:
        addresses = resolver(host, port)
    except OSError as exc:
        raise AddonFetchError("network") from exc
    if not addresses:
        raise AddonFetchError("network")
    if not trusted and not all(_public_address(address) for address in addresses):
        raise AddonFetchError("blocked")
    return host, port, addresses[0], tls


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


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float) -> None:
        self._tls = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=self._tls)
        self._address = address

    def connect(self) -> None:  # pragma: no cover - TLS real; coberto pelo E2E
        raw = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urlsplit(url)
    return parsed.scheme, (parsed.hostname or "").lower(), parsed.port


def parse_max_age(cache_control: str | None) -> int | None:
    """``max-age`` em segundos; ``no-store``/``no-cache`` valem zero."""
    if not cache_control:
        return None
    lowered = cache_control.lower()
    if "no-store" in lowered or "no-cache" in lowered:
        return 0
    match = _MAX_AGE_RE.search(cache_control)
    return int(match.group(1)) if match else None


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
    hosts = allowed_hosts() if allowed is None else allowed
    deadline = clock() + timeout
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        host, port, address, tls = checked_address(
            current, allowed=hosts, resolver=resolver
        )
        remaining = deadline - clock()
        if remaining <= 0:
            raise AddonFetchError("timeout")
        parsed = urlsplit(current)
        target = parsed.path or "/"
        if parsed.query:
            target += f"?{parsed.query}"
        connection: http.client.HTTPConnection = (
            _PinnedHTTPSConnection(host, port, address, remaining)
            if tls
            else _PinnedHTTPConnection(host, port, address, remaining)
        )
        try:
            connection.request(
                "GET",
                target,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                },
            )
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = urljoin(current, response.getheader("Location") or "")
                if _origin(location) != _origin(current):
                    raise AddonFetchError("redirect")
                current = location
                continue
            if response.status != 200:
                raise AddonFetchError(f"http_{response.status}")
            declared = response.getheader("Content-Length") or ""
            if declared.isdigit() and int(declared) > limit:
                raise AddonFetchError("too_large")
            chunks: list[bytes] = []
            total = 0
            while True:
                if clock() > deadline:
                    raise AddonFetchError("timeout")
                chunk = response.read(min(_CHUNK, limit + 1 - total))
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise AddonFetchError("too_large")
                chunks.append(chunk)
            return b"".join(chunks), parse_max_age(response.getheader("Cache-Control"))
        except TimeoutError as exc:
            raise AddonFetchError("timeout") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise AddonFetchError("network") from exc
        finally:
            connection.close()
    raise AddonFetchError("redirect")
