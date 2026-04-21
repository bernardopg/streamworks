#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PYTHON:-python3}"
PIPELINE="$BASE_DIR/src/iptv_pipeline.py"

usage() {
  cat <<'EOF'
IPTV Manager

Uso:
  iptv-manager.sh update [--workers N] [--timeout N] [--progress-every N]
  iptv-manager.sh discover [--max-links N]
  iptv-manager.sh fetch [--workers N] [--timeout N] [--progress-every N] [--limit N]
  iptv-manager.sh merge [--input-dir DIR]
  iptv-manager.sh normalize [--input FILE]
  iptv-manager.sh validate [--input FILE] [--timeout N] [--workers N] [--limit N]
  iptv-manager.sh profiles
  iptv-manager.sh daily
  iptv-manager.sh stats
  iptv-manager.sh dashboard
  iptv-manager.sh serve
  iptv-manager.sh browse
  iptv-manager.sh search <termo>
  iptv-manager.sh play <url> [mpv|vlc|ffplay] [nome]
  iptv-manager.sh kodi
  iptv-manager.sh help
EOF
}

run_py() {
  exec "$PY" "$PIPELINE" "$@"
}

run_py_step() {
  "$PY" "$PIPELINE" "$@"
}

json_field() {
  local key="$1"
  "$PY" -c 'import json, sys; data = json.load(sys.stdin); value = data.get(sys.argv[1], ""); print(value if not isinstance(value, bool) else ("true" if value else "false"))' "$key"
}

run_update() {
  local fetch_json fetch_ok merge_json merge_entries normalize_json normalized_entries profiles_json

  fetch_json=$(run_py_step fetch "$@")
  printf '%s\n' "$fetch_json"
  fetch_ok=$(printf '%s\n' "$fetch_json" | json_field ok)
  if [[ "${fetch_ok:-0}" -le 0 ]]; then
    echo "Nenhuma fonte foi baixada com sucesso." >&2
    return 1
  fi

  merge_json=$(run_py_step merge)
  printf '%s\n' "$merge_json"
  merge_entries=$(printf '%s\n' "$merge_json" | json_field entries)
  if [[ "${merge_entries:-0}" -le 0 ]]; then
    echo "Nenhuma entrada foi adicionada à playlist mestre." >&2
    return 1
  fi

  normalize_json=$(run_py_step normalize)
  printf '%s\n' "$normalize_json"
  normalized_entries=$(printf '%s\n' "$normalize_json" | json_field entries_out)
  if [[ "${normalized_entries:-0}" -le 0 ]]; then
    echo "A playlist normalizada ficou vazia." >&2
    return 1
  fi

  profiles_json=$(run_py_step profiles)
  printf '%s\n' "$profiles_json"
}

browse_menu() {
  if ! command -v fzf >/dev/null 2>&1; then
    echo "fzf não encontrado. Instale para usar o modo browse." >&2
    exit 1
  fi

  local choice
  choice=$(printf 'daily\nfetch\ndiscover\nmerge\nnormalize\nvalidate\nprofiles\nstats\ndashboard\nserve\nkodi\nplay\nsearch\nhelp\n' | \
    fzf --prompt='IPTV > ' --height=80% --layout=reverse --border --header='Enter=run') || true
  [[ -z "${choice:-}" ]] && exit 0

  case "$choice" in
    daily|fetch|discover|merge|normalize|validate|profiles|stats|dashboard)
      run_py "$choice"
      ;;
    serve)
      exec "$BASE_DIR/scripts/control_room.sh"
      ;;
    kodi)
      exec "$BASE_DIR/kodi-setup.sh"
      ;;
    play)
      read -r -p 'URL: ' url
      read -r -p 'Player [mpv]: ' player
      read -r -p 'Nome [Canal]: ' name
      exec "$BASE_DIR/autoplay.sh" "$url" "${player:-mpv}" "${name:-Canal}"
      ;;
    search)
      read -r -p 'Busca: ' q
      run_py search --query "$q"
      ;;
    help)
      usage
      ;;
  esac
}

case "${1:-help}" in
  update)
    shift
    run_update "$@"
    ;;
  discover)
    shift
    run_py discover "$@"
    ;;
  fetch)
    shift
    run_py fetch "$@"
    ;;
  merge)
    shift
    run_py merge "$@"
    ;;
  normalize)
    shift
    run_py normalize "$@"
    ;;
  validate)
    shift
    run_py validate "$@"
    ;;
  profiles)
    shift
    run_py profiles "$@"
    ;;
  daily)
    shift
    run_py daily "$@"
    ;;
  stats)
    shift
    run_py stats "$@"
    ;;
  dashboard)
    shift
    run_py dashboard "$@"
    ;;
  serve)
    shift
    exec "$BASE_DIR/scripts/control_room.sh" "$@"
    ;;
  browse)
    shift
    browse_menu "$@"
    ;;
  search)
    shift
    if [[ $# -lt 1 ]]; then
      echo "Uso: $0 search <termo>" >&2
      exit 1
    fi
    run_py search --query "$1"
    ;;
  play)
    shift
    url="${1:-}"
    player="${2:-mpv}"
    name="${3:-Canal}"
    if [[ -z "$url" ]]; then
      echo "Uso: $0 play <url> [mpv|vlc|ffplay] [nome]" >&2
      exit 1
    fi
    exec "$BASE_DIR/autoplay.sh" "$url" "$player" "$name"
    ;;
  kodi)
    exec "$BASE_DIR/kodi-setup.sh"
    ;;
  help|--help|-h)
    usage
    ;;
  *)
    usage
    exit 1
    ;;
esac
