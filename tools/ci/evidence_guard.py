#!/usr/bin/env python3
"""Recusa decisões automáticas sobre fontes e hosts com evidência degradada.

O host-block e o source-health decidem a partir dos últimos runs: um host com
0% de sucesso em três runs é bloqueado por 14 dias, uma fonte abaixo de 10% vai
para a quarentena. Isso pressupõe que a falha é do host ou da fonte. Quando o
próprio validador está sobrecarregado, quase tudo falha por timeout e a
decisão vira dano: no homelab (2 núcleos), os dailies de 24 a 30/11/2026
rodaram com 56 workers, a fração transitória subiu para 40-74% (8-17% nos
dailies saudáveis do laptop) e o auto-block tirou do inventário ~30 hosts
saudáveis (FAST da Roku, Tubi, sofast, MediaTailor), enquanto o source-health
quarentenou fontes boas. Os candidatos caíram pela metade.

Este guard lê ``failure_classes.transient / fresh_tested`` dos últimos runs com
relatório. Se algum passa do teto, sai com 3 e explica; os wrappers seguem só
com o relatório, sem aplicar nada. Ausência de relatório não bloqueia: sem
evidência, as próprias análises não têm o que aplicar.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from iptv_number_format import fmt_pct  # noqa: E402
from iptv_report_archive import available_report_days, read_report_json  # noqa: E402

DEGRADED = 3
DEFAULT_RUNS = 3
# Maior fração saudável medida: 29,3% (full de 14/11/2026, que testa até os
# hosts difíceis). Menor fração degradada: 40,2% (daily de 29/11/2026).
DEFAULT_MAX_TRANSIENT_PCT = 35.0


def transient_pct(payload: dict[str, Any]) -> float | None:
    """Porcentagem transitória do run, ou ``None`` sem base para calcular."""
    tested = payload.get("fresh_tested")
    classes = payload.get("failure_classes")
    if not isinstance(tested, int) or tested <= 0 or not isinstance(classes, dict):
        return None
    transient = classes.get("transient", 0)
    if not isinstance(transient, int) or transient < 0:
        return None
    return 100.0 * transient / tested


def recent_runs(reports_dir: Path, runs: int) -> list[tuple[str, float]]:
    """Os ``runs`` relatórios de validação mais recentes que têm a métrica."""
    found: list[tuple[str, float]] = []
    for day in reversed(available_report_days(reports_dir)):
        payload = read_report_json(reports_dir, day, "validation.json")
        if not isinstance(payload, dict):
            continue  # run interrompido antes do validate, ou relatório ilegível
        pct = transient_pct(payload)
        if pct is None:
            continue
        found.append((day, pct))
        if len(found) >= runs:
            break
    return found


def evaluate(found: list[tuple[str, float]], max_pct: float) -> tuple[bool, str]:
    if not found:
        return True, "evidência: nenhum relatório de validação recente"
    # AUD-47: o veredito chega ao Telegram (auto-block, source-health): 12,3%.
    detail = ", ".join(f"{day} {fmt_pct(pct)}" for day, pct in found)
    degraded = [day for day, pct in found if pct > max_pct]
    if degraded:
        return False, (
            f"evidência degradada: transitórios acima de {fmt_pct(max_pct, 0)} em "
            f"{', '.join(degraded)} ({detail}); validador sobrecarregado ou rede "
            "instável, nada é aplicado"
        )
    return (
        True,
        f"evidência saudável: transitórios {detail} (teto {fmt_pct(max_pct, 0)})",
    )


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reports-dir", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    parser.add_argument(
        "--max-transient-pct",
        type=float,
        default=_env_float(
            "IPTV_EVIDENCE_MAX_TRANSIENT_PCT", DEFAULT_MAX_TRANSIENT_PCT
        ),
    )
    args = parser.parse_args(argv)

    healthy, message = evaluate(
        recent_runs(args.reports_dir, max(1, args.runs)), args.max_transient_pct
    )
    print(message)
    return 0 if healthy else DEGRADED


if __name__ == "__main__":
    raise SystemExit(main())
