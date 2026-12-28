"""Servidores remotos do usuário como addons (ADD-10).

Jellyfin/Emby, Plex e uma pasta WebDAV entram como **addon interno**, pelo mesmo
caminho das listas (``addon_lists``): a base é ``internal://servidor/<chave>`` e a
busca do agregador é embrulhada por :meth:`RemoteServers.wrap`. O agregador, as
fileiras do Cinema e a tela de Addons não sabem a diferença.

O vídeo, a legenda e a imagem passam pelo Control Room, em
``/api/addons/remote/<bilhete>/<nome>``. O bilhete diz qual caminho de qual
servidor, assinado com uma chave que só existe no banco: o aparelho não vê a
credencial nem o endereço, e não consegue pedir outro caminho. No HLS convertido
cada linha do manifesto vira um bilhete, sem o token que o servidor escreve nela.
Remover o servidor apaga a chave, e todo bilhete dele deixa de valer.

A credencial fica em ``data/remote_servers.db`` (0600), como a das listas. A API
diz que ela existe; o valor nunca sai em resposta, erro nem log.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit

import addon_contract
import addon_fetch
import addon_hub
import addon_lists
import remote_http
import remote_jellyfin
import remote_plex
import remote_webdav
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from addon_registry import Addon, AddonNotFound, AddonRegistry
from remote_media import (
    EVENTS,
    Connector,
    Library,
    Playback,
    ServerInfo,
    Source,
    Title,
    reference,
    text,
    token,
)

DB_NAME = "remote_servers.db"
BASE = "internal://servidor"
ADDON_PREFIX = "servidor."
ID_PREFIX = "servidor:"
ROUTE = addon_contract.REMOTE_ROUTE
KINDS = ("jellyfin", "plex", "webdav")
LABELS = {"jellyfin": "Jellyfin/Emby", "plex": "Plex", "webdav": "WebDAV"}
MAX_SERVERS = 8
LOGIN_SECONDS = 15.0
QUERY_SECONDS = 8.0
#: Um filme pausado de noite ainda abre de manhã; depois o Hub pede outro.
TICKET_SECONDS = 12 * 3600
#: Pasta WebDAV relida em segundo plano, como as listas.
REFRESH_SECONDS = 12 * 3600
MANIFEST_LIMIT = 8 * 1024 * 1024
IMAGE_LIMIT = 8 * 1024 * 1024
_CHUNK = 64 * 1024

ADD_PATH = "/api/addons/servers"
TEST_PATH = "/api/addons/servers/test"
LOGIN_PATH = "/api/addons/servers/login"
PLEX_START = "/api/addons/servers/plex/start"
PLEX_STATUS = "/api/addons/servers/plex/status"
PLEX_CANCEL = "/api/addons/servers/plex/cancel"
#: Gestão: token de controle ou aparelho com o escopo ``addons``.
POST_PATHS = (ADD_PATH, TEST_PATH, LOGIN_PATH, PLEX_START, PLEX_STATUS, PLEX_CANCEL)
#: Progresso: quem assiste, com o escopo padrão ``catalog``.
PROGRESS_PATH = "/api/addons/progress"

VIDEO, SUBTITLE, IMAGE = "v", "s", "i"
#: Parâmetros em que os servidores escrevem o token nas URLs que devolvem.
_SECRET_PARAMS = {
    "api_key",
    "apikey",
    "x-plex-token",
    "x-emby-token",
    "token",
    "access_token",
    "accesstoken",
    "authorization",
}
_KEY_RE = re.compile(r"[a-f0-9]{10}")
_RANGE_RE = re.compile(r"bytes=\d*-\d*")
_URI_RE = re.compile(r'URI="([^"]*)"')
_TICKET_RE = re.compile(re.escape(ROUTE) + r"([A-Za-z0-9._-]+)/")
_PLAYLIST_TYPES = {"application/vnd.apple.mpegurl", "application/x-mpegurl"}
_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/avif"}
#: Cabeçalhos de que o player precisa para tocar e buscar.
_RELAYED = ("Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified", "ETag")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS servers (
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    credential TEXT NOT NULL,
    sign_key TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    refreshed_at INTEGER NOT NULL,
    last_error TEXT NOT NULL DEFAULT '',
    partial INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS device (id TEXT NOT NULL);
"""

Response = tuple[int, dict[str, Any]]
Fetcher = Callable[..., tuple[bytes, int | None]]


