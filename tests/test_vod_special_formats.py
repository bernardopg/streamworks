"""Partida, comercial e curta avulso não são filme nem série no Cinema."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

import pytest

from iptv_vod import (
    COMMERCIAL_GENRE,
    SHORT_GENRE,
    build_vod_database,
    extract_vod_metadata,
    special_format,
)
from test_vod_catalog import _entry


@pytest.mark.parametrize(
    ("title", "series", "group", "expected"),
    [
        ("Time Azul 2x0 Time Verde", "", "Esportes", "sport"),
        ("Final da Copa Regional 2005", "", "Futebol", "sport"),
        ("Time Azul vs Time Verde", "", "Sports", "sport"),
        ("Formula 1 (2024) Round 01", "", "Formula 1", "sport"),
        # Documentário na estante de esporte e "vs." fora dela.
        ("A História do Time Azul", "", "Futebol", ""),
        ("Monstro vs. Robô", "", "Filmes | Ação", ""),
        ("Commercial Break", "", "Filmes", ""),
        ("Classic Commercial for Marca X", "", "Filmes", "commercial"),
        ("Marca X TV Commercial", "", "Filmes", "commercial"),
        ("Marca X S01E01 - Toy Commercial", "Marca X", "Series", "commercial"),
        # Episódio normal que cita os comerciais.
        ("Ronda S01E02 - w/commercials", "Ronda", "Series", ""),
    ],
)
def test_special_format(title: str, series: str, group: str, expected: str) -> None:
    assert special_format(title, series, group) == expected


def test_match_score_is_not_a_season() -> None:
    entry = _entry(
        "https://vod.example/movie/jogo.mp4",
        title="Time Azul 2x0 Time Verde",
        group="Esportes",
        attrs={"iptv-vod-kind": "series"},
    )

    metadata = extract_vod_metadata(entry)

    assert (metadata.kind, metadata.series_title) == ("recording", "")
    assert (metadata.season, metadata.episode) == (None, None)


def _episode(name: str, title: str) -> object:
    return _entry(
        f"https://vod.example/series/{name}.mp4",
        title=title,
        group="Series | Clássicas",
        attrs={"iptv-vod-kind": "series"},
    )


def test_catalog_separates_shorts_and_commercials(tmp_path: Path) -> None:
    database = tmp_path / "vod.db"
    entries = [
        _episode("curta", "Terra dos Balões S01E01 - Terra dos Balões"),
        _episode(
            "comercial",
            "Classic Commercial for Marca X S01E01 - Classic Commercial for Marca X",
        ),
        # Um episódio com nome próprio continua sendo série.
        _episode("piloto", "Ronda S01E01 - O Começo"),
        # Dois episódios: o nome repetido no primeiro não basta.
        _episode("a1", "Patrulha S01E01 - Patrulha"),
        _episode("a2", "Patrulha S01E02 - A Volta"),
    ]

    summary = build_vod_database(entries, database)  # type: ignore[arg-type]

    with contextlib.closing(sqlite3.connect(database)) as connection:
        items = {
            title: (kind, genre, series, season, episode)
            for title, kind, genre, series, season, episode in connection.execute(
                "SELECT title,kind,genre,series_title,season,episode FROM items"
            )
        }
        series = {row[0] for row in connection.execute("SELECT title FROM series")}
        found = connection.execute(
            "SELECT kind FROM items WHERE title_search='terra dos baloes'"
        ).fetchall()
    assert items["Terra dos Balões"] == ("movie", SHORT_GENRE, "", None, None)
    assert found == [("movie",)]
    commercial = next(row for title, row in items.items() if "Commercial" in title)
    assert commercial == ("recording", COMMERCIAL_GENRE, "", None, None)
    assert series == {"Ronda", "Patrulha"}
    assert (summary["movies"], summary["episodes"], summary["recordings"]) == (1, 3, 1)


@pytest.mark.parametrize(
    ("title", "advert"),
    [
        ("01 CANAL DO USUARIO Atualizado EM 01/01/24", True),
        ("Renda pela Internet (00)90000-0000", True),
        ("Mimos (00 )90000 0000", True),
        ("t.me/grupo_fixture", True),
        ("Ganhe dinheiro assistindo VIDEOS", True),
        # Obras que só parecem propaganda.
        ("Venda de Fogo", False),
        ("Assine Aquí", False),
        ("Ganhar Dinheiro Não É Tudo", False),
        ("Obra (2017) 2001", False),
    ],
)
def test_catalog_drops_adverts_of_the_source(
    tmp_path: Path, title: str, advert: bool
) -> None:
    database = tmp_path / "vod.db"
    entries = [
        _entry("https://vod.example/movie/1.mp4", title=title),
        _entry("https://vod.example/movie/2.mp4", title="Filme Fixture"),
    ]

    summary = build_vod_database(entries, database)  # type: ignore[arg-type]

    assert summary["movies"] == (1 if advert else 2)
