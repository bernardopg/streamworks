"""Contratos do enriquecimento TMDB/OMDb do Cinema (``iptv_vod_metadata``).

Nenhum teste sai para a rede: o ``TmdbClient`` recebe um ``fetch`` falso que
responde por trecho de URL, e ``_http_json`` é exercitado com ``urlopen``
substituído. O que importa proteger é o aceite da correspondência (título
parecido e ano compatível), o formato do payload que a UI consome e o cache,
que decide quanto da cota do TMDB cada execução gasta.
"""

from __future__ import annotations

import contextlib
import io
import time
import json
import sqlite3
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

import pytest


import iptv_vod_metadata as meta
from iptv_vod_catalog import VodCatalog
from iptv_vod_metadata import (
    MetadataCache,
    TmdbClient,
    audio_flag,
    enrich_catalog,
    enrich_from_env,
    lookup_cached,
    match_key,
)
from test_vod_catalog import _build_database, _build_signed_snapshot


MOVIE_DETAILS = {
    "id": 10,
    "title": "Filme de Ação",
    "original_title": "Action Movie",
    "release_date": "2025-03-01",
    "overview": "",
    "poster_path": "/poster.jpg",
    "backdrop_path": "/backdrop.jpg",
    "genres": [{"name": "Ação"}],
    "runtime": 118,
    "status": "Released",
    "vote_average": 7.4,
    "vote_count": 900,
    "external_ids": {"imdb_id": "tt001"},
    "credits": {
        "cast": [{"name": "Atriz", "character": "Heroína", "profile_path": "/a.jpg"}],
        "crew": [
            {"name": "Diretora", "job": "Director"},
            {"name": "X", "job": "Writer"},
        ],
    },
    "release_dates": {
        "results": [
            {"iso_3166_1": "US", "release_dates": [{"certification": "R"}]},
            {
                "iso_3166_1": "BR",
                "release_dates": [{"certification": ""}, {"certification": "16"}],
            },
        ]
    },
}

SERIES_DETAILS = {
    "id": 20,
    "name": "Minha Série",
    "original_name": "My Show",
    "first_air_date": "2020-01-01",
    "overview": "Uma série.",
    "genres": [{"name": "Drama"}],
    "episode_run_time": [45],
    "number_of_seasons": 3,
    "number_of_episodes": 30,
    "networks": [{"name": "Rede"}],
    "created_by": [{"name": "Criadora"}],
    "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-14"}]},
}


class FakeFetch:
    """Responde pela primeira chave cujo trecho aparece na URL."""

    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes
        self.calls: list[str] = []

    def __call__(self, url: str, headers: dict[str, str]) -> Any:
        self.calls.append(url)
        for fragment, response in self.routes.items():
            if fragment in url:
                if isinstance(response, Exception):
                    raise response
                return response
        return None


def _search(*results: dict[str, Any]) -> dict[str, Any]:
    return {"results": list(results)}


def test_audio_flag_reads_list_markers() -> None:
    assert audio_flag("Tuesday: O Último Abraço [L]") == "legendado"
    assert audio_flag("KILL BLUE (L)") == "legendado"
    assert audio_flag("Filme - Dublado") == "dublado"
    assert audio_flag("Filme [DUB]") == "dublado"
    assert audio_flag("Filme Dual Áudio") == "dual"
    assert audio_flag("Leg Day") == ""


def test_match_key_strips_noise_and_extracts_year() -> None:
    assert match_key("Tuesday: O Último Abraço [L]") == (
        "tuesday o ultimo abraco",
        None,
    )
    assert match_key("Retrospectiva SBT (2021)") == ("retrospectiva sbt", 2021)
    assert match_key("Halloween - A Noite do Terror FHD") == (
        "halloween a noite do terror",
        None,
    )
    assert match_key("Filme • VOD · Fonte")[0] == "filme"


