#!/usr/bin/env bash
# C1: retenção diária do droplet sob o mesmo flock do pipeline. Antes eram
# cinco entradas de cron chamando `streamworks cli` direto, sem lock nenhum: a
# poda de snapshots e do catálogo chegou a rodar concorrente ao daily das 02:00
# em três dos sete dias auditados em 2026-08-07. Aqui o lock é tomado uma vez
# e todos os passos correm em sequência.
#
# Cada passo é independente: a falha de um não aborta os outros, e o script sai
# não-zero no fim se qualquer passo falhou.
set -uo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
ENV_FILE="${ROOT}/.env"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

PYTHON="${ROOT}/.venv/bin/python"
NOTIFY="${ROOT}/tools/ci/notify_telegram.sh"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
# O catálogo ampliado levou o daily de 0h59m para 4h22m, então a espera de duas
# horas fazia esta janela (04:00) desistir todo dia enquanto o daily das 02:00
# ainda rodava — e sem poda o catalog.db dobrou (3,0 GB → 6,6 GB em 24 h). Seis
# horas cobrem o pior caso medido com folga (o daily agora começa à 00:00);
# perder a poda é mais caro do que esperar.
LOCK_WAIT="${STREAMWORKS_RETENTION_LOCK_WAIT:-21600}"
LOG_MAX_AGE_DAYS="${STREAMWORKS_LOG_MAX_AGE_DAYS:-14}"
ARCHIVE_MAX_AGE_DAYS="${STREAMWORKS_ARCHIVE_MAX_AGE_DAYS:-60}"
INTERMEDIATE_MAX_AGE_DAYS="${STREAMWORKS_INTERMEDIATE_MAX_AGE_DAYS:-14}"
# V4-ARTIFACT-STORAGE (2026-11-14): 16 dias de raw+merged+normalized somavam
# 29 GB (~2 GB/dia). Só o dia corrente de merged/normalized é lido pelo código
# (merge, normalize e o sidecar de aliases dos perfis); o raw alimenta o
# espelho de fetch, que aceita cache de até IPTV_FETCH_MIRROR_MAX_AGE_DAYS (7).
# As janelas abaixo têm precedência sobre INTERMEDIATE_MAX_AGE_DAYS.
RAW_MAX_AGE_DAYS="${STREAMWORKS_RAW_MAX_AGE_DAYS:-${IPTV_FETCH_MIRROR_MAX_AGE_DAYS:-7}}"
DERIVED_MAX_AGE_DAYS="${STREAMWORKS_DERIVED_MAX_AGE_DAYS:-1}"
RUN_CACHE_MAX_AGE_DAYS="${STREAMWORKS_RUN_CACHE_MAX_AGE_DAYS:-2}"
QUEUE_HISTORY_MAX_AGE_DAYS="${STREAMWORKS_QUEUE_HISTORY_MAX_AGE_DAYS:-30}"
CORRUPT_CATALOG_MAX_AGE_DAYS="${STREAMWORKS_CORRUPT_CATALOG_MAX_AGE_DAYS:-1}"

# R4-CRON-CADENCE: estado observável do job (data/run-state/aux-retention.json).
# O watchdog lê esse estado para alertar e reagendar adiamentos por lock; uma
# falha ao gravar o estado nunca derruba o job.
aux_state() {
  "$PYTHON" "${ROOT}/tools/ci/run_state.py" --root "$ROOT" aux --job retention "$@" \
    >/dev/null 2>&1 || true
}

exec 9>"$PIPELINE_LOCK"
started="$(date +%s)"
if ! flock -w "$LOCK_WAIT" 9; then
  message="Retenção não iniciou: pipeline ativo por mais de ${LOCK_WAIT}s."
  echo "$(date '+%F %T %Z') ${message}"
  if [ -x "$NOTIFY" ]; then
    "$NOTIFY" --warn "Retenção adiada" "$message" || true
  fi
  aux_state --status deferred_lock --lock-waited "$LOCK_WAIT"
  exit 75
