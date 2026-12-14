#!/usr/bin/env sh
# Aparelhos de teste do app Android: escolhe, conecta, liga emulador e mede.
#
# Política (AGENTS.md, "Aparelhos Android de teste"):
#   - celular = Moto G7; TV = caixa MXQ Pro 4K 5G (Android 7.1.2, 1 GB);
#   - ordem: ADB por USB, depois ADB pela rede, e só então o emulador;
#   - no máximo UM emulador ligado (celular OU TV): a máquina não aguenta os
#     dois junto com builds e testes;
#   - na caixa só teclas (input keyevent): toque injetado derruba o
#     system_server daquela ROM. Este script não tem comando de toque;
#   - um dono por aparelho: cada alvo (phone, tv, emulator) tem uma trava
#     flock. Comando que muda o aparelho entra por ela e recusa (exit 4)
#     enquanto outro processo a segura. A trava é do apelido do alvo, não do
#     serial, e fica no descritor que o comando herda: quem trabalha é quem a
#     segura, mesmo que o processo de "lock" morra antes.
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
# Travas em diretório do usuário que some no logout (nunca em /tmp, que é de
# todos): resolvido por resolve_lock_dir quando um comando precisa da trava.
LOCK_DIR=""
LOCK_BUSY_EXIT=4
# Tolerância a uma sonda de lock-status, que segura a trava por um instante.
LOCK_GRACE=0.3
OWNED_LOCKS=""
DEFAULT_APK="apps/android/app/build/outputs/apk/debug/app-debug.apk"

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

adb_run() {
    # Todo adb passa por aqui sem os descritores das travas (7, 8 e 9): o
    # servidor do adb, que fica vivo depois do comando, não pode herdá-las.
    "$ADB" "$@" 7>&- 8>&- 9>&-
}

app_id() {
    # app_id <serial>: pacote alvo de open, logs, mem e gfx.
    if [ -n "${STREAMWORKS_APP_ID:-}" ]; then
        printf '%s' "$STREAMWORKS_APP_ID"
    elif adb_run -s "$1" shell pm path "$DEBUG_APP_ID" 2>/dev/null | grep -q '^package:'; then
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
  lock <phone|tv|emulator> [--wait <segundos>] -- <comando...>
                                   roda o comando como dono do aparelho; se a
                                   trava está ocupada, sai com 4 e diz o dono
                                   (--wait espera até N segundos)
  lock-status [phone|tv|emulator]...  quem segura cada trava, ou "livre"

Um dono por aparelho: install, open, keys, shot, mem, gfx e emulator up|down
entram pela trava do alvo (emulator up|down, pela trava "emulator"). Sozinhos,
pegam a trava só enquanto rodam; dentro de "lock <alvo> --" usam a do dono; se
outro processo a segura, recusam com exit 4. resolve, status e logs só leem.
A trava é do apelido do alvo (phone, tv, emulator), não do serial, e vale
enquanto o comando ou um filho dele estiver vivo. O adb cru e o agent-device
não a conhecem: rode-os dentro de "lock <alvo> --". Quem recebe a recusa
espera ou faz outra etapa; não mata o dono da trava.
As travas ficam em $XDG_RUNTIME_DIR (ou /run/user/<uid>);
STREAMWORKS_LOCK_DIR troca o diretório. Dentro da trava,
STREAMWORKS_DEVICE_LOCK lista os alvos seguros (ex.: "tv phone").
Para scripts que seguram a trava no próprio processo (tools/android_bench.sh):
lock-fd <alvo> (descritor e arquivo), lock-adopt <alvo> [nome], lock-release
<alvo> e holds <alvo>.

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
    adb_run devices | awk -v s="$1" '$1 == s { print $2 }'
}

avd_of() {
    # Nome da AVD de um emulador ligado (vazio se não responder).
    adb_run -s "$1" emu avd name 2>/dev/null | head -n 1 | tr -d '\r'
}

