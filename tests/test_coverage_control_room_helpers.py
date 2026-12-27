"""Ramos restantes dos helpers puros e de arquivo do control_room_server."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import control_room_server as crs
from test_control_room_playlist_freshness import PLAYLIST, workspace  # noqa: F401
from test_control_room_snapshot_resolution import (  # noqa: F401
    _write_snapshot,
    snapshot_env,
)

# --- país, marca e chave de grupo -------------------------------------------


def test_tvg_id_suffix_country_beats_a_group_named_after_another_market() -> None:
    # "canal.br" descreve o canal; o grupo "US" só descreve onde a lista o pôs.
    assert crs._infer_channel_country("Canal", tvg_id="canal.br", group_raw="US") == (
        "BR"
    )


def test_unknown_id_suffix_falls_back_to_the_country_named_in_the_group() -> None:
    assert (
        crs._infer_channel_country(
            "Canal", tvg_id="canal.zz", group_raw="Canais Brasil"
        )
        == "BR"
    )
    assert (
        crs._infer_channel_country("Canal", tvg_id="canal.zz", group_raw="Esportes")
        == ""
    )


def test_title_made_only_of_decoration_has_no_group_key() -> None:
    country, key = crs._group_key_parts("BR: ⚽")
    assert country == "BR"
    assert key == "⚽"


def test_brand_facets_skip_groups_without_any_name() -> None:
    facets = crs._brand_facets(
        [{"brand": ""}, {"display_name": "Canal X", "logo": "https://l.test/x.png"}]
    )
    assert facets == [{"brand": "Canal X", "count": 1, "kind": "brand"}]


def test_brand_facets_list_only_networks() -> None:
    """CAT-05: campeonato sem logo nem país sai de "Emissoras"; a modalidade fica."""

    def group(brand: str, country: str = "", logo: str = "", sports=()) -> dict:
        return {
            "brand": brand,
            "logo": logo,
            "sports": list(sports),
            "variants": [{"country": country}],
        }

    facets = crs._brand_facets(
        [
            group("CAMPEONATO PARANAENSE", sports=["Futebol"]),
            group("CAMPEONATO PARANAENSE", sports=["Futebol"]),
            group("MOTORVISION", "DE"),
            group("MOTORVISION", "US"),
            group("SPORTV", "BR"),
        ]
    )
    assert facets == [
        {"brand": "Futebol", "count": 2, "kind": "sport"},
        {"brand": "MOTORVISION", "count": 2, "kind": "brand"},
        {"brand": "SPORTV", "count": 1, "kind": "brand"},
    ]


@pytest.mark.parametrize("title", ["DAZN Sports", "Dazn Sport HD"])
def test_dazn_sports_spellings_share_the_dazn_brand(title: str) -> None:
    assert crs._channel_brand(title) == "DAZN"


def test_logo_candidates_cover_every_country_when_the_limit_allows() -> None:
    from iptv_logo import TvLogoIndex

    index = TvLogoIndex.from_paths(
        f"countries/{country}/canal-xyz-{suffix}.png"
        for country, suffix in crs._TV_LOGO_COUNTRIES
    )
    candidates = crs._logo_candidates_for_channel(
        {"title": "Canal Xyz"}, limit=100, index=index
    )
    assert len(candidates) == len(set(candidates))
    assert len(candidates) == len(crs._TV_LOGO_COUNTRIES)


def test_unpadded_first_channel_merges_into_the_padded_family() -> None:
    aliases = crs._first_channel_aliases([{"title": "Foo 01 HD"}, {"title": "Foo 1"}])
    assert aliases == {"FOO1": "FOO"}
    # Sem a grafia "Foo 0N" no catálogo, "Foo 1" é nome próprio.
    assert crs._first_channel_aliases([{"title": "Foo 1"}, {"title": "Foo"}]) == {}


def test_canonical_family_without_official_logo_keeps_variant_logos() -> None:
    from test_channel_groups import _ch

    # ESPN 7 é da família padronizada, mas não tem logo oficial no Draco.
    assert crs._canonical_presentation("BRESPN7") == ("ESPN 7", "")
    groups = crs._build_channel_groups(
        [_ch("BR: ESPN 7", "http://a/e7", logo="https://logo.test/e7.png")]
    )
    assert [(g["key"], g["display_name"], g["logo"]) for g in groups] == [
        ("ESPN7", "ESPN 7", "https://logo.test/e7.png")
    ]


def test_category_cap_is_unlimited_when_any_profile_is() -> None:
    caps = crs._category_entry_caps(
        [
            ("a", {"max_entries": 5}),
            ("a", {"max_entries": 0}),
            ("b", {"max_entries": 3}),
            ("b", {"max_entries": 7}),
        ]
    )
    assert caps == {"a": 0, "b": 7}


# --- snapshot publicado -----------------------------------------------------


def _point_to(snapshot_env, run_id: str) -> None:  # noqa: F811
    snapshot_env["pointer"].write_text(
        json.dumps({"run_id": run_id, "snapshot": run_id}), encoding="utf-8"
    )


def test_artifact_listed_without_file_or_digest_is_not_served(snapshot_env) -> None:  # noqa: F811
    snapshot = _write_snapshot(
        snapshot_env["snapshots"],
        "run-x",
        artifacts=("functional.m3u", "normalized.m3u", "extra.m3u"),
    )
    (snapshot / "extra.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    _point_to(snapshot_env, "run-x")

    # Declarado no manifesto, mas o arquivo não existe.
    assert crs.ChannelStore._snapshot_playlist_path("normalized.m3u") is None
    # Existe, mas o manifesto não traz o hash: sem verificação, não serve.
    assert crs.ChannelStore._snapshot_playlist_path("extra.m3u") is None
    assert crs.ChannelStore._snapshot_playlist_path("functional.m3u") == (
        snapshot / "functional.m3u"
    )


def test_existing_snapshot_with_unreadable_manifest_is_reported(
    workspace,  # noqa: F811
    monkeypatch,
) -> None:
    playlist = workspace["current"] / "functional.m3u"
    playlist.write_text(PLAYLIST, encoding="utf-8")
    digest = hashlib.sha256(playlist.read_bytes()).hexdigest()
    run_id = f"{crs.ADOPTED_SNAPSHOT_PREFIX}{digest[:32]}"
    (crs.SNAPSHOTS_DIR / run_id).mkdir(parents=True)

    def already_published(*_args, **_kwargs):
        raise FileExistsError(run_id)

    monkeypatch.setattr(crs, "publish_snapshot", already_published)

    message = crs._publish_playlist_snapshot(playlist)

    assert message.startswith(f"snapshot {run_id} ilegível")
    assert not crs.CURRENT_SNAPSHOT_POINTER.exists()


def test_vanished_published_playlist_triggers_a_new_adoption(
    workspace,  # noqa: F811
    monkeypatch,
) -> None:
    (workspace["current"] / "functional.m3u").write_text(PLAYLIST, encoding="utf-8")
    gone = workspace["tmp"] / "sumiu" / "functional.m3u"
    monkeypatch.setattr(crs, "_snapshot_playlist_path", lambda _name: gone)
    monkeypatch.setattr(crs, "_publish_playlist_snapshot", lambda _p: "republicado")

    assert crs._ensure_active_snapshot() == "republicado"


# --- relatórios e configurações ---------------------------------------------


def test_latest_report_skips_days_without_any_report(
    monkeypatch, tmp_path: Path
) -> None:
    reports = tmp_path / "reports"
    (reports / "2026-12-03").mkdir(parents=True)
    older = reports / "2026-12-02"
    older.mkdir()
    (older / "validation.json").write_text(
        json.dumps({"today": "2026-12-02", "valid": 3, "source_ranking": []}),
        encoding="utf-8",
    )
    monkeypatch.setattr(crs, "REPORTS_DIR", reports)

    assert crs._latest_validation_report() == {
        "today": "2026-12-02",
        "valid": 3,
        "source_ranking": [],
    }


def test_remote_playlist_section_that_is_not_an_object_is_ignored(
    monkeypatch, tmp_path: Path
) -> None:
    (tmp_path / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": "https://remoto.test/playlists/functional.m3u"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)

    assert crs._remote_playlist_settings() == ("", 15)
    assert crs._remote_status_url() == ""


# --- ChannelStore: arquivos que somem ---------------------------------------


def test_profiles_mtime_is_zero_when_the_directory_cannot_be_read(monkeypatch) -> None:
    class Unreadable:
        def glob(self, _pattern):
            raise PermissionError("sem acesso")

    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_PROFILES_DIR", Unreadable())
    assert store._get_profiles_mtime() == 0.0


def test_refresh_without_country_curation_file_still_loads(
    monkeypatch, tmp_path: Path
) -> None:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="canal.br",Canal\nhttps://a.test/canal\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(crs, "COUNTRY_CURATION_PATH", tmp_path / "nao-existe.txt")
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(store, "_published_run_id", lambda: None)

    store.refresh()

    assert [ch["raw_title"] for ch in store._channels] == ["Canal"]


@pytest.mark.parametrize(
    ("title", "brand"),
    [
        ("Band TV Esportes", "BAND SPORTS"),
        ("ESPN Latin America", "ESPN"),
        ("Dazn Sports", "DAZN"),
        ("Premeire FC", "PREMIERE"),
        ("BR Sports", "ESPN"),
        ("Desempedido", "DESIMPEDIDOS"),
    ],
)
def test_brand_fallback_for_spellings_missing_from_registry(monkeypatch, title, brand):
    monkeypatch.setattr(crs.channel_families, "family_for_key", lambda key: None)
    assert crs._channel_brand(title) == brand


def test_numbered_fast_variants_share_unprefixed_title():
    from test_channel_groups import _ch

    channels = [_ch(f"{n} Canal Azul", f"https://tv.test/{n}") for n in (123, 456)]
    groups = crs._build_channel_groups(channels, crs._first_channel_aliases(channels))
    (group,) = groups
    assert group["display_name"] == "Canal Azul"
    assert len(group["variants"]) == 2


def test_logo_lookup_skips_non_latin_name_and_limits_candidates():
    from iptv_logo import TvLogoIndex

    index = TvLogoIndex.from_paths(
        ["countries/brazil/canal-azul-br.png", "countries/portugal/canal-azul-pt.png"]
    )
    candidates = crs._logo_candidates_for_channel(
        {"title": "東京", "tvg_id": "Canal Azul.br"}, limit=1, index=index
    )
    assert len(candidates) == 1
    assert candidates[0].endswith("canal-azul-br.png")


def test_playlist_disappears_before_logo_lookup(tmp_path):
    assert crs._playlist_logos((tmp_path / "gone.m3u", 1)) == frozenset()


def test_mobile_selection_ignores_invalid_variant_before_valid_slot():
    variant = {"country": "BR", "quality": "HD"}
    assert crs._mobile_variants([None, variant], 1) == [variant]


def test_packed_chunks_replace_duplicate_ids():
    chunks = crs._PackedChunks()
    chunks.add("a", b"old")
    chunks.add("a", b"new")
    assert len(chunks) == 1 and chunks["a"] == b"new"


def test_current_directory_is_not_a_published_run(tmp_path, monkeypatch):
    store = crs.ChannelStore()
    monkeypatch.setattr(
        store, "_playlist_path", lambda: tmp_path / "current/functional.m3u"
    )
    monkeypatch.setattr(store, "_published_run_id", lambda: "old")
    assert store.published_run_id() is None


def test_collection_still_releases_cycles_without_malloc_trim(monkeypatch):
    import gc
    import weakref

    class Cycle:
        pass

    obj = Cycle()
    obj.self = obj
    ref = weakref.ref(obj)
    del obj
    monkeypatch.setattr(crs.ctypes, "CDLL", lambda name: object())
    # Não alterar o conjunto de objetos congelados do restante da suíte.
    monkeypatch.setattr(
        crs,
        "gc",
        type(
            "Collector",
            (),
            {"collect": gc.collect, "freeze": lambda: None, "unfreeze": lambda: None},
        ),
    )
    crs._free_memory()
    assert ref() is None
