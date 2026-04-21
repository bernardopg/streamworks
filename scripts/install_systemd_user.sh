#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYSTEMD_USER_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
SERVICE_NAME="iptv-refresh.service"
TIMER_NAME="iptv-refresh.timer"
SERVICE_PATH="$SYSTEMD_USER_DIR/$SERVICE_NAME"
TIMER_PATH="$SYSTEMD_USER_DIR/$TIMER_NAME"
DRY_RUN=0

usage() {
  cat <<EOF
Uso: $(basename "$0") [--dry-run]

Instala um service e timer de usuario para o fluxo diario do IPTV workspace.

Opcoes:
  --dry-run   mostra os arquivos que seriam gerados sem gravar nada
  -h, --help  mostra esta ajuda
EOF
}

case "${1:-}" in
  --dry-run)
    DRY_RUN=1
    ;;
  -h|--help)
    usage
    exit 0
    ;;
  "")
    ;;
  *)
    echo "Opcao desconhecida: $1" >&2
    usage >&2
    exit 1
    ;;
esac
SERVICE_TEXT=$(cat <<EOF
[Unit]
Description=IPTV daily refresh workflow

[Service]
Type=oneshot
WorkingDirectory=$ROOT
ExecStart=$ROOT/scripts/daily_refresh.sh
EOF
)

TIMER_TEXT=$(cat <<EOF
[Unit]
Description=Run IPTV refresh twice a day

[Timer]
OnCalendar=*-*-* 05,17:00:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
)

if [[ "$DRY_RUN" -eq 1 ]]; then
  printf 'SERVICE_PATH=%s\n%s\n' "$SERVICE_PATH" "$SERVICE_TEXT"
  printf '\nTIMER_PATH=%s\n%s\n' "$TIMER_PATH" "$TIMER_TEXT"
  exit 0
fi

mkdir -p "$SYSTEMD_USER_DIR"

printf '%s\n' "$SERVICE_TEXT" > "$SERVICE_PATH"
printf '%s\n' "$TIMER_TEXT" > "$TIMER_PATH"

systemctl --user daemon-reload
systemctl --user enable --now "$TIMER_NAME"

echo "Instalado: $TIMER_PATH"
echo "Ativo via: systemctl --user list-timers $TIMER_NAME"
