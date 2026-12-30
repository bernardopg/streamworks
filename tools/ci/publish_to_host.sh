#!/usr/bin/env bash
# Publica o resultado do pipeline da máquina de cálculo no host de publicação.
#
# Desde 2026-12-05 o pipeline roda no laptop e o homelab só serve (control-room,
# gateway). Este script é idempotente e roda depois de cada job que muda o
# catálogo e por timer, a cada 5 minutos: é o batimento que traz o run pedido
# no Hub do host, então o intervalo é a espera máxima desse pedido.
# --if-changed (fim de job) sai antes do SSH se o recibo local confere.
# --heartbeat também busca pedidos e envia o status sem mudança de catálogo.
# Sem argumentos, reconcilia tudo, inclusive após restauração do host.
#
# 1. gera o pipeline-status.json local (tools/ci/publish_status.py, só stdlib);
# 2. se o snapshot apontado por playlists/current.json não está no host, copia a
#    pasta para um nome temporário e a renomeia (o host nunca vê meio snapshot);
# 3. sincroniza os arquivos legados de playlists/current/ que o control-room lê
#    (--delay-updates: todos trocam no fim), relatórios
#    recentes e performance_history.json;
# 3b. a configuração mutável vai em todo batimento, depois que as mudanças
#    feitas no Hub do host foram trazidas e aplicadas aqui (AUD-36);
# 4. troca o ponteiro current.json por último, com rename atômico;
# 5. mantém no host só os N snapshots mais novos, nunca o apontado;
# 5c. publica o snapshot do VOD quando ele mudou: manifesto e
#    vod.db para vod-snapshots/<run_id> e só então o ponteiro vod-current.json;
# 5d. publica as fichas do Cinema (data/cache/vod_metadata.db)
#    quando mudaram, por cópia online do SQLite e rename no host;
# 6. envia o dashboard e o estado da fila em cada batimento. O índice do guia
#    e os relatórios da raiz acompanham as mudanças de catálogo;
# 7. implanta o origin/main no host quando a revisão do
#    control-room de lá ficou para trás (tools/ci/deploy_host.sh, OPS-01).
#
# Fila de runs: o Hub e o control-room do host enfileiram pedidos em
# data/pipeline-queue/pending/. A cada batimento vêm para cá (e saem de lá),
# onde o pipeline-runner os executa; current.json e history/ voltam ao host
# para a página Operações mostrar o run real.
#
# O que é do host fica lá: tokens de aparelho, preferências do Hub, cache de
# logos do proxy e catalog.db não são tocados. O catalog.db (15 GB) só
# enriquece metadados no control-room e continua no laptop.
#
# Configuração no .env do compose (deploy/docker/.env), sem segredos:
#   STREAMWORKS_PUBLISH_HOST         alias SSH do host de publicação (obrigatório)
#   STREAMWORKS_PUBLISH_HOST_FALLBACK  outro alias do mesmo host, por outra rede
#                                    (ex.: tailnet), usado se o primeiro não responde
#   STREAMWORKS_PUBLISH_ROOT         raiz no host com data/ e playlists/ (ex.: iptv)
#   STREAMWORKS_PUBLISH_CONFIG_DIR   config/ montada no control-room do host
#   STREAMWORKS_PUBLISH_KEEP_SNAPSHOTS  snapshots mantidos no host (padrão 3)
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${STREAMWORKS_ENV_FILE:-${REPO}/deploy/docker/.env}"

# Lê só as chaves necessárias: o .env também guarda tokens, que não devem
# entrar no ambiente deste processo nem nos argumentos do rsync.
env_value() {
  local key="$1" line
  line="$(grep -E "^${key}=" "$ENV_FILE" | tail -n 1 || true)"
  line="${line#*=}"
  line="${line%\"}"
  line="${line#\"}"
  printf '%s' "$line"
}

HOST="${STREAMWORKS_PUBLISH_HOST:-$(env_value STREAMWORKS_PUBLISH_HOST)}"
FALLBACK="${STREAMWORKS_PUBLISH_HOST_FALLBACK:-$(env_value STREAMWORKS_PUBLISH_HOST_FALLBACK)}"
REMOTE_ROOT="${STREAMWORKS_PUBLISH_ROOT:-$(env_value STREAMWORKS_PUBLISH_ROOT)}"
REMOTE_CONFIG="${STREAMWORKS_PUBLISH_CONFIG_DIR:-$(env_value STREAMWORKS_PUBLISH_CONFIG_DIR)}"
KEEP="${STREAMWORKS_PUBLISH_KEEP_SNAPSHOTS:-$(env_value STREAMWORKS_PUBLISH_KEEP_SNAPSHOTS)}"
KEEP="${KEEP:-3}"
DATA_DIR="$(env_value STREAMWORKS_DATA_DIR)"
PLAYLISTS_DIR="$(env_value STREAMWORKS_PLAYLISTS_DIR)"
CONFIG_DIR="$(env_value STREAMWORKS_CONFIG_DIR)"

