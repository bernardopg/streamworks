"""Backoff de mortos crônicos, blocklist de hosts, quarentena por volume,
concentração por host, modo herdado do ponteiro e estabilidade do catálogo."""

from __future__ import annotations

import csv
import contextlib
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import iptv_pipeline
import pytest
from iptv_catalog import CacheTtlPolicy, CatalogStore, PipelineRun

POLICY = CacheTtlPolicy(
    valid_http=1000,
    valid_hls=1000,
    valid_tokenized=1000,
    invalid_transient=10,
    invalid_definitive=50,
)


def _cache_row(path, url_fragment):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        return conn.execute(
            "SELECT ok, fail_count, expires_at - checked_at FROM stream_cache "
            "WHERE url LIKE ?",
            (f"%{url_fragment}%",),
        ).fetchone()


def test_cache_backoff_escalates_definitive_failures(tmp_path):
    cache = iptv_pipeline.ValidationCache(path=tmp_path / "cache.db", policy=POLICY)
    url = "https://dead.example/stream.ts"

    expected = [50, 150, 350, 700, 700]  # fatores 1, 3, 7, 14 com teto
    for attempt, ttl in enumerate(expected, 1):
        cache.set_many([(url, False, "http 404", None)])
        ok, fails, delta = _cache_row(tmp_path / "cache.db", "dead.example")
        assert (ok, fails) == (0, attempt)
        assert round(delta) == ttl

    # Falha transitória preserva o contador sem escalonar o TTL definitivo.
    cache.set_many([(url, False, "timeout", None)])
    ok, fails, delta = _cache_row(tmp_path / "cache.db", "dead.example")
    assert (ok, fails) == (0, 5)
    assert round(delta) == 10

    # Sucesso zera o contador.
    cache.set_many([(url, True, "ok", 42.0)])
    ok, fails, _delta = _cache_row(tmp_path / "cache.db", "dead.example")
    assert (ok, fails) == (1, 0)


def test_purge_expired_retains_invalid_rows_for_backoff(tmp_path):
    cache = iptv_pipeline.ValidationCache(path=tmp_path / "cache.db", policy=POLICY)
    cache.set_many(
        [
            ("https://dead.example/a.ts", False, "http 404", None),
            ("https://alive.example/b.ts", True, "ok", 5.0),
        ]
    )
    now = time.time()
    with contextlib.closing(sqlite3.connect(tmp_path / "cache.db")) as conn, conn:
        # Expira tudo: o inválido recente fica retido; o válido expirado cai.
        conn.execute("UPDATE stream_cache SET expires_at = ?", (now - 60,))
    assert cache.purge_expired() == 1
    assert _cache_row(tmp_path / "cache.db", "dead.example") is not None

    with contextlib.closing(sqlite3.connect(tmp_path / "cache.db")) as conn, conn:
        conn.execute(
            "UPDATE stream_cache SET expires_at = ?",
            (now - iptv_pipeline._CACHE_INVALID_RETENTION - 60,),
        )
    assert cache.purge_expired() == 1
    assert _cache_row(tmp_path / "cache.db", "dead.example") is None


def test_suggest_quarantine_flags_high_volume_sources(project_env):
    reports = project_env["data"] / "reports" / iptv_pipeline.today_str()
    reports.mkdir(parents=True, exist_ok=True)
    with (reports / "ranking.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["source", "total", "valid", "success_rate"]
        )
        writer.writeheader()
        writer.writerow(
            {"source": "fonte-rate", "total": 100, "valid": 2, "success_rate": 2.0}
        )
        writer.writerow(
            {
                "source": "fonte-volume",
                "total": 3000,
                "valid": 300,
                "success_rate": 10.0,
            }
        )
        writer.writerow(
            {"source": "fonte-boa", "total": 3000, "valid": 2500, "success_rate": 83.3}
        )
    (project_env["config"] / "sources.txt").write_text(
        "fonte-rate|http://a.example/x.m3u|g\n"
        "fonte-volume|http://b.example/x.m3u|g\n"
        "fonte-boa|http://c.example/x.m3u|g\n",
        encoding="utf-8",
    )

    by_source = {
        str(s["source"]): str(s["reason"]) for s in iptv_pipeline.suggest_quarantine()
    }
    assert by_source == {"fonte-rate": "low_rate", "fonte-volume": "high_volume"}


def _seed_catalog(data_dir, results):
    """results: lista de (run_offset, url, ok)."""
    with CatalogStore(data_dir / "catalog.db") as catalog:
        runs: dict[int, PipelineRun] = {}
        with catalog.transaction():
            for offset, url, ok in results:
                run = runs.setdefault(
                    offset,
                    PipelineRun(
                        f"run-{offset}", f"2026-07-{10 + offset:02d}T00:00:00", "cfg"
                    ),
                )
                catalog.upsert_run(run, status="completed", finished_at=run.started_at)
                catalog.record_validation(
                    run, SimpleNamespace(url=url), ok, "detail", None, False
                )


def test_suggest_and_apply_blocked_hosts(project_env):
    urls_dead = [f"https://dead.example/{i}.ts" for i in range(3)]
    urls_alive = [f"https://alive.example/{i}.ts" for i in range(3)]
    results = []
    for offset in (1, 2):
        results += [(offset, url, False) for url in urls_dead]
        results += [(offset, url, True) for url in urls_alive]
    _seed_catalog(project_env["data"], results)
    suggestions = iptv_pipeline.suggest_blocked_hosts(runs=2, min_streams=3)
    assert [s["host"] for s in suggestions] == ["dead.example"]
    assert suggestions[0]["streams"] == 3

    assert iptv_pipeline.apply_blocked_hosts(suggestions) == 1
    assert "dead.example" in iptv_pipeline.load_blocked_hosts()
    # Já bloqueado: não sugere de novo.
    assert iptv_pipeline.suggest_blocked_hosts(runs=2, min_streams=3) == []


def test_blocked_and_collapsed_hosts_ignore_untested_skips(project_env):
    # Cofre/circuit breaker gravam ``skipped``: o host não foi testado e isso
    # não pode virar evidência de host morto nem de colapso.
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        with catalog.transaction():
            for offset in (1, 2, 3, 4):
                run = PipelineRun(
                    f"run-{offset}", f"2026-07-{10 + offset:02d}T00:00:00", "cfg"
                )
                catalog.upsert_run(run, status="completed", finished_at=run.started_at)
                for i in range(5):
                    entry = SimpleNamespace(url=f"https://rest.example/{i}.ts")
                    catalog.record_validation(
                        run, entry, False, "[vault] rejeito", None, False, tested=False
                    )
                ok_count = 30 if offset <= 2 else 0
                for i in range(30):
                    entry = SimpleNamespace(url=f"https://tripped.example/{i}.ts")
                    if offset <= 2:
                        catalog.record_validation(
                            run, entry, i < ok_count, "d", None, False
                        )
                    else:
                        catalog.record_validation(
                            run,
                            entry,
                            False,
                            "[circuit-breaker]",
                            None,
                            False,
                            tested=False,
                        )
    assert iptv_pipeline.suggest_blocked_hosts(runs=2, min_streams=3) == []
    assert (
        iptv_pipeline.suggest_collapsed_hosts(
            runs=2, floor=5, drop_pct=90.0, baseline_runs=10, min_peak=20
        )
        == []
    )


