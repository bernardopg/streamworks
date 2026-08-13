#!/usr/bin/env bash
# Watchdog do pipeline StreamWorks — roda no droplet às 09:00 e 21:00 Berlim,
# depois das duas janelas diárias. Alerta no Telegram quando algo está errado;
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
CHECK_TIMEOUT="${STREAMWORKS_WATCHDOG_CHECK_TIMEOUT:-120}"
SOURCE_CHECK_TIMEOUT="${STREAMWORKS_WATCHDOG_SOURCE_TIMEOUT:-420}"

ALERTS=""
add_alert() {
  ALERTS="${ALERTS}• $1
"
}

latest_full_success() {
  # O runner escreve o marcador apenas depois de o `daily` fazer o cutover
  # atômico. Ordenar por mtime também tolera logs antigos retidos no droplet.
  local candidate
  while IFS= read -r candidate; do
    if grep -q 'sucesso duration=' "$candidate"; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done < <(find "${ROOT}/logs" -maxdepth 1 -type f \
    -name 'full-validation-runner-*.log' -printf '%T@ %p\n' 2>/dev/null \
    | sort -nr | cut -d' ' -f2-)
  return 0
}

# Uma full-validation também publica um snapshot completo pelo `daily`, mas seu
# log é próprio. Ela substitui o daily somente se concluiu hoje e depois do
# último pipeline.log: assim não escondemos uma falha de daily posterior.
FULL_SUCCESS_LOG="$(latest_full_success)"
PIPELINE_LOG_MTIME=0
[ -f "$LOG_FILE" ] && PIPELINE_LOG_MTIME="$(stat -c %Y "$LOG_FILE")"
FULL_COMPLETES_TODAY=0
if [ -n "$FULL_SUCCESS_LOG" ]; then
  FULL_LOG_MTIME="$(stat -c %Y "$FULL_SUCCESS_LOG")"
  if [ "$(date -d "@${FULL_LOG_MTIME}" +%F)" = "$DATE" ] \
    && [ "$FULL_LOG_MTIME" -ge "$PIPELINE_LOG_MTIME" ]; then
    FULL_COMPLETES_TODAY=1
  fi
fi

# ── 1. Pipeline de hoje ─────────────────────────────────────────────────────
if [ -f "$LOG_FILE" ] \
  && grep 'fim: .*status:' "$LOG_FILE" | tail -1 | grep -q "status: ok"; then
  : # daily normal terminou com publicação saudável
elif [ "$FULL_COMPLETES_TODAY" -eq 1 ]; then
  : # full-validation saudável publicou depois do último pipeline.log
elif pgrep -f run_pipeline_remote.sh >/dev/null \
  || pgrep -f run_full_validation_remote.sh >/dev/null; then
  add_alert "Pipeline ainda em execução na janela das $(date +%H:%M); acompanhe duração e progresso."
elif [ ! -f "$LOG_FILE" ]; then
  add_alert "Pipeline de hoje NÃO rodou (sem log pipeline-${DATE}.log)."
else
  add_alert "Pipeline de hoje terminou SEM 'status: ok'. Veja o log."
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
    LAST="$(tail -1 "$HISTORY" | awk '{print $NF}')"
  fi
  DROP_THRESHOLD="${IPTV_WATCHDOG_DROP_PCT:-15}"
  KEEP_PCT=$((100 - DROP_THRESHOLD))
  if [ -n "${LAST:-}" ] && [ "$LAST" -gt 0 ] && [ "$COUNT" -lt $((LAST * KEEP_PCT / 100)) ]; then
    add_alert "Streams funcionais caíram de ${LAST} para ${COUNT} (-$(( (LAST - COUNT) * 100 / LAST ))%). Fonte pode ter quebrado."
  fi
  # Uma linha por publicação distinta; mantém compatibilidade com o formato
  # legado de duas colunas e captura as duas rodadas diárias.
  if [ "${LAST:-}" != "$COUNT" ]; then
    echo "$(date -Is) ${COUNT}" >> "$HISTORY"
  fi
else
  add_alert "Playlist funcional não existe (${FUNCTIONAL})."
fi

# ── 3c. Saúde comparativa robusta (mediana das últimas execuções) ─────────
if PERFORMANCE_ALERTS="$(timeout "$CHECK_TIMEOUT" ${ROOT}/.venv/bin/python \
  ${ROOT}/tools/ci/check_performance.py 2>&1)"; then
  while IFS= read -r line; do
    [ -n "$line" ] && add_alert "$line"
  done <<EOF_PERFORMANCE
$PERFORMANCE_ALERTS
EOF_PERFORMANCE
else
  add_alert "Vigia comparativo falhou: $(printf '%s' "$PERFORMANCE_ALERTS" | tail -n 1)."
fi

