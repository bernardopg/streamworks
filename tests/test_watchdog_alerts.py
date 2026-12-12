"""Severidade dos alertas do watchdog, executando os trechos reais do script."""

from __future__ import annotations

import subprocess
import sys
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
    # O formatador pt-BR (AUD-47) roda de verdade; os vigias são simulados.
    (root / "src").symlink_to(ROOT / "src")
    python = root / ".venv" / "bin" / "python"
    real = f'case "$1" in *iptv_number_format.py) exec "{sys.executable}" "$@";; esac\n'
    if performance == "falha":
        python.write_text(
            f"#!/bin/sh\n{real}echo 'sem dados' >&2\nexit 1\n", encoding="utf-8"
        )
    else:
        python.write_text(
            f"#!/bin/sh\n{real}printf '%s\\n' '{performance}'\n", encoding="utf-8"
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

    # AUD-47: contagem do Telegram com ponto de milhar.
    assert "caíram de 37.803 para 11.100 (-70%)" in critical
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
    assert "caíram de 1.000 para 800 (-20%)" in warning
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


# AUD-46: progresso do parse que os vigias mandam pelo stderr. Sintético.
PROGRESS = "[info] parse: functional.m3u — 100,000 entradas lidas..."
JOURNAL_PROGRESS = "<6>[info] parse: functional.m3u — 200,000 entradas lidas..."


def _section(start: str, end: str) -> str:
    return WATCHDOG[WATCHDOG.index(start) : WATCHDOG.index(end)]


def _vigia_root(tmp_path: Path, *, stdout: str, stderr: str, code: int) -> Path:
    """Raiz com um "python" que imprime nas duas saídas e sai com ``code``."""
    root = tmp_path / "root"
    (root / ".venv" / "bin").mkdir(parents=True)
    python = root / ".venv" / "bin" / "python"
    python.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' '{stderr}' >&2\n"
        f"printf '%s\\n' '{stdout}'\n"
        f"exit {code}\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    return root


def _bullets(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("• ")]


def test_snapshot_budget_warning_sends_only_the_verdict(tmp_path: Path) -> None:
    """2026-12-10: o único ponto do watchdog foi a linha de progresso do parse."""
    verdict = "snapshot em zona de aviso: 50.0 MiB (aviso 48 MiB, bloqueio 56 MiB)"
    root = _vigia_root(tmp_path, stdout=verdict, stderr=PROGRESS, code=0)
    script = (
        'ROOT="$1"\nCHECK_TIMEOUT=30\n'
        + HELPERS
        + _section("# ── 4b. Orçamento", "# ── 4c. Frescor")
        + REPORT
    )

    critical, warning = _split(_run(script, str(root)))

    assert critical == ""
    assert _bullets(warning) == [f"• ⚠️ {verdict}"]


def test_snapshot_budget_inside_the_budget_is_silent(tmp_path: Path) -> None:
    root = _vigia_root(
        tmp_path,
        stdout="snapshot dentro do orçamento: 10.0 MiB (aviso 48 MiB)",
        stderr=PROGRESS,
        code=0,
    )
    script = (
        'ROOT="$1"\nCHECK_TIMEOUT=30\n'
        + HELPERS
        + _section("# ── 4b. Orçamento", "# ── 4c. Frescor")
        + REPORT
    )

    assert _split(_run(script, str(root))) == ("", "")


VIGIAS = {
    "comparativo": (
        'DROP_ALERT=""\nDROP_SEVERITY=""\n',
        ("# ── 3c. Saúde", "# ── 3b. Concentração"),
        "Vigia comparativo falhou: ",
    ),
    "hosts": (
        "",
        ("# ── 3b. Concentração", "# ── 4. Fontes"),
        "Vigia de concentração por host falhou: ",
    ),
    "fontes": (
        "SOURCE_CHECK_TIMEOUT=30\n",
        ("# ── 4. Fontes", "# ── 4b. Orçamento"),
        "Vigia de fontes falhou: ",
    ),
    "orçamento": (
        "",
        ("# ── 4b. Orçamento", "# ── 4c. Frescor"),
        "",
    ),
    "auxiliares": (
        "",
        ("# ── 4d. Jobs auxiliares", "# ── 5. Catálogo"),
        "Vigia de jobs auxiliares falhou: ",
    ),
}


@pytest.mark.parametrize(
    "progress", [PROGRESS, JOURNAL_PROGRESS], ids=["info", "journal"]
)
@pytest.mark.parametrize("vigia", sorted(VIGIAS))
def test_failed_vigia_shows_the_last_useful_line(
    tmp_path: Path, vigia: str, progress: str
) -> None:
    """O erro vem antes do progresso; o `tail -n 1` pegava o progresso."""
    prelude, (start, end), prefix = VIGIAS[vigia]
    root = _vigia_root(
        tmp_path, stdout=progress, stderr="erro sintético do vigia", code=1
    )
    script = (
        'ROOT="$1"\nCHECK_TIMEOUT=30\n'
        + prelude
        + HELPERS
        + _section(start, end)
        + REPORT
    )

    critical, warning = _split(_run(script, str(root)))

    assert critical == ""
    bullets = _bullets(warning)
    assert any(f"{prefix}erro sintético do vigia" in b for b in bullets), bullets
    assert "entradas lidas" not in warning


def _config_change_root(
    tmp_path: Path, reason: str | None, *, min_runs: int | None = None
) -> Path:
    """Raiz com o 3c sintético e um latest.json lido pelo python real."""
    import json
    import sys

    root = _fake_root(
        tmp_path, history=[136603], published=55018, performance="__vigia__"
    )
    python = root / ".venv" / "bin" / "python"
    # O 3c imprime nada (warming_up); a leitura do motivo usa o python real.
    python.write_text(
        "#!/bin/sh\n"
        'case "$*" in *check_performance*) exit 0 ;; esac\n'
        f'exec {sys.executable} "$@"\n',
        encoding="utf-8",
    )
    baseline: dict[str, object] = {"runs": 7, "scope": "compatible_kind"}
    if reason:
        baseline["reason"] = reason
        # 2º daily da configuração nova, contando o próprio run.
        baseline["current_config_runs"] = 2
    if min_runs is not None:
        baseline["config_min_runs"] = min_runs
    dashboard = root / "data" / "dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "latest.json").write_text(
        json.dumps({"performance": {"status": "warming_up", "baseline": baseline}}),
        encoding="utf-8",
    )
    return root


