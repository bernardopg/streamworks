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
- A lista também pode chegar como arquivo (``POST /api/addons/lists/upload``);
  sem URL, ela só muda quando o arquivo é enviado de novo.
- Guia XMLTV da lista: o ``url-tvg`` do cabeçalho, o endereço que o usuário
  informou ou, na conta Xtream, o ``xmltv.php`` do painel. Ele se soma ao guia
  do servidor em ``/api/guide`` pelo ``tvg-id`` do canal.
- Catch-up da conta Xtream: canal com arquivo (``tv_archive`` do
  ``player_api.php``) lista os programas que já passaram, e cada um toca pela
  URL ``timeshift`` do painel.

Só biblioteca padrão: o contêiner de publicação não tem o pipeline.
"""

from __future__ import annotations

import calendar
import contextlib
import hashlib
import io
import itertools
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
import addon_fast
import addon_fetch
import addon_hub
import addon_list_formats
import addon_saimo
import addon_stalker
import cinema_sections
import fast_pluto
import hub_guide
from addon_contract import AddonContractError
from iptv_playback_headers import (
    playback_headers,
    sanitize_playback_headers,
    split_playback_url,
)

DB_NAME = "addon_lists.db"
BASE = "internal://lista"
ADDON_PREFIX = "lista."
KINDS = ("m3u", "xtream", "file", "saimo", "fast", "stalker")
#: Tipos experimentais: entram desabilitados e só falam com a origem, fora da
#: carga que o usuário pede, depois que ele habilita o addon.
EXPERIMENTAL = frozenset({"stalker"})
MAX_LISTS = 8
#: Uma conta Xtream real passou de 320 mil entradas e o acervo do Saimo de
#: 490 mil (2026-12-12); com 300 mil o fim da lista ficava de fora.
MAX_ITEMS = 600_000
#: Cada arquivo do endereço do Saimo (o maior tem perto de 1 MB).
SAIMO_FILE_MAX_BYTES = 16 * 1024 * 1024
#: Linhas guardadas para reconhecer o formato antes de ler o resto.
_SNIFF_LINES = 400
LIST_MAX_BYTES = 256 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 180.0
#: Ficha de um filme pedida ao painel na hora de abrir: não pode travar a tela.
INFO_TIMEOUT_SECONDS = 8.0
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
_CHANNEL_ID_RE = re.compile(r"lista:([a-f0-9]{10}):tv:([0-9a-f]{16})")
_CATCHUP_RE = re.compile(r"([0-9a-f]{16}):cu:(\d{9,11}):(\d{1,3})")
#: Id do stream na URL de um canal Xtream (``/live/u/p/123.ts`` ou ``/u/p/123``).
_STREAM_REF_RE = re.compile(r"/(\d{1,12})(?:\.[A-Za-z0-9]{1,5})?$")
GUIDE_MAX_BYTES = 96 * 1024 * 1024
GUIDE_TIMEOUT_SECONDS = 90.0
#: Até onde o catch-up olha para trás, qualquer que seja o arquivo do painel.
MAX_ARCHIVE_DAYS = 7
MAX_CATCHUP = 200
CATCHUP_WAIT_SECONDS = 15.0
_TVG_ID_LIMIT = 200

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
    last_error TEXT NOT NULL DEFAULT '',
    guide_url TEXT NOT NULL DEFAULT '',
    time_offset INTEGER NOT NULL DEFAULT 0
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
    tvg_id TEXT NOT NULL DEFAULT '',
    stream_ref TEXT NOT NULL DEFAULT '',
    archive_days INTEGER NOT NULL DEFAULT 0,
    label TEXT NOT NULL DEFAULT '',
    alts TEXT NOT NULL DEFAULT '[]',
    clear_keys TEXT NOT NULL DEFAULT '',
    drm TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (list_key, id)
);
CREATE TABLE IF NOT EXISTS details (
    list_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (list_key, kind, ref)
);
CREATE TABLE IF NOT EXISTS images (
    list_key TEXT NOT NULL,
    url TEXT NOT NULL,
    PRIMARY KEY (list_key, url)
);
CREATE INDEX IF NOT EXISTS images_url ON images(url);
CREATE INDEX IF NOT EXISTS items_kind ON items(list_key, kind, position);
CREATE INDEX IF NOT EXISTS items_series
    ON items(list_key, series_id, season, episode);
"""
#: Colunas que entraram depois da primeira versão do banco.
_MIGRATIONS = (
    ("lists", "guide_url", "TEXT NOT NULL DEFAULT ''"),
    ("lists", "time_offset", "INTEGER NOT NULL DEFAULT 0"),
    ("items", "tvg_id", "TEXT NOT NULL DEFAULT ''"),
    ("items", "stream_ref", "TEXT NOT NULL DEFAULT ''"),
    ("items", "archive_days", "INTEGER NOT NULL DEFAULT 0"),
    ("items", "label", "TEXT NOT NULL DEFAULT ''"),
    ("items", "alts", "TEXT NOT NULL DEFAULT '[]'"),
    ("items", "clear_keys", "TEXT NOT NULL DEFAULT ''"),
    ("items", "drm", "TEXT NOT NULL DEFAULT ''"),
)

#: Falha ao baixar a lista, em pt-BR. As mensagens dos addons não servem:
#: falam em "addon" e em ``http`` sem permissão, que para lista é aceito.
#: Como a origem aparece na descrição do addon.
_SOURCE_NAMES = {
    "xtream": "Conta Xtream",
    "saimo": "Lista do Saimo",
    "fast": "Canais FAST",
    "stalker": "Portal Stalker",
}
_ERRORS = {
    "blocked": "endereço da lista bloqueado (rede privada)",
    "timeout": "a lista demorou demais para baixar",
    "too_large": "a lista passou do limite de tamanho",
    "redirect": "o servidor da lista redirecionou vezes demais",
    "invalid": "a lista não tem canais reconhecidos",
    "fast_notice": fast_pluto.NOTICE,
    **{
        category: addon_fetch.ERROR_MESSAGES[category]
        for category in (
            addon_stalker.REFUSED,
            addon_stalker.INVALID,
            addon_stalker.SHORT_TOKEN,
        )
    },
}


def error_message(category: str) -> str:
    if category in {"http_401", "http_403"}:
        # Conta Xtream com senha errada ou vencida, ou lista com credencial na URL.
        return (
            "o servidor recusou o acesso: confira usuário e senha "
            f"(HTTP {category[5:]})"
        )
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


def list_label(name: object) -> str:
    """O nome da lista como fica gravado."""
    return addon_contract.clean_text(name, 60)


def stalker_url(portal: object, mac: object) -> str:
    """Endereço do portal e MAC, conferidos e juntos na coluna de URL."""
    parsed = urlsplit(list_url(portal))
    if parsed.query or parsed.fragment or parsed.username:
        raise AddonContractError("informe só o endereço do portal")
    address = addon_stalker.normalize_mac(mac)
    if not address:
        raise AddonContractError("MAC inválido: use o formato 00:1A:79:00:00:00")
    path = parsed.path or "/"
    return addon_stalker.account_url(
        f"{parsed.scheme}://{parsed.netloc}{path}", address
    )


