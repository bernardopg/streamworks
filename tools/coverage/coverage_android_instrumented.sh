#!/usr/bin/env bash
# Mede os testes instrumentados do app Android (Compose, player e serviços em
# um Android de verdade) com o JaCoCo do AGP.
#
# Uso: tools/coverage/coverage_android_instrumented.sh [saída] [args do am instrument]
#
# Precisa de um emulador ligado e dos dois APKs de debug compilados antes dele
# (`./gradlew assembleDebug assembleDebugAndroidTest`): Gradle e emulador ao
# mesmo tempo deixavam o shell do Android sem resposta. O relatório se soma ao
# dos testes de JVM em `coverage_report.py`.
#
# Só aceita emulador: a instrumentação mexe nos dados do app instalado.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-coverage/android-instrumented}"
[ $# -eq 0 ] || shift
mkdir -p "$out"
out="$(cd "$out" && pwd)"
app_id=com.streamworks.android.debug
build="$root/apps/android/app/build"

serial="${ANDROID_SERIAL:-$(adb devices | awk '$1 ~ /^emulator-/ && $2 == "device" { print $1; exit }')}"
case "$serial" in
emulator-*) ;;
*)
  echo "coverage_android_instrumented: nenhum emulador ligado (aparelho físico não serve)" >&2
  exit 3
  ;;
esac

adb -s "$serial" install -r -t "$build/outputs/apk/debug/app-debug.apk"
adb -s "$serial" install -r -t "$build/outputs/apk/androidTest/debug/app-debug-androidTest.apk"
# Emulador recém-ligado sob carga: o launcher trava e o aviso "não está
# respondendo" fica com o foco da janela. Todo teste de controle remoto falha.
adb -s "$serial" shell settings put global hide_error_dialogs 1
adb -s "$serial" shell am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS >/dev/null
adb -s "$serial" shell am instrument -w -e coverage true \
  -e coverageFile "/data/data/$app_id/files/coverage.ec" "$@" \
  "$app_id.test/androidx.test.runner.AndroidJUnitRunner" | tee "$out/instrumentation.log"
# `am instrument` sai 0 mesmo com teste reprovado: o resultado vem do log.
grep -Eq '^OK \([1-9][0-9]* tests?\)' "$out/instrumentation.log"

# O AGP procura os dados de execução aqui, numa pasta por aparelho.
data="$build/outputs/code_coverage/debugAndroidTest/connected"
rm -rf "$data"
mkdir -p "$data/emulador"
adb -s "$serial" exec-out run-as "$app_id" cat files/coverage.ec >"$data/emulador/coverage.ec"
[ -s "$data/emulador/coverage.ec" ]

cd "$root/apps/android"
./gradlew createDebugAndroidTestCoverageReport -x connectedDebugAndroidTest --no-daemon
cp app/build/reports/coverage/androidTest/debug/connected/report.xml "$out/android-instrumented.xml"
