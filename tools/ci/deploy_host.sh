#!/usr/bin/env bash
# Implantação contínua do host de publicação (OPS-01).
#
# Roda na máquina de cálculo, chamado por tools/ci/publish_to_host.sh a cada
# publicação (batimento de 5 minutos). Quando a revisão do control-room do
# host difere do origin/main:
#
# 1. exporta o origin/main (tools/ci/export_main.sh) e monta o renderer do Hub
#    aqui: o host tem 2 núcleos e não deve rodar o build do Electron/Vite;
# 2. envia o renderer para <raiz>/apps/hub/out/renderer.next no host;
# 3. roda tools/ci/deploy_host_remote.sh no host por SSH: checkout por
#    fast-forward, build da imagem com STREAMWORKS_REVISION, troca do
#    renderer, recriação do control-room e healthcheck como portão, com
#    rollback se a versão nova não ficar saudável.
#
# O resultado vai para data/run-state/host-deploy.json. Uma revisão que falhou
# só é tentada de novo depois de STREAMWORKS_HOST_DEPLOY_RETRY_SECONDS
# (padrão 1 h), para o host não reconstruir a cada batimento.
#
# Uso: deploy_host.sh            implanta se preciso
#      deploy_host.sh --check    só informa as revisões (exit 0 em dia, 3 atrás)
# Desligar: STREAMWORKS_HOST_DEPLOY=0 no .env do compose.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${STREAMWORKS_ENV_FILE:-${REPO}/deploy/docker/.env}"
REMOTE_SCRIPT="${REPO}/tools/ci/deploy_host_remote.sh"

env_value() {
  local key="$1" line
  line="$(grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | tail -n 1 || true)"
  line="${line#*=}"
  line="${line%\"}"
  line="${line#\"}"
  printf '%s' "$line"
}

HOST="${STREAMWORKS_PUBLISH_HOST:-$(env_value STREAMWORKS_PUBLISH_HOST)}"
REMOTE_ROOT="${STREAMWORKS_PUBLISH_ROOT:-$(env_value STREAMWORKS_PUBLISH_ROOT)}"
DATA_DIR="${STREAMWORKS_DATA_DIR:-$(env_value STREAMWORKS_DATA_DIR)}"
ENABLED="${STREAMWORKS_HOST_DEPLOY:-$(env_value STREAMWORKS_HOST_DEPLOY)}"
RETRY="${STREAMWORKS_HOST_DEPLOY_RETRY_SECONDS:-3600}"
if [ -z "$HOST" ] || [ -z "$REMOTE_ROOT" ] || [ -z "$DATA_DIR" ]; then
  echo "deploy_host: defina STREAMWORKS_PUBLISH_HOST/ROOT e STREAMWORKS_DATA_DIR no ${ENV_FILE}" >&2
  exit 2
fi
if [ "${ENABLED:-1}" = "0" ]; then
  echo "deploy_host: desligado (STREAMWORKS_HOST_DEPLOY=0)"
  exit 0
fi

LOCAL_ROOT="$(dirname "$DATA_DIR")"
WORK="${STREAMWORKS_DEPLOY_WORKDIR:-${LOCAL_ROOT}/deploy/main}"
STATE="${DATA_DIR}/run-state/host-deploy.json"
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10)
RSYNC_SSH="ssh -o BatchMode=yes -o ConnectTimeout=10"
if [ -n "${STREAMWORKS_PUBLISH_SOCKET:-}" ]; then
  SSH+=(-o "ControlPath=$STREAMWORKS_PUBLISH_SOCKET")
  RSYNC_SSH="${SSH[*]}"
fi
HUB_BUILD="${STREAMWORKS_DEPLOY_HUB_BUILD:-bun install --frozen-lockfile && npm run build}"

stamp() { date '+%Y-%m-%d %H:%M:%S'; }

remote() {
  "${SSH[@]}" "$HOST" bash -s -- "$@" <"$REMOTE_SCRIPT"
}

record() {
  local status="$1" rev="$2" detail="${3:-}"
  mkdir -p "$(dirname "$STATE")"
  python3 - "$STATE" "$status" "$rev" "$detail" <<'PY'
import json, os, sys, tempfile, time
path, status, rev, detail = sys.argv[1:5]
payload = {
    "schema": "streamworks-host-deploy/v1",
    "status": status,
    "revision": rev,
    "detail": detail[:300],
    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    "epoch": int(time.time()),
}
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".host-deploy.")
with os.fdopen(fd, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, ensure_ascii=False, indent=2)
    handle.write("\n")
os.replace(tmp, path)
PY
}

