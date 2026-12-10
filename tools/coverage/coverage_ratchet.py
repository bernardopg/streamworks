#!/usr/bin/env python3
"""Confere a cobertura medida contra os pisos versionados.

Uso:
    python tools/coverage/coverage_ratchet.py check \\
        --floors tools/coverage/floors.json \\
        --summary coverage/site/summary.json \\
        --lcov coverage/site/merged.lcov [--files coverage/site/files.json] \\
        [--diff-base <sha>] [--skip-floors] [--json-out coverage/site/ratchet.json]

    python tools/coverage/coverage_ratchet.py guard --base <sha>

``check`` reprova (exit 1) quando:

- um componente medido fica abaixo de ``min_percent`` (a mensagem diz quantos
  pontos faltam);
- o denominador de um componente encolhe abaixo de ``min_lines`` (arquivo que
  some do relatório não pode "subir" a média);
- com ``--diff-base``, menos de ``changed_production_lines.min_percent`` das
  linhas de produção alteradas desde aquele commit estão cobertas, contando só
  os componentes de ``changed_production_lines.components``. Arquivo sem
  instrumentação nesta execução (``estimated`` no ``files.json``) fica fora da
  conta e aparece à parte: linha que nenhum coletor mede não prova nada.

``--skip-floors`` confere só as linhas alteradas: o PR mede parte dos
componentes (``src/`` e o renderer do Hub), e o piso de um componente medido
pela metade reprovaria sem motivo.

``guard`` reprova quando o ``floors.json`` do commit atual desce um piso, um
denominador mínimo, o mínimo das linhas alteradas, remove um componente ou
tira um componente da regra das linhas alteradas em relação a ``--base``, sem
``lowered_reason`` escrito (no componente ou em ``changed_production_lines``).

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
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FLOORS_PATH = "tools/coverage/floors.json"
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
# Motivo curto demais ("ajuste", "n/a") não explica nada a quem revisa.
MIN_REASON_CHARS = 20

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coverage_report  # noqa: E402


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


def _short(ref: str) -> str:
    """SHA vira 9 caracteres; nome de ref (``origin/main``) fica inteiro."""
    return ref[:9] if re.fullmatch(r"[0-9a-f]{10,40}", ref) else ref


def _estimated_files(path: str | None) -> set[str]:
    if not path:
        return set()
    files = json.loads(Path(path).read_text(encoding="utf-8"))
    return {rel for rel, row in files.items() if row.get("estimated")}


def _check_floors(
    floors: dict[str, Any],
    summary: dict[str, Any],
    components: dict[str, object],
    failures: list[str],
) -> None:
    for cid, floor in floors["components"].items():
        comp = summary["components"].get(cid)
        if comp is None or not comp.get("measured"):
            components[cid] = {"status": "sem medição"}
            print(f"- {cid}: sem medição nesta execução")
            continue
        value = comp.get("lines_percent")
        lines = int(comp.get("lines_total") or 0)
        status = "ok"
        minimum = float(floor["min_percent"])
        if value is None or float(value) < minimum:
            status = "abaixo do piso"
            gap = (
                f"faltam {minimum - float(value):.2f} pontos"
                if value is not None
                else "sem linhas instrumentadas"
            )
            failures.append(
                f"{cid}: {value}% < piso {floor['min_percent']}% ({gap}; "
                f"meta {floor['target_percent']}%)"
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


def _check_changed(
    floors: dict[str, Any],
    args: argparse.Namespace,
    failures: list[str],
) -> dict[str, object]:
    rule = floors["changed_production_lines"]
    eligible = set(rule.get("components") or floors["components"])
    estimated = _estimated_files(args.files)
    measured = read_lcov_lines(Path(args.lcov))
    covered = total = unmeasured = 0
    by_component: dict[str, dict[str, int]] = {}
    for rel, numbers in sorted(changed_lines(args.diff_base).items()):
        lines = measured.get(rel)
        cid = coverage_report.component_of(rel)
        if not lines or cid is None or cid not in eligible:
            continue
        hit = numbers & set(lines)
        if rel in estimated:
            unmeasured += len(hit)
            continue
        row = by_component.setdefault(cid, {"covered": 0, "total": 0})
        for number in hit:
            row["total"] += 1
            total += 1
            if lines[number]:
                row["covered"] += 1
                covered += 1
    minimum = float(rule["min_percent"])
    pct = round(100.0 * covered / total, 2) if total else None
    since = _short(args.diff_base)
    if pct is None:
        print(f"- linhas alteradas desde {since}: nenhuma instrumentada")
    else:
        print(
            f"- linhas alteradas desde {since}: "
            f"{covered}/{total} ({pct}%, mínimo {minimum}%)"
        )
        for cid, row in sorted(by_component.items()):
            print(f"  - {cid}: {row['covered']}/{row['total']}")
        if pct < minimum:
            failures.append(
                f"linhas de produção alteradas: {pct}% < {minimum}% ({covered}/{total})"
            )
    if unmeasured:
        print(f"  - sem instrumentação nesta execução (fora da conta): {unmeasured}")
    return {
        "base": args.diff_base,
        "covered": covered,
        "total": total,
        "percent": pct,
        "min_percent": minimum,
        "components": sorted(eligible),
        "by_component": by_component,
        "unmeasured": unmeasured,
    }


def check(args: argparse.Namespace) -> int:
    floors = json.loads(Path(args.floors).read_text(encoding="utf-8"))
    failures: list[str] = []
    components: dict[str, object] = {}
    report: dict[str, object] = {"components": components, "changed": None}
    if not args.skip_floors:
        summary = json.loads(Path(args.summary).read_text(encoding="utf-8"))
        _check_floors(floors, summary, components, failures)
    if args.diff_base and args.lcov:
        report["changed"] = _check_changed(floors, args, failures)

    report["failures"] = failures
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    for failure in failures:
        print(f"::error::{failure}")
    return 1 if failures else 0


def _reason(entry: object) -> str:
    if not isinstance(entry, dict):
        return ""
    return str(entry.get("lowered_reason") or "").strip()


def lowered_floors(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Descidas do ``floors.json`` sem ``lowered_reason`` suficiente."""
    problems: list[str] = []

    def need_reason(where: str, entry: object, what: str) -> None:
        if len(_reason(entry)) < MIN_REASON_CHARS:
            problems.append(
                f"{where}: {what} sem lowered_reason "
                f"(mínimo {MIN_REASON_CHARS} caracteres)"
            )

    old_components = old.get("components", {})
    new_components = new.get("components", {})
    for cid, before in old_components.items():
        after = new_components.get(cid)
        if after is None:
            need_reason(cid, new.get("changed_production_lines"), "componente removido")
            continue
        for key in ("min_percent", "min_lines"):
            if float(after.get(key, 0)) < float(before.get(key, 0)):
                need_reason(
                    cid, after, f"{key} desceu de {before.get(key)} para {after[key]}"
                )
    old_rule = old.get("changed_production_lines", {})
    new_rule = new.get("changed_production_lines", {})
    if float(new_rule.get("min_percent", 0)) < float(old_rule.get("min_percent", 0)):
        need_reason(
            "linhas alteradas",
            new_rule,
            f"min_percent desceu de {old_rule['min_percent']} para "
            f"{new_rule.get('min_percent')}",
        )
    old_eligible = set(old_rule.get("components") or old_components)
    new_eligible = set(new_rule.get("components") or new_components)
    for cid in sorted(old_eligible - new_eligible):
        need_reason("linhas alteradas", new_rule, f"{cid} saiu da regra")
    return problems


def guard(args: argparse.Namespace) -> int:
    current = json.loads((ROOT / FLOORS_PATH).read_text(encoding="utf-8"))
    shown = subprocess.run(
        ["git", "show", f"{args.base}:{FLOORS_PATH}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if shown.returncode != 0:
        print(f"- {FLOORS_PATH} não existe em {_short(args.base)}: nada a comparar")
        return 0
    problems = lowered_floors(json.loads(shown.stdout), current)
    if not problems:
        print(f"- nenhum piso desceu em relação a {_short(args.base)}")
        return 0
    for problem in problems:
        print(f"::error::{problem}")
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("check")
    cmd.add_argument("--floors", required=True)
    cmd.add_argument("--summary")
    cmd.add_argument("--lcov")
    cmd.add_argument("--files", help="files.json; arquivo estimado fica fora")
    cmd.add_argument("--diff-base")
    cmd.add_argument("--skip-floors", action="store_true")
    cmd.add_argument("--json-out")
    cmd_guard = sub.add_parser("guard")
    cmd_guard.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    if args.command == "guard":
        return guard(args)
    if not args.skip_floors and not args.summary:
        parser.error("--summary é obrigatório sem --skip-floors")
    return check(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
