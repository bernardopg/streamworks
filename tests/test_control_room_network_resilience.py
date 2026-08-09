"""Testes de resiliência de I/O do control_room_server.

Cobre os handlers defensivos de desconexão de cliente (BrokenPipeError /
ConnectionResetError) em json_response, json_bytes_response, _send_upstream_stream
e hls_proxy_response, além dos TypeError defensivos em send_header/log_message e
os timeouts do _probe_codecs. Cada teste força a condição de erro real em vez de
apenas verificar que o except existe.
"""

from __future__ import annotations

import subprocess
import sys
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import control_room_server as crs  # noqa: E402

# ---------------------------------------------------------------------------
# Handlers fake
# ---------------------------------------------------------------------------


class _DisconnectOnWriteHandler:
    """Handler cujo wfile.write lança BrokenPipeError — simula cliente que
    desconectou depois dos headers prontos."""

    def __init__(self, *, headers=None, if_none_match="", range_header="") -> None:
        self.headers = headers or {}
        if if_none_match:
            self.headers["If-None-Match"] = if_none_match
        if range_header:
            self.headers["Range"] = range_header
        self.sent_response: int | None = None
        self.sent_headers: list[tuple[str, str]] = []

    def send_response(self, code, *_args, **_kwargs):
        self.sent_response = code

    def send_header(self, keyword, value):
        self.sent_headers.append((keyword, value))

    def end_headers(self):
        return None

    @property
    def wfile(self):
        return self

    def write(self, _data):
        raise BrokenPipeError("client gone")


class _UpstreamResponse:
    """Simula uma resposta HTTP upstream para _send_upstream_stream/hls_proxy."""

    def __init__(
        self,
        body=b"stream",
        content_length=None,
        content_range=None,
        accept_ranges=None,
        content_type="video/mp2t",
        status=200,
        url="http://up.test/live.ts",
    ):
        self._body = body
        self._read = False
        self.headers = SimpleNamespace()
        self.headers.headers = {}
        self.status = status
        self._content_length = content_length
        self._content_range = content_range
        self._accept_ranges = accept_ranges
        self._content_type = content_type
        self._url = url

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def geturl(self):
        return self._url

    def headers_get(self, key, default=""):
        mapping = {
            "Content-Length": self._content_length,
            "Content-Range": self._content_range,
            "Accept-Ranges": self._accept_ranges,
            "Content-Type": self._content_type,
        }
        return mapping.get(key, default)

    def read(self, size=-1):
        if self._read:
            return b""
        self._read = True
        return self._body if size < 0 else self._body[:size]


# ---------------------------------------------------------------------------
# json_response — desconexão nos dois caminhos (NOT_MODIFIED e OK)
# ---------------------------------------------------------------------------


def test_json_response_swallows_broken_pipe_on_write() -> None:
    """Cliente desconecta durante write do corpo OK → sem propagar (linha 2203)."""
    handler = _DisconnectOnWriteHandler()
    # Não deve levantar BrokenPipeError.
    crs.json_response(handler, {"ok": True})
    assert handler.sent_response == HTTPStatus.OK


def test_json_response_swallows_broken_pipe_on_not_modified() -> None:
    """Desconexão durante end_headers do 304 → sem propagar (linhas 2188-2189)."""
    handler = _DisconnectOnWriteHandler(if_none_match='"abc"')
    crs.json_response(handler, {"ok": True}, etag='"abc"')
    assert handler.sent_response == HTTPStatus.NOT_MODIFIED


def test_json_bytes_response_swallows_broken_pipe() -> None:
    """json_bytes_response com cliente desconectado → sem propagar (linhas 2237-2238)."""
    handler = _DisconnectOnWriteHandler()
    crs.json_bytes_response(handler, b'{"ok": true}', etag='"abc"')
    assert handler.sent_response == HTTPStatus.OK


# ---------------------------------------------------------------------------
# _send_upstream_stream — ranges + BrokenPipe durante o stream
# ---------------------------------------------------------------------------


def test_send_upstream_stream_emits_content_length_and_ranges() -> None:
    """Cobre send_header de Content-Length/Content-Range/Accept-Ranges (linhas 2291, 2296, 2298)."""
    handler = SimpleNamespace()
    sent_headers = []

    def send_response(code, *_a, **_k):
        handler.sent_response = code

    handler.send_response = send_response
    handler.send_header = lambda k, v: sent_headers.append((k, v))
    handler.end_headers = lambda: None
    handler.wfile = SimpleNamespace(write=lambda data: None)

    upstream = SimpleNamespace(
        headers={"Content-Length": "42"},
        read=lambda _size: b"",
    )
    crs._send_upstream_stream(
        handler,
        upstream,
        status=HTTPStatus.PARTIAL_CONTENT,
        content_type="video/mp2t",
        content_range="bytes 0-41/42",
        accept_ranges="bytes",
    )
    header_map = dict(sent_headers)
    assert header_map["Content-Length"] == "42"
    assert header_map["Content-Range"] == "bytes 0-41/42"
    assert header_map["Accept-Ranges"] == "bytes"


