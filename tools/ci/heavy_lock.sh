#!/usr/bin/env bash
# Lock global dos jobs pesados (PIPE-04): daily, full-validation e VOD.
#
# Os três disputam CPU, memória, egress e o cache de validação; dois ao mesmo
# tempo já derrubaram a máquina por OOM. Até 2026-12-10 o VOD tinha só o lock
# dele e podia rodar junto com um daily ou uma full disparados pelo bot.
#
# Uso (com o arquivo do lock já aberto no descritor FD):
#
#   . tools/ci/heavy_lock.sh
#   exec 9>"$PIPELINE_LOCK"
#   heavy_lock_acquire 9 "$PIPELINE_LOCK" "$ESPERA" vod "$RUN_UUID" ao_esperar
#
# Devolve 0 com o lock e 75 sem ele (ocupado com ESPERA=0, ou ESPERA esgotada).
# Antes de esperar chama ``ao_esperar "<dono registrado>"``, que avisa o
# Telegram e marca o run como aguardando lock. Depois da chamada valem
# HEAVY_LOCK_WAITED (segundos esperados) e HEAVY_LOCK_HOLDER (o dono
# registrado quando o lock estava ocupado).
#
# O dono fica em "<lock>.owner", gravado por quem adquire. Os jobs
# auxiliares (retenção, saúde de fontes) usam o mesmo lock sem gravar dono,
# então o texto diz "registrado por" e não garante quem segura agora.

heavy_lock_holder() {
  local owner
  owner="$(head -n 1 "${1}.owner" 2>/dev/null || true)"
  printf '%s' "${owner:-job sem registro}"
}

heavy_lock_mark() {
  printf '%s %s desde %s\n' "$2" "$3" "$(date '+%F %T %Z')" >"${1}.owner" 2>/dev/null || true
}

# HEAVY_LOCK_WAITED e HEAVY_LOCK_HOLDER são a saída para quem chama.
# shellcheck disable=SC2034
heavy_lock_acquire() {
  local fd="$1" lock="$2" wait="$3" kind="$4" run_id="$5" on_wait="${6:-}"
  local started
  started="$(date +%s)"
  HEAVY_LOCK_WAITED=0
  HEAVY_LOCK_HOLDER=""
  if flock -n "$fd"; then
    heavy_lock_mark "$lock" "$kind" "$run_id"
    return 0
  fi
  HEAVY_LOCK_HOLDER="$(heavy_lock_holder "$lock")"
  if [ "${wait:-0}" -le 0 ]; then
    return 75
  fi
  if [ -n "$on_wait" ]; then
    "$on_wait" "$HEAVY_LOCK_HOLDER" || true
  fi
  if flock -w "$wait" "$fd"; then
    HEAVY_LOCK_WAITED=$(($(date +%s) - started))
    heavy_lock_mark "$lock" "$kind" "$run_id"
    return 0
  fi
  HEAVY_LOCK_WAITED=$(($(date +%s) - started))
  return 75
}
