#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Instalando dependencias para IPTV ==="

# Players
sudo -S -p '' pacman -S --noconfirm mpv vlc kodi ffmpeg yt-dlp 2>/dev/null || true

# Utilitarios
sudo -S -p '' pacman -S --noconfirm curl wget fzf 2>/dev/null || true

echo "=== Criando lista funcional ==="
cd "$DIR"
bash criar_lista_funcional_v2.sh

echo ""
echo "=== Tudo pronto! ==="
echo "Para assistir, execute:"
echo "  mpv ~/iptv/solucao/lista_completa_atualizada.m3u"
echo "  vlc ~/iptv/solucao/lista_completa_atualizada.m3u"
echo "  ffplay -i <URL>"
echo ""
echo "Para filtrar apenas streams funcionais:"
echo "  ./filter_iptv_fixed.sh lista_completa_atualizada.m3u lista_funcional.m3u"
