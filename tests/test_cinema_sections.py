"""Seções do Cinema (ADD-23): a regra que decide a estante e quem a usa."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import addon_contract
import addon_hub
import cinema_sections
import pytest
from addon_lists import ListStore
from addon_registry import AddonRegistry
from test_addon_lists import LIST_URL, Clock, FakeDownload
from test_addon_lists import get as list_get
from test_addons import BASE, FakeNet, manifest

# -- a regra -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "section"),
    [
        # Grupos e gêneros como as fontes os escrevem.
        ("Animes Dublados", "anime"),
        ("Animes Legendados", "anime"),
        ("Series | Crunchyroll", "anime"),
        ("Series | Funimation Now", "anime"),
        ("Anime", "anime"),
        ("Series | Dorama", "dorama"),
        ("Doramas", "dorama"),
        ("K-Drama", "dorama"),
        ("kdramas", "dorama"),
        ("Dramas Coreanos", "dorama"),
        ("Dramas Asiáticos", "dorama"),
        ("Series | Novelas", "novela"),
        ("Novela", "novela"),
        ("Telenovelas", "novela"),
        ("Series | Turcas", "novela"),
        ("Novelinhas", "novelinha"),
        ("Dramas Curtos", "novelinha"),
        ("Reels Shorts", "novelinha"),
        ("Micro Dramas", "novelinha"),
        ("Filmes | Animacao", "desenho"),
        ("Animação", "desenho"),
        ("Infantil", "desenho"),
        ("Filmes | Infantis", "desenho"),
        ("Desenhos", "desenho"),
        ("Kids", "desenho"),
        # Empates: a ordem das regras decide.
        ("Novelinhas e Novelas", "novelinha"),
        ("Animes | Infantil", "anime"),
        # O que não é seção nenhuma.
        ("Drama", ""),
        ("Filmes | Drama", ""),
        ("Series | Netflix", ""),
        ("Filmes | Família", ""),
        ("Animados pela vida", ""),
        ("Novelaria", ""),
        ("", ""),
    ],
)
def test_classify_reads_the_shelf_name(name: str, section: str) -> None:
    assert cinema_sections.classify(name) == section


def test_classify_joins_names_and_ignores_what_is_not_text() -> None:
    assert cinema_sections.classify("Em alta", "kitsu-anime-trending") == "anime"
    assert cinema_sections.classify(None, 7, ["anime"]) == ""
    assert cinema_sections.classify() == ""


def test_for_catalog_prefers_the_type_and_keeps_live_apart() -> None:
    shelf = cinema_sections.for_catalog
    # O tipo de seção vence o nome; o nome decide para filme e série.
    assert shelf("anime", "Top seeded", "top-anime") == "anime"
    assert shelf("dorama", "Novelas") == "dorama"
    assert shelf("series", "Crunchyroll", "cru") == "anime"
    assert shelf("movie", "Animação") == "desenho"
    assert shelf("series", "Popular", "top") == "series"
    assert shelf("movie", "Popular", "top") == "movie"
    # Canal ao vivo nunca vira seção, nem com nome de seção.
    assert shelf("tv", "Canais | [24H] Animes") == "live"
    assert shelf("channel", "Desenhos") == "live"
    # Tipo que o app não conhece não tem estante.
    assert shelf("podcast", "Animes") == ""
    assert shelf(None, "Animes") == ""


def test_sections_are_public_in_a_fixed_order() -> None:
    assert cinema_sections.IDS == ("anime", "dorama", "novela", "novelinha", "desenho")
    assert addon_contract.SECTION_TYPES == cinema_sections.IDS
    assert set(cinema_sections.IDS) <= set(addon_contract.TYPES)
    assert cinema_sections.label("novelinha") == "Novelinhas"
    assert cinema_sections.label("outra") == "outra"
    assert cinema_sections.public("anime", rows=3) == {
        "id": "anime",
        "label": "Animes",
        "description": "Animação japonesa, em séries e filmes.",
        "rows": 3,
    }


# -- fileiras de addon ---------------------------------------------------------


def test_addon_catalogs_carry_the_section_and_the_sections_found(
    tmp_path: Path,
) -> None:
    net = FakeNet()
    catalogs = [
        {"type": "movie", "id": "top", "name": "Popular"},
        {"type": "series", "id": "cru", "name": "Crunchyroll"},
        {"type": "anime", "id": "em-alta", "name": "Em alta"},
        {
            "type": "anime",
            "id": "busca",
            "name": "Busca de animes",
            "extra": [{"name": "search", "isRequired": True}],
        },
        {
            "type": "dorama",
            "id": "so-busca",
            "name": "Doramas",
            "extra": [{"name": "search", "isRequired": True}],
        },
        {"type": "tv", "id": "ao-vivo", "name": "Canais de desenhos"},
    ]
    net.add(BASE, manifest(types=["movie", "series", "tv", "anime"], catalogs=catalogs))
    registry = AddonRegistry(tmp_path, fetch=net)
    hub = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    try:
        registry.install(BASE)
        body = hub.catalogs()
    finally:
        hub.close()

    assert [(row["id"], row["section"]) for row in body["catalogs"]] == [
        ("top", "movie"),
        ("cru", "anime"),
        ("em-alta", "anime"),
        ("busca", "anime"),
        ("so-busca", "dorama"),
        ("ao-vivo", "live"),
    ]
    # Fileira que só responde a busca não aparece no Cinema: não conta, e a
    # seção que só tem fileira assim (dorama) não é anunciada.
    assert body["sections"] == [cinema_sections.public("anime", rows=2)]


# -- listas do usuário ---------------------------------------------------------

SECTION_M3U = """#EXTM3U
#EXTINF:-1 group-title="Canais | [24H] Animes",Canal de Animes
http://live.exemplo.invalid/animes.ts
#EXTINF:-1 group-title="Filmes | Drama",Filme Comum
http://vod.exemplo.invalid/movie/u/p/1.mp4
#EXTINF:-1 group-title="Filmes | Animacao",Desenho Um
http://vod.exemplo.invalid/movie/u/p/2.mp4
#EXTINF:-1 group-title="Dramas Curtos",Novelinha Um
http://vod.exemplo.invalid/movie/u/p/3.mp4
#EXTINF:-1 group-title="Animes Dublados",Anime Um S01E01
http://vod.exemplo.invalid/series/u/p/11.mp4
#EXTINF:-1 group-title="Animes Dublados",Anime Um S01E02
http://vod.exemplo.invalid/series/u/p/12.mp4
#EXTINF:-1 group-title="Animes Legendados",Anime Dois S01E01
http://vod.exemplo.invalid/series/u/p/13.mp4
#EXTINF:-1 group-title="Animes Dublados",Anime, o Filme
http://vod.exemplo.invalid/movie/u/p/4.mp4
#EXTINF:-1 group-title="Series | Dorama",Dorama Um S01E01
http://vod.exemplo.invalid/series/u/p/21.mp4
#EXTINF:-1 group-title="Series | Netflix",Série Comum S01E01
http://vod.exemplo.invalid/series/u/p/31.mp4
#EXTINF:-1 group-title="Animes XXX Adultos",Anime Reservado S01E01
http://vod.exemplo.invalid/series/u/p/41.mp4
"""


@pytest.fixture
def section_list(tmp_path: Path) -> tuple[ListStore, str]:
    lists = ListStore(tmp_path, download=FakeDownload(SECTION_M3U), clock=Clock())
    return lists, lists.add("m3u", "Lista com seções", LIST_URL)


def _names(lists: ListStore, key: str, path: str) -> list[tuple[str, str]]:
    return [
        (meta["type"], meta["name"]) for meta in list_get(lists, key, path)["metas"]
    ]


def test_a_list_publishes_one_catalog_per_section_found(
    section_list: tuple[ListStore, str],
) -> None:
    lists, key = section_list
    raw = list_get(lists, key, "manifest.json")
    parsed = addon_contract.parse_manifest(raw)

    # Depois de Canais, Filmes e Séries, as seções na ordem fixa. Novela não
    # tem grupo nesta lista; o grupo de canais e o grupo adulto não contam.
    assert [(c["type"], c["id"], c["name"]) for c in parsed["catalogs"]] == [
        ("tv", "canais", "Canais"),
        ("movie", "filmes", "Filmes"),
        ("series", "series", "Séries"),
        ("anime", "anime", "Animes"),
        ("dorama", "dorama", "Doramas"),
        ("novelinha", "novelinha", "Novelinhas"),
        ("desenho", "desenho", "Desenhos"),
    ]
    assert parsed["types"] == [
        "tv",
        "movie",
        "series",
        "anime",
        "dorama",
        "novelinha",
        "desenho",
    ]
    # A ficha e os streams seguem sendo de filme, série e canal.
    assert raw["resources"][1]["types"] == ["tv", "movie", "series"]


def test_a_section_catalog_mixes_series_and_movies_of_its_groups(
    section_list: tuple[ListStore, str],
) -> None:
    lists, key = section_list
    # Série aparece uma vez, com filme do mesmo grupo, na ordem da lista.
    assert _names(lists, key, "catalog/anime/anime.json") == [
        ("series", "Anime Um"),
        ("series", "Anime Dois"),
        ("movie", "Anime, o Filme"),
    ]
    assert _names(lists, key, "catalog/dorama/dorama.json") == [("series", "Dorama Um")]
    assert _names(lists, key, "catalog/novelinha/novelinha.json") == [
        ("movie", "Novelinha Um")
    ]
    assert _names(lists, key, "catalog/desenho/desenho.json") == [
        ("movie", "Desenho Um")
    ]
    # Busca e paginação valem para a seção.
    assert _names(lists, key, "catalog/anime/anime/search=dois.json") == [
        ("series", "Anime Dois")
    ]
    assert _names(lists, key, "catalog/anime/anime/skip=2.json") == [
        ("movie", "Anime, o Filme")
    ]
    assert len(_names(lists, key, "catalog/anime/anime/skip=abc.json")) == 3
    # O título continua em Filmes e Séries.
    assert ("series", "Anime Um") in _names(lists, key, "catalog/series/series.json")

    # O item da seção abre a mesma ficha e os mesmos streams da série.
    series = list_get(lists, key, "catalog/anime/anime.json")["metas"][0]
    assert series["id"].startswith(f"lista:{key}:series:")
    assert series["genres"] == ["Animes Dublados"]
    meta = list_get(lists, key, f"meta/series/{series['id']}.json")["meta"]
    assert [video["episode"] for video in meta["videos"]] == [1, 2]
    assert addon_contract.parse_catalog(
        list_get(lists, key, "catalog/anime/anime.json")
    )


def test_a_section_the_list_does_not_have_answers_404(
    section_list: tuple[ListStore, str],
) -> None:
    lists, key = section_list
    for path in (
        "catalog/novela/novela.json",  # seção sem grupo nesta lista
        "catalog/anime/outro.json",  # o id do catálogo é o da seção
    ):
        status, _body = lists.respond(key, path.split("/"))
        assert status == 404, path


def test_section_catalog_fills_posters_from_the_artwork_cache(
    section_list: tuple[ListStore, str],
) -> None:
    lists, key = section_list
    asked: list[tuple[str, list[str]]] = []

    class Artwork:
        def sheets(self, content_type: str, names: list[str]) -> dict[str, Any]:
            asked.append((content_type, names))
            return {
                name: {"poster": f"https://img.exemplo.invalid/{name}"}
                for name in names
            }

        def fields(self, sheet: dict[str, Any]) -> dict[str, Any]:
            return sheet

    lists.artwork = Artwork()  # type: ignore[assignment]
    metas = list_get(lists, key, "catalog/anime/anime.json")["metas"]
    # Um pedido por tipo, com os títulos daquele tipo.
    assert asked == [
        ("movie", ["Anime, o Filme"]),
        ("series", ["Anime Um", "Anime Dois"]),
    ]
    assert [meta["poster"] for meta in metas] == [
        "https://img.exemplo.invalid/Anime Um",
        "https://img.exemplo.invalid/Anime Dois",
        "https://img.exemplo.invalid/Anime, o Filme",
    ]
