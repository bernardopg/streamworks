#!/usr/bin/env python3
"""Livestream detection and dynamic guide generation (P4-FEAT-020).

This module keeps live-guide logic deterministic, stdlib-only and independent
from GUI/CLI layers. It consumes validation results and emits JSON/playlist
artifacts usable by dashboard/Kodi/Streamworks surfaces.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from iptv_catalog import ambiguous_tvg_ids, resolve_channel_identity

LIVE_WORDS_RE = re.compile(
    r"\b(ao\s*vivo|live|livestream|24\s*/\s*7|24h|agora|direto)\b", re.IGNORECASE
)
SPORTS_RE = re.compile(
    r"\b(futebol|football|soccer|esportes?|sports?|nba|nfl|ufc|formula\s*1|f1|tennis|tenis)\b",
    re.IGNORECASE,
)
NEWS_RE = re.compile(
    r"\b(news|noticias|notícias|jornal|cnn|band\s*news|globo\s*news)\b", re.IGNORECASE
)
LINEAR_TV_RE = re.compile(r"\b(tv|canal|channel|hd|fhd|uhd|4k)\b", re.IGNORECASE)
VOD_RE = re.compile(
    r"\b(vod|filme|movie|series?|temporada|episodio|episódio|s\d{1,2}e\d{1,2})\b",
    re.IGNORECASE,
)
LIVE_URL_RE = re.compile(
    r"(?:/live/|/hls/|\.m3u8(?:\?|$)|/playlist\.m3u8(?:\?|$))", re.IGNORECASE
)
QUALITY_RE = re.compile(
    r"\b(fhd|uhd|hd|sd|4k|h265|h\.265|hevc|backup|\d+p)\b", re.IGNORECASE
)


def _pipeline_globals() -> tuple[Path, Path]:
    import iptv_pipeline

    return iptv_pipeline.REPORTS_DIR, iptv_pipeline.CURRENT_DIR


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _entry_text(entry: Any) -> str:
    attrs = getattr(entry, "attrs", {}) or {}
    return " ".join(
        str(part)
        for part in (
            getattr(entry, "title", ""),
            attrs.get("group-title", ""),
            getattr(entry, "source_group", ""),
            getattr(entry, "source", ""),
            getattr(entry, "url", ""),
        )
    )


def _category(text: str) -> str:
    if SPORTS_RE.search(text):
        return "sports"
    if NEWS_RE.search(text):
        return "news"
    return "linear"


def _is_live_entry(entry: Any) -> bool:
    text = _entry_text(entry)
    url = str(getattr(entry, "url", ""))
    if VOD_RE.search(text) and not LIVE_WORDS_RE.search(text):
        return False
    return bool(
        LIVE_WORDS_RE.search(text)
        or SPORTS_RE.search(text)
        or NEWS_RE.search(text)
        or LIVE_URL_RE.search(url)
    )


def _channel_key(entry: Any, ambiguous_ids: set[str] | None = None) -> str:
    attrs = getattr(entry, "attrs", {}) or {}
    return resolve_channel_identity(
        str(getattr(entry, "title", "")),
        attrs,
        source_group_raw=str(getattr(entry, "source_group", "")),
        source=str(getattr(entry, "source", "")),
        ambiguous_ids=ambiguous_ids,
    ).key


def _slot_floor(value: datetime, slot_minutes: int) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    minute = (value.minute // slot_minutes) * slot_minutes
    return value.replace(minute=minute, second=0, microsecond=0)


def build_live_guide_report(
    today: str,
    results: Iterable[tuple[Any, bool, str]],
    *,
    now: datetime | None = None,
    slot_minutes: int = 60,
    horizon_slots: int = 3,
) -> dict[str, Any]:
    """Detect valid live streams and build rolling guide slots.

    Guide is intentionally heuristic: most public M3U lists lack real schedules.
    We classify live-capable channels and generate rolling "available now" slots
    so downstream surfaces can expose a dynamic live guide without external EPG.
    """
    slot_minutes = max(15, int(slot_minutes or 60))
    horizon_slots = max(1, int(horizon_slots or 3))
    now = now or _now_utc()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    live_entries: list[Any] = []
    seen_urls: set[str] = set()
    for entry, ok, _detail in results:
        url = str(getattr(entry, "url", ""))
        if not ok or not url or url in seen_urls or not _is_live_entry(entry):
            continue
        seen_urls.add(url)
        live_entries.append(entry)

    ambiguous_ids = ambiguous_tvg_ids(live_entries)
    by_channel: dict[str, list[Any]] = {}
    categories: dict[str, int] = {}
    for entry in live_entries:
        key = _channel_key(entry, ambiguous_ids)
        by_channel.setdefault(key, []).append(entry)
        cat = _category(_entry_text(entry))
        categories[cat] = categories.get(cat, 0) + 1

    programs_base: list[dict[str, Any]] = []
    for key, entries in by_channel.items():
        entries.sort(
            key=lambda e: (
                str(getattr(e, "title", "")).lower(),
                str(getattr(e, "url", "")),
            )
        )
        best = entries[0]
        attrs = getattr(best, "attrs", {}) or {}
        text = _entry_text(best)
        programs_base.append(
            {
                "channel": key,
                "title": str(getattr(best, "title", "")),
                "url": str(getattr(best, "url", "")),
                "source": str(getattr(best, "source", "")),
                "group": str(
                    attrs.get("group-title") or getattr(best, "source_group", "")
                ),
                "category": _category(text),
                "tvg_id": str(attrs.get("tvg-id") or ""),
                "alternatives": [str(getattr(e, "url", "")) for e in entries[1:]],
            }
        )
    programs_base.sort(key=lambda p: (p["category"], p["title"].lower(), p["url"]))

    start = _slot_floor(now, slot_minutes)
    slots: list[dict[str, Any]] = []
    for idx in range(horizon_slots):
        slot_start = start + timedelta(minutes=slot_minutes * idx)
        slot_end = slot_start + timedelta(minutes=slot_minutes)
        slots.append(
            {
                "starts_at": slot_start.isoformat(),
                "ends_at": slot_end.isoformat(),
                "label": "Ao vivo agora"
                if idx == 0
                else f"Ao vivo +{idx * slot_minutes}min",
                "programs": programs_base,
            }
        )

    return {
        "today": today,
        "generated_at": now.isoformat(),
        "schema": "iptv-live-guide/v1",
        "slot_minutes": slot_minutes,
        "horizon_slots": horizon_slots,
        "live_count": len(live_entries),
        "channels": len(by_channel),
        "categories": dict(sorted(categories.items())),
        "ambiguous_tvg_ids": sorted(ambiguous_ids),
        "ambiguous_tvg_ids_count": len(ambiguous_ids),
        "streams": [
            {
                "title": str(getattr(entry, "title", "")),
                "url": str(getattr(entry, "url", "")),
                "source": str(getattr(entry, "source", "")),
                "category": _category(_entry_text(entry)),
                "channel": _channel_key(entry, ambiguous_ids),
            }
            for entry in live_entries
        ],
        "slots": slots,
    }


def write_live_guide_report(
    report: dict[str, Any], today: str, reports_dir: Path | None = None
) -> Path:
    if reports_dir is None:
        reports_dir, _current_dir = _pipeline_globals()
    out_dir = reports_dir / today
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "live_guide.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_live_guide_report(
    today: str, reports_dir: Path | None = None
) -> dict[str, Any]:
    if reports_dir is None:
        reports_dir, _current_dir = _pipeline_globals()
    path = reports_dir / today / "live_guide.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_live_playlist(
    report: dict[str, Any],
    results: Iterable[tuple[Any, bool, str]],
    output_path: Path | None = None,
    run_id: str = "",
) -> Path:
    if output_path is None:
        _reports_dir, current_dir = _pipeline_globals()
        output_path = current_dir / "live.m3u"
    live_urls = {
        str(item.get("url", ""))
        for item in report.get("streams", [])
        if item.get("url")
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        fh.write("#EXTM3U\n")
        if run_id:
            fh.write(f"# RUN_ID: {run_id}\n")
        fh.write("# TITLE: IPTV Live Guide\n")
        fh.write("# SUBTITLE: Streams ao vivo detectados heuristicamente\n")
        for entry, ok, _detail in results:
            if not ok or str(getattr(entry, "url", "")) not in live_urls:
                continue
            raw = str(getattr(entry, "raw_extinf", "")).strip()
            fh.write(
                (
                    raw
                    if raw.startswith("#EXTINF")
                    else f"#EXTINF:-1,{getattr(entry, 'title', '')}"
                )
                + "\n"
            )
            fh.write("#EXTGRP:Live sports/news guide\n")
            fh.write(str(getattr(entry, "url", "")) + "\n")
    return output_path
