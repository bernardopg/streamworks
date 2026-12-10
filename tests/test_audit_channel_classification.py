"""Auditoria de classificação (tools/audit_channel_classification.py)."""

from __future__ import annotations

import json
from pathlib import Path

from tools import audit_channel_classification as audit


def _group(key, *, brand="", titles=("x",), group_raw="", sports=(), name=None):
    return {
        "key": key,
        "display_name": name or key.title(),
        "brand": brand or key,
        "sports": list(sports),
        "group": "",
        "variant_count": len(titles),
        "variants": [
            {"title": title, "group": "", "group_raw": group_raw} for title in titles
        ],
    }


def test_audit_reports_each_finding() -> None:
    premiere = _group("PREMIERE4", brand="PREMIERE", titles=("PREMIERE 4",))
    cornhole = _group("CORNHOLETV", name="Cornhole TV")
    dirty = _group("SPORTV3", brand="SPORTV 3 🇧🇷", titles=("SporTV 3",))
    hoop = _group("HOOPTV", name="Hoop TV", group_raw="Sports")
    radio = _group(
        "RADIOESPN",
        titles=("ESPN",),
        group_raw="Radio · United States",
        name="Rádio ESPN",
    )
    all_groups = [premiere, cornhole, dirty, hoop, radio]
    shelves = {"esportes": [cornhole, dirty, radio], "todos": [premiere, hoop]}
    report = audit.audit(all_groups, shelves)
    keys = {name: [card["key"] for card in items] for name, items in report.items()}
    assert keys["family_outside_shelf"] == ["PREMIERE4"]
    assert keys["sports_without_signal"] == ["CORNHOLETV"]
    assert keys["dirty_brands"] == ["SPORTV3"]
    assert keys["sports_only_in_todos"] == ["HOOPTV"]
    assert keys["radios_on_blocked_shelves"] == ["RADIOESPN"]
    text = audit.format_report(report, limit=5)
    assert "== family_outside_shelf: 1" in text
    assert "premiere" in text


def test_main_writes_json_and_fails_on_request(monkeypatch, tmp_path: Path) -> None:
    class Store:
        _all_channel_groups = [_group("PREMIERE4", brand="PREMIERE")]
        _by_category_groups: dict = {}

    monkeypatch.setattr(audit, "load_store", lambda _playlist, _profiles: Store())
    out = tmp_path / "r.json"
    args = ["--playlist", str(tmp_path / "f.m3u"), "--json", str(out)]
    assert audit.main(args) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["family_outside_shelf"]
    assert audit.main([*args, "--fail-on", "family_outside_shelf"]) == 1
