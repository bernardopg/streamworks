#!/usr/bin/env bash
# Prepara o Android SDK usado pelos jobs Android do GitHub Actions.
#
# Uso: ANDROID_SDK_ROOT=/caminho tools/ci/android_sdk_setup.sh [pacote-extra...]
#
# O SDK pré-instalado no runner do GitHub não é usado de propósito: ele traz o
# cmdline-tools mais novo, e a partir do 23.0 o `sdkmanager` virou shim do
# "Android CLI", baixado em tempo de execução sem versão nem checksum fixos e
# com coleta de métricas por padrão. O 22.0 (15859902) é o último com o
# sdkmanager nativo (testado em 2026-11-16 no Temurin 27). A versão é conferida
# no source.properties: o SDK vem do cache e, só com o teste de existência do
# binário, uma versão antiga (ou o shim do 23.0) cacheada continuaria valendo
# depois de trocar o pin.
set -euo pipefail

: "${ANDROID_SDK_ROOT:?defina ANDROID_SDK_ROOT}"

CMDLINE_TOOLS_URL=https://dl.google.com/android/repository/commandlinetools-linux-15859902_latest.zip
CMDLINE_TOOLS_SHA256=4e4c464f145a7512b57d088ac6c278c03c9eea610886b35a5e0804e74eedf583
BUILD_TOOLS=37.0.0

mkdir -p "$ANDROID_SDK_ROOT/cmdline-tools"
cmdline_tools="$ANDROID_SDK_ROOT/cmdline-tools/latest"
cmdline_revision="$(sed -n 's/^Pkg.Revision=//p' \
  "$cmdline_tools/source.properties" 2>/dev/null || true)"
if [ "$cmdline_revision" != "22.0" ] || [ ! -x "$cmdline_tools/bin/sdkmanager" ]; then
  rm -rf "$cmdline_tools"
  archive="$(mktemp --suffix=.zip)"
  curl --fail --silent --show-error --location --output "$archive" "$CMDLINE_TOOLS_URL"
  printf '%s  %s\n' "$CMDLINE_TOOLS_SHA256" "$archive" | sha256sum -c -
  unzip -q "$archive" -d "$ANDROID_SDK_ROOT/cmdline-tools"
  rm -f "$archive"
  mv "$ANDROID_SDK_ROOT/cmdline-tools/cmdline-tools" "$cmdline_tools"
fi

export PATH="$cmdline_tools/bin:$ANDROID_SDK_ROOT/platform-tools:$ANDROID_SDK_ROOT/emulator:$PATH"

# `yes` recebe SIGPIPE quando o sdkmanager fecha a entrada; o status do pipe
# não importa, só o aceite das licenças.
yes | sdkmanager --licenses >/dev/null 2>&1 || true

# O pacote traz a versão MENOR no nome desde o Android 16 ("android-37.0",
# "android-37.1"); "platforms;android-37" não existe e o sdkmanager sai com
# erro. `compileSdk = 37` resolve para android-37.0 — verificado deixando o
# AGP baixar sozinho num SDK vazio. O app compila contra a 37.2
# (`release(37) { minorApiLevel = 2 }`), a plataforma estável mais nova; o
# Compose 1.13 exige pelo menos a 37.1.
PLATFORM=android-37.2
sdkmanager "platform-tools" "platforms;$PLATFORM" "build-tools;$BUILD_TOOLS" "$@" >/dev/null

# Um SDK residual do cache com `package.xml` mas sem binários faz o sdkmanager
# considerar o pacote instalado e sair em 4s; o AGP então aborta com
# "Installed Build Tools revision 37.0.0 is corrupted". Reinstala só o
# build-tools quando algum binário exigido pelo AGP não estiver lá.
build_tools="$ANDROID_SDK_ROOT/build-tools/$BUILD_TOOLS"
for binary in zipalign aapt2 apksigner d8; do
  if [ ! -x "$build_tools/$binary" ]; then
    echo "build-tools $BUILD_TOOLS incompleto (faltou $binary); reinstalando"
    rm -rf "$build_tools"
    sdkmanager "build-tools;$BUILD_TOOLS" >/dev/null
    break
  fi
done
for binary in zipalign aapt2 apksigner d8; do
  test -x "$build_tools/$binary"
done

# Exporta os diretórios para os passos seguintes do job.
if [ -n "${GITHUB_PATH:-}" ]; then
  {
    printf '%s\n' "$cmdline_tools/bin"
    printf '%s\n' "$ANDROID_SDK_ROOT/platform-tools"
    printf '%s\n' "$ANDROID_SDK_ROOT/emulator"
  } >> "$GITHUB_PATH"
fi