def test_movie_lookup_builds_ui_payload_with_fallbacks() -> None:
    fetch = FakeFetch(
        {
            "/search/movie": _search(
                {"id": 99, "title": "Outra Coisa", "popularity": 900},
                {
                    "id": 10,
                    "title": "Filme de Ação",
                    "release_date": "2025-03-01",
                    "popularity": 5,
                },
            ),
            "language=en-US": {"overview": "English overview."},
            "/movie/10": MOVIE_DETAILS,
            "omdbapi": {
                "imdbRating": "7.9",
                "Metascore": "N/A",
                "Ratings": [{"Source": "Rotten Tomatoes", "Value": "91%"}],
            },
        }
    )
    client = TmdbClient("tok", omdb_key="k", fetch=fetch)

    payload = client.lookup("movie", "filme de acao", 2025)

    assert payload is not None
    assert payload["tmdb_id"] == 10
    assert payload["certification"] == "16"
    assert payload["overview"] == "English overview."
    assert payload["directors"] == ["Diretora"]
    assert payload["cast"][0]["character"] == "Heroína"
    assert payload["runtime"] == 118 and payload["seasons"] is None
    assert (payload["imdb_rating"], payload["metascore"], payload["rt"]) == (
        7.9,
        None,
        "91%",
    )
    assert "year=2025" in fetch.calls[0]
    assert client.headers["Authorization"] == "Bearer tok"


def test_lookup_rejects_low_score_and_distant_year() -> None:
    fetch = FakeFetch(
        {
            "/search/movie": _search(
                {"id": 1, "title": "Nada a Ver"},
                {"id": 2, "title": "Filme de Ação", "release_date": "1990-01-01"},
            )
        }
    )
    assert TmdbClient("t", fetch=fetch).lookup("movie", "filme de acao", 2025) is None
    # Estrito, ano dentro da busca e janela de ±3 anos recusam 1990; a última
    # passada ainda consulta os títulos alternativos de "Nada a Ver". Depois
    # vem a busca en-US (AUD-27), que também recusa.
    assert len(fetch.calls) == 5
    assert "/movie/1/alternative_titles" in fetch.calls[-2]
    assert "language=en-US" in fetch.calls[-1]


def test_lookup_accepts_alternative_title() -> None:
    fetch = FakeFetch(
        {
            "/movie/3/alternative_titles": {
                "titles": [{"iso_3166_1": "BR", "title": "Orações Para Bobby"}]
            },
            "/tv/4/alternative_titles": {"results": []},
            "/search/movie": _search({"id": 3, "title": "Rezando Por Bobby"}),
            "/search/tv": _search({"id": 4, "name": "Joan of Arcadia"}),
            "/movie/3": MOVIE_DETAILS,
        }
    )
    client = TmdbClient("t", fetch=fetch)
    payload = client.lookup("movie", "oracoes para bobby", None)
    assert payload is not None and payload["tmdb_id"] == 3
    assert client.lookup("series", "joan de arcadia", None) is None


def test_match_key_drops_series_catalog_labels() -> None:
    assert match_key("Série Criadas e Malvadas S01")[0] == "criadas e malvadas"
    assert match_key("Dorama Mr. Plankton S01E02")[0] == "mr plankton"
    assert match_key("Cobra Kai T5")[0] == "cobra kai"
    assert match_key("Malhação Temporada 2")[0] == "malhacao"
    assert match_key("Minha Série")[0] == "minha serie"


def test_lookup_falls_back_to_year_in_title_and_wider_window() -> None:
    fetch = FakeFetch(
        {
            "query=mulher+maravilha+1984": _search(
                {
                    "id": 7,
                    "title": "Mulher-Maravilha 1984",
                    "release_date": "2020-12-16",
                }
            ),
            "/search/movie": _search(
                {"id": 8, "title": "Marighella", "release_date": "2021-11-04"}
            ),
            "/movie/": MOVIE_DETAILS,
        }
    )
    client = TmdbClient("t", fetch=fetch)
    wonder = client.lookup("movie", *match_key("Mulher-Maravilha 1984"))
    assert wonder is not None and wonder["tmdb_id"] == 7
    marighella = client.lookup("movie", *match_key("Marighella (2019)"))
    assert marighella is not None and marighella["tmdb_id"] == 8
    assert match_key("1917") == ("1917", None)
    calls = len(fetch.calls)
    assert client.lookup("movie", "", None) is None and len(fetch.calls) == calls


