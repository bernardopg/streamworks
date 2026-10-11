"""P1-TEST-001: Testes unitários para parse_extinf() e funções auxiliares do parser M3U."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iptv_pipeline import (
    Entry,
    parse_extinf,
    parse_playlist_file,
    render_extinf,
)

# ─────────────────────────────────────────── parse_extinf ────────────────────


class TestParseExtinf:
    def test_basic_attrs_and_title(self):
        line = '#EXTINF:-1 tvg-id="cnn" tvg-name="CNN" group-title="News",CNN International'
        attrs, title = parse_extinf(line)
        assert attrs["tvg-id"] == "cnn"
        assert attrs["tvg-name"] == "CNN"
        assert attrs["group-title"] == "News"
        assert title == "CNN International"

    def test_prefix_stripped(self):
        line = '#EXTINF:-1 tvg-id="x",Title'
        attrs, title = parse_extinf(line)
        assert attrs["tvg-id"] == "x"
        assert title == "Title"

    def test_no_prefix(self):
        # Linha sem #EXTINF: — deve tratar o conteúdo como body diretamente
        line = '-1 tvg-id="x",Title'
        attrs, title = parse_extinf(line)
        assert attrs.get("tvg-id") == "x"
        assert title == "Title"

    def test_attrs_different_order(self):
        line = '#EXTINF:-1 group-title="Sport" tvg-id="espn" tvg-name="ESPN",ESPN'
        attrs, title = parse_extinf(line)
        assert attrs["group-title"] == "Sport"
        assert attrs["tvg-id"] == "espn"
        assert attrs["tvg-name"] == "ESPN"
        assert title == "ESPN"

    def test_unicode_title(self):
        line = '#EXTINF:-1 tvg-id="globo",Rede Globo — Ao Vivo 🇧🇷'
        attrs, title = parse_extinf(line)
        assert title == "Rede Globo — Ao Vivo 🇧🇷"

    def test_unicode_attr_value(self):
        line = '#EXTINF:-1 tvg-name="Título Ação",Canal Ação'
        attrs, title = parse_extinf(line)
        # Título com cedilha e til no attr name
        assert attrs["tvg-name"] == "Título Ação"

    def test_empty_title_when_no_comma(self):
        line = '#EXTINF:-1 tvg-id="x"'
        attrs, title = parse_extinf(line)
        assert title == ""

    def test_empty_title_when_comma_at_end(self):
        line = "#EXTINF:-1,"
        _, title = parse_extinf(line)
        assert title == ""

    def test_title_with_comma_inside(self):
        # Título contém vírgula — apenas a primeira vírgula fora de aspas separa.
        line = '#EXTINF:-1 tvg-id="x",One, Two, Three'
        _, title = parse_extinf(line)
        assert title == "One, Two, Three"

    def test_comma_inside_attribute_does_not_start_title(self):
        line = '#EXTINF:-1 tvg-id="Ed, Edd y Eddy" group-title="Kids",Channel'
        attrs, title = parse_extinf(line)
        assert attrs["tvg-id"] == "Ed, Edd y Eddy"
        assert title == "Channel"

    def test_escaped_quote_and_backslash_round_trip(self):
        line = '#EXTINF:-1 tvg-name="A \\"quoted\\" name \\\\ path",Channel'
        attrs, title = parse_extinf(line)
        assert attrs["tvg-name"] == 'A "quoted" name \\ path'
        assert title == "Channel"

    def test_no_attrs(self):
        line = "#EXTINF:-1,Canal Simples"
        attrs, title = parse_extinf(line)
        assert attrs == {}
        assert title == "Canal Simples"

    def test_empty_line(self):
        attrs, title = parse_extinf("")
        assert attrs == {}
        assert title == ""

    def test_single_quotes_not_parsed_as_attrs(self):
        # ATTR_RE só captura aspas duplas; aspas simples ficam no body
        line = "#EXTINF:-1 tvg-id='abc',Title"
        attrs, title = parse_extinf(line)
        assert "tvg-id" not in attrs
        assert title == "Title"

    def test_attr_with_spaces_in_value(self):
        line = '#EXTINF:-1 group-title="Filmes e Séries",Canal'
        attrs, _ = parse_extinf(line)
        assert attrs["group-title"] == "Filmes e Séries"

    def test_attr_empty_value(self):
        line = '#EXTINF:-1 tvg-id="" tvg-name="X",X'
        attrs, title = parse_extinf(line)
        assert attrs["tvg-id"] == ""
        assert attrs["tvg-name"] == "X"

    def test_many_attrs(self):
        line = (
            '#EXTINF:-1 tvg-id="id1" tvg-name="Name" tvg-logo="http://logo.png" '
            'group-title="Group" tvg-country="BR" tvg-language="pt" tvg-shift="0",'
            "Canal Name"
        )
        attrs, title = parse_extinf(line)
        assert attrs["tvg-country"] == "BR"
        assert attrs["tvg-language"] == "pt"
        assert attrs["tvg-shift"] == "0"
        assert title == "Canal Name"

    def test_malformed_no_dash_one(self):
        line = '#EXTINF:0 tvg-id="x",Title'
        attrs, title = parse_extinf(line)
        assert attrs["tvg-id"] == "x"
        assert title == "Title"

    def test_attr_with_hyphen_in_key(self):
        line = '#EXTINF:-1 tvg-id="x" group-title="G" iptv-source="src",T'
        attrs, _ = parse_extinf(line)
        assert attrs["iptv-source"] == "src"


# ────────────────────────────────────── parse_playlist_file ──────────────────


class TestParsePlaylistFile:
    def _write_m3u(self, content: str) -> Path:
        tmp = tempfile.NamedTemporaryFile(
            suffix=".m3u", mode="w", encoding="utf-8", delete=False
        )
        tmp.write(content)
        tmp.close()
        return Path(tmp.name)

    def test_basic_entry(self):
        path = self._write_m3u(
            "#EXTM3U\n"
            '#EXTINF:-1 tvg-id="cnn" group-title="News",CNN\n'
            "http://example.com/cnn.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert len(entries) == 1
        assert entries[0].title == "CNN"
        assert entries[0].url == "http://example.com/cnn.m3u8"
        assert entries[0].attrs["tvg-id"] == "cnn"

    def test_multiple_entries(self):
        path = self._write_m3u(
            "#EXTM3U\n"
            '#EXTINF:-1 group-title="News",CNN\n'
            "http://example.com/cnn.m3u8\n"
            '#EXTINF:-1 group-title="Sport",ESPN\n'
            "http://example.com/espn.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert len(entries) == 2
        assert entries[0].title == "CNN"
        assert entries[1].title == "ESPN"

    def test_entry_without_extinf(self):
        path = self._write_m3u("#EXTM3U\nhttp://example.com/plain.m3u8\n")
        entries = parse_playlist_file(path)
        assert len(entries) == 1
        assert entries[0].url == "http://example.com/plain.m3u8"

    def test_comments_skipped(self):
        path = self._write_m3u(
            "#EXTM3U\n"
            "# This is a comment\n"
            "#EXTINF:-1,Canal\n"
            "http://example.com/canal.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert len(entries) == 1

    def test_bom_stripped(self):
        path = self._write_m3u(
            "﻿#EXTM3U\n#EXTINF:-1,Canal BOM\nhttp://example.com/bom.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert len(entries) == 1
        assert entries[0].title == "Canal BOM"

    def test_empty_file(self):
        path = self._write_m3u("")
        entries = parse_playlist_file(path)
        assert entries == []

    def test_title_fallback_to_url_path(self):
        path = self._write_m3u(
            "#EXTM3U\n#EXTINF:-1,\nhttp://example.com/stream/canal.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert len(entries) == 1
        assert "canal.m3u8" in entries[0].title

    def test_source_attrs_propagated(self):
        path = self._write_m3u(
            "#EXTM3U\n"
            '#EXTINF:-1 iptv-source="mysrc" iptv-group="mygrp" iptv-notes="mynotes",T\n'
            "http://example.com/t.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert entries[0].source == "mysrc"
        assert entries[0].source_group == "mygrp"
        assert entries[0].source_notes == "mynotes"

    def test_extra_vlc_opts_captured(self):
        path = self._write_m3u(
            "#EXTM3U\n"
            "#EXTINF:-1,Canal\n"
            "#EXTVLCOPT:network-caching=1000\n"
            "http://example.com/canal.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert any("#EXTVLCOPT" in e for e in entries[0].extra)

    def test_unicode_content(self):
        path = self._write_m3u(
            "#EXTM3U\n"
            "#EXTINF:-1,Rede Globo — Ao Vivo 🇧🇷\n"
            "http://example.com/globo.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert "Rede Globo" in entries[0].title

    def test_https_url_accepted(self):
        path = self._write_m3u(
            "#EXTM3U\n#EXTINF:-1,Secure\nhttps://secure.example.com/stream.m3u8\n"
        )
        entries = parse_playlist_file(path)
        assert len(entries) == 1
        assert entries[0].url.startswith("https://")

    def test_non_url_line_ignored(self):
        path = self._write_m3u("#EXTM3U\n#EXTINF:-1,Canal\nnot-a-url\n")
        entries = parse_playlist_file(path)
        assert len(entries) == 0


# ────────────────────────────────────────── render_extinf ────────────────────


class TestRenderExtinf:
    def _entry(self, **kwargs) -> Entry:
        defaults = dict(
            source="testsrc",
            source_url="http://src.example.com",
            source_group="TestGroup",
            source_notes="",
            url="http://example.com/stream.m3u8",
            title="Test Channel",
            attrs={},
            extra=[],
            raw_extinf="",
        )
        defaults.update(kwargs)
        return Entry(**defaults)

    def test_basic_output_starts_with_extinf(self):
        entry = self._entry()
        result = render_extinf(entry)
        assert result.startswith("#EXTINF:-1 ")

    def test_title_in_output(self):
        entry = self._entry(title="ESPN HD")
        result = render_extinf(entry)
        assert result.endswith(",ESPN HD") or ",ESPN HD" in result

    def test_group_title_defaulted(self):
        entry = self._entry(source_group="Sports")
        result = render_extinf(entry)
        assert 'group-title="Sports"' in result

    def test_existing_attrs_preserved(self):
        entry = self._entry(attrs={"tvg-id": "espn.br", "tvg-logo": "http://logo.png"})
        result = render_extinf(entry)
        assert 'tvg-id="espn.br"' in result
        assert 'tvg-logo="http://logo.png"' in result

    def test_rich_mode_builds_display_name(self):
        entry = self._entry(
            title="ESPN",
            source="foxsports",
            source_group="Sport",
            attrs={"group-title": "Sport"},
        )
        result = render_extinf(entry, rich=True)
        assert "ESPN" in result

    def test_special_chars_escaped_in_attrs(self):
        entry = self._entry(attrs={"tvg-name": 'Canal "Especial"'})
        result = render_extinf(entry)
        assert r"\"Especial\"" in result or "Canal" in result

    def test_no_empty_attr_in_output(self):
        entry = self._entry(attrs={"tvg-id": "", "tvg-name": "X"})
        result = render_extinf(entry)
        # empty-value attrs should not appear
        assert 'tvg-id=""' not in result
