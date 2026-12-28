"""Títulos do catálogo VOD: uma obra, várias fontes, gêneros únicos.

A tabela ``items`` guarda uma linha por URL. O mesmo filme chega de cinco ou
seis servidores, cada um com o próprio nome de grupo ("FILMES / DRAMA ♥️",
"Filmes | Drama"), e a tela mostrava capas repetidas e centenas de gêneros.
Este módulo acrescenta ao banco, na geração do snapshot:

- ``titles``: uma linha por filme, com o id da melhor fonte;
- ``items.title_id`` e ``items.source_rank``: a que título a fonte pertence e
  em que ordem o player deve tentá-la;
- ``series_aliases``: o id antigo de uma série que foi unida a outra;
- ``title_tags``: gênero canônico, seção e país de cada título;
- ``list_order``: a posição de cada título na ordem padrão (``vod_order``);
- ``metadata.summary_*``: o resumo do Cinema já calculado.

Nada sai de ``items``: a visão por URL continua disponível para os clientes
antigos.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import cinema_sections
import vod_order
from iptv_vod_metadata import audio_flag, lookup_cached, match_key

ADULT = "Adultos"
#: Gêneros canônicos, na ordem em que decidem o gênero principal de um título
#: sem ficha. "Drama" fica no fim porque as fontes o usam para quase tudo.
GENRES = (
    ADULT,
    "Curtas e especiais",
    "Religioso",
    "Infantil",
    "Novela",
    "Reality e variedades",
    "Documentário",
    "Animação",
    "Faroeste",
    "Terror",
    "Ficção científica",
    "Fantasia",
    "Guerra",
    "Música",
    "Crime",
    "Mistério",
    "Suspense",
    "Aventura",
    "Ação",
    "Comédia",
    "Romance",
    "História",
    "Família",
    "Nacionais",
    "Drama",
)
#: O que só a estante da fonte sabe: soma-se aos gêneros da ficha do TMDB.
_SHELF_ONLY = frozenset(
    {"Curtas e especiais", "Religioso", "Infantil", "Novela", "Nacionais"}
)
_TMDB = {
    "action & adventure": ("Ação", "Aventura"),
    "cinema tv": (),
    "kids": ("Infantil",),
    "news": ("Documentário",),
    "reality": ("Reality e variedades",),
    "sci-fi & fantasy": ("Ficção científica", "Fantasia"),
    "soap": ("Novela",),
    "talk": ("Reality e variedades",),
    "thriller": ("Suspense",),
    "war & politics": ("Guerra",),
}
_SHELVES = tuple(
    (genre, re.compile(pattern))
    for genre, pattern in (
        ("Curtas e especiais", r"\bcurtas\b"),
        ("Religioso", r"\breligios[oa]s?\b|\bgospel\b|\bbiblic[oa]s?\b"),
        ("Infantil", r"\binfanti(?:l|s)\b|\bkids?\b|\bcriancas?\b|\bdesenhos?\b"),
        ("Novela", r"\b(?:tele)?novelas?\b"),
        (
            "Reality e variedades",
            r"\breality\b|\btalk shows?\b|\bgame shows?\b|\bvariedades\b"
            r"|\bstand up\b",
        ),
        ("Documentário", r"\bdocumentari(?:o|os|es)\b|\bdocu\b|\bcinejorna(?:l|is)\b"),
        (
            "Animação",
            r"\banima(?:cao|coes|tion|cion)\b|\banimes?\b|\bcartoons?\b"
            r"|\bdesenhos?\b|\blooney tunes\b|\bcruncho?y?roll\b|\bfunimation\b",
        ),
        ("Faroeste", r"\bfaroestes?\b|\bwesterns?\b"),
        ("Terror", r"\bterror\b|\bhorror\b"),
        ("Ficção científica", r"\bficcao\b|\bsci fi\b|\bficcion\b"),
        ("Fantasia", r"\bfantas(?:ia|y)\b"),
        ("Guerra", r"\bguerras?\b|\bwar\b"),
        (
            "Música",
            r"\bmusic(?:a|as|al|ais)?\b|\bkaraokes?\b|\bshows\b|\bconciertos\b"
            r"|\bdanca\b|\bmv\b",
        ),
        ("Crime", r"\bcrimes?\b|\bpolicia(?:l|is)\b"),
        ("Mistério", r"\bmisterios?\b|\bmystery\b"),
        ("Suspense", r"\bsuspenses?\b|\bthrillers?\b|\bnoir\b"),
        ("Aventura", r"\baventuras?\b|\badventure\b"),
        ("Ação", r"\bacao\b|\baction\b|\baccion\b|\bluta\b"),
        ("Comédia", r"\bcomedias?\b|\bcomedy\b"),
        ("Romance", r"\bromances?\b|\bromantic[oa]s?\b"),
        ("História", r"\bhistoria\b|\bhistory\b|\bhistoricos?\b"),
        ("Família", r"\bfamilia\b|\bfamily\b"),
        ("Nacionais", r"\bnaciona(?:l|is)\b"),
        ("Drama", r"\bdramas?\b|\bdoramas?\b"),
    )
)
#: O nome da obra vem no grupo de algumas fontes ("Dorama | AGENCY S01"): só a
#: parte antes da barra é estante.
_WORK_SHELF_RE = re.compile(r"^\s*(dorama|novela|reality|s[eé]rie)\s*\|", re.IGNORECASE)
_NOT_WORD_RE = re.compile(r"[^a-z0-9]+")
_SUBTITLED_RE = re.compile(r"legendad|subtitle|\bleg\b", re.IGNORECASE)
_AUDIO_ORDER = {"dublado": 0, "dual": 1, "": 2, "legendado": 3}
_QUALITY_ORDER = {"FHD": 0, "HD": 1, "": 2, "4K": 3, "SD": 4}
#: O que toca direto no navegador e na TV vem antes do que exige conversão.
_CONVERTED = (".mkv", ".avi", ".wmv", ".mov")
_ADULT_SQL = "adult=0"
#: Parte, volume ou capítulo: "Duna (Parte 2)" não é fonte de "Duna (Parte 1)".
_PART_RE = re.compile(
    r"\b(?:parte?|pt|vol(?:ume)?|cap(?:itulo)?|chapter)\b[\s.:]*"
    # "PT 5.1" é português com som 5.1, não a parte 5.
    r"(\d{1,2}(?!\.\d\b)|[ivx]+|um|dois|duas|tres|quatro|one|two|three|four|uno|dos)\b"
    r"|\b(\d{1,2}(?=a\s)|primeira|segunda|terceira|quarta)a?\s+parte\b"
)
_NUMBERS = {
    **dict.fromkeys(("i", "um", "one", "uno", "primeira"), 1),
    **dict.fromkeys(("ii", "dois", "duas", "two", "dos", "segunda"), 2),
    **dict.fromkeys(("iii", "tres", "three", "terceira"), 3),
    **dict.fromkeys(("iv", "quatro", "four", "quarta"), 4),
    **{"v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10},
}
_BRACKETS_RE = re.compile(r"[\[(][^\])]*[\])]")
#: "Rocky.2" é continuação; "Camelot.1" a "Camelot.13" são cópias do arquivo.
_FILE_NUMBER_RE = re.compile(r"[^\W\d_]{3,}\.(\d{1,2})\s*$")
_FIRST_COPY_RUN = 10

TitleKey = tuple[str, int | None]


def _words(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return _NOT_WORD_RE.sub(" ", text).strip()


def shelf_genres(shelf: str) -> list[str]:
    """Gêneros canônicos do nome de uma estante; vazio quando ela não diz."""
    if cinema_sections.ADULT_GENRE.search(shelf):
        return [ADULT]
    work = _WORK_SHELF_RE.match(shelf)
    text = _words(work.group(1) if work else shelf)
    return [genre for genre, pattern in _SHELVES if pattern.search(text)]


def sheet_genres(names: Iterable[str]) -> list[str]:
    """Gêneros canônicos da ficha do TMDB, na ordem dela."""
    found: list[str] = []
    for name in names:
        mapped = _TMDB.get(name.strip().casefold())
        if mapped is None:
            mapped = (name,) if name in GENRES else ()
        found.extend(genre for genre in mapped if genre not in found)
    return found


def title_genres(shelves: Iterable[str], sheet: Mapping[str, Any] | None) -> list[str]:
    """Gêneros de um título; o primeiro é o principal.

    A ficha vence a estante. Dela só entra o que o TMDB não tem (nacional,
    religioso) ou, sem ficha, o que a estante declarou.
    """
    declared = {genre for shelf in shelves for genre in shelf_genres(shelf)}
    if ADULT in declared:
        return [ADULT]
    known = sheet_genres((sheet or {}).get("genres") or ())
    extra = declared & _SHELF_ONLY if known else declared
    return known + [genre for genre in GENRES if genre in extra and genre not in known]


def source_audio(title: str, shelf: str) -> str:
    """Áudio de uma fonte: a marca do título ou, sem ela, a estante."""
    return audio_flag(title) or ("legendado" if _SUBTITLED_RE.search(shelf) else "")


def order_sources(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """Ids das fontes de um título, na ordem em que o player deve tentá-las.

    Primeiro as provadas, depois o áudio em português, o arquivo que toca sem
    conversão e a qualidade. Dentro do mesmo áudio os servidores se alternam:
    quando um sai do ar, a segunda tentativa não cai nele outra vez.
    """
    tiers: dict[tuple[int, int], list[tuple[Any, ...]]] = defaultdict(list)
    for row in rows:
        parts = urlsplit(str(row["url"]))
        audio = source_audio(str(row["title"]), str(row["genre"]))
        tiers[
            (0 if row["validation"] == "verified" else 1, _AUDIO_ORDER[audio])
        ].append(
            (
                parts.path.casefold().endswith(_CONVERTED),
                _QUALITY_ORDER.get(str(row["quality"]), 2),
                str(row["id"]),
                parts.netloc.casefold(),
            )
        )
    ordered: list[str] = []
    for tier in sorted(tiers):
        seen: Counter[str] = Counter()
        turns = []
        for position, (_, _, item_id, host) in enumerate(sorted(tiers[tier])):
            turns.append((seen[host], position, item_id))
            seen[host] += 1
        ordered.extend(item_id for _, _, item_id in sorted(turns))
    return ordered


def part_number(text: str) -> int | None:
    """Parte, volume ou capítulo declarado em ``text``."""
    found = _PART_RE.search(_fold(text))
    if not found:
        return None
    value = found.group(1) or found.group(2)
    return int(value) if value.isdigit() else _NUMBERS.get(value)


def dropped_part(title: str) -> int | None:
    """A parte que ``match_key`` apaga do nome, por vir entre colchetes.

    A ficha achada por essa chave é da obra sem a parte: só serve à primeira.
    """
    for text in _BRACKETS_RE.findall(title):
        if (part := part_number(text)) is not None:
            return part
    return None


def _split_parts(
    members: list[Any], sheet: Mapping[str, Any] | None
) -> list[tuple[int | None, list[Any]]]:
    """Separa as partes que a chave ou a ficha juntou.

    Devolve ``(parte, fontes)``; a parte é ``None`` no grupo da própria obra.
    Quem não declara parte fica com a da ficha ou, sem ela, com a primeira.
    """
    names = [str(row["title"]) for row in members]
    files = [_FILE_NUMBER_RE.search(name) for name in names]
    numbers = [int(found.group(1)) if found else None for found in files]
    copies = max((n for n in numbers if n is not None), default=0) >= _FIRST_COPY_RUN
    parts = []
    for name, number in zip(names, numbers, strict=True):
        part = dropped_part(name)
        kept = part_number(name) if part is None else None
        if part is None and kept is None and number and not copies:
            part = number
        parts.append((part, kept))
    declared = {part if part is not None else kept for part, kept in parts} - {None}
    own = next(
        (
            part
            for field in ("title", "original_title")
            if (part := part_number(str((sheet or {}).get(field) or ""))) is not None
        ),
        1,
    )
    split: dict[int | None, list[Any]] = defaultdict(list)
    for row, (part, kept) in zip(members, parts, strict=True):
        # A parte que ficou na chave já escolheu a ficha: só separa quando o
        # mesmo grupo traz outra.
        other = part if part is not None else (kept if len(declared) > 1 else None)
        split[None if other in (None, own) else other].append(row)
    return list(split.items())


def _sheets(
    cache: Path | None, kind: str, keys: Iterable[TitleKey]
) -> dict[Any, dict[str, Any]]:
    return lookup_cached(cache, kind, set(keys)) if cache else {}


def _schema(connection: sqlite3.Connection) -> None:
    # O cache padrão (2 MB) relia o banco de 800 MB várias vezes: a escrita por
    # id é aleatória, e cada página voltava do disco.
    connection.execute("PRAGMA cache_size=-262144")
    connection.executescript(
        """
        ALTER TABLE items ADD COLUMN title_id TEXT NOT NULL DEFAULT '';
        ALTER TABLE items ADD COLUMN source_rank INTEGER NOT NULL DEFAULT 0;
        CREATE TABLE titles (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, title_search TEXT NOT NULL,
          search TEXT NOT NULL, year INTEGER, genres TEXT NOT NULL DEFAULT '[]',
          adult INTEGER NOT NULL DEFAULT 0, source_count INTEGER NOT NULL,
          tmdb_id INTEGER,
          -- Parte separada da obra que dá a ficha à mesma chave de título.
          part INTEGER
        );
        CREATE TABLE series_aliases (
          id TEXT PRIMARY KEY, series_id TEXT NOT NULL
        );
        CREATE TABLE title_tags (
          kind TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL,
          title_id TEXT NOT NULL, PRIMARY KEY(kind, field, value, title_id)
        ) WITHOUT ROWID;
        CREATE INDEX idx_titles_list ON titles(adult, title_search, id);
        """
    )


def unify_series(connection: sqlite3.Connection, cache: Path | None = None) -> int:
    """Junta as grafias da mesma série sob um id; devolve quantas sumiram.

    Vale o mesmo ``match_key`` ("Lost [L]" e "Lost (2004)" sem outro ano) ou a
    mesma ficha quando os dois nomes são os oficiais dela ("La Casa de Papel" e
    "Money Heist"). Só a ficha não basta: "Entrapped" recebeu a de "Trapped", e
    um episódio errado passaria por cópia.

    O episódio de estante adulta vai antes para uma série própria: a homônima
    comum não recebe as fontes dele, nem some por causa delas.
    """
    _part_adult_series(connection)
    rows = connection.execute(
        "SELECT series_id,MIN(series_title),COUNT(*) FROM items "
        "WHERE kind='episode' AND series_id<>'' GROUP BY series_id"
    ).fetchall()
    keys = {str(row[0]): match_key(str(row[1])) for row in rows}
    sheets = _sheets(cache, "series", keys.values())
    adult = _adult_series(connection)
    groups: dict[object, list[tuple[int, str, str]]] = defaultdict(list)
    for series_id, title, count in rows:
        key = keys[series_id]
        sheet = sheets.get(key)
        group: object = key if key[0] else series_id
        if series_id in adult:
            group = ("adult", group)
        elif sheet:
            names = {
                match_key(str(sheet.get(field) or ""))[0]
                for field in ("title", "original_title")
            }
            official = key[0] in names
            group = ("tmdb", sheet["tmdb_id"], "" if official else key[0])
        groups[group].append((-int(count), str(series_id), str(title)))
    moved = [
        (old, target, title)
        for members in groups.values()
        for (_, target, title) in (min(members),)
        for _, old, _ in members
        if old != target
    ]
    connection.executemany(
        "INSERT INTO series_aliases(id,series_id) VALUES(?,?)",
        ((old, target) for old, target, _ in moved),
    )
    connection.executemany(
        "UPDATE items SET series_id=?,series_title=? WHERE series_id=?",
        [(target, title, old) for old, target, title in moved],
    )
    return len(moved)


def _adult_series(connection: sqlite3.Connection) -> set[str]:
    """Séries com ao menos um episódio em estante adulta."""
    return {
        str(series_id)
        for series_id, genre in connection.execute(
            "SELECT DISTINCT series_id,genre FROM items "
            "WHERE kind='episode' AND series_id<>''"
        )
        if cinema_sections.ADULT_GENRE.search(str(genre))
    }


def _part_adult_series(connection: sqlite3.Connection) -> None:
    """Dá outro ``series_id`` aos episódios adultos de uma série mista."""
    shelves: dict[str, set[str]] = defaultdict(set)
    for series_id, genre in connection.execute(
        "SELECT DISTINCT series_id,genre FROM items "
        "WHERE kind='episode' AND series_id<>''"
    ):
        shelves[str(series_id)].add(str(genre))
    moves = []
    for series_id, genres in shelves.items():
        adult = {g for g in genres if cinema_sections.ADULT_GENRE.search(g)}
        if adult and adult != genres:
            moves += [(f"{series_id}_adult", series_id, genre) for genre in adult]
    connection.executemany(
        "UPDATE items SET series_id=? WHERE series_id=? AND genre=?", moves
    )


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    return " ".join(
        "".join(ch for ch in text if not unicodedata.combining(ch)).casefold().split()
    )


def _rank(
    connection: sqlite3.Connection, ranks: Iterable[tuple[int, str, int]]
) -> None:
    """Grava ``(linha, título, ordem)`` na ordem das linhas do banco."""
    connection.executemany(
        "UPDATE items SET title_id=?,source_rank=? WHERE rowid=?",
        ((title_id, rank, row) for row, title_id, rank in sorted(ranks)),
    )


def _group_movies(connection: sqlite3.Connection, cache: Path | None) -> None:
    """Uma linha em ``titles`` por filme.

    Aqui a ficha basta para unir, ao contrário das séries: a do filme foi
    conferida por ano e capa, e é ela que junta "Batman 2" a "Batman: O
    Retorno" e "The Devil's Bath" a "O Banho do Diabo". No catálogo de
    2026-12-24 eram 1.494 nomes assim, e nenhum dos cerca de 180 conferidos
    era claramente de outra obra. O que a ficha não distingue são as partes (``_split_parts``).
    """
    rows = connection.execute(
        "SELECT rowid AS line,id,title,title_search,year,country,genre,quality,"
        "url,validation "
        # Empate de ano ou de ficha fica com a primeira linha: sem a ordem
        # escrita, criar ou tirar um índice mudava o título publicado.
        "FROM items WHERE kind='movie' ORDER BY genre,title_search,rowid"
    ).fetchall()
    known: dict[str, TitleKey] = {}
    for row in rows:
        title = str(row["title"])
        if title not in known:
            known[title] = match_key(title)
    sheets = _sheets(cache, "movie", known.values())
    groups: dict[object, list[Any]] = defaultdict(list)
    for row in rows:
        key = known[str(row["title"])]
        if cinema_sections.ADULT_GENRE.search(str(row["genre"])):
            # O homônimo comum não empresta a ficha, nem se mistura às fontes.
            groups[("adult", key if key[0] else row["id"])].append(row)
        elif sheet := sheets.get(key):
            groups[("tmdb", sheet["tmdb_id"])].append(row)
        else:
            groups[key if key[0] else row["id"]].append(row)

    works = []
    for group, together in groups.items():
        adult = isinstance(group, tuple) and group[0] == "adult"
        sheet = None if adult else sheets.get(known[str(together[0]["title"])])
        works += [
            (adult, sheet if part is None else None, part, members)
            for part, members in _split_parts(together, sheet)
        ]

    titles, tags = [], []
    ranks: list[tuple[int, str, int]] = []
    for adult, sheet, part, members in works:
        ordered = order_sources(members)
        by_id = {str(row["id"]): row for row in members}
        best = by_id[ordered[0]]
        shelves = {str(row["genre"]) for row in members}
        genres = title_genres(shelves, sheet)
        names = {str(row["title_search"]) for row in members}
        if sheet:
            names |= {
                _fold(str(sheet.get(field) or ""))
                for field in ("title", "original_title")
            }
        years = Counter(row["year"] for row in members if row["year"])
        titles.append(
            (
                ordered[0],
                best["title"],
                best["title_search"],
                "\n".join(sorted(filter(None, names))),
                years.most_common(1)[0][0] if years else None,
                json.dumps(genres, ensure_ascii=False),
                int(adult),
                len(ordered),
                sheet["tmdb_id"] if sheet else None,
                part,
            )
        )
        ranks.extend(
            (by_id[item_id]["line"], ordered[0], rank)
            for rank, item_id in enumerate(ordered)
        )
        tags.extend(
            _tags("movie", ordered[0], genres, shelves, members, sections=not adult)
        )
    connection.executemany("INSERT INTO titles VALUES(?,?,?,?,?,?,?,?,?,?)", titles)
    _rank(connection, ranks)
    connection.executemany("INSERT OR IGNORE INTO title_tags VALUES(?,?,?,?)", tags)


def _tags(
    kind: str,
    title_id: str,
    genres: Iterable[str],
    shelves: Iterable[str],
    members: Iterable[Mapping[str, Any]],
    *,
    sections: bool,
) -> list[tuple[str, str, str, str]]:
    found = [(kind, "genre", genre, title_id) for genre in genres]
    if sections:
        found += [
            (kind, "section", section, title_id)
            for section in {cinema_sections.classify(shelf) for shelf in shelves}
            if section
        ]
    found += [
        (kind, "country", country, title_id)
        for country in {str(row["country"]) for row in members}
        if country
    ]
    return found


def _group_episodes(connection: sqlite3.Connection) -> None:
    """Fontes do mesmo episódio: mesma série, temporada e número."""
    groups: dict[object, list[Any]] = defaultdict(list)
    for row in connection.execute(
        "SELECT rowid AS line,id,title,series_id,season,episode,genre,quality,url,"
        "validation FROM items WHERE kind='episode'"
    ):
        numbered = row["series_id"] and row["episode"] is not None
        groups[
            # A temporada 0 é a dos especiais, não a primeira.
            (
                row["series_id"],
                1 if row["season"] is None else row["season"],
                row["episode"],
            )
            if numbered
            else row["id"]
        ].append(row)
    ranks: list[tuple[int, str, int]] = []
    for members in groups.values():
        lines = {str(row["id"]): row["line"] for row in members}
        ordered = order_sources(members)
        ranks.extend(
            (lines[item_id], ordered[0], rank) for rank, item_id in enumerate(ordered)
        )
    _rank(connection, ranks)


def _tag_series(connection: sqlite3.Connection, cache: Path | None) -> None:
    """Gêneros, seções e nomes de busca das séries já unidas."""
    connection.executescript(
        """
        ALTER TABLE series ADD COLUMN search TEXT NOT NULL DEFAULT '';
        ALTER TABLE series ADD COLUMN genres TEXT NOT NULL DEFAULT '[]';
        ALTER TABLE series ADD COLUMN adult INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE series ADD COLUMN distinct_episodes INTEGER NOT NULL DEFAULT 0;
        """
    )
    # A capa é a imagem que mais se repete entre os episódios. ``MAX(logo)`` podia
    # pegar o quadro de um episódio só, ou um "null" que a fonte escreveu.
    connection.execute(
        "UPDATE series SET logo=COALESCE((SELECT i.logo FROM items i "
        "WHERE i.series_id=series.id AND i.logo LIKE 'http%' GROUP BY i.logo "
        "ORDER BY COUNT(*) DESC,i.logo DESC LIMIT 1),'')"
    )
    shelves: dict[str, list[Any]] = defaultdict(list)
    for row in connection.execute(
        "SELECT DISTINCT series_id,genre,country FROM items "
        "WHERE kind='episode' AND series_id<>''"
    ):
        shelves[str(row["series_id"])].append(row)
    distinct = dict(
        connection.execute(
            "SELECT series_id,COUNT(DISTINCT title_id) FROM items "
            "WHERE kind='episode' AND series_id<>'' GROUP BY series_id"
        ).fetchall()
    )
    rows = connection.execute("SELECT id,title,title_search FROM series").fetchall()
    keys = {str(row["id"]): match_key(str(row["title"])) for row in rows}
    sheets = _sheets(cache, "series", keys.values())
    updates, tags = [], []
    for row in rows:
        series_id = str(row["id"])
        members = shelves[series_id]
        names = {str(member["genre"]) for member in members}
        # Uma cópia na estante errada não esconde a série das outras.
        plain = {n for n in names if not cinema_sections.ADULT_GENRE.search(n)}
        adult = bool(names) and not plain
        sheet = None if adult else sheets.get(keys[series_id])
        genres = title_genres(plain or names, sheet)
        search = {str(row["title_search"])}
        if sheet:
            search |= {
                _fold(str(sheet.get(field) or ""))
                for field in ("title", "original_title")
            }
        updates.append(
            (
                "\n".join(sorted(filter(None, search))),
                json.dumps(genres, ensure_ascii=False),
                int(adult),
                distinct.get(series_id, 0),
                series_id,
            )
        )
        tags.extend(
            _tags("series", series_id, genres, plain, members, sections=not adult)
        )
    connection.executemany(
        "UPDATE series SET search=?,genres=?,adult=?,distinct_episodes=? WHERE id=?",
        updates,
    )
    connection.executemany("INSERT OR IGNORE INTO title_tags VALUES(?,?,?,?)", tags)


def item_facets(connection: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Países e gêneros crus de ``items``: o resumo da visão por URL."""
    facets: dict[str, list[dict[str, Any]]] = {}
    for field, name in (("country", "countries"), ("genre", "genres")):
        facets[name] = [
            {"value": value, "count": count}
            for value, count in connection.execute(
                f"SELECT {field}, COUNT(*) total FROM items "
                f"WHERE {field}<>'' GROUP BY {field} ORDER BY total DESC, {field} "
                "LIMIT 100"
            )
        ]
    return facets