running_emulators() {
    adb_run devices | awk '$1 ~ /^emulator-/ && $2 == "device" { print $1 }'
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
            timeout "$NET_TIMEOUT" "$ADB" connect "$addr" >/dev/null 2>&1 7>&- 8>&- 9>&- || true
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
    adb_run start-server >/dev/null 2>&1 || true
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
        -no-window -no-audio -no-boot-anim -no-snapshot-save >"$log" 2>&1 7>&- 8>&- 9>&- &
    serial="emulator-$port"
    adb_run -s "$serial" wait-for-device
    elapsed=0
    while [ "$(adb_run -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != 1 ]; do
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
            adb_run -s "$serial" emu kill >/dev/null 2>&1 || true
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
    sdk=$(adb_run -s "$1" shell getprop ro.build.version.sdk | tr -d '\r')
    if [ "${sdk:-0}" -lt 26 ]; then
        tmp="/data/local/tmp/streamworks-install.apk"
        adb_run -s "$1" push "$2" "$tmp" >/dev/null 2>&1 || die "falha ao copiar $2 para $1"
        out=$(adb_run -s "$1" shell pm install -r -t "$tmp" 2>&1 | tr -d '\r')
        adb_run -s "$1" shell rm -f "$tmp" >/dev/null 2>&1 || true
    else
        out=$(adb_run -s "$1" install -r -t "$2" 2>&1 | tr -d '\r')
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

valid_lock_target() {
    case "${1:-}" in
    phone | tv | emulator) ;;
    *) die "trava inválida: '${1:-}' (use phone, tv ou emulator)" ;;
    esac
}

resolve_lock_dir() {
    # Diretório das travas: STREAMWORKS_LOCK_DIR, depois $XDG_RUNTIME_DIR e
    # depois /run/user/<uid>. Sem nenhum deles gravável, não há trava: cair
    # em /tmp deixaria outro usuário criar o arquivo antes.
    [ -z "$LOCK_DIR" ] || return 0
    if [ -n "${STREAMWORKS_LOCK_DIR:-}" ]; then
        lock_candidate=$STREAMWORKS_LOCK_DIR
    elif [ -n "${XDG_RUNTIME_DIR:-}" ] && [ -d "$XDG_RUNTIME_DIR" ] && [ -w "$XDG_RUNTIME_DIR" ]; then
        lock_candidate=$XDG_RUNTIME_DIR
    else
        lock_candidate="/run/user/$(id -u)"
    fi
    if [ -d "$lock_candidate" ] && [ -w "$lock_candidate" ]; then
        LOCK_DIR=$lock_candidate
        return 0
    fi
    return 1
}

need_lock_env() {
    command -v flock >/dev/null 2>&1 ||
        die "a trava dos aparelhos precisa do flock (util-linux), que não está no PATH"
    resolve_lock_dir ||
        die "sem diretório gravável para as travas: defina XDG_RUNTIME_DIR ou STREAMWORKS_LOCK_DIR"
}

lock_path() {
    printf '%s/streamworks-device-%s.lock' "$LOCK_DIR" "$1"
}

lock_fd() {
    # Um descritor fixo por alvo, para um processo segurar mais de uma trava.
    case "$1" in
    phone) echo 7 ;;
    tv) echo 8 ;;
    emulator) echo 9 ;;
    esac
}

open_lock_fd() {
    # open_lock_fd <alvo>: abre o arquivo da trava no descritor do alvo.
    case "$1" in
    phone) exec 7>>"$(lock_path phone)" ;;
    tv) exec 8>>"$(lock_path tv)" ;;
    emulator) exec 9>>"$(lock_path emulator)" ;;
    esac
}

owner_field() {
    # owner_field <alvo> <campo>: campo do arquivo do dono (vazio se não há).
    sed -n "s/^$2=//p" "$(lock_path "$1").owner" 2>/dev/null | head -n 1
}

lock_busy() {
    # Verdadeiro quando algum processo segura o flock do alvo. O arquivo do
    # dono não serve de prova: ele sobra quando o dono morre com SIGKILL. A
    # sonda pede a trava compartilhada num subshell e a solta ao sair.
    ! (
        exec 6>>"$(lock_path "$1")"
        flock -s -n 6
    ) 2>/dev/null
}

lock_owner_text() {
    owner_pid=$(owner_field "$1" pid)
    owner_start=$(owner_field "$1" start)
    if [ -z "$owner_pid" ]; then
        printf 'dono desconhecido'
        return 0
    fi
    case "$owner_start" in
    '' | *[!0-9]*) owner_age='?' ;;
    *) owner_age=$(($(date +%s) - owner_start)) ;;
    esac
    printf 'pid %s, há %s s, comando: %s' "$owner_pid" "$owner_age" "$(owner_field "$1" command)"
    # O dono registrado pode ter morrido com um filho ainda trabalhando.
    kill -0 "$owner_pid" 2>/dev/null ||
        printf ' (esse processo terminou; um filho dele ainda usa o aparelho)'
}

fd_is_lock() {
    # O descritor do alvo, neste processo, está aberto no arquivo da trava?
    lock_inode=$(stat -c '%d:%i' "$(lock_path "$1")" 2>/dev/null) || return 1
    fd_inode=$(stat -L -c '%d:%i' "/dev/fd/$(lock_fd "$1")" 2>/dev/null) || return 1
    [ -n "$lock_inode" ] && [ "$lock_inode" = "$fd_inode" ]
}

