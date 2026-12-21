#!/usr/bin/env bash
# O AGP grava o manifesto no fim do ZIP. Reempacote antes de assinar para
# que JarInputStream e JarFile leiam o mesmo manifesto e as mesmas entradas.
set -euo pipefail
source_bundle=${1:?informe o AAB do Gradle}
destination=${2:?informe o AAB de saída}
keystore=${3:?informe o keystore}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/content"
unzip -q "$source_bundle" -d "$work/content"
rm -f "$work/content/META-INF/"{MANIFEST.MF,*.SF,*.RSA,*.DSA,*.EC}
jar --create --file "$work/unsigned.aab" --no-manifest -C "$work/content" .
# O formato AAB proíbe entradas de diretório, mesmo as vazias.
zip -qd "$work/unsigned.aab" "*/"
# A TSA recebe o resumo da assinatura. Sem carimbo válido, não publicar.
jarsigner -J-Djava.net.preferIPv4Stack=true -keystore "$keystore" \
  -storepass:env STREAMWORKS_STORE_PASSWORD -keypass:env STREAMWORKS_KEY_PASSWORD \
  -tsa https://timestamp.sectigo.com -signedjar "$work/signed.aab" \
  "$work/unsigned.aab" "${STREAMWORKS_KEY_ALIAS:?}"
jarsigner -verify -strict -keystore "$keystore" -storepass:env STREAMWORKS_STORE_PASSWORD \
  "$work/signed.aab" "$STREAMWORKS_KEY_ALIAS"
mv "$work/signed.aab" "$destination"
