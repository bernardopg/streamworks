#!/usr/bin/env python3
"""Lê as saídas do adb que a bancada do app Android coleta e monta o JSON.

``tools/android_bench.sh`` só orquestra: grava cada saída crua (``am start
-W``, logcat, ``dumpsys meminfo``, ``dumpsys gfxinfo``, ``dumpsys package``,
``du`` e o ``events.jsonl`` do diagnóstico) num diretório temporário e chama
este módulo. Os formatos mudam entre o Android 7 da caixa de TV e os atuais,
então cada leitor aceita as duas formas e devolve ``None`` quando o valor não
aparece. Valor ausente vira ``null`` no JSON; nunca um número inventado.

O JSON não leva serial, endereço nem host: só o que os leitores extraem, e o
texto que vem do aparelho (modelo, versão) passa por ``sanitize_text``.

Campos que pedem explicação:

- ``git_sha`` é o HEAD do checkout de onde a bancada rodou, não o commit do
  APK; ``git_dirty`` diz se a árvore tinha mudança não commitada;
- ``apk_sha256`` é o hash do ``base.apk`` instalado, calculado no aparelho:
  é ele que distingue dois builds;
- ``debuggable`` e ``physical`` dizem se a medição vale como desempenho
  (só vale em build não depurável e aparelho físico).

``assemble`` e ``check`` saem com 5, sem gravar nada, quando nenhuma rodada
tem abertura a frio ou nenhuma tem PSS: o app não abriu ou caiu.

Uso:
    android_bench_parse.py frames < gfxinfo.txt
    android_bench_parse.py check --raw DIR --runs N --package ID
    android_bench_parse.py assemble --raw DIR --out bench.json --label L ...
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

SCHEMA = "streamworks_android_bench_v1"
NO_MEASURE_EXIT = 5
TEXT_LIMIT = 40

_DURATION_PART = re.compile(r"(\d+)(ms|s|m|h|d)")
_DURATION_UNITS_MS = {"ms": 1, "s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000}
_PERCENTILES = (50, 90, 95, 99)


def _first_int(pattern: str, text: str) -> int | None:
    match = re.search(pattern, text, re.MULTILINE)
    return int(match.group(1)) if match else None


def parse_am_start(text: str) -> int | None:
    """``TotalTime`` (ms) da saída de ``am start -W``."""
    return _first_int(r"^\s*TotalTime:\s*(\d+)\s*$", text)


def parse_duration_ms(value: str) -> int | None:
    """Converte a duração do logcat (``+1s880ms``, ``+512ms``, ``+1m2s3ms``)."""
    parts = _DURATION_PART.findall(value)
    if not parts:
        return None
    return sum(int(number) * _DURATION_UNITS_MS[unit] for number, unit in parts)


def _launch_event_ms(text: str, marker: str, package: str) -> int | None:
    # Android 7: "ActivityManager: Displayed pkg/.Main: +1s880ms"; atuais:
    # "ActivityTaskManager: Displayed pkg/.Main for user 0: +512ms", às vezes
    # com "(total +2s100ms)" no fim. Vale a primeira duração da última linha.
    pattern = re.compile(
        rf"{marker} {re.escape(package)}/[^\s:]+(?: for user \d+)?: \+(\S+)",
    )
    found = None
    for match in pattern.finditer(text):
        found = match.group(1)
    return parse_duration_ms(found) if found is not None else None


def parse_launch_log(text: str, package: str) -> dict[str, int | None]:
    """``Displayed`` e ``Fully drawn`` (ms) do logcat, para o pacote dado."""
    return {
        "displayed_ms": _launch_event_ms(text, "Displayed", package),
        "fully_drawn_ms": _launch_event_ms(text, "Fully drawn", package),
    }


def parse_meminfo(text: str) -> dict[str, int | None]:
    """PSS total e heaps (kB) de ``dumpsys meminfo <pacote>``."""
    # "TOTAL PSS:" nos atuais, "TOTAL:" no resumo do Android 7 e, na falta
    # do resumo, a linha TOTAL da tabela de cima.
    total = _first_int(r"^\s*TOTAL PSS:\s+(\d+)", text)
    if total is None:
        total = _first_int(r"^\s*TOTAL:\s+(\d+)", text)
    if total is None:
        total = _first_int(r"^\s*TOTAL\s+(\d+)", text)
    return {
        "pss_kb": total,
        "java_heap_kb": _first_int(r"^\s*Java Heap:\s+(\d+)", text),
        "native_heap_kb": _first_int(r"^\s*Native Heap:\s+(\d+)", text),
    }


def parse_gfxinfo(text: str) -> dict[str, int | float | None]:
    """Quadros, quadros lentos e percentis (ms) de ``dumpsys gfxinfo``."""
    result: dict[str, int | float | None] = {
        "frames": _first_int(r"^\s*Total frames rendered:\s*(\d+)", text),
        "janky_frames": None,
        "janky_pct": None,
    }
    # A linha "Janky frames (legacy):" dos atuais não casa: ali vem "(" antes
    # dos dois-pontos. O percentual sai com vírgula em aparelho em pt-BR.
    janky = re.search(r"^\s*Janky frames:\s*(\d+)\s*\(([\d.,]+)%\)", text, re.MULTILINE)
    if janky:
        result["janky_frames"] = int(janky.group(1))
        result["janky_pct"] = float(janky.group(2).replace(",", "."))
    for percentile in _PERCENTILES:
        result[f"p{percentile}_ms"] = _first_int(
            rf"^\s*{percentile}th percentile:\s*(\d+)ms", text
        )
    return result


def parse_package_version(text: str) -> dict[str, str | int | None]:
    """``versionName`` e ``versionCode`` de ``dumpsys package <pacote>``."""
    name = re.search(r"^\s*versionName=(\S+)", text, re.MULTILINE)
    return {
        "version_name": sanitize_text(name.group(1)) if name else None,
        "version_code": _first_int(r"^\s*versionCode=(\d+)", text),
    }


def sanitize_text(value: str, limit: int = TEXT_LIMIT) -> str | None:
    """Texto vindo do aparelho: só ``[A-Za-z0-9 ._-]``, no máximo ``limit``.

    Acento vira a letra sem acento; o resto some. Assim uma propriedade do
    sistema não leva endereço, marcação ou quebra de linha para o JSON.
    """
    plain = re.sub(r"\s+", " ", unicodedata.normalize("NFKD", value))
    kept = re.sub(r"[^A-Za-z0-9 ._-]", "", plain)
    kept = " ".join(kept.split())[:limit].strip()
    return kept or None


def parse_debuggable(text: str) -> bool | None:
    """O pacote é depurável? Lê ``flags=[ ... ]`` de ``dumpsys package``."""
    flags = re.findall(r"^\s*(?:pkgFlags|flags)=\[([^\]]*)\]", text, re.MULTILINE)
    if not flags:
        return None
    return any("DEBUGGABLE" in line.split() for line in flags)


def parse_sha256(text: str) -> str | None:
    """Hash da saída de ``sha256sum`` (64 dígitos hexadecimais)."""
    match = re.search(r"(?<![0-9a-f])([0-9a-f]{64})(?![0-9a-f])", text)
    return match.group(1) if match else None


def parse_du_kb(text: str) -> int | None:
    """Primeiro campo de ``du -sk`` (kB)."""
    return _first_int(r"^\s*(\d+)\s", text)


def catalog_load_ms(events_text: str) -> int | None:
    """Tempo da tela inicial ao catálogo inteiro, pelo diagnóstico do app.

    Usa o último ``cache_loaded`` e o ``home_slice_loaded`` logo antes dele.
    ``elapsed_ms`` é o relógio monotônico do aparelho e volta a zero quando
    ele reinicia: par com diferença negativa não vale.
    """
    slice_ms: int | None = None
    result: int | None = None
    for line in events_text.splitlines():
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                continue
            elapsed = int(event["elapsed_ms"])
        except (ValueError, KeyError, TypeError):
            continue
        if event.get("event") == "home_slice_loaded":
            slice_ms = elapsed
        elif event.get("event") == "cache_loaded":
            if slice_ms is not None and elapsed >= slice_ms:
                result = elapsed - slice_ms
            else:
                result = None
            slice_ms = None
    return result


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def parse_run(raw: Path, index: int, package: str) -> dict[str, Any]:
    """Uma rodada, a partir dos arquivos ``run<N>-*.txt`` do diretório cru."""
    prefix = f"run{index}-"
    launch = parse_launch_log(_read(raw / f"{prefix}logcat.txt"), package)
    idle = parse_meminfo(_read(raw / f"{prefix}mem-idle.txt"))
    after = parse_meminfo(_read(raw / f"{prefix}mem-after.txt"))
    gfx = parse_gfxinfo(_read(raw / f"{prefix}gfx.txt"))
    return {
        "cold_start_ms": parse_am_start(_read(raw / f"{prefix}start.txt")),
        "displayed_ms": launch["displayed_ms"],
        "fully_drawn_ms": launch["fully_drawn_ms"],
        "pss_idle_kb": idle["pss_kb"],
        "java_heap_kb": idle["java_heap_kb"],
        "native_heap_kb": idle["native_heap_kb"],
        "frames": gfx["frames"],
        "janky_frames": gfx["janky_frames"],
        "janky_pct": gfx["janky_pct"],
        "p50_ms": gfx["p50_ms"],
        "p90_ms": gfx["p90_ms"],
        "p95_ms": gfx["p95_ms"],
        "p99_ms": gfx["p99_ms"],
        "pss_after_kb": after["pss_kb"],
    }


def _flag(value: str) -> bool | None:
    return {"true": True, "false": False}.get(value)


def parse_runs(raw: Path, runs: int, package: str) -> list[dict[str, Any]]:
    return [parse_run(raw, index, package) for index in range(1, runs + 1)]


def unmeasured_reason(runs: list[dict[str, Any]]) -> str | None:
    """Por que a medição não vale: nenhuma abertura ou nenhuma memória."""
    if all(run["cold_start_ms"] is None for run in runs):
        return "nenhuma rodada mediu a abertura a frio (o app abriu?)"
    if all(run["pss_idle_kb"] is None for run in runs):
        return "nenhuma rodada mediu o PSS (o app caiu depois de abrir?)"
    return None


def assemble(args: argparse.Namespace) -> dict[str, Any]:
    raw = Path(args.raw)
    package_dump = _read(raw / "package.txt")
    version = parse_package_version(package_dump)
    sdk = _read(raw / "sdk.txt").strip()
    git_sha = args.git_sha.strip()
    events = raw / "events.jsonl"
    du = raw / "du.txt"
    # Só nome de arquivo PNG simples: nada de caminho na lista de capturas.
    shots = [
        n for n in args.shots.split(",") if re.fullmatch(r"[A-Za-z0-9_-]+\.png", n)
    ]
    bench: dict[str, Any] = {
        "schema": SCHEMA,
        "label": args.label,
        "target": args.target,
        "package": args.package,
        "version_name": version["version_name"],
        "version_code": version["version_code"],
        "git_sha": git_sha if re.fullmatch(r"[0-9a-f]{7,40}", git_sha) else None,
        "git_dirty": _flag(args.git_dirty),
        "apk_sha256": parse_sha256(_read(raw / "apk-sha256.txt")),
        "debuggable": parse_debuggable(package_dump),
        "android_sdk": int(sdk) if sdk.isdigit() and len(sdk) <= 3 else None,
        "device_model": sanitize_text(_read(raw / "model.txt")),
        "physical": _flag(args.physical),
        "started_at": args.started_at,
        "runs": parse_runs(raw, args.runs, args.package),
        "catalog_load_ms": catalog_load_ms(_read(events)) if events.is_file() else None,
        "files_kb": parse_du_kb(_read(du)) if du.is_file() else None,
        "shots": shots,
    }
    if args.playback_pending:
        # Modo de reprodução ainda não medido: o campo existe e fica vazio.
        bench["playback"] = None
    return bench


def _warn_unmeasured(reason: str) -> int:
    print(f"android_bench: aviso: {reason}; nada foi gravado", file=sys.stderr)
    return NO_MEASURE_EXIT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("frames", help="total de quadros de um gfxinfo lido da entrada")
    check = sub.add_parser("check", help="sai com 5 se nenhuma rodada mediu")
    check.add_argument("--raw", required=True)
    check.add_argument("--runs", required=True, type=int)
    check.add_argument("--package", required=True)
    cmd = sub.add_parser("assemble", help="monta o bench.json a partir das saídas")
    cmd.add_argument("--raw", required=True, help="diretório com as saídas cruas")
    cmd.add_argument("--out", required=True, help="arquivo JSON de destino")
    cmd.add_argument("--label", required=True)
    cmd.add_argument("--target", required=True, choices=("phone", "tv"))
    cmd.add_argument("--package", required=True)
    cmd.add_argument("--runs", required=True, type=int)
    cmd.add_argument("--started-at", required=True)
    cmd.add_argument("--git-sha", default="", help="HEAD do checkout")
    cmd.add_argument("--git-dirty", default="", choices=("true", "false", ""))
    cmd.add_argument("--physical", default="", choices=("true", "false", ""))
    cmd.add_argument("--shots", default="", help="nomes separados por vírgula")
    cmd.add_argument("--playback-pending", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "frames":
        print(parse_gfxinfo(sys.stdin.read())["frames"] or 0)
        return 0
    if args.command == "check":
        reason = unmeasured_reason(parse_runs(Path(args.raw), args.runs, args.package))
        return _warn_unmeasured(reason) if reason else 0
    bench = assemble(args)
    reason = unmeasured_reason(bench["runs"])
    if reason:
        return _warn_unmeasured(reason)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(bench, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
