"""Testes para profile_matches e build_profiles."""

from __future__ import annotations

import json
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iptv_pipeline import Entry, load_specs, profile_matches


def test_versioned_profile_epg_groups_reference_existing_groups():
    root = Path(__file__).resolve().parents[1]
    profiles = json.loads((root / "config" / "profiles.json").read_text())
    available = {spec.group for spec in load_specs(root / "config" / "epgs.txt")}
    configured = [profile for profile in profiles if "epg_groups" in profile]

    assert len(configured) >= 30
    assert all(profile["epg_groups"] for profile in configured)
    assert (
        not {group for profile in configured for group in profile["epg_groups"]}
        - available
    )


def _entry(
    source: str = "src",
    group: str = "grp",
    title: str = "Canal",
    url: str = "http://host.net/s.m3u8",
    attrs: dict | None = None,
) -> Entry:
    return Entry(
        source=source,
        source_url="http://src",
        source_group=group,
        source_notes="",
        url=url,
        title=title,
        attrs=dict(attrs or {}),
        extra=[],
        raw_extinf="",
    )


class TestProfileMatchesBasic:
    def test_empty_profile_matches_all(self):
        assert profile_matches(_entry(), {}) is True

    def test_source_filter_matches(self):
        e = _entry(source="canal_br")
        assert profile_matches(e, {"sources": ["canal_br"]}) is True

    def test_source_filter_rejects(self):
        e = _entry(source="other_src")
        assert profile_matches(e, {"sources": ["canal_br"]}) is False

    def test_group_filter_matches(self):
        e = _entry(group="esportes")
        assert profile_matches(e, {"groups": ["esportes"]}) is True

    def test_group_filter_rejects(self):
        e = _entry(group="filmes")
        assert profile_matches(e, {"groups": ["esportes"]}) is False

    def test_include_token_matches(self):
        e = _entry(title="Futebol Live")
        assert profile_matches(e, {"include": ["futebol"]}) is True

    def test_include_token_rejects(self):
        e = _entry(title="Notícias")
        assert profile_matches(e, {"include": ["futebol"]}) is False

    def test_exclude_token_rejects(self):
        e = _entry(title="Adulto Canal")
        assert profile_matches(e, {"exclude": ["adulto"]}) is False

    def test_exclude_token_passes(self):
        e = _entry(title="Esporte Canal")
        assert profile_matches(e, {"exclude": ["adulto"]}) is True


class TestProfileMatchesLanguageRegion:
    def test_language_filter_matches(self):
        e = _entry(attrs={"tvg-language": "Portuguese"})
        assert profile_matches(e, {"languages": ["portuguese"]}) is True

    def test_language_filter_case_insensitive(self):
        e = _entry(attrs={"tvg-language": "PORTUGUESE"})
        assert profile_matches(e, {"languages": ["portuguese"]}) is True

    def test_language_filter_rejects(self):
        e = _entry(attrs={"tvg-language": "English"})
        assert profile_matches(e, {"languages": ["portuguese"]}) is False

    def test_language_filter_missing_attr_rejects(self):
        e = _entry(attrs={})
        assert profile_matches(e, {"languages": ["portuguese"]}) is False

    def test_language_partial_match(self):
        e = _entry(attrs={"tvg-language": "Portuguese (Brazil)"})
        assert profile_matches(e, {"languages": ["portuguese"]}) is True

    def test_region_filter_matches(self):
        e = _entry(attrs={"tvg-country": "BR"})
        assert profile_matches(e, {"regions": ["br"]}) is True

    def test_region_filter_rejects(self):
        e = _entry(attrs={"tvg-country": "US"})
        assert profile_matches(e, {"regions": ["br"]}) is False

    def test_region_filter_missing_attr_rejects(self):
        e = _entry(attrs={})
        assert profile_matches(e, {"regions": ["br"]}) is False

    def test_combined_language_and_region(self):
        e = _entry(attrs={"tvg-language": "Portuguese", "tvg-country": "BR"})
        assert (
            profile_matches(e, {"languages": ["portuguese"], "regions": ["br"]}) is True
        )

    def test_combined_fails_on_wrong_region(self):
        e = _entry(attrs={"tvg-language": "Portuguese", "tvg-country": "PT"})
        assert (
            profile_matches(e, {"languages": ["portuguese"], "regions": ["br"]})
            is False
        )

    def test_language_and_include_combined(self):
        e = _entry(title="Futebol", attrs={"tvg-language": "Portuguese"})
        assert (
            profile_matches(e, {"languages": ["portuguese"], "include": ["futebol"]})
            is True
        )

    def test_language_and_include_rejects_wrong_title(self):
        e = _entry(title="Notícias", attrs={"tvg-language": "Portuguese"})
        assert (
            profile_matches(e, {"languages": ["portuguese"], "include": ["futebol"]})
            is False
        )
