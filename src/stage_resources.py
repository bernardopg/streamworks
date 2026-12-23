"""Amostragem leve do cgroup v2 do job, incluindo processos filhos."""

from __future__ import annotations

import threading
from pathlib import Path


class StageResources:
    """Uma amostra em cada limite da etapa e uma a cada cinco segundos."""

    def __init__(self, root: Path = Path("/sys/fs/cgroup")) -> None:
        self.root = root
        self.metrics: dict[str, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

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
        return self.metrics
