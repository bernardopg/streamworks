"""Ramos de borda de logos: cache, índices, assinaturas de imagem e scanner."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

import iptv_logo
from iptv_logo import ChannelLogoIndex, LogoResult, TvLogoIndex


def test_logo_cache_failure_is_silent(tmp_path):
    blocker = tmp_path / "arquivo"
    blocker.write_text("não é diretório")
    iptv_logo._cache_logo_body(blocker / "cache", "https://a.example/l.png", b"x", "")
    assert blocker.read_text() == "não é diretório"


def test_channel_index_ranks_records_and_ignores_bad_sizes():
    index = ChannelLogoIndex.from_records(
        [
            {
                "channel": "Globo.br",
                "url": "https://a.example/big.png",
                "width": 400,
                "height": 400,
            },
            {"channel": "Globo.br", "url": "https://a.example/bad.png", "width": "x"},
            {
                "channel": "Globo.br",
                "url": "https://a.example/small.png",
                "width": 10,
                "height": 10,
            },
        ]
    )
    assert index.lookup("Globo.br") == "https://a.example/big.png"
    assert index.lookup("   ") == ""


def test_tv_logo_index_skips_paths_without_country_or_slug():
    index = TvLogoIndex.from_paths(
        [
            "countries/brazil/globo.png",
            "countries/brazil/-br.png",
            "countries/brazil/sbt-br.png",
        ]
    )
    assert index.entries == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"schema": "outro/v9", "paths": []},
        {"schema": "tv-logo-index/v1", "paths": "countries/x.png"},
        {"schema": "tv-logo-index/v1", "paths": [1]},
    ],
)
def test_logo_index_cache_rejects_foreign_payload(tmp_path, payload):
    path = tmp_path / "index.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert iptv_logo._read_logo_index_cache(path) is None


@pytest.mark.parametrize(
    "body",
    [
        {"truncated": True, "tree": []},
        {"truncated": False, "tree": [{"path": "README.md", "type": "blob"}]},
    ],
)
def test_logo_index_refuses_partial_or_empty_tree(tmp_path, monkeypatch, body):
    class Response:
        headers: dict[str, str] = {}

        def read(self):
            return json.dumps(body).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr(iptv_logo, "urlopen", lambda *_a, **_k: Response())
    index = iptv_logo.load_tv_logo_index(tmp_path / "cache.json", ttl_seconds=0)
    assert index.entries == 0
    assert index.error == "ValueError"
    assert not (tmp_path / "cache.json").exists()


def test_public_ip_logo_is_kept():
    assert (
        iptv_logo.normalize_logo_reference("http://8.8.8.8/logo.png")
        == "http://8.8.8.8/logo.png"
    )


def test_logo_aliases_deduplicate_urls(tmp_path):
    path = tmp_path / "aliases.txt"
    path.write_text(
        "br|globo|https://a.example/g.png\nBR|Globo|https://a.example/g.png\n",
        encoding="utf-8",
    )
    assert iptv_logo.load_logo_aliases(path) == {
        "br": {"globo": ["https://a.example/g.png"]}
    }


def test_candidates_stop_at_limit_inside_alias_overlay():
    slug = iptv_logo._logo_lookup_slugs("Globo", "", "br", "")[0]
    explicit = "https://a.example/x.png"
    values = iptv_logo.logo_candidates(
        title="Globo",
        explicit_url=explicit,
        fallback_with_explicit=True,
        country_code="br",
        limit=2,
        alias_index={"br": {slug: [explicit, "https://b.example/y.png"]}},
    )
    assert values == [
        (explicit, "playlist_explicit", 1),
        ("https://b.example/y.png", "curated_alias", 3),
    ]


def test_candidates_skip_indexed_url_already_declared():
    index = TvLogoIndex.from_paths(["countries/brazil/globo-br.png"])
    slugs = iptv_logo._logo_lookup_slugs("Globo", "", "br", "")
    indexed = index.lookup("br", slugs)[0]
    values = iptv_logo.logo_candidates(
        title="Globo",
        explicit_url=indexed,
        fallback_with_explicit=True,
        country_code="br",
        index=index,
    )
    assert values == [(indexed, "playlist_explicit", 1)]


@pytest.mark.parametrize(
    ("content_type", "body", "expected"),
    [
        ("", b"\xff\xd8\xff\xe0", True),
        ("image/jpeg", b"\x89PNG\r\n\x1a\n", False),
        ("application/octet-stream", b"GIF89a....", True),
        ("", b"RIFF\x00\x00\x00\x00WEBPVP8 ", True),
        ("image/bmp", b"BM\x00\x00", True),
        ("", b"\x00\x00\x01\x00\x01\x00", True),
        ("image/svg+xml", b"  <svg xmlns='x'/>", True),
        ("image/svg+xml", b"<?xml version='1.0'?><svg/>", True),
        ("image/svg+xml", b"<html>", False),
    ],
)
def test_image_signatures(content_type, body, expected):
    assert iptv_logo._valid_image_payload(content_type, body) is expected


def test_scanner_without_user_agent_uses_cache_and_paces_sensitive_host(
    monkeypatch, tmp_path
):
    seen: list[tuple[str, object, float]] = []

    async def fake_scan_one(_session, url, _max_bytes, _validator, *, cache_dir):
        seen.append((url, cache_dir, time.monotonic()))
        return LogoResult(url, "accessible", "image/png")

    monkeypatch.setattr(iptv_logo, "_scan_one", fake_scan_one)
    results = asyncio.run(
        iptv_logo.scan_logo_urls(
            ["https://cdn.example/a.png", "https://cdn.example/b.png"],
            user_agent="",
            cache_dir=tmp_path,
            rate_limited_hosts=frozenset({"cdn.example"}),
            rate_limited_host_interval_seconds=0.05,
        )
    )
    assert set(results) == {"https://cdn.example/a.png", "https://cdn.example/b.png"}
    assert all(cache_dir == tmp_path for _url, cache_dir, _at in seen)
    assert seen[1][2] - seen[0][2] >= 0.04
