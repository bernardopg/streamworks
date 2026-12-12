"""PIPE-06: política de custo por fonte em modo sombra.

Poucas fontes concentram o custo de validação, e grupos inteiros gastam
probe sem nenhuma aprovação. Este módulo propõe, por fonte, ordem, frequência
e quarentena pelo custo por válido, sem tirar canal que só ela entrega, e
relata o antes e o depois por fonte e por host. **Não aplica nada**: o
relatório (``source_policy.json`` no diretório do dia) é a decisão auditável;
como nada muda no fetch nem na validação, não há o que reverter. Aplicar a
política fica para quando o relatório de alguns dias mostrar que ela é segura.

Entradas, todas do run publicado:

- ``source_ranking`` do ``validation.json``: testes frescos, válidos frescos,
  segundos de probe, custo por válido, estabilidade de 30 dias e diversidade
  de hosts;
- ``catalog.db``: os válidos do run com a fonte de origem, o canal
  (``channel_resolutions.channel_key``) e o host.

Regras (as constantes abaixo ficam no relatório, em ``thresholds``):

- ``quarantine``: a fonte não entrega nenhum canal exclusivo e, com testes
  suficientes, aprova menos de ``LOW_RATE_PCT`` ou custa mais de
  ``QUARANTINE_COST_S`` por válido;
- ``weekly``: sem canal exclusivo e cara (mais de ``WEEKLY_COST_S`` por
  válido) ou instável (estabilidade de 30 dias abaixo de
  ``UNSTABLE_PCT``);
- ``daily``: o resto, inclusive toda fonte com canal exclusivo;
- a ordem proposta é do menor custo por válido para o maior.

Canal exclusivo é canal com válido no run que só chega por aquela fonte. Como
nenhuma fonte com canal exclusivo perde frequência, a cobertura de canais do
"depois" é igual à do "antes"; o relatório confere isso em ``coverage``.

A saída não tem URL, query, token nem credencial: só nomes de fonte, hosts e
contadores, como a triagem de fontes (E3/R8).
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from iptv_number_format import fmt_int, fmt_pct

POLICY_SCHEMA = "streamworks-source-policy/v1"
MIN_TESTED = 20
LOW_RATE_PCT = 10.0
QUARANTINE_COST_S = 120.0
WEEKLY_COST_S = 30.0
UNSTABLE_PCT = 50.0
#: Fonte protegida por canal exclusivo, mas que gasta mais que isto de probe
#: por canal exclusivo: fica marcada para revisão humana (não muda de
#: frequência; quem decide é o dono, olhando quais canais são).
REVIEW_SECONDS_PER_EXCLUSIVE = 600.0
#: Uma fonte semanal custa, por dia, um sétimo do que custava.
WEEKLY_SHARE = 1 / 7
FREQUENCY_SHARE = {"daily": 1.0, "weekly": WEEKLY_SHARE, "quarantine": 0.0}


def _float(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def load_run_valid(conn: sqlite3.Connection, run_id: str) -> list[tuple[str, str, str]]:
    """``(fonte, canal, host)`` de cada válido do run, uma linha por origem."""
    rows = conn.execute(
        """
        WITH o AS (
          SELECT DISTINCT s.name AS source, so.variant_id AS variant_id
          FROM stream_origins so JOIN sources s USING(source_id)
          WHERE so.run_id = ?
        )
        SELECT o.source, c.channel_key, COALESCE(st.host, '')
        FROM o
        JOIN validation_results v
          ON v.run_id = ? AND v.variant_id = o.variant_id AND v.status = 'ok'
        JOIN channel_resolutions c
          ON c.run_id = ? AND c.variant_id = o.variant_id
        JOIN stream_variants sv ON sv.variant_id = o.variant_id
        JOIN streams st ON st.stream_id = sv.stream_id
        """,
        (run_id, run_id, run_id),
    ).fetchall()
    return [(str(s), str(c), str(h).lower()) for s, c, h in rows]


def decide(row: Mapping[str, Any]) -> tuple[str, str]:
    """``(frequência, motivo)`` proposta para uma fonte."""
    exclusive = _int(row.get("exclusive_channels"))
    tested = _int(row.get("fresh_tested"))
    rate = _float(row.get("fresh_success_rate")) or 0.0
    cost = _float(row.get("cost_per_valid_s"))
    stability = _float(row.get("stability_30d_pct"))
    if exclusive:
        return "daily", f"{fmt_int(exclusive)} canais só existem nesta fonte"
    if tested >= MIN_TESTED and rate < LOW_RATE_PCT:
        return (
            "quarantine",
            f"{fmt_pct(rate)} válido em {fmt_int(tested)} testes e nenhum canal "
            "exclusivo",
        )
    # Sem válido fresco a taxa é 0% e a regra acima já decidiu: aqui há custo.
    if tested >= MIN_TESTED and cost is not None and cost > QUARANTINE_COST_S:
        return "quarantine", f"{fmt_int(cost)} s por válido e nenhum canal exclusivo"
    if cost is not None and cost > WEEKLY_COST_S:
        return "weekly", f"{fmt_int(cost)} s por válido e nenhum canal exclusivo"
    if stability is not None and stability < UNSTABLE_PCT:
        return (
            "weekly",
            f"estabilidade de {fmt_pct(stability, 0)} em 30 dias e nenhum canal "
            "exclusivo",
        )
    return "daily", "custo e estabilidade dentro do esperado"


def build_policy(
    ranking: Iterable[Mapping[str, Any]],
    valid: Iterable[tuple[str, str, str]],
    *,
    run_id: str = "",
    report_date: str = "",
    previous: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Relatório da política: decisão por fonte, antes/depois e cobertura."""
    channels_of: dict[str, set[str]] = defaultdict(set)
    sources_of_channel: dict[str, set[str]] = defaultdict(set)
    host_valid: dict[tuple[str, str], int] = defaultdict(int)
    for source, channel, host in valid:
        channels_of[source].add(channel)
        sources_of_channel[channel].add(source)
        host_valid[(source, host)] += 1

    rank = {
        str(item.get("source") or ""): item for item in ranking if item.get("source")
    }
    sources: list[dict[str, Any]] = []
    for name in sorted(set(rank) | set(channels_of)):
        item = rank.get(name, {})
        tested = _int(item.get("fresh_tested"))
        fresh_valid = _int(item.get("fresh_valid"))
        probe = _float(item.get("fresh_probe_seconds")) or 0.0
        cost = _float(item.get("probe_cost_per_fresh_valid_seconds"))
        if cost is None and fresh_valid:
            cost = probe / fresh_valid
        row: dict[str, Any] = {
            "source": name,
            "fresh_tested": tested,
            "fresh_valid": fresh_valid,
            "fresh_success_rate": round(100.0 * fresh_valid / tested, 2)
            if tested
            else 0.0,
            "probe_seconds": round(probe, 1),
            "cost_per_valid_s": None if cost is None else round(cost, 3),
            "stability_30d_pct": _float(item.get("stability_30d_pct")),
            "host_diversity": _int(item.get("host_diversity")),
            "channels": len(channels_of.get(name, ())),
            "exclusive_channels": sum(
                1
                for channel in channels_of.get(name, ())
                if len(sources_of_channel[channel]) == 1
            ),
        }
        frequency, reason = decide(row)
        share = FREQUENCY_SHARE[frequency]
        row["frequency"] = frequency
        row["reason"] = reason
        exclusive = row["exclusive_channels"]
        per_exclusive = probe / exclusive if exclusive else None
        row["probe_seconds_per_exclusive_channel"] = (
            None if per_exclusive is None else round(per_exclusive, 1)
        )
        row["review"] = bool(
            per_exclusive is not None and per_exclusive > REVIEW_SECONDS_PER_EXCLUSIVE
        )
        row["after"] = {
            "tests_per_day": round(tested * share, 1),
            "probe_seconds_per_day": round(probe * share, 1),
        }
        sources.append(row)

    # Ordem proposta: do menor custo por válido ao maior; sem custo medido
    # (nenhum válido fresco) vai para o fim.
    order = sorted(
        (row for row in sources if row["frequency"] != "quarantine"),
        key=lambda row: (
            row["cost_per_valid_s"] is None,
            row["cost_per_valid_s"] or 0.0,
            row["source"],
        ),
    )
    for position, row in enumerate(order, start=1):
        row["order"] = position
    for row in sources:
        row.setdefault("order", None)

    by_source = {row["source"]: row for row in sources}
    hosts: dict[str, dict[str, Any]] = {}
    for (source, host), count in host_valid.items():
        entry = hosts.setdefault(
            host or "(sem host)",
            {"valid_before": 0, "valid_after_per_day": 0.0, "sources": 0},
        )
        share = FREQUENCY_SHARE[by_source[source]["frequency"]]
        entry["valid_before"] += count
        entry["valid_after_per_day"] = round(
            entry["valid_after_per_day"] + count * share, 1
        )
        entry["sources"] += 1

    kept = {name for name, row in by_source.items() if row["frequency"] != "quarantine"}
    covered_after = {
        channel for channel, owners in sources_of_channel.items() if owners & kept
    }
    lost = sorted(set(sources_of_channel) - covered_after)
    totals_before = {
        "tests": sum(row["fresh_tested"] for row in sources),
        "probe_seconds": round(sum(row["probe_seconds"] for row in sources), 1),
    }
    totals_after = {
        "tests_per_day": round(
            sum(row["after"]["tests_per_day"] for row in sources), 1
        ),
        "probe_seconds_per_day": round(
            sum(row["after"]["probe_seconds_per_day"] for row in sources), 1
        ),
    }
    counts = {name: 0 for name in FREQUENCY_SHARE}
    for row in sources:
        counts[row["frequency"]] += 1
    changes: list[dict[str, str]] = []
    if previous:
        before = {
            str(row.get("source")): str(row.get("frequency"))
            for row in previous.get("sources") or []
            if isinstance(row, Mapping)
        }
        changes = [
            {
                "source": row["source"],
                "from": before[row["source"]],
                "to": row["frequency"],
            }
            for row in sources
            if row["source"] in before and before[row["source"]] != row["frequency"]
        ]
    return {
        "schema": POLICY_SCHEMA,
        "mode": "shadow",
        "applied": False,
        "run_id": run_id,
        "report_date": report_date,
        "thresholds": {
            "min_tested": MIN_TESTED,
            "low_rate_pct": LOW_RATE_PCT,
            "quarantine_cost_s": QUARANTINE_COST_S,
            "weekly_cost_s": WEEKLY_COST_S,
            "unstable_pct": UNSTABLE_PCT,
            "review_seconds_per_exclusive": REVIEW_SECONDS_PER_EXCLUSIVE,
        },
        "frequencies": counts,
        "before": totals_before,
        "after": totals_after,
        "coverage": {
            "channels_before": len(sources_of_channel),
            "channels_after": len(covered_after),
            "preserved": not lost,
            "lost": lost[:20],
        },
        "changes_since_previous": changes,
        "review": [
            {
                "source": row["source"],
                "probe_seconds": row["probe_seconds"],
                "exclusive_channels": row["exclusive_channels"],
                "probe_seconds_per_exclusive_channel": row[
                    "probe_seconds_per_exclusive_channel"
                ],
            }
            for row in sorted(
                (r for r in sources if r["review"]),
                key=lambda r: -(r["probe_seconds_per_exclusive_channel"] or 0.0),
            )
        ],
        "sources": sorted(
            sources, key=lambda row: (-(row["probe_seconds"] or 0.0), row["source"])
        ),
        "hosts": dict(
            sorted(hosts.items(), key=lambda item: (-item[1]["valid_before"], item[0]))
        ),
    }


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_source_policy(
    *, reports_dir: Path, catalog_path: Path, report_date: str, write: bool = True
) -> dict[str, Any]:
    """Lê o dia, monta o relatório e grava ``source_policy.json``."""
    day = reports_dir / report_date
    validation = _read_json(day / "validation.json")
    if not isinstance(validation, dict):
        raise FileNotFoundError(f"validation.json ausente em {day}")
    run_id = str(validation.get("run_id") or "")
    ranking = [
        row for row in validation.get("source_ranking") or [] if isinstance(row, dict)
    ]
    valid: list[tuple[str, str, str]] = []
    if run_id and catalog_path.exists():
        with closing(sqlite3.connect(f"file:{catalog_path}?mode=ro", uri=True)) as conn:
            valid = load_run_valid(conn, run_id)
    previous = None
    earlier = sorted(
        path
        for path in reports_dir.glob("*/source_policy.json")
        if path.parent.name < report_date
    )
    if earlier:
        loaded = _read_json(earlier[-1])
        previous = loaded if isinstance(loaded, dict) else None
    report = build_policy(
        ranking, valid, run_id=run_id, report_date=report_date, previous=previous
    )
    if write:
        target = day / "source_policy.json"
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(target)
    return report


