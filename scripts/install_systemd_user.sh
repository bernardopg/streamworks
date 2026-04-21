#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYSTEMD_USER_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
SERVICE_NAME="iptv-refresh.service"
TIMER_NAME="iptv-refresh.timer"
SERVICE_PATH="$SYSTEMD_USER_DIR/$SERVICE_NAME"
TIMER_PATH="$SYSTEMD_USER_DIR/$TIMER_NAME"

mkdir -p "$SYSTEMD_USER_DIR"

cat > "$SERVICE_PATH" <<EOF
[Unit]
Description=IPTV daily refresh workflow

[Service]
Type=oneshot
WorkingDirectory=$ROOT
ExecStart=$ROOT/scripts/daily_refresh.sh
EOF

cat > "$TIMER_PATH" <<EOF
[Unit]
Description=Run IPTV refresh twice a day

[Timer]
OnCalendar=*-*-* 05,17:00:00
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now "$TIMER_NAME"

echo "Instalado: $TIMER_PATH"
echo "Ativo via: systemctl --user list-timers $TIMER_NAME"