class RemoteStreamError(Exception):
    """Falha com o status HTTP que o aparelho recebe."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def server_url(value: object) -> str:
    """Base de um servidor a partir do que o usuário colou."""
    candidate = value.strip() if isinstance(value, str) else ""
    if (
        not candidate
        or len(candidate) > 1000
        or not candidate.isprintable()
        or " " in candidate
    ):
        raise AddonContractError("informe o endereço do servidor")
    try:
        candidate.encode("ascii")
        parsed = urlsplit(candidate)
        parsed.port  # noqa: B018 - porta inválida levanta aqui
    except ValueError as exc:
        raise AddonContractError("endereço do servidor inválido") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AddonContractError("o endereço precisa começar com https:// ou http://")
    if parsed.username or parsed.password:
        raise AddonContractError("ponha o usuário e a senha nos campos próprios")
    # O endereço copiado do navegador traz a tela (``/web/#/home``, ``/web/index.html``).
    path = re.sub(r"/web(?:/index\.html)?/?$", "", parsed.path).rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def _field(payload: Mapping[str, Any], name: str, limit: int = 200) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value:
        return ""
    if (
        len(value) > limit
        or not value.isprintable()
        or not addon_contract.encodable(value)
    ):
        raise AddonContractError("usuário, senha ou token com caractere inválido")
    return value


class RemoteServers:
    """Os servidores do usuário: banco, conectores, protocolo e proxy."""

    def __init__(
        self,
        data_dir: Path,
        *,
        client: Callable[..., remote_http.Client] = remote_http.Client,
        clock: Callable[[], float] = time.time,
        plex_tv: str = remote_plex.PLEX_TV,
        start_thread: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.db_path = data_dir / DB_NAME
        self._client = client
        self._clock = clock
        self._start_thread = start_thread or self._thread
        self._lock = threading.Lock()
        self._ready = False
        self._reloading: set[str] = set()
        #: Uma troca de credencial por vez, do banco ao registro. Nunca com rede.
        self._swapping = threading.Lock()
        self.pins = remote_plex.PinDesk(client, base=plex_tv)
        #: Fichas do TMDB para a pasta WebDAV (``addon_list_artwork``).
        self.artwork: Any = None

    @staticmethod
    def _thread(job: Callable[[], None]) -> None:
        threading.Thread(target=job, name="remote-server-scan", daemon=True).start()

    # -- armazenamento -----------------------------------------------------------

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if not self._ready:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                # O banco guarda credenciais: nasce 0600.
                descriptor = os.open(self.db_path, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(descriptor)
                with contextlib.closing(sqlite3.connect(self.db_path)) as setup:
                    setup.executescript(_SCHEMA + remote_webdav.SCHEMA)
                self._ready = True
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            # A credencial removida é sobrescrita no arquivo, não só marcada.
            connection.execute("PRAGMA secure_delete = ON")
            yield connection
            connection.commit()
        finally:
            connection.close()

    def device(self) -> str:
        """Identificador desta instalação para os servidores; nasce uma vez."""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT id FROM device").fetchone()
            if row is None:
                found = "streamworks-" + secrets.token_hex(8)
                connection.execute("INSERT INTO device (id) VALUES (?)", (found,))
                return found
            return str(row["id"])

    @staticmethod
    def addon_id(key: str) -> str:
        return f"{ADDON_PREFIX}{key}"

    @staticmethod
    def _base(row: sqlite3.Row) -> str:
        """Base do addon: a chave e a **geração** da credencial.

        O agregador põe a URL na identidade do cache e dos pedidos em curso.
        Trocar a conta troca a geração, então o que a anterior ainda gravar cai
        numa chave que ninguém lê. A geração sai da chave dos bilhetes, que troca
        junto, e não a revela.
        """
        secret = bytes.fromhex(row["sign_key"])
        generation = hmac.new(secret, b"generation", hashlib.sha256).hexdigest()[:16]
        return f"{BASE}/{row['key']}/{generation}"

    def base_url(self, key: str) -> str:
        row = self._row(key)
        if row is None:
            raise AddonContractError("servidor não encontrado")
        return self._base(row)

    @staticmethod
    def key_of(addon_id: object) -> str:
        """A chave do servidor para um id de addon, ou vazio se não for servidor."""
        if not isinstance(addon_id, str) or not addon_id.startswith(ADDON_PREFIX):
            return ""
        key = addon_id[len(ADDON_PREFIX) :]
        return key if _KEY_RE.fullmatch(key) else ""

    def _row(self, key: str) -> sqlite3.Row | None:
        if not _KEY_RE.fullmatch(key):
            return None
        with self._connect() as connection:
            found: sqlite3.Row | None = connection.execute(
                "SELECT * FROM servers WHERE key = ?", (key,)
            ).fetchone()
        return found

    def public(self) -> dict[str, dict[str, Any]]:
        """Por id de addon, o que a tela mostra. Nunca o endereço nem o segredo."""
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM servers").fetchall()
        found = {}
        for row in rows:
            credential = json.loads(row["credential"])
            error = row["last_error"]
            found[self.addon_id(row["key"])] = {
                "kind": row["kind"],
                "user": credential.get("user_name") or credential.get("username") or "",
                "credential": bool(
                    credential.get("token") or credential.get("password")
                ),
                "api_key": bool(credential.get("api_key")),
                "progress": row["kind"] != "webdav",
                "partial": bool(row["partial"]),
                "error": addon_fetch.error_message(error) if error else "",
            }
        return found

    # -- conectores ----------------------------------------------------------------

    def _connector(
        self, kind: str, url: str, credential: dict[str, Any], key: str = ""
    ) -> Connector:
        client = self._client(url)
        if kind == "jellyfin":
            return remote_jellyfin.JellyfinConnector(client, credential)
        if kind == "plex":
            return remote_plex.PlexConnector(client, credential)
        return remote_webdav.WebDavConnector(
            client, credential, key, self._connect, self.artwork
        )

    def _of(self, row: sqlite3.Row) -> Connector:
        return self._connector(
            row["kind"], row["url"], json.loads(row["credential"]), row["key"]
        )

    def _login(
        self, kind: object, payload: Mapping[str, Any], url: str = ""
    ) -> tuple[str, dict[str, Any]]:
        """``(endereço, credencial a guardar)`` do que o usuário digitou."""
        if kind == "plex":
            return self.pins.choose(
                payload.get("flow"), payload.get("server"), self.device()
            )
        if kind not in KINDS:
            raise AddonContractError("tipo de servidor desconhecido")
        url = url or server_url(payload.get("url"))
        username = _field(payload, "username").strip()
        password = _field(payload, "password")
        name = "api_key" if kind == "jellyfin" else "token"
        raw = payload.get(name)
        secret = token(raw)
        if raw and not secret:
            raise AddonContractError("chave ou token com caractere inválido")
        if kind == "webdav":
            if secret:
                return url, {"token": secret}
            if ":" in username:
                raise AddonContractError("o usuário não pode ter dois-pontos")
            return url, {"username": username, "password": password}
        if not secret and not username:
            raise AddonContractError("informe o usuário e a senha, ou a chave de API")
        return url, remote_jellyfin.login(
            self._client(url),
            # Um aparelho por login: entrar de novo com o mesmo ``DeviceId`` derruba
            # o token anterior no Jellyfin e devolve o mesmo no Emby. O teste de
            # um servidor já guardado encerraria a sessão que está em uso.
            f"{self.device()}-{secrets.token_hex(4)}",
            LOGIN_SECONDS,
            username=username,
            password=password,
            api_key=secret,
        )

    def _check(self, connector: Connector) -> ServerInfo:
        if isinstance(connector, remote_webdav.WebDavConnector):
            return connector.check(LOGIN_SECONDS)
        found = connector.info(LOGIN_SECONDS)
        if not found.libraries:
            raise AddonContractError(
                "o servidor não tem biblioteca de filmes ou séries para este usuário"
            )
        return found

    def add(self, payload: Mapping[str, Any]) -> str:
        """Entra no servidor, confere e guarda; devolve a chave."""
        kind = payload.get("kind")
        name = text(payload.get("name"), 60)
        if not name:
            raise AddonContractError("dê um nome ao servidor")
        with self._connect() as connection:
            self._room(connection)
        url, credential = self._login(kind, payload)
        connector = self._connector(str(kind), url, credential)
        try:
            self._check(connector)
            self._insert(key := secrets.token_hex(5), kind, name, url, credential)
        except BaseException:
            # Recusado, inválido ou não gravado: a sessão aberta não fica lá.
            self._close(connector)
            raise
        try:
            self.reload(key)
        except BaseException:
            # Sem addon, a linha com a credencial ocuparia uma vaga para sempre.
            self.forget(self.addon_id(key))
            raise
        return key

    @staticmethod
    def _room(connection: sqlite3.Connection) -> None:
        count = connection.execute("SELECT COUNT(*) FROM servers").fetchone()[0]
        if count >= MAX_SERVERS:
            raise AddonContractError(f"limite de {MAX_SERVERS} servidores")

    def _insert(
        self, key: str, kind: object, name: str, url: str, credential: dict[str, Any]
    ) -> None:
        now = int(self._clock())
        with self._connect() as connection:
            # O login demora: outra inclusão pode ter ocupado a última vaga.
            connection.execute("BEGIN IMMEDIATE")
            self._room(connection)
            connection.execute(
                "INSERT INTO servers (key, kind, name, url, credential, sign_key, "
                "created_at, refreshed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    kind,
                    name,
                    url,
                    json.dumps(credential),
                    secrets.token_hex(32),
                    now,
                    now,
                ),
            )

    def test(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Confere um servidor guardado (``id``) ou um que ainda não foi salvo."""
        key = self.key_of(payload.get("id"))
        if payload.get("id"):
            row = self._row(key)
            if row is None:
                raise AddonContractError("servidor não encontrado")
            try:
                found = self._check(self._of(row))
            except AddonFetchError as exc:
                self._mark(key, exc.category)
                raise
            self._mark(key, "")
        else:
            url, credential = self._login(payload.get("kind"), payload)
            connector = self._connector(str(payload.get("kind")), url, credential)
            try:
                found = self._check(connector)
            finally:
                # O teste abriu uma sessão que ninguém vai usar.
                self._close(connector)
        return {
            "product": found.product,
            "version": found.version,
            "libraries": [library.name for library in found.libraries],
        }

    @staticmethod
    def _close(connector: Connector) -> None:
        # Encerrar a sessão é cortesia: servidor fora do ar não impede remover.
        with contextlib.suppress(AddonFetchError):
            connector.close(QUERY_SECONDS)

    def login(
        self, payload: Mapping[str, Any], registry: AddonRegistry
    ) -> dict[str, Any]:
        """Troca a credencial de um servidor guardado, no mesmo endereço.

        Tudo que depende da rede vem antes: validação, bibliotecas, pasta WebDAV
        e manifesto. Depois, numa transação, trocam juntos a credencial, a chave
        dos bilhetes, o índice e o addon no registro. Falha em qualquer ponto
        deixa o servidor como estava e encerra a sessão nova; a anterior só é
        encerrada depois do ``commit``.
        """
        addon_id = payload.get("id")
        key = self.key_of(addon_id)
        row = self._row(key)
        if row is None:
            raise AddonContractError("servidor não encontrado")
        url, credential = self._login(row["kind"], payload, row["url"])
        connector = self._connector(row["kind"], url, credential, key)
        try:
            info, index = self._check(connector), None
            if isinstance(connector, remote_webdav.WebDavConnector):
                index = connector.read()
                info = index.info
            manifest = addon_contract.parse_manifest(self._manifest(row, info))
            previous, addon = self._swap(
                registry, key, url, credential, manifest, index
            )
        except BaseException as exc:
            self._close(connector)
            if isinstance(exc, AddonNotFound):
                raise AddonContractError("servidor não encontrado") from exc
            raise
        self._close(self._of(previous))
        return addon

    def _swap(
        self,
        registry: AddonRegistry,
        key: str,
        url: str,
        credential: dict[str, Any],
        manifest: dict[str, Any],
        index: remote_webdav.Index | None,
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        """Efetiva a troca, sem rede; devolve ``(servidor anterior, addon)``."""
        installed: Addon | None = None
        with self._swapping:
            try:
                with self._connect() as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    # Relido aqui: outra troca pode ter gravado durante o login, e
                    # a sessão a encerrar é a que está sendo substituída.
                    previous = connection.execute(
                        "SELECT * FROM servers WHERE key = ?", (key,)
                    ).fetchone()
                    if previous is None:
                        raise AddonNotFound(key)
                    connection.execute(
                        "UPDATE servers SET url = ?, credential = ?, sign_key = ?, "
                        "last_error = '', partial = ?, refreshed_at = ? "
                        "WHERE key = ?",
                        (
                            url,
                            json.dumps(credential),
                            secrets.token_hex(32),
                            int(index.cut if index else 0),
                            int(self._clock()),
                            key,
                        ),
                    )
                    if index is not None:
                        index.save(connection)
                    row = connection.execute(
                        "SELECT * FROM servers WHERE key = ?", (key,)
                    ).fetchone()
                    # Por último: se o registro falhar, a transação se desfaz.
                    before = registry.get(self.addon_id(key))
                    addon = registry.replace(before.key, self._base(row), manifest)
                    installed = before
            except BaseException:
                if installed is not None:
                    # Só o ``commit`` falhou: o registro volta ao que era.
                    registry.replace(installed.key, installed.url, installed.manifest)
                raise
        return previous, addon

    @staticmethod
    def _current(connection: sqlite3.Connection, row: sqlite3.Row) -> bool:
        """O servidor ainda existe com a credencial de ``row``?"""
        found = connection.execute(
            "SELECT 1 FROM servers WHERE key = ? AND sign_key = ?",
            (row["key"], row["sign_key"]),
        ).fetchone()
        return found is not None

    def _mark(self, key: str, category: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE servers SET last_error = ? WHERE key = ?", (category, key)
            )

    def reload(self, key: str) -> None:
        """Relê a pasta WebDAV. Nos outros o catálogo é sempre o do servidor."""
        row = self._row(key)
        if row is None:
            raise AddonContractError("servidor não encontrado")
        connector = self._of(row)
        if not isinstance(connector, remote_webdav.WebDavConnector):
            return
        error, cut = "", row["partial"]
        try:
            index = connector.read()
            cut = index.cut
            with self._connect() as connection:
                # Só com a rede terminada, e se a credencial ainda for a mesma: a
                # leitura da conta anterior não cai no índice da nova.
                connection.execute("BEGIN IMMEDIATE")
                if self._current(connection, row):
                    index.save(connection)
        except AddonFetchError as exc:
            error = exc.category
            raise
        finally:
            with self._connect() as connection:
                connection.execute(
                    "UPDATE servers SET last_error = ?, partial = ?, refreshed_at = ? "
                    "WHERE key = ? AND sign_key = ?",
                    (error, int(cut), int(self._clock()), key, row["sign_key"]),
                )

    def _reload_if_stale(self, row: sqlite3.Row) -> None:
        key = row["key"]
        if (
            row["kind"] != "webdav"
            or self._clock() - row["refreshed_at"] < REFRESH_SECONDS
        ):
            return
        with self._lock:
            if key in self._reloading:
                return
            self._reloading.add(key)

        def work() -> None:
            try:
                self.reload(key)
            except (AddonContractError, AddonFetchError):
                pass  # o motivo ficou em ``last_error``; o índice antigo segue
            finally:
                with self._lock:
                    self._reloading.discard(key)

        self._start_thread(work)

    def forget(self, addon_id: object) -> bool:
        """Encerra a sessão e apaga a credencial, o índice e a chave dos bilhetes."""
        row = self._row(self.key_of(addon_id))
        if row is None:
            return False
        with self._connect() as connection:
            connection.execute("DELETE FROM files WHERE server_key = ?", (row["key"],))
            connection.execute("DELETE FROM servers WHERE key = ?", (row["key"],))
        self._close(self._of(row))
        return True

    # -- bilhetes --------------------------------------------------------------------

    @staticmethod
    def _sign(row: sqlite3.Row, body: str) -> str:
        secret = bytes.fromhex(row["sign_key"])
        return hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()[:32]

    def _path(
        self,
        row: sqlite3.Row,
        kind: str,
        path: str,
        filename: str,
        expires: int = 0,
        about: Iterable[object] = (),
    ) -> str:
        """Endereço do proxy para um caminho do servidor.

        ``about`` é o que o progresso precisa: item, mídia, sessão, convertido.

        O conteúdo do bilhete é legível, então todo bilhete é limpo aqui: o
        parâmetro que leva credencial sai, e o proxy a manda no cabeçalho. Se o
        segredo sobrar em qualquer campo, não há bilhete (vazio).
        """
        secret = json.loads(row["credential"]).get("token") or ""
        content = [kind, _without_secrets(path, secret), *about]
        if any(_reveals(item, secret) for item in content):
            return ""
        packed = zlib.compress(json.dumps(content).encode())
        payload = base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")
        body = f"{row['key']}.{expires}.{payload}"
        return f"{ROUTE}{body}.{self._sign(row, body)}/{filename}"

    def _ticket(self, ticket: str) -> tuple[sqlite3.Row, int, list[Any]]:
        """``(servidor, validade, conteúdo)`` de um bilhete assinado por nós."""
        parts = ticket.split(".")
        row = self._row(parts[0]) if len(parts) == 4 else None
        if row is None or not hmac.compare_digest(
            parts[3].encode(), self._sign(row, ".".join(parts[:3])).encode()
        ):
            raise RemoteStreamError(HTTPStatus.FORBIDDEN, "bilhete inválido")
        packed = base64.urlsafe_b64decode(parts[2] + "=" * (-len(parts[2]) % 4))
        return row, int(parts[1]), json.loads(zlib.decompress(packed))

    def _image(self, row: sqlite3.Row, path: str) -> str:
        """Imagem do servidor pelo proxy; a do TMDB vai como está.

        Não vence: o cartão salvo nos favoritos continua com a capa.
        """
        if not path.startswith("/"):
            return path
        return self._path(row, IMAGE, path, "imagem")

    # -- protocolo ---------------------------------------------------------------------

    def wrap(self, fetch: Fetcher) -> Fetcher:
        """``fetch`` que atende ``internal://servidor/…`` daqui e o resto adiante."""

        def fetch_with_servers(url: str, **options: Any) -> tuple[bytes, int | None]:
            seconds = float(options.get("timeout") or QUERY_SECONDS)
            if url.startswith(ROUTE):
                return self._subtitle(url, int(options["limit"]), seconds), 0
            if not url.startswith(f"{BASE}/"):
                return fetch(url, **options)
            key, _generation, *parts = url[len(BASE) + 1 :].split("/")
            base = url.removesuffix("/" + "/".join(parts))
            row, body = self._answer(key, base, parts, seconds)
            if row is None or body is None:
                raise AddonFetchError("http_404")
            raw = json.dumps(body)
            secret = json.loads(row["credential"]).get("token")
            if secret:
                # Servidor que repete o token num título não o publica por aqui.
                raw = raw.replace(secret, "")
            # Sem cache em disco: remover o servidor não deixa nada para trás.
            return raw.encode("utf-8"), 0

        return fetch_with_servers

    def _answer(
        self, key: str, base: str, parts: list[str], seconds: float
    ) -> tuple[sqlite3.Row | None, dict[str, Any] | None]:
        """A resposta e o servidor que a deu.

        Um pedido lento pode acabar depois de uma troca de conta: ele é refeito,
        para quem espera ver a conta nova. O cache não depende disto, e sim da
        geração na URL (:meth:`_base`).
        """
        row = self._row(key)
        if row is not None and self._base(row) != base:
            # O registro é publicado um instante antes do ``commit`` da troca. Sem
            # esperar, a conta anterior responderia pela geração nova.
            with self._swapping:
                row = self._row(key)
        while row is not None:
            failure: AddonFetchError | None = None
            body = None
            try:
                body = self._respond(row, parts, seconds)
            except AddonFetchError as exc:
                # A sessão anterior encerrada responde 401: não é falha da nova.
                failure = exc
            latest = self._row(key)
            if latest is None or latest["sign_key"] == row["sign_key"]:
                if failure is not None:
                    raise failure
                return latest, body
            row = latest
        return None, None

    def _subtitle(self, url: str, limit: int, seconds: float) -> bytes:
        found = _TICKET_RE.match(url)
        try:
            row, _expires, content = self._ticket(found.group(1) if found else "")
        except RemoteStreamError as exc:
            raise AddonFetchError("http_403") from exc
        if content[0] != SUBTITLE:
            raise AddonFetchError("http_403")
        client = self._of(row).client
        return client.request("GET", content[1], client.deadline(seconds), limit=limit)

    def _respond(
        self, row: sqlite3.Row, parts: list[str], seconds: float
    ) -> dict[str, Any] | None:
        """Um pedido do protocolo de addons (partes ainda com ``%xx``)."""
        if not parts[-1].endswith(".json"):
            return None
        self._reload_if_stale(row)
        connector = self._of(row)
        if parts == ["manifest.json"]:
            return self._manifest(row, connector.info(seconds))
        parts = [*parts[:-1], parts[-1][: -len(".json")]]
        if len(parts) not in {3, 4} or parts[1] not in {"movie", "series"}:
            return None
        resource, kind, own = parts[0], parts[1], unquote(parts[2])
        if resource == "catalog":
            library = reference(own)
            extra = dict(parse_qsl(parts[3])) if len(parts) == 4 else {}
            skip = extra.get("skip", "")
            titles = (
                connector.catalog(
                    library,
                    kind,
                    int(skip) if re.fullmatch(r"[0-9]{1,9}", skip) else 0,
                    extra.get("search", ""),
                    seconds,
                )
                if library
                else []
            )
            return {"metas": [self._preview(row, title) for title in titles]}
        ref = reference(own.removeprefix(f"{ID_PREFIX}{row['key']}:{kind}:"))
        if resource == "meta":
            return {"meta": self._meta(row, connector, kind, ref, seconds)}
        if resource == "stream":
            sources = connector.sources(ref, seconds) if ref else []
            return {"streams": [self._stream(row, ref, item) for item in sources]}
        return None

    def _manifest(self, row: sqlite3.Row, info: ServerInfo) -> dict[str, Any]:
        def catalog(library: Library, kind: str) -> dict[str, Any]:
            return {
                "type": kind,
                "id": library.ref,
                "name": library.name,
                "extra": [{"name": "search"}, {"name": "skip"}],
            }

        prefix = [f"{ID_PREFIX}{row['key']}:"]
        types = [
            kind
            for kind in ("movie", "series")
            if any(kind in library.types for library in info.libraries)
        ]
        count = len(info.libraries)
        return {
            "id": self.addon_id(row["key"]),
            "version": "1.0.0",
            "name": row["name"],
            "description": " ".join(filter(None, (info.product, info.version)))
            + (": 1 biblioteca." if count == 1 else f": {count} bibliotecas."),
            "types": types,
            "catalogs": [
                catalog(library, kind)
                for library in info.libraries
                for kind in library.types
            ],
            "resources": [
                "catalog",
                {"name": "meta", "types": types, "idPrefixes": prefix},
                {"name": "stream", "types": types, "idPrefixes": prefix},
            ],
            "idPrefixes": prefix,
        }

    def _preview(self, row: sqlite3.Row, title: Title) -> dict[str, Any]:
        found: dict[str, Any] = {
            "id": f"{ID_PREFIX}{row['key']}:{title.type}:{title.ref}",
            "type": title.type,
            "name": title.name,
            "posterShape": "poster",
            "poster": self._image(row, title.poster),
            "background": self._image(row, title.background),
            "releaseInfo": title.year,
            "description": title.overview,
            "genres": list(title.genres),
            "imdbRating": title.rating,
        }
        if title.minutes:
            found["runtime"] = f"{title.minutes} min"
        return found

    def _meta(
        self,
        row: sqlite3.Row,
        connector: Connector,
        kind: str,
        ref: str,
        seconds: float,
    ) -> dict[str, Any] | None:
        """A ficha; ``None`` para item apagado, que não é falha do servidor."""
        title = connector.title(kind, ref, seconds) if ref else None
        if title is None:
            return None
        meta = self._preview(row, title)
        if kind == "series":
            meta["videos"] = [
                {
                    "id": f"{ID_PREFIX}{row['key']}:series:{episode.ref}",
                    "title": episode.name,
                    "season": episode.season,
                    "episode": episode.number,
                    "released": episode.released,
                    "thumbnail": self._image(row, episode.thumbnail),
                }
                for episode in connector.episodes(ref, seconds)
            ]
        return meta

    def _stream(self, row: sqlite3.Row, ref: str, source: Source) -> dict[str, Any]:
        expires = int(self._clock()) + TICKET_SECONDS
        about = (ref, source.media, source.session, source.converted)
        hints: dict[str, Any] = {
            # O Hub pede outro endereço ao abrir: a sessão é por reprodução.
            "expires": True,
            "notWebReady": not source.web_ready,
            "bingeGroup": f"{self.addon_id(row['key'])}:{source.name}",
        }
        if source.size:
            hints["videoSize"] = source.size
        return {
            "url": self._path(row, VIDEO, source.path, source.filename, expires, about),
            "name": source.name,
            "title": source.detail,
            "subtitles": [
                {
                    "id": str(index),
                    "url": self._path(row, SUBTITLE, item.path, "legenda.srt"),
                    "lang": item.lang,
                }
                for index, item in enumerate(source.subtitles)
            ],
            "behaviorHints": hints,
        }

    # -- progresso ------------------------------------------------------------------------

    def report(self, payload: Mapping[str, Any]) -> bool:
        """Leva a posição ao servidor de origem; ``False`` se ele não a guarda.

        O cliente devolve o endereço que está tocando: o bilhete diz o item, a
        mídia e a sessão, e vale mesmo vencido (fechar um filme pausado há dias).
        """
        stream = payload.get("stream")
        found = _TICKET_RE.search(stream) if isinstance(stream, str) else None
        event = payload.get("event")
        position, duration = payload.get("position"), payload.get("duration")
        if found is None or event not in EVENTS:
            raise AddonContractError("informe o stream e o evento da reprodução")
        for value in (position, duration):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 <= value <= 1_000_000
            ):
                raise AddonContractError("posição ou duração inválida")
        row, _expires, content = self._ticket(found.group(1))
        if content[0] != VIDEO or len(content) != 6:
            raise AddonContractError("este endereço não é de um vídeo")
        connector = self._of(row)
        if not connector.progress:
            return False
        connector.report(
            Playback(
                ref=content[2],
                event=str(event),
                position=float(position),  # type: ignore[arg-type]
                duration=float(duration),  # type: ignore[arg-type]
                media=content[3],
                session=content[4],
                converted=content[5],
            ),
            QUERY_SECONDS,
        )
        return True

    # -- proxy --------------------------------------------------------------------------------

    def open(self, ticket: str, range_header: str = "") -> RemoteStream:
        """Abre no servidor o que o bilhete diz. Quem chama fecha (``with``)."""
        row, expires, content = self._ticket(ticket)
        kind, path = content[0], content[1]
        if expires and expires < self._clock():
            raise RemoteStreamError(
                HTTPStatus.FORBIDDEN, "endereço vencido: abra o título de novo"
            )
        client = self._of(row).client
        headers = {}
        if kind == VIDEO and _RANGE_RE.fullmatch(range_header):
            headers["Range"] = range_header
        try:
            answer = client.exchange(
                "GET", path, client.deadline(remote_http.OPEN_SECONDS), headers=headers
            )
        except AddonFetchError as exc:
            raise _upstream(exc.category) from exc
        try:
            if answer.status not in {200, 206}:
                if answer.status == 416:
                    raise RemoteStreamError(416, "trecho fora do arquivo")
                raise _upstream(remote_http.category(answer.status))
            return self._relay(row, kind, path, expires, client, answer)
        except AddonFetchError as exc:
            answer.close()
            raise _upstream(exc.category) from exc
        except BaseException:
            answer.close()
            raise

    def _relay(
        self,
        row: sqlite3.Row,
        kind: str,
        path: str,
        expires: int,
        client: remote_http.Client,
        answer: remote_http.Exchange,
    ) -> RemoteStream:
        declared = answer.header("Content-Type").split(";")[0].strip().lower()
        if kind == IMAGE:
            # Só imagem de verdade: SVG e HTML rodariam script na nossa origem.
            if declared not in _IMAGE_TYPES:
                raise RemoteStreamError(HTTPStatus.BAD_GATEWAY, "não é uma imagem")
            return RemoteStream(
                answer,
                declared,
                body=answer.body(IMAGE_LIMIT),
                cache="private, max-age=86400",
            )
        if declared in _PLAYLIST_TYPES or urlsplit(path).path.endswith(".m3u8"):
            raw = answer.body(MANIFEST_LIMIT)

            def localize(uri: str) -> str:
                inner = _inside(client.base, answer.url, uri)
                if not inner:
                    return ""
                suffix = urlsplit(inner).path.rpartition(".")[2]
                name = (
                    f"parte.{suffix}"
                    if re.fullmatch(r"\w{1,5}", suffix, re.A)
                    else "parte"
                )
                # Relativo ao manifesto (``<rota><bilhete>/<nome>``): o gateway
                # publica a mesma rota com prefixo, que o servidor não conhece.
                found = self._path(row, VIDEO, inner, name, expires)
                return found and "../" + found[len(ROUTE) :]

            return RemoteStream(
                answer, "application/vnd.apple.mpegurl", body=rewrite(raw, localize)
            )
        if not declared.startswith(("video/", "audio/")):
            declared = "application/octet-stream"
        answer.keep_open()
        return RemoteStream(answer, declared)


