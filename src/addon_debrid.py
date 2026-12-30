"""Resolvedores debrid: ``infoHash`` vira link HTTPS da conta do usuário (ADD-07).

Quatro serviços atrás do mesmo contrato, :class:`Resolver`:

- ``available(hashes)`` diz o que o serviço entrega na hora: ``True``,
  ``False`` ou ``None`` (desconhecido). A Real-Debrid e a AllDebrid retiraram
  a consulta, então respondem sempre ``None``: disponibilidade não se inventa.
- ``resolve(hash, file_idx)`` devolve o link do arquivo ou :class:`DebridError`
  com um código estável. O que a chamada pôs na conta e não serviu sai de lá.

Decisões:

- **A chave não sai daqui.** Vem de ``secret_store`` e só entra no pedido ao
  serviço. Nenhuma mensagem de erro cita chave, URL ou texto do serviço.
- **Só o que já está pronto.** Título fora do cache não vira download na conta:
  o erro é ``not_cached``.
- **Nada apagado do usuário.** Antes de acrescentar, a conta é listada; só o
  que não estava lá é removido depois de uma falha ou de um cancelamento.
- **Limite de taxa próprio**, abaixo do que cada serviço publica, e pausa pelo
  ``Retry-After`` sem nova tentativa: na Real-Debrid até o pedido recusado conta.

Fontes de cada API e o que não foi conferido ao vivo:
``docs/architecture/addons.md``, "Resolvedores debrid (ADD-07)".
"""

from __future__ import annotations

import base64
import contextlib
import email.utils
import hashlib
import json
import os
import re
import secrets
import select
import socket
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http import HTTPStatus
from typing import Any, ClassVar, NamedTuple, Protocol
from urllib.parse import quote, urlencode, urlsplit

import addon_fetch

RESOLVE_PATH = "/api/addons/resolve"
TEST_PATH = "/api/addons/debrid/test"
POST_PATHS = (RESOLVE_PATH, TEST_PATH)
#: Só para teste: troca a origem dos quatro serviços por ``<origem>/<serviço>``.
#: O host precisa estar em ``STREAMWORKS_ADDON_ALLOWED_HOSTS``.
ENV_ORIGIN = "STREAMWORKS_DEBRID_TEST_ORIGIN"

REQUEST_SECONDS = 10.0
#: Prazo de um serviço e do pedido inteiro, que pode passar por mais de um.
RESOLVE_SECONDS = 25.0
TOTAL_SECONDS = 40.0
#: A ficha espera pouco: sem resposta, a disponibilidade fica desconhecida.
AVAILABLE_SECONDS = 4.0
#: A limpeza tem prazo próprio: ela roda quando o do pedido já acabou.
CLEANUP_SECONDS = 5.0
#: Quanto esperar o serviço trocar o estado de um torrent que ele já tem.
SETTLE_SECONDS = 5.0
POLL_SECONDS = 0.5
#: Intervalo que a AllDebrid pede entre consultas a um link em preparo.
DELAYED_POLL_SECONDS = 5.0
RESPONSE_BYTES = 8 * 1024 * 1024
CACHE_SECONDS = 300.0
CACHE_ENTRIES = 4096
BATCH = 100
#: Pausa quando o serviço recusa por excesso sem dizer por quanto tempo.
DEFAULT_PAUSE = 30.0
MAX_PAUSE = 3600.0
MAX_FILES = 10_000
LIST_LIMIT = 1000
_LOCKS = 16

