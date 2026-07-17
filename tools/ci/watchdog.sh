#!/usr/bin/env bash
# Watchdog do pipeline StreamWorks — roda no droplet via cron (06:30 Berlim,
# ~4h30 após o início do pipeline). Alerta no Telegram quando algo está errado;
# silencioso quando tudo ok (sem spam).
#
# Checagens:
#   1. Pipeline de hoje rodou e terminou com "status: ok"?
#   2. Disco acima de 80%?
#   3. Queda brusca (>30%) no número de streams funcionais vs última medição?
#   4. Alguma fonte mudou de estado (ativa quebrou / quarentena reviveu)?
#
# Histórico de contagens fica em logs/functional_count.history (1 linha/dia).

set -euo pipefail
export TZ="${STREAMWORKS_PIPELINE_TZ:-Europe/Berlin}"

ROOT="/opt/streamworks"
NOTIFY="${ROOT}/tools/ci/notify_telegram.sh"
DATE="$(date +%Y-%m-%d)"
LOG_FILE="${ROOT}/logs/pipeline-${DATE}.log"
FUNCTIONAL="${ROOT}/playlists/current/functional.m3u"
HISTORY="${ROOT}/logs/functional_count.history"

ALERTS=""
add_alert() {
  ALERTS="${ALERTS}• $1
"
}

# ── 1. Pipeline de hoje ─────────────────────────────────────────────────────
if [ ! -f "$LOG_FILE" ]; then
  add_alert "Pipeline de hoje NÃO rodou (sem log pipeline-${DATE}.log)."
elif ! tail -5 "$LOG_FILE" | grep -q "status: ok"; then
  if pgrep -f run_pipeline_remote.sh >/dev/null; then
    add_alert "Pipeline ainda em execução às $(date +%H:%M) — mais de 4h, investigar."
  else
    add_alert "Pipeline de hoje terminou SEM 'status: ok'. Veja o log."
  fi
fi

# ── 2. Disco ────────────────────────────────────────────────────────────────
DISK_PCT="$(df / --output=pcent | tail -1 | tr -dc '0-9')"
if [ "$DISK_PCT" -ge 80 ]; then
  add_alert "Disco em ${DISK_PCT}% de uso."
fi

# ── 3. Queda de streams funcionais ──────────────────────────────────────────
if [ -f "$FUNCTIONAL" ]; then
  COUNT="$(grep -c '^#EXTINF' "$FUNCTIONAL" || true)"
  COUNT="${COUNT:-0}"
  LAST=""
  if [ -f "$HISTORY" ]; then
    LAST="$(tail -1 "$HISTORY" | awk '{print $2}')"
  fi
  if [ -n "${LAST:-}" ] && [ "$LAST" -gt 0 ] && [ "$COUNT" -lt $((LAST * 70 / 100)) ]; then
    add_alert "Streams funcionais caíram de ${LAST} para ${COUNT} (-$(( (LAST - COUNT) * 100 / LAST ))%). Fonte pode ter quebrado."
  fi
  # 1 linha por dia mesmo com execuções manuais extras
  if ! grep -q "^${DATE} " "$HISTORY" 2>/dev/null; then
    echo "${DATE} ${COUNT}" >> "$HISTORY"
  fi
else
  add_alert "Playlist funcional não existe (${FUNCTIONAL})."
fi

# ── 4. Fontes (transições; silencioso quando nada mudou) ───────────────────
# Não esconda erros do próprio vigia: sem isso uma falha de script parecia um
# watchdog saudável e nenhuma fonte era efetivamente observada.
if SOURCE_ALERTS="$("${ROOT}/.venv/bin/python" "${ROOT}/tools/ci/check_sources.py" 2>&1)"; then
  :
else
  SOURCE_ALERTS="$(printf '%s' "$SOURCE_ALERTS" | tail -n 1)"
  add_alert "Vigia de fontes falhou: ${SOURCE_ALERTS:-sem detalhe}."
  SOURCE_ALERTS=""
fi
if [ -n "$SOURCE_ALERTS" ]; then
  while IFS= read -r line; do
    [ -n "$line" ] && add_alert "$line"
  done <<EOF_SOURCES
$SOURCE_ALERTS
EOF_SOURCES
fi

# ── Notificação ─────────────────────────────────────────────────────────────
if [ -n "$ALERTS" ]; then
  "$NOTIFY" --warn "Watchdog" "$ALERTS" || true
  # Anexa o log de hoje se existir e o problema for do pipeline
  if [ -f "$LOG_FILE" ] && ! tail -5 "$LOG_FILE" | grep -q "status: ok"; then
    "$NOTIFY" --file "$LOG_FILE" || true
  fi
  echo "$(date '+%F %T') alertas enviados: $(printf '%s' "$ALERTS" | grep -c '^•')"
else
  echo "$(date '+%F %T') ok (functional=${COUNT:-?}, disk=${DISK_PCT}%)"
fi
