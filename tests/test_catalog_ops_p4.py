"""P4: operações explícitas e seguras do catálogo/snapshots."""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import iptv_ops
import iptv_pipeline
from iptv_catalog import CatalogStore, PipelineRun
import pytest


def test_catalog_ops_are_json_safe_and_compaction_defaults_to_dry_run(project_env):
    path = project_env["data"] / "catalog.db"
    run = PipelineRun.create([])
    with CatalogStore(path) as catalog:
        catalog.upsert_run(run, status="completed")
    stats = iptv_pipeline.catalog_stats()
    assert stats["exists"] is True
    assert stats["tables"]["pipeline_runs"] == 1
    assert iptv_pipeline.catalog_compact()["dry_run"] is True
    assert iptv_pipeline.runs_list()[0]["run_id"] == run.run_id


def test_catalog_verify_accepts_only_matching_snapshot_pointer(
    project_env, monkeypatch
):
    snapshot = project_env["tmp"] / "snapshot"
    snapshot.mkdir()
    snapshot.joinpath("manifest.json").write_text(
        json.dumps({"run_id": "run-1"}), encoding="utf-8"
    )
    pointer = project_env["tmp"] / "current.json"
    pointer.write_text(
        json.dumps({"run_id": "run-1", "snapshot": str(snapshot)}), encoding="utf-8"
    )
    monkeypatch.setattr(iptv_pipeline, "CURRENT_SNAPSHOT_POINTER", pointer)
    assert iptv_pipeline.catalog_verify()["snapshot_valid"] is True
    pointer.write_text(
        json.dumps({"run_id": "other", "snapshot": str(snapshot)}), encoding="utf-8"
    )
    assert iptv_pipeline.catalog_verify()["snapshot_valid"] is False


def test_cutover_requires_configured_number_of_consistent_shadow_runs(project_env):
    path = project_env["data"] / "catalog.db"
    with CatalogStore(path) as catalog:
        for index in range(2):
            run = PipelineRun.create([])
            catalog.upsert_run(run, status="completed")
            catalog.connection.execute(
                "INSERT INTO streams(canonical_url,cache_key,host,scheme,first_seen_at,last_seen_at) VALUES(?,?,?,?,?,?)",
                (
                    f"https://{index}.example/live",
                    f"key-{index}",
                    "example",
                    "https",
                    "x",
                    "x",
                ),
            )
            stream_id = catalog.connection.execute(
                "SELECT stream_id FROM streams WHERE cache_key=?", (f"key-{index}",)
            ).fetchone()[0]
            catalog.connection.execute(
                "INSERT INTO stream_variants(stream_id,export_url_ref,authorization_fingerprint,first_seen_at,last_seen_at) VALUES(?,?,?,?,?)",
                (stream_id, f"https://{index}.example/live", "", "x", "x"),
            )
            variant_id = catalog.connection.execute(
                "SELECT variant_id FROM stream_variants WHERE stream_id=?", (stream_id,)
            ).fetchone()[0]
            catalog.connection.execute(
                "INSERT INTO sources(name,url_ref,source_group) VALUES(?,?,?)",
                (f"s{index}", f"u{index}", "g"),
            )
            source_id = catalog.connection.execute(
                "SELECT source_id FROM sources WHERE name=?", (f"s{index}",)
            ).fetchone()[0]
            payload_id = catalog._origin_payload_id("x", "{}", "[]", "", "g")
            catalog.connection.execute(
                "INSERT INTO stream_origins(run_id,variant_id,source_id,payload_id,ordinal) VALUES(?,?,?,?,?)",
                (run.run_id, variant_id, source_id, payload_id, 1),
            )
            catalog.connection.execute(
                "INSERT INTO validation_results(run_id,variant_id,status,stage,detail_sanitized,checked_at,cache_hit) VALUES(?,?,?,?,?,?,?)",
                (run.run_id, variant_id, "ok", "active", "", "x", 0),
            )
    assert iptv_pipeline.catalog_cutover_status(3)["ready"] is False
    assert iptv_pipeline.catalog_cutover_status(2)["ready"] is True

    # Completed legacy/non-catalog runs must not consume slots in the evidence window.
    with CatalogStore(path) as catalog:
        for _ in range(2):
            catalog.upsert_run(PipelineRun.create([]), status="completed")
    status = iptv_pipeline.catalog_cutover_status(2)
    assert status["ready"] is True
    assert status["consistent_runs"] == 2


