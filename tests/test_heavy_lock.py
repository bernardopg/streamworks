"""Lock global dos jobs pesados (PIPE-04): daily, full e VOD nunca se sobrepõem.

Os testes rodam ``tools/ci/heavy_lock.sh`` em processos bash de verdade, com
``flock`` sobre um arquivo temporário, como os jobs fazem nos contêineres.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "tools" / "ci" / "heavy_lock.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("flock") is None or shutil.which("bash") is None,
    reason="flock/bash ausentes",
)

# Job fictício: pega o lock, grava início e fim (relógio monotônico) e sai com
# o código do helper. ``ao_esperar`` registra o aviso de espera. Quem pega o lock
# o segura até o teste fechar a entrada do processo (``_release``).
JOB = r"""
set -u
. "$HELPER"
ao_esperar() { printf 'espera %s|%s\n' "$NAME" "$1" >>"$OUT"; }
exec 9>"$LOCK"
rc=0
heavy_lock_acquire 9 "$LOCK" "$WAIT" "$KIND" "$NAME" ao_esperar || rc=$?
if [ "$rc" -ne 0 ]; then
  printf 'pulado %s rc=%s esperou=%s dono=%s\n' "$NAME" "$rc" "$HEAVY_LOCK_WAITED" \
    "$HEAVY_LOCK_HOLDER" >>"$OUT"
  exit "$rc"
