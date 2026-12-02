#!/usr/bin/env python3
"""Gera os SVGs da marca StreamWorks a partir de uma única definição.

O ícone antigo era um PNG raster de 1254×1254 em que o quadrado arredondado
media 1080×1178 px (mais alto que largo e fora do centro); todo tamanho
derivado herdava o defeito. Aqui a geometria é declarada uma vez, num canvas
quadrado de 1024, e cada variação reaproveita o mesmo traçado:

- ``streamworks-icon.svg``: ícone do app (tile arredondado com moldura).
- ``streamworks-icon-small.svg``: tile simplificado para 16 a 24 px.
- ``streamworks-icon-bleed.svg``: fundo até a borda, sem moldura, para
  plataformas que aplicam a própria máscara (iOS, PWA maskable, Android).
- ``streamworks-mark.svg``: só o símbolo, fundo transparente.
- ``streamworks-mark-mono.svg``: símbolo em uma cor (``currentColor``).
- ``streamworks-logo-dark.svg`` / ``-light.svg``: símbolo + nome.
- ``social-preview.svg`` e ``readme-banner.svg``: peças de divulgação.

O traçado do símbolo é o mesmo de ``assets/streamworks-android-fg.svg``
(viewport 108, centro em 54,54). O nome usa Chivo ExtraBold convertido em
contornos, para o SVG não depender de fonte instalada nem de webfont.

Uso: ``python tools/brand/build_brand.py [--font Chivo.ttf]`` e depois
``tools/generate_brand_assets.sh`` para os PNGs.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "brand"
WORDMARK = OUT / "wordmark.json"

GREEN = "#55F36A"
VIOLET = "#A855F7"
CYAN = "#22D3EE"
TEAL = "#2DD4BF"
BG = "#07070D"
INK = "#F4F2FF"
INK_LIGHT = "#12101F"
MUTED = "#9A93BA"

# Símbolo no viewport 108 do adaptive icon; (cor, largura, d) por traço.
_ARCS = (
    (GREEN, 4.2, "M 37.9,30.8 Q 54,14.4 70.2,30.8"),
    (VIOLET, 3.4, "M 43.3,36.6 Q 54,24.6 64.7,36.6"),
)
_RAILS = (
    (GREEN, "M 28,41 H 37 C 41,41 43.5,43 45,46.5"),
    (GREEN, "M 80,41 H 71 C 67,41 64.5,43 63,46.5"),
    (VIOLET, "M 28,69 H 37 C 41,69 43.5,67 45,63.5"),
    (VIOLET, "M 80,69 H 71 C 67,69 64.5,67 63,63.5"),
)
_MID_RAILS = ("M 28,54 H 38", "M 70,54 H 80")
_DIAMOND = "M 54,40.4 L 68.4,54.7 L 54,69 L 39.6,54.7 Z"
_DIAMOND_SHADE = "M 54,40.4 L 68.4,54.7 L 54,69 Z"
_PLAY = "M 51,49.6 L 51,59.8 L 59.4,54.7 Z"
_SMILE = "M 38.2,78.1 Q 45,85.6 54,85.8 Q 63,85.6 69.8,78.1"


def _defs(uid: str) -> str:
    return f"""<defs>
    <linearGradient id="{uid}-frame" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{VIOLET}"/>
      <stop offset="1" stop-color="{CYAN}"/>
    </linearGradient>
    <linearGradient id="{uid}-smile" x1="38" y1="0" x2="70" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="{VIOLET}"/>
      <stop offset="1" stop-color="{TEAL}"/>
    </linearGradient>
    <radialGradient id="{uid}-tile" cx="0.5" cy="0.42" r="0.75">
      <stop offset="0" stop-color="#12122A"/>
      <stop offset="1" stop-color="{BG}"/>
    </radialGradient>
    <filter id="{uid}-glow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="1.5" result="blur"/>
      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
  </defs>"""


def _mark(uid: str, *, glow: bool = True) -> str:
    """Símbolo colorido em coordenadas do viewport 108."""
    flt = f' filter="url(#{uid}-glow)"' if glow else ""
    parts = [f'<g fill="none" stroke-linecap="round" stroke-linejoin="round"{flt}>']
    for color, width, d in _ARCS:
        parts.append(f'<path d="{d}" stroke="{color}" stroke-width="{width}"/>')
    for d in _MID_RAILS:
        parts.append(f'<path d="{d}" stroke="#1E3A33" stroke-width="4.6"/>')
    for color, d in _RAILS:
        parts.append(f'<path d="{d}" stroke="{color}" stroke-width="4.4"/>')
    parts.append(f'<path d="{_SMILE}" stroke="url(#{uid}-smile)" stroke-width="3.6"/>')
    parts.append("</g>")
    parts.append(
        f'<path d="{_DIAMOND}" fill="#0E1A22" stroke="#24453D" stroke-width="1.4" '
        'stroke-linejoin="round"/>'
    )
    parts.append(f'<path d="{_DIAMOND_SHADE}" fill="#12262A"/>')
    parts.append(
        f'<path d="{_PLAY}" fill="{BG}" stroke="{GREEN}" stroke-width="1.3" '
        'stroke-linejoin="round"/>'
    )
    return "\n    ".join(parts)


def _mono_mark() -> str:
    parts = ['<g fill="none" stroke="currentColor" stroke-linecap="round">']
    for _color, width, d in _ARCS:
        parts.append(f'<path d="{d}" stroke-width="{width}"/>')
    for _color, d in _RAILS:
        parts.append(f'<path d="{d}" stroke-width="4.4"/>')
    for d in _MID_RAILS:
        parts.append(f'<path d="{d}" stroke-width="4.6" stroke-opacity="0.45"/>')
    parts.append(f'<path d="{_SMILE}" stroke-width="3.6"/>')
    parts.append("</g>")
    parts.append(
        f'<path d="{_DIAMOND}" fill="none" stroke="currentColor" stroke-width="2.4" '
        'stroke-linejoin="round"/>'
    )
    parts.append(f'<path d="{_PLAY}" fill="currentColor"/>')
    return "\n    ".join(parts)


def _place(scale: float, cx: float, cy: float) -> str:
    """Leva o centro do símbolo (54, 54.4) para (cx, cy) na escala dada."""
    return f"translate({cx - 54 * scale:.2f} {cy - 54.4 * scale:.2f}) scale({scale})"


def _svg(width: int, height: int, body: str, label: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{label}">\n'
        f"  {body}\n</svg>\n"
    )


def icon() -> str:
    # Tile quadrado de 896 centrado em 1024 (margem de 64, 6,25%), raio 208.
    body = f"""{_defs("i")}
  <rect x="82" y="82" width="860" height="860" rx="190" fill="url(#i-tile)" stroke="url(#i-frame)" stroke-width="36"/>
  <g transform="{_place(10.2, 512, 512)}">
    {_mark("i")}
  </g>"""
    return _svg(1024, 1024, body, "StreamWorks")


def icon_small() -> str:
    """Tile com só o losango e o play, para 16 a 24 px.

    Nesses tamanhos os arcos e trilhos do símbolo completo viram borrão; a
    moldura e o play mantêm a identidade legível.
    """
    body = f"""{_defs("s")}
  <rect x="96" y="96" width="832" height="832" rx="200" fill="url(#s-tile)" stroke="url(#s-frame)" stroke-width="64"/>
  <path d="M 512,236 L 788,512 L 512,788 L 236,512 Z" fill="#12262A" stroke="#2F5A50" stroke-width="28" stroke-linejoin="round"/>
  <path d="M 440,390 L 440,634 L 648,512 Z" fill="{GREEN}"/>"""
    return _svg(1024, 1024, body, "StreamWorks")


def icon_bleed() -> str:
    # Símbolo dentro do círculo seguro de 80% (PWA maskable) e de 61% (Android).
    body = f"""{_defs("b")}
  <rect width="1024" height="1024" fill="{BG}"/>
  <rect width="1024" height="1024" fill="url(#b-tile)"/>
  <g transform="{_place(8.6, 512, 512)}">
    {_mark("b")}
  </g>"""
    return _svg(1024, 1024, body, "StreamWorks")


def mark() -> str:
    body = f"""{_defs("m")}
  <g transform="{_place(14.6, 512, 512)}">
    {_mark("m")}
  </g>"""
    return _svg(1024, 1024, body, "StreamWorks")


def mark_mono() -> str:
    body = f"""<g transform="{_place(14.6, 512, 512)}">
    {_mono_mark()}
  </g>"""
    return _svg(1024, 1024, body, "StreamWorks")


def _tile(uid: str, x: float, y: float, size: float) -> str:
    inset = size * 0.02
    side = size - 2 * inset
    return f"""<rect x="{x + inset:.1f}" y="{y + inset:.1f}" width="{side:.1f}" height="{side:.1f}" rx="{side * 0.22:.1f}" fill="url(#{uid}-tile)" stroke="url(#{uid}-frame)" stroke-width="{size * 0.04:.1f}"/>
  <g transform="{_place(size * 0.0118, x + size / 2, y + size / 2)}">
    {_mark(uid)}
  </g>"""


def _wordmark(x: float, baseline: float, width: float, ink: str) -> str:
    """Nome em contornos, com a largura pedida e a base em ``baseline``."""
    data = json.loads(WORDMARK.read_text(encoding="utf-8"))
    scale = width / data["width"]
    return (
        f'<g transform="translate({x} {baseline}) scale({scale:.5f} -{scale:.5f})" '
        f'fill="{ink}"><path d="{data["d"]}"/></g>'
    )


def logo(*, light: bool) -> str:
    ink = INK_LIGHT if light else INK
    body = f"""{_defs("l")}
  {_tile("l", 0, 0, 256)}
  {_wordmark(300, 172, 860, ink)}"""
    return _svg(1180, 256, body, "StreamWorks")


def _backdrop(uid: str, width: int, height: int) -> str:
    return f"""<defs>
    <radialGradient id="{uid}-a" cx="0.12" cy="0" r="0.9">
      <stop offset="0" stop-color="#7C3AED" stop-opacity="0.42"/>
      <stop offset="1" stop-color="#7C3AED" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="{uid}-b" cx="0.95" cy="0.1" r="0.7">
      <stop offset="0" stop-color="#34D399" stop-opacity="0.2"/>
      <stop offset="1" stop-color="#34D399" stop-opacity="0"/>
    </radialGradient>
    <pattern id="{uid}-grid" width="44" height="44" patternUnits="userSpaceOnUse">
      <path d="M 44 0 H 0 V 44" fill="none" stroke="#FFFFFF" stroke-opacity="0.035"/>
    </pattern>
  </defs>
  <rect width="{width}" height="{height}" fill="{BG}"/>
  <rect width="{width}" height="{height}" fill="url(#{uid}-grid)"/>
  <rect width="{width}" height="{height}" fill="url(#{uid}-a)"/>
  <rect width="{width}" height="{height}" fill="url(#{uid}-b)"/>"""


def _tagline(x: float, y: float, size: int, text: str, color: str = MUTED) -> str:
    return (
        f'<text x="{x}" y="{y}" font-family="Inter, \'Inter Variable\', sans-serif" '
        f'font-size="{size}" font-weight="500" fill="{color}">{text}</text>'
    )


def social_preview() -> str:
    # 1280×640: proporção pedida pelo GitHub para a imagem de compartilhamento.
    body = f"""{_backdrop("s", 1280, 640)}
  {_defs("st")}
  {_tile("st", 96, 176, 288)}
  {_wordmark(440, 318, 720, INK)}
  {_tagline(444, 388, 34, "Streaming local-first, da fonte ao player.", INK)}
  {_tagline(444, 440, 26, "Pipeline Python · Hub Electron e PWA · Android nativo")}"""
    return _svg(1280, 640, body, "StreamWorks")


def readme_banner() -> str:
    body = f"""{_backdrop("r", 1600, 520)}
  {_defs("rt")}
  {_tile("rt", 120, 130, 260)}
  {_wordmark(436, 262, 800, INK)}
  {_tagline(442, 338, 36, "Streaming local-first, da fonte ao player.", INK)}
  {_tagline(442, 392, 26, "Pipeline Python · Hub Electron e PWA · Android nativo")}"""
    return _svg(1600, 520, body, "StreamWorks")


def build_wordmark(font_path: Path) -> None:
    """Converte "StreamWorks" (Chivo ExtraBold) em um path único."""
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    font = instantiateVariableFont(TTFont(font_path), {"wght": 800})
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    advance = font["hmtx"]
    pen = SVGPathPen(glyphs, ntos=lambda value: f"{value:.0f}")
    x = 0.0
    for char in "StreamWorks":
        name = cmap[ord(char)]
        glyphs[name].draw(TransformPen(pen, (1, 0, 0, 1, x, 0)))
        # Um pouco mais fechado que o padrão: título em caixa mista grande.
        x += advance[name][0] - 14
    payload = {"text": "StreamWorks", "font": "Chivo ExtraBold (OFL 1.1)"}
    payload.update({"width": round(x), "d": pen.getCommands()})
    WORDMARK.write_text(json.dumps(payload) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--font",
        type=Path,
        help="Chivo[wght].ttf, para regenerar o contorno do nome (exige fonttools)",
    )
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.font:
        build_wordmark(args.font)
    files = {
        "streamworks-icon.svg": icon(),
        "streamworks-icon-small.svg": icon_small(),
        "streamworks-icon-bleed.svg": icon_bleed(),
        "streamworks-mark.svg": mark(),
        "streamworks-mark-mono.svg": mark_mono(),
        "streamworks-logo-dark.svg": logo(light=False),
        "streamworks-logo-light.svg": logo(light=True),
        "social-preview.svg": social_preview(),
        "readme-banner.svg": readme_banner(),
    }
    for name, content in files.items():
        (OUT / name).write_text(content, encoding="utf-8")
        print(f"assets/brand/{name}")


if __name__ == "__main__":
    main()
