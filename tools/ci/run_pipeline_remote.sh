#!/usr/bin/env bash
# Orquestrador do pipeline StreamWorks para execução na DigitalOcean.
#
# Roda o fluxo completo (daily: discover→fetch→merge→normalize→validate→
# profiles→dashboard→archive) usando o preset overnight, captura métricas e
# notifica via Telegram no fim (sucesso ou erro).
#
# Uso:
#   run_pipeline_remote.sh                 # preset overnight (padrão)
#   run_pipeline_remote.sh --preset fast   # outro preset
#   run_pipeline_remote.sh --no-notify     # sem Telegram (debug)
#
# Variáveis de ambiente (lidas de /opt/streamworks/.env):
#   STREAMWORKS_PIPELINE_PRESET  sweet-full | sweet-daily | overnight | ... (default: sweet-full)
#   TELEGRAM_BOT_TOKEN           token do bot
#   TELEGRAM_CHAT_ID             chat id de destino

set -euo pipefail

# ── Configuração ────────────────────────────────────────────────────────────
ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"

# Carrega a configuração antes de calcular fuso, data e preset. Assim o
# arquivo privado pode ajustar a operação sem alterar o script versionado.
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/load_env.sh"
streamworks_load_env "$ROOT"
# Ajustes salvos pela UI (config/runtime_settings.json) vencem o .env e
# valem a partir deste run, sem recriar o contêiner.
if RUNTIME_EXPORTS="$("${ROOT}/.venv/bin/python" "${ROOT}/src/runtime_settings.py" --export "${ROOT}/config" 2>/dev/null)"; then
  eval "$RUNTIME_EXPORTS"
fi

# Um único fuso operacional governa cron, data dos relatórios e mensagens.
PIPELINE_TZ="${STREAMWORKS_PIPELINE_TZ:-America/Sao_Paulo}"
DISPLAY_TZ="${STREAMWORKS_DISPLAY_TZ:-$PIPELINE_TZ}"
now() {
  TZ="$PIPELINE_TZ" date "$@"
}

VENV="${ROOT}/.venv"
LOG_DIR="${ROOT}/logs"
DATE="$(now +%Y-%m-%d)"
LOG_FILE="${LOG_DIR}/pipeline-${DATE}.log"
START_EPOCH="$(date +%s)"
STARTED_AT="$(now '+%Y-%m-%d %H:%M %Z')"
STARTED_AT_DISPLAY="$(TZ="$DISPLAY_TZ" date '+%Y-%m-%d %H:%M %Z')"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"

PRESET="${STREAMWORKS_PIPELINE_PRESET:-sweet-full}"
NOTIFY="yes"
NOTIFY_SCRIPT="${ROOT}/tools/ci/notify_telegram.sh"
RUN_UUID="${STREAMWORKS_RUN_ID:-$(python3 -c 'import uuid; print(uuid.uuid4())')}"
# O estado estruturado nunca pode derrubar a execução: se o venv ainda não foi
# criado, cai para o interpretador do sistema e, no limite, apenas não registra.
if [ -x "${VENV}/bin/python" ]; then
  STATE_PY="${VENV}/bin/python"
else
  STATE_PY="$(command -v python3 || true)"
fi
run_state() {
  [ -n "$STATE_PY" ] || return 0
  "$STATE_PY" "$ROOT/tools/ci/run_state.py" --root "$ROOT" "$@" >/dev/null 2>&1 || true
}
RUN_SLOT="${STREAMWORKS_RUN_SLOT:-manual}"
REQUESTED_BY="${STREAMWORKS_RUN_REQUESTED_BY:-scheduler}"
EGRESS_RAW="$(curl -sS --max-time 5 ifconfig.me 2>/dev/null || true)"
if [ -n "$EGRESS_RAW" ]; then
  STREAMWORKS_EGRESS_ID="${STREAMWORKS_EGRESS_ID:-sha256:$(printf '%s' "$EGRESS_RAW" | sha256sum | cut -c1-16)}"
else
  STREAMWORKS_EGRESS_ID="${STREAMWORKS_EGRESS_ID:-unknown}"
fi

# Parse de argumentos
while [ $# -gt 0 ]; do
  case "$1" in
    --preset) PRESET="$2"; shift 2;;
    --no-notify) NOTIFY="no"; shift;;
    *) echo "argumento desconhecido: $1" >&2; exit 2;;
  esac
done

mkdir -p "$LOG_DIR"