def _upstream(category: str) -> RemoteStreamError:
    """Falha do servidor de origem na forma que o player recebe."""
    if category == "http_404":
        return RemoteStreamError(
            HTTPStatus.NOT_FOUND, "o item não existe mais no servidor"
        )
    status = (
        HTTPStatus.GATEWAY_TIMEOUT if category == "timeout" else HTTPStatus.BAD_GATEWAY
    )
    return RemoteStreamError(status, server_message(category))


def server_message(category: str) -> str:
    """Motivo da falha, dito do servidor do usuário e não de um addon."""
    if category == "blocked":
        return (
            "endereço bloqueado: use https; para http ou rede local, libere o host "
            "em STREAMWORKS_ADDON_ALLOWED_HOSTS"
        )
    if category == "http_429":
        return "o servidor pediu para esperar; tente de novo em alguns minutos"
    return (
        addon_fetch.error_message(category)
        .replace("o addon", "o servidor")
        .replace("ao addon", "ao servidor")
        .replace("do addon", "do servidor")
    )


def _reveals(value: object, secret: str) -> bool:
    """O texto leva o segredo, mesmo codificado (``%xx``, em quantas camadas)?"""
    found = value if isinstance(value, str) else ""
    while secret:
        if secret in found:
            return True
        plain = unquote(found)
        if plain == found:
            break
        found = plain
    return False


