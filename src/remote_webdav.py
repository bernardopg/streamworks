"""Conector WebDAV (ADD-10): uma pasta de vídeos vira catálogo.

WebDAV só tem pastas e arquivos. A pasta é lida uma vez (``PROPFIND`` com
``Depth: 1``, nível a nível) e o índice fica no banco; o catálogo não volta à
rede. O nome do arquivo vira título ("Nome (2015)") ou episódio, e a capa e a
sinopse vêm das fichas do TMDB que as listas do usuário já usam.

A leitura tem teto de profundidade, de pastas, de arquivos e de tempo. O XML
vem da rede: tamanho limitado, e documento com ``DOCTYPE`` é recusado pelo
próprio leitor, em qualquer codificação, antes de existir entidade.

Não há conversão nem progresso: o servidor só guarda arquivos.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, unquote, urlsplit
from xml.parsers import expat

import remote_http
from addon_fetch import AddonFetchError
from addon_lists import _fold
from remote_media import (
    MAX_EPISODES,
    PAGE_SIZE,
    Episode,
    Library,
    Playback,
    ServerInfo,
    Source,
    Subtitle,
    Title,
    text,
)

MAX_DEPTH = 6
MAX_FOLDERS = 2000
MAX_FILES = 20_000
SCAN_SECONDS = 120.0
XML_LIMIT = 8 * 1024 * 1024
_MAX_PATH = 1500
_VIDEOS = (".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm")
#: O que o navegador costuma tocar; o conteúdo só se sabe abrindo o arquivo.
_WEB = (".mp4", ".m4v", ".webm")
_SUBTITLES = (".srt", ".vtt")
_PROPFIND = (
    b'<?xml version="1.0" encoding="utf-8"?><propfind xmlns="DAV:"><prop>'
    b"<resourcetype/><getcontentlength/></prop></propfind>"
)
_EPISODE_RE = re.compile(
    r"^(?P<name>.*?)[\s._-]*\b(?:S(?P<s>\d{1,2})[\s._-]*E(?P<e>\d{1,3})"
    r"|(?P<s2>\d{1,2})x(?P<e2>\d{2,3}))\b",
    re.IGNORECASE,
)
_SEASON_RE = re.compile(
    r"^(?:season|temporada|s|t)[\s._-]*\d{1,2}$|^\d{1,2}ª?[\s._-]*temporada$|^specials$",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"[(\[]((?:19|20)\d{2})[)\]]")
_LOOSE_YEAR_RE = re.compile(r"(?<=[\s])((?:19|20)\d{2})(?=\s|$)")
_RELEASE_RE = re.compile(
    r"\b(?:2160p|1080p|1080i|720p|480p|4k|uhd|bluray|brrip|bdrip|web-?dl|webrip|hdtv"
    r"|dvdrip|x26[45]|h\.?26[45]|hevc|dublado|legendado|dual)\b.*$",
    re.IGNORECASE,
)
_LANG_RE = re.compile(r"\.([A-Za-z]{2,3}(?:-[A-Za-z]{2,4})?)$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    server_key TEXT NOT NULL,
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    name_search TEXT NOT NULL,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    series_id TEXT NOT NULL,
    season INTEGER NOT NULL,
    episode INTEGER NOT NULL,
    label TEXT NOT NULL,
    subtitles TEXT NOT NULL,
    PRIMARY KEY (server_key, id)
);
CREATE INDEX IF NOT EXISTS files_series ON files (server_key, series_id);
"""


def basic(username: str, password: str) -> dict[str, str]:
    pair = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {pair}"}


@dataclass(frozen=True)
class Entry:
    path: str
    folder: bool
    size: int


