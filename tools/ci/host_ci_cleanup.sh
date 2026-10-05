#!/usr/bin/env bash
# Limpeza diária do host que roda o runner GitLab local e o backend Docker.
#
# Roda fora dos contêineres (precisa do socket Docker do usuário), chamado pelo
# timer de usuário `docker-runner-cleanup` (docs/ci-cd-release.md, seção
# "Retenção e armazenamento").
# Tudo o que remove é regenerável; o objetivo é impedir que o disco cresça sem
# deixar os pipelines mais lentos:
#
#   1. Contêineres de job do runner que já terminaram.
#   2. cache.zip dos volumes `runner-*` sem escrita há CACHE_MAX_AGE_DAYS. As
#      chaves vivas (lockfile atual, android-v4) são regravadas a cada pipeline
#      do main e nunca envelhecem; as órfãs (lockfile antigo, chave por ref de
#      tag/branch) somavam ~49 GB em 2026-10-05.
#   3. Imagens sem tag (pins por digest que o Renovate já substituiu), mantendo
#      as KEEP_UNTAGGED mais novas por repositório para o próximo job não baixar
#      de novo a imagem em uso.
#   4. Tags `streamworks-local:*` além das KEEP_LOCAL_TAGS mais novas. A imagem
#      em uso pelos contêineres nunca é removida (o `docker rmi` recusa).
#
# Uso: tools/ci/host_ci_cleanup.sh [--dry-run]

set -euo pipefail

CACHE_MAX_AGE_DAYS="${CACHE_MAX_AGE_DAYS:-14}"
KEEP_UNTAGGED="${KEEP_UNTAGGED:-2}"
KEEP_LOCAL_TAGS="${KEEP_LOCAL_TAGS:-3}"
DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*"; }

run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    log "dry-run: $*"
  else
    "$@" >/dev/null || log "falhou (ignorado): $*"
  fi
}

log "== contêineres de job encerrados =="
docker ps -aq --filter 'name=runner-' --filter 'status=exited' --filter 'status=dead' |
  while read -r id; do run docker rm "$id"; done

log "== caches do runner sem escrita há ${CACHE_MAX_AGE_DAYS} dias =="
find_args=(-name cache.zip -mtime "+${CACHE_MAX_AGE_DAYS}" -print)
[ "$DRY_RUN" -eq 1 ] || find_args+=(-delete)
docker volume ls -q --filter 'name=^runner-' | while read -r volume; do
  docker run --rm -v "${volume}:/cache" alpine:3.22 \
    find /cache "${find_args[@]}" | sed "s|^/cache|${volume}:|"
done

log "== imagens sem tag além das ${KEEP_UNTAGGED} mais novas por repositório =="
# `docker images` lista da mais nova para a mais antiga.
docker images --format '{{.Repository}} {{.Tag}} {{.ID}}' |
  awk -v keep="$KEEP_UNTAGGED" '$2 == "<none>" && ++seen[$1] > keep { print $3 }' |
  sort -u | while read -r id; do run docker rmi "$id"; done

log "== streamworks-local além das ${KEEP_LOCAL_TAGS} tags mais novas =="
docker images streamworks-local --format '{{.Repository}}:{{.Tag}}' |
  tail -n "+$((KEEP_LOCAL_TAGS + 1))" |
  while read -r ref; do run docker rmi "$ref"; done

log "== concluído =="
docker system df
