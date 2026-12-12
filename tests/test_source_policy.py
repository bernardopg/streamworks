"""PIPE-06: política de custo por fonte em modo sombra, com catálogo sintético."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import iptv_ops
import iptv_source_policy as policy

RUN = "run-sintetico"


def _catalog(path: Path, origins: list[tuple[str, str, str, str]]) -> None:
    """``origins``: (fonte, url canônica, canal, status) — mesmo esquema do catálogo."""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE sources (source_id INTEGER PRIMARY KEY, name TEXT, url_ref TEXT);
        CREATE TABLE streams (stream_id INTEGER PRIMARY KEY, canonical_url TEXT, host TEXT);
        CREATE TABLE stream_variants (variant_id INTEGER PRIMARY KEY, stream_id INTEGER);
        CREATE TABLE stream_origins (run_id TEXT, variant_id INTEGER, source_id INTEGER);
        CREATE TABLE validation_results (run_id TEXT, variant_id INTEGER, status TEXT);
        CREATE TABLE channel_resolutions (run_id TEXT, variant_id INTEGER, channel_key TEXT);
        """
    )
    sources: dict[str, int] = {}
    variants: dict[str, int] = {}
    for name, url, channel, status in origins:
        source_id = sources.setdefault(name, len(sources) + 1)
        conn.execute(
            "INSERT OR IGNORE INTO sources VALUES (?, ?, ?)", (source_id, name, "ref")
        )
        if url not in variants:
            variant_id = variants[url] = len(variants) + 1
            host = url.split("/")[2]
            conn.execute(
                "INSERT INTO streams VALUES (?, ?, ?)", (variant_id, url, host)
            )
            conn.execute(
                "INSERT INTO stream_variants VALUES (?, ?)", (variant_id, variant_id)
            )
            conn.execute(
                "INSERT INTO validation_results VALUES (?, ?, ?)",
                (RUN, variant_id, status),
            )
            conn.execute(
                "INSERT INTO channel_resolutions VALUES (?, ?, ?)",
                (RUN, variant_id, channel),
            )
        conn.execute(
            "INSERT INTO stream_origins VALUES (?, ?, ?)",
            (RUN, variants[url], source_id),
        )
    conn.commit()
    conn.close()


RANKING = [
    # Cara, mas é a única com o canal "exclusivo": fica diária.
    {
        "source": "unica",
        "fresh_tested": 100,
        "fresh_valid": 10,
        "fresh_probe_seconds": 9000.0,
        "probe_cost_per_fresh_valid_seconds": 900.0,
        "stability_30d_pct": 90.0,
        "host_diversity": 1,
    },
    # Aprova menos de 10%: quarentena.
    {
        "source": "ruim",
        "fresh_tested": 50,
        "fresh_valid": 2,
        "fresh_probe_seconds": 400.0,
        "probe_cost_per_fresh_valid_seconds": 200.0,
        "stability_30d_pct": 70.0,
    },
    # Sem válido fresco com testes suficientes: quarentena.
    {
        "source": "muda",
        "fresh_tested": 30,
        "fresh_valid": 0,
        "fresh_probe_seconds": 90.0,
    },
    # Muito cara por válido: quarentena.
    {
        "source": "carissima",
        "fresh_tested": 40,
        "fresh_valid": 10,
        "fresh_probe_seconds": 2000.0,
    },
    # Cara: semanal.
    {
        "source": "cara",
        "fresh_tested": 40,
        "fresh_valid": 20,
        "fresh_probe_seconds": 1000.0,
    },
    # Instável: semanal.
    {
        "source": "instavel",
        "fresh_tested": 10,
        "fresh_valid": 9,
        "fresh_probe_seconds": 20.0,
        "stability_30d_pct": 20.0,
    },
    # Barata e estável: diária, primeira da ordem.
    {
        "source": "boa",
        "fresh_tested": 100,
        "fresh_valid": 90,
        "fresh_probe_seconds": 90.0,
        "stability_30d_pct": 95.0,
    },
    {"source": "", "fresh_tested": 1},
    {
        "source": "lixo",
        "fresh_tested": "x",
        "fresh_valid": None,
        "fresh_probe_seconds": "?",
    },
]


