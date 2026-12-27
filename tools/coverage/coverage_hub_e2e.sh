#!/usr/bin/env bash
# Mede o que o E2E do Playwright executa do renderer compilado (COV-12).
#
# Uso: tools/coverage/coverage_hub_e2e.sh [diretório de saída] [arquivos do Playwright]
#
# Compila o Hub com source maps, roda a suíte com HUB_E2E_COVERAGE_DIR e
# converte com tools/coverage/v8_maps_to_lcov.py. Grava lcov.info e summary.md.
# É evidência separada: não entra no relatório de cobertura nem nos pisos.
# Precisa do ffmpeg, do Chromium do Playwright e de uma tela (xvfb-run no CI).
# No fim, refaz o build sem source maps.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-coverage/hub-e2e}"
shift || true
mkdir -p "$out"
out="$(cd "$out" && pwd)"
raw="$out/v8"
rm -rf "$raw"

cd "$root/apps/hub"
export HUB_E2E_COVERAGE_DIR="$raw"
npm run build
status=0
npx playwright test "$@" || status=$?

cd "$root"
python3 tools/coverage/v8_maps_to_lcov.py "$raw" apps/hub/out/renderer/assets "$out/lcov.info"
unset HUB_E2E_COVERAGE_DIR
npm --prefix apps/hub run build >/dev/null
exit "$status"
