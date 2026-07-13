#!/usr/bin/env sh
# Regenerate platform derivatives from the canonical Streamworks master icon.
# Requires ImageMagick 7 (`magick`). The master intentionally has no star.
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
MASTER=${1:-"$ROOT/assets/streamworks.png"}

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
for size in 16 32 48 64 128 256 512; do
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
