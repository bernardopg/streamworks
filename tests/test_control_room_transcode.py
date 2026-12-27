"""Probe HTTP e sessões de transcode exercitados sem rede ou FFmpeg reais."""

from __future__ import annotations

import io
import json
from concurrent.futures import ThreadPoolExecutor
import threading
import time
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

    def remember_playback(self, original, playback):
        self.remember(playback)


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

    def wait(self, timeout=None):
        return self.returncode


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
    crs._transcode_probe_cache.clear()
    monkeypatch.setattr(crs, "_origin_hls_hosts", {})
    monkeypatch.setattr(
        crs, "_ffmpeg_has_readrate", {"/bin/ffmpeg": True, "ffmpeg": True, "ff": True}
    )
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


@pytest.mark.parametrize("valid", [True, False])
def test_probe_negotiates_verified_origin_hls_without_rewriting_catalog(valid):
    class Candidate(Response):
        def read(self, limit):
            assert limit <= 8192
            return (
                b"#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4,\nseg.ts\n"
                if valid
                else b"not HLS"
            )

    original = "https://provider.test/live/user/pass/71911.ts?key=value"
    canonical = original.replace(".ts?", ".m3u8?")
    runtime = Runtime(
        responses=[
            Candidate("https://edge.test/index.m3u8", "application/x-mpegurl"),
            Response(),
        ]
    )
    requests = []
    open_url = runtime.open_url

    def recording_open(request, **kwargs):
        requests.append(request.full_url)
        return open_url(request, **kwargs)

    runtime.open_url = recording_open
    handler, relay = Handler(), Relay()
    crs.stream_probe_response(handler, relay, original, runtime=runtime)
    payload = json.loads(handler.wfile.getvalue())
    assert requests[0] == canonical
    if valid:
        assert payload["playbackUrl"] == canonical
        assert payload["contentType"] == "application/x-mpegurl"
        assert relay.remembered == [canonical, "https://edge.test/index.m3u8"]
        assert len(requests) == 1
    else:
        assert "playbackUrl" not in payload
        assert requests == [canonical, original]


@pytest.mark.parametrize(
    "failure",
    [
        URLError("offline"),
        HTTPError("https://x", 404, "missing", {}, None),
        ValueError("invalid"),
    ],
)
def test_hls_negotiation_failure_preserves_original_ts(failure):
    runtime = Runtime(responses=[failure, Response()])
    handler = Handler()
    crs.stream_probe_response(
        handler, Relay(), "https://provider.test/user/pass/42.ts", runtime=runtime
    )
    assert json.loads(handler.wfile.getvalue())["ok"]


def test_hls_negotiation_drops_range_and_skips_host_without_hls():
    class Recording(Runtime):
        def open_url(self, request, *, timeout):
            seen.append((request.full_url, request.get_header("Range"), timeout))
            return super().open_url(request, timeout=timeout)

    seen = []
    runtime = Recording(responses=[URLError("sem hls"), Response(), Response()])
    for channel in ("1", "2"):
        crs.stream_probe_response(
            Handler(), Relay(), f"https://panel.test/u/p/{channel}.ts", runtime=runtime
        )
    candidate, probe_one, probe_two = seen
    assert candidate == ("https://panel.test/u/p/1.m3u8", None, 3)
    # O segundo canal do mesmo painel não paga outra tentativa de HLS.
    assert probe_one[0].endswith("/1.ts") and probe_two[0].endswith("/2.ts")
    assert probe_one[1] == "bytes=0-1023"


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
        runs=[
            SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "streams": [
                            {"codec_type": "video", "codec_name": "HEVC"},
                            {"codec_type": "audio", "codec_name": "AAC"},
                        ]
                    }
                ),
            )
        ],
    )
    assert crs._probe_codecs("ffmpeg", "url", runtime=runtime) == ("hevc", "aac")
    assert len(runtime.commands) == 1
    runtime = Runtime(
        binaries={"ffprobe": "/bin/ffprobe"},
        runs=[
            SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {"streams": [{"codec_type": "audio", "codec_name": "MP3"}]}
                ),
            )
        ],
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


@pytest.mark.parametrize("suffix", ["live.ts", "live.m3u8", "filme.mp4", "canal"])
def test_live_transcode_reconnects_without_looping_hls_segments(monkeypatch, suffix):
    runtime = Runtime()
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("h264", "aac"))
    monkeypatch.setattr(crs, "_video_bitstream_is_damaged", lambda *_a, **_k: False)
    crs._get_or_start_transcode_session(
        "/bin/ffmpeg", f"https://stream.test/{suffix}", runtime=runtime
    )
    cmd = runtime.commands[0][0]
    assert cmd[cmd.index("-reconnect") + 1] == "1"
    assert ("-reconnect_streamed" in cmd) == suffix.endswith(".ts")
    assert ("-reconnect_at_eof" in cmd) == suffix.endswith(".ts")
    # Sem o limite, um clipe curto da origem vira milhares de reaberturas.
    assert ("-readrate" in cmd) == suffix.endswith(".ts")
    assert cmd.index("-reconnect") < cmd.index("-i")
    assert runtime.commands[0][1]["stderr"] == subprocess.PIPE