def test_series_lookup_uses_tv_endpoints_and_us_rating() -> None:
    fetch = FakeFetch(
        {
            "/search/tv": _search({"id": 20, "name": "Minha Série"}),
            "/tv/20": SERIES_DETAILS,
        }
    )

    payload = TmdbClient("t", fetch=fetch).lookup("series", "minha serie", None)

    assert payload is not None
    assert payload["certification"] == "TV-14"
    assert (payload["seasons"], payload["episodes"], payload["runtime"]) == (3, 30, 45)
    assert payload["network"] == "Rede" and payload["directors"] == ["Criadora"]
    assert payload["imdb_rating"] is None


def test_details_missing_returns_none_and_omdb_errors_are_ignored() -> None:
    fetch = FakeFetch({"/search/movie": _search({"id": 5, "title": "Filme"})})
    assert TmdbClient("t", fetch=fetch).lookup("movie", "filme", None) is None

    broken = FakeFetch({"omdbapi": URLError("offline")})
    client = TmdbClient("t", omdb_key="k", fetch=broken)
    assert client._omdb("tt1") == {"omdb_pending": True}
    assert not client.omdb_exhausted


def test_omdb_quota_stops_calls_and_marks_pending() -> None:
    fetch = FakeFetch({"omdbapi": _http_error(401)})
    client = TmdbClient("t", omdb_key="k", fetch=fetch)
    assert client._omdb("tt1") == {"omdb_pending": True}
    assert client._omdb("tt2") == {"omdb_pending": True}
    assert client.omdb_exhausted
    assert len(fetch.calls) == 1


def _http_error(code: int, headers: dict[str, str] | None = None) -> HTTPError:
    # Os fakes levantam o erro sem passar por _http_json, que é quem fecha o
    # corpo em produção; já fechado, o 3.14 não emite ResourceWarning no GC.
    error = HTTPError("https://x", code, "err", headers or {}, io.BytesIO(b""))  # type: ignore[arg-type]
    error.close()
    return error


def test_http_json_retries_429_and_maps_404(monkeypatch: pytest.MonkeyPatch) -> None:
    responses: list[Any] = [
        _http_error(429, {"Retry-After": "2"}),
        io.BytesIO(b'{"ok": true}'),
    ]
    sleeps: list[float] = []

    def fake_urlopen(request: Any, timeout: float) -> Any:
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(meta, "urlopen", fake_urlopen)
    monkeypatch.setattr(meta.time, "sleep", sleeps.append)
    assert meta._http_json("https://x", {}) == {"ok": True}
    assert sleeps == [2.0]

    responses[:] = [_http_error(404)]
    assert meta._http_json("https://x", {}) is None

    responses[:] = [_http_error(500)]
    with pytest.raises(HTTPError):
        meta._http_json("https://x", {})


def test_cache_ttl_and_readonly_lookup(tmp_path: Path) -> None:
    path = tmp_path / "cache" / "meta.db"
    assert lookup_cached(path, "movie", ["a"]) == {}
    cache = MetadataCache(path)
    cache.store("movie", "a", {"title": "A"})
    cache.store("movie", "b", None)

    assert cache.fresh_keys("movie") == {"a", "b"}
    assert cache.fresh_keys("movie", now=10**12) == set()
    cache.store("movie", "c", {"title": "C", "omdb_pending": True})
    day = 86400
    # AUD-25: nota do OMDb pendente não vence a ficha do TMDB; o retry é só do
    # OMDb (``refresh_omdb``). Antes, depois de 1 dia, "c" saía do fresco e a
    # busca TMDB inteira era refeita.
    assert cache.fresh_keys("movie", now=time.time() + 2 * day) == {"a", "b", "c"}
    assert lookup_cached(path, "movie", ["a", "b", ""]) == {"a": {"title": "A"}}
    assert lookup_cached(path, "movie", []) == {}
    assert lookup_cached(tmp_path / "cache", "movie", ["a"]) == {}


class FakeClient:
    def __init__(self, failures: dict[str, Exception] | None = None) -> None:
        self.failures = failures or {}
        self.calls: list[tuple[str, str, int | None]] = []

    def lookup(self, kind: str, key: str, year: int | None) -> dict[str, Any] | None:
        self.calls.append((kind, key, year))
        if key in self.failures:
            raise self.failures[key]
        return {"title": key} if "acao" in key or "serie" in key else None


