#!/usr/bin/env bash
# Lado do host de publicação da implantação contínua (OPS-01).
#
# Não roda sozinho: tools/ci/deploy_host.sh o envia por SSH (`bash -s`) a cada
# implantação, então o host não precisa estar atualizado para receber a
# versão nova deste script.
#
#   revision <raiz>        imprime a revisão da imagem do control-room em
#                          execução (label org.opencontainers.image.revision)
#   deploy <raiz> <rev>    leva o checkout do host a <rev> (fast-forward),
#                          reconstrói a imagem com STREAMWORKS_REVISION=<rev>,
#                          troca o renderer do Hub por <raiz>/apps/hub/out/
#                          renderer.next (enviado antes) e recria o
#                          control-room. Só termina com sucesso quando o
#                          healthcheck do contêiner fica "healthy".
#
# Falha em qualquer passo deixa a versão anterior servindo: build quebrado não
# toca no contêiner; contêiner novo sem saúde volta à imagem, ao renderer e ao
# checkout de antes.
set -euo pipefail

SERVICE="control-room"
HEALTH_TIMEOUT="${STREAMWORKS_DEPLOY_HEALTH_TIMEOUT:-240}"
HEALTH_INTERVAL="${STREAMWORKS_DEPLOY_HEALTH_INTERVAL:-5}"
ROLLBACK_TAG="streamworks-local:rollback"

log() { printf 'deploy_host: %s\n' "$*" >&2; }

compose() {
  (cd "${ROOT}/deploy/docker" && docker compose "$@")
}

container_id() {
  compose ps -q "$SERVICE" 2>/dev/null | head -n 1
}

running_revision() {
  local id image
  id="$(container_id)"
  [ -n "$id" ] || return 0
  image="$(docker inspect --format '{{.Image}}' "$id" 2>/dev/null)" || return 0
  docker image inspect "$image" \
    --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' 2>/dev/null || true
}

service_image() {
  grep -m 1 '^streamworks-local:' <<<"$(compose config --images 2>/dev/null)" || true
}

wait_healthy() {
  local waited=0 id status
  while [ "$waited" -lt "$HEALTH_TIMEOUT" ]; do
    id="$(container_id)"
    if [ -n "$id" ]; then
      status="$(docker inspect --format '{{.State.Health.Status}}' "$id" 2>/dev/null || true)"
      if [ "$status" = healthy ]; then
        return 0
      fi
    fi
    sleep "$HEALTH_INTERVAL"
    waited=$((waited + HEALTH_INTERVAL))
  done
  return 1
}

# AUD-12: o contêiner novo começa sem o catálogo v2 em memória, e o host leva
# ~9 min para montá-lo no primeiro pedido; o aparelho que sincronizasse nessa
# janela estourava o prazo. Aquece antes de dar o deploy por concluído. Falha
# aqui só avisa: o serviço já está saudável.
warm_catalog() {
  local token
  [ "${STREAMWORKS_DEPLOY_WARM:-1}" = "1" ] || return 0
  token="$(grep -E '^IPTV_CATALOG_READ_TOKENS=' "${ROOT}/deploy/docker/.env" 2>/dev/null |
    tail -n 1 | cut -d= -f2- | tr -d '"' | cut -d, -f1 || true)"
  if [ -z "$token" ]; then
    log "sem IPTV_CATALOG_READ_TOKENS; catálogo v2 não aquecido"
    return 0
  fi
  curl -s -o /dev/null --connect-timeout 5 --max-time "${STREAMWORKS_DEPLOY_WARM_TIMEOUT:-900}" \
    -w "deploy_host: catálogo v2 aquecido: HTTP %{http_code} em %{time_total}s\n" \
    -H "Authorization: Bearer ${token}" http://127.0.0.1:8472/api/catalog-v2/manifest >&2 ||
    log "não foi possível aquecer o catálogo v2"
}

