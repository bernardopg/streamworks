#!/usr/bin/env python3
"""Bot Telegram interativo do pipeline StreamWorks — serviço `telegram-bot` do
backend Docker local (deploy/docker/compose.yml).

Comandos: /status, /trigger, /full, /agenda, /vodstatus, /logs [n], /count,
/disk, /enrich, /sources, /catalog, /quarantine, /hosts, /vault, /blockhosts,
/report, /help. /trigger e /full sem preset respondem com botões de preset.
Responde apenas ao TELEGRAM_CHAT_ID configurado em /opt/streamworks/.env.
Long polling via getUpdates; offset persistido em logs/bot.offset para não
reprocessar mensagens após restart.
"""

from __future__ import annotations

import collections
import fcntl
import html
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from bot_commands import CommandResult, run_command, run_locked_command
from pipeline_queue import enqueue_job
from run_state import reconcile_orphans
from telegram_outbox import drain as drain_outbox
from telegram_outbox import enqueue as enqueue_outbox
from telegram_outbox import record_message

ROOT = Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import runtime_settings  # noqa: E402
import secret_store  # noqa: E402
from iptv_presets import (  # noqa: E402
    DEFAULT_FULL_PRESET,
    DEFAULT_PIPELINE_PRESET,
    PRESET_DESCRIPTIONS,
    VALIDATION_PRESETS,
)
from iptv_number_format import fmt_decimal, fmt_int, fmt_num, fmt_pct  # noqa: E402
from iptv_vault import StreamVault  # noqa: E402
from public_url import public_text  # noqa: E402
from iptv_vod_metadata import metadata_coverage  # noqa: E402

ENV_FILE = ROOT / ".env"
OFFSET_FILE = ROOT / "logs" / "bot.offset"
PIPELINE_SCRIPT = ROOT / "tools" / "ci" / "run_pipeline_remote.sh"
MANUAL_LOG = ROOT / "logs" / "manual.log"
TELEGRAM_SENT_LOG = ROOT / "logs" / "telegram-sent.log"
# AUD-48: texto completo das mensagens aceitas (o sent.log é só resumo).
TELEGRAM_MESSAGES_LOG = ROOT / "logs" / "telegram-messages.jsonl"
PROGRESS_STATE_FILE = ROOT / "logs" / "bot-progress.json"
FUNCTIONAL = ROOT / "playlists" / "current" / "functional.m3u"
PIPELINE_LOCK = Path(
    os.environ.get("STREAMWORKS_PIPELINE_LOCK", "/run/lock/streamworks-pipeline.lock")
)
VOD_LOCK = Path(
    os.environ.get("STREAMWORKS_VOD_LOCK", "/run/lock/streamworks-vod.lock")
)
SOURCES_TXT = ROOT / "config" / "sources.txt"
STATS_JSON = ROOT / "data" / "dashboard" / "stats.json"
PIPELINE_STATUS_JSON = ROOT / "data" / "dashboard" / "pipeline-status.json"
CRON_FILE = Path(os.environ.get("STREAMWORKS_CRON_FILE", "/etc/cron.d/streamworks"))
# Na máquina de cálculo os jobs são timers do systemd do usuário, que o
# contêiner não enxerga: tools/ci/laptop_job.sh grava aqui o próximo disparo.
SCHEDULE_FILE = ROOT / "data" / "run-state" / "schedule.json"
SCHEDULE_MAX_AGE = 26 * 3600
PIPELINE_QUEUE_STATE = ROOT / "data" / "pipeline-queue" / "current.json"
VOD_ENRICH_STATE = ROOT / "data" / "run-state" / "latest-vod-enrich.json"
VOD_METADATA_DB = ROOT / "data" / "cache" / "vod_metadata.db"
ENRICH_DEFAULT_BUDGET = 3000
ENRICH_NOTIFY_MAX_AGE = 24 * 3600
ACTIVE_POINTER = ROOT / "playlists" / "catalog-active.json"
PROMOTION_POINTER = ROOT / "playlists" / "catalog-promotion.json"
STREAMWORKS = ROOT / "streamworks"
PYTHON = ROOT / ".venv" / "bin" / "python"

POLL_TIMEOUT = 50
POLL_RETRY_BASE_SECONDS = float(os.environ.get("STREAMWORKS_TELEGRAM_RETRY_BASE", "5"))
POLL_RETRY_MAX_SECONDS = float(os.environ.get("STREAMWORKS_TELEGRAM_RETRY_MAX", "300"))
POLL_RETRY_ALERT_FAILURES = int(
    os.environ.get("STREAMWORKS_TELEGRAM_RETRY_ALERT_FAILURES", "6")
)
# E6/R9: Retry-After do Telegram vence o backoff local, mas com teto para um
# valor absurdo não congelar o polling por horas.
POLL_RETRY_AFTER_MAX_SECONDS = float(
    os.environ.get("STREAMWORKS_TELEGRAM_RETRY_AFTER_MAX", "3600")
)
TELEGRAM_HEALTH_FILE = ROOT / "data" / "run-state" / "telegram-health.json"
# Canal alternativo para o alerta de indisponibilidade do próprio Telegram:
# POST JSON {"text", "source", "status"} (ntfy, Discord, Slack-compatível...).
ALERT_WEBHOOK_URL = os.environ.get("STREAMWORKS_ALERT_WEBHOOK_URL", "").strip()
PIPELINE_ZONE = ZoneInfo(os.environ.get("STREAMWORKS_PIPELINE_TZ", "America/Sao_Paulo"))
DISPLAY_ZONE = ZoneInfo(os.environ.get("STREAMWORKS_DISPLAY_TZ", "America/Sao_Paulo"))
PROGRESS_NOTIFY_SECONDS = 10 * 60
MAX_PROGRESS_LOG_BYTES = 128 * 1024
PRESETS = {
    name: (row["workers"], row["timeout"]) for name, row in VALIDATION_PRESETS.items()
}
START_RE = re.compile(r"(?:início:|started_at=)\s*([^\n|]+)")
PRESET_RE = re.compile(r"(?:preset:|preset=)\s*([^\s]+)")
VALIDATE_PROGRESS_RE = re.compile(
    r"validate:\s*(\d+)/(\d+)\s*\(([\d.]+)%\)\s*valid=(\d+)\s*invalid=(\d+)"
    r"(?:\s*\[ativos\s*(\d+)/(\d+)\])?",
    re.IGNORECASE,
)
FETCH_PROGRESS_RE = re.compile(r"fetch:\s*(\d+)/(\d+)\s*\(([\d.]+)%\)")
# Etapa após a validação; sem ela o aviso ficava preso em "2ª passagem 99%".
LOGOS_PROGRESS_RE = re.compile(r"logos:\s*(\d+)/(\d+)\s*\(([\d.]+)%\)")
PREFLIGHT_PROGRESS_RE = re.compile(
    r"preflight HTTP lote (\d+)/(\d+) processado=(\d+)/(\d+)"
)
# 2ª passagem tardia (com telemetry de 2026-09-17): linha de início carrega o
# pior caso de duração (eta_max_s), progresso é logado a cada 250 conclusões.
RETRY_START_RE = re.compile(
    r"iniciando segunda passagem tardia candidatos=(\d+) timeout=(\d+)s "
    r"workers=(\d+) eta_max_s=(\d+)"
)
RETRY_PROGRESS_RE = re.compile(
    r"segunda passagem (\d+)/(\d+) \(([\d.]+)%\) recuperados=(\d+)"
)
LAST_PROGRESS_NOTIFICATION = 0.0
LAST_PROGRESS_SIGNATURE = ""
LAST_PROGRESS_SAMPLE: tuple[float, str, int, int] | None = None
LAST_PROGRESS_RUN = ""
# Mensagem de andamento do run em curso: o bot a edita em vez de mandar uma
# nova a cada 10 min (eram ~80 mensagens por dia de daily).
LAST_PROGRESS_MESSAGE_ID = 0
LAST_PROGRESS_MESSAGE_RUN = ""
ORPHAN_CHECK_SECONDS = 5 * 60
ORPHAN_GRACE_SECONDS = 10 * 60
LAST_ORPHAN_CHECK = 0.0
LOGS_MAX_LINES = 200
LOGS_MAX_CHARS = 3500
CALLBACK_DATA_MAX_BYTES = 64


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip()
    return env


ENV = load_env()


def _bot_token() -> str:
    return secret_store.get(
        ROOT / "config", "TELEGRAM_BOT_TOKEN", ENV.get("TELEGRAM_BOT_TOKEN", "")
    )


def _daily_preset() -> str:
    name = runtime_settings.get(
        ROOT / "config",
        "STREAMWORKS_PIPELINE_PRESET",
        ENV.get("STREAMWORKS_PIPELINE_PRESET", DEFAULT_PIPELINE_PRESET),
    )
    return name if name in PRESETS else DEFAULT_PIPELINE_PRESET


CHAT_ID = int(ENV["TELEGRAM_CHAT_ID"])


