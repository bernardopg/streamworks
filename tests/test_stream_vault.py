"""Cofre de streams: estado por stream, reteste espaçado e jazida própria."""

from __future__ import annotations

import contextlib
import csv
import json
import sqlite3

import pytest

import iptv_pipeline
from iptv_quality import full_candidate_gate, full_quality_gate
from iptv_vault import GOLD, REJECTED, SUSPECT, StreamVault, VaultPolicy

DAY = 86_400.0


def _state(path, key):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        return conn.execute(
            "SELECT state, fail_streak, rejections, next_check_at "
            "FROM stream_state WHERE key=?",
            (key,),
        ).fetchone()


def test_definitive_failures_rest_with_doubling_interval(tmp_path) -> None:
    path = tmp_path / "vault.db"
    with StreamVault(path) as vault:
        for day in range(2):
            assert not vault.record([("k", False, "dead_http")], now=day * DAY)
            assert _state(path, "k")[0] == SUSPECT
        assert vault.record([("k", False, "dead_http")], now=2 * DAY) == {
            "novo_rejeito": 1
        }
        state, streak, rejections, next_check = _state(path, "k")
        assert (state, streak, rejections) == (REJECTED, 3, 1)
        assert next_check == 2 * DAY + 7 * DAY
        assert vault.resting(["k", "other"], now=3 * DAY) == {"k": (next_check, 3)}
        # Venceu: sai do descanso, volta à bateia e, falhando, dobra o prazo.
        assert vault.resting(["k"], now=next_check + 1) == {}
        vault.record([("k", False, "dead_http")], now=next_check + 1)
        assert _state(path, "k")[3] == next_check + 1 + 14 * DAY
        # Um ok devolve o stream ao ouro e zera o histórico.
        assert vault.record([("k", True, "functional")], now=40 * DAY) == {
            "recuperado": 1
        }
        assert _state(path, "k")[:3] == (GOLD, 0, 0)
        assert vault.stats(now=40 * DAY) == {GOLD: 1, "rejeito_em_descanso": 0}


def test_soft_failures_need_more_evidence_and_rest_less(tmp_path) -> None:
    policy = VaultPolicy(soft_streak=2, soft_base_days=3, max_days=4)
    with StreamVault(tmp_path / "vault.db", policy) as vault:
        vault.record([("k", False, "headers_or_geo_blocked")], now=0)
        assert _state(tmp_path / "vault.db", "k")[0] == SUSPECT
        vault.record([("k", False, "transient")], now=1)
        assert _state(tmp_path / "vault.db", "k")[3] == 1 + 3 * DAY
    # Teto do intervalo: classe soft para em 3 dias (AUD-02), definitiva no
    # ``max_days``.
    assert policy.rest_seconds("transient", 5) == 3 * DAY
    assert policy.rest_seconds("dead_http", 5) == 4 * DAY


def test_recently_good_stream_never_rests(tmp_path) -> None:
    path = tmp_path / "vault.db"
    policy = VaultPolicy(definitive_streak=1, ok_memory_days=30)
    with StreamVault(path, policy) as vault:
        vault.record([("k", True, "functional")], now=0)
        vault.record([("k", False, "dead_http")], now=DAY)
        vault.record([("k", False, "dead_http")], now=2 * DAY)
        assert _state(path, "k")[:2] == (SUSPECT, 2)
        # A memória do ouro expira: sem ok há 30 dias, volta a poder descansar.
        vault.record([("k", False, "dead_http")], now=31 * DAY)
        assert _state(path, "k")[0] == REJECTED


def test_policy_reads_environment(monkeypatch) -> None:
    monkeypatch.setenv("IPTV_STREAM_VAULT_DEFINITIVE_STREAK", "2")
    monkeypatch.setenv("IPTV_STREAM_VAULT_SOFT_DAYS", "invalido")
    monkeypatch.setenv("IPTV_STREAM_VAULT_OK_MEMORY_DAYS", "10")
    policy = VaultPolicy.from_env()
    assert policy.definitive_streak == 2
    assert policy.ok_memory_days == 10.0
    assert policy.soft_base_days == 3.0