def test_live_restart_keeps_playlist_and_does_not_probe_again(monkeypatch):
    runtime = Runtime()
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("h264", "aac"))
    monkeypatch.setattr(crs, "_video_bitstream_is_damaged", lambda *_a, **_k: False)
    url = "https://stream.test/live.ts"
    sid = crs._get_or_start_transcode_session("/bin/ffmpeg", url, runtime=runtime)
    playlist = crs._transcode_sessions[sid]["playlist"]
    playlist.write_text("#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:20\n")
    runtime.proc.returncode = 0  # FFmpeg pode devolver zero apesar do corte HTTP.
    runtime.clock += 1  # primeiro reinício respeita o backoff de 1 s
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: pytest.fail("reprobe"))
    assert (
        crs._get_or_start_transcode_session("/bin/ffmpeg", url, runtime=runtime) == sid
    )
    assert len(runtime.commands) == 2
    assert runtime.commands[0][0] == runtime.commands[1][0]
    assert playlist.read_text().endswith("SEQUENCE:20\n")


def test_dead_live_restarts_with_backoff_and_limit(monkeypatch):
    runtime = Runtime()
    runtime.step = 0
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("h264", "aac"))
    monkeypatch.setattr(crs, "_video_bitstream_is_damaged", lambda *_a, **_k: False)
    url = "https://stream.test/live.ts"
    crs._get_or_start_transcode_session("/bin/ffmpeg", url, runtime=runtime)
    runtime.proc.returncode = 1
    starts = []
    for _ in range(200):
        # reload da playlist a cada 0,5 s com a origem sempre morta
        runtime.clock += 0.5
        before = len(runtime.commands)
        crs._get_or_start_transcode_session("/bin/ffmpeg", url, runtime=runtime)
        if len(runtime.commands) > before:
            starts.append(runtime.clock)
    assert len(starts) == crs._TRANSCODE_MAX_RESTARTS
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert gaps == sorted(gaps) and gaps[0] >= 2
    # Um live que tocou mais de 60 s volta a ter reinícios disponíveis.
    runtime.clock += 61
    crs._get_or_start_transcode_session("/bin/ffmpeg", url, runtime=runtime)
    assert len(runtime.commands) == 1 + crs._TRANSCODE_MAX_RESTARTS + 1


def test_simultaneous_manifest_requests_share_one_upstream(monkeypatch):
    runtime = Runtime()
    barrier = threading.Barrier(2)

    def probe(*_args, **_kwargs):
        time.sleep(0.05)
        return "h264", "aac"

    monkeypatch.setattr(crs, "_probe_codecs", probe)
    monkeypatch.setattr(crs, "_video_bitstream_is_damaged", lambda *_a, **_k: False)

    def open_manifest():
        barrier.wait(timeout=2)
        return crs._get_or_start_transcode_session(
            "/bin/ffmpeg", "https://stream.test/live.ts", runtime=runtime
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(open_manifest) for _ in range(2)]
        ids = [future.result(timeout=3) for future in futures]
    assert ids[0] == ids[1]
    assert len(runtime.commands) == 1


def test_transcode_errors_are_bounded_and_redacted(capsys):
    errors = crs.collections.deque(maxlen=8)
    pipe = io.BytesIO(b"\n" + b"error https://provider.test/secret/live.ts\n" * 12)
    crs._capture_transcode_errors(pipe, errors)
    assert pipe.closed
    assert len(errors) == 8
    assert list(errors) == ["error <URL>"] * 8
    assert "secret" not in capsys.readouterr().err