def api_call(method: str, payload: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{_bot_token()}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _audit_send(status: str, kind: str, text: str) -> None:
    """Registra envios do bot na mesma trilha dos scripts, sem credenciais."""
    summary = " ".join(text.splitlines())[:3700]
    try:
        TELEGRAM_SENT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with TELEGRAM_SENT_LOG.open("a", encoding="utf-8") as log:
            log.write(
                f"{datetime.now(timezone.utc).isoformat()} | {status} {kind}: {summary}\n"
            )
        TELEGRAM_SENT_LOG.chmod(0o600)
    except OSError as exc:
        print(f"auditoria Telegram indisponível: {exc}", flush=True)


def send(
    text: str, buttons: list[list[dict]] | None = None, *, silent: bool = False
) -> int:
    """Envia e devolve o ``message_id`` (0 quando a resposta não o traz)."""
    # Sem parse_mode: logs e nomes de canais contêm caracteres que quebram Markdown
    payload: dict = {"chat_id": CHAT_ID, "text": text[:4000]}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    if silent:
        payload["disable_notification"] = True
    try:
        response = api_call("sendMessage", payload)
    except Exception:
        _audit_send("falha", "bot", text)
        raise
    _audit_send("aceito", "bot", text)
    result = response.get("result") if isinstance(response, dict) else None
    message_id = result.get("message_id") if isinstance(result, dict) else None
    message_id = message_id if isinstance(message_id, int) else 0
    record_message(
        TELEGRAM_MESSAGES_LOG, message_id=message_id or None, text=payload["text"]
    )
    return message_id


def edit(message_id: int, text: str) -> bool:
    """Troca o texto de uma mensagem do bot; False quando o Telegram recusa.

    Recusa esperada: mensagem apagada pelo usuário ou texto idêntico. Queda de
    rede sobe como exceção, para o heartbeat tentar de novo no próximo ciclo.
    """
    try:
        api_call(
            "editMessageText",
            {"chat_id": CHAT_ID, "message_id": message_id, "text": text[:4000]},
        )
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in {400, 403}:
            return False
        raise
    _audit_send("editado", "bot", text)
    record_message(
        TELEGRAM_MESSAGES_LOG, message_id=message_id, text=text[:4000], edited=True
    )
    return True


def answer_callback(callback_id: str, text: str = "") -> None:
    api_call(
        "answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:200]}
    )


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
    # A saída da quarentena traz a linha da fonte, com a URL inteira.
    return public_text(result.output)[-limit:] or "sem saída"


def _queued_job() -> dict:
    state = _read_json(PIPELINE_QUEUE_STATE)
    if state.get("status") == "running" and state.get("id"):
        run = _read_json(ROOT / "data/run-state" / f"run-{state['id']}.json")
        if run.get("status") in {"completed", "failed", "interrupted", "skipped"}:
            return {}
    return state if state.get("status") in {"pending", "running"} else {}


def _scheduled_run() -> dict:
    """Run do cron em curso no formato da fila, para ler o checkpoint dele.

    Daily e full agendados não passam pela fila; sem isso o bot só via o log, e
    merge/normalize (~70 min sem linha de progresso) apareciam como "fetch 100%"
    seguido de "Processo ativo sem novo avanço confirmado".
    """
    for name in ("latest-daily.json", "latest-full.json"):
        row = _read_json(ROOT / "data" / "run-state" / name)
        if row.get("status") == "running" and row.get("run_id"):
            return {
                "id": row["run_id"],
                "status": "running",
                "attempt": str(row.get("attempt", "0")),
            }
    return {}


def _running_pointer(log: Path) -> dict:
    """Ponteiro ``running`` do tipo de run a que o log pertence, se houver."""
    kind = (
        "vod"
        if log.name.startswith("vod-runner")
        else "full"
        if log.name.startswith("full-validation")
        else "daily"
    )
    row = _read_json(ROOT / "data" / "run-state" / f"latest-{kind}.json")
    return row if row.get("status") == "running" and row.get("run_id") else {}


def _terminal_run_observed() -> bool:
    """Retorna terminalidade estruturada para cessar heartbeat imediatamente."""
    queue = _read_json(PIPELINE_QUEUE_STATE)
    if queue.get("status") == "running" and queue.get("id"):
        run = _read_json(ROOT / "data/run-state" / f"run-{queue['id']}.json")
        if run.get("status") in {"completed", "failed", "interrupted", "skipped"}:
            return True
    if queue.get("status") in {"pending", "running"}:
        return False
    pointers = [
        _read_json(ROOT / "data" / "run-state" / "latest-daily.json"),
        _read_json(ROOT / "data" / "run-state" / "latest-full.json"),
        _read_json(ROOT / "data" / "run-state" / "latest-vod.json"),
    ]
    # Qualquer ponteiro ainda "running" vence: o daily, a full e o VOD têm
    # ponteiros próprios, e fechar um run antigo (reconcile de órfão ou
    # ``run_state finish`` manual) grava ``updated_at`` mais novo que o da full
    # em curso. Escolher só o mais recente por ``updated_at`` silenciava o
    # heartbeat de uma full viva (2026-09-29, run a4d99766). Órfão "running"
    # com lock livre não prende o heartbeat: ``pipeline_running`` já barra.
    if any(row.get("status") == "running" for row in pointers):
        return False
    latest = max(
        (row for row in pointers if row),
        key=lambda row: str(row.get("updated_at") or row.get("started_at") or ""),
        default={},
    )
    return queue.get("status") in {"completed", "failed", "skipped"} or latest.get(
        "status"
    ) in {"completed", "failed", "skipped", "interrupted"}


def _lock_busy(path: Path) -> bool | None:
    """True quando o flock está ocupado; None quando o lock não pôde ser lido."""
    try:
        with path.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return None


def pipeline_running() -> bool:
    """Sonda a fila durável e os locks independentes de linear e VOD."""
    if _queued_job():
        return True
    linear_busy = _lock_busy(PIPELINE_LOCK)
    vod_busy = _lock_busy(VOD_LOCK)
    if linear_busy is True or vod_busy is True:
        return True
    if linear_busy is None:
        # Lock inacessível (ex.: permissão): cai no comportamento antigo.
        linear_busy = (
            subprocess.run(
                ["pgrep", "-f", "run_pipeline_remote.sh"], capture_output=True
            ).returncode
            == 0
        )
    if vod_busy is None:
        vod_busy = (
            subprocess.run(
                ["pgrep", "-f", "run_vod_remote.sh"], capture_output=True
            ).returncode
            == 0
        )
    return bool(linear_busy or vod_busy)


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
    # Com os dois fusos iguais (padrão no Docker local) a hora dupla só confunde.
    if local.utcoffset() == instant.utcoffset():
        return f"{local:%d/%m %H:%M}"
    return f"{local:%H:%M %Z} / {instant:%H:%M %Z}"


def _signed(value: object, suffix: str = "") -> str:
    # AUD-47: vírgula decimal pt-BR ("+2,5%"), como o resto da mensagem.
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "—"
    return f"{fmt_decimal(value, signed=True)}{suffix}"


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
    line = f"{labels.get(status, '⚪ saúde indisponível')} ({_signed(delta, '%')} vs mediana)"
    # "degradado (+15.5% vs mediana)" parecia contraditório: o status também
    # vem de falha de fetch ou de taxa, que a variação de válidos não mostra.
    alerts = [
        alert
        for alert in performance.get("alerts") or []
        if isinstance(alert, dict) and alert.get("message")
    ]
    # AUD-44: ``info`` (ex.: fontes mudaram, baseline nova em formação) é
    # contexto, não motivo de degradação; sai numa linha própria.
    causes = [str(a["message"]) for a in alerts if a.get("level") != "info"]
    context = [str(a["message"]) for a in alerts if a.get("level") == "info"]
    if status in {"degraded", "critical"} and causes:
        line += f"\nMotivo: {'; '.join(causes[:3])}"
    if context:
        line += f"\nContexto: {'; '.join(context[:2])}"
    return line


def _latest_run_log() -> Path | None:
    candidates = list((ROOT / "logs").glob("pipeline-????-??-??.log"))
    candidates.extend((ROOT / "logs").glob("full-validation-runner-*.log"))
    candidates.extend((ROOT / "logs").glob("vod-runner-*.log"))
    return (
        max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None
    )


def _active_run_log(queued: dict) -> Path | None:
    """Fila ativa nunca herda log de outro run/attempt ou fora de logs/."""
    state = _read_json(ROOT / "data/run-state" / f"run-{queued['id']}.json")
    if (
        state.get("run_id") != queued["id"]
        or state.get("status") != "running"
        or str(state.get("attempt", 0)) != str(queued.get("attempt", 0))
        or not isinstance(state.get("log"), str)
    ):
        return None
    try:
        path = Path(state["log"])
        if not path.is_absolute():
            path = ROOT / path
        path = path.resolve()
        path.relative_to((ROOT / "logs").resolve())
        return path if path.is_file() else None
    except (OSError, ValueError, RuntimeError):
        return None


def _read_progress_log(path: Path) -> str:
    """Polling lê só a cauda limitada, não milhões de linhas do full."""
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - MAX_PROGRESS_LOG_BYTES))
            data = stream.read(MAX_PROGRESS_LOG_BYTES)
        if size > MAX_PROGRESS_LOG_BYTES:
            data = data.partition(b"\n")[2]
        return data.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _started_at(text: str) -> datetime | None:
    matches = list(START_RE.finditer(text))
    match = matches[-1] if matches else None
    if not match:
        return None
    raw = match.group(1).strip().replace(" -03", " -03:00")
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return value.replace(tzinfo=value.tzinfo or PIPELINE_ZONE)


