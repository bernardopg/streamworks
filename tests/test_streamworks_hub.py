from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import streamworks_hub  # noqa: E402


def test_repository_exposes_one_root_launcher() -> None:
    assert (ROOT / "streamworks").is_file()
    for legacy in ("iptv", "iptv-app", "iptv-gui", "iptv-launcher", "iptv-web"):
        assert not (ROOT / legacy).exists()


def test_project_root_uses_the_consolidated_apps_layout(monkeypatch) -> None:
    monkeypatch.setenv("STREAMWORKS_ROOT", str(ROOT))
    assert streamworks_hub.project_root() == ROOT


def test_desktop_entry_points_to_the_single_launcher() -> None:
    entry = streamworks_hub.desktop_entry()
    assert "Name=StreamWorks Hub" in entry
    assert "Exec=streamworks desktop" in entry
    assert "TryExec=streamworks" in entry
    assert "Icon=streamworks" in entry
    assert "StartupWMClass=streamworks" in entry
    assert "IPTV Control Room" not in entry


def test_electron_linux_desktop_identity_is_synchronized() -> None:
    package = json.loads((ROOT / "apps" / "hub" / "package.json").read_text())
    assert package["desktopName"] == "streamworks.desktop"
    assert package["build"]["linux"]["syncDesktopName"] is True
    assert (
        package["build"]["linux"]["desktop"]["entry"]["StartupWMClass"] == "streamworks"
    )


def test_linux_install_replaces_stale_entries(monkeypatch, tmp_path) -> None:
    home = tmp_path / "home"
    data = tmp_path / "data"
    apps = data / "applications"
    apps.mkdir(parents=True)
    for stale in streamworks_hub.STALE_DESKTOP_FILES:
        (apps / stale).write_text("stale", encoding="utf-8")

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setattr(streamworks_hub.shutil, "which", lambda _name: None)

    assert streamworks_hub.install_linux_desktop(ROOT) == 0
    assert (apps / "streamworks.desktop").is_file()
    assert (home / ".local" / "bin" / "streamworks").is_symlink()
    assert not any(
        (apps / stale).exists() for stale in streamworks_hub.STALE_DESKTOP_FILES
    )
    assert (data / "icons" / "hicolor" / "48x48" / "apps" / "streamworks.png").is_file()


def test_unknown_top_level_command_delegates_to_operations(monkeypatch) -> None:
    monkeypatch.setenv("STREAMWORKS_ROOT", str(ROOT))
    monkeypatch.setattr("iptv_ops.main", lambda args: 23)
    assert streamworks_hub.main(["stats"]) == 23


def test_public_launcher_exposes_catalog_operations(monkeypatch) -> None:
    monkeypatch.setenv("STREAMWORKS_ROOT", str(ROOT))
    received: list[str] = []

    def fake_operations(args: list[str]) -> int:
        received.extend(args)
        return 0

    monkeypatch.setattr("iptv_ops.main", fake_operations)
    assert streamworks_hub.main(["catalog-cutover-status", "--required-runs", "7"]) == 0
    assert received == ["catalog-cutover-status", "--required-runs", "7"]


