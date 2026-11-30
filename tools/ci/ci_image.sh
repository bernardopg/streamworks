#!/usr/bin/env sh
# Imprime a imagem pinada de um estágio de .github/ci-images/Dockerfile.
#
# Uso: tools/ci/ci_image.sh <estágio>
# Ex.: docker run --rm "$(tools/ci/ci_image.sh shellcheck)" --version
set -eu

name="${1:?uso: $0 <estágio>}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
image="$(awk -v name="$name" \
  'toupper($1) == "FROM" && toupper($3) == "AS" && $4 == name { print $2; exit }' \
  "$root/.github/ci-images/Dockerfile")"
if [ -z "$image" ]; then
  echo "estágio desconhecido em .github/ci-images/Dockerfile: $name" >&2
  exit 1
fi
printf '%s\n' "$image"
