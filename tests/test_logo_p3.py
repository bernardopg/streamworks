"""P3: scanner de logos isolado da validação e relatório por execução."""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest
from conftest import make_m3u
import iptv_logo
import iptv_pipeline
from iptv_catalog import CatalogStore
from iptv_logo import LogoResult


def test_logo_reference_validation_rejects_playlist_garbage() -> None:
    assert iptv_logo.normalize_logo_reference("https://cdn.example/logo.png")
    assert iptv_logo.normalize_logo_reference(" hhttps://cdn.example/logo.png ") == ""
    assert iptv_logo.normalize_logo_reference("height=") == ""
    assert iptv_logo.normalize_logo_reference(":") == ""


def test_logo_candidates_use_inferred_country_and_transliterate_title() -> None:
    candidates = iptv_logo.logo_candidates(
        title="Televisión México HD", tvg_id="television.mx", country_code="mx"
    )
    assert candidates[0][0].endswith("/countries/mexico/television-mexico-mx.png")
    assert "/brazil/" not in candidates[0][0]


def test_explicit_logo_only_adds_fallback_when_requested() -> None:
    explicit = "https://cdn.example/channel.png"
    primary = iptv_logo.logo_candidates(
        title="Notícias Central", tvg_id="noticias.br", explicit_url=explicit
    )
    with_fallback = iptv_logo.logo_candidates(
        title="Notícias Central",
        tvg_id="noticias.br",
        explicit_url=explicit,
        country_code="br",
        fallback_with_explicit=True,
    )
    assert primary == [(explicit, "playlist_explicit", 1)]
    assert len(with_fallback) > 1


def test_logo_scanner_blocks_private_or_invalid_urls_without_network():
    results = iptv_logo.run_logo_scan(
        urls=["http://127.0.0.1/logo.png", "file:///tmp/logo.png"], timeout_seconds=1
    )
    assert results["http://127.0.0.1/logo.png"].status == "blocked"
    assert results["file:///tmp/logo.png"].status == "blocked"


def test_logo_scanner_acquires_global_slot_before_starting_request(monkeypatch):
    active = 0
    peak = 0

    async def fake_scan_one(_session, url, _max_bytes, _validators=("", "")):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return LogoResult(url, "accessible", "image/png")

    monkeypatch.setattr(iptv_logo, "_scan_one", fake_scan_one)
    urls = [f"https://logos.example/{index}.png" for index in range(12)]
    results = iptv_logo.run_logo_scan(urls=urls, concurrency=3, max_per_host=2)

    assert len(results) == len(urls)
    assert peak == 3


