"""AUD-27: correspondência no TMDB que não perde série por conectivo ou acento.

Séries sem ficha somavam 11.247 episódios ("Lei e Ordem Unidade de Vitimas
Especiais", 1.064; "Bob Esponja Calca Quadrada", 461). Respostas TMDB
sintéticas, gravadas à mão.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import iptv_vod_metadata as meta
from iptv_vod_metadata import TmdbClient

SVU = {
    "id": 2734,
    "name": "Lei & Ordem: Unidade de Vítimas Especiais",
    "original_name": "Law & Order: Special Victims Unit",
    "first_air_date": "1999-09-20",
}
SPONGE = {
    "id": 387,
    "name": "Bob Esponja Calça Quadrada",
    "original_name": "SpongeBob SquarePants",
    "first_air_date": "1999-05-01",
}
DETAILS = {"name": "Série", "first_air_date": "1999-01-01", "overview": "x"}


class Routes:
    """Responde à busca pelo idioma e pela consulta; grava cada chamada."""

    def __init__(self, searches: dict[tuple[str, str], list[dict[str, Any]]]) -> None:
        self.searches = searches
        self.calls: list[tuple[str, str]] = []

    def __call__(self, url: str, _headers: dict[str, str]) -> Any:
        parsed = urlparse(url)
        params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if parsed.path.endswith(("/search/tv", "/search/movie")):
            key = (params.get("language", ""), params.get("query", ""))
            self.calls.append(key)
            return {"results": self.searches.get(key, [])}
        if "alternative_titles" in parsed.path:
            return {"results": []}
        return {**DETAILS, "id": int(parsed.path.rsplit("/", 1)[-1])}


def test_connective_and_accent_do_not_change_the_score() -> None:
    assert (
        meta._name_score("lei e ordem unidade de vitimas especiais", [str(SVU["name"])])
        == 1.0
    )
    assert meta._canon("Bob Esponja: Calça Quadrada") == "bob esponja calca quadrada"
    assert meta._query_variants("lei e ordem") == ["lei & ordem"]
    assert meta._query_variants("cidade de deus") == []


def test_ampersand_variant_finds_the_series_without_en_us() -> None:
    routes = Routes({("pt-BR", "lei & ordem unidade de vitimas especiais"): [SVU]})

    sheet = TmdbClient("t", fetch=routes).lookup(
        "series", "lei e ordem unidade de vitimas especiais", None
    )

    assert sheet is not None and sheet["tmdb_id"] == 2734
    assert all(language == "pt-BR" for language, _ in routes.calls)


def test_right_series_below_five_homonyms_is_found() -> None:
    decoys = [
        {"id": 900 + i, "name": f"Bob {name}", "first_air_date": "2010-01-01"}
        for i, name in enumerate(
            ("Marley", "Ross", "Burnquist", "Dylan", "Cuspe", "Sinclar")
        )
    ]
    routes = Routes({("pt-BR", "bob esponja calca quadrada"): [*decoys, SPONGE]})

    sheet = TmdbClient("t", fetch=routes).lookup(
        "series", "bob esponja calca quadrada", None
    )

    # Na 7ª posição: com os 5 primeiros, ficava sem ficha.
    assert sheet is not None and sheet["tmdb_id"] == 387


def test_en_us_search_runs_only_when_pt_br_fails() -> None:
    found = Routes({("pt-BR", "bob esponja calca quadrada"): [SPONGE]})
    TmdbClient("t", fetch=found).lookup("series", "bob esponja calca quadrada", None)
    assert [language for language, _ in found.calls] == ["pt-BR"]

    english = {**SPONGE, "name": "SpongeBob SquarePants"}
    missed = Routes({("en-US", "spongebob squarepants"): [english]})
    sheet = TmdbClient("t", fetch=missed).lookup(
        "series", "spongebob squarepants", None
    )
    assert sheet is not None and sheet["tmdb_id"] == 387
    assert [language for language, _ in missed.calls] == ["pt-BR", "en-US"]


def test_miss_is_retried_after_a_week() -> None:
    assert meta.MISS_TTL_DAYS == 7
