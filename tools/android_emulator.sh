#!/usr/bin/env sh
# Emulador Android local para validar o app (sync, playback) sem aparelho.
#
# O SDK mora em ~/Android/Sdk (ou $ANDROID_HOME), fora do git: são vários GB
# e dependem da máquina. Este script deixa a instalação reproduzível:
#   setup   baixa cmdline-tools (sha1 conferido), emulator, platform-tools e a
#           system image, e cria a AVD uma vez
#   start   inicia a AVD e espera o boot (HEADLESS=1 para rodar sem janela)
#   stop    encerra o emulador
#
# Veja docs/platforms/android.md.
set -eu

SDK=${ANDROID_HOME:-"$HOME/Android/Sdk"}
AVD=${STREAMWORKS_AVD:-streamworks-api37}
# Mesma API do targetSdk; google_apis sem Play Store basta para Media3.
IMAGE="system-images;android-37.0;google_apis;x86_64"
CLT_ZIP=commandlinetools-linux-16111833_latest.zip
CLT_SHA1=e025545c62a8e64c7559119566a569fb1dec5f60
SDKMANAGER="$SDK/cmdline-tools/latest/bin/sdkmanager"
AVDMANAGER="$SDK/cmdline-tools/latest/bin/avdmanager"
ADB="$SDK/platform-tools/adb"

setup() {
    if [ ! -x "$SDKMANAGER" ]; then
        tmp=$(mktemp -d)
        trap 'rm -rf "$tmp"' EXIT
        curl -sSfL -o "$tmp/$CLT_ZIP" "https://dl.google.com/android/repository/$CLT_ZIP"
        echo "$CLT_SHA1  $tmp/$CLT_ZIP" | sha1sum -c -
        unzip -q "$tmp/$CLT_ZIP" -d "$tmp"
        mkdir -p "$SDK/cmdline-tools"
        mv "$tmp/cmdline-tools" "$SDK/cmdline-tools/latest"
    fi
    yes | "$SDKMANAGER" --sdk_root="$SDK" --licenses >/dev/null
    "$SDKMANAGER" --sdk_root="$SDK" emulator platform-tools "$IMAGE"
    if ! "$SDK/emulator/emulator" -list-avds | grep -qx "$AVD"; then
        echo no | "$AVDMANAGER" create avd -n "$AVD" -k "$IMAGE" -d pixel_6
    fi
}

start() {
    if [ ! -r /dev/kvm ]; then
        echo "Sem acesso a /dev/kvm: o emulador x86_64 ficaria inutilizável." >&2
        exit 1
    fi
    # GPU do host: com swiftshader o decoder c2.goldfish.h264 falha em live HD.
    flags="-no-snapshot-save -no-boot-anim -gpu ${STREAMWORKS_EMULATOR_GPU:-host}"
    if [ "${HEADLESS:-0}" = 1 ]; then
        flags="$flags -no-window -no-audio"
    fi
    # Porta fixa: com um aparelho USB conectado, adb sem -s não sabe qual usar.
    port=${STREAMWORKS_EMULATOR_PORT:-5554}
    serial="emulator-$port"
    # shellcheck disable=SC2086 # flags é uma lista de opções separadas por espaço
    nohup "$SDK/emulator/emulator" -avd "$AVD" -port "$port" $flags \
        >"${TMPDIR:-/tmp}/streamworks-emulator.log" 2>&1 &
    "$ADB" -s "$serial" wait-for-device
    until [ "$("$ADB" -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; do
        sleep 2
    done
    # Diálogo de 1ª vez da tela imersiva e avisos flutuantes (login Google)
    # cobrem o player e roubam os toques dos testes.
    "$ADB" -s "$serial" shell settings put secure immersive_mode_confirmations confirmed
    "$ADB" -s "$serial" shell settings put global heads_up_notifications_enabled 0
    echo "Emulador $AVD pronto: ANDROID_SERIAL=$serial"
}

case ${1:-} in
    setup) setup ;;
    start) start ;;
    stop) "$ADB" -s "emulator-${STREAMWORKS_EMULATOR_PORT:-5554}" emu kill ;;
    *)
        echo "uso: $0 setup|start|stop" >&2
        exit 2
        ;;
esac
