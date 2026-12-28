"""ADD-13: pacote do addon do Kodi reproduzível e conferível."""

from __future__ import annotations

import hashlib
import os
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from tools import build_kodi_addon as builder

NAME = builder.ADDON.name


@pytest.fixture
def addon(tmp_path: Path) -> Path:
    folder = tmp_path / "copia" / NAME
    shutil.copytree(builder.ADDON, folder, ignore=shutil.ignore_patterns("__pycache__"))
    return folder


def test_same_input_gives_the_same_bytes(addon: Path, tmp_path: Path) -> None:
    first = builder.build(builder.ADDON, tmp_path / "a")
    # Data, permissão e bytecode mudam entre máquinas; o pacote não.
    for path in addon.rglob("*.py"):
        os.utime(path, (1, 1))
        path.chmod(0o755)
    cache = addon / "resources/lib/__pycache__"
    cache.mkdir()
    (cache / "app.cpython-311.pyc").write_bytes(b"x")
    second = builder.build(addon, tmp_path / "b")
    assert [p.name for p in first] == [p.name for p in second]
    assert [p.read_bytes() for p in first] == [p.read_bytes() for p in second]


def test_package_layout_index_and_checksums(tmp_path: Path) -> None:
    package, package_sum, index, index_sum = builder.build(builder.ADDON, tmp_path)
    version = ET.parse(builder.ADDON / "addon.xml").getroot().get("version")
    assert package.name == f"{NAME}-{version}.zip"
    with zipfile.ZipFile(package) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert (
            archive.read(f"{NAME}/LICENSE.txt")
            == (builder.ROOT / "LICENSE").read_bytes()
        )
    # O Kodi exige uma pasta só, com o id do addon, na raiz do zip.
    assert {name.split("/")[0] for name in names} == {NAME}
    assert f"{NAME}/addon.xml" in names and names == sorted(names)
    root = ET.parse(index).getroot()
    assert root.tag == "addons"
    assert [(a.get("id"), a.get("version")) for a in root] == [(NAME, version)]
    for path, checksum in ((package, package_sum), (index, index_sum)):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert checksum.read_text(encoding="utf-8") == f"{digest}  {path.name}\n"


def test_addon_metadata_is_coherent() -> None:
    root = ET.parse(builder.ADDON / "addon.xml").getroot()
    assert root.findtext(".//license") == "MIT"
    imports = {item.get("addon"): item for item in root.iter("import")}
    assert imports["xbmc.python"].get("version") == "3.0.1"
    # Distribuição sem o inputstream.adaptive ainda instala o addon.
    assert imports["inputstream.adaptive"].get("optional") == "true"
    for tag in ("icon", "fanart"):
        assert (builder.ADDON / str(root.findtext(f".//assets/{tag}"))).is_file()
    for tag in ("summary", "description", "disclaimer"):
        assert {e.get("lang") for e in root.iter(tag)} == {"en_GB", "pt_BR"}


def test_unexpected_content_stops_the_build(
    addon: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = str(tmp_path / "saida")
    assert builder.main(["--addon", str(addon), "--output", out]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 4

    (addon / "kodi.log").write_text("x", encoding="utf-8")
    assert builder.main(["--addon", str(addon), "--output", out]) == 1
    assert "arquivo inesperado: kodi.log" in capsys.readouterr().err
    (addon / "kodi.log").unlink()

    (addon / "atalho.txt").symlink_to(addon / "LICENSE.txt")
    with pytest.raises(builder.PackageError, match="atalho.txt"):
        builder.addon_files(addon)

    manifest = addon / "addon.xml"
    original = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        original.replace('version="0.', 'version="beta0.', 1), encoding="utf-8"
    )
    with pytest.raises(builder.PackageError, match="versão inválida"):
        builder.identity(addon)
    manifest.write_text(original.replace(NAME, "outro", 1), encoding="utf-8")
    with pytest.raises(builder.PackageError, match="difere da pasta"):
        builder.identity(addon)
