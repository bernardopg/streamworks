#!/bin/sh
set -eu

APPIMAGE=${1:?uso: smoke_linux_package.sh CAMINHO_DO_APPIMAGE}

if [ ! -x "$APPIMAGE" ]; then
  echo "AppImage ausente ou sem permissão de execução: $APPIMAGE" >&2
  exit 1
fi

for command_name in curl grep mktemp sleep; do
  command -v "$command_name" >/dev/null 2>&1 || {
    echo "dependência ausente para o smoke Linux: $command_name" >&2
    exit 1
  }
done

SMOKE_DIR=$(mktemp -d)
PROFILE_DIR="$SMOKE_DIR/profile"
LOG_FILE="$SMOKE_DIR/hub.log"
STATE_FILE="$SMOKE_DIR/state.json"
HUB_PID=""
BACKEND_READY=0

cleanup() {
  if [ -n "$HUB_PID" ] && kill -0 "$HUB_PID" 2>/dev/null; then
    kill "$HUB_PID" 2>/dev/null || true
    wait "$HUB_PID" 2>/dev/null || true
  fi
  rm -rf "$SMOKE_DIR"
}
trap cleanup EXIT HUP INT TERM

mkdir -p "$PROFILE_DIR"
APPIMAGE_EXTRACT_AND_RUN=1 \
STREAMWORKS_CLOSE_TO_TRAY=0 \
  "$APPIMAGE" \
  --no-sandbox \
  --disable-gpu \
  --user-data-dir="$PROFILE_DIR" \
  >"$LOG_FILE" 2>&1 &
HUB_PID=$!

attempt=0
while [ "$attempt" -lt 60 ]; do
  if ! kill -0 "$HUB_PID" 2>/dev/null; then
    echo "StreamWorks encerrou antes do backend ficar pronto" >&2
    cat "$LOG_FILE" >&2
    exit 1
  fi

  if curl --fail --silent --show-error \
    --max-time 2 \
    --output "$STATE_FILE" \
    http://127.0.0.1:8472/api/state 2>/dev/null &&
    grep -Eq '"ok"[[:space:]]*:[[:space:]]*true' "$STATE_FILE"; then
    BACKEND_READY=1
    break
  fi

  attempt=$((attempt + 1))
  sleep 1
done

if [ "$BACKEND_READY" -ne 1 ]; then
  echo "timeout aguardando o backend do AppImage" >&2
  cat "$LOG_FILE" >&2
  exit 1
fi

echo "smoke Linux aprovado: AppImage iniciou o backend portátil"
cleanup
trap - EXIT HUP INT TERM
