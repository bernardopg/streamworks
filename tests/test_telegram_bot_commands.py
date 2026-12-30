"""Cobertura dos comandos e formatadores do bot operacional."""

from __future__ import annotations

import fcntl
import importlib
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

CI_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

from bot_commands import CommandResult  # noqa: E402


@pytest.fixture
def bot(tmp_path: Path, monkeypatch):
    (tmp_path / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n", encoding="utf-8"
    )
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    monkeypatch.setenv("STREAMWORKS_PIPELINE_LOCK", str(tmp_path / "pipeline.lock"))
    # Sem isto o lock do VOD cai em /run/lock, ilegível fora do contêiner, e o
    # bot recorre ao pgrep: os testes falhavam com um VOD real rodando no host.
    monkeypatch.setenv("STREAMWORKS_VOD_LOCK", str(tmp_path / "vod.lock"))
    sys.modules.pop("telegram_bot", None)
    module = importlib.import_module("telegram_bot")
    yield module
    sys.modules.pop("telegram_bot", None)


@pytest.mark.parametrize("status", ["completed", "failed", "interrupted", "skipped"])
def test_terminal_job_does_not_emit_phantom_heartbeat(bot, status):
    bot.PIPELINE_QUEUE_STATE.parent.mkdir(parents=True)
    bot.PIPELINE_QUEUE_STATE.write_text(json.dumps({"id": "run", "status": "running"}))
    path = bot.ROOT / "data/run-state/run-run.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"run_id": "run", "status": status}))
    assert bot._queued_job() == {}
    assert bot._terminal_run_observed() is True


@pytest.mark.parametrize(
    "stage",
    [
        "validate",
        "validate.fingerprint",
        "validate.preflight.batch",
        "validate.preflight.cooldown",
        "validate.probes",
        "validate.retests",
        "validate.slow_lane",
    ],
)
def test_validation_phase_labels_keep_activity_distinct_from_progress(bot, stage):
    path = bot.ROOT / "data/run-progress/run.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "run_id": "run",
                "status": "running",
                "stage": stage,
                "phase_id": "phase",
                "heartbeat_at": datetime.now(timezone.utc).isoformat(),
                "completed": None,
            }
        )
    )
    text, signature = bot._local_phase_progress({"id": "run", "status": "running"})
    assert "sem avanço confirmado" in text
    assert "ETA" not in text
    assert signature == "local:phase:None"


def test_local_activity_and_progress_are_distinct(bot):
    queued = {"id": "run", "status": "running"}
    path = bot.ROOT / "data/run-progress/run.json"
    path.parent.mkdir(parents=True)
    payload = {
        "run_id": "run",
        "status": "running",
        "stage": "normalize.catalog_persist",
        "phase_id": "phase",
        "heartbeat_at": datetime.now(timezone.utc).isoformat(),
        "completed": None,
        "total": None,
    }
    path.write_text(json.dumps(payload))
    message, signature = bot._local_phase_progress(queued)
    assert "persistência da normalização" in message
    assert "sem avanço confirmado" in message
    assert "ETA" not in message
    assert signature == "local:phase:None"
    payload.update(
        completed=100,
        total=200,
        last_progress_at=datetime.now(timezone.utc).isoformat(),
    )
    path.write_text(json.dumps(payload))
    message, signature = bot._local_phase_progress(queued)
    assert "100/200" in message
    assert "Último avanço funcional" in message
    assert signature == "local:phase:100"
    bot.PIPELINE_QUEUE_STATE.parent.mkdir(parents=True, exist_ok=True)
    bot.PIPELINE_QUEUE_STATE.write_text(
        json.dumps({**queued, "kind": "full", "preset": "sweet-full"})
    )
    message, signature = bot._run_progress()
    assert "persistência da normalização" in message
    assert signature == "local:phase:100"


@pytest.mark.parametrize(
    "patch",
    [
        {"run_id": "old"},
        {"status": "completed"},
        {"heartbeat_at": "invalid"},
        {"heartbeat_at": "2000-01-01T00:00:00+00:00"},
        {"stage": 1},
        {"stage": "http://secret"},
    ],
)
def test_local_activity_rejects_stale_or_untrusted_checkpoint(bot, patch):
    path = bot.ROOT / "data/run-progress/run.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "run_id": "run",
                "status": "running",
                "stage": "merge",
                "heartbeat_at": datetime.now(timezone.utc).isoformat(),
                **patch,
            }
        )
    )
    assert bot._local_phase_progress({"id": "run", "status": "running"}) is None
    assert bot._local_phase_progress({"id": "run", "status": "pending"}) is None


def test_pipeline_running_uses_flock(bot) -> None:
    assert bot.pipeline_running() is False
    with bot.PIPELINE_LOCK.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert bot.pipeline_running() is True


def test_counts_logs_and_small_formatters(bot, monkeypatch) -> None:
    assert bot.functional_count() == 0
    bot.FUNCTIONAL.parent.mkdir(parents=True)
    bot.FUNCTIONAL.write_text(
        "#EXTM3U\n#EXTINF:-1,Um\nurl\n#EXTINF:-1,Dois\nurl2\n", encoding="utf-8"
    )
    assert bot.functional_count() == 2
    assert bot._signed(None) == "—"
    assert bot._signed(-2, "%") == "-2,0%"
    assert "saudável" in bot._performance_line(
        {
            "stats": {
                "performance": {
                    "status": "healthy",
                    "vs_baseline": {"valid_delta_pct": 1.25},
                }
            }
        }
    )
    assert "indisponível" in bot._performance_line({})
    assert "2 streams funcionais" in bot.cmd_count()


def test_progress_prefers_latest_validation_over_completed_preflight(bot) -> None:
    log = bot.ROOT / "logs" / "full-validation-runner-test.log"
    log.write_text(
        """started_at=2026-09-03T22:08:16-03:00
preset=overpowered
[info] validate: preflight HTTP lote 5/5 processado=43761/43761
[info] validate: 13200/43761 (30.2%) valid=8575 invalid=4625 [ativos 13200/20863]
""",
        encoding="utf-8",
    )

    message, signature = bot._run_progress()

    # AUD-47: a linha do log segue "13200/43761 (30.2%)"; a mensagem é pt-BR.
    assert "Etapa atual: probe ativo — 13.200/20.863 (63,3%)" in message
    assert "Pool: 13.200/43.761" in message
    assert "8.575 válidos" in message
    assert "faltam 7.663" in message
    assert signature.startswith("validate:13200:8575:4625")


def test_status_trigger_and_logs_paths(bot, monkeypatch) -> None:
    monkeypatch.setattr(bot, "sh", lambda *_a, **_k: CommandResult(stdout="ok"))
    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    monkeypatch.setattr(bot, "functional_count", lambda: 17)
    assert "Nenhuma execução ativa" in bot.cmd_status()
    assert "Último pipeline" in bot.cmd_status()

    monkeypatch.setattr(bot, "pipeline_running", lambda: True)
    assert "Já existe uma execução ativa" in bot.cmd_trigger()
    assert bot.cmd_logs("abc") == "Nenhum log disponível."

    bot.MANUAL_LOG.write_text("linha\n", encoding="utf-8")
    assert "últimas 7" in bot.cmd_logs("7")

    requests = []

    def enqueue(_root, kind, preset, *, force=False):
        requests.append((kind, preset, force))
        return {"id": "job-1", "status": "pending"}

    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    monkeypatch.setattr(bot, "enqueue_job", enqueue)
    assert "enfileirado" in bot.cmd_trigger("overpowered")
    assert requests[-1] == ("daily", "overpowered", False)
    assert "sweet-full" in bot.cmd_trigger()
    assert requests[-1] == ("daily", "sweet-full", False)
    assert "Full-validation enfileirada" in bot.cmd_full()
    assert requests[-1] == ("full", "sweet-full", False)
    assert "Cooldown de 6h ignorado" in bot.cmd_full("thorough force")
    assert requests[-1] == ("full", "thorough", True)
    assert "overpowered: 56 workers / 12s" in bot.cmd_presets()


