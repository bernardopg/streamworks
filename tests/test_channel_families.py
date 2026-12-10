"""Registro de famílias e as regras de prateleira que dependem dele."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import channel_families as cf
import control_room_server as crs

ROOT = Path(__file__).resolve().parents[1]
ANDROID_COPY = ROOT / "apps/android/app/src/main/resources/channel_families.json"


def test_android_copy_is_identical_to_the_registry() -> None:
    """O Categorizer do Android lê a mesma cópia; divergir muda as prateleiras."""
    assert ANDROID_COPY.read_bytes() == cf.REGISTRY_PATH.read_bytes()


@pytest.mark.parametrize(
    ("title", "family", "brand"),
    [
        ("PREMIERE 4 FHD", "premiere", "PREMIERE"),
        ("Premiere Clubes HD", "premiere", "PREMIERE"),
        ("Canais | PREMIERE 6 ALT", "premiere", "PREMIERE"),
        ("SporTV 3 🇧🇷 (Op. 3)", "sportv", "SPORTV"),
        ("ESPN Premium 🇦🇷 (Op. 8)", "espn", "ESPN"),
        ("ESPN Extra [FHD]", "espn", "ESPN"),
        ("ESPNU (720p)", "espn", "ESPN"),
        ("ESPN 3 FHD*", "espn", "ESPN"),
        ("Sport TV 2", "sporttv-pt", "SPORT TV"),
        ("Canal OFF", "canaloff", "CANAL OFF"),
        ("GE Fast", "getv", "GE"),
        ("TNT Sports Premium", "tntsports", "TNT SPORTS"),
        ("TNT Sports Premiun", "tntsports", "TNT SPORTS"),
        ("Golden Premiere 2 HD", "", "GOLDEN PREMIERE"),
        ("Universal Premiere HD", "", "UNIVERSAL PREMIERE"),
        ("Paris Premiere (720p)", "", "PARIS PREMIERE"),
        ("Premiere", "", "PREMIERE"),
        ("SPORT TV Türkmenistan", "", "SPORT TV TURKMENISTAN"),
    ],
)
def test_family_and_brand(title: str, family: str, brand: str) -> None:
    clean = crs._clean_title(title)
    found = cf.family_for_key(crs._channel_group_key(clean))
    assert (found.id if found else "") == family
    assert crs._channel_brand(clean) == brand


def test_brand_drops_flags_and_stray_punctuation_outside_families() -> None:
    assert crs._channel_brand("AMC 🇦🇷") == "AMC"
    assert crs._channel_brand("☆ AX MEN 🇺🇸") == "AX MEN"
    assert crs._channel_brand("24/7 | Friends") == "24/7 FRIENDS"


@pytest.mark.parametrize(
    ("title", "group", "group_raw", "radio"),
    [
        ("ESPN 690 Jacksonville", "Esportes", "Radio · United States", True),
        ("KLAS ESPN Sports FM 89", "Esportes", "", True),
        ("Rádio Bandeirantes", "Notícias", "", True),
        ("Jovem Pan 100.9 FM", "", "", True),
        ("WMVP 1000 AM - ESPN Chicago, IL", "", "", True),
        ("ESPN Radio", "", "", True),
        ("ESPN 2 HD", "Esportes", "CANAIS: ESPN", False),
        ("TV Rádio Clube", "Abertos", "", False),
        # Diretório de rádio: grupo colado com sublinhado e bitrate no título.
        ("Thiossane", "", "AFRICA_Radio", True),
        ("AHISKA FM", "", "*TÜRK_RADYOLAR", True),
        ("Adler Mannheim - 128 kbit/s", "Esportes", "WR SPORT", True),
        ("Discovery", "", "Radioatividade", False),
    ],
)
def test_radio_detection(title: str, group: str, group_raw: str, radio: bool) -> None:
    assert cf.is_radio(title, group, group_raw) is radio


def test_keyword_is_word_start_and_family_owned() -> None:
    # Começo de palavra: "sport" não casa no meio de "eSPORTes".
    assert cf.keyword_matches("sport", "fox sports 2")
    assert not cf.keyword_matches("sport", "esportes")
    assert cf.keyword_matches("esporte", "esportes")
    # Até duas letras exige palavra inteira: "rt" não casa "sports" nem "rtp".
    assert cf.keyword_matches("rt", "rt documentary")
    assert not cf.keyword_matches("rt", "rtp 1")
    # Palavra de família só vale para a família.
    assert cf.keyword_matches("premiere", "premiere 4", "premiere")
    assert not cf.keyword_matches("premiere", "golden premiere", "")
    assert not cf.keyword_matches("espn", "espn radio", "")


def test_registry_rejects_a_keyword_with_two_owners() -> None:
    doc = {
        "families": [
            {"id": "a", "brand": "A", "keys": ["A"], "keywords": ["x"]},
            {"id": "b", "brand": "B", "keys": ["B"], "keywords": ["x"]},
        ]
    }
    with pytest.raises(ValueError, match="duas famílias"):
        cf._compile_registry(doc)


def test_registry_file_is_valid_and_keys_compile() -> None:
    doc = json.loads(cf.REGISTRY_PATH.read_text(encoding="utf-8"))
    reg = cf._compile_registry(doc)
    assert [family.id for family in reg.families][:3] == ["premiere", "sportv", "espn"]
    assert all(family.shelf == "esportes" for family in reg.families)
    assert "esportes" in reg.radio_blocked_shelves


def test_family_sports_tag_without_the_word_in_the_title() -> None:
    assert "Futebol" in crs._sport_tags("Premiere 4", "", "PREMIERE4")
    # "Premiere" sozinho (canal russo de filmes) não ganha Futebol.
    assert "Futebol" not in crs._sport_tags("Premiere", "Viju", "PREMIERE")
    assert crs._sport_tags("Combate", "", "COMBATE") == ("Lutas",)


def _entry(title, url, *, source="src", group="TV", group_raw="", country=""):
    attrs = {"group-title": group, "tvg-logo": "", "tvg-id": ""}
    if group_raw:
        attrs["iptv-group-raw"] = group_raw
    if country:
        attrs["tvg-country"] = country
    return SimpleNamespace(title=title, extra=[], url=url, source=source, attrs=attrs)


def _store(monkeypatch, tmp_path: Path, entries, profiles):
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 1.0)
    monkeypatch.setattr(store, "_load_profiles", lambda: profiles)
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter(entries))
    store.refresh()
    return store


def _shelf_keys(store, shelf: str) -> set[str]:
    return {g["key"] for g in store.get_channel_groups(shelf, limit=999)["groups"]}


def test_family_is_pinned_to_its_shelf_beyond_the_cap(monkeypatch, tmp_path) -> None:
    """Teto cheio de canais estrangeiros não tira Premiere nem SporTV de Esportes.

    No snapshot f8495fdb a prateleira tinha 600/600 cards e SporTV, SporTV 2 e
    Premiere 2 a 8 ficavam de fora.
    """
    entries = [
        _entry("Cornhole TV", "https://fast.test/1", group="Sports", country="US"),
        _entry("Strongman", "https://fast.test/2", group="Sports", country="US"),
        _entry("PREMIERE 4 FHD", "https://br.test/p4", source="br-x", group="Esportes"),
        _entry("SporTV 2 HD", "https://br.test/s2", source="br-x", group="Esportes"),
    ]
    profiles = [{"slug": "brasil-esportes", "include": ["sport"], "max_entries": 1}]
    store = _store(monkeypatch, tmp_path, entries, profiles)
    keys = _shelf_keys(store, "esportes")
    assert {"PREMIERE4", "SPORTV2"} <= keys
    groups = store.get_channel_groups("esportes", limit=999)["groups"]
    premiere = next(g for g in groups if g["key"] == "PREMIERE4")
    assert premiere["brand"] == "PREMIERE"
    assert "Futebol" in premiere["sports"]


def test_brazilian_edition_takes_the_capped_slot_first(monkeypatch, tmp_path) -> None:
    entries = [
        _entry("Cornhole Sports", "https://fast.test/1", country="US"),
        _entry("Canal Rural Sports", "https://br.test/rural", country="BR"),
    ]
    profiles = [{"slug": "brasil-esportes", "include": ["sports"], "max_entries": 1}]
    profiles[0]["sources"] = ["ninguem"]
    store = _store(monkeypatch, tmp_path, entries, profiles)
    assert _shelf_keys(store, "esportes") == {"CANALRURALSPORTS"}


def test_homonyms_and_radios_stay_out_of_sports(monkeypatch, tmp_path) -> None:
    entries = [
        _entry("Golden Premiere HD", "https://x.test/1", group="Filmes"),
        _entry("Universal Premiere HD", "https://x.test/2", group="Filmes"),
        _entry("Premiere", "https://x.test/3", group="Filmes", group_raw="Viju"),
        _entry(
            "ESPN 690 Jacksonville",
            "https://x.test/4",
            group="Esportes",
            group_raw="Radio · United States",
        ),
        _entry("PREMIERE 2 FHD", "https://x.test/5", group="Esportes"),
    ]
    profiles = [
        {
            "slug": "brasil-esportes",
            "include": ["esporte", "premiere", "espn"],
            "max_entries": 500,
        }
    ]
    store = _store(monkeypatch, tmp_path, entries, profiles)
    assert _shelf_keys(store, "esportes") == {"PREMIERE2"}


def test_family_leaves_a_wrong_thematic_shelf(monkeypatch, tmp_path) -> None:
    """Curadoria por fonte que punha o Premiere em Filmes perde para o registro."""
    entries = [
        _entry("Premiere 3 HD", "https://br.test/p3", source="cine", group="Filmes"),
        _entry("Telecine Action", "https://br.test/tc", source="cine", group="Filmes"),
    ]
    profiles = [
        {"slug": "brasil-filmes-series", "sources": ["cine"], "max_entries": 50},
    ]
    store = _store(monkeypatch, tmp_path, entries, profiles)
    assert _shelf_keys(store, "filmes-series") == {"TELECINEACTION"}
    assert _shelf_keys(store, "esportes") == {"PREMIERE3"}


def test_brazilian_family_without_country_is_the_br_edition() -> None:
    """Premiere 5 a 8 vinham sem país e o filtro Brasil não os achava."""
    channels = [
        {"id": "1", "title": "PREMIERE 5 FHD", "url": "u1", "catalog": {}},
        {"id": "2", "title": "AR: PREMIERE 5", "url": "u2", "catalog": {}},
        {"id": "3", "title": "ESPN 2", "url": "u3", "catalog": {}},
    ]
    groups = {g["key"]: g for g in crs._build_channel_groups(channels)}
    assert groups["PREMIERE5"]["countries"] == ["BR", "AR"]
    # ESPN existe em vários países: sem país continua sem país.
    assert groups["ESPN2"]["countries"] == [""]


def test_off_and_canal_off_are_one_card_named_canal_off() -> None:
    channels = [
        {"id": "1", "title": "OFF", "url": "u1", "catalog": {}},
        {"id": "2", "title": "Canal OFF HD", "url": "u2", "catalog": {}},
    ]
    (group,) = crs._build_channel_groups(channels)
    assert (group["key"], group["display_name"]) == ("CANALOFF", "Canal OFF")
