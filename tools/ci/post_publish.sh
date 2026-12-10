#!/usr/bin/env bash
# Derivados do catálogo publicados junto com cada snapshot.
#
# Roda dentro do contêiner, no fim de todo run que publicou um snapshot (daily e
# full-validation), qualquer que seja o gatilho: timer do laptop, cron do host
# ou fila do bot. Antes isso ficava só em tools/ci/laptop_job.sh, e um run
# disparado pelo bot publicava sem índice novo: o run_id do índice ficava
# velho e o Hub voltava ao catálogo antigo.
#
# 1. Playlist completa do Brasil e o funil do país (src/country_playlist.py),
#    renovando o cache do catálogo de referência do iptv-org.
# 2. Índice único de canais (src/channel_index_build.py): todas as URLs do run
#    com país, categoria, qualidade, formato, classificação e saúde.
#
# 3. Conferência: o índice gravado tem o run_id do snapshot publicado
#    (channel_index_build.py --verify). O servidor ignora índice de outro run.
# 4. Auditoria da classificação sobre o índice (CAT-03):
#    data/reports/classification-audit.json, que a publicação leva ao host e a
#    aba Operações do Hub resume. Achado não é falha; falha é a auditoria não
#    rodar.
#
# Falhar aqui nunca invalida o run: o snapshot já está publicado e o Hub cai no
# functional enquanto o índice não sai. Cada passo registra o resultado no log
# indicado em $1 (ou no stderr) e, com STREAMWORKS_RUN_ID, no run-state do run
# (post_publish.steps), que a aba Operações do Hub mostra (OPS-02). Se algum
# passo falha, o Telegram recebe um aviso no mesmo run, salvo com
# STREAMWORKS_POST_PUBLISH_NOTIFY=0 (run_pipeline_remote.sh --no-notify).
#
# Uso: post_publish.sh [log]
set -uo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
PYTHON="${STREAMWORKS_PYTHON:-${ROOT}/.venv/bin/python}"
NOTIFY_SCRIPT="${STREAMWORKS_NOTIFY_SCRIPT:-${ROOT}/tools/ci/notify_telegram.sh}"
RUN_ID="${STREAMWORKS_RUN_ID:-}"
LOG="${1:-/dev/stderr}"
FAILED=()

log() {
  printf '%s post-publish: %s\n' "$(date '+%F %T %Z')" "$*" >>"$LOG"
}

# Grava o passo no run-state; sem STREAMWORKS_RUN_ID (execução manual) só loga.
record() {
  local id="$1" status="$2" seconds="$3" detail="${4:-}"
  [ -n "$RUN_ID" ] || return 0
  "$PYTHON" "${ROOT}/tools/ci/run_state.py" --root "$ROOT" post-publish \
    --run-id "$RUN_ID" --step "$id" --status "$status" --seconds "$seconds" \
    --detail "$detail" >/dev/null 2>>"$LOG" ||
    log "não foi possível gravar ${id} no run-state"
}

step() {
  local id="$1" name="$2"
  shift 2
  local started=$SECONDS rc=0
  "$@" >>"$LOG" 2>&1 || rc=$?
  local elapsed=$((SECONDS - started))
  if [ "$rc" -eq 0 ]; then
    log "${name} ok em ${elapsed}s"
    record "$id" ok "$elapsed"
  else
    log "${name} falhou (rc=${rc}) em ${elapsed}s; o run segue publicado"
    record "$id" failed "$elapsed" "rc=${rc}"
    FAILED+=("${name} (rc=${rc})")
  fi
}

# Aviso no Telegram no mesmo run. A chave run_id:evento passa pela outbox e
# não duplica o aviso quando o run é reexecutado.
notify_failures() {
  [ "${#FAILED[@]}" -gt 0 ] || return 0
  [ "${STREAMWORKS_POST_PUBLISH_NOTIFY:-1}" = "1" ] || return 0
  [ -x "$NOTIFY_SCRIPT" ] || return 0
  local body
  body="🆔 Run: ${RUN_ID:-manual}
❌ Falhou: $(printf '%s; ' "${FAILED[@]}" | sed 's/; $//')
O snapshot segue publicado. Sem índice deste run o Hub mostra o catálogo funcional, sem filtros de país, qualidade e saúde.
Veja o log do run e a aba Operações."
  if [ -n "$RUN_ID" ]; then
    STREAMWORKS_TELEGRAM_EVENT_KEY="${RUN_ID}:post-publish-failed" \
      "$NOTIFY_SCRIPT" --warn "Derivados do snapshot falharam" "$body" >>"$LOG" 2>&1 ||
      log "aviso no Telegram não enviado"
  else
    "$NOTIFY_SCRIPT" --warn "Derivados do snapshot falharam" "$body" >>"$LOG" 2>&1 ||
      log "aviso no Telegram não enviado"
  fi
}

if [ "${STREAMWORKS_SKIP_POST_PUBLISH:-0}" = "1" ]; then
  log "pulado (STREAMWORKS_SKIP_POST_PUBLISH=1)"
  exit 0
fi

step country-playlist "playlist do Brasil" \
  "$PYTHON" "${ROOT}/src/country_playlist.py" --pais BR --refresh-reference
step channel-index "índice de canais" \
  "$PYTHON" "${ROOT}/src/channel_index_build.py"
step index-check "conferência do índice" \
  "$PYTHON" "${ROOT}/src/channel_index_build.py" --verify
# AUD-19: funil de URLs e canais do run (régua dos benchmarks do S00). Depende
# do índice deste run; sem run_id (execução manual) não há o que medir.
if [ -n "$RUN_ID" ]; then
  step funnel "funil do run" \
    "$PYTHON" "${ROOT}/src/run_funnel.py" "$RUN_ID" --data-dir "${ROOT}/data"
fi
step classification-audit "auditoria da classificação" \
  "$PYTHON" "${ROOT}/tools/audit_channel_classification.py" \
  --index "${ROOT}/data/channel_index.db" --profiles "${ROOT}/config/profiles.json" \
  --limit 10 --json "${ROOT}/data/reports/classification-audit.json"
notify_failures
exit 0