def _seed_tripped_host(data_dir, host, failed_by_run, total=120):
    """Host com circuito aberto: poucas falhas testadas, o resto pulado."""
    with CatalogStore(data_dir / "catalog.db") as catalog:
        with catalog.transaction():
            for offset, failed in enumerate(failed_by_run, 1):
                run = PipelineRun(
                    f"run-{offset}", f"2026-07-{10 + offset:02d}T00:00:00", "cfg"
                )
                catalog.upsert_run(run, status="completed", finished_at=run.started_at)
                for i in range(total):
                    tested = i < failed
                    catalog.record_validation(
                        run,
                        SimpleNamespace(url=f"https://{host}/{i}.ts"),
                        False,
                        "timeout" if tested else f"[circuit-breaker] host={host} down",
                        None,
                        False,
                        tested=tested,
                    )


def test_dead_host_cut_by_the_circuit_is_still_blocked(project_env):
    """O circuito abre com ~14 falhas: o host nunca somava 100 testados."""
    _seed_tripped_host(project_env["data"], "morto.example", (14, 13, 14))
    assert iptv_pipeline.suggest_blocked_hosts(runs=3, min_streams=100) == [
        {"host": "morto.example", "streams": 120, "runs": 3}
    ]


@pytest.mark.parametrize(
    "failed_by_run",
    [
        pytest.param((14, 0, 14), id="um-run-sem-teste"),
        pytest.param((2, 3, 2), id="falhas-testadas-de-menos"),
    ],
)
def test_circuit_skips_are_not_proof_of_a_dead_host(project_env, failed_by_run):
    _seed_tripped_host(project_env["data"], "talvez.example", failed_by_run)
    assert iptv_pipeline.suggest_blocked_hosts(runs=3, min_streams=100) == []


def test_run_windows_ignore_completed_runs_without_validation(project_env):
    results = []
    for offset in (1, 2):
        results.append((offset, "https://dead.example/a.ts", False))
        results.append((offset, "https://alive.example/a.ts", True))
    _seed_catalog(project_env["data"], results)
    # Runs de VOD/manutenção terminam "completed" sem validar streams; antes
    # ocupavam a janela e zeravam estabilidade e sugestões de bloqueio.
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        with catalog.transaction():
            run = PipelineRun("run-vod", "2026-07-20T00:00:00", "cfg")
            catalog.upsert_run(run, status="completed", finished_at=run.started_at)

    stats = iptv_pipeline.catalog_stability_stats(runs=2)
    assert stats["persistent_dead"] == 1
    assert stats["always_ok"] == 1
    suggestions = iptv_pipeline.suggest_blocked_hosts(runs=2, min_streams=1)
    assert [s["host"] for s in suggestions] == ["dead.example"]


def test_host_concentration_alerts_on_big_host_drop(project_env):
    current = project_env["current"]

    def write_functional(count):
        lines = ["#EXTM3U"]
        for i in range(count):
            lines.append(f"#EXTINF:-1,Canal {i}")
            lines.append(f"https://big.example/{i}.ts")
        (current / "functional.m3u").write_text("\n".join(lines), encoding="utf-8")

    write_functional(600)
    assert iptv_pipeline.host_concentration_alerts(min_streams=500) == []

    write_functional(100)
    alerts = iptv_pipeline.host_concentration_alerts(min_streams=500)
    assert len(alerts) == 1
    assert "big.example" in alerts[0] and "600" in alerts[0]

    # Bloqueado por nós (bot/auto-block): sumir da playlist não é queda.
    write_functional(600)
    iptv_pipeline.host_concentration_alerts(min_streams=500)
    iptv_pipeline.apply_blocked_hosts([{"host": "example"}])
    write_functional(0)
    assert iptv_pipeline.host_concentration_alerts(min_streams=500) == []


def test_catalog_mode_inherits_active_pointer(project_env, monkeypatch):
    monkeypatch.delenv("IPTV_CATALOG_MODE", raising=False)
    pointer = project_env["tmp"] / "catalog-active.json"
    monkeypatch.setattr(iptv_pipeline, "CATALOG_ACTIVE_POINTER", pointer)

    assert iptv_pipeline.catalog_mode() == "shadow"
    pointer.write_text(json.dumps({"mode": "active"}), encoding="utf-8")
    assert iptv_pipeline.catalog_mode() == "active"
    # Env explícito continua vencendo (rollback).
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    assert iptv_pipeline.catalog_mode() == "off"


def test_catalog_stability_stats_counts_states(project_env):
    results = []
    for offset in (1, 2):
        results.append((offset, "https://always.example/ok.ts", True))
        results.append((offset, "https://never.example/dead.ts", False))
        results.append((offset, "https://flap.example/x.ts", offset == 1))
    # Fora da janela de presença completa: só aparece em um run.
    results.append((2, "https://partial.example/y.ts", True))
    _seed_catalog(project_env["data"], results)

    stats = iptv_pipeline.catalog_stability_stats(runs=2)
    assert stats["tracked"] == 3
    assert stats["always_ok"] == 1
    assert stats["persistent_dead"] == 1
    assert stats["flapping"] == 1
    assert stats["flip_rate_pct"] == round(100 / 3, 2)


def _seed_collapse_catalog(data_dir, host_counts):
    """host_counts: {host: {offset: ok_count}} -> semeia N urls ok por run."""
    results = []
    for host, per_run in host_counts.items():
        for offset, ok_count in per_run.items():
            for i in range(ok_count):
                results.append((offset, f"https://{host}/{offset}-{i}.ts", True))
            # uma falha por run para o host aparecer mesmo com ok_count baixo
            results.append((offset, f"https://{host}/{offset}-dead.ts", False))
    _seed_catalog(data_dir, results)


def test_suggest_collapsed_hosts_flags_partial_collapse(project_env):
    _seed_collapse_catalog(
        project_env["data"],
        {
            # colapsa: pico 30 nos runs antigos, 2 ok nos dois runs recentes
            "collapse.example": {1: 30, 2: 30, 3: 2, 4: 2},
            # estável: nunca cai abaixo do floor
            "steady.example": {1: 30, 2: 30, 3: 30, 4: 30},
        },
    )
    suggestions = iptv_pipeline.suggest_collapsed_hosts(
        runs=2, floor=5, drop_pct=90.0, baseline_runs=10, min_peak=20
    )
    hosts = [s["host"] for s in suggestions]
    assert hosts == ["collapse.example"]
    assert suggestions[0]["peak"] == 30
    assert suggestions[0]["streams"] == 2