def _duration_label(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    return f"{minutes // 60}h{minutes % 60:02d}m"


def _local_phase_progress(queued: dict, log_text: str = "") -> tuple[str, str] | None:
    """Checkpoint do run ativo; atividade nunca vira progresso ou ETA fictícios."""
    if queued.get("status") != "running" or not queued.get("id"):
        return None
    state = _read_json(ROOT / "data/run-progress" / f"{queued['id']}.json")
    if (
        state.get("run_id") != queued["id"]
        or state.get("status") != "running"
        or str(state.get("attempt", "0")) != str(queued.get("attempt", "0"))
    ):
        return None
    try:
        heartbeat_age = (
            time.time() - datetime.fromisoformat(state["heartbeat_at"]).timestamp()
        )
    except (KeyError, TypeError, ValueError):
        return None
    if heartbeat_age < 0 or heartbeat_age > 120:
        return None
    stage = state.get("stage")
    if not isinstance(stage, str):
        return None
    labels = {
        "validate": "validação",
        "validate.fingerprint": "identidade da entrada/coorte",
        "validate.preflight.batch": "lote HTTP (inclui fila e retries)",
        "validate.preflight.cooldown": "cooldown do preflight",
        "validate.probes": "probes ativos",
        "validate.retests": "segunda passagem",
        "validate.slow_lane": "slow-lane",
        "merge": "merge",
        "merge.sort": "ordenação do merge",
        "merge.catalog_identity": "identidade do catálogo",
        "merge.catalog_persist": "persistência do merge no catálogo",
        "normalize": "normalização",
        "normalize.sort": "ordenação da normalização",
        "normalize.catalog_persist": "persistência da normalização no catálogo",
        "playlist.serialize": "serialização da playlist",
        "catalog.rendered_structure": "persistência da estrutura serializada",
    }
    # Somente nomes definidos no código são apresentados; o JSON é dado externo.
    if stage not in labels:
        return None
    lines = [
        f"Etapa atual: {labels[stage]}",
        f"Atividade do processo confirmada há {max(0, int(heartbeat_age))}s",
    ]
    completed, total = state.get("completed"), state.get("total")
    batch_stage = stage in {"validate.preflight.batch", "validate.preflight.cooldown"}
    if batch_stage:
        batches = list(PREFLIGHT_PROGRESS_RE.finditer(log_text))
        if batches:
            batch, count, processed, population = map(int, batches[-1].groups())
            if 0 < batch <= count and 0 <= processed <= population and population > 0:
                if stage == "validate.preflight.batch" and batch < count:
                    lines.append(
                        f"Próximo lote esperado: lote {batch + 1}/{count} (inferido)"
                    )
                if stage == "validate.preflight.batch" and batch == count:
                    lines.append(
                        "Transição/reprocessamento de rodada; numeração atual ainda não confirmada."
                    )
                lines.append(f"Lotes concluídos no último registro: {batch}/{count}")
                lines.append(
                    f"Acumulado processado no preflight: {fmt_int(processed)}/{fmt_int(population)} entradas"
                )
                lines.append(
                    "Skips/reenfileiradas não são aprovações; os resultados do lote atual chegam ao seu término."
                )
    if stage == "validate.preflight.cooldown":
        lines.append(
            "Espera deliberada; processo ativo sem avanço confirmado nesta subetapa."
        )
    elif type(completed) is int and completed > 0:
        denominator = f"/{fmt_int(total)}" if type(total) is int and total > 0 else ""
        prefix = (
            "Resultados retornados neste lote" if batch_stage else "Avanço confirmado"
        )
        lines.append(f"{prefix}: {fmt_int(completed)}{denominator} itens")
    elif batch_stage:
        if type(completed) is not int or completed < 0:
            lines.append(
                "Aguardando primeiro checkpoint de resultados deste lote; sem avanço confirmado."
            )
        else:
            denominator = (
                f"/{fmt_int(total)}" if type(total) is int and total > 0 else ""
            )
            lines.append(
                f"Resultados deste lote: 0{denominator}; nenhum resultado concluído confirmado neste checkpoint."
            )
    elif type(completed) is int and completed == 0:
        lines.append("Contador inicializado em zero; sem avanço funcional confirmado.")
    else:
        lines.append("Processo ativo sem avanço confirmado; subetapa sem contadores.")
    if type(completed) is int and completed > 0 and state.get("last_progress_at"):
        try:
            age = max(
                0,
                time.time()
                - datetime.fromisoformat(state["last_progress_at"]).timestamp(),
            )
            lines.append(f"Último avanço funcional há {int(age)}s")
        except (TypeError, ValueError):
            pass
    return "\n".join(lines), f"local:{state.get('phase_id')}:{completed}"


def _run_progress() -> tuple[str, str]:
    queued = _queued_job()
    if queued.get("kind") == "vod-enrich":
        # O enrich não escreve no log do pipeline; o progresso vem do estado dele.
        state = _read_json(VOD_ENRICH_STATE)
        step = state.get("last_log") or "iniciando…"
        if queued.get("status") == "pending":
            step = "aguardando o runner"
        return (
            f"🖼️ vod-enrich em execução\nOrçamento: {_budget_label(queued.get('budget'))}"
            f" · {queued.get('media', 'all')}\nEtapa: {step}",
            f"vod-enrich:{queued.get('id', 'unknown')}:{step}",
        )
    if queued.get("status") == "pending":
        kind = "full-validation" if queued.get("kind") == "full" else "pipeline diário"
        preset = queued.get("preset", "detectando…")
        return (
            f"🕒 {kind} aguardando o runner\nPreset: {preset}",
            f"queued:{queued.get('id', 'unknown')}",
        )
    queue_is_running = queued.get("status") == "running" and bool(queued.get("id"))
    label = {"full": "full-validation", "daily": "pipeline diário"}.get(
        queued.get("kind"), "pipeline"
    )
    log = _active_run_log(queued) if queue_is_running else _latest_run_log()
    if log is None:
        lines = (
            [f"🔄 {label} em execução", f"Run: {queued['id']}"]
            if queue_is_running
            else []
        )
        if queued.get("preset"):
            lines.append(f"Preset: {queued['preset']}")
        if queue_is_running and queued.get("started_at"):
            try:
                started = datetime.fromisoformat(
                    queued["started_at"].replace("Z", "+00:00")
                )
                elapsed = max(0, (datetime.now(timezone.utc) - started).total_seconds())
                lines.append(f"Tempo total: {_duration_label(elapsed)}")
            except (ValueError, TypeError):
                pass
        local_phase = _local_phase_progress(queued)
        if local_phase is not None:
            message, signature = local_phase
            return "\n".join([*lines, message]), signature
        return "\n".join(
            [*lines, "Sem log correlacionado ainda; aguardando inicialização."]
        ), f"waiting:{queued.get('id', 'unknown')}"
    if queued.get("started_at"):
        try:
            if (
                log.stat().st_mtime
                < datetime.fromisoformat(queued["started_at"]).timestamp()
            ):
                return (
                    "Runner iniciado; aguardando o log desta execução.",
                    f"waiting:{queued['id']}",
                )
        except (OSError, ValueError, TypeError):
            pass
    text = _read_progress_log(log)
    presets = PRESET_RE.findall(text)
    starts = list(START_RE.finditer(text))
    if starts and not queue_is_running:
        text = text[starts[-1].start() :]
    # Reset ETA/dedup pelo run_id quando a fila está disponível. Um cron que
    # encontra o lock pode anexar outro "início" ao mesmo daily log; esse marker
    # não pertence ao run ativo e não deve zerar tempo/ETA.
    global LAST_PROGRESS_RUN, LAST_PROGRESS_SAMPLE, LAST_PROGRESS_SIGNATURE
    identity = (
        f"queue:{queued['id']}"
        if queue_is_running
        else f"{log.name}:{starts[-1].group(1) if starts else ''}"
    )
    if identity != LAST_PROGRESS_RUN:
        LAST_PROGRESS_RUN = identity
        LAST_PROGRESS_SAMPLE = None
        LAST_PROGRESS_SIGNATURE = ""
    if not queue_is_running:
        label = (
            "pipeline VOD"
            if log.name.startswith("vod-runner")
            else "full-validation"
            if log.name.startswith("full-validation")
            else "pipeline diário"
        )
    lines = [f"🔄 {label} em execução"]
    if queued.get("id"):
        lines.append(f"Run: {queued['id']}")
    # Run agendado: o cabeçalho do log (preset e início) sai da cauda lida
    # depois de ~1h30 de validação, e a mensagem passava a dizer "Preset:
    # detectando…" sem o tempo total. O ponteiro do run tem os dois.
    pointer = {} if queue_is_running else _running_pointer(log)
    preset = queued.get("preset") if queue_is_running else pointer.get("preset")
    lines.append(f"Preset: {preset or (presets[-1] if presets else 'detectando…')}")
    started = None
    started_raw = queued.get("started_at") if queue_is_running else None
    for candidate in (started_raw, pointer.get("started_at")):
        if started is None and candidate:
            try:
                started = datetime.fromisoformat(str(candidate))
            except (TypeError, ValueError):
                pass
    started = started or _started_at(text)
    if started:
        elapsed = (datetime.now(started.tzinfo) - started).total_seconds()
        lines.append(f"Tempo total: {_duration_label(elapsed)}")

    # Seleciona o último evento cronologicamente no log, não o último padrão da
    # lista. Assim um preflight já concluído nunca encobre a validação atual.
    local_phase = _local_phase_progress(queued, text)
    if local_phase is None and not queue_is_running:
        # Só fora da validação: lá o log traz válidos/inválidos e alimenta o ETA.
        scheduled = _scheduled_run()
        checkpoint = (
            _read_json(ROOT / "data/run-progress" / f"{scheduled['id']}.json")
            if scheduled
            else {}
        )
        if scheduled and not str(checkpoint.get("stage", "")).startswith("validate"):
            local_phase = _local_phase_progress(scheduled, text)
    if local_phase is not None:
        message, signature = local_phase
        return "\n".join([*lines, message]), signature

    events: list[tuple[int, str, tuple[str, ...]]] = []
    events.extend(
        (match.start(), "validação", match.groups())
        for match in VALIDATE_PROGRESS_RE.finditer(text)
    )
    events.extend(
        (match.start(), "fetch", match.groups())
        for match in FETCH_PROGRESS_RE.finditer(text)
    )
    events.extend(
        (match.start(), "preflight HTTP", match.groups())
        for match in PREFLIGHT_PROGRESS_RE.finditer(text)
    )
    events.extend(
        (match.start(), "2ª passagem", match.groups())
        for match in RETRY_PROGRESS_RE.finditer(text)
    )
    events.extend(
        (match.start(), "logos", match.groups())
        for match in LOGOS_PROGRESS_RE.finditer(text)
    )
    if not events:
        lines.append(
            "Progresso numérico ainda indisponível; use /logs 30 para o detalhe."
        )
        return "\n".join(lines), f"{log.name}:{log.stat().st_mtime_ns}"

    _, stage, values = max(events, key=lambda event: event[0])
    if stage == "validação":
        completed, total, pct, valid, invalid, active_done, active_total = values
        if active_done and active_total:
            # O total do validate conta cofre e reprovados no preflight como já
            # processados (63% com o probe em 33%); o probe é o que falta de fato.
            remaining = max(0, int(active_total) - int(active_done))
            active_pct = 100 * int(active_done) / max(1, int(active_total))
            lines.append(
                f"Etapa atual: probe ativo — {fmt_int(active_done)}/{fmt_int(active_total)} "
                f"({fmt_pct(active_pct)}) · faltam {fmt_int(remaining)}"
            )
            lines.append(
                f"Pool: {fmt_int(completed)}/{fmt_int(total)} decididos (inclui cofre e preflight)"
            )
        else:
            lines.append(
                f"Etapa atual: validação — {fmt_int(completed)}/{fmt_int(total)} ({fmt_pct(pct)})"
            )
        lines.append(
            f"Resultados: ✅ {fmt_int(valid)} válidos · ❌ {fmt_int(invalid)} inválidos"
        )
        signature = (
            f"validate:{completed}:{valid}:{invalid}:{active_done}:{active_total}"
        )
    elif stage == "preflight HTTP":
        batch, batches, completed, total = values
        lines.append(
            f"Etapa atual: preflight HTTP — lote {batch}/{batches}, "
            f"{fmt_int(completed)}/{fmt_int(total)} "
            f"({fmt_pct(100 * int(completed) / max(1, int(total)))})"
        )
        signature = f"preflight:{batch}:{completed}:{total}"
    elif stage == "2ª passagem":
        completed, total, pct, recovered = values
        lines.append(
            f"Etapa atual: 2ª passagem tardia — {fmt_int(completed)}/{fmt_int(total)} "
            f"({fmt_pct(pct)})"
        )
        lines.append(f"Recuperados até agora: ✅ {fmt_int(recovered)}")
        eta_max = RETRY_START_RE.search(text)
        # O pior caso só informa no começo; depois a taxa medida é melhor.
        if eta_max and int(completed) * 10 < int(total):
            lines.append(
                f"ETA máx desta etapa: ~{_duration_label(int(eta_max.group(4)))}"
            )
        signature = f"retry:{completed}:{total}:{recovered}"
    else:
        completed, total, pct = values
        lines.append(
            f"Etapa atual: {stage} — {fmt_int(completed)}/{fmt_int(total)} ({fmt_pct(pct)})"
        )
        signature = f"{stage}:{completed}:{total}"

    activity_age = max(0, time.time() - log.stat().st_mtime)
    lines.append(f"Última atividade no log: há {_duration_label(activity_age)}")
    if activity_age >= 15 * 60:
        lines.append(
            "⚠️ Sem novo registro há 15+ min; o bot seguirá monitorando antes de sinalizar falha."
        )
    return "\n".join(lines), signature


def _latest_vod_log() -> Path | None:
    candidates = list((ROOT / "logs").glob("vod-runner-*.log"))
    return (
        max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None
    )


RUN_STATUS_LABELS = {
    "completed": "concluído",
    "failed": "falhou",
    "interrupted": "interrompido",
    "skipped": "pulado",
    "running": "em execução",
}


def _run_status_label(state: dict, *, alive: bool) -> str:
    status = str(state.get("status") or "desconhecido")
    if status == "running" and not alive:
        # Processo morto sem trap (queda de energia, disco removido): o estado
        # fica "running" até o reconcile.
        return "interrompido (sem estado final)"
    return RUN_STATUS_LABELS.get(status, status)


def cmd_vodstatus() -> str:
    state = _read_json(ROOT / "data" / "run-state" / "latest-vod.json")
    pointer = _read_json(ROOT / "playlists" / "vod-current.json")
    log = _latest_vod_log()
    running = _lock_busy(VOD_LOCK) is True
    lines = ["🎬 Pipeline VOD"]
    if running:
        lines.append("🔄 Validação em execução")
    elif state:
        lines.append(f"Último status: {_run_status_label(state, alive=False)}")
    else:
        lines.append("Nenhuma execução VOD registrada ainda.")
    if state:
        if state.get("run_id"):
            lines.append(f"Run: {state['run_id']}")
        if state.get("started_at"):
            lines.append(f"Início: {state['started_at']}")
        if state.get("duration"):
            lines.append(f"Duração: {state['duration']}")
    counts = pointer.get("counts") if isinstance(pointer, dict) else None
    if isinstance(counts, dict):
        lines.append(
            "Catálogo ativo: "
            f"{fmt_int(counts.get('movies', 0))} filmes · "
            f"{fmt_int(counts.get('series', 0))} séries · "
            f"{fmt_int(counts.get('recordings', 0))} programas · "
            f"{fmt_int(counts.get('episodes', 0))} episódios"
        )
    elif pointer.get("run_id"):
        lines.append(f"Snapshot ativo: {pointer['run_id']}")
    if log:
        lines.append(f"Log: {log.name} (atividade {_mtime_label(log)})")
    lines.extend(_enrich_lines())
    if running:
        lines.append("Atualizações automáticas continuam a cada 10 minutos.")
    return "\n".join(lines)


def _budget_label(budget: object) -> str:
    return "todos" if budget in (0, "0") else f"{fmt_int(budget or 0)} títulos"


def _enrich_summary(summary: dict) -> str:
    return (
        f"{fmt_int(summary.get('found', 0))} encontrados · "
        f"{fmt_int(summary.get('miss', 0))} sem correspondência · "
        f"{fmt_int(summary.get('skipped', 0))} em cache · "
        f"{fmt_int(summary.get('errors', 0))} erros"
    )


def _catalog_lines(state: dict) -> list[str]:
    """Títulos do catálogo com e sem ficha, contados no fim do último enrich.

    O que o enrich consultou num run não é o total: sem esta linha, 462
    consultas sem resposta pareciam ser todas as pendências do catálogo.
    """
    labels = {"movie": "Filmes", "series": "Séries"}
    catalog = state.get("catalog") or {}
    lines = []
    for kind, label in labels.items():
        row = catalog.get(kind)
        if not row:
            continue
        aside = row.get("aside", 0)
        # Adulto, minissérie vertical, karaokê e cinejornal não estão no TMDB.
        detail = f" · {fmt_int(aside)} fora do TMDB" if aside else ""
        lines.append(
            f"🖼️ {label}: {fmt_int(row.get('found', 0))} com ficha · "
            f"{fmt_int(row.get('missing', 0))} sem ficha{detail}"
        )
    return lines


def _enrich_lines() -> list[str]:
    """Cobertura das fichas TMDB e o último vod-enrich, para /vodstatus."""
    coverage = metadata_coverage(VOD_METADATA_DB)
    lines = _catalog_lines(_read_json(VOD_ENRICH_STATE))
    pending = sum(row["omdb_pending"] for row in coverage.values())
    if pending:
        lines.append(f"Notas IMDb pendentes (cota OMDb): {fmt_int(pending)}")
    state = _read_json(VOD_ENRICH_STATE)
    if state.get("status") == "running":
        lines.append(f"🔄 vod-enrich: {state.get('last_log') or 'iniciando…'}")
    elif state.get("status") == "completed":
        lines.append(f"Último enrich: {_enrich_summary(state.get('summary') or {})}")
    elif state.get("status") == "failed":
        lines.append(f"❌ Último enrich falhou: {state.get('error', '?')}")
    return lines


def cmd_enrich(arg: str = "") -> str:
    budget, media = ENRICH_DEFAULT_BUDGET, "all"
    for field in arg.lower().split():
        if field in {"all", "todos"}:
            budget = 0
        elif field in {"movie", "series"}:
            media = field
        elif field.isdigit():
            budget = int(field)
        else:
            return "⚠️ Uso: /enrich [n|all] [movie|series]"
    if not secret_store.get(
        ROOT / "config", "TMDB_API_TOKEN", ENV.get("TMDB_API_TOKEN", "")
    ):
        return "⚠️ TMDB_API_TOKEN ausente no .env; o vod-enrich não tem como rodar."
    if pipeline_running():
        return f"⚠️ Já existe uma execução ativa.\n\n{_run_progress()[0]}"
    request = enqueue_job(
        ROOT, "vod-enrich", "", options={"budget": budget, "media": media}
    )
    if request.get("status") == "busy":
        return "⚠️ Já existe uma solicitação de pipeline pendente ou em execução."
    return (
        f"🖼️ vod-enrich enfileirado\nOrçamento: {_budget_label(budget)} · {media}\n"
        "Aviso aqui quando terminar; progresso em /vodstatus."
    )


def maybe_notify_enrich() -> None:
    """Avisa o fim de qualquer vod-enrich (bot, CLI ou pós-VOD) uma única vez.

    A outbox deduplica por ``event_key``; a janela de 24 h evita reenviar um
    resultado antigo depois que o ledger de entregas for podado.
    """
    state = _read_json(VOD_ENRICH_STATE)
    finished = str(state.get("finished_at") or "")
    if state.get("status") not in {"completed", "failed"} or not finished:
        return
    try:
        age = time.time() - datetime.fromisoformat(finished).timestamp()
    except ValueError:
        return
    if age > ENRICH_NOTIFY_MAX_AGE:
        return
    if state["status"] == "failed":
        text = (
            "❌ <b>vod-enrich falhou</b>\n\n"
            f"{html.escape(str(state.get('error', 'erro desconhecido')))}"
        )
    else:
        text = (
            "✅ <b>Fichas do Cinema atualizadas</b>\n\n"
            f"{_enrich_summary(state.get('summary') or {})}"
        )
        if catalog := _catalog_lines(state):
            text += "\n\nNo catálogo inteiro:\n" + "\n".join(catalog)
        if state.get("omdb_exhausted"):
            text += (
                "\n⚠️ Cota diária do OMDb esgotada: as notas IMDb completam "
                "no próximo enrich."
            )
    enqueue_outbox(ROOT, text=text, event_key=f"vod-enrich:{finished}")


STATUS_BUTTONS = [
    [
        {"text": "🔄 Atualizar", "callback_data": "cmd:status"},
        {"text": "📜 Log", "callback_data": "cmd:logs"},
        {"text": "📈 Relatório", "callback_data": "cmd:report"},
    ],
    [
        {"text": "🚀 Pipeline", "callback_data": "cmd:trigger"},
        {"text": "🧪 Full", "callback_data": "cmd:full"},
        {"text": "🗓️ Agenda", "callback_data": "cmd:agenda"},
    ],
]


def cmd_status() -> str:
    up = sh("uptime -p && uptime | grep -o 'load average.*'").output
    stats = _read_json(STATS_JSON)
    status = _read_json(PIPELINE_STATUS_JSON)
    if pipeline_running():
        run_info, _ = _run_progress()
    else:
        raw_last = status.get("last_pipeline")
        last: dict = raw_last if isinstance(raw_last, dict) else {}
        log = _latest_run_log()
        log_info = (
            f"\nÚltimo log: {log.name} (atividade {_mtime_label(log)})" if log else ""
        )
        upcoming = next_scheduled_runs(limit=1)
        next_info = f"\nPróximo agendado: {upcoming[0]}" if upcoming else ""
        run_info = (
            "⚪ Nenhuma execução ativa\n"
            f"Último pipeline: {last.get('status', 'indisponível')} "
            f"({last.get('duration', '—')}){log_info}{next_info}"
        )
    return (
        f"📊 StreamWorks — status\n\n{run_info}\n\n"
        f"📺 Streams funcionais: {fmt_int(functional_count())}\n{_performance_line(stats)}\n"
        f"💽 Host: {up.strip() or 'indisponível'}"
    )


JOB_LABELS = {
    "daily": "🚀 pipeline diário",
    "full": "🧪 full-validation",
    "vod": "🎬 pipeline VOD",
    "guide": "📺 guia de programação",
    "watchdog": "🩺 watchdog",
    "source-health": "📡 saúde das fontes",
    "host-block": "🚫 bloqueio de hosts",
    "retention": "🧹 retenção",
    "backup": "💾 backup",
}
CRON_LABELS = {
    "run_pipeline_remote.sh": "🚀 pipeline diário",
    "run_full_validation_remote.sh": "🧪 full-validation",
    "watchdog.sh": "🩺 watchdog",
    "source_health_remote.sh": "📡 saúde das fontes",
    "host_block_remote.sh": "🚫 bloqueio de hosts",
    "retention_remote.sh": "🧹 retenção",
    "backup_state.sh": "💾 backup",
}
WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def _cron_field(field: str, value: int) -> bool:
    # ponytail: só "*" e listas numéricas; é o que streamworks.cron usa.
    return field == "*" or str(value) in field.split(",")


def _scheduled_jobs() -> list[tuple[str, str, str, str]]:
    """(minuto, hora, dia-da-semana, rótulo) dos jobs relevantes do cron."""
    try:
        lines = CRON_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    jobs = []
    for line in lines:
        fields = line.split()
        if len(fields) < 7 or line.lstrip().startswith("#"):
            continue
        label = next((text for key, text in CRON_LABELS.items() if key in line), "")
        if label:
            jobs.append((fields[0], fields[1], fields[4], label))
    return jobs


def _timer_runs(now: datetime) -> list[str] | None:
    """Próximo disparo de cada timer do systemd; None sem snapshot recente."""
    snapshot = _read_json(SCHEDULE_FILE)
    try:
        generated = datetime.fromisoformat(str(snapshot["generated_at"]))
        if (now - generated).total_seconds() > SCHEDULE_MAX_AGE:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    rows: list[tuple[datetime, str]] = []
    for job in snapshot.get("jobs") or []:
        if not isinstance(job, dict):
            continue
        label = JOB_LABELS.get(str(job.get("job")))
        try:
            when = datetime.fromisoformat(str(job.get("next")))
        except ValueError:
            continue
        if label and when.tzinfo is not None and when > now:
            rows.append((when.astimezone(PIPELINE_ZONE), label))
    return [
        f"{WEEKDAYS[when.weekday()]} {when:%d/%m %H:%M} — {label}"
        for when, label in sorted(rows)
    ]


def next_scheduled_runs(limit: int = 5, now: datetime | None = None) -> list[str]:
    """Próximas execuções: timers do systemd quando há snapshot, senão o cron."""
    current = now or datetime.now(PIPELINE_ZONE)
    timers = _timer_runs(current)
    if timers is not None:
        return timers[:limit]
    jobs = _scheduled_jobs()
    cursor = current.replace(second=0, microsecond=0)
    found: list[str] = []
    for _ in range(8 * 24 * 60):
        cursor += timedelta(minutes=1)
        cron_dow = (cursor.weekday() + 1) % 7  # cron: 0 = domingo
        for minute, hour, dow, label in jobs:
            if (
                _cron_field(minute, cursor.minute)
                and _cron_field(hour, cursor.hour)
                and _cron_field(dow, cron_dow)
            ):
                found.append(
                    f"{WEEKDAYS[cursor.weekday()]} {cursor:%d/%m %H:%M} — {label}"
                )
        if len(found) >= limit:
            break
    return found[:limit]


def cmd_agenda() -> str:
    upcoming = next_scheduled_runs(limit=8)
    if not upcoming:
        return (
            "🗓️ Agenda indisponível: sem snapshot dos timers "
            f"({SCHEDULE_FILE.name}) e sem {CRON_FILE}."
        )
    source = (
        "timers do systemd, próximo disparo de cada job"
        if _timer_runs(datetime.now(PIPELINE_ZONE)) is not None
        else "cron do contêiner"
    )
    return (
        f"🗓️ Próximas execuções ({PIPELINE_ZONE.key})\n\n"
        + "\n".join(f"• {row}" for row in upcoming)
        + f"\n\nFonte: {source}.\nDisparo manual: /trigger ou /full."
    )


def _preset_or_error(arg: str, default: str) -> tuple[str, str | None]:
    preset = arg.strip().lower() or default
    if preset not in PRESETS:
        return "", f"⚠️ Preset inválido: {preset}. Use /presets para ver as opções."
    return preset, None


def _workers_label(preset: str, kind: str) -> str:
    """Workers efetivos: a full com VPN usa IPTV_PRESET_WORKERS_VPN no runner."""
    workers, timeout = PRESETS[preset]
    workers = (
        runtime_settings.get(
            ROOT / "config", "IPTV_PRESET_WORKERS", ENV.get("IPTV_PRESET_WORKERS", "")
        )
        or workers
    )
    label = f"{workers} workers, {timeout}s"
    vpn_workers = (
        runtime_settings.get(
            ROOT / "config",
            "IPTV_PRESET_WORKERS_VPN",
            ENV.get("IPTV_PRESET_WORKERS_VPN", ""),
        )
    ).strip()
    if kind == "full" and vpn_workers.isdigit():
        label += f"; {vpn_workers} workers com VPN"
    return label


def preset_menu(kind: str) -> tuple[str, list]:
    """Teclado de presets para /trigger e /full sem argumento."""
    default = DEFAULT_FULL_PRESET if kind == "full" else _daily_preset()
    names = [default, *(name for name in PRESETS if name != default)]
    buttons = [
        {
            "text": f"{'⭐ ' if name == default else ''}{name}",
            "callback_data": f"run:{kind}:{name}",
        }
        for name in names
    ]
    rows = [buttons[:1], *[buttons[i : i + 2] for i in range(1, len(buttons), 2)]]
    if kind == "full":
        title = "🧪 Full-validation — escolha o preset"
        detail = "Revalida o pool inteiro, sem cache, e publica de forma atômica."
        usage = "Texto: /full <preset> [force] (force ignora o cooldown de 6h)."
    else:
        title = "🚀 Pipeline diário — escolha o preset"
        detail = "Fetch, validação com cache e publicação; o mesmo run agendado."
        usage = "Texto: /trigger <preset>."
    text = (
        f"{title}\n\n{detail}\n"
        f"⭐ {default} ({_workers_label(default, kind)}): "
        f"{PRESET_DESCRIPTIONS.get(default, '')}\n\n{usage}\n/presets explica cada um."
    )
    return text, rows


def cmd_trigger(arg: str = "") -> str:
    preset, error = _preset_or_error(arg, _daily_preset())
    if error:
        return error
    if pipeline_running():
        return f"⚠️ Já existe uma execução ativa.\n\n{_run_progress()[0]}"
    request = enqueue_job(ROOT, "daily", preset)
    if request.get("status") == "busy":
        return "⚠️ Já existe uma solicitação de pipeline pendente ou em execução."
    return (
        f"🚀 Pipeline diário enfileirado\nPreset: {preset} ({_workers_label(preset, 'daily')})\n"
        "Progresso aqui a cada 10 min; /status a qualquer momento."
    )


def cmd_full(arg: str = "") -> str:
    fields = arg.strip().lower().split()
    force = len(fields) == 2 and fields[1] in {"force", "--force"}
    preset_arg = fields[0] if fields else ""
    preset, error = _preset_or_error(preset_arg, DEFAULT_FULL_PRESET)
    if error:
        return error
    if len(fields) > 1 and not force:
        return "⚠️ Opção inválida. Use /full <preset> [force]."
    if pipeline_running():
        return f"⚠️ Já existe uma execução ativa.\n\n{_run_progress()[0]}"
    request = enqueue_job(ROOT, "full", preset, force=force)
    if request.get("status") == "busy":
        return "⚠️ Já existe uma solicitação de pipeline pendente ou em execução."
    override = "\n⚠️ Cooldown de 6h ignorado (force)." if force else ""
    return (
        f"🧪 Full-validation enfileirada\nPreset: {preset} ({_workers_label(preset, 'full')})\n"
        "Revalida o pool inteiro sem cache e publica de forma atômica.\n"
        f"Progresso aqui a cada 10 min; /status a qualquer momento.{override}"
    )


def cmd_presets() -> str:
    options = "\n".join(
        f"{'⭐' if name == DEFAULT_FULL_PRESET else '•'} {name}: {workers} workers / {timeout}s"
        f"\n   {PRESET_DESCRIPTIONS.get(name, '')}".rstrip()
        for name, (workers, timeout) in PRESETS.items()
    )
    return (
        f"⚙️ Presets de validação\n\n{options}\n\n"
        f"⭐ padrão do daily, do /trigger e do /full.\n"
        "Toque em /trigger ou /full para escolher por botão."
    )


def _progress_position(signature: str) -> tuple[str, int, int] | None:
    fields = signature.split(":")
    try:
        if fields[0] == "validate":
            return "validação", int(fields[4]), int(fields[5])
        if fields[0] == "preflight":
            return "preflight HTTP", int(fields[2]), int(fields[3])
        if fields[0] == "retry":
            return "2ª passagem tardia", int(fields[1]), int(fields[2])
        if fields[0] in {"fetch", "logos"}:
            return fields[0], int(fields[1]), int(fields[2])
    except (IndexError, ValueError):
        return None
    return None


def _estimate_remaining(signature: str, now: float) -> str | None:
    global LAST_PROGRESS_SAMPLE
    position = _progress_position(signature)
    if position is None:
        return None
    stage, completed, total = position
    previous = LAST_PROGRESS_SAMPLE
    LAST_PROGRESS_SAMPLE = (now, stage, completed, total)
    if previous is None:
        return "Estimativa: calculando a taxa desta etapa."
    previous_at, previous_stage, previous_done, previous_total = previous
    if stage != previous_stage or total != previous_total or completed <= previous_done:
        return None
    rate = (completed - previous_done) / max(1, now - previous_at)
    return f"Estimativa desta etapa: ~{_duration_label((total - completed) / rate)} restantes"


def _load_progress_state() -> None:
    global \
        LAST_PROGRESS_NOTIFICATION, \
        LAST_PROGRESS_SIGNATURE, \
        LAST_PROGRESS_SAMPLE, \
        LAST_PROGRESS_RUN, \
        LAST_PROGRESS_MESSAGE_ID, \
        LAST_PROGRESS_MESSAGE_RUN
    state = _read_json(PROGRESS_STATE_FILE)
    message_id = state.get("message_id")
    LAST_PROGRESS_MESSAGE_ID = message_id if isinstance(message_id, int) else 0
    LAST_PROGRESS_MESSAGE_RUN = str(state.get("message_run", ""))
    try:
        LAST_PROGRESS_NOTIFICATION = float(state.get("notified_at", 0.0))
        LAST_PROGRESS_SIGNATURE = str(state.get("signature", ""))
        LAST_PROGRESS_RUN = str(state.get("run", ""))
        sample = state.get("sample")
        LAST_PROGRESS_SAMPLE = (
            (float(sample[0]), str(sample[1]), int(sample[2]), int(sample[3]))
            if isinstance(sample, list) and len(sample) == 4
            else None
        )
    except (TypeError, ValueError):
        LAST_PROGRESS_NOTIFICATION = 0.0
        LAST_PROGRESS_SIGNATURE = ""
        LAST_PROGRESS_SAMPLE = None


def _save_progress_state() -> None:
    payload = {
        "run": LAST_PROGRESS_RUN,
        "notified_at": LAST_PROGRESS_NOTIFICATION,
        "signature": LAST_PROGRESS_SIGNATURE,
        "sample": list(LAST_PROGRESS_SAMPLE) if LAST_PROGRESS_SAMPLE else None,
        "message_id": LAST_PROGRESS_MESSAGE_ID,
        "message_run": LAST_PROGRESS_MESSAGE_RUN,
    }
    temporary = PROGRESS_STATE_FILE.with_suffix(".tmp")
    try:
        PROGRESS_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temporary, PROGRESS_STATE_FILE)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        print(f"estado do heartbeat indisponível: {exc}", flush=True)


