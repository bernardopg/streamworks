#!/usr/bin/env bash
set -euo pipefail

URL="${1:-}"
PLAYER="${2:-mpv}"
NAME="${3:-Canal}"

if [[ -z "$URL" ]]; then
  echo "Uso: $0 <url> [mpv|vlc|ffplay] [nome]"
  exit 1
fi

case "$PLAYER" in
  mpv)
    exec mpv --fs --force-media-title="$NAME" "$URL"
    ;;
  vlc)
    exec vlc --meta-title="$NAME" "$URL"
    ;;
  ffplay)
    exec ffplay -fs -window_title "$NAME" "$URL"
    ;;
  *)
    echo "Player desconhecido: $PLAYER" >&2
    exit 1
    ;;
esac
