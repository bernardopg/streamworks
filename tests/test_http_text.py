"""Regressões para download textual do pipeline."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import iptv_pipeline  # noqa: E402


def test_http_text_curl_uses_declared_charset(monkeypatch) -> None:
    def fake_run(cmd: list[str], **_kwargs) -> SimpleNamespace:
        header_path = Path(cmd[cmd.index("-D") + 1])
        header_path.write_bytes(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/plain; charset=iso-8859-1\r\n\r\n"
        )
        return SimpleNamespace(
            returncode=0,
            stdout="ação".encode("iso-8859-1"),
            stderr=b"",
        )

    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _name: "/usr/bin/curl")
    monkeypatch.setattr(iptv_pipeline.subprocess, "run", fake_run)

    assert iptv_pipeline.http_text("https://example.test/list.m3u") == "ação"


def test_http_text_curl_falls_back_to_latin1_when_utf8_fails(monkeypatch) -> None:
    def fake_run(cmd: list[str], **_kwargs) -> SimpleNamespace:
        header_path = Path(cmd[cmd.index("-D") + 1])
        header_path.write_bytes(b"HTTP/1.1 200 OK\r\n\r\n")
        return SimpleNamespace(
            returncode=0,
            stdout="coração".encode("iso-8859-1"),
            stderr=b"",
        )

    monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _name: "/usr/bin/curl")
    monkeypatch.setattr(iptv_pipeline.subprocess, "run", fake_run)

    assert iptv_pipeline.http_text("https://example.test/list.m3u") == "coração"