def _write_playlist(path, rows) -> None:
    lines = ["#EXTM3U"]
    for source, title, url in rows:
        lines.append(f'#EXTINF:-1 iptv-source="{source}" tvg-name="{title}",{title}')
        lines.append(url)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_validation_rests_rejected_streams_and_retests_when_due(
    project_env, monkeypatch
) -> None:
    dead = "http://dead.example/a.m3u8"
    alive = "http://alive.example/b.m3u8"
    _write_playlist(
        project_env["current"] / "normalized.m3u",
        [("fonte", "Morto", dead), ("fonte", "Vivo", alive)],
    )
    calls: list[str] = []

    def probe(url, _timeout, _user_agent, **_kwargs):
        calls.append(url)
        if url == dead:
            return False, "[http] failure=http_4xx; http=404", 0.1
        return True, "ok", 0.1

    monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    for _ in range(3):
        report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)
    assert report["stream_vault"]["transitions"] == {"novo_rejeito": 1}

    calls.clear()
    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)
    assert calls == [alive]
    assert report["not_tested_reasons"] == {"vault_rejected": 1}
    assert report["stream_vault"]["skipped"] == 1
    assert report["metrics_contract"]["valid"] is True
    ranking = project_env["reports"] / iptv_pipeline.today_str() / "ranking.csv"
    with ranking.open(encoding="utf-8") as fh:
        rows = {row["source"]: row for row in csv.DictReader(fh)}
    assert rows["fonte"]["vault_skipped"] == "1"

    # Prazo vencido: o rejeito volta à bateia no run seguinte.
    with contextlib.closing(sqlite3.connect(iptv_pipeline.stream_vault_path())) as conn:
        conn.execute("UPDATE stream_state SET next_check_at=0")
        conn.commit()
    calls.clear()
    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)
    assert sorted(calls) == [alive, dead]
    assert report["stream_vault"]["transitions"] == {"rejeito_mantido": 1}

    # Desligado, nada descansa.
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_STREAM_VAULT", False)
    calls.clear()
    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)
    assert sorted(calls) == [alive, dead]
    assert report["stream_vault"]["enabled"] is False


def test_validation_survives_unusable_vault(project_env, monkeypatch) -> None:
    _write_playlist(
        project_env["current"] / "normalized.m3u",
        [("fonte", "Vivo", "http://alive.example/b.m3u8")],
    )
    monkeypatch.setattr(
        iptv_pipeline, "validate_stream_timed", lambda *_a, **_k: (True, "ok", 0.1)
    )
    blocker = project_env["data"] / "blocker"
    blocker.write_text("arquivo, não diretório", encoding="utf-8")
    monkeypatch.setenv("IPTV_STREAM_VAULT_PATH", str(blocker / "vault.db"))
    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)
    assert report["valid"] == 1
    assert report["stream_vault"]["enabled"] is False


def _quarantine_setup(project_env, extra_rows=()):
    line = "fraca|https://fraca.example/l.m3u|country/br|BR"
    (project_env["config"] / "sources.txt").write_text(
        f"{line}\nboa|https://boa.example/l.m3u|country/br|BR\n", encoding="utf-8"
    )
    _write_playlist(
        project_env["current"] / "functional.m3u",
        [
            ("fraca", "Pepita", "http://ouro.example/1.m3u8"),
            ("boa", "Outro", "http://boa.example/2.m3u8"),
            *extra_rows,
        ],
    )
    return {"source": "fraca", "config_name": "fraca", "line": line, "success_rate": 2}


