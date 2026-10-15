"""O proxy live mantém uma resposta aberta entre cortes da origem."""

import io
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

import control_room_server as crs


class Upstream:
    status = 200

    def __init__(self, *chunks, length=None, content_type="video/mp2t"):
        self.chunks = iter(chunks)
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        if length:
            self.headers["Content-Length"] = length
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def close(self):
        self.closed = True

    def geturl(self):
        return "http://provider.test/live.ts"

    def read(self, _size):
        pytest.fail("read() pode aguardar 64 KiB em vez de entregar o pacote recebido")

    def read1(self, _size):
        chunk = next(self.chunks, b"")
        if isinstance(chunk, Exception):
            raise chunk
        return chunk


def test_live_proxy_reopens_original_url_and_keeps_downstream_open(monkeypatch):
    packet = b"\x47" + b"\xff" * 187
    first = Upstream(packet * 4, b"\x47\xff\xff", TimeoutError())
    second = Upstream(packet[:91], packet[91:] + packet * 3)
    calls = []
    responses = iter(
        [
            first,
            URLError("offline"),
            HTTPError("http://provider.test", 503, "busy", {}, None),
            second,
        ]
    )

    def open_url(request, **kwargs):
        calls.append((request.full_url, kwargs))
        result = next(responses, URLError("offline"))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(crs, "urlopen", open_url)
    monkeypatch.setattr(crs.time, "sleep", lambda _delay: None)
    statuses = []
    handler = SimpleNamespace(
        headers={},
        wfile=io.BytesIO(),
        send_response=statuses.append,
        send_header=lambda *_args: None,
        end_headers=lambda: None,
    )
    relay = SimpleNamespace(is_allowed=lambda _url: True, remember=lambda _url: None)
    crs.hls_proxy_response(handler, relay, "http://provider.test/live.ts", live=True)
    # A cauda incompleta da conexão anterior não pode deslocar o próximo sync.
    assert handler.wfile.getvalue() == packet * 8
    assert statuses == [200]
    assert first.closed and second.closed
    assert 3 < len(calls) < 12
    assert all(url == "http://provider.test/live.ts" for url, _ in calls)
    assert all(kwargs["timeout"] <= 8 for _, kwargs in calls)


def test_invalid_live_payload_ends_for_player_fallback(monkeypatch):
    upstream = Upstream(b"not a transport stream" * 100)
    monkeypatch.setattr(crs, "urlopen", lambda *_a, **_k: upstream)
    monkeypatch.setattr(crs.time, "sleep", lambda _delay: None)
    handler = SimpleNamespace(
        headers={},
        wfile=io.BytesIO(),
        send_response=lambda *_a: None,
        send_header=lambda *_a: None,
        end_headers=lambda: None,
    )
    relay = SimpleNamespace(is_allowed=lambda _url: True, remember=lambda _url: None)
    crs.hls_proxy_response(handler, relay, "http://provider.test/live.ts", live=True)
    assert handler.wfile.getvalue() == b""
    assert upstream.closed


@pytest.mark.parametrize("packet_size,offset", [(188, 0), (192, 4), (204, 0)])
def test_live_packet_alignment_preserves_supported_ts_sizes(
    monkeypatch, packet_size, offset
):
    packet = b"\x00" * offset + b"\x47" + b"\xff" * (packet_size - offset - 1)
    responses = iter([Upstream(packet[:20], packet[20:] + packet * 3 + b"tail")])

    def open_url(*_args, **_kwargs):
        response = next(responses, None)
        if response is None:
            raise URLError("offline")
        return response

    monkeypatch.setattr(crs, "urlopen", open_url)
    monkeypatch.setattr(crs.time, "sleep", lambda _delay: None)
    handler = SimpleNamespace(
        headers={},
        wfile=io.BytesIO(),
        send_response=lambda *_a: None,
        send_header=lambda *_a: None,
        end_headers=lambda: None,
    )
    relay = SimpleNamespace(is_allowed=lambda _url: True, remember=lambda _url: None)
    crs.hls_proxy_response(handler, relay, "http://provider.test/live.ts", live=True)
    assert handler.wfile.getvalue() == packet * 4


