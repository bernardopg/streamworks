"""Cliente HTTP assíncrono e validação barata, reutilizável pelo pipeline.

O módulo não executa subprocessos: protocolos não HTTP e o probe de reprodução
continuam a cargo do pipeline/ffmpeg. Em presença de SOCKS ele sinaliza fallback
para curl, pois ``aiohttp`` não implementa SOCKS sem uma dependência adicional.
"""

from __future__ import annotations

import asyncio
import contextlib
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
from collections.abc import Awaitable, Callable
import json
import os
from pathlib import Path
import random
import re
import sys
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Iterable
from urllib.parse import urljoin, urlsplit, urlunsplit

import aiohttp

import notice_slates


def _drop_orphan_dns_errors(
    loop: asyncio.AbstractEventLoop, context: dict[str, object]
) -> None:
    """Descarta o OSError de resolução órfão que o aiohttp joga no loop.

    Quando o timeout da requisição vence antes do DNS, o aiohttp mantém a
    resolução num future blindado; se ela falhar depois (SERVFAIL em rajada do
    DNS do Mullvad), o erro sem dono virava ~18 linhas de traceback por host no
    log do run. A falha já chegou à requisição como timeout/DNS e entra no
    retry transitório, então aqui não há nada a relatar.
    """
    if isinstance(context.get("exception"), OSError) and "shielded future" in str(
        context.get("message", "")
    ):
        return
    loop.default_exception_handler(context)


def build_dns_resolver() -> "aiohttp.abc.AbstractResolver | None":
    """Resolvedor assíncrono opcional; ``None`` mantém o padrão do aiohttp.

    Sem ``aiodns`` o aiohttp usa ``ThreadedResolver``, que roda ``getaddrinfo``
    bloqueante num thread pool. Com ``IPTV_WORKERS`` alto isso produz dezenas de
    resoluções bloqueantes simultâneas e foi um dos fatores que saturaram o DNS
    do host em 2026-09-04 (ver ``deploy/docker/unbound.conf``).

    A função é deliberadamente fail-soft: ``aiodns`` só existe na imagem Docker
    (``deploy/docker/requirements-docker.txt``), nunca no Python portátil dos
    pacotes desktop. Fora do container ela devolve ``None`` e o comportamento
    permanece exatamente o de antes.

    ``IPTV_DNS_NAMESERVERS`` aceita três formas:

    ``""`` / ausente
        Devolve ``None``. Comportamento histórico, usado fora do Docker.
    ``"auto"``
        Usa ``aiodns`` lendo o ``/etc/resolv.conf`` do container. É o valor do
        ``deploy/docker/.env``: preserva a resolução de nomes de serviço do
        compose (``tor``, ``control-room``, ...), que é respondida por
        127.0.0.11, enquanto os nomes externos seguem para o Unbound, porque
        ``compose.yml`` já aponta o *upstream* do 127.0.0.11 para ele.
    lista de IPs separados por vírgula
        Fixa os nameservers. Evite dentro do compose: apontar direto para o
        Unbound faria os nomes de serviço pararem de resolver.
    """
    raw = os.environ.get("IPTV_DNS_NAMESERVERS", "").strip()
    if not raw:
        return None
    try:
        if raw.casefold() == "auto":
            return aiohttp.AsyncResolver()
        nameservers = [item for token in raw.split(",") if (item := token.strip())]
        if not nameservers:
            return None
        return aiohttp.AsyncResolver(nameservers=nameservers)
    except (RuntimeError, ImportError, OSError):
        # RuntimeError é o que o aiohttp levanta quando aiodns não está
        # instalado. Qualquer falha aqui é degradação, nunca interrupção.
        return None


class FailureKind(StrEnum):
    NONE = "none"
    TIMEOUT = "timeout"
    DNS = "dns"
    CONNECT = "connect"
    TLS = "tls"
    HTTP_4XX = "http_4xx"
    HTTP_5XX = "http_5xx"
    AUTH = "auth"
    CONTENT_INVALID = "content_invalid"
    PROBE_FAILED = "probe_failed"
    RATE_LIMITED = "rate_limited"
    SKIPPED_HOST = "skipped_host"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class StageResult:
    stage: str
    ok: bool
    duration_ms: float
    failure: FailureKind = FailureKind.NONE
    detail: str = ""
    status: int | None = None
    bytes_read: int = 0


@dataclass(frozen=True)
class HttpValidationResult:
    url: str
    ok: bool
    stages: tuple[StageResult, ...]
    failure: FailureKind = FailureKind.NONE
    detail: str = ""

    @property
    def latency_ms(self) -> float:
        return round(sum(stage.duration_ms for stage in self.stages), 2)

    @property
    def segment_only_failure(self) -> bool:
        """O manifesto respondeu e só o segmento sondado devolveu 4xx (AUD-05).

        É sinal fraco: a URL do segmento pode ter sido montada errada ou o
        token expirado entre os dois GETs. O probe ativo decide.
        """
        if self.ok or not self.stages:
            return False
        last = self.stages[-1]
        return (
            last.stage == "manifest_or_range"
            and not last.ok
            and last.status is not None
            and 400 <= last.status < 500
        )

    def compact_detail(self) -> str:
        stages = ",".join(
            f"{stage.stage}:{'ok' if stage.ok else stage.failure.value}"
            for stage in self.stages
        )
        return f"failure={self.failure.value}; stages={stages}; {self.detail}"[:500]


@dataclass(frozen=True)
class HttpDownloadJob:
    key: str
    url: str
    target: Path
    authorization: str | None = None
    max_bytes: int = 0


@dataclass(frozen=True)
class HttpDownloadResult:
    key: str
    ok: bool
    status: int | None
    bytes_written: int
    content_type: str
    failure: FailureKind = FailureKind.NONE
    detail: str = ""