def test_catalog_export_candidate_is_isolated_and_requires_catalog_coverage(
    project_env, monkeypatch
):
    path = project_env["data"] / "catalog.db"
    run = PipelineRun.create([])
    url = "https://user:secret@example.test/live.m3u8?token=private"
    entry = SimpleNamespace(
        url=url,
        title="Canal",
        attrs={"tvg-id": "canal"},
        extra=[],
        source="fonte",
        source_url="https://source.example/list.m3u",
        source_group="grupo",
    )
    with CatalogStore(path) as catalog:
        catalog.upsert_run(run, status="completed")
        catalog.record_entry(run, entry, 1)
        catalog.record_validation(run, entry, True, "ok", None, False)

    snapshot = project_env["tmp"] / "snapshot"
    snapshot.mkdir()
    snapshot.joinpath("normalized.m3u").write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="canal",Canal\n' + url + "\n", encoding="utf-8"
    )
    candidates = project_env["tmp"] / "candidates"
    monkeypatch.setattr(iptv_pipeline, "CANDIDATES_DIR", candidates)

    result = iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)
    assert result["entries"] == 1
    assert (candidates / run.run_id / "normalized.m3u").is_file()
    assert not (project_env["current"] / "normalized.m3u").exists()


def test_catalog_direct_export_matches_legacy_contract_and_keeps_m3u_extras(
    project_env, monkeypatch
):
    path = project_env["data"] / "catalog.db"
    run = PipelineRun.create([])
    url = "https://example.test/live.m3u8"
    entry = iptv_pipeline.Entry(
        source="fonte",
        source_url="https://source.example/list.m3u",
        source_group="grupo",
        source_notes="raw download",
        url=url,
        title="Canal",
        attrs={"tvg-id": "canal"},
        extra=[
            "#EXTVLCOPT:http-user-agent=Agent",
            "#KODIPROP:inputstream=inputstream.adaptive",
            "#EXTGRP:grupo legado",
        ],
    )
    with CatalogStore(path) as catalog:
        catalog.upsert_run(run, status="completed")
        catalog.record_entry(run, entry, 1)
        catalog.record_validation(run, entry, True, "ok", None, False)
        origin = catalog.connection.execute(
            "SELECT raw_extra_json,raw_source_notes FROM stream_origins_full"
        ).fetchone()
        assert json.loads(origin["raw_extra_json"])[2] == "#EXTGRP:grupo legado"
        assert origin["raw_source_notes"] == "raw download"

    legacy = dataclasses.replace(entry)
    legacy.attrs.setdefault("group-title", legacy.source_group)
    legacy.attrs.setdefault("tvg-name", legacy.title)
    legacy.extra = [
        line for line in legacy.extra if line.startswith(("#EXTVLCOPT", "#KODIPROP"))
    ]
    snapshot = project_env["tmp"] / "snapshot"
    snapshot.mkdir()
    iptv_pipeline.write_playlist(
        snapshot / "normalized.m3u",
        [legacy],
        "IPTV Normalized",
        "Lista organizada com nomes ricos e filtros aplicados",
        rich_titles=True,
    )
    candidates = project_env["tmp"] / "candidates"
    monkeypatch.setattr(iptv_pipeline, "CANDIDATES_DIR", candidates)

    result = iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)
    assert result["exporter"] == "catalog-direct-v3"
    compare = iptv_pipeline.catalog_compare_candidate(run.run_id, snapshot_dir=snapshot)
    assert compare["status"] == "accepted"
    rendered = (candidates / run.run_id / "normalized.m3u").read_text(encoding="utf-8")
    assert "#EXTVLCOPT:http-user-agent=Agent" in rendered
    assert "#KODIPROP:inputstream=inputstream.adaptive" in rendered
    assert "#EXTGRP" not in rendered


