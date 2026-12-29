"""Regressões para gestão de fontes: warn de allowlist, cap de fetch, revive e FAST.

Cobre os incrementos de 2026-07-03:
- warn ao descartar fonte por host fora de source_allowlist.txt;
- teto de bytes no download (truncamento via Range HTTP);
- teto de entradas por fonte no merge;
- suggest_revival / apply_revival (re-sonda quarentena e reativa viáveis);
- fetch_fast_pluto (gera M3U dos canais FAST via API, com HTTP mockado).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import iptv_pipeline  # noqa: E402


# --------------------------------------------------------------------------- #
# Passo 1 — warn ao descartar por allowlist
# --------------------------------------------------------------------------- #


def test_allowlist_discard_emits_warning(monkeypatch, capsys) -> None:
    spec = iptv_pipeline.SourceSpec(
        name="x", url="https://fora-da-lista.example/l.m3u", group="g"
    )
    monkeypatch.setattr(iptv_pipeline, "load_specs", lambda path: [spec])
    monkeypatch.setattr(iptv_pipeline, "load_discovered_specs", lambda: [])
    monkeypatch.setattr(
        iptv_pipeline, "load_allowlist", lambda: ["raw.githubusercontent.com"]
    )

    result = iptv_pipeline.load_all_fetch_specs()

    assert result == []
    err = capsys.readouterr().err
    assert "allowlist:" in err
    assert "fora-da-lista.example" in err


def test_allowlist_allows_listed_host(monkeypatch, capsys) -> None:
    spec = iptv_pipeline.SourceSpec(
        name="ok", url="https://raw.githubusercontent.com/x/l.m3u", group="g"
    )
    monkeypatch.setattr(iptv_pipeline, "load_specs", lambda path: [spec])
    monkeypatch.setattr(iptv_pipeline, "load_discovered_specs", lambda: [])
    monkeypatch.setattr(
        iptv_pipeline, "load_allowlist", lambda: ["raw.githubusercontent.com"]
    )

    result = iptv_pipeline.load_all_fetch_specs()

    assert len(result) == 1
    assert "allowlist:" not in capsys.readouterr().err


def test_allowlist_parent_domain_allows_subdomains_only() -> None:
    assert iptv_pipeline.host_allowed("iptv-org.github.io", ["github.io"])
    assert iptv_pipeline.host_allowed("github.io", ["github.io"])
    assert not iptv_pipeline.host_allowed("evilgithub.io", ["github.io"])


# --------------------------------------------------------------------------- #
# Passo 4 — cap de bytes no download (Range) e cap de entradas
# --------------------------------------------------------------------------- #


def test_download_file_applies_range_when_capped(monkeypatch, tmp_path) -> None:
    captured: dict[str, list[str]] = {}

    def fake_run(cmd, **_kwargs):
        captured["cmd"] = cmd
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"x" * 100)
        return SimpleNamespace(returncode=0, stdout="206\t100\ttext/plain", stderr="")

    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _n: "/usr/bin/curl")
    monkeypatch.setattr(iptv_pipeline.subprocess, "run", fake_run)

    ok, detail, size = iptv_pipeline.download_file(
        "https://big.example/dump.m3u", tmp_path / "o.m3u", timeout=30, max_bytes=100
    )

    assert ok and size == 100
    assert "-r" in captured["cmd"]
    assert captured["cmd"][captured["cmd"].index("-r") + 1] == "0-99"
    assert "--compressed" not in captured["cmd"]  # Range incompatível com --compressed
    assert "(truncado)" in detail


def test_download_file_no_range_when_uncapped(monkeypatch, tmp_path) -> None:
    captured: dict[str, list[str]] = {}

    def fake_run(cmd, **_kwargs):
        captured["cmd"] = cmd
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"data")
        return SimpleNamespace(returncode=0, stdout="200\t4\ttext/plain", stderr="")

    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _n: "/usr/bin/curl")
    monkeypatch.setattr(iptv_pipeline.subprocess, "run", fake_run)

    ok, detail, _size = iptv_pipeline.download_file(
        "https://x.example/l.m3u", tmp_path / "o.m3u", timeout=30, max_bytes=0
    )

    assert ok
    assert "-r" not in captured["cmd"]
    assert "--compressed" in captured["cmd"]
    assert "(truncado)" not in detail


def test_download_file_capped_but_smaller_response_is_complete(
    monkeypatch, tmp_path
) -> None:
    def fake_run(cmd, **_kwargs):
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"data")
        return SimpleNamespace(returncode=0, stdout="200\t4\ttext/plain", stderr="")

    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _n: "/usr/bin/curl")
    monkeypatch.setattr(iptv_pipeline.subprocess, "run", fake_run)

    ok, detail, size = iptv_pipeline.download_file(
        "https://x.example/l.m3u",
        tmp_path / "o.m3u",
        timeout=30,
        max_bytes=100,
    )

    assert ok and size == 4
    assert "(truncado)" not in detail


def test_merge_caps_entries_per_source(project_env, monkeypatch) -> None:
    from conftest import make_m3u

    monkeypatch.setattr(iptv_pipeline, "DEFAULT_SOURCE_MAX_ENTRIES", 2)
    raw = project_env["raw"] / iptv_pipeline.today_str()
    src_dir = raw / "big"
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "big.m3u").write_text(
        make_m3u(
            ("A", "Canal A", "https://h.example/a"),
            ("B", "Canal B", "https://h.example/b"),
            ("C", "Canal C", "https://h.example/c"),
            ("D", "Canal D", "https://h.example/d"),
        ),
        encoding="utf-8",
    )

    report = iptv_pipeline.merge_playlists(raw)

    # apenas 2 entradas mantidas apesar de 4 no arquivo
    assert report["entries"] == 2
    capped = [f for f in report["source_files"] if f.get("capped_at") == 2]
    assert capped, f"esperava fonte capada; source_files={report['source_files']}"


# --------------------------------------------------------------------------- #
# Passo 2 — revive (suggest / apply)
# --------------------------------------------------------------------------- #


def _fake_probe(url, sample_size=12, timeout=8, max_bytes=0, source_name="probe"):
    if "boa" in url:
        return {
            "entries": 100,
            "bytes": 5000,
            "truncated": False,
            "sample_total": 4,
            "sample_ok": 3,
            "success_pct": 75.0,
        }
    if "gigante" in url:
        return {
            "entries": 21000,
            "bytes": 5_000_000,
            "truncated": True,
            "sample_total": 4,
            "sample_ok": 4,
            "success_pct": 100.0,
        }
    return {
        "entries": 50,
        "bytes": 3000,
        "truncated": False,
        "sample_total": 4,
        "sample_ok": 0,
        "success_pct": 0.0,
    }


def test_suggest_revival_selects_only_viable(project_env) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    src.write_text(
        "\n".join(
            [
                "# boa|https://boa.example/l.m3u|g|BR (quarentena: 0% 2026-01-01)",
                "# gig|https://gigante.example/big.m3u8|g|dump (quarentena: grande)",
                "# ruim|https://ruim.example/x.m3u|g|(quarentena: 0%)",
                "# cabecalho puro sem pipe",
                "ativa|https://ativa.example/a.m3u|g|ativa",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with patch.object(iptv_pipeline, "probe_playlist_health", side_effect=_fake_probe):
        cands = iptv_pipeline.suggest_revival(min_success_pct=25.0, sample_size=4)

    assert [c["config_name"] for c in cands] == ["boa"]


def test_apply_revival_uncomments_and_rewrites_note(project_env) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    line = "# boa|https://x.example/l.m3u|g|BR (quarentena: 0% valido 2026-01-01)"
    src.write_text(line + "\nativa|https://y.example/a.m3u|g|ativa\n", encoding="utf-8")

    applied = iptv_pipeline.apply_revival(
        [{"line": line, "config_name": "boa", "sample_ok": 3, "sample_total": 4}],
        date="2026-07-03",
    )

    out = src.read_text(encoding="utf-8")
    assert applied == 1
    assert out.startswith("boa|https://x.example/l.m3u|g|BR")
    assert "(quarentena:" not in out.splitlines()[0]
    assert "(reativado 2026-07-03: amostra 3/4 ok)" in out


def test_apply_revival_noop_when_empty(project_env) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    src.write_text("ativa|https://y.example/a.m3u|g|ativa\n", encoding="utf-8")
    assert iptv_pipeline.apply_revival([], date="2026-07-03") == 0


# --------------------------------------------------------------------------- #
# AUD-43 — linha arquivada pelo operador (``# [motivo data] <linha>``)
# --------------------------------------------------------------------------- #

_ARCHIVED = "# [so-br 2026-12-10] arquivada|https://boa.example/arq.m3u|g|EX"
_QUARANTINED = "# comum|https://boa.example/q.m3u|g|EX (quarentena: 0% 2026-01-01)"


def test_revive_skips_operator_archive_and_revives_plain_quarantine(
    project_env,
) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    src.write_text(f"{_ARCHIVED}\n{_QUARANTINED}\n", encoding="utf-8")

    with patch.object(
        iptv_pipeline, "probe_playlist_health", side_effect=_fake_probe
    ) as probe:
        cands = iptv_pipeline.suggest_revival(min_success_pct=25.0, sample_size=4)
        applied = iptv_pipeline.apply_revival(cands, date="2026-12-11")

    # A linha arquivada nem é sondada; só a quarentena comum volta.
    assert [call.args[0] for call in probe.call_args_list] == [
        "https://boa.example/q.m3u"
    ]
    assert [c["config_name"] for c in cands] == ["comum"]
    assert applied == 1
    lines = src.read_text(encoding="utf-8").splitlines()
    assert lines[0] == _ARCHIVED
    assert lines[1] == (
        "comum|https://boa.example/q.m3u|g|EX (reativado 2026-12-11: amostra 3/4 ok)"
    )


def test_apply_revival_refuses_operator_archived_candidate(project_env, capsys) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    original = f"{_ARCHIVED}\nativa|https://y.example/a.m3u|g|ativa\n"
    src.write_text(original, encoding="utf-8")

    applied = iptv_pipeline.apply_revival(
        [
            {
                "line": _ARCHIVED,
                "config_name": "arquivada",
                "sample_ok": 4,
                "sample_total": 4,
            }
        ],
        date="2026-12-11",
    )

    assert applied == 0
    assert src.read_text(encoding="utf-8") == original
    assert "revive recusado: 'arquivada'" in capsys.readouterr().err


def test_unretire_operator_archive_writes_line_without_tag(project_env) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    src.write_text(f"{_ARCHIVED}\n{_QUARANTINED}\n", encoding="utf-8")

    result = iptv_pipeline.stream_vault_unretire("arquivada", date="2026-12-12")

    assert result["revived"] == 1
    lines = src.read_text(encoding="utf-8").splitlines()
    assert lines[0] == (
        "arquivada|https://boa.example/arq.m3u|g|EX (reativado 2026-12-12: manual)"
    )
    assert lines[1] == _QUARANTINED
    spec = iptv_pipeline.parse_source_line(lines[0])
    assert spec is not None and spec.name == "arquivada"


def test_active_line_with_archive_tag_is_not_loaded(
    project_env, monkeypatch, capsys
) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    src.write_text(
        "[so-br 2026-12-10] arquivada|https://boa.example/arq.m3u|g|EX\n"
        "ativa|https://boa.example/a.m3u|g|EX\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "load_discovered_specs", lambda: [])

    specs = iptv_pipeline.load_all_fetch_specs()

    assert [spec.name for spec in specs] == ["ativa"]
    err = capsys.readouterr().err
    assert "[warn] fonte ignorada em sources.txt: '[so-br 2026-12-10] arquivada'" in err


# --------------------------------------------------------------------------- #
# Passo 5 — fetch_fast_pluto (HTTP mockado)
# --------------------------------------------------------------------------- #

_BOOT = {
    "servers": {
        "stitcher": "https://stitcher.example",
        "channels": "https://channels.example",
    },
    "sessionToken": "tok123",
    "stitcherParams": "country=BR&sid=abc&serverSideAds=false&deviceType=web",
}

_CHANNELS = [
    {
        "name": "Canal Um",
        "slug": "canal-um",
        "number": 10,
        "stitched": {"path": "/stitch/hls/channel/1/master.m3u8"},
        "images": [{"type": "colorLogoPNG", "url": "https://logo.example/1.png"}],
    },
    {
        "name": "Sem Stitch",
        "slug": "sem",
        "number": 11,
        "stitched": {},
    },
]


def test_fetch_fast_pluto_builds_m3u(project_env, tmp_path) -> None:
    def fake_http_text(url, timeout=45, extra_headers=None, max_bytes=0):
        if "boot" in url:
            return json.dumps(_BOOT)
        if url.startswith(_BOOT["servers"]["stitcher"]):
            return "#EXTM3U\n#EXTINF:5,\nhttps://cdn.example/filme/0.ts\n"
        assert extra_headers and "Authorization" in extra_headers
        return json.dumps({"data": _CHANNELS})

    with patch.object(iptv_pipeline, "http_text", side_effect=fake_http_text):
        result = iptv_pipeline.fetch_fast_pluto(out_root=tmp_path)

    assert result["provider"] == "pluto"
    assert result["country"] == "BR"
    assert result["channels"] == 1  # o canal sem stitched.path é ignorado
    out = Path(result["output"]).read_text(encoding="utf-8")
    assert out.startswith("#EXTM3U")
    assert 'group-title="Pluto TV BR"' in out
    assert "https://stitcher.example/stitch/hls/channel/1/master.m3u8?" in out
    # serverSideAds removido dos params (stitcher rejeita duplicado)
    assert "serverSideAds" not in out.split("master.m3u8?", 1)[1].split("\n", 1)[0]


def test_fetch_fast_pluto_respects_limit(project_env, tmp_path) -> None:
    many = [dict(_CHANNELS[0], slug=f"c{i}", name=f"C{i}") for i in range(10)]

    def fake_http_text(url, timeout=45, extra_headers=None, max_bytes=0):
        return json.dumps(_BOOT) if "boot" in url else json.dumps(many)

    with patch.object(iptv_pipeline, "http_text", side_effect=fake_http_text):
        result = iptv_pipeline.fetch_fast_pluto(limit=3, out_root=tmp_path)

    assert result["channels"] == 3


def test_exhaustive_sources_are_reserved_for_the_full_validation(
    project_env, monkeypatch
) -> None:
    """Listas gigantes de rendimento nulo não podem pesar no ciclo diário.

    Em 2026-08-11 duas fontes respondiam por 321.244 das 370.654 entradas e
    produziram zero streams válidos, levando o daily de 0h59m para 4h22m. Elas
    seguem cobertas pela validação exaustiva, que declara o modo explicitamente.
    """
    (project_env["config"] / "sources.txt").write_text(
        "diaria|https://ok.example/list.m3u|country/br|Fonte diária\n"
        "gigante|https://vod.example/huge.m3u|country/br|VOD 224k|exhaustive\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "load_discovered_specs", lambda: [])

    monkeypatch.delenv("IPTV_FETCH_EXHAUSTIVE_SOURCES", raising=False)
    daily = [spec.name for spec in iptv_pipeline.load_all_fetch_specs()]

    monkeypatch.setenv("IPTV_FETCH_EXHAUSTIVE_SOURCES", "1")
    exhaustive = [spec.name for spec in iptv_pipeline.load_all_fetch_specs()]

    assert daily == ["diaria"], "o daily não pode pagar pelas listas exaustivas"
    assert exhaustive == ["diaria", "gigante"], "a exaustiva cobre todas as fontes"


def test_build_stats_uses_run_date_when_daily_crosses_midnight(
    project_env, monkeypatch
):
    report_dir = project_env["reports"] / "2026-08-25"
    report_dir.mkdir(parents=True)
    (report_dir / "validation.json").write_text(
        json.dumps({"valid": 12, "total_checked": 20}), encoding="utf-8"
    )
    monkeypatch.setattr(iptv_pipeline, "today_str", lambda: "2026-08-26")

    stats = iptv_pipeline.build_stats("2026-08-25")

    assert stats["today"] == "2026-08-25"
    assert stats["metrics"]["validated_entries"] == 12


def test_report_date_is_frozen_for_the_whole_run(project_env, monkeypatch):
    # A primeira leitura é a entrada do run; todas as seguintes simulam o
    # relógio já no "dia seguinte", venham elas de onde vier.
    clock = iter(["2026-08-25"] + ["2026-08-26"] * 10)
    monkeypatch.setattr(iptv_pipeline, "today_str", lambda: next(clock))

    with iptv_pipeline.pipeline_run():
        # Meia-noite local cruzou depois da entrada do run: fetch/merge/
        # validate/build_stats continuam datando com o dia de início.
        assert iptv_pipeline.report_date_str() == "2026-08-25"

    # Fora do run volta ao dia corrente (aqui, o "dia seguinte" do relógio).
    assert iptv_pipeline.report_date_str() == "2026-08-26"


def test_source_fresh_stability_ignores_cached_history(
    project_env, monkeypatch
) -> None:
    monkeypatch.setattr(iptv_pipeline, "today_str", lambda: "2026-08-25")
    reports = project_env["reports"]
    (reports / "2026-08-24").mkdir(parents=True)
    (reports / "2026-08-24" / "validation.json").write_text(
        json.dumps(
            {
                "source_ranking": [
                    {
                        "source": "boa",
                        "fresh_tested": 20,
                        "fresh_valid": 10,
                    },
                    # Formato legado: não há como inferir frescor, logo ignora.
                    {"source": "legada", "tested": 100, "valid": 100},
                ]
            }
        ),
        encoding="utf-8",
    )

    stability = iptv_pipeline.source_fresh_stability(
        [
            {"source": "boa", "fresh_tested": 20, "fresh_valid": 20},
            {"source": "legada", "fresh_tested": 20, "fresh_valid": 5},
        ],
        today="2026-08-25",
    )

    assert stability["boa"] == {
        "fresh_uptime_7d": 75.0,
        "fresh_days_7d": 2,
        "fresh_uptime_30d": 75.0,
        "fresh_days_30d": 2,
    }
    assert stability["legada"]["fresh_uptime_7d"] == 25.0
    assert stability["legada"]["fresh_days_7d"] == 1


def test_suggest_revival_skips_fresh_quarantine(project_env) -> None:
    src = iptv_pipeline.CONFIG_DIR / "sources.txt"
    src.write_text(
        "# nova|https://boa.example/l.m3u|g|BR (quarentena: 0% valido 2026-08-14)\n",
        encoding="utf-8",
    )
    with (
        patch.object(iptv_pipeline, "today_str", return_value="2026-08-14"),
        patch.object(
            iptv_pipeline, "probe_playlist_health", side_effect=_fake_probe
        ) as probe,
    ):
        assert iptv_pipeline.suggest_revival() == []

    probe.assert_not_called()
