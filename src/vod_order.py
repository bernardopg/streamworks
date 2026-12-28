"""Ordem padrão do Cinema: o que interessa abre a lista, não os símbolos.

A lista era alfabética e abria pelos títulos com "#"; Programas abria pelos
comerciais dos anos 50 (CAT-09). A posição de cada título é decidida uma vez,
na geração do snapshot, e gravada em ``list_order``: é única dentro da tabela,
então a paginação não repete nem pula título, e o servidor só lê um índice.

A ordem usa o que o catálogo tem: capa, nota e ano. A data de entrada não está
nele (cada snapshot é refeito do zero), então não participa.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from iptv_vod import COMMERCIAL_GENRE
from iptv_vod_metadata import lookup_cached, match_key

#: Nota de quem não tem voto, e quantos votos valem tanto quanto ela: um 10
#: com três votos não passa à frente de um 8 com dez mil. Com 100, a lista de
#: verdade abria por títulos obscuros de nota 9 e poucas dezenas de votos.
NEUTRAL_RATING = 6.0
NEUTRAL_VOTES = 500
#: Quanto a nota cai por ano de idade, e o teto da queda. Um clássico de nota
#: 8,7 ainda empata com um lançamento de nota 6,7.
AGE_PENALTY = 0.05
MAX_AGE_PENALTY = 2.0
#: A nota do IMDb chega sem a contagem de votos. O peso dela é o número de votos
#: do TMDB, que diz se o título é conhecido; este é o mínimo.
IMDB_VOTES = 20


def score(sheet: Mapping[str, Any], year: int | None, current_year: int) -> float:
    """Nota ponderada pelos votos, menos a idade; sem ano, a idade é a máxima."""
    votes = int(sheet.get("vote_count") or 0)
    rating = float(sheet.get("vote") or 0)
    if imdb := sheet.get("imdb_rating"):
        rating = (rating + float(imdb)) / 2 if rating else float(imdb)
        votes = max(votes, IMDB_VOTES)
    if not rating:
        votes = 0
    weighted = (rating * votes + NEUTRAL_RATING * NEUTRAL_VOTES) / (
        votes + NEUTRAL_VOTES
    )
    age = max(0, current_year - year) * AGE_PENALTY if year else MAX_AGE_PENALTY
    return round(weighted - min(age, MAX_AGE_PENALTY), 4)


def order_key(
    *,
    title: str,
    item_id: str,
    logo: str,
    year: int | None,
    sheet: Mapping[str, Any],
    current_year: int,
    commercial: bool = False,
) -> tuple[Any, ...]:
    """Chave de ordenação de um título; o id no fim desfaz qualquer empate.

    Só conta como capa a imagem que os clientes mostram: a da ficha ou um logo
    em https (o Hub barra http). ``title`` vem sem acento e em minúsculas.
    """
    cover = bool(sheet.get("poster_path")) or logo.startswith("https://")
    sheet_year = str(sheet.get("year") or "")
    known = int(sheet_year) if sheet_year.isdecimal() else year
    return (
        commercial,
        not cover,
        -score(sheet, known, current_year),
        not title[:1].isalnum(),
        title,
        item_id,
    )


def _write(
    connection: sqlite3.Connection, table: str, keys: Iterable[tuple[Any, ...]]
) -> None:
    connection.executemany(
        f"UPDATE {table} SET list_order=? WHERE id=?",
        ((place, key[-1]) for place, key in enumerate(sorted(keys), start=1)),
    )


def rank(
    connection: sqlite3.Connection,
    cache: Path | None = None,
    *,
    current_year: int | None = None,
) -> None:
    """Grava ``list_order`` em ``titles``, ``series`` e nas linhas de ``items``."""
    now = current_year or datetime.now(timezone.utc).year
    for table in ("titles", "series", "items"):
        connection.execute(
            f"ALTER TABLE {table} ADD COLUMN list_order INTEGER NOT NULL DEFAULT 0"
        )
    # A capa do filme é a da primeira fonte que tem uma, como na resposta.
    logos = {
        str(title_id): str(logo)
        for title_id, logo in connection.execute(
            "SELECT title_id,logo FROM items WHERE kind='movie' AND logo<>'' "
            "ORDER BY source_rank DESC"
        )
    }
    movies = connection.execute(
        # A parte separada não usa a ficha da primeira, e o adulto não tem ficha.
        "SELECT id,title,title_search,year,adult OR part IS NOT NULL FROM titles"
    ).fetchall()
    series = connection.execute(
        "SELECT id,title,title_search,year,adult,logo FROM series"
    ).fetchall()
    for table, kind, rows in (
        ("titles", "movie", movies),
        ("series", "series", series),
    ):
        refs = {str(row[0]): match_key(str(row[1])) for row in rows if not row[4]}
        sheets = lookup_cached(cache, kind, set(refs.values())) if cache else {}
        _write(
            connection,
            table,
            [
                order_key(
                    title=str(row[2]),
                    item_id=str(row[0]),
                    logo=str(row[5]) if kind == "series" else logos.get(row[0], ""),
                    year=row[3],
                    sheet=sheets.get(refs.get(str(row[0]), ""), {}),
                    current_year=now,
                )
                for row in rows
            ],
        )
    # Visão por URL (clientes antigos e o addon): as fontes seguem o título.
    copies = connection.execute(
        "SELECT i.id FROM items i JOIN titles t ON t.id=i.title_id "
        "WHERE i.kind='movie' ORDER BY t.list_order,i.source_rank,i.id"
    ).fetchall()
    connection.executemany(
        "UPDATE items SET list_order=? WHERE id=?",
        [(place, row[0]) for place, row in enumerate(copies, start=1)],
    )
    _write(
        connection,
        "items",
        [
            order_key(
                title=str(row[1]),
                item_id=str(row[0]),
                logo=str(row[2]),
                year=row[3],
                sheet={},
                current_year=now,
                commercial=row[4] == COMMERCIAL_GENRE,
            )
            for row in connection.execute(
                "SELECT id,title_search,logo,year,genre FROM items "
                "WHERE kind='recording'"
            ).fetchall()
        ],
    )
    connection.execute("CREATE INDEX idx_titles_order ON titles(adult, list_order)")
    connection.execute("CREATE INDEX idx_series_order ON series(list_order)")
    connection.execute(
        "CREATE INDEX idx_items_order ON items(kind, list_order) WHERE kind<>'episode'"
    )
