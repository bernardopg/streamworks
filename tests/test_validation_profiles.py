"""Contratos D4: identidade, custo inclusivo e ausência de tuning implícito."""

from __future__ import annotations

import contextlib
import hashlib
import json

import pytest

import iptv_pipeline as pipeline
import iptv_run_progress as progress
from iptv_presets import VALIDATION_PRESETS
from iptv_catalog import PipelineRun


def test_validation_identity_tracks_population_headers_and_order(tmp_path):
    path = tmp_path / "input.m3u"
    path.write_text("#EXTM3U\n#EXTINF:-1,Canal\nhttps://example.invalid/live\n")
    entries = pipeline.parse_playlist_file(
        path, pipeline.SourceSpec("test", str(path), "group", "test", "test")
    )
    first = pipeline._validation_input_identity(path, entries)
    assert first["input_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert first == pipeline._validation_input_identity(path, entries)
    entries[0].attrs["http-user-agent"] = "different"
    changed = pipeline._validation_input_identity(path, entries)
    assert changed["cohort_sha256"] != first["cohort_sha256"]
    assert changed["input_sha256"] == first["input_sha256"]
    assert (
        pipeline._validation_input_identity(path, [])["cohort_sha256"]
        != changed["cohort_sha256"]
    )
    path.write_text(path.read_text() + "# altered input\n")
    assert (
        pipeline._validation_input_identity(path, entries)["input_sha256"]
        != changed["input_sha256"]
    )
    entries.append(
        pipeline.Entry(
            title="Other",
            url="https://example.invalid/other",
            source="test",
            source_group="group",
            source_url="https://example.invalid/source",
            source_notes="synthetic",
        )
    )
    assert (
        pipeline._validation_input_identity(path, entries)["cohort_sha256"]
        != pipeline._validation_input_identity(path, list(reversed(entries)))[
            "cohort_sha256"
        ]
    )


def test_identity_read_failure_is_nonfatal_and_marks_failed_phase(
    tmp_path, monkeypatch
):
    run = PipelineRun(run_id="identity", started_at="now", config_hash="hash")
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: run)
    assert pipeline._validation_input_identity(tmp_path / "missing", []) == {}
    payload = json.loads((tmp_path / "data/run-progress/identity.json").read_text())
    assert payload["status"] == "failed"
    assert payload["phase_timings"][-1]["stage"] == "validate.fingerprint"


def test_preflight_profiles_batch_without_exporting_urls(tmp_path, monkeypatch):
    run = PipelineRun(run_id="batch", started_at="now", config_hash="hash")
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: run)
    urls = [("https://private.invalid/?token=secret", "authorization")]
    result = ({urls[0][0]: object()}, {"hosts": 1})
    calls = []
    monkeypatch.setattr(
        pipeline,
        "run_http_validation_batch",
        lambda **kwargs: calls.append(kwargs) or result,
    )
    assert (
        pipeline._observed_http_preflight_batch(urls=urls, timeout_seconds=4) is result
    )
    assert calls == [{"urls": urls, "timeout_seconds": 4}]
    path = tmp_path / "data/run-progress/batch.json"
    payload = json.loads(path.read_text())
    phase = payload["phase_timings"][0]
    assert phase["completed"] == phase["total"] == 1
    assert (
        "private.invalid" not in path.read_text() and "secret" not in path.read_text()
    )


def test_preflight_exception_is_preserved(tmp_path, monkeypatch):
    run = PipelineRun(run_id="batch-fail", started_at="now", config_hash="hash")
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: run)
    error = RuntimeError("network failure")

    def fail(**kwargs):
        raise error

    monkeypatch.setattr(pipeline, "run_http_validation_batch", fail)
    with pytest.raises(RuntimeError) as caught:
        pipeline._observed_http_preflight_batch(urls=[])
    assert caught.value is error
    assert (
        json.loads((tmp_path / "data/run-progress/batch-fail.json").read_text())[
            "status"
        ]
        == "failed"
    )