if [ -z "$HOST" ] || [ -z "$REMOTE_ROOT" ] || [ -z "$DATA_DIR" ] || [ -z "$PLAYLISTS_DIR" ]; then
  echo "publish_to_host: defina STREAMWORKS_PUBLISH_HOST/ROOT e os diretórios no ${ENV_FILE}" >&2
  exit 2
fi
if ! [[ "$KEEP" =~ ^[1-9][0-9]*$ ]]; then
  echo "publish_to_host: STREAMWORKS_PUBLISH_KEEP_SNAPSHOTS inválido: ${KEEP}" >&2
  exit 2
fi

LOCAL_ROOT="$(dirname "$DATA_DIR")"
LOCK="${XDG_RUNTIME_DIR:-/tmp}/streamworks-publish.lock"

exec 9>"$LOCK"
if ! flock -n 9; then
  echo "publish_to_host: outra publicação em andamento"
  exit 0
fi

stamp() { date '+%Y-%m-%d %H:%M:%S'; }

pointer_run() {
  python3 -c 'import json,sys; print(json.load(sys.stdin).get("run_id", ""))' 2>/dev/null || true
}

# AUD-38: só confirme a versão observada ANTES do envio. Assim uma troca
# durante o rsync ou uma falha volta a ser tentada no próximo batimento.
work="$(mktemp -d /tmp/streamworks-publish.XXXXXXXX)"
cleanup() {
  if [ -S "$work/ssh" ]; then
    ssh -o "ControlPath=$work/ssh" -O exit "$HOST" 2>/dev/null || true
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
export STREAMWORKS_PUBLISH_SOCKET="$work/ssh"
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ControlMaster=auto -o ControlPersist=60 -o "ControlPath=$work/ssh")
RSYNC=(rsync -a --partial -e "${SSH[*]} -c aes128-gcm@openssh.com")
receipt="$DATA_DIR/.publish-receipt"
META_DB="${DATA_DIR}/cache/vod_metadata.db"
META_STAMP="${DATA_DIR}/cache/.vod_metadata.published"
{
  printf '%s\n' "$HOST" "$REMOTE_ROOT" "$REMOTE_CONFIG"
  for path in "$PLAYLISTS_DIR/current.json" "$PLAYLISTS_DIR/vod-current.json" \
    "$PLAYLISTS_DIR/vod-dead.json" "$DATA_DIR/guide/index.json.gz"; do
    if [ -f "$path" ]; then
      stat -c '%n %i %s %y' "$path"
      if [[ "$path" == *.json ]]; then sha256sum "$path"; fi
    fi
  done
  if [ -f "$PLAYLISTS_DIR/current.json" ]; then
    run="$(pointer_run <"$PLAYLISTS_DIR/current.json")"
    if [[ "$run" =~ ^[A-Za-z0-9-]+$ ]] && [ -d "$PLAYLISTS_DIR/snapshots/$run/derived" ]; then
      stat -c '%i %y' "$PLAYLISTS_DIR/snapshots/$run/derived"
    fi
  fi
  # Saúde das fontes e outros jobs gravam relatório sem trocar o catálogo.
  if [ -d "$DATA_DIR/reports" ]; then
    find "$DATA_DIR/reports" -maxdepth 1 -type f -printf '%p %s %T@\n' | sort
  fi
} >"$work/version"
changed=1
if cmp -s "$work/version" "$receipt" && ! [ "$META_DB" -nt "$META_STAMP" ] &&
  ! { [ -s "$META_DB-wal" ] && [ "$META_DB-wal" -nt "$META_STAMP" ]; }; then
  case "${1:-}" in
    --if-changed) exit 0 ;;
    --heartbeat) changed=0 ;;
  esac
fi
# Invalidar antes do envio cobre também A → B parcial → rollback para A.
if [ "$changed" = 1 ]; then rm -f "$receipt"; fi
complete=1

