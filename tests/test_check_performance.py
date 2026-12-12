"""Watchdog do gate comparativo de catálogo."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "tools" / "ci" / "check_performance.py"
SPEC = importlib.util.spec_from_file_location("check_performance", MODULE)
assert SPEC and SPEC.loader
check_performance = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_performance)


def _write_latest(root: Path, *, run_id: str, status: str, valid: int) -> None:
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True, exist_ok=True)
    (dashboard / "latest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "performance": {
                    "status": status,
                    "current": {"valid": valid, "success_rate": 42.6},
                    "vs_baseline": {"valid_delta_pct": -25.0},
                    "alerts": [
                        {
                            "level": "critical",
                            "code": "functional_drop",
                            "message": "streams 25% abaixo da mediana",
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )


def test_performance_watch_emits_each_transition_once(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(check_performance, "ROOT", tmp_path)
    _write_latest(tmp_path, run_id="run-1", status="critical", valid=14954)

    check_performance.main()
    assert "CRÍTICA" in capsys.readouterr().out
    check_performance.main()
    assert capsys.readouterr().out == ""

    _write_latest(tmp_path, run_id="run-2", status="healthy", valid=19900)
    check_performance.main()
    assert "voltou ao normal" in capsys.readouterr().out


def test_performance_watch_handles_missing_and_non_numeric_delta(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(check_performance, "ROOT", tmp_path)
    check_performance.main()
    assert "indisponível" in capsys.readouterr().out

    dashboard = tmp_path / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "latest.json").write_text(
        json.dumps(
            {
                "today": "2026-07-22",
                "performance": {
                    "status": "degraded",
                    "current": {},
                    "vs_baseline": {"valid_delta_pct": "?"},
                    "alerts": [None, {"message": "queda detectada"}],
                },
            }
        ),
        encoding="utf-8",
    )
    check_performance.main()
    output = capsys.readouterr().out
    assert "DEGRADADA" in output
    assert "queda detectada" in output


def test_config_change_context_is_not_listed_as_a_problem(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """AUD-44: degradado pelo fetch; a mudança de fontes é só contexto."""
    monkeypatch.setattr(check_performance, "ROOT", tmp_path)
    dashboard = tmp_path / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "latest.json").write_text(
        json.dumps(
            {
                "run_id": "run-config",
                "performance": {
                    "status": "degraded",
                    "current": {"valid": 41000, "success_rate": 78.8},
                    "vs_baseline": {"valid_delta_pct": -59.0},
                    "baseline": {"reason": "config_changed"},
                    "alerts": [
                        {
                            "level": "info",
                            "code": "config_changed",
                            "message": "configuração de fontes mudou",
                        },
                        {
                            "level": "warning",
                            "code": "source_fetch_failures",
                            "message": "12/175 fontes falharam no fetch",
                        },
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    check_performance.main()
    output = capsys.readouterr().out

    assert "DEGRADADA" in output
    assert "12/175 fontes falharam no fetch" in output
    assert "configuração de fontes mudou" not in output
    # A variação contra a mediana da configuração antiga não é o motivo.
    assert "-59.0%" not in output
    assert "-59,0%" not in output
