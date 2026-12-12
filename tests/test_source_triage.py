"""E3/R8: triagem sanitizada de fontes e quarentena por TTL de descobertas."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import iptv_ops
import iptv_pipeline
import iptv_source_triage as triage
import pytest

RUN = "run-1"


def _ranking_row(source: str, tested: int, valid: int, **extra) -> dict:
    return {
        "source": source,
        "total": tested + 5,
        "fresh_tested": tested,
        "fresh_valid": valid,
        "wasted_probe_seconds": float(tested - valid),
        "failure_classes": {"functional": valid, "dead_http": tested - valid},
        **extra,
    }


def test_fetch_failure_kind_covers_every_class() -> None:
    kind = triage.fetch_failure_kind
    assert kind({"status": "ok"}) == "ok"
    assert kind({"status": "recovered"}) == "mirror"
    assert kind({"status": "backoff"}) == "backoff"
    assert kind({"status": "fail", "backoff_skipped": True}) == "backoff"
    assert kind({"status": "fail", "detail": "mirror cache expirado"}) == (
        "mirror_expired"
    )
    assert kind({"status": "fail", "detail": "DNS: name or service"}) == "dns"
    assert kind({"status": "fail", "detail": "read timed out"}) == "timeout"
    assert kind({"status": "fail", "detail": "http_4xx: http=404"}) == "http_4xx"
    assert kind({"status": "fail", "detail": "http=503"}) == "http_5xx"
    assert kind({"status": "fail", "detail": "?"}) == "other"


def test_fetch_kinds_keeps_worst_observation() -> None:
    kinds = triage.fetch_kinds(
        [
            {"name": "a", "status": "fail", "detail": "http=404"},
            {"name": "a", "status": "ok"},
            {"name": "b", "status": "ok"},
            {"name": "", "status": "fail"},
        ]
    )
    assert kinds == {"a": "http_4xx", "b": "ok"}


def test_config_states_reads_active_and_commented_lines() -> None:
    states = triage.config_states(
        [
            "# name|url|group|notes",
            "ativa|https://x/a.m3u|g|n",
            "# parada|https://x/b.m3u|g|n (quarentena)",
            "#   |sem nome",
            "",
            "sem-pipe",
        ]
    )
    assert states == {"ativa": "active", "parada": "quarantined"}


def test_cross_source_unique_valid_counts_only_single_source_hits(request) -> None:
    conn = sqlite3.connect(":memory:")
    request.addfinalizer(conn.close)
    conn.executescript(
        """
        CREATE TABLE sources(source_id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE stream_origins(run_id TEXT, variant_id INT, source_id INT);
        CREATE TABLE validation_results(run_id TEXT, variant_id INT, status TEXT);
        INSERT INTO sources VALUES (1,'a'),(2,'a'),(3,'b');
        -- v1: só 'a' (em duas camadas); v2: 'a' e 'b'; v3: só 'b' mas falhou
        INSERT INTO stream_origins VALUES
          ('run-1',1,1),('run-1',1,2),('run-1',2,1),('run-1',2,3),('run-1',3,3),
          ('run-0',4,3);
        INSERT INTO validation_results VALUES
          ('run-1',1,'ok'),('run-1',2,'ok'),('run-1',3,'failed'),('run-0',4,'ok');
        """
    )
    assert triage.cross_source_unique_valid(conn, RUN) == {"a": 1}


@pytest.mark.parametrize(
    ("row", "decision", "fragment"),
    [
        (
            {"fetch": "http_5xx", "config": "active"},
            "fix",
            "corrigir a URL ou o espelho",
        ),
        ({"fetch": "dns", "config": "discovered"}, "quarantine", "D14"),
        (
            {"fresh_tested": 40, "fresh_success_rate": 2.0, "unique_valid": 0},
            "quarantine",
            "nenhum válido exclusivo",
        ),
        (
            {"fresh_tested": 40, "fresh_success_rate": 2.0, "unique_valid": 3},
            "review",
            "3 válidos só existem",
        ),
        (
            {
                "fresh_tested": 40,
                "fresh_success_rate": 60.0,
                "fresh_uptime_7d": 40.0,
                "fresh_uptime_30d": 70.0,
            },
            "review",
            "30,0pp",
        ),
        ({"fresh_tested": 5, "fresh_success_rate": 0.0}, "keep", "esperado"),
    ],
)
def test_decide_rules(row: dict, decision: str, fragment: str) -> None:
    got, reason = triage.decide(row)
    assert got == decision
    assert fragment in reason


def test_build_source_triage_ranks_pending_before_applied() -> None:
    ranking = [
        _ranking_row("boa", 100, 80),
        _ranking_row("morta-ativa", 50, 0),
        _ranking_row("morta-quarentena", 30, 0),
        _ranking_row("unica", 60, 3),
        _ranking_row("descoberta", 25, 0),
        _ranking_row("boa", 1, 1),  # duplicata ignorada
        {"source": ""},
    ]
    report = triage.build_source_triage(
        ranking,
        unique_valid={"unica": 3},
        fetch={"quebrada": "http_4xx", "boa": "ok", "descoberta-404": "dns"},
        config={
            "boa": "active",
            "morta-ativa": "active",
            "morta-quarentena": "quarantined",
            "unica": "active",
            "quebrada": "active",
        },
        run_id=RUN,
        report_date="2026-11-14",
        limit=10,
        discovered_quarantined={"descoberta"},
    )
    worst = [
        (row["source"], row["decision"], row["applied"]) for row in report["worst"]
    ]
    assert worst == [
        ("quebrada", "fix", False),
        ("morta-ativa", "quarantine", False),
        ("unica", "review", False),
        ("morta-quarentena", "quarantine", True),
        ("descoberta", "quarantine", True),
        ("descoberta-404", "quarantine", True),
    ]
    assert report["decisions"] == {"fix": 1, "quarantine": 4, "review": 1, "keep": 1}
    assert report["projected_safe_quarantine"] == {
        "sources": 1,
        "tests_saved": 50,
        "probe_seconds_saved": 50.0,
        "unique_valid_lost": 0,
    }
    morta = next(row for row in report["sources"] if row["source"] == "morta-ativa")
    assert morta["projected_quarantine"]["tests_saved"] == 50
    assert "functional" not in morta["failure_classes"]
    assert report["fetch_classes"] == {"dns": 1, "http_4xx": 1, "ok": 1}
    summary = triage.format_summary(report, limit=3)
    assert "fix 1, quarantine 4, review 1, keep 1" in summary
    assert "quebrada: fix" in summary
    report["worst"][0]["applied"] = True
    assert "(em vigor)" in triage.format_summary(report, limit=1)


def _write_day(reports: Path, day: str, ranking: list[dict], fetch: list[dict]) -> None:
    folder = reports / day
    folder.mkdir(parents=True)
    (folder / "validation.json").write_text(
        json.dumps({"run_id": RUN, "source_ranking": ranking}), encoding="utf-8"
    )
    (folder / "fetch.json").write_text(json.dumps(fetch), encoding="utf-8")


def _catalog(path: Path) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE sources(source_id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE stream_origins(run_id TEXT, variant_id INT, source_id INT);
            CREATE TABLE validation_results(run_id TEXT, variant_id INT, status TEXT);
            INSERT INTO sources VALUES (1,'disc-ruim'),(2,'ativa');
            INSERT INTO stream_origins VALUES ('run-1',1,2);
            INSERT INTO validation_results VALUES ('run-1',1,'ok');
            """
        )


