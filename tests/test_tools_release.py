"""Contratos de release e utilitários manuais, sem catálogo ou rede reais."""

import json
import pstats
import random
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from tools import check_android_release_config as android
from tools import check_release_metadata as release
from tools import check_snapshot_budget as budget
from tools import gen_grouping_parity_fixture as parity
from tools import openssf_answers, profile_discover


def test_release_metadata(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.delenv("RELEASE_TAG", raising=False)
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", "v1.0")
    files = {
        "pyproject.toml": 'project.version = "1.0"',
        "apps/hub/package.json": '{"version":"1.0"}',
        "src/streamworks_hub.py": 'APP_VERSION = "1.0"',
        "apps/hub/src/renderer/src/components/HubPanel.tsx": "export const VERSION = '1.0'",
        "apps/android/app/build.gradle.kts": 'versionName = "1.0"\nversionCode = 42',
        "packaging/aur/PKGBUILD": "pkgver=1.0",
        "packaging/aur/.SRCINFO": "\tpkgver = 1.0",
        "LICENSE": "",
        "SECURITY.md": "",
        "CHANGELOG.md": "## [1.0] - 2020-01-01",
    }
    for locale in ("pt-BR", "en-US"):
        files[f"apps/android/fastlane/metadata/android/{locale}/changelogs/42.txt"] = (
            "a" * 500
        )
    for name, body in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body)
    assert release.main() == 0
    assert "v1.0" in capsys.readouterr().out
    monkeypatch.setenv("RELEASE_TAG", "v2")
    assert release.main() == 1
    assert "tag v2" in capsys.readouterr().err
    monkeypatch.delenv("RELEASE_TAG")
    for name, body, error in [
        ("CHANGELOG.md", "", "não tem seção"),
        ("CHANGELOG.md", "## [1.0] - 2020-02-31", "inválida"),
        ("CHANGELOG.md", "## [1.0] - 9999-01-01", "futuro"),
        ("packaging/aur/PKGBUILD", "pkgver=2", "AUR=2"),
        (
            "apps/android/fastlane/metadata/android/en-US/changelogs/42.txt",
            "a" * 501,
            "501 caracteres",
        ),
    ]:
        (tmp_path / name).write_text(body)
        assert release.main() == 1
        assert error in capsys.readouterr().err
        (tmp_path / name).write_text(files[name])
    (tmp_path / "LICENSE").unlink()
    assert release.main() == 1
    assert "LICENSE" in capsys.readouterr().err
    (tmp_path / "src/streamworks_hub.py").write_text("")
    with pytest.raises(ValueError, match="streamworks_hub"):
        release.main()


