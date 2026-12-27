"""Ramos restantes do transcode HLS: GC, captura de stderr, VOD e espera."""

from __future__ import annotations

import io
import subprocess
import sys
from http import HTTPStatus
from pathlib import Path

import control_room_server as crs
from test_control_room_transcode import (  # noqa: F401 - fixture autouse
    Handler,
    Proc,
    Relay,
    Runtime,
    _clear_sessions,
)


def test_gc_drops_expired_sessions_without_killing_finished_processes(
    tmp_path: Path,
) -> None:
    runtime = Runtime()
    runtime.clock = crs.TRANSCODE_VOD_SESSION_TTL + crs.TRANSCODE_SESSION_TTL
    finished = Proc(returncode=0)
    crs._transcode_sessions["sem-proc"] = {"last_access": 0, "proc": None}
    crs._transcode_sessions["acabou"] = {"last_access": 0, "proc": finished}
    (tmp_path / "transcode" / "acabou").mkdir(parents=True)

    crs._gc_transcode_sessions(runtime=runtime)

    assert crs._transcode_sessions == {}
    assert finished.terminated is False
    assert not (tmp_path / "transcode" / "acabou").exists()


def test_server_shutdown_stops_the_conversion_that_is_still_running(
    tmp_path: Path,
) -> None:
    # Grupo próprio, como o ffmpeg de verdade: o sinal do servidor não chega.
    running = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True
    )
    finished = Proc(returncode=0)
    crs._transcode_sessions["tocando"] = {"proc": running}
    crs._transcode_sessions["acabou"] = {"proc": finished}
    (tmp_path / "transcode" / "tocando").mkdir(parents=True)

    try:
        crs._stop_transcode_sessions()
        assert running.poll() is not None
    finally:
        running.kill()
        running.wait()
    assert crs._transcode_sessions == {}
    assert not (tmp_path / "transcode" / "tocando").exists()


def test_transcode_process_stderr_is_drained_in_background(
    monkeypatch, tmp_path
) -> None:
    started: list[str] = []

    class SyncThread:
        # Roda o alvo na hora: o teste não depende de agendamento de threads.
        def __init__(self, *, target, args, daemon) -> None:
            assert daemon is True
            self.target, self.args = target, args

        def start(self) -> None:
            started.append("start")
            self.target(*self.args)

    pipe = io.BytesIO(b"aviso https://origem.test/segredo.ts\n")
    proc = Proc()
    proc.stderr = pipe
    proc.wait = lambda: 9
    runtime = Runtime(proc=proc)
    errors = crs.collections.deque(maxlen=4)
    monkeypatch.setattr(crs.threading, "Thread", SyncThread)

    assert (
        crs._start_transcode_process(
            ["ffmpeg", str(tmp_path / "stream.m3u8")], runtime, errors
        )
        is proc
    )

    assert started == ["start"]
    assert list(errors) == ["aviso <URL>"]
    assert pipe.closed
    assert (tmp_path / "ffmpeg.log").read_text() == "aviso <URL>\nreturncode=9\n"


def test_failed_vod_session_is_replaced_and_not_terminated_again(monkeypatch) -> None:
    runtime = Runtime(proc=Proc())
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("h264", "aac"))
    tokens = iter(["vod1", "vod2"])
    monkeypatch.setattr(crs.secrets, "token_hex", lambda _size: next(tokens))
    url = "https://vod.test/movie/1.mp4"

    first = crs._get_or_start_transcode_session(
        "/bin/ffmpeg", url, vod=True, runtime=runtime
    )
    failed = runtime.proc
    failed.returncode = 1
    runtime.proc = Proc()

    # Remux falhou (exit != 0): não é reaproveitado nem reiniciado como live;
    # nasce outra sessão e o ffmpeg morto não recebe outro terminate.
    second = crs._get_or_start_transcode_session(
        "/bin/ffmpeg", url, vod=True, runtime=runtime
    )

    assert (first, second) == ("vod1", "vod2")
    assert len(runtime.commands) == 2
    assert failed.terminated is False


class _BrokenWriter:
    def write(self, _data) -> None:
        raise BrokenPipeError

    def getvalue(self) -> bytes:
        return b""


def test_manifest_waits_for_first_segment_and_tolerates_client_gone(
    monkeypatch, tmp_path: Path
) -> None:
    playlist = tmp_path / "stream.m3u8"
    # ffmpeg já abriu a playlist, mas ainda sem segmento.
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    naps: list[float] = []

    class SlowRuntime(Runtime):
        def sleep(self, seconds):
            naps.append(seconds)
            (tmp_path / "seg_00001.ts").write_bytes(b"ts")
            playlist.write_text("#EXTM3U\n#EXTINF:2,\nseg_00001.ts\n", encoding="utf-8")

    def session(*_args, **_kwargs):
        crs._transcode_sessions["s"] = {"playlist": playlist, "proc": Proc()}
        return "s"

    monkeypatch.setattr(crs, "_get_or_start_transcode_session", session)
    handler = Handler()
    handler.wfile = _BrokenWriter()

    crs.transcode_proxy_response(
        handler,
        Relay(),
        "https://stream.test/live",
        runtime=SlowRuntime(binaries={"ffmpeg": "/bin/ffmpeg"}),
    )

    assert naps == [0.05]
    assert handler.status == HTTPStatus.OK
    assert ("Content-Type", "application/vnd.apple.mpegurl") in handler.sent_headers
