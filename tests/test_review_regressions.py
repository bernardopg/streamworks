"""Behavioral regressions from the Docker run audit."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

CI = Path(__file__).resolve().parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI))


@pytest.fixture
def bot(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n")
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    monkeypatch.setenv("STREAMWORKS_PIPELINE_LOCK", str(tmp_path / "lock"))
    sys.modules.pop("telegram_bot", None)
    module = importlib.import_module("telegram_bot")
    yield module
    sys.modules.pop("telegram_bot", None)


def test_daily_progress_does_not_replay_previous_run(bot):
    log = bot.today_log()
    log.write_text(
        "início: 2026-09-05 02:00:01 -03\npreset: overnight\n"
        "validate: 100/100 (100.0%) valid=80 invalid=20 [ativos 100/100]\n"
        "início: 2026-09-05 14:00:01 -03\npreset: balanced\n"
    )
    message, _ = bot._run_progress()
    assert "100/100" not in message
    assert "balanced" in message


def test_balanced_is_available_to_telegram(bot, monkeypatch):
    monkeypatch.setattr(bot, "pipeline_running", lambda: False)
    monkeypatch.setattr(bot, "enqueue_job", lambda *a, **k: {"status": "pending"})
    assert "inválido" not in bot.cmd_full("balanced")


def test_full_fingerprint_includes_effective_preset(tmp_path):
    from full_validation_guard import input_fingerprint

    assert input_fingerprint(tmp_path, preset="balanced") != input_fingerprint(
        tmp_path, preset="thorough"
    )
