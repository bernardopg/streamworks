#!/usr/bin/env bash
# Bancada repetível do app Android: abertura a frio, memória, fluidez, disco,
# carga do catálogo e capturas, num JSON por medição.
#
# Método em docs/platforms/android-delivery.md ("O que se mede"). Regras:
#   - este processo segura a trava do aparelho do começo ao fim (pedida ao
#     tools/android_device.sh): ninguém instala nem manda tecla no meio, e
#     uma segunda bancada recusa (exit 4) sem tocar no aparelho. Se a bancada
#     morrer, a trava cai junto com ela;
#   - só teclas (input keyevent). Toque injetado derruba o system_server da
#     caixa de TV; este script não tem tap, swipe nem texto;
#   - nunca desinstala nem limpa dados; só força a parada do app medido;
#   - o JSON não leva serial, endereço nem host. As saídas cruas do adb ficam
#     num diretório temporário e são apagadas no fim;
#   - SIGINT, SIGTERM e SIGHUP param a bancada na hora (130, 143, 129), sem
#     gravar bench.json. Por isso todo comando demorado roda em segundo plano
#     e é esperado com wait: o bash só atende o sinal entre comandos;
#   - medição só vale em aparelho físico, build release, com o painel de
#     aparelhos fechado, e depois de `cmd package compile -m speed -f`.
#
# Displayed e Fully drawn saem do logcat (ActivityManager, nível INFO). A
# caixa de TV de referência não grava essas linhas (nível de log da ROM):
# lá os dois campos ficam null, e vale o TotalTime do `am start -W`.
#
# A leitura das saídas do adb fica em tools/android_bench_parse.py; o
# relatório antes/depois, em tools/android_bench_report.py.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
DEVICE_SH="$HERE/android_device.sh"
PARSE="$HERE/android_bench_parse.py"
PYTHON=${PYTHON:-python3}
SDK=${ANDROID_HOME:-"$HOME/Android/Sdk"}
ADB=${ADB:-"$SDK/platform-tools/adb"}

# Sequência do plano: baixo ×2, direita ×4, esquerda ×4, cima ×2. Termina
# onde começou, então pode repetir até juntar quadros suficientes. Vai num
# `input keyevent` só por repetição (o Android 7 aceita vários códigos).
KEY_SEQUENCE="20 20 22 22 22 22 21 21 21 21 19 19"
MAX_ROUNDS=40
ADB_TIMEOUT=180
DEVICE_SHOT="/data/local/tmp/streamworks-bench-shot.png"
NO_MEASURE_EXIT=5

usage() {
    cat <<'EOF'
Uso: tools/android_bench.sh <phone|tv> <rótulo> [opções]

  --runs N          rodadas de abertura a frio, de 1 a 20 (padrão: 3)
  --out DIR         destino do bench.json e das capturas (padrão:
                    ${STREAMWORKS_BENCH_DIR:-~/.local/share/streamworks/android-bench}/<rótulo>)
  --package ID      pacote medido (release por padrão, debug com --play)
  --min-frames N    repete a sequência de teclas até este total de quadros,
                    no máximo 40 vezes; de 1 a 5000 (padrão: 300)
  --settle SEGUNDOS espera depois de abrir, para o catálogo carregar; de 0 a
                    600 (padrão: 45)
  --no-shots        não captura as telas
  --play URL        stream sintético do debug (sem credenciais), por --settle segundos

Rótulo: letras, números, ponto, hífen e sublinhado (ex.: antes, depois-atv-14).
Códigos de saída: 2 uso errado; 3 nenhum aparelho responde; 4 outro processo
segura a trava do aparelho; 5 o app não está instalado, não abriu ou nenhuma
rodada mediu abertura e memória (não grava bench.json); 130/143 interrompida.
STREAMWORKS_DEVICE=<serial> força o aparelho.
EOF
}

die() {
    echo "android_bench: $*" >&2
    exit 1
}

usage_error() {
    echo "android_bench: $*" >&2
    usage >&2
    exit 2
}

log() {
    echo "android_bench: $*" >&2
}

