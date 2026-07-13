#!/bin/sh
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
DIST="$ROOT/apps/hub/dist"
UNPACKED="$DIST/linux-unpacked"
VERSION=$(node -p "require('$ROOT/apps/hub/package.json').version")
ARCH=x64
NAME="StreamWorks-Hub-${VERSION}-${ARCH}"
TMP=$(mktemp -d)

rm -f \
  "$DIST/$NAME.tar" \
  "$DIST/$NAME.tar.gz" \
  "$DIST/$NAME.tar.bz2" \
  "$DIST/$NAME.tar.xz" \
  "$DIST/$NAME.zip"

cleanup() {
  rm -rf "$TMP"
}
trap cleanup EXIT HUP INT TERM

for command in tar gzip bzip2 xz zip; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "dependência de empacotamento ausente: $command" >&2
    exit 1
  }
done

test -d "$UNPACKED" || {
  echo "build Electron ausente: $UNPACKED" >&2
  exit 1
}

SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-315532800}
TZ=UTC
export SOURCE_DATE_EPOCH
export TZ

cp -a "$UNPACKED" "$TMP/$NAME"
find "$TMP/$NAME" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +
tar \
  --sort=name \
  --mtime="@${SOURCE_DATE_EPOCH}" \
  --owner=0 \
  --group=0 \
  --numeric-owner \
  --pax-option=delete=atime,delete=ctime \
  -C "$TMP" \
  -cf "$TMP/$NAME.tar" \
  "$NAME"

cp "$TMP/$NAME.tar" "$DIST/$NAME.tar"
gzip -1 -n -c "$TMP/$NAME.tar" > "$DIST/$NAME.tar.gz"
bzip2 -1 -c "$TMP/$NAME.tar" > "$DIST/$NAME.tar.bz2"
xz -1 -T1 -c "$TMP/$NAME.tar" > "$DIST/$NAME.tar.xz"
(
  cd "$TMP"
  find "$NAME" -print | LC_ALL=C sort | zip -1 -q -X -y "$DIST/$NAME.zip" -@
)

printf '%s\n' \
  "$DIST/$NAME.tar" \
  "$DIST/$NAME.zip" \
  "$DIST/$NAME.tar.gz" \
  "$DIST/$NAME.tar.bz2" \
  "$DIST/$NAME.tar.xz"
