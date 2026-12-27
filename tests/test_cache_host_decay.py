"""AUD-22: o TTL do válido em cache segue o decaimento medido por host.

84% do publicado vinha do cache com TTL fixo de 7 dias, a revalidação achava
3,2% de mortas e o limiar de host degradado (30% de confirmação) nunca
disparava. Fixtures sintéticas.
"""

from __future__ import annotations

import json
import time

import pytest

import iptv_pipeline as pipeline
from conftest import make_m3u

DAY = 86400


class TestHostTtl:
    def test_more_decay_means_shorter_ttl(self) -> None:
        fast_decay = pipeline.host_valid_ttl(20.0, 7 * DAY, DAY)
        slow_decay = pipeline.host_valid_ttl(1.0, 7 * DAY, DAY)
        assert fast_decay < slow_decay

    def test_floor_and_ceiling(self) -> None:
        assert pipeline.host_valid_ttl(0.0, 7 * DAY, DAY) == 7 * DAY
        assert pipeline.host_valid_ttl(20.0, 7 * DAY, DAY) == DAY
        assert pipeline.host_valid_ttl(90.0, 7 * DAY, DAY) == DAY
        assert pipeline.host_valid_ttl(-5.0, 7 * DAY, DAY) == 7 * DAY
        # Metade do caminho até o piso.
        assert pipeline.host_valid_ttl(10.0, 7 * DAY, DAY) == 4 * DAY
        # Teto abaixo do piso: vale o piso.
        assert pipeline.host_valid_ttl(0.0, 3600, DAY) == DAY


class TestDecayStore:
    def test_merge_needs_min_samples_and_averages(self, project_env) -> None:
        first = pipeline.update_cache_host_decay(
            {"a.test": [True] * 8 + [False] * 2, "b.test": [False] * 2}, {}
        )
        assert first == {"a.test": 20.0}
        second = pipeline.update_cache_host_decay(
            {"a.test": [True] * 10}, pipeline.load_cache_host_decay()
        )
        assert second == {"a.test": 10.0}
        assert pipeline.load_cache_host_decay() == {"a.test": 10.0}

    def test_broken_or_missing_file_reads_empty(self, project_env) -> None:
        path = pipeline._cache_decay_path()
        assert pipeline.load_cache_host_decay() == {}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{", encoding="utf-8")
        assert pipeline.load_cache_host_decay() == {}
        path.write_text(json.dumps({"hosts": []}), encoding="utf-8")
        assert pipeline.load_cache_host_decay() == {}
        path.write_text(
            json.dumps({"hosts": {"a.test": "x", "b.test": 3}}), encoding="utf-8"
        )
        assert pipeline.load_cache_host_decay() == {"b.test": 3.0}


def _seed_cache(urls: list[str]) -> None:
    pipeline.ValidationCache().set_many([(url, True, "ok", 10.0, "") for url in urls])


@pytest.fixture
def cached_hosts(project_env, monkeypatch):
    """Dois hosts com válidos em cache; um decai, o outro não.

    ``.ts`` de propósito: o válido HLS já tem TTL curto (``valid_hls``) e não
    chegaria a ser encurtado pelo decaimento.
    """
    decaying = [f"https://decai.exemplo.test/c{i}.ts" for i in range(10)]
    stable = [f"https://estavel.exemplo.test/c{i}.ts" for i in range(10)]
    urls = decaying + stable
    (project_env["current"] / "normalized.m3u").write_text(
        make_m3u(*[(f"id{i}", f"Canal {i}", u) for i, u in enumerate(urls)]),
        encoding="utf-8",
    )
    _seed_cache(urls)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER", False)
    # Revalida tudo: a amostra fica determinística.
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 100.0)
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_ADAPTIVE_MIN_SAMPLES", 1000)

    def probe(url, _timeout, _user_agent, _kwargs):
        dead = url.startswith("https://decai") and url.endswith(("c0.ts", "c1.ts"))
        return (False, "http=404", 5.0) if dead else (True, "ffprobe ok", 5.0)

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", probe)
    return decaying, stable


def _expiry(url: str) -> float:
    import contextlib
    import sqlite3

    with contextlib.closing(sqlite3.connect(pipeline.VALIDATION_CACHE_PATH)) as conn:
        row = conn.execute(
            "SELECT expires_at FROM stream_cache WHERE url=? AND ok=1", (url,)
        ).fetchone()
    return float(row[0])


def test_validation_shortens_ttl_of_decaying_host(cached_hosts) -> None:
    decaying, stable = cached_hosts
    started = time.time()

    report = pipeline.validate_playlist(workers=1, timeout=5, use_cache=True)

    adaptation = report["cache_adaptation"]
    assert adaptation["decay_ttl_hosts"] == 1
    assert adaptation["decay_shortened_entries"] >= 1
    assert pipeline.load_cache_host_decay() == {
        "decai.exemplo.test": 20.0,
        "estavel.exemplo.test": 0.0,
    }
    # Host com 20% de mortas fica no piso (1 dia); o estável, no teto.
    assert _expiry(decaying[5]) <= started + DAY + 60
    assert _expiry(stable[5]) > started + 6 * DAY


