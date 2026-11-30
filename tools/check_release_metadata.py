#!/usr/bin/env python3
"""Fail when release versions or required distribution metadata drift."""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _match(path: str, pattern: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    match = re.search(pattern, text, flags=re.MULTILINE)
    if not match:
        raise ValueError(f"não foi possível ler versão em {path}")
    return match.group(1)


def main() -> int:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((ROOT / "apps/hub/package.json").read_text(encoding="utf-8"))
    versions = {
        "pyproject.toml": str(pyproject["project"]["version"]),
        "apps/hub/package.json": str(package["version"]),
        "src/streamworks_hub.py": _match(
            "src/streamworks_hub.py", r'^APP_VERSION = "([^"]+)"'
        ),
        "HubPanel.tsx": _match(
            "apps/hub/src/renderer/src/components/HubPanel.tsx",
            r"^export const VERSION = '([^']+)'",
        ),
        "Android": _match(
            "apps/android/app/build.gradle.kts", r'versionName = "([^"]+)"'
        ),
        "AUR": _match("packaging/aur/PKGBUILD", r"^pkgver=([^\s]+)"),
        "AUR/.SRCINFO": _match("packaging/aur/.SRCINFO", r"^\tpkgver = (\S+)"),
    }
    expected = versions["pyproject.toml"]
    drift = {name: value for name, value in versions.items() if value != expected}
    if drift:
        for name, value in drift.items():
            print(
                f"versão divergente: {name}={value}, esperado={expected}",
                file=sys.stderr,
            )
        return 1

    # RELEASE_TAG permite conferir uma tag localmente antes do push; no GitHub
    # Actions a tag vem do próprio ref quando o workflow roda num push de tag.
    tag = os.environ.get("RELEASE_TAG", "")
    if not tag and os.environ.get("GITHUB_REF_TYPE") == "tag":
        tag = os.environ.get("GITHUB_REF_NAME", "")
    if tag and tag != f"v{expected}":
        print(f"tag {tag} não corresponde à versão v{expected}", file=sys.stderr)
        return 1

    version_code = _match("apps/android/app/build.gradle.kts", r"versionCode = (\d+)")
    required = (
        "LICENSE",
        "CHANGELOG.md",
        "SECURITY.md",
        "packaging/aur/PKGBUILD",
        "packaging/aur/.SRCINFO",
        f"apps/android/fastlane/metadata/android/pt-BR/changelogs/{version_code}.txt",
        f"apps/android/fastlane/metadata/android/en-US/changelogs/{version_code}.txt",
    )
    missing = [path for path in required if not (ROOT / path).is_file()]
    if missing:
        print("metadados obrigatórios ausentes: " + ", ".join(missing), file=sys.stderr)
        return 1

    for locale in ("pt-BR", "en-US"):
        note_path = (
            ROOT
            / "apps/android/fastlane/metadata/android"
            / locale
            / "changelogs"
            / f"{version_code}.txt"
        )
        note = note_path.read_text(encoding="utf-8").strip()
        if not note or len(note) > 500:
            print(
                f"nota Android inválida: {note_path.relative_to(ROOT)} "
                f"({len(note)} caracteres; esperado 1..500)",
                file=sys.stderr,
            )
            return 1

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    release = re.search(
        rf"^## \[{re.escape(expected)}\] - (\d{{4}}-\d{{2}}-\d{{2}})$",
        changelog,
        flags=re.MULTILINE,
    )
    if not release:
        print(f"CHANGELOG.md não tem seção para [{expected}]", file=sys.stderr)
        return 1
    try:
        release_date = date.fromisoformat(release.group(1))
    except ValueError:
        print(f"data de release inválida: {release.group(1)}", file=sys.stderr)
        return 1
    if release_date > date.today():
        print(f"data de release no futuro: {release_date.isoformat()}", file=sys.stderr)
        return 1

    print(f"metadados de release coerentes: v{expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
