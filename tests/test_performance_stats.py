"""Estatísticas comparativas e gate de qualidade operacional."""

from __future__ import annotations

import iptv_pipeline


def test_performance_uses_robust_median_and_marks_large_drop_critical() -> None:
    history = [
        {"date": "2026-07-18", "valid": 19896, "total": 38052, "success_rate": 52.3},
        {"date": "2026-07-19", "valid": 19810, "total": 38238, "success_rate": 51.8},
        {"date": "2026-07-20", "valid": 19951, "total": 35245, "success_rate": 56.6},
        {"date": "2026-07-21", "valid": 14954, "total": 35121, "success_rate": 42.6},
    ]
    performance = iptv_pipeline._performance_summary(
        today="2026-07-21",
        metrics={
            "validated_entries": 14954,
            "checked_entries": 35121,
            "normalized_entries": 35121,
            "logos_accessible": 14000,
        },
        history=history,
        source_health={"fetch_total": 629, "fetch_failed": 2},
    )

    assert performance["status"] == "critical"
    assert performance["baseline"]["valid_median"] == 19896
    assert performance["vs_baseline"]["valid_delta_pct"] < -24
    assert any(alert["code"] == "functional_drop" for alert in performance["alerts"])


def test_performance_stays_healthy_inside_normal_variation() -> None:
    history = [
        {"date": "2026-07-18", "valid": 19800, "total": 38000, "success_rate": 52.1},
        {"date": "2026-07-19", "valid": 20000, "total": 38200, "success_rate": 52.4},
        {"date": "2026-07-20", "valid": 19900, "total": 38100, "success_rate": 52.2},
    ]
    performance = iptv_pipeline._performance_summary(
        today="2026-07-21",
        metrics={
            "validated_entries": 19750,
            "checked_entries": 37900,
            "normalized_entries": 37900,
            "logos_accessible": 15000,
        },
        history=history,
        source_health={"fetch_total": 600, "fetch_failed": 1},
    )

    assert performance["status"] == "healthy"
    assert performance["alerts"] == []


def test_source_health_compares_each_source_to_its_own_previous_result(
    project_env,
) -> None:
    summary = iptv_pipeline._source_health_summary(
        fetch_rows=[
            {"name": "a", "status": "ok"},
            {"name": "b", "status": "fail"},
            {"name": "c", "status": "recovered"},
            {"name": "d", "status": "backoff", "backoff_skipped": True},
            {"name": "e", "status": "recovered", "backoff_skipped": True},
        ],
        ranking=[
            {"source": "a", "total": 100, "valid": 50, "success_rate": 50.0},
            {"source": "small", "total": 2, "valid": 0, "success_rate": 0.0},
        ],
        previous_ranking=[
            {"source": "a", "total": 100, "valid": 90, "success_rate": 90.0}
        ],
    )

    assert summary["fetch_ok"] == 1
    assert summary["fetch_failed"] == 1
    assert summary["fetch_usable"] == 3
    assert summary["fetch_recovered"] == 2
    assert summary["fetch_backoff_skipped"] == 2
    assert summary["fetch_success_pct"] == 60.0
    assert summary["regressions"][0]["source"] == "a"
    assert summary["regressions"][0]["rate_delta_pp"] == -40.0
    assert summary["zero_valid"] == 0  # fonte minúscula não vira ruído operacional


def test_performance_history_keeps_two_runs_per_day_without_duplicates(
    project_env,
) -> None:
    first = {"run_id": "run-02", "date": "2026-07-21", "valid": 20000}
    afternoon = {"run_id": "run-14", "date": "2026-07-21", "valid": 15000}

    iptv_pipeline._record_performance_run(first)
    iptv_pipeline._record_performance_run({**first, "valid": 19950})
    history = iptv_pipeline._record_performance_run(afternoon)

    assert len(history) == 2
    assert [row["run_id"] for row in history] == ["run-02", "run-14"]
    assert history[0]["valid"] == 19950