def test_profiled_validation_preserves_bytes_decisions_and_records_identity(
    project_env, monkeypatch
):
    path = project_env["current"] / "normalized.m3u"
    path.write_text(
        "#EXTM3U\n#EXTINF:-1,Valid\nhttps://example.invalid/valid\n#EXTINF:-1,Invalid\nhttps://example.invalid/invalid\n"
    )
    run = PipelineRun(run_id="validate-profile", started_at="now", config_hash="hash")
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: run)
    monkeypatch.setattr(
        pipeline, "catalog_shadow", lambda: contextlib.nullcontext(None)
    )
    monkeypatch.setattr(pipeline, "now_iso", lambda: "fixed")
    for key in (
        "DEFAULT_HTTP_PREFLIGHT",
        "DEFAULT_ASYNC_HTTP",
        "DEFAULT_HOST_PREFILTER",
        "DEFAULT_ACTIVE_DEFERRED_RETRIES",
        "DEFAULT_SLOW_LANE",
        "DEFAULT_STREAM_VAULT",
    ):
        monkeypatch.setattr(pipeline, key, False)
    monkeypatch.setattr(
        pipeline,
        "validate_stream",
        lambda url, *a, **kw: (url.endswith("/valid"), "synthetic"),
    )
    original = pipeline.operation_phase
    monkeypatch.setattr(
        pipeline, "operation_phase", lambda name: contextlib.nullcontext()
    )
    before = pipeline.validate_playlist(
        path, workers=1, use_cache=False, include_auxiliary=False
    )
    output = project_env["current"] / "functional.m3u"
    before_bytes = output.read_bytes()
    monkeypatch.setattr(pipeline, "operation_phase", original)
    monkeypatch.setenv("STREAMWORKS_RUN_ATTEMPT", "1")
    after = pipeline.validate_playlist(
        path, workers=1, use_cache=False, include_auxiliary=False
    )
    assert output.read_bytes() == before_bytes
    for key in (
        "valid",
        "invalid",
        "fresh_tested",
        "fresh_valid",
        "input_sha256",
        "cohort_sha256",
        "workers",
        "timeout",
    ):
        assert before[key] == after[key]
    assert after["cache_mode"] == "refresh" and after["attempt"] == "1"
    profile = json.loads(
        (project_env["data"] / "run-progress/validate-profile.json").read_text()
    )
    phases = {p["stage"]: p for p in profile["phase_timings"]}
    assert {"validate", "validate.probes", "validate.fingerprint"} <= phases.keys()
    assert (
        phases["validate.probes"]["completed"]
        == phases["validate.probes"]["total"]
        == 2
    )
    assert profile["attempt"] == "1" and profile["status"] == "completed"


def test_unknown_previous_loss_is_not_erased_by_recorder(tmp_path):
    directory = tmp_path / "run-progress"
    directory.mkdir()
    path = directory / "prior.json"
    path.write_text(
        json.dumps(
            {
                "run_id": "prior",
                "attempt": "0",
                "phase_timings": [
                    {"stage": "merge", "status": "completed", "elapsed_seconds": 1}
                ],
                "phase_timings_truncated": True,
            }
        )
    )
    with progress.observe_phase(tmp_path, "prior", "validate"):
        pass
    payload = json.loads(path.read_text())
    assert payload["phase_timings_truncated"] is True
    assert payload["phase_timings_count"] == 2


@pytest.mark.parametrize("saved_count", [None, True, -1, 100])
def test_phase_history_is_bounded_and_truncation_survives_reload(
    tmp_path, monkeypatch, saved_count
):
    monkeypatch.setattr(progress, "MAX_PHASE_TIMINGS", 3)
    with progress.observe_phase(tmp_path, "bounded", "validate"):
        for _ in range(10):
            with progress.observe_phase(
                tmp_path, "bounded", "validate.preflight.batch"
            ):
                progress.advance(1, 1)
    path = tmp_path / "run-progress/bounded.json"
    payload = json.loads(path.read_text())
    assert len(payload["phase_timings"]) == 3
    assert payload["phase_timings_count"] == 11
    assert payload["phase_timings_truncated"] is True
    payload["phase_timings_count"] = saved_count
    path.write_text(json.dumps(payload))
    with progress.observe_phase(tmp_path, "bounded", "merge"):
        pass
    restored = json.loads(path.read_text())
    assert len(restored["phase_timings"]) == 3
    assert restored["phase_timings_count"] == (101 if saved_count == 100 else 4)
    assert restored["phase_timings_truncated"] is True


def test_sweet_full_uses_56_workers_by_default() -> None:
    assert VALIDATION_PRESETS["sweet-full"]["workers"] == 56
    assert pipeline.DEFAULT_WORKERS == 56