@dataclass
class HostState:
    limit: int
    failures: int = 0
    successes: int = 0
    open_until: float = 0.0
    active: int = 0
    retries: int = 0
    # D3: meia-abertura. ``probing`` marca a sonda única em voo depois que o
    # cooldown expira; ``trips`` conta as aberturas para o backoff.
    probing: bool = False
    trips: int = 0
    probes: int = 0
    recoveries: int = 0
    retry_until: float = 0.0


class AdaptiveHostController:
    """Orçamento por host com circuit breaker determinístico e auditável."""

    def __init__(
        self,
        *,
        initial_limit: int = 8,
        max_limit: int = 16,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
        retry_budget_per_host: int = 2,
        max_cooldown_seconds: float = 600.0,
    ) -> None:
        self.initial_limit = max(1, initial_limit)
        self.max_limit = max(self.initial_limit, max_limit)
        self.failure_threshold = max(1, failure_threshold)
        self.cooldown_seconds = max(1.0, cooldown_seconds)
        self.max_cooldown_seconds = max(self.cooldown_seconds, max_cooldown_seconds)
        self.retry_budget_per_host = max(0, retry_budget_per_host)
        # Com True, quem chega durante a sonda de meia-abertura espera o
        # veredito em vez de sair como SKIPPED_HOST. As rodadas de reenfileiramento
        # do preflight ligam isto: sem esperar, a sonda de um host recuperado
        # fazia o lote inteiro ser pulado de novo.
        self.wait_for_probe = False
        self._states: dict[str, HostState] = {}
        self._condition = asyncio.Condition()

    async def acquire(self, host: str) -> HostState | None:
        async with self._condition:
            state = self._states.setdefault(host, HostState(self.initial_limit))
            while True:
                if state.open_until > time.monotonic():
                    return None
                if state.probing:
                    # D3: sonda em voo decide o host; os demais seguem pulados
                    # até o veredito, senão a rajada que abriu o circuito volta.
                    if not self.wait_for_probe:
                        return None
                    await self._condition.wait()
                    continue
                if state.trips:
                    # Cooldown venceu: libera exatamente uma requisição.
                    state.probing = True
                    state.probes += 1
                    state.active += 1
                    return state
                if state.active < state.limit:
                    break
                await self._condition.wait()
            state.active += 1
            return state

    async def release(self, state: HostState, failure: FailureKind) -> None:
        async with self._condition:
            state.active = max(0, state.active - 1)
            probing = state.probing
            state.probing = False
            host_down = failure in {
                FailureKind.TIMEOUT,
                FailureKind.CONNECT,
                FailureKind.DNS,
                FailureKind.RATE_LIMITED,
                FailureKind.HTTP_5XX,
            }
            if failure is FailureKind.NONE:
                state.successes += 1
                state.failures = max(0, state.failures - 1)
                if state.successes % 3 == 0 and state.limit < self.max_limit:
                    state.limit += 1
            elif host_down:
                state.failures += 1
                if failure is FailureKind.RATE_LIMITED:
                    state.limit = max(1, state.limit // 2)
                else:
                    state.limit = max(1, state.limit - 1)
                # Requisições que já estavam em voo quando o circuito abriu
                # terminam falhando em rajada. Sem o teste de ``open_until``
                # cada uma reabria o circuito e dobrava o cooldown: no VOD de
                # 2026-09-22 uma rajada de 24 timeouts virou 13 trips e 600 s
                # pulando um host com 74 mil sucessos.
                circuit_closed = state.open_until <= time.monotonic()
                if probing or (
                    circuit_closed and state.failures >= self.failure_threshold
                ):
                    # D3: cada reabertura falha alonga o cooldown, então um host
                    # morto custa uma sonda por janela em vez de uma por URL.
                    state.trips += 1
                    state.open_until = time.monotonic() + min(
                        self.max_cooldown_seconds,
                        self.cooldown_seconds * (2 ** (state.trips - 1)),
                    )
            if not host_down and state.trips:
                # O host respondeu — mesmo que esta URL seja inválida, o
                # circuito não tem mais motivo para continuar aberto.
                state.trips = 0
                state.open_until = 0.0
                state.failures = 0
                state.limit = max(state.limit, self.initial_limit)
                if probing:
                    state.recoveries += 1
            self._condition.notify_all()

    async def reserve_retry(self, state: HostState) -> bool:
        """Reserva tentativa idempotente; orçamento não cresce com a fila."""
        async with self._condition:
            if state.retries >= self.retry_budget_per_host:
                return False
            state.retries += 1
            return True

    def stats(self) -> dict[str, dict[str, int | float]]:
        now = time.monotonic()
        return {
            host: {
                "limit": state.limit,
                "successes": state.successes,
                "failures": state.failures,
                "active": state.active,
                "retries": state.retries,
                "circuit_open_for_ms": round(
                    max(0.0, state.open_until - now) * 1000, 2
                ),
                "circuit_trips": state.trips,
                "half_open_probes": state.probes,
                "circuit_recoveries": state.recoveries,
            }
            for host, state in sorted(self._states.items())
        }

    def retry_delay(self, host: str) -> float:
        state = self._states.get(host)
        return max(0.0, state.retry_until - time.monotonic()) if state else 0.0

    def host_successes(self, host: str) -> int:
        state = self._states.get(host)
        return state.successes if state else 0

    def seconds_until_closed(self, hosts: Iterable[str]) -> float:
        """Maior espera, em segundos, até o cooldown de *hosts* vencer."""
        now = time.monotonic()
        # Circuito já fechado tem open_until no passado (ou 0): espera zero.
        return max(
            (
                max(0.0, self._states[host].open_until - now)
                for host in hosts
                if host in self._states
            ),
            default=0.0,
        )

    def open_hosts(self) -> list[str]:
        """Hosts com circuito aberto AGORA (cooldown vigente).

        Usado para propagar trips do preflight ao breaker da fase ativa: host
        recuperado (cooldown vencido) não é propagado — volta ao ciclo normal
        e as sondas de meia-abertura da fase ativa continuam valendo.
        """
        now = time.monotonic()
        return sorted(
            host
            for host, state in self._states.items()
            if state.trips > 0 and state.open_until > now
        )


def socks_proxy_configured(environ: dict[str, str] | None = None) -> bool:
    env = environ or os.environ
    return any(
        (env.get(name, "").lower().startswith(("socks4", "socks5")))
        for name in (
            "ALL_PROXY",
            "all_proxy",
            "HTTP_PROXY",
            "http_proxy",
            "HTTPS_PROXY",
            "https_proxy",
        )
    )


def _failure_from_status(status: int) -> FailureKind:
    if status == 401 or status == 403:
        return FailureKind.AUTH
    if status == 429:
        return FailureKind.RATE_LIMITED
    if 400 <= status < 500:
        return FailureKind.HTTP_4XX
    if status >= 500:
        return FailureKind.HTTP_5XX
    return FailureKind.NONE


_HTML_CONTENT_TYPE = re.compile(r"(?:text/html|application/xhtml)", re.I)


def _failure_from_response(status: int, content_type: str, body: bytes) -> FailureKind:
    """Falha pelo status e pela recusa disfarçada de sucesso.

    Painéis Xtream acima do limite de conexões da conta respondem 200 com
    ``text/html`` e corpo vazio em vez de 429. No VOD de 2026-10-18, a 64
    conexões por host, isso marcou 577 mil URLs como "html response" definitivo;
    retestadas uma a uma, entregavam ``video/mp4``. Como limite de taxa, a URL
    fica inconclusiva e o AIMD do host reduz a concorrência.
    """
    failure = _failure_from_status(status)
    if (
        failure is FailureKind.NONE
        and not body.strip()
        and _HTML_CONTENT_TYPE.search(content_type)
    ):
        return FailureKind.RATE_LIMITED
    return failure


def _task_cancelled() -> bool:
    """A tarefa atual recebeu ``cancel()``, por exemplo pelo prazo do lote.

    Um ``CancelledError`` pode surgir sem isso, quando só um future interno (do
    resolvedor DNS) foi cancelado. Esse continua sendo falha de uma URL.
    """
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


def _failure_from_exception(exc: BaseException) -> FailureKind:
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return FailureKind.TIMEOUT
    if isinstance(exc, aiohttp.ClientConnectorCertificateError):
        return FailureKind.TLS
    if isinstance(exc, aiohttp.ClientConnectorDNSError):
        return FailureKind.DNS
    if isinstance(exc, aiohttp.ClientConnectorError):
        return FailureKind.CONNECT
    return FailureKind.UNKNOWN


# D7: tipos que nunca são stream. ``text/plain`` fica de fora de propósito —
# há servidor que entrega .m3u8 assim, e o corpo é quem decide nesse caso.
_NON_STREAM_CONTENT_TYPE = re.compile(
    r"^\s*(?:image/|font/|application/(?:pdf|zip|x-gzip|json|javascript)"
    r"|text/(?:css|javascript))",
    re.IGNORECASE,
)


def _is_hls(url: str, content_type: str, body: bytes) -> bool:
    return (
        ".m3u8" in urlsplit(url).path.lower()
        or "mpegurl" in content_type.lower()
        or body.lstrip().startswith(b"#EXTM3U")
    )


# URL final de cada GET da tarefa atual (depois dos redirects). ContextVar e
# não retorno: a assinatura de ``get_limited`` é usada por retries e testes, e
# cada validação roda na própria tarefa asyncio.
_REQUEST_STATE: ContextVar[HostState | None] = ContextVar(
    "http_request_state", default=None
)
_RESPONSE_URL: ContextVar[str] = ContextVar("streamworks_http_response_url", default="")
_MAX_REFERENCE_URL = 8192


def resolve_hls_reference(base_url: str, ref: str) -> str:
    """Resolve a playlist filha ou o segmento como um player (AUD-05).

    ``base_url`` é a URL final do manifesto, depois dos redirects: até
    2026-12-11 a base era a URL pedida, e a filha relativa saía no caminho
    errado (``segment_http=404`` em 2.599 URLs do daily 48dc5477). Uma
    referência relativa sem query herda a query do manifesto, onde ficam os
    tokens. O resultado nunca passa de 8 KB: sem a query, se precisar.
    """
    target = urljoin(base_url, ref)
    parsed_ref = urlsplit(ref)
    base_query = urlsplit(base_url).query
    if parsed_ref.scheme or parsed_ref.netloc or parsed_ref.query or not base_query:
        return target
    parts = urlsplit(target)
    with_token = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, base_query, parts.fragment)
    )
    return with_token if len(with_token) <= _MAX_REFERENCE_URL else target


