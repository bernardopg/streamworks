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
ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
ENV_FILE="${ROOT}/.env"

# Carrega a configuração antes de calcular fuso, data e preset. Assim o
# arquivo privado pode ajustar a operação sem alterar o script versionado.
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

# O cron do droplet usa Europe/Berlin. Fixar a zona aqui evita que a data
# exibida no Telegram dependa de uma eventual alteração da zona do sistema.
PIPELINE_TZ="${STREAMWORKS_PIPELINE_TZ:-Europe/Berlin}"
now() {
  TZ="$PIPELINE_TZ" date "$@"
}

VENV="${ROOT}/.venv"
LOG_DIR="${ROOT}/logs"
DATE="$(now +%Y-%m-%d)"
LOG_FILE="${LOG_DIR}/pipeline-${DATE}.log"
START_EPOCH="$(date +%s)"
STARTED_AT="$(now '+%Y-%m-%d %H:%M %Z')"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"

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
  echo "início: $(now '+%Y-%m-%d %H:%M:%S %Z')"
  echo "host:   $(hostname) ($(curl -s --max-time 5 ifconfig.me 2>/dev/null || echo '?'))"
  echo "=============================================="
} | tee -a "$LOG_FILE"

notificar --info "Pipeline iniciado 🚀" "Data de referência: *${DATE}* (${PIPELINE_TZ})
Início: \`${STARTED_AT}\`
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
  echo "── [${stage_name}] $(now '+%H:%M:%S') ──" | tee -a "$LOG_FILE"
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

# Um único ``daily`` mantém fetch, merge, normalize, validate, perfis e
# dashboard no mesmo run_id e publica snapshot/current.json atomicamente. Os
# estágios separados não conseguiam produzir essa geração consistente.
# Sábado inclui descoberta; a execução intradiária só reaproveita fontes já
# conhecidas e evita crawler duplicado.
TODAY_DOW="$(now +%u)"  # 1=Seg ... 7=Dom
DAILY_ARGS=(cli daily --preset "$PRESET")
if [ "$TODAY_DOW" != "6" ]; then
  DAILY_ARGS+=(--no-discover)
fi
run_stage "daily" "$PYTHON" "$ROOT/streamworks" "${DAILY_ARGS[@]}" || true

# ── Coleta de métricas ─────────────────────────────────────────────────────
FUNCTIONAL_COUNT=""
TESTED_COUNT=""
SUCCESS_RATE=""
REPORT_TODAY="${ROOT}/data/reports/${DATE}"

FUNCTIONAL_PLAYLIST="${ROOT}/playlists/current/functional.m3u"
if [ -f "$FUNCTIONAL_PLAYLIST" ]; then
  # Cada canal = 1 linha #EXTINF + 1 URL; contamos as EXTINF
  FUNCTIONAL_COUNT="$(grep -c '^#EXTINF' "$FUNCTIONAL_PLAYLIST" 2>/dev/null || echo 0)"
fi

# ranking.csv possui uma linha por *fonte*, não por stream. A taxa deve usar
# validation.json, que guarda os totais da mesma rodada de validação.
VALIDATION_REPORT="${REPORT_TODAY}/validation.json"
if [ -f "$VALIDATION_REPORT" ]; then
  mapfile -t VALIDATION_METRICS < <(
    "$PYTHON" - "$VALIDATION_REPORT" <<'PY'
import json
import sys

try:
    report = json.load(open(sys.argv[1], encoding="utf-8"))
    total = int(report["total_checked"])
    valid = int(report["valid"])
    if total <= 0 or valid < 0 or valid > total:
        raise ValueError("totais de validação inválidos")
except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
    print(f"métricas de validação indisponíveis: {exc}", file=sys.stderr)
    sys.exit(1)

print(total)
print(valid)
print(f"{valid / total * 100:.1f}%")
PY
  ) || true

  if [ "${#VALIDATION_METRICS[@]}" -eq 3 ]; then
    TESTED_COUNT="${VALIDATION_METRICS[0]}"
    FUNCTIONAL_COUNT="${VALIDATION_METRICS[1]}"
    SUCCESS_RATE="${VALIDATION_METRICS[2]}"
  fi
fi

DURATION="$(elapsed)"
LOG_SIZE="$(du -h "$LOG_FILE" | cut -f1)"

# ── Notificação final ───────────────────────────────────────────────────────
if [ "$PIPELINE_STATUS" = "ok" ]; then
  BODY="⏱️ Duração: *${DURATION}*"
  [ -n "$TESTED_COUNT" ] && BODY="${BODY}
📋 Testadas: *${TESTED_COUNT}* streams"
  BODY="${BODY}
✅ Funcionais: *${FUNCTIONAL_COUNT:-?}* streams"
  [ -n "$SUCCESS_RATE" ] && BODY="${BODY}
📊 Taxa de sucesso: *${SUCCESS_RATE}*"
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
echo "fim: $(now '+%Y-%m-%d %H:%M:%S %Z') | status: ${PIPELINE_STATUS} | duração: ${DURATION}" | tee -a "$LOG_FILE"

[ "$PIPELINE_STATUS" = "ok" ]
