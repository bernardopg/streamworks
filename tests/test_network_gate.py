"""OPS-08: o job do notebook espera a rede e não gasta o plano do celular."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / "tools" / "ci"
sys.path.insert(0, str(CI))
import network_gate as gate  # noqa: E402

HOME = '[{"dev":"wlan0","gateway":"192.0.2.1","metric":100}]'
IPHONE = f'[{{"dev":"wlan0","gateway":"{gate.IPHONE_GATEWAY}","metric":100}}]'


def _tools(route: str, state: str):
    def output(command: list[str]) -> str:
        return route if command[0] == "ip" else state + "\n"

    return output


@pytest.mark.parametrize(
    ("route", "state", "expected"),
    [
        (HOME, "no (guessed)", False),
        (HOME, "yes", True),
        (HOME, "yes (guessed)", True),
        (HOME, "", False),
        # O NetworkManager não reconhece o ponto de acesso do iPhone.
        (IPHONE, "no (guessed)", True),
        (IPHONE, "unknown", True),
        # "no" sem palpite foi a pessoa que marcou.
        (IPHONE, "no", False),
        ("[]", "yes", False),
        ("quebrado", "yes", False),
        ("", "yes", False),
    ],
)
def test_metered_connection(route: str, state: str, expected: bool) -> None:
    assert gate.metered(_tools(route, state)) is expected


def test_default_route_uses_the_lowest_metric() -> None:
    routes = json.dumps(
        [
            {"dev": "wlan0", "gateway": gate.IPHONE_GATEWAY, "metric": 600},
            {"dev": "eth0", "gateway": "192.0.2.1", "metric": 100},
        ]
    )
    assert gate.default_route(_tools(routes, "")) == ("eth0", "192.0.2.1")


def test_output_of_a_missing_or_failing_tool_is_empty() -> None:
    assert gate._output(["comando-que-nao-existe"]) == ""
    assert gate._output(["false"]) == ""
    assert gate._output(["echo", "ok"]) == "ok\n"


def test_online_needs_one_probe() -> None:
    class Socket:
        def close(self) -> None:
            pass

    seen: list[str] = []

    def connect(address, timeout):
        seen.append(address[0])
        if len(seen) == 1:
            raise OSError("sem rota")
        return Socket()

    def refuse(address, timeout):
        raise OSError("sem DNS")

    assert gate.online(connect) is True
    assert seen == [host for host, _port in gate.PROBES]
    assert gate.online(refuse) is False


def test_wait_online_gives_up_at_the_deadline() -> None:
    now = [0.0]
    answers = iter([False, False, True])

    def sleep(seconds: float) -> None:
        now[0] += seconds

    options = {"clock": lambda: now[0], "sleep": sleep}
    assert gate.wait_online(60, check=lambda: next(answers), **options)
    assert now[0] == 2 * gate.POLL_SECONDS
    assert not gate.wait_online(20, check=lambda: False, **options)
    assert now[0] == 2 * gate.POLL_SECONDS + 20


@pytest.fixture
def network(monkeypatch):
    """Rede controlada: metered e online respondem o que o teste mandar."""
    state = {"metered": False, "online": True}
    monkeypatch.delenv("STREAMWORKS_ALLOW_METERED", raising=False)
    monkeypatch.setattr(gate, "metered", lambda: state["metered"])
    monkeypatch.setattr(gate, "online", lambda: state["online"])
    monkeypatch.setattr(gate, "wait_online", lambda seconds: state["online"])
    return state


def test_deferred_job_comes_back_with_the_network(tmp_path, network, capsys) -> None:
    folder = tmp_path / "network-deferred"
    base = ["--state", str(folder)]
    network["metered"] = True
    assert gate.main([*base, "gate", "guide"]) == gate.DEFERRED
    assert gate.main([*base, "gate", "daily"]) == gate.DEFERRED
    assert "job daily adiado: conexão limitada" in capsys.readouterr().err
    marker = folder / "daily.json"
    first = json.loads(marker.read_text(encoding="utf-8"))
    marker.write_text(
        json.dumps({**first, "since": "2026-12-28T07:00:00+00:00"}), encoding="utf-8"
    )

    # Ainda no celular, e depois sem rede nenhuma: nada volta.
    assert gate.main([*base, "resume"]) == 0
    network.update(metered=False, online=False)
    assert gate.main([*base, "resume"]) == 0
    assert capsys.readouterr().out == ""
    assert gate.main([*base, "gate", "daily", "--wait", "0"]) == gate.DEFERRED
    again = json.loads(marker.read_text(encoding="utf-8"))
    assert again["reason"] == "sem internet"
    assert again["since"] == "2026-12-28T07:00:00+00:00"

    network["online"] = True
    assert gate.main([*base, "resume"]) == 0
    assert capsys.readouterr().out.split() == ["daily", "guide"]
    # Só o job que passou no porteiro deixa de estar adiado.
    assert gate.main([*base, "gate", "daily"]) == 0
    assert gate.resume(folder) == ["guide"]


def test_phone_network_that_arrives_during_the_wait(
    tmp_path, network, monkeypatch
) -> None:
    def arrives(seconds: float) -> bool:
        network["metered"] = True
        return True

    monkeypatch.setattr(gate, "wait_online", arrives)
    assert gate.gate(tmp_path, "daily", 180) == gate.DEFERRED


def test_disk_jobs_and_explicit_permission_pass(tmp_path, network, monkeypatch) -> None:
    network.update(metered=True, online=False)
    for job in ("retention", "backup", "watchdog", "host-block", "publish"):
        assert gate.gate(tmp_path, job, 0) == 0
    assert list(tmp_path.iterdir()) == []

    network["online"] = True
    monkeypatch.setenv("STREAMWORKS_ALLOW_METERED", "1")
    assert gate.gate(tmp_path, "daily", 0) == 0


# ── laptop_job.sh de verdade, com systemctl, docker e porteiro falsos ────────


def _job(tmp_path: Path, gate_body: str, job: str) -> tuple[int, str, str]:
    repo = tmp_path / "repo"
    ci = repo / "tools" / "ci"
    ci.mkdir(parents=True)
    script = ci / "laptop_job.sh"
    script.write_text((CI / "laptop_job.sh").read_text(encoding="utf-8"), "utf-8")
    calls = tmp_path / "calls"
    calls.touch()
    (ci / "publish_to_host.sh").write_text(
        f'#!/usr/bin/env bash\necho "publish $*" >> {calls}\n', encoding="utf-8"
    )
    (ci / "publish_to_host.sh").chmod(0o755)
    for name in ("job_cadence.py", "schedule_snapshot.py", "run_state.py"):
        (ci / name).write_text("", encoding="utf-8")
    (ci / "network_gate.py").write_text(gate_body, encoding="utf-8")
    data = tmp_path / "data"
    (data / "run-state").mkdir(parents=True)
    env_file = repo / "deploy" / "docker" / ".env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text(f"STREAMWORKS_DATA_DIR={data}\n", encoding="utf-8")
    (repo / ".revision").write_text("a" * 40, encoding="utf-8")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("systemctl", "docker"):
        (bindir / name).write_text(
            f'#!/usr/bin/env bash\necho "{name} $*" >> {calls}\n', encoding="utf-8"
        )
        (bindir / name).chmod(0o755)
    result = subprocess.run(
        ["bash", str(script), job],
        env={
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "STREAMWORKS_FROM_MAIN": "a" * 40,
            "XDG_RUNTIME_DIR": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, calls.read_text(encoding="utf-8"), result.stderr


def test_deferred_job_stops_before_the_image_and_is_not_a_failure(tmp_path) -> None:
    code, calls, _err = _job(tmp_path, "raise SystemExit(75)", "daily")
    assert code == 0
    assert "docker" not in calls and "publish" not in calls


def test_broken_gate_never_stops_the_job(tmp_path) -> None:
    code, calls, err = _job(tmp_path, "raise SystemExit(1)", "daily")
    assert code == 0, err
    assert "run_pipeline_remote.sh" in calls


def test_heartbeat_restarts_the_deferred_units_and_publishes(tmp_path) -> None:
    code, calls, err = _job(tmp_path, 'print("daily\\nguide")', "heartbeat")
    assert code == 0, err
    lines = [line for line in calls.splitlines() if "list-timers" not in line]
    assert lines == [
        "systemctl --user start --no-block streamworks-job@daily.service",
        "systemctl --user start --no-block streamworks-job@guide.service",
        "publish --heartbeat",
    ]
