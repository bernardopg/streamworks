#!/usr/bin/env bash
# Configura o GitLab Runner Docker com paralelismo e KVM sem modo privileged.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMPOSE_DIR="$ROOT/deploy/docker"
TOKEN="${GITLAB_RUNNER_TOKEN:-${1:-}}"

if [ -z "$TOKEN" ]; then
  echo "Uso: GITLAB_RUNNER_TOKEN=glrt-... $0" >&2
  exit 2
fi
if [ ! -e /dev/kvm ]; then
  echo "Aviso: /dev/kvm ausente; android-emulator-smoke ficará sem aceleração." >&2
fi

dest="$COMPOSE_DIR/runner/config/config.toml"
mkdir -p "$(dirname "$dest")"
python3 - "$COMPOSE_DIR/runner/config/config.toml.example" "$dest" "$TOKEN" <<'PY'
import sys
from pathlib import Path

source = Path(sys.argv[1])
destination = Path(sys.argv[2])
token = sys.argv[3]
template = source.read_text(encoding="utf-8")
if "glrt-REPLACE_ME" not in template:
    raise SystemExit("placeholder do token não encontrado")
destination.write_text(template.replace("glrt-REPLACE_ME", token), encoding="utf-8")
PY
chmod 600 "$dest"

cd "$COMPOSE_DIR"
docker compose --profile ci up -d gitlab-runner
docker compose --profile ci exec -T gitlab-runner gitlab-runner verify

echo "GitLab Runner iniciado com concurrent=2, 5 CPU/10 GiB por job e /dev/kvm exposto."
