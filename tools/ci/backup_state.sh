#!/usr/bin/env bash
# Backup do estado do pipeline StreamWorks — roda no droplet via cron
# (domingo 11:00). Cache, catálogo, ponteiros e .env permitem recuperação
# verificável de validação e cutover.
#
# Mantém os 4 backups mais recentes em data/backups/.

set -euo pipefail

ROOT="/opt/streamworks"
DEST="${ROOT}/data/backups"
export TZ="${STREAMWORKS_PIPELINE_TZ:-Europe/Berlin}"
DATE="$(date +%Y-%m-%d)"
umask 077

mkdir -p "$DEST"

# Backups online de SQLite são seguros mesmo com o banco em uso. O catálogo
# também é estado de produção: sem ele não há cutover, export direto ou
# rollback verificável.
backup_sqlite() {
  local name="$1"
  "${ROOT}/.venv/bin/python" - "$ROOT" "$DEST" "$DATE" "$name" <<'PY'
import sqlite3
import sys
from pathlib import Path

root = Path(sys.argv[1])
destination = Path(sys.argv[2])
date = sys.argv[3]
name = sys.argv[4]
source = root / "data" / f"{name}.db"
if not source.is_file():
    print(f"backup sqlite skipped: {name}.db ausente")
    raise SystemExit(0)
target = destination / f"{name}-{date}.db"
src = sqlite3.connect(source)
dst = sqlite3.connect(target)
with dst:
    src.backup(dst)
dst.close()
src.close()
print(f"backup sqlite ok: {target.name}")
PY
  if [ -f "${DEST}/${name}-${DATE}.db" ]; then
    gzip -f "${DEST}/${name}-${DATE}.db"
  fi
}

backup_sqlite "validation_cache"
backup_sqlite "catalog"

# Ponteiros, candidatos e snapshots são necessários para recuperar uma
# promoção. O tar guarda só estado local; nunca é impresso em logs/notificações.
STATE_ARCHIVE="${DEST}/playlist-state-${DATE}.tar.gz"
tar -C "$ROOT" -czf "$STATE_ARCHIVE" \
  --ignore-failed-read \
  playlists/current.json playlists/catalog-promotion.json playlists/catalog-active.json \
  playlists/current playlists/candidates playlists/snapshots 2>/dev/null || true
chmod 600 "$STATE_ARCHIVE" 2>/dev/null || true

# .env (segredos — permissão restrita)
install -m 600 "${ROOT}/.env" "${DEST}/env-${DATE}.bak"

# Retenção: mantém os 4 mais recentes de cada tipo.
prune() {
  find "$DEST" -maxdepth 1 "$@" -printf '%T@ %p\n' \
    | sort -rn | tail -n +5 | cut -d' ' -f2- | xargs -r rm -f
}

# C7: `validation_cache-pre-full-*` vem do runner de full-validation e nunca era
# podado. O `!` é obrigatório: sem ele os dois tipos disputam a mesma cota de 4
# e um backup semanal some por causa de uma full-validation.
prune -name 'validation_cache-*.db.gz' ! -name 'validation_cache-pre-full-*.db.gz'
prune -name 'validation_cache-pre-full-*.db.gz'
prune -name 'catalog-*.db.gz'
# C7: nomenclatura antiga, não comprimida — 1,01 GB parados desde 2026-07-17.
# Disjunto de `catalog-*.db.gz`: `-name` casa o sufixo inteiro.
prune -name 'catalog-*.db'
prune -name 'playlist-state-*.tar.gz'
prune -name 'env-*.bak'

echo "$(date '+%F %T') backup concluído: $(du -sh "$DEST" | cut -f1) em ${DEST}"
