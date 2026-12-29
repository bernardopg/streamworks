"""Conta, fila e rotas do Trakt e do SIMKL (ADD-11).

Desligado por padrão: sem o identificador do aplicativo (configuração do
usuário) e sem a pessoa conectar a conta, nada sai do servidor.

- **Segredo:** os tokens ficam em ``data/tracking.db`` (0600), como as contas
  das listas do usuário. A API diz conectado ou não, nunca o valor. O código de
  dispositivo do login em curso fica só na memória.
- **Fila:** o pedido do player termina assim que o evento é gravado; uma thread
  entrega. Com o serviço fora, a fila espera com intervalo crescente e
  sobrevive a reinício. Tem limite de tamanho e de idade.
- **Conta:** a fila e o registro do que já saiu pertencem a uma conexão
  (``owner``). Entrar de novo só os aproveita se o serviço confirmar que é a
  mesma conta; senão são descartados, para uma pessoa não receber o que outra viu.
- **Desligado é silêncio:** com a conta pausada nada sai, nem renovação de token.
- **Sem repetir:** cada título tem no máximo um evento de andamento na fila, e uma
  reprodução (``session``) só marca o título como assistido uma vez.
  Se a resposta se perdeu, o serviço reconhece a repetição com 409 por cerca de
  uma hora; depois disso o evento é descartado, porque reenviá-lo poderia
  marcar o título duas vezes.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any

import addon_fetch
import watch_progress
from tracking_services import (
    SERVICES,
    WATCHED_PERCENT,
    DeviceCode,
    Exchange,
    ServiceError,
    Tokens,
    _Service,
    message,
)

DB_NAME = "tracking.db"
STATUS_PATH = "/api/tracking"
WATCHLIST_PATH = "/api/tracking/watchlist"
CONNECT_PATH = "/api/tracking/connect"
POLL_PATH = "/api/tracking/poll"
UPDATE_PATH = "/api/tracking/update"
CANCEL_PATH = "/api/tracking/cancel"
DISCONNECT_PATH = "/api/tracking/disconnect"
SCROBBLE_PATH = "/api/tracking/scrobble"
GET_PATHS = (STATUS_PATH, WATCHLIST_PATH)
POST_PATHS = (
    CONNECT_PATH,
    POLL_PATH,
    CANCEL_PATH,
    UPDATE_PATH,
    DISCONNECT_PATH,
    SCROBBLE_PATH,
)
MAX_BODY_BYTES = 16_384

ACTIONS = ("start", "pause", "stop")
MAX_QUEUE = 200
#: Um "comecei a ver" atrasado diria que a pessoa está vendo agora.
START_MAX_AGE = 5 * 60
PAUSE_MAX_AGE = 24 * 3600
WATCHED_MAX_AGE = 30 * 24 * 3600
#: Os serviços reconhecem a repetição por cerca de uma hora.
UNCERTAIN_MAX_AGE = 50 * 60
MAX_DONE = 1000
FIRST_RETRY = 30
MAX_RETRY = 3600
REFRESH_BEFORE = 3600
WATCHLIST_TTL = 300
#: O SIMKL aceita um POST por segundo.
SEND_INTERVAL = 1.0
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_TITLE_RE = re.compile(
    r"^addon:(?P<kind>movie|episode):(?:(?P<imdb>tt\d{5,12})|tmdb:(?P<tmdb>\d{1,9}))"
    r"(?::(?P<season>\d{1,4}):(?P<episode>\d{1,5}))?$"
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    service TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    identity TEXT NOT NULL,
    access TEXT NOT NULL,
    refresh TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    needs_login INTEGER NOT NULL DEFAULT 0,
    connected_at INTEGER NOT NULL,
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service TEXT NOT NULL,
    owner TEXT NOT NULL,
    title_key TEXT NOT NULL,
    watched INTEGER NOT NULL,
    session TEXT NOT NULL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at REAL NOT NULL,
    next_try REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    uncertain_at REAL NOT NULL DEFAULT 0,
    UNIQUE (service, title_key, watched, session)
);
CREATE TABLE IF NOT EXISTS done (
    service TEXT NOT NULL,
    title_key TEXT NOT NULL,
    session TEXT NOT NULL,
    at REAL NOT NULL,
    PRIMARY KEY (service, title_key, session)
);
"""

Response = tuple[int, dict[str, Any]]