def test_run_source_triage_applies_progressive_discovered_quarantine(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "reports"
    catalog = tmp_path / "catalog.db"
    sources = tmp_path / "sources.txt"
    quarantine = tmp_path / "discovered_quarantine.json"
    _catalog(catalog)
    sources.write_text("ativa|https://example.test/a.m3u|g|n\n", encoding="utf-8")
    _write_day(
        reports,
        "2026-11-14",
        [_ranking_row("ativa", 50, 40), _ranking_row("disc-ruim", 30, 0)],
        [{"name": "ativa", "status": "ok"}, {"name": "disc-ruim", "status": "ok"}],
    )
    # O arquivo de discovery usa o nome bruto; o ranking, o slug.
    urls = {"disc_ruim": "https://descoberta.test/lista.m3u?token=segredo"}

    report = triage.run_source_triage(
        reports_dir=reports,
        catalog_path=catalog,
        sources_path=sources,
        report_date="2026-11-14",
        discovered_urls=urls,
        quarantine_path=quarantine,
        apply_discovered=True,
    )

    assert [entry["source"] for entry in report["discovered_quarantine_applied"]] == [
        "disc-ruim"
    ]
    assert report["projected_safe_quarantine"]["sources"] == 0
    stored = json.loads(quarantine.read_text(encoding="utf-8"))
    key = triage.url_fingerprint(urls["disc_ruim"])
    assert stored["entries"][key]["until"] == "2026-11-28"
    assert stored["entries"][key]["strikes"] == 1
    written = (reports / "2026-11-14" / "source_triage.json").read_text()
    assert "segredo" not in written and "descoberta.test" not in written
    assert "segredo" not in quarantine.read_text(encoding="utf-8")
    assert triage.active_discovered_quarantine(quarantine, "2026-11-20") == {key}
    assert triage.active_discovered_quarantine(quarantine, "2026-11-28") == set()

    # Vigente: não renova nem conta strike.
    again = triage.run_source_triage(
        reports_dir=reports,
        catalog_path=catalog,
        sources_path=sources,
        report_date="2026-11-14",
        discovered_urls=urls,
        quarantine_path=quarantine,
        apply_discovered=True,
        write=False,
    )
    assert again["discovered_quarantine_applied"] == []
    disc = next(row for row in again["sources"] if row["source"] == "disc-ruim")
    assert disc["applied"] is True

    # Expirada e reincidente: prazo dobra.
    _write_day(
        reports,
        "2026-12-01",
        [_ranking_row("disc-ruim", 30, 0)],
        [],
    )
    triage.run_source_triage(
        reports_dir=reports,
        catalog_path=catalog,
        sources_path=sources,
        report_date="2026-12-01",
        discovered_urls=urls,
        quarantine_path=quarantine,
        apply_discovered=True,
    )
    entry = json.loads(quarantine.read_text(encoding="utf-8"))["entries"][key]
    assert (entry["strikes"], entry["until"]) == (2, "2026-12-29")


def test_apply_discovered_quarantine_caps_ttl_and_skips_unknown(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    key = triage.url_fingerprint("https://x.test/a")
    path.write_text(
        json.dumps({"entries": {key: {"until": "2026-01-01", "strikes": 9}, "x": 1}}),
        encoding="utf-8",
    )
    report = {
        "sources": [
            {"source": "a", "decision": "quarantine", "config": "discovered"},
            {"source": "sem-url", "decision": "quarantine", "config": "discovered"},
            {"source": "ativa", "decision": "quarantine", "config": "active"},
            {"source": "feita", "decision": "quarantine", "applied": True},
            {"source": "boa", "decision": "keep", "config": "discovered"},
        ]
    }
    created = triage.apply_discovered_quarantine(
        report, {"a": "https://x.test/a"}, path=path, today="2026-11-14"
    )
    assert created[0]["until"] == "2027-03-06"  # teto de 112 dias
    assert triage.load_discovered_quarantine(tmp_path / "ausente.json") == {}
    path.write_text("[]", encoding="utf-8")
    assert triage.load_discovered_quarantine(path) == {}


def test_run_source_triage_requires_validation(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        triage.run_source_triage(
            reports_dir=tmp_path,
            catalog_path=tmp_path / "nada.db",
            sources_path=tmp_path / "nada.txt",
            report_date="2026-11-14",
        )


def test_run_source_triage_without_catalog_or_quarantine(tmp_path: Path) -> None:
    _write_day(tmp_path, "2026-11-14", [_ranking_row("x", 30, 0), "lixo"], [])  # type: ignore[list-item]
    report = triage.run_source_triage(
        reports_dir=tmp_path,
        catalog_path=tmp_path / "nada.db",
        sources_path=tmp_path / "nada.txt",
        report_date="2026-11-14",
        write=False,
    )
    assert report["worst"][0]["config"] == "discovered"
    assert "discovered_quarantine_applied" not in report


def test_load_discovered_specs_skips_active_quarantine(
    project_env, monkeypatch, tmp_path: Path
) -> None:
    discovered = tmp_path / "discovered.txt"
    discovered.write_text(
        "disc-a|https://a.test/a.m3u|discovery|n\ndisc-b|https://b.test/b.m3u|discovery|n\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "latest_discovered_file", lambda: discovered)
    quarantine = tmp_path / "q.json"
    monkeypatch.setattr(iptv_pipeline, "DISCOVERED_QUARANTINE_PATH", quarantine)
    monkeypatch.setattr(iptv_pipeline, "today_str", lambda: "2026-11-14")

    assert [spec.name for spec in iptv_pipeline.load_discovered_specs()] == [
        "disc-a",
        "disc-b",
    ]
    quarantine.write_text(
        json.dumps(
            {
                "entries": {
                    triage.url_fingerprint("https://a.test/a.m3u"): {
                        "until": "2026-11-28"
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    assert [spec.name for spec in iptv_pipeline.load_discovered_specs()] == ["disc-b"]
    everything = iptv_pipeline.load_discovered_specs(include_quarantined=True)
    assert len(everything) == 2 and all(spec.discovered for spec in everything)
    monkeypatch.setattr(iptv_pipeline, "latest_discovered_file", lambda: None)
    assert iptv_pipeline.load_discovered_specs() == []


def test_source_triage_command(monkeypatch, tmp_path: Path) -> None:
    calls: dict = {}

    def fake_run(**kwargs):
        calls.update(kwargs)
        return {"schema": "x", "worst": [], "sources": [{"source": "a"}]}

    monkeypatch.setattr(iptv_ops, "run_source_triage", fake_run)
    monkeypatch.setattr(iptv_ops, "load_discovered_specs", lambda **_kw: [])
    args = argparse.Namespace(
        date="2026-11-14", limit=5, no_write=True, summary=False, apply=True
    )
    result = iptv_ops._cmd_source_triage(args)
    assert result == {"schema": "x", "worst": []}
    assert calls["apply_discovered"] is True and calls["write"] is False
    assert calls["report_date"] == "2026-11-14"

    args.summary = True
    text = iptv_ops._cmd_source_triage(args)
    assert isinstance(text, str) and text.startswith("🧭 Triagem de fontes")


def test_numeric_helpers_tolerate_garbage() -> None:
    assert triage._int("x") == 0 and triage._int(None) == 0
    assert triage._float("x") is None and triage._float(None) is None
    assert triage._float("1.5") == 1.5


def test_apply_discovered_quarantine_skips_entry_still_active(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    key = triage.url_fingerprint("https://x.test/a")
    path.write_text(
        json.dumps({"entries": {key: {"until": "2026-12-01", "strikes": 1}}}),
        encoding="utf-8",
    )
    report = {
        "sources": [{"source": "a", "decision": "quarantine", "config": "discovered"}]
    }
    assert (
        triage.apply_discovered_quarantine(
            report, {"a": "https://x.test/a"}, path=path, today="2026-11-14"
        )
        == []
    )
