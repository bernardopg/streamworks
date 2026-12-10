#!/usr/bin/env python3
"""Converte a cobertura V8 do Chromium (Playwright) em LCOV por linha (COV-11).

O relatório estático (``src/reporting/dashboard/app.js``) só roda no navegador:
o ``apps/hub/e2e/dashboard.spec.ts`` grava, com ``DASHBOARD_COVERAGE_DIR``, o
``page.coverage.stopJSCoverage()`` de cada teste. Cada entrada traz o fonte e
os intervalos de bytes de cada função e bloco, com a contagem de execuções.

Regras:

- as linhas que contam são as executáveis estimadas do arquivo no repositório
  (``coverage_report.estimate_lines``), as mesmas do componente quando ele não
  era medido, para o denominador não mudar de régua;
- a contagem de uma linha é a do intervalo mais interno que contém o primeiro
  caractere não branco dela (o V8 aninha bloco dentro de função);
- vários testes somam: a linha conta como coberta se algum a executou.

Uso: v8_to_lcov.py <dir com *.json> <saída.lcov> <arquivo do repo>...

O fonte gravado precisa ser idêntico ao arquivo do repositório; se não for,
a conversão falha em vez de atribuir contagens às linhas erradas.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coverage_report  # noqa: E402

ROOT = coverage_report.ROOT


def _ranges(entry: dict) -> list[tuple[int, int, int]]:
    """Intervalos ``(início, fim, contagem)`` do mais externo ao mais interno."""
    found = [
        (int(r["startOffset"]), int(r["endOffset"]), int(r["count"]))
        for function in entry.get("functions", [])
        for r in function.get("ranges", [])
    ]
    # Mesmo início: o maior primeiro, para o interno sobrescrever depois.
    found.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    return found


def line_hits(
    source: str, lines: list[int], ranges: list[tuple[int, int, int]]
) -> dict[int, int]:
    """Contagem de cada linha executável pelo intervalo mais interno."""
    offsets: list[int] = []
    position = 0
    for text in source.splitlines(keepends=True):
        stripped = len(text) - len(text.lstrip())
        offsets.append(position + stripped)
        position += len(text)
    hits: dict[int, int] = {}
    for number in lines:
        if number > len(offsets):
            continue
        offset = offsets[number - 1]
        count = 0
        best = None
        for start, end, value in ranges:
            if start <= offset < end and (best is None or end - start <= best):
                best = end - start
                count = value
        hits[number] = count
    return hits


def convert(entries_dir: Path, sources: list[str]) -> dict[str, dict[int, int]]:
    merged: dict[str, dict[int, int]] = {}
    for rel in sources:
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        lines = coverage_report.estimate_lines(path)
        totals = dict.fromkeys(lines, 0)
        name = Path(rel).name
        for dump in sorted(entries_dir.glob("*.json")):
            for entry in json.loads(dump.read_text(encoding="utf-8")):
                if not str(entry.get("url", "")).endswith("/" + name):
                    continue
                if entry.get("source") != text:
                    raise SystemExit(
                        f"{dump.name}: o fonte gravado de {name} difere de {rel}"
                    )
                for number, count in line_hits(text, lines, _ranges(entry)).items():
                    totals[number] = max(totals[number], count)
        merged[rel] = totals
    return merged


def write_lcov(merged: dict[str, dict[int, int]], output: Path) -> None:
    blocks: list[str] = []
    for rel, hits in merged.items():
        body = [f"SF:{rel}"]
        body += [f"DA:{number},{count}" for number, count in sorted(hits.items())]
        body.append(f"LF:{len(hits)}")
        body.append(f"LH:{sum(1 for count in hits.values() if count)}")
        body.append("end_of_record")
        blocks.append("\n".join(body))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(blocks) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    entries_dir, output = Path(argv[0]), Path(argv[1])
    if not any(entries_dir.glob("*.json")):
        print(f"nenhuma cobertura V8 em {entries_dir}", file=sys.stderr)
        return 1
    merged = convert(entries_dir, argv[2:])
    write_lcov(merged, output)
    for rel, hits in merged.items():
        covered = sum(1 for count in hits.values() if count)
        pct = 100.0 * covered / len(hits) if hits else 0.0
        print(f"{rel}: {covered}/{len(hits)} linhas ({pct:.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
