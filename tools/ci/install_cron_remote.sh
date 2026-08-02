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
  /^# (02:00|14:00|Watchdog:|ou queda|Backup semanal|Full-validation semanal|Rotação de logs)/ {next}
  /tools\/ci\/(run_pipeline_remote\.sh|run_full_validation_remote\.sh|watchdog\.sh|backup_state\.sh|publish_status\.py|host_block_remote\.sh)/ {next}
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
# Full-validation semanal após a janela noturna de sábado. Usa o mesmo flock;
# se o daily ainda estiver ativo, sai 75 e o watchdog acusa falta de frescor.
30 6 * * 6 ${ROOT}/tools/ci/run_full_validation_remote.sh >> ${ROOT}/logs/full-cron.log 2>&1
# Verifica as duas janelas sem depender do fuso do sistema.
0 9,21 * * * ${ROOT}/tools/ci/watchdog.sh >> ${ROOT}/logs/watchdog.log 2>&1
# Backup após a janela noturna, incluindo cache, catálogo e ponteiros/snapshots.
0 11 * * 0 ${ROOT}/tools/ci/backup_state.sh >> ${ROOT}/logs/backup.log 2>&1
# Saúde das fontes: quarentena + revive na sexta, antes do discovery de sábado.
30 5 * * 5 ${ROOT}/tools/ci/source_health_remote.sh >> ${ROOT}/logs/source-health.log 2>&1
# D5/F2: auto-block diário de hosts em colapso, depois da janela das 14:00.
0 20 * * * ${ROOT}/tools/ci/host_block_remote.sh >> ${ROOT}/logs/host-block.log 2>&1
# Retenção e logs operacionais.
# D2: poda os fatos por run fora da janela que F6 e o cutover precisam.
40 4 * * 1 ${ROOT}/.venv/bin/python ${ROOT}/streamworks cli catalog-prune --keep-runs 10 --history-runs 60 --apply >> ${ROOT}/logs/retention.log 2>&1
0 4 * * * find ${ROOT}/logs -name 'pipeline-*.log' -mtime +14 -delete
10 4 * * * ${ROOT}/.venv/bin/python ${ROOT}/streamworks cli snapshots-prune --keep 10 --apply >> ${ROOT}/logs/retention.log 2>&1
20 4 * * * ${ROOT}/.venv/bin/python ${ROOT}/streamworks cli compress-old --min-age-days 7 >> ${ROOT}/logs/retention.log 2>&1
30 4 * * * find ${ROOT}/data/reports ${ROOT}/playlists/archive -maxdepth 1 -name '*.tar.gz' -mtime +60 -delete 2>/dev/null
0 4 1 * * truncate -s 0 ${ROOT}/logs/cron.log ${ROOT}/logs/manual.log ${ROOT}/logs/watchdog.log ${ROOT}/logs/backup.log ${ROOT}/logs/bot.log ${ROOT}/logs/source-health.log ${ROOT}/logs/retention.log 2>/dev/null
* * * * * ${ROOT}/.venv/bin/python ${ROOT}/tools/ci/publish_status.py >> ${ROOT}/logs/status-publisher.log 2>&1
# END STREAMWORKS MANAGED
EOF

crontab "$TMP"
echo "cron StreamWorks instalado"
