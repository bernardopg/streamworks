"""Regressões das métricas enviadas pelo orquestrador do droplet."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools" / "ci" / "run_pipeline_remote.sh"


def make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_pipeline_notification_uses_validation_stream_totals(tmp_path: Path) -> None:
    """ranking.csv conta fontes; ele nunca pode ser o denominador da taxa."""
    date = datetime.now(ZoneInfo("UTC")).date().isoformat()
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").symlink_to(sys.executable)
    make_executable(tmp_path / "streamworks", "#!/usr/bin/env python3\n")

    report_dir = tmp_path / "data/reports" / date
    report_dir.mkdir(parents=True)
    (report_dir / "validation.json").write_text(
        json.dumps(
            {
                "total_checked": 400,
                "valid": 200,
                "not_tested": 100,
                "tested_success_rate": 66.67,
            }
        ),
        encoding="utf-8",
    )
    (report_dir / "ranking.csv").write_text(
        "source,total,valid,invalid,success_rate,score\nsource-a,400,200,200,50,0\n",
        encoding="utf-8",
    )

    playlist = tmp_path / "playlists/current/functional.m3u"
    playlist.parent.mkdir(parents=True)
    playlist.write_text("#EXTM3U\n#EXTINF:-1,stale count\nhttps://example.test/a\n")

    notifier = tmp_path / "tools/ci/notify_telegram.sh"
    notifier.parent.mkdir(parents=True)
    make_executable(notifier, '#!/usr/bin/env bash\nprintf "%s\\n" "$*"\n')

    result = subprocess.run(
        ["bash", str(RUNNER)],
        cwd=tmp_path,
        env={
            **os.environ,
            "STREAMWORKS_ROOT": str(tmp_path),
            "STREAMWORKS_PIPELINE_TZ": "UTC",
            "STREAMWORKS_PIPELINE_LOCK": str(tmp_path / "pipeline.lock"),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert f"Data de referência: {date} (UTC)" in result.stdout
    assert "🔎 Testadas agora: 300 de 400 streams do pool" in result.stdout
    assert "⏭️ Não testadas: 100" in result.stdout
    assert "✅ Válidas em teste atual: 200 streams" in result.stdout
    assert "💾 Cache: 0 resultados; 0 válidos em cache" in result.stdout
    assert "📚 Publicadas após histerese: 1 streams" in result.stdout
    # A taxa exclui os não testados: 200/300, não 200/400. O delta em pp vem
    # do histórico da taxa com cache; por isso a linha fresca não o carrega.
    assert "📊 Taxa de sucesso em testes atuais: 66,7%" in result.stdout
    assert "📈 Taxa incluindo cache: 66,7%" in result.stdout
    assert "50,0%" not in result.stdout
    assert "20.000,0%" not in result.stdout


@pytest.mark.parametrize(
    ("titles", "expected"), [("", ["1000"]), ("50", ["50"]), ("0", [])]
)
def test_daily_rechecks_the_cinema_and_survives_its_failure(
    tmp_path: Path, titles: str, expected: list[str]
) -> None:
    """AUD-29: o reteste fecha o daily e a falha dele não reprova o run."""
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").symlink_to(sys.executable)
    make_executable(
        tmp_path / "streamworks",
        "import sys\n"
        "if 'vod-recheck' in sys.argv:\n"
        "    print(sys.argv[-1], file=open('recheck.txt', 'a'))\n"
        "    sys.exit(3)\n",
    )
    notifier = tmp_path / "tools/ci/notify_telegram.sh"
    notifier.parent.mkdir(parents=True)
    make_executable(notifier, "#!/usr/bin/env bash\n")
    env = {
        **os.environ,
        "STREAMWORKS_ROOT": str(tmp_path),
        "STREAMWORKS_PIPELINE_TZ": "UTC",
        "STREAMWORKS_PIPELINE_LOCK": str(tmp_path / "pipeline.lock"),
        "STREAMWORKS_VOD_RECHECK_TITLES": titles,
    }

    result = subprocess.run(
        ["bash", str(RUNNER)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    calls = tmp_path / "recheck.txt"
    assert (calls.read_text().split() if calls.exists() else []) == expected
    assert ("reteste do Cinema não concluído" in result.stdout) is bool(expected)


def _run_with_latest(
    tmp_path: Path,
    performance: dict,
    *,
    runner: Path = RUNNER,
    source_health: dict | None = None,
) -> str:
    """Roda o orquestrador com um latest.json sintético e devolve a notificação."""
    date = datetime.now(ZoneInfo("UTC")).date().isoformat()
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").symlink_to(sys.executable)
    make_executable(tmp_path / "streamworks", "#!/usr/bin/env python3\n")
    report_dir = tmp_path / "data/reports" / date
    report_dir.mkdir(parents=True)
    (report_dir / "validation.json").write_text(
        json.dumps({"total_checked": 400, "valid": 300}), encoding="utf-8"
    )
    dashboard = tmp_path / "data/dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "latest.json").write_text(
        json.dumps({"performance": performance, "source_health": source_health or {}}),
        encoding="utf-8",
    )
    notifier = tmp_path / "tools/ci/notify_telegram.sh"
    notifier.parent.mkdir(parents=True, exist_ok=True)
    make_executable(notifier, '#!/usr/bin/env bash\nprintf "%s\\n" "$*"\n')

    result = subprocess.run(
        ["bash", str(runner)],
        cwd=tmp_path,
        env={
            **os.environ,
            "STREAMWORKS_ROOT": str(tmp_path),
            "STREAMWORKS_PIPELINE_TZ": "UTC",
            "STREAMWORKS_PIPELINE_LOCK": str(tmp_path / "pipeline.lock"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_config_change_explains_the_new_baseline(tmp_path: Path) -> None:
    """AUD-44: fontes que mudaram de propósito não saem como degradação."""
    output = _run_with_latest(
        tmp_path,
        {
            "status": "warming_up",
            "baseline": {
                "runs": 7,
                "scope": "compatible_kind",
                "reason": "config_changed",
                "current_config_runs": 2,
            },
            "vs_baseline": {"valid_delta_pct": -59.0, "checked_delta_pct": -74.0},
            "vs_previous": {"valid_delta_pct": -59.8},
        },
    )

    assert "Pipeline publicado; baseline em aquecimento" in output
    assert (
        "🧭 Fontes mudaram: pool -74,0% vs mediana; baseline nova em formação "
        "(2/3 runs)." in output
    )
    assert "📉 Vs. anterior" not in output
    # AUD-50: a taxa também não é comparada com a mediana das fontes antigas.
    assert "vs mediana da coorte" not in output
    assert "📈 Taxa incluindo cache:" in output


def test_without_config_change_the_comparison_line_stays(tmp_path: Path) -> None:
    output = _run_with_latest(
        tmp_path,
        {
            "status": "critical",
            "baseline": {"runs": 7, "scope": "compatible_config"},
            "vs_baseline": {"valid_delta_pct": -59.0, "checked_delta_pct": -2.0},
            "vs_previous": {"valid_delta_pct": -59.8},
        },
    )

    assert "Pipeline publicado com degradação crítica" in output
    assert "📉 Vs. anterior da coorte: -59,8% | vs. mediana: -59,0%" in output
    assert "Fontes mudaram" not in output


def test_daily_notification_numbers_use_ptbr_format(tmp_path: Path) -> None:
    """AUD-47: milhar com ponto e decimal com vírgula; antes saía 33647 e 98.24%."""
    date = datetime.now(ZoneInfo("UTC")).date().isoformat()
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").symlink_to(sys.executable)
    make_executable(tmp_path / "streamworks", "#!/usr/bin/env python3\n")
    report_dir = tmp_path / "data/reports" / date
    report_dir.mkdir(parents=True)
    (report_dir / "validation.json").write_text(
        json.dumps(
            {
                "total_checked": 230884,
                "valid": 120450,
                "not_tested": 1500,
                "tested_success_rate": 52.514,
                "cache_hits": 195737,
                "cached_valid": 98000,
                "fresh_tested": 33647,
                "fresh_valid": 22450,
                "fresh_success_rate": 66.72,
                "cache_revalidation": {"tested": 1200, "selected": 2000},
            }
        ),
        encoding="utf-8",
    )
    (report_dir / "daily.json").write_text(
        json.dumps({"stage_durations_seconds": {"validate": 5234.4, "fetch": 30}}),
        encoding="utf-8",
    )
    dashboard = tmp_path / "data/dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "latest.json").write_text(
        json.dumps(
            {
                "performance": {
                    "status": "healthy",
                    "quality_score": 87.46,
                    "baseline": {"runs": 7},
                    "vs_baseline": {
                        "valid_delta_pct": 2.5,
                        "success_rate_delta_pp": -1.25,
                    },
                    "vs_previous": {"valid_delta_pct": -0.84},
                    "logos": {"coverage_pct": 45.27},
                },
                "source_health": {
                    "fetch_ok": 1520,
                    "fetch_total": 1622,
                    "fetch_failed": 90,
                    "fetch_recovered": 12,
                    "fetch_backoff_skipped": 0,
                },
            }
        ),
        encoding="utf-8",
    )
    playlist = tmp_path / "playlists/current/functional.m3u"
    playlist.parent.mkdir(parents=True)
    playlist.write_text(
        "#EXTM3U\n" + "#EXTINF:-1,x\nhttps://example.test/x\n" * 1234,
        encoding="utf-8",
    )
    notifier = tmp_path / "tools/ci/notify_telegram.sh"
    notifier.parent.mkdir(parents=True)
    make_executable(notifier, '#!/usr/bin/env bash\nprintf "%s\\n" "$*"\n')

    result = subprocess.run(
        ["bash", str(RUNNER)],
        cwd=tmp_path,
        env={
            **os.environ,
            "STREAMWORKS_ROOT": str(tmp_path),
            "STREAMWORKS_PIPELINE_TZ": "UTC",
            "STREAMWORKS_PIPELINE_LOCK": str(tmp_path / "pipeline.lock"),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "🔎 Testadas agora: 33.647 de 230.884 streams do pool" in out
    assert "⏭️ Não testadas: 1.500" in out
    assert "✅ Válidas em teste atual: 22.450 streams" in out
    assert (
        "💾 Cache: 195.737 resultados; 98.000 válidos em cache "
        "(120.450 válidas no total)" in out
    )
    assert "🧪 Amostra do cache revalidada: 1.200/2.000" in out
    assert "📚 Publicadas após histerese: 1.234 streams" in out
    assert "📊 Taxa de sucesso em testes atuais: 66,7%" in out
    assert "📈 Taxa incluindo cache: 52,5% (-1,2pp vs mediana da coorte)" in out
    assert "📉 Vs. anterior da coorte: -0,8% | vs. mediana: +2,5%" in out
    assert "🎯 Score de qualidade: 87,5/100" in out
    assert "📡 Fontes avaliadas: 1.520/1.622; 12 recuperadas" in out
    assert "🖼️ Logos acessíveis: 45,3%" in out
    assert "🐢 Etapa mais lenta: validate (1h27m)" in out
    # O rodapé do log (lido pelo watchdog) não muda de formato.
    log = (tmp_path / "logs" / f"pipeline-{date}.log").read_text(encoding="utf-8")
    assert "| status: ok |" in log


def test_config_change_line_uses_the_min_runs_from_the_baseline(
    tmp_path: Path,
) -> None:
    """O "/3" vinha fixo no shell; o mínimo é o que o pipeline gravou."""
    output = _run_with_latest(
        tmp_path,
        {
            "status": "warming_up",
            "baseline": {
                "reason": "config_changed",
                "current_config_runs": 2,
                "config_min_runs": 4,
            },
            "vs_baseline": {"checked_delta_pct": -74.0},
        },
    )

    assert "baseline nova em formação (2/4 runs)." in output
    assert "/3 runs" not in output


def test_config_change_line_omits_missing_numbers(tmp_path: Path) -> None:
    """Sem a variação do pool nem a contagem, nada de "pool ?%" ou "(?/3 runs)"."""
    output = _run_with_latest(
        tmp_path,
        {"status": "warming_up", "baseline": {"reason": "config_changed"}},
    )

    line = next(row for row in output.splitlines() if "Fontes mudaram" in row)
    assert line == "🧭 Fontes mudaram; baseline nova em formação."


def test_metrics_fall_back_to_raw_numbers_without_the_formatter(
    tmp_path: Path,
) -> None:
    """Sem src/iptv_number_format.py o import derrubava os dois blocos de métricas.

    Numa cópia do orquestrador fora do repositório o import do formatador
    falha: as métricas de validação e de saúde têm que sair cruas, não sumir.
    O `src/` da cópia leva um módulo que levanta ImportError, porque o script
    o põe à frente do sys.path; só a ausência do arquivo não basta onde o
    `src/` do repositório já está instalado (o `pip install -e .` do CI).
    """
    scripts = tmp_path / "tools/ci"
    scripts.mkdir(parents=True)
    for name in ("run_pipeline_remote.sh", "load_env.sh", "heavy_lock.sh"):
        (scripts / name).write_bytes((RUNNER.parent / name).read_bytes())
    (tmp_path / "src").mkdir()
    (tmp_path / "src/iptv_number_format.py").write_text(
        'raise ImportError("formatador indisponível")\n', encoding="utf-8"
    )

    output = _run_with_latest(
        tmp_path,
        {
            "status": "healthy",
            "quality_score": 87.46,
            "baseline": {"runs": 7},
            "vs_baseline": {"valid_delta_pct": 2.5, "success_rate_delta_pp": -1.25},
            "vs_previous": {"valid_delta_pct": -0.84},
        },
        runner=scripts / "run_pipeline_remote.sh",
        source_health={"fetch_ok": 1520, "fetch_total": 1622},
    )

    assert "Pipeline publicado e saudável" in output
    assert "✅ Válidas em teste atual: 300 streams" in output
    assert "📊 Taxa de sucesso em testes atuais: 75.0%" in output
    assert "📉 Vs. anterior da coorte: -0.8% | vs. mediana: +2.5%" in output
    assert "🎯 Score de qualidade: 87.5/100" in output
    assert "📡 Fontes avaliadas: 1520/1622" in output
