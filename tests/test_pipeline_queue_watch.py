"""Sinal HTTP de pedidos do host, sem acesso ao systemd real."""

import subprocess
import sys
import time
import threading
from pathlib import Path

import pytest
import control_room_server as crs
from test_control_room_http_contracts import payload, request, server_for

ROUTE = "/internal/pipeline-queue"
SCRIPT = Path(__file__).resolve().parents[1] / "tools/ci/pipeline_queue_watch.py"
# O vigia inteiro, com as pausas entre consultas 50× mais curtas.
FAST_SLEEP = """
import runpy, sys, time
pause = time.sleep
time.sleep = lambda seconds: pause(seconds / 50)
runpy.run_path(sys.argv[1], run_name="__main__")
"""


@pytest.fixture
def pending(tmp_path, monkeypatch):
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_control_token", lambda: "synthetic")
    monkeypatch.setattr(crs, "CONTROL_TOKEN", "synthetic")
    directory = tmp_path / "pipeline-queue/pending"
    directory.mkdir(parents=True)
    return directory


def test_signal_is_private_and_opaque(pending):
    with server_for() as (port, _):
        assert request(port, "GET", ROUTE)[0] == 401

        def read():
            status, headers, body = request(port, "GET", ROUTE, token=True)
            assert status == 200 and headers["Cache-Control"] == "no-store"
            assert b"private" not in body
            return payload(body)

        (pending / "private.json.tmp").touch()
        assert read()["count"] == 0
        job = pending / "private.json"
        job.write_text("private")
        first = read()
        assert set(first) == {"revision", "count"} and first["count"] == 1
        assert read() == first
        job.rename(pending / "other.json")
        assert read()["revision"] != first["revision"]


def test_watch_triggers_heartbeat(pending, tmp_path, monkeypatch):
    ready = threading.Event()
    reads = []
    original = crs._queue_signal

    def signal():
        result = original()
        reads.append(result)
        ready.set()
        return result

    monkeypatch.setattr(crs, "_queue_signal", signal)
    fake = tmp_path / "systemctl"
    fake.write_text(
        '#!/bin/sh\ntest -z "$IPTV_CONTROL_TOKEN" || exit 1\necho "$@" >> calls\n'
    )
    fake.chmod(0o700)
    calls = tmp_path / "calls"
    with server_for() as (port, _):
        with subprocess.Popen(
            [sys.executable, "-c", FAST_SLEEP, str(SCRIPT)],
            cwd=tmp_path,
            env={
                "PATH": str(tmp_path),
                "IPTV_CONTROL_TOKEN": "synthetic",
                "STREAMWORKS_QUEUE_URL": f"http://127.0.0.1:{port}",
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as proc:
            try:
                assert ready.wait(5)
                start = time.monotonic()
                (pending / "job.json").touch()
                while (
                    not calls.exists()
                    and time.monotonic() - start < 30
                    and proc.poll() is None
                ):
                    time.sleep(0.02)
                elapsed = time.monotonic() - start
                print(f"pedido até systemctl: {elapsed:.3f}s")
                assert elapsed < 30
                # Mais três consultas com o mesmo pedido não o disparam de novo.
                seen = len(reads)
                while len(reads) < seen + 3 and time.monotonic() - start < 30:
                    time.sleep(0.02)
                assert len(reads) >= seen + 3
                assert calls.read_text().splitlines() == [
                    "--user start streamworks-job@heartbeat.service"
                ]
            finally:
                proc.terminate()
                assert b"synthetic" not in proc.communicate(timeout=3)[0]


def test_busy_waiters_do_not_block_immediate_reads(pending, monkeypatch):
    monkeypatch.setattr(crs, "_QUEUE_WAITERS", threading.BoundedSemaphore(0))
    with server_for() as (port, _):
        assert request(port, "GET", ROUTE + "?wait=1", token=True)[0] == 503
        assert request(port, "GET", ROUTE, token=True)[0] == 200


def test_disabled_and_backoff(monkeypatch, capsys):
    import importlib

    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    watch = importlib.import_module("pipeline_queue_watch")
    monkeypatch.delenv("STREAMWORKS_QUEUE_URL", raising=False)
    assert watch.main() is None
    monkeypatch.setenv("STREAMWORKS_QUEUE_URL", "https://control.invalid")
    monkeypatch.setenv("IPTV_CONTROL_TOKEN", "synthetic")
    delays = []

    def fail(url, token):
        raise OSError(token)

    def sleep(seconds):
        delays.append(seconds)
        if len(delays) == 7:
            raise SystemExit

    monkeypatch.setattr(watch, "poll", fail)
    from types import SimpleNamespace

    monkeypatch.setattr(watch, "time", SimpleNamespace(sleep=sleep))
    with pytest.raises(SystemExit):
        watch.main()
    assert delays == [2, 4, 8, 16, 32, 60, 60]
    assert "synthetic" not in capsys.readouterr().err
