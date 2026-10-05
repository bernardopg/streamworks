"""Headers devem atravessar parser, normalização e catálogo sem virar URL."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from iptv_pipeline import (
    entry_playback_headers,
    iter_playlist_file,
    parse_playlist_file,
)
from iptv_playback_headers import (
    playback_headers,
    sanitize_playback_headers,
    split_playback_url,
)
from iptv_vod import build_vod_database
from iptv_vod_catalog import VodCatalog


@pytest.mark.parametrize("parser", [iter_playlist_file, parse_playlist_file])
def test_pipe_headers_survive_catalog_and_all_item_types(
    tmp_path: Path, parser
) -> None:
    playlist = tmp_path / "sources.m3u"
    playlist.write_text(
        '#EXTM3U\n#EXTINF:-1 group-title="Filmes",Filme\n'
        "https://cdn.test/movie/a.mp4|User-Agent=Custom&Referer=https%3A%2F%2Fsite.test%2F&Cookie=sid%3Dtest&Host=evil\n"
        '#EXTINF:-1 group-title="Series",Show S01E01\n'
        "#KODIPROP:inputstream.adaptive.stream_headers=Origin=https%3A%2F%2Fsite.test\n"
        "https://cdn.test/series/a.mp4\n"
        '#EXTINF:-1 iptv-vod-kind="recording",Programa\n'
        "#EXTVLCOPT:http-user-agent=Recorder\n"
        "https://cdn.test/files/a.mp4\n"
    )
    entries = list(parser(playlist))
    expected = {
        "User-Agent": "Custom",
        "Referer": "https://site.test/",
        "Cookie": "sid=test",
    }
    assert entries[0].url == "https://cdn.test/movie/a.mp4"
    assert entry_playback_headers(entries[0]) == expected
    db = tmp_path / "vod.db"
    build_vod_database(entries, db)
    catalog = VodCatalog(tmp_path / "absent.json", db)
    assert catalog.movies()["items"][0]["headers"] == expected
    series = catalog.series()["items"][0]
    assert catalog.episodes(series["id"])["items"][0]["headers"] == {
        "Origin": "https://site.test"
    }
    assert catalog.recordings()["items"][0]["headers"] == {"User-Agent": "Recorder"}
    # Gerações legadas continuam legíveis e devolvem contexto vazio.
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("ALTER TABLE items DROP COLUMN headers")
    assert catalog.movies()["items"][0]["headers"] == {}
    assert catalog.episodes(series["id"])["items"][0]["headers"] == {}


def test_header_allowlist_rejects_controls_and_malformed_catalog_json() -> None:
    assert (
        sanitize_playback_headers(
            {"Host": "evil", "Authorization": "token", "Origin": 12}
        )
        == {}
    )
    for value in ["", "x" * 2049, "x\r\nInjected: yes", "x\x00", "x\x7f"]:
        assert sanitize_playback_headers({"Cookie": value}) == {}
    assert playback_headers(
        [
            "#comment",
            "#EXTVLCOPT:unknown=x",
            "#EXTVLCOPT:http-referer=https://site.test",
        ]
    ) == {"Referer": "https://site.test"}
    assert split_playback_url("https://cdn.test/a|literal") == (
        "https://cdn.test/a|literal",
        [],
    )
    assert split_playback_url("https://cdn.test/a|Host=evil") == (
        "https://cdn.test/a",
        [],
    )
    for raw in [
        "{",
        "null",
        json.dumps({"Cookie": "x\r\ninject", "Referer": "https://safe.test"}),
    ]:
        item = VodCatalog._with_headers({"id": "a", "headers": raw})
        assert item["headers"] == (
            {"Referer": "https://safe.test"} if raw.startswith('{"') else {}
        )
    assert VodCatalog._with_headers({"id": "a", "headers": None})["headers"] == {}