@pytest.mark.parametrize(
    "range_header,length,content_type",
    [
        ("bytes=0-", None, "video/mp2t"),
        (None, "3", "video/mp2t"),
        (None, None, "video/mp4"),
    ],
)
def test_live_hint_does_not_reopen_vod_or_range(
    monkeypatch, range_header, length, content_type
):
    calls = []
    upstream = Upstream(b"vod", length=length, content_type=content_type)
    monkeypatch.setattr(crs, "urlopen", lambda *_a, **_k: calls.append(1) or upstream)
    handler = SimpleNamespace(
        headers={"Range": range_header} if range_header else {},
        wfile=io.BytesIO(),
        send_response=lambda *_a: None,
        send_header=lambda *_a: None,
        end_headers=lambda: None,
    )
    relay = SimpleNamespace(is_allowed=lambda _url: True, remember=lambda _url: None)
    crs.hls_proxy_response(handler, relay, "http://provider.test/live.ts", live=True)
    assert calls == [1]
    assert handler.wfile.getvalue() == b"vod"


def test_verified_hls_alias_survives_catalog_refresh_but_not_removal(
    monkeypatch, tmp_path
):
    original = "http://provider.test/user/pass/42.ts"
    playback = original.replace(".ts", ".m3u8")
    first, second, removed = [
        tmp_path / name for name in ("first.m3u", "second.m3u", "removed.m3u")
    ]
    for path in (first, second):
        path.write_text(f"#EXTM3U\n#EXTINF:-1,ESPN\n{original}\n")
    removed.write_text("#EXTM3U\n")
    relay = crs.HlsRelay()
    current = [first]
    monkeypatch.setattr(relay, "_current_library", lambda: current[0])
    assert relay.is_allowed(original)
    relay.remember_playback(original, playback)
    assert relay.is_allowed(playback)
    current[0] = second
    assert relay.is_allowed(playback)
    assert playback not in relay.dynamic_urls
    current[0] = removed
    assert not relay.is_allowed(playback)


def _live_handler():
    return SimpleNamespace(
        headers={},
        wfile=io.BytesIO(),
        send_response=lambda *_a: None,
        send_header=lambda *_a: None,
        end_headers=lambda: None,
    )


def test_live_alignment_skips_garbage_before_first_sync(monkeypatch):
    packet = b"\x47" + b"\xff" * 187
    responses = iter(
        [Upstream(b"\x00junk\x47" + packet[:50], packet[50:] + packet * 3)]
    )
    monkeypatch.setattr(
        crs, "urlopen", lambda *_a, **_k: next(responses, None) or Upstream()
    )
    monkeypatch.setattr(crs.time, "sleep", lambda _delay: None)
    handler = _live_handler()
    relay = SimpleNamespace(is_allowed=lambda _url: True, remember=lambda _url: None)
    crs.hls_proxy_response(handler, relay, "http://provider.test/live.ts", live=True)
    assert handler.wfile.getvalue() == packet * 4


def test_live_octet_stream_without_sync_is_passed_through(monkeypatch):
    raw = bytes(range(1, 71)) * 1000  # 70 KB sem 0x47 (71)
    responses = iter(
        [Upstream(raw[:40000], raw[40000:], content_type="application/octet-stream")]
    )
    monkeypatch.setattr(
        crs, "urlopen", lambda *_a, **_k: next(responses, None) or Upstream()
    )
    monkeypatch.setattr(crs.time, "sleep", lambda _delay: None)
    handler = _live_handler()
    relay = SimpleNamespace(is_allowed=lambda _url: True, remember=lambda _url: None)
    crs.hls_proxy_response(handler, relay, "http://provider.test/live.ts", live=True)
    assert handler.wfile.getvalue() == raw
