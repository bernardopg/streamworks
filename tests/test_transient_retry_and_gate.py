"""Retry transitório da fase ativa + full gate auditável + quarentena.

Cobre as correções aplicadas após o full de 2026-09-08
(RuntimeError: falhas transitórias não resolvidas: 27.4%):
- só transitório (timeout/=000/5xx) repete; 403/404 nunca repetem;
- gate padrão é audit com teto 15%;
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
from iptv_quality import full_quality_gate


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


def test_full_gate_defaults_audit_15(monkeypatch) -> None:
    monkeypatch.delenv("IPTV_FULL_GATE_MODE", raising=False)
    monkeypatch.delenv("IPTV_FULL_MAX_TRANSIENT_PCT", raising=False)
    monkeypatch.setattr(pipeline, "DEFAULT_FULL_GATE_MODE", "audit")
    monkeypatch.setattr(pipeline, "DEFAULT_FULL_MAX_TRANSIENT_PCT", 15.0)
    assert resolve_full_gate_mode() == "audit"
    assert resolve_full_max_transient_pct() == 15.0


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
    # 27.4% reprova tanto no teto 15% quanto no legado 20%.
    assert full_quality_gate(validation, None, max_transient_pct=15.0)["ok"] is False
    assert full_quality_gate(validation, None, max_transient_pct=20.0)["ok"] is False
    # 10% passa.
    validation["transient_unresolved"] = 100
    assert full_quality_gate(validation, None, max_transient_pct=15.0)["ok"] is True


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
