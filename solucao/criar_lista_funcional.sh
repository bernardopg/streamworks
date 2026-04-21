#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="$DIR/lista_completa_atualizada.m3u"

echo "#EXTM3U" > "$OUTPUT"

download_and_clean() {
    local url="$1"
    local section="$2"
    local temp=$(mktemp)
    
    echo "" >> "$OUTPUT"
    echo "# === $section ===" >> "$OUTPUT"
    
    curl -sL "$url" > "$temp"
    
    # Remove linhas de header extras e URLs com token=*** ou vazias
    # Preserva formato M3U correto: #EXTINF seguido de URL
    local extinf=""
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ "$line" == \#EXTM3U ]] && continue
        [[ -z "$line" ]] && continue
        
        if [[ "$line" == \#EXTINF* ]]; then
            extinf="$line"
        elif [[ "$line" == \#EXTVLCOPT* ]]; then
            extinf="${extinf:+$extinf\n}$line"
        elif [[ "$line" == http* ]]; then
            # Pula URLs fake ou vazias
            if [[ "$line" == *"token=***"* ]] || [[ "$line" == *"example.com"* ]]; then
                extinf=""
                continue
            fi
            if [[ -n "$extinf" ]]; then
                echo -e "$extinf" >> "$OUTPUT"
                echo "$line" >> "$OUTPUT"
            fi
            extinf=""
        fi
    done < "$temp"
    
    rm -f "$temp"
}

# Brasil - canais abertos
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u" "BRASIL - Canais Abertos"

# Pluto TV Brasil (gratis)
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br_pluto.m3u" "BRASIL - Pluto TV (Gratis)"

# Samsung TV Plus Brasil
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br_samsung.m3u" "BRASIL - Samsung TV Plus (Gratis)"

# Esportes Internacionais (streams abertas legais)
download_and_clean "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/us.m3u" "USA - Canais Abertos"

echo "Lista criada: $OUTPUT"
wc -l "$OUTPUT"
