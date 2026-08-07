#!/usr/bin/env bash
# Validação exaustiva do catálogo no droplet.
#
# Diferenças para o pipeline diário:
# - cria um cache SQLite novo, preservando o anterior em data/backups/;
# - testa todas as URLs ativamente com ffmpeg (sem preflight curto);
# - desativa o prefilter coletivo por host;
# - usa o preset overnight (8 workers, timeout de 60s);
# - compartilha lock com cron, bot e pipeline diário.

set -euo pipefail

ROOT="/opt/streamworks"
VENV="${ROOT}/.venv"
ENV_FILE="${ROOT}/.env"
LOG_DIR="${ROOT}/logs"
BACKUP_DIR="${ROOT}/data/backups"
CACHE="${ROOT}/data/validation_cache.db"
RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUNNER_LOG="${LOG_DIR}/full-validation-runner-${RUN_ID}.log"
PIPELINE_LOCK="/run/lock/streamworks-pipeline.lock"
NOTIFY_SCRIPT="${ROOT}/tools/ci/notify_telegram.sh"

mkdir -p "$LOG_DIR" "$BACKUP_DIR"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

notificar() {
  [ -x "$NOTIFY_SCRIPT" ] || return 0
  "$NOTIFY_SCRIPT" "$@" || true
}

# C3: job semanal — pular por causa da cauda do daily custava sete dias e ainda
# fazia o watchdog alertar falta de frescor durante a semana inteira. Espera o
# lock; com duração medida de ~3h09, mesmo um início tardio termina bem antes
# da janela das 14:00.
LOCK_WAIT="${STREAMWORKS_FULL_LOCK_WAIT:-7200}"
exec 9>"$PIPELINE_LOCK"
lock_started="$(date +%s)"
if ! flock -w "$LOCK_WAIT" 9; then
  message="Full-validation não iniciou: ${PIPELINE_LOCK} ocupado por mais de ${LOCK_WAIT}s."
  echo "$(date '+%F %T %Z') $message" | tee -a "$RUNNER_LOG"
  notificar --warn "Full-validation adiada" "$message"
  exit 75
fi
echo "$(date '+%F %T %Z') lock adquirido waited=$(( $(date +%s) - lock_started ))s" \
  | tee -a "$RUNNER_LOG"

backup_cache="${BACKUP_DIR}/validation_cache-pre-full-${RUN_ID}.db"
if [ -f "$CACHE" ]; then
  "${VENV}/bin/python" - "$CACHE" "$backup_cache" <<'PY'
import sqlite3
import sys

source = sqlite3.connect(sys.argv[1])
target = sqlite3.connect(sys.argv[2])
with target:
    source.backup(target)
target.close()
source.close()
PY
  gzip -f "$backup_cache"
  rm -f "$CACHE" "${CACHE}-wal" "${CACHE}-shm"
fi

# Máxima cobertura: sem cache anterior, sem preflight HTTP de apenas 4s e sem
# invalidar em massa um host a partir de amostra. O ffmpeg testa cada stream.
export IPTV_HTTP_PREFLIGHT=0
export IPTV_ACTIVE_PROBE=1
export IPTV_HOST_PREFILTER=0
export STREAMWORKS_ROOT="$ROOT"
export PYTHONPATH="${ROOT}/src:${PYTHONPATH:-}"

started="$(date +%s)"
notificar --info "Full-validation overnight iniciada" \
  "Todas as URLs serão testadas ativamente. O cache anterior foi preservado."

set +e
"${VENV}/bin/python" "$ROOT/streamworks" cli full-validation \
  --preset overnight --progress-every 50 >>"$RUNNER_LOG" 2>&1
rc=$?
set -e

elapsed=$(( $(date +%s) - started ))
duration="$(printf '%dh%02dm' $((elapsed / 3600)) $(((elapsed % 3600) / 60)))"

if [ "$rc" -eq 0 ]; then
  count="$(grep -c '^#EXTINF' "${ROOT}/playlists/current/functional.m3u" 2>/dev/null || echo 0)"
  notificar --success "Full-validation concluída" \
    "Duração: *${duration}*\nStreams funcionais: *${count}*"
  echo "$(date '+%F %T %Z') sucesso duration=${duration} functional=${count}" \
    | tee -a "$RUNNER_LOG"
else
  failed_cache="${BACKUP_DIR}/validation_cache-failed-${RUN_ID}.db"
  if [ -f "$CACHE" ]; then
    mv "$CACHE" "$failed_cache"
  fi
  rm -f "${CACHE}-wal" "${CACHE}-shm"
  if [ -f "${backup_cache}.gz" ]; then
    gzip -cd "${backup_cache}.gz" > "$CACHE"
  fi
  notificar --error "Full-validation falhou" \
    "Exit: ${rc}\nDuração: ${duration}\nO cache anterior foi restaurado."
  echo "$(date '+%F %T %Z') falha rc=${rc} duration=${duration}; cache restaurado" \
    | tee -a "$RUNNER_LOG"
fi

if [ -f "$RUNNER_LOG" ] && [ "$(stat -c%s "$RUNNER_LOG")" -lt 10485760 ]; then
  notificar --file "$RUNNER_LOG"
fi

exit "$rc"
