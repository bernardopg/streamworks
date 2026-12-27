"""AUD-21: retentativa com timeout por host e 3ª passagem espaçada.

A 2ª passagem recuperava um terço das transitórias e o p95 do probe ativo
batia no teto de 14 s: o timeout fixo cortava host lento e bom. Fixtures
sintéticas; a latência vem do probe simulado, sem esperar de verdade.
"""

from __future__ import annotations

import threading
import time

import iptv_pipeline as pipeline
from conftest import make_m3u
from iptv_pipeline import adaptive_host_timeout

SLOW = "lento.exemplo.test"


def _write(project_env, urls: list[str]) -> None:
    rows = [(f"id{i}", f"Canal {i}", url) for i, url in enumerate(urls)]
    (project_env["current"] / "normalized.m3u").write_text(
        make_m3u(*rows), encoding="utf-8"
    )


def _common(monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(pipeline, "DEFAULT_DEFERRED_RETRY_HOST_BREAKER", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT", 0)


class TestAdaptiveTimeout:
    def test_follows_host_p95_with_margin(self) -> None:
        assert adaptive_host_timeout([15000.0] * 5, 14, 45) == 25
        # Teto do host.
        assert adaptive_host_timeout([60000.0] * 5, 14, 45) == 45
        # Host rápido não reduz abaixo do timeout da retentativa.
        assert adaptive_host_timeout([300.0] * 5, 14, 45) == 14

    def test_needs_three_samples(self) -> None:
        assert adaptive_host_timeout([], 14, 45) == 14
        assert adaptive_host_timeout([30000.0, 30000.0], 14, 45) == 14

    def test_ceiling_below_floor_keeps_floor(self) -> None:
        assert adaptive_host_timeout([30000.0] * 4, 14, 10) == 14


def _slow_host_scenario(project_env, monkeypatch) -> tuple[dict, list[int]]:
    good = [f"https://{SLOW}/ok{i}.m3u8" for i in range(5)]
    late = f"https://{SLOW}/tarde.m3u8"
    _write(project_env, [*good, late])
    _common(monkeypatch)
    retry_timeouts: list[int] = []
    calls: dict[str, int] = {}
    lock = threading.Lock()

    def probe(url, timeout, _user_agent, _kwargs):
        with lock:
            calls[url] = calls.get(url, 0) + 1
            attempt = calls[url]
        if url != late:
            return True, "ffprobe ok", 15000.0
        if attempt == 1:
            return False, "timeout", 8000.0
        retry_timeouts.append(timeout)
        # O host só entrega o primeiro frame em 15 s.
        return (True, "ffprobe ok", 15000.0) if timeout >= 16 else (False, "timeout", 0)

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", probe)
    report = pipeline.validate_playlist(workers=1, timeout=14, use_cache=False)
    return report, retry_timeouts


def test_slow_host_passes_with_adaptive_timeout(project_env, monkeypatch) -> None:
    report, retry_timeouts = _slow_host_scenario(project_env, monkeypatch)

    assert retry_timeouts == [25]
    assert report["valid"] == 6
    assert report["deferred_retries_recovered"] == 1


def test_fixed_14s_timeout_loses_the_slow_host(project_env, monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX", 14)

    report, retry_timeouts = _slow_host_scenario(project_env, monkeypatch)

    assert retry_timeouts == [14]
    assert report["valid"] == 5


def _third_pass_scenario(project_env, monkeypatch, *, budget: float, gap: float = 0.2):
    url = "https://teimoso.exemplo.test/c.m3u8"
    _write(project_env, [url])
    _common(monkeypatch)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_THIRD_PASS", True)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_THIRD_PASS_MIN_GAP", gap)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_THIRD_PASS_BUDGET", budget)
    moments: list[float] = []

    def probe(_url, _timeout, _user_agent, _kwargs):
        moments.append(time.monotonic())
        # Só responde na terceira tentativa.
        return (
            (True, "ffprobe ok", 900.0) if len(moments) >= 3 else (False, "timeout", 0)
        )

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", probe)
    report = pipeline.validate_playlist(workers=1, timeout=8, use_cache=False)
    return report, moments


def test_third_pass_recovers_after_the_minimum_gap(project_env, monkeypatch) -> None:
    report, moments = _third_pass_scenario(project_env, monkeypatch, budget=60)

    assert len(moments) == 3
    assert moments[2] - moments[1] >= 0.2
    assert report["valid"] == 1
    assert report["third_pass_attempted"] == 1
    assert report["third_pass_recovered"] == 1


def test_third_pass_respects_the_time_budget(project_env, monkeypatch) -> None:
    report, moments = _third_pass_scenario(project_env, monkeypatch, budget=1e-9)

    # O orçamento acabou antes da sondagem: fica o veredito da 2ª passagem.
    assert len(moments) == 2
    assert report["valid"] == 0
    assert report["third_pass_attempted"] == 0
    assert report["inconclusive"] == 1


def test_third_pass_is_off_by_default(project_env, monkeypatch) -> None:
    url = "https://teimoso.exemplo.test/c.m3u8"
    _write(project_env, [url])
    _common(monkeypatch)
    calls: list[str] = []

    def probe(probe_url, _timeout, _user_agent, _kwargs):
        calls.append(probe_url)
        return False, "timeout", 0

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", probe)
    report = pipeline.validate_playlist(workers=1, timeout=8, use_cache=False)

    assert len(calls) == 2
    assert report["third_pass_attempted"] == 0


def test_third_pass_can_run_without_gap_or_probe_timeout_cap(project_env, monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE_TIMEOUT", 0)
    report, moments = _third_pass_scenario(project_env, monkeypatch, budget=60, gap=0)
    assert len(moments) == 3
    assert report["third_pass_recovered"] == report["valid"] == 1


def test_success_without_measurable_latency_is_published(project_env, monkeypatch):
    url = "https://rapido.test/live.ts"
    _write(project_env, [url])
    _common(monkeypatch)
    monkeypatch.setattr(
        pipeline, "_validate_stream_timed_compat", lambda *args: (True, "ok", 0.0)
    )
    report = pipeline.validate_playlist(workers=1, use_cache=False)
    assert report["valid"] == 1
    assert url in (project_env["current"] / "functional.m3u").read_text()
