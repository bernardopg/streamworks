#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 2 ]]; then
    echo "Usage: $0 <input.m3u> <output.m3u>"
    exit 1
fi
INPUT="$1"
OUTPUT="$2"
# Write header
echo "#EXTM3U" > "$OUTPUT"
# Process each non-comment line
grep -v '^#' "$INPUT" | while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    # Use GET with range 0-0, custom UA, timeout 15s, follow redirects
    http_code=$(curl -s -o /dev/null -w "%{http_code}" --range 0-0 --max-time 15 -A "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36" -L "$line" || echo "000")
    # Consider success if HTTP code is 2xx or 3xx (redirect)
    if [[ "$http_code" =~ ^2[0-9]{2}$ ]] || [[ "$http_code" =~ ^3[0-9]{2}$ ]]; then
        echo "#EXTINF:-1,$line" >> "$OUTPUT"
        echo "$line" >> "$OUTPUT"
        echo "✅ $line (HTTP $http_code)"
    else
        echo "❌ $line (HTTP $http_code)"
    fi
done
echo "Filtered list saved to $OUTPUT"