def saimo_url(value: object) -> str:
    """O endereço-base de uma lista do Saimo, terminado em ``/``.

    Aceita a raiz (``https://lista.exemplo/``) ou um arquivo dela
    (``…/canais.txt``, ``…/indice.txt``): os arquivos são lidos pelo nome a
    partir da pasta.
    """
    parsed = urlsplit(list_url(value))
    if parsed.query or parsed.fragment or parsed.username:
        raise AddonContractError("informe só o endereço da lista do Saimo")
    folder = parsed.path if parsed.path.endswith("/") else parsed.path + "/"
    if folder.lower().endswith(".txt/"):
        folder = folder[: folder.rstrip("/").rfind("/") + 1]
    return list_url(f"{parsed.scheme}://{parsed.netloc}{folder}")


def _folder_url(url: str) -> bool:
    """A URL aponta para uma pasta (sem arquivo nem consulta)?"""
    parsed = urlsplit(url)
    return not parsed.query and (not parsed.path or parsed.path.endswith("/"))


def xtream_account(url: str) -> tuple[str, str, str] | None:
    """``(raiz, usuário, senha)`` da lista de uma conta Xtream, ou ``None``."""
    parsed = urlsplit(url)
    if not parsed.path.endswith("/get.php"):
        return None
    query = dict(parse_qsl(parsed.query))
    user, secret = query.get("username", ""), query.get("password", "")
    if not user or not secret:
        return None
    return f"{parsed.scheme}://{parsed.netloc}", user, secret


def xtream_guide_url(url: str) -> str:
    """O guia XMLTV que o painel publica para a conta (``xmltv.php``)."""
    account = xtream_account(url)
    if account is None:
        return ""
    root, user, secret = account
    return (
        f"{root}/xmltv.php?username={quote(user, safe='')}"
        f"&password={quote(secret, safe='')}"
    )


def _first_guide(value: str | None) -> str:
    """O primeiro endereço ``http(s)`` de um ``url-tvg`` (às vezes vem uma lista)."""
    for candidate in re.split(r"[,\s]+", value or ""):
        try:
            return list_url(candidate)
        except AddonContractError:
            continue
    return ""


def guide_url(value: object) -> str:
    """Endereço do guia XMLTV que o usuário informou (vazio é aceito)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return ""
    try:
        return list_url(value)
    except AddonContractError as exc:
        raise AddonContractError("endereço do guia inválido") from exc


def _image(value: object) -> str:
    """Capa ou logo da lista: ``https`` ou ``http`` (esta sai pelo proxy)."""
    if not isinstance(value, str) or len(value) >= 1000:
        return ""
    text = value.strip()
    if re.search(r"[\x00-\x20\x7f]", text):
        return ""
    return text if text.startswith(("https://", "http://")) else ""


def _people(value: object) -> list[str]:
    """Nomes de um campo de elenco ou direção do painel ("A, B, C")."""
    if not isinstance(value, str):
        return []
    names = [addon_contract.clean_text(name, 80) for name in value.split(",")]
    return [name for name in names if name][:12]


def _xtream_details(row: dict[str, Any]) -> dict[str, Any]:
    """Campos de ficha de uma linha da API Xtream, já no nome do protocolo."""
    details: dict[str, Any] = {}
    plot = addon_contract.clean_text(row.get("plot") or row.get("description"), 2000)
    if plot:
        details["description"] = plot
    released = str(
        row.get("releaseDate")
        or row.get("release_date")
        or row.get("releasedate")
        or row.get("year")
        or ""
    )
    year = re.search(r"(19|20)\d{2}", released)
    if year:
        details["releaseInfo"] = year.group(0)
    try:
        rating = float(row.get("rating") or 0)
    except (TypeError, ValueError):
        rating = 0.0
    if 0 < rating <= 10:
        details["imdbRating"] = f"{rating:.1f}"
    genres = _people(row.get("genre"))
    if genres:
        details["genres"] = genres[:6]
    for field, source in (
        ("cast", "cast"),
        ("cast", "actors"),
        ("director", "director"),
    ):
        people = _people(row.get(source))
        if people and field not in details:
            details[field] = people
    poster = row.get("cover") or row.get("movie_image") or row.get("stream_icon")
    if _image(poster):
        details["poster"] = _image(poster)
    backdrop = row.get("backdrop_path")
    if isinstance(backdrop, list) and backdrop:
        backdrop = backdrop[0]
    if _image(backdrop):
        details["background"] = _image(backdrop)
    return details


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


def parse_m3u(
    lines: Iterable[str], header: dict[str, str] | None = None
) -> Iterator[dict[str, Any]]:
    """Itens de uma lista M3U, um por vez, sem montar a lista na memória.

    Linha que não é ``#EXTINF`` seguida de URL ``http(s)`` é ignorada: lista
    de usuário vem com cabeçalho de painel, linhas em branco e lixo.
    ``header`` recebe os atributos do ``#EXTM3U`` (``url-tvg``, ``x-tvg-url``).
    """
    pending: tuple[dict[str, str], str] | None = None
    extra: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTM3U"):
            if header is not None:
                header.update(_extinf(line)[0])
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
        item = _build_item(
            name=addon_contract.clean_text(title, 200)
            or addon_contract.clean_text(attrs.get("tvg-name"), 200),
            url=url,
            group=attrs.get("group-title"),
            logo=attrs.get("tvg-logo", ""),
            headers=playback_headers([*extra, *annotated]),
            clear_keys=_kodi_clear_keys(extra),
            tvg_id=attrs.get("tvg-id"),
            archive=attrs.get("catchup-days") or attrs.get("tvg-rec") or "",
        )
        if item is not None:
            item["drm"] = _kodi_drm(extra)
            yield item


_KODI_LICENSE = "#KODIPROP:inputstream.adaptive.license_"


def _kodi_clear_keys(extra: Iterable[str]) -> dict[str, str]:
    """ClearKey de uma entrada M3U no formato do Kodi (ADD-18).

    ``license_type=clearkey`` (ou ``org.w3.clearkey``) com
    ``license_key=KID:CHAVE``. Licença por URL (Widevine) não é ClearKey.
    """
    kind = key = ""
    for line in extra:
        if not line.startswith(_KODI_LICENSE):
            continue
        name, _, value = line[len(_KODI_LICENSE) :].partition("=")
        if name == "type":
            kind = value.strip().lower()
        elif name == "key":
            key = value.strip()
    if kind not in {"clearkey", "org.w3.clearkey"}:
        return {}
    return addon_contract.parse_clear_key(key)


_DRM_NAMES = {
    "com.widevine.alpha": "Widevine",
    "widevine": "Widevine",
    "com.microsoft.playready": "PlayReady",
    "playready": "PlayReady",
}


def _kodi_drm(extra: Iterable[str]) -> str:
    """Nome do DRM com servidor de licença que a entrada declara, ou vazio."""
    for line in extra:
        if line.startswith(f"{_KODI_LICENSE}type="):
            return _DRM_NAMES.get(line.split("=", 1)[1].strip().lower(), "")
    return ""


def _build_item(
    *,
    name: str,
    url: str,
    group: object = "",
    logo: str = "",
    headers: dict[str, str] | None = None,
    tvg_id: object = "",
    archive: str = "",
    clear_keys: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Um item da lista: decide canal, filme ou episódio pela URL e pelo nome."""
    if not name or len(url) > _MAX_URL:
        return None
    path = urlsplit(url).path.lower()
    episode = None
    kind = "tv"
    if "/series/" in path or "/movie/" in path or path.endswith(_VIDEO_SUFFIXES):
        episode = _EPISODE_RE.match(name)
        kind = "episode" if episode else "movie"
    # O id do stream no painel: catch-up do canal e ficha do filme (ADD-16).
    ref = _STREAM_REF_RE.search(urlsplit(url).path) if kind != "episode" else None
    item: dict[str, Any] = {
        "id": _digest(url),
        "kind": kind,
        "name": name,
        "grp": addon_contract.clean_text(group, 80),
        "logo": _image(logo),
        "url": url,
        "headers": headers or {},
        "clear_keys": clear_keys or {},
        "series_id": "",
        "series": "",
        "season": None,
        "episode": None,
        "tvg_id": addon_contract.clean_text(tvg_id, _TVG_ID_LIMIT),
        "stream_ref": ref.group(1) if ref else "",
        "archive_days": min(int(archive), MAX_ARCHIVE_DAYS) if archive.isdigit() else 0,
    }
    if episode:
        series = addon_contract.clean_text(episode.group("name"), 200)
        item.update(
            series=series,
            series_id=_digest(_fold(series)),
            season=int(episode.group("season")),
            episode=int(episode.group("episode")),
        )
    return item