class _FakeContent:
    def __init__(self, body: bytes):
        self.body = body

    async def read(self, _limit: int) -> bytes:
        return self.body


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str] | None = None, body=b""):
        self.status = status
        self.headers = headers or {}
        self.content = _FakeContent(body)
        self.released = False

    def release(self) -> None:
        self.released = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class _FakeSession:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    async def get(self, url, **kwargs):
        self.requests.append((url, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def test_scan_one_handles_success_validators_and_redirect() -> None:
    redirect = _FakeResponse(302, {"Location": "/final.png"})
    success = _FakeResponse(
        200,
        {"Content-Type": "image/png; charset=binary", "ETag": '"v2"'},
        b"png",
    )
    session = _FakeSession([redirect, success])

    result = asyncio.run(
        iptv_logo._scan_one(
            session, "https://logos.example/start.png", 10, ('"v1"', "yesterday")
        )
    )

    assert result.status == "accessible"
    assert result.final_url == "https://logos.example/final.png"
    assert result.bytes_count == 3
    assert result.etag == '"v2"'
    assert redirect.released is True
    assert session.requests[0][1]["headers"] == {
        "If-None-Match": '"v1"',
        "If-Modified-Since": "yesterday",
    }


def test_scan_one_classifies_http_content_and_size() -> None:
    cases = [
        (_FakeResponse(304), "not_modified"),
        (_FakeResponse(503), "inaccessible"),
        (_FakeResponse(200, {"Content-Type": "text/html"}), "invalid"),
        (_FakeResponse(200, {"Content-Type": "image/jpeg"}, b"1234"), "too_large"),
    ]
    for response, expected in cases:
        result = asyncio.run(
            iptv_logo._scan_one(
                _FakeSession([response]), "https://logos.example/logo.png", 3
            )
        )
        assert result.status == expected


def test_scan_one_blocks_redirect_and_network_error() -> None:
    blocked = asyncio.run(
        iptv_logo._scan_one(
            _FakeSession([_FakeResponse(302, {"Location": "http://127.0.0.1/x"})]),
            "https://logos.example/logo.png",
            10,
        )
    )
    failed = asyncio.run(
        iptv_logo._scan_one(
            _FakeSession([aiohttp.ClientError("boom")]),
            "https://logos.example/logo.png",
            10,
        )
    )
    redirects = [_FakeResponse(302, {"Location": "/again"}) for _ in range(4)]
    too_many = asyncio.run(
        iptv_logo._scan_one(
            _FakeSession(redirects), "https://logos.example/logo.png", 10
        )
    )

    assert blocked.status == "blocked"
    assert failed.status == "inaccessible"
    assert failed.error == "ClientError"
    assert too_many.error == "too_many_redirects"


def test_logo_url_publicity_and_scan_dedup_progress(monkeypatch) -> None:
    monkeypatch.setattr(
        iptv_logo.socket,
        "getaddrinfo",
        lambda *_a, **_k: [(None, None, None, None, ("8.8.8.8", 0))],
    )
    assert iptv_logo.is_public_logo_url("https://logos.example/a.png") is True
    monkeypatch.setattr(
        iptv_logo.socket,
        "getaddrinfo",
        lambda *_a, **_k: [(None, None, None, None, ("10.0.0.1", 0))],
    )
    assert iptv_logo.is_public_logo_url("https://logos.example/a.png") is False

    seen = []
    progress = []

    async def fake_scan(_session, url, _max_bytes, validators=("", "")):
        seen.append((url, validators))
        return LogoResult(url, "accessible")

    monkeypatch.setattr(iptv_logo, "_scan_one", fake_scan)
    result = iptv_logo.run_logo_scan(
        [" https://logos.example/a.png ", "https://logos.example/a.png", ""],
        validators={"https://logos.example/a.png": ('"tag"', "date")},
        progress=lambda done, total: progress.append((done, total)),
    )
    assert list(result) == ["https://logos.example/a.png"]
    assert seen == [("https://logos.example/a.png", ('"tag"', "date"))]
    assert progress == [(1, 1)]


def test_logo_security_boundaries_and_candidate_limit(monkeypatch) -> None:
    assert iptv_logo.normalize_logo_reference("http://127.0.0.1/logo.png") == ""
    assert iptv_logo._is_public_address("não-ip") is False
    assert iptv_logo.is_public_logo_url("file:///tmp/logo.png") is False
    monkeypatch.setattr(
        iptv_logo.socket,
        "getaddrinfo",
        lambda *_a, **_k: (_ for _ in ()).throw(iptv_logo.socket.gaierror()),
    )
    assert iptv_logo.is_public_logo_url("https://missing.example/logo.png") is False
    candidates = iptv_logo.logo_candidates(
        title="Canal Notícias HD", tvg_id="noticias.br", limit=1
    )
    assert len(candidates) == 1


def test_public_logo_resolver_rejects_private_and_closes() -> None:
    class Delegate:
        def __init__(self, rows):
            self.rows = rows
            self.closed = False

        async def resolve(self, *_args):
            return self.rows

        async def close(self):
            self.closed = True

    async def exercise():
        resolver = iptv_logo.PublicLogoResolver()
        private = Delegate([{"host": "10.0.0.1"}])
        resolver._delegate = private
        with pytest.raises(OSError, match="non-public"):
            await resolver.resolve("logos.example")
        await resolver.close()
        assert private.closed is True

        public = Delegate([{"host": "8.8.8.8"}])
        resolver._delegate = public
        assert await resolver.resolve("logos.example") == [{"host": "8.8.8.8"}]

    asyncio.run(exercise())


def test_logo_stage_writes_report_and_catalog_without_affecting_streams(
    project_env, monkeypatch
):
    current = project_env["current"]
    logo = "https://logos.example/channel.png"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", "https://stream.example/live.m3u8")).replace(
            'group-title="Test"', f'group-title="Test" tvg-logo="{logo}"'
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda **_kwargs: {
            logo: LogoResult(logo, "accessible", "image/png", 12, "a" * 64, 200)
        },
    )
    report = iptv_pipeline.scan_logos(current / "normalized.m3u")
    saved = json.loads(
        (
            project_env["reports"] / iptv_pipeline.today_str() / "logo_report.json"
        ).read_text(encoding="utf-8")
    )
    assert report["with_declared_logo"] == 1
    assert report["without_declared_logo"] == 0
    assert saved["statuses"] == {"accessible": 1}
    assert saved["by_source"] == {
        "normalized": {
            "streams": 1,
            "declared": 1,
            "accessible": 1,
            "inaccessible": 0,
            "not_tested": 0,
            "accessible_pct": 100.0,
        }
    }
    assert saved["by_country"] == {
        "unknown": {
            "streams": 1,
            "accessible": 1,
            "inaccessible": 0,
            "not_tested": 0,
            "accessible_pct": 100.0,
        }
    }
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        assert (
            store.connection.execute(
                "SELECT count(*) FROM logo_observations"
            ).fetchone()[0]
            >= 1
        )


def test_logo_stage_reuses_fresh_catalog_observation(project_env, monkeypatch):
    current = project_env["current"]
    logo = "https://logos.example/channel.png"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", "https://stream.example/live.m3u8")).replace(
            'group-title="Test"', f'group-title="Test" tvg-logo="{logo}"'
        ),
        encoding="utf-8",
    )
    calls = 0

    def fake_scan(**_kwargs):
        nonlocal calls
        calls += 1
        return {logo: LogoResult(logo, "accessible", "image/png", 12, "b" * 64, 200)}

    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", fake_scan)
    iptv_pipeline.scan_logos(current / "normalized.m3u")
    cached = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert calls == 1
    assert cached["cached"] == 1
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        assert (
            store.connection.execute(
                "SELECT COUNT(DISTINCT run_id) FROM logo_observations"
            ).fetchone()[0]
            == 2
        )