def _title_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    counts: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for kind, field, value, total in connection.execute(
        "SELECT kind,field,value,COUNT(*) FROM title_tags GROUP BY kind,field,value"
    ):
        counts[(kind, field)][value] = int(total)

    def facet(field: str, *kinds: str) -> list[dict[str, Any]]:
        merged: Counter[str] = Counter()
        for kind in kinds:
            merged.update(counts[(kind, field)])
        return [
            {"value": value, "count": count}
            for value, count in sorted(merged.items(), key=lambda x: (-x[1], x[0]))
        ]

    sections = (counts[("movie", "section")], counts[("series", "section")])
    movies, sources = connection.execute(
        f"SELECT COUNT(*),COALESCE(SUM(source_count),0) FROM titles WHERE {_ADULT_SQL}"
    ).fetchone()
    series, episodes = connection.execute(
        "SELECT COUNT(*),COALESCE(SUM(distinct_episodes),0) FROM series "
        f"WHERE {_ADULT_SQL}"
    ).fetchone()
    return {
        "movies": movies,
        "movie_sources": sources,
        "series": series,
        "episodes": episodes,
        "countries": facet("country", "movie", "series"),
        "genres": facet("genre", "movie", "series"),
        "genres_by": {
            "movies": facet("genre", "movie"),
            "series": facet("genre", "series"),
        },
        "sections": [
            cinema_sections.public(
                section, movies=sections[0][section], series=sections[1][section]
            )
            for section in cinema_sections.IDS
            if sections[0][section] or sections[1][section]
        ],
    }


