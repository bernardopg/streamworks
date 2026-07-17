from __future__ import annotations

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
