#!/usr/bin/env python3
"""Converte a cobertura V8 do Hub compilado em LCOV do código-fonte (COV-12).

O E2E roda o renderer que vai para o usuário: minificado, em pedaços. Os source
maps do mesmo build dizem de que linha de ``apps/hub/src/renderer/`` veio cada
trecho.

Regras:

- contam as linhas que têm código no pacote; tipo, comentário e módulo que o
  build descartou não aparecem;
- a contagem de uma linha é a do primeiro trecho dela, pela coluna do fonte,
  no intervalo mais interno do V8 (a mesma régua de ``v8_to_lcov.py``);
- vários testes somam: a linha conta como coberta se algum a executou.

É evidência separada: responde o que os fluxos reais alcançam, não substitui a
medição do Vitest nem entra nos pisos.

Uso: v8_maps_to_lcov.py <dir com *.json> <dir dos assets> <saída.lcov>
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coverage_report  # noqa: E402
import v8_to_lcov  # noqa: E402

_BASE64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_DIGIT = {char: value for value, char in enumerate(_BASE64)}

# (posição no pacote, arquivo do repositório, linha)
Anchor = tuple[int, str, int]


def _vlq(segment: str) -> list[int]:
    """Campos de um segmento de source map (base64 VLQ com sinal)."""
    values: list[int] = []
    value = shift = 0
    for char in segment:
        digit = _DIGIT[char]
        value |= (digit & 31) << shift
        if digit & 32:
            shift += 5
            continue
        values.append(-(value >> 1) if value & 1 else value >> 1)
        value = shift = 0
    return values


def _segments(mappings: str) -> Iterator[tuple[int, int, int, int, int]]:
    """``(linha, coluna)`` do pacote e ``(fonte, linha, coluna)`` de origem."""
    source = line = column = 0
    for number, group in enumerate(mappings.split(";")):
        generated = 0
        for segment in filter(None, group.split(",")):
            fields = _vlq(segment)
            generated += fields[0]
            if len(fields) < 4:
                continue
            source += fields[1]
            line += fields[2]
            column += fields[3]
            yield number, generated, source, line, column


def anchors(asset: Path) -> list[Anchor]:
    """Onde começa, no pacote, cada linha do código-fonte do Hub."""
    source_map = json.loads(Path(f"{asset}.map").read_text(encoding="utf-8"))
    # Colunas do mapa e posições do V8 contam unidades UTF-16.
    starts = [0]
    for text in asset.read_text(encoding="utf-8").split("\n"):
        starts.append(starts[-1] + len(text.encode("utf-16-le")) // 2 + 1)
    names: list[str | None] = []
    for name in source_map["sources"]:
        path = Path(os.path.normpath(asset.parent / name))
        names.append(coverage_report.relative(str(path), coverage_report.ROOT))
    first: dict[tuple[str, int], tuple[int, int]] = {}
    for number, generated, source, line, column in _segments(source_map["mappings"]):
        rel = names[source]
        if rel is None:
            continue
        found = (column, starts[number] + generated)
        key = (rel, line + 1)
        if key not in first or found < first[key]:
            first[key] = found
    return sorted((offset, rel, line) for (rel, line), (_, offset) in first.items())


def counts(entry: dict, places: list[Anchor]) -> Iterator[tuple[str, int, int]]:
    """Contagem de cada âncora no intervalo mais interno que a contém."""
    ranges = v8_to_lcov.ranges(entry)
    position = 0
    open_ranges: list[tuple[int, int]] = []
    for offset, rel, line in places:
        while position < len(ranges) and ranges[position][0] <= offset:
            _, end, count = ranges[position]
            open_ranges.append((end, count))
            position += 1
        while open_ranges and open_ranges[-1][0] <= offset:
            open_ranges.pop()
        yield rel, line, open_ranges[-1][1] if open_ranges else 0


def convert(entries_dir: Path, assets: Path) -> dict[str, dict[int, int]]:
    merged: dict[str, dict[int, int]] = {}
    places: dict[str, list[Anchor]] = {}
    for asset in sorted(assets.glob("*.js")):
        if not Path(f"{asset}.map").is_file():
            continue
        places[asset.name] = anchors(asset)
        for _, rel, line in places[asset.name]:
            merged.setdefault(rel, {})[line] = 0
    for dump in sorted(entries_dir.glob("*.json")):
        for entry in json.loads(dump.read_text(encoding="utf-8")):
            name = urlparse(str(entry.get("url", ""))).path.rsplit("/", 1)[-1]
            for rel, line, count in counts(entry, places.get(name, [])):
                merged[rel][line] = max(merged[rel][line], count)
    return dict(sorted(merged.items()))


def summary(merged: dict[str, dict[int, int]], tests: int) -> str:
    """Resumo em Markdown: o total e os arquivos que os fluxos menos alcançam."""
    rows = []
    for rel, hits in merged.items():
        covered = sum(1 for count in hits.values() if count)
        rows.append((covered, len(hits), rel.split("renderer/src/", 1)[-1]))
    covered, total = sum(row[0] for row in rows), sum(row[1] for row in rows)
    lines = [
        "## E2E do Hub (evidência separada)",
        "",
        f"{covered}/{total} linhas do renderer executadas "
        f"({100.0 * covered / total:.1f}%) por {tests} testes contra o app "
        "compilado. Não entra nos pisos.",
        "",
        "| Mais linhas sem execução | Executadas |",
        "| --- | --- |",
    ]
    rows.sort(key=lambda row: (row[0] - row[1], row[2]))
    lines += [f"| `{name}` | {hit}/{size} |" for hit, size, name in rows[:15]]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    entries_dir, assets, output = (Path(arg) for arg in argv)
    tests = len(list(entries_dir.glob("*.json")))
    if not tests:
        print(f"nenhuma cobertura V8 em {entries_dir}", file=sys.stderr)
        return 1
    merged = convert(entries_dir, assets)
    if not merged:
        print(f"nenhum source map do Hub em {assets}", file=sys.stderr)
        return 1
    v8_to_lcov.write_lcov(merged, output)
    text = summary(merged, tests)
    output.with_name("summary.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
