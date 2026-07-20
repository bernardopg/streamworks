#!/usr/bin/env python3
"""Bot Telegram interativo do pipeline StreamWorks — roda no droplet (systemd).

Comandos: /status, /trigger, /logs [n], /count, /disk, /sources, /catalog,
/quarantine, /report, /help
Responde apenas ao TELEGRAM_CHAT_ID configurado em /opt/streamworks/.env.
Long polling via getUpdates; offset persistido em logs/bot.offset para não
reprocessar mensagens após restart.
"""

from __future__ import annotations

import fcntl
import json
import os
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
PIPELINE_LOCK = Path(
    os.environ.get("STREAMWORKS_PIPELINE_LOCK", "/run/lock/streamworks-pipeline.lock")
)
SOURCES_TXT = ROOT / "config" / "sources.txt"
STATS_JSON = ROOT / "data" / "dashboard" / "stats.json"
ACTIVE_POINTER = ROOT / "playlists" / "catalog-active.json"
PROMOTION_POINTER = ROOT / "playlists" / "catalog-promotion.json"
STREAMWORKS = ROOT / "streamworks"
PYTHON = ROOT / ".venv" / "bin" / "python"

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


def sh(cmd: str, timeout: int = 30) -> str:
    try:
        proc = subprocess.run(
            ["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return f"(comando excedeu {timeout}s)"
    return (proc.stdout + proc.stderr).strip()


def pipeline_running() -> bool:
    """Sonda o mesmo flock usado por cron/manual — determinístico, sem race
    de pgrep entre dois /trigger consecutivos."""
    try:
        with PIPELINE_LOCK.open("a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except OSError:
        # Lock inacessível (ex.: permissão): cai no comportamento antigo.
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


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def cmd_sources() -> str:
    active = quarantined = 0
    try:
        for line in SOURCES_TXT.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "|" not in line:
                continue
            if line.startswith("#"):
                quarantined += 1
            else:
                active += 1
    except OSError as exc:
        return f"❌ sources.txt ilegível: {exc}"
    return (
        f"📡 Fontes configuradas\n\n"
        f"✅ Ativas: {active}\n"
        f"🚧 Quarentena: {quarantined}\n\n"
        f"/quarantine mostra sugestões do dia (dry-run)."
    )


def cmd_catalog() -> str:
    active = _read_json(ACTIVE_POINTER)
    promotion = _read_json(PROMOTION_POINTER)
    lines = [
        "🗂️ Catálogo",
        "",
        f"Modo: {active.get('mode', '?')} ({active.get('status', '?')})",
        f"Run ativo: {active.get('run_id', '—')}",
        f"Promoção: {promotion.get('status', '—')} "
        f"(run {promotion.get('run_id', '—')})",
    ]
    if pipeline_running():
        lines.append("\n🟢 pipeline rodando — gate de cutover fica para depois.")
        return "\n".join(lines)
    gate = sh(
        f"cd {ROOT} && {PYTHON} {STREAMWORKS} cli catalog-cutover-status 2>/dev/null",
        timeout=120,
    )
    try:
        parsed = json.loads(gate)
        lines.append(
            f"Gate: ready={parsed.get('ready')} "
            f"({parsed.get('consistent_runs')}/{parsed.get('required_runs')} runs)"
        )
    except (json.JSONDecodeError, ValueError):
        lines.append("Gate: indisponível agora.")
    return "\n".join(lines)


def cmd_quarantine() -> str:
    if pipeline_running():
        return "🟢 Pipeline rodando — tente /quarantine depois que terminar."
    out = sh(
        f"cd {ROOT} && {PYTHON} {STREAMWORKS} cli quarantine-check 2>&1 | tail -c 3000"
    )
    return f"🚧 Sugestões de quarentena (dry-run):\n\n{out or 'sem saída'}"


def cmd_hosts() -> str:
    if pipeline_running():
        return "🟢 Pipeline rodando — tente /hosts depois que terminar."
    out = sh(
        f"cd {ROOT} && {PYTHON} {STREAMWORKS} cli hosts-block 2>&1 | tail -c 3000",
        timeout=120,
    )
    return (
        f"🚫 Hosts 100% mortos (dry-run):\n\n{out or 'sem saída'}\n\n"
        f"/blockhosts aplica em blocked_hosts.txt."
    )


def cmd_blockhosts() -> str:
    if pipeline_running():
        return "🟢 Pipeline rodando — tente /blockhosts depois que terminar."
    out = sh(
        f"cd {ROOT} && {PYTHON} {STREAMWORKS} cli hosts-block --apply 2>&1 "
        f"| tail -c 3000",
        timeout=120,
    )
    return f"🚫 Blocklist de hosts aplicada:\n\n{out or 'sem saída'}"


def cmd_report() -> str:
    stats = _read_json(STATS_JSON)
    metrics = (stats.get("stats") or {}).get("metrics") or {}
    if not metrics:
        return "Sem stats.json publicado ainda."
    generated = stats.get("generated_at", "—")
    return (
        f"📈 Último relatório ({generated})\n\n"
        f"Fontes: {metrics.get('sources_total', '?')}\n"
        f"Entradas normalizadas: {metrics.get('normalized_entries', '?')}\n"
        f"Validadas: {metrics.get('validated_entries', '?')}\n"
        f"QoS excellent: {metrics.get('qos_excellent', '?')}\n"
        f"Live: {metrics.get('live_streams', '?')} streams / "
        f"{metrics.get('live_channels', '?')} canais\n"
        f"Logos acessíveis: {metrics.get('logos_accessible', '?')}"
    )


HELP = (
    "🤖 StreamWorks Pipeline Bot\n\n"
    "/status — droplet + último pipeline\n"
    "/trigger — dispara o pipeline agora\n"
    "/logs [n] — últimas n linhas do log (padrão 20)\n"
    "/count — streams funcionais\n"
    "/disk — uso de disco\n"
    "/sources — fontes ativas × quarentena\n"
    "/catalog — ponteiros e gate do catálogo\n"
    "/quarantine — sugestões de quarentena (dry-run)\n"
    "/hosts — hosts 100% mortos (dry-run)\n"
    "/blockhosts — aplica blocklist de hosts\n"
    "/report — métricas do último pipeline\n"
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
    if cmd == "/sources":
        return cmd_sources()
    if cmd == "/catalog":
        return cmd_catalog()
    if cmd == "/quarantine":
        return cmd_quarantine()
    if cmd == "/hosts":
        return cmd_hosts()
    if cmd == "/blockhosts":
        return cmd_blockhosts()
    if cmd == "/report":
        return cmd_report()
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
                {"command": "sources", "description": "Fontes ativas × quarentena"},
                {"command": "catalog", "description": "Ponteiros e gate do catálogo"},
                {
                    "command": "quarantine",
                    "description": "Sugestões de quarentena (dry-run)",
                },
                {"command": "hosts", "description": "Hosts 100% mortos (dry-run)"},
                {"command": "blockhosts", "description": "Aplica blocklist de hosts"},
                {"command": "report", "description": "Métricas do último pipeline"},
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