# O mesmo lock é usado pela validação exaustiva e pelo VOD (lock global dos
# jobs pesados, PIPE-04). Execuções de cron, bot e manuais nunca podem
# disputar o cache SQLite nem publicar playlists ao mesmo tempo. O daily espera
# até STREAMWORKS_DAILY_LOCK_WAIT segundos (padrão 6 h, abaixo), com aviso no
# Telegram e na aba Operações.
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/heavy_lock.sh"
# Chamada por heavy_lock_acquire antes de esperar.
# shellcheck disable=SC2329
daily_waiting_lock() {
  run_state start --run-id "$RUN_UUID" --kind daily --preset "$PRESET" \
    --slot "$RUN_SLOT" --log "$LOG_FILE" --requested-by "$REQUESTED_BY"
  run_state lock-wait --run-id "$RUN_UUID" --holder "$1"
  echo "$(now '+%F %T %Z') aguardando o lock dos jobs pesados ($1)" | tee -a "$LOG_FILE"
  if [ "$NOTIFY" = "yes" ] && [ -x "$NOTIFY_SCRIPT" ]; then
    STREAMWORKS_TELEGRAM_EVENT_KEY="${RUN_UUID}:waiting-lock" \
      "$NOTIFY_SCRIPT" --info "Pipeline diário aguardando lock" \
      "Run: ${RUN_UUID}
Lock registrado por: $1
Espera máxima: ${STREAMWORKS_DAILY_LOCK_WAIT}s" || true
  fi
}
# AUD-11: o daily espera o lock em vez de sair na hora. Com espera 0, uma full
# ou um VOD que passasse das 04:00 custava um dia de frescor (run 3194aa95 de
# 2026-12-04 terminou skipped/lock_busy). 6 h cobrem a full e o VOD mais
# longos medidos (7h16 e 6h46 começam ao meio-dia; o que segura o lock às
# 04:00 é um run pedido à mão). 0 volta ao comportamento antigo.
STREAMWORKS_DAILY_LOCK_WAIT="${STREAMWORKS_DAILY_LOCK_WAIT:-21600}"
exec 9>"$PIPELINE_LOCK"
if ! heavy_lock_acquire 9 "$PIPELINE_LOCK" "${STREAMWORKS_DAILY_LOCK_WAIT}" \
  daily "$RUN_UUID" daily_waiting_lock; then
  SKIP_MESSAGE="pipeline ignorado: outra execução está ativa ($PIPELINE_LOCK; registrado por ${HEAVY_LOCK_HOLDER})"
  {
    echo "=============================================="
    echo "StreamWorks Pipeline — ${DATE}"
    echo "início: $(now '+%Y-%m-%d %H:%M:%S %Z')"
    echo "$(now '+%F %T %Z') ${SKIP_MESSAGE}"
    echo "fim: $(now '+%Y-%m-%d %H:%M:%S %Z') | status: skipped_lock | duração: 0h00m"
  } | tee -a "$LOG_FILE"
  run_state start --run-id "$RUN_UUID" --kind daily --preset "$PRESET" \
    --slot "$RUN_SLOT" --log "$LOG_FILE" --requested-by "$REQUESTED_BY"
  SKIP_REASON="lock_busy"
  if [ "${STREAMWORKS_DAILY_LOCK_WAIT}" -gt 0 ]; then
    SKIP_REASON="lock_timeout"
  fi
  run_state finish --run-id "$RUN_UUID" --status skipped --exit-code 75 \
    --duration 0h00m --reason "$SKIP_REASON"
  if [ "$NOTIFY" = "yes" ] && [ -x "$NOTIFY_SCRIPT" ]; then
    STREAMWORKS_TELEGRAM_EVENT_KEY="${RUN_UUID}:skipped-lock" \
      "$NOTIFY_SCRIPT" --warn "Pipeline diário ignorado por lock" "$SKIP_MESSAGE" || true
  fi
  exit 75
fi

# Shell + Python do venv
export STREAMWORKS_ROOT="$ROOT"
export PYTHONPATH="${ROOT}/src:${PYTHONPATH:-}"
export IPTV_RUN_TYPE="daily"
export STREAMWORKS_RUN_ID="$RUN_UUID"
export STREAMWORKS_RUN_KIND="daily"
export STREAMWORKS_RUN_PRESET="$PRESET"
export STREAMWORKS_RUN_SLOT="$RUN_SLOT"
export STREAMWORKS_RUN_REQUESTED_BY="$REQUESTED_BY"
export STREAMWORKS_EGRESS_ID
# Mesmo perfil de validação do full para daily e disparos manuais. Em
# 2026-09-23 o daily (sweet-daily, cache de inválidos por 3 dias, circuit
# breaker) publicou 10.884 streams em 2h25 de validação; o full (sweet-full,
# sem negativos reaproveitados) publicou 18.208 em 2h05. O cofre de streams
# (IPTV_STREAM_VAULT) passou a tirar da bateia a terra comprovada, então não é
# mais preciso reaproveitar negativo de 3 dias nem pular host no meio do run.
# Cada valor continua sobrescrevível pelo .env.
if [ "$PRESET" = "sweet-full" ]; then
  export IPTV_HTTP_MAX_CONNECTIONS="${IPTV_HTTP_MAX_CONNECTIONS:-56}"
  export IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS="${IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS:-64}"
  export IPTV_HTTP_PREFLIGHT_BATCH_SIZE="${IPTV_HTTP_PREFLIGHT_BATCH_SIZE:-4000}"
  export IPTV_CACHE_REUSE_INVALID="${IPTV_CACHE_REUSE_INVALID:-0}"
  export IPTV_HOST_CIRCUIT_BREAKER="${IPTV_HOST_CIRCUIT_BREAKER_DAILY:-1}"
  export IPTV_HOST_PREFILTER="${IPTV_HOST_PREFILTER_DAILY:-0}"
  export IPTV_ACTIVE_DEFERRED_RETRIES="${IPTV_ACTIVE_DEFERRED_RETRIES:-1}"
  export IPTV_ACTIVE_FIRST_PASS_TIMEOUT="${IPTV_ACTIVE_FIRST_PASS_TIMEOUT:-8}"
  export IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT="${IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT:-24}"
  # AUD-04: toda transitória ganha a 2ª passagem (0 = sem teto), um minuto
  # depois da última falha da 1ª, para não repetir a mesma rajada.
  export IPTV_ACTIVE_DEFERRED_RETRY_LIMIT="${STREAMWORKS_DAILY_DEFERRED_RETRY_LIMIT:-0}"
  export IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP="${IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP:-60}"
  # AUD-21: 3ª tentativa para o que seguiu transitório, 2 min depois da 2ª e
  # com 15 min de orçamento; o timeout das retentativas segue o p95 do host.
  export IPTV_ACTIVE_THIRD_PASS="${IPTV_ACTIVE_THIRD_PASS:-1}"
  export IPTV_ACTIVE_THIRD_PASS_MIN_GAP="${IPTV_ACTIVE_THIRD_PASS_MIN_GAP:-120}"
  export IPTV_ACTIVE_THIRD_PASS_BUDGET="${IPTV_ACTIVE_THIRD_PASS_BUDGET:-900}"