def test_quarantine_rescues_streams_and_vault_feeds_merge(project_env) -> None:
    suggestion = _quarantine_setup(project_env)

    assert iptv_pipeline.apply_quarantine([suggestion], date="2026-09-23") == 1
    sources = (project_env["config"] / "sources.txt").read_text(encoding="utf-8")
    assert "# fraca|" in sources and "cofre 1 2026-09-23" in sources
    vault_file = iptv_pipeline.stream_vault_playlist_path()
    text = vault_file.read_text(encoding="utf-8")
    assert "http://ouro.example/1.m3u8" in text
    assert "http://boa.example/2.m3u8" not in text
    assert 'iptv-source="streamworks-vault"' in text
    assert 'iptv-vault-origin="fraca"' in text

    # Resgatar de novo não duplica.
    again = iptv_pipeline.rescue_sources_to_vault(["fraca"])
    assert again == {"fraca": {"rescued": 1, "already": 1, "tokenized": 0}}
    assert vault_file.read_text(encoding="utf-8").count("ouro.example") == 1

    raw = project_env["raw"] / iptv_pipeline.report_date_str()
    raw.mkdir(parents=True, exist_ok=True)
    _write_playlist(raw / "boa.m3u", [("boa", "Outro", "http://boa.example/2.m3u8")])
    iptv_pipeline.merge_playlists()
    master = (project_env["current"] / "master.m3u").read_text(encoding="utf-8")
    assert "http://ouro.example/1.m3u8" in master
    assert 'iptv-source="streamworks-vault"' in master


def test_automation_keeps_sources_with_valid_tokenized_streams(project_env) -> None:
    suggestion = _quarantine_setup(
        project_env, [("fraca", "Token", "http://t.example/x.m3u8?token=abc")]
    )
    assert iptv_pipeline.apply_quarantine([suggestion], protect_tokenized=True) == 0
    assert not iptv_pipeline.stream_vault_playlist_path().exists()
    # Decisão manual aposenta mesmo assim, resgatando só o que não expira.
    assert iptv_pipeline.apply_quarantine([suggestion]) == 1
    text = iptv_pipeline.stream_vault_playlist_path().read_text(encoding="utf-8")
    assert "ouro.example" in text and "token=abc" not in text


def test_rescue_without_published_playlist_is_noop(project_env) -> None:
    assert iptv_pipeline.rescue_sources_to_vault(["x", ""]) == {
        "x": {"rescued": 0, "already": 0, "tokenized": 0}
    }
    assert iptv_pipeline.rescue_sources_to_vault([]) == {}


@pytest.mark.parametrize(
    ("url", "tokenized"),
    [
        ("http://a.example/x.m3u8?token=1", True),
        ("http://a.example/x.m3u8?id=1", False),
        ("http://[::1/x", True),
    ],
)
def test_tokenized_stream_detection(url, tokenized) -> None:
    assert iptv_pipeline._is_tokenized_stream(url) is tokenized


def test_quarantine_counts_resting_streams_as_failures(project_env) -> None:
    (project_env["config"] / "sources.txt").write_text(
        "fraca|https://fraca.example/l.m3u|g|BR\n", encoding="utf-8"
    )
    day = project_env["reports"] / "2026-09-23"
    day.mkdir(parents=True)
    with (day / "ranking.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "source",
                "total",
                "tested",
                "fresh_tested",
                "fresh_valid",
                "fresh_success_rate",
                "not_tested",
                "vault_skipped",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "source": "fraca",
                "total": 100,
                "tested": 10,
                "fresh_tested": 10,
                "fresh_valid": 5,
                "fresh_success_rate": 50.0,
                "not_tested": 90,
                "vault_skipped": 90,
            }
        )
    suggestions = iptv_pipeline.suggest_quarantine(
        date="2026-09-23", min_success_pct=10.0
    )
    assert [(s["source"], s["success_rate"]) for s in suggestions] == [("fraca", 5.0)]


