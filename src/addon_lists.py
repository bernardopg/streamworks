"""Listas M3U e contas Xtream do usuário como provedores embutidos.

O que todo player de IPTV aceita: o usuário cola a própria lista ou conta.
Aqui ela vira um addon interno. O conteúdo fica num SQLite próprio e é
servido no mesmo protocolo dos addons (manifesto, catálogo, ficha e stream),
então o agregador, a tela de Addons, as fileiras do Cinema e o app Android
tratam a lista como qualquer addon: habilitar, ordenar, remover, buscar.

- O registro guarda o addon com a base ``internal://lista/<chave>``;
  :meth:`ListStore.wrap` embrulha a busca HTTP e atende essas URLs sem rede.
- A lista é baixada em arquivo temporário e lida linha a linha, em lotes: uma
  lista de 200 mil entradas não passa pela memória de uma vez.
- Conta Xtream entra pela lista que o painel já publica
  (``get.php?…&type=m3u_plus``): ao vivo, filmes e séries numa leitura só.
- A URL da lista costuma carregar usuário e senha. Ela fica só no banco
  (modo 0600) e nunca volta em API, log ou mensagem de erro.

Só biblioteca padrão: o contêiner de publicação não tem o pipeline.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import parse_qsl, quote, unquote, urlsplit

import addon_contract
import addon_fetch
import addon_hub
from addon_contract import AddonContractError
from iptv_playback_headers import playback_headers, split_playback_url

DB_NAME = "addon_lists.db"
BASE = "internal://lista"
ADDON_PREFIX = "lista."
KINDS = ("m3u", "xtream")
MAX_LISTS = 8
MAX_ITEMS = 300_000
LIST_MAX_BYTES = 256 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 180.0
#: Idade a partir da qual a lista é relida em segundo plano ao ser usada.
REFRESH_SECONDS = 12 * 3600
PAGE_SIZE = addon_contract.INTERNAL_PAGE_SIZE
MAX_GENRES = 60
MAX_EPISODES = 2000
_BATCH = 2000
_MAX_URL = 2000
_MAX_LINE = 64 * 1024
_VIDEO_SUFFIXES = (".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm")
_ATTR_RE = re.compile(r'([A-Za-z][\w-]*)="([^"]*)"')
_EPISODE_RE = re.compile(
    r"^(?P<name>.+?)[\s._-]+S(?P<season>\d{1,2})[\s._-]*E(?P<episode>\d{1,3})\b",
    re.IGNORECASE,
)
_KEY_RE = re.compile(r"^[a-f0-9]{10}$")

#: ``tipo do protocolo -> (tipo no banco, id do catálogo, nome da fileira)``.
_CATALOGS = {
    "tv": ("tv", "canais", "Canais"),
    "movie": ("movie", "filmes", "Filmes"),
    "series": ("episode", "series", "Séries"),
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS lists (
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    refreshed_at INTEGER NOT NULL DEFAULT 0,
    live INTEGER NOT NULL DEFAULT 0,
    movies INTEGER NOT NULL DEFAULT 0,
    series INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS items (
    list_key TEXT NOT NULL,
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    name_search TEXT NOT NULL,
    grp TEXT NOT NULL DEFAULT '',
    logo TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL,
    headers TEXT NOT NULL DEFAULT '{}',
    series_id TEXT NOT NULL DEFAULT '',
    series TEXT NOT NULL DEFAULT '',
    season INTEGER,
    episode INTEGER,
    position INTEGER NOT NULL,
    PRIMARY KEY (list_key, id)
);
CREATE INDEX IF NOT EXISTS items_kind ON items(list_key, kind, position);
CREATE INDEX IF NOT EXISTS items_series
    ON items(list_key, series_id, season, episode);
"""