fi
PYTHON="${VENV}/bin/python"
# AUD-47: números das mensagens do Telegram no formato pt-BR (73.475, 98,2%)
# pelo formatador único de src/iptv_number_format.py. O caminho segue o do
# script, não o ROOT, como o sys.path do telegram_bot.py.
NUMBER_FORMAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/src"
notificar() {
  local event_type="$1"
  shift
  [ "$NOTIFY" = "yes" ] || return 0
  [ -x "$NOTIFY_SCRIPT" ] || return 0
  STREAMWORKS_TELEGRAM_EVENT_KEY="${RUN_UUID}:${event_type}" \
    "$NOTIFY_SCRIPT" "$@" || true
}

elapsed() {
  local end
  end="$(date +%s)"
  local secs=$((end - START_EPOCH))
  printf '%dh%02dm' $((secs / 3600)) $(((secs % 3600) / 60))
}

# ── Header do log ───────────────────────────────────────────────────────────
{
  echo "=============================================="
  echo "StreamWorks Pipeline — ${DATE}"
  echo "preset: ${PRESET}"
  echo "início: $(now '+%Y-%m-%d %H:%M:%S %Z')"
  echo "host:   $(hostname) ($(curl -s --max-time 5 ifconfig.me 2>/dev/null || echo '?'))"
  echo "=============================================="
} | tee -a "$LOG_FILE"

# Contexto de conexão (VPN/egress/DNS/proxy) do início do run — vai para o
# run-state (aba Operações + benchmarks) e para a notificação de início.
CONTEXT_FILE="$LOG_DIR/connection-${RUN_UUID}.json"
"$STATE_PY" "$ROOT/tools/ci/connection_context.py" --out "$CONTEXT_FILE" >/dev/null 2>&1 || true
if [ -f "$CONTEXT_FILE" ]; then
  CONTEXT_LINE="$("$STATE_PY" -c 'import json,sys; print(json.load(sys.stdin).get("summary") or "")' <"$CONTEXT_FILE" 2>/dev/null || true)"
else
  CONTEXT_LINE=""
fi

run_state start --run-id "$RUN_UUID" --kind daily --preset "$PRESET" \
  --slot "$RUN_SLOT" --log "$LOG_FILE" --requested-by "$REQUESTED_BY" \
  ${CONTEXT_FILE:+--context-file "$CONTEXT_FILE"}
if [ "$HEAVY_LOCK_WAITED" -gt 0 ]; then
  run_state lock-wait --run-id "$RUN_UUID" --waited "$HEAVY_LOCK_WAITED"
fi

# Com fusos iguais (padrão do Docker local) a hora dupla só repetia o valor.
STARTED_LABEL="$STARTED_AT"
[ "$STARTED_AT" = "$STARTED_AT_DISPLAY" ] || STARTED_LABEL="${STARTED_AT} / ${STARTED_AT_DISPLAY}"
notificar started --info "Pipeline diário iniciado" "Run: ${RUN_UUID}
Data de referência: ${DATE} (${PIPELINE_TZ})
Início: ${STARTED_LABEL}
Preset: ${PRESET}${CONTEXT_LINE:+
${CONTEXT_LINE}}
Progresso a cada 10 min; /status a qualquer momento."

# ── Execução do pipeline ────────────────────────────────────────────────────
PIPELINE_STATUS="ok"
ERROR_DETAIL=""
# Saída do daily quando a trava de queda segura a publicação (iptv_ops.py).
PUBLICATION_HELD_EXIT=3