fi
waited=$(( $(date +%s) - started ))
aux_state --status started --lock-waited "$waited"

echo "=============================================="
echo "StreamWorks retenção — $(date '+%F %T %Z') (lock aguardado: ${waited}s)"

rc=0
failures=()

step() {
  local label="$1"
  shift
  if "$@"; then
    echo "[ok] ${label}"
  else
    local status=$?
    echo "[falha] ${label} (rc=${status})"
    failures+=("${label} (exit ${status})")
    rc=1
  fi
}

# C6: `full-validation-*.log` ficava fora da retenção e sobrevivia desde julho.
# Os parênteses são obrigatórios: sem eles o `-delete` se aplicaria só ao
# último `-name`.
step "logs de pipeline e full-validation" \
  find "${ROOT}/logs" -maxdepth 1 -type f \
  \( -name 'pipeline-*.log' -o -name 'full-validation-*.log' \
     -o -name 'full-validation-audit-*.json' \) \
  -mtime "+${LOG_MAX_AGE_DAYS}" -delete

# Chamada indiretamente por step().
# shellcheck disable=SC2329
rotate_operational_logs() {
  local max_bytes="${STREAMWORKS_LOG_ROTATE_BYTES:-2097152}"
  local stamp path bytes archive
  stamp="$(date +%Y%m%d-%H%M%S)"
  for name in cron manual watchdog backup bot source-health retention \
    status-publisher host-block full-cron vod-cron telegram-sent; do
    path="${ROOT}/logs/${name}.log"
    [ -f "$path" ] || continue
    bytes="$(stat -c%s "$path")"
    [ "$bytes" -lt "$max_bytes" ] || {
      archive="${path}.${stamp}.gz"
      gzip -c "$path" >"${archive}.tmp"
      chmod --reference="$path" "${archive}.tmp"
      mv "${archive}.tmp" "$archive"
      : >"$path"
    }
  done
  find "${ROOT}/logs" -maxdepth 1 -type f -name '*.log.*.gz' \
    -mtime "+${LOG_MAX_AGE_DAYS}" -delete
}

# Substitui o truncate mensal concorrente: roda sob o lock e só gira arquivos
# acima do orçamento, preservando o histórico recente em gzip.
step "rotação de logs operacionais" rotate_operational_logs

# C10: resíduo de poda manual. `catalog.db.pre-prune` ocupava 3,78 GB desde
# 2026-07-25 sem nenhum código que o referenciasse.
step "cópias .pre-prune do catálogo" \
  find "${ROOT}/data" -maxdepth 1 -type f -name '*.pre-prune' -mtime +7 -delete
# Catálogos diagnosticados como corrompidos são úteis só durante a investigação.
# Um prazo curto evita manter dezenas de GiB sem retenção depois da restauração.
step "catálogos corrompidos já diagnosticados" \
  find "${ROOT}/data" -maxdepth 1 -type f -name 'catalog-corrupt-*.db*' \
  -mtime "+${CORRUPT_CATALOG_MAX_AGE_DAYS}" -delete

step "sidecars SQLite residuais de backups" \
  find "${ROOT}/data/backups" -maxdepth 1 -type f \
  \( -name '*.db-wal' -o -name '*.db-shm' \) -delete

# Um daily interrompido (OOM, reboot, SIGTERM) deixa o staging inteiro em disco:
# seis diretórios somavam 1,3 GB em 2026-08-12. Aqui o lock do pipeline já está
# retido, portanto nenhum daily/full está ativo e todo staging é residual.
# A busca parte de ``playlists`` e filtra por ``-path``: apontar direto para
# ``.staging`` faria o passo falhar quando nenhum daily tivesse criado o
# diretório ainda.
step "staging residual de execuções interrompidas" \
  find "${ROOT}/playlists" -mindepth 2 -maxdepth 2 -type d \
  -path '*/.staging/*' -exec rm -rf {} +

