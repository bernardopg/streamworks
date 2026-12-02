#!/usr/bin/env sh
# Stage the freedesktop icon set in the layout electron-builder expects.
#
# electron-builder derives the packaged icon directories from `build.icon`.
# Given a single PNG it creates one hicolor directory named after that PNG's
# own dimensions (the old master was 1254x1254, which no index.theme declares), so
# deb/rpm/pacman/AppImage installs ended up with an icon the lookup ignores.
# Given a directory of `NxN.png` files it ships every size instead.
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)

# shellcheck source=tools/icon_sizes.sh
. "$ROOT/tools/icon_sizes.sh"

HICOLOR="$ROOT/assets/icons/hicolor"
STAGE="$ROOT/apps/hub/build/icons"

rm -rf "$STAGE"
mkdir -p "$STAGE"

staged=0
for size in $HICOLOR_SIZES; do
    source_file="$HICOLOR/${size}x${size}/apps/streamworks.png"
    if [ ! -f "$source_file" ]; then
        echo "Missing icon: $source_file (run tools/generate_brand_assets.sh)" >&2
        exit 1
    fi
    cp "$source_file" "$STAGE/${size}x${size}.png"
    staged=$((staged + 1))
done

echo "Staged $staged icon sizes in $STAGE"
