"""Fail-closed quality gate for full runs, independent of publication/hysteresis."""

from __future__ import annotations

from typing import Any

# Pulos por decisão, não por falta de cobertura: DRM que o player não toca.
# Rejeito do cofre deixou de contar em 2026-12-11 (AUD-02): a full testa o
# cofre inteiro, e um pulo dele é cobertura que faltou.
_INTENTIONAL_NOT_TESTED = ("unsupported_drm",)
# Pulados pelo breaker da 2ª passagem depois de um teste fresco inconclusivo:
# a cobertura existiu, o veredito não. Entram como transitórios não resolvidos
# (AUD-03), nunca como falha testada.
_RETRY_NOT_TESTED = ("retry_circuit",)


def _reason_total(reasons: object, keys: tuple[str, ...]) -> int:
    if not isinstance(reasons, dict):
        return 0
    return sum(int(reasons.get(key, 0) or 0) for key in keys)


def _intentional_not_tested(reasons: object) -> int:
    return _reason_total(reasons, _INTENTIONAL_NOT_TESTED)


def full_quality_gate(
    validation: dict[str, Any],
    previous: dict[str, Any] | None = None,
    *,
    max_transient_pct: float = 20.0,
    max_valid_drop_pct: float = 20.0,
    max_held_pct: float = 20.0,
) -> dict[str, Any]:
    total = int(validation.get("total_checked", 0))
    fresh = int(validation.get("fresh_tested", 0))
    valid = int(validation.get("fresh_valid", 0))
    reasons = validation.get("not_tested_reasons")
    retried = _reason_total(reasons, _RETRY_NOT_TESTED)
    failure_classes = validation.get("failure_classes")
    classified_transient = (
        int(failure_classes.get("transient", 0) or 0)
        if isinstance(failure_classes, dict)
        else 0
    )
    # ``transient_unresolved`` só conta o que foi adiado para a 2ª passagem;
    # ``failure_classes`` vê todo transitório. O maior dos dois evita o gate
    # cego que media 1,2% com 13,4% de transitórios no run (AUD-03).
    unresolved = max(
        int(validation.get("transient_unresolved", 0)),
        classified_transient + retried,
    )
    published = int(validation.get("published", valid))
    held = int((validation.get("hysteresis") or {}).get("held", 0))
    errors: list[str] = []
    not_tested = int(validation.get("not_tested", 0))
    covered = _intentional_not_tested(reasons) + retried
    if total <= 0 or fresh + covered != total or not_tested != covered:
        errors.append("full sem cobertura fresca integral")
    if int(validation.get("cache_hits", 0)):
        errors.append("full reutilizou resultados de cache")
    if valid <= 0:
        errors.append("nenhum stream confirmado agora")
    transient_pct = unresolved / max(1, total) * 100
    if transient_pct > max_transient_pct:
        errors.append(f"falhas transitórias não resolvidas: {transient_pct:.1f}%")
    held_pct = held / max(1, published) * 100
    if held_pct > max_held_pct:
        errors.append(f"publicação depende de histórico: {held_pct:.1f}%")
    drop_pct = None
    if previous:
        old_total = int(previous.get("total_checked", 0))
        old_valid = int(previous.get("fresh_valid", 0))
        # Compare rates only over similarly sized universes; changed input is
        # explicitly reported rather than pretending this is a URL-level A/B.
        if old_valid and old_total and 0.8 <= total / old_total <= 1.2:
            drop_pct = (1 - (valid / max(1, total)) / (old_valid / old_total)) * 100
            if drop_pct > max_valid_drop_pct:
                errors.append(f"queda de confirmações frescas: {drop_pct:.1f}%")
    return {
        "ok": not errors,
        "errors": errors,
        "transient_pct": round(transient_pct, 2),
        "held_pct": round(held_pct, 2),
        "valid_drop_pct": drop_pct,
    }


