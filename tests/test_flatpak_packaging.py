"""HUB-05: permissões e coerência do Flatpak do Hub."""

from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FLATPAK = ROOT / "packaging" / "flatpak"
APP_ID = "br.com.bebitterbebetter.streamworks"


def _manifest() -> dict[str, Any]:
    data = yaml.safe_load((FLATPAK / f"{APP_ID}.yml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_sandbox_grants_only_the_documented_permissions() -> None:
    """Permissão nova exige mudar este teste e a tabela do documento."""
    permissions = _manifest()["finish-args"]
    assert sorted(permissions) == [
        "--device=dri",
        "--share=ipc",
        "--share=network",
        "--socket=fallback-x11",
        "--socket=pulseaudio",
        "--socket=wayland",
    ]
    doc = (ROOT / "docs/platforms/flatpak.md").read_text(encoding="utf-8")
    for permission in permissions:
        assert f"| `{permission}` |" in doc, permission


def test_chromium_sandbox_stays_on() -> None:
    manifest = _manifest()
    wrapper = (FLATPAK / "streamworks-hub.sh").read_text(encoding="utf-8")
    assert manifest["base"] == "org.electronjs.Electron2.BaseApp"
    assert manifest["base-version"] == manifest["runtime-version"]
    assert "exec zypak-wrapper /app/streamworks-hub/streamworks-hub" in wrapper
    for path in (*FLATPAK.iterdir(), ROOT / ".github/workflows/flatpak.yml"):
        assert "--no-sandbox" not in path.read_text(encoding="utf-8"), path.name


def test_every_file_uses_the_same_app_id() -> None:
    assert _manifest()["id"] == APP_ID
    desktop = configparser.ConfigParser(interpolation=None)
    desktop.read(FLATPAK / f"{APP_ID}.desktop", encoding="utf-8")
    entry = desktop["Desktop Entry"]
    package = json.loads((ROOT / "apps/hub/package.json").read_text(encoding="utf-8"))
    assert entry["Icon"] == APP_ID
    assert entry["Exec"] == "streamworks-hub %u"
    assert entry["MimeType"] == "x-scheme-handler/streamworks;"
    assert entry["Comment"] == package["build"]["linux"]["description"]
    metainfo = ET.parse(FLATPAK / f"{APP_ID}.metainfo.xml").getroot()
    assert metainfo.findtext("id") == APP_ID
    assert metainfo.findtext("launchable") == f"{APP_ID}.desktop"
    assert metainfo.findtext("project_license") == package["license"]


@pytest.mark.parametrize("dated", [True, False])
def test_build_stamps_the_released_version(tmp_path: Path, dated: bool) -> None:
    """A versão da loja vem do package.json; sem data no CHANGELOG, não constrói."""
    root = tmp_path / "repo"
    for source in (
        "tools/build_flatpak.sh",
        *(f"packaging/flatpak/{p.name}" for p in FLATPAK.iterdir()),
    ):
        (root / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / source, root / source)
    hub = root / "apps/hub/dist/linux-unpacked/streamworks-hub"
    hub.parent.mkdir(parents=True)
    hub.touch(mode=0o755)
    (root / "apps/hub/package.json").write_text('{\n  "version": "9.8.7",\n}\n')
    (root / "CHANGELOG.md").write_text("## [9.8.7] - 2031-02-03\n" if dated else "")
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in (
        "appstreamcli",
        "desktop-file-validate",
        "flatpak",
        "flatpak-builder",
    ):
        (commands / name).write_text(f'#!/bin/sh\necho "{name} $*"\n')
        (commands / name).chmod(0o755)
    run = subprocess.run(
        ["sh", root / "tools/build_flatpak.sh"],
        env={**os.environ, "PATH": f"{commands}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
    )
    if not dated:
        assert run.returncode == 1
        assert "sem data no CHANGELOG.md" in run.stderr
        assert "flatpak-builder" not in run.stdout
        return
    assert run.returncode == 0, run.stderr
    built = ET.parse(root / f"build/flatpak/{APP_ID}.metainfo.xml").getroot()
    release = built.find("releases/release")
    assert release is not None
    assert release.attrib == {"version": "9.8.7", "date": "2031-02-03"}
    assert run.stdout.splitlines()[-1].endswith("StreamWorks-Hub-9.8.7-x86_64.flatpak")
