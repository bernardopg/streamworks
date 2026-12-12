#!/usr/bin/env bash
# D5/F2: auto-block diário de hosts que colapsaram. O mecanismo existia desde
# F2, mas ficava fora do cron — só sugeria. Roda depois da janela das 14:00,
# sob o mesmo flock do pipeline (blocked_hosts.txt não pode mudar durante um
# fetch). Resume no Telegram.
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

PYTHON="${ROOT}/.venv/bin/python"
NOTIFY="${ROOT}/tools/ci/notify_telegram.sh"
# AUD-47: formatador pt-BR único (src/iptv_number_format.py), achado pelo
# caminho do script como no telegram_bot.py.
NUMBER_FORMAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/src"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
# Sem --apply o script só reporta; útil para o dry-run que precede a primeira
# aplicação e para depurar o critério de colapso sem tocar na blocklist.
APPLY="${STREAMWORKS_HOST_BLOCK_APPLY:-1}"

# Uma full-validation manual coincidiu com este horário em 2026-08-03 e fez o
# job desaparecer. Esperar é seguro: a análise precisa do resultado completo e
# a próxima execução só ocorreria 24 horas depois.
LOCK_WAIT="${STREAMWORKS_HOST_BLOCK_LOCK_WAIT:-14400}"
# R4-CRON-CADENCE: estado observável do job (data/run-state/aux-host-block.json).
# O watchdog lê esse estado para alertar e reagendar adiamentos por lock; uma
# falha ao gravar o estado nunca derruba o job.
aux_state() {
  "$PYTHON" "${ROOT}/tools/ci/run_state.py" --root "$ROOT" aux --job host-block "$@" \
    >/dev/null 2>&1 || true
}

exec 9>"$PIPELINE_LOCK"
started="$(date +%s)"
if ! flock -w "$LOCK_WAIT" 9; then
  message="Auto-block não iniciou: pipeline ativo por mais de ${LOCK_WAIT}s."
  echo "$(date '+%F %T %Z') $message"
  if [ -x "$NOTIFY" ]; then
    "$NOTIFY" --warn "Auto-block de hosts adiado" "$message" || true
  fi
  aux_state --status deferred_lock --lock-waited "$LOCK_WAIT"
  exit 75
fi
waited=$(( $(date +%s) - started ))
aux_state --status started --lock-waited "$waited"

echo "=============================================="
echo "StreamWorks host-block — $(date '+%F %T %Z') (lock aguardado: ${waited}s)"

# Bloquear por 14 dias pressupõe que a falha é do host. Com o validador
# sobrecarregado (homelab, 24-30/11/2026) quase tudo falha por timeout e o
# auto-block tirou do inventário hosts saudáveis; com evidência degradada o
# job só relata (tools/ci/evidence_guard.py).
if [ "$APPLY" = "1" ]; then
  if ! GUARD="$("$PYTHON" "${ROOT}/tools/ci/evidence_guard.py" \
    --reports-dir "${ROOT}/data/reports" 2>&1)"; then
    APPLY=0
    echo "$GUARD"
    if [ -x "$NOTIFY" ]; then
      "$NOTIFY" --warn "Auto-block só relatório" "$GUARD" || true
    fi
  fi
fi

# --with-dead soma os hosts com 0 ok nos últimos 3 runs (min. 100 streams):
# painel morto nunca "colapsa" e ficava de fora do auto-block.
args=(cli hosts-block --collapse --with-dead)
if [ "$APPLY" = "1" ]; then
  args+=(--apply)
fi

OUTPUT="$("$PYTHON" "${ROOT}/streamworks" "${args[@]}" 2>&1)" || {
  echo "$OUTPUT"
  if [ -x "$NOTIFY" ]; then
    "$NOTIFY" --error "Auto-block de hosts falhou" "$OUTPUT" || true
  fi
  aux_state --status failed --exit-code 1
  exit 1
}

echo "$OUTPUT"

summary_rc=0
SUMMARY="$(PYTHONPATH="${NUMBER_FORMAT_DIR}" "$PYTHON" - "$OUTPUT" <<'PY'
import json
import sys

# AUD-47: contagens do Telegram no formato pt-BR (1.234).
from iptv_number_format import fmt_int

raw = sys.argv[1]
try:
    data = json.loads(raw)
except json.JSONDecodeError:
    print(raw.strip()[:400])
    raise SystemExit(0)

rows = data if isinstance(data, list) else data.get("hosts", data.get("suggestions", []))
if not isinstance(rows, list) or not rows:
    # Saída 3 marca "nada a relatar": o log diário continua completo, o
    # Telegram não recebe a mesma linha todo dia. Sete dias seguidos de
    # "nenhum host em colapso" treinam o operador a ignorar o canal.
    print("🚫 Auto-block: nenhum host em colapso hoje")
    raise SystemExit(3)
names = ", ".join(
    f"{row.get('host', '?')} ({fmt_int(row.get('streams', row.get('ok', 0)))})"
    for row in rows[:5]
    if isinstance(row, dict)
)
if isinstance(data, dict) and data.get("mode") == "dry-run":
    # Sem --apply (à mão ou por evidência degradada) nada foi bloqueado.
    print(
        f"🚫 Auto-block só relatório, não aplicado: {fmt_int(len(rows))} hosts — {names}"
    )
else:
    print(f"🚫 Auto-block de colapso/mortos: {fmt_int(len(rows))} hosts — {names}")
PY
)" || summary_rc=$?
if [ "$summary_rc" -ne 0 ] && [ "$summary_rc" -ne 3 ]; then
  SUMMARY="host-block: resumo indisponível"
fi

echo "$SUMMARY"

# rc=3 é o caso "nenhum host em colapso": fica só no log.
if [ -x "$NOTIFY" ] && [ "$summary_rc" -ne 3 ]; then
  "$NOTIFY" --info "Auto-block de hosts" "$SUMMARY" || true
fi

# AUD-23: canário mensal dos hosts bloqueados. Uma amostra de cada host passa
# pelo validador completo; host que respondeu vira candidato a desbloqueio, e
# a decisão fica com o operador. Dia 1 de cada mês, ou à mão com
# STREAMWORKS_BLOCK_CANARY=1.
if [ "$(date +%d)" = "01" ] || [ "${STREAMWORKS_BLOCK_CANARY:-0}" = "1" ]; then
  # Só o stdout (o JSON) é capturado; o progresso no stderr fica no log do job.
  if CANARY="$("$PYTHON" "${ROOT}/streamworks" cli hosts-block-canary)"; then
    CANARY_SUMMARY="$(PYTHONPATH="${NUMBER_FORMAT_DIR}" "$PYTHON" - "$CANARY" <<'PY' 2>/dev/null || echo "canário: resumo indisponível"
import json
import sys

from iptv_number_format import fmt_int

data = json.loads(sys.argv[1])
names = ", ".join(data["unblock_candidates"][:5]) or "nenhum"
seen = fmt_int(data["hosts_seen"])
probed = fmt_int(data["probed"])
print(
    f"🐤 Canário: {seen} hosts bloqueados, {probed} URLs testadas; "
    f"candidatos a desbloqueio: {names}"
)
PY
)"
    echo "$CANARY_SUMMARY"
    if [ -x "$NOTIFY" ]; then
      "$NOTIFY" --info "Canário dos hosts bloqueados" "$CANARY_SUMMARY" || true
    fi
  else
    echo "$CANARY"
    echo "canário dos hosts bloqueados falhou; o auto-block já terminou"
  fi
fi

aux_state --status completed --exit-code 0
echo "fim: $(date '+%F %T %Z')"
