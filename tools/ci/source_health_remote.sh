#!/usr/bin/env bash
# Saúde semanal das fontes StreamWorks — roda no contêiner scheduler (sexta 06:15,
# antes do discovery de sábado). Aplica quarentena em fontes com taxa de
# sucesso muito baixa (ranking.csv de hoje) e reativa quarentenas que voltaram
# a responder. Sinaliza (sem aplicar) fontes com confiabilidade em queda pela
# série temporal (F6). Resume o resultado no Telegram.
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
PIPELINE_LOCK="${STREAMWORKS_PIPELINE_LOCK:-/run/lock/streamworks-pipeline.lock}"
# C2: este job é semanal, então `flock -n` significava perder a análise por uma
# semana inteira sempre que o daily das 02:00 passasse das 05:30 — o que
# aconteceu em dois dos sete dias auditados. Espera em vez de pular.
LOCK_WAIT="${STREAMWORKS_SOURCE_HEALTH_LOCK_WAIT:-14400}"

# R4-CRON-CADENCE: estado observável do job (data/run-state/aux-source-health.json).
# O watchdog lê esse estado para alertar e reagendar adiamentos por lock; uma
# falha ao gravar o estado nunca derruba o job.
aux_state() {
  "$PYTHON" "${ROOT}/tools/ci/run_state.py" --root "$ROOT" aux --job source-health "$@" \
    >/dev/null 2>&1 || true
}

# sources.txt não pode mudar no meio de um fetch; usa o mesmo lock do pipeline.
exec 9>"$PIPELINE_LOCK"
started="$(date +%s)"
if ! flock -w "$LOCK_WAIT" 9; then
  echo "$(date '+%F %T %Z') source-health ignorado: pipeline ativo por mais de ${LOCK_WAIT}s ($PIPELINE_LOCK)"
  if [ -x "$NOTIFY" ]; then
    "$NOTIFY" --warn "Saúde das fontes" \
      "Execução semanal adiada: o pipeline segurou o lock por mais de ${LOCK_WAIT}s; o watchdog reagenda." || true
  fi
  aux_state --status deferred_lock --lock-waited "$LOCK_WAIT"
  exit 75
fi
waited=$(( $(date +%s) - started ))
aux_state --status started --lock-waited "$waited"

echo "=============================================="
echo "StreamWorks source-health — $(date '+%F %T %Z') (lock aguardado: ${waited}s)"

# Quarentena e aposentadoria pressupõem que a falha é da fonte. Com o
# validador sobrecarregado (homelab, 24-30/11/2026) fontes boas foram para a
# quarentena; com evidência degradada nenhuma fonte sai, só é relatada.
# STREAMWORKS_SOURCE_HEALTH_APPLY=0 força o mesmo modo à mão.
export STREAMWORKS_SOURCE_HEALTH_APPLY="${STREAMWORKS_SOURCE_HEALTH_APPLY:-1}"
if [ "$STREAMWORKS_SOURCE_HEALTH_APPLY" = "1" ]; then
  if ! GUARD="$("$PYTHON" "${ROOT}/tools/ci/evidence_guard.py" \
    --reports-dir "${ROOT}/data/reports" 2>&1)"; then
    STREAMWORKS_SOURCE_HEALTH_APPLY=0
    export STREAMWORKS_SOURCE_GUARD_REASON="$GUARD"
  fi
fi

SUMMARY="$(PYTHONPATH="${ROOT}/src" "$PYTHON" - <<'PY'
# AUD-47: números do resumo no formato pt-BR (1.234, 5%) pelo formatador único.
from iptv_number_format import fmt_int, fmt_num, fmt_pct
from iptv_pipeline import (
    CONFIG_DIR,
    apply_dead_fetch_archive,
    apply_quarantine,
    apply_revival,
    suggest_blocked_hosts,
    suggest_dead_fetch,
    suggest_quarantine,
    suggest_quarantine_trend,
    suggest_revival,
)

import os

# Só relatório: nenhuma fonte entra em quarentena nem é aposentada, nem as
# descobertas. O revive continua: ele sonda a fonte agora, não depende dos
# runs, e só devolve fontes ao inventário.
APPLY = os.environ.get("STREAMWORKS_SOURCE_HEALTH_APPLY", "1") == "1"
lines = []
errors = 0
if not APPLY:
    reason = os.environ.get("STREAMWORKS_SOURCE_GUARD_REASON") or "desligado à mão"
    lines.append(f"🛡️ Quarentena e aposentadoria só no relatório: {reason}")
