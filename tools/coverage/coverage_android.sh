#!/usr/bin/env bash
# Mede os testes unitários (JVM) do app Android com o JaCoCo do AGP
# (`enableUnitTestCoverage` em `app/build.gradle.kts`).
#
# Uso: tools/coverage/coverage_android.sh [diretório de saída]
#
# Os testes instrumentados têm coletor próprio
# (`coverage_android_instrumented.sh`), somado a este no relatório. Localmente o app compila com JDK 27; exporte
# `JAVA_HOME` antes se o `java` padrão for outro.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-coverage/android}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
cd "$root/apps/android"

./gradlew testDebugUnitTest createDebugUnitTestCoverageReport --no-daemon
cp app/build/reports/coverage/test/debug/report.xml "$out/android-unit.xml"