holds_lock() {
    # Este processo segura a trava do alvo? Vale o descritor herdado do dono,
    # não uma variável de ambiente: pedir de novo a trava no mesmo descritor
    # só dá certo para quem já a tem.
    resolve_lock_dir || return 1
    fd_is_lock "$1" || return 1
    flock -n "$(lock_fd "$1")" 2>/dev/null
}

lock_refused() {
    echo "android_device: trava '$1' ocupada: $(lock_owner_text "$1"). \
Espere ou faça outra etapa; não mate o dono da trava." >&2
    exit "$LOCK_BUSY_EXIT"
}

flock_fd() {
    # flock_fd <alvo> <espera em s, ou vazio>
    if [ -n "$2" ]; then
        LC_ALL=C flock -w "$2" "$(lock_fd "$1")"
    else
        # A segunda tentativa cobre a sonda do lock-status, que segura a
        # trava compartilhada por um instante.
        flock -n "$(lock_fd "$1")" || LC_ALL=C flock -w "$LOCK_GRACE" "$(lock_fd "$1")"
    fi
}

safe_name() {
    # Só nome de programa chega ao arquivo do dono; nunca argumento.
    printf '%s' "$1" | tr -c 'A-Za-z0-9._ -' '_' | cut -c 1-60
}

lock_description() {
    # Nome do programa (e o subcomando deste script), sem argumentos: uma
    # URL ou um caminho passado ao comando não pode aparecer no lock-status.
    desc_prog=$(basename -- "$1")
    case "$desc_prog" in
    sh | bash | dash | env | python | python3)
        if [ -n "${2:-}" ] && [ -f "$2" ]; then
            shift
            desc_prog=$(basename -- "$1")
        fi
        ;;
    esac
    desc_sub=""
    if [ "$desc_prog" = "android_device.sh" ]; then
        case "${2:-}" in
        install | open | keys | shot | mem | gfx | emulator | lock) desc_sub=" $2" ;;
        esac
    fi
    safe_name "$desc_prog$desc_sub"
}

write_owner() {
    # write_owner <alvo> <pid> <descrição>
    owner_file="$(lock_path "$1").owner"
    {
        printf 'pid=%s\n' "$2"
        printf 'start=%s\n' "$(date +%s)"
        printf 'command=%s\n' "$3"
    } >"$owner_file.$$"
    mv -f "$owner_file.$$" "$owner_file"
}

release_owned() {
    for owned in $OWNED_LOCKS; do
        if [ "$(owner_field "$owned" pid)" = "$$" ]; then
            rm -f "$(lock_path "$owned").owner"
        fi
    done
}

take_lock() {
    # take_lock <alvo> <espera em s, ou vazio> <descrição>: este processo
    # passa a segurar a trava (e os filhos a herdam). Reentrante.
    need_lock_env
    if holds_lock "$1"; then
        return 0
    fi
    open_lock_fd "$1"
    flock_fd "$1" "$2" || lock_refused "$1"
    write_owner "$1" "$$" "$3"
    OWNED_LOCKS="$OWNED_LOCKS $1"
    trap release_owned EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
    export STREAMWORKS_DEVICE_LOCK="${STREAMWORKS_DEVICE_LOCK:+$STREAMWORKS_DEVICE_LOCK }$1"
}

lock_status() {
    for status_target in "$@"; do
        if lock_busy "$status_target"; then
            echo "$status_target: $(lock_owner_text "$status_target")"
        else
            echo "$status_target: livre"
        fi
    done
}

validate_args() {
    # Erro de uso sai antes da trava: não pode virar "trava ocupada".
    case "$cmd" in
    install)
        shift
        [ $# -ge 1 ] || set -- "$DEFAULT_APK"
        for apk in "$@"; do
            [ -f "$apk" ] || die "APK não encontrado: $apk"
        done
        ;;
    keys)
        [ $# -ge 2 ] || die "keys precisa do alvo e de pelo menos uma tecla"
        shift
        for k in "$@"; do
            key_code "$k" >/dev/null
        done
        ;;
    shot) [ $# -ge 2 ] || die "shot precisa do alvo e do arquivo" ;;
    gfx)
        case "${2:-}" in
        reset | dump) ;;
        *) die "use: gfx <alvo> reset|dump" ;;
        esac
        ;;
    emulator)
        case "${1:-}" in
        up) [ $# -ge 2 ] || die "emulator up precisa do alvo" ;;
        down) ;;
        *) die "use: emulator up <alvo> | emulator down" ;;
        esac
        ;;
    lock-status)
        for status_target in "$@"; do
            valid_lock_target "$status_target"
        done
        ;;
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
lock | lock-fd | lock-adopt | lock-release | holds) valid_lock_target "${1:-}" ;;
esac
validate_args "$@"