def _without_secrets(path: str, secret: str) -> str:
    """Caminho sem os parâmetros que levam credencial, pelo nome ou pelo valor."""
    bare, mark, query = path.partition("?")
    if not mark:
        return path
    kept = [
        (name, value)
        for name, value in parse_qsl(query, keep_blank_values=True)
        if name.lower() not in _SECRET_PARAMS and not _reveals(value, secret)
    ]
    return bare + (f"?{urlencode(kept)}" if kept else "")


def _inside(base: str, current: str, uri: str) -> str:
    """``uri`` de um manifesto como caminho abaixo de ``base``.

    Vazio quando ela sai do servidor: o bilhete só pode levar a ele.
    """
    try:
        target = urlsplit(urljoin(current, uri))
        home = urlsplit(base)
    except ValueError:
        return ""
    plain = unquote(target.path)
    if (
        (target.scheme, target.netloc.lower()) != (home.scheme, home.netloc.lower())
        or not target.path.startswith(f"{home.path}/")
        or "/../" in f"{plain}/"
    ):
        return ""
    path = target.path[len(home.path) :]
    return path + (f"?{target.query}" if target.query else "")


def rewrite(raw: bytes, localize: Callable[[str], str]) -> bytes:
    """Manifesto HLS com cada endereço trocado pelo do proxy.

    Endereço recusado vira linha em branco: o player pula o trecho.
    """
    body = raw.decode("utf-8-sig", errors="replace")
    if not body.lstrip().startswith("#EXTM3U"):
        raise AddonFetchError(remote_http.INVALID)
    lines = []
    for line in body.splitlines():
        bare = line.strip()
        if bare.startswith("#"):
            lines.append(_URI_RE.sub(lambda m: f'URI="{localize(m.group(1))}"', bare))
        else:
            lines.append(localize(bare) if bare else "")
    return ("\n".join(lines) + "\n").encode("utf-8")


