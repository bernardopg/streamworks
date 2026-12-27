"""Reteste diário dos filmes mais procurados do Cinema (AUD-29).

O job de VOD é semanal e aceita por amostra a maior parte dos endereços, então
um filme que sai do ar ficava no Cinema até o run seguinte. Aqui um conjunto
pequeno é testado todo dia: as fontes dos filmes mais votados no TMDB, as
reproduções que falharam nos aparelhos e o que já vinha falhando.

O catálogo publicado não muda. O resultado é a lista ``vod-dead.json``, ao lado
do ponteiro da geração, que o ``VodCatalog`` aplica na leitura. Ela só vale para
a geração em que foi medida: o run semanal retesta esses endereços um a um
(``data/vod-recheck/``) e decide de novo.

O histórico assistido não sai do servidor que atende os aparelhos. Por isso a
procura vem dos votos do TMDB e dos relatos de falha, que trazem só o hash.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

from iptv_catalog import atomic_write_json

DEAD_FILE = "vod-dead.json"
SCHEMA = "streamworks_vod_dead_v1"
#: Relato de falha mais velho que isto já passou por um run semanal.
REPORT_MAX_AGE = 7 * 86400
#: Abaixo disto a proporção de falhas não diz nada sobre a rede.
MIN_SAMPLE = 50

#: Recebe ``(url, headers)`` e devolve, por URL, se abriu. URL ausente do
#: resultado não foi testada (host pulado) e não conta como falha.
Probe = Callable[[list[tuple[str, dict[str, str]]]], Mapping[str, bool]]


def load_dead(path: Path, run_id: str) -> dict[str, Any]:
    """A lista medida nesta geração; vazia quando é de outra ou está ilegível."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if (
        not isinstance(document, dict)
        or document.get("schema") != SCHEMA
        or not run_id
        or document.get("run_id") != run_id
        or not all(isinstance(document.get(k), dict) for k in ("failing", "items"))
        or not isinstance(document.get("titles"), list)
    ):
        return {}
    return document


def reported_hashes(directory: Path, *, now: float | None = None) -> set[str]:
    """Hashes das URLs que falharam na reprodução nos últimos dias."""
    limit = (time.time() if now is None else now) - REPORT_MAX_AGE
    found: set[str] = set()
    for path in directory.glob("*.txt"):
        try:
            if path.stat().st_mtime >= limit:
                found.update(path.read_text(encoding="ascii").split())
        except (OSError, UnicodeDecodeError):
            continue
    return found


def popular_titles(
    database: sqlite3.Connection, metadata_db: Path, limit: int
) -> list[str]:
    """Filmes publicados com mais votos no TMDB, do mais votado para o menos."""
    if limit <= 0 or not metadata_db.is_file():
        return []
    votes: dict[int, int] = {}
    with closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True)) as meta:
        for (payload,) in meta.execute(
            "SELECT payload FROM meta WHERE kind='movie' AND status='found'"
        ):
            try:
                sheet = json.loads(payload)
                votes[int(sheet["tmdb_id"])] = int(sheet["vote_count"])
            except (ValueError, TypeError, KeyError):
                continue
    ranked = sorted(
        (-votes[tmdb_id], title_id)
        for title_id, tmdb_id in database.execute(
            "SELECT id,tmdb_id FROM titles WHERE adult=0 AND tmdb_id IS NOT NULL"
        )
        if votes.get(tmdb_id, 0) > 0
    )
    return [title_id for _, title_id in ranked[:limit]]


def _title_ids(
    database: sqlite3.Connection, hashes: set[str], item_ids: Iterable[str]
) -> set[str]:
    """Títulos dos endereços relatados e dos itens que já vinham falhando."""
    wanted = set(item_ids)
    if not hashes and not wanted:
        return set()
    return {
        title_id
        for item_id, title_id, url in database.execute(
            "SELECT id,title_id,url FROM items"
        )
        if item_id in wanted or hashlib.sha256(url.encode()).hexdigest() in hashes
    }


