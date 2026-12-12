#!/usr/bin/env bash
# Watchdog do pipeline StreamWorks — roda no contêiner scheduler do backend
# Docker local às 09:00 e 21:00 (America/Sao_Paulo); o daily único começa à
# 00:00. Alerta no Telegram quando algo está errado;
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

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
# Carrega a configuração ANTES de resolver fuso e data. Sem isso o watchdog
# calculava a data em outro fuso que os runners e, perto das 21h BRT, procurava
# o log do dia seguinte e alertava "pipeline não rodou" com o pipeline saudável.
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/load_env.sh"
streamworks_load_env "$ROOT"
export TZ="${STREAMWORKS_PIPELINE_TZ:-America/Sao_Paulo}"

NOTIFY="${ROOT}/tools/ci/notify_telegram.sh"
DATE="$(date +%Y-%m-%d)"
LOG_FILE="${ROOT}/logs/pipeline-${DATE}.log"
FUNCTIONAL="${ROOT}/playlists/current/functional.m3u"
HISTORY="${ROOT}/logs/functional_count.history"
CHECK_TIMEOUT="${STREAMWORKS_WATCHDOG_CHECK_TIMEOUT:-120}"
SOURCE_CHECK_TIMEOUT="${STREAMWORKS_WATCHDOG_SOURCE_TIMEOUT:-420}"

# Severidades separadas: apenas `critical` e `warning` são acionáveis e entram
# na contagem. `recovery`/`info` viram contexto, para que uma mensagem não
# afirme "3 pontos requerem atenção" quando dois deles são meramente
# informativos ou já se auto-resolveram.
CRITICAL_ALERTS=""
WARNING_ALERTS=""
RECOVERY_NOTES=""
INFO_NOTES=""

add_critical() {
  CRITICAL_ALERTS="${CRITICAL_ALERTS}• ❗ $1
"
}

add_warning() {
  WARNING_ALERTS="${WARNING_ALERTS}• ⚠️ $1
"
}

add_recovery() {
  RECOVERY_NOTES="${RECOVERY_NOTES}• ✅ $1
"
}

add_info() {
  INFO_NOTES="${INFO_NOTES}• ℹ️ $1
"
}

# Compatibilidade com as checagens existentes: sem classificação explícita, o
# evento é tratado como aviso acionável.
add_alert() {
  add_warning "$1"
}

# AUD-47: números da mensagem no formato pt-BR (37.803) pelo formatador único
# de src/iptv_number_format.py. Sem Python ou sem o módulo, sai o número cru:
# o alerta nunca se perde por causa da formatação.
fmt_int() {
  "${ROOT}/.venv/bin/python" "${ROOT}/src/iptv_number_format.py" int "$1" 2>/dev/null \
    || printf '%s\n' "$1"
}

# Linha de progresso das bibliotecas do pipeline ("[info] parse: ... 100,000
# entradas lidas...") chega pelo stderr dos vigias e não é alerta: com a
# playlist acima de 100 mil entradas ela virava um aviso em todo watchdog. O
# prefixo "<N>[" é a prioridade do journal na mesma linha.
is_progress_line() {
  case "$1" in
    "[info] "*|"[debug] "*|"<"[0-9]">["*) return 0 ;;
  esac
  return 1
}

# Filtra a saída de um vigia (stdin): só linhas não vazias e que não sejam
# progresso. AUD-46: o orçamento do snapshot e os "Vigia ... falhou" usavam a
# saída crua (ou o `tail -n 1` dela), e em 2026-12-10 o único ponto do
# watchdog foi a linha de progresso no lugar do veredito.
useful_lines() {
  local line
  while IFS= read -r line || [ -n "$line" ]; do
    [ -n "$line" ] || continue
    is_progress_line "$line" || printf '%s\n' "$line"
  done
}

# Última linha útil da saída de um vigia que falhou (o erro costuma vir no fim).
# Vazia quando o vigia só imprimiu progresso: quem chama usa `:-sem detalhe`,
# senão o ponto saía "Vigia comparativo falhou: ." (revisão do AUD-46).
last_useful_line() {
  printf '%s\n' "$1" | useful_lines | tail -n 1
}

