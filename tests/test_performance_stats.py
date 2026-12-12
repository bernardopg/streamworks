"""Estatísticas comparativas e gate de qualidade operacional."""

from __future__ import annotations

import pytest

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
    drop = next(a for a in performance["alerts"] if a["code"] == "functional_drop")
    # pt-BR no Hub e no Telegram: vírgula decimal, nunca "24.8%".
    assert drop["message"] == "streams funcionais 24,8% abaixo da mediana"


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


def test_success_rate_ignores_streams_that_were_never_tested() -> None:
    """Pulado pelo circuit-breaker não é falha: fica fora do denominador.

    Números reais de 2026-08-03: 27511 no pool, 2193 pulados sem teste e 13511
    válidos. Dividindo pelo pool a taxa cai para 49,1% e abre alerta; dividindo
    pelos 25318 realmente testados ela fica em 53,4%, dentro da variação normal.
    """
    history = [
        {"date": "2026-08-01", "valid": 15353, "total": 29289, "success_rate": 54.9},
        {"date": "2026-08-02", "valid": 14086, "total": 28100, "success_rate": 53.4},
        {"date": "2026-08-03", "valid": 15188, "total": 29177, "success_rate": 54.7},
    ]
    metrics = {
        "validated_entries": 13511,
        "checked_entries": 27511,
        "validation_not_tested": 2193,
        "normalized_entries": 27511,
        "logos_accessible": 11000,
    }
    performance = iptv_pipeline._performance_summary(
        today="2026-08-03",
        metrics=metrics,
        history=history,
        source_health={"fetch_total": 1444, "fetch_failed": 1},
    )

    assert performance["current"]["tested"] == 25318
    assert performance["current"]["not_tested"] == 2193
    assert performance["current"]["success_rate"] == 53.37
    # O pool continua sendo o baseline de volume, só a taxa muda de denominador.
    assert performance["current"]["checked"] == 27511
    assert not any(
        alert["code"] == "success_rate_drop" for alert in performance["alerts"]
    )

    contaminated = dict(metrics, validation_not_tested=0)
    raw = iptv_pipeline._performance_summary(
        today="2026-08-03",
        metrics=contaminated,
        history=history,
        source_health={"fetch_total": 1444, "fetch_failed": 1},
    )
    assert raw["current"]["success_rate"] == 49.11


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


def test_performance_never_reports_healthy_below_absolute_success_floor() -> None:
    history = [
        {"date": "2026-08-11", "valid": 15000, "total": 45000, "success_rate": 34.0},
        {"date": "2026-08-12", "valid": 15100, "total": 45000, "success_rate": 34.2},
        {"date": "2026-08-13", "valid": 15200, "total": 45000, "success_rate": 34.4},
    ]
    collapsed = iptv_pipeline._performance_summary(
        today="2026-08-14",
        metrics={
            "validated_entries": 5000,
            "checked_entries": 45000,
            "validation_not_tested": 0,
            "normalized_entries": 45000,
            "logos_accessible": 10000,
        },
        history=history,
        source_health={"fetch_total": 100, "fetch_failed": 0},
    )

    assert collapsed["status"] == "critical"
    assert any(alert["code"] == "below_success_slo" for alert in collapsed["alerts"])

    # Série normal (21-40%): o piso antigo de 45% marcava critical em todos os
    # runs; o piso de colapso (20%) deixa passar e os gates relativos julgam.
    normal = iptv_pipeline._performance_summary(
        today="2026-08-14",
        metrics={
            "validated_entries": 15300,
            "checked_entries": 45000,
            "validation_not_tested": 0,
            "normalized_entries": 45000,
            "logos_accessible": 10000,
        },
        history=history,
        source_health={"fetch_total": 100, "fetch_failed": 0},
    )
    assert not any(alert["code"] == "below_success_slo" for alert in normal["alerts"])