def test_transcode_session_vod_playlist_completa_e_conexao_unica(
    monkeypatch, tmp_path: Path
) -> None:
    runtime = Runtime(proc=Proc())
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("h264", "aac"))
    monkeypatch.setattr(
        crs,
        "_video_bitstream_is_damaged",
        lambda *_a, **_k: pytest.fail("VOD não abre conexão extra de diagnóstico"),
    )
    monkeypatch.setattr(crs.secrets, "token_hex", lambda _size: "vod1")
    other = Proc()
    crs._transcode_sessions["old"] = {"url_key": "x", "proc": other, "vod": True}

    url = "https://vod.test/movie/1.mp4"
    sid = crs._get_or_start_transcode_session(
        "/bin/ffmpeg", url, vod=True, runtime=runtime
    )
    assert sid == "vod1"
    # Um espectador de VOD por vez: o filme anterior para de baixar.
    assert other.terminated
    command = runtime.commands[0][0]
    assert "+igndts" not in " ".join(command)
    assert command[command.index("-hls_list_size") + 1] == "0"
    assert command[command.index("-hls_playlist_type") + 1] == "event"
    assert "-hls_flags" not in command
    assert crs._transcode_sessions[sid]["ttl"] == crs.TRANSCODE_VOD_SESSION_TTL

    # ffmpeg terminou o remux: a sessão continua servível em vez de refazer.
    runtime.proc.returncode = 0
    again = crs._get_or_start_transcode_session(
        "/bin/ffmpeg", url, vod=True, runtime=runtime
    )
    assert again == sid and len(runtime.commands) == 1

    # Pausa maior que o TTL do ao vivo não coleta o VOD.
    runtime.clock += crs.TRANSCODE_SESSION_TTL + 10
    crs._gc_transcode_sessions(runtime=runtime)
    assert sid in crs._transcode_sessions

    playlist = tmp_path / "vod.m3u8"
    playlist.write_text(
        "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:6,\nseg_00000.ts\n"
    )
    (tmp_path / "seg_00000.ts").write_bytes(b"ts")
    crs._transcode_sessions[sid]["playlist"] = playlist
    monkeypatch.setattr(crs, "_get_or_start_transcode_session", lambda *_a, **_k: sid)
    handler = Handler()
    crs.transcode_proxy_response(
        handler,
        Relay(),
        url,
        vod=True,
        runtime=Runtime(binaries={"ffmpeg": "/bin/ffmpeg"}),
    )
    assert handler.status == HTTPStatus.OK
    assert b"#EXT-X-START:TIME-OFFSET=0" in handler.wfile.getvalue()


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
    assert handler.status == HTTPStatus.BAD_GATEWAY
    assert json.loads(handler.wfile.getvalue())["errorCode"] == "session_closed"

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

    (tmp_path / "seg_00001.ts").write_bytes(b"ts")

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
    assert json.loads(handler.wfile.getvalue())["errorCode"] == "segment_timeout"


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


def test_transcode_gc_loop_runs_until_shutdown(monkeypatch) -> None:
    waits = iter([False, False, True])
    shutdown = SimpleNamespace(wait=lambda _timeout: next(waits))
    monkeypatch.setattr(crs, "_server_shutting_down", shutdown)
    calls = []
    monkeypatch.setattr(crs, "_gc_transcode_sessions", lambda: calls.append(1))
    crs._transcode_gc_loop()
    assert len(calls) == 2


def test_transcode_probe_is_cached_per_url(monkeypatch):
    runtime = Runtime()
    calls = []

    def probe(_ffmpeg, url, **_kwargs):
        calls.append(url)
        return ("h264", "aac") if "vivo" in url else ("", "")

    monkeypatch.setattr(crs, "_probe_codecs", probe)
    monkeypatch.setattr(crs, "_video_bitstream_is_damaged", lambda *_a, **_k: True)
    first = crs._probe_transcode_input(
        "ff", "https://x/vivo", vod=False, runtime=runtime
    )
    again = crs._probe_transcode_input(
        "ff", "https://x/vivo", vod=False, runtime=runtime
    )
    assert first == again == ("h264", "aac", True)
    # Origem fora (probe vazio) não fica em cache.
    crs._probe_transcode_input("ff", "https://x/morto", vod=False, runtime=runtime)
    crs._probe_transcode_input("ff", "https://x/morto", vod=False, runtime=runtime)
    assert calls == ["https://x/vivo", "https://x/morto", "https://x/morto"]
    runtime.clock += crs._TRANSCODE_PROBE_TTL + 1
    crs._probe_transcode_input("ff", "https://x/vivo", vod=True, runtime=runtime)
    assert calls[-1] == "https://x/vivo"
    assert crs._transcode_probe_cache[("https://x/vivo", True)][1][2] is False
    monkeypatch.setattr(crs, "_TRANSCODE_PROBE_MAX", 2)
    crs._probe_transcode_input("ff", "https://x/novo-vivo", vod=False, runtime=runtime)
    assert list(crs._transcode_probe_cache) == [
        ("https://x/vivo", True),
        ("https://x/novo-vivo", False),
    ]


def test_exhausted_live_session_answers_bad_gateway(monkeypatch, tmp_path: Path):
    runtime = Runtime(binaries={"ffmpeg": "/bin/ffmpeg"})
    playlist = tmp_path / "stream.m3u8"
    playlist.write_text("#EXTM3U\n#EXTINF:3,\nseg_00001.ts\n", encoding="utf-8")
    proc = Proc(returncode=1)

    (tmp_path / "seg_00001.ts").write_bytes(b"ts")

    def exhausted(*_args, **_kwargs):
        crs._transcode_sessions["old"] = {
            "playlist": playlist,
            "proc": proc,
            "restarts": crs._TRANSCODE_MAX_RESTARTS,
        }
        return "old"

    monkeypatch.setattr(crs, "_get_or_start_transcode_session", exhausted)
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), "url", runtime=runtime)
    assert handler.status == HTTPStatus.BAD_GATEWAY
    # Ainda com reinícios disponíveis, a playlist existente segue servida.
    crs._transcode_sessions.clear()
    monkeypatch.setattr(
        crs,
        "_get_or_start_transcode_session",
        lambda *_a, **_k: (
            crs._transcode_sessions.setdefault(
                "ok", {"playlist": playlist, "proc": proc, "restarts": 1}
            )
            and "ok"
        ),
    )
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), "url", runtime=runtime)
    assert handler.status == HTTPStatus.OK