def _manifest_probe_reference(body: bytes, *, truncated: bool = False) -> str | None:
    """Escolhe uma referência representativa sem sondar segmento live expirado.

    Em master playlists, as referências são variantes e a primeira preserva a
    preferência declarada pelo servidor. Em media playlists, as referências
    são segmentos em ordem cronológica; sondar o último reduz falsos 404 quando
    a CDN remove o início da janela entre o GET do manifesto e o segundo GET.
    """
    text = body.decode("utf-8", errors="replace")
    lines = text.splitlines()
    # ``get_limited`` pode parar exatamente no teto de bytes. A última linha
    # então pode ser só metade de uma URI e sondá-la cria um falso 404.
    if truncated and body and not body.endswith((b"\n", b"\r")) and lines:
        lines.pop()
    references = [
        line for raw in lines if (line := raw.strip()) and not line.startswith("#")
    ]
    if not references:
        return None
    if "#EXT-X-STREAM-INF" in text.upper():
        return references[0]
    return references[-1]


def _content_rejection(body: bytes) -> str:
    """Motivo para recusar um corpo que respondeu bem mas não é o canal.

    Vale para a playlist HLS, para a filha do master e para o vídeo.
    """
    if not body.lstrip().startswith(b"#EXTM3U"):
        slate = notice_slates.slate_in_video(body)
        return f"{notice_slates.DETAIL_PREFIX}{slate}" if slate else ""
    text = body.decode("utf-8", errors="replace")
    if slate := notice_slates.slate_in_playlist(text):
        return f"{notice_slates.DETAIL_PREFIX}{slate}"
    # Só com o fim declarado: sem ele a leitura pode ter parado no cabeçalho.
    if "#EXT-X-ENDLIST" in text and _manifest_probe_reference(body) is None:
        return "empty_hls_playlist"
    return ""


