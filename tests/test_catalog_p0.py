"""Contratos P0: identidade de URL, cache e snapshots de execução."""

from __future__ import annotations

import json
from contextlib import closing
import sqlite3
import time
from pathlib import Path

import iptv_pipeline as pipeline
import pytest
from conftest import make_m3u
from iptv_catalog import (
    CacheTtlPolicy,
    CatalogStore,
    PipelineRun,
    canonicalize_stream_url,
    publish_snapshot,
)
from iptv_pipeline import ValidationCache, merge_playlists, pipeline_run, write_playlist


def test_sanitized_audit_baseline_documents_identity_contract() -> None:
    fixture = Path(__file__).parent / "fixtures" / "catalog_p0_baseline.json"
    baseline = json.loads(fixture.read_text(encoding="utf-8"))

    assert baseline["schema"] == "streamworks/catalog-p0-baseline/v1"
    assert baseline["counts"]["safe_canonical_duplicates"] == 17
    for example in baseline["canonicalization_examples"]:
        left = canonicalize_stream_url(example["left"])
        right = canonicalize_stream_url(example["right"])
        assert (left.cache_key == right.cache_key) is example["same_identity"]


def test_canonical_url_normalizes_only_safe_structural_variants() -> None:
    first = canonicalize_stream_url("HTTPS://Example.TEST:443/live.m3u8?#old")
    second = canonicalize_stream_url("https://example.test/live.m3u8")

    assert first.canonical_url == "https://example.test/live.m3u8"
    assert first.cache_key == second.cache_key
    assert first.raw_url == "HTTPS://Example.TEST:443/live.m3u8?#old"


def test_canonical_url_keeps_query_and_separates_credentials() -> None:
    one = canonicalize_stream_url("https://example.test/live.m3u8?token=one")
    two = canonicalize_stream_url("https://example.test/live.m3u8?token=two")
    private = canonicalize_stream_url(
        "https://user:secret@example.test/live.m3u8?token=one"
    )

    assert one.cache_key != two.cache_key
    assert private.canonical_url == one.canonical_url
    assert private.cache_key != one.cache_key
    assert "secret" not in private.sanitized_url
    assert "token=***" in private.sanitized_url


def test_ttl_policy_is_risk_aware() -> None:
    policy = CacheTtlPolicy(
        valid_http=100,
        valid_hls=50,
        valid_tokenized=10,
        invalid_transient=5,
        invalid_definitive=25,
    )

    assert policy.ttl_for("https://example.test/live.mp4", True) == 100
    assert policy.ttl_for("https://example.test/live.m3u8", True) == 50
    assert policy.ttl_for("https://example.test/live", True, "media=hls") == 50
    assert policy.ttl_for("https://example.test/live.m3u8?token=x", True) == 10
    assert policy.ttl_for("https://example.test/live.m3u8", False, "timeout") == 5
    assert policy.ttl_for("https://example.test/live.m3u8", False, "http=404") == 25


def test_default_hls_ttl_survives_a_full_pipeline_window(monkeypatch) -> None:
    """D8: com duas janelas diárias, TTL de 6 h reprovava todo HLS duas vezes."""
    for name in (
        "IPTV_CACHE_TTL",
        "IPTV_CACHE_TTL_VALID",
        "IPTV_CACHE_TTL_HLS_VALID",
    ):
        monkeypatch.delenv(name, raising=False)

    policy = CacheTtlPolicy.from_environment()

    assert policy.valid_hls > 12 * 3600
    assert policy.valid_hls < 24 * 3600
    assert policy.ttl_for("https://example.test/live.m3u8", True) == policy.valid_hls

    monkeypatch.setenv("IPTV_CACHE_TTL_HLS_VALID", "900")
    assert CacheTtlPolicy.from_environment().valid_hls == 900


def test_validation_cache_batches_canonical_variants_and_purges(tmp_path: Path) -> None:
    policy = CacheTtlPolicy(60, 60, 60, 60, 60)
    cache = ValidationCache(path=tmp_path / "cache.db", policy=policy)
    first = "HTTPS://Example.TEST:443/live.m3u8"
    second = "https://example.test/live.m3u8"

    cache.set_many([(first, True, "ok", 12.5)])
    assert cache.get_many([second])[second] == (True, "ok", 12.5)
    assert (tmp_path / "cache.db").stat().st_mode & 0o077 == 0

    conn = sqlite3.connect(tmp_path / "cache.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM stream_cache").fetchone()[0] == 1
        conn.execute("UPDATE stream_cache SET expires_at = 0")
        conn.commit()
    finally:
        conn.close()

    assert cache.maintain() == {"removed": 1, "vacuum_pages": 0}
    assert cache.get(second) is None


