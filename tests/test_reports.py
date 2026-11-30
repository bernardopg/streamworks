"""Testes para relatório HTML de validação e comparação histórica."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import iptv_pipeline as pipeline_module
from iptv_pipeline import (
    compact_daily_report,
    compare_validations,
    render_validation_report_html,
)

# ─────────────────────────────── helpers ─────────────────────────────────────


def _make_validation_report(
    date: str,
    total: int,
    valid: int,
    sources: list[tuple[str, int, int]] | None = None,  # (name, total, valid)
) -> dict:
    ranking = []
    for src, stotal, svalid in sources or [("src_default", total, valid)]:
        sinvalid = stotal - svalid
        rate = round((svalid / max(1, stotal)) * 100, 2)
        ranking.append(
            {
                "source": src,
                "total": stotal,
                "valid": svalid,
                "invalid": sinvalid,
                "success_rate": rate,
                "score": rate,
            }
        )
    return {
        "today": date,
        "input": "/playlists/current/normalized.m3u",
        "output": "/playlists/current/functional.m3u",
        "total_checked": total,
        "valid": valid,
        "invalid": total - valid,
        "cache_hits": 0,
        "cache_ttl": 86400,
        "timeout": 10,
        "workers": 8,
        "source_ranking": ranking,
        "invalid_samples": [
            f"http://dead.net/stream{i}.m3u8" for i in range(min(5, total - valid))
        ],
        "top_failures": [{"detail": "http=404", "count": total - valid}],
    }


def _write_report(reports_dir: Path, date: str, report: dict) -> Path:
    d = reports_dir / date
    d.mkdir(parents=True, exist_ok=True)
    p = d / "validation.json"
    p.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return p


# ──────────────────────────── render_validation_report_html ──────────────────


class TestRenderValidationReportHtml:
    def test_file_created(self, tmp_path):
        report = _make_validation_report("2026-01-15", 100, 80)
        out = render_validation_report_html(report, tmp_path)
        assert out.exists()
        assert out.name == "report.html"

    def test_html_structure(self, tmp_path):
        report = _make_validation_report("2026-01-15", 100, 80)
        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "Relatório de Validação" in content
        assert "Ranking por fonte" in content
        assert "taxa de sucesso" in content
        assert "Principais causas de falha" in content

    def test_metrics_present(self, tmp_path):
        report = _make_validation_report("2026-01-15", 200, 150)
        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")
        assert "200" in content  # total
        assert "150" in content  # valid
        assert "50" in content  # invalid
        assert "75.0%" in content  # success_pct

    def test_source_ranking_rows(self, tmp_path):
        sources = [("canalA", 100, 90), ("canalB", 50, 10)]
        report = _make_validation_report("2026-01-15", 150, 100, sources)
        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")
        assert "canalA" in content
        assert "canalB" in content

    def test_invalid_samples_shown(self, tmp_path):
        report = _make_validation_report("2026-01-15", 10, 5)
        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")
        assert "http://dead.net/stream0.m3u8" in content

    def test_zero_invalid_no_crash(self, tmp_path):
        report = _make_validation_report("2026-01-15", 100, 100)
        report["top_failures"] = []
        report["invalid_samples"] = []
        out = render_validation_report_html(report, tmp_path)
        assert out.exists()
        assert "Nenhuma falha registrada" in out.read_text(encoding="utf-8")

    def test_html_escapes_special_chars(self, tmp_path):
        report = _make_validation_report("2026-01-15", 10, 5)
        report["source_ranking"][0]["source"] = "<script>alert(1)</script>"
        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")
        assert "<script>" not in content
        assert "&lt;script&gt;" in content

    def test_qos_summary_shown_when_present(self, tmp_path):
        report = _make_validation_report("2026-01-15", 100, 80)
        report["qos"] = {
            "scored": 80,
            "with_latency": 75,
            "tiers": {"excellent": 12, "good": 20, "marginal": 30, "poor": 18},
            "latency_stats": {"p50": 420.5, "p90": 1500.25},
            "recommendations": [{"best_url": "http://best.example/a.m3u8"}],
        }
        report["qos_playlist"] = "/playlists/current/qos_best.m3u"

        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")

        assert "QoS por stream" in content
        assert "qos_best.m3u" in content
        assert "12" in content
        assert "420.5 ms" in content

    def test_prediction_summary_shown_when_present(self, tmp_path):
        report = _make_validation_report("2026-01-15", 100, 80)
        report["predictions"] = {
            "scored": 80,
            "risk_tiers": {"high": 3, "medium": 7, "low": 70},
            "at_risk": [{"url": "http://risky.example/a.m3u8"}],
        }
        report["at_risk_playlist"] = "/playlists/current/at_risk.m3u"

        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")

        assert "Predição de falha" in content
        assert "at_risk.m3u" in content
        assert "alto risco" in content

    def test_dark_theme_colors_present(self, tmp_path):
        report = _make_validation_report("2026-01-15", 100, 80)
        out = render_validation_report_html(report, tmp_path)
        content = out.read_text(encoding="utf-8")
        assert "#07070d" in content  # Electron dark background
        assert "#a78bfa" in content  # neon violet accent
        assert "#34d399" in content  # emerald success


# ──────────────────────────── compare_validations ────────────────────────────


class TestCompareValidations:
    def test_basic_compare(self, project_env):
        rd = project_env["reports"]
        _write_report(rd, "2026-01-10", _make_validation_report("2026-01-10", 100, 70))
        _write_report(rd, "2026-01-11", _make_validation_report("2026-01-11", 100, 80))

        result = compare_validations("2026-01-10", "2026-01-11")

        assert result["date_a"] == "2026-01-10"
        assert result["date_b"] == "2026-01-11"
        assert result["rate_a"] == 70.0
        assert result["rate_b"] == 80.0
        assert result["delta_pct"] == 10.0
        assert result["trend"] == "melhora"

    def test_regression_detected(self, project_env):
        rd = project_env["reports"]
        _write_report(rd, "2026-01-10", _make_validation_report("2026-01-10", 100, 90))
        _write_report(rd, "2026-01-11", _make_validation_report("2026-01-11", 100, 60))

        result = compare_validations("2026-01-10", "2026-01-11")

        assert result["trend"] == "queda"
        assert result["delta_pct"] < 0

    def test_stable_trend(self, project_env):
        rd = project_env["reports"]
        _write_report(rd, "2026-01-10", _make_validation_report("2026-01-10", 100, 80))
        _write_report(rd, "2026-01-11", _make_validation_report("2026-01-11", 100, 81))

        result = compare_validations("2026-01-10", "2026-01-11")

        assert result["trend"] == "estavel"

    def test_source_diff_improved(self, project_env):
        rd = project_env["reports"]
        sources_a = [("canalA", 100, 50), ("canalB", 50, 40)]
        sources_b = [("canalA", 100, 90), ("canalB", 50, 42)]
        _write_report(
            rd, "2026-01-10", _make_validation_report("2026-01-10", 150, 90, sources_a)
        )
        _write_report(
            rd, "2026-01-11", _make_validation_report("2026-01-11", 150, 132, sources_b)
        )

        result = compare_validations("2026-01-10", "2026-01-11")

        improved = [r for r in result["source_diff"] if r["source"] == "canalA"]
        assert len(improved) == 1
        assert improved[0]["status"] == "improved"
        assert improved[0]["delta_rate"] == pytest.approx(40.0, abs=0.5)

    def test_source_diff_regressed(self, project_env):
        rd = project_env["reports"]
        sources_a = [("canalA", 100, 90)]
        sources_b = [("canalA", 100, 20)]
        _write_report(
            rd, "2026-01-10", _make_validation_report("2026-01-10", 100, 90, sources_a)
        )
        _write_report(
            rd, "2026-01-11", _make_validation_report("2026-01-11", 100, 20, sources_b)
        )

        result = compare_validations("2026-01-10", "2026-01-11")

        assert any(r["status"] == "regressed" for r in result["source_diff"])
        assert len(result["regressions"]) >= 1

    def test_new_source_detected(self, project_env):
        rd = project_env["reports"]
        _write_report(
            rd,
            "2026-01-10",
            _make_validation_report("2026-01-10", 100, 80, [("old_src", 100, 80)]),
        )
        _write_report(
            rd,
            "2026-01-11",
            _make_validation_report(
                "2026-01-11", 150, 120, [("old_src", 100, 80), ("new_src", 50, 40)]
            ),
        )

        result = compare_validations("2026-01-10", "2026-01-11")

        new_srcs = [r for r in result["source_diff"] if r["source"] == "new_src"]
        assert len(new_srcs) == 1
        assert new_srcs[0]["status"] == "new"

    def test_removed_source_detected(self, project_env):
        rd = project_env["reports"]
        _write_report(
            rd,
            "2026-01-10",
            _make_validation_report(
                "2026-01-10", 150, 120, [("src1", 100, 80), ("removed", 50, 40)]
            ),
        )
        _write_report(
            rd,
            "2026-01-11",
            _make_validation_report("2026-01-11", 100, 80, [("src1", 100, 80)]),
        )

        result = compare_validations("2026-01-10", "2026-01-11")

        removed = [r for r in result["source_diff"] if r["source"] == "removed"]
        assert len(removed) == 1
        assert removed[0]["status"] == "removed"

    def test_compare_saves_json(self, project_env):
        rd = project_env["reports"]
        _write_report(rd, "2026-01-10", _make_validation_report("2026-01-10", 100, 80))
        _write_report(rd, "2026-01-11", _make_validation_report("2026-01-11", 100, 85))

        compare_validations("2026-01-10", "2026-01-11")

        out = rd / "2026-01-11" / "compare_2026-01-10_vs_2026-01-11.json"
        assert out.exists()
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["trend"] == "melhora"  # 80→85 = +5pp > threshold 2pp

    def test_missing_date_raises(self, project_env):
        rd = project_env["reports"]
        _write_report(rd, "2026-01-10", _make_validation_report("2026-01-10", 100, 80))

        with pytest.raises(FileNotFoundError):
            compare_validations("2026-01-10", "1999-01-01")

    def test_delta_counts(self, project_env):
        rd = project_env["reports"]
        _write_report(rd, "2026-01-10", _make_validation_report("2026-01-10", 100, 60))
        _write_report(rd, "2026-01-11", _make_validation_report("2026-01-11", 120, 90))

        result = compare_validations("2026-01-10", "2026-01-11")

        assert result["delta_valid"] == 90 - 60
        assert result["delta_invalid"] == (120 - 90) - (100 - 60)
        assert result["delta_total"] == 120 - 100


# ─────────────────────── D1: poda de relatórios em disco ─────────────────────


class TestCompactDailyReport:
    """``daily.json`` e ``run-<id>.json`` não devem reembutir sub-relatórios."""

    def test_small_structures_pass_through_untouched(self) -> None:
        report = {
            "run_id": "abc",
            "stage_durations_seconds": {"fetch": 1.5, "validate": 900.0},
            "validate": {"total_checked": 10, "valid": 7},
        }
        assert compact_daily_report(report) == report

    def test_large_list_becomes_summary_pointing_at_sidecar(self) -> None:
        report = {
            "run_id": "abc",
            "validate": {
                "total_checked": 2,
                "qos": {"scored": 2, "streams": [{"url": "u" * 200}] * 2000},
            },
        }
        compact = compact_daily_report(report)

        assert compact["run_id"] == "abc"
        assert compact["validate"]["total_checked"] == 2
        assert compact["validate"]["qos"]["scored"] == 2
        omitted = compact["validate"]["qos"]["streams"]
        assert omitted["omitted"] is True
        assert omitted["kind"] == "list"
        assert omitted["items"] == 2000
        assert omitted["see"] == "qos.json"
        assert len(json.dumps(compact)) < len(json.dumps(report)) / 100

    def test_dict_with_many_keys_is_summarised_instead_of_recursed(self) -> None:
        report = {
            "validate": {
                "adaptive_hosts": {
                    f"h{i}.test": {"limit": 8, "failures": i} for i in range(5000)
                }
            }
        }
        compact = compact_daily_report(report)

        assert compact["validate"]["adaptive_hosts"]["kind"] == "dict"
        assert compact["validate"]["adaptive_hosts"]["items"] == 5000

    def test_disabled_by_environment_keeps_everything(self, monkeypatch) -> None:
        report = {"validate": {"streams": [{"url": "u" * 200}] * 2000}}
        monkeypatch.setattr(pipeline_module, "_DAILY_REPORT_MAX_INLINE_BYTES", 0)

        assert compact_daily_report(report) == report


def test_dashboard_stats_are_slimmed_without_losing_hub_fields():
    """O latest.json chegou a 114 MB; qos/predictions/live_guide dominavam."""
    import iptv_pipeline

    heavy = {"rows": [{"url": f"https://h.test/{i}.ts"} for i in range(4000)]}
    stats = {
        "today": "2026-07-25",
        "metrics": {"sources_total": 3},
        "validation": {"valid": 10, "source_ranking": [{"source": "a"}]},
        "source_health": {"ok": True},
        "qos": heavy,
        "predictions": heavy,
        "live_guide": heavy,
    }

    slim = iptv_pipeline._slim_dashboard_stats(stats)

    for key in ("qos", "predictions", "live_guide"):
        pruned = slim[key]["rows"]
        assert pruned["omitted"] is True
        assert pruned["see"].endswith(".json")
        assert pruned["items"] == 4000
    # O corte é o objetivo: o payload publicado tem ordens de grandeza a menos.
    assert len(json.dumps(slim)) * 20 < len(json.dumps(stats))
    # O que o Hub e o publish_status.py leem continua intacto.
    assert slim["metrics"] == stats["metrics"]
    assert slim["validation"] == stats["validation"]
    assert slim["source_health"] == stats["source_health"]
    assert slim["today"] == "2026-07-25"
    # E o original em memória não é mutado.
    assert stats["qos"] == heavy
