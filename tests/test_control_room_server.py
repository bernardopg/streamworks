"""Testes unitários para o servidor local do Control Room."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from control_room_server import _write_binary_response, hls_proxy_response, json_response  # noqa: E402


class _MemoryWriter:
    def __init__(self) -> None:
        self.data = b""

    def write(self, raw: bytes) -> int:
        self.data += raw
        return len(raw)


class _BrokenWriter:
    def write(self, raw: bytes) -> int:
        raise BrokenPipeError("client disconnected")


class _DummyHandler:
    def __init__(self, writer) -> None:
        self.wfile = writer
        self.status: int | None = None
        self.headers: list[tuple[str, str]] = []
        self.ended = False

    def send_response(self, status: int) -> None:
        self.status = status

    def send_header(self, key: str, value: str) -> None:
        self.headers.append((key, value))

    def end_headers(self) -> None:
        self.ended = True


class _ProxyHandler:
    def __init__(self, writer, request_headers: dict[str, str] | None = None) -> None:
        self.wfile = writer
        self.headers = request_headers or {}
        self.status: int | None = None
        self.sent_headers: list[tuple[str, str]] = []
        self.ended = False

    def send_response(self, status: int) -> None:
        self.status = status

    def send_header(self, key: str, value: str) -> None:
        self.sent_headers.append((key, value))

    def end_headers(self) -> None:
        self.ended = True


class _FakeRelay:
    def __init__(self) -> None:
        self.remembered: list[str] = []

    def is_allowed(self, url: str) -> bool:
        return True

    def remember(self, url: str) -> None:
        self.remembered.append(url)

    def rewrite_manifest(self, raw: bytes, base_url: str) -> bytes:
        return raw


class _FakeHeaders:
    def __init__(self, content_type: str = "video/mp2t") -> None:
        self.content_type = content_type

    def get_content_type(self) -> str:
        return self.content_type

    def get(self, _key: str) -> str | None:
        return None


class _FakeResponse:
    status = 200
    headers = _FakeHeaders()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def read(self) -> bytes:
        return b"segment-data"

    def geturl(self) -> str:
        return "http://example.test/live/seg.ts"


def test_json_response_writes_utf8_json_with_existing_contract() -> None:
    writer = _MemoryWriter()
    handler = _DummyHandler(writer)

    json_response(handler, {"ok": True, "titulo": "Ação 🇧🇷"}, status=201)

    assert handler.status == 201
    assert ("Content-Type", "application/json; charset=utf-8") in handler.headers
    assert ("Access-Control-Allow-Origin", "*") in handler.headers
    payload = json.loads(writer.data.decode("utf-8"))
    assert payload == {"ok": True, "titulo": "Ação 🇧🇷"}


def test_binary_response_ignores_client_disconnect() -> None:
    handler = _DummyHandler(_BrokenWriter())

    _write_binary_response(
        handler,
        b"static-bytes",
        content_type="application/octet-stream",
        cache_control="public, max-age=60",
    )

    assert handler.status == 200
    assert handler.ended is True


def test_json_response_ignores_client_disconnect_after_headers() -> None:
    handler = _DummyHandler(_BrokenWriter())

    json_response(handler, {"ok": True})

    assert handler.status == 200
    assert handler.ended is True


def test_hls_proxy_response_adds_cors_and_writes_segment(monkeypatch) -> None:
    monkeypatch.setattr("control_room_server.urlopen", lambda *_args, **_kwargs: _FakeResponse())
    writer = _MemoryWriter()
    handler = _ProxyHandler(writer)
    relay = _FakeRelay()

    hls_proxy_response(handler, relay, "http://example.test/live/seg.ts")

    assert handler.status == 200
    assert handler.ended is True
    assert writer.data == b"segment-data"
    assert ("Access-Control-Allow-Origin", "*") in handler.sent_headers
    assert ("Cache-Control", "no-store") in handler.sent_headers
    assert relay.remembered == ["http://example.test/live/seg.ts"]


def test_hls_proxy_response_ignores_player_disconnect(monkeypatch) -> None:
    monkeypatch.setattr("control_room_server.urlopen", lambda *_args, **_kwargs: _FakeResponse())
    handler = _ProxyHandler(_BrokenWriter())

    hls_proxy_response(handler, _FakeRelay(), "http://example.test/live/seg.ts")

    assert handler.status == 200
    assert handler.ended is True
