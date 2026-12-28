"""Nome do episódio na página da série (ATV-23): fonte, TMDB e ausência."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import iptv_vod_metadata as meta
import pytest
import vod_episode_names as names
from iptv_pipeline import Entry
from iptv_vod import build_vod_database
from iptv_vod_catalog import VIEW_TITLES, VodCatalog
from iptv_vod_metadata import MetadataCache, TmdbClient, match_key


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Minha Série S01E02 - A Chegada", "A Chegada"),
        ("Minha Série S01E02 A Chegada", "A Chegada"),
        ("Minha Série T01E02: A Chegada [L]", "A Chegada"),
        ("Minha Série 1x02 - A Chegada (Dublado) FHD", "A Chegada"),
        ("Minha Série S01E02 - Minha Série - A Chegada", "A Chegada"),
        ("Minha Série S01E02 - Minha Série S01E02 - A Chegada", "A Chegada"),
        ('Minha Série S01E02 - "Minha Série" - A Chegada', "A Chegada"),
        ("Outra Grafia [L] S01E02 - Outra Grafia - A Chegada", "A Chegada"),
        ("4x4 Sob Medida S01E02 - Rampa", "Rampa"),
        ("Episódio 2 - A Chegada", "A Chegada"),
        ("Minha Série S01E02 - Minha Série Favorita", "Minha Série Favorita"),
        ("Minha Série S01E02 - E agora...", "E agora..."),
        ("Minha Série S01E02 - 2x1 na Praia", "2x1 na Praia"),
        # Só marcas, o número outra vez ou nome de arquivo: não há nome.
        ("Minha Série S01E02", None),
        ("Minha Série S01E02 [L]", None),
        ("Minha Série S01E02 1080p", None),
        ("Minha Série S01E02 - Legendado", None),
        ("Minha Série S01E02 - Episódio 2", None),
        ("Minha Série S01E02 - Capítulo 02", None),
        ("Minha Série S01E02 - 02", None),
        ("Minha Série S01E02 - Minha Série S01E02", None),
        ("Minha.Serie.S01E02.A.Chegada.1080p.WEB-DL.x264", None),
        # O código é de outro episódio ou não existe.
        ("Minha Série S01E03 - Outro", None),
        ("Minha Série S02E02 - Outro", None),
        ("Minha Série - A Chegada", None),
    ],
)
def test_source_name_reads_only_what_the_source_wrote(
    title: str, expected: str | None
) -> None:
    assert names.source_name(title, 1, 2, ["Minha Série"]) == expected


def test_source_name_without_number_or_season() -> None:
    assert names.source_name("Minha Série S01E02 - A Chegada", 1, None) is None
    # Sem temporada no catálogo vale a primeira, como no resto da página.
    assert names.source_name("Minha Série S01E02 - A Chegada", None, 2) == "A Chegada"


def test_attach_takes_the_name_from_any_copy() -> None:
    items = [
        {
            "title": "Minha Série S01E01",
            "episode": 1,
            "sources": [
                {"title": "Minha Série S01E01"},
                {"title": "My Show S01E01 - My Show - A Chegada"},
            ],
        },
        {"title": "Minha Série S01E02", "episode": 2},
    ]
    series = {"title": "Minha Série", "meta": {"original_title": "My Show"}}
    names.attach(items, series, 1)
    assert [item["episode_title"] for item in items] == ["A Chegada", None]


class FakeTmdb:
    """TMDB sintético: ``{(série, idioma): {temporada: {número: nome}}}``."""

    def __init__(self, shows: dict[tuple[int, str], dict[int, dict[int, str]]]) -> None:
        self.shows = shows
        self.calls: list[tuple[int, str, list[int]]] = []

    def __call__(self, url: str, _headers: dict[str, str]) -> Any:
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        tmdb_id, language = int(parsed.path.rsplit("/", 1)[1]), query["language"][0]
        asked = [
            int(part.removeprefix("season/"))
            for part in query["append_to_response"][0].split(",")
        ]
        self.calls.append((tmdb_id, language, asked))
        if tmdb_id >= 900:
            error = HTTPError(url, tmdb_id - 500, "sintético", Message(), None)
            error.close()  # como ``_http_json``, que não deixa o corpo aberto
            raise error
        show = self.shows.get((tmdb_id, language))
        return show and {
            f"season/{number}": {
                "episodes": [
                    {"episode_number": episode, "name": name}
                    for episode, name in show[number].items()
                ]
            }
            for number in asked
            if number in show
        }


def _catalog(
    root: Path, shows: dict[str, tuple[int | None, list[str]]], genre: str = "Séries"
) -> tuple[Path, MetadataCache]:
    """Banco VOD com ``{série: (id no TMDB, [códigos e nomes])}`` e as fichas."""
    cache = MetadataCache(root / "meta.db")
    entries = []
    for title, (tmdb_id, codes) in shows.items():
        entries += [
            Entry(
                source="fixture",
                source_url="https://source.example/list.m3u",
                source_group="vod",
                source_notes="",
                url=f"https://vod.example/series/{title}/{index}.mp4",
                title=f"{title} {code}",
                attrs={"iptv-vod-kind": "series", "iptv-group-raw": genre},
            )
            for index, code in enumerate(codes)
        ]
        if tmdb_id:
            sheet = {"tmdb_id": tmdb_id, "title": title, "poster_path": "/capa.jpg"}
            cache.store("series", match_key(title)[0], sheet)
    build_vod_database(entries, root / "vod.db", metadata_cache=cache.path)
    return root / "vod.db", cache


def _names(root: Path, title: str, season: int, view: str = VIEW_TITLES) -> list[Any]:
    catalog = VodCatalog(root / "sem-ponteiro.json", root / "vod.db", root / "meta.db")
    found = catalog.series(query=title)["items"][0]
    page = catalog.episodes(found["id"], season=season, view=view)
    return [item["episode_title"] for item in page["items"]]


def _enrich(db: Path, cache: MetadataCache, tmdb: FakeTmdb, **kwargs: Any) -> Any:
    client = TmdbClient("tok", fetch=tmdb)
    return names.enrich(db, cache, client, log=lambda _: None, **kwargs)


def test_tmdb_fills_only_what_the_source_did_not_write(tmp_path: Path) -> None:
    db, cache = _catalog(
        tmp_path,
        {"Farol": (7, ["S01E01 - Da Fonte", "S01E02", "S01E03", "S01E04", "S02E01"])},
    )
    tmdb = FakeTmdb(
        {
            (7, "pt-BR"): {1: {1: "Outro", 2: "A Ilha", 3: "Episódio 3"}},
            (7, "en-US"): {1: {2: "The Island", 3: "The Storm", 4: "Episode 4"}},
        }
    )
    assert _names(tmp_path, "Farol", 1) == ["Da Fonte", None, None, None]
    assert _enrich(db, cache, tmdb) == {
        "series": 1,
        "names": 2,
        "unnamed": 2,
        "errors": 0,
        "left": 0,
    }
    # Uma chamada por idioma, com todas as temporadas dentro.
    assert tmdb.calls == [(7, "pt-BR", [1, 2]), (7, "en-US", [1, 2])]
    for view in (VIEW_TITLES, ""):
        assert _names(tmp_path, "Farol", 1, view) == [
            "Da Fonte",
            "A Ilha",
            "The Storm",
            None,
        ]
        assert _names(tmp_path, "Farol", 2, view) == [None]


def test_complete_season_needs_one_call_and_unknown_show_is_a_miss(
    tmp_path: Path,
) -> None:
    db, cache = _catalog(tmp_path, {"Farol": (7, ["S01E01"]), "Porto": (8, ["S01E01"])})
    tmdb = FakeTmdb({(7, "pt-BR"): {1: {1: "A Ilha"}}})
    summary = _enrich(db, cache, tmdb, workers=1)
    assert (summary["names"], summary["unnamed"]) == (1, 1)
    assert tmdb.calls == [(7, "pt-BR", [1]), (8, "pt-BR", [1]), (8, "en-US", [1])]


def test_many_seasons_respect_the_append_limit() -> None:
    show = {number: {1: f"Nome {number} x"} for number in range(1, 23)}
    tmdb = FakeTmdb({(7, "pt-BR"): show})
    found = names.fetch_names(
        TmdbClient("tok", fetch=tmdb), 7, {number: {1} for number in show}
    )
    assert [len(asked) for _, _, asked in tmdb.calls] == [20, 2]
    assert found[22] == {"1": "Nome 22 x"}


def test_catalog_without_need_makes_no_call(tmp_path: Path) -> None:
    # Nome em alguma cópia, série sem ficha e série adulta ficam de fora.
    db, cache = _catalog(
        tmp_path,
        {"Farol": (7, ["S01E01", "S01E01 - A Ilha"]), "Porto": (None, ["S01E01"])},
    )
    assert names.unnamed_episodes(db, cache.path) == {}
    (tmp_path / "xxx").mkdir()
    db, cache = _catalog(tmp_path / "xxx", {"Cais": (9, ["S01E01"])}, genre="Adultos")
    tmdb = FakeTmdb({})
    assert _enrich(db, cache, tmdb)["series"] == 0
    assert tmdb.calls == []


def _age(cache: MetadataCache, days: float) -> None:
    with closing(sqlite3.connect(cache.path)) as connection, connection:
        connection.execute(
            "UPDATE meta SET fetched_at=? WHERE kind=?",
            (time.time() - days * 86400, names.KIND),
        )


def test_cache_validity_depends_on_what_is_missing(tmp_path: Path) -> None:
    db, cache = _catalog(tmp_path, {"Farol": (7, ["S01E01"]), "Porto": (8, ["S01E01"])})
    tmdb = FakeTmdb({(7, "pt-BR"): {1: {1: "A Ilha"}}})

    def asked() -> set[int]:
        tmdb.calls.clear()
        _enrich(db, cache, tmdb)
        return {tmdb_id for tmdb_id, _, _ in tmdb.calls}

    assert asked() == {7, 8}
    assert asked() == set()
    _age(cache, 8)
    assert asked() == {8}  # a completa vale 180 dias; a sem nome, 7
    _age(cache, 181)
    assert asked() == {7, 8}
    tmdb.calls.clear()
    _enrich(db, cache, tmdb, refresh=True)
    assert {tmdb_id for tmdb_id, _, _ in tmdb.calls} == {7, 8}


def test_budget_prefers_series_never_asked(tmp_path: Path) -> None:
    db, cache = _catalog(
        tmp_path,
        {
            "Novela": (1, ["S01E01", "S01E02", "S01E03"]),
            "Farol": (7, ["S01E01"]),
            "Porto": (8, ["S01E01", "S01E02"]),
        },
    )
    tmdb = FakeTmdb({})
    assert _enrich(db, cache, tmdb, budget=1)["left"] == 2
    assert {call[0] for call in tmdb.calls} == {1}  # a de mais episódios
    _age(cache, 8)
    tmdb.calls.clear()
    assert _enrich(db, cache, tmdb, budget=2)["left"] == 1
    assert {call[0] for call in tmdb.calls} == {7, 8}
    # Sem orçamento (0) vão todas.
    _age(cache, 8)
    assert _enrich(db, cache, tmdb, budget=0)["left"] == 0


def test_time_limit_leaves_the_rest_for_the_next_run(tmp_path: Path) -> None:
    db, cache = _catalog(tmp_path, {"Farol": (7, ["S01E01"]), "Porto": (8, ["S01E01"])})
    ticks = iter([0.0, 0.0, 121.0])
    tmdb = FakeTmdb({})
    summary = _enrich(db, cache, tmdb, workers=1, clock=lambda: next(ticks))
    assert (summary["series"], summary["left"]) == (1, 1)
    assert _enrich(db, cache, tmdb, workers=1, max_seconds=None)["left"] == 0


def test_errors_are_retried_and_a_bad_token_stops(tmp_path: Path) -> None:
    db, cache = _catalog(tmp_path, {"Farol": (1003, ["S01E01"])})
    tmdb = FakeTmdb({})
    assert _enrich(db, cache, tmdb)["errors"] == 1
    assert cache.dated(names.KIND) == {}  # erro não vira "sem nome"

    def offline(_url: str, _headers: dict[str, str]) -> Any:
        raise URLError("sem rede")

    client = TmdbClient("tok", fetch=offline)
    assert names.enrich(db, cache, client, log=lambda _: None)["errors"] == 1
    (tmp_path / "401").mkdir()
    db, cache = _catalog(tmp_path / "401", {"Porto": (901, ["S01E01"])})
    with pytest.raises(HTTPError):
        _enrich(db, cache, tmdb)


@pytest.mark.parametrize(
    ("kwargs", "budget", "seconds"),
    [
        ({}, 500, 120.0),
        ({"budget": 10}, 10, 120.0),
        ({"budget": 3000}, 500, 120.0),
        ({"budget": 0}, 0, None),
        ({"budgets": {"series": 0}}, 0, 120.0),
        ({"budgets": {"movie": 5}, "budget": 20}, 20, 120.0),
    ],
)
def test_run_keeps_the_series_budget_and_the_time_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kwargs: dict[str, Any],
    budget: int,
    seconds: float | None,
) -> None:
    seen: list[dict[str, Any]] = []
    monkeypatch.setenv("TMDB_API_TOKEN", "tok")
    monkeypatch.setattr(meta, "enrich_catalog", lambda *_a, **_k: {"found": 0})
    monkeypatch.setattr(
        names, "enrich", lambda *_a, **options: seen.append(options) or {"names": 3}
    )
    state = tmp_path / "state.json"
    meta.enrich_from_env(
        tmp_path / "vod.db", tmp_path / "meta.db", state_path=state, **kwargs
    )
    assert (seen[0]["budget"], seen[0]["max_seconds"]) == (budget, seconds)
    assert json.loads(state.read_text(encoding="utf-8"))["episodes"] == {"names": 3}


def test_series_cover_is_the_most_repeated_image(tmp_path: Path) -> None:
    def cover(*logos: str) -> str:
        entries = [
            Entry(
                source="fixture",
                source_url="https://source.example/list.m3u",
                source_group="vod",
                source_notes="",
                url=f"https://vod.example/series/{index}.mp4",
                title=f"Farol S01E0{index}",
                attrs={"iptv-vod-kind": "series", "tvg-logo": logo},
            )
            for index, logo in enumerate(logos, start=1)
        ]
        build_vod_database(entries, tmp_path / "vod.db")
        catalog = VodCatalog(tmp_path / "sem-ponteiro.json", tmp_path / "vod.db")
        return str(catalog.series(view=VIEW_TITLES)["items"][0]["logo"])

    capa, quadro = "https://img.example/capa.jpg", "https://img.example/quadro.jpg"
    assert cover(capa, capa, quadro) == capa
    assert cover("null", capa, "null") == capa
    assert cover("null", "") == ""


def test_unreadable_catalog_does_not_fail_the_sheets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMDB_API_TOKEN", "tok")
    monkeypatch.setattr(meta, "enrich_catalog", lambda *_a, **_k: {"found": 4})
    logs: list[str] = []
    summary = meta.enrich_from_env(
        tmp_path / "ausente.db", tmp_path / "meta.db", log=logs.append
    )
    assert summary == {"found": 4}
    assert logs == ["vod-episodes ignorado: unable to open database file"]