def test_quality_gates_reject_vault_skips_in_the_full() -> None:
    """AUD-02: a full testa o cofre; um pulo dele é cobertura que faltou."""
    validation = {
        "run_id": "r",
        "status": "completed",
        "metrics_contract": {
            "schema": "streamworks-validation-metrics/v1",
            "valid": True,
        },
        "total_checked": 4,
        "tested_total": 2,
        "fresh_tested": 2,
        "fresh_valid": 1,
        "valid": 1,
        "invalid": 1,
        "not_tested": 2,
        "not_tested_reasons": {"unsupported_drm": 1, "vault_rejected": 1},
        "published": 1,
        "hysteresis": {"held": 0},
        "http_preflight_enabled": True,
        "active_probe": True,
        "ffmpeg_memory_limit_mib": 640,
    }
    assert (
        "full sem cobertura fresca integral" in full_quality_gate(validation)["errors"]
    )
    stage = {"run_id": "r", "status": "completed"}
    report = {
        "run_id": "r",
        "fetch": {**stage, "total": 1, "fail": 0, "backoff_skipped": 0},
        "epgs": {**stage, "total": 1, "tested": 1, "invalid": 0},
        "merge": {**stage, "entries": 4},
        "normalize": {**stage, "entries_out": 4},
        "validate": validation,
        "profiles": {**stage, "profiles": [{"slug": "all", "entries": 1}]},
        "logos": {
            **stage,
            "streams_total": 1,
            "streams_with_accessible_logo": 1,
            "streams_without_accessible_logo": 0,
        },
    }
    result = full_candidate_gate(report)
    assert any("não testados" in failure for failure in result["failures"])
    assert json.dumps(result)
    # Só o DRM segue como pulo intencional.
    validation["not_tested_reasons"] = {"unsupported_drm": 2}
    assert (
        "full sem cobertura fresca integral"
        not in full_quality_gate(validation)["errors"]
    )


def _catalog_history(project_env, outcomes):
    """outcomes: [(url, source, [ok por run])] → runs completos no catálogo."""
    from types import SimpleNamespace

    from iptv_catalog import CatalogStore, PipelineRun

    runs = max(len(flags) for _url, _source, flags in outcomes)
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        with catalog.transaction():
            for index in range(runs):
                run = PipelineRun(f"run-{index}", f"2026-09-{10 + index:02d}", "c")
                catalog.upsert_run(run, status="completed", finished_at=run.started_at)
                for ordinal, (url, source, flags) in enumerate(outcomes):
                    entry = SimpleNamespace(
                        url=url,
                        source=source,
                        source_url=f"https://{source}.example/l.m3u",
                        source_group="g",
                        title=source,
                    )
                    catalog.record_entry(run, entry, ordinal)
                    catalog.record_validation(
                        run,
                        entry,
                        flags[index],
                        "ok" if flags[index] else "[http] http=404",
                        None,
                        False,
                    )


def test_seed_wake_and_report_through_cli(project_env) -> None:
    import iptv_ops

    dead = "http://dead.example/a.m3u8"
    _catalog_history(
        project_env,
        [
            (dead, "fraca", [False, False, False]),
            ("http://alive.example/b.m3u8", "boa", [True, True, True]),
        ],
    )

    def run(*argv):
        args = iptv_ops.build_parser().parse_args(["vault", *argv])
        return args.func(args)

    seeded = run("seed", "--runs", "3")
    assert seeded["states"]["rejeito"] == 1 and seeded["states"]["ouro"] == 1
    with pytest.raises(FileExistsError):
        run("seed")
    assert run("seed", "--force")["states"]["rejeito"] == 1

    from iptv_catalog import catalog_url_key

    key = catalog_url_key(dead)
    with StreamVault(iptv_pipeline.stream_vault_path()) as vault:
        vault.connection.execute(
            "UPDATE stream_state SET next_check_at=9e12 WHERE key=?", (key,)
        )
        vault.connection.commit()
    assert run("retest", "--host", "alive.example")["woken"] == 0
    assert run("retest", "--source", "fraca")["woken"] == 1
    with StreamVault(iptv_pipeline.stream_vault_path()) as vault:
        vault.connection.execute("UPDATE stream_state SET next_check_at=9e12")
        vault.connection.commit()
    assert run("retest", "--host", "dead.example")["woken"] == 1
    assert run("retest", "--all")["woken"] == 0
    with pytest.raises(ValueError):
        run("retest")

    report = run()
    assert report["action"] == "stats"
    assert report["states"]["rejeito"] == 1
    assert report["rescued_streams"] == 0


