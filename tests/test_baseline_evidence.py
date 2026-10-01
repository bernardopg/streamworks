"""Gate de evidência D4: falhar fechado sem alterar os arquivos comparados."""

from __future__ import annotations

import copy
import importlib
import json
import sys
from pathlib import Path

import pytest


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools/ci"))
    return importlib.import_module("compare_run_profiles")


@pytest.fixture
def evidence():
    profile = {
        "run_id": "before",
        "attempt": "1",
        "status": "completed",
        "phase_timings_truncated": False,
        "excluded_phase_count": 0,
        "stages": {"validate": {}},
    }
    report = {
        "run_id": "before",
        "attempt": 1,
        "status": "completed",
        "image_digest": "a" * 64,
        "preset": "sweet-full",
        "run_kind": "full",
        "config_hash": "config",
        "egress_id": "egress",
        "stages": {
            "validate": {
                "input_sha256": "b" * 64,
                "cohort_sha256": "c" * 64,
                "cache_mode": "refresh",
                "include_auxiliary": False,
                "cache_hits": 0,
                "workers": 4,
                "timeout": 20,
                "limit": 0,
                "max_inflight": 8,
            }
        },
    }
    after_profile = {**copy.deepcopy(profile), "run_id": "after"}
    after_report = {
        **copy.deepcopy(report),
        "run_id": "after",
        "image_digest": "d" * 64,
    }
    return profile, after_profile, report, after_report


def test_matching_inputs_allow_code_change_without_claiming_causality(tool, evidence):
    result = tool.comparison_evidence(*evidence)
    assert result["compatible"] is True
    assert result["image_changed"] is True
    assert result["blocked_by"] == []
    assert "adaptive_history_state" in result["unverified"]
    assert "published_artifact_equivalence" in result["unverified"]


def test_digest_prefix_does_not_invent_image_change(tool, evidence):
    evidence[3]["image_digest"] = "sha256:" + evidence[2]["image_digest"]
    result = tool.comparison_evidence(*evidence)
    assert result["compatible"] is True and result["image_changed"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("run_id", "wrong"),
        ("attempt", 2),
        ("status", "running"),
        ("image_digest", "unknown"),
        ("preset", "other"),
        ("run_kind", "daily"),
        ("config_hash", "changed"),
        ("egress_id", "other"),
    ],
)
def test_identity_context_mismatch_blocks_comparison(tool, evidence, field, value):
    evidence[3][field] = value
    result = tool.comparison_evidence(*evidence)
    assert result["compatible"] is False and result["blocked_by"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("input_sha256", "changed"),
        ("cohort_sha256", "e" * 64),
        ("cache_mode", "reuse"),
        ("cache_hits", 1),
        ("include_auxiliary", True),
        ("workers", True),
        ("timeout", 21),
        ("limit", 10),
        ("max_inflight", 9),
    ],
)
def test_population_cache_or_budget_changes_are_explicit(tool, evidence, field, value):
    evidence[3]["stages"]["validate"][field] = value
    result = tool.comparison_evidence(*evidence)
    assert result["compatible"] is False and result["blocked_by"]


@pytest.mark.parametrize(
    "shape",
    [{}, {"stages": []}, {"stages": {"validate": []}}, {"egress_id": "unknown"}],
)
def test_legacy_or_malformed_evidence_is_not_treated_as_equivalent(
    tool, evidence, shape
):
    evidence[2].update(shape)
    if not shape:
        evidence[2].clear()
    assert tool.comparison_evidence(*evidence)["compatible"] is False


@pytest.mark.parametrize(
    "patch",
    [
        {"phase_timings_truncated": True},
        {"excluded_phase_count": 1},
        {"stages": {}},
        {"status": "failed"},
    ],
)
def test_incomplete_profile_blocks_comparison(tool, evidence, patch):
    evidence[0].update(patch)
    assert tool.comparison_evidence(*evidence)["compatible"] is False


