#!/usr/bin/env python3
"""Junta os relatórios de cobertura do StreamWorks por componente.

Uso:
    python tools/coverage/coverage_report.py <saída> <relatório>...

Cada relatório é um LCOV (``*.lcov``/``lcov.info``) ou o XML do JaCoCo
(``*.xml``). Um LCOV cujos caminhos são relativos a um subdiretório leva o
prefixo depois de ``@``: ``coverage/hub/lcov.info@apps/hub``.

Grava em ``<saída>``:

- ``summary.json``: números por componente, commit e data;
- ``summary.md``: a tabela para o resumo do workflow;
- ``files.json``: linhas cobertas e instrumentadas por arquivo;
- ``merged.lcov``: tudo junto, caminhos relativos à raiz (base da catraca);
- ``badges/<id>.json``: endpoints do shields.io (total e cada componente);
- ``index.html``: o relatório navegável publicado no GitHub Pages.

Regras de medição (as mesmas de ``COVERAGE.md``):

- uma linha conta como coberta quando algum relatório a executou;
- testes, fixtures, build e dependências ficam fora;
- um arquivo de produção versionado que nenhum relatório traz entra como
  descoberto, com as linhas executáveis estimadas do fonte, para que um
  arquivo sem teste nunca suma do denominador;
- um componente cujo coletor não rodou aparece como "sem medição", em vez de
  0% ou de números parciais.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET  # noqa: S405 - XML gerado pelo próprio build
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# (id, título, prefixos, coletor, extensões). O arquivo pertence ao primeiro
# componente cujo prefixo casar; a ordem importa (`src/reporting/` antes de
# `src/`). O coletor diz qual relatório mede o componente.
COMPONENTS: list[tuple[str, str, tuple[str, ...], str, tuple[str, ...]]] = [
    # Medido no Chromium pelo dashboard.spec.ts (COV-11, coverage_dashboard.sh).
    (
        "dashboard",
        "Relatório estático (JS)",
        ("src/reporting/dashboard/",),
        "dashboard",
        (".js",),
    ),
    (
        "control-room",
        "Control Room: servidor HTTP do Hub (Python)",
        ("src/control_room_",),
        "python",
        (".py",),
    ),
    (
        "pipeline",
        "Pipeline, CLI e catálogo (Python)",
        ("src/",),
        "python",
        (".py",),
    ),
    (
        "tools",
        "Ferramentas operacionais e de CI (Python)",
        ("tools/",),
        "python",
        (".py",),
    ),
    (
        "hub-ui",
        "Hub: interface React (desktop e PWA)",
        ("apps/hub/src/renderer/",),
        "hub",
        (".ts", ".tsx"),
    ),
    (
        "hub-electron",
        "Hub: main e preload do Electron",
        ("apps/hub/src/main/", "apps/hub/src/preload/"),
        "hub",
        (".ts",),
    ),
    (
        "android",
        "App Android (Kotlin/Compose)",
        ("apps/android/app/src/main/",),
        "android",
        (".kt",),
    ),
    # O Vitest do site mede `.astro`; sem relatório dele, entram estimados (COV-18).
    (
        "site",
        "Site público (Astro)",
        ("site/src/", "site/scripts/"),
        "site",
        (".ts", ".astro"),
    ),
]

SKIP_PARTS = (
    "/tests/",
    "/test/",
    "/androidTest/",
    "/__tests__/",
    "/__mocks__/",
    "/__pycache__/",
    "/node_modules/",
    "/build/",
    "/dist/",
    "/out/",
    "/fixtures/",
    # Harness do Atheris: entra no `fuzz.yml`, não é código de produção.
    "/fuzz/",
)
TEST_MARKERS = (".test.", ".spec.", ".d.ts", "/types/")
# Arquivos de entrada que só montam a aplicação; o Vitest do CI também os exclui.
SKIP_FILES = {"apps/hub/src/renderer/src/main.tsx"}


@dataclass
class FileCov:
    lines: dict[int, int] = field(default_factory=dict)
    branches: dict[tuple[int, str], int] = field(default_factory=dict)
    estimated: bool = False

    def merge_line(self, number: int, hits: int) -> None:
        self.lines[number] = max(self.lines.get(number, 0), hits)

    def merge_branch(self, key: tuple[int, str], hits: int) -> None:
        self.branches[key] = max(self.branches.get(key, 0), hits)


def component_of(rel: str) -> str | None:
    for cid, _title, prefixes, _kind, exts in COMPONENTS:
        if rel.startswith(prefixes) and rel.endswith(exts):
            return cid
    return None


def is_production(rel: str) -> bool:
    if rel in SKIP_FILES:
        return False
    padded = f"/{rel}"
    if any(part in padded for part in SKIP_PARTS):
        return False
    return not any(marker in rel for marker in TEST_MARKERS)


def relative(path: str, base: Path) -> str | None:
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = base / candidate
    try:
        rel = candidate.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return None
    if component_of(rel) is None or not is_production(rel):
        return None
    return rel


def read_lcov(path: Path, base: Path, files: dict[str, FileCov]) -> None:
    current: FileCov | None = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("SF:"):
            rel = relative(line[3:], base)
            current = files.setdefault(rel, FileCov()) if rel else None
        elif current is None:
            continue
        elif line.startswith("DA:"):
            number, hits = line[3:].split(",")[:2]
            current.merge_line(int(number), int(float(hits)))
        elif line.startswith("BRDA:"):
            number, block, branch, taken = line[5:].split(",", 3)
            hits = 0 if taken == "-" else int(float(taken))
            current.merge_branch((int(number), f"{block}:{branch}"), hits)
        elif line == "end_of_record":
            current = None


def read_jacoco(path: Path, files: dict[str, FileCov]) -> None:
    root = ET.parse(path).getroot()  # noqa: S314 - XML gerado pelo próprio build
    source_roots = [
        ROOT / "apps/android/app/src/main/java",
        ROOT / "apps/android/app/src/main/kotlin",
    ]
    for package in root.iter("package"):
        pkg = package.get("name", "")
        for source in package.iter("sourcefile"):
            name = source.get("name", "")
            target = next(
                (r / pkg / name for r in source_roots if (r / pkg / name).is_file()),
                None,
            )
            if target is None:
                continue
            rel = relative(str(target), ROOT)
            if rel is None:
                continue
            cov = files.setdefault(rel, FileCov())
            for item in source.iter("line"):
                number = int(item.get("nr", "0"))
                covered_instr = int(item.get("ci", "0"))
                cov.merge_line(number, 1 if covered_instr else 0)
                missed_br = int(item.get("mb", "0"))
                covered_br = int(item.get("cb", "0"))
                for index in range(missed_br + covered_br):
                    cov.merge_branch((number, f"j{index}"), int(index < covered_br))


_COMMENT = re.compile(r"^(#|//|/\*|\*|\*/)")
_TRIVIAL = re.compile(r"^[\s\)\]\};,]*$")
_DECL = re.compile(
    r"^(import |from \S+ import |package |export type |type |interface )"
)


def astro_code_lines(text: str) -> set[int]:
    """Linhas de código de um componente Astro: frontmatter e ``<script>``.

    O resto é marcação HTML, que não executa; contá-la pesaria a página
    inicial (500 linhas de HTML) como código sem teste.
    """
    code: set[int] = set()
    fence = 0
    in_script = False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if fence < 2 and line == "---":
            fence += 1
            continue
        if fence == 1:
            code.add(number)
        elif re.match(r"<script\b", line, re.I):
            in_script = "</script>" not in line
        elif in_script:
            if line.startswith("</script>"):
                in_script = False
            else:
                code.add(number)
    return code


def estimate_lines(path: Path) -> list[int]:
    """Linhas executáveis prováveis de um arquivo que nenhum teste carregou."""
    numbers: list[int] = []
    in_doc = False
    text = path.read_text(encoding="utf-8", errors="replace")
    astro = astro_code_lines(text) if path.suffix == ".astro" else None
    for number, raw in enumerate(text.splitlines(), 1):
        if astro is not None and number not in astro:
            continue
        line = raw.strip()
        if path.suffix == ".py" and line.startswith(('"""', "'''")):
            quote = line[:3]
            if not (len(line) > 3 and line.endswith(quote)):
                in_doc = not in_doc
            continue
        if in_doc or not line or _COMMENT.match(line) or _TRIVIAL.match(line):
            continue
        if _DECL.match(line):
            continue
        numbers.append(number)
    return numbers


