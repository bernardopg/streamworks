#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

filter_m3u() {
    local INPUT="$1"
    local OUTPUT="$2"
    local TIMEOUT="${3:-8}"
    
    echo "#EXTM3U" > "$OUTPUT"
    
    local extinf=""
    local url=""
    local count_ok=0
    local count_fail=0
    
    while IFS= read -r line || [[ -n "$line" ]]; do
        # Ignora linhas vazias e comentarios que nao sao EXTINF
        [[ -z "$line" ]] && continue
        
        if [[ "$line" == \#EXTINF* ]]; then
            extinf="$line"
        elif [[ "$line" == \#EXTVLCOPT* ]]; then
            # Preserva opcoes do VLC
            extinf="${extinf:+$extinf\n}$line"
        elif [[ "$line" == http* ]]; then
            url="$line"
            
            # Testa a stream com ffmpeg (mais confiavel que curl para m3u8)
            if ffmpeg -headers "User-Agent: Mozilla/5.0" -i "$url" -t 1 -f null - 2>/dev/null; then
                echo -e "$extinf" >> "$OUTPUT"
                echo "$url" >> "$OUTPUT"
                echo "OK    $url"
                ((count_ok++))
            else
                echo "FAIL  $url"
                ((count_fail++))
            fi
            extinf=""
            url=""
        fi
    done < "$INPUT"
    
    echo ""
    echo "=== Resultado ==="
    echo "OK:    $count_ok"
    echo "FAIL:  $count_fail"
    echo "Salvo: $OUTPUT"
}

# Uso
if [[ $# -lt 2 ]]; then
    echo "Uso: $0 <entrada.m3u> <saida.m3u> [timeout_segundos]"
    echo "Exemplo: $0 br.m3u br_funcionando.m3u"
    exit 1
fi

filter_m3u "$1" "$2" "${3:-8}"