def test_sources_catalog_and_report(bot, monkeypatch) -> None:
    bot.SOURCES_TXT.parent.mkdir(parents=True)
    bot.SOURCES_TXT.write_text(
        "ativa|https://a.test/list.m3u|g|n\n# q|https://q.test/list.m3u|g|n\n",
        encoding="utf-8",
    )
    bot.STATS_JSON.parent.mkdir(parents=True)
    bot.STATS_JSON.write_text(
        json.dumps(
            {
                "generated_at": "agora",
                "stats": {
                    "metrics": {"validated_entries": 10, "normalized_entries": 20},
                    "source_health": {
                        "discovered": 3,
                        "fetch_ok": 4,
                        "fetch_total": 5,
                        "fetch_failed": 1,
                        "fetch_recovered": 2,
                        "fetch_backoff_skipped": 3,
                    },
                    "performance": {
                        "status": "degraded",
                        "quality_score": 81,
                        "current": {"success_rate": 50},
                        "baseline": {"runs": 7},
                        "vs_previous": {"valid_delta_pct": 2},
                        "vs_baseline": {
                            "valid_delta_pct": -3,
                            "success_rate_delta_pp": -1,
                        },
                        "logos": {"accessible": 8, "total": 10, "coverage_pct": 80},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    assert "Ativas explícitas: 1" in bot.cmd_sources()
    assert "Descobertas: 3" in bot.cmd_sources()
    assert "Recuperadas: 2" in bot.cmd_sources()
    assert "Puladas por backoff: 3" in bot.cmd_sources()
    report = bot.cmd_report()
    assert "Score de qualidade: 81/100" in report
    assert "Logos acessíveis: 8/10" in report

    bot.ACTIVE_POINTER.parent.mkdir(parents=True, exist_ok=True)
    bot.ACTIVE_POINTER.write_text(
        json.dumps(
            {
                "mode": "active",
                "status": "ok",
                "run_id": "r2",
                "previous_pointer": {"mode": "active", "run_id": "r1"},
            }
        ),
        encoding="utf-8",
    )
    bot.PROMOTION_POINTER.write_text(
        json.dumps({"status": "ready", "run_id": "r3"}), encoding="utf-8"
    )
    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    monkeypatch.setattr(
        bot,
        "run_command",
        lambda *_a, **_k: CommandResult(
            stdout='{"ready": true, "consistent_runs": 2, "required_runs": 3}'
        ),
    )
    catalog = bot.cmd_catalog()
    assert "Canários active: 2/7" in catalog
    assert "ready=True (2/3 runs)" in catalog


def test_command_failures_routing_and_registration(bot, monkeypatch) -> None:
    bot.SOURCES_TXT = bot.ROOT / "missing" / "sources.txt"
    assert "ilegível" in bot.cmd_sources()
    assert bot.cmd_report() == "Sem stats.json publicado ainda."

    monkeypatch.setattr(bot, "cmd_disk", lambda: "disk")
    monkeypatch.setattr(bot, "cmd_logs", lambda arg: f"logs:{arg}")
    assert bot.handle("/disk@streamworks") == ("disk", None)
    assert bot.handle("/logs 42") == ("logs:42", None)
    assert bot.handle("/start") == (bot.HELP, None)
    assert "desconhecido" in bot.handle("/naoexiste")[0]

    captured = []
    monkeypatch.setattr(
        bot, "api_call", lambda method, payload: captured.append((method, payload))
    )
    bot.register_commands()
    assert captured[0][0] == "setMyCommands"
    assert any(item["command"] == "report" for item in captured[0][1]["commands"])

    assert bot.read_offset() == 0
    bot.OFFSET_FILE.write_text("19", encoding="utf-8")
    assert bot.read_offset() == 19
    bot.OFFSET_FILE.write_text("inválido", encoding="utf-8")
    assert bot.read_offset() == 0


def test_api_send_shell_and_locked_cli_helpers(bot, monkeypatch) -> None:
    requests = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    def urlopen(request, timeout):
        requests.append((request, timeout))
        return Response(b'{"ok": true}')

    monkeypatch.setattr(bot.urllib.request, "urlopen", urlopen)
    assert bot.api_call("method", {"value": 1}, timeout=9) == {"ok": True}
    bot.send("x" * 5000)
    assert requests[0][0].full_url.endswith("/method")
    assert json.loads(requests[1][0].data)["text"] == "x" * 4000

    calls = []
    monkeypatch.setattr(
        bot, "run_command", lambda *a, **k: calls.append((a, k)) or CommandResult()
    )
    bot.sh("printf ok", timeout=4)
    assert calls[-1][0][0][-1] == "printf ok"

    monkeypatch.setattr(
        bot,
        "run_locked_command",
        lambda *a, **k: calls.append((a, k)) or CommandResult(),
    )
    bot.streamworks_cli_locked("hosts-block", timeout=8)
    assert "hosts-block" in calls[-1][0][1]
    assert bot._command_output(
        CommandResult(timed_out=True, returncode=124)
    ).startswith("comando excedeu")
    assert bot._command_output(CommandResult()) == "sem saída"
    line = '{"line": "a|https://u:senha@h.test/l?pass=senha|g"}'
    shown = bot._command_output(CommandResult(stdout=line), limit=30)
    assert "senha" not in shown and shown.endswith('?pass=***|g"}')


@pytest.mark.parametrize(
    ("command", "ok_json", "needle"),
    [
        ("quarantine", '{"sources": [{"name": "foo"}]}', "foo"),
        ("hosts", '{"hosts": [{"host": "bad.test"}]}', "bad.test"),
    ],
)
def test_locked_commands_busy_failure_and_success(
    bot, monkeypatch, command, ok_json, needle
) -> None:
    function = getattr(bot, f"cmd_{command}")
    monkeypatch.setattr(
        bot, "streamworks_cli_locked", lambda *_a: CommandResult(busy=True)
    )
    assert "Pipeline rodando" in function()[0]
    monkeypatch.setattr(
        bot,
        "streamworks_cli_locked",
        lambda *_a: CommandResult(returncode=7, stderr="falhou"),
    )
    assert "rc=7" in function()[0]
    # F3: sucesso agora devolve texto + botões inline por candidata/host.
    monkeypatch.setattr(
        bot, "streamworks_cli_locked", lambda *_a: CommandResult(stdout=ok_json)
    )
    text, buttons = function()
    assert needle in text and buttons and needle in buttons[0][0]["callback_data"]


def test_catalog_busy_failed_and_invalid_gate(bot, monkeypatch) -> None:
    monkeypatch.setattr(bot, "pipeline_running", lambda: True)
    assert "gate de cutover fica para depois" in bot.cmd_catalog()

    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    monkeypatch.setattr(
        bot, "run_command", lambda *_a, **_k: CommandResult(returncode=2)
    )
    assert "rc=2" in bot.cmd_catalog()
    monkeypatch.setattr(
        bot, "run_command", lambda *_a, **_k: CommandResult(stdout="não-json")
    )
    assert "indisponível agora" in bot.cmd_catalog()


def test_main_processes_authorized_commands_and_ignores_other_chats(
    bot, monkeypatch, capsys
) -> None:
    responses = iter(
        [
            {
                "result": [
                    {
                        "update_id": 4,
                        "message": {"chat": {"id": 999}, "text": "/status"},
                    },
                    {
                        "update_id": 5,
                        "message": {"chat": {"id": 123}, "text": "/count"},
                    },
                ]
            }
        ]
    )
    sent = []

    def api_call(method, *_args, **_kwargs):
        if method == "setMyCommands":
            return {"ok": True}
        try:
            return next(responses)
        except StopIteration:
            raise KeyboardInterrupt

    monkeypatch.setattr(bot, "api_call", api_call)
    monkeypatch.setattr(bot, "send", lambda text, buttons=None: sent.append(text))
    monkeypatch.setattr(bot, "functional_count", lambda: 12)
    with pytest.raises(KeyboardInterrupt):
        bot.main()
    assert "12 streams" in sent[0]
    assert bot.OFFSET_FILE.read_text() == "6"
    assert "ignorado: chat 999" in capsys.readouterr().out


def test_status_with_log_disk_and_lock_fallback(bot, monkeypatch) -> None:
    bot.PIPELINE_LOCK = bot.ROOT  # abrir diretório como arquivo força fallback pgrep
    monkeypatch.setattr(
        bot.subprocess,
        "run",
        lambda *_a, **_k: type("Proc", (), {"returncode": 0})(),
    )
    assert bot.pipeline_running() is True

    log = bot.today_log()
    log.write_text("linha recente\n", encoding="utf-8")
    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    monkeypatch.setattr(
        bot, "sh", lambda command, **_k: CommandResult(stdout=f"out:{command}")
    )
    status = bot.cmd_status()
    assert "Último log" in status
    assert "linha" not in status  # conteúdo vem do comando simulado
    assert ":" in bot._mtime_label(log)
    bot.DISPLAY_ZONE = bot.ZoneInfo("UTC")
    assert " / " in bot._mtime_label(log)
    disk = bot.cmd_disk()
    assert "df -h" in disk and "du -sh" in disk


def test_routing_all_operational_commands(bot, monkeypatch) -> None:
    original_sources = bot.cmd_sources
    commands = {
        "/count": "count",
        "/sources": "sources",
        "/catalog": "catalog",
        "/quarantine": "quarantine",
        "/hosts": "hosts",
        "/blockhosts": "blockhosts",
        "/report": "report",
    }
    for command, value in commands.items():
        # /quarantine e /hosts já devolvem tupla; os demais são embrulhados por handle.
        if command in ("/quarantine", "/hosts"):
            monkeypatch.setattr(
                bot, f"cmd_{command[1:]}", lambda value=value: (value, None)
            )
        else:
            monkeypatch.setattr(bot, f"cmd_{command[1:]}", lambda value=value: value)
        assert bot.handle(command) == (value, None)
    assert bot._active_chain_count({"mode": "active"}) == 0
    bot.SOURCES_TXT.parent.mkdir(parents=True, exist_ok=True)
    bot.SOURCES_TXT.write_text("comentário sem separador\n", encoding="utf-8")
    assert "Ativas explícitas: 0" in original_sources()


def test_main_recovers_from_command_and_poll_errors(bot, monkeypatch, capsys) -> None:
    calls = 0

    def api_call(method, *_args, **_kwargs):
        nonlocal calls
        if method == "setMyCommands":
            return {}
        calls += 1
        if calls == 1:
            return {
                "result": [
                    {
                        "update_id": 1,
                        "message": {"chat": {"id": 123}, "text": "/status"},
                    }
                ]
            }
        if calls == 2:
            raise bot.urllib.error.URLError("offline")
        raise KeyboardInterrupt

    sent = []

    def send(text, buttons=None):
        if not sent:
            sent.append("primeira falhou")
            raise RuntimeError("comando falhou")
        sent.append(text)

    monkeypatch.setattr(bot, "api_call", api_call)
    monkeypatch.setattr(bot, "send", send)
    monkeypatch.setattr(bot.random, "uniform", lambda _low, _high: 0.0)
    monkeypatch.setattr(bot.time, "sleep", lambda _seconds: None)
    with pytest.raises(KeyboardInterrupt):
        bot.main()
    assert any("Erro ao executar /status" in item for item in sent)
    assert "poll falhou" in capsys.readouterr().out


def test_poll_retry_delay_is_exponential_capped_and_jittered(bot, monkeypatch) -> None:
    monkeypatch.setattr(bot, "POLL_RETRY_BASE_SECONDS", 5.0)
    monkeypatch.setattr(bot, "POLL_RETRY_MAX_SECONDS", 20.0)
    monkeypatch.setattr(bot.random, "uniform", lambda _low, high: high)

    assert bot._poll_retry_delay(1) == 6.0
    assert bot._poll_retry_delay(2) == 12.0
    assert bot._poll_retry_delay(9) == 24.0


def test_progress_send_failure_does_not_consume_notification_window(
    bot, monkeypatch
) -> None:
    monkeypatch.setattr(bot, "pipeline_running", lambda: True)
    monkeypatch.setattr(bot, "_run_progress", lambda: ("progresso", "fetch:1:10"))
    monkeypatch.setattr(bot.time, "time", lambda: 1000.0)
    monkeypatch.setattr(
        bot, "send", lambda _text, **_k: (_ for _ in ()).throw(TimeoutError())
    )
    bot.LAST_PROGRESS_NOTIFICATION = 0.0
    bot.LAST_PROGRESS_SIGNATURE = ""

    with pytest.raises(TimeoutError):
        bot.maybe_send_progress_update()

    assert bot.LAST_PROGRESS_NOTIFICATION == 0.0
    assert bot.LAST_PROGRESS_SIGNATURE == ""


def test_progress_uses_queue_start_when_locked_cron_appends_to_log(
    bot, monkeypatch, tmp_path: Path
) -> None:
    queue = tmp_path / "data" / "pipeline-queue"
    queue.mkdir(parents=True)
    (queue / "current.json").write_text(
        json.dumps(
            {
                "id": "run-active",
                "kind": "daily",
                "preset": "sweet-daily",
                "status": "running",
                "started_at": "2026-09-14T03:07:21+00:00",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "logs" / "pipeline-2026-09-14.log").write_text(
        "início: 2026-09-14T00:07:21-03:00 | preset=sweet-daily\n"
        "validate: 30000/39830 (75.3%) valid=5000 invalid=25000\n"
        "início: 2026-09-14T02:00:01-03:00 | preset=sweet-daily\n"
        "fim: 2026-09-14T02:00:03-03:00 | status: skipped_lock\n"
        "validate: 32000/39830 (80.3%) valid=5500 invalid=26500\n",
        encoding="utf-8",
    )

    states = tmp_path / "data/run-state"
    states.mkdir(parents=True)
    (states / "run-run-active.json").write_text(
        json.dumps(
            {
                "run_id": "run-active",
                "status": "running",
                "attempt": 0,
                "log": str(tmp_path / "logs/pipeline-2026-09-14.log"),
            }
        )
    )

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime(2026, 9, 14, 5, 15, 21, tzinfo=timezone.utc)
            return value.astimezone(tz) if tz else value

    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    message, _signature = bot._run_progress()

    assert "Run: run-active" in message
    assert "Tempo total: 2h08m" in message
    assert "32.000/39.830" in message


def test_direct_bot_send_is_audited(bot, monkeypatch, tmp_path: Path) -> None:
    audit = tmp_path / "telegram-sent.log"
    monkeypatch.setattr(bot, "TELEGRAM_SENT_LOG", audit)
    monkeypatch.setattr(bot, "api_call", lambda *_args, **_kwargs: {"ok": True})

    bot.send("linha 1\nlinha 2")

    text = audit.read_text(encoding="utf-8")
    assert "aceito bot: linha 1 linha 2" in text


def test_direct_bot_send_and_edit_keep_the_full_text(bot, monkeypatch) -> None:
    """AUD-48: o envio direto do bot também grava o texto completo."""
    monkeypatch.setattr(
        bot,
        "api_call",
        lambda *_args, **_kwargs: {"ok": True, "result": {"message_id": 42}},
    )
    body = "linha 1\n" + "y" * 1500

    assert bot.send(body) == 42
    assert bot.edit(42, body + "\nfim") is True

    lines = bot.TELEGRAM_MESSAGES_LOG.read_text(encoding="utf-8").splitlines()
    sent, edited = (json.loads(line) for line in lines)
    assert sent["text"] == body
    assert sent["id"] == 42
    assert "edited" not in sent
    assert edited["text"] == body + "\nfim"
    assert edited["edited"] is True
    assert bot.TELEGRAM_MESSAGES_LOG.stat().st_mode & 0o777 == 0o600


def test_handle_callback_routes_block_and_quarantine(bot, monkeypatch) -> None:
    # F3: botões inline chamam apply direto, sem shell no contêiner.
    calls = []
    monkeypatch.setattr(
        bot,
        "streamworks_cli_locked",
        lambda *a: calls.append(a) or CommandResult(stdout="ok"),
    )
    assert "bloqueado" in bot.handle_callback("blk:jmp2.uk")[0]
    assert calls[-1] == ("hosts-block", "--host", "jmp2.uk", "--apply")
    assert "quarentena" in bot.handle_callback("qnt:foo")[0]
    assert calls[-1] == ("quarantine-check", "--source", "foo", "--apply")
    assert "inválida" in bot.handle_callback("blk:")[0]
    assert "desconhecida" in bot.handle_callback("zzz:x")[0]
    monkeypatch.setattr(
        bot, "streamworks_cli_locked", lambda *a: CommandResult(busy=True)
    )
    assert "Pipeline rodando" in bot.handle_callback("blk:x")[0]


def _enrich_state(bot, **state) -> None:
    bot.VOD_ENRICH_STATE.parent.mkdir(parents=True, exist_ok=True)
    bot.VOD_ENRICH_STATE.write_text(json.dumps(state), encoding="utf-8")


def test_enrich_command_validates_and_enqueues(bot, monkeypatch) -> None:
    assert "Uso: /enrich" in bot.cmd_enrich("xpto")
    monkeypatch.delenv("TMDB_API_TOKEN", raising=False)
    assert "TMDB_API_TOKEN ausente" in bot.cmd_enrich()

    monkeypatch.setenv("TMDB_API_TOKEN", "tok")
    reply = bot.cmd_enrich("all series")
    assert "todos · series" in reply
    job = json.loads(bot.PIPELINE_QUEUE_STATE.read_text(encoding="utf-8"))
    assert (job["kind"], job["budget"], job["media"]) == ("vod-enrich", 0, "series")

    # Com o job na fila, o progresso vem do estado do enrich, não do log linear.
    assert "Já existe uma execução ativa" in bot.handle("/enrich 50")[0]
    assert "aguardando o runner" in bot._run_progress()[0]
    job["status"] = "running"
    bot.PIPELINE_QUEUE_STATE.write_text(json.dumps(job), encoding="utf-8")
    _enrich_state(bot, status="running", last_log="vod-enrich movie: 250/900")
    message, signature = bot._run_progress()
    assert "Etapa: vod-enrich movie: 250/900" in message
    assert signature.endswith("250/900")

    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    assert "pendente ou em execução" in bot.cmd_enrich("120 movie")


def test_vodstatus_shows_metadata_coverage_and_last_enrich(bot, monkeypatch) -> None:
    monkeypatch.setattr(
        bot,
        "metadata_coverage",
        lambda _path: {
            "movie": {"found": 1200, "miss": 30, "omdb_pending": 4},
            "series": {"found": 80, "miss": 2, "omdb_pending": 0},
        },
    )
    _enrich_state(
        bot,
        status="completed",
        summary={"found": 5, "miss": 1, "skipped": 10, "errors": 0},
        catalog={"movie": {"found": 1200, "missing": 30, "aside": 7}},
    )
    text = bot.cmd_vodstatus()
    assert "Filmes: 1.200 com ficha · 30 sem ficha · 7 fora do TMDB" in text
    assert "Notas IMDb pendentes (cota OMDb): 4" in text
    assert "Último enrich: 5 encontrados · 1 sem correspondência" in text

    _enrich_state(bot, status="running")
    assert "🔄 vod-enrich: iniciando…" in bot.cmd_vodstatus()
    _enrich_state(bot, status="failed", error="HTTPError: 401")
    assert "Último enrich falhou: HTTPError: 401" in bot.cmd_vodstatus()
    monkeypatch.setattr(bot, "metadata_coverage", lambda _path: {})
    assert "Fichas" not in bot.cmd_vodstatus()


def test_enrich_completion_is_notified_once(bot) -> None:
    outbox = bot.ROOT / "data" / "telegram-outbox"
    bot.maybe_notify_enrich()
    _enrich_state(bot, status="running")
    bot.maybe_notify_enrich()
    _enrich_state(bot, status="completed", finished_at="não é data")
    bot.maybe_notify_enrich()
    _enrich_state(bot, status="completed", finished_at="2020-01-01T00:00:00+00:00")
    bot.maybe_notify_enrich()
    assert not list(outbox.glob("*.json"))

    now = datetime.now(timezone.utc).isoformat()
    _enrich_state(
        bot,
        status="completed",
        finished_at=now,
        summary={"found": 7, "miss": 2, "skipped": 0, "errors": 1},
        omdb_exhausted=True,
    )
    bot.maybe_notify_enrich()
    bot.maybe_notify_enrich()
    items = [json.loads(p.read_text()) for p in outbox.glob("*.json")]
    assert len(items) == 1
    assert "Fichas do Cinema atualizadas" in items[0]["text"]
    assert "7 encontrados" in items[0]["text"]
    assert "Cota diária do OMDb esgotada" in items[0]["text"]

    _enrich_state(bot, status="failed", finished_at=now + "x", error="<Erro>")
    bot.VOD_ENRICH_STATE.write_text(
        json.dumps({"status": "failed", "finished_at": now, "error": "<boom>"}),
        encoding="utf-8",
    )
    for item in outbox.glob("*.json"):
        item.unlink()
    (outbox / ".delivered.json").unlink(missing_ok=True)
    bot.maybe_notify_enrich()
    failed = [json.loads(p.read_text()) for p in outbox.glob("*.json")]
    assert "vod-enrich falhou" in failed[0]["text"]
    assert "&lt;boom&gt;" in failed[0]["text"]


def test_vault_command_reports_states_and_schedules_retest(bot, monkeypatch) -> None:
    from iptv_vault import StreamVault

    assert "Cofre ainda não criado" in bot.cmd_vault()
    data = bot.ROOT / "data"
    with StreamVault(data / "stream_vault.db") as vault:
        vault.record([("k", True, "functional")])
    (data / "vault").mkdir()
    (data / "vault" / "vault.m3u").write_text(
        '#EXTINF:-1 iptv-vault-origin="fraca",X\nhttp://x/1\n', encoding="utf-8"
    )
    text = bot.handle("/vault")[0]
    assert "Ouro: 1" in text and "fraca: 1" in text

    assert "Use /vault retest" in bot.cmd_vault("retest")
    calls = []

    def cli(*args, **_kw):
        calls.append(args)
        return CommandResult(stdout='{"woken": 3}')

    monkeypatch.setattr(bot, "streamworks_cli_locked", cli)
    assert "3 rejeitos" in bot.cmd_vault("retest all")
    assert calls[-1] == ("vault", "retest", "--all")
    bot.cmd_vault("retest dead.example")
    assert calls[-1] == ("vault", "retest", "--host", "dead.example")
    monkeypatch.setattr(
        bot, "streamworks_cli_locked", lambda *_a, **_k: CommandResult(busy=True)
    )
    assert "Pipeline rodando" in bot.cmd_vault("retest all")
    monkeypatch.setattr(
        bot,
        "streamworks_cli_locked",
        lambda *_a, **_k: CommandResult(returncode=1, stderr="erro"),
    )
    assert "não agendado" in bot.cmd_vault("retest all")


def test_trigger_and_full_without_preset_offer_buttons(bot, monkeypatch) -> None:
    requests = []

    def enqueue(_root, kind, preset, *, force=False):
        requests.append((kind, preset, force))
        return {"id": "job-1", "status": "pending"}

    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    monkeypatch.setattr(bot, "enqueue_job", enqueue)
    monkeypatch.setenv("IPTV_PRESET_WORKERS_VPN", "56")

    text, rows = bot.handle("/trigger")
    assert "escolha o preset" in text and not requests
    flat = [button for row in rows for button in row]
    assert flat[0] == {"text": "⭐ sweet-full", "callback_data": "run:daily:sweet-full"}
    assert len(flat) == len(bot.PRESETS)
    assert all(len(b["callback_data"].encode()) <= 64 for b in flat)

    text, rows = bot.handle("/full")
    assert "56 workers com VPN" in text
    assert rows[0][0]["callback_data"] == "run:full:sweet-full"

    reply, buttons = bot.handle_callback("run:daily:thorough")
    assert "enfileirado" in reply and buttons is None
    assert requests[-1] == ("daily", "thorough", False)
    reply, _ = bot.handle_callback("run:full:sweet-full")
    assert "56 workers com VPN" in reply
    assert requests[-1] == ("full", "sweet-full", False)
    assert "inválida" in bot.handle_callback("run:weekly:fast")[0]
    assert bot.handle("/trigger fast")[1] is None
    assert requests[-1] == ("daily", "fast", False)

    monkeypatch.setattr(bot, "cmd_status", lambda: "status")
    assert bot.handle_callback("cmd:status") == ("status", bot.STATUS_BUTTONS)
    assert "⭐ sweet-full" in bot.cmd_presets()


def test_agenda_reads_cron_and_orders_next_runs(bot) -> None:
    bot.CRON_FILE = bot.ROOT / "streamworks.cron"
    assert "indisponível" in bot.cmd_agenda()
    bot.CRON_FILE.write_text(
        "CRON_TZ=America/Sao_Paulo\n"
        "# 0 1 * * * streamworks watchdog.sh\n"
        "0 2,14 * * * streamworks X=1 /opt/streamworks/tools/ci/run_pipeline_remote.sh\n"
        "30 6 * * 6 streamworks /opt/streamworks/tools/ci/run_full_validation_remote.sh\n"
        "* * * * * streamworks /opt/streamworks/tools/ci/publish_status.py\n",
        encoding="utf-8",
    )
    # Sexta 25/09/2026 15:00: próximos são 02:00 e 14:00 de sábado e a full 06:30.
    now = datetime(2026, 9, 25, 15, 0, tzinfo=bot.PIPELINE_ZONE)
    assert bot.next_scheduled_runs(limit=3, now=now) == [
        "sáb 26/09 02:00 — 🚀 pipeline diário",
        "sáb 26/09 06:30 — 🧪 full-validation",
        "sáb 26/09 14:00 — 🚀 pipeline diário",
    ]
    assert "Próximas execuções" in bot.cmd_agenda()
    assert bot.handle("/agenda")[0].startswith("🗓️")


def test_progress_follows_logos_after_second_pass(bot) -> None:
    log = bot.ROOT / "logs" / "full-validation-runner-logos.log"
    log.write_text(
        "started_at=2026-09-25T15:09:59-03:00\npreset=sweet-full\n"
        "[info] validate: iniciando segunda passagem tardia candidatos=100 "
        "timeout=24s workers=32 eta_max_s=6235\n"
        "[info] validate: segunda passagem 5/100 (5.0%) recuperados=4\n",
        encoding="utf-8",
    )
    message, _ = bot._run_progress()
    assert "ETA máx desta etapa" in message
    with log.open("a", encoding="utf-8") as handle:
        handle.write(
            "[info] validate: segunda passagem 99/100 (99.0%) recuperados=60\n"
        )
    assert "ETA máx" not in bot._run_progress()[0]
    with log.open("a", encoding="utf-8") as handle:
        handle.write("[info] logos: 1500/10301 (14.6%)\n")
    message, signature = bot._run_progress()
    assert "Etapa atual: logos — 1.500/10.301 (14,6%)" in message
    assert bot._progress_position(signature) == ("logos", 1500, 10301)


def test_closing_old_daily_does_not_silence_running_full(bot) -> None:
    states = bot.ROOT / "data" / "run-state"
    states.mkdir(parents=True)
    (states / "latest-full.json").write_text(
        json.dumps({"status": "running", "updated_at": "2026-09-29T22:43:21+00:00"}),
        encoding="utf-8",
    )
    # Órfão fechado depois do início da full: ``updated_at`` mais novo.
    (states / "latest-daily.json").write_text(
        json.dumps(
            {"status": "interrupted", "updated_at": "2026-09-30T00:13:24+00:00"}
        ),
        encoding="utf-8",
    )

    assert bot._terminal_run_observed() is False

    (states / "latest-full.json").write_text(
        json.dumps({"status": "completed", "updated_at": "2026-09-30T03:00:00+00:00"}),
        encoding="utf-8",
    )
    assert bot._terminal_run_observed() is True


@pytest.mark.parametrize(
    ("stage", "expected"),
    [
        ("merge.catalog_persist", "persistência do merge"),
        ("validate.probes", "Etapa atual: fetch"),
    ],
)
def test_cron_run_uses_checkpoint_outside_validation(bot, stage, expected):
    """Daily do cron não passa pela fila; merge parecia "fetch 100%" parado."""
    state = bot.ROOT / "data/run-state/latest-daily.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"run_id": "cron-run", "status": "running"}))
    progress = bot.ROOT / "data/run-progress/cron-run.json"
    progress.parent.mkdir(parents=True)
    progress.write_text(
        json.dumps(
            {
                "run_id": "cron-run",
                "status": "running",
                "stage": stage,
                "phase_id": "phase",
                "heartbeat_at": datetime.now(timezone.utc).isoformat(),
                "completed": 10,
                "total": 20,
            }
        )
    )
    log = bot.ROOT / "logs/pipeline-2026-10-17.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("início: 2026-10-17 00:00:02 -03\n[info] fetch: 5/5 (100.0%)\n")

    message, _signature = bot._run_progress()

    assert expected in message


def test_unknown_command_echoes_what_was_typed(bot):
    text, _buttons = bot.handle("/statsu agora")
    assert "/statsu" in text


def test_degraded_performance_line_names_the_cause(bot):
    line = bot._performance_line(
        {
            "stats": {
                "performance": {
                    "status": "degraded",
                    "vs_baseline": {"valid_delta_pct": 15.5},
                    "alerts": [{"message": "3/1763 fontes falharam no fetch"}],
                }
            }
        }
    )
    assert "+15,5%" in line
    assert "Motivo: 3/1763 fontes falharam no fetch" in line


def test_performance_line_keeps_config_change_out_of_the_causes(bot):
    """AUD-44: fontes que mudaram de propósito são contexto, não motivo."""
    # O pipeline grava a contagem com o run atual: 2º daily da config nova.
    context = (
        "configuração de fontes mudou: pool -74,0% e válidos -59,1% vs mediana; "
        "baseline nova em formação (2/3 runs)"
    )
    alerts = [
        {"level": "info", "code": "config_changed", "message": context},
        {"level": "warning", "message": "12/175 fontes falharam no fetch"},
    ]
    degraded = bot._performance_line(
        {"stats": {"performance": {"status": "degraded", "alerts": alerts}}}
    )
    warming = bot._performance_line(
        {"stats": {"performance": {"status": "warming_up", "alerts": alerts[:1]}}}
    )

    assert "Motivo: 12/175 fontes falharam no fetch" in degraded
    assert context not in degraded.split("Contexto:")[0]
    assert f"Contexto: {context}" in degraded
    assert "baseline em formação" in warming
    assert "Motivo" not in warming
    assert f"Contexto: {context}" in warming


_OPEN_HTTP_ERRORS: list = []


@pytest.fixture(autouse=True)
def _close_http_errors():
    """HTTPError mantém a resposta aberta; o Python 3.14 avisa ResourceWarning."""
    yield
    while _OPEN_HTTP_ERRORS:
        _OPEN_HTTP_ERRORS.pop().close()


def _http_error(bot, code: int, body: bytes = b"", headers: dict | None = None):
    import email.message

    message = email.message.Message()
    for key, value in (headers or {}).items():
        message[key] = value
    error = bot.urllib.error.HTTPError(
        "https://api.telegram.org/botX/getUpdates",
        code,
        "erro",
        message,
        io.BytesIO(body),
    )
    _OPEN_HTTP_ERRORS.append(error)
    return error


def test_retry_after_prefers_telegram_body_then_header_and_caps(
    bot, monkeypatch
) -> None:
    body = json.dumps({"parameters": {"retry_after": 42}}).encode()
    assert bot._retry_after_seconds(_http_error(bot, 429, body)) == 42.0
    assert (
        bot._retry_after_seconds(
            _http_error(bot, 429, b"nao-json", {"Retry-After": "17"})
        )
        == 17.0
    )
    monkeypatch.setattr(bot, "POLL_RETRY_AFTER_MAX_SECONDS", 60.0)
    huge = json.dumps({"parameters": {"retry_after": 99999}}).encode()
    assert bot._retry_after_seconds(_http_error(bot, 429, huge)) == 60.0
    assert bot._retry_after_seconds(_http_error(bot, 429, b"{}")) == 0.0
    assert bot._retry_after_seconds(_http_error(bot, 502)) == 0.0
    assert bot._retry_after_seconds(TimeoutError()) == 0.0


def test_poll_error_class_is_closed_set(bot) -> None:
    assert bot._poll_error_class(_http_error(bot, 429)) == "http_429"
    assert bot._poll_error_class(_http_error(bot, 502)) == "http_5xx"
    assert bot._poll_error_class(_http_error(bot, 401)) == "http_4xx"
    assert bot._poll_error_class(json.JSONDecodeError("x", "y", 0)) == "invalid_json"
    assert bot._poll_error_class(TimeoutError()) == "timeout"
    assert bot._poll_error_class(bot.urllib.error.URLError(TimeoutError())) == "timeout"
    assert bot._poll_error_class(bot.urllib.error.URLError("unreachable")) == "network"


def test_poll_health_aggregates_failures_and_recovery(bot, monkeypatch) -> None:
    monkeypatch.setattr(bot, "POLL_RETRY_ALERT_FAILURES", 2)
    monkeypatch.setattr(bot.random, "uniform", lambda _low, _high: 0.0)
    health: dict = {}
    body = json.dumps({"parameters": {"retry_after": 900}}).encode()

    first = bot.record_poll_failure(health, bot.urllib.error.URLError("dns"), 1)
    assert first == bot._poll_retry_delay(1)
    assert health["status"] == "degraded" and health["last_error_class"] == "network"
    second = bot.record_poll_failure(health, _http_error(bot, 429, body), 2)
    assert second == 900.0
    stored = json.loads(bot.TELEGRAM_HEALTH_FILE.read_text(encoding="utf-8"))
    assert stored["status"] == "outage"
    assert stored["total_retries"] == 2 and stored["last_retry_after"] == 900.0
    assert "outage_since" in stored and "token" not in json.dumps(stored).lower()

    bot.record_poll_recovery(health, 2)
    stored = json.loads(bot.TELEGRAM_HEALTH_FILE.read_text(encoding="utf-8"))
    assert stored["status"] == "ok" and stored["consecutive_failures"] == 0
    assert stored["last_recovered_after"] == 2 and "outage_since" not in stored
    assert stored["total_retries"] == 2


def test_poll_health_write_failure_is_not_fatal(bot, monkeypatch, capsys) -> None:
    blocker = bot.ROOT / "arquivo-no-lugar-do-diretorio"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(bot, "TELEGRAM_HEALTH_FILE", blocker / "health.json")
    bot._write_poll_health({"status": "ok"})
    assert "não gravada" in capsys.readouterr().out
    bot.TELEGRAM_HEALTH_FILE = bot.ROOT / "ausente.json"
    assert bot._read_poll_health() == {}
    bot.TELEGRAM_HEALTH_FILE.write_text("[]", encoding="utf-8")
    assert bot._read_poll_health() == {}


def test_alternative_channel_posts_only_when_configured(
    bot, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(bot, "ALERT_WEBHOOK_URL", "")
    assert bot._alert_alternative_channel("x", "outage") is False

    posted: list = []

    class Response:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def urlopen(request, timeout):
        posted.append((request.full_url, json.loads(request.data), timeout))
        return Response()

    monkeypatch.setattr(bot, "ALERT_WEBHOOK_URL", "https://ntfy.example/streamworks")
    monkeypatch.setattr(bot.urllib.request, "urlopen", urlopen)
    assert bot._alert_alternative_channel("Telegram caiu", "outage") is True
    assert posted[0][1] == {
        "text": "Telegram caiu",
        "source": "streamworks",
        "status": "outage",
    }

    def broken(_request, timeout):
        raise bot.urllib.error.URLError("offline")

    monkeypatch.setattr(bot.urllib.request, "urlopen", broken)
    assert bot._alert_alternative_channel("x", "outage") is False
    assert "canal alternativo falhou" in capsys.readouterr().out


def test_main_alerts_once_and_recovers_with_health(bot, monkeypatch, capsys) -> None:
    monkeypatch.setattr(bot, "POLL_RETRY_ALERT_FAILURES", 2)
    calls = 0

    def api_call(method, *_args, **_kwargs):
        nonlocal calls
        if method == "setMyCommands":
            return {}
        calls += 1
        if calls <= 3:
            raise bot.urllib.error.URLError("offline")
        if calls == 4:
            return {"result": []}
        raise KeyboardInterrupt

    alerts: list = []
    monkeypatch.setattr(bot, "api_call", api_call)
    monkeypatch.setattr(
        bot, "_alert_alternative_channel", lambda text, status: alerts.append(status)
    )
    monkeypatch.setattr(bot.random, "uniform", lambda _low, _high: 0.0)
    monkeypatch.setattr(bot.time, "sleep", lambda _seconds: None)
    bot.TELEGRAM_HEALTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    bot.TELEGRAM_HEALTH_FILE.write_text(
        json.dumps({"status": "outage", "consecutive_failures": 4}), encoding="utf-8"
    )

    with pytest.raises(KeyboardInterrupt):
        bot.main()

    assert alerts == ["outage", "recovered"]
    stored = json.loads(bot.TELEGRAM_HEALTH_FILE.read_text(encoding="utf-8"))
    assert stored["status"] == "ok" and stored["last_recovered_after"] == 3
    output = capsys.readouterr().out
    assert output.count("Telegram indisponível") == 1
    assert "poll falhou (network, 3x)" in output


def test_progress_edits_one_message_per_run(bot, monkeypatch) -> None:
    clock = {"now": 10_000.0}
    progress = {"value": ("etapa 1", "fetch:1:10")}
    calls: list[tuple[str, dict]] = []

    def api_call(method, payload, timeout=60):
        calls.append((method, payload))
        return {"ok": True, "result": {"message_id": 77}}

    monkeypatch.setattr(bot, "api_call", api_call)
    monkeypatch.setattr(bot, "pipeline_running", lambda: True)
    monkeypatch.setattr(bot, "_terminal_run_observed", lambda: False)
    monkeypatch.setattr(bot, "_run_progress", lambda: progress["value"])
    monkeypatch.setattr(bot, "_progress_run_key", lambda: "run:a")
    monkeypatch.setattr(bot.time, "time", lambda: clock["now"])

    bot.maybe_send_progress_update()
    assert calls[-1][0] == "sendMessage"
    assert "disable_notification" not in calls[-1][1]
    assert "Atualizado às" in calls[-1][1]["text"]

    clock["now"] += bot.PROGRESS_NOTIFY_SECONDS
    progress["value"] = ("etapa 2", "fetch:5:10")
    bot.maybe_send_progress_update()
    assert calls[-1][0] == "editMessageText"
    assert calls[-1][1]["message_id"] == 77 and "etapa 2" in calls[-1][1]["text"]
    assert len(calls) == 2  # nenhuma mensagem nova

    # O estado sobrevive a um restart do bot.
    bot.LAST_PROGRESS_MESSAGE_ID = 0
    bot._load_progress_state()
    assert bot.LAST_PROGRESS_MESSAGE_ID == 77
    assert bot.LAST_PROGRESS_MESSAGE_RUN == "run:a"

    # Travado por 30 min: aviso novo, com som, e o andamento seguinte abre
    # outra mensagem silenciosa em vez de sobrescrever o aviso.
    clock["now"] += 3 * bot.PROGRESS_NOTIFY_SECONDS
    bot.maybe_send_progress_update()
    assert calls[-1][0] == "sendMessage"
    assert "sem novo avanço" in calls[-1][1]["text"]
    assert "disable_notification" not in calls[-1][1]
    clock["now"] += bot.PROGRESS_NOTIFY_SECONDS
    progress["value"] = ("etapa 3", "fetch:9:10")
    bot.maybe_send_progress_update()
    assert calls[-1][0] == "sendMessage" and "etapa 3" in calls[-1][1]["text"]

    # Run novo: mensagem nova e com som.
    monkeypatch.setattr(bot, "_progress_run_key", lambda: "run:b")
    clock["now"] += bot.PROGRESS_NOTIFY_SECONDS
    progress["value"] = ("outro run", "fetch:1:20")
    bot.maybe_send_progress_update()
    assert calls[-1][0] == "sendMessage"
    assert "disable_notification" not in calls[-1][1]


def test_progress_falls_back_to_new_message_when_edit_is_refused(
    bot, monkeypatch
) -> None:
    calls: list[str] = []

    def api_call(method, payload, timeout=60):
        calls.append(method)
        if method == "editMessageText":
            raise bot.urllib.error.HTTPError("u", 400, "Bad Request", None, None)
        return {"ok": True, "result": {"message_id": 91}}

    monkeypatch.setattr(bot, "api_call", api_call)
    monkeypatch.setattr(bot, "pipeline_running", lambda: True)
    monkeypatch.setattr(bot, "_terminal_run_observed", lambda: False)
    monkeypatch.setattr(bot, "_run_progress", lambda: ("etapa", "fetch:2:10"))
    monkeypatch.setattr(bot, "_progress_run_key", lambda: "run:a")
    bot.LAST_PROGRESS_NOTIFICATION = 0.0
    bot.LAST_PROGRESS_SIGNATURE = ""
    bot.LAST_PROGRESS_MESSAGE_ID = 5
    bot.LAST_PROGRESS_MESSAGE_RUN = "run:a"

    bot.maybe_send_progress_update()

    assert calls == ["editMessageText", "sendMessage"]
    assert bot.LAST_PROGRESS_MESSAGE_ID == 91


def test_edit_reraises_server_errors_and_send_tolerates_odd_response(
    bot, monkeypatch
) -> None:
    def failing(method, payload, timeout=60):
        raise bot.urllib.error.HTTPError("u", 502, "Bad Gateway", None, None)

    monkeypatch.setattr(bot, "api_call", failing)
    with pytest.raises(bot.urllib.error.HTTPError):
        bot.edit(1, "x")
    monkeypatch.setattr(bot, "api_call", lambda *_a, **_k: {"ok": True})
    assert bot.send("x", silent=True) == 0


def test_progress_run_key_prefers_queue_then_pointers_then_log(bot) -> None:
    assert bot._progress_run_key() == ""
    log = bot.ROOT / "logs" / "pipeline-2026-12-06.log"
    log.write_text("x", encoding="utf-8")
    assert bot._progress_run_key() == "log:pipeline-2026-12-06.log"
    state = bot.ROOT / "data" / "run-state"
    state.mkdir(parents=True)
    (state / "latest-vod.json").write_text(
        json.dumps({"status": "running", "run_id": "v1"}), encoding="utf-8"
    )
    assert bot._progress_run_key() == "run:v1"
    (state / "latest-daily.json").write_text(
        json.dumps({"status": "running", "run_id": "d1"}), encoding="utf-8"
    )
    assert bot._progress_run_key() == "run:d1"
    bot.PIPELINE_QUEUE_STATE.parent.mkdir(parents=True)
    bot.PIPELINE_QUEUE_STATE.write_text(
        json.dumps({"id": "q1", "status": "pending"}), encoding="utf-8"
    )
    assert bot._progress_run_key() == "queue:q1"


def test_interrupted_run_is_closed_and_announced_once(bot, monkeypatch) -> None:
    monkeypatch.setattr(bot, "VOD_LOCK", bot.ROOT / "vod.lock")
    state = bot.ROOT / "data" / "run-state"
    state.mkdir(parents=True)
    old = "2026-12-06T15:00:04+00:00"
    payload = {
        "run_id": "vod-1",
        "kind": "vod",
        "status": "running",
        "started_at": old,
        "updated_at": old,
    }
    (state / "run-vod-1.json").write_text(json.dumps(payload), encoding="utf-8")
    (state / "latest-vod.json").write_text(json.dumps(payload), encoding="utf-8")
    # Recém-iniciado e com data ilegível ficam de fora.
    (state / "latest-daily.json").write_text(
        json.dumps(
            {
                "run_id": "d",
                "kind": "daily",
                "status": "running",
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
        ),
        encoding="utf-8",
    )
    (state / "latest-full.json").write_text(
        json.dumps({"run_id": "f", "status": "running", "started_at": "lixo"}),
        encoding="utf-8",
    )
    assert "interrompido (sem estado final)" in bot.cmd_vodstatus()
    queued: list[dict] = []
    monkeypatch.setattr(
        bot, "enqueue_outbox", lambda _root, **kwargs: queued.append(kwargs)
    )

    bot.LAST_ORPHAN_CHECK = 0.0
    bot.maybe_notify_interrupted()
    bot.maybe_notify_interrupted()  # dentro do intervalo: não confere de novo

    assert len(queued) == 1
    assert queued[0]["event_key"] == "interrupted:vod-1"
    assert "pipeline VOD interrompido" in queued[0]["text"]
    assert json.loads((state / "latest-vod.json").read_text())["status"] == (
        "interrupted"
    )
    assert "Último status: interrompido" in bot.cmd_vodstatus()
    assert json.loads((state / "latest-daily.json").read_text())["status"] == "running"


def test_interrupted_check_leaves_live_run_alone(bot, monkeypatch) -> None:
    lock = bot.ROOT / "vod.lock"
    monkeypatch.setattr(bot, "VOD_LOCK", lock)
    state = bot.ROOT / "data" / "run-state"
    state.mkdir(parents=True)
    payload = {
        "run_id": "vod-2",
        "kind": "vod",
        "status": "running",
        "started_at": "2026-12-06T15:00:04+00:00",
    }
    (state / "run-vod-2.json").write_text(json.dumps(payload), encoding="utf-8")
    (state / "latest-vod.json").write_text(json.dumps(payload), encoding="utf-8")
    queued: list[dict] = []
    monkeypatch.setattr(
        bot, "enqueue_outbox", lambda _root, **kwargs: queued.append(kwargs)
    )
    bot.LAST_ORPHAN_CHECK = 0.0
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        bot.maybe_notify_interrupted()
    assert queued == []
    assert json.loads((state / "latest-vod.json").read_text())["status"] == "running"


def test_agenda_prefers_fresh_systemd_snapshot(bot) -> None:
    bot.CRON_FILE = bot.ROOT / "streamworks.cron"
    bot.CRON_FILE.write_text(
        "0 0 * * * streamworks /opt/streamworks/tools/ci/run_pipeline_remote.sh\n",
        encoding="utf-8",
    )
    now = datetime(2026, 12, 6, 20, 30, tzinfo=bot.PIPELINE_ZONE)
    bot.SCHEDULE_FILE.parent.mkdir(parents=True)

    def snapshot(generated: str, daily: str = "2026-12-07T07:00:00+00:00") -> None:
        bot.SCHEDULE_FILE.write_text(
            json.dumps(
                {
                    "generated_at": generated,
                    "jobs": [
                        {"job": "daily", "next": daily},
                        {"job": "watchdog", "next": "2026-12-07T00:00:00+00:00"},
                        {"job": "publish", "next": "2026-12-06T23:35:00+00:00"},
                        {"job": "vod", "next": "2026-12-06T15:00:00+00:00"},
                        {"job": "full", "next": "lixo"},
                        {"job": "backup", "next": "2026-12-13T14:00:00"},
                        "lixo",
                    ],
                }
            ),
            encoding="utf-8",
        )

    snapshot("2026-12-06T23:25:00+00:00")
    # Só os jobs com rótulo, com data futura e fuso; em ordem.
    assert bot.next_scheduled_runs(limit=5, now=now) == [
        "dom 06/12 21:00 — 🩺 watchdog",
        "seg 07/12 04:00 — 🚀 pipeline diário",
    ]
    # cmd_agenda usa o relógio de verdade: o próximo disparo é relativo a ele.
    # Com as datas fixas acima, este teste passou a falhar em 2026-12-07.
    real_now = datetime.now(timezone.utc)
    snapshot(real_now.isoformat(), (real_now + timedelta(hours=3)).isoformat())
    agenda = bot.cmd_agenda()
    assert "timers do systemd" in agenda and "pipeline diário" in agenda

    # Snapshot velho ou ilegível: volta ao cron do contêiner.
    snapshot("2026-12-01T00:00:00+00:00")
    assert bot.next_scheduled_runs(limit=1, now=now) == [
        "seg 07/12 00:00 — 🚀 pipeline diário"
    ]
    assert "cron do contêiner" in bot.cmd_agenda()
    bot.SCHEDULE_FILE.write_text('{"generated_at": 5}', encoding="utf-8")
    assert bot._timer_runs(now) is None


def test_logs_keep_the_newest_lines_and_cap_the_request(bot, monkeypatch) -> None:
    bot.MANUAL_LOG.write_text("x\n", encoding="utf-8")
    commands: list[str] = []
    body = "\n".join(f"linha {i:04d} {'y' * 60}" for i in range(200))

    def sh(cmd, timeout=30):
        commands.append(cmd)
        return CommandResult(stdout=body)

    monkeypatch.setattr(bot, "sh", sh)
    monkeypatch.setattr(bot, "pipeline_running", lambda: False)

    reply = bot.cmd_logs("99999")

    assert f"tail -n {bot.LOGS_MAX_LINES} " in commands[0]
    assert "linha 0199" in reply and "linha 0000" not in reply
    assert len(reply) < 4000
    assert "últimas 20" in bot.cmd_logs("0")


def test_action_buttons_skip_names_that_do_not_fit_callback_data(
    bot, monkeypatch
) -> None:
    long_name = "br-" + "fonte-muito-longa-" * 5
    names = [long_name, "curta", *(f"f{i}" for i in range(10))]
    monkeypatch.setattr(
        bot,
        "streamworks_cli_locked",
        lambda *_a, **_k: CommandResult(
            stdout=json.dumps({"sources": [{"name": name} for name in names]})
        ),
    )

    text, buttons = bot.cmd_quarantine()

    data = [row[0]["callback_data"] for row in buttons]
    assert data[0] == "qnt:curta" and len(data) == 8
    assert all(len(item.encode()) <= 64 for item in data)
    assert long_name in text and "/quarantine apply" in text

    monkeypatch.setattr(
        bot,
        "streamworks_cli_locked",
        lambda *_a, **_k: CommandResult(
            stdout=json.dumps({"hosts": [{"host": "h" * 80}]})
        ),
    )
    text, buttons = bot.cmd_hosts()
    assert buttons is None and "/blockhosts" in text


def test_catalog_without_active_pointer_and_count_format(bot, monkeypatch) -> None:
    monkeypatch.setattr(bot, "pipeline_running", lambda: True)
    catalog = bot.cmd_catalog()
    assert "Ponteiro ativo: ausente" in catalog and "Modo:" not in catalog
    monkeypatch.setattr(bot, "functional_count", lambda: 135324)
    assert "135.324 streams funcionais (playlist de —)" in bot.cmd_count()


def test_stale_callback_toast_does_not_drop_the_reply(bot, monkeypatch) -> None:
    updates = iter(
        [
            {
                "result": [
                    {
                        "update_id": 1,
                        "callback_query": {
                            "id": "cb",
                            "data": "cmd:count",
                            "message": {"chat": {"id": 123}},
                        },
                    }
                ]
            }
        ]
    )

    def api_call(method, payload, timeout=60):
        if method == "getUpdates":
            try:
                return next(updates)
            except StopIteration:
                raise KeyboardInterrupt from None
        if method == "answerCallbackQuery":
            raise bot.urllib.error.HTTPError("u", 400, "query is too old", None, None)
        return {"ok": True, "result": {"message_id": 1}}

    sent: list[str] = []
    monkeypatch.setattr(bot, "api_call", api_call)
    monkeypatch.setattr(
        bot, "send", lambda text, buttons=None, **_k: sent.append(text) or 1
    )
    monkeypatch.setattr(bot, "drain_outbox", lambda *_a, **_k: 0)
    with pytest.raises(KeyboardInterrupt):
        bot.main()
    assert any("streams funcionais" in item for item in sent)


def test_schedule_snapshot_builds_and_writes(tmp_path: Path, monkeypatch) -> None:
    import schedule_snapshot

    now = datetime(2026, 12, 6, 23, 0, tzinfo=timezone.utc)
    timers = [
        {"unit": "streamworks-job@daily.timer", "next": 1796626800000000},
        {"unit": "streamworks-job@full.timer", "next": 0},
        {"unit": "streamworks-job@vod.timer", "next": None},
        {"unit": "outro.timer", "next": 1796626800000000},
        "lixo",
    ]
    built = schedule_snapshot.build(timers, now)
    assert built["jobs"] == [{"job": "daily", "next": "2026-12-07T07:00:00+00:00"}]
    assert built["generated_at"] == "2026-12-06T23:00:00+00:00"
    assert schedule_snapshot.build({"x": 1}, now)["jobs"] == []

    target = tmp_path / "schedule.json"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(timers)))
    assert schedule_snapshot.main(["x", str(target)]) == 0
    assert json.loads(target.read_text())["jobs"][0]["job"] == "daily"
    monkeypatch.setattr(sys, "stdin", io.StringIO("não é json"))
    assert schedule_snapshot.main(["x", str(target)]) == 1
    assert schedule_snapshot.main(["x"]) == 2


def test_scheduled_run_keeps_preset_and_elapsed_without_log_header(bot) -> None:
    # Cauda do log sem o cabeçalho: só as linhas de progresso.
    log = bot.ROOT / "logs" / "pipeline-2026-12-07.log"
    log.write_text(
        "[info] validate: 300/1000 (30.0%) valid=200 invalid=100 [ativos 50/400]\n",
        encoding="utf-8",
    )
    message, _ = bot._run_progress()
    assert "Preset: detectando…" in message and "Tempo total" not in message

    state = bot.ROOT / "data" / "run-state"
    state.mkdir(parents=True)
    started = datetime.now(timezone.utc) - timedelta(hours=2, minutes=5)
    (state / "latest-daily.json").write_text(
        json.dumps(
            {
                "run_id": "d1",
                "status": "running",
                "preset": "sweet-full",
                "started_at": started.isoformat(),
            }
        ),
        encoding="utf-8",
    )
    # Ponteiro de outro tipo não empresta os dados.
    (state / "latest-vod.json").write_text(
        json.dumps({"run_id": "v1", "status": "running", "preset": "vod"}),
        encoding="utf-8",
    )
    message, _ = bot._run_progress()
    assert "Preset: sweet-full" in message
    assert "Tempo total: 2h05m" in message

    vod_log = bot.ROOT / "logs" / "vod-runner-20261207-000000.log"
    vod_log.write_text("[info] validate: 1/2 (50.0%) valid=1 invalid=0\n")
    assert bot._running_pointer(vod_log)["run_id"] == "v1"
    full_log = bot.ROOT / "logs" / "full-validation-runner-x.log"
    assert bot._running_pointer(full_log) == {}


def test_runtime_workers_reload(bot, monkeypatch):
    import runtime_settings

    monkeypatch.setenv("IPTV_PRESET_WORKERS_VPN", "19")
    assert "19 workers com VPN" in bot._workers_label("sweet-full", "full")
    runtime_settings.save(bot.ROOT / "config", {"IPTV_PRESET_WORKERS_VPN": "29"})
    assert "29 workers com VPN" in bot._workers_label("sweet-full", "full")


def test_bot_rotates_and_reverts(bot, monkeypatch):
    import runtime_settings
    import secret_store

    config = bot.ROOT / "config"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "synthetic-base")
    runtime_settings.save(config, {"STREAMWORKS_PIPELINE_PRESET": "fast"})
    assert bot._daily_preset() == "fast"
    key = "TELEGRAM_BOT_TOKEN"
    secret_store.change(config, dict(action="set", key=key, value="synthetic-new"))
    assert bot._bot_token() == "synthetic-new"
    secret_store.change(config, dict(action="revoke", key=key))
    assert bot._bot_token() == "synthetic-base"
