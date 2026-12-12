"""R4-CRON-CADENCE: estado observável e reagendamento dos jobs auxiliares."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

CI_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

import run_state  # noqa: E402

NOW = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)


def _iso(delta: timedelta) -> str:
    return (NOW - delta).isoformat(timespec="seconds")


def test_record_aux_tracks_deferral_until_completion(tmp_path: Path) -> None:
    run_state.record_aux(
        tmp_path, job="retention", status="deferred_lock", lock_waited_s=21600
    )
    deferred = run_state.record_aux(
        tmp_path, job="retention", status="deferred_lock", lock_waited_s=21600
    )
    assert deferred["pending_reschedule"] is True
    assert deferred["deferred_count"] == 2

    run_state.record_aux(tmp_path, job="retention", status="started", lock_waited_s=7)
    done = run_state.record_aux(
        tmp_path, job="retention", status="completed", exit_code=0
    )
    assert done["pending_reschedule"] is False
    assert done["deferred_count"] == 0
    assert done["last_lock_waited_s"] == 7
    assert [event["status"] for event in done["history"]] == [
        "deferred_lock",
        "deferred_lock",
        "started",
        "completed",
    ]
    stored = json.loads(
        (tmp_path / "data" / "run-state" / "aux-retention.json").read_text()
    )
    assert stored == done


def test_record_aux_caps_history_and_truncates_detail(tmp_path: Path) -> None:
    for _ in range(run_state.AUX_HISTORY_LIMIT + 5):
        payload = run_state.record_aux(
            tmp_path, job="backup", status="failed", exit_code=1, detail="x" * 500
        )
    assert len(payload["history"]) == run_state.AUX_HISTORY_LIMIT
    assert len(payload["history"][-1]["detail"]) == 200
    assert payload["last_failed_at"]


def test_record_aux_rejects_unknown_job_and_status(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_state.record_aux(tmp_path, job="desconhecido", status="started")
    with pytest.raises(ValueError):
        run_state.record_aux(tmp_path, job="backup", status="talvez")


def test_aux_health_reports_each_problem_class(tmp_path: Path) -> None:
    run_state.record_aux(
        tmp_path, job="retention", status="deferred_lock", at=_iso(timedelta(hours=1))
    )
    run_state.record_aux(
        tmp_path, job="host-block", status="started", at=_iso(timedelta(hours=7))
    )
    run_state.record_aux(
        tmp_path, job="backup", status="failed", exit_code=2, at=_iso(timedelta(0))
    )
    run_state.record_aux(
        tmp_path,
        job="source-health",
        status="completed",
        at=_iso(timedelta(days=11)),
    )

    issues = {row["job"]: row for row in run_state.aux_health(tmp_path, now=NOW)}

    assert issues["retention"]["reschedule"] is True
    assert "adiado pelo lock" in issues["retention"]["message"]
    assert issues["host-block"]["reschedule"] is True
    assert "não registrou término" in issues["host-block"]["message"]
    assert issues["backup"]["reschedule"] is False
    assert "falha" in issues["backup"]["message"]
    assert issues["source-health"]["reschedule"] is False
    assert "há 11 dias" in issues["source-health"]["message"]


def test_aux_health_is_silent_for_healthy_or_unknown_jobs(tmp_path: Path) -> None:
    assert run_state.aux_health(tmp_path, now=NOW) == []
    run_state.record_aux(
        tmp_path, job="retention", status="completed", at=_iso(timedelta(hours=20))
    )
    run_state.record_aux(
        tmp_path, job="host-block", status="started", at=_iso(timedelta(minutes=5))
    )
    run_state.record_aux(
        tmp_path, job="backup", status="completed", at=_iso(timedelta(days=6))
    )
    # Timestamp sem fuso continua comparável (tratado como UTC).
    path = tmp_path / "data" / "run-state" / "aux-source-health.json"
    path.write_text(
        json.dumps({"status": "completed", "last_completed_at": "lixo"}),
        encoding="utf-8",
    )
    assert run_state.aux_health(tmp_path, now=NOW) == []
    assert run_state._parse_iso("2026-11-14T10:00:00").tzinfo is timezone.utc


def test_cli_aux_and_aux_health_emit_tsv(tmp_path: Path) -> None:
    script = str(CI_TOOLS / "run_state.py")
    subprocess.run(
        [
            sys.executable,
            script,
            "--root",
            str(tmp_path),
            "aux",
            "--job",
            "source-health",
            "--status",
            "deferred_lock",
            "--lock-waited",
            "14400",
            "--detail",
            "lock",
        ],
        check=True,
        capture_output=True,
    )
    output = subprocess.run(
        [sys.executable, script, "--root", str(tmp_path), "aux-health"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    severity, job, reschedule, script_name, message = output.strip().split("\t")
    assert (severity, job, reschedule) == ("warning", "source-health", "1")
    assert script_name == "source_health_remote.sh"
    assert "adiado" in message


def _fake_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / ".venv" / "bin" / "python").symlink_to(sys.executable)
    (root / "tools" / "ci").mkdir(parents=True)
    (root / "tools" / "ci" / "run_state.py").write_text(
        (CI_TOOLS / "run_state.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (root / "logs").mkdir()
    return root


@pytest.mark.parametrize(
    ("script", "job", "wait_var"),
    [
        ("retention_remote.sh", "retention", "STREAMWORKS_RETENTION_LOCK_WAIT"),
        ("host_block_remote.sh", "host-block", "STREAMWORKS_HOST_BLOCK_LOCK_WAIT"),
        (
            "source_health_remote.sh",
            "source-health",
            "STREAMWORKS_SOURCE_HEALTH_LOCK_WAIT",
        ),
        ("backup_state.sh", "backup", "STREAMWORKS_BACKUP_LOCK_WAIT"),
    ],
)
def test_jobs_record_deferral_when_lock_is_busy(
    tmp_path: Path, script: str, job: str, wait_var: str
) -> None:
    root = _fake_root(tmp_path)
    lock_path = tmp_path / "pipeline.lock"
    env = {
        **os.environ,
        "STREAMWORKS_ROOT": str(root),
        "STREAMWORKS_PIPELINE_LOCK": str(lock_path),
        wait_var: "1",
    }
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = subprocess.run(
            ["bash", str(CI_TOOLS / script)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    assert result.returncode == 75, result.stdout + result.stderr
    state = json.loads((root / "data" / "run-state" / f"aux-{job}.json").read_text())
    assert state["status"] == "deferred_lock"
    assert state["pending_reschedule"] is True
    assert state["history"][-1]["lock_waited_s"] == 1


def _watchdog_section(tmp_path: Path) -> Path:
    script = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")
    helpers_start = script.index('CRITICAL_ALERTS=""')
    helpers_end = script.index("\n}\n", script.index("add_classified() {")) + 3
    section_start = script.index("# ── 4d. Jobs auxiliares")
    section_end = script.index("# ── 5. Catálogo active")
    probe = tmp_path / "probe.sh"
    probe.write_text(
        'set -euo pipefail\nROOT="$1"\nCHECK_TIMEOUT=30\n'
        + script[helpers_start:helpers_end]
        + script[section_start:section_end]
        + 'printf "W=%s" "$WARNING_ALERTS"\n',
        encoding="utf-8",
    )
    return probe


def test_watchdog_warns_and_reschedules_deferred_job(tmp_path: Path) -> None:
    root = _fake_root(tmp_path)
    marker = tmp_path / "relaunched"
    fake = root / "tools" / "ci" / "retention_remote.sh"
    fake.write_text(f"#!/usr/bin/env bash\ntouch {marker}\n", encoding="utf-8")
    fake.chmod(0o755)
    run_state.record_aux(root, job="retention", status="deferred_lock")
    run_state.record_aux(root, job="backup", status="failed", exit_code=1)

    output = subprocess.run(
        ["bash", str(_watchdog_section(tmp_path)), str(root)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout

    assert "reagendado: retention" in output
    assert "retention adiado pelo lock" in output
    assert "backup terminou com falha" in output
    assert "reagendado: backup" not in output
    deadline = time.monotonic() + 10
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert marker.exists(), "o job adiado deve ser relançado em segundo plano"


def test_watchdog_in_ephemeral_container_hands_reschedule_to_the_host(
    tmp_path: Path,
) -> None:
    root = _fake_root(tmp_path)
    marker = tmp_path / "relaunched"
    fake = root / "tools" / "ci" / "retention_remote.sh"
    fake.write_text(f"#!/usr/bin/env bash\ntouch {marker}\n", encoding="utf-8")
    fake.chmod(0o755)
    run_state.record_aux(root, job="retention", status="deferred_lock")

    output = subprocess.run(
        ["bash", str(_watchdog_section(tmp_path)), str(root)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
        env={**os.environ, "STREAMWORKS_JOB_EPHEMERAL": "1"},
    ).stdout

    assert "reagendado: retention (pelo agendador do host)" in output
    pending = root / "data" / "run-state" / "aux-reschedule.list"
    assert pending.read_text(encoding="utf-8") == "retention\n"
    time.sleep(0.5)
    assert not marker.exists(), "no contêiner de um job só nada roda em segundo plano"


def test_watchdog_ignores_library_progress_lines(tmp_path: Path) -> None:
    script = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")
    start = script.index('CRITICAL_ALERTS=""')
    end = script.index("\n}\n", script.index("add_classified() {")) + 3
    probe = tmp_path / "classify.sh"
    probe.write_text(
        "set -euo pipefail\n"
        + script[start:end]
        + 'add_classified "[info] parse: functional.m3u — 100,000 entradas lidas..."\n'
        + 'add_classified "<6>[info] parse: functional.m3u — 100,000 entradas lidas..."\n'
        + 'add_classified "[debug] detalhe"\n'
        + "add_classified \"Fonte 'x' QUEBROU (0/10 streams).\"\n"
        + "add_classified \"Fonte 'y' voltou ao normal.\"\n"
        + 'printf "W=%sR=%s" "$WARNING_ALERTS" "$RECOVERY_NOTES"\n',
        encoding="utf-8",
    )
    output = subprocess.run(
        ["bash", str(probe)], capture_output=True, text=True, check=True, timeout=30
    ).stdout
    assert "entradas lidas" not in output and "detalhe" not in output
    assert "QUEBROU" in output and "voltou ao normal" in output


def test_watchdog_reschedule_can_be_disabled(tmp_path: Path) -> None:
    root = _fake_root(tmp_path)
    marker = tmp_path / "relaunched"
    fake = root / "tools" / "ci" / "retention_remote.sh"
    fake.write_text(f"#!/usr/bin/env bash\ntouch {marker}\n", encoding="utf-8")
    fake.chmod(0o755)
    run_state.record_aux(root, job="retention", status="deferred_lock")

    output = subprocess.run(
        ["bash", str(_watchdog_section(tmp_path)), str(root)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
        env={**os.environ, "STREAMWORKS_WATCHDOG_RESCHEDULE": "0"},
    ).stdout

    assert "reagendado: retention" not in output
    assert "retention adiado pelo lock" in output
    time.sleep(0.3)
    assert not marker.exists()


def test_cron_schedule_keeps_aux_jobs_out_of_the_daily_tail() -> None:
    cron = (
        Path(__file__).resolve().parents[1] / "deploy" / "docker" / "streamworks.cron"
    ).read_text(encoding="utf-8")
    entries = {
        line.split()[-4].rsplit("/", 1)[-1]: line.split()[:5]
        for line in cron.splitlines()
        if line and not line.startswith("#") and "tools/ci/" in line
    }
    # Cauda máxima medida do daily das 00:00 nos 30 dias: 05:26.
    assert entries["retention_remote.sh"][:2] == ["0", "6"]
    assert entries["source_health_remote.sh"][:2] == ["15", "6"]
    full = entries["run_full_validation_remote.sh"]
    assert (int(full[1]), int(full[0])) > (6, 15), "retenção termina antes da full"
