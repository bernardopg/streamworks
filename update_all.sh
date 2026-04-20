#!/usr/bin/env bash
set -euo pipefail
BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COUNTRIES=("br" "us" "lt" "fr" "de")
for cc in "${COUNTRIES[@]}"; do
    DIR="$BASE_DIR/$cc"
    mkdir -p "$DIR"
    URL="https://raw.githubusercontent.com/iptv-org/iptv/master/streams/${cc}.m3u"
    echo "Downloading $cc list..."
    curl -sL "$URL" -o "$DIR/${cc}.m3u" || echo "Failed to download $cc"
done