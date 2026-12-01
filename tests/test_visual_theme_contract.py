"""Regressões do padrão visual dark/neon/glassmorphism."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB_CSS = ROOT / "src" / "reporting" / "dashboard" / "styles.css"
HUB_CSS = ROOT / "apps" / "hub" / "src" / "renderer" / "src" / "index.css"
PIPELINE_PY = ROOT / "src" / "iptv_pipeline.py"


def test_webui_uses_electron_neon_glass_palette() -> None:
    source = WEB_CSS.read_text(encoding="utf-8")

    assert "--bg: #07070d" in source
    assert "--accent: #a78bfa" in source
    assert "--good: #34d399" in source
    assert "backdrop-filter: blur" in source
    assert "#ff9557" not in source
    assert "#ff7a2a" not in source


def test_webui_mobile_mode_has_touch_first_navigation() -> None:
    css = WEB_CSS.read_text(encoding="utf-8")
    html = (ROOT / "src" / "reporting" / "dashboard" / "index.html").read_text(
        encoding="utf-8"
    )

    assert "viewport-fit=cover" in html
    # Navegação por seções rolável (com máscara nas bordas) em vez da dock
    # Buscar/Player/Lista, e tabelas que viram cartões no celular.
    assert 'class="section-nav"' in html
    assert html.count("data-section=") == 6
    assert 'class="data-table responsive"' in html
    assert "@media (max-width: 720px)" in css
    assert "--tap: 44px;" in css
    assert "mask-image" in css
    assert "content: attr(data-label);" in css
    assert "env(safe-area-inset-bottom)" in css


def test_hub_uses_same_primary_palette() -> None:
    source = HUB_CSS.read_text(encoding="utf-8")

    assert "#07070d" in source
    assert "rgba(124, 58, 237" in source
    assert "rgba(167, 139, 250" in source
    assert "#ff9557" not in source
    assert "#ff7a2a" not in source


def test_validation_report_no_longer_uses_legacy_amber_theme() -> None:
    source = PIPELINE_PY.read_text(encoding="utf-8")

    assert "#a78bfa" in source
    assert "#34d399" in source
    assert "#fb7185" in source
    assert "#ff9557" not in source
    assert "#e05252" not in source