class _Listing:
    """Lê um ``multistatus`` com o expat, sem montar a árvore."""

    def __init__(self) -> None:
        self.entries: list[tuple[str, bool, int]] = []
        self._text: list[str] | None = None
        self._href, self._folder, self._size = "", False, 0
        self.root = ""
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = self._refuse
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._chars
        self._parser = parser

    @staticmethod
    def _refuse(*_declaration: object) -> None:
        raise AddonFetchError(remote_http.INVALID)

    def _start(self, name: str, _attributes: object) -> None:
        self.root = self.root or name
        if name == "DAV: response":
            self._href, self._folder, self._size = "", False, 0
        elif name == "DAV: collection":
            self._folder = True
        elif name in {"DAV: href", "DAV: getcontentlength"}:
            self._text = []

    def _chars(self, data: str) -> None:
        if self._text is not None:
            self._text.append(data)

    def _end(self, name: str) -> None:
        if name == "DAV: response":
            self.entries.append((self._href, self._folder, self._size))
        if self._text is None:
            return
        value = "".join(self._text).strip()
        if name == "DAV: href":
            self._href, self._text = self._href or value, None
        elif name == "DAV: getcontentlength":
            self._size = int(value) if re.fullmatch(r"[0-9]{1,15}", value) else 0
            self._text = None

    def feed(self, raw: bytes) -> None:
        try:
            self._parser.Parse(raw, True)
        except (expat.ExpatError, ValueError) as exc:
            raise AddonFetchError(remote_http.INVALID) from exc
        if self.root != "DAV: multistatus":
            raise AddonFetchError(remote_http.INVALID)


def parse_listing(raw: bytes, root: str, folder: str) -> list[Entry]:
    """Filhos diretos de ``folder`` num ``multistatus``.

    ``root`` é o caminho da base do usuário e ``folder`` o da pasta lida abaixo
    dela, os dois decodificados. O ``href`` pode vir inteiro ou só com o
    caminho; o que não for filho direto da pasta pedida é descartado, então a
    resposta não leva a leitura para fora da base.
    """
    listing = _Listing()
    listing.feed(raw)
    prefix = root + folder
    found: list[Entry] = []
    for href, is_folder, size in listing.entries:
        try:
            path = unquote(urlsplit(href).path, errors="strict")
        except ValueError:
            continue
        name = path.removeprefix(prefix).rstrip("/")
        if (
            not path.startswith(prefix)
            or not name
            or "/" in name
            or name.startswith(".")
            or not name.isprintable()
            or len(folder + name) > _MAX_PATH
        ):
            continue
        found.append(Entry(folder + name, is_folder, size))
    return found


# -- nome de arquivo vira título --------------------------------------------------


def _spaced(stem: str) -> str:
    """``Um.Filme_2015`` com espaços; nome que já tem espaço fica como está."""
    return stem if " " in stem else re.sub(r"[._]+", " ", stem)


def movie_name(stem: str) -> str:
    """ "Nome (2015)", a forma que o casamento com o TMDB espera."""
    name = _spaced(stem)
    # O ano entre parênteses vale mais: "Blade Runner 2049 (2017)".
    year = _YEAR_RE.search(name)
    if year is None:
        years = [match for match in _LOOSE_YEAR_RE.finditer(name)]
        year = years[-1] if years else None
    if year and name[: year.start()].strip():
        return text(f"{name[: year.start()].strip(' -.')} ({year.group(1)})")
    return text(_RELEASE_RE.sub("", name).strip(" -.[(") or name)


def episode_of(path: str) -> tuple[str, int, int] | None:
    """``(série, temporada, episódio)`` pelo nome do arquivo ou da pasta."""
    *folders, file = path.split("/")
    match = _EPISODE_RE.match(file.rsplit(".", 1)[0])
    if match is None:
        return None
    series = _spaced(match["name"]).strip(" -.[(")
    if not series:
        # "Série/Season 01/S01E01.mkv": o nome está na pasta.
        named = [item for item in folders if item and not _SEASON_RE.match(item)]
        series = _spaced(named[-1]) if named else ""
    if not series:
        return None
    return (
        movie_name(series),
        int(match["s"] or match["s2"]),
        int(match["e"] or match["e2"]),
    )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


Connect = Callable[[], AbstractContextManager[sqlite3.Connection]]