def test_source_health_classifies_fetch_failure_reasons(project_env) -> None:
    summary = iptv_pipeline._source_health_summary(
        fetch_rows=[
            {"name": "dns", "status": "fail", "detail": "DNS não resolve"},
            {"name": "timeout", "status": "fail", "detail": "timed out"},
            {"name": "mirror", "status": "fail", "detail": "cache expirado sem mirror"},
            {"name": "client", "status": "fail", "detail": "http=404"},
            {"name": "ok", "status": "ok", "detail": "http=200"},
        ],
        ranking=[],
        previous_ranking=[],
    )

    assert summary["failure_reasons"] == {
        "dns": 1,
        "http_4xx": 1,
        "mirror_expired": 1,
        "timeout": 1,
    }


def test_comparison_history_falls_back_when_only_slot_and_image_change() -> None:
    cohort = {
        "cohort_key": "new",
        "run_kind": "daily",
        "preset": "sweet-full",
        "config_hash": "config-a",
        "egress_id": "egress-a",
    }
    history = [
        {
            **cohort,
            "cohort_key": "old",
            "slot": "daily-02",
            "image_digest": "old-image",
            "run_id": "previous",
        }
    ]

    selected, scope = iptv_pipeline._select_comparison_history(history, cohort)

    assert [row["run_id"] for row in selected] == ["previous"]
    assert scope == "compatible_egress"


def test_comparison_history_never_mixes_run_kinds() -> None:
    cohort = {
        "cohort_key": "new",
        "run_kind": "daily",
        "preset": "sweet-full",
        "config_hash": "config-a",
        "egress_id": "egress-a",
    }
    history = [{**cohort, "cohort_key": "old", "run_kind": "full"}]

    selected, scope = iptv_pipeline._select_comparison_history(history, cohort)

    assert selected == []
    assert scope == "unavailable"


def test_comparison_history_relaxes_until_scope_has_min_runs() -> None:
    """Config e egress mudavam a cada run e o baseline nunca se formava."""
    cohort = {
        "cohort_key": "new",
        "run_kind": "daily",
        "preset": "sweet-full",
        "config_hash": "config-new",
        "egress_id": "egress-new",
    }
    same_egress = {**cohort, "cohort_key": "a", "run_id": "same-egress"}
    other = [
        {**cohort, "cohort_key": f"o{i}", "config_hash": "config-old", "run_id": str(i)}
        for i in range(3)
    ]

    selected, scope = iptv_pipeline._select_comparison_history(
        [same_egress, *other], cohort
    )

    assert scope == "compatible_kind"
    assert len(selected) == 4

    selected, scope = iptv_pipeline._select_comparison_history(
        [same_egress, *other], cohort, min_runs=1
    )
    assert scope == "compatible_egress"
    assert [row["run_id"] for row in selected] == ["same-egress"]


@pytest.mark.parametrize(
    ("fetch_total", "fetch_failed", "expected"),
    [
        # 3 de 20 (15%): crítico.
        (20, 3, "critical"),
        # 3 de 629 (0,5%): número absoluto não avisa mais, só a proporção.
        (629, 3, None),
        # 24 de 1782 (1,3%): o caso que deixava o catálogo sempre "degradado".
        (1782, 24, None),
        # 3 de 100 (3%): no limite, é aviso.
        (100, 3, "warning"),
        # 54 de 1782 (3,03%): aviso.
        (1782, 54, "warning"),
        # 1 de 10 (10%): poucas falhas, mas proporção alta, é aviso.
        (10, 1, "warning"),
        # 1 de 629: ruído, sem alerta.
        (629, 1, None),
        # Sem fetch nenhum não há proporção.
        (0, 0, None),
    ],
)
def test_fetch_failures_alert_by_share(
    fetch_total: int, fetch_failed: int, expected: str | None
) -> None:
    performance = iptv_pipeline._performance_summary(
        today="2026-07-21",
        metrics={"validated_entries": 100, "checked_entries": 200},
        history=[],
        source_health={"fetch_total": fetch_total, "fetch_failed": fetch_failed},
    )
    levels = [
        alert["level"]
        for alert in performance["alerts"]
        if alert["code"] == "source_fetch_failures"
    ]
    assert levels == ([expected] if expected else [])