def prepare(connection: sqlite3.Connection, cache: Path | None = None) -> int:
    """Antes da tabela ``series``: colunas novas e séries unidas."""
    _schema(connection)
    return unify_series(connection, cache)


def finish(connection: sqlite3.Connection, cache: Path | None = None) -> dict[str, int]:
    """Depois da tabela ``series``: títulos, fontes, gêneros e resumo."""
    factory, connection.row_factory = connection.row_factory, sqlite3.Row
    try:
        _group_movies(connection, cache)
        _group_episodes(connection)
        # Gravação não tem cópia: sem título próprio, todas dividiriam o vazio.
        connection.execute("UPDATE items SET title_id=id WHERE title_id=''")
        _tag_series(connection, cache)
        vod_order.rank(connection, cache)
    finally:
        connection.row_factory = factory
    connection.execute("CREATE INDEX idx_items_title ON items(title_id, source_rank)")
    summary = _title_summary(connection)
    connection.executemany(
        "INSERT INTO metadata(key,value) VALUES(?,?)",
        (
            ("summary_titles", json.dumps(summary, ensure_ascii=False)),
            (
                "summary_items",
                json.dumps(item_facets(connection), ensure_ascii=False),
            ),
        ),
    )
    return {"titles": int(summary["movies"]), "distinct_series": int(summary["series"])}


def published_counts(
    pointer_path: Path, pointer: Mapping[str, Any]
) -> tuple[int, int] | None:
    """Recupera a visão por título da própria geração, sem reagrupar as URLs."""
    run_id = pointer.get("run_id")
    if (
        not isinstance(run_id, str)
        or not run_id
        or Path(run_id).name != run_id
        or run_id == ".."
    ):
        return None
    database = pointer_path.parent / "vod-snapshots" / run_id / "vod.db"
    if not database.is_file() and pointer.get("snapshot"):
        database = Path(str(pointer["snapshot"])) / "vod.db"
    try:
        with closing(
            sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)
        ) as conn:
            if conn.execute(
                "SELECT value FROM metadata WHERE key='run_id'"
            ).fetchone() != (run_id,):
                return None
            # Mesmos grupos e filtro da visão publicada em _title_summary.
            movies, series = conn.execute(
                f"SELECT (SELECT COUNT(*) FROM titles WHERE {_ADULT_SQL}), "
                f"(SELECT COUNT(*) FROM series WHERE {_ADULT_SQL})"
            ).fetchone()
            return movies, series
    except (sqlite3.Error, OSError, ValueError):
        return None
