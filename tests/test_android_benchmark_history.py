"""Histórico e regressão do benchmark noturno do app Android (UX-10)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

MODULE = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "ci"
    / "android_benchmark_history.py"
)
SPEC = importlib.util.spec_from_file_location("android_benchmark_history", MODULE)
assert SPEC and SPEC.loader
history = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(history)


def _run(run_id: int, cold: float = 1000.0, scroll: float = 9.0) -> dict[str, Any]:
    return {
        "run_id": str(run_id),
        "date": "2026-12-29 06:27",
        "sha": "a" * 40,
        "cpu": "CPU de teste",
        "cold_start_ms": cold,
        "scroll_cpu_p90_ms": scroll,
    }


def _invoke(
    tmp_path: Path,
    previous: list[dict[str, Any]] | None,
    cold: float = 1000.0,
    scroll: float = 9.0,
    run_id: str = "99",
) -> tuple[int, list[dict[str, Any]]]:
    """Roda o script como o workflow, com um JSON no formato do Macrobenchmark."""
    report = tmp_path / "results" / "aparelho" / "x-benchmarkData.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(
        json.dumps(
            {
                "benchmarks": [
                    {
                        "name": "coldStart",
                        "metrics": {"timeToInitialDisplayMs": {"median": cold}},
                        "sampledMetrics": {},
                    },
                    {
                        "name": "scroll",
                        "metrics": {},
                        "sampledMetrics": {"frameDurationCpuMs": {"P90": scroll}},
                    },
                ]
            }
        )
    )
    old = tmp_path / "previous.json"
    if previous is not None:
        old.write_text(json.dumps(previous))
    output = tmp_path / "history" / "history.json"
    code = history.main(
        ["--results", str(tmp_path / "results"), "--previous", str(old)]
        + ["--output", str(output), "--run-id", run_id, "--sha", "b" * 40]
    )
    return code, json.loads(output.read_text())


def test_first_run_starts_the_history_under_the_ceiling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, runs = _invoke(tmp_path, None, cold=5999, scroll=249)
    assert code == 0
    assert [run["run_id"] for run in runs] == ["99"]
    assert runs[0]["cold_start_ms"] == 5999
    out = capsys.readouterr().out
    assert "teto (0 de 5 execuções)" in out
    assert "| 99 |" in out and "bbbbbbbbb" in out


def test_short_history_keeps_only_the_ceiling(tmp_path: Path) -> None:
    short = [_run(n) for n in range(history.MIN_RUNS - 1)]
    assert _invoke(tmp_path, short, cold=5000)[0] == 0
    assert _invoke(tmp_path, short, cold=6001)[0] == 1


@pytest.mark.parametrize(
    ("cold", "scroll", "failed"),
    [
        (1299.0, 11.6, None),
        (1301.0, 9.0, "Abertura a frio"),
        (1000.0, 11.8, "CPU por quadro"),
    ],
)
def test_regression_is_measured_against_the_median(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    cold: float,
    scroll: float,
    failed: str | None,
) -> None:
    # Uma noite ruim no meio não afrouxa o limite: é mediana, não média.
    previous = [_run(1), _run(2), _run(3, cold=5000, scroll=200), _run(4), _run(5)]
    code, runs = _invoke(tmp_path, previous, cold, scroll)
    captured = capsys.readouterr()
    assert code == (1 if failed else 0)
    # A execução reprovada também fica registrada.
    assert [run["run_id"] for run in runs] == ["1", "2", "3", "4", "5", "99"]
    if failed:
        assert f"::error::{failed}" in captured.err
        assert "**regressão**" in captured.out
    else:
        assert captured.err == ""


def test_only_the_recent_window_counts_and_the_ceiling_still_applies(
    tmp_path: Path,
) -> None:
    old = [_run(n, cold=100) for n in range(50)]
    recent = [_run(100 + n, cold=5500) for n in range(history.WINDOW)]
    assert _invoke(tmp_path, old + recent, cold=5900)[0] == 0
    # 5500 + 30% passaria de 6000: o teto absoluto continua valendo.
    assert _invoke(tmp_path, old + recent, cold=6001)[0] == 1


def test_rerun_replaces_its_own_entry(tmp_path: Path) -> None:
    _, runs = _invoke(tmp_path, [_run(98), _run(99, cold=1)], cold=1000)
    assert [(run["run_id"], run["cold_start_ms"]) for run in runs] == [
        ("98", 1000),
        ("99", 1000),
    ]


def test_run_without_measurement_never_enters_the_history(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="sem medição"):
        _invoke(tmp_path, None, cold=0)
    assert not (tmp_path / "history").exists()


def test_cpu_model_is_read_from_cpuinfo(tmp_path: Path) -> None:
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("processor\t: 0\nmodel name\t: CPU X: 2 GHz\n")
    assert history.cpu_model(cpuinfo) == "CPU X: 2 GHz"
    cpuinfo.write_text("processor\t: 0\n")
    assert history.cpu_model(cpuinfo) == "?"