def test_operational_run_compares_against_previous_run_ranking(
    project_env, monkeypatch
) -> None:
    import json

    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "daily")
    monkeypatch.setenv("STREAMWORKS_RUN_PRESET", "balanced")
    monkeypatch.setenv("STREAMWORKS_EGRESS_ID", "lan")
    folder = project_env["reports"] / iptv_pipeline.today_str()
    folder.mkdir(parents=True, exist_ok=True)

    def write_validation(valid: int) -> None:
        ranking = [
            {"source": "a", "total": 10, "tested": 10, "valid": valid},
        ]
        (folder / "validation.json").write_text(
            json.dumps(
                {
                    "run_id": f"run-{valid}",
                    "valid": valid,
                    "total_checked": 10,
                    "source_ranking": ranking,
                }
            ),
            encoding="utf-8",
        )

    outputs = []
    for valid in (8, 4):
        write_validation(valid)
        outputs.append(iptv_pipeline.build_stats())

    second = outputs[1]
    # Run operacional: o baseline vem só do histórico persistido da coorte, não
    # do fallback legado por data.
    assert second["performance"]["baseline"]["runs"] == 1
    assert second["performance"]["baseline"]["scope"] != "legacy_partial"
    # O ranking anterior vem do ponto persistido do run anterior.
    top = second["source_health"]["top_contributors"][0]
    assert (top["previous_valid"], top["valid_delta"]) == (8, -4)


def test_performance_points_without_run_id_accumulate(project_env) -> None:
    first = iptv_pipeline._record_performance_run({"date": "2026-07-20", "valid": 1})
    second = iptv_pipeline._record_performance_run({"date": "2026-07-20", "valid": 2})
    assert len(first) == 1
    # Sem run_id não há como identificar o ponto: nada é substituído.
    assert [row["valid"] for row in second] == [1, 2]


# AUD-44: mudança deliberada de fontes (AUD-41, só fontes brasileiras) saía como
# "degradação crítica" porque a configuração nova ainda não tinha 3 runs e a
# comparação caía para ``compatible_kind``. Números sintéticos com a mesma
# forma do daily de 2026-12-11: pool -74%, válidos -59%, taxa melhor. Como lá,
# o run avaliado é o 2º da configuração nova (1 anterior + ele = "2/3 runs").
_OLD_CONFIG_RUNS = [
    {
        "date": f"2026-12-0{i}",
        "valid": 100000,
        "total": 200000,
        "success_rate": 50.0,
        "sources_total": 1751,
    }
    for i in range(1, 6)
]
_NEW_CONFIG_RUNS = [
    {
        "date": f"2026-12-0{i}",
        "valid": 41000,
        "total": 52000,
        "success_rate": 78.8,
        "sources_total": 175,
    }
    for i in range(6, 7)
]


def _config_change_summary(
    *,
    valid: int = 41000,
    checked: int = 52000,
    scope: str = "compatible_kind",
    config_runs: int | None = 2,
    fetch_failed: int = 0,
    sources: int = 175,
    history: list[dict] | None = None,
) -> dict:
    return iptv_pipeline._performance_summary(
        today="2026-12-08",
        metrics={"validated_entries": valid, "checked_entries": checked},
        history=[*_OLD_CONFIG_RUNS, *_NEW_CONFIG_RUNS] if history is None else history,
        source_health={"fetch_total": sources, "fetch_failed": fetch_failed},
        comparison_scope=scope,
        current_config_runs=config_runs,
    )


