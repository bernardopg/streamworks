#!/usr/bin/env python3
"""Emite transições de saúde comparativa do catálogo para o watchdog."""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks"))


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def main() -> None:
    latest = _read(ROOT / "data" / "dashboard" / "latest.json")
    performance = latest.get("performance")
    if not isinstance(performance, dict):
        print("Saúde comparativa indisponível no dashboard atual.")
        return
    status = str(performance.get("status") or "unknown")
    current = performance.get("current") or {}
    run_id = str(latest.get("run_id") or latest.get("today") or "unknown")
    signature = f"{run_id}:{status}:{current.get('valid', 0)}"
    state_path = ROOT / "data" / "performance_watch.json"
    previous = _read(state_path)
    previous_status = str(previous.get("status") or "")
    previous_signature = str(previous.get("signature") or "")

    if signature != previous_signature:
        if status in {"degraded", "critical"}:
            alerts = performance.get("alerts") or []
            # AUD-44: alerta ``info`` (ex.: ``config_changed``) é contexto e não
            # explica por que o catálogo está degradado; entrar na lista fazia a
            # mudança deliberada de fontes parecer mais um problema.
            details = "; ".join(
                str(alert.get("message"))
                for alert in alerts
                if isinstance(alert, dict)
                and alert.get("message")
                and alert.get("level") != "info"
            )
            delta = (performance.get("vs_baseline") or {}).get("valid_delta_pct")
            baseline = performance.get("baseline") or {}
            if baseline.get("reason") == "config_changed":
                # A variação contra a mediana de outra configuração de fontes
                # não mede degradação; o motivo real está em ``details``.
                delta = None
            rate = current.get("success_rate", "?")
            label = "CRÍTICA" if status == "critical" else "DEGRADADA"
            print(
                f"Saúde do catálogo {label}: {current.get('valid', '?')} funcionais "
                f"({delta:+.1f}% vs mediana), taxa {rate}%. {details}"
                if isinstance(delta, (int, float))
                else f"Saúde do catálogo {label}: {details}"
            )
        elif previous_status in {"degraded", "critical"} and status == "healthy":
            print(
                f"Saúde do catálogo voltou ao normal: "
                f"{current.get('valid', '?')} streams funcionais."
            )

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {"signature": signature, "status": status, "run_id": run_id},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
