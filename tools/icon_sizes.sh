#!/usr/bin/env sh
# Single source of truth for the icon sizes shipped by every packaging format.
# Only sizes declared in the freedesktop hicolor index.theme are listed: a
# directory outside that list is ignored by the icon lookup, which is how the
# launcher ends up with a generic icon.
# shellcheck disable=SC2034  # consumed by the scripts that source this file
HICOLOR_SIZES="16 22 24 32 48 64 72 96 128 192 256 512"
