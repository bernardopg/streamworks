from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

CI_TOOLS = Path(__file__).parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).parents[1] / path
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


queue_api = _load("pipeline_queue_test", "tools/ci/pipeline_queue.py")
runner = _load("pipeline_runner_test", "tools/ci/pipeline_runner.py")
guard = _load("full_validation_guard_test", "tools/ci/full_validation_guard.py")


def test_enqueue_is_atomic_and_rejects_second_outstanding_job(tmp_path: Path) -> None:
    first = queue_api.enqueue_job(tmp_path, "full", "overpowered")
    second = queue_api.enqueue_job(tmp_path, "daily", "overnight")

    assert first["status"] == "pending"
    assert second["status"] == "busy"
    assert second["job"]["id"] == first["id"]


def test_runner_claims_and_records_terminal_state(tmp_path: Path, monkeypatch) -> None:
    job = queue_api.enqueue_job(tmp_path, "full", "overpowered")
    calls = []
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda command, **kwargs: (
            calls.append((command, kwargs)) or subprocess.CompletedProcess(command, 0)
        ),
    )

    assert runner.run_once(tmp_path) is True

    history = json.loads(
        (tmp_path / "data/pipeline-queue/history" / f"{job['id']}.json").read_text()
    )
    assert history["status"] == "completed"
    assert history["exit_code"] == 0
    assert calls[0][1]["env"]["STREAMWORKS_FULL_VALIDATION_PRESET"] == "overpowered"


def test_runner_requeues_interrupted_job_only_once(tmp_path: Path) -> None:
    queue = tmp_path / "data/pipeline-queue"
    running = queue / "running/job.json"
    runner.write_job(
        running,
        {"id": "job", "kind": "full", "preset": "overpowered", "attempt": 0},
    )

    runner._recover_interrupted(queue)
    assert (queue / "pending/job.json").exists()
    runner.write_job(
        queue / "running/job.json",
        {"id": "job", "kind": "full", "preset": "overpowered", "attempt": 1},
    )
    (queue / "pending/job.json").unlink()
    runner._recover_interrupted(queue)
    payload = json.loads((queue / "history/job.json").read_text())
    assert payload["status"] == "interrupted"


def test_full_guard_changes_with_code_and_honors_cooldown(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "config").mkdir()
    source = tmp_path / "src/pipeline.py"
    source.write_text("one")
    fingerprint = guard.input_fingerprint(tmp_path)
    state = tmp_path / "data/full-validation-state.json"
    guard.record_success(state, fingerprint, "overpowered")

    assert guard.should_skip(state, fingerprint, 3600)
    source.write_text("two")
    assert guard.input_fingerprint(tmp_path) != fingerprint
    assert not guard.should_skip(state, fingerprint, 3600, now=10**12)


def test_vod_enrich_job_skips_preset_and_runs_cli(tmp_path: Path, monkeypatch) -> None:
    job = queue_api.enqueue_job(
        tmp_path, "vod-enrich", "", options={"budget": 0, "media": "series"}
    )
    calls = []
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda command, **kwargs: (
            calls.append(command) or subprocess.CompletedProcess(command, 0)
        ),
    )

    assert runner.run_once(tmp_path) is True

    assert calls[0][0] == sys.executable
    assert calls[0][1].endswith("src/iptv_ops.py")
    assert calls[0][2:] == ["vod-enrich", "--budget", "0", "--kind", "series"]
    history = json.loads(
        (tmp_path / "data/pipeline-queue/history" / f"{job['id']}.json").read_text()
    )
    assert history["status"] == "completed"