def _start(runtime, *, hevc, url="https://stream.test/live.m3u8", vod=False):
    return crs._get_or_start_transcode_session(
        "/bin/ffmpeg", url, vod=vod, hevc=hevc, runtime=runtime
    )


def test_hevc_client_gets_hevc_copied_to_fmp4(monkeypatch):
    """iPhone não mostra HEVC em MPEG-TS: a origem é copiada para fMP4 hvc1."""
    runtime = Runtime(proc=Proc())
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("hevc", "aac"))
    ids = iter(["plain", "copy"])
    monkeypatch.setattr(crs.secrets, "token_hex", lambda _size: next(ids))

    # Navegador sem HEVC: recodifica para H.264 em MPEG-TS, como antes.
    assert _start(runtime, hevc=False) == "plain"
    plain = runtime.commands[0][0]
    assert "libx264" in plain and "hvc1" not in plain
    assert plain[plain.index("-hls_segment_type") + 1] == "mpegts"

    # Quem decodifica HEVC não herda a sessão recodificada da mesma origem.
    assert _start(runtime, hevc=True) == "copy"
    copy = runtime.commands[1][0]
    assert "libx264" not in copy
    assert copy[copy.index("-c:v") + 1] == "copy"
    assert copy[copy.index("-tag:v") + 1] == "hvc1"
    assert copy[copy.index("-c:a") + 1] == "copy"
    assert copy[copy.index("-bsf:a") + 1] == "aac_adtstoasc"
    assert copy[copy.index("-hls_segment_type") + 1] == "fmp4"
    assert copy[copy.index("-hls_fmp4_init_filename") + 1] == "init.mp4"
    assert copy[copy.index("-hls_segment_filename") + 1].endswith("seg_%05d.m4s")
    assert "-mpegts_flags" not in copy

    # Janela do ao vivo de 30 s (10 segmentos de 3 s) nos dois formatos.
    for command in (plain, copy):
        assert command[command.index("-hls_list_size") + 1] == "10"
        assert command[command.index("-hls_time") + 1] == "3"

    # Cada cliente volta para a própria sessão; nenhum FFmpeg novo.
    assert _start(runtime, hevc=True) == "copy"
    assert _start(runtime, hevc=False) == "plain"
    assert len(runtime.commands) == 2


def test_hevc_client_shares_the_session_of_a_non_hevc_origin(monkeypatch):
    runtime = Runtime(proc=Proc())
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("h264", "mp2"))
    monkeypatch.setattr(crs.secrets, "token_hex", lambda _size: "shared")
    monkeypatch.setattr(crs, "_video_bitstream_is_damaged", lambda *_a, **_k: False)

    assert _start(runtime, hevc=False) == "shared"
    assert _start(runtime, hevc=True) == "shared"
    assert len(runtime.commands) == 1
    command = runtime.commands[0][0]
    assert command[command.index("-c:v") + 1] == "copy"
    assert "hvc1" not in command and "-bsf:a" not in command
    assert command[command.index("-hls_segment_type") + 1] == "mpegts"


def test_hevc_copy_reencodes_only_unsupported_audio(monkeypatch):
    runtime = Runtime(proc=Proc())
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("hevc", "dts"))
    monkeypatch.setattr(crs.secrets, "token_hex", lambda _size: "filme")

    assert _start(runtime, hevc=True, url="https://stream.test/f.mkv", vod=True)
    command = runtime.commands[0][0]
    assert command[command.index("-tag:v") + 1] == "hvc1"
    assert command[command.index("-c:a") + 1] == "aac"
    assert "-bsf:a" not in command
    assert command[command.index("-hls_playlist_type") + 1] == "event"


def test_fmp4_manifest_and_segments_go_through_the_segment_route(tmp_path: Path):
    session_dir = tmp_path / "sessao"
    session_dir.mkdir()
    (session_dir / "init.mp4").write_bytes(b"ftyp")
    (session_dir / "seg_00002.m4s").write_bytes(b"moof")
    playlist = session_dir / "stream.m3u8"
    playlist.write_text(
        '#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-MAP:URI="init.mp4"\n'
        "#EXTINF:3,\nseg_00002.m4s\n",
        encoding="utf-8",
    )
    crs._transcode_sessions["sid"] = {
        "playlist": playlist,
        "proc": Proc(),
        "dir": session_dir,
    }
    runtime = Runtime(binaries={"ffmpeg": "/bin/ffmpeg"})

    def session(*_args, **kwargs):
        assert kwargs["hevc"] is True
        return "sid"

    handler = Handler()
    original = crs._get_or_start_transcode_session
    crs._get_or_start_transcode_session = session
    try:
        crs.transcode_proxy_response(
            handler, Relay(), "url", hevc=True, runtime=runtime
        )
    finally:
        crs._get_or_start_transcode_session = original
    manifest = handler.wfile.getvalue().decode()
    assert '#EXT-X-MAP:URI="/stream-seg?id=sid&i=init"' in manifest
    assert "/stream-seg?id=sid&i=00002\n" in manifest
    assert "init.mp4" not in manifest and ".m4s" not in manifest

    for index, body in (("init", b"ftyp"), ("00002", b"moof")):
        handler = Handler()
        crs.transcode_segment_response(handler, "sid", index, runtime=Runtime())
        assert handler.status == HTTPStatus.OK
        assert handler.wfile.getvalue() == body
        assert ("Content-Type", "video/mp4") in handler.sent_headers


