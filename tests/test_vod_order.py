"""Ordem padrão do Cinema (CAT-09): capa, nota e ano antes do alfabeto."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

import control_room_server as crs
import vod_order
from iptv_pipeline import Entry
from iptv_vod import build_vod_database
from iptv_vod_catalog import VIEW_TITLES, VodCatalog
from iptv_vod_metadata import MetadataCache, match_key, meta_key
from test_control_room_http_contracts import request, server_for

COVER = "https://img.example/capa.jpg"


def _entry(path: str, title: str, kind: str, logo: str = "", genre: str = "") -> Entry:
    return Entry(
        source="fixture",
        source_url="https://source.example/list.m3u",
        source_group="country/br/test",
        source_notes="",
        url=f"https://vod.example/{path}.mp4",
        title=title,
        attrs={
            "iptv-vod-kind": kind,
            "tvg-logo": logo,
            "genre": genre or "Drama",
        },
    )


def _build(tmp_path: Path, entries: list[Entry], **sheets: dict[str, Any]) -> Path:
    cache = MetadataCache(tmp_path / "fichas.db")
    for title, sheet in sheets.items():
        kind = sheet.pop("kind", "movie")
        cache.store(kind, meta_key(*match_key(title)), {"title": title, **sheet})
    database = tmp_path / "vod.db"
    build_vod_database(entries, database, metadata_cache=cache.path, run_id="run-1")
    return database


def _catalog(tmp_path: Path, entries: list[Entry], **sheets: Any) -> VodCatalog:
    database = _build(tmp_path, entries, **sheets)
    return VodCatalog(tmp_path / "ausente.json", database, tmp_path / "fichas.db")


def _titles(page: dict[str, Any]) -> list[str]:
    return [item["title"] for item in page["items"]]


def _shelf() -> list[Entry]:
    """Metade com capa; os sem capa e os com símbolo ganhariam no alfabeto."""
    entries = []
    for number in range(30):
        entries.append(_entry(f"m/capa{number}", f"Zebra {number:02}", "movie", COVER))
        entries.append(_entry(f"m/nua{number}", f"#Aba {number:02}", "movie"))
    return entries


def test_score_weighs_votes_and_age() -> None:
    famous = {"vote": 8.0, "vote_count": 10_000}
    obscure = {"vote": 10.0, "vote_count": 3}
    assert vod_order.score(famous, 2026, 2026) > vod_order.score(obscure, 2026, 2026)
    assert vod_order.score(famous, 2026, 2026) > vod_order.score(famous, 2016, 2026)
    # O teto da idade: 1950 e 1980 perdem o mesmo, e sem ano também.
    old = vod_order.score(famous, 1950, 2026)
    assert old == vod_order.score(famous, 1980, 2026)
    assert old == vod_order.score(famous, None, 2026)
    # Lançamento anunciado não ganha bônus por estar no futuro.
    assert vod_order.score({}, 2027, 2026) == vod_order.NEUTRAL_RATING
    # Voto sem nota não derruba o título para perto de zero.
    assert vod_order.score({"vote_count": 500}, 2026, 2026) == vod_order.NEUTRAL_RATING
    # A nota do IMDb chega sem votos: ajuda um pouco, mas não vence um conhecido.
    unknown = vod_order.score({"imdb_rating": 9.6}, 2026, 2026)
    assert vod_order.NEUTRAL_RATING < unknown
    assert unknown < vod_order.score(famous, 2016, 2026)
    # Com as duas notas vale a média, no peso dos votos do TMDB.
    both = vod_order.score({**famous, "imdb_rating": 9.0}, 2026, 2026)
    assert vod_order.score(famous, 2026, 2026) < both < 8.5


@pytest.mark.parametrize("view", ["", VIEW_TITLES])
def test_first_page_has_only_covers_when_there_are_enough(
    tmp_path: Path, view: str
) -> None:
    catalog = _catalog(tmp_path, _shelf())
    page = catalog.movies(limit=30, view=view)
    assert page["total"] == 60 and page["sort"] == "featured"
    assert all(item["logo"] for item in page["items"])
    assert not any(
        item["logo"] for item in catalog.movies(offset=30, view=view)["items"]
    )
    alphabetical = catalog.movies(limit=30, view=view, sort="title")
    assert alphabetical["sort"] == "title"
    assert _titles(alphabetical) == [f"#Aba {number:02}" for number in range(30)]


@pytest.mark.parametrize("sort", ["", "title"])
@pytest.mark.parametrize("view", ["", VIEW_TITLES])
@pytest.mark.parametrize("kind", ["movies", "series", "recordings"])
def test_pages_neither_repeat_nor_skip(
    tmp_path: Path, kind: str, view: str, sort: str
) -> None:
    # Todos empatados em capa, nota e ano: só a posição única separa as páginas.
    names = [f"Obra {number:02}" for number in range(23)]
    entries = {
        "movies": [_entry(f"m/{n}", n, "movie", COVER) for n in names],
        "recordings": [_entry(f"r/{n}", n, "recording", COVER) for n in names],
        "series": [_entry(f"s/{n}", f"{n} S01E01", "series", COVER) for n in names],
    }[kind]
    catalog = _catalog(tmp_path, entries)
    options = {"sort": sort} if kind == "recordings" else {"sort": sort, "view": view}
    seen = [
        item["id"]
        for offset in range(0, 25, 5)
        for item in getattr(catalog, kind)(limit=5, offset=offset, **options)["items"]
    ]
    assert len(seen) == len(set(seen)) == 23


def test_rating_and_year_decide_among_covers(tmp_path: Path) -> None:
    poster = {"poster_path": "/p.jpg", "vote_count": 5000}
    entries = [
        _entry("m/1", "Alfa", "movie"),
        _entry("m/2", "Beta", "movie"),
        _entry("m/3", "Gama", "movie", COVER),
        # O Hub barra imagem em http: para a ordem, este não tem capa.
        _entry("m/4", "Aaa", "movie", "http://img.example/capa.jpg"),
        _entry("s/1", "Velha S01E01", "series"),
        _entry("s/2", "Nova S01E01", "series"),
    ]
    catalog = _catalog(
        tmp_path,
        entries,
        Alfa={**poster, "tmdb_id": 1, "vote": 5.0, "year": 2020},
        Beta={**poster, "tmdb_id": 2, "vote": 8.5, "year": "2020"},
        Velha={**poster, "kind": "series", "tmdb_id": 3, "vote": 7.0, "year": 1990},
        Nova={**poster, "kind": "series", "tmdb_id": 4, "vote": 7.0, "year": 2024},
    )
    assert _titles(catalog.movies(view=VIEW_TITLES)) == ["Beta", "Alfa", "Gama", "Aaa"]
    assert _titles(catalog.series(view=VIEW_TITLES)) == ["Nova", "Velha"]


def test_a_symbol_does_not_win_a_tie(tmp_path: Path) -> None:
    entries = [
        _entry(f"m/{n}", title, "movie", COVER)
        for n, title in enumerate(["#Tag", "Zulu", "...Pontos", "Alfa"])
    ]
    catalog = _catalog(tmp_path, entries)
    assert _titles(catalog.movies(view=VIEW_TITLES))[:2] == ["Alfa", "Zulu"]


def test_programs_leave_old_commercials_for_last(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        [
            _entry("r/1", "1955 Classic Soap Commercial", "movie", COVER),
            _entry("r/2", "Entrevista", "recording"),
            _entry("r/3", "Festival (2024)", "recording", COVER),
        ],
    )
    assert _titles(catalog.recordings()) == [
        "Festival (2024)",
        "Entrevista",
        "1955 Classic Soap Commercial",
    ]
    assert _titles(catalog.recordings(sort="title"))[0].startswith("1955")


def test_snapshot_without_the_order_stays_alphabetical(tmp_path: Path) -> None:
    """O host troca de código antes de receber o snapshot novo."""
    database = _build(tmp_path, _shelf()[:4])
    with contextlib.closing(sqlite3.connect(database)) as connection:
        for table in ("titles", "series", "items"):
            connection.execute(f"DROP INDEX idx_{table}_order")
            connection.execute(f"ALTER TABLE {table} DROP COLUMN list_order")
        connection.commit()
    catalog = VodCatalog(tmp_path / "ausente.json", database)
    page = catalog.movies(view=VIEW_TITLES)
    assert page["sort"] == "title"
    assert _titles(page) == ["#Aba 00", "#Aba 01", "Zebra 00", "Zebra 01"]
    assert catalog.series()["sort"] == catalog.recordings()["sort"] == "title"


def test_hub_and_android_get_the_same_first_page(tmp_path: Path, monkeypatch) -> None:
    entries = [
        *_shelf(),
        *(_entry(f"s/{n}", f"Série {n} S01E01", "series", COVER) for n in range(3)),
        *(_entry(f"r/{n}", f"Programa {n}", "recording", COVER) for n in range(3)),
    ]
    catalog = _catalog(tmp_path, entries)
    monkeypatch.setattr(crs, "_vod_catalog", lambda **_kwargs: catalog)
    with server_for() as (port, _store):

        def ids(path: str) -> list[str]:
            status, _headers, body = request(port, "GET", path)
            assert status == 200
            return [item["id"] for item in json.loads(body)["items"]]

        for kind in ("movies", "series", "recordings"):
            android = ids(f"/api/vod/{kind}?q=&limit=40&offset=0&view=titles")
            hub = ids(f"/api/vod/{kind}?limit=60&offset=0&view=titles")
            assert android and hub[: len(android)] == android
            by_title = ids(f"/api/vod/{kind}?limit=60&sort=title&view=titles")
            assert sorted(by_title) == sorted(hub)
        assert ids("/api/vod/movies?view=titles") != ids(
            "/api/vod/movies?view=titles&sort=title"
        )