parsed_int=0
parse_int() {
    # parse_int <opção> <valor> <mínimo> <máximo>: inteiro decimal na faixa.
    # "08" é oito, não octal inválido.
    local name=$1 value=$2 min=$3 max=$4
    case "$value" in
    '' | *[!0-9]*) usage_error "$name precisa de um número inteiro de $min a $max" ;;
    esac
    [ "${#value}" -le 6 ] || usage_error "$name precisa de um número inteiro de $min a $max"
    value=$((10#$value))
    if [ "$value" -lt "$min" ] || [ "$value" -gt "$max" ]; then
        usage_error "$name precisa de um número inteiro de $min a $max"
    fi
    parsed_int=$value
}

target=""
label=""
runs=3
out=""
package=""
min_frames=300
settle=45
shots_enabled=1
play_url=""

while [ $# -gt 0 ]; do
    case "$1" in
    -h | --help)
        usage
        exit 0
        ;;
    --runs | --out | --package | --min-frames | --settle | --play)
        [ $# -ge 2 ] || usage_error "$1 precisa de um valor"
        case "$1" in
        --runs) runs=$2 ;;
        --out) out=$2 ;;
        --package)
            [ -n "$2" ] || usage_error "--package precisa de um pacote"
            package=$2
            ;;
        --min-frames) min_frames=$2 ;;
        --settle) settle=$2 ;;
        --play)
            [ -n "$2" ] || usage_error "--play precisa de uma URL"
            play_url=$2
            ;;
        esac
        shift 2
        ;;
    --no-shots)
        shots_enabled=0
        shift
        ;;
    -*) usage_error "opção desconhecida: $1" ;;
    *)
        if [ -z "$target" ]; then
            target=$1
        elif [ -z "$label" ]; then
            label=$1
        else
            usage_error "argumento a mais: $1"
        fi
        shift
        ;;
    esac
done

case "$target" in
phone | tv) ;;
*) usage_error "alvo inválido: '$target' (use phone ou tv)" ;;
esac
case "$label" in
'' | *[!A-Za-z0-9._-]* | .* | -*) usage_error "rótulo inválido: '$label'" ;;
esac
[ "${#label}" -le 60 ] || usage_error "rótulo com mais de 60 caracteres"
if [ -z "$package" ]; then
    package=com.streamworks.android
    if [ -n "$play_url" ]; then package+=.debug; fi
fi
case "$package" in
'' | *[!A-Za-z0-9._]*) usage_error "pacote inválido: '$package'" ;;
esac
parse_int --runs "$runs" 1 20
runs=$parsed_int
parse_int --min-frames "$min_frames" 1 5000
min_frames=$parsed_int
parse_int --settle "$settle" 0 600
settle=$parsed_int

out=${out:-"${STREAMWORKS_BENCH_DIR:-$HOME/.local/share/streamworks/android-bench}/$label"}
case "$out" in
-*) out="./$out" ;; # diretório que começa com hífen não vira opção de mkdir
esac
component="$package/com.streamworks.android.MainActivity"
data_dir="/data/data/$package/files"

step_pid=""
serial=""
raw=""
lock_owned=0
playing=0

cleanup() {
    if [ "$playing" -eq 1 ]; then
        timeout 10 "$ADB" -s "$serial" shell am force-stop "$package" >/dev/null 2>&1 || true
    fi
    [ -z "$raw" ] || rm -rf "$raw"
    [ "$lock_owned" -eq 0 ] || "$DEVICE_SH" lock-release "$target" || true
}

on_signal() {
    # Para o adb em curso, tira o arquivo de captura do aparelho e sai sem
    # gravar bench.json.
    trap - INT TERM HUP
    [ -z "$step_pid" ] || kill "$step_pid" 2>/dev/null || true
    if [ -n "$serial" ]; then
        timeout 10 "$ADB" -s "$serial" shell rm -f "$DEVICE_SHOT" \
            </dev/null >/dev/null 2>&1 7>&- 8>&- 9>&- || true
    fi
    log "interrompida; nada foi gravado"
    exit "$1"
}

trap cleanup EXIT
trap 'on_signal 129' HUP
trap 'on_signal 130' INT
trap 'on_signal 143' TERM

wait_step() {
    # Espera o comando em segundo plano; o wait é interrompido pelo sinal.
    local rc=0
    wait "$step_pid" || rc=$?
    step_pid=""
    return "$rc"
}

# A trava fica neste processo: a variável de ambiente não prova nada, vale o
# descritor. Dentro de "android_device.sh lock <alvo> --" ela já veio herdada.
if ! "$DEVICE_SH" holds "$target"; then
    lock_info=$("$DEVICE_SH" lock-fd "$target")
    lock_fd=${lock_info%% *}
    lock_file=${lock_info#* }
    case "$lock_fd" in
    7) exec 7>>"$lock_file" ;;
    8) exec 8>>"$lock_file" ;;
    9) exec 9>>"$lock_file" ;;
    *) die "resposta inesperada de android_device.sh lock-fd" ;;
    esac
    "$DEVICE_SH" lock-adopt "$target" android_bench.sh
    lock_owned=1
    export STREAMWORKS_DEVICE_LOCK="${STREAMWORKS_DEVICE_LOCK:+$STREAMWORKS_DEVICE_LOCK }$target"
