# shellcheck shell=bash
# Carrega a configuração dos jobs operacionais na mesma precedência do docker
# compose: `.env` < `environment:` do serviço. Os ajustes salvos pela UI
# (runtime_settings.py --export) continuam vindo depois, em cada script.
#
# O cron do Debian inicia cada job com ambiente limpo, e reler só o `.env`
# descartava o `environment:` do compose (inclusive o compose.override.yml de
# cada host). tools/ci/container_env.py grava na subida do contêiner as chaves
# que o compose sobrescreveu; elas são reaplicadas aqui depois do `.env`.
# Fora do Docker o arquivo não existe e só o `.env` vale, como antes.
#
# Uso (com ROOT já definido):
#   . "$(dirname "${BASH_SOURCE[0]}")/load_env.sh"
#   streamworks_load_env "$ROOT"

streamworks_load_env() {
  local _sw_root="$1"
  local _sw_snapshot="${STREAMWORKS_CONTAINER_ENV_FILE:-/run/streamworks/container-env.sh}"
  if [ -f "${_sw_root}/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "${_sw_root}/.env"
    set +a
  fi
  if [ -r "$_sw_snapshot" ]; then
    # shellcheck disable=SC1090
    . "$_sw_snapshot"
  fi
}
