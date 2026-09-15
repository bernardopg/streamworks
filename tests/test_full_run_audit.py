"""Gate pós-publicação da validação exaustiva."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

CI_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

from validate_full_run import audit_full_run, audit_published_snapshot  # noqa: E402


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _full_run_fixture(tmp_path: Path) -> Path:
    run_id = "run-complete"
    report = tmp_path / "data" / "reports" / "2026-08-11"
    snapshot = tmp_path / "playlists" / "snapshots" / run_id
    snapshot.mkdir(parents=True)
    artifacts = {
        "master.m3u": b"#EXTM3U\n",
        "normalized.m3u": b"#EXTM3U\n",
        "functional.m3u": b"#EXTM3U\n",
        "profiles/all.m3u": b"#EXTM3U\n",
    }
    hashes = {}
    for name, payload in artifacts.items():
        path = snapshot / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        hashes[name] = hashlib.sha256(payload).hexdigest()
    _write_json(
        snapshot / "manifest.json",
        {
            "run_id": run_id,
            "artifacts": [
                "master.m3u",
                "normalized.m3u",
                "functional.m3u",
                "profiles/",
            ],
            "sha256": hashes,
        },
    )
    _write_json(
        tmp_path / "playlists" / "current.json",
        {"run_id": run_id, "snapshot": str(snapshot)},
    )
    _write_json(report / "daily.json", {"run_id": run_id, "status": "published"})
    _write_json(
        report / "fetch.json",
        [
            {"name": "source-ok", "status": "ok"},
            {"name": "source-down", "status": "fail"},
        ],
    )
    _write_json(
        report / "epg_report.json",
        {
            "run_id": run_id,
            "status": "completed",
            "total": 2,
            "tested": 2,
            "valid": 1,
            "invalid": 1,
        },
    )
    _write_json(
        report / "merge.json",
        {"run_id": run_id, "status": "completed", "entries": 12},
    )
    _write_json(
        report / "normalize.json",
        {"run_id": run_id, "status": "completed", "entries_out": 10},
    )
    _write_json(
        report / "validation.json",
        {
            "run_id": run_id,
            "status": "completed",
            "total_checked": 10,
            "tested_total": 10,
            "valid": 7,
            "invalid": 3,
            "not_tested": 0,
            "published": 7,
            "fresh_tested": 10,
            "fresh_valid": 7,
            "cache_hits": 0,
            "cached_valid": 0,
            "cached_invalid": 0,
            "metrics_contract": {
                "schema": "streamworks-validation-metrics/v1",
                "valid": True,
                "errors": [],
            },
            "http_preflight_enabled": True,
            "active_probe": True,
            "host_prefilter_enabled": False,
            "circuit_breaker_enabled": False,
            "ffmpeg_memory_limit_mib": 640,
        },
    )
    _write_json(
        report / "logo_report.json",
        {
            "run_id": run_id,
            "status": "completed",
            "streams_total": 7,
            "streams_with_accessible_logo": 5,
            "streams_without_accessible_logo": 2,
        },
    )
    _write_json(
        report / "profiles.json",
        {"run_id": run_id, "status": "completed", "count": 1},
    )
    return tmp_path


def test_audit_full_run_covers_every_operational_surface(tmp_path: Path) -> None:
    root = _full_run_fixture(tmp_path)

    result = audit_full_run(root)

    assert result["ok"] is True
    assert result["run_id"] == "run-complete"
    assert result["coverage"] == {
        "sources": True,
        "epgs": True,
        "lists": True,
        "streams": True,
        "profiles": True,
        "logos": True,
        "snapshot": True,
    }
    assert result["metrics"]["sources_tested"] == 2
    assert result["metrics"]["source_failures"] == 1
    assert result["metrics"]["epgs_tested"] == 2
    assert result["metrics"]["streams_not_tested"] == 0
    assert result["warnings"]


def test_audit_full_run_uses_daily_envelope_across_midnight(tmp_path: Path) -> None:
    root = _full_run_fixture(tmp_path)
    early = root / "data" / "reports" / "2026-08-11"
    late = root / "data" / "reports" / "2026-08-12"
    daily = json.loads((early / "daily.json").read_text(encoding="utf-8"))
    daily.update(
        {
            "fetch": {
                "run_id": "run-complete",
                "status": "completed",
                "total": 2,
                "ok": 1,
                "fail": 1,
                "backoff_skipped": 0,
            },
            "epgs": json.loads((early / "epg_report.json").read_text()),
            "merge": json.loads((early / "merge.json").read_text()),
            "normalize": json.loads((early / "normalize.json").read_text()),
            "validate": json.loads((early / "validation.json").read_text()),
            "profiles": json.loads((early / "profiles.json").read_text()),
            "logos": json.loads((early / "logo_report.json").read_text()),
        }
    )
    _write_json(late / "daily.json", daily)
    for sidecar in early.glob("*.json"):
        sidecar.unlink()

    result = audit_full_run(root, "run-complete")

    assert result["ok"] is True
    assert result["metrics"]["sources_tested"] == 2
    assert result["metrics"]["streams_tested"] == 10
    assert result["metrics"]["snapshot_files_verified"] == 4


def test_integrity_audit_reuses_the_successful_prepublication_metrics(
    tmp_path: Path,
) -> None:
    root = _full_run_fixture(tmp_path)
    report_dir = root / "data" / "reports" / "2026-08-11"
    _write_json(
        report_dir / "full-candidate-audit-run-complete.json",
        {
            "ok": True,
            "run_id": "run-complete",
            "metrics": {"streams_tested": 10, "streams_published": 7},
        },
    )

    result = audit_published_snapshot(root)

    assert result["ok"] is True
    assert result["metrics"]["streams_tested"] == 10
    assert result["metrics"]["snapshot_files_verified"] == 4


def test_integrity_audit_fails_closed_without_prepublication_gate(
    tmp_path: Path,
) -> None:
    result = audit_published_snapshot(_full_run_fixture(tmp_path))

    assert result["ok"] is False
    assert any("gate pré-publicação" in failure for failure in result["failures"])


def test_audit_full_run_rejects_validation_without_metric_contract(
    tmp_path: Path,
) -> None:
    root = _full_run_fixture(tmp_path)
    path = root / "data" / "reports" / "2026-08-11" / "validation.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("metrics_contract")
    _write_json(path, report)

    result = audit_full_run(root)

    assert result["ok"] is False
    assert result["coverage"]["streams"] is False
    assert any("contrato canônico" in failure for failure in result["failures"])


def test_audit_full_run_reports_empty_profiles(tmp_path: Path) -> None:
    root = _full_run_fixture(tmp_path)
    path = root / "data" / "reports" / "2026-08-11" / "profiles.json"
    _write_json(
        path,
        {
            "run_id": "run-complete",
            "status": "completed",
            "profiles": [
                {"slug": "useful", "entries": 12},
                {"slug": "empty", "entries": 0},
            ],
        },
    )

    result = audit_full_run(root)

    assert result["ok"] is True
    assert result["metrics"]["profiles_total"] == 2
    assert result["metrics"]["profiles_empty"] == 1
    assert any("empty" in warning for warning in result["warnings"])


def test_audit_full_run_accepts_explicitly_unsupported_drm(tmp_path: Path) -> None:
    root = _full_run_fixture(tmp_path)
    validation = root / "data" / "reports" / "2026-08-11" / "validation.json"
    payload = json.loads(validation.read_text(encoding="utf-8"))
    payload.update(
        {
            "tested_total": 9,
            "invalid": 2,
            "not_tested": 1,
            "not_tested_reasons": {"unsupported_drm": 1},
        }
    )
    _write_json(validation, payload)

    result = audit_full_run(root)

    assert result["ok"] is True


def test_audit_full_run_rejects_untested_stream_and_corrupt_snapshot(
    tmp_path: Path,
) -> None:
    root = _full_run_fixture(tmp_path)
    validation = root / "data" / "reports" / "2026-08-11" / "validation.json"
    payload = json.loads(validation.read_text(encoding="utf-8"))
    payload.update({"tested_total": 9, "invalid": 2, "not_tested": 1})
    _write_json(validation, payload)
    (root / "playlists" / "snapshots" / "run-complete" / "functional.m3u").write_text(
        "corrupt", encoding="utf-8"
    )

    result = audit_full_run(root)

    assert result["ok"] is False
    assert any("não testados" in failure for failure in result["failures"])
    assert any("hash" in failure for failure in result["failures"])