def test_catalog_direct_export_preserves_rendered_extinf_contract(
    project_env, monkeypatch
):
    """A origem pós-renderização evita reinterpretar escapes M3U históricos."""
    path = project_env["data"] / "catalog.db"
    run = PipelineRun.create([])
    url = "https://example.test/rendered.m3u8"
    raw_extinf = '#EXTINF:-1 tvg-id="Canal HD" tvg-name="Canal",Canal'
    entry = iptv_pipeline.Entry(
        source="fonte",
        source_url=f"catalog-normalized-rendered://{run.run_id}",
        source_group="grupo",
        source_notes="rendered",
        url=url,
        title="Canal",
        attrs={"tvg-id": "Canal HD", "tvg-name": "Canal"},
        raw_extinf=raw_extinf,
    )
    with CatalogStore(path) as catalog:
        catalog.upsert_run(run, status="completed")
        catalog.record_entry(run, entry, 1)
        catalog.record_validation(run, entry, True, "ok", None, False)
        origin = catalog.connection.execute(
            "SELECT raw_attrs_json FROM stream_origins_full"
        ).fetchone()
        persisted = json.loads(origin["raw_attrs_json"])
        assert persisted["_catalog_title_rendered"] == "1"
        assert persisted["_catalog_extinf"] == raw_extinf

    snapshot = project_env["tmp"] / "snapshot"
    snapshot.mkdir()
    snapshot.joinpath("normalized.m3u").write_text(
        f"#EXTM3U\n{raw_extinf}\n{url}\n", encoding="utf-8"
    )
    candidates = project_env["tmp"] / "candidates"
    monkeypatch.setattr(iptv_pipeline, "CANDIDATES_DIR", candidates)

    iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)
    assert (
        iptv_pipeline.catalog_compare_candidate(run.run_id, snapshot_dir=snapshot)[
            "status"
        ]
        == "accepted"
    )
    assert raw_extinf in (candidates / run.run_id / "normalized.m3u").read_text(
        encoding="utf-8"
    )


def test_catalog_direct_export_fails_closed_when_url_cannot_be_rehydrated(
    project_env, monkeypatch
):
    path = project_env["data"] / "catalog.db"
    run = PipelineRun.create([])
    entry = SimpleNamespace(
        url="https://example.test/live.m3u8",
        title="Canal",
        attrs={},
        extra=[],
        source="fonte",
        source_url="https://source.example/list.m3u",
        source_group="grupo",
    )
    with CatalogStore(path) as catalog:
        catalog.upsert_run(run, status="completed")
        catalog.record_entry(run, entry, 1)
        catalog.record_validation(run, entry, True, "ok", None, False)
    snapshot = project_env["tmp"] / "snapshot"
    snapshot.mkdir()
    snapshot.joinpath("normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(
        iptv_pipeline, "CANDIDATES_DIR", project_env["tmp"] / "candidates"
    )

    with pytest.raises(RuntimeError, match="missing_refs=1"):
        iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)


def test_catalog_active_requires_approved_evidence_and_rolls_back_atomically(
    project_env, monkeypatch
):
    run_id = "candidate-run"
    candidates = project_env["tmp"] / "candidates"
    candidate = candidates / run_id
    candidate.mkdir(parents=True)
    candidate.joinpath("normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    candidate.joinpath("manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "sha256": "candidate-sha",
                "exporter": "catalog-direct-v3",
            }
        ),
        encoding="utf-8",
    )
    candidate.joinpath("compare.json").write_text(
        json.dumps({"run_id": run_id, "status": "accepted"}), encoding="utf-8"
    )
    promotion = project_env["tmp"] / "catalog-promotion.json"
    promotion.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "status": "promoted",
                "candidate_sha256": "candidate-sha",
            }
        ),
        encoding="utf-8",
    )
    active = project_env["tmp"] / "catalog-active.json"
    monkeypatch.setattr(iptv_pipeline, "CANDIDATES_DIR", candidates)
    monkeypatch.setattr(iptv_pipeline, "CATALOG_PROMOTION_POINTER", promotion)
    monkeypatch.setattr(iptv_pipeline, "CATALOG_ACTIVE_POINTER", active)
    monkeypatch.setattr(
        iptv_pipeline, "catalog_cutover_status", lambda required: {"ready": True}
    )
    monkeypatch.setattr(
        iptv_pipeline, "catalog_verify", lambda: {"snapshot_valid": True}
    )

    activated = iptv_pipeline.catalog_activate(run_id)
    assert activated["mode"] == "active"
    assert iptv_pipeline.catalog_active_status()["ready"] is True
    assert iptv_pipeline.catalog_rollback()["mode"] == "shadow"
    assert iptv_pipeline.catalog_active_status()["ready"] is False


