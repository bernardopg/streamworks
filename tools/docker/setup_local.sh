#!/usr/bin/env bash
# Inicializa a stack local preservando o estado recuperado no host.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMPOSE_DIR="${ROOT}/deploy/docker"
ENV_FILE="${COMPOSE_DIR}/.env"
RECOVERED_CONFIG="${STREAMWORKS_RECOVERED_CONFIG:-${HOME}/.config/StreamWorks Hub/workspace/config}"
STATE_DIR="${STREAMWORKS_LOCAL_STATE:-${HOME}/.local/share/streamworks-docker}"
STATE_CONFIG="${STATE_DIR}/config"

for command in docker openssl python3 rsync; do
  command -v "$command" >/dev/null || {
    echo "$command não encontrado; instale os pacotes descritos em docs/operations/docker-local.md" >&2
    exit 1
  }
done
docker compose version >/dev/null 2>&1 || {
  echo "Docker Compose não encontrado. No Arch: sudo pacman -S docker-compose" >&2
  exit 1
}

mkdir -p "$STATE_CONFIG" "$ROOT/data" "$ROOT/playlists" "$ROOT/logs"

# Defaults novos vêm do repositório; sources, bloqueios e preferências recuperados
# têm precedência e depois recebem apenas defaults ainda ausentes.
rsync -a --ignore-existing --exclude '.config.lock' "$ROOT/config/" "$STATE_CONFIG/"
if [ ! -f "$STATE_DIR/.initialized" ] && [ -d "$RECOVERED_CONFIG" ]; then
  for name in sources.txt blocked_hosts.txt gui_settings.json; do
    [ ! -f "$RECOVERED_CONFIG/$name" ] || cp -p "$RECOVERED_CONFIG/$name" "$STATE_CONFIG/$name"
  done
  python3 - "$RECOVERED_CONFIG/epgs.txt" "$STATE_CONFIG/epgs.txt" <<'PY'
import sys
from pathlib import Path