def _progress_run_key() -> str:
    """Identidade do run em curso, para saber de quem é a mensagem de andamento."""
    queued = _queued_job()
    if queued.get("id"):
        return f"queue:{queued['id']}"
    scheduled = _scheduled_run()
    if scheduled:
        return f"run:{scheduled['id']}"
    vod = _read_json(ROOT / "data" / "run-state" / "latest-vod.json")
    if vod.get("status") == "running" and vod.get("run_id"):
        return f"run:{vod['run_id']}"
    log = _latest_run_log()
    return f"log:{log.name}" if log else ""


def maybe_send_progress_update() -> None:
    global \
        LAST_PROGRESS_NOTIFICATION, \
        LAST_PROGRESS_SIGNATURE, \
        LAST_PROGRESS_MESSAGE_ID, \
        LAST_PROGRESS_MESSAGE_RUN
    now = time.time()
    if (
        not pipeline_running()
        or _terminal_run_observed()
        or now - LAST_PROGRESS_NOTIFICATION < PROGRESS_NOTIFY_SECONDS
    ):
        return
    message, signature = _run_progress()
    run_key = _progress_run_key()
    stalled = signature == LAST_PROGRESS_SIGNATURE
    if stalled:
        if now - LAST_PROGRESS_NOTIFICATION < 3 * PROGRESS_NOTIFY_SECONDS:
            return
        # Aviso de travamento é mensagem nova e com som; o andamento seguinte
        # abre outra mensagem abaixo dele em vez de sobrescrever o aviso.
        send(f"⚠️ Processo ativo sem novo avanço confirmado\n\n{message}")
        LAST_PROGRESS_MESSAGE_ID = 0
    else:
        estimate = _estimate_remaining(signature, now)
        if estimate:
            message = f"{message}\n{estimate}"
        stamp = datetime.fromtimestamp(now, tz=DISPLAY_ZONE)
        message = (
            f"⏳ Andamento do run\n\n{message}\n\n"
            f"Atualizado às {stamp:%H:%M} · /status para atalhos"
        )
        same_run = bool(LAST_PROGRESS_MESSAGE_ID) and (
            run_key == LAST_PROGRESS_MESSAGE_RUN
        )
        if not (same_run and edit(LAST_PROGRESS_MESSAGE_ID, message)):
            # A 1ª mensagem de um run avisa; as seguintes só trocam o texto.
            LAST_PROGRESS_MESSAGE_ID = send(message, silent=same_run)
            LAST_PROGRESS_MESSAGE_RUN = run_key
    # Uma falha da Bot API não pode consumir a janela nem suprimir o retry.
    LAST_PROGRESS_NOTIFICATION = now
    LAST_PROGRESS_SIGNATURE = signature
    _save_progress_state()