def tracked_sources() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [
        rel
        for rel in out.splitlines()
        if component_of(rel) is not None and is_production(rel)
    ]


def add_unmeasured(files: dict[str, FileCov], measured_kinds: set[str]) -> None:
    kinds = {cid: kind for cid, _t, _p, kind, _e in COMPONENTS}
    for rel in tracked_sources():
        cid = component_of(rel)
        if rel in files or cid is None:
            continue
        kind = kinds[cid]
        if kind != "none" and kind not in measured_kinds:
            continue
        path = ROOT / rel
        if not path.is_file():
            continue
        lines = estimate_lines(path)
        if lines:
            files[rel] = FileCov(lines=dict.fromkeys(lines, 0), estimated=True)


def percent(covered: int, total: int) -> float | None:
    return round(100.0 * covered / total, 2) if total else None


def summarize(
    files: dict[str, FileCov], measured_kinds: set[str]
) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for cid, title, prefixes, kind, _exts in COMPONENTS:
        members = {rel: cov for rel, cov in files.items() if component_of(rel) == cid}
        lines_total = sum(len(c.lines) for c in members.values())
        lines_cov = sum(sum(1 for h in c.lines.values() if h) for c in members.values())
        br_total = sum(len(c.branches) for c in members.values())
        br_cov = sum(sum(1 for h in c.branches.values() if h) for c in members.values())
        measured = kind == "none" or kind in measured_kinds
        result[cid] = {
            "title": title,
            "paths": list(prefixes),
            "collector": kind,
            "measured": measured,
            "files": len(members),
            "files_without_coverage": sum(
                1 for c in members.values() if not any(c.lines.values())
            ),
            "estimated_files": sum(1 for c in members.values() if c.estimated),
            "lines_covered": lines_cov,
            "lines_total": lines_total,
            "lines_percent": percent(lines_cov, lines_total) if measured else None,
            "branches_covered": br_cov,
            "branches_total": br_total,
            "branches_percent": percent(br_cov, br_total) if measured else None,
        }
    return result


