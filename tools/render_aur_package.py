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


def _source_entries(
    text: str, parser: argparse.ArgumentParser
) -> list[tuple[str, bool]]:
    """Return `(name, is_remote)` for each entry of the PKGBUILD source array.

    The checksum list has to line up with `source=()` position by position, so
    the order here is the order in the file. `name` is the local file name for
    a local source and the `dest::url` destination for a remote one.
    """
    block = re.search(r"^source=\((.*?)\n\)", text, flags=re.DOTALL | re.MULTILINE)
    if block is None:
        parser.error("bloco source inválido no PKGBUILD")
    entries: list[tuple[str, bool]] = []
    for line in block.group(1).splitlines():
        entry = line.strip().strip("\"'")
        if not entry:
            continue
        # A URL costuma vir de `${_release_base}`, então não há "://" literal
        # para detectar: o que marca uma fonte remota é o `destino::url`.
        remote = "::" in entry or entry.startswith(("http", "ftp", "git+"))
        name = entry.split("::", 1)[0] if remote else entry
        entries.append((name, remote))
    if not entries:
        parser.error("bloco source vazio no PKGBUILD")
    return entries


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pkgbuild", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--appimage", type=Path, required=True)
    parser.add_argument("--release-base", required=True)
    args = parser.parse_args()

    package_dir = args.pkgbuild.resolve().parent
    text = args.pkgbuild.read_text(encoding="utf-8")
    entries = _source_entries(text, parser)
    sources = [
        args.appimage.resolve() if remote else package_dir / name
        for name, remote in entries
        if not name.endswith(".asc")
    ]
    missing = [str(path) for path in sources if not path.is_file()]
    if missing:
        parser.error("fontes ausentes: " + ", ".join(missing))

    text = re.sub(r"^pkgver=.*$", f"pkgver={args.version}", text, flags=re.MULTILINE)
    text = re.sub(
        r"^_release_base=.*$",
        f"_release_base={_shell_single_quote(args.release_base.rstrip('/'))}",
        text,
        flags=re.MULTILINE,
    )
    # A assinatura .asc é validada por makepkg via validpgpkeys, então fica
    # SKIP; as demais entradas são fixadas pelo checksum do arquivo real.
    sums = [
        "SKIP"
        if name.endswith(".asc")
        else _sha256(args.appimage.resolve() if remote else package_dir / name)
        for name, remote in entries
    ]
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
