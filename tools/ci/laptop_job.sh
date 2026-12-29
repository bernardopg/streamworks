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
# O job "guide" monta aqui o índice do guia de programação (dezenas de XMLTV,
# trabalho de CPU) e a publicação o leva ao host, que só o carrega.
#
# Uso: laptop_job.sh <daily|full|vod|guide|source-health|host-block|retention|backup|watchdog|publish>
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# AUD-13: o checkout de trabalho não roda job; o lançador reexecuta este script
# a partir da exportação do main. STREAMWORKS_JOB_FROM_CHECKOUT=1 força o
# checkout (depuração local).
if [ -z "${STREAMWORKS_FROM_MAIN:-}" ] && [ "${STREAMWORKS_JOB_FROM_CHECKOUT:-0}" != "1" ]; then
  exec "${REPO}/tools/ci/run_from_main.sh" "$@"
fi
# Operações git vêm do checkout: a exportação não tem .git.
GIT_REPO="${STREAMWORKS_REPO:-$REPO}"
COMPOSE=(
  docker compose
  --project-name streamworks
  -f "${REPO}/deploy/docker/compose.yml"
  -f "${REPO}/deploy/docker/compose.laptop.yml"
)

# Cadência por tipo de run (PIPE-04): o ajuste STREAMWORKS_CADENCE_* do .env ou
# da UI vira drop-in dos timers. Roda antes da agenda para ela já sair com o
# horário novo; falha aqui nunca impede o job.
sync_cadence() {
  python3 "${REPO}/tools/ci/job_cadence.py" --env "${REPO}/deploy/docker/.env" ||
    echo "cadência dos timers não aplicada" >&2
}
sync_cadence

# Agenda dos timers para o /agenda do bot: ele roda em contêiner e não enxerga
# o systemd do usuário. Falha aqui nunca impede o job.
write_schedule() {
  local data_dir
  data_dir="$(grep -E '^STREAMWORKS_DATA_DIR=' "${REPO}/deploy/docker/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"')"
  if [ -z "$data_dir" ] || [ ! -d "${data_dir}/run-state" ]; then
    return 0
  fi
  systemctl --user list-timers 'streamworks-job@*' --all --output=json 2>/dev/null |
    python3 "${REPO}/tools/ci/schedule_snapshot.py" "${data_dir}/run-state/schedule.json" ||
    echo "agenda dos timers não gravada" >&2
}
write_schedule

# OPS-08: o notebook liga antes do Wi-Fi e às vezes está no ponto de acesso do
# celular. O porteiro espera a rede e adia o job que gastaria o plano de dados;
# o batimento retoma os adiados. Falha do porteiro nunca impede o job.
network_gate() {
  local data_dir
  data_dir="$(grep -E '^STREAMWORKS_DATA_DIR=' "${REPO}/deploy/docker/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"')"
  if [ -z "$data_dir" ] || [ ! -d "${data_dir}/run-state" ]; then
    return 0
  fi
  python3 "${REPO}/tools/ci/network_gate.py" --state "${data_dir}/run-state/network-deferred" "$@"
}

resume_deferred() {
  local deferred
  while IFS= read -r deferred; do
    echo "rede de volta: retomando ${deferred}" >&2
    systemctl --user start --no-block "streamworks-job@${deferred}.service" ||
      echo "não foi possível retomar ${deferred}" >&2
  done < <(network_gate resume)
}

job="${1:-}"
slot=""
script=""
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
  guide)
    publish_after=1
    ;;
  source-health) script="source_health_remote.sh" ;;
  host-block) script="host_block_remote.sh" ;;
  retention) script="retention_remote.sh" ;;
  backup) script="backup_state.sh" ;;
  watchdog) script="watchdog.sh" ;;
  # Mantenha o publish manual e os timers antigos durante a transição.
  publish) exec "${REPO}/tools/ci/publish_to_host.sh" ;;
  heartbeat)
    resume_deferred
    exec "${REPO}/tools/ci/publish_to_host.sh" --heartbeat
    ;;
  *)
    echo "uso: $0 <daily|full|vod|guide|source-health|host-block|retention|backup|watchdog|publish|heartbeat>" >&2
    exit 2
    ;;
