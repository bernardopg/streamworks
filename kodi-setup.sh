#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LISTA="$BASE_DIR/lista_completa_atualizada.m3u"
KODI_USERDATA="$HOME/.kodi/userdata"
ADDON_DATA="$KODI_USERDATA/addon_data/pvr.iptvsimple"

mkdir -p "$ADDON_DATA"

if [[ ! -f "$LISTA" ]]; then
  echo "Lista nao encontrada: $LISTA"
  echo "Rode primeiro: $BASE_DIR/iptv-manager.sh update"
  exit 1
fi

# Config simples para usar lista local no Kodi (caso addon esteja instalado)
cat > "$ADDON_DATA/settings.xml" <<EOF
<settings>
  <setting id="m3uPathType" value="1" />
  <setting id="m3uPath" value="$LISTA" />
  <setting id="logoPathType" value="0" />
  <setting id="logoPath" value="" />
  <setting id="epgPathType" value="0" />
  <setting id="epgPath" value="" />
  <setting id="startGroupChannelNumberFromOne" value="true" />
  <setting id="useProviderChannelNumbers" value="false" />
  <setting id="channelNumbersFrom" value="" />
  <setting id="sepinateGroups" value="true" />
</settings>
EOF

cat > "$KODI_USERDATA/sources.xml" <<EOF
<sources>
  <programs>
    <default pathversion="1"></default>
  </programs>
  <video>
    <default pathversion="1"></default>
    <source>
      <name>IPTV</name>
      <path pathversion="1">$BASE_DIR/</path>
    </source>
  </video>
</sources>
EOF

echo "Kodi configurado."
echo "Se o addon PVR IPTV Simple estiver instalado, ele vai ler: $LISTA"
echo "Se nao estiver instalado, ainda assim a lista pode ser aberta como arquivo/playlist pelo Kodi ou via player padrão."