add_classified() {
  local line="$1"
  is_progress_line "$line" && return 0
  # Fora de locale UTF-8, `${line,,}` só converte ASCII: "CRÍTICA" vira
  # "crÍtica". Até 2026-12 o cron rodava sem LANG e o alerta "Saúde do catálogo
  # CRÍTICA" saía como aviso; o padrão cobre as duas formas.
  case "${line,,}" in
    *recuperad*|*reviveu*|*restabelecid*|*"voltou ao normal"*) add_recovery "$line" ;;
    *crítica*|*crÍtica*|*critical*) add_critical "$line" ;;
    *informativ*|*aguardando*) add_info "$line" ;;
    *) add_warning "$line" ;;
  esac
}

latest_full_success() {
  # O runner escreve o marcador apenas depois de o `daily` fazer o cutover
  # atômico. Ordenar por mtime também tolera logs antigos retidos em logs/.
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
# A autoridade é o estado terminal estruturado por run_id; o log só entra como
# fallback em instalações que ainda não persistiram nenhum run-state.
RUN_STATE_DIR="${ROOT}/data/run-state"
DAILY_STATE_STATUS=""
DAILY_STATE_DATE=""
DAILY_STATE_UPDATED_EPOCH=""
if [ -f "${RUN_STATE_DIR}/latest-daily.json" ]; then
  read -r DAILY_STATE_STATUS DAILY_STATE_DATE DAILY_STATE_UPDATED_EPOCH < <(
    "${ROOT}/.venv/bin/python" - "${RUN_STATE_DIR}/latest-daily.json" <<'PY' 2>/dev/null || true
import json
import sys
from datetime import datetime

try:
    row = json.load(open(sys.argv[1], encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    raise SystemExit(0)

stamp = str(row.get("finished_at") or row.get("started_at") or "")
updated = str(row.get("updated_at") or row.get("started_at") or "")
try:
    day = datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d")
    updated_epoch = int(datetime.fromisoformat(updated).timestamp())
except ValueError:
    day = ""
    updated_epoch = 0
print(f"{row.get('status', '')} {day} {updated_epoch}")
PY
  )
fi

if [ "$DAILY_STATE_STATUS" = "completed" ] && [ "$DAILY_STATE_DATE" = "$DATE" ]; then
  : # execução diária terminou com sucesso hoje
elif [ "$DAILY_STATE_STATUS" = "running" ]; then
  RUNNING_STALE_SECONDS="${STREAMWORKS_WATCHDOG_RUNNING_STALE_SECONDS:-21600}"
  RUNNING_AGE=0
  [ -n "$DAILY_STATE_UPDATED_EPOCH" ] && RUNNING_AGE=$(( $(date +%s) - DAILY_STATE_UPDATED_EPOCH ))
  if pgrep -f run_pipeline_remote.sh >/dev/null || [ "$RUNNING_AGE" -lt "$RUNNING_STALE_SECONDS" ]; then
    add_info "Pipeline em execução na janela das $(date +%H:%M); aguardando estado terminal."
  else
    add_critical "Pipeline diário ficou preso em estado running sem atividade recente."
  fi
elif [ "$DAILY_STATE_STATUS" = "skipped" ] && [ "$DAILY_STATE_DATE" = "$DATE" ]; then
  add_info "Pipeline de hoje foi ignorado por lock/cooldown; nenhuma ação necessária."
elif [ "$DAILY_STATE_STATUS" = "failed" ] && [ "$DAILY_STATE_DATE" = "$DATE" ]; then
  add_critical "Pipeline de hoje terminou com falha (estado terminal registrado)."
elif [ -f "$LOG_FILE" ] \
  && grep -q "status: ok" <<<"$(grep 'fim: .*status:' "$LOG_FILE" | tail -1)"; then
  : # fallback legado: daily normal terminou com publicação saudável
elif [ "$FULL_COMPLETES_TODAY" -eq 1 ]; then
  add_recovery "Full-validation saudável publicou depois do último pipeline diário."
elif pgrep -f run_pipeline_remote.sh >/dev/null \
  || pgrep -f run_full_validation_remote.sh >/dev/null; then
  add_info "Pipeline ainda em execução na janela das $(date +%H:%M); acompanhe duração e progresso."
elif [ ! -f "$LOG_FILE" ]; then
  add_critical "Pipeline de hoje NÃO rodou (sem log pipeline-${DATE}.log)."
else
  add_critical "Pipeline de hoje terminou SEM 'status: ok'. Veja o log."
fi

# ── 2. Disco ────────────────────────────────────────────────────────────────
DISK_PCT="$(df / --output=pcent | tail -1 | tr -dc '0-9')"
if [ "$DISK_PCT" -ge 95 ]; then
  add_critical "Disco em ${DISK_PCT}% de uso."
elif [ "$DISK_PCT" -ge 80 ]; then
  add_warning "Disco em ${DISK_PCT}% de uso."
fi

# ── 3. Queda de streams funcionais ──────────────────────────────────────────
# A queda contra a última medição só vira alerta quando a saúde comparativa
# (3c, mediana das últimas execuções) está indisponível. Com as duas ativas, a
# mesma queda gerava dois alertas com números diferentes (functional.m3u vs.
# válidos) e limiares diferentes.
# Exceção: queda crítica (>=30%) da playlist publicada sempre alerta. A
# mediana do 3c acompanha uma degradação que já dura alguns runs: em
# 2026-11-26 a playlist caiu de 37.803 para 11.100 streams e o 3c, comparando
# com dailies já degradados, viu só -3,1%.
DROP_ALERT=""
DROP_CONTEXT=""
DROP_SEVERITY=""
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
    DROP_PCT=$(( (LAST - COUNT) * 100 / LAST ))
    LAST_LABEL="$(fmt_int "$LAST")"
    COUNT_LABEL="$(fmt_int "$COUNT")"
    DROP_ALERT="Streams funcionais caíram de ${LAST_LABEL} para ${COUNT_LABEL} (-${DROP_PCT}%). Fonte pode ter quebrado."
    DROP_CONTEXT="Streams funcionais caíram de ${LAST_LABEL} para ${COUNT_LABEL} (-${DROP_PCT}%), acompanhando a mudança de fontes; baseline nova em formação"
    DROP_SEVERITY="warning"
    [ "$DROP_PCT" -ge 30 ] && DROP_SEVERITY="critical"
  fi
  # Uma linha por publicação distinta; mantém compatibilidade com o formato
  # legado de duas colunas e captura as duas rodadas diárias.
  if [ "${LAST:-}" != "$COUNT" ]; then
    echo "$(date -Is) ${COUNT}" >> "$HISTORY"
  fi
else
  add_critical "Playlist funcional não existe (${FUNCTIONAL})."
fi

# ── 3c. Saúde comparativa robusta (mediana das últimas execuções) ─────────
if PERFORMANCE_ALERTS="$(timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" \
  "${ROOT}/tools/ci/check_performance.py" 2>&1)"; then
  while IFS= read -r line; do
    [ -n "$line" ] && add_classified "$line"
  done <<EOF_PERFORMANCE
$PERFORMANCE_ALERTS
EOF_PERFORMANCE
else
  FAILURE_DETAIL="$(last_useful_line "$PERFORMANCE_ALERTS")"
  add_alert "Vigia comparativo falhou: ${FAILURE_DETAIL:-sem detalhe}."
  PERFORMANCE_ALERTS="indisponível"
fi
# AUD-44: quando o run publicado formou baseline nova porque a configuração de
# fontes mudou de propósito (AUD-41 deixou só fontes brasileiras), a queda da
# playlist é efeito da mudança. Em 2026-12-11 ela virou 🔴 com 59% e repetiria
# até o terceiro daily da configuração nova. O 3c continua alarmando por taxa
# pior ou pool estável, porque aí o pipeline não marca ``config_changed``.
BASELINE_REASON=""
CONFIG_LABEL=""
if [ -n "$DROP_ALERT" ]; then
  BASELINE_INFO="$(timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" - \
    "${ROOT}/data/dashboard/latest.json" 2>/dev/null <<'PY' || true
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        latest = json.load(handle)
    baseline = (latest.get("performance") or {}).get("baseline") or {}
    runs = baseline.get("current_config_runs")
    needed = baseline.get("config_min_runs") or 3
    # Motivo e progresso da configuração atual (inclui o run publicado); sem a
    # contagem, o trecho "(n/m runs)" some em vez de sair "(?/3 runs)".
    label = "" if runs is None else f" ({runs}/{needed} runs)"
    print(f"{baseline.get('reason') or ''}|{label}")
except (OSError, ValueError, AttributeError):
    print("|")
PY
)"
  BASELINE_REASON="${BASELINE_INFO%%|*}"
  case "$BASELINE_INFO" in
    *"|"*) CONFIG_LABEL="${BASELINE_INFO#*|}" ;;
  esac