run_stage() {
  local stage_name="$1"; shift
  local stage_start
  stage_start="$(date +%s)"
  echo "" | tee -a "$LOG_FILE"
  echo "── [${stage_name}] $(now '+%H:%M:%S') ──" | tee -a "$LOG_FILE"
  if "$@" >>"$LOG_FILE" 2>&1; then
    local stage_end
    stage_end="$(date +%s)"
    local dur=$((stage_end - stage_start))
    echo "✅ ${stage_name} concluído em ${dur}s" | tee -a "$LOG_FILE"
  else
    local rc=$?
    # AUD-52: o daily terminou, mas a trava de queda segurou a publicação
    # (exit 3 do ``streamworks cli daily``); o run não falhou.
    if [ "$stage_name" = "daily" ] && [ "$rc" -eq "$PUBLICATION_HELD_EXIT" ]; then
      echo "⏸️ ${stage_name}: publicação segurada pela trava de queda (exit ${rc})" | tee -a "$LOG_FILE"
      PIPELINE_STATUS="held"
      return $rc
    fi
    echo "❌ ${stage_name} FALHOU (exit ${rc})" | tee -a "$LOG_FILE"
    PIPELINE_STATUS="failed"
    if [ -n "$ERROR_DETAIL" ]; then
      ERROR_DETAIL="${ERROR_DETAIL}
Etapa '${stage_name}' também falhou (exit ${rc})."
    else
      ERROR_DETAIL="Etapa '${stage_name}' falhou (exit ${rc}). Veja o log anexo."
    fi
    return $rc
  fi
}

# Um único ``daily`` mantém fetch, merge, normalize, validate, perfis e
# dashboard no mesmo run_id e publica snapshot/current.json atomicamente. Os
# estágios separados não conseguiam produzir essa geração consistente.
# Só a rodada agendada da meia-noite (slot daily-00) faz descoberta; disparos
# manuais reaproveitam o inventário e evitam crawler duplicado. O slot, e não
# a hora, decide: um run que esperou o lock passa da meia-noite e ainda conta.
# ``weekly`` preserva o comportamento antigo de sábado.
TODAY_DOW="$(now +%u)"  # 1=Seg ... 7=Dom
SCHEDULED_RUN="no"
[ "$RUN_SLOT" = "daily-00" ] && SCHEDULED_RUN="yes"
DISCOVERY_SCHEDULE="${STREAMWORKS_DISCOVERY_SCHEDULE:-daily}"
INCLUDE_DISCOVERY="no"
case "$DISCOVERY_SCHEDULE" in
  daily)  [ "$SCHEDULED_RUN" = "yes" ] && INCLUDE_DISCOVERY="yes" ;;
  weekly) [ "$SCHEDULED_RUN" = "yes" ] && [ "$TODAY_DOW" = "6" ] && INCLUDE_DISCOVERY="yes" ;;
  always) INCLUDE_DISCOVERY="yes" ;;
  off)    ;;
  *) echo "STREAMWORKS_DISCOVERY_SCHEDULE inválido: $DISCOVERY_SCHEDULE" >&2; exit 2 ;;
esac
DAILY_ARGS=(cli daily --preset "$PRESET")
if [ "$INCLUDE_DISCOVERY" != "yes" ]; then
  DAILY_ARGS+=(--no-discover)
fi
run_stage "daily" "$PYTHON" "$ROOT/streamworks" "${DAILY_ARGS[@]}" || true

# ── Coleta de métricas ─────────────────────────────────────────────────────
FUNCTIONAL_COUNT=""
VALIDATED_COUNT=""
TESTED_COUNT=""
SUCCESS_RATE=""
NOT_TESTED_COUNT=""
POOL_COUNT=""
FRESH_TESTED_COUNT=""
FRESH_VALID_COUNT=""
CACHED_VALID_COUNT=""
CACHE_HITS_COUNT=""
CACHE_REVALIDATED_COUNT=""
CACHE_REVALIDATION_SELECTED=""
FRESH_SUCCESS_RATE=""
REPORT_TODAY="${ROOT}/data/reports/${DATE}"

FUNCTIONAL_PLAYLIST="${ROOT}/playlists/current/functional.m3u"
if [ -f "$FUNCTIONAL_PLAYLIST" ]; then
  # Cada canal = 1 linha #EXTINF + 1 URL; contamos as EXTINF
  FUNCTIONAL_COUNT="$(grep -c '^#EXTINF' "$FUNCTIONAL_PLAYLIST" 2>/dev/null || echo 0)"
fi