step "poda de snapshots" \
  "$PYTHON" "${ROOT}/streamworks" cli snapshots-prune --keep 10 --apply

step "compressão de relatórios antigos" \
  "$PYTHON" "${ROOT}/streamworks" cli compress-old --min-age-days 7

# Raw/merged/normalized são intermediários regeneráveis. Snapshots publicados,
# relatórios e caches de rollback têm retenção independente e não entram aqui.
# Invocada indiretamente pelo wrapper step.
# shellcheck disable=SC2329
prune_intermediates() {
  local area age
  for area in raw merged normalized; do
    case "$area" in
      raw) age="$RAW_MAX_AGE_DAYS" ;;
      *) age="$DERIVED_MAX_AGE_DAYS" ;;
    esac
    [ "$age" -le "$INTERMEDIATE_MAX_AGE_DAYS" ] || age="$INTERMEDIATE_MAX_AGE_DAYS"
    [ ! -d "${ROOT}/data/${area}" ] || find "${ROOT}/data/${area}" \
      -mindepth 1 -maxdepth 1 -type d -mtime "+${age}" \
      -exec rm -rf {} +
  done
}
step "intermediários raw/merged/normalized" prune_intermediates

# Invocada indiretamente pelo wrapper step.
# shellcheck disable=SC2329
prune_run_caches() {
  [ ! -d "${ROOT}/data/validation-cache-runs" ] || find \
    "${ROOT}/data/validation-cache-runs" -maxdepth 1 -type f \
    -name 'validation_cache-full-*.db*' -mtime "+${RUN_CACHE_MAX_AGE_DAYS}" -delete
}
step "caches privados de runs interrompidos" prune_run_caches

# Invocada indiretamente pelo wrapper step.
# shellcheck disable=SC2329
prune_queue_history() {
  [ ! -d "${ROOT}/data/pipeline-queue/history" ] || find \
    "${ROOT}/data/pipeline-queue/history" -maxdepth 1 -type f -name '*.json' \
    -mtime "+${QUEUE_HISTORY_MAX_AGE_DAYS}" -delete
}
step "histórico da fila de pipelines" prune_queue_history

step "arquivos comprimidos fora da janela" \
  find "${ROOT}/data/reports" "${ROOT}/playlists/archive" -maxdepth 1 \
  -name '*.tar.gz' -mtime "+${ARCHIVE_MAX_AGE_DAYS}" -delete

# C10: era semanal (segunda 04:40) enquanto o pipeline grava dois runs por dia,
# então a janela de 10 runs virava 22 antes da poda seguinte — e
# `stream_origins` responde por 70% do catálogo.
step "poda de fatos por run do catálogo" \
  "$PYTHON" "${ROOT}/streamworks" cli catalog-prune \
  --keep-runs 10 --history-runs 60 --apply

# Sem sqlite_stat1 o planner escolhe plano às cegas em tabelas de milhões de
# linhas. ANALYZE é barato depois da poda, quando o banco já está menor.
step "estatísticas do catálogo (ANALYZE)" \
  "$PYTHON" -c "
import sqlite3, sys
from pathlib import Path

path = Path(sys.argv[1]) / 'data' / 'catalog.db'
if not path.exists():
    raise SystemExit(0)
with sqlite3.connect(path) as conn:
    conn.execute('ANALYZE')
" "$ROOT"

echo "fim: $(date '+%F %T %Z') rc=${rc}"
if [ "$rc" -eq 0 ]; then
  aux_state --status completed --exit-code 0
else
  aux_state --status failed --exit-code "$rc"
fi
if [ "$rc" -ne 0 ] && [ -x "$NOTIFY" ]; then
  details="$(printf '%s; ' "${failures[@]}")"
  "$NOTIFY" --error "Retenção falhou" \
    "Uma ou mais etapas falharam: ${details%'; '}. As demais etapas foram executadas; veja logs/retention.log." || true
fi
exit "$rc"