fi

raw=$(mktemp -d "${TMPDIR:-/tmp}/streamworks-bench.XXXXXX")

"$DEVICE_SH" resolve "$target" >"$raw/serial.txt" 2>/dev/null &
step_pid=$!
resolve_rc=0
wait_step || resolve_rc=$?
serial=$(head -n 1 "$raw/serial.txt")
rm -f "$raw/serial.txt"
if [ "$resolve_rc" -ne 0 ] || [ -z "$serial" ]; then
    log "nenhum aparelho '$target' acessível (USB, rede ou emulador ligado)"
    exit 3
fi

adb_to() {
    # adb_to <arquivo> <argumentos do adb...>: saída (sem \r) no arquivo.
    # Sem entrada padrão (o adb shell a consumiria), com limite de tempo e
    # sem os descritores das travas, que o servidor do adb não pode herdar.
    local file=$1 rc=0
    shift
    timeout "$ADB_TIMEOUT" "$ADB" -s "$serial" "$@" \
        </dev/null >"$file.cr" 2>&1 7>&- 8>&- 9>&- &
    step_pid=$!
    wait_step || rc=$?
    tr -d '\r' <"$file.cr" >"$file"
    rm -f "$file.cr"
    return "$rc"
}

shell_to() {
    local file=$1
    shift
    adb_to "$file" shell "$@"
}

on_device() {
    # Comando cuja saída não interessa.
    shell_to "$raw/discard.txt" "$@" || true
}

device_says() {
    # device_says <texto> <comando...>: a saída do comando no aparelho contém
    # o texto? (O código de saída do adb shell não é confiável no Android 7.)
    local needle=$1
    shift
    shell_to "$raw/says.txt" "$@" || true
    grep -qF -- "$needle" "$raw/says.txt"
}

pause() {
    [ "$1" -gt 0 ] || return 0
    sleep "$1" 7>&- 8>&- 9>&- &
    step_pid=$!
    wait_step || true
}

no_measure() {
    log "aviso: $*; nada foi gravado"
    exit "$NO_MEASURE_EXIT"
}

# Esperas curtas (entre parar e abrir, entre tecla e captura) não passam de
# --settle, para o teste com adb falso rodar sem espera.
short_pause=$((settle < 2 ? settle : 2))

shell_to "$raw/pm-path.txt" pm path "$package" || true
grep -q '^package:' "$raw/pm-path.txt" ||
    no_measure "o pacote $package não está instalado no aparelho '$target'"

started_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
shell_to "$raw/sdk.txt" getprop ro.build.version.sdk || true
shell_to "$raw/model.txt" getprop ro.product.model || true
shell_to "$raw/qemu.txt" getprop ro.kernel.qemu || true
shell_to "$raw/package.txt" dumpsys package "$package" || true

# Emulador não mede desempenho: o JSON diz se o aparelho é físico.
physical=true
case "$serial" in
emulator-*) physical=false ;;
esac
[ "$(head -n 1 "$raw/qemu.txt")" != 1 ] || physical=false

# Na MXQ a instalação volta a interpret-only e até o comando de compilação
# pode falhar em silêncio. Confira o estado do próprio pacote antes de abrir
# o app, para não comparar modos de execução diferentes como se fossem builds.
if [ "$target" = tv ] && [ "$physical" = true ] && [ "$(head -n 1 "$raw/sdk.txt")" = 25 ]; then
    # O dumpsys quebra a linha comprida em qualquer ponto, até no meio da
    # palavra; com o pacote .debug a quebra cai dentro do estado.
    sed -e ':a' -e 'N' -e '$!ba' -e 's/\r*\n *//g' "$raw/package.txt" >"$raw/dexopt.txt"
    if ! grep -Fq '[compilation_filter=speed, status=kOatUpToDate]' "$raw/dexopt.txt"; then
        # --play usa o APK de teste, sem R8: compilar os 43 MB passou de 20 minutos
        # e de 450 MB na caixa de 1 GB. O vídeo é decodificado por hardware.
        [ -n "$play_url" ] ||
            no_measure "AOT não confirmado na TV API 25. Rode cmd package compile -m speed -f $package e confira dumpsys package dexopt."
        log "aviso: sem AOT, só a reprodução vale; não compare abertura nem quadros desta rodada"
    fi
fi

