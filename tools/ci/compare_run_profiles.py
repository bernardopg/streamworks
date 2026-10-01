"""Compara perfis locais sem somar subfases inclusivas ou recomendar workers."""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any


def summarize(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or payload.get("schema") != "streamworks-run-progress/v1"
    ):
        raise ValueError("schema de perfil inválido")
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    timings = payload.get("phase_timings", [])
    if not isinstance(timings, list):
        raise ValueError("phase_timings deve ser uma lista")
    for phase in timings:
        if not isinstance(phase, dict):
            raise ValueError("fase de perfil inválida")
        if phase.get("status") != "completed":
            continue
        if not isinstance(phase.get("stage"), str) or not phase["stage"]:
            raise ValueError("fase sem stage válido")
        elapsed = phase.get("elapsed_seconds")
        if (
            type(elapsed) not in (int, float)
            or not math.isfinite(elapsed)
            or elapsed < 0
        ):
            raise ValueError("fase sem duração finita não negativa")
        for counter in ("completed", "total"):
            value = phase.get(counter)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"contador de perfil inválido: {counter}")
        if (
            phase.get("completed") is not None
            and phase.get("total") is not None
            and phase["completed"] > phase["total"]
        ):
            raise ValueError("contador completed excede total")
        grouped[phase["stage"]].append(phase)
    count = payload.get("phase_timings_count", len(timings))
    if type(count) is not int or count < len(timings):
        raise ValueError("phase_timings_count inválido")
    metrics = (
        "elapsed_seconds",
        "cpu_seconds",
        "read_bytes",
        "write_bytes",
        "process_peak_rss_kib",
    )
    for phases in grouped.values():
        for phase in phases:
            for metric in metrics:
                value = phase.get(metric)
                if metric in phase and (
                    type(value) not in (int, float)
                    or not math.isfinite(value)
                    or value < 0
                ):
                    raise ValueError(f"métrica de perfil inválida: {metric}")
    return {
        "run_id": payload.get("run_id"),
        "attempt": payload.get("attempt", "0"),
        "status": payload.get("status"),
        "phase_timings_truncated": payload.get("phase_timings_truncated", False)
        is not False
        or count > len(timings),
        "excluded_phase_count": sum(
            phase.get("status") != "completed" for phase in timings
        ),
        "metrics_scope": "process_inclusive_nested_phases",
        "stages": {
            name: {
                "occurrences": len(phases),
                "work_items": [p.get("completed") for p in phases],
                **{
                    f"median_{metric}": median(values)
                    for metric in metrics
                    if (values := [p[metric] for p in phases if metric in p])
                },
            }
            for name, phases in sorted(grouped.items())
        },
    }


