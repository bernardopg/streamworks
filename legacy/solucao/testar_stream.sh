#!/usr/bin/env bash
# Testa rapidamente se uma stream funciona
URL="$1"
if [[ -z "$URL" ]]; then
    echo "Uso: $0 <URL>"
    exit 1
fi
echo "Testando: $URL"
ffmpeg -headers "User-Agent: Mozilla/5.0" -i "$URL" -t 3 -f null - 2>&1 | tail -n 5