@pytest.mark.parametrize("index", ["../init", "init.mp4", "1/../2", "", "²"])
def test_segment_route_refuses_anything_but_a_number_or_init(tmp_path: Path, index):
    crs._transcode_sessions["sid"] = {"dir": tmp_path}
    handler = Handler()
    crs.transcode_segment_response(handler, "sid", index, runtime=Runtime())
    assert handler.error == (HTTPStatus.NOT_FOUND, "segmento invalido")


@pytest.mark.parametrize(
    "stdout, expected",
    [
        (
            json.dumps(
                {
                    "format": {"duration": "7203.45"},
                    "streams": [
                        {"codec_type": "video", "tags": {"language": "eng"}},
                        {
                            "codec_type": "audio",
                            "tags": {"language": "por", "title": "Dublado"},
                        },
                        {"codec_type": "audio"},
                    ],
                }
            ),
            {
                "duration": 7203.45,
                "audio": [
                    {"lang": "por", "name": "Dublado"},
                    {"lang": "", "name": ""},
                ],
            },
        ),
        ('{"format": {"duration": "N/A"}}', {"duration": None, "audio": []}),
        ('{"format": {"duration": "inf"}}', {"duration": None, "audio": []}),
        ('{"format": {"duration": "-1"}}', {"duration": None, "audio": []}),
        ("{}", {"duration": None, "audio": []}),
        ("", {"duration": None, "audio": []}),
    ],
)
def test_vod_media_info_uses_catalog_guard_and_does_not_start_encoder(stdout, expected):
    runtime = Runtime(
        binaries={"ffprobe": "probe"}, runs=[SimpleNamespace(stdout=stdout)]
    )
    for allowed in (False, True):
        handler = Handler()
        crs.transcode_proxy_response(
            handler,
            Relay(allowed),
            "http://fixture.test/a.mp4",
            vod=True,
            metadata=True,
            runtime=runtime,
        )
        if not allowed:
            assert handler.status == 403 and not runtime.commands
        else:
            assert json.loads(handler.wfile.getvalue()) == expected
            assert runtime.commands[0][0][0] == "probe"
    assert not crs._transcode_sessions
    assert crs._vod_media_info("a", Runtime()) == {"duration": None, "audio": []}


def test_vod_audio_track_has_its_own_session_and_is_converted(monkeypatch):
    monkeypatch.setattr(crs, "_probe_codecs", lambda *a, **kw: ("h264", "aac"))
    runtimes = [Runtime(), Runtime()]

    def open_track(runtime, audio):
        return crs._get_or_start_transcode_session(
            "ff",
            "http://fixture.test/dual.mkv",
            vod=True,
            audio=audio,
            client_id="a" * 32,
            runtime=runtime,
        )

    first, second = (open_track(runtimes[audio], audio) for audio in (0, 1))
    assert first != second
    assert open_track(runtimes[1], 1) == second
    # A faixa 0 já é AAC e segue copiada; das outras o probe não sabe o codec.
    for sid, track, codec in ((None, "0:a:0?", "copy"), (second, "0:a:1?", "aac")):
        command = runtimes[0 if sid is None else 1].commands[-1][0]
        assert track in command
        assert command[command.index("-c:a") + 1] == codec


@pytest.mark.parametrize("vod,audio", [(False, 1), (True, -1), (True, 32)])
def test_invalid_audio_track_does_not_spawn(vod, audio):
    handler = Handler()
    runtime = Runtime()
    crs.transcode_proxy_response(
        handler,
        Relay(),
        "http://fixture.test/a.mkv",
        vod=vod,
        audio=audio,
        runtime=runtime,
    )
    assert handler.status == 400 and not runtime.commands


@pytest.mark.parametrize("vod,start", [(False, 1), (True, -1), (True, 86400001)])
def test_invalid_vod_offset_does_not_spawn(vod, start):
    handler = Handler()
    runtime = Runtime()
    crs.transcode_proxy_response(
        handler,
        Relay(),
        "http://fixture.test/a.mp4",
        vod=vod,
        start_ms=start,
        runtime=runtime,
    )
    assert handler.status == 400 and not runtime.commands


