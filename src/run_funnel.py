"""Funil de um run: o que entra e o que sai de cada estágio (AUD-19).

O pipeline grava cada estágio no ``run-<run_id>.json`` e o tempo de cada fase
em ``run-progress/<run_id>.json``, mas conta só URLs. Este módulo junta esses
arquivos num ``funnel-<run_id>.json`` com URLs, canais (cards do índice) e
títulos (VOD), as perdas de cada degrau com o motivo e o tempo por fase. É a
régua dos benchmarks do S00: toda correção mede antes e depois por ele.

O último degrau, "o usuário conseguiu assistir?", vem dos clientes: a seção
``playback`` é gravada depois, a cada ciclo da publicação, com o que eles
relataram (``playback_stats.py``, ``--refresh-playback``).

A seção ``consumo`` (``run_consumption.py``, PIPE-08) mede o que o usuário
encontra: logo e guia por canal, capa e ficha por título. A seção ``addons``
conta os títulos que os addons acrescentaram ao VOD do run (AUD-32).

Só lê artefatos do run; não faz rede e não toca no catálogo.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import json
import sqlite3
import sys
import time
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import hub_guide
import playback_stats
import run_consumption
import validation_outcome

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
# Classes de falha que não entram como falha: o stream funciona ou nem foi
# testado. O DRM já aparece em ``not_tested_reasons``; contá-lo de novo
# quebraria o fechamento entrada = saída + perdas. A definição é a do
# ``validation_outcome`` (AUD-20).
_NOT_A_LOSS = validation_outcome.NOT_A_LOSS


def _int(value: object) -> int:
    try:
        return int(value or 0)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 0


def _clean(counts: Mapping[str, object]) -> dict[str, int]:
    """Contagens positivas, da maior para a menor."""
    items = [(key, _int(value)) for key, value in counts.items()]
    return dict(sorted(((k, v) for k, v in items if v > 0), key=lambda kv: -kv[1]))


def _stage(
    name: str, entrada: int, saida: int, perdas: Mapping[str, object], **extra: Any
) -> dict[str, Any]:
    clean = _clean(perdas)
    return {
        "stage": name,
        "entrada": entrada,
        "saida": saida,
        "perdas": clean,
        "perdas_total": sum(clean.values()),
        **extra,
    }


def _fetch_stage(fetch: Mapping[str, Any]) -> dict[str, Any]:
    ok = _int(fetch.get("ok")) + _int(fetch.get("recovered"))
    return _stage(
        "fontes",
        _int(fetch.get("total")),
        ok,
        {"falha": fetch.get("fail"), "backoff": fetch.get("backoff_skipped")},
        recuperadas_do_raw_anterior=_int(fetch.get("recovered")),
    )


def _merge_stage(merge: Mapping[str, Any]) -> dict[str, Any]:
    ingest = merge.get("catalog_ingest") or {}
    entries_in = _int(ingest.get("entries")) or (
        _int(merge.get("entries")) + _int(merge.get("canonical_duplicates"))
    )
    # Duplicata é a mesma URL repetida em outra lista: não é perda de conteúdo.
    return _stage(
        "merge",
        entries_in,
        _int(merge.get("entries")),
        {},
        duplicatas=_int(merge.get("canonical_duplicates")),
        vod_separado=_int((merge.get("vod") or {}).get("kept")),
    )


def _normalize_stage(normalize: Mapping[str, Any]) -> dict[str, Any]:
    dropped = _int(normalize.get("dropped"))
    blocked = _int(normalize.get("dropped_blocked_host"))
    non_stream = _int(normalize.get("dropped_non_stream"))
    garbage = _int(normalize.get("dropped_garbage_title"))
    entries_out_total = _int(normalize.get("entries_out_total"))
    vod = _int(normalize.get("vod_entries"))
    country = _int(normalize.get("dropped_country_scope"))
    return _stage(
        "normalize",
        _int(normalize.get("entries_in")),
        _int(normalize.get("entries_out")),
        {
            "host_bloqueado": blocked,
            "nao_stream": non_stream,
            "titulo_invalido": garbage,
            # Filtros de ``filters.txt``, esquema inválido e repetição tardia.
            "filtro_ou_repeticao": max(0, dropped - blocked - non_stream - garbage),
            "fora_do_escopo_de_pais": country,
        },
        vod_separado=vod if entries_out_total else 0,
        escopo_de_pais=list(normalize.get("country_scope") or []),
        pais_herdado_da_fonte=_int(normalize.get("country_from_source")),
        pais_do_indice=_int(normalize.get("country_from_index")),
    )


def _validate_stage(validate: Mapping[str, Any]) -> dict[str, Any]:
    total = _int(validate.get("total_checked"))
    valid = _int(validate.get("valid"))
    losses: dict[str, object] = {}
    for reason, count in (validate.get("not_tested_reasons") or {}).items():
        losses[f"nao_testado:{reason}"] = count
    for cls, count in (validate.get("failure_classes") or {}).items():
        if cls == "transient":
            # AUD-04: sai do funil sem veredito; não é falha do stream.
            losses["inconclusivo"] = count
        elif cls not in _NOT_A_LOSS:
            losses[f"falha:{cls}"] = count
    tested = total - _int(validate.get("not_tested"))
    return _stage(
        "validacao",
        total,
        valid,
        losses,
        testadas=tested,
        do_cache=_int(validate.get("cache_hits")),
        frescas=_int(validate.get("fresh_tested")),
        frescas_validas=_int(validate.get("fresh_valid")),
        # AUD-20: o total de transitórios é um só, o mesmo do gate da full;
        # ``transient_unresolved`` é a parte que foi adiada à 2ª passagem.
        transitorias=validation_outcome.transient_total(validate),
        transitorias_nao_resolvidas=_int(validate.get("transient_unresolved")),
        segunda_passagem={
            "tentadas": _int(validate.get("deferred_retries_attempted")),
            "recuperadas": _int(validate.get("deferred_retries_recovered")),
        },
    )


def _publish_stage(validate: Mapping[str, Any]) -> dict[str, Any]:
    hysteresis = validate.get("hysteresis") or {}
    return _stage(
        "publicacao",
        _int(validate.get("valid")),
        _int(validate.get("published")),
        {},
        segurados_pela_histerese=_int(hysteresis.get("held")),
    )


def card_funnel(cards: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Canais (cards do índice): quantos têm variante ok e por que os outros não."""
    total = with_ok = 0
    without_ok: collections.Counter[str] = collections.Counter()
    variants: collections.Counter[str] = collections.Counter()
    for card in cards:
        total += 1
        healths = collections.Counter(
            str(v.get("health") or "desconhecido") for v in card.get("variants") or []
        )
        variants.update(healths)
        if healths.get("ok"):
            with_ok += 1
            continue
        if not healths:
            without_ok["sem_variantes"] += 1
            continue
        # O motivo do card é o estado da maioria das variantes dele.
        without_ok[max(healths.items(), key=lambda kv: (kv[1], kv[0]))[0]] += 1
    return {
        "cards": total,
        "com_variante_ok": with_ok,
        "sem_variante_ok": dict(without_ok.most_common()),
        "variantes": dict(variants.most_common()),
    }


