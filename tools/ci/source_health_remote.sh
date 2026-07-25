#!/usr/bin/env bash
# Saúde semanal das fontes StreamWorks — roda no droplet via cron (sexta 05:30,
# antes do discovery de sábado). Aplica quarentena em fontes com taxa de
# sucesso muito baixa (ranking.csv de hoje) e reativa quarentenas que voltaram
# a responder. Sinaliza (sem aplicar) fontes com confiabilidade em queda pela
# série temporal (F6). Resume o resultado no Telegram.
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
    suggest_blocked_hosts,
    suggest_quarantine,
    suggest_quarantine_trend,
    suggest_revival,
)

lines = []
try:
    suggestions = suggest_quarantine()
    # Só o limiar duro (low_rate) é aplicado sem humano; fontes grandes com
    # volume alto de inválidas (high_volume) ficam como sugestão.
    to_apply = [s for s in suggestions if s.get("reason") != "high_volume"]
    review = [s for s in suggestions if s.get("reason") == "high_volume"]
    applied = apply_quarantine(to_apply) if to_apply else 0
    names = ", ".join(str(s.get("source", "?")) for s in to_apply[:5])
    lines.append(f"🚧 Quarentena: {applied} fontes" + (f" ({names})" if names else ""))
    if review:
        names = ", ".join(
            f"{s.get('source', '?')} ({s.get('success_rate', 0):.0f}%)"
            for s in review[:5]
        )
        lines.append(f"⚠️ Volume alto de inválidas (revisar): {names}")
except Exception as exc:  # noqa: BLE001 — resumo não pode abortar o cron
    lines.append(f"🚧 Quarentena falhou: {type(exc).__name__}: {exc}")

try:
    candidates = suggest_revival()
    revived = apply_revival(candidates) if candidates else 0
    names = ", ".join(str(c.get("source", "?")) for c in candidates[:5])
    lines.append(f"♻️ Revive: {revived} fontes" + (f" ({names})" if names else ""))
except Exception as exc:  # noqa: BLE001
    lines.append(f"♻️ Revive falhou: {type(exc).__name__}: {exc}")

try:
    hosts = suggest_blocked_hosts()
    if hosts:
        names = ", ".join(
            f"{h.get('host', '?')} ({h.get('streams', 0)})" for h in hosts[:5]
        )
        lines.append(f"🚫 Hosts 100% mortos ({len(hosts)}): {names} — /blockhosts aplica")
except Exception as exc:  # noqa: BLE001
    lines.append(f"🚫 Análise de hosts falhou: {type(exc).__name__}: {exc}")

try:
    # F6: tendência (série temporal em catalog.db). D5/D9: fonte com 0% em
    # toda a janela (reason "dead") é aposentada sem humano — não é tendência,
    # é fonte morta. "low_uptime" e "declining" continuam só sinalizando, para
    # revisão humana pelos botões /quarantine do bot.
    trend = suggest_quarantine_trend()
    dead = [t for t in trend if t.get("reason") == "dead"]
    bleeding = [t for t in trend if t.get("reason") != "dead"]
    if dead:
        retired = apply_quarantine(dead)
        names = ", ".join(str(t.get("source", "?")) for t in dead[:5])
        lines.append(f"⚰️ Fontes mortas aposentadas: {retired} ({names})")
    if bleeding:
        names = ", ".join(
            f"{t.get('source', '?')} ({t.get('uptime_pct', 0):.0f}%, "
            f"{t.get('trend_pp', 0):+.0f}pp)"
            for t in bleeding[:5]
        )
        lines.append(f"📉 Confiabilidade caindo ({len(bleeding)}, revisar): {names}")
except Exception as exc:  # noqa: BLE001
    lines.append(f"📉 Análise de tendência falhou: {type(exc).__name__}: {exc}")

print("\n".join(lines))
PY
)" || SUMMARY="source-health falhou; veja logs/source-health.log"

echo "$SUMMARY"

if [ -x "$NOTIFY" ]; then
  "$NOTIFY" --info "Saúde das fontes" "${SUMMARY}
Discovery completo roda no sábado 02:00." || true
fi

echo "fim: $(date '+%F %T %Z')"
