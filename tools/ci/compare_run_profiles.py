"""Compara perfis locais sem somar subfases inclusivas ou recomendar workers."""

from __future__ import annotations

import argparse
import json
import math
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
        grouped[phase["stage"]].append(phase)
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    try:
        candidate = summarize(args.profile)
        result = (
            compare(summarize(args.baseline), candidate) if args.baseline else candidate
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
