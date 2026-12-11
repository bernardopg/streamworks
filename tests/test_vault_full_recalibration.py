"""AUD-02: a full testa o cofre inteiro e recalibra o descanso por classe.

Até 2026-12-11 a full herdava o pulo do cofre (84.466 URLs, 34,2%, na full
``2057cb55``), e classes soft descansavam até 56 dias como um 404. Fixtures
sintéticas: nenhuma fonte, URL ou dado do host real.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import iptv_pipeline
from iptv_vault import REJECTED, StreamVault, VaultPolicy

DAY = 86_400.0
DEAD = "http://cofre.exemplo.test/morto.m3u8"
BACK = "http://cofre.exemplo.test/voltou.m3u8"
ALIVE = "http://vivo.exemplo.test/ok.m3u8"


def _write_playlist(path: Path, urls: list[str]) -> None:
    lines = ["#EXTM3U"]
    for i, url in enumerate(urls):
        lines.append(f'#EXTINF:-1 iptv-source="fonte" tvg-name="C{i}",C{i}')
        lines.append(url)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def rested(project_env, monkeypatch):
    """Playlist com dois streams em descanso no cofre e um vivo."""
    _write_playlist(project_env["current"] / "normalized.m3u", [DEAD, BACK, ALIVE])
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_PREFILTER", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_VAULT_PROBATION_PCT", 0.0)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_VAULT_PROBATION_KNOWN_PCT", 0.0)
    now = time.time()
    with StreamVault(iptv_pipeline.stream_vault_path()) as vault:
        for _ in range(3):
            vault.record(
                [
                    (iptv_pipeline.catalog_url_key(DEAD), False, "dead_http"),
                    (iptv_pipeline.catalog_url_key(BACK), False, "dead_http"),
                ],
                now=now - 60,
            )
    calls: list[str] = []

    def probe(url, _timeout, _user_agent, **_kwargs):
        calls.append(url)
        if url == DEAD:
            return False, "[http] failure=http_4xx; http=404", 0.1
        return True, "ok", 0.1

    monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", probe)
    return calls


def test_daily_skips_the_vault_and_full_tests_it(rested) -> None:
    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)

    assert sorted(rested) == [ALIVE]
    assert report["not_tested_reasons"] == {"vault_rejected": 2}
    assert report["stream_vault"]["ignored"] is False

    rested.clear()
    report = iptv_pipeline.validate_playlist(
        use_cache=False, workers=1, ignore_vault=True
    )

    assert sorted(rested) == sorted([DEAD, BACK, ALIVE])
    assert "vault_rejected" not in (report["not_tested_reasons"] or {})
    vault = report["stream_vault"]
    assert vault["ignored"] is True
    assert vault["skipped"] == 0
    assert vault["reviewed"] == 2
    # O que respondeu sai do cofre; a taxa da classe fica medida.
    assert vault["recovery"] == {"dead_http": {"tested": 2, "recovered": 1}}
    assert vault["transitions"]["recuperado"] == 1
    assert vault["by_class"]["dead_http"]["saidas"] == 1
    with StreamVault(iptv_pipeline.stream_vault_path()) as store:
        assert store.recovery_rates() == {"dead_http": 0.5}
        assert store.resting([iptv_pipeline.catalog_url_key(BACK)]) == {}


def test_full_flag_comes_from_the_environment(rested, monkeypatch) -> None:
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_STREAM_VAULT_IGNORE", True)

    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)

    assert sorted(rested) == sorted([DEAD, BACK, ALIVE])
    assert report["stream_vault"]["ignored"] is True


def test_soft_class_never_rests_beyond_the_cap() -> None:
    policy = VaultPolicy()

    for rejections in range(1, 8):
        for failure_class in ("transient", "headers_or_geo_blocked", "geo_blocked"):
            assert policy.rest_seconds(failure_class, rejections) <= 3 * DAY
    # Classe definitiva segue dobrando até o teto geral.
    assert policy.rest_seconds("dead_http", 5) == 56 * DAY


def test_measured_recovery_shortens_the_class_rest() -> None:
    policy = VaultPolicy()

    assert policy.class_max_days("dead_http") == 56.0
    assert policy.class_max_days("dead_http", 0.0) == 56.0
    # 25% recuperado é metade do caminho até a base de 7 dias.
    assert policy.class_max_days("dead_http", 0.25) == pytest.approx(31.5)
    assert policy.class_max_days("dead_http", 0.5) == 7.0
    assert policy.class_max_days("dead_http", 0.9) == 7.0
    assert policy.rest_seconds("dead_http", 5, 0.5) == 7 * DAY
    # Soft continua no teto próprio, com ou sem medição.
    assert policy.class_max_days("transient", 0.0) == 3.0


def test_recovery_feeds_the_next_rest(tmp_path) -> None:
    path = tmp_path / "vault.db"
    with StreamVault(path) as vault:
        vault.record_recovery({"dead_http": 4, "vazia": 0}, {"dead_http": 2}, now=1)
        assert vault.recovery_rates() == {"dead_http": 0.5}
        for moment in range(3):
            vault.record([("k", False, "dead_http")], now=float(moment))
        [(next_check, _streak)] = vault.resting(["k"], now=3).values()
        # Com 50% de recuperação o teto da classe é a base: 7 dias.
        assert next_check == pytest.approx(2 + 7 * DAY)
        assert vault.last_by_class == {("novo_rejeito", "dead_http"): 1}
        assert vault.resting_classes(["k"], now=3) == {"k": "dead_http"}
        # Medição nova substitui a anterior.
        vault.record_recovery({"dead_http": 10}, {}, now=2)
        assert vault.recovery_rates() == {"dead_http": 0.0}


def test_policy_reads_new_caps_from_env(monkeypatch) -> None:
    monkeypatch.setenv("IPTV_STREAM_VAULT_SOFT_MAX_DAYS", "2")
    monkeypatch.setenv("IPTV_STREAM_VAULT_RECOVERY_FULL_PCT", "40")

    policy = VaultPolicy.from_env()

    assert policy.soft_max_days == 2.0
    assert policy.recovery_full_pct == 40.0
    assert REJECTED == "rejeito"
