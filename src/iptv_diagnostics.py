"""Relatório de diagnóstico ponta a ponta com SLOs.

Consolida quatro fontes que antes precisavam ser lidas separadamente — trilha
de eventos (`logs/events/`), manifestos de execução do pipeline, ponteiro do
snapshot publicado e histórico de performance — em um único relatório
sanitizado. O objetivo declarado em M4-OBSERVABILITY é localizar em qual
camada está a falha (`process`, `api`, `contract`, `network`, `cache`,
`renderer`, `pipeline`) sem reproduzir o problema manualmente.

O relatório é seguro para anexar a issue ou MR: não contém URL de stream,
token, credencial nem conteúdo do usuário.
"""

from __future__ import annotations

import json
import os
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import iptv_events

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
REPORTS_DIR = DATA_DIR / "reports"
PLAYLISTS_DIR = ROOT / "playlists"
SLO_PATH = CONFIG_DIR / "slo.json"

REPORT_SCHEMA = "streamworks/diagnostics-report/v1"

# Buckets de localização da falha. A ordem é a de propagação: um problema de
# processo explica erros de API, que explicam falhas no renderer. O relatório
# aponta o primeiro bucket violado, não todos.
STAGES = ("process", "api", "contract", "network", "cache", "renderer", "pipeline")

DEFAULT_SLOS: dict[str, float] = {
    "boot_ready_ms_p95": 8000,
    "api_latency_ms_p95": 1500,
    "api_error_rate_pct": 2.0,
    "snapshot_bytes_max": 56 * 1024 * 1024,
    "backend_rss_mib_max": 1024,
    "android_sync_ms_p95": 45000,
    "renderer_error_rate_pct": 1.0,
    "pipeline_duration_ms_p95": 6 * 60 * 60 * 1000,
    "pipeline_success_rate_pct": 45.0,
}

# SLO -> bucket responsável, usado para a conclusão do relatório.
_SLO_STAGE = {
    "boot_ready_ms_p95": "process",
    "api_latency_ms_p95": "api",
    "api_error_rate_pct": "api",
    "snapshot_bytes_max": "contract",
    "backend_rss_mib_max": "process",
    "android_sync_ms_p95": "network",
    "renderer_error_rate_pct": "renderer",
    "pipeline_duration_ms_p95": "pipeline",
    "pipeline_success_rate_pct": "pipeline",
}

# SLOs em que valor maior é pior. Os demais são pisos (maior é melhor).
_UPPER_BOUND = frozenset(
    {
        "boot_ready_ms_p95",
        "api_latency_ms_p95",
        "api_error_rate_pct",
        "snapshot_bytes_max",
        "backend_rss_mib_max",
        "android_sync_ms_p95",
        "renderer_error_rate_pct",
        "pipeline_duration_ms_p95",
    }
)


def load_slos(path: Path | None = None) -> dict[str, float]:
    """Defaults do código, sobrescritos por config/slo.json e por ambiente.

    `IPTV_SLO_<NOME>` permite apertar um limite em canário sem editar arquivo.
    """
    slos = dict(DEFAULT_SLOS)
    target = path or SLO_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in slos and isinstance(value, int | float):
                slos[key] = float(value)
    for key in list(slos):
        override = os.environ.get(f"IPTV_SLO_{key.upper()}")
        if override:
            try:
                slos[key] = float(override)
            except ValueError:
                continue
    return slos


@dataclass
class SloResult:
    name: str
    stage: str
    budget: float
    measured: float | None
    samples: int
    ok: bool
    comparison: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "stage": self.stage,
            "budget": self.budget,
            "measured": self.measured,
            "samples": self.samples,
            "ok": self.ok,
            "comparison": self.comparison,
        }


@dataclass
class StageReport:
    name: str
    metrics: dict[str, Any] = field(default_factory=dict)
    findings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"metrics": self.metrics, "findings": self.findings}


def percentile(values: list[float], pct: float) -> float | None:
    """Percentil por interpolação linear; `None` para amostra vazia."""
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 3)
    ordered = sorted(values)
    rank = (len(ordered) - 1) * (pct / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 3)