#: Falha ao baixar a lista, em pt-BR. As mensagens dos addons não servem:
#: falam em "addon" e em ``http`` sem permissão, que para lista é aceito.
_ERRORS = {
    "blocked": "endereço da lista bloqueado (rede privada)",
    "timeout": "a lista demorou demais para baixar",
    "too_large": "a lista passou do limite de tamanho",
    "redirect": "o servidor da lista redirecionou vezes demais",
    "invalid": "a lista não tem canais reconhecidos",
}


def error_message(category: str) -> str:
    if category.startswith("http_"):
        return f"o servidor da lista respondeu HTTP {category[5:]}"
    return _ERRORS.get(category, "não foi possível conectar ao servidor da lista")


Downloader = Callable[..., None]
Fetcher = Callable[..., tuple[bytes, int | None]]
Response = tuple[int, dict[str, Any]]


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return " ".join(
        "".join(ch for ch in normalized if not unicodedata.combining(ch))
        .casefold()
        .split()
    )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _adult(text: str) -> bool:
    return addon_contract.looks_adult({"name": text})


def list_url(value: object) -> str:
    """Confere a URL da lista que o usuário colou (sem dizer qual é no erro)."""
    if not isinstance(value, str) or not value.strip():
        raise AddonContractError("informe a URL da lista")
    candidate = value.strip()
    if len(candidate) > _MAX_URL or re.search(r"[\x00-\x20\x7f]", candidate):
        raise AddonContractError("URL da lista longa demais ou com espaço")
    try:
        parsed = urlsplit(candidate)
        _port = parsed.port
    except ValueError as exc:
        raise AddonContractError("URL da lista inválida") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AddonContractError("a URL da lista precisa começar com http(s)://")
    return candidate


def xtream_url(server: object, username: object, password: object) -> str:
    """A lista ``m3u_plus`` que todo painel Xtream publica para a conta."""
    if not all(isinstance(v, str) and v.strip() for v in (username, password)):
        raise AddonContractError("informe usuário e senha da conta")
    base = list_url(server)
    parsed = urlsplit(base)
    if parsed.query or parsed.fragment or parsed.username:
        raise AddonContractError("informe só o endereço do servidor da conta")
    root = f"{parsed.scheme}://{parsed.netloc}"
    user = quote(str(username).strip(), safe="")
    secret = quote(str(password).strip(), safe="")
    return list_url(
        f"{root}/get.php?username={user}&password={secret}&type=m3u_plus&output=ts"
    )


def _extinf(line: str) -> tuple[dict[str, str], str]:
    """Atributos e título de uma linha ``#EXTINF``."""
    attrs: dict[str, str] = {}
    end = 0
    for match in _ATTR_RE.finditer(line):
        attrs[match.group(1).lower()] = match.group(2)
        end = match.end()
    comma = line.find(",", end)
    title = line[comma + 1 :] if comma >= 0 else ""
    return attrs, title


