#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="$DIR/lista_completa_atualizada.m3u"

echo "#EXTM3U" > "$OUTPUT"
echo "# Lista IPTV Funcional - Brasil + Internacional" >> "$OUTPUT"
echo "# Gerado em: $(date -Iseconds)" >> "$OUTPUT"
echo "# Fonte: iptv-org/iptv (canais abertos legais)" >> "$OUTPUT"
echo "" >> "$OUTPUT"

download_and_clean() {
    local url="$1"
    local section="$2"
    local temp=$(mktemp)
    
    echo "# === $section ===" >> "$OUTPUT"
    
    curl -sL "$url" > "$temp" || { echo "# ERRO ao baixar $url" >> "$OUTPUT"; rm -f "$temp"; return; }
    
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
            if [[ "$line" == *"token=***"* ]] || [[ "$line" == *"example.com"* ]] || [[ "$line" == *"localhost"* ]]; then
                extinf=""
                vlcopt=""
                continue
            fi
            if [[ -n "$extinf" ]]; then
                echo -e "$extinf" >> "$OUTPUT"
                [[ -n "$vlcopt" ]] && echo -e "$vlcopt" >> "$OUTPUT"
                echo "$line" >> "$OUTPUT"
            fi
            extinf=""
            vlcopt=""
        fi
    done < "$temp"
    
    echo "" >> "$OUTPUT"
    rm -f "$temp"
}

# BRASIL
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u" "BRASIL - Canais Abertos"
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br_pluto.m3u" "BRASIL - Pluto TV (Gratis)"
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br_samsung.m3u" "BRASIL - Samsung TV Plus (Gratis)"

# ESPORTES INTERNACIONAIS (USA Pluto)
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/us_pluto.m3u" "ESPORTES - Pluto TV USA"

# ESPORTES INTERNACIONAIS (USA FAST)
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/us.m3u" "USA - Canais Abertos"

# PORTUGAL (para conteudo em portugues)
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/pt.m3u" "PORTUGAL - Canais Abertos"

echo "Lista criada: $OUTPUT"
wc -l "$OUTPUT"
