"""Comportamento do catálogo em memória usado pelos clientes do Control Room."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import control_room_server as crs


def _entry(title, url, *, source="src", group="TV", logo="", tvg_id=""):
    return SimpleNamespace(
        title=title,
        url=url,
        source=source,
        attrs={
            "group-title": group,
            "tvg-logo": logo,
            "tvg-id": tvg_id,
        },
    )


def test_channel_store_refresh_categories_groups_search_and_logos(
    monkeypatch, tmp_path: Path
) -> None:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    logo = "https://logos.test/sportv.png"
    entries = [
        _entry("SporTV HD", "https://one.test/sport", source="br", group="Esportes"),
        _entry(
            "SporTV HD",
            "https://two.test/sport",
            source="br",
            group="Esportes",
            logo=logo,
        ),
        _entry("CNN Brasil", "https://news.test/live", source="br", group="News"),
        _entry("Canal Local", "rtmp://local.test/live", source="community"),
        _entry("---", "https://garbage.test/live"),
        _entry("Arquivo", "file:///tmp/video"),
    ]
    profiles = [
        {
            "slug": "brasil-esportes",
            "include": ["sport"],
            "exclude": ["adult"],
            "max_entries": 10,
        },
        {"slug": "brasil-noticias", "include": ["news", "cnn"]},
        {"slug": "desconhecido", "include": []},
    ]
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 1.0)
    monkeypatch.setattr(store, "_load_profiles", lambda: profiles)
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter(entries))

    categories = store.get_categories()
    slugs = [item["slug"] for item in categories]
    assert "destaque" in slugs
    assert "esportes" in slugs
    assert "noticias" in slugs
    assert "todos" in slugs

    sports = store.get_channels("esportes", limit=999, offset=-5)
    assert sports["limit"] == 200 and sports["offset"] == 0
    assert sports["total"] == 1
    assert sports["channels"][0]["logo"] == logo
    assert "raw_title" not in sports["channels"][0]

    searched = store.get_channels(query="community")
    assert searched["total"] == 1
    groups = store.get_channel_groups("esportes", query="sport")
    assert groups["total"] >= 1
    assert all(not key.startswith("_") for key in groups["groups"][0])
    all_groups = store.get_channel_groups(query="cnn")
    assert all_groups["total"] == 1

    brands = store.get_category_brands("esportes")
    assert brands["category"] == "esportes" and brands["brands"]
    assert store.logo_allowed(logo) is True
    assert store.logo_allowed("file:///tmp/logo") is False
    assert store.logo_allowed("https://logos.test/missing.png") is False
    assert store.published_run_id() is None

    # Mesmo path/mtimes: refresh não relê a playlist.
    monkeypatch.setattr(
        crs,
        "parse_playlist_file",
        lambda _path: (_ for _ in ()).throw(AssertionError("refresh redundante")),
    )
    store.refresh()


def test_channel_store_missing_playlist_clears_state(
    monkeypatch, tmp_path: Path
) -> None:
    store = crs.ChannelStore()
    missing = tmp_path / "missing.m3u"
    store._channels = [{"id": "old"}]
    monkeypatch.setattr(store, "_playlist_path", lambda: missing)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 0.0)
    store.refresh()
    assert store.get_categories() == []
    assert store.get_channels()["channels"] == []
    assert store.published_catalog_snapshot() is None


def test_profile_matching_filters_source_include_and_exclude() -> None:
    channel = {"title": "Sports News", "group": "TV", "source": "good"}
    assert crs._profile_matches_channel(channel, {"sources": ["other"]}) is False
    assert crs._profile_matches_channel(channel, {"include": ["movie"]}) is False
    assert crs._profile_matches_channel(channel, {"exclude": ["sports"]}) is False
    assert crs._profile_matches_channel(channel, {"include": ["news"]}) is True
