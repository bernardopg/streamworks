#!/usr/bin/env sh
# Aparelhos de teste do app Android: escolhe, conecta, liga emulador e mede.
#
# Política (AGENTS.md, "Aparelhos Android de teste"):
#   - celular = Moto G7; TV = caixa MXQ Pro 4K 5G (Android 7.1.2, 1 GB);
#   - ordem: ADB por USB, depois ADB pela rede, e só então o emulador;
#   - no máximo UM emulador ligado (celular OU TV): a máquina não aguenta os
#     dois junto com builds e testes;
#   - na caixa só teclas (input keyevent): toque injetado derruba o
#     system_server daquela ROM. Este script não tem comando de toque.
#
# Endereços e seriais ficam fora do Git, em
#   ${STREAMWORKS_DEVICES_ENV:-~/.config/streamworks/android-devices.env}
# (modelo em tools/android_devices.env.example). Skill:
# .agents/skills/streamworks-android-devices/SKILL.md
set -eu

SDK=${ANDROID_HOME:-"$HOME/Android/Sdk"}
ADB=${ADB:-"$SDK/platform-tools/adb"}
EMULATOR="$SDK/emulator/emulator"
CONFIG=${STREAMWORKS_DEVICES_ENV:-"$HOME/.config/streamworks/android-devices.env"}
STATE_DIR=${XDG_STATE_HOME:-"$HOME/.local/state"}/streamworks

PHONE_USB_SERIAL=""
PHONE_NET=""
PHONE_AVD="streamworks-api37"
TV_USB_SERIAL=""
TV_NET=""
TV_AVD="streamworks-atv-api24"
# Release e debug convivem no aparelho: o debug tem applicationIdSuffix
# ".debug". STREAMWORKS_APP_ID escolhe o pacote; sem ela, vale o debug quando
# instalado (ciclo de desenvolvimento) e o release nos outros casos.
RELEASE_APP_ID="com.streamworks.android"
DEBUG_APP_ID="com.streamworks.android.debug"
# Portas pares acima das que o T3 Code usa a partir de 5554.
PHONE_EMULATOR_PORT=5582
TV_EMULATOR_PORT=5584
EMULATOR_GPU="swiftshader_indirect"
BOOT_TIMEOUT=300
NET_TIMEOUT=8

if [ -f "$CONFIG" ]; then
    # shellcheck source=/dev/null
    . "$CONFIG"
fi

die() {
    echo "android_device: $*" >&2
    exit 1
}

app_id() {
    # app_id <serial>: pacote alvo de open, logs, mem e gfx.
    if [ -n "${STREAMWORKS_APP_ID:-}" ]; then
        printf '%s' "$STREAMWORKS_APP_ID"
    elif "$ADB" -s "$1" shell pm path "$DEBUG_APP_ID" 2>/dev/null | grep -q '^package:'; then
        printf '%s' "$DEBUG_APP_ID"
    else
        printf '%s' "$RELEASE_APP_ID"
    fi
}

usage() {
    cat <<'EOF'
Uso: tools/android_device.sh <comando> [phone|tv] [argumentos]

  resolve <alvo> [--no-emulator]   serial escolhido: USB > rede > emulador ligado
  status                           aparelhos configurados, conexões e emuladores
  emulator up <alvo> [--force]     liga a AVD do alvo (recusa se houver outro
                                   emulador ou se o aparelho físico responder)
  emulator down                    desliga os emuladores do StreamWorks
  install <alvo> [apk...]          install -r -t (nunca desinstala); no Android 7
                                   usa push + pm install
  open <alvo>                      abre o app (debug se instalado; ver abaixo)
  keys <alvo> <tecla>...           up down left right ok back home menu play
                                   chup chdown info guide ou KEYCODE cru
  shot <alvo> <arquivo.png>        captura de tela
  logs <alvo>                      logcat do processo do app
  mem <alvo>                       dumpsys meminfo do app
  gfx <alvo> reset|dump            dumpsys gfxinfo (quadros lentos e percentis)

STREAMWORKS_DEVICE=<serial> força o aparelho em qualquer comando.
open, logs, mem e gfx usam o debug (com.streamworks.android.debug) quando ele
está instalado e o release nos outros casos; STREAMWORKS_APP_ID=<pacote> força
um deles (medições valem só no release: com.streamworks.android).
EOF
}

