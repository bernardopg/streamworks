#!/usr/bin/env python3
"""Gate sanitizado da publicação produzida pela full-validation.

Valida cobertura e coerência entre fontes, EPGs, listas, streams, perfis,
logos e snapshot. Não lê nem imprime URLs dos artefatos operacionais.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import validation_outcome  # noqa: E402


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"artefato ausente ou inválido: {path.name}") from exc


def _matching_report_dir(root: Path, run_id: str) -> Path:
    candidates = sorted(
        (root / "data" / "reports").glob("*/daily.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for daily_path in candidates:
        daily = _read_json(daily_path)
        if isinstance(daily, dict) and str(daily.get("run_id", "")) == run_id:
            return daily_path.parent
    raise RuntimeError("daily.json do snapshot atual não encontrado")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stage_report(
    daily: dict[str, Any], report_dir: Path, key: str, filename: str
) -> Any:
    """Prefere o envelope do run; sidecar é compatibilidade com runs antigos."""
    embedded = daily.get(key)
    if isinstance(embedded, (dict, list)) and embedded:
        return embedded
    return _read_json(report_dir / filename)


def audit_full_run(root: Path, requested_run_id: str | None = None) -> dict[str, Any]:
    root = root.resolve()
    failures: list[str] = []
    warnings: list[str] = []
    coverage = {
        "sources": True,
        "epgs": True,
        "lists": True,
        "streams": True,
        "profiles": True,
        "logos": True,
        "snapshot": True,
    }
    metrics: dict[str, int | float] = {}

    def fail(domain: str, message: str) -> None:
        coverage[domain] = False
        failures.append(message)

    try:
        if requested_run_id:
            run_id = requested_run_id
        else:
            pointer = _read_json(root / "playlists" / "current.json")
            if not isinstance(pointer, dict) or not pointer.get("run_id"):
                raise RuntimeError("ponteiro current.json sem run_id")
            run_id = str(pointer["run_id"])
        report_dir = _matching_report_dir(root, run_id)
        daily = _read_json(report_dir / "daily.json")
    except RuntimeError as exc:
        return {
            "ok": False,
            "run_id": "",
            "coverage": {name: False for name in coverage},
            "metrics": metrics,
            "warnings": warnings,
            "failures": [str(exc)],
        }

    if daily.get("status") != "published":
        fail("snapshot", "daily não terminou como published")

    # Todas as fontes diretas e descobertas precisam ter recebido um veredito;
    # indisponibilidade externa é warning, enquanto backoff seria falta de teste.
    try:
        fetch = _stage_report(daily, report_dir, "fetch", "fetch.json")
        if isinstance(fetch, dict):
            if fetch.get("run_id") not in (None, run_id):
                fail("sources", "fetch não pertence ao run publicado")
            tested = int(fetch.get("total", 0))
            source_failures = int(fetch.get("fail", 0))
            skipped = int(fetch.get("backoff_skipped", 0))
            if tested <= 0:
                raise RuntimeError("fetch não contém fontes testadas")
        elif isinstance(fetch, list) and fetch:
            statuses = [
                str(row.get("status", "")) for row in fetch if isinstance(row, dict)
            ]
            tested = len(statuses)
            source_failures = sum(status == "fail" for status in statuses)
            skipped = sum(
                "backoff" in status or status == "skipped" for status in statuses
            )
            if len(statuses) != len(fetch):
                fail("sources", "fetch contém resultado de fonte inválido")
        else:
            raise RuntimeError("fetch não contém fontes testadas")
        metrics["sources_tested"] = tested
        metrics["source_failures"] = source_failures
        metrics["sources_skipped"] = skipped
        if skipped:
            fail("sources", f"{skipped} fontes não foram testadas")
        if metrics["source_failures"]:
            warnings.append(f"{metrics['source_failures']} fontes externas falharam")
    except RuntimeError as exc:
        fail("sources", str(exc))

    try:
        epgs = _stage_report(daily, report_dir, "epgs", "epg_report.json")
        if epgs.get("run_id") != run_id or epgs.get("status") != "completed":
            fail("epgs", "relatório EPG não pertence ao run publicado")
        total_epgs = int(epgs.get("total", 0))
        tested_epgs = int(epgs.get("tested", -1))
        invalid_epgs = int(epgs.get("invalid", 0))
        metrics["epgs_tested"] = tested_epgs
        metrics["epgs_invalid"] = invalid_epgs
        if tested_epgs != total_epgs:
            fail("epgs", "nem todas as fontes EPG foram testadas")
        if invalid_epgs:
            warnings.append(f"{invalid_epgs} fontes EPG externas falharam")
    except (RuntimeError, TypeError, ValueError) as exc:
        fail("epgs", str(exc))

    try:
        merge = _stage_report(daily, report_dir, "merge", "merge.json")
        normalize = _stage_report(daily, report_dir, "normalize", "normalize.json")
        for name, payload in (("merge", merge), ("normalize", normalize)):
            if payload.get("run_id") != run_id or payload.get("status") != "completed":
                fail("lists", f"{name} não pertence ao run publicado")
        merged = int(merge.get("entries", 0))
        normalized = int(normalize.get("entries_out", 0))
        metrics["entries_merged"] = merged
        metrics["entries_normalized"] = normalized
        if merged <= 0 or normalized <= 0 or normalized > merged:
            fail("lists", "contagens de merge/normalize são incoerentes")
    except (RuntimeError, TypeError, ValueError) as exc:
        fail("lists", str(exc))
        normalized = -1

    try:
        validation = _stage_report(daily, report_dir, "validate", "validation.json")
        if (
            validation.get("run_id") != run_id
            or validation.get("status") != "completed"
        ):
            fail("streams", "validação de streams não pertence ao run publicado")
        contract = validation.get("metrics_contract") or {}
        if contract.get("schema") != "streamworks-validation-metrics/v1":
            fail("streams", "validação não contém contrato canônico de métricas")
        elif not contract.get("valid"):
            errors = ", ".join(str(item) for item in contract.get("errors", []))
            fail("streams", f"contrato de métricas violado: {errors}")
        total = int(validation.get("total_checked", 0))
        tested = int(validation.get("tested_total", -1))
        valid = int(validation.get("valid", 0))
        invalid = int(validation.get("invalid", 0))
        not_tested = int(validation.get("not_tested", -1))
        published = int(validation.get("published", valid))
        metrics.update(
            {
                "streams_total": total,
                "streams_tested": tested,
                "streams_valid": valid,
                "streams_invalid": invalid,
                "streams_not_tested": not_tested,
                "streams_published": published,
                "streams_held": int(
                    (validation.get("hysteresis") or {}).get("held", 0)
                ),
                # AUD-20: o total de transitórios é o do ``validation_outcome``;
                # ``unresolved`` é a parte adiada à 2ª passagem.
                "streams_transient": validation_outcome.transient_total(validation),
                "streams_transient_unresolved": int(
                    validation.get("transient_unresolved", 0)
                ),
            }
        )
        if total != normalized:
            fail("streams", "validação não cobre toda a lista normalizada")
        if tested + not_tested != total or valid + invalid + not_tested != total:
            fail("streams", "contagens da validação são incoerentes")
        not_tested_reasons = validation.get("not_tested_reasons") or {}
        unsupported_drm = int(not_tested_reasons.get("unsupported_drm", 0))
        # Rejeitos do cofre falharam em runs seguidos e descansam com reteste
        # agendado: é pulo por evidência, não perda de cobertura.
        vault_rejected = int(not_tested_reasons.get("vault_rejected", 0))
        metrics["streams_vault_resting"] = vault_rejected
        actionable_not_tested = max(0, not_tested - unsupported_drm - vault_rejected)
        if actionable_not_tested:
            fail(
                "streams",
                f"{actionable_not_tested} streams testáveis não testados "
                f"({unsupported_drm} DRM incompatíveis e {vault_rejected} "
                "rejeitos do cofre excluídos)",
            )
        required_modes = (
            bool(validation.get("http_preflight_enabled")),
            bool(validation.get("active_probe")),
            not bool(validation.get("host_prefilter_enabled")),
            not bool(validation.get("circuit_breaker_enabled")),
            int(validation.get("ffmpeg_memory_limit_mib", 0)) > 0,
        )
        if not all(required_modes):
            fail("streams", "modo exaustivo ou proteção de memória não foi aplicado")
    except (RuntimeError, TypeError, ValueError) as exc:
        fail("streams", str(exc))
        published = -1

    try:
        profiles = _stage_report(daily, report_dir, "profiles", "profiles.json")
        if profiles.get("run_id") != run_id or profiles.get("status") != "completed":
            fail("profiles", "perfis não pertencem ao run publicado")
        profile_rows = profiles.get("profiles", [])
        if isinstance(profile_rows, list):
            empty_profiles = [
                str(row.get("slug") or "unknown")
                for row in profile_rows
                if isinstance(row, dict) and int(row.get("entries", 0) or 0) == 0
            ]
            broken_profiles = [
                str(row.get("slug") or "unknown")
                for row in profile_rows
                if isinstance(row, dict)
                and not row.get("contract_ok", int(row.get("entries", 0) or 0) > 0)
            ]
            metrics["profiles_total"] = len(profile_rows)
            metrics["profiles_empty"] = len(empty_profiles)
            metrics["profiles_contract_broken"] = len(broken_profiles)
            if broken_profiles:
                warnings.append(
                    f"{len(broken_profiles)} perfis abaixo do contrato: "
                    + ", ".join(broken_profiles)
                )
    except (RuntimeError, TypeError, ValueError) as exc:
        fail("profiles", str(exc))

    try:
        logos = _stage_report(daily, report_dir, "logos", "logo_report.json")
        if logos.get("run_id") != run_id or logos.get("status") != "completed":
            fail("logos", "logos não pertencem ao run publicado")
        logo_total = int(logos.get("streams_total", -1))
        accessible = int(logos.get("streams_with_accessible_logo", 0))
        missing = int(logos.get("streams_without_accessible_logo", 0))
        metrics["logos_accessible"] = accessible
        metrics["logos_missing"] = missing
        if logo_total != published or accessible + missing != logo_total:
            fail("logos", "cobertura de logos não corresponde à playlist publicada")
        if missing:
            warnings.append(f"{missing} streams publicados sem logo acessível")
    except (RuntimeError, TypeError, ValueError) as exc:
        fail("logos", str(exc))

    try:
        snapshot = root / "playlists" / "snapshots" / run_id
        manifest = _read_json(snapshot / "manifest.json")
        if manifest.get("run_id") != run_id:
            fail("snapshot", "manifesto não pertence ao run publicado")
        hashes = manifest.get("sha256")
        if not isinstance(hashes, dict) or not hashes:
            raise RuntimeError("manifesto sem hashes")
        required = {"master.m3u", "normalized.m3u", "functional.m3u"}
        if not required.issubset(hashes) or not any(
            str(name).startswith("profiles/") for name in hashes
        ):
            fail("snapshot", "snapshot não contém listas e perfis obrigatórios")
        verified = 0
        for relative, expected in hashes.items():
            path = snapshot / str(relative)
            if not path.is_file() or _sha256(path) != str(expected):
                fail("snapshot", f"hash inválido no artefato {Path(relative).name}")
                continue
            verified += 1
        metrics["snapshot_files_verified"] = verified
    except RuntimeError as exc:
        fail("snapshot", str(exc))

    return {
        "ok": not failures,
        "run_id": run_id,
        "coverage": coverage,
        "metrics": metrics,
        "warnings": warnings,
        "failures": failures,
    }


def audit_published_snapshot(
    root: Path, requested_run_id: str | None = None
) -> dict[str, Any]:
    run_id = requested_run_id or ""
    try:
        if not run_id:
            pointer = _read_json(root / "playlists" / "current.json")
            if not isinstance(pointer, dict) or not pointer.get("run_id"):
                raise RuntimeError("ponteiro sem run_id")
            run_id = str(pointer["run_id"])
        report_dir = _matching_report_dir(root, run_id)
        daily = _read_json(report_dir / "daily.json")
        snapshot = root / "playlists" / "snapshots" / run_id
        manifest = _read_json(snapshot / "manifest.json")
        candidate_audit_path = report_dir / f"full-candidate-audit-{run_id}.json"
        if not candidate_audit_path.is_file():
            raise RuntimeError("gate pré-publicação ausente ou inconsistente")
        candidate_audit = _read_json(candidate_audit_path)
        if daily.get("status") != "published" or daily.get("run_id") != run_id:
            raise RuntimeError("daily publicado inconsistente")
        if (
            candidate_audit.get("ok") is not True
            or candidate_audit.get("run_id") != run_id
        ):
            raise RuntimeError("gate pré-publicação ausente ou inconsistente")
        metrics = candidate_audit.get("metrics", {})
        hashes = manifest.get("sha256", {})
        if manifest.get("run_id") != run_id or not isinstance(hashes, dict):
            raise RuntimeError("manifesto publicado inconsistente")
        for relative, expected in hashes.items():
            path = snapshot / str(relative)
            if not path.is_file() or _sha256(path) != str(expected):
                raise RuntimeError(f"hash inválido no artefato {Path(relative).name}")
        metrics = dict(metrics) if isinstance(metrics, dict) else {}
        metrics["snapshot_files_verified"] = len(hashes)
        return {
            "ok": True,
            "run_id": run_id,
            "failures": [],
            "verified": len(hashes),
            "metrics": metrics,
        }
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        return {"ok": False, "run_id": run_id, "failures": [str(exc)]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/opt/streamworks"))
    parser.add_argument(
        "--run-id", help="audita um snapshot específico em vez do ponteiro atual"
    )
    parser.add_argument("--integrity-only", action="store_true")
    args = parser.parse_args()
    result = (
        audit_published_snapshot(args.root, args.run_id)
        if args.integrity_only
        else audit_full_run(args.root, args.run_id)
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