class TrackingError(ValueError):
    """Pedido recusado; a mensagem vai para a resposta HTTP."""

    def __init__(self, text: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        super().__init__(text)
        self.status = status


@dataclass
class _Login:
    code: DeviceCode
    expires: float
    interval: float
    next_poll: float


def identify(key: str, record: Mapping[str, Any]) -> dict[str, Any] | None:
    """O título como os serviços o conhecem, ou ``None`` sem id confiável.

    Só IMDb e TMDB. O nome que vem de lista é sujo ("Filme X [L] 4K") e marcaria
    outro título na conta da pessoa. Em episódio, o id é o da série.
    """
    match = _TITLE_RE.match(key)
    imdb = record.get("imdb") or (match["imdb"] if match else None)
    tmdb = record.get("tmdb") or (int(match["tmdb"]) if match and match["tmdb"] else 0)
    ids = {**({"imdb": imdb} if imdb else {}), **({"tmdb": tmdb} if tmdb else {})}
    if not ids:
        return None
    kind = match["kind"] if match else record.get("kind")
    if kind == "movie":
        return {"kind": "movie", "ids": ids}
    season = record.get("season")
    episode = record.get("episode")
    if match and match["season"]:
        season, episode = int(match["season"]), int(match["episode"])
    if kind != "episode" or season is None or episode is None:
        return None
    return {"kind": "episode", "ids": ids, "season": season, "episode": episode}


class Tracker:
    """Contas e fila de um ``data/``. Seguro entre threads."""

    def __init__(
        self,
        data_dir: Path,
        credential: Callable[[str], str],
        *,
        exchange: Exchange = addon_fetch.exchange,
        clock: Callable[[], float] = time.time,
        background: bool = True,
        send_interval: float = SEND_INTERVAL,
    ) -> None:
        self.db_path = data_dir / DB_NAME
        self._credential = credential
        self.services: dict[str, _Service] = {
            service.id: service(credential, exchange=exchange) for service in SERVICES
        }
        self._clock = clock
        self._background = background
        self._send_interval = send_interval
        self._lock = threading.Lock()
        self._token_lock = threading.Lock()
        self._deliver_lock = threading.Lock()
        self._ready = False
        self._logins: dict[str, _Login] = {}
        #: Preso à conexão que o pediu: ``serviço -> (owner, hora, títulos)``.
        self._watchlists: dict[str, tuple[str, float, list[dict[str, Any]]]] = {}
        #: Fechado durante cada entrega. Pausar, trocar e desconectar esperam por
        #: ele: quando terminam, nenhum scrobble da conta anterior sai mais.
        self._gate = threading.Lock()
        #: Até quando cada serviço pediu (ou precisa de) silêncio.
        self._hold: dict[str, float] = {}
        self._wake = threading.Event()
        self._closed = threading.Event()
        self._worker: threading.Thread | None = None

    # -- armazenamento -----------------------------------------------------

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if not self._ready:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
                # Guarda tokens: nasce 0600, antes do SQLite.
                os.close(os.open(self.db_path, os.O_CREAT | os.O_RDWR, 0o600))
            connection = sqlite3.connect(self.db_path, timeout=10)
            connection.row_factory = sqlite3.Row
            try:
                if not self._ready:
                    connection.executescript(_SCHEMA)
                    self._ready = True
                yield connection
                connection.commit()
            finally:
                connection.close()

    def _account(self, service: str) -> sqlite3.Row | None:
        with self._connect() as db:
            row: sqlite3.Row | None = db.execute(
                "SELECT * FROM accounts WHERE service = ?", (service,)
            ).fetchone()
        return row

    def _service(self, name: object) -> _Service:
        service = self.services.get(name) if isinstance(name, str) else None
        if service is None:
            raise TrackingError("serviço desconhecido", HTTPStatus.NOT_FOUND)
        return service

    # -- estado e conta ----------------------------------------------------

    def public(self) -> list[dict[str, Any]]:
        """Estado para a tela: definido ou ausente, nunca o valor."""
        # Sem banco não há conta: ler o estado não cria arquivo.
        accounts: dict[str, sqlite3.Row] = {}
        pending: dict[str, int] = {}
        if self.db_path.exists():
            with self._connect() as db:
                accounts = {
                    row["service"]: row for row in db.execute("SELECT * FROM accounts")
                }
                pending = dict(
                    db.execute(
                        "SELECT service, COUNT(*) FROM queue GROUP BY service"
                    ).fetchall()
                )
        found = []
        for service in self.services.values():
            row = accounts.get(service.id)
            error = row["last_error"] if row else ""
            found.append(
                {
                    "id": service.id,
                    "name": service.name,
                    "configured": bool(service.client_id),
                    "keys": list(service.keys),
                    "connected": row is not None,
                    "enabled": bool(row and row["enabled"]),
                    "needs_login": bool(row and row["needs_login"]),
                    "pending": pending.get(service.id, 0),
                    "error": message(error) if error else "",
                }
            )
        return found

    def connect(self, name: object) -> dict[str, Any]:
        service = self._service(name)
        if not service.client_id:
            raise TrackingError(
                f"defina o Client ID do {service.name} em Segredos antes de conectar"
            )
        code = service.start_login()
        now = self._clock()
        self._logins[service.id] = _Login(
            code=code,
            expires=now + code.expires_in,
            interval=code.interval,
            next_poll=now + code.interval,
        )
        return {
            "user_code": code.user_code,
            "verification_url": code.verification_url,
            "expires_in": code.expires_in,
            "interval": code.interval,
        }

    def poll(self, name: object) -> dict[str, Any]:
        """Um passo da espera. A tela chama; quem dita o ritmo é o servidor."""
        service = self._service(name)
        login = self._logins.get(service.id)
        if login is None:
            return {"status": "expired"}
        now = self._clock()
        if now >= login.expires:
            self._drop_login(service.id, login)
            return {"status": "expired"}
        if now < login.next_poll:
            return {"status": "pending", "interval": int(login.interval)}
        login.next_poll = now + login.interval
        status, tokens = service.poll(login.code)
        if status == "slow_down":
            login.interval += 5
            login.next_poll = now + login.interval
            status = "pending"
        if status == "pending":
            return {"status": status, "interval": int(login.interval)}
        identity = self._identity(service, tokens) if tokens is not None else ""
        with self._token_lock:
            # Cancelado ou recomeçado enquanto o serviço respondia: não vale mais.
            if not self._drop_login(service.id, login):
                return {"status": "cancelled"}
            if tokens is not None:
                self._save(service.id, tokens, identity)
        self.resume()
        return {"status": "connected" if status == "ok" else status}

    def cancel(self, name: object) -> None:
        """Desiste do login em curso. Uma conta já conectada fica como está."""
        service = self._service(name)
        with self._lock:
            self._logins.pop(service.id, None)

    @staticmethod
    def _identity(service: _Service, tokens: Tokens) -> str:
        try:
            return service.identity(tokens.access)
        except ServiceError:
            # Sem confirmação o login vale, mas a fila anterior é descartada.
            return ""

    def _drop_login(self, service: str, login: _Login) -> bool:
        with self._lock:
            if self._logins.get(service) is not login:
                return False
            del self._logins[service]
            return True

    def _expires_at(self, tokens: Tokens) -> int:
        return int(self._clock()) + tokens.expires_in if tokens.expires_in else 0

    def _save(self, service: str, tokens: Tokens, identity: str) -> None:
        with self._gate, self._connect() as db:
            previous = db.execute(
                "SELECT owner, identity FROM accounts WHERE service = ?", (service,)
            ).fetchone()
            same = bool(identity and previous and previous["identity"] == identity)
            owner = previous["owner"] if same else secrets.token_hex(8)
            db.execute(
                "INSERT INTO accounts (service, owner, identity, access, refresh, "
                "expires_at, connected_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (service) DO UPDATE SET owner = excluded.owner, "
                "identity = excluded.identity, access = excluded.access, "
                "refresh = excluded.refresh, expires_at = excluded.expires_at, "
                "needs_login = 0, last_error = ''",
                (
                    service,
                    owner,
                    identity,
                    tokens.access,
                    tokens.refresh,
                    self._expires_at(tokens),
                    int(self._clock()),
                ),
            )
            if not same:
                for table in ("queue", "done"):
                    db.execute(
                        f"DELETE FROM {table} WHERE service = ?",  # noqa: S608
                        (service,),
                    )
        self._watchlists.pop(service, None)

    def update(self, name: object, enabled: object) -> None:
        service = self._service(name)
        if not isinstance(enabled, bool):
            raise TrackingError("enabled deve ser verdadeiro ou falso")
        if self._account(service.id) is None:
            raise TrackingError("conta não conectada", HTTPStatus.CONFLICT)
        with self._gate, self._connect() as db:
            db.execute(
                "UPDATE accounts SET enabled = ? WHERE service = ?",
                (int(enabled), service.id),
            )
            if not enabled:
                db.execute("DELETE FROM queue WHERE service = ?", (service.id,))

    def disconnect(self, name: object) -> None:
        """Cancela o login em curso e apaga a conta, a fila e o histórico."""
        service = self._service(name)
        with self._lock:
            self._logins.pop(service.id, None)
        # Espera a renovação em curso, que gravaria um token novo depois.
        with self._token_lock:
            self._watchlists.pop(service.id, None)
            if not self.db_path.exists():
                return
            with self._gate, self._connect() as db:
                for table in ("accounts", "queue", "done"):
                    db.execute(
                        f"DELETE FROM {table} WHERE service = ?",  # noqa: S608
                        (service.id,),
                    )
                # O SQLite deixaria o token apagado nas páginas livres.
                db.commit()
                db.execute("VACUUM")

    # -- credencial --------------------------------------------------------

    def _check(self, service: str, owner: str) -> sqlite3.Row:
        """A conta, se ainda é a mesma conexão e está ligada."""
        row = self._account(service)
        if row is None or not row["enabled"] or row["owner"] != owner:
            raise ServiceError("paused")
        return row

    def _token(self, service: _Service, owner: str, rejected: str = "") -> str:
        """Token de acesso válido, renovado quando está para vencer.

        ``rejected`` é o token que o serviço acabou de recusar: se outra thread
        já o trocou, vale o novo, sem gastar o ``refresh_token`` outra vez.
        ``owner`` é a conexão dona do pedido: outra conta não o atende.
        """
        with self._token_lock:
            row = self._check(service.id, owner)
            if row["needs_login"]:
                raise ServiceError("auth")
            stale = 0 < row["expires_at"] <= self._clock() + REFRESH_BEFORE
            if not stale and row["access"] != rejected:
                return str(row["access"])
            if not row["refresh"]:
                raise ServiceError("auth")
            tokens = service.refresh(row["refresh"])
            with self._connect() as db:
                # Guardado mesmo se a conta foi pausada enquanto isso: o
                # ``refresh_token`` anterior já não vale.
                db.execute(
                    "UPDATE accounts SET access = ?, refresh = ?, expires_at = ? "
                    "WHERE service = ? AND owner = ?",
                    (
                        tokens.access,
                        tokens.refresh or row["refresh"],
                        self._expires_at(tokens),
                        service.id,
                        owner,
                    ),
                )
            self._check(service.id, owner)
            return tokens.access

    def _authorized(
        self, service: _Service, owner: str, call: Callable[[str], Any]
    ) -> Any:
        """``call(token)``; um 401 renova o token e tenta uma vez mais."""
        try:
            token = self._token(service, owner)
            try:
                return call(token)
            except ServiceError as exc:
                if exc.category != "auth":
                    raise
                return call(self._token(service, owner, rejected=token))
        except ServiceError as exc:
            if exc.category == "auth":
                self._note(service.id, owner, "auth", needs_login=True)
            raise

    def _note(
        self, service: str, owner: str, error: str, *, needs_login: bool = False
    ) -> None:
        with self._connect() as db:
            # Uma resposta atrasada da conta anterior não marca a de agora.
            db.execute(
                "UPDATE accounts SET last_error = ?, "
                "needs_login = MAX(needs_login, ?) WHERE service = ? AND owner = ?",
                (error, int(needs_login), service, owner),
            )

    # -- lista para assistir -----------------------------------------------

    def watchlist(self, name: object) -> list[dict[str, Any]]:
        service = self._service(name)
        account = self._account(service.id)
        if account is None:
            raise TrackingError("conta não conectada", HTTPStatus.CONFLICT)
        if not account["enabled"]:
            raise TrackingError("conta pausada", HTTPStatus.CONFLICT)
        owner = str(account["owner"])
        now = self._clock()
        cached = self._watchlists.get(service.id)
        if cached and cached[0] == owner and now - cached[1] < WATCHLIST_TTL:
            return cached[2]

        def check() -> None:
            self._check(service.id, owner)

        try:
            items: list[dict[str, Any]] = self._authorized(
                service, owner, lambda token: service.watchlist(token, check)
            )
            # A conta pode ter sido trocada enquanto o serviço respondia: a lista
            # de uma pessoa não vai para a tela nem para o cache da outra.
            check()
        except ServiceError as exc:
            if exc.category != "paused":
                raise
            raise TrackingError(
                "a conta mudou durante a consulta: tente de novo", HTTPStatus.CONFLICT
            ) from exc
        self._watchlists[service.id] = (owner, now, items)
        return items

    # -- fila --------------------------------------------------------------

    def scrobble(self, event: Mapping[str, Any]) -> int:
        """Grava o evento para cada conta ligada; devolve quantas o aceitaram."""
        action = event.get("action")
        key = watch_progress.safe_id(event.get("key"))
        session = event.get("session")
        record = watch_progress.clean_record(event.get("progress"))
        if (
            action not in ACTIONS
            or not key
            or not isinstance(session, str)
            or not _SESSION_RE.match(session)
            or record is None
            or record.get("deleted")
        ):
            raise TrackingError("evento de reprodução inválido")
        # Sem conta conectada não há o que fazer nem arquivo para criar.
        if not self.db_path.exists():
            return 0
        title = identify(key, record)
        percent = min(100.0, 100 * record["position"] / record["duration"])
        watched = action == "stop" and percent >= WATCHED_PERCENT
        if title is None or (action != "start" and percent < 1):
            return 0
        payload = json.dumps({**title, "progress": round(percent, 2)})
        sent_as = "pause" if action == "stop" and not watched else action
        accepted = 0
        now = self._clock()
        with self._connect() as db:
            for service, owner in db.execute(
                "SELECT service, owner FROM accounts WHERE enabled = 1"
            ).fetchall():
                done = db.execute(
                    "SELECT 1 FROM done WHERE service = ? AND title_key = ? "
                    "AND session = ?",
                    (service, key, session),
                ).fetchone()
                if done:
                    continue
                # O evento novo substitui o anterior do mesmo título.
                db.execute(
                    "DELETE FROM queue WHERE service = ? AND title_key = ? "
                    "AND watched = 0",
                    (service, key),
                )
                if watched:
                    db.execute(
                        "INSERT INTO done VALUES (?, ?, ?, ?)",
                        (service, key, session, now),
                    )
                stored = db.execute(
                    "INSERT OR IGNORE INTO queue (service, owner, title_key, watched, "
                    "session, action, payload, created_at, next_try) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        service,
                        owner,
                        key,
                        int(watched),
                        # O andamento é um só por título, de qualquer reprodução.
                        session if watched else "",
                        sent_as,
                        payload,
                        now,
                        max(now, self._hold.get(service, 0)),
                    ),
                )
                accepted += stored.rowcount
                # Cheia, a fila perde primeiro o andamento, depois o mais antigo.
                db.execute(
                    "DELETE FROM queue WHERE service = ? AND id NOT IN (SELECT id "
                    "FROM queue WHERE service = ? ORDER BY watched DESC, id DESC "
                    "LIMIT ?)",
                    (service, service, MAX_QUEUE),
                )
            db.execute(
                "DELETE FROM done WHERE rowid NOT IN "
                "(SELECT rowid FROM done ORDER BY at DESC, rowid DESC LIMIT ?)",
                (MAX_DONE,),
            )
        if accepted:
            self.resume()
        return accepted

    def _next(self) -> tuple[sqlite3.Row | None, float | None]:
        """``(evento para agora, segundos até o próximo)``."""
        now = self._clock()
        ready = [item.id for item in self.services.values() if item.client_id]
        marks = ",".join("?" * len(ready))
        with self._connect() as db:
            db.execute(
                "DELETE FROM queue WHERE created_at < ? "
                "OR (action = 'start' AND created_at < ?) "
                "OR (action = 'pause' AND created_at < ?) "
                "OR (uncertain_at > 0 AND uncertain_at < ?)",
                (
                    now - WATCHED_MAX_AGE,
                    now - START_MAX_AGE,
                    now - PAUSE_MAX_AGE,
                    now - UNCERTAIN_MAX_AGE,
                ),
            )
            # Conta que precisa entrar de novo guarda a fila e espera.
            row = db.execute(
                "SELECT queue.* FROM queue JOIN accounts USING (service, owner) "  # noqa: S608
                "WHERE accounts.enabled = 1 AND accounts.needs_login = 0 "
                f"AND service IN ({marks}) ORDER BY next_try, id LIMIT 1",
                ready,
            ).fetchone()
        if row is None:
            return None, None
        wait = row["next_try"] - now
        return (row, 0.0) if wait <= 0 else (None, wait)

    def _deliver(self, row: sqlite3.Row) -> None:
        service = self.services[row["service"]]
        owner = row["owner"]
        title = json.loads(row["payload"])

        def send(token: str) -> None:
            with self._gate:
                self._check(service.id, owner)
                # Pausar apaga a fila, e religar não traz de volta o que saiu.
                if not self._queued(row):
                    raise ServiceError("paused")
                service.scrobble(token, row["action"], title)

        try:
            self._authorized(service, owner, send)
        except ServiceError as exc:
            if exc.category == "auth":
                return
            if exc.category == "paused":
                # Pausada ou trocada depois de o evento sair da fila.
                self._forget(row)
                return
            self._note(service.id, owner, exc.category)
            if exc.retry:
                self._postpone(row, exc)
                return
        else:
            self._note(service.id, owner, "")
        self._forget(row)

    def _queued(self, row: sqlite3.Row) -> bool:
        with self._connect() as db:
            found = db.execute("SELECT 1 FROM queue WHERE id = ?", (row["id"],))
            return found.fetchone() is not None

    def _forget(self, row: sqlite3.Row) -> None:
        with self._connect() as db:
            # Pelo id: um evento novo do mesmo título já é outra linha.
            db.execute("DELETE FROM queue WHERE id = ?", (row["id"],))

    def _postpone(self, row: sqlite3.Row, error: ServiceError) -> None:
        delay = min(MAX_RETRY, FIRST_RETRY * 2 ** min(row["attempts"], 10))
        now = self._clock()
        until = now + max(delay, error.retry_after)
        self._hold[row["service"]] = until
        with self._connect() as db:
            db.execute(
                "UPDATE queue SET attempts = attempts + 1, uncertain_at = CASE "
                "WHEN uncertain_at = 0 AND ? THEN ? ELSE uncertain_at END "
                "WHERE id = ?",
                (int(error.uncertain), now, row["id"]),
            )
            # O serviço inteiro espera: o próximo evento falharia igual.
            db.execute(
                "UPDATE queue SET next_try = MAX(next_try, ?) WHERE service = ?",
                (until, row["service"]),
            )

    def deliver_due(self) -> float | None:
        """Entrega o que está na hora; devolve os segundos até o próximo."""
        with self._deliver_lock:
            while not self._closed.is_set():
                row, wait = self._next()
                if row is None:
                    return wait
                self._deliver(row)
                self._closed.wait(self._send_interval)
        return None

    def resume(self) -> None:
        """Acorda a entrega; na subida do servidor, retoma a fila que sobrou."""
        if not self._background or self._closed.is_set() or not self.db_path.exists():
            return
        with self._lock:
            if self._worker is None:
                self._worker = threading.Thread(
                    target=self._run, daemon=True, name="tracking"
                )
                self._worker.start()
        self._wake.set()

    def _run(self) -> None:
        while not self._closed.is_set():
            # Limpo antes de olhar a fila: um evento que chegue agora acorda de novo.
            self._wake.clear()
            wait: float | None
            try:
                wait = self.deliver_due()
            except (sqlite3.Error, OSError):
                # Disco cheio ou banco travado: a thread não pode morrer calada.
                wait = FIRST_RETRY
            self._wake.wait(min(60 if wait is None else wait, 60))

    def close(self) -> None:
        self._closed.set()
        self._wake.set()
        if self._worker is not None:
            self._worker.join(timeout=5)