# 1. Status local (lê /proc, run-state e logs da raiz local).
if [ -d "${LOCAL_ROOT}/data" ] && [ -d "${LOCAL_ROOT}/logs" ]; then
  python3 "${REPO}/tools/ci/publish_status.py" --root "$LOCAL_ROOT" >/dev/null ||
    echo "$(stamp) publish_status falhou; segue com o dashboard anterior" >&2
fi

# OPS-08: fora da rede de casa o alias da LAN não responde. O recibo segue com o
# nome principal, porque o host é o mesmo: trocar de caminho não republica tudo.
# Sem nenhum caminho, uma mensagem só: antes cada passo esperava os seus 10 s.
if ! "${SSH[@]}" "$HOST" true 2>/dev/null; then
  if [ -z "$FALLBACK" ] || ! "${SSH[@]}" "$FALLBACK" true 2>/dev/null; then
    echo "$(stamp) host de publicação sem resposta; nada enviado, o próximo batimento tenta de novo" >&2
    exit 1
  fi
  echo "$(stamp) host principal sem resposta; seguindo pelo caminho alternativo" >&2
  HOST="$FALLBACK"
  # O deploy_host.sh, no fim, usa a mesma conexão.
  export STREAMWORKS_PUBLISH_HOST="$HOST"
fi

# 0. Pedidos de run feitos no host passam para o runner local.
mkdir -p "${DATA_DIR}/pipeline-queue/pending"
"${RSYNC[@]}" --remove-source-files --include '*.json' --exclude '*' \
  "${HOST}:${REMOTE_ROOT}/data/pipeline-queue/pending/" "${DATA_DIR}/pipeline-queue/pending/" ||
  echo "$(stamp) não foi possível ler a fila do host" >&2

# AUD-19: o host guarda o que os clientes relataram de cada reprodução. Os
# arquivos vêm para cá e o funil de cada run ganha a seção "playback". Falha
# aqui só deixa a seção um ciclo atrás; o host sem a pasta ainda não é erro.
mkdir -p "${DATA_DIR}/playback-stats"
if "${RSYNC[@]}" --no-owner --no-group --no-perms --include '*.json' --exclude '*' \
  --out-format='%i' "${HOST}:${REMOTE_ROOT}/data/playback-stats/" "${DATA_DIR}/playback-stats/" \
  >"$work/playback-changes" 2>/dev/null && { [ "$changed" = 1 ] || [ -s "$work/playback-changes" ]; }; then
  python3 "${REPO}/src/run_funnel.py" --refresh-playback --data-dir "$DATA_DIR" >/dev/null ||
    echo "$(stamp) funil: seção de reprodução não atualizada" >&2
fi

# O cálculo usa os países recentes do v2 do host no próximo pacote v3.
# Sem estado (host antigo), segue com o global. A validade é conferida na leitura.
"${RSYNC[@]}" --no-owner --no-group --no-perms --ignore-missing-args \
  "${HOST}:${REMOTE_ROOT}/data/catalog_v2_state.json" "${DATA_DIR}/catalog_v2_host.json" ||
  echo "$(stamp) demanda do catálogo v2 indisponível" >&2

# Somente hashes de falhas. A ausência em hosts antigos não bloqueia o envio.
mkdir -p "${DATA_DIR}/vod-recheck"
"${RSYNC[@]}" --no-owner --no-group --no-perms --include '*.txt' --exclude '*' \
  "${HOST}:${REMOTE_ROOT}/data/vod-recheck/" "${DATA_DIR}/vod-recheck/" 2>/dev/null ||
  echo "$(stamp) fila de reteste VOD indisponível" >&2