# Hash do APK instalado, calculado no aparelho: distingue dois builds que o
# SHA do checkout não distingue.
apk_path=$(sed -n 's/^package://p' "$raw/pm-path.txt" | head -n 1)
case "$apk_path" in
'' | *[!A-Za-z0-9._/=~-]*) ;;
*)
    shell_to "$raw/apk-sha256.txt" sha256sum "$apk_path" || rm -f "$raw/apk-sha256.txt"
    # O toybox do Android 7 não tem sha256sum (caixa de referência,
    # 2026-12-13): o APK é copiado e o hash calculado aqui.
    if ! grep -Eq '^[0-9a-f]{64}' "$raw/apk-sha256.txt" 2>/dev/null; then
        rm -f "$raw/apk-sha256.txt"
        if adb_to "$raw/apk-pull.txt" pull "$apk_path" "$raw/base.apk" && [ -s "$raw/base.apk" ]; then
            sha256sum "$raw/base.apk" >"$raw/apk-sha256.txt"
        fi
        rm -f "$raw/base.apk"
    fi
    ;;
esac

# git_sha é o HEAD deste checkout, não o commit do APK; git_dirty diz se a
# árvore tinha mudança não commitada.
git_sha=$(git -C "$HERE/.." rev-parse --short HEAD 2>/dev/null || true)
git_dirty=""
if [ -n "$git_sha" ]; then
    if [ -n "$(git -C "$HERE/.." status --porcelain 2>/dev/null || true)" ]; then
        git_dirty=true
    else
        git_dirty=false
    fi
fi

cold_start() {
    # cold_start <arquivo>: para o app, limpa o logcat e abre esperando.
    on_device am force-stop "$package"
    pause "$short_pause"
    on_device logcat -c
    shell_to "$1" am start -W -n "$component" || true
    # A saída crua fica só no diretório temporário: pode trazer texto do
    # aparelho que não é para o terminal nem para log.
    ! grep -q '^Error' "$1" || no_measure "o app não abriu (am start devolveu erro)"
    pause "$settle"
}

send_keys() {
    on_device input keyevent "$@"
}

for run in $(seq 1 "$runs"); do
    log "rodada $run/$runs: abertura a frio e espera de ${settle}s"
    cold_start "$raw/run$run-start.txt"
    # Só as etiquetas que trazem Displayed e Fully drawn: o resto do logcat
    # pode ter dado de outros apps e não interessa à medição.
    shell_to "$raw/run$run-logcat.txt" logcat -d -s ActivityManager:I ActivityTaskManager:I || true
    shell_to "$raw/run$run-mem-idle.txt" dumpsys meminfo "$package" || true

    on_device dumpsys gfxinfo "$package" reset
    rounds=0
    frames=0
    while [ "$frames" -lt "$min_frames" ] && [ "$rounds" -lt "$MAX_ROUNDS" ]; do
        # shellcheck disable=SC2086 # a sequência é uma lista de códigos
        send_keys $KEY_SEQUENCE
        rounds=$((rounds + 1))
        shell_to "$raw/run$run-gfx.txt" dumpsys gfxinfo "$package" || true
        frames=$("$PYTHON" "$PARSE" frames <"$raw/run$run-gfx.txt")
    done
    log "rodada $run/$runs: $frames quadros em $rounds repetições da sequência"
    [ "$frames" -ge "$min_frames" ] ||
        log "aviso: menos de $min_frames quadros; o percentual de quadros lentos vale pouco"
    shell_to "$raw/run$run-mem-after.txt" dumpsys meminfo "$package" || true
done

# Sem abertura ou sem memória em todas as rodadas, o app caiu ou não mediu:
# para antes das capturas.
"$PYTHON" "$PARSE" check --raw "$raw" --runs "$runs" --package "$package" ||
    exit "$NO_MEASURE_EXIT"

shots=()
take_shot() {
    # take_shot <nome.png>: captura para arquivo no aparelho e puxa. Na
    # caixa de TV, `adb exec-out su -c tar` corrompeu saída binária
    # (conferido em 2026-12-13); screencap em arquivo + pull é o caminho
    # que deu PNG válido lá.
    if shell_to "$raw/discard.txt" screencap -p "$DEVICE_SHOT" &&
        adb_to "$raw/discard.txt" pull "$DEVICE_SHOT" "$out/$1" && [ -s "$out/$1" ]; then
        shots+=("$1")
    else
        log "aviso: captura $1 falhou"
    fi
    on_device rm -f "$DEVICE_SHOT"
}

if [ "$shots_enabled" -eq 1 ]; then
    log "capturas: tela inicial, fileiras e ficha"
    mkdir -p -- "$out"
    cold_start "$raw/shots-start.txt"
    take_shot home.png
    send_keys 20 20
    pause "$short_pause"
    take_shot rows.png
    send_keys 23
    pause "$short_pause"
    take_shot detail.png
    send_keys 4 4 3
    # O OK pode ter começado uma reprodução: o app não fica tocando.
    on_device am force-stop "$package"