def _keepalive_seconds() -> float:
    """Quanto uma conexão ociosa fica no pool do aiohttp (padrão 2 s).

    O ``limit`` do ``TCPConnector`` conta só conexões em uso: as ociosas em
    keep-alive (15 s no padrão do aiohttp) ficam fora da conta. No preflight,
    que passa por centenas de hosts em poucos segundos, cada host deixava
    sockets ociosos abertos, e com teto de 48 o homelab chegou a 611 conexões
    TCP estabelecidas (2026-12-01), cada uma uma entrada na NAT do roteador.
    Dois segundos ainda reaproveitam a conexão numa rajada ao mesmo host.
    """
    try:
        value = float(os.environ.get("IPTV_HTTP_KEEPALIVE_SECONDS", "") or 2.0)
    except ValueError:
        return 2.0
    return max(0.0, value)


def _retry_delay(value: str) -> float:
    """Retry-After admite segundos inteiros ou data HTTP absoluta."""
    try:
        if value.isascii() and value.isdecimal():
            return float(value)
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, OSError):
        return 0.0


class AsyncHttpClient:
    """Uma ``ClientSession`` por execução com limites explícitos e ``trust_env``."""

    def __init__(
        self,
        *,
        timeout_seconds: float,
        user_agent: str,
        max_connections: int = 64,
        max_per_host: int = 8,
        max_bytes: int = 32_768,
        retries: int = 1,
        streaming: bool = False,
    ) -> None:
        self.streaming = streaming
        self.timeout_seconds = max(1.0, timeout_seconds)
        self.user_agent = user_agent
        self.max_connections = max(1, max_connections)
        self.max_per_host = max(1, max_per_host)
        self.max_bytes = max(1, max_bytes)
        self.retries = max(0, retries)
        self._session: aiohttp.ClientSession | None = None
        self._resolver: aiohttp.abc.AbstractResolver | None = None

    async def __aenter__(self) -> "AsyncHttpClient":
        # Quando ``resolver`` é ``None`` o aiohttp instancia o ``DefaultResolver``
        # e assume a posse dele; ao receber um resolver pronto ele *não* fecha,
        # então guardamos a referência para encerrar no ``__aexit__``.
        self._resolver = build_dns_resolver()
        loop = asyncio.get_running_loop()
        if loop.get_exception_handler() is None:
            # Fica no loop após o __aexit__: o future órfão pode falhar depois.
            loop.set_exception_handler(_drop_orphan_dns_errors)
        # Python 3.13 corrigiu no asyncio o vazamento que esta opção contornava;
        # mantê-la nessas versões só produz DeprecationWarning no aiohttp.
        keepalive = 0.0 if self.streaming else _keepalive_seconds()
        connector_options: dict[str, Any] = {
            "limit": self.max_connections,
            "limit_per_host": self.max_per_host,
            "ttl_dns_cache": 300,
            "resolver": self._resolver,
        }
        if keepalive > 0:
            connector_options["keepalive_timeout"] = keepalive
        else:
            # Zero desliga o reaproveitamento: cada resposta fecha o socket.
            connector_options["force_close"] = True
        if sys.version_info < (3, 13):  # pragma: no cover - Python 3.13+ only
            connector_options["enable_cleanup_closed"] = True
        connector = aiohttp.TCPConnector(**connector_options)
        timeout = aiohttp.ClientTimeout(
            total=self.timeout_seconds,
            connect=min(10.0, self.timeout_seconds),
            sock_read=self.timeout_seconds,
        )
        self._session = aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            trust_env=True,
            headers={"User-Agent": self.user_agent},
        )
        return self

    async def __aexit__(self, *_args: object) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
        if self._resolver is not None:
            await self._resolver.close()
            self._resolver = None

    async def get_limited(
        self, url: str, *, headers: dict[str, str] | None = None
    ) -> tuple[int, str, bytes, float]:
        if self._session is None:
            raise RuntimeError(
                "AsyncHttpClient must be used as an async context manager"
            )
        started = time.monotonic()
        request_headers = {"Range": f"bytes=0-{self.max_bytes - 1}"}
        request_headers.update(headers or {})
        async with self._session.get(
            url, headers=request_headers, allow_redirects=True
        ) as response:
            if self.streaming and response.status in {429, 503}:
                state = _REQUEST_STATE.get()
                if state is not None:
                    delay = _retry_delay(
                        response.headers.get("Retry-After", "").strip()
                    )
                    state.retry_until = max(state.retry_until, time.monotonic() + delay)
            body = await response.content.read(self.max_bytes)
            if body.lstrip().startswith(b"#EXTM3U"):
                body = await self._fill_playlist(response, body)
            elif notice_slates.is_mpeg_ts(body):
                body = await self._fill(response, body, notice_slates.HEAD_BYTES)
            _RESPONSE_URL.set(str(response.url))
            return (
                response.status,
                response.headers.get("Content-Type", ""),
                body,
                round((time.monotonic() - started) * 1000, 2),
            )

    async def _fill_playlist(
        self, response: aiohttp.ClientResponse, body: bytes
    ) -> bytes:
        """Lê a playlist HLS até o fim, ou até o teto de bytes.

        Uma leitura devolve só o que já chegou. Parada no cabeçalho, a playlist
        passava sem conferir trecho nem placa; parada no meio de uma linha, o
        endereço cortado virava um falso HTTP 4xx. Se o prazo vencer antes do
        fim, a linha incompleta sai.
        """
        body = await self._fill(response, body, self.max_bytes)
        if len(body) < self.max_bytes and not response.content.at_eof():
            body = body[: body.rfind(b"\n") + 1] or body
        return body

    async def _fill(
        self, response: aiohttp.ClientResponse, body: bytes, size: int
    ) -> bytes:
        """Completa até ``size`` bytes quando a primeira leitura veio curta.

        No vídeo, só o bastante para reconhecer uma placa de aviso. Um fluxo
        lento não reprova por isso: vencido o prazo, vale o que já chegou.
        """
        try:
            async with asyncio.timeout(1.0):
                while len(body) < size:
                    chunk = await response.content.read(self.max_bytes - len(body))
                    if not chunk:
                        break
                    body += chunk
        except (TimeoutError, aiohttp.ClientError):
            pass
        return body

    async def get_with_retries(
        self,
        url: str,
        controller: AdaptiveHostController,
        state: HostState,
        *,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, str, bytes, float]:
        """Repete somente GET transitório, com jitter curto e orçamento do host."""
        for attempt in range(self.retries + 1):
            try:
                if self.streaming:
                    while (delay := state.retry_until - time.monotonic()) > 0:
                        await asyncio.sleep(delay)
                    _REQUEST_STATE.set(state)
                result = await self.get_limited(url, headers=headers)
            except BaseException as exc:
                failure = _failure_from_exception(exc)
                if (
                    failure
                    not in {FailureKind.TIMEOUT, FailureKind.DNS, FailureKind.CONNECT}
                    or attempt >= self.retries
                    or not await controller.reserve_retry(state)
                ):
                    raise
            else:
                failure = _failure_from_response(result[0], result[1], result[2])
                if (
                    failure not in {FailureKind.RATE_LIMITED, FailureKind.HTTP_5XX}
                    or attempt >= self.retries
                    or not await controller.reserve_retry(state)
                ):
                    return result
            # Jitter pequeno e limitado: evita rajadas sem tornar CI lento.
            await asyncio.sleep(0.04 * (2**attempt) + random.uniform(0, 0.02))
        # Defensivo: inalcançável pois attempt==retries força raise/return antes.
        raise RuntimeError("retry loop exhausted")  # pragma: no cover

    async def validate_url(
        self,
        url: str,
        controller: AdaptiveHostController,
        *,
        authorization: str | None = None,
        request_headers: dict[str, str] | None = None,
    ) -> HttpValidationResult:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").casefold()
        if parsed.scheme not in {"http", "https"}:
            return HttpValidationResult(
                url, False, (), FailureKind.UNKNOWN, "non-http protocol"
            )
        state = await controller.acquire(host)
        if state is None:
            stage = StageResult(
                "dns_connect", False, 0.0, FailureKind.SKIPPED_HOST, "circuit_open"
            )
            return HttpValidationResult(
                url, False, (stage,), FailureKind.SKIPPED_HOST, "host circuit open"
            )
        failure = FailureKind.UNKNOWN
        stages: list[StageResult] = []
        try:
            headers = dict(request_headers or {})
            if authorization:
                headers["Authorization"] = authorization
            try:
                _RESPONSE_URL.set("")
                status, content_type, body, elapsed = await self.get_with_retries(
                    url, controller, state, headers=headers
                )
                manifest_url = _RESPONSE_URL.get() or url
            except BaseException as exc:
                # O cancelamento precisa chegar ao dono do prazo do lote. Engolido
                # aqui, o worker seguia para a próxima URL e a chamada só voltava
                # depois da fila inteira. Fora do cancelamento, o modo legado
                # mantém a classificação anterior.
                if not isinstance(exc, Exception) and (
                    self.streaming or _task_cancelled()
                ):
                    raise
                failure = _failure_from_exception(exc)
                stages.append(
                    StageResult("dns_connect", False, 0.0, failure, type(exc).__name__)
                )
                return HttpValidationResult(
                    url, False, tuple(stages), failure, type(exc).__name__
                )
            failure = _failure_from_response(status, content_type, body)
            if failure is not FailureKind.NONE:
                stages.append(
                    StageResult(
                        "http_preflight",
                        False,
                        elapsed,
                        failure,
                        f"http={status}",
                        status,
                        len(body),
                    )
                )
                return HttpValidationResult(
                    url, False, tuple(stages), failure, f"http={status}"
                )
            if _HTML_CONTENT_TYPE.search(
                content_type
            ) or body.lstrip().lower().startswith((b"<!doctype html", b"<html")):
                failure = FailureKind.CONTENT_INVALID
                stages.append(
                    StageResult(
                        "http_preflight",
                        False,
                        elapsed,
                        failure,
                        "html_response",
                        status,
                        len(body),
                    )
                )
                return HttpValidationResult(
                    url, False, tuple(stages), failure, "html response"
                )
            if _NON_STREAM_CONTENT_TYPE.search(content_type):
                # D7: imagem, PDF, fonte e afins respondem 200 e passavam por
                # stream válido — o topo do ranking de QoS era um qr_paypal.png.
                failure = FailureKind.CONTENT_INVALID
                stages.append(
                    StageResult(
                        "http_preflight",
                        False,
                        elapsed,
                        failure,
                        "non_stream_content_type",
                        status,
                        len(body),
                    )
                )
                return HttpValidationResult(
                    url,
                    False,
                    tuple(stages),
                    failure,
                    f"non-stream content-type: {content_type.split(';')[0].strip()}",
                )
            stages.append(
                StageResult(
                    "http_preflight", True, elapsed, status=status, bytes_read=len(body)
                )
            )
            hls = _is_hls(url, content_type, body)

            def reject_content(
                reason: str, elapsed_ms: float, code: int, size: int
            ) -> HttpValidationResult:
                nonlocal failure
                failure = FailureKind.CONTENT_INVALID
                stages.append(
                    StageResult(
                        "manifest_or_range",
                        False,
                        elapsed_ms,
                        failure,
                        reason,
                        code,
                        size,
                    )
                )
                return HttpValidationResult(url, False, tuple(stages), failure, reason)

            if reason := _content_rejection(body):
                return reject_content(reason, 0.0, status, len(body))
            if hls:
                if not body.lstrip().startswith(b"#EXTM3U"):
                    failure = FailureKind.CONTENT_INVALID
                    stages.append(
                        StageResult(
                            "manifest_or_range",
                            False,
                            0.0,
                            failure,
                            "invalid_hls_manifest",
                            status,
                            len(body),
                        )
                    )
                    return HttpValidationResult(
                        url, False, tuple(stages), failure, "invalid HLS manifest"
                    )
                ref = _manifest_probe_reference(
                    body, truncated=len(body) >= self.max_bytes
                )
                if ref:
                    try:
                        (
                            segment_status,
                            _segment_type,
                            segment_body,
                            segment_elapsed,
                        ) = await self.get_with_retries(
                            resolve_hls_reference(manifest_url, ref),
                            controller,
                            state,
                            headers=headers,
                        )
                    except BaseException as exc:
                        if not isinstance(exc, Exception) and (
                            self.streaming or _task_cancelled()
                        ):
                            raise
                        failure = _failure_from_exception(exc)
                        stages.append(
                            StageResult(
                                "manifest_or_range",
                                False,
                                0.0,
                                failure,
                                type(exc).__name__,
                            )
                        )
                        return HttpValidationResult(
                            url, False, tuple(stages), failure, type(exc).__name__
                        )
                    failure = _failure_from_status(segment_status)
                    if failure is not FailureKind.NONE or not segment_body:
                        failure = (
                            failure
                            if failure is not FailureKind.NONE
                            else FailureKind.CONTENT_INVALID
                        )
                        stages.append(
                            StageResult(
                                "manifest_or_range",
                                False,
                                segment_elapsed,
                                failure,
                                f"segment_http={segment_status}",
                                segment_status,
                                len(segment_body),
                            )
                        )
                        return HttpValidationResult(
                            url,
                            False,
                            tuple(stages),
                            failure,
                            f"segment_http={segment_status}",
                        )
                    if reason := _content_rejection(segment_body):
                        return reject_content(
                            reason, segment_elapsed, segment_status, len(segment_body)
                        )
                    stages.append(
                        StageResult(
                            "manifest_or_range",
                            True,
                            segment_elapsed,
                            status=segment_status,
                            bytes_read=len(segment_body),
                        )
                    )
            else:
                stages.append(
                    StageResult(
                        "manifest_or_range",
                        True,
                        0.0,
                        status=status,
                        bytes_read=len(body),
                    )
                )
            failure = FailureKind.NONE
            media = "hls" if hls else "http"
            return HttpValidationResult(
                url, True, tuple(stages), detail=f"http={status}; media={media}"
            )
        finally:
            await controller.release(state, failure)

    async def download_url(
        self, job: HttpDownloadJob, controller: AdaptiveHostController
    ) -> HttpDownloadResult:
        """Baixa uma fonte GET com arquivo temporário e retries idempotentes."""
        if self._session is None:
            raise RuntimeError(
                "AsyncHttpClient must be used as an async context manager"
            )
        parsed = urlsplit(job.url)
        host = (parsed.hostname or "").casefold()
        if parsed.scheme not in {"http", "https"}:
            return HttpDownloadResult(
                job.key, False, None, 0, "", FailureKind.UNKNOWN, "non-http protocol"
            )
        state = await controller.acquire(host)
        if state is None:
            return HttpDownloadResult(
                job.key,
                False,
                None,
                0,
                "",
                FailureKind.SKIPPED_HOST,
                "host circuit open",
            )
        failure = FailureKind.UNKNOWN
        last_status: int | None = None
        last_content_type = ""
        detail = ""
        temporary = job.target.with_name(f".{job.target.name}.part")
        try:
            headers: dict[str, str] = {}
            if job.authorization:
                headers["Authorization"] = job.authorization
            if job.max_bytes > 0:
                headers["Range"] = f"bytes=0-{job.max_bytes - 1}"
            # A última tentativa sempre sai pelo ``break`` (``attempt >= retries``).
            attempt = 0
            written = 0
            validator = ""
            total: int | None = None
            original_url = ""
            initial_headers = headers
            while True:
                headers = initial_headers.copy()
                resume = bool(written and validator)
                if resume:
                    headers["Range"] = f"bytes={written}-"
                    headers["If-Range"] = validator
                    headers["Accept-Encoding"] = "identity"
                try:
                    async with self._session.get(
                        job.url, headers=headers, allow_redirects=True
                    ) as response:
                        last_status = response.status
                        last_content_type = response.headers.get("Content-Type", "")
                        failure = _failure_from_status(response.status)
                        detail = f"http={response.status}"
                        if failure is FailureKind.NONE:
                            job.target.parent.mkdir(parents=True, exist_ok=True)
                            # Retomar apenas o mesmo objeto sem compressão. Um
                            # 200 após If-Range é uma versão completa nova.
                            etag = response.headers.get("ETag", "")
                            encoding = response.headers.get(
                                "Content-Encoding", "identity"
                            ).casefold()
                            append = resume and response.status == 206
                            if append:
                                assert total is not None
                                if (
                                    str(response.url) != original_url
                                    or etag != validator
                                    or encoding != "identity"
                                    or response.headers.get("Content-Range")
                                    != f"bytes {written}-{total - 1}/{total}"
                                ):
                                    validator = ""
                                    raise aiohttp.ClientPayloadError(
                                        "intervalo incompatível"
                                    )
                            else:
                                written = 0
                                total = response.content_length
                                original_url = str(response.url)
                                validator = (
                                    etag
                                    if not job.max_bytes
                                    and response.status == 200
                                    and total
                                    and encoding == "identity"
                                    and re.fullmatch(r'"[^"]*"', etag)
                                    else ""
                                )
                            with temporary.open("ab" if append else "wb") as handle:
                                # Laço explícito em vez de ``async for``: o
                                # limite corta o último pedaço e o fim do corpo
                                # (``b""``) encerra a leitura sem estado extra.
                                while True:
                                    chunk = await response.content.read(64 * 1024)
                                    if not chunk:
                                        break
                                    if job.max_bytes:
                                        chunk = chunk[: job.max_bytes - written]
                                    handle.write(chunk)
                                    written += len(chunk)
                                    if job.max_bytes and written >= job.max_bytes:
                                        break
                            if append and written != total:
                                validator = ""
                                raise aiohttp.ClientPayloadError("intervalo incompleto")
                            temporary.replace(job.target)
                            failure = FailureKind.NONE
                            return HttpDownloadResult(
                                job.key,
                                True,
                                response.status,
                                written,
                                response.headers.get("Content-Type", ""),
                            )
                except (
                    aiohttp.ClientPayloadError,
                    aiohttp.ServerDisconnectedError,
                    ConnectionResetError,
                ) as exc:
                    failure = FailureKind.CONNECT
                    detail = type(exc).__name__
                except Exception as exc:
                    failure = _failure_from_exception(exc)
                    detail = type(exc).__name__
                if (
                    failure
                    not in {
                        FailureKind.TIMEOUT,
                        FailureKind.DNS,
                        FailureKind.CONNECT,
                        FailureKind.RATE_LIMITED,
                        FailureKind.HTTP_5XX,
                    }
                    or attempt >= self.retries
                    or not await controller.reserve_retry(state)
                ):
                    break
                await asyncio.sleep(0.04 * (2**attempt) + random.uniform(0, 0.02))
                attempt += 1
            return HttpDownloadResult(
                job.key,
                False,
                last_status,
                0,
                last_content_type,
                failure,
                detail or failure.value,
            )
        finally:
            temporary.unlink(missing_ok=True)
            await controller.release(state, failure)


