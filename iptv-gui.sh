#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MANAGER="$BASE_DIR/iptv-manager.sh"
LISTA="$BASE_DIR/lista_completa_atualizada.m3u"

choose_player() {
  local selected
  if command -v rofi >/dev/null 2>&1 && [[ -n "${DISPLAY:-}" ]]; then
    selected=$(printf 'mpv\nvlc\nffplay' | rofi -dmenu -p 'Player')
  elif command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}" ]]; then
    selected=$(zenity --list --radiolist --title='Escolher player' --column='Escolher' --column='Player' TRUE mpv FALSE vlc FALSE ffplay 2>/dev/null || true)
  else
    echo "mpv"
    return
  fi
  [[ -z "$selected" ]] && selected="mpv"
  echo "$selected"
}

show_banner() {
  if command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}" ]]; then
    zenity --info --title='IPTV Manager' --text='Escolha uma acao para abrir streams legais e listas atualizadas.' 2>/dev/null || true
  fi
}

show_menu() {
  local choice
  if command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}" ]]; then
    choice=$(zenity --list \
      --title='IPTV Manager' \
      --width=900 --height=600 \
      --column='Ação' --column='Descrição' \
      update 'Baixar listas atualizadas' \
      validate 'Validar streams da lista' \
      browse 'Abrir menu interativo fzf' \
      stats 'Ver estatísticas da lista' \
      kodi 'Abrir Kodi' \
      player 'Escolher player e tocar uma URL' \
      quit 'Sair' 2>/dev/null || true)
  else
    choice=$(printf 'update\nvalidate\nbrowse\nstats\nkodi\nplayer\nquit\n' | rofi -dmenu -p 'IPTV Manager')
  fi

  case "$choice" in
    update)
      "$MANAGER" update
      ;;
    validate)
      "$MANAGER" validate
      ;;
    browse)
      if command -v fzf >/dev/null 2>&1; then
        exec "$MANAGER" fzf
      else
        echo "fzf nao instalado"
        exit 1
      fi
      ;;
    stats)
      "$MANAGER" stats
      ;;
    kodi)
      exec kodi
      ;;
    player)
      local url player name
      if command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}" ]]; then
        url=$(zenity --entry --title='Abrir stream' --text='Cole a URL M3U8/HTTP:' 2>/dev/null || true)
        [[ -z "$url" ]] && exit 0
        player=$(choose_player)
        name=$(zenity --entry --title='Nome do canal' --text='Nome do canal:' --entry-text='Canal' 2>/dev/null || echo Canal)
      else
        read -r -p 'URL: ' url
        read -r -p 'Player (mpv/vlc/ffplay) [mpv]: ' player
        player=${player:-mpv}
        read -r -p 'Nome [Canal]: ' name
        name=${name:-Canal}
      fi
      exec "$BASE_DIR/autoplay.sh" "$url" "$player" "$name"
      ;;
    quit|"")
      exit 0
      ;;
    *)
      exit 0
      ;;
  esac
}

show_menu
