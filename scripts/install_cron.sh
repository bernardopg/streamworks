#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CRON_LINE="0 5 * * * cd '$ROOT' && '$ROOT/scripts/daily_refresh.sh' >> '$ROOT/logs/cron.log' 2>&1"

current="$(crontab -l 2>/dev/null || true)"
if grep -Fq "$ROOT/scripts/daily_refresh.sh" <<< "$current"; then
  echo "Cron já existe"
  exit 0
fi

{
  printf '%s\n' "$current"
  printf '%s\n' "$CRON_LINE"
} | crontab -

echo "Cron instalado: $CRON_LINE"
