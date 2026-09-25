"""Slow lane: hosts cronicamente lentos re-testados ao final do run."""

from __future__ import annotations

import json

import pytest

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


@pytest.mark.parametrize("use_cache", [True, False])
def test_slow_lane_retests_deferred_urls_at_end_of_run(
    project_env, monkeypatch, use_cache
):
    current = project_env["current"]
    slow = [f"http://slow.example/{n}.m3u8" for n in range(250)]
    lines = ["#EXTM3U"]
    for index, url in enumerate(slow):
        lines.append(f'#EXTINF:-1 iptv-source="s",Lento {index}')
        if index == 0:
            lines.append("#EXTVLCOPT:http-user-agent=Player")
        lines.append(url)
    lines += ['#EXTINF:-1 iptv-source="s",Rapido', "http://fast.example/live.m3u8"]
    (current / "normalized.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")
    calls: list[tuple[str, int, dict]] = []

    def probe(url, timeout, _user_agent, **kwargs):
        calls.append((url, timeout, kwargs))
        if url == slow[1]:
            raise RuntimeError("socket morreu")
        return url != slow[2], "ok", 0.5

    monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_SLOW_LANE", True)
    monkeypatch.setattr(
        iptv_pipeline, "_load_slow_lane_hosts", lambda: {"slow.example"}
    )
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setenv("IPTV_ACTIVE_DEFERRED_RETRY_WORKERS", "muitos")
    logs: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )

    report = iptv_pipeline.validate_playlist(use_cache=use_cache, workers=1)

    # O host rápido roda na fila principal; os lentos só no passe tardio,
    # com timeout longo e sem retry.
    assert calls[0][0] == "http://fast.example/live.m3u8"
    lane = {url: (timeout, kwargs) for url, timeout, kwargs in calls[1:]}
    assert set(lane) == set(slow)
    assert lane[slow[0]][1]["headers"]["User-Agent"] == "Player"
    assert all(kwargs["max_retries"] == 0 for _t, kwargs in lane.values())
    assert min(t for t, _k in lane.values()) >= (
        iptv_pipeline.DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT
    )
    assert report["slow_lane"] == {
        "enabled": True,
        "slow_start_enabled": True,
        "hosts": 1,
        "slow_start_hosts": 0,
        "deferred": 250,
        "recovered": 248,
    }
    assert report["valid"] == 249
    assert any("workers=2" in line for line in logs)
    assert any("slow-lane 250/250" in line for line in logs)
    assert any("recuperados=248/250" in line for line in logs)

    cache = iptv_pipeline.ValidationCache(path=project_env["cache"])
    expected = (True, "[slow-lane] ok") if use_cache else None
    assert cache.get(slow[3]) == expected


def _timed_row(host: str, *, tested: int, valid: int, valid_seconds: float) -> dict:
    wasted = (tested - valid) * 2.0
    return {
        "host": host,
        "fresh_tested": tested,
        "fresh_valid": valid,
        "fresh_probe_seconds": valid_seconds + wasted,
        "wasted_probe_seconds": wasted,
        "fresh_success_rate": round(valid / max(1, tested) * 100, 2),
    }


def test_slow_start_selects_valid_hosts_slower_than_first_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_SLOW_START_MIN_AVG_SECONDS", 10.0)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    # Mais recente decide: wurl ficou lento; old.example ficou rápido no último full.
    _write_full_validation(
        tmp_path,
        "2026-09-21",
        [
            _timed_row("old.example", tested=10, valid=10, valid_seconds=250),
            _timed_row("antigo.example", tested=5, valid=5, valid_seconds=100),
        ],
    )
    _write_full_validation(
        tmp_path,
        "2026-09-25",
        [
            _timed_row("wurl.example", tested=30, valid=25, valid_seconds=25 * 22),
            _timed_row("rapido.example", tested=30, valid=28, valid_seconds=28 * 4),
            _timed_row("pouco.example", tested=3, valid=2, valid_seconds=2 * 30),
            _timed_row("old.example", tested=10, valid=10, valid_seconds=10 * 3),
            "linha inválida",
        ],
    )
    (tmp_path / "2026-09-24").mkdir()
    (tmp_path / "2026-09-24" / "validation.json").write_text("[]", encoding="utf-8")
    assert iptv_pipeline._load_slow_start_hosts() == {
        "wurl.example",
        "antigo.example",
    }

    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    assert iptv_pipeline._load_slow_start_hosts() == set()
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_SLOW_START_LANE", False)
    assert iptv_pipeline._load_slow_start_hosts() == set()


def test_slow_start_hosts_skip_first_pass_and_use_long_timeout(
    project_env, monkeypatch
):
    current = project_env["current"]
    (current / "normalized.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 iptv-source="s",Lento\nhttp://lento.example/a.m3u8\n'
        '#EXTINF:-1 iptv-source="s",Rapido\nhttp://rapido.example/b.m3u8\n',
        encoding="utf-8",
    )
    calls: list[tuple[str, int]] = []

    def probe(url, timeout, _user_agent, **_kwargs):
        calls.append((url, timeout))
        return True, "ok", 0.5

    monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", probe)
    # A slow lane clássica desligada não pode desligar a de início lento.
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_SLOW_LANE", False)
    monkeypatch.setattr(
        iptv_pipeline, "_load_slow_start_hosts", lambda: {"lento.example"}
    )
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT", 3)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT", 24)
    logs: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )

    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)

    assert [t for url, t in calls if "lento" in url] == [24]
    assert [t for url, t in calls if "rapido" in url] == [3]
    assert report["slow_lane"]["slow_start_hosts"] == 1
    assert report["slow_lane"]["recovered"] == 1
    assert report["valid"] == 2
    assert any("início lento=1" in line for line in logs)
