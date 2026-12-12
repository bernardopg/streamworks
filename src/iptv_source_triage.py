"""E3/R8: triagem sanitizada de fontes, com decisão auditável por fonte.

O ``source_ranking`` do ``validation.json`` já traz volume, taxa fresca,
estabilidade de 7/30 dias, classes de falha e custo de probe. Faltava o que
decide uma quarentena sem perder cobertura: quantos streams válidos **só**
aquela fonte entrega no run (contribuição exclusiva entre fontes), como o
fetch dela falhou e qual o efeito projetado de tirá-la do fetch.

A saída nunca contém URL, query, token nem credencial: só o nome da fonte do
``sources.txt``/discovery, contadores e rótulos fechados. A decisão é uma
recomendação; a automação semanal continua aplicando sozinha apenas o caso
``dead`` (0% em toda a janela), conforme E3.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from collections.abc import Set as AbstractSet
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
from typing import Any, Iterable, Mapping

from iptv_number_format import fmt_decimal, fmt_int, fmt_pct

TRIAGE_SCHEMA = "streamworks-source-triage/v1"
# Abaixo de 20 testes frescos a taxa é ruído (mesmo piso de suggest_quarantine).
MIN_TESTED = 20
# Mesmo limiar da quarentena automática do source-health.
LOW_RATE_PCT = 10.0
# Queda de estabilidade recente que merece revisão mesmo acima do limiar.
DECLINE_PP = 15.0
# AUD-47: forma única do motivo "fix"; o resumo do Telegram e o relatório
# usam o mesmo texto.
FIX_FETCH_ACTION = "corrigir a URL ou o espelho"
FETCH_FAILURE_KINDS = {
    "dns",
    "timeout",
    "http_4xx",
    "http_5xx",
    "mirror_expired",
    "other",
}
DECISIONS = ("fix", "quarantine", "review", "keep")
_DECISION_ORDER = {name: index for index, name in enumerate(DECISIONS)}


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def fetch_failure_kind(row: Mapping[str, Any]) -> str:
    """Classe fechada do fetch de uma fonte, sem expor o detalhe bruto."""
    status = str(row.get("status", "")).casefold()
    if status == "ok":
        return "ok"
    if status == "recovered":
        return "mirror"
    if status == "backoff" or row.get("backoff_skipped"):
        return "backoff"
    text = f"{status} {str(row.get('detail', '')).casefold()}"
    if "mirror" in text and ("expir" in text or "cache" in text):
        return "mirror_expired"
    if "dns" in text or "resolve" in text or "name or service" in text:
        return "dns"
    if "timeout" in text or "timed out" in text:
        return "timeout"
    if "http=4" in text or "http_4" in text:
        return "http_4xx"
    if "http=5" in text or "http_5" in text:
        return "http_5xx"
    return "other"


def fetch_kinds(rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Nome da fonte -> classe do fetch; a pior observação vence duplicatas."""
    result: dict[str, str] = {}
    for row in rows:
        name = str(row.get("name") or "")
        if not name:
            continue
        kind = fetch_failure_kind(row)
        if result.get(name) in FETCH_FAILURE_KINDS and kind not in FETCH_FAILURE_KINDS:
            continue
        result[name] = kind
    return result


def config_states(lines: Iterable[str]) -> dict[str, str]:
    """Nome -> ``active``/``quarantined`` a partir das linhas do sources.txt."""
    states: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or "|" not in line:
            continue
        commented = line.startswith("#")
        parts = line.lstrip("#").strip().split("|")
        name = parts[0].strip()
        # Exige URL no segundo campo: o cabeçalho "# name|url|..." e comentários
        # com pipe não são fontes.
        if not name or " " in name or len(parts) < 2 or "://" not in parts[1]:
            continue
        if commented:
            states.setdefault(name, "quarantined")
        else:
            states[name] = "active"
    return states


def cross_source_unique_valid(conn: sqlite3.Connection, run_id: str) -> dict[str, int]:
    """Válidos do run que chegaram por uma única fonte, agrupados por nome.

    Um mesmo nome aparece em várias linhas de ``sources`` (camadas brutas e
    renderizadas por run); contar por nome distinto evita que a própria fonte
    conte como "outra" fonte do mesmo stream.
    """
    rows = conn.execute(
        """
        WITH o AS (
          SELECT DISTINCT s.name AS name, so.variant_id AS variant_id
          FROM stream_origins so JOIN sources s USING(source_id)
          WHERE so.run_id = ?
        ),
        ok AS (
          SELECT o.name, o.variant_id FROM o
          JOIN validation_results v
            ON v.run_id = ? AND v.variant_id = o.variant_id AND v.status = 'ok'
        ),
        alone AS (
          SELECT variant_id FROM ok GROUP BY variant_id HAVING COUNT(*) = 1
        )
        SELECT ok.name, COUNT(*) FROM ok JOIN alone USING(variant_id)
        GROUP BY ok.name
        """,
        (run_id, run_id),
    ).fetchall()
    return {str(name): int(count) for name, count in rows}


