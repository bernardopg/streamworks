#!/usr/bin/env python3
"""Convert SVG master icons to Android launcher resources.

Reads:
  assets/streamworks-android-fg.svg   → foreground vector drawable + PNG mipmaps
  assets/streamworks-android-mono.svg → monochrome vector drawable

Generates:
  apps/android/app/src/main/res/drawable/ic_launcher_foreground.xml
  apps/android/app/src/main/res/drawable/ic_launcher_monochrome.xml
  apps/android/app/src/main/res/mipmap-{density}/ic_launcher{,_round}.png
  apps/android/fastlane/metadata/android/{locale}/images/icon.png

Usage:
  python3 tools/svg_to_android_icon.py          # regenerate everything
  python3 tools/svg_to_android_icon.py --preview # also render preview PNGs

Requires: ImageMagick 7 (magick) for PNG generation.
"""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SVG_NS = "http://www.w3.org/2000/svg"

ANDROID_RES = ROOT / "apps/android/app/src/main/res"
FASTLANE_BASE = ROOT / "apps/android/fastlane/metadata/android"
BG_COLOR = "#07070D"

# Android mipmap densities: qualifier → pixel size
MIPMAP_DENSITIES = [
    ("mdpi", 48),
    ("hdpi", 72),
    ("xhdpi", 96),
    ("xxhdpi", 144),
    ("xxxhdpi", 192),
]

FASTLANE_SIZE = 512


# ── SVG → Android vector drawable ────────────────────────────────────

# CSS / SVG presentation attributes → Android vector drawable attributes
ATTR_MAP = {
    "fill": "fillColor",
    "stroke": "strokeColor",
    "stroke-width": "strokeWidth",
    "stroke-linecap": "strokeLineCap",
    "stroke-linejoin": "strokeLineJoin",
    "fill-opacity": "fillAlpha",
    "stroke-opacity": "strokeAlpha",
}

# CSS colour keywords → hex (only the ones we use)
COLOR_FIX = {
    "none": "#00000000",
    "white": "#FFFFFFFF",
    "black": "#FF000000",
}


def _normalize_color(value: str) -> str:
    """Normalise a CSS/SVG colour to AARRGGBB or #RRGGBB."""
    value = value.strip()
    if value.lower() in COLOR_FIX:
        return COLOR_FIX[value.lower()]
    if value.startswith("#") and len(value) == 7:
        return value.upper()
    return value


def _convert_attrs(attrib: dict) -> list[str]:
    """Convert SVG attributes to android: attributes for a <path>."""
    parts = []
    for svg_attr, android_attr in ATTR_MAP.items():
        if svg_attr not in attrib:
            continue
        value = attrib[svg_attr]
        if svg_attr in ("fill", "stroke"):
            value = _normalize_color(value)
        elif svg_attr in ("fill-opacity", "stroke-opacity"):
            value = str(float(value))
        parts.append(f'android:{android_attr}="{value}"')
    return parts


def svg_to_vector_xml(svg_path: Path) -> str:
    """Parse an SVG and emit an Android <vector> drawable XML string.

    Only <path> elements inside <g id="icon"> are converted. Everything
    in <g id="reference"> (safe-zone guides) is skipped.
    """
    tree = ET.parse(svg_path)
    root = tree.getroot()

    # Collect paths from the #icon group only.
    paths: list[ET.Element] = []
    for g in root.iter(f"{{{SVG_NS}}}g"):
        if g.get("id") == "icon":
            paths.extend(g.iter(f"{{{SVG_NS}}}path"))

    if not paths:
        # Fallback: grab all top-level paths.
        paths = list(root.iter(f"{{{SVG_NS}}}path"))

    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
        '    android:width="108dp"',
        '    android:height="108dp"',
        '    android:viewportWidth="108"',
        '    android:viewportHeight="108">',
    ]

    for p in paths:
        d = p.get("d", "")
        attrs = _convert_attrs(p.attrib)
        # Default fill to none if neither fill nor stroke is present.
        has_fill = any(a.startswith("android:fillColor") for a in attrs)
        has_stroke = any(a.startswith("android:strokeColor") for a in attrs)
        if not has_fill and not has_stroke:
            attrs.append('android:fillColor="#00000000"')
        elif not has_fill and has_stroke:
            attrs.append('android:fillColor="#00000000"')

        attr_str = "\n        ".join(attrs)
        lines.append(
            f'    <path\n        {attr_str}\n        android:pathData="{d}" />'
        )

    lines.append("</vector>")
    return "\n".join(lines) + "\n"


# ── PNG generation via ImageMagick ───────────────────────────────────


