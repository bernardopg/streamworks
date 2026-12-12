#!/usr/bin/env bash
# Validação exaustiva do catálogo no droplet.
#
# Diferenças para o pipeline diário:
# - usa um cache SQLite privado vazio por run e preserva o cache ativo anterior
#   em data/backups/; no sucesso o run substitui o ativo;
# - testa todas as URLs: preflight HTTP assíncrono e ffmpeg nos endpoints vivos;
# - desativa backoff, prefilter e circuit breaker coletivos por host;
# - usa o preset sweet-full (56 workers, timeout de 14s), configurável
#   (overpowered 56/12 é o giro rápido; balanced 12/20 está aposentado);
# - publica pelo mesmo `daily` atômico do cron, mas sem discovery;
# - compartilha lock com cron, bot e pipeline diário.

set -euo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
VENV="${ROOT}/.venv"
LOG_DIR="${ROOT}/logs"
BACKUP_DIR="${ROOT}/data/backups"
CACHE="${ROOT}/data/validation_cache.db"
RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_CACHE_DIR="${ROOT}/data/validation-cache-runs"
RUN_CACHE="${RUN_CACHE_DIR}/validation_cache-full-${RUN_ID}.db"
FULL_STATE="${ROOT}/data/full-validation-state.json"
RUNNER_LOG="${LOG_DIR}/full-validation-runner-${RUN_ID}.log"
GATE_REPORT="${LOG_DIR}/full-validation-audit-${RUN_ID}.json"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
NOTIFY_SCRIPT="${ROOT}/tools/ci/notify_telegram.sh"
RUN_UUID="${STREAMWORKS_RUN_ID:-$(python3 -c 'import uuid; print(uuid.uuid4())')}"
if [ -x "${VENV}/bin/python" ]; then
  STATE_PY="${VENV}/bin/python"
else
  STATE_PY="$(command -v python3 || true)"
fi
run_state() {
  [ -n "$STATE_PY" ] || return 0
  "$STATE_PY" "$ROOT/tools/ci/run_state.py" --root "$ROOT" "$@" >/dev/null 2>&1 || true
}
RUN_SLOT="${STREAMWORKS_RUN_SLOT:-manual}"
REQUESTED_BY="${STREAMWORKS_RUN_REQUESTED_BY:-scheduler}"

mkdir -p "$LOG_DIR" "$BACKUP_DIR" "$RUN_CACHE_DIR"

oom_kills() {
  journalctl -k -b --no-pager 2>/dev/null \
    | grep -c "Out of memory: Killed process" || true
}
oom_before="$(oom_kills)"

# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/load_env.sh"
streamworks_load_env "$ROOT"
# AUD-47: formatador pt-BR único das mensagens (src/iptv_number_format.py).
NUMBER_FORMAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/src"
# Ajustes salvos pela UI (config/runtime_settings.json) vencem o .env e
# valem a partir deste run, sem recriar o contêiner.
if RUNTIME_EXPORTS="$("${ROOT}/.venv/bin/python" "${ROOT}/src/runtime_settings.py" --export "${ROOT}/config" 2>/dev/null)"; then
  eval "$RUNTIME_EXPORTS"
fi

# Perfil de alta performance para a full-validation. Pode ser sobrescrito sem
# editar o runner, por exemplo STREAMWORKS_FULL_VALIDATION_PRESET=balanced.
FULL_PRESET="${STREAMWORKS_FULL_VALIDATION_PRESET:-sweet-full}"
FULL_COOLDOWN="${STREAMWORKS_FULL_COOLDOWN_SECONDS:-21600}"
FULL_FORCE="${STREAMWORKS_FULL_FORCE:-0}"
RUN_TZ="${STREAMWORKS_PIPELINE_TZ:-America/Sao_Paulo}"
export TZ="$RUN_TZ"
EGRESS_RAW="$(curl -sS --max-time 5 ifconfig.me 2>/dev/null || true)"
if [ -n "$EGRESS_RAW" ]; then
  STREAMWORKS_EGRESS_ID="${STREAMWORKS_EGRESS_ID:-sha256:$(printf '%s' "$EGRESS_RAW" | sha256sum | cut -c1-16)}"
else
  STREAMWORKS_EGRESS_ID="${STREAMWORKS_EGRESS_ID:-unknown}"
fi