def decide(row: Mapping[str, Any]) -> tuple[str, str]:
    """Regra documentada da decisão (manter, corrigir, quarentenar, revisar)."""
    fetch = str(row.get("fetch") or "ok")
    tested = _int(row.get("fresh_tested"))
    rate = _float(row.get("fresh_success_rate")) or 0.0
    unique = _int(row.get("unique_valid"))
    uptime_7d = _float(row.get("fresh_uptime_7d"))
    uptime_30d = _float(row.get("fresh_uptime_30d"))
    if fetch in FETCH_FAILURE_KINDS:
        if row.get("config") == "discovered":
            return (
                "quarantine",
                f"fonte descoberta com fetch falho ({fetch}); o backoff de "
                "discovery (D14) já adia novas tentativas",
            )
        return "fix", f"fetch falhou ({fetch}); {FIX_FETCH_ACTION}"
    if tested >= MIN_TESTED and rate < LOW_RATE_PCT:
        if unique == 0:
            return (
                "quarantine",
                f"{fmt_pct(rate)} válido em {fmt_int(tested)} testes e nenhum "
                "válido exclusivo",
            )
        return (
            "review",
            f"{fmt_pct(rate)} válido, mas {fmt_int(unique)} válidos só existem "
            "nesta fonte",
        )
    if (
        uptime_7d is not None
        and uptime_30d is not None
        and uptime_30d - uptime_7d >= DECLINE_PP
    ):
        return (
            "review",
            f"estabilidade caiu {fmt_decimal(uptime_30d - uptime_7d)}pp (30d -> 7d)",
        )
    return "keep", "contribuição e estabilidade dentro do esperado"


