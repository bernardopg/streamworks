"""Reteste diário dos filmes mais procurados do Cinema (AUD-29).

O job de VOD é semanal e aceita por amostra a maior parte dos endereços, então
um filme que sai do ar ficava no Cinema até o run seguinte. Aqui um conjunto
pequeno é testado todo dia: as fontes dos filmes mais votados no TMDB, as
reproduções que falharam nos aparelhos e o que já vinha falhando.

O catálogo publicado não muda. O resultado é a lista ``vod-dead.json``, ao lado
do ponteiro da geração, que o ``VodCatalog`` aplica na leitura. Ela só vale para
a geração em que foi medida: o run semanal retesta esses endereços um a um
(``data/vod-recheck/``) e decide de novo.

O teste cobre uma fração do catálogo, mas uma conta de painel que cai leva junto
centenas de milhares de fontes. Por isso a origem (host e conta, por tipo de
mídia) que falha em quase todos os endereços testados sai inteira: primeiro só
dos títulos que têm outra fonte viva; no segundo dia, de todos.

O histórico assistido não sai do servidor que atende os aparelhos. Por isso a
procura vem dos votos do TMDB e dos relatos de falha, que trazem só o hash.
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from iptv_catalog import atomic_write_json

DEAD_FILE = "vod-dead.json"
SCHEMA = "streamworks_vod_dead_v1"
#: Relato de falha mais velho que isto já passou por um run semanal.
REPORT_MAX_AGE = 7 * 86400
#: Abaixo disto a proporção de falhas não diz nada sobre a rede.
MIN_SAMPLE = 50
#: Prova para condenar uma origem inteira: tantos testes, com esta falha mínima.
ORIGIN_SAMPLE = 20
ORIGIN_DOWN_PCT = 95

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
        or not isinstance(document.get("origins", {}), dict)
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


def origin(kind: str, url: str) -> str:
    """Hash de host, conta e tipo de mídia: a lista não leva endereço.

    O caminho dos painéis é ``/movie/<usuário>/<senha>/<id>``. Fora dele não há
    conta, e a origem é o host.
    """
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    parts = parsed.path.strip("/").split("/")
    panel = len(parts) >= 4 and parts[0].lower() in {"movie", "series", "live"}
    account = parts[1:3] if panel else []
    key = "\n".join((kind, parsed.netloc.lower(), *account))
    return hashlib.sha256(key.encode()).hexdigest()[:16]


class _Origins:
    """Quanto cada origem falhou hoje, com amostra própria das suspeitas."""

    def __init__(self, database: sqlite3.Connection, day: str) -> None:
        self._database = database
        self._random = random.Random(day)
        self.tested: Counter[str] = Counter()
        self.failed: Counter[str] = Counter()
        #: Itens de cada origem suspeita: ``(id do item, id do título)``.
        self.members: dict[str, list[tuple[str, str]]] = {}

    def add(self, kind: str, url: str, ok: bool) -> None:
        key = origin(kind, url)
        self.tested[key] += 1
        self.failed[key] += not ok

    def down(self, key: str) -> bool:
        tested = self.tested[key]
        return (
            tested >= ORIGIN_SAMPLE
            and self.failed[key] * 100 >= ORIGIN_DOWN_PCT * tested
        )

    def confirm(self, known: Iterable[str], probe: Probe) -> None:
        """Junta os itens das suspeitas e testa os tipos ainda sem prova.

        O reteste só vê filme. Quando os filmes de uma conta caem, os episódios
        dela ganham uma amostra em vez de herdar o resultado.
        """
        suspects = {key for key in self.tested if self.down(key)}
        suspects |= set(known)
        if not suspects:
            return
        sibling: dict[str, set[str]] = defaultdict(set)
        sample: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        members: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for item_id, title_id, kind, url, headers in self._database.execute(
            "SELECT id,title_id,kind,url,headers FROM items"
        ):
            key = origin(kind, url)
            members[key].append((item_id, title_id))
            sibling[origin("", url)].add(key)
            # Reservatório: amostra uniforme sem guardar o catálogo.
            if len(sample[key]) < ORIGIN_SAMPLE:
                sample[key].append((kind, url, headers))
            elif (slot := self._random.randrange(len(members[key]))) < ORIGIN_SAMPLE:
                sample[key][slot] = (kind, url, headers)
        accounts = [keys for keys in sibling.values() if keys & suspects]
        related = set().union(*accounts)
        self.members = {key: members[key] for key in related}
        pending = [
            row
            for key in sorted(related)
            if self.tested[key] < ORIGIN_SAMPLE
            for row in sample[key]
        ]
        answers = probe([(url, json.loads(headers)) for _, url, headers in pending])
        for kind, url, _ in pending:
            if (ok := answers.get(url)) is not None:
                self.add(kind, url, ok)


def _off_air(
    database: sqlite3.Connection,
    dead: set[str],
    doubtful: set[str],
    max_sources: int,
) -> tuple[dict[str, str], list[str]]:
    """Itens a esconder (com o título) e filmes e séries que ficaram sem fonte.

    ``dead`` some sempre. ``doubtful`` só some do título que tem outra fonte
    viva: o player deixa de começar pela que falha, e nada sai do Cinema.
    """
    if not dead and not doubtful:
        return {}, []
    query = "SELECT id,title_id,series_id,source_rank FROM items"
    served = {
        title_id
        for item_id, title_id, _, rank in database.execute(query)
        if rank < max_sources and item_id not in dead and item_id not in doubtful
    }
    items: dict[str, str] = {}
    lost: set[str] = set()
    alive: set[str] = set()
    for item_id, title_id, series_id, rank in database.execute(query):
        if item_id in dead or (item_id in doubtful and title_id in served):
            items[item_id] = title_id
            lost.add(series_id or title_id)
        elif rank < max_sources:
            alive.add(series_id or title_id)
    return items, sorted(lost - alive)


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
    volta assim que abre. A origem que caiu inteira segue a mesma regra, mas já
    no primeiro dia cede a vez às fontes vivas. Se a maior parte do resto falhar
    de uma vez, o problema é a rede daqui: nada muda.
    """
    day = (today or date.today()).isoformat()
    previous = load_dead(dead_path, run_id)
    failing: dict[str, dict[str, str]] = dict(previous.get("failing", {}))
    known: dict[str, dict[str, str]] = dict(previous.get("origins", {}))
    hashes = reported_hashes(reports_dir)

    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='titles'"
        ).fetchone():
            return {"skipped": "catálogo sem agrupamento por título"}
        chosen = set(popular_titles(db, metadata_db, titles))
        popular = len(chosen)
        chosen |= _title_ids(db, hashes, failing)
        sources = [
            (item_id, kind, url, json.loads(headers))
            for title_id in sorted(chosen)
            for item_id, kind, url, headers in db.execute(
                "SELECT id,kind,url,headers FROM items WHERE title_id=? "
                "AND source_rank<? ORDER BY source_rank",
                (title_id, max_sources),
            )
        ]
        answers = probe([(url, headers) for _, _, url, headers in sources])
        checked = {url: kind for _, kind, url, _ in sources if url in answers}
        origins = _Origins(db, day)
        for url, kind in checked.items():
            origins.add(kind, url, answers[url])

        failed = sum(not ok for ok in answers.values())
        summary: dict[str, Any] = {
            "run_id": run_id,
            "titles": len(chosen),
            "popular": popular,
            "reported": len(hashes),
            "tested": len(answers),
            "failed": failed,
        }
        # Uma conta grande que cai não é falha da rede daqui, desde que as
        # outras origens sirvam de testemunha.
        witnesses = [
            answers[url]
            for url, kind in checked.items()
            if not origins.down(origin(kind, url))
        ]
        if len(witnesses) < MIN_SAMPLE:
            witnesses = list(answers.values())
        broken = sum(not ok for ok in witnesses)
        if len(witnesses) >= MIN_SAMPLE and broken * 100 > max_failure_pct * len(
            witnesses
        ):
            return {**summary, "skipped": "falhas demais: provável problema de rede"}

        origins.confirm(known, probe)
        fallen: dict[str, dict[str, str]] = {}
        for key in origins.members:
            if origins.down(key):
                first = known.get(key, {}).get("first", day)
                fallen[key] = {"first": first, "last": day}
            elif key in known and origins.failed[key] == origins.tested[key]:
                # Host pulado, ou poucas respostas e nenhuma boa: vale a prova
                # anterior.
                fallen[key] = known[key]

        addresses: dict[str, str] = {}
        for item_id, _, url, _ in sources:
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
        doubtful: set[str] = set()
        for key, value in fallen.items():
            group = dead if value["last"] > value["first"] else doubtful
            group.update(item_id for item_id, _ in origins.members[key])
        # Fonte viva de origem caída (até 5% da amostra) continua no ar.
        answering = {item_id for item_id, _, url, _ in sources if answers.get(url)}
        items, gone = _off_air(db, dead - answering, doubtful - answering, max_sources)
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
            "origins": fallen,
            "items": items,
            "titles": gone,
        },
    )
    return {
        **summary,
        "failing": len(failing),
        "origins_down": len(fallen),
        "dead_sources": len(items),
        "hidden_titles": len(gone),
    }