class RemoteStream:
    """Resposta aberta do servidor: o que repassar e o corpo."""

    def __init__(
        self,
        answer: remote_http.Exchange,
        content_type: str,
        *,
        body: bytes | None = None,
        cache: str = "no-store",
    ) -> None:
        self._answer = answer
        self._body = body
        self.status = answer.status if body is None else int(HTTPStatus.OK)
        self.headers = {
            "Content-Type": content_type,
            "Cache-Control": cache,
            "X-Content-Type-Options": "nosniff",
        }
        if body is not None:
            self.headers["Content-Length"] = str(len(body))
            return
        for name in _RELAYED:
            if value := answer.header(name):
                self.headers[name] = value

    def __enter__(self) -> RemoteStream:
        return self

    def __exit__(self, *_exc: object) -> None:
        self._answer.close()

    def chunks(self) -> Iterator[bytes]:
        if self._body is not None:
            yield self._body
            return
        while chunk := self._answer.read(_CHUNK):
            yield chunk


# -- rotas ----------------------------------------------------------------------------------


def _error(status: int, message: str) -> Response:
    return status, {"ok": False, "error": message}


OUTDATED_REASON = "vem do seu servidor de mídia; atualize o aplicativo para tocar"


def _for_older_clients(body: dict[str, Any]) -> None:
    """Tira da resposta o que só abre quem conhece o proxy deste módulo.

    ``playable`` quer dizer "tem ``url`` que todo cliente abre". O caminho do
    proxy é relativo ao servidor, e um aplicativo sem a ADD-10 o mandaria ao
    player como está: ele recebe o motivo, e as capas saem vazias.
    """
    meta = body.get("meta")
    items = [
        *(body.get("items") or []),
        *(item for row in body.get("rows") or [] for item in row["items"]),
        *([meta, *meta.get("videos", [])] if meta else []),
    ]
    for item in items:
        for name in ("poster", "background", "thumbnail"):
            if addon_contract.server_path(item.get(name)):
                item[name] = ""
    streams = body.get("streams")
    if not streams:
        return
    refused = [s for s in streams if addon_contract.server_path(s.get("url"))]
    for stream in refused:
        del stream["url"]
        stream.update(playable=False, reason=OUTDATED_REASON, subtitles=[])
    # Só as recusadas vão para o fim; a ordem das outras é do agregador.
    body["streams"] = [s for s in streams if s not in refused] + refused


