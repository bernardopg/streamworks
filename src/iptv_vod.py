"""Classificação e catálogo local para filmes e séries.

O pipeline linear só retira uma entrada quando existe evidência estrutural de
VOD. Nomes editoriais isolados (por exemplo, "Universal TV Séries") não são
suficientes, pois também descrevem canais lineares.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sqlite3
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Mapping, Protocol
from urllib.parse import unquote, urlsplit

from iptv_catalog import repair_mojibake
from iptv_playback_headers import playback_headers

VOD_CATALOG_SCHEMA_VERSION = 3
IMDB_ID_RE = re.compile(r"tt\d{7,10}")


class VodEntry(Protocol):
    """Interface mínima compartilhada com ``iptv_pipeline.Entry``."""

    url: str
    title: str
    source: str
    source_group: str

    @property
    def attrs(self) -> Mapping[str, str]: ...


@dataclass(frozen=True)
class VodClassification:
    kind: str
    reason: str


@dataclass(frozen=True)
class VodMetadata:
    kind: str
    title: str
    series_title: str
    season: int | None
    episode: int | None
    year: int | None
    country: str
    language: str
    genre: str
    quality: str


_VIDEO_SUFFIXES = frozenset({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm", ".wmv"})
_SERIES_SEGMENTS = frozenset(
    {"episode", "episodes", "serie", "series", "tvshow", "tvshows"}
)
_MOVIE_SEGMENTS = frozenset({"film", "films", "filme", "filmes", "movie", "movies"})
_EPISODE_RE = re.compile(
    # "T01E152" é a forma brasileira de S01E152. Sem ela, cada episódio virava
    # uma série própria, com o "T01E152" dentro do nome.
    r"(?:\b[ST](?P<s1>\d{1,3})[ ._-]*E(?P<e1>\d{1,4})\b|"
    r"\b(?P<s2>\d{1,3})x(?P<e2>\d{1,4})\b|"
    r"\b(?:temporada|season)[ ._-]*(?P<s3>\d{1,3}).{0,18}?"
    r"(?:ep(?:is[oó]dio)?|episode)[ ._-]*(?P<e3>\d{1,4})\b|"
    r"\b(?:ep(?:is[oó]dio)?|episode)[ ._-]*(?P<e4>\d{1,4})\b)",
    re.IGNORECASE,
)
_SOURCE_VOD_RE = re.compile(r"(?:^|[-_/])vod(?:$|[-_/])", re.IGNORECASE)
_SERIES_LABEL_RE = re.compile(
    r"\b(?:s[eé]ries?|series|temporada|season|episodes?)\b", re.IGNORECASE
)
_MOVIE_LABEL_RE = re.compile(
    r"\b(?:filmes?|movies?|cinema|pel[ií]culas?)\b", re.IGNORECASE
)
_RECORDING_LABEL_RE = re.compile(
    r"\b(?:programas?|gravados?|recordings?|catch[ ._-]*up|replay)\b",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"(?<![^ (\[._|-])((?:19|20)\d{2})(?=$|[ )\]._,|-])")
#: Lançamento anunciado ainda é ano; "Blade Runner 2049" e "2067" são nome.
_YEARS_AHEAD = 2
_QUALITY_RE = re.compile(
    r"\b(4k|uhd|fhd|full[ ._-]*hd|1080p|720p|hd|sd)\b", re.IGNORECASE
)
_GENERIC_SERIES_GROUPS = {
    "serie",
    "series",
    "série",
    "séries",
    "vod",
    "tvshows",
    "episodes",
}


#: Gêneros do que não é filme nem série convencional.
COMMERCIAL_GENRE = "Comerciais"
SHORT_GENRE = "Curtas e especiais"
_SPORT_GROUP_RE = re.compile(
    r"\b(?:esportes?|sports?|futebol|ufc|formula 1)\b", re.IGNORECASE
)
_SPORT_EVENT_RE = re.compile(
    r"\b\d{1,2}\s?x\s?\d{1,2}\b|\s(?:x|vs\.?)\s|^(?:grande )?final\b"
    r"|\beliminat[oó]rias\b|\bufc\b|\bformula 1\b.*\bround\s?\d",
    re.IGNORECASE,
)
_COMMERCIAL_RE = re.compile(
    r"\bclassic\b.*\bcommercial\b|\b(?:tv|toy) commercial\b|\bcommercial \d+\b",
    re.IGNORECASE,
)

#: Propaganda que a fonte põe na lista como se fosse filme: telefone, link de
#: grupo ou aviso do dono da lista. Só o que nenhum título de obra traz; "Venda
#: de Fogo" e "Assine Aquí" são filmes.
_ADVERT_RE = re.compile(
    r"\(\s*\d{2}\s*\)\s*9?\s?\d{4}[\s.-]?\d{4}\b"
    r"|\b(?:t\.me|wa\.me|chat\.whatsapp\.com)/"
    r"|\bcanal do usu[aá]rio\b"
    r"|\bganh(?:e|ar) dinheiro (?:ajudando|assistindo|em casa|online|pela internet)\b",
    re.IGNORECASE,
)


_DECLARATION_KEYS = ("iptv-vod-kind", "vod-type", "media-type", "content-type", "type")
_LIVE_TYPES = frozenset({"live", "linear", "tv", "channel", "radio", "stream"})


def _declared_kind(attrs: Mapping[str, str]) -> str | None:
    """String vazia indica ausência de declaração. None preserva conflitos no linear.

    Ativar IPTV_TVG_TYPE_VOD=1 primeiro na importação semanal e só depois
    da conferência das identidades no destino também no merge linear.
    """
    check_tvg = (
        bool(attrs.get("tvg-type")) and os.environ.get("IPTV_TVG_TYPE_VOD") == "1"
    )
    names = (*_DECLARATION_KEYS, "tvg-type") if check_tvg else _DECLARATION_KEYS
    declared = ""
    for name in names:
        value = str(attrs.get(name, "")).strip().casefold()
        if value in _SERIES_SEGMENTS or (check_tvg and value in {"série", "séries"}):
            kind = "series"
        elif value in _MOVIE_SEGMENTS or value == "vod":
            kind = "movie"
        elif value in {
            "program",
            "programs",
            "programa",
            "programas",
            "recording",
            "recordings",
            "catchup",
            "replay",
        }:
            kind = "recording"
        elif check_tvg and value in _LIVE_TYPES:
            return None
        else:
            continue
        if not check_tvg:
            return kind
        if declared and declared != kind:
            return None
        declared = kind
    return declared


def classify_vod(entry: VodEntry) -> VodClassification | None:
    """Classifica VOD somente com evidência estrutural forte."""
    declared = _declared_kind(entry.attrs)
    if declared is None:
        return None
    if declared == "movie" and (match := _EPISODE_RE.search(entry.title)):
        # Há lista que marca tudo como filme, inclusive anime. Só o código
        # "S01E02" escrito no título desmente a fonte.
        if match.group("s1"):
            declared = "series"
    if declared:
        return VodClassification(declared, "declared")

    parsed = urlsplit(entry.url)
    decoded_path = unquote(parsed.path)
    segments = {segment.casefold() for segment in decoded_path.split("/") if segment}
    if segments & _SERIES_SEGMENTS:
        return VodClassification("series", "url-path")
    if segments & _MOVIE_SEGMENTS:
        return VodClassification("movie", "url-path")

    text = " ".join(
        (
            entry.title,
            str(entry.attrs.get("group-title", "")),
            entry.source_group,
            PurePosixPath(decoded_path).name,
        )
    )
    episodic = bool(_EPISODE_RE.search(text))
    series_label = bool(_SERIES_LABEL_RE.search(text))
    recording_label = bool(_RECORDING_LABEL_RE.search(text))
    kind = (
        "series"
        if episodic or series_label
        else ("recording" if recording_label else "movie")
    )
    if _SOURCE_VOD_RE.search(entry.source) or _SOURCE_VOD_RE.search(entry.source_group):
        return VodClassification(kind, "source-vod")
    if PurePosixPath(decoded_path.casefold()).suffix in _VIDEO_SUFFIXES:
        if episodic:
            kind = "series"
        elif _RECORDING_LABEL_RE.search(text):
            kind = "recording"
        elif _MOVIE_LABEL_RE.search(text):
            kind = "movie"
        return VodClassification(kind, "static-video")
    return None


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return " ".join(
        "".join(ch for ch in normalized if not unicodedata.combining(ch))
        .casefold()
        .split()
    )


def is_advert(title: str) -> bool:
    """O título é propaganda da fonte, e não o nome de uma obra."""
    return bool(_ADVERT_RE.search(title))


def repair_title(value: str) -> str:
    """Título sem o que o transporte estragou: entidades HTML, BOM e mojibake.

    Há fonte que escapa o nome duas vezes ("D&amp;#039;Água"), e o Hub mostrava
    a entidade crua.
    """
    value = html.unescape(html.unescape(value)).replace("\ufeff", "")
    return repair_mojibake(value)[0]


def _clean_title(value: str) -> str:
    value = repair_title(value).split(" • VOD ·", 1)[0].strip()
    return " ".join(value.split()) or "Sem título"


def title_year(title: str) -> tuple[int, int] | None:
    """``(ano, posição)`` do ano de lançamento escrito no título, se houver.

    Um título pode ter mais de um número com cara de ano: "2001 Maníacos
    (2005)", "Gilda (1946) Rita Hayworth (1948)". Vale o primeiro entre
    parênteses ou colchetes; sem ele, o último solto. O número solto que abre
    o título é nome ("2001 Uma Odisseia no Espaço"), assim como o ano que
    ainda não chegou ("Blade Runner 2049").
    """
    limit = datetime.now(timezone.utc).year + _YEARS_AHEAD
    loose: tuple[int, int] | None = None
    for match in _YEAR_RE.finditer(title):
        start, year = match.start(1), int(match.group(1))
        if year > limit:
            continue
        if title[:start].rstrip().endswith(("(", "[")) and title[match.end() :][:1] in {
            ")",
            "]",
        }:
            return year, start
        if title[:start].strip():
            loose = year, start
    return loose


def _country(entry: VodEntry) -> str:
    declared = str(entry.attrs.get("tvg-country", "")).split(";", 1)[0].strip().upper()
    if re.fullmatch(r"[A-Z]{2}", declared):
        return declared
    match = re.search(
        r"(?:^|/)country/([a-z]{2})(?:/|$)", entry.source_group, re.IGNORECASE
    )
    return match.group(1).upper() if match else ""


def _quality(title: str) -> str:
    match = _QUALITY_RE.search(title)
    if not match:
        return ""
    value = match.group(1).casefold().replace(" ", "").replace("-", "").replace("_", "")
    if value in {"4k", "uhd"}:
        return "4K"
    if value in {"fhd", "fullhd", "1080p"}:
        return "FHD"
    if value in {"hd", "720p"}:
        return "HD"
    return "SD"


def special_format(title: str, series_title: str, group: str) -> str:
    """``sport`` ou ``commercial`` para o que não é filme nem série.

    A partida exige as duas provas, estante de esporte e título de evento: o
    documentário "Zico" divide a estante com as finais, e "Alien vs. Predador"
    não é esporte. O comercial é lido no nome da obra, não no do episódio:
    "Dragnet ... w/commercials" é um episódio normal.
    """
    if _SPORT_GROUP_RE.search(group) and _SPORT_EVENT_RE.search(title):
        return "sport"
    work = title[len(series_title) :] if series_title else title
    if _COMMERCIAL_RE.search(series_title or title) or (
        series_title and re.search(r"\btoy commercial$", work, re.IGNORECASE)
    ):
        return "commercial"
    return ""


def _standalone_title(series_title: str, episode_title: str) -> bool:
    """O único episódio repete o nome da série ("Balloon Land S01E01 - Balloon Land")?"""
    _, separator, name = episode_title.partition(" - ")
    words = [re.sub(r"[\W_]+", " ", _fold(t)).strip() for t in (series_title, name)]
    return bool(separator and words[0]) and words[0] == words[1]


def _demote_standalone(connection: sqlite3.Connection) -> int:
    """Curta ou especial que a fonte cadastrou como série de um episódio.

    Vira filme com gênero próprio, com o id de sempre (é o da URL): a ficha
    passa a ser procurada entre os filmes, onde o TMDB guarda os curtas.
    """
    rows = connection.execute(
        "SELECT MIN(id),MIN(series_title),MIN(title) FROM items "
        "WHERE kind='episode' AND series_id<>'' GROUP BY series_id "
        "HAVING COUNT(*)=1 AND COALESCE(MIN(season),1)=1 AND MIN(episode)=1"
    ).fetchall()
    changes = [
        (series_title, _fold(series_title), SHORT_GENRE, item_id)
        for item_id, series_title, title in rows
        if _standalone_title(series_title, title)
    ]
    connection.executemany(
        "UPDATE items SET kind='movie',title=?,title_search=?,genre=?,series_id='',"
        "series_title='',season=NULL,episode=NULL WHERE id=?",
        changes,
    )
    return len(changes)


def extract_vod_metadata(entry: VodEntry) -> VodMetadata:
    """Extrai campos navegáveis sem depender da forma de uma fonte específica."""
    attrs = entry.attrs
    title = _clean_title(str(attrs.get("tvg-name", "")) or entry.title)
    declared = _declared_kind(attrs)
    episode_match = _EPISODE_RE.search(title)
    if episode_match and episode_match.group("s2") and not episode_match.start():
        # Sem série antes do número, "4x4" é o nome da obra: o episódio é o
        # código que vem depois ("4x4 Sob Medida S01E02") ou não existe.
        code = _EPISODE_RE.search(title, episode_match.end())
        if code and code.group("s1"):
            episode_match = code
        elif declared == "movie":
            episode_match = None
    kind = (
        "episode"
        if declared == "series" or episode_match
        else ("recording" if declared == "recording" else "movie")
    )

    season: int | None = None
    episode: int | None = None
    series_title = ""
    group = " ".join(
        str(attrs.get(name, ""))
        for name in ("iptv-group-raw", "iptv-group", "group-title")
    )
    if special_format(title, "", group) == "sport":
        # "Palmeiras 2x0 Coritiba" não é a temporada 2: o placar casava com
        # ``_EPISODE_RE`` e a partida virava série.
        kind = "recording"
    if kind == "episode":
        if episode_match:
            groups = episode_match.groupdict()
            season_raw = groups.get("s1") or groups.get("s2") or groups.get("s3")
            episode_raw = (
                groups.get("e1")
                or groups.get("e2")
                or groups.get("e3")
                or groups.get("e4")
            )
            season = int(season_raw) if season_raw else 1
            episode = int(episode_raw) if episode_raw else None
            series_title = title[: episode_match.start()].strip(" ._-:|")
        raw_group = str(
            attrs.get("iptv-group-raw", "") or attrs.get("iptv-group", "")
        ).strip()
        if (
            not series_title or len(series_title) < 2
        ) and raw_group.casefold() not in _GENERIC_SERIES_GROUPS:
            series_title = raw_group
        series_title = series_title or title

    found_year = title_year(title)
    raw_group = str(
        attrs.get("iptv-group-raw", "") or attrs.get("iptv-group", "")
    ).strip()
    genre = str(
        attrs.get("genre", "") or attrs.get("category", "") or raw_group
    ).strip()
    genre_folded = _fold(genre).replace(" ", "-")
    if (
        genre.casefold() in _GENERIC_SERIES_GROUPS
        or genre.startswith("VOD ·")
        or re.match(r"^(?:country|global|category|language)[-/]", genre_folded)
    ):
        genre = (
            "Séries"
            if kind == "episode"
            else ("Programas" if kind == "recording" else "Filmes")
        )
    if special_format(title, series_title, group) == "commercial":
        kind, genre = "recording", COMMERCIAL_GENRE
        series_title, season, episode = "", None, None

    return VodMetadata(
        kind=kind,
        title=title,
        series_title=series_title,
        season=season,
        episode=episode,
        year=found_year[0] if found_year else None,
        country=_country(entry),
        language=str(attrs.get("tvg-language", "")).strip(),
        genre=genre,
        quality=_quality(title),
    )


def item_id(url: str) -> str:
    """Id do item no catálogo: é o hash da URL, então também serve para achá-la."""
    return _stable_id("vod", url)


def _stable_id(prefix: str, value: str) -> str:
    return f"{prefix}_{hashlib.sha256(value.encode('utf-8')).hexdigest()[:20]}"


def build_vod_database(
    entries: Iterable[VodEntry],
    target: Path,
    *,
    source_playlist: str = "",
    run_id: str = "",
    restore_title: Callable[[str], str] | None = None,
    metadata_cache: Path | None = None,
) -> dict[str, int | str]:
    """Materializa catálogo SQLite VOD e promove o arquivo atomicamente.

    ``restore_title`` devolve o título inteiro de um filme que a fonte cortou.
    ``metadata_cache`` é o cache de fichas: com ele, nomes diferentes da mesma
    obra viram um título só e o gênero vem do TMDB.
    """
    # ``vod_titles`` lê as fichas, e o módulo das fichas importa este.
    import vod_titles

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    os.close(fd)
    tmp = Path(tmp_name)
    compact = tmp.with_suffix(".compact")
    movie_count = episode_count = recording_count = 0
    batch: list[tuple[object, ...]] = []
    try:
        connection = sqlite3.connect(tmp)
        connection.executescript(
            """
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=FULL;
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE items (
              id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('movie','episode','recording')),
              title TEXT NOT NULL, title_search TEXT NOT NULL,
              series_id TEXT NOT NULL DEFAULT '', series_title TEXT NOT NULL DEFAULT '',
              season INTEGER, episode INTEGER, year INTEGER,
              country TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
              genre TEXT NOT NULL DEFAULT '', quality TEXT NOT NULL DEFAULT '',
              logo TEXT NOT NULL DEFAULT '', url TEXT NOT NULL,
              source TEXT NOT NULL DEFAULT '', tvg_id TEXT NOT NULL DEFAULT '',
              headers TEXT NOT NULL DEFAULT '{}', validation TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE series (
              id TEXT PRIMARY KEY, title TEXT NOT NULL, title_search TEXT NOT NULL,
              year INTEGER, country TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
              genre TEXT NOT NULL DEFAULT '', logo TEXT NOT NULL DEFAULT '',
              episode_count INTEGER NOT NULL, season_count INTEGER NOT NULL
            );
            -- O banco vai inteiro ao host (AUD-37). Os episódios, 4 em cada 5
            -- linhas, só são lidos pela série: ficam fora dos índices de título.
            -- A consulta precisa repetir "kind<>'episode'" para o SQLite usá-los.
            CREATE INDEX idx_items_kind_title ON items(kind, title_search, id)
              WHERE kind<>'episode';
            CREATE INDEX idx_items_filters ON items(kind, country, genre)
              WHERE kind<>'episode';
            CREATE INDEX idx_items_series_episode ON items(series_id, season);
            -- Busca do Cinema: kind + filtro de gênero adulto + LIKE no título
            -- respondem só pelo índice, sem ler a linha (AUD-31).
            CREATE INDEX idx_items_kind_genre_title ON items(kind, genre, title_search)
              WHERE kind<>'episode';
            CREATE INDEX idx_series_title ON series(title_search, id);
            CREATE INDEX idx_series_filters ON series(country, genre);
            """
        )
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connection.executemany(
            "INSERT INTO metadata(key,value) VALUES(?,?)",
            (
                ("schema_version", str(VOD_CATALOG_SCHEMA_VERSION)),
                ("built_at", now),
                ("source_playlist", source_playlist),
                ("run_id", run_id),
            ),
        )
        insert_sql = """
            INSERT OR IGNORE INTO items(
              id,kind,title,title_search,series_id,series_title,
              season,episode,year,country,language,genre,quality,logo,url,source,
              tvg_id,headers,validation
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """
        for entry in entries:
            if is_advert(entry.title):
                continue
            metadata = extract_vod_metadata(entry)
            if restore_title is not None and metadata.kind == "movie":
                metadata = replace(metadata, title=restore_title(metadata.title))
            series_id = (
                _stable_id("series", _fold(metadata.series_title))
                if metadata.series_title
                else ""
            )
            tvg_id = str(entry.attrs.get("tvg-id", "")).strip()
            batch.append(
                (
                    item_id(entry.url),
                    metadata.kind,
                    metadata.title,
                    _fold(metadata.title),
                    series_id,
                    metadata.series_title,
                    metadata.season,
                    metadata.episode,
                    metadata.year,
                    metadata.country,
                    metadata.language,
                    metadata.genre,
                    metadata.quality,
                    str(entry.attrs.get("tvg-logo", "")).strip(),
                    entry.url,
                    entry.source,
                    # Só o id do IMDb serve a alguém (as fichas); o resto era
                    # um id gerado por URL, 60 MB que ninguém lia.
                    tvg_id if IMDB_ID_RE.fullmatch(tvg_id) else "",
                    json.dumps(
                        playback_headers(getattr(entry, "extra", ())),
                        ensure_ascii=False,
                    ),
                    entry.attrs.get("iptv-validation", ""),
                )
            )
            if metadata.kind == "episode":
                episode_count += 1
            elif metadata.kind == "recording":
                recording_count += 1
            else:
                movie_count += 1
            if len(batch) >= 2_000:
                connection.executemany(insert_sql, batch)
                batch.clear()
        if batch:
            connection.executemany(insert_sql, batch)
        standalone = _demote_standalone(connection)
        episode_count -= standalone
        movie_count += standalone
        vod_titles.prepare(connection, metadata_cache)
        connection.create_function(
            "fold", 1, lru_cache(None)(_fold), deterministic=True
        )
        connection.execute(
            """
            INSERT INTO series(id,title,title_search,year,country,language,genre,logo,episode_count,season_count)
            SELECT series_id, MIN(series_title), MIN(fold(series_title)), MIN(year), MAX(country),
                   MAX(language), MAX(genre), MAX(logo), COUNT(*),
                   COUNT(DISTINCT COALESCE(season, 1))
            FROM items WHERE kind='episode' AND series_id<>'' GROUP BY series_id
            """
        )
        series_count = int(
            connection.execute("SELECT COUNT(*) FROM series").fetchone()[0]
        )
        connection.executemany(
            "INSERT INTO metadata(key,value) VALUES(?,?)",
            (
                ("movies", str(movie_count)),
                ("recordings", str(recording_count)),
                ("episodes", str(episode_count)),
                ("series", str(series_count)),
            ),
        )
        grouped = vod_titles.finish(connection, metadata_cache)
        connection.commit()
        # Os títulos são gravados linha a linha depois da carga e deixam as
        # páginas pela metade: sem compactar, 1 em cada 8 bytes era espaço vazio.
        # "INTO" grava ao lado do destino; o VACUUM comum usaria o /tmp.
        connection.execute("VACUUM INTO ?", (str(compact),))
        connection.close()
        connection = sqlite3.connect(compact)
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        connection.close()
        if integrity != "ok":
            raise RuntimeError(f"catálogo VOD inválido: {integrity}")
        with compact.open("rb") as handle:
            os.fsync(handle.fileno())
        # As URLs de VOD podem carregar credencial do provedor; só o usuário do
        # backend (control-room, pipeline e Hub usam o mesmo UID) lê o banco.
        os.chmod(compact, 0o600)
        compact.replace(target)
        return {
            "schema_version": VOD_CATALOG_SCHEMA_VERSION,
            "movies": movie_count,
            "series": series_count,
            "recordings": recording_count,
            "episodes": episode_count,
            "total": movie_count + recording_count + episode_count,
            **grouped,
            "output": str(target),
        }
    finally:
        tmp.unlink(missing_ok=True)
        compact.unlink(missing_ok=True)
