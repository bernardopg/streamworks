#!/usr/bin/env python3
"""Bot Telegram interativo do pipeline StreamWorks — roda no droplet (systemd).

Comandos: /status, /trigger, /logs [n], /count, /disk, /help
Responde apenas ao TELEGRAM_CHAT_ID configurado em /opt/streamworks/.env.
Long polling via getUpdates; offset persistido em logs/bot.offset para não
reprocessar mensagens após restart.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path("/opt/streamworks")
ENV_FILE = ROOT / ".env"
OFFSET_FILE = ROOT / "logs" / "bot.offset"
PIPELINE_SCRIPT = ROOT / "tools" / "ci" / "run_pipeline_remote.sh"
MANUAL_LOG = ROOT / "logs" / "manual.log"
FUNCTIONAL = ROOT / "playlists" / "current" / "functional.m3u"

POLL_TIMEOUT = 50


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip()
    return env


ENV = load_env()
TOKEN = ENV["TELEGRAM_BOT_TOKEN"]
CHAT_ID = int(ENV["TELEGRAM_CHAT_ID"])
API = f"https://api.telegram.org/bot{TOKEN}"


def api_call(method: str, payload: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        f"{API}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def send(text: str) -> None:
    # Sem parse_mode: logs e nomes de canais contêm caracteres que quebram Markdown
    api_call("sendMessage", {"chat_id": CHAT_ID, "text": text[:4000]})


def sh(cmd: str) -> str:
    proc = subprocess.run(
        ["bash", "-c", cmd], capture_output=True, text=True, timeout=30
    )
    return (proc.stdout + proc.stderr).strip()


def pipeline_running() -> bool:
    return (
        subprocess.run(
            ["pgrep", "-f", "run_pipeline_remote.sh"], capture_output=True
        ).returncode
        == 0
    )


def functional_count() -> int:
    if not FUNCTIONAL.exists():
        return 0
    return sum(
        1
        for line in FUNCTIONAL.open(encoding="utf-8", errors="replace")
        if line.startswith("#EXTINF")
    )


def today_log() -> Path:
    return ROOT / "logs" / f"pipeline-{date.today().isoformat()}.log"


def cmd_status() -> str:
    up = sh("uptime -p && uptime | grep -o 'load average.*'")
    log = today_log()
    if log.exists():
        mtime = time.strftime("%H:%M", time.localtime(log.stat().st_mtime))
        tail = sh(f"tail -3 {log}")
        log_info = f"Log de hoje (últ. atividade {mtime}):\n{tail}"
    else:
        log_info = "Sem log de pipeline hoje ainda."
    running = (
        "🟢 pipeline RODANDO agora" if pipeline_running() else "⚪ pipeline ocioso"
    )
    return f"📊 Status do droplet\n\n{up}\n\n{running}\n📺 Streams funcionais: {functional_count()}\n\n{log_info}"


def cmd_trigger() -> str:
    if pipeline_running():
        return "⚠️ Pipeline já está rodando. Use /logs para acompanhar."
    with MANUAL_LOG.open("a") as out:
        subprocess.Popen(
            ["bash", str(PIPELINE_SCRIPT)],
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return "🚀 Pipeline disparado em background. Você receberá as notificações de cada etapa."


def cmd_logs(arg: str) -> str:
    n = int(arg) if arg.isdigit() else 20
    log = today_log()
    if not log.exists():
        log = MANUAL_LOG
    if not log.exists():
        return "Nenhum log disponível."
    return f"📜 {log.name} (últimas {n}):\n\n{sh(f'tail -n {n} {log}')}"


def cmd_count() -> str:
    mtime = "—"
    if FUNCTIONAL.exists():
        mtime = time.strftime("%d/%m %H:%M", time.localtime(FUNCTIONAL.stat().st_mtime))
    return f"📺 {functional_count()} streams funcionais (playlist de {mtime})"


def cmd_disk() -> str:
    return f"💾 Disco:\n{sh('df -h / | tail -2')}\n\nMaiores diretórios:\n{sh('du -sh /opt/streamworks/* 2>/dev/null | sort -rh | head -5')}"


HELP = (
    "🤖 StreamWorks Pipeline Bot\n\n"
    "/status — droplet + último pipeline\n"
    "/trigger — dispara o pipeline agora\n"
    "/logs [n] — últimas n linhas do log (padrão 20)\n"
    "/count — streams funcionais\n"
    "/disk — uso de disco\n"
    "/help — esta mensagem"
)


def handle(text: str) -> str:
    parts = text.strip().split(maxsplit=1)
    cmd = parts[0].split("@")[0].lower()
    arg = parts[1] if len(parts) > 1 else ""
    if cmd == "/status":
        return cmd_status()
    if cmd == "/trigger":
        return cmd_trigger()
    if cmd == "/logs":
        return cmd_logs(arg)
    if cmd == "/count":
        return cmd_count()
    if cmd == "/disk":
        return cmd_disk()
    if cmd in ("/help", "/start"):
        return HELP
    return "Comando desconhecido. /help para a lista."


def register_commands() -> None:
    api_call(
        "setMyCommands",
        {
            "commands": [
                {"command": "status", "description": "Droplet + último pipeline"},
                {"command": "trigger", "description": "Dispara o pipeline agora"},
                {"command": "logs", "description": "Últimas linhas do log"},
                {"command": "count", "description": "Streams funcionais"},
                {"command": "disk", "description": "Uso de disco"},
                {"command": "help", "description": "Ajuda"},
            ]
        },
    )


def read_offset() -> int:
    try:
        return int(OFFSET_FILE.read_text().strip())
    except (OSError, ValueError):
        return 0


def main() -> None:
    register_commands()
    offset = read_offset()
    print(f"bot online (offset={offset})", flush=True)
    while True:
        try:
            resp = api_call(
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": POLL_TIMEOUT,
                    "allowed_updates": ["message"],
                },
                timeout=POLL_TIMEOUT + 10,
            )
            for update in resp.get("result", []):
                offset = update["update_id"] + 1
                OFFSET_FILE.write_text(str(offset))
                msg = update.get("message") or {}
                chat_id = (msg.get("chat") or {}).get("id")
                text = msg.get("text") or ""
                if chat_id != CHAT_ID:
                    print(f"ignorado: chat {chat_id}", flush=True)
                    continue
                if text.startswith("/"):
                    try:
                        send(handle(text))
                    except Exception as exc:  # noqa: BLE001 — bot não pode morrer por comando
                        send(f"❌ Erro ao executar {text}: {exc}")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"poll falhou ({exc}); retry em 5s", flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
