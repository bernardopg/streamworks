"""Checkpoints e recuperação locais sem tocar os volumes de produção."""

from __future__ import annotations

import importlib
import json
import sys
import time
from pathlib import Path

import pytest

import iptv_pipeline as pipeline
import iptv_run_progress as progress
from iptv_catalog import PipelineRun

sys.path.insert(0, str(Path(__file__).parents[1] / "tools/ci"))
state = importlib.import_module("run_state")
runner = importlib.import_module("pipeline_runner")
queue = importlib.import_module("pipeline_queue")
publisher = importlib.import_module("publish_status")


def test_nested_phases_have_metrics_and_no_secrets(tmp_path):
    with progress.observe_phase(tmp_path, "run", "merge", interval=0.01):
        progress.advance(2, 10)
        with progress.observe_phase(tmp_path, "run", "playlist.serialize"):
            progress.advance(3)
            recorder = progress._ACTIVE.get()
            assert recorder is not None
            recorder.publish()
            payload = json.loads(recorder.path.read_text())
            assert payload["completed"] == 3
            assert payload["total"] is None
            assert payload["last_progress_at"]
            assert payload["stage"] == "playlist.serialize"
            assert "process_peak_rss_kib" in payload["metrics"]
        payload = json.loads(recorder.path.read_text())
        assert payload["stage"] == "merge"
        assert payload["completed"] == 2
    payload = json.loads(recorder.path.read_text())
    assert payload["status"] == "completed"
    assert [t["stage"] for t in payload["phase_timings"]] == [
        "playlist.serialize",
        "merge",
    ]
    assert all(t["cpu_seconds"] >= 0 for t in payload["phase_timings"])
    assert "http" not in recorder.path.read_text()
    with progress.observe_phase(tmp_path, "run", "normalize"):
        pass
    assert len(json.loads(recorder.path.read_text())["phase_timings"]) == 3
    assert progress._ACTIVE.get() is None
    progress.advance(1)  # Fora do run não cria arquivo nem thread.


def test_heartbeat_does_not_invent_progress(tmp_path):
    with progress.observe_phase(tmp_path, "run", "merge", interval=0.01):
        recorder = progress._ACTIVE.get()
        assert recorder is not None
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if recorder.thread.is_alive() and recorder.path.exists():
                time.sleep(0.03)
                break
        payload = json.loads(recorder.path.read_text())
        assert payload["heartbeat_at"]
        assert payload["completed"] is None
        assert payload["last_progress_at"] is None
        recorder.advance(10, 20)
        before = recorder.stack[-1].last_progress_at
        recorder.advance(10, 20)
        assert recorder.stack[-1].last_progress_at == before
    assert not recorder.thread.is_alive()


def test_failed_phase_is_recorded_and_context_restored(tmp_path):
    with pytest.raises(RuntimeError, match="falha"):
        with progress.observe_phase(tmp_path, "run", "normalize"):
            raise RuntimeError("falha")
    payload = json.loads((tmp_path / "run-progress/run.json").read_text())
    assert payload["status"] == "failed"
    assert payload["phase_timings"][-1]["status"] == "failed"
    assert progress._ACTIVE.get() is None


def test_progress_batch_has_bounded_writes_and_cleans_up_on_error(
    tmp_path, monkeypatch
):
    writes = []
    real_write = progress.Recorder.publish

    def counted_write(*args, **kwargs):
        writes.append(1)
        return real_write(*args, **kwargs)

    monkeypatch.setattr(progress.Recorder, "publish", counted_write)
    with pytest.raises(RuntimeError, match="falha"):
        with progress.observe_phase(tmp_path, "batch", "merge", interval=60):
            recorder = progress._ACTIVE.get()
            for index in range(10_000):
                progress.advance(index, 10_000)
            raise RuntimeError("falha")
    assert len(writes) <= 3  # Contadores não fazem fsync por item.
    assert not recorder.thread.is_alive()
    assert progress._ACTIVE.get() is None
    assert json.loads(recorder.path.read_text())["status"] == "failed"


def test_different_run_nested_does_not_share_state(tmp_path):
    with progress.observe_phase(tmp_path, "outer", "merge"):
        outer = progress._ACTIVE.get()
        with progress.observe_phase(tmp_path, "inner", "normalize"):
            assert progress._ACTIVE.get() is not outer
        assert progress._ACTIVE.get() is outer


@pytest.mark.parametrize("run_id", ["", "../escape", "http://secret"])
def test_run_id_must_be_safe(tmp_path, run_id):
    with pytest.raises(ValueError, match="run_id"):
        progress.Recorder(tmp_path, run_id, 30)


