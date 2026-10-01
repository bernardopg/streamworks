from __future__ import annotations

import importlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def lifecycle(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools" / "ci"))
    return SimpleNamespace(
        queue=importlib.import_module("pipeline_queue"),
        runner=importlib.import_module("pipeline_runner"),
        state=importlib.import_module("run_state"),
    )


def _start(root, lifecycle, job):
    return lifecycle.state.record_start(
        root,
        run_id=job["id"],
        kind="full",
        preset="sweet-full",
        slot="queued",
        log="safe.log",
        requested_by="telegram",
    )


@pytest.mark.parametrize(
    ("status", "exit_code"), [("completed", 0), ("failed", 2), ("skipped", 75)]
)
def test_terminal_recovery_is_idempotent_and_never_reexecutes(
    tmp_path, lifecycle, monkeypatch, status, exit_code
):
    job = lifecycle.queue.enqueue_job(tmp_path, "full", "sweet-full")
    queue = tmp_path / "data/pipeline-queue"
    lifecycle.runner._claim_next(queue)
    _start(tmp_path, lifecycle, job)
    terminal = lifecycle.state.record_finish(
        tmp_path, run_id=job["id"], status=status, exit_code=exit_code
    )

    def forbidden(*args, **kwargs):
        pytest.fail("Resultado terminal não pode executar o wrapper novamente")

    monkeypatch.setattr(lifecycle.runner.subprocess, "run", forbidden)
    lifecycle.runner._recover_interrupted(queue)
    history = queue / "history" / f"{job['id']}.json"
    archived = json.loads(history.read_text())
    assert archived["status"] == status
    assert archived["exit_code"] == exit_code
    assert archived["finished_at"] == terminal["finished_at"]
    assert archived["attempt"] == job["attempt"]
    assert not list((queue / "running").glob("*.json"))
    assert not list((queue / "pending").glob("*.json"))
    before = history.read_bytes()
    lifecycle.runner._recover_interrupted(queue)
    assert history.read_bytes() == before
    assert json.loads((queue / "current.json").read_text()) == archived
    assert lifecycle.runner.run_once(tmp_path) is False


def test_exhausted_retry_has_identical_terminal_fields_in_all_stores(
    tmp_path, lifecycle
):
    job = lifecycle.queue.enqueue_job(tmp_path, "full", "sweet-full")
    queue = tmp_path / "data/pipeline-queue"
    lifecycle.runner._claim_next(queue)
    _start(tmp_path, lifecycle, job)
    lifecycle.runner._recover_interrupted(queue)
    lifecycle.runner._claim_next(queue)
    _start(tmp_path, lifecycle, job)
    lifecycle.runner._recover_interrupted(queue)

    current = json.loads((queue / "current.json").read_text())
    history = json.loads((queue / "history" / f"{job['id']}.json").read_text())
    state = json.loads(lifecycle.state.state_path(tmp_path, job["id"]).read_text())
    assert current == history
    for payload in (current, history, state):
        assert payload["status"] == "interrupted"
        assert payload["exit_code"] == 137
        assert payload["finished_at"] == current["finished_at"]
        assert payload["attempt"] == 2
        assert payload["reason"] == "retry_limit_exhausted"
    assert not list((queue / "pending").glob("*.json"))
    assert not list((queue / "running").glob("*.json"))


@pytest.mark.parametrize(("status", "exit_code"), [("completed", 0), ("failed", 2)])
def test_retry_clears_terminal_fields_but_preserves_identity(
    tmp_path, lifecycle, status, exit_code
):
    job = lifecycle.queue.enqueue_job(tmp_path, "full", "sweet-full")
    initial = _start(tmp_path, lifecycle, job)
    lifecycle.state.record_finish(
        tmp_path,
        run_id=job["id"],
        status=status,
        exit_code=exit_code,
        duration="1h",
        report="safe-report.json",
        reason="previous_attempt",
    )
    lifecycle.state.record_retry(tmp_path, job["id"], 1)
    reopened = json.loads(lifecycle.state.state_path(tmp_path, job["id"]).read_text())
    assert reopened["status"] == "pending"
    assert reopened["attempt"] == 1
    assert reopened["previous_started_at"] == initial["started_at"]
    for key in ("finished_at", "exit_code", "duration", "report", "reason"):
        assert reopened[key] is None
    for key in ("run_id", "kind", "preset", "slot", "requested_by", "log"):
        assert reopened[key] == initial[key]
    assert (
        json.loads((tmp_path / "data/run-state/latest-full.json").read_text())
        == reopened
    )


@pytest.mark.parametrize("exit_code", [0, 75, 2, 127])
def test_wrapper_fallback_synchronizes_queue_and_run_state(
    tmp_path, lifecycle, monkeypatch, exit_code
):
    job = lifecycle.queue.enqueue_job(tmp_path, "full", "sweet-full")
    _start(tmp_path, lifecycle, job)
    calls = []

    def run(command, **kwargs):
        calls.append(kwargs["env"])
        if exit_code == 127:
            raise OSError("wrapper unavailable")
        return subprocess.CompletedProcess(command, exit_code)

    monkeypatch.setattr(lifecycle.runner.subprocess, "run", run)
    assert lifecycle.runner.run_once(tmp_path) is True
    queue = tmp_path / "data/pipeline-queue"
    current = json.loads((queue / "current.json").read_text())
    state = json.loads(lifecycle.state.state_path(tmp_path, job["id"]).read_text())
    expected = (
        "completed" if exit_code == 0 else "skipped" if exit_code == 75 else "failed"
    )
    assert current["status"] == state["status"] == expected
    assert current["exit_code"] == state["exit_code"] == exit_code
    assert current["finished_at"] == state["finished_at"]
    assert current["attempt"] == state["attempt"] == 0
    assert calls[0]["STREAMWORKS_RUN_ID"] == job["id"]
    assert calls[0]["STREAMWORKS_RUN_ATTEMPT"] == "0"
    assert not list((queue / "running").glob("*.json"))
