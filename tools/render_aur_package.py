#!/usr/bin/env python3
"""Render the AUR PKGBUILD with immutable release checksums."""

from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _shell_single_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pkgbuild", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--appimage", type=Path, required=True)
    parser.add_argument("--release-base", required=True)
    args = parser.parse_args()

    package_dir = args.pkgbuild.resolve().parent
    sources = (
        args.appimage.resolve(),
        package_dir / "streamworks.desktop",
        package_dir / "streamworks.png",
        package_dir / "LICENSE",
    )
    missing = [str(path) for path in sources if not path.is_file()]
    if missing:
        parser.error("fontes ausentes: " + ", ".join(missing))

    text = args.pkgbuild.read_text(encoding="utf-8")
    text = re.sub(r"^pkgver=.*$", f"pkgver={args.version}", text, flags=re.MULTILINE)
    text = re.sub(
        r"^_release_base=.*$",
        f"_release_base={_shell_single_quote(args.release_base.rstrip('/'))}",
        text,
        flags=re.MULTILINE,
    )
    # A posição 2 do array source é a assinatura .asc do AppImage; makepkg a
    # valida via validpgpkeys, então o checksum fica SKIP.
    sums = [_sha256(sources[0]), "SKIP", *(_sha256(path) for path in sources[1:])]
    checksums = "sha256sums=(\n" + "\n".join(f"  '{s}'" for s in sums) + "\n)"
    text, replacements = re.subn(
        r"sha256sums=\(.*?\n\)", checksums, text, flags=re.DOTALL
    )
    if replacements != 1:
        parser.error("bloco sha256sums inválido no PKGBUILD")
    args.pkgbuild.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