def test_invalid_previous_state_and_write_error_are_nonfatal(tmp_path, monkeypatch):
    path = tmp_path / "run-progress/run.json"
    path.parent.mkdir()
    path.write_text("not-json")
    recorder = progress.Recorder(tmp_path, "run", 30)
    assert recorder.timings == []
    monkeypatch.setattr(
        progress.os, "replace", lambda *args: (_ for _ in ()).throw(OSError("disk"))
    )
    recorder.publish()
    assert recorder.error == "OSError"
    assert not path.with_suffix(".tmp").exists()


def test_io_metrics_are_optional(monkeypatch):
    monkeypatch.setattr(
        progress.Path,
        "read_text",
        lambda *args: (_ for _ in ()).throw(OSError("unavailable")),
    )
    assert progress._resources()["cpu_seconds"] >= 0
    monkeypatch.setattr(progress.Path, "read_text", lambda *args: "read_bytes: invalid")
    assert "read_bytes" not in progress._resources()
    monkeypatch.setattr(
        progress.Path,
        "read_text",
        lambda *args: "ignored: 1\nread_bytes: 3\nwrite_bytes: 4",
    )
    assert progress._resources()["write_bytes"] == 4


def test_workspace_retry_preserves_abandoned_and_published_data(tmp_path, monkeypatch):
    current = tmp_path / "playlists/current"
    current.mkdir(parents=True)
    (current / "functional.m3u").write_text("published")
    abandoned = current.parent / ".staging/run/current"
    abandoned.mkdir(parents=True)
    (abandoned / "partial.m3u").write_text("partial")
    monkeypatch.setattr(pipeline, "CURRENT_DIR", current)
    monkeypatch.setattr(pipeline, "PROFILE_CURRENT_DIR", current / "profiles")
    monkeypatch.setattr(pipeline, "FUNCTIONAL_GRACE_PATH", tmp_path / "grace.json")
    run = PipelineRun(run_id="run", started_at="now", config_hash="hash")
    with pipeline.daily_workspace(run) as (staging, published):
        assert staging != abandoned
        assert published == current
        assert (staging / "functional.m3u").read_text() == "published"
        (staging / "functional.m3u").write_text("unfinished")
    assert (current / "functional.m3u").read_text() == "published"
    assert (abandoned / "partial.m3u").read_text() == "partial"
    assert not staging.exists()
    assert pipeline.CURRENT_DIR == current


def test_orphan_reconciliation_and_retry_reset_lifecycle(tmp_path):
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    q = tmp_path / "data/pipeline-queue"
    runner._claim_next(q)
    state.record_start(
        tmp_path,
        run_id=job["id"],
        kind="full",
        preset="sweet-full",
        slot="queued",
        requested_by="telegram",
        log="safe.log",
    )
    before = json.loads(state.state_path(tmp_path, job["id"]).read_text())["started_at"]
    assert state.reconcile_orphans(tmp_path, tmp_path / "pipeline.lock") == [job["id"]]
    assert json.loads((q / "current.json").read_text())["status"] == "interrupted"
    assert (q / "running" / f"{job['id']}.json").exists()
    assert publisher._queued_job(tmp_path) is None
    runner._recover_interrupted(q)
    recovered = json.loads(state.state_path(tmp_path, job["id"]).read_text())
    assert recovered["status"] == "pending"
    assert recovered["attempt"] == 1
    assert recovered["previous_started_at"] == before
    assert publisher._queued_job(tmp_path)["status"] == "pending"


def test_retry_missing_state_and_unrelated_queue_are_untouched(tmp_path):
    state.record_retry(tmp_path, "missing", 1)
    assert not state.state_path(tmp_path, "missing").exists()
    q = tmp_path / "data/pipeline-queue"
    queue.write_job(q / "current.json", {"id": "other", "status": "running"})
    state.reconcile_queue_state(tmp_path, {"run_id": "run"})
    assert json.loads((q / "current.json").read_text())["status"] == "running"


def test_retry_uses_fresh_start_and_second_interruption_is_terminal(
    tmp_path, monkeypatch
):
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    q = tmp_path / "data/pipeline-queue"
    runner._claim_next(q)
    arguments = dict(
        run_id=job["id"],
        kind="full",
        preset="sweet-full",
        slot="queued",
        requested_by="telegram",
        log="safe.log",
    )
    monkeypatch.setattr(state, "now_iso", lambda: "first")
    state.record_start(tmp_path, **arguments)
    runner._recover_interrupted(q)
    monkeypatch.setattr(state, "now_iso", lambda: "retry")
    runner._claim_next(q)
    state.record_start(tmp_path, **arguments)
    assert (
        json.loads(state.state_path(tmp_path, job["id"]).read_text())["started_at"]
        == "retry"
    )
    runner._recover_interrupted(q)
    assert (
        json.loads(state.state_path(tmp_path, job["id"]).read_text())["status"]
        == "interrupted"
    )
    assert json.loads((q / "current.json").read_text())["status"] == "interrupted"


