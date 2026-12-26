#!/usr/bin/env bash
# Inicializa o AVD e só libera os testes quando o framework Android está útil.
# `sys.boot_completed=1` sozinho pode aparecer com system_server incompleto.

set -euo pipefail

log_file="${1:-emulator.log}"
max_attempts="${STREAMWORKS_EMULATOR_BOOT_ATTEMPTS:-2}"
boot_timeout="${STREAMWORKS_EMULATOR_BOOT_TIMEOUT:-600}"

# Invocada pelo bash filho do `timeout` depois de ser exportada.
# shellcheck disable=SC2329,SC2317
framework_ready() {
  [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ] &&
    grep -q "found" <<<"$(adb shell service check package 2>/dev/null)" &&
    grep -q "found" <<<"$(adb shell service check activity 2>/dev/null)" &&
    adb shell pm path android >/dev/null 2>&1
}
export -f framework_ready

cleanup_emulator() {
  adb emu kill >/dev/null 2>&1 || true
  if [ -n "${emulator_pid:-}" ]; then
    kill "$emulator_pid" >/dev/null 2>&1 || true
    wait "$emulator_pid" 2>/dev/null || true
  fi
  adb kill-server >/dev/null 2>&1 || true
}

memory=1536
if [[ -n "${2:-}" ]]; then
  adb version
  emulator -version
  device=()
  if [[ "$2" == *";android-tv;"* ]]; then
    memory=1024
    device=(--device tv_720p)
  fi
  echo no | avdmanager create avd --force --name streamworks-ci --package "$2" "${device[@]}"
fi

trap cleanup_emulator EXIT

# Sem KVM o emulador cai em TCG, onde o system_server perde package/activity
# de forma recorrente — é por isso que o job nasceu manual e não bloqueante.
# Com /dev/kvm exposto ao container o boot é acelerado e estável, então a
# escolha é feita aqui, uma vez, em vez de duplicar o job.
accel_args=(-no-accel)
if emulator -accel-check >/dev/null 2>&1; then
  accel_args=(-accel on)
fi
printf '=== emulator accel: %s ===\n' "${accel_args[*]}" >> "$log_file"

for attempt in $(seq 1 "$max_attempts"); do
  printf '=== emulator boot attempt %s/%s ===\n' "$attempt" "$max_attempts" >> "$log_file"
  emulator -avd streamworks-ci -no-window -no-audio -no-boot-anim \
    -no-snapshot "${accel_args[@]}" -no-metrics -memory "$memory" -cores 2 \
    -gpu swiftshader_indirect >> "$log_file" 2>&1 &
  emulator_pid=$!

  if timeout 180 adb wait-for-device &&
    timeout "$boot_timeout" bash -c \
      'until framework_ready; do sleep 3; done' framework-ready; then
    trap - EXIT
    exit 0
  fi

  echo "Android framework unavailable after attempt $attempt" >&2
  cleanup_emulator
  emulator_pid=""
done

echo "Android emulator failed to expose package/activity services" >&2
exit 1
