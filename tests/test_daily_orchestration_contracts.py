"""Contratos de orquestração do run diário e do full quality gate integrado."""

from __future__ import annotations

import json

import iptv_pipeline as pipeline
import pytest
from iptv_pipeline import PipelineRun, pipeline_run

from iptv_pipeline import (
    _daily_refresh_in_run,
    resolve_full_gate_mode,
    resolve_full_max_transient_pct,
    today_str,
)


def _stage(run_id: str) -> dict[str, object]:
    return {"run_id": run_id, "status": "completed"}


def _validation_payload(run_id: str, *, coherent: bool = True) -> dict[str, object]:
    payload: dict[str, object] = {
        **_stage(run_id),
        "metrics_contract": {
            "schema": "streamworks-validation-metrics/v1",
            "valid": True,
        },
        "total_checked": 4,
        "tested_total": 3,
        "valid": 2,
        "invalid": 1,
        "not_tested": 1,
        "not_tested_reasons": {"unsupported_drm": 1},
        "published": 2,
        "hysteresis": {"held": 0},
        "transient_unresolved": 0 if coherent else 21,
        "cache_hits": 0,
        "fresh_tested": 3,
        "fresh_valid": 2,
        "http_preflight_enabled": True,
        "active_probe": True,
        "host_prefilter_enabled": False,
        "circuit_breaker_enabled": False,
        "ffmpeg_memory_limit_mib": 640,
    }
    if not coherent:
        payload["total_checked"] = 100
        payload["tested_total"] = 100
        payload["not_tested"] = 0
        payload["not_tested_reasons"] = {}
        payload["published"] = 80
        payload["fresh_tested"] = 100
        payload["fresh_valid"] = 80
    return payload


def _install_stage_fakes(monkeypatch, run_id: str, *, coherent: bool = True) -> None:
    monkeypatch.setattr(pipeline, "discover_sources", lambda: [])
    monkeypatch.setattr(
        pipeline,
        "fetch_sources",
        lambda: {**_stage(run_id), "total": 10, "fail": 1, "backoff_skipped": 0},
    )
    monkeypatch.setattr(
        pipeline,
        "validate_epg_sources",
        lambda: {**_stage(run_id), "total": 2, "tested": 2, "invalid": 0},
    )
    monkeypatch.setattr(
        pipeline, "merge_playlists", lambda: {**_stage(run_id), "entries": 5}
    )
    monkeypatch.setattr(
        pipeline, "normalize_playlist", lambda: {**_stage(run_id), "entries_out": 4}
    )
    monkeypatch.setattr(
        pipeline,
        "validate_playlist",
        lambda **_kwargs: _validation_payload(run_id, coherent=coherent),
    )
    monkeypatch.setattr(
        pipeline,
        "build_profiles",
        lambda: {**_stage(run_id), "profiles": [{"slug": "all", "entries": 4}]},
    )
    monkeypatch.setattr(
        pipeline,
        "scan_logos",
        lambda _path: {
            **_stage(run_id),
            "streams_total": 2,
            "streams_with_accessible_logo": 1,
            "streams_without_accessible_logo": 1,
        },
    )
    monkeypatch.setattr(pipeline, "build_stats", lambda _date: {"entries": 4})
    monkeypatch.setattr(pipeline, "render_dashboard", lambda _stats: "dashboard.html")
    monkeypatch.setattr(pipeline, "archive_outputs", lambda: "archive")
    monkeypatch.setattr(
        pipeline, "publish_snapshot", lambda run, **_kwargs: f"snap-{run.run_id}"
    )
    monkeypatch.setattr(pipeline, "sync_legacy_current", lambda *_args, **_kwargs: None)


