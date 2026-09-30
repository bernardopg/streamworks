"""Regressões da revisão operacional: fuso, coortes, contrato e idempotência.

Os defeitos cobertos aqui eram todos silenciosos: o watchdog calculava a data
antes de carregar o fuso, o status inferia a última full pelo `mtime` do log,
as métricas fechavam identidades diferentes entre relatório e Telegram e a
outbox podia reenviar o mesmo evento após um timeout ambíguo.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "tools" / "ci" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_state = _load("run_state")
publish_status = _load("publish_status")
telegram_outbox = _load("telegram_outbox")

sys.path.insert(0, str(ROOT / "src"))
import iptv_pipeline  # noqa: E402


# ── Estado estruturado por run_id ───────────────────────────────────────────
def test_run_state_records_lifecycle_and_latest_terminal(tmp_path: Path) -> None:
    run_state.record_start(
        tmp_path, run_id="run-a", kind="full", preset="sweet-full", slot="weekly-06"
    )
    run_state.record_finish(
        tmp_path, run_id="run-a", status="completed", exit_code=0, duration="2h10m"
    )
    run_state.record_start(
        tmp_path, run_id="run-b", kind="full", preset="sweet-full", slot="manual"
    )
    run_state.record_finish(
        tmp_path, run_id="run-b", status="skipped", exit_code=75, reason="cooldown"
    )

    latest = run_state.latest(tmp_path, "full")
    assert latest["run_id"] == "run-b"
    assert latest["status"] == "skipped"

    terminal = run_state.latest(tmp_path, "full", terminal_only=True)
    assert terminal["run_id"] == "run-b"


def test_run_state_reconcile_closes_orphans_only_when_lock_is_free(
    tmp_path: Path,
) -> None:
    import fcntl

    lock = tmp_path / "pipeline.lock"
    for run_id, kind in (("old", "daily"), ("new", "daily"), ("vod", "vod")):
        run_state.record_start(
            tmp_path, run_id=run_id, kind=kind, preset="sweet-full", slot="daily-14"
        )
    run_state.record_finish(tmp_path, run_id="new", status="completed", exit_code=0)
    run_state.record_start(
        tmp_path, run_id="orphan", kind="full", preset="sweet-full", slot="manual"
    )

    with lock.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert run_state.reconcile_orphans(tmp_path, lock) == []

    assert run_state.reconcile_orphans(tmp_path, lock) == ["old", "orphan"]
    states = tmp_path / "data" / "run-state"
    old = json.loads((states / "run-old.json").read_text(encoding="utf-8"))
    assert old["status"] == "interrupted"
    assert old["reason"] == "orphaned_after_restart"
    # Fechar o órfão antigo não rebaixa o ponteiro do daily mais novo.
    assert run_state.latest(tmp_path, "daily")["run_id"] == "new"
    assert run_state.latest(tmp_path, "full")["status"] == "interrupted"
    vod = json.loads((states / "run-vod.json").read_text(encoding="utf-8"))
    assert vod["status"] == "running"


def test_run_state_rejects_unknown_status(tmp_path: Path) -> None:
    run_state.record_start(
        tmp_path, run_id="run-c", kind="daily", preset="sweet-daily", slot="daily-02"
    )
    with pytest.raises(ValueError):
        run_state.record_finish(tmp_path, run_id="run-c", status="running", exit_code=0)


# ── publish_status usa estado terminal, não mtime de log ────────────────────
def test_full_job_ignores_cooldown_and_incomplete_logs(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    # Log incompleto mais recente: era ele que virava `status=unknown`.
    (logs / "full-validation-runner-20260912-093000.log").write_text(
        "started_at=2026-09-12T09:30:00\npreset=sweet-full\n", encoding="utf-8"
    )

    run_state.record_start(
        tmp_path,
        run_id="full-0604",
        kind="full",
        preset="sweet-full",
        slot="weekly-06",
        log="full-validation-runner-20260912-060400.log",
        started_at="2026-09-12T06:04:00+00:00",
    )
    run_state.record_finish(
        tmp_path,
        run_id="full-0604",
        status="completed",
        exit_code=0,
        duration="2h31m",
        finished_at="2026-09-12T08:35:00+00:00",
    )
    # Uma tentativa posterior abortada por cooldown não substitui o resultado.
    run_state.record_start(
        tmp_path,
        run_id="full-0930",
        kind="full",
        preset="sweet-full",
        slot="manual",
        started_at="2026-09-12T09:30:00+00:00",
    )
    run_state.record_finish(
        tmp_path,
        run_id="full-0930",
        status="skipped",
        exit_code=75,
        reason="cooldown",
        finished_at="2026-09-12T09:30:05+00:00",
    )

    job = publish_status._full_job(tmp_path, running=False)
    assert job is not None
    assert job["status"] == "success"
    assert job["run_id"] == "full-0604"
    assert job["state_source"] == "structured"


def test_full_job_falls_back_to_log_when_no_state_exists(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    (logs / "full-validation-runner-20260901-060000.log").write_text(
        "started_at=2026-09-01T06:00:00\n"
        "2026-09-01 08:00:00 sucesso duration=2h00m functional=10000\n",
        encoding="utf-8",
    )
    job = publish_status._full_job(tmp_path, running=False)
    assert job is not None
    assert job["state_source"] == "legacy-terminal-log"


# ── Contrato canônico de métricas ───────────────────────────────────────────
def _coherent_report() -> dict[str, object]:
    return {
        "total_checked": 100,
        "tested_total": 90,
        "not_tested": 10,
        "fresh_tested": 40,
        "cache_hits": 50,
        "cached_valid": 30,
        "cached_invalid": 20,
        "fresh_valid": 25,
        "valid": 55,
        "invalid": 35,
        "published": 60,
        "hysteresis": {"held": 5},
    }


def test_metric_contract_accepts_coherent_report() -> None:
    contract = iptv_pipeline._validation_metric_contract(_coherent_report())
    assert contract["valid"] is True
    assert contract["errors"] == []
    assert contract["canonical"]["published_total"] == 60


def test_metric_contract_rejects_fresh_valid_zero_with_positive_rate() -> None:
    # Exatamente a inconsistência de 09-11/09: fresh_valid=0 com taxa positiva.
    report = _coherent_report()
    report["fresh_valid"] = 0
    contract = iptv_pipeline._validation_metric_contract(report)
    assert contract["valid"] is False
    assert "validated_equals_fresh_plus_cached" in contract["errors"]


def test_metric_contract_rejects_published_without_hysteresis_accounting() -> None:
    report = _coherent_report()
    report["published"] = 70
    contract = iptv_pipeline._validation_metric_contract(report)
    assert contract["valid"] is False
    assert "published_equals_validated_plus_hysteresis" in contract["errors"]


# ── Coortes de desempenho ───────────────────────────────────────────────────
def test_operational_metadata_separates_cohorts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "daily")
    monkeypatch.setenv("STREAMWORKS_RUN_PRESET", "sweet-daily")
    monkeypatch.setenv("STREAMWORKS_RUN_SLOT", "daily-02")
    monkeypatch.setenv("STREAMWORKS_IMAGE_DIGEST", "abc123")
    monkeypatch.setenv("STREAMWORKS_EGRESS_ID", "sha256:deadbeef")
    daily = iptv_pipeline._operational_run_metadata()

    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "full")
    monkeypatch.setenv("STREAMWORKS_RUN_PRESET", "sweet-full")
    monkeypatch.setenv("STREAMWORKS_RUN_SLOT", "weekly-06")
    full = iptv_pipeline._operational_run_metadata()

    assert daily["run_kind"] == "daily"
    assert full["run_kind"] == "full"
    assert daily["cohort_key"] != full["cohort_key"]


# ── Idempotência do Telegram ────────────────────────────────────────────────
def test_outbox_enqueue_is_idempotent_per_event_key(tmp_path: Path) -> None:
    first = telegram_outbox.enqueue(tmp_path, text="a", event_key="run-1:completed")
    second = telegram_outbox.enqueue(tmp_path, text="a", event_key="run-1:completed")
    assert first == second
    queued = list((tmp_path / "data" / "telegram-outbox").glob("*.json"))
    assert len(queued) == 1


def test_outbox_does_not_reenqueue_delivered_event(tmp_path: Path, monkeypatch) -> None:
    key = telegram_outbox.enqueue(tmp_path, text="b", event_key="run-2:failed")
    monkeypatch.setattr(telegram_outbox, "_deliver", lambda *_args, **_kw: {"ok": True})
    assert telegram_outbox.drain(tmp_path, "token", "chat") == 1

    # Retry do runner após timeout ambíguo não pode duplicar a mensagem.
    again = telegram_outbox.enqueue(tmp_path, text="b", event_key="run-2:failed")
    assert again == key
    pending = [
        path
        for path in (tmp_path / "data" / "telegram-outbox").glob("*.json")
        if not path.name.startswith(".")
    ]
    assert pending == []


def test_outbox_without_event_key_keeps_legacy_behaviour(tmp_path: Path) -> None:
    first = telegram_outbox.enqueue(tmp_path, text="c")
    second = telegram_outbox.enqueue(tmp_path, text="c")
    assert first != second


# ── Deltas e status sem inferência enganosa ─────────────────────────────────
def test_performance_without_comparable_cohort_has_no_deltas() -> None:
    summary = iptv_pipeline._performance_summary(
        today="2026-09-14",
        metrics={
            "validated_entries": 50,
            "checked_entries": 100,
            "validation_not_tested": 0,
            "normalized_entries": 100,
            "logos_accessible": 10,
        },
        history=[],
        source_health={},
        current_run_id="run-new",
    )
    assert summary["status"] == "warming_up"
    assert summary["baseline"]["runs"] == 0
    assert summary["vs_baseline"] == {
        "valid_delta": None,
        "valid_delta_pct": None,
        "checked_delta_pct": None,
        "success_rate_delta_pp": None,
    }
    assert summary["vs_previous"]["valid_delta"] is None
    assert summary["vs_previous"]["valid_delta_pct"] is None


def test_legacy_full_status_skips_newer_incomplete_log(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    completed = logs / "full-validation-runner-20260912-060400.log"
    completed.write_text(
        "started_at=2026-09-12T06:04:00+00:00\n"
        "sucesso duration=2h31m functional=14930\n",
        encoding="utf-8",
    )
    incomplete = logs / "full-validation-runner-20260912-093000.log"
    incomplete.write_text(
        "started_at=2026-09-12T09:30:00+00:00\npreset=sweet-full\n",
        encoding="utf-8",
    )
    import os

    os.utime(completed, (1_000, 1_000))
    os.utime(incomplete, (2_000, 2_000))

    job = publish_status._full_job(tmp_path, running=False)
    assert job is not None
    assert job["status"] == "success"
    assert job["log"] == completed.name
    assert job["state_source"] == "legacy-terminal-log"


def test_daily_status_uses_structured_run_instead_of_appended_log(
    tmp_path: Path,
) -> None:
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    (logs / "pipeline-2026-09-14.log").write_text(
        "início: 2026-09-14 00:07:21 -03\n"
        "fim: 2026-09-14 02:00:01 -03 | status: skipped_lock | duração: 0h00m\n",
        encoding="utf-8",
    )
    run_state.record_start(
        tmp_path,
        run_id="manual-run",
        kind="daily",
        preset="sweet-daily",
        slot="queued",
        log="/opt/streamworks/logs/pipeline-2026-09-14.log",
        started_at="2026-09-14T03:07:21+00:00",
    )
    run_state.record_finish(
        tmp_path,
        run_id="manual-run",
        status="completed",
        exit_code=0,
        duration="2h23m",
        finished_at="2026-09-14T05:30:51+00:00",
    )

    result = publish_status._last_pipeline(tmp_path)
    assert result is not None
    assert result["run_id"] == "manual-run"
    assert result["started_at"] == "2026-09-14T03:07:21+00:00"
    assert result["status"] == "ok"
    assert result["state_source"] == "structured"


# ── Ranking de custo por host ───────────────────────────────────────────────
def test_host_probe_ranking_exposes_wasted_cost() -> None:
    Entry = iptv_pipeline.Entry

    def entry(url: str) -> object:
        return Entry(
            source="s",
            source_url="https://example.test/list.m3u",
            source_group="g",
            source_notes="",
            url=url,
            title="canal",
        )

    entries = [
        (entry("http://slow.test/1"), False, "timeout"),
        (entry("http://slow.test/2"), True, "ok"),
        (entry("http://fast.test/1"), True, "ok"),
    ]
    latency = {
        "http://slow.test/1": 9000.0,
        "http://slow.test/2": 6000.0,
        "http://fast.test/1": 500.0,
    }
    ranking = iptv_pipeline._host_probe_ranking(entries, latency)
    assert ranking[0]["host"] == "slow.test"
    assert ranking[0]["wasted_probe_seconds"] == 9.0
    assert ranking[0]["fresh_success_rate"] == 50.0
    assert ranking[0]["probe_cost_per_fresh_valid_seconds"] == 15.0
