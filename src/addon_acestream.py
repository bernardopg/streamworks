"""Motor AceStream do usuário: ``acestream://<id>`` vira HLS do servidor (ADD-21).

O motor é um programa do usuário, na rede dele. Só o Control Room fala com
ele: o aparelho pede ``/api/addons/acestream/<bilhete>/…`` e recebe a lista e os
segmentos, sem ver o endereço do motor.

Decisões:

- **Nunca sozinho.** AceStream é P2P: o IP da máquina do motor aparece para os
  outros participantes. A sessão só nasce em ``POST /api/addons/resolve``, que o
  player chama quando o usuário escolhe a fonte; listar os streams só pergunta a
  versão do motor.
- **Rede local só com permissão.** O pedido passa por ``addon_fetch.exchange``:
  endereço privado ou ``http`` exige o host em
  ``STREAMWORKS_ADDON_ALLOWED_HOSTS``, e redirecionamento não é seguido.
- **O motor não escolhe o destino.** Todo endereço que ele devolve, no JSON ou na
  lista HLS, precisa ser do próprio motor e estar em ``/ace/``. Um que aponte
  para fora derruba a resposta inteira.
- **Sessão com fim.** O player avisa ao fechar; a esquecida é encerrada no motor
  depois de ``IDLE_SECONDS`` sem pedido. Há um teto de sessões simultâneas.

API do motor: https://docs.acestream.net/developers/start-playback/ e
https://docs.acestream.net/developers/api-reference/. O que não foi conferido
num motor de verdade está em ``docs/architecture/addons.md``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple
from urllib.parse import urlencode, urljoin, urlsplit

import addon_fetch
from addon_torrent import _int_env

SECRET = "ACESTREAM_ENGINE_URL"
ENV_SESSIONS = "STREAMWORKS_ACESTREAM_SESSIONS"
NAME = "AceStream"
ROUTE = "/api/addons/acestream/"
TEST_PATH = ROUTE + "test"
STOP_PATH = ROUTE + "stop"
P2P_NOTICE = "P2P: o IP da máquina do motor fica visível a outros participantes"

HEALTH_SECONDS = 30.0
VERSION_SECONDS = 3.0
REQUEST_SECONDS = 15.0
#: Uma leitura da lista enquanto o motor junta dados: curta, para o
#: cancelamento não esperar.
PLAYLIST_SECONDS = 5.0
#: Quanto o motor tem para achar participantes e entregar o primeiro segmento.
START_SECONDS = 45.0
POLL_SECONDS = 1.0
IDLE_SECONDS = 120.0
SWEEP_SECONDS = 15.0
TICKET_SECONDS = 12 * 3600
JSON_BYTES = 256 * 1024
PLAYLIST_BYTES = 2 * 1024 * 1024
#: Segmento inteiro em memória: 10 s a 40 Mb/s são 50 MB.
MEDIA_BYTES = 64 * 1024 * 1024
MAX_FILES = 5000

PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
_ID_RE = re.compile(r"[0-9a-f]{40}")
_URI_RE = re.compile(r'URI="([^"]*)"')
_MEDIA_TYPE_RE = re.compile(r"(?:video|audio)/[A-Za-z0-9.+-]{1,40}")
_SUFFIX_RE = re.compile(r"\.(?:ts|m3u8|aac|mp4|m4s|vtt)$", re.IGNORECASE)
#: Rotas do motor que mexem em sessão: uma lista HLS não pode apontar para elas.
_CONTROL = ("/ace/cmd/", "/ace/stat/", "/ace/getstream", "/ace/manifest")

ERRORS = {
    "not_configured": (409, "nenhum motor AceStream configurado"),
    "bad_address": (409, "endereço do motor inválido; use http://maquina:6878"),
    "blocked": (
        409,
        "o endereço do motor não está liberado; acrescente o host a "
        "STREAMWORKS_ADDON_ALLOWED_HOSTS no servidor",
    ),
    "offline": (502, "o motor AceStream não respondeu"),
    "invalid": (502, "o motor AceStream respondeu algo que não é o esperado"),
    "foreign": (502, "o motor AceStream apontou para outro endereço; pedido recusado"),
    "refused": (502, "o motor AceStream recusou o pedido"),
    "busy": (429, "limite de transmissões AceStream ao mesmo tempo; feche outra antes"),
    "no_peers": (404, "ninguém está transmitindo este conteúdo agora"),
    "slow": (504, "a transmissão não começou a tempo; tente de novo"),
    "cancelled": (408, "pedido cancelado"),
    "ticket": (403, "bilhete inválido"),
    "ended": (410, "a sessão terminou; abra de novo"),
    "missing": (404, "arquivo desconhecido nesta sessão"),
}
#: Categoria de ``addon_fetch`` que não é "o motor não respondeu".
_CATEGORIES = {"blocked": "blocked", "redirect": "foreign", "too_large": "invalid"}


class EngineError(Exception):
    """Falha com código estável; o texto não leva endereço nem resposta do motor."""

    def __init__(self, code: str, *, timeout: bool = False) -> None:
        self.status, message = ERRORS[code]
        super().__init__(message)
        self.code = code
        self.timeout = timeout


class Media(NamedTuple):
    content_type: str
    body: bytes


@dataclass
class Session:
    """Reprodução aberta no motor; ``files`` são os endereços já vistos."""

    id: str
    origin: str
    used: float
    ready: bool = False
    #: A parada já foi pedida ao motor; muda só sob a trava.
    halted: bool = False
    playback: str = ""
    command: str = ""
    files: OrderedDict[str, str] = field(default_factory=OrderedDict)


def _never() -> bool:
    return False


def _origin(url: str) -> tuple[str, str, int]:
    """``(esquema, host, porta)``; ``ValueError`` se a URL não serve."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError
    if parts.username is not None or parts.password is not None:
        raise ValueError
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.scheme, parts.hostname, port


