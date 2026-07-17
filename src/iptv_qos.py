#!/usr/bin/env python3
"""QoS clustering de streams (P4-FEAT-019).

Agrupa streams *válidos* por qualidade de serviço observada — latência ativa,
disponibilidade histórica (presença nas últimas playlists funcionais arquivadas)
e confiabilidade do host na rodada atual — e os classifica em *tiers* determinísticos
(excellent / good / marginal / poor). Também recomenda o melhor stream por canal
quando há duplicatas (mesmo tvg-id / título), permitindo montar playlists enxutas
priorizando QoS.

Princípios de projeto (alinhados ao restante do workspace):
  - **Stdlib-only.** Sem numpy/sklearn. Clustering por bucketização de quantis +
    thresholds fixos; 100% reprodutível e auditável.
  - **Puro.** Sem I/O de usuário, sem dependências de GUI. Recebe os dados já
    coletados pela validação e devolve dicionários serializáveis em JSON.
  - **Monkeypatch-friendly.** `reports_dir`/`archive_dir` resolvidos via parâmetro
    (com fallback tardio para as globais do pipeline), nunca no tempo de definição.
  - **Best-effort.** Falhas de I/O em histórico degradam graciosamente (avail=0),
    nunca propagam exceção para a validação.

Saídas principais (`build_qos_report`):
  {
    "today": "2026-05-28",
    "scored": 9211,                 # streams válidos pontuados
    "with_latency": 1843,           # quantos tinham latência medida
    "tiers": {"excellent": 102, "good": 880, "marginal": 5120, "poor": 3109},
    "latency_stats": {"min","p50","p90","max","mean"} (ms) | {},
    "tier_thresholds": {"excellent": 80.0, "good": 60.0, "marginal": 35.0},
    "streams": [ {url,title,source,host,latency_ms,availability,
                  host_reliability,qos_score,tier}, ... ],  # ordenado por score desc
    "recommendations": [ {channel,best_url,qos_score,tier,alternatives}, ... ],
  }
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from iptv_catalog import ambiguous_tvg_ids, resolve_channel_identity

# Janela histórica (dias) usada p/ estimar disponibilidade a partir das
# playlists funcionais arquivadas.
QOS_HISTORY_DAYS = 14

# Pesos do score composto (somam 1.0). Latência tem peso menor que
# disponibilidade porque presença histórica é sinal mais forte de QoS real.
W_AVAILABILITY = 0.45
W_LATENCY = 0.30
W_HOST = 0.25

# Latência (ms) mapeada linearmente p/ [0,100]: <=LAT_BEST => 100, >=LAT_WORST => 0.
LAT_BEST_MS = 250.0
LAT_WORST_MS = 8000.0

# Thresholds de tier sobre o score composto [0,100]. Bucketização determinística.
TIER_EXCELLENT = 80.0
TIER_GOOD = 60.0
TIER_MARGINAL = 35.0


# ────────────────────────────────────────────────── helpers internos ──


def _pipeline_globals() -> tuple[Path, Path]:
    """Resolve REPORTS_DIR e ARCHIVE_DIR do pipeline em tempo de chamada.

    Importação tardia + resolução tardia preservam o contrato monkeypatch:
    testes podem repatchar essas globais sem afetar defaults capturados.
    """
    import iptv_pipeline

    return iptv_pipeline.REPORTS_DIR, iptv_pipeline.ARCHIVE_DIR


def _latency_score(latency_ms: float | None) -> float | None:
    """Mapeia latência (ms) p/ [0,100]; None quando não medida."""
    if latency_ms is None:
        return None
    if latency_ms <= LAT_BEST_MS:
        return 100.0
    if latency_ms >= LAT_WORST_MS:
        return 0.0
    span = LAT_WORST_MS - LAT_BEST_MS
    return round((1.0 - (latency_ms - LAT_BEST_MS) / span) * 100.0, 2)


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Percentil por interpolação linear; `sorted_values` deve estar ordenado."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = rank - lo
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac


def _normalize_channel_key(
    title: str,
    attrs: dict[str, str],
    *,
    source_group: str = "",
    source: str = "",
    ambiguous_ids: set[str] | None = None,
) -> str:
    """Compatibilidade: devolve apenas a chave do resolvedor compartilhado P1."""
    return resolve_channel_identity(
        title,
        attrs,
        source_group_raw=source_group,
        source=source,
        ambiguous_ids=ambiguous_ids,
    ).key


def _load_historical_urls(archive_dir: Path, today: str, days: int) -> list[set[str]]:
    """Lê URLs das últimas `days` playlists funcionais arquivadas (excluindo hoje).

    Retorna uma lista de conjuntos de URLs (um por dia que existir). Falhas de I/O
    em um dia específico são ignoradas (degradação graciosa).
    """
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


# ────────────────────────────────────────────────── API pública ──


def build_qos_report(
    today: str,
    results: Iterable[tuple[Any, bool, str]],
    latency_map: dict[str, float],
    reports_dir: Path | None = None,
    archive_dir: Path | None = None,
    history_days: int = QOS_HISTORY_DAYS,
) -> dict[str, Any]:
    """Computa features de QoS, classifica em tiers e recomenda streams por canal.

    Args:
        today: data ISO (YYYY-MM-DD) da rodada de validação.
        results: iterável de `(Entry, ok, detail)` da validação; só `ok=True` é pontuado.
        latency_map: latência observada (ms) por URL.
        reports_dir / archive_dir: diretórios; resolvidos do pipeline se None.
        history_days: janela histórica p/ disponibilidade.

    Returns:
        Dicionário serializável (ver docstring do módulo).
    """
    if reports_dir is None or archive_dir is None:
        pipe_reports, pipe_archive = _pipeline_globals()
        reports_dir = reports_dir or pipe_reports
        archive_dir = archive_dir or pipe_archive

    # 1) Materializa streams válidos e confiabilidade por host (rodada atual).
    materialized = list(results)
    valid_entries: list[Any] = []
    host_total: dict[str, int] = {}
    host_ok: dict[str, int] = {}
    for entry, ok, _detail in materialized:
        host = urlparse(entry.url).hostname or ""
        host_total[host] = host_total.get(host, 0) + 1
        if ok:
            host_ok[host] = host_ok.get(host, 0) + 1
            valid_entries.append(entry)

    host_reliability: dict[str, float] = {}
    for host, total in host_total.items():
        host_reliability[host] = round((host_ok.get(host, 0) / total) * 100.0, 2)

    # 2) Disponibilidade histórica por URL.
    history = _load_historical_urls(archive_dir, today, history_days)
    history_count = len(history)
    ambiguous_ids = ambiguous_tvg_ids(valid_entries)

    def availability(url: str) -> float:
        if history_count == 0:
            # Sem histórico: não penaliza nem premia; usa neutro 50.
            return 50.0
        present = sum(1 for day_urls in history if url in day_urls)
        return round((present / history_count) * 100.0, 2)

    # 3) Score composto por stream.
    latency_values: list[float] = []
    streams: list[dict[str, Any]] = []
    for entry in valid_entries:
        host = urlparse(entry.url).hostname or ""
        lat = latency_map.get(entry.url)
        if lat is not None:
            latency_values.append(lat)
        lat_score = _latency_score(lat)
        avail = availability(entry.url)
        host_rel = host_reliability.get(host, 0.0)

        # Latência ausente: redistribui seu peso proporcionalmente entre os
        # outros dois sinais (mantém score em [0,100] sem viés de "0 latência").
        if lat_score is None:
            denom = W_AVAILABILITY + W_HOST
            score = (avail * W_AVAILABILITY + host_rel * W_HOST) / denom
        else:
            score = avail * W_AVAILABILITY + lat_score * W_LATENCY + host_rel * W_HOST
        score = round(score, 2)

        identity = resolve_channel_identity(
            entry.title,
            entry.attrs,
            source_group_raw=getattr(entry, "source_group", ""),
            source=getattr(entry, "source", ""),
            ambiguous_ids=ambiguous_ids,
        )
        streams.append(
            {
                "url": entry.url,
                "title": entry.title,
                "source": entry.source,
                "host": host,
                "latency_ms": lat,
                "availability": avail,
                "host_reliability": host_rel,
                "qos_score": score,
                "tier": _tier_for(score),
                "channel": identity.key,
                "channel_strategy": identity.strategy,
                "channel_confidence": identity.confidence,
                "channel_reason": identity.reason,
            }
        )

    streams.sort(key=lambda s: (-s["qos_score"], s["title"].lower(), s["url"]))

    # 4) Estatísticas de latência.
    latency_stats: dict[str, float] = {}
    if latency_values:
        latency_values.sort()
        latency_stats = {
            "min": round(latency_values[0], 2),
            "p50": round(_percentile(latency_values, 50), 2),
            "p90": round(_percentile(latency_values, 90), 2),
            "max": round(latency_values[-1], 2),
            "mean": round(sum(latency_values) / len(latency_values), 2),
        }

    # 5) Contagem por tier.
    tiers: dict[str, int] = {"excellent": 0, "good": 0, "marginal": 0, "poor": 0}
    for s in streams:
        tiers[s["tier"]] += 1

    # 6) Recomendações: melhor stream por canal (dedup).
    recommendations = _recommend_best_per_channel(streams)

    return {
        "today": today,
        "scored": len(streams),
        "with_latency": len(latency_values),
        "history_days_used": history_count,
        "tiers": tiers,
        "latency_stats": latency_stats,
        "tier_thresholds": {
            "excellent": TIER_EXCELLENT,
            "good": TIER_GOOD,
            "marginal": TIER_MARGINAL,
        },
        "weights": {
            "availability": W_AVAILABILITY,
            "latency": W_LATENCY,
            "host_reliability": W_HOST,
        },
        "streams": streams,
        "recommendations": recommendations,
        "ambiguous_tvg_ids": sorted(ambiguous_ids),
        "ambiguous_tvg_ids_count": len(ambiguous_ids),
    }


def _tier_for(score: float) -> str:
    """Bucketiza score [0,100] em tier determinístico."""
    if score >= TIER_EXCELLENT:
        return "excellent"
    if score >= TIER_GOOD:
        return "good"
    if score >= TIER_MARGINAL:
        return "marginal"
    return "poor"


def _recommend_best_per_channel(streams: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Para cada canal (chave normalizada), recomenda o stream de maior QoS.

    `streams` deve vir ordenado por score desc; assim o primeiro visto por canal
    já é o melhor. Alternativas (até 4) preservam a ordem de qualidade.
    """
    by_channel: dict[str, list[dict[str, Any]]] = {}
    for s in streams:
        by_channel.setdefault(s["channel"], []).append(s)

    recs: list[dict[str, Any]] = []
    for channel, members in by_channel.items():
        # members herda ordenação global (score desc) pois streams já está ordenado
        best = members[0]
        recs.append(
            {
                "channel": channel,
                "title": best["title"],
                "best_url": best["url"],
                "qos_score": best["qos_score"],
                "tier": best["tier"],
                "candidates": len(members),
                "alternatives": [m["url"] for m in members[1:5]],
            }
        )
    recs.sort(key=lambda r: (-r["qos_score"], r["title"].lower()))
    return recs