def test_daily_refresh_records_gate_artifacts_in_audit_mode(
    project_env, monkeypatch
) -> None:
    run = PipelineRun.create([])
    monkeypatch.setenv("IPTV_FULL_QUALITY_GATE", "1")
    monkeypatch.setenv("IPTV_FULL_GATE_MODE", "audit")
    _install_stage_fakes(monkeypatch, run.run_id, coherent=True)

    with pipeline_run(run):
        report = _daily_refresh_in_run(run, project_env["current"])

    report_date = report["report_date"]
    assert report_date == today_str()
    report_dir = project_env["reports"] / report_date

    quality = json.loads(
        (report_dir / f"quality-{run.run_id}.json").read_text(encoding="utf-8")
    )
    assert quality["ok"] is True
    assert quality["gate_mode"] == "audit"

    audit = json.loads(
        (report_dir / f"full-candidate-audit-{run.run_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert audit["ok"] is True
    assert audit["metrics"]["streams_total"] == 4

    durations = report["stage_durations_seconds"]
    assert set(durations) == {
        "discover",
        "fetch",
        "epgs",
        "merge",
        "normalize",
        "validate",
        "profiles",
        "logos",
        "stats",
        "dashboard",
        "archive",
    }
    assert report["stage_timings"]["fetch"]["items"] == 10
    assert report["snapshot"] == f"snap-{run.run_id}"
    assert report["stats"]["stage_durations_seconds"] == durations


def test_daily_refresh_enforcing_gate_blocks_publication(
    project_env, monkeypatch
) -> None:
    run = PipelineRun.create([])
    monkeypatch.setenv("IPTV_FULL_QUALITY_GATE", "1")
    monkeypatch.setenv("IPTV_FULL_GATE_MODE", "enforcing")
    _install_stage_fakes(monkeypatch, run.run_id, coherent=False)

    with pytest.raises(RuntimeError, match="Full quality gate"):
        with pipeline_run(run):
            _daily_refresh_in_run(run, project_env["current"])

    report_dir = project_env["reports"] / today_str()
    quality = json.loads(
        (report_dir / f"quality-{run.run_id}.json").read_text(encoding="utf-8")
    )
    assert quality["ok"] is False
    assert any("transit" in error for error in quality["errors"])


def test_daily_refresh_marks_failed_stage_in_manifest(project_env, monkeypatch) -> None:
    run = PipelineRun.create([])

    def exploding_fetch():
        raise RuntimeError("fonte explodiu")

    monkeypatch.setattr(pipeline, "discover_sources", lambda: [])
    monkeypatch.setattr(pipeline, "fetch_sources", exploding_fetch)

    with pytest.raises(RuntimeError, match="fonte explodiu"):
        with pipeline_run(run):
            _daily_refresh_in_run(run, project_env["current"])

    manifest = json.loads(
        next(project_env["reports"].glob(f"*/run-{run.run_id}.json")).read_text(
            encoding="utf-8"
        )
    )
    assert manifest["status"] == "failed"
    assert manifest["stage_timings"]["fetch"]["status"] == "failed"


def test_full_gate_resolvers_validate_environment(monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "DEFAULT_FULL_GATE_MODE", "audit")
    monkeypatch.delenv("IPTV_FULL_GATE_MODE", raising=False)
    assert resolve_full_gate_mode() == "audit"

    monkeypatch.setenv("IPTV_FULL_GATE_MODE", "  ENFORCING  ")
    assert resolve_full_gate_mode() == "enforcing"

    monkeypatch.setenv("IPTV_FULL_GATE_MODE", "bogus")
    assert resolve_full_gate_mode() == "audit"

    monkeypatch.delenv("IPTV_FULL_GATE_MODE", raising=False)
    monkeypatch.setattr(pipeline, "DEFAULT_FULL_GATE_MODE", "nonsense")
    assert resolve_full_gate_mode() == "enforcing"

    monkeypatch.setattr(pipeline, "DEFAULT_FULL_MAX_TRANSIENT_PCT", 15.0)
    monkeypatch.delenv("IPTV_FULL_MAX_TRANSIENT_PCT", raising=False)
    assert resolve_full_max_transient_pct() == 15.0

    monkeypatch.setenv("IPTV_FULL_MAX_TRANSIENT_PCT", "42.5")
    assert resolve_full_max_transient_pct() == 42.5

    monkeypatch.setenv("IPTV_FULL_MAX_TRANSIENT_PCT", "150")
    assert resolve_full_max_transient_pct() == 15.0

    monkeypatch.setenv("IPTV_FULL_MAX_TRANSIENT_PCT", "abc")
    assert resolve_full_max_transient_pct() == 15.0

    monkeypatch.delenv("IPTV_FULL_MAX_TRANSIENT_PCT", raising=False)
    monkeypatch.setattr(pipeline, "DEFAULT_FULL_MAX_TRANSIENT_PCT", "not-a-number")
    assert resolve_full_max_transient_pct() == 20.0


def test_daily_refresh_rejects_unknown_validation_preset(project_env) -> None:
    run = PipelineRun.create([])

    with pipeline_run(run):
        with pytest.raises(ValueError, match="preset de validação inválido"):
            _daily_refresh_in_run(
                run, project_env["current"], validation_preset="nao-existe"
            )


def test_daily_refresh_worker_override_and_audit_failures(
    project_env, monkeypatch
) -> None:
    """Gate em audit publica mesmo reprovado; workers inválidos caem no preset."""
    preset = next(iter(pipeline.VALIDATION_PRESETS))
    seen: list[dict] = []
    logs: list[str] = []
    monkeypatch.setenv("IPTV_FULL_QUALITY_GATE", "1")
    monkeypatch.setenv("IPTV_FULL_GATE_MODE", "audit")
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )
    # Vazio (só espaços) é ausência de override: vale o preset sem aviso.
    for workers in ("abc", "7", "  "):
        run = PipelineRun.create([])
        _install_stage_fakes(monkeypatch, run.run_id, coherent=False)
        monkeypatch.setattr(
            pipeline,
            "validate_playlist",
            lambda **kwargs: (
                seen.append(kwargs) or _validation_payload(run.run_id, coherent=False)
            ),
        )
        monkeypatch.setattr(
            pipeline,
            "full_candidate_gate",
            lambda _report: {"ok": False, "failures": ["poucos canais"]},
        )
        # Run full anterior concluído entra como baseline do quality gate.
        prior_dir = project_env["reports"] / "2026-01-01"
        prior_dir.mkdir(parents=True, exist_ok=True)
        (prior_dir / "run-prior.json").write_text(
            json.dumps(
                {
                    "run_type": "full",
                    "status": "completed",
                    "run_id": "prior",
                    "started_at": "2026-01-01T00:00:00",
                    "stages": {"validate": _validation_payload("prior")},
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("IPTV_PRESET_WORKERS", workers)
        with pipeline_run(run):
            report = _daily_refresh_in_run(
                run, project_env["current"], validation_preset=preset
            )
        assert report["snapshot"] == f"snap-{run.run_id}"
    assert seen[0]["workers"] == pipeline.VALIDATION_PRESETS[preset].get(
        "workers", seen[0]["workers"]
    )
    assert seen[1]["workers"] == 7
    assert seen[2]["workers"] == seen[0]["workers"]
    assert sum("IPTV_PRESET_WORKERS inválido" in line for line in logs) == 1
    assert any("IPTV_PRESET_WORKERS inválido" in line for line in logs)
    assert any("Full candidate gate" in line for line in logs)
    assert any("Full quality gate" in line for line in logs)


def test_daily_refresh_enforcing_candidate_gate_blocks(
    project_env, monkeypatch
) -> None:
    run = PipelineRun.create([])
    monkeypatch.setenv("IPTV_FULL_QUALITY_GATE", "1")
    monkeypatch.setenv("IPTV_FULL_GATE_MODE", "enforcing")
    _install_stage_fakes(monkeypatch, run.run_id, coherent=True)
    monkeypatch.setattr(
        pipeline,
        "full_candidate_gate",
        lambda _report: {"ok": False, "failures": ["poucos canais"]},
    )
    with pytest.raises(RuntimeError, match="Full candidate gate"):
        with pipeline_run(run):
            _daily_refresh_in_run(run, project_env["current"])


def test_daily_refresh_skips_logo_scan_when_disabled(project_env, monkeypatch) -> None:
    run = PipelineRun.create([])
    _install_stage_fakes(monkeypatch, run.run_id, coherent=True)
    scanned: list[object] = []
    monkeypatch.setattr(pipeline, "scan_logos", scanned.append)
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_SCAN", False)

    with pipeline_run(run):
        report = _daily_refresh_in_run(run, project_env["current"])

    assert scanned == []
    assert "logos" not in report
    assert "logos" not in report["stage_durations_seconds"]


def test_daily_cli_summary_ignores_missing_snapshot_fields() -> None:
    summary = pipeline.daily_cli_summary(
        {
            "run_id": "r1",
            "status": "completed",
            "stats": {"metrics": {"valid": 3}},
            "snapshot": {"run_id": "r1", "pointer": None, "artifacts": 2},
        }
    )
    assert summary["snapshot"] == {"run_id": "r1", "artifacts": 2}
    assert summary["metrics"] == {"valid": 3}
    bare = pipeline.daily_cli_summary({"snapshot": "snap-r1", "stats": None})
    assert bare == {"run_id": "", "status": "", "metrics": {}, "snapshot": {}}


def test_daily_checks_network_again_before_publishing(project_env, monkeypatch):
    import daily_network

    run = PipelineRun.create([])
    _install_stage_fakes(monkeypatch, run.run_id)
    monkeypatch.setenv("IPTV_DAILY_NETWORK_GUARD", "1")
    monkeypatch.setattr(daily_network, "_probe", lambda url: "ok")
    with pipeline_run(run):
        report = _daily_refresh_in_run(run, project_env["current"])
    samples = report["network_health"]["samples"]
    assert [row["stage"] for row in samples] == ["start", "validate", "publish"]
    assert report["status"] == "published"


def test_daily_records_stage_timings_without_cgroup_files(project_env, monkeypatch):
    run = PipelineRun.create([])
    _install_stage_fakes(monkeypatch, run.run_id)
    sampler = pipeline.StageResources
    monkeypatch.setattr(
        pipeline, "StageResources", lambda: sampler(project_env["tmp"] / "missing")
    )
    with pipeline_run(run):
        report = _daily_refresh_in_run(run, project_env["current"])
    assert "validate" in report["stage_timings"]
    assert all("cgroup" not in row for row in report["stage_timings"].values())