def build_source_triage(
    ranking: Iterable[Mapping[str, Any]],
    *,
    unique_valid: Mapping[str, int],
    fetch: Mapping[str, str],
    config: Mapping[str, str],
    run_id: str = "",
    report_date: str = "",
    limit: int = 10,
    discovered_quarantined: AbstractSet[str] = frozenset(),
) -> dict[str, Any]:
    """Monta o relatório; ``worst`` lista as ``limit`` fontes mais caras.

    ``applied`` indica que a decisão já está em vigor: fonte comentada no
    sources.txt (o cofre ainda retesta uma amostra), fonte descoberta em
    quarentena por TTL ou contida pelo backoff de discovery.
    """
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in ranking:
        name = str(item.get("source") or "")
        if not name or name in seen:
            continue
        seen.add(name)
        tested = _int(item.get("fresh_tested", item.get("tested")))
        valid = _int(item.get("fresh_valid", item.get("valid")))
        row: dict[str, Any] = {
            "source": name,
            "config": config.get(name, "discovered"),
            "fetch": fetch.get(name, "ok"),
            "total": _int(item.get("total")),
            "fresh_tested": tested,
            "fresh_valid": valid,
            "fresh_success_rate": round(100.0 * valid / tested, 2) if tested else 0.0,
            "unique_valid": _int(unique_valid.get(name)),
            "fresh_uptime_7d": _float(item.get("fresh_uptime_7d")),
            "fresh_uptime_30d": _float(item.get("fresh_uptime_30d")),
            "wasted_probe_seconds": round(
                _float(item.get("wasted_probe_seconds")) or 0.0, 1
            ),
            "failure_classes": {
                str(key): _int(value)
                for key, value in dict(item.get("failure_classes") or {}).items()
                if key != "functional" and _int(value)
            },
        }
        decision, reason = decide(row)
        row["decision"] = decision
        row["reason"] = reason
        # Efeito projetado de tirar a fonte do fetch: testes e custo de probe
        # poupados por run contra válidos exclusivos perdidos (os não
        # exclusivos continuam chegando pelas outras fontes).
        row["projected_quarantine"] = {
            "tests_saved": tested,
            "probe_seconds_saved": row["wasted_probe_seconds"],
            "unique_valid_lost": row["unique_valid"],
        }
        sources.append(row)

    # Fonte cujo fetch falhou não chega ao ranking (nenhuma entrada
    # normalizada), mas é justamente a que precisa de correção.
    for name, kind in sorted(fetch.items()):
        if name in seen or kind not in FETCH_FAILURE_KINDS:
            continue
        seen.add(name)
        row = {
            "source": name,
            "config": config.get(name, "discovered"),
            "fetch": kind,
            "total": 0,
            "fresh_tested": 0,
            "fresh_valid": 0,
            "fresh_success_rate": 0.0,
            "unique_valid": _int(unique_valid.get(name)),
            "fresh_uptime_7d": None,
            "fresh_uptime_30d": None,
            "wasted_probe_seconds": 0.0,
            "failure_classes": {},
        }
        decision, reason = decide(row)
        row["decision"] = decision
        row["reason"] = reason
        row["projected_quarantine"] = {
            "tests_saved": 0,
            "probe_seconds_saved": 0.0,
            "unique_valid_lost": row["unique_valid"],
        }
        sources.append(row)

    for row in sources:
        row["applied"] = row["decision"] == "keep" or (
            row["decision"] == "quarantine"
            and (
                row["config"] == "quarantined"
                or row["source"] in discovered_quarantined
                or (row["config"] == "discovered" and row["fetch"] != "ok")
            )
        )

    def cost(row: Mapping[str, Any]) -> tuple[int, int, float, int]:
        return (
            1 if row["applied"] else 0,
            _DECISION_ORDER[str(row["decision"])],
            -float(row["wasted_probe_seconds"]),
            -_int(row["fresh_tested"]) + _int(row["fresh_valid"]),
        )

    sources.sort(key=cost)
    worst = [row for row in sources if row["decision"] != "keep"][: max(0, limit)]
    totals: dict[str, int] = dict.fromkeys(DECISIONS, 0)
    for row in sources:
        totals[str(row["decision"])] += 1
    fetch_summary: dict[str, int] = {}
    for kind in fetch.values():
        fetch_summary[kind] = fetch_summary.get(kind, 0) + 1
    safe = [
        row for row in sources if row["decision"] == "quarantine" and not row["applied"]
    ]
    return {
        "schema": TRIAGE_SCHEMA,
        "run_id": run_id,
        "report_date": report_date,
        "thresholds": {
            "min_tested": MIN_TESTED,
            "low_rate_pct": LOW_RATE_PCT,
            "decline_pp": DECLINE_PP,
        },
        "decisions": totals,
        "fetch_classes": dict(sorted(fetch_summary.items())),
        "projected_safe_quarantine": {
            "sources": len(safe),
            "tests_saved": sum(_int(row["fresh_tested"]) for row in safe),
            "probe_seconds_saved": round(
                sum(float(row["wasted_probe_seconds"]) for row in safe), 1
            ),
            "unique_valid_lost": 0,
        },
        "worst": worst,
        "sources": sources,
    }


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_source_triage(
    *,
    reports_dir: Path,
    catalog_path: Path,
    sources_path: Path,
    report_date: str,
    limit: int = 10,
    write: bool = True,
    discovered_urls: Mapping[str, str] | None = None,
    quarantine_path: Path | None = None,
    apply_discovered: bool = False,
) -> dict[str, Any]:
    """Lê os artefatos do dia, calcula a triagem e grava ``source_triage.json``.

    Com ``apply_discovered`` as descobertas de decisão ``quarantine`` entram na
    quarentena por TTL antes da gravação, e o relatório já as marca em vigor.
    """
    day = reports_dir / report_date
    validation = _read_json(day / "validation.json")
    if not isinstance(validation, dict):
        raise FileNotFoundError(f"validation.json ausente em {day}")
    ranking = [
        row for row in validation.get("source_ranking") or [] if isinstance(row, dict)
    ]
    run_id = str(validation.get("run_id") or "")
    fetch_rows = _read_json(day / "fetch.json")
    unique: dict[str, int] = {}
    if run_id and catalog_path.exists():
        uri = f"file:{catalog_path}?mode=ro"
        # closing(): o context manager do sqlite3 só faz commit, não fecha.
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            unique = cross_source_unique_valid(conn, run_id)
    try:
        lines = sources_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    urls: dict[str, str] = {}
    for name, url in (discovered_urls or {}).items():
        urls[name] = url
        urls.setdefault(source_slug(name), url)
    active: set[str] = set()
    if quarantine_path is not None:
        fingerprints = active_discovered_quarantine(quarantine_path, report_date)
        active = {
            name for name, url in urls.items() if url_fingerprint(url) in fingerprints
        }
    report = build_source_triage(
        ranking,
        discovered_quarantined=active,
        unique_valid=unique,
        fetch=fetch_kinds(row for row in (fetch_rows or []) if isinstance(row, dict)),
        config=config_states(lines),
        run_id=run_id,
        report_date=report_date,
        limit=limit,
    )
    if apply_discovered and quarantine_path is not None:
        created = apply_discovered_quarantine(
            report, urls, path=quarantine_path, today=report_date
        )
        names = {entry["source"] for entry in created}
        for row in report["sources"]:
            if row["source"] in names:
                row["applied"] = True
        report["discovered_quarantine_applied"] = created
        pending = [
            row
            for row in report["sources"]
            if row["decision"] == "quarantine" and not row["applied"]
        ]
        report["projected_safe_quarantine"] = {
            "sources": len(pending),
            "tests_saved": sum(_int(row["fresh_tested"]) for row in pending),
            "probe_seconds_saved": round(
                sum(float(row["wasted_probe_seconds"]) for row in pending), 1
            ),
            "unique_valid_lost": 0,
        }
    if write:
        target = day / "source_triage.json"
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(target)
    return report


