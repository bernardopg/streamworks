"""Amostragem leve do cgroup v2 do job, incluindo processos filhos."""

from __future__ import annotations

import threading
import time
from pathlib import Path


class StageResources:
    """Uma amostra em cada limite da etapa e uma a cada cinco segundos."""

    def __init__(self, root: Path = Path("/sys/fs/cgroup")) -> None:
        self.root = root
        self.metrics: dict[str, int] = {}
        self._cpu_start: tuple[int, int, int, int] | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _cpu(self) -> tuple[int, int, int, int] | None:
        try:
            stats = dict(
                line.split()
                for line in (self.root / "cpu.stat").read_text().splitlines()
            )
            return (
                time.monotonic_ns(),
                int(stats["usage_usec"]),
                int(stats.get("throttled_usec", 0)),
                int(stats.get("nr_throttled", 0)),
            )
        except (OSError, ValueError, KeyError):
            return None

    def sample(self) -> None:
        for filename, name in (
            ("memory.current", "memory_sample_max_bytes"),
            ("memory.peak", "container_peak_bytes"),
            ("memory.swap.current", "swap_sample_max_bytes"),
        ):
            try:
                value = int((self.root / filename).read_text())
            except (OSError, ValueError):
                continue
            self.metrics[name] = max(value, self.metrics.get(name, 0))

    def _collect(self) -> None:
        while not self._stop.wait(5):
            self.sample()

    def start(self) -> None:
        self._cpu_start = self._cpu()
        self.sample()
        if self.metrics:
            thread = threading.Thread(target=self._collect, daemon=True)
            try:
                thread.start()
            except RuntimeError:
                # Esgotamento de threads não deve impedir a etapa.
                return
            self._thread = thread

    def finish(self) -> dict[str, int]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self.sample()
        if self._cpu_start and (end := self._cpu()):
            elapsed, used, blocked, events = (
                b - a for a, b in zip(self._cpu_start, end)
            )
            if elapsed > 0 and min(used, blocked, events) >= 0:
                self.metrics.update(
                    cpu_usage_us=used,
                    cpu_mean_millicores=used * 1_000_000 // elapsed,
                    cpu_throttled_us=blocked,
                    cpu_throttled_events=events,
                )
                try:
                    quota, period = (self.root / "cpu.max").read_text().split()
                    self.metrics["cpu_quota_millicores"] = (
                        int(quota) * 1000 // int(period)
                    )
                except (OSError, ValueError, ZeroDivisionError):
                    pass
        return self.metrics
