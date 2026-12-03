"""Ramos de borda do launcher do Hub, das configurações de runtime e das listas."""

from __future__ import annotations

import os
import runpy
import sys

import pytest

import config_entities as ce
import runtime_settings as rs
import streamworks_hub


def test_run_without_gpu_noise_prints_no_summary(tmp_path, capsys):
    script = "import sys; sys.stderr.write('[server] pronto\\n')"
    code = streamworks_hub._run(
        (sys.executable, "-c", script), cwd=tmp_path, filter_gpu_noise=True
    )
    err = capsys.readouterr().err
    assert code == 0
    assert "[server] pronto" in err
    assert "ruído" not in err


def test_hub_build_stale_checks_every_input_file(tmp_path, monkeypatch):
    hub = tmp_path / "hub"
    built = hub / "out" / "renderer" / "index.html"
    built.parent.mkdir(parents=True)
    built.write_text("<html>")
    old = hub / "package.json"
    old.write_text("{}")
    newer = hub / "vite.config.ts"
    newer.write_text("export default {}")
    os.utime(old, (1, 1))
    os.utime(built, (100, 100))
    os.utime(newer, (200, 200))
    monkeypatch.setattr(
        streamworks_hub, "HUB_BUILD_INPUTS", ("package.json", "vite.config.ts")
    )
    # O primeiro arquivo é antigo e não decide; o segundo, mais novo, decide.
    assert streamworks_hub._hub_build_is_stale(hub) is True
    os.utime(newer, (50, 50))
    assert streamworks_hub._hub_build_is_stale(hub) is False


def test_hicolor_index_ignores_non_square_size_dirs(tmp_path):
    for name in ("48x48", "64x32", "scalable"):
        (tmp_path / name / "apps").mkdir(parents=True)
    streamworks_hub._write_hicolor_index(tmp_path)
    index = (tmp_path / "index.theme").read_text()
    assert "48x48" in index
    assert "scalable" in index
    assert "64x32" not in index


@pytest.mark.parametrize(
    ("module", "argv", "expected"),
    [
        ("streamworks_hub", ["streamworks", "--help"], 0),
        ("runtime_settings", ["runtime_settings.py"], 2),
    ],
)
def test_modules_run_as_scripts(monkeypatch, capsys, module, argv, expected):
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.delitem(sys.modules, module, raising=False)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module(module, run_name="__main__")
    assert exc.value.code == expected
    assert capsys.readouterr()


def test_runtime_settings_bool_false_words_and_export(tmp_path, capsys):
    clean, errors = rs.validate({"IPTV_LOGO_SCAN": "off"})
    assert errors == {}
    assert clean == {"IPTV_LOGO_SCAN": "0"}
    rs.save(tmp_path, {"IPTV_LOGO_SCAN": "no"})
    assert rs.main(["--export", str(tmp_path)]) == 0
    assert "export IPTV_LOGO_SCAN=0\n" in capsys.readouterr().out


def test_source_with_invalid_name_is_not_an_item():
    assert ce._parse_source("nome inválido!|https://a.example/x.m3u", 1) is None
    assert ce._parse_source("# nome inválido!|https://a.example/x.m3u", 1) is None


def test_quarantine_keeps_reason_that_already_has_date():
    line = ce._format_source(
        {"name": "a", "url": "https://a.example/x.m3u", "notes": ""},
        "quarantine",
        "fora do ar 2026-11-30",
    )
    assert (
        line
        == "# a|https://a.example/x.m3u|ungrouped|(quarentena: fora do ar 2026-11-30)"
    )


def test_filter_parser_skips_blank_lines():
    assert ce._parse_filter("   ", 1) is None


def test_add_replaces_trailing_blank_line_and_creates_file(tmp_path):
    config = tmp_path / "config"
    ce.apply("filters", config, {"action": "add", "fields": {"pattern": "(?i)adulto"}})
    path = ce._path(config, "filters")
    assert path.read_text() == "(?i)adulto\n"
    assert not path.with_suffix(path.suffix + ".bak").exists()
    path.write_text("(?i)adulto\n\n")
    ce.apply("filters", config, {"action": "add", "fields": {"pattern": "(?i)xxx"}})
    assert path.read_text() == "(?i)adulto\n(?i)xxx\n"


def test_update_of_quarantined_source_keeps_quarantine_reason(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "sources.txt").write_text(
        "# lista|https://a.example/x.m3u|br|nota (quarentena: morta 2026-11-30)\n"
    )
    result = ce.apply(
        "sources",
        config,
        {"action": "update", "id": "lista", "fields": {"group": "pt"}},
    )
    assert result["item"]["state"] == "quarantine"
    assert (config / "sources.txt").read_text() == (
        "# lista|https://a.example/x.m3u|pt|nota (quarentena: morta 2026-11-30)\n"
    )
