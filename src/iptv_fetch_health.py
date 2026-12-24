"""AUD-51: histórico de falha de fetch por fonte, com a classe do erro.

A quarentena automática olha a taxa de streams válidos; não havia regra para
"o fetch desta fonte falha há dias com erro que não volta". Depois da AUD-41
(só fontes brasileiras), 12 de 172 fontes davam 404 todo dia: 7% de falha,
acima do piso de aviso, e todo daily saía "degradado" pelo mesmo motivo.

Aqui o fetch registra, por nome de fonte, a classe da falha e há quantos dias
seguidos ela se repete:

- **permanente:** HTTP 404, 410 ou 451, e resposta 200 sem playlist dentro
  (arquivo vazio ou apagado pelo dono). Não volta sozinha.
- **transitória:** timeout, DNS, 5xx, 403, 429 e o resto. Segue no backoff.

Fonte com falha permanente por ``MIN_DAYS`` dias vira proposta de
arquivamento no source-health e deixa de contar no aviso de fetch do run.

O estado guarda só o nome da fonte, nunca URL nem credencial.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

SCHEMA = "iptv-source-fetch-failures/v1"
PERMANENT = "permanent"
TRANSIENT = "transient"
#: Dias seguidos de falha permanente até a fonte virar proposta de arquivo.
MIN_DAYS = max(1, int(os.environ.get("IPTV_FETCH_DEAD_MIN_DAYS", "5")))
_PERMANENT_STATUS = {404: "http 404", 410: "http 410", 451: "http 451 (DMCA)"}
_HTTP_RE = re.compile(r"\bhttp=(\d{3})\b", re.IGNORECASE)
_VERSIONED_RE = re.compile(r"[_-]v\d+\.[A-Za-z0-9]+$")


def classify(detail: object, http_status: object = None) -> tuple[str, str]:
    """``(classe, motivo)`` de uma falha de fetch, pelo detalhe do manifesto."""
    text = str(detail or "")
    status = http_status if isinstance(http_status, int) else None
    if status is None:
        match = _HTTP_RE.search(text)
        status = int(match.group(1)) if match else None
    if status in _PERMANENT_STATUS:
        return PERMANENT, _PERMANENT_STATUS[status]
    if status == 200 and "rejeitado" in text:
        # O servidor respondeu, mas não há playlist: arquivo vazio ou trocado.
        return PERMANENT, "resposta sem playlist"
    return TRANSIENT, f"http {status}" if status else "rede"


def versioned_name(url: object) -> bool:
    """O arquivo da fonte tem versão no nome (``…_v17.m3u``)?"""
    path = str(url or "").split("?", 1)[0]
    return bool(_VERSIONED_RE.search(path))


def clean_state(payload: object) -> dict[str, dict[str, Any]]:
    """O estado lido do disco, só com linhas bem formadas."""
    rows = payload.get("sources", {}) if isinstance(payload, dict) else {}
    state: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, dict):
        return state
    for name, row in rows.items():
        if not isinstance(name, str) or not isinstance(row, dict):
            continue
        try:
            days = int(row.get("days", 0))
        except (TypeError, ValueError):
            continue
        kind = row.get("class")
        if days < 1 or kind not in {PERMANENT, TRANSIENT}:
            continue
        state[name] = {
            "class": kind,
            "reason": str(row.get("reason") or ""),
            "days": days,
            "first": str(row.get("first") or ""),
            "last": str(row.get("last") or ""),
        }
    return state


def update(
    state: Mapping[str, Mapping[str, Any]],
    results: Iterable[tuple[str, bool, object, object]],
    day: str,
    known: Iterable[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Estado depois de um fetch.

    ``results`` traz ``(nome, ok, detalhe, http_status)`` de cada fonte
    realmente pedida (a pulada por backoff não é observação). Sucesso apaga
    a linha; a mesma classe no dia seguinte soma um dia; troca de classe
    recomeça a contagem. ``known`` são as fontes que ainda existem: o resto
    sai do estado.
    """
    updated = {name: dict(row) for name, row in state.items()}
    for name, ok, detail, http_status in results:
        if ok:
            updated.pop(name, None)
            continue
        kind, reason = classify(detail, http_status)
        previous = updated.get(name)
        if previous is None or previous.get("class") != kind:
            updated[name] = {
                "class": kind,
                "reason": reason,
                "days": 1,
                "first": day,
                "last": day,
            }
            continue
        if previous.get("last") != day:
            previous["days"] = int(previous.get("days", 0)) + 1
            previous["last"] = day
        previous["reason"] = reason
    if known is not None:
        alive = set(known)
        updated = {name: row for name, row in updated.items() if name in alive}
    return dict(sorted(updated.items()))


