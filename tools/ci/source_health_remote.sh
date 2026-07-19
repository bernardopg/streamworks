#!/usr/bin/env bash
# Saúde semanal das fontes StreamWorks — roda no droplet via cron (sexta 05:30,
# antes do discovery de sábado). Aplica quarentena em fontes com taxa de
# sucesso muito baixa (ranking.csv de hoje) e reativa quarentenas que voltaram
# a responder. Resume o resultado no Telegram.
set -euo pipefail

ROOT="${STREAMWORKS_ROOT:-/opt/streamworks}"
ENV_FILE="${ROOT}/.env"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

PYTHON="${ROOT}/.venv/bin/python"
NOTIFY="${ROOT}/tools/ci/notify_telegram.sh"
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"

# sources.txt não pode mudar no meio de um fetch; usa o mesmo lock do pipeline.
exec 9>"$PIPELINE_LOCK"
if ! flock -n 9; then
  echo "$(date '+%F %T %Z') source-health ignorado: pipeline ativo ($PIPELINE_LOCK)"
  exit 75
fi

echo "=============================================="
echo "StreamWorks source-health — $(date '+%F %T %Z')"

SUMMARY="$(PYTHONPATH="${ROOT}/src" "$PYTHON" - <<'PY'
from iptv_pipeline import (
    apply_quarantine,
    apply_revival,
    suggest_quarantine,
    suggest_revival,
)

lines = []
try:
    suggestions = suggest_quarantine()
    applied = apply_quarantine(suggestions) if suggestions else 0
    names = ", ".join(str(s.get("source", "?")) for s in suggestions[:5])
    lines.append(f"🚧 Quarentena: {applied} fontes" + (f" ({names})" if names else ""))
except Exception as exc:  # noqa: BLE001 — resumo não pode abortar o cron
    lines.append(f"🚧 Quarentena falhou: {type(exc).__name__}: {exc}")

try:
    candidates = suggest_revival()
    revived = apply_revival(candidates) if candidates else 0
    names = ", ".join(str(c.get("source", "?")) for c in candidates[:5])
    lines.append(f"♻️ Revive: {revived} fontes" + (f" ({names})" if names else ""))
except Exception as exc:  # noqa: BLE001
    lines.append(f"♻️ Revive falhou: {type(exc).__name__}: {exc}")

print("\n".join(lines))
PY
)" || SUMMARY="source-health falhou; veja logs/source-health.log"

echo "$SUMMARY"

if [ -x "$NOTIFY" ]; then
  "$NOTIFY" --info "Saúde das fontes" "${SUMMARY}
Discovery completo roda no sábado 02:00." || true
fi

echo "fim: $(date '+%F %T %Z')"
