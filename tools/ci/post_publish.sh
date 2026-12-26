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

# O ponteiro local já existe quando o timer dispara. Só o rename de derived/
# libera a cópia. Use entradas do snapshot inclusive na liberação de retidos.
POINTER="${ROOT}/playlists/current.json"
published_run() {
  python3 -c 'import json,sys; print(json.load(sys.stdin)["run_id"])' <"$POINTER"
}
country_args=()
index_args=()
verify_args=()
funnel_args=()
index="${ROOT}/data/channel_index.db"
audit="${ROOT}/data/reports/classification-audit.json"
stage=""
if [ -f "$POINTER" ]; then
  active="$(published_run)" || exit 1
  if ! [[ "$active" =~ ^[A-Za-z0-9-]+$ ]] || [ "${RUN_ID:-$active}" != "$active" ]; then
    log "run não publicado; derivados ignorados"
    exit 0
  fi
  snap="${ROOT}/playlists/snapshots/${active}"
  if [ -d "$snap/derived" ]; then
    log "derivados já publicados para $active"
    exit 0
  fi
  stage="$(mktemp -d "$snap/.derived.XXXXXXXX")" || exit 1
  trap 'rm -rf -- "$stage"' EXIT
  index="$stage/channel_index.db"
  audit="$stage/classification-audit.json"
  country_args=(--playlist "$snap/functional.m3u" --normalized "$snap/normalized.m3u" --output "$stage/brasil-completa.m3u")
  verify_args=(--output "$index" --run-id "$active")
  index_args=("${verify_args[@]}" --functional "$snap/functional.m3u" --normalized "$snap/normalized.m3u" --at-risk "$snap/at_risk.m3u")
  funnel_args=(--index "$index")
fi

# step executa a função via "$@" para registrar o conjunto como uma etapa.
# shellcheck disable=SC2329
build_countries() {
  local file country
  "$PYTHON" "${ROOT}/src/country_playlist.py" --pais BR --refresh-reference "${country_args[@]}" || return $?
  [ -n "$stage" ] || return 0
  # Dos arquivos legados aproveite só os códigos, nunca o conteúdo de outro run.
  for file in "$ROOT"/playlists/current/pais-[a-z][a-z].m3u; do
    [ -f "$file" ] || continue
    country="${file##*/pais-}"
    country="${country%.m3u}"
    "$PYTHON" "${ROOT}/src/country_playlist.py" --pais "${country^^}" \
      --playlist "$snap/functional.m3u" --normalized "$snap/normalized.m3u" \
      --output "$stage/${file##*/}" || return $?
  done
}
step country-playlist "playlist do Brasil" build_countries
step channel-index "índice de canais" \
  "$PYTHON" "${ROOT}/src/channel_index_build.py" "${index_args[@]}"
step index-check "conferência do índice" \
  "$PYTHON" "${ROOT}/src/channel_index_build.py" --verify "${verify_args[@]}"
# AUD-19: funil de URLs e canais do run (régua dos benchmarks do S00). Depende
# do índice deste run; sem run_id (execução manual) não há o que medir.
if [ -n "$RUN_ID" ]; then
  step funnel "funil do run" \
    "$PYTHON" "${ROOT}/src/run_funnel.py" "$RUN_ID" --data-dir "${ROOT}/data" "${funnel_args[@]}"
fi
step classification-audit "auditoria da classificação" \
  "$PYTHON" "${ROOT}/tools/audit_channel_classification.py" \
  --index "$index" --profiles "${ROOT}/config/profiles.json" \
  --limit 10 --json "$audit"
# Entre mounts, o hardlink pode falhar (EXDEV). Copie para um temporário
# no destino e troque por rename sem sobrescrever o inode de outro snapshot.
mirror() {
  local src="$1" dst="$2" tmp
  tmp="$(mktemp -d "${dst%/*}/.mirror.XXXXXXXX")" || return 1
  if ! (ln "$src" "$tmp/file" 2>/dev/null || cp -p "$src" "$tmp/file") ||
    ! mv -f "$tmp/file" "$dst"; then
    log "falha ao atualizar $dst"
  fi
  rm -rf "$tmp"
}
# Invocada indiretamente por step.
# shellcheck disable=SC2329
build_v3() {
  local previous state="$ROOT/data/catalog_v2_host.json"
  local -a reuse=()
  [ -f "$state" ] || state="$ROOT/data/catalog_v2_state.json"
  # Fixe a demanda nas duas passagens mesmo que o timer receba outro estado.
  if [ -f "$state" ]; then
    cp "$state" "$stage/.v2-state" || return $?
  fi
  state="$stage/.v2-state"
  previous="$(find "$ROOT/playlists/snapshots" -mindepth 3 -maxdepth 3 -type d -name catalog-v3 -path '*/derived/catalog-v3' -printf '%T@ %p\n' | sort -rn | head -1)"
  [ -z "$previous" ] || reuse=(--reuse "${previous#* }")
  "$PYTHON" "$ROOT/src/catalog_v3.py" --index "$index" --warm-state "$state" "${reuse[@]}" || return $?
  "$PYTHON" "$ROOT/src/catalog_v3.py" --index "$index" --warm-state "$state" --verify || return $?
  du -sh "$stage/catalog-v3"
}

if [ -n "$stage" ] && [ "$(published_run)" = "$active" ]; then
  # V3 é opcional. Nunca promova partes de uma geração que falhou na conferência.
  required_failures=${#FAILED[@]}
  if [ "$required_failures" -eq 0 ]; then
    step catalog-v3 "catálogo v3" build_v3
    rm -f "$stage/.v2-state" || exit 1
    if [ "${#FAILED[@]}" -gt 0 ]; then
      rm -rf -- "$stage/catalog-v3" || exit 1
    fi
  fi
  if [ "$required_failures" -eq 0 ] && [ "$(published_run)" = "$active" ] && mv -T "$stage" "$snap/derived"; then
    mirror "$snap/derived/channel_index.db" "${ROOT}/data/channel_index.db"
    mirror "$snap/derived/brasil-completa.m3u" "${ROOT}/playlists/current/brasil-completa.m3u"
    for file in "$snap"/derived/pais-*.m3u; do
      [ -f "$file" ] || continue
      mirror "$file" "$ROOT/playlists/current/${file##*/}"
    done
    mirror "$snap/derived/classification-audit.json" "${ROOT}/data/reports/classification-audit.json"
    rm -f "$snap/.derived-failed"
  else
    touch "$snap/.derived-failed"
    FAILED+=("pacote de derivados")
  fi
fi
notify_failures
exit 0
