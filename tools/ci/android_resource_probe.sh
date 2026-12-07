#!/usr/bin/env bash
# Mede memória, rede e bateria do cliente Android em um dispositivo real.
#
# O checklist físico da v1.2.1 cobriu comportamento (catálogo offline, rotação,
# background, PiP, perda de rede, HLS/DASH/MPEG-TS) mas não registrou consumo.
# Este script fecha essa lacuna com números reproduzíveis, sem imprimir URL,
# token ou conteúdo do usuário.
#
# Uso:
#   tools/ci/android_resource_probe.sh [segundos] [saida.json]
#
# Requer um dispositivo autorizado em `adb devices` (emulador serve para
# memória e rede; bateria só tem significado em hardware).

set -euo pipefail

# Release por padrão (bateria e memória só valem nele); o debug é
# com.streamworks.android.debug.
PKG="${STREAMWORKS_APP_ID:-com.streamworks.android}"
duration="${1:-300}"
out="${2:-android_resource_probe.json}"

adb wait-for-device
serial="$(adb get-serialno)"
model="$(adb shell getprop ro.product.model | tr -d '\r')"
sdk="$(adb shell getprop ro.build.version.sdk | tr -d '\r')"
is_emulator="$(adb shell getprop ro.kernel.qemu | tr -d '\r')"
[ -n "$is_emulator" ] || is_emulator=0

if ! adb shell pm path "$PKG" >/dev/null 2>&1; then
  echo "pacote $PKG não instalado em $serial" >&2
  exit 2
fi

# `dumpsys meminfo` sozinho mede um instante; o pico exige amostragem.
pss_peak=0
pss_sum=0
samples=0

reset_counters() {
  adb shell dumpsys batterystats --reset >/dev/null 2>&1 || true
  adb shell cmd stats clear-puller-cache >/dev/null 2>&1 || true
}

# Com o cabo ligado o framework considera o aparelho "on charger" e zera o
# drain: `Computed drain: 0` e nenhuma linha por UID. `battery unplug` desfaz
# só a percepção do framework, sem cortar a carga nem o adb. O `reset` no trap
# é obrigatório, senão o aparelho fica achando que está na bateria.
replug_battery() {
  adb shell dumpsys battery reset >/dev/null 2>&1 || true
}

unplug_battery() {
  if adb shell dumpsys battery unplug >/dev/null 2>&1; then
    trap replug_battery EXIT INT TERM
    return 0
  fi
  return 1
}

sample_pss() {
  adb shell dumpsys meminfo "$PKG" 2>/dev/null |
    awk '/TOTAL PSS:/ { print $3; exit } /^ *TOTAL/ { print $2; exit }' |
    tr -d '\r'
}

# `userId=` sumiu do dumpsys nas versões recentes; hoje o campo é `appId=`.
uid="$(adb shell dumpsys package "$PKG" |
  awk -F= '/appId=|userId=/ { print $2; exit }' | tr -d '\r ')"

net_bytes() {
  # /proc/net/xt_qtaguid saiu do kernel Android; a contabilidade por UID agora
  # só existe via netstats. Sem o UID, devolve vazio em vez de falhar.
  if [ -z "${1:-}" ]; then
    return 0
  fi
  adb shell dumpsys netstats detail 2>/dev/null |
    awk -v uid="uid=$1" '
      $0 ~ uid { active = 1; next }
      active && /rb=/ {
        for (i = 1; i <= NF; i++) {
          if ($i ~ /^rb=/) { sub("rb=", "", $i); rx += $i }
          if ($i ~ /^tb=/) { sub("tb=", "", $i); tx += $i }
        }
      }
      /^  ident=/ { active = 0 }
      END { print rx + tx }' |
    tr -d '\r'
}

battery_unplugged=false
if unplug_battery; then
  battery_unplugged=true
fi

reset_counters
adb shell am force-stop "$PKG"
adb shell am start -W -n "$PKG/.MainActivity" >/dev/null

net_start="$(net_bytes "$uid")"
started="$(date +%s)"
while [ "$(( $(date +%s) - started ))" -lt "$duration" ]; do
  pss="$(sample_pss || true)"
  if [ -n "${pss:-}" ]; then
    samples=$((samples + 1))
    pss_sum=$((pss_sum + pss))
    if [ "$pss" -gt "$pss_peak" ]; then
      pss_peak="$pss"
    fi
  fi
  sleep 10
done
net_end="$(net_bytes "$uid")"

pss_avg=0
if [ "$samples" -gt 0 ]; then
  pss_avg=$((pss_sum / samples))
fi

net_delta=""
if [ -n "${net_start:-}" ] && [ -n "${net_end:-}" ]; then
  net_delta=$((net_end - net_start))
fi

# `batterystats` nomeia o app por `u0a<appId-10000>`, não pelo appId cru, e a
# estimativa só aparece dentro de "Estimated power use (mAh)".
battery_uid="$uid"
if [ -n "${uid:-}" ] && [ "$uid" -ge 10000 ] 2>/dev/null; then
  battery_uid="u0a$((uid - 10000))"
fi
battery_mah="$(adb shell dumpsys batterystats "$PKG" 2>/dev/null |
  awk -v uid="$battery_uid" '
    /Estimated power use \(mAh\)/ { active = 1; next }
    # Fora da seção de estimativa o mesmo `u0a<n>:` reaparece como cabeçalho do
    # bloco de detalhes, sem valor nenhum; parar antes evita capturar vazio.
    active && /CPU scaling:/ { exit }
    active {
      for (i = 1; i <= NF; i++) {
        if ($i == uid ":") { print $(i + 1); exit }
      }
    }' | tr -d '\r')"
replug_battery
trap - EXIT INT TERM

python3 - "$out" <<PY
import json, sys, datetime
data = {
    "schema": "streamworks-android-resource-probe/v1",
    "measured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "device": {
        "model": """$model""".strip(),
        "sdk": """$sdk""".strip(),
        "emulator": """$is_emulator""".strip() not in ("", "0"),
    },
    "duration_s": int("$duration"),
    "samples": int("$samples"),
    "pss_peak_kb": int("$pss_peak"),
    "pss_avg_kb": int("$pss_avg"),
    "net_bytes": int("$net_delta") if "$net_delta" else None,
    "battery_unplugged": "$battery_unplugged" == "true",
    "battery_mah": """$battery_mah""".strip() or None,
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(data, fh, indent=2, ensure_ascii=False)
    fh.write("\n")
print(json.dumps(data, ensure_ascii=False))
PY
