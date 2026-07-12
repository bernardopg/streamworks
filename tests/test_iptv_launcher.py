from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import iptv_launcher  # noqa: E402


def test_launch_catalog_points_to_existing_root_wrappers() -> None:
    root = Path(__file__).resolve().parents[1]
    options = iptv_launcher.launch_options(root)
    keys = {option.key for option in options}

    assert {"gui", "app", "web-lan", "web-local", "web-build", "cli-help"} <= keys
    for option in options:
        assert Path(option.command[0]).exists(), option


def test_desktop_entry_uses_unified_launcher() -> None:
    root = Path(__file__).resolve().parents[1]
    entry = iptv_launcher.desktop_entry(root)

    assert "Type=Application" in entry
    assert f"Exec={root / 'iptv-launcher'}" in entry
    assert "Terminal=false" in entry
    assert "streamworks" in entry.lower()


def test_find_option_reports_valid_modes() -> None:
    options = iptv_launcher.launch_options(Path(__file__).resolve().parents[1])

    assert iptv_launcher.find_option("gui", options).title == "GUI operacional"
    try:
        iptv_launcher.find_option("missing", options)
    except KeyError as exc:
        assert "gui" in str(exc)
    else:
        raise AssertionError("find_option should reject unknown keys")


def test_web_options_propagate_the_requested_port() -> None:
    root = Path(__file__).resolve().parents[1]
    options = {
        option.key: option for option in iptv_launcher.launch_options(root, 9123)
    }

    for key in ("web-lan", "web-local", "web-build"):
        option = options[key]
        assert option.url == "http://127.0.0.1:9123/app/"
        assert option.environment == {"IPTV_WEB_PORT": "9123"}
        assert option.command_text().startswith("IPTV_WEB_PORT=9123 ")


def test_project_root_rejects_invalid_explicit_root(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))

    try:
        iptv_launcher.project_root()
    except RuntimeError as exc:
        assert "STREAMWORKS_ROOT" in str(exc)
    else:
        raise AssertionError("project_root should reject an invalid explicit root")