def _durations(records: list[dict[str, Any]]) -> list[float]:
    out: list[float] = []
    for record in records:
        value = record.get("duration_ms")
        if isinstance(value, int | float):
            out.append(float(value))
    return out


def _rate_pct(failures: int, total: int) -> float | None:
    if total <= 0:
        return None
    return round(failures * 100.0 / total, 3)


def _stage_records(events: list[dict[str, Any]], stage: str) -> list[dict[str, Any]]:
    return [record for record in events if record.get("stage") == stage]


def _failures(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if record.get("ok") is False]


def build_process_stage(events: list[dict[str, Any]]) -> StageReport:
    report = StageReport("process")
    records = _stage_records(events, "process")
    boots = [r for r in records if r.get("event") == "boot_ready"]
    durations = _durations(boots)
    report.metrics = {
        "boots": len(boots),
        "boot_ready_ms_p50": percentile(durations, 50),
        "boot_ready_ms_p95": percentile(durations, 95),
        "backend_restarts": sum(1 for r in records if r.get("event") == "backend_exit"),
        "rss_mib_max": max(
            (
                float(r["rss_mib"])
                for r in records
                if isinstance(r.get("rss_mib"), int | float)
            ),
            default=None,
        ),
        "boot_ids": sorted(
            {str(r.get("boot_id", "")) for r in records if r.get("boot_id")}
        ),
    }
    for record in _failures(records):
        report.findings.append(
            f"{record.get('event')} falhou em {record.get('ts')}: {record.get('error', 'sem detalhe')}"
        )
    return report


def build_api_stage(events: list[dict[str, Any]]) -> StageReport:
    report = StageReport("api")
    records = _stage_records(events, "api")
    durations = _durations(records)
    failures = _failures(records)
    by_endpoint: dict[str, dict[str, Any]] = {}
    for record in records:
        endpoint = str(record.get("path") or record.get("event") or "desconhecido")
        bucket = by_endpoint.setdefault(
            endpoint, {"requests": 0, "failures": 0, "durations": []}
        )
        bucket["requests"] += 1
        if record.get("ok") is False:
            bucket["failures"] += 1
        value = record.get("duration_ms")
        if isinstance(value, int | float):
            bucket["durations"].append(float(value))
    endpoints = {
        name: {
            "requests": data["requests"],
            "failures": data["failures"],
            "latency_ms_p50": percentile(data["durations"], 50),
            "latency_ms_p95": percentile(data["durations"], 95),
        }
        for name, data in sorted(by_endpoint.items())
    }
    report.metrics = {
        "requests": len(records),
        "failures": len(failures),
        "error_rate_pct": _rate_pct(len(failures), len(records)),
        "latency_ms_p50": percentile(durations, 50),
        "latency_ms_p95": percentile(durations, 95),
        "endpoints": endpoints,
    }
    for name, data in endpoints.items():
        if data["failures"]:
            report.findings.append(
                f"{name}: {data['failures']} de {data['requests']} requisições falharam"
            )
    return report


def build_contract_stage(events: list[dict[str, Any]]) -> StageReport:
    report = StageReport("contract")
    records = _stage_records(events, "contract")
    rejections = [r for r in records if r.get("ok") is False]
    # O tamanho real servido é o que o cliente precisa engolir; o manifesto em
    # disco só conhece os artefatos do pipeline, não o payload HTTP.
    served = [
        int(r.get("bytes") or 0)
        for r in events
        if r.get("stage") == "api"
        and r.get("status") == 200
        and str(r.get("path") or "").startswith(("/api/catalog", "/api/catalog-v2"))
        and isinstance(r.get("bytes"), int | float)
    ]
    report.metrics = {
        "checks": len(records),
        "rejections": len(rejections),
        "served_payloads": len(served),
        "served_bytes_max": max(served) if served else None,
        "versions": sorted(
            {str(r.get("contract", "")) for r in records if r.get("contract")}
        ),
    }
    for record in rejections:
        report.findings.append(
            f"contrato recusado ({record.get('contract', 'desconhecido')}): "
            f"{record.get('reason', 'sem motivo declarado')}"
        )
    return report