target_var() {
    # target_var <alvo> <campo>: configuração do celular ou da TV.
    case "$1:$2" in
    phone:USB_SERIAL) printf '%s' "$PHONE_USB_SERIAL" ;;
    phone:NET) printf '%s' "$PHONE_NET" ;;
    phone:AVD) printf '%s' "$PHONE_AVD" ;;
    phone:EMULATOR_PORT) printf '%s' "$PHONE_EMULATOR_PORT" ;;
    tv:USB_SERIAL) printf '%s' "$TV_USB_SERIAL" ;;
    tv:NET) printf '%s' "$TV_NET" ;;
    tv:AVD) printf '%s' "$TV_AVD" ;;
    tv:EMULATOR_PORT) printf '%s' "$TV_EMULATOR_PORT" ;;
    *) die "alvo inválido: '$1' (use phone ou tv)" ;;
    esac
}

state_of() {
    "$ADB" devices | awk -v s="$1" '$1 == s { print $2 }'
}

avd_of() {
    # Nome da AVD de um emulador ligado (vazio se não responder).
    "$ADB" -s "$1" emu avd name 2>/dev/null | head -n 1 | tr -d '\r'
}

running_emulators() {
    "$ADB" devices | awk '$1 ~ /^emulator-/ && $2 == "device" { print $1 }'
}

emulator_for_avd() {
    for serial in $(running_emulators); do
        if [ "$(avd_of "$serial")" = "$1" ]; then
            echo "$serial"
            return 0
        fi
    done
    return 1
}

physical_serial() {
    # USB primeiro; depois cada endereço de rede, em ordem.
    usb=$(target_var "$1" USB_SERIAL)
    if [ -n "$usb" ] && [ "$(state_of "$usb")" = "device" ]; then
        echo "$usb"
        return 0
    fi
    for addr in $(target_var "$1" NET); do
        if [ "$(state_of "$addr")" != "device" ]; then
            timeout "$NET_TIMEOUT" "$ADB" connect "$addr" >/dev/null 2>&1 || true
        fi
        if [ "$(state_of "$addr")" = "device" ]; then
            echo "$addr"
            return 0
        fi
    done
    return 1
}

resolve() {
    if [ -n "${STREAMWORKS_DEVICE:-}" ]; then
        echo "$STREAMWORKS_DEVICE"
        return 0
    fi
    if physical_serial "$1"; then
        return 0
    fi
    if [ "${2:-}" != "--no-emulator" ] && emulator_for_avd "$(target_var "$1" AVD)"; then
        return 0
    fi
    return 1
}

need_serial() {
    resolve "$1" || die "nenhum aparelho '$1' acessível (USB, rede ou emulador ligado). \
Ligue o aparelho ou rode: tools/android_device.sh emulator up $1"
}

status() {
    "$ADB" start-server >/dev/null 2>&1 || true
    for t in phone tv; do
        if serial=$(physical_serial "$t"); then
            via=rede
            [ "$serial" = "$(target_var "$t" USB_SERIAL)" ] && via=USB
            echo "$t: físico via $via ($serial)"
        elif serial=$(emulator_for_avd "$(target_var "$t" AVD)"); then
            echo "$t: emulador $(target_var "$t" AVD) ($serial)"
        else
            echo "$t: indisponível"
        fi
    done
    emus=$(running_emulators)
    if [ -n "$emus" ]; then
        for serial in $emus; do
            echo "emulador ligado: $serial ($(avd_of "$serial"))"
        done
    else
        echo "emulador ligado: nenhum"
    fi
    [ -f "$CONFIG" ] || echo "aviso: $CONFIG não existe; só os emuladores serão encontrados"
}