def format_summary(report: Mapping[str, Any], limit: int = 10) -> str:
    """Resumo curto para Telegram/log com as piores fontes e a decisão.

    Números em pt-BR (AUD-47): ``1.234 testes/run poupados``.
    """
    totals = report.get("decisions") or {}
    safe = report.get("projected_safe_quarantine") or {}
    lines = [
        "🧭 Triagem de fontes: "
        + ", ".join(f"{key} {fmt_int(totals.get(key, 0))}" for key in DECISIONS),
        f"   quarentena segura pendente: {fmt_int(safe.get('sources', 0))} fontes, "
        f"{fmt_int(safe.get('tests_saved', 0))} testes/run poupados, 0 válidos exclusivos "
        "perdidos",
    ]
    for row in list(report.get("worst") or [])[:limit]:
        mark = " (em vigor)" if row.get("applied") else ""
        lines.append(f"   • {row['source']}: {row['decision']}{mark} — {row['reason']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# R8: quarentena progressiva de fontes descobertas
# ---------------------------------------------------------------------------
# Fontes do discovery não têm linha no sources.txt para comentar e mudam de
# nome a cada descoberta; a chave estável é o SHA-256 da URL (nunca a URL).
# A quarentena expira sozinha: na expiração a fonte volta ao fetch e é medida
# de novo. Reincidência dobra o prazo (14, 28, 56 e no máximo 112 dias).
DISCOVERED_QUARANTINE_SCHEMA = "streamworks-discovered-quarantine/v1"
DISCOVERED_QUARANTINE_BASE_DAYS = 14
DISCOVERED_QUARANTINE_MAX_DAYS = 112


def source_slug(name: str) -> str:
    """Mesmo slug do ``iptv_pipeline.slugify``: o ranking usa o nome slugificado
    (``disc-x-040``) e o arquivo de discovery o nome bruto (``disc_x_040``)."""
    return re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-") or "item"


def url_fingerprint(url: str) -> str:
    return sha256(url.encode("utf-8")).hexdigest()


def load_discovered_quarantine(path: Path) -> dict[str, dict[str, Any]]:
    data = _read_json(path)
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return {}
    return {
        str(key): dict(value)
        for key, value in entries.items()
        if isinstance(value, dict)
    }


def active_discovered_quarantine(path: Path, today: str) -> set[str]:
    """Fingerprints em quarentena vigente (``until`` posterior a ``today``)."""
    return {
        key
        for key, entry in load_discovered_quarantine(path).items()
        if str(entry.get("until", "")) > today
    }


def apply_discovered_quarantine(
    report: Mapping[str, Any],
    discovered_urls: Mapping[str, str],
    *,
    path: Path,
    today: str,
) -> list[dict[str, Any]]:
    """Quarentena por TTL das descobertas com decisão ``quarantine`` pendente.

    ``discovered_urls`` mapeia nome da fonte descoberta para a URL do arquivo
    de discovery vigente; a URL só é usada para calcular o fingerprint.
    Devolve as entradas criadas/renovadas (sem URL).
    """
    entries = load_discovered_quarantine(path)
    applied: list[dict[str, Any]] = []
    reference = date.fromisoformat(today)
    for row in report.get("sources") or []:
        if row.get("decision") != "quarantine" or row.get("applied"):
            continue
        if row.get("config") != "discovered":
            continue
        url = discovered_urls.get(str(row.get("source")))
        if not url:
            continue
        key = url_fingerprint(url)
        previous = entries.get(key, {})
        if str(previous.get("until", "")) > today:
            continue
        strikes = _int(previous.get("strikes")) + 1
        days = min(
            DISCOVERED_QUARANTINE_BASE_DAYS * 2 ** (strikes - 1),
            DISCOVERED_QUARANTINE_MAX_DAYS,
        )
        entry = {
            "source": str(row.get("source")),
            "since": today,
            "until": (reference + timedelta(days=days)).isoformat(),
            "strikes": strikes,
            "reason": str(row.get("reason", ""))[:200],
        }
        entries[key] = entry
        applied.append(entry)
    if applied:
        payload = {"schema": DISCOVERED_QUARANTINE_SCHEMA, "entries": entries}
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(path)
    return applied
