"""Auto-block e quarentena não agem sobre evidência de validador sobrecarregado."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CI_TOOLS = ROOT / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

from evidence_guard import (  # noqa: E402
    DEFAULT_MAX_TRANSIENT_PCT,
    DEGRADED,
    evaluate,
    main,
    recent_runs,
    transient_pct,
)

# Números reais dos relatórios de produção (fresh_tested, transient).
LAPTOP_HEALTHY = {
    "2026-11-16": (43876, 3748),  # 8,5%
    "2026-11-18": (44528, 3418),  # 7,7%
    "2026-11-20": (53981, 8949),  # 16,6%
}
HOMELAB_OVERLOADED = {
    "2026-11-29": (22911, 9202),  # 40,2%
    "2026-11-30": (22702, 9331),  # 41,1%
}


def _payload(tested: int, transient: int) -> dict[str, object]:
    return {
        "fresh_tested": tested,
        "failure_classes": {"transient": transient, "functional": 1},
    }


def _hot(reports: Path, day: str, payload: object) -> None:
    (reports / day).mkdir(parents=True, exist_ok=True)
    (reports / day / "validation.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def _archived(reports: Path, day: str, payload: object) -> None:
    reports.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload).encode()
    with tarfile.open(reports / f"{day}.tar.gz", "w:gz") as tar:
        info = tarfile.TarInfo(f"{day}/validation.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))


def test_transient_pct_needs_a_tested_population() -> None:
    assert transient_pct(_payload(200, 50)) == 25.0
    assert transient_pct(_payload(0, 0)) is None
    assert transient_pct({"failure_classes": {"transient": 3}}) is None
    assert transient_pct({"fresh_tested": 10}) is None
    assert (
        transient_pct({"fresh_tested": 10, "failure_classes": {"transient": -1}})
        is None
    )
    assert transient_pct({"fresh_tested": 10, "failure_classes": {}}) == 0.0


def test_threshold_separates_the_measured_runs() -> None:
    healthy = [transient_pct(_payload(*v)) for v in LAPTOP_HEALTHY.values()]
    overloaded = [transient_pct(_payload(*v)) for v in HOMELAB_OVERLOADED.values()]
    # A full de 14/11 (29,3%) é a maior fração saudável medida.
    assert max([*healthy, 29.3]) < DEFAULT_MAX_TRANSIENT_PCT < min(overloaded)


def test_recent_runs_reads_hot_and_archived_newest_first(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    _archived(reports, "2026-11-16", _payload(*LAPTOP_HEALTHY["2026-11-16"]))
    _archived(reports, "2026-11-18", _payload(*LAPTOP_HEALTHY["2026-11-18"]))
    _hot(reports, "2026-11-20", _payload(*LAPTOP_HEALTHY["2026-11-20"]))
    # Run interrompido antes do validate: diretório sem validation.json.
    (reports / "2026-11-21").mkdir()
    # Relatório sem a métrica não conta como run.
    _hot(reports, "2026-11-22", {"fresh_tested": 0})
    (reports / "snapshot-adoption.json").write_text("{}", encoding="utf-8")

    found = recent_runs(reports, 2)

    assert [day for day, _ in found] == ["2026-11-20", "2026-11-18"]
    assert found[0][1] == pytest.approx(16.58, abs=0.01)


def test_any_degraded_run_in_the_window_blocks_automatic_decisions() -> None:
    healthy, message = evaluate(
        [("2026-11-30", 41.1), ("2026-11-29", 40.2), ("2026-11-20", 16.6)], 35.0
    )

    assert not healthy
    assert "2026-11-30, 2026-11-29" in message
    assert "nada é aplicado" in message


def test_healthy_window_and_missing_evidence_allow_decisions() -> None:
    assert evaluate([("2026-11-20", 16.6), ("2026-11-18", 7.7)], 35.0)[0]
    healthy, message = evaluate([], 35.0)
    assert healthy
    assert "nenhum relatório" in message


def test_cli_exit_codes_and_env_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reports = tmp_path / "reports"
    _hot(reports, "2026-11-20", _payload(*LAPTOP_HEALTHY["2026-11-20"]))

    assert main(["--reports-dir", str(reports)]) == 0
    assert "evidência saudável" in capsys.readouterr().out

    monkeypatch.setenv("IPTV_EVIDENCE_MAX_TRANSIENT_PCT", "10")
    assert main(["--reports-dir", str(reports)]) == DEGRADED
    assert "acima de 10%" in capsys.readouterr().out

    monkeypatch.setenv("IPTV_EVIDENCE_MAX_TRANSIENT_PCT", "inválido")
    assert main(["--reports-dir", str(reports)]) == 0


# ── wrappers de produção ────────────────────────────────────────────────────


def _fake_root(tmp_path: Path, reports: dict[str, tuple[int, int]]) -> Path:
    root = tmp_path / "root"
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / ".venv" / "bin" / "python").symlink_to(sys.executable)
    (root / "tools" / "ci").mkdir(parents=True)
    for name in ("run_state.py", "evidence_guard.py", "load_env.sh"):
        (root / "tools" / "ci" / name).symlink_to(CI_TOOLS / name)
    (root / "logs").mkdir()
    for day, values in reports.items():
        _hot(root / "data" / "reports", day, _payload(*values))
    # CLI falsa: devolve o que o hosts-block devolveria em cada modo.
    (root / "streamworks").write_text(
        "import json, sys\n"
        "apply = '--apply' in sys.argv\n"
        "hosts = [{'host': 'aka-live1050.delivery.roku.com', 'streams': 196}]\n"
        "print(json.dumps({'mode': 'apply' if apply else 'dry-run', 'argv': sys.argv[1:],"
        " 'applied': len(hosts) if apply else 0, 'hosts': hosts}))\n",
        encoding="utf-8",
    )
    return root


def _run_host_block(tmp_path: Path, root: Path, **extra: str) -> str:
    env = {
        **os.environ,
        "STREAMWORKS_ROOT": str(root),
        "STREAMWORKS_PIPELINE_LOCK": str(tmp_path / "pipeline.lock"),
        "STREAMWORKS_CONTAINER_ENV_FILE": str(tmp_path / "ausente.sh"),
        **extra,
    }
    result = subprocess.run(
        ["bash", str(CI_TOOLS / "host_block_remote.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_host_block_applies_with_healthy_evidence(tmp_path: Path) -> None:
    output = _run_host_block(tmp_path, _fake_root(tmp_path, LAPTOP_HEALTHY))

    assert '"--apply"' in output
    assert "Auto-block de colapso/mortos: 1 hosts" in output


def test_host_block_only_reports_with_degraded_evidence(tmp_path: Path) -> None:
    output = _run_host_block(
        tmp_path, _fake_root(tmp_path, {**LAPTOP_HEALTHY, **HOMELAB_OVERLOADED})
    )

    assert '"--apply"' not in output
    assert "evidência degradada" in output
    assert "Auto-block só relatório, não aplicado: 1 hosts" in output


def test_host_block_manual_dry_run_skips_the_guard(tmp_path: Path) -> None:
    output = _run_host_block(
        tmp_path, _fake_root(tmp_path, LAPTOP_HEALTHY), STREAMWORKS_HOST_BLOCK_APPLY="0"
    )

    assert '"--apply"' not in output
    assert "evidência" not in output
    assert "só relatório" in output


# ── source-health: o Python embutido no wrapper ─────────────────────────────

SOURCE_HEALTH = (CI_TOOLS / "source_health_remote.sh").read_text(encoding="utf-8")
EMBEDDED = re.search(r"<<'PY'\n(.*?)\nPY\n", SOURCE_HEALTH, re.S)

STUB_PIPELINE = """
import json, os
from pathlib import Path