# AUD-36: o que o Hub do host mudou em fontes, filtros, EPG, aliases, descoberta
# e ajustes é repetido aqui antes de esta configuração voltar para lá. A cópia
# direta apagava a mudança, que não chegava a run nenhum.
if [ -n "$REMOTE_CONFIG" ] && [ -n "$CONFIG_DIR" ] && [ -d "$CONFIG_DIR" ]; then
  changes="${DATA_DIR}/config-changes"
  remote_changes="${REMOTE_ROOT}/data/config-changes"
  mkdir -p "$changes/pending"
  "${RSYNC[@]}" --no-owner --no-group --ignore-missing-args --remove-source-files \
    --include '*.json' --exclude '*' "${HOST}:${remote_changes}/pending/" "$changes/pending/" ||
    echo "$(stamp) mudanças de configuração do host indisponíveis" >&2
  python3 "${REPO}/src/config_sync.py" --config-dir "$CONFIG_DIR" --data-dir "$DATA_DIR" ||
    echo "$(stamp) mudanças de configuração do host não aplicadas" >&2
  # Mudança ainda não aplicada, aqui ou lá, adia a cópia para o próximo ciclo.
  # A pasta de pendências nasce aqui: sem ela o rsync falha mesmo com
  # --ignore-missing-args, e o aviso acima sairia em todo batimento.
  if [ -z "$(find "$changes/pending" -name '*.json' -print -quit)" ] &&
    "${SSH[@]}" "$HOST" "mkdir -p '${remote_changes}/pending' && test -z \"\$(find '${remote_changes}' -path '*/pending/*.json' -print -quit)\""; then
    "${RSYNC[@]}" --exclude '*.bak*' --exclude '.config.lock' "${CONFIG_DIR}/" "${HOST}:${REMOTE_CONFIG}/"
    if [ -f "$changes/results.json" ]; then
      "${RSYNC[@]}" "$changes/results.json" "${HOST}:${remote_changes}/"
    fi
  else
    echo "$(stamp) configuração não enviada: há mudança do Hub por aplicar" >&2
  fi
fi

# O batimento sem alteração pula o catálogo, os relatórios e o guia.
if [ "$changed" = 1 ]; then
# Fixe o conteúdo e o mtime juntos: um rollback durante o rsync não pode
# enviar o ponteiro de outro pacote. O lock também protege a retomada.
LOCAL_RUN=""
if [ -f "${PLAYLISTS_DIR}/current.json" ]; then
  cp -p "${PLAYLISTS_DIR}/current.json" "$work/current.json"
  LOCAL_RUN="$(pointer_run <"$work/current.json")"
fi
REMOTE_RUN="$("${SSH[@]}" "$HOST" "cat '${REMOTE_ROOT}/playlists/current.json' 2>/dev/null || true" | pointer_run)"
if [ -n "$LOCAL_RUN" ] && ! [[ "$LOCAL_RUN" =~ ^[A-Za-z0-9-]+$ ]]; then
  echo "publish_to_host: run_id inesperado no ponteiro: ${LOCAL_RUN}" >&2
  exit 1
fi
SNAP_LOCAL="${PLAYLISTS_DIR}/snapshots/${LOCAL_RUN}"
REMOTE_SNAPS="${REMOTE_ROOT}/playlists/snapshots"
publish=0
if [ -n "$LOCAL_RUN" ] && [ "$LOCAL_RUN" != "$REMOTE_RUN" ]; then
  if [ ! -d "$SNAP_LOCAL" ]; then
    echo "publish_to_host: snapshot ${LOCAL_RUN} apontado mas ausente em ${SNAP_LOCAL}" >&2
    exit 1
  fi
  publish=1
  if [ ! -d "$SNAP_LOCAL/derived" ]; then
    # O timer tenta de novo no próximo batimento. Não segure VOD, fila ou deploy.
    if [ ! -f "$SNAP_LOCAL/.derived-failed" ] &&
      (( $(date +%s) - $(stat -c %Y "$work/current.json") < 1800 )); then
      echo "$(stamp) aguardando derivados de $LOCAL_RUN"
      complete=0
      publish=0
    else
      echo "$(stamp) post-publish falhou ou excedeu 30 min: publicando $LOCAL_RUN sem índice (functional)" >&2
    fi
  fi
elif [ -n "$LOCAL_RUN" ] && [ -d "$SNAP_LOCAL/derived" ]; then
  # Post-publish terminou depois do prazo ou o host recebeu o pacote antigo.
  if ! "${SSH[@]}" "$HOST" "test -f '${REMOTE_SNAPS}/${LOCAL_RUN}/derived/channel_index.db' && test -f '${REMOTE_ROOT}/data/channel_index.db'"; then
    publish=1
  fi
fi