# ranking.csv possui uma linha por *fonte*, não por stream. A taxa deve usar
# validation.json, que guarda os totais da mesma rodada de validação.
#
# A taxa reportada é `tested_success_rate` (válidos / streams realmente
# testados). A taxa bruta divide pelo pool inteiro, onde entram os streams que o
# circuit-breaker pulou sem testar; entre 2026-08-01 e 2026-08-03 os pulados
# variaram de 1326 a 2193 por run e sozinhos moveram a taxa bruta de 52,4% para
# 49,1% enquanto a saúde por stream testado ficou entre 53,4% e 54,9%. Isso
# disparava alerta de degradação sem que nenhum stream tivesse piorado, então os
# não testados viram uma linha própria em vez de contaminar o denominador.
VALIDATION_REPORT="${REPORT_TODAY}/validation.json"
if [ -f "$VALIDATION_REPORT" ]; then
  mapfile -t VALIDATION_METRICS < <(
    "$PYTHON" - "$VALIDATION_REPORT" "$NUMBER_FORMAT_DIR" <<'PY'
import json
import sys

sys.path.insert(0, sys.argv[2])
try:
    from iptv_number_format import fmt_int, fmt_pct
except ImportError:
    # Sem o formatador (checkout parcial, src fora do lugar) sai o número cru,
    # como no watchdog: a formatação nunca derruba as métricas da mensagem.
    def _raw(value, digits=1, *, signed=False, default="?"):
        if value is None or value == "":
            return default
        if isinstance(value, float):
            return f"{value:{'+' if signed else ''}.{digits}f}"
        return str(value)

    def _raw_pct(value, digits=1, *, signed=False, default="?"):
        text = _raw(value, digits, signed=signed, default=default)
        return text if text == default else f"{text}%"

    fmt_int = _raw
    fmt_pct = _raw_pct

try:
    report = json.load(open(sys.argv[1], encoding="utf-8"))
    pool = int(report["total_checked"])
    valid = int(report["valid"])
    if pool <= 0 or valid < 0 or valid > pool:
        raise ValueError("totais de validação inválidos")
    not_tested = int(report.get("not_tested") or 0)
    if not 0 <= not_tested <= pool:
        raise ValueError("total de não testados inválido")
    tested = pool - not_tested
    rate = report.get("tested_success_rate")
    if not isinstance(rate, (int, float)):
        rate = (valid / tested * 100) if tested > 0 else 0.0
except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
    print(f"métricas de validação indisponíveis: {exc}", file=sys.stderr)
    sys.exit(1)

cache_hits = int(report.get("cache_hits") or 0)
fresh_tested = int(report.get("fresh_tested", max(0, tested - cache_hits)) or 0)
fresh_valid = int(
    report.get("fresh_valid", max(0, valid - int(report.get("cached_valid") or 0)))
    or 0
)
cached_valid = int(report.get("cached_valid") or 0)
fresh_success_rate = report.get("fresh_success_rate")
if not isinstance(fresh_success_rate, (int, float)):
    fresh_success_rate = (fresh_valid / fresh_tested * 100) if fresh_tested > 0 else 0.0
revalidation = report.get("cache_revalidation") or {}
if not isinstance(revalidation, dict):
    revalidation = {}
# Só texto para o Telegram: os valores já saem no formato pt-BR.
print(fmt_int(tested))
print(fmt_int(valid))
print(fmt_pct(rate))
print(fmt_int(not_tested))
print(fmt_int(pool))
print(fmt_int(fresh_tested))
print(fmt_int(fresh_valid))
print(fmt_int(cached_valid))
print(fmt_int(cache_hits))
print(fmt_int(revalidation.get("tested") or 0))
print(fmt_int(revalidation.get("selected") or 0))
print(fmt_pct(fresh_success_rate))
PY
  ) || true

  if [ "${#VALIDATION_METRICS[@]}" -eq 12 ]; then
    TESTED_COUNT="${VALIDATION_METRICS[0]}"
    VALIDATED_COUNT="${VALIDATION_METRICS[1]}"
    SUCCESS_RATE="${VALIDATION_METRICS[2]}"
    NOT_TESTED_COUNT="${VALIDATION_METRICS[3]}"
    POOL_COUNT="${VALIDATION_METRICS[4]}"
    FRESH_TESTED_COUNT="${VALIDATION_METRICS[5]}"
    FRESH_VALID_COUNT="${VALIDATION_METRICS[6]}"
    CACHED_VALID_COUNT="${VALIDATION_METRICS[7]}"
    CACHE_HITS_COUNT="${VALIDATION_METRICS[8]}"
    CACHE_REVALIDATED_COUNT="${VALIDATION_METRICS[9]}"
    CACHE_REVALIDATION_SELECTED="${VALIDATION_METRICS[10]}"
    FRESH_SUCCESS_RATE="${VALIDATION_METRICS[11]}"
  fi
fi

DURATION="$(elapsed)"
LOG_SIZE="$(du -h "$LOG_FILE" | cut -f1)"