notificar() {
  local event_type="$1"
  shift
  [ -x "$NOTIFY_SCRIPT" ] || return 0
  STREAMWORKS_TELEGRAM_EVENT_KEY="${RUN_UUID}:${event_type}" \
    "$NOTIFY_SCRIPT" "$@" || true
}

# C3: perder o job custa sete dias. Quatro horas cobrem inclusive a cauda do
# maior daily histórico; após a quarentena de fontes sem rendimento, a full
# volta a caber antes da janela das 14:00 mesmo quando começa atrasada.
run_state start \
  --run-id "$RUN_UUID" --kind full --preset "$FULL_PRESET" --slot "$RUN_SLOT" \
  --log "$RUNNER_LOG" --requested-by "$REQUESTED_BY"

# Lock global dos jobs pesados (PIPE-04), o mesmo do daily e do VOD. Ocupado,
# a full avisa que está esperando (Telegram e aba Operações) e espera.
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/heavy_lock.sh"
# Chamada por heavy_lock_acquire antes de esperar.
# shellcheck disable=SC2329
full_waiting_lock() {
  run_state lock-wait --run-id "$RUN_UUID" --holder "$1"
  echo "$(date '+%F %T %Z') aguardando o lock dos jobs pesados ($1)" | tee -a "$RUNNER_LOG"
  notificar waiting-lock --info "Full-validation aguardando lock" "Run: ${RUN_UUID}
Lock registrado por: $1
Espera máxima: ${LOCK_WAIT}s"
}
LOCK_WAIT="${STREAMWORKS_FULL_LOCK_WAIT:-14400}"
exec 9>"$PIPELINE_LOCK"
if ! heavy_lock_acquire 9 "$PIPELINE_LOCK" "$LOCK_WAIT" full "$RUN_UUID" full_waiting_lock; then
  message="Full-validation não iniciou: ${PIPELINE_LOCK} ocupado por mais de ${LOCK_WAIT}s (registrado por ${HEAVY_LOCK_HOLDER})."
  echo "$(date '+%F %T %Z') $message" | tee -a "$RUNNER_LOG"
  run_state finish \
    --run-id "$RUN_UUID" --status skipped --exit-code 75 --reason lock_timeout
  notificar skipped-lock --warn "Full-validation adiada" "$message"
  exit 75
fi
if [ "$HEAVY_LOCK_WAITED" -gt 0 ]; then
  run_state lock-wait --run-id "$RUN_UUID" --waited "$HEAVY_LOCK_WAITED"
fi
echo "$(date '+%F %T %Z') lock adquirido waited=${HEAVY_LOCK_WAITED}s" \
  | tee -a "$RUNNER_LOG"
echo "started_at=$(date -Is)" | tee -a "$RUNNER_LOG"

# Contexto de conexão do momento em que o run efetivamente começa (pós-lock):
# VPN, egress IP/país/cidade, interface, DNS e proxy. Vai para o run-state
# (aba Operações + benchmarks) e para a notificação de início.
CONTEXT_FILE="$LOG_DIR/connection-${RUN_UUID}.json"
# AUD-20: o export de STREAMWORKS_RUN_ID vem depois; sem estas variáveis o
# latest-full.json saía com connection.run_id e preset nulos.
STREAMWORKS_RUN_ID="$RUN_UUID" STREAMWORKS_RUN_KIND=full \
  STREAMWORKS_RUN_PRESET="$FULL_PRESET" \
  "$STATE_PY" "$ROOT/tools/ci/connection_context.py" --out "$CONTEXT_FILE" >/dev/null 2>&1 || true
