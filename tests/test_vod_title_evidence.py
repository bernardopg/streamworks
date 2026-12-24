"""Casamento por evidências: título cortado, capa do TMDB, id externo e dicionário.

Medido em 2026-12-23 sobre 462 pendências de metadados do VOD. Obras, ids e
capas são sintéticos; a rede é um ``fetch`` falso que registra cada chamada.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

import iptv_vod_metadata as meta
from iptv_vod import build_vod_database
from iptv_vod_metadata import MetadataCache, TitleHints, TmdbClient, enrich_catalog
from test_vod_catalog import _entry
from vod_title_aliases import Alias

POSTER = "https://image.tmdb.org/t/p/w500/capa.jpg"


class Tmdb:
    """TMDB falso: buscas por consulta, capas, ``/find`` e títulos alternativos."""

    def __init__(
        self,
        searches: dict[str, list[dict[str, Any]]] | None = None,
        *,
        images: dict[int, list[str]] | None = None,
        find: dict[str, dict[str, Any]] | None = None,
        alternatives: dict[int, list[str]] | None = None,
        gone: frozenset[int] = frozenset(),
    ) -> None:
        self.searches = searches or {}
        self.images = images or {}
        self.find = find or {}
        self.alternatives = alternatives or {}
        self.gone = gone
        self.paths: list[str] = []

    def __call__(self, url: str, _headers: dict[str, str]) -> Any:
        parsed = urlparse(url)
        parts = parsed.path.strip("/").split("/")[1:]
        self.paths.append("/".join(parts))
        if parts[0] == "search":
            query = parse_qs(parsed.query)["query"][0]
            return {"results": self.searches.get(query, [])}
        if parts[0] == "find":
            return self.find.get(parts[1])
        tmdb_id = int(parts[1])
        if parts[-1] == "images":
            names = self.images.get(tmdb_id, [])
            return {"posters": [{"file_path": f"/{name}"} for name in names]}
        if parts[-1] == "alternative_titles":
            entries = [{"title": t} for t in self.alternatives.get(tmdb_id, [])]
            return {"results": entries, "titles": entries}
        if tmdb_id in self.gone:
            return None
        return {"id": tmdb_id, "title": f"Obra {tmdb_id}", "overview": "x"}


def _movie(tmdb_id: int, title: str, year: int | None = None, **extra: Any) -> Any:
    date = {"release_date": f"{year}-01-01"} if year else {}
    return {"id": tmdb_id, "title": title, "original_title": title, **date, **extra}


def _series(tmdb_id: int, name: str, original: str = "", **extra: Any) -> Any:
    return {"id": tmdb_id, "name": name, "original_name": original or name, **extra}


def _find(
    tmdb: Tmdb,
    key: str,
    year: int | None = None,
    hints: TitleHints | None = None,
    *,
    kind: str = "movie",
    aliases: dict[tuple[str, str], Alias] | None = None,
) -> int | None:
    client = TmdbClient("t", fetch=tmdb, aliases=aliases or {})
    sheet = client.lookup(kind, key, year, hints)
    return sheet["tmdb_id"] if sheet else None


# --- Comparação de títulos -------------------------------------------------


def test_canon_joins_roman_numerals_and_the_dotless_i() -> None:
    assert meta._canon("Rocky III") == "rocky 3"
    assert meta._canon("Altın Kafes") == meta._canon("Altin Kafes")
    # Sozinhos, I, V e X também são letra.
    assert meta._canon("Malcolm X") == "malcolm x"


def test_query_variants_spell_numbers_like_the_tmdb() -> None:
    assert meta._query_variants("a profecia 4") == ["a profecia iv"]
    assert meta._query_variants("2a guerra") == ["2ª guerra"]
    assert meta._query_variants("1o amor") == ["1º amor"]


@pytest.mark.parametrize(
    ("query", "name", "expected"),
    [
        ("cravo e canela", "Gabriela, Cravo e Canela", True),
        ("b c", "A, B, C", True),
        ("canela", "Gabriela, Cravo e Canela", False),
        ("gabriela", "Gabriela, Cravo e Canela", False),
        ("cravo", "Cravo", False),
        ("", "Gabriela, ", False),
    ],
)
def test_comma_tail(query: str, name: str, expected: bool) -> None:
    assert meta.comma_tail(query, name) is expected


@pytest.mark.parametrize(
    ("query", "names", "same_year", "expected"),
    [
        ("turma da praia 2", ["Turma da Praia 2: O Começo"], False, True),
        ("o farol da ilha", ["O Farol da Ilha"], False, True),
        ("mapa do velho farol", ["O Mapa do Velho Farol Azul"], False, True),
        ("farol azul", ["O Velho Farol Azul"], False, False),
        ("farol azul", ["O Velho Farol Azul"], True, True),
        # Semelhança média com o ano exato não é prova.
        ("o desejo dela", ["Desejo de Matar"], True, False),
        # A sequência tem de aparecer nos dois lados.
        ("janela 3", ["Janela"], True, False),
        ("janela 3", ["Janela III"], False, True),
        ("janela", [], True, False),
    ],
)
def test_corroborates(
    query: str, names: list[str], same_year: bool, expected: bool
) -> None:
    assert meta._corroborates(query, names, same_year=same_year) is expected


@pytest.mark.parametrize(
    ("url", "name"),
    [
        (POSTER, "capa.jpg"),
        ("https://image.tmdb.org/t/p/original/a-b_1.png", "a-b_1.png"),
        ("https://capas.example.test/t/p/w500/capa.jpg", ""),
        (None, ""),
    ],
)
def test_poster_name(url: object, name: str) -> None:
    assert meta.poster_name(url) == name


# --- Dicionário e id externo -----------------------------------------------


def test_reviewed_alias_wins_without_any_search() -> None:
    tmdb = Tmdb({"obra": [_movie(1, "Obra", 2001)]})
    aliases = {("movie", "obra|2001"): Alias(9, "A, Obra", 2001)}

    assert _find(tmdb, "obra", 2001, aliases=aliases) == 9
    assert tmdb.paths == ["movie/9"]


def test_alias_removed_from_the_tmdb_falls_back_to_the_search() -> None:
    tmdb = Tmdb({"obra": [_movie(1, "Obra", 2001)]}, gone=frozenset({9}))
    aliases = {("movie", "obra|2001"): Alias(9, "A, Obra", 2001)}

    assert _find(tmdb, "obra", 2001, aliases=aliases) == 1


def test_client_uses_the_versioned_registry_by_default() -> None:
    assert ("movie", "fathima") in TmdbClient("t", fetch=Tmdb()).aliases


def test_imdb_id_from_the_source_needs_a_compatible_title() -> None:
    find = {
        "tt0000001": {"movie_results": [_movie(4, "Outra Coisa Qualquer", 2001)]},
        "tt0000002": {"movie_results": [_movie(5, "O Farol da Ilha", 2001)]},
    }
    hints = TitleHints(imdb_ids=frozenset(find))

    tmdb = Tmdb(find=find)
    assert _find(tmdb, "o farol da ilha", 2001, hints) == 5
    assert not any(path.startswith("search") for path in tmdb.paths)
    # O ano da ficha desmente o id.
    assert _find(Tmdb(find=find), "o farol da ilha", 1970, hints) is None


def test_imdb_id_reads_the_series_field() -> None:
    find = {"tt0000003": {"tv_results": [_series(6, "Novela do Mar")]}}
    hints = TitleHints(imdb_ids=frozenset({"tt0000003", "tt0000009"}))

    assert _find(Tmdb(find=find), "novela do mar", None, hints, kind="series") == 6


# --- Capa e título parcial --------------------------------------------------


def test_truncated_title_matches_with_the_exact_year() -> None:
    results = [_movie(2, "Gabriela, Cravo e Canela", 1983)]
    tmdb = {"cravo e canela": results}

    assert _find(Tmdb(tmdb), "cravo e canela", 1983) == 2
    # Sem ano, ou com outro ano, o pedaço de título não decide.
    assert _find(Tmdb(tmdb), "cravo e canela") is None
    assert _find(Tmdb(tmdb), "cravo e canela", 1984) is None


def test_two_works_with_the_same_tail_stay_without_a_sheet() -> None:
    results = [
        _movie(2, "Gabriela, Cravo e Canela", 1983),
        _movie(3, "Marina, Cravo e Canela", 1983),
    ]

    assert _find(Tmdb({"cravo e canela": results}), "cravo e canela", 1983) is None


def test_poster_decides_between_the_two_works() -> None:
    results = [
        _movie(2, "Gabriela, Cravo e Canela", 1983, poster_path="/outra.jpg"),
        _movie(3, "Marina, Cravo e Canela", 1983, poster_path="/capa.jpg"),
    ]
    hints = TitleHints(posters=frozenset({"capa.jpg"}))
    tmdb = Tmdb({"cravo e canela": results})

    assert _find(tmdb, "cravo e canela", None, hints) == 3
    assert not any(path.endswith("images") for path in tmdb.paths)


def test_poster_of_another_language_is_found_in_the_images() -> None:
    results = [
        _movie(2, "Gabriela, Cravo e Canela", 1983, poster_path="/outra.jpg"),
        _movie(3, "Marina, Cravo e Canela", 1983),
    ]
    hints = TitleHints(posters=frozenset({"capa.jpg"}))
    tmdb = Tmdb({"cravo e canela": results}, images={3: ["x.jpg", "capa.jpg"]})

    assert _find(tmdb, "cravo e canela", None, hints) == 3


def test_poster_never_decides_alone() -> None:
    results = [_movie(2, "Desejo de Matar", 2018, poster_path="/capa.jpg")]
    hints = TitleHints(posters=frozenset({"capa.jpg"}))

    tmdb = Tmdb({"o desejo dela": results})
    assert _find(tmdb, "o desejo dela", 2018, hints) is None


def test_poster_breaks_the_tie_between_homonyms() -> None:
    results = [
        _movie(1, "Farol", 1990, popularity=90),
        _movie(2, "Farol", 2015, popularity=1, poster_path="/capa.jpg"),
    ]
    tmdb = {"farol": results}

    assert _find(Tmdb(tmdb), "farol") == 1
    cover = frozenset({"capa.jpg"})
    hints = TitleHints(posters=cover, main_posters=cover)
    assert _find(Tmdb(tmdb), "farol", None, hints) == 2


def test_known_sheet_with_the_same_poster_is_a_candidate() -> None:
    """A mesma capa já identificou a obra em outra cópia do título."""
    known = _movie(8, "Gabriela, Cravo e Canela", 1983, poster_path="/capa.jpg")
    hints = TitleHints(posters=frozenset({"capa.jpg"}), known=(known,))

    assert _find(Tmdb(), "cravo e canela", None, hints) == 8


# --- Títulos internacionais -------------------------------------------------


def test_bilingual_movie_is_split_only_with_a_year() -> None:
    movie = {**_movie(7, "O Mar Perdido", 2021), "original_title": "Lost Sea"}
    searches = {"o mar perdido": [movie]}

    assert _find(Tmdb(searches), "o mar perdido lost sea", 2021) == 7
    assert _find(Tmdb(searches), "o mar perdido lost sea") is None
    assert _find(Tmdb(searches), "o mar perdido lost sea", 2015) is None


def test_split_movie_refuses_a_candidate_without_date() -> None:
    movie = {**_movie(7, "O Mar Perdido"), "original_title": "Lost Sea"}

    tmdb = Tmdb({"o mar perdido": [movie]})
    assert _find(tmdb, "o mar perdido lost sea", 2021) is None


def test_one_word_half_does_not_split_a_movie() -> None:
    """ "Janela 3" cortada em "Janela" e "3" casava com o primeiro filme."""
    tmdb = Tmdb({"janela": [_movie(1, "Janela", 2010)]}, alternatives={1: ["3"]})

    assert _find(tmdb, "janela 3", 2010) is None


def test_series_known_only_by_the_foreign_name() -> None:
    """Sem nome pt-BR no TMDB, a metade em português não tem com que casar."""
    turkish = _series(3, "Altın Kafes", original_language="tr")
    key = "gaiola de ouro altin kafes"

    assert _find(Tmdb({"altin kafes": [turkish]}), key, kind="series") == 3
    english = {**turkish, "original_language": "en"}
    assert _find(Tmdb({"altin kafes": [english]}), key, kind="series") is None
    twin = _series(4, "Altin Kafes", original_language="tr")
    assert _find(Tmdb({"altin kafes": [turkish, twin]}), key, kind="series") is None


def test_non_latin_title_is_searched_as_the_source_wrote_it() -> None:
    title = "धुरंधर"
    key = meta.match_key(title)[0]
    assert key != title
    movie = _movie(5, title, 2025)
    hints = TitleHints(query=title)

    assert _find(Tmdb({title: [movie]}), key) is None
    tmdb = Tmdb({title: [movie]})
    assert _find(tmdb, key, None, hints) == 5


# --- Cache e catálogo -------------------------------------------------------


def _store_raw(path: Path, key: str, payload: str) -> None:
    with contextlib.closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "UPDATE meta SET payload=? WHERE kind='movie' AND key=?", (payload, key)
        )


def test_miss_of_older_rules_is_searched_again(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store("movie", "novo", None)
    cache.store("movie", "antigo", None)
    _store_raw(cache.path, "antigo", "")

    assert cache.fresh_keys("movie") == {"novo"}
    assert set(cache.fresh_status("movie")) == {"novo"}


def test_cache_posters_have_the_format_of_a_search_result(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    sheet = {"tmdb_id": 8, "title": "Obra", "year": 1983, "poster_path": "/capa.jpg"}
    cache.store("movie", "obra", sheet)
    cache.store("movie", "sem capa", {"tmdb_id": 9, "title": "X", "poster_path": ""})
    cache.store("movie", "nada", None)

    assert cache.posters("movie") == {
        "capa.jpg": {
            "id": 8,
            "title": "Obra",
            "original_title": "",
            "release_date": "1983",
            "poster_path": "/capa.jpg",
            "vote_count": 0,
        }
    }


def _catalog(path: Path, *movies: tuple[str, dict[str, str]]) -> Path:
    entries = [
        _entry(
            f"https://vod.example/movie/{index}.mp4",
            title=title,
            group=attrs.pop("group", "Filmes"),
            attrs={"iptv-vod-kind": "movie", **attrs},
        )
        for index, (title, attrs) in enumerate(movies)
    ]
    build_vod_database(entries, path)
    return path


def test_catalog_hints_collect_every_evidence(tmp_path: Path) -> None:
    database = _catalog(
        tmp_path / "vod.db",
        ("Obra (1983)", {"tvg-logo": POSTER, "tvg-id": "tt0000001"}),
        ("Obra (1983) [L]", {"tvg-logo": POSTER.replace("capa", "outra")}),
        ("Amor Cruzado - Kesişen Aşk [L]", {}),
        ("धुरंधर [L]", {}),
        ("Sem Pista", {}),
    )
    known = {"capa.jpg": _movie(8, "Obra", 1983)}

    hints = meta._catalog_hints(database, "movie", known)

    assert hints["obra", 1983] == TitleHints(
        posters=frozenset({"capa.jpg", "outra.jpg"}),
        main_posters=frozenset({"capa.jpg", "outra.jpg"}),
        imdb_ids=frozenset({"tt0000001"}),
        known=(known["capa.jpg"],),
    )
    parts = hints["amor cruzado kesisen ask", None].parts
    assert parts == ("amor cruzado", "kesisen ask")
    assert hints[meta.match_key("धुरंधर")].query == "धुरंधर"
    assert ("sem pista", None) not in hints


def test_enrich_uses_hints_and_leaves_vertical_miniseries_out(tmp_path: Path) -> None:
    database = _catalog(
        tmp_path / "vod.db",
        ("Amor de Aluguel", {"genre": "Dramas Curtos"}),
        ("Cravo e Canela", {"tvg-logo": POSTER}),
        ("Zebra Perdida", {}),
    )
    movie = _movie(2, "Gabriela, Cravo e Canela", 1983, poster_path="/capa.jpg")
    tmdb = Tmdb({"cravo e canela": [movie]})
    order: list[str] = []

    class Client(TmdbClient):
        def lookup(self, kind: str, key: str, *args: Any, **kwargs: Any) -> Any:
            order.append(key)
            return super().lookup(kind, key, *args, **kwargs)

    logs: list[str] = []
    summary = enrich_catalog(
        database,
        MetadataCache(tmp_path / "meta.db"),
        Client("t", fetch=tmdb, aliases={}),
        kinds=("movie",),
        workers=1,
        log=logs.append,
    )

    assert summary == {
        "found": 1,
        "miss": 1,
        "vertical": 1,
        "aside": 1,
        "skipped": 0,
        "errors": 0,
    }
    assert order == ["cravo e canela", "zebra perdida"]
    assert "1 sem correspondência, 1 fora da busca" in logs[-1]


def test_enrich_replaces_a_cached_sheet_the_alias_contradicts(tmp_path: Path) -> None:
    database = _catalog(tmp_path / "vod.db", ("Obra (2001)", {}), ("Certa", {}))
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store("movie", "obra|2001", {"tmdb_id": 1, "title": "Errada", "year": 2001})
    cache.store("movie", "certa", {"tmdb_id": 5, "title": "Certa"})
    aliases = {
        ("movie", "obra|2001"): Alias(9, "A, Obra", 2001),
        ("movie", "certa"): Alias(5, "Certa", None),
    }
    client = TmdbClient("t", fetch=Tmdb(), aliases=aliases)

    first = enrich_catalog(
        database, cache, client, kinds=("movie",), log=lambda _: None
    )
    again = enrich_catalog(
        database, cache, client, kinds=("movie",), log=lambda _: None
    )

    assert (first["found"], first["skipped"]) == (1, 1)
    assert (again["found"], again["skipped"]) == (0, 2)
    sheet = meta.lookup_cached(cache.path, "movie", [("obra", 2001)])["obra", 2001]
    assert sheet["tmdb_id"] == 9


# --- Título inteiro no catálogo ---------------------------------------------


def test_title_restorer_gives_back_what_the_comma_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        meta.vod_title_aliases,
        "registry",
        lambda: {
            ("movie", "farol"): Alias(1, "Ilha, Farol", None),
            ("movie", "traducao"): Alias(2, "Outro Nome", None),
            ("series", "novela"): Alias(3, "Minha, Novela", None),
        },
    )
    cache = MetadataCache(tmp_path / "meta.db")
    full = {"tmdb_id": 4, "title": "Gabriela, Cravo e Canela"}
    cache.store("movie", "cravo e canela|1983", full)
    cache.store("movie", "farol", {"tmdb_id": 5, "title": "Errado, Farol"})
    cache.store("movie", "gabriela", full)

    restore = meta.title_restorer(cache.path)

    assert restore("Cravo e Canela (1983) [L]") == "Gabriela, Cravo e Canela (1983) [L]"
    assert restore("Farol") == "Ilha, Farol"
    for untouched in (
        "Cravo e Canela",  # sem o ano, a ficha não é deste título
        "Farol HD",  # trocar a base apagaria a marca
        "Tradução",
        "Novela",
        "Gabriela",
    ):
        assert restore(untouched) == untouched


def test_title_restorer_leaves_the_tail_of_several_works(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    for key, title in (
        ("zeca|1967", "Viva, Zeca"),
        ("zeca|1972", "Adeus, Zeca"),
        ("zeca", "Viva, Zeca"),
        ("nina|2001", "Volte, Nina"),
        ("nina", "Volte, Nina"),
    ):
        cache.store("movie", key, {"tmdb_id": 1, "title": title})

    restore = meta.title_restorer(cache.path)

    assert restore("Zeca (1972)") == "Adeus, Zeca (1972)"
    assert restore("Zeca") == "Zeca"
    assert restore("Nina") == "Volte, Nina"


@pytest.mark.parametrize("broken", [False, True])
def test_title_restorer_without_a_readable_cache(tmp_path: Path, broken: bool) -> None:
    path = tmp_path / "meta.db"
    if broken:
        path.write_text("não é um banco", encoding="utf-8")

    assert meta.title_restorer(path)("Título Qualquer") == "Título Qualquer"
    assert path.exists() is broken


def test_restored_title_is_searchable_in_the_catalog(tmp_path: Path) -> None:
    database = tmp_path / "vod.db"
    entries = [
        _entry(
            "https://vod.example/movie/1.mp4",
            title="Cravo e Canela (1983)",
            group="Filmes",
            attrs={"iptv-vod-kind": "movie"},
        ),
        _entry(
            "https://vod.example/series/1.mp4",
            title="Novela S01E01",
            group="Series",
            attrs={"iptv-vod-kind": "series"},
        ),
    ]

    build_vod_database(entries, database, restore_title=lambda t: f"Gabriela, {t}")

    with contextlib.closing(sqlite3.connect(database)) as connection:
        rows = connection.execute(
            "SELECT kind,title,title_search FROM items ORDER BY kind"
        ).fetchall()
    assert rows[1] == (
        "movie",
        "Gabriela, Cravo e Canela (1983)",
        "gabriela, cravo e canela (1983)",
    )
    # Só filme: o título do episódio não passa pela restauração.
    assert "Gabriela" not in rows[0][1]


def test_miss_payload_carries_the_rules_version() -> None:
    assert json.loads(meta._MISS_PAYLOAD) == {"matcher": meta.MATCHER_VERSION}