def engine_path(origin: str, base: str, uri: object) -> str:
    """Caminho no motor do endereço que ele devolveu; de fora, ``foreign``."""
    if not isinstance(uri, str) or not uri.strip() or not uri.isprintable():
        raise EngineError("invalid")
    try:
        full = urljoin(origin + base, uri.strip())
        same = _origin(full) == _origin(origin)
        parts = urlsplit(full)
    except ValueError:
        raise EngineError("foreign") from None
    lowered = parts.path.lower()
    if (
        not same
        or not parts.path.startswith("/ace/")
        or "/." in lowered
        or "%2" in lowered
        or "\\" in lowered
    ):
        raise EngineError("foreign")
    return parts.path + (f"?{parts.query}" if parts.query else "")


class AceEngine:
    """Cliente do motor, dono das sessões e dos bilhetes; um por processo."""

    def __init__(
        self,
        address: Callable[[], str],
        *,
        transport: Callable[..., addon_fetch.Reply] = addon_fetch.exchange,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        limit: int | None = None,
    ) -> None:
        self._address = address
        self._transport = transport
        self._clock = clock
        self._sleep = sleep
        self.limit = limit or _int_env(ENV_SESSIONS, 2, 1, 8)
        self._secret = secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}
        #: ``(origem, quando, código do erro ou vazio)`` da última sonda.
        self._health: tuple[str, float, str] = ("", 0.0, "")
        self._timer: threading.Timer | None = None

    # -- motor --------------------------------------------------------------

    def origin(self) -> str:
        """``http://host:porta`` do motor; erro se ausente ou malformado."""
        text = self._address().strip()
        if not text:
            raise EngineError("not_configured")
        try:
            _origin(text)
            parts = urlsplit(text)
        except ValueError:
            raise EngineError("bad_address") from None
        if parts.path.strip("/") or parts.query or parts.fragment:
            raise EngineError("bad_address")
        return f"{parts.scheme}://{parts.netloc}"

    def _get(
        self, url: str, *, timeout: float, limit: int = JSON_BYTES
    ) -> addon_fetch.Reply:
        try:
            return self._transport("GET", url, limit=limit, timeout=timeout)
        except addon_fetch.AddonFetchError as exc:
            raise EngineError(
                _CATEGORIES.get(exc.category, "offline"),
                timeout=exc.category == "timeout",
            ) from None

    def _json(self, url: str, field_name: str, *, timeout: float) -> dict[str, Any]:
        """Objeto de ``field_name`` no envelope ``{…, "error": null}`` do motor."""
        reply = self._get(url, timeout=timeout)
        try:
            payload = json.loads(reply.body)
        except (ValueError, RecursionError):
            payload = None
        if not isinstance(payload, dict):
            raise EngineError("refused" if reply.status >= 400 else "invalid")
        if payload.get("error") or reply.status >= 400:
            raise EngineError("refused")
        found = payload.get(field_name)
        if not isinstance(found, dict):
            raise EngineError("invalid")
        return found

    def version(self) -> str:
        """Versão do motor. Não abre transmissão nem entra em enxame."""
        origin = self.origin()
        code, found = "", {}
        try:
            url = f"{origin}/webui/api/service?method=get_version"
            found = self._json(url, "result", timeout=VERSION_SECONDS)
        except EngineError as exc:
            code = exc.code
        with self._lock:
            self._health = (origin, self._clock(), code)
        if code:
            raise EngineError(code)
        version = found.get("version")
        text = version if isinstance(version, str) else ""
        return re.sub(r"[^0-9A-Za-z.+-]", "", text)[:40]

    def problem(self) -> str:
        """Por que o motor não pode tocar agora; vazio quando pode."""
        try:
            origin = self.origin()
            with self._lock:
                known, checked, code = self._health
            if known != origin or self._clock() - checked >= HEALTH_SECONDS:
                self.version()
            elif code:
                raise EngineError(code)
        except EngineError as exc:
            return str(exc)
        return ""

    def public(self) -> dict[str, Any]:
        """``GET /api/addons/acestream``: definido ou ausente, nunca o endereço."""
        with self._lock:
            sessions = len(self._sessions)
        return {
            "ok": True,
            "name": NAME,
            "secret": SECRET,
            "defined": bool(self._address().strip()),
            "sessions": sessions,
            "limit": self.limit,
            "notice": P2P_NOTICE,
        }

    # -- sessões --------------------------------------------------------------

    def start(self, ace_id: str, cancelled: Callable[[], bool] = _never) -> str:
        """Abre a transmissão e devolve o caminho da lista HLS no servidor."""
        origin = self.origin()
        self.sweep()
        session = Session(secrets.token_hex(8), origin, self._clock())
        with self._lock:
            if len(self._sessions) >= self.limit:
                raise EngineError("busy")
            self._sessions[session.id] = session
        self._arm()
        try:
            self._open(session, ace_id, cancelled)
            with self._lock:
                # A última leitura demora: quem pediu pode ter desistido nela.
                if cancelled():
                    raise EngineError("cancelled")
                if session.id not in self._sessions:
                    # O motor foi trocado ou removido enquanto ela abria.
                    raise EngineError("ended")
                session.used = self._clock()
                session.ready = True
        except BaseException:
            self._close(session)
            raise
        return f"{ROUTE}{self._ticket(session.id)}/index.m3u8"

    def _open(
        self, session: Session, ace_id: str, cancelled: Callable[[], bool]
    ) -> None:
        query = urlencode({"content_id": ace_id, "format": "json", "pid": session.id})
        found = self._json(
            f"{session.origin}/ace/manifest.m3u8?{query}",
            "response",
            timeout=REQUEST_SECONDS,
        )
        # O de parada primeiro: com ele, a falha seguinte ainda encerra a sessão.
        session.command = engine_path(session.origin, "/", found.get("command_url"))
        session.playback = engine_path(session.origin, "/", found.get("playback_url"))
        stat = engine_path(session.origin, "/", found.get("stat_url"))
        deadline = self._clock() + START_SECONDS
        while True:
            if cancelled():
                raise EngineError("cancelled")
            if self._started(session):
                return
            if self._clock() >= deadline:
                break
            self._sleep(POLL_SECONDS)
        status = self._json(session.origin + stat, "response", timeout=PLAYLIST_SECONDS)
        raise EngineError("slow" if status.get("peers") else "no_peers")

    def _started(self, session: Session) -> bool:
        """A lista já tem o que tocar? Sem isso o player desistiria antes."""
        try:
            reply = self._get(
                session.origin + session.playback,
                timeout=PLAYLIST_SECONDS,
                limit=PLAYLIST_BYTES,
            )
        except EngineError as exc:
            if exc.timeout:
                return False
            raise
        return reply.status == 200 and (
            b"#EXTINF" in reply.body or b"#EXT-X-STREAM-INF" in reply.body
        )

    def _close(self, session: Session) -> None:
        """Tira do registro e para no motor, uma vez só por sessão.

        A parada não depende do registro: a varredura pode ter tirado de lá uma
        sessão que ainda abria, sem saber como pará-la. Quem a abriu chega aqui
        depois, já com o endereço de parada.
        """
        with self._lock:
            self._sessions.pop(session.id, None)
            if session.halted or not session.command:
                return
            session.halted = True
        mark = "&" if "?" in session.command else "?"
        try:
            url = f"{session.origin}{session.command}{mark}method=stop"
            self._get(url, timeout=PLAYLIST_SECONDS)
        except EngineError:
            # O motor encerra sozinho a sessão que ninguém lê.
            pass

    def stop(self, url: object) -> bool:
        """Encerra a sessão do endereço que o player tocava."""
        text = url if isinstance(url, str) else ""
        ticket = text.partition(ROUTE)[2].partition("/")[0]
        try:
            session = self._session(ticket)
        except EngineError as exc:
            if exc.code == "ended":
                return False
            raise
        self._close(session)
        return True

    def sweep(self) -> int:
        """Encerra sessão esquecida ou de um motor que o usuário trocou."""
        try:
            origin = self.origin()
        except EngineError:
            origin = ""
        now = self._clock()
        with self._lock:
            stale = [
                session
                for session in self._sessions.values()
                if session.origin != origin
                or (session.ready and now - session.used > IDLE_SECONDS)
            ]
        for session in stale:
            self._close(session)
        return len(stale)

    def _arm(self) -> None:
        """Varredura periódica enquanto houver sessão, mesmo sem outro pedido."""
        with self._lock:
            if self._timer is not None or not self._sessions:
                return
            self._timer = threading.Timer(SWEEP_SECONDS, self._tick)
            self._timer.daemon = True
            self._timer.start()

    def _tick(self) -> None:
        with self._lock:
            self._timer = None
        self.sweep()
        self._arm()

    def close(self) -> None:
        with self._lock:
            timer, self._timer = self._timer, None
            sessions = list(self._sessions.values())
        if timer is not None:
            timer.cancel()
        for session in sessions:
            self._close(session)

    # -- bilhete e bytes --------------------------------------------------------

    def _sign(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]

    def _ticket(self, session_id: str) -> str:
        body = f"{session_id}.{int(self._clock()) + TICKET_SECONDS}"
        return f"{body}.{self._sign(body)}"

    def _session(self, ticket: str) -> Session:
        body, _, signature = ticket.rpartition(".")
        if not ticket.isascii() or not hmac.compare_digest(signature, self._sign(body)):
            raise EngineError("ticket")
        session_id, _, expires = body.partition(".")
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None or int(expires) < self._clock():
            raise EngineError("ended")
        return session

    def read(self, path: str) -> Media:
        """``GET /api/addons/acestream/<bilhete>/<arquivo>``."""
        ticket, _, name = path[len(ROUTE) :].partition("/")
        session = self._session(ticket)
        main = name == "index.m3u8"
        with self._lock:
            target = session.playback if main else session.files.get(name, "")
        if not target:
            raise EngineError("missing")
        session.used = self._clock()
        reply = self._get(
            session.origin + target, timeout=REQUEST_SECONDS, limit=MEDIA_BYTES
        )
        session.used = self._clock()
        if reply.status != 200:
            raise EngineError("refused")
        if reply.body.startswith(b"#EXTM3U"):
            text = reply.body.decode("utf-8", "replace")
            return Media(PLAYLIST_TYPE, self._rewrite(session, target, text).encode())
        if main:
            raise EngineError("invalid")
        declared = reply.headers.get("content-type", "").partition(";")[0].strip()
        # A resposta sai da origem do Hub: tipo que o navegador executaria, não.
        safe = _MEDIA_TYPE_RE.fullmatch(declared)
        return Media(declared if safe else "application/octet-stream", reply.body)

    def _rewrite(self, session: Session, base: str, text: str) -> str:
        """Troca cada endereço da lista por um nome desta sessão."""

        def name(uri: str) -> str:
            path = engine_path(session.origin, base, uri)
            if path.startswith(_CONTROL):
                raise EngineError("foreign")
            suffix = _SUFFIX_RE.search(path.partition("?")[0])
            found = hashlib.sha256(path.encode()).hexdigest()[:24]
            found += suffix.group(0).lower() if suffix else ""
            with self._lock:
                session.files.pop(found, None)
                session.files[found] = path
                while len(session.files) > MAX_FILES:
                    session.files.popitem(last=False)
            return found

        lines = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("#"):
                line = _URI_RE.sub(lambda match: f'URI="{name(match.group(1))}"', line)
            elif line:
                line = name(line)
            lines.append(line)
        return "\n".join(lines) + "\n"


def valid_id(value: object) -> str:
    """Id de 40 hexadecimais em minúsculas; vazio se inválido."""
    text = value.strip().lower() if isinstance(value, str) else ""
    return text if _ID_RE.fullmatch(text) else ""


def error_body(exc: EngineError) -> dict[str, Any]:
    return {"ok": False, "code": exc.code, "error": str(exc)}


def handle_post(
    engine: AceEngine, path: str, payload: Mapping[str, Any]
) -> tuple[int, dict[str, Any]]:
    """``POST /api/addons/acestream/test`` e ``/stop``."""
    try:
        if path == TEST_PATH:
            return 200, {"ok": True, "name": NAME, "version": engine.version()}
        return 200, {"ok": True, "stopped": engine.stop(payload.get("url"))}
    except EngineError as exc:
        return exc.status, error_body(exc)
