"""O catálogo publicado servido como addon (``addon_export``).

Tudo sintético: um VOD de fixture montado com ``build_vod_database``, fichas
gravadas à mão no cache e uma loja de canais falsa. Os testes de ida e volta
instalam o addon exportado no próprio agregador e o passam pelo verificador,
porque o contrato que ele precisa cumprir é o que o StreamWorks lê.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import addon_check
import addon_contract
import addon_export
import addon_hub
import control_room_server as crs
import device_tokens
import playback_stats
import pytest
from addon_fetch import AddonFetchError
from addon_registry import AddonRegistry
from iptv_pipeline import Entry
from iptv_vod import build_vod_database
from iptv_vod_catalog import VOD_SNAPSHOT_CONTRACT, VodCatalog
from iptv_vod_metadata import MetadataCache, keys_for_imdb, match_key
from test_catalog_contracts import request, server_for

BASE = "https://sw.example/catalog/addon/tok"
MOVIE_IMDB = "tt0000001"
SERIES_IMDB = "tt0000002"


def _entry(url: str, title: str, kind: str, **attrs: str) -> Entry:
    return Entry(
        source="fonte-a",
        source_url="https://source.example/list.m3u",
        source_group="country/br/test",
        source_notes="",
        url=url,
        title=title,
        attrs={"group-title": "Teste", "iptv-vod-kind": kind, **attrs},
    )


def _entries() -> list[Entry]:
    return [
        _entry(
            "https://vod.example/movie/acao.mp4",
            "Filme de Ação (2025)",
            "movie",
            genre="Ação",
            **{"tvg-logo": "https://img.example/acao.jpg"},
        ),
        _entry(
            "http://vod.example/movie/acao-4k.mkv",
            "Filme de Ação (2025) 4K Dublado",
            "movie",
            genre="Ação",
        ),
        _entry(
            "https://vod.example/movie/comedia.mp4",
            "Comédia Nacional (2024)",
            "movie",
            genre="Comédia",
        ),
        _entry(
            "https://vod.example/movie/x.mp4",
            "Título Reservado (2020)",
            "movie",
            genre="Adultos XXX",
        ),
        _entry(
            "https://vod.example/s/show-s01e01.mp4",
            "Minha Série S01E01",
            "series",
            genre="Drama",
        ),
        _entry(
            "https://vod.example/s/show-s01e01-b.mp4",
            "Minha Série S01E01",
            "series",
            genre="Drama",
        ),
        _entry(
            "https://vod.example/s/show-s01e02.mp4",
            "Minha Série S01E02",
            "series",
            genre="Drama",
        ),
        _entry(
            "https://vod.example/s/show-s02e01.mp4",
            "Minha Série S02E01",
            "series",
            genre="Drama",
        ),
    ]


def _payload(imdb_id: str, title: str) -> dict[str, Any]:
    return {
        "tmdb_id": 10,
        "imdb_id": imdb_id,
        "poster_path": "/poster.jpg",
        "backdrop_path": "/fundo.jpg",
        "title": title,
        "year": 2025,
        "overview": "Sinopse sintética.",
        "genres": ["Ação", "Aventura"],
        "runtime": 101,
        "directors": ["Diretora Exemplo"],
        "cast": [{"name": "Atriz Exemplo", "character": "Ela", "profile_path": ""}],
        "imdb_rating": 7.5,
    }


class LiveStore:
    """Loja de canais mínima: duas categorias e dois grupos."""

    def __init__(self) -> None:
        self.groups = [
            {
                "key": "brcanal um",
                "display_name": "Canal Um",
                "logo": "https://img.example/um.png",
                "group": "Notícias",
                "categories": ["noticias"],
                "variants": [
                    {
                        "id": "ch_1",
                        "title": "Canal Um HD",
                        "label": "HD · fonte-a",
                        "url": "https://live.example/um/index.m3u8",
                        "headers": {"User-Agent": "Player/1"},
                        "quality": "HD",
                        "source": "fonte-a",
                    },
                    {
                        "id": "ch_2",
                        "title": "Canal Um SD",
                        "url": "http://live.example/um-sd.ts",
                        "headers": {},
                        "quality": "SD",
                        "source": "fonte-b",
                    },
                    {"id": "ch_3", "title": "Sem URL", "url": ""},
                ],
            },
            {
                "key": "canal dois",
                "display_name": "Canal Dois",
                "logo": "/api/logo?u=relativo",
                "group": "",
                "categories": ["esportes"],
                "variants": [],
            },
        ]

    def get_categories(self) -> list[dict]:
        return [
            {"slug": "noticias", "title": "Notícias", "count": 1},
            {"slug": "esportes", "title": "Esportes", "count": 1},
        ]

    def get_channel_groups(
        self, category: str = "", query: str = "", limit: int = 40, offset: int = 0
    ) -> dict:
        pool = [
            group
            for group in self.groups
            if (not category or category in group["categories"])
            and query.casefold() in group["display_name"].casefold()
        ]
        return {"total": len(pool), "groups": pool[offset : offset + limit]}

    def lookup_groups(self, keys: list[str]) -> dict[str, dict]:
        return {group["key"]: group for group in self.groups if group["key"] in keys}


class EmptyLive(LiveStore):
    def __init__(self) -> None:
        self.groups = []

    def get_categories(self) -> list[dict]:
        return []


@pytest.fixture
def vod(tmp_path: Path) -> VodCatalog:
    snapshot = tmp_path / "vod-snapshots" / "run-fixture"
    snapshot.mkdir(parents=True)
    database = snapshot / "vod.db"
    build_vod_database(_entries(), database, run_id="run-fixture")
    manifest = {
        "run_id": "run-fixture",
        "contract": VOD_SNAPSHOT_CONTRACT,
        "sha256": {"vod.db": hashlib.sha256(database.read_bytes()).hexdigest()},
    }
    (snapshot / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    pointer = tmp_path / "vod-current.json"
    pointer.write_text(
        json.dumps({"run_id": "run-fixture", "snapshot": str(snapshot)}),
        encoding="utf-8",
    )
    cache_path = tmp_path / "vod-metadata.db"
    cache = MetadataCache(cache_path)
    cache.store(
        "movie",
        match_key("Filme de Ação (2025)")[0],
        _payload(MOVIE_IMDB, "Filme de Ação"),
    )
    cache.store(
        "series", match_key("Minha Série")[0], _payload(SERIES_IMDB, "Minha Série")
    )
    cache.store("movie", "sem ficha", None)
    return VodCatalog(pointer, None, cache_path)


@pytest.fixture
def export(vod: VodCatalog) -> addon_export.CatalogExport:
    return addon_export.CatalogExport(vod, LiveStore(), metadata_db=vod.metadata_db)


def _movie_id(export: addon_export.CatalogExport, name: str) -> str:
    page = export.catalog("movie", addon_export.CATALOG_MOVIES, {"search": name})
    assert page is not None
    return str(page["metas"][0]["id"])


def _series_id(export: addon_export.CatalogExport) -> str:
    page = export.catalog("series", addon_export.CATALOG_SERIES, {})
    assert page is not None
    return str(page["metas"][0]["id"])


# -- leituras novas do VOD ---------------------------------------------------


def test_vod_item_and_series_videos_read_one_title(vod: VodCatalog) -> None:
    movie = vod.movies(query="comedia")["items"][0]
    found = vod.item(movie["id"])
    assert found is not None
    assert (found["kind"], found["url"]) == (
        "movie",
        "https://vod.example/movie/comedia.mp4",
    )
    assert found["meta"] is None and found["headers"] == {}
    assert vod.item("vod_inexistente") is None

    series = vod.series()["items"][0]
    videos = vod.series_videos(series["id"])
    assert videos is not None
    assert videos["series"]["meta"]["imdb_id"] == SERIES_IMDB
    assert [(i["season"], i["episode"]) for i in videos["items"]] == [
        (1, 1),
        (1, 1),
        (1, 2),
        (2, 1),
    ]
    assert vod.series_videos("serie_inexistente") is None


def test_vod_titles_matching_uses_the_metadata_key(vod: VodCatalog) -> None:
    key = match_key("Filme de Ação (2025)")[0]
    urls = sorted(item["url"] for item in vod.titles_matching("movie", key))
    # As duas cópias do mesmo filme; "Comédia Nacional" não casa.
    assert urls == [
        "http://vod.example/movie/acao-4k.mkv",
        "https://vod.example/movie/acao.mp4",
    ]
    series = vod.titles_matching("series", match_key("Minha Série")[0])
    assert [row["title"] for row in series] == ["Minha Série"]
    assert vod.titles_matching("movie", "") == []
    assert vod.titles_matching("movie", "titulo que nao existe") == []


def test_vod_reads_answer_empty_without_a_catalog(tmp_path: Path) -> None:
    empty = VodCatalog(tmp_path / "ausente.json")
    assert empty.item("x") is None
    assert empty.series_videos("x") is None
    assert empty.titles_matching("movie", "chave") == []
    assert empty.title_years("movie") == {}


def test_keys_for_imdb_reads_the_cache(vod: VodCatalog, tmp_path: Path) -> None:
    cache = vod.metadata_db
    assert cache is not None
    assert keys_for_imdb(cache, "movie", MOVIE_IMDB) == {"filme de acao": 2025}
    assert keys_for_imdb(cache, "series", MOVIE_IMDB) == {}
    assert keys_for_imdb(cache, "movie", "tt9999999") == {}
    # Id fora do formato não vira LIKE; cache ausente ou ilegível responde vazio.
    assert keys_for_imdb(cache, "movie", '%"') == {}
    assert keys_for_imdb(tmp_path / "ausente.db", "movie", MOVIE_IMDB) == {}
    broken = tmp_path / "quebrado.db"
    broken.write_bytes(b"isto nao e sqlite")
    assert keys_for_imdb(broken, "movie", MOVIE_IMDB) == {}
    # Outra ficha que só cita o id no texto não conta; ficha sem ano vale.
    extra = MetadataCache(cache)
    extra.store("movie", "cita o id", {"imdb_id": "tt7", "overview": MOVIE_IMDB})
    extra.store("movie", "sem ano", {"imdb_id": MOVIE_IMDB, "year": None})
    assert keys_for_imdb(cache, "movie", MOVIE_IMDB) == {
        "filme de acao": 2025,
        "sem ano": None,
    }


# -- manifesto ---------------------------------------------------------------


def test_manifest_declares_what_the_catalog_has(
    export: addon_export.CatalogExport,
) -> None:
    raw = export.manifest()
    parsed = addon_contract.parse_manifest(raw)
    assert parsed["id"] == addon_export.ADDON_ID
    assert parsed["types"] == ["movie", "series", "tv"]
    assert [c["id"] for c in parsed["catalogs"]] == [
        addon_export.CATALOG_MOVIES,
        addon_export.CATALOG_SERIES,
        addon_export.CATALOG_LIVE,
    ]
    genres = raw["catalogs"][0]["extra"][1]["options"]
    assert "Ação" in genres and not any("XXX" in genre for genre in genres)
    assert raw["catalogs"][2]["extra"][1]["options"] == ["Notícias", "Esportes"]
    stream = raw["resources"][2]
    assert stream["idPrefixes"] == ["streamworks:", "tt"]
    assert raw["resources"][1]["idPrefixes"] == ["streamworks:"]


def test_manifest_without_content_or_cache_declares_less(
    vod: VodCatalog, tmp_path: Path
) -> None:
    only_vod = addon_export.CatalogExport(vod, EmptyLive()).manifest()
    assert only_vod["types"] == ["movie", "series"]
    # Sem cache de fichas não há ponte de id do IMDb.
    assert only_vod["idPrefixes"] == ["streamworks:"]

    nothing = addon_export.CatalogExport(
        VodCatalog(tmp_path / "ausente.json"), EmptyLive()
    ).manifest()
    assert nothing["types"] == [] and nothing["catalogs"] == []

    only_live = addon_export.CatalogExport(
        VodCatalog(tmp_path / "ausente.json"),
        LiveStore(),
        metadata_db=tmp_path / "cache.db",
    ).manifest()
    assert only_live["types"] == ["tv"]
    assert only_live["idPrefixes"] == ["streamworks:"]


# -- catálogo ----------------------------------------------------------------


def test_movie_catalog_lists_searches_filters_and_pages(
    export: addon_export.CatalogExport,
) -> None:
    page = export.catalog("movie", addon_export.CATALOG_MOVIES, {})
    assert page is not None
    names = [meta["name"] for meta in page["metas"]]
    # O título adulto só apareceria com o gênero escolhido, que não é servido.
    # As duas cópias do "Filme de Ação" são um título só.
    # O que tem capa e nota vem antes (CAT-09).
    assert names == ["Filme de Ação", "Comédia Nacional (2024)"]
    with_meta = next(m for m in page["metas"] if m["name"] == "Filme de Ação")
    assert with_meta["poster"] == "https://image.tmdb.org/t/p/w342/poster.jpg"
    assert with_meta["releaseInfo"] == "2025"
    assert with_meta["genres"] == ["Ação", "Aventura"]
    assert with_meta["description"] == "Sinopse sintética."
    assert with_meta["imdbRating"] == "7.5"
    plain = page["metas"][1]
    assert plain["genres"] == ["Comédia"] and "poster" not in plain
    assert plain["id"].startswith("streamworks:movie:vod_")

    def names_for(extra: dict[str, str]) -> list[str]:
        found = export.catalog("movie", addon_export.CATALOG_MOVIES, extra)
        assert found is not None
        return [meta["name"] for meta in found["metas"]]

    assert names_for({"search": "comedia"}) == ["Comédia Nacional (2024)"]
    assert names_for({"genre": "Comédia"}) == ["Comédia Nacional (2024)"]
    assert names_for({"genre": "Adultos XXX"}) == []
    # Manifesto antigo em cache no cliente: a estante vira o gênero único.
    assert names_for({"genre": "Filmes | Comédia"}) == ["Comédia Nacional (2024)"]
    assert names_for({"genre": "Estante sem gênero"}) == []
    assert names_for({"skip": "1"}) == ["Comédia Nacional (2024)"]
    assert len(names_for({"skip": "abc"})) == 2
    assert names_for({"skip": "100"}) == []


def test_preview_of_a_bare_item_has_only_the_required_fields() -> None:
    bare = addon_export._preview({"id": "vod_1", "title": "Só o título"}, "movie")
    assert bare == {
        "id": "streamworks:movie:vod_1",
        "type": "movie",
        "name": "Só o título",
        "posterShape": "poster",
    }


def test_series_and_unknown_catalogs(export: addon_export.CatalogExport) -> None:
    page = export.catalog("series", addon_export.CATALOG_SERIES, {})
    assert page is not None
    assert [(m["type"], m["name"]) for m in page["metas"]] == [
        ("series", "Minha Série")
    ]
    assert export.catalog("movie", addon_export.CATALOG_SERIES, {}) is None
    assert export.catalog("movie", "outro", {}) is None


def test_live_catalog_lists_groups(export: addon_export.CatalogExport) -> None:
    page = export.catalog("tv", addon_export.CATALOG_LIVE, {})
    assert page is not None
    first, second = page["metas"]
    assert first == {
        "id": "streamworks:tv:brcanal um",
        "type": "tv",
        "name": "Canal Um",
        "posterShape": "square",
        "poster": "https://img.example/um.png",
        "logo": "https://img.example/um.png",
        "genres": ["Notícias"],
    }
    # Logo que não é URL absoluta e grupo vazio ficam de fora.
    assert set(second) == {"id", "type", "name", "posterShape"}

    def names_for(extra: dict[str, str]) -> list[str]:
        found = export.catalog("tv", addon_export.CATALOG_LIVE, extra)
        assert found is not None
        return [meta["name"] for meta in found["metas"]]

    assert names_for({"genre": "Esportes"}) == ["Canal Dois"]
    assert names_for({"genre": "noticias"}) == ["Canal Um"]
    assert names_for({"genre": "Inexistente"}) == []
    assert names_for({"search": "dois"}) == ["Canal Dois"]
    assert names_for({"skip": "1"}) == ["Canal Dois"]


# -- ficha -------------------------------------------------------------------


def test_movie_meta_carries_the_cached_sheet(
    export: addon_export.CatalogExport,
) -> None:
    found = export.meta("movie", _movie_id(export, "acao"))
    assert found is not None
    meta = found["meta"]
    assert meta["name"] == "Filme de Ação"
    assert meta["background"] == "https://image.tmdb.org/t/p/w1280/fundo.jpg"
    assert meta["runtime"] == "101 min"
    assert meta["cast"] == ["Atriz Exemplo"]
    assert meta["director"] == ["Diretora Exemplo"]
    assert meta["imdb_id"] == MOVIE_IMDB
    assert addon_contract.parse_meta(found) is not None

    plain = export.meta("movie", _movie_id(export, "comedia"))
    assert plain is not None
    assert set(plain["meta"]) == {
        "id",
        "type",
        "name",
        "posterShape",
        "releaseInfo",
        "genres",
    }


def test_series_meta_has_one_video_per_episode(
    export: addon_export.CatalogExport,
) -> None:
    found = export.meta("series", _series_id(export))
    assert found is not None
    videos = found["meta"]["videos"]
    # S01E01 existe duas vezes no catálogo e aparece uma só.
    assert [(v["season"], v["episode"]) for v in videos] == [(1, 1), (1, 2), (2, 1)]
    assert all(v["id"].startswith("streamworks:episode:vod_") for v in videos)
    parsed = addon_contract.parse_meta(found)
    assert parsed is not None and len(parsed["videos"]) == 3


def test_videos_without_episode_number_keep_catalog_order() -> None:
    videos = addon_export.CatalogExport._videos(
        [
            {"id": "a", "title": "Especial", "season": None, "episode": None},
            {
                "id": "b",
                "title": "Extra",
                "season": 1,
                "episode": None,
                "year": 2020,
                "logo": "https://img.example/b.jpg",
            },
        ]
    )
    assert [(v["season"], v["episode"]) for v in videos] == [(1, 1), (1, 2)]
    assert "released" not in videos[0] and "thumbnail" not in videos[0]
    assert videos[1]["released"] == "2020-01-01T00:00:00.000Z"
    assert videos[1]["thumbnail"] == "https://img.example/b.jpg"


def test_live_meta_and_unknown_ids(export: addon_export.CatalogExport) -> None:
    found = export.meta("tv", "streamworks:tv:brcanal um")
    assert found is not None
    assert found["meta"]["name"] == "Canal Um"
    assert found["meta"]["description"].startswith("3 fonte(s)")

    episode_id = "streamworks:episode:vod_x"
    for content_type, item_id in [
        ("tv", "streamworks:tv:nao existe"),
        ("movie", "streamworks:movie:vod_inexistente"),
        ("series", "streamworks:series:serie_inexistente"),
        ("movie", "tt0000001"),
        ("movie", "streamworks:movie:"),
        ("movie", "streamworks:tv:brcanal um"),
        ("channel", "streamworks:channel:x"),
        ("series", episode_id),
    ]:
        assert export.meta(content_type, item_id) is None, item_id
    # Um episódio não é ficha de filme.
    series = export.meta("series", _series_id(export))
    assert series is not None
    episode = series["meta"]["videos"][0]["id"].removeprefix("streamworks:episode:")
    assert export.meta("movie", f"streamworks:movie:{episode}") is None


# -- streams -----------------------------------------------------------------


def test_movie_stream_describes_the_source(
    export: addon_export.CatalogExport,
) -> None:
    found = export.streams("movie", _movie_id(export, "comedia"))
    assert found is not None
    assert found["streams"] == [
        {
            "url": "https://vod.example/movie/comedia.mp4",
            "name": "StreamWorks",
            "title": "Comédia Nacional (2024)\nfonte-a",
            "behaviorHints": {"bingeGroup": "streamworks-fonte-a"},
        }
    ]
    assert len(addon_contract.parse_streams(found)) == 1


def test_stream_hints_follow_quality_audio_and_transport() -> None:
    stream = addon_export._vod_stream(
        {
            "url": "http://vod.example/filme.mkv",
            "title": "Filme (2025) 4K [DUB] • VOD · fonte",
            "quality": "4K",
            "source": "fonte-b",
            "headers": {"Referer": "https://vod.example/"},
        }
    )
    assert stream["name"] == "StreamWorks\n4K"
    assert stream["title"] == "Filme (2025) 4K [DUB]\n4K · Dublado · fonte-b"
    assert stream["behaviorHints"] == {
        "bingeGroup": "streamworks-4k-dublado-fonte-b",
        "notWebReady": True,
        "proxyHeaders": {"request": {"Referer": "https://vod.example/"}},
    }
    # MP4 por https sem cabeçalho toca no navegador; HLS não.
    assert addon_export._not_web_ready("https://a.example/v.mp4", {}) is False
    assert addon_export._not_web_ready("https://a.example/v.m3u8", {}) is True


def test_episode_streams_include_every_copy(
    export: addon_export.CatalogExport,
) -> None:
    series = export.meta("series", _series_id(export))
    assert series is not None
    first, second, _third = series["meta"]["videos"]
    found = export.streams("series", first["id"])
    assert found is not None
    assert sorted(stream["url"] for stream in found["streams"]) == [
        "https://vod.example/s/show-s01e01-b.mp4",
        "https://vod.example/s/show-s01e01.mp4",
    ]
    one = export.streams("series", second["id"])
    assert one is not None and len(one["streams"]) == 1


def test_season_zero_is_not_mixed_with_the_first() -> None:
    episodes = [
        {
            "id": f"vod_s{season}",
            "kind": "episode",
            "title": f"Farol T{season}",
            "url": f"https://vod.example/s{season}.mp4",
            "series_id": "s",
            "season": season,
            "episode": 1,
        }
        for season in (0, 1)
    ]

    class Vod:
        def item(self, item_id: str) -> dict[str, Any]:
            return next(item for item in episodes if item["id"] == item_id)

        def series_videos(self, _series_id: str) -> dict[str, Any]:
            return {"series": {}, "items": episodes}

    videos = addon_export.CatalogExport._videos(episodes)
    assert [(v["season"], v["episode"]) for v in videos] == [(0, 1), (1, 1)]
    export = addon_export.CatalogExport(Vod(), LiveStore())  # type: ignore[arg-type]
    found = export.streams("series", "streamworks:episode:vod_s0")
    assert found is not None
    assert [s["url"] for s in found["streams"]] == ["https://vod.example/s0.mp4"]


def test_episode_without_number_streams_only_itself() -> None:
    class Vod:
        def item(self, item_id: str) -> dict[str, Any]:
            return {
                "id": item_id,
                "kind": "episode",
                "series_id": "s1",
                "season": None,
                "episode": None,
                "title": "Especial",
                "url": "https://vod.example/especial.mp4",
            }

    export = addon_export.CatalogExport(Vod(), EmptyLive())  # type: ignore[arg-type]
    found = export.streams("series", "streamworks:episode:vod_e")
    assert found is not None
    assert [s["url"] for s in found["streams"]] == ["https://vod.example/especial.mp4"]


def test_live_streams_list_the_variants(export: addon_export.CatalogExport) -> None:
    found = export.streams("tv", "streamworks:tv:brcanal um")
    assert found is not None
    hd, sd = found["streams"]  # a variante sem URL fica de fora
    assert hd["url"] == "https://live.example/um/index.m3u8"
    assert hd["title"] == "HD · fonte-a\nHD · fonte-a"
    assert hd["behaviorHints"]["proxyHeaders"] == {
        "request": {"User-Agent": "Player/1"}
    }
    assert sd["title"] == "Canal Um SD\nSD · fonte-b"
    assert sd["behaviorHints"]["notWebReady"] is True


def test_streams_for_imdb_ids_bridge_to_the_vod(
    export: addon_export.CatalogExport,
) -> None:
    movie = export.streams("movie", MOVIE_IMDB)
    assert movie is not None
    assert sorted(stream["url"] for stream in movie["streams"]) == [
        "http://vod.example/movie/acao-4k.mkv",
        "https://vod.example/movie/acao.mp4",
    ]
    episode = export.streams("series", f"{SERIES_IMDB}:1:1")
    assert episode is not None and len(episode["streams"]) == 2
    other = export.streams("series", f"{SERIES_IMDB}:2:1")
    assert other is not None
    assert [s["url"] for s in other["streams"]] == [
        "https://vod.example/s/show-s02e01.mp4"
    ]
    # Sem episódio, título desconhecido, tipo sem ponte e exportador sem cache.
    assert export.streams("series", SERIES_IMDB) == {"streams": []}
    assert export.streams("series", f"{SERIES_IMDB}:9:9") == {"streams": []}
    assert export.streams("movie", "tt9999999") == {"streams": []}
    assert export.streams("tv", MOVIE_IMDB) == {"streams": []}
    no_cache = addon_export.CatalogExport(export.vod, LiveStore())
    assert no_cache.streams("movie", MOVIE_IMDB) == {"streams": []}


def test_bridge_skips_homonyms_from_another_year(tmp_path: Path) -> None:
    """A chave não tem o ano: "Duna" de 1984 não é fonte de "Duna" de 2021."""

    def title(url: str, year: int | None, **more: Any) -> dict[str, Any]:
        return {"id": url, "title": "Duna", "url": url, "year": year, **more}

    class Vod:
        def titles_matching(self, kind: str, key: str) -> list[dict[str, Any]]:
            if kind == "series":
                return [title("serie-1984", 1984), title("serie-2021", 2021)]
            return [
                title("https://vod.example/duna-2021.mp4", 2021),
                title("https://vod.example/duna-2020.mp4", 2020),
                title("https://vod.example/duna-1984.mp4", 1984),
                title("https://vod.example/duna-sem-ano.mp4", None),
            ]

        def series_videos(self, series_id: str) -> dict[str, Any]:
            url = f"https://vod.example/{series_id}.mp4"
            return {"items": [title(url, None, season=1, episode=1)]}

    export = addon_export.CatalogExport(
        Vod(),  # type: ignore[arg-type]
        EmptyLive(),
        metadata_db=tmp_path / "cache.db",
        imdb_keys=lambda _path, _kind, _imdb: {"duna": 2021},
    )
    movie = export.streams("movie", "tt1160419")
    assert movie is not None
    assert [s["url"].rsplit("/", 1)[1] for s in movie["streams"]] == [
        "duna-2021.mp4",
        "duna-2020.mp4",
        "duna-sem-ano.mp4",
    ]
    series = export.streams("series", "tt1160419:1:1")
    assert series is not None
    assert [s["url"] for s in series["streams"]] == [
        "https://vod.example/serie-2021.mp4"
    ]
    assert addon_export._year_fits(1984, None) is True


def test_streams_refuse_unknown_ids(export: addon_export.CatalogExport) -> None:
    movie = _movie_id(export, "comedia")
    for content_type, item_id in [
        ("movie", "outro:1"),
        ("movie", "streamworks:movie:"),
        ("movie", "streamworks:movie:vod_inexistente"),
        ("tv", "streamworks:tv:nao existe"),
        ("series", "streamworks:episode:vod_inexistente"),
        # Tipo do pedido e tipo do id precisam combinar.
        ("series", movie),
        ("tv", movie),
        ("series", movie.replace(":movie:", ":episode:")),
    ]:
        assert export.streams(content_type, item_id) is None, item_id


# -- protocolo ---------------------------------------------------------------


def test_split_path_and_handle_follow_the_protocol(
    export: addon_export.CatalogExport,
) -> None:
    assert addon_export.split_path("/addon/tok/manifest.json") == (
        "tok",
        ["manifest.json"],
    )
    assert addon_export.split_path("/addon/a%20b/catalog/movie/x.json") == (
        "a b",
        ["catalog", "movie", "x.json"],
    )
    for path in ("/addon/tok", "/addon//manifest.json", "/outra/tok/manifest.json"):
        assert addon_export.split_path(path) is None

    status, body = addon_export.handle(export, ["manifest.json"])
    assert status == 200 and body["id"] == addon_export.ADDON_ID
    # ``extra`` é uma query dentro do caminho: "&" e "=" escapados são texto.
    status, body = addon_export.handle(
        export,
        [
            "catalog",
            "movie",
            addon_export.CATALOG_MOVIES,
            "search=a%26b%3Dc&skip=0.json",
        ],
    )
    assert (status, body) == (200, {"metas": []})
    status, body = addon_export.handle(
        export,
        ["catalog", "movie", addon_export.CATALOG_MOVIES, "genre=Com%C3%A9dia.json"],
    )
    assert status == 200 and len(body["metas"]) == 1
    status, body = addon_export.handle(
        export, ["stream", "tv", "streamworks%3Atv%3Abrcanal%20um.json"]
    )
    assert status == 200 and len(body["streams"]) == 2
    status, body = addon_export.handle(
        export, ["meta", "tv", "streamworks:tv:brcanal um.json"]
    )
    assert status == 200 and body["meta"]["name"] == "Canal Um"
    for parts in (
        ["manifest"],
        ["catalog", "movie", "outro.json"],
        ["subtitles", "movie", "x.json"],
        ["meta", "movie.json"],
        ["stream", "movie", "a", "b.json"],
    ):
        status, body = addon_export.handle(export, parts)
        assert status == 404 and "err" in body, parts


def _export_fetch(export: addon_export.CatalogExport):
    """``fetch`` que atende o addon exportado sem rede, como o gateway faria."""

    def fetch(url: str, *, limit: int, timeout: float) -> tuple[bytes, int | None]:
        split = addon_export.split_path(urlsplit(url).path.removeprefix("/catalog"))
        assert split is not None and split[0] == "tok"
        status, body = addon_export.handle(export, split[1])
        if status != 200:
            raise AddonFetchError(f"http_{status}")
        return json.dumps(body).encode(), None

    return fetch


def test_exported_addon_passes_the_checker(
    export: addon_export.CatalogExport,
) -> None:
    report = addon_check.check_addon(BASE, fetch=_export_fetch(export))
    assert report["ok"] is True and report["id"] == addon_export.ADDON_ID
    assert report["notes"] == []
    assert report["catalogs"] == 3
    failed = [c for c in report["checks"] if c["status"] == "falhou"]
    assert failed == []
    catalog = next(c for c in report["checks"] if c["resource"] == "catalog")
    assert catalog["sent"] == catalog["accepted"] > 0
    assert any(c["resource"] == "stream" and c["accepted"] for c in report["checks"])


def test_exported_addon_installs_in_the_aggregator(
    export: addon_export.CatalogExport, tmp_path: Path
) -> None:
    fetch = _export_fetch(export)
    registry = AddonRegistry(tmp_path / "data", fetch=fetch)
    hub = addon_hub.AddonHub(registry, fetch=fetch, stream_guard=lambda _url: True)
    registry.install(BASE)
    rows = hub.catalogs()["catalogs"]
    assert [row["id"] for row in rows] == [
        addon_export.CATALOG_MOVIES,
        addon_export.CATALOG_SERIES,
        addon_export.CATALOG_LIVE,
    ]
    movies = hub.catalog(addon_export.ADDON_ID, "movie", addon_export.CATALOG_MOVIES)
    assert len(movies["items"]) == 2
    copies = hub.streams("movie", movies["items"][0]["id"])["streams"]
    assert len(copies) == 2
    series_id = hub.catalog(
        addon_export.ADDON_ID, "series", addon_export.CATALOG_SERIES
    )["items"][0]["id"]
    meta = hub.meta("series", series_id)["meta"]
    assert len(meta["videos"]) == 3
    streams = hub.streams("series", meta["videos"][0]["id"])["streams"]
    assert len(streams) == 2 and all(stream["playable"] for stream in streams)
    # Um título de outro catálogo (id do IMDb) ganha os streams do VOD.
    bridged = hub.streams("movie", MOVIE_IMDB)["streams"]
    assert {stream["quality"] for stream in bridged} == {"4K", ""}
    found = hub.search("comedia")["rows"]
    assert [row["items"][0]["name"] for row in found] == ["Comédia Nacional (2024)"]


@pytest.fixture
def served(
    vod: VodCatalog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, LiveStore]:
    monkeypatch.setattr(crs, "_vod_catalog", lambda: vod)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    return tmp_path, LiveStore()


# -- fontes do catálogo na lista de streams do agregador --------------------


def test_bridged_streams_use_the_first_imdb_id_with_sources(
    export: addon_export.CatalogExport,
) -> None:
    found = export.bridged_streams("movie", ("tmdb:10", "tt9999999", MOVIE_IMDB))
    assert len(found) == 2
    assert export.bridged_streams("movie", ("tmdb:10", "streamworks:movie:x")) == []
    assert export.bridged_streams("series", (f"{SERIES_IMDB}:1:2",))[0]["url"] == (
        "https://vod.example/s/show-s01e02.mp4"
    )


def test_aggregator_lists_the_house_sources_first(
    export: addon_export.CatalogExport,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    addon_base = "https://addon.exemplo.invalid"
    routes = {
        f"{addon_base}/manifest.json": {
            "id": "org.exemplo.fontes",
            "version": "1.0.0",
            "name": "Fontes",
            "resources": ["stream"],
            "types": ["movie"],
            "idPrefixes": ["tt"],
        },
        f"{addon_base}/stream/movie/{MOVIE_IMDB}.json": {
            "streams": [
                {"url": "https://cdn.exemplo.invalid/filme-4k.mp4", "name": "4K"},
                {"infoHash": "a" * 40, "name": "1080p"},
            ]
        },
    }

    def fetch(url: str, *, limit: int, timeout: float) -> tuple[bytes, int | None]:
        if url not in routes:
            raise AddonFetchError("http_404")
        return json.dumps(routes[url]).encode(), None

    registry = AddonRegistry(tmp_path / "data", fetch=fetch)
    # A guarda de rede interna recusa tudo: vale só para URL de terceiro.
    hub = addon_hub.AddonHub(registry, fetch=fetch, stream_guard=lambda _url: False)
    try:
        registry.install(addon_base)
        result = hub.streams("movie", MOVIE_IMDB, local=export.bridged_streams)
        order = [(s["addon"], s["quality"], s["playable"]) for s in result["streams"]]
        assert order == [
            ("streamworks", "4K", True),
            ("streamworks", "", True),
            ("org.exemplo.fontes", "4K", False),
            ("org.exemplo.fontes", "FHD", False),
        ]
        house = result["streams"][0]
        assert house["addon_name"] == "StreamWorks" and house["reason"] == ""
        assert house["url"] == "http://vod.example/movie/acao-4k.mkv"
        assert house["audio"] == "dub" and house["web_ready"] is False
        assert result["addons"][0] == {
            "id": "streamworks",
            "name": "StreamWorks",
            "status": "ok",
            "message": "",
            "count": 2,
        }
        assert addon_hub.playable_urls(result) == [
            "http://vod.example/movie/acao-4k.mkv",
            "https://vod.example/movie/acao.mp4",
        ]

        # Sem fonte na casa não há linha do StreamWorks no relatório.
        other = hub.streams("movie", "tt9999999", local=export.bridged_streams)
        assert [report["id"] for report in other["addons"]] == ["org.exemplo.fontes"]

        # O que não é URL tocável fica de fora, e o teto de streams vale.
        def odd(_type: str, _ids: tuple[str, ...]) -> list[dict[str, Any]]:
            return [
                {"nada": True},
                {"infoHash": "b" * 40},
                {"url": "ftp://vod.example/x.mp4"},
                {"url": "https://vod.example/a.mp4"},
                {"url": "https://vod.example/b.mp4"},
            ]

        monkeypatch.setattr(addon_contract, "MAX_STREAMS", 1)
        capped = hub.streams("movie", "tt9999999", local=odd)
        assert [s["url"] for s in capped["streams"]] == ["https://vod.example/a.mp4"]
    finally:
        hub.close()


def test_streams_route_adds_the_house_sources(
    served: tuple[Path, LiveStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir, store = served
    registry = AddonRegistry(data_dir)
    instance = addon_hub.AddonHub(registry)
    monkeypatch.setattr(crs, "_ADDON_HUB", (data_dir, instance))
    try:
        with server_for(store) as (port, _store):
            status, _headers, data = request(
                port, "GET", f"/api/addons/streams/series/{SERIES_IMDB}:1:1"
            )
            body = json.loads(data)
            assert status == 200
            assert [s["addon"] for s in body["streams"]] == ["streamworks"] * 2
            # Liberadas para a sonda e o proxy do player, como as de addon.
            status, _headers, data = request(
                port, "GET", "/api/addons/streams/movie/tmdb:1?alt=" + MOVIE_IMDB
            )
            assert status == 200 and len(json.loads(data)["streams"]) == 2
            status, _headers, data = request(
                port, "GET", "/api/addons/subtitles/movie/" + MOVIE_IMDB
            )
            assert status == 200 and json.loads(data)["subtitles"] == []
    finally:
        instance.close()


def test_owned_titles_follow_the_bridge(export: addon_export.CatalogExport) -> None:
    """A marca da fileira e as fontes da ficha têm de dizer a mesma coisa."""
    ids = [MOVIE_IMDB, "tt9999999", "tmdb:10", SERIES_IMDB]
    assert export.owned_titles("movie", ids) == {MOVIE_IMDB}
    assert export.bridged_streams("movie", (MOVIE_IMDB,))
    assert export.owned_titles("series", ids) == {SERIES_IMDB}
    assert export.owned_titles("tv", ids) == set()
    no_cache = addon_export.CatalogExport(export.vod, LiveStore())
    assert no_cache.owned_titles("movie", ids) == set()


def test_owned_titles_skip_homonyms_from_another_year(tmp_path: Path) -> None:
    class Vod:
        years: frozenset[int | None] = frozenset({1984})

        def title_years(self, kind: str) -> dict[str, frozenset[int | None]]:
            return {"duna": self.years}

    vod = Vod()
    export = addon_export.CatalogExport(
        vod,  # type: ignore[arg-type]
        EmptyLive(),
        metadata_db=tmp_path / "cache.db",
        imdb_keys=lambda _path, _kind, _imdb: {"duna": 2021},
    )
    assert export.owned_titles("movie", ["tt1160419"]) == set()
    vod.years = frozenset({1984, None})
    assert export.owned_titles("movie", ["tt1160419"]) == {"tt1160419"}


def test_addon_rows_say_where_a_title_plays(
    served: tuple[Path, LiveStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regressão da AUD-32: a fileira misturava título sem fonte sem avisar."""
    data_dir, store = served
    base = "https://catalogo.exemplo.invalid"
    metas = [
        {"id": MOVIE_IMDB, "type": "movie", "name": "Filme de Ação"},
        {"id": "tt9999999", "type": "movie", "name": "Só na ficha"},
        {"id": "canal:1", "type": "tv", "name": "Canal"},
    ]
    routes: dict[str, Any] = {
        f"{base}/manifest.json": {
            "id": "org.exemplo.catalogo",
            "version": "1.0.0",
            "name": "Catálogo",
            "resources": ["catalog"],
            "types": ["movie", "tv"],
            "catalogs": [
                {
                    "type": "movie",
                    "id": "top",
                    "name": "Top",
                    "extra": [{"name": "search"}],
                }
            ],
        },
        f"{base}/catalog/movie/top.json": {"metas": metas},
        f"{base}/catalog/movie/top/search=filme.json": {"metas": metas},
        "https://fontes.exemplo.invalid/manifest.json": {
            "id": "org.exemplo.fontes",
            "version": "1.0.0",
            "name": "Fontes",
            "resources": ["stream"],
            "types": ["movie"],
            "idPrefixes": ["tt"],
        },
        "https://fontes.exemplo.invalid/stream/movie/tt9999999.json": {
            "streams": [{"url": "https://video.exemplo.invalid/filme.mp4"}]
        },
    }

    def fetch(url: str, *, limit: int, timeout: float) -> tuple[bytes, int | None]:
        return json.dumps(routes[url]).encode(), None

    registry = AddonRegistry(data_dir, fetch=fetch)
    instance = addon_hub.AddonHub(registry, fetch=fetch, stream_guard=lambda _url: True)
    monkeypatch.setattr(crs, "_ADDON_HUB", (data_dir, instance))
    try:
        registry.install(base)
        with server_for(store) as (port, _store):

            def marks(path: str) -> list[str | None]:
                status, _headers, data = request(port, "GET", path)
                assert status == 200
                body = json.loads(data)
                items = body["items"] if "items" in body else body["rows"][0]["items"]
                return [item.get("source") for item in items]

            row = "/api/addons/catalog/org.exemplo.catalogo/movie/top"
            assert marks(row) == ["own", "none", None]
            assert marks("/api/addons/search?q=filme") == ["own", "none", None]
            # Com um addon de streams, só ele sabe se o outro título toca.
            registry.install("https://fontes.exemplo.invalid")
            assert marks(row) == ["own", None, None]
            # AUD-32: a ficha pergunta ao addon; o que tocou é título ganho.
            # A conta é gravada depois da resposta, por isso a espera.
            title = "/api/addons/streams/movie/tt9999999"
            assert request(port, "GET", title)[0] == 200
            deadline = time.monotonic() + 5
            section: dict[str, Any] = {}
            while not section.get("ganhos_via_addon") and time.monotonic() < deadline:
                time.sleep(0.01)
                section = playback_stats.sections_for_run(data_dir, "run-fixture").get(
                    "addons", {}
                )
            del section["atualizado_em"]
            assert section == {
                "titulos_vistos": 2,
                "tocam_pela_casa": 1,
                "ganhos_via_addon": 1,
                "sem_fonte": 0,
                "nao_perguntados": 0,
            }
        # Quem chama sem o catálogo da casa não recebe marca nenhuma.
        plain = instance.catalog("org.exemplo.catalogo", "movie", "top")
        assert all("source" not in item for item in plain["items"])
    finally:
        instance.close()