@pytest.mark.parametrize("client", ["", "a" * 32])
def test_vod_seek_replaces_encoder_and_keeps_reloads(monkeypatch, client):
    monkeypatch.setattr(crs, "_probe_codecs", lambda *a, **kw: ("hevc", "aac"))
    first = Runtime()
    second = Runtime()

    def open_at(runtime, start):
        return crs._get_or_start_transcode_session(
            "ff",
            "http://fixture.test/movie.mp4",
            vod=True,
            hevc=True,
            start_ms=start,
            client_id=client,
            runtime=runtime,
        )

    initial = open_at(first, 0)
    jumped = open_at(second, 17250)
    assert initial != jumped and first.proc.terminated
    assert jumped == open_at(second, 17250)
    assert len(second.commands) == 1
    cmd = second.commands[0][0]
    i = cmd.index("-i")
    assert cmd[i - 2 : i] == ["-ss", "17.250"]
    assert "libx264" in cmd and "aac" in cmd


def test_live_client_switch_preserves_other_viewer(monkeypatch):
    monkeypatch.setattr(crs, "_probe_codecs", lambda *a, **kw: ("vp9", "aac"))
    a, b, c = Runtime(), Runtime(), Runtime()

    def watch(runtime, client, channel):
        return crs._get_or_start_transcode_session(
            "ff", f"https://stream.test/{channel}.ts", client_id=client, runtime=runtime
        )

    first = watch(a, "a" * 32, 1)
    assert first == watch(b, "b" * 32, 1)
    second = watch(b, "b" * 32, 2)
    assert not a.proc.terminated and first in crs._transcode_sessions
    watch(c, "a" * 32, 3)
    assert a.proc.terminated and first not in crs._transcode_sessions
    assert not b.proc.terminated and second in crs._transcode_sessions


def test_simultaneous_input_probe_and_expiry(monkeypatch):
    runtime = Runtime()
    calls = []

    def probe(*args, **kwargs):
        calls.append(1)
        time.sleep(0.05)
        return "vp9", "aac"

    monkeypatch.setattr(crs, "_probe_codecs", probe)

    def read():
        return crs._probe_transcode_input("ff", "live", vod=False, runtime=runtime)

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(read) for _ in range(2)]
        assert [f.result(2) for f in futures] == [("vp9", "aac", False)] * 2
    assert len(calls) == 1
    runtime.clock += crs._TRANSCODE_PROBE_TTL + 1
    read()
    assert len(calls) == 2


def test_dead_input_invalidates_probe_and_redacts_log(monkeypatch, capsys):
    calls = []

    def probe(*args, **kwargs):
        calls.append(1)
        return "vp9", "aac"

    monkeypatch.setattr(crs, "_probe_codecs", probe)
    runtime = Runtime(binaries={"ffmpeg": "ff"}, proc=Proc(17))
    url = "https://stream.test/secret.ts"
    h = Handler()
    crs.transcode_proxy_response(h, Relay(), url, runtime=runtime)
    assert (
        h.status == 502 and json.loads(h.wfile.getvalue())["errorCode"] == "ffmpeg_exit"
    )
    crs._probe_transcode_input("ff", url, vod=False, runtime=runtime)
    assert len(calls) == 2
    log = capsys.readouterr().err
    assert "probe_ms=" in log and "secret" not in log


def test_waits_for_nonempty_segment_logs_once(monkeypatch, tmp_path, capsys):
    playlist = tmp_path / "stream.m3u8"
    playlist.write_text("#EXTM3U\n#EXTINF:2,\nseg_00001.ts\n")
    segment = tmp_path / "seg_00001.ts"
    segment.touch()
    crs._transcode_sessions["sid"] = {
        "playlist": playlist,
        "proc": Proc(),
        "started": 99,
    }
    monkeypatch.setattr(crs, "_get_or_start_transcode_session", lambda *a, **kw: "sid")
    sleeps = []

    class Slow(Runtime):
        def sleep(self, seconds):
            sleeps.append(seconds)
            segment.write_bytes(b"ts")

    runtime = Slow(binaries={"ffmpeg": "ff"})
    for _ in range(2):
        handler = Handler()
        crs.transcode_proxy_response(
            handler, Relay(), "https://stream.test/secret", runtime=runtime
        )
        assert handler.status == 200
    assert len(sleeps) == 1 and sleeps[0] <= 0.1
    log = capsys.readouterr().err
    assert log.count("first_segment_ms=") == 1 and "secret" not in log


def test_invalid_player_and_spawn_failure(monkeypatch):
    runtime = Runtime(binaries={"ffmpeg": "ff"})
    h = Handler()
    crs.transcode_proxy_response(h, Relay(), "url", client_id="../", runtime=runtime)
    assert h.status == 400 and not runtime.commands

    def fail(*args, **kwargs):
        raise OSError("secret")

    monkeypatch.setattr(crs, "_probe_codecs", lambda *args, **kwargs: ("vp9", "aac"))
    monkeypatch.setattr(runtime, "popen", fail)
    h = Handler()
    crs.transcode_proxy_response(h, Relay(), "url", client_id="a" * 32, runtime=runtime)
    assert (
        h.status == 502
        and json.loads(h.wfile.getvalue())["errorCode"] == "ffmpeg_start"
    )
    assert not crs._transcode_probe_cache and not crs._transcode_sessions