def handle_get(
    hub: addon_hub.AddonHub,
    path: str,
    query: Mapping[str, list[str]],
    **options: Any,
) -> Response:
    """Leituras de addons. ``remote=1``: o cliente abre ``/api/addons/remote/``."""
    status, body = addon_hub.handle_get(hub, path, query, **options)
    if query.get("remote") != ["1"]:
        _for_older_clients(body)
    return status, body


def handle_post(
    servers: RemoteServers,
    lists: addon_lists.ListStore,
    hub: addon_hub.AddonHub,
    path: str,
    payload: object,
) -> Response:
    """Escritas de addons com os servidores no meio do caminho.

    O que não é de servidor remoto segue para ``addon_lists``, como antes.
    """
    try:
        if path in POST_PATHS or path == PROGRESS_PATH:
            if not isinstance(payload, dict):
                raise AddonContractError("corpo inválido")
            return HTTPStatus.OK, _own_route(servers, hub, path, payload)
        addon_id = payload.get("id") if isinstance(payload, dict) else None
        key = servers.key_of(addon_id)
        if key and path == "/api/addons/refresh":
            servers.reload(key)
        status, body = addon_lists.handle_post(lists, hub, path, payload)
        if key and path == "/api/addons/remove" and status == HTTPStatus.OK:
            servers.forget(addon_id)
        return status, body
    except AddonContractError as exc:
        return _error(HTTPStatus.BAD_REQUEST, str(exc))
    except RemoteStreamError as exc:
        return _error(exc.status, str(exc))
    except AddonFetchError as exc:
        return HTTPStatus.BAD_GATEWAY, {
            "ok": False,
            "error": server_message(exc.category),
            # A tela oferece "Entrar de novo" sem ler o texto.
            "auth": exc.category == remote_http.AUTH,
        }


