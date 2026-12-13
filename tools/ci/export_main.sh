#!/usr/bin/env bash
# Exporta a árvore do `main` publicado (origin/main) para um diretório de
# trabalho e imprime a revisão exportada.
#
# A imagem de cálculo e a implantação do host saem daqui, não do checkout de
# desenvolvimento: os timers chamam os scripts deste repositório, e com o
# checkout num branch a imagem antes ficava parada (o rebuild exigia o
# checkout no `main` e limpo). O `git archive` leva só o que está versionado,
# então trabalho em andamento nunca chega aos runs nem ao host.
#
# O diretório é reaproveitado: `node_modules/` fica entre uma exportação e
# outra, e sem revisão nova nada é copiado.
#
# Uso: export_main.sh <diretório>
# Ambiente: STREAMWORKS_DEPLOY_REMOTE (padrão origin) e
#           STREAMWORKS_DEPLOY_BRANCH (padrão main).
set -euo pipefail

REPO="${STREAMWORKS_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
dest="${1:?uso: export_main.sh <diretório>}"
remote="${STREAMWORKS_DEPLOY_REMOTE:-origin}"
branch="${STREAMWORKS_DEPLOY_BRANCH:-main}"

git -C "$REPO" fetch --quiet "$remote" "$branch"
rev="$(git -C "$REPO" rev-parse FETCH_HEAD)"

mkdir -p "$dest"
if [ "$(cat "${dest}/.revision" 2>/dev/null || true)" != "$rev" ]; then
  tmp="$(mktemp -d "${dest%/}.tmp.XXXXXX")"
  trap 'rm -rf "$tmp"' EXIT
  git -C "$REPO" archive --format=tar "$rev" | tar -x -C "$tmp"
  # O .env do checkout entra como link (run_from_main.sh) e não pode sumir.
  # --checksum: o git archive grava o mtime do commit, e dois commits no mesmo
  # segundo com arquivo de mesmo tamanho passavam batido pelo rsync -a.
  rsync -a --checksum --delete --exclude 'node_modules/' --exclude '/.revision' \
    --exclude '/deploy/docker/.env' "${tmp}/" "${dest%/}/"
  printf '%s\n' "$rev" >"${dest}/.revision"
fi
# O compose monta apps/hub/out/renderer. Sem o diretório, o Docker o cria como
# root quando um job roda desta árvore, e a exportação seguinte não consegue
# apagá-lo: em 2026-12-12 isso parou a implantação do host e deixou os jobs na
# exportação antiga.
mkdir -p "${dest}/apps/hub/out/renderer"
printf '%s\n' "$rev"
