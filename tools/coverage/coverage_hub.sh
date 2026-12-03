#!/usr/bin/env bash
# Mede o Hub inteiro com o Vitest: a interface React (`src/renderer/`) e o
# processo main/preload do Electron (`src/main/`, `src/preload/`).
#
# Uso: tools/coverage/coverage_hub.sh [diretório de saída]
#
# O `vitest.config.ts` do CI só inclui o renderer e mantém os pisos dele; aqui o
# `include` cobre também o main e o preload, que hoje ficam fora do relatório, e
# os pisos ficam zerados porque quem decide é `coverage_ratchet.py`.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-coverage/hub}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
cd "$root/apps/hub"

npx vitest run --coverage \
  --coverage.include='src/renderer/src/**/*.{ts,tsx}' \
  --coverage.include='src/main/**/*.ts' \
  --coverage.include='src/preload/**/*.ts' \
  --coverage.exclude='src/**/*.test.{ts,tsx}' \
  --coverage.exclude='src/renderer/src/main.tsx' \
  --coverage.exclude='src/renderer/src/types/**' \
  --coverage.exclude='src/**/*.d.ts' \
  --coverage.reporter=lcov \
  --coverage.reporter=json-summary \
  --coverage.reporter=text-summary \
  --coverage.reportsDirectory="$out" \
  --coverage.thresholds.lines=0 \
  --coverage.thresholds.functions=0 \
  --coverage.thresholds.branches=0 \
  --coverage.thresholds.statements=0
