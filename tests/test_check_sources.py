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
                {
                    "name": "recuperada",
                    "status": "recovered",
                    "detail": "cache reutilizado de 2026-07-13",
                },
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
        tmp_path, {"boa", "quebrada", "vazia", "recuperada"}
    )

    assert usable is True
    assert warnings == []
    assert status["boa"][0] is True
    assert status["quebrada"] == (False, "http=404")
    assert status["vazia"] == (False, "0/100 streams testados válidos")
    assert status["recuperada"] == (True, "cache reutilizado de 2026-07-13")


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
    assert capsys.readouterr().out == ""  # 1/3: ainda não é recuperação estável
    check_sources.main()
    assert capsys.readouterr().out == ""  # 2/3
    check_sources.main()
    out = capsys.readouterr().out  # 3/3 confirma a transição
    assert "quarentena" in out and "REVIVEU" in out

    check_sources.main()
    assert capsys.readouterr().out == ""  # sem nova transição, sem spam

    state = json.loads((root / "data" / "source_watch.json").read_text())
    assert state["version"] == 3
    assert state["monitor"] == {"issues": []}
    assert state["sources"]["ativa"]["ok"] is True
    assert state["sources"]["quarentena"]["ok"] is True


def test_archived_active_lines_flags_only_active_tagged_names() -> None:
    text = "\n".join(
        [
            "# [so-br 2026-12-10] arquivada|https://example.test/a.m3u|g|n",
            "[so-br 2026-12-10] solta|https://example.test/s.m3u|g|n",
            "ativa|https://example.test/b.m3u|g|[nota entre colchetes]",
            "",
        ]
    )
    assert check_sources.archived_active_lines(text) == [
        "linha 2 ([so-br 2026-12-10] solta)"
    ]


