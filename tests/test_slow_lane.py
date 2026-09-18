"""Slow lane: hosts cronicamente lentos re-testados ao final do run."""

from __future__ import annotations

import json

import iptv_pipeline


def _write_full_validation(tmp_path, date: str, ranking: list[dict]) -> None:
    directory = tmp_path / date
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "validation.json").write_text(
        json.dumps({"run_kind": "full", "host_probe_ranking": ranking}),
        encoding="utf-8",
    )


def _row(host: str, *, total: int, valid: int, wasted: float) -> dict:
    return {
        "host": host,
        "total": total,
        "valid": valid,
        "fresh_tested": total,
        "fresh_valid": valid,
        "wasted_probe_seconds": wasted,
        "fresh_success_rate": round(valid / max(1, total) * 100, 2),
    }


def test_slow_lane_returns_empty_when_disabled_or_reports_missing(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path / "missing")
    assert iptv_pipeline._load_slow_lane_hosts() == set()

    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_SLOW_LANE", False)
    assert iptv_pipeline._load_slow_lane_hosts() == set()


def test_slow_lane_supports_legacy_rows_and_ignores_invalid_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    legacy = {
        "host": "Legacy.Example",
        "total": 100,
        "valid": 0,
        "wasted_probe_seconds": 2000,
        "fresh_success_rate": 0,
    }
    for date in ("2026-09-15", "2026-09-16", "2026-09-17"):
        _write_full_validation(tmp_path, date, [None, legacy, {"total": 100}])

    assert iptv_pipeline._load_slow_lane_hosts() == {"legacy.example"}


def test_slow_lane_requires_consistency_across_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    slow_row = _row("cdn-lento.example", total=100, valid=5, wasted=1500)
    # Run 1 e 2 marcam o host; run 3 tem o host saudável → não qualifica.
    _write_full_validation(tmp_path, "2026-09-15", [slow_row])
    _write_full_validation(tmp_path, "2026-09-16", [slow_row])
    _write_full_validation(
        tmp_path,
        "2026-09-17",
        [_row("cdn-lento.example", total=100, valid=90, wasted=10)],
    )
    assert iptv_pipeline._load_slow_lane_hosts() == set()


def test_slow_lane_selects_persistent_slow_hosts(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    slow = _row("cdn-lento.example", total=100, valid=5, wasted=1500)  # 15s/falha, 5%
    fast_dead = _row("cdn-rapido.example", total=200, valid=0, wasted=100)  # 0.5s/falha
    small = _row("ruido.example", total=3, valid=0, wasted=90)  # falhas < mínimo
    healthy = _row("cdn-ok.example", total=100, valid=80, wasted=40)
    for date in ("2026-09-15", "2026-09-16", "2026-09-17"):
        _write_full_validation(tmp_path, date, [slow, fast_dead, small, healthy])
    assert iptv_pipeline._load_slow_lane_hosts() == {"cdn-lento.example"}


def test_slow_lane_disabled_without_enough_full_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    slow = _row("cdn-lento.example", total=100, valid=5, wasted=1500)
    _write_full_validation(tmp_path, "2026-09-17", [slow])
    assert iptv_pipeline._load_slow_lane_hosts() == set()


def test_slow_lane_ignores_malformed_report(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    slow = _row("cdn-lento.example", total=100, valid=5, wasted=1500)
    _write_full_validation(tmp_path, "2026-09-14", [slow])
    _write_full_validation(tmp_path, "2026-09-15", [slow])
    _write_full_validation(tmp_path, "2026-09-16", [slow])
    malformed = tmp_path / "2026-09-17"
    malformed.mkdir()
    (malformed / "validation.json").write_text(
        '{"run_kind":"full",',
        encoding="utf-8",
    )

    assert iptv_pipeline._load_slow_lane_hosts() == {"cdn-lento.example"}


def test_slow_lane_uses_fresh_failures_instead_of_untested_total(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    row = _row("cdn-lento.example", total=100, valid=0, wasted=60)
    row.update({"fresh_tested": 3, "fresh_valid": 0})
    for date in ("2026-09-15", "2026-09-16", "2026-09-17"):
        _write_full_validation(tmp_path, date, [row])

    assert iptv_pipeline._load_slow_lane_hosts() == set()


def test_slow_lane_ignores_daily_and_partial_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    slow = _row("cdn-lento.example", total=100, valid=5, wasted=1500)
    # Apenas 2 datas com full; a terceira mais recente é daily → não conta.
    _write_full_validation(tmp_path, "2026-09-15", [slow])
    _write_full_validation(tmp_path, "2026-09-16", [slow])
    daily_dir = tmp_path / "2026-09-17"
    daily_dir.mkdir(parents=True, exist_ok=True)
    (daily_dir / "validation.json").write_text(
        json.dumps({"run_kind": "daily", "host_probe_ranking": [slow]}),
        encoding="utf-8",
    )
    assert iptv_pipeline._load_slow_lane_hosts() == set()