if [ "$publish" = 1 ]; then
  echo "$(stamp) publicando snapshot ${LOCAL_RUN} (host tinha ${REMOTE_RUN:-nenhum})"
  # Nunca reutilize um parcial por tamanho/mtime após uma queda de conexão.
  incoming="${REMOTE_SNAPS}/.incoming-${LOCAL_RUN}"
  "${SSH[@]}" "$HOST" "mkdir -p '${REMOTE_SNAPS}' && rm -rf '$incoming' && mkdir -m 700 '$incoming'"
  "${RSYNC[@]}" --exclude '/.derived*' "${SNAP_LOCAL}/" "${HOST}:$incoming/"
  "${SSH[@]}" "$HOST" "cd '${REMOTE_SNAPS}' && if [ ! -d '${LOCAL_RUN}' ]; then
    mv '.incoming-${LOCAL_RUN}' '${LOCAL_RUN}'
  else
    if [ -d '.incoming-${LOCAL_RUN}/derived' ] && [ ! -d '${LOCAL_RUN}/derived' ]; then
      mv '.incoming-${LOCAL_RUN}/derived' '${LOCAL_RUN}/derived' || exit 1
    fi
    rm -rf '.incoming-${LOCAL_RUN}'
  fi"
  # 3. Arquivos legados que o control-room lê. Os grandes que ele não usa
  # (master, inventários VOD brutos) ficam no laptop.
  "${RSYNC[@]}" --delay-updates --delete \
    --exclude 'master.m3u' --exclude 'vod-merged.m3u' --exclude 'vod-normalized.m3u' --exclude 'vod.m3u' \
    --exclude 'brasil-completa.m3u' --exclude 'pais-*.m3u' --exclude '.*' \
    "${PLAYLISTS_DIR}/current/" "${HOST}:${REMOTE_ROOT}/playlists/current/"
  # AUD-37: a lista do VOD (quase 500 MB) fica só no cálculo; nenhum cliente a
  # lê no host. O --delete não apaga arquivo excluído, e a cópia antiga ficaria.
  "${SSH[@]}" "$HOST" "rm -f '${REMOTE_ROOT}/playlists/current/vod.m3u'"
  # Relatórios: os dois dias mais recentes e os arquivos da raiz (adoção etc.).
  mapfile -t recent < <(find "${DATA_DIR}/reports" -mindepth 1 -maxdepth 1 -type d -name '20*' -printf '%f\n' | sort | tail -n 2)
  for day in "${recent[@]}"; do
    "${RSYNC[@]}" "${DATA_DIR}/reports/${day}/" "${HOST}:${REMOTE_ROOT}/data/reports/${day}/"
  done
  find "${DATA_DIR}/reports" -maxdepth 1 -type f ! -name classification-audit.json -print0 |
    xargs -0 -r -I{} "${RSYNC[@]}" {} "${HOST}:${REMOTE_ROOT}/data/reports/"
  if [ -f "${DATA_DIR}/performance_history.json" ]; then
    "${RSYNC[@]}" "${DATA_DIR}/performance_history.json" "${HOST}:${REMOTE_ROOT}/data/"
  fi

  # 4. Prepare os espelhos legados no mesmo filesystem de cada destino.
  # A origem de todos é o pacote já copiado, inclusive no rollback.
  cmp -s "$work/current.json" "${PLAYLISTS_DIR}/current.json" || {
    echo "$(stamp) ponteiro local mudou durante a publicação; tente de novo" >&2
    exit 1
  }
  "${RSYNC[@]}" --ignore-times "$work/current.json" "${HOST}:${REMOTE_ROOT}/playlists/.current.json.incoming"
  "${SSH[@]}" "$HOST" "cd '${REMOTE_ROOT}' && python3 - '${LOCAL_RUN}'" <<'PY'
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import ExitStack

run = sys.argv[1]
base = Path("playlists")
pointer = base / ".current.json.incoming"
if json.loads(pointer.read_text())["run_id"] != run:
    raise SystemExit("ponteiro divergente")
derived = base / "snapshots" / run / "derived"
current = base / "current"
db = derived / "channel_index.db"
if derived.is_dir():
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    if conn.execute("SELECT value FROM meta WHERE key='run_id'").fetchone() != (run,):
        raise SystemExit("índice divergente")
    conn.close()
targets = [Path("data/channel_index.db"), Path("data/reports/classification-audit.json"),
           current / "brasil-completa.m3u"]
targets.extend(set(current.glob("pais-*.m3u")) | {current / p.name for p in derived.glob("pais-*.m3u")})
with ExitStack() as stack:
    prepared = []
    for dst in targets:
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(stack.enter_context(TemporaryDirectory(dir=dst.parent)))
        if dst.exists():
            os.link(dst, tmp / "old")
        src = derived / dst.name
        if src.is_file():
            try:
                os.link(src, tmp / "new")
            except OSError:
                shutil.copy2(src, tmp / "new")
        prepared.append((dst, tmp))
    changed = []
    try:
        for dst, tmp in prepared:
            if (tmp / "new").exists():
                (tmp / "new").replace(dst)
            elif dst.exists():
                dst.unlink()
            changed.append((dst, tmp))
        pointer.replace(base / "current.json")
    except OSError:
        for dst, tmp in reversed(changed):
            if (tmp / "old").exists():
                (tmp / "old").replace(dst)
            elif dst.exists():
                dst.unlink()
        raise