if [ -f "$CONTEXT_FILE" ]; then
  run_state context --run-id "$RUN_UUID" --context-file "$CONTEXT_FILE" || true
  CONTEXT_LINE="$("$STATE_PY" -c 'import json,sys; print(json.load(sys.stdin).get("summary") or "")' <"$CONTEXT_FILE" 2>/dev/null || true)"
  # VPN ativa ⇒ o túnel absorve a concorrência como fluxo único (limiar
  # medido: 192 conns só derrubaram DNS com a VPN DESLIGADA). Escala os
  # workers do preset em 56 na full; 48 já passou e 56 deve ser observado no próximo baseline.
  if "$STATE_PY" -c 'import json,sys; c=json.load(sys.stdin); sys.exit(0 if (c.get("vpn") or {}).get("active") or (c.get("egress") or {}).get("mullvad_exit_ip") else 1)' <"$CONTEXT_FILE" 2>/dev/null; then
    export IPTV_PRESET_WORKERS="${IPTV_PRESET_WORKERS_VPN:-56}"
    # A 2ª passagem e as lanes tardias são I/O puro: no full a3954b69 a CPU
    # ficou em 0,5–2 núcleos com o teto padrão de 32. Com a VPN absorvendo a
    # concorrência, usam os mesmos workers do 1º passe. Só aqui (full + VPN):
    # sem VPN, 192 conexões já derrubaram o DNS e o daily mantém o padrão.
    export IPTV_ACTIVE_DEFERRED_RETRY_WORKERS="${IPTV_ACTIVE_DEFERRED_RETRY_WORKERS:-$IPTV_PRESET_WORKERS}"
    echo "$(date '+%F %T %Z') VPN ativa: IPTV_PRESET_WORKERS=${IPTV_PRESET_WORKERS}" \
      "IPTV_ACTIVE_DEFERRED_RETRY_WORKERS=${IPTV_ACTIVE_DEFERRED_RETRY_WORKERS} (override)" \
      | tee -a "$RUNNER_LOG"
  fi
else
  CONTEXT_LINE=""
fi
echo "preset=${FULL_PRESET}" | tee -a "$RUNNER_LOG"
echo "force=${FULL_FORCE}" | tee -a "$RUNNER_LOG"

# Evita repetir uma validação idêntica poucas horas após um sucesso. Mudanças de
# código/configuração alteram o fingerprint; operações excepcionais usam force.
set +e
fingerprint="$("${VENV}/bin/python" "$ROOT/tools/ci/full_validation_guard.py" check \
  --root "$ROOT" --state "$FULL_STATE" --preset "$FULL_PRESET" --cooldown "$FULL_COOLDOWN")"
guard_rc=$?
set -e
if [ "$guard_rc" -eq 75 ] && [ "$FULL_FORCE" != "1" ]; then
  message="Full-validation idêntica concluída dentro do cooldown de ${FULL_COOLDOWN}s; use force para repetir."
  echo "$(date '+%F %T %Z') ${message} fingerprint=${fingerprint}" | tee -a "$RUNNER_LOG"
  run_state finish \
    --run-id "$RUN_UUID" --status skipped --exit-code 75 --reason cooldown
  notificar skipped-cooldown --info "Full-validation evitada" "$message"
  exit 75
elif [ "$guard_rc" -ne 0 ] && [ "$guard_rc" -ne 75 ]; then
  echo "$(date '+%F %T %Z') falha no guard de idempotência rc=${guard_rc}" | tee -a "$RUNNER_LOG"
  run_state finish \
    --run-id "$RUN_UUID" --status failed --exit-code "$guard_rc" --reason guard_error
  exit "$guard_rc"
fi

# Backup do cache ativo; o RUN_CACHE começa vazio para que a full revalide
# todas as entradas testáveis com cache_hits=0. O cache privado só é
# promovido depois do gate. O lock compartilhado
# (flock 9) garante que nenhum daily escreve no cache durante a cópia.
backup_cache="${BACKUP_DIR}/validation_cache-pre-full-${RUN_ID}.db"
rm -f "$RUN_CACHE" "${RUN_CACHE}-wal" "${RUN_CACHE}-shm"
if [ -f "$CACHE" ]; then
  "${VENV}/bin/python" - "$CACHE" "$backup_cache" <<'PY'
import sqlite3
import sys

source = sqlite3.connect(sys.argv[1])
for destination in sys.argv[2:]:
    target = sqlite3.connect(destination)
    with target:
        source.backup(target)
    target.close()
source.close()
PY
  gzip -f "$backup_cache"
fi

