#!/usr/bin/env bash
# Mede linhas e branches do Python de produção (`src/` e `tools/`) com a suíte
# completa, nas mesmas flags do gate do CI (`-W error`, sem os benchmarks).
#
# Uso: tools/coverage/coverage_python.sh [diretório de saída]
#
# Não aplica `--cov-fail-under`: o piso de 93% continua só no job `pytest` do
# `ci.yml`. Aqui o objetivo é medir, e os pisos por componente ficam em
# `tools/coverage/floors.json`, conferidos por `coverage_ratchet.py`.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-coverage/python}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
cd "$root"

python -m pytest tests -q --tb=short -W error -n auto --dist worksteal \
  --ignore=tests/test_benchmarks.py \
  --cov=src --cov=tools --cov-branch \
  --cov-report=term:skip-covered \
  --cov-report="lcov:$out/python.lcov" \
  --cov-report="json:$out/python.json" \
  --junitxml="$out/junit.xml"
