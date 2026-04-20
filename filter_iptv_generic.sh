#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 2 ]]; then
    echo "Usage: $0 <input.m3u> <output.m3u>"
    exit 1
fi
INPUT="$1"
OUTPUT="$2"
echo "#EXTM3U" > "$OUTPUT"
grep -v '^#' "$INPUT" | while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    if curl -s -I --max-time 10 "$line" | grep -qi "^HTTP/"; then
        echo "#EXTINF:-1,$line" >> "$OUTPUT"
        echo "$line" >> "$OUTPUT"
        echo "✅ $line"
    else
        echo "❌ $line"
    fi
done
echo "Filtered list saved to $OUTPUT"