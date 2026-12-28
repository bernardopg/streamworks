"""Nome dos episódios do Cinema (ATV-23).

A página da série listava os episódios só por número. O nome tem duas origens:
o título que a fonte escreveu ("Série S01E02 - O Nome") e a temporada no TMDB.
A fonte vem primeiro, porque descreve o arquivo que vai tocar; o TMDB completa
o que falta. Sem nenhum dos dois o campo ``episode_title`` é ``null``: quem
escreve "Episódio N" é o cliente.

As temporadas ficam no cache de fichas (``vod_metadata.db``, tipo
``episodes``), que já vai ao host de publicação. Assim o nome aparece sem
refazer o snapshot.
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

import cinema_sections
from iptv_vod import _EPISODE_RE
from iptv_vod_metadata import (
    FOUND_TTL_DAYS,
    MISS_TTL_DAYS,
    MetadataCache,
    TmdbClient,
    lookup_cached,
    match_key,
)

#: Tipo das temporadas no cache; a chave é ``id da série no TMDB:temporada``.
KIND = "episodes"
#: Séries consultadas por run, no máximo duas chamadas cada (pt-BR e en-US).
SERIES_BUDGET = 500
#: O run não espera mais que isto pelos nomes; o resto fica para o seguinte.
MAX_SECONDS = 120.0
#: Limite do ``append_to_response`` do TMDB: a série inteira sai numa chamada.
SEASONS_PER_CALL = 20

#: ``{temporada: {episódios sem nome na fonte}}`` de uma série.
Seasons = dict[int, set[int]]

_SEPARATORS = " \t-–—:·|_"
_QUOTES = "\"'“”‘’`´"
#: Marca de áudio, qualidade ou ano entre colchetes: não é nome.
_TAG_RE = re.compile(
    r"[\[(]\s*(?:l|leg|legendado|d|dub|dublado|dual(?:[ ._-]*[aá]udio)?|nacional"
    r"|4k|uhd|fhd|hd|sd|h?26[45]|hevc|\d{3,4}p|(?:19|20)\d{2})\s*[\])]",
    re.IGNORECASE,
)
#: As mesmas marcas soltas no fim do título.
_TAIL_RE = re.compile(
    r"(?:^|[\s\-–—|])(?:legendado|dublado|dual[ ._-]*[aá]udio|4k|uhd|fhd"
    r"|full[ ._-]*hd|hd|sd|\d{3,4}p)$",
    re.IGNORECASE,
)
#: Nome de arquivo de release: nada nele separa o nome do episódio do resto.
_RELEASE_RE = re.compile(
    r"\b(?:x26[45]|web[ ._-]?(?:dl|rip)|blu[ ._-]?ray|hdtv|mkv|mp4|avi)\b",
    re.IGNORECASE,
)
#: "Episódio 5" é o número outra vez. O TMDB devolve isso quando não tem o nome.
_PLACEHOLDER_RE = re.compile(
    r"(?:(?:epis[oó]dio|episode|ep|e|cap[ií]tulo|chapter|cap)[\s.:#-]*\d+"
    r"|\d{1,3})?",
    re.IGNORECASE,
)


def real_name(value: object) -> str | None:
    """O nome sem espaços sobrando, ou ``None`` quando ele só repete o número."""
    name = " ".join(str(value or "").split())
    return None if _PLACEHOLDER_RE.fullmatch(name) else name


def _trim(value: str) -> str:
    """Tira separadores das pontas e as marcas soltas do fim."""
    # O ponto do fim fica: "S.O.S." e "E agora..." são nomes.
    value = value.lstrip(_SEPARATORS + ".").rstrip(_SEPARATORS)
    while tail := _TAIL_RE.search(value):
        value = value[: tail.start()].rstrip(_SEPARATORS)
    return value


def _untagged(value: str) -> str:
    return _trim(_TAG_RE.sub(" ", value))


def _drop_series(name: str, series: Iterable[str]) -> str:
    """Tira o nome da série repetido na frente: "Série - Nome" vira "Nome".

    Só com separador depois, para "Lost no Espaço" não virar "no Espaço".
    """
    for title in series:
        found = re.match(
            rf"[{_QUOTES}]*{re.escape(title)}[{_QUOTES}]*\s*"
            r"(?=[-–—:·|]|$|[ST]\d{1,3}[ ._-]*E\d)",
            name,
            re.IGNORECASE,
        )
        if title and found:
            return _trim(name[found.end() :])
    return name


def source_name(
    title: str, season: int | None, episode: int | None, series: Iterable[str] = ()
) -> str | None:
    """Nome do episódio escrito no título da fonte, se houver.

    Vale o que vem depois do código do próprio episódio: em "4x4 Sob Medida
    S01E02 - Rampa", o "4x4" é nome da obra.
    """
    if episode is None:
        return None
    for code in _EPISODE_RE.finditer(title):
        groups = code.groupdict()
        number = groups["e1"] or groups["e2"] or groups["e3"] or groups["e4"]
        own_season = groups["s1"] or groups["s2"] or groups["s3"]
        if int(number) != episode or (
            own_season and int(own_season) != (1 if season is None else season)
        ):
            continue
        rest = title[code.end() :]
        if _RELEASE_RE.search(rest):
            return None
        written = _untagged(rest)
        if real_name(written) is None:
            return None  # o caso comum, "Série S01E02": nem olha os nomes
        names = sorted(
            {_untagged(name) for name in (title[: code.start()], *series)},
            key=lambda name: (-len(name), name),
        )
        name = _drop_series(written, names)
        again = _EPISODE_RE.match(name)
        if again and not again.group("s2"):
            # "Série S01E01 - Série S01E01 - Nome": o código repetido também sai.
            name = _drop_series(_trim(name[again.end() :]), names)
        return real_name(name)
    return None


def attach(
    items: list[dict[str, Any]],
    series: Mapping[str, Any],
    season: int,
    cache: Path | None = None,
) -> None:
    """Grava ``episode_title`` em cada episódio de uma temporada.

    Qualquer cópia serve: a melhor fonte para tocar nem sempre é a que traz o
    nome. O que nenhuma traz vem de ``cache``, pela ficha da série.
    """
    meta = series.get("meta") or {}
    names = [
        str(name)
        for name in (series["title"], meta.get("title"), meta.get("original_title"))
        if name
    ]
    for item in items:
        titles = [item["title"], *(s["title"] for s in item.get("sources", ()))]
        item["episode_title"] = next(
            (
                name
                for title in titles
                if (name := source_name(str(title), season, item["episode"], names))
            ),
            None,
        )
    unnamed = [item for item in items if item["episode_title"] is None]
    if cache is None or not unnamed or not meta.get("tmdb_id"):
        return
    key = _season_key(meta["tmdb_id"], season)
    known = lookup_cached(cache, KIND, [key]).get(key, {}).get("names", {})
    for item in unnamed:
        item["episode_title"] = known.get(str(item["episode"]))


def _season_key(tmdb_id: int, season: int) -> str:
    return f"{tmdb_id}:{season}"


def unnamed_episodes(vod_db: Path, cache: Path) -> dict[int, Seasons]:
    """Episódios do catálogo sem nome em nenhuma fonte, por id da série no TMDB."""
    with closing(sqlite3.connect(f"file:{vod_db}?mode=ro", uri=True)) as connection:
        titles = {
            str(series_id): str(title)
            for series_id, title, genre in connection.execute(
                "SELECT id,title,genre FROM series"
            )
            # A série adulta não usa ficha (nem a da homônima comum).
            if not cinema_sections.ADULT_GENRE.search(str(genre))
        }
        keys = {series_id: match_key(title) for series_id, title in titles.items()}
        sheets = lookup_cached(cache, "series", set(keys.values()))
        owners = {
            series_id: sheets[key]
            for series_id, key in keys.items()
            if sheets.get(key, {}).get("tmdb_id")
        }
        named: set[tuple[str, int, int]] = set()
        wanted: set[tuple[str, int, int]] = set()
        for series_id, season, episode, title in connection.execute(
            "SELECT DISTINCT series_id,COALESCE(season,1),episode,title FROM items "
            "WHERE kind='episode' AND episode IS NOT NULL"
        ):
            slot = (str(series_id), int(season), int(episode))
            sheet = owners.get(slot[0])
            if sheet is None or slot in named:
                continue
            names = [titles[slot[0]]] + [
                str(sheet[field])
                for field in ("title", "original_title")
                if sheet.get(field)
            ]
            if source_name(str(title), slot[1], slot[2], names):
                named.add(slot)
            else:
                wanted.add(slot)
    found: dict[int, Seasons] = defaultdict(lambda: defaultdict(set))
    for series_id, season, episode in wanted - named:
        found[int(owners[series_id]["tmdb_id"])][season].add(episode)
    return found


def fetch_names(
    client: TmdbClient, tmdb_id: int, seasons: Mapping[int, set[int]]
) -> dict[int, dict[str, str]]:
    """Nomes de cada temporada pedida, em pt-BR; o que faltar, em en-US.

    É a regra da sinopse. Sem tradução o TMDB responde "Episódio 5", que
    ``real_name`` descarta.
    """
    found: dict[int, dict[str, str]] = {season: {} for season in seasons}
    ordered = sorted(seasons)
    for start in range(0, len(ordered), SEASONS_PER_CALL):
        chunk = ordered[start : start + SEASONS_PER_CALL]
        for language in ("pt-BR", "en-US"):
            missing = [
                season
                for season in chunk
                if {str(number) for number in seasons[season]} - found[season].keys()
            ]
            if not missing:
                break
            data = client._get(
                f"/tv/{tmdb_id}",
                language=language,
                append_to_response=",".join(f"season/{number}" for number in missing),
            )
            for season in missing:
                sheet = (data or {}).get(f"season/{season}") or {}
                for episode in sheet.get("episodes") or []:
                    if name := real_name(episode.get("name")):
                        found[season].setdefault(str(episode["episode_number"]), name)
    return found


def enrich(
    vod_db: Path,
    cache: MetadataCache,
    client: TmdbClient,
    *,
    budget: int = SERIES_BUDGET,
    workers: int = 8,
    refresh: bool = False,
    max_seconds: float | None = MAX_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    log: Callable[[str], None] = print,
) -> dict[str, int]:
    """Busca no TMDB o nome dos episódios que nenhuma fonte escreveu.

    Vale a validade do cache: 180 dias para a temporada completa e 7 quando
    ainda falta nome, porque a série em exibição ganha episódios. Séries nunca
    consultadas vêm antes: a novela sem nomes no TMDB voltaria toda semana e
    gastaria o orçamento das outras.
    """
    now, stored = time.time(), cache.dated(KIND)
    pending: list[tuple[bool, int, int, Seasons]] = []
    for tmdb_id, seasons in unnamed_episodes(vod_db, cache.path).items():
        stale: Seasons = {}
        asked = True
        for season, episodes in seasons.items():
            fetched_at, payload = stored.get(_season_key(tmdb_id, season), (None, {}))
            complete = {str(n) for n in episodes} <= payload.get("names", {}).keys()
            days = FOUND_TTL_DAYS if complete else MISS_TTL_DAYS
            if refresh or fetched_at is None or fetched_at < now - days * 86400:
                stale[season] = episodes
                asked = asked and fetched_at is not None
        if stale:
            weight = sum(len(episodes) for episodes in stale.values())
            pending.append((asked, -weight, tmdb_id, stale))
    pending.sort(key=lambda entry: entry[:3])
    chosen = pending[:budget] if budget else pending
    summary = {"series": 0, "names": 0, "unnamed": 0, "errors": 0}

    def resolve(
        entry: tuple[bool, int, int, Seasons],
    ) -> dict[int, dict[str, str]] | None:
        try:
            return fetch_names(client, entry[2], entry[3])
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise
            return None
        except (URLError, TimeoutError, ValueError):
            return None

    workers = max(1, workers)
    started = clock()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(chosen), workers):
            if max_seconds is not None and clock() - started >= max_seconds:
                break
            batch = chosen[start : start + workers]
            for (_, _, tmdb_id, seasons), found in zip(
                batch, pool.map(resolve, batch), strict=True
            ):
                if found is None:
                    summary["errors"] += 1
                    continue
                summary["series"] += 1
                for season, names in found.items():
                    cache.store(
                        KIND,
                        _season_key(tmdb_id, season),
                        {"names": names} if names else None,
                    )
                    hits = sum(str(number) in names for number in seasons[season])
                    summary["names"] += hits
                    summary["unnamed"] += len(seasons[season]) - hits
    summary["left"] = len(pending) - summary["series"] - summary["errors"]
    log(
        "vod-episodes: {names} nomes em {series} séries, {unnamed} episódios sem "
        "nome no TMDB, {left} séries para o próximo run, {errors} erros".format(
            **summary
        )
    )
    return summary