def _drop_section_with_info(root: Path) -> tuple[str, str, str]:
    script = (
        'ROOT="$1"\nFUNCTIONAL="$ROOT/functional.m3u"\nHISTORY="$ROOT/history"\n'
        "CHECK_TIMEOUT=30\n"
        + HELPERS
        + DROP_AND_HEALTH
        + 'printf "C=%s\\nW=%s\\nI=%s" "$CRITICAL_ALERTS" "$WARNING_ALERTS" '
        '"$INFO_NOTES"\n'
    )
    output, info = _run(script, str(root)).split("\nI=", 1)
    critical, warning = _split(output + "\n")
    return critical, warning, info


def test_drop_after_deliberate_source_change_is_context(tmp_path: Path) -> None:
    """AUD-44: 2026-12-11, 136.603 -> 55.018 com a troca para fontes BR."""
    root = _config_change_root(tmp_path, "config_changed")

    critical, warning, info = _drop_section_with_info(root)

    assert critical == ""
    assert warning == ""
    assert "caíram de 136.603 para 55.018 (-59%)" in info
    assert "acompanhando a mudança de fontes" in info
    assert "baseline nova em formação (2/3 runs)." in info


def test_same_drop_without_config_change_stays_critical(tmp_path: Path) -> None:
    root = _config_change_root(tmp_path, None)

    critical, warning, info = _drop_section_with_info(root)

    assert "caíram de 136.603 para 55.018 (-59%)" in critical
    assert warning == ""
    assert info == ""


def test_config_change_context_uses_the_min_runs_from_the_baseline(
    tmp_path: Path,
) -> None:
    """O "/3" vinha fixo no watchdog; o mínimo é o que o pipeline gravou."""
    root = _config_change_root(tmp_path, "config_changed", min_runs=4)

    _critical, _warning, info = _drop_section_with_info(root)

    assert "baseline nova em formação (2/4 runs)." in info


@pytest.mark.parametrize("vigia", sorted(set(VIGIAS) - {"orçamento"}))
def test_failed_vigia_with_only_progress_says_no_detail(
    tmp_path: Path, vigia: str
) -> None:
    """Só progresso na saída: o ponto saía "Vigia comparativo falhou: ."."""
    prelude, (start, end), prefix = VIGIAS[vigia]
    root = _vigia_root(tmp_path, stdout=PROGRESS, stderr=JOURNAL_PROGRESS, code=1)
    script = (
        'ROOT="$1"\nCHECK_TIMEOUT=30\n'
        + prelude
        + HELPERS
        + _section(start, end)
        + REPORT
    )

    critical, warning = _split(_run(script, str(root)))

    assert critical == ""
    bullets = _bullets(warning)
    assert f"• ⚠️ {prefix}sem detalhe." in bullets, bullets
    assert not any(b.endswith(": .") for b in bullets), bullets