LOG = Path(os.environ["STUB_LOG"])
CONFIG_DIR = Path(os.environ["STUB_CONFIG"])
DATA_DIR = CONFIG_DIR
REPORTS_DIR = CONFIG_DIR
DISCOVERED_QUARANTINE_PATH = CONFIG_DIR / "dq.json"


def _log(name, *args):
    with LOG.open("a") as handle:
        handle.write(json.dumps([name, *args]) + "\\n")


def suggest_quarantine(min_success_pct):
    return [{"source": "us-stirr", "line": "us-stirr|http://x", "success_rate": 0.0}]


def apply_quarantine(rows, protect_tokenized=False):
    _log("apply_quarantine", [r["source"] for r in rows])
    return len(rows)


def suggest_revival():
    return [{"source": "global-free-tv"}]


def apply_revival(rows):
    _log("apply_revival", [r["source"] for r in rows])
    return len(rows)


def suggest_dead_fetch():
    return [
        {"source": "br-gone", "line": "br-gone|http://x", "reason": "http 404",
         "days": 6, "versioned": True},
        {"source": "br-empty", "line": "br-empty|http://y",
         "reason": "resposta sem playlist", "days": 5, "versioned": False},
    ]


def apply_dead_fetch_archive(rows):
    _log("apply_dead_fetch_archive", [r["source"] for r in rows])
    return len(rows)