emulator_up() {
    t=$1
    avd=$(target_var "$t" AVD)
    if [ "${2:-}" != "--force" ] && serial=$(physical_serial "$t"); then
        die "o aparelho físico '$t' responde ($serial); use-o. --force só para testar o que ele não cobre (ex.: API 24)."
    fi
    if serial=$(emulator_for_avd "$avd"); then
        echo "$serial"
        return 0
    fi
    others=$(running_emulators)
    if [ -n "$others" ]; then
        die "já há emulador ligado ($(echo "$others" | tr '\n' ' ')). Um por vez: \
'emulator down' desliga os do StreamWorks; emulador aberto pelo dono no painel do T3 é dele."
    fi
    "$EMULATOR" -list-avds | grep -qx "$avd" || die "AVD '$avd' não existe (ver docs/platforms/android-tv-plan.md)"
    port=$(target_var "$t" EMULATOR_PORT)
    mkdir -p "$STATE_DIR"
    log="$STATE_DIR/emulator-$avd.log"
    nohup "$EMULATOR" -avd "$avd" -port "$port" -gpu "$EMULATOR_GPU" \
        -no-window -no-audio -no-boot-anim -no-snapshot-save >"$log" 2>&1 &
    serial="emulator-$port"
    "$ADB" -s "$serial" wait-for-device
    elapsed=0
    while [ "$("$ADB" -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != 1 ]; do
        [ "$elapsed" -ge "$BOOT_TIMEOUT" ] && die "boot passou de ${BOOT_TIMEOUT}s; log em $log"
        sleep 3
        elapsed=$((elapsed + 3))
    done
    echo "$serial"
}

emulator_down() {
    for serial in $(running_emulators); do
        avd=$(avd_of "$serial")
        if [ "$avd" = "$PHONE_AVD" ] || [ "$avd" = "$TV_AVD" ]; then
            "$ADB" -s "$serial" emu kill >/dev/null 2>&1 || true
            echo "desligado: $serial ($avd)"
        else
            echo "mantido: $serial ($avd) não é do StreamWorks"
        fi
    done
}

install_apk() {
    # install_apk <serial> <apk>: atualiza sem desinstalar (-r) e aceita APK
    # de teste (-t). No Android 7 o `adb install` em streaming fica parado
    # para sempre (visto em 2026-12-04 no emulador API 24): lá o APK vai por
    # push + pm install, e o resultado vem do texto ("Success"), porque o
    # pm antigo sai 0 mesmo quando falha.
    [ -f "$2" ] || die "APK não encontrado: $2"
    sdk=$("$ADB" -s "$1" shell getprop ro.build.version.sdk | tr -d '\r')
    if [ "${sdk:-0}" -lt 26 ]; then
        tmp="/data/local/tmp/streamworks-install.apk"
        "$ADB" -s "$1" push "$2" "$tmp" >/dev/null 2>&1 || die "falha ao copiar $2 para $1"
        out=$("$ADB" -s "$1" shell pm install -r -t "$tmp" 2>&1 | tr -d '\r')
        "$ADB" -s "$1" shell rm -f "$tmp" >/dev/null 2>&1 || true
    else
        out=$("$ADB" -s "$1" install -r -t "$2" 2>&1 | tr -d '\r')
    fi
    case "$out" in
    *Success*) echo "instalado em $1: $2" ;;
    *INSTALL_FAILED_UPDATE_INCOMPATIBLE*)
        echo "$out" >&2
        die "assinatura diferente da instalada. Desinstalar apaga os dados do app: peça ao dono." ;;
    *)
        echo "$out" >&2
        die "falha ao instalar $2 em $1" ;;
    esac
}

