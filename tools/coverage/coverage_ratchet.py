#!/usr/bin/env python3
"""Confere a cobertura medida contra os pisos versionados.

Uso:
    python tools/coverage/coverage_ratchet.py check \\
        --floors tools/coverage/floors.json \\
        --summary coverage/site/summary.json \\
        --lcov coverage/site/merged.lcov \\
        [--diff-base <sha>] [--json-out coverage/site/ratchet.json]

Reprova (exit 1) quando:

- um componente medido fica abaixo de ``min_percent``;
- o denominador de um componente encolhe abaixo de ``min_lines`` (arquivo que
  some do relatório não pode "subir" a média);
- com ``--diff-base``, menos de ``changed_production_lines.min_percent`` das
  linhas de produção alteradas desde aquele commit estão cobertas.

Os pisos só sobem à mão, no PR que aumenta a cobertura (ver ``COVERAGE.md``).
Componente sem medição na execução não reprova: o resumo diz qual faltou e o
job que não rodou já está vermelho.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def read_lcov_lines(path: Path) -> dict[str, dict[int, int]]:
    files: dict[str, dict[int, int]] = {}
    current: dict[int, int] | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.startswith("SF:"):
            current = files.setdefault(raw[3:], {})
        elif raw.startswith("DA:") and current is not None:
            number, hits = raw[3:].split(",")[:2]
            current[int(number)] = int(hits)
        elif raw == "end_of_record":
            current = None
    return files


def changed_lines(base: str) -> dict[str, set[int]]:
    diff = subprocess.run(
        ["git", "diff", "--unified=0", "--no-color", f"{base}...HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    result: dict[str, set[int]] = {}
    current: str | None = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            target = line[4:]
            current = target[2:] if target.startswith("b/") else None
        elif current and (match := _HUNK.match(line)):
            start = int(match.group(1))
            count = int(match.group(2) or "1")
            result.setdefault(current, set()).update(range(start, start + count))
    return result


def check(args: argparse.Namespace) -> int:
    floors = json.loads(Path(args.floors).read_text(encoding="utf-8"))
    summary = json.loads(Path(args.summary).read_text(encoding="utf-8"))
    failures: list[str] = []
    report: dict[str, object] = {"components": {}, "changed": None}
    components = report["components"]
    assert isinstance(components, dict)

    for cid, floor in floors["components"].items():
        comp = summary["components"].get(cid)
        if comp is None or not comp.get("measured"):
            components[cid] = {"status": "sem medição"}
            print(f"- {cid}: sem medição nesta execução")
            continue
        value = comp.get("lines_percent")
        lines = int(comp.get("lines_total") or 0)
        status = "ok"
        if value is None or float(value) < float(floor["min_percent"]):
            status = "abaixo do piso"
            failures.append(
                f"{cid}: {value}% < piso {floor['min_percent']}% "
                f"(meta {floor['target_percent']}%)"
            )
        if lines < int(floor.get("min_lines", 0)):
            status = "denominador encolheu"
            failures.append(
                f"{cid}: {lines} linhas instrumentadas < mínimo {floor['min_lines']}"
            )
        components[cid] = {
            "status": status,
            "percent": value,
            "floor": floor["min_percent"],
            "target": floor["target_percent"],
            "lines": lines,
        }
        print(
            f"- {cid}: {value}% (piso {floor['min_percent']}%, "
            f"meta {floor['target_percent']}%) {status}"
        )

    if args.diff_base and args.lcov:
        measured = read_lcov_lines(Path(args.lcov))
        covered = total = 0
        for rel, numbers in changed_lines(args.diff_base).items():
            lines = measured.get(rel)
            if not lines:
                continue
            for number in numbers & set(lines):
                total += 1
                covered += 1 if lines[number] else 0
        minimum = float(floors["changed_production_lines"]["min_percent"])
        pct = round(100.0 * covered / total, 2) if total else None
        report["changed"] = {
            "base": args.diff_base,
            "covered": covered,
            "total": total,
            "percent": pct,
            "min_percent": minimum,
        }
        if pct is None:
            print(
                f"- linhas alteradas desde {args.diff_base[:9]}: nenhuma instrumentada"
            )
        else:
            print(
                f"- linhas alteradas desde {args.diff_base[:9]}: "
                f"{covered}/{total} ({pct}%, mínimo {minimum}%)"
            )
            if pct < minimum:
                failures.append(
                    f"linhas de produção alteradas: {pct}% < {minimum}% "
                    f"({covered}/{total})"
                )

    report["failures"] = failures
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    for failure in failures:
        print(f"::error::{failure}")
    return 1 if failures else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("check")
    cmd.add_argument("--floors", required=True)
    cmd.add_argument("--summary", required=True)
    cmd.add_argument("--lcov")
    cmd.add_argument("--diff-base")
    cmd.add_argument("--json-out")
    return check(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
