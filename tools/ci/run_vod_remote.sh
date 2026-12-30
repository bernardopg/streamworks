#!/usr/bin/env bash
# Runner operacional do pipeline VOD.
#
# Log, run-state e eventos Telegram do VOD usam um namespace próprio. Desde a
# PIPE-04 o VOD também segura o lock global dos jobs pesados (o mesmo do daily
# e da full): o lock próprio recusa um segundo VOD, o global espera o job
# pesado em curso. A notificação final resume validação, cache, catálogo
# SQLite e snapshot atômico publicado.
#
# Uso:
#   run_vod_remote.sh                         # valida playlists/current/vod-normalized.m3u
#   run_vod_remote.sh --limit 1000            # repassa argumentos ao `streamworks vod`
#   run_vod_remote.sh --no-notify             # sem Telegram (debug)

set -euo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/load_env.sh"
streamworks_load_env "$ROOT"
# Ajustes salvos pela UI (config/runtime_settings.json) vencem o .env e
# valem a partir deste run, sem recriar o contêiner.
if RUNTIME_EXPORTS="$("${ROOT}/.venv/bin/python" "${ROOT}/src/runtime_settings.py" --export "${ROOT}/config" 2>/dev/null)"; then
  eval "$RUNTIME_EXPORTS"
fi

PIPELINE_TZ="${STREAMWORKS_PIPELINE_TZ:-America/Sao_Paulo}"
DISPLAY_TZ="${STREAMWORKS_DISPLAY_TZ:-$PIPELINE_TZ}"
now() {
  TZ="$PIPELINE_TZ" date "$@"
}

VENV="${ROOT}/.venv"
LOG_DIR="${ROOT}/logs"
DATE="$(now +%Y-%m-%d)"
RUN_UUID="${STREAMWORKS_RUN_ID:-$(python3 -c 'import uuid; print(uuid.uuid4())')}"
RUN_STAMP="$(now +%Y%m%d-%H%M%S)"
LOG_FILE="${LOG_DIR}/vod-runner-${RUN_STAMP}.log"
START_EPOCH="$(date +%s)"
STARTED_AT="$(now '+%Y-%m-%d %H:%M %Z')"
STARTED_AT_DISPLAY="$(TZ="$DISPLAY_TZ" date '+%Y-%m-%d %H:%M %Z')"
VOD_LOCK="${STREAMWORKS_VOD_LOCK:-/run/lock/streamworks-vod.lock}"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
VOD_LOCK_WAIT="${STREAMWORKS_VOD_LOCK_WAIT:-14400}"
NOTIFY="yes"
NOTIFY_SCRIPT="${ROOT}/tools/ci/notify_telegram.sh"
RUN_SLOT="${STREAMWORKS_RUN_SLOT:-manual}"
REQUESTED_BY="${STREAMWORKS_RUN_REQUESTED_BY:-scheduler}"
VOD_ARGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --no-notify)
      NOTIFY="no"
      shift
      ;;
    *)
      VOD_ARGS+=("$1")
      shift
      ;;
  esac
done

# AUD-47: formatador pt-BR único (src/iptv_number_format.py), achado pelo
# caminho do script como no telegram_bot.py.
NUMBER_FORMAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/src"

if [ -x "${VENV}/bin/python" ]; then
  PYTHON="${VENV}/bin/python"
else
  PYTHON="$(command -v python3 || true)"
fi
STATE_PY="$PYTHON"
run_state() {
  [ -n "$STATE_PY" ] || return 0
  "$STATE_PY" "$ROOT/tools/ci/run_state.py" --root "$ROOT" "$@" >/dev/null 2>&1 || true
}

notificar() {
  local event_type="$1"
  shift
  [ "$NOTIFY" = "yes" ] || return 0
  [ -x "$NOTIFY_SCRIPT" ] || return 0
  STREAMWORKS_TELEGRAM_EVENT_KEY="${RUN_UUID}:${event_type}" \
    "$NOTIFY_SCRIPT" "$@" || true
}

elapsed() {
  local end secs
  end="$(date +%s)"
  secs=$((end - START_EPOCH))
  printf '%dh%02dm' $((secs / 3600)) $(((secs % 3600) / 60))
}

