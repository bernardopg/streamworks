"""Ramos complementares de ``iptv_ops`` (sem navegador, sem systemd ativo etc.)."""

from __future__ import annotations

import argparse
import builtins
import runpy
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_full_validation_ops import _patch_validation_environment
from test_ops_utilities import FakeRuntime

import iptv_ops


def _result(code, stdout="", stderr=""):
    return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)


def test_module_falls_back_without_rich_argparse_and_inserts_src(monkeypatch):
    real_import = builtins.__import__

    def no_rich_argparse(name, *args, **kwargs):
        if name == "rich_argparse":
            raise ImportError("ausente")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_rich_argparse)
    src = str(iptv_ops.SRC)
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != src])
    namespace = runpy.run_path(iptv_ops.__file__, run_name="iptv_ops_probe")
    assert namespace["_HelpFormatter"] is argparse.HelpFormatter
    assert sys.path[0] == src


def test_module_main_guard(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["iptv_ops.py", "--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(iptv_ops.__file__, run_name="__main__")
    assert exc.value.code == 0
    assert "usage" in capsys.readouterr().out.lower()


def test_which_and_kodi_addon_dirs(monkeypatch):
    monkeypatch.setattr(iptv_ops.shutil, "which", lambda name: f"/opt/{name}")
    assert iptv_ops.which("kodi") == "/opt/kodi"
    dirs = iptv_ops.kodi_addon_dirs("pvr.iptvsimple")
    assert dirs[0] == Path.home() / ".kodi" / "addons" / "pvr.iptvsimple"
    assert all(path.name == "pvr.iptvsimple" for path in dirs)


def test_kodi_playlist_must_exist(tmp_path):
    with pytest.raises(FileNotFoundError, match="Playlist nao encontrada"):
        iptv_ops.resolve_kodi_playlist_reference(tmp_path / "nada.m3u")


def test_launch_kodi_without_binary(monkeypatch, tmp_path):
    monkeypatch.setattr(iptv_ops, "setup_kodi_addon", lambda *_a, **_k: "playlist")
    monkeypatch.setattr(iptv_ops, "KODI_ADDON_DATA", tmp_path)
    runtime = FakeRuntime()
    result = iptv_ops.launch_kodi(runtime=runtime)
    assert result["kodi"] == "not-found"
    assert runtime.calls == []


def test_control_room_and_dashboard_without_browser(monkeypatch, tmp_path):
    runtime = FakeRuntime()
    result = iptv_ops.open_control_room(open_browser=False, runtime=runtime)
    assert result["url"] == "http://127.0.0.1:8472/"
    assert runtime.sleeps == []

    opened: list[str] = []
    monkeypatch.setattr(iptv_ops, "open_url", lambda url, **_kw: opened.append(url))
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {})
    monkeypatch.setattr(iptv_ops, "render_dashboard", lambda _s: tmp_path / "i.html")
    assert iptv_ops.build_dashboard() == tmp_path / "i.html"
    monkeypatch.setattr(
        iptv_ops,
        "compare_dashboard_snapshots",
        lambda left, right: {"compare_path": str(tmp_path / "c.html")},
    )
    iptv_ops._cmd_dashboard_compare(argparse.Namespace(left="", right=""))
    day = tmp_path / "2026-11-14"
    day.mkdir()
    (day / "validation.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(iptv_ops, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(
        iptv_ops, "render_validation_report_html", lambda _d, folder: folder / "r.html"
    )
    report = iptv_ops._cmd_report_html(argparse.Namespace(date="2026-11-14"))
    assert report == {"report_html": str(day / "r.html"), "date": "2026-11-14"}
    assert opened == []


def test_systemd_warns_when_timer_inactive_with_running_daemon(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    runtime = FakeRuntime(
        {"systemctl": "/bin/systemctl"},
        [_result(0), _result(0), _result(3), _result(0)],
    )
    installed = iptv_ops.write_systemd_user_unit(runtime=runtime)
    assert installed["warnings"] == [
        "timer nao ficou ativo apos enable; verifique: "
        "systemctl --user status iptv-refresh.timer"
    ]


def test_cron_install_failure_and_status_without_entry():
    runtime = FakeRuntime({"crontab": "/bin/crontab"}, [_result(0, ""), _result(1)])
    with pytest.raises(RuntimeError, match="falha ao instalar cron"):
        iptv_ops.write_cron_entry(runtime=runtime)

    runtime.results = [_result(0, "MAILTO=x\n0 1 * * * outro-job\n")]
    status = iptv_ops.get_cron_status(runtime=runtime)
    assert status["installed"] is False
    assert status["available"] is True


def test_validate_ops_without_preset_or_socks(monkeypatch):
    seen: dict = {}
    monkeypatch.setattr(iptv_ops, "is_socks_proxy_configured", lambda: False)
    monkeypatch.setattr(
        iptv_ops,
        "validate_playlist",
        lambda path, timeout, workers, limit, every, use_cache: seen.update(
            timeout=timeout, workers=workers
        ),
    )
    args = argparse.Namespace(
        workers=3,
        timeout=7,
        preset=None,
        input=None,
        limit=0,
        progress_every=10,
        no_cache=False,
    )
    iptv_ops._run_validate_ops(args)
    assert seen == {"timeout": 7, "workers": 3}


def test_full_validation_command_maps_arguments(monkeypatch, tmp_path):
    seen: dict = {}
    monkeypatch.setattr(iptv_ops, "run_full_validation", lambda **kw: seen.update(kw))
    iptv_ops._run_full_validation_cmd(
        argparse.Namespace(
            workers=4,
            timeout=9,
            input=str(tmp_path / "in.m3u"),
            progress_every=50,
            limit=0,
            no_cache=True,
            preset="",
            lock_dir="",
            pre_normalize=False,
        )
    )
    assert seen["preset"] is None and seen["lock_dir"] is None
    assert seen["use_cache"] is False and seen["input_file"] == tmp_path / "in.m3u"


def test_hosts_block_collapse_without_dead_hosts(monkeypatch):
    monkeypatch.setattr(
        iptv_ops, "suggest_collapsed_hosts", lambda **_kw: [{"host": "a"}]
    )
    monkeypatch.setattr(
        iptv_ops,
        "suggest_blocked_hosts",
        lambda **_kw: pytest.fail("mortos só com --with-dead"),
    )
    args = argparse.Namespace(
        host=None, collapse=True, runs=3, floor=10, drop_pct=50, apply=False
    )
    assert iptv_ops._cmd_hosts_block(args)["hosts"] == [{"host": "a"}]


def test_release_canary_without_wait_for_zero_minute_stage(monkeypatch):
    monkeypatch.setattr(
        iptv_ops.iptv_diagnostics,
        "build_report",
        lambda **_kw: {"healthy": True, "window": {"events": 50}, "slo": []},
    )
    slept: list[float] = []
    result = iptv_ops.release_canary(
        stages_min=[0],
        sleeper=slept.append,
        clock=lambda: datetime(2026, 11, 14, tzinfo=timezone.utc),
    )
    assert slept == []
    assert len(result["stages"]) == 1


def _stub_stages(monkeypatch, tmp_path, *, archive=None, dashboard=None):
    calls: list[str] = []
    monkeypatch.setattr(
        iptv_ops, "merge_playlists", lambda src: calls.append(f"merge:{src.name}")
    )
    normalized = tmp_path / "normalized.m3u"
    normalized.write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(
        iptv_ops, "normalize_playlist", lambda: {"output": str(normalized)}
    )
    monkeypatch.setattr(
        iptv_ops, "validate_playlist", lambda *a, **k: calls.append("validate")
    )
    monkeypatch.setattr(iptv_ops, "build_profiles", lambda: calls.append("profiles"))
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {})
    monkeypatch.setattr(
        iptv_ops,
        "render_dashboard",
        dashboard or (lambda _s: calls.append("dashboard")),
    )
    monkeypatch.setattr(
        iptv_ops, "archive_outputs", archive or (lambda: calls.append("archive"))
    )
    return calls


def _run(tmp_path, **kwargs):
    source = tmp_path / "input.m3u"
    source.write_text("#EXTM3U\n", encoding="utf-8")
    return iptv_ops.run_full_validation(
        workers=1,
        timeout=1,
        input_file=source,
        progress_every=1,
        lock_dir=tmp_path / "lock",
        **kwargs,
    )


def test_full_validation_without_any_raw_keeps_input(monkeypatch, tmp_path):
    raw, _notes, feedback = _patch_validation_environment(monkeypatch, tmp_path)
    raw.rmdir()
    calls = _stub_stages(monkeypatch, tmp_path)
    result = _run(tmp_path)
    assert result["input"] == str(tmp_path / "input.m3u")
    assert calls[0] == "validate"
    assert any("sem snapshot raw" in message for message, _ in feedback)


def test_full_validation_skips_empty_and_unreadable_raw_dirs(monkeypatch, tmp_path):
    raw, _notes, _feedback = _patch_validation_environment(monkeypatch, tmp_path)
    (raw / "2026-07-21").mkdir()
    (raw / "2026-07-20").mkdir()
    (raw / "2026-07-19").mkdir()
    (raw / "2026-07-19" / "a.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    real_rglob = Path.rglob

    def rglob(self, pattern):
        if self.name == "2026-07-20":
            raise PermissionError("sem acesso")
        return real_rglob(self, pattern)

    monkeypatch.setattr(Path, "rglob", rglob)
    calls = _stub_stages(monkeypatch, tmp_path)
    _run(tmp_path)
    assert calls[0] == "merge:2026-07-19"

    (raw / "2026-07-19" / "a.m3u").unlink()
    calls.clear()
    _run(tmp_path)
    assert calls[0] == "validate"


def test_full_validation_failure_after_dashboard_does_not_republish(
    monkeypatch, tmp_path
):
    _patch_validation_environment(monkeypatch, tmp_path)

    def archive():
        raise OSError("disco cheio")

    calls = _stub_stages(monkeypatch, tmp_path, archive=archive)
    with pytest.raises(OSError, match="disco cheio"):
        _run(tmp_path, pre_normalize=False)
    assert calls.count("dashboard") == 1


def test_full_validation_reports_partial_dashboard_failure(monkeypatch, tmp_path):
    _raw, _notes, feedback = _patch_validation_environment(monkeypatch, tmp_path)

    def dashboard(_stats):
        raise RuntimeError("stats quebrado")

    _stub_stages(monkeypatch, tmp_path, dashboard=dashboard)
    monkeypatch.setattr(
        iptv_ops,
        "validate_playlist",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("x")),
    )
    with pytest.raises(ValueError):
        _run(tmp_path, pre_normalize=False)
    assert any(
        "nao foi possivel atualizar latest.json: stats quebrado" in message
        for message, _ in feedback
    )