def test_apply_blocked_hosts_ttl_and_expire(project_env):
    from datetime import datetime, timedelta

    host = "collapse.example"
    applied = iptv_pipeline.apply_blocked_hosts(
        [{"host": host, "streams": 2, "peak": 30}], ttl_days=14
    )
    assert applied == 1
    blocked_file = iptv_pipeline.CONFIG_DIR / "blocked_hosts.txt"
    text = blocked_file.read_text(encoding="utf-8")
    expiry = (datetime.now() + timedelta(days=14)).date().isoformat()
    assert f"expira {expiry}" in text and "colapso 30->2" in text
    assert host in iptv_pipeline.load_blocked_hosts()

    # Entrada manual sem carimbo não é tocada pelo reaper.
    with blocked_file.open("a", encoding="utf-8") as fh:
        fh.write("manual.example\n")

    # Antes do vencimento: nada expira.
    before = (datetime.now() + timedelta(days=13)).date().isoformat()
    assert iptv_pipeline.expire_blocked_hosts(today=before) == []
    assert host in iptv_pipeline.load_blocked_hosts()

    # No dia do vencimento: host reabre, manual permanece.
    reopened = iptv_pipeline.expire_blocked_hosts(today=expiry)
    assert reopened == [host]
    remaining = iptv_pipeline.load_blocked_hosts()
    assert host not in remaining
    assert "manual.example" in remaining


# ─────────────────────────── F5: atribuição de degradação ──────────────────


def test_host_concentration_alerts_aggregates_multiple_drops(project_env):
    functional = project_env["current"] / "functional.m3u"
    lines = ["#EXTM3U"]
    lines += ["http://jmp2.uk/x.ts"] * 40
    lines += ["http://dnsul.top/y.ts"] * 7
    functional.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (project_env["data"] / "host_counts.json").write_text(
        json.dumps({"jmp2.uk": 1000, "dnsul.top": 600}), encoding="utf-8"
    )
    alerts = iptv_pipeline.host_concentration_alerts(min_streams=500, drop_pct=30.0)
    # AUD-47: o total vai ao Telegram com ponto de milhar.
    assert alerts[0].startswith("Degradação: -1.553 streams")
    assert "jmp2.uk (-960)" in alerts[0]
    assert "dnsul.top (-593)" in alerts[0]
    assert any(a.startswith("Host jmp2.uk") for a in alerts[1:])
    assert "Host jmp2.uk: streams funcionais caíram de 1.000 para 40 (-96%)." in alerts


def test_host_concentration_alerts_single_drop_has_no_aggregate(project_env):
    functional = project_env["current"] / "functional.m3u"
    functional.write_text("#EXTM3U\n" + "http://jmp2.uk/x.ts\n" * 40, encoding="utf-8")
    (project_env["data"] / "host_counts.json").write_text(
        json.dumps({"jmp2.uk": 1000}), encoding="utf-8"
    )
    alerts = iptv_pipeline.host_concentration_alerts(min_streams=500, drop_pct=30.0)
    assert len(alerts) == 1
    assert alerts[0].startswith("Host jmp2.uk")


# ─────────────────────────── F4: mirror / cache de fetch ────────────────────


def test_parse_source_line_reads_mirror():
    spec = iptv_pipeline.parse_source_line(
        "nome | http://a | grp | notas | fetch | http://mirror"
    )
    assert spec.mirror == "http://mirror"
    assert iptv_pipeline.parse_source_line("nome | http://a").mirror == ""


def test_recover_failed_fetch_uses_cached_snapshot(project_env):
    spec = iptv_pipeline.SourceSpec(name="src", url="http://dead", group="grp")
    older = project_env["raw"] / "2026-07-20" / iptv_pipeline.slugify("grp")
    older.mkdir(parents=True)
    (older / f"{iptv_pipeline.slugify('src')}.m3u").write_text(
        "#EXTM3U\nhttp://x.ts\n", encoding="utf-8"
    )
    target = (
        project_env["raw"]
        / "2026-07-24"
        / iptv_pipeline.slugify("grp")
        / f"{iptv_pipeline.slugify('src')}.m3u"
    )
    entry = iptv_pipeline._recover_failed_fetch(
        spec, target, today="2026-07-24", timeout=5
    )
    assert entry is not None
    assert entry["status"] == "recovered"
    assert entry["recovered_from"] == "2026-07-20"
    assert target.is_file()


def test_header_only_playlist_fails_the_fetch(project_env):
    """Fonte esvaziada (só ``#EXTM3U``) não pode contar como sucesso."""
    spec = iptv_pipeline.SourceSpec(name="src", url="http://vazia", group="grp")
    target = project_env["raw"] / "2026-12-15" / "grp" / "src.m3u"
    target.parent.mkdir(parents=True)
    target.write_text("#EXTM3U\n", encoding="utf-8")
    entry = iptv_pipeline._fetch_manifest_entry(spec, target, True, "http=200", 8)
    assert entry["status"] == "fail"
    assert entry["detail"] == "http=200 | rejeitado: playlist sem nenhuma entrada"
    assert entry["bytes"] == 0
    assert not target.exists()


def test_recover_skips_an_emptied_day_and_uses_the_last_good_one(project_env):
    """O raw esvaziado de ontem não serve de cache; o de anteontem serve."""
    spec = iptv_pipeline.SourceSpec(name="src", url="http://vazia", group="grp")
    rel = Path(iptv_pipeline.slugify("grp")) / f"{iptv_pipeline.slugify('src')}.m3u"
    good = project_env["raw"] / "2026-12-14" / rel
    good.parent.mkdir(parents=True)
    good.write_text("#EXTM3U\n#EXTINF:-1,Canal\nhttp://x.ts\n", encoding="utf-8")
    emptied = project_env["raw"] / "2026-12-15" / rel
    emptied.parent.mkdir(parents=True)
    emptied.write_text("#EXTM3U\n", encoding="utf-8")
    target = project_env["raw"] / "2026-12-16" / rel
    entry = iptv_pipeline._recover_failed_fetch(
        spec, target, today="2026-12-16", timeout=5
    )
    assert entry is not None
    assert entry["recovered_from"] == "2026-12-14"
    assert target.read_text(encoding="utf-8") == good.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("#EXTM3U\n", True),
        ("#EXTM3U\n\n#EXTINF:-1,Sem URL\n  \n", True),
        ("#EXTM3U\n#EXTINF:-1,Canal\nhttp://x.ts\n", False),
        ("http://x.ts\n", False),
        ("", False),
    ],
)
def test_playlist_without_entries(tmp_path, content, expected):
    path = tmp_path / "lista.m3u"
    path.write_text(content, encoding="utf-8")
    assert iptv_pipeline._playlist_without_entries(path) is expected


def test_large_playlist_is_never_treated_as_empty(tmp_path):
    path = tmp_path / "grande.m3u"
    path.write_text("#EXTM3U\n" + "#" * 64 + "\n", encoding="utf-8")
    assert iptv_pipeline._playlist_without_entries(path, sample_bytes=16) is False
    assert iptv_pipeline._playlist_without_entries(tmp_path / "ausente.m3u") is False