fi
if [ -n "$DROP_ALERT" ] && [ "$BASELINE_REASON" = "config_changed" ]; then
  add_info "${DROP_CONTEXT}${CONFIG_LABEL}."
elif [ -n "$DROP_ALERT" ] \
  && { [ "$DROP_SEVERITY" = "critical" ] || [[ "$PERFORMANCE_ALERTS" == *indisponível* ]]; }; then
  if [ "$DROP_SEVERITY" = "critical" ]; then
    add_critical "$DROP_ALERT"
  else
    add_warning "$DROP_ALERT"
  fi
fi

# ── 3b. Concentração por host (queda de um host grande some no total) ──────
if HOST_ALERTS="$(PYTHONPATH="${ROOT}/src" timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" -c '
from iptv_pipeline import host_concentration_alerts
for alert in host_concentration_alerts():
    print(alert)
' 2>&1)"; then
  while IFS= read -r line; do
    [ -n "$line" ] && add_classified "$line"
  done <<EOF_HOSTS
$HOST_ALERTS
EOF_HOSTS
else
  FAILURE_DETAIL="$(last_useful_line "$HOST_ALERTS")"
  add_alert "Vigia de concentração por host falhou: ${FAILURE_DETAIL:-sem detalhe}."
fi

# ── 4. Fontes (transições; silencioso quando nada mudou) ───────────────────
# Não esconda erros do próprio vigia: sem isso uma falha de script parecia um
# watchdog saudável e nenhuma fonte era efetivamente observada.
if SOURCE_ALERTS="$(timeout "$SOURCE_CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" "${ROOT}/tools/ci/check_sources.py" 2>&1)"; then
  # Sem o progresso, a contagem de transições omitidas também fica certa.
  SOURCE_ALERTS="$(printf '%s\n' "$SOURCE_ALERTS" | useful_lines)"
