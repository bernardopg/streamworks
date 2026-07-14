#!/usr/bin/env bash
# Orquestrador do pipeline StreamWorks para execução na DigitalOcean.
#
# Roda o fluxo completo (daily: discover→fetch→merge→normalize→validate→
# profiles→dashboard→archive) usando o preset overnight, captura métricas e
# notifica via Telegram no fim (sucesso ou erro).
#
# Uso:
#   run_pipeline_remote.sh                 # preset overnight (padrão)
#   run_pipeline_remote.sh --preset fast   # outro preset
#   run_pipeline_remote.sh --no-notify     # sem Telegram (debug)
#
# Variáveis de ambiente (lidas de /opt/streamworks/.env):
#   STREAMWORKS_PIPELINE_PRESET  overnight | moderate | fast | ... (default: overnight)
#   TELEGRAM_BOT_TOKEN           token do bot
#   TELEGRAM_CHAT_ID             chat id de destino

set -euo pipefail

# ── Configuração ────────────────────────────────────────────────────────────
ROOT="/opt/streamworks"
VENV="${ROOT}/.venv"
ENV_FILE="${ROOT}/.env"
LOG_DIR="${ROOT}/logs"
DATE="$(date +%Y-%m-%d)"
LOG_FILE="${LOG_DIR}/pipeline-${DATE}.log"
START_EPOCH="$(date +%s)"
PIPELINE_LOCK="/run/lock/streamworks-pipeline.lock"

PRESET="${STREAMWORKS_PIPELINE_PRESET:-overnight}"
NOTIFY="yes"

# Parse de argumentos
while [ $# -gt 0 ]; do
  case "$1" in
    --preset) PRESET="$2"; shift 2;;
    --no-notify) NOTIFY="no"; shift;;
    *) echo "argumento desconhecido: $1" >&2; exit 2;;
  esac
done

mkdir -p "$LOG_DIR"

# O mesmo lock é usado pela validação exaustiva. Execuções de cron, bot e
# manuais nunca podem disputar o cache SQLite nem publicar playlists ao mesmo
# tempo.
exec 9>"$PIPELINE_LOCK"
if ! flock -n 9; then
  echo "$(date '+%F %T %Z') pipeline ignorado: outra execução está ativa ($PIPELINE_LOCK)" \
    | tee -a "$LOG_FILE"
  exit 75
fi

# Carrega .env
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

# Shell + Python do venv
export STREAMWORKS_ROOT="$ROOT"
export PYTHONPATH="${ROOT}/src:${PYTHONPATH:-}"
PYTHON="${VENV}/bin/python"
NOTIFY_SCRIPT="${ROOT}/tools/ci/notify_telegram.sh"

notificar() {
  [ "$NOTIFY" = "yes" ] || return 0
  [ -x "$NOTIFY_SCRIPT" ] || return 0
  "$NOTIFY_SCRIPT" "$@" || true
}

elapsed() {
  local end
  end="$(date +%s)"
  local secs=$((end - START_EPOCH))
  printf '%dh%02dm' $((secs / 3600)) $(((secs % 3600) / 60))
}

# ── Header do log ───────────────────────────────────────────────────────────
{
  echo "=============================================="
  echo "StreamWorks Pipeline — ${DATE}"
  echo "preset: ${PRESET}"
  echo "início: $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "host:   $(hostname) ($(curl -s --max-time 5 ifconfig.me 2>/dev/null || echo '?'))"
  echo "=============================================="
} | tee -a "$LOG_FILE"