write_footer() {
  local status="$1"
  echo "" | tee -a "$LOG_FILE"
  echo "==============================================" | tee -a "$LOG_FILE"
  echo "fim: $(now '+%Y-%m-%d %H:%M:%S %Z') | status: ${status} | duração: $(elapsed)" | tee -a "$LOG_FILE"
}

on_signal() {
  local signal_name="$1"
  echo "⚠️ pipeline VOD interrompido por ${signal_name}" | tee -a "$LOG_FILE"
  write_footer "interrupted"
  run_state finish --run-id "$RUN_UUID" --status interrupted --exit-code 143 \
    --duration "$(elapsed)" --reason "signal_${signal_name}"
  notificar interrupted --warn "Pipeline VOD interrompido" "Run: ${RUN_UUID}
Sinal: ${signal_name}
Duração: $(elapsed)
O snapshot anterior foi preservado."
  exit 143
}
trap 'on_signal TERM' TERM
trap 'on_signal INT' INT

mkdir -p "$LOG_DIR"

# Lock próprio: um segundo VOD é recusado imediatamente com telemetria própria.
exec 8>"$VOD_LOCK"
if ! flock -n 8; then
  SKIP_MESSAGE="pipeline VOD ignorado: outra validação VOD está ativa ($VOD_LOCK)"
  {
    echo "=============================================="
    echo "StreamWorks VOD Pipeline — ${DATE}"
    echo "início: $(now '+%Y-%m-%d %H:%M:%S %Z')"
    echo "$(now '+%F %T %Z') ${SKIP_MESSAGE}"
    echo "fim: $(now '+%Y-%m-%d %H:%M:%S %Z') | status: skipped_lock | duração: 0h00m"
  } | tee -a "$LOG_FILE"
  run_state start --run-id "$RUN_UUID" --kind vod --preset vod \
    --slot "$RUN_SLOT" --log "$LOG_FILE" --requested-by "$REQUESTED_BY"
  run_state finish --run-id "$RUN_UUID" --status skipped --exit-code 75 \
    --duration 0h00m --reason lock_busy
  notificar skipped-lock --warn "Pipeline VOD ignorado por lock" "$SKIP_MESSAGE"
  exit 75
fi

export STREAMWORKS_ROOT="$ROOT"
export PYTHONPATH="${ROOT}/src:${PYTHONPATH:-}"
export IPTV_RUN_TYPE="vod"
# AUD-04: a 2ª passagem do VOD não tem teto (padrão do código) e começa um
# minuto depois da última falha transitória da 1ª.
export IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP="${IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP:-60}"
# AUD-21: 3ª tentativa para o que seguiu transitório, 2 min depois da 2ª e
# com 15 min de orçamento; o timeout das retentativas segue o p95 do host.
export IPTV_ACTIVE_THIRD_PASS="${IPTV_ACTIVE_THIRD_PASS:-1}"
export IPTV_ACTIVE_THIRD_PASS_MIN_GAP="${IPTV_ACTIVE_THIRD_PASS_MIN_GAP:-120}"
export IPTV_ACTIVE_THIRD_PASS_BUDGET="${IPTV_ACTIVE_THIRD_PASS_BUDGET:-900}"
export STREAMWORKS_RUN_ID="$RUN_UUID"
export STREAMWORKS_RUN_KIND="vod"
export STREAMWORKS_RUN_PRESET="vod"
export STREAMWORKS_RUN_SLOT="$RUN_SLOT"
export STREAMWORKS_RUN_REQUESTED_BY="$REQUESTED_BY"

EGRESS_RAW="$(curl -sS --max-time 5 ifconfig.me 2>/dev/null || true)"
if [ -n "$EGRESS_RAW" ]; then
  STREAMWORKS_EGRESS_ID="${STREAMWORKS_EGRESS_ID:-sha256:$(printf '%s' "$EGRESS_RAW" | sha256sum | cut -c1-16)}"
else
  STREAMWORKS_EGRESS_ID="${STREAMWORKS_EGRESS_ID:-unknown}"
fi
export STREAMWORKS_EGRESS_ID

{
  echo "=============================================="
  echo "StreamWorks VOD Pipeline — ${DATE}"
  echo "preset: vod"
  echo "início: $(now '+%Y-%m-%d %H:%M:%S %Z')"
  echo "host:   $(hostname) ($(curl -s --max-time 5 ifconfig.me 2>/dev/null || echo '?'))"
  echo "=============================================="
} | tee -a "$LOG_FILE"

