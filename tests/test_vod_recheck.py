"""AUD-29: reteste diário dos filmes procurados e a lista de mortos do Cinema."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import os
import time
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

import iptv_ops
import vod_recheck
from iptv_http import FailureKind, HttpValidationResult
from iptv_pipeline import Entry
from iptv_vod import build_vod_database
from iptv_vod_catalog import VIEW_TITLES, VOD_SNAPSHOT_CONTRACT, VodCatalog
from iptv_vod_metadata import MetadataCache, match_key

MONDAY, TUESDAY, WEDNESDAY = (date(2026, 1, day) for day in (5, 6, 7))
POPULAR = "https://a.example/movie/popular.mp4"
SPARE = "https://b.example/movie/popular.mp4"
RARE = "https://a.example/movie/raro.mp4"
EPISODES = [f"https://a.example/series/s1e{number}.mp4" for number in (1, 2)]
EPISODE_COPY = "https://b.example/series/s1e2.mp4"


def _entry(url: str, title: str, kind: str = "movie") -> Entry:
    return Entry(
        source="fonte",
        source_url="https://source.example/list.m3u",
        source_group="vod",
        source_notes="",
        url=url,
        title=title,
        attrs={"iptv-vod-kind": kind, "genre": "Drama"},
    )


class Cinema:
    """Uma geração publicada, com o reteste rodando sobre ela."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.playlists = root / "playlists"
        self.reports = root / "data" / "vod-recheck"
        self.dead = self.playlists / vod_recheck.DEAD_FILE
        self.cache = MetadataCache(root / "fichas.db")
        for title, tmdb_id, votes in (("Popular", 1, 900), ("Raro", 2, 3)):
            self.cache.store(
                "movie",
                match_key(title)[0],
                {
                    "tmdb_id": tmdb_id,
                    "imdb_id": f"tt{tmdb_id}",
                    "title": title,
                    "original_title": title,
                    "year": 2020,
                    "genres": [],
                    "vote_count": votes,
                },
            )
        self.publish("run-1")
        self.asked: list[str] = []

    def publish(self, run_id: str) -> None:
        folder = self.playlists / "vod-snapshots" / run_id
        folder.mkdir(parents=True)
        self.database = folder / "vod.db"
        build_vod_database(
            [
                _entry(POPULAR, "Popular"),
                _entry(SPARE, "Popular"),
                _entry(RARE, "Raro"),
                *(
                    _entry(url, f"Novela S01E0{number}", "series")
                    for number, url in enumerate(EPISODES, 1)
                ),
                _entry(EPISODE_COPY, "Novela S01E02", "series"),
            ],
            self.database,
            run_id=run_id,
            metadata_cache=self.cache.path,
        )
        digest = hashlib.sha256(self.database.read_bytes()).hexdigest()
        manifest = {
            "run_id": run_id,
            "contract": VOD_SNAPSHOT_CONTRACT,
            "sha256": {"vod.db": digest},
        }
        (folder / "manifest.json").write_text(json.dumps(manifest))
        pointer = self.playlists / "vod-current.json"
        pointer.write_text(json.dumps({"run_id": run_id, "snapshot": str(folder)}))
        self.run_id = run_id
        self.catalog = VodCatalog(pointer, None, self.cache.path)

    def report(self, url: str, name: str = "20260105.txt") -> Path:
        self.reports.mkdir(parents=True, exist_ok=True)
        path = self.reports / name
        path.write_text(hashlib.sha256(url.encode()).hexdigest() + "\n")
        return path

    def check(self, day: date, down: set[str], **options: Any) -> dict[str, Any]:
        def probe(targets: list[tuple[str, dict[str, str]]]) -> Mapping[str, bool]:
            self.asked = [url for url, _ in targets]
            return {url: url not in down for url in self.asked}

        return vod_recheck.recheck(
            **{
                "database": self.database,
                "metadata_db": self.cache.path,
                "run_id": self.run_id,
                "dead_path": self.dead,
                "reports_dir": self.reports,
                "probe": probe,
                "max_sources": 12,
                "titles": 1,
                "today": day,
                **options,
            }
        )

    def movies(self, view: str = VIEW_TITLES) -> dict[str, list[str]]:
        page = self.catalog.movies(view=view)
        assert page["total"] == len(page["items"])
        return {
            item["title"]: [source["url"] for source in item.get("sources", [item])]
            for item in page["items"]
        }


