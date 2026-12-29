"""AUD-25: orçamento por tipo, fila por valor e retry do OMDb sem o TMDB.

O orçamento de 3.000 consultas era um só, e os filmes o consumiam inteiro
(0 consultas de série no run de 2026-12-07). A fila era (sem ano, ordem
alfabética), e a ficha com nota do OMDb pendente refazia a busca TMDB inteira
no dia seguinte. Catálogo e respostas sintéticos.
"""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import Any
from urllib.error import HTTPError

import iptv_vod_metadata as meta
from iptv_vod_metadata import MetadataCache, TmdbClient, enrich_catalog, refresh_omdb


def _catalog(
    path: Path, movies: dict[str, int], series: dict[str, int] | None = None
) -> Path:
    """``vod.db`` mínimo: título do filme -> cópias; série -> episódios."""
    database = path / "vod.db"
    with contextlib.closing(sqlite3.connect(database)) as conn, conn:
        conn.execute(
            "CREATE TABLE items (id TEXT PRIMARY KEY, kind TEXT, title TEXT, "
            "series_id TEXT NOT NULL DEFAULT '')"
        )
        conn.execute("CREATE TABLE series (id TEXT PRIMARY KEY, title TEXT)")
        n = 0
        for title, copies in movies.items():
            for _ in range(copies):
                n += 1
                conn.execute(
                    "INSERT INTO items VALUES (?, 'movie', ?, '')", (f"m{n}", title)
                )
        for index, (title, episodes) in enumerate((series or {}).items()):
            conn.execute("INSERT INTO series VALUES (?, ?)", (f"s{index}", title))
            for _ in range(episodes):
                n += 1
                conn.execute(
                    "INSERT INTO items VALUES (?, 'episode', ?, ?)",
                    (f"e{n}", f"{title} ep", f"s{index}"),
                )
    return database


class CountingClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def lookup(self, kind: str, key: str, year: int | None) -> dict[str, Any] | None:
        self.calls.append((kind, key))
        return {"title": key}


def test_series_get_their_own_budget(tmp_path: Path) -> None:
    movies = {f"Filme {i:04d}": 1 for i in range(500)}
    series = {f"Detetives {i:03d}": 2 for i in range(50)}
    database = _catalog(tmp_path, movies, series)
    client = CountingClient()

    enrich_catalog(
        database,
        MetadataCache(tmp_path / "meta.db"),
        client,  # type: ignore[arg-type]
        budgets={"movie": 300, "series": 30},
        workers=4,
        log=lambda _m: None,
    )

    kinds = [kind for kind, _key in client.calls]
    assert kinds.count("movie") == 300
    # Antes o orçamento era um só: os filmes o gastavam inteiro, com 0 séries.
    assert kinds.count("series") == 30


def test_single_budget_now_applies_to_each_kind(tmp_path: Path) -> None:
    database = _catalog(tmp_path, {"Filme A": 1, "Filme B": 1}, {"Os Detetives": 1})
    client = CountingClient()

    enrich_catalog(
        database,
        MetadataCache(tmp_path / "meta.db"),
        client,  # type: ignore[arg-type]
        budget=1,
        workers=1,
        log=lambda _m: None,
    )

    assert sorted(kind for kind, _ in client.calls) == ["movie", "series"]


def test_queue_prioritizes_titles_with_more_items(tmp_path: Path) -> None:
    database = _catalog(
        tmp_path,
        {"Aaa Pouco Visto 2020": 1, "Zzz Campeao": 40, "Mmm Medio 2019": 5},
    )
    client = CountingClient()

    enrich_catalog(
        database,
        MetadataCache(tmp_path / "meta.db"),
        client,  # type: ignore[arg-type]
        kinds=("movie",),
        budget=1,
        workers=1,
        log=lambda _m: None,
    )

    # Sem ano e por último na ordem alfabética, mas com 40 cópias: vem primeiro.
    assert client.calls == [("movie", "zzz campeao")]


def test_omdb_retry_never_calls_tmdb(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store(
        "movie", "a", {"title": "A", "imdb_id": "tt0000001", "omdb_pending": True}
    )
    cache.store("movie", "b", {"title": "B", "imdb_id": "", "omdb_pending": True})
    cache.store("series", "c", {"title": "C", "imdb_id": "tt0000003"})
    urls: list[str] = []

    def fetch(url: str, _headers: dict[str, str]) -> Any:
        urls.append(url)
        return {
            "imdbRating": "7.5",
            "Metascore": "61",
            "Ratings": [{"Source": "Rotten Tomatoes", "Value": "88%"}],
        }

    client = TmdbClient("", omdb_key="chave", fetch=fetch)
    summary = refresh_omdb(cache, client, limit=10, log=lambda _m: None)

    assert summary == {"pending": 1, "updated": 1, "still_pending": 0}
    assert urls and all(url.startswith(meta.OMDB_API) for url in urls)
    sheet = meta.lookup_cached(cache.path, "movie", ["a"])["a"]
    assert sheet["imdb_rating"] == 7.5
    assert sheet["rt"] == "88%"
    assert "omdb_pending" not in sheet


def test_omdb_retry_stops_when_quota_runs_out(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    for key in ("a", "b", "c"):
        cache.store(
            "movie", key, {"title": key, "imdb_id": "tt0000001", "omdb_pending": True}
        )
    calls = 0

    def fetch(url: str, _headers: dict[str, str]) -> Any:
        nonlocal calls
        calls += 1
        raise HTTPError(url, 401, "cota", {}, None)  # type: ignore[arg-type]

    client = TmdbClient("", omdb_key="chave", fetch=fetch)
    summary = refresh_omdb(cache, client, limit=10, log=lambda _m: None)

    assert calls == 1
    assert summary == {"pending": 3, "updated": 0, "still_pending": 3}


def test_omdb_retry_without_key_or_limit_does_nothing(
    tmp_path: Path, monkeypatch
) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    assert refresh_omdb(cache, TmdbClient(""), limit=10) == {
        "pending": 0,
        "updated": 0,
        "still_pending": 0,
    }
    monkeypatch.delenv("OMDB_API_KEY", raising=False)
    assert meta.omdb_refresh_from_env(tmp_path / "meta.db") is None
    monkeypatch.setenv("OMDB_API_KEY", "chave")
    assert meta.omdb_refresh_from_env(tmp_path / "meta.db", limit=0)["pending"] == 0


def test_env_budgets(monkeypatch) -> None:
    monkeypatch.setenv("IPTV_VOD_ENRICH_BUDGET_MOVIE", "2000")
    monkeypatch.setenv("IPTV_VOD_ENRICH_BUDGET_SERIES", "x")
    assert meta._env_budgets() == {"movie": 2000}
