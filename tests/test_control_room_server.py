"""Testes unitários para o servidor local do Streamworks."""

from __future__ import annotations

import json
import ssl
import sys
from pathlib import Path
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from control_room_server import (  # noqa: E402
    CONTROL_TOKEN,
    CONTROL_TOKEN_HEADER,
    ChannelStore,
    _authorized_mutation,
    _logo_candidates_for_channel,
    _logo_proxy_response,
    _request_host_allowed,
    _validation_presets_payload,
    _write_binary_response,
    hls_proxy_response,
    json_response,
    resolve_static,
)
from iptv_pipeline import VALIDATION_PRESETS  # noqa: E402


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


class _ProxyHandler:
    def __init__(self, writer, request_headers: dict[str, str] | None = None) -> None:
        self.wfile = writer
        self.headers = request_headers or {}
        self.status: int | None = None
        self.sent_headers: list[tuple[str, str]] = []
        self.ended = False
        self.error: tuple[int, str] | None = None

    def send_response(self, status: int) -> None:
        self.status = status

    def send_header(self, key: str, value: str) -> None:
        self.sent_headers.append((key, value))

    def end_headers(self) -> None:
        self.ended = True

    def send_error(self, status: int, message: str = "") -> None:
        self.status = status
        self.error = (status, message)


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

    def __init__(
        self, chunks: list[bytes] | None = None, content_type: str = "video/mp2t"
    ) -> None:
        self._chunks = list(chunks or [b"segment-data"])
        self.headers = _FakeHeaders(content_type)

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def read(self, _size: int = -1) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""

    def geturl(self) -> str:
        return "http://example.test/live/seg.ts"


def test_json_response_writes_utf8_json_with_existing_contract() -> None:
    writer = _MemoryWriter()
    handler = _DummyHandler(writer)

    json_response(handler, {"ok": True, "titulo": "Ação 🇧🇷"}, status=201)

    assert handler.status == 201
    assert ("Content-Type", "application/json; charset=utf-8") in handler.sent_headers
    assert (
        "Access-Control-Allow-Origin",
        "http://127.0.0.1:8472",
    ) in handler.sent_headers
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
    monkeypatch.setattr(
        "control_room_server.urlopen", lambda *_args, **_kwargs: _FakeResponse()
    )
    writer = _MemoryWriter()
    handler = _ProxyHandler(writer)
    relay = _FakeRelay()

    hls_proxy_response(handler, relay, "http://example.test/live/seg.ts")

    assert handler.status == 200
    assert handler.ended is True
    assert writer.data == b"segment-data"
    assert (
        "Access-Control-Allow-Origin",
        "http://127.0.0.1:8472",
    ) in handler.sent_headers
    assert ("Cache-Control", "no-store") in handler.sent_headers
    assert relay.remembered == ["http://example.test/live/seg.ts"]


def test_hls_proxy_response_ignores_player_disconnect(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server.urlopen", lambda *_args, **_kwargs: _FakeResponse()
    )
    handler = _ProxyHandler(_BrokenWriter())

    hls_proxy_response(handler, _FakeRelay(), "http://example.test/live/seg.ts")

    assert handler.status == 200
    assert handler.ended is True


def test_static_resolver_does_not_serve_config_files() -> None:
    assert resolve_static("/config/sources.txt") is None


def test_mutating_api_requires_control_token() -> None:
    handler = _ProxyHandler(_MemoryWriter())

    assert _authorized_mutation(handler, "/api/play") is False
    assert handler.status == 401


def test_mutating_api_accepts_valid_control_token() -> None:
    handler = _ProxyHandler(
        _MemoryWriter(),
        request_headers={CONTROL_TOKEN_HEADER: CONTROL_TOKEN},
    )

    assert _authorized_mutation(handler, "/api/play") is True
    assert handler.status is None


def test_request_host_allows_android_emulator_loopback_alias() -> None:
    handler = _ProxyHandler(_MemoryWriter(), request_headers={"Host": "10.0.2.2:8472"})

    assert _request_host_allowed(handler) is True


def test_request_host_allows_tailscale_cgnat_range() -> None:
    # Tailscale usa 100.64.0.0/10 (CGNAT, RFC 6598) — iPad/iPhone via VPN mesh.
    for ip in ("100.64.0.10", "100.120.92.69", "100.121.71.70", "100.127.255.255"):
        handler = _ProxyHandler(_MemoryWriter(), request_headers={"Host": f"{ip}:8472"})
        assert _request_host_allowed(handler) is True, ip