class WebDavConnector:
    progress = False

    def __init__(
        self,
        client: remote_http.Client,
        credential: dict[str, Any],
        key: str,
        connect: Connect,
        artwork: Any = None,
    ) -> None:
        self.client = client
        self._key = key
        self._connect = connect
        self._artwork = artwork
        client.headers = (
            {"Authorization": f"Bearer {credential['token']}"}
            if credential.get("token")
            else basic(credential["username"], credential["password"])
            if credential.get("username")
            else {}
        )

    # -- leitura das pastas ------------------------------------------------------

    def _list(self, folder: str, deadline: float) -> list[Entry]:
        raw = self.client.request(
            "PROPFIND",
            "/" + quote(folder),
            deadline,
            headers={"Depth": "1", "Content-Type": "application/xml"},
            body=_PROPFIND,
            limit=XML_LIMIT,
            accept=(207,),
        )
        root = unquote(urlsplit(self.client.base).path) + "/"
        return parse_listing(raw, root, folder)

    def walk(self, seconds: float) -> tuple[list[Entry], bool]:
        """``(arquivos, cortado?)`` da base para baixo, em largura.

        Pasta ilegível ou que sumiu no meio é pulada; a base ilegível é falha.
        """
        deadline = self.client.deadline(seconds)
        files: list[Entry] = []
        pending = deque([("", 0)])
        read, cut = 0, False
        while pending:
            folder, depth = pending.popleft()
            if read >= MAX_FOLDERS or len(files) >= MAX_FILES:
                return files[:MAX_FILES], True
            read += 1
            try:
                entries = self._list(folder, deadline)
            except AddonFetchError as exc:
                if not folder or exc.category == "network":
                    raise
                if exc.category == "timeout":
                    return files, True
                cut = True
                continue
            for entry in entries:
                if not entry.folder:
                    files.append(entry)
                elif depth + 1 < MAX_DEPTH:
                    pending.append((entry.path + "/", depth + 1))
                else:
                    cut = True
        return files[:MAX_FILES], cut or len(files) > MAX_FILES

    def _rows(self, files: list[Entry]) -> Iterator[tuple[Any, ...]]:
        subtitles: dict[str, list[tuple[str, str]]] = {}
        for entry in files:
            stem, _dot, suffix = entry.path.rpartition(".")
            if f".{suffix.lower()}" not in _SUBTITLES:
                continue
            # "Filme.srt" e "Filme.pt-BR.srt" são do mesmo "Filme.mkv".
            lang = _LANG_RE.search(stem)
            subtitles.setdefault(stem, []).append((entry.path, "und"))
            if lang:
                subtitles.setdefault(stem[: lang.start()], []).append(
                    (entry.path, lang.group(1).lower())
                )
        for entry in files:
            if not entry.path.lower().endswith(_VIDEOS):
                continue
            stem = entry.path.rpartition(".")[0]
            label = text(entry.path.rsplit("/", 1)[-1], 200)
            found = episode_of(entry.path)
            name = found[0] if found else movie_name(stem.rsplit("/", 1)[-1])
            yield (
                self._key,
                _digest(entry.path),
                "episode" if found else "movie",
                name or label,
                _fold(name or label),
                entry.path,
                entry.size,
                _digest(_fold(name)) if found else "",
                found[1] if found else 0,
                found[2] if found else 0,
                label,
                json.dumps(subtitles.get(stem, [])),
            )

    def scan(
        self,
        current: Callable[[sqlite3.Connection], bool],
        seconds: float = SCAN_SECONDS,
    ) -> bool:
        """Refaz o índice; devolve se algum limite cortou a leitura.

        A transação só abre com a rede terminada: falha mantém o índice antigo.
        ``current`` diz, dentro dela, se a credencial usada ainda é a do servidor:
        a leitura da conta anterior não pode cair no índice da nova.
        """
        files, cut = self.walk(seconds)
        rows = list(self._rows(files))
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not current(connection):
                return cut
            connection.execute("DELETE FROM files WHERE server_key = ?", (self._key,))
            connection.executemany(
                f"INSERT OR IGNORE INTO files VALUES ({','.join('?' * 12)})", rows
            )
        return cut

    # -- contrato ------------------------------------------------------------------

    def _query(self, sql: str, *params: object) -> list[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute(sql, (self._key, *params)).fetchall()

    def check(self, seconds: float) -> ServerInfo:
        """Lê só a pasta da base: endereço e credencial valem?"""
        self._list("", self.client.deadline(seconds))
        return ServerInfo("WebDAV", "", ())

    def info(self, seconds: float) -> ServerInfo:
        kinds = {
            row["kind"]
            for row in self._query(
                "SELECT DISTINCT kind FROM files WHERE server_key = ?"
            )
        }
        found = []
        if "movie" in kinds:
            found.append(Library("filmes", "Filmes", ("movie",)))
        if "episode" in kinds:
            found.append(Library("series", "Séries", ("series",)))
        return ServerInfo("WebDAV", "", tuple(found))

    def _dressed(self, titles: list[Title], *, full: bool = False) -> list[Title]:
        """Capa (e, na ficha, sinopse) do TMDB; a página só lê o que há em cache."""
        if self._artwork is None or not titles:
            return titles
        kind = titles[0].type
        sheets = self._artwork.sheets(kind, [title.name for title in titles])
        dressed = []
        for title in titles:
            sheet = sheets.get(title.name)
            if sheet is None:
                if full:
                    self._artwork.request(kind, title.name)
                dressed.append(title)
                continue
            found = self._artwork.fields(sheet)
            dressed.append(
                Title(
                    ref=title.ref,
                    type=title.type,
                    name=title.name,
                    year=found.get("releaseInfo", ""),
                    overview=found.get("description", ""),
                    poster=found.get("poster", ""),
                    background=found.get("background", ""),
                    genres=tuple(found.get("genres", ())),
                    rating=found.get("imdbRating", ""),
                )
            )
        return dressed

    def catalog(
        self, library: str, kind: str, skip: int, search: str, seconds: float
    ) -> list[Title]:
        column, own = ("id", "movie") if kind == "movie" else ("series_id", "episode")
        rows = self._query(
            f"SELECT {column} ref, MIN(name) name FROM files WHERE server_key = ? "
            f"AND kind = ? AND instr(name_search, ?) > 0 GROUP BY {column} "
            "ORDER BY MIN(name_search), ref LIMIT ? OFFSET ?",
            own,
            _fold(search),
            PAGE_SIZE,
            skip,
        )
        return self._dressed([Title(row["ref"], kind, row["name"]) for row in rows])

    def title(self, kind: str, ref: str, seconds: float) -> Title | None:
        column = "id" if kind == "movie" else "series_id"
        rows = self._query(
            f"SELECT name FROM files WHERE server_key = ? AND {column} = ? LIMIT 1", ref
        )
        if not rows:
            return None
        return self._dressed([Title(ref, kind, rows[0]["name"])], full=True)[0]

    def episodes(self, ref: str, seconds: float) -> list[Episode]:
        rows = self._query(
            "SELECT MIN(id) id, MIN(label) label, season, episode FROM files "
            "WHERE server_key = ? AND series_id = ? GROUP BY season, episode "
            "ORDER BY season, episode LIMIT ?",
            ref,
            MAX_EPISODES,
        )
        return [
            Episode(row["id"], row["label"], row["season"], row["episode"])
            for row in rows
        ]

    def sources(self, ref: str, seconds: float) -> list[Source]:
        # Cópias do mesmo episódio (1080p e 720p) são fontes do mesmo título.
        rows = self._query(
            "SELECT other.* FROM files other JOIN files own "
            "ON own.server_key = other.server_key AND (own.id = other.id "
            "OR (own.kind = 'episode' AND own.series_id = other.series_id "
            "AND own.season = other.season AND own.episode = other.episode)) "
            "WHERE own.server_key = ? AND own.id = ? ORDER BY other.path",
            ref,
        )
        found = []
        for row in rows:
            suffix = "." + row["path"].rpartition(".")[2].lower()
            found.append(
                Source(
                    path="/" + quote(row["path"]),
                    filename=f"video{suffix}",
                    name="Arquivo",
                    detail=row["label"],
                    size=row["size"] or None,
                    web_ready=suffix in _WEB,
                    subtitles=tuple(
                        Subtitle("/" + quote(path), lang)
                        for path, lang in json.loads(row["subtitles"])
                    ),
                )
            )
        return found

    def report(self, playback: Playback, seconds: float) -> None:
        """Um servidor de arquivos não guarda progresso."""

    def close(self, seconds: float) -> None:
        """Nada a encerrar: a senha é do usuário, não uma sessão."""
