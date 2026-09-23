"""Contratos de recuperação, manutenção e alertas do pipeline diário."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import iptv_pipeline as pipeline
import pytest
from conftest import make_m3u
from iptv_catalog import CatalogStore, PipelineRun


def _write_validation_history(
    reports: Path,
    today: str,
    rates: list[float],
    *,
    source_rate: float = 90.0,
) -> None:
    base = date.fromisoformat(today)
    for offset, rate in enumerate(rates, 1):
        target = reports / (base - timedelta(days=offset)).isoformat()
        target.mkdir(parents=True)
        target.joinpath("validation.json").write_text(
            json.dumps(
                {
                    "total_checked": 100,
                    "valid": rate,
                    "source_ranking": [
                        {
                            "source": "stable-source",
                            "total": 20,
                            "success_rate": source_rate,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )


def test_validation_baseline_reports_global_and_source_regressions(
    project_env, monkeypatch
) -> None:
    today = "2026-07-22"
    _write_validation_history(project_env["reports"], today, [90, 88, 92])
    messages: list[tuple[str, str]] = []
    monkeypatch.setattr(pipeline, "_ALERT_MIN_ENTRIES", 10)
    monkeypatch.setattr(pipeline, "_ALERT_DROP_THRESHOLD", 10.0)
    monkeypatch.setattr(
        pipeline,
        "feedback",
        lambda message, level="info": messages.append((message, level)),
    )

    pipeline._compute_validation_baseline(
        today,
        [
            {
                "source": "stable-source",
                "total": 100,
                "valid": 40,
                "success_rate": 40.0,
            }
        ],
    )

    assert any(
        level == "error" and "taxa de sucesso caiu" in text for text, level in messages
    )
    assert any(level == "warn" and "stable-source" in text for text, level in messages)


def test_validation_baseline_tolerates_corrupt_and_wrongly_typed_history(
    project_env, monkeypatch
) -> None:
    today = "2026-07-22"
    base = date.fromisoformat(today)
    malformed = project_env["reports"] / (base - timedelta(days=1)).isoformat()
    wrongly_typed = project_env["reports"] / (base - timedelta(days=2)).isoformat()
    malformed.mkdir(parents=True)
    wrongly_typed.mkdir(parents=True)
    malformed.joinpath("validation.json").write_text("{", encoding="utf-8")
    wrongly_typed.joinpath("validation.json").write_text(
        json.dumps({"total_checked": "many", "source_ranking": None}),
        encoding="utf-8",
    )
    monkeypatch.setattr(pipeline, "_ALERT_MIN_ENTRIES", 1)

    pipeline._compute_validation_baseline(
        today,
        [{"source": "x", "total": 10, "valid": 9, "success_rate": 90.0}],
    )


def test_validation_baseline_warns_on_moderate_drop(project_env, monkeypatch) -> None:
    today = "2026-07-22"
    _write_validation_history(project_env["reports"], today, [90, 90])
    messages: list[tuple[str, str]] = []
    monkeypatch.setattr(pipeline, "_ALERT_MIN_ENTRIES", 10)
    monkeypatch.setattr(pipeline, "_ALERT_DROP_THRESHOLD", 20.0)
    monkeypatch.setattr(
        pipeline,
        "feedback",
        lambda message, level="info": messages.append((message, level)),
    )

    pipeline._compute_validation_baseline(
        today,
        [{"source": "x", "total": 100, "valid": 76, "success_rate": 76.0}],
    )

    assert any(
        level == "warn" and text.startswith("AVISO:") for text, level in messages
    )


def test_archive_outputs_copies_playlists_and_replaces_profiles(project_env) -> None:
    for name in ("master.m3u", "normalized.m3u", "functional.m3u"):
        project_env["current"].joinpath(name).write_text(name, encoding="utf-8")
    project_env["profile_current"].joinpath("br.m3u").write_text(
        "new", encoding="utf-8"
    )
    old_profiles = project_env["archive"] / "2026-07-22" / "profiles"
    old_profiles.mkdir(parents=True)
    old_profiles.joinpath("obsolete.m3u").write_text("old", encoding="utf-8")

    result = pipeline.archive_outputs("2026-07-22")

    destination = project_env["archive"] / "2026-07-22"
    assert result["files"] == [
        "master.m3u",
        "normalized.m3u",
        "functional.m3u",
        "profiles/",
    ]
    assert (
        destination.joinpath("master.m3u").read_text(encoding="utf-8") == "master.m3u"
    )
    assert destination.joinpath("profiles/br.m3u").read_text(encoding="utf-8") == "new"
    assert not destination.joinpath("profiles/obsolete.m3u").exists()


def test_apply_quarantine_only_comments_exact_suggestions(project_env) -> None:
    sources = project_env["config"] / "sources.txt"
    selected = "weak | https://weak.test/list.m3u | br"
    untouched = "healthy | https://healthy.test/list.m3u | br"
    sources.write_text(f"# header\n{selected}\n{untouched}\n", encoding="utf-8")

    assert pipeline.apply_quarantine([]) == 0
    assert (
        pipeline.apply_quarantine(
            [{"line": selected, "success_rate": 2.4}], date="2026-07-22"
        )
        == 1
    )
    content = sources.read_text(encoding="utf-8")
    assert f"# {selected} (quarentena: 2% valido, cofre 0 2026-07-22)" in content
    assert untouched in content


def test_daily_refresh_reuses_active_run(project_env, monkeypatch) -> None:
    run = PipelineRun.create([])
    expected = {"status": "already-active"}
    monkeypatch.setattr(
        pipeline, "_run_daily_in_workspace", lambda active, **_kwargs: expected
    )

    with pipeline.pipeline_run(run):
        assert pipeline.daily_refresh(include_discovery=False) is expected


def test_daily_refresh_contains_catalog_cutover_failure(
    project_env, monkeypatch
) -> None:
    active_pointer = project_env["tmp"] / "catalog-active.json"
    promotion_pointer = project_env["tmp"] / "catalog-promotion.json"
    (project_env["reports"] / pipeline.today_str()).mkdir(parents=True)
    active_pointer.write_text(json.dumps({"mode": "active"}), encoding="utf-8")
    monkeypatch.setattr(pipeline, "CATALOG_ACTIVE_POINTER", active_pointer)
    monkeypatch.setattr(pipeline, "CATALOG_PROMOTION_POINTER", promotion_pointer)
    monkeypatch.setattr(
        pipeline,
        "_run_daily_in_workspace",
        lambda _run, **_kwargs: {"status": "published"},
    )
    monkeypatch.setattr(
        pipeline,
        "catalog_cutover_advance",
        lambda _run_id: (_ for _ in ()).throw(RuntimeError("gate unavailable")),
    )

    result = pipeline.daily_refresh()

    assert result["catalog_cutover"] == {
        "status": "failed",
        "error": "RuntimeError: gate unavailable",
    }
    daily = json.loads(
        (project_env["reports"] / pipeline.today_str() / "daily.json").read_text(
            encoding="utf-8"
        )
    )
    assert daily["catalog_cutover"] == result["catalog_cutover"]


def test_catalog_backfill_structure_uses_only_run_owned_raw_files(
    project_env,
) -> None:
    run = PipelineRun.create([])
    raw = project_env["raw"] / "2026-07-22" / "br" / "source.m3u"
    raw.parent.mkdir(parents=True)
    raw.write_text(
        make_m3u(("channel", "Canal Atualizado", "https://stream.test/live.m3u8")),
        encoding="utf-8",
    )
    missing = project_env["raw"] / "missing.m3u"
    outside = project_env["tmp"] / "outside.m3u"
    outside.write_text("#EXTM3U\n", encoding="utf-8")
    entry = pipeline.Entry(
        source=raw.stem,
        source_url=str(raw),
        source_group=raw.parent.name,
        source_notes="raw download",
        url="https://stream.test/live.m3u8",
        title="Antigo",
    )
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        catalog.upsert_run(run, status="completed")
        catalog.record_entry(run, entry, 1)
        for index, fetch_path in enumerate((raw, missing, outside)):
            catalog.record_fetch(
                run,
                name=f"fetch-{index}",
                url_ref=f"source-{index}",
                group="test",
                status="ok",
                raw_path=str(fetch_path),
            )
        catalog.connection.execute(
            """UPDATE origin_payloads SET raw_title='',raw_attrs_json='{}'
                WHERE payload_id IN (
                  SELECT payload_id FROM stream_origins WHERE run_id=?
                )""",
            (run.run_id,),
        )

    result = pipeline.catalog_backfill_structure(run.run_id)

    assert result == {
        "run_id": run.run_id,
        "status": "backfilled",
        "raw_files": 3,
        "entries_scanned": 1,
        "origins_updated": 1,
        "missing_files": 1,
        "rejected_paths": 1,
    }
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        title = catalog.connection.execute(
            "SELECT raw_title FROM stream_origins_full WHERE run_id=?",
            (run.run_id,),
        ).fetchone()[0]
    assert title == "Canal Atualizado"


def test_catalog_legacy_backfill_restores_rendered_structure(
    project_env, monkeypatch
) -> None:
    run = PipelineRun.create([])
    url = "https://stream.test/legacy.m3u8"
    entry = pipeline.Entry(
        source="legacy",
        source_url="legacy-ref",
        source_group="old",
        source_notes="",
        url=url,
        title="Antigo",
    )
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        catalog.upsert_run(run, status="completed")
        catalog.record_entry(run, entry, 1)
        catalog.connection.execute(
            """UPDATE origin_payloads SET raw_title='',raw_attrs_json='{}'
                WHERE payload_id IN (
                  SELECT payload_id FROM stream_origins WHERE run_id=?
                )""",
            (run.run_id,),
        )
    snapshot = project_env["tmp"] / "snapshots" / run.run_id
    snapshot.mkdir(parents=True)
    snapshot.joinpath("normalized.m3u").write_text(
        f'#EXTM3U\n#EXTINF:-1 tvg-id="legacy" group-title="Novo",Canal Novo\n{url}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", project_env["tmp"] / "snapshots")

    result = pipeline.catalog_backfill_legacy_structure(run.run_id)

    assert result["snapshot_entries"] == 1
    assert result["origins_updated"] == 1
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        row = catalog.connection.execute(
            "SELECT raw_title,raw_attrs_json FROM stream_origins_full WHERE run_id=?",
            (run.run_id,),
        ).fetchone()
    assert row["raw_title"] == "Canal Novo"
    assert json.loads(row["raw_attrs_json"])["_catalog_title_rendered"] == "1"


def test_catalog_promote_validates_evidence_and_preserves_rollback_pointer(
    project_env, monkeypatch
) -> None:
    run_id = "run-promote"
    candidates = project_env["tmp"] / "candidates"
    candidate = candidates / run_id
    candidate.mkdir(parents=True)
    candidate.joinpath("compare.json").write_text(
        json.dumps({"status": "accepted"}), encoding="utf-8"
    )
    candidate.joinpath("manifest.json").write_text(
        json.dumps({"run_id": run_id, "sha256": "sha-new"}), encoding="utf-8"
    )
    promotion = project_env["tmp"] / "catalog-promotion.json"
    promotion.write_text(json.dumps({"run_id": "run-old"}), encoding="utf-8")
    monkeypatch.setattr(pipeline, "CANDIDATES_DIR", candidates)
    monkeypatch.setattr(pipeline, "CATALOG_PROMOTION_POINTER", promotion)
    monkeypatch.setattr(
        pipeline, "catalog_cutover_status", lambda _required: {"ready": True}
    )
    monkeypatch.setattr(pipeline, "catalog_verify", lambda: {"snapshot_valid": True})

    result = pipeline.catalog_promote(run_id, required_runs=2)

    assert result["status"] == "promoted"
    assert result["candidate_sha256"] == "sha-new"
    assert result["previous_run_id"] == "run-old"
    assert json.loads(promotion.read_text(encoding="utf-8")) == result


def test_catalog_promote_fails_closed_on_missing_or_rejected_evidence(
    project_env, monkeypatch
) -> None:
    run_id = "run-rejected"
    candidates = project_env["tmp"] / "candidates"
    monkeypatch.setattr(pipeline, "CANDIDATES_DIR", candidates)
    monkeypatch.setattr(
        pipeline, "catalog_cutover_status", lambda _required: {"ready": True}
    )
    monkeypatch.setattr(pipeline, "catalog_verify", lambda: {"snapshot_valid": True})
    with pytest.raises(FileNotFoundError, match="candidato"):
        pipeline.catalog_promote(run_id)

    candidate = candidates / run_id
    candidate.mkdir(parents=True)
    candidate.joinpath("compare.json").write_text(
        json.dumps({"status": "rejected"}), encoding="utf-8"
    )
    candidate.joinpath("manifest.json").write_text(
        json.dumps({"run_id": run_id}), encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match="não aprovado"):
        pipeline.catalog_promote(run_id)


def test_stage_timing_exposes_duration_and_throughput() -> None:
    started = pipeline.datetime(2026, 9, 4, tzinfo=pipeline.timezone.utc)

    timing = pipeline._stage_timing(
        "validate",
        started,
        2.0,
        {"total_checked": 100},
        status="completed",
    )

    assert timing["status"] == "completed"
    assert timing["started_at"] == "2026-09-04T00:00:00+00:00"
    assert timing["duration_seconds"] == 2.0
    assert timing["items"] == 100
    assert timing["items_per_second"] == 50.0


def test_stage_timing_keeps_failed_stage_without_throughput() -> None:
    started = pipeline.datetime(2026, 9, 4, tzinfo=pipeline.timezone.utc)

    timing = pipeline._stage_timing("fetch", started, 0.5, None, status="failed")

    assert timing["status"] == "failed"
    assert timing["duration_seconds"] == 0.5
    assert "items" not in timing