# Máxima cobertura sem colapsar o host: o preflight HTTP assíncrono rejeita
# endpoints comprovadamente mortos antes do decoder; respostas vivas seguem
# obrigatoriamente ao ffmpeg. Nenhuma fonte/URL é pulada por backoff, prefilter
# ou circuit breaker. Cada ffmpeg recebe teto próprio porque payloads malformados
# já consumiram ~1 GiB por processo e acionaram o OOM killer no droplet de 4 GiB.
export IPTV_HTTP_PREFLIGHT=1
export IPTV_ACTIVE_PROBE=1
export IPTV_FULL_QUALITY_GATE=1
# Full fail-closed por padrão; audit só como rollback explícito temporário.
export IPTV_FULL_GATE_MODE="${IPTV_FULL_GATE_MODE:-enforcing}"
export IPTV_FULL_MAX_TRANSIENT_PCT="${IPTV_FULL_MAX_TRANSIENT_PCT:-20.0}"
# Retry transitório da fase ativa + quarentena automática desligada por padrão.
export IPTV_ACTIVE_TRANSIENT_RETRIES="${IPTV_ACTIVE_TRANSIENT_RETRIES:-1}"
# Quarentena automática ligada por padrão (hosts com circuito aberto saem da
# fila por 14 dias em vez de pagarem timeout cheio e contaminar a amostra do
# TTL adaptativo).
# Circuitos abertos ficam auditáveis como not_tested; uma queda de egress não
# deve promover bloqueio persistente automaticamente em um único full.
export IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS="${IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS:-0}"
# O preflight é I/O-bound. No perfil overpowered ele não deve ficar limitado
# aos 32 sockets herdados do preset padrão de workers. Batches menores também
# tornam a telemetria útil sem elevar o pico de memória.
if [ "$FULL_PRESET" = "overpowered" ]; then
  export IPTV_HTTP_MAX_CONNECTIONS="${IPTV_HTTP_MAX_CONNECTIONS:-32}"
  export IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS="${IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS:-64}"
  export IPTV_HTTP_PREFLIGHT_BATCH_SIZE="${IPTV_HTTP_PREFLIGHT_BATCH_SIZE:-5000}"
elif [ "$FULL_PRESET" = "sweet-full" ]; then
  # 56 workers x inflight 4 = 224 probes + 64 conns de preflight. O degrau 48
  # passou sem OOM/EAGAIN; deadline por lote e limite de sockets contêm o novo
  # patamar enquanto o baseline warm de 56 é observado.
  export IPTV_HTTP_MAX_CONNECTIONS="${IPTV_HTTP_MAX_CONNECTIONS:-56}"
  export IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS="${IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS:-64}"
  export IPTV_HTTP_PREFLIGHT_BATCH_SIZE="${IPTV_HTTP_PREFLIGHT_BATCH_SIZE:-4000}"
elif [ "$FULL_PRESET" = "sweet-daily" ]; then
  # Daily com cache: to_test menor, batch 5000 mantém 3-5 lotes.
  export IPTV_HTTP_MAX_CONNECTIONS="${IPTV_HTTP_MAX_CONNECTIONS:-56}"
  export IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS="${IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS:-64}"
  export IPTV_HTTP_PREFLIGHT_BATCH_SIZE="${IPTV_HTTP_PREFLIGHT_BATCH_SIZE:-5000}"
elif [ "$FULL_PRESET" = "balanced" ]; then
  # Calibracao empirica de 2026-09-04 (VPN off, link residencial). Duas
  # rodadas de medicao: 64 conns era o limiar de HTTP puro (RTT p95 142ms),
  # mas 48 conns + 24 probes ffmpeg (que somam banda de video real alem das
  # conexoes) ainda inflava o DNS p95 para 6s. Configuracao final: 24 conns
  # + 12 workers ffmpeg — abaixo do limiar de HTTP puro de 32 conns (p95
  # 79ms) medido no teste controlado. 192 (overpowered) derruba o DNS do
  # host inteiro. Detalhes: docs/operations/docker-local.md.
  export IPTV_HTTP_MAX_CONNECTIONS="${IPTV_HTTP_MAX_CONNECTIONS:-24}"
  export IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS="${IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS:-48}"
  export IPTV_HTTP_PREFLIGHT_BATCH_SIZE="${IPTV_HTTP_PREFLIGHT_BATCH_SIZE:-2000}"
