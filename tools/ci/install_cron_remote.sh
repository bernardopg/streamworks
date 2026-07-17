#!/usr/bin/env bash
# Instala o bloco cron administrado pelo repositório no droplet.
set -euo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT

# Preserva entradas de terceiros, removendo somente o bloco que este script
# controla. Isso torna deploy idempotente e evita cron duplicado.
crontab -l 2>/dev/null | awk '
  /^# BEGIN STREAMWORKS MANAGED$/ {inside=1; next}
  /^# END STREAMWORKS MANAGED$/ {inside=0; next}
  /^# StreamWorks Pipeline/ {next}
  /^# (02:00|14:00|Watchdog:|ou queda|Backup semanal|Rotação de logs)/ {next}
  /tools\/ci\/(run_pipeline_remote\.sh|watchdog\.sh|backup_state\.sh|publish_status\.py)/ {next}
  /find \/opt\/streamworks\/logs -name/ {next}
  /truncate -s 0 \/opt\/streamworks\/logs/ {next}
  !inside {print}
' >"$TMP" || true

cat >>"$TMP" <<EOF
# BEGIN STREAMWORKS MANAGED
CRON_TZ=Europe/Berlin
# Snapshot atômico e catálogo no mesmo run_id. A rodada da tarde pula discovery.
0 2 * * * ${ROOT}/tools/ci/run_pipeline_remote.sh >> ${ROOT}/logs/cron.log 2>&1
0 14 * * * ${ROOT}/tools/ci/run_pipeline_remote.sh >> ${ROOT}/logs/cron.log 2>&1
# Verifica as duas janelas sem depender do fuso do sistema.
0 9,21 * * * ${ROOT}/tools/ci/watchdog.sh >> ${ROOT}/logs/watchdog.log 2>&1
# Backup após a janela noturna, incluindo cache, catálogo e ponteiros/snapshots.
0 11 * * 0 ${ROOT}/tools/ci/backup_state.sh >> ${ROOT}/logs/backup.log 2>&1
# Retenção e logs operacionais.
0 4 * * * find ${ROOT}/logs -name 'pipeline-*.log' -mtime +14 -delete
0 4 1 * * truncate -s 0 ${ROOT}/logs/cron.log ${ROOT}/logs/manual.log ${ROOT}/logs/watchdog.log ${ROOT}/logs/backup.log ${ROOT}/logs/bot.log 2>/dev/null
* * * * * ${ROOT}/.venv/bin/python ${ROOT}/tools/ci/publish_status.py >> ${ROOT}/logs/status-publisher.log 2>&1
# END STREAMWORKS MANAGED
EOF

crontab "$TMP"
echo "cron StreamWorks instalado"
