#!/usr/bin/env bash
# shellcheck disable=SC2029
# Caminhos e a data locais são expandidos antes de cada comando SSH.
# Sincroniza os resultados da validação do droplet (DigitalOcean) para a
# máquina local. Baixa playlists funcionais, relatórios, dashboard e o cache
# de validação atualizado. O catálogo completo não é baixado: no droplet ele
# pode ter vários GB; o estado operacional compacto vem pelo dashboard.
#
# Uso:
#   sync_results.sh                 # sincroniza hoje
#   sync_results.sh 2026-07-13      # sincroniza uma data específica
#   sync_results.sh --watch         # sincroniza e fica monitorando (poll)
#
# Requer: ssh streamworks-do (config em ~/.ssh/config)

set -euo pipefail

LOCAL_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DROPLET_ROOT="/opt/streamworks"
DATE="${1:-$(date +%Y-%m-%d)}"
WATCH="no"

if [ "${1:-}" = "--watch" ]; then
  WATCH="yes"
  DATE="$(date +%Y-%m-%d)"
fi

if [[ ! "$DATE" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  echo "Data inválida: ${DATE} (use AAAA-MM-DD)" >&2
  exit 2
fi

RSYNC_OPTS=(-avz --info=progress2 --partial)

echo "┌─────────────────────────────────────────────┐"
echo "│  StreamWorks — Sync de Resultados           │"
echo "│  Data: ${DATE}                              │"
echo "└─────────────────────────────────────────────┘"
echo ""

# Verifica se o droplet está acessível
if ! ssh -o ConnectTimeout=5 streamworks-do true 2>/dev/null; then
  echo "❌ Não foi possível conectar ao droplet (ssh streamworks-do)"
  echo "   Verifique se o droplet está ligado e o SSH config está correto."
  exit 1
fi

# Status do pipeline
echo "📡 Status do pipeline no droplet:"
ssh streamworks-do "ls -la ${DROPLET_ROOT}/logs/pipeline-${DATE}.log 2>/dev/null && echo '---últimas 5 linhas---' && tail -5 ${DROPLET_ROOT}/logs/pipeline-${DATE}.log 2>/dev/null || echo '  (sem log para esta data ainda)'"
echo ""

# 1. Playlist funcional (a mais importante — o output final)
echo "⬇️  [1/6] Playlist funcional (playlists/current/)..."
rsync "${RSYNC_OPTS[@]}" \
  "streamworks-do:${DROPLET_ROOT}/playlists/current/" \
  "${LOCAL_ROOT}/playlists/current/" 2>&1 | grep -vE "^$|sending|sent|total" || true

# 1b. Snapshot apontado + ponteiro. O ChannelStore PREFERE o snapshot de
# current.json e só cai para playlists/current/ quando o manifesto não bate;
# sem esta etapa a UI local continuava servindo o snapshot antigo mesmo com a
# playlist nova no disco. O ponteiro vai por último: assim ele nunca aponta
# para um snapshot ainda incompleto.
echo "⬇️  [2/6] Snapshot publicado + ponteiro (playlists/snapshots/)..."
REMOTE_RUN_ID="$(ssh streamworks-do "python3 -c \"import json;print(json.load(open('${DROPLET_ROOT}/playlists/current.json')).get('run_id',''))\"" 2>/dev/null || true)"
if [[ "$REMOTE_RUN_ID" =~ ^[0-9a-f-]{36}$ ]]; then
  echo "    run_id: ${REMOTE_RUN_ID}"
  mkdir -p "${LOCAL_ROOT}/playlists/snapshots/${REMOTE_RUN_ID}"
  rsync "${RSYNC_OPTS[@]}" \
    "streamworks-do:${DROPLET_ROOT}/playlists/snapshots/${REMOTE_RUN_ID}/" \
    "${LOCAL_ROOT}/playlists/snapshots/${REMOTE_RUN_ID}/" 2>&1 | grep -vE "^$|sending|sent|total" || true
  rsync "${RSYNC_OPTS[@]}" \
    "streamworks-do:${DROPLET_ROOT}/playlists/current.json" \
    "${LOCAL_ROOT}/playlists/current.json" 2>&1 | grep -vE "^$|sending|sent|total" || true
else
  echo "    ⚠️  run_id remoto inválido ou ausente; ponteiro local mantido"
fi

# 2. Relatórios do dia
echo "⬇️  [3/6] Relatórios (data/reports/${DATE}/)..."
rsync "${RSYNC_OPTS[@]}" \
  "streamworks-do:${DROPLET_ROOT}/data/reports/${DATE}/" \
  "${LOCAL_ROOT}/data/reports/${DATE}/" 2>&1 | grep -vE "^$|sending|sent|total" || true

# 3. Playlist validada do dia
echo "⬇️  [4/6] Playlist validada (data/validated/${DATE}/)..."
rsync "${RSYNC_OPTS[@]}" \
  "streamworks-do:${DROPLET_ROOT}/data/validated/${DATE}/" \
  "${LOCAL_ROOT}/data/validated/${DATE}/" 2>&1 | grep -vE "^$|sending|sent|total" || true

# 4. Dashboard: latest é a fonte detalhada local; stats/status são compactos.
echo "⬇️  [5/6] Dashboard e estado operacional..."
mkdir -p "${LOCAL_ROOT}/data/dashboard"
rsync "${RSYNC_OPTS[@]}" \
  --include 'latest.json' \
  --include 'stats.json' \
  --include 'pipeline-status.json' \
  --include 'index.html' \
  --include 'styles.css' \
  --include 'app.js' \
  --exclude '*' \
  "streamworks-do:${DROPLET_ROOT}/data/dashboard/" \
  "${LOCAL_ROOT}/data/dashboard/" 2>&1 | grep -vE "^$|sending|sent|total" || true

# 5. Cache de validação (acelera runs locais futuras)
echo "⬇️  [6/6] Cache de validação..."
rsync "${RSYNC_OPTS[@]}" \
  "streamworks-do:${DROPLET_ROOT}/data/validation_cache.db" \
  "${LOCAL_ROOT}/data/validation_cache.db" 2>&1 | grep -vE "^$|sending|sent|total" || true

echo ""
echo "✅ Sincronização concluída!"

# Resumo
FUNCTIONAL="${LOCAL_ROOT}/playlists/current/functional.m3u"
if [ -f "$FUNCTIONAL" ]; then
  COUNT="$(grep -c '^#EXTINF' "$FUNCTIONAL" 2>/dev/null || echo 0)"
  echo "📊 Streams funcionais na playlist: ${COUNT}"
fi

# Modo watch: monitora o log em tempo real
if [ "$WATCH" = "yes" ]; then
  echo ""
  echo "👁️  Monitorando pipeline em tempo real (Ctrl+C para sair)..."
  echo "─────────────────────────────────────────"
  ssh streamworks-do "tail -f ${DROPLET_ROOT}/logs/pipeline-${DATE}.log 2>/dev/null || echo 'aguardando log...'"
fi