fi
export IPTV_DISCOVER_FETCH_BACKOFF=0
# Cobertura total: inclui as fontes reservadas (mode=exhaustive) que o daily
# deixa de fora por custarem centenas de milhares de entradas sem publicar nada.
export IPTV_FETCH_EXHAUSTIVE_SOURCES=1
export IPTV_HOST_PREFILTER=0
# AUD-02: a full testa o cofre inteiro e mede a recuperação por classe, que
# recalibra o descanso do cofre para os dailies seguintes.
export IPTV_STREAM_VAULT_IGNORE=1
# Full é exaustivo: nenhum stream testável pode ser pulado por circuito.
# O daily mantém o circuit-breaker para proteger latência e recursos.
export IPTV_HOST_CIRCUIT_BREAKER=0
export IPTV_HOST_CIRCUIT_PROBE_EVERY="${IPTV_HOST_CIRCUIT_PROBE_EVERY:-50}"
# Full mede o estado atual: nenhum negativo antigo (inclusive 000/DNS/403)
# substitui um probe novo. jmp2.uk, por exemplo, voltou a emitir tokens Pluto
# válidos poucas horas depois de uma rodada inteira responder 403.
export IPTV_CACHE_REUSE_INVALID="${IPTV_CACHE_REUSE_INVALID:-0}"
export IPTV_ACTIVE_DEFERRED_RETRIES="${IPTV_ACTIVE_DEFERRED_RETRIES:-1}"
export IPTV_ACTIVE_FIRST_PASS_TIMEOUT="${IPTV_ACTIVE_FIRST_PASS_TIMEOUT:-8}"
# Piso de timeout só da 2ª passagem: hosts que só respondem devagar precisam
# de mais tempo na retentativa, não de uma tentativa igual à 1ª (diagnóstico
# do run 65835ed0: 33,8% de recuperação com 18s indica cauda sensível a
# timeout). 0 preserva o timeout da 1ª passagem.
export IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT="${IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT:-24}"
# O full de 2026-09-16/17 encontrou 11.241 candidatos transitórios; 10.000 não
# cobriam o volume e deixaram 8.005 sem veredito (20,2% > teto de 15%). O teto
# continua explícito para impedir crescimento ilimitado.
# AUD-04 (2026-12-11): com o escopo só Brasil o pool caiu de ~230 mil para
# ~64 mil entradas, e o teto deixava transitórias sem 2ª chance (21.774 na full
# 2057cb55). O padrão passa a 0 (sem teto); STREAMWORKS_FULL_DEFERRED_RETRY_LIMIT
# volta a limitar se o volume crescer de novo.
export IPTV_ACTIVE_DEFERRED_RETRY_LIMIT="${STREAMWORKS_FULL_DEFERRED_RETRY_LIMIT:-0}"
export IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP="${IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP:-60}"
# AUD-21: 3ª tentativa para o que seguiu transitório, 2 min depois da 2ª e
# com 15 min de orçamento; o timeout das retentativas segue o p95 do host.
export IPTV_ACTIVE_THIRD_PASS="${IPTV_ACTIVE_THIRD_PASS:-1}"
export IPTV_ACTIVE_THIRD_PASS_MIN_GAP="${IPTV_ACTIVE_THIRD_PASS_MIN_GAP:-120}"
export IPTV_ACTIVE_THIRD_PASS_BUDGET="${IPTV_ACTIVE_THIRD_PASS_BUDGET:-900}"
export IPTV_FFMPEG_MEMORY_LIMIT_MIB="${IPTV_FFMPEG_MEMORY_LIMIT_MIB:-640}"
export IPTV_FFMPEG_MAX_ALLOC_BYTES="${IPTV_FFMPEG_MAX_ALLOC_BYTES:-134217728}"
export IPTV_FFMPEG_THREADS="${IPTV_FFMPEG_THREADS:-1}"
# Medido no droplet: um probe normal usa ~60 MiB e o teto de 640 MiB é o menor
# que nunca degrada a decodificação (320 MiB já produz falso inválido). A folga
# mínima protege contra rajadas correlacionadas de streams malformados.
export IPTV_FFMPEG_MIN_AVAILABLE_MIB="${IPTV_FFMPEG_MIN_AVAILABLE_MIB:-512}"
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export STREAMWORKS_ROOT="$ROOT"
export PYTHONPATH="${ROOT}/src:${PYTHONPATH:-}"
export IPTV_RUN_TYPE="full"
export IPTV_FULL_GATE_MODE="enforcing"
export STREAMWORKS_RUN_ID="$RUN_UUID"
export STREAMWORKS_RUN_KIND="full"
export STREAMWORKS_RUN_PRESET="$FULL_PRESET"
export STREAMWORKS_RUN_SLOT="$RUN_SLOT"
export STREAMWORKS_RUN_REQUESTED_BY="$REQUESTED_BY"
export STREAMWORKS_EGRESS_ID
export IPTV_VALIDATION_CACHE_PATH="$RUN_CACHE"

