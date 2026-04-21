#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="$DIR/lista_completa.m3u"

echo "#EXTM3U" > "$OUTPUT"

for f in "$DIR"/*/*.m3u; do
    [[ -f "$f" ]] || continue
    echo "# === $(basename "$f") ===" >> "$OUTPUT"
    # Pula o header EXTINF do arquivo fonte e adiciona o resto
    tail -n +2 "$f" >> "$OUTPUT"
done

echo "Lista concatenada: $OUTPUT ($(wc -l < "$OUTPUT") linhas)"