def compare(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    for stage in sorted(baseline["stages"].keys() & candidate["stages"].keys()):
        before, after = baseline["stages"][stage], candidate["stages"][stage]
        known_workload = bool(before["work_items"]) and all(
            v is not None for v in before["work_items"]
        )
        changes[stage] = {
            "same_observed_workload": known_workload
            and before["work_items"] == after["work_items"],
            "baseline_seconds": before["median_elapsed_seconds"],
            "candidate_seconds": after["median_elapsed_seconds"],
            "elapsed_delta_seconds": after["median_elapsed_seconds"]
            - before["median_elapsed_seconds"],
        }
    return {
        "baseline_run_id": baseline["run_id"],
        "candidate_run_id": candidate["run_id"],
        "baseline_attempt": baseline["attempt"],
        "candidate_attempt": candidate["attempt"],
        "baseline_only_stages": sorted(
            baseline["stages"].keys() - candidate["stages"].keys()
        ),
        "candidate_only_stages": sorted(
            candidate["stages"].keys() - baseline["stages"].keys()
        ),
        "stages": changes,
        "caveat": "Tempos inclusivos; não somar fases. Mesmo contador não prova equivalência dos artefatos, fontes ou egress. Pico RSS é do processo, não da fase.",
    }


def _read_run_report(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("manifesto de run deve ser um objeto")
    return payload


def comparison_evidence(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    baseline_run: dict[str, Any],
    candidate_run: dict[str, Any],
) -> dict[str, Any]:
    """Gate mínimo de evidência; não certifica equivalência funcional/causal."""
    checks: dict[str, bool] = {}
    for name, profile, run in (
        ("baseline", baseline, baseline_run),
        ("candidate", candidate, candidate_run),
    ):
        checks[f"{name}_run_id"] = (
            bool(profile["run_id"]) and run.get("run_id") == profile["run_id"]
        )
        attempt = str(profile["attempt"])
        checks[f"{name}_attempt"] = (
            attempt.isdecimal() and str(run.get("attempt", "unknown")) == attempt
        )
        checks[f"{name}_terminal"] = (
            run.get("status") == profile["status"] == "completed"
        )
        checks[f"{name}_complete_timings"] = (
            bool(profile["stages"])
            and not profile["phase_timings_truncated"]
            and profile["excluded_phase_count"] == 0
        )
        digest = run.get("image_digest")
        checks[f"{name}_image_known"] = isinstance(digest, str) and bool(
            re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", digest)
        )
    for field in ("preset", "run_kind", "config_hash", "egress_id"):
        before, after = baseline_run.get(field), candidate_run.get(field)
        checks[f"matching_{field}"] = (
            isinstance(before, str)
            and bool(before.strip())
            and before.strip().lower() != "unknown"
            and before == after
        )
    stages_before, stages_after = (
        baseline_run.get("stages"),
        candidate_run.get("stages"),
    )
    before = (
        stages_before.get("validate", {}) if isinstance(stages_before, dict) else {}
    )
    after = stages_after.get("validate", {}) if isinstance(stages_after, dict) else {}
    if not isinstance(before, dict):
        before = {}
    if not isinstance(after, dict):
        after = {}
    for field in ("input_sha256", "cohort_sha256"):
        digest = before.get(field)
        checks[f"matching_{field}"] = (
            isinstance(digest, str)
            and bool(re.fullmatch(r"[0-9a-f]{64}", digest))
            and digest == after.get(field)
        )
    checks["matching_auxiliary_mode"] = (
        type(before.get("include_auxiliary")) is bool
        and type(after.get("include_auxiliary")) is bool
        and before["include_auxiliary"] == after["include_auxiliary"]
    )
    # Cache reutilizado depende do estado anterior, ainda sem fingerprint próprio.
    checks["refresh_without_cache_reuse"] = (
        before.get("cache_mode") == after.get("cache_mode") == "refresh"
        and type(before.get("cache_hits")) is int
        and before["cache_hits"] == 0
        and type(after.get("cache_hits")) is int
        and after["cache_hits"] == 0
    )
    for field in ("workers", "timeout", "limit", "max_inflight"):
        value = before.get(field)
        checks[f"matching_{field}"] = (
            type(value) is int
            and value >= (0 if field == "limit" else 1)
            and type(after.get(field)) is int
            and value == after[field]
        )
    return {
        "compatible": all(checks.values()),
        "checks": checks,
        "blocked_by": sorted(key for key, value in checks.items() if not value),
        "scope": "validation_input_and_execution_context",
        "unverified": [
            "network_time_variation",
            "adaptive_history_state",
            "published_artifact_equivalence",
            "raw_merge_input_equivalence",
        ],
        "image_changed": str(baseline_run.get("image_digest")).removeprefix("sha256:")
        != str(candidate_run.get("image_digest")).removeprefix("sha256:"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--baseline-run-report", type=Path)
    parser.add_argument("--candidate-run-report", type=Path)
    parser.add_argument("--require-comparable", action="store_true")
    args = parser.parse_args()
    reports = (
        args.baseline_run_report is not None and args.candidate_run_report is not None
    )
    if bool(args.baseline_run_report) != bool(args.candidate_run_report):
        parser.error("forneça os dois manifestos de run")
    if (reports or args.require_comparable) and not args.baseline:
        parser.error("comparação requer --baseline")
    if args.require_comparable and not reports:
        parser.error("--require-comparable requer os dois manifestos de run")
    try:
        candidate = summarize(args.profile)
        baseline = summarize(args.baseline) if args.baseline else None
        result = compare(baseline, candidate) if baseline is not None else candidate
        if reports and baseline is not None:
            result["comparison_evidence"] = comparison_evidence(
                baseline,
                candidate,
                _read_run_report(args.baseline_run_report),
                _read_run_report(args.candidate_run_report),
            )
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.require_comparable and not result["comparison_evidence"]["compatible"]:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