PY

  # 5. Retenção no host: os KEEP mais novos, nunca o apontado.
  "${SSH[@]}" "$HOST" "cd '${REMOTE_SNAPS}' && ls -1t | grep -v '^\\.' | grep -vx '${LOCAL_RUN}' | tail -n +${KEEP} | xargs -r rm -rf --"
  echo "$(stamp) snapshot ${LOCAL_RUN} publicado"

  # 5b. O catálogo v2 (apps anteriores ao v3) não é aquecido daqui: a ronda do
  # control-room vê o run novo em até 30 s e o monta se algum aparelho o pediu
  # nos últimos 30 dias. O pedido feito deste script segurava a publicação à
  # espera dessa mesma montagem e contava como demanda, então o v2 era refeito
  # a cada run para sempre (AUD-53).
fi

# 5c. Snapshot do VOD. O control-room só confia no vod.db da pasta
# vod-snapshots/<run_id>, conferido pelo hash do manifesto; sem a pasta ele cai
# no playlists/current/vod.db ("run_id: legacy"), sem garantia de que o banco
# servido é o publicado. Até 2026-12-07 só o ponteiro era copiado, e só junto
# com um snapshot linear novo: o VOD das 04:18 chegou ao host às 08:49.
# Vão o manifesto e o banco; o vod.m3u do snapshot (300 MB) ninguém lê no host.
VOD_POINTER="${PLAYLISTS_DIR}/vod-current.json"
if [ -f "$VOD_POINTER" ]; then
  LOCAL_VOD="$(pointer_run <"$VOD_POINTER")"
  REMOTE_VOD="$("${SSH[@]}" "$HOST" "cat '${REMOTE_ROOT}/playlists/vod-current.json' 2>/dev/null" | pointer_run)"
  VOD_LOCAL="${PLAYLISTS_DIR}/vod-snapshots/${LOCAL_VOD}"
  REMOTE_VODS="${REMOTE_ROOT}/playlists/vod-snapshots"
  if ! [[ "$LOCAL_VOD" =~ ^[A-Za-z0-9-]+$ ]]; then
    complete=0
    echo "$(stamp) ponteiro do VOD sem run_id válido; VOD não publicado" >&2
  elif [ ! -f "${VOD_LOCAL}/vod.db" ] || [ ! -f "${VOD_LOCAL}/manifest.json" ]; then
    complete=0
    echo "$(stamp) snapshot VOD ${LOCAL_VOD} incompleto em ${VOD_LOCAL}; VOD não publicado" >&2
  elif [ "$LOCAL_VOD" != "$REMOTE_VOD" ] ||
    ! "${SSH[@]}" "$HOST" "test -f '${REMOTE_VODS}/${LOCAL_VOD}/vod.db'"; then
    echo "$(stamp) publicando VOD ${LOCAL_VOD} (host tinha ${REMOTE_VOD:-nenhum})"
    "${SSH[@]}" "$HOST" "mkdir -p '${REMOTE_VODS}/.incoming-${LOCAL_VOD}'"
    "${RSYNC[@]}" "${VOD_LOCAL}/manifest.json" "${VOD_LOCAL}/vod.db" \
      "${HOST}:${REMOTE_VODS}/.incoming-${LOCAL_VOD}/"
    "${SSH[@]}" "$HOST" "cd '${REMOTE_VODS}' && rm -rf '${LOCAL_VOD}' && mv '.incoming-${LOCAL_VOD}' '${LOCAL_VOD}'"
    # Ponteiro por último, atômico: o control-room nunca vê ponteiro sem banco.
    "${RSYNC[@]}" "$VOD_POINTER" "${HOST}:${REMOTE_ROOT}/playlists/.vod-current.json.incoming"
    # O touch vem depois do rename: o control-room relê o ponteiro quando o
    # mtime muda, e o rsync -a preserva o mtime de origem. Sem isso, republicar
    # o mesmo ponteiro (pasta que faltava) não tirava o host do modo "legacy".
    "${SSH[@]}" "$HOST" "mv '${REMOTE_ROOT}/playlists/.vod-current.json.incoming' '${REMOTE_ROOT}/playlists/vod-current.json' && touch '${REMOTE_ROOT}/playlists/vod-current.json'"
    "${SSH[@]}" "$HOST" "cd '${REMOTE_VODS}' && ls -1t | grep -v '^\\.' | grep -vx '${LOCAL_VOD}' | tail -n +${KEEP} | xargs -r rm -rf --"
    echo "$(stamp) VOD ${LOCAL_VOD} publicado"
  fi
