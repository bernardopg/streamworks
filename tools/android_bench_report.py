#!/usr/bin/env python3
"""Relatório antes/depois de duas medições da bancada do app Android.

Lê dois ``bench.json`` de ``tools/android_bench.sh`` e grava, em ``--out``:

- ``report.md``: tabela com a mediana das rodadas (mínimo–máximo entre
  parênteses) e a diferença, e a lista de regressões;
- ``chart.svg``: barras horizontais, duas séries por métrica, cada métrica
  na escala do próprio maior valor;
- ``report.html``: página única com a tabela, o gráfico embutido e as
  capturas lado a lado. Sem script nem recurso externo;
- ``antes/`` e ``depois/``: cópia das capturas, para o diretório do
  relatório valer sozinho e poder ser versionado.

Regressão é a métrica que piora além da margem de ruído de
``docs/platforms/android-delivery.md``: ±5% em memória, ±2 ms em tempo de
quadro e ±5% no resto. Métrica medida no antes e ausente no depois entra em
"Sem medição no depois". O código de saída é 0 mesmo assim, a menos de
``--fail-on-regression`` (3, para regressão ou medição que sumiu). JSON
inválido, com NaN ou com infinito sai com 2.

Só os campos conhecidos do JSON entram no relatório: qualquer outro (um
serial ou host posto ali por engano) é ignorado.

Uso:
    android_bench_report.py antes/bench.json depois/bench.json --out DIR
"""

from __future__ import annotations

import argparse
import html
import json
import math
import shutil
import statistics
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

SCHEMA = "streamworks_android_bench_v1"
REGRESSION_EXIT = 3
INVALID_EXIT = 2
MINUS = "\u2212"
EN_DASH = "\u2013"
MISSING = "n/d"
COLOR_BEFORE = "#5b4bd6"
COLOR_AFTER = "#1f9d78"
SHOT_TITLES = {
    "home.png": "Tela inicial",
    "rows.png": "Fileiras",
    "detail.png": "Ficha",
}
SHOT_DIRS = ("antes", "depois")
_PT_BR = str.maketrans(",.", ".,")


class BenchError(ValueError):
    """Arquivo de medição ilegível ou fora do esquema."""


@dataclass(frozen=True)
class Metric:
    """Uma linha da tabela. Em todas, menor é melhor."""

    key: str
    label: str
    scale: float = 1.0
    per_run: bool = True
    tolerance: float = 0.05
    absolute: bool = False
    judged: bool = True

    @property
    def margin(self) -> str:
        if self.absolute:
            return f"±{format_number(self.tolerance)} ms"
        return f"±{format_number(self.tolerance * 100)}%"


METRICS = (
    Metric("cold_start_ms", "Abertura a frio (s)", scale=1 / 1000),
    Metric("displayed_ms", "Displayed (s)", scale=1 / 1000),
    Metric("fully_drawn_ms", "Fully drawn (s)", scale=1 / 1000),
    Metric("catalog_load_ms", "Carga do catálogo (s)", scale=1 / 1000, per_run=False),
    Metric("pss_idle_kb", "PSS na tela inicial (MB)", scale=1 / 1024),
    Metric("java_heap_kb", "Heap Java (MB)", scale=1 / 1024),
    Metric("native_heap_kb", "Heap nativo (MB)", scale=1 / 1024),
    Metric("pss_after_kb", "PSS depois de navegar (MB)", scale=1 / 1024),
    Metric("files_kb", "Dados do app (MB)", scale=1 / 1024, per_run=False),
    Metric("janky_pct", "Quadros lentos (%)"),
    Metric("p50_ms", "Quadro p50 (ms)", tolerance=2, absolute=True),
    Metric("p90_ms", "Quadro p90 (ms)", tolerance=2, absolute=True),
    Metric("p95_ms", "Quadro p95 (ms)", tolerance=2, absolute=True),
    Metric("p99_ms", "Quadro p99 (ms)", tolerance=2, absolute=True),
    Metric("frames", "Quadros medidos", judged=False),
)


