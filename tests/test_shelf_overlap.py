"""CAT-12: "América Latina" e "Canais Oficiais" são prateleiras diferentes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import control_room_server as crs

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT / "config/profiles.json"
ANDROID = ROOT / "apps/android/app/src/main/assets/profiles.json"
#: Exigem ``regions``, que o Categorizer do Android não aplica.
HUB_ONLY_SOURCES = {
    "disc-iptv-nexus-repo-001",
    "disc-iptv-nexus-repo-002",
    "global-iptv-nexus-online",
}


def _shelf_profiles(path: Path) -> dict[str, dict]:
    return {
        profile["slug"]: profile
        for profile in json.loads(path.read_text(encoding="utf-8"))
        if crs._CATEGORY_MAP.get(profile["slug"]) in ("oficiais", "latam")
    }


@pytest.mark.parametrize("path", [HUB, ANDROID], ids=["hub", "android"])
def test_shelves_share_no_channel(tmp_path, monkeypatch, path) -> None:
    """Catálogo sintético: três canais em cada fonte que as duas prateleiras citam."""
    sources = sorted({s for p in _shelf_profiles(path).values() for s in p["sources"]})
    lines = ["#EXTM3U"]
    for source in sources:
        for number in range(3):
            lines += [
                # "Globo" satisfaz o include de brasil-abertos.
                f'#EXTINF:-1 iptv-source="{source}",Globo {source} canal {number}x',
                f"https://{source}.example/{number}.m3u8",
            ]
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(crs, "PROFILES_PATH", path)
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    store.refresh()

    official = {ch["source"] for ch in store._by_category["oficiais"]}
    latam = {ch["source"] for ch in store._by_category["latam"]}
    assert {"iptv-org-br", "br-pluto", "br-samsung", "br-m3u-cl"} <= official
    assert {"iptv-org-ar", "iptv-org-mx", "iptv-org-co", "iptv-org-uy"} <= latam
    shared = {ch["id"] for ch in store._by_category["oficiais"]} & {
        ch["id"] for ch in store._by_category["latam"]
    }
    assert shared == set()


def test_hub_and_android_agree_on_both_shelves() -> None:
    hub, android = _shelf_profiles(HUB), _shelf_profiles(ANDROID)
    assert hub.keys() == android.keys()
    for slug, profile in hub.items():
        common = [s for s in profile["sources"] if s not in HUB_ONLY_SOURCES]
        assert android[slug]["sources"] == common, slug
        for field in ("include", "exclude", "max_entries"):
            assert android[slug].get(field) == profile.get(field), (slug, field)