_VIDEO_SUFFIXES = (
    *(".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".m2ts"),
    *(".mpg", ".mpeg", ".wmv", ".flv", ".3gp"),
)
_HEX_HASH_RE = re.compile(r"[0-9a-f]{40}")
_BASE32_HASH_RE = re.compile(r"[a-z2-7]{32}")

#: Código estável -> (status HTTP, mensagem). Nenhum é 401: para o aparelho,
#: 401 quer dizer que a credencial *dele* não vale.
ERRORS = {
    "not_configured": (409, "nenhuma conta debrid configurada"),
    "invalid_key": (409, "a chave foi recusada; troque-a em Configurações → Addons"),
    "expired": (402, "a conta está sem assinatura ativa"),
    "refused": (409, "o serviço bloqueou a conta ou o endereço deste servidor"),
    "rate_limited": (429, "limite de pedidos ou de uso atingido; tente mais tarde"),
    "not_cached": (404, "o título não está em cache; escolha outra fonte"),
    "no_video": (422, "a fonte não tem o vídeo pedido"),
    "unavailable": (502, "o serviço não respondeu como esperado; tente mais tarde"),
    "no_usenet": (409, "não aceita Usenet"),
    "cancelled": (408, "pedido cancelado"),
}
#: Com mais de um serviço, vale o erro que diz ao usuário o que fazer.
_PRIORITY = tuple(ERRORS)

Response = tuple[int, dict[str, Any]]
Transport = Callable[..., addon_fetch.Reply]


class DebridError(Exception):
    """Falha com código estável; o texto não leva chave, URL nem resposta."""

    def __init__(self, code: str, name: str = "", retry_after: float = 0.0) -> None:
        text = ERRORS[code][1]
        super().__init__(f"{name}: {text}" if name else text)
        self.code = code
        self.status = ERRORS[code][0]
        self.retry_after = max(0, round(retry_after))


class File(NamedTuple):
    """Arquivo do torrent, na ordem em que o serviço o lista."""

    id: Any
    path: str
    size: int


class Link(NamedTuple):
    url: str
    filename: str
    size: int


class Item(NamedTuple):
    """Torrent que está na conta do usuário."""

    id: str
    info_hash: str
    ready: bool


class Resolver(Protocol):
    def available(self, hashes: Sequence[str]) -> dict[str, bool | None]: ...

    def resolve(self, info_hash: str, file_idx: int | None) -> Link: ...

    #: ADD-21: Usenet. ``available_nzb`` recebe os :func:`nzb_key`.
    def available_nzb(self, keys: Sequence[str]) -> dict[str, bool | None]: ...

    def resolve_nzb(self, url: str) -> Link: ...


def nzb_key(url: str) -> str:
    """MD5 do endereço do NZB: é por ele que a TorBox identifica o arquivo."""
    return hashlib.md5(url.encode(), usedforsecurity=False).hexdigest()


def _never() -> bool:
    return False


class Budget:
    """Prazo total de uma chamada e o cancelamento de quem a pediu."""

    def __init__(
        self,
        seconds: float,
        *,
        name: str = "",
        cancelled: Callable[[], bool] = _never,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.name = name
        self.clock = clock
        self.cancelled = cancelled
        self._sleep = sleep
        self._deadline = clock() + seconds

    def left(self) -> float:
        """Segundos que restam; erro se acabaram ou se o pedido foi cancelado."""
        if self.cancelled():
            raise DebridError("cancelled")
        left = self._deadline - self.clock()
        if left <= 0:
            raise DebridError("unavailable", self.name)
        return left

    def pause(self, seconds: float) -> None:
        """Dorme em passos curtos, para o cancelamento não esperar."""
        until = self.clock() + seconds
        while (rest := until - self.clock()) > 0:
            self._sleep(min(rest, 0.25, self.left()))


class RateLimit:
    """Janelas deslizantes ``(pedidos, segundos)``; todas valem ao mesmo tempo."""

    def __init__(self, *windows: tuple[int, float]) -> None:
        self._windows = windows
        self._lock = threading.Lock()
        self._calls: deque[float] = deque(maxlen=max(count for count, _ in windows))
        self._paused_until = 0.0

    def pause(self, seconds: float, now: float) -> None:
        with self._lock:
            self._paused_until = max(self._paused_until, now + seconds)

    def acquire(self, budget: Budget) -> None:
        """Espera a vez; se ela não cabe no prazo, falha sem chamar o serviço."""
        while True:
            left = budget.left()
            now = budget.clock()
            with self._lock:
                wait = self._paused_until - now
                for count, seconds in self._windows:
                    if len(self._calls) >= count:
                        wait = max(wait, self._calls[-count] + seconds - now)
                if wait <= 0:
                    self._calls.append(now)
                    return
            if wait >= left:
                raise DebridError("rate_limited", budget.name, wait)
            budget.pause(wait)


class Availability:
    """Cache curto e limitado do que o serviço disse ter pronto."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, bool]] = OrderedDict()

    def get(self, info_hash: str) -> bool | None:
        with self._lock:
            expires, ready = self._entries.get(info_hash, (0.0, False))
            return ready if expires > self._clock() else None

    def put(self, info_hash: str, ready: bool) -> None:
        with self._lock:
            self._entries.pop(info_hash, None)
            self._entries[info_hash] = (self._clock() + CACHE_SECONDS, ready)
            while len(self._entries) > CACHE_ENTRIES:
                self._entries.popitem(last=False)


def normal_hash(value: object) -> str:
    """``infoHash`` em hexadecimal minúsculo (aceita base32); vazio se inválido."""
    text = value.strip().lower() if isinstance(value, str) else ""
    if _BASE32_HASH_RE.fullmatch(text):
        return base64.b32decode(text.upper()).hex()
    return text if _HEX_HASH_RE.fullmatch(text) else ""


def _base_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def _int(value: object) -> int:
    """Número que o serviço manda como inteiro, decimal ou texto; senão, zero."""
    try:
        return int(value)  # type: ignore[call-overload,no-any-return]
    except (TypeError, ValueError, OverflowError):
        return 0


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rows(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, dict)]


def _epoch(value: object) -> int:
    """Data ISO ou época em segundos; zero quando não há data."""
    if isinstance(value, str) and not value.isdigit():
        try:
            return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except (ValueError, OverflowError):
            return 0
    return _int(value)


def pick(files: Sequence[File], file_idx: int | None, filename: str = "") -> File:
    """Escolhe o vídeo: nome dado pelo addon, ``file_idx``, maior vídeo.

    O nome vem antes porque nem todo serviço lista na ordem do torrent, que é
    a do ``file_idx``; é a mesma regra do motor (``addon_torrent``). Índice que
    não aponta para um vídeo é sinal dessa diferença de ordem. Índice além do
    fim da lista é arquivo que não existe.
    """
    if not files:
        # Todo torrent tem arquivo: lista vazia é resposta quebrada.
        raise DebridError("unavailable")
    videos = [item for item in files if item.path.lower().endswith(_VIDEO_SUFFIXES)]
    if not videos or (file_idx is not None and file_idx >= len(files)):
        raise DebridError("no_video")
    indexed = files[file_idx] if file_idx is not None else None
    wanted = _base_name(filename).casefold()
    named = [item for item in videos if _base_name(item.path).casefold() == wanted]
    if named:
        return indexed if indexed in named else max(named, key=lambda item: item.size)  # type: ignore[return-value]
    if indexed in videos:
        return indexed  # type: ignore[return-value]
    return max(videos, key=lambda item: item.size)


def _retry_after(value: str) -> float:
    """``Retry-After`` em segundos ou data HTTP, dentro de um teto."""
    seconds = DEFAULT_PAUSE
    if value.strip().isdigit():
        seconds = float(value)
    elif value:
        with contextlib.suppress(ValueError, TypeError, OverflowError):
            seconds = email.utils.parsedate_to_datetime(value).timestamp() - time.time()
    return min(max(seconds, 1.0), MAX_PAUSE)


class DebridClient:
    """O que os quatro serviços têm em comum: pedido, limite, erro e limpeza."""

    service: ClassVar[str]
    name: ClassVar[str]
    secret: ClassVar[str]
    base: ClassVar[str]
    #: O serviço tem consulta de disponibilidade que não mexe na conta?
    cache_check: ClassVar[bool] = False
    #: O serviço documenta Usenet? E a consulta de cache de NZB?
    usenet: ClassVar[bool] = False
    nzb_check: ClassVar[bool] = False
    windows: ClassVar[tuple[tuple[int, float], ...]]
    #: Status com que o serviço pede para ir mais devagar.
    throttled: ClassVar[frozenset[int]] = frozenset({429})
    #: Código de erro do serviço -> código estável daqui.
    codes: ClassVar[Mapping[Any, str]] = {}

    def __init__(
        self,
        key: str,
        *,
        transport: Transport = addon_fetch.exchange,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        guard: Callable[[str], bool] = addon_fetch.stream_url_allowed,
    ) -> None:
        self.key = key
        origin = os.environ.get(ENV_ORIGIN, "").strip().rstrip("/")
        self.base_url = f"{origin}/{self.service}" if origin else self.base
        self._transport = transport
        self._clock = clock
        self._sleep = sleep
        self._guard = guard
        self._limit = RateLimit(*self.windows)
        self.known = Availability(clock)
        # O mesmo título pedido por dois aparelhos: o segundo espera e acha o
        # torrent já na conta, em vez de um apagar o que o outro toca.
        self._locks = [threading.Lock() for _ in range(_LOCKS)]
        self._orphans: OrderedDict[str, None] = OrderedDict()

    # -- contrato -------------------------------------------------------------

    def available(
        self, hashes: Sequence[str], budget: Budget | None = None
    ) -> dict[str, bool | None]:
        """O que está pronto; ``None`` é "não sei", nunca "não"."""
        check = self._check_cache if self.cache_check else None
        return self._available(hashes, budget, check)

    def available_nzb(
        self, keys: Sequence[str], budget: Budget | None = None
    ) -> dict[str, bool | None]:
        """O mesmo para NZB. Serviço sem Usenet responde "não", sem pedido."""
        if not self.usenet:
            return dict.fromkeys(keys, False)
        return self._available(
            keys, budget, self._check_nzb if self.nzb_check else None
        )

    def _available(
        self,
        hashes: Sequence[str],
        budget: Budget | None,
        check: Callable[[Budget, list[str]], dict[str, bool]] | None,
    ) -> dict[str, bool | None]:
        found = {item: self.known.get(item) for item in hashes}
        missing = [item for item, ready in found.items() if ready is None]
        if check is None or not missing:
            return found
        budget = budget or self.budget(AVAILABLE_SECONDS)
        for start in range(0, len(missing), BATCH):
            batch = missing[start : start + BATCH]
            for info_hash, ready in check(budget, batch).items():
                self.known.put(info_hash, ready)
                found[info_hash] = ready
        return found

    def resolve(
        self,
        info_hash: str,
        file_idx: int | None,
        *,
        filename: str = "",
        budget: Budget | None = None,
    ) -> Link:
        return self._exclusive(
            info_hash,
            budget or self.budget(RESOLVE_SECONDS),
            lambda left: self._resolve(left, info_hash, file_idx, filename),
            learn=self.cache_check,
        )

    def resolve_nzb(
        self, url: str, *, filename: str = "", budget: Budget | None = None
    ) -> Link:
        """Link do vídeo de um NZB; sem Usenet no serviço, falha sem pedido."""
        if not self.usenet:
            raise self._fail("no_usenet")
        return self._exclusive(
            nzb_key(url),
            budget or self.budget(RESOLVE_SECONDS),
            lambda left: self._resolve_nzb(left, url, filename),
            learn=self.nzb_check,
        )

    def _exclusive(
        self, key: str, budget: Budget, run: Callable[[Budget], Link], *, learn: bool
    ) -> Link:
        """Um pedido por título de cada vez, com a limpeza que ficou pendente."""
        lock = self._locks[int(key[:2], 16) % _LOCKS]
        while not lock.acquire(timeout=min(0.25, budget.left())):
            pass
        try:
            self._retry_orphans()
            return run(budget)
        except DebridError as exc:
            if exc.code == "not_cached" and learn:
                self.known.put(key, False)
            if exc.code == "refused":
                # "Permissão negada" também é o que uma conta vencida recebe.
                self.account(budget)
            if not exc.args[0].startswith(self.name):
                raise self._fail(exc.code) from None
            raise
        finally:
            lock.release()

    def account(self, budget: Budget | None = None) -> int:
        """Confere a chave e a assinatura; devolve o vencimento (época) ou zero."""
        active, expires = self._account(budget or self.budget(REQUEST_SECONDS))
        if not active:
            raise self._fail("expired")
        return expires

    def budget(self, seconds: float, cancelled: Callable[[], bool] = _never) -> Budget:
        return Budget(
            seconds,
            name=self.name,
            cancelled=cancelled,
            clock=self._clock,
            sleep=self._sleep,
        )

    # -- por serviço ------------------------------------------------------------

    def _check_cache(self, budget: Budget, hashes: list[str]) -> dict[str, bool]:
        raise NotImplementedError  # pragma: no cover - só com ``cache_check``

    def _resolve(
        self, budget: Budget, info_hash: str, file_idx: int | None, filename: str
    ) -> Link:
        raise NotImplementedError  # pragma: no cover - cada serviço define o seu

    def _check_nzb(self, budget: Budget, keys: list[str]) -> dict[str, bool]:
        raise NotImplementedError  # pragma: no cover - só com ``nzb_check``

    def _resolve_nzb(self, budget: Budget, url: str, filename: str) -> Link:
        raise NotImplementedError  # pragma: no cover - só com ``usenet``

    def _account(self, budget: Budget) -> tuple[bool, int]:
        raise NotImplementedError  # pragma: no cover - cada serviço define o seu

    def _items(self, budget: Budget) -> list[Item]:
        raise NotImplementedError  # pragma: no cover - só quem usa a conta

    def _remove(self, budget: Budget, item: str) -> None:
        raise NotImplementedError  # pragma: no cover - só quem usa a conta

    def _error_code(self, payload: Any) -> str:
        """Código estável do erro que veio no corpo; vazio se não há erro."""
        raise NotImplementedError  # pragma: no cover - cada serviço define o seu

    # -- pedido -----------------------------------------------------------------

    def _fail(self, code: str, retry_after: float = 0.0) -> DebridError:
        return DebridError(code, self.name, retry_after)

    def _call(
        self,
        budget: Budget,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        form: Mapping[str, Any] | None = None,
        data: tuple[str, bytes] | None = None,
    ) -> Any:
        """Pedido autenticado; devolve o JSON ou levanta o erro já traduzido."""
        self._limit.acquire(budget)
        headers = {"Authorization": f"Bearer {self.key}"}
        body = None
        if form is not None:
            data = (
                "application/x-www-form-urlencoded",
                urlencode(form, doseq=True).encode(),
            )
        if data is not None:
            headers["Content-Type"], body = data
        try:
            reply = self._transport(
                method,
                self.base_url + path + (f"?{urlencode(query)}" if query else ""),
                body=body,
                headers=headers,
                limit=RESPONSE_BYTES,
                timeout=min(REQUEST_SECONDS, budget.left()),
            )
        except addon_fetch.AddonFetchError:
            raise self._fail("unavailable") from None
        retry = reply.headers.get("retry-after", "")
        if reply.status in self.throttled or (reply.status == 503 and retry):
            seconds = _retry_after(retry)
            self._limit.pause(seconds, self._clock())
            raise self._fail("rate_limited", seconds)
        payload: Any = {}
        broken = False
        if reply.body.strip():
            try:
                payload = json.loads(reply.body)
            except (ValueError, RecursionError):
                broken = True
        code = "" if broken else self._error_code(payload)
        if not code and reply.status >= 400:
            code = {401: "invalid_key", 402: "expired", 403: "refused"}.get(
                reply.status, "unavailable"
            )
        if code or broken:
            raise self._fail(code or "unavailable")
        return payload

    def _playable(self, url: object) -> str:
        """Confere o link: HTTPS em host público e sem a chave da conta."""
        text = url if isinstance(url, str) and url.isprintable() else ""
        try:
            host = urlsplit(text).hostname or ""
        except ValueError:
            host = ""
        secure = text.startswith("https://") or host in addon_fetch.allowed_hosts()
        if not host or not secure or self.key in text or not self._guard(text):
            raise self._fail("unavailable")
        return text

    # -- o que esta chamada pôs na conta ------------------------------------------

    @contextlib.contextmanager
    def _adding(
        self,
        known: set[str],
        info_hash: str,
        listing: Callable[[Budget], list[Item]] | None = None,
    ) -> Iterator[Callable[[str], str]]:
        """Remove da conta, se o bloco falhar, o que não estava em ``known``.

        O bloco chama a função recebida com o id assim que o sabe. Se o pedido
        que acrescenta falha sem resposta, o torrent pode ter entrado mesmo
        assim: a conta é listada de novo para achá-lo.
        """
        added: list[str] = []

        def track(item: str) -> str:
            added.append(item)
            return item

        try:
            yield track
        except BaseException as exc:
            lost = isinstance(exc, DebridError) and exc.code == "unavailable"
            if not added and lost:
                with contextlib.suppress(DebridError):
                    added = [
                        item.id
                        for item in (listing or self._items)(
                            self.budget(CLEANUP_SECONDS)
                        )
                        if item.info_hash == info_hash
                    ]
            for item in added:
                if item not in known:
                    self._discard(item)
            raise

    def _discard(self, item: str) -> None:
        """Remove o torrent; se não der agora, fica para o próximo pedido."""
        try:
            self._remove(self.budget(CLEANUP_SECONDS), item)
        except DebridError:
            self._orphans[item] = None
            while len(self._orphans) > BATCH:
                self._orphans.popitem(last=False)

    def _retry_orphans(self) -> None:
        for item in list(self._orphans)[:5]:
            self._orphans.pop(item, None)
            self._discard(item)


def _magnet(info_hash: str) -> str:
    return f"magnet:?xt=urn:btih:{info_hash}"


class RealDebrid(DebridClient):
    """https://api.real-debrid.com/ (REST 1.0, 250 pedidos por minuto)."""

    service = "realdebrid"
    name = "Real-Debrid"
    secret = "REALDEBRID_API_KEY"
    base = "https://api.real-debrid.com/rest/1.0"
    windows = ((200, 60.0),)
    codes: ClassVar[Mapping[Any, str]] = {
        **dict.fromkeys((8, 10, 11, 12, 13, 15), "invalid_key"),
        **dict.fromkeys((9, 14, 22), "refused"),
        20: "expired",
        **dict.fromkeys((5, 18, 21, 23, 34, 36), "rate_limited"),
        # Arquivo removido, recusado ou grande demais: não há o que tocar.
        **dict.fromkeys((24, 28, 29, 30, 35), "not_cached"),
    }

    def _error_code(self, payload: Any) -> str:
        if not isinstance(payload, dict) or "error" not in payload:
            return ""
        return self.codes.get(payload.get("error_code"), "unavailable")

    def _account(self, budget: Budget) -> tuple[bool, int]:
        user = _dict(self._call(budget, "GET", "/user"))
        return _int(user.get("premium")) > 0, _epoch(user.get("expiration"))

    def _items(self, budget: Budget) -> list[Item]:
        listed = self._call(budget, "GET", "/torrents", query={"limit": LIST_LIMIT})
        return [
            Item(
                str(row.get("id") or ""),
                str(row.get("hash") or "").lower(),
                row.get("status") == "downloaded",
            )
            for row in _rows(listed)
        ]

    def _remove(self, budget: Budget, item: str) -> None:
        self._call(budget, "DELETE", f"/torrents/delete/{quote(item, safe='')}")

    def _info(self, budget: Budget, item: str) -> dict[str, Any]:
        return _dict(
            self._call(budget, "GET", f"/torrents/info/{quote(item, safe='')}")
        )

    def _wait(
        self, budget: Budget, item: str, wanted: str, passing: set[str]
    ) -> dict[str, Any]:
        """Espera o estado ``wanted``, só enquanto os de ``passing`` durarem."""
        until = budget.clock() + SETTLE_SECONDS
        while True:
            info = self._info(budget, item)
            status = info.get("status")
            if status in {wanted, "downloaded"}:
                return info
            if status not in passing or budget.clock() >= until:
                raise self._fail("not_cached")
            budget.pause(POLL_SECONDS)

    @staticmethod
    def _files(info: Mapping[str, Any]) -> list[tuple[File, bool]]:
        rows = sorted(_rows(info.get("files")), key=lambda row: _int(row.get("id")))
        return [
            (
                File(
                    _int(row.get("id")),
                    str(row.get("path") or ""),
                    _int(row.get("bytes")),
                ),
                row.get("selected") == 1,
            )
            for row in rows
        ]

    def _link(self, budget: Budget, info: Mapping[str, Any], chosen: File) -> Link:
        """Link do arquivo: ``links`` segue a ordem dos arquivos selecionados.

        Contagens diferentes querem dizer que o serviço empacotou a seleção
        num ``.rar``, que não toca.
        """
        selected = [item for item, marked in self._files(info) if marked]
        links = info.get("links")
        if (
            not isinstance(links, list)
            or chosen not in selected
            or len(links) != len(selected)
        ):
            raise self._fail("not_cached")
        found = _dict(
            self._call(
                budget,
                "POST",
                "/unrestrict/link",
                form={"link": str(links[selected.index(chosen)])},
            )
        )
        return Link(
            self._playable(found.get("download")), _base_name(chosen.path), chosen.size
        )

    def _resolve(
        self, budget: Budget, info_hash: str, file_idx: int | None, filename: str
    ) -> Link:
        items = self._items(budget)
        for item in items:
            if item.info_hash != info_hash or not item.ready:
                continue
            info = self._info(budget, item.id)
            chosen = pick([file for file, _ in self._files(info)], file_idx, filename)
            try:
                return self._link(budget, info, chosen)
            except DebridError as exc:
                # Na conta, mas com outra seleção de arquivos: pede de novo.
                if exc.code != "not_cached":
                    raise
        with self._adding({item.id for item in items}, info_hash) as track:
            answer = _dict(
                self._call(
                    budget,
                    "POST",
                    "/torrents/addMagnet",
                    form={"magnet": _magnet(info_hash)},
                )
            )
            added = str(answer.get("id") or "")
            if not added:
                raise self._fail("unavailable")
            track(added)
            info = self._wait(
                budget, added, "waiting_files_selection", {"magnet_conversion"}
            )
            chosen = pick([file for file, _ in self._files(info)], file_idx, filename)
            if info.get("status") != "downloaded":
                self._call(
                    budget,
                    "POST",
                    f"/torrents/selectFiles/{quote(added, safe='')}",
                    form={"files": chosen.id},
                )
                # Pronto passa por estes estados em instantes; "downloading" é
                # o serviço indo buscar no enxame.
                passing = {"waiting_files_selection", "queued"}
                passing |= {"compressing", "uploading"}
                info = self._wait(budget, added, "downloaded", passing)
            return self._link(budget, info, chosen)


class AllDebrid(DebridClient):
    """https://docs.alldebrid.com/ (v4 e v4.1, 12 por segundo e 600 por minuto)."""

    service = "alldebrid"
    name = "AllDebrid"
    secret = "ALLDEBRID_API_KEY"
    base = "https://api.alldebrid.com"
    windows = ((8, 1.0), (400, 60.0))
    throttled = frozenset({429, 503})
    codes: ClassVar[Mapping[Any, str]] = {
        "AUTH_MISSING_APIKEY": "invalid_key",
        "AUTH_BAD_APIKEY": "invalid_key",
        "AUTH_BLOCKED": "refused",
        "AUTH_USER_BANNED": "refused",
        "NO_SERVER": "refused",
        "MAGNET_NO_SERVER": "refused",
        "MUST_BE_PREMIUM": "expired",
        "MAGNET_MUST_BE_PREMIUM": "expired",
        "FREE_TRIAL_LIMIT_REACHED": "expired",
        "MAGNET_TOO_MANY": "rate_limited",
        "MAGNET_TOO_MANY_ACTIVE": "rate_limited",
        "LINK_HOST_LIMIT_REACHED": "rate_limited",
        "LINK_HOST_FULL": "rate_limited",
        "LINK_TOO_MANY_DOWNLOADS": "rate_limited",
        "MAGNET_INVALID_URI": "not_cached",
        "MAGNET_PROCESSING": "not_cached",
        "MAGNET_TOO_LARGE": "not_cached",
        "LINK_DOWN": "not_cached",
    }

    def _error_code(self, payload: Any) -> str:
        document = _dict(payload)
        if document.get("status") == "success":
            return ""
        code = _dict(document.get("error")).get("code")
        return self.codes.get(code, "unavailable") if _hashable(code) else "unavailable"

    def _data(
        self, budget: Budget, path: str, form: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        return _dict(
            _dict(self._call(budget, "POST", path, form=form or {})).get("data")
        )

    def _account(self, budget: Budget) -> tuple[bool, int]:
        user = _dict(self._data(budget, "/v4/user").get("user"))
        return user.get("isPremium") is True, _epoch(user.get("premiumUntil"))

    def _items(self, budget: Budget) -> list[Item]:
        rows = _rows(self._data(budget, "/v4.1/magnet/status").get("magnets"))
        return [
            Item(
                str(row.get("id") or ""),
                str(row.get("hash") or "").lower(),
                row.get("statusCode") == 4,
            )
            for row in rows
        ]

    def _remove(self, budget: Budget, item: str) -> None:
        self._data(budget, "/v4/magnet/delete", {"id": item})

    def _files(self, budget: Budget, item: str) -> list[File]:
        """Árvore ``n`` (nome), ``s`` (tamanho), ``l`` (link), ``e`` (pasta)."""
        magnets = _rows(
            self._data(budget, "/v4/magnet/files", {"id[]": item}).get("magnets")
        )
        tree = magnets[0].get("files") if magnets else None
        files: list[File] = []
        # Pilha, e não recursão: a profundidade vem da rede.
        stack = [("", row) for row in reversed(_rows(tree))]
        while stack and len(files) < MAX_FILES:
            folder, row = stack.pop()
            path = f"{folder}/{row.get('n') or ''}"
            if isinstance(row.get("e"), list):
                stack.extend((path, child) for child in reversed(_rows(row["e"])))
            else:
                files.append(File(str(row.get("l") or ""), path, _int(row.get("s"))))
        return files

    def _resolve(
        self, budget: Budget, info_hash: str, file_idx: int | None, filename: str
    ) -> Link:
        items = self._items(budget)
        with self._adding({item.id for item in items}, info_hash) as track:
            mine = [
                item.id for item in items if item.info_hash == info_hash and item.ready
            ]
            if not mine:
                rows = _rows(
                    self._data(
                        budget, "/v4/magnet/upload", {"magnets[]": _magnet(info_hash)}
                    ).get("magnets")
                )
                magnet = rows[0] if rows else {}
                if "error" in magnet:
                    # O envelope diz "success" mesmo com o magnet recusado.
                    raise self._fail(self._error_code({"error": magnet["error"]}))
                if not magnet.get("id"):
                    raise self._fail("unavailable")
                mine = [track(str(magnet["id"]))]
                if magnet.get("ready") is not True:
                    raise self._fail("not_cached")
            chosen = pick(self._files(budget, mine[0]), file_idx, filename)
            unlocked = self._data(budget, "/v4/link/unlock", {"link": chosen.id})
            while not unlocked.get("link") and unlocked.get("delayed"):
                # Link em preparo: 1 é "processando", 2 "pronto", 3 "erro".
                delayed = unlocked["delayed"]
                budget.pause(DELAYED_POLL_SECONDS)
                unlocked = self._data(budget, "/v4/link/delayed", {"id": delayed})
                if unlocked.get("status") == 1:
                    unlocked["delayed"] = delayed
            return Link(
                self._playable(unlocked.get("link")),
                _base_name(chosen.path),
                chosen.size,
            )


def _hashable(value: object) -> bool:
    return isinstance(value, str | int)


class Premiumize(DebridClient):
    """https://www.premiumize.me/api (limite não publicado: 60 por minuto).

    ``/transfer/directdl`` não guarda nada na conta, então não há o que limpar.
    NZB não passa por ela nem por ``/cache/check``: vira transferência, que é
    removida se não terminar logo (ADD-21).
    """

    service = "premiumize"
    name = "Premiumize"
    secret = "PREMIUMIZE_API_KEY"
    base = "https://www.premiumize.me/api"
    cache_check = True
    usenet = True
    windows = ((60, 60.0),)

    def __init__(self, key: str, **options: Any) -> None:
        super().__init__(key, **options)
        #: NZB -> transferência criada aqui: a lista do serviço não diz de que
        #: endereço cada uma veio.
        self._transfers: OrderedDict[str, str] = OrderedDict()

    def _error_code(self, payload: Any) -> str:
        """A API só manda texto: trecho conhecido vira código, o resto é falha."""
        document = _dict(payload)
        if document.get("status") == "success":
            return ""
        message = str(document.get("message") or "").lower()
        for text, code in (
            ("not logged in", "invalid_key"),
            ("not premium", "expired"),
            ("fair use", "rate_limited"),
            ("maximum of", "rate_limited"),
            ("not cached", "not_cached"),
        ):
            if text in message:
                return code
        return "unavailable"

    def _account(self, budget: Budget) -> tuple[bool, int]:
        expires = _epoch(
            _dict(self._call(budget, "GET", "/account/info")).get("premium_until")
        )
        return expires > time.time(), expires

    def _check_cache(self, budget: Budget, hashes: list[str]) -> dict[str, bool]:
        answer = _dict(
            self._call(
                budget,
                "POST",
                "/cache/check",
                form={"items[]": [_magnet(item) for item in hashes]},
            )
        ).get("response")
        if not isinstance(answer, list) or len(answer) != len(hashes):
            # A resposta é por posição: tamanho diferente não diz nada.
            return {}
        return {
            info_hash: ready
            for info_hash, ready in zip(hashes, answer, strict=True)
            if isinstance(ready, bool)
        }

    def _resolve(
        self, budget: Budget, info_hash: str, file_idx: int | None, filename: str
    ) -> Link:
        ready = self.available([info_hash], budget)[info_hash]
        if ready is not True:
            raise self._fail("unavailable" if ready is None else "not_cached")
        content = _dict(
            self._call(
                budget, "POST", "/transfer/directdl", form={"src": _magnet(info_hash)}
            )
        ).get("content")
        files = [
            File(row.get("link"), str(row.get("path") or ""), _int(row.get("size")))
            for row in _rows(content)[:MAX_FILES]
        ]
        chosen = pick(files, file_idx, filename)
        return Link(self._playable(chosen.id), _base_name(chosen.path), chosen.size)

    # -- Usenet (ADD-21) ----------------------------------------------------------

    def _remove(self, budget: Budget, item: str) -> None:
        kind, _, number = item.partition(":")
        self._call(budget, "POST", f"/{kind}/delete", form={"id": number})

    def _transfer_rows(self, budget: Budget) -> dict[str, dict[str, Any]]:
        answer = _dict(self._call(budget, "GET", "/transfer/list"))
        return {
            f"transfer:{row.get('id')}": row for row in _rows(answer.get("transfers"))
        }

    def _nzb_files(self, budget: Budget, row: Mapping[str, Any]) -> list[File]:
        """Arquivos da transferência: um só (``file_id``) ou uma pasta."""
        if row.get("file_id"):
            query = {"id": row["file_id"]}
            found = [_dict(self._call(budget, "GET", "/item/details", query=query))]
        else:
            query = {"id": str(row.get("folder_id") or "")}
            folder = _dict(self._call(budget, "GET", "/folder/list", query=query))
            if not query["id"] or folder.get("name") != row.get("name"):
                # Pasta de outro nome pode ser a do usuário, com outros vídeos.
                raise self._fail("unavailable")
            found = _rows(folder.get("content"))
        return [
            File(item.get("link"), str(item.get("name") or ""), _int(item.get("size")))
            for item in found[:MAX_FILES]
        ]

    def _resolve_nzb(self, budget: Budget, url: str, filename: str) -> Link:
        key = nzb_key(url)
        rows = self._transfer_rows(budget)
        # Resposta perdida ao criar não tem como ser achada depois: a lista não
        # traz o endereço, e remover por palpite apagaria algo do usuário.
        with self._adding(set(rows), key, lambda _budget: []) as track:
            item = self._transfers.get(key, "")
            if item not in rows:
                form = {"src": url}
                answer = self._call(budget, "POST", "/transfer/create", form=form)
                number = _dict(answer).get("id")
                if not number:
                    raise self._fail("unavailable")
                item = track(f"transfer:{number}")
                until = budget.clock() + SETTLE_SECONDS
                while True:
                    rows = self._transfer_rows(budget)
                    state = _dict(rows.get(item)).get("status")
                    if state in {"finished", "error"} or budget.clock() >= until:
                        break
                    budget.pause(POLL_SECONDS)
                if _dict(rows.get(item)).get("file_id"):
                    track(f"item:{rows[item]['file_id']}")
            row = _dict(rows.get(item))
            if row.get("status") != "finished":
                raise self._fail("not_cached")
            chosen = pick(self._nzb_files(budget, row), None, filename)
            link = self._playable(chosen.id)
        self._transfers[key] = item
        while len(self._transfers) > CACHE_ENTRIES:
            self._transfers.popitem(last=False)
        return Link(link, _base_name(chosen.path), chosen.size)


class TorBox(DebridClient):
    """https://api-docs.torbox.app/ (300 pedidos por minuto por rota)."""

    service = "torbox"
    name = "TorBox"
    secret = "TORBOX_API_KEY"
    base = "https://api.torbox.app/v1/api"
    cache_check = True
    usenet = True
    nzb_check = True
    windows = ((200, 60.0),)
    codes: ClassVar[Mapping[Any, str]] = {
        "NO_AUTH": "invalid_key",
        "BAD_TOKEN": "invalid_key",
        "AUTH_ERROR": "invalid_key",
        "PLAN_RESTRICTED_FEATURE": "expired",
        "RATE_LIMIT_EXCEEDED": "rate_limited",
        "ACTIVE_LIMIT": "rate_limited",
        "MONTHLY_LIMIT": "rate_limited",
        "COOLDOWN_LIMIT": "rate_limited",
        "DOWNLOAD_NOT_CACHED": "not_cached",
        "DOWNLOAD_TOO_LARGE": "not_cached",
        "BOZO_TORRENT": "not_cached",
    }

    def __init__(self, key: str, **options: Any) -> None:
        super().__init__(key, **options)
        # O serviço aceita 60 envios de NZB por hora.
        self._nzb_creates = RateLimit((50, 3600.0))

    def _error_code(self, payload: Any) -> str:
        document = _dict(payload)
        if document.get("success") is True:
            return ""
        code = document.get("error")
        return self.codes.get(code, "unavailable") if _hashable(code) else "unavailable"

    def _data(self, budget: Budget, method: str, path: str, **options: Any) -> Any:
        return _dict(self._call(budget, method, path, **options)).get("data")

    def _json(self, budget: Budget, path: str, body: Any, **options: Any) -> Any:
        data = ("application/json", json.dumps(body).encode())
        return self._data(budget, "POST", path, data=data, **options)

    def _account(self, budget: Budget) -> tuple[bool, int]:
        user = _dict(self._data(budget, "GET", "/user/me"))
        expires = _epoch(user.get("premium_expires_at"))
        active = _int(user.get("plan")) > 0 and (not expires or expires > time.time())
        return active, expires

    def _check_cache(self, budget: Budget, hashes: list[str]) -> dict[str, bool]:
        answer = self._json(
            budget,
            "/torrents/checkcached",
            {"hashes": hashes},
            query={"format": "list", "list_files": "false"},
        )
        if answer is not None and not isinstance(answer, list):
            return {}
        # A lista traz só o que está pronto.
        ready = {str(row.get("hash") or "").lower() for row in _rows(answer)}
        return {item: item in ready for item in hashes}

    def _list(self, budget: Budget, **query: Any) -> Any:
        return self._data(
            budget, "GET", "/torrents/mylist", query={"bypass_cache": "true", **query}
        )

    def _items(self, budget: Budget) -> list[Item]:
        return [
            Item(
                str(row.get("id") or ""),
                str(row.get("hash") or "").lower(),
                row.get("download_present") is True,
            )
            for row in _rows(self._list(budget, limit=LIST_LIMIT))
        ]

    def _remove(self, budget: Budget, item: str) -> None:
        kind, _, number = item.rpartition(":")
        path, name = "/torrents/controltorrent", "torrent_id"
        if kind == "usenet":
            path, name = "/usenet/controlusenetdownload", "usenet_id"
        self._json(budget, path, {name: _int(number), "operation": "delete"})

    def _files(self, budget: Budget, listing: Callable[[Budget], Any]) -> list[File]:
        """Arquivos do download; recém-criado, ele leva um instante para tê-los."""
        until = budget.clock() + SETTLE_SECONDS
        while True:
            rows = _rows(_dict(listing(budget)).get("files"))
            if rows or budget.clock() >= until:
                break
            budget.pause(POLL_SECONDS)
        return [
            File(_int(row.get("id")), str(row.get("name") or ""), _int(row.get("size")))
            for row in sorted(rows, key=lambda row: _int(row.get("id")))
        ]

    def _create(
        self, budget: Budget, path: str, fields: Mapping[str, str], name_of_id: str
    ) -> str:
        """Acrescenta só se estiver em cache: fora dele, nada é criado."""
        boundary = secrets.token_hex(16)
        fields = {**fields, "add_only_if_cached": "true"}
        body = "".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n"
            for name, value in fields.items()
        )
        found = _dict(
            self._data(
                budget,
                "POST",
                path,
                data=(
                    f"multipart/form-data; boundary={boundary}",
                    f"{body}--{boundary}--\r\n".encode(),
                ),
            )
        ).get(name_of_id)
        if not found:
            raise self._fail("unavailable")
        return str(found)

    def _resolve(
        self, budget: Budget, info_hash: str, file_idx: int | None, filename: str
    ) -> Link:
        items = self._items(budget)
        with self._adding({item.id for item in items}, info_hash) as track:
            mine = [
                item.id for item in items if item.info_hash == info_hash and item.ready
            ]
            fields = {"magnet": _magnet(info_hash), "allow_zip": "false"}
            path = "/torrents/createtorrent"
            item = (
                mine[0]
                if mine
                else track(self._create(budget, path, fields, "torrent_id"))
            )
            files = self._files(budget, lambda left: self._list(left, id=item))
            chosen = pick(files, file_idx, filename)
            url = self._data(
                budget,
                "GET",
                "/torrents/requestdl",
                # Esta rota lê a chave da consulta, não do cabeçalho.
                query={
                    "token": self.key,
                    "torrent_id": item,
                    "file_id": chosen.id,
                    "zip_link": "false",
                },
            )
            return Link(self._playable(url), _base_name(chosen.path), chosen.size)

    # -- Usenet (ADD-21) ----------------------------------------------------------

    def _check_nzb(self, budget: Budget, keys: list[str]) -> dict[str, bool]:
        query = {"hash": ",".join(keys), "format": "list"}
        answer = self._data(budget, "GET", "/usenet/checkcached", query=query)
        ready = {str(row.get("hash") or "").lower() for row in _rows(answer)}
        # Ausente continua "não sei": o serviço não diz se normaliza o endereço
        # antes do MD5, e um falso "não" esconderia uma fonte que toca.
        return {key: True for key in keys if key in ready}

    def _nzb_list(self, budget: Budget, **query: Any) -> Any:
        query = {"bypass_cache": "true", **query}
        return self._data(budget, "GET", "/usenet/mylist", query=query)

    def _nzb_items(self, budget: Budget, url: str) -> list[Item]:
        key = nzb_key(url)
        return [
            Item(
                f"usenet:{row.get('id')}",
                key if row.get("hash") == key or row.get("original_url") == url else "",
                row.get("download_present") is True,
            )
            for row in _rows(self._nzb_list(budget, limit=LIST_LIMIT))
        ]

    def _resolve_nzb(self, budget: Budget, url: str, filename: str) -> Link:
        key = nzb_key(url)
        items = self._nzb_items(budget, url)
        with self._adding(
            {item.id for item in items}, key, lambda left: self._nzb_items(left, url)
        ) as track:
            mine = [item.id for item in items if item.info_hash == key and item.ready]
            if mine:
                item = mine[0]
            else:
                self._nzb_creates.acquire(budget)
                path = "/usenet/createusenetdownload"
                created = self._create(budget, path, {"link": url}, "usenetdownload_id")
                item = track(f"usenet:{created}")
            number = item.partition(":")[2]
            files = self._files(budget, lambda left: self._nzb_list(left, id=number))
            chosen = pick(files, None, filename)
            query = {
                "token": self.key,
                "usenet_id": number,
                "file_id": chosen.id,
                "zip_link": "false",
            }
            found = self._data(budget, "GET", "/usenet/requestdl", query=query)
            return Link(self._playable(found), _base_name(chosen.path), chosen.size)


#: Ordem de desempate quando mais de um serviço pode entregar o título.
SERVICES: tuple[type[DebridClient], ...] = (RealDebrid, AllDebrid, Premiumize, TorBox)


class DebridDesk:
    """As contas do usuário: o que cada uma tem pronto e o link de um título."""

    def __init__(
        self,
        secret: Callable[[str], str],
        *,
        services: Sequence[type[DebridClient]] = SERVICES,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        guard: Callable[[str], bool] = addon_fetch.stream_url_allowed,
    ) -> None:
        self._secret = secret
        self._services = services
        self._clock = clock
        self._sleep = sleep
        self._guard = guard
        self._lock = threading.Lock()
        self._clients: dict[str, DebridClient] = {}

    def clients(self) -> list[DebridClient]:
        """Um cliente por chave definida; trocar a chave descarta o anterior."""
        found = []
        with self._lock:
            for kind in self._services:
                key = self._secret(kind.secret).strip()
                client = self._clients.get(kind.service)
                if not key:
                    self._clients.pop(kind.service, None)
                    continue
                if client is None or client.key != key:
                    client = kind(
                        key, clock=self._clock, sleep=self._sleep, guard=self._guard
                    )
                    self._clients[kind.service] = client
                found.append(client)
        return found

    def public(self) -> dict[str, Any]:
        """``GET /api/addons/debrid``: definido ou ausente, nunca a chave."""
        defined = {client.service for client in self.clients()}
        return {
            "ok": True,
            "services": [
                {
                    "id": kind.service,
                    "name": kind.name,
                    "secret": kind.secret,
                    "defined": kind.service in defined,
                    "cache_check": kind.cache_check,
                    "usenet": kind.usenet,
                }
                for kind in self._services
            ],
        }

    def offers(self, hashes: Sequence[str]) -> dict[str, dict[str, Any] | None]:
        """Quem pode entregar cada título. Vazio quando não há conta.

        ``cached`` é ``True`` (pronto) ou ``None`` (só pedindo para saber).
        ``None`` no lugar da oferta: todos os serviços disseram que não têm.
        """
        return self._offers(
            self.clients(),
            {raw: normal_hash(raw) for raw in hashes},
            lambda client, items: client.available(items),
        )

    def offers_nzb(self, keys: Sequence[str]) -> dict[str, dict[str, Any] | None]:
        """O mesmo para NZB, só com as contas que aceitam Usenet."""
        return self._offers(
            [client for client in self.clients() if client.usenet],
            {key: key for key in keys},
            lambda client, items: client.available_nzb(items),
        )

    def _offers(
        self,
        clients: list[DebridClient],
        wanted: Mapping[str, str],
        available: Callable[[DebridClient, list[str]], dict[str, bool | None]],
    ) -> dict[str, dict[str, Any] | None]:
        unique = list(dict.fromkeys(item for item in wanted.values() if item))
        if not clients or not unique:
            return {}

        def ask(client: DebridClient) -> dict[str, bool | None]:
            try:
                return available(client, unique)
            except DebridError:
                return {item: client.known.get(item) for item in unique}

        with ThreadPoolExecutor(len(clients)) as pool:
            answers = list(zip(clients, pool.map(ask, clients), strict=True))
        found: dict[str, dict[str, Any] | None] = {}
        for raw, info_hash in wanted.items():
            found[raw] = None
            for state in (True, None):
                client = next(
                    (one for one, has in answers if has.get(info_hash) is state), None
                )
                if client is not None and info_hash:
                    found[raw] = {
                        "service": client.service,
                        "name": client.name,
                        "cached": state,
                    }
                    break
        return found

    def resolve(
        self,
        info_hash: str,
        file_idx: int | None,
        *,
        filename: str = "",
        cancelled: Callable[[], bool] = _never,
    ) -> dict[str, Any]:
        """O link do primeiro serviço que o entregar.

        Primeiro quem disse ter o título em cache, depois quem não sabe dizer.
        """
        return self._first(
            info_hash,
            lambda client, budget: client.resolve(
                info_hash, file_idx, filename=filename, budget=budget
            ),
            cancelled,
        )

    def resolve_nzb(
        self,
        url: str,
        *,
        filename: str = "",
        cancelled: Callable[[], bool] = _never,
    ) -> dict[str, Any]:
        """O link do vídeo de um NZB, com a mesma ordem entre as contas."""
        if not self._guard(url):
            raise DebridError("unavailable")
        return self._first(
            nzb_key(url),
            lambda client, budget: client.resolve_nzb(
                url, filename=filename, budget=budget
            ),
            cancelled,
        )

    def _first(
        self,
        key: str,
        ask: Callable[[DebridClient, Budget], Link],
        cancelled: Callable[[], bool],
    ) -> dict[str, Any]:
        clients = self.clients()
        if not clients:
            raise DebridError("not_configured")
        rank = {True: 0, None: 1, False: 2}
        clients.sort(key=lambda client: rank[client.known.get(key)])
        total = Budget(TOTAL_SECONDS, clock=self._clock, cancelled=cancelled)
        failure: DebridError | None = None
        for client in clients:
            try:
                budget = client.budget(min(RESOLVE_SECONDS, total.left()), cancelled)
                link = ask(client, budget)
            except DebridError as exc:
                if exc.code in {"cancelled", "no_video"}:
                    raise
                if failure is None or _PRIORITY.index(exc.code) < _PRIORITY.index(
                    failure.code
                ):
                    failure = exc
                continue
            return {
                "ok": True,
                "url": link.url,
                "filename": link.filename,
                "size": link.size,
                "service": client.service,
                "name": client.name,
            }
        assert failure is not None
        raise failure

    def test(self, service: object) -> dict[str, Any]:
        """Confere chave e assinatura de um serviço, sem tocar em torrents."""
        for client in self.clients():
            if client.service == service:
                return {
                    "ok": True,
                    "service": client.service,
                    "name": client.name,
                    "expires_at": client.account(),
                }
        raise DebridError("not_configured")


def client_gone(connection: Any) -> bool:
    """Quem pediu já fechou a conexão? É assim que o cancelamento chega."""
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and not connection.recv(1, socket.MSG_PEEK)
    except (OSError, ValueError):
        return True


def handle_post(
    desk: DebridDesk | None,
    path: str,
    payload: object,
    cancelled: Callable[[], bool] = _never,
) -> Response:
    """``POST /api/addons/resolve`` e ``/api/addons/debrid/test``."""
    data = _dict(payload)
    try:
        if desk is None:
            raise DebridError("not_configured")
        if path == TEST_PATH:
            return HTTPStatus.OK, desk.test(data.get("service"))
        info_hash = normal_hash(data.get("info_hash"))
        file_idx = data.get("file_idx")
        filename = data.get("filename") or ""
        if (
            not info_hash
            or not isinstance(filename, str)
            or not (file_idx is None or (type(file_idx) is int and file_idx >= 0))
        ):
            return HTTPStatus.BAD_REQUEST, {
                "ok": False,
                "code": "bad_request",
                "error": "infoHash, índice ou nome de arquivo inválido",
            }
        return HTTPStatus.OK, desk.resolve(
            info_hash, file_idx, filename=filename[:255], cancelled=cancelled
        )
    except DebridError as exc:
        return error_response(exc)


def error_response(exc: DebridError) -> Response:
    body: dict[str, Any] = {"ok": False, "code": exc.code, "error": str(exc)}
    if exc.retry_after:
        body["retry_after"] = exc.retry_after
    return exc.status, body