esac

# Antes da imagem: o build também baixa. Adiado não é falha da unit.
gate_rc=0
network_gate gate "$job" || gate_rc=$?
if [ "$gate_rc" -eq 75 ]; then
  exit 0
fi

# A imagem leva o código (COPY no Dockerfile): sem rebuild, um merge no main só
# valeria quando alguém lembrasse de rodar "docker compose build". Aqui a
# imagem é reconstruída quando o commit gravado nela difere do origin/main, a
# partir de uma exportação do origin/main (tools/ci/export_main.sh) e não deste
# checkout: os timers rodam os scripts daqui, e com o checkout num branch de
# trabalho a imagem antes ficava parada. O que vai para os runs é só o que está
# no main. Um build por vez, e a exportação é a mesma do deploy_host.sh.
DATA_DIR_ENV="$(grep -E '^STREAMWORKS_DATA_DIR=' "${REPO}/deploy/docker/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"')"
DEPLOY_WORK="${STREAMWORKS_DEPLOY_WORKDIR:-$(dirname "${DATA_DIR_ENV:-/tmp/streamworks/data}")/deploy/main}"
MAIN_REVISION=""
refresh_image() {
  local image current
  # Rodando da exportação, a revisão dela é o main que vale (mesmo com o GitHub
  # fora do ar); do checkout, pergunta ao remoto.
  if [ -f "${REPO}/.revision" ]; then
    MAIN_REVISION="$(cat "${REPO}/.revision")"
  else
    MAIN_REVISION="$(git -C "$GIT_REPO" ls-remote origin refs/heads/main 2>/dev/null | cut -f1)" || true
  fi
  if [ -z "$MAIN_REVISION" ]; then
    echo "aviso: origin/main inacessível; o job segue na imagem atual" >&2
    return 0
  fi
  image="$(grep -m 1 '^streamworks-local:' < <("${COMPOSE[@]}" config --images 2>/dev/null))" || return 0
  current="$(docker image inspect "$image" \
    --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' 2>/dev/null || true)"
  if [ "$current" = "$MAIN_REVISION" ]; then
    return 0
  fi
  echo "imagem ${image} em ${current:-sem revisão}; reconstruindo no main ${MAIN_REVISION:0:12}" >&2
  (
    flock 9
    if [ -f "${REPO}/.revision" ]; then
      # Já é a exportação: reexportar trocaria este script enquanto ele roda.
      rev="$MAIN_REVISION"
    else
      rev="$(STREAMWORKS_REPO="$GIT_REPO" "${REPO}/tools/ci/export_main.sh" "$DEPLOY_WORK")" || exit 1
    fi
    STREAMWORKS_REVISION="$rev" docker compose --project-name streamworks \
      --env-file "${REPO}/deploy/docker/.env" \
      -f "${DEPLOY_WORK}/deploy/docker/compose.yml" \
      -f "${DEPLOY_WORK}/deploy/docker/compose.laptop.yml" \
      build scheduler >&2
  ) 9>"${XDG_RUNTIME_DIR:-/tmp}/streamworks-main-export.lock" || {
    echo "rebuild da imagem falhou; o job segue na imagem atual" >&2
    return 0
  }
  recreate_services
}

# Runner da fila e bot são contêineres permanentes: sem recriá-los, runs pedidos
# pelo bot ou pela UI seguiam na imagem antiga depois de todo rebuild (AUD-13).
# Só com a fila ociosa, para não matar um run em andamento.
recreate_services() {
  local data_dir running
  data_dir="$(grep -E '^STREAMWORKS_DATA_DIR=' "${REPO}/deploy/docker/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"')"
  running="${data_dir:-/nonexistent}/pipeline-queue/running"
  if [ -d "$running" ] && [ -n "$(ls -A "$running" 2>/dev/null)" ]; then
    echo "fila com run em andamento; runner e bot ficam para o próximo job" >&2
    return 0
  fi
  "${COMPOSE[@]}" --profile telegram up -d --no-deps --no-build \
    pipeline-runner telegram-bot >&2 ||
    echo "runner e bot não foram recriados" >&2
}