fi

# AUD-29: itens do Cinema fora do ar no reteste diário. Vai depois do ponteiro:
# a lista só vale para a geração em que foi medida, e o rsync troca por rename.
if [ -f "${PLAYLISTS_DIR}/vod-dead.json" ]; then
  "${RSYNC[@]}" "${PLAYLISTS_DIR}/vod-dead.json" "${HOST}:${REMOTE_ROOT}/playlists/"
fi

# 5d. Fichas do Cinema (TMDB/OMDb, AUD-07). O enrich grava em
# data/cache/vod_metadata.db, fora do snapshot, e até 2026-12-10 esse arquivo
# nunca ia ao host: lá ficaram as fichas de 2026-11-29 (17.430 filmes contra
# 19.620 aqui). Vai quando muda, por cópia online do SQLite (o enrich pode estar
# escrevendo) e com rename no host, para o control-room nunca ler meio banco.
# O carimbo guarda o mtime copiado: mudança durante a cópia sai no ciclo seguinte.
# Em WAL a escrita cai primeiro no -wal: vale o mais novo dos dois. Só o -wal
# com conteúdo conta: a própria cópia somente leitura cria um -wal vazio, que
# fazia o banco ser copiado de novo a cada ciclo sem mudança alguma.
META_NEWEST="$META_DB"
if [ -s "${META_DB}-wal" ] && [ "${META_DB}-wal" -nt "$META_DB" ]; then
  META_NEWEST="${META_DB}-wal"
fi
if [ -f "$META_DB" ] && [ "$META_NEWEST" -nt "$META_STAMP" ]; then
  META_TMP="$(mktemp -d)"
  touch -r "$META_NEWEST" "${META_TMP}/mtime"
  if python3 - "$META_DB" "${META_TMP}/vod_metadata.db" <<'PY'; then
import sqlite3
import sys

source = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True, timeout=30)
target = sqlite3.connect(sys.argv[2])
with target:
    source.backup(target)
# Sem WAL no host: o banco copiado não pode herdar -wal/-shm do anterior.
target.execute("PRAGMA journal_mode=DELETE")
target.close()
source.close()
PY
    "${SSH[@]}" "$HOST" "mkdir -p '${REMOTE_ROOT}/data/cache/.incoming-meta'"
    "${RSYNC[@]}" "${META_TMP}/vod_metadata.db" \
      "${HOST}:${REMOTE_ROOT}/data/cache/.incoming-meta/"
    "${SSH[@]}" "$HOST" "cd '${REMOTE_ROOT}/data/cache' && mv .incoming-meta/vod_metadata.db vod_metadata.db && rm -f vod_metadata.db-wal vod_metadata.db-shm && rmdir .incoming-meta"
    touch -r "${META_TMP}/mtime" "$META_STAMP"
    echo "$(stamp) fichas do Cinema publicadas"
  else
    echo "$(stamp) cópia do vod_metadata.db falhou; fichas não publicadas" >&2
  fi
  rm -rf "$META_TMP"
fi

# Índice do guia de programação, montado aqui pelo job "guide": o rsync troca
# o arquivo por rename, então o control-room nunca lê meio índice.
if [ -f "${DATA_DIR}/guide/index.json.gz" ]; then
  "${SSH[@]}" "$HOST" "mkdir -p '${REMOTE_ROOT}/data/guide'"
  "${RSYNC[@]}" "${DATA_DIR}/guide/index.json.gz" "${HOST}:${REMOTE_ROOT}/data/guide/"
fi
# Instalações antigas sem diretório de snapshot ainda geram arquivos soltos.
if [ -n "$LOCAL_RUN" ] && [ "$LOCAL_RUN" = "$REMOTE_RUN" ] && [ ! -d "$SNAP_LOCAL" ]; then
  find "${PLAYLISTS_DIR}/current" -maxdepth 1 -type f \
    \( -name 'brasil-completa.m3u' -o -name 'pais-*.m3u' \) -print0 |
    xargs -0 -r -I{} "${RSYNC[@]}" {} "${HOST}:${REMOTE_ROOT}/playlists/current/"
  if [ -f "$DATA_DIR/reports/classification-audit.json" ]; then
    "${RSYNC[@]}" "$DATA_DIR/reports/classification-audit.json" "${HOST}:${REMOTE_ROOT}/data/reports/"
  fi
