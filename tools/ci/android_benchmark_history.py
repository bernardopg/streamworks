#!/usr/bin/env python3
"""Junta o Macrobenchmark da noite ao histórico e reprova regressão.

Lê o `benchmarkData.json` de `results/`, busca o histórico publicado pela
execução anterior do workflow, imprime a tabela em Markdown (o workflow a manda
para o resumo do job) e sai com 1 quando uma medida passa do limite.

O histórico guarda todas as medições, mas a referência só usa as aceitas desde o
último recomeço. O limite é a menor de três contas: a mediana das últimas
`WINDOW` aceitas mais a tolerância (piora de uma vez), a mediana das primeiras
`MIN_RUNS` aceitas mais a tolerância (piora lenta, que arrastaria a mediana
recente) e o teto absoluto. Com menos de `MIN_RUNS` aceitas vale só o teto.

Nenhuma medição muda a referência de patamar sozinha. Troca legítima de imagem
do runner ou de emulador pede `--reset MOTIVO`, que fica gravado no histórico.

Sai com 2, sem gravar nada, quando há histórico publicado e nenhum é válido.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import statistics
import subprocess
import sys
import zipfile
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple

WORKFLOW = "android-benchmark.yml"
ARTIFACT = "android-benchmark-history"
RETENTION_DAYS = 90
WINDOW = 10
MIN_RUNS = 5
TABLE_ROWS = 14
DATE = "%Y-%m-%d %H:%M"

Run = dict[str, Any]


class InvalidHistory(ValueError):
    """Artifact que existe e não serve; diferente de não haver histórico."""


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


def is_measure(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        # O teto recusa também NaN, infinito e inteiro que não cabe em float.
        and 0 < value < 1e9
    )


def read_report(results: Path) -> dict[str, float]:
    """Medidas da execução. Relatório ausente, repetido ou zerado é erro."""
    (report,) = results.rglob("*benchmarkData.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    cases = {case["name"]: case for case in data["benchmarks"]}
    values = {}
    for metric in METRICS:
        value = cases[metric.case][metric.section][metric.name][metric.stat]
        if not is_measure(value):
            raise ValueError(f"{metric.case} {metric.name} sem medição: {value}")
        values[metric.key] = float(value)
    return values


def cpu_model(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
    """Processador do runner, só para ler a tabela.

    Não separa o histórico: o mesmo modelo já mediu de 987 a 1.410 ms.
    """
    for line in cpuinfo.read_text(encoding="utf-8").splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return "?"


def parse_history(content: bytes) -> list[Run]:
    """Lê o zip do artifact e confere cada registro antes de qualquer conta."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            runs = json.loads(archive.read("history.json"))
    except Exception as error:  # noqa: BLE001 - zip corrompido falha de muitas formas
        raise InvalidHistory(f"arquivo ilegível ({error})") from error
    if not isinstance(runs, list) or not runs:
        raise InvalidHistory("não é uma lista com execuções")
    for position, run in enumerate(runs):
        problem = run_problem(run)
        if problem:
            raise InvalidHistory(f"registro {position}: {problem}")
    if len({run["run_id"] for run in runs}) != len(runs):
        raise InvalidHistory("execução repetida")
    return runs


def run_problem(run: object) -> str | None:
    if not isinstance(run, dict):
        return "não é um objeto"
    for field in ("run_id", "date", "sha", "cpu"):
        if not isinstance(run.get(field), str) or not run[field]:
            return f"campo {field} ausente ou inválido"
    try:
        datetime.strptime(run["date"], DATE)
    except ValueError:
        return "campo date ausente ou inválido"
    for metric in METRICS:
        if not is_measure(run.get(metric.key)):
            return f"campo {metric.key} ausente ou inválido"
    if not isinstance(run.get("accepted"), bool):
        return "campo accepted ausente ou inválido"
    if "reset" in run and (not isinstance(run["reset"], str) or not run["reset"]):
        return "campo reset inválido"
    return None


def gh_api(*args: str) -> bytes:
    return subprocess.run(
        ["gh", "api", *args], check=True, stdout=subprocess.PIPE
    ).stdout