@pytest.fixture
def cinema(tmp_path: Path) -> Cinema:
    return Cinema(tmp_path)


def test_movie_down_on_two_days_leaves_the_cinema(cinema: Cinema) -> None:
    both = {POPULAR, SPARE}
    assert cinema.check(MONDAY, both)["hidden_titles"] == 0
    assert set(cinema.movies()) == {"Popular", "Raro"}
    # Repetir no mesmo dia não conta como segunda prova.
    assert cinema.check(MONDAY, both)["hidden_titles"] == 0

    summary = cinema.check(TUESDAY, both)

    assert (summary["dead_sources"], summary["hidden_titles"]) == (2, 1)
    assert set(cinema.movies()) == {"Raro"}
    assert set(cinema.movies(view="")) == {"Raro"}

    # Abriu de novo: volta no mesmo dia.
    assert cinema.check(WEDNESDAY, set())["failing"] == 0
    assert set(cinema.movies()) == {"Popular", "Raro"}


def test_dead_source_gives_way_to_the_live_one(cinema: Cinema) -> None:
    first, second = cinema.movies()["Popular"]
    for day in (MONDAY, TUESDAY):
        cinema.check(day, {first})

    assert cinema.movies()["Popular"] == [second]
    item = next(
        item
        for item in cinema.catalog.movies(view=VIEW_TITLES)["items"]
        if item["title"] == "Popular"
    )
    assert (item["url"], item["source_count"]) == (second, 1)


def test_favorite_with_every_source_down_still_opens(cinema: Cinema) -> None:
    item = cinema.catalog.movies(view=VIEW_TITLES)["items"][0]
    source = item["sources"][0]["id"]
    for day in (MONDAY, TUESDAY):
        cinema.check(day, {POPULAR, SPARE})

    assert {copy["url"] for copy in cinema.catalog.copies(source)} == {POPULAR, SPARE}


def test_only_the_most_voted_and_the_reported_are_tested(cinema: Cinema) -> None:
    cinema.check(MONDAY, set())
    assert set(cinema.asked) == {POPULAR, SPARE}

    cinema.report(EPISODES[0])
    old = cinema.report(RARE, "20250101.txt")
    os.utime(old, (time.time() - 8 * 86400,) * 2)
    cinema.check(MONDAY, set())
    assert set(cinema.asked) == {POPULAR, SPARE, EPISODES[0]}

    cinema.check(MONDAY, set(), titles=0)
    assert set(cinema.asked) == {EPISODES[0]}


def test_dead_episode_leaves_its_season(cinema: Cinema) -> None:
    cinema.report(EPISODES[0])
    for day in (MONDAY, TUESDAY):
        summary = cinema.check(day, {EPISODES[0]})
    assert (summary["dead_sources"], summary["hidden_titles"]) == (1, 0)

    series = cinema.catalog.series(view=VIEW_TITLES)["items"][0]["id"]
    page = cinema.catalog.episodes(series, view=VIEW_TITLES)
    assert [item["episode"] for item in page["items"]] == [2]


def test_episode_plays_the_copy_that_is_alive(cinema: Cinema) -> None:
    cinema.report(EPISODES[1])
    for day in (MONDAY, TUESDAY):
        cinema.check(day, {EPISODES[1]})

    series = cinema.catalog.series(view=VIEW_TITLES)["items"][0]["id"]
    item = cinema.catalog.episodes(series, view=VIEW_TITLES)["items"][1]
    assert [source["url"] for source in item["sources"]] == [EPISODE_COPY]
    assert (item["url"], item["source_count"]) == (EPISODE_COPY, 1)


def test_failing_item_is_tested_until_it_answers(cinema: Cinema) -> None:
    report = cinema.report(RARE)
    cinema.check(MONDAY, {RARE})
    report.unlink()

    cinema.check(TUESDAY, {RARE})

    assert RARE in cinema.asked
    assert set(cinema.movies()) == {"Popular"}


def test_skipped_host_is_not_a_failure(cinema: Cinema) -> None:
    cinema.check(MONDAY, {POPULAR, SPARE})
    summary = cinema.check(TUESDAY, set(), probe=lambda targets: {})
    assert (summary["tested"], summary["failing"]) == (0, 2)
    assert set(cinema.movies()) == {"Popular", "Raro"}


