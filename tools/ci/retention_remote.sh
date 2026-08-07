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
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
# Duas horas cobrem o pior daily observado (3h39 iniciado às 02:00) com folga
# sobre o horário desta janela (04:00).
LOCK_WAIT="${STREAMWORKS_RETENTION_LOCK_WAIT:-7200}"
LOG_MAX_AGE_DAYS="${STREAMWORKS_LOG_MAX_AGE_DAYS:-14}"
ARCHIVE_MAX_AGE_DAYS="${STREAMWORKS_ARCHIVE_MAX_AGE_DAYS:-60}"

exec 9>"$PIPELINE_LOCK"
started="$(date +%s)"
if ! flock -w "$LOCK_WAIT" 9; then
  echo "$(date '+%F %T %Z') retenção ignorada: pipeline ativo por mais de ${LOCK_WAIT}s ($PIPELINE_LOCK)"
  exit 75
fi
waited=$(( $(date +%s) - started ))

echo "=============================================="
echo "StreamWorks retenção — $(date '+%F %T %Z') (lock aguardado: ${waited}s)"

rc=0

step() {
  local label="$1"
  shift
  if "$@"; then
    echo "[ok] ${label}"
  else
    local status=$?
    echo "[falha] ${label} (rc=${status})"
    rc=1
  fi
}

# C6: `full-validation-*.log` ficava fora da retenção e sobrevivia desde julho.
# Os parênteses são obrigatórios: sem eles o `-delete` se aplicaria só ao
# último `-name`.
step "logs de pipeline e full-validation" \
  find "${ROOT}/logs" -maxdepth 1 -type f \
  \( -name 'pipeline-*.log' -o -name 'full-validation-*.log' \) \
  -mtime "+${LOG_MAX_AGE_DAYS}" -delete

# C10: resíduo de poda manual. `catalog.db.pre-prune` ocupava 3,78 GB desde
# 2026-07-25 sem nenhum código que o referenciasse.
step "cópias .pre-prune do catálogo" \
  find "${ROOT}/data" -maxdepth 1 -type f -name '*.pre-prune' -mtime +7 -delete

step "poda de snapshots" \
  "$PYTHON" "${ROOT}/streamworks" cli snapshots-prune --keep 10 --apply

step "compressão de relatórios antigos" \
  "$PYTHON" "${ROOT}/streamworks" cli compress-old --min-age-days 7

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
exit "$rc"
