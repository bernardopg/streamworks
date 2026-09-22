#!/usr/bin/env python3
"""Fila durável para pipelines solicitados pelo Telegram.

O bot somente publica requests atômicos. Este processo, com ciclo de vida e
recursos próprios, reivindica um request por vez e executa o script que já
possui flock, notificações e gates operacionais.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline_queue import queue_dir, write_job


def _recover_interrupted(queue: Path) -> None:
    """Reenfileira uma vez jobs cujo runner foi reiniciado abruptamente."""
    for path in sorted((queue / "running").glob("*.json")):
        job = json.loads(path.read_text(encoding="utf-8"))
        job["attempt"] = int(job.get("attempt", 0)) + 1
        job["interrupted_at"] = datetime.now(timezone.utc).isoformat()
        if job["attempt"] <= 1:
            job["status"] = "pending"
            target = queue / "pending" / path.name
        else:
            job["status"] = "interrupted"
            target = queue / "history" / path.name
            job["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_job(target, job)
        path.unlink(missing_ok=True)
        write_job(queue / "current.json", job)


def _claim_next(queue: Path) -> tuple[Path, dict[str, Any]] | None:
    lock_path = queue / ".queue.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pending = sorted((queue / "pending").glob("*.json"))
        if not pending:
            return None
        source = pending[0]
        job = json.loads(source.read_text(encoding="utf-8"))
        job["status"] = "running"
        job["started_at"] = datetime.now(timezone.utc).isoformat()
        target = queue / "running" / source.name
        write_job(target, job)
        source.unlink(missing_ok=True)
        write_job(queue / "current.json", job)
        return target, job


def _command(root: Path, job: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    env = dict(os.environ)
    env["STREAMWORKS_RUN_ID"] = str(job["id"])
    env["STREAMWORKS_RUN_SLOT"] = str(job.get("slot") or "queued")
    env["STREAMWORKS_RUN_REQUESTED_BY"] = str(job.get("requested_by") or "telegram")
    if job["kind"] == "vod-enrich":
        command = [
            sys.executable,
            str(root / "src" / "iptv_ops.py"),
            "vod-enrich",
            "--budget",
            str(job.get("budget", 3000)),
            "--kind",
            str(job.get("media", "all")),
        ]
    elif job["kind"] == "full":
        command = ["bash", str(root / "tools" / "ci" / "run_full_validation_remote.sh")]
        env["STREAMWORKS_FULL_VALIDATION_PRESET"] = str(job["preset"])
        if job.get("force"):
            env["STREAMWORKS_FULL_FORCE"] = "1"
    else:
        command = [
            "bash",
            str(root / "tools" / "ci" / "run_pipeline_remote.sh"),
            "--preset",
            str(job["preset"]),
        ]
    return command, env


def run_once(root: Path) -> bool:
    queue = queue_dir(root)
    claimed = _claim_next(queue)
    if claimed is None:
        return False
    running_path, job = claimed
    command, env = _command(root, job)
    try:
        result = subprocess.run(command, cwd=root, env=env, check=False)  # noqa: S603
        returncode = result.returncode
    except OSError as exc:
        returncode = 127
        job["error"] = f"{type(exc).__name__}: {exc}"
    job["status"] = (
        "completed" if returncode == 0 else "skipped" if returncode == 75 else "failed"
    )
    job["exit_code"] = returncode
    job["finished_at"] = datetime.now(timezone.utc).isoformat()
    history_path = queue / "history" / running_path.name
    write_job(history_path, job)
    running_path.unlink(missing_ok=True)
    write_job(queue / "current.json", job)
    return True


def serve(root: Path, poll_seconds: float = 2.0) -> None:
    queue = queue_dir(root)
    _recover_interrupted(queue)
    stopping = False

    def stop(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping:
        if not run_once(root):
            time.sleep(poll_seconds)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks")),
    )
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args()
    if args.once:
        raise SystemExit(0 if run_once(args.root) else 75)
    serve(args.root, args.poll_seconds)


if __name__ == "__main__":
    main()
