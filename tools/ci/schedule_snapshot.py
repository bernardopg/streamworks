#!/usr/bin/env python3
"""Snapshot da agenda dos timers do systemd para o bot do Telegram.

Na máquina de cálculo os jobs do pipeline são timers do systemd do usuário
(``deploy/systemd/laptop/``). O bot roda em contêiner e não fala com o
systemd, então ``tools/ci/laptop_job.sh`` passa a saída de
``systemctl --user list-timers --output=json`` por aqui e grava
``data/run-state/schedule.json``, que o ``/agenda`` lê.

Uso: systemctl --user list-timers 'streamworks-job@*' --all --output=json |
     schedule_snapshot.py <destino.json>
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

UNIT_RE = re.compile(r"streamworks-job@(?P<job>[a-z0-9-]+)\.timer")


def build(timers: object, now: datetime) -> dict[str, object]:
    """Converte a lista do systemd em {generated_at, jobs: [{job, next}]}."""
    jobs = []
    for timer in timers if isinstance(timers, list) else []:
        if not isinstance(timer, dict):
            continue
        match = UNIT_RE.fullmatch(str(timer.get("unit") or ""))
        next_usec = timer.get("next")
        # Timer sem próximo disparo vem com 0 ou null.
        if not match or not isinstance(next_usec, int) or next_usec <= 0:
            continue
        when = datetime.fromtimestamp(next_usec / 1_000_000, tz=timezone.utc)
        jobs.append({"job": match["job"], "next": when.isoformat(timespec="seconds")})
    jobs.sort(key=lambda row: (row["next"], row["job"]))
    return {
        "schema": "streamworks-schedule/v1",
        "source": "systemd",
        "generated_at": now.isoformat(timespec="seconds"),
        "jobs": jobs,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        timers = json.load(sys.stdin)
    except ValueError:
        print("schedule_snapshot: entrada não é JSON", file=sys.stderr)
        return 1
    target = Path(argv[1])
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(
        json.dumps(build(timers, datetime.now(timezone.utc)), ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(temporary, target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
