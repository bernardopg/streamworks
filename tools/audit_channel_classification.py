#!/usr/bin/env python3
"""Audita a classificação dos cards do Hub sobre um snapshot real.

Carrega a playlist no mesmo ``ChannelStore`` do Control Room e lista o que o
registro de famílias (``src/channel_families.json``) e as prateleiras ainda
erram. Nasceu da revisão de 2026-12-09, quando a contagem foi feita à mão:
SporTV e Premiere 2 a 8 fora de Esportes, Golden Premiere dentro, marcas com
bandeira no filtro Emissora.

Achados:

- ``family_outside_shelf``: card de família fora da prateleira da família;
- ``sports_without_signal``: card em Esportes sem família, modalidade nem
  palavra de esporte no nome ou no grupo;
- ``dirty_brands``: marca com emoji, carimbo ou pontuação solta;
- ``sports_only_in_todos``: card com sinal de esporte que só aparece em
  "Todos";
- ``radios_on_blocked_shelves``: rádio numa prateleira que recusa rádio.

Uso::

    .venv/bin/python tools/audit_channel_classification.py \\
        --playlist /mnt/devcache/streamworks/playlists/current/functional.m3u \\
        --profiles /mnt/devcache/streamworks/config/profiles.json \\
        --json /tmp/auditoria.json

Leva alguns minutos num catálogo de 130 mil entradas (o mesmo custo do
``refresh`` do Control Room). Sai com 1 quando ``--fail-on`` lista um achado
não vazio, para servir de gate.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import channel_families  # noqa: E402
import control_room_server as crs  # noqa: E402

#: Palavra de esporte no nome ou no grupo do card (pt, es, en).
SPORT_WORD_RE = re.compile(
    r"(?<![a-z])(?:esporte|sport|deport|futebol|f[uú]tbol|soccer|football"
    r"|basquete|basket|t[eê]nis|tennis|golf(?!inho)|nba|nfl|nhl|mlb|ufc|mma|boxe|boxing"
    r"|wrestling|racing|motor|f1\b)",
    re.I,
)
#: Marca com emoji, símbolo decorativo, carimbo ou pontuação solta.
DIRTY_BRAND_RE = re.compile(r"[^\w\s+&'/.:!?-]")
FINDINGS = (
    "family_outside_shelf",
    "sports_without_signal",
    "dirty_brands",
    "sports_only_in_todos",
    "radios_on_blocked_shelves",
)


def _card(group: dict) -> dict[str, Any]:
    return {
        "key": group["key"],
        "display_name": group.get("display_name", ""),
        "brand": group.get("brand", ""),
        "variants": group.get("variant_count", len(group.get("variants", []))),
        "titles": sorted({v["title"] for v in group.get("variants", [])})[:5],
        "group_raw": sorted(
            {v.get("group_raw", "") for v in group.get("variants", [])}
        )[:3],
    }


def _is_radio(group: dict) -> bool:
    return bool(group.get("variants")) and all(
        channel_families.is_radio(
            v.get("title", ""), v.get("group", ""), v.get("group_raw", "")
        )
        for v in group.get("variants", [])
    )


def _sport_signal(group: dict) -> bool:
    if channel_families.family_for_key(group["key"]) or group.get("sports"):
        return True
    texts = [group.get("display_name", ""), group.get("group", "")]
    for variant in group.get("variants", []):
        texts += [variant.get("group", ""), variant.get("group_raw", "")]
    return any(SPORT_WORD_RE.search(text or "") for text in texts)


def audit(
    all_groups: list[dict], groups_by_shelf: dict[str, list[dict]]
) -> dict[str, list[dict[str, Any]]]:
    """Achados sobre os cards do catálogo inteiro e das prateleiras."""
    shelf_keys = {
        shelf: {group["key"] for group in groups}
        for shelf, groups in groups_by_shelf.items()
    }
    thematic = set(crs._THEMATIC_CATEGORIES)
    report: dict[str, list[dict[str, Any]]] = {name: [] for name in FINDINGS}
    for group in all_groups:
        key = group["key"]
        radio = _is_radio(group)
        family = None if radio else channel_families.family_for_key(key)
        shelves = {shelf for shelf, keys in shelf_keys.items() if key in keys}
        if family and family.shelf and family.shelf not in shelves:
            report["family_outside_shelf"].append(
                _card(group) | {"family": family.id, "shelves": sorted(shelves)}
            )
        if DIRTY_BRAND_RE.search(group.get("brand", "")):
            report["dirty_brands"].append(_card(group))
        # Família fora da prateleira já sai em family_outside_shelf.
        if (
            not radio
            and not family
            and not (shelves & thematic)
            and _sport_signal(group)
        ):
            report["sports_only_in_todos"].append(_card(group))
    # Rádio olhada por prateleira: o card global junta variantes de todas as
    # prateleiras, e o que importa é a variante que a prateleira exibe.
    for shelf, groups in groups_by_shelf.items():
        if not channel_families.radio_blocked(shelf):
            continue
        for group in groups:
            radios = [
                v
                for v in group.get("variants", [])
                if channel_families.is_radio(
                    v.get("title", ""), v.get("group", ""), v.get("group_raw", "")
                )
            ]
            if radios:
                report["radios_on_blocked_shelves"].append(
                    _card({**group, "variants": radios}) | {"shelves": [shelf]}
                )
    by_key = {group["key"]: group for group in all_groups}
    for group in groups_by_shelf.get("esportes", []):
        full = by_key.get(group["key"], group)
        # Rádio já sai em radios_on_blocked_shelves.
        if not _is_radio(group) and not _sport_signal(full):
            report["sports_without_signal"].append(_card(full))
    for items in report.values():
        items.sort(key=lambda card: (-int(card["variants"]), card["key"]))
    return report


def load_store(playlist: Path, profiles: Path) -> crs.ChannelStore:
    """``ChannelStore`` sobre uma playlist e um ``profiles.json`` quaisquer."""
    crs.PROFILES_PATH = profiles
    store = crs.ChannelStore()
    store._playlist_path = lambda: playlist  # type: ignore[method-assign]
    store._catalog_metadata = lambda _run_id, _urls: {}  # type: ignore[method-assign]
    store.refresh()
    return store


def format_report(report: dict[str, list[dict[str, Any]]], limit: int) -> str:
    lines = []
    for name in FINDINGS:
        items = report.get(name, [])
        lines.append(f"== {name}: {len(items)}")
        for card in items[:limit]:
            extra = card.get("family") or ",".join(card.get("shelves", []))
            lines.append(
                f"  {card['variants']:4d} {card['key'][:30]:30s} "
                f"[{card['brand'][:24]}] {extra} | {'; '.join(card['titles'][:3])[:80]}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--playlist", type=Path, default=None)
    parser.add_argument("--profiles", type=Path, default=crs.PROFILES_PATH)
    parser.add_argument("--json", type=Path, default=None, help="grava o relatório")
    parser.add_argument("--limit", type=int, default=25, help="cards por achado")
    parser.add_argument(
        "--fail-on",
        action="append",
        choices=FINDINGS,
        default=[],
        help="sai com 1 se este achado não estiver vazio (repetível)",
    )
    args = parser.parse_args(argv)
    playlist = args.playlist or crs._active_playlist_path()
    store = load_store(playlist, args.profiles)
    report = audit(store._all_channel_groups, store._by_category_groups)
    print(format_report(report, args.limit))
    if args.json:
        args.json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return 1 if any(report[name] for name in args.fail_on) else 0


if __name__ == "__main__":
    raise SystemExit(main())