def test_recover_failed_fetch_rejects_cache_older_than_window(project_env):
    """D6: mirror fora da janela não pode reviver a fonte como se fosse do dia."""
    spec = iptv_pipeline.SourceSpec(name="src", url="http://dead", group="grp")
    stale = project_env["raw"] / "2026-07-01" / iptv_pipeline.slugify("grp")
    stale.mkdir(parents=True)
    (stale / f"{iptv_pipeline.slugify('src')}.m3u").write_text(
        "#EXTM3U\nhttp://x.ts\n", encoding="utf-8"
    )
    target = (
        project_env["raw"]
        / "2026-07-24"
        / iptv_pipeline.slugify("grp")
        / f"{iptv_pipeline.slugify('src')}.m3u"
    )
    assert (
        iptv_pipeline._recover_failed_fetch(spec, target, today="2026-07-24", timeout=5)
        is None
    )
    assert not target.exists()


def test_recover_failed_fetch_none_without_cache_or_mirror(project_env):
    spec = iptv_pipeline.SourceSpec(name="nope", url="http://dead", group="grp")
    target = project_env["raw"] / "2026-07-24" / "grp" / "nope.m3u"
    assert (
        iptv_pipeline._recover_failed_fetch(spec, target, today="2026-07-24", timeout=5)
        is None
    )


def _aud56_raw(env, day: str) -> Path:
    rel = Path(iptv_pipeline.slugify("grp")) / f"{iptv_pipeline.slugify('src')}.m3u"
    return env["raw"] / day / rel


def test_recovery_window_counts_from_the_real_download(project_env, monkeypatch):
    """AUD-56: fonte vazia todo dia sai do catálogo 8 dias depois do download real.

    Antes, cada cópia recuperada virava o "download de ontem" do dia seguinte e
    a janela de 7 dias nunca terminava.
    """
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_MIRROR_MAX_AGE_DAYS", 7)
    messages: list[str] = []
    monkeypatch.setattr(
        iptv_pipeline, "feedback", lambda msg, *a, **k: messages.append(msg)
    )
    spec = iptv_pipeline.SourceSpec(name="src", url="http://vazia", group="grp")
    real = _aud56_raw(project_env, "2026-12-14")
    real.parent.mkdir(parents=True)
    real.write_text("#EXTM3U\n#EXTINF:-1,Canal\nhttp://x.ts\n", encoding="utf-8")

    for day in range(15, 22):
        today = f"2026-12-{day}"
        target = _aud56_raw(project_env, today)
        entry = iptv_pipeline._recover_failed_fetch(spec, target, today, timeout=5)
        assert entry is not None, today
        assert entry["recovered_from"] == "2026-12-14"
        assert entry["detail"] == "cache reutilizado de 2026-12-14"
        # A cópia de uma cópia mantém o dia do download real.
        origin = iptv_pipeline._raw_origin_path(target)
        assert origin.read_text(encoding="utf-8") == "2026-12-14\n"

    target = _aud56_raw(project_env, "2026-12-22")
    assert (
        iptv_pipeline._recover_failed_fetch(spec, target, "2026-12-22", timeout=5)
        is None
    )
    assert not target.exists()
    assert messages == [
        "fetch: fonte src sem mirror válido — cache de 2026-12-14 excede 7 dias "
        "e foi descartado"
    ]


def test_real_download_after_recovery_restarts_the_window(project_env):
    """Fonte que volta a baixar conta a janela a partir do download novo."""
    spec = iptv_pipeline.SourceSpec(name="src", url="http://volta", group="grp")
    copy = _aud56_raw(project_env, "2026-12-15")
    copy.parent.mkdir(parents=True)
    copy.write_text("#EXTM3U\n#EXTINF:-1,Velho\nhttp://velho.ts\n", encoding="utf-8")
    iptv_pipeline._raw_origin_path(copy).write_text("2026-12-08\n", encoding="utf-8")
    fresh = _aud56_raw(project_env, "2026-12-16")
    fresh.parent.mkdir(parents=True)
    fresh.write_text("#EXTM3U\n#EXTINF:-1,Novo\nhttp://novo.ts\n", encoding="utf-8")

    target = _aud56_raw(project_env, "2026-12-17")
    entry = iptv_pipeline._recover_failed_fetch(spec, target, "2026-12-17", timeout=5)
    assert entry is not None
    assert entry["recovered_from"] == "2026-12-16"
    assert target.read_text(encoding="utf-8") == fresh.read_text(encoding="utf-8")


def test_newer_copy_beats_older_real_download_only_by_origin(project_env):
    """Entre uma cópia e um download real, vence o dado mais novo, não a pasta."""
    real = _aud56_raw(project_env, "2026-12-12")
    real.parent.mkdir(parents=True)
    real.write_text("#EXTM3U\nhttp://real.ts\n", encoding="utf-8")
    copy = _aud56_raw(project_env, "2026-12-13")
    copy.parent.mkdir(parents=True)
    copy.write_text("#EXTM3U\nhttp://copia.ts\n", encoding="utf-8")
    iptv_pipeline._raw_origin_path(copy).write_text("2026-12-10\n", encoding="utf-8")

    found = iptv_pipeline._newest_cached_raw("grp", "src", "2026-12-14")
    assert found == real


@pytest.mark.parametrize("recorded", ["lixo", "2026-13-40", "2026-12-20", ""])
def test_unusable_origin_falls_back_to_the_folder_day(project_env, recorded):
    raw = _aud56_raw(project_env, "2026-12-15")
    raw.parent.mkdir(parents=True)
    raw.write_text("#EXTM3U\nhttp://x.ts\n", encoding="utf-8")
    iptv_pipeline._raw_origin_path(raw).write_text(recorded, encoding="utf-8")
    assert iptv_pipeline._raw_origin_day(raw) == "2026-12-15"


def test_backoff_recovery_records_the_real_download_day(project_env):
    spec = iptv_pipeline.SourceSpec(name="src", url="http://adiada", group="grp")
    copy = _aud56_raw(project_env, "2026-12-15")
    copy.parent.mkdir(parents=True)
    copy.write_text("#EXTM3U\nhttp://x.ts\n", encoding="utf-8")
    iptv_pipeline._raw_origin_path(copy).write_text("2026-12-14\n", encoding="utf-8")

    target = _aud56_raw(project_env, "2026-12-16")
    entry = iptv_pipeline._recover_backoff_fetch(spec, target, "2026-12-16", 2)
    assert entry["recovered_from"] == "2026-12-14"
    assert entry["detail"] == "backoff: cache reutilizado de 2026-12-14"
    assert iptv_pipeline._raw_origin_day(target) == "2026-12-14"


def test_merge_input_ignores_the_origin_file(tmp_path):
    raw = tmp_path / "grp" / "src.m3u"
    raw.parent.mkdir(parents=True)
    raw.write_text("#EXTM3U\nhttp://x.ts\n", encoding="utf-8")
    iptv_pipeline._raw_origin_path(raw).write_text("2026-12-14\n", encoding="utf-8")
    assert list(iptv_pipeline.iter_playlist_files(tmp_path)) == [raw]


# ─────────────────────────── F6: confiabilidade por fonte ───────────────────