def test_invalid_timing_history_and_interval(tmp_path):
    path = tmp_path / "run-progress/run.json"
    path.parent.mkdir()
    for content in ("[]", '{"phase_timings": {}}'):
        path.write_text(content)
        with progress.observe_phase(tmp_path, "run", "merge"):
            pass
        assert len(json.loads(path.read_text())["phase_timings"]) == 1
    with pytest.raises(ValueError, match="intervalo"):
        progress.Recorder(tmp_path, "run", 0)


def test_publisher_exposes_matching_local_phase(tmp_path, monkeypatch):
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    runner._claim_next(tmp_path / "data/pipeline-queue")
    with progress.observe_phase(tmp_path / "data", job["id"], "merge"):
        payload = publisher.build_status(tmp_path, process_commands=[])
        assert "merge" in json.dumps(payload["active_job"]["local_activity"])


def test_recovery_does_not_repeat_wrapper_terminal_result(tmp_path):
    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    q = tmp_path / "data/pipeline-queue"
    runner._claim_next(q)
    state.record_start(
        tmp_path,
        run_id=job["id"],
        kind="full",
        preset="sweet-full",
        slot="queued",
        requested_by="telegram",
        log="safe.log",
    )
    state.record_finish(tmp_path, run_id=job["id"], status="completed", exit_code=0)
    runner._recover_interrupted(q)
    assert not list((q / "pending").glob("*.json"))
    assert (
        json.loads((q / "history" / f"{job['id']}.json").read_text())["status"]
        == "completed"
    )


def test_retry_does_not_reuse_previous_attempt_metrics(tmp_path, monkeypatch):
    with progress.observe_phase(tmp_path, "run", "merge"):
        pass
    monkeypatch.setenv("STREAMWORKS_RUN_ATTEMPT", "1")
    with progress.observe_phase(tmp_path, "run", "normalize"):
        pass
    payload = json.loads((tmp_path / "run-progress/run.json").read_text())
    assert payload["attempt"] == "1"
    assert [p["stage"] for p in payload["phase_timings"]] == ["normalize"]


def test_instrumentation_preserves_playlist_bytes(tmp_path, monkeypatch):
    import contextlib

    source = tmp_path / "input.m3u"
    source.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="test",Canal\nhttps://example.com/live.m3u8\n'
    )
    entries = pipeline.parse_playlist_file(
        source, pipeline.SourceSpec("test", str(source), "test", "test", "test")
    )
    run = PipelineRun(run_id="run", started_at="now", config_hash="hash")
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: run)
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline, "load_epg_urls", lambda groups=None, **_kwargs: [])
    monkeypatch.setattr(pipeline, "now_iso", lambda: "fixed-time")
    original = pipeline.operation_phase
    output = tmp_path / "output.m3u"
    monkeypatch.setattr(
        pipeline, "operation_phase", lambda name: contextlib.nullcontext()
    )
    pipeline.write_playlist(output, entries, "Título", "Descrição")
    baseline = output.read_bytes()
    monkeypatch.setattr(pipeline, "operation_phase", original)
    pipeline.write_playlist(output, entries, "Título", "Descrição")
    assert output.read_bytes() == baseline
    payload = json.loads((tmp_path / "data/run-progress/run.json").read_text())
    assert payload["phase_timings"][-1]["completed"] == len(entries)


def test_profile_comparison_and_cli(tmp_path, monkeypatch, capsys):
    profiles = importlib.import_module("compare_run_profiles")
    with progress.observe_phase(tmp_path, "run", "merge"):
        progress.advance(10, 10)
    path = tmp_path / "run-progress/run.json"
    baseline = profiles.summarize(path)
    result = profiles.compare(baseline, baseline)
    assert result["stages"]["merge"]["same_observed_workload"] is True
    assert result["stages"]["merge"]["elapsed_delta_seconds"] == 0
    monkeypatch.setattr(sys, "argv", ["compare", str(path), "--baseline", str(path)])
    assert profiles.main() == 0
    assert "baseline_run_id" in json.loads(capsys.readouterr().out)
    path.write_text("{}")
    with pytest.raises(ValueError, match="schema"):
        profiles.summarize(path)


def test_runner_finishes_state_when_wrapper_did_not(tmp_path, monkeypatch):
    import subprocess

    job = queue.enqueue_job(tmp_path, "full", "sweet-full")
    state.record_start(
        tmp_path,
        run_id=job["id"],
        kind="full",
        preset="sweet-full",
        slot="queued",
        requested_by="telegram",
        log="safe.log",
    )
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 1),
    )
    assert runner.run_once(tmp_path)
    payload = json.loads(state.state_path(tmp_path, job["id"]).read_text())
    assert payload["status"] == "failed"
    assert (
        json.loads((tmp_path / "data/pipeline-queue/current.json").read_text())[
            "status"
        ]
        == "failed"
    )
