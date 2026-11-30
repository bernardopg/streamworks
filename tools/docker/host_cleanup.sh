#!/usr/bin/env bash
# Limpeza diária das imagens do backend Docker local.
#
# Roda fora dos contêineres (precisa do socket Docker do usuário), chamado pelo
# timer de usuário `streamworks-docker-cleanup` (docs/operations/docker-local.md,
# seção "Limpeza do host"). O CI saiu do host em 2026-11-30 (GitHub Actions
# hospedado); o que sobrou é impedir que rebuilds da imagem local acumulem
# camadas. Tudo o que remove é regenerável:
#
#   1. Imagens sem tag (pins por digest já substituídos), mantendo as
#      KEEP_UNTAGGED mais novas por repositório.
#   2. Tags `streamworks-local:*` além das KEEP_LOCAL_TAGS mais novas. A imagem
#      em uso pelos contêineres nunca é removida (o `docker rmi` recusa).
#
# Uso: tools/docker/host_cleanup.sh [--dry-run]

set -euo pipefail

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