try:
    # Abaixo de 10% a fonte custa mais bateia do que entrega. A cauda válida
    # que antes exigia decisão humana (high_volume) agora vai para o cofre
    # antes de a fonte sair do fetch; só fontes com streams tokenizados
    # válidos ficam ativas, porque sem elas o link não se renova.
    suggestions = suggest_quarantine(min_success_pct=10.0)
    applied = (
        apply_quarantine(suggestions, protect_tokenized=True)
        if suggestions and APPLY
        else 0
    )
    active = set(
        (CONFIG_DIR / "sources.txt").read_text(encoding="utf-8").splitlines()
    )
    retired = [s for s in suggestions if s.get("line") not in active]
    kept = [s for s in suggestions if s.get("line") in active]
    names = ", ".join(str(s.get("source", "?")) for s in retired[:5])
    noun = "fonte" if applied == 1 else "fontes"
    if not APPLY:
        retired = suggestions
        names = ", ".join(str(s.get("source", "?")) for s in retired[:5])
        lines.append(
            f"🚧 Quarentena sugerida, não aplicada: {fmt_int(len(retired))}"
            + (f" ({names})" if names else "")
        )
    else:
        lines.append(
            f"🚧 Quarentena com resgate ao cofre: {fmt_int(applied)} {noun}"
            + (f" ({names})" if names else "")
        )
    if kept:
        names = ", ".join(
            f"{s.get('source', '?')} ({fmt_pct(s.get('success_rate', 0), 0)})"
            for s in kept[:5]
        )
        lines.append(f"🔑 Mantidas por streams tokenizados válidos: {names}")
except Exception as exc:  # noqa: BLE001 — demais diagnósticos ainda executam
    errors += 1
    lines.append(f"🚧 Quarentena falhou: {type(exc).__name__}: {exc}")

try:
    candidates = suggest_revival()
    revived = apply_revival(candidates) if candidates else 0
    names = ", ".join(
        str(c.get("config_name", c.get("source", "?"))) for c in candidates[:5]
    )
    noun = "fonte" if revived == 1 else "fontes"
    lines.append(
        f"♻️ Revive: {fmt_int(revived)} {noun}" + (f" ({names})" if names else "")
    )
except Exception as exc:  # noqa: BLE001
    errors += 1
    lines.append(f"♻️ Revive falhou: {type(exc).__name__}: {exc}")

try:
    # AUD-51: fonte cujo fetch dá erro que não volta (404, 410, 451, arquivo
    # vazio) há dias seguidos. Não depende do validador, então a guarda de
    # evidência não se aplica; só arquiva com STREAMWORKS_SOURCE_FETCH_ARCHIVE=1,
    # e com a etiqueta de operador (o revive não desfaz).
    dead_fetch = suggest_dead_fetch()
    if dead_fetch:
        archive = os.environ.get("STREAMWORKS_SOURCE_FETCH_ARCHIVE", "0") == "1"
        archived = apply_dead_fetch_archive(dead_fetch) if archive else 0
        names = ", ".join(
            f"{d.get('source', '?')} ({d.get('reason', '?')}, "
            f"{fmt_int(d.get('days', 0))} dias"
            + ("; conferir a versão seguinte do arquivo" if d.get("versioned") else "")
            + ")"
            for d in dead_fetch[:8]
        )
        verb = (
            f"arquivadas: {fmt_int(archived)}"
            if archive
            else f"arquivar: {fmt_int(len(dead_fetch))}"
        )
        lines.append(f"🪦 Fetch morto, {verb} ({names})")
except Exception as exc:  # noqa: BLE001
    errors += 1
    lines.append(f"🪦 Análise de fetch morto falhou: {type(exc).__name__}: {exc}")

try:
    hosts = suggest_blocked_hosts()
    if hosts:
        names = ", ".join(
            f"{h.get('host', '?')} ({fmt_int(h.get('streams', 0))})" for h in hosts[:5]
        )
        lines.append(
            f"🚫 Hosts 100% mortos ({fmt_int(len(hosts))}): {names} — /blockhosts aplica"
        )