_BATCH_SCOPE: ContextVar[dict | None] = ContextVar("http_batch_scope", default=None)


@contextlib.contextmanager
def http_batch_scope():
    """Reuse one event loop, connector and DNS cache across synchronous batches."""
    scope: dict = {}
    token = _BATCH_SCOPE.set(scope)
    try:
        yield
    finally:
        try:
            runner = scope.get("runner")
            if runner is not None:
                try:
                    if scope.get("client") is not None:
                        runner.run(scope["client"].__aexit__(None, None, None))
                finally:
                    runner.close()
        finally:
            _BATCH_SCOPE.reset(token)


@contextlib.asynccontextmanager
async def _batch_client(**kwargs):
    scope = _BATCH_SCOPE.get()
    if scope is None:
        async with AsyncHttpClient(**kwargs) as client:
            yield client
        return
    if scope.get("config") != kwargs:
        if scope.get("client") is not None:
            await scope.pop("client").__aexit__(None, None, None)
        client = AsyncHttpClient(**kwargs)
        await client.__aenter__()
        scope.update(client=client, config=kwargs)
    yield scope["client"]


async def validate_http_urls(
    urls: Iterable[tuple[str, str | None] | tuple[str, str | None, dict[str, str]]],
    *,
    timeout_seconds: float,
    user_agent: str,
    max_connections: int,
    max_per_host: int,
    max_bytes: int = 32_768,
    retries: int = 1,
    retry_budget_per_host: int = 2,
    failure_threshold: int = 12,
    controller: AdaptiveHostController | None = None,
    batch_deadline_seconds: float | None = None,
    on_live: Callable[[HttpValidationResult], Awaitable[None]] | None = None,
) -> tuple[dict[str, HttpValidationResult], dict[str, dict[str, int | float]]]:
    """Valida URLs HTTP em lote compartilhando sessão, DNS cache e conexões.

    Um ``controller`` externo pode ser reutilizado entre lotes do mesmo run:
    hosts que colapsaram no lote 1 entram nos lotes seguintes já em cooldown,
    sem reaprender o colapso a 4s por URL. Cooldowns são temporais, então um
    host recuperado volta a ser sondado normalmente (meia-abertura).
    """
    if controller is None:
        controller = AdaptiveHostController(
            initial_limit=max_per_host,
            max_limit=max_per_host,
            failure_threshold=failure_threshold,
            retry_budget_per_host=retry_budget_per_host,
        )
    async with _batch_client(
        timeout_seconds=timeout_seconds,
        user_agent=user_agent,
        max_connections=max_connections,
        max_per_host=max_per_host,
        max_bytes=max_bytes,
        retries=retries,
        streaming=on_live is not None,
    ) as client:
        pairs = list(urls)
        # Não criar uma Task por URL. Em listas reais isso pode significar dezenas
        # de milhares de corrotinas presas no conector/resolvedor ao mesmo tempo,
        # mesmo com ``TCPConnector.limit``. O pool limita tanto conexões quanto
        # tarefas vivas, reduzindo pressão de memória/DNS e evitando futures de
        # resolução órfãos durante falhas massivas de host.
        next_index = 0
        responses: list[HttpValidationResult] = []

        async def worker() -> None:
            nonlocal next_index
            while next_index < len(pairs):
                item = pairs[next_index]
                next_index += 1
                url, authorization = item[:2]
                request_headers = item[2] if len(item) > 2 else None
                validate_kwargs: dict[str, object] = {
                    "authorization": authorization,
                }
                if request_headers:
                    validate_kwargs["request_headers"] = request_headers
                result = await client.validate_url(
                    url,
                    controller,
                    **validate_kwargs,  # type: ignore[arg-type]
                )
                # Registra antes da espera: se o prazo vencer na fila, o
                # chamador ainda pode sondar a URL sem repetir o GET.
                responses.append(result)
                if on_live is not None and result.ok:
                    await on_live(result)

        workers = [
            asyncio.create_task(worker())
            for _ in range(min(max_connections, len(pairs)))
        ]
        if workers:
            deadline = None
            try:
                if batch_deadline_seconds is None:
                    await asyncio.gather(*workers)
                else:
                    async with asyncio.timeout(
                        max(0.001, batch_deadline_seconds)
                    ) as deadline:
                        await asyncio.gather(*workers)
            except TimeoutError:
                if on_live is not None and (deadline is None or not deadline.expired()):
                    raise
                # Resultados concluídos continuam úteis; o chamador encaminha
                # URLs ausentes à validação ativa sem bloquear o lote inteiro.
                pass
            finally:
                for task in workers:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
    return {result.url: result for result in responses}, controller.stats()