def _origins() -> list[tuple[str, str, str, str]]:
    return [
        ("unica", "https://a.test/1", "canal-exclusivo", "ok"),
        ("unica", "https://b.test/2", "canal-comum", "ok"),
        ("boa", "https://b.test/3", "canal-comum", "ok"),
        ("ruim", "https://b.test/4", "canal-comum", "ok"),
        ("cara", "https://c.test/5", "canal-comum", "ok"),
        ("instavel", "https://c.test/6", "canal-comum", "failed"),
        ("so-cache", "https://d.test/7", "canal-cache", "ok"),
        ("boa", "https://d.test/8", "canal-cache", "ok"),
    ]


def test_policy_decides_frequency_without_losing_channels(tmp_path: Path) -> None:
    db = tmp_path / "catalog.db"
    _catalog(db, _origins())
    with closing(sqlite3.connect(db)) as conn:
        valid = policy.load_run_valid(conn, RUN)
    assert ("unica", "canal-exclusivo", "a.test") in valid
    assert not any(source == "instavel" for source, _c, _h in valid)

    report = policy.build_policy(RANKING, valid, run_id=RUN, report_date="2026-12-10")
    rows = {row["source"]: row for row in report["sources"]}
    assert report["mode"] == "shadow" and report["applied"] is False
    assert {name: rows[name]["frequency"] for name in rows} == {
        "boa": "daily",
        "cara": "weekly",
        "carissima": "quarantine",
        "instavel": "weekly",
        "lixo": "daily",
        "muda": "quarantine",
        "ruim": "quarantine",
        "so-cache": "daily",
        "unica": "daily",
    }
    assert rows["unica"]["exclusive_channels"] == 1
    assert rows["unica"]["reason"] == "1 canais só existem nesta fonte"
    assert rows["ruim"]["reason"].startswith("4,0% válido em 50 testes")
    assert rows["muda"]["reason"] == "0,0% válido em 30 testes e nenhum canal exclusivo"
    assert rows["carissima"]["reason"] == "200 s por válido e nenhum canal exclusivo"
    assert rows["carissima"]["cost_per_valid_s"] == 200.0
    assert rows["instavel"]["reason"].startswith("estabilidade de 20%")
    assert (
        rows["lixo"]["fresh_tested"] == 0 and rows["lixo"]["cost_per_valid_s"] is None
    )
    # Ordem: do menor custo por válido ao maior; quarentena fora; sem custo no fim.
    assert rows["boa"]["order"] == 1 and rows["ruim"]["order"] is None
    assert rows["lixo"]["order"] > rows["unica"]["order"]
    # Antes/depois: semanal custa um sétimo, quarentena zero.
    assert rows["cara"]["after"] == {
        "tests_per_day": 5.7,
        "probe_seconds_per_day": 142.9,
    }
    assert rows["ruim"]["after"] == {"tests_per_day": 0.0, "probe_seconds_per_day": 0.0}
    assert report["frequencies"] == {"daily": 4, "weekly": 2, "quarantine": 3}
    assert report["before"]["tests"] == 370
    assert report["after"]["tests_per_day"] < report["before"]["tests"]
    assert report["coverage"] == {
        "channels_before": 3,
        "channels_after": 3,
        "preserved": True,
        "lost": [],
    }
    # Fonte cara por canal exclusivo vai para revisão humana, sem mudar.
    assert rows["unica"]["review"] is True
    assert report["review"] == [
        {
            "source": "unica",
            "probe_seconds": 9000.0,
            "exclusive_channels": 1,
            "probe_seconds_per_exclusive_channel": 9000.0,
        }
    ]
    # Hosts: antes e depois por dia (a quarentena de "ruim" tira b.test/4).
    assert report["hosts"]["b.test"] == {
        "valid_before": 3,
        "valid_after_per_day": 2.0,
        "sources": 3,
    }
    assert list(report["hosts"])[0] == "b.test"
    assert report["changes_since_previous"] == []

    text = policy.format_summary(report, limit=3)
    assert "modo sombra, nada aplicado" in text
    assert "canais: 3 -> 3 (preservados)" in text
    assert "revisar (1)" in text and "9.000 s para 1 canais exclusivos" in text