def test_validation_cache_large_batch_lookup_stays_linear(tmp_path: Path) -> None:
    cache = ValidationCache(
        path=tmp_path / "cache.db", policy=CacheTtlPolicy(60, 60, 60, 60, 60)
    )
    urls = [f"https://cache-{index}.example.test/live.m3u8" for index in range(2000)]
    cache.set_many(
        (url, index % 2 == 0, f"result-{index}", float(index))
        for index, url in enumerate(urls)
    )

    started = time.monotonic()
    results = cache.get_many(urls)
    elapsed = time.monotonic() - started

    assert len(results) == len(urls)
    assert results[urls[-1]] == (False, "result-1999", 1999.0)
    assert elapsed < 2.0


def test_validation_cache_never_persists_inline_basic_secret(tmp_path: Path) -> None:
    cache_path = tmp_path / "cache.db"
    cache = ValidationCache(path=cache_path, policy=CacheTtlPolicy(60, 60, 60, 60, 60))
    cache.set("https://user:secret@example.test/live.m3u8", True, "ok")

    conn = sqlite3.connect(cache_path)
    try:
        stored_url, stored_key = conn.execute(
            "SELECT url, cache_key FROM stream_cache"
        ).fetchone()
    finally:
        conn.close()
    assert "secret" not in stored_url
    assert "secret" not in stored_key
    assert "user" not in stored_url
    assert cache.get("https://user:secret@example.test/live.m3u8") == (True, "ok")


def test_validation_cache_migrates_legacy_inline_basic_secret(tmp_path: Path) -> None:
    cache_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(cache_path)
    try:
        conn.execute(
            "CREATE TABLE stream_cache (url TEXT PRIMARY KEY, ok INTEGER NOT NULL, "
            "detail TEXT NOT NULL, checked_at REAL NOT NULL, expires_at REAL, latency_ms REAL)"
        )
        conn.execute(
            "INSERT INTO stream_cache VALUES (?, 1, 'ok', 1, 9999999999, NULL)",
            ("https://user:secret@example.test/live.m3u8",),
        )
        conn.commit()
    finally:
        conn.close()

    ValidationCache(path=cache_path)
    assert b"secret" not in cache_path.read_bytes()


def test_validation_cache_supports_non_batched_rollback(
    project_env, monkeypatch
) -> None:
    url = "https://stream.test/live.m3u8"
    playlist = project_env["current"] / "normalized.m3u"
    playlist.write_text(make_m3u(("id", "Canal", url)), encoding="utf-8")
    cache = ValidationCache(path=project_env["cache"])
    cache.set(url, True, "cached")
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_BATCHED", False)
    # A revalidação por amostragem (IPTV_CACHE_REVALIDATE_SAMPLE_PCT, padrão
    # 5%) seleciona esta URL deterministicamente pelo hash — sem desativá-la
    # o cache hit seria retestado e o mock abaixo explodiria.
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT", 0.0)
    monkeypatch.setattr(
        pipeline,
        "validate_stream",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("não deveria testar")
        ),
    )
    monkeypatch.setattr(pipeline, "ValidationCache", lambda: cache)

    report = pipeline.validate_playlist(playlist, workers=1)

    assert report["cache_batched"] is False
    assert report["cache_hits"] == 1


def test_merge_deduplicates_canonical_variants_preserving_first_url(
    project_env,
) -> None:
    raw = project_env["raw"] / pipeline.today_str() / "source"
    raw.mkdir(parents=True)
    (raw / "input.m3u").write_text(
        make_m3u(
            ("one", "Primeiro", "https://EXAMPLE.test:443/live.m3u8"),
            ("two", "Segundo", "https://example.test/live.m3u8"),
        ),
        encoding="utf-8",
    )

    result = merge_playlists(project_env["raw"] / pipeline.today_str())
    output = (project_env["current"] / "master.m3u").read_text(encoding="utf-8")

    assert result["entries"] == 1
    assert result["canonical_duplicates"] == 1
    assert result["run_id"]
    assert "https://EXAMPLE.test:443/live.m3u8" in output
    assert "https://example.test/live.m3u8\n" not in output
    stage_manifest = next(
        (project_env["reports"] / pipeline.today_str()).glob("run-*.json")
    )
    stage_payload = json.loads(stage_manifest.read_text(encoding="utf-8"))
    assert stage_payload["stages"]["merge"]["run_id"] == result["run_id"]
    assert stage_payload["status"] == "completed"
    assert stage_payload["finished_at"]


def test_pipeline_run_marks_stage_manifest_failed(project_env) -> None:
    run = PipelineRun.create([])

    with pytest.raises(RuntimeError, match="falha controlada"):
        with pipeline_run(run):
            pipeline.record_run_timing(
                "test",
                {"status": "failed", "duration_seconds": 1.5},
            )
            pipeline.record_run_stage("test", {"run_id": run.run_id, "status": "ok"})
            raise RuntimeError("falha controlada")

    manifest = next(project_env["reports"].glob(f"*/run-{run.run_id}.json"))
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["status"] == "failed"
    assert payload["finished_at"]
    assert payload["stages"]["test"]["status"] == "ok"
    assert payload["stage_timings"]["test"] == {
        "status": "failed",
        "duration_seconds": 1.5,
    }