key_code() {
    case "$1" in
    up) echo DPAD_UP ;;
    down) echo DPAD_DOWN ;;
    left) echo DPAD_LEFT ;;
    right) echo DPAD_RIGHT ;;
    ok | select | center) echo DPAD_CENTER ;;
    back) echo BACK ;;
    home) echo HOME ;;
    menu) echo MENU ;;
    play) echo MEDIA_PLAY_PAUSE ;;
    chup) echo CHANNEL_UP ;;
    chdown) echo CHANNEL_DOWN ;;
    info) echo INFO ;;
    guide) echo GUIDE ;;
    *)
        printf '%s' "$1" | grep -Eq '^[A-Z0-9_]+$' || die "tecla desconhecida: $1"
        echo "$1"
        ;;
    esac
}

valid_target() {
    case "${1:-}" in
    phone | tv) ;;
    *) die "alvo inválido: '${1:-}' (use phone ou tv)" ;;
    esac
}

cmd=${1:-}
[ -n "$cmd" ] || {
    usage
    exit 2
}
shift
case "$cmd" in
resolve | install | open | keys | shot | logs | mem | gfx) valid_target "${1:-}" ;;
emulator) [ "${1:-}" != up ] || valid_target "${2:-}" ;;
esac

case "$cmd" in
resolve)
    [ $# -ge 1 ] || die "resolve precisa do alvo"
    resolve "$1" "${2:-}" || exit 3
    ;;
status) status ;;
emulator)
    case "${1:-}" in
    up)
        [ $# -ge 2 ] || die "emulator up precisa do alvo"
        emulator_up "$2" "${3:-}"
        ;;
    down) emulator_down ;;
    *) die "use: emulator up <alvo> | emulator down" ;;
    esac
    ;;
install)
    [ $# -ge 1 ] || die "install precisa do alvo"
    serial=$(need_serial "$1")
    shift
    [ $# -ge 1 ] || set -- apps/android/app/build/outputs/apk/debug/app-debug.apk
    for apk in "$@"; do
        install_apk "$serial" "$apk"
    done
    ;;
open)
    [ $# -ge 1 ] || die "open precisa do alvo"
    serial=$(need_serial "$1")
    "$ADB" -s "$serial" shell am start -W -n "$(app_id "$serial")/com.streamworks.android.MainActivity"
    ;;
keys)
    [ $# -ge 2 ] || die "keys precisa do alvo e de pelo menos uma tecla"
    serial=$(need_serial "$1")
    shift
    for k in "$@"; do
        "$ADB" -s "$serial" shell input keyevent "$(key_code "$k")"
    done
    ;;
shot)
    [ $# -ge 2 ] || die "shot precisa do alvo e do arquivo"
    serial=$(need_serial "$1")
    "$ADB" -s "$serial" exec-out screencap -p >"$2"
    echo "$2"
    ;;
logs)
    [ $# -ge 1 ] || die "logs precisa do alvo"
    serial=$(need_serial "$1")
    pid=$("$ADB" -s "$serial" shell pidof "$(app_id "$serial")" 2>/dev/null | tr -d '\r' || true)
    if [ -n "$pid" ]; then
        "$ADB" -s "$serial" logcat -d --pid="$pid"
    else
        "$ADB" -s "$serial" logcat -d | grep -iE "streamworks|AndroidRuntime" || true
    fi
    ;;
mem)
    [ $# -ge 1 ] || die "mem precisa do alvo"
    serial=$(need_serial "$1")
    "$ADB" -s "$serial" shell dumpsys meminfo "$(app_id "$serial")"
    ;;
gfx)
    [ $# -ge 2 ] || die "use: gfx <alvo> reset|dump"
    serial=$(need_serial "$1")
    app=$(app_id "$serial")
    case "$2" in
    reset) "$ADB" -s "$serial" shell dumpsys gfxinfo "$app" reset >/dev/null && echo "gfxinfo zerado" ;;
    dump) "$ADB" -s "$serial" shell dumpsys gfxinfo "$app" ;;
    *) die "use: gfx <alvo> reset|dump" ;;
    esac
    ;;
-h | --help | help) usage ;;
*)
    usage >&2
    exit 2
    ;;
esac