def test_new_source_config_forms_a_baseline_instead_of_critical() -> None:
    performance = _config_change_summary()

    assert performance["vs_baseline"]["checked_delta_pct"] == -74.0
    assert performance["vs_baseline"]["valid_delta_pct"] == -59.0
    assert performance["status"] == "warming_up"
    assert performance["baseline"]["reason"] == "config_changed"
    assert performance["baseline"]["scope"] == "compatible_kind"
    assert performance["baseline"]["current_config_runs"] == 2
    assert performance["baseline"]["config_min_runs"] == 3
    assert performance["baseline"]["sources_median"] == 1751
    assert performance["alerts"] == [
        {
            "level": "info",
            "code": "config_changed",
            "message": (
                "configuração de fontes mudou: fontes 1.751 → 175, pool -74,0% e "
                "válidos -59,0% vs mediana; baseline nova em formação (2/3 runs)"
            ),
        }
    ]
    # Contexto não desconta o score.
    assert performance["quality_score"] == 100


def test_third_run_of_the_new_config_still_forms_the_baseline() -> None:
    """3/3 conta o atual: só há 2 anteriores e o escopo ainda é o largo."""
    performance = _config_change_summary(config_runs=3)

    assert performance["status"] == "warming_up"
    assert performance["baseline"]["current_config_runs"] == 3
    assert performance["alerts"][0]["message"].endswith("(3/3 runs)")


def test_same_drop_with_stable_pool_stays_critical() -> None:
    performance = _config_change_summary(checked=196000)

    assert performance["status"] == "critical"
    assert "reason" not in performance["baseline"]
    codes = {alert["code"]: alert["level"] for alert in performance["alerts"]}
    assert codes["functional_drop"] == "critical"
    assert "config_changed" not in codes


def test_new_config_with_falling_rate_keeps_alarming() -> None:
    # Pool -74%, mas a taxa cai: 10.400/52.000 = 20,0%, -30 pp vs mediana.
    performance = _config_change_summary(valid=10400)

    assert performance["status"] == "critical"
    assert "reason" not in performance["baseline"]
    codes = {alert["code"] for alert in performance["alerts"]}
    assert {"functional_drop", "success_rate_drop"} <= codes
    assert "config_changed" not in codes


def test_config_change_with_fetch_warning_is_degraded_with_context() -> None:
    # 12/175 (6,9%) é aviso: o run fica degradado por isso, não crítico.
    performance = _config_change_summary(fetch_failed=12)

    assert performance["status"] == "degraded"
    assert performance["baseline"]["reason"] == "config_changed"
    levels = {alert["code"]: alert["level"] for alert in performance["alerts"]}
    assert levels == {"config_changed": "info", "source_fetch_failures": "warning"}
    assert performance["quality_score"] == 90


def test_config_with_enough_runs_compares_normally() -> None:
    performance = _config_change_summary(scope="compatible_config", config_runs=4)

    assert performance["status"] == "critical"
    assert "reason" not in performance["baseline"]
    assert performance["baseline"]["scope"] == "compatible_config"
    assert any(a["code"] == "functional_drop" for a in performance["alerts"])


@pytest.mark.parametrize(
    ("valid", "checked", "config_runs"),
    [
        # Pool cresce enquanto os válidos caem: não é efeito da mudança.
        (41000, 300000, 2),
        # Sem config_hash conhecido não há como afirmar a mudança.
        (41000, 52000, None),
        # Configuração com 3 runs anteriores (4 contando o atual), mesmo que o
        # escopo seja o mais largo.
        (41000, 52000, 4),
    ],
)
def test_config_change_requires_every_condition(
    valid: int, checked: int, config_runs: int | None
) -> None:
    performance = _config_change_summary(
        valid=valid, checked=checked, config_runs=config_runs
    )

    assert "reason" not in performance["baseline"]
    assert performance["status"] in {"critical", "degraded"}


