#!/bin/sh
# Constrói o Flatpak do Hub a partir de apps/hub/dist/linux-unpacked.
# Antes: (cd apps/hub && npm run package:linux:dir), e o Flathub cadastrado em
# `flatpak --user` para baixar o runtime. Detalhes: docs/platforms/flatpak.md.
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
ID=br.com.bebitterbebetter.streamworks
SOURCE="$ROOT/packaging/flatpak"
WORK="$ROOT/build/flatpak"

for command_name in appstreamcli desktop-file-validate flatpak flatpak-builder; do
  command -v "$command_name" >/dev/null 2>&1 || {
    echo "dependência ausente para montar o Flatpak: $command_name" >&2
    exit 1
  }
done

if [ ! -x "$ROOT/apps/hub/dist/linux-unpacked/streamworks-hub" ]; then
  echo "build Electron ausente: rode 'npm run package:linux:dir' em apps/hub" >&2
  exit 1
fi

VERSION=$(sed -n 's/^  "version": "\(.*\)",$/\1/p' "$ROOT/apps/hub/package.json")
DATE=$(sed -n "s/^## \\[$VERSION\\] - \\([0-9-]*\\)\$/\\1/p" "$ROOT/CHANGELOG.md")
if [ -z "$VERSION" ] || [ -z "$DATE" ]; then
  echo "versão '$VERSION' sem data no CHANGELOG.md" >&2
  exit 1
fi

mkdir -p "$WORK"
sed "s/<release version=\"[^\"]*\" date=\"[^\"]*\"/<release version=\"$VERSION\" date=\"$DATE\"/" \
  "$SOURCE/$ID.metainfo.xml" > "$WORK/$ID.metainfo.xml"
desktop-file-validate "$SOURCE/$ID.desktop"
appstreamcli validate --no-net "$WORK/$ID.metainfo.xml"

flatpak-builder --user --install-deps-from=flathub --force-clean \
  --disable-rofiles-fuse --state-dir="$WORK/state" --repo="$WORK/repo" \
  "$WORK/app" "$SOURCE/$ID.yml"

# --runtime-repo só diz de onde vem o runtime. O arquivo não tem repositório de
# atualização: `flatpak update` não acha versão nova; é preciso instalar outro.
BUNDLE="$WORK/StreamWorks-Hub-$VERSION-x86_64.flatpak"
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
  "$WORK/repo" "$BUNDLE" "$ID" stable
echo "$BUNDLE"
