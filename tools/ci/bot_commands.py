"""Execução de comandos do bot com resultado explícito e lock compartilhado."""

from __future__ import annotations

import fcntl
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass(frozen=True)
class CommandResult:
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    timed_out: bool = False
    busy: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.busy

    @property
    def output(self) -> str:
        return "\n".join(
            part.strip() for part in (self.stdout, self.stderr) if part.strip()
        )


def run_command(
    argv: Sequence[str], *, cwd: Path | None = None, timeout: int = 30
) -> CommandResult:
    try:
        proc = subprocess.run(
            list(argv), cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        return CommandResult(
            stdout=str(exc.stdout or ""),
            stderr=str(exc.stderr or ""),
            returncode=124,
            timed_out=True,
        )
    return CommandResult(proc.stdout, proc.stderr, proc.returncode)


def run_locked_command(
    lock_path: Path,
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    timeout: int = 30,
) -> CommandResult:
    """Mantém o lock do pipeline durante toda a execução do comando."""
    try:
        with lock_path.open("a") as lock_file:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return CommandResult(returncode=75, busy=True)
            try:
                return run_command(argv, cwd=cwd, timeout=timeout)
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
    except OSError as exc:
        return CommandResult(stderr=f"lock inacessível: {exc}", returncode=74)