# -- rota e autorização ------------------------------------------------------


GATEWAY = {"X-StreamWorks-Gateway": "1"}


def test_route_serves_the_addon_on_the_lan_without_a_token(
    served: tuple[Path, LiveStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    _data, store = served
    monkeypatch.setattr(crs, "_GZIP_MIN_BYTES", 64)
    with server_for(store) as (port, _store):
        status, headers, data = request(port, "GET", "/addon/local/manifest.json")
        assert status == 200
        assert json.loads(data)["id"] == addon_export.ADDON_ID
        # Cliente de outra origem lê; nenhum cookie acompanha a resposta.
        assert headers["Access-Control-Allow-Origin"] == "*"
        assert headers["Cache-Control"] == "private, max-age=300"
        assert "Set-Cookie" not in headers
        status, headers, data = request(
            port,
            "GET",
            f"/addon/local/catalog/movie/{addon_export.CATALOG_MOVIES}.json",
            extra={"Accept-Encoding": "gzip"},
        )
        assert status == 200 and headers["Content-Encoding"] == "gzip"
        status, headers, data = request(port, "GET", "/addon/local/outro.json")
        assert status == 404 and headers["Cache-Control"] == "no-store"
        assert "err" in json.loads(data)
        assert request(port, "GET", "/addon/local")[0] == 404


def test_route_through_the_gateway_needs_a_device_token(
    served: tuple[Path, LiveStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir, store = served
    device, token = device_tokens.create(data_dir, "cliente externo")
    _other, no_catalog = device_tokens.create(data_dir, "só prefs", ("preferences",))
    with server_for(store) as (port, _store):

        def status_for(candidate: str) -> int:
            return request(
                port, "GET", f"/addon/{candidate}/manifest.json", extra=GATEWAY
            )[0]

        assert status_for(token) == 200
        assert status_for("swd_token_inventado") == 401
        assert status_for(no_catalog) == 401
        status, headers, data = request(
            port,
            "GET",
            f"/addon/{token}/stream/movie/{MOVIE_IMDB}.json",
            extra=GATEWAY,
        )
        assert status == 200 and len(json.loads(data)["streams"]) == 2
        assert "Set-Cookie" not in headers

        assert device_tokens.revoke(data_dir, device["id"]) is True
        status, headers, data = request(
            port, "GET", f"/addon/{token}/manifest.json", extra=GATEWAY
        )
        assert status == 401 and json.loads(data) == {"err": "token inválido"}
        assert headers["Cache-Control"] == "no-store"

        # Modo aberto de propósito (LAN) e modo desconhecido (fecha).
        monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "local-open")
        assert status_for("qualquer") == 200
        monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "outro")
        assert status_for(token) == 401


def test_route_refuses_when_the_token_file_is_unreadable(
    served: tuple[Path, LiveStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    _data, store = served

    def boom(*_args: object) -> None:
        raise OSError("disco")

    monkeypatch.setattr(device_tokens, "verify", boom)
    with server_for(store) as (port, _store):
        status, _headers, _data = request(
            port, "GET", "/addon/swd_x/manifest.json", extra=GATEWAY
        )
        assert status == 401


def test_gateway_responses_never_carry_the_control_cookie(
    served: tuple[Path, LiveStore],
) -> None:
    """Regressão: o 401 do catálogo saía pelo gateway com o token de controle."""
    data_dir, store = served
    device_tokens.create(data_dir, "tv")
    with server_for(store) as (port, _store):
        status, headers, _data = request(port, "GET", "/api/vod/summary", extra=GATEWAY)
        assert status == 401 and "Set-Cookie" not in headers
        # Na LAN o cookie continua indo para a PWA.
        status, headers, _data = request(port, "GET", "/api/vod/summary")
        assert status == 200
        assert headers["Set-Cookie"].startswith(f"{crs.CONTROL_TOKEN_COOKIE}=")


def test_request_log_never_shows_the_path_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert crs._redact_path_token("/addon/swd_abc/manifest.json") == (
        "/addon/[token]/manifest.json"
    )
    assert crs._redact_path_token("/api/vod/summary") == "/api/vod/summary"

    class Handler:
        path = "/addon/swd_segredo/catalog/movie/x.json"
        headers = {"Host": "127.0.0.1"}
        client_address = ("127.0.0.1", 1)

    monkeypatch.setenv("IPTV_LOG_REQUESTS", "1")
    stderr = io.StringIO()
    monkeypatch.setattr(crs.sys, "stderr", stderr)
    crs._log_http_event(
        Handler(),  # type: ignore[arg-type]
        "access",
        message='"GET /addon/swd_segredo/catalog/movie/x.json HTTP/1.1" 200 -',
    )
    logged = stderr.getvalue()
    assert "swd_segredo" not in logged
    assert logged.count("/addon/[token]/catalog/movie/x.json") == 2


def test_gateway_forwards_the_addon_and_strips_cookies() -> None:
    caddyfile = (crs.ROOT / "deploy" / "docker" / "Caddyfile").read_text(
        encoding="utf-8"
    )
    block = caddyfile.split("@addon_export {", 1)[1].split("@playlist_api", 1)[0]
    assert "path /catalog/addon/*" in block and "method GET" in block
    assert "uri strip_prefix /catalog" in block
    assert "header_up X-StreamWorks-Gateway 1" in block
    for header in ("Authorization", "Cookie", "X-IPTV-Control-Token", "Origin"):
        assert f"header_up -{header}" in block
    # Nenhuma rota do gateway devolve cookie.
    proxies = caddyfile.count("reverse_proxy control-room:8472 {")
    assert proxies == caddyfile.count("\t\t\theader_down -Set-Cookie\n") == 7


def test_vod_titles_matching_has_no_cap_for_common_words(tmp_path: Path) -> None:
    """AUD-31: só a maior palavra filtrava, com LIMIT 400; "Zz Amor" vinha
    depois de 450 títulos com "amor" e a ponte IMDb não o achava."""
    database = tmp_path / "vod.db"
    entries = [
        Entry(
            source="fixture",
            source_url="https://source.example/list.m3u",
            source_group="country/br/test",
            source_notes="",
            url=f"https://vod.example/movie/amor-{number:03d}.mp4",
            title=f"Amor {number:03d}",
            attrs={"group-title": "Filmes"},
        )
        for number in range(450)
    ]
    entries.append(
        Entry(
            source="fixture",
            source_url="https://source.example/list.m3u",
            source_group="country/br/test",
            source_notes="",
            url="https://vod.example/movie/zz-amor.mp4",
            title="Zz Amor",
            attrs={"group-title": "Filmes"},
        )
    )
    build_vod_database(entries, database, run_id="cap")
    catalog = VodCatalog(tmp_path / "ausente.json", database)
    found = catalog.titles_matching("movie", match_key("Zz Amor")[0])
    assert [item["url"] for item in found] == ["https://vod.example/movie/zz-amor.mp4"]