# Resumo comparativo produzido pelo mesmo build_stats que alimenta dashboard,
# bot e watchdog. Campos ausentes viram "?" sem transformar observabilidade em
# motivo de falha da publicação.
HEALTH_STATUS="unknown"
QUALITY_SCORE="?"
DELTA_BASELINE="?"
DELTA_PREVIOUS="?"
RATE_DELTA="?"
BASELINE_RUNS="0"
SOURCES_OK="?"
SOURCES_TOTAL="?"
SOURCES_FAILED="?"
SOURCES_RECOVERED="?"
SOURCES_BACKOFF="?"
LOGO_COVERAGE="?"
SLOWEST_STAGE="?"
SLOWEST_SECONDS="?"
# AUD-44: motivo da baseline e variação do pool, para explicar a mudança
# deliberada de fontes em vez de comparar com a mediana da configuração antiga.
BASELINE_REASON="?"
POOL_DELTA="?"
CONFIG_RUNS="?"
CONFIG_MIN_RUNS="3"
FUNCTIONAL_LABEL="${FUNCTIONAL_COUNT:-?}"
mapfile -t HEALTH_METRICS < <(
  "$PYTHON" - "${ROOT}/data/dashboard/latest.json" \
    "${REPORT_TODAY}/daily.json" "$NUMBER_FORMAT_DIR" "${FUNCTIONAL_COUNT:-?}" \
    <<'PY' 2>/dev/null || true
import json
import sys

sys.path.insert(0, sys.argv[3])
try:
    from iptv_number_format import fmt_duration, fmt_int, fmt_num
except ImportError:
    # Sem o formatador (checkout parcial, src fora do lugar) sai o número cru,
    # como no watchdog: a formatação nunca derruba as métricas da mensagem.
    def _raw(value, digits=1, *, signed=False, default="?"):
        if value is None or value == "":
            return default
        if isinstance(value, float):
            return f"{value:{'+' if signed else ''}.{digits}f}"
        return str(value)

    def _raw_pct(value, digits=1, *, signed=False, default="?"):
        text = _raw(value, digits, signed=signed, default=default)
        return text if text == default else f"{text}%"

    def fmt_duration(value, default="?"):
        text = _raw(value, default=default)
        return text if text == default else f"{text}s"

    fmt_int = fmt_num = _raw

def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
            return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

latest = read(sys.argv[1])
daily = read(sys.argv[2])
performance = latest.get("performance") or {}
source = latest.get("source_health") or {}
durations = daily.get("stage_durations_seconds") or {}
slowest = max(durations, key=durations.get) if durations else "?"

def display(value):
    return "?" if value is None else value

def delta(value):
    # Variação com sinal e vírgula decimal: "+2,5", "-59,0"; ausente vira "?".
    return fmt_num(value, signed=True)

vs_baseline = performance.get("vs_baseline") or {}
values = [
    performance.get("status", "unknown"),
    fmt_num(performance.get("quality_score")),
    delta(vs_baseline.get("valid_delta_pct")),
    delta((performance.get("vs_previous") or {}).get("valid_delta_pct")),
    delta(vs_baseline.get("success_rate_delta_pp")),
    (performance.get("baseline") or {}).get("runs", 0),
    fmt_int(source.get("fetch_ok")),
    fmt_int(source.get("fetch_total")),
    fmt_int(source.get("fetch_failed")),
    fmt_int(source.get("fetch_recovered")),
    fmt_int(source.get("fetch_backoff_skipped")),
    fmt_num((performance.get("logos") or {}).get("coverage_pct")),
    slowest,
    fmt_duration(durations.get(slowest)),
    (performance.get("baseline") or {}).get("reason") or "?",
    delta(vs_baseline.get("checked_delta_pct")),
    (performance.get("baseline") or {}).get("current_config_runs", "?"),
    fmt_int(sys.argv[4]),
    (performance.get("baseline") or {}).get("config_min_runs") or 3,
]
for value in values:
    print(display(value))
PY
)
if [ "${#HEALTH_METRICS[@]}" -eq 19 ]; then
  HEALTH_STATUS="${HEALTH_METRICS[0]}"
  QUALITY_SCORE="${HEALTH_METRICS[1]}"
  DELTA_BASELINE="${HEALTH_METRICS[2]}"
  DELTA_PREVIOUS="${HEALTH_METRICS[3]}"
  RATE_DELTA="${HEALTH_METRICS[4]}"
  BASELINE_RUNS="${HEALTH_METRICS[5]}"
  SOURCES_OK="${HEALTH_METRICS[6]}"
  SOURCES_TOTAL="${HEALTH_METRICS[7]}"
  SOURCES_FAILED="${HEALTH_METRICS[8]}"
  SOURCES_RECOVERED="${HEALTH_METRICS[9]}"
  SOURCES_BACKOFF="${HEALTH_METRICS[10]}"
  LOGO_COVERAGE="${HEALTH_METRICS[11]}"
  SLOWEST_STAGE="${HEALTH_METRICS[12]}"
  SLOWEST_SECONDS="${HEALTH_METRICS[13]}"
  BASELINE_REASON="${HEALTH_METRICS[14]}"
  POOL_DELTA="${HEALTH_METRICS[15]}"
  CONFIG_RUNS="${HEALTH_METRICS[16]}"
  FUNCTIONAL_LABEL="${HEALTH_METRICS[17]}"
  CONFIG_MIN_RUNS="${HEALTH_METRICS[18]}"
fi