def _seed_reliability_catalog(data_dir, per_source, total=20, resting=0):
    """per_source: {name: {offset: ok_count}} → semeia `total` variantes por run,
    ligando cada variante à fonte (stream_origins) e à validação. As últimas
    ``resting`` variantes de cada run ficam descansando no cofre."""
    with CatalogStore(data_dir / "catalog.db") as catalog:
        runs: dict[int, PipelineRun] = {}
        with catalog.transaction():
            ordinal = 0
            for name, per_run in per_source.items():
                for offset, ok_count in per_run.items():
                    run = runs.setdefault(
                        offset,
                        PipelineRun(
                            f"run-{offset}",
                            f"2026-07-{10 + offset:02d}T00:00:00",
                            "cfg",
                        ),
                    )
                    catalog.upsert_run(
                        run, status="completed", finished_at=run.started_at
                    )
                    for i in range(total):
                        ok = i < ok_count
                        url = f"https://{name}.example/{offset}-{i}.ts"
                        entry = SimpleNamespace(
                            url=url,
                            source=name,
                            source_url=f"https://{name}.example/list.m3u",
                            source_group="g",
                            title=f"{name} {i}",
                        )
                        catalog.record_entry(run, entry, ordinal)
                        if i >= total - resting:
                            catalog.record_validation(
                                run,
                                entry,
                                False,
                                "[vault] rejeito ate 2026-08-01 falhas=3",
                                None,
                                False,
                                tested=False,
                            )
                        else:
                            catalog.record_validation(run, entry, ok, "d", None, False)
                        ordinal += 1


def test_suggest_quarantine_uses_fresh_evidence_not_cached_success(project_env):
    reports = project_env["reports"] / iptv_pipeline.today_str()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "ranking.csv").write_text(
        "source,total,tested,fresh_tested,fresh_valid,fresh_success_rate,valid,success_rate\n"
        "stale-source,1000,1000,100,0,0.0,900,90.0\n",
        encoding="utf-8",
    )
    (project_env["config"] / "sources.txt").write_text(
        "stale-source|https://stale.example/list.m3u|g\n", encoding="utf-8"
    )

    suggestions = iptv_pipeline.suggest_quarantine(min_total=20)

    assert [suggestion["source"] for suggestion in suggestions] == ["stale-source"]
    assert suggestions[0]["success_rate"] == 0.0


def test_suggest_quarantine_ignores_streams_skipped_without_test(project_env):
    reports = project_env["reports"] / iptv_pipeline.today_str()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "ranking.csv").write_text(
        "source,total,tested,not_tested,valid,invalid,success_rate,score\n"
        "normalized,1000,5,995,0,5,0.0,0\n",
        encoding="utf-8",
    )

    assert iptv_pipeline.suggest_quarantine(min_total=20) == []


def test_suggest_quarantine_flags_large_source_with_zero_tested(project_env):
    """Circuit breaker não pode tornar uma fonte gigante invisível para sempre."""
    reports = project_env["reports"] / iptv_pipeline.today_str()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "ranking.csv").write_text(
        "source,total,tested,not_tested,valid,invalid,success_rate,score\n"
        "ramys-italia,96677,0,96677,0,0,0.0,4.2\n",
        encoding="utf-8",
    )
    sources = project_env["config"] / "sources.txt"
    sources.write_text(
        "ramys-italia|https://example.test/italia.m3u|global|sem rendimento\n",
        encoding="utf-8",
    )

    suggestions = iptv_pipeline.suggest_quarantine(min_total=20)

    assert len(suggestions) == 1
    assert suggestions[0]["source"] == "ramys-italia"
    assert suggestions[0]["reason"] == "untested_volume"


def test_source_reliability_computes_series(project_env):
    _seed_reliability_catalog(
        project_env["data"],
        {
            # recente (offset alto) pior: sangrando ao longo dos runs
            "declining": {1: 18, 2: 16, 3: 10, 4: 4, 5: 2},
            "steady": {1: 18, 2: 18, 3: 18, 4: 18, 5: 18},
        },
    )
    series = iptv_pipeline.source_reliability(runs=5, min_total=20)
    by_name = {s["name"]: s for s in series}
    assert set(by_name) == {"declining", "steady"}
    dec = by_name["declining"]
    assert dec["runs_seen"] == 5
    assert dec["rates"][0] < dec["rates"][-1]  # rn1 (recente) pior que o antigo
    assert dec["trend_pp"] < 0
    steady = by_name["steady"]
    assert steady["volatility"] == 0.0
    assert abs(steady["trend_pp"]) < 1.0
    # ordenado por pior tendência primeiro
    assert series[0]["name"] == "declining"


def test_source_reliability_counts_vault_rests_as_failures(project_env):
    # 10 testadas (todas ok) + 10 descansando no cofre: 50%, não 100%.
    _seed_reliability_catalog(
        project_env["data"], {"fraca": {1: 10, 2: 10}}, resting=10
    )
    series = iptv_pipeline.source_reliability(runs=2, min_total=20)
    assert series[0]["rates"] == [50.0, 50.0]


def test_suggest_quarantine_trend_flags_declining_source(project_env):
    _seed_reliability_catalog(
        project_env["data"],
        {
            "declining": {1: 18, 2: 16, 3: 10, 4: 4, 5: 2},
            "steady": {1: 18, 2: 18, 3: 18, 4: 18, 5: 18},
        },
    )
    (project_env["config"] / "sources.txt").write_text(
        "declining|https://declining.example/list.m3u|g|n\n"
        "steady|https://steady.example/list.m3u|g|n\n",
        encoding="utf-8",
    )
    suggestions = iptv_pipeline.suggest_quarantine_trend(
        runs=5, min_runs=4, max_uptime_pct=40.0, decline_pp=15.0
    )
    names = [s["source"] for s in suggestions]
    assert names == ["declining"]
    assert suggestions[0]["reason"] == "declining"
    assert "line" in suggestions[0]  # pronto para apply_quarantine
    assert iptv_pipeline.apply_quarantine(suggestions) == 1
    remaining = (project_env["config"] / "sources.txt").read_text(encoding="utf-8")
    assert "# declining|" in remaining and "\nsteady|" in remaining


def test_non_stream_urls_never_reach_the_normalized_playlist():
    """D7: 24 URLs .png/.jpg chegavam ao functional; a melhor do QoS era um QR."""
    assert iptv_pipeline.is_non_stream_url("https://host.test/qr_paypal.png")
    assert iptv_pipeline.is_non_stream_url("https://host.test/a/logo.JPG?token=1")
    assert iptv_pipeline.is_non_stream_url("https://host.test/app.js")
    assert not iptv_pipeline.is_non_stream_url("https://host.test/live.m3u8")
    assert not iptv_pipeline.is_non_stream_url("https://host.test/stream.ts")
    # Nome de arquivo na query não decide o veredito do path.
    assert not iptv_pipeline.is_non_stream_url("https://host.test/live?ref=logo.png")