def test_logo_stage_revalidates_expired_asset_with_http_validators(
    project_env, monkeypatch
):
    current = project_env["current"]
    logo = "https://logos.example/channel.png"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", "https://stream.example/live.m3u8")).replace(
            'group-title="Test"', f'group-title="Test" tvg-logo="{logo}"'
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda **_kwargs: {
            logo: LogoResult(
                logo,
                "accessible",
                "image/png",
                12,
                "c" * 64,
                200,
                etag='"asset-v1"',
                last_modified="Wed, 15 Jul 2026 12:00:00 GMT",
            )
        },
    )
    iptv_pipeline.scan_logos(current / "normalized.m3u")
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        store.connection.execute(
            "UPDATE logo_observations SET expires_at='2000-01-01T00:00:00+00:00'"
        )

    def not_modified(**kwargs):
        assert kwargs["validators"][logo] == (
            '"asset-v1"',
            "Wed, 15 Jul 2026 12:00:00 GMT",
        )
        return {
            logo: LogoResult(
                logo,
                "not_modified",
                http_status=304,
                etag='"asset-v1"',
                last_modified="Wed, 15 Jul 2026 12:00:00 GMT",
            )
        }

    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", not_modified)
    report = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert report["revalidated_not_modified"] == 1
    assert report["statuses"] == {"accessible": 1}