# Derivados do snapshot (playlist do Brasil e índice único de canais) em todo
# run publicado, qualquer que seja o gatilho: ver tools/ci/post_publish.sh.
# Com --no-notify o aviso de derivados que falharam também fica fora do Telegram.
if [ "$PIPELINE_STATUS" = "ok" ]; then
  POST_PUBLISH_NOTIFY=0
  [ "$NOTIFY" = "yes" ] && POST_PUBLISH_NOTIFY=1
  STREAMWORKS_POST_PUBLISH_NOTIFY="$POST_PUBLISH_NOTIFY" \
    "${ROOT}/tools/ci/post_publish.sh" "$LOG_FILE" || true
fi

# AUD-25: nota do OMDb das fichas do Cinema que ficaram pendentes, dentro da
# cota grátis (1.000/dia). Só OMDb, sem refazer a busca no TMDB; nunca reprova
# o daily. Sem OMDB_API_KEY o comando não faz nada.
if [ "${STREAMWORKS_RUN_KIND:-}" = "daily" ] && [ -n "${OMDB_API_KEY:-}" ]; then
  "$PYTHON" "$ROOT/streamworks" cli vod-omdb-refresh \
    --limit "${STREAMWORKS_OMDB_DAILY_LIMIT:-900}" >>"$LOG_FILE" 2>&1 || true
fi

# AUD-29: o VOD é semanal e aceita por amostra. Todo dia as fontes dos filmes
# mais procurados são testadas, e quem falha em dois dias seguidos sai do Cinema
# sem republicar o banco. Falha aqui nunca reprova o daily.
if [ "${STREAMWORKS_RUN_KIND:-}" = "daily" ] && [ "${STREAMWORKS_VOD_RECHECK_TITLES:-1000}" != "0" ]; then
  echo "── [vod-recheck] $(now '+%H:%M:%S') ──" | tee -a "$LOG_FILE"
  timeout "${STREAMWORKS_VOD_RECHECK_TIMEOUT:-1200}" "$PYTHON" "$ROOT/streamworks" cli vod-recheck \
    --titles "${STREAMWORKS_VOD_RECHECK_TITLES:-1000}" >>"$LOG_FILE" 2>&1 ||
    echo "⚠️ reteste do Cinema não concluído; vale a lista anterior" | tee -a "$LOG_FILE"
fi

# O rodapé precisa existir antes da notificação e do anexo: watchdog e usuário
# recebem um log autocontido, inclusive quando o envio ao Telegram falhar.
echo "" | tee -a "$LOG_FILE"
echo "==============================================" | tee -a "$LOG_FILE"
echo "fim: $(now '+%Y-%m-%d %H:%M:%S %Z') | status: ${PIPELINE_STATUS} | duração: ${DURATION}" | tee -a "$LOG_FILE"

RUN_REASON=""
if [ "$PIPELINE_STATUS" = "ok" ]; then
  RUN_TERMINAL_STATUS="completed"
  RUN_EXIT_CODE=0
elif [ "$PIPELINE_STATUS" = "held" ]; then
  # Segurado conta como falha no run-state: o watchdog e a aba Operações
  # mostram o run parado até alguém liberar (publish-held) ou investigar.
  RUN_TERMINAL_STATUS="failed"
  RUN_EXIT_CODE="$PUBLICATION_HELD_EXIT"
  RUN_REASON="publication_held"
else
  RUN_TERMINAL_STATUS="failed"
  RUN_EXIT_CODE=1
fi
run_state finish --run-id "$RUN_UUID" --status "$RUN_TERMINAL_STATUS" \
  --exit-code "$RUN_EXIT_CODE" --duration "$DURATION" --report "$VALIDATION_REPORT" \
  ${RUN_REASON:+--reason "$RUN_REASON"}

# ── Notificação final ───────────────────────────────────────────────────────
if [ "$PIPELINE_STATUS" = "ok" ]; then
  BODY="🆔 Run: ${RUN_UUID}
⏱️ Duração: ${DURATION}"
  [ -n "$TESTED_COUNT" ] && BODY="${BODY}
🔎 Testadas agora: ${FRESH_TESTED_COUNT:-?} de ${POOL_COUNT:-?} streams do pool"
  [ -n "$NOT_TESTED_COUNT" ] && BODY="${BODY}
⏭️ Não testadas: ${NOT_TESTED_COUNT} (host em circuito aberto ou prefiltrado)"
  BODY="${BODY}
✅ Válidas em teste atual: ${FRESH_VALID_COUNT:-?} streams
💾 Cache: ${CACHE_HITS_COUNT:-?} resultados; ${CACHED_VALID_COUNT:-?} válidos em cache (${VALIDATED_COUNT:-?} válidas no total)"
  [ -n "$CACHE_REVALIDATED_COUNT" ] && BODY="${BODY}
🧪 Amostra do cache revalidada: ${CACHE_REVALIDATED_COUNT}/${CACHE_REVALIDATION_SELECTED}"
  BODY="${BODY}
📚 Publicadas após histerese: ${FUNCTIONAL_LABEL} streams"
  [ -n "$SUCCESS_RATE" ] && BODY="${BODY}
