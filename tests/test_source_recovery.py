"""Regressões do merge e da identificação de edições em listas mistas."""

import pytest

import iptv_pipeline as p


@pytest.mark.parametrize("blocked", ["a", "z"])
def test_filtered_duplicate_cannot_hide_valid_source(project_env, blocked):
    p.CONFIG_DIR.mkdir(exist_ok=True)
    (p.CONFIG_DIR / "filters.txt").write_text(r"\n" + blocked + r"\n" + "\n")
    for name in ("a", "z"):
        attrs = 'tvg-id="abc" tvg-logo="logo"' if name == blocked else ""
        f = p.RAW_DIR / p.today_str() / "mix" / f"{name}.m3u"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(
            f"#EXTM3U\n#EXTINF:-1 {attrs},Canal {name}\nhttps://live.example/one\n"
        )
    p.merge_playlists()
    p.normalize_playlist(scope="linear")
    entries = list(p.iter_playlist_file(p.CURRENT_DIR / "normalized.m3u"))
    assert [e.source for e in entries] == [
        name for name in ("a", "z") if name != blocked
    ]


def test_country_signals_in_numbered_ids_and_flags(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    rows = [
        ("NFL.Network.HD.us2", "NFL Network"),
        ("ESPN6", "ESPN 6 🇧🇷"),
        ("ESPN", "ESPN 🇺🇸"),
        ("ESPN.br", "ESPN 🇺🇸"),
        ("ESPN.us@Brazil", "ESPN LATAM"),
        ("ESPN.mx2", "ESPN 🇧🇷"),
        ("ESPN.us2", "ESPN Deportes"),
    ]
    p.CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    (p.CURRENT_DIR / "master.m3u").write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 tvg-id="{id_}",{title}\nhttps://tv.example/{i}\n'
            for i, (id_, title) in enumerate(rows)
        )
    )
    p.normalize_playlist(scope="linear")
    entries = list(p.iter_playlist_file(p.CURRENT_DIR / "normalized.m3u"))
    assert {e.url.rsplit("/", 1)[1]: e.attrs["tvg-country"] for e in entries} == {
        "0": "US",
        "1": "BR",
        "2": "US",
    }
