#!/usr/bin/env python3
"""Junta o Macrobenchmark da noite ao histórico e reprova regressão.

Lê o `benchmarkData.json` de `results/`, acrescenta a execução ao
`history.json` recebido da anterior, imprime a tabela em Markdown (o workflow
a manda para o resumo do job) e sai com 1 quando uma medida passa do limite.

O limite é a mediana das últimas execuções mais a tolerância, e nunca passa do
teto absoluto. Com menos de `MIN_RUNS` execuções anteriores vale só o teto.
A execução reprovada também entra no histórico: uma noite ruim não move a
mediana, e uma mudança de patamar aceita (imagem do runner, versão do
emulador) deixa de reprovar quando vira a maioria da janela.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

WINDOW = 10
MIN_RUNS = 5
TABLE_ROWS = 14


class Metric(NamedTuple):
    key: str
    label: str
    case: str
    section: str
    name: str
    stat: str
    ceiling: float
    tolerance: float


# A tolerância é o dobro do maior desvio sobre a mediana em oito execuções do
# mesmo app (+33% e +45%). As medições estão em
# docs/platforms/android-benchmarks.md ("Histórico e regressão").
METRICS = (
    Metric(
        "cold_start_ms",
        "Abertura a frio (mediana)",
        "coldStart",
        "metrics",
        "timeToInitialDisplayMs",
        "median",
        ceiling=6000,
        tolerance=0.65,
    ),
    Metric(
        "scroll_cpu_p90_ms",
        "CPU por quadro na rolagem (p90)",
        "scroll",
        "sampledMetrics",
        "frameDurationCpuMs",
        "P90",
        ceiling=250,
        tolerance=0.90,
    ),
)


def read_report(results: Path) -> dict[str, float]:
    """Medidas da execução. Relatório ausente, repetido ou zerado é erro."""
    (report,) = results.rglob("*benchmarkData.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    cases = {case["name"]: case for case in data["benchmarks"]}
    values = {}
    for metric in METRICS:
        value = float(cases[metric.case][metric.section][metric.name][metric.stat])
        if not value > 0:
            raise ValueError(f"{metric.case} {metric.name} sem medição: {value}")
        values[metric.key] = value
    return values


def cpu_model(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
    """Processador do runner, só para ler a tabela.

    Não separa o histórico: o mesmo modelo já mediu de 987 a 1.410 ms.
    """
    for line in cpuinfo.read_text(encoding="utf-8").splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return "?"


def limit_for(metric: Metric, previous: list[dict[str, Any]]) -> tuple[float, str]:
    recent = [run[metric.key] for run in previous[-WINDOW:]]
    if len(recent) < MIN_RUNS:
        return metric.ceiling, f"teto ({len(recent)} de {MIN_RUNS} execuções)"
    median = statistics.median(recent)
    limit = min(metric.ceiling, median * (1 + metric.tolerance))
    return limit, f"mediana de {len(recent)}: {median:.1f} ms"


def compare(
    current: dict[str, Any], previous: list[dict[str, Any]]
) -> tuple[list[str], list[str]]:
    """Linhas da tabela de limites e mensagens das medidas reprovadas."""
    rows = [
        "| Medida | Agora | Referência | Limite | Resultado |",
        "| --- | --- | --- | --- | --- |",
    ]
    failures = []
    for metric in METRICS:
        value = current[metric.key]
        limit, reference = limit_for(metric, previous)
        ok = value <= limit
        rows.append(
            f"| {metric.label} | {value:.1f} ms | {reference} | {limit:.1f} ms "
            f"| {'ok' if ok else '**regressão**'} |"
        )
        if not ok:
            failures.append(
                f"{metric.label}: {value:.1f} ms, limite {limit:.1f} ms ({reference})"
            )
    return rows, failures


def history_table(runs: list[dict[str, Any]]) -> list[str]:
    rows = [
        "| Execução | Data (UTC) | Commit | Abertura | Rolagem p90 | CPU do runner |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for run in reversed(runs[-TABLE_ROWS:]):
        rows.append(
            f"| {run['run_id']} | {run['date']} | {run['sha'][:9]} "
            f"| {run['cold_start_ms']:.1f} ms | {run['scroll_cpu_p90_ms']:.1f} ms "
            f"| {run['cpu']} |"
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)

    current: dict[str, Any] = {
        "run_id": args.run_id,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "sha": args.sha,
        "cpu": cpu_model(),
        **read_report(args.results),
    }
    previous: list[dict[str, Any]] = []
    if args.previous.exists():
        previous = json.loads(args.previous.read_text(encoding="utf-8"))
    # Repetir o job não pode contar a mesma execução duas vezes.
    previous = [run for run in previous if run["run_id"] != args.run_id]

    rows, failures = compare(current, previous)
    runs = [*previous, current]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(runs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("## Desempenho Android\n")
    print("\n".join(rows))
    print(f"\n### Histórico ({len(runs)} no total)\n")
    print("\n".join(history_table(runs)))
    for failure in failures:
        print(f"::error::{failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
