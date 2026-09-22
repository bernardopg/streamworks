"""Interface pequena da fila durável de pipelines."""

from __future__ import annotations

import fcntl
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from iptv_presets import VALIDATION_PRESETS  # noqa: E402

VALID_KINDS = {"daily", "full", "vod-enrich"}
VALID_PRESETS = set(VALIDATION_PRESETS)


def write_job(path: Path, payload: dict[str, Any]) -> None:
    """Grava estado JSON por replace atômico."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temporary, path)


def queue_dir(root: Path) -> Path:
    return root / "data" / "pipeline-queue"


def enqueue_job(
    root: Path,
    kind: str,
    preset: str,
    *,
    force: bool = False,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Publica um único job pendente; retorna `busy` sem sobrescrever trabalho."""
    if kind not in VALID_KINDS:
        raise ValueError(f"tipo de pipeline inválido: {kind}")
    # vod-enrich não valida streams: preset não se aplica.
    if kind != "vod-enrich" and preset not in VALID_PRESETS:
        raise ValueError(f"preset inválido: {preset}")
    queue = queue_dir(root)
    queue.mkdir(parents=True, exist_ok=True)
    lock_path = queue / ".queue.lock"
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        active = sorted(
            path
            for state in ("pending", "running")
            for path in (queue / state).glob("*.json")
        )
        if active:
            return {
                "status": "busy",
                "job": json.loads(active[0].read_text(encoding="utf-8")),
            }
        job = {
            "id": uuid.uuid4().hex,
            "kind": kind,
            "preset": preset,
            "force": bool(force),
            "status": "pending",
            "attempt": 0,
            "requested_at": datetime.now(timezone.utc).isoformat(),
            **(options or {}),
        }
        write_job(queue / "pending" / f"{job['id']}.json", job)
        write_job(queue / "current.json", job)
        return job
