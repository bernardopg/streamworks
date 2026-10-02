"""Atividade e perfil locais: heartbeat não é confirmação de avanço funcional."""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import resource
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


# Cardinalidade por tentativa, não por stream. Comparação denuncia truncamento.
MAX_PHASE_TIMINGS = 256


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _resources() -> dict[str, float | int]:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    result: dict[str, float | int] = {
        "cpu_seconds": usage.ru_utime + usage.ru_stime,
        # Linux informa KiB; representa pico do processo, não consumo da fase.
        "process_peak_rss_kib": usage.ru_maxrss,
    }
    try:
        for line in Path("/proc/self/io").read_text().splitlines():
            key, value = line.split(":", 1)
            if key in {"read_bytes", "write_bytes", "rchar", "wchar"}:
                result[key] = int(value.strip())
    except (OSError, ValueError):
        pass
    return result


@dataclass
class Phase:
    name: str
    phase_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started_at: str = field(default_factory=_now)
    started: float = field(default_factory=time.monotonic)
    baseline: dict[str, float | int] = field(default_factory=_resources)
    completed: int | None = None
    total: int | None = None
    last_progress_at: str | None = None

    def metrics(self) -> dict[str, float | int]:
        current = _resources()
        return {
            "elapsed_seconds": round(time.monotonic() - self.started, 3),
            **{
                key: round(max(0, value - self.baseline.get(key, value)), 3)
                for key, value in current.items()
                if key != "process_peak_rss_kib"
            },
            "process_peak_rss_kib": current["process_peak_rss_kib"],
        }


class Recorder:
    """Uma thread por operação externa; subfases compartilham o checkpoint."""

    def __init__(self, data_dir: Path, run_id: str, interval: float) -> None:
        if not run_id or any(
            c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
            for c in run_id
        ):
            raise ValueError("run_id inválido")
        self.path = data_dir / "run-progress" / f"{run_id}.json"
        self.run_id = run_id
        self.attempt = os.environ.get("STREAMWORKS_RUN_ATTEMPT", "0")
        if interval <= 0:
            raise ValueError("intervalo deve ser positivo")
        self.interval = interval
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.stack: list[Phase] = []
        self.timings: list[dict[str, Any]] = []
        self.timings_count = 0
        self.prior_truncation = False
        self.error: str | None = None
        try:
            previous = json.loads(self.path.read_text())
            timings = previous.get("phase_timings", [])
            if (
                isinstance(timings, list)
                and str(previous.get("attempt", "0")) == self.attempt
            ):
                self.timings = timings[-MAX_PHASE_TIMINGS:]
                self.prior_truncation = (
                    previous.get("phase_timings_truncated", False) is not False
                )
                count = previous.get("phase_timings_count")
                self.timings_count = (
                    count
                    if type(count) is int and count >= len(timings)
                    else len(timings)
                )
        except (OSError, ValueError, AttributeError):
            pass
        self.thread = threading.Thread(target=self._heartbeat, daemon=True)

    def publish(self, status: str = "running") -> None:
        # Falha de observabilidade não interrompe nem substitui o pipeline.
        with self.lock:
            phase = self.stack[-1] if self.stack else None
            payload = {
                "schema": "streamworks-run-progress/v1",
                "run_id": self.run_id,
                "attempt": self.attempt,
                "status": status,
                "heartbeat_at": _now(),
                "stage": phase.name if phase else None,
                "phase_id": phase.phase_id if phase else None,
                "started_at": phase.started_at if phase else None,
                "completed": phase.completed if phase else None,
                "total": phase.total if phase else None,
                "last_progress_at": phase.last_progress_at if phase else None,
                "metrics": phase.metrics() if phase else {},
                "phase_timings": self.timings,
                "phase_timings_count": self.timings_count,
                "phase_timings_truncated": self.prior_truncation
                or self.timings_count > len(self.timings),
                "metrics_scope": "process_inclusive_nested_phases",
            }
            temporary = self.path.with_suffix(".tmp")
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(json.dumps(payload, ensure_ascii=False))
                os.replace(temporary, self.path)
            except OSError as exc:
                self.error = type(exc).__name__
                with contextlib.suppress(OSError):
                    temporary.unlink(missing_ok=True)

    def _heartbeat(self) -> None:
        while not self.stop.wait(self.interval):
            self.publish()

    def advance(self, completed: int, total: int | None = None) -> None:
        with self.lock:
            phase = self.stack[-1]
            previous = phase.completed
            initialize = previous is None
            reset = previous is not None and completed < previous
            if completed > (previous or 0):
                phase.last_progress_at = _now()
            elif reset:
                phase.last_progress_at = None
            phase.completed = completed
            phase.total = total
            # Um checkpoint na inicialização/reset; nunca um write por resultado.
            if initialize or reset:
                self.publish()


_ACTIVE: contextvars.ContextVar[Recorder | None] = contextvars.ContextVar(
    "run_progress", default=None
)


def advance(completed: int, total: int | None = None) -> None:
    recorder = _ACTIVE.get()
    if recorder is not None:
        recorder.advance(completed, total)


@contextlib.contextmanager
def observe_phase(
    data_dir: Path, run_id: str, name: str, *, interval: float = 30.0
) -> Iterator[None]:
    """Nome fixo de operação, sem caminhos/URLs; métricas inclusivas por subfase."""
    recorder = _ACTIVE.get()
    owner = recorder is None or recorder.run_id != run_id
    if owner:
        recorder = Recorder(data_dir, run_id, interval)
    assert recorder is not None
    token = _ACTIVE.set(recorder)
    phase = Phase(name)
    with recorder.lock:
        recorder.stack.append(phase)
        recorder.publish()
    if owner:
        recorder.thread.start()
    status = "completed"
    try:
        yield
    except BaseException:
        status = "failed"
        raise
    finally:
        if owner:
            recorder.stop.set()
            recorder.thread.join()
        with recorder.lock:
            recorder.timings.append(
                {
                    "stage": name,
                    "phase_id": phase.phase_id,
                    "started_at": phase.started_at,
                    "finished_at": _now(),
                    "status": status,
                    "completed": phase.completed,
                    "total": phase.total,
                    **phase.metrics(),
                }
            )
            recorder.timings_count += 1
            recorder.timings = recorder.timings[-MAX_PHASE_TIMINGS:]
            # Mantém a fase encerrada no último checkpoint externo.
            if owner:
                recorder.publish(status)
            recorder.stack.pop()
            if not owner:
                recorder.publish()
        _ACTIVE.reset(token)