def _orphan_candidates(now: float) -> list[tuple[str, Path]]:
    """(tipo, lock) dos ponteiros ``running`` velhos o bastante para conferir."""
    found = []
    for kind, lock in (
        ("daily", PIPELINE_LOCK),
        ("full", PIPELINE_LOCK),
        ("vod", VOD_LOCK),
    ):
        state = _read_json(ROOT / "data" / "run-state" / f"latest-{kind}.json")
        if state.get("status") != "running":
            continue
        try:
            age = now - datetime.fromisoformat(str(state.get("started_at"))).timestamp()
        except ValueError:
            continue
        # A folga cobre o intervalo entre gravar "running" e o processo firmar.
        if age >= ORPHAN_GRACE_SECONDS:
            found.append((kind, lock))
    return found


def maybe_notify_interrupted() -> None:
    """Fecha e avisa runs que morreram sem estado final.

    Queda de energia, disco removido ou ``docker kill`` não disparam o trap do
    script, então ninguém mandava a mensagem de fim: em 2026-12-06 o VOD
    semanal morreu com o disco e o /vodstatus seguiu dizendo "running". O
    reconcile só fecha o run quando o lock está livre, ou seja, sem processo.
    """
    global LAST_ORPHAN_CHECK
    now = time.time()
    if now - LAST_ORPHAN_CHECK < ORPHAN_CHECK_SECONDS:
        return
    LAST_ORPHAN_CHECK = now
    for kind, lock in _orphan_candidates(now):
        if _lock_busy(lock) is not False:
            continue
        for run_id in reconcile_orphans(ROOT, lock, (kind,)):
            state = _read_json(ROOT / "data" / "run-state" / f"run-{run_id}.json")
            started = html.escape(str(state.get("started_at") or "?"))
            enqueue_outbox(
                ROOT,
                text=(
                    f"⚠️ <b>{html.escape(JOB_LABELS.get(kind, kind))} interrompido</b>\n\n"
                    f"Run <code>{html.escape(run_id)}</code>, iniciado em {started}, "
                    "parou sem gravar o estado final (processo encerrado à força ou "
                    "máquina desligada). Nada foi publicado por ele.\n\n"
                    "/status mostra o estado atual; /agenda, o próximo disparo."
                ),
                event_key=f"interrupted:{run_id}",
            )