def test_nonzero_probe_discards_partial_output():
    runtime = Runtime(
        binaries={"ffprobe": "ffprobe"},
        runs=[
            SimpleNamespace(
                returncode=1,
                stdout='{"streams":[{"codec_type":"audio","codec_name":"aac"}]}',
            )
        ],
    )
    assert crs._probe_codecs("ff", "url", runtime=runtime) == ("", "")


def test_failed_probe_can_be_retried(monkeypatch):
    runtime = Runtime()

    def fail(*args, **kwargs):
        raise RuntimeError("probe interrompido")

    monkeypatch.setattr(crs, "_probe_codecs", fail)
    with pytest.raises(RuntimeError, match="interrompido"):
        crs._probe_transcode_input("ff", "url", vod=True, runtime=runtime)
    monkeypatch.setattr(crs, "_probe_codecs", lambda *a, **kw: ("vp9", "aac"))
    assert crs._probe_transcode_input("ff", "url", vod=True, runtime=runtime) == (
        "vp9",
        "aac",
        False,
    )


@pytest.mark.parametrize("output", ["stream.m3u8", "pipe:1"])
def test_stderr_is_redacted_even_after_session_directory_disappears(
    tmp_path, monkeypatch, output
):
    from collections import deque

    runtime = Runtime()
    runtime.proc.stderr = io.BytesIO(b"erro https://example.invalid/video\n")
    runtime.proc.wait = lambda: 1
    threads = []
    thread = threading.Thread

    def worker(**kwargs):
        threads.append(thread(**kwargs))
        return threads[-1]

    monkeypatch.setattr(crs.threading, "Thread", worker)
    errors = deque()
    crs._start_transcode_process(
        ["ff", str(tmp_path / "removed" / output)], runtime, errors
    )
    threads[0].join(timeout=3)
    assert not threads[0].is_alive()
    assert runtime.proc.stderr.closed and list(errors) == ["erro <URL>"]
    assert not (tmp_path / "removed").exists()


@pytest.mark.parametrize(
    ("code", "step", "expected"),
    [(1, 0.1, "ffmpeg_exit"), (0, 25, "session_closed"), (None, 25, "segment_timeout")],
)
def test_vod_without_segments_queues_only_the_url_digest(
    tmp_path, monkeypatch, code, step, expected
):
    import hashlib

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    runtime = Runtime(binaries={"ffmpeg": "ffmpeg"}, proc=Proc(code))
    runtime.step = step

    def start(*args, **kwargs):
        crs._transcode_sessions["vod"] = {
            "playlist": tmp_path / "stream.m3u8",
            "proc": runtime.proc,
        }
        return "vod"

    monkeypatch.setattr(crs, "_get_or_start_transcode_session", start)
    url = "https://stream.test/movie.mp4"
    handler = Handler()
    crs.transcode_proxy_response(handler, Relay(), url, vod=True, runtime=runtime)
    assert handler.status == (504 if code is None else 502)
    assert json.loads(handler.wfile.getvalue())["errorCode"] == expected
    (queue,) = (tmp_path / "vod-recheck").glob("*.txt")
    assert queue.read_text() == hashlib.sha256(url.encode()).hexdigest() + "\n"


def test_unwritable_queue_does_not_hide_encoder_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    (tmp_path / "vod-recheck").touch()
    runtime = Runtime(binaries={"ffmpeg": "ffmpeg"}, proc=Proc(1))
    handler = Handler()
    crs.transcode_proxy_response(
        handler, Relay(), "https://stream.test/movie.mp4", vod=True, runtime=runtime
    )
    assert handler.status == 502
    assert json.loads(handler.wfile.getvalue())["errorCode"] == "ffmpeg_exit"


def test_session_removed_while_waiting_for_first_segment(monkeypatch):
    monkeypatch.setattr(crs, "_probe_codecs", lambda *a, **kw: ("vp9", "aac"))
    runtime = Runtime(binaries={"ffmpeg": "ffmpeg"})
    runtime.sleep = lambda _: crs._transcode_sessions.clear()
    handler = Handler()
    crs.transcode_proxy_response(
        handler, Relay(), "https://stream.test/live.ts", runtime=runtime
    )
    assert handler.status == 502
    assert json.loads(handler.wfile.getvalue())["errorCode"] == "session_closed"


def test_switch_away_from_exited_encoder_does_not_signal_it(monkeypatch):
    monkeypatch.setattr(crs, "_probe_codecs", lambda *a, **kw: ("vp9", "aac"))
    client = "a" * 32
    old = Runtime()
    sid = crs._get_or_start_transcode_session(
        "ff", "https://stream.test/1.ts", client_id=client, runtime=old
    )
    old.proc.returncode = 1
    crs._get_or_start_transcode_session(
        "ff", "https://stream.test/2.ts", client_id=client, runtime=Runtime()
    )
    assert not old.proc.terminated and sid not in crs._transcode_sessions


