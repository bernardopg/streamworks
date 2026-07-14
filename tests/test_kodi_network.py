"""Regressões para configuração Kodi local e remota."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import iptv_ops  # noqa: E402


def _patch_kodi_paths(monkeypatch, tmp_path: Path) -> Path:
    userdata = tmp_path / "kodi" / "userdata"
    addon_data = userdata / "addon_data" / "pvr.iptvsimple"
    playlist = tmp_path / "playlists" / "current" / "functional.m3u"
    playlist.parent.mkdir(parents=True)
    playlist.write_text("#EXTM3U\n", encoding="utf-8")

    monkeypatch.setattr(iptv_ops, "KODI_USERDATA", userdata)
    monkeypatch.setattr(iptv_ops, "KODI_ADDON_DATA", addon_data)
    monkeypatch.setattr(iptv_ops, "DEFAULT_KODI_LIST", playlist)
    monkeypatch.setattr(iptv_ops, "load_epg_urls", lambda: [])
    return playlist


def _setting(path: Path, setting_id: str) -> str:
    root = ET.parse(path).getroot()
    node = root.find(f"./setting[@id='{setting_id}']")
    assert node is not None
    return node.attrib.get("value", node.text or "")


def test_kodi_addon_local_playlist_uses_file_mode(monkeypatch, tmp_path) -> None:
    playlist = _patch_kodi_paths(monkeypatch, tmp_path)

    configured = iptv_ops.setup_kodi_addon()

    settings = iptv_ops.KODI_ADDON_DATA / "settings.xml"
    assert configured == str(playlist)
    assert _setting(settings, "m3uPathType") == "0"
    assert _setting(settings, "m3uPath") == str(playlist)
    assert _setting(settings, "m3uUrl") == ""


def test_kodi_addon_remote_playlist_uses_url_mode(monkeypatch, tmp_path) -> None:
    _patch_kodi_paths(monkeypatch, tmp_path)
    remote_url = "smb://nas.local/media/iptv/functional.m3u"

    configured = iptv_ops.setup_kodi_addon(playlist_url=remote_url)

    settings = iptv_ops.KODI_ADDON_DATA / "settings.xml"
    sources = (iptv_ops.KODI_USERDATA / "sources.xml").read_text(encoding="utf-8")
    assert configured == remote_url
    assert _setting(settings, "m3uPathType") == "1"
    assert _setting(settings, "m3uPath") == ""
    assert _setting(settings, "m3uUrl") == remote_url
    assert "smb://nas.local/media/iptv/" in sources


def test_kodi_addon_remote_control_room_url(monkeypatch, tmp_path) -> None:
    _patch_kodi_paths(monkeypatch, tmp_path)

    configured = iptv_ops.setup_kodi_addon(
        prefer_remote=True,
        control_room_url="http://192.168.1.10:8472/",
    )

    assert configured == "http://192.168.1.10:8472/playlists/current/functional.m3u"
    settings = iptv_ops.KODI_ADDON_DATA / "settings.xml"
    assert _setting(settings, "m3uPathType") == "1"
    assert _setting(settings, "m3uUrl") == configured


def test_kodi_addon_rejects_unsafe_remote_scheme(monkeypatch, tmp_path) -> None:
    _patch_kodi_paths(monkeypatch, tmp_path)

    with pytest.raises(ValueError):
        iptv_ops.setup_kodi_addon(playlist_url="file:///tmp/functional.m3u")
