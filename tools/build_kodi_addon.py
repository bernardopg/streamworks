#!/usr/bin/env python3
"""Empacota o addon do Kodi: zip, ``addons.xml`` e somas SHA-256.

A mesma entrada gera os mesmos bytes em qualquer máquina: ordem, data e modo
dos arquivos são fixos, e o zip não comprime (a saída do deflate muda com a
versão da zlib, e o pacote tem só uns 150 KB).

Uso:
    python tools/build_kodi_addon.py [--output dist/kodi]
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "integrations/kodi/plugin.video.streamworks"
#: O que um addon destes leva. Arquivo de outro tipo na pasta é engano (log,
#: cópia de editor) e para o empacotamento em vez de ir parar na release.
SUFFIXES = frozenset({".jpg", ".png", ".po", ".py", ".txt", ".xml"})
_EPOCH = (1980, 1, 1, 0, 0, 0)
_XML_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


class PackageError(ValueError):
    """Pasta do addon que não pode ser publicada."""


def addon_files(folder: Path) -> list[Path]:
    """Arquivos do pacote, em ordem estável, sem o bytecode do Python."""
    files = [
        path
        for path in folder.rglob("*")
        if not path.is_dir() and "__pycache__" not in path.parts
    ]
    for path in files:
        if path.is_symlink() or path.suffix not in SUFFIXES:
            raise PackageError(f"arquivo inesperado: {path.relative_to(folder)}")
    return sorted(files, key=lambda path: path.relative_to(folder).as_posix())


def identity(folder: Path) -> tuple[str, str]:
    """``(id, versão)`` do ``addon.xml``, conferidos com o nome da pasta."""
    root = ET.parse(folder / "addon.xml").getroot()  # noqa: S314 - arquivo do repositório
    name, version = root.get("id", ""), root.get("version", "")
    if name != folder.name:
        raise PackageError(f"id {name!r} difere da pasta {folder.name!r}")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise PackageError(f"versão inválida: {version!r}")
    return name, version


def write_zip(folder: Path, target: Path) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        for path in addon_files(folder):
            name = f"{folder.name}/{path.relative_to(folder).as_posix()}"
            info = zipfile.ZipInfo(name, _EPOCH)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())


def write_checksum(path: Path) -> Path:
    """Soma no formato do ``sha256sum``, que o Kodi também lê."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    target = path.with_name(path.name + ".sha256")
    target.write_text(f"{digest}  {path.name}\n", encoding="utf-8", newline="\n")
    return target


def build(folder: Path, output: Path) -> list[Path]:
    """Gera os quatro arquivos e devolve os caminhos."""
    name, version = identity(folder)
    output.mkdir(parents=True, exist_ok=True)
    package = output / f"{name}-{version}.zip"
    write_zip(folder, package)
    manifest = (folder / "addon.xml").read_text(encoding="utf-8")
    body = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", manifest).strip()
    index = output / "addons.xml"
    index.write_text(
        f"{_XML_HEADER}<addons>\n{body}\n</addons>\n", encoding="utf-8", newline="\n"
    )
    return [package, write_checksum(package), index, write_checksum(index)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Empacota o addon do Kodi.")
    parser.add_argument("--addon", type=Path, default=ADDON)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/kodi")
    args = parser.parse_args(argv)
    try:
        paths = build(args.addon.resolve(), args.output)
    except (OSError, ET.ParseError, PackageError) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1
    for path in paths:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