def test_automatic_config_change_without_source_change_stays_critical() -> None:
    """Quarentena/revive reescrevem sources.txt e mudam o config_hash.

    Pool -40%, válidos -40% e taxa estável com o mesmo número de fontes é a
    queda de uma fonte ou host grande, não mudança deliberada de fontes.
    """
    history = [{**row, "sources_total": 1751} for row in [*_OLD_CONFIG_RUNS[:5]]]
    performance = _config_change_summary(
        valid=60000, checked=120000, sources=1751, history=history
    )

    assert performance["vs_baseline"]["checked_delta_pct"] == -40.0
    assert performance["vs_baseline"]["success_rate_delta_pp"] == 0.0
    assert performance["status"] == "critical"
    assert "reason" not in performance["baseline"]
    codes = {alert["code"]: alert["level"] for alert in performance["alerts"]}
    assert codes == {"functional_drop": "critical"}


@pytest.mark.parametrize(
    ("sources", "history_sources"),
    [
        # Variação de 2% do número de fontes: troca automática, abaixo de 10%.
        (1716, 1751),
        # Run atual sem fetch_total: não há como afirmar a mudança.
        (0, 1751),
        # Histórico antigo sem sources_total.
        (175, None),
    ],
)
def test_config_change_requires_a_real_source_count_change(
    sources: int, history_sources: int | None
) -> None:
    history = [
        {key: value for key, value in row.items() if key != "sources_total"}
        | ({"sources_total": history_sources} if history_sources else {})
        for row in _OLD_CONFIG_RUNS
    ]
    performance = _config_change_summary(sources=sources, history=history)

    assert "reason" not in performance["baseline"]
    assert performance["status"] == "critical"


def test_current_config_runs_counts_only_the_same_config() -> None:
    cohort = {"run_kind": "daily", "preset": "balanced", "config_hash": "new"}
    history = [
        {**cohort, "run_id": "a"},
        {**cohort, "run_id": "b"},
        {**cohort, "run_id": "current"},
        {**cohort, "config_hash": "old", "run_id": "c"},
        {**cohort, "run_kind": "full", "run_id": "d"},
    ]

    # Inclui o run atual: 2 anteriores + ele = "3/3 runs".
    assert (
        iptv_pipeline._current_config_runs(history, cohort, exclude_run_id="current")
        == 3
    )
    assert iptv_pipeline._current_config_runs([], cohort) == 1
    assert (
        iptv_pipeline._current_config_runs(
            history, {**cohort, "config_hash": "unknown"}
        )
        is None
    )


def test_build_stats_marks_new_source_config_as_warming_up(
    project_env, monkeypatch
) -> None:
    import json

    cohort = {
        "run_kind": "daily",
        "preset": "balanced",
        "slot": "manual",
        "config_hash": "config-new",
        "image_digest": "img",
        "egress_id": "lan",
        "cohort_key": "new",
        "attempt": "0",
    }
    old = [
        {
            **cohort,
            **row,
            "config_hash": "config-old",
            "cohort_key": "old",
            "run_id": f"old-{index}",
        }
        for index, row in enumerate(_OLD_CONFIG_RUNS)
    ]
    new = [
        {**cohort, **row, "run_id": f"new-{index}"}
        for index, row in enumerate(_NEW_CONFIG_RUNS)
    ]
    monkeypatch.setattr(iptv_pipeline, "_operational_run_metadata", lambda: cohort)
    monkeypatch.setattr(iptv_pipeline, "_load_performance_history", lambda: old + new)
    folder = project_env["reports"] / iptv_pipeline.today_str()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "validation.json").write_text(
        json.dumps({"run_id": "current", "valid": 41000, "total_checked": 52000}),
        encoding="utf-8",
    )
    # 175 fontes no fetch do run atual, contra 1.751 da configuração antiga.
    (folder / "fetch.json").write_text(
        json.dumps([{"name": f"br-{i}", "status": "ok"} for i in range(175)]),
        encoding="utf-8",
    )

    performance = iptv_pipeline.build_stats()["performance"]

    assert performance["baseline"]["scope"] == "compatible_kind"
    assert performance["baseline"]["current_config_runs"] == 2
    assert performance["baseline"]["reason"] == "config_changed"
    assert performance["status"] == "warming_up"