def run_http_validation_batch(
    **kwargs: object,
) -> tuple[dict[str, HttpValidationResult], dict[str, dict[str, int | float]]]:
    """Ponte síncrona deliberadamente única para a execução do pipeline."""
    scope = _BATCH_SCOPE.get()
    if scope is None:
        return asyncio.run(validate_http_urls(**kwargs))  # type: ignore[arg-type]
    if "runner" not in scope:
        scope["runner"] = asyncio.Runner()
    return scope["runner"].run(validate_http_urls(**kwargs))  # type: ignore[arg-type]


async def download_http_jobs(
    jobs: Iterable[HttpDownloadJob],
    *,
    timeout_seconds: float,
    user_agent: str,
    max_connections: int,
    max_per_host: int,
    retries: int = 1,
    retry_budget_per_host: int = 2,
) -> tuple[dict[str, HttpDownloadResult], dict[str, dict[str, int | float]]]:
    controller = AdaptiveHostController(
        initial_limit=max_per_host,
        max_limit=max_per_host,
        retry_budget_per_host=retry_budget_per_host,
    )
    async with AsyncHttpClient(
        timeout_seconds=timeout_seconds,
        user_agent=user_agent,
        max_connections=max_connections,
        max_per_host=max_per_host,
        retries=retries,
    ) as client:
        materialized = list(jobs)
        next_index = 0
        results: list[HttpDownloadResult] = []

        async def worker() -> None:
            nonlocal next_index
            while next_index < len(materialized):
                job = materialized[next_index]
                next_index += 1
                results.append(await client.download_url(job, controller))

        workers = [
            asyncio.create_task(worker())
            for _ in range(min(max_connections, len(materialized)))
        ]
        if workers:
            await asyncio.gather(*workers)
    return {result.key: result for result in results}, controller.stats()