recent_failure() {
  local rev="$1"
  python3 - "$STATE" "$rev" "$RETRY" <<'PY'
import json, sys, time
path, rev, retry = sys.argv[1], sys.argv[2], int(sys.argv[3])
try:
    state = json.load(open(path, encoding="utf-8"))
except (OSError, ValueError):
    sys.exit(1)
failed = state.get("status") == "failed" and state.get("revision") == rev
sys.exit(0 if failed and time.time() - int(state.get("epoch", 0)) < retry else 1)
PY
}

target="$(git -C "${STREAMWORKS_REPO:-$REPO}" ls-remote "${STREAMWORKS_DEPLOY_REMOTE:-origin}" \
  "refs/heads/${STREAMWORKS_DEPLOY_BRANCH:-main}" | cut -f1)"
if [ -z "$target" ]; then
  echo "deploy_host: não foi possível ler o main remoto" >&2
  exit 1
fi
current="$(remote revision "$REMOTE_ROOT" || true)"
if [ "$current" = "$target" ]; then
  echo "$(stamp) deploy_host: host em dia (${target:0:12})"
  exit 0
fi
# AUD-12: só implanta quando o main mudou algo que roda no host. Cada deploy
# reconstrói a imagem no host de 2 núcleos e recria o control-room, que perde o
# catálogo v2 da memória; em 2026-12-10 foram 12 deploys, vários só de
# documentação. Caminho desconhecido implanta; diff impossível também.
HOST_IRRELEVANT='^(docs/|\.tasks/|site/|tests/|apps/android/|\.github/|tools/coverage/|[^/]+\.md$)'
needs_deploy() {
  local from="$1" to="$2" repo="${STREAMWORKS_REPO:-$REPO}" paths
  [ -n "$from" ] || return 0
  git -C "$repo" fetch --quiet "${STREAMWORKS_DEPLOY_REMOTE:-origin}" \
    "${STREAMWORKS_DEPLOY_BRANCH:-main}" 2>/dev/null || true
  paths="$(git -C "$repo" diff --name-only "$from" "$to" 2>/dev/null)" || return 0
  grep -qvE "$HOST_IRRELEVANT" <<<"$paths"
}
if ! needs_deploy "$current" "$target"; then
  echo "$(stamp) deploy_host: ${current:0:12}..${target:0:12} não muda o host; sem implantação"
  exit 0
fi
if [ "${1:-}" = "--check" ]; then
  echo "$(stamp) deploy_host: host em ${current:-sem revisão}, main em ${target:0:12}"
  exit 3
fi
if recent_failure "$target"; then
  echo "$(stamp) deploy_host: ${target:0:12} falhou há menos de ${RETRY}s; host segue em ${current:-sem revisão}"
  exit 0
fi

# Uma implantação por vez. Em 2026-12-13 um deploy manual e o do timer
# correram juntos: os dois trocaram o renderer no host, um apagou a pasta que
# o outro acabara de montar e o PWA respondeu 404 até ser reposto à mão.
exec 9>"${DATA_DIR}/run-state/host-deploy.lock"
if ! flock -n 9; then
  echo "$(stamp) deploy_host: outra implantação em andamento; nada a fazer"
  exit 0
fi

echo "$(stamp) deploy_host: host em ${current:-sem revisão}; implantando ${target:0:12}"
record running "$target"
# A exportação é a mesma do rebuild da imagem de cálculo (laptop_job.sh): um
# lado não pode trocar a árvore enquanto o outro monta a partir dela.
exec 8>"${XDG_RUNTIME_DIR:-/tmp}/streamworks-main-export.lock"
flock 8
rev="$("${REPO}/tools/ci/export_main.sh" "$WORK")"
if [ "$rev" != "$target" ]; then
  # O main andou entre a consulta e a exportação: implanta o que foi exportado.
  target="$rev"
fi
if ! (cd "${WORK}/apps/hub" && bash -c "$HUB_BUILD") >&2; then
  record failed "$target" "build do Hub falhou na máquina de cálculo"
  echo "$(stamp) deploy_host: build do Hub falhou; host segue em ${current:-sem revisão}" >&2
  exit 1
fi
if ! rsync -a --delete -e "$RSYNC_SSH" "${WORK}/apps/hub/out/renderer/" \
  "${HOST}:${REMOTE_ROOT}/apps/hub/out/renderer.next/"; then
  record failed "$target" "envio do renderer falhou"
  exit 1
fi
flock -u 8
if ! remote deploy "$REMOTE_ROOT" "$target"; then
  record failed "$target" "implantação no host falhou; versão anterior mantida"
  echo "$(stamp) deploy_host: implantação de ${target:0:12} falhou; host segue em ${current:-sem revisão}" >&2
  exit 1
fi
record ok "$target"
echo "$(stamp) deploy_host: host em ${target:0:12}"
