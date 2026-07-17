"""P3: scanner de logos isolado da validação e relatório por execução."""

from __future__ import annotations

import asyncio
import json

from conftest import make_m3u
import iptv_logo
import iptv_pipeline
from iptv_catalog import CatalogStore
from iptv_logo import LogoResult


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
