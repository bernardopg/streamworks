"""Contratos isolados do runtime MPV e relay HLS do Control Room."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import control_room_server as crs


class FakeSocket:
    def __init__(self, chunks=None, error: Exception | None = None):
        self.chunks = list(chunks or [])
        self.error = error
        self.sent = b""
        self.connected = ""

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def settimeout(self, _timeout):
        return None

    def connect(self, path):
        if self.error:
            raise self.error
        self.connected = path

    def sendall(self, data):
        self.sent += data

    def recv(self, _size):
        return self.chunks.pop(0) if self.chunks else b""


class FakeRuntime:
    def __init__(
        self, sockets=None, binary="/bin/mpv", create_socket: Path | None = None
    ):
        self.sockets = list(sockets or [])
        self.binary = binary
        self.create_socket = create_socket
        self.calls = []
        self.clock = 0.0

    def unix_socket(self):
        return self.sockets.pop(0)

    def find_binary(self, _binary):
        return self.binary

    def popen(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        return SimpleNamespace(pid=10)

    def now(self):
        self.clock += 0.25
        return self.clock

    def sleep(self, _seconds):
        if self.create_socket:
            self.create_socket.touch()


def test_mpv_socket_health_and_stale_cleanup(tmp_path: Path) -> None:
    path = tmp_path / "mpv.sock"
    controller = crs.MpvController(path, FakeRuntime())
    assert controller.socket_alive() is False

    path.touch()
    controller.runtime = FakeRuntime([FakeSocket()])
    assert controller.socket_alive() is True
    assert path.exists()

    controller.runtime = FakeRuntime([FakeSocket(error=OSError("stale"))])
    assert controller.socket_alive() is False
    assert not path.exists()


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        ([b'{"error":"success"}\n'], {"error": "success"}),
        ([], {}),
        ([b"not-json\n"], {}),
    ],
)
def test_mpv_send_parses_single_ipc_response(tmp_path: Path, chunks, expected) -> None:
    fake_socket = FakeSocket(chunks)
    controller = crs.MpvController(tmp_path / "mpv.sock", FakeRuntime([fake_socket]))
    result = controller._send(["get_property", "pause"])
    assert result == expected
    assert json.loads(fake_socket.sent)["command"] == ["get_property", "pause"]


def test_mpv_command_maps_unavailable_socket(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "mpv.sock"
    controller = crs.MpvController(path, FakeRuntime())
    with pytest.raises(RuntimeError, match="indisponivel"):
        controller.command(["stop"])

    path.touch()
    monkeypatch.setattr(controller, "socket_alive", lambda: True)
    monkeypatch.setattr(
        controller, "_send", lambda _command: (_ for _ in ()).throw(OSError("gone"))
    )
    with pytest.raises(RuntimeError, match="indisponivel"):
        controller.command(["stop"])
    assert not path.exists()


def test_mpv_start_headless_success_missing_binary_and_timeout(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "mpv.sock"
    runtime = FakeRuntime(create_socket=path)
    controller = crs.MpvController(path, runtime)
    monkeypatch.setattr(controller, "socket_alive", lambda: False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    controller.ensure_started("https://stream.test/live", "Canal")
    argv = runtime.calls[0][0]
    assert "--vo=null" in argv
    # A URL vem depois de `--`: o mpv não a interpreta como opção.
    assert argv[-2:] == ["--", "https://stream.test/live"]

    monkeypatch.setenv("DISPLAY", ":0")
    windowed = FakeRuntime(create_socket=tmp_path / "windowed.sock")
    gui = crs.MpvController(tmp_path / "windowed.sock", windowed)
    monkeypatch.setattr(gui, "socket_alive", lambda: False)
    gui.ensure_started("rtmp://stream.test/live", "Canal")
    assert windowed.calls[0][0][-3:] == [
        "--force-window=yes",
        "--",
        "rtmp://stream.test/live",
    ]
    monkeypatch.delenv("DISPLAY")

    missing = crs.MpvController(tmp_path / "missing.sock", FakeRuntime(binary=None))
    monkeypatch.setattr(missing, "socket_alive", lambda: False)
    with pytest.raises(RuntimeError, match="nao encontrado"):
        missing.ensure_started("https://stream.test/live", "Canal")

    timeout = crs.MpvController(tmp_path / "timeout.sock", FakeRuntime())
    monkeypatch.setattr(timeout, "socket_alive", lambda: False)
    with pytest.raises(RuntimeError, match="a tempo"):
        timeout.ensure_started("https://stream.test/live", "Canal")


def test_mpv_play_stop_and_state_contract(tmp_path: Path, monkeypatch) -> None:
    controller = crs.MpvController(tmp_path / "mpv.sock")
    calls = []
    monkeypatch.setattr(
        controller, "ensure_started", lambda url, title: calls.append((url, title))
    )

    def command(argv):
        calls.append(argv)
        values = {
            "idle-active": False,
            "media-title": "Canal",
            "pause": False,
            "path": "https://stream.test/live",
        }
        return {"data": values.get(argv[1])} if argv[0] == "get_property" else {}

    monkeypatch.setattr(controller, "command", command)
    monkeypatch.setattr(controller, "socket_alive", lambda: True)
    state = controller.play("https://stream.test/live", "Canal")
    assert state["running"] is True and state["title"] == "Canal"
    loop = ["set_property", "loop-playlist"]
    assert [c[2] for c in calls if list(c[:2]) == loop] == ["no"]
    # O laço precisa estar definido antes de o canal carregar.
    calls.clear()
    controller.play("https://stream.test/live", "Canal", live=True)
    load = ["loadfile", "https://stream.test/live", "replace"]
    assert calls.index([*loop, "inf"]) < calls.index(load)
    assert controller.stop()["running"] is True

    monkeypatch.setattr(controller, "socket_alive", lambda: False)
    assert controller.stop() == {"running": False}
    assert controller.state()["running"] is False


def test_hls_relay_refresh_allowlist_and_manifest_rewrite(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    normalized = tmp_path / "normalized.m3u"
    normalized.write_text(
        "#EXTM3U\n#EXTINF:-1,Canal\nhttps://media.test/live/master.m3u8\n",
        encoding="utf-8",
    )
    relay = crs.HlsRelay()
    assert relay.is_allowed("file:///tmp/video") is False
    assert relay.is_allowed("https://media.test/live/master.m3u8") is True
    assert relay.is_allowed("https://media.test/unknown") is False

    manifest = (
        b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n'
        b'#EXT-X-MAP:URI="data:text/plain;base64,AA=="\nseg.ts\n\n'
    )
    rewritten = relay.rewrite_manifest(
        manifest, "https://media.test/live/master.m3u8"
    ).decode()
    assert "/hls-proxy?url=" in rewritten
    assert 'URI="data:text/plain;base64,AA=="' in rewritten
    assert relay.is_allowed("https://media.test/live/seg.ts") is True

    normalized.unlink()
    relay.refresh()
    assert relay.allowed_urls == set()


def test_mpv_stop_returns_false_when_command_raises_runtime_error(
    tmp_path: Path, monkeypatch
) -> None:
    """Cobre o except RuntimeError em stop() (linhas 1557-1558): socket vivo mas
    o comando IPC falha — o stop registra o socket e retorna running=False."""
    controller = crs.MpvController(tmp_path / "mpv.sock")
    monkeypatch.setattr(controller, "socket_alive", lambda: True)
    monkeypatch.setattr(
        controller,
        "command",
        lambda _cmd: (_ for _ in ()).throw(RuntimeError("ipc down")),
    )
    result = controller.stop()
    assert result["running"] is False
    assert result["socket"] == str(tmp_path / "mpv.sock")


def test_mpv_state_returns_false_when_command_raises_runtime_error(
    tmp_path: Path, monkeypatch
) -> None:
    """Cobre o except RuntimeError em state() (linhas 1569-1570)."""
    controller = crs.MpvController(tmp_path / "mpv.sock")
    monkeypatch.setattr(controller, "socket_alive", lambda: True)
    monkeypatch.setattr(
        controller,
        "command",
        lambda _cmd: (_ for _ in ()).throw(RuntimeError("ipc down")),
    )
    result = controller.state()
    assert result["running"] is False
    assert result["socket"] == str(tmp_path / "mpv.sock")


def test_hls_relay_current_library_prefers_functional(
    tmp_path: Path, monkeypatch
) -> None:
    """Cobre _current_library retornando functional.m3u (linha 1622) quando existe,
    em vez de cair no fallback normalized.m3u."""
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    (tmp_path / "normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    (tmp_path / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    relay = crs.HlsRelay()
    assert relay._current_library() == tmp_path / "functional.m3u"


@pytest.mark.parametrize(
    "url",
    [
        "--script=/tmp/x.lua",
        "/etc/passwd",
        "file:///etc/passwd",
        "av://lavfi:sine",
        "https://",
        "https://stream.test/a\r\nX: 1",
        "",
    ],
)
def test_mpv_rejects_non_stream_urls(tmp_path: Path, url: str) -> None:
    runtime = FakeRuntime(create_socket=tmp_path / "mpv.sock")
    controller = crs.MpvController(tmp_path / "mpv.sock", runtime)
    with pytest.raises(ValueError):
        controller.play(url, "Canal")
    with pytest.raises(ValueError):
        controller.ensure_started(url, "Canal")
    assert runtime.calls == []


@pytest.mark.parametrize(
    "url", ["https://a.test/x", "HTTP://a.test", "rtmps://a.test/l", "rtsp://a:1/x"]
)
def test_validate_playable_url_accepts_catalog_schemes(url: str) -> None:
    assert crs.validate_playable_url(f"  {url}  ") == url