def test_request_host_rejects_public_and_adjacent_ranges() -> None:
    # IPs fora do CGNAT (inclusive adjacentes aos limites) e DNS names são bloqueados.
    for ip in ("100.63.255.255", "100.128.0.1", "8.8.8.8", "1.1.1.1"):
        handler = _ProxyHandler(_MemoryWriter(), request_headers={"Host": f"{ip}:8472"})
        assert _request_host_allowed(handler) is False, ip
    handler = _ProxyHandler(
        _MemoryWriter(), request_headers={"Host": "evil.example:8472"}
    )
    assert _request_host_allowed(handler) is False


def test_request_host_allows_tailscale_ipv6_ula() -> None:
    handler = _ProxyHandler(
        _MemoryWriter(), request_headers={"Host": "[fd7a:115c:a1e0:ab12::1]:8472"}
    )
    assert _request_host_allowed(handler) is True


def test_validation_presets_payload_uses_pipeline_contract() -> None:
    payload = _validation_presets_payload()
    preset_ids = [preset["id"] for preset in payload["presets"]]

    assert payload["default"] == "fast"
    assert preset_ids == list(VALIDATION_PRESETS)
    for preset in payload["presets"]:
        source = VALIDATION_PRESETS[preset["id"]]
        assert preset["workers"] == source["workers"]
        assert preset["timeout"] == source["timeout"]
        assert preset["hint"] == f"{source['workers']}w · {source['timeout']}s"


class _FakeStore:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed

    def logo_allowed(self, _url: str) -> bool:
        return self.allowed


def test_logo_proxy_rejects_urls_outside_catalog() -> None:
    handler = _ProxyHandler(_MemoryWriter())

    _logo_proxy_response(handler, _FakeStore(False), "https://cdn.example/logo.png")

    assert handler.status == 403


def test_logo_candidates_include_curated_and_generated_fallbacks() -> None:
    curated_channel = {
        "title": "ESPN 4 HD",
        "logo": "",
        "tvg_id": "ESPN4.br",
    }
    generated_channel = {
        "title": "ESPN 2 HD",
        "logo": "",
        "tvg_id": "ESPN2.br",
    }

    curated = _logo_candidates_for_channel(curated_channel)
    generated = _logo_candidates_for_channel(generated_channel)

    assert curated[0].endswith("/brazil/espn-4-br.png")
    assert generated[0].endswith("/brazil/espn-2-br.png")
    assert (
        "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/brazil/espn2-br.png"
        in generated
    )
    assert all("/countries/" in candidate for candidate in [*curated, *generated])


def test_channel_store_logo_allowed_accepts_logo_candidates(monkeypatch) -> None:
    store = ChannelStore()
    candidate = "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/brazil/espn-br.png"
    store._channels = [
        {
            "logo": "",
            "logo_candidates": [candidate],
        }
    ]
    monkeypatch.setattr(store, "refresh", lambda: None)

    assert store.logo_allowed(candidate) is True
    assert store.logo_allowed("https://cdn.example/other.png") is False


def test_logo_proxy_accepts_catalog_image(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server._is_private_network_host", lambda _host: False
    )
    monkeypatch.setattr(
        "control_room_server.urlopen",
        lambda *_args, **_kwargs: _FakeResponse([b"png"], "image/png"),
    )
    handler = _ProxyHandler(_MemoryWriter())

    _logo_proxy_response(handler, _FakeStore(True), "https://cdn.example/logo.png")

    assert handler.status == 200
    assert handler.wfile.data == b"png"


def test_logo_proxy_rejects_tls_verification_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server._is_private_network_host", lambda _host: False
    )
    calls: list[dict] = []

    def fake_urlopen(*_args, **kwargs):
        calls.append(kwargs)
        raise URLError(ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED"))

    monkeypatch.setattr("control_room_server.urlopen", fake_urlopen)
    handler = _ProxyHandler(_MemoryWriter())

    _logo_proxy_response(
        handler,
        _FakeStore(True),
        "https://tvpnlogopus.samsungcloud.tv/logo.png",
    )

    assert handler.status == 502
    assert len(calls) == 1
    assert "context" not in calls[0]


def test_logo_proxy_ignores_disconnect_while_sending_upstream_error(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server._is_private_network_host", lambda _host: False
    )
    monkeypatch.setattr(
        "control_room_server.urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(URLError("offline")),
    )
    handler = _ProxyHandler(_BrokenWriter())

    def disconnected_send_error(_status: int, _message: str = "") -> None:
        raise BrokenPipeError("client disconnected")

    handler.send_error = disconnected_send_error  # type: ignore[method-assign]

    # A desconexão é esperada quando o <img> avança para o próximo candidato.
    _logo_proxy_response(handler, _FakeStore(True), "https://cdn.example/logo.png")
