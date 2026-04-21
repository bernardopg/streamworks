#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

"$BASE_DIR/iptv-manager.sh" daily
"$BASE_DIR/kodi-addon-setup.sh" "$BASE_DIR/playlists/current/functional.m3u"

if command -v kodi >/dev/null 2>&1; then
  nohup kodi >/dev/null 2>&1 &
  echo "Kodi iniciado com playlist local."
else
  echo "Kodi não encontrado, mas os arquivos foram preparados."
fi