@pytest.mark.parametrize("counter", [-1, True, "10"])
def test_invalid_work_counter_is_not_a_workload(tool, tmp_path, counter):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "schema": "streamworks-run-progress/v1",
                "phase_timings": [
                    {
                        "status": "completed",
                        "stage": "validate",
                        "elapsed_seconds": 1,
                        "completed": counter,
                    }
                ],
            }
        )
    )
    with pytest.raises(ValueError, match="contador"):
        tool.summarize(path)


@pytest.mark.parametrize("mismatch", [False, True])
def test_strict_cli_exit_codes_and_read_only_contract(
    tool, evidence, tmp_path, monkeypatch, capsys, mismatch
):
    paths = []
    for index, (profile, report) in enumerate(
        ((evidence[0], evidence[2]), (evidence[1], evidence[3]))
    ):
        pp = tmp_path / f"profile-{index}.json"
        rp = tmp_path / f"report-{index}.json"
        pp.write_text(
            json.dumps(
                {
                    "schema": "streamworks-run-progress/v1",
                    **profile,
                    "phase_timings": [
                        {
                            "status": "completed",
                            "stage": "validate",
                            "elapsed_seconds": index + 1,
                            "completed": 2,
                        }
                    ],
                }
            )
        )
        if index == 1 and mismatch:
            report["egress_id"] = "different"
        rp.write_text(json.dumps(report))
        paths.extend([pp, rp])
    before = {p: p.read_bytes() for p in paths}
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "compare",
            str(paths[2]),
            "--baseline",
            str(paths[0]),
            "--baseline-run-report",
            str(paths[1]),
            "--candidate-run-report",
            str(paths[3]),
            "--require-comparable",
        ],
    )
    assert tool.main() == (3 if mismatch else 0)
    output = json.loads(capsys.readouterr().out)
    assert output["comparison_evidence"]["compatible"] is not mismatch
    assert "different" not in json.dumps(output)
    assert {p: p.read_bytes() for p in paths} == before


@pytest.mark.parametrize(
    "args",
    [
        ["--require-comparable"],
        ["--candidate-run-report", "run.json"],
        ["--baseline", "base.json", "--require-comparable"],
        ["--baseline-run-report", "one", "--candidate-run-report", "two"],
    ],
)
def test_cli_requires_explicit_complete_inputs(tool, monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["compare", "profile.json", *args])
    with pytest.raises(SystemExit) as exc:
        tool.main()
    assert exc.value.code == 2


@pytest.mark.parametrize("count", [None, True, -1])
def test_profile_rejects_invalid_history_count(tool, tmp_path, count):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "schema": "streamworks-run-progress/v1",
                "phase_timings": [],
                "phase_timings_count": count,
            }
        )
    )
    with pytest.raises(ValueError, match="phase_timings_count"):
        tool.summarize(path)


def test_unreported_truncation_is_inferred(tool, tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "schema": "streamworks-run-progress/v1",
                "phase_timings": [],
                "phase_timings_count": 100,
                "phase_timings_truncated": False,
            }
        )
    )
    assert tool.summarize(path)["phase_timings_truncated"] is True


def test_completed_cannot_exceed_total(tool, tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "schema": "streamworks-run-progress/v1",
                "phase_timings": [
                    {
                        "stage": "validate",
                        "status": "completed",
                        "elapsed_seconds": 1,
                        "completed": 2,
                        "total": 1,
                    }
                ],
            }
        )
    )
    with pytest.raises(ValueError, match="excede"):
        tool.summarize(path)


def test_invalid_ordinal_is_not_matching_attempt(tool, evidence):
    evidence[0]["attempt"] = evidence[2]["attempt"] = -1
    result = tool.comparison_evidence(*evidence)
    assert result["checks"]["baseline_attempt"] is False


def test_invalid_run_report_is_rejected(tool, tmp_path):
    path = tmp_path / "report.json"
    path.write_text("[]")
    with pytest.raises(ValueError, match="objeto"):
        tool._read_run_report(path)
