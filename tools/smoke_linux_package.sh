#!/bin/sh
set -eu

APPIMAGE=${1:?uso: smoke_linux_package.sh CAMINHO_DO_APPIMAGE}

if [ ! -x "$APPIMAGE" ]; then
  echo "AppImage ausente ou sem permissão de execução: $APPIMAGE" >&2
  exit 1
fi

for command_name in curl grep mktemp setsid sleep; do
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
CLEANUP_FAILED=0

cleanup() {
  # O AppImage cria Electron/zygotes e o backend como descendentes. Encerrar
  # só o PID do launcher deixa escritores vivos no profile e cria uma corrida
  # com rm -rf. O processo nasce em sessão própria para podermos fechar o grupo.
  set +e
  if [ -n "$HUB_PID" ] && kill -0 -- "-$HUB_PID" 2>/dev/null; then
    kill -TERM -- "-$HUB_PID" 2>/dev/null
    cleanup_attempt=0
    while kill -0 -- "-$HUB_PID" 2>/dev/null &&
      [ "$cleanup_attempt" -lt 20 ]; do
      cleanup_attempt=$((cleanup_attempt + 1))
      sleep 0.25
    done
    if kill -0 -- "-$HUB_PID" 2>/dev/null; then
      kill -KILL -- "-$HUB_PID" 2>/dev/null
    fi
    wait "$HUB_PID" 2>/dev/null || true
  fi

  cleanup_attempt=0
  while [ -e "$SMOKE_DIR" ] && [ "$cleanup_attempt" -lt 10 ]; do
    rm -rf "$SMOKE_DIR" 2>/dev/null
    cleanup_attempt=$((cleanup_attempt + 1))
    [ ! -e "$SMOKE_DIR" ] || sleep 0.2
  done
  if [ -e "$SMOKE_DIR" ]; then
    echo "não foi possível remover o diretório temporário do smoke: $SMOKE_DIR" >&2
    CLEANUP_FAILED=1
  fi
  set -e
  return 0
}
trap cleanup EXIT HUP INT TERM

mkdir -p "$PROFILE_DIR"
APPIMAGE_EXTRACT_AND_RUN=1 \
STREAMWORKS_CLOSE_TO_TRAY=0 \
  setsid "$APPIMAGE" \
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
[ "$CLEANUP_FAILED" -eq 0 ]
