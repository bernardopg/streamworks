"""Backoff de mortos crônicos, blocklist de hosts, quarentena por volume,
concentração por host, modo herdado do ponteiro e estabilidade do catálogo."""

from __future__ import annotations

import csv
import contextlib
import json
import sqlite3
import time
from types import SimpleNamespace

import iptv_pipeline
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
    assert alerts[0].startswith("Degradação: -1553 streams")
    assert "jmp2.uk (-960)" in alerts[0]
    assert "dnsul.top (-593)" in alerts[0]
    assert any(a.startswith("Host jmp2.uk") for a in alerts[1:])


def test_host_concentration_alerts_single_drop_has_no_aggregate(project_env):
    functional = project_env["current"] / "functional.m3u"
    functional.write_text(
        "#EXTM3U\n" + "http://jmp2.uk/x.ts\n" * 40, encoding="utf-8"
    )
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
    older = project_env["raw"] / "2026-07-01" / iptv_pipeline.slugify("grp")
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
    assert entry["recovered_from"] == "2026-07-01"
    assert target.is_file()


def test_recover_failed_fetch_none_without_cache_or_mirror(project_env):
    spec = iptv_pipeline.SourceSpec(name="nope", url="http://dead", group="grp")
    target = project_env["raw"] / "2026-07-24" / "grp" / "nope.m3u"
    assert (
        iptv_pipeline._recover_failed_fetch(spec, target, today="2026-07-24", timeout=5)
        is None
    )


# ─────────────────────────── F6: confiabilidade por fonte ───────────────────


def _seed_reliability_catalog(data_dir, per_source, total=20):
    """per_source: {name: {offset: ok_count}} → semeia `total` variantes por run,
    ligando cada variante à fonte (stream_origins) e à validação."""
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
                        catalog.record_validation(run, entry, ok, "d", None, False)
                        ordinal += 1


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
