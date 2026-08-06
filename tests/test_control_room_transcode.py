"""Probe HTTP e sessões de transcode exercitados sem rede ou FFmpeg reais."""

from __future__ import annotations

import io
import socket
import subprocess
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

import control_room_server as crs


class Handler:
    def __init__(self):
        self.wfile = io.BytesIO()
        self.headers = {}
        self.status = None
        self.sent_headers = []
        self.error = None

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.sent_headers.append((key, value))

    def end_headers(self):
        return None

    def send_error(self, status, message=""):
        self.status = status
        self.error = (status, message)


class Relay:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.remembered = []

    def is_allowed(self, _url):
        return self.allowed

    def remember(self, url):
        self.remembered.append(url)


class Response:
    status = 206

    def __init__(self, final="https://final.test/live", content_type="video/mp2t"):
        self.final = final
        self.headers = {"Content-Type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def geturl(self):
        return self.final


class Proc:
    def __init__(self, returncode=None):
        self.returncode = returncode
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True


class Runtime:
    def __init__(self, *, binaries=None, responses=None, runs=None, proc=None):
        self.binaries = binaries or {}
        self.responses = list(responses or [])
        self.runs = list(runs or [])
        self.proc = proc or Proc()
        self.commands = []
        self.clock = 100.0
        self.step = 0.1

    def find_binary(self, name):
        return self.binaries.get(name)

    def open_url(self, _request, *, timeout):
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def run(self, argv, **kwargs):
        self.commands.append((argv, kwargs))
        result = self.runs.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def popen(self, argv, **kwargs):
        self.commands.append((argv, kwargs))
        return self.proc

    def now(self):
        self.clock += self.step
        return self.clock

    def sleep(self, _seconds):
        return None


@pytest.fixture(autouse=True)
def _clear_sessions(monkeypatch, tmp_path):
    crs._transcode_sessions.clear()
    monkeypatch.setattr(crs, "TRANSCODE_HLS_DIR", tmp_path / "transcode")
    yield
    crs._transcode_sessions.clear()


def test_probe_success_http_error_and_forbidden() -> None:
    handler = Handler()
    relay = Relay(False)
    crs.stream_probe_response(handler, relay, "https://stream.test", runtime=Runtime())
    assert handler.status == HTTPStatus.FORBIDDEN

    handler = Handler()
    relay = Relay()
    runtime = Runtime(responses=[Response()])
    crs.stream_probe_response(handler, relay, "https://stream.test", runtime=runtime)
    assert handler.status == HTTPStatus.OK
    assert b'"status": 206' in handler.wfile.getvalue()
    assert relay.remembered == ["https://final.test/live"]

    handler = Handler()
    error = HTTPError("https://stream.test", 404, "not found", {}, None)
    crs.stream_probe_response(
        handler, Relay(), "https://stream.test", runtime=Runtime(responses=[error])
    )
    assert b'"status": 404' in handler.wfile.getvalue()


def test_probe_curl_fallback_success_and_failure_codes() -> None:
    curl_result = SimpleNamespace(
        stdout="200\napplication/vnd.apple.mpegurl\nhttps://final.test/master.m3u8\n"
    )
    runtime = Runtime(
        binaries={"curl": "/bin/curl"},
        responses=[URLError(socket.gaierror("dns"))],
        runs=[curl_result],
    )
    handler, relay = Handler(), Relay()
    crs.stream_probe_response(handler, relay, "https://stream.test", runtime=runtime)
    assert b'"ok": true' in handler.wfile.getvalue()
    assert relay.remembered == ["https://final.test/master.m3u8"]

    runtime = Runtime(
        binaries={"curl": "/bin/curl"},
        responses=[TimeoutError("slow")],
        runs=[subprocess.TimeoutExpired("curl", 2)],
    )
    handler = Handler()
    crs.stream_probe_response(handler, Relay(), "https://stream.test", runtime=runtime)
    assert b'"errorCode": "network"' in handler.wfile.getvalue()


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (URLError(socket.gaierror("dns")), "dns"),
        (URLError(ConnectionRefusedError()), "refused"),
        (URLError(ConnectionResetError()), "reset"),
        (TimeoutError(), "timeout"),
        (ValueError("certificate verify failed"), "tls"),
        (OSError("other"), "network"),
    ],
)
def test_probe_error_classification(error, code) -> None:
    assert crs._probe_error_code(error) == code


