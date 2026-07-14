#!/usr/bin/env bash
# Backup do estado do pipeline StreamWorks — roda no droplet via cron
# (domingo 05:00). O ativo caro é o validation_cache.db (horas de validação
# acumuladas); o .env vai junto por ser irrecuperável.
#
# Mantém os 4 backups mais recentes em data/backups/.

set -euo pipefail

ROOT="/opt/streamworks"
DEST="${ROOT}/data/backups"
DATE="$(date +%Y-%m-%d)"

mkdir -p "$DEST"

# Backup online do SQLite (seguro mesmo com o banco em uso)
"${ROOT}/.venv/bin/python" - "$DATE" <<'PY'
import sqlite3
import sys

date = sys.argv[1]
src = sqlite3.connect("/opt/streamworks/data/validation_cache.db")
dst = sqlite3.connect(f"/opt/streamworks/data/backups/validation_cache-{date}.db")
with dst:
    src.backup(dst)
dst.close()
src.close()
print(f"backup sqlite ok: validation_cache-{date}.db")
PY

gzip -f "${DEST}/validation_cache-${DATE}.db"

# .env (segredos — permissão restrita)
install -m 600 "${ROOT}/.env" "${DEST}/env-${DATE}.bak"

# Retenção: mantém os 4 mais recentes de cada tipo
for pattern in 'validation_cache-*.db.gz' 'env-*.bak'; do
  find "$DEST" -maxdepth 1 -name "$pattern" -printf '%T@ %p\n' \
    | sort -rn | tail -n +5 | cut -d' ' -f2- | xargs -r rm -f
done

echo "$(date '+%F %T') backup concluído: $(du -sh "$DEST" | cut -f1) em ${DEST}"