fi

# Dados do app: run-as no build depurável, su onde houver, senão fica sem.
# O comando do su vai numa string só: `su -c` recebe um argumento.
if device_says 'uid=' run-as "$package" id; then
    shell_to "$raw/du.txt" run-as "$package" du -sk files || rm -f "$raw/du.txt"
    shell_to "$raw/events.jsonl" run-as "$package" cat files/diagnostics/events.jsonl ||
        rm -f "$raw/events.jsonl"
elif device_says 'uid=0' "su -c 'id'"; then
    shell_to "$raw/du.txt" "su -c 'du -sk $data_dir'" || rm -f "$raw/du.txt"
    shell_to "$raw/events.jsonl" "su -c 'cat $data_dir/diagnostics/events.jsonl'" ||
        rm -f "$raw/events.jsonl"
elif device_says 'uid=0' su 0 id; then
    shell_to "$raw/du.txt" su 0 du -sk "$data_dir" || rm -f "$raw/du.txt"
    shell_to "$raw/events.jsonl" su 0 cat "$data_dir/diagnostics/events.jsonl" ||
        rm -f "$raw/events.jsonl"
else
    log "aviso: sem run-as nem su; tamanho dos dados e carga do catálogo ficam vazios"
fi

assemble_args=(
    --raw "$raw" --label "$label" --target "$target"
    --package "$package" --runs "$runs" --started-at "$started_at"
    --git-sha "$git_sha" --git-dirty "$git_dirty" --physical "$physical"
)
if [ "${#shots[@]}" -gt 0 ]; then
    assemble_args+=(--shots "$(
        IFS=,
        echo "${shots[*]}"
    )")
fi
if [ -n "$play_url" ]; then
    if [ "$package" = com.streamworks.android.debug ] && device_says 'uid=' run-as "$package" id; then
        # adb shell junta os argumentos em uma linha. Aceita só URLs sintéticas simples.
        [[ "$play_url" =~ ^https?://[a-zA-Z0-9._:/~-]+$ ]] || usage_error "use HTTP(S) sem credenciais nem consulta"
        sample=$(date +%s%N)
        on_device am force-stop "$package"
        playing=1
        shell_to "$raw/play.txt" am start -W -n "$package/com.streamworks.android.BenchActivity" \
            --es stream "$play_url" --es sample "$sample" || no_measure "falha ao abrir a bancada"
        pause "$settle"
        shell_to "$raw/video.txt" logcat -d -v raw -s SWBench:I || no_measure "sem log de vídeo"
        on_device am force-stop "$package"
        playing=0
        # Valida os campos antes de publicar. O identificador descarta ensaios antigos.
        "$PYTHON" - "$raw/video.txt" "$sample" >"$raw/play.json" <<'PYVIDEO' || no_measure "sem primeiro quadro"
import json, re, sys
with open(sys.argv[1], errors="replace") as log:
    rows = re.findall(r"^" + sys.argv[2] + r" (\d+) ([\w.-]+) (\d+) (\d+) (\d+)$", log.read(), re.M)
if not rows:
    sys.exit(1)
first, decoder, drops, width, height = rows[-1]
print(json.dumps(dict(first_ready_ms=int(first), decoder=decoder, dropped_frames=int(drops),
                      width=int(width), height=int(height))))
PYVIDEO
    else
        log "modo de reprodução pendente: requer o pacote debug com run-as"
        assemble_args+=(--playback-pending)
    fi
fi
if [ -s "$raw/play.json" ]; then
    # Só anuncia o arquivo quando o recorte de vídeo também está nele.
    "$PYTHON" "$PARSE" assemble "${assemble_args[@]}" --out "$raw/bench.json" >/dev/null
    "$PYTHON" - "$out/bench.json" "$raw" <<'PYVIDEO'
import json, sys, tempfile
from pathlib import Path
bench, raw = map(Path, sys.argv[1:])
data = json.loads((raw / "bench.json").read_text(encoding="utf-8"))
data["playback"] = json.loads((raw / "play.json").read_text(encoding="utf-8"))
bench.parent.mkdir(parents=True, exist_ok=True)
with tempfile.NamedTemporaryFile("w", dir=bench.parent, encoding="utf-8", delete=False) as temp:
    json.dump(data, temp, ensure_ascii=False, indent=2)
    temp.write("\n")
Path(temp.name).replace(bench)
print(bench)
PYVIDEO
else
    "$PYTHON" "$PARSE" assemble "${assemble_args[@]}" --out "$out/bench.json"
fi
