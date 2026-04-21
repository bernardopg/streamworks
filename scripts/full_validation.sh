#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/logs"
RUN_ID="$(date +%Y%m%d-%H%M%S)"
LOG_FILE="$LOG_DIR/full-validation-$RUN_ID.log"
LOCK_DIR="/tmp/iptv-full-validation.lock"

WORKERS="${IPTV_FULL_VALIDATION_WORKERS:-8}"
TIMEOUT="${IPTV_FULL_VALIDATION_TIMEOUT:-12}"
INPUT="${IPTV_FULL_VALIDATION_INPUT:-$ROOT/playlists/current/normalized.m3u}"
PROGRESS_EVERY="${IPTV_FULL_VALIDATION_PROGRESS_EVERY:-50}"

usage() {
  cat <<EOF
Uso: $(basename "$0") [--workers N] [--timeout N] [--input FILE] [--progress-every N]

Executa validacao completa da playlist atual, sem limite de entradas, e depois
regenera perfis, dashboard e arquivo de historico.

Variaveis equivalentes:
  IPTV_FULL_VALIDATION_WORKERS=$WORKERS
  IPTV_FULL_VALIDATION_TIMEOUT=$TIMEOUT
  IPTV_FULL_VALIDATION_INPUT=$INPUT
  IPTV_FULL_VALIDATION_PROGRESS_EVERY=$PROGRESS_EVERY

Log:
  $LOG_FILE
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --workers)
      WORKERS="${2:?valor ausente para --workers}"
      shift 2
      ;;
    --timeout)
      TIMEOUT="${2:?valor ausente para --timeout}"
      shift 2
      ;;
    --input)
      INPUT="${2:?valor ausente para --input}"
      shift 2
      ;;
    --progress-every)
      PROGRESS_EVERY="${2:?valor ausente para --progress-every}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opcao desconhecida: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

mkdir -p "$LOG_DIR"

if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "Ja existe uma validacao completa rodando: $LOCK_DIR" >&2
  exit 1
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT

if [[ ! -f "$INPUT" ]]; then
  echo "Playlist de entrada nao encontrada: $INPUT" >&2
  echo "Rode primeiro: ./iptv-manager.sh update" >&2
  exit 1
fi

{
  echo "== IPTV full validation =="
  echo "started_at=$(date -Iseconds)"
  echo "root=$ROOT"
  echo "input=$INPUT"
  echo "workers=$WORKERS"
  echo "timeout=$TIMEOUT"
  echo "progress_every=$PROGRESS_EVERY"
  echo

  echo "== validate =="
  python3 "$ROOT/src/iptv_pipeline.py" validate \
    --input "$INPUT" \
    --workers "$WORKERS" \
    --timeout "$TIMEOUT" \
    --limit 0 \
    --progress-every "$PROGRESS_EVERY"

  echo
  echo "== profiles =="
  python3 "$ROOT/src/iptv_pipeline.py" profiles

  echo
  echo "== dashboard =="
  python3 "$ROOT/src/iptv_pipeline.py" dashboard

  echo
  echo "== archive =="
  python3 "$ROOT/src/iptv_pipeline.py" archive

  echo
  echo "finished_at=$(date -Iseconds)"
} 2>&1 | tee "$LOG_FILE"

echo
echo "Validacao completa finalizada."
echo "Log: $LOG_FILE"
echo "Playlist funcional: $ROOT/playlists/current/functional.m3u"
