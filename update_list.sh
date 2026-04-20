#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIST="$DIR/br.m3u"
URL="https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u"
echo "Atualizando lista de canais BR..."
curl -sL "$URL" -o "$LIST"
echo "Lista atualizada em $LIST"