@dataclass(frozen=True)
class Stat:
    median: float
    low: float
    high: float


@dataclass(frozen=True)
class Row:
    metric: Metric
    before: Stat | None
    after: Stat | None

    @property
    def delta(self) -> float | None:
        if self.before is None or self.after is None:
            return None
        return self.after.median - self.before.median

    @property
    def regression(self) -> bool:
        delta = self.delta
        if delta is None or self.before is None or not self.metric.judged:
            return False
        limit = self.metric.tolerance
        if not self.metric.absolute:
            limit *= abs(self.before.median)
        return delta > limit

    @property
    def missing_after(self) -> bool:
        return self.before is not None and self.after is None

    @property
    def digits(self) -> int:
        """Casas decimais da linha: as mesmas no antes, no depois e na diferença."""
        stats = [stat for stat in (self.before, self.after) if stat is not None]
        values = [v for stat in stats for v in (stat.median, stat.low, stat.high)]
        if all(value == int(value) for value in values):
            return 0
        sizes = [abs(stat.median) for stat in stats if stat.median != 0]
        return _auto_digits(min(sizes, default=0.0))


def _auto_digits(size: float) -> int:
    return 0 if size >= 100 else 1 if size >= 10 else 2


def format_number(value: float, digits: int | None = None) -> str:
    """Número em pt-BR: vírgula decimal e ponto de milhar.

    Sem ``digits``, inteiro sai sem casas e o resto com três algarismos
    significativos.
    """
    if digits is None:
        digits = 0 if value == int(value) else _auto_digits(abs(value))
    if round(value, digits) == 0:
        value = 0.0  # nada de "−0,00"
    return f"{value:,.{digits}f}".translate(_PT_BR).replace("-", MINUS)


def format_signed(value: float, digits: int | None = None) -> str:
    text = format_number(value, digits)
    return text if text.startswith(MINUS) or text.strip("0,") == "" else f"+{text}"


def format_stat(stat: Stat | None, digits: int | None = None) -> str:
    if stat is None:
        return MISSING
    text = format_number(stat.median, digits)
    if stat.low != stat.high:
        low, high = format_number(stat.low, digits), format_number(stat.high, digits)
        text += f" ({low}{EN_DASH}{high})"
    return text


def format_delta(row: Row) -> str:
    delta = row.delta
    if delta is None or row.before is None:
        return MISSING
    text = format_signed(delta, row.digits)
    if row.before.median != 0:
        percent = delta / abs(row.before.median) * 100
        # Inteiro a partir de 10%; abaixo disso, uma casa.
        shown = f"{percent:+.0f}" if abs(percent) >= 10 else f"{percent:+.1f}"
        if float(shown) == 0:
            shown = "0"
        text += f" ({shown.replace('.', ',').replace('-', MINUS)}%)"
    return text


def _numbers(values: list[Any]) -> list[float]:
    return [
        float(v)
        for v in values
        if isinstance(v, int | float) and not isinstance(v, bool)
    ]


def stat_of(bench: dict[str, Any], metric: Metric) -> Stat | None:
    if metric.per_run:
        values = _numbers([run.get(metric.key) for run in bench["runs"]])
    else:
        values = _numbers([bench.get(metric.key)])
    if not values:
        return None
    scaled = [value * metric.scale for value in values]
    return Stat(statistics.median(scaled), min(scaled), max(scaled))


def build_rows(before: dict[str, Any], after: dict[str, Any]) -> list[Row]:
    return [Row(m, stat_of(before, m), stat_of(after, m)) for m in METRICS]


def _reject_constant(name: str) -> float:
    raise ValueError(f"valor não finito no JSON: {name}")


def _all_finite(value: Any) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_all_finite(item) for item in value.values())
    if isinstance(value, list):
        return all(_all_finite(item) for item in value)
    return True


