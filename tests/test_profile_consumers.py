from __future__ import annotations

import importlib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


@pytest.fixture
def modules(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n")
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    sys.modules.pop("telegram_bot", None)
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools/ci"))
    yield tuple(
        importlib.import_module(n)
        for n in (
            "pipeline_queue",
            "pipeline_runner",
            "publish_status",
            "compare_run_profiles",
            "telegram_bot",
        )
    )
    sys.modules.pop("telegram_bot", None)


@pytest.mark.parametrize(
    "patch",
    [
        {"status": "completed"},
        {"run_id": "other"},
        {"attempt": 2},
        {"heartbeat_at": "invalid"},
        {"heartbeat_at": None},
        {"heartbeat_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()},
        {"heartbeat_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
    ],
)
def test_both_progress_consumers_reject_unusable_activity(
    tmp_path, modules, monkeypatch, patch
):
    queue, runner, publisher, _, bot = modules
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    _, claimed = runner._claim_next(tmp_path / "data/pipeline-queue")
    monkeypatch.setattr(bot, "ROOT", tmp_path)
    path = tmp_path / "data/run-progress" / f"{job['id']}.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps(
            {
                "run_id": job["id"],
                "attempt": 0,
                "status": "running",
                "stage": "merge",
                "heartbeat_at": datetime.now(timezone.utc).isoformat(),
                **patch,
            }
        )
    )
    assert bot._local_phase_progress(claimed) is None
    assert "local_activity" not in publisher.build_status(tmp_path)["active_job"]


def test_publisher_omits_private_fields_and_heartbeat_is_not_progress(
    tmp_path, modules, monkeypatch
):
    queue, runner, publisher, _, bot = modules
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    _, claimed = runner._claim_next(tmp_path / "data/pipeline-queue")
    monkeypatch.setattr(bot, "ROOT", tmp_path)
    path = tmp_path / "data/run-progress" / f"{job['id']}.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps(
            {
                "run_id": job["id"],
                "status": "running",
                "stage": "merge",
                "phase_id": "phase",
                "heartbeat_at": datetime.now(timezone.utc).isoformat(),
                "completed": None,
                "headers": {"Authorization": "secret"},
                "url": "private",
            }
        )
    )
    activity = publisher.build_status(tmp_path)["active_job"]["local_activity"]
    assert "headers" not in activity and "url" not in activity
    assert activity["completed"] is None
    message, _ = bot._local_phase_progress(claimed)
    assert "sem avanço confirmado" in message
    assert "secret" not in message


@pytest.mark.parametrize(
    "timings",
    [
        None,
        {},
        [None],
        [{"status": "completed"}],
        [{"status": "completed", "stage": "merge", "elapsed_seconds": -1}],
        [{"status": "completed", "stage": "merge", "elapsed_seconds": float("nan")}],
        [
            {
                "status": "completed",
                "stage": "merge",
                "elapsed_seconds": 1,
                "cpu_seconds": "wrong",
            }
        ],
    ],
)
def test_profile_rejects_malformed_timings(tmp_path, modules, timings):
    profile = modules[3]
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps({"schema": "streamworks-run-progress/v1", "phase_timings": timings})
    )
    with pytest.raises(ValueError):
        profile.summarize(path)


def test_profile_cli_handles_bad_json_without_traceback(tmp_path):
    path = tmp_path / "invalid.json"
    path.write_text("[]")
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).parents[1] / "tools/ci/compare_run_profiles.py"),
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "error:" in result.stderr
    assert "Traceback" not in result.stderr
    assert path.read_text() == "[]"


def test_profile_comparison_exposes_attempts_and_missing_phases(tmp_path, modules):
    profile = modules[3]

    def summary(rid, attempt, phases):
        path = tmp_path / f"{rid}.json"
        path.write_text(
            json.dumps(
                {
                    "schema": "streamworks-run-progress/v1",
                    "run_id": rid,
                    "attempt": attempt,
                    "phase_timings": phases,
                }
            )
        )
        return profile.summarize(path)

    phase = {
        "stage": "merge",
        "status": "completed",
        "elapsed_seconds": 0,
        "completed": None,
    }
    before = summary("before", 0, [phase, {**phase, "stage": "normalize"}])
    after = summary(
        "after",
        1,
        [
            phase,
            {**phase, "stage": "logos"},
            {**phase, "stage": "failed", "status": "failed"},
        ],
    )
    result = profile.compare(before, after)
    assert result["baseline_attempt"] == 0 and result["candidate_attempt"] == 1
    assert result["baseline_only_stages"] == ["normalize"]
    assert result["candidate_only_stages"] == ["logos"]
    assert result["stages"]["merge"]["same_observed_workload"] is False
    assert result["stages"]["merge"]["elapsed_delta_seconds"] == 0