def test_enrich_catalog_respects_cache_budget_and_errors(tmp_path: Path) -> None:
    database = _build_database(tmp_path)
    cache = MetadataCache(tmp_path / "meta.db")
    client = FakeClient({"comedia nacional": URLError("offline")})
    logs: list[str] = []

    summary = enrich_catalog(
        database,
        cache,
        client,
        workers=2,
        log=logs.append,  # type: ignore[arg-type]
    )

    assert summary == {
        "found": 2,
        "miss": 0,
        "vertical": 0,
        "aside": 0,
        "skipped": 0,
        "errors": 1,
    }
    assert ("movie", "filme de acao", 2025) in client.calls
    assert "erros" in logs[-1]

    again = enrich_catalog(database, cache, client, budget=1, log=logs.append)  # type: ignore[arg-type]
    assert again == {
        "found": 0,
        "miss": 0,
        "vertical": 0,
        "aside": 0,
        "skipped": 2,
        "errors": 1,
    }

    refreshed = enrich_catalog(
        database,
        cache,
        FakeClient(),  # type: ignore[arg-type]
        kinds=("movie",),
        budget=1,
        refresh=True,
        log=logs.append,
    )
    assert refreshed["found"] + refreshed["miss"] == 1


def test_enrich_catalog_aborts_on_auth_error(tmp_path: Path) -> None:
    database = _build_database(tmp_path)
    client = FakeClient({"filme de acao": _http_error(401)})
    with pytest.raises(HTTPError):
        enrich_catalog(
            database,
            MetadataCache(tmp_path / "meta.db"),
            client,  # type: ignore[arg-type]
            kinds=("movie",),
            log=lambda _: None,
        )


def test_enrich_catalog_counts_server_errors(tmp_path: Path) -> None:
    database = _build_database(tmp_path)
    client = FakeClient({"filme de acao": _http_error(502)})
    summary = enrich_catalog(
        database,
        MetadataCache(tmp_path / "meta.db"),
        client,  # type: ignore[arg-type]
        kinds=("movie",),
        log=lambda _: None,
    )
    assert summary["errors"] == 1


def test_enrich_from_env_requires_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TMDB_API_TOKEN", raising=False)
    assert enrich_from_env(tmp_path / "vod.db", tmp_path / "meta.db") is None

    captured: dict[str, Any] = {}

    def fake_enrich(vod_db: Path, cache: MetadataCache, client: TmdbClient, **kw: Any):
        captured.update(client=client, kw=kw)
        return {"found": 0, "miss": 0, "skipped": 0, "errors": 0}

    monkeypatch.setenv("TMDB_API_TOKEN", " tok ")
    monkeypatch.setenv("OMDB_API_KEY", "om")
    monkeypatch.setattr(meta, "enrich_catalog", fake_enrich)
    assert enrich_from_env(tmp_path / "vod.db", tmp_path / "m.db", budget=5) is not None
    assert captured["client"].omdb_key == "om"
    assert captured["kw"]["budget"] == 5


def test_catalog_attaches_meta_and_audio(tmp_path: Path) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)
    cache_path = tmp_path / "meta.db"
    MetadataCache(cache_path).store("movie", "filme de acao", {"poster_path": "/p.jpg"})
    MetadataCache(cache_path).store("series", "minha serie", {"seasons": 2})
    catalog = VodCatalog(pointer, metadata_db=cache_path)

    movies = {item["title"]: item for item in catalog.movies()["items"]}
    assert movies["Filme de Ação (2025)"]["meta"] == {"poster_path": "/p.jpg"}
    assert movies["Comédia Nacional (2024)"]["meta"] is None
    assert movies["Comédia Nacional (2024)"]["audio"] == ""
    assert catalog.series()["items"][0]["meta"] == {"seasons": 2}
    series_id = catalog.series()["items"][0]["id"]
    assert catalog.episodes(series_id)["series"]["meta"] == {"seasons": 2}
    assert catalog.recordings()["items"][0]["meta"] is None


def test_catalog_without_cache_keeps_meta_empty(tmp_path: Path) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)
    item = VodCatalog(pointer).movies()["items"][0]
    assert item["meta"] is None