def test_seed_requires_catalog(project_env) -> None:
    with pytest.raises(FileNotFoundError):
        iptv_pipeline.stream_vault_seed()


def test_unretire_restores_source_and_releases_vault_copy(project_env) -> None:
    import iptv_ops

    suggestion = _quarantine_setup(project_env)
    iptv_pipeline.apply_quarantine([suggestion], date="2026-09-23")
    assert iptv_pipeline.stream_vault_report()["rescued_by_source"] == {"fraca": 1}

    args = iptv_ops.build_parser().parse_args(
        ["vault", "unretire", "--source", "fraca"]
    )
    assert args.func(args) == {"action": "unretire", "revived": 1, "released": 1}
    sources = (project_env["config"] / "sources.txt").read_text(encoding="utf-8")
    assert (
        sources.startswith("fraca|") and "(reativado" in sources and "manual" in sources
    )
    assert "ouro.example" not in iptv_pipeline.stream_vault_playlist_path().read_text(
        encoding="utf-8"
    )
    # Fonte já ativa: só limpa eventuais cópias.
    assert args.func(args) == {"action": "unretire", "revived": 0, "released": 0}
    bad = iptv_ops.build_parser().parse_args(["vault", "unretire"])
    with pytest.raises(ValueError):
        bad.func(bad)
    assert iptv_pipeline.release_sources_from_vault([]) == 0


def test_stats_expose_vault_metrics(project_env) -> None:
    suggestion = _quarantine_setup(project_env)
    iptv_pipeline.apply_quarantine([suggestion])
    report = iptv_pipeline.stream_vault_report()
    assert report["rescued_streams"] == 1
    assert report["states"] == {}


def test_probation_retests_part_of_the_resting_streams(
    project_env, monkeypatch
) -> None:
    """Fatia diária de reteste: canal de família volta com fatia maior.

    Em 2026-12-09, 30% de uma amostra de streams brasileiros em descanso
    respondia na hora; sem reteste eles só voltariam em 7 a 56 dias.
    """
    dead_known = "https://cdn.test/premiere4.m3u8"
    dead_other = "https://cdn.test/fast.m3u8"
    _write_playlist(
        project_env["current"] / "normalized.m3u",
        [("fonte", "PREMIERE 4 FHD", dead_known), ("fonte", "Canal FAST", dead_other)],
    )
    calls: list[str] = []

    def probe(url, _timeout, _user_agent, **_kwargs):
        calls.append(url)
        return False, "[http] failure=http_4xx; http=404", 0.1

    monkeypatch.setattr(iptv_pipeline, "validate_stream_timed", probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    for _ in range(3):
        iptv_pipeline.validate_playlist(use_cache=False, workers=1)

    # Fatia de 100% só para canal conhecido: o Premiere volta, o FAST descansa.
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_VAULT_PROBATION_KNOWN_PCT", 100.0)
    calls.clear()
    report = iptv_pipeline.validate_playlist(use_cache=False, workers=1)
    assert calls == [dead_known]
    assert report["stream_vault"]["probation"] == 1
    assert report["stream_vault"]["skipped"] == 1

    # Fatia geral de 100%: os dois voltam.
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_VAULT_PROBATION_PCT", 100.0)
    calls.clear()
    iptv_pipeline.validate_playlist(use_cache=False, workers=1)
    assert sorted(calls) == [dead_other, dead_known]


def test_probation_selection_is_stable_per_day() -> None:
    entry = iptv_pipeline.Entry(
        source="s",
        source_url="",
        source_group="g",
        source_notes="",
        url="https://x.test/a",
        title="Canal",
    )
    first = [iptv_pipeline.vault_probation_selected(entry, "2026-12-09")]
    assert first * 3 == [
        iptv_pipeline.vault_probation_selected(entry, "2026-12-09") for _ in range(3)
    ]
