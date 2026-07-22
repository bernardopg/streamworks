"""Formatos legados de playlist e fallback HTTP sem rede real."""

from __future__ import annotations

from pathlib import Path

import iptv_pipeline


class Headers(dict):
    def get_content_type(self):
        return self.get("Content-Type", "application/octet-stream").split(";", 1)[0]


class Response:
    def __init__(self, body: bytes, *, status=200, content_type="text/plain"):
        self.body = body
        self.status = status
        self.headers = Headers({"Content-Type": content_type})

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]


def test_http_text_urllib_auth_headers_charset_and_unknown_charset(monkeypatch) -> None:
    requests = []

    def open_url(request, timeout):
        requests.append((request, timeout))
        return Response(
            "ação".encode("latin-1"), content_type="text/plain; charset=latin-1"
        )

    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _name: None)
    monkeypatch.setattr(iptv_pipeline, "_build_urllib_opener", lambda: None)
    monkeypatch.setattr(iptv_pipeline, "urlopen", open_url)
    text = iptv_pipeline.http_text(
        "https://user:pass@example.test/list", 7, {"X-Test": "yes"}
    )
    assert text == "ação"
    request, timeout = requests[0]
    assert timeout == 7
    assert request.get_header("Authorization").startswith("Basic ")
    assert request.get_header("X-test") == "yes"
    assert (
        iptv_pipeline._decode_http_bytes(b"abc", "text/plain; charset=unknown-x")
        == "abc"
    )
    assert (
        iptv_pipeline._last_content_type(
            "Content-Type: text/plain\ncontent-type: application/json"
        )
        == "application/json"
    )


def test_http_text_uses_custom_opener(monkeypatch) -> None:
    class Opener:
        def open(self, request, timeout):
            return Response(b"ok", content_type="text/plain")

    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _name: None)
    monkeypatch.setattr(iptv_pipeline, "_build_urllib_opener", lambda: Opener())
    assert iptv_pipeline.http_text("https://example.test", 2) == "ok"


def test_download_file_urllib_success_cap_and_failure(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _name: None)
    monkeypatch.setattr(iptv_pipeline, "_build_urllib_opener", lambda: None)
    monkeypatch.setattr(
        iptv_pipeline,
        "urlopen",
        lambda request, timeout: Response(
            b"123456", status=206, content_type="video/mp2t"
        ),
    )
    target = tmp_path / "out/data.ts"
    ok, detail, size = iptv_pipeline.download_file(
        "https://example.test/live", target, timeout=3, max_bytes=4
    )
    assert ok is True and size == 4 and "truncado" in detail
    assert target.read_bytes() == b"1234"

    monkeypatch.setattr(
        iptv_pipeline,
        "urlopen",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("offline")),
    )
    ok, detail, size = iptv_pipeline.download_file("https://example.test/live", target)
    assert ok is False and detail == "offline" and size == 0
    assert not target.exists()


def test_xspf_valid_namespace_invalid_and_dispatch(tmp_path: Path) -> None:
    source = iptv_pipeline.SourceSpec("xspf", "https://source.test/list", "test")
    playlist = tmp_path / "list.xspf"
    playlist.write_text(
        """<?xml version="1.0"?>
        <playlist xmlns="http://xspf.org/ns/0/"><trackList>
          <track><location>https://media.test/live</location><title>Canal</title>
          <image>https://logos.test/canal.png</image><creator>Rede</creator></track>
          <track><location>not-a-url</location><title>Local</title></track>
        </trackList></playlist>""",
        encoding="utf-8",
    )
    entries = iptv_pipeline.parse_xspf(playlist, source)
    assert len(entries) == 1
    assert entries[0].attrs == {
        "tvg-logo": "https://logos.test/canal.png",
        "tvg-name": "Rede",
    }
    assert list(iptv_pipeline.iter_playlist_file(playlist, source))[0].title == "Canal"
    assert (
        iptv_pipeline.parse_playlist_file(playlist, source)[0].url
        == "https://media.test/live"
    )

    playlist.write_text("<broken", encoding="utf-8")
    assert iptv_pipeline.parse_xspf(playlist, source) == []


def test_pls_count_fallback_invalid_rows_and_dispatch(tmp_path: Path) -> None:
    source = iptv_pipeline.SourceSpec("pls", "https://source.test/list", "test")
    playlist = tmp_path / "radio.pls"
    playlist.write_text(
        "[playlist]\nFile1=https://radio.test/one\nTitle1=Rádio Um\n"
        "File2=not-a-url\nTitle2=Local\n",
        encoding="utf-8",
    )
    entries = iptv_pipeline.parse_pls(playlist, source)
    assert len(entries) == 1 and entries[0].title == "Rádio Um"
    assert list(iptv_pipeline.iter_playlist_file(playlist, source))[0].url.endswith(
        "/one"
    )
    assert iptv_pipeline.parse_playlist_file(playlist, source)[0].source == "pls"

    no_section = tmp_path / "none.pls"
    no_section.write_text("[other]\nFile1=https://x.test\n", encoding="utf-8")
    assert iptv_pipeline.parse_pls(no_section, source) == []
    no_section.write_text("[broken", encoding="utf-8")
    assert iptv_pipeline.parse_pls(no_section, source) == []


def test_detect_playlist_format_by_content_and_unreadable(tmp_path: Path) -> None:
    xml = tmp_path / "playlist.data"
    xml.write_text("\n<playlist />\n", encoding="utf-8")
    assert iptv_pipeline.detect_playlist_format(xml) == "xspf"
    pls = tmp_path / "radio.data"
    pls.write_text("[playlist]\n", encoding="utf-8")
    assert iptv_pipeline.detect_playlist_format(pls) == "pls"
    m3u = tmp_path / "list.data"
    m3u.write_text("#EXTM3U\n", encoding="utf-8")
    assert iptv_pipeline.detect_playlist_format(m3u) == "m3u"
    assert iptv_pipeline.detect_playlist_format(tmp_path / "missing") == "m3u"
