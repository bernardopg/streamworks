"""Comandos compostos de iptv_ops sem efeitos externos reais."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

import iptv_ops


def test_run_update_executes_stages_and_notifies(monkeypatch) -> None:
    messages = []
    notifications = []
    monkeypatch.setattr(
        iptv_ops, "feedback", lambda message, **_kwargs: messages.append(message)
    )
    monkeypatch.setattr(
        iptv_ops,
        "notify_desktop",
        lambda *args, **kwargs: notifications.append((args, kwargs)),
    )
    monkeypatch.setattr(
        iptv_ops,
        "fetch_sources",
        lambda *args: {"ok": 2, "fail": 1, "total": 3, "args": args},
    )
    monkeypatch.setattr(
        iptv_ops, "merge_playlists", lambda: {"entries": 10, "files": 2}
    )
    monkeypatch.setattr(
        iptv_ops,
        "normalize_playlist",
        lambda: {"entries_out": 8, "dropped": 2},
    )
    monkeypatch.setattr(iptv_ops, "build_profiles", lambda: {"count": 4})
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {"metrics": {}})
    rendered = []
    monkeypatch.setattr(
        iptv_ops, "render_dashboard", lambda stats: rendered.append(stats)
    )
    iptv_ops.run_update(timeout=9, workers=3, progress_every=2, limit=1)
    assert rendered == [{"metrics": {}}]
    assert any("fetch concluído" in message for message in messages)
    assert any("normalize concluído" in message for message in messages)
    assert notifications[0][1]["urgency"] == "low"


def test_report_html_missing_success_and_open(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(iptv_ops, "REPORTS_DIR", tmp_path)
    args = argparse.Namespace(date="2026-07-22", open=False)
    with pytest.raises(FileNotFoundError, match="validation.json"):
        iptv_ops._cmd_report_html(args)

    report = tmp_path / "2026-07-22"
    report.mkdir()
    (report / "validation.json").write_text(json.dumps({"valid": 10}), encoding="utf-8")
    output = report / "validation.html"
    monkeypatch.setattr(
        iptv_ops,
        "render_validation_report_html",
        lambda data, directory: output,
    )
    opened = []
    monkeypatch.setattr(iptv_ops.webbrowser, "open", opened.append)
    args.open = True
    result = iptv_ops._cmd_report_html(args)
    assert result == {"report_html": str(output), "date": "2026-07-22"}
    assert opened == [output.as_uri()]


def _quarantine_args(**overrides):
    values = {
        "revive": False,
        "min_success_pct": None,
        "sample_size": 5,
        "max_viable_entries": 100,
        "apply": False,
        "date": "2026-07-22",
        "min_total": 10,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_quarantine_commands_cover_dry_run_and_apply(monkeypatch) -> None:
    monkeypatch.setattr(iptv_ops, "suggest_revival", lambda **_kwargs: [{"name": "r"}])
    monkeypatch.setattr(iptv_ops, "apply_revival", lambda rows, **_kwargs: len(rows))
    revived = iptv_ops._cmd_quarantine_check(_quarantine_args(revive=True))
    assert revived["mode"] == "revive-dry-run"
    revived = iptv_ops._cmd_quarantine_check(
        _quarantine_args(revive=True, apply=True, min_success_pct=30)
    )
    assert revived["mode"] == "revive-apply" and revived["reactivated"] == 1

    monkeypatch.setattr(
        iptv_ops, "suggest_quarantine", lambda **_kwargs: [{"name": "q"}]
    )
    monkeypatch.setattr(iptv_ops, "apply_quarantine", lambda rows, **_kwargs: len(rows))
    quarantined = iptv_ops._cmd_quarantine_check(_quarantine_args())
    assert quarantined["mode"] == "dry-run"
    quarantined = iptv_ops._cmd_quarantine_check(
        _quarantine_args(apply=True, min_success_pct=8)
    )
    assert quarantined["mode"] == "apply" and quarantined["applied"] == 1


def test_host_block_and_dashboard_compare_commands(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        iptv_ops, "suggest_blocked_hosts", lambda **_kwargs: [{"host": "dead.test"}]
    )
    monkeypatch.setattr(iptv_ops, "apply_blocked_hosts", lambda rows: len(rows))
    args = argparse.Namespace(runs=3, min_streams=10, apply=False)
    assert iptv_ops._cmd_hosts_block(args)["mode"] == "dry-run"
    args.apply = True
    assert iptv_ops._cmd_hosts_block(args)["applied"] == 1

    comparison = tmp_path / "compare.html"
    monkeypatch.setattr(
        iptv_ops,
        "compare_dashboard_snapshots",
        lambda left, right: {
            "left": left,
            "right": right,
            "compare_path": str(comparison),
        },
    )
    opened = []
    monkeypatch.setattr(iptv_ops, "open_url", opened.append)
    result = iptv_ops._cmd_dashboard_compare(
        argparse.Namespace(left="old", right="new", open=True)
    )
    assert result["left"] == "old" and result["right"] == "new"
    assert opened == [comparison.as_uri()]


def test_hosts_block_targets_single_host(monkeypatch) -> None:
    # F3: botão inline do bot bloqueia um host específico sem tocar as heurísticas.
    applied_rows = []
    monkeypatch.setattr(
        iptv_ops,
        "apply_blocked_hosts",
        lambda rows: applied_rows.append(rows) or len(rows),
    )
    args = argparse.Namespace(host="jmp2.uk", apply=False)
    dry = iptv_ops._cmd_hosts_block(args)
    assert dry == {"mode": "dry-run", "suggested": 1, "hosts": [{"host": "jmp2.uk"}]}
    args.apply = True
    done = iptv_ops._cmd_hosts_block(args)
    assert done["mode"] == "apply" and done["applied"] == 1
    assert applied_rows == [[{"host": "jmp2.uk"}]]


def test_hosts_block_collapse_with_dead_merges_zero_ok_hosts(monkeypatch) -> None:
    monkeypatch.setattr(
        iptv_ops, "suggest_collapsed_hosts", lambda **_: [{"host": "fell.test"}]
    )
    monkeypatch.setattr(
        iptv_ops,
        "suggest_blocked_hosts",
        lambda **_: [{"host": "fell.test"}, {"host": "dead.test", "streams": 900}],
    )
    applied = []
    monkeypatch.setattr(
        iptv_ops,
        "apply_blocked_hosts",
        lambda rows, ttl_days=None: applied.append((rows, ttl_days)) or len(rows),
    )
    args = argparse.Namespace(
        host=None,
        collapse=True,
        with_dead=True,
        runs=3,
        floor=50,
        drop_pct=90.0,
        min_streams=100,
        ttl_days=14,
        apply=True,
    )
    done = iptv_ops._cmd_hosts_block(args)
    assert [row["host"] for row in done["hosts"]] == ["fell.test", "dead.test"]
    assert applied[0][1] == 14


def test_quarantine_check_filters_by_source(monkeypatch) -> None:
    # F3: botão inline quarentena só a fonte nomeada, não todas as sugeridas.
    monkeypatch.setattr(
        iptv_ops,
        "suggest_quarantine",
        lambda **_kwargs: [{"name": "a"}, {"name": "b"}],
    )
    monkeypatch.setattr(iptv_ops, "apply_quarantine", lambda rows, **_kwargs: len(rows))
    result = iptv_ops._cmd_quarantine_check(_quarantine_args(source=["a"], apply=True))
    assert result["applied"] == 1
    assert result["sources"] == [{"name": "a"}]


def test_source_reliability_command(monkeypatch) -> None:
    # F6: comando read-only devolve a série temporal por fonte.
    monkeypatch.setattr(
        iptv_ops,
        "source_reliability",
        lambda **_kwargs: [{"name": "x", "uptime_pct": 50.0, "trend_pp": -20.0}],
    )
    result = iptv_ops._cmd_source_reliability(argparse.Namespace(runs=10, min_total=20))
    assert result["count"] == 1 and result["runs"] == 10
    assert result["sources"][0]["name"] == "x"


def test_quarantine_check_trend_mode(monkeypatch) -> None:
    # F6: --trend usa a série temporal em vez do snapshot de hoje.
    called = {}

    def fake_trend(runs):
        called["runs"] = runs
        return [{"name": "decaindo"}]

    monkeypatch.setattr(iptv_ops, "suggest_quarantine_trend", fake_trend)
    monkeypatch.setattr(iptv_ops, "apply_quarantine", lambda rows, **_kwargs: len(rows))
    result = iptv_ops._cmd_quarantine_check(
        _quarantine_args(trend=True, runs=7, apply=True)
    )
    assert called["runs"] == 7
    assert result["mode"] == "apply" and result["applied"] == 1