def test_network_outage_changes_nothing(
    cinema: Cinema, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vod_recheck, "MIN_SAMPLE", 2)
    cinema.check(MONDAY, {POPULAR})
    before = cinema.dead.read_bytes()

    summary = cinema.check(TUESDAY, {POPULAR, SPARE})

    assert "rede" in summary["skipped"]
    assert cinema.dead.read_bytes() == before


def test_weekly_run_gets_the_hashes_and_resets_the_list(cinema: Cinema) -> None:
    for day in (MONDAY, TUESDAY):
        cinema.check(day, {POPULAR, SPARE})
    hashes = {hashlib.sha256(url.encode()).hexdigest() for url in (POPULAR, SPARE)}
    assert vod_recheck.reported_hashes(cinema.reports) == hashes
    assert "example" not in cinema.dead.read_text()

    # A geração nova já testou esses endereços um a um.
    cinema.publish("run-2")
    assert set(cinema.movies()) == {"Popular", "Raro"}


@pytest.mark.parametrize(
    "content",
    ["{", "[]", '{"schema": "outro"}', '{"schema": "streamworks_vod_dead_v1"}'],
)
def test_broken_list_hides_nothing(cinema: Cinema, content: str) -> None:
    cinema.dead.write_text(content)
    assert set(cinema.movies()) == {"Popular", "Raro"}


def test_list_of_the_generation_with_wrong_shape_is_ignored(cinema: Cinema) -> None:
    base = {"schema": vod_recheck.SCHEMA, "run_id": "run-1", "failing": {}}
    cinema.dead.write_text(json.dumps({**base, "items": [], "titles": []}))
    assert vod_recheck.load_dead(cinema.dead, "run-1") == {}
    cinema.dead.write_text(json.dumps({**base, "items": {}, "titles": {}}))
    assert vod_recheck.load_dead(cinema.dead, "run-1") == {}
    assert vod_recheck.load_dead(cinema.dead, "") == {}


def test_popularity_survives_missing_or_strange_sheets(cinema: Cinema) -> None:
    cinema.cache.store("movie", "sem votos", {"tmdb_id": 9, "title": "Sem votos"})
    cinema.check(MONDAY, set())
    assert set(cinema.asked) == {POPULAR, SPARE}

    cinema.check(MONDAY, set(), metadata_db=cinema.root / "nada.db")
    assert cinema.asked == []


def test_unreadable_report_is_skipped(cinema: Cinema) -> None:
    cinema.report(RARE)
    (cinema.reports / "lixo.txt").write_bytes(b"\xff\xfe")
    assert len(vod_recheck.reported_hashes(cinema.reports)) == 1


def test_catalog_without_titles_is_left_alone(cinema: Cinema) -> None:
    old = cinema.root / "antigo.db"
    sqlite3.connect(old).close()
    assert "agrupamento" in cinema.check(MONDAY, set(), database=old)["skipped"]
    assert not cinema.dead.exists()


@pytest.mark.parametrize(
    "skipped", [FailureKind.SKIPPED_HOST, FailureKind.RATE_LIMITED]
)
def test_command_probes_the_published_generation(
    cinema: Cinema, monkeypatch: pytest.MonkeyPatch, skipped: FailureKind
) -> None:
    calls: list[dict[str, Any]] = []

    def batch(**options: Any) -> tuple[dict[str, HttpValidationResult], dict[str, Any]]:
        calls.append(options)
        kinds = {POPULAR: skipped, SPARE: FailureKind.NONE}
        return {
            url: HttpValidationResult(
                url=url,
                ok=kinds[url] == FailureKind.NONE,
                stages=(),
                failure=kinds[url],
            )
            for url, _, _ in options["urls"]
        }, {}

    monkeypatch.setattr(iptv_ops, "ROOT", cinema.root)
    monkeypatch.setattr(iptv_ops, "DATA_DIR", cinema.root / "data")
    monkeypatch.setattr(iptv_ops, "VOD_METADATA_CACHE", cinema.cache.path)
    monkeypatch.setattr(iptv_ops, "run_http_validation_batch", batch)
    args = iptv_ops.build_parser().parse_args(["vod-recheck", "--titles", "1"])

    summary = args.func(args)

    assert (summary["tested"], summary["failed"], summary["run_id"]) == (1, 0, "run-1")
    assert calls[0]["max_per_host"] == 8
    assert cinema.dead.is_file()


def test_command_needs_a_published_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(iptv_ops, "ROOT", tmp_path)
    with pytest.raises(RuntimeError, match="geração VOD"):
        iptv_ops._run_vod_recheck(argparse.Namespace())
