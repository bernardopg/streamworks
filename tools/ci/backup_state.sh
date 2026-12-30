#!/usr/bin/env bash
# Backup semanal verificável do estado StreamWorks — domingo 11:00.
set -euo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
ENV_FILE="${ROOT}/.env"
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/load_env.sh"
streamworks_load_env "$ROOT"

DEST="${ROOT}/data/backups"
NOTIFY="${ROOT}/tools/ci/notify_telegram.sh"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
LOCK_WAIT="${STREAMWORKS_BACKUP_LOCK_WAIT:-14400}"
export TZ="${STREAMWORKS_PIPELINE_TZ:-America/Sao_Paulo}"
DATE="$(date +%Y-%m-%d)"
umask 077
mkdir -p "$DEST"

# R4-CRON-CADENCE: estado observável do job (data/run-state/aux-backup.json).
# O watchdog lê esse estado para alertar e reagendar adiamentos por lock; uma
# falha ao gravar o estado nunca derruba o job.
aux_state() {
  "${ROOT}/.venv/bin/python" "${ROOT}/tools/ci/run_state.py" --root "$ROOT" aux --job backup "$@" \
    >/dev/null 2>&1 || true
}

notify() {
  [ -x "$NOTIFY" ] || return 0
  "$NOTIFY" "$@" || true
}

on_error() {
  local rc=$?
  trap - ERR
  message="Backup semanal falhou (exit ${rc}). Estado publicado não foi alterado; veja logs/backup.log."
  echo "$(date '+%F %T %Z') ${message}" >&2
  notify --error "Backup semanal falhou" "$message"
  aux_state --status failed --exit-code "$rc"
  exit "$rc"
}
trap on_error ERR

exec 9>"$PIPELINE_LOCK"
started="$(date +%s)"
if ! flock -w "$LOCK_WAIT" 9; then
  message="Backup não iniciou: pipeline ativo por mais de ${LOCK_WAIT}s."
  echo "$(date '+%F %T %Z') ${message}"
  notify --warn "Backup semanal adiado" "$message"
  aux_state --status deferred_lock --lock-waited "$LOCK_WAIT"
  exit 75
fi
waited=$(( $(date +%s) - started ))
aux_state --status started --lock-waited "$waited"
echo "StreamWorks backup — $(date '+%F %T %Z') (lock aguardado: ${waited}s)"

backup_sqlite() {
  local name="$1"
  "${ROOT}/.venv/bin/python" - "$ROOT" "$DEST" "$DATE" "$name" <<'PY'
import sqlite3
import sys
from pathlib import Path

root, destination = Path(sys.argv[1]), Path(sys.argv[2])
date, name = sys.argv[3], sys.argv[4]
source = root / "data" / f"{name}.db"
if not source.is_file():
    raise FileNotFoundError(source)
target = destination / f"{name}-{date}.db"
with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
    src.backup(dst)
with sqlite3.connect(f"file:{target}?mode=ro", uri=True) as check:
    result = check.execute("PRAGMA quick_check(1)").fetchone()[0]
if result != "ok":
    raise RuntimeError(f"quick_check de {target.name}: {result}")
print(f"backup sqlite verificado: {target.name}")
PY
  rm -f "${DEST}/${name}-${DATE}.db-wal" "${DEST}/${name}-${DATE}.db-shm"
  gzip -f "${DEST}/${name}-${DATE}.db"
}

backup_sqlite "validation_cache"
backup_sqlite "catalog"
# Cofre: estado por stream. Sem ele o reteste espaçado recomeça do zero e só
# volta a economizar validação depois de três runs.
[ ! -f "${ROOT}/data/stream_vault.db" ] || backup_sqlite "stream_vault"

# A árvore e o ponteiro precisam pertencer à mesma geração; o lock impede
# cutover, rollback ou poda enquanto o tar é construído.
state_paths=(config playlists/current.json playlists/current playlists/snapshots)
for optional in \
  playlists/catalog-promotion.json playlists/catalog-active.json playlists/candidates \
  data/vault; do
  [ ! -e "${ROOT}/${optional}" ] || state_paths+=("$optional")
done
STATE_ARCHIVE="${DEST}/playlist-state-${DATE}.tar.gz"
# A trava vale para o inode: restaurada, seria outra.
tar -C "$ROOT" --exclude='config/.config.lock' -czf "$STATE_ARCHIVE" "${state_paths[@]}"
tar -tzf "$STATE_ARCHIVE" >/dev/null
chmod 600 "$STATE_ARCHIVE"

install -m 600 "$ENV_FILE" "${DEST}/env-${DATE}.bak"

# Retenção: mantém os 4 mais recentes de cada tipo.
prune() {
  find "$DEST" -maxdepth 1 "$@" -printf '%T@ %p\n' \
    | sort -rn | tail -n +5 | cut -d' ' -f2- | xargs -r rm -f
}

prune -name 'validation_cache-*.db.gz' \
  ! -name 'validation_cache-pre-full-*.db.gz' \
  ! -name 'validation_cache-pre-recovery-*.db.gz' \
  ! -name 'validation_cache-failed-*.db.gz'
prune -name 'validation_cache-pre-full-*.db.gz'
prune -name 'validation_cache-pre-recovery-*.db.gz'
# Compacta e retém caches exaustivos de runs recusados para investigação.
find "$DEST" -maxdepth 1 -type f -name 'validation_cache-failed-*.db' \
  -exec gzip -f {} +
prune -name 'validation_cache-failed-*.db.gz'
prune -name 'catalog-*.db.gz'
prune -name 'catalog-*.db'
prune -name 'stream_vault-*.db.gz'
prune -name 'playlist-state-*.tar.gz'
prune -name 'env-*.bak'
# Resíduos vazios de versões antigas da verificação SQLite.
find "$DEST" -maxdepth 1 -type f \
  \( -name '*.db-wal' -o -name '*.db-shm' \) -delete

size="$(du -sh "$DEST" | cut -f1)"
echo "$(date '+%F %T %Z') backup concluído: ${size} em ${DEST}"
aux_state --status completed --exit-code 0
notify --success "Backup semanal concluído" \
  "SQLite verificado com quick_check.
Ponteiro, playlists e snapshots verificados no arquivo tar.
Retenção: 4 gerações por família.
Uso total: ${size}."
