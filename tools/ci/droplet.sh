#!/usr/bin/env bash
# shellcheck disable=SC2029
# Constantes e argumentos locais são expandidos antes de cada comando SSH.
# ─────────────────────────────────────────────────────────────────────────────
# streamworks-droplet: gerencia o droplet da DigitalOcean para o pipeline IPTV.
#
# Comandos:
#   status      — status do droplet e do último pipeline
#   trigger     — dispara o pipeline AGORA (em background no droplet)
#   full        — dispara full-validation overnight sem cache reaproveitado
#   full-status — mostra processo e progresso da validação exaustiva
#   full-watch  — acompanha o log da validação exaustiva
#   logs [N]    — mostra as últimas N linhas do log de hoje (default: 30)
#   watch       — monitora o log em tempo real (tail -f)
#   sync [data] — baixa resultados do droplet para a máquina local
#   deploy      — envia src/, tools/, config/ e entrypoint para o droplet
#   snapshot    — cria snapshot do droplet (backup completo na DO)
#   stop        — desliga o droplet (disk continua cobrado, dados preservados)
#   start       — liga o droplet desligado
#   ip          — mostra o IP público
#   ssh         — abre shell SSH no droplet
#   cost        — estimativa de custo até hoje
#   help        — esta mensagem
#
# Pré-requisitos:
#   - doctl autenticado (doctl auth init)
#   - SSH config: alias "streamworks-do" configurado
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

DROPLET_NAME="streamworks-pipeline"
DROPLET_ROOT="/opt/streamworks"

# Cores
R='\033[0m'; B='\033[1m'; G='\033[0;32m'; Y='\033[0;33m'; C='\033[0;36m'; E='\033[0;31m'

usage() {
  cat << 'USAGE'
streamworks-droplet — gestão do pipeline na DigitalOcean

Comandos:
  status       Status do droplet + último pipeline
  trigger      Dispara o pipeline AGORA (background no droplet)
  full         Full-validation overnight exaustiva (background)
  full-status  Processo e último progresso da full-validation
  full-watch   Acompanha o log da full-validation em tempo real
  logs [N]     Últimas N linhas do log (default: 30)
  watch        Monitora log em tempo real
  sync [data]  Baixa resultados para a máquina local
  deploy       Envia src/, tools/, config/ e entrypoint para o droplet
  snapshot     Cria snapshot do droplet na DigitalOcean (backup completo)
  stop         Desliga o droplet (disk continua cobrado; dados preservados)
  start        Liga o droplet desligado
  restart      Reinicia o droplet
  ip           Mostra o IP público
  ssh          Abre shell SSH
  cost         Estimativa de custo no mês atual
  help         Esta mensagem
USAGE
}

get_droplet_id() {
  doctl compute droplet list --format ID,Name --no-header 2>/dev/null \
    | awk -v name="$DROPLET_NAME" '$2==name{print $1}'
}

get_droplet_status() {
  doctl compute droplet list --format Name,Status --no-header 2>/dev/null \
    | awk -v name="$DROPLET_NAME" '$1==name{print $2}'
}

get_droplet_ip() {
  doctl compute droplet list --format Name,PublicIPv4 --no-header 2>/dev/null \
    | awk -v name="$DROPLET_NAME" '$1==name{print $2}'
}

ensure_doctl() {
  if ! doctl account get >/dev/null 2>&1; then
    echo -e "${E}✗ doctl não autenticado. Rode: doctl auth init${R}"
    exit 1
  fi
}

cmd_status() {
  ensure_doctl
  local id status ip
  id="$(get_droplet_id)"
  if [ -z "$id" ]; then
    echo -e "${E}✗ Droplet '${DROPLET_NAME}' não encontrado.${R}"
    exit 1
  fi
  status="$(get_droplet_status)"
  ip="$(get_droplet_ip)"
  echo -e "${B}═══ Droplet: ${DROPLET_NAME} ═══${R}"
  echo -e "  Status: ${G}${status}${R}"
  echo -e "  IP:     ${C}${ip}${R}"
  echo -e "  Região: fra1 (Frankfurt)"
  echo -e "  Size:   s-2vcpu-4gb (2 vCPU / 4GB / 80GB)"

  if [ "$status" = "active" ]; then
    echo ""
    echo -e "${B}═══ Último pipeline ═══${R}"
    ssh -o ConnectTimeout=5 streamworks-do \
      "ls -t ${DROPLET_ROOT}/logs/pipeline-*.log 2>/dev/null | head -1 | xargs -I{} sh -c 'echo \"Log: {}\"; echo \"Modificado: \$(stat -c %y {} | cut -d. -f1)\"; echo \"---\"; tail -10 {}'" \
      2>/dev/null || echo "  (SSH indisponível — droplet pode estar iniciando)"
  fi
}

