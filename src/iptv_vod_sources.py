"""Agenda de fontes de VOD. Só o operador muda a lista de coleta."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import config_entities
import runtime_config
import iptv_pipeline as p
from iptv_source_triage import url_fingerprint

LINEAR = "sources.txt"
VOD = "sources-vod.txt"
# Uma fonte fora do ar por alguns dias não perde o tipo já medido.
MEASURED_DAYS = 7


def _text(path: Path) -> str:
    return path.read_bytes().decode() if path.exists() else ""


def _safe_name(line: str) -> str:
    name = line.split("|", 1)[0].strip()
    return name if re.fullmatch(r"[\w .()+-]{1,100}", name) else "Fonte"


def measured_type(row: Mapping[str, Any]) -> dict[str, Any]:
    """Tipo de uma fonte pela última medição do merge ou da coleta semanal.

    ``vod`` a partir de 90% de filmes e séries, ``mixed`` com algum e
    ``stream`` sem nenhum. Amostra vazia, cortada ou de relatório antigo fica
    ``unknown``: o nome da fonte nunca decide.
    """
    linear, vod = row.get("linear"), row.get("vod")
    if (
        type(linear) is not int
        or type(vod) is not int
        or min(linear, vod) < 0
        or not linear + vod
        or row.get("capped_at")
    ):
        return {"type": "unknown"}
    return {
        "type": "vod" if vod >= 9 * linear else "mixed" if vod else "stream",
        "linear": linear,
        "vod": vod,
        "measured_at": str(row.get("measured_at", "")),
    }


def measurements() -> dict[str, dict[str, Any]]:
    """Medição mais recente por URL (SHA-256), dos merges e da coleta semanal."""
    latest: dict[str, dict[str, Any]] = {}
    for day in p.available_report_days(p.REPORTS_DIR)[-MEASURED_DAYS:]:
        report = p.read_json_file(p.REPORTS_DIR / day / "merge.json", {})
        for row in report.get("source_files") or []:
            if row.get("id"):
                latest[row["id"]] = row
    for key, row in _index().items():
        if row["measured_at"] >= str(latest.get(key, {}).get("measured_at", "")):
            latest[key] = row
    return latest


def digest(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def revision() -> str:
    path = p.CONFIG_DIR / LINEAR
    return digest(path) if path.is_file() else url_fingerprint("")


def fresh(item: Mapping[str, Any]) -> bool:
    return (
        item.get("status") == "ok"
        and item.get("http_status") != 206
        and not (
            p.DEFAULT_FETCH_MAX_BYTES
            and int(item.get("bytes", 0)) >= p.DEFAULT_FETCH_MAX_BYTES
        )
        and not item.get("truncated")
        and not re.search(
            r"trunc|cache|duplicate_of", str(item.get("detail", "")), re.I
        )
    )


def _write(path: Path, data: str) -> None:
    runtime_config.replace(path, data)


def _root() -> Path:
    return p.DATA_DIR / "vod-sources"


def _index() -> dict[str, Any]:
    return p.read_json_file(_root() / "current.json", {})


def _raw(root: Path, spec: p.SourceSpec) -> Path:
    return root / p.slugify(spec.group) / (p.slugify(spec.name) + ".m3u")


def active_specs() -> list[p.SourceSpec]:
    path = p.CONFIG_DIR / VOD
    return p.load_specs(path) if path.is_file() else []


def inventories(kind: str, *, strict: bool = False) -> list[Path]:
    """Metade ``linear`` ou ``vod`` da última coleta de cada fonte semanal.

    Fonte recém-incluída ainda não tem inventário: fica fora com aviso até a
    próxima coleta, para que uma linha nova não derrube o daily inteiro.
    """
    index = _index()
    result = []
    for spec in active_specs():
        row = index.get(url_fingerprint(spec.url))
        path = _raw(_root() / row["generation"] / kind, spec) if row else None
        if path and path.is_file():
            result.append(path)
        elif strict:
            raise ValueError("fonte VOD sem inventário; execute a coleta semanal")
        else:
            p.feedback(
                f"VOD semanal: {_safe_name(spec.name)} sem inventário; "
                "fica fora até a próxima coleta",
                level="warn",
            )
    return result


def _split(raw: Path, spec: p.SourceSpec, stage: Path) -> list[int]:
    """Separa uma lista em ``linear/`` e ``vod/``; devolve as duas contagens."""
    linear = _raw(stage / "linear", spec)
    vod = _raw(stage / "vod", spec)
    p.ensure_parent(linear)
    p.ensure_parent(vod)
    counts = [0, 0]
    with (
        linear.open("w", encoding="utf-8") as live,
        vod.open("w", encoding="utf-8") as movies,
    ):
        live.write("#EXTM3U\n")
        movies.write("#EXTM3U\n")
        sections: list[str | None] = [None, None]
        source = p.SourceSpec(raw.stem, str(raw), raw.parent.name, "raw download")
        for entry in p.iter_playlist_file(raw, source):
            slot = int(p.classify_vod(entry) is not None)
            sections[slot] = p._write_playlist_entry(
                (live, movies)[slot],
                entry,
                rich_titles=False,
                current_section=sections[slot],
            )
            counts[slot] += 1
    return counts


def _collect(spec: p.SourceSpec, stage: Path) -> list[int]:
    if not p.host_allowed(urlsplit(spec.url).hostname or ""):
        raise ValueError("fora da lista permitida")
    item = p.fetch_one_source(spec, stage / "raw", p.DEFAULT_FETCH_TIMEOUT)
    if not fresh(item):
        raise ValueError("coleta incompleta")
    counts = _split(Path(str(item["file"])), spec, stage)
    if not counts[1]:
        raise ValueError("lista sem VOD")
    return counts


def _stage(specs: list[p.SourceSpec], evidence: dict[str, Any] | None = None) -> None:
    """Grava uma geração nova e troca o ponteiro único das duas metades.

    Na migração (``evidence``) qualquer divergência cancela tudo. Na coleta
    semanal, a fonte que falhou conserva a geração anterior dela: uma lista
    fora do ar não pode segurar o Cinema inteiro. Só a falha de todas cancela.
    """
    root = _root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="generation-", dir=root))
    index = _index()
    previous = {r["generation"] for r in index.values()}
    collected = 0
    try:
        for spec in specs:
            key = url_fingerprint(spec.url)
            if evidence is not None:
                row = evidence[key]
                counts = _split(Path(row["file"]), spec, stage)
                if counts != [row["linear"], row["vod"]]:
                    raise ValueError("inventário VOD divergente")
            else:
                try:
                    counts = _collect(spec, stage)
                except (OSError, ValueError) as exc:
                    p.feedback(
                        f"VOD semanal: {_safe_name(spec.name)}: {exc}; "
                        + (
                            f"mantida a coleta de {index[key]['measured_at']}"
                            if key in index
                            else "sem coleta anterior"
                        ),
                        level="warn",
                    )
                    continue
            collected += 1
            index[key] = dict(
                id=key,
                generation=stage.name,
                linear=counts[0],
                vod=counts[1],
                measured_at=p.today_str(),
            )
        if not collected:
            raise ValueError("nenhuma fonte VOD foi coletada")
        # O download bruto já virou as duas metades: guardá-lo dobraria o disco.
        shutil.rmtree(stage / "raw", ignore_errors=True)
        p.atomic_write_json(root / "current.json", index)
    except BaseException:
        shutil.rmtree(stage)
        raise
    # A lista pode crescer por migrações parciais. Nunca apague uma geração
    # que ainda serve a outra fonte.
    for old in previous - {r["generation"] for r in index.values()}:
        if re.fullmatch(r"generation-[a-z0-9_]+", old):
            shutil.rmtree(root / old, ignore_errors=True)


def refresh() -> dict[str, Any]:
    """Executado pelo runner que já detém o lock global."""
    specs = active_specs()
    if not specs:
        return {}
    _unique(specs)
    _stage(specs)
    return p.normalize_playlist(scope="vod")


def _unique(specs: list[p.SourceSpec]) -> None:
    if len({s.url for s in specs}) != len(specs) or len(
        {p.slugify(s.name) for s in specs}
    ) != len(specs):
        raise ValueError("correspondência de fonte ambígua")


def migrate(apply: bool) -> dict[str, Any]:
    import fcntl

    lock = Path(
        os.environ.get(
            "STREAMWORKS_PIPELINE_LOCK", "/run/lock/streamworks-pipeline.lock"
        )
    )
    with lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("pipeline ocupado; tente depois do job") from exc
        return _migrate(apply)


def _migrate(apply: bool) -> dict[str, Any]:
    src, dst = p.CONFIG_DIR / LINEAR, p.CONFIG_DIR / VOD
    before, original = _text(src), _text(dst)
    target = original
    rows = [
        (line, s)
        for line in before.splitlines(keepends=True)
        if (s := p.parse_source_line(line))
    ]
    active = p.load_specs(dst)
    _unique(active)
    existing = {s.url: s for s in active}
    urls = {s.url for _, s in rows}
    _unique([s for _, s in rows] + [s for s in active if s.url not in urls])
    today = p.today_str()
    report = p.read_json_file(p.REPORTS_DIR / today / "merge.json", {})
    samples = report.get("source_files", []) if not report.get("dry_run") else []
    by_id = {r["id"]: r for r in samples if r.get("id")}
    frequency = Counter(r.get("id") for r in samples)
    revision_before = url_fingerprint(before)
    pending = _root() / "transfer.json"
    # Uma duplicata criada por edição manual nunca autoriza remoção.
    if urls.intersection(existing):
        if p.read_json_file(pending, {}) != {
            "source": revision_before,
            "destination": url_fingerprint(original),
        }:
            raise ValueError("destino divergente ou sem transferência pendente")
        inventories("linear", strict=True)
        inventories("vod", strict=True)
    selected = []
    added = []
    for line, spec in rows:
        key = url_fingerprint(spec.url)
        if spec.url not in existing:
            row = by_id.get(key)
            if not row or not row.get("vod") or row["vod"] < 9 * row["linear"]:
                continue
            raw = _raw(p.RAW_DIR / today, spec)
            if (
                frequency[key] != 1
                or row.get("revision") != revision_before
                or row.get("measured_at") != today
                or row.get("capped_at")
                or row["linear"] < 0
                or row["vod"] < 1
                or str(raw) != row["file"]
                or not raw.is_file()
                or digest(raw) != row.get("sha256")
            ):
                raise ValueError("medição ausente, ambígua ou desatualizada")
            added.append(spec)
            if target and not target.endswith(("\n", "\r")):
                target += "\n"
            target += line
        selected.append(line)
    result = {"move": [_safe_name(line) for line in selected], "apply": apply}
    if not apply or not selected:
        return result
    if added:
        _stage(added, by_id)
    # A coleta acima demora e fica fora da trava; a conferência, dentro.
    with runtime_config.locked(p.CONFIG_DIR):
        if _text(src) != before or _text(dst) != original:
            raise ValueError("configuração alterada durante a migração")
        if added:
            backup = Path(tempfile.mkdtemp(prefix="backup-", dir=_root()))
            _write(backup / LINEAR, before)
            _write(backup / VOD, original)
            p.atomic_write_json(
                pending,
                {
                    "source": revision_before,
                    "destination": url_fingerprint(target),
                },
            )
            _write(dst, target)
        if _text(src) != before or _text(dst) != target:
            raise ValueError("configuração alterada durante a transferência")
        _write(
            src,
            "".join(
                line
                for line in before.splitlines(keepends=True)
                if line not in selected
            ),
        )
        pending.unlink(missing_ok=True)
    return result


def origins(manifest: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Um arquivo deduplicado não prova qual das origens deve sair."""
    if not isinstance(manifest, list):
        return {}
    manifest = [row for row in manifest if isinstance(row, dict)]
    counts = Counter(row.get("file") for row in manifest)
    fields = ("id", "version", "revision", "measured_at", "sha256")
    return {
        row["file"]: {k: row[k] for k in fields}
        for row in manifest
        if row.get("file")
        and counts[row["file"]] == 1
        and fresh(row)
        and all(k in row for k in fields)
    }