else
  SOURCE_ALERTS="$(last_useful_line "$SOURCE_ALERTS")"
  add_alert "Vigia de fontes falhou: ${SOURCE_ALERTS:-sem detalhe}."
  SOURCE_ALERTS=""
fi
if [ -n "$SOURCE_ALERTS" ]; then
  # Uma troca em massa de sources.txt (ex.: aposentar 144 fontes) gerou 71
  # linhas numa única mensagem. Mostra as primeiras e resume o resto.
  SOURCE_ALERT_LIMIT="${STREAMWORKS_WATCHDOG_SOURCE_LINES:-8}"
  SOURCE_ALERT_TOTAL="$(printf '%s\n' "$SOURCE_ALERTS" | grep -c . || true)"
  while IFS= read -r line; do
    [ -n "$line" ] && add_classified "$line"
  done <<EOF_SOURCES
$(printf '%s\n' "$SOURCE_ALERTS" | grep . | head -n "$SOURCE_ALERT_LIMIT")
EOF_SOURCES
  if [ "$SOURCE_ALERT_TOTAL" -gt "$SOURCE_ALERT_LIMIT" ]; then
    add_warning "Mais $((SOURCE_ALERT_TOTAL - SOURCE_ALERT_LIMIT)) transições de fontes omitidas; veja /sources e logs/watchdog.log."
    printf '%s\n' "$SOURCE_ALERTS" | sed "s/^/$(date '+%F %T') fonte: /"
  fi
fi

