#!/usr/bin/env python3
"""Porteiro de rede dos jobs da máquina de cálculo (OPS-08).

A máquina é um notebook: pode ligar antes de o Wi-Fi conectar e pode estar no
ponto de acesso de um celular. O systemd do usuário não espera a rede
(``network-online.target`` é do sistema), então o timer atrasado disparava no
boot, o ``fetch`` falhava em segundos e o dia ficava sem run. No celular, um
daily baixaria centenas de listas e testaria milhares de canais pelo plano de
dados de quem usa.

``gate`` responde antes do job: espera a rede por alguns minutos e, se ela não
vier ou se a conexão for limitada, grava o job como adiado. ``resume``, chamado
em cada batimento, lista os adiados assim que houver rede sem limite.

A conexão é limitada quando o NetworkManager a marca assim (a pessoa pode
marcar qualquer rede: ``nmcli connection modify <nome> connection.metered yes``)
ou quando o gateway é o do ponto de acesso do iPhone, que o NetworkManager não
reconhece sozinho. Marcar a rede com ``connection.metered no`` libera os jobs.

Uso: network_gate.py --state DIR gate JOB [--wait SEGUNDOS]
     network_gate.py --state DIR resume
Saída do gate: 0 roda, 75 (EX_TEMPFAIL) adiado. Qualquer outra falha daqui não
deve impedir o job: quem chama só para no 75.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

#: Jobs que dependem da internet, na ordem em que são retomados. Os outros
#: (retention, backup, watchdog, host-block) trabalham no disco.
NETWORK_JOBS = ("daily", "full", "vod", "guide", "source-health")
DEFERRED = 75
#: Endereço fixo do iPhone no ponto de acesso (Wi-Fi, USB e Bluetooth).
IPHONE_GATEWAY = "172.20.10.1"
#: Basta um responder. São nomes, e não IPs, para provar também o DNS.
PROBES = (("api.github.com", 443), ("one.one.one.one", 443))
POLL_SECONDS = 5


def _output(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


def default_route(output: Callable[[list[str]], str] = _output) -> tuple[str, str]:
    """Interface e gateway da rota padrão de menor métrica; vazios sem rota."""
    try:
        routes = json.loads(output(["ip", "-j", "route", "show", "default"]) or "[]")
    except ValueError:
        return "", ""
    rows = [row for row in routes if isinstance(row, dict) and row.get("dev")]
    if not rows:
        return "", ""
    best = min(rows, key=lambda row: int(row.get("metric") or 0))
    return str(best["dev"]), str(best.get("gateway") or "")


def metered(output: Callable[[list[str]], str] = _output) -> bool:
    """A rota padrão passa por uma conexão limitada?"""
    device, gateway = default_route(output)
    if not device:
        return False
    state = output(["nmcli", "-g", "GENERAL.METERED", "device", "show", device]).strip()
    # "yes", "yes (guessed)", "no", "no (guessed)" ou "unknown". O "no" sem
    # palpite é escolha da pessoa e vale mais que o gateway.
    if state.startswith("yes"):
        return True
    return state != "no" and gateway == IPHONE_GATEWAY


def online(
    connect: Callable[..., socket.socket] = socket.create_connection,
) -> bool:
    for address in PROBES:
        try:
            connect(address, timeout=5).close()
        except OSError:
            continue
        return True
    return False


def wait_online(
    seconds: float,
    *,
    check: Callable[[], bool] = online,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    deadline = clock() + seconds
    while not check():
        if clock() >= deadline:
            return False
        sleep(POLL_SECONDS)
    return True


def _marker(state: Path, job: str) -> Path:
    return state / f"{job}.json"


def defer(state: Path, job: str, reason: str) -> None:
    """Anota o adiamento; a data do primeiro é mantida."""
    path = _marker(state, job)
    since = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        since = str(json.loads(path.read_text(encoding="utf-8"))["since"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    state.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_text(
        json.dumps({"job": job, "since": since, "reason": reason}) + "\n",
        encoding="utf-8",
    )
    partial.replace(path)


def gate(state: Path, job: str, wait: float) -> int:
    if job not in NETWORK_JOBS:
        return 0
    reason = ""
    if os.environ.get("STREAMWORKS_ALLOW_METERED") != "1" and metered():
        reason = "conexão limitada"
    elif not wait_online(wait):
        reason = "sem internet"
    # Conectou durante a espera: a rede que chegou pode ser a do celular.
    elif os.environ.get("STREAMWORKS_ALLOW_METERED") != "1" and metered():
        reason = "conexão limitada"
    if reason:
        defer(state, job, reason)
        print(f"job {job} adiado: {reason}", file=sys.stderr)
        return DEFERRED
    _marker(state, job).unlink(missing_ok=True)
    return 0


def resume(state: Path) -> list[str]:
    """Jobs adiados que já podem rodar. O próprio gate apaga a anotação."""
    pending = [job for job in NETWORK_JOBS if _marker(state, job).is_file()]
    if not pending or metered() or not online():
        return []
    return pending


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Porteiro de rede dos jobs")
    parser.add_argument("--state", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    gate_parser = commands.add_parser("gate")
    gate_parser.add_argument("job")
    gate_parser.add_argument("--wait", type=float, default=180)
    commands.add_parser("resume")
    args = parser.parse_args(argv)
    if args.command == "gate":
        return gate(args.state, args.job, args.wait)
    for job in resume(args.state):
        print(job)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
