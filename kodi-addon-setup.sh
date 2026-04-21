#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LISTA="${1:-$BASE_DIR/playlists/current/functional.m3u}"
KODI_USERDATA="$HOME/.kodi/userdata"
ADDON_DATA="$KODI_USERDATA/addon_data/pvr.iptvsimple"

mkdir -p "$ADDON_DATA" "$KODI_USERDATA"

if [[ ! -f "$LISTA" ]]; then
  echo "Playlist não encontrada: $LISTA" >&2
  echo "Rode primeiro: $BASE_DIR/iptv-manager.sh daily" >&2
  exit 1
fi

cat > "$ADDON_DATA/settings.xml" <<EOF
<settings>
  <setting id="m3uPathType" value="1" />
  <setting id="m3uPath" value="$LISTA" />
  <setting id="epgPathType" value="0" />
  <setting id="epgPath" value="" />
  <setting id="logoPathType" value="0" />
  <setting id="logoPath" value="" />
  <setting id="startGroupChannelNumberFromOne" value="true" />
  <setting id="useProviderChannelNumbers" value="false" />
  <setting id="sepinateGroups" value="true" />
</settings>
EOF

cat > "$KODI_USERDATA/sources.xml" <<EOF
<sources>
  <programs>
    <default pathversion="1"></default>
  </programs>
  <video>
    <default pathversion="1"></default>
    <source>
      <name>IPTV</name>
      <path pathversion="1">$BASE_DIR/</path>
    </source>
  </video>
</sources>
EOF

echo "Kodi addon configurado para: $LISTA"