def test_host_down_detection_understands_ffmpeg_dns_and_network_errors() -> None:
    assert iptv_pipeline._is_host_down_failure(
        "tcp: Failed to resolve hostname origin.example"
    )
    assert iptv_pipeline._is_host_down_failure("Network is unreachable")
    assert iptv_pipeline._is_host_down_failure("Server disconnected")
    assert not iptv_pipeline._is_host_down_failure("Server returned 404 Not Found")


def _grace_result(url, ok, detail):
    return (iptv_pipeline.Entry("s", "u", "g", "", url, "T"), ok, detail)


def test_functional_hysteresis_holds_transient_failures_and_drops_definitive(
    project_env, monkeypatch
):
    """D4: o funcional oscilava ±10% por falha isolada; 404 continua saindo."""
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_FUNCTIONAL_GRACE_RUNS", 2)
    flaky = "https://flap.example/a.ts"
    dead = "https://gone.example/b.ts"

    # Run 1: ambos válidos e publicados.
    published, stats = iptv_pipeline._apply_functional_hysteresis(
        [_grace_result(flaky, True, "ok"), _grace_result(dead, True, "ok")]
    )
    assert {e.url for e in published} == {flaky, dead}
    assert stats["held"] == 0

    # Run 2: um cai por timeout (segurado), o outro por 404 (removido na hora).
    published, stats = iptv_pipeline._apply_functional_hysteresis(
        [_grace_result(flaky, False, "timeout"), _grace_result(dead, False, "http=404")]
    )
    assert [e.url for e in published] == [flaky]
    assert stats["held"] == 1

    # Run 3: segue segurado — ainda dentro da carência.
    published, stats = iptv_pipeline._apply_functional_hysteresis(
        [_grace_result(flaky, False, "[circuit-breaker] host=flap.example down")]
    )
    assert [e.url for e in published] == [flaky]
    assert stats["held"] == 1

    # Run 4: carência esgotada.
    published, stats = iptv_pipeline._apply_functional_hysteresis(
        [_grace_result(flaky, False, "timeout")]
    )
    assert published == []
    assert stats["expired"] == 1


def test_functional_hysteresis_gives_untested_streams_a_longer_grace(
    project_env, monkeypatch
):
    """Pulado sem teste não gasta a carência de falha real, mas tem teto.

    Em 2026-08-03 o circuit-breaker pulou 2193 streams e a carência de 2 runs
    derrubou a maioria deles do funcional sem que nenhum tivesse sido testado.
    """
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_FUNCTIONAL_GRACE_RUNS", 2)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_UNTESTED_GRACE_RUNS", 4)
    skipped = "https://open-circuit.example/a.ts"
    flaky = "https://flap.example/b.ts"
    detail = "[http] failure=skipped_host; host=open-circuit.example"

    iptv_pipeline._apply_functional_hysteresis(
        [_grace_result(skipped, True, "ok"), _grace_result(flaky, True, "ok")]
    )

    # O host fica fora de 3 runs seguidos: a carência curta expira o flaky, o
    # não testado continua publicado.
    for _ in range(3):
        published, stats = iptv_pipeline._apply_functional_hysteresis(
            [
                _grace_result(skipped, False, detail),
                _grace_result(flaky, False, "timeout"),
            ]
        )
    assert [e.url for e in published] == [skipped]
    assert stats["held_untested"] == 1
    assert stats["untested_grace_runs"] == 4

    # Quarto run sem teste ainda cabe; o quinto aposenta.
    published, _ = iptv_pipeline._apply_functional_hysteresis(
        [_grace_result(skipped, False, detail)]
    )
    assert [e.url for e in published] == [skipped]
    published, stats = iptv_pipeline._apply_functional_hysteresis(
        [_grace_result(skipped, False, detail)]
    )
    assert published == []
    assert stats["expired"] == 1


def test_functional_hysteresis_state_never_stores_raw_urls(project_env, monkeypatch):
    """O estado da carência é hash: URLs carregam token de acesso."""
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_FUNCTIONAL_GRACE_RUNS", 2)
    secret = "https://host.example/live.ts?token=super-secreto"
    iptv_pipeline._apply_functional_hysteresis([_grace_result(secret, True, "ok")])
    raw = iptv_pipeline.FUNCTIONAL_GRACE_PATH.read_text(encoding="utf-8")
    assert "super-secreto" not in raw
    assert "host.example" not in raw


def test_catalog_prune_drops_old_runs_and_keeps_the_reliability_series(project_env):
    """D2: stream_origins tinha 4,95 M linhas para 31 runs e nada as removia."""
    results = []
    for offset in range(1, 6):
        results.append((offset, f"https://host.example/{offset}.ts", True))
    _seed_catalog(project_env["data"], results)
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        with catalog.transaction():
            catalog.record_entry(
                PipelineRun("run-5", "2026-07-15T00:00:00", "cfg"),
                SimpleNamespace(
                    url="https://host.example/5.ts",
                    title="Canal",
                    attrs={},
                    source="fonte",
                    source_url="https://fonte.example/list.m3u",
                    source_group="grupo",
                    extra=[],
                ),
                1,
            )
        kept_payload_id = int(
            catalog.connection.execute(
                """SELECT o.payload_id FROM stream_origins o
                     JOIN pipeline_runs r ON r.run_id=o.run_id
                     ORDER BY r.started_at DESC LIMIT 1"""
            ).fetchone()[0]
        )
        catalog.connection.execute(
            """INSERT INTO origin_payloads(
                   payload_sha256,raw_title,raw_attrs_json,raw_extra_json,
                   raw_source_notes,source_group_raw
               ) VALUES('orphan-test','orphan','{}','[]','','')"""
        )
        orphan_payload_id = int(
            catalog.connection.execute("SELECT last_insert_rowid()").fetchone()[0]
        )

    dry = iptv_pipeline.catalog_prune(keep_runs=2, history_runs=3, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["total_runs"] == 5
    assert dry["pruned_runs"] == 3
    assert dry["before_bytes"] == dry["after_bytes"]

    applied = iptv_pipeline.catalog_prune(keep_runs=2, history_runs=3, dry_run=False)
    assert applied["dry_run"] is False
    assert applied["pruned_runs"] == 3

    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        runs = catalog.connection.execute(
            "SELECT COUNT(*) FROM pipeline_runs"
        ).fetchone()[0]
        validations = catalog.connection.execute(
            "SELECT COUNT(*) FROM validation_results"
        ).fetchone()[0]
        origins = catalog.connection.execute(
            "SELECT COUNT(DISTINCT run_id) FROM stream_origins"
        ).fetchone()[0]
        orphan_payloads = catalog.connection.execute(
            """SELECT COUNT(*) FROM origin_payloads p
                WHERE NOT EXISTS (
                  SELECT 1 FROM stream_origins o WHERE o.payload_id=p.payload_id
                )"""
        ).fetchone()[0]
        remaining_payload_ids = {
            int(row[0])
            for row in catalog.connection.execute(
                "SELECT payload_id FROM origin_payloads"
            )
        }
    # Fatos pesados usam a janela curta; séries históricas usam janela maior e
    # deixam de crescer indefinidamente.
    assert runs == 5
    assert validations == 3
    assert origins <= 2
    assert orphan_payloads == 0
    assert kept_payload_id in remaining_payload_ids
    assert orphan_payload_id not in remaining_payload_ids


def test_catalog_prune_windows_ignore_empty_maintenance_runs(project_env):
    path = project_env["data"] / "catalog.db"
    substantive = PipelineRun("substantive", "2026-08-12T01:00:00", "cfg")
    maintenance = PipelineRun("maintenance", "2026-08-12T02:00:00", "cfg")
    with CatalogStore(path) as catalog:
        with catalog.transaction():
            catalog.upsert_run(
                substantive, status="completed", finished_at=substantive.started_at
            )
            entry = SimpleNamespace(
                url="https://substantive.example/live.ts",
                source="substantive",
                source_url="https://substantive.example/list.m3u",
                source_group="test",
                source_notes="",
                title="substantive",
                attrs={},
                extra=[],
            )
            catalog.record_entry(substantive, entry, 1)
            catalog.record_validation(substantive, entry, True, "ok", None, False)
            catalog.upsert_run(
                maintenance, status="completed", finished_at=maintenance.started_at
            )

    result = iptv_pipeline.catalog_prune(keep_runs=1, history_runs=1, dry_run=False)

    assert result["substantive_runs"] == 1
    with CatalogStore(path) as catalog:
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM stream_origins WHERE run_id='substantive'"
            ).fetchone()[0]
            == 1
        )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM validation_results WHERE run_id='substantive'"
            ).fetchone()[0]
            == 1
        )


