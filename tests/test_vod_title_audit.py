"""Regras que nasceram da auditoria das fichas do VOD (2026-12-24).

Limpeza do título, número da sequência, capa que aponta outro homônimo, título
em várias línguas e o que fica fora da busca. Obras, ids e capas são sintéticos;
o TMDB é o ``fetch`` falso de ``test_vod_title_evidence``.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest

import cinema_sections
import iptv_vod
import iptv_vod_metadata as meta
from iptv_vod import build_vod_database, extract_vod_metadata, repair_title, title_year
from iptv_vod_catalog import VodCatalog, _Connection
from iptv_vod_metadata import (
    MetadataCache,
    TitleHints,
    catalog_coverage,
    enrich_catalog,
    lookup_cached,
    match_key,
)
from test_vod_catalog import _entry
from test_vod_title_evidence import POSTER, Tmdb, _catalog, _find, _movie, _series
from vod_title_aliases import Alias

COVER = frozenset({"capa.jpg"})


class Collections(Tmdb):
    """TMDB falso com coleções: ``{filme: coleção}`` e ``{coleção: partes}``."""

    def __init__(
        self, *args: Any, belongs: dict[int, int], parts: dict[int, Any], **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.belongs, self.parts = belongs, parts

    def __call__(self, url: str, headers: dict[str, str]) -> Any:
        path = urlparse(url).path.strip("/").split("/")[1:]
        if path[0] == "collection":
            self.paths.append("/".join(path))
            return {"parts": self.parts[int(path[1])]}
        data = super().__call__(url, headers)
        if len(path) == 2 and path[0] == "movie" and int(path[1]) in self.belongs:
            data["belongs_to_collection"] = {"id": self.belongs[int(path[1])]}
        return data


# --- Limpeza do título ------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("Gota D&amp;#039;Água (2023)", "Gota D'Água (2023)"),
        ("Tosa &amp; Banho", "Tosa & Banho"),
        ("\ufeffFim Feliz", "Fim Feliz"),
        ("El MuÃ±eco", "El Muñeco"),
        ("Título Comum", "Título Comum"),
    ],
)
def test_title_loses_what_the_transport_broke(raw: str, shown: str) -> None:
    assert repair_title(raw) == shown
    assert extract_vod_metadata(_entry("https://v.example/a.mp4", title=raw)).title == (
        shown
    )


@pytest.mark.parametrize(
    ("title", "key"),
    [
        # O ano que abre o título é nome; o de lançamento vem depois.
        ("2001 Maníacos (2005)", ("2001 maniacos", 2005)),
        ("2001 Maniacos 2005", ("2001 maniacos", 2005)),
        ("2001 Uma Odisseia no Espaço", ("2001 uma odisseia no espaco", None)),
        ("1964 - Um País (2019)", ("1964 um pais", 2019)),
        ("(1978) Título", ("titulo", 1978)),
        ("1917", ("1917", None)),
        ("(1917)", ("1917", None)),
        # Ano que ainda não chegou também é nome.
        ("Cidade 2049 (2017)", ("cidade 2049", 2017)),
        ("Cidade 2049", ("cidade 2049", None)),
        # Depois do ano entre parênteses vem ficha técnica, não título.
        ("Farol ( 1944) Dir: Fulano Starring Beltrana (1946)", ("farol", 1944)),
        ("Farol 1945 Colorized (1945)", ("farol", 1945)),
        # Marcas de arquivo, de versão e de estante.
        ("Farol 4K [Hybrid]", ("farol", None)),
        ("Farol REPACK 4K", ("farol", None)),
        ("Farol | 2 | 2004 | Latino", ("farol 2", 2004)),
        ("Farol_ A Volta_s 60fps.mkv", ("farol a volta s", None)),
        ("As%20Ondas", ("as ondas", None)),
        ("Dorama | MARÉ ALTA S01", ("mare alta", None)),
        ("Farol 0000", ("farol", None)),
        # ".27" é cópia do arquivo; "Vol.2" e "11.6" são da obra.
        ("Cavaleiros do Farol.27", ("cavaleiros do farol", None)),
        ("Farol Vol.2", ("farol vol 2", None)),
        ("Farol 11.6", ("farol 11 6", None)),
        # Filme cujo nome tem "latino" continua inteiro.
        ("Amante Latino (1979)", ("amante latino", 1979)),
    ],
)
def test_match_key_keeps_only_the_name(title: str, key: tuple[str, Any]) -> None:
    assert match_key(title) == key


def test_release_year_of_the_catalog_uses_the_same_rule() -> None:
    assert title_year("Sem ano") is None
    entry = _entry("https://v.example/a.mp4", title="2001 Maníacos (2005)")
    assert extract_vod_metadata(entry).year == 2005


# --- Número da sequência ----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Farol 3", ("farol", 3)),
        ("Farol: Parte II", ("farol", 2)),
        ("Farol Parte Dois", ("farol", 2)),
        ("Farol V", ("farol", 5)),
        ("Farol", ("farol", None)),
        ("Área 51", ("area 51", None)),
        ("Os Dois", ("os dois", None)),
    ],
)
def test_sequel_reads_the_number_at_the_end(
    text: str, expected: tuple[str, int | None]
) -> None:
    assert meta._sequel(text) == expected


@pytest.mark.parametrize(
    ("query", "name", "options", "conflict"),
    [
        ("guardioes do farol 3", "Guardiões do Farol", {}, True),
        ("guardioes do farol", "Guardiões do Farol 2", {}, True),
        ("guardioes do farol parte 2", "Guardiões do Farol Parte Um", {}, True),
        ("guardioes do farol 1", "Guardiões do Farol", {}, False),
        ("guardioes do farol 2", "Guardiões do Farol II", {}, False),
        ("sentido 8", "Sentido8", {}, False),
        # Mesmo ano: a fonte só numerou o que o TMDB não numera.
        ("guardioes do farol 3", "Guardiões do Farol", {"same_year": True}, False),
        ("guardioes do farol 3", "Guardiões do Farol 2", {"same_year": True}, True),
        # Em série, o número a mais costuma ser a temporada.
        ("guardioes do farol 3", "Guardiões do Farol", {"tv": True}, False),
        # Nome sem semelhança não opina.
        ("guardioes do farol 3", "Outra Obra", {}, False),
    ],
)
def test_sequel_conflict(
    query: str, name: str, options: dict[str, bool], conflict: bool
) -> None:
    assert meta._sequel_conflict(query, [name], **options) is conflict


def test_numbered_title_does_not_get_the_first_movie() -> None:
    first = _movie(1, "Guardiões do Farol", 2015, popularity=90)
    searches = {"guardioes do farol 3": [first]}

    assert _find(Tmdb(searches), "guardioes do farol 3") is None
    alternatives = {1: ["Guardiões do Farol"]}
    tmdb = Tmdb(searches, alternatives=alternatives)
    assert _find(tmdb, "guardioes do farol 3") is None


def _saga(**extra: Any) -> tuple[Any, list[Any]]:
    parts = [
        _movie(3, "Farol: O Resgate", 2020),
        _movie(1, "Farol Perdido", 2010),
        _movie(2, "Farol: A Volta", 2015, poster_path="/capa.jpg"),
        _movie(4, "Farol: Anunciado"),
    ]
    return Collections(
        {"farol perdido": [parts[1]]}, belongs={1: 70}, parts={70: parts}, **extra
    ), parts


def test_sequel_known_by_its_subtitle_comes_from_the_collection() -> None:
    assert _find(_saga()[0], "farol perdido 3") == 3
    assert _find(_saga()[0], "farol perdido 1") == 1
    # Parte sem data de estreia não conta, e a série só tem três.
    assert _find(_saga()[0], "farol perdido 4") is None


def test_collection_prefers_the_cover_and_the_year() -> None:
    hints = TitleHints(posters=COVER)
    assert _find(_saga()[0], "farol perdido 3", None, hints) == 2
    assert _find(_saga()[0], "farol perdido 9", 2020) == 3
    # Fora do ano exato, o número também precisa bater.
    assert _find(_saga()[0], "farol perdido 3", 2021) == 3
    assert _find(_saga()[0], "farol perdido 9", 2021) is None
    assert _find(_saga()[0], "farol perdido 3", 1990) is None


def test_collection_cover_does_not_beat_the_number_in_the_name() -> None:
    """A busca por "Farol 1" devolve o "Farol XI", e a fonte usa a capa dele."""
    parts = [
        _movie(1, "Farol Perdido", 2010),
        _movie(2, "Farol Perdido II: A Volta", 2015, poster_path="/capa.jpg"),
    ]
    tmdb = Collections(
        {"farol perdido": [parts[0]], "farol perdido 1": [parts[1]]},
        belongs={1: 70},
        parts={70: parts},
    )
    hints = TitleHints(posters=COVER)

    assert _find(tmdb, "farol perdido 1", None, hints) == 1
    assert _find(tmdb, "farol perdido 2", None, hints) == 2


def test_collection_out_of_order_needs_another_proof() -> None:
    """A série que estreou pela parte 4 não é numerada pela ordem de estreia."""
    parts = [_movie(1, "Farol Perdido", 1977), _movie(5, "Farol Perdido 5", 1980)]
    tmdb = Collections(
        {"farol perdido": [parts[0]]}, belongs={1: 70}, parts={70: parts}
    )

    assert _find(tmdb, "farol perdido 2") is None
    assert _find(tmdb, "farol perdido 2", 1980) == 5


def test_movie_without_a_collection_stays_without_a_sheet() -> None:
    twins = [_movie(1, "Farol Perdido", 2010), _movie(2, "Farol Perdido", 2012)]
    tmdb = Collections({"farol perdido": twins}, belongs={}, parts={})

    assert _find(tmdb, "farol perdido 2") is None
    assert not any(path.startswith("collection") for path in tmdb.paths)


# --- Capa que aponta outro homônimo -----------------------------------------


def test_cover_owner_beats_the_popular_namesake() -> None:
    popular = _movie(1, "Farol", 2023, popularity=99)
    owner = _movie(2, "Farol", 1953, poster_path="/capa.jpg", vote_count=900)
    tmdb = Tmdb({"farol": [popular]})
    hints = TitleHints(posters=COVER, main_posters=COVER, known=(owner,))

    assert _find(tmdb, "farol", None, hints) == 2
    # O ano escrito pela fonte vence a capa.
    assert _find(tmdb, "farol", 2023, hints) == 1
    # A capa de obra com outro nome não prova nada.
    stranger = _movie(3, "Montanha", 1953, poster_path="/capa.jpg")
    stray = TitleHints(posters=COVER, main_posters=COVER, known=(stranger,))
    assert _find(tmdb, "farol", None, stray) == 1


def test_unsure_cover_does_not_choose_the_work() -> None:
    """Duas capas igualmente comuns, ou nome só parecido, não decidem."""
    owner = _movie(2, "Farol", 2021, poster_path="/capa.jpg")
    both = frozenset({"capa.jpg", "outra.jpg"})
    unsure = TitleHints(posters=both, main_posters=both, known=(owner,))
    assert meta.cover_owner("movie", "farol", None, unsure) is None

    sure = TitleHints(posters=both, main_posters=COVER, known=(owner,))
    assert meta.cover_owner("movie", "o farol", None, sure) == owner
    assert meta.cover_owner("movie", "faros", None, sure) is None


def test_cover_of_an_obscure_old_namesake_is_an_error_of_the_source() -> None:
    """A fonte põe a capa do "Farol" de 1954 no filme famoso de 2001."""
    old = _movie(2, "Farol", 1954, poster_path="/capa.jpg", vote_count=6)
    famous = _movie(1, "Farol", 2001, popularity=99, vote_count=9000)
    hints = TitleHints(posters=COVER, main_posters=COVER, known=(old,))

    assert meta.cover_owner("movie", "farol", None, hints) is None
    assert _find(Tmdb({"farol": [famous, old]}), "farol", None, hints) == 1
    # O ano escrito pela fonte devolve a obra antiga.
    assert _find(Tmdb({"farol": [famous, old]}), "farol", 1954, hints) == 2
    # Contra um homônimo sem fama, ou mais velho, a capa continua valendo.
    peer = {**famous, "vote_count": 40}
    assert _find(Tmdb({"farol": [peer, old]}), "farol", None, hints) == 2
    older = _movie(1, "Farol", 1939, popularity=99, vote_count=9000)
    assert _find(Tmdb({"farol": [older, old]}), "farol", None, hints) == 2


def test_secondary_cover_breaks_the_tie_between_namesakes() -> None:
    twins = [
        _movie(1, "Farol", 2023, popularity=99, poster_path="/a.jpg"),
        _movie(2, "Farol", 1953, popularity=1, poster_path="/b.jpg"),
    ]
    hints = TitleHints(posters=COVER, main_posters=COVER)

    tmdb = Tmdb({"farol": twins}, images={2: ["capa.jpg"]})
    assert _find(tmdb, "farol", None, hints) == 2
    assert _find(Tmdb({"farol": twins}), "farol", None, hints) == 1


# --- Título em várias línguas -----------------------------------------------


def test_segments_need_two_names_of_the_same_work() -> None:
    wrong = _series(1, "Amor Cruzado", original_language="es")
    right = _series(2, "Kesişen Aşk", original_language="tr")
    searches = {"amor cruzado": [wrong], "kesisen ask": [right]}
    parts = TitleHints(parts=("amor cruzado", "kesisen ask"))
    key = "amor cruzado kesisen ask"

    # Só o original turco, inteiro e de uma obra só, basta.
    assert _find(Tmdb(searches), key, None, parts, kind="series") == 2
    twin = {**searches, "kesisen ask": [right, {**right, "id": 3}]}
    assert _find(Tmdb(twin), key, None, parts, kind="series") is None
    # Com os títulos alternativos, as duas partes apontam a mesma obra.
    tmdb = Tmdb(twin, alternatives={3: ["Amor Cruzado"]})
    assert _find(tmdb, key, None, parts, kind="series") == 3


def test_segments_match_the_name_and_the_original() -> None:
    movie = {**_movie(7, "Mar Perdido", 2021), "original_title": "Lost Sea"}
    searches = {"mar perdido": [movie], "lost sea": [movie]}
    parts = TitleHints(parts=("mar perdido", "lost sea"))

    assert _find(Tmdb(searches), "mar perdido lost sea", None, parts) == 7
    assert _find(Tmdb(searches), "mar perdido lost sea", 1999, parts) is None
    # O mesmo pedaço repetido é uma prova só.
    twice = TitleHints(parts=("mar perdido", "mar perdido"))
    assert _find(Tmdb(searches), "mar perdido mar perdido", None, twice) is None


def test_left_half_in_spanish_is_not_the_original_name() -> None:
    spanish = _series(1, "Vidas Cruzadas", original_language="es")
    tmdb = Tmdb({"vidas cruzadas": [spanish]})

    assert _find(tmdb, "vidas cruzadas kesisen", kind="series") is None


def test_list_position_and_trailing_article_are_not_the_name() -> None:
    second = _movie(2, "Bruxo e a Câmara", 2002)
    hints = TitleHints(parts=("2", "bruxo e a camara"))
    tmdb = Tmdb({"bruxo e a camara": [second]})
    assert _find(tmdb, "2 bruxo e a camara", None, hints) == 2

    mummy = _movie(3, "The Mummy Strikes", 1943)
    tmdb = Tmdb({"the mummy strikes": [mummy]})
    assert _find(tmdb, "mummy strikes the", 1943) == 3


# --- Fora da busca ----------------------------------------------------------


@pytest.mark.parametrize(
    ("shelves", "reason"),
    [
        (["XXX_RUS"], "adult"),
        (["Dramas Curtos", "Filmes"], "vertical"),
        (["ReelShort"], "vertical"),
        (["Especial | Karaoke"], "music"),
        (["音乐 · MV"], "music"),
        (["Memória (cinejornais)"], "newsreel"),
        (["Dramas Curtos", "Filmes - Romance"], ""),
        (["Filmes"], ""),
        (["Shows"], ""),
        ([], ""),
    ],
)
def test_uncataloged_reads_only_the_shelves(shelves: list[str], reason: str) -> None:
    assert cinema_sections.uncataloged(shelves) == reason


def test_enrich_leaves_uncataloged_titles_out_and_drops_their_sheets(
    tmp_path: Path,
) -> None:
    database = _catalog(
        tmp_path / "vod.db",
        ("Drama Vertical", {"genre": "Dramas Curtos"}),
        ("Drama Revisado", {"genre": "Dramas Curtos"}),
        ("Farol", {"genre": "Drama"}),
    )
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store("movie", "drama vertical", {"tmdb_id": 9, "title": "Homônimo"})
    aliases = {("movie", "drama revisado"): Alias(5, "Drama Revisado", 2024)}
    client = meta.TmdbClient(
        "t", fetch=Tmdb({"farol": [_movie(1, "Farol")]}), aliases=aliases
    )

    summary = enrich_catalog(
        database, cache, client, kinds=("movie",), log=lambda _: None
    )

    assert (summary["found"], summary["aside"], summary["vertical"]) == (2, 1, 1)
    sheets = lookup_cached(cache.path, "movie", ["drama vertical", "drama revisado"])
    assert set(sheets) == {"drama revisado"}
    assert catalog_coverage(database, cache.path, aliases)["movie"] == {
        "titles": 3,
        "found": 2,
        "missing": 0,
        "aside": 1,
    }
    assert catalog_coverage(tmp_path / "nada.db", cache.path) == {}


def test_adult_item_does_not_borrow_the_sheet_of_a_namesake(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store("movie", "farol", {"tmdb_id": 1, "title": "Farol"})
    catalog = VodCatalog(tmp_path / "vod.db", metadata_db=cache.path)
    rows = [{"id": g, "title": "Farol", "genre": g} for g in ("XXX_RUS", "Drama")]

    with closing(sqlite3.connect(":memory:", factory=_Connection)) as connection:
        adult, common = catalog._with_meta(connection, rows, "movie")

    assert adult["meta"] is None
    assert common["meta"]["tmdb_id"] == 1


# --- Fichas de regras antigas -----------------------------------------------


def _enrich(database: Path, cache: MetadataCache, tmdb: Tmdb, kind: str) -> Any:
    client = meta.TmdbClient("t", fetch=tmdb, aliases={})
    return enrich_catalog(database, cache, client, kinds=(kind,), log=lambda _: None)


def test_sheet_of_the_wrong_sequel_is_checked_once(tmp_path: Path) -> None:
    database = _catalog(tmp_path / "vod.db", ("Guardiões do Farol 3", {}))
    cache = MetadataCache(tmp_path / "meta.db")
    key, title = "guardioes do farol 3", "Guardiões do Farol"
    cache.store("movie", key, {"tmdb_id": 1, "title": title})

    assert _enrich(database, cache, Tmdb(), "movie")["miss"] == 1
    # Ficha casada com as regras de hoje não volta à fila.
    sheet = {"tmdb_id": 1, "title": title, "matcher": meta.MATCHER_VERSION}
    cache.store("movie", key, sheet)
    assert _enrich(database, cache, Tmdb(), "movie")["skipped"] == 1
    assert "matcher" not in lookup_cached(cache.path, "movie", [key])[key]


def test_sheet_of_another_namesake_follows_the_cover(tmp_path: Path) -> None:
    database = _catalog(
        tmp_path / "vod.db", ("Farol", {"tvg-logo": POSTER}), ("Farol (1953)", {})
    )
    cache = MetadataCache(tmp_path / "meta.db")
    current = {"title": "Farol", "matcher": meta.MATCHER_VERSION}
    cache.store("movie", "farol", {**current, "tmdb_id": 1, "year": 2023})
    owner = {**current, "tmdb_id": 2, "year": 1953, "poster_path": "/capa.jpg"}
    cache.store("movie", "farol|1953", {**owner, "vote_count": 900})

    summary = _enrich(database, cache, Tmdb(), "movie")

    assert (summary["found"], summary["skipped"]) == (1, 1)
    assert lookup_cached(cache.path, "movie", ["farol"])["farol"]["tmdb_id"] == 2
    assert _enrich(database, cache, Tmdb(), "movie")["skipped"] == 2


def test_title_that_borrowed_the_replaced_sheet_is_searched_again(
    tmp_path: Path,
) -> None:
    """ "Farol (2006)" usava a ficha de "Farol" até ela trocar de obra."""
    database = _catalog(
        tmp_path / "vod.db", ("Farol", {"tvg-logo": POSTER}), ("Farol (2006)", {})
    )
    cache = MetadataCache(tmp_path / "meta.db")
    current = {"title": "Farol", "matcher": meta.MATCHER_VERSION}
    cache.store("movie", "farol", {**current, "tmdb_id": 1, "year": 2006})
    owner = {**current, "tmdb_id": 2, "year": 2021, "poster_path": "/capa.jpg"}
    cache.store("movie", "outro farol", owner)
    own = _movie(1, "Farol", 2006)

    summary = _enrich(database, cache, Tmdb({"farol": [own]}), "movie")

    assert (summary["found"], summary["skipped"]) == (2, 0)
    sheets = lookup_cached(cache.path, "movie", ["farol", "farol|2006"])
    assert {key: sheet["tmdb_id"] for key, sheet in sheets.items()} == {
        "farol": 2,
        "farol|2006": 1,
    }


def test_enrich_state_carries_the_catalog_totals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = _catalog(tmp_path / "vod.db", ("Farol", {}))
    state = tmp_path / "state.json"
    monkeypatch.setenv("TMDB_API_TOKEN", "t")
    monkeypatch.setattr(meta, "_http_json", Tmdb())

    meta.enrich_from_env(
        database, tmp_path / "meta.db", state_path=state, log=lambda _: None
    )

    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["catalog"]["movie"]["missing"] == 1


def test_lookup_reads_more_keys_than_sqlite_accepts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(meta, "LOOKUP_BATCH", 2)
    cache = MetadataCache(tmp_path / "meta.db")
    keys = [f"obra {letter}" for letter in "abcde"]
    for key in keys:
        cache.store("movie", key, {"title": key})

    assert set(lookup_cached(cache.path, "movie", keys)) == set(keys)


def test_series_title_is_repaired_in_the_catalog(tmp_path: Path) -> None:
    entry = _entry(
        "https://v.example/a.mp4",
        title="Tosa &amp; Banho S01E01",
        attrs={"iptv-vod-kind": "series"},
    )
    build_vod_database([entry], tmp_path / "vod.db")
    assert iptv_vod.extract_vod_metadata(entry).series_title == "Tosa & Banho"