CONTEXT_FILE="$LOG_DIR/connection-${RUN_UUID}.json"
if [ -n "$STATE_PY" ]; then
  "$STATE_PY" "$ROOT/tools/ci/connection_context.py" --out "$CONTEXT_FILE" >/dev/null 2>&1 || true
fi
if [ -f "$CONTEXT_FILE" ] && [ -n "$STATE_PY" ]; then
  CONTEXT_LINE="$("$STATE_PY" -c 'import json,sys; print(json.load(sys.stdin).get("summary") or "")' <"$CONTEXT_FILE" 2>/dev/null || true)"
else
  CONTEXT_LINE=""
fi

run_state start --run-id "$RUN_UUID" --kind vod --preset vod \
  --slot "$RUN_SLOT" --log "$LOG_FILE" --requested-by "$REQUESTED_BY" \
  ${CONTEXT_FILE:+--context-file "$CONTEXT_FILE"}

# Lock global dos jobs pesados (PIPE-04): daily, full e VOD nunca rodam juntos.
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/heavy_lock.sh"
# Chamada por heavy_lock_acquire antes de esperar.
# shellcheck disable=SC2329
vod_waiting_lock() {
  run_state lock-wait --run-id "$RUN_UUID" --holder "$1"
  echo "$(now '+%F %T %Z') aguardando o lock dos jobs pesados ($1)" | tee -a "$LOG_FILE"
  notificar waiting-lock --info "Pipeline VOD aguardando lock" "Run: ${RUN_UUID}
Lock registrado por: $1
Espera máxima: ${VOD_LOCK_WAIT}s"
}
exec 9>"$PIPELINE_LOCK"
if ! heavy_lock_acquire 9 "$PIPELINE_LOCK" "$VOD_LOCK_WAIT" vod "$RUN_UUID" vod_waiting_lock; then
  SKIP_MESSAGE="pipeline VOD não iniciou: ${PIPELINE_LOCK} ocupado por mais de ${VOD_LOCK_WAIT}s (registrado por ${HEAVY_LOCK_HOLDER})"
  echo "$(now '+%F %T %Z') ${SKIP_MESSAGE}" | tee -a "$LOG_FILE"
  write_footer "skipped_lock"
  run_state finish --run-id "$RUN_UUID" --status skipped --exit-code 75 \
    --duration "$(elapsed)" --reason lock_timeout
  notificar skipped-lock --warn "Pipeline VOD adiado por lock" "$SKIP_MESSAGE"
  exit 75
fi
if [ "$HEAVY_LOCK_WAITED" -gt 0 ]; then
  run_state lock-wait --run-id "$RUN_UUID" --waited "$HEAVY_LOCK_WAITED"
fi

notificar started --info "Pipeline VOD iniciado" "Run: ${RUN_UUID}
Data de referência: ${DATE} (${PIPELINE_TZ})
Início: ${STARTED_AT} / ${STARTED_AT_DISPLAY}
Entrada: playlists/current/vod-normalized.m3u${CONTEXT_LINE:+
${CONTEXT_LINE}}
Lock global dos jobs pesados: ${PIPELINE_LOCK}
Você será avisado ao concluir."

PIPELINE_STATUS="ok"
ERROR_DETAIL=""

echo "" | tee -a "$LOG_FILE"
# Daily só linear (IPTV_DAILY_VOD=0): o merge do daily deixa o VOD em
# current/vod-merged.m3u e este job o normaliza antes de validar. Se o arquivo
# não for mais novo que o inventário, o inventário vigente segue valendo.
CURRENT_PLAYLISTS="${ROOT}/playlists/current"
if [ -f "$ROOT/config/sources-vod.txt" ] && grep -Eq '^[[:space:]]*[^#[:space:]].*\|[[:space:]]*[^|[:space:]]' "$ROOT/config/sources-vod.txt"; then
  if ! "$PYTHON" "$ROOT/streamworks" cli sources fetch-vod >>"$LOG_FILE" 2>&1; then
    PIPELINE_STATUS="failed"
    ERROR_DETAIL="Coleta semanal incompleta; publicação anterior preservada"
    echo "$ERROR_DETAIL" | tee -a "$LOG_FILE"
  fi