def test_hot_host_gets_a_bigger_revalidation_sample(project_env, monkeypatch) -> None:
    urls = [f"https://quente.exemplo.test/c{i}.m3u8" for i in range(400)]
    urls += [f"https://frio.exemplo.test/c{i}.m3u8" for i in range(400)]
    (project_env["current"] / "normalized.m3u").write_text(
        make_m3u(*[(f"id{i}", f"Canal {i}", u) for i, u in enumerate(urls)]),
        encoding="utf-8",
    )
    _seed_cache(urls)
    pipeline.update_cache_host_decay(
        {"quente.exemplo.test": [False] * 5, "frio.exemplo.test": [True] * 5}, {}
    )
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(pipeline, "DEFAULT_HOST_PREFILTER", False)
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 5.0)
    probed: list[str] = []

    def probe(url, _timeout, _user_agent, _kwargs):
        probed.append(url)
        return True, "ffprobe ok", 5.0

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", probe)
    pipeline.validate_playlist(workers=1, timeout=5, use_cache=True)

    hot = sum("quente" in url for url in probed)
    cold = sum("frio" in url for url in probed)
    assert hot > 2 * cold > 0


def _sampled_run(monkeypatch, day: int, answer) -> tuple[list[str], dict]:
    """Uma validação no dia pedido; devolve as URLs testadas e o relatório."""
    probed: list[str] = []

    def probe(url, _timeout, _user_agent, _kwargs):
        probed.append(url)
        ok = answer(url)
        return ok, "ffprobe ok" if ok else "http=404", 5.0

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "socks_proxy_configured", lambda: False)
        patch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
        patch.setattr(pipeline, "DEFAULT_HOST_PREFILTER", False)
        patch.setattr(pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 5.0)
        patch.setattr(pipeline, "_validate_stream_timed_compat", probe)
        patch.setattr(pipeline, "_cache_sample_day", lambda: day)
        report = pipeline.validate_playlist(workers=1, timeout=5, use_cache=True)
    return probed, report


def test_revalidation_sample_moves_every_day(project_env, monkeypatch) -> None:
    """Com janela fixa, quem não era sorteado no 1º dia nunca era conferido."""
    urls = [f"https://estavel.exemplo.test/c{i}.ts" for i in range(400)]
    (project_env["current"] / "normalized.m3u").write_text(
        make_m3u(*[(f"id{i}", f"Canal {i}", u) for i, u in enumerate(urls)]),
        encoding="utf-8",
    )
    _seed_cache(urls)
    first, _ = _sampled_run(monkeypatch, 740_000, lambda _url: True)
    again, _ = _sampled_run(monkeypatch, 740_000, lambda _url: True)
    second, _ = _sampled_run(monkeypatch, 740_001, lambda _url: True)
    assert first and second
    assert sorted(first) == sorted(again)
    assert not set(first) & set(second)


def test_dead_medium_host_loses_its_cached_channels(project_env, monkeypatch) -> None:
    """Amostra pequena toda reprovada: as falhas frescas completam a prova."""
    cached = [f"https://caiu.exemplo.test/c{i}.ts" for i in range(120)]
    fresh = [f"https://caiu.exemplo.test/novo{i}.ts" for i in range(30)]
    alive = [f"https://vivo.exemplo.test/c{i}.ts" for i in range(120)]
    broken = [f"https://vivo.exemplo.test/novo{i}.ts" for i in range(30)]
    urls = cached + fresh + alive + broken
    (project_env["current"] / "normalized.m3u").write_text(
        make_m3u(*[(f"id{i}", f"Canal {i}", u) for i, u in enumerate(urls)]),
        encoding="utf-8",
    )
    _seed_cache(cached + alive)
    probed, report = _sampled_run(monkeypatch, 740_000, lambda url: url in alive)
    sampled = [url for url in probed if url in cached]
    # Sozinha, a amostra não chega ao mínimo de 20 exigido.
    assert 0 < len(sampled) < pipeline.DEFAULT_CACHE_ADAPTIVE_MIN_SAMPLES
    adaptation = report["cache_adaptation"]
    # O host vivo tem as mesmas 30 falhas novas, mas a amostra dele respondeu.
    assert adaptation["degraded_hosts"] == ["caiu.exemplo.test"]
    assert adaptation["stale_cache_invalidations"] == len(cached) - len(set(sampled))


def test_decay_write_failure_preserves_validation_results(cached_hosts, monkeypatch):
    def fail(*args):
        raise OSError("sem espaço")

    logs = []
    monkeypatch.setattr(pipeline, "update_cache_host_decay", fail)
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **kw: logs.append(message)
    )
    report = pipeline.validate_playlist(workers=1, timeout=5, use_cache=True)
    assert report["valid"] == 18
    assert any("decaimento do cache nao gravado: sem espaço" in line for line in logs)