def test_probe_codecs_missing_success_and_partial_failure() -> None:
    assert crs._probe_codecs("ffmpeg", "url", runtime=Runtime()) == ("", "")
    runtime = Runtime(
        binaries={"ffprobe": "/bin/ffprobe"},
        runs=[SimpleNamespace(stdout="HEVC\n"), SimpleNamespace(stdout="AAC\n")],
    )
    assert crs._probe_codecs("ffmpeg", "url", runtime=runtime) == ("hevc", "aac")
    runtime = Runtime(
        binaries={"ffprobe": "/bin/ffprobe"},
        runs=[OSError("video"), SimpleNamespace(stdout="MP3\n")],
    )
    assert crs._probe_codecs("ffmpeg", "url", runtime=runtime) == ("", "mp3")


def test_transcode_session_create_reuse_and_gc(monkeypatch, tmp_path: Path) -> None:
    runtime = Runtime(proc=Proc())
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("hevc", "mp3"))
    monkeypatch.setattr(crs.secrets, "token_hex", lambda _size: "session1")
    sid = crs._get_or_start_transcode_session(
        "/bin/ffmpeg", "https://stream.test/live", runtime=runtime
    )
    assert sid == "session1"
    command = runtime.commands[0][0]
    assert "libx264" in command and "aac" in command
    # Input MPEG-TS corrompido: flags de tolerância devem preceder o -i.
    i_pos = command.index("-i")
    assert command[i_pos - 4] == "-fflags"
    assert "+discardcorrupt" in command[i_pos - 3]
    assert "+genpts" in command[i_pos - 3]
    assert command[i_pos - 2] == "-err_detect"
    assert command[i_pos - 1] == "ignore_err"
    assert (
        crs._get_or_start_transcode_session(
            "/bin/ffmpeg", "https://stream.test/live", runtime=runtime
        )
        == sid
    )

    session_dir = tmp_path / "transcode/session1"
    runtime.clock += crs.TRANSCODE_SESSION_TTL + 10
    crs._gc_transcode_sessions(runtime=runtime)
    assert runtime.proc.terminated is True
    assert sid not in crs._transcode_sessions
    assert not session_dir.exists()


def test_transcode_proxy_missing_ffmpeg_lost_dead_success_and_timeout(
    monkeypatch, tmp_path: Path
) -> None:
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(False), "url", runtime=Runtime())
    assert handler.status == HTTPStatus.FORBIDDEN

    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), "url", runtime=Runtime())
    assert handler.status == HTTPStatus.NOT_IMPLEMENTED

    runtime = Runtime(binaries={"ffmpeg": "/bin/ffmpeg"})
    monkeypatch.setattr(
        crs, "_get_or_start_transcode_session", lambda *_a, **_k: "lost"
    )
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), "url", runtime=runtime)
    assert handler.status == HTTPStatus.INTERNAL_SERVER_ERROR

    playlist = tmp_path / "stream.m3u8"
    proc = Proc(returncode=1)

    def dead_session(*_args, **_kwargs):
        crs._transcode_sessions["dead"] = {"playlist": playlist, "proc": proc}
        return "dead"

    monkeypatch.setattr(crs, "_get_or_start_transcode_session", dead_session)
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), "url", runtime=runtime)
    assert handler.status == HTTPStatus.BAD_GATEWAY

    playlist.write_text(
        "#EXTM3U\n#EXTINF:2,\nseg_00001.ts\nother.ts\n", encoding="utf-8"
    )

    def live_session(*_args, **_kwargs):
        crs._transcode_sessions["live"] = {"playlist": playlist, "proc": Proc()}
        return "live"

    monkeypatch.setattr(crs, "_get_or_start_transcode_session", live_session)
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), "url", runtime=runtime)
    assert handler.status == HTTPStatus.OK
    assert b"/stream-seg?id=live&i=00001" in handler.wfile.getvalue()
    assert b"other.ts" in handler.wfile.getvalue()

    playlist.unlink()
    runtime.step = 25
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), "url", runtime=runtime)
    assert handler.status == HTTPStatus.GATEWAY_TIMEOUT


def test_transcode_segment_missing_unavailable_and_success(tmp_path: Path) -> None:
    handler = Handler()
    crs.transcode_segment_response(handler, "missing", "00001", runtime=Runtime())
    assert handler.error == (HTTPStatus.NOT_FOUND, "sessao expirada")

    session_dir = tmp_path / "session"
    session_dir.mkdir()
    crs._transcode_sessions["sid"] = {"dir": session_dir}
    runtime = Runtime()
    runtime.step = 5
    handler = Handler()
    crs.transcode_segment_response(handler, "sid", "00001", runtime=runtime)
    assert handler.error == (HTTPStatus.NOT_FOUND, "segmento indisponivel")

    segment = session_dir / "seg_00001.ts"
    segment.write_bytes(b"segment")
    handler = Handler()
    crs.transcode_segment_response(handler, "sid", "00001", runtime=Runtime())
    assert handler.status == HTTPStatus.OK
    assert handler.wfile.getvalue() == b"segment"
