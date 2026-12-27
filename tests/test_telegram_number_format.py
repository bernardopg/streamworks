"""AUD-47: números das mensagens do Telegram no formato pt-BR.

Até 2026-12 o canal misturava ``33647 de 230884``, ``73,475`` e ``98.24%``.
Cada gerador de mensagem passa pelo formatador único
(``src/iptv_number_format.py``); as linhas de log que os parsers leem não
mudam.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CI_TOOLS = REPO / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

import iptv_number_format as numbers  # noqa: E402
import iptv_source_policy as policy  # noqa: E402
import iptv_source_triage as triage  # noqa: E402


# ─────────────────────────── formatador ───────────────────────────


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (73475, "73.475"),
        (999, "999"),
        (0, "0"),
        (1234567, "1.234.567"),
        (-1234, "-1.234"),
        ("230884", "230.884"),
        (" 33647 ", "33.647"),
        ("1234.6", "1.235"),
        (1234.4, "1.234"),
        (None, "?"),
        ("?", "?"),
        ("", "?"),
        ("abc", "?"),
        ("1,234", "?"),
        (True, "?"),
        (float("nan"), "?"),
        ([1], "?"),
    ],
)
def test_fmt_int(value: object, expected: str) -> None:
    assert numbers.fmt_int(value) == expected


def test_fmt_int_custom_default() -> None:
    assert numbers.fmt_int(None, default="—") == "—"


@pytest.mark.parametrize(
    ("value", "kwargs", "expected"),
    [
        (98.24, {}, "98,2%"),
        ("98.24%", {}, "98,2%"),
        ("98.24", {}, "98,2%"),
        (100, {}, "100,0%"),
        (5.4, {"digits": 0}, "5%"),
        (2.5, {"signed": True}, "+2,5%"),
        (-59.0, {"signed": True}, "-59,0%"),
        (-0.04, {}, "0,0%"),
        (12345.67, {}, "12.345,7%"),
        (None, {}, "?"),
        ("?", {}, "?"),
        (None, {"default": "?%"}, "?%"),
        (float("inf"), {}, "?"),
    ],
)
def test_fmt_pct(value: object, kwargs: dict, expected: str) -> None:
    assert numbers.fmt_pct(value, **kwargs) == expected


@pytest.mark.parametrize(
    ("value", "kwargs", "expected"),
    [
        (22697.44, {}, "22.697,4"),
        (-3.14159, {"digits": 2}, "-3,14"),
        (0, {"signed": True}, "+0,0"),
        (None, {}, "?"),
    ],
)
def test_fmt_decimal(value: object, kwargs: dict, expected: str) -> None:
    assert numbers.fmt_decimal(value, **kwargs) == expected


@pytest.mark.parametrize(
    ("value", "kwargs", "expected"),
    [
        (87, {}, "87"),
        (87.46, {}, "87,5"),
        (1500, {}, "1.500"),
        ("12", {}, "12"),
        (5, {"signed": True}, "+5"),
        (0, {"signed": True}, "+0"),
        (-5, {"signed": True}, "-5"),
        (-3.1, {"signed": True}, "-3,1"),
        (None, {}, "?"),
    ],
)
def test_fmt_num(value: object, kwargs: dict, expected: str) -> None:
    assert numbers.fmt_num(value, **kwargs) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0s"),
        (45, "45s"),
        (59.6, "1m00s"),
        (2284, "38m04s"),
        ("3599", "59m59s"),
        (3600, "1h00m"),
        (4750, "1h19m"),
        (None, "?"),
        ("abc", "?"),
        (-5, "?"),
    ],
)
def test_fmt_duration(value: object, expected: str) -> None:
    """AUD-50: "2.284s" se lê como 2,3 s; a duração sai em minutos ou horas."""
    assert numbers.fmt_duration(value) == expected


def test_cli_formats_one_value_per_line(capsys) -> None:
    assert numbers.main(["int", "73475", "?", "-5000"]) == 0
    assert capsys.readouterr().out.splitlines() == ["73.475", "?", "-5.000"]
    assert numbers.main(["pct", "--digits", "2", "--signed", "1.234"]) == 0
    assert capsys.readouterr().out.splitlines() == ["+1,23%"]
    assert numbers.main(["num", "87.46", "1500"]) == 0
    assert capsys.readouterr().out.splitlines() == ["87,5", "1.500"]


def test_cli_rejects_unknown_kind(capsys) -> None:
    assert numbers.main([]) == 2
    assert numbers.main(["float", "1"]) == 2
    assert "uso:" in capsys.readouterr().err


def test_cli_runs_as_a_script() -> None:
    result = subprocess.run(
        [sys.executable, str(REPO / "src" / "iptv_number_format.py"), "int", "33647"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == "33.647\n"


# ─────────────────────────── geradores em shell ───────────────────────────


def _heredoc(script: Path, opener: str) -> str:
    """Corpo do heredoc Python que começa em ``opener`` dentro de ``script``."""
    text = script.read_text(encoding="utf-8")
    start = text.index(opener)
    start = text.index("\n", start) + 1
    return text[start : text.index("\nPY\n", start) + 1]


VOD_OPENER = 'VOD_SUMMARY="$({ "$PYTHON" - "$VOD_REPORT" "$NUMBER_FORMAT_DIR"'


def _vod_summary(tmp_path: Path, report: dict) -> str:
    path = tmp_path / "validation.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    code = _heredoc(CI_TOOLS / "run_vod_remote.sh", VOD_OPENER)
    return subprocess.run(
        [sys.executable, "-", str(path), str(REPO / "src")],
        input=code,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _vod_report(recordings: int) -> dict:
    return {
        "valid": 99000,
        "total_checked": 230884,
        "fresh_tested": 33647,
        "cache_hits": 197237,
        "cached_valid": 81000,
        "fresh_success_rate": 98.24,
        "tested_success_rate": 87.06,
        "database": {
            "movies": 73475,
            "series": 2269,
            "episodes": 124916,
            "recordings": recordings,
            "total": 99000,
            "schema_version": 4,
        },
    }


def test_vod_summary_uses_ptbr_numbers_and_hides_empty_programs(
    tmp_path: Path,
) -> None:
    summary = _vod_summary(tmp_path, _vod_report(recordings=0))

    assert "🎬 Filmes: 73.475" in summary
    assert "📺 Séries: 2.269" in summary
    assert "🧩 Episódios: 124.916" in summary
    assert "📦 Publicados: 99.000" in summary
    assert "🔎 Testadas agora: 33.647 de 230.884" in summary
    assert "💾 Cache: 197.237 resultados; 81.000 válidos" in summary
    assert "📊 Taxa em testes atuais: 98,2%" in summary
    assert "📈 Taxa incluindo cache: 87,1%" in summary
    # "🎙️ Programas: 0" saía em 9 de 10 envios.
    assert "Programas" not in summary
    assert "73,475" not in summary


def test_vod_summary_shows_programs_when_there_are_recordings(tmp_path: Path) -> None:
    summary = _vod_summary(tmp_path, _vod_report(recordings=1204))

    assert "🎙️ Programas: 1.204" in summary


def test_vod_held_publication_uses_ptbr_numbers(tmp_path: Path) -> None:
    report = _vod_report(recordings=0)
    report["publish_gate"] = {
        "held": True,
        "metric": "series",
        "current_series": 61200,
        "previous_series": 99000,
        "drop_pct": 38.2,
        "max_drop_pct": 25,
    }

    summary = _vod_summary(tmp_path, report)

    assert (
        "⚠️ Publicação retida: queda de 38,2% em séries "
        "(61.200 contra 99.000 no ar, limite 25%)." in summary
    )


def test_vod_held_without_title_counts_names_the_addresses(tmp_path: Path) -> None:
    report = _vod_report(recordings=0)
    report["publish_gate"] = {
        "held": True,
        "metric": "urls",
        "current_total": 61200,
        "previous_total": 99000,
        "drop_pct": 38.2,
        "max_drop_pct": 25,
    }

    summary = _vod_summary(tmp_path, report)

    assert "38,2% em endereços (61.200 contra 99.000 no ar" in summary


def test_vod_summary_warns_about_lost_copies_without_holding(tmp_path: Path) -> None:
    report = _vod_report(recordings=0)
    report["publish_gate"] = {
        "held": False,
        "reason": "ok",
        "url_drop_pct": 50.0,
        "warning": "Possível perda de redundância",
    }

    summary = _vod_summary(tmp_path, report)

    assert "⚠️ Menos cópias por título: 50,0% dos endereços saíram." in summary
    assert "Publicação retida" not in summary


def test_vod_confirmed_drop_uses_ptbr_numbers(tmp_path: Path) -> None:
    report = _vod_report(recordings=0)
    report["publish_gate"] = {"reason": "confirmed_drop", "drop_pct": 38.2}

    summary = _vod_summary(tmp_path, report)

    assert "Queda confirmada em dois runs (-38,2%): geração nova publicada." in summary


def test_full_validation_metrics_use_ptbr_numbers(tmp_path: Path) -> None:
    gate = tmp_path / "gate.json"
    gate.write_text(
        json.dumps(
            {
                "metrics": {
                    "sources_tested": 1622,
                    "streams_tested": 921095,
                    "streams_published": 49009,
                    "streams_valid": 47500,
                }
            }
        ),
        encoding="utf-8",
    )
    code = _heredoc(
        CI_TOOLS / "run_full_validation_remote.sh",
        '"${VENV}/bin/python" - "$GATE_REPORT" "$NUMBER_FORMAT_DIR"',
    )

    lines = subprocess.run(
        [sys.executable, "-", str(gate), str(REPO / "src")],
        input=code,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    # Ordem lida pelo runner: fontes, EPGs, testados, publicados, perfis,
    # logos, hashes, confirmados, mantidos.
    assert lines == ["1.622", "?", "921.095", "49.009", "?", "?", "?", "47.500", "?"]


def _make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_host_block_summary_uses_ptbr_numbers(tmp_path: Path) -> None:
    code = _heredoc(
        CI_TOOLS / "host_block_remote.sh",
        'SUMMARY="$(PYTHONPATH="${NUMBER_FORMAT_DIR}" "$PYTHON" - "$OUTPUT"',
    )
    payload = json.dumps({"hosts": [{"host": "big.test", "streams": 12345}]})

    result = subprocess.run(
        [sys.executable, "-", payload],
        input=code,
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
    )

    assert "Auto-block de colapso/mortos: 1 hosts — big.test (12.345)" in result.stdout


def test_watchdog_body_formats_the_functional_count(tmp_path: Path) -> None:
    watchdog = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")
    helpers = watchdog[
        watchdog.index('CRITICAL_ALERTS=""') : watchdog.index(
            "\n}\n", watchdog.index("fmt_int() {")
        )
        + 3
    ]
    notify_section = watchdog[watchdog.index("# ── Notificação ──") :]
    root = tmp_path / "root"
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / ".venv" / "bin" / "python").symlink_to(sys.executable)
    (root / "src").symlink_to(REPO / "src")
    notifier = tmp_path / "notify.sh"
    _make_executable(notifier, '#!/bin/sh\nprintf "%s\\n" "$@"\n')
    script = (
        'ROOT="$1"\nNOTIFY="$2"\nLOG_FILE="$1/none.log"\n'
        "COUNT=135324\nDISK_PCT=42\nFULL_MAX_AGE_DAYS=8\n"
        + helpers
        + 'add_warning "aviso sintético"\n'
        + notify_section
    )

    output = subprocess.run(
        [
            "bash",
            "-c",
            "set -euo pipefail\n" + script,
            "watchdog",
            str(root),
            str(notifier),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout

    assert "• Streams funcionais: 135.324" in output
    assert "135324" not in output.split("alertas acionáveis")[0]


def test_watchdog_falls_back_to_the_raw_number_without_python(tmp_path: Path) -> None:
    watchdog = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")
    start = watchdog.index("fmt_int() {")
    function = watchdog[start : watchdog.index("\n}\n", start) + 3]

    output = subprocess.run(
        ["bash", "-c", f'ROOT="$1"\n{function}fmt_int 12345\n', "w", str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert output == "12345\n"


# ─────────────────────────── geradores em Python ───────────────────────────


def _load_check_performance():
    spec = importlib.util.spec_from_file_location(
        "check_performance_aud47", CI_TOOLS / "check_performance.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_check_performance_uses_ptbr_numbers(tmp_path: Path, capsys) -> None:
    check_performance = _load_check_performance()
    check_performance.ROOT = tmp_path
    dashboard = tmp_path / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "latest.json").write_text(
        json.dumps(
            {
                "run_id": "run-aud47",
                "performance": {
                    "status": "critical",
                    "current": {"valid": 9327, "success_rate": 98.24},
                    "vs_baseline": {"valid_delta_pct": -3.14},
                    "alerts": [{"level": "critical", "message": "queda"}],
                },
            }
        ),
        encoding="utf-8",
    )

    check_performance.main()
    output = capsys.readouterr().out

    assert (
        "Saúde do catálogo CRÍTICA: 9.327 funcionais (-3,1% vs mediana), taxa 98,2%."
        in output
    )

    (dashboard / "latest.json").write_text(
        json.dumps(
            {
                "run_id": "run-aud47b",
                "performance": {"status": "healthy", "current": {"valid": 41000}},
            }
        ),
        encoding="utf-8",
    )
    check_performance.main()
    assert "voltou ao normal: 41.000 streams funcionais." in capsys.readouterr().out


@pytest.fixture
def bot(tmp_path: Path, monkeypatch):
    (tmp_path / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n", encoding="utf-8"
    )
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    monkeypatch.setenv("STREAMWORKS_PIPELINE_LOCK", str(tmp_path / "pipeline.lock"))
    monkeypatch.setenv("STREAMWORKS_VOD_LOCK", str(tmp_path / "vod.lock"))
    sys.modules.pop("telegram_bot", None)
    module = importlib.import_module("telegram_bot")
    yield module
    sys.modules.pop("telegram_bot", None)


def test_cinema_records_notification_uses_ptbr_numbers(bot) -> None:
    bot.VOD_ENRICH_STATE.parent.mkdir(parents=True, exist_ok=True)
    bot.VOD_ENRICH_STATE.write_text(
        json.dumps(
            {
                "status": "completed",
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "summary": {"found": 2269, "miss": 1500, "skipped": 24916, "errors": 3},
            }
        ),
        encoding="utf-8",
    )

    bot.maybe_notify_enrich()

    outbox = bot.ROOT / "data" / "telegram-outbox"
    text = json.loads(next(outbox.glob("*.json")).read_text())["text"]
    assert (
        "2.269 encontrados · 1.500 sem correspondência · 24.916 em cache · 3 erros"
        in text
    )
    assert "2,269" not in text


def test_enrich_notification_counts_the_whole_catalog(bot) -> None:
    """O que o run consultou não é o total de títulos sem ficha."""
    bot.VOD_ENRICH_STATE.parent.mkdir(parents=True, exist_ok=True)
    row = {"titles": 44672, "found": 38000, "missing": 2601, "aside": 4071}
    state = {
        "status": "completed",
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "summary": {"found": 12, "miss": 462},
        "catalog": {"movie": row, "series": {**row, "missing": 604, "aside": 0}},
    }
    bot.VOD_ENRICH_STATE.write_text(json.dumps(state), encoding="utf-8")

    bot.maybe_notify_enrich()

    outbox = bot.ROOT / "data" / "telegram-outbox"
    text = json.loads(next(outbox.glob("*.json")).read_text())["text"]
    assert "12 encontrados · 462 sem correspondência" in text
    movies = "Filmes: 38.000 com ficha · 2.601 sem ficha · 4.071 fora do TMDB"
    assert movies in text
    assert text.splitlines()[-1].endswith("Séries: 38.000 com ficha · 604 sem ficha")


def test_run_progress_uses_ptbr_numbers(bot, monkeypatch) -> None:
    log = bot.ROOT / "logs" / "pipeline-2026-12-11.log"
    # Linha de log no formato que o pipeline grava; o parse não muda.
    log.write_text(
        "início: 2026-12-11 00:00:02 -03\n"
        "[info] validate: 880573/921095 (95.6%) valid=490092 invalid=390481\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "_queued_job", lambda: {})
    monkeypatch.setattr(bot, "_latest_run_log", lambda: log)

    message, _ = bot._run_progress()

    assert "Etapa atual: validação — 880.573/921.095 (95,6%)" in message
    assert "Resultados: ✅ 490.092 válidos · ❌ 390.481 inválidos" in message
    assert "880,573" not in message


def test_bot_report_and_sources_use_ptbr_numbers(bot) -> None:
    bot.SOURCES_TXT.parent.mkdir(parents=True)
    bot.SOURCES_TXT.write_text("ativa|https://a.test/l.m3u|g|n\n", encoding="utf-8")
    bot.STATS_JSON.parent.mkdir(parents=True)
    bot.STATS_JSON.write_text(
        json.dumps(
            {
                "generated_at": "agora",
                "stats": {
                    "metrics": {
                        "validated_entries": 49009,
                        "normalized_entries": 230884,
                        "live_streams": 41000,
                        "live_channels": 9800,
                    },
                    "source_health": {
                        "discovered": 1622,
                        "fetch_ok": 1520,
                        "fetch_total": 1622,
                    },
                    "performance": {
                        "status": "healthy",
                        "quality_score": 87.46,
                        "current": {"success_rate": 52.514},
                        "vs_baseline": {"success_rate_delta_pp": 1.25},
                        "logos": {
                            "accessible": 8365,
                            "total": 16046,
                            "coverage_pct": 52.13,
                        },
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    sources = bot.cmd_sources()
    report = bot.cmd_report()

    assert "🔎 Descobertas: 1.622" in sources
    assert "📥 Fetch OK: 1.520/1.622" in sources
    assert "Score de qualidade: 87,5/100" in report
    assert "Válidas agora: 49.009" in report
    assert "Taxa: 52,5% (+1,2pp)" in report
    assert "Entradas normalizadas: 230.884" in report
    assert "Live: 41.000 streams / 9.800 canais" in report
    assert "Logos acessíveis: 8.365/16.046 (52,1%)" in report


def test_bot_report_keeps_placeholders_without_data(bot) -> None:
    bot.STATS_JSON.parent.mkdir(parents=True)
    bot.STATS_JSON.write_text(
        json.dumps({"stats": {"metrics": {"validated_entries": 3}}}), encoding="utf-8"
    )

    report = bot.cmd_report()

    assert "Taxa: ?% (—)" in report
    assert "Logos acessíveis: ?/? (?%)" in report


# ─────────────────────────── resumos de fontes ───────────────────────────


def test_source_triage_summary_uses_ptbr_numbers() -> None:
    _, reason = triage.decide(
        {"fresh_tested": 4443, "fresh_success_rate": 2.37, "unique_valid": 0}
    )
    assert reason == "2,4% válido em 4.443 testes e nenhum válido exclusivo"

    text = triage.format_summary(
        {
            "decisions": {"keep": 1200, "fix": 3},
            "projected_safe_quarantine": {"sources": 12, "tests_saved": 4418},
            "worst": [],
        }
    )
    assert "keep 1.200" in text
    assert "12 fontes, 4.418 testes/run poupados" in text


def test_source_triage_fix_reason_has_a_single_form() -> None:
    """O motivo "fix" sai sempre igual no relatório e no Telegram."""
    reasons = {
        triage.decide({"fetch": kind, "config": "active"})[1]
        for kind in sorted(triage.FETCH_FAILURE_KINDS)
    }
    assert {reason.split("; ", 1)[1] for reason in reasons} == {
        "corrigir a URL ou o espelho"
    }
    assert triage.FIX_FETCH_ACTION == "corrigir a URL ou o espelho"


def test_source_policy_summary_uses_ptbr_numbers() -> None:
    text = policy.format_summary(
        {
            "frequencies": {"daily": 1500},
            "before": {"probe_seconds": 22697.4, "tests": 4443},
            "after": {"probe_seconds_per_day": 22567.2, "tests_per_day": 4418.0},
            "coverage": {
                "channels_before": 52950,
                "channels_after": 52950,
                "preserved": True,
            },
        }
    )
    assert "daily 1.500" in text
    assert "probe por dia: 22.697 s -> 22.567 s; testes: 4.443 -> 4.418" in text
    assert "canais: 52.950 -> 52.950 (preservados)" in text
    _, reason = policy.decide(
        {"fresh_tested": 50, "fresh_success_rate": 40.0, "cost_per_valid_s": 12345.0}
    )
    assert reason == "12.345 s por válido e nenhum canal exclusivo"


def test_source_health_summary_uses_ptbr_numbers() -> None:
    script = (CI_TOOLS / "source_health_remote.sh").read_text(encoding="utf-8")
    # Os trechos que vão ao Telegram passam pelo formatador.
    assert "from iptv_number_format import fmt_int, fmt_num, fmt_pct" in script
    assert "({fmt_int(h.get('streams', 0))})" in script
    assert ":.0f}%" not in script and ":+.0f}pp" not in script


def test_evidence_guard_verdict_uses_ptbr_percent() -> None:
    import evidence_guard

    ok, message = evidence_guard.evaluate([("2026-12-10", 41.26)], 35.0)

    assert not ok
    assert "transitórios acima de 35% em 2026-12-10 (2026-12-10 41,3%)" in message


def test_check_sources_formats_tested_count() -> None:
    source = (CI_TOOLS / "check_sources.py").read_text(encoding="utf-8")
    assert 'f"0/{fmt_int(tested)} streams testados válidos"' in source


# ─────────────────────────── logs lidos por parsers ───────────────────────────


def test_parsed_log_lines_keep_their_format(bot) -> None:
    """Logs não mudam: run_state, o bot e publish_status fazem parse deles."""
    pipeline = (REPO / "src" / "iptv_pipeline.py").read_text(encoding="utf-8")
    assert (
        'f"validate: concluido total={len(results)} valid={validated_ok} "' in pipeline
    )
    assert 'f"validate: {checked_so_far}/{total_entries} ({pct}%) "' in pipeline
    assert 'f"validate: preflight HTTP lote {batch_index}/{batch_total} "' in pipeline

    import run_state

    results = run_state.RESULTS_RE.search(
        "validate: concluido total=921095 valid=490092 publicados=49009 "
        "invalid=431003 cache_hits=195737"
    )
    assert results is not None
    assert results.groups() == ("921095", "490092", "49009", "431003", "195737")

    progress = bot.VALIDATE_PROGRESS_RE.search(
        "validate: 880573/921095 (95.6%) valid=490092 invalid=390481 "
        "[ativos 13200/20863]"
    )
    assert progress is not None
    assert progress.groups() == (
        "880573",
        "921095",
        "95.6",
        "490092",
        "390481",
        "13200",
        "20863",
    )
    preflight = bot.PREFLIGHT_PROGRESS_RE.search(
        "validate: preflight HTTP lote 3/12 processado=40246/73181"
    )
    assert preflight is not None and preflight.groups() == ("3", "12", "40246", "73181")


def test_script_formats_integer(monkeypatch, capsys):
    import runpy

    monkeypatch.setattr(sys, "argv", [numbers.__file__, "int", "1234"])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(numbers.__file__, run_name="__main__")
    assert result.value.code == 0
    assert capsys.readouterr().out.strip() == "1.234"
