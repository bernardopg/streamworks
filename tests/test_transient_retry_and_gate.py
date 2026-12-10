"""Retry transitório da fase ativa + full gate auditável + quarentena.

Cobre as correções aplicadas após o full de 2026-09-08
(RuntimeError: falhas transitórias não resolvidas: 27.4%):
- só transitório (timeout/=000/5xx) repete; 403/404 nunca repetem;
- full remoto força gate enforcing com teto 20%;
- hosts com circuito aberto viram sugestão de quarentena.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import iptv_pipeline as pipeline
from iptv_pipeline import (
    resolve_full_gate_mode,
    resolve_full_max_transient_pct,
    suggest_transient_hosts,
)
from iptv_quality import full_candidate_gate, full_quality_gate


def test_transient_for_retry_only_transient() -> None:
    assert pipeline._is_transient_for_retry("timeout") is True
    assert pipeline._is_transient_for_retry("preflight_http=000") is True
    assert pipeline._is_transient_for_retry("[transient] timeout") is True
    assert pipeline._is_transient_for_retry("http=503") is True
    assert pipeline._is_transient_for_retry("http=429") is True
    # Definitivos nunca repetem.
    assert pipeline._is_transient_for_retry("preflight_http=403") is False
    assert pipeline._is_transient_for_retry("http=404") is False
    assert pipeline._is_transient_for_retry("[http] failure=auth; http=403") is False
    assert pipeline._is_transient_for_retry("ok") is False


def test_validate_stream_timed_retries_transient_once(monkeypatch) -> None:
    calls: list[str] = []

    def fake_validate(url, timeout, user_agent, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            return False, "timeout"
        return True, "ok"

    monkeypatch.setattr(pipeline, "validate_stream", fake_validate)
    monkeypatch.setenv("IPTV_ACTIVE_TRANSIENT_RETRIES", "1")
    ok, detail, _ms = pipeline.validate_stream_timed(
        "http://example.test/live.m3u8", 5, "test"
    )
    assert ok is True
    assert calls == ["http://example.test/live.m3u8"] * 2
    assert "retry=1" in detail


def test_validate_stream_timed_does_not_retry_definitive(monkeypatch) -> None:
    calls: list[str] = []

    def fake_validate(url, timeout, user_agent, **kwargs):
        calls.append(url)
        return False, "preflight_http=403"

    monkeypatch.setattr(pipeline, "validate_stream", fake_validate)
    monkeypatch.setenv("IPTV_ACTIVE_TRANSIENT_RETRIES", "3")
    ok, detail, _ms = pipeline.validate_stream_timed(
        "http://example.test/live.m3u8", 5, "test"
    )
    assert ok is False
    assert calls == ["http://example.test/live.m3u8"]
    assert "retry=" not in detail


def test_validate_stream_timed_respects_zero_retries(monkeypatch) -> None:
    calls: list[str] = []

    def fake_validate(url, timeout, user_agent, **kwargs):
        calls.append(url)
        return False, "timeout"

    monkeypatch.setattr(pipeline, "validate_stream", fake_validate)
    monkeypatch.setenv("IPTV_ACTIVE_TRANSIENT_RETRIES", "0")
    ok, _detail, _ms = pipeline.validate_stream_timed(
        "http://example.test/live.m3u8", 5, "test"
    )
    assert ok is False
    assert len(calls) == 1


def test_full_gate_defaults_audit_20(monkeypatch) -> None:
    monkeypatch.delenv("IPTV_FULL_GATE_MODE", raising=False)
    monkeypatch.delenv("IPTV_FULL_MAX_TRANSIENT_PCT", raising=False)
    monkeypatch.setattr(pipeline, "DEFAULT_FULL_GATE_MODE", "audit")
    monkeypatch.setattr(pipeline, "DEFAULT_FULL_MAX_TRANSIENT_PCT", 20.0)
    assert resolve_full_gate_mode() == "audit"
    assert resolve_full_max_transient_pct() == 20.0


def test_full_gate_enforcing_blocks_high_transient() -> None:
    validation = {
        "total_checked": 1000,
        "fresh_tested": 1000,
        "fresh_valid": 400,
        "transient_unresolved": 274,
        "published": 400,
        "hysteresis": {"held": 0},
        "not_tested": 0,
        "cache_hits": 0,
    }
    # 27.4% reprova no teto de 20%.
    assert full_quality_gate(validation, None, max_transient_pct=20.0)["ok"] is False
    # 10% passa.
    validation["transient_unresolved"] = 100
    assert full_quality_gate(validation, None, max_transient_pct=20.0)["ok"] is True


def test_full_quality_gate_reports_coverage_cache_history_and_drop() -> None:
    validation = {
        "total_checked": 100,
        "fresh_tested": 90,
        "fresh_valid": 10,
        "transient_unresolved": 30,
        "published": 20,
        "hysteresis": {"held": 10},
        "not_tested": 10,
        "not_tested_reasons": "invalid",
        "cache_hits": 1,
    }
    previous = {"total_checked": 100, "fresh_valid": 80}

    result = full_quality_gate(
        validation,
        previous,
        max_transient_pct=20,
        max_valid_drop_pct=20,
        max_held_pct=20,
    )

    assert result["ok"] is False
    assert result["transient_pct"] == 30
    assert result["held_pct"] == 50
    assert result["valid_drop_pct"] == 87.5
    assert len(result["errors"]) == 5

    validation.update({"total_checked": 0, "fresh_tested": 0, "fresh_valid": 0})
    result = full_quality_gate(validation, {"total_checked": 1, "fresh_valid": 0})
    assert "nenhum stream confirmado agora" in result["errors"]
    assert result["valid_drop_pct"] is None

    differently_sized_previous = {"total_checked": 1000, "fresh_valid": 800}
    validation.update(
        {
            "total_checked": 100,
            "fresh_tested": 100,
            "fresh_valid": 100,
            "not_tested": 0,
            "not_tested_reasons": {},
            "cache_hits": 0,
            "transient_unresolved": 0,
            "published": 100,
            "hysteresis": {"held": 0},
        }
    )
    assert (
        full_quality_gate(validation, differently_sized_previous)["valid_drop_pct"]
        is None
    )
    stable_previous = {"total_checked": 100, "fresh_valid": 100}
    stable = full_quality_gate(validation, stable_previous)
    assert stable["ok"] is True
    assert stable["valid_drop_pct"] == 0


def _candidate_report() -> dict:
    run_id = "full-1"
    stage = {"run_id": run_id, "status": "completed"}
    return {
        "run_id": run_id,
        "fetch": {**stage, "total": 10, "fail": 1, "backoff_skipped": 0},
        "epgs": {**stage, "total": 2, "tested": 2, "invalid": 0},
        "merge": {**stage, "entries": 5},
        "normalize": {**stage, "entries_out": 4},
        "validate": {
            **stage,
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
            "transient_unresolved": 0,
            "http_preflight_enabled": True,
            "active_probe": True,
            "host_prefilter_enabled": False,
            "circuit_breaker_enabled": False,
            "ffmpeg_memory_limit_mib": 640,
        },
        "profiles": {**stage, "profiles": [{"slug": "all", "entries": 2}]},
        "logos": {
            **stage,
            "streams_total": 2,
            "streams_with_accessible_logo": 1,
            "streams_without_accessible_logo": 1,
        },
    }


def test_full_candidate_gate_reports_missing_artifacts() -> None:
    result = full_candidate_gate({"run_id": "missing"})

    assert result["ok"] is False
    assert result["metrics"] == {
        "sources_tested": 0,
        "source_failures": 0,
        "sources_skipped": 0,
    }
    assert len(result["failures"]) == 8


def test_full_candidate_gate_rejects_invalid_contract_and_empty_profiles() -> None:
    report = _candidate_report()
    report["validate"]["metrics_contract"]["schema"] = "legacy"
    report["profiles"]["profiles"] = []
    report["logos"].update(
        {
            "streams_with_accessible_logo": 2,
            "streams_without_accessible_logo": 0,
        }
    )

    result = full_candidate_gate(report)

    assert result["ok"] is False
    assert any("contrato canônico" in failure for failure in result["failures"])
    assert any("nenhum perfil" in failure for failure in result["failures"])
    assert not any("sem logo" in warning for warning in result["warnings"])


def test_full_candidate_gate_reports_incoherent_artifacts() -> None:
    report = _candidate_report()
    report["fetch"].update(
        {"run_id": "other", "status": "failed", "total": 0, "backoff_skipped": 2}
    )
    report["epgs"].update(
        {"run_id": "other", "status": "failed", "tested": 1, "invalid": 1}
    )
    report["merge"].update({"run_id": "other", "entries": 0})
    report["normalize"].update({"status": "failed", "entries_out": 5})
    report["validate"].update(
        {
            "run_id": "other",
            "status": "failed",
            "metrics_contract": {
                "schema": "streamworks-validation-metrics/v1",
                "valid": False,
            },
            "total_checked": 3,
            "tested_total": 1,
            "valid": 1,
            "invalid": 0,
            "not_tested": 0,
            "not_tested_reasons": "invalid",
            "http_preflight_enabled": False,
            "active_probe": False,
            "host_prefilter_enabled": True,
            "circuit_breaker_enabled": True,
            "ffmpeg_memory_limit_mib": 0,
        }
    )
    report["profiles"].update(
        {
            "run_id": "other",
            "status": "failed",
            "profiles": [{"slug": "empty", "entries": 0}],
        }
    )
    report["logos"].update(
        {
            "run_id": "other",
            "status": "failed",
            "streams_without_accessible_logo": 2,
        }
    )

    result = full_candidate_gate(report)

    assert result["ok"] is False
    assert len(result["failures"]) >= 12
    assert len(result["warnings"]) >= 3


def test_full_candidate_gate_accepts_coherent_artifacts() -> None:
    result = full_candidate_gate(_candidate_report())

    assert result["ok"] is True
    assert result["metrics"]["streams_tested"] == 3
    assert result["metrics"]["streams_not_tested"] == 1
    assert result["failures"] == []


def test_full_candidate_gate_rejects_any_non_drm_coverage_gap() -> None:
    report = _candidate_report()
    report["validate"]["not_tested_reasons"] = {"host_circuit": 1}

    result = full_candidate_gate(report)

    assert result["ok"] is False
    assert any(
        "streams testáveis não testados" in failure for failure in result["failures"]
    )


def test_full_candidate_gate_rejects_incoherent_logo_report() -> None:
    report = _candidate_report()
    report["logos"]["streams_total"] = 3

    result = full_candidate_gate(report)

    assert result["ok"] is False
    assert any("logos: cobertura" in failure for failure in result["failures"])


def test_suggest_transient_hosts_lists_tripped() -> None:
    out = suggest_transient_hosts({"b.test", "a.test"}, {})
    assert [i["host"] for i in out] == ["a.test", "b.test"]
    assert all(i["reason"] == "circuit-open-transient" for i in out)


def test_suggest_transient_hosts_respects_min_urls() -> None:
    out = suggest_transient_hosts(
        {"big.test"},
        {"big.test": 120},
        min_urls=100,
        total_by_host={"big.test": 200},
    )
    assert [i["host"] for i in out] == ["big.test"]
    out = suggest_transient_hosts(
        {"small.test"},
        {"small.test": 2},
        min_urls=100,
        total_by_host={"small.test": 10},
    )
    assert out == []


def test_blocked_hosts_contains_private_and_moveonjoy_siblings() -> None:
    blocked = pipeline.load_blocked_hosts()
    for host in (
        "10.16.100.202",
        "10.16.100.206",
        "10.16.100.248",
        "fl3.moveonjoy.com",
        "fl5.moveonjoy.com",
    ):
        assert host in blocked


def test_probe_in_worker_thread_does_not_open_pipeline_run(monkeypatch) -> None:
    import concurrent.futures as cf

    opened: list[object] = []
    monkeypatch.setattr(pipeline, "pipeline_run", lambda *a: opened.append(a))
    monkeypatch.setattr(
        pipeline, "validate_stream_timed", lambda *_a, **_k: (True, "ok", 1.0)
    )
    with cf.ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(
            pipeline._validate_stream_timed_compat, "http://x/a.m3u8", 5, "ua", {}
        ).result()
    assert result == (True, "ok", 1.0)
    assert opened == []
    assert hasattr(pipeline.validate_playlist, "__wrapped__")


def test_full_gates_count_retry_breaker_skips_as_unresolved_not_gap() -> None:
    """AUD-03: pulo do breaker da 2ª passagem é transitório não resolvido.

    O stream teve um teste fresco inconclusivo; não é buraco de cobertura e
    não é falha testada. O gate passa a ver ``failure_classes`` também.
    """
    validation = {
        "total_checked": 1000,
        "fresh_tested": 950,
        "fresh_valid": 700,
        "transient_unresolved": 10,
        "published": 700,
        "hysteresis": {"held": 0},
        "not_tested": 50,
        "not_tested_reasons": {"retry_circuit": 50},
        "failure_classes": {"transient": 40},
        "cache_hits": 0,
    }
    result = full_quality_gate(validation, None, max_transient_pct=20.0)
    assert result["ok"] is True
    # max(10, 40 + 50) = 90 → 9%.
    assert result["transient_pct"] == 9.0

    validation["failure_classes"] = {"transient": 200}
    blocked = full_quality_gate(validation, None, max_transient_pct=20.0)
    assert blocked["ok"] is False
    assert any("transitórias" in error for error in blocked["errors"])

    # Pulo do breaker principal continua sendo buraco de cobertura na full.
    validation["failure_classes"] = {"transient": 40}
    validation["not_tested_reasons"] = {"host_circuit": 50}
    gap = full_quality_gate(validation, None, max_transient_pct=20.0)
    assert "full sem cobertura fresca integral" in gap["errors"]


def test_full_candidate_gate_accepts_retry_breaker_skips() -> None:
    report = _candidate_report()
    report["validate"]["not_tested_reasons"] = {"retry_circuit": 1}

    result = full_candidate_gate(report)

    assert not any(
        "streams testáveis não testados" in failure for failure in result["failures"]
    )
