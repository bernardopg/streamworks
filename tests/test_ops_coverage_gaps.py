"""T1-OPS: ramos de iptv_ops sem cobertura (main, runtime, saídas e canário)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

import iptv_ops
import pytest


def test_ops_runtime_delegates_to_module_symbols(monkeypatch) -> None:
    calls: list[tuple] = []
    monkeypatch.setattr(iptv_ops, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(
        iptv_ops.subprocess, "Popen", lambda argv, **kw: calls.append(("popen", argv))
    )
    monkeypatch.setattr(
        iptv_ops.subprocess, "run", lambda argv, **kw: calls.append(("run", argv))
    )
    monkeypatch.setattr(
        iptv_ops.webbrowser, "open", lambda url: calls.append(("open", url)) or True
    )
    monkeypatch.setattr(iptv_ops.time, "sleep", lambda s: calls.append(("sleep", s)))
    runtime = iptv_ops.OpsRuntime()
    assert runtime.find_binary("kodi") == "/bin/kodi"
    runtime.popen(["a"])
    runtime.run(["b"])
    assert runtime.open_browser("http://x") is True
    runtime.sleep(0.1)
    assert [call[0] for call in calls] == ["popen", "run", "open", "sleep"]


def test_print_json_tty_uses_rich_or_falls_back(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    iptv_ops.print_json({"a": 1})
    assert '"a"' in capsys.readouterr().out
    real_import = __import__

    def no_rich(name, *args, **kwargs):
        if name == "rich":
            raise ImportError("sem rich")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", no_rich)
    iptv_ops.print_json({"b": 2})
    assert '"b": 2' in capsys.readouterr().out


def test_main_prints_each_result_type(monkeypatch, capsys, tmp_path) -> None:
    def run(result):
        parser = argparse.ArgumentParser()
        parser.set_defaults(func=lambda _args: result)
        monkeypatch.setattr(iptv_ops, "build_parser", lambda: parser)
        return iptv_ops.main([])

    assert run(tmp_path) == 0 and str(tmp_path) in capsys.readouterr().out
    assert run({"k": "v"}) == 0 and '"k"' in capsys.readouterr().out
    assert run("texto") == 0 and "texto" in capsys.readouterr().out
    assert run(7) == 0 and capsys.readouterr().out == ""


def test_main_reports_interrupt_and_failure(monkeypatch, capsys) -> None:
    def parser_raising(exc):
        parser = argparse.ArgumentParser()

        def boom(_args):
            raise exc

        parser.set_defaults(func=boom)
        return parser

    monkeypatch.setattr(
        iptv_ops, "build_parser", lambda: parser_raising(KeyboardInterrupt())
    )
    assert iptv_ops.main([]) == 130
    monkeypatch.setattr(
        iptv_ops, "build_parser", lambda: parser_raising(RuntimeError("x"))
    )
    monkeypatch.delenv("IPTV_DEBUG", raising=False)
    assert iptv_ops.main([]) == 1
    monkeypatch.setenv("IPTV_DEBUG", "1")
    assert iptv_ops.main([]) == 1
    assert "RuntimeError" in capsys.readouterr().err


def test_build_dashboard_opens_browser(monkeypatch, tmp_path) -> None:
    opened: list[str] = []
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {})
    monkeypatch.setattr(
        iptv_ops, "render_dashboard", lambda _stats: tmp_path / "i.html"
    )
    monkeypatch.setattr(iptv_ops, "open_url", lambda url, **_kw: opened.append(url))
    assert iptv_ops.build_dashboard(open_browser=True) == tmp_path / "i.html"
    assert opened and opened[0].startswith("file://")


def test_run_validate_ops_applies_preset_and_warns_under_socks(monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(iptv_ops, "is_socks_proxy_configured", lambda: True)
    monkeypatch.setattr(
        iptv_ops,
        "validate_playlist",
        lambda path, timeout, workers, limit, every, use_cache: (
            seen.update(path=path, timeout=timeout, workers=workers, cache=use_cache)
            or {"ok": True}
        ),
    )
    preset = next(iter(iptv_ops.VALIDATION_PRESETS))
    args = argparse.Namespace(
        workers=1,
        timeout=1,
        preset=preset,
        input="~/lista.m3u",
        limit=0,
        progress_every=10,
        no_cache=True,
    )
    assert iptv_ops._run_validate_ops(args) == {"ok": True}
    assert seen["workers"] == iptv_ops.VALIDATION_PRESETS[preset]["workers"]
    assert seen["cache"] is False and "~" not in str(seen["path"])
    args.preset = "tor" if "tor" in iptv_ops.VALIDATION_PRESETS else None
    args.input = None
    iptv_ops._run_validate_ops(args)
    assert seen["path"] is None


def test_hosts_block_collapse_with_dead_deduplicates(monkeypatch) -> None:
    monkeypatch.setattr(
        iptv_ops, "suggest_collapsed_hosts", lambda **_kw: [{"host": "a"}]
    )
    monkeypatch.setattr(
        iptv_ops,
        "suggest_blocked_hosts",
        lambda **_kw: [{"host": "a"}, {"host": "b"}],
    )
    args = argparse.Namespace(
        host=None,
        collapse=True,
        with_dead=True,
        runs=3,
        floor=10,
        drop_pct=50,
        min_streams=100,
        apply=False,
    )
    result = iptv_ops._cmd_hosts_block(args)
    assert [row["host"] for row in result["hosts"]] == ["a", "b"]


def test_dashboard_compare_and_report_html_open(monkeypatch, tmp_path) -> None:
    opened: list[str] = []
    monkeypatch.setattr(iptv_ops, "open_url", lambda url, **_kw: opened.append(url))
    monkeypatch.setattr(
        iptv_ops,
        "compare_dashboard_snapshots",
        lambda left, right: {"compare_path": str(tmp_path / "c.html")},
    )
    iptv_ops._cmd_dashboard_compare(argparse.Namespace(left="", right="", open=True))
    assert opened[0].endswith("c.html")

    day = tmp_path / "2026-11-14"
    day.mkdir()
    (day / "validation.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(iptv_ops, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(
        iptv_ops,
        "render_validation_report_html",
        lambda data, folder: folder / "report.html",
    )
    import webbrowser

    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    result = iptv_ops._cmd_report_html(argparse.Namespace(date="2026-11-14", open=True))
    assert result["report_html"].endswith("report.html") and len(opened) == 2


def test_diagnostics_report_strict_prints_before_failing(
    monkeypatch, capsys, tmp_path
) -> None:
    monkeypatch.setattr(
        iptv_ops.iptv_diagnostics,
        "build_report",
        lambda **_kw: {"healthy": False, "stage": "fetch"},
    )
    monkeypatch.setattr(iptv_ops.iptv_diagnostics, "format_text", lambda r: "TEXTO")
    for fmt, marker in (("json", '"healthy"'), ("text", "TEXTO")):
        with pytest.raises(SystemExit) as exc:
            iptv_ops.diagnostics_report(
                output_format=fmt, strict=True, save=tmp_path / "d.json"
            )
        assert exc.value.code == 2
        assert marker in capsys.readouterr().out


def test_release_canary_validates_stages_and_saves(monkeypatch, tmp_path) -> None:
    with pytest.raises(ValueError):
        iptv_ops.release_canary(stages_min=[])
    monkeypatch.setattr(
        iptv_ops.iptv_diagnostics,
        "build_report",
        lambda **_kw: {"healthy": True, "window": {"events": 50}, "slo": []},
    )
    slept: list[float] = []
    result = iptv_ops.release_canary(
        stages_min=[2, 1],
        save=tmp_path / "canary" / "r.json",
        sleeper=slept.append,
        clock=lambda: datetime(2026, 11, 14, tzinfo=timezone.utc),
    )
    assert slept == [60, 60]
    saved = json.loads((tmp_path / "canary" / "r.json").read_text(encoding="utf-8"))
    assert saved["stages"] == result["stages"]


def test_cloud_sync_candidates_include_profiles(monkeypatch, tmp_path) -> None:
    current = tmp_path / "current"
    (current / "profiles").mkdir(parents=True)
    (current / "profiles" / "a.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    (current / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(iptv_ops, "CURRENT_DIR", current)
    monkeypatch.setattr(iptv_ops, "DASHBOARD_DIR", tmp_path / "dash")
    monkeypatch.setattr(iptv_ops, "ROOT", tmp_path)
    names = {path.name for path in iptv_ops._cloud_sync_candidate_files()}
    assert {"a.m3u", "functional.m3u"} <= names


def test_create_dashboard_snapshot_copies_existing_assets(
    monkeypatch, tmp_path
) -> None:
    dash = tmp_path / "dash"
    dash.mkdir()
    (dash / "index.html").write_text("<html>", encoding="utf-8")
    (dash / "latest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(iptv_ops, "DASHBOARD_DIR", dash)
    monkeypatch.setattr(iptv_ops, "DASHBOARD_SNAPSHOTS_DIR", dash / "snapshots")
    result = iptv_ops.create_dashboard_snapshot("antes")
    assert set(result["files"]) == {"index.html", "latest.json"}


@pytest.mark.parametrize("refresh", [False, True])
def test_channel_index_propagates_refresh_and_failure(monkeypatch, refresh):
    import channel_index_build

    requests = []

    def build(argv):
        requests.append(argv)
        return int(refresh)

    monkeypatch.setattr(channel_index_build, "main", build)
    args = argparse.Namespace(refresh_reference=refresh)
    if refresh:
        with pytest.raises(RuntimeError, match="índice de canais"):
            iptv_ops._cmd_channel_index(args)
    else:
        assert iptv_ops._cmd_channel_index(args) == {"ok": True}
    assert requests == [["--refresh-reference"] if refresh else []]


def test_country_summary_accepts_missing_funnel(monkeypatch):
    monkeypatch.setattr("country_playlist.run", lambda args: {"total": 3})
    assert iptv_ops._cmd_country_playlist(argparse.Namespace()) == {"total": 3}


def test_omdb_refresh_without_key_is_skipped(monkeypatch, tmp_path):
    monkeypatch.delenv("OMDB_API_KEY", raising=False)
    monkeypatch.setattr(iptv_ops, "VOD_METADATA_CACHE", tmp_path / "cache.db")
    assert iptv_ops._run_omdb_refresh(argparse.Namespace(limit=2)) == {
        "skipped": "sem OMDB_API_KEY"
    }