def _format_items(entries: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Itens das entradas de ``addon_list_formats`` (XSPF, PLS, JSON)."""
    for entry in entries:
        if re.search(r"[\x00-\x20\x7f]", entry["url"]):
            continue
        # A lista em JSON pode trazer surrogate isolado, que o SQLite recusa.
        if not addon_contract.encodable(entry):
            continue
        item = _build_item(
            name=addon_contract.clean_text(entry["name"], 200),
            url=entry["url"],
            group=entry["group"],
            logo=entry["logo"],
            headers=sanitize_playback_headers(entry["headers"]),
            tvg_id=entry["tvg_id"],
        )
        if item is not None:
            yield item


class ListStore:
    """As listas do usuário: banco, releitura e respostas do protocolo."""

    def __init__(
        self,
        data_dir: Path,
        *,
        download: Downloader | None = None,
        clock: Callable[[], float] = time.time,
        start_thread: Callable[[Callable[[], None]], None] | None = None,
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
        #: Ids dos addons habilitados (o registro é quem sabe). Sem isso, um
        #: provedor experimental conta como desligado.
        self.enabled: Callable[[], Iterable[str]] = tuple
        #: Sessão (token) de cada portal Stalker, só em memória.
        self._portals: dict[str, tuple[str, addon_stalker.Portal]] = {}
        self._start_thread = start_thread
        # Guias das listas: agora/depois de todos os canais e, à parte, os dias
        # passados só dos canais com catch-up (a janela longa pesa).
        #: ADD-17: fichas do TMDB para título sem arte (``addon_list_artwork``).
        #: Quem tem o pipeline por perto (o Control Room) preenche.
        self.artwork: Any = None
        self._now_guide: hub_guide.GuideIndex | None = None
        self._archive_guide: hub_guide.GuideIndex | None = None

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
                    for table, column, definition in _MIGRATIONS:
                        present = {
                            row[1]
                            for row in setup.execute(f"PRAGMA table_info({table})")
                        }
                        if column not in present:
                            setup.execute(
                                f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                            )
                    setup.commit()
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

    def experimental(self, key: str) -> bool:
        row = self._row(key)
        return row is not None and row["kind"] in EXPERIMENTAL

    def public(self) -> dict[str, dict[str, Any]]:
        """Por id de addon: tipo, contagens e saúde. Nunca a URL."""
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM lists").fetchall()
            archive = dict(
                connection.execute(
                    "SELECT list_key, COUNT(*) FROM items WHERE kind = 'tv' "
                    "AND archive_days > 0 GROUP BY list_key"
                ).fetchall()
            )
        return {
            self.addon_id(row["key"]): {
                "kind": row["kind"],
                "live": row["live"],
                "movies": row["movies"],
                "series": row["series"],
                "refreshed_at": row["refreshed_at"],
                "error": error_message(row["last_error"]) if row["last_error"] else "",
                # Só se há guia: o endereço leva a credencial da conta.
                "guide": bool(row["guide_url"]),
                "catchup": archive.get(row["key"], 0),
            }
            for row in rows
        }

    # -- carga --------------------------------------------------------------

    def _new(self, kind: object, name: object, url: str, guide: str) -> str:
        if kind not in KINDS:
            raise AddonContractError("tipo de lista desconhecido")
        label = list_label(name)
        if not label:
            raise AddonContractError("dê um nome à lista")
        if not addon_contract.encodable(label):
            raise AddonContractError("nome da lista com caractere inválido")
        with self._connect() as connection:
            count = connection.execute("SELECT COUNT(*) FROM lists").fetchone()[0]
        if count >= MAX_LISTS:
            raise AddonContractError(f"limite de {MAX_LISTS} listas")
        key = secrets.token_hex(5)
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO lists (key, kind, name, url, created_at, guide_url) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (key, kind, label, url, int(self._clock()), guide),
            )
        return key

    def add_file(self, name: object, raw: BinaryIO, guide: str = "") -> str:
        """Guarda uma lista enviada como arquivo; devolve a chave."""
        key = self._new("file", name, "", guide)
        try:
            self._store(key, raw)
            self._index_images(key)
            self.guide_dirty()
        except BaseException:
            self.forget(self.addon_id(key))
            raise
        return key

    def add(self, kind: object, name: object, url: str, guide: str = "") -> str:
        """Baixa e guarda uma lista nova; devolve a chave. Falha não deixa nada."""
        if kind == "file":
            raise AddonContractError("lista por arquivo vai pelo envio do arquivo")
        # A conta Xtream publica o próprio guia; o usuário pode trocar.
        key = self._new(kind, name, url, guide or xtream_guide_url(url))
        try:
            self._load(key, url)
        except addon_fetch.AddonFetchError as exc:
            self.forget(self.addon_id(key))
            raise AddonContractError(error_message(exc.category)) from exc
        except BaseException:
            # Qualquer falha: a linha guarda a credencial e, sem addon, ocuparia
            # uma vaga que o usuário não tem como remover.
            self.forget(self.addon_id(key))
            raise
        return key

    def reload(self, key: str) -> None:
        """Relê a lista. Se falhar, o conteúdo anterior fica e o erro é guardado."""
        row = self._row(key)
        if row is None:
            raise AddonContractError("lista não encontrada")
        if row["kind"] == "file":
            raise AddonContractError(
                "lista enviada por arquivo: envie o arquivo de novo para atualizar"
            )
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
        row = self._row(key)
        if row is not None and row["kind"] == "fast":
            self._load_fast(key, url)
            self.guide_dirty()
            return
        if row is not None and row["kind"] == "saimo":
            self._load_saimo(key, url)
            self._index_images(key)
            self.guide_dirty()
            return
        if row is not None and row["kind"] == "stalker":
            self._load_stalker(key, url)
            self._index_images(key)
            self.guide_dirty()
            return
        with tempfile.TemporaryFile() as raw:
            self._download(
                url, raw, limit=LIST_MAX_BYTES, timeout=DOWNLOAD_TIMEOUT_SECONDS
            )
            raw.seek(0)
            self._store(key, raw)
        account = xtream_account(url)
        if account is not None:
            self._xtream_enrich(key, account)
        self._index_images(key)
        self.guide_dirty()

    @staticmethod
    def _xtream_api(account: tuple[str, str, str]) -> str:
        root, user, secret = account
        return (
            f"{root}/player_api.php?username={quote(user, safe='')}"
            f"&password={quote(secret, safe='')}"
        )

    def _xtream_rows(self, base: str, action: str) -> Iterator[dict[str, Any]]:
        """Objetos de uma lista da API, lidos um a um (a resposta passa de 10 MB)."""
        with tempfile.TemporaryFile() as raw:
            self._download(
                f"{base}&action={action}",
                raw,
                limit=LIST_MAX_BYTES,
                timeout=DOWNLOAD_TIMEOUT_SECONDS,
            )
            raw.seek(0)
            for row in addon_list_formats.iter_json_rows(raw):
                if isinstance(row, dict):
                    yield row

    def _xtream_enrich(self, key: str, account: tuple[str, str, str]) -> None:
        """O que a lista ``m3u_plus`` não traz e a API do painel sabe (ADD-16).

        A lista continua sendo a origem dos itens (as URLs estão nela); a API
        completa: arquivo (catch-up) e id de guia de cada canal, sinopse e
        elenco das séries, ano e nota dos filmes. Cada pedido falha sozinho:
        sem a API, a conta segue tocando como lista.
        """
        base = self._xtream_api(account)
        self._xtream_clock(key, base)
        for step in (self._xtream_live, self._xtream_series, self._xtream_movies):
            try:
                step(key, base)
            except (
                addon_fetch.AddonFetchError,
                AddonContractError,
                ValueError,
                UnicodeDecodeError,
            ):
                continue

    def _xtream_live(self, key: str, base: str) -> None:
        """Dias de arquivo e id de guia (``epg_channel_id``) de cada canal."""
        archive: list[tuple[int, str, str]] = []
        guide: list[tuple[str, str, str]] = []
        for stream in self._xtream_rows(base, "get_live_streams"):
            ref = str(stream.get("stream_id", ""))
            if not ref.isdigit():
                continue
            channel = addon_contract.clean_text(
                stream.get("epg_channel_id"), _TVG_ID_LIMIT
            )
            if channel:
                guide.append((channel, key, ref))
            if str(stream.get("tv_archive")) != "1":
                continue
            try:
                days = int(stream.get("tv_archive_duration") or 0)
            except (TypeError, ValueError):
                days = 0
            if days > 0:
                archive.append((min(days, MAX_ARCHIVE_DAYS), key, ref))
        with self._connect() as connection:
            connection.executemany(
                "UPDATE items SET archive_days = ? WHERE list_key = ? "
                "AND kind = 'tv' AND stream_ref = ?",
                archive,
            )
            # O ``tvg-id`` da lista vale mais: é o que o usuário vê no arquivo.
            connection.executemany(
                "UPDATE items SET tvg_id = ? WHERE list_key = ? AND kind = 'tv' "
                "AND stream_ref = ? AND tvg_id = ''",
                guide,
            )

    def _save_details(
        self, key: str, kind: str, rows: Iterable[tuple[str, dict[str, Any]]]
    ) -> None:
        """Troca os detalhes de um tipo numa transação; sem linhas, nada muda."""
        with self._connect() as connection:
            batch = [
                (key, kind, ref, json.dumps(data, ensure_ascii=False))
                for ref, data in rows
                if ref and data
            ]
            if not batch:
                return
            connection.execute(
                "DELETE FROM details WHERE list_key = ? AND kind = ?", (key, kind)
            )
            connection.executemany(
                "INSERT OR IGNORE INTO details (list_key, kind, ref, data) "
                "VALUES (?, ?, ?, ?)",
                batch,
            )

    def _xtream_series(self, key: str, base: str) -> None:
        """Sinopse, elenco, gênero, ano e capa de cada série (``get_series``).

        A série da lista vem do nome do episódio; casa com a do painel pelo
        nome sem acento nem caixa.
        """

        def rows() -> Iterator[tuple[str, dict[str, Any]]]:
            for row in self._xtream_rows(base, "get_series"):
                name = _fold(addon_contract.clean_text(row.get("name"), 200))
                if name:
                    yield _digest(name), _xtream_details(row)

        self._save_details(key, "series", rows())

    def _xtream_movies(self, key: str, base: str) -> None:
        """Ano e nota de cada filme (``get_vod_streams``); a sinopse vem na ficha."""
        self._save_details(
            key,
            "movie",
            (
                (str(row.get("stream_id", "")), _xtream_details(row))
                for row in self._xtream_rows(base, "get_vod_streams")
                if str(row.get("stream_id", "")).isdigit()
            ),
        )

    def _index_images(self, key: str) -> None:
        """Refaz o índice das imagens ``http`` da lista (ADD-17).

        O proxy de imagens do servidor só busca URL que está aqui: sem isso
        ele seria um proxy aberto. Imagem ``https`` a tela carrega direto.
        """
        with self._connect() as connection:
            connection.execute("DELETE FROM images WHERE list_key = ?", (key,))
            connection.execute(
                "INSERT OR IGNORE INTO images (list_key, url) SELECT DISTINCT "
                "list_key, logo FROM items WHERE list_key = ? AND logo LIKE 'http://%'",
                (key,),
            )
            for field in ("poster", "background"):
                connection.execute(
                    "INSERT OR IGNORE INTO images (list_key, url) SELECT DISTINCT "
                    f"list_key, json_extract(data, '$.{field}') FROM details "
                    f"WHERE list_key = ? AND json_extract(data, '$.{field}') "
                    "LIKE 'http://%'",
                    (key,),
                )

    def image_allowed(self, url: str) -> bool:
        """A imagem ``http`` é de alguma lista do usuário?"""
        if not url.startswith("http://"):
            return False
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM images WHERE url = ? LIMIT 1", (url,)
            ).fetchone()
        return row is not None

    def _details(self, key: str, kind: str, ref: str) -> dict[str, Any]:
        if not ref:
            return {}
        with self._connect() as connection:
            row = connection.execute(
                "SELECT data FROM details WHERE list_key = ? AND kind = ? AND ref = ?",
                (key, kind, ref),
            ).fetchone()
        return json.loads(row["data"]) if row else {}

    def _movie_details(self, key: str, ref: str) -> dict[str, Any]:
        """Detalhes do filme; a sinopse é pedida ao painel na primeira ficha."""
        details = self._details(key, "movie", ref)
        listing = self._row(key)
        account = xtream_account(listing["url"]) if listing is not None else None
        if not ref or account is None or details.get("full"):
            return details
        try:
            with tempfile.TemporaryFile() as raw:
                self._download(
                    f"{self._xtream_api(account)}&action=get_vod_info&vod_id={ref}",
                    raw,
                    limit=1024 * 1024,
                    timeout=INFO_TIMEOUT_SECONDS,
                )
                raw.seek(0)
                payload = json.load(raw)
        except (addon_fetch.AddonFetchError, ValueError, UnicodeDecodeError):
            return details
        info = payload.get("info") if isinstance(payload, dict) else None
        # ``full`` marca a ficha já pedida, mesmo vazia: não se pede de novo.
        details = {
            **details,
            **(_xtream_details(info) if isinstance(info, dict) else {}),
            "full": True,
        }
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO details (list_key, kind, ref, data) "
                "VALUES (?, 'movie', ?, ?)",
                (key, ref, json.dumps(details, ensure_ascii=False)),
            )
            for field in ("poster", "background"):
                if str(details.get(field, "")).startswith("http://"):
                    connection.execute(
                        "INSERT OR IGNORE INTO images (list_key, url) VALUES (?, ?)",
                        (key, details[field]),
                    )
        return details

    def _xtream_clock(self, key: str, base: str) -> None:
        """Diferença entre o relógio do painel e o UTC, para a URL do catch-up.

        A URL ``timeshift`` leva o horário no fuso do painel; a API diz a hora
        local dele em ``server_info.time_now``. Arredonda a 15 minutos.
        """
        try:
            with tempfile.TemporaryFile() as raw:
                self._download(base, raw, limit=1024 * 1024, timeout=30.0)
                raw.seek(0)
                info = json.load(raw)
            local = time.strptime(
                str(info["server_info"]["time_now"]), "%Y-%m-%d %H:%M:%S"
            )
        except (addon_fetch.AddonFetchError, ValueError, KeyError, TypeError):
            return
        offset = calendar.timegm(local) - self._clock()
        rounded = int(round(offset / 900.0)) * 900
        if abs(rounded) <= 14 * 3600:
            with self._connect() as connection:
                connection.execute(
                    "UPDATE lists SET time_offset = ? WHERE key = ?", (rounded, key)
                )

    def _saimo_file(self, base: str, name: str) -> list[str] | None:
        """Linhas de um arquivo do endereço do Saimo; ``None`` se ele não existe."""
        with tempfile.TemporaryFile() as raw:
            try:
                self._download(
                    f"{base}{name}",
                    raw,
                    limit=SAIMO_FILE_MAX_BYTES,
                    timeout=DOWNLOAD_TIMEOUT_SECONDS,
                )
            except addon_fetch.AddonFetchError as exc:
                if exc.category == "http_404":
                    return None
                raise
            raw.seek(0)
            return raw.read().decode("utf-8", "replace").splitlines()

    def _playlist(self, url: str) -> str:
        buffer = io.BytesIO()
        self._download(url, buffer, limit=fast_pluto.PLAYLIST_BYTES, timeout=10.0)
        return buffer.getvalue().decode("utf-8", "replace")

    def _load_fast(self, key: str, url: str) -> None:
        """Canais FAST direto da origem (``addon_fast``, ADD-20)."""
        if addon_fast.provider(url) != addon_fast.PLUTO:
            raise AddonContractError("provedor FAST desconhecido")
        with fast_pluto.catalog_rows(
            self._download, self._clock(), timeout=DOWNLOAD_TIMEOUT_SECONDS
        ) as rows:
            channels = list(addon_fast.parse_pluto(rows))
        if fast_pluto.only_notice(self._playlist, (item["url"] for item in channels)):
            raise addon_fetch.AddonFetchError("fast_notice")
        self._save(key, channels, {})
        with self._connect() as connection:
            # O guia vem da mesma origem; o endereço interno diz qual.
            connection.execute(
                "UPDATE lists SET guide_url = ? WHERE key = ?", (url, key)
            )

    def _load_saimo(self, key: str, base: str) -> None:
        """Baixa e converte o endereço do Saimo (``addon_saimo``).

        São perto de 190 arquivos.
        """
        self._spool(key, addon_saimo.items(lambda name: self._saimo_file(base, name)))

    def _portal(self, key: str, url: str) -> addon_stalker.Portal:
        """A sessão do portal da lista; o token serve à carga, ao link e ao guia."""
        with self._lock:
            known = self._portals.get(key)
            if known is None or known[0] != url:
                known = (url, addon_stalker.Portal(url, self._download))
                self._portals[key] = known
            return known[1]

    def _load_stalker(self, key: str, url: str) -> None:
        """Canais do portal (``addon_stalker``) e se ele tem guia."""
        portal = self._portal(key, url)

        def items() -> Iterator[dict[str, Any]]:
            for item in portal.channels(
                key, max_items=MAX_ITEMS, max_bytes=LIST_MAX_BYTES
            ):
                yield {**item, "logo": _image(item["logo"])}

        self._spool(key, items())
        try:
            guide = portal.has_guide()
        except addon_fetch.AddonFetchError:
            return  # sem guia os canais tocam; vale o que já se sabia dele
        with self._connect() as connection:
            connection.execute(
                "UPDATE lists SET guide_url = ? WHERE key = ?",
                (f"{addon_stalker.GUIDE_BASE}{key}" if guide else "", key),
            )

    def _portal_guide(self, key: str) -> bytes:
        """XMLTV do portal, pedido na hora de montar o índice de guia."""
        row = self._row(key)
        if row is None:
            raise addon_fetch.AddonFetchError("invalid")
        with self._connect() as connection:
            channels = connection.execute(
                "SELECT stream_ref, tvg_id FROM items WHERE list_key = ? "
                "ORDER BY position",
                (key,),
            ).fetchall()
        return self._portal(key, row["url"]).xmltv(
            (channel["stream_ref"], channel["tvg_id"]) for channel in channels
        )

    def _portal_streams(self, listing: sqlite3.Row, own: str) -> dict[str, Any] | None:
        """O stream de um canal do portal, com o link criado agora."""
        with self._connect() as connection:
            item = connection.execute(
                "SELECT name, url FROM items WHERE list_key = ? AND kind = 'tv' "
                "AND id = ?",
                (listing["key"], own),
            ).fetchone()
        if item is None:
            return None
        try:
            url = self._portal(listing["key"], listing["url"]).link(item["url"])
        except addon_fetch.AddonFetchError as exc:
            if exc.category != addon_stalker.NO_LINK:
                raise
            # Canal fora do ar não é falha do portal: não conta para a pausa.
            return {"streams": []}
        return {
            "streams": [
                {
                    "url": url,
                    "name": listing["name"],
                    "title": item["name"],
                    "behaviorHints": {"notWebReady": True, "expires": True},
                }
            ]
        }

    def _spool(self, key: str, items: Iterable[dict[str, Any]]) -> None:
        """Guarda itens que chegam da rede aos poucos.

        Vão antes para um arquivo temporário, uma linha JSON cada: a transação
        do banco só abre com a rede terminada, e quem lê não espera o download.
        """
        with tempfile.TemporaryFile() as spool:
            for item in items:
                spool.write(json.dumps(item, ensure_ascii=False).encode("utf-8"))
                spool.write(b"\n")
            spool.seek(0)
            self._save(key, (json.loads(line) for line in spool), {})

    def _store(self, key: str, raw: BinaryIO) -> None:
        """Guarda a lista de ``raw`` (arquivo posicionável), no formato que for.

        O formato sai do começo do arquivo: gzip é aberto antes para um
        temporário e reconhecido de novo; XSPF, PLS e JSON têm leitor próprio
        (``addon_list_formats``); o ``canais.txt`` do Saimo é reconhecido pela
        primeira linha útil; o resto segue como M3U.
        """
        start = raw.tell()
        kind = addon_list_formats.sniff(raw.read(512))
        raw.seek(start)
        if kind == addon_list_formats.GZIP:
            with tempfile.TemporaryFile() as opened:
                addon_list_formats.gunzip(raw, opened, LIST_MAX_BYTES)
                opened.seek(0)
                if addon_list_formats.sniff(opened.read(2)) == addon_list_formats.GZIP:
                    raise AddonContractError("lista compactada duas vezes: recusada")
                opened.seek(0)
                self._store(key, opened)
            return
        if kind == addon_list_formats.XSPF:
            self._save(key, _format_items(addon_list_formats.parse_xspf(raw)), {}, kind)
            return
        if kind == addon_list_formats.JSON:
            self._save(key, _format_items(addon_list_formats.parse_json(raw)), {}, kind)
            return
        # ``readline`` com teto: um arquivo sem quebra de linha não vira uma
        # linha de 256 MB na memória.
        lines: Iterator[str] = (
            chunk.decode("utf-8", "replace")
            for chunk in iter(lambda: raw.readline(_MAX_LINE), b"")
        )
        if kind == addon_list_formats.PLS:
            self._save(
                key, _format_items(addon_list_formats.parse_pls(lines)), {}, kind
            )
            return
        head = list(itertools.islice(lines, _SNIFF_LINES))
        lines = itertools.chain(head, lines)
        header: dict[str, str] = {}
        if addon_saimo.looks_like_channels(head):
            self._save(key, addon_saimo.parse_channels(lines), header)
        else:
            self._save(key, parse_m3u(lines, header), header)

    def _save(
        self,
        key: str,
        items: Iterable[dict[str, Any]],
        header: dict[str, str],
        fmt: str = "",
    ) -> None:
        """Troca os itens da lista numa transação; lista vazia desfaz tudo."""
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
                    "season, episode, position, tvg_id, stream_ref, archive_days, "
                    "label, alts, clear_keys, drm) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    batch,
                )
                batch.clear()

            for item in items:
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
                        item["tvg_id"],
                        item["stream_ref"],
                        item["archive_days"],
                        item.get("label", ""),
                        json.dumps(item.get("alts", []), ensure_ascii=False),
                        json.dumps(item["clear_keys"])
                        if item.get("clear_keys")
                        else "",
                        item.get("drm", ""),
                    )
                )
                if len(batch) >= _BATCH:
                    flush()
            flush()
            if position == 0:
                # A exceção desfaz o DELETE: lista vazia (painel fora do ar
                # devolvendo HTML) não apaga o que já tocava.
                label = addon_list_formats.LABELS.get(fmt)
                raise AddonContractError(
                    f"a lista {label} não tem entradas com nome e URL http(s)"
                    if label
                    else "a lista não tem canais reconhecidos"
                )
            connection.execute(
                "UPDATE lists SET refreshed_at = ?, live = ?, movies = ?, "
                "series = ?, last_error = '' WHERE key = ?",
                (int(self._clock()), counts["tv"], counts["movie"], len(series), key),
            )
            # Guia anunciado pela própria lista, se o usuário não deu outro.
            announced = _first_guide(header.get("url-tvg") or header.get("x-tvg-url"))
            if announced:
                connection.execute(
                    "UPDATE lists SET guide_url = ? WHERE key = ? AND guide_url = ''",
                    (announced, key),
                )

    def forget(self, addon_id: object) -> bool:
        """Apaga a lista, os itens e a URL com a credencial."""
        key = self.key_of(addon_id)
        if not key:
            return False
        with self._connect() as connection:
            connection.execute("DELETE FROM items WHERE list_key = ?", (key,))
            connection.execute("DELETE FROM details WHERE list_key = ?", (key,))
            connection.execute("DELETE FROM images WHERE list_key = ?", (key,))
            removed = connection.execute(
                "DELETE FROM lists WHERE key = ?", (key,)
            ).rowcount
        with self._lock:
            self._portals.pop(key, None)
        self.guide_dirty()
        return bool(removed)

    def _refresh_if_stale(self, row: sqlite3.Row) -> None:
        key = row["key"]
        if (
            row["kind"] == "file"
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
            except AddonContractError:
                pass  # o erro ficou em ``last_error``; a lista antiga segue
            finally:
                with self._lock:
                    self._reloading.discard(key)

        threading.Thread(target=work, name="addon-list-reload", daemon=True).start()

    # -- guia ---------------------------------------------------------------

    def _guide_fetch(self, url: str) -> bytes:
        if addon_fast.provider(url) == addon_fast.PLUTO:
            # A programação do provedor FAST vira XMLTV na hora.
            with fast_pluto.catalog_rows(
                self._download, self._clock(), timeout=GUIDE_TIMEOUT_SECONDS
            ) as rows:
                return addon_fast.pluto_xmltv(rows)
        if url.startswith(addon_stalker.GUIDE_BASE):
            return self._portal_guide(url[len(addon_stalker.GUIDE_BASE) :])
        buffer = io.BytesIO()
        self._download(
            url, buffer, limit=GUIDE_MAX_BYTES, timeout=GUIDE_TIMEOUT_SECONDS
        )
        return buffer.getvalue()

    def _guide_urls(self) -> list[str]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT guide_url, key, kind FROM lists WHERE guide_url <> '' "
                "GROUP BY guide_url ORDER BY MIN(created_at)"
            ).fetchall()
        enabled = set(self.enabled())
        return [
            row["guide_url"]
            for row in rows
            if row["kind"] not in EXPERIMENTAL or self.addon_id(row["key"]) in enabled
        ]

    def _guide_ids(self, archive: bool) -> list[str]:
        sql = "SELECT DISTINCT tvg_id FROM items WHERE kind = 'tv' AND tvg_id <> ''"
        if archive:
            sql += " AND archive_days > 0"
        with self._connect() as connection:
            return [row[0] for row in connection.execute(sql).fetchall()]

    def _guides(self) -> tuple[hub_guide.GuideIndex, hub_guide.GuideIndex]:
        """Os dois índices, criados no primeiro uso.

        Sem canal com ``tvg-id`` não há guia a baixar: um índice sem canais
        pedidos aceitaria o guia inteiro na memória.
        """
        with self._lock:
            if self._now_guide is None or self._archive_guide is None:
                self._now_guide = hub_guide.GuideIndex(
                    lambda: self._guide_urls() if self._guide_ids(False) else [],
                    lambda: self._guide_ids(False),
                    fetch=self._guide_fetch,
                    clock=self._clock,
                    start_thread=self._start_thread,
                )
                self._archive_guide = hub_guide.GuideIndex(
                    lambda: self._guide_urls() if self._guide_ids(True) else [],
                    lambda: self._guide_ids(True),
                    fetch=self._guide_fetch,
                    clock=self._clock,
                    start_thread=self._start_thread,
                    window_before=MAX_ARCHIVE_DAYS * 86400,
                    window_after=0,
                )
            return self._now_guide, self._archive_guide

    def guide_dirty(self) -> None:
        """Remonta o guia das listas no próximo uso."""
        with self._lock:
            indexes = [self._now_guide, self._archive_guide]
        for index in indexes:
            if index is not None:
                index.invalidate()

    def guide_lookup(self, ids: Iterable[str]) -> dict[str, dict[str, object]]:
        """Agora e depois dos canais das listas, pelo guia delas.

        Aceita o id do canal no protocolo (``lista:<chave>:tv:<id>``), que vira
        o ``tvg-id`` da lista, e ``tvg-id`` cru.
        """
        wanted = [str(item) for item in ids][: hub_guide.MAX_IDS_PER_REQUEST]
        if not wanted:
            return {}
        with self._connect() as connection:
            if not connection.execute(
                "SELECT 1 FROM lists WHERE guide_url <> '' LIMIT 1"
            ).fetchone():
                return {}
            targets: dict[str, str] = {}
            for raw in wanted:
                match = _CHANNEL_ID_RE.fullmatch(raw)
                if match is None:
                    targets[raw] = raw
                    continue
                row = connection.execute(
                    "SELECT tvg_id FROM items WHERE list_key = ? AND id = ? "
                    "AND kind = 'tv'",
                    (match.group(1), match.group(2)),
                ).fetchone()
                if row and row[0]:
                    targets[raw] = row[0]
        now_guide = self._guides()[0]
        now_guide.ensure_fresh()
        found = now_guide.lookup(set(targets.values()))
        return {raw: found[tvg] for raw, tvg in targets.items() if tvg in found}

    def _catchup(
        self, key: str, item: sqlite3.Row, content_id: str
    ) -> list[dict[str, Any]]:
        """Programas que já passaram num canal com arquivo, do mais novo ao mais velho."""
        listing = self._row(key)
        if (
            listing is None
            or not item["archive_days"]
            or not item["stream_ref"]
            or not item["tvg_id"]
            or xtream_account(listing["url"]) is None
        ):
            return []
        archive = self._guides()[1]
        archive.ensure_fresh()
        # Na primeira ficha depois de ligar, o índice ainda está montando.
        archive.wait_ready(CATCHUP_WAIT_SECONDS)
        now = self._clock()
        programmes = archive.programmes(
            item["tvg_id"], now - item["archive_days"] * 86400, now
        )
        videos = []
        for programme in sorted(programmes, key=lambda p: p.start, reverse=True):
            minutes = max(1, int(round((programme.stop - programme.start) / 60)))
            videos.append(
                {
                    "id": f"{content_id}:cu:{int(programme.start)}:{minutes}",
                    "title": programme.title,
                    "released": time.strftime(
                        "%Y-%m-%dT%H:%M:%SZ", time.gmtime(programme.start)
                    ),
                    "overview": programme.description,
                }
            )
            if len(videos) >= MAX_CATCHUP:
                break
        return videos

    def _catchup_stream(self, listing: sqlite3.Row, own: str) -> dict[str, Any] | None:
        """O stream ``timeshift`` de um programa que já passou."""
        match = _CATCHUP_RE.fullmatch(own)
        account = xtream_account(listing["url"])
        if match is None or account is None:
            return None
        item_id, start, minutes = (
            match.group(1),
            int(match.group(2)),
            int(match.group(3)),
        )
        with self._connect() as connection:
            item = connection.execute(
                "SELECT name, stream_ref, archive_days FROM items "
                "WHERE list_key = ? AND kind = 'tv' AND id = ?",
                (listing["key"], item_id),
            ).fetchone()
        now = self._clock()
        if (
            item is None
            or not item["stream_ref"]
            or not 0 < minutes <= 600
            or not now - item["archive_days"] * 86400 <= start <= now
        ):
            return None
        root, user, secret = account
        stamp = time.strftime(
            "%Y-%m-%d:%H-%M", time.gmtime(start + listing["time_offset"])
        )
        url = (
            f"{root}/timeshift/{quote(user, safe='')}/{quote(secret, safe='')}/"
            f"{minutes}/{stamp}/{item['stream_ref']}.ts"
        )
        return {
            "streams": [
                {
                    "url": url,
                    "name": listing["name"],
                    "title": f"{item['name']} · programa anterior",
                    "behaviorHints": {"notWebReady": True},
                }
            ]
        }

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
        # ADD-23: grupo com nome de seção ("Series | Dorama", "Animes Dublados")
        # vira uma fileira da seção. Os títulos continuam em Filmes e Séries;
        # o tipo do catálogo é a seção, o de cada item segue filme ou série.
        sections = [
            section
            for section in cinema_sections.IDS
            if section in self._section_groups(key)
        ]
        for section in sections:
            catalogs.append(
                {
                    "type": section,
                    "id": section,
                    "name": cinema_sections.label(section),
                    "extra": [{"name": "search"}, {"name": "skip"}],
                }
            )
        source = _SOURCE_NAMES.get(row["kind"], "Lista M3U")
        prefix = [f"lista:{key}:"]
        return {
            "id": self.addon_id(key),
            "version": "1.0.0",
            "name": row["name"],
            "description": (
                f"{source}: {row['live']} canais, {row['movies']} filmes e "
                f"{row['series']} séries."
            ),
            "types": [*types, *sections],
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
        if content_type in cinema_sections.IDS:
            return self._section_catalog(key, content_type, catalog_id, extra)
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
        metas = [self._preview(key, content_type, row) for row in rows]
        self._fill_posters(metas)
        return {"metas": metas}

    def _fill_posters(self, metas: list[dict[str, Any]]) -> None:
        """Capa do TMDB para quem veio sem; só o que já está em cache."""
        if self.artwork is None:
            return
        for content_type in ("movie", "series", "tv"):
            bare = [
                meta
                for meta in metas
                if meta["type"] == content_type and "poster" not in meta
            ]
            if not bare:
                continue
            # A página não espera o TMDB.
            sheets = self.artwork.sheets(content_type, [meta["name"] for meta in bare])
            for meta in bare:
                poster = self.artwork.fields(sheets.get(meta["name"], {})).get("poster")
                if poster:
                    meta["poster"] = poster

    def _section_groups(self, key: str) -> dict[str, dict[str, list[str]]]:
        """``seção -> {tipo no banco: grupos}`` dos filmes e séries da lista.

        Canal ao vivo fica de fora: "Canais | Animes" segue sendo de canais.
        Grupo adulto também, como nas outras fileiras.
        """
        found: dict[str, dict[str, list[str]]] = {}
        for kind in ("movie", "episode"):
            for group in self._groups(key, kind)[0]:
                section = cinema_sections.classify(group)
                if section:
                    found.setdefault(section, {}).setdefault(kind, []).append(group)
        return found

    def _section_catalog(
        self, key: str, section: str, catalog_id: str, extra: dict[str, str]
    ) -> dict[str, Any] | None:
        """Fileira de uma seção: séries e filmes dos grupos dela, juntos."""
        groups = self._section_groups(key).get(section)
        if catalog_id != section or not groups:
            return None
        search = _fold(extra.get("search", ""))
        try:
            skip = max(0, int(extra.get("skip", "0") or 0))
        except ValueError:
            skip = 0
        selects: list[str] = []
        params: list[Any] = []
        for kind, names in groups.items():
            where = (
                f"list_key = ? AND kind = ? AND grp IN ({','.join('?' * len(names))})"
            )
            params.extend([key, kind, *names])
            if search:
                where += " AND name_search LIKE ?"
                params.append(f"%{search}%")
            if kind == "episode":
                selects.append(
                    "SELECT 'series' type, series_id id, series name, "
                    "MAX(logo) logo, MAX(grp) grp, MIN(position) position "
                    f"FROM items WHERE {where} GROUP BY series_id"
                )
            else:
                selects.append(
                    "SELECT 'movie' type, id, name, logo, grp, position "
                    f"FROM items WHERE {where}"
                )
        sql = (
            f"SELECT * FROM ({' UNION ALL '.join(selects)}) "
            "ORDER BY position, id LIMIT ? OFFSET ?"
        )
        with self._connect() as connection:
            rows = connection.execute(sql, (*params, PAGE_SIZE, skip)).fetchall()
        metas = [self._preview(key, row["type"], row) for row in rows]
        self._fill_posters(metas)
        return {"metas": metas}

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
        if kind != "episode":
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT id, name, logo, grp, tvg_id, stream_ref, archive_days "
                    "FROM items WHERE list_key = ? AND kind = ? AND id = ?",
                    (key, kind, own),
                ).fetchone()
            if row is None:
                return None
            preview = self._preview(key, content_type, row)
            if kind == "movie":
                self._with_details(preview, self._movie_details(key, row["stream_ref"]))
                self._with_artwork(preview, "movie")
            if kind == "tv":
                videos = self._catchup(key, row, content_id)
                if videos:
                    preview["videos"] = videos
            return {"meta": preview}
        with self._connect() as connection:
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
        self._with_details(meta, self._details(key, "series", own))
        self._with_artwork(meta, "series")
        return {"meta": meta}

    def _with_artwork(self, meta: dict[str, Any], content_type: str) -> None:
        """Completa a ficha pelo TMDB; título fora do cache vai para a fila."""
        if self.artwork is None or (meta.get("poster") and meta.get("description")):
            return
        name = str(meta.get("name") or "")
        sheet = self.artwork.sheets(content_type, [name]).get(name)
        if sheet is None:
            self.artwork.request(content_type, name)
            return
        self._with_details(meta, self.artwork.fields(sheet))

    @staticmethod
    def _with_details(meta: dict[str, Any], details: dict[str, Any]) -> None:
        """Soma à ficha o que o painel sabe; o que a lista já deu fica."""
        for field, value in details.items():
            if field != "full" and not meta.get(field):
                meta[field] = value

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
        if listing["kind"] == "stalker":
            return self._portal_streams(listing, own)
        if kind == "tv" and ":cu:" in own:
            return self._catchup_stream(listing, own)
        with self._connect() as connection:
            if kind != "episode":
                rows = connection.execute(
                    "SELECT name, url, headers, label, alts, clear_keys, drm FROM items "
                    "WHERE list_key = ? AND kind = ? AND id = ?",
                    (key, kind, own),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT other.name, other.url, other.headers, other.label, "
                    "other.alts, other.clear_keys, other.drm FROM items picked "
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
        fast = listing["kind"] == "fast"
        for row in rows:
            # A fonte principal e, nas listas com várias fontes por título
            # (Saimo), as alternativas, na ordem da lista.
            sources = [
                {
                    "url": row["url"],
                    "label": row["label"],
                    "headers": json.loads(row["headers"]),
                    "clear_keys": json.loads(row["clear_keys"] or "{}"),
                    "drm": row["drm"],
                },
                *json.loads(row["alts"]),
            ]
            for source in sources:
                headers = source.get("headers") or {}
                hints: dict[str, Any] = {}
                path = urlsplit(source["url"]).path.lower()
                if headers or not (
                    source["url"].startswith("https://") and path.endswith(".mp4")
                ):
                    hints["notWebReady"] = True
                if headers:
                    hints["proxyHeaders"] = {"request": headers}
                if source.get("clear_keys"):
                    hints["clearKeys"] = source["clear_keys"]
                if source.get("drm"):
                    hints["drm"] = source["drm"]
                if fast:
                    # A sessão gravada na carga vence: cada pedido leva outra.
                    hints["expires"] = True
                label = source.get("label") or ""
                streams.append(
                    {
                        "url": addon_fast.tap_url(source["url"])
                        if fast
                        else source["url"],
                        # O seletor de fontes mostra "lista · nome": o rótulo
                        # da fonte (qualidade, dublado) entra ali (ADD-22).
                        "name": label or listing["name"],
                        "title": f"{row['name']} · {label}" if label else row["name"],
                        "behaviorHints": hints,
                    }
                )
        return {"streams": streams}


POST_PATH = "/api/addons/lists"
#: Lista enviada como arquivo: corpo cru, nome e guia na consulta.
UPLOAD_PATH = "/api/addons/lists/upload"


def create(lists: ListStore, payload: object) -> str:
    """Cria a lista de um pedido ``POST /api/addons/lists``; devolve a chave."""
    if not isinstance(payload, dict):
        raise AddonContractError("corpo inválido")
    kind = payload.get("kind")
    guide = guide_url(payload.get("guide"))
    if kind == "xtream":
        url = xtream_url(
            payload.get("server"), payload.get("username"), payload.get("password")
        )
    elif kind == "fast":
        # Provedor embutido: não há URL do usuário, só o nome do provedor.
        name = payload.get("provider")
        if name not in addon_fast.PROVIDERS:
            raise AddonContractError("provedor FAST desconhecido")
        url, guide = f"{addon_fast.BASE}{name}", ""
    elif kind == "saimo":
        url = saimo_url(payload.get("url"))
    elif kind == "stalker":
        url, guide = stalker_url(payload.get("portal"), payload.get("mac")), ""
        label = payload.get("name")
        secrets_of = addon_stalker.Secrets(url)
        # O que o usuário escreveu e o que será gravado, já cortado.
        if isinstance(label, str) and any(
            secrets_of.reveals(text) for text in (label, list_label(label))
        ):
            raise AddonContractError(
                "o nome aparece nas telas: não ponha nele o portal nem o MAC"
            )
    else:
        url = list_url(payload.get("url"))
    try:
        return lists.add(kind, payload.get("name"), url, guide)
    except AddonContractError:
        # ADD-22: o endereço do Saimo colado em "Lista M3U". O formulário do
        # celular e o da TV só têm lista e conta; a raiz do endereço não é um
        # arquivo, então a lista falha e a pasta é lida como Saimo.
        if kind != "m3u" or not _folder_url(url):
            raise
        try:
            return lists.add("saimo", payload.get("name"), saimo_url(url), "")
        except AddonContractError:
            pass
        raise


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
            addon = registry.install(
                lists.base_url(key),
                internal=True,
                enabled=not lists.experimental(key),
            )
        except AddonContractError as exc:
            lists.forget(lists.addon_id(key))
            return error(HTTPStatus.BAD_REQUEST, exc)
        except BaseException:
            lists.forget(lists.addon_id(key))
            raise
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
    if key and path == "/api/addons/update" and status == HTTPStatus.OK:
        # O guia de um provedor experimental entra e sai com o addon.
        if lists.experimental(key):
            lists.guide_dirty()
    return status, body


def handle_upload(
    lists: ListStore,
    hub: addon_hub.AddonHub,
    query: dict[str, str],
    body: BinaryIO,
) -> Response:
    """``POST /api/addons/lists/upload?name=…&guide=…`` com o arquivo no corpo."""
    try:
        key = lists.add_file(query.get("name"), body, guide_url(query.get("guide")))
    except AddonContractError as exc:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)}
    try:
        addon = hub.registry.install(lists.base_url(key), internal=True)
    except AddonContractError as exc:
        lists.forget(lists.addon_id(key))
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)}
    except BaseException:
        lists.forget(lists.addon_id(key))
        raise
    return HTTPStatus.OK, {"ok": True, "addon": addon}
