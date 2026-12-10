#!/usr/bin/env python3
"""Publica um snapshot compacto do pipeline remoto para o StreamWorks Hub."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

FULL_PROCESS_MARKER = "run_full_validation_remote.sh"
DAILY_PROCESS_MARKER = "run_pipeline_remote.sh"
VOD_PROCESS_MARKER = "run_vod_remote.sh"
PROGRESS_RE = re.compile(
    r"validate: (\d+)/(\d+) \(([\d.]+)%\) valid=(\d+) invalid=(\d+)"
)
PREFLIGHT_PROGRESS_RE = re.compile(
    r"preflight HTTP lote (\d+)/(\d+) processado=(\d+)/(\d+)"
)
VALIDATION_COMPLETED_RE = re.compile(
    r"validate: concluido total=(\d+) valid=(\d+) publicados=(\d+) "
    r"invalid=(\d+) cache_hits=(\d+)"
)
STARTED_RE = re.compile(r"started_at=([^\n]+)")
FULL_PRESET_RE = re.compile(r"^preset=([^\s]+)", re.MULTILINE)
PIPELINE_START_RE = re.compile(r"início: ([^\n]+)")
FINISHED_RE = re.compile(r"fim: ([^|]+) \| status: ([^|]+) \| duração: ([^\n]+)")
FULL_SUCCESS_RE = re.compile(r"sucesso duration=([^ ]+) functional=(\d+)")
FULL_FAILURE_RE = re.compile(r"falha rc=(\d+) duration=([^;\n]+)")
TZ_SUFFIXES = {
    "UTC": "+00:00",
    "GMT": "+00:00",
    "CET": "+01:00",
    "CEST": "+02:00",
}


def _last_started(text: str) -> re.Match[str] | None:
    matches = list(PIPELINE_START_RE.finditer(text))
    return matches[-1] if matches else None


def _latest(paths: Iterable[Path]) -> Path | None:
    candidates = [path for path in paths if path.is_file()]
    return max(candidates, key=lambda path: path.stat().st_mtime, default=None)


def _read_text(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _read_json_dict(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _process_commands() -> list[str]:
    commands: list[str] = []
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            raw = cmdline.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if raw:
            commands.append(raw)
    return commands


def _has_process(commands: Iterable[str], marker: str) -> bool:
    return any(marker in command for command in commands)


def _progress(text: str) -> dict[str, int | float] | None:
    completed_matches = list(VALIDATION_COMPLETED_RE.finditer(text))
    if completed_matches:
        total, valid, _published, invalid, _cache_hits = completed_matches[-1].groups()
        return {
            "completed": int(total),
            "total": int(total),
            "percent": 100.0,
            "valid": int(valid),
            "invalid": int(invalid),
        }
    candidates: list[tuple[int, dict[str, int | float]]] = []
    matches = list(PROGRESS_RE.finditer(text))
    if matches:
        match = matches[-1]
        completed, total, percent, valid, invalid = match.groups()
        candidates.append(
            (
                match.start(),
                {
                    "completed": int(completed),
                    "total": int(total),
                    "percent": float(percent),
                    "valid": int(valid),
                    "invalid": int(invalid),
                },
            )
        )
    preflights = list(PREFLIGHT_PROGRESS_RE.finditer(text))
    if preflights:
        match = preflights[-1]
        batch, batches, completed, total = match.groups()
        total_int = int(total)
        candidates.append(
            (
                match.start(),
                {
                    "completed": int(completed),
                    "total": total_int,
                    "percent": round((int(completed) / total_int) * 100, 2)
                    if total_int
                    else 0.0,
                    "valid": 0,
                    "invalid": 0,
                    "batch": int(batch),
                    "batches": int(batches),
                },
            )
        )
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _count_m3u(path: Path) -> int:
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            return sum(1 for line in handle if line.startswith("#EXTINF"))
    except OSError:
        return 0


def _mtime_iso(path: Path) -> str | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat()
    except OSError:
        return None


def _local_iso(value: str) -> str:
    """Normaliza timestamps legados e anexa o fuso local quando ausente."""
    cleaned = value.strip()
    for suffix, offset in TZ_SUFFIXES.items():
        marker = f" {suffix}"
        if cleaned.endswith(marker):
            cleaned = f"{cleaned[: -len(marker)]}{offset}"
            break
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.isoformat()


def _cache_counts(path: Path) -> dict[str, int]:
    if not path.is_file():
        return {"entries": 0, "valid": 0, "invalid": 0}
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            entries, valid = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(ok), 0) FROM stream_cache"
            ).fetchone()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return {"entries": 0, "valid": 0, "invalid": 0}
    return {
        "entries": int(entries),
        "valid": int(valid),
        "invalid": int(entries) - int(valid),
    }


def _catalog_active_summary(root: Path, required: int = 7) -> dict[str, object]:
    pointer = root / "playlists" / "catalog-active.json"
    try:
        cursor = json.loads(pointer.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        cursor = {}
    runs: list[str] = []
    while (
        isinstance(cursor, dict) and cursor.get("mode") == "active" and len(runs) < 100
    ):
        run_id = str(cursor.get("run_id") or "")
        if not run_id:
            break
        runs.append(run_id)
        cursor = cursor.get("previous_pointer")
    return {
        "active_mode": bool(runs),
        "active_run_id": runs[0] if runs else "",
        "active_canaries": len(runs),
        "required_canaries": required,
        "canary_ready": len(runs) >= required,
    }


def _full_job(root: Path, running: bool) -> dict[str, object] | None:
    state_rows = [
        _read_json_dict(path)
        for path in (root / "data" / "run-state").glob("run-*.json")
    ]
    state_rows = [row for row in state_rows if row.get("kind") == "full"]
    if running:
        eligible = [row for row in state_rows if row.get("status") == "running"]
    else:
        # Cooldown/lock são decisões do scheduler, não resultados da última full.
        eligible = [
            row
            for row in state_rows
            if row.get("status") in {"completed", "failed", "interrupted"}
        ]
    state = max(
        eligible,
        key=lambda row: str(row.get("updated_at") or row.get("started_at") or ""),
        default={},
    )
    if state:
        log_name = str(state.get("log") or "")
        log = Path(log_name) if log_name else None
        if log is not None and not log.is_absolute():
            log = root / "logs" / log
        text = _read_text(log)
        state_status = str(state.get("status"))
        status = {
            "completed": "success",
            "failed": "failed",
            "interrupted": "failed",
            "running": "running",
        }.get(state_status, state_status)
        return {
            "kind": "full-validation",
            "run_id": state.get("run_id"),
            "status": status,
            "preset": state.get("preset") or "unknown",
            "slot": state.get("slot") or "manual",
            "started_at": state.get("started_at"),
            "updated_at": state.get("updated_at"),
            "finished_at": state.get("finished_at"),
            "progress": _progress(text),
            "duration": state.get("duration"),
            "exit_code": state.get("exit_code"),
            "log": log.name if log else None,
            "state_source": "structured",
        }

    # Compatibilidade para instalações ainda sem estado v1. Logs de cooldown ou
    # interrompidos não são resultados: selecione o terminal mais recente, não
    # simplesmente o maior mtime (causa original de status=unknown).
    legacy_logs = sorted(
        (root / "logs").glob("full-validation-runner-*.log"),
        key=lambda candidate: candidate.stat().st_mtime,
        reverse=True,
    )
    selected: tuple[Path, str, re.Match[str] | None, re.Match[str] | None] | None = None
    for candidate in legacy_logs:
        text = _read_text(candidate)
        success = FULL_SUCCESS_RE.search(text)
        failure = FULL_FAILURE_RE.search(text)
        if running or success or failure:
            selected = (candidate, text, success, failure)
            break
    if selected is None:
        return None
    log, text, success, failure = selected
    started = STARTED_RE.search(text)
    preset = FULL_PRESET_RE.search(text)
    status = "running" if running else "success" if success else "failed"
    return {
        "kind": "full-validation",
        "status": status,
        "preset": preset.group(1) if preset else "overnight",
        "started_at": _local_iso(started.group(1).strip()) if started else None,
        "updated_at": _mtime_iso(log),
        "progress": _progress(text),
        "duration": success.group(1)
        if success
        else failure.group(2).strip()
        if failure
        else None,
        "exit_code": int(failure.group(1)) if failure else 0 if success else None,
        "log": log.name,
        "state_source": "legacy-terminal-log",
    }


def _last_pipeline(root: Path) -> dict[str, object] | None:
    state_rows = [
        _read_json_dict(path)
        for path in (root / "data" / "run-state").glob("run-*.json")
    ]
    state_rows = [
        row
        for row in state_rows
        if row.get("kind") == "daily"
        and row.get("status") in {"running", "completed", "failed", "interrupted"}
    ]
    state = max(
        state_rows,
        key=lambda row: str(row.get("updated_at") or row.get("started_at") or ""),
        default={},
    )
    if state:
        status = {
            "completed": "ok",
            "failed": "failed",
            "interrupted": "failed",
            "running": "running",
        }.get(str(state.get("status")), str(state.get("status")))
        log_value = str(state.get("log") or "")
        return {
            "run_id": state.get("run_id"),
            "status": status,
            "preset": state.get("preset"),
            "slot": state.get("slot"),
            "started_at": state.get("started_at"),
            "finished_at": state.get("finished_at"),
            "duration": state.get("duration"),
            "updated_at": state.get("updated_at"),
            "log": Path(log_value).name if log_value else None,
            "state_source": "structured",
        }

    log = _latest((root / "logs").glob("pipeline-*.log"))
    if log is None:
        return None
    text = _read_text(log)
    started = _last_started(text)
    finished_matches = list(FINISHED_RE.finditer(text))
    finished = finished_matches[-1] if finished_matches else None
    return {
        "status": finished.group(2).strip() if finished else "running",
        "started_at": _local_iso(started.group(1)) if started else None,
        "finished_at": _local_iso(finished.group(1)) if finished else None,
        "duration": finished.group(3).strip() if finished else None,
        "updated_at": _mtime_iso(log),
        "log": log.name,
        "state_source": "legacy-log",
    }


def _daily_job(root: Path, running: bool) -> dict[str, object] | None:
    if not running:
        return None
    log = _latest((root / "logs").glob("pipeline-*.log"))
    text = _read_text(log)
    started = _last_started(text)
    return {
        "kind": "daily",
        "status": "running",
        "preset": "overnight",
        "started_at": _local_iso(started.group(1)) if started else None,
        "updated_at": _mtime_iso(log) if log else None,
        "progress": _progress(text),
        "duration": None,
        "exit_code": None,
        "log": log.name if log else None,
    }


def _vod_job(root: Path, running: bool) -> dict[str, object] | None:
    state_rows = [
        _read_json_dict(path)
        for path in (root / "data" / "run-state").glob("run-*.json")
    ]
    state_rows = [
        row
        for row in state_rows
        if row.get("kind") == "vod"
        and row.get("status") in {"running", "completed", "failed", "interrupted"}
    ]
    if running:
        state_rows = [row for row in state_rows if row.get("status") == "running"]
    state = max(
        state_rows,
        key=lambda row: str(row.get("updated_at") or row.get("started_at") or ""),
        default={},
    )
    if not state:
        return None
    log_value = str(state.get("log") or "")
    log = Path(log_value) if log_value else None
    if log is not None and not log.is_absolute():
        log = root / "logs" / log
    status = {
        "completed": "ok",
        "failed": "failed",
        "interrupted": "failed",
        "running": "running",
    }.get(str(state.get("status")), str(state.get("status")))
    return {
        "kind": "vod",
        "run_id": state.get("run_id"),
        "status": status,
        "preset": state.get("preset") or "vod",
        "slot": state.get("slot") or "manual",
        "started_at": state.get("started_at"),
        "updated_at": state.get("updated_at"),
        "finished_at": state.get("finished_at"),
        "progress": _progress(_read_text(log)),
        "duration": state.get("duration"),
        "exit_code": state.get("exit_code"),
        "log": log.name if log else None,
        "state_source": "structured",
    }


def _queued_job(root: Path) -> dict[str, object] | None:
    path = root / "data" / "pipeline-queue" / "current.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("status") not in {
        "pending",
        "running",
    }:
        return None
    if payload.get("status") == "running" and payload.get("id"):
        run = _read_json_dict(root / "data/run-state" / f"run-{payload['id']}.json")
        if run.get("status") in {"completed", "failed", "interrupted", "skipped"}:
            return None
    kind = "full-validation" if payload.get("kind") == "full" else "daily"
    return {
        "kind": kind,
        "status": payload["status"],
        "preset": payload.get("preset"),
        "requested_at": payload.get("requested_at"),
        "started_at": payload.get("started_at"),
        "request_id": payload.get("id"),
        "attempt": payload.get("attempt", 0),
    }


def build_status(
    root: Path,
    *,
    now: datetime | None = None,
    process_commands: Iterable[str] | None = None,
) -> dict[str, object]:
    commands = (
        list(process_commands) if process_commands is not None else _process_commands()
    )
    full_running = _has_process(commands, FULL_PROCESS_MARKER)
    daily_running = _has_process(commands, DAILY_PROCESS_MARKER)
    vod_running = _has_process(commands, VOD_PROCESS_MARKER)
    queued = _queued_job(root)
    queued_full_running = bool(
        queued
        and queued.get("kind") == "full-validation"
        and queued.get("status") == "running"
    )
    full = _full_job(root, full_running or queued_full_running)
    vod = _vod_job(root, vod_running)
    active_job = (
        queued
        or (full if full_running else _daily_job(root, daily_running))
        or (vod if vod_running else None)
    )
    if queued and queued.get("kind") == "full-validation":
        # A fila durável é a autoridade do lifecycle. O log continua fornecendo
        # progresso/duração, mas não pode rebaixar um job running para unknown.
        full = {
            **(full or {}),
            **queued,
            "progress": (full or {}).get("progress"),
            "updated_at": (full or {}).get("updated_at"),
            "duration": None,
            "exit_code": None,
            "log": (full or {}).get("log"),
        }
    if queued and queued.get("request_id"):
        activity = _read_json_dict(
            root / "data/run-progress" / f"{queued['request_id']}.json"
        )
        try:
            age = (
                now or datetime.now().astimezone()
            ).timestamp() - datetime.fromisoformat(activity["heartbeat_at"]).timestamp()
        except (KeyError, TypeError, ValueError):
            age = -1
        if (
            activity.get("run_id") == queued["request_id"]
            and activity.get("status") == "running"
            and str(activity.get("attempt", "0")) == str(queued.get("attempt", "0"))
            and 0 <= age <= 120
        ):
            # Exportar só campos do contrato; dados externos não viram URLs/headers.
            safe_activity = {
                key: activity[key]
                for key in (
                    "schema",
                    "run_id",
                    "attempt",
                    "status",
                    "stage",
                    "phase_id",
                    "heartbeat_at",
                    "last_progress_at",
                    "completed",
                    "total",
                    "phase_started_at",
                    "phase_elapsed_seconds",
                )
                if key in activity
            }
            if active_job is not None:
                active_job["local_activity"] = safe_activity
            if queued.get("kind") == "full-validation" and full is not None:
                full["local_activity"] = safe_activity
    usage = shutil.disk_usage(root)
    current = root / "playlists" / "current"
    functional = current / "functional.m3u"
    normalized = current / "normalized.m3u"
    timestamp = (now or datetime.now().astimezone()).astimezone().isoformat()
    return {
        "ok": True,
        "schema_version": 1,
        "generated_at": timestamp,
        "host": os.uname().nodename,
        "active_job": active_job,
        "last_full_validation": full,
        "last_pipeline": _last_pipeline(root),
        "last_vod": vod,
        "catalog": {
            "functional": _count_m3u(functional),
            "normalized": _count_m3u(normalized),
            "updated_at": _mtime_iso(functional),
            **_catalog_active_summary(root),
        },
        "cache": _cache_counts(root / "data" / "validation_cache.db"),
        "telegram": _telegram_health(root),
        "derivatives": _derivatives(root),
        "compute": _compute_versions(root),
        "system": {
            "disk_percent": round((usage.used / usage.total) * 100, 1),
            "disk_free_bytes": usage.free,
        },
    }


_TELEGRAM_HEALTH_FIELDS = (
    "status",
    "consecutive_failures",
    "total_retries",
    "last_error_class",
    "outage_since",
    "recovered_at",
    "updated_at",
)


def _telegram_health(root: Path) -> dict[str, object] | None:
    """E6/R9: canal alternativo do alerta de indisponibilidade do bot.

    Só campos agregados e sanitizados do ``telegram-health.json``; o Hub mostra
    o aviso mesmo quando o Telegram não consegue entregá-lo.
    """
    health = _read_json_dict(root / "data" / "run-state" / "telegram-health.json")
    if not health:
        return None
    return {key: health.get(key) for key in _TELEGRAM_HEALTH_FIELDS}


_DERIVATIVE_STEP_FIELDS = ("status", "seconds", "detail", "at")


def _derivatives(root: Path) -> dict[str, object] | None:
    """OPS-02: resultado do post_publish do run mais recente que o rodou.

    O host não recebe ``data/run-state``; o Hub lê os derivados por aqui. Só
    campos do contrato saem do run-state.
    """
    best: dict[str, object] | None = None
    best_at = ""
    for path in (root / "data" / "run-state").glob("run-*.json"):
        payload = _read_json_dict(path)
        block = payload.get("post_publish")
        if not isinstance(block, dict):
            continue
        updated = str(block.get("updated_at") or "")
        if best is not None and updated <= best_at:
            continue
        steps = block.get("steps")
        best_at = updated
        best = {
            "run_id": payload.get("run_id"),
            "kind": payload.get("kind"),
            "status": block.get("status"),
            "failed_steps": [
                str(step) for step in block.get("failed_steps") or [] if step
            ],
            "steps": {
                str(name): {
                    key: row.get(key) for key in _DERIVATIVE_STEP_FIELDS if key in row
                }
                for name, row in (steps.items() if isinstance(steps, dict) else [])
                if isinstance(row, dict)
            },
            "updated_at": updated or None,
        }
    return best


_COMPUTE_FIELDS = (
    "main",
    "checkout",
    "branch",
    "dirty",
    "image",
    "image_revision",
    "recorded_at",
)


def _compute_versions(root: Path) -> dict[str, object] | None:
    """OPS-03: checkout e imagem da máquina de cálculo (tools/ci/laptop_job.sh)."""
    payload = _read_json_dict(root / "data" / "run-state" / "compute-versions.json")
    if not payload:
        return None
    return {key: payload.get(key) for key in _COMPUTE_FIELDS}


def _atomic_write_json(output: Path, payload: dict[str, object]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent)
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def write_status(
    root: Path,
    output: Path,
    *,
    process_commands: Iterable[str] | None = None,
) -> dict[str, object]:
    payload = build_status(root, process_commands=process_commands)
    _atomic_write_json(output, payload)
    return payload


_VALIDATION_COMPACT_KEYS = (
    "today",
    "total_checked",
    "valid",
    "invalid",
    "fresh_tested",
    "fresh_valid",
    "fresh_success_rate",
    "cached_valid",
    "cache_hits",
    "not_tested",
    "not_tested_reasons",
    "stream_vault",
    "cache_revalidation",
    "cache_adaptation",
)


def build_stats_snapshot(root: Path) -> dict[str, object] | None:
    """Extrai do latest.json somente os campos da aba Estatísticas do Hub.

    O latest.json completo passa de 100 MB (qos/predictions/live_guide);
    aqui sobram alguns KB servidos junto com o pipeline-status.json.
    """
    latest = root / "data" / "dashboard" / "latest.json"
    try:
        data = json.loads(latest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    validation = data.get("validation")
    if not isinstance(validation, dict):
        validation = {}
    latest_validation: dict[str, object] = {
        key: validation[key] for key in _VALIDATION_COMPACT_KEYS if key in validation
    }
    ranking = validation.get("source_ranking")
    latest_validation["source_ranking"] = (
        ranking[:40] if isinstance(ranking, list) else []
    )
    history = data.get("run_history") or data.get("history") or []
    if not isinstance(history, list):
        history = []
    return {
        "ok": True,
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(),
        "stats": {
            "today": data.get("today"),
            "metrics": data.get("metrics") or {},
            "history": history[-60:],
            "stability": data.get("stability") or {},
            "performance": data.get("performance") or {},
            "source_health": data.get("source_health") or {},
            "stage_durations_seconds": data.get("stage_durations_seconds") or {},
        },
        "latest_validation": latest_validation,
    }


def write_stats_snapshot(root: Path, output: Path) -> bool:
    """Publica stats.json quando o latest.json mudou desde a última escrita."""
    latest = root / "data" / "dashboard" / "latest.json"
    try:
        if output.stat().st_mtime >= latest.stat().st_mtime:
            return False
    except OSError:
        pass
    payload = build_stats_snapshot(root)
    if payload is None:
        return False
    _atomic_write_json(output, payload)
    return True


def ensure_public_dashboard_access(root: Path) -> bool:
    """Permite ao Caddy atravessar ``data/`` sem listar seu conteúdo.

    O catálogo protege o diretório operacional com modo 0700. Como o Caddy
    publica somente a subárvore explicitamente configurada ``data/dashboard``,
    o publicador restaura apenas execução/travessia para grupo e outros. Não
    concede leitura ou escrita em ``data/``.
    """
    data_dir = root / "data"
    dashboard_dir = data_dir / "dashboard"
    if not dashboard_dir.is_dir():
        return False
    try:
        current_mode = data_dir.stat().st_mode & 0o777
        desired_mode = current_mode | 0o011
        if desired_mode != current_mode:
            data_dir.chmod(desired_mode)
        return True
    except OSError:
        return False


def dashboard_health(
    root: Path,
    *,
    now: datetime | None = None,
    max_age: timedelta = timedelta(hours=26),
) -> dict[str, object]:
    """Valida frescor e coerência mínima do snapshot compacto do dashboard."""
    stats_path = root / "data" / "dashboard" / "stats.json"
    try:
        data = json.loads(stats_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "ready": False,
            "reason": "stats_missing_or_invalid",
            "detail": f"{type(exc).__name__}: {exc}",
        }
    if not isinstance(data, dict):
        return {"ready": False, "reason": "stats_invalid"}
    generated_raw = str(data.get("generated_at") or "")
    try:
        generated_at = datetime.fromisoformat(generated_raw)
        if generated_at.tzinfo is None:
            generated_at = generated_at.astimezone()
    except ValueError:
        return {"ready": False, "reason": "generated_at_invalid"}
    reference = (now or datetime.now().astimezone()).astimezone()
    age = max(timedelta(), reference - generated_at.astimezone())
    stats = data.get("stats")
    if not isinstance(stats, dict):
        stats = {}
    metrics = stats.get("metrics") or {}
    if not isinstance(metrics, dict):
        metrics = {}
    functional = _count_m3u(root / "playlists" / "current" / "functional.m3u")
    try:
        validated = int(metrics.get("validated_entries", 0) or 0)
    except (TypeError, ValueError):
        validated = 0
    issues: list[str] = []
    if age > max_age:
        issues.append(f"stats_stale:{round(age.total_seconds() / 3600, 1)}h")
    if functional > 0 and validated <= 0:
        issues.append(f"validated_zero:functional={functional}")
    return {
        "ready": not issues,
        "reason": "dashboard_ready" if not issues else ",".join(issues),
        "generated_at": generated_raw,
        "age_seconds": round(age.total_seconds()),
        "validated_entries": validated,
        "functional_entries": functional,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/opt/streamworks"))
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--check-dashboard",
        action="store_true",
        help="verifica frescor/coerência de stats.json sem publicar",
    )
    args = parser.parse_args()
    if args.check_dashboard:
        health = dashboard_health(args.root)
        print(json.dumps(health, ensure_ascii=False, sort_keys=True))
        return 0 if health.get("ready") else 1
    output = args.output or args.root / "data" / "dashboard" / "pipeline-status.json"
    payload = write_status(args.root, output)
    write_stats_snapshot(args.root, output.parent / "stats.json")
    if output.parent == args.root / "data" / "dashboard":
        ensure_public_dashboard_access(args.root)
    active_value = payload.get("active_job")
    active = active_value if isinstance(active_value, dict) else {}
    print(
        f"status publicado: {output} "
        f"job={active.get('kind', 'idle')} state={active.get('status', 'idle')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
