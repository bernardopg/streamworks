"""E4: perfis por fonte enxergam todas as fontes de um stream deduplicado."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import iptv_pipeline as pip
from conftest import make_m3u
from iptv_pipeline import (
    Entry,
    build_profiles,
    load_source_aliases,
    merge_playlists,
    profile_matches,
    write_source_aliases,
)
from iptv_quality import full_candidate_gate


def _raw(raw_dir: Path, name: str, entries: list[tuple[str, str, str]]) -> None:
    folder = raw_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.m3u").write_text(make_m3u(*entries), encoding="utf-8")


def _entry(source: str, url: str) -> Entry:
    return Entry(
        source=source,
        source_url="http://src",
        source_group="grp",
        source_notes="",
        url=url,
        title="Canal",
        attrs={},
        extra=[],
        raw_extinf="",
    )


def test_write_and_load_source_aliases_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "aliases.tsv.gz"
    count = write_source_aliases(
        path,
        [
            ("http://a/1", {"b", "a"}),
            ("http://a/\tquebrada", {"x", "y"}),
            ("http://a/2", {"c", "d"}),
        ],
    )
    assert count == 2
    assert load_source_aliases(path) == {
        "http://a/1": {"a", "b"},
        "http://a/2": {"c", "d"},
    }
    assert load_source_aliases(path, {"http://a/2"}) == {"http://a/2": {"c", "d"}}
    assert load_source_aliases(tmp_path / "ausente.gz") == {}
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("sem-tab\n")
    assert load_source_aliases(path) == {}


def test_merge_records_every_source_of_a_deduplicated_url(project_env) -> None:
    raw = project_env["raw"] / pip.today_str()
    shared = "http://dup.example.com/stream.m3u8"
    _raw(raw, "agregador", [("id1", "Canal", shared)])
    _raw(raw, "iptv-org-pt", [("id1", "Canal", shared)])
    _raw(raw, "terceira", [("id1", "Canal", shared), ("id2", "Outro", "http://x/2")])

    report = merge_playlists(raw)

    assert report["entries"] == 2
    assert report["source_alias_urls"] == 1
    aliases = load_source_aliases(
        project_env["merged"] / pip.today_str() / pip.SOURCE_ALIASES_NAME
    )
    assert aliases == {shared: {"agregador", "iptv-org-pt", "terceira"}}


def test_merge_dry_run_does_not_write_aliases(project_env) -> None:
    raw = project_env["raw"] / pip.today_str()
    shared = "http://dup.example.com/stream.m3u8"
    _raw(raw, "a", [("id1", "Canal", shared)])
    _raw(raw, "b", [("id1", "Canal", shared)])

    report = merge_playlists(raw, dry_run=True)

    assert report["source_alias_urls"] == 0
    assert not (
        project_env["merged"] / pip.today_str() / pip.SOURCE_ALIASES_NAME
    ).exists()


def test_profile_matches_uses_aliases_only_for_source_filter() -> None:
    entry = _entry("agregador", "http://x/1")
    profile = {"sources": ["iptv-org-pt"]}
    assert not profile_matches(entry, profile)
    assert profile_matches(entry, profile, {"http://x/1": {"IPTV-ORG-PT"}})
    assert not profile_matches(entry, profile, {"http://x/9": {"iptv-org-pt"}})
    assert profile_matches(entry, {}, None)


def _profiles(config: Path, profiles: list[dict]) -> None:
    (config / "profiles.json").write_text(json.dumps(profiles), encoding="utf-8")


def test_build_profiles_matches_via_alias_and_reports_contract(project_env) -> None:
    env = project_env
    url = "http://dup.example.com/rtp.m3u8"
    (env["current"] / "normalized.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 iptv-source="agregador" group-title="PT",RTP 1\n'
        f"{url}\n"
        '#EXTINF:-1 iptv-source="outra" group-title="PT",Outro\n'
        "http://x/other.m3u8\n",
        encoding="utf-8",
    )
    write_source_aliases(
        env["merged"] / pip.today_str() / pip.SOURCE_ALIASES_NAME,
        [(url, {"agregador", "iptv-org-pt"})],
    )
    _profiles(
        env["config"],
        [
            {"slug": "iberia", "title": "Ibéria", "sources": ["iptv-org-pt"]},
            {
                "slug": "exigente",
                "title": "Exigente",
                "sources": ["iptv-org-pt"],
                "min_entries": 5,
            },
            {
                "slug": "opcional",
                "title": "Opcional",
                "sources": ["nada"],
                "optional": True,
            },
            {"slug": "vazio", "title": "Vazio", "sources": ["nada"]},
        ],
    )

    rows = {row["slug"]: row for row in build_profiles()["profiles"]}

    assert rows["iberia"]["entries"] == 1
    assert rows["iberia"]["matched_via_alias"] == 1
    assert rows["iberia"]["contract_ok"] is True and rows["iberia"]["reason"] is None
    assert rows["exigente"]["contract_ok"] is False
    assert rows["exigente"]["reason"] == "below-min-entries"
    assert rows["opcional"]["contract_ok"] is True
    assert rows["opcional"]["reason"] == "no-matching-entries"
    assert rows["vazio"]["contract_ok"] is False
    profile_text = (env["profile_current"] / "iberia.m3u").read_text(encoding="utf-8")
    assert url in profile_text


def test_build_profiles_without_alias_sidecar_keeps_old_behavior(project_env) -> None:
    env = project_env
    (env["current"] / "normalized.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 iptv-source="agregador" group-title="PT",RTP 1\n'
        "http://x/rtp.m3u8\n",
        encoding="utf-8",
    )
    _profiles(
        env["config"], [{"slug": "iberia", "title": "I", "sources": ["iptv-org-pt"]}]
    )

    row = build_profiles()["profiles"][0]

    assert row["entries"] == 0 and row["matched_via_alias"] == 0


def test_quality_gate_warns_only_on_broken_contract() -> None:
    def gate(rows: list[dict]) -> list[str]:
        report = {
            "run_id": "r",
            "profiles": {"run_id": "r", "status": "completed", "profiles": rows},
        }
        return full_candidate_gate(report)["warnings"]

    assert not any(
        "perfis" in warning
        for warning in gate([{"slug": "ok", "entries": 0, "contract_ok": True}])
    )
    warnings = gate(
        [
            {"slug": "quebrado", "entries": 0, "contract_ok": False},
            {"slug": "legado-vazio", "entries": 0},
            {"slug": "legado-cheio", "entries": 3},
        ]
    )
    assert any(
        "2 perfis abaixo do contrato: quebrado, legado-vazio" in warning
        for warning in warnings
    )
