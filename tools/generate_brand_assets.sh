#!/usr/bin/env sh
# Regenerate every platform icon from the canonical SVG masters.
# Requires rsvg-convert (librsvg), ImageMagick 7 (`magick`) and Python 3.
#
#   assets/brand/streamworks-icon.svg        app icon (rounded tile + frame)
#   assets/brand/streamworks-icon-small.svg  simplified tile for 16 to 24 px
#   assets/brand/streamworks-icon-bleed.svg  full-bleed, for platform masks
#   assets/streamworks-tray.svg              tray glyph
#   assets/streamworks-android-{fg,mono}.svg Android adaptive icon
#
# The brand SVGs come from tools/brand/build_brand.py; run it first after
# changing the mark. Each size is rasterised from the vector, never resized
# from another PNG. See docs/reference/icons.md for the full pipeline.
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
BRAND="$ROOT/assets/brand"
ICON="$BRAND/streamworks-icon.svg"
BLEED="$BRAND/streamworks-icon-bleed.svg"
SMALL="$BRAND/streamworks-icon-small.svg"
# Up to this size the simplified tile (frame + play) replaces the full mark.
SMALL_MAX=24

# shellcheck source=tools/icon_sizes.sh
. "$ROOT/tools/icon_sizes.sh"

for tool in rsvg-convert magick python3; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "$tool is required." >&2
        exit 1
    fi
done

for master in "$ICON" "$SMALL" "$BLEED"; do
    if [ ! -f "$master" ]; then
        echo "Master not found: $master (run tools/brand/build_brand.py)" >&2
        exit 1
    fi
done

PWA="$ROOT/apps/hub/src/renderer/public/icons"
HICOLOR="$ROOT/assets/icons/hicolor"
EXPORT="$BRAND/png"
TRAY_SOURCE="$ROOT/assets/streamworks-tray.svg"
TRAY="$PWA"

mkdir -p "$PWA" "$TRAY" "$EXPORT"

# render <svg> <size> <output>: square PNG without metadata, so the output is
# byte-stable between runs.
render() {
    rsvg-convert --width "$2" --height "$2" "$1" | magick png:- -strip "$3"
}

# Development window icon and the generic 1024 export.
render "$ICON" 1024 "$ROOT/assets/streamworks.png"

# General-purpose browser icons keep the rounded tile on a transparent canvas.
render "$ICON" 512 "$PWA/icon-512.png"
render "$ICON" 192 "$PWA/icon-192.png"
render "$ICON" 32 "$PWA/favicon-32.png"
render "$SMALL" 16 "$PWA/favicon-16.png"
magick "$PWA/favicon-16.png" "$PWA/favicon-32.png" \
    \( "$ROOT/assets/streamworks.png" -resize 48x48 \) -strip "$PWA/favicon.ico"
cp "$PWA/favicon.ico" "$ROOT/assets/favicon.ico"

# iOS and maskable PWA icons are masked by the platform: they use the
# full-bleed master (no tile, no frame), with the mark inside the safe zone.
rsvg-convert --width 180 --height 180 "$BLEED" |
    magick png:- -background '#07070D' -alpha remove -alpha off -strip \
        "$PWA/apple-touch-icon.png"
for size in 192 512; do
    rsvg-convert --width "$size" --height "$size" "$BLEED" |
        magick png:- -background '#07070D' -alpha remove -alpha off -strip \
            "$PWA/icon-${size}-maskable.png"
done

# Freedesktop icon theme payload for native launchers, including Arch/Wayland.
# Every size below is declared in the hicolor index.theme; a directory outside
# that list is silently ignored by the icon lookup and the launcher falls back
# to a generic icon.
for size in $HICOLOR_SIZES; do
    destination="$HICOLOR/${size}x${size}/apps"
    mkdir -p "$destination"
    if [ "$size" -le "$SMALL_MAX" ]; then
        render "$SMALL" "$size" "$destination/streamworks.png"
    else
        render "$ICON" "$size" "$destination/streamworks.png"
    fi
done

# A full app icon becomes unreadable at tray size. This compact transparent
# derivative keeps the diamond/play motif and the same neon palette.
for size in 16 22 24 32 48 64; do
    magick -background none "$TRAY_SOURCE" -resize "${size}x${size}" -strip \
        "$TRAY/streamworks-tray-${size}.png"
done

# Electron loads `name@2x.png`/`name@3x.png` from the same directory when the
# display is HiDPI. Without them the tray icon is upscaled from 32 px and looks
# blurry on 200%/300% scaling.
for scale in 2 3; do
    magick -background none "$TRAY_SOURCE" -resize "$((32 * scale))x$((32 * scale))" -strip \
        "$TRAY/streamworks-tray-32@${scale}x.png"
done

# Media kit: raster exports of the brand pieces. The banner and the social
# preview carry live text (Inter), so the PNG is what README and GitHub use.
render "$BRAND/streamworks-mark.svg" 1024 "$EXPORT/streamworks-mark.png"
for piece in streamworks-logo-dark streamworks-logo-light readme-banner social-preview; do
    rsvg-convert "$BRAND/$piece.svg" | magick png:- -strip "$EXPORT/$piece.png"
done

# Android resources — generated from the SVG masters via the dedicated
# converter. The foreground SVG holds the same mark geometry as the brand
# SVGs, restricted to solid paths because vector drawables have no filters.
echo "--- Android (from SVG masters) ---"
python3 "$ROOT/tools/svg_to_android_icon.py"
