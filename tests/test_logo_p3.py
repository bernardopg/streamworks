"""P3: scanner de logos isolado da validação e relatório por execução."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest
from conftest import make_m3u

import iptv_logo
import iptv_pipeline
from iptv_catalog import CatalogStore
from iptv_logo import LogoResult


def test_retry_after_seconds_accepts_delta_http_date_and_invalid_values() -> None:
    assert iptv_logo._retry_after_seconds("") == 0
    assert iptv_logo._retry_after_seconds("12.5") == 12.5
    assert iptv_logo._retry_after_seconds("-1") == 0
    assert iptv_logo._retry_after_seconds("invalid") == 0
    assert (
        iptv_logo._retry_after_seconds(
            "Thu, 01 Jan 1970 00:01:00 GMT",
            now=0,
        )
        == 60
    )


def test_logo_reference_validation_rejects_playlist_garbage() -> None:
    assert iptv_logo.normalize_logo_reference("https://cdn.example/logo.png")
    assert iptv_logo.normalize_logo_reference(" hhttps://cdn.example/logo.png ") == ""
    assert iptv_logo.normalize_logo_reference("height=") == ""
    assert iptv_logo.normalize_logo_reference(":") == ""


def test_logo_candidates_use_inferred_country_and_transliterate_title() -> None:
    index = iptv_logo.TvLogoIndex.from_paths(
        ["countries/mexico/television-mexico-mx.png"], tree_sha="abc123"
    )
    candidates = iptv_logo.logo_candidates(
        title="Televisión México HD",
        tvg_id="television.mx",
        country_code="mx",
        index=index,
    )
    expected_url = (
        "https://raw.githubusercontent.com/tv-logo/tv-logos/abc123/"
        "countries/mexico/television-mexico-mx.png"
    )
    assert candidates == [
        (
            expected_url,
            "curated_indexed",
            3,
        )
    ]
    assert "/brazil/" not in candidates[0][0]


def test_explicit_logo_only_adds_fallback_when_requested() -> None:
    explicit = "https://cdn.example/channel.png"
    index = iptv_logo.TvLogoIndex.from_paths(
        ["countries/brazil/noticias-central-br.png"]
    )
    primary = iptv_logo.logo_candidates(
        title="Notícias Central", tvg_id="noticias.br", explicit_url=explicit
    )
    with_fallback = iptv_logo.logo_candidates(
        title="Notícias Central",
        tvg_id="noticias.br",
        explicit_url=explicit,
        country_code="br",
        fallback_with_explicit=True,
        index=index,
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
        b"\x89PNG\r\n\x1a\n",
    )
    session = _FakeSession([redirect, success])

    result = asyncio.run(
        iptv_logo._scan_one(
            session, "https://logos.example/start.png", 10, ('"v1"', "yesterday")
        )
    )

    assert result.status == "accessible"
    assert result.final_url == "https://logos.example/final.png"
    assert result.bytes_count == 8
    assert result.etag == '"v2"'
    assert redirect.released is True
    assert session.requests[0][1]["headers"] == {
        "If-None-Match": '"v1"',
        "If-Modified-Since": "yesterday",
    }


def test_scan_one_accepts_magic_verified_octet_stream_image() -> None:
    for body in (
        b"\x89PNG\r\n\x1a\n",
        b"\x00\x00\x00\x18ftypavif",
    ):
        result = asyncio.run(
            iptv_logo._scan_one(
                _FakeSession(
                    [
                        _FakeResponse(
                            200,
                            {"Content-Type": "application/octet-stream"},
                            body,
                        )
                    ]
                ),
                "https://logos.example/logo",
                16,
            )
        )
        assert result.status == "accessible"


def test_scan_one_rejects_video_ftyp_as_octet_stream_logo() -> None:
    result = asyncio.run(
        iptv_logo._scan_one(
            _FakeSession(
                [
                    _FakeResponse(
                        200,
                        {"Content-Type": "application/octet-stream"},
                        b"\x00\x00\x00\x18ftypmp42",
                    )
                ]
            ),
            "https://logos.example/logo",
            16,
        )
    )
    assert result.status == "invalid"
    assert result.error == "invalid_image_payload"


def test_scan_one_classifies_http_content_and_size() -> None:
    cases = [
        (_FakeResponse(304), "not_modified"),
        (_FakeResponse(503), "inaccessible"),
        (_FakeResponse(200, {"Content-Type": "text/html"}), "invalid"),
        (_FakeResponse(200, {"Content-Type": "image/png"}, b""), "invalid"),
        (_FakeResponse(200, {"Content-Type": "image/png"}, b"bad"), "invalid"),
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
        title="Canal Notícias HD",
        tvg_id="noticias.br",
        limit=1,
        index=iptv_logo.TvLogoIndex.from_paths(["countries/brazil/noticias-br.png"]),
    )
    assert len(candidates) == 1


def test_tv_logo_index_matches_only_real_files_and_unique_aliases() -> None:
    index = iptv_logo.TvLogoIndex.from_paths(
        [
            "countries/brazil/globo-news-hd-br.png",
            "countries/brazil/record-news-br.png",
            "countries/australia/foxtel-movies/foxtel-80s-classics-au.png",
            "countries/united-states/obsolete/old-channel-us.png",
            "countries/brazil/0_all_logos_mosaic.md",
            "countries/unknown/fake-br.png",
        ],
        tree_sha="tree-sha",
    )

    matched = iptv_logo.logo_candidates(
        title="Globo News FHD", tvg_id="globo-news.br", country_code="br", index=index
    )
    missing = iptv_logo.logo_candidates(
        title="Logo Inventada", tvg_id="inventada.br", country_code="br", index=index
    )

    assert len(matched) == 1
    assert matched[0][0].endswith("/tree-sha/countries/brazil/globo-news-hd-br.png")
    assert index.lookup("au", ["foxtel-80s-classics"])[0].endswith(
        "/countries/australia/foxtel-movies/foxtel-80s-classics-au.png"
    )
    assert index.lookup("us", ["old-channel"]) == []
    assert missing == []


def test_tv_logo_index_uses_fresh_cache_without_network(
    tmp_path: Path, monkeypatch
) -> None:
    cache = tmp_path / "tv-logos.json"
    cache.write_text(
        json.dumps(
            {
                "schema": "tv-logo-index/v1",
                "fetched_at": int(iptv_logo.time.time()),
                "etag": '"v1"',
                "tree_sha": "cached-sha",
                "paths": ["countries/brazil/globo-br.png"],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        iptv_logo,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("fresh cache must not use network"),
    )

    index = iptv_logo.load_tv_logo_index(cache)

    assert index.source == "cache"
    assert index.entries == 1
    assert index.lookup("br", ["globo"])[0].endswith(
        "/cached-sha/countries/brazil/globo-br.png"
    )


def test_tv_logo_index_fetches_verified_tree_and_falls_back_to_stale(
    tmp_path: Path, monkeypatch
) -> None:
    cache = tmp_path / "tv-logos.json"

    class Response:
        def __init__(self) -> None:
            self.headers = {"ETag": '"remote-v1"'}

        def read(self) -> bytes:
            return json.dumps(
                {
                    "sha": "remote-sha",
                    "truncated": False,
                    "tree": [
                        {
                            "path": "countries/world-latin-america/globo-br.png",
                            "type": "blob",
                        },
                        {"path": "README.md", "type": "blob"},
                    ],
                }
            ).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr(iptv_logo, "urlopen", lambda *_args, **_kwargs: Response())
    remote = iptv_logo.load_tv_logo_index(cache, ttl_seconds=0)
    assert remote.source == "remote"
    assert remote.entries == 1
    assert remote.lookup("br", ["globo"])[0].endswith(
        "/remote-sha/countries/world-latin-america/globo-br.png"
    )

    monkeypatch.setattr(
        iptv_logo,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("offline")),
    )
    future = iptv_logo.time.time() + 10
    monkeypatch.setattr(iptv_logo.time, "time", lambda: future)
    stale = iptv_logo.load_tv_logo_index(cache, ttl_seconds=0)
    assert stale.source == "stale"
    assert stale.entries == 1
    assert stale.error == "OSError"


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
            "declared": 1,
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
        # O merge/normalize são donos da proveniência. Regravar todas as origens
        # no estágio de logos causava dezenas de milhões de leituras aleatórias
        # no catálogo de produção (6,8 GB) sem acrescentar informação.
        assert (
            store.connection.execute("SELECT count(*) FROM stream_origins").fetchone()[
                0
            ]
            == 0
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


def test_logo_stage_compacts_repeated_definitive_zero_access_host(
    project_env, monkeypatch
):
    current = project_env["current"]
    logos = [f"https://dead.example/{number}.png" for number in range(2)]
    current.joinpath("normalized.m3u").write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 tvg-logo="{logo}",Canal {number}\n'
            f"https://stream.example/{number}.m3u8\n"
            for number, logo in enumerate(logos)
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_LOGO_DEAD_HOST_MIN_URLS", 2)
    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda **kwargs: {
            url: LogoResult(url, "inaccessible", http_status=404)
            for url in kwargs["urls"]
        },
    )

    first = iptv_pipeline.scan_logos(current / "normalized.m3u")
    second = iptv_pipeline.scan_logos(current / "normalized.m3u")

    assert first["zero_access_hosts"] == 1
    assert first["suppressed_logo_observations"] == 0
    assert second["cached"] == 2
    assert second["zero_access_hosts"] == 1
    assert second["suppressed_logo_observations"] == 1
    assert second["suppressed_logo_hosts"] == 1
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        assert (
            store.connection.execute(
                "SELECT COUNT(*) FROM logo_observations WHERE run_id=?",
                (second["run_id"],),
            ).fetchone()[0]
            == 1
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


def test_logo_stage_keeps_last_accessible_logo_when_budget_defers(
    project_env, monkeypatch
):
    current = project_env["current"]
    logo = "https://i.imgur.com/channel.png"
    current.joinpath("normalized.m3u").write_text(
        make_m3u(("one", "Canal", "https://stream.example/live.m3u8")).replace(
            'group-title="Test"', f'group-title="Test" tvg-logo="{logo}"'
        ),
        encoding="utf-8",
    )
    # ETag em Latin-1 chega do aiohttp com surrogate e não pode abortar o
    # registro das observações do run.
    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda **_kwargs: {
            logo: LogoResult(
                logo, "accessible", "image/png", 12, http_status=200, etag='"v\udce9"'
            )
        },
    )
    first = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert first["statuses"] == {"accessible": 1}
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        store.connection.execute(
            "UPDATE logo_observations SET expires_at='2000-01-01T00:00:00+00:00'"
        )

    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda **_kwargs: {logo: LogoResult(logo, "deferred", error="host_budget")},
    )
    second = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert second["statuses"] == {"accessible": 1}
    assert second["cached"] == 1
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        # A validade vencida é mantida para a URL voltar à fila do orçamento.
        expires = {
            row[0]
            for row in store.connection.execute(
                "SELECT expires_at FROM logo_observations"
            )
        }
        assert expires == {"2000-01-01T00:00:00+00:00"}
        # Observações "deferred" antigas não escondem o último accessible.
        store.connection.execute(
            "UPDATE logo_observations SET status='deferred', "
            "checked_at='2999-01-01T00:00:00+00:00' WHERE run_id=?",
            (second["run_id"],),
        )
    third = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert third["statuses"] == {"accessible": 1}


def test_logo_scan_queue_starts_with_never_checked_and_stalest(
    project_env, monkeypatch
):
    current = project_env["current"]
    logos = [f"https://i.imgur.com/{name}.png" for name in ("a", "b", "c")]
    rows = [
        (f"s{index}", f"Canal {index}", f"https://stream.example/{index}.m3u8")
        for index in range(3)
    ]
    playlist = make_m3u(*rows)
    for index, logo in enumerate(logos):
        playlist = playlist.replace(
            f'tvg-id="s{index}"', f'tvg-id="s{index}" tvg-logo="{logo}"', 1
        )
    current.joinpath("normalized.m3u").write_text(playlist, encoding="utf-8")
    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda **kwargs: {
            url: LogoResult(url, "accessible", "image/png", 1, http_status=200)
            for url in kwargs["urls"]
        },
    )
    iptv_pipeline.scan_logos(current / "normalized.m3u")
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        store.connection.execute(
            "UPDATE logo_observations SET expires_at='2000-01-01T00:00:00+00:00', "
            "checked_at=CASE WHEN logo_key=(SELECT logo_key FROM logo_assets "
            "WHERE original_url_ref LIKE '%/a.png') THEN '2026-01-02' "
            "ELSE '2026-01-01' END"
        )
        # "c" nunca foi observada: deve abrir a fila.
        store.connection.execute(
            "DELETE FROM logo_observations WHERE logo_key=(SELECT logo_key "
            "FROM logo_assets WHERE original_url_ref LIKE '%/c.png')"
        )
    seen: list[list[str]] = []

    def record(**kwargs):
        seen.append(list(kwargs["urls"]))
        return {url: LogoResult(url, "deferred") for url in kwargs["urls"]}

    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", record)
    iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert seen[0] == [logos[2], logos[1], logos[0]]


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


def test_logo_unmatched_report_ranks_exact_titles_without_urls_or_tokens(
    project_env, monkeypatch
) -> None:
    unsafe_title = "https://leak.test/channel?token=title-secret"
    safe_title = iptv_pipeline._safe_logo_report_title(unsafe_title)
    assert safe_title.startswith("title-")
    assert "title-secret" not in safe_title

    current = project_env["current"]
    current.joinpath("normalized.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-country="br" iptv-source="source-a",Record News HD\n'
        "https://stream.example/one.m3u8?token=never-report\n"
        '#EXTINF:-1 tvg-country="br" iptv-source="source-a",Record News FHD\n'
        "https://stream.example/two.m3u8\n"
        '#EXTINF:-1 tvg-country="br" iptv-source="source-b",Record News\n'
        "https://stream.example/three.m3u8\n"
        '#EXTINF:-1 tvg-country="br" iptv-source="source-c",Globo HD\n'
        "https://stream.example/four.m3u8\n",
        encoding="utf-8",
    )
    index = iptv_logo.TvLogoIndex.from_paths(
        ["countries/brazil/globo-br.png"], tree_sha="fixed-sha"
    )
    monkeypatch.setattr(iptv_pipeline, "load_tv_logo_index", lambda *_a, **_k: index)
    monkeypatch.setattr(
        iptv_pipeline,
        "run_logo_scan",
        lambda *, urls, **_kwargs: {
            url: LogoResult(url, "accessible", "image/png") for url in urls
        },
    )

    report = iptv_pipeline.scan_logos(current / "normalized.m3u")
    unmatched_path = (
        project_env["reports"] / iptv_pipeline.today_str() / "logo_unmatched.json"
    )
    unmatched = json.loads(unmatched_path.read_text(encoding="utf-8"))

    assert report["index_unmatched_entries"] == 3
    assert report["index_unmatched_unique_titles"] == 1
    assert unmatched["matching_policy"] == "country_plus_exact_alias"
    assert unmatched["fuzzy_matching"] is False
    assert unmatched["rows"] == [
        {
            "country": "br",
            "normalized_title": "record news",
            "streams": 3,
            "sources": [
                {"name": "source-a", "streams": 2},
                {"name": "source-b", "streams": 1},
            ],
        }
    ]
    raw = unmatched_path.read_text(encoding="utf-8")
    assert "https://" not in raw
    assert "never-report" not in raw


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

    assert report["streams_with_accessible_logo_before_reuse"] == 1
    assert report["streams_with_accessible_logo"] == 2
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


def test_logo_index_revalidates_on_304_and_falls_back_when_empty(
    tmp_path, monkeypatch
) -> None:
    from urllib.error import HTTPError

    # `HTTPError` herda de `tempfile._TemporaryFileWrapper`: descartado sem
    # `close()`, o deallocator emite ResourceWarning, que o `-W error` do CI
    # transforma em falha no Python 3.14.
    raised: list[HTTPError] = []

    def raise_http(code: int, msg: str):
        def _raise(*_a, **_k):
            error = HTTPError("https://api.github.test", code, msg, {}, None)
            raised.append(error)
            raise error

        return _raise

    cache = tmp_path / "tv_logos_index.json"
    cache.write_text(
        json.dumps(
            {
                "schema": iptv_logo._CURATED_LOGO_CACHE_SCHEMA,
                "fetched_at": 0,
                "tree_sha": "sha-antigo",
                "etag": 'W/"abc"',
                "paths": ["countries/world-latin-america/globo-br.png"],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_logo, "urlopen", raise_http(304, "not modified"))

    revalidated = iptv_logo.load_tv_logo_index(cache, ttl_seconds=0)

    assert revalidated.source == "revalidated"
    assert revalidated.entries == 1
    assert json.loads(cache.read_text(encoding="utf-8"))["fetched_at"] > 0

    cache.unlink()
    monkeypatch.setattr(iptv_logo, "urlopen", raise_http(503, "down"))
    empty = iptv_logo.load_tv_logo_index(cache, ttl_seconds=0)

    assert empty.entries == 0
    assert empty.error == "HTTPError:503"

    for error in raised:
        error.close()


# ─────────────── índice de logos por tvg-id (iptv-org/api/logos.json) ────────


_LOGO_RECORDS = [
    {
        "channel": "Globo.br",
        "feed": None,
        "in_use": True,
        "width": 200,
        "height": 200,
        "url": "https://cdn.example/globo-small.png",
    },
    {
        "channel": "Globo.br",
        "feed": "HD",
        "in_use": True,
        "width": 512,
        "height": 512,
        "url": "https://cdn.example/globo-big.png",
    },
    {
        "channel": "Retired.br",
        "feed": None,
        "in_use": False,
        "width": 800,
        "height": 800,
        "url": "https://cdn.example/retired.png",
    },
    {
        "channel": "NoUrl.br",
        "feed": None,
        "in_use": True,
        "width": 10,
        "height": 10,
        "url": "",
    },
]


def test_channel_logo_index_prefers_in_use_and_highest_resolution() -> None:
    index = iptv_logo.ChannelLogoIndex.from_records(_LOGO_RECORDS, source="memory")

    assert index.lookup("Globo.br") == "https://cdn.example/globo-big.png"
    # Um logo aposentado ainda serve quando é o único disponível.
    assert index.lookup("Retired.br") == "https://cdn.example/retired.png"
    assert index.lookup("NoUrl.br") == ""
    assert index.lookup("Ausente.br") == ""
    assert index.entries == 2


def test_channel_logo_index_matches_feed_suffix_by_base_id() -> None:
    """Playlists escrevem ``Canal.br@Leste``; o catálogo de logos usa a base."""
    index = iptv_logo.ChannelLogoIndex.from_records(_LOGO_RECORDS, source="memory")

    assert index.lookup("Globo.br@Leste") == "https://cdn.example/globo-big.png"


def test_logo_candidates_rank_exact_id_above_fuzzy_title_match() -> None:
    """O casamento por id é exato; o do índice curado é por nome normalizado."""
    curated = iptv_logo.TvLogoIndex.from_paths(
        ["countries/brazil/globo-br.png"], source="memory"
    )
    channels = iptv_logo.ChannelLogoIndex.from_records(_LOGO_RECORDS, source="memory")

    candidates = iptv_logo.logo_candidates(
        title="Globo",
        tvg_id="Globo.br",
        country_code="br",
        index=curated,
        channel_index=channels,
    )

    origins = [origin for _url, origin, _priority in candidates]
    assert origins[0] == "iptv_org_channel"
    assert "curated_indexed" in origins
    assert candidates[0][0] == "https://cdn.example/globo-big.png"


def test_logo_candidates_keep_declared_logo_first() -> None:
    channels = iptv_logo.ChannelLogoIndex.from_records(_LOGO_RECORDS, source="memory")

    candidates = iptv_logo.logo_candidates(
        title="Globo",
        tvg_id="Globo.br",
        explicit_url="https://broadcaster.example/declarada.png",
        fallback_with_explicit=True,
        channel_index=channels,
    )

    assert candidates[0] == (
        "https://broadcaster.example/declarada.png",
        "playlist_explicit",
        1,
    )
    assert any(origin == "iptv_org_channel" for _u, origin, _p in candidates)


def test_logo_denoise_strips_source_and_container_noise() -> None:
    denoise = iptv_logo._denoise_logo_title
    tokens = iptv_logo._source_noise_tokens
    assert denoise("JTBC Brasil BR TenorioABS", tokens("br-tenorioabs"), "us") == "jtbc"
    assert (
        denoise(
            "Disney Channel Latin America Infantil disc iptv nexus repo 002",
            tokens("disc-iptv-nexus-repo-002"),
            "ar",
        )
        == "disney channel infantil iptv"
    )
    # Título limpo volta intacto: nenhuma chave nova é criada.
    assert denoise("TV Brasil", set(), "br") == "tv brasil"
    assert denoise("Discovery Channel", set(), "us") == "discovery channel"


def test_logo_lookup_slugs_add_denoised_variants() -> None:
    slugs = iptv_logo._logo_lookup_slugs("JTBC Brasil BR", "", "br")
    assert "jtbc-brasil-br" in slugs
    slugs = iptv_logo._logo_lookup_slugs(
        "JTBC Brasil BR TenorioABS", "", "us", "br-tenorioabs"
    )
    assert "jtbc-brasil-br-tenorioabs" in slugs
    assert "jtbc" in slugs


def test_logo_aliases_load_and_lookup_priority(tmp_path) -> None:
    path = tmp_path / "logo_aliases.txt"
    path.write_text(
        "# comentario\n"
        "\n"
        "br|sbt-brasil-br|https://cdn.example/sbt.png\n"
        "br|sbt|https://cdn.example/sbt-curto.png\n"
        "linha-malformada\n"
        "us|x|nota://invalida\n",
        encoding="utf-8",
    )
    aliases = iptv_logo.load_logo_aliases(path)
    assert aliases == {
        "br": {
            "sbt-brasil-br": ["https://cdn.example/sbt.png"],
            "sbt": ["https://cdn.example/sbt-curto.png"],
        }
    }
    assert iptv_logo.load_logo_aliases(tmp_path / "ausente.txt") == {}

    candidates = iptv_logo.logo_candidates(
        title="SBT Brasil BR",
        country_code="br",
        fallback_with_explicit=True,
        index=None,
        alias_index=aliases,
    )
    assert ("https://cdn.example/sbt.png", "curated_alias", 3) in candidates

    # Título poluído alcança o alias curto via variante denoised.
    candidates = iptv_logo.logo_candidates(
        title="SBT Brasil BR XYZCorp",
        country_code="br",
        fallback_with_explicit=True,
        index=None,
        source="br-xyzcorp",
        alias_index=aliases,
    )
    assert ("https://cdn.example/sbt-curto.png", "curated_alias", 3) in candidates


def test_logo_alias_suggestions_only_cross_country() -> None:
    index = iptv_logo.TvLogoIndex.from_paths(
        ["countries/australia/sbs-au.png", "countries/brazil/globo-br.png"]
    )
    rows = [
        {
            "country": "us",
            "normalized_title": "sbs brasil br tenorioabs",
            "streams": 15,
            "sources": [{"name": "br-tenorioabs", "streams": 15}],
        },
        {
            "country": "br",
            "normalized_title": "globo",
            "streams": 99,
            "sources": [{"name": "x", "streams": 99}],
        },
        {
            "country": "us",
            "normalized_title": "a",
            "streams": 2,
            "sources": [{"name": "y", "streams": 2}],
        },
    ]
    suggestions = iptv_pipeline._logo_alias_suggestions(rows, index)
    assert len(suggestions) == 1
    assert suggestions[0]["slug"] == "sbs"
    assert suggestions[0]["file_countries"] == ["au"]


def test_scan_one_classifies_429_and_parses_retry_after() -> None:
    result = asyncio.run(
        iptv_logo._scan_one(
            _FakeSession([_FakeResponse(429, {"Retry-After": "37"})]),
            "https://i.imgur.com/rate.png",
            10,
        )
    )
    assert result.status == "rate_limited"
    assert result.http_status == 429
    assert result.retry_after_seconds == 37


def test_logo_scanner_uses_descriptive_user_agent_and_stops_host_on_429(
    monkeypatch,
) -> None:
    calls: list[str] = []
    headers: list[str] = []

    async def fake_scan(session, url, *_args):
        calls.append(url)
        headers.append(session.headers.get("User-Agent", ""))
        return LogoResult(url, "rate_limited", http_status=429, retry_after_seconds=60)

    monkeypatch.setattr(iptv_logo, "_scan_one", fake_scan)
    urls = [f"https://i.imgur.com/{index}.png" for index in range(4)]
    results = iptv_logo.run_logo_scan(
        urls,
        concurrency=4,
        rate_limited_hosts=frozenset({"i.imgur.com"}),
        rate_limited_host_interval_seconds=0,
        rate_limit_default_cooldown_seconds=60,
    )

    assert len(calls) == 1
    assert headers == [iptv_logo.LOGO_USER_AGENT]
    assert sorted(result.status for result in results.values()) == [
        "deferred",
        "deferred",
        "deferred",
        "rate_limited",
    ]


def test_logo_scanner_enforces_sensitive_host_budget(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_scan(_session, url, *_args):
        calls.append(url)
        return LogoResult(url, "accessible")

    monkeypatch.setattr(iptv_logo, "_scan_one", fake_scan)
    urls = [f"https://i.imgur.com/{index}.png" for index in range(4)]
    results = iptv_logo.run_logo_scan(
        urls,
        rate_limited_hosts=frozenset({"i.imgur.com"}),
        rate_limited_host_budget=2,
        rate_limited_host_interval_seconds=0,
    )

    assert len(calls) == 2
    assert sum(result.status == "deferred" for result in results.values()) == 2


def test_logo_scanner_populates_bounded_proxy_cache(tmp_path: Path) -> None:
    logo = "https://logos.example/cached.png"
    result = asyncio.run(
        iptv_logo._scan_one(
            _FakeSession(
                [
                    _FakeResponse(
                        200, {"Content-Type": "image/png"}, b"\x89PNG\r\n\x1a\n"
                    )
                ]
            ),
            logo,
            32,
            cache_dir=tmp_path,
        )
    )

    key = iptv_logo.logo_cache_key(logo)
    assert result.status == "accessible"
    assert (tmp_path / f"{key}.bin").read_bytes() == b"\x89PNG\r\n\x1a\n"
    assert (
        json.loads((tmp_path / f"{key}.json").read_text())["content_type"]
        == "image/png"
    )


def test_logo_stage_inherits_by_exact_tvg_id_and_reports_effective_coverage(
    project_env, monkeypatch
) -> None:
    current = project_env["current"]
    good = "https://logos.example/uno.png"
    dead = "https://logos.example/dos.png"
    current.joinpath("normalized.m3u").write_text(
        "#EXTM3U\n"
        f'#EXTINF:-1 tvg-id="network.br" tvg-country="br" iptv-source="source-a" tvg-logo="{good}",Nome A HD\n'
        "https://a.example/live.m3u8\n"
        f'#EXTINF:-1 tvg-id="network.br" tvg-country="br" iptv-source="source-b" tvg-logo="{dead}",Nome totalmente diferente\n'
        "https://b.example/live.m3u8\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", _scan_only(good))
    monkeypatch.setattr(
        iptv_pipeline,
        "load_channel_logo_index",
        lambda *_args, **_kwargs: iptv_logo.ChannelLogoIndex.empty(source="test"),
    )

    report = iptv_pipeline.scan_logos(current / "normalized.m3u")

    assert report["streams_with_accessible_logo_before_reuse"] == 1
    assert report["streams_with_accessible_logo"] == 2
    assert report["streams_without_accessible_logo"] == 0
    assert report["reused_from_tvg_id"] == 1
    assert report["by_source"]["source-b"]["accessible"] == 1


def test_logo_unmatched_report_denoises_source_and_country(
    project_env, monkeypatch
) -> None:
    current = project_env["current"]
    current.joinpath("normalized.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-country="br" iptv-source="br-tenorioabs",JTBC Brasil BR Tenorioabs HD\n'
        "https://stream.example/jtbc.m3u8\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        iptv_pipeline,
        "load_tv_logo_index",
        lambda *_args, **_kwargs: iptv_logo.TvLogoIndex.empty(source="test"),
    )
    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", lambda **_kwargs: {})

    iptv_pipeline.scan_logos(current / "normalized.m3u")
    report = json.loads(
        (
            project_env["reports"] / iptv_pipeline.today_str() / "logo_unmatched.json"
        ).read_text(encoding="utf-8")
    )

    assert report["schema"] == "iptv-logo-unmatched/v2"
    assert report["rows"][0]["normalized_title"] == "jtbc"


def _logo_country_entry(
    source: str,
    source_group: str,
    attrs: dict[str, str] | None = None,
    title: str = "Canal",
) -> iptv_pipeline.Entry:
    return iptv_pipeline.Entry(
        source=source,
        source_url="https://source.example/list.m3u",
        source_group=source_group,
        source_notes="",
        url="https://stream.example/live.m3u8",
        title=title,
        attrs=dict(attrs or {}),
    )


def test_entry_logo_country_prefers_group_placename_over_source_prefix() -> None:
    """Grupo "Portugal Sportv" em fonte br- infere pt (conteúdo PT)."""
    entry = _logo_country_entry("br-galsfw-live", "Portugal Sportv")
    assert iptv_pipeline._entry_logo_country(entry) == "pt"
    entry = _logo_country_entry("br-galsfw-live", "Portugal Esportes")
    assert iptv_pipeline._entry_logo_country(entry) == "pt"
    # Sem topônimo no grupo, cai no prefixo da fonte.
    entry = _logo_country_entry("br-galsfw-live", "Esportes PPV")
    assert iptv_pipeline._entry_logo_country(entry) == "br"


def test_entry_logo_country_group_suffix_source_and_explicit_precedence() -> None:
    """Sufixo global-bugsfree-br e precedência tvg-id/tvg-country."""
    entry = _logo_country_entry(
        "global-bugsfree-br",
        "Outdoor",
        {"tvg-id": "global-bugsfree-br-fish-tv-720p-outdoor"},
    )
    assert iptv_pipeline._entry_logo_country(entry) == "br"
    # tvg-id .br vence o grupo PT.
    entry = _logo_country_entry(
        "br-galsfw-live", "Portugal Sportv", {"tvg-id": "NSports.br"}
    )
    assert iptv_pipeline._entry_logo_country(entry) == "br"
    # tvg-country vence tudo.
    entry = _logo_country_entry(
        "br-galsfw-live", "Portugal Sportv", {"tvg-country": "PT"}
    )
    assert iptv_pipeline._entry_logo_country(entry) == "pt"
    # Global sem pista continua vazio (sem forçar br).
    entry = _logo_country_entry("global-ashik4u", "Sports")
    assert iptv_pipeline._entry_logo_country(entry) == ""


def test_entry_logo_country_aligns_with_curation_and_structured_signals() -> None:
    entry = _logo_country_entry(
        "br-tenorioabs",
        "Others",
        {"tvg-id": "br-tenorioabs-fubo-sports-us"},
        "fubo Sports",
    )
    country = iptv_pipeline._entry_logo_country(entry)
    assert country == "us"
    assert iptv_logo.logo_candidates(
        title=entry.title,
        tvg_id=entry.attrs["tvg-id"],
        country_code=country,
        alias_index={"us": {"fubo-sports": ["https://cdn.example/fubo.png"]}},
    ) == [("https://cdn.example/fubo.png", "curated_alias", 3)]
    assert (
        iptv_pipeline._entry_logo_country(
            _logo_country_entry("br-agg", "US", title="FOX Sports")
        )
        == "us"
    )
    assert (
        iptv_pipeline._entry_logo_country(
            _logo_country_entry("br-agg", "UK", title="Canal X")
        )
        == "gb"
    )
    assert iptv_logo.logo_candidates(
        title="FIFA",
        country_code="gb",
        alias_index={"uk": {"fifa": ["https://cdn.example/fifa.png"]}},
    ) == [("https://cdn.example/fifa.png", "curated_alias", 3)]
    assert (
        iptv_pipeline._entry_logo_country(
            _logo_country_entry("br-agg", "US", title="AYM Sports")
        )
        == "mx"
    )
    assert (
        iptv_pipeline._entry_logo_country(
            _logo_country_entry(
                "streamworks-vault", "global-community", title="Slopes (USA) (🇺🇸)"
            )
        )
        == "us"
    )


def test_entry_logo_country_ignores_format_suffix_in_source_name() -> None:
    """E5: "latam-maximax150-tv" não é Tuvalu; sufixo de formato não é mercado."""
    entry = _logo_country_entry("latam-maximax150-tv", "Deportes", {})
    assert iptv_pipeline._entry_logo_country(entry) == ""
    entry = _logo_country_entry("global-bugsfree-br", "Outdoor", {})
    assert iptv_pipeline._entry_logo_country(entry) == "br"
