"""Repro das notificações do full, sem rede nem estado de produção."""

import importlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import iptv_run_progress as progress
import pytest


@pytest.fixture
def bot(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n")
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools/ci"))
    sys.modules.pop("telegram_bot", None)
    module = importlib.import_module("telegram_bot")
    yield module
    sys.modules.pop("telegram_bot", None)


def seed(bot, tmp_path, monkeypatch, *, batch=True):
    logs = tmp_path / "logs"
    logs.mkdir()
    log = logs / "full-validation-runner-active.log"
    log.write_text(
        "validate: preflight HTTP lote 11/19 processado=40246/73181 duration=316s reenfileiradas=214\n"
    )
    daily = logs / "pipeline-2026-10-01.log"
    daily.write_text("pipeline ignorado: outra execução está ativa\n")
    job = {
        "id": "active",
        "kind": "full",
        "status": "running",
        "attempt": 0,
        "preset": "sweet-full",
        "started_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
    }
    monkeypatch.setattr(bot, "_queued_job", lambda: job)
    states = tmp_path / "data/run-state"
    states.mkdir(parents=True)
    state = states / "run-active.json"
    state.write_text(
        json.dumps(
            {"run_id": "active", "attempt": 0, "status": "running", "log": str(log)}
        )
    )
    directory = tmp_path / "data/run-progress"
    directory.mkdir()
    payload = {
        "run_id": "active",
        "attempt": "0",
        "status": "running",
        "stage": "validate.preflight.batch" if batch else "normalize.catalog_persist",
        "phase_id": "phase",
        "completed": 0 if batch else 20,
        "total": 3852 if batch else 100,
        "heartbeat_at": datetime.now(timezone.utc).isoformat(),
        "last_progress_at": datetime.now(timezone.utc).isoformat(),
    }
    path = directory / "active.json"
    path.write_text(json.dumps(payload))
    return state, path, log, daily


def test_full_heading_and_log_survive_newer_daily_skip(bot, tmp_path, monkeypatch):
    seed(bot, tmp_path, monkeypatch)
    text, _ = bot._run_progress()
    assert "full-validation em execução" in text
    assert "pipeline diário em execução" not in text
    assert "lote 12/19" in text
    assert "40.246/73.181" in text
    assert "Último avanço funcional" not in text
    assert "Avanço confirmado: 0" not in text
    assert "reenfileiradas" in text and "aprovações" in text


@pytest.mark.parametrize(
    "mode", ["missing", "wrong-run", "wrong-attempt", "outside", "symlink"]
)
def test_uncorrelated_log_never_falls_back_to_daily(bot, tmp_path, monkeypatch, mode):
    state, _, log, _ = seed(bot, tmp_path, monkeypatch)
    value = json.loads(state.read_text())
    if mode == "missing":
        state.unlink()
    else:
        if mode == "wrong-run":
            value["run_id"] = "other"
        elif mode == "wrong-attempt":
            value["attempt"] = 1
        else:
            outside = tmp_path / "outside.log"
            outside.write_text(
                "validate: preflight HTTP lote 99/99 processado=999/999\n"
            )
            if mode == "symlink":
                log.unlink()
                log.symlink_to(outside)
            else:
                value["log"] = str(outside)
        state.write_text(json.dumps(value))
    text, _ = bot._run_progress()
    assert "full-validation em execução" in text
    assert "Run: active" in text
    assert "40.246" not in text and "999" not in text
    assert "Tempo total: 2h00m" in text


def test_batch_transition_is_not_reported_as_counterless(bot, tmp_path, monkeypatch):
    _, path, _, _ = seed(bot, tmp_path, monkeypatch)
    value = json.loads(path.read_text())
    value.update(completed=None, total=None, last_progress_at=None)
    path.write_text(json.dumps(value))
    text, _ = bot._run_progress()
    assert "primeiro checkpoint" in text
    assert "subetapa sem contadores" not in text


@pytest.mark.parametrize("completed", [-1, "10", True])
def test_invalid_batch_counter_is_not_presented_as_zero(
    bot, tmp_path, monkeypatch, completed
):
    _, path, _, _ = seed(bot, tmp_path, monkeypatch)
    value = json.loads(path.read_text())
    value["completed"] = completed
    path.write_text(json.dumps(value))
    text, _ = bot._run_progress()
    assert "primeiro checkpoint" in text
    assert "Resultados deste lote: 0" not in text
    assert "Último avanço funcional" not in text


def test_log_polling_reads_only_bounded_complete_lines(bot, tmp_path):
    path = tmp_path / "large.log"
    tail = "\nvalidate: preflight HTTP lote 11/19 processado=40246/73181\n"
    path.write_bytes(b"x" * (3 * bot.MAX_PROGRESS_LOG_BYTES) + tail.encode())
    assert bot._read_progress_log(path) == tail.lstrip("\n")
    assert bot._read_progress_log(tmp_path / "missing.log") == ""
    path.write_bytes(b"x" * (3 * bot.MAX_PROGRESS_LOG_BYTES))
    assert bot._read_progress_log(path) == ""


@pytest.mark.parametrize(
    "stage", ["validate.preflight.batch", "validate.preflight.cooldown"]
)
def test_end_of_round_and_cooldown_do_not_invent_next_batch(
    bot, tmp_path, monkeypatch, stage
):
    _, checkpoint, log, _ = seed(bot, tmp_path, monkeypatch)
    log.write_text("validate: preflight HTTP lote 19/19 processado=73181/73181\n")
    value = json.loads(checkpoint.read_text())
    value.update(stage=stage, completed=None, total=None, last_progress_at=None)
    checkpoint.write_text(json.dumps(value))
    text, _ = bot._run_progress()
    assert "lote 20/19" not in text
    assert "19/19" in text
    if stage.endswith("cooldown"):
        assert "Espera deliberada" in text
        assert "primeiro checkpoint" not in text
    else:
        assert "numeração atual ainda não confirmada" in text


def test_initialization_and_reset_do_not_invent_functional_progress(
    tmp_path, monkeypatch
):
    moments = iter(["positive"])
    with progress.observe_phase(
        tmp_path, "run", "validate.preflight.batch", interval=60
    ):
        recorder = progress._ACTIVE.get()
        progress.advance(0, 3852)
        assert recorder.stack[-1].last_progress_at is None
        snapshot = json.loads(recorder.path.read_text())
        assert snapshot["completed"] == 0 and snapshot["total"] == 3852
        assert snapshot["last_progress_at"] is None
        with monkeypatch.context() as clock:
            clock.setattr(progress, "_now", lambda: next(moments))
            progress.advance(1, 3852)
            assert recorder.stack[-1].last_progress_at == "positive"
            progress.advance(1, 9999)
            assert recorder.stack[-1].last_progress_at == "positive"
        progress.advance(0, 9999)
        assert json.loads(recorder.path.read_text())["last_progress_at"] is None
        progress.advance(1, 9999)
        assert recorder.stack[-1].last_progress_at is not None