def test_pipeline_run_recovers_orphaned_running_catalog_run(project_env) -> None:
    orphan = PipelineRun.create([])
    current = PipelineRun.create([])
    path = project_env["data"] / "catalog.db"
    with CatalogStore(path) as catalog:
        catalog.upsert_run(orphan, status="running")

    with pipeline_run(current):
        pass

    with CatalogStore(path) as catalog:
        orphan_row = catalog.connection.execute(
            "SELECT status,finished_at FROM pipeline_runs WHERE run_id=?",
            (orphan.run_id,),
        ).fetchone()
        current_row = catalog.connection.execute(
            "SELECT status,finished_at FROM pipeline_runs WHERE run_id=?",
            (current.run_id,),
        ).fetchone()
    assert tuple(orphan_row)[0] == "failed"
    assert tuple(orphan_row)[1]
    assert tuple(current_row)[0] == "completed"


def test_run_id_is_written_to_playlist_and_immutable_snapshot(
    project_env, monkeypatch
) -> None:
    current = project_env["current"]
    snapshots = project_env["tmp"] / "playlists" / "snapshots"
    pointer = project_env["tmp"] / "playlists" / "current.json"
    report = project_env["reports"] / pipeline.today_str() / "run.json"
    entry = pipeline.Entry(
        source="test",
        source_url="https://source.test/list.m3u",
        source_group="test",
        source_notes="",
        url="https://stream.test/live.m3u8",
        title="Canal",
    )
    run = PipelineRun.create([])
    with pipeline_run(run):
        write_playlist(current / "master.m3u", [entry], "Master", "Teste")
    (current / "normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    (current / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")

    published = publish_snapshot(
        run,
        source_dir=current,
        snapshots_dir=snapshots,
        pointer_path=pointer,
        report_path=report,
    )

    assert f"# RUN_ID: {run.run_id}" in (current / "master.m3u").read_text(
        encoding="utf-8"
    )
    pointer_payload = json.loads(pointer.read_text(encoding="utf-8"))
    assert pointer_payload["run_id"] == run.run_id
    assert Path(published["snapshot"]).is_dir()
    assert (Path(published["snapshot"]) / "manifest.json").is_file()
    assert json.loads(report.read_text(encoding="utf-8"))["status"] == "published"


def test_daily_refresh_publishes_one_run_id_and_pointer(
    project_env, monkeypatch
) -> None:
    current = project_env["current"]
    for name in ("master.m3u", "normalized.m3u", "functional.m3u"):
        (current / name).write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", project_env["tmp"] / "snapshots")
    monkeypatch.setattr(
        pipeline, "CURRENT_SNAPSHOT_POINTER", project_env["tmp"] / "current.json"
    )
    monkeypatch.setattr(pipeline, "discover_sources", lambda: {"stage": "discover"})
    monkeypatch.setattr(pipeline, "fetch_sources", lambda: {"stage": "fetch"})
    monkeypatch.setattr(pipeline, "merge_playlists", lambda: {"stage": "merge"})
    monkeypatch.setattr(pipeline, "normalize_playlist", lambda: {"stage": "normalize"})
    monkeypatch.setattr(pipeline, "validate_playlist", lambda: {"stage": "validate"})
    monkeypatch.setattr(pipeline, "build_profiles", lambda: {"stage": "profiles"})
    logo_inputs: list[Path] = []
    monkeypatch.setattr(
        pipeline,
        "scan_logos",
        lambda input_file: logo_inputs.append(input_file) or {"stage": "logos"},
    )
    monkeypatch.setattr(
        pipeline, "build_stats", lambda *_: {"today": pipeline.today_str()}
    )
    monkeypatch.setattr(
        pipeline,
        "render_dashboard",
        lambda _stats: project_env["tmp"] / "dashboard.html",
    )
    monkeypatch.setattr(pipeline, "archive_outputs", lambda: {"stage": "archive"})

    result = pipeline.daily_refresh()
    daily = json.loads(
        (project_env["reports"] / pipeline.today_str() / "daily.json").read_text(
            encoding="utf-8"
        )
    )
    pointer = json.loads(
        (project_env["tmp"] / "current.json").read_text(encoding="utf-8")
    )

    assert result["run_id"] == daily["run_id"] == pointer["run_id"]
    assert Path(pointer["snapshot"]).is_dir()
    if pipeline.DEFAULT_LOGO_SCAN:
        assert [path.name for path in logo_inputs] == ["functional.m3u"]