def test_corrupt_cache_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "meta.db"
    sqlite3.connect(path).close()
    assert lookup_cached(path, "movie", ["a"]) == {}
    path.write_text(json.dumps({"not": "sqlite"}), encoding="utf-8")
    assert lookup_cached(path, "movie", ["a"]) == {}


def test_vod_enrich_command_requires_catalog_and_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import argparse

    import iptv_ops

    args = argparse.Namespace(kind="movie", budget=10, workers=1, refresh=False)
    monkeypatch.setattr(iptv_ops, "ROOT", tmp_path)
    with pytest.raises(RuntimeError, match="streamworks vod"):
        iptv_ops._run_vod_enrich(args)

    current = tmp_path / "playlists" / "current"
    current.mkdir(parents=True)
    _build_database(current)
    monkeypatch.delenv("TMDB_API_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="TMDB_API_TOKEN"):
        iptv_ops._run_vod_enrich(args)

    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        iptv_ops,
        "enrich_from_env",
        lambda database, cache, **kw: seen.update(db=database, kw=kw) or {"found": 1},
    )
    assert iptv_ops._run_vod_enrich(args) == {"found": 1}
    assert seen["db"] == current / "vod.db"
    assert seen["kw"]["kinds"] == ("movie",)
    parsed = iptv_ops.build_parser().parse_args(["vod-enrich", "--budget", "0"])
    assert parsed.func is iptv_ops._run_vod_enrich and parsed.kind == "all"


def test_lookup_keeps_most_popular_of_equal_matches() -> None:
    fetch = FakeFetch(
        {
            "/search/movie": _search(
                {"id": 1, "title": "Filme", "popularity": 9},
                {"id": 2, "title": "Filme", "popularity": 1},
            )
        }
    )
    assert TmdbClient("t", fetch=fetch).lookup("movie", "filme", None) is None
    assert any("/movie/1?" in url for url in fetch.calls)
    assert not any("/movie/2?" in url for url in fetch.calls)


def test_enrich_catalog_without_budget_logs_progress(tmp_path: Path) -> None:
    database = tmp_path / "vod.db"
    titles = [f"Filme de Acao {n}" for n in range(250)] + ["A"]
    with contextlib.closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE items (title TEXT, kind TEXT)")
        connection.executemany(
            "INSERT INTO items VALUES (?, 'movie')", [(t,) for t in titles]
        )
        connection.commit()
    logs: list[str] = []

    summary = enrich_catalog(
        database,
        MetadataCache(tmp_path / "meta.db"),
        FakeClient(),  # type: ignore[arg-type]
        kinds=("movie",),
        budget=0,
        log=logs.append,
    )

    assert summary == {
        "found": 250,
        "miss": 0,
        "vertical": 0,
        "aside": 0,
        "skipped": 0,
        "errors": 0,
    }
    assert "vod-enrich movie: 250/250" in logs


def test_cache_closes_connections(tmp_path: Path) -> None:
    # O enrich completo grava ~26 mil chaves; conexão sem close() esgotava o
    # ulimit de 1024 descritores do container ("unable to open database file").
    fds = Path("/proc/self/fd")
    if not fds.is_dir():
        pytest.skip("sem /proc")
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store("movie", "aquecimento", None)
    before = len(list(fds.iterdir()))
    for index in range(200):
        cache.store("movie", f"k{index}", {"i": index})
        cache.fresh_keys("movie")
    assert len(list(fds.iterdir())) <= before + 2


def test_metadata_coverage_counts_found_miss_and_pending(tmp_path: Path) -> None:
    path = tmp_path / "meta.db"
    assert meta.metadata_coverage(path) == {}
    cache = MetadataCache(path)
    cache.store("movie", "a", {"title": "A"})
    cache.store("movie", "b", {"title": "B", "omdb_pending": True})
    cache.store("movie", "c", None)
    cache.store("series", "d", None)

    assert meta.metadata_coverage(path) == {
        "movie": {"found": 2, "miss": 1, "omdb_pending": 1},
        "series": {"found": 0, "miss": 1, "omdb_pending": 0},
    }