def cmd_logs(arg: str) -> str:
    n = min(int(arg), LOGS_MAX_LINES) if arg.isdigit() and int(arg) > 0 else 20
    log = _latest_run_log() if pipeline_running() else today_log()
    if log is None or not log.exists():
        log = MANUAL_LOG
    if not log.exists():
        return "Nenhum log disponível."
    output = sh(f"tail -n {n} {log}").output
    if len(output) > LOGS_MAX_CHARS:
        # O Telegram corta em 4096; sem isto sumiam justamente as linhas novas.
        output = "…\n" + output[-LOGS_MAX_CHARS:].partition("\n")[2]
    return f"📜 {log.name} (últimas {n}):\n\n{output}"


def cmd_count() -> str:
    mtime = _mtime_label(FUNCTIONAL) if FUNCTIONAL.exists() else "—"
    return f"📺 {fmt_int(functional_count())} streams funcionais (playlist de {mtime})"


def cmd_disk() -> str:
    # data/, logs/ e playlists/ são bind mounts do host; `df /` mediria só a
    # camada do contêiner.
    disk = sh(f"df -h {ROOT / 'data'} | tail -1").output
    largest = sh(
        f"du -sh {ROOT}/data/* {ROOT}/logs {ROOT}/playlists 2>/dev/null | sort -rh | head -6"
    ).output
    return f"💾 Disco (volume de dados)\n{disk}\n\nMaiores diretórios:\n{largest}"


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
    recovered = source_health.get("fetch_recovered", "?")
    backoff = source_health.get("fetch_backoff_skipped", "?")
    fetch_total = source_health.get("fetch_total", "?")
    failed = source_health.get("fetch_failed", "?")
    contributing = source_health.get("sources_with_normalized_entries", "?")
    zero_valid = source_health.get("zero_valid", "?")
    # AUD-47: com o discovery a contagem passa de mil (1.622 fontes).
    return (
        f"📡 Fontes configuradas\n\n"
        f"✅ Ativas explícitas: {fmt_int(active)}\n"
        f"🔎 Descobertas: {fmt_int(discovered)}\n"
        f"📥 Fetch OK: {fmt_int(fetch_ok)}/{fmt_int(fetch_total)}\n"
        f"♻️ Recuperadas: {fmt_int(recovered)}\n"
        f"⏸️ Puladas por backoff: {fmt_int(backoff)}\n"
        f"❌ Fetch com falha: {fmt_int(failed)}\n"
        f"📺 Com contribuição normalizada: {fmt_int(contributing)}\n"
        f"⛔ Zero streams válidos (≥10): {fmt_int(zero_valid)}\n"
        f"🚧 Quarentena: {fmt_int(quarantined)}\n\n"
        f"/quarantine mostra sugestões do dia (dry-run)."
    )


def cmd_catalog() -> str:
    active = _read_json(ACTIVE_POINTER)
    promotion = _read_json(PROMOTION_POINTER)
    active_canaries = _active_chain_count(active)
    lines = ["🗂️ Catálogo", ""]
    if active:
        lines += [
            f"Modo: {active.get('mode', '?')} ({active.get('status', '?')})",
            f"Run ativo: {active.get('run_id', '—')}",
            f"Canários active: {active_canaries}/7 "
            f"({'pronto' if active_canaries >= 7 else 'observando'})",
        ]
    else:
        lines.append(f"Ponteiro ativo: ausente ({ACTIVE_POINTER.name}).")
    lines.append(
        f"Promoção: {promotion.get('status', '—')} (run {promotion.get('run_id', '—')})"
    )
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


def _action_buttons(prefix: str, icon: str, names: list[str]) -> tuple[list, list[str]]:
    """Botões de ação e os nomes que não cabem no ``callback_data`` (64 bytes).

    Cortar o nome no meio fazia o toque procurar uma fonte que não existe.
    """
    buttons, too_long = [], []
    for name in names:
        data = f"{prefix}:{name}"
        if len(data.encode("utf-8")) > CALLBACK_DATA_MAX_BYTES:
            too_long.append(name)
        elif len(buttons) < 8:
            buttons.append([{"text": f"{icon} {name}", "callback_data": data}])
    return buttons, too_long