started="$(date +%s)"
notificar started --info "Full-validation iniciada" \
  "Run: ${RUN_UUID}
Preset: ${FULL_PRESET}${IPTV_PRESET_WORKERS:+ · ${IPTV_PRESET_WORKERS} workers}
Revalida o pool inteiro sem cache; só publica se o gate aprovar.${CONTEXT_LINE:+
${CONTEXT_LINE}}
Progresso a cada 10 min; /status a qualquer momento."

set +e
# O comando legado `full-validation` escrevia `playlists/current` em quatro
# runs parciais (merge/normalize/validate/profiles), sem avançar current.json.
# Durante horas, desktop e Android conectado recebiam gerações diferentes. O
# daily usa um único run_id, staging e cutover atômico; o cache vazio e as
# variáveis acima preservam a cobertura exaustiva desta rotina.
"${VENV}/bin/python" "$ROOT/streamworks" cli daily --preset "$FULL_PRESET" --no-discover \
  >>"$RUNNER_LOG" 2>&1
rc=$?
published=0
rollback_status="não necessário"
if [ "$rc" -eq 0 ]; then
  published=1
  "${VENV}/bin/python" "$ROOT/tools/ci/validate_full_run.py" --root "$ROOT" --integrity-only \
    >"$GATE_REPORT" 2>&1
  rc=$?
  cat "$GATE_REPORT" >>"$RUNNER_LOG"
fi
if [ "$rc" -eq 0 ]; then
  oom_after="$(oom_kills)"
  if [ "$oom_after" -gt "$oom_before" ]; then
    echo "$(date '+%F %T %Z') OOM detectado durante a full-validation: antes=${oom_before} depois=${oom_after}" \
      >>"$RUNNER_LOG"
    rc=137
  fi
fi
if [ "$rc" -eq 0 ]; then
  # O processo Python já fechou SQLite. A substituição no mesmo filesystem é
  # atômica e o cache anterior permaneceu utilizável durante todo o run.
  if ! "${VENV}/bin/python" - "$RUN_CACHE" "$CACHE" <<'PY'
import os
import sqlite3
import sys
from pathlib import Path

source = Path(sys.argv[1])
target = Path(sys.argv[2])
if not source.is_file():
    raise SystemExit("cache privado ausente")
with sqlite3.connect(source) as connection:
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    entries = int(connection.execute("SELECT COUNT(*) FROM stream_cache").fetchone()[0])
if entries <= 0:
    raise SystemExit("cache privado vazio")
for suffix in ("-wal", "-shm"):
    Path(f"{source}{suffix}").unlink(missing_ok=True)
    Path(f"{target}{suffix}").unlink(missing_ok=True)
os.replace(source, target)
target.chmod(0o600)
PY
  then
    echo "$(date '+%F %T %Z') cache privado ausente, vazio ou inválido: ${RUN_CACHE}" >>"$RUNNER_LOG"
    rc=1
  else
    "${VENV}/bin/python" "$ROOT/tools/ci/full_validation_guard.py" record \
      --root "$ROOT" --state "$FULL_STATE" --preset "$FULL_PRESET" >/dev/null
  fi
fi
if [ "$published" -eq 1 ] && [ "$rc" -ne 0 ]; then
  echo "$(date '+%F %T %Z') pós-check de integridade falhou rc=${rc}; iniciando rollback" \
    >>"$RUNNER_LOG"
  if "${VENV}/bin/python" "$ROOT/streamworks" cli snapshot-rollback --apply \
    >>"$RUNNER_LOG" 2>&1; then
    rollback_status="executado"
  else
    rollback_status="falhou"
  fi
fi
set -e

# Derivados do snapshot (playlist do Brasil e índice único de canais) em todo
# run publicado, qualquer que seja o gatilho: ver tools/ci/post_publish.sh.
if [ "$rc" -eq 0 ]; then
  "${ROOT}/tools/ci/post_publish.sh" "$RUNNER_LOG" || true
fi

elapsed=$(( $(date +%s) - started ))
duration="$(printf '%dh%02dm' $((elapsed / 3600)) $(((elapsed % 3600) / 60)))"
if [ "$rc" -eq 0 ]; then
  run_terminal_status="completed"
