"""Sucesso de reprodução medido nos clientes, por run (AUD-19).

O funil do pipeline (``run_funnel.py``) termina na publicação: diz quantos
streams passaram na validação, mas não quantos o usuário conseguiu assistir.
Este módulo fecha o último degrau com o que os clientes (Hub, PWA, Android e
TV) relatam ao control-room.

Cada tentativa de reprodução vira **um** evento: ``started`` quando o player
chegou ao primeiro quadro, ``failed`` quando desistiu antes disso. Erro no
meio da reprodução não entra: a métrica é "abriu ou não abriu". O evento não
traz URL, nome de canal nem título, só o tipo (``live`` ou ``vod``), o tempo
até o primeiro quadro, uma classe curta de erro e o tipo de cliente.

O control-room soma os eventos em ``data/playback-stats/<tipo>-<run>.json``,
no host de publicação. O job de publicação do laptop traz esses arquivos e
``refresh_funnels`` grava a seção ``playback`` no ``funnel-<run>.json``.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = 1
STATS_DIRNAME = "playback-stats"
KINDS = ("live", "vod")
OUTCOMES = ("started", "failed")
#: Lote máximo por pedido; o cliente manda de novo o que sobrar.
MAX_EVENTS = 200
#: Ids já contados por arquivo: o cliente reenvia o lote quando a resposta se
#: perde, e o mesmo id não pode contar duas vezes.
MAX_SEEN_IDS = 5000
#: Tempo até o primeiro quadro acima disto é dado quebrado, não espera real.
MAX_STARTUP_MS = 600_000
#: Limites superiores (ms) das faixas do tempo até o primeiro quadro.
STARTUP_BUCKETS_MS = (500, 1000, 2000, 3000, 5000, 8000, 13000, 20000, 30000)
#: Arquivo de run sem evento novo há mais que isto sai do host. Dois runs por
#: dia dão uns 180 arquivos pequenos nesse prazo.
RETENTION_DAYS = 90

_TOKEN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_RUN_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_LOCK = threading.Lock()


def _token(value: object, fallback: str) -> str:
    """Rótulo curto e seguro para nome de chave; o resto vira ``fallback``."""
    text = str(value or "").strip().lower()
    return text if _TOKEN.match(text) else fallback


def _bucket(startup_ms: int) -> str:
    for limit in STARTUP_BUCKETS_MS:
        if startup_ms <= limit:
            return str(limit)
    return "inf"


def parse_event(raw: object, default_runs: Mapping[str, str]) -> dict[str, Any] | None:
    """Evento normalizado ou ``None`` quando não dá para contar.

    ``default_runs`` dá o run publicado de cada tipo, usado quando o cliente
    não manda o run em que o item estava.
    """
    if not isinstance(raw, Mapping):
        return None
    kind = str(raw.get("kind") or "")
    outcome = str(raw.get("outcome") or "")
    event_id = str(raw.get("id") or "")
    if kind not in KINDS or outcome not in OUTCOMES or not _EVENT_ID.match(event_id):
        return None
    run_id = str(raw.get("run_id") or "")
    if not _RUN_ID.match(run_id):
        run_id = str(default_runs.get(kind) or "")
    if not _RUN_ID.match(run_id):
        return None
    event: dict[str, Any] = {
        "id": event_id,
        "kind": kind,
        "outcome": outcome,
        "run_id": run_id,
        "client": _token(raw.get("client"), "outro"),
    }
    if outcome == "started":
        try:
            startup = int(raw.get("startup_ms"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            startup = -1
        if 0 <= startup <= MAX_STARTUP_MS:
            event["startup_ms"] = startup
    else:
        event["error"] = _token(raw.get("error"), "desconhecido")
    return event


def stats_path(data_dir: Path, kind: str, run_id: str) -> Path:
    return data_dir / STATS_DIRNAME / f"{kind}-{run_id}.json"


def _empty(kind: str, run_id: str) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "kind": kind,
        "run_id": run_id,
        "updated_at": "",
        "started": 0,
        "failed": 0,
        "errors": {},
        "clients": {},
        "startup_ms_buckets": {},
        "seen_ids": [],
    }


def _load(path: Path, kind: str, run_id: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty(kind, run_id)
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return _empty(kind, run_id)
    base = _empty(kind, run_id)
    base.update(data)
    return base


def _write(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _prune(folder: Path, now: datetime) -> None:
    """Apaga os arquivos de run sem evento novo há mais de ``RETENTION_DAYS``."""
    cutoff = now.timestamp() - RETENTION_DAYS * 86400
    for old in folder.glob("*.json"):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            continue


def record(
    data_dir: Path,
    events: Iterable[object],
    default_runs: Mapping[str, str],
    now: datetime | None = None,
) -> dict[str, int]:
    """Soma os eventos aceitos nos arquivos de cada (tipo, run).

    Retorna quantos foram contados, quantos eram repetidos e quantos foram
    recusados por estarem malformados.
    """
    moment = now or datetime.now(timezone.utc)
    stamp = moment.isoformat(timespec="seconds")
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    rejected = 0
    for raw in events:
        event = parse_event(raw, default_runs)
        if event is None:
            rejected += 1
            continue
        grouped.setdefault((event["kind"], event["run_id"]), []).append(event)
    accepted = duplicates = 0
    with _LOCK:
        for (kind, run_id), batch in grouped.items():
            path = stats_path(data_dir, kind, run_id)
            stats = _load(path, kind, run_id)
            seen = list(stats.get("seen_ids") or [])
            seen_set = set(seen)
            changed = False
            for event in batch:
                if event["id"] in seen_set:
                    duplicates += 1
                    continue
                seen.append(event["id"])
                seen_set.add(event["id"])
                outcome = event["outcome"]
                stats[outcome] = int(stats.get(outcome) or 0) + 1
                client = stats["clients"].setdefault(
                    event["client"], {"started": 0, "failed": 0}
                )
                client[outcome] = int(client.get(outcome) or 0) + 1
                if outcome == "failed":
                    errors = stats["errors"]
                    errors[event["error"]] = int(errors.get(event["error"]) or 0) + 1
                elif "startup_ms" in event:
                    buckets = stats["startup_ms_buckets"]
                    key = _bucket(event["startup_ms"])
                    buckets[key] = int(buckets.get(key) or 0) + 1
                accepted += 1
                changed = True
            if changed:
                new_run = not path.exists()
                stats["seen_ids"] = seen[-MAX_SEEN_IDS:]
                stats["updated_at"] = stamp
                _write(path, stats)
                if new_run:
                    # Uma vez por run novo basta: a pasta cresce devagar.
                    _prune(path.parent, moment)
    return {"accepted": accepted, "duplicates": duplicates, "rejected": rejected}


def _percentile(buckets: Mapping[str, object], fraction: float) -> int | None:
    """Limite superior da faixa que contém o percentil (``None`` sem dados)."""
    order = [str(limit) for limit in STARTUP_BUCKETS_MS] + ["inf"]
    counts = [int(buckets.get(key) or 0) for key in order]  # type: ignore[call-overload]
    total = sum(counts)
    if not total:
        return None
    target = fraction * total
    running = 0
    for key, count in zip(order, counts, strict=True):
        running += count
        if running >= target:
            return None if key == "inf" else int(key)
    return None  # pragma: no cover - o laço sempre alcança o total


def summary(stats: Mapping[str, Any]) -> dict[str, Any]:
    """Seção ``playback`` do funil: tentativas, sucesso e tempo de abertura."""
    started = int(stats.get("started") or 0)
    failed = int(stats.get("failed") or 0)
    attempts = started + failed
    buckets = stats.get("startup_ms_buckets") or {}
    errors = stats.get("errors") or {}
    return {
        "tentativas": attempts,
        "iniciadas": started,
        "falhas": failed,
        "taxa_sucesso": round(started / attempts, 4) if attempts else None,
        "abertura_p50_ms": _percentile(buckets, 0.5),
        "abertura_p90_ms": _percentile(buckets, 0.9),
        "falhas_por_motivo": dict(
            sorted(errors.items(), key=lambda item: (-int(item[1]), item[0]))
        ),
        "por_cliente": {
            name: dict(values)
            for name, values in sorted((stats.get("clients") or {}).items())
        },
        "atualizado_em": stats.get("updated_at", ""),
    }


def section_for_run(data_dir: Path, run_id: str) -> dict[str, Any] | None:
    """Seção ``playback`` de um run, por tipo, ou ``None`` sem eventos."""
    section: dict[str, Any] = {}
    for kind in KINDS:
        path = stats_path(data_dir, kind, run_id)
        if not path.is_file():
            continue
        stats = _load(path, kind, run_id)
        if stats.get("run_id") == run_id:
            section[kind] = summary(stats)
    return section or None


def _funnel_files(data_dir: Path, run_id: str) -> list[Path]:
    files: list[Path] = []
    for folder in ("reports", "vod-reports"):
        files.extend(sorted((data_dir / folder).glob(f"*/funnel-{run_id}.json")))
    return files


def refresh_funnels(data_dir: Path) -> int:
    """Grava a seção ``playback`` nos funis dos runs que têm eventos.

    Também atualiza o ``run-state/latest-funnel-<tipo>.json`` quando ele é do
    mesmo run. Retorna quantos arquivos mudaram.
    """
    folder = data_dir / STATS_DIRNAME
    if not folder.is_dir():
        return 0
    latest = sorted((data_dir / "run-state").glob("latest-funnel-*.json"))
    changed = 0
    for stats_file in sorted(folder.glob("*.json")):
        try:
            stats = json.loads(stats_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(stats, dict):
            continue
        run_id = str(stats.get("run_id") or "")
        kind = str(stats.get("kind") or "")
        if not _RUN_ID.match(run_id) or kind not in KINDS:
            continue
        section = summary(stats)
        for path in [*_funnel_files(data_dir, run_id), *latest]:
            try:
                funnel = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(funnel, dict) or funnel.get("run_id") != run_id:
                continue
            playback = dict(funnel.get("playback") or {})
            if playback.get(kind) == section:
                continue
            playback[kind] = section
            funnel["playback"] = playback
            _write(path, funnel)
            changed += 1
    return changed
