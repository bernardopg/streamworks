#!/usr/bin/env python3
"""Gate sanitizado da publicação produzida pela full-validation.

Valida cobertura e coerência entre fontes, EPGs, listas, streams, perfis,
logos e snapshot. Não lê nem imprime URLs dos artefatos operacionais.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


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


def audit_full_run(root: Path) -> dict[str, Any]:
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
        fetch = _read_json(report_dir / "fetch.json")
        if not isinstance(fetch, list) or not fetch:
            raise RuntimeError("fetch.json não contém fontes testadas")
        statuses = [
            str(row.get("status", "")) for row in fetch if isinstance(row, dict)
        ]
        metrics["sources_tested"] = len(statuses)
        metrics["source_failures"] = sum(status == "fail" for status in statuses)
        skipped = sum("backoff" in status or status == "skipped" for status in statuses)
        metrics["sources_skipped"] = skipped
        if len(statuses) != len(fetch):
            fail("sources", "fetch contém resultado de fonte inválido")
        if skipped:
            fail("sources", f"{skipped} fontes não foram testadas")
        if metrics["source_failures"]:
            warnings.append(f"{metrics['source_failures']} fontes externas falharam")
    except RuntimeError as exc:
        fail("sources", str(exc))

    try:
        epgs = _read_json(report_dir / "epg_report.json")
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
        merge = _read_json(report_dir / "merge.json")
        normalize = _read_json(report_dir / "normalize.json")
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
        validation = _read_json(report_dir / "validation.json")
        if (
            validation.get("run_id") != run_id
            or validation.get("status") != "completed"
        ):
            fail("streams", "validação de streams não pertence ao run publicado")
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
            }
        )
        if total != normalized:
            fail("streams", "validação não cobre toda a lista normalizada")
        if tested + not_tested != total or valid + invalid + not_tested != total:
            fail("streams", "contagens da validação são incoerentes")
        if not_tested:
            fail("streams", f"{not_tested} streams não testados")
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
        profiles = _read_json(report_dir / "profiles.json")
        if profiles.get("run_id") != run_id or profiles.get("status") != "completed":
            fail("profiles", "perfis não pertencem ao run publicado")
        profile_rows = profiles.get("profiles", [])
        if isinstance(profile_rows, list):
            empty_profiles = [
                str(row.get("slug") or "unknown")
                for row in profile_rows
                if isinstance(row, dict) and int(row.get("entries", 0) or 0) == 0
            ]
            metrics["profiles_total"] = len(profile_rows)
            metrics["profiles_empty"] = len(empty_profiles)
            if empty_profiles:
                warnings.append(
                    f"{len(empty_profiles)} perfis vazios: " + ", ".join(empty_profiles)
                )
    except (RuntimeError, TypeError, ValueError) as exc:
        fail("profiles", str(exc))

    try:
        logos = _read_json(report_dir / "logo_report.json")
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/opt/streamworks"))
    args = parser.parse_args()
    result = audit_full_run(args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