cmd_trigger() {
  ensure_doctl
  local status
  status="$(get_droplet_status)"
  if [ "$status" != "active" ]; then
    echo -e "${Y}⚠ Droplet está '${status}'. Iniciando...${R}"
    cmd_start
    echo "Aguardando boot..."
    sleep 30
  fi
  echo -e "${G}▶ Disparando pipeline agora (preset overnight)...${R}"
  ssh streamworks-do \
    "nohup ${DROPLET_ROOT}/tools/ci/run_pipeline_remote.sh >> ${DROPLET_ROOT}/logs/manual.log 2>&1 &" \
    && echo -e "${G}✓ Pipeline iniciado em background no droplet.${R}"
  echo -e "  Use '${B}streamworks-droplet watch${R}' para monitorar."
  echo -e "  Você receberá a notificação no Telegram ao concluir."
}

cmd_full() {
  ensure_doctl
  local status
  status="$(get_droplet_status)"
  if [ "$status" != "active" ]; then
    echo -e "${Y}⚠ Droplet está '${status}'. Iniciando...${R}"
    cmd_start
  fi
  echo -e "${G}▶ Disparando full-validation overnight exaustiva...${R}"
  ssh streamworks-do \
    "nohup ${DROPLET_ROOT}/tools/ci/run_full_validation_remote.sh >> ${DROPLET_ROOT}/logs/full-manual.log 2>&1 &" \
    && echo -e "${G}✓ Full-validation iniciada em background.${R}"
  echo "  O cache anterior será preservado e os crons concorrentes usarão o lock global."
}

cmd_full_status() {
  ssh streamworks-do '
    log=$(ls -t /opt/streamworks/logs/full-validation-runner-*.log 2>/dev/null | head -1)
    echo "═══ Full-validation ═══"
    if pgrep -f "[r]un_full_validation_remote.sh" >/dev/null; then
      echo "Status: RODANDO"
      pgrep -af "[r]un_full_validation_remote.sh" | head -1
    else
      echo "Status: parada"
    fi
    if [ -n "$log" ]; then
      echo "Log: $log"
      stat -c "Modificado: %y | %s bytes" "$log"
      grep -E "^\[info\] validate: [0-9]+/|sucesso duration=|falha rc=" "$log" | tail -5
    fi
  '
}

cmd_full_watch() {
  echo -e "${C}Monitorando a full-validation (Ctrl+C para sair)${R}"
  ssh streamworks-do '
    log=$(ls -t /opt/streamworks/logs/full-validation-runner-*.log 2>/dev/null | head -1)
    [ -n "$log" ] || { echo "Nenhum log de full-validation."; exit 1; }
    tail -f "$log"
  '
}

cmd_logs() {
  local n="${1:-30}"
  local date
  date="$(date +%Y-%m-%d)"
  ssh streamworks-do "tail -n ${n} ${DROPLET_ROOT}/logs/pipeline-${date}.log 2>/dev/null || echo 'Sem log para hoje ainda.'"
}

cmd_watch() {
  local date
  date="$(date +%Y-%m-%d)"
  echo -e "${C}Monitorando ${DROPLET_ROOT}/logs/pipeline-${date}.log (Ctrl+C para sair)${R}"
  echo "─────────────────────────────────────"
  ssh streamworks-do "tail -f ${DROPLET_ROOT}/logs/pipeline-${date}.log 2>/dev/null || tail -f ${DROPLET_ROOT}/logs/manual.log"
}

cmd_sync() {
  local script
  script="$(cd "$(dirname "$0")" && pwd)/sync_results.sh"
  if [ -x "$script" ]; then
    "$script" "$@"
  else
    echo "sync_results.sh não encontrado em $(dirname "$0")"
    exit 1
  fi
}

