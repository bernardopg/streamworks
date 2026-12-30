"""Control Room, bot e job de verdade em processos, numa raiz descartável.

O servidor deriva todos os caminhos da pasta acima de ``src/``. A raiz leva uma
cópia do código, e nada lê nem grava o ``data/`` do checkout.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from support.media_server import Backend, Reply

REPO = Path(__file__).resolve().parents[2]
SUPPORT = Path(__file__).resolve().parent
CHAT = 4242
EXIT_PORT_IN_USE = 98


def make_root(root: Path, dotenv: Mapping[str, str]) -> Path:
    """Raiz com o código, a configuração mínima e o ``.env`` pedido."""
    shutil.copytree(REPO / "src", root / "src")
    shutil.copytree(REPO / "tools" / "ci", root / "tools" / "ci")
    shutil.copy(SUPPORT / "offline_boot.py", root / "tools" / "ci")
    shutil.copy(SUPPORT / "pipeline_stages.py", root / "streamworks")
    (root / "tools" / "ci" / "sitecustomize.py").write_text(
        "import offline_boot\n\noffline_boot.install()\n", encoding="utf-8"
    )
    for name in ("config", "data", "logs", "bin", ".venv/bin", "playlists/current"):
        (root / name).mkdir(parents=True)
    for name in ("sources", "filters", "blocked_hosts", "epgs", "discovery_seeds"):
        (root / "config" / f"{name}.txt").write_text("# sintético\n", encoding="utf-8")
    # Marcas com que o CLI reconhece a raiz do projeto.
    for name in ("pyproject.toml", "apps/hub/package.json"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, root / name)
    (root / "config" / "profiles.json").write_text("[]\n", encoding="utf-8")
    lines = [f"{key}={value}\n" for key, value in dotenv.items()]
    (root / ".env").write_text("".join(lines), encoding="utf-8")
    # O job chama o Python da raiz; o ``curl`` falso anota o pedido e não sai.
    for path, body in (
        (root / ".venv" / "bin" / "python", f'exec "{sys.executable}" "$@"'),
        (root / "bin" / "ffprobe", "echo '{}'"),
        (
            root / "bin" / "curl",
            f"printf '%s ' \"$@\" >>'{root}/curl.log'\necho >>'{root}/curl.log'\necho '{{}}'",
        ),
    ):
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)
    return root


def environment(root: Path, extra: Mapping[str, str]) -> dict[str, str]:
    """Ambiente fechado: nem proxy, nem segredo de quem roda o teste."""
    return {
        "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
        "HOME": str(root / "home"),
        "LANG": "C.UTF-8",
        "PYTHONPATH": f"{root / 'src'}:{root / 'tools' / 'ci'}",
        "PYTHONUNBUFFERED": "1",
        "STREAMWORKS_ROOT": str(root),
        "STREAMWORKS_ENV_FILE": str(root / ".env"),
        "STREAMWORKS_CONTAINER_ENV_FILE": str(root / "sem-snapshot"),
        "STREAMWORKS_PIPELINE_LOCK": str(root / "pipeline.lock"),
        "STREAMWORKS_VOD_LOCK": str(root / "vod.lock"),
        "IPTV_MPV_SOCKET": str(root / "mpv.sock"),
        **extra,
    }


def run_job(root: Path, script: str = "run_pipeline_remote.sh", **extra: str) -> str:
    """O próximo run, pelo wrapper que o agendador chama; devolve a saída."""
    done = subprocess.run(
        ["bash", str(root / "tools" / "ci" / script), "--no-notify"],
        cwd=root,
        env=environment(root, extra),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    output = done.stdout + done.stderr
    assert done.returncode == 0, output[-3000:]
    return output


@contextmanager
def running_stages(root: Path, **extra: str) -> Iterator[Callable[[], str]]:
    """As etapas do run em paralelo ao resto do teste, sem o wrapper.

    Entrega uma função que espera o fim e devolve a saída.
    """
    process = subprocess.Popen(
        [sys.executable, str(root / "streamworks"), "cli", "daily"],
        cwd=root,
        env=environment(root, extra),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    def finish() -> str:
        output, _ = process.communicate(timeout=60)
        assert process.returncode == 0, output[-3000:]
        return output

    try:
        yield finish
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        assert process.stdout is not None
        process.stdout.close()


def _spawn(root: Path, env: Mapping[str, str], log: Path, *args: str):
    with log.open("ab") as handle:
        return subprocess.Popen(
            [sys.executable, str(root / "tools" / "ci" / "offline_boot.py"), *args],
            cwd=root,
            env=environment(root, env),
            stdout=handle,
            stderr=subprocess.STDOUT,
            # O padrão do contêiner: arquivo novo sai legível por todos.
            umask=0o022,
        )


def _stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class ControlRoom:
    def __init__(self, root: Path, port: int, process: subprocess.Popen) -> None:
        self.root = root
        self.port = port
        self.process = process
        self.token = ""

    @property
    def log(self) -> str:
        return (self.root / "control-room.log").read_text(encoding="utf-8")

    def request(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> tuple[int, str, bytes]:
        """``(status, cabeçalhos, corpo)``; sem ``headers``, com o token de controle."""
        if headers is None:
            headers = {"X-IPTV-Control-Token": self.token}
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            link.request(
                method, path, data if body is not None else None, dict(headers)
            )
            answer = link.getresponse()
            return answer.status, str(answer.headers), answer.read()
        finally:
            link.close()

    def call(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        status, _headers, data = self.request(method, path, body)
        assert status == 200, (path, data)
        return json.loads(data)


@contextmanager
def control_room(
    root: Path, env: Mapping[str, str], redirects: Mapping[str, str]
) -> Iterator[ControlRoom]:
    env = {**env, "OFFLINE_REDIRECTS": json.dumps(dict(redirects))}
    log = root / "control-room.log"
    for _attempt in range(5):
        with socket.create_server(("127.0.0.1", 0)) as probe:
            port = probe.getsockname()[1]
        process = _spawn(root, env, log, "control_room_server", "--port", str(port))
        room = ControlRoom(root, port, process)
        deadline = time.monotonic() + 30
        while process.poll() is None and time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.03)
        # Outro processo do xdist levou a porta entre a sonda e o bind.
        if process.poll() != EXIT_PORT_IN_USE:
            break
    assert process.poll() is None, room.log
    try:
        yield room
    finally:
        _stop(process)


class Telegram(Backend):
    """Bot API local: entrega comandos e guarda cada resposta com o token usado."""

    url = ""

    def __init__(self) -> None:
        super().__init__()
        self.updates: list[dict[str, Any]] = []
        self.sent: list[tuple[str, str]] = []
        self.changed = threading.Condition()

    def answer(self, method, path, query, headers, body):
        _, token, action = path.split("/")
        data = json.loads(body)
        with self.changed:
            if action == "getUpdates":
                pending = [u for u in self.updates if u["update_id"] >= data["offset"]]
                if not pending:
                    self.changed.wait(0.2)
                return Reply(200, {"ok": True, "result": pending})
            if action == "sendMessage":
                self.sent.append((token.removeprefix("bot"), data["text"]))
                self.changed.notify_all()
        return Reply(200, {"ok": True, "result": {"message_id": len(self.sent)}})

    def command(self, text: str) -> tuple[str, str]:
        """Manda o comando e devolve ``(token usado, resposta)``."""
        with self.changed:
            seen = len(self.sent)
            update = {"message": {"chat": {"id": CHAT}, "text": text}}
            self.updates.append({"update_id": len(self.updates) + 1, **update})
            self.changed.notify_all()
            assert self.changed.wait_for(lambda: len(self.sent) > seen, 30), text
            return self.sent[seen]


@contextmanager
def telegram_bot(
    root: Path, env: Mapping[str, str], telegram: Telegram
) -> Iterator[subprocess.Popen]:
    env = {
        **env,
        "OFFLINE_REDIRECTS": json.dumps({"https://api.telegram.org": telegram.url}),
    }
    process = _spawn(root, env, root / "bot.log", "telegram_bot")
    try:
        yield process
    finally:
        _stop(process)
