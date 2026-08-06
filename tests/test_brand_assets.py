"""Guardas do conjunto de ícones distribuído.

Um ícone em diretório fora do `index.theme` do hicolor não é encontrado pelo
lookup e o lançador cai no ícone genérico — falha silenciosa que só aparece
depois de empacotar. Estes testes fixam a lista de tamanhos em um único lugar
e conferem que todo consumidor a acompanha.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HICOLOR = ROOT / "assets" / "icons" / "hicolor"
PWA_ICONS = ROOT / "apps" / "hub" / "src" / "renderer" / "public" / "icons"

# Tamanhos padrão do hicolor; qualquer diretório fora desta lista é ignorado
# pelo lookup de ícones.
STANDARD_SIZES = {16, 22, 24, 32, 36, 48, 64, 72, 96, 128, 192, 256, 512}


def _declared_sizes() -> list[int]:
    text = (ROOT / "tools" / "icon_sizes.sh").read_text(encoding="utf-8")
    match = re.search(r'^HICOLOR_SIZES="([^"]+)"', text, flags=re.MULTILINE)
    assert match, "HICOLOR_SIZES não encontrado em tools/icon_sizes.sh"
    return [int(value) for value in match.group(1).split()]


def _png_size(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n", f"{path} não é PNG"
    return struct.unpack(">II", header[16:24])


SIZES = _declared_sizes()


def test_declared_sizes_are_standard_hicolor_directories() -> None:
    assert set(SIZES) <= STANDARD_SIZES


@pytest.mark.parametrize("size", SIZES)
def test_hicolor_icon_exists_with_the_declared_dimensions(size: int) -> None:
    icon = HICOLOR / f"{size}x{size}" / "apps" / "streamworks.png"
    assert icon.is_file(), f"faltando {icon}; rode tools/generate_brand_assets.sh"
    assert _png_size(icon) == (size, size)


def test_hicolor_has_no_directory_outside_the_declared_set() -> None:
    present = {path.name for path in HICOLOR.iterdir() if path.is_dir()}
    assert present == {f"{size}x{size}" for size in SIZES}


@pytest.mark.parametrize("scale", [2, 3])
def test_tray_icon_has_hidpi_variants(scale: int) -> None:
    # Electron resolve `name@2x.png`/`name@3x.png` ao lado do arquivo base.
    icon = PWA_ICONS / f"streamworks-tray-32@{scale}x.png"
    assert icon.is_file()
    assert _png_size(icon) == (32 * scale, 32 * scale)


def test_electron_builder_uses_the_icon_directory() -> None:
    package = json.loads(
        (ROOT / "apps" / "hub" / "package.json").read_text(encoding="utf-8")
    )
    # Um PNG único faz o electron-builder criar um diretório com as dimensões
    # daquele arquivo; o diretório com `NxN.png` publica todos os tamanhos.
    assert package["build"]["icon"] == "build/icons"
    assert "prepare_electron_icons.sh" in package["scripts"]["package:linux:native"]


def _desktop_field(text: str, key: str) -> str:
    match = re.search(rf"^{key}=(.+)$", text, flags=re.MULTILINE)
    assert match, f"{key} ausente no .desktop"
    return match.group(1).strip()


def test_every_packaging_path_shows_the_same_comment() -> None:
    """O tooltip do lançador é o mesmo no AUR, nos pacotes e no XDG install.

    O electron-builder sobrescreve `Comment` com `linux.description` depois de
    aplicar `desktop.entry` (LinuxTargetHelper), então essa description é a
    única forma de definir o campo nos pacotes nativos — e precisa acompanhar
    os dois `.desktop` escritos fora dele.
    """
    import sys

    sys.path.insert(0, str(ROOT / "src"))
    import streamworks_hub

    package = json.loads(
        (ROOT / "apps" / "hub" / "package.json").read_text(encoding="utf-8")
    )
    aur = (ROOT / "packaging" / "aur" / "streamworks.desktop").read_text(
        encoding="utf-8"
    )
    comment = package["build"]["linux"]["description"]

    assert _desktop_field(aur, "Comment") == comment
    assert _desktop_field(streamworks_hub.desktop_entry(), "Comment") == comment
    # `desktop.entry.Comment` seria descartado pelo electron-builder; deixá-lo
    # no manifesto só cria a impressão de que o campo é configurável ali.
    assert "Comment" not in package["build"]["linux"]["desktop"]["entry"]


def test_local_index_theme_declares_every_installed_directory(tmp_path: Path) -> None:
    """Um diretório não declarado é ignorado pelo lookup do hicolor.

    Instaladores alheios deixam em `~/.local/share/icons/hicolor` um
    `index.theme` com um único tamanho; sem reescrevê-lo, os demais tamanhos
    copiados pelo `streamworks install` nunca são escolhidos.
    """
    import sys

    sys.path.insert(0, str(ROOT / "src"))
    import streamworks_hub

    for name in ("22x22", "256x256", "scalable"):
        (tmp_path / name / "apps").mkdir(parents=True)
    (tmp_path / "index.theme").write_text(
        "Directories=256x256/apps\n", encoding="utf-8"
    )

    streamworks_hub._write_hicolor_index(tmp_path)
    text = (tmp_path / "index.theme").read_text(encoding="utf-8")

    assert _desktop_field(text, "Directories") == (
        "22x22/apps,256x256/apps,scalable/apps"
    )
    assert "[22x22/apps]\nSize=22" in text
    assert "[scalable/apps]\nSize=128\nContext=Applications\nType=Scalable" in text


def test_aur_package_installs_every_declared_size() -> None:
    pkgbuild = (ROOT / "packaging" / "aur" / "PKGBUILD").read_text(encoding="utf-8")
    match = re.search(r"^_icon_sizes=\(([^)]*)\)", pkgbuild, flags=re.MULTILINE)
    assert match, "_icon_sizes não encontrado no PKGBUILD"
    assert [int(value) for value in match.group(1).split()] == SIZES
    for size in SIZES:
        assert f"'streamworks-{size}.png'" in pkgbuild
