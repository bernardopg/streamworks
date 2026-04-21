#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python3 "$ROOT/src/iptv_pipeline.py" dashboard >/dev/null
DASH="$ROOT/data/dashboard/index.html"

if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$DASH" >/dev/null 2>&1 || true
fi

echo "Dashboard gerado em: $DASH"