# ── 4b. Orçamento do snapshot publicado (M3-SIZE-BUDGET) ───────────────────
# O cliente Android recusa acima de 64 MiB. Sem medir do lado produtor, o
# catálogo cresce até o dia em que todo dispositivo para de sincronizar de uma
# vez — e o run que estourou já foi publicado.
if SNAPSHOT_BUDGET="$(timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" \
  "${ROOT}/tools/check_snapshot_budget.py" 2>&1)"; then
  # Só a linha do veredito vira ponto; o progresso do parse vem antes dela.
  while IFS= read -r line; do
    case "$line" in
      *"zona de aviso"*) add_alert "$line"; break ;;
    esac
  done < <(useful_lines <<<"$SNAPSHOT_BUDGET")
else
  SNAPSHOT_VERDICT="$(last_useful_line "$SNAPSHOT_BUDGET")"
  add_alert "${SNAPSHOT_VERDICT:-Orçamento do snapshot falhou sem detalhe.}"
fi

# ── 4c. Frescor da full-validation e orçamento do catálogo ─────────────────
FULL_MAX_AGE_DAYS="${IPTV_FULL_VALIDATION_MAX_AGE_DAYS:-8}"
if [ -z "$FULL_SUCCESS_LOG" ]; then
  add_critical "Full-validation nunca concluiu com sucesso."
else
  FULL_AGE_SECONDS=$(( $(date +%s) - $(stat -c %Y "$FULL_SUCCESS_LOG") ))
  if [ "$FULL_AGE_SECONDS" -gt $((FULL_MAX_AGE_DAYS * 86400)) ]; then
    add_warning "Full-validation está há $((FULL_AGE_SECONDS / 86400)) dias sem sucesso (SLO: ${FULL_MAX_AGE_DAYS}d)."
  fi
fi

CATALOG_DB="${ROOT}/data/catalog.db"
# 12 GiB: com o pool em ~2 M entradas, a janela de 10 runs que F6 e o cutover
# leem ocupa ~9 GB sem página livre (freelist 0, medido em 2026-09-29). O
# teto antigo de 6 GiB alertava sobre dado útil, não sobre crescimento.
CATALOG_WARN_BYTES="${IPTV_CATALOG_WARN_BYTES:-12884901888}"
if [ -f "$CATALOG_DB" ]; then
  CATALOG_BYTES="$(stat -c %s "$CATALOG_DB")"
  if [ "$CATALOG_BYTES" -ge "$CATALOG_WARN_BYTES" ]; then
    add_alert "catalog.db excedeu o orçamento: $(fmt_int $((CATALOG_BYTES / 1024 / 1024))) MiB (limite $(fmt_int $((CATALOG_WARN_BYTES / 1024 / 1024))) MiB)."
  fi
fi

# ── 4d. Jobs auxiliares (R4-CRON-CADENCE) ──────────────────────────────────
# Retenção, auto-block, source-health e backup esperam o flock do pipeline. Um
# adiamento por lock deixa de ser só uma linha de log: vira aviso aqui e o job
# é relançado em segundo plano (idempotente, sob o mesmo flock), uma vez por
# janela do watchdog. STREAMWORKS_WATCHDOG_RESCHEDULE=0 desliga o relançamento.
RESCHEDULE_AUX="${STREAMWORKS_WATCHDOG_RESCHEDULE:-1}"
if AUX_ISSUES="$(timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" \
  "${ROOT}/tools/ci/run_state.py" --root "$ROOT" aux-health 2>&1)"; then
  while IFS=$'\t' read -r aux_severity aux_job aux_reschedule aux_script aux_message; do
    [ -n "${aux_job:-}" ] || continue
    if [ "$aux_reschedule" = "1" ] && [ "$RESCHEDULE_AUX" = "1" ] \
      && [ -x "${ROOT}/tools/ci/${aux_script}" ] \
      && ! pgrep -f "${ROOT}/tools/ci/${aux_script}" >/dev/null; then
      if [ "${STREAMWORKS_JOB_EPHEMERAL:-0}" = "1" ]; then
        # Contêiner de um job só (laptop_job.sh): um processo em segundo plano
        # morre quando este watchdog termina e o "reagendado" nunca rodava (o
        # source-health ficou adiado de 2026-12-04 a 2026-12-07). O pedido vai
        # para um arquivo e quem relança é o agendador do host.
        printf '%s\n' "$aux_job" >>"${ROOT}/data/run-state/aux-reschedule.list"
        echo "$(date '+%F %T') reagendado: ${aux_job} (pelo agendador do host)"
      else
        setsid nohup "${ROOT}/tools/ci/${aux_script}" \
          >>"${ROOT}/logs/${aux_job}.log" 2>&1 </dev/null &
        echo "$(date '+%F %T') reagendado: ${aux_job} (${aux_script})"
      fi
    fi
    if [ "$aux_severity" = "critical" ]; then
      add_critical "$aux_message"
    else
      add_warning "$aux_message"
    fi
  done <<EOF_AUX