def find_history(
    repo: str,
    branch: str,
    api: Callable[..., bytes] = gh_api,
    today: datetime | None = None,
) -> tuple[list[Run], list[str]]:
    """Histórico válido mais novo e os problemas dos que vieram antes dele.

    Percorre as execuções concluídas deste workflow, inclusive as reprovadas:
    primeiro as do próprio ramo, depois as do `main`. PR de fork não conta. As
    duas listas vazias significam que ainda não há histórico publicado.
    """
    since = (today or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
    problems = []
    for name in dict.fromkeys((branch, "main")):
        run_ids = api(
            "--method", "GET", "--paginate",
            f"repos/{repo}/actions/workflows/{WORKFLOW}/runs",
            "-f", f"branch={name}",
            "-f", "status=completed",
            "-f", f"created=>={since:%Y-%m-%d}",
            "-f", "per_page=100",
            "--jq", ".workflow_runs[]"
            " | select(.head_repository.id == .repository.id) | .id",
        )  # fmt: skip
        for run_id in run_ids.decode().split():
            artifact = api(
                "--method", "GET",
                f"repos/{repo}/actions/runs/{run_id}/artifacts",
                "-f", f"name={ARTIFACT}",
                "-f", "per_page=100",
                "--jq", "[.artifacts[] | select(.expired | not)]"
                " | sort_by(.created_at) | last | .id // empty",
            )  # fmt: skip
            artifact_id = artifact.decode().strip()
            if not artifact_id:
                continue
            try:
                content = api(f"repos/{repo}/actions/artifacts/{artifact_id}/zip")
                return parse_history(content), problems
            except InvalidHistory as error:
                problems.append(f"histórico da execução {run_id}: {error}")
    return [], problems


def reference_runs(previous: list[Run]) -> list[Run]:
    """Execuções aceitas desde o último recomeço, inclusive ele."""
    start = max((i for i, run in enumerate(previous) if "reset" in run), default=0)
    return [run for run in previous[start:] if run["accepted"]]


def limit_for(metric: Metric, reference: list[Run]) -> tuple[float, str]:
    values = [run[metric.key] for run in reference]
    if len(values) < MIN_RUNS:
        return metric.ceiling, f"teto ({len(values)} de {MIN_RUNS} aceitas)"
    recent = statistics.median(values[-WINDOW:])
    first = statistics.median(values[:MIN_RUNS])
    limit = min(metric.ceiling, min(recent, first) * (1 + metric.tolerance))
    return limit, f"recente {recent:.1f} ms; inicial {first:.1f} ms"


def compare(current: Run, reference: list[Run]) -> tuple[list[str], list[str]]:
    """Linhas da tabela de limites e mensagens das medidas reprovadas."""
    rows = [
        "| Medida | Agora | Referência | Limite | Resultado |",
        "| --- | --- | --- | --- | --- |",
    ]
    failures = []
    for metric in METRICS:
        value = current[metric.key]
        limit, basis = limit_for(metric, reference)
        ok = value <= limit
        rows.append(
            f"| {metric.label} | {value:.1f} ms | {basis} | {limit:.1f} ms "
            f"| {'ok' if ok else '**regressão**'} |"
        )
        if not ok:
            failures.append(
                f"{metric.label}: {value:.1f} ms, limite {limit:.1f} ms ({basis})"
            )
    return rows, failures


def history_table(runs: list[Run]) -> list[str]:
    rows = [
        "| Execução | Data (UTC) | Commit | Abertura | Rolagem p90 | CPU do runner "
        "| Referência |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for run in reversed(runs[-TABLE_ROWS:]):
        status = "aceita" if run["accepted"] else "**reprovada, fora da conta**"
        if "reset" in run:
            status = f"**recomeço**: {run['reset']}; {status}"
        rows.append(
            f"| {run['run_id']} | {run['date']} | {run['sha'][:9]} "
            f"| {run['cold_start_ms']:.1f} ms | {run['scroll_cpu_p90_ms']:.1f} ms "
            f"| {run['cpu']} | {status} |"
        )
    # O recomeço pode já ter saído das últimas linhas.
    last = next((run for run in reversed(runs) if "reset" in run), None)
    if last:
        rows += [
            "",
            f"A referência recomeçou em {last['date']}, na execução "
            f"{last['run_id']}: {last['reset']}.",
        ]
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Histórico do benchmark Android")
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument(
        "--reset", default="", metavar="MOTIVO", help="recomeça a referência"
    )
    args = parser.parse_args(argv)
    # O motivo vai para uma célula de tabela: uma linha só, sem `|`.
    reason = re.sub(r"[\s|]+", " ", args.reset).strip()

    current: Run = {
        "run_id": args.run_id,
        "date": datetime.now(timezone.utc).strftime(DATE),
        "sha": args.sha,
        "cpu": cpu_model(),
        **read_report(args.results),
    }
    if reason:
        current["reset"] = reason

    previous, problems = find_history(args.repo, args.branch)
    for problem in problems:
        print(f"::warning::{problem}", file=sys.stderr)
    if problems and not previous and not reason:
        print(
            "::error::Há histórico publicado e nenhum é válido. Dispare o workflow "
            "com o motivo em `reset_reference` para recomeçar a referência.",
            file=sys.stderr,
        )
        return 2
    # Repetir o job não pode contar a mesma execução duas vezes.
    previous = [run for run in previous if run["run_id"] != args.run_id]

    rows, failures = compare(current, [] if reason else reference_runs(previous))
    current["accepted"] = not failures
    runs = [*previous, current]
    lines = ["## Desempenho Android", "", *rows, ""]
    lines += [f"### Histórico ({len(runs)} no total)", "", *history_table(runs)]
    # Só depois da tabela pronta: um arquivo gravado é um arquivo publicado.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(runs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))
    for failure in failures:
        print(f"::error::{failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