# ── 3b. Concentração por host (queda de um host grande some no total) ──────
if HOST_ALERTS="$(PYTHONPATH="${ROOT}/src" timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" -c '
from iptv_pipeline import host_concentration_alerts
for alert in host_concentration_alerts():
    print(alert)
' 2>&1)"; then
  while IFS= read -r line; do
    [ -n "$line" ] && add_alert "$line"
  done <<EOF_HOSTS
$HOST_ALERTS
EOF_HOSTS
else
  add_alert "Vigia de concentração por host falhou: $(printf '%s' "$HOST_ALERTS" | tail -n 1)."
fi

# ── 4. Fontes (transições; silencioso quando nada mudou) ───────────────────
# Não esconda erros do próprio vigia: sem isso uma falha de script parecia um
# watchdog saudável e nenhuma fonte era efetivamente observada.
if SOURCE_ALERTS="$(timeout "$SOURCE_CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" "${ROOT}/tools/ci/check_sources.py" 2>&1)"; then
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

# ── 4b. Orçamento do snapshot publicado (M3-SIZE-BUDGET) ───────────────────
# O cliente Android recusa acima de 64 MiB. Sem medir do lado produtor, o
# catálogo cresce até o dia em que todo dispositivo para de sincronizar de uma
# vez — e o run que estourou já foi publicado.
if SNAPSHOT_BUDGET="$(timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" \
  "${ROOT}/tools/check_snapshot_budget.py" 2>&1)"; then
  case "$SNAPSHOT_BUDGET" in
    *"zona de aviso"*) add_alert "$SNAPSHOT_BUDGET" ;;
  esac
else
  add_alert "$(printf '%s' "$SNAPSHOT_BUDGET" | tail -n 1)"
fi

# ── 4c. Frescor da full-validation e orçamento do catálogo ─────────────────
FULL_MAX_AGE_DAYS="${IPTV_FULL_VALIDATION_MAX_AGE_DAYS:-8}"
if [ -z "$FULL_SUCCESS_LOG" ]; then
  add_alert "Full-validation nunca concluiu com sucesso."
else
  FULL_AGE_SECONDS=$(( $(date +%s) - $(stat -c %Y "$FULL_SUCCESS_LOG") ))
  if [ "$FULL_AGE_SECONDS" -gt $((FULL_MAX_AGE_DAYS * 86400)) ]; then
    add_alert "Full-validation está há $((FULL_AGE_SECONDS / 86400)) dias sem sucesso (SLO: ${FULL_MAX_AGE_DAYS}d)."
  fi
fi

CATALOG_DB="${ROOT}/data/catalog.db"
CATALOG_WARN_BYTES="${IPTV_CATALOG_WARN_BYTES:-6442450944}"
if [ -f "$CATALOG_DB" ]; then
  CATALOG_BYTES="$(stat -c %s "$CATALOG_DB")"
  if [ "$CATALOG_BYTES" -ge "$CATALOG_WARN_BYTES" ]; then
    add_alert "catalog.db excedeu o orçamento: $((CATALOG_BYTES / 1024 / 1024)) MiB (limite $((CATALOG_WARN_BYTES / 1024 / 1024)) MiB)."
  fi
fi

# ── 5. Catálogo active com evidência quebrada (pipeline degrada p/ shadow) ──
if ! PYTHONPATH="${ROOT}/src" "${ROOT}/.venv/bin/python" -c '
import sys
from iptv_pipeline import catalog_active_status
status = catalog_active_status()
sys.exit(0 if status.get("ready") or status.get("reason") == "active_pointer_missing" else 1)
' 2>/dev/null; then
  add_alert "Catálogo: ponteiro active existe mas evidência está inválida — dailies operando como shadow."
fi

# ── 6. Dashboard compacto fresco e coerente com a playlist publicada ────────
if ! DASHBOARD_HEALTH="$(timeout "$CHECK_TIMEOUT" ${ROOT}/.venv/bin/python \
  ${ROOT}/tools/ci/publish_status.py --root ${ROOT} --check-dashboard 2>&1)"; then
  add_alert "Dashboard operacional inválido: ${DASHBOARD_HEALTH:-sem detalhe}."
fi

# ── Notificação ─────────────────────────────────────────────────────────────
if [ -n "$ALERTS" ]; then
  "$NOTIFY" --warn "Watchdog" "$ALERTS" || true
  # Anexa o log de hoje se existir e o problema for do pipeline
  if [ -f "$LOG_FILE" ] && ! grep 'fim: .*status:' "$LOG_FILE" | tail -1 | grep -q "status: ok"; then
    "$NOTIFY" --file "$LOG_FILE" || true
  fi
  echo "$(date '+%F %T') alertas enviados: $(printf '%s' "$ALERTS" | grep -c '^•')"
else
  echo "$(date '+%F %T') ok (functional=${COUNT:-?}, disk=${DISK_PCT}%)"
fi