def _parse_json(result: CommandResult) -> dict | None:
    try:
        return json.loads(result.output)
    except (json.JSONDecodeError, AttributeError, ValueError):
        return None


def cmd_quarantine() -> tuple[str, list | None]:
    result = streamworks_cli_locked("quarantine-check")
    if result.busy:
        return "🟢 Pipeline rodando — tente /quarantine depois que terminar.", None
    if not result.ok:
        return (
            (
                f"❌ Falha ao consultar quarentena (rc={result.returncode}):\n\n"
                f"{_command_output(result)}"
            ),
            None,
        )
    data = _parse_json(result)
    names = [s.get("name") for s in (data or {}).get("sources", []) if s.get("name")]
    if not names:
        return "✅ Nenhuma fonte candidata a quarentena agora.", None
    # F3: um toque comenta a fonte em sources.txt, sem abrir shell no contêiner.
    buttons, too_long = _action_buttons("qnt", "🚧", names)
    text = "🚧 Candidatas a quarentena — toque para aplicar:\n" + "\n".join(
        f"• {name}" for name in names
    )
    if too_long or len(names) > len(buttons):
        text += "\n\nSem botão para todas: /quarantine apply aplica a lista inteira."
    return text, buttons or None


def cmd_quarantine_apply() -> tuple[str, None]:
    result = streamworks_cli_locked("quarantine-check", "--apply")
    if result.busy:
        return "🟢 Pipeline rodando — tente /quarantine apply depois.", None
    if not result.ok:
        return f"❌ Quarentena não aplicada:\n\n{_command_output(result)}", None
    return f"🚧 Quarentena aplicada:\n\n{_command_output(result)}", None


VAULT_ORIGIN_RE = re.compile(r'iptv-vault-origin="([^"]*)"')


def cmd_vault(arg: str = "") -> str:
    """Estado do cofre; ``/vault retest <host>`` antecipa o reteste do host."""
    fields = arg.split()
    if fields and fields[0].lower() == "retest":
        target = fields[1] if len(fields) > 1 else ""
        if not target:
            return "⚠️ Use /vault retest <host> ou /vault retest all."
        option = ["--all"] if target.lower() == "all" else ["--host", target]
        result = streamworks_cli_locked("vault", "retest", *option)
        if result.busy:
            return "🟢 Pipeline rodando — tente /vault retest depois."
        if not result.ok:
            return f"❌ Reteste não agendado:\n\n{_command_output(result)}"
        woken = int((_parse_json(result) or {}).get("woken", 0))
        return f"⏰ {fmt_int(woken)} rejeitos voltam à validação no próximo run."
    lines = ["🗄️ Cofre de streams"]
    path = ROOT / "data" / "stream_vault.db"
    if path.is_file():
        with StreamVault(path) as vault:
            states = vault.stats()
        lines.append(
            f"🟡 Ouro: {fmt_int(states.get('ouro', 0))} · "
            f"Suspeitos: {fmt_int(states.get('suspeito', 0))} · "
            f"Rejeitos: {fmt_int(states.get('rejeito', 0))}"
        )
        lines.append(
            f"😴 Descansando fora da validação: {fmt_int(states.get('rejeito_em_descanso', 0))}"
        )
    else:
        lines.append("Cofre ainda não criado.")
    playlist = ROOT / "data" / "vault" / "vault.m3u"
    origins = collections.Counter(
        VAULT_ORIGIN_RE.findall(playlist.read_text(encoding="utf-8"))
        if playlist.is_file()
        else []
    )
    lines.append(
        f"💎 Resgatados de fontes aposentadas: {fmt_int(sum(origins.values()))}"
    )
    lines.extend(f"  • {name}: {count}" for name, count in origins.most_common(5))
    lines.append("Reteste antecipado: /vault retest <host> | all")
    return "\n".join(lines)


def cmd_hosts() -> tuple[str, list | None]:
    result = streamworks_cli_locked("hosts-block")
    if result.busy:
        return "🟢 Pipeline rodando — tente /hosts depois que terminar.", None
    if not result.ok:
        return (
            (
                f"❌ Falha ao analisar hosts (rc={result.returncode}):\n\n"
                f"{_command_output(result)}"
            ),
            None,
        )
    data = _parse_json(result)
    hosts = [h.get("host") for h in (data or {}).get("hosts", []) if h.get("host")]
    if not hosts:
        return "✅ Nenhum host 100% morto no momento. /blockhosts aplica em lote.", None
    # F3: um toque bloqueia o host em blocked_hosts.txt.
    buttons, too_long = _action_buttons("blk", "🚫", hosts)
    text = "🚫 Hosts 100% mortos — toque para bloquear:\n" + "\n".join(
        f"• {host}" for host in hosts
    )
    if too_long or len(hosts) > len(buttons):
        text += "\n\nSem botão para todos: /blockhosts bloqueia a lista inteira."
    return text, buttons or None


def handle_callback(data: str) -> tuple[str, list | None]:
    """Executa um botão inline: comando, disparo com preset, bloqueio ou quarentena."""
    kind, _, target = data.partition(":")
    target = target.strip()
    if not target:
        return "Ação inválida.", None
    if kind == "cmd":
        return handle(f"/{target}")
    if kind == "run":
        run_kind, _, preset = target.partition(":")
        if run_kind == "full":
            return cmd_full(preset), None
        if run_kind == "daily":
            return cmd_trigger(preset), None
        return "Ação inválida.", None
    return _apply_callback(kind, target), None


def _apply_callback(kind: str, target: str) -> str:
    if kind == "blk":
        result = streamworks_cli_locked("hosts-block", "--host", target, "--apply")
        if result.busy:
            return "🟢 Pipeline rodando — tente de novo depois."
        return (
            f"🚫 {target} bloqueado."
            if result.ok
            else f"❌ falha ao bloquear {target}."
        )
    if kind == "qnt":
        result = streamworks_cli_locked(
            "quarantine-check", "--source", target, "--apply"
        )
        if result.busy:
            return "🟢 Pipeline rodando — tente de novo depois."
        return (
            f"🚧 {target} em quarentena."
            if result.ok
            else f"❌ falha na quarentena de {target}."
        )
    return "Ação desconhecida."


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
    # AUD-47: contagens com ponto de milhar e percentuais com vírgula.
    current = performance.get("current") or {}
    return (
        f"📈 Último relatório ({generated})\n\n"
        f"{_performance_line(stats)}\n"
        f"Score de qualidade: {fmt_num(performance.get('quality_score'))}/100\n"
        f"Válidas agora: {fmt_int(metrics.get('validated_entries'))} "
        f"({_signed(vs_previous.get('valid_delta_pct'), '%')} vs anterior; "
        f"{_signed(vs_baseline.get('valid_delta_pct'), '%')} vs mediana)\n"
        f"Taxa: {fmt_pct(current.get('success_rate'), default='?%')} "
        f"({_signed(vs_baseline.get('success_rate_delta_pp'), 'pp')})\n"
        f"Baseline: {baseline.get('runs', 0)} runs\n\n"
        f"Publicadas após histerese: "
        f"{fmt_int(metrics.get('published_entries', metrics.get('validated_entries')))}\n"
        f"Fontes: {fmt_int(source_health.get('fetch_ok'))}/"
        f"{fmt_int(source_health.get('fetch_total', metrics.get('sources_total')))} "
        "diretas; "
        f"{fmt_int(source_health.get('fetch_recovered'))} recuperadas; "
        f"{fmt_int(source_health.get('fetch_backoff_skipped'))} em backoff; "
        f"{fmt_int(source_health.get('fetch_failed'))} falhas reais\n"
        f"Entradas normalizadas: {fmt_int(metrics.get('normalized_entries'))}\n"
        f"Validadas: {fmt_int(metrics.get('validated_entries'))}\n"
        f"QoS excellent: {fmt_int(metrics.get('qos_excellent'))}\n"
        f"Live: {fmt_int(metrics.get('live_streams'))} streams / "
        f"{fmt_int(metrics.get('live_channels'))} canais\n"
        "Logos acessíveis: "
        f"{fmt_int(logo.get('accessible', metrics.get('logos_accessible')))}/"
        f"{fmt_int(logo.get('total', metrics.get('normalized_entries')))} "
        f"({fmt_pct(logo.get('coverage_pct'), default='?%')})"
    )


HELP = (
    "🤖 StreamWorks — backend Docker local\n\n"
    "▶️ Executar\n"
    f"/trigger — pipeline diário; sem preset abre os botões (padrão {DEFAULT_PIPELINE_PRESET})\n"
    f"/full — full-validation; sem preset abre os botões (padrão {DEFAULT_FULL_PRESET})\n"
    "/full <preset> force — ignora o cooldown de 6h\n"
    "/enrich [n|all] [movie|series] — capas e fichas TMDB do Cinema\n\n"
    "👀 Acompanhar\n"
    "/status — execução, etapa, ETA e saúde (com atalhos)\n"
    "/logs [n] — últimas n linhas do log ativo (padrão 20)\n"
    "/agenda — próximas execuções agendadas\n"
    "/vodstatus — VOD: snapshot e fichas TMDB\n"
    "/report — métricas do último pipeline\n\n"
    "📦 Catálogo e fontes\n"
    "/count — streams funcionais\n"
    "/sources — fontes ativas, fetch e contribuição\n"
    "/catalog — ponteiros e gate do catálogo\n"
    "/vault — cofre de streams; /vault retest <host>|all\n\n"
    "🛠️ Manutenção\n"
    "/quarantine — fontes candidatas (botões); /quarantine apply aplica todas\n"
    "/hosts — hosts 100% mortos (botões); /blockhosts bloqueia em lote\n"
    "/presets — workers, timeout e uso de cada preset\n"
    "/disk — uso do volume de dados"
)


