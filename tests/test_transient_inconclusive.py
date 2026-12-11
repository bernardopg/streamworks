"""AUD-04: transitório é inconclusivo e o breaker poupa host saudável.

No VOD ``38c9ec76`` 75.560 transitórias (69,5% dos inválidos) contaram como
inválidas, 17.901 delas vindas do breaker de um host com 96% de sucesso.
Fixtures sintéticas: nenhum host, fonte ou URL real.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from conftest import make_m3u

import iptv_pipeline
from iptv_pipeline import Entry, host_circuit_trip_streak, host_run_healthy


def _write(current: Path, urls: list[str]) -> None:
    rows = [(f"id{i}", f"Canal {i}", url) for i, url in enumerate(urls)]
    (current / "normalized.m3u").write_text(make_m3u(*rows), encoding="utf-8")


def _by_index(failing: range, *, recover_on_retry: bool):
    """Probe por URL ``.../c{i}.m3u8``: índices em *failing* dão timeout.

    Com *recover_on_retry*, só a 1ª sondagem de cada URL falha (a 2ª passagem
    recupera); sem, a URL falha sempre.
    """
    seen: dict[str, int] = {}
    lock = threading.Lock()

    def probe(url, timeout, user_agent, **_kwargs):
        index = int(url.rsplit("/c", 1)[1].split(".", 1)[0])
        with lock:
            seen[url] = seen.get(url, 0) + 1
            attempt = seen[url]
        if index in failing and (attempt == 1 or not recover_on_retry):
            return False, "timeout"
        return True, "http=200"

    return probe


class TestHealthRule:
    def test_healthy_host_needs_more_failures(self):
        with (
            patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 12),
            patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_MIN_SEEN", 20),
            patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_PCT", 50.0),
            patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_FACTOR", 4),
        ):
            # 96% de sucesso: precisa de 48 falhas seguidas, não 12.
            assert host_run_healthy(100, 96)
            assert host_circuit_trip_streak(100, 96) == 48
            # Poucos testes ainda não provam saúde.
            assert not host_run_healthy(19, 19)
            assert host_circuit_trip_streak(19, 19) == 12
            # Exatamente 50% não é saudável.
            assert not host_run_healthy(40, 20)
            assert host_circuit_trip_streak(40, 20) == 12


def test_burst_of_timeouts_on_healthy_host_keeps_breaker_closed(project_env):
    """Regressão: 10 ok e 10 timeouts seguidos abriam o breaker (limiar 3).

    A rajada é longa porque ``cf.wait`` devolve os prontos num set: dentro de
    um lote a ordem varia, e uma rajada curta nem sempre fecha 3 seguidas.
    """
    current = project_env["current"]
    _write(current, [f"http://saudavel.exemplo.test/c{i}.m3u8" for i in range(30)])
    probe = _by_index(range(10, 20), recover_on_retry=True)

    with (
        patch.object(iptv_pipeline, "validate_stream", side_effect=probe),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 3),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_MIN_SEEN", 5),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_FACTOR", 4),
    ):
        report = iptv_pipeline.validate_playlist(
            current / "normalized.m3u", timeout=5, workers=1, use_cache=False
        )

    assert report["circuit_skipped"] == 0
    assert report["circuit_tripped_hosts"] == []
    assert report["valid"] == 30
    optimization = report["probe_optimization"]
    assert optimization["healthy_host_holds"] >= 1
    assert optimization["healthy_host_trips"] == 0


def test_long_outage_on_healthy_host_opens_with_short_probe_window(project_env):
    current = project_env["current"]
    _write(current, [f"http://caiu.exemplo.test/c{i}.m3u8" for i in range(70)])
    # Saudável no começo, depois cai de vez: abre com 12 falhas (3 x 4), não 3.
    probe = _by_index(range(40, 70), recover_on_retry=False)

    with (
        patch.object(iptv_pipeline, "validate_stream", side_effect=probe),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 3),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_MIN_SEEN", 5),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_FACTOR", 4),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_HEALTHY_PROBE_EVERY", 5),
        patch.object(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False),
    ):
        report = iptv_pipeline.validate_playlist(
            current / "normalized.m3u", timeout=5, workers=1, use_cache=False
        )

    optimization = report["probe_optimization"]
    assert optimization["healthy_host_trips"] == 1
    assert report["circuit_tripped_hosts"] == ["caiu.exemplo.test"]
    # Abriu só depois de 12 falhas (3 x 4) e sonda a cada 5 pulos.
    assert report["circuit_skipped"] > 0
    assert optimization["half_open_canary_probes"] >= 2


def test_every_first_pass_transient_reaches_the_second_pass(project_env):
    current = project_env["current"]
    # Hosts distintos: o breaker não interfere.
    urls = [f"http://h{i}.exemplo.test/c.m3u8" for i in range(30)]
    _write(current, urls)
    calls: dict[str, int] = {}
    lock = threading.Lock()

    def probe(url, timeout, user_agent, **_kwargs):
        with lock:
            calls[url] = calls.get(url, 0) + 1
            attempt = calls[url]
        return (True, "http=200") if attempt > 1 else (False, "timeout")

    with (
        patch.object(iptv_pipeline, "validate_stream", side_effect=probe),
        patch.object(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_LIMIT", 0),
    ):
        report = iptv_pipeline.validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=False
        )

    assert report["deferred_retries_attempted"] == 30
    assert report["valid"] == 30
    assert report["inconclusive"] == 0


def test_second_pass_waits_for_the_minimum_gap(project_env):
    current = project_env["current"]
    _write(current, ["http://lento.exemplo.test/c.m3u8"])
    moments: list[float] = []

    def probe(url, timeout, user_agent, **_kwargs):
        moments.append(time.monotonic())
        return (True, "http=200") if len(moments) > 1 else (False, "timeout")

    with (
        patch.object(iptv_pipeline, "validate_stream", side_effect=probe),
        patch.object(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_MIN_GAP", 0.3),
    ):
        report = iptv_pipeline.validate_playlist(
            current / "normalized.m3u", timeout=5, workers=1, use_cache=False
        )

    assert report["valid"] == 1
    assert moments[1] - moments[0] >= 0.3


def test_transient_is_reported_as_inconclusive_not_definitive(project_env):
    current = project_env["current"]
    _write(
        current,
        [
            "http://a.exemplo.test/morto.m3u8",
            "http://b.exemplo.test/lento.m3u8",
            "http://c.exemplo.test/ok.m3u8",
        ],
    )

    def probe(url, timeout, user_agent, **_kwargs):
        if "morto" in url:
            return False, "http=404"
        if "lento" in url:
            return False, "timeout"
        return True, "http=200"

    with patch.object(iptv_pipeline, "validate_stream", side_effect=probe):
        report = iptv_pipeline.validate_playlist(
            current / "normalized.m3u", timeout=5, workers=1, use_cache=False
        )

    assert report["invalid"] == 2
    assert report["inconclusive"] == 1
    assert report["invalid_definitive"] == 1
    # O contrato continua fechando: testadas = válidas + inválidas.
    assert report["metrics_contract"]["valid"] is True


def test_published_transient_stays_and_new_transient_does_not_enter(project_env):
    known = Entry("s", "", "g", "", "http://x.exemplo.test/ontem.m3u8", "Ontem")
    fresh = Entry("s", "", "g", "", "http://x.exemplo.test/novo.m3u8", "Novo")
    iptv_pipeline.atomic_write_json(
        iptv_pipeline.FUNCTIONAL_GRACE_PATH,
        {"published": {iptv_pipeline._grace_key(known.url): 1}, "misses": {}},
    )

    published, stats = iptv_pipeline._apply_functional_hysteresis(
        [(known, False, "[transient] timeout"), (fresh, False, "[transient] timeout")]
    )

    assert [entry.url for entry in published] == [known.url]
    assert stats["held"] == 1


def test_funnel_labels_transient_as_inconclusive():
    from run_funnel import _validate_stage

    stage = _validate_stage(
        {
            "total_checked": 10,
            "valid": 6,
            "not_tested": 0,
            "failure_classes": {"functional": 6, "transient": 3, "dead_http": 1},
        }
    )

    assert stage["perdas"] == {"inconclusivo": 3, "falha:dead_http": 1}
