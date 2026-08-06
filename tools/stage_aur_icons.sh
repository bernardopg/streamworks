#!/usr/bin/env sh
# Copy the freedesktop icon set into an AUR package directory.
#
# The AUR repository holds no binaries other than these icons, so the sizes
# installed by the PKGBUILD have to be checked in there. Both the metadata job
# and the publish job stage them through this script to keep one source list.
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)

# shellcheck source=tools/icon_sizes.sh
. "$ROOT/tools/icon_sizes.sh"

DESTINATION=${1:?usage: stage_aur_icons.sh <aur-package-dir>}
HICOLOR="$ROOT/assets/icons/hicolor"

for size in $HICOLOR_SIZES; do
    source_file="$HICOLOR/${size}x${size}/apps/streamworks.png"
    if [ ! -f "$source_file" ]; then
        echo "Missing icon: $source_file (run tools/generate_brand_assets.sh)" >&2
        exit 1
    fi
    cp "$source_file" "$DESTINATION/streamworks-${size}.png"
done