fi
if [ -n "$LOCAL_RUN" ] && [ -d "$DATA_DIR/reports" ]; then
  find "${DATA_DIR}/reports" -maxdepth 1 -type f ! -name classification-audit.json -print0 |
    xargs -0 -r -I{} "${RSYNC[@]}" {} "${HOST}:${REMOTE_ROOT}/data/reports/"
fi
fi

# 6. Dashboard, status e estado da fila: pequenos, vão sempre.
if [ -d "${DATA_DIR}/dashboard" ]; then
  "${RSYNC[@]}" "${DATA_DIR}/dashboard/" "${HOST}:${REMOTE_ROOT}/data/dashboard/"
fi
# AUD-33: estado dos runs para a aba Operações do host (último run de cada tipo,
# agenda dos timers, versões, deploy e jobs auxiliares). Pequeno, vai sempre;
# sem isto o host mostrava o run-state de quando o pipeline rodava lá.
# AUD-42: os run-<id>.json também vão. Sem eles a aba Execuções do host só
# via os runs de quando o pipeline rodava lá (um daily "em execução" desde
# 2026-12-05) e nenhum run daqui; os resultados da validação vão dentro deles
# (run_state.py finish), porque os logs ficam aqui.
# Sem dono, grupo e modo: o host guarda run-*.json de root, de quando o
# pipeline rodava lá. Com o mesmo conteúdo, o rsync -a tentava só o chgrp
# desses arquivos, levava "Operation not permitted" e saía com 23, e o
# set -e derrubava o resto do publish (marcador, fila e deploy do host).
# Falha aqui também não para o publish: a aba Execuções fica um ciclo atrás.
if [ -d "${DATA_DIR}/run-state" ]; then
  "${SSH[@]}" "$HOST" "mkdir -p '${REMOTE_ROOT}/data/run-state'"
  "${RSYNC[@]}" --no-owner --no-group --no-perms \
    --include='latest-*.json' --include='aux-*.json' \
    --include='run-*.json' \
    --include='schedule.json' --include='compute-versions.json' \
    --include='host-deploy.json' --exclude='*' \
    "${DATA_DIR}/run-state/" "${HOST}:${REMOTE_ROOT}/data/run-state/" ||
    echo "$(stamp) run-state não publicado por inteiro; a publicação segue" >&2
fi
# AUD-42: marca o host como destino da publicação. Lá o control-room não
# oferece "Ativar run": trocar o current.json do host dura só até o próximo
# ciclo deste script, que volta ao run daqui. Vai em toda chamada, gravado em
# .incoming e renomeado, para o control-room nunca ler meio arquivo.
PUBLISH_SOURCE="$(printf '{"schema": "streamworks-publish-source/v1", "role": "publish-target", "recorded_at": "%s"}\n' \
  "$(date -u '+%Y-%m-%dT%H:%M:%S+00:00')")"
printf '%s' "$PUBLISH_SOURCE" | "${SSH[@]}" "$HOST" \
  "mkdir -p '${REMOTE_ROOT}/data/run-state' && cat > '${REMOTE_ROOT}/data/run-state/.publish-source.json.incoming' && mv '${REMOTE_ROOT}/data/run-state/.publish-source.json.incoming' '${REMOTE_ROOT}/data/run-state/publish-source.json'" ||
  echo "$(stamp) não foi possível gravar o publish-source.json no host" >&2
if [ -d "${DATA_DIR}/pipeline-queue" ]; then
  "${RSYNC[@]}" --exclude 'pending/' --exclude 'running/' \
    "${DATA_DIR}/pipeline-queue/" "${HOST}:${REMOTE_ROOT}/data/pipeline-queue/"
fi

if [ "$changed" = 1 ] && [ "$complete" = 1 ]; then
  mv "$work/version" "$receipt"
fi

# 7. Código do host acompanha o main: um merge chega ao host em até um ciclo
# deste timer. Falha aqui não desfaz a publicação; o host segue na versão
# anterior e o deploy_host.sh espera antes de tentar a mesma revisão de novo.
"${REPO}/tools/ci/deploy_host.sh" ||
  echo "$(stamp) implantação do host falhou; a publicação segue" >&2
