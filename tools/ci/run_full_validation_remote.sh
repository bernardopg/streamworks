#!/usr/bin/env bash
# Validação exaustiva do catálogo no droplet.
#
# Diferenças para o pipeline diário:
# - cria um cache SQLite novo, preservando o anterior em data/backups/;
# - testa todas as URLs: preflight HTTP assíncrono e ffmpeg nos endpoints vivos;
# - desativa backoff, prefilter e circuit breaker coletivos por host;
# - usa o preset overnight (8 workers, timeout de 60s);
# - publica pelo mesmo `daily` atômico do cron, mas sem discovery;
# - compartilha lock com cron, bot e pipeline diário.

set -euo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
VENV="${ROOT}/.venv"
ENV_FILE="${ROOT}/.env"
LOG_DIR="${ROOT}/logs"
BACKUP_DIR="${ROOT}/data/backups"
CACHE="${ROOT}/data/validation_cache.db"
RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUNNER_LOG="${LOG_DIR}/full-validation-runner-${RUN_ID}.log"
GATE_REPORT="${LOG_DIR}/full-validation-audit-${RUN_ID}.json"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
NOTIFY_SCRIPT="${ROOT}/tools/ci/notify_telegram.sh"

mkdir -p "$LOG_DIR" "$BACKUP_DIR"

oom_kills() {
  journalctl -k -b --no-pager 2>/dev/null \
    | grep -c "Out of memory: Killed process" || true
}
oom_before="$(oom_kills)"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

notificar() {
  [ -x "$NOTIFY_SCRIPT" ] || return 0
  "$NOTIFY_SCRIPT" "$@" || true
}

# C3: perder o job custa sete dias. Quatro horas cobrem inclusive a cauda do
# maior daily histórico; após a quarentena de fontes sem rendimento, a full
# volta a caber antes da janela das 14:00 mesmo quando começa atrasada.
LOCK_WAIT="${STREAMWORKS_FULL_LOCK_WAIT:-14400}"
exec 9>"$PIPELINE_LOCK"
lock_started="$(date +%s)"
if ! flock -w "$LOCK_WAIT" 9; then
  message="Full-validation não iniciou: ${PIPELINE_LOCK} ocupado por mais de ${LOCK_WAIT}s."
  echo "$(date '+%F %T %Z') $message" | tee -a "$RUNNER_LOG"
  notificar --warn "Full-validation adiada" "$message"
  exit 75
fi
echo "$(date '+%F %T %Z') lock adquirido waited=$(( $(date +%s) - lock_started ))s" \
  | tee -a "$RUNNER_LOG"
echo "started_at=$(date -Is)" | tee -a "$RUNNER_LOG"

backup_cache="${BACKUP_DIR}/validation_cache-pre-full-${RUN_ID}.db"
cache_backup_created=0
if [ -f "$CACHE" ]; then
  "${VENV}/bin/python" - "$CACHE" "$backup_cache" <<'PY'
import sqlite3
import sys

source = sqlite3.connect(sys.argv[1])
target = sqlite3.connect(sys.argv[2])
with target:
    source.backup(target)
target.close()
source.close()
PY
  gzip -f "$backup_cache"
  cache_backup_created=1
  rm -f "$CACHE" "${CACHE}-wal" "${CACHE}-shm"
fi

# Máxima cobertura sem colapsar o host: o preflight HTTP assíncrono rejeita
# endpoints comprovadamente mortos antes do decoder; respostas vivas seguem
# obrigatoriamente ao ffmpeg. Nenhuma fonte/URL é pulada por backoff, prefilter
# ou circuit breaker. Cada ffmpeg recebe teto próprio porque payloads malformados
# já consumiram ~1 GiB por processo e acionaram o OOM killer no droplet de 4 GiB.
export IPTV_HTTP_PREFLIGHT=1
export IPTV_ACTIVE_PROBE=1
export IPTV_DISCOVER_FETCH_BACKOFF=0
# Cobertura total: inclui as fontes reservadas (mode=exhaustive) que o daily
# deixa de fora por custarem centenas de milhares de entradas sem publicar nada.
export IPTV_FETCH_EXHAUSTIVE_SOURCES=1
export IPTV_HOST_PREFILTER=0
export IPTV_HOST_CIRCUIT_BREAKER=0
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

started="$(date +%s)"
notificar --info "Full-validation iniciada" \
  "Todas as URLs serão testadas ativamente. O cache anterior foi preservado."

