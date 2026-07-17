"""Testes do vigia de fontes do watchdog."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "ci" / "check_sources.py"
SPEC = importlib.util.spec_from_file_location("check_sources", MODULE_PATH)
assert SPEC and SPEC.loader
check_sources = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_sources)


@pytest.fixture(autouse=True)
def _fixed_today(monkeypatch) -> None:
    monkeypatch.setattr(check_sources, "_today", lambda: "2026-07-14")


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

    status, warnings, usable = check_sources.active_status(
        tmp_path, {"boa", "quebrada", "vazia"}
    )

    assert usable is True
    assert warnings == []
    assert status["boa"][0] is True
    assert status["quebrada"] == (False, "http=404")
    assert status["vazia"] == (False, "0/100 streams válidos")


def test_detail_suffix_omits_empty_parentheses() -> None:
    assert check_sources._detail_suffix("") == ""
    assert check_sources._detail_suffix("  ") == ""
    assert check_sources._detail_suffix("http4xx") == " (http4xx)"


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
    assert state["version"] == 2
    assert state["monitor"] == {"issues": []}
    assert state["sources"]["ativa"]["ok"] is True
    assert state["sources"]["quarentena"]["ok"] is True


def test_main_preserves_active_state_when_fetch_report_is_missing(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sources.txt").write_text(
        "ativa|https://example.test/a.m3u|g|n\n", encoding="utf-8"
    )
    report = root / "data" / "reports" / "2026-07-14"
    report.mkdir(parents=True)
    state_file = root / "data" / "source_watch.json"
    state_file.write_text(json.dumps({"ativa": True}), encoding="utf-8")
    monkeypatch.setattr(check_sources, "ROOT", root)

    check_sources.main()
    assert "cobertura parcial" in capsys.readouterr().out
    state = json.loads(state_file.read_text())
    assert state["sources"]["ativa"]["ok"] is True

    check_sources.main()
    assert capsys.readouterr().out == ""  # alerta único enquanto o erro persistir


def test_main_marks_active_source_missing_from_fetch_as_broken(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sources.txt").write_text(
        "ativa|https://example.test/a.m3u|g|n\n", encoding="utf-8"
    )
    report = root / "data" / "reports" / "2026-07-14"
    report.mkdir(parents=True)
    (report / "fetch.json").write_text("[]", encoding="utf-8")
    (report / "ranking.csv").write_text(
        "source,total,valid,invalid,success_rate,score\n", encoding="utf-8"
    )
    state_file = root / "data" / "source_watch.json"
    state_file.write_text(json.dumps({"ativa": True}), encoding="utf-8")
    monkeypatch.setattr(check_sources, "ROOT", root)

    check_sources.main()

    assert "Fonte 'ativa' QUEBROU (ausente do fetch.json)." in capsys.readouterr().out
    state = json.loads(state_file.read_text())
    assert state["sources"]["ativa"]["ok"] is False


def test_main_preserves_active_state_when_report_is_stale(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sources.txt").write_text(
        "ativa|https://example.test/a.m3u|g|n\n", encoding="utf-8"
    )
    report = root / "data" / "reports" / "2026-07-13"
    report.mkdir(parents=True)
    (report / "fetch.json").write_text("[]", encoding="utf-8")
    state_file = root / "data" / "source_watch.json"
    state_file.write_text(json.dumps({"ativa": True}), encoding="utf-8")
    monkeypatch.setattr(check_sources, "ROOT", root)

    check_sources.main()

    assert "relatório mais recente é de 2026-07-13" in capsys.readouterr().out
    state = json.loads(state_file.read_text())
    assert state["sources"]["ativa"]["ok"] is True


def test_active_and_quarantined_sources_includes_latest_discovery(
    tmp_path: Path,
) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "sources.txt").write_text(
        "configurada|https://example.test/config.m3u|g|n\n", encoding="utf-8"
    )
    discovery = tmp_path / "data" / "discovery" / "2026-07-14"
    discovery.mkdir(parents=True)
    (discovery / "discovered_sources.txt").write_text(
        "descoberta|https://example.test/discovered.m3u|g|n\n", encoding="utf-8"
    )

    active, quarantined = check_sources.active_and_quarantined_sources(tmp_path)

    assert active == {
        "configurada": "https://example.test/config.m3u",
        "descoberta": "https://example.test/discovered.m3u",
    }
    assert quarantined == {}
