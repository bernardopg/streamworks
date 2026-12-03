"""Ramos restantes do ciclo de vida dos jobs do Control Room."""

from __future__ import annotations

import json
import time
from pathlib import Path

import control_room_server as crs
from test_control_room_jobs import (  # noqa: F401 - fixture autouse
    Proc,
    _reset_job_state,
)


class _StubbornProc(Proc):
    """Ignora os ``wait`` (timeout) e só encerra depois de ``exits_after`` waits."""

    def __init__(self, exits_after: int | None) -> None:
        super().__init__()
        self.waits = 0
        self.exits_after = exits_after

    def wait(self, timeout=None):
        self.waits += 1
        if self.exits_after is not None and self.waits >= self.exits_after:
            self.returncode = 0
        raise crs.subprocess.TimeoutExpired(cmd="job", timeout=timeout)


def _record_signals(monkeypatch) -> list[int]:
    sent: list[int] = []
    monkeypatch.setattr(
        crs, "_signal_job_group", lambda _p, signum: sent.append(signum)
    )
    return sent


def test_terminate_stops_escalating_when_job_exits_after_sigint(monkeypatch) -> None:
    # O wait estoura o prazo, mas o processo terminou logo em seguida: não há
    # motivo para mandar SIGTERM a um PID que pode já ter sido reciclado.
    proc = _StubbornProc(exits_after=1)
    crs._update_proc = proc
    sent = _record_signals(monkeypatch)

    crs._terminate_current_job()

    assert sent == [crs.signal.SIGINT]


def test_terminate_stops_escalating_when_job_exits_after_sigterm(monkeypatch) -> None:
    proc = _StubbornProc(exits_after=2)
    crs._update_proc = proc
    sent = _record_signals(monkeypatch)

    crs._terminate_current_job()

    assert sent == [crs.signal.SIGINT, crs.signal.SIGTERM]
    assert proc.killed is False


def test_terminate_kills_directly_outside_posix(monkeypatch) -> None:
    proc = _StubbornProc(exits_after=None)
    crs._update_proc = proc
    sent = _record_signals(monkeypatch)
    monkeypatch.setattr(crs.os, "name", "nt")

    crs._terminate_current_job()

    assert sent == [crs.signal.SIGINT, crs.signal.SIGTERM]
    assert proc.killed is True
    assert "[error] job forçado a encerrar" in crs._update_state["log"]


def test_job_reader_failure_marks_the_job_as_failed(monkeypatch) -> None:
    def broken_output():
        yield "primeira\n"
        raise ValueError("decodificação")

    proc = Proc()
    proc.stdout = broken_output()
    monkeypatch.setattr(crs.subprocess, "Popen", lambda *_a, **_k: proc)

    ok, _message, _job = crs._start_pipeline_cmd(["cmd"], "daily")
    deadline = time.time() + 2
    while crs._update_state["running"] and time.time() < deadline:
        time.sleep(0.01)

    assert ok is True
    assert crs._update_state["running"] is False
    assert crs._update_state["exitcode"] == -1
    assert crs._update_state["log"] == ["primeira", "[error] daily: decodificação"]
    assert crs._update_proc is None


def test_tor_preset_ignores_a_proxy_setting_that_is_not_an_object(
    monkeypatch, tmp_path: Path
) -> None:
    (tmp_path / "gui_settings.json").write_text(
        json.dumps({"proxy": "socks5://127.0.0.1:9050"}), encoding="utf-8"
    )
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    monkeypatch.delenv("ALL_PROXY", raising=False)
    monkeypatch.delenv("all_proxy", raising=False)

    env, error = crs._tor_proxy_environment()

    assert env == {}
    assert error is not None and "SOCKS" in error


def test_non_tor_validate_runs_without_proxy_overrides(monkeypatch) -> None:
    received: list[dict] = []
    monkeypatch.setattr(crs, "_streamworks_command", lambda *args: ["cmd", *args])
    monkeypatch.setattr(
        crs,
        "_tor_proxy_environment",
        lambda: (_ for _ in ()).throw(AssertionError("só o preset tor lê o proxy")),
    )
    monkeypatch.setattr(
        crs,
        "_start_pipeline_cmd",
        lambda *args, **kwargs: received.append(kwargs) or (True, "ok", "job"),
    )

    assert crs._start_validate("fast") == (True, "ok", "job")
    assert received[0]["env_overrides"] is None
    assert received[0]["kind"] == "validate"
