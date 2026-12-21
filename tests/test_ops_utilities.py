"""Cobertura dos utilitários operacionais sem iniciar aplicações externas."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import iptv_ops


class FakeRuntime:
    def __init__(self, binaries=None, results=None):
        self.binaries = binaries or {}
        self.results = list(results or [])
        self.calls = []
        self.browser_urls = []
        self.sleeps = []

    def find_binary(self, binary):
        return self.binaries.get(binary)

    def popen(self, argv, **kwargs):
        self.calls.append(("popen", argv, kwargs))
        return SimpleNamespace(pid=4321)

    def run(self, argv, **kwargs):
        self.calls.append(("run", argv, kwargs))
        if self.results:
            return self.results.pop(0)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def open_browser(self, url):
        self.browser_urls.append(url)
        return True

    def sleep(self, seconds):
        self.sleeps.append(seconds)

    def connect_sqlite(self, path):
        return sqlite3.connect(path)


def test_text_command_and_automation_contracts() -> None:
    assert iptv_ops.as_text(True) == "true"
    assert iptv_ops.as_text(False) == "false"
    assert iptv_ops.as_text(None) == ""
    assert iptv_ops.as_text(12) == "12"
    assert iptv_ops.pipeline_cmd("stats")[-1] == "stats"
    assert iptv_ops.normalize_automation_command(" daily ") == "daily"
    assert "iptv_ops.py" in iptv_ops.automation_exec_start("update")
    assert "cron.log" in iptv_ops.automation_cron_line("0 2 * * *", "daily")
    with pytest.raises(ValueError, match="não suportado"):
        iptv_ops.normalize_automation_command("shell arbitrário")
    with pytest.raises(ValueError, match="cron vazio"):
        iptv_ops.automation_cron_line(" ", "daily")


def test_open_url_uses_native_then_browser(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(iptv_ops, "which", lambda _name: "/usr/bin/xdg-open")
    monkeypatch.setattr(
        iptv_ops.subprocess,
        "Popen",
        lambda args, **kwargs: calls.append((args, kwargs)),
    )
    iptv_ops.open_url("https://example.test")
    assert calls[0][0] == ["/usr/bin/xdg-open", "https://example.test"]

    monkeypatch.setattr(iptv_ops, "which", lambda _name: None)
    monkeypatch.setattr(
        iptv_ops.webbrowser, "open", lambda url: calls.append((url, {})) or True
    )
    iptv_ops.open_url("https://fallback.test")
    assert calls[-1][0] == "https://fallback.test"


@pytest.mark.parametrize(
    ("player", "expected"),
    [("mpv", "--fs"), ("vlc", "--meta-title=Canal"), ("ffplay", "-window_title")],
)
def test_launch_player_builds_safe_argument_vector(
    monkeypatch, player, expected
) -> None:
    calls = []
    monkeypatch.setattr(iptv_ops, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        iptv_ops.subprocess,
        "Popen",
        lambda args, **kwargs: calls.append((args, kwargs)),
    )
    iptv_ops.launch_player(" https://stream.test/live ", player, " ")
    assert expected in calls[0][0]
    assert calls[0][0][-1] == "https://stream.test/live"


def test_launch_player_rejects_invalid_inputs(monkeypatch) -> None:
    with pytest.raises(ValueError, match="URL obrigatoria"):
        iptv_ops.launch_player(" ")
    with pytest.raises(ValueError, match="desconhecido"):
        iptv_ops.launch_player("https://x.test", "unknown")
    monkeypatch.setattr(iptv_ops, "which", lambda _name: None)
    with pytest.raises(FileNotFoundError, match="nao encontrado"):
        iptv_ops.launch_player("https://x.test", "mpv")


def test_kodi_addon_detection_and_database_enable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(iptv_ops, "KODI_USERDATA", tmp_path)
    iptv_ops.enable_kodi_addon_db("plugin.test")  # banco ausente é no-op

    database = tmp_path / "Database/Addons33.db"
    database.parent.mkdir()
    with contextlib.closing(sqlite3.connect(database)) as conn, conn:
        conn.execute(
            "CREATE TABLE installed (addonID TEXT PRIMARY KEY, enabled INTEGER, "
            "installDate TEXT, lastUpdated TEXT, lastUsed TEXT, origin TEXT, "
            "disabledReason INTEGER)"
        )
    iptv_ops.enable_kodi_addon_db("plugin.test")
    with contextlib.closing(sqlite3.connect(database)) as conn:
        assert conn.execute(
            "SELECT enabled, disabledReason FROM installed WHERE addonID='plugin.test'"
        ).fetchone() == (1, 0)

    addon = tmp_path / "addon"
    addon.mkdir()
    monkeypatch.setattr(iptv_ops, "KODI_IPTV_SIMPLE_ADDON_DIRS", (addon,))
    assert iptv_ops.kodi_iptv_simple_installed() is True
    monkeypatch.setattr(iptv_ops, "kodi_addon_dirs", lambda _addon_id: [addon])
    assert iptv_ops.kodi_addon_installed("plugin.test") is True


def test_status_helpers_without_system_tools(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(iptv_ops, "which", lambda _name: None)
    systemd = iptv_ops.get_systemd_user_status()
    assert systemd["installed"] is False
    cron = iptv_ops.get_cron_status()
    assert cron == {
        "installed": False,
        "available": False,
        "schedule": "",
        "command": "",
        "line": "",
    }
    assert iptv_ops._extract_command_from_execstart("sem comando") == "daily"
    assert (
        iptv_ops._extract_command_from_execstart("iptv_ops.py validate") == "validate"
    )
    assert iptv_ops._dashboard_snapshot_slug(" Minha Captura! ") == "minha-captura"


def test_runtime_injection_for_player_browser_and_control_room() -> None:
    runtime = FakeRuntime({"mpv": "/bin/mpv", "xdg-open": "/bin/open"})
    iptv_ops.launch_player("https://stream.test/live", runtime=runtime)
    iptv_ops.open_url("https://example.test", runtime=runtime)
    result = iptv_ops.open_control_room(runtime=runtime)
    assert result == {"pid": 4321, "url": "http://127.0.0.1:8472/"}
    assert runtime.sleeps == [0.4]
    assert [call[0] for call in runtime.calls] == ["popen", "popen", "popen", "popen"]


def test_systemd_dry_run_missing_binary_and_removal(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    runtime = FakeRuntime()
    preview = iptv_ops.write_systemd_user_unit(
        dry_run=True, calendar=" ", command="validate", runtime=runtime
    )
    assert preview["calendar"] == "*-*-* 05,17:00:00"
    assert "validate" in preview["service"]
    installed = iptv_ops.write_systemd_user_unit(runtime=runtime)
    assert installed["warnings"] == ["systemctl nao encontrado; timer nao foi ativado"]
    assert Path(installed["service_path"]).exists()
    removed = iptv_ops.remove_systemd_user_unit(runtime=runtime)
    assert removed["status"] == "removed"
    assert not Path(removed["service_path"]).exists()


def test_systemd_reports_enable_and_daemon_failures(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("USER", "tester")

    def result(code, stdout="", stderr=""):
        return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

    runtime = FakeRuntime(
        {"systemctl": "/bin/systemctl"},
        [result(0), result(1, stderr="sem sessão"), result(3), result(4)],
    )
    installed = iptv_ops.write_systemd_user_unit(runtime=runtime)
    warnings = installed["warnings"]
    assert any("enable falhou" in warning for warning in warnings)
    assert any("enable-linger tester" in warning for warning in warnings)

    runtime.results = [result(0), result(0), result(0)]
    installed = iptv_ops.write_systemd_user_unit(runtime=runtime)
    assert "warnings" not in installed
    iptv_ops.remove_systemd_user_unit(runtime=runtime)
    assert any("disable" in call[1] for call in runtime.calls if call[0] == "run")


def test_cron_preview_existing_install_remove_and_failures(tmp_path: Path) -> None:
    def result(code, stdout="", stderr=""):
        return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

    missing = FakeRuntime()
    with pytest.raises(FileNotFoundError, match="crontab"):
        iptv_ops.write_cron_entry(runtime=missing)
    with pytest.raises(FileNotFoundError, match="crontab"):
        iptv_ops.remove_cron_entry(runtime=missing)

    old_line = iptv_ops.automation_cron_line("0 1 * * *", "daily")
    runtime = FakeRuntime({"crontab": "/bin/crontab"}, [result(0, old_line + "\n")])
    preview = iptv_ops.write_cron_entry(dry_run=True, runtime=runtime)
    assert preview["status"] == "preview" and preview["had_existing"] == "true"

    runtime.results = [result(0, old_line + "\n")]
    assert iptv_ops.write_cron_entry(runtime=runtime)["status"] == "exists"

    runtime.results = [result(0, old_line + "\n"), result(0)]
    installed = iptv_ops.write_cron_entry(
        command="validate", replace_existing=True, runtime=runtime
    )
    assert installed["status"] == "installed"

    runtime.results = [result(0, "MAILTO=x\n"), result(2, stderr="negado")]
    with pytest.raises(RuntimeError, match="negado"):
        iptv_ops.remove_cron_entry(runtime=runtime)

    runtime.results = [result(1), result(0)]
    assert iptv_ops.remove_cron_entry(runtime=runtime) == {"status": "removed"}


def test_kodi_build_install_and_backup(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    source = tmp_path / "build/plugin.test"
    source.mkdir(parents=True)
    (source / "addon.xml").write_text("<addon />", encoding="utf-8")
    (source / "plugin.test.so.1").write_bytes(b"binary")
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setattr(iptv_ops, "KODI_ADDON_BACKUPS", tmp_path / "backups")
    runtime = FakeRuntime()

    first = iptv_ops.install_kodi_addon_from_build(
        "plugin.test", source, runtime=runtime
    )
    assert Path(first["installed"]).exists()
    assert first["backup"] == ""

    (source / "new.txt").write_text("nova versão", encoding="utf-8")
    second = iptv_ops.install_kodi_addon_from_build(
        "plugin.test", source, runtime=runtime
    )
    assert Path(second["backup"]).exists()
    assert Path(second["installed"], "new.txt").exists()


def test_kodi_build_validation_and_inputstream_batch(
    monkeypatch, tmp_path: Path
) -> None:
    runtime = FakeRuntime({"kodi": "/bin/kodi"})
    missing = tmp_path / "missing"
    missing.mkdir()
    with pytest.raises(FileNotFoundError, match="addon.xml"):
        iptv_ops.install_kodi_addon_from_build("plugin.test", missing)
    (missing / "addon.xml").write_text("<addon />", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="biblioteca"):
        iptv_ops.install_kodi_addon_from_build("plugin.test", missing)

    installed = []
    monkeypatch.setattr(
        iptv_ops,
        "install_kodi_addon_from_build",
        lambda addon, source, **kwargs: (
            installed.append((addon, source, kwargs)) or {"addon": addon}
        ),
    )
    monkeypatch.setattr(
        iptv_ops, "kodi_status", lambda **_kwargs: {"kodi_binary": "/bin/kodi"}
    )
    result = iptv_ops.install_kodi_inputstreams(tmp_path, runtime=runtime)
    assert len(installed) == len(iptv_ops.KODI_REQUIRED_INPUTSTREAMS)
    assert all(item[2]["runtime"] is runtime for item in installed)
    assert result["status"]["kodi_binary"] == "/bin/kodi"


def test_kodi_status_and_launch_use_runtime(monkeypatch, tmp_path: Path) -> None:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(iptv_ops, "DEFAULT_KODI_LIST", playlist)
    monkeypatch.setattr(iptv_ops, "KODI_ADDON_DATA", tmp_path / "addon-data")
    monkeypatch.setattr(iptv_ops, "KODI_IPTV_SIMPLE_ADDON_DIRS", (tmp_path,))
    monkeypatch.setattr(iptv_ops, "kodi_addon_installed", lambda _addon: False)
    monkeypatch.setattr(iptv_ops, "setup_kodi_addon", lambda *_a, **_k: "playlist")
    runtime = FakeRuntime({"kodi": "/bin/kodi"})
    status = iptv_ops.kodi_status(runtime=runtime)
    assert status["kodi_binary"] == "/bin/kodi"
    assert status["missing_inputstreams"] == list(iptv_ops.KODI_REQUIRED_INPUTSTREAMS)
    launched = iptv_ops.launch_kodi(runtime=runtime)
    assert launched["kodi"] == "started"
    assert any(call[1] == ["/bin/kodi"] for call in runtime.calls)


def test_systemd_and_cron_status_with_installed_entries(
    monkeypatch, tmp_path: Path
) -> None:
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    units = config / "systemd/user"
    units.mkdir(parents=True)
    (units / "iptv-refresh.service").write_text(
        "ExecStart=/usr/bin/python iptv_ops.py validate\n", encoding="utf-8"
    )
    (units / "iptv-refresh.timer").write_text(
        "OnCalendar=Mon *-*-* 04:00:00\n", encoding="utf-8"
    )

    def result(code, stdout="", stderr=""):
        return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

    runtime = FakeRuntime(
        {"systemctl": "/bin/systemctl", "crontab": "/bin/crontab"},
        [result(0), result(1)],
    )
    status = iptv_ops.get_systemd_user_status(runtime=runtime)
    assert status["installed"] is True
    assert status["enabled"] is True and status["active"] is False
    assert status["command"] == "validate"
    assert status["calendar"] == "Mon *-*-* 04:00:00"

    cron_line = iptv_ops.automation_cron_line("5 4 * * *", "update")
    runtime.results = [result(0, "MAILTO=x\n" + cron_line + "\n")]
    cron = iptv_ops.get_cron_status(runtime=runtime)
    assert cron["installed"] is True
    assert cron["schedule"] == "5 4 * * *"
    assert cron["command"] == "update"


def test_print_json_so_colore_em_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json
    import sys

    import rich
    from rich.console import Console

    # O terminal do runner pode ser dumb, e o Rich reutiliza a primeira
    # configuração do processo. Simule um terminal com suporte a ANSI.
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "3")
    monkeypatch.setattr(rich, "get_console", Console)
    iptv_ops.print_json({"a": 1})
    assert json.loads(capsys.readouterr().out) == {"a": 1}

    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    iptv_ops.print_json({"a": 1})
    assert "\x1b[" in capsys.readouterr().out