recovered, installed = map(Path, sys.argv[1:])
if recovered.is_file() and installed.is_file():
    current = installed.read_text(encoding="utf-8")
    names = {
        line.split("|", 1)[0].strip()
        for line in current.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    missing = [
        line.strip()
        for line in recovered.read_text(encoding="utf-8").splitlines()
        if line.strip()
        and not line.lstrip().startswith("#")
        and line.split("|", 1)[0].strip() not in names
    ]
    if missing:
        installed.write_text(
            current.rstrip() + "\n\n# Entradas ativas recuperadas do ambiente anterior.\n"
            + "\n".join(missing) + "\n",
            encoding="utf-8",
        )
PY
fi
python3 "$ROOT/tools/ci/merge_mutable_config.py" \
  --config-dir "$STATE_CONFIG" \
  --sources-default "$ROOT/config/sources.txt" \
  --blocked-default "$ROOT/config/blocked_hosts.txt" >/dev/null
touch "$STATE_DIR/.initialized"

playlist_token="$(openssl rand -hex 16)"
catalog_token="$(openssl rand -hex 32)"
if [ ! -f "$ENV_FILE" ]; then
  umask 077
  cat >"$ENV_FILE" <<EOF
STREAMWORKS_UID=$(id -u)
STREAMWORKS_GID=$(id -g)
STREAMWORKS_IMAGE_TAG=dev
STREAMWORKS_PIPELINE_TZ=America/Sao_Paulo
STREAMWORKS_DISPLAY_TZ=America/Sao_Paulo
STREAMWORKS_HTTP_PORT=8080
STREAMWORKS_CONFIG_DIR=${STATE_CONFIG}
STREAMWORKS_DATA_DIR=${ROOT}/data
STREAMWORKS_PLAYLISTS_DIR=${ROOT}/playlists
STREAMWORKS_LOGS_DIR=${ROOT}/logs
STREAMWORKS_PIPELINE_PRESET=sweet-full
STREAMWORKS_DISCOVERY_SCHEDULE=daily
IPTV_FFMPEG_MEMORY_LIMIT_MIB=640
IPTV_FFMPEG_MAX_ALLOC_BYTES=134217728
IPTV_FFMPEG_THREADS=1
IPTV_FFMPEG_MIN_AVAILABLE_MIB=2048
IPTV_CACHE_REVALIDATE_SAMPLE_PCT=5
IPTV_CACHE_ADAPTIVE_MIN_SAMPLES=20
IPTV_CACHE_ADAPTIVE_CONFIRM_PCT=30
IPTV_CACHE_ADAPTIVE_VALID_TTL=3600
IPTV_LOGO_SCAN=1
IPTV_LOGO_CONCURRENCY=24
IPTV_LOGO_MAX_PER_HOST=4
IPTV_LOGO_NEGATIVE_TTL=604800
IPTV_LOGO_TRANSIENT_TTL=900
IPTV_LOGO_RATE_LIMITED_HOSTS=i.imgur.com
IPTV_LOGO_RATE_LIMIT_HOST_BUDGET=300
IPTV_LOGO_RATE_LIMIT_HOST_INTERVAL=0.2
IPTV_LOGO_RATE_LIMIT_COOLDOWN=300
IPTV_LOGO_CANDIDATE_LIMIT=5
IPTV_LOGO_CACHE_MAX_BYTES=536870912
IPTV_LOGO_PROXY_CACHE_TTL=604800
IPTV_HEALTH_VALID_WARN_PCT=8
IPTV_HEALTH_VALID_CRITICAL_PCT=15
IPTV_SOURCE_FAILURE_STREAK=2
IPTV_SOURCE_RECOVERY_STREAK=2
IPTV_QUARANTINE_REVIVAL_STREAK=3
IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS=1
PLAYLIST_TOKEN=${playlist_token}
IPTV_CATALOG_AUTH_MODE=required
IPTV_CATALOG_READ_TOKENS=${catalog_token}
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
EOF
  chmod 600 "$ENV_FILE"
else
  playlist_token="$(sed -n 's/^PLAYLIST_TOKEN=//p' "$ENV_FILE" | head -1)"
fi

public_base="$(sed -n 's/^STREAMWORKS_PUBLIC_BASE_URL=//p' "$ENV_FILE" | head -1)"
if [ -z "$public_base" ] && command -v tailscale >/dev/null; then
  tailscale_name="$(tailscale status --json 2>/dev/null | python3 -c \
    'import json,sys; print(json.load(sys.stdin).get("Self",{}).get("DNSName","").rstrip("."))' \
    2>/dev/null || true)"
  [ -z "$tailscale_name" ] || public_base="https://${tailscale_name}"
fi
public_base="${public_base:-http://127.0.0.1:8080}"
if grep -q '^STREAMWORKS_PUBLIC_BASE_URL=' "$ENV_FILE"; then
  PUBLIC_BASE="$public_base" python3 - "$ENV_FILE" <<'PY'
import os
import sys
from pathlib import Path

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines()
value = os.environ["PUBLIC_BASE"]
path.write_text(
    "\n".join(
        f"STREAMWORKS_PUBLIC_BASE_URL={value}"
        if line.startswith("STREAMWORKS_PUBLIC_BASE_URL=")
        else line
        for line in lines
    )
    + "\n",
    encoding="utf-8",
)
PY
else
  printf 'STREAMWORKS_PUBLIC_BASE_URL=%s\n' "$public_base" >>"$ENV_FILE"
fi

python3 - "$STATE_CONFIG/gui_settings.json" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
try:
    settings = json.loads(path.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    settings = {}
settings.setdefault("full_validation", {})["input"] = "/opt/streamworks/playlists/current/normalized.m3u"
proxy = settings.setdefault("proxy", {})
proxy["all_proxy"] = "socks5h://tor:9050"
proxy["no_proxy"] = "127.0.0.1,::1,localhost,control-room,gateway,tor"
remote = settings.setdefault("remote_playlist", {})
# Este config pertence ao backend servidor. Auto-sincronizar contra o próprio
# gateway criaria um ciclo; o Hub desktop mantém seu config separado.
remote["url"] = ""
remote.setdefault("interval_minutes", 15)
path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

# O Hub instalado e o checkout de desenvolvimento passam a consumir a nova
# publicação. Apenas remote_playlist é alterado; workers, proxy e tema ficam.
python3 - "$playlist_token" "$public_base" \
  "$ROOT/config/gui_settings.json" "$RECOVERED_CONFIG/gui_settings.json" <<'PY'
import json
import sys
from pathlib import Path

token, base = sys.argv[1], sys.argv[2].rstrip("/")
for raw in sys.argv[3:]:
    path = Path(raw)
    if not path.is_file():
        continue
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        continue
    remote = settings.setdefault("remote_playlist", {})
    remote["url"] = f"{base}/p/{token}/playlists/functional.m3u"
    remote.setdefault("interval_minutes", 15)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

cd "$COMPOSE_DIR"
docker compose config --quiet
docker compose build control-room
docker compose up -d --no-build unbound control-room scheduler tor gateway

echo "Stack iniciada."
echo "  Estado operacional: $ROOT/{data,playlists,logs}"
echo "  Config mutável:      $STATE_CONFIG"
echo "  Gateway local:       http://127.0.0.1:8080/healthz"
echo "  Status:              docker compose -f $COMPOSE_DIR/compose.yml ps"
echo "  Pipeline manual:     docker compose -f $COMPOSE_DIR/compose.yml exec scheduler tools/ci/run_pipeline_remote.sh --no-notify"
