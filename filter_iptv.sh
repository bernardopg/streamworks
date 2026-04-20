#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INPUT="$DIR/br.m3u"
OUTPUT="$DIR/br_filtrado.m3u"
# Header
echo "#EXTM3U" > "$OUTPUT"
# Process each non-comment line
grep -v '^#' "$INPUT" | while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    if curl -s -I --max-time 5 "$line" | grep -qi "^HTTP/"; then
        echo "#EXTINF:-1,$line" >> "$OUTPUT"
        echo "$line" >> "$OUTPUT"
        echo "✅ $line"
    else
        echo "❌ $line"
    fi
done
echo "Lista filtrada salva em $OUTPUT"