def test_catalog_prune_never_keeps_heavy_facts_from_failed_run(project_env):
    path = project_env["data"] / "catalog.db"
    completed = PipelineRun("completed", "2026-08-12T01:00:00", "cfg")
    failed = PipelineRun("failed", "2026-08-12T02:00:00", "cfg")
    with CatalogStore(path) as catalog:
        with catalog.transaction():
            for run, status in ((completed, "completed"), (failed, "failed")):
                catalog.upsert_run(run, status=status, finished_at=run.started_at)
                entry = SimpleNamespace(
                    url=f"https://{run.run_id}.example/live.ts",
                    source=run.run_id,
                    source_url=f"https://{run.run_id}.example/list.m3u",
                    source_group="test",
                    source_notes="",
                    title=run.run_id,
                    attrs={},
                    extra=[],
                )
                catalog.record_entry(run, entry, 1)
                catalog.record_validation(run, entry, True, "ok", None, False)

    result = iptv_pipeline.catalog_prune(keep_runs=10, history_runs=60, dry_run=False)

    assert result["incomplete_runs"] == 1
    with CatalogStore(path) as catalog:
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM stream_origins WHERE run_id='failed'"
            ).fetchone()[0]
            == 0
        )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM validation_results WHERE run_id='failed'"
            ).fetchone()[0]
            == 0
        )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM stream_origins WHERE run_id='completed'"
            ).fetchone()[0]
            == 1
        )


def test_quarantine_trend_marks_fully_dead_sources_apart(project_env, monkeypatch):
    """D9/D5: 0% em toda a janela não é tendência, é fonte morta."""
    series = [
        {
            "name": "fonte-morta",
            "runs_seen": 6,
            "uptime_pct": 0.0,
            "trend_pp": 0.0,
            "rates": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        },
        {
            "name": "fonte-sangrando",
            "runs_seen": 6,
            "uptime_pct": 30.0,
            "trend_pp": -20.0,
            "rates": [10.0, 20.0, 30.0, 40.0, 40.0, 40.0],
        },
    ]
    monkeypatch.setattr(iptv_pipeline, "source_reliability", lambda runs=10: series)
    (project_env["config"] / "sources.txt").write_text(
        "fonte-morta|http://a.example/x.m3u|g\n"
        "fonte-sangrando|http://b.example/x.m3u|g\n",
        encoding="utf-8",
    )

    by_source = {
        str(s["source"]): str(s["reason"])
        for s in iptv_pipeline.suggest_quarantine_trend()
    }
    assert by_source == {"fonte-morta": "dead", "fonte-sangrando": "low_uptime"}