notificar --info "Pipeline iniciado 🚀" "Data: *${DATE}*
Preset: \`${PRESET}\`
Você será avisado ao concluir."

# ── Execução do pipeline ────────────────────────────────────────────────────
PIPELINE_STATUS="ok"
ERROR_DETAIL=""

run_stage() {
  local stage_name="$1"; shift
  local stage_start
  stage_start="$(date +%s)"
  echo "" | tee -a "$LOG_FILE"
  echo "── [${stage_name}] $(date '+%H:%M:%S') ──" | tee -a "$LOG_FILE"
  if "$@" >>"$LOG_FILE" 2>&1; then
    local stage_end
    stage_end="$(date +%s)"
    local dur=$((stage_end - stage_start))
    echo "✅ ${stage_name} concluído em ${dur}s" | tee -a "$LOG_FILE"
  else
    local rc=$?
    echo "❌ ${stage_name} FALHOU (exit ${rc})" | tee -a "$LOG_FILE"
    PIPELINE_STATUS="failed"
    if [ -n "$ERROR_DETAIL" ]; then
      ERROR_DETAIL="${ERROR_DETAIL}
Etapa '${stage_name}' também falhou (exit ${rc})."
    else
      ERROR_DETAIL="Etapa '${stage_name}' falhou (exit ${rc}). Veja o log anexo."
    fi
    return $rc
  fi
}

# Fluxo principal: update (fetch→merge→normalize→profiles→dashboard) + validate.
# O discovery (crawl de seeds) é separado e roda semanalmente — não pesa na
# validação diária.
# Sábado = dia de discover (descobrir novas fontes). Demais dias = só update.
TODAY_DOW="$(date +%u)"  # 1=Seg ... 7=Dom
if [ "$TODAY_DOW" = "6" ]; then
  run_stage "discover" "$PYTHON" "$ROOT/streamworks" cli discover || true
fi

run_stage "update"   "$PYTHON" "$ROOT/streamworks" cli update || true
run_stage "validate" "$PYTHON" "$ROOT/streamworks" cli validate --preset "$PRESET" || true
run_stage "profiles" "$PYTHON" "$ROOT/streamworks" cli profiles || true
run_stage "dashboard" "$PYTHON" "$ROOT/streamworks" cli dashboard || true

# ── Coleta de métricas ─────────────────────────────────────────────────────
FUNCTIONAL_COUNT=""
TOTAL_COUNT=""
REPORT_TODAY="${ROOT}/data/reports/${DATE}"

if [ -f "${REPORT_TODAY}/ranking.csv" ]; then
  TOTAL_COUNT="$(tail -n +2 "${REPORT_TODAY}/ranking.csv" | wc -l)"
fi

FUNCTIONAL_PLAYLIST="${ROOT}/playlists/current/functional.m3u"
if [ -f "$FUNCTIONAL_PLAYLIST" ]; then
  # Cada canal = 1 linha #EXTINF + 1 URL; contamos as EXTINF
  FUNCTIONAL_COUNT="$(grep -c '^#EXTINF' "$FUNCTIONAL_PLAYLIST" 2>/dev/null || echo 0)"
fi

DURATION="$(elapsed)"
LOG_SIZE="$(du -h "$LOG_FILE" | cut -f1)"

# ── Notificação final ───────────────────────────────────────────────────────
if [ "$PIPELINE_STATUS" = "ok" ]; then
  SUCCESS_RATE=""
  if [ -n "$FUNCTIONAL_COUNT" ] && [ -n "$TOTAL_COUNT" ] && [ "$TOTAL_COUNT" -gt 0 ] 2>/dev/null; then
    SUCCESS_RATE="$(python3 -c "print(f'{${FUNCTIONAL_COUNT}/${TOTAL_COUNT}*100:.1f}%')")"
  fi

  BODY="⏱️ Duração: *${DURATION}*
📋 Validadas: ${FUNCTIONAL_COUNT:-?} streams funcionais"
  [ -n "$SUCCESS_RATE" ] && BODY="${BODY}
📊 Taxa: ${SUCCESS_RATE}"
  BODY="${BODY}
📁 Log: ${LOG_SIZE}"

  notificar --success "Pipeline concluído!" "$BODY"
else
  notificar --error "Pipeline FALHOU" "Duração: *${DURATION}*
${ERROR_DETAIL}

Veja o log completo."
fi

# Envia o log como anexo (se não for grande demais — Telegram aceita até 50MB)
if [ "$NOTIFY" = "yes" ] && [ -n "${LOG_SIZE:-}" ]; then
  LOG_BYTES="$(stat -c%s "$LOG_FILE" 2>/dev/null || echo 0)"
  if [ "$LOG_BYTES" -lt 10485760 ]; then  # < 10MB
    notificar --file "$LOG_FILE" || true
  fi
fi

echo "" | tee -a "$LOG_FILE"
echo "==============================================" | tee -a "$LOG_FILE"
echo "fim: $(date '+%Y-%m-%d %H:%M:%S %Z') | status: ${PIPELINE_STATUS} | duração: ${DURATION}" | tee -a "$LOG_FILE"

[ "$PIPELINE_STATUS" = "ok" ]
