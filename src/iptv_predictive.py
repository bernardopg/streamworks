#!/usr/bin/env python3
"""Predição determinística de streams propensos a quebrar (P4-FEAT-018).

Modelo stdlib-only, auditável e sem dependência de sklearn/numpy. Em vez de
"treinar" caixa-preta, combina sinais históricos e operacionais em um score
reprodutível de risco futuro:

- disponibilidade histórica da URL nas playlists funcionais arquivadas;
- latência observada na validação atual;
- confiabilidade do host na rodada atual;
- taxa de sucesso da fonte na rodada atual.

Saída principal (`build_prediction_report`):
  {
    "today": "2026-05-28",
    "scored": 9211,
    "history_days_used": 14,
    "risk_tiers": {"high": 10, "medium": 244, "low": 8957},
    "predictions": [{url,title,source,host,risk_score,risk_tier,signals,...}],
    "at_risk": [...]  # subset score >= 70
  }
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

PREDICTION_HISTORY_DAYS = 30
AT_RISK_THRESHOLD = 70.0
RISK_HIGH = 70.0
RISK_MEDIUM = 45.0

W_AVAILABILITY = 0.35
W_LATENCY = 0.25
W_HOST = 0.25
W_SOURCE = 0.15

LAT_BEST_MS = 250.0
LAT_WORST_MS = 8000.0


def _pipeline_globals() -> tuple[Path, Path]:
    import iptv_pipeline

    return iptv_pipeline.REPORTS_DIR, iptv_pipeline.ARCHIVE_DIR


def _load_historical_urls(archive_dir: Path, today: str, days: int) -> list[set[str]]:
    history: list[set[str]] = []
    try:
        base = date.fromisoformat(today)
    except ValueError:
        return history

    for delta in range(1, days + 1):
        day = (base - timedelta(days=delta)).isoformat()
        path = archive_dir / day / "functional.m3u"
        if not path.exists():
            continue
        urls: set[str] = set()
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    urls.add(line)
        except OSError:
            continue
        if urls:
            history.append(urls)
    return history


def _latency_risk(latency_ms: float | None) -> float:
    if latency_ms is None:
        return 50.0
    if latency_ms <= LAT_BEST_MS:
        return 0.0
    if latency_ms >= LAT_WORST_MS:
        return 100.0
    span = LAT_WORST_MS - LAT_BEST_MS
    return round(((latency_ms - LAT_BEST_MS) / span) * 100.0, 2)


def _risk_tier(score: float) -> str:
    if score >= RISK_HIGH:
        return "high"
    if score >= RISK_MEDIUM:
        return "medium"
    return "low"


def _signals(
    *,
    availability: float,
    latency_ms: float | None,
    host_reliability: float,
    source_success: float,
) -> list[str]:
    signals: list[str] = []
    if availability < 50.0:
        signals.append("low_historical_availability")
    if latency_ms is not None and latency_ms >= 5000.0:
        signals.append("high_latency")
    if host_reliability < 60.0:
        signals.append("weak_host_reliability")
    if source_success < 60.0:
        signals.append("weak_source_success_rate")
    if not signals:
        signals.append("healthy_baseline")
    return signals


def build_prediction_report(
    today: str,
    results: Iterable[tuple[Any, bool, str]],
    latency_map: dict[str, float],
    reports_dir: Path | None = None,
    archive_dir: Path | None = None,
    history_days: int = PREDICTION_HISTORY_DAYS,
) -> dict[str, Any]:
    """Calcula risco futuro de quebra para streams atualmente válidos."""
    if reports_dir is None or archive_dir is None:
        pipe_reports, pipe_archive = _pipeline_globals()
        reports_dir = reports_dir or pipe_reports
        archive_dir = archive_dir or pipe_archive

    materialized = list(results)
    valid_entries = [entry for entry, ok, _detail in materialized if ok]

    host_total: dict[str, int] = {}
    host_ok: dict[str, int] = {}
    source_total: dict[str, int] = {}
    source_ok: dict[str, int] = {}
    for entry, ok, _detail in materialized:
        host = (urlparse(entry.url).hostname or "").lower()
        source = str(getattr(entry, "source", "") or "")
        host_total[host] = host_total.get(host, 0) + 1
        source_total[source] = source_total.get(source, 0) + 1
        if ok:
            host_ok[host] = host_ok.get(host, 0) + 1
            source_ok[source] = source_ok.get(source, 0) + 1

    host_reliability = {
        host: round((host_ok.get(host, 0) / max(1, total)) * 100.0, 2)
        for host, total in host_total.items()
    }
    source_success = {
        source: round((source_ok.get(source, 0) / max(1, total)) * 100.0, 2)
        for source, total in source_total.items()
    }

    history = _load_historical_urls(archive_dir, today, history_days)
    history_count = len(history)

    def availability(url: str) -> float:
        if history_count == 0:
            return 50.0
        present = sum(1 for day_urls in history if url in day_urls)
        return round((present / history_count) * 100.0, 2)

    predictions: list[dict[str, Any]] = []
    for entry in valid_entries:
        host = (urlparse(entry.url).hostname or "").lower()
        source = str(getattr(entry, "source", "") or "")
        lat = latency_map.get(entry.url)
        avail = availability(entry.url)
        host_rel = host_reliability.get(host, 50.0)
        src_success = source_success.get(source, 50.0)
        lat_risk = _latency_risk(lat)
        score = (
            (100.0 - avail) * W_AVAILABILITY
            + lat_risk * W_LATENCY
            + (100.0 - host_rel) * W_HOST
            + (100.0 - src_success) * W_SOURCE
        )
        # Sinal composto: stream historicamente intermitente e já lento hoje é
        # muito mais provável de quebrar do que a soma linear isolada sugere.
        if avail < 50.0 and lat_risk >= 80.0:
            score += 20.0
        score = round(min(100.0, score), 2)
        tier = _risk_tier(score)
        predictions.append(
            {
                "url": entry.url,
                "title": entry.title,
                "source": source,
                "host": host,
                "latency_ms": lat,
                "historical_availability": avail,
                "host_reliability": host_rel,
                "source_success_rate": src_success,
                "risk_score": score,
                "risk_tier": tier,
                "signals": _signals(
                    availability=avail,
                    latency_ms=lat,
                    host_reliability=host_rel,
                    source_success=src_success,
                ),
            }
        )

    predictions.sort(key=lambda p: (-p["risk_score"], p["title"].lower(), p["url"]))
    risk_tiers = {"high": 0, "medium": 0, "low": 0}
    for pred in predictions:
        risk_tiers[pred["risk_tier"]] += 1
    at_risk = [p for p in predictions if p["risk_score"] >= AT_RISK_THRESHOLD]

    return {
        "today": today,
        "scored": len(predictions),
        "history_days_used": history_count,
        "risk_tiers": risk_tiers,
        "at_risk_threshold": AT_RISK_THRESHOLD,
        "weights": {
            "availability": W_AVAILABILITY,
            "latency": W_LATENCY,
            "host_reliability": W_HOST,
            "source_success": W_SOURCE,
        },
        "predictions": predictions,
        "at_risk": at_risk,
    }


def write_prediction_report(
    report: dict[str, Any], today: str, reports_dir: Path | None = None
) -> Path:
    if reports_dir is None:
        reports_dir, _ = _pipeline_globals()
    out_dir = reports_dir / today
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "predictions.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_prediction_report(
    today: str, reports_dir: Path | None = None
) -> dict[str, Any]:
    if reports_dir is None:
        reports_dir, _ = _pipeline_globals()
    path = reports_dir / today / "predictions.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_at_risk_playlist(
    report: dict[str, Any],
    results: Iterable[tuple[Any, bool, str]],
    output_path: Path,
    min_risk: float = AT_RISK_THRESHOLD,
    run_id: str = "",
) -> Path:
    """Escreve playlist M3U só com streams válidos acima do limiar de risco."""
    risk_by_url: dict[str, tuple[str, Any]] = {}
    ordered_urls: list[str] = []
    for pred in report.get("predictions", []) or []:
        if not isinstance(pred, dict):
            continue
        url = str(pred.get("url") or "").strip()
        try:
            score = float(pred.get("risk_score") or 0.0)
        except (TypeError, ValueError):
            continue
        if not url or score < min_risk:
            continue
        ordered_urls.append(url)
        risk_by_url[url] = (
            str(pred.get("risk_tier") or "unknown"),
            pred.get("risk_score", ""),
        )

    valid_entries: dict[str, Any] = {}
    for entry, ok, _detail in results:
        if ok and entry.url not in valid_entries:
            valid_entries[entry.url] = entry

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    if run_id:
        lines.append(f"# RUN_ID: {run_id}")
    for url in ordered_urls:
        entry = valid_entries.get(url)
        if entry is None:
            continue
        extinf = getattr(entry, "raw_extinf", "").strip() or _render_entry_extinf(entry)
        tier, score = risk_by_url.get(url, ("unknown", ""))
        lines.append(extinf)
        lines.append(f"#EXTGRP:Predicted risk {tier} score={score}")
        lines.append(entry.url)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path


def _render_entry_extinf(entry: Any) -> str:
    try:
        import iptv_pipeline

        return iptv_pipeline.render_extinf(entry, rich=False)
    except Exception:
        title = getattr(entry, "title", "") or getattr(entry, "url", "")
        return f"#EXTINF:-1,{title}"