📊 Taxa de sucesso em testes atuais: ${FRESH_SUCCESS_RATE:-?}"
  if [ -n "$SUCCESS_RATE" ] && [ "$BASELINE_REASON" = "config_changed" ]; then
    # AUD-50: o delta contra a mediana das fontes antigas é o mesmo engano
    # da linha "Vs. anterior"; a linha 🧭 abaixo explica a baseline nova.
    BODY="${BODY}
📈 Taxa incluindo cache: ${SUCCESS_RATE}"
  elif [ -n "$SUCCESS_RATE" ] && [ "$RATE_DELTA" != "?" ]; then
    BODY="${BODY}
📈 Taxa incluindo cache: ${SUCCESS_RATE} (${RATE_DELTA}pp vs mediana da coorte)"
  elif [ -n "$SUCCESS_RATE" ]; then
    BODY="${BODY}
📈 Taxa incluindo cache: ${SUCCESS_RATE} (baseline da coorte em aquecimento)"
  fi
  if [ "$BASELINE_REASON" = "config_changed" ]; then
    # A comparação com a mediana de outra configuração de fontes é enganosa:
    # em 2026-12-11 ela mostrava -59% de válidos com a taxa 13,7 pp melhor.
    # Campo ausente some do texto em vez de sair "pool ?%" ou "(?/3 runs)".
    CONFIG_CHANGE_LINE="🧭 Fontes mudaram"
    [ "$POOL_DELTA" != "?" ] \
      && CONFIG_CHANGE_LINE="${CONFIG_CHANGE_LINE}: pool ${POOL_DELTA}% vs mediana"
    CONFIG_CHANGE_LINE="${CONFIG_CHANGE_LINE}; baseline nova em formação"
    [ "$CONFIG_RUNS" != "?" ] \
      && CONFIG_CHANGE_LINE="${CONFIG_CHANGE_LINE} (${CONFIG_RUNS}/${CONFIG_MIN_RUNS} runs)"
    BODY="${BODY}
${CONFIG_CHANGE_LINE}."
  elif [ "$DELTA_PREVIOUS" != "?" ] && [ "$DELTA_BASELINE" != "?" ]; then
    BODY="${BODY}
📉 Vs. anterior da coorte: ${DELTA_PREVIOUS}% | vs. mediana: ${DELTA_BASELINE}%"
  else
    BODY="${BODY}
🧭 Baseline: ${BASELINE_RUNS} run(s) comparável(is); deltas ainda indisponíveis"
  fi
  BODY="${BODY}
🎯 Score de qualidade: ${QUALITY_SCORE}/100
📡 Fontes avaliadas: ${SOURCES_OK}/${SOURCES_TOTAL}; ${SOURCES_RECOVERED} recuperadas; ${SOURCES_BACKOFF} em backoff; ${SOURCES_FAILED} falhas reais
🖼️ Logos acessíveis: ${LOGO_COVERAGE}%
🐢 Etapa mais lenta: ${SLOWEST_STAGE} (${SLOWEST_SECONDS})"
  BODY="${BODY}
📁 Log: ${LOG_SIZE}"

  if [ "$HEALTH_STATUS" = "critical" ]; then
    notificar completed-critical --warn "Pipeline publicado com degradação crítica" "$BODY"
  elif [ "$HEALTH_STATUS" = "degraded" ]; then
    notificar completed-degraded --warn "Pipeline publicado com degradação" "$BODY"
  elif [ "$HEALTH_STATUS" = "warming_up" ]; then
    notificar completed --success "Pipeline publicado; baseline em aquecimento" "$BODY"
  else
    notificar completed --success "Pipeline publicado e saudável" "$BODY"
  fi
elif [ "$PIPELINE_STATUS" = "held" ]; then
  HELD_REPORT="${REPORT_TODAY}/held-${RUN_UUID}.json"
  HELD_TEXT="$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("message", ""))' \
    "$HELD_REPORT" 2>/dev/null || true)"
  notificar held --warn "Publicação segurada: queda grande do catálogo" "Duração: ${DURATION}
${HELD_TEXT:-Relatório ${HELD_REPORT} ausente; veja o log anexo.}"
else
  notificar failed --error "Pipeline falhou" "Duração: ${DURATION}
${ERROR_DETAIL}

Veja o log completo."
fi

# Envia o log como anexo (se não for grande demais — Telegram aceita até 50MB)
if [ "$NOTIFY" = "yes" ] && [ -n "${LOG_SIZE:-}" ] \
  && { [ "$PIPELINE_STATUS" != "ok" ] || [ "$HEALTH_STATUS" = "degraded" ] || [ "$HEALTH_STATUS" = "critical" ]; }; then
  LOG_BYTES="$(stat -c%s "$LOG_FILE" 2>/dev/null || echo 0)"
  if [ "$LOG_BYTES" -lt 10485760 ]; then  # < 10MB
    notificar diagnostic-log --file "$LOG_FILE" || true
  fi
fi

[ "$PIPELINE_STATUS" = "ok" ]