# Um dono por aparelho: quem muda o aparelho pega a trava do alvo neste
# processo, a menos que já a tenha herdado de um "lock <alvo> --".
case "$cmd" in
install | open | keys | shot | mem | gfx) take_lock "$1" "" "android_device.sh $cmd" ;;
emulator) take_lock emulator "" "android_device.sh emulator" ;;
esac

case "$cmd" in
resolve)
    resolve "$1" "${2:-}" || exit 3
    ;;
status) status ;;
emulator)
    case "$1" in
    up) emulator_up "$2" "${3:-}" ;;
    down) emulator_down ;;
    esac
    ;;
install)
    serial=$(need_serial "$1")
    shift
    [ $# -ge 1 ] || set -- "$DEFAULT_APK"
    for apk in "$@"; do
        install_apk "$serial" "$apk"
    done
    ;;
open)
    serial=$(need_serial "$1")
    adb_run -s "$serial" shell am start -W -n "$(app_id "$serial")/com.streamworks.android.MainActivity"
    ;;
keys)
    serial=$(need_serial "$1")
    shift
    for k in "$@"; do
        adb_run -s "$serial" shell input keyevent "$(key_code "$k")"
    done
    ;;
shot)
    serial=$(need_serial "$1")
    # exec-out não foi conferido na caixa de TV para este uso: lá,
    # `adb exec-out su -c tar` corrompeu saída binária (2026-12-13). A
    # bancada captura para arquivo no aparelho e usa `adb pull`.
    adb_run -s "$serial" exec-out screencap -p >"$2"
    echo "$2"
    ;;
logs)
    serial=$(need_serial "$1")
    pid=$(adb_run -s "$serial" shell pidof "$(app_id "$serial")" 2>/dev/null | tr -d '\r' || true)
    if [ -n "$pid" ]; then
        adb_run -s "$serial" logcat -d --pid="$pid"
    else
        adb_run -s "$serial" logcat -d | grep -iE "streamworks|AndroidRuntime" || true
    fi
    ;;
mem)
    serial=$(need_serial "$1")
    adb_run -s "$serial" shell dumpsys meminfo "$(app_id "$serial")"
    ;;
gfx)
    serial=$(need_serial "$1")
    app=$(app_id "$serial")
    case "$2" in
    reset) adb_run -s "$serial" shell dumpsys gfxinfo "$app" reset >/dev/null && echo "gfxinfo zerado" ;;
    dump) adb_run -s "$serial" shell dumpsys gfxinfo "$app" ;;
    esac
    ;;
lock)
    lock_target=$1
    shift
    lock_wait=""
    if [ "${1:-}" = "--wait" ]; then
        case "${2:-}" in
        '' | *[!0-9]*) die "--wait precisa de segundos inteiros" ;;
        esac
        lock_wait=$2
        shift 2
    fi
    [ "${1:-}" = "--" ] && [ $# -ge 2 ] ||
        die "use: lock <phone|tv|emulator> [--wait <segundos>] -- <comando...>"
    shift
    take_lock "$lock_target" "$lock_wait" "$(lock_description "$@")"
    # O comando herda o descritor da trava: se este processo morrer (SIGKILL,
    # timeout), a trava continua com quem ainda usa o aparelho.
    lock_rc=0
    "$@" || lock_rc=$?
    exit "$lock_rc"
    ;;
lock-status)
    [ $# -ge 1 ] || set -- phone tv emulator
    need_lock_env
    lock_status "$@"
    ;;
lock-fd)
    # Para o script que segura a trava no próprio processo: ele abre o
    # arquivo no descritor indicado e chama lock-adopt.
    need_lock_env
    echo "$(lock_fd "$1") $(lock_path "$1")"
    ;;
lock-adopt)
    need_lock_env
    fd_is_lock "$1" ||
        die "lock-adopt: abra antes o arquivo de 'lock-fd $1' no descritor indicado"
    flock_fd "$1" "" || lock_refused "$1"
    write_owner "$1" "$PPID" "$(safe_name "${2:-processo}")"
    ;;
lock-release)
    need_lock_env
    if [ "$(owner_field "$1" pid)" = "$PPID" ]; then
        rm -f "$(lock_path "$1").owner"
    fi
    ;;
holds)
    holds_lock "$1" || exit 1
    ;;
-h | --help | help) usage ;;
*)
    usage >&2
    exit 2
    ;;
esac