def format_summary(report: Mapping[str, Any], limit: int = 10) -> str:
    """Resumo curto para log, terminal e Telegram (números em pt-BR, AUD-47)."""
    freq = report.get("frequencies") or {}
    before = report.get("before") or {}
    after = report.get("after") or {}
    coverage = report.get("coverage") or {}
    lines = [
        "Política de custo por fonte (modo sombra, nada aplicado)",
        "  fontes: "
        + ", ".join(f"{name} {fmt_int(freq.get(name, 0))}" for name in FREQUENCY_SHARE),
        f"  probe por dia: {fmt_int(before.get('probe_seconds', 0))} s -> "
        f"{fmt_int(after.get('probe_seconds_per_day', 0))} s; testes: "
        f"{fmt_int(before.get('tests', 0))} -> "
        f"{fmt_int(after.get('tests_per_day', 0))}",
        f"  canais: {fmt_int(coverage.get('channels_before', 0))} -> "
        f"{fmt_int(coverage.get('channels_after', 0))}"
        + (" (preservados)" if coverage.get("preserved") else " (PERDA)"),
    ]
    for row in [
        r for r in report.get("sources") or [] if r.get("frequency") != "daily"
    ][:limit]:
        lines.append(
            f"  {row['frequency']:<10} {row['source'][:48]:<48} {row['reason']}"
        )
    review = report.get("review") or []
    if review:
        lines.append(f"  revisar ({len(review)}): caras por canal exclusivo")
        for row in review[:limit]:
            lines.append(
                f"    {row['source'][:48]:<48} {fmt_int(row['probe_seconds'])} s para "
                f"{fmt_int(row['exclusive_channels'])} canais exclusivos"
            )
    return "\n".join(lines)