def suggest_blocked_hosts():
    return []


def suggest_quarantine_trend():
    return [{"source": "cl-m3u-cl", "reason": "dead"}]


def load_discovered_specs(include_quarantined=False):
    return []


def today_str():
    return "2026-12-01"
"""

STUB_TRIAGE = """
import json, os
from pathlib import Path


def run_source_triage(**kwargs):
    with Path(os.environ["STUB_LOG"]).open("a") as handle:
        handle.write(json.dumps(["triage", kwargs["apply_discovered"]]) + "\\n")
    return {}


def format_summary(triage):
    return "triagem"
"""


STUB_POLICY = """
import json, os
from pathlib import Path


def run_source_policy(**kwargs):
    with Path(os.environ["STUB_LOG"]).open("a") as handle:
        handle.write(json.dumps(["policy", kwargs["report_date"]]) + "\\n")
    return {}


def format_summary(report, limit=10):
    return "política sombra"
"""


def _run_source_health(tmp_path: Path, **env: str) -> tuple[str, list[list[object]]]:
    assert EMBEDDED is not None
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "iptv_pipeline.py").write_text(STUB_PIPELINE, encoding="utf-8")
    (stubs / "iptv_source_triage.py").write_text(STUB_TRIAGE, encoding="utf-8")
    (stubs / "iptv_source_policy.py").write_text(STUB_POLICY, encoding="utf-8")
    (tmp_path / "sources.txt").write_text("", encoding="utf-8")
    log = tmp_path / "calls.jsonl"
    result = subprocess.run(
        [sys.executable, "-c", EMBEDDED.group(1)],
        env={
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(stubs),
            "STUB_LOG": str(log),
            "STUB_CONFIG": str(tmp_path),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    return result.stdout, calls


def test_source_health_applies_by_default(tmp_path: Path) -> None:
    output, calls = _run_source_health(tmp_path)

    assert ["apply_quarantine", ["us-stirr"]] in calls
    assert ["apply_quarantine", ["cl-m3u-cl"]] in calls
    assert ["triage", True] in calls
    assert "Quarentena com resgate ao cofre: 1 fonte" in output
    # PIPE-06: a política de custo em modo sombra roda e entra no resumo.
    assert ["policy", "2026-12-01"] in calls
    assert "💸 política sombra" in output


def test_source_health_report_only_keeps_every_source(tmp_path: Path) -> None:
    output, calls = _run_source_health(
        tmp_path,
        STREAMWORKS_SOURCE_HEALTH_APPLY="0",
        STREAMWORKS_SOURCE_GUARD_REASON="evidência degradada: 2026-11-30 41.1%",
    )

    assert not [call for call in calls if call[0] == "apply_quarantine"]
    assert ["triage", False] in calls
    # O revive sonda a fonte agora e só devolve ao inventário: continua.
    assert ["apply_revival", ["global-free-tv"]] in calls
    assert "só no relatório: evidência degradada" in output
    assert "Quarentena sugerida, não aplicada: 1 (us-stirr)" in output
    assert "Fontes mortas, não aposentadas: 1 (cl-m3u-cl)" in output


def test_source_health_proposes_dead_fetch_and_archives_only_when_asked(
    tmp_path: Path,
) -> None:
    """AUD-51: fetch morto é proposto por padrão e arquivado só com a flag."""
    output, calls = _run_source_health(tmp_path)

    assert not [call for call in calls if call[0] == "apply_dead_fetch_archive"]
    assert (
        "🪦 Fetch morto, arquivar: 2 (br-gone (http 404, 6 dias; conferir a versão "
        "seguinte do arquivo), br-empty (resposta sem playlist, 5 dias))" in output
    )

    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    output, calls = _run_source_health(
        archive_dir, STREAMWORKS_SOURCE_FETCH_ARCHIVE="1"
    )
    assert ["apply_dead_fetch_archive", ["br-gone", "br-empty"]] in calls
    assert "🪦 Fetch morto, arquivadas: 2 (br-gone" in output


def test_source_health_wrapper_consults_the_guard_before_the_analysis() -> None:
    guard = SOURCE_HEALTH.index("evidence_guard.py")
    assert SOURCE_HEALTH.index('export STREAMWORKS_SOURCE_HEALTH_APPLY="${') < guard
    assert guard < SOURCE_HEALTH.index("SUMMARY=")
    assert 'export STREAMWORKS_SOURCE_GUARD_REASON="$GUARD"' in SOURCE_HEALTH
