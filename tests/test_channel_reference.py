"""Catálogo de referência de canais (src/channel_reference.py) e o uso no Hub."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

import channel_reference as ref
import control_room_server as crs

CHANNELS = [
    {
        "id": "TelecineAction.br",
        "name": "Telecine Action",
        "country": "BR",
        "categories": ["movies"],
    },
    {
        "id": "HBO.br",
        "name": "HBO",
        "alt_names": ["HBO Brasil"],
        "country": "BR",
        "categories": ["movies"],
    },
    {
        "id": "HBO.us",
        "name": "HBO",
        "country": "US",
        "categories": ["movies", "series"],
    },
    {"id": "Gloob.br", "name": "Gloob", "country": "BR", "categories": ["kids"]},
    {"id": "Fechado.br", "name": "Canal Fechado", "country": "BR", "closed": "2020"},
    {
        "id": "Quente.br",
        "name": "Canal Quente",
        "country": "BR",
        "is_nsfw": True,
        "categories": ["xxx"],
    },
    {"id": "CanalBrasil.br", "name": "Canal Brasil", "country": "BR", "is_nsfw": True},
    {"id": "Bloqueado.us", "name": "Bloqueado", "country": "US"},
]


def _index() -> ref.ReferenceIndex:
    return ref.build_index(CHANNELS, ["Bloqueado.us"], crs._reference_key)


def test_resolve_by_id_unique_name_hint_and_shared_genre() -> None:
    index = _index()
    assert index.entries == 7
    by_id = index.resolve("telecineaction.br@HD", "", ())
    assert (by_id.country, by_id.shelf) == ("BR", "filmes-series")
    assert index.resolve("", "GLOOB", ()).shelf == "infantil"
    # HBO existe no Brasil e nos EUA: sem pista, só o gênero comum.
    open_hbo = index.resolve("", "HBO", ())
    assert (open_hbo.channel, open_hbo.country, open_hbo.categories) == (
        None,
        "",
        ("movies",),
    )
    assert index.resolve("", "HBO", ("", "BR")).country == "BR"
    assert index.resolve("", "HBOBRASIL", ()).country == "BR"
    assert index.resolve("", "CANALFECHADO", ()).channel is None
    assert index.resolve("", "CANALQUENTE", ()).nsfw
    # Marcado is_nsfw sem a categoria "xxx" (madrugada adulta) não é adulto.
    assert not index.resolve("", "CANALBRASIL", ()).nsfw
    assert index.resolve("Bloqueado.us", "", ()).nsfw
    assert index.resolve("", "", ()) == ref.Resolution()


def test_language_hint_marks_brazilian_lists() -> None:
    assert ref.language_country_hint("HBO (Opção 2)") == "BR"
    assert ref.language_country_hint("Filme", "Dublado") == "BR"
    assert ref.language_country_hint("HBO HD", "Movies") == ""


def test_refresh_cache_remote_cache_and_stale(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "cache" / ref.CACHE_NAME
    payloads = {
        ref.CHANNELS_URL: [{"id": "A.br", "name": "A", "country": "BR", "extra": 1}],
        ref.BLOCKLIST_URL: [
            {"channel": "B.us", "reason": "nsfw"},
            {"channel": "CazeTV.br", "reason": "dmca"},
        ],
    }
    monkeypatch.setattr(ref, "_fetch_json", lambda url, _timeout: payloads[url])
    assert ref.refresh_cache(path) == "remote"
    cached = ref.read_cache(path)
    assert cached is not None
    assert cached["blocked"] == ["B.us"]
    assert "extra" not in cached["channels"][0]
    assert ref.refresh_cache(path) == "cache"

    def broken(url, _timeout):
        raise HTTPError(url, 503, "fora", {}, None)

    monkeypatch.setattr(ref, "_fetch_json", broken)
    assert ref.refresh_cache(path, ttl_seconds=-1) == "stale:HTTPError:503"
    assert ref.refresh_cache(tmp_path / "nada.json") == "unavailable:HTTPError:503"
    monkeypatch.setattr(ref, "_fetch_json", lambda _url, _timeout: [])
    assert ref.refresh_cache(path, ttl_seconds=-1) == "stale:ValueError"
    index = ref.load_index(path, crs._reference_key)
    assert index.resolve("a.br", "", ()).country == "BR"


def test_read_cache_rejects_other_payloads(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    assert ref.read_cache(path) is None
    path.write_text(json.dumps({"schema": "outro", "channels": []}), encoding="utf-8")
    assert ref.read_cache(path) is None
    assert ref.load_index(path, crs._reference_key).error == "no_cache"


def _entry(title, *, tvg_id="", group="", group_raw="", logo=""):
    attrs = {"group-title": group, "tvg-id": tvg_id, "tvg-logo": logo}
    if group_raw:
        attrs["iptv-group-raw"] = group_raw
    return SimpleNamespace(
        title=title,
        url=f"https://x.test/{title}",
        source="mundo",
        attrs=attrs,
        extra=[],
    )


@pytest.fixture
def reference(monkeypatch) -> ref.ReferenceIndex:
    index = _index()
    logos = crs.ChannelLogoIndex.from_records(
        [{"channel": "Gloob.br", "url": "https://logo.test/gloob.png", "in_use": True}]
    )
    monkeypatch.setattr(
        crs, "_REFERENCE_STATE", (time.monotonic(), (0, 0), index, logos)
    )
    return index


def test_hub_channel_gets_country_shelf_logo_and_adult_flag(reference) -> None:
    telecine = crs._channel_from_entry(_entry("Telecine Action HD"), {})
    assert telecine is not None
    assert telecine["catalog"]["country"] == "br"
    assert telecine["ref_shelf"] == "filmes-series"
    assert telecine["country_by_name"] is True
    gloob = crs._channel_from_entry(_entry("Gloob"), {})
    assert gloob is not None
    assert gloob["logo"] == "https://logo.test/gloob.png"
    with_logo = crs._channel_from_entry(
        _entry("Gloob", logo="https://p.test/g.png"), {}
    )
    assert with_logo is not None
    assert with_logo["logo_candidates"][:2] == [
        "https://p.test/g.png",
        "https://logo.test/gloob.png",
    ]
    hot = crs._channel_from_entry(_entry("Canal Quente"), {})
    assert hot is not None and hot["nsfw"] is True
    local_adult = crs._channel_from_entry(_entry("Filme", group_raw="国产自拍"), {})
    assert local_adult is not None and local_adult["nsfw"] is True


def test_hub_tvg_id_beats_inferred_country_but_name_only_fills(reference) -> None:
    metadata_pt = {"https://x.test/Gloob HD": {"country": "pt"}}
    by_id = crs._channel_from_entry(_entry("Gloob HD", tvg_id="Gloob.br"), metadata_pt)
    assert by_id is not None
    assert by_id["catalog"]["country"] == "br"
    # ``tvg-id`` copiado de outro canal não manda: o nome não bate.
    wrong = crs._channel_from_entry(_entry("Qualquer", tvg_id="HBO.us"), {})
    assert wrong is not None
    assert wrong["catalog"]["country"] != "us"
    index = ref.build_index(CHANNELS, [], crs._channel_group_key)
    assert index.resolve("HBO.us", "QUALQUER") == ref.Resolution()
    assert index.resolve("HBO.us", "HBO2").country == "US"
    # Nome em outro alfabeto não dá para conferir: o id vale.
    assert index.resolve("HBO.us", "大象").country == "US"
    metadata = {"https://x.test/Gloob": {"country": "pt"}}
    by_name = crs._channel_from_entry(_entry("Gloob"), metadata)
    assert by_name is not None
    assert by_name["catalog"]["country"] == "pt"


def test_reference_shelf_is_the_fallback_and_adult_stays_out(reference) -> None:
    profiles = crs._thematic_keyword_profiles(
        [{"slug": "brasil-infantil", "include": ["desenho"]}]
    )
    gloob = crs._channel_from_entry(_entry("Gloob"), {})
    hot = crs._channel_from_entry(_entry("Canal Quente"), {})
    assert gloob is not None and hot is not None
    assert crs._fallback_category(gloob, profiles) == "infantil"
    assert crs._fallback_category(hot, profiles) == ""
    assert not crs._profile_matches_channel(hot, {"slug": "brasil-todos"})


def test_reference_reload_follows_the_cache_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / ref.CACHE_NAME).write_text(
        json.dumps({"schema": ref.CACHE_SCHEMA, "channels": CHANNELS, "blocked": []}),
        encoding="utf-8",
    )
    (cache / "iptv_org_logos.json").write_text(
        json.dumps(
            {
                "schema": "iptv-org-logo-index/v1",
                "records": [{"channel": "Gloob.br", "url": "https://l.test/g.png"}],
            }
        ),
        encoding="utf-8",
    )
    index, logos = crs._reference()
    assert index.entries == 7
    assert logos.by_channel["Gloob.br"] == "https://l.test/g.png"
    # Dentro da janela de conferência devolve o mesmo índice sem reler.
    assert crs._reference()[0] is index
    monkeypatch.setattr(crs, "_REFERENCE_RECHECK_SECONDS", 0)
    assert crs._reference()[0] is index


def test_reference_discards_blank_aliases_and_invalid_channel_arrays(tmp_path):
    path = tmp_path / "ref.json"
    path.write_text(json.dumps({"schema": ref.CACHE_SCHEMA, "channels": {}}))
    assert ref.read_cache(path) is None
    rows = [dict(CHANNELS[0], alt_names=["", "Cinema"])]
    path.write_text(json.dumps(rows))
    index = ref.build_index(ref._fetch_json(path.as_uri(), 1), [], crs._reference_key)
    assert index.resolve("", "CINEMA", ()).country == "BR"
    assert index.resolve("", "", ()).channel is None