def run_http_download_batch(
    **kwargs: object,
) -> tuple[dict[str, HttpDownloadResult], dict[str, dict[str, int | float]]]:
    return asyncio.run(download_http_jobs(**kwargs))  # type: ignore[arg-type]


def benchmark_http_validation(
    cases: Iterable[tuple[str, bool]],
    *,
    timeout_seconds: float = 3,
    user_agent: str = "StreamWorks-Benchmark",
    max_connections: int = 16,
    max_per_host: int = 4,
    output_path: Path | None = None,
) -> dict[str, object]:
    """Benchmark offline/reprodutível quando as URLs apontam para fixture local.

    Não fixa uma meta absoluta de tempo: o relatório identifica a máquina/CI
    chamadora e permite comparar antes/depois no mesmo ambiente.
    """
    materialized = list(cases)
    started = time.monotonic()
    results, hosts = run_http_validation_batch(
        urls=[(url, None) for url, _expected in materialized],
        timeout_seconds=timeout_seconds,
        user_agent=user_agent,
        max_connections=max_connections,
        max_per_host=max_per_host,
    )
    elapsed = max(0.000_001, time.monotonic() - started)
    latencies = sorted(result.latency_ms for result in results.values())
    false_positive = sum(
        1 for url, expected in materialized if results[url].ok and not expected
    )
    false_negative = sum(
        1 for url, expected in materialized if not results[url].ok and expected
    )
    p50 = latencies[len(latencies) // 2] if latencies else 0.0
    p95 = (
        latencies[min(len(latencies) - 1, int((len(latencies) - 1) * 0.95))]
        if latencies
        else 0.0
    )
    report: dict[str, object] = {
        "schema": "iptv-http-benchmark/v1",
        "cases": len(materialized),
        "elapsed_ms": round(elapsed * 1000, 2),
        "streams_per_second": round(len(materialized) / elapsed, 2),
        "latency_ms": {"p50": p50, "p95": p95},
        "classification": {
            "false_positive": false_positive,
            "false_negative": false_negative,
        },
        "hosts": hosts,
        "connection_limits": {"global": max_connections, "per_host": max_per_host},
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return report
