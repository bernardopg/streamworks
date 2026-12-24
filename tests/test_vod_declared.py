"""Regressão da identificação de VOD declarado em playlists M3U."""

import pytest

from iptv_pipeline import Entry, partition_normalized_media
from iptv_vod import VodClassification, classify_vod, extract_vod_metadata


def _entry(**attrs: str) -> Entry:
    return Entry(
        source="fixture",
        source_url="https://example.test/list.m3u",
        source_group="catalog",
        source_notes="",
        url="https://cdn.example.test/title.txt",
        title="Título",
        attrs={"group-title": "Filmes", **attrs},
    )


@pytest.mark.parametrize(
    ("tag", "kind", "metadata"),
    [
        (" Movie ", "movie", "movie"),
        ("SÉRIES", "series", "episode"),
        ("episode", "series", "episode"),
    ],
)
def test_tvg_type_routes_explicit_media(monkeypatch, tag, kind, metadata):
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    entry = _entry(**{"tvg-type": tag})
    assert classify_vod(entry) == VodClassification(kind, "declared")
    linear, vod, stats = partition_normalized_media([entry])
    assert linear == []
    assert vod == [entry]
    assert stats["by_kind"] == {kind: 1}
    assert entry.attrs["iptv-group-raw"] == "Filmes"
    assert extract_vod_metadata(entry).kind == metadata


@pytest.mark.parametrize(
    "attrs",
    [
        {"tvg-type": "movie", "type": "live"},
        {"tvg-type": "live", "type": "movie"},
        {"tvg-type": "series", "media-type": "movie"},
        {"tvg-type": "radio", "vod-type": "episodes"},
        {"tvg-type": "unrecognized"},
    ],
)
def test_conflicting_or_unknown_tags_do_not_remove_live(monkeypatch, attrs):
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    entry = _entry(**attrs)
    assert classify_vod(entry) is None
    assert partition_normalized_media([entry])[:2] == ([entry], [])


def test_migrate_vod_before_removing_from_linear(monkeypatch):
    entry = _entry(**{"tvg-type": "movie"})
    monkeypatch.delenv("IPTV_TVG_TYPE_VOD", raising=False)
    monkeypatch.setenv("IPTV_DAILY_VOD", "0")
    assert classify_vod(entry) is None
    assert classify_vod(_entry(**{"type": "movie"})) == VodClassification(
        "movie", "declared"
    )
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    assert classify_vod(entry) == VodClassification("movie", "declared")
    monkeypatch.delenv("IPTV_TVG_TYPE_VOD")
    monkeypatch.delenv("IPTV_DAILY_VOD")
    assert classify_vod(entry) is None


def test_declared_movie_preserves_other_linear_entries(monkeypatch):
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    movie = _entry(**{"tvg-type": "film", "media-type": "movie"})
    live = _entry(**{"tvg-type": "live"})
    live.url = "https://cdn.example.test/linear.m3u8"
    streams, vod, _ = partition_normalized_media([movie, live])
    assert streams == [live]
    assert vod == [movie]
    assert "iptv-vod-kind" not in live.attrs
    assert movie.attrs["iptv-vod-kind"] == "movie"


@pytest.mark.parametrize(
    ("title", "season", "episode", "series"),
    [
        (
            "Anime (Dublado) - T01E152 - Episódio 152 (Opção 1)",
            1,
            152,
            "Anime (Dublado)",
        ),
        ("Anime (Legendado) - T02E05 - Episódio 05", 2, 5, "Anime (Legendado)"),
        ("Anime S03E07", 3, 7, "Anime"),
    ],
)
def test_episode_declared_as_movie_is_a_series(
    monkeypatch, title, season, episode, series
):
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    entry = _entry(**{"tvg-type": "movie"})
    entry.title = title
    assert classify_vod(entry) == VodClassification("series", "declared")
    metadata = extract_vod_metadata(entry)
    assert (metadata.kind, metadata.season, metadata.episode) == (
        "episode",
        season,
        episode,
    )
    assert metadata.series_title == series


@pytest.mark.parametrize("title", ["T2 Trainspotting", "Episódio 13", "Final 2x1"])
def test_movie_title_without_episode_code_stays_a_movie(monkeypatch, title):
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    entry = _entry(**{"tvg-type": "movie"})
    entry.title = title
    assert classify_vod(entry) == VodClassification("movie", "declared")


@pytest.mark.parametrize("title", ["4x4 (Dublado)", "10x10 - O Cativeiro"])
def test_movie_named_after_a_score_is_not_an_episode(title):
    entry = _entry(**{"iptv-vod-kind": "movie"})
    entry.title = title
    metadata = extract_vod_metadata(entry)
    assert (metadata.kind, metadata.title, metadata.series_title) == (
        "movie",
        title,
        "",
    )


def test_series_named_after_a_score_keeps_its_name():
    entry = _entry(**{"iptv-vod-kind": "series", "iptv-group-raw": "Series | Canal"})
    entry.title = "4x4 Sob Medida S02E03"
    metadata = extract_vod_metadata(entry)
    assert (metadata.series_title, metadata.season, metadata.episode) == (
        "4x4 Sob Medida",
        2,
        3,
    )
    # Sem nome nenhum, o número segue como episódio da estante.
    entry.title = "1x05"
    metadata = extract_vod_metadata(entry)
    assert (metadata.series_title, metadata.season, metadata.episode) == (
        "Series | Canal",
        1,
        5,
    )