fi
printf 'inicio %s %s esperou=%s\n' "$NAME" "$(date +%s%N)" "$HEAVY_LOCK_WAITED" >>"$OUT"
read -r _ || true
printf 'fim %s %s\n' "$NAME" "$(date +%s%N)" >>"$OUT"
"""


def _job(tmp_path: Path, name: str, kind: str, wait: int) -> subprocess.Popen[str]:
    env = {
        "PATH": "/usr/bin:/bin",
        "HELPER": str(HELPER),
        "LOCK": str(tmp_path / "pipeline.lock"),
        "OUT": str(tmp_path / "eventos.log"),
        "WAIT": str(wait),
        "KIND": kind,
        "NAME": name,
    }
    return subprocess.Popen(
        ["bash", "-c", JOB], env=env, text=True, stdin=subprocess.PIPE
    )


def _release(job: subprocess.Popen[str]) -> int:
    """Encerra a tarefa do job e devolve o código de saída dele."""
    job.communicate(timeout=20)
    return job.returncode


def _events(tmp_path: Path) -> list[str]:
    return (tmp_path / "eventos.log").read_text(encoding="utf-8").splitlines()


def _wait_for(tmp_path: Path, prefix: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        log = tmp_path / "eventos.log"
        if log.is_file() and any(line.startswith(prefix) for line in _events(tmp_path)):
            return
        time.sleep(0.02)
    raise AssertionError(f"evento {prefix!r} não apareceu")


def test_two_heavy_jobs_never_overlap_and_the_second_waits(tmp_path: Path) -> None:
    first = _job(tmp_path, "daily-1", "daily", wait=0)
    _wait_for(tmp_path, "inicio daily-1")
    second = _job(tmp_path, "vod-1", "vod", wait=20)
    # O daily só termina depois que o VOD entrou na fila.
    _wait_for(tmp_path, "espera vod-1")
    assert _release(first) == 0
    assert _release(second) == 0

    events = _events(tmp_path)
    spans = {}
    for line in events:
        parts = line.split()
        if parts[0] in {"inicio", "fim"}:
            spans.setdefault(parts[1], {})[parts[0]] = int(parts[2])
    # O VOD só começa depois do fim do daily.
    assert spans["vod-1"]["inicio"] >= spans["daily-1"]["fim"]
    # Antes de esperar, o VOD avisou quem estava registrado no lock.
    waiting = [line for line in events if line.startswith("espera vod-1|")]
    assert len(waiting) == 1 and waiting[0].startswith(
        "espera vod-1|daily daily-1 desde"
    )
    started = next(line for line in events if line.startswith("inicio vod-1"))
    assert int(re.search(r"esperou=(\d+)", started).group(1)) >= 0
    # Quem pegou o lock por último fica registrado como dono.
    owner = (tmp_path / "pipeline.lock.owner").read_text(encoding="utf-8")
    assert owner.startswith("vod vod-1 desde ")


def test_busy_lock_without_wait_is_skipped_with_the_holder(tmp_path: Path) -> None:
    first = _job(tmp_path, "full-1", "full", wait=0)
    _wait_for(tmp_path, "inicio full-1")
    second = _job(tmp_path, "daily-2", "daily", wait=0)
    assert _release(second) == 75
    assert _release(first) == 0
    events = _events(tmp_path)
    skipped = [line for line in events if line.startswith("pulado daily-2")]
    assert skipped == [
        f"pulado daily-2 rc=75 esperou=0 dono={skipped[0].split('dono=')[1]}"
    ]
    assert "dono=full full-1 desde" in skipped[0]
    # Sem espera, ninguém é avisado de espera e o daily nunca começou.
    assert not any(line.startswith(("espera", "inicio daily-2")) for line in events)


def test_wait_runs_out_and_the_job_gives_up(tmp_path: Path) -> None:
    first = _job(tmp_path, "full-2", "full", wait=0)
    _wait_for(tmp_path, "inicio full-2")
    second = _job(tmp_path, "vod-2", "vod", wait=1)
    assert _release(second) == 75
    events = _events(tmp_path)
    assert any(line.startswith("espera vod-2|full full-2") for line in events)
    skipped = next(line for line in events if line.startswith("pulado vod-2"))
    assert int(re.search(r"esperou=(\d+)", skipped).group(1)) >= 1
    assert _release(first) == 0
    assert not any(line.startswith("inicio vod-2") for line in events)


def test_unregistered_holder_is_reported_as_such(tmp_path: Path) -> None:
    # Retenção e saúde de fontes usam o mesmo lock sem gravar dono.
    lock = tmp_path / "pipeline.lock"
    holder = subprocess.Popen(
        ["flock", str(lock), "sh", "-c", "echo pronto; read _ || true"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "pronto"
        job = _job(tmp_path, "daily-3", "daily", wait=0)
        assert _release(job) == 75
        assert "dono=job sem registro" in _events(tmp_path)[0]
    finally:
        holder.communicate(timeout=10)


def test_heavy_jobs_share_one_lock_through_the_helper() -> None:
    """Daily, full e VOD usam o helper sobre o mesmo arquivo de lock."""
    default = "/run/lock/streamworks-pipeline.lock"
    for name in (
        "run_pipeline_remote.sh",
        "run_full_validation_remote.sh",
        "run_vod_remote.sh",
    ):
        text = (ROOT / "tools" / "ci" / name).read_text(encoding="utf-8")
        assert '/heavy_lock.sh"' in text, name
        assert f'PIPELINE_LOCK="${{STREAMWORKS_PIPELINE_LOCK:-{default}}}"' in text, (
            name
        )
        assert re.search(r'heavy_lock_acquire 9 "\$PIPELINE_LOCK"', text), name
        assert 'exec 9>"$PIPELINE_LOCK"' in text, name
        # Quem desiste do lock registra o motivo no run-state.
        assert re.search(r"--reason (?:lock_timeout|\"\$SKIP_REASON\")", text), name
        assert "lock-wait --run-id" in text, name


# ── run-state: espera do lock visível na aba Operações ──────────────────────

sys.path.insert(0, str(ROOT / "tools" / "ci"))
import run_state  # noqa: E402


def test_run_state_marks_and_clears_the_lock_wait(tmp_path: Path) -> None:
    run_state.record_start(
        tmp_path, run_id="r1", kind="vod", preset="vod", slot="weekly-vod"
    )
    waiting = run_state.record_lock_wait(
        tmp_path, run_id="r1", holder="daily d1 desde 2026-12-10 04:00:00 -03"
    )
    assert waiting["status"] == "running"
    assert waiting["lock_wait"]["holder"].startswith("daily d1")
    latest = json.loads(
        (tmp_path / "data" / "run-state" / "latest-vod.json").read_text()
    )
    assert latest["lock_wait"]["since"]

    done = run_state.record_lock_wait(tmp_path, run_id="r1", waited_s=125)
    assert done["lock_wait"] is None and done["lock_waited_s"] == 125
    # Um novo "start" do mesmo run (o daily regrava) preserva a espera.
    again = run_state.record_start(
        tmp_path, run_id="r1", kind="vod", preset="vod", slot="weekly-vod"
    )
    assert again["lock_waited_s"] == 125


def test_giving_up_on_the_lock_clears_the_wait_and_keeps_the_reason(
    tmp_path: Path,
) -> None:
    run_state.record_start(tmp_path, run_id="r2", kind="full", preset="p", slot="s")
    run_state.record_lock_wait(tmp_path, run_id="r2", holder="vod v1")
    finished = run_state.record_finish(
        tmp_path, run_id="r2", status="skipped", exit_code=75, reason="lock_timeout"
    )
    assert finished["lock_wait"] is None and finished["reason"] == "lock_timeout"
    with pytest.raises(FileNotFoundError):
        run_state.record_lock_wait(tmp_path, run_id="sem-estado", holder="x")


def test_run_state_cli_lock_wait(tmp_path: Path) -> None:
    script = ROOT / "tools" / "ci" / "run_state.py"
    base = [sys.executable, str(script), "--root", str(tmp_path)]
    subprocess.run(
        [
            *base,
            "start",
            "--run-id",
            "r3",
            "--kind",
            "daily",
            "--preset",
            "p",
            "--slot",
            "s",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [*base, "lock-wait", "--run-id", "r3", "--holder", "full f1"],
        check=True,
        capture_output=True,
    )
    state = tmp_path / "data" / "run-state" / "run-r3.json"
    assert json.loads(state.read_text())["lock_wait"]["holder"] == "full f1"
    subprocess.run(
        [*base, "lock-wait", "--run-id", "r3", "--waited", "40"],
        check=True,
        capture_output=True,
    )
    assert json.loads(state.read_text())["lock_waited_s"] == 40


def test_run_history_shows_the_lock_wait_and_the_skip_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sys.path.insert(0, str(ROOT / "src"))
    import iptv_pipeline as pipeline

    data = tmp_path / "data"
    state = data / "run-state"
    state.mkdir(parents=True)
    # AUD-42: "running" há mais de IPTV_RUN_STALE_HOURS vira "interrupted";
    # o run à espera do lock começou há pouco.
    waiting_since = datetime.now(timezone.utc) - timedelta(hours=1)
    rows = {
        "w": {
            "status": "running",
            "kind": "vod",
            "started_at": waiting_since.isoformat(timespec="seconds"),
            "lock_wait": {"since": "2026-12-10T12:00:01+00:00", "holder": "full f1"},
        },
        "s": {
            "status": "skipped",
            "kind": "daily",
            "started_at": "2026-12-10T04:00:00+00:00",
            "reason": "lock_busy",
            # Marca velha de espera num run terminado não aparece.
            "lock_wait": {"since": "x", "holder": "y"},
        },
        "d": {
            "status": "completed",
            "kind": "full",
            "started_at": "2026-12-09T12:00:00+00:00",
            "lock_waited_s": 900,
        },
    }
    for run_id, payload in rows.items():
        (state / f"run-{run_id}.json").write_text(
            json.dumps({"run_id": run_id, **payload}), encoding="utf-8"
        )
    monkeypatch.setattr(pipeline, "DATA_DIR", data)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "CURRENT_SNAPSHOT_POINTER", tmp_path / "c.json")
    history = {row["run_id"]: row for row in pipeline.full_run_history()}
    assert history["w"]["lock_wait"] == {
        "since": "2026-12-10T12:00:01+00:00",
        "holder": "full f1",
    }
    assert history["s"]["lock_wait"] is None and history["s"]["reason"] == "lock_busy"
    assert history["d"]["lock_waited_s"] == 900 and history["d"]["reason"] is None


# ── Cadência por tipo de run ────────────────────────────────────────────────

import runtime_settings  # noqa: E402

sys.path.insert(0, str(ROOT / "tools" / "ci"))
import job_cadence  # noqa: E402


def test_cadence_defaults_match_the_versioned_timers() -> None:
    timers = ROOT / "deploy" / "systemd" / "laptop"
    for job, (calendar, is_default) in runtime_settings.job_calendars({}).items():
        assert is_default, job
        text = (timers / f"streamworks-job@{job}.timer").read_text(encoding="utf-8")
        assert f"OnCalendar={calendar}\n" in text, job


def test_cadence_choices_are_catalog_settings() -> None:
    for key, (_job, default, choices) in runtime_settings.JOB_CADENCES.items():
        setting = runtime_settings.BY_KEY[key]
        assert setting.kind == "choice" and setting.group == "Agenda"
        assert set(setting.choices) == set(choices) and default in choices
    clean, errors = runtime_settings.validate(
        {"STREAMWORKS_CADENCE_DAILY": "6h", "STREAMWORKS_CADENCE_VOD": "hourly"}
    )
    assert clean == {"STREAMWORKS_CADENCE_DAILY": "6h"}
    assert "STREAMWORKS_CADENCE_VOD" in errors
    # Valor estragado vindo do .env cai no padrão, nunca num timer sem horário.
    calendars = runtime_settings.job_calendars({"STREAMWORKS_CADENCE_FULL": "x"})
    assert calendars["full"] == ("Wed *-*-* 12:00", True)


def test_job_cadence_writes_and_removes_timer_drop_ins(tmp_path: Path) -> None:
    config = tmp_path / "config"
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comentário\n"
        f"STREAMWORKS_CONFIG_DIR='{config}'\n"
        'STREAMWORKS_CADENCE_DAILY="12h"\n'
        "SEM_IGUAL\n",
        encoding="utf-8",
    )
    units = tmp_path / "units"
    # A UI vence o .env: daily 6h; VOD duas vezes por semana.
    runtime_settings.save(
        config,
        {"STREAMWORKS_CADENCE_DAILY": "6h", "STREAMWORKS_CADENCE_VOD": "twice-weekly"},
    )
    env = job_cadence.read_env(env_file)
    assert job_cadence.apply(env, units) == [
        "daily: *-*-* 04,10,16,22:00",
        "vod: Sun,Thu *-*-* 12:00",
    ]
    daily = units / "streamworks-job@daily.timer.d" / "cadence.conf"
    assert "OnCalendar=\nOnCalendar=*-*-* 04,10,16,22:00\n" in daily.read_text()
    assert not (units / "streamworks-job@full.timer.d").exists()
    # Sem mudança, nada é regravado nem recarregado.
    assert job_cadence.apply(env, units) == []
    # De volta ao padrão: o drop-in sai e vale o .timer versionado.
    runtime_settings.save(config, {"STREAMWORKS_CADENCE_DAILY": "24h"})
    env.pop("STREAMWORKS_CADENCE_DAILY")
    assert job_cadence.apply(env, units) == [
        "daily: horário padrão (*-*-* 04:00)",
        "vod: horário padrão (Sun *-*-* 12:00)",
    ]
    assert not daily.exists()
    assert job_cadence.read_env(tmp_path / "sem.env") == {}


def test_job_cadence_cli_reloads_only_on_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("STREAMWORKS_CADENCE_FULL=twice-weekly\n", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(cmd, check):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(job_cadence.subprocess, "run", fake_run)
    args = ["--env", str(env_file), "--unit-dir", str(tmp_path / "u")]
    assert job_cadence.main(args) == 0
    assert calls == [["systemctl", "--user", "daemon-reload"]]
    assert "cadência: full: Wed,Sat *-*-* 12:00" in capsys.readouterr().out
    assert job_cadence.main(args) == 0 and len(calls) == 1
    assert (
        job_cadence.main([*args[:2], "--unit-dir", str(tmp_path / "v"), "--no-reload"])
        == 0
    )
    assert len(calls) == 1


def test_laptop_job_syncs_cadence_before_the_schedule() -> None:
    text = (ROOT / "tools" / "ci" / "laptop_job.sh").read_text(encoding="utf-8")
    assert text.index("\nsync_cadence\n") < text.index("\nwrite_schedule\n")


def test_daily_waits_for_the_heavy_lock_by_default() -> None:
    """AUD-11: o daily espera o lock; antes saía na hora e perdia um dia."""
    text = (ROOT / "tools" / "ci" / "run_pipeline_remote.sh").read_text(
        encoding="utf-8"
    )
    assert 'STREAMWORKS_DAILY_LOCK_WAIT="${STREAMWORKS_DAILY_LOCK_WAIT:-21600}"' in text
    assert "DAILY_LOCK_WAIT:-0" not in text
    # A espera é definida antes de o lock ser pedido.
    assert text.index(":-21600}") < text.index('heavy_lock_acquire 9 "$PIPELINE_LOCK"')


def test_sunday_backup_runs_before_the_weekly_vod() -> None:
    """AUD-35: backup das 14:00 estourava a espera de 4 h atrás do VOD."""
    timers = ROOT / "deploy" / "systemd" / "laptop"

    def calendar(name: str) -> str:
        text = (timers / f"streamworks-job@{name}.timer").read_text(encoding="utf-8")
        return next(
            line.split("=", 1)[1]
            for line in text.splitlines()
            if line.startswith("OnCalendar=")
        )

    backup, vod = calendar("backup"), calendar("vod")
    assert backup.startswith("Sun ") and vod.startswith("Sun ")
    assert backup.split()[-1] < vod.split()[-1]


def test_container_cron_is_opt_in() -> None:
    """AUD-34: ``docker compose up -d`` sem override não sobe o cron."""
    import yaml

    compose = yaml.safe_load(
        (ROOT / "deploy" / "docker" / "compose.yml").read_text(encoding="utf-8")
    )
    assert compose["services"]["scheduler"]["profiles"] == ["container-cron"]
