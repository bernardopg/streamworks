"""Acorda o transporte SSH quando o Control Room sinaliza um pedido."""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import time
from contextlib import closing
from urllib.parse import urlsplit


def poll(url: str, token: str) -> str:
    base = urlsplit(url)
    if (
        base.scheme not in ("http", "https")
        or not base.hostname
        or base.username
        or base.query
        or base.fragment
    ):
        raise ValueError("URL inválida")
    # Sem redirecionamento nem proxy de ambiente: o token só vai ao host escolhido.
    client = (
        http.client.HTTPSConnection
        if base.scheme == "https"
        else http.client.HTTPConnection
    )
    with closing(client(base.hostname, base.port, timeout=28)) as conn:
        path = base.path.rstrip("/") + "/internal/pipeline-queue?wait=1"
        conn.request("GET", path, headers={"X-IPTV-Control-Token": token})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError("consulta recusada")
        data = json.loads(response.read(4096))
    if (
        not isinstance(data, dict)
        or type(data.get("count")) is not int
        or data["count"] < 0
        or not isinstance(data.get("revision"), str)
        or not data["revision"]
    ):
        raise ValueError("sinal inválido")
    return data["revision"] if data["count"] else ""


def main() -> None:
    url = os.environ.get("STREAMWORKS_QUEUE_URL")
    if not url:
        return
    token = os.environ.pop("IPTV_CONTROL_TOKEN", "")
    if not token:
        sys.exit("Falta o token de controle da fila")
    previous = ""
    retry_at = 0.0
    delay = 2
    while True:
        try:
            revision = poll(url, token)
            if revision and (revision != previous or time.monotonic() >= retry_at):
                subprocess.run(
                    [
                        "systemctl",
                        "--user",
                        "start",
                        "streamworks-job@heartbeat.service",
                    ],
                    check=True,
                    timeout=60,
                )
                # O rsync pode falhar mesmo quando a unidade termina com sucesso.
                retry_at = time.monotonic() + 60
            previous = revision
            delay = 2
            time.sleep(1)
        except (
            OSError,
            ValueError,
            http.client.HTTPException,
            subprocess.SubprocessError,
        ):
            print(
                f"Falha ao consultar ou trazer a fila. Nova tentativa em {delay} s.",
                file=sys.stderr,
            )
            time.sleep(delay)
            delay = min(60, delay * 2)


if __name__ == "__main__":
    main()
