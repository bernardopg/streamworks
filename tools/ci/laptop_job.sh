#!/usr/bin/env bash
# Roda um job do pipeline na máquina de cálculo (laptop) e publica o resultado.
#
# Chamado pelos timers do systemd do usuário (deploy/systemd/laptop/):
#   streamworks-job@daily.timer → laptop_job.sh daily
#
# Cada job é um "docker compose run" do serviço scheduler com o mesmo script
# que o cron do container usava, então locks (/run/lock no volume
# streamworks-locks), notificações e relatórios seguem iguais. Depois dos jobs
# que mudam o catálogo, tools/ci/publish_to_host.sh leva o snapshot ao host de
# publicação; o timer streamworks-job@publish repete a publicação a cada poucos
# minutos, o que cobre também os runs disparados pelo bot.
#
# Uso: laptop_job.sh <daily|full|vod|source-health|host-block|retention|backup|watchdog|publish>
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE=(
  docker compose
  --project-name streamworks
  -f "${REPO}/deploy/docker/compose.yml"
  -f "${REPO}/deploy/docker/compose.laptop.yml"
)

job="${1:-}"
slot=""
publish_after=0
case "$job" in
  daily)
    script="run_pipeline_remote.sh"
    slot="daily-laptop"
    publish_after=1
    ;;
  full)
    script="run_full_validation_remote.sh"
    slot="weekly-full"
    publish_after=1
    ;;
  vod)
    script="run_vod_remote.sh"
    slot="weekly-vod"
    publish_after=1
    ;;
  source-health) script="source_health_remote.sh" ;;
  host-block) script="host_block_remote.sh" ;;
  retention) script="retention_remote.sh" ;;
  backup) script="backup_state.sh" ;;
  watchdog) script="watchdog.sh" ;;
  publish) exec "${REPO}/tools/ci/publish_to_host.sh" ;;
  *)
    echo "uso: $0 <daily|full|vod|source-health|host-block|retention|backup|watchdog|publish>" >&2
    exit 2
    ;;
esac

# O DNS dos jobs é o unbound da stack (172.28.0.53); sobe se não estiver.
"${COMPOSE[@]}" up -d --no-build unbound >/dev/null

rc=0
"${COMPOSE[@]}" run --rm --no-deps -T \
  --user streamworks \
  --name "streamworks-job-${job}" \
  -e "STREAMWORKS_RUN_SLOT=${slot:-$job}" \
  scheduler "/opt/streamworks/tools/ci/${script}" || rc=$?

if [ "$publish_after" -eq 1 ]; then
  # Publicar é idempotente: sem snapshot novo, só o status vai ao host.
  "${REPO}/tools/ci/publish_to_host.sh" || echo "publicação falhou; o timer tenta de novo" >&2
fi
exit "$rc"
