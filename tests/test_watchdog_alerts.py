"""Severidade dos alertas do watchdog, executando os trechos reais do script."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WATCHDOG = (ROOT / "tools" / "ci" / "watchdog.sh").read_text(encoding="utf-8")
CRON = (ROOT / "deploy" / "docker" / "streamworks.cron").read_text(encoding="utf-8")

HELPERS = WATCHDOG[
    WATCHDOG.index('CRITICAL_ALERTS=""') : WATCHDOG.index(
        "\n}\n", WATCHDOG.index("add_classified() {")
    )
    + 3
]
DROP_AND_HEALTH = WATCHDOG[
    WATCHDOG.index("# ── 3. Queda de streams") : WATCHDOG.index("# ── 3b. Concentração")
]
REPORT = 'printf "C=%s\\nW=%s\\n" "$CRITICAL_ALERTS" "$WARNING_ALERTS"\n'


def _run(script: str, *args: str, locale: str = "C") -> str:
    # Ambiente do cron: sem LANG, locale C.
    return subprocess.run(
        ["bash", "-c", "set -euo pipefail\n" + script, "watchdog", *args],
        env={"PATH": "/usr/bin:/bin", "LC_ALL": locale},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout


def _split(output: str) -> tuple[str, str]:
    critical, warning = output.split("\nW=", 1)
    return critical.removeprefix("C="), warning.removesuffix("\n")


@pytest.mark.parametrize("locale", ["C", "C.UTF-8"])
@pytest.mark.parametrize(
    "line",
    [
        "Saúde do catálogo CRÍTICA: 9327 funcionais (-3.1% vs mediana)",
        "Taxa crítica de timeouts",
        "health=critical",
    ],
)
def test_critical_health_lines_stay_critical_in_any_locale(
    line: str, locale: str
) -> None:
    critical, warning = _split(
        _run(HELPERS + 'add_classified "$1"\n' + REPORT, line, locale=locale)
    )

    assert line in critical
    assert line not in warning


def _fake_root(
    tmp_path: Path, history: list[int], published: int, performance: str
) -> Path:
    root = tmp_path / "root"
    (root / ".venv" / "bin").mkdir(parents=True)
    python = root / ".venv" / "bin" / "python"
    if performance == "falha":
        python.write_text("#!/bin/sh\necho 'sem dados' >&2\nexit 1\n", encoding="utf-8")
    else:
        python.write_text(
            f"#!/bin/sh\nprintf '%s\\n' '{performance}'\n", encoding="utf-8"
        )
    python.chmod(0o755)
    (root / "functional.m3u").write_text(
        "#EXTM3U\n" + "#EXTINF:-1,x\nhttp://h/x\n" * published
    )
    (root / "history").write_text(
        "".join(
            f"2026-11-2{i}T09:00:01-03:00 {count}\n" for i, count in enumerate(history)
        )
    )
    return root


def _drop_section(root: Path) -> tuple[str, str]:
    script = (
        'ROOT="$1"\nFUNCTIONAL="$ROOT/functional.m3u"\nHISTORY="$ROOT/history"\n'
        "CHECK_TIMEOUT=30\n" + HELPERS + DROP_AND_HEALTH + REPORT
    )
    return _split(_run(script, str(root)))


def test_critical_drop_of_the_published_playlist_alerts_even_with_health_check(
    tmp_path: Path,
) -> None:
    """2026-11-26: 37.803 -> 11.100 publicados e a mediana só via -3,1%."""
    root = _fake_root(
        tmp_path,
        history=[38766, 37803],
        published=11100,
        performance="Saúde do catálogo CRÍTICA: 9327 funcionais (-3.1% vs mediana)",
    )

    critical, warning = _drop_section(root)

    assert "caíram de 37803 para 11100 (-70%)" in critical
    assert "CRÍTICA" in critical
    assert warning == ""


def test_moderate_drop_is_left_to_the_health_check(tmp_path: Path) -> None:
    """Sem duplicar: abaixo de 30% a mediana do 3c é a fonte do alerta."""
    root = _fake_root(tmp_path, history=[1000], published=800, performance="")

    critical, warning = _drop_section(root)

    assert critical == ""
    assert "caíram" not in warning


def test_moderate_drop_alerts_when_the_health_check_is_unavailable(
    tmp_path: Path,
) -> None:
    root = _fake_root(tmp_path, history=[1000], published=800, performance="falha")

    critical, warning = _drop_section(root)

    assert critical == ""
    assert "caíram de 1000 para 800 (-20%)" in warning
    assert "Vigia comparativo falhou" in warning


def test_stable_playlist_raises_nothing_and_skips_duplicate_history(
    tmp_path: Path,
) -> None:
    root = _fake_root(tmp_path, history=[1000], published=1000, performance="")

    assert _drop_section(root) == ("", "")
    assert (root / "history").read_text().count("\n") == 1


def test_cron_jobs_run_with_an_utf8_locale() -> None:
    assert "\nLANG=C.UTF-8\n" in CRON
    first_job = next(
        i
        for i, line in enumerate(CRON.splitlines())
        if line[:1].isdigit() or line[:1] == "*"
    )
    assert CRON.splitlines().index("LANG=C.UTF-8") < first_job
