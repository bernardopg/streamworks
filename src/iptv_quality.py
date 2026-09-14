"""Fail-closed quality gate for full runs, independent of publication/hysteresis."""
from __future__ import annotations

from typing import Any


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
    unresolved = int(validation.get("transient_unresolved", 0))
    published = int(validation.get("published", valid))
    held = int((validation.get("hysteresis") or {}).get("held", 0))
    errors: list[str] = []
    not_tested = int(validation.get("not_tested", 0))
    reasons = validation.get("not_tested_reasons") or {}
    unsupported_drm = int(reasons.get("unsupported_drm", 0)) if isinstance(reasons, dict) else 0
    actionable_not_tested = max(0, not_tested - unsupported_drm)
    if total <= 0 or fresh != total or actionable_not_tested:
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
    return {"ok": not errors, "errors": errors, "transient_pct": round(transient_pct, 2),
            "held_pct": round(held_pct, 2), "valid_drop_pct": drop_pct}
