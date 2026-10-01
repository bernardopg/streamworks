from __future__ import annotations

import importlib
import json
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools/ci"))
    return tuple(
        importlib.import_module(n)
        for n in ("pipeline_queue", "pipeline_runner", "run_state")
    )


def start(state, root, rid):
    return state.record_start(
        root, run_id=rid, kind="full", preset="sweet-full", slot="queued"
    )


@pytest.mark.parametrize("status", ["running", "pending", "completed"])
def test_old_run_does_not_replace_new_pointers(tmp_path, modules, status):
    queue, runner, state = modules
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    q = tmp_path / "data/pipeline-queue"
    runner._claim_next(q)
    start(state, tmp_path, job["id"])
    newer = start(state, tmp_path, "newer")
    queue.write_job(q / "current.json", {"id": "newer", "status": status})
    pointer = tmp_path / "data/run-state/latest-full.json"
    before = pointer.read_bytes()
    state.record_finish(tmp_path, run_id=job["id"], status="completed", exit_code=0)
    runner._recover_interrupted(q)
    assert pointer.read_bytes() == before
    assert json.loads(pointer.read_text()) == newer
    assert json.loads((q / "current.json").read_text()) == {
        "id": "newer",
        "status": status,
    }
    assert not (q / "running" / f"{job['id']}.json").exists()


@pytest.mark.parametrize("destination", ["running", "history", "current"])
@pytest.mark.parametrize("with_state", [True, False])
def test_crash_after_terminal_write_never_reexecutes(
    tmp_path, modules, monkeypatch, destination, with_state
):
    queue, runner, state = modules
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    q = tmp_path / "data/pipeline-queue"
    if with_state:
        start(state, tmp_path, job["id"])
    executions = []
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda cmd, **kw: executions.append(cmd) or subprocess.CompletedProcess(cmd, 0),
    )
    real = runner.write_job

    def crash(path, payload):
        real(path, payload)
        match = (
            path.name == "current.json"
            if destination == "current"
            else path.parent.name == destination
        )
        if match and payload["status"] == "completed":
            raise OSError("simulated crash after atomic terminal write")

    monkeypatch.setattr(runner, "write_job", crash)
    with pytest.raises(OSError, match="simulated crash"):
        runner.run_once(tmp_path)
    monkeypatch.setattr(runner, "write_job", real)
    runner._recover_interrupted(q)
    assert runner.run_once(tmp_path) is False
    assert len(executions) == 1
    assert json.loads((q / "current.json").read_text())["status"] == "completed"
    assert (
        json.loads((q / "history" / f"{job['id']}.json").read_text())["status"]
        == "completed"
    )


def test_crash_before_state_finish_is_repaired_idempotently(
    tmp_path, modules, monkeypatch
):
    queue, runner, state = modules
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    start(state, tmp_path, job["id"])
    monkeypatch.setattr(
        runner.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0)
    )
    real = runner.record_finish

    def crash(*args, **kwargs):
        raise OSError("state finish interrupted")

    monkeypatch.setattr(runner, "record_finish", crash)
    with pytest.raises(OSError, match="state finish interrupted"):
        runner.run_once(tmp_path)
    monkeypatch.setattr(runner, "record_finish", real)
    q = tmp_path / "data/pipeline-queue"
    runner._recover_interrupted(q)
    runner._recover_interrupted(q)
    assert runner.run_once(tmp_path) is False
    terminal = json.loads(state.state_path(tmp_path, job["id"]).read_text())
    archived = json.loads((q / "history" / f"{job['id']}.json").read_text())
    assert terminal["status"] == archived["status"] == "completed"
    assert terminal["finished_at"] == archived["finished_at"]
    assert terminal["attempt"] == archived.get("attempt", 0)


def test_crash_after_exhaustion_journal_does_not_increment_again(
    tmp_path, modules, monkeypatch
):
    queue, runner, state = modules
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    q = tmp_path / "data/pipeline-queue"
    path, claimed = runner._claim_next(q)
    claimed["attempt"] = 1
    queue.write_job(path, claimed)
    start(state, tmp_path, job["id"])
    real = runner.write_job

    def crash(target, payload):
        real(target, payload)
        if target == path and payload["status"] == "interrupted":
            raise OSError("exhaustion journal committed")

    monkeypatch.setattr(runner, "write_job", crash)
    with pytest.raises(OSError, match="exhaustion journal committed"):
        runner._recover_interrupted(q)
    monkeypatch.setattr(runner, "write_job", real)
    runner._recover_interrupted(q)
    runner._recover_interrupted(q)
    terminal = json.loads(state.state_path(tmp_path, job["id"]).read_text())
    archived = json.loads((q / "history" / path.name).read_text())
    assert terminal["attempt"] == archived["attempt"] == 2
    assert terminal["reason"] == archived["reason"] == "retry_limit_exhausted"
    assert terminal["finished_at"] == archived["finished_at"]
    assert not list((q / "pending").glob("*.json"))


def test_retry_old_run_preserves_new_latest_pointer(tmp_path, modules):
    _, _, state = modules
    start(state, tmp_path, "old")
    start(state, tmp_path, "new")
    pointer = tmp_path / "data/run-state/latest-full.json"
    before = pointer.read_bytes()
    state.record_retry(tmp_path, run_id="old", attempt=1)
    assert pointer.read_bytes() == before
    assert (
        json.loads(state.state_path(tmp_path, "old").read_text())["status"] == "pending"
    )


def test_atomic_state_replace_failure_preserves_previous_bytes(
    tmp_path, modules, monkeypatch
):
    _, _, state = modules
    start(state, tmp_path, "run")
    path = state.state_path(tmp_path, "run")
    before = path.read_bytes()
    real = state.os.replace

    def fail(source, target):
        if Path(target) == path:
            raise OSError("replace interrupted")
        return real(source, target)

    monkeypatch.setattr(state.os, "replace", fail)
    with pytest.raises(OSError, match="replace interrupted"):
        state.record_finish(tmp_path, run_id="run", status="completed", exit_code=0)
    assert path.read_bytes() == before
    assert json.loads(path.read_text())["status"] == "running"
    assert not list(path.parent.glob(f".{path.name}.*"))


def test_reconciliation_keeps_pending_and_running_request(tmp_path, modules):
    queue, runner, state = modules
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    q = tmp_path / "data/pipeline-queue"
    runner._claim_next(q)
    start(state, tmp_path, job["id"])
    queue.write_job(q / "current.json", {"id": job["id"], "status": "pending"})
    state.record_finish(tmp_path, run_id=job["id"], status="failed", exit_code=2)
    assert json.loads((q / "current.json").read_text())["status"] == "pending"
    assert (q / "running" / f"{job['id']}.json").exists()
