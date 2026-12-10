#!/usr/bin/env bash
# Mede o relatório estático (src/reporting/dashboard/app.js) no Chromium (COV-11).
#
# Uso: tools/coverage/coverage_dashboard.sh [diretório de saída]
#
# O app.js só roda no navegador: o apps/hub/e2e/dashboard.spec.ts grava a
# cobertura V8 de cada teste com DASHBOARD_COVERAGE_DIR, e
# tools/coverage/v8_to_lcov.py a converte em LCOV por linha, com as linhas
# executáveis estimadas do arquivo (o mesmo denominador de antes da medição).
# Precisa do Chromium do Playwright instalado (npx playwright install chromium).
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-coverage/dashboard}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
raw="$out/v8"
rm -rf "$raw"

cd "$root/apps/hub"
DASHBOARD_COVERAGE_DIR="$raw" npx playwright test e2e/dashboard.spec.ts

cd "$root"
python3 tools/coverage/v8_to_lcov.py "$raw" "$out/lcov.info" src/reporting/dashboard/app.js
