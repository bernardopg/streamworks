#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MANAGER="$BASE_DIR/iptv-manager.sh"

export GTK_THEME="${GTK_THEME:-Adwaita:dark}"
export GDK_BACKEND="${GDK_BACKEND:-wayland}"
export GTK_CSD=1
export XDG_CURRENT_DESKTOP="${XDG_CURRENT_DESKTOP:-Hyprland}"
export NO_AT_BRIDGE=1

have_gui() {
  [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]
}

notify_action() {
  local title="$1"
  local text="$2"
  if have_gui && command -v zenity >/dev/null 2>&1; then
    env GTK_THEME="$GTK_THEME" GDK_BACKEND="$GDK_BACKEND" GTK_CSD=1 NO_AT_BRIDGE=1 \
      zenity --info --title="$title" --text="$text" --width=380 2>/dev/null || true
  else
    echo "$title: $text"
  fi
}

pick_player() {
  local player=""
  if have_gui && command -v zenity >/dev/null 2>&1; then
    player=$(env GTK_THEME="$GTK_THEME" GDK_BACKEND="$GDK_BACKEND" GTK_CSD=1 NO_AT_BRIDGE=1 zenity --list \
      --title='IPTV Manager - Player' \
      --width=420 --height=260 \
      --window-icon=video-player \
      --column='Player' mpv vlc ffplay 2>/dev/null || true)
  elif have_gui && command -v wofi >/dev/null 2>&1; then
    player=$(printf 'mpv\nvlc\nffplay\n' | wofi --dmenu --prompt 'Player' --normal-window 2>/dev/null || true)
  elif have_gui && command -v rofi >/dev/null 2>&1; then
    player=$(printf 'mpv\nvlc\nffplay\n' | rofi -dmenu \
      -theme-str 'window { background-color: #1e1e2e; } mainbox { background-color: #1e1e2e; } listview { background-color: #1e1e2e; }' \
      -p 'Player' 2>/dev/null || true)
  fi
  echo "${player:-mpv}"
}

pick_text() {
  local title="$1"
  local text="$2"
  local default_value="${3:-}"
  local value=""
  if have_gui && command -v zenity >/dev/null 2>&1; then
    value=$(env GTK_THEME="$GTK_THEME" GDK_BACKEND="$GDK_BACKEND" GTK_CSD=1 NO_AT_BRIDGE=1 zenity --entry \
      --title="$title" \
      --text="$text" \
      --entry-text="$default_value" \
      --width=520 2>/dev/null || true)
  fi
  if [[ -z "$value" ]]; then
    if [[ -n "$default_value" ]]; then
      read -r -p "$text [$default_value]: " value
      value="${value:-$default_value}"
    else
      read -r -p "$text: " value
    fi
  fi
  echo "$value"
}

launch_player() {
  local url="$1"
  local player="${2:-mpv}"
  local name="${3:-Canal}"
  "$BASE_DIR/autoplay.sh" "$url" "$player" "$name"
}

show_menu_gui() {
  while true; do
    local choice=""
    if have_gui && command -v zenity >/dev/null 2>&1; then
      choice=$(env GTK_THEME="$GTK_THEME" GDK_BACKEND="$GDK_BACKEND" GTK_CSD=1 NO_AT_BRIDGE=1 zenity --list \
        --title='IPTV Manager' \
        --width=920 --height=620 \
        --window-icon=video-player \
        --text='Escolha uma acao para canais de video e streams legais.' \
        --column='Ação' --column='Descrição' \
        update 'Baixar listas atualizadas' \
        validate 'Validar streams da lista' \
        browse 'Abrir menu interativo' \
        control 'Abrir control room web' \
        stats 'Ver estatísticas' \
        kodi 'Abrir Kodi' \
        play 'Abrir uma URL manual' \
        quit 'Sair' 2>/dev/null || true)
    elif have_gui && command -v wofi >/dev/null 2>&1; then
      choice=$(printf 'update\nvalidate\nbrowse\ncontrol\nstats\nkodi\nplay\nquit\n' | wofi --dmenu --prompt 'IPTV Manager' --normal-window 2>/dev/null || true)
    elif have_gui && command -v rofi >/dev/null 2>&1; then
      choice=$(printf 'update\nvalidate\nbrowse\ncontrol\nstats\nkodi\nplay\nquit\n' | rofi -dmenu \
        -theme-str 'window { background-color: #1e1e2e; } mainbox { background-color: #1e1e2e; } listview { background-color: #1e1e2e; }' \
        -p 'IPTV Manager' 2>/dev/null || true)
    else
      echo "Sem interface grafica disponivel." >&2
      exit 1
    fi

    case "$choice" in
      update)
        "$MANAGER" update
        notify_action 'IPTV Manager' 'Lista atualizada com sucesso.'
        ;;
      validate)
        "$MANAGER" validate
        notify_action 'IPTV Manager' 'Validação concluída.'
        ;;
      browse)
        if command -v fzf >/dev/null 2>&1; then
          if command -v kitty >/dev/null 2>&1; then
            kitty -e "$MANAGER" browse >/dev/null 2>&1 &
          else
            "$MANAGER" browse
          fi
        else
          notify_action 'IPTV Manager' 'fzf não está instalado.'
        fi
        ;;
      control)
        nohup "$MANAGER" serve >/tmp/iptv-control-room.log 2>&1 &
        notify_action 'IPTV Manager' 'Control room iniciada em segundo plano.'
        ;;
      stats)
        "$MANAGER" stats
        notify_action 'IPTV Manager' 'Estatísticas exibidas.'
        ;;
      kodi)
        if command -v kodi >/dev/null 2>&1; then
          nohup kodi >/dev/null 2>&1 &
          notify_action 'IPTV Manager' 'Kodi aberto.'
        else
          notify_action 'IPTV Manager' 'Kodi não encontrado.'
        fi
        ;;
      play)
        local url player name
        url=$(pick_text 'Abrir stream' 'Cole a URL da stream M3U8/HTTP' '')
        [[ -z "$url" ]] && continue
        player=$(pick_player)
        name=$(pick_text 'Nome do canal' 'Nome do canal' 'Canal')
        launch_player "$url" "$player" "$name"
        ;;
      quit|"")
        exit 0
        ;;
      *)
        continue
        ;;
    esac
  done
}

show_menu_gui