except Exception as exc:  # noqa: BLE001
    errors += 1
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
        names = ", ".join(str(t.get("source", "?")) for t in dead[:5])
        if APPLY:
            retired = apply_quarantine(dead)
            lines.append(f"⚰️ Fontes mortas aposentadas: {fmt_int(retired)} ({names})")
        else:
            lines.append(
                f"⚰️ Fontes mortas, não aposentadas: {fmt_int(len(dead))} ({names})"
            )
    # "Caindo" só para tendência negativa; uptime baixo e estável (ou subindo)
    # é outra decisão de revisão e antes aparecia como queda com "+1pp".
    declining = [t for t in bleeding if t.get("reason") == "declining"]
    low_uptime = [t for t in bleeding if t.get("reason") != "declining"]
    for label, group in (
        ("📉 Confiabilidade caindo", declining),
        ("🪫 Uptime baixo", low_uptime),
    ):
        if group:
            names = ", ".join(
                f"{t.get('source', '?')} ({fmt_pct(t.get('uptime_pct', 0), 0)}, "
                f"{fmt_num(round(t.get('trend_pp') or 0), signed=True)}pp)"
                for t in group[:5]
            )
            lines.append(f"{label} ({fmt_int(len(group))}, revisar): {names}")
except Exception as exc:  # noqa: BLE001
    errors += 1
    lines.append(f"📉 Análise de tendência falhou: {type(exc).__name__}: {exc}")

try:
    # E3/R8: ranking sanitizado com decisão por fonte. Só a quarentena por TTL
    # de descobertas sem válido exclusivo é aplicada aqui; fontes do
    # sources.txt seguem pela quarentena acima ou por revisão humana.
    from iptv_pipeline import (
        CONFIG_DIR as _CONFIG_DIR,
        DATA_DIR,
        DISCOVERED_QUARANTINE_PATH,
        REPORTS_DIR,
        load_discovered_specs,
        today_str,
    )
    from iptv_source_triage import format_summary, run_source_triage

    triage = run_source_triage(
        reports_dir=REPORTS_DIR,
        catalog_path=DATA_DIR / "catalog.db",
        sources_path=_CONFIG_DIR / "sources.txt",
        report_date=today_str(),
        discovered_urls={
            spec.name: spec.url
            for spec in load_discovered_specs(include_quarantined=True)
        },
        quarantine_path=DISCOVERED_QUARANTINE_PATH,
        apply_discovered=APPLY,
    )
    lines.append(format_summary(triage))
except FileNotFoundError:
    lines.append("🧭 Triagem de fontes: validation.json de hoje ausente")
except Exception as exc:  # noqa: BLE001
    errors += 1
    lines.append(f"🧭 Triagem de fontes falhou: {type(exc).__name__}: {exc}")

try:
    # PIPE-06: ordem, frequência e quarentena por custo, em modo sombra. Só
    # relata e grava data/reports/<dia>/source_policy.json; nada é aplicado.
    from iptv_pipeline import DATA_DIR, REPORTS_DIR, today_str
    from iptv_source_policy import format_summary as policy_summary
    from iptv_source_policy import run_source_policy

    policy = run_source_policy(
        reports_dir=REPORTS_DIR,
        catalog_path=DATA_DIR / "catalog.db",
        report_date=today_str(),
    )
    lines.append("💸 " + policy_summary(policy, limit=5))
except FileNotFoundError:
    lines.append("💸 Política de custo: validation.json de hoje ausente")
except Exception as exc:  # noqa: BLE001
    errors += 1
    lines.append(f"💸 Política de custo falhou: {type(exc).__name__}: {exc}")

print("\n".join(lines))
raise SystemExit(1 if errors else 0)
PY
)" || summary_rc=$?
summary_rc="${summary_rc:-0}"

echo "$SUMMARY"

if [ -x "$NOTIFY" ]; then
  if [ "$summary_rc" -eq 0 ]; then
    "$NOTIFY" --info "Saúde das fontes" "${SUMMARY}
Discovery roda diariamente às 00:00; esta análise ocorre após o daily de sexta." || true
  else
    "$NOTIFY" --error "Saúde das fontes falhou" "${SUMMARY}
Uma ou mais análises falharam; veja logs/source-health.log." || true
  fi
fi

echo "fim: $(date '+%F %T %Z') rc=${summary_rc}"
if [ "$summary_rc" -eq 0 ]; then
  aux_state --status completed --exit-code 0
else
  aux_state --status failed --exit-code "$summary_rc"
fi
exit "$summary_rc"