def badge(label: str, value: float | None) -> dict[str, object]:
    if value is None:
        return {
            "schemaVersion": 1,
            "label": label,
            "message": "sem medição",
            "color": "lightgrey",
        }
    color = (
        "brightgreen"
        if value >= 90
        else "green"
        if value >= 80
        else "yellow"
        if value >= 60
        else "orange"
        if value >= 40
        else "red"
    )
    return {
        "schemaVersion": 1,
        "label": label,
        "message": f"{value:.1f}%",
        "color": color,
    }


def fmt(value: object) -> str:
    return "sem medição" if value is None else f"{float(str(value)):.1f}%"


def git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def write_outputs(
    out: Path,
    files: dict[str, FileCov],
    components: dict[str, dict[str, object]],
    measured_kinds: set[str],
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "badges").mkdir(exist_ok=True)
    measured = [c for c in components.values() if c["measured"]]
    total_cov = sum(int(str(c["lines_covered"])) for c in measured)
    total = sum(int(str(c["lines_total"])) for c in measured)
    complete = all(c["measured"] for c in components.values())
    summary = {
        "commit": os.environ.get("GITHUB_SHA") or git_head(),
        "generated": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "collectors": sorted(measured_kinds),
        "complete": complete,
        "total": {
            "lines_covered": total_cov,
            "lines_total": total,
            "lines_percent": percent(total_cov, total),
        },
        "components": components,
    }
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    rows = [
        "| Componente | Linhas | % linhas | Branches | % branches | Arquivos sem cobertura |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for cid, comp in components.items():
        rows.append(
            f"| {comp['title']} (`{cid}`) "
            f"| {comp['lines_covered']}/{comp['lines_total']} "
            f"| {fmt(comp['lines_percent'])} "
            f"| {comp['branches_covered']}/{comp['branches_total']} "
            f"| {fmt(comp['branches_percent'])} "
            f"| {comp['files_without_coverage']}/{comp['files']} |"
        )
    rows.append(
        f"| **Total medido** | {total_cov}/{total} | "
        f"**{fmt(percent(total_cov, total))}** | | | |"
    )
    if not complete:
        missing = [cid for cid, c in components.items() if not c["measured"]]
        rows.append("")
        rows.append(f"> Sem medição nesta execução: {', '.join(missing)}.")
    (out / "summary.md").write_text("\n".join(rows) + "\n", encoding="utf-8")

    (out / "badges" / "coverage.json").write_text(
        json.dumps(badge("cobertura", percent(total_cov, total))) + "\n",
        encoding="utf-8",
    )
    for cid, comp in components.items():
        value = comp["lines_percent"]
        (out / "badges" / f"component-{cid}.json").write_text(
            json.dumps(badge(cid, value if value is None else float(str(value))))
            + "\n",
            encoding="utf-8",
        )

    per_file = {
        rel: {
            "component": component_of(rel),
            "lines_covered": sum(1 for h in cov.lines.values() if h),
            "lines_total": len(cov.lines),
            "branches_covered": sum(1 for h in cov.branches.values() if h),
            "branches_total": len(cov.branches),
            "estimated": cov.estimated,
        }
        for rel, cov in sorted(files.items())
    }
    (out / "files.json").write_text(
        json.dumps(per_file, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    lcov: list[str] = []
    for rel, cov in sorted(files.items()):
        lcov.append(f"SF:{rel}")
        lcov.extend(f"DA:{n},{h}" for n, h in sorted(cov.lines.items()))
        lcov.append(f"LF:{len(cov.lines)}")
        lcov.append(f"LH:{sum(1 for h in cov.lines.values() if h)}")
        lcov.append("end_of_record")
    (out / "merged.lcov").write_text("\n".join(lcov) + "\n", encoding="utf-8")

    (out / "index.html").write_text(render_html(summary, per_file), encoding="utf-8")


def render_html(summary: dict[str, object], per_file: dict[str, dict]) -> str:
    comps = summary["components"]
    assert isinstance(comps, dict)
    comp_rows = "".join(
        f"<tr><td>{html.escape(str(c['title']))}</td><td>{html.escape(cid)}</td>"
        f"<td>{c['lines_covered']}/{c['lines_total']}</td>"
        f"<td>{html.escape(fmt(c['lines_percent']))}</td>"
        f"<td>{c['branches_covered']}/{c['branches_total']}</td>"
        f"<td>{html.escape(fmt(c['branches_percent']))}</td></tr>"
        for cid, c in comps.items()
    )
    file_rows = "".join(
        f"<tr><td>{html.escape(rel)}</td><td>{html.escape(str(d['component']))}</td>"
        f"<td>{d['lines_covered']}/{d['lines_total']}</td>"
        f"<td data-v='{(percent(d['lines_covered'], d['lines_total']) or 0):.2f}'>"
        f"{html.escape(fmt(percent(d['lines_covered'], d['lines_total'])))}"
        f"{' (estimado)' if d['estimated'] else ''}</td>"
        f"<td>{d['branches_covered']}/{d['branches_total']}</td></tr>"
        for rel, d in per_file.items()
    )
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cobertura do StreamWorks</title>
<style>
:root{{color-scheme:light dark;--bg:#fff;--fg:#1b1b1f;--line:#d0d0d7}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16161a;--fg:#e8e8ee;--line:#34343c}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif;
margin:0 auto;max-width:1100px;padding:16px}}
table{{border-collapse:collapse;width:100%;margin:12px 0 28px}}
th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left}}
th{{cursor:pointer}}input{{width:100%;padding:8px;margin:8px 0;box-sizing:border-box}}
.wrap{{overflow-x:auto}}
</style></head><body>
<h1>Cobertura do StreamWorks</h1>
<p>Commit <code>{html.escape(str(summary["commit"]))}</code>,
gerado em {html.escape(str(summary["generated"]))}.</p>
<div class="wrap"><table><thead><tr><th>Componente</th><th>id</th><th>Linhas</th>
<th>%</th><th>Branches</th><th>%</th></tr></thead><tbody>{comp_rows}</tbody></table></div>
<h2>Arquivos</h2>
<input id="q" placeholder="Filtrar por caminho ou componente" aria-label="Filtro">
<div class="wrap"><table id="files"><thead><tr><th>Arquivo</th><th>Componente</th>
<th>Linhas</th><th>%</th><th>Branches</th></tr></thead><tbody>{file_rows}</tbody>
</table></div>
<script>
const q=document.getElementById('q'),t=document.getElementById('files');
q.addEventListener('input',()=>{{const v=q.value.toLowerCase();
for(const r of t.tBodies[0].rows)r.hidden=!r.textContent.toLowerCase().includes(v)}});
t.tHead.addEventListener('click',e=>{{const i=e.target.cellIndex;if(i===undefined)return;
const rows=[...t.tBodies[0].rows],num=i===3;
rows.sort((a,b)=>num?(+a.cells[i].dataset.v)-(+b.cells[i].dataset.v)
:a.cells[i].textContent.localeCompare(b.cells[i].textContent));
t.tBodies[0].append(...rows)}});
</script></body></html>
"""


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(argv[0])
    files: dict[str, FileCov] = {}
    measured_kinds: set[str] = set()
    for spec in argv[1:]:
        path_text, _, prefix = spec.partition("@")
        path = Path(path_text)
        if not path.is_file():
            print(f"relatório ausente: {path}", file=sys.stderr)
            return 1
        if path.suffix == ".xml":
            read_jacoco(path, files)
            measured_kinds.add("android")
            continue
        base = ROOT / prefix if prefix else ROOT
        before = set(files)
        read_lcov(path, base, files)
        for rel in set(files) - before:
            cid = component_of(rel)
            kind = next(k for c, _t, _p, k, _e in COMPONENTS if c == cid)
            measured_kinds.add(kind)
    add_unmeasured(files, measured_kinds)
    components = summarize(files, measured_kinds)
    write_outputs(out, files, components, measured_kinds)
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