def test_logo_catalog_never_persists_query_values(project_env, monkeypatch):
    current = project_env["current"]
    logo = "https://logos.example/channel.png?token=top-secret&size=large"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", "https://stream.example/live.m3u8")).replace(
            'group-title="Test"', f'group-title="Test" tvg-logo="{logo}"'
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda **_kwargs: {logo: LogoResult(logo, "accessible", "image/png")},
    )
    iptv_pipeline.scan_logos(current / "normalized.m3u")
    path = project_env["data"] / "catalog.db"
    with CatalogStore(path) as store:
        row = store.connection.execute(
            "SELECT canonical_url,original_url_ref FROM logo_assets"
        ).fetchone()
        assert row["canonical_url"].startswith("logo:")
        assert "top-secret" not in row["original_url_ref"]
        assert "size=large" not in row["original_url_ref"]
    for stored in (path, path.with_name(path.name + "-wal")):
        if stored.exists():
            contents = stored.read_bytes()
            assert b"top-secret" not in contents


def test_logo_stage_does_not_change_functional_eligibility(project_env, monkeypatch):
    current = project_env["current"]
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", "https://stream.example/live.m3u8")), encoding="utf-8"
    )
    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", lambda **_kwargs: {})
    report = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert report["streams_total"] == 1
    assert report["with_declared_logo"] == 0
    assert not (current / "functional.m3u").exists()


def _scan_only(accessible_url: str):
    """Mock de scan: só ``accessible_url`` responde; o resto é 404 (inclusive
    os candidatos curados gerados por adivinhação)."""

    def scan(*, urls, **_kwargs):
        return {
            url: (
                LogoResult(url, "accessible", "image/png", 12, "a" * 64, 200)
                if url == accessible_url
                else LogoResult(url, "inaccessible", "", 0, "", 404)
            )
            for url in urls
        }

    return scan


def test_logo_stage_lets_a_channel_inherit_a_sibling_logo(project_env, monkeypatch):
    """O mesmo canal em outra fonte não precisa de nova requisição para ter logo."""
    current = project_env["current"]
    good = "https://logos.example/globo.png"
    dead = "https://logos.example/quebrada.png"
    current.joinpath("normalized.m3u").write_text(
        "#EXTM3U\n"
        f'#EXTINF:-1 tvg-id="globo.br" tvg-country="br" group-title="A" tvg-logo="{good}",Globo HD\n'
        "https://a.example/live.m3u8\n"
        f'#EXTINF:-1 tvg-id="globo.br" tvg-country="br" group-title="B" tvg-logo="{dead}",Globo FHD\n'
        "https://b.example/live.m3u8\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", _scan_only(good))

    report = iptv_pipeline.scan_logos(current / "normalized.m3u")

    assert report["streams_with_accessible_logo"] == 1
    assert report["reused_from_sibling"] == 1
    assert report["streams_with_logo_after_reuse"] == 2
    assert report["adopted_logos"] == 1


def test_sibling_reuse_never_crosses_countries_and_can_be_disabled(
    project_env, monkeypatch
):
    current = project_env["current"]
    good = "https://logos.example/record-br.png"
    dead = "https://logos.example/record-pt.png"
    playlist = (
        "#EXTM3U\n"
        f'#EXTINF:-1 tvg-country="br" group-title="A" tvg-logo="{good}",Record HD\n'
        "https://a.example/live.m3u8\n"
        f'#EXTINF:-1 tvg-country="pt" group-title="B" tvg-logo="{dead}",Record HD\n'
        "https://b.example/live.m3u8\n"
    )
    current.joinpath("normalized.m3u").write_text(playlist, encoding="utf-8")
    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", _scan_only(good))

    assert (
        iptv_pipeline.scan_logos(current / "normalized.m3u")["reused_from_sibling"] == 0
    )

    monkeypatch.setattr(iptv_pipeline, "DEFAULT_LOGO_SIBLING_REUSE", False)
    current.joinpath("normalized.m3u").write_text(
        playlist.replace('tvg-country="pt"', 'tvg-country="br"'), encoding="utf-8"
    )
    report = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert report["sibling_reuse_enabled"] is False
    assert report["reused_from_sibling"] == 0