elif [ -f "${CURRENT_PLAYLISTS}/vod-merged.m3u" ] &&
  [ "${CURRENT_PLAYLISTS}/vod-merged.m3u" -nt "${CURRENT_PLAYLISTS}/vod-normalized.m3u" ]; then
  echo "── [vod-normalize] $(now '+%H:%M:%S') ──" | tee -a "$LOG_FILE"
  if ! "$PYTHON" "$ROOT/streamworks" cli normalize --vod-only >>"$LOG_FILE" 2>&1; then
    echo "⚠️ normalize do VOD falhou; segue com o inventário anterior" | tee -a "$LOG_FILE"
  fi
fi

echo "── [vod] $(now '+%H:%M:%S') ──" | tee -a "$LOG_FILE"
if [ "$PIPELINE_STATUS" = "failed" ]; then
  echo "Validação cancelada" | tee -a "$LOG_FILE"
elif "$PYTHON" "$ROOT/streamworks" cli vod "${VOD_ARGS[@]}" >>"$LOG_FILE" 2>&1; then
  echo "✅ vod concluído" | tee -a "$LOG_FILE"
else
  RC=$?
  echo "❌ vod FALHOU (exit ${RC})" | tee -a "$LOG_FILE"
  PIPELINE_STATUS="failed"
  ERROR_DETAIL="Etapa 'vod' falhou (exit ${RC}). Veja o log anexo."
fi

if [ "$PIPELINE_STATUS" = "ok" ]; then
  # AUD-19: funil de URLs e títulos distintos do run. Falha aqui só avisa.
  if ! "$PYTHON" "$ROOT/src/run_funnel.py" "$RUN_UUID" --data-dir "$ROOT/data" \
    --vod-db "${CURRENT_PLAYLISTS}/vod.db" >>"$LOG_FILE" 2>&1; then
    echo "⚠️ funil do VOD não gerado" | tee -a "$LOG_FILE"
  fi
fi

REPORT_TODAY="${ROOT}/data/vod-reports/${DATE}"
VOD_REPORT="${REPORT_TODAY}/validation.json"
if [ ! -f "$VOD_REPORT" ]; then
  # O relatório do pipeline segue a data UTC do run; perto da meia-noite ela
  # pode diferir da data operacional local. Como o lock VOD impede concorrência,
  # o relatório mais recente é seguro neste ponto.
  VOD_REPORT="$(find "${ROOT}/data/vod-reports" -mindepth 2 -maxdepth 2 \
    -name validation.json -type f -printf '%T@ %p\n' 2>/dev/null \
    | sort -nr | head -n 1 | cut -d' ' -f2- || true)"
fi

DURATION="$(elapsed)"
LOG_SIZE="$(du -h "$LOG_FILE" | cut -f1)"
write_footer "$PIPELINE_STATUS"

if [ "$PIPELINE_STATUS" = "ok" ]; then
  RUN_TERMINAL_STATUS="completed"
  RUN_EXIT_CODE=0
else
  RUN_TERMINAL_STATUS="failed"
  RUN_EXIT_CODE=1
fi
run_state finish --run-id "$RUN_UUID" --status "$RUN_TERMINAL_STATUS" \
  --exit-code "$RUN_EXIT_CODE" --duration "$DURATION" ${VOD_REPORT:+--report "$VOD_REPORT"}

if [ "$PIPELINE_STATUS" = "ok" ]; then
  VOD_SUMMARY=""
  if [ -n "$VOD_REPORT" ] && [ -f "$VOD_REPORT" ]; then
    VOD_SUMMARY="$({ "$PYTHON" - "$VOD_REPORT" "$NUMBER_FORMAT_DIR" <<'PY'
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[2])
from iptv_number_format import fmt_int, fmt_num, fmt_pct

try:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError) as exc:
    print(f"Relatório indisponível: {exc}")
    raise SystemExit(0)

def integer(*values: object) -> int:
    for value in values:
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
    return 0

def count(*values: object) -> str:
    # AUD-47: milhar com ponto (73.475), não o separador inglês de ``:,``.
    return fmt_int(integer(*values))

def rate(value: object) -> str:
    return fmt_pct(value) if isinstance(value, (int, float)) else "?"

