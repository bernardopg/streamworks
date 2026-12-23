import io
from email.message import Message
from types import SimpleNamespace
import pytest
import control_room_server as server


@pytest.mark.parametrize(
    "mime,status,data,expected",
    [
        ("text/plain", 200, b"#EXTM3U\n#EXT-X-VERSION:3\n", True),
        (
            "application/octet-stream",
            200,
            b"\xef\xbb\xbf#EXTM3U\r\n#EXT-X-MEDIA:TYPE=AUDIO",
            True,
        ),
        ("text/plain", 206, b"#EXTM3U\n#EXT-X-VERSION:3", False),
        ("text/plain", 200, b"#EXTM3U\n#EXTINF:-1,Radio", False),
        ("application/octet-stream", 200, b"G" * 512, False),
        ("video/mp2t", 200, b"#EXTM3U\n#EXT-X-VERSION:3", False),
    ],
)
def test_hint_preserves_bytes(mime, status, data, expected):
    response = io.BufferedReader(io.BytesIO(data))
    response.status = status
    assert server._hls_body_hint(response, mime) is expected
    assert response.read() == data
    assert not server._hls_body_hint(object(), mime)


def test_relay_txt_master(monkeypatch):
    url = "https://example.test/master.txt"
    relay = server.HlsRelay()
    monkeypatch.setattr(relay, "refresh", lambda: None)
    relay.allowed_urls.add(url)
    response = io.BufferedReader(
        io.BytesIO(b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1234\nvariant.txt\n")
    )
    response.headers = Message()
    response.headers["Content-Type"] = "text/plain"
    response.geturl = lambda: url
    response.status = 200
    monkeypatch.setattr(server, "urlopen", lambda *a, **kw: response)
    headers = {}
    handler = SimpleNamespace(
        headers={},
        wfile=io.BytesIO(),
        send_header=headers.__setitem__,
        send_response=lambda status: None,
        end_headers=lambda: None,
    )
    server.hls_proxy_response(handler, relay, url)
    assert headers["Content-Type"] == "application/vnd.apple.mpegurl"
    assert b"\nvariant.txt" not in handler.wfile.getvalue()
    assert (
        b"/hls-proxy?url=https%3A%2F%2Fexample.test%2Fvariant.txt"
        in handler.wfile.getvalue()
    )