def test_live_rate_limit_only_when_ffmpeg_supports_it(monkeypatch):
    def rate(binary, result):
        return crs._live_rate_args(binary, Runtime(runs=[result] if result else []))

    new = SimpleNamespace(stdout="-readrate speed  read input at speed")
    assert rate("novo", new) == ["-readrate", "4"]
    # Perguntado uma vez por binário.
    assert rate("novo", None) == ["-readrate", "4"]
    assert rate("velho", SimpleNamespace(stdout="-re  read input")) == []
    # Falha na pergunta não vira resposta guardada.
    assert rate("lento", subprocess.TimeoutExpired("ff", 5)) == []
    assert rate("lento", new) == ["-readrate", "4"]


class _Origin(Runtime):
    """Sondagem da origem falha; o segmento copiado diz o codec."""

    def __init__(self, video, audio):
        super().__init__(binaries={"ffmpeg": "ff"})
        self.codecs = (video, audio)
        self.probed = []
        self.procs = []

    def probe(self, _ffmpeg, target, **_kwargs):
        self.probed.append(target)
        return ("", "") if target.startswith("http") else self.codecs

    def popen(self, argv, **kwargs):
        super().popen(argv, **kwargs)
        folder = Path(argv[-1]).parent
        name = "seg_00000.m4s" if "fmp4" in argv else "seg_00000.ts"
        (folder / name).write_bytes(b"x")
        (folder / "init.mp4").write_bytes(b"x")
        (folder / "stream.m3u8").write_text(f"#EXTM3U\n#EXTINF:3,\n{name}\n")
        self.procs.append(Proc())
        return self.procs[-1]

    def open(self, monkeypatch, **kwargs):
        monkeypatch.setattr(crs, "_probe_codecs", self.probe)
        monkeypatch.setattr(crs, "_video_bitstream_is_damaged", lambda *a, **kw: False)
        handler = Handler()
        crs.transcode_proxy_response(
            handler, Relay(), "https://stream.test/live.ts", runtime=self, **kwargs
        )
        return handler


@pytest.mark.parametrize(
    ("video", "audio", "expected"),
    [
        ("mpeg2video", "aac", ["libx264", "copy"]),
        ("h264", "ac3", ["copy", "aac"]),
        ("hevc", "aac", ["libx264", "copy"]),
    ],
)
def test_blind_copy_is_redone_when_the_segment_shows_another_codec(
    monkeypatch, video, audio, expected
):
    # Origem lenta estoura a sondagem; a cópia tocava sem imagem ou sem som.
    runtime = _Origin(video, audio)
    assert runtime.open(monkeypatch).status == 200
    first, second = (cmd for cmd, _ in runtime.commands)
    assert first[first.index("-c:v") + 1] == first[first.index("-c:a") + 1] == "copy"
    assert [second[second.index("-c:v") + 1], second[second.index("-c:a") + 1]] == (
        expected
    )
    assert first[-1] == second[-1] and runtime.procs[0].terminated
    (session,) = crs._transcode_sessions.values()
    assert session["proc"] is runtime.procs[1] and session["cmd"] == second
    # A próxima abertura já sabe o codec e não pergunta de novo.
    assert runtime.open(monkeypatch).status == 200
    assert len(runtime.procs) == 2 and len(runtime.probed) == 2


def test_blind_copy_of_hevc_becomes_fmp4_for_who_decodes_it(monkeypatch):
    runtime = _Origin("hevc", "aac")
    assert runtime.open(monkeypatch, hevc=True).status == 200
    assert "hvc1" in runtime.commands[-1][0]
    runtime.open(monkeypatch, hevc=True)
    assert len(crs._transcode_sessions) == 1 and len(runtime.procs) == 2


@pytest.mark.parametrize("codecs", [("h264", "aac"), ("", "")])
def test_blind_copy_stays_when_the_segment_is_fine_or_unreadable(monkeypatch, codecs):
    runtime = _Origin(*codecs)
    assert runtime.open(monkeypatch).status == 200
    assert len(runtime.procs) == 1 and not runtime.procs[0].terminated


def test_blind_copy_check_kills_a_stuck_encoder_and_respects_a_closed_session(
    monkeypatch,
):
    runtime = _Origin("mpeg2video", "aac")
    killed = []

    def stuck(self, timeout=None):
        # O espectador troca de canal enquanto o encoder antigo não sai.
        crs._transcode_sessions.clear()
        raise subprocess.TimeoutExpired("ff", timeout)

    monkeypatch.setattr(Proc, "wait", stuck)
    monkeypatch.setattr(
        Proc, "kill", lambda self: killed.append(self) or None, raising=False
    )
    handler = runtime.open(monkeypatch)
    assert killed == runtime.procs and len(killed) == 1
    assert json.loads(handler.wfile.getvalue())["errorCode"] == "session_closed"


def test_blind_copy_check_runs_once_for_simultaneous_viewers(monkeypatch, tmp_path):
    runtime = _Origin("mpeg2video", "aac")
    monkeypatch.setattr(crs, "_probe_codecs", runtime.probe)
    # Outro pedido resolveu enquanto este esperava a vez.
    session = {"url": "u", "vod": False, "unknown_codecs": None}
    crs._settle_unknown_codecs("ff", session, tmp_path / "seg.ts", runtime)
    assert not runtime.probed
