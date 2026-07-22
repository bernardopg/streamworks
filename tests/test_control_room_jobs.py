"""Lifecycle dos jobs iniciados pela API do Control Room."""

from __future__ import annotations

import time
from http import HTTPStatus
from pathlib import Path

import pytest

import control_room_server as crs


class Proc:
    def __init__(self, *, pid=321, returncode=None, lines=None, wait_error=None):
        self.pid = pid
        self.returncode = returncode
        self.stdout = list(lines or [])
        self.wait_error = wait_error
        self.signals = []
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.wait_error:
            error = self.wait_error
            self.wait_error = None
            raise error
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def send_signal(self, signum):
        self.signals.append(signum)

    def kill(self):
        self.killed = True
        self.returncode = -9


@pytest.fixture(autouse=True)
def _reset_job_state():
    crs._server_shutting_down.clear()
    with crs._update_lock:
        crs._update_proc = None
        crs._update_state.update(
            {
                "running": False,
                "started": None,
                "preset": None,
                "kind": None,
                "command": None,
                "job_id": None,
                "cancelled": False,
                "log": [],
                "exitcode": None,
            }
        )
    yield
    crs._server_shutting_down.clear()
    with crs._update_lock:
        crs._update_proc = None
        crs._update_state["running"] = False


def test_playlist_status_and_streamworks_missing(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    status = crs._playlist_status_data()
    assert status["functional_exists"] is False and status["age_seconds"] == -1
    functional = tmp_path / "functional.m3u"
    functional.write_text("#EXTM3U\n", encoding="utf-8")
    status = crs._playlist_status_data()
    assert status["functional_exists"] is True and status["age_seconds"] >= 0

    monkeypatch.setattr(crs, "ROOT", tmp_path)
    with pytest.raises(FileNotFoundError, match="entry point"):
        crs._streamworks_command("validate")


def test_job_log_is_bounded() -> None:
    for index in range(8):
        crs._append_job_log(str(index), limit=3)
    assert crs._update_state["log"] == ["5", "6", "7"]


def test_start_validate_maps_missing_entrypoint_and_tor_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        crs,
        "_streamworks_command",
        lambda *_args: (_ for _ in ()).throw(FileNotFoundError("sumiu")),
    )
    assert crs._start_validate("fast") == (False, "sumiu", None)

    monkeypatch.setattr(crs, "_streamworks_command", lambda *_args: ["cmd"])
    monkeypatch.setattr(crs, "_tor_proxy_environment", lambda: ({}, "proxy ausente"))
    assert crs._start_validate("tor") == (False, "proxy ausente", None)

    received = []
    monkeypatch.setattr(
        crs, "_tor_proxy_environment", lambda: ({"ALL_PROXY": "x"}, None)
    )
    monkeypatch.setattr(
        crs,
        "_start_pipeline_cmd",
        lambda *args, **kwargs: received.append((args, kwargs)) or (True, "ok", "job"),
    )
    assert crs._start_validate("tor") == (True, "ok", "job")
    assert received[0][1]["env_overrides"] == {"ALL_PROXY": "x"}


def test_start_pipeline_rejects_shutdown_busy_and_spawn_failure(monkeypatch) -> None:
    crs._server_shutting_down.set()
    assert crs._start_pipeline_cmd(["cmd"], "x") == (
        False,
        "Servidor está encerrando",
        None,
    )
    crs._server_shutting_down.clear()
    crs._update_state["running"] = True
    assert crs._start_pipeline_cmd(["cmd"], "x") == (
        False,
        "Outra operação já está em andamento",
        None,
    )
    crs._update_state["running"] = False
    monkeypatch.setattr(
        crs.subprocess,
        "Popen",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("sem recursos")),
    )
    ok, message, job_id = crs._start_pipeline_cmd(["cmd"], "x")
    assert ok is False and "sem recursos" in message and job_id is None
    assert crs._update_state["exitcode"] == -1


def test_start_pipeline_collects_output_and_environment(monkeypatch) -> None:
    proc = Proc(lines=["linha 1\n", "\n", "linha 2\n"])
    captured = []

    def popen(command, **kwargs):
        captured.append((command, kwargs))
        return proc

    monkeypatch.setattr(crs.subprocess, "Popen", popen)
    ok, message, job_id = crs._start_pipeline_cmd(
        ["cmd", "arg"],
        "update",
        state_label="daily",
        env_overrides={"CUSTOM": "yes"},
    )
    assert ok is True and message == "update iniciado" and job_id
    deadline = time.time() + 2
    while crs._update_state["running"] and time.time() < deadline:
        time.sleep(0.01)
    assert crs._update_state["log"] == ["linha 1", "linha 2"]
    assert crs._update_state["exitcode"] == 0
    assert captured[0][1]["env"]["CUSTOM"] == "yes"
    assert captured[0][1]["start_new_session"] == (crs.os.name == "posix")


def test_signal_job_group_completed_nonposix_mismatch_and_posix(monkeypatch) -> None:
    complete = Proc(returncode=0)
    crs._signal_job_group(complete, crs.signal.SIGINT)
    assert complete.signals == []

    running = Proc()
    monkeypatch.setattr(crs.os, "name", "nt")
    crs._signal_job_group(running, crs.signal.SIGINT)
    assert running.signals == [crs.signal.SIGINT]

    monkeypatch.setattr(crs.os, "name", "posix")
    monkeypatch.setattr(crs.os, "getpgid", lambda _pid: 999)
    with pytest.raises(RuntimeError, match="grupo inesperado"):
        crs._signal_job_group(running, crs.signal.SIGTERM)
    killed = []
    monkeypatch.setattr(crs.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(
        crs.os, "killpg", lambda pgid, signum: killed.append((pgid, signum))
    )
    crs._signal_job_group(running, crs.signal.SIGTERM)
    assert killed == [(running.pid, crs.signal.SIGTERM)]


def test_cancel_job_validation_and_signal_failure(monkeypatch) -> None:
    assert crs._cancel_current_job("")[2] == HTTPStatus.BAD_REQUEST
    assert crs._cancel_current_job("job")[2] == HTTPStatus.CONFLICT
    proc = Proc()
    crs._update_proc = proc
    crs._update_state.update({"running": True, "job_id": "new"})
    assert crs._cancel_current_job("old")[2] == HTTPStatus.CONFLICT
    proc.returncode = 0
    assert crs._cancel_current_job("new")[1] == "A operação já foi finalizada"
    proc.returncode = None
    monkeypatch.setattr(
        crs,
        "_signal_job_group",
        lambda *_a: (_ for _ in ()).throw(OSError("falha")),
    )
    result = crs._cancel_current_job("new")
    assert result[2] == HTTPStatus.INTERNAL_SERVER_ERROR
    assert crs._update_state["cancelled"] is False
