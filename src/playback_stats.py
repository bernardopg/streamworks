"""Sucesso de reprodução medido nos clientes, por run (AUD-19).

O funil do pipeline (``run_funnel.py``) termina na publicação: diz quantos
streams passaram na validação, mas não quantos o usuário conseguiu assistir.
Este módulo fecha o último degrau com o que os clientes (Hub, PWA, Android e
TV) relatam ao control-room.

Cada tentativa de reprodução vira **um** evento: ``started`` quando o player
chegou ao primeiro quadro, ``failed`` quando desistiu antes disso. Quem abriu
relata mais um ao terminar, ``ended``: quanto tempo o vídeo andou, quantas
vezes parou sozinho, por quanto tempo e quantas vezes o player trocou de fonte
(PIPE-08). Erro no meio da reprodução é travada, não falha de abertura: as duas
medidas não se misturam. O evento não traz URL, nome de canal nem título, só o
tipo (``live`` ou ``vod``), as medidas, uma classe curta de erro e o tipo de
cliente.

O control-room soma os eventos em ``data/playback-stats/<tipo>-<run>.json``,
no host de publicação. O job de publicação do laptop traz esses arquivos e
``refresh_funnels`` grava a seção ``playback`` no ``funnel-<run>.json``.

A mesma pasta guarda ``addons-<run>.json``: de onde toca cada título que os
addons mostraram, no VOD daquele run (AUD-32). O servidor já responde isso nas
fileiras e na ficha; aqui só se conta, sem pedir nada a mais aos addons. Do
título fica um resumo curto do id, o bastante para não contar duas vezes.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote

SCHEMA = 1
STATS_DIRNAME = "playback-stats"
KINDS = ("live", "vod")
OUTCOMES = ("started", "failed", "ended")
#: Campos de uma sessão terminada e o maior valor aceito em cada um. Mais que
#: um dia assistido sem trocar de canal é relógio quebrado.
SESSION_LIMITS = {
    "watched_ms": 86_400_000,
    "stalled_ms": 86_400_000,
    "stalls": 10_000,
    "switches": 1_000,
}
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
ADDON_KIND = "addons"
#: De onde o título toca, do estado mais fraco ao mais forte. Um título só
#: sobe: a fileira diz "nao_perguntado" e a ficha, depois, "addon".
ADDON_STATES = ("nao_perguntado", "sem_fonte", "addon", "casa")
#: Títulos guardados por run. Passou disso, os novos não entram na conta.
MAX_ADDON_TITLES = 5000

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
    if outcome == "ended":
        for field, limit in SESSION_LIMITS.items():
            value = raw.get(field)
            if type(value) is not int or not 0 <= value <= limit:
                return None
            event[field] = value
    elif outcome == "started":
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
                client = stats["clients"].setdefault(
                    event["client"], {"started": 0, "failed": 0}
                )
                accepted += 1
                changed = True
                if outcome == "ended":
                    _add_session(stats, event)
                    _add_session(client, event)
                    continue
                stats[outcome] = int(stats.get(outcome) or 0) + 1
                client[outcome] = int(client.get(outcome) or 0) + 1
                if outcome == "failed":
                    errors = stats["errors"]
                    errors[event["error"]] = int(errors.get(event["error"]) or 0) + 1
                elif "startup_ms" in event:
                    buckets = stats["startup_ms_buckets"]
                    key = _bucket(event["startup_ms"])
                    buckets[key] = int(buckets.get(key) or 0) + 1
            if changed:
                new_run = not path.exists()
                stats["seen_ids"] = seen[-MAX_SEEN_IDS:]
                stats["updated_at"] = stamp
                _write(path, stats)
                if new_run:
                    # Uma vez por run novo basta: a pasta cresce devagar.
                    _prune(path.parent, moment)
    return {"accepted": accepted, "duplicates": duplicates, "rejected": rejected}


def _add_session(target: dict[str, Any], event: Mapping[str, Any]) -> None:
    """Soma uma sessão terminada no total do run ou no de um cliente."""
    sessions = target.setdefault("sessions", {})
    row = {
        "n": 1,
        "without_stall": int(not event["stalls"]),
        "with_switch": int(event["switches"] > 0),
        **{field: event[field] for field in SESSION_LIMITS},
    }
    for field, value in row.items():
        sessions[field] = int(sessions.get(field) or 0) + value


def _session_summary(sessions: Mapping[str, Any]) -> dict[str, Any]:
    """Travadas e trocas de fonte; as taxas são sobre o tempo com o canal aberto."""
    total = int(sessions["n"])
    watched, stalled = int(sessions["watched_ms"]), int(sessions["stalled_ms"])
    on_screen = watched + stalled
    return {
        "sessoes": total,
        "horas_assistidas": round(watched / 3_600_000, 2),
        "travadas": int(sessions["stalls"]),
        "travadas_por_hora": (
            round(int(sessions["stalls"]) * 3_600_000 / on_screen, 2)
            if on_screen
            else None
        ),
        "tempo_travado_pct": (
            round(100 * stalled / on_screen, 2) if on_screen else None
        ),
        "sessoes_sem_travada": int(sessions["without_stall"]),
        "trocas_de_fonte": int(sessions["switches"]),
        "sessoes_com_troca": int(sessions["with_switch"]),
    }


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
    """Seção ``playback`` do funil: abertura e, com sessões, as travadas."""
    started = int(stats.get("started") or 0)
    failed = int(stats.get("failed") or 0)
    attempts = started + failed
    buckets = stats.get("startup_ms_buckets") or {}
    errors = stats.get("errors") or {}
    sessions = stats.get("sessions")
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
        "sessoes": _session_summary(sessions) if sessions else None,
        "por_cliente": {
            name: {
                "started": int(values.get("started") or 0),
                "failed": int(values.get("failed") or 0),
                **(
                    {"sessoes": _session_summary(values["sessions"])}
                    if values.get("sessions")
                    else {}
                ),
            }
            for name, values in sorted((stats.get("clients") or {}).items())
        },
        "atualizado_em": stats.get("updated_at", ""),
    }


def _base_id(content_id: str) -> str:
    """``tt123:1:2`` é episódio da série ``tt123``: conta-se o título."""
    parts = content_id.split(":")
    return parts[0] if parts[0].startswith("tt") else ":".join(parts[:2])


def _addon_title(content_type: object, content_id: object) -> str | None:
    if content_type not in {"movie", "series"} or not content_id:
        return None
    text = f"{content_type}:{_base_id(str(content_id))}"
    return hashlib.blake2s(text.encode(), digest_size=6).hexdigest()


def addon_states(
    path: str, payload: Mapping[str, Any], local_key: str
) -> dict[str, str]:
    """Título → de onde toca, lido de uma resposta de ``/api/addons/*``.

    Fileira e busca trazem ``source``: ``own`` é a casa, ``none`` é sem fonte,
    e ausente quer dizer que só a ficha pergunta ao addon de streams. A
    resposta de streams resolve a dúvida: vale o que toca, não o que existe.
    """
    parts = path.strip("/").split("/")[2:]
    states: dict[str, str] = {}
    if len(parts) == 3 and parts[0] == "streams":
        title = _addon_title(parts[1], unquote(parts[2]))
        if title is None or not payload.get("ok"):
            return {}
        origins = {
            stream.get("addon")
            for stream in payload.get("streams") or []
            if stream.get("playable")
        }
        if local_key in origins:
            states[title] = "casa"
        else:
            states[title] = "addon" if origins else "sem_fonte"
        return states
    items = list(payload.get("items") or [])
    for row in payload.get("rows") or []:
        items.extend(row.get("items") or [])
    for item in items:
        title = _addon_title(item.get("type"), item.get("id"))
        if title is not None:
            states[title] = {"own": "casa", "none": "sem_fonte"}.get(
                str(item.get("source") or ""), "nao_perguntado"
            )
    return states


def record_addon_titles(
    data_dir: Path,
    run_id: str,
    states: Mapping[str, str],
    now: datetime | None = None,
) -> int:
    """Soma os títulos no arquivo do run; devolve quantos mudaram de estado."""
    if not states or not _RUN_ID.match(run_id):
        return 0
    moment = now or datetime.now(timezone.utc)
    path = stats_path(data_dir, ADDON_KIND, run_id)
    changed = 0
    with _LOCK:
        new_run = not path.exists()
        stored: dict[str, str] = _addon_stats(path)["titles"]
        for title, state in states.items():
            known = stored.get(title)
            if known is None:
                if len(stored) >= MAX_ADDON_TITLES:
                    continue
            elif ADDON_STATES.index(state) <= ADDON_STATES.index(known):
                continue
            stored[title] = state
            changed += 1
        if changed:
            _write(
                path,
                {
                    "schema": SCHEMA,
                    "kind": ADDON_KIND,
                    "run_id": run_id,
                    "updated_at": moment.isoformat(timespec="seconds"),
                    "titles": stored,
                },
            )
            if new_run:
                _prune(path.parent, moment)
    return changed


def _addon_stats(path: Path) -> dict[str, Any]:
    """Arquivo de títulos com só os estados conhecidos; vazio se ilegível."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        titles = {k: v for k, v in data["titles"].items() if v in ADDON_STATES}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"titles": {}}
    return {**data, "titles": titles}


def addon_summary(stats: Mapping[str, Any]) -> dict[str, Any]:
    """Seção ``addons`` do funil, sobre os títulos vistos nos addons."""
    values = list(stats["titles"].values())
    counts = {state: values.count(state) for state in ADDON_STATES}
    return {
        "titulos_vistos": sum(counts.values()),
        "tocam_pela_casa": counts["casa"],
        # Piso: só conta o título que alguém abriu e o addon entregou fonte.
        "ganhos_via_addon": counts["addon"],
        "sem_fonte": counts["sem_fonte"],
        "nao_perguntados": counts["nao_perguntado"],
        "atualizado_em": stats.get("updated_at", ""),
    }


def sections_for_run(data_dir: Path, run_id: str) -> dict[str, Any]:
    """Seções ``playback`` e ``addons`` de um run; só as que têm dados."""
    sections: dict[str, Any] = {}
    playback = section_for_run(data_dir, run_id)
    if playback:
        sections["playback"] = playback
    addons = _addon_stats(stats_path(data_dir, ADDON_KIND, run_id))
    if addons["titles"]:
        sections[ADDON_KIND] = addon_summary(addons)
    return sections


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
    """Grava as seções ``playback`` e ``addons`` nos funis dos runs com dados.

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
        if not _RUN_ID.match(run_id) or kind not in (*KINDS, ADDON_KIND):
            continue
        section = (
            addon_summary(_addon_stats(stats_file))
            if kind == ADDON_KIND
            else summary(stats)
        )
        for path in [*_funnel_files(data_dir, run_id), *latest]:
            try:
                funnel = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(funnel, dict) or funnel.get("run_id") != run_id:
                continue
            # ``addons`` é seção própria; ``playback`` tem uma parte por tipo.
            parent = funnel if kind == ADDON_KIND else funnel.setdefault("playback", {})
            if parent.get(kind) == section:
                continue
            parent[kind] = section
            _write(path, funnel)
            changed += 1
    return changed