def test_catalog_activate_keeps_only_one_rollback_pointer(project_env, monkeypatch):
    run_id = "candidate-run"
    candidates = project_env["tmp"] / "candidates"
    candidate = candidates / run_id
    candidate.mkdir(parents=True)
    candidate.joinpath("normalized.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    candidate.joinpath("manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "sha256": "candidate-sha",
                "exporter": "catalog-direct-v3",
            }
        ),
        encoding="utf-8",
    )
    candidate.joinpath("compare.json").write_text(
        json.dumps({"run_id": run_id, "status": "accepted"}),
        encoding="utf-8",
    )
    promotion = project_env["tmp"] / "catalog-promotion.json"
    promotion.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "status": "promoted",
                "candidate_sha256": "candidate-sha",
            }
        ),
        encoding="utf-8",
    )
    active = project_env["tmp"] / "catalog-active.json"
    active.write_text(
        json.dumps(
            {
                "run_id": "previous",
                "mode": "active",
                "previous_pointer": {"run_id": "ancestor"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "CANDIDATES_DIR", candidates)
    monkeypatch.setattr(iptv_pipeline, "CATALOG_PROMOTION_POINTER", promotion)
    monkeypatch.setattr(iptv_pipeline, "CATALOG_ACTIVE_POINTER", active)
    monkeypatch.setattr(
        iptv_pipeline, "catalog_cutover_status", lambda required: {"ready": True}
    )
    monkeypatch.setattr(
        iptv_pipeline, "catalog_verify", lambda: {"snapshot_valid": True}
    )

    iptv_pipeline.catalog_activate(run_id)

    payload = json.loads(active.read_text(encoding="utf-8"))
    assert payload["previous_pointer"]["run_id"] == "previous"
    assert "previous_pointer" not in payload["previous_pointer"]

    # Ponteiro ativo corrompido (não é objeto JSON): não há rollback a guardar.
    active.write_text(json.dumps(["corrompido"]), encoding="utf-8")
    iptv_pipeline.catalog_activate(run_id)
    payload = json.loads(active.read_text(encoding="utf-8"))
    assert payload["run_id"] == run_id
    assert payload["previous_pointer"] == {}


def test_daily_cli_accepts_validation_preset_and_discovery_skip():
    args = iptv_ops.build_parser().parse_args(
        ["daily", "--preset", "overnight", "--no-discover"]
    )
    assert args.preset == "overnight"
    assert args.no_discover is True


def test_daily_cli_summary_does_not_emit_internal_stream_details():
    report = {
        "run_id": "run-1",
        "status": "published",
        "fetch": {"source_url": "https://user:secret@example.test/list.m3u"},
        "stats": {"metrics": {"normalized_entries": 12}},
        "snapshot": {
            "run_id": "run-1",
            "snapshot": "/tmp/snapshot",
            "pointer": "/tmp/current.json",
            "artifacts": ["functional.m3u"],
            "sha256": {"functional.m3u": "hash"},
        },
    }
    summary = iptv_pipeline.daily_cli_summary(report)
    serialized = json.dumps(summary)
    assert "secret" not in serialized
    assert "sha256" not in serialized
    assert summary["metrics"] == {"normalized_entries": 12}


def test_catalog_export_handles_utf8_split_at_encoding_sample_boundary(
    project_env, monkeypatch
):
    path = project_env["data"] / "catalog.db"
    run = PipelineRun.create([])
    url = "https://example.test/canal-á.m3u8"
    entry = SimpleNamespace(
        url=url,
        title="Canal",
        attrs={},
        extra=[],
        source="fonte",
        source_url="https://source.example/list.m3u",
        source_group="grupo",
    )
    with CatalogStore(path) as catalog:
        catalog.upsert_run(run, status="completed")
        catalog.record_entry(run, entry, 1)
        catalog.record_validation(run, entry, True, "ok", None, False)

    snapshot = project_env["tmp"] / "snapshot-utf8-boundary"
    snapshot.mkdir()
    prefix = b"#EXTM3U\n# "
    content = (
        prefix
        + b"x" * (131_071 - len(prefix))
        + "á\n#EXTINF:-1,Canal\n".encode()
        + f"{url}\n".encode()
    )
    snapshot.joinpath("normalized.m3u").write_bytes(content)
    monkeypatch.setattr(
        iptv_pipeline, "CANDIDATES_DIR", project_env["tmp"] / "candidates"
    )

    result = iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)
    assert result["entries"] == 1


def test_catalog_verify_uses_quick_check_unless_deep_is_explicit(
    project_env, monkeypatch
):
    path = project_env["data"] / "catalog.db"
    with CatalogStore(path):
        pass
    calls: list[str] = []
    monkeypatch.setattr(
        CatalogStore,
        "verify_quick_integrity",
        lambda self: calls.append("quick"),
    )
    monkeypatch.setattr(
        CatalogStore,
        "verify_integrity",
        lambda self, **kwargs: calls.append("deep"),
    )

    quick = iptv_pipeline.catalog_verify()
    deep = iptv_pipeline.catalog_verify(deep=True)

    assert quick["integrity_mode"] == "quick"
    assert deep["integrity_mode"] == "deep"
    assert calls == ["quick", "deep"]