def test_policy_flags_coverage_loss_and_changes_since_previous() -> None:
    # Caso artificial: o canal só chega pela fonte em quarentena (canal
    # exclusivo protege; aqui ela não tem canal no run e o canal é de outra
    # que também cai). Garante que a conta da cobertura não mente.
    ranking = [
        {
            "source": "x",
            "fresh_tested": 50,
            "fresh_valid": 1,
            "fresh_probe_seconds": 10.0,
        }
    ]
    report = policy.build_policy(
        ranking,
        [("x", "canal", "")],
        previous={"sources": [{"source": "x", "frequency": "daily"}, "lixo"]},
    )
    row = report["sources"][0]
    # Com canal exclusivo a fonte é protegida; a cobertura fica preservada.
    assert row["frequency"] == "daily" and report["coverage"]["preserved"] is True
    assert report["hosts"] == {
        "(sem host)": {"valid_before": 1, "valid_after_per_day": 1.0, "sources": 1}
    }

    report = policy.build_policy(
        [{"source": "x", "fresh_tested": 50, "fresh_valid": 0}],
        [],
        previous={"sources": [{"source": "x", "frequency": "daily"}]},
    )
    assert report["changes_since_previous"] == [
        {"source": "x", "from": "daily", "to": "quarantine"}
    ]
    assert "PERDA" not in policy.format_summary(report)
    lost = dict(
        report, coverage={"channels_before": 1, "channels_after": 0, "preserved": False}
    )
    assert "(PERDA)" in policy.format_summary(lost)


def test_run_source_policy_writes_report_and_reads_previous_day(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    day = reports / "2026-12-10"
    day.mkdir(parents=True)
    (day / "validation.json").write_text(
        json.dumps({"run_id": RUN, "source_ranking": RANKING + ["lixo"]}),
        encoding="utf-8",
    )
    earlier = reports / "2026-12-09"
    earlier.mkdir()
    (earlier / "source_policy.json").write_text(
        json.dumps({"sources": [{"source": "cara", "frequency": "daily"}]}),
        encoding="utf-8",
    )
    (reports / "2026-12-11").mkdir()
    (reports / "2026-12-11" / "source_policy.json").write_text("{}", encoding="utf-8")
    db = tmp_path / "catalog.db"
    _catalog(db, _origins())

    report = policy.run_source_policy(
        reports_dir=reports, catalog_path=db, report_date="2026-12-10"
    )
    saved = json.loads((day / "source_policy.json").read_text(encoding="utf-8"))
    assert saved["run_id"] == RUN and saved["coverage"]["preserved"] is True
    assert report["changes_since_previous"] == [
        {"source": "cara", "from": "daily", "to": "weekly"}
    ]
    assert not list(day.glob("*.tmp"))

    # Dia anterior ilegível e catálogo ausente: segue sem eles.
    (earlier / "source_policy.json").write_text("{", encoding="utf-8")
    report = policy.run_source_policy(
        reports_dir=reports,
        catalog_path=tmp_path / "sem.db",
        report_date="2026-12-10",
        write=False,
    )
    assert (
        report["changes_since_previous"] == []
        and report["coverage"]["channels_before"] == 0
    )

    with pytest.raises(FileNotFoundError, match="validation.json"):
        policy.run_source_policy(
            reports_dir=reports, catalog_path=db, report_date="2026-01-01"
        )


def test_cli_source_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reports = tmp_path / "reports"
    (reports / "2026-12-10").mkdir(parents=True)
    (reports / "2026-12-10" / "validation.json").write_text(
        json.dumps({"run_id": RUN, "source_ranking": RANKING}), encoding="utf-8"
    )
    data = tmp_path / "data"
    data.mkdir()
    _catalog(data / "catalog.db", _origins())
    monkeypatch.setattr(iptv_ops, "REPORTS_DIR", reports)
    monkeypatch.setattr(iptv_ops, "DATA_DIR", data)
    args = argparse.Namespace(date="2026-12-10", no_write=True, summary=False, limit=5)
    result = iptv_ops._cmd_source_policy(args)
    assert isinstance(result, dict)
    assert "sources" not in result and "hosts" not in result
    assert result["coverage"]["preserved"] is True
    assert not (reports / "2026-12-10" / "source_policy.json").exists()
    args.summary = True
    assert "modo sombra" in iptv_ops._cmd_source_policy(args)
    parser = iptv_ops.build_parser()
    parsed = parser.parse_args(["source-policy", "--summary", "--no-write"])
    assert parsed.func is iptv_ops._cmd_source_policy and parsed.date is None