def _own_route(
    servers: RemoteServers,
    hub: addon_hub.AddonHub,
    path: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    if path == PROGRESS_PATH:
        return {"ok": True, "saved": servers.report(payload)}
    if path == PLEX_START:
        return {"ok": True, **servers.pins.start(servers.device(), LOGIN_SECONDS)}
    if path == PLEX_STATUS:
        found = servers.pins.status(
            payload.get("flow"), servers.device(), LOGIN_SECONDS
        )
        return {"ok": True, **found}
    if path == PLEX_CANCEL:
        return {"ok": True, "cancelled": servers.pins.cancel(payload.get("flow"))}
    if path == TEST_PATH:
        return {"ok": True, "server": servers.test(payload)}
    registry = hub.registry
    if path == LOGIN_PATH:
        addon = servers.login(payload, registry)
    else:
        key = servers.add(payload)
        try:
            addon = registry.install(servers.base_url(key), internal=True)
        except BaseException:
            servers.forget(servers.addon_id(key))
            raise
        servers.pins.cancel(payload.get("flow"))
    return {"ok": True, "addon": addon}


def serve(
    handler: BaseHTTPRequestHandler,
    servers: RemoteServers,
    path: str,
    cors: Callable[[BaseHTTPRequestHandler], None],
) -> None:
    """``GET /api/addons/remote/<bilhete>/<nome>``: vídeo, HLS ou imagem."""
    ticket = path[len(ROUTE) :].partition("/")[0]
    try:
        stream = servers.open(ticket, handler.headers.get("Range", ""))
    except RemoteStreamError as exc:
        body = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False).encode()
        handler.send_response(exc.status)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        cors(handler)
        handler.end_headers()
        handler.wfile.write(body)
        return
    with stream:
        handler.send_response(stream.status)
        for name, value in stream.headers.items():
            handler.send_header(name, value)
        cors(handler)
        try:
            handler.end_headers()
            for chunk in stream.chunks():
                handler.wfile.write(chunk)
        except AddonFetchError:
            # A origem caiu no meio: fechar a conexão é o que diz isso ao player.
            handler.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            return
