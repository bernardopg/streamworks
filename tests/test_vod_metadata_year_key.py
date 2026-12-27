"""AUD-26: homônimos de anos distantes não dividem a ficha do TMDB.

``match_key`` tira o ano, e "Ben-Hur" de 1959 e de 2016 recebiam a mesma
ficha. A chave do cache passa a ser ``título|ano``; a linha antiga, só com o
título, continua valendo quando o ano cabe na tolerância da busca. Catálogo e
respostas sintéticos.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from iptv_vod_metadata import (
    _IMDB_LOOKUP,
    MetadataCache,
    enrich_catalog,
    keys_for_imdb,
    lookup_cached,
    meta_key,
    sheet_fits,
)


def _catalog(path: Path, titles: list[str]) -> Path:
    database = path / "vod.db"
    with contextlib.closing(sqlite3.connect(database)) as conn, conn:
        conn.execute(
            "CREATE TABLE items (id TEXT PRIMARY KEY, kind TEXT, title TEXT, "
            "series_id TEXT NOT NULL DEFAULT '')"
        )
        conn.execute("CREATE TABLE series (id TEXT PRIMARY KEY, title TEXT)")
        for index, title in enumerate(titles):
            conn.execute(
                "INSERT INTO items VALUES (?, 'movie', ?, '')", (f"m{index}", title)
            )
    return database


class YearClient:
    """Devolve a ficha do ano pedido; registra cada consulta."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, int | None]] = []

    def lookup(self, kind: str, key: str, year: int | None) -> dict[str, Any] | None:
        self.calls.append((key, year))
        return {"title": key, "year": year, "tmdb_id": year or 0}


def _store_plain(cache: MetadataCache, key: str, year: int) -> None:
    """Linha no formato antigo: chave só do título."""
    cache.store("movie", key, {"title": key, "year": year, "imdb_id": "tt0052618"})


def test_meta_key_and_year_tolerance() -> None:
    assert meta_key("ben hur", 2016) == "ben hur|2016"
    assert meta_key("ben hur", None) == "ben hur"
    assert sheet_fits(None, 1959)
    assert sheet_fits(2016, None)
    assert sheet_fits(2019, 2021)
    assert not sheet_fits(2016, 1959)


def test_homonyms_get_one_lookup_each(tmp_path: Path) -> None:
    vod_db = _catalog(
        tmp_path, ["Ben-Hur (1959)", "Ben-Hur (2016)", "Ben-Hur (2016) HD"]
    )
    cache = MetadataCache(tmp_path / "meta.db")
    client = YearClient()

    enrich_catalog(vod_db, cache, client, workers=1, log=lambda _m: None)  # type: ignore[arg-type]

    assert sorted(client.calls) == [("ben hur", 1959), ("ben hur", 2016)]
    sheets = lookup_cached(cache.path, "movie", [("ben hur", 1959), ("ben hur", 2016)])
    assert sheets[("ben hur", 1959)]["year"] == 1959
    assert sheets[("ben hur", 2016)]["year"] == 2016


def test_old_sheet_is_not_served_to_a_distant_homonym(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    _store_plain(cache, "ben hur", 1959)

    sheets = lookup_cached(cache.path, "movie", [("ben hur", 1959), ("ben hur", 2016)])

    assert sheets[("ben hur", 1959)]["year"] == 1959
    assert ("ben hur", 2016) not in sheets


def test_old_sheet_still_counts_for_compatible_year_without_new_lookup(
    tmp_path: Path,
) -> None:
    # Migração sem perda: a ficha antiga serve o ano compatível e não gasta cota;
    # só o homônimo distante vai para a fila.
    vod_db = _catalog(tmp_path, ["Ben-Hur (1960)", "Ben-Hur (2016)", "Duna"])
    cache = MetadataCache(tmp_path / "meta.db")
    _store_plain(cache, "ben hur", 1959)
    client = YearClient()

    summary = enrich_catalog(vod_db, cache, client, workers=1, log=lambda _m: None)  # type: ignore[arg-type]

    assert sorted(client.calls, key=str) == [("ben hur", 2016), ("duna", None)]
    assert summary["skipped"] == 1
    sheets = lookup_cached(cache.path, "movie", [("ben hur", 1960), ("duna", None)])
    assert sheets[("ben hur", 1960)]["year"] == 1959
    assert sheets[("duna", None)]["title"] == "duna"


def test_old_miss_is_not_retried_before_ttl(tmp_path: Path) -> None:
    vod_db = _catalog(tmp_path, ["Filme Raro (2001)"])
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store("movie", "filme raro", None)
    client = YearClient()

    enrich_catalog(vod_db, cache, client, workers=1, log=lambda _m: None)  # type: ignore[arg-type]

    assert client.calls == []


def test_plain_string_refs_keep_working(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    _store_plain(cache, "ben hur", 1959)

    assert lookup_cached(cache.path, "movie", ["ben hur", ""]) == {
        "ben hur": {"title": "ben hur", "year": 1959, "imdb_id": "tt0052618"}
    }


def test_imdb_bridge_returns_title_key_without_year_suffix(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    cache.store(
        "movie",
        "ben hur|2016",
        {"title": "Ben-Hur", "year": 2016, "imdb_id": "tt2638144"},
    )

    assert keys_for_imdb(cache.path, "movie", "tt2638144") == {"ben hur": 2016}


def test_imdb_bridge_uses_the_index(tmp_path: Path) -> None:
    """Regressão da AUD-32: a ponte varria o JSON inteiro com ``LIKE``."""
    cache = MetadataCache(tmp_path / "meta.db")
    _store_plain(cache, "ben hur", 1959)
    cache.store("movie", "nada", None)

    with contextlib.closing(sqlite3.connect(cache.path)) as conn:
        plan = conn.execute(
            f"EXPLAIN QUERY PLAN {_IMDB_LOOKUP}", ("movie", "tt0052618")
        ).fetchall()
    details = " ".join(str(row[3]) for row in plan)

    assert "meta_imdb" in details
    assert "SCAN" not in details


def test_imdb_bridge_reads_a_copy_without_the_index(tmp_path: Path) -> None:
    """Cópia publicada antes do índice continua servindo a ponte."""
    cache = MetadataCache(tmp_path / "meta.db")
    _store_plain(cache, "ben hur", 1959)
    with contextlib.closing(sqlite3.connect(cache.path)) as conn, conn:
        conn.execute("DROP INDEX meta_imdb")

    assert keys_for_imdb(cache.path, "movie", "tt0052618") == {"ben hur": 1959}


def test_fresh_status_reports_sheet_year_only_for_found(tmp_path: Path) -> None:
    cache = MetadataCache(tmp_path / "meta.db")
    _store_plain(cache, "ben hur", 1959)
    cache.store("movie", "nada", None)
    with contextlib.closing(sqlite3.connect(cache.path)) as conn, conn:
        conn.execute(
            "INSERT INTO meta VALUES ('movie','velho','found',?,?)",
            (json.dumps({"year": 1990}), time.time() - 400 * 86400),
        )

    assert cache.fresh_status("movie") == {
        "ben hur": ("found", 1959),
        "nada": ("miss", None),
    }