# OPS-03: checkout e imagem que rodam os jobs, para a aba Operações do Hub. O
# publish_status.py leva o arquivo ao host dentro do pipeline-status.json.
write_versions() {
  local data_dir head branch dirty image revision
  data_dir="$(grep -E '^STREAMWORKS_DATA_DIR=' "${REPO}/deploy/docker/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"')"
  if [ -z "$data_dir" ] || [ ! -d "${data_dir}/run-state" ]; then
    return 0
  fi
  dirty=()
  if [ -f "${REPO}/.revision" ]; then
    # O código que roda é a exportação do main, sem checkout nem sujeira.
    head="$(cat "${REPO}/.revision")"
    branch="main"
  else
    head="$(git -C "$GIT_REPO" rev-parse HEAD 2>/dev/null || true)"
    branch="$(git -C "$GIT_REPO" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
    if [ -n "$(git -C "$GIT_REPO" status --porcelain 2>/dev/null)" ]; then
      dirty=(--dirty)
    fi
  fi
  image="$(grep -m 1 '^streamworks-local:' < <("${COMPOSE[@]}" config --images 2>/dev/null))" || image=""
  revision=""
  if [ -n "$image" ]; then
    revision="$(docker image inspect "$image" \
      --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' 2>/dev/null || true)"
  fi
  python3 "${REPO}/tools/ci/run_state.py" --root "$(dirname "$data_dir")" compute-versions \
    --checkout "$head" --branch "$branch" "${dirty[@]}" --main "$MAIN_REVISION" \
    --image "$image" --image-revision "$revision" >/dev/null ||
    echo "versões do cálculo não gravadas" >&2
}

if [ "${job:-}" != publish ]; then
  refresh_image
  write_versions
fi

# O DNS dos jobs é o unbound da stack (172.28.0.53); sobe se não estiver.
"${COMPOSE[@]}" up -d --no-build unbound >/dev/null

if [ "$job" = guide ]; then
  command=(
    /opt/streamworks/.venv/bin/python /opt/streamworks/src/hub_guide.py build
    --playlist /opt/streamworks/playlists/current/functional.m3u
    --output /opt/streamworks/data/guide/index.json.gz
  )
else
  command=("/opt/streamworks/tools/ci/${script}")
fi

rc=0
"${COMPOSE[@]}" run --rm --no-deps -T \
  --user streamworks \
  --name "streamworks-job-${job}" \
  -e "STREAMWORKS_RUN_SLOT=${slot:-$job}" \
  -e STREAMWORKS_JOB_EPHEMERAL=1 \
  scheduler "${command[@]}" || rc=$?

# Jobs auxiliares que o watchdog pediu para relançar: o contêiner dele acaba
# junto com ele, então o relançamento é daqui, pela unit do próprio job.
if [ "$job" = watchdog ]; then
  data_dir="$(grep -E '^STREAMWORKS_DATA_DIR=' "${REPO}/deploy/docker/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"')"
  pending="${data_dir}/run-state/aux-reschedule.list"
  if [ -n "$data_dir" ] && [ -f "$pending" ]; then
    mapfile -t aux_jobs < <(sort -u "$pending")
    rm -f "$pending"
    for aux in "${aux_jobs[@]}"; do
      case "$aux" in
        retention | source-health | host-block | backup)
          systemctl --user start --no-block "streamworks-job@${aux}.service" ||
            echo "não foi possível relançar ${aux}" >&2
          ;;
        *) echo "pedido de relançamento ignorado: ${aux}" >&2 ;;
      esac
    done
  fi
fi

if [ "$rc" -eq 0 ] && [ "$publish_after" -eq 1 ]; then
  # Publicar é idempotente: o batimento cuida da fila e do status.
  "${REPO}/tools/ci/publish_to_host.sh" --if-changed || echo "publicação falhou; o timer tenta de novo" >&2
fi
exit "$rc"
