"""Títulos do VOD: cópias agrupadas, gêneros canônicos e resumo pronto."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest

import iptv_vod_catalog
import vod_titles
from addon_export import CATALOG_MOVIES, CatalogExport
from iptv_pipeline import Entry
from iptv_vod import build_vod_database
from iptv_vod_catalog import VIEW_TITLES, VOD_SNAPSHOT_CONTRACT, VodCatalog
from iptv_vod_metadata import MetadataCache, match_key


def _entry(url: str, title: str, kind: str, genre: str, **attrs: str) -> Entry:
    return Entry(
        source="fonte",
        source_url="https://source.example/list.m3u",
        source_group="vod",
        source_notes="",
        url=url,
        title=title,
        attrs={"iptv-vod-kind": kind, "genre": genre, **attrs},
    )


def _movie(url: str, title: str, genre: str = "Filmes", **attrs: str) -> Entry:
    return _entry(f"https://{url}", title, "movie", genre, **attrs)


def _episode(url: str, title: str, genre: str = "Séries", **attrs: str) -> Entry:
    return _entry(f"https://{url}", title, "series", genre, **attrs)


def _sheet(tmdb_id: int, title: str, original: str, *genres: str) -> dict[str, Any]:
    return {
        "tmdb_id": tmdb_id,
        "imdb_id": f"tt{tmdb_id:07d}",
        "title": title,
        "original_title": original,
        "year": 2020,
        "genres": list(genres),
    }


def _catalog(
    tmp_path: Path, entries: list[Entry], sheets: dict[tuple[str, str], dict[str, Any]]
) -> VodCatalog:
    cache = MetadataCache(tmp_path / "fichas.db")
    for (kind, key), sheet in sheets.items():
        cache.store(kind, key, sheet)
    database = tmp_path / "vod.db"
    build_vod_database(entries, database, metadata_cache=cache.path)
    return VodCatalog(tmp_path / "ausente.json", database, cache.path)


# -- gêneros -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("shelf", "genres"),
    [
        ("FILMES / DRAMA ♥️", ["Drama"]),
        ("Filmes | Fantasia e Ficcao", ["Ficção científica", "Fantasia"]),
        ("Movies | Noir e Suspense", ["Suspense"]),
        ("FILMES / NACIONAIS ✅", ["Nacionais"]),
        ("DESENHO", ["Infantil", "Animação"]),
        ("SÉRIES / CRUNCHOROLL ⚔️", ["Animação"]),
        ("XXX_movies_OLD", ["Adultos"]),
        ("Filmes", []),
        ("Series | Netflix", []),
        # O nome da obra depois da barra não é estante.
        ("Série | CRIADAS E MALVADAS: GUERRA S01", []),
        ("Dorama | ROMÂNTICOS ANÔNIMOS S01", ["Drama"]),
        ("Reality | iLHA DA TENTAÇÃO S02", ["Reality e variedades"]),
    ],
)
def test_shelf_names_become_canonical_genres(shelf: str, genres: list[str]) -> None:
    assert vod_titles.shelf_genres(shelf) == genres


def test_sheet_genres_win_and_the_shelf_only_adds_what_tmdb_lacks() -> None:
    assert vod_titles.sheet_genres(
        ["Thriller", "Sci-Fi & Fantasy", "Cinema TV", "Desconhecido", "Thriller"]
    ) == ["Suspense", "Ficção científica", "Fantasia"]
    assert vod_titles.title_genres(
        {"Filmes | Terror", "Filmes | Nacionais"}, {"genres": ["Comédia"]}
    ) == ["Comédia", "Nacionais"]
    assert vod_titles.title_genres({"Filmes | Terror", "Drama"}, None) == [
        "Terror",
        "Drama",
    ]
    assert vod_titles.title_genres(
        {"Drama", "FILMES PORNO"}, {"genres": ["Drama"]}
    ) == ["Adultos"]
    assert len(vod_titles.GENRES) == len(set(vod_titles.GENRES)) == 25


# -- ordem das fontes ----------------------------------------------------------


def _row(item_id: str, url: str, **values: str) -> dict[str, str]:
    return {
        "id": item_id,
        "url": url,
        "title": "Filme",
        "genre": "Filmes",
        "quality": "",
        "validation": "sampled",
        **values,
    }


def test_sources_go_from_proven_and_dubbed_to_subtitled() -> None:
    rows = [
        _row("leg", "https://a.example/1.mp4", title="Filme [L]"),
        _row("estante", "https://b.example/1.mp4", genre="Filmes | Legendados"),
        _row("mkv", "https://c.example/1.mkv", title="Filme Dublado"),
        _row("mp4", "https://d.example/1.mp4", title="Filme Dublado"),
        _row("4k", "https://e.example/1.mp4", title="Filme Dublado", quality="4K"),
        _row("provada", "https://f.example/1.mp4", validation="verified"),
        _row("comum", "https://g.example/1.mp4"),
    ]
    assert vod_titles.order_sources(rows) == [
        "provada",
        "mp4",
        "4k",
        "mkv",
        "comum",
        "estante",
        "leg",
    ]


def test_second_source_comes_from_another_server() -> None:
    rows = [
        _row("a1", "https://a.example/1.mp4"),
        _row("a2", "https://a.example/2.mp4"),
        _row("b1", "https://b.example/1.mp4"),
        _row("a3", "https://a.example/3.mp4"),
    ]
    assert vod_titles.order_sources(rows) == ["a1", "b1", "a2", "a3"]


# -- filmes --------------------------------------------------------------------


MOVIES = [
    _movie("a.example/m/1.mp4", "O Resgate (2020)", "FILMES / AÇÃO ❌"),
    _movie(
        "b.example/m/1.mp4",
        "O Resgate (2020) [L]",
        "Filmes | Acao",
        **{"tvg-logo": "https://img.example/resgate.jpg", "tvg-country": "BR"},
    ),
    _movie("c.example/m/9.mp4", "Extraction (2020)", "US Movies"),
    _movie("a.example/m/2.mp4", "Sem Ficha", "Filmes | Terror"),
    _movie("a.example/m/3.mp4", "O Resgate (2020)", "XXX_mix"),
    _movie("a.example/m/4.mp4", "Turma Azul", "Infantis"),
]
MOVIE_SHEETS = {
    ("movie", "o resgate|2020"): _sheet(7, "O Resgate", "Extraction", "Ação"),
    ("movie", "extraction|2020"): _sheet(7, "O Resgate", "Extraction", "Ação"),
}


def test_copies_of_a_movie_become_one_title(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, MOVIES, MOVIE_SHEETS)
    page = catalog.movies(view=VIEW_TITLES)
    assert page["view"] == VIEW_TITLES and page["total"] == 3
    movie = next(item for item in page["items"] if item["source_count"] == 3)
    assert movie["genres"] == ["Ação"] and movie["genre"] == "Ação"
    assert movie["logo"] == "https://img.example/resgate.jpg"
    assert movie["country"] == "BR" and movie["meta"]["tmdb_id"] == 7
    assert [source["audio"] for source in movie["sources"]] == ["", "", "legendado"]
    # Quem ignora ``sources`` toca a primeira.
    assert movie["url"] == movie["sources"][0]["url"] and movie["audio"] == ""
    assert set(movie["sources"][0]) == {
        "id",
        "title",
        "url",
        "headers",
        "quality",
        "audio",
        "language",
        "source",
    }
    # A visão antiga continua com uma linha por URL.
    assert catalog.movies()["total"] == 5


@pytest.mark.parametrize("step", [1, -1])
def test_year_tie_does_not_depend_on_the_playlist_order(
    tmp_path: Path, step: int
) -> None:
    """Quem decidia era a ordem de um índice: mexer nele mudava o ano publicado."""
    entries = [
        _movie("https://a.example/movie/1.mp4", "O Cerco (2021)", "Ação"),
        _movie("https://b.example/movie/2.mp4", "O Cerco (2023)", "Drama"),
    ]
    sheet = _sheet(9, "O Cerco", "The Siege")
    sheets = {("movie", f"o cerco|{year}"): sheet for year in (2021, 2023)}
    page = _catalog(tmp_path, entries[::step], sheets).movies(view=VIEW_TITLES)
    assert [(item["source_count"], item["year"]) for item in page["items"]] == [
        (2, 2021)
    ]


def test_title_view_searches_any_name_and_filters_by_tag(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, MOVIES, MOVIE_SHEETS)

    def total(**filters: str) -> int:
        return int(catalog.movies(view=VIEW_TITLES, **filters)["total"])

    assert total(query="extraction") == total(query="resgate") == 1
    assert total(genre="Terror") == 1
    assert total(country="br") == 1
    assert total(section="desenho") == 1
    assert total(genre="Inexistente") == 0
    # O homônimo adulto fica à parte e só aparece quando é pedido.
    adult = catalog.movies(view=VIEW_TITLES, genre="Adultos")
    assert adult["total"] == 1 and adult["items"][0]["meta"] is None
    assert adult["items"][0]["source_count"] == 1


def test_copies_and_external_id_return_every_source(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, MOVIES, MOVIE_SHEETS)
    movie = catalog.movies(view=VIEW_TITLES, query="resgate")["items"][0]
    ids = [source["id"] for source in movie["sources"]]
    assert [copy["id"] for copy in catalog.copies(ids[-1])] == ids
    assert [item["id"] for item in catalog.titles_matching("movie", "extraction")] == (
        ids
    )
    assert catalog.copies("vod_inexistente") == []
    assert VodCatalog(tmp_path / "nada.json").copies(ids[0]) == []


def test_untitled_movies_are_not_merged(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        [_movie("a.example/1.mp4", "!!!"), _movie("a.example/2.mp4", "???")],
        {},
    )
    assert catalog.movies(view=VIEW_TITLES)["total"] == 2


def _titles(catalog: VodCatalog, **filters: str) -> dict[str, int]:
    """Título da melhor fonte e quantas fontes ele tem."""
    page = catalog.movies(view=VIEW_TITLES, limit=100, **filters)
    return {item["title"]: item["source_count"] for item in page["items"]}


@pytest.mark.parametrize(
    ("text", "part"),
    [
        ("(Parte 2)", 2),
        ("[PARTE 3 FINAL]", 3),
        ("Kill Bill Vol. 1", 1),
        ("Duna: Parte Dois", 2),
        ("Sexta-Feira 13 - Parte IV", 4),
        ("It Capítulo 2", 2),
        ("volume xx", None),
        ("Partida 2", None),
        ("Shrek 2", None),
        ("Matrix (PT 5.1)", None),
        ("Duna (2ª Parte)", 2),
        ("Duna (Terceira Parte)", 3),
    ],
)
def test_part_number_reads_digits_roman_and_words(text: str, part: int | None) -> None:
    assert vod_titles.part_number(text) == part


def test_parts_in_brackets_are_different_movies(tmp_path: Path) -> None:
    sheet = _sheet(7, "Duna", "Dune", "Aventura")
    rocky = _sheet(6, "Rocky: Um Lutador", "Rocky", "Drama")
    # As chaves dos arquivos numerados acham a ficha do primeiro filme.
    file_keys = {
        ("movie", match_key(name)[0]): rocky for name in ("Rocky.2", "Rocky.3")
    }
    catalog = _catalog(
        tmp_path,
        [
            _movie("a.example/d1.mp4", "Duna (Parte 1)"),
            _movie("b.example/d1.mp4", "Duna"),
            _movie("a.example/d2.mp4", "Duna (Parte 2)"),
            _movie("b.example/d2.mp4", "Duna [Parte 2] [L]"),
            _movie("a.example/n1.mp4", "Ninfa [Volume 1] (2013)"),
            _movie("a.example/n2.mp4", "Ninfa [Volume 2] (2013)"),
            _movie("a.example/r1.mp4", "Rocky"),
            _movie("a.example/r2.mp4", "Rocky.2"),
            _movie("a.example/r3.mp4", "Rocky.3"),
            *(
                _movie(f"a.example/c{number}.mp4", f"Camelot.{number}")
                for number in range(1, 12)
            ),
        ],
        {("movie", "duna"): sheet, ("movie", "rocky"): rocky, **file_keys},
    )
    found = _titles(catalog)
    assert sorted(found.values()) == [1, 1, 1, 1, 1, 2, 2, 11]
    second = catalog.movies(view=VIEW_TITLES, query="parte 2")["items"][0]
    assert {source["title"] for source in second["sources"]} == {
        "Duna (Parte 2)",
        "Duna [Parte 2] [L]",
    }
    # A ficha é da primeira parte: a segunda não a empresta em nenhuma visão.
    assert second["meta"] is None and second["genres"] == []
    metas = {item["title"]: item["meta"] for item in catalog.movies(limit=100)["items"]}
    assert metas["Duna"]["title"] == metas["Duna (Parte 1)"]["title"] == "Duna"
    assert metas["Duna (Parte 2)"] is None
    # "Rocky.2" tem a chave de "Rocky" sem dizer "parte" no nome.
    page = catalog.movies(view=VIEW_TITLES, query="rocky")
    assert [item["meta"] and item["meta"]["title"] for item in page["items"]] == [
        "Rocky: Um Lutador",
        None,
        None,
    ]
    assert catalog.item(page["items"][1]["id"])["meta"] is None


def test_sheet_joins_translated_names_but_not_two_parts(tmp_path: Path) -> None:
    lego = _sheet(8, "Lego: O Filme", "Lego", "Animação")
    dune = _sheet(9, "Duna: Parte Dois", "Dune: Part Two", "Aventura")
    catalog = _catalog(
        tmp_path,
        [
            _movie("a.example/l1.mp4", "Lego Parte 1"),
            _movie("a.example/l2.mp4", "Lego Parte 2"),
            _movie("a.example/l.mp4", "Lego"),
            _movie("a.example/d.mp4", "Duna Parte 2"),
            _movie("b.example/d.mp4", "Dune Part Two"),
            _movie("c.example/d.mp4", "Arrakis 2"),
        ],
        {
            ("movie", "lego"): lego,
            ("movie", "lego parte 1"): lego,
            ("movie", "lego parte 2"): lego,
            ("movie", "duna parte 2"): dune,
            ("movie", "dune part two"): dune,
            ("movie", "arrakis 2"): dune,
        },
    )
    assert sorted(_titles(catalog).values()) == [1, 2, 3]
    assert _titles(catalog, query="lego parte 2") == {"Lego Parte 2": 1}
    (second,) = catalog.movies(view=VIEW_TITLES, query="lego parte 2")["items"]
    assert second["meta"] is None


def test_second_part_keeps_the_sheet_that_is_its_own(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        [_movie("a.example/d.mp4", "Duna (Parte 2)")],
        {("movie", "duna"): _sheet(9, "Duna: Parte Dois", "Dune: Part Two", "Drama")},
    )
    (item,) = catalog.movies(view=VIEW_TITLES)["items"]
    assert item["meta"]["title"] == "Duna: Parte Dois"
    # Ficha que chega depois do agrupamento também aparece.
    assert catalog.item(item["id"])["meta"]["title"] == "Duna: Parte Dois"


def test_a_recording_is_its_own_only_source(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        [
            _entry(f"https://a.example/g{n}.mp4", f"Jornal {n}", "recording", shelf)
            for n, shelf in enumerate(("Programas", "Programas", "XXX ADULTOS"))
        ],
        {},
    )
    for item in catalog.recordings()["items"]:
        assert [copy["id"] for copy in catalog.copies(item["id"])] == [item["id"]]


# -- séries --------------------------------------------------------------------


def test_adult_episodes_do_not_mix_with_the_homonym_series(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        [
            _episode("a.example/1.mp4", "Desejo S01E01", "Séries | Drama"),
            _episode("b.example/1.mp4", "Desejo S01E01", "XXX ADULTOS"),
            _episode("b.example/2.mp4", "Desejo S01E02", "XXX ADULTOS"),
            _episode("c.example/2.mp4", "Desejo [L] S01E02", "XXX ADULTOS"),
        ],
        {},
    )
    for view in ("", VIEW_TITLES):
        # A cópia adulta não esconde a série comum, nem entra nela.
        (plain,) = catalog.series(view=view)["items"]
        detail = catalog.episodes(plain["id"], view=view)
        assert [item["url"] for item in detail["items"]] == ["https://a.example/1.mp4"]
    (adult,) = catalog.series(view=VIEW_TITLES, genre="Adultos")["items"]
    assert adult["id"] != plain["id"]
    detail = catalog.episodes(adult["id"], view=VIEW_TITLES)
    assert [item["source_count"] for item in detail["items"]] == [1, 2]


def test_adult_swim_is_animation_and_not_adult_content(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        [
            _episode("a.example/1.mp4", "Rick S01E01", "Series | Animação"),
            _episode("b.example/2.mp4", "Rick S01E02", "Series | Adult Swim"),
        ],
        {},
    )
    (series,) = catalog.series(view=VIEW_TITLES)["items"]
    assert series["episode_count"] == 2


def test_season_zero_is_not_the_first_season(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        [
            _episode("a.example/0.mp4", "Farol S00E01"),
            _episode("a.example/1.mp4", "Farol S01E01"),
        ],
        {},
    )
    (series,) = catalog.series(view=VIEW_TITLES)["items"]
    assert series["episode_count"] == 2
    detail = catalog.episodes(series["id"], season=1, view=VIEW_TITLES)
    assert [item["source_count"] for item in detail["items"]] == [1]
    assert len(catalog.copies(detail["items"][0]["id"])) == 1


SERIES = [
    _episode("a.example/s/1.mp4", "A Casa S01E01", "Series | Netflix"),
    _episode("a.example/s/2.mp4", "A Casa S01E02", "Series | Netflix"),
    _episode("b.example/s/1.mp4", "A Casa [L] S01E01", "Series | Legendadas"),
    _episode("c.example/s/1.mp4", "The House S01E01", "Series | Dorama"),
    _episode("c.example/s/9.mp4", "Casarão S01E01", "Series | Netflix"),
    _episode("c.example/s/8.mp4", "Oculta S01E01", "XXX_series"),
]
SERIES_SHEETS = {
    ("series", "a casa"): _sheet(5, "A Casa", "The House", "Crime"),
    ("series", "the house"): _sheet(5, "A Casa", "The House", "Crime"),
    # Ficha errada: o nome não é nenhum dos oficiais dela.
    ("series", "casarao"): _sheet(5, "A Casa", "The House", "Crime"),
}


def test_series_join_by_name_or_official_title_only(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, SERIES, SERIES_SHEETS)
    page = catalog.series(view=VIEW_TITLES)
    assert [item["title"] for item in page["items"]] == ["A Casa", "Casarão"]
    house = page["items"][0]
    assert house["episode_count"] == 2 and house["season_count"] == 1
    assert house["genres"] == ["Crime"]
    assert catalog.series(view=VIEW_TITLES, query="the house")["total"] == 2
    assert catalog.series(view=VIEW_TITLES, section="dorama")["total"] == 1
    assert catalog.series(view=VIEW_TITLES, genre="Adultos")["total"] == 1

    detail = catalog.episodes(house["id"], view=VIEW_TITLES)
    assert detail["seasons"] == [{"season": 1, "episode_count": 2}]
    assert [item["source_count"] for item in detail["items"]] == [3, 1]
    assert [s["audio"] for s in detail["items"][0]["sources"]] == ["", "", "legendado"]
    assert catalog.titles_matching("series", "the house")[0]["id"] == house["id"]


def test_saved_id_of_a_joined_series_still_opens(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, SERIES, SERIES_SHEETS)
    with contextlib.closing(sqlite3.connect(tmp_path / "vod.db")) as connection:
        aliases = dict(
            connection.execute("SELECT id,series_id FROM series_aliases").fetchall()
        )
    assert len(aliases) == 2
    for old, current in aliases.items():
        assert catalog.episodes(old)["series"]["id"] == current
        assert catalog.episodes(old, view=VIEW_TITLES)["series"]["id"] == current
        videos = catalog.series_videos(old)
        assert videos is not None and videos["series"]["id"] == current
    missing = catalog.episodes("series_x", view=VIEW_TITLES)
    assert missing["available"] is True and missing["series"] is None


# -- resumo --------------------------------------------------------------------


def test_summary_of_titles_is_ready_in_the_database(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, [*MOVIES, *SERIES], {**MOVIE_SHEETS, **SERIES_SHEETS})
    summary = catalog.summary(view=VIEW_TITLES)
    assert summary["view"] == VIEW_TITLES
    assert (summary["movies"], summary["movie_sources"]) == (3, 5)
    assert (summary["series"], summary["episodes"]) == (2, 3)
    assert {"value": "Ação", "count": 1} in summary["genres"]
    assert {row["value"] for row in summary["genres"]} <= set(vod_titles.GENRES)
    assert summary["genres_by"]["series"][0] == {"value": "Crime", "count": 2}
    assert [(s["id"], s["movies"], s["series"]) for s in summary["sections"]] == [
        ("dorama", 0, 1),
        ("desenho", 1, 0),
    ]
    old = catalog.summary()
    assert old["movies"] == 6 and "view" not in old
    assert {"value": "FILMES / AÇÃO ❌", "count": 1} in old["genres"]


def test_old_manifest_genre_still_works_on_the_old_snapshot(tmp_path: Path) -> None:
    export = CatalogExport(_legacy(tmp_path), None)  # type: ignore[arg-type]
    page = export.catalog("movie", CATALOG_MOVIES, {"genre": "FILMES / AÇÃO ❌"})
    assert page is not None and len(page["metas"]) == 1


def _legacy(tmp_path: Path) -> VodCatalog:
    """Banco como a 1.26 publicava: sem títulos nem resumo pronto."""
    _catalog(tmp_path, MOVIES, {})
    with contextlib.closing(sqlite3.connect(tmp_path / "vod.db")) as connection:
        for table in ("titles", "title_tags", "series_aliases"):
            connection.execute(f"DROP TABLE {table}")
        connection.execute("DELETE FROM metadata WHERE key LIKE 'summary_%'")
        connection.commit()
    return VodCatalog(tmp_path / "ausente.json", tmp_path / "vod.db")


def test_older_snapshot_answers_the_new_view_with_the_old_shape(tmp_path: Path) -> None:
    catalog = _legacy(tmp_path)
    page = catalog.movies(view=VIEW_TITLES)
    assert "view" not in page and page["total"] == 5
    summary = catalog.summary(view=VIEW_TITLES)
    assert "view" not in summary and summary["movies"] == 6
    assert {"value": "Infantis", "count": 1} in summary["genres"]
    assert len(catalog.titles_matching("movie", "o resgate")) == 3
    item = page["items"][0]
    assert catalog.copies(item["id"])[0]["url"] == item["url"]
    assert catalog.copies("vod_inexistente") == []


# -- troca de geração ----------------------------------------------------------


def _publish(tmp_path: Path, run_id: str, title: str, mtime: int) -> Path:
    snapshot = tmp_path / "vod-snapshots" / run_id
    snapshot.mkdir(parents=True)
    database = snapshot / "vod.db"
    build_vod_database([_movie("a.example/1.mp4", title)], database, run_id=run_id)
    (snapshot / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "contract": VOD_SNAPSHOT_CONTRACT,
                "sha256": {"vod.db": hashlib.sha256(database.read_bytes()).hexdigest()},
            }
        ),
        encoding="utf-8",
    )
    pointer = tmp_path / "vod-current.json"
    pointer.write_text(
        json.dumps({"run_id": run_id, "snapshot": str(snapshot)}), encoding="utf-8"
    )
    os.utime(pointer, (mtime, mtime))
    return pointer


def test_new_generation_is_verified_outside_the_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pointer = _publish(tmp_path, "run-1", "Primeiro", 1_000)
    catalog = VodCatalog(pointer, background=True)
    catalog.warm()
    assert catalog.run_id() == "run-1"

    release = threading.Event()
    verify = iptv_vod_catalog._verified_snapshot

    def slow(path: Path) -> tuple[Path | None, dict[str, Any]]:
        assert release.wait(10)
        return verify(path)

    monkeypatch.setattr(iptv_vod_catalog, "_verified_snapshot", slow)
    _publish(tmp_path, "run-2", "Segundo", 2_000)
    # O hash da geração nova ainda roda: o pedido segue na anterior.
    assert catalog.run_id() == "run-1"
    assert catalog.movies(view=VIEW_TITLES)["items"][0]["title"] == "Primeiro"
    worker = catalog._verifying
    assert worker is not None
    release.set()
    worker.join(10)
    assert catalog.run_id() == "run-2"
    assert catalog.movies(view=VIEW_TITLES)["items"][0]["title"] == "Segundo"


def test_request_from_the_old_generation_does_not_answer_for_the_new(
    tmp_path: Path,
) -> None:
    pointer = _publish(tmp_path, "run-1", "Primeiro", 1_000)
    catalog = VodCatalog(pointer)
    old = catalog._connect()
    assert old is not None
    with contextlib.closing(old):
        _publish(tmp_path, "run-2", "Segundo", 2_000)
        assert catalog.run_id() == "run-2"
        # O pedido abriu o banco antes da troca e só agora calcula.
        assert catalog._memo(old, "grouped", lambda: False) is False
    page = catalog.movies(view=VIEW_TITLES)
    assert page["view"] == VIEW_TITLES
    assert page["items"][0]["title"] == "Segundo"


def test_published_counts_require_matching_external_snapshot(tmp_path):
    snapshot = tmp_path / "externo"
    snapshot.mkdir()
    _publish(snapshot, "original", "Filme", 1)
    pointer = tmp_path / "vod-current.json"
    external = str(snapshot / "vod-snapshots" / "original")
    assert vod_titles.published_counts(
        pointer, {"run_id": "original", "snapshot": external}
    ) == (1, 0)
    assert (
        vod_titles.published_counts(pointer, {"run_id": "outro", "snapshot": external})
        is None
    )