def parse_m3u(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Itens de uma lista M3U, um por vez, sem montar a lista na memória.

    Linha que não é ``#EXTINF`` seguida de URL ``http(s)`` é ignorada: lista
    de usuário vem com cabeçalho de painel, linhas em branco e lixo.
    """
    pending: tuple[dict[str, str], str] | None = None
    extra: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            pending, extra = _extinf(line), []
            continue
        if line.startswith("#"):
            if pending is not None and len(extra) < 8:
                extra.append(line)
            continue
        current, pending = pending, None
        if current is None or not line.startswith(("http://", "https://")):
            continue
        if len(line) > _MAX_URL:
            continue
        url, annotated = split_playback_url(line)
        attrs, title = current
        name = addon_contract.clean_text(title, 200) or addon_contract.clean_text(
            attrs.get("tvg-name"), 200
        )
        if not name:
            continue
        path = urlsplit(url).path.lower()
        episode = None
        kind = "tv"
        if "/series/" in path or "/movie/" in path or path.endswith(_VIDEO_SUFFIXES):
            episode = _EPISODE_RE.match(name)
            kind = "episode" if episode else "movie"
        logo = attrs.get("tvg-logo", "")
        item: dict[str, Any] = {
            "id": _digest(url),
            "kind": kind,
            "name": name,
            "grp": addon_contract.clean_text(attrs.get("group-title"), 80),
            "logo": logo if logo.startswith("https://") and len(logo) < 1000 else "",
            "url": url,
            "headers": playback_headers([*extra, *annotated]),
            "series_id": "",
            "series": "",
            "season": None,
            "episode": None,
        }
        if episode:
            series = addon_contract.clean_text(episode.group("name"), 200)
            item.update(
                series=series,
                series_id=_digest(_fold(series)),
                season=int(episode.group("season")),
                episode=int(episode.group("episode")),
            )
        yield item


class ListStore:
    """As listas do usuário: banco, releitura e respostas do protocolo."""

    def __init__(
        self,
        data_dir: Path,
        *,
        download: Downloader | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.data_dir = data_dir
        self.db_path = data_dir / DB_NAME
        self._download = download or addon_fetch.download
        self._clock = clock
        self._lock = threading.Lock()
        self._ready = False
        self._reloading: set[str] = set()
        #: Chamado com o id do addon depois de uma releitura (limpar cache).
        self.on_reload: Callable[[str], object] | None = None

    # -- armazenamento -----------------------------------------------------

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Conexão própria por uso; só a criação do banco é serializada.

        A carga de uma lista grande leva segundos numa transação só. Com uma
        conexão por chamada, quem lê continua lendo a versão anterior até o
        ``commit``; exceção desfaz a transação inteira.
        """
        with self._lock:
            if not self._ready:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                # O banco guarda URLs com credencial: nasce 0600.
                descriptor = os.open(self.db_path, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(descriptor)
                with contextlib.closing(sqlite3.connect(self.db_path)) as setup:
                    setup.executescript(_SCHEMA)
                self._ready = True
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    @staticmethod
    def addon_id(key: str) -> str:
        return f"{ADDON_PREFIX}{key}"

    @staticmethod
    def base_url(key: str) -> str:
        return f"{BASE}/{key}"

    @staticmethod
    def key_of(addon_id: object) -> str:
        """A chave da lista para um id de addon, ou vazio se não for lista."""
        if not isinstance(addon_id, str) or not addon_id.startswith(ADDON_PREFIX):
            return ""
        key = addon_id[len(ADDON_PREFIX) :]
        return key if _KEY_RE.fullmatch(key) else ""

    def _row(self, key: str) -> sqlite3.Row | None:
        with self._connect() as connection:
            found: sqlite3.Row | None = connection.execute(
                "SELECT * FROM lists WHERE key = ?", (key,)
            ).fetchone()
        return found

    def public(self) -> dict[str, dict[str, Any]]:
        """Por id de addon: tipo, contagens e saúde. Nunca a URL."""
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM lists").fetchall()
        return {
            self.addon_id(row["key"]): {
                "kind": row["kind"],
                "live": row["live"],
                "movies": row["movies"],
                "series": row["series"],
                "refreshed_at": row["refreshed_at"],
                "error": error_message(row["last_error"]) if row["last_error"] else "",
            }
            for row in rows
        }

    # -- carga --------------------------------------------------------------

    def add(self, kind: object, name: object, url: str) -> str:
        """Baixa e guarda uma lista nova; devolve a chave. Falha não deixa nada."""
        if kind not in KINDS:
            raise AddonContractError("tipo de lista desconhecido")
        label = addon_contract.clean_text(name, 60)
        if not label:
            raise AddonContractError("dê um nome à lista")
        with self._connect() as connection:
            count = connection.execute("SELECT COUNT(*) FROM lists").fetchone()[0]
        if count >= MAX_LISTS:
            raise AddonContractError(f"limite de {MAX_LISTS} listas")
        key = secrets.token_hex(5)
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO lists (key, kind, name, url, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (key, kind, label, url, int(self._clock())),
            )
        try:
            self._load(key, url)
        except addon_fetch.AddonFetchError as exc:
            self.forget(self.addon_id(key))
            raise AddonContractError(error_message(exc.category)) from exc
        except AddonContractError:
            self.forget(self.addon_id(key))
            raise
        return key

    def reload(self, key: str) -> None:
        """Relê a lista. Se falhar, o conteúdo anterior fica e o erro é guardado."""
        row = self._row(key)
        if row is None:
            raise AddonContractError("lista não encontrada")
        try:
            self._load(key, row["url"])
        except addon_fetch.AddonFetchError as exc:
            self._fail(key, exc.category)
            raise AddonContractError(error_message(exc.category)) from exc
        except AddonContractError:
            self._fail(key, "invalid")
            raise
        if self.on_reload is not None:
            self.on_reload(self.addon_id(key))

    def _fail(self, key: str, category: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE lists SET last_error = ?, refreshed_at = ? WHERE key = ?",
                (category, int(self._clock()), key),
            )

    def _load(self, key: str, url: str) -> None:
        with tempfile.TemporaryFile() as raw:
            self._download(
                url, raw, limit=LIST_MAX_BYTES, timeout=DOWNLOAD_TIMEOUT_SECONDS
            )
            raw.seek(0)
            self._store(key, raw)

    def _store(self, key: str, raw: BinaryIO) -> None:
        # ``readline`` com teto: um arquivo sem quebra de linha não vira uma
        # linha de 256 MB na memória.
        lines = (
            chunk.decode("utf-8", "replace")
            for chunk in iter(lambda: raw.readline(_MAX_LINE), b"")
        )
        counts = {"tv": 0, "movie": 0}
        series: set[str] = set()
        position = 0
        with self._connect() as connection:
            connection.execute("DELETE FROM items WHERE list_key = ?", (key,))
            batch: list[tuple[Any, ...]] = []

            def flush() -> None:
                connection.executemany(
                    "INSERT OR IGNORE INTO items (list_key, id, kind, name, "
                    "name_search, grp, logo, url, headers, series_id, series, "
                    "season, episode, position) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    batch,
                )
                batch.clear()

            for item in parse_m3u(lines):
                if position >= MAX_ITEMS:
                    break
                position += 1
                if item["kind"] == "episode":
                    series.add(item["series_id"])
                else:
                    counts[item["kind"]] += 1
                batch.append(
                    (
                        key,
                        item["id"],
                        item["kind"],
                        item["name"],
                        _fold(item["name"]),
                        item["grp"],
                        item["logo"],
                        item["url"],
                        json.dumps(item["headers"], ensure_ascii=False),
                        item["series_id"],
                        item["series"],
                        item["season"],
                        item["episode"],
                        position,
                    )
                )
                if len(batch) >= _BATCH:
                    flush()
            flush()
            if position == 0:
                # A exceção desfaz o DELETE: lista vazia (painel fora do ar
                # devolvendo HTML) não apaga o que já tocava.
                raise AddonContractError("a lista não tem canais reconhecidos")
            connection.execute(
                "UPDATE lists SET refreshed_at = ?, live = ?, movies = ?, "
                "series = ?, last_error = '' WHERE key = ?",
                (int(self._clock()), counts["tv"], counts["movie"], len(series), key),
            )

    def forget(self, addon_id: object) -> bool:
        """Apaga a lista, os itens e a URL com a credencial."""
        key = self.key_of(addon_id)
        if not key:
            return False
        with self._connect() as connection:
            connection.execute("DELETE FROM items WHERE list_key = ?", (key,))
            removed = connection.execute(
                "DELETE FROM lists WHERE key = ?", (key,)
            ).rowcount
        return bool(removed)

    def _refresh_if_stale(self, row: sqlite3.Row) -> None:
        key = row["key"]
        if self._clock() - row["refreshed_at"] < REFRESH_SECONDS:
            return
        with self._lock:
            if key in self._reloading:
                return
            self._reloading.add(key)

        def work() -> None:
            try:
                self.reload(key)
            except AddonContractError:
                pass  # o erro ficou em ``last_error``; a lista antiga segue
            finally:
                with self._lock:
                    self._reloading.discard(key)

        threading.Thread(target=work, name="addon-list-reload", daemon=True).start()

    # -- protocolo ----------------------------------------------------------

    def wrap(self, fetch: Fetcher) -> Fetcher:
        """``fetch`` que atende ``internal://lista/…`` daqui e o resto pela rede."""

        def fetch_with_lists(url: str, **options: Any) -> tuple[bytes, int | None]:
            if not url.startswith(f"{BASE}/"):
                return fetch(url, **options)
            key, _, rest = url[len(BASE) + 1 :].partition("/")
            status, body = self.respond(key, rest.split("/"))
            if status != HTTPStatus.OK:
                raise addon_fetch.AddonFetchError(f"http_{status}")
            # Sem cache em disco: o banco já é a cópia local.
            return json.dumps(body, ensure_ascii=False).encode("utf-8"), 0

        return fetch_with_lists

    def respond(self, key: str, parts: list[str]) -> Response:
        """Um pedido do protocolo para a lista ``key`` (partes ainda com ``%xx``)."""
        missing: Response = (HTTPStatus.NOT_FOUND, {"err": "não encontrado"})
        row = self._row(key) if _KEY_RE.fullmatch(key) else None
        if row is None or not parts[-1].endswith(".json"):
            return missing
        self._refresh_if_stale(row)
        if parts == ["manifest.json"]:
            return HTTPStatus.OK, self._manifest(row)
        parts = [*parts[:-1], parts[-1][: -len(".json")]]
        resource, args = parts[0], [unquote(part) for part in parts[1:3]]
        body: dict[str, Any] | None = None
        if resource == "catalog" and len(parts) in {3, 4}:
            extra = dict(parse_qsl(parts[3])) if len(parts) == 4 else {}
            body = self._catalog(key, args[0], args[1], extra)
        elif resource == "meta" and len(parts) == 3:
            body = self._meta(key, args[0], args[1])
        elif resource == "stream" and len(parts) == 3:
            body = self._streams(row, args[0], args[1])
        return (HTTPStatus.OK, body) if body is not None else missing

    def _groups(self, key: str, kind: str) -> tuple[list[str], list[str]]:
        """Grupos da lista, do maior para o menor: ``(mostráveis, adultos)``."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT grp, COUNT(*) total FROM items WHERE list_key = ? AND "
                "kind = ? AND grp <> '' GROUP BY grp ORDER BY total DESC, grp",
                (key, kind),
            ).fetchall()
        names = [row["grp"] for row in rows]
        return (
            [name for name in names if not _adult(name)],
            [name for name in names if _adult(name)],
        )

    def _manifest(self, row: sqlite3.Row) -> dict[str, Any]:
        key = row["key"]
        totals = {"tv": row["live"], "movie": row["movies"], "series": row["series"]}
        types = [name for name in _CATALOGS if totals[name]]
        catalogs = []
        for content_type in types:
            kind, catalog_id, label = _CATALOGS[content_type]
            extra: list[dict[str, Any]] = [{"name": "search"}, {"name": "skip"}]
            genres = self._groups(key, kind)[0][:MAX_GENRES]
            if genres:
                extra.insert(1, {"name": "genre", "options": genres})
            catalogs.append(
                {"type": content_type, "id": catalog_id, "name": label, "extra": extra}
            )
        source = "Conta Xtream" if row["kind"] == "xtream" else "Lista M3U"
        prefix = [f"lista:{key}:"]
        return {
            "id": self.addon_id(key),
            "version": "1.0.0",
            "name": row["name"],
            "description": (
                f"{source}: {row['live']} canais, {row['movies']} filmes e "
                f"{row['series']} séries."
            ),
            "types": types,
            "catalogs": catalogs,
            "resources": [
                "catalog",
                {"name": "meta", "types": types, "idPrefixes": prefix},
                {"name": "stream", "types": types, "idPrefixes": prefix},
            ],
            "idPrefixes": prefix,
        }

    def _catalog(
        self, key: str, content_type: str, catalog_id: str, extra: dict[str, str]
    ) -> dict[str, Any] | None:
        kind, expected, _label = _CATALOGS.get(content_type, ("", "", ""))
        if not kind or catalog_id != expected:
            return None
        clauses = ["list_key = ?", "kind = ?"]
        params: list[Any] = [key, kind]
        genre = extra.get("genre", "").strip()
        search = _fold(extra.get("search", ""))
        if genre:
            # Grupo adulto não entra nas opções nem em pedido montado à mão.
            if _adult(genre):
                return {"metas": []}
            clauses.append("grp = ?")
            params.append(genre)
        else:
            # Fora da consulta, e não da página pronta: a paginação conta
            # com páginas cheias.
            hidden = self._groups(key, kind)[1]
            if hidden:
                clauses.append(f"grp NOT IN ({','.join('?' * len(hidden))})")
                params.extend(hidden)
        if search:
            # Nome de episódio começa pelo da série, então serve aos dois.
            clauses.append("name_search LIKE ?")
            params.append(f"%{search}%")
        try:
            skip = max(0, int(extra.get("skip", "0") or 0))
        except ValueError:
            skip = 0
        where = " AND ".join(clauses)
        if kind == "episode":
            sql = (
                "SELECT series_id id, series name, MAX(logo) logo, MAX(grp) grp "
                f"FROM items WHERE {where} GROUP BY series_id "
                "ORDER BY MIN(position) LIMIT ? OFFSET ?"
            )
        else:
            sql = (
                f"SELECT id, name, logo, grp FROM items WHERE {where} "
                "ORDER BY position LIMIT ? OFFSET ?"
            )
        with self._connect() as connection:
            rows = connection.execute(sql, (*params, PAGE_SIZE, skip)).fetchall()
        return {"metas": [self._preview(key, content_type, row) for row in rows]}

    @staticmethod
    def _preview(key: str, content_type: str, row: sqlite3.Row) -> dict[str, Any]:
        preview: dict[str, Any] = {
            "id": f"lista:{key}:{content_type}:{row['id']}",
            "type": content_type,
            "name": row["name"],
            "posterShape": "square" if content_type == "tv" else "poster",
        }
        if row["logo"]:
            preview["poster"] = row["logo"]
        if row["grp"]:
            preview["genres"] = [row["grp"]]
        return preview

    def _own_id(self, key: str, content_type: str, content_id: str) -> str:
        prefix = f"lista:{key}:{content_type}:"
        return content_id[len(prefix) :] if content_id.startswith(prefix) else ""

    def _meta(
        self, key: str, content_type: str, content_id: str
    ) -> dict[str, Any] | None:
        own = self._own_id(key, content_type, content_id)
        kind = _CATALOGS.get(content_type, ("",))[0]
        if not own or not kind:
            return None
        with self._connect() as connection:
            if kind != "episode":
                row = connection.execute(
                    "SELECT id, name, logo, grp FROM items "
                    "WHERE list_key = ? AND kind = ? AND id = ?",
                    (key, kind, own),
                ).fetchone()
                if row is None:
                    return None
                return {"meta": self._preview(key, content_type, row)}
            episodes = connection.execute(
                "SELECT id, name, series, logo, grp, season, episode FROM items "
                "WHERE list_key = ? AND kind = 'episode' AND series_id = ? "
                "ORDER BY season, episode, position LIMIT ?",
                (key, own, MAX_EPISODES),
            ).fetchall()
        if not episodes:
            return None
        first = episodes[0]
        meta: dict[str, Any] = {
            "id": content_id,
            "type": "series",
            "name": first["series"],
            "posterShape": "poster",
            "videos": [
                {
                    "id": f"lista:{key}:series:{first_id}",
                    "title": title,
                    "season": season,
                    "episode": number,
                }
                for first_id, title, season, number in self._distinct(episodes)
            ],
        }
        if first["logo"]:
            meta["poster"] = first["logo"]
        if first["grp"]:
            meta["genres"] = [first["grp"]]
        return {"meta": meta}

    @staticmethod
    def _distinct(episodes: list[sqlite3.Row]) -> Iterator[tuple[str, str, int, int]]:
        """Um vídeo por episódio; cópias do mesmo episódio viram streams."""
        seen: set[tuple[int, int]] = set()
        for row in episodes:
            number = (row["season"], row["episode"])
            if number not in seen:
                seen.add(number)
                yield f"ep:{row['id']}", row["name"], row["season"], row["episode"]

    def _streams(
        self, listing: sqlite3.Row, content_type: str, content_id: str
    ) -> dict[str, Any] | None:
        key = listing["key"]
        own = self._own_id(key, content_type, content_id)
        kind = _CATALOGS.get(content_type, ("",))[0]
        if not own or not kind:
            return None
        with self._connect() as connection:
            if kind != "episode":
                rows = connection.execute(
                    "SELECT name, url, headers FROM items "
                    "WHERE list_key = ? AND kind = ? AND id = ?",
                    (key, kind, own),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT other.name, other.url, other.headers FROM items picked "
                    "JOIN items other ON other.list_key = picked.list_key "
                    "AND other.series_id = picked.series_id "
                    "AND other.season = picked.season "
                    "AND other.episode = picked.episode "
                    "WHERE picked.list_key = ? AND picked.kind = 'episode' "
                    "AND picked.id = ? ORDER BY other.position",
                    (key, own.removeprefix("ep:")),
                ).fetchall()
        if not rows:
            return None
        streams = []
        for row in rows:
            headers = json.loads(row["headers"])
            hints: dict[str, Any] = {}
            path = urlsplit(row["url"]).path.lower()
            if headers or not (
                row["url"].startswith("https://") and path.endswith(".mp4")
            ):
                hints["notWebReady"] = True
            if headers:
                hints["proxyHeaders"] = {"request": headers}
            streams.append(
                {
                    "url": row["url"],
                    "name": listing["name"],
                    "title": row["name"],
                    "behaviorHints": hints,
                }
            )
        return {"streams": streams}


POST_PATH = "/api/addons/lists"


def create(lists: ListStore, payload: object) -> str:
    """Cria a lista de um pedido ``POST /api/addons/lists``; devolve a chave."""
    if not isinstance(payload, dict):
        raise AddonContractError("corpo inválido")
    kind = payload.get("kind")
    if kind == "xtream":
        url = xtream_url(
            payload.get("server"), payload.get("username"), payload.get("password")
        )
    else:
        url = list_url(payload.get("url"))
    return lists.add(kind, payload.get("name"), url)


def handle_post(
    lists: ListStore, hub: addon_hub.AddonHub, path: str, payload: object
) -> Response:
    """Escritas de addons com as listas no meio do caminho.

    Criar uma lista a instala como addon interno; reler um addon que é lista
    baixa a lista de novo antes; remover apaga os itens e a credencial.
    """

    def error(status: int, exc: Exception) -> Response:
        return status, {"ok": False, "error": str(exc)}

    registry = hub.registry
    if path == POST_PATH:
        try:
            key = create(lists, payload)
        except AddonContractError as exc:
            return error(HTTPStatus.BAD_REQUEST, exc)
        try:
            addon = registry.install(lists.base_url(key), internal=True)
        except AddonContractError as exc:
            lists.forget(lists.addon_id(key))
            return error(HTTPStatus.BAD_REQUEST, exc)
        return HTTPStatus.OK, {"ok": True, "addon": addon}
    addon_id = payload.get("id") if isinstance(payload, dict) else None
    key = lists.key_of(addon_id)
    if key and path == "/api/addons/refresh":
        try:
            lists.reload(key)
        except AddonContractError as exc:
            return error(HTTPStatus.BAD_GATEWAY, exc)
    status, body = addon_hub.handle_post(hub, path, payload)
    if key and path == "/api/addons/remove" and status == HTTPStatus.OK:
        lists.forget(addon_id)
    return status, body