def recheck(
    *,
    database: Path,
    metadata_db: Path,
    run_id: str,
    dead_path: Path,
    reports_dir: Path,
    probe: Probe,
    max_sources: int,
    titles: int = 1000,
    max_failure_pct: float = 50.0,
    today: date | None = None,
) -> dict[str, Any]:
    """Testa o conjunto do dia e grava a lista de itens fora do ar.

    Sai do Cinema quem falhou em dois dias diferentes sem abrir entre eles, e
    volta assim que abre. Se a maior parte falhar de uma vez, o problema é a
    rede daqui: nada muda.
    """
    day = (today or date.today()).isoformat()
    previous = load_dead(dead_path, run_id)
    failing: dict[str, dict[str, str]] = dict(previous.get("failing", {}))
    hashes = reported_hashes(reports_dir)

    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='titles'"
        ).fetchone():
            return {"skipped": "catálogo sem agrupamento por título"}
        chosen = set(popular_titles(db, metadata_db, titles))
        popular = len(chosen)
        chosen |= _title_ids(db, hashes, failing)
        sources: dict[str, list[tuple[str, str, dict[str, str]]]] = {}
        for title_id in sorted(chosen):
            sources[title_id] = [
                (item_id, url, json.loads(headers))
                for item_id, url, headers in db.execute(
                    "SELECT id,url,headers FROM items WHERE title_id=? "
                    "AND source_rank<? ORDER BY source_rank",
                    (title_id, max_sources),
                )
            ]
        movies = {
            row[0]
            for row in db.execute(
                "SELECT id FROM titles WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(sorted(chosen)),),
            )
        }

    answers = probe([(url, head) for own in sources.values() for _, url, head in own])
    tested = len(answers)
    failed = sum(not ok for ok in answers.values())
    summary: dict[str, Any] = {
        "run_id": run_id,
        "titles": len(chosen),
        "popular": popular,
        "reported": len(hashes),
        "tested": tested,
        "failed": failed,
    }
    if tested >= MIN_SAMPLE and failed * 100 > max_failure_pct * tested:
        return {**summary, "skipped": "falhas demais: provável problema de rede"}

    addresses: dict[str, str] = {}
    for own in sources.values():
        for item_id, url, _ in own:
            addresses[item_id] = url
            if (ok := answers.get(url)) is None:
                continue
            if ok:
                failing.pop(item_id, None)
            else:
                failing[item_id] = {
                    "first": failing.get(item_id, {}).get("first", day),
                    "last": day,
                }
    # Fonte que deixou de ser visível não volta a ser testada nem escondida.
    failing = {key: value for key, value in failing.items() if key in addresses}
    dead = {key for key, value in failing.items() if value["last"] > value["first"]}
    items = {
        item_id: title_id
        for title_id, own in sources.items()
        for item_id, _, _ in own
        if item_id in dead
    }
    # Só filme sai da lista. Episódio sem fonte viva some da temporada dele.
    gone = sorted(
        title_id
        for title_id in movies
        if sources[title_id] and all(item[0] in dead for item in sources[title_id])
    )
    # O run semanal aceita por amostra: estes ele testa um a um. O nome próprio
    # não colide com os relatos do dia, que vêm do servidor.
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "recheck.txt").write_text(
        "".join(
            hashlib.sha256(addresses[key].encode()).hexdigest() + "\n"
            for key in sorted(failing)
        ),
        encoding="ascii",
    )
    atomic_write_json(
        dead_path,
        {
            "schema": SCHEMA,
            "run_id": run_id,
            "checked_on": day,
            "failing": failing,
            "items": items,
            "titles": gone,
        },
    )
    return {
        **summary,
        "failing": len(failing),
        "dead_sources": len(items),
        "hidden_titles": len(gone),
    }