def title_funnel(rows: Iterable[tuple[str, str, str]]) -> dict[str, Any]:
    """Títulos distintos do VOD: filmes por (título, ano), séries por série."""
    from iptv_vod_metadata import match_key  # noqa: PLC0415 (só no VOD)

    movies: set[tuple[str, int | None]] = set()
    series: set[str] = set()
    items = collections.Counter[str]()
    for kind, title, series_title in rows:
        items[kind] += 1
        if kind == "movie":
            movies.add(match_key(title))
        elif kind == "episode" and series_title:
            series.add(match_key(series_title)[0])
    return {
        "itens": dict(items.most_common()),
        "filmes_distintos": len(movies),
        "series_distintas": len(series),
    }


def phase_seconds(phases: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Tempo de parede somado por fase (``validate.probes``, ``merge.catalog_persist``)."""
    totals: dict[str, dict[str, Any]] = {}
    for phase in phases:
        try:
            start = datetime.fromisoformat(str(phase["started_at"]))
            end = datetime.fromisoformat(str(phase["finished_at"]))
        except (KeyError, ValueError):
            continue
        row = totals.setdefault(str(phase.get("stage", "")), {"seconds": 0.0, "n": 0})
        row["seconds"] = round(row["seconds"] + (end - start).total_seconds(), 1)
        row["n"] += 1
    return dict(sorted(totals.items(), key=lambda kv: -kv[1]["seconds"]))


def build_funnel(
    run_report: Mapping[str, Any],
    phases: Iterable[Mapping[str, Any]] = (),
    cards: Iterable[Mapping[str, Any]] | None = None,
    titles: Iterable[tuple[str, str, str]] | None = None,
    index_health: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    stages_in = run_report.get("stages") or {}
    stages: list[dict[str, Any]] = []
    builders = (
        ("fetch", _fetch_stage),
        ("merge", _merge_stage),
        ("normalize", _normalize_stage),
        ("validate", _validate_stage),
    )
    for key, builder in builders:
        if isinstance(stages_in.get(key), Mapping):
            stages.append(builder(stages_in[key]))
    if isinstance(stages_in.get("validate"), Mapping):
        stages.append(_publish_stage(stages_in["validate"]))
    timings = run_report.get("stage_timings") or {}
    funnel: dict[str, Any] = {
        "schema": SCHEMA,
        "run_id": run_report.get("run_id", ""),
        "run_kind": run_report.get("run_kind", ""),
        "started_at": run_report.get("started_at", ""),
        "finished_at": run_report.get("finished_at", ""),
        "stages": stages,
        "stage_seconds": {
            name: row.get("duration_seconds")
            for name, row in timings.items()
            if isinstance(row, Mapping)
        },
        "phase_seconds": phase_seconds(phases),
    }
    if cards is not None:
        funnel["canais"] = card_funnel(cards)
    if index_health is not None and isinstance(stages_in.get("validate"), Mapping):
        # AUD-20: o "ok" do índice e o do validate têm a mesma definição.
        funnel["concordancia_ok"] = validation_outcome.ok_agreement(
            stages_in["validate"], index_health
        )
    if titles is not None:
        funnel["titulos"] = title_funnel(titles)
    return funnel


# --------------------------------------------------------------------- E/S


def find_run_report(data_dir: Path, run_id: str) -> Path | None:
    """O daily e a full gravam em ``reports/``; o VOD, em ``vod-reports/``."""
    for folder in ("reports", "vod-reports"):
        matches = sorted((data_dir / folder).glob(f"*/run-{run_id}.json"))
        if matches:
            return matches[-1]
    return None


def load_phases(data_dir: Path, run_id: str) -> list[dict[str, Any]]:
    path = data_dir / "run-progress" / f"{run_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    phases = data.get("phase_timings") if isinstance(data, dict) else None
    return list(phases) if isinstance(phases, list) else []


def load_cards(index_path: Path, run_id: str) -> list[dict[str, Any]] | None:
    """Cards do índice, só quando ele é do mesmo run."""
    if not index_path.is_file():
        return None
    uri = f"file:{index_path}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
        if meta.get("run_id") != run_id:
            return None
        return [
            {
                "genre": genre or "",
                "logo": logo or "",
                "variants": json.loads(variants or "[]"),
            }
            for genre, logo, variants in conn.execute(
                "SELECT genre, logo, variants FROM cards"
            )
        ]


def load_index_health(index_path: Path, run_id: str) -> dict[str, int] | None:
    """Saúde por URL gravada pelo índice do mesmo run (``health_urls``)."""
    if not index_path.is_file():
        return None
    uri = f"file:{index_path}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    if meta.get("run_id") != run_id:
        return None
    try:
        health = json.loads(meta.get("health_urls") or "")
    except ValueError:
        return None
    return (
        {str(k): _int(v) for k, v in health.items()}
        if isinstance(health, dict)
        else None
    )


def load_titles(vod_db: Path) -> list[tuple[str, str, str]] | None:
    if not vod_db.is_file():
        return None
    with (
        contextlib.closing(sqlite3.connect(f"file:{vod_db}?mode=ro", uri=True)) as conn,
        conn,
    ):
        return [
            (str(kind), str(title), str(series_title))
            for kind, title, series_title in conn.execute(
                "SELECT kind, title, series_title FROM items"
            )
        ]


def write_funnel(data_dir: Path, report_path: Path, funnel: Mapping[str, Any]) -> Path:
    """Grava ao lado do relatório do run e atualiza ``run-state/latest-funnel-<kind>``."""
    out = report_path.with_name(f"funnel-{funnel['run_id']}.json")
    text = json.dumps(funnel, ensure_ascii=False, indent=2)
    out.write_text(text, encoding="utf-8")
    kind = str(funnel.get("run_kind") or "run")
    state = data_dir / "run-state" / f"latest-funnel-{kind}.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    tmp = state.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(state)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="run_funnel", description="funil de URLs, canais e títulos de um run"
    )
    parser.add_argument("run_id", nargs="?", default="", help="run a medir")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument(
        "--index", type=Path, default=None, help="padrão: <data>/channel_index.db"
    )
    parser.add_argument("--vod-db", type=Path, default=None, help="vod.db do run VOD")
    parser.add_argument(
        "--guide", type=Path, default=None, help="padrão: <data>/guide/index.json.gz"
    )
    parser.add_argument("--stdout", action="store_true", help="só imprime, não grava")
    parser.add_argument(
        "--refresh-playback",
        action="store_true",
        help="só grava as seções playback e addons nos funis que têm dados do host",
    )
    args = parser.parse_args(argv)
    if args.refresh_playback:
        print(f"funis atualizados: {playback_stats.refresh_funnels(args.data_dir)}")
        return 0
    if not args.run_id:
        parser.error("informe o run_id ou --refresh-playback")
    report_path = find_run_report(args.data_dir, args.run_id)
    if report_path is None:
        print(f"[erro] run-{args.run_id}.json não encontrado", file=sys.stderr)
        return 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    index_path = args.index or args.data_dir / "channel_index.db"
    cards = load_cards(index_path, args.run_id)
    funnel = build_funnel(
        report,
        load_phases(args.data_dir, args.run_id),
        cards,
        load_titles(args.vod_db) if args.vod_db else None,
        load_index_health(index_path, args.run_id),
    )
    consumption: dict[str, Any] = {}
    if cards is not None:
        guide_path = args.guide or args.data_dir / "guide" / "index.json.gz"
        consumption["linear"] = run_consumption.linear(
            cards,
            run_consumption.load_logo_report(report_path, args.run_id),
            hub_guide.read_snapshot(guide_path),
            time.time(),
        )
    vod = run_consumption.vod(args.vod_db) if args.vod_db else None
    if vod is not None:
        consumption["vod"] = vod
    if consumption:
        funnel["consumo"] = consumption
    funnel.update(playback_stats.sections_for_run(args.data_dir, args.run_id))
    if args.stdout:
        print(json.dumps(funnel, ensure_ascii=False, indent=2))
        return 0
    print(write_funnel(args.data_dir, report_path, funnel))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