$AUX_ISSUES
EOF_AUX
else
  FAILURE_DETAIL="$(last_useful_line "$AUX_ISSUES")"
  add_alert "Vigia de jobs auxiliares falhou: ${FAILURE_DETAIL:-sem detalhe}."
fi

# ── 5. Catálogo active com evidência quebrada (pipeline degrada p/ shadow) ──
if ! PYTHONPATH="${ROOT}/src" "${ROOT}/.venv/bin/python" -c '
import sys
from iptv_pipeline import catalog_active_status
status = catalog_active_status()
sys.exit(0 if status.get("ready") or status.get("reason") == "active_pointer_missing" else 1)
' 2>/dev/null; then
  add_critical "Catálogo: ponteiro active existe mas evidência está inválida — dailies operando como shadow."
fi

# ── 6. Dashboard compacto fresco e coerente com a playlist publicada ────────
if ! DASHBOARD_HEALTH="$(timeout "$CHECK_TIMEOUT" "${ROOT}/.venv/bin/python" \
  "${ROOT}/tools/ci/publish_status.py" --root "${ROOT}" --check-dashboard 2>&1)"; then
  add_critical "Dashboard operacional inválido: ${DASHBOARD_HEALTH:-sem detalhe}."
fi

# ── Notificação ─────────────────────────────────────────────────────────────
ACTIONABLE="${CRITICAL_ALERTS}${WARNING_ALERTS}"
CONTEXT="${RECOVERY_NOTES}${INFO_NOTES}"

if [ -n "$ACTIONABLE" ]; then
  ALERT_COUNT="$(printf '%s' "$ACTIONABLE" | grep -c '^•')"
  if [ -n "$CRITICAL_ALERTS" ]; then
    SEVERITY_FLAG="--error"
    SEVERITY_LABEL="🔴 crítico"
  else
    SEVERITY_FLAG="--warn"
    SEVERITY_LABEL="🟡 aviso"
  fi
  BODY="🕒 $(date '+%F %R %Z')

${SEVERITY_LABEL} — ${ALERT_COUNT} ponto(s) requer(em) atenção
${ACTIONABLE}${CONTEXT:+
ℹ️ Contexto (não acionável)
${CONTEXT}}
📍 Situação atual
• Streams funcionais: $(fmt_int "${COUNT:-?}")
• Disco: ${DISK_PCT}% usado
• Full-validation: SLO de ${FULL_MAX_AGE_DAYS} dias

➡️ Próximos passos
• /status para execução, etapa e estimativa
• /logs 30 para o log ativo
• /full para escolher o preset de uma validação total"
  STREAMWORKS_TELEGRAM_EVENT_KEY="watchdog:$(date '+%Y-%m-%dT%H'):$(printf '%s' "$ACTIONABLE" | sha256sum | cut -c1-16)" \
    "$NOTIFY" "$SEVERITY_FLAG" "StreamWorks Watchdog" "$BODY" || true
  # Anexa o log de hoje se existir e o problema for do pipeline
  if [ -f "$LOG_FILE" ] && ! grep -q "status: ok" <<<"$(grep 'fim: .*status:' "$LOG_FILE" | tail -1)"; then
    "$NOTIFY" --file "$LOG_FILE" || true
  fi
  echo "$(date '+%F %T') alertas acionáveis enviados: ${ALERT_COUNT}"
else
  if [ -n "$CONTEXT" ]; then
    printf '%s' "$CONTEXT" | sed "s/^/$(date '+%F %T') contexto: /"
  fi
  echo "$(date '+%F %T') ok (functional=${COUNT:-?}, disk=${DISK_PCT}%)"
fi
