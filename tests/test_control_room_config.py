"""Testes dos helpers de config/stats do control_room_server.

Cobrem _save_config (whitelist, json/text, backup, rejeições), _config_payload,
_stats_payload e _latest_validation_report — superfície nova exposta pela UI de
Configurações e Estatísticas.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import control_room_server as crs  # noqa: E402


@pytest.fixture()
def config_env(tmp_path, monkeypatch):
    """Isola CONFIG_DIR/REPORTS_DIR/LATEST_STATS_FILE e a whitelist em tmp."""
    config_dir = tmp_path / "config"
    reports_dir = tmp_path / "data" / "reports"
    dashboard_dir = tmp_path / "data" / "dashboard"
    for d in (config_dir, reports_dir, dashboard_dir):
        d.mkdir(parents=True)

    latest = dashboard_dir / "latest.json"

    # A whitelist é resolvida em definição → precisa ser repatchada inteira.
    editable = {
        "gui_settings": (config_dir / "gui_settings.json", "json"),
        "sources": (config_dir / "sources.txt", "text"),
        "filters": (config_dir / "filters.txt", "text"),
    }
    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(crs, "LATEST_STATS_FILE", latest)
    monkeypatch.setattr(crs, "EDITABLE_CONFIGS", editable)

    return {"config": config_dir, "reports": reports_dir, "latest": latest}


# ── _config_payload ──────────────────────────────────────────────────────────


def test_config_payload_reads_json(config_env):
    path = config_env["config"] / "gui_settings.json"
    path.write_text('{"validate": {"workers": 64}}', encoding="utf-8")
    out = crs._config_payload("gui_settings")
    assert out["ok"] is True
    assert out["format"] == "json"
    assert out["content"]["validate"]["workers"] == 64


def test_config_payload_reads_text(config_env):
    (config_env["config"] / "sources.txt").write_text("a|b|c|d\n", encoding="utf-8")
    out = crs._config_payload("sources")
    assert out["ok"] is True
    assert out["format"] == "text"
    assert "a|b|c|d" in out["content"]


def test_config_payload_unknown_rejected(config_env):
    out = crs._config_payload("/etc/passwd")
    assert out["ok"] is False


def test_config_payload_missing_file_returns_empty(config_env):
    out = crs._config_payload("filters")
    assert out["ok"] is True
    assert out["content"] == ""


def test_config_payload_corrupt_json(config_env):
    (config_env["config"] / "gui_settings.json").write_text(
        "{not json", encoding="utf-8"
    )
    out = crs._config_payload("gui_settings")
    assert out["ok"] is False


def test_gui_settings_hides_and_keeps_the_credentials(config_env):
    path = config_env["config"] / "gui_settings.json"
    saved = {
        "remote_playlist": {
            "url": "https://gw.test/p/token/playlists/functional.m3u",
            "status_url": "https://gw.test/status?key=segredo&run=1",
            "interval_minutes": 15,
        },
        "proxy": {"all_proxy": "socks5h://ana:senha@tor:9050", "no_proxy": "::1"},
    }
    path.write_text(json.dumps(saved), encoding="utf-8")
    shown = crs._config_payload("gui_settings")["content"]
    assert shown == {
        "remote_playlist": {
            "url": "https://gw.test/p/***/playlists/functional.m3u",
            "status_url": "https://gw.test/status?key=***&run=***",
            "interval_minutes": 15,
        },
        "proxy": {"all_proxy": "socks5h://***@tor:9050", "no_proxy": "::1"},
    }
    # Salvar o que a tela mostrou mantém a credencial e aplica o resto.
    shown["remote_playlist"]["interval_minutes"] = 30
    assert crs._save_config("gui_settings", shown)["ok"]
    saved["remote_playlist"]["interval_minutes"] = 30
    assert json.loads(path.read_text(encoding="utf-8")) == saved
    # Endereço novo com o pedaço mascarado não tem de onde tirar o valor.
    shown["proxy"]["all_proxy"] = "socks5h://***@outro:9050"
    refused = crs._save_config("gui_settings", shown)
    assert not refused["ok"] and "endereço completo" in refused["error"]
    assert json.loads(path.read_text(encoding="utf-8")) == saved
    shown["proxy"]["all_proxy"] = "socks5h://ana:nova@outro:9050"
    assert crs._save_config("gui_settings", shown)["ok"]


# ── _save_config ─────────────────────────────────────────────────────────────


def test_save_config_json_roundtrip(config_env):
    res = crs._save_config("gui_settings", {"validate": {"workers": 96}})
    assert res["ok"] is True
    saved = json.loads(
        (config_env["config"] / "gui_settings.json").read_text(encoding="utf-8")
    )
    assert saved["validate"]["workers"] == 96


def test_save_config_json_accepts_string(config_env):
    res = crs._save_config("gui_settings", '{"a": 1}')
    assert res["ok"] is True
    assert (
        json.loads((config_env["config"] / "gui_settings.json").read_text())["a"] == 1
    )


def test_save_config_rejects_invalid_json(config_env):
    res = crs._save_config("gui_settings", "{broken")
    assert res["ok"] is False
    assert "json" in res["error"].lower()


def test_save_config_text(config_env):
    res = crs._save_config("filters", "padrao1\npadrao2")
    assert res["ok"] is True
    content = (config_env["config"] / "filters.txt").read_text(encoding="utf-8")
    assert content.endswith("\n")  # garante newline final
    assert "padrao1" in content


def test_save_config_text_rejects_non_string(config_env):
    res = crs._save_config("filters", {"nao": "string"})
    assert res["ok"] is False


def test_save_config_sources_valid(config_env):
    res = crs._save_config("sources", "canal|https://host.tv/lista.m3u|grupo|nota\n")
    assert res["ok"] is True


def test_save_config_sources_rejects_bad_format(config_env):
    res = crs._save_config("sources", "linha sem pipe\n")
    assert res["ok"] is False
    assert "linha 1" in res["error"]


def test_save_config_sources_rejects_bad_url(config_env):
    res = crs._save_config("sources", "canal|ftp://x/y|g|n\n")
    assert res["ok"] is False
    assert "http" in res["error"]


def test_save_config_sources_allows_comments_and_blanks(config_env):
    res = crs._save_config("sources", "# comentario\n\ncanal|https://x/y.m3u|g|n\n")
    assert res["ok"] is True


def test_save_config_sources_rejects_empty_name(config_env):
    res = crs._save_config("sources", "|https://x/y|g|n\n")
    assert res["ok"] is False


def test_save_config_unknown_rejected(config_env):
    res = crs._save_config("../../etc/passwd", "x")
    assert res["ok"] is False


def test_save_config_creates_backup(config_env):
    path = config_env["config"] / "filters.txt"
    path.write_text("original\n", encoding="utf-8")
    crs._save_config("filters", "novo\n")
    bak = path.with_suffix(".txt.bak")
    assert bak.exists()
    assert "original" in bak.read_text(encoding="utf-8")


# ── _stats_payload ───────────────────────────────────────────────────────────


def test_stats_payload_absent(config_env):
    out = crs._stats_payload()
    assert out["ok"] is True
    assert out["generated"] is False
    assert out["stats"] == {}


def test_stats_payload_present(config_env):
    config_env["latest"].write_text(
        json.dumps({"metrics": {"sources_total": 587}}), encoding="utf-8"
    )
    out = crs._stats_payload()
    assert out["ok"] is True
    assert out["generated"] is True
    assert out["stats"]["metrics"]["sources_total"] == 587


def test_stats_payload_corrupt(config_env):
    config_env["latest"].write_text("{bad", encoding="utf-8")
    out = crs._stats_payload()
    assert out["ok"] is False


# ── _latest_validation_report ────────────────────────────────────────────────


def test_latest_validation_report_picks_newest(config_env):
    reports = config_env["reports"]
    (reports / "2026-05-27").mkdir()
    (reports / "2026-05-28").mkdir()
    (reports / "2026-05-27" / "validation.json").write_text(
        '{"valid": 100}', encoding="utf-8"
    )
    (reports / "2026-05-28" / "validation.json").write_text(
        '{"valid": 200}', encoding="utf-8"
    )
    out = crs._latest_validation_report()
    assert out["valid"] == 200  # data mais recente vence


def test_latest_validation_report_empty(config_env):
    out = crs._latest_validation_report()
    assert out == {}


def test_latest_validation_report_skips_corrupt(config_env):
    reports = config_env["reports"]
    (reports / "2026-05-28").mkdir()
    (reports / "2026-05-27").mkdir()
    (reports / "2026-05-28" / "validation.json").write_text(
        "{corrupt", encoding="utf-8"
    )
    (reports / "2026-05-27" / "validation.json").write_text(
        '{"valid": 50}', encoding="utf-8"
    )
    out = crs._latest_validation_report()
    assert out["valid"] == 50  # pula o corrompido, usa o anterior válido