def test_project_root_rejects_invalid_explicit_root(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    try:
        streamworks_hub.project_root()
    except RuntimeError as exc:
        assert "STREAMWORKS_ROOT inválido" in str(exc)
    else:
        raise AssertionError("raiz inválida deveria ser recusada")


def test_prepare_hub_installs_and_builds_when_missing(monkeypatch, tmp_path) -> None:
    hub = tmp_path / "apps" / "hub"
    hub.mkdir(parents=True)
    calls = []
    monkeypatch.setattr(
        streamworks_hub,
        "_run",
        lambda command, **kwargs: calls.append((command, kwargs)) or 0,
    )
    assert streamworks_hub._prepare_hub(tmp_path) == 0
    assert calls[0][0] == ("bun", "install", "--frozen-lockfile")
    assert calls[1][0] == ("npm", "run", "build")

    calls.clear()
    (hub / "node_modules").mkdir()
    (hub / "out" / "renderer").mkdir(parents=True)
    (hub / "out" / "renderer" / "index.html").write_text("ok", encoding="utf-8")
    assert streamworks_hub._prepare_hub(tmp_path) == 0
    assert calls == []


def test_prepare_hub_rebuilds_when_sources_are_newer_than_the_bundle(
    monkeypatch, tmp_path
) -> None:
    hub = tmp_path / "apps" / "hub"
    (hub / "node_modules").mkdir(parents=True)
    (hub / "out" / "renderer").mkdir(parents=True)
    built = hub / "out" / "renderer" / "index.html"
    built.write_text("ok", encoding="utf-8")
    os.utime(built, (1_000, 1_000))

    calls = []
    monkeypatch.setattr(
        streamworks_hub,
        "_run",
        lambda command, **kwargs: calls.append(command) or 0,
    )

    (hub / "src").mkdir()
    source = hub / "src" / "HubPanel.tsx"
    source.write_text("export const VERSION = '9.9.9'", encoding="utf-8")
    os.utime(source, (2_000, 2_000))
    assert streamworks_hub._prepare_hub(tmp_path) == 0
    assert calls == [("npm", "run", "build")]

    calls.clear()
    os.utime(built, (3_000, 3_000))
    assert streamworks_hub._prepare_hub(tmp_path) == 0
    assert calls == []

    manifest = hub / "package.json"
    manifest.write_text("{}", encoding="utf-8")
    os.utime(manifest, (4_000, 4_000))
    assert streamworks_hub._prepare_hub(tmp_path) == 0
    assert calls == [("npm", "run", "build")]


def test_prepare_hub_rebuilds_when_lockfile_changes(monkeypatch, tmp_path) -> None:
    hub = tmp_path / "apps" / "hub"
    (hub / "node_modules").mkdir(parents=True)
    (hub / "out" / "renderer").mkdir(parents=True)
    built = hub / "out" / "renderer" / "index.html"
    built.write_text("ok", encoding="utf-8")
    os.utime(built, (1_000, 1_000))
    lock = hub / "bun.lock"
    lock.write_text("{}", encoding="utf-8")
    os.utime(lock, (2_000, 2_000))
    calls = []
    monkeypatch.setattr(
        streamworks_hub,
        "_run",
        lambda command, **kwargs: calls.append(command) or 0,
    )
    assert streamworks_hub._prepare_hub(tmp_path) == 0
    assert calls == [("npm", "run", "build")]


def test_prepare_hub_missing_bun_stops_before_build(
    monkeypatch, tmp_path, capsys
) -> None:
    hub = tmp_path / "apps" / "hub"
    hub.mkdir(parents=True)
    calls = []

    def missing_bun(command, **kwargs):
        calls.append(command)
        raise FileNotFoundError(2, "missing", "bun")

    monkeypatch.setattr(streamworks_hub.subprocess, "call", missing_bun)
    assert streamworks_hub._prepare_hub(tmp_path) == 127
    assert calls == [["bun", "install", "--frozen-lockfile"]]
    assert "Dependência ausente: bun" in capsys.readouterr().err


def test_prepare_and_launch_propagate_failures(monkeypatch, tmp_path) -> None:
    hub = tmp_path / "apps" / "hub"
    hub.mkdir(parents=True)
    monkeypatch.setattr(streamworks_hub, "_run", lambda *_a, **_k: 9)
    assert streamworks_hub._prepare_hub(tmp_path) == 9

    monkeypatch.setattr(streamworks_hub, "_prepare_hub", lambda *_a, **_k: 7)
    assert streamworks_hub.launch_desktop(tmp_path) == 7
    assert streamworks_hub.launch_web(tmp_path, host="0.0.0.0", port=8000) == 7


def test_launch_desktop_dev_and_web_commands(monkeypatch, tmp_path, capsys) -> None:
    hub = tmp_path / "apps" / "hub"
    (hub / "node_modules").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(streamworks_hub, "_prepare_hub", lambda *_a, **_k: 0)
    monkeypatch.setattr(
        streamworks_hub,
        "_run",
        lambda command, **kwargs: calls.append((command, kwargs)) or 0,
    )
    assert streamworks_hub.launch_desktop(tmp_path, dev=True) == 0
    assert calls[-1][0] == ("npm", "run", "dev")
    assert streamworks_hub.launch_web(tmp_path, host="0.0.0.0", port=9000) == 0
    assert "127.0.0.1:9000/app" in capsys.readouterr().out
    assert "control_room_server.py" in calls[-1][0][2]


def test_run_filters_chromium_gpu_noise(monkeypatch, tmp_path, capsys) -> None:
    noisy = (
        "[1:0806/224233.305402:ERROR:media/gpu/vaapi/vaapi_video_decoder.cc:1224]"
        " error decoding stream\n"
        "[1:0806/224215.490770:ERROR:ui/ozone/platform/wayland/gpu/"
        "wayland_surface_factory.cc:252] not compatible with Vulkan\n"
        "Fontconfig warning: We will not regenerate cache because ...\n"
        "[server] http://127.0.0.1:8472/\n"
    )
    script = "import sys; sys.stderr.write(%r)" % noisy
    code = streamworks_hub._run(
        (sys.executable, "-c", script), cwd=tmp_path, filter_gpu_noise=True
    )
    err = capsys.readouterr().err
    assert code == 0
    assert "[server] http://127.0.0.1:8472/" in err
    assert "error decoding stream" not in err
    assert "Vulkan" not in err
    assert "Fontconfig" not in err
    assert "3 linha(s) de ruído" in err

    monkeypatch.setenv("STREAMWORKS_VERBOSE_GPU_LOGS", "1")
    calls: list[tuple] = []
    monkeypatch.setattr(
        streamworks_hub.subprocess, "call", lambda cmd, **kw: calls.append(cmd) or 0
    )
    assert (
        streamworks_hub._run(("npm", "start"), cwd=tmp_path, filter_gpu_noise=True) == 0
    )
    assert calls == [["npm", "start"]]


def test_run_missing_dependency_and_doctor(monkeypatch, tmp_path, capsys) -> None:
    def missing(*_args, **_kwargs):
        raise FileNotFoundError(2, "missing", "npm")

    monkeypatch.setattr(streamworks_hub.subprocess, "call", missing)
    assert streamworks_hub._run(("npm", "ci"), cwd=tmp_path) == 127
    assert "Dependência ausente" in capsys.readouterr().err

    (tmp_path / "apps/hub").mkdir(parents=True)
    (tmp_path / "apps/hub/package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(streamworks_hub.shutil, "which", lambda _name: None)
    assert streamworks_hub.doctor(tmp_path) == 1
    assert "ausente" in capsys.readouterr().out


def test_main_routes_builtin_commands(monkeypatch, capsys) -> None:
    monkeypatch.setenv("STREAMWORKS_ROOT", str(ROOT))
    monkeypatch.setattr(streamworks_hub, "launch_desktop", lambda *_a, **_k: 11)
    monkeypatch.setattr(streamworks_hub, "launch_web", lambda *_a, **_k: 12)
    monkeypatch.setattr(streamworks_hub, "doctor", lambda _root: 13)
    assert streamworks_hub.main([]) == 11
    assert streamworks_hub.main(["desktop", "--rebuild"]) == 11
    assert streamworks_hub.main(["web", "--local", "--port", "9001"]) == 12
    assert streamworks_hub.main(["doctor"]) == 13
    assert streamworks_hub.main(["version"]) == 0
    assert streamworks_hub.APP_VERSION in capsys.readouterr().out
    assert streamworks_hub.main(["--help"]) == 0


def test_project_root_search_and_not_found(monkeypatch) -> None:
    monkeypatch.delenv("STREAMWORKS_ROOT", raising=False)
    assert streamworks_hub.project_root() == ROOT
    monkeypatch.setattr(streamworks_hub, "_is_project_root", lambda _path: False)
    try:
        streamworks_hub.project_root()
    except RuntimeError as exc:
        assert "não encontrado" in str(exc)
    else:
        raise AssertionError("checkout ausente deveria falhar")


def test_launch_desktop_remaining_paths(monkeypatch, tmp_path) -> None:
    prepared = []
    monkeypatch.setattr(
        streamworks_hub,
        "_prepare_hub",
        lambda *_a, **_k: prepared.append(True) or 0,
    )
    monkeypatch.setattr(streamworks_hub, "_run", lambda *_a, **_k: 5)
    assert streamworks_hub.launch_desktop(tmp_path, dev=True) == 5
    assert prepared == [True]
    prepared.clear()
    assert streamworks_hub.launch_desktop(tmp_path) == 5
    assert prepared == [True]
    monkeypatch.setattr(streamworks_hub, "_prepare_hub", lambda *_a, **_k: 7)
    assert streamworks_hub.launch_desktop(tmp_path, dev=True) == 7


def test_linux_install_replaces_launcher_and_refreshes_caches(
    monkeypatch, tmp_path
) -> None:
    home = tmp_path / "home"
    data = tmp_path / "data"
    launcher = home / ".local/bin/streamworks"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("antigo", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setattr(streamworks_hub.shutil, "which", lambda name: f"/bin/{name}")
    calls = []
    monkeypatch.setattr(
        streamworks_hub.subprocess,
        "run",
        lambda command, **kwargs: calls.append((command, kwargs)),
    )
    assert streamworks_hub.install_linux_desktop(ROOT) == 0
    assert launcher.is_symlink()
    assert len(calls) == 2


def test_main_error_non_linux_install_and_cli_alias(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        streamworks_hub,
        "project_root",
        lambda: (_ for _ in ()).throw(RuntimeError("raiz ruim")),
    )
    assert streamworks_hub.main([]) == 2
    assert "raiz ruim" in capsys.readouterr().err

    monkeypatch.setattr(streamworks_hub, "project_root", lambda: ROOT)
    monkeypatch.setattr(streamworks_hub.sys, "platform", "darwin")
    assert streamworks_hub.main(["install"]) == 2
    monkeypatch.setattr(streamworks_hub.sys, "platform", "linux")
    monkeypatch.setattr(streamworks_hub, "install_linux_desktop", lambda _root: 33)
    assert streamworks_hub.main(["install"]) == 33
    monkeypatch.setattr("iptv_ops.main", lambda args: 44 if args == ["stats"] else 0)
    assert streamworks_hub.main(["cli", "stats"]) == 44
