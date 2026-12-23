"""Um card por país: a ESPN do Brasil e a dos EUA não dividem fontes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import channel_index as ci
import channel_index_build as builder
import channel_reference
import control_room_server as crs

# A mesma tvg-id nas três edições, como as listas mistas publicam.
ROWS = [
    ("ESPN HD", "https://tv.test/br-1", "BR"),
    ("ESPN FHD", "https://tv.test/us-1", "US"),
    ("ESPN SD", "https://tv.test/br-2", "BR"),
    ("ESPN HD", "https://tv.test/us-2", "US"),
    ("ESPN 4K", "https://tv.test/sem-pais", ""),
]
EXPECTED = {
    "ESPN": {"https://tv.test/br-1", "https://tv.test/br-2"},
    "ESPN@US": {"https://tv.test/us-1", "https://tv.test/us-2"},
    "ESPN@ZZ": {"https://tv.test/sem-pais"},
}


def _entry(title: str, url: str, country: str, tvg_id: str) -> SimpleNamespace:
    attrs = {"tvg-id": tvg_id, "group-title": "Esportes"}
    if country:
        attrs["tvg-country"] = country
    return SimpleNamespace(title=title, url=url, source="mix", attrs=attrs, extra=[])


def _urls(groups) -> dict[str, set[str]]:
    return {g["key"]: {v["url"] for v in g["variants"]} for g in groups}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        crs,
        "_reference",
        lambda: (channel_reference.ReferenceIndex(), crs.ChannelLogoIndex.empty()),
    )


def _store(monkeypatch, tmp_path: Path, rows, tvg_id="ESPN") -> crs.ChannelStore:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    entries = [_entry(*row, tvg_id) for row in rows]
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 1.0)
    monkeypatch.setattr(
        store,
        "_load_profiles",
        lambda: [{"slug": "brasil-esportes", "include": ["espn"], "exclude": []}],
    )
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter(entries))
    return store


def _index(tmp_path: Path, rows, tvg_id="ESPN") -> ci.ChannelIndex:
    playlist = tmp_path / "normalized.m3u"
    lines = ["#EXTM3U"]
    for title, url, country in rows:
        declared = f' tvg-country="{country}"' if country else ""
        lines += [
            f'#EXTINF:-1 tvg-id="{tvg_id}"{declared} group-title="Esportes",{title}',
            url,
        ]
    playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    output = tmp_path / "channel_index.db"
    builder.build(playlist, playlist, None, tmp_path / "sem.json", output, "run")
    index = ci.load(output)
    assert index is not None
    return index


def test_index_splits_same_tvg_id_by_country(tmp_path: Path) -> None:
    index = _index(tmp_path, ROWS)
    assert {c.key: {v["url"] for v in c.variants} for c in index.cards} == EXPECTED


@pytest.mark.parametrize("category", ["", "esportes"])
def test_store_splits_same_tvg_id_by_country(monkeypatch, tmp_path, category) -> None:
    store = _store(monkeypatch, tmp_path, ROWS)
    groups = store.get_channel_groups(category=category)["groups"]
    assert _urls(groups) == EXPECTED
    # A fila de fallback do player é a lista de variantes: um país só.
    assert all(len(group["countries"]) == 1 for group in groups)


@pytest.mark.parametrize("tvg_id", ["ESPN.us", "ESPN.br"])
def test_playlist_country_beats_tvg_id_suffix(monkeypatch, tmp_path, tvg_id) -> None:
    groups = _store(monkeypatch, tmp_path, ROWS[:4], tvg_id).get_channel_groups()
    split = {key: EXPECTED[key] for key in ("ESPN", "ESPN@US")}
    assert _urls(groups["groups"]) == split
    assert set(_index(tmp_path, ROWS[:4], tvg_id).by_key) == set(split)


def test_playlist_country_beats_reference_and_name_rule(monkeypatch, tmp_path) -> None:
    resolved = channel_reference.Resolution(country="US")
    reference = SimpleNamespace(
        resolve=lambda *_args: resolved, by_id={"dazn1.us": object()}
    )
    monkeypatch.setattr(
        crs, "_reference", lambda: (reference, crs.ChannelLogoIndex.empty())
    )
    rows = [
        ("DAZN 1", "https://tv.test/b", "BR"),
        ("DAZN 1", "https://tv.test/u", "US"),
    ]
    groups = _store(monkeypatch, tmp_path, rows, "DAZN1.us").get_channel_groups()
    assert _urls(groups["groups"]) == {
        "DAZN": {"https://tv.test/b"},
        "DAZN@US": {"https://tv.test/u"},
    }


def test_unknown_keeps_plain_key_without_brazilian_card(monkeypatch, tmp_path) -> None:
    rows = [ROWS[1], ROWS[4]]
    plain = {"ESPN": EXPECTED["ESPN@ZZ"], "ESPN@US": {ROWS[1][1]}}
    store = _store(monkeypatch, tmp_path, rows)
    assert _urls(store.get_channel_groups()["groups"]) == plain
    index = _index(tmp_path, rows)
    assert set(index.by_key) == set(plain)
    # A chave "@ZZ" gravada quando havia card brasileiro ainda acha o card.
    assert store.lookup_groups(["ESPN@ZZ"])["ESPN@ZZ"]["key"] == "ESPN"
    card = index.lookup("ESPN@ZZ")
    assert card is not None and card.key == "ESPN"


def test_lookup_never_crosses_country(monkeypatch, tmp_path: Path) -> None:
    store = _store(monkeypatch, tmp_path, ROWS)
    us_id = crs._channel_id("https://tv.test/us-2")
    found = store.lookup_groups([*EXPECTED, us_id])
    assert {key: found[key]["key"] for key in EXPECTED} == {k: k for k in EXPECTED}
    assert found[us_id]["key"] == "ESPN@US"
    index = _index(tmp_path, ROWS)
    served = crs._index_lookup(index, [*EXPECTED, us_id])["groups"]
    assert {key: served[key]["key"] for key in EXPECTED} == {k: k for k in EXPECTED}
    assert served[us_id]["key"] == "ESPN@US"

    only_br = _index(tmp_path, [ROWS[0]])
    assert only_br.lookup("ESPN@US") is None
    assert only_br.lookup("ESPN@ZZ") is None
    only_us = _index(tmp_path, [ROWS[1]])
    assert only_us.lookup("ESPN") is None


def test_pages_count_each_country_card_once(monkeypatch, tmp_path: Path) -> None:
    store = _store(monkeypatch, tmp_path, ROWS)
    index = _index(tmp_path, ROWS)

    def indexed(**params: str) -> dict:
        return crs._index_channel_groups(index, params)

    for page in (
        lambda n: store.get_channel_groups(limit=1, offset=n),
        lambda n: indexed(limit="1", offset=str(n)),
    ):
        pages = [page(n) for n in range(4)]
        assert {p["total"] for p in pages} == {3}
        keys = [g["key"] for p in pages for g in p["groups"]]
        assert sorted(keys) == sorted(EXPECTED)
        assert pages[3]["groups"] == []
    for code, key in (("BR", "ESPN"), ("US", "ESPN@US"), ("__UNKNOWN__", "ESPN@ZZ")):
        for result in (store.get_channel_groups(country=code), indexed(country=code)):
            assert result["total"] == 1
            assert _urls(result["groups"]) == {key: EXPECTED[key]}


def test_shelf_and_whole_catalog_agree_on_the_unknown_key(monkeypatch, tmp_path):
    """O card brasileiro fora da prateleira ainda reserva a chave sem sufixo."""
    store = _store(monkeypatch, tmp_path, ROWS)
    monkeypatch.setattr(
        crs,
        "_profile_matches_channel",
        lambda channel, _profile: channel["url"].endswith("sem-pais"),
    )
    monkeypatch.setattr(crs, "_pin_family_shelves", lambda *_args: None)
    groups = store.get_channel_groups(category="esportes")["groups"]
    assert [group["key"] for group in groups] == ["ESPN@ZZ"]


def test_search_ignores_the_country_suffix(tmp_path: Path) -> None:
    index = _index(tmp_path, ROWS)
    assert index.query(ci.Filters(query="us")).total == 0
    assert index.query(ci.Filters(query="espn")).total == 3
