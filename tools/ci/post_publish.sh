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
# Falhar aqui nunca invalida o run: o snapshot já está publicado e o Hub cai no
# functional enquanto o índice não sai. Cada passo registra o resultado no log
# indicado em $1 (ou no stderr).
#
# Uso: post_publish.sh [log]
set -uo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
PYTHON="${STREAMWORKS_PYTHON:-${ROOT}/.venv/bin/python}"
LOG="${1:-/dev/stderr}"

log() {
  printf '%s post-publish: %s\n' "$(date '+%F %T %Z')" "$*" >>"$LOG"
}

step() {
  local name="$1"
  shift
  local started=$SECONDS
  if "$@" >>"$LOG" 2>&1; then
    log "${name} ok em $((SECONDS - started))s"
  else
    log "${name} falhou (rc=$?) em $((SECONDS - started))s; o run segue publicado"
  fi
}

if [ "${STREAMWORKS_SKIP_POST_PUBLISH:-0}" = "1" ]; then
  log "pulado (STREAMWORKS_SKIP_POST_PUBLISH=1)"
  exit 0
fi

step "playlist do Brasil" \
  "$PYTHON" "${ROOT}/src/country_playlist.py" --pais BR --refresh-reference
step "índice de canais" \
  "$PYTHON" "${ROOT}/src/channel_index_build.py"
exit 0