def full_candidate_gate(report: dict[str, Any]) -> dict[str, Any]:
    """Validate every deterministic full-run artifact before snapshot cutover."""
    run_id = str(report.get("run_id", ""))
    failures: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, int] = {}

    def fail(stage: str, message: str) -> None:
        failures.append(f"{stage}: {message}")

    fetch = report.get("fetch")
    if isinstance(fetch, dict):
        tested_sources = int(fetch.get("total", 0))
        failed_sources = int(fetch.get("fail", 0))
        skipped_sources = int(fetch.get("backoff_skipped", 0))
        if fetch.get("run_id") != run_id or fetch.get("status") != "completed":
            fail("sources", "fetch não pertence ao candidato")
    else:
        tested_sources = failed_sources = skipped_sources = 0
        fail("sources", "fetch ausente ou inválido")
    metrics.update(
        sources_tested=tested_sources,
        source_failures=failed_sources,
        sources_skipped=skipped_sources,
    )
    if tested_sources <= 0:
        fail("sources", "fetch não contém fontes testadas")
    if skipped_sources:
        fail("sources", f"{skipped_sources} fontes não foram testadas")
    if failed_sources:
        warnings.append(f"{failed_sources} fontes externas falharam")

    epgs = report.get("epgs")
    if not isinstance(epgs, dict):
        fail("epgs", "relatório ausente ou inválido")
    else:
        total_epgs = int(epgs.get("total", 0))
        tested_epgs = int(epgs.get("tested", -1))
        invalid_epgs = int(epgs.get("invalid", 0))
        metrics.update(epgs_tested=tested_epgs, epgs_invalid=invalid_epgs)
        if epgs.get("run_id") != run_id or epgs.get("status") != "completed":
            fail("epgs", "relatório não pertence ao candidato")
        if tested_epgs != total_epgs:
            fail("epgs", "nem todas as fontes EPG foram testadas")
        if invalid_epgs:
            warnings.append(f"{invalid_epgs} fontes EPG externas falharam")

    merge = report.get("merge")
    normalize = report.get("normalize")
    normalized = -1
    for name, payload in (("merge", merge), ("normalize", normalize)):
        if not isinstance(payload, dict):
            fail("lists", f"{name} ausente ou inválido")
        elif payload.get("run_id") != run_id or payload.get("status") != "completed":
            fail("lists", f"{name} não pertence ao candidato")
    if isinstance(merge, dict) and isinstance(normalize, dict):
        merged = int(merge.get("entries", 0))
        normalized = int(normalize.get("entries_out", 0))
        metrics.update(entries_merged=merged, entries_normalized=normalized)
        if merged <= 0 or normalized <= 0 or normalized > merged:
            fail("lists", "contagens de merge/normalize são incoerentes")

    validation = report.get("validate")
    published = -1
    if not isinstance(validation, dict):
        fail("streams", "validação ausente ou inválida")
    else:
        contract = validation.get("metrics_contract") or {}
        if (
            validation.get("run_id") != run_id
            or validation.get("status") != "completed"
        ):
            fail("streams", "validação não pertence ao candidato")
        if contract.get("schema") != "streamworks-validation-metrics/v1":
            fail("streams", "contrato canônico de métricas ausente")
        elif not contract.get("valid"):
            fail("streams", "contrato canônico de métricas violado")
        total = int(validation.get("total_checked", 0))
        tested = int(validation.get("tested_total", -1))
        valid = int(validation.get("valid", 0))
        invalid = int(validation.get("invalid", 0))
        not_tested = int(validation.get("not_tested", -1))
        published = int(validation.get("published", valid))
        held = int((validation.get("hysteresis") or {}).get("held", 0))
        transient = int(validation.get("transient_unresolved", 0))
        metrics.update(
            streams_total=total,
            streams_tested=tested,
            streams_valid=valid,
            streams_invalid=invalid,
            streams_not_tested=not_tested,
            streams_published=published,
            streams_held=held,
            streams_transient_unresolved=transient,
        )
        if total != normalized:
            fail("streams", "validação não cobre toda a lista normalizada")
        if tested + not_tested != total or valid + invalid + not_tested != total:
            fail("streams", "contagens da validação são incoerentes")
        reasons = validation.get("not_tested_reasons")
        covered = _intentional_not_tested(reasons) + _reason_total(
            reasons, _RETRY_NOT_TESTED
        )
        if not_tested != covered:
            fail("streams", "há streams testáveis não testados")
        exhaustive = (
            bool(validation.get("http_preflight_enabled"))
            and bool(validation.get("active_probe"))
            and not bool(validation.get("host_prefilter_enabled"))
            and not bool(validation.get("circuit_breaker_enabled"))
            and int(validation.get("ffmpeg_memory_limit_mib", 0)) > 0
        )
        if not exhaustive:
            fail("streams", "modo exaustivo ou proteção de memória não foi aplicado")

    profiles = report.get("profiles")
    if not isinstance(profiles, dict):
        fail("profiles", "relatório ausente ou inválido")
    else:
        rows = profiles.get("profiles")
        if profiles.get("run_id") != run_id or profiles.get("status") != "completed":
            fail("profiles", "relatório não pertence ao candidato")
        if not isinstance(rows, list) or not rows:
            fail("profiles", "nenhum perfil foi gerado")
        else:
            empty = [
                str(row.get("slug", "unknown"))
                for row in rows
                if int(row.get("entries", 0)) == 0
            ]
            # E4: relatórios novos trazem ``contract_ok``; vazio declarado
            # opcional não é aviso. Relatórios legados mantêm a regra antiga.
            broken = [
                str(row.get("slug", "unknown"))
                for row in rows
                if not row.get("contract_ok", int(row.get("entries", 0)) > 0)
            ]
            metrics.update(
                profiles_total=len(rows),
                profiles_empty=len(empty),
                profiles_contract_broken=len(broken),
            )
            if broken:
                warnings.append(
                    f"{len(broken)} perfis abaixo do contrato: " + ", ".join(broken)
                )

    logos = report.get("logos")
    if not isinstance(logos, dict):
        fail("logos", "relatório ausente ou inválido")
    else:
        logo_total = int(logos.get("streams_total", -1))
        accessible = int(logos.get("streams_with_accessible_logo", 0))
        missing = int(logos.get("streams_without_accessible_logo", 0))
        metrics.update(logos_accessible=accessible, logos_missing=missing)
        if logos.get("run_id") != run_id or logos.get("status") != "completed":
            fail("logos", "relatório não pertence ao candidato")
        if logo_total != published or accessible + missing != logo_total:
            fail("logos", "cobertura não corresponde à playlist candidata")
        if missing:
            warnings.append(f"{missing} streams candidatos sem logo acessível")

    return {
        "ok": not failures,
        "run_id": run_id,
        "metrics": metrics,
        "warnings": warnings,
        "failures": failures,
    }