def handle(text: str) -> tuple[str, list | None]:
    parts = text.strip().split(maxsplit=1)
    cmd = parts[0].split("@")[0].lower()
    arg = parts[1] if len(parts) > 1 else ""
    if cmd == "/quarantine":
        if arg.strip().lower() == "apply":
            return cmd_quarantine_apply()
        return cmd_quarantine()
    if cmd == "/hosts":
        return cmd_hosts()
    if cmd == "/status":
        return cmd_status(), STATUS_BUTTONS
    if cmd == "/trigger":
        return (cmd_trigger(arg), None) if arg.strip() else preset_menu("daily")
    if cmd == "/full":
        return (cmd_full(arg), None) if arg.strip() else preset_menu("full")
    if cmd == "/agenda":
        return cmd_agenda(), None
    if cmd == "/vodstatus":
        return cmd_vodstatus(), None
    if cmd == "/vault":
        return cmd_vault(arg), None
    if cmd == "/enrich":
        return cmd_enrich(arg), None
    if cmd == "/presets":
        return cmd_presets(), None
    if cmd == "/logs":
        return cmd_logs(arg), None
    if cmd == "/count":
        return cmd_count(), None
    if cmd == "/disk":
        return cmd_disk(), None
    if cmd == "/sources":
        return cmd_sources(), None
    if cmd == "/catalog":
        return cmd_catalog(), None
    if cmd == "/blockhosts":
        return cmd_blockhosts(), None
    if cmd == "/report":
        return cmd_report(), None
    if cmd in ("/help", "/start"):
        return HELP, None
    # Ecoa o comando: o log de envio guarda só a resposta, e em 2026-10-16 não
    # dava para saber o que tinha sido digitado.
    return f"Comando desconhecido: {cmd[:40]}. /help para a lista.", None


def register_commands() -> None:
    api_call(
        "setMyCommands",
        {
            "commands": [
                {"command": "status", "description": "Execução atual, ETA e saúde"},
                {
                    "command": "trigger",
                    "description": "Pipeline diário (escolhe preset)",
                },
                {"command": "full", "description": "Full-validation (escolhe preset)"},
                {"command": "logs", "description": "Últimas linhas do log ativo"},
                {"command": "agenda", "description": "Próximas execuções agendadas"},
                {"command": "report", "description": "Métricas do último pipeline"},
                {"command": "vodstatus", "description": "VOD: snapshot e fichas TMDB"},
                {
                    "command": "enrich",
                    "description": "Capas e fichas TMDB: /enrich [n|all]",
                },
                {"command": "count", "description": "Streams funcionais"},
                {"command": "sources", "description": "Saúde das fontes"},
                {"command": "catalog", "description": "Ponteiros e gate do catálogo"},
                {"command": "vault", "description": "Cofre de streams e reteste"},
                {
                    "command": "quarantine",
                    "description": "Fontes candidatas à quarentena",
                },
                {"command": "hosts", "description": "Hosts 100% mortos"},
                {
                    "command": "blockhosts",
                    "description": "Bloqueia hosts mortos em lote",
                },
                {"command": "presets", "description": "Workers e uso de cada preset"},
                {"command": "disk", "description": "Uso do volume de dados"},
                {"command": "help", "description": "Ajuda"},
            ]
        },
    )


def read_offset() -> int:
    try:
        return int(OFFSET_FILE.read_text().strip())
    except (OSError, ValueError):
        return 0


def _poll_retry_delay(failures: int) -> float:
    """Backoff exponencial com jitter para não martelar Telegram/DNS indisponível."""
    base = max(0.0, POLL_RETRY_BASE_SECONDS)
    maximum = max(base, POLL_RETRY_MAX_SECONDS)
    exponent = min(30, max(0, failures - 1))
    delay = min(maximum, base * (2**exponent))
    return round(delay + random.uniform(0.0, delay * 0.2), 2)


def _retry_after_seconds(exc: BaseException) -> float:
    """Espera pedida pelo Telegram num 429 (``parameters.retry_after``/header)."""
    if not isinstance(exc, urllib.error.HTTPError) or exc.code != 429:
        return 0.0
    value: object = None
    try:
        body = json.loads(exc.read() or b"{}")
        if isinstance(body, dict):
            value = (body.get("parameters") or {}).get("retry_after")
    except (OSError, ValueError, AttributeError):
        value = None
    if value is None and exc.headers is not None:
        value = exc.headers.get("Retry-After")
    try:
        seconds = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(seconds, POLL_RETRY_AFTER_MAX_SECONDS))


def _poll_error_class(exc: BaseException) -> str:
    """Classe fechada do erro de polling: agregável e sem URL/token."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 429:
            return "http_429"
        return "http_5xx" if exc.code >= 500 else "http_4xx"
    if isinstance(exc, json.JSONDecodeError):
        return "invalid_json"
    if isinstance(exc, TimeoutError):
        return "timeout"
    reason = getattr(exc, "reason", None)
    if isinstance(reason, TimeoutError):
        return "timeout"
    return "network"


def _read_poll_health() -> dict:
    try:
        value = json.loads(TELEGRAM_HEALTH_FILE.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_poll_health(health: dict) -> None:
    """Estado agregado do polling; falha de disco nunca derruba o bot."""
    try:
        TELEGRAM_HEALTH_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = TELEGRAM_HEALTH_FILE.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(health, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )
        temporary.replace(TELEGRAM_HEALTH_FILE)
    except OSError as exc:
        print(f"saúde do Telegram não gravada: {type(exc).__name__}", flush=True)


def _alert_alternative_channel(text: str, status: str) -> bool:
    """Avisa fora do Telegram quando o próprio Telegram está indisponível."""
    if not ALERT_WEBHOOK_URL.startswith(("https://", "http://")):
        return False
    request = urllib.request.Request(
        ALERT_WEBHOOK_URL,
        data=json.dumps(
            {"text": text, "source": "streamworks", "status": status}
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return 200 <= int(getattr(response, "status", 200)) < 300
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"canal alternativo falhou: {type(exc).__name__}", flush=True)
        return False


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record_poll_failure(health: dict, exc: BaseException, failures: int) -> float:
    """Atualiza o agregado de falhas e devolve a espera até a próxima tentativa."""
    retry_after = _retry_after_seconds(exc)
    delay = max(_poll_retry_delay(failures), retry_after)
    health["status"] = "outage" if failures >= POLL_RETRY_ALERT_FAILURES else "degraded"
    health["consecutive_failures"] = failures
    health["total_retries"] = int(health.get("total_retries") or 0) + 1
    health["last_error_class"] = _poll_error_class(exc)
    health["last_retry_after"] = retry_after or None
    health["next_retry_in"] = delay
    health.setdefault("outage_since", _now_iso())
    health["updated_at"] = _now_iso()
    _write_poll_health(health)
    return delay


def record_poll_recovery(health: dict, failures: int) -> None:
    health.update(
        status="ok",
        consecutive_failures=0,
        last_recovered_after=failures,
        recovered_at=_now_iso(),
        updated_at=_now_iso(),
        next_retry_in=None,
    )
    health.pop("outage_since", None)
    _write_poll_health(health)


def main() -> None:
    # Command registration is cosmetic: a DNS outage must not prevent boot.
    try:
        register_commands()
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"registro de comandos adiado: {type(exc).__name__}", flush=True)
    _load_progress_state()
    offset = read_offset()
    failures = 0
    outage_alerted = False
    health = _read_poll_health()
    if health.get("status") != "ok":
        record_poll_recovery(health, int(health.get("consecutive_failures") or 0))
    print(f"bot online (offset={offset})", flush=True)
    while True:
        try:
            # Delivery and heartbeat failures must not starve incoming commands.
            try:
                drain_outbox(ROOT, _bot_token(), str(CHAT_ID))
                maybe_send_progress_update()
                maybe_notify_enrich()
                maybe_notify_interrupted()
            except (OSError, ValueError) as exc:
                print(f"notificação adiada: {type(exc).__name__}", flush=True)
            resp = api_call(
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": POLL_TIMEOUT,
                    "allowed_updates": ["message", "callback_query"],
                },
                timeout=POLL_TIMEOUT + 10,
            )
            if outage_alerted:
                print(
                    f"poll recuperado após {failures} falhas consecutivas; offset={offset}",
                    flush=True,
                )
                _alert_alternative_channel(
                    f"StreamWorks: Telegram voltou após {failures} falhas consecutivas.",
                    "recovered",
                )
            if failures:
                record_poll_recovery(health, failures)
            failures = 0
            outage_alerted = False
            for update in resp.get("result", []):
                offset = update["update_id"] + 1
                OFFSET_FILE.write_text(str(offset))
                callback = update.get("callback_query")
                if callback:
                    cb_chat = ((callback.get("message") or {}).get("chat") or {}).get(
                        "id"
                    )
                    if cb_chat != CHAT_ID:
                        print(f"callback ignorado: chat {cb_chat}", flush=True)
                        continue
                    data = callback.get("data") or ""
                    buttons = None
                    try:
                        reply, buttons = handle_callback(data)
                    except Exception as exc:  # noqa: BLE001 — bot não pode morrer por callback
                        reply = f"❌ Erro na ação {data}: {exc}"
                    # O toast só confirma o toque; a resposta completa vem na mensagem.
                    try:
                        answer_callback(callback.get("id", ""), reply.splitlines()[0])
                    except urllib.error.HTTPError as exc:
                        # Botão de mensagem antiga: o Telegram recusa o toast
                        # (400), mas a ação já rodou e a resposta precisa sair.
                        exc.close()
                        print(f"toast recusado: HTTP {exc.code}", flush=True)
                    send(reply, buttons)
                    continue
                msg = update.get("message") or {}
                chat_id = (msg.get("chat") or {}).get("id")
                text = msg.get("text") or ""
                if chat_id != CHAT_ID:
                    print(f"ignorado: chat {chat_id}", flush=True)
                    continue
                if text.startswith("/"):
                    try:
                        reply, buttons = handle(text)
                        send(reply, buttons)
                    except Exception as exc:  # noqa: BLE001 — bot não pode morrer por comando
                        send(f"❌ Erro ao executar {text}: {exc}")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            failures += 1
            delay = record_poll_failure(health, exc, failures)
            if isinstance(exc, urllib.error.HTTPError):
                # HTTPError carrega a resposta aberta; sem fechar, o 3.14 avisa
                # ResourceWarning a cada falha de polling.
                exc.close()
            if failures >= POLL_RETRY_ALERT_FAILURES and not outage_alerted:
                message = (
                    "⚠️ Telegram indisponível: "
                    f"{failures} falhas consecutivas ({_poll_error_class(exc)}); "
                    "o offset e o heartbeat seguem preservados."
                )
                print(message, flush=True)
                _alert_alternative_channel(f"StreamWorks: {message}", "outage")
                outage_alerted = True
            # Uma linha agregada por falha; o incidente é o estado em
            # telegram-health.json, não cada tentativa.
            print(
                f"poll falhou ({_poll_error_class(exc)}, {failures}x); "
                f"retry em {delay:g}s",
                flush=True,
            )
            time.sleep(delay)


if __name__ == "__main__":
    main()
