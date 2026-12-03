"""Cenários do ``validate_playlist`` que os testes funcionais não exercitam.

Cada teste monta uma playlist pequena e controla preflight, probe ativo e
segunda passagem por monkeypatch. As asserções conferem o efeito observável
(contadores do relatório, detalhe gravado e ordem de chamadas), não só que o
ramo rodou.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import iptv_pipeline as pipeline
from iptv_http import FailureKind, HttpValidationResult, StageResult


def _write_playlist(current: Path, rows: list[tuple[str, list[str]]]) -> Path:
    lines = ["#EXTM3U"]
    for index, (url, extras) in enumerate(rows):
        lines.append(f'#EXTINF:-1 tvg-id="c{index}" iptv-source="s",Canal {index}')
        lines.extend(extras)
        lines.append(url)
    path = current / "normalized.m3u"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _ok(url: str, latency_ms: float = 10.0) -> HttpValidationResult:
    return HttpValidationResult(
        url,
        True,
        (StageResult("get", True, latency_ms, status=200),),
        detail="http=200",
    )


def _fail(url: str, failure: FailureKind) -> HttpValidationResult:
    return HttpValidationResult(
        url,
        False,
        (StageResult("get", False, 5.0, failure=failure),),
        failure=failure,
        detail=failure.value,
    )


@pytest.fixture
def logs(monkeypatch):
    messages: list[str] = []
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: messages.append(message)
    )
    return messages


def test_preflight_requeue_transient_deadline_and_half_open_probe(
    project_env, monkeypatch, logs
):
    current = project_env["current"]
    burst = "http://burst.example/a.m3u8"
    flaky = "http://flaky.example/a.m3u8"
    missing = "http://missing.example/a.m3u8"
    dead_a = "http://dead.example/1.m3u8"
    dead_b = "http://dead.example/2.m3u8"
    _write_playlist(
        current,
        [
            (burst, []),
            (flaky, ["#EXTVLCOPT:http-user-agent=Player"]),
            (missing, []),
            (dead_a, []),
            (dead_b, []),
        ],
    )
    preflight_calls: list[list[tuple]] = []

    def fake_batch(**kwargs):
        pairs = kwargs["urls"]
        preflight_calls.append(pairs)
        results = {}
        for pair in pairs:
            url = pair[0]
            if url == burst:
                failure = (
                    FailureKind.SKIPPED_HOST if len(preflight_calls) == 1 else None
                )
                results[url] = _fail(url, failure) if failure else _ok(url)
            elif url == flaky:
                results[url] = _fail(url, FailureKind.TIMEOUT)
            elif url.startswith("http://dead.example/"):
                # Latência acima do limiar: o probe ativo usa timeout curto.
                results[url] = _ok(url, latency_ms=5000.0)
            # ``missing`` some do lote como se o prazo do lote tivesse vencido.
        return results, {}

    active_calls: list[tuple[str, int, dict]] = []
    retry_calls: list[tuple[str, int, dict]] = []

    def fake_probe(url, timeout, _user_agent, kwargs):
        if kwargs.get("max_retries") == 0 and timeout >= 30:
            retry_calls.append((url, timeout, dict(kwargs)))
            return False, "timeout de novo", 3.0
        active_calls.append((url, timeout, dict(kwargs)))
        if url == flaky:
            return False, "timeout ffmpeg", 2.0
        return True, "ffprobe ok", 1.0

    sleeps: list[float] = []
    monkeypatch.setattr(pipeline, "run_http_validation_batch", fake_batch)
    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", fake_probe)
    monkeypatch.setattr(pipeline.time, "sleep", sleeps.append)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT_REQUEUE_MAX_WAIT", 7)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_PROBE_EVERY", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_SLOW_HOST_MS", 1000)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_SLOW_HOST_TIMEOUT", 3)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT", 20)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT", 30)
    monkeypatch.setattr(pipeline, "DEFAULT_DEFERRED_RETRY_HOST_BREAKER", False)
    monkeypatch.setenv("IPTV_ACTIVE_DEFERRED_RETRY_WORKERS", "muitos")
    controller = pipeline.AdaptiveHostController
    monkeypatch.setattr(
        controller,
        "host_successes",
        lambda _self, host: 1 if host == "burst.example" else 0,
    )
    monkeypatch.setattr(controller, "seconds_until_closed", lambda _self, _h: 60.0)
    monkeypatch.setattr(controller, "open_hosts", lambda _self: ["dead.example"])

    report = pipeline.validate_playlist(workers=1, timeout=10, use_cache=False)

    # Rodada 1 com todas as URLs (a do cabeçalho vai como tripla); a rodada de
    # reenfileiramento só leva o host que respondeu antes da rajada.
    assert len(preflight_calls) == 2
    first_round = {pair[0]: pair for pair in preflight_calls[0]}
    assert first_round[flaky][2] == {"User-Agent": "Player"}
    assert len(first_round[burst]) == 2
    assert [pair[0] for pair in preflight_calls[1]] == [burst]
    assert sleeps == [7]
    timings = report["async_http"]["batch_timings"]
    assert timings[0]["status"] == "deadline"
    assert timings[0]["deadline_deferred"] == 1
    # Sonda de meia-abertura: o host herdado do preflight volta ao ciclo após a
    # primeira resposta e a segunda URL não é pulada.
    assert report["circuit_skipped"] == 0
    assert any("herdou 1 hosts" in message for message in logs)
    assert any("fechou host=dead.example" in message for message in logs)
    dead_timeouts = {url: timeout for url, timeout, _kw in active_calls}
    assert dead_timeouts[dead_a] == 3
    assert dead_timeouts[dead_b] == 3
    # Falha transitória do preflight: segue ao probe ativo marcada como
    # pré-validada, e a segunda passagem repete com cabeçalhos e a marca.
    flaky_kwargs = next(kw for url, _t, kw in active_calls if url == flaky)
    assert flaky_kwargs["preflighted"] is True
    assert flaky_kwargs["headers"] == {"User-Agent": "Player"}
    assert [url for url, _t, _kw in retry_calls] == [flaky]
    assert retry_calls[0][2]["preflighted"] is True
    assert retry_calls[0][2]["headers"] == {"User-Agent": "Player"}
    assert report["valid"] == 4
    assert report["preflight_skip_requeued"] == 1
    # As duas URLs entram em voo antes do primeiro veredito, então ambas são
    # sondas; só a primeira resposta fecha o circuito.
    assert report["circuit_half_open_probes"] == 2
    assert report["circuit_half_open_recoveries"] == 1
    assert report["active_adaptive_applied"] == 2
    assert report["transient_unresolved"] == 1
    assert report["deferred_retries_attempted"] == 1


def test_cache_revalidation_degraded_host_and_cached_hits(project_env, monkeypatch):
    current = project_env["current"]
    good = "http://good.example/a.ts"
    bad = "http://bad.example/a.ts"
    hostless = "http:///semhost.ts"
    _write_playlist(current, [(good, []), (bad, []), (hostless, [])])
    cache = pipeline.ValidationCache(path=project_env["cache"])
    for url in (good, bad, hostless, "http://bad.example/fora.ts"):
        cache.set(url, True, "pre-cached")
    calls: list[str] = []

    def probe(url, _timeout, _user_agent, **_kwargs):
        calls.append(url)
        if url == bad:
            return False, "http=404", 12.0
        return True, "ok", 40.0

    monkeypatch.setattr(pipeline, "validate_stream_timed", probe)
    monkeypatch.setattr(pipeline, "ValidationCache", lambda *a, **k: cache)
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_BATCHED", False)
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 100.0)
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_ADAPTIVE_MIN_SAMPLES", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_ADAPTIVE_CONFIRM_PCT", 50.0)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(pipeline, "DEFAULT_SLOW_LANE", True)
    monkeypatch.setattr(pipeline, "_load_slow_lane_hosts", lambda: {"other.example"})
    monkeypatch.setattr(pipeline, "_load_slow_start_hosts", set)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER", True)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER_MIN_URLS", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER_SAMPLE", 1)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT", 0.0)

    first = pipeline.validate_playlist(workers=1, timeout=5, use_cache=True)

    # Amostra de 100%: nenhuma URL vem do cache, inclusive as ``.ts`` (sem
    # prioridade) e a sem host, que fica fora do agrupamento por host.
    assert first["cache_hits"] == 0
    assert first["cache_revalidation"]["selected"] == 3
    assert first["slow_lane"]["deferred"] == 0
    assert first["host_prefilter_skipped"] == 0
    adaptation = first["cache_adaptation"]
    assert adaptation["degraded_hosts"] == ["bad.example"]
    assert set(adaptation["host_confirmation"]) == {"bad.example", "good.example"}
    # A URL fora da playlist do host reprovado tem o TTL de válido encurtado.
    assert adaptation["stale_cache_invalidations"] == 1
    assert set(calls) >= {good, bad, hostless}

    calls.clear()
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 0.0)
    second = pipeline.validate_playlist(workers=1, timeout=5, use_cache=True)

    # Sem amostra, tudo sai do cache: válido com latência e inválido reaproveitado.
    assert calls == []
    assert second["cache_hits"] == 3
    assert second["cached_valid"] == 2
    assert second["cached_invalid"] == 1


def test_hysteresis_holds_published_stream_and_retry_progress(
    project_env, monkeypatch, logs
):
    import sqlite3

    current = project_env["current"]
    kept = "http://kept.example/live.m3u8"
    noisy = [f"http://noisy{n}.example/live.m3u8" for n in range(250)]
    _write_playlist(current, [(kept, [])] + [(url, []) for url in noisy])
    verdicts = {"kept": True}

    def probe(url, _timeout, _user_agent, **_kwargs):
        if url == kept:
            return verdicts["kept"], "ok" if verdicts["kept"] else "timeout", 5.0
        return False, "timeout", 5.0

    monkeypatch.setattr(pipeline, "validate_stream_timed", probe)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", True)
    monkeypatch.setattr(pipeline, "DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS", True)
    monkeypatch.setattr(pipeline, "apply_blocked_hosts", lambda *_a, **_k: 0)

    first = pipeline.validate_playlist(workers=4, timeout=5, use_cache=False)
    assert first["valid"] == 1

    def broken_record(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(pipeline.StreamVault, "record", broken_record)
    verdicts["kept"] = False
    logs.clear()
    second = pipeline.validate_playlist(workers=4, timeout=5, use_cache=False)

    # O stream publicado caiu por timeout: a histerese o segura no funcional.
    assert second["hysteresis"]["held"] == 1
    assert any("histerese manteve 1 streams" in message for message in logs)
    # Erro do cofre é registrado sem derrubar a validação.
    assert any("cofre nao atualizado" in message for message in logs)
    assert second["stream_vault"]["transitions"] == {}
    # 251 falhas transitórias vão à segunda passagem e o progresso sai em 250.
    assert second["deferred_retries_attempted"] == 251
    assert any("segunda passagem 250/251" in message for message in logs)
    assert second["auto_quarantine_applied"] == 0


def test_auto_quarantine_without_new_hosts_logs_nothing(project_env, monkeypatch, logs):
    urls = [f"http://dead.example/{n}.m3u8" for n in range(6)]
    _write_playlist(project_env["current"], [(url, []) for url in urls])
    monkeypatch.setattr(
        pipeline,
        "validate_stream_timed",
        lambda url, *_a, **_k: (False, "[transient] timeout", 0.1),
    )
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", True)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_THRESHOLD", 2)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_CIRCUIT_PROBE_EVERY", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(pipeline, "DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS", True)
    applied_with: list[list[dict]] = []

    def already_blocked(suggestions, ttl_days=None):
        applied_with.append(suggestions)
        return 0

    monkeypatch.setattr(pipeline, "apply_blocked_hosts", already_blocked)
    report = pipeline.validate_playlist(use_cache=False, workers=1)

    # O host abriu circuito, mas já estava bloqueado: nada novo é anunciado.
    assert applied_with == [[{"host": "dead.example", "streams": 0}]]
    assert report["auto_quarantine_applied"] == 0
    assert not any("auto-quarentena aplicou" in message for message in logs)


def test_missing_default_and_fallback_playlists(project_env, logs):
    with pytest.raises(FileNotFoundError, match="master.m3u"):
        pipeline.validate_playlist(use_cache=False)
    assert any("tentando fallback" in message for message in logs)


def test_adaptive_timeout_never_raises_the_base_timeout(project_env, monkeypatch):
    url = "http://slow.example/live.m3u8"
    _write_playlist(project_env["current"], [(url, [])])
    monkeypatch.setattr(
        pipeline,
        "run_http_validation_batch",
        lambda **kwargs: ({url: _ok(url, latency_ms=5000.0)}, {}),
    )
    timeouts: list[int] = []

    def fake_probe(_url, timeout, _user_agent, _kwargs):
        timeouts.append(timeout)
        return True, "ffprobe ok", 1.0

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", fake_probe)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_SLOW_HOST_MS", 1000)
    # Limite para host lento acima do timeout pedido: nada a reduzir.
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_SLOW_HOST_TIMEOUT", 60)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT", 60)

    report = pipeline.validate_playlist(workers=1, timeout=10, use_cache=False)

    assert timeouts == [10]
    assert report["active_adaptive_applied"] == 0
    assert report["valid"] == 1