set +e
# O comando legado `full-validation` escrevia `playlists/current` em quatro
# runs parciais (merge/normalize/validate/profiles), sem avançar current.json.
# Durante horas, desktop e Android conectado recebiam gerações diferentes. O
# daily usa um único run_id, staging e cutover atômico; o cache vazio e as
# variáveis acima preservam a cobertura exaustiva desta rotina.
"${VENV}/bin/python" "$ROOT/streamworks" cli daily --preset overnight --no-discover \
  >>"$RUNNER_LOG" 2>&1
rc=$?
published=0
rollback_status="não necessário"
if [ "$rc" -eq 0 ]; then
  published=1
  "${VENV}/bin/python" "$ROOT/tools/ci/validate_full_run.py" --root "$ROOT" \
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
if [ "$published" -eq 1 ] && [ "$rc" -ne 0 ]; then
  echo "$(date '+%F %T %Z') gate pós-publicação falhou rc=${rc}; iniciando rollback" \
    >>"$RUNNER_LOG"
  if "${VENV}/bin/python" "$ROOT/streamworks" cli snapshot-rollback --apply \
    >>"$RUNNER_LOG" 2>&1; then
    rollback_status="executado"
  else
    rollback_status="falhou"
  fi
fi
set -e

elapsed=$(( $(date +%s) - started ))
duration="$(printf '%dh%02dm' $((elapsed / 3600)) $(((elapsed % 3600) / 60)))"

if [ "$rc" -eq 0 ]; then
  count="$(grep -c '^#EXTINF' "${ROOT}/playlists/current/functional.m3u" 2>/dev/null || echo 0)"
  mapfile -t gate_metrics < <(
    "${VENV}/bin/python" - "$GATE_REPORT" <<'PY'
import json
import sys
try:
    metrics = json.load(open(sys.argv[1], encoding="utf-8"))["metrics"]
except (OSError, KeyError, TypeError, json.JSONDecodeError):
    metrics = {}
for key in (
    "sources_tested", "epgs_tested", "streams_tested", "streams_published",
    "profiles_total", "logos_accessible", "snapshot_files_verified",
):
    print(metrics.get(key, "?"))
PY
  )
  notificar --success "Full-validation concluída" \
    "Duração: ${duration}
Fontes testadas: ${gate_metrics[0]:-?}
EPGs testados: ${gate_metrics[1]:-?}
Streams testados: ${gate_metrics[2]:-?}
Streams publicados: ${gate_metrics[3]:-$count}
Perfis: ${gate_metrics[4]:-?}
Logos acessíveis: ${gate_metrics[5]:-?}
Hashes verificados: ${gate_metrics[6]:-?}
OOM: nenhum"
  echo "$(date '+%F %T %Z') sucesso duration=${duration} functional=${count}" \
    | tee -a "$RUNNER_LOG"
else
  failed_cache="${BACKUP_DIR}/validation_cache-failed-${RUN_ID}.db"
  if [ -f "$CACHE" ]; then
    mv "$CACHE" "$failed_cache"
  fi
  rm -f "${CACHE}-wal" "${CACHE}-shm"
  [ ! -f "$failed_cache" ] || gzip -f "$failed_cache"
  cache_status="não havia cache anterior"
  if [ "$cache_backup_created" -eq 1 ] && [ -f "${backup_cache}.gz" ]; then
    gzip -cd "${backup_cache}.gz" > "$CACHE"
    cache_status="restaurado"
  fi
  failure_detail="pipeline ou gate sem detalhe estruturado"
  if [ -s "$GATE_REPORT" ]; then
    failure_detail="$("${VENV}/bin/python" - "$GATE_REPORT" <<'PY'
import json
import sys
try:
    failures = json.load(open(sys.argv[1], encoding="utf-8")).get("failures", [])
    print("; ".join(str(item) for item in failures[:3]) or "gate recusou a publicação")
except (OSError, json.JSONDecodeError):
    print("gate sem relatório JSON válido")
PY
)"
  fi
  notificar --error "Full-validation falhou" \
    "Exit: ${rc}
Duração: ${duration}
Rollback: ${rollback_status}
Cache anterior: ${cache_status}
Motivo: ${failure_detail}"
  echo "$(date '+%F %T %Z') falha rc=${rc} duration=${duration}; cache ${cache_status}" \
    | tee -a "$RUNNER_LOG"
  if [ -f "$RUNNER_LOG" ] && [ "$(stat -c%s "$RUNNER_LOG")" -lt 10485760 ]; then
    notificar --file "$RUNNER_LOG"
  fi
fi

exit "$rc"
