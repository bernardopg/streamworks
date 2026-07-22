#!/usr/bin/env python3
"""Bot Telegram interativo do pipeline StreamWorks — roda no droplet (systemd).

Comandos: /status, /trigger, /logs [n], /count, /disk, /sources, /catalog,
/quarantine, /hosts, /blockhosts, /report, /help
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
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bot_commands import CommandResult, run_command, run_locked_command

ROOT = Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks"))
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
PIPELINE_ZONE = ZoneInfo(os.environ.get("STREAMWORKS_PIPELINE_TZ", "Europe/Berlin"))
DISPLAY_ZONE = ZoneInfo(os.environ.get("STREAMWORKS_DISPLAY_TZ", "America/Sao_Paulo"))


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


def sh(cmd: str, timeout: int = 30) -> CommandResult:
    """Executa shell com ``pipefail`` e preserva o código de saída."""
    return run_command(["bash", "-o", "pipefail", "-c", cmd], timeout=timeout)


def streamworks_cli_locked(*args: str, timeout: int = 120) -> CommandResult:
    """Executa uma operação inteira sob o mesmo lock usado pelo pipeline."""
    return run_locked_command(
        PIPELINE_LOCK,
        [str(PYTHON), str(STREAMWORKS), "cli", *args],
        cwd=ROOT,
        timeout=timeout,
    )


def _command_output(result: CommandResult, limit: int = 3000) -> str:
    if result.timed_out:
        return f"comando excedeu o limite de tempo ({result.returncode})"
    return result.output[-limit:] or "sem saída"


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
    with FUNCTIONAL.open(encoding="utf-8", errors="replace") as handle:
        return sum(1 for line in handle if line.startswith("#EXTINF"))


def today_log() -> Path:
    today = datetime.now(PIPELINE_ZONE).date().isoformat()
    return ROOT / "logs" / f"pipeline-{today}.log"


def _mtime_label(path: Path) -> str:
    instant = datetime.fromtimestamp(path.stat().st_mtime, tz=PIPELINE_ZONE)
    local = instant.astimezone(DISPLAY_ZONE)
    return f"{local:%H:%M %Z} / {instant:%H:%M %Z}"


def _signed(value: object, suffix: str = "") -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{value:+.1f}{suffix}"


def _performance_line(stats: dict) -> str:
    performance = (stats.get("stats") or {}).get("performance") or {}
    status = str(performance.get("status") or "unknown")
    labels = {
        "healthy": "🟢 catálogo saudável",
        "degraded": "🟠 catálogo degradado",
        "critical": "🔴 catálogo em degradação crítica",
        "warming_up": "🔵 baseline em formação",
    }
    delta = (performance.get("vs_baseline") or {}).get("valid_delta_pct")
    return f"{labels.get(status, '⚪ saúde indisponível')} ({_signed(delta, '%')} vs mediana)"


def cmd_status() -> str:
    up = sh("uptime -p && uptime | grep -o 'load average.*'").output
    log = today_log()
    if log.exists():
        mtime = _mtime_label(log)
        tail = sh(f"tail -3 {log}").output
        log_info = f"Log de hoje (últ. atividade {mtime}):\n{tail}"
    else:
        log_info = "Sem log de pipeline hoje ainda."
    running = (
        "🟢 pipeline RODANDO agora" if pipeline_running() else "⚪ pipeline ocioso"
    )
    stats = _read_json(STATS_JSON)
    return (
        f"📊 Status do droplet\n\n{up}\n\n{running}\n"
        f"{_performance_line(stats)}\n"
        f"📺 Streams funcionais: {functional_count()}\n\n{log_info}"
    )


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
    return f"📜 {log.name} (últimas {n}):\n\n{sh(f'tail -n {n} {log}').output}"


def cmd_count() -> str:
    mtime = "—"
    if FUNCTIONAL.exists():
        mtime = time.strftime("%d/%m %H:%M", time.localtime(FUNCTIONAL.stat().st_mtime))
    return f"📺 {functional_count()} streams funcionais (playlist de {mtime})"


def cmd_disk() -> str:
    disk = sh("df -h / | tail -2").output
    largest = sh("du -sh /opt/streamworks/* 2>/dev/null | sort -rh | head -5").output
    return f"💾 Disco:\n{disk}\n\nMaiores diretórios:\n{largest}"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _active_chain_count(active: dict) -> int:
    count = 0
    cursor: object = active
    while isinstance(cursor, dict) and cursor.get("mode") == "active" and count < 100:
        if not cursor.get("run_id"):
            break
        count += 1
        cursor = cursor.get("previous_pointer")
    return count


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
    stats = _read_json(STATS_JSON)
    source_health = (stats.get("stats") or {}).get("source_health") or {}
    discovered = source_health.get("discovered", "?")
    fetch_ok = source_health.get("fetch_ok", "?")
    fetch_total = source_health.get("fetch_total", "?")
    failed = source_health.get("fetch_failed", "?")
    contributing = source_health.get("sources_with_normalized_entries", "?")
    zero_valid = source_health.get("zero_valid", "?")
    return (
        f"📡 Fontes configuradas\n\n"
        f"✅ Ativas explícitas: {active}\n"
        f"🔎 Descobertas: {discovered}\n"
        f"📥 Fetch OK: {fetch_ok}/{fetch_total}\n"
        f"❌ Fetch com falha: {failed}\n"
        f"📺 Com contribuição normalizada: {contributing}\n"
        f"⛔ Zero streams válidos (≥10): {zero_valid}\n"
        f"🚧 Quarentena: {quarantined}\n\n"
        f"/quarantine mostra sugestões do dia (dry-run)."
    )


def cmd_catalog() -> str:
    active = _read_json(ACTIVE_POINTER)
    promotion = _read_json(PROMOTION_POINTER)
    active_canaries = _active_chain_count(active)
    lines = [
        "🗂️ Catálogo",
        "",
        f"Modo: {active.get('mode', '?')} ({active.get('status', '?')})",
        f"Run ativo: {active.get('run_id', '—')}",
        f"Canários active: {active_canaries}/7 "
        f"({'pronto' if active_canaries >= 7 else 'observando'})",
        f"Promoção: {promotion.get('status', '—')} "
        f"(run {promotion.get('run_id', '—')})",
    ]
    if pipeline_running():
        lines.append("\n🟢 pipeline rodando — gate de cutover fica para depois.")
        return "\n".join(lines)
    gate = run_command(
        [str(PYTHON), str(STREAMWORKS), "cli", "catalog-cutover-status"],
        cwd=ROOT,
        timeout=120,
    )
    if not gate.ok:
        lines.append(f"Gate: indisponível (rc={gate.returncode}).")
        return "\n".join(lines)
    try:
        parsed = json.loads(gate.stdout)
        lines.append(
            f"Gate: ready={parsed.get('ready')} "
            f"({parsed.get('consistent_runs')}/{parsed.get('required_runs')} runs)"
        )
    except (json.JSONDecodeError, ValueError):
        lines.append("Gate: indisponível agora.")
    return "\n".join(lines)


def cmd_quarantine() -> str:
    result = streamworks_cli_locked("quarantine-check")
    if result.busy:
        return "🟢 Pipeline rodando — tente /quarantine depois que terminar."
    if not result.ok:
        return (
            f"❌ Falha ao consultar quarentena (rc={result.returncode}):\n\n"
            f"{_command_output(result)}"
        )
    return f"🚧 Sugestões de quarentena (dry-run):\n\n{_command_output(result)}"


def cmd_hosts() -> str:
    result = streamworks_cli_locked("hosts-block")
    if result.busy:
        return "🟢 Pipeline rodando — tente /hosts depois que terminar."
    if not result.ok:
        return (
            f"❌ Falha ao analisar hosts (rc={result.returncode}):\n\n"
            f"{_command_output(result)}"
        )
    return (
        f"🚫 Hosts 100% mortos (dry-run):\n\n{_command_output(result)}\n\n"
        f"/blockhosts aplica em blocked_hosts.txt."
    )


def cmd_blockhosts() -> str:
    result = streamworks_cli_locked("hosts-block", "--apply")
    if result.busy:
        return "🟢 Pipeline rodando — tente /blockhosts depois que terminar."
    if not result.ok:
        return (
            f"❌ Blocklist não foi alterada (rc={result.returncode}):\n\n"
            f"{_command_output(result)}"
        )
    return f"🚫 Blocklist de hosts aplicada:\n\n{_command_output(result)}"


def cmd_report() -> str:
    stats = _read_json(STATS_JSON)
    compact = stats.get("stats") or {}
    metrics = compact.get("metrics") or {}
    if not metrics:
        return "Sem stats.json publicado ainda."
    generated = stats.get("generated_at", "—")
    performance = compact.get("performance") or {}
    baseline = performance.get("baseline") or {}
    vs_baseline = performance.get("vs_baseline") or {}
    vs_previous = performance.get("vs_previous") or {}
    source_health = compact.get("source_health") or {}
    logo = performance.get("logos") or {}
    return (
        f"📈 Último relatório ({generated})\n\n"
        f"{_performance_line(stats)}\n"
        f"Score de qualidade: {performance.get('quality_score', '?')}/100\n"
        f"Funcionais: {metrics.get('validated_entries', '?')} "
        f"({_signed(vs_previous.get('valid_delta_pct'), '%')} vs anterior; "
        f"{_signed(vs_baseline.get('valid_delta_pct'), '%')} vs mediana)\n"
        f"Taxa: {performance.get('current', {}).get('success_rate', '?')}% "
        f"({_signed(vs_baseline.get('success_rate_delta_pp'), 'pp')})\n"
        f"Baseline: {baseline.get('runs', 0)} runs\n\n"
        f"Fontes: {source_health.get('fetch_ok', '?')}/"
        f"{source_health.get('fetch_total', metrics.get('sources_total', '?'))} OK; "
        f"{source_health.get('fetch_failed', '?')} falhas\n"
        f"Entradas normalizadas: {metrics.get('normalized_entries', '?')}\n"
        f"Validadas: {metrics.get('validated_entries', '?')}\n"
        f"QoS excellent: {metrics.get('qos_excellent', '?')}\n"
        f"Live: {metrics.get('live_streams', '?')} streams / "
        f"{metrics.get('live_channels', '?')} canais\n"
        f"Logos acessíveis: {logo.get('accessible', metrics.get('logos_accessible', '?'))}/"
        f"{logo.get('total', metrics.get('normalized_entries', '?'))} "
        f"({logo.get('coverage_pct', '?')}%)"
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
