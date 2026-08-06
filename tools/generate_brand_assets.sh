#!/usr/bin/env sh
# Regenerate platform derivatives from the canonical Streamworks master icon.
# Requires ImageMagick 7 (`magick`) and Python 3.
#
# Hub/PWA/Linux icons derive from assets/streamworks.png (PNG master).
# Android icons derive from assets/streamworks-android-{fg,mono}.svg (SVG
# masters) via tools/svg_to_android_icon.py, invoked at the end.
#
# See docs/reference/icons.md for the full pipeline.
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
MASTER=${1:-"$ROOT/assets/streamworks.png"}

# shellcheck source=tools/icon_sizes.sh
. "$ROOT/tools/icon_sizes.sh"

if ! command -v magick >/dev/null 2>&1; then
    echo "ImageMagick 7 (magick) is required." >&2
    exit 1
fi

if [ ! -f "$MASTER" ]; then
    echo "Master icon not found: $MASTER" >&2
    exit 1
fi

PWA="$ROOT/apps/hub/src/renderer/public/icons"
HICOLOR="$ROOT/assets/icons/hicolor"
TRAY_SOURCE="$ROOT/assets/streamworks-tray.svg"
TRAY="$PWA"

mkdir -p "$PWA" "$TRAY"

# General-purpose browser and Apple icons retain the complete mark.
magick "$MASTER" -resize 512x512 -strip "$PWA/icon-512.png"
magick "$MASTER" -resize 192x192 -strip "$PWA/icon-192.png"
magick "$MASTER" -resize 180x180 -background '#07070D' -alpha remove -alpha off -strip \
    "$PWA/apple-touch-icon.png"
magick "$MASTER" -resize 32x32 -strip "$PWA/favicon-32.png"
magick "$MASTER" -resize 16x16 -strip "$PWA/favicon-16.png"
magick "$MASTER" -define icon:auto-resize=16,32,48 -strip "$PWA/favicon.ico"
magick "$MASTER" -define icon:auto-resize=16,32,48 -strip "$ROOT/assets/favicon.ico"

# Maskable PWA icons reserve 20% of the canvas on every side. Android-like
# launchers can crop their outer mask without cutting the rounded neon mark.
for size in 192 512; do
    inner=$((size * 60 / 100))
    magick -size "${size}x${size}" "xc:#07070D" \
        \( "$MASTER" -resize "${inner}x${inner}" \) \
        -gravity center -compose over -composite -strip "$PWA/icon-${size}-maskable.png"
done

# Freedesktop icon theme payload for native launchers, including Arch/Wayland.
# Every size below is declared in the hicolor index.theme; a directory outside
# that list is silently ignored by the icon lookup and the launcher falls back
# to a generic icon.
for size in $HICOLOR_SIZES; do
    destination="$HICOLOR/${size}x${size}/apps"
    mkdir -p "$destination"
    magick "$MASTER" -resize "${size}x${size}" -strip "$destination/streamworks.png"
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

# Android resources — generated from the SVG masters via the dedicated
# converter, not from the PNG master. The SVG pipeline produces sharper
# mipmaps (vector → raster) and also regenerates the vector drawables and
# fastlane icons. See docs/reference/icons.md.
echo "--- Android (from SVG masters) ---"
python3 "$ROOT/tools/svg_to_android_icon.py"