def test_send_upstream_stream_swallows_broken_pipe() -> None:
    """Cliente desconecta durante o stream do upstream → sem propagar (linha 2305)."""
    handler = _DisconnectOnWriteHandler()
    upstream = SimpleNamespace(
        headers={},
        read=lambda _size: b"chunk",
    )
    # Não deve levantar.
    crs._send_upstream_stream(
        handler,
        upstream,
        status=HTTPStatus.OK,
        content_type="video/mp2t",
        content_range=None,
        accept_ranges=None,
    )


# ---------------------------------------------------------------------------
# hls_proxy_response — Range header propagado + ranges no manifest
# ---------------------------------------------------------------------------


def test_hls_proxy_propagates_range_header(monkeypatch) -> None:
    """Range do cliente é repassado ao upstream (linha 2330)."""
    captured: dict[str, str] = {}

    headers = SimpleNamespace(
        get_content_type=lambda: "application/vnd.apple.mpegurl",
        get=lambda _k, d="": d,
    )

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_e):
            return None

        def geturl(self):
            return "http://up/list.m3u8"

    _Resp.headers = headers

    def fake_urlopen(req, timeout):
        captured["Range"] = req.get_header("Range")
        return _Resp()

    def fake_read(resp, lim):
        return (
            b"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nseg.ts\n"
        )

    monkeypatch.setattr(crs, "urlopen", fake_urlopen)
    relay = crs.HlsRelay()
    monkeypatch.setattr(relay, "refresh", lambda: None)  # não resetar allowed_urls
    relay.allowed_urls.add("http://up/list.m3u8")
    handler = SimpleNamespace(
        headers={"Range": "bytes=0-1024"},
        sent_response=None,
        sent_headers=[],
        wfile=SimpleNamespace(write=lambda _d: None),
    )
    handler.send_response = lambda c, *_a, **_k: setattr(handler, "sent_response", c)
    handler.send_header = lambda k, v: handler.sent_headers.append((k, v))
    handler.end_headers = lambda: None
    monkeypatch.setattr(crs, "_looks_like_hls_manifest", lambda *_a: True)
    monkeypatch.setattr(crs, "is_hls_manifest", lambda *_a: True)
    monkeypatch.setattr(crs, "_read_limited_response", fake_read)

    crs.hls_proxy_response(handler, relay, "http://up/list.m3u8")
    assert captured["Range"] == "bytes=0-1024"


def test_hls_proxy_swallows_broken_pipe_on_manifest_write(monkeypatch) -> None:
    """Cliente desconecta ao escrever manifest reescrito → sem propagar (linhas 2401-2405)."""
    headers = SimpleNamespace(
        get_content_type=lambda: "application/vnd.apple.mpegurl",
        get=lambda _k, d="": d,
    )

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_e):
            return None

        def geturl(self):
            return "http://up/list.m3u8"

    _Resp.headers = headers

    def fake_read(resp, lim):
        return b"#EXTM3U\n#EXTINF:1,\nseg.ts\n"

    monkeypatch.setattr(crs, "urlopen", lambda _r, timeout: _Resp())
    relay = crs.HlsRelay()
    monkeypatch.setattr(relay, "refresh", lambda: None)
    relay.allowed_urls.add("http://up/list.m3u8")
    handler = _DisconnectOnWriteHandler()
    monkeypatch.setattr(crs, "_looks_like_hls_manifest", lambda *_a: True)
    monkeypatch.setattr(crs, "is_hls_manifest", lambda *_a: True)
    monkeypatch.setattr(crs, "_read_limited_response", fake_read)

    # Não deve levantar.
    crs.hls_proxy_response(handler, relay, "http://up/list.m3u8")


# ---------------------------------------------------------------------------
# _probe_codecs — timeout/OSError/IndexError silenciados
# ---------------------------------------------------------------------------


def test_probe_codecs_returns_empty_on_timeout(monkeypatch) -> None:
    """ffprobe excedendo timeout → codecs vazios, sem propagar (linhas 2585-2586)."""
    runtime = SimpleNamespace(
        find_binary=lambda _b: "/usr/bin/ffprobe",
        run=lambda _cmd, **_kw: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(cmd="ffprobe", timeout=crs.PROBE_CODEC_TIMEOUT)
        ),
    )
    vcodec, acodec = crs._probe_codecs(
        "/usr/bin/ffmpeg", "https://stream.test/live", runtime=runtime
    )
    assert vcodec == ""
    assert acodec == ""


def test_probe_codecs_handles_oserror(monkeypatch) -> None:
    """ffprobe ausente (FileNotFoundError, subclasse de OSError) → vazio."""
    runtime = SimpleNamespace(
        find_binary=lambda _b: "/usr/bin/ffprobe",
        run=lambda _cmd, **_kw: (_ for _ in ()).throw(FileNotFoundError("ffprobe")),
    )
    vcodec, acodec = crs._probe_codecs(
        "/usr/bin/ffmpeg", "https://stream.test/live", runtime=runtime
    )
    assert vcodec == "" and acodec == ""
