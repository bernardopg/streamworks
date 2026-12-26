"""Ingestão incremental mantém conteúdo, proveniência e resultados independentes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import iptv_pipeline as pipeline
from iptv_catalog import CatalogStore, PipelineRun


def _entry(index: int = 0, *, source: str = "mixed") -> pipeline.Entry:
    return pipeline.Entry(
        source=source,
        source_url="catalog-normalized://old/vod",
        source_group="vod/br",
        source_notes="fixture",
        url=f"https://vod.example/movie/u/p/{index}.mp4?token=private",
        title=f"Filme {index}",
        attrs={"iptv-content-kind": "vod"},
    )


def test_catalog_bulk_reuse_preserves_metadata_without_reusing_validation(tmp_path):
    old = PipelineRun("old", "2026-10-06T00:00:00+00:00", "same-config")
    new = PipelineRun("new", "2026-10-07T00:00:00+00:00", "same-config")
    with CatalogStore(tmp_path / "catalog.db") as catalog:
        catalog.upsert_run(old)
        with catalog.transaction():
            for index in range(3):
                catalog.record_entry(old, _entry(index), index + 1)
            catalog.record_validation(old, _entry(), True, "ok", 12.0, False)
        catalog.upsert_run(old, "completed")
        catalog.upsert_run(new)
        with catalog.transaction():
            assert catalog.copy_entry_origins(
                new,
                old.run_id,
                "catalog-normalized://old/vod",
                "catalog-normalized://new/vod",
                expected_count=3,
            )
        rows = catalog.connection.execute(
            "SELECT variant_id,payload_id,ordinal FROM stream_origins "
            "WHERE run_id=? ORDER BY ordinal",
            (old.run_id,),
        ).fetchall()
        assert (
            rows
            == catalog.connection.execute(
                "SELECT variant_id,payload_id,ordinal FROM stream_origins "
                "WHERE run_id=? ORDER BY ordinal",
                (new.run_id,),
            ).fetchall()
        )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM channel_resolutions WHERE run_id=?", (new.run_id,)
            ).fetchone()[0]
            == 3
        )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM validation_results WHERE run_id=?", (new.run_id,)
            ).fetchone()[0]
            == 0
        )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM validation_results WHERE run_id=?", (old.run_id,)
            ).fetchone()[0]
            == 1
        )


@pytest.mark.parametrize("reason", ["config", "count", "running", "missing-resolution"])
def test_catalog_bulk_reuse_fails_closed(tmp_path, reason):
    old = PipelineRun("old", "2026-10-06T00:00:00+00:00", "config")
    new = PipelineRun(
        "new",
        "2026-10-07T00:00:00+00:00",
        "different" if reason == "config" else "config",
    )
    with CatalogStore(tmp_path / "catalog.db") as catalog:
        catalog.upsert_run(old)
        catalog.record_entry(old, _entry(), 1)
        catalog.upsert_run(old, "running" if reason == "running" else "completed")
        catalog.upsert_run(new)
        if reason == "missing-resolution":
            catalog.connection.execute(
                "DELETE FROM channel_resolutions WHERE run_id='old'"
            )
        with catalog.transaction():
            assert not catalog.copy_entry_origins(
                new,
                "old",
                "catalog-normalized://old/vod",
                "catalog-normalized://new/vod",
                expected_count=2 if reason == "count" else 1,
            )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM stream_origins WHERE run_id='new'"
            ).fetchone()[0]
            == 0
        )


def _public_body(path: Path) -> list[str]:
    return [
        line
        for line in path.read_text().splitlines()
        if not line.startswith(("# GENERATED:", "# RUN_ID:"))
    ]


def test_incremental_vod_keeps_all_outputs_and_current_run_provenance(
    project_env, monkeypatch
):
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", True)
    source = pipeline.RAW_DIR / pipeline.today_str() / "vod-br" / "mixed.m3u"
    source.parent.mkdir(parents=True)
    source.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="same" group-title="TV",Canal\n'
        "#EXTVLCOPT:http-user-agent=Player\nhttps://live.example/channel.m3u8\n"
        '#EXTINF:-1 tvg-id="same" group-title="Catálogo",Filme\n'
        "#EXTVLCOPT:http-user-agent=Player\nhttps://vod.example/movie/u/p/1.mp4?token=private\n"
    )
    monkeypatch.setenv("IPTV_INCREMENTAL_INGEST", "0")
    with pipeline.pipeline_run():
        pipeline.merge_playlists()
        pipeline.normalize_playlist()
    expected = {
        name: _public_body(pipeline.CURRENT_DIR / name)
        for name in ["master.m3u", "normalized.m3u", "vod-normalized.m3u"]
    }
    monkeypatch.setenv("IPTV_INCREMENTAL_INGEST", "1")
    original_record = CatalogStore.record_entry
    refreshed = []

    def record_header(store, run, entry, ordinal, **kwargs):
        refreshed.append((entry.source_url, ordinal))
        return original_record(store, run, entry, ordinal, **kwargs)

    for attempt in range(2):
        if attempt:
            monkeypatch.setattr(
                CatalogStore,
                "record_entry",
                record_header,
            )
        with pipeline.pipeline_run() as run:
            pipeline.merge_playlists()
            report = pipeline.normalize_playlist()
        assert report["entries_out"] == 1
        assert report["vod_entries"] == 1
        assert expected == {
            name: _public_body(pipeline.CURRENT_DIR / name) for name in expected
        }
    assert report["vod_ingest"]["reused"] is True
    assert len(refreshed) == 2
    assert all(
        ref.startswith("catalog-normalized-rendered://") and ordinal == 1
        for ref, ordinal in refreshed
    )
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        rows = catalog.connection.execute(
            "SELECT DISTINCT o.variant_id FROM stream_origins o JOIN sources s USING(source_id) "
            "WHERE o.run_id=? AND s.url_ref LIKE 'catalog-normalized-rendered://%'",
            (run.run_id,),
        ).fetchall()
        assert len(rows) == 2
        for row in catalog.connection.execute(
            "SELECT p.raw_extra_json FROM stream_origins o JOIN sources s USING(source_id) "
            "JOIN origin_payloads p USING(payload_id) WHERE o.run_id=? AND o.ordinal=1 "
            "AND s.url_ref LIKE 'catalog-normalized-rendered://%'",
            (run.run_id,),
        ):
            assert f"# RUN_ID: {run.run_id}" in json.loads(row[0])
    for p in (project_env["data"] / "cache" / "ingest").glob("*.json"):
        assert "token=private" not in p.read_text()


def test_merge_reuses_unchanged_source_when_another_source_changes(project_env):
    raw_dir = pipeline.RAW_DIR / pipeline.today_str() / "incremental"
    raw_dir.mkdir(parents=True)
    source_a = raw_dir / "source-a.m3u"
    source_b = raw_dir / "source-b.m3u"
    source_a.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="a",Canal A\nhttps://a.example/live.m3u8\n'
    )
    source_b.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="b",Canal B\nhttps://b.example/live.m3u8\n'
    )

    with pipeline.pipeline_run():
        first = pipeline.merge_playlists()
    assert first["catalog_ingest"] == {"reused_entries": 0, "entries": 2}

    source_b.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="b",Canal B novo\nhttps://b.example/new-live.m3u8\n'
    )
    with pipeline.pipeline_run():
        second = pipeline.merge_playlists()

    assert second["catalog_ingest"] == {"reused_entries": 1, "entries": 2}


def test_host_fair_order_preserves_candidates_and_per_host_priority():
    entries = [
        pipeline.Entry(
            source="s",
            source_url="",
            source_group="",
            source_notes="",
            url=f"https://{host}.example/{i}",
            title="",
        )
        for host in ["a", "b", "c"]
        for i in range(3)
    ]
    ordered = pipeline._host_fair_order(entries, lambda e: e.url)
    assert [e.url for e in ordered[:3]] == [
        f"https://{host}.example/0" for host in ["a", "b", "c"]
    ]
    assert sorted(e.url for e in ordered) == sorted(e.url for e in entries)
    assert pipeline._host_fair_order([], lambda e: e.url) == []
    assert pipeline._host_fair_order(entries[:3], lambda e: e.url) == entries[:3]


@pytest.mark.parametrize(
    "change",
    [
        "token",
        "header",
        "filter",
        "country",
        "environment",
        "egress",
        "schema",
        "code",
        "ambiguous",
        "corrupt",
        "pruned",
        "failed",
    ],
)
def test_ingest_cache_invalidates_without_losing_entries(
    project_env, monkeypatch, change
):
    entry = _entry()
    with pipeline.pipeline_run() as old:
        with pipeline.catalog_shadow() as catalog, catalog.transaction():
            assert not pipeline._persist_ingest_batch(
                catalog, old, [(entry, 1)], "fixture"
            )
    ambiguous = None
    if change == "token":
        entry.url += "-changed"
    elif change == "header":
        entry.extra.append("#EXTVLCOPT:http-user-agent=Changed")
    elif change == "filter":
        (pipeline.CONFIG_DIR / "filters.txt").write_text("#changed")
    elif change == "country":
        monkeypatch.setattr(pipeline, "channel_countries", lambda: {"fixture": "BR"})
    elif change == "environment":
        monkeypatch.setenv("IPTV_UNSAFE_PREFILTER", "1")
    elif change == "egress":
        monkeypatch.setenv("STREAMWORKS_EGRESS_ID", "fixture-other")
    elif change == "schema":
        monkeypatch.setattr(pipeline, "CATALOG_SCHEMA_VERSION", "fixture-other")
    elif change == "code":
        monkeypatch.setattr(pipeline, "_ingest_code_signature", lambda: "changed")
    elif change == "ambiguous":
        ambiguous = {"shared-id"}
    elif change == "corrupt":
        for path in (pipeline.DATA_DIR / "cache" / "ingest").glob("*.json"):
            path.write_text(json.dumps({"digest": "wrong"}))
    else:
        with CatalogStore(pipeline.DATA_DIR / "catalog.db") as catalog:
            if change == "pruned":
                catalog.connection.execute(
                    "DELETE FROM stream_origins WHERE run_id=?", (old.run_id,)
                )
            else:
                catalog.connection.execute(
                    "UPDATE pipeline_runs SET status='failed' WHERE run_id=?",
                    (old.run_id,),
                )
    with pipeline.pipeline_run() as new:
        with pipeline.catalog_shadow() as catalog, catalog.transaction():
            assert not pipeline._persist_ingest_batch(
                catalog, new, [(entry, 1)], "fixture", ambiguous_ids=ambiguous
            )
            assert (
                catalog.connection.execute(
                    "SELECT COUNT(*) FROM stream_origins WHERE run_id=?", (new.run_id,)
                ).fetchone()[0]
                == 1
            )


def test_cache_write_failure_and_corrupt_vod_template_preserve_output(
    project_env, monkeypatch
):
    path = pipeline.CURRENT_DIR / "vod-normalized.m3u"
    entries = [_entry()]
    with pipeline.pipeline_run():
        assert not pipeline._write_vod_inventory(path, entries)
    expected = _public_body(path)
    template = pipeline.DATA_DIR / "cache" / "ingest" / "vod-inventory.m3u"
    template.write_text("corrupt")

    def unavailable(*args, **kwargs):
        raise PermissionError("read-only cache")

    monkeypatch.setattr(pipeline, "atomic_write_json", unavailable)
    with pipeline.pipeline_run() as run:
        assert not pipeline._write_vod_inventory(path, entries)
        with pipeline.catalog_shadow() as catalog, catalog.transaction():
            assert not pipeline._persist_ingest_batch(
                catalog, run, [(entries[0], 1)], "readonly"
            )
    assert _public_body(path) == expected


def test_bulk_copy_rolls_back_with_the_stage(tmp_path):
    old = PipelineRun("old", "2026-10-06T00:00:00+00:00", "same")
    new = PipelineRun("new", "2026-10-06T01:00:00+00:00", "same")
    with CatalogStore(tmp_path / "catalog.db") as catalog:
        catalog.upsert_run(old, status="completed")
        catalog.record_entry(old, _entry(), 1)
        catalog.upsert_run(new)
        with pytest.raises(RuntimeError, match="stage failed"):
            with catalog.transaction():
                assert catalog.copy_entry_origins(
                    new,
                    old.run_id,
                    "catalog-normalized://old/vod",
                    "catalog-normalized://new/vod",
                    expected_count=1,
                )
                raise RuntimeError("stage failed")
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM stream_origins WHERE run_id='new'"
            ).fetchone()[0]
            == 0
        )


def test_vod_inventory_stays_out_of_linear_catalog_by_default(project_env):
    """2,59 M de 5,97 M origens por run eram VOD que nenhum leitor consome."""
    source = pipeline.RAW_DIR / pipeline.today_str() / "vod-br" / "mixed.m3u"
    source.parent.mkdir(parents=True)
    source.write_text(
        '#EXTM3U\n#EXTINF:-1 group-title="TV",Canal\nhttps://live.example/c.m3u8\n'
        '#EXTINF:-1 group-title="Catálogo",Filme\nhttps://vod.example/movie/u/p/1.mp4\n'
    )
    with pipeline.pipeline_run() as run:
        pipeline.merge_playlists()
        report = pipeline.normalize_playlist()
    assert report["vod_entries"] == 1
    assert "vod.example" in (pipeline.CURRENT_DIR / "vod-normalized.m3u").read_text()
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        refs = {
            str(row[0])
            for row in catalog.connection.execute(
                "SELECT DISTINCT s.url_ref FROM stream_origins o "
                "JOIN sources s USING(source_id) WHERE o.run_id=? "
                "AND s.url_ref LIKE 'catalog-normalized%'",
                (run.run_id,),
            )
        }
    assert refs and not any(ref.endswith("/vod") for ref in refs)