database = report.get("database") if isinstance(report.get("database"), dict) else {}
snapshot = report.get("snapshot") if isinstance(report.get("snapshot"), dict) else {}
gate = report.get("publish_gate") if isinstance(report.get("publish_gate"), dict) else {}
# AUD-29: a trava compara títulos; URLs só quando não há contagem de títulos.
label, key = {"movies": ("filmes", "movies"), "series": ("séries", "series")}.get(
    str(gate.get("metric")), ("endereços", "total")
)
lines = []
if gate.get("held"):
    lines += [
        f"⚠️ Publicação retida: queda de {fmt_num(gate.get('drop_pct'))}% em {label} "
        f"({count(gate.get(f'current_{key}'))} contra {count(gate.get(f'previous_{key}'))} "
        f"no ar, limite {fmt_num(gate.get('max_drop_pct'))}%).",
        "O Cinema segue com o snapshot anterior. Aguarde a recuperação ou libere manualmente.",
        "",
    ]
elif gate.get("reason") == "confirmed_drop":
    lines += [
        f"⚠️ Queda confirmada em dois runs (-{fmt_num(gate.get('drop_pct'))}%): "
        "geração nova publicada.",
        "",
    ]
if gate.get("warning"):
    lines += [
        f"⚠️ Menos cópias por título: {fmt_num(gate.get('url_drop_pct'))}% dos "
        "endereços saíram. Nenhuma retenção por isso.",
        "",
    ]
lines += [
    f"🎬 Filmes: {count(database.get('movies'))}",
    f"📺 Séries: {count(database.get('series'))}",
    f"🧩 Episódios: {count(database.get('episodes'))}",
]
# "🎙️ Programas: 0" saía em 9 de 10 envios; a linha só aparece com gravações.
if integer(database.get("recordings")) > 0:
    lines.append(f"🎙️ Programas: {count(database.get('recordings'))}")
lines += [
    f"📦 Publicados: {count(database.get('total'), report.get('valid'))}",
    f"🔎 Testadas agora: {count(report.get('fresh_tested'))} "
    f"de {count(report.get('total_checked'))}",
    f"💾 Cache: {count(report.get('cache_hits'))} resultados; "
    f"{count(report.get('cached_valid'))} válidos",
    f"📊 Taxa em testes atuais: {rate(report.get('fresh_success_rate'))}",
    f"📈 Taxa incluindo cache: {rate(report.get('tested_success_rate'))}",
]
if report.get("domain_sampling"):
    lines.append(f"🔬 Por amostragem, sem teste individual: {count(report.get('assumed_available'))}")
if integer(report.get("carried_over")) > 0:
    lines.append(f"♻️ Mantidas de origens ausentes: {count(report.get('carried_over'))}")
if snapshot.get("snapshot"):
    lines.append(f"🗂️ Snapshot: {snapshot['snapshot']}")
if database.get("schema_version"):
    lines.append(f"🧱 Catálogo SQLite: schema v{database['schema_version']}")
print("\n".join(lines))
PY
} 2>/dev/null || true)"
  fi
  VOD_TITLE="Pipeline VOD publicado"
  VOD_MODE="--success"
  if [ -n "$VOD_REPORT" ] && [ -f "$VOD_REPORT" ] && "$PYTHON" - "$VOD_REPORT" <<'PY'
import json
import sys
from pathlib import Path

try:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    raise SystemExit(1)
gate = report.get("publish_gate")
raise SystemExit(0 if isinstance(gate, dict) and gate.get("held") else 1)
PY
  then
    VOD_TITLE="Pipeline VOD retido: catálogo anterior mantido"
    VOD_MODE="--warn"
  fi
  notificar completed "$VOD_MODE" "$VOD_TITLE" "🆔 Run: ${RUN_UUID}
⏱️ Duração: ${DURATION}
${VOD_SUMMARY}
📄 Log: ${LOG_FILE} (${LOG_SIZE})"
else
  notificar failed --error "Pipeline VOD falhou" "🆔 Run: ${RUN_UUID}
⏱️ Duração: ${DURATION}

${ERROR_DETAIL}
O snapshot anterior foi preservado. Veja o log completo."
  LOG_BYTES="$(stat -c%s "$LOG_FILE" 2>/dev/null || echo 0)"
  if [ "$LOG_BYTES" -lt 10485760 ]; then
    notificar diagnostic-log --file "$LOG_FILE" || true
  fi
fi

[ "$PIPELINE_STATUS" = "ok" ]
