#!/usr/bin/env bash
# Reproduz localmente os gates bloqueantes do pipeline, na mesma ordem.
#
# Por que existe: a cada round de revisão o CI reprovava por um gate que não foi
# rodado localmente (formatação do ruff, piso de cobertura, shellcheck antigo).
# Rodar os comandos "de cabeça" não é reproduzível; este script é a definição
# executável de "terminei".
#
# Uso:
#   tools/ci/preflight.sh              # gates rápidos (lint, tipos, format, config)
#   tools/ci/preflight.sh --python     # + pytest com o piso de cobertura
#   tools/ci/preflight.sh --hub        # + lint/typecheck/test/build do Hub
#   tools/ci/preflight.sh --all        # tudo
#   tools/ci/preflight.sh --list       # só mostra o que rodaria
#
# Sempre use os binários de .venv: o PATH global pode ter ruff mpy/pytest de
# outra versão (o ruff global costuma estar à frente do pinado no CI).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

VENV_BIN="$ROOT/.venv/bin"
if [ ! -x "$VENV_BIN/python" ]; then
  echo "erro: .venv ausente. Rode: uv sync  (ou python -m venv .venv && pip install -e '.[dev]')" >&2
  exit 2
fi
PY="$VENV_BIN/python"
RUFF="$VENV_BIN/ruff"
MYPY="$VENV_BIN/mypy"

RUN_PYTHON=0
RUN_HUB=0
RUN_LIST=0
for arg in "$@"; do
  case "$arg" in
    --python) RUN_PYTHON=1 ;;
    --hub) RUN_HUB=1 ;;
    --all) RUN_PYTHON=1; RUN_HUB=1 ;;
    --list) RUN_LIST=1 ;;
    -h | --help)
      sed -n '2,18p' "$0"
      exit 0
      ;;
    *)
      echo "argumento desconhecido: $arg (use --help)" >&2
      exit 2
      ;;
  esac
done

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

run() {
  if [ "$RUN_LIST" -eq 1 ]; then
    printf '  %s\n' "$*"
    return 0
  fi
  "$@"
}

step "ruff check src tests tools"
run "$RUFF" check src tests tools

step "ruff format --check src tests tools"
run "$RUFF" format --check src tests tools

step "mypy src"
run "$MYPY" src

step "yamllint (.github)"
# yamllint está em requirements-dev. Se o módulo não existir no .venv, avisa em
# vez de reprovar — não é um gate que o agente possa instalar sem rede.
if [ "$RUN_LIST" -eq 1 ]; then
  printf '  yamllint .github\n'
elif "$PY" -c "import yamllint" 2>/dev/null; then
  "$PY" -m yamllint .github
else
  printf '  (pulado: yamllint ausente no .venv — uv pip install yamllint==1.38.0)\n'
fi

step "actionlint (.github/workflows)"
# Mesma imagem pinada do job ci-config; sem Docker, avisa em vez de reprovar.
if [ "$RUN_LIST" -eq 1 ]; then
  printf '  docker run --rm -v %s:/repo -w /repo %s\n' "$ROOT" "$(tools/ci/ci_image.sh actionlint)"
elif command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  docker run --rm -v "$ROOT:/repo" -w /repo "$(tools/ci/ci_image.sh actionlint)" -color
else
  printf '  (pulado: Docker indisponível)\n'
fi

step "metadados de release"
run "$PY" tools/check_release_metadata.py
run "$PY" tools/check_android_release_config.py

step "instruções de agentes sincronizadas com AGENTS.md"
run "$PY" tools/check_agent_instructions.py

step "shellcheck (tools/**/*.sh)"
if [ "$RUN_LIST" -eq 1 ]; then
  printf '  find tools -name "*.sh" | xargs shellcheck\n'
elif command -v shellcheck >/dev/null 2>&1; then
  # O CI usa 0.12.x pinado. A 0.10 do apt deixa passar SC2015 que o runner
  # reprova — já queimou a tag v1.1.15.
  local_version="$(shellcheck --version | awk '/^version:/ {print $2}')"
  case "$local_version" in
    0.12.*) ;;
    *) printf '  ATENCAO: shellcheck %s local != 0.12.x do CI\n' "$local_version" >&2 ;;
  esac
  find tools -type f -name '*.sh' -print0 | xargs -0 -r shellcheck
else
  printf '  (pulado: shellcheck ausente)\n'
fi

if [ "$RUN_PYTHON" -eq 1 ]; then
  step "pytest com piso de cobertura (93%)"
  # O pytest-xdist não vem no extra `dev`: o pin com hash é o mesmo do CI.
  if [ "$RUN_LIST" -eq 0 ] && ! "$PY" -c 'import xdist' 2>/dev/null; then
    echo "erro: pytest-xdist ausente no .venv. O comando está no cabeçalho de" \
      ".github/ci-tools/requirements-xdist.txt" >&2
    exit 2
  fi
  run "$PY" -m pytest tests -q --tb=short -W error -n auto --dist worksteal \
    --ignore=tests/test_benchmarks.py \
    --cov=src --cov-branch --cov-fail-under=93 --cov-report=term
fi

if [ "$RUN_HUB" -eq 1 ]; then
  step "Hub: lint + typecheck + test:coverage + build"
  run npm --prefix apps/hub run lint
  run npm --prefix apps/hub run typecheck
  run npm --prefix apps/hub run test:coverage
  run npm --prefix apps/hub run build
fi

step "preflight concluído"
echo "gates rápidos OK${RUN_PYTHON:+ (+pytest)}${RUN_HUB:+ (+hub)}"