cmd_deploy() {
  local root expected_version remote_version
  root="$(cd "$(dirname "$0")/../.." && pwd)"
  expected_version="$(sed -n 's/^version = "\([^"]*\)"/\1/p' "$root/pyproject.toml" | head -1)"
  if [ -z "$expected_version" ]; then
    echo -e "${E}✗ Não foi possível ler a versão esperada de pyproject.toml.${R}"
    return 1
  fi
  echo -e "${G}▶ Deploy: ${root} → streamworks-do:${DROPLET_ROOT}${R}"
  local rsync_opts=(-az --info=stats1 --exclude '__pycache__' --exclude '*.pyc')
  rsync "${rsync_opts[@]}" --delete "$root/src/"    streamworks-do:"${DROPLET_ROOT}/src/"
  rsync "${rsync_opts[@]}" --delete "$root/tools/"  streamworks-do:"${DROPLET_ROOT}/tools/"
  # gui_settings.json é local, ignorado pelo Git e pode conter a URL privada.
  # sources.txt e blocked_hosts.txt vivem no droplet: quarentena semanal e
  # /blockhosts do bot mutam esses arquivos lá e o deploy não pode desfazer.
  rsync "${rsync_opts[@]}" --delete --exclude 'gui_settings.json' \
    --exclude 'sources.txt' \
    --exclude 'blocked_hosts.txt' \
    "$root/config/" streamworks-do:"${DROPLET_ROOT}/config/"
  # Envia os defaults separadamente. sources.txt recebe apenas fontes novas;
  # linhas existentes (inclusive quarentenas) ficam intactas. blocked_hosts.txt
  # é mesclado monotonicamente. O deploy amplia defaults sem desfazer estado.
  rsync "${rsync_opts[@]}" --chmod=F600 \
    "$root/config/sources.txt" \
    streamworks-do:"${DROPLET_ROOT}/config/.sources.repo-default.txt"
  rsync "${rsync_opts[@]}" --chmod=F600 \
    "$root/config/blocked_hosts.txt" \
    streamworks-do:"${DROPLET_ROOT}/config/.blocked-hosts.repo-default.txt"
  rsync "${rsync_opts[@]}" "$root/streamworks" "$root/pyproject.toml" streamworks-do:"${DROPLET_ROOT}/"
  ssh streamworks-do "
    # O root cron não pode executar arquivos pertencentes ao UID da estação de
    # deploy. Normalize ownership antes de instalar qualquer entrada periódica.
    chown -R root:root ${DROPLET_ROOT}/src ${DROPLET_ROOT}/tools ${DROPLET_ROOT}/config
    chown root:root ${DROPLET_ROOT}/streamworks ${DROPLET_ROOT}/pyproject.toml
    chmod +x ${DROPLET_ROOT}/tools/ci/*.sh ${DROPLET_ROOT}/tools/ci/*.py
    ${DROPLET_ROOT}/.venv/bin/python ${DROPLET_ROOT}/tools/ci/merge_mutable_config.py \
      --config-dir ${DROPLET_ROOT}/config \
      --sources-default ${DROPLET_ROOT}/config/.sources.repo-default.txt \
      --blocked-default ${DROPLET_ROOT}/config/.blocked-hosts.repo-default.txt \
      --cleanup-defaults
    ${DROPLET_ROOT}/.venv/bin/python -m pip install --quiet -e ${DROPLET_ROOT}
    ${DROPLET_ROOT}/tools/ci/install_cron_remote.sh
    ${DROPLET_ROOT}/.venv/bin/python ${DROPLET_ROOT}/tools/ci/publish_status.py
    # O pacote é editável: copiar os arquivos atualiza a próxima CLI, mas os
    # processos Python residentes continuam com os módulos antigos em memória.
    # Reiniciar o Control Room faz o endpoint servido refletir o mesmo deploy.
    systemctl restart streamworks-control-room
    systemctl is-active --quiet streamworks-control-room
    systemctl try-restart streamworks-bot 2>/dev/null || true
  "
  echo -e "${C}Smoke test...${R}"
  remote_version="$(ssh streamworks-do "cd ${DROPLET_ROOT} && .venv/bin/python streamworks version && .venv/bin/python streamworks cli validate --help >/dev/null")"
  if [ "$remote_version" != "$expected_version" ]; then
    echo -e "${E}✗ Versão remota '${remote_version}' difere da esperada '${expected_version}'.${R}"
    exit 1
  fi
  if [ -n "$remote_version" ]; then
    echo -e "${G}✓ Deploy concluído e CLI respondendo.${R}"
  else
    echo -e "${E}✗ Smoke test falhou — verifique o droplet antes do próximo cron.${R}"
    exit 1
  fi
}

cmd_snapshot() {
  ensure_doctl
  local id name
  id="$(get_droplet_id)"
  name="streamworks-$(date +%Y%m%d)"
  echo -e "${G}▶ Criando snapshot '${name}' (droplet pode continuar ligado)...${R}"
  doctl compute droplet-action snapshot "$id" --snapshot-name "$name" --wait
  echo -e "${G}✓ Snapshot criado.${R} Custo: ~\$0,06/GB/mês sobre o espaço usado."
  doctl compute snapshot list --resource droplet --format Name,CreatedAt,Size 2>/dev/null | head -6
}

cmd_stop() {
  ensure_doctl
  local id
  id="$(get_droplet_id)"
  echo -e "${Y}■ Desligando droplet (dados preservados; o disk continua cobrado)...${R}"
  doctl compute droplet-action power-off "$id" --wait
  echo -e "${G}✓ Droplet desligado. Disk e snapshot são preservados.${R}"
  echo -e "${Y}⚠ A DigitalOcean continua cobrando enquanto o droplet existir. Para encerrar a cobrança, destrua o droplet (doctl compute droplet delete) após garantir backup/snapshot.${R}"
}

cmd_start() {
  ensure_doctl
  local id
  id="$(get_droplet_id)"
  echo -e "${G}▶ Ligando droplet...${R}"
  doctl compute droplet-action power-on "$id" --wait
  echo -e "${G}✓ Droplet ativo em $(get_droplet_ip)${R}"
  echo "Aguardando SSH ficar disponível..."
  for _ in $(seq 1 12); do
    if ssh -o ConnectTimeout=5 streamworks-do true 2>/dev/null; then
      echo -e "${G}✓ SSH conectou!${R}"
      return 0
    fi
    sleep 5
  done
  echo -e "${Y}⚠ SSH ainda não responde — agarde 30s e tente 'streamworks-droplet ssh'${R}"
}

cmd_restart() {
  cmd_stop
  sleep 5
  cmd_start
}

cmd_ip() {
  ensure_doctl
  get_droplet_ip
}

cmd_ssh() {
  ssh streamworks-do
}

cmd_cost() {
  ensure_doctl
  local id day hour hours cost month_cost
  id="$(get_droplet_id)"
  # Custo = horas desde início do mês × $0,035710
  day="$(date +%d)"
  hour="$(date +%H)"
  hours=$(( (10#$day - 1) * 24 + 10#$hour ))
  cost="$(awk -v hours="$hours" 'BEGIN {printf "%.2f", hours * 0.035710}')"
  month_cost="$(awk 'BEGIN {printf "%.2f", 30 * 24 * 0.035710}')"
  echo -e "${B}═══ Estimativa de Custo ═══${R}"
  echo -e "  Hoje no mês:  ${G}\$${cost}${R} (${hours}h)"
  echo -e "  Projeção 30d: \$${month_cost}"
  echo -e "  Plano:        s-2vcpu-4gb @ \$0,035710/h"
  echo ""
  echo -e "  ${C}Droplets desligados continuam cobrando disk; somente 'destroy' encerra a cobrança.${R}"
}

# ── Main ────────────────────────────────────────────────────────────────────
case "${1:-help}" in
  status)   cmd_status;;
  trigger)  cmd_trigger;;
  full)     cmd_full;;
  full-status) cmd_full_status;;
  full-watch) cmd_full_watch;;
  logs)     shift; cmd_logs "$@";;
  watch)    cmd_watch;;
  sync)     shift; cmd_sync "$@";;
  deploy)   cmd_deploy;;
  snapshot) cmd_snapshot;;
  stop)     cmd_stop;;
  start)    cmd_start;;
  restart)  cmd_restart;;
  ip)       cmd_ip;;
  ssh)      cmd_ssh;;
  cost)     cmd_cost;;
  help|-h|--help) usage;;
  *) echo "comando desconhecido: $1"; usage; exit 1;;
esac