def dead(
    state: Mapping[str, Mapping[str, Any]], min_days: int = MIN_DAYS
) -> dict[str, dict[str, Any]]:
    """Fontes com falha permanente há ``min_days`` dias ou mais."""
    return {
        name: dict(row)
        for name, row in state.items()
        if row.get("class") == PERMANENT and int(row.get("days", 0)) >= min_days
    }


def payload(state: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    return {"schema": SCHEMA, "sources": dict(sorted(state.items()))}


#: Linhas a partir das quais o esvaziamento de uma fonte vira aviso no dia.
MIN_LINES = max(1, int(os.environ.get("IPTV_SOURCE_EMPTIED_MIN_LINES", "2000")))
#: Parte do inventário inteiro (%) que torna o aviso crítico.
CRITICAL_SHARE_PCT = 20.0


def _lines(row: Mapping[str, Any]) -> int:
    try:
        return max(0, int(row.get("lines") or 0))
    except (TypeError, ValueError):
        return 0


def _days_left(origin: object, day: str, max_age_days: int) -> int | None:
    """Dias que a cópia em cache ainda vale; ``None`` sem dia de origem."""
    try:
        age = date.fromisoformat(day) - date.fromisoformat(str(origin))
    except ValueError:
        return None
    return max(0, max_age_days - age.days) if max_age_days > 0 else None


def emptied(
    current: Iterable[Mapping[str, Any]],
    previous: Iterable[Mapping[str, Any]],
    state: Mapping[str, Mapping[str, Any]],
    day: str,
    max_age_days: int,
) -> list[dict[str, Any]]:
    """Fontes grandes que perderam o conteúdo neste fetch (AUD-56).

    A fonte vazia recuperada do cache não conta como falha, e em 2026-12-24
    duas delas saíram do catálogo sem aviso quando o cache de sete dias venceu.
    Entram aqui a que respondeu sem playlist, a que falhou sem cache para pôr
    no lugar e a que voltou com menos da metade das linhas. Falha transitória
    coberta pelo cache fica de fora: costuma passar no run seguinte.
    """
    before = {str(row.get("name", "")): _lines(row) for row in previous}
    total = sum(before.values())
    found: list[dict[str, Any]] = []
    for row in current:
        name = str(row.get("name", ""))
        lines = before.get(name, 0)
        if lines < MIN_LINES:
            continue
        status = str(row.get("status", ""))
        after = _lines(row) if status == "ok" else 0
        covered = status in {"recovered", "backoff"}
        if status == "ok" and after * 2 >= lines:
            continue
        if covered and state.get(name, {}).get("class") != PERMANENT:
            continue
        found.append(
            {
                "name": name,
                "before": lines,
                "after": after,
                "share_pct": round(lines * 100 / total, 1),
                "from_cache": status == "recovered",
                "days_left": (
                    _days_left(row.get("recovered_from"), day, max_age_days)
                    if status == "recovered"
                    else None
                ),
            }
        )
    return sorted(found, key=lambda item: (-item["before"], item["name"]))


def emptied_message(items: Iterable[Mapping[str, Any]], top: int = 3) -> str:
    """Uma frase com as maiores fontes esvaziadas e o prazo do cache."""
    rows = list(items)
    parts = []
    for item in rows[:top]:
        text = f"{item['name']} ({item['before']} → {item['after']} linhas"
        if item.get("from_cache"):
            left = item.get("days_left")
            text += ", no ar pelo cache"
            if left == 0:
                text += ", que vence hoje"
            elif left is not None:
                text += f" por mais {left} dia{'' if left == 1 else 's'}"
        parts.append(text + ")")
    more = f" e mais {len(rows) - top}" if len(rows) > top else ""
    return f"fontes grandes esvaziaram: {'; '.join(parts)}{more}"