else
  run_terminal_status="failed"
fi
run_state finish \
  --run-id "$RUN_UUID" --status "$run_terminal_status" --exit-code "$rc" \
  --duration "$duration" --report "$GATE_REPORT"

if [ "$rc" -eq 0 ]; then
  count="$(grep -c '^#EXTINF' "${ROOT}/playlists/current/functional.m3u" 2>/dev/null || echo 0)"
  mapfile -t gate_metrics < <(
    "${VENV}/bin/python" - "$GATE_REPORT" "$NUMBER_FORMAT_DIR" <<'PY'
import json
import sys

sys.path.insert(0, sys.argv[2])
from iptv_number_format import fmt_int

try:
    metrics = json.load(open(sys.argv[1], encoding="utf-8"))["metrics"]
except (OSError, KeyError, TypeError, json.JSONDecodeError):
    metrics = {}
for key in (
    "sources_tested", "epgs_tested", "streams_tested", "streams_published",
    "profiles_total", "logos_accessible", "snapshot_files_verified",
    "streams_valid", "streams_held",
):
    # AUD-47: contagem do Telegram com ponto de milhar; ausente segue "?".
    print(fmt_int(metrics.get(key)))
PY
  )
  notificar completed --success "Full-validation concluída" \
    "Run: ${RUN_UUID}
Duração: ${duration}
Fontes testadas: ${gate_metrics[0]:-?}
EPGs testados: ${gate_metrics[1]:-?}
Streams testados: ${gate_metrics[2]:-?}
Streams publicados (inclui histerese): ${gate_metrics[3]:-$count}
Confirmados agora: ${gate_metrics[7]:-?}
Mantidos por histórico: ${gate_metrics[8]:-?}
Perfis: ${gate_metrics[4]:-?}
Logos acessíveis: ${gate_metrics[5]:-?}
Hashes verificados: ${gate_metrics[6]:-?}"
  echo "$(date '+%F %T %Z') sucesso duration=${duration} functional=${count}" \
    | tee -a "$RUNNER_LOG"
else
  failed_cache="${BACKUP_DIR}/validation_cache-failed-${RUN_ID}.db"
  if [ -f "$RUN_CACHE" ]; then
    mv "$RUN_CACHE" "$failed_cache"
  fi
  rm -f "${RUN_CACHE}-wal" "${RUN_CACHE}-shm"
  [ ! -f "$failed_cache" ] || gzip -f "$failed_cache"
  cache_status="preservado sem substituição"
  failure_detail="pipeline ou gate sem detalhe estruturado"
  detail_report="$GATE_REPORT"
  if [ ! -s "$detail_report" ]; then
    quality_report="$(find "$ROOT/data/reports" -type f -name "quality-${RUN_UUID}.json" -print -quit 2>/dev/null || true)"
    [ -z "$quality_report" ] || detail_report="$quality_report"
  fi
  if [ -s "$detail_report" ]; then
    failure_detail="$("${VENV}/bin/python" - "$detail_report" <<'PY'
import json
import sys
try:
    payload = json.load(open(sys.argv[1], encoding="utf-8"))
    failures = payload.get("failures") or payload.get("errors") or []
    print("; ".join(str(item) for item in failures[:3]) or "gate recusou a publicação")
except (OSError, json.JSONDecodeError):
    print("gate sem relatório JSON válido")
PY
)"
  fi
  if [ "$published" -eq 1 ]; then
    publication_status="cutover revertido; rollback ${rollback_status}"
  else
    publication_status="não promovida (fail-closed)"
  fi
  notificar failed --error "Full-validation falhou" \
    "Run: ${RUN_UUID}
Exit: ${rc}
Duração: ${duration}
Publicação: ${publication_status}
Cache anterior: ${cache_status}
Motivo: ${failure_detail}"
  echo "$(date '+%F %T %Z') falha rc=${rc} duration=${duration}; cache ${cache_status}" \
    | tee -a "$RUNNER_LOG"
  if [ -f "$RUNNER_LOG" ] && [ "$(stat -c%s "$RUNNER_LOG")" -lt 10485760 ]; then
    notificar diagnostic-log --file "$RUNNER_LOG"
  fi
fi

exit "$rc"
