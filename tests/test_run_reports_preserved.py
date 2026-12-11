"""AUD-20: daily e full no mesmo dia não apagam os relatórios um do outro."""

from __future__ import annotations

import json

import iptv_pipeline as pipeline


def _day():
    day = pipeline.REPORTS_DIR / pipeline.today_str()
    day.mkdir(parents=True, exist_ok=True)
    return day


def _previous_run(day, run_id: str = "run-full") -> None:
    (day / "validation.json").write_text(
        json.dumps({"run_id": run_id, "valid": 7}), encoding="utf-8"
    )
    (day / "ranking.csv").write_text("fonte,validos\na,7\n", encoding="utf-8")
    (day / f"run-{run_id}.json").write_text("{}", encoding="utf-8")
    (day / f"funnel-{run_id}.json").write_text("{}", encoding="utf-8")
    (day / "normalize-vod.json").write_text("{}", encoding="utf-8")


def test_daily_after_full_moves_the_full_reports_aside(project_env, monkeypatch):
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "daily")
    day = _day()
    _previous_run(day)

    with pipeline.pipeline_run(pipeline.PipelineRun("run-daily", "t", "c")):
        pass

    kept = day / "runs" / "run-full"
    assert sorted(p.name for p in kept.iterdir()) == ["ranking.csv", "validation.json"]
    assert json.loads((kept / "validation.json").read_text("utf-8"))["valid"] == 7
    # O que já leva o run no nome, e o VOD, ficam onde estão.
    assert (day / "run-run-full.json").is_file()
    assert (day / "funnel-run-full.json").is_file()
    assert (day / "normalize-vod.json").is_file()
    assert not (day / "ranking.csv").exists()


def test_same_run_and_other_kinds_leave_reports_alone(project_env, monkeypatch):
    day = _day()
    _previous_run(day, run_id="run-daily")

    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "daily")
    with pipeline.pipeline_run(pipeline.PipelineRun("run-daily", "t", "c")):
        pass
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "vod")
    with pipeline.pipeline_run(pipeline.PipelineRun("run-vod", "t", "c")):
        pass
    monkeypatch.delenv("STREAMWORKS_RUN_KIND")
    assert pipeline._preserve_previous_run_reports("outro") == 0

    assert (day / "ranking.csv").is_file()
    assert not (day / "runs").exists()


def test_owner_comes_from_the_first_report_with_run_id(project_env, monkeypatch):
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "full")
    day = _day()
    # Daily que falhou antes de publicar: sem run.json, só os estágios.
    (day / "run.json").write_text("{}", encoding="utf-8")
    (day / "fetch.json").write_text(
        json.dumps({"run_id": "daily/quebrado"}), encoding="utf-8"
    )

    assert pipeline._preserve_previous_run_reports("run-full") == 2
    assert (day / "runs" / "daily_quebrado" / "fetch.json").is_file()


def test_empty_or_unknown_day_moves_nothing(project_env, monkeypatch):
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "full")
    assert pipeline._preserve_previous_run_reports("run-full") == 0
    day = _day()
    (day / "ranking.csv").write_text("x", encoding="utf-8")
    assert pipeline._preserve_previous_run_reports("run-full") == 0
    assert (day / "ranking.csv").is_file()