def sync_spans(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reconstrói cada sync de catálogo a partir do correlation ID.

    Um sync v2 é um manifesto seguido de N chunks, todos carregando o mesmo
    `X-Streamworks-Correlation-ID`. Somar as requisições daquele ID dá a
    duração e o volume do sync inteiro sem exigir telemetria do cliente — o
    que também evita que o aparelho envie qualquer dado do usuário de volta.
    """
    by_correlation: dict[str, list[dict[str, Any]]] = {}
    for record in events:
        if record.get("stage") != "api":
            continue
        path = str(record.get("path") or "")
        if not path.startswith(("/api/catalog", "/api/catalog-v2")):
            continue
        correlation = str(record.get("correlation_id") or "")
        if not correlation:
            continue
        by_correlation.setdefault(correlation, []).append(record)
    spans: list[dict[str, Any]] = []
    for correlation, records in sorted(by_correlation.items()):
        durations = _durations(records)
        clients = {str(r.get("client") or "") for r in records}
        spans.append(
            {
                "correlation_id": correlation,
                "requests": len(records),
                "duration_ms": round(sum(durations), 3),
                "failures": len(_failures(records)),
                "client": sorted(c for c in clients if c) or ["unknown"],
                "not_modified": sum(1 for r in records if r.get("status") == 304),
            }
        )
    return spans


def build_network_stage(events: list[dict[str, Any]]) -> StageReport:
    report = StageReport("network")
    explicit = _stage_records(events, "network")
    spans = sync_spans(events)
    durations = [float(span["duration_ms"]) for span in spans]
    durations.extend(
        _durations([r for r in explicit if str(r.get("event", "")).startswith("sync")])
    )
    failures = _failures(explicit)
    report.metrics = {
        "transfers": len(explicit) + len(spans),
        "sync_spans": len(spans),
        "failures": len(failures) + sum(1 for span in spans if span["failures"]),
        "sync_ms_p50": percentile(durations, 50),
        "sync_ms_p95": percentile(durations, 95),
        "bytes_total": sum(
            int(r.get("bytes", 0))
            for r in explicit
            if isinstance(r.get("bytes"), int | float)
        ),
        "by_client": sorted({client for span in spans for client in span["client"]}),
    }
    for record in failures:
        report.findings.append(
            f"transferência {record.get('event')} falhou: {record.get('error', 'sem detalhe')}"
        )
    for span in spans:
        if span["failures"]:
            report.findings.append(
                f"sync {span['correlation_id']} teve {span['failures']} de "
                f"{span['requests']} requisições com erro"
            )
    return report


def build_cache_stage(events: list[dict[str, Any]]) -> StageReport:
    report = StageReport("cache")
    explicit = _stage_records(events, "cache")
    hits = sum(1 for r in explicit if r.get("event") == "hit")
    misses = sum(1 for r in explicit if r.get("event") == "miss")
    # 304 no catálogo é acerto de cache do cliente: o manifesto não mudou e
    # nenhum chunk trafegou. 200 no mesmo caminho é uma transferência real.
    for record in events:
        if record.get("stage") != "api":
            continue
        path = str(record.get("path") or "")
        if not path.startswith(("/api/catalog", "/api/catalog-v2")):
            continue
        if record.get("status") == 304:
            hits += 1
        elif record.get("status") == 200:
            misses += 1
    total = hits + misses
    report.metrics = {
        "hits": hits,
        "misses": misses,
        "hit_rate_pct": _rate_pct(hits, total),
        "invalidations": sum(1 for r in explicit if r.get("event") == "invalidate"),
    }
    if total >= 10 and hits == 0:
        report.findings.append(
            "nenhum 304 de catálogo na janela: ETag ou ponteiro pode estar mudando a cada request"
        )
    return report


def build_renderer_stage(events: list[dict[str, Any]]) -> StageReport:
    report = StageReport("renderer")
    records = _stage_records(events, "renderer")
    failures = _failures(records)
    report.metrics = {
        "events": len(records),
        "errors": len(failures),
        "error_rate_pct": _rate_pct(len(failures), len(records)),
    }
    for record in failures[:10]:
        report.findings.append(
            f"renderer {record.get('event')}: {record.get('error', 'sem detalhe')}"
        )
    return report


def _run_manifests(
    limit: int = 5, since: datetime | None = None
) -> list[dict[str, Any]]:
    """Manifestos mais recentes, restritos à janela do relatório.

    Sem o corte por janela, uma execução morta há semanas (SIGKILL não roda o
    fechamento do manifesto) marcaria todo relatório futuro como degradado.
    """
    if not REPORTS_DIR.is_dir():
        return []
    files = sorted(
        REPORTS_DIR.glob("*/run-*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    manifests: list[dict[str, Any]] = []
    for file in files[: limit * 4]:
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or not data.get("stages"):
            continue
        if since is not None:
            started = iptv_events._parse_ts(data.get("started_at"))
            if started is None or started < since:
                continue
        manifests.append(data)
        if len(manifests) >= limit:
            break
    return manifests


def build_pipeline_stage(
    manifests: list[dict[str, Any]] | None = None, since: datetime | None = None
) -> StageReport:
    report = StageReport("pipeline")
    runs = _run_manifests(since=since) if manifests is None else manifests
    durations: list[float] = []
    rates: list[float] = []
    summaries: list[dict[str, Any]] = []
    daily_runs = 0
    for manifest in runs:
        stages = manifest.get("stages")
        if not isinstance(stages, dict):
            continue
        run_type = str(manifest.get("run_type") or "")
        if run_type not in {"daily", "full", "partial"}:
            stage_names = set(stages)
            fetch = stages.get("fetch")
            validate = stages.get("validate")
            exhaustive = (
                isinstance(fetch, dict) and fetch.get("backoff_enabled") is False
            ) or (
                stage_names == {"validate"}
                and isinstance(validate, dict)
                and validate.get("cache_hits") == 0
            )
            run_type = (
                "full"
                if exhaustive
                else "daily"
                if stage_names & {"fetch", "merge", "normalize", "validate"}
                else "partial"
            )
        daily = run_type == "daily"
        daily_runs += int(daily)
        started = iptv_events._parse_ts(manifest.get("started_at"))
        finished = iptv_events._parse_ts(manifest.get("finished_at"))
        duration_ms = None
        if started and finished:
            duration_ms = (finished - started).total_seconds() * 1000
            if daily:
                durations.append(duration_ms)
        validate = stages.get("validate")
        rate = None
        if isinstance(validate, dict):
            value = validate.get("tested_success_rate")
            if isinstance(value, int | float):
                rate = float(value)
                if daily:
                    rates.append(rate)
        summaries.append(
            {
                "run_id": manifest.get("run_id"),
                "run_type": run_type,
                "status": manifest.get("status"),
                "stages": sorted(stages),
                "duration_ms": round(duration_ms, 3) if duration_ms else None,
                "tested_success_rate": rate,
            }
        )
        if manifest.get("status") not in {"completed", None}:
            report.findings.append(
                f"execução {manifest.get('run_id')} terminou como {manifest.get('status')}"
            )
    report.metrics = {
        "runs": daily_runs,
        "observed_runs": len(summaries),
        "duration_ms_p95": percentile(durations, 95),
        "tested_success_rate_last": rates[0] if rates else None,
        "tested_success_rate_mean": (
            round(statistics.fmean(rates), 3) if rates else None
        ),
        "recent": summaries,
    }
    return report


def snapshot_facts() -> dict[str, Any]:
    """Estado do ponteiro publicado, sem revelar caminhos privados."""
    pointer = PLAYLISTS_DIR / "current.json"
    facts: dict[str, Any] = {"pointer_present": pointer.is_file()}
    if not pointer.is_file():
        return facts
    try:
        data = json.loads(pointer.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        facts["pointer_readable"] = False
        return facts
    facts["pointer_readable"] = True
    if not isinstance(data, dict):
        return facts
    facts["run_id"] = data.get("run_id")
    facts["previous_run_id"] = data.get("previous_run_id")
    facts["generated_at"] = data.get("started_at") or data.get("generated_at")
    facts["rolled_back_at"] = data.get("rolled_back_at")
    hashes = data.get("sha256")
    if isinstance(hashes, dict):
        facts["snapshot_files"] = len(hashes)
    # `snapshot` aponta para o diretório de origem, que no droplet é absoluto;
    # localmente só existe se o run foi publicado nesta máquina.
    snapshot_dir = PLAYLISTS_DIR / "snapshots" / str(facts.get("run_id") or "")
    if not snapshot_dir.is_dir():
        facts["snapshot_local"] = False
        return facts
    facts["snapshot_local"] = True
    # Bytes dos artefatos em disco, informativo: o orçamento de contrato mede
    # o payload HTTP servido, que é outra coisa.
    facts["artifacts_bytes"] = sum(
        file.stat().st_size for file in snapshot_dir.rglob("*") if file.is_file()
    )
    return facts


def evaluate_slos(
    stages: dict[str, StageReport],
    slos: dict[str, float],
) -> list[SloResult]:
    measurements: dict[str, tuple[float | None, int]] = {
        "boot_ready_ms_p95": (
            stages["process"].metrics.get("boot_ready_ms_p95"),
            int(stages["process"].metrics.get("boots") or 0),
        ),
        "api_latency_ms_p95": (
            stages["api"].metrics.get("latency_ms_p95"),
            int(stages["api"].metrics.get("requests") or 0),
        ),
        "api_error_rate_pct": (
            stages["api"].metrics.get("error_rate_pct"),
            int(stages["api"].metrics.get("requests") or 0),
        ),
        "snapshot_bytes_max": (
            stages["contract"].metrics.get("served_bytes_max"),
            int(stages["contract"].metrics.get("served_payloads") or 0),
        ),
        "backend_rss_mib_max": (
            stages["process"].metrics.get("rss_mib_max"),
            1 if stages["process"].metrics.get("rss_mib_max") is not None else 0,
        ),
        "android_sync_ms_p95": (
            stages["network"].metrics.get("sync_ms_p95"),
            int(stages["network"].metrics.get("transfers") or 0),
        ),
        "renderer_error_rate_pct": (
            stages["renderer"].metrics.get("error_rate_pct"),
            int(stages["renderer"].metrics.get("events") or 0),
        ),
        "pipeline_duration_ms_p95": (
            stages["pipeline"].metrics.get("duration_ms_p95"),
            int(stages["pipeline"].metrics.get("runs") or 0),
        ),
        "pipeline_success_rate_pct": (
            stages["pipeline"].metrics.get("tested_success_rate_last"),
            int(stages["pipeline"].metrics.get("runs") or 0),
        ),
    }
    results: list[SloResult] = []
    for name, budget in sorted(slos.items()):
        measured, samples = measurements.get(name, (None, 0))
        upper = name in _UPPER_BOUND
        value = float(measured) if isinstance(measured, int | float) else None
        # Sem amostra não há violação: um relatório de janela vazia não pode
        # reprovar um canário por falta de tráfego.
        if value is None:
            ok = True
        elif upper:
            ok = value <= budget
        else:
            ok = value >= budget
        results.append(
            SloResult(
                name=name,
                stage=_SLO_STAGE.get(name, "process"),
                budget=budget,
                measured=value,
                samples=samples,
                ok=ok,
                comparison="<=" if upper else ">=",
            )
        )
    return results


def locate_failure(
    stages: dict[str, StageReport], slo_results: list[SloResult]
) -> dict[str, Any]:
    """Primeiro bucket com violação, seguindo a ordem de propagação."""
    violated = {result.stage for result in slo_results if not result.ok}
    # A ordem dos estágios vem antes do tipo de sintoma: um backend que não
    # subiu explica o erro de API que explica o erro no renderer. Priorizar SLO
    # sobre evento apontaria o sintoma mais barulhento, não a causa.
    for stage in STAGES:
        if stage in violated:
            reasons = [r.name for r in slo_results if not r.ok and r.stage == stage]
            return {
                "stage": stage,
                "reason": "slo_violado",
                "details": sorted(reasons),
            }
        findings = stages[stage].findings if stage in stages else []
        if findings:
            return {
                "stage": stage,
                "reason": "evento_de_falha",
                "details": findings[:3],
            }
    return {"stage": None, "reason": "saudavel", "details": []}


def build_report(
    *,
    days: int = 1,
    since: datetime | None = None,
    events_path: Path | None = None,
    slo_path: Path | None = None,
    manifests: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    window_start = since or (datetime.now(timezone.utc) - timedelta(days=max(days, 1)))
    events = list(iptv_events.read_events(days=days, since=since, path=events_path))
    stages = {
        "process": build_process_stage(events),
        "api": build_api_stage(events),
        "contract": build_contract_stage(events),
        "network": build_network_stage(events),
        "cache": build_cache_stage(events),
        "renderer": build_renderer_stage(events),
        "pipeline": build_pipeline_stage(manifests, since=window_start),
    }
    snapshot = snapshot_facts()
    slos = load_slos(slo_path)
    results = evaluate_slos(stages, slos)
    return {
        "schema": REPORT_SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window": {
            "days": days,
            "since": window_start.isoformat(timespec="seconds"),
            "events": len(events),
            "boot_ids": stages["process"].metrics.get("boot_ids", []),
        },
        "healthy": all(result.ok for result in results)
        and not any(stage.findings for stage in stages.values()),
        "localization": locate_failure(stages, results),
        "slos": [result.as_dict() for result in results],
        "stages": {name: stage.as_dict() for name, stage in stages.items()},
        "snapshot": snapshot,
    }


def format_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    window = report.get("window", {})
    lines.append(
        f"StreamWorks — diagnóstico ponta a ponta ({report.get('generated_at')})"
    )
    lines.append(
        f"janela: {window.get('days')} dia(s) desde {window.get('since')} · "
        f"{window.get('events')} eventos · {len(window.get('boot_ids') or [])} boot(s)"
    )
    localization = report.get("localization", {})
    if report.get("healthy"):
        lines.append("estado: saudável — nenhum SLO violado e nenhum evento de falha")
    else:
        details = ", ".join(str(item) for item in localization.get("details", []))
        lines.append(
            f"estado: DEGRADADO — falha localizada em '{localization.get('stage')}' "
            f"({localization.get('reason')}): {details}"
        )
    lines.append("")
    lines.append("SLOs:")
    for slo in report.get("slos", []):
        measured = slo.get("measured")
        shown = "sem amostra" if measured is None else f"{measured:g}"
        mark = "ok " if slo.get("ok") else "FALHA"
        lines.append(
            f"  [{mark}] {slo['name']:<26} {shown:>14} {slo['comparison']} "
            f"{slo['budget']:g}  (n={slo['samples']}, {slo['stage']})"
        )
    lines.append("")
    lines.append("Estágios:")
    for name in STAGES:
        stage = report.get("stages", {}).get(name, {})
        metrics = stage.get("metrics", {})
        compact = {
            key: value
            for key, value in metrics.items()
            if not isinstance(value, dict | list) and value is not None
        }
        rendered = ", ".join(f"{key}={value}" for key, value in compact.items())
        lines.append(f"  {name}: {rendered or 'sem dados'}")
        for finding in stage.get("findings", [])[:5]:
            lines.append(f"    ! {finding}")
    snapshot = report.get("snapshot", {})
    if snapshot.get("run_id"):
        lines.append("")
        lines.append(
            f"snapshot publicado: run {snapshot.get('run_id')} "
            f"({snapshot.get('snapshot_files', '?')} arquivos, "
            f"anterior {snapshot.get('previous_run_id') or 'nenhum'})"
        )
    return "\n".join(lines)