def test_daily_failure_keeps_legacy_current_and_records_failed_run(
    project_env, monkeypatch
) -> None:
    current = project_env["current"]
    master = current / "master.m3u"
    master.write_text("#EXTM3U\n# old\n", encoding="utf-8")
    monkeypatch.setattr(
        pipeline,
        "discover_sources",
        lambda: (_ for _ in ()).throw(RuntimeError("boom")),
    )

    with pytest.raises(RuntimeError, match="boom"):
        pipeline.daily_refresh()

    assert master.read_text(encoding="utf-8") == "#EXTM3U\n# old\n"
    failed = json.loads(
        (project_env["reports"] / pipeline.today_str() / "run.json").read_text(
            encoding="utf-8"
        )
    )
    assert failed["status"] == "failed"


def test_definitive_failures_are_not_retested_every_day(monkeypatch) -> None:
    """D9: 403 auth e 404 dominavam as falhas e voltavam ao probe a cada 24 h."""
    for name in (
        "IPTV_CACHE_TTL",
        "IPTV_CACHE_TTL_VALID",
        "IPTV_CACHE_TTL_INVALID",
        "IPTV_CACHE_TTL_DEFINITIVE_INVALID",
    ):
        monkeypatch.delenv(name, raising=False)

    policy = CacheTtlPolicy.from_environment()

    assert policy.invalid_definitive >= 3 * 86400
    assert policy.invalid_transient <= 3600
    assert policy.ttl_for("https://example.test/x.ts", False, "http=404") == (
        policy.invalid_definitive
    )

    # Quem define o TTL legado explicitamente continua no comando.
    monkeypatch.setenv("IPTV_CACHE_TTL_INVALID", "600")
    assert CacheTtlPolicy.from_environment().invalid_definitive == 600


def test_validation_cache_stats_counts_and_short_circuits_when_disabled(
    tmp_path: Path,
) -> None:
    cache = ValidationCache(
        path=tmp_path / "cache.db", policy=CacheTtlPolicy(60, 60, 60, 60, 60)
    )
    cache.set_many(
        [
            ("https://a.example.test/live.m3u8", True, "ok", 1.0),
            ("https://b.example.test/live.m3u8", False, "timeout", 2.0),
        ]
    )

    assert cache.stats() == {"total": 2, "valid": 1, "invalid": 1}

    disabled = ValidationCache(path=tmp_path / "cache.db", ttl=0)
    assert disabled.stats() == {"total": 0, "valid": 0, "invalid": 0}


def test_validation_cache_maintain_reclaims_pages_after_purge(tmp_path: Path) -> None:
    cache = ValidationCache(
        path=tmp_path / "cache.db", policy=CacheTtlPolicy(60, 60, 60, 60, 60)
    )
    cache.set_many([("https://c.example.test/live.m3u8", True, "ok", 1.0)])
    conn = sqlite3.connect(tmp_path / "cache.db")
    try:
        conn.execute("UPDATE stream_cache SET expires_at = 0")
        conn.commit()
    finally:
        conn.close()

    assert cache.maintain(vacuum_pages=4) == {"removed": 1, "vacuum_pages": 4}


def test_catalog_drops_redundant_indexes_and_planner_uses_keys(tmp_path: Path) -> None:
    path = tmp_path / "catalog.db"
    CatalogStore(path).close()
    # Banco antigo: os dois índices duplicados ainda existem no arquivo.
    with closing(sqlite3.connect(path)) as raw, raw:
        raw.execute(
            "CREATE INDEX idx_validation_run_variant "
            "ON validation_results(run_id, variant_id)"
        )
        raw.execute(
            "CREATE INDEX idx_stream_variants_stream ON stream_variants(stream_id)"
        )

    store = CatalogStore(path)
    try:
        names = {
            str(row[0])
            for row in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            )
        }
        assert "idx_validation_run_variant" not in names
        assert "idx_stream_variants_stream" not in names

        def plan(sql: str) -> str:
            rows = store.connection.execute(f"EXPLAIN QUERY PLAN {sql}").fetchall()
            return " ".join(str(row[3]) for row in rows)

        assert "sqlite_autoindex_validation_results_1" in plan(
            "SELECT status FROM validation_results WHERE run_id='r' AND variant_id=1"
        )
        assert "sqlite_autoindex_stream_variants_1" in plan(
            "SELECT variant_id FROM stream_variants WHERE stream_id=1"
        )
    finally:
        store.close()

    # Reabrir sem nada a remover não falha e não recria os índices.
    CatalogStore(path).close()
    with closing(sqlite3.connect(path)) as raw, raw:
        assert (
            raw.execute(
                "SELECT count(*) FROM sqlite_master WHERE name IN "
                "('idx_validation_run_variant', 'idx_stream_variants_stream')"
            ).fetchone()[0]
            == 0
        )