# -- rotas -------------------------------------------------------------------


def handle_get(tracker: Tracker, path: str, query: Mapping[str, list[str]]) -> Response:
    if path == STATUS_PATH:
        return HTTPStatus.OK, {"ok": True, "services": tracker.public()}
    name = query.get("service", [""])[0]
    return _answer(lambda: {"service": name, "items": tracker.watchlist(name)})


def handle_post(tracker: Tracker, path: str, payload: object) -> Response:
    data = payload if isinstance(payload, dict) else {}
    name = data.get("service")

    def run() -> dict[str, Any]:
        if path == CONNECT_PATH:
            return tracker.connect(name)
        if path == POLL_PATH:
            return tracker.poll(name)
        if path == SCROBBLE_PATH:
            return {"accepted": tracker.scrobble(data)}
        if path == CANCEL_PATH:
            tracker.cancel(name)
        elif path == UPDATE_PATH:
            tracker.update(name, data.get("enabled"))
        else:
            tracker.disconnect(name)
        return {"services": tracker.public()}

    return _answer(run)


def _answer(run: Callable[[], dict[str, Any]]) -> Response:
    try:
        return HTTPStatus.OK, {"ok": True, **run()}
    except TrackingError as exc:
        return exc.status, {"ok": False, "error": str(exc)}
    except ServiceError as exc:
        status = (
            HTTPStatus.GATEWAY_TIMEOUT
            if exc.category == "timeout"
            else HTTPStatus.BAD_GATEWAY
        )
        return status, {"ok": False, "error": message(exc.category)}
