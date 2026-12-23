"""Distingue indisponibilidade da saída do job de uma falha da emissora."""

from __future__ import annotations

import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from iptv_catalog import atomic_write_json

_CONTROLS = (
    "https://github.com/",
    "https://www.cloudflare.com/",
    "https://www.google.com/",
)


def _probe(url: str) -> str:
    # HEAD sem redirecionar. Um 403 com TLS válido também prova conectividade.
    # O curl do runner respeita os mesmos proxies do preflight. Nunca persistir
    # endereço, cabeçalhos nem stderr, que podem incluir dados do proxy.
    try:
        proc = subprocess.run(
            [
                "curl",
                "-q",
                "-sI",
                "--max-time",
                "5",
                "-o",
                "/dev/null",
                "-w",
                "%{http_code} %{time_namelookup} %{time_connect} %{time_appconnect}",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=7,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError:
        return "unavailable"
    parts = proc.stdout.split()
    if proc.returncode == 0 and parts and parts[0] != "000":
        return "ok"
    if proc.returncode == 28:
        # O primeiro marco que ficou a zero localiza a fase do timeout.
        for phase, value in zip(("dns", "tcp", "tls"), parts[1:]):
            if not value.strip("0."):
                return f"{phase}_timeout"
        return "timeout"
    return {5: "dns", 6: "dns", 7: "tcp", 35: "tls", 60: "tls"}.get(
        proc.returncode, "other"
    )


class DailyNetwork:
    """Amostragem síncrona nos limites das etapas e antes de persistir falhas."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.samples: list[dict[str, Any]] = []
        self.next_check = 0.0

    def check(self, stage: str, *, force: bool = False) -> None:
        if not force and time.monotonic() < self.next_check:
            return
        for attempt in (1, 2):
            started = time.monotonic()
            with ThreadPoolExecutor(max_workers=len(_CONTROLS)) as pool:
                counts = Counter(pool.map(_probe, _CONTROLS))
            self.samples.append(
                {
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "stage": stage,
                    "attempt": attempt,
                    "elapsed_ms": round((time.monotonic() - started) * 1000),
                    "outcomes": dict(counts),
                }
            )
            atomic_write_json(self.path, self.summary())
            if counts["ok"]:
                self.next_check = time.monotonic() + 120
                return
            if attempt == 1:
                time.sleep(2)
        raise RuntimeError(
            f"rede indisponível em {stage}: duas rodadas sem resposta HTTPS dos controles; publicação interrompida"
        )

    def summary(self) -> dict[str, Any]:
        return {
            "checks": len(self.samples),
            "controls": len(_CONTROLS),
            "samples": self.samples,
        }
