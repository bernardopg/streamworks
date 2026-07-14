"""Testes do vigia de fontes do watchdog."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "ci" / "check_sources.py"
SPEC = importlib.util.spec_from_file_location("check_sources", MODULE_PATH)
assert SPEC and SPEC.loader
check_sources = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_sources)


def test_parse_sources_splits_active_and_quarantined() -> None:
    text = "\n".join(
        [
            "# name|url|group|notes",
            "# Regra: nomes únicos, URLs raw (não blob), sem duplicatas de URL.",
            "",
            "iptv-org-br|https://example.test/br.m3u|country/br/official|BRASIL",
            "# br-emin-debug|https://example.test/lista.m3u|country/br/community|quarentena",
            "# ─── seção ───",
        ]
    )
    active, quarantined = check_sources.parse_sources(text)
    assert active == {"iptv-org-br": "https://example.test/br.m3u"}
    assert quarantined == {"br-emin-debug": "https://example.test/lista.m3u"}


def test_active_status_flags_fetch_failure_and_zero_valid(tmp_path: Path) -> None:
    (tmp_path / "fetch.json").write_text(
        json.dumps(
            [
                {"name": "boa", "status": "ok", "detail": "http=200"},
                {"name": "quebrada", "status": "error", "detail": "http=404"},
                {"name": "vazia", "status": "ok", "detail": "http=200"},
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "ranking.csv").write_text(
        "source,total,valid,invalid,success_rate,score\n"
        "boa,100,50,50,50.0,60.0\n"
        "vazia,100,0,100,0.0,0.0\n",
        encoding="utf-8",
    )

    status = check_sources.active_status(tmp_path, {"boa", "quebrada", "vazia"})

    assert status["boa"][0] is True
    assert status["quebrada"] == (False, "http=404")
    assert status["vazia"] == (False, "0/100 streams válidos")


def test_main_prints_only_transitions(tmp_path: Path, monkeypatch, capsys) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sources.txt").write_text(
        "ativa|https://example.test/a.m3u|g|n\n"
        "# quarentena|https://example.test/q.m3u|g|n\n",
        encoding="utf-8",
    )
    report = root / "data" / "reports" / "2026-07-14"
    report.mkdir(parents=True)
    (report / "fetch.json").write_text(
        json.dumps([{"name": "ativa", "status": "ok", "detail": ""}]),
        encoding="utf-8",
    )
    (report / "ranking.csv").write_text(
        "source,total,valid,invalid,success_rate,score\nativa,10,5,5,50.0,60.0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(check_sources, "ROOT", root)
    monkeypatch.setattr(
        check_sources, "probe_quarantined", lambda _url: (False, "morta")
    )

    check_sources.main()
    assert capsys.readouterr().out == ""  # primeira execução: só baseline

    monkeypatch.setattr(
        check_sources, "probe_quarantined", lambda _url: (True, "host vivo")
    )
    check_sources.main()
    out = capsys.readouterr().out
    assert "quarentena" in out and "REVIVEU" in out

    check_sources.main()
    assert capsys.readouterr().out == ""  # sem nova transição, sem spam

    state = json.loads((root / "data" / "source_watch.json").read_text())
    assert state == {"ativa": True, "quarentena": True}
