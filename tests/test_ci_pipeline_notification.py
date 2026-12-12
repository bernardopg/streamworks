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
    assert "📊 Taxa de sucesso em testes atuais: 66.7%" in result.stdout
    assert "📈 Taxa incluindo cache: 66.7%" in result.stdout
    assert "50.0%" not in result.stdout
    assert "20000.0%" not in result.stdout


def _run_with_latest(tmp_path: Path, performance: dict) -> str:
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
        json.dumps({"performance": performance}), encoding="utf-8"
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
        "🧭 Fontes mudaram: pool -74.0% vs mediana; baseline nova em formação "
        "(2/3 runs)." in output
    )
    assert "📉 Vs. anterior" not in output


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
    assert "📉 Vs. anterior da coorte: -59.8% | vs. mediana: -59.0%" in output
    assert "Fontes mudaram" not in output