def load_qos_report(today: str, reports_dir: Path | None = None) -> dict[str, Any]:
    """Carrega `data/reports/<today>/qos.json` se existir; senão {}."""
    if reports_dir is None:
        reports_dir, _ = _pipeline_globals()
    path = reports_dir / today / "qos.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_qos_report(
    report: dict[str, Any], today: str, reports_dir: Path | None = None
) -> Path:
    """Serializa o relatório de QoS em `data/reports/<today>/qos.json`."""
    if reports_dir is None:
        reports_dir, _ = _pipeline_globals()
    out_dir = reports_dir / today
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "qos.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_qos_playlist(
    report: dict[str, Any],
    results: Iterable[tuple[Any, bool, str]],
    output_path: Path,
    run_id: str = "",
) -> Path:
    """Escreve playlist M3U deduplicada com o melhor stream por canal.

    Usa `report["recommendations"]` como fonte de verdade de ordenação/seleção e
    reaproveita a `Entry` original da validação para preservar metadados EXTINF.
    Streams inválidos ou ausentes nas recomendações são ignorados.
    """
    recommendations = report.get("recommendations") or []
    best_urls: list[str] = []
    score_by_url: dict[str, tuple[Any, Any]] = {}
    for rec in recommendations:
        if not isinstance(rec, dict):
            continue
        url = str(rec.get("best_url") or "").strip()
        if not url:
            continue
        best_urls.append(url)
        score_by_url[url] = (rec.get("tier", "unknown"), rec.get("qos_score", ""))

    valid_entries: dict[str, Any] = {}
    for entry, ok, _detail in results:
        if ok and entry.url not in valid_entries:
            valid_entries[entry.url] = entry

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    if run_id:
        lines.append(f"# RUN_ID: {run_id}")
    for url in best_urls:
        entry = valid_entries.get(url)
        if entry is None:
            continue
        tier, score = score_by_url.get(url, ("unknown", ""))
        extinf = entry.raw_extinf.strip() or _render_entry_extinf(entry)
        lines.append(extinf)
        lines.append(f"#EXTGRP:QoS {tier} score={score}")
        lines.append(entry.url)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path


def _render_entry_extinf(entry: Any) -> str:
    """Renderiza EXTINF via pipeline com fallback mínimo para evitar acoplamento forte."""
    try:
        import iptv_pipeline

        return iptv_pipeline.render_extinf(entry, rich=False)
    except Exception:
        title = getattr(entry, "title", "") or getattr(entry, "url", "")
        return f"#EXTINF:-1,{title}"