def test_android_release_config_rejects_unusable_endpoints():
    """M2-RELEASE-CONFIG: uma semente inválida só apareceria no dispositivo."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_android_release_config",
        Path(__file__).resolve().parents[1] / "tools/check_android_release_config.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    check = module.check_catalog_url

    # Vazio é o modo standalone, configurável no app.
    assert check("") == ""
    assert check("https://hub.example:8000") == ""

    assert "esquema" in check("ftp://hub.example")
    assert "credencial" in check("https://user:senha@hub.example")
    assert "127.0.0.1" in check("http://127.0.0.1:8000")
    assert "não existe" in check("http://10.0.2.2:8000")
    assert "endereço base" in check("https://hub.example/?token=x")


def test_catalog_prune_keeps_resolutions_only_for_recent_and_published_runs(
    project_env,
):
    """channel_resolutions ocupava 9,2 GB na janela de 10 runs sem ser lida."""
    _seed_catalog(
        project_env["data"],
        [(offset, f"https://host.example/{offset}.ts", True) for offset in range(1, 6)],
    )
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        with catalog.transaction():
            catalog.connection.execute(
                """INSERT INTO channel_resolutions
                   SELECT run_id, variant_id, 'k', 's', 1.0, 't', 'BR', 'pt',
                          'live', 'g', 'hd', 'r'
                     FROM validation_results"""
            )
    iptv_pipeline.CURRENT_SNAPSHOT_POINTER.write_text(
        json.dumps({"run_id": "run-1"}), encoding="utf-8"
    )

    result = iptv_pipeline.catalog_prune(
        keep_runs=5, history_runs=5, resolution_runs=2, dry_run=False
    )

    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        runs = {
            str(row[0])
            for row in catalog.connection.execute(
                "SELECT DISTINCT run_id FROM channel_resolutions"
            )
        }
        validations = catalog.connection.execute(
            "SELECT COUNT(DISTINCT run_id) FROM validation_results"
        ).fetchone()[0]
    assert runs == {"run-5", "run-4", "run-1"}
    assert result["deleted"]["channel_resolutions"] == 2
    assert result["resolution_runs"] == 2
    assert validations == 5


def _mark_vod_runs(data_dir, *offsets: int) -> None:
    """Relatório de run VOD, como o job semanal grava em ``vod-reports``."""
    for offset in offsets:
        day = data_dir / "vod-reports" / f"2026-07-{10 + offset:02d}"
        day.mkdir(parents=True, exist_ok=True)
        (day / f"run-run-{offset}.json").write_text("{}", encoding="utf-8")


def test_catalog_prune_keeps_old_vod_validations_only_in_the_short_window(
    project_env,
):
    """Cinco runs VOD antigos tinham 6 dos 13 milhões de validações."""
    _seed_catalog(
        project_env["data"],
        [(offset, f"https://host.example/{offset}.ts", True) for offset in range(1, 6)],
    )
    _mark_vod_runs(project_env["data"], 1, 5)

    dry = iptv_pipeline.catalog_prune(keep_runs=2, history_runs=5, dry_run=True)
    applied = iptv_pipeline.catalog_prune(keep_runs=2, history_runs=5, dry_run=False)

    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        runs = {
            str(row[0])
            for row in catalog.connection.execute(
                "SELECT run_id FROM validation_results"
            )
        }
        variants = catalog.connection.execute(
            "SELECT COUNT(*) FROM stream_variants"
        ).fetchone()[0]
        # A poda desliga a conferência por linha; o resultado segue íntegro.
        broken = catalog.connection.execute("PRAGMA foreign_key_check").fetchall()
    assert broken == []
    # O VOD recente (run-5) fica; o antigo (run-1) sai com a variante dele.
    assert runs == {"run-2", "run-3", "run-4", "run-5"}
    assert variants == 4
    assert dry["deleted"].items() <= applied["deleted"].items()
    assert applied["deleted"]["validation_results"] == 1


def test_collapse_ignores_peak_from_vod_runs(project_env):
    """AUD-08: o pico do host num run VOD não vira colapso nos canais.

    Em 2026-12-09 um host com 18 canais estáveis foi bloqueado como
    "colapso 2652->18": os 2.652 eram títulos do run VOD.
    """
    _seed_collapse_catalog(
        project_env["data"],
        {"misto.example": {1: 30, 2: 30, 3: 2, 4: 2}},
    )
    kwargs = {"runs": 2, "floor": 5, "drop_pct": 90.0, "baseline_runs": 10}
    hosts = iptv_pipeline.suggest_collapsed_hosts(min_peak=20, **kwargs)
    assert [s["host"] for s in hosts] == ["misto.example"]

    # Os runs do pico eram VOD: os runs de canais têm 2 ok, estáveis.
    _mark_vod_runs(project_env["data"], 1, 2)
    assert iptv_pipeline.suggest_collapsed_hosts(min_peak=20, **kwargs) == []


def test_dead_host_ignores_vod_runs(project_env):
    results = []
    # Canais (runs 1 e 2): o host responde. VOD mais recente (3 e 4): 0 ok.
    for offset in (1, 2):
        results.append((offset, "https://so-vod.example/canal.ts", True))
    for offset in (3, 4):
        results += [(offset, f"https://so-vod.example/{i}.ts", False) for i in range(3)]
    _seed_catalog(project_env["data"], results)
    sugestoes = iptv_pipeline.suggest_blocked_hosts(runs=2, min_streams=1)
    assert [s["host"] for s in sugestoes] == ["so-vod.example"]

    _mark_vod_runs(project_env["data"], 3, 4)
    assert iptv_pipeline.suggest_blocked_hosts(runs=2, min_streams=1) == []


def test_auto_block_is_live_scope_and_vod_normalize_ignores_it(project_env):
    blocked_file = iptv_pipeline.CONFIG_DIR / "blocked_hosts.txt"
    blocked_file.write_text("manual.example  # bloqueio manual\n", encoding="utf-8")

    applied = iptv_pipeline.apply_blocked_hosts(
        [{"host": "auto.example", "streams": 2, "peak": 30}], ttl_days=14
    )

    assert applied == 1
    assert "escopo canais" in blocked_file.read_text(encoding="utf-8")
    assert iptv_pipeline.load_blocked_hosts() == {"manual.example", "auto.example"}
    assert iptv_pipeline.load_blocked_hosts(scope="vod") == {"manual.example"}

    current = project_env["current"]
    current.mkdir(parents=True, exist_ok=True)
    (current / iptv_pipeline.VOD_MERGED_NAME).write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 group-title="Filmes",Filme\n'
        "https://auto.example/movie/u/p/1.mp4\n"
        '#EXTINF:-1 group-title="Filmes",Outro\n'
        "https://manual.example/movie/u/p/2.mp4\n",
        encoding="utf-8",
    )
    report = iptv_pipeline.normalize_playlist(scope="vod")
    assert report["vod_entries"] == 1
    assert report["dropped_blocked_host"] == 1


def _catalog_entry(url: str) -> SimpleNamespace:
    return SimpleNamespace(
        url=url,
        source="fonte",
        source_url="https://fonte.example/list.m3u",
        source_group="test",
        source_notes="",
        title="canal",
        attrs={},
        extra=[],
    )


def test_catalog_prune_removes_streams_without_facts_in_the_window(project_env):
    """AUD-24: streams e variantes sem fato em run algum nunca saíam do banco."""
    path = project_env["data"] / "catalog.db"
    old = PipelineRun("old", "2026-12-01T00:00:00", "cfg")
    new = PipelineRun("new", "2026-12-10T00:00:00", "cfg")
    with CatalogStore(path) as catalog:
        with catalog.transaction():
            for run, urls in (
                (old, ["https://gone.example/a.ts", "https://both.example/b.ts"]),
                (new, ["https://both.example/b.ts", "https://new.example/c.ts"]),
            ):
                catalog.upsert_run(run, status="completed", finished_at=run.started_at)
                for ordinal, url in enumerate(urls, start=1):
                    entry = _catalog_entry(url)
                    catalog.record_entry(run, entry, ordinal)
                    catalog.record_validation(run, entry, True, "ok", None, False)

    def hosts() -> set[str]:
        with CatalogStore(path) as catalog:
            return {
                str(row[0])
                for row in catalog.connection.execute(
                    "SELECT s.host FROM stream_variants v JOIN streams s USING(stream_id)"
                )
            }

    dry = iptv_pipeline.catalog_prune(keep_runs=1, history_runs=1, dry_run=True)
    assert dry["deleted"]["stream_variants"] == 1
    assert dry["deleted"]["streams"] == 1
    assert hosts() == {"gone.example", "both.example", "new.example"}

    applied = iptv_pipeline.catalog_prune(keep_runs=1, history_runs=1, dry_run=False)
    assert applied["deleted"]["stream_variants"] == 1
    assert applied["deleted"]["streams"] == 1
    assert hosts() == {"both.example", "new.example"}
    with CatalogStore(path) as catalog:
        assert (
            catalog.connection.execute("SELECT COUNT(*) FROM streams").fetchone()[0]
            == 2
        )


def test_catalog_prune_keeps_variant_alive_only_in_validation_history(project_env):
    """Variante sem origem recente, mas na série de validação, continua."""
    path = project_env["data"] / "catalog.db"
    runs = [PipelineRun(f"r{i}", f"2026-12-0{i}T00:00:00", "cfg") for i in (1, 2)]
    with CatalogStore(path) as catalog:
        with catalog.transaction():
            for index, run in enumerate(runs):
                catalog.upsert_run(run, status="completed", finished_at=run.started_at)
                url = (
                    "https://old.example/a.ts"
                    if index == 0
                    else "https://new.example/b.ts"
                )
                entry = _catalog_entry(url)
                catalog.record_entry(run, entry, 1)
                catalog.record_validation(run, entry, True, "ok", None, False)

    applied = iptv_pipeline.catalog_prune(keep_runs=1, history_runs=2, dry_run=False)

    assert applied["deleted"]["stream_variants"] == 0
    assert applied["deleted"]["streams"] == 0