def test_android_manifest(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(android, "ANDROID", tmp_path)
    monkeypatch.setattr(android, "GENERATED_BUILD_CONFIG", tmp_path / "missing")
    manifest = tmp_path / "src/main/AndroidManifest.xml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("")
    assert android.main(["check"]) == 1
    assert "networkSecurityConfig" in capsys.readouterr().err
    policy = 'android:networkSecurityConfig="@xml/network_security_config"'
    manifest.write_text(policy)
    assert android.main(["check"]) == 1
    assert "backup" in capsys.readouterr().err
    manifest.write_text(policy + ' android:allowBackup="false"')
    assert android.main(["check"]) == 0
    config = tmp_path / "BuildConfig.java"
    config.write_text("class BuildConfig {}")
    args = ["check", str(config)]
    assert android.main(args) == 0
    for url, reason in [
        ("ftp://example.invalid", "esquema"),
        ("http:///path", "sem host"),
        ("https://x@example.invalid", "credencial"),
        ("http://localhost", "dispositivo"),
        ("https://example.invalid?q", "base"),
        ("", "standalone"),
        ("https://example.invalid", "conectado"),
    ]:
        config.write_text(f'STREAMWORKS_CATALOG_URL = "{url}";')
        ok = reason in ("standalone", "conectado")
        assert android.main(args) == (0 if ok else 1)
        output = capsys.readouterr()
        assert reason in (output.out if ok else output.err)


def test_snapshot_utf8_limits(tmp_path, monkeypatch, capsys):
    import control_room_server

    path = tmp_path / "payload.json"
    path.write_text('"á"')
    for warn, block, rc, label in [
        (5, 6, 0, "dentro"),
        (4, 5, 0, "zona de aviso"),
        (3, 4, 1, "acima"),
    ]:
        assert (
            budget.main(
                [
                    "--json",
                    str(path),
                    "--warn-bytes",
                    str(warn),
                    "--block-bytes",
                    str(block),
                ]
            )
            == rc
        )
        out = capsys.readouterr()
        assert label in (out.err if rc else out.out)
    state = {}
    monkeypatch.setattr(
        control_room_server.ChannelStore, "catalog_snapshot_budget", lambda self: state
    )
    assert budget.main([]) == 0
    assert "indisponível" in capsys.readouterr().out
    state.update(available=True, bytes=1, channels=12345, run_id="fake")
    assert budget.main([]) == 0
    assert "run fake · 12.345 canais" in capsys.readouterr().out


def test_openssf(tmp_path, monkeypatch, capsys):
    path = tmp_path / "answers"
    path.write_text(
        json.dumps(
            {
                "name": "demo",
                "repo_url": "https://example.invalid",
                "build_status": "Met",
                "note": "a & b",
            }
        )
    )
    monkeypatch.setattr(openssf_answers, "ANSWERS", path)
    monkeypatch.setattr(sys, "argv", ["answers"])
    openssf_answers.main()
    assert capsys.readouterr().out == "build: Met\n"
    monkeypatch.setattr(sys, "argv", ["answers", "--url"])
    openssf_answers.main()
    query = parse_qs(urlsplit(capsys.readouterr().out.strip()).query)
    assert query == {
        "url": ["https://example.invalid"],
        "section": ["passing"],
        "as": ["edit"],
        "note": ["a & b"],
        "build_status": ["Met"],
    }


def test_profile(tmp_path, monkeypatch, capsys):
    def discover(limit, workers):
        assert (limit, workers) == (4, 2)
        return {"found": 3}

    path = tmp_path / "sample.prof"
    monkeypatch.setattr(profile_discover.iptv_pipeline, "discover_sources", discover)
    monkeypatch.setattr(
        sys,
        "argv",
        ["profile", "--output", str(path), "--max-links", "4", "--workers", "2"],
    )
    profile_discover.main()
    assert "3 URLs descobertas" in capsys.readouterr().out
    assert any(key[2] == "discover" for key in pstats.Stats(str(path)).stats)


def test_parity(tmp_path, monkeypatch, capsys):
    class Catalog:
        def refresh(self):
            self._all_channel_groups = [
                {"variants": [{"title": "Demo HD"}, {"title": "Demo SD"}]}
            ]

    path = tmp_path / "fixture.json"
    monkeypatch.setattr(parity, "ROOT", tmp_path)
    monkeypatch.setattr(parity, "FIXTURE", path)
    monkeypatch.setattr(parity, "random", random.Random())
    monkeypatch.setattr(parity.crs, "ChannelStore", Catalog)
    monkeypatch.setattr(sys, "argv", ["fixture"])
    assert parity.main() == 1
    assert "apenas 2 títulos" in capsys.readouterr().err
    monkeypatch.setattr(parity, "SAMPLE_SIZE", 2)
    assert parity.main() == 0
    raw = path.read_bytes()
    assert {"Demo HD", "Demo SD"} <= {
        case["title"] for case in json.loads(raw)["cases"]
    }
    assert parity.main() == 0
    assert path.read_bytes() == raw


def test_aur_checksums_follow_sources(tmp_path, monkeypatch, capsys):
    import hashlib
    from tools import render_aur_package as aur

    pkg = tmp_path / "PKGBUILD"
    image = tmp_path / "demo.AppImage"
    image.write_bytes(b"image")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "aur",
            "--pkgbuild",
            str(pkg),
            "--appimage",
            str(image),
            "--release-base",
            "https://example.invalid/",
            "--version",
            "2",
        ],
    )
    body = "pkgver=1\n_release_base=old\nsource=(\n  demo::remote\n  demo.asc::signature\n  local\n)\n"
    for text, reason in [
        ("", "source inválido"),
        ("source=(\n)", "source vazio"),
        (body, "fontes ausentes"),
        (body.replace("  local\n", ""), "sha256sums inválido"),
    ]:
        pkg.write_text(text)
        with pytest.raises(SystemExit) as exc:
            aur.main()
        assert exc.value.code == 2 and reason in capsys.readouterr().err
        assert pkg.read_text() == text
    (tmp_path / "local").write_bytes(b"local")
    pkg.write_text(body + "sha256sums=(\n)\n")
    assert aur.main() == 0
    result = pkg.read_text()
    assert result.startswith("pkgver=2\n_release_base='https://example.invalid'\n")
    assert result.split("sha256sums=(")[1].split() == [
        f"'{hashlib.sha256(b'image').hexdigest()}'",
        "'SKIP'",
        f"'{hashlib.sha256(b'local').hexdigest()}'",
        ")",
    ]
