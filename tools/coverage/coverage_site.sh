#!/usr/bin/env bash
# Mede o site público (site/) com o Vitest e o provider v8: as bibliotecas e
# scripts de `site/src/` e o conferidor do build (`site/scripts/check-dist.ts`).
#
# Uso: tools/coverage/coverage_site.sh [diretório de saída]
#
# O Vitest não carrega os componentes `.astro`; o `coverage_report.py` os
# conta como descobertos e estimados a partir do fonte, para que não sumam do
# denominador. A saída padrão é `coverage/site-src` porque `coverage/site` é o
# relatório publicado no Pages.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-coverage/site-src}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
cd "$root/site"

npx vitest run --coverage \
  --coverage.provider=v8 \
  --coverage.include='src/**/*.ts' \
  --coverage.include='scripts/**/*.ts' \
  --coverage.exclude='src/**/*.d.ts' \
  --coverage.reporter=lcov \
  --coverage.reporter=json-summary \
  --coverage.reporter=text-summary \
  --coverage.reportsDirectory="$out"
