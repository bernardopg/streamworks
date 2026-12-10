#!/usr/bin/env python3
"""Aplica a cadência por tipo de run aos timers do systemd do usuário (PIPE-04).

A cadência do daily, da full-validation e do VOD é ajuste do catálogo
(``STREAMWORKS_CADENCE_*`` em ``src/runtime_settings.py``): vem do
``deploy/docker/.env`` e, por cima, de ``config/runtime_settings.json``, que a
aba de ajustes do Hub grava. Os timers ficam no systemd do usuário da máquina
de cálculo, fora dos contêineres; este script traduz a escolha em
``OnCalendar`` num drop-in de cada timer:

    ~/.config/systemd/user/streamworks-job@daily.timer.d/cadence.conf

Na escolha padrão o drop-in sai e vale o horário do ``.timer`` versionado. Só
recarrega o systemd quando algum arquivo mudou. O ``laptop_job.sh`` roda o
script em todo job, e o de publicação roda a cada 5 minutos: uma troca na UI
chega aos timers nesse prazo.

Uso: job_cadence.py [--env deploy/docker/.env] [--unit-dir DIR] [--no-reload]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import runtime_settings  # noqa: E402

DROP_IN = "cadence.conf"


def read_env(path: Path) -> dict[str, str]:
    """``CHAVE=valor`` do ``.env`` (sem expansão; aspas simples ou duplas saem)."""
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


def drop_in_text(job: str, calendar: str) -> str:
    return (
        "# Gerado por tools/ci/job_cadence.py a partir do ajuste de cadência"
        f" (PIPE-04).\n[Timer]\nOnCalendar=\nOnCalendar={calendar}\n"
    )


def apply(env: dict[str, str], unit_dir: Path) -> list[str]:
    """Grava ou remove os drop-ins; devolve o que mudou, para o log."""
    config_dir = env.get("STREAMWORKS_CONFIG_DIR", "")
    values = {k: v for k, v in env.items() if k in runtime_settings.JOB_CADENCES}
    if config_dir:
        saved = runtime_settings.load(Path(config_dir))
        values.update(
            {k: v for k, v in saved.items() if k in runtime_settings.JOB_CADENCES}
        )
    changes: list[str] = []
    for job, (calendar, is_default) in runtime_settings.job_calendars(values).items():
        path = unit_dir / f"streamworks-job@{job}.timer.d" / DROP_IN
        if is_default:
            if path.exists():
                path.unlink()
                changes.append(f"{job}: horário padrão ({calendar})")
            continue
        text = drop_in_text(job, calendar)
        try:
            current = path.read_text(encoding="utf-8")
        except OSError:
            current = ""
        if current != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            changes.append(f"{job}: {calendar}")
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env", type=Path, default=ROOT / "deploy" / "docker" / ".env")
    parser.add_argument(
        "--unit-dir",
        type=Path,
        default=Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
        / "systemd"
        / "user",
    )
    parser.add_argument("--no-reload", action="store_true")
    args = parser.parse_args(argv)
    changes = apply(read_env(args.env), args.unit_dir)
    for change in changes:
        print(f"cadência: {change}")
    if changes and not args.no_reload:
        result = subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
        return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