def load_bench(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
        bench = json.loads(text, parse_constant=_reject_constant)
    except (OSError, ValueError) as exc:
        raise BenchError(
            f"android_bench_report: não consegui ler {path}: {exc}"
        ) from exc
    runs = bench.get("runs") if isinstance(bench, dict) else None
    valid = (
        isinstance(bench, dict)
        and bench.get("schema") == SCHEMA
        and isinstance(runs, list)
        and all(isinstance(run, dict) for run in runs)
    )
    if not valid:
        raise BenchError(f"android_bench_report: {path} não é um {SCHEMA}")
    if not _all_finite(bench):
        # 1e999 passa pelo leitor de JSON e vira infinito.
        raise BenchError(f"android_bench_report: {path} tem número não finito")
    return bench


def _field(bench: dict[str, Any], key: str) -> str:
    value = bench.get(key)
    return MISSING if value is None or value == "" else str(value)


def _yes_no(bench: dict[str, Any], key: str) -> str:
    value = bench.get(key)
    return (
        {True: "sim", False: "não"}.get(value, MISSING)
        if isinstance(value, bool)
        else MISSING
    )


def _version(bench: dict[str, Any]) -> str:
    name, code = _field(bench, "version_name"), _field(bench, "version_code")
    return name if code == MISSING else f"{name} ({code})"


def _device(bench: dict[str, Any]) -> str:
    return f"{_field(bench, 'device_model')}, API {_field(bench, 'android_sdk')}"


def _checkout(bench: dict[str, Any]) -> str:
    sha = _field(bench, "git_sha")
    return f"{sha} (árvore suja)" if bench.get("git_dirty") is True else sha


def _apk(bench: dict[str, Any]) -> str:
    value = bench.get("apk_sha256")
    return value[:12] if isinstance(value, str) and value else MISSING


def summary_rows(
    before: dict[str, Any], after: dict[str, Any]
) -> list[tuple[str, str, str]]:
    return [
        ("Rótulo", _field(before, "label"), _field(after, "label")),
        ("Alvo", _field(before, "target"), _field(after, "target")),
        ("Pacote", _field(before, "package"), _field(after, "package")),
        ("Versão", _version(before), _version(after)),
        ("APK (sha256)", _apk(before), _apk(after)),
        ("SHA do checkout", _checkout(before), _checkout(after)),
        ("Aparelho", _device(before), _device(after)),
        ("Aparelho físico", _yes_no(before, "physical"), _yes_no(after, "physical")),
        (
            "Build depurável",
            _yes_no(before, "debuggable"),
            _yes_no(after, "debuggable"),
        ),
        ("Medido em (UTC)", _field(before, "started_at"), _field(after, "started_at")),
        ("Rodadas", str(len(before["runs"])), str(len(after["runs"]))),
    ]


def comparability_warnings(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """O antes e o depois só se comparam no mesmo aparelho, pacote e tipo de build."""
    names = {"target": "alvo", "package": "pacote", "device_model": "aparelho"}
    warnings = [
        f"As medições têm {name} diferente: {_field(before, key)} e {_field(after, key)}."
        for key, name in names.items()
        if before.get(key) != after.get(key)
    ]
    flags = {
        "physical": "Só uma das medições é de aparelho físico",
        "debuggable": "Só uma das medições é de build depurável",
    }
    for key, text in flags.items():
        if before.get(key) != after.get(key):
            warnings.append(
                f"{text} (antes: {_yes_no(before, key)}; depois: {_yes_no(after, key)})."
            )
    apk = before.get("apk_sha256")
    if isinstance(apk, str) and apk and apk == after.get("apk_sha256"):
        warnings.append(
            "Mesmo APK no antes e no depois (sha256 igual): a diferença não vem do build."
        )
    return warnings


def regression_lines(rows: list[Row]) -> list[str]:
    lines = []
    for row in rows:
        if row.regression:
            digits = row.digits
            lines.append(
                f"{row.metric.label}: {format_stat(row.before, digits)} antes, "
                f"{format_stat(row.after, digits)} depois, {format_delta(row)}; "
                f"margem de {row.metric.margin}."
            )
    return lines


def missing_after_lines(rows: list[Row]) -> list[str]:
    return [
        f"{row.metric.label}: {format_stat(row.before)} antes, sem medição no depois."
        for row in rows
        if row.missing_after
    ]


NOISE_NOTE = (
    "Valores: mediana das rodadas, com mínimo e máximo entre parênteses. "
    "Margem de ruído: ±5% em memória, ±2 ms em tempo de quadro e ±5% no resto."
)
NO_REGRESSION = "Nenhuma métrica piorou além da margem de ruído."


MISSING_AFTER_TITLE = "Sem medição no depois"


def md_escape(text: str) -> str:
    """Texto livre dentro do Markdown: sem marcação, HTML nem quebra de célula."""
    text = text.replace("\\", "\\\\")
    for char in "`|[]":
        text = text.replace(char, f"\\{char}")
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return " ".join(text.split())


@dataclass(frozen=True)
class Shot:
    """Uma tela, com o caminho relativo (já escapado para URL) de cada lado."""

    title: str
    before: str | None
    after: str | None


def render_markdown(
    title: str,
    before: dict[str, Any],
    after: dict[str, Any],
    rows: list[Row],
    shots: list[Shot],
) -> str:
    lines = [f"# {md_escape(title)}", "", "| | Antes | Depois |", "| --- | --- | --- |"]
    for name, left, right in summary_rows(before, after):
        lines.append(f"| {name} | {md_escape(left)} | {md_escape(right)} |")
    lines += [
        "",
        "| Métrica | Antes | Depois | Diferença |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        digits = row.digits
        lines.append(
            f"| {row.metric.label} | {format_stat(row.before, digits)} "
            f"| {format_stat(row.after, digits)} | {format_delta(row)} |"
        )
    lines += ["", NOISE_NOTE, ""]
    for warning in comparability_warnings(before, after):
        lines += [f"Atenção: {md_escape(warning)}", ""]
    lines += ["## Regressões", ""]
    regressions = regression_lines(rows)
    if regressions:
        lines += [f"- Regressão: {md_escape(line)}" for line in regressions]
    else:
        lines.append(NO_REGRESSION)
    missing = missing_after_lines(rows)
    if missing:
        lines += ["", f"## {MISSING_AFTER_TITLE}", ""]
        lines += [f"- {md_escape(line)}" for line in missing]
    lines += ["", f"![Barras: {md_escape(title)}](chart.svg)", ""]
    if shots:
        lines += ["## Capturas", "", "| Tela | Antes | Depois |", "| --- | --- | --- |"]
        for shot in shots:
            cells = [
                f"![{shot.title}, {side}]({path})" if path else "sem captura"
                for side, path in (("antes", shot.before), ("depois", shot.after))
            ]
            lines.append(f"| {shot.title} | {cells[0]} | {cells[1]} |")
        lines.append("")
    return "\n".join(lines)


def render_svg(title: str, before_label: str, after_label: str, rows: list[Row]) -> str:
    """Barras no estilo de docs/assets/android-bench/2026-12-13."""
    charted = [
        row
        for row in rows
        if row.metric.judged and (row.before is not None or row.after is not None)
    ]
    width, bar_x, bar_max, step = 760, 230, 440, 46
    height = 64 + step * len(charted) + 8
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-labelledby="t d" '
        'font-family="system-ui, sans-serif" font-size="13">',
        f'<title id="t">{xml_escape(title)}</title>',
        '<desc id="d">Barras horizontais por métrica, antes e depois, cada '
        "métrica na escala do próprio maior valor. Em todas, menor é melhor.</desc>",
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="20" y="26" font-size="15" font-weight="600" fill="#1a1a2e">'
        f"{xml_escape(title)}</text>",
        f'<rect x="20" y="38" width="12" height="12" fill="{COLOR_BEFORE}"/>'
        f'<text x="38" y="49" fill="#333">Antes: {xml_escape(before_label)}</text>',
        f'<rect x="390" y="38" width="12" height="12" fill="{COLOR_AFTER}"/>'
        f'<text x="408" y="49" fill="#333">Depois: {xml_escape(after_label)}</text>',
    ]
    for index, row in enumerate(charted):
        top = 64 + step * index
        digits = row.digits
        medians = [stat.median for stat in (row.before, row.after) if stat is not None]
        largest = max(medians)
        out.append(
            f'<text x="{bar_x - 12}" y="{top + 19}" text-anchor="end" fill="#1a1a2e">'
            f"{xml_escape(row.metric.label)}</text>"
        )
        series = ((row.before, COLOR_BEFORE, top), (row.after, COLOR_AFTER, top + 17))
        for stat, color, y in series:
            if stat is None:
                out.append(
                    f'<text x="{bar_x}" y="{y + 11}" fill="#666">{MISSING}</text>'
                )
                continue
            length = bar_max * stat.median / largest if largest > 0 else 0.0
            out.append(
                f'<rect x="{bar_x}" y="{y}" width="{length:.1f}" height="14" rx="2" '
                f'fill="{color}"/>'
            )
            out.append(
                f'<text x="{bar_x + length + 6:.1f}" y="{y + 11}" fill="#333">'
                f"{format_number(stat.median, digits)}</text>"
            )
    out.append("</svg>")
    return "\n".join(out) + "\n"


HTML_STYLE = """
:root { color-scheme: light; }
body { font-family: system-ui, sans-serif; color: #1a1a2e; background: #ffffff;
  max-width: 60rem; margin: 2rem auto; padding: 0 1rem; line-height: 1.5; }
table { border-collapse: collapse; margin: 1rem 0; }
th, td { border: 1px solid #d0d0dc; padding: 0.35rem 0.7rem; text-align: left;
  vertical-align: top; }
th { background: #f2f2f8; }
td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.regression { color: #a4161a; font-weight: 600; }
.shots img { max-width: 100%; height: auto; display: block; }
.shots td { width: 45%; }
svg { max-width: 100%; height: auto; }
"""


def collect_shots(
    before: dict[str, Any],
    after: dict[str, Any],
    shots_before: Path,
    shots_after: Path,
    out_dir: Path,
) -> list[Shot]:
    """Copia as capturas para ``<out>/antes`` e ``<out>/depois``.

    O relatório só aponta para dentro do próprio diretório. Nome com
    separador de caminho vindo do JSON é descartado.
    """
    names: list[str] = []
    for bench in (before, after):
        listed = bench.get("shots")
        for name in listed if isinstance(listed, list) else []:
            plain = isinstance(name, str) and name not in ("", ".", "..")
            if plain and "/" not in name and "\\" not in name and name not in names:
                names.append(name)
    shots = []
    for name in names:
        paths: list[str | None] = []
        for source_dir, folder in zip(
            (shots_before, shots_after), SHOT_DIRS, strict=True
        ):
            source = source_dir / name
            if not source.is_file():
                paths.append(None)
                continue
            target = out_dir / folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if not (target.exists() and target.samefile(source)):
                shutil.copyfile(source, target)
            paths.append(f"{folder}/{urllib.parse.quote(name)}")
        if paths[0] is not None or paths[1] is not None:
            shots.append(
                Shot(SHOT_TITLES.get(name, md_escape(name)), paths[0], paths[1])
            )
    return shots


def render_shots(shots: list[Shot]) -> str:
    if not shots:
        return ""
    rows = []
    for shot in shots:
        cells = ""
        for side, path in (("antes", shot.before), ("depois", shot.after)):
            if path is None:
                cells += "<td>sem captura</td>"
            else:
                alt = html.escape(f"{shot.title}, {side}")
                cells += f'<td><img src="{html.escape(path)}" alt="{alt}"></td>'
        rows.append(f"<tr><th>{html.escape(shot.title)}</th>{cells}</tr>")
    return (
        '<h2>Capturas</h2>\n<table class="shots">\n'
        "<tr><th>Tela</th><th>Antes</th><th>Depois</th></tr>\n"
        + "\n".join(rows)
        + "\n</table>\n"
    )


def render_html(
    title: str,
    before: dict[str, Any],
    after: dict[str, Any],
    rows: list[Row],
    svg: str,
    shots: str,
) -> str:
    esc = html.escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="pt-BR">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{esc(title)}</title>",
        f"<style>{HTML_STYLE}</style>",
        "</head>",
        "<body>",
        f"<h1>{esc(title)}</h1>",
        "<table>",
        "<tr><th></th><th>Antes</th><th>Depois</th></tr>",
    ]
    for name, left, right in summary_rows(before, after):
        parts.append(
            f"<tr><th>{esc(name)}</th><td>{esc(left)}</td><td>{esc(right)}</td></tr>"
        )
    parts += [
        "</table>",
        "<h2>Métricas</h2>",
        "<table>",
        "<tr><th>Métrica</th><th>Antes</th><th>Depois</th><th>Diferença</th></tr>",
    ]
    for row in rows:
        css = "num regression" if row.regression or row.missing_after else "num"
        digits = row.digits
        parts.append(
            f"<tr><th>{esc(row.metric.label)}</th>"
            f'<td class="num">{esc(format_stat(row.before, digits))}</td>'
            f'<td class="num">{esc(format_stat(row.after, digits))}</td>'
            f'<td class="{css}">{esc(format_delta(row))}</td></tr>'
        )
    parts += ["</table>", f"<p>{esc(NOISE_NOTE)}</p>"]
    parts += [
        f"<p>Atenção: {esc(w)}</p>" for w in comparability_warnings(before, after)
    ]
    parts.append("<h2>Regressões</h2>")
    regressions = regression_lines(rows)
    if regressions:
        items = "".join(
            f'<li class="regression">{esc(line)}</li>' for line in regressions
        )
        parts.append(f"<ul>{items}</ul>")
    else:
        parts.append(f"<p>{esc(NO_REGRESSION)}</p>")
    missing = missing_after_lines(rows)
    if missing:
        items = "".join(f'<li class="regression">{esc(line)}</li>' for line in missing)
        parts += [f"<h2>{MISSING_AFTER_TITLE}</h2>", f"<ul>{items}</ul>"]
    parts += ["<h2>Gráfico</h2>", svg.strip()]
    if shots:
        parts.append(shots.strip())
    parts += ["</body>", "</html>", ""]
    return "\n".join(parts)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("before", type=Path, help="bench.json do antes")
    parser.add_argument("after", type=Path, help="bench.json do depois")
    parser.add_argument(
        "--out", type=Path, required=True, help="diretório do relatório"
    )
    parser.add_argument("--title", help="título do relatório e do gráfico")
    parser.add_argument("--shots-before", type=Path, help="capturas do antes")
    parser.add_argument("--shots-after", type=Path, help="capturas do depois")
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help=f"sai com {REGRESSION_EXIT} se alguma métrica piorar além da margem "
        "ou sumir no depois",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        before, after = load_bench(args.before), load_bench(args.after)
    except BenchError as exc:
        print(exc, file=sys.stderr)
        return INVALID_EXIT
    labels = _field(before, "label"), _field(after, "label")
    title = args.title or f"Bancada Android: {labels[0]} contra {labels[1]}"
    rows = build_rows(before, after)
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    svg = render_svg(title, labels[0], labels[1], rows)
    shots = collect_shots(
        before,
        after,
        args.shots_before or args.before.parent,
        args.shots_after or args.after.parent,
        out_dir,
    )
    outputs = {
        "report.md": render_markdown(title, before, after, rows, shots),
        "chart.svg": svg,
        "report.html": render_html(
            title, before, after, rows, svg, render_shots(shots)
        ),
    }
    for name, content in outputs.items():
        (out_dir / name).write_text(content, encoding="utf-8")
        print(out_dir / name)
    regressions = regression_lines(rows)
    for line in regressions:
        print(f"Regressão: {line}", file=sys.stderr)
    missing = missing_after_lines(rows)
    for line in missing:
        print(f"{MISSING_AFTER_TITLE}: {line}", file=sys.stderr)
    if (regressions or missing) and args.fail_on_regression:
        return REGRESSION_EXIT
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
