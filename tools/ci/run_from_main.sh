#!/usr/bin/env bash
# Roda um job do laptop a partir da exportação do `main`, nunca do checkout de
# trabalho (AUD-13).
#
# Os timers do systemd apontam para tools/ci/laptop_job.sh deste checkout, e até
# 2026-12-10 era o checkout que rodava: trocar de branch para trabalhar mudava
# os scripts da produção (o publish de um branch chegou a rodar no host antes do
# merge). Agora o laptop_job.sh do checkout só chama este lançador, que:
#
# 1. exporta o origin/main para o diretório de implantação (export_main.sh, o
#    mesmo do deploy_host.sh), com prazo curto e no lock da exportação;
# 2. liga o .env do checkout dentro da exportação (o .env não é versionado);
# 3. executa o laptop_job.sh da exportação, com STREAMWORKS_REPO apontando para
#    o checkout, de onde vêm as operações git.
#
# Se o GitHub não responde, segue na exportação anterior, que ainda é um `main`.
# Sem nenhuma exportação, roda o checkout e avisa.
set -euo pipefail

CHECKOUT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${CHECKOUT}/deploy/docker/.env"
data_dir="$(grep -E '^STREAMWORKS_DATA_DIR=' "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"' || true)"
WORK="${STREAMWORKS_DEPLOY_WORKDIR:-$(dirname "${data_dir:-/tmp/streamworks/data}")/deploy/main}"

if ! (
  flock -w "${STREAMWORKS_EXPORT_LOCK_WAIT:-600}" 9
  STREAMWORKS_REPO="$CHECKOUT" timeout "${STREAMWORKS_EXPORT_TIMEOUT:-60}" \
    "${CHECKOUT}/tools/ci/export_main.sh" "$WORK" >/dev/null
) 9>"${XDG_RUNTIME_DIR:-/tmp}/streamworks-main-export.lock"; then
  echo "aviso: exportação do main falhou; o job usa a exportação anterior" >&2
fi

export STREAMWORKS_REPO="$CHECKOUT"
if [ ! -x "${WORK}/tools/ci/laptop_job.sh" ] || [ ! -f "${WORK}/.revision" ]; then
  echo "aviso: sem exportação do main em ${WORK}; o job roda do checkout" >&2
  export STREAMWORKS_FROM_MAIN=checkout
  exec "${CHECKOUT}/tools/ci/laptop_job.sh" "$@"
fi
mkdir -p "${WORK}/deploy/docker"
ln -sfn "$ENV_FILE" "${WORK}/deploy/docker/.env"
STREAMWORKS_FROM_MAIN="$(cat "${WORK}/.revision")"
export STREAMWORKS_FROM_MAIN
exec "${WORK}/tools/ci/laptop_job.sh" "$@"
