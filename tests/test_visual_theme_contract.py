"""Regressões do padrão visual dark/neon/glassmorphism."""
from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB_CSS = ROOT / "src" / "webui" / "styles.css"
GUI_PY = ROOT / "src" / "iptv_gui.py"
PIPELINE_PY = ROOT / "src" / "iptv_pipeline.py"


def test_webui_uses_electron_neon_glass_palette() -> None:
    source = WEB_CSS.read_text(encoding="utf-8")

    assert "--bg: #07070d" in source
    assert "--accent: #a78bfa" in source
    assert "--good: #34d399" in source
    assert "backdrop-filter: blur" in source
    assert "#ff9557" not in source
    assert "#ff7a2a" not in source


def test_tk_gui_uses_same_primary_palette() -> None:
    source = GUI_PY.read_text(encoding="utf-8")

    assert '"bg": "#07070d"' in source
    assert '"accent": "#a78bfa"' in source
    assert '"good": "#34d399"' in source
    assert '"bad": "#fb7185"' in source
    assert "#ff9557" not in source
    assert "#ff7a2a" not in source


def test_validation_report_no_longer_uses_legacy_amber_theme() -> None:
    source = PIPELINE_PY.read_text(encoding="utf-8")

    assert "#a78bfa" in source
    assert "#34d399" in source
    assert "#fb7185" in source
    assert "#ff9557" not in source
    assert "#e05252" not in source
