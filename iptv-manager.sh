#!/usr/bin/env bash
# =============================================================================
# IPTV MANAGER - Gerenciador de Canais para Linux
# Autor: Bernardo + Kleber
# Para: Canais abertos brasileiros e internacionais legais
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
M3U_DIR="$SCRIPT_DIR"
LISTA_PRINCIPAL="$M3U_DIR/lista_completa_atualizada.m3u"
LISTA_FILTRADA="$M3U_DIR/lista_funcional.m3u"
CONFIG_FILE="$HOME/.config/iptv-manager/config"
WATCH_HISTORY="$HOME/.config/iptv-manager/history"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

die() { echo -e "${RED}ERRO:${NC} $1" >&2; exit 1; }
info() { echo -e "${BLUE}INFO:${NC} $1"; }
ok() { echo -e "${GREEN}OK:${NC} $1"; }
warn() { echo -e "${YELLOW}AVISO:${NC} $1"; }

require_cmd() {
    command -v "$1" >/dev/null 2>&1 || die "$1 nao encontrado. Instale com: $2"
}

init_dirs() {
    mkdir -p "$HOME/.config/iptv-manager"
    mkdir -p "$M3U_DIR"
    touch "$WATCH_HISTORY"
}

cmd_update() {
    info "Baixando listas do iptv-org..."
    
    local sources=(
        "br|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u|BRASIL - Canais Abertos"
        "br_pluto|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br_pluto.m3u|BRASIL - Pluto TV (Gratis)"
        "br_samsung|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br_samsung.m3u|BRASIL - Samsung TV Plus (Gratis)"
        "us_pluto|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/us_pluto.m3u|USA - Pluto TV"
        "pt|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/pt.m3u|PORTUGAL - Canais Abertos"
        "es|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/es.m3u|ESPANHA - Canais Abertos"
        "co|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/co.m3u|COLOMBIA - Canais Abertos"
        "ar|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/ar.m3u|ARGENTINA - Canais Abertos"
    )
    
    echo "#EXTM3U" > "$LISTA_PRINCIPAL"
    echo "# Lista IPTV Funcional - Gerada: $(date -Iseconds)" >> "$LISTA_PRINCIPAL"
    echo "# Fonte: iptv-org/iptv (canais abertos legais)" >> "$LISTA_PRINCIPAL"
    echo "" >> "$LISTA_PRINCIPAL"
    
    for src in "${sources[@]}"; do
        IFS='|' read -r code url section <<< "$src"
        local temp=$(mktemp)
        
        echo -ne "  Baixando ${CYAN}${section}${NC} ... "
        if curl -sL --max-time 30 "$url" > "$temp" 2>/dev/null; then
            local lines=$(wc -l < "$temp")
            echo -e "${GREEN}OK${NC} (${lines} linhas)"
            
            echo "# === $section ===" >> "$LISTA_PRINCIPAL"
            
            local extinf=""
            local vlcopt=""
            while IFS= read -r line || [[ -n "$line" ]]; do
                [[ "$line" == \#EXTM3U ]] && continue
                [[ -z "$line" ]] && continue
                if [[ "$line" == \#EXTINF* ]]; then
                    extinf="$line"
                    vlcopt=""
                elif [[ "$line" == \#EXTVLCOPT* ]]; then
                    vlcopt="${vlcopt:+$vlcopt\n}$line"
                elif [[ "$line" == http* ]] || [[ "$line" == rtsp* ]]; then
                    if [[ "$line" == *"token=***"* ]] || [[ "$line" == *"example.com"* ]]; then
                        extinf=""; vlcopt=""; continue
                    fi
                    if [[ -n "$extinf" ]]; then
                        echo -e "$extinf" >> "$LISTA_PRINCIPAL"
                        [[ -n "$vlcopt" ]] && echo -e "$vlcopt" >> "$LISTA_PRINCIPAL"
                        echo "$line" >> "$LISTA_PRINCIPAL"
                    fi
                    extinf=""; vlcopt=""
                fi
            done < "$temp"
            echo "" >> "$LISTA_PRINCIPAL"
        else
            echo -e "${RED}FALHA${NC}"
        fi
        rm -f "$temp"
    done
    
    total=$(grep -c "^#EXTINF" "$LISTA_PRINCIPAL" 2>/dev/null || echo 0)
    ok "Lista atualizada: $LISTA_PRINCIPAL ($total canais)"
}

cmd_validate() {
    [[ -f "$LISTA_PRINCIPAL" ]] || die "Lista nao encontrada. Rode: $0 update"
    
    info "Validando streams (isso pode demorar alguns minutos)..."
    
    echo "#EXTM3U" > "$LISTA_FILTRADA"
    echo "# Lista validada em: $(date -Iseconds)" >> "$LISTA_FILTRADA"
    echo "" >> "$LISTA_FILTRADA"
    
    local extinf=""
    local vlcopt=""
    local ok_count=0
    local fail_count=0
    
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ "$line" == \#EXTM3U ]] && continue
        [[ -z "$line" ]] && continue
        
        if [[ "$line" == \#EXTINF* ]]; then
            extinf="$line"
            vlcopt=""
        elif [[ "$line" == \#EXTVLCOPT* ]]; then
            vlcopt="${vlcopt:+$vlcopt\n}$line"
        elif [[ "$line" == "# ==="* ]]; then
            echo "$line" >> "$LISTA_FILTRADA"
        elif [[ "$line" == http* ]] || [[ "$line" == rtsp* ]]; then
            local url="$line"
            local name=$(echo "$extinf" | sed 's/.*,//')
            printf "  [%3d OK / %3d FAIL] Testando: %-45s ... " "$ok_count" "$fail_count" "${name:0:45}"
            
            if timeout 12 ffmpeg -headers "User-Agent: Mozilla/5.0 (X11; Linux x86_64)" -i "$url" -t 1 -f null - 2>/dev/null; then
                echo -e "${GREEN}OK${NC}"
                echo -e "$extinf" >> "$LISTA_FILTRADA"
                [[ -n "$vlcopt" ]] && echo -e "$vlcopt" >> "$LISTA_FILTRADA"
                echo "$url" >> "$LISTA_FILTRADA"
                ((ok_count++))
            else
                echo -e "${RED}FAIL${NC}"
                ((fail_count++))
            fi
            extinf=""; vlcopt=""
        fi
    done < "$LISTA_PRINCIPAL"
    
    echo "" >> "$LISTA_FILTRADA"
    ok "Validacao completa! OK: $ok_count | FAIL: $fail_count"
    ok "Lista salva: $LISTA_FILTRADA"
}

parse_channels() {
    local file="${1:-$LISTA_PRINCIPAL}"
    [[ -f "$file" ]] || { echo ""; return; }
    
    local extinf=""
    local url=""
    local section=""
    
    while IFS= read -r line || [[ -n "$line" ]]; do
        if [[ "$line" == "# ==="* ]]; then
            section="$(echo "$line" | sed 's/^# === //; s/ ===$//')"
        elif [[ "$line" == \#EXTINF* ]]; then
            extinf="$line"
        elif [[ "$line" == http* ]] || [[ "$line" == rtsp* ]]; then
            url="$line"
            local name=$(echo "$extinf" | sed 's/.*,//; s/\r$//')
            [[ -z "$name" ]] && name="Canal Sem Nome"
            printf "%s\t%s\t%s\n" "$section" "$name" "$url"
        fi
    done < "$file"
}

cmd_fzf() {
    require_cmd fzf "pacman -S fzf"
    [[ -f "$LISTA_PRINCIPAL" ]] || cmd_update
    
    local choice
    while true; do
        choice=$(parse_channels "$LISTA_PRINCIPAL" | \
            fzf --with-nth=1,2 --delimiter='\t' \
                --header="ENTER=mpv | CTRL-V=VLC | CTRL-R=Atualizar | CTRL-L=Validar | ESC=Sair" \
                --height=90% --layout=reverse --border \
                --bind "ctrl-r:execute($0 update)+reload($0 parse)" \
                --bind "ctrl-l:execute($0 validate)+reload($0 parse)" \
                --bind "ctrl-v:execute-silent(echo {3} > /tmp/iptv_url)+abort" \
                --preview="echo 'PAIS: {1}'; echo 'CANAL: {2}'; echo ''; echo 'URL: {3}'" \
                --preview-window=up:4:wrap \
                --color='header:italic:underline' \
                --prompt="IPTV > ")
        
        local exit_code=$?
        
        if [[ $exit_code -eq 1 ]] && [[ -f /tmp/iptv_url ]]; then
            local url=$(cat /tmp/iptv_url)
            rm -f /tmp/iptv_url
            cmd_play "$url" vlc "Canal"
            break
        elif [[ -z "$choice" ]]; then
            break
        fi
        
        local url=$(echo "$choice" | cut -f3)
        local name=$(echo "$choice" | cut -f2)
        cmd_play "$url" mpv "$name"
    done
}

cmd_parse() {
    parse_channels "$LISTA_PRINCIPAL"
}

cmd_play() {
    local url="$1"
    local player="${2:-mpv}"
    local name="${3:-}"
    
    [[ -z "$name" ]] && name="Canal"
    echo "$(date -Iseconds) | $name | $url" >> "$WATCH_HISTORY"
    
    case "$player" in
        mpv)
            echo -e "${CYAN}Tocando com mpv:${NC} $name"
            mpv --fs --force-media-title="$name" "$url" 2>/dev/null || \
            mpv "$url"
            ;;
        vlc)
            echo -e "${CYAN}Tocando com VLC:${NC} $name"
            vlc --meta-title="$name" "$url"
            ;;
        ffplay)
            echo -e "${CYAN}Tocando com ffplay:${NC} $name"
            ffplay -fs -window_title "$name" "$url"
            ;;
        kodi)
            echo -e "${CYAN}Tocando com Kodi:${NC} $name"
            kodi "$url"
            ;;
        *)
            die "Player desconhecido: $player (use: mpv, vlc, ffplay, kodi)"
            ;;
    esac
}

cmd_search() {
    local query="$1"
    [[ -f "$LISTA_PRINCIPAL" ]] || cmd_update
    
    local result=$(parse_channels "$LISTA_PRINCIPAL" | grep -i "$query" | head -n 1)
    
    if [[ -z "$result" ]]; then
        die "Nenhum canal encontrado para: $query"
    fi
    
    local url=$(echo "$result" | cut -f3)
    local name=$(echo "$result" | cut -f2)
    cmd_play "$url" mpv "$name"
}

cmd_install_deps() {
    info "Instalando dependencias..."
    sudo pacman -S --needed --noconfirm mpv vlc ffmpeg fzf curl wget 2>/dev/null || true
    ok "Dependencias instaladas."
    
    cat > "$HOME/.local/share/applications/iptv-manager.desktop" << 'EOF'
[Desktop Entry]
Name=IPTV Manager
Comment=Gerenciador de Canais IPTV
Exec=foot -e /home/bitter/iptv/iptv-manager.sh fzf
Icon=video-player
Terminal=false
Type=Application
Categories=AudioVideo;Video;TV;
Keywords=iptv;tv;streams;
EOF
    ok "Atalho de desktop criado."
    
    mkdir -p "$HOME/.config/mpv"
    [[ -f "$HOME/.config/mpv/mpv.conf" ]] || touch "$HOME/.config/mpv/mpv.conf"
    if ! grep -q "\[iptv\]" "$HOME/.config/mpv/mpv.conf" 2>/dev/null; then
        cat >> "$HOME/.config/mpv/mpv.conf" << 'EOF'

[iptv]
cache=yes
cache-secs=30
demuxer-max-bytes=50M
hr-seek-framedrop=no
video-sync=audio
slang=por,eng,spa
alang=por,eng,spa
EOF
        ok "Perfil mpv IPTV adicionado."
    fi
}

cmd_autoupdate() {
    local action="${1:-enable}"
    
    if [[ "$action" == "enable" ]]; then
        (crontab -l 2>/dev/null | grep -v "iptv-manager" || true; echo "0 6 * * * /home/bitter/iptv/iptv-manager.sh update > /tmp/iptv-update.log 2>&1") | crontab -
        ok "Auto-update ativado! Roda todo dia as 6h."
    elif [[ "$action" == "disable" ]]; then
        crontab -l 2>/dev/null | grep -v "iptv-manager" | crontab -
        ok "Auto-update desativado."
    elif [[ "$action" == "status" ]]; then
        if crontab -l 2>/dev/null | grep -q "iptv-manager"; then
            ok "Auto-update: ATIVO"
            crontab -l | grep iptv-manager
        else
            warn "Auto-update: DESATIVADO"
        fi
    fi
}

cmd_stats() {
    [[ -f "$LISTA_PRINCIPAL" ]] || { warn "Lista nao encontrada. Rode: $0 update"; return; }
    
    echo -e "\n${BOLD}=== ESTATISTICAS ===${NC}"
    local total=$(grep -c "^#EXTINF" "$LISTA_PRINCIPAL" 2>/dev/null || echo 0)
    local validos=0
    [[ -f "$LISTA_FILTRADA" ]] && validos=$(grep -c "^#EXTINF" "$LISTA_FILTRADA" 2>/dev/null || echo 0)
    
    echo -e "Lista principal: ${CYAN}$LISTA_PRINCIPAL${NC}"
    echo -e "Canais totais:   ${GREEN}$total${NC}"
    [[ $validos -gt 0 ]] && echo -e "Canais validos:  ${GREEN}$validos${NC}"
    
    echo -e "\n${BOLD}Por pais/categoria:${NC}"
    grep "^# ===" "$LISTA_PRINCIPAL" | sed 's/# === //;s/ ===//' | sed 's/^/  - /'
    
    if [[ -f "$WATCH_HISTORY" ]] && [[ -s "$WATCH_HISTORY" ]]; then
        echo -e "\n${BOLD}Ultimos 5 assistidos:${NC}"
        tail -n 5 "$WATCH_HISTORY" | sed 's/^/  /'
    fi
    echo ""
}

cmd_help() {
    cat << EOF
${BOLD}IPTV MANAGER${NC} - Gerenciador de Canais IPTV

${BOLD}USO:${NC}
  $(basename "$0") [comando] [opcoes]

${BOLD}COMANDOS:${NC}
  ${GREEN}fzf${NC}              Interface interativa com fzf (padrao)
  ${GREEN}update${NC}           Baixa/atualiza todas as listas do iptv-org
  ${GREEN}validate${NC}         Testa cada stream e remove os que nao funcionam
  ${GREEN}play <url>${NC}       Toca uma URL diretamente com mpv
  ${GREEN}play-vlc <url>${NC}   Toca uma URL diretamente com VLC
  ${GREEN}search <termo>${NC}   Busca canal por nome e toca
  ${GREEN}stats${NC}            Mostra estatisticas da lista
  ${GREEN}install${NC}          Instala dependencias e configura ambiente
  ${GREEN}autoupdate${NC}       Ativa/desativa atualizacao automatica (cron)
  ${GREEN}help${NC}             Mostra esta ajuda

${BOLD}EXEMPLOS:${NC}
  $(basename "$0") fzf          # Interface interativa
  $(basename "$0") update       # Atualizar lista
  $(basename "$0") search globo # Procurar canal
  $(basename "$0") play "URL"   # Tocar URL

${BOLD}ARQUIVOS:${NC}
  Lista:   $LISTA_PRINCIPAL
  Valida:  $LISTA_FILTRADA
  History: $WATCH_HISTORY
EOF
}

main() {
    init_dirs
    
    local cmd="${1:-fzf}"
    shift 2>/dev/null || true
    
    case "$cmd" in
        update|u)        cmd_update ;;
        validate|v)      cmd_validate ;;
        fzf|menu|"")     cmd_fzf ;;
        play|p)          cmd_play "${1:-}" mpv "${2:-}" ;;
        play-vlc|pv)     cmd_play "${1:-}" vlc "${2:-}" ;;
        search|s)        cmd_search "${1:-}" ;;
        stats|st)        cmd_stats ;;
        install|i)       cmd_install_deps ;;
        autoupdate|a)    cmd_autoupdate "${1:-enable}" ;;
        parse)           cmd_parse ;;
        help|-h|--help)  cmd_help ;;
        *)               echo -e "${RED}Comando desconhecido:${NC} $cmd"; cmd_help; exit 1 ;;
    esac
}

main "$@"