def record_health(report: Mapping[str, Any]) -> None:
    """Nunca usar o total publicado como numerador: ele inclui inferências."""
    specs = active_specs()
    _unique(specs)
    ranking = {r["source"]: r for r in report.get("source_ranking", [])}
    rows = {}
    for spec in specs:
        row = ranking.get(p.slugify(spec.name), {})
        rows[url_fingerprint(spec.url)] = dict(
            tested=row.get("fresh_tested", 0),
            valid=row.get("fresh_valid", 0),
            assumed=row.get("assumed", 0),
            skipped=row.get("not_tested", 0),
        )
    p.atomic_write_json(
        p.DATA_DIR / "vod-validated" / report["today"] / "sources.json", rows
    )


def suggestions(
    day: str | None, minimum: int, threshold: float, runs: int = 1, min_runs: int = 1
) -> list[dict[str, object]]:
    root = p.DATA_DIR / "vod-validated"
    days = [day] if day else p.available_report_days(root)[-max(1, runs) :]
    history = [p.read_json_file(root / d / "sources.json", {}) for d in days]
    results: list[dict[str, object]] = []
    for line in _text(p.CONFIG_DIR / VOD).splitlines():
        spec = p.parse_source_line(line)
        if not spec:
            continue
        key = url_fingerprint(spec.url)
        rates = [
            100 * row["valid"] / row["tested"]
            for report in history
            if (row := report.get(key)) and row["tested"] >= max(1, minimum)
        ]
        if (
            len(rates) >= max(1, min_runs)
            and (rate := sum(rates) / len(rates)) < threshold
        ):
            results.append(
                dict(
                    name=_safe_name(line),
                    id=key,
                    file=VOD,
                    success_rate=rate,
                    reason="low_rate",
                    runs=len(rates),
                )
            )
    return results


def quarantine(items: list[dict[str, object]], day: str) -> int:
    """Comenta as fontes pela mesma escrita da UI, com motivo e auditoria."""
    if any(item.get("file") != VOD for item in items):
        raise ValueError("não misture listas em uma quarentena")
    rates = {item["id"]: item["success_rate"] for item in items}
    rows = config_entities.list_items("vod_sources", p.CONFIG_DIR)["items"]
    changed = 0
    for row in rows:
        rate = rates.get(url_fingerprint(row["url"]))
        if rate is None or row["state"] != "active":
            continue
        config_entities.apply(
            "vod_sources",
            p.CONFIG_DIR,
            {
                "action": "state",
                "id": row["id"],
                "state": "quarantine",
                "reason": f"{rate:.0f}% valido {day}",
            },
            data_dir=p.DATA_DIR,
            actor="quarantine-check",
        )
        changed += 1
    return changed
