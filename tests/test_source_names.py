"""HUB-09: nome legível da fonte, igual no servidor, no Hub e no Android."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import control_room_server as crs

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "source_names.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["slug"] or "vazio")
def test_friendly_source_name_matches_the_shared_fixture(case: dict) -> None:
    assert crs._friendly_source_name(case["slug"]) == case["name"]


def test_variant_label_never_shows_the_technical_slug() -> None:
    label = crs._variant_label(
        {"quality": "FHD", "source": "rsrch40-alice-tv-m3u", "title": "Canal [ALTER]"}
    )
    assert label == "FHD · Alice TV [ALTER]"
    assert crs._variant_label({"title": "Canal²"}) == "SD · Fonte alt²"