def test_enrich_from_env_records_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_path = tmp_path / "run-state" / "enrich.json"
    monkeypatch.setenv("TMDB_API_TOKEN", "tok")
    seen: list[dict[str, Any]] = []
    monkeypatch.setenv("IPTV_VOD_ENRICH_BUDGET_MOVIE", "12")

    def fake_enrich(_db: Path, _cache: MetadataCache, client: TmdbClient, **kw: Any):
        kw["log"]("vod-enrich movie: 250/500")
        seen.append(json.loads(state_path.read_text(encoding="utf-8")))
        client.omdb_exhausted = True
        return {"found": 1, "miss": 0, "skipped": 0, "errors": 0}

    monkeypatch.setattr(meta, "enrich_catalog", fake_enrich)
    logs: list[str] = []
    enrich_from_env(
        tmp_path / "vod.db",
        tmp_path / "m.db",
        state_path=state_path,
        log=logs.append,
        kinds=("movie",),
        budget=0,
    )
    assert logs == ["vod-enrich movie: 250/500"]
    assert seen[0]["status"] == "running"
    assert seen[0]["budgets"]["movie"] == 12
    assert seen[0]["last_log"] == "vod-enrich movie: 250/500"
    final = json.loads(state_path.read_text(encoding="utf-8"))
    assert (final["status"], final["kinds"], final["budget"]) == (
        "completed",
        ["movie"],
        0,
    )
    assert final["omdb_exhausted"] is True
    assert final["finished_at"]

    def broken(*_args: Any, **_kw: Any) -> dict[str, int]:
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(meta, "enrich_catalog", broken)
    with pytest.raises(sqlite3.OperationalError):
        enrich_from_env(tmp_path / "vod.db", tmp_path / "m.db", state_path=state_path)
    failed = json.loads(state_path.read_text(encoding="utf-8"))
    assert failed["status"] == "failed"
    assert "unable to open database file" in failed["error"]


def test_vod_enrich_freezes_secret_at_job_start(tmp_path, monkeypatch):
    import os
    import argparse
    import iptv_ops
    import secret_store

    monkeypatch.setattr(iptv_ops, "ROOT", tmp_path)
    current = tmp_path / "playlists" / "current"
    current.mkdir(parents=True)
    _build_database(current)
    monkeypatch.delenv("STREAMWORKS_SETTINGS_VERSION", raising=False)
    key = "TMDB_API_TOKEN"
    monkeypatch.delenv(key, raising=False)
    secret_store.change(
        tmp_path / "config", dict(action="set", key=key, value="synthetic-new")
    )
    monkeypatch.setattr(iptv_ops, "enrich_from_env", lambda *a, **kw: os.environ[key])
    args = argparse.Namespace(kind="all", budget=10, workers=1, refresh=False)
    assert iptv_ops._run_vod_enrich(args) == "synthetic-new"
    assert key not in os.environ
    monkeypatch.setenv(key, "synthetic-base")
    assert iptv_ops._run_vod_enrich(args) == "synthetic-new"
    assert os.environ[key] == "synthetic-base"
    monkeypatch.setenv("STREAMWORKS_SETTINGS_VERSION", "frozen")
    assert iptv_ops._run_vod_enrich(args) == "synthetic-base"


def test_pending_refresh_respects_batch_limit(tmp_path):
    cache = MetadataCache(tmp_path / "cache.db")
    for key in ("a", "b"):
        cache.store("movie", key, {"omdb_pending": True, "imdb_id": "tt" + key})
    assert len(cache.omdb_pending(1)) == 1
    assert len(cache.omdb_pending(2)) == 2


def test_segment_search_rejects_unrelated_hits():
    result = {"id": 1, "name": "Alvorada"}
    fetch = FakeFetch({"/search/tv": _search(result)})
    client = TmdbClient("t", fetch=fetch)
    assert client._by_segments("series", ("Horizonte", "Montanha"), None) is None
    assert client._search("series", "alvorada", None, None, 1) == result


def test_split_search_reuses_alternatives_for_repeated_hit():
    result = {"id": 1, "name": "Alvorada", "original_name": "Aurora"}
    fetch = FakeFetch(
        {"/search/tv": _search(result), "/tv/1/alternative_titles": {"results": []}}
    )
    client = TmdbClient("t", fetch=fetch)
    assert client._split_search("series", "alvorada horizonte aurora", None) is None
    assert sum("/alternative_titles" in url for url in fetch.calls) == 1