def test_main_ignores_operator_archived_line(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sources.txt").write_text(
        "# [so-br 2026-12-10] arquivada|https://example.test/arq.m3u|g|n\n"
        "# quarentena|https://example.test/q.m3u|g|n\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(check_sources, "ROOT", root)
    probed: list[str] = []

    def _probe(url: str) -> tuple[bool, str]:
        probed.append(url)
        # Baseline morta; as 3 sondas vivas seguintes confirmam o REVIVEU.
        return len(probed) > 1, "host vivo"

    monkeypatch.setattr(check_sources, "probe_quarantined", _probe)

    for _ in range(4):
        assert check_sources.main() == 0
    out = capsys.readouterr().out

    assert set(probed) == {"https://example.test/q.m3u"}
    assert "'quarentena' REVIVEU" in out
    assert "arquivada" not in out
    state = json.loads((root / "data" / "source_watch.json").read_text())
    assert set(state["sources"]) == {"quarentena"}


def test_main_fails_before_probing_when_active_line_has_archive_tag(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sources.txt").write_text(
        "[so-br 2026-12-10] solta|https://example.test/s.m3u|g|n\n"
        "# quarentena|https://example.test/q.m3u|g|n\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(check_sources, "ROOT", root)

    def _no_probe(_url: str) -> tuple[bool, str]:
        raise AssertionError("o vigia não pode sondar com sources.txt inválido")

    monkeypatch.setattr(check_sources, "probe_quarantined", _no_probe)

    assert check_sources.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "1 linha(s) ativa(s) com etiqueta de arquivamento" in captured.err
    assert "linha 1 ([so-br 2026-12-10] solta)" in captured.err
    assert not (root / "data" / "source_watch.json").exists()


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
    assert capsys.readouterr().out == ""  # primeira falha apenas arma a histerese
    check_sources.main()

    assert "Fonte 'ativa' QUEBROU (ausente do fetch.json)." in capsys.readouterr().out
    state = json.loads(state_file.read_text())
    assert state["sources"]["ativa"]["ok"] is False


def test_quarantined_candidate_loses_stability_without_claiming_it_broke(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sources.txt").write_text(
        "# q|https://example.test/q.m3u|g|n\n", encoding="utf-8"
    )
    report = root / "data" / "reports" / "2026-07-14"
    report.mkdir(parents=True)
    (report / "fetch.json").write_text("[]", encoding="utf-8")
    (report / "ranking.csv").write_text(
        "source,total,valid,invalid,success_rate,score\n", encoding="utf-8"
    )
    state = root / "data" / "source_watch.json"
    state.write_text(
        json.dumps({"sources": {"q": {"ok": True}}, "monitor": {"issues": []}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(check_sources, "ROOT", root)
    monkeypatch.setattr(
        check_sources, "probe_quarantined", lambda _url: (False, "DNS instável")
    )

    check_sources.main()
    assert capsys.readouterr().out == ""
    check_sources.main()
    out = capsys.readouterr().out
    assert "perdeu estabilidade" in out
    assert "QUEBROU" not in out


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
    discovery = tmp_path / "data" / "discovered" / "2026-07-14"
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


@pytest.mark.parametrize(
    ("fetch", "warning", "usable"),
    [
        ("not-json", "fetch.json ausente ou inválido", False),
        ('{"wrong": true}', "fetch.json tem formato inválido", False),
    ],
)
def test_active_status_rejects_invalid_fetch_report(
    tmp_path: Path, fetch: str, warning: str, usable: bool
) -> None:
    (tmp_path / "fetch.json").write_text(fetch, encoding="utf-8")
    status, warnings, actual_usable = check_sources.active_status(tmp_path, {"a"})
    assert status == {}
    assert warnings == [warning]
    assert actual_usable is usable


def test_active_status_tolerates_invalid_ranking_rows(tmp_path: Path) -> None:
    (tmp_path / "fetch.json").write_text(
        '[{"name":"a","status":"ok"}]', encoding="utf-8"
    )
    (tmp_path / "ranking.csv").write_text(
        "source,total,valid\na,not-a-number,0\n", encoding="utf-8"
    )
    status, warnings, usable = check_sources.active_status(tmp_path, {"a"})
    assert status["a"][0] is True
    assert warnings == ["ranking.csv ausente ou inválido; checagem de 0 válidos pulada"]
    assert usable is True


def test_active_status_skips_foreign_and_malformed_rows(tmp_path: Path) -> None:
    (tmp_path / "fetch.json").write_text(
        json.dumps(
            [
                None,
                {"name": 123, "status": "ok"},
                {"name": "foreign", "status": "ok"},
                {"name": "a", "status": "ok"},
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "ranking.csv").write_text(
        "source,total,valid\nforeign,10,0\na,5,0\n", encoding="utf-8"
    )
    status, warnings, usable = check_sources.active_status(tmp_path, {"a"})
    assert status == {"a": (True, "")}
    assert warnings == [] and usable is True


class _Response:
    def __init__(self, body: bytes = b"", status: int = 200):
        self.body = body
        self.status = status

    def read(self, _limit: int) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


def test_probe_quarantined_classifies_playlist_and_hosts(monkeypatch) -> None:
    monkeypatch.setattr(
        check_sources.urllib.request,
        "urlopen",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("offline")),
    )
    assert check_sources.probe_quarantined("https://x.test/list.m3u") == (
        False,
        "playlist inacessível",
    )

    monkeypatch.setattr(
        check_sources.urllib.request,
        "urlopen",
        lambda *_a, **_k: _Response(b"#EXTM3U\n# sem streams\n"),
    )
    assert check_sources.probe_quarantined("https://x.test/list.m3u") == (
        False,
        "playlist sem URLs de stream",
    )

    playlist = b"#EXTM3U\nhttps://one.test/live\nhttps://two.test/live\n"
    monkeypatch.setattr(
        check_sources.urllib.request, "urlopen", lambda *_a, **_k: _Response(playlist)
    )
    monkeypatch.setattr(check_sources, "_resolves", lambda _host: False)
    assert check_sources.probe_quarantined("https://x.test/list.m3u") == (
        False,
        "nenhum dos 2 hosts da amostra resolve DNS",
    )


def test_probe_quarantined_samples_live_host(monkeypatch) -> None:
    calls = 0

    def urlopen(_request, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return _Response(b"https://live.test/channel.m3u8\n")
        return _Response(status=206)

    monkeypatch.setattr(check_sources.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(check_sources, "_resolves", lambda _host: True)
    ok, detail = check_sources.probe_quarantined("https://x.test/list.m3u")
    assert ok is True
    assert detail == "1/1 hosts da amostra respondem"


def test_probe_quarantined_limits_hosts_and_handles_failed_samples(monkeypatch) -> None:
    urls = "\n".join(f"https://host-{index}.test/live" for index in range(20))
    calls = 0

    def urlopen(_request, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return _Response(urls.encode())
        raise OSError("offline")

    monkeypatch.setattr(check_sources.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(check_sources, "_resolves", lambda _host: True)
    ok, detail = check_sources.probe_quarantined("https://x.test/list.m3u")
    assert ok is False
    assert detail == "0/8 hosts da amostra respondem"
    assert calls == 1 + check_sources.MAX_SAMPLES


def _playlist_probe(monkeypatch, hosts: list[str], alive: set[str]) -> list[str]:
    """Playlist com ``hosts``; só os de ``alive`` respondem. Devolve os sondados."""
    body = "\n".join(f"https://{host}/live.m3u8" for host in hosts).encode()
    probed: list[str] = []

    def urlopen(request, **_kwargs):
        host = check_sources.urlsplit(request.full_url).hostname
        if host == "x.test":
            return _Response(body)
        probed.append(host)
        if host in alive:
            return _Response(status=206)
        raise OSError("offline")

    monkeypatch.setattr(check_sources.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(check_sources, "_resolves", lambda _host: True)
    monkeypatch.setattr(check_sources, "_today", lambda: "2026-12-12")
    return probed


def test_probe_does_not_judge_the_source_by_its_first_hosts(monkeypatch) -> None:
    """AUD-49: os três primeiros hosts mortos não condenam a fonte."""
    hosts = [f"host-{index}.test" for index in range(40)]
    alive = set(hosts[3:])
    probed = _playlist_probe(monkeypatch, hosts, alive)
    ok, detail = check_sources.probe_quarantined("https://x.test/list.m3u")
    assert ok is True
    assert len(probed) == check_sources.MAX_SAMPLES
    answered = len(set(probed) & alive)
    assert detail == f"{answered}/8 hosts da amostra respondem"
    assert set(probed) != set(hosts[: check_sources.MAX_SAMPLES])


def test_probe_needs_more_than_one_live_host_at_the_top(monkeypatch) -> None:
    """Um host vivo no topo da lista não basta para a fonte contar como viva."""
    hosts = [f"host-{index}.test" for index in range(40)]
    _playlist_probe(monkeypatch, hosts, {hosts[0]})
    ok, detail = check_sources.probe_quarantined("https://x.test/list.m3u")
    assert ok is False
    assert detail in {
        "0/8 hosts da amostra respondem",
        "1/8 hosts da amostra respondem",
    }


def test_probe_sample_is_stable_within_a_day_and_changes_after(monkeypatch) -> None:
    hosts = [f"host-{index}.test" for index in range(40)]
    first = _playlist_probe(monkeypatch, hosts, set())
    check_sources.probe_quarantined("https://x.test/list.m3u")
    again = _playlist_probe(monkeypatch, hosts, set())
    check_sources.probe_quarantined("https://x.test/list.m3u")
    assert first == again
    other_day = _playlist_probe(monkeypatch, hosts, set())
    monkeypatch.setattr(check_sources, "_today", lambda: "2026-12-13")
    check_sources.probe_quarantined("https://x.test/list.m3u")
    assert other_day != first


def test_probe_counts_only_hosts_that_resolve(monkeypatch) -> None:
    hosts = [f"host-{index}.test" for index in range(4)]
    probed = _playlist_probe(monkeypatch, hosts, set(hosts))
    monkeypatch.setattr(check_sources, "_resolves", lambda host: host != hosts[0])
    ok, detail = check_sources.probe_quarantined("https://x.test/list.m3u")
    assert (ok, detail) == (True, "3/4 hosts da amostra respondem")
    assert hosts[0] not in probed


def test_resolves_reports_dns_result(monkeypatch) -> None:
    monkeypatch.setattr(check_sources.socket, "getaddrinfo", lambda *_a: [(1,)])
    assert check_sources._resolves("ok.test") is True
    monkeypatch.setattr(
        check_sources.socket,
        "getaddrinfo",
        lambda *_a: (_ for _ in ()).throw(OSError("dns")),
    )
    assert check_sources._resolves("bad.test") is False


def test_probe_all_quarantined_contains_probe_exception(monkeypatch) -> None:
    def probe(url: str):
        if "bad" in url:
            raise RuntimeError("falha inesperada")
        return True, "ok"

    monkeypatch.setattr(check_sources, "probe_quarantined", probe)
    result = check_sources.probe_all_quarantined(
        {"good": "https://good.test", "bad": "https://bad.test"}
    )
    assert result["good"] == (True, "ok")
    assert result["bad"] == (False, "erro na sonda: falha inesperada")
    assert check_sources.probe_all_quarantined({}) == {}


def test_read_state_handles_invalid_current_and_legacy_formats(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    assert check_sources._read_state(state) == ({}, [])
    state.write_text("[]", encoding="utf-8")
    assert check_sources._read_state(state) == ({}, [])
    state.write_text('{"a":true,"ignored":"yes"}', encoding="utf-8")
    assert check_sources._read_state(state) == ({"a": {"ok": True}}, [])
    state.write_text(
        '{"sources":{"a":{"ok":true},"bad":1},"monitor":{"issues":["x",2]}}',
        encoding="utf-8",
    )
    assert check_sources._read_state(state) == ({"a": {"ok": True}}, ["x"])


def test_discovery_prefers_newest_across_current_and_legacy_paths(
    tmp_path: Path,
) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "sources.txt").write_text("", encoding="utf-8")
    legacy = tmp_path / "data" / "discovery" / "2026-07-13"
    current = tmp_path / "data" / "discovered" / "2026-07-14"
    legacy.mkdir(parents=True)
    current.mkdir(parents=True)
    legacy.joinpath("discovered_sources.txt").write_text(
        "old|https://old.test/list|g|n\n", encoding="utf-8"
    )
    current.joinpath("discovered_sources.txt").write_text(
        "new|https://new.test/list|g|n\n", encoding="utf-8"
    )
    active, _ = check_sources.active_and_quarantined_sources(tmp_path)
    assert active == {"new": "https://new.test/list"}


def test_advance_observation_requires_thresholds(monkeypatch) -> None:
    monkeypatch.setattr(check_sources, "ACTIVE_FAILURE_THRESHOLD", 2)
    state = {"ok": True}
    state, transitioned = check_sources._advance_observation(
        state, observed_ok=False, detail="down", kind="active"
    )
    assert transitioned is False and state["ok"] is True
    state, transitioned = check_sources._advance_observation(
        state, observed_ok=False, detail="down", kind="active"
    )
    assert transitioned is True and state["ok"] is False
    state, transitioned = check_sources._advance_observation(
        state, observed_ok=True, detail="up", kind="active"
    )
    assert transitioned is False and state["ok"] is False
    state, transitioned = check_sources._advance_observation(
        state, observed_ok=True, detail="up", kind="active"
    )
    assert transitioned is True and state["ok"] is True


def test_main_without_reports_then_reports_recovery(
    tmp_path, monkeypatch, capsys
) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config/sources.txt").write_text(
        "ativa|https://a.test/list|g|n\n", encoding="utf-8"
    )
    monkeypatch.setattr(check_sources, "ROOT", root)
    check_sources.main()
    assert "nenhum relatório" in capsys.readouterr().out

    report = root / "data/reports/2026-07-14"
    report.mkdir(parents=True)
    (report / "fetch.json").write_text(
        '[{"name":"ativa","status":"ok"}]', encoding="utf-8"
    )
    (report / "ranking.csv").write_text(
        "source,total,valid\nativa,10,10\n", encoding="utf-8"
    )
    check_sources.main()
    assert "relatórios íntegros" in capsys.readouterr().out


def test_main_prints_active_recovery(tmp_path, monkeypatch, capsys) -> None:
    root = tmp_path / "streamworks"
    (root / "config").mkdir(parents=True)
    (root / "config/sources.txt").write_text(
        "ativa|https://a.test/list|g|n\n", encoding="utf-8"
    )
    report = root / "data/reports/2026-07-14"
    report.mkdir(parents=True)
    (report / "fetch.json").write_text(
        '[{"name":"ativa","status":"ok"}]', encoding="utf-8"
    )
    (report / "ranking.csv").write_text(
        "source,total,valid\nativa,10,10\n", encoding="utf-8"
    )
    state = root / "data/source_watch.json"
    state.write_text(
        json.dumps(
            {
                "version": 3,
                "monitor": {"issues": []},
                "sources": {
                    "ativa": {"ok": False, "success_streak": 1, "failure_streak": 0}
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(check_sources, "ROOT", root)
    check_sources.main()
    assert "voltou ao normal" in capsys.readouterr().out