# O gateway (Caddy) lê o Caddyfile por bind mount e roda com `admin off`, então
# rota nova só vale com o contêiner recriado; o checkout troca o arquivo por
# outro inode, e o contêiner antigo segue lendo o antigo. Em 2026-12-15 a rota
# de eventos de reprodução (AUD-19) foi implantada e o gateway ficou sem ela.
# Compara o que o gateway lê com o arquivo do checkout e recria só quando
# diferem; gateway parado ou ausente não é assunto daqui. Falha só avisa.
refresh_gateway() {
  local running_conf
  running_conf="$(compose exec -T gateway cat /etc/caddy/Caddyfile 2>/dev/null)" || return 0
  if [ "$running_conf" = "$(cat "${ROOT}/deploy/docker/Caddyfile" 2>/dev/null)" ]; then
    return 0
  fi
  log "Caddyfile mudou; recriando o gateway"
  compose up -d --no-deps --force-recreate gateway >&2 || log "não foi possível recriar o gateway"
}

deploy() {
  local rev="$1" old_head image renderer
  renderer="${ROOT}/apps/hub/out/renderer"
  # Trava do lado do host: cobre também uma implantação vinda de outra
  # máquina. Sem ela, duas trocas do renderer se cruzam e o contêiner sobe
  # com a pasta vazia (o Docker a recria como root).
  mkdir -p "$(dirname "$renderer")"
  exec 9>"${renderer}.lock"
  if ! flock -n 9; then
    log "outra implantação em andamento neste host; nada mudou"
    return 1
  fi
  if [ ! -d "${renderer}.next" ]; then
    log "renderer novo ausente em ${renderer}.next"
    return 1
  fi
  old_head="$(git -C "$ROOT" rev-parse HEAD)"
  git -C "$ROOT" fetch --quiet origin
  if ! git -C "$ROOT" merge --ff-only --quiet "$rev"; then
    log "checkout do host não avança até ${rev:0:12} por fast-forward; nada mudou"
    rm -rf "${renderer}.next"
    return 1
  fi

  image="$(service_image)"
  if [ -n "$image" ] && docker image inspect "$image" >/dev/null 2>&1; then
    docker tag "$image" "$ROLLBACK_TAG"
  fi
  log "construindo ${image:-a imagem} em ${rev:0:12}"
  if ! STREAMWORKS_REVISION="$rev" compose build "$SERVICE" >&2; then
    log "build falhou; o control-room segue na versão anterior"
    git -C "$ROOT" reset --quiet --keep "$old_head"
    rm -rf "${renderer}.next"
    docker image rm "$ROLLBACK_TAG" >/dev/null 2>&1 || true
    return 1
  fi

  rm -rf "${renderer}.prev"
  if [ -d "$renderer" ]; then
    mv "$renderer" "${renderer}.prev"
  fi
  mv "${renderer}.next" "$renderer"
  compose up -d --no-deps "$SERVICE" >&2
  if wait_healthy; then
    rm -rf "${renderer}.prev"
    docker image rm "$ROLLBACK_TAG" >/dev/null 2>&1 || true
    log "control-room saudável em ${rev:0:12}"
    refresh_gateway
    warm_catalog
    return 0
  fi

  log "control-room novo sem saúde em ${HEALTH_TIMEOUT}s; voltando à versão anterior"
  if [ -n "$image" ] && docker image inspect "$ROLLBACK_TAG" >/dev/null 2>&1; then
    docker tag "$ROLLBACK_TAG" "$image"
    docker image rm "$ROLLBACK_TAG" >/dev/null 2>&1 || true
  fi
  if [ -d "${renderer}.prev" ]; then
    rm -rf "$renderer"
    mv "${renderer}.prev" "$renderer"
  fi
  git -C "$ROOT" reset --quiet --keep "$old_head"
  compose up -d --no-deps "$SERVICE" >&2 || true
  return 1
}

command="${1:-}"
ROOT="${2:-}"
if [ -z "$ROOT" ] || [ ! -d "$ROOT" ]; then
  log "uso: deploy_host_remote.sh <revision|deploy> <raiz> [revisão]"
  exit 2
fi
case "$command" in
  revision) running_revision ;;
  deploy) deploy "${3:?revisão ausente}" ;;
  *)
    log "comando inválido: ${command}"
    exit 2
    ;;
esac