def run_magick(*args: str) -> None:
    result = subprocess.run(["magick", *args], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"magick error: {result.stderr}", file=sys.stderr)
        sys.exit(1)


def legacy_mask(variant: str, size: int) -> str:
    """Máscaras distintas com cantos transparentes para launchers legados."""
    if variant == "ic_launcher_round":
        center = size / 2
        return f"circle {center},{center} {center},1"
    return f"roundrectangle 1,1 {size - 2},{size - 2} {size / 5},{size / 5}"


def generate_mipmap_pngs(fg_svg: Path) -> None:
    """Compõe o foreground e aplica a silhueta, sem alterar o adaptive icon."""
    for density, size in MIPMAP_DENSITIES:
        out_dir = ANDROID_RES / f"mipmap-{density}"
        out_dir.mkdir(parents=True, exist_ok=True)
        for variant in ("ic_launcher", "ic_launcher_round"):
            run_magick(
                "-size",
                f"{size}x{size}",
                f"xc:{BG_COLOR}",
                "(",
                # Sem isto o SVG é rasterizado sobre branco.
                "-background",
                "none",
                str(fg_svg),
                "-resize",
                f"{size}x{size}",
                ")",
                "-gravity",
                "center",
                "-compose",
                "over",
                "-composite",
                "-alpha",
                "set",
                "(",
                "-size",
                f"{size}x{size}",
                "xc:none",
                "-fill",
                "white",
                "-draw",
                legacy_mask(variant, size),
                ")",
                "-compose",
                "DstIn",
                "-composite",
                "-strip",
                str(out_dir / f"{variant}.png"),
            )
        print(f"  mipmap-{density} ({size}×{size})")


def generate_fastlane_pngs(fg_svg: Path) -> None:
    """Generate 512×512 store icons for every fastlane locale."""
    locales = [d.name for d in FASTLANE_BASE.iterdir() if d.is_dir()]
    for locale in sorted(locales):
        out_dir = FASTLANE_BASE / locale / "images"
        out_dir.mkdir(parents=True, exist_ok=True)
        run_magick(
            "-size",
            f"{FASTLANE_SIZE}x{FASTLANE_SIZE}",
            f"xc:{BG_COLOR}",
            "(",
            "-background",
            "none",
            str(fg_svg),
            "-resize",
            f"{FASTLANE_SIZE}x{FASTLANE_SIZE}",
            ")",
            "-gravity",
            "center",
            "-compose",
            "over",
            "-composite",
            "-strip",
            str(out_dir / "icon.png"),
        )
        print(f"  fastlane/{locale}")


# ── Main ─────────────────────────────────────────────────────────────


def main() -> None:
    preview = "--preview" in sys.argv

    fg_svg = ROOT / "assets/streamworks-android-fg.svg"
    mono_svg = ROOT / "assets/streamworks-android-mono.svg"

    if not fg_svg.exists():
        print(f"Foreground SVG not found: {fg_svg}", file=sys.stderr)
        sys.exit(1)

    drawable_dir = ANDROID_RES / "drawable"
    drawable_dir.mkdir(parents=True, exist_ok=True)

    # 1. Vector drawables
    print("=== Vector drawables ===")
    fg_xml = svg_to_vector_xml(fg_svg)
    (drawable_dir / "ic_launcher_foreground.xml").write_text(fg_xml)
    print("  ic_launcher_foreground.xml")

    if mono_svg.exists():
        mono_xml = svg_to_vector_xml(mono_svg)
        (drawable_dir / "ic_launcher_monochrome.xml").write_text(mono_xml)
        print("  ic_launcher_monochrome.xml")
    else:
        print("  (monochrome SVG not found — skipping)")

    # 2. PNG mipmaps
    print("=== Mipmap PNGs ===")
    generate_mipmap_pngs(fg_svg)

    # 3. Fastlane store icons
    print("=== Fastlane ===")
    generate_fastlane_pngs(fg_svg)

    # 4. Optional preview renders
    if preview:
        print("=== Preview ===")
        preview_dir = ROOT / "apps/android"
        for name, svg, bg in [
            ("icon_fg_preview.png", fg_svg, BG_COLOR),
            ("icon_mono_light.png", mono_svg, "#E8E8E8"),
            ("icon_mono_dark.png", mono_svg, "#1A1A2E"),
        ]:
            if svg.exists():
                run_magick(
                    "-size",
                    "216x216",
                    f"xc:{bg}",
                    "(",
                    str(svg),
                    "-resize",
                    "216x216",
                    ")",
                    "-gravity",
                    "center",
                    "-compose",
                    "over",
                    "-composite",
                    "-strip",
                    str(preview_dir / name),
                )
                print(f"  {name}")

    print("\nDone.")


if __name__ == "__main__":
    main()
