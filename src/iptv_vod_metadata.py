"""Enriquecimento de filmes e séries VOD com arte e ficha técnica do TMDB.

O resultado vive num cache SQLite próprio (``data/cache/vod_metadata.db``),
fora do snapshot VOD: assim não muda o hash de ``vod.db``, não exige revalidar
as ~285 mil URLs e aparece no Hub assim que o cache é preenchido. A chave é o
título normalizado por ``match_key``; o ``VodCatalog`` consulta o cache por
página.

A nota IMDb/Metascore/Rotten Tomatoes vem do OMDb quando ``OMDB_API_KEY``
existe. Nenhuma API sabe se *este* stream tem legenda, então ``audio_flag`` só
lê as marcas que as próprias listas colocam no título (``[L]``, ``Dublado``...).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from iptv_vod import _QUALITY_RE, _YEAR_RE, _fold

DEFAULT_CACHE_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "cache" / "vod_metadata.db"
)
DEFAULT_STATE_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "run-state"
    / "latest-vod-enrich.json"
)
TMDB_API = "https://api.themoviedb.org/3"
OMDB_API = "https://www.omdbapi.com/"
MIN_SCORE = 0.88
# AUD-27: falha retentada em 7 dias, não 30. A busca melhora (en-US, variante
# com "&") e o catálogo do TMDB cresce; 30 dias deixava a série sem ficha um mês.
MISS_TTL_DAYS = 7
FOUND_TTL_DAYS = 180
SEARCH_RESULTS = 10
#: Cortes do título tentados por série sem ficha (busca por pedaço, AUD-27).
SPLIT_MAX_CUTS = 4
#: Distância máxima entre o ano do título e o da ficha, a mesma da busca.
YEAR_TOLERANCE = 3
# AUD-25: ficha com nota do OMDb pendente vencia em 1 dia e refazia a busca
# TMDB inteira só para tentar o OMDb (14.653 fichas assim em 2026-12-10). A
# nota agora é buscada à parte por ``refresh_omdb``, que não toca no TMDB.
OMDB_DAILY_LIMIT = 900

_AUDIO_RE = re.compile(
    r"[\[(]\s*(?P<tag>l|leg|d|dub|dual)\s*[\])]"
    r"|\b(?P<word>legendado|dublado|dual[ ._-]*[aá]udio)\b",
    re.IGNORECASE,
)
_NOISE_RE = re.compile(r"[\[(][^\])]*[\])]|[^\w\s]", re.UNICODE)
# Rótulos de catálogo que não fazem parte do nome: "Série X S01", "Dorama Y",
# "Z T5", "W temporada 2". Sufixo "serie" fica: "Minha Série" é nome. Aplicado depois do _fold (minúsculo, sem acento).
_SERIES_NOISE_RE = re.compile(
    r"^(?:serie|series|dorama|novela|anime)\s+"
    r"|\s+(?:s\d{1,2}(?:\s*e\d{1,3})?|t\d{1,2}|temporada\s+\d{1,2})$"
)

Fetch = Callable[[str, dict[str, str]], Any]


def audio_flag(title: str) -> str:
    """Devolve ``legendado``/``dublado``/``dual`` a partir das marcas do título."""
    match = _AUDIO_RE.search(title)
    if not match:
        return ""
    value = (match.group("tag") or match.group("word") or "").casefold()
    if value.startswith("dual"):
        return "dual"
    if value in {"l", "leg", "legendado"}:
        return "legendado"
    return "dublado"


def match_key(title: str) -> tuple[str, int | None]:
    """Título dobrado sem qualidade, áudio, ano e pontuação, mais o ano achado."""
    title = title.split(" • VOD ·", 1)[0]
    year_match = _YEAR_RE.search(title)
    year = int(year_match.group(1)) if year_match else None
    cleaned = _AUDIO_RE.sub(" ", title)
    cleaned = _QUALITY_RE.sub(" ", cleaned)
    if year_match:
        cleaned = cleaned.replace(year_match.group(1), " ")
    cleaned = _NOISE_RE.sub(" ", cleaned)
    key = _SERIES_NOISE_RE.sub(" ", _fold(cleaned)).strip()
    if not key and year:
        # "1917": o ano é o título inteiro, não um sufixo.
        return str(year), None
    return key, year


def meta_key(key: str, year: int | None) -> str:
    """Chave da ficha no cache: ``título|ano`` quando o título tem ano (AUD-26).

    Até 2026-12-11 a chave era só o título, e "Ben-Hur" de 1959 e de 2016
    dividiam uma ficha. ``|`` não aparece em ``match_key``, que tira toda
    pontuação. Linhas antigas, só com o título, continuam valendo para quem
    não tem ano e, com ano compatível, para quem tem (``sheet_fits``).
    """
    return f"{key}|{year}" if year else key


def sheet_fits(year: int | None, sheet_year: int | None) -> bool:
    """A ficha antiga (sem ano na chave) serve para o título deste ano?"""
    return (
        year is None or sheet_year is None or abs(sheet_year - year) <= YEAR_TOLERANCE
    )


def _http_json(url: str, headers: dict[str, str], *, retries: int = 3) -> Any:
    for attempt in range(retries + 1):
        try:
            with urlopen(Request(url, headers=headers), timeout=15) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            exc.close()
            if exc.code == 404:
                return None
            if exc.code != 429 or attempt == retries:
                raise
            time.sleep(min(float(retry_after or 1), 10.0))
    return None  # pragma: no cover - o laço sempre retorna ou levanta


_CONNECTIVES = frozenset({"e", "and", "y", "et", "und"})


def _canon(text: str) -> str:
    """Forma de comparação: sem acento, pontuação e conectivos (AUD-27).

    "Lei e Ordem" e "Lei & Ordem: ..." diferiam só no conectivo, e a fonte
    perde acento ("Calca" por "Calça"). ``_fold`` já tira o acento; aqui o
    "&" vira espaço e o conectivo some dos dois lados.
    """
    folded = _fold(_NOISE_RE.sub(" ", text.replace("&", " ")))
    return " ".join(word for word in folded.split() if word not in _CONNECTIVES)


def _name_score(query: str, names: list[str]) -> float:
    canon_query = _canon(query)
    return max(
        (
            max(
                SequenceMatcher(None, query, candidate).ratio(),
                SequenceMatcher(None, canon_query, _canon(candidate)).ratio(),
            )
            for name in names
            for candidate in (match_key(name)[0], _fold(_NOISE_RE.sub(" ", name)))
        ),
        default=0.0,
    )


def _query_variants(key: str) -> list[str]:
    """Consultas extras: o conectivo " e " vira "&", como o TMDB costuma grafar."""
    variants: list[str] = []
    if " e " in f" {key} ":
        variants.append(" ".join("&" if w == "e" else w for w in key.split()))
    return variants


def _year(value: object) -> int | None:
    text = str(value or "")[:4]
    return int(text) if text.isdigit() else None


class TmdbClient:
    """Busca pt-BR com aceite por similaridade e detalhe em uma chamada."""

    def __init__(
        self, token: str, *, omdb_key: str = "", fetch: Fetch | None = None
    ) -> None:
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        self.omdb_key = omdb_key
        self.omdb_exhausted = False
        self.fetch: Fetch = fetch or _http_json

    def _get(self, path: str, **params: object) -> Any:
        query = urlencode({k: v for k, v in params.items() if v not in (None, "")})
        return self.fetch(f"{TMDB_API}{path}?{query}", self.headers)

    def lookup(self, kind: str, key: str, year: int | None) -> dict[str, Any] | None:
        # O ano da playlist costuma ser o da estreia em festival, enquanto o TMDB
        # pt-BR traz o lançamento local ("Marighella (2019)" vs 2021). Às vezes o
        # "ano" faz parte do nome ("Mulher-Maravilha 1984"). Por isso, sem acerto
        # estrito, tenta o ano dentro da busca e depois uma janela de ±3 anos.
        # Na última passada, os candidatos recusados pelo nome ainda são
        # comparados com os títulos alternativos do TMDB: a tradução da
        # playlist nem sempre é a pt-BR oficial ("Orações para Bobby" vs
        # "Rezando por Bobby"). Custa até 3 chamadas, e só para quem errou.
        passes: list[tuple[str, int | None, int | None, int]] = [(key, year, year, 1)]
        if year:
            passes += [(f"{key} {year}".strip(), None, None, 0), (key, None, year, 3)]
        for index, (query, year_param, check_year, tolerance) in enumerate(passes):
            if not query:
                continue
            best = self._search(
                kind,
                query,
                year_param,
                check_year,
                tolerance,
                alternatives=index == len(passes) - 1,
            )
            if best is not None:
                return self._details(kind, int(best["id"]))
        # AUD-27: só quando a busca pt-BR falhou, a variante com "&" e depois a
        # busca em en-US, que acha pelo título original ("Law & Order...").
        # Séries com mais de mil episódios ficavam sem ficha.
        if not key:
            return None
        tolerance = 3 if year else 0
        fallbacks = [(variant, "pt-BR") for variant in _query_variants(key)]
        fallbacks += [(query, "en-US") for query in [key, *_query_variants(key)]]
        for query, language in fallbacks:
            best = self._search(kind, query, None, year, tolerance, language=language)
            if best is not None:
                return self._details(kind, int(best["id"]))
        if kind == "series":
            best = self._split_search(key, year)
            if best is not None:
                return self._details(kind, int(best["id"]))
        return None

    def _alternative_names(self, kind: str, tmdb_id: int) -> list[str]:
        tv = kind == "series"
        path = f"/tv/{tmdb_id}" if tv else f"/movie/{tmdb_id}"
        data = self._get(f"{path}/alternative_titles") or {}
        entries = data.get("results" if tv else "titles") or []
        return [str(entry.get("title") or "") for entry in entries]

    def _split_search(self, key: str, year: int | None) -> dict[str, Any] | None:
        """Série com o título de duas línguas colado (AUD-27, 2026-12-16).

        As novelas da fonte vêm como "Vidas Partidas Paramparca" (pt-BR e
        turco) ou "A Promessa La Promesa", e a busca pela frase inteira não
        acha nada. Aqui o título é cortado em duas partes, cada parte vira
        uma busca, e um resultado só vale com prova das duas: uma parte bate
        com o nome ou o nome original, e a outra com o outro nome ou com um
        título alternativo do TMDB. Só séries: nos 40 filmes sem ficha mais
        frequentes de 2026-12-16 o corte achou 1 com 274 chamadas, nas 30
        séries achou 10 (4.632 de 12.414 episódios) com 140.
        """
        words = key.split()
        tried: set[str] = set()
        alternatives: dict[int, list[str]] = {}
        for cut in range(len(words) - 1, 0, -1)[:SPLIT_MAX_CUTS]:
            left, right = " ".join(words[:cut]), " ".join(words[cut:])
            for query, other in ((left, right), (right, left)):
                if len(_canon(query)) < 4 or query in tried:
                    continue
                tried.add(query)
                search = self._get(
                    "/search/tv",
                    query=query,
                    language="pt-BR",
                    include_adult="false",
                )
                for result in (search or {}).get("results", [])[:SEARCH_RESULTS]:
                    found_year = _year(result.get("first_air_date"))
                    if year and found_year and abs(found_year - year) > YEAR_TOLERANCE:
                        continue
                    name = str(result.get("name") or "")
                    original = str(result.get("original_name") or "")
                    on_name = _name_score(query, [name])
                    on_original = _name_score(query, [original])
                    if max(on_name, on_original) < MIN_SCORE:
                        continue
                    # A outra parte tem de bater no outro nome: com nome e
                    # original iguais, "A Promessa" não prova a outra metade.
                    rest = original if on_name >= on_original else name
                    if (
                        _canon(name) != _canon(original)
                        and _name_score(other, [rest]) >= MIN_SCORE
                    ):
                        return result
                    tmdb_id = int(result["id"])
                    if tmdb_id not in alternatives:
                        alternatives[tmdb_id] = self._alternative_names(
                            "series", tmdb_id
                        )
                    names = alternatives[tmdb_id]
                    if names and (
                        _name_score(other, names) >= MIN_SCORE
                        or _name_score(key, names) >= MIN_SCORE
                    ):
                        return result
        return None

    def _search(
        self,
        kind: str,
        query: str,
        year_param: int | None,
        check_year: int | None,
        tolerance: int,
        *,
        alternatives: bool = False,
        language: str = "pt-BR",
    ) -> dict[str, Any] | None:
        tv = kind == "series"
        search = self._get(
            "/search/tv" if tv else "/search/movie",
            query=query,
            language=language,
            include_adult="false",
            **({"first_air_date_year": year_param} if tv else {"year": year_param}),
        )
        best: tuple[float, float, dict[str, Any]] | None = None
        rejected: list[dict[str, Any]] = []
        # 10, não 5 (AUD-27): título curto ou comum ("Bob Esponja...") tinha a
        # série certa abaixo de cinco homônimos mais populares.
        for result in (search or {}).get("results", [])[:SEARCH_RESULTS]:
            found_year = _year(result.get("first_air_date" if tv else "release_date"))
            if check_year and found_year and abs(found_year - check_year) > tolerance:
                continue
            names = [
                str(name or "")
                for name in (
                    (result.get("name"), result.get("original_name"))
                    if tv
                    else (result.get("title"), result.get("original_title"))
                )
            ]
            score = _name_score(query, names)
            if score < MIN_SCORE:
                rejected.append(result)
                continue
            rank = (score, float(result.get("popularity") or 0), result)
            if best is None or rank[:2] > best[:2]:
                best = rank
        if best is None and alternatives:
            for result in rejected[:3]:
                path = f"/tv/{result['id']}" if tv else f"/movie/{result['id']}"
                data = self._get(f"{path}/alternative_titles") or {}
                entries = data.get("results" if tv else "titles") or []
                names = [str(entry.get("title") or "") for entry in entries]
                if names and _name_score(query, names) >= MIN_SCORE:
                    return result
        return best[2] if best else None

    def _details(self, kind: str, tmdb_id: int) -> dict[str, Any] | None:
        tv = kind == "series"
        path = f"/tv/{tmdb_id}" if tv else f"/movie/{tmdb_id}"
        extra = "content_ratings" if tv else "release_dates"
        data = self._get(
            path,
            language="pt-BR",
            append_to_response=f"credits,{extra},external_ids",
        )
        if not data:
            return None
        overview = str(data.get("overview") or "")
        if not overview:
            english = self._get(path, language="en-US") or {}
            overview = str(english.get("overview") or "")
        crew = data.get("credits", {}).get("crew", [])
        directors = (
            [str(p.get("name")) for p in data.get("created_by", [])]
            if tv
            else [str(p.get("name")) for p in crew if p.get("job") == "Director"]
        )
        runtimes = data.get("episode_run_time") or []
        payload: dict[str, Any] = {
            "tmdb_id": tmdb_id,
            "imdb_id": data.get("external_ids", {}).get("imdb_id") or "",
            "poster_path": data.get("poster_path") or "",
            "backdrop_path": data.get("backdrop_path") or "",
            "title": data.get("name" if tv else "title") or "",
            "original_title": data.get("original_name" if tv else "original_title")
            or "",
            "year": _year(data.get("first_air_date" if tv else "release_date")),
            "overview": overview,
            "genres": [str(g.get("name")) for g in data.get("genres", [])],
            "runtime": (runtimes[0] if runtimes else None)
            if tv
            else data.get("runtime"),
            "seasons": data.get("number_of_seasons") if tv else None,
            "episodes": data.get("number_of_episodes") if tv else None,
            "status": data.get("status") or "",
            "network": (data.get("networks") or [{}])[0].get("name", "") if tv else "",
            "certification": _certification(data, tv),
            "vote": data.get("vote_average") or None,
            "vote_count": data.get("vote_count") or 0,
            "directors": directors[:3],
            "cast": [
                {
                    "name": p.get("name") or "",
                    "character": p.get("character") or "",
                    "profile_path": p.get("profile_path") or "",
                }
                for p in data.get("credits", {}).get("cast", [])[:8]
            ],
            "imdb_rating": None,
            "metascore": None,
            "rt": "",
        }
        if self.omdb_key and payload["imdb_id"]:
            payload.update(self._omdb(str(payload["imdb_id"])))
        return payload

    def _omdb(self, imdb_id: str) -> dict[str, Any]:
        # A cota grátis do OMDb é de 1.000 chamadas/dia e esgotada vira 401. Sem
        # nota, a ficha sai com ``omdb_pending`` e o cache a revisita no dia
        # seguinte, em vez de congelar 180 dias sem IMDb.
        if self.omdb_exhausted:
            return {"omdb_pending": True}
        query = urlencode({"i": imdb_id, "apikey": self.omdb_key})
        try:
            data = self.fetch(f"{OMDB_API}?{query}", {}) or {}
        except HTTPError as exc:
            # Sem close() o corpo da resposta vaza (ResourceWarning no 3.14).
            exc.close()
            self.omdb_exhausted = exc.code == 401
            return {"omdb_pending": True}
        except (URLError, TimeoutError, ValueError):
            return {"omdb_pending": True}
        ratings = {r.get("Source"): r.get("Value") for r in data.get("Ratings", [])}

        def number(value: object) -> float | None:
            try:
                return float(str(value))
            except ValueError:
                return None

        return {
            "imdb_rating": number(data.get("imdbRating")),
            "metascore": number(data.get("Metascore")),
            "rt": str(ratings.get("Rotten Tomatoes") or ""),
        }


def _certification(data: dict[str, Any], tv: bool) -> str:
    """Classificação indicativa BR; na falta dela, a dos EUA."""
    if tv:
        rows = {
            r.get("iso_3166_1"): str(r.get("rating") or "")
            for r in data.get("content_ratings", {}).get("results", [])
        }
    else:
        rows = {
            r.get("iso_3166_1"): next(
                (
                    str(d.get("certification"))
                    for d in r.get("release_dates", [])
                    if d.get("certification")
                ),
                "",
            )
            for r in data.get("release_dates", {}).get("results", [])
        }
    return rows.get("BR") or rows.get("US") or ""


class MetadataCache:
    """Cache ``(kind, key) -> payload``; ``miss`` também é gravado para não repetir."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS meta (kind TEXT NOT NULL, key TEXT NOT NULL, "
            "status TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '', "
            "fetched_at REAL NOT NULL, PRIMARY KEY(kind, key))"
        )
        return connection

    def fresh_keys(self, kind: str, *, now: float | None = None) -> set[str]:
        now = time.time() if now is None else now
        with contextlib.closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT key FROM meta WHERE kind=? AND fetched_at >= "
                "CASE WHEN status<>'found' THEN ? ELSE ? END",
                (
                    kind,
                    now - MISS_TTL_DAYS * 86400,
                    now - FOUND_TTL_DAYS * 86400,
                ),
            ).fetchall()
        return {row[0] for row in rows}

    def fresh_status(
        self, kind: str, *, now: float | None = None
    ) -> dict[str, tuple[str, int | None]]:
        """Chaves frescas com o status e o ano da ficha (só para ``found``)."""
        now = time.time() if now is None else now
        with contextlib.closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT key, status, CASE WHEN status='found' "
                "THEN json_extract(payload, '$.year') END FROM meta "
                "WHERE kind=? AND fetched_at >= "
                "CASE WHEN status<>'found' THEN ? ELSE ? END",
                (
                    kind,
                    now - MISS_TTL_DAYS * 86400,
                    now - FOUND_TTL_DAYS * 86400,
                ),
            ).fetchall()
        return {str(key): (str(status), _year(year)) for key, status, year in rows}

    def store(self, kind: str, key: str, payload: dict[str, Any] | None) -> None:
        with contextlib.closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT OR REPLACE INTO meta(kind,key,status,payload,fetched_at) "
                "VALUES(?,?,?,?,?)",
                (
                    kind,
                    key,
                    "found" if payload else "miss",
                    json.dumps(payload, ensure_ascii=False) if payload else "",
                    time.time(),
                ),
            )

    def omdb_pending(self, limit: int) -> list[tuple[str, str, dict[str, Any]]]:
        """Fichas com IMDb e nota do OMDb pendente: ``(kind, key, payload)``."""
        with contextlib.closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT kind, key, payload FROM meta WHERE status='found' "
                "AND instr(payload, '\"omdb_pending\"') ORDER BY fetched_at"
            ).fetchall()
        pending: list[tuple[str, str, dict[str, Any]]] = []
        for kind, key, raw in rows:
            payload = json.loads(raw)
            if payload.get("omdb_pending") and payload.get("imdb_id"):
                pending.append((str(kind), str(key), payload))
            if len(pending) >= limit:
                break
        return pending


def refresh_omdb(
    cache: MetadataCache,
    client: TmdbClient,
    *,
    limit: int = OMDB_DAILY_LIMIT,
    log: Callable[[str], None] = print,
) -> dict[str, int]:
    """Busca só a nota do OMDb das fichas pendentes, dentro da cota diária.

    Não chama o TMDB (AUD-25): a ficha já existe, falta a nota. Para quando a
    cota acaba (401); o resto fica para o dia seguinte.
    """
    summary = {"pending": 0, "updated": 0, "still_pending": 0}
    if not client.omdb_key or limit <= 0:
        return summary
    pending = cache.omdb_pending(limit)
    summary["pending"] = len(pending)
    for kind, key, payload in pending:
        if client.omdb_exhausted:
            summary["still_pending"] += 1
            continue
        rating = client._omdb(str(payload["imdb_id"]))
        if rating.get("omdb_pending"):
            summary["still_pending"] += 1
            continue
        payload.pop("omdb_pending", None)
        payload.update(rating)
        cache.store(kind, key, payload)
        summary["updated"] += 1
    log(
        "vod-omdb: {updated} notas novas, {still_pending} ainda pendentes "
        "de {pending}".format(**summary)
    )
    return summary


TitleRef = str | tuple[str, int | None]


def lookup_cached(
    path: Path, kind: str, keys: Iterable[TitleRef]
) -> dict[TitleRef, Any]:
    """Leitura somente leitura para o servidor; cache ausente devolve vazio.

    Cada pedido é a chave do título ou o par ``(chave, ano)`` de
    ``match_key``; a resposta usa o mesmo pedido como chave. Com ano, vale a
    ficha ``título|ano`` e, sem ela, a ficha só do título se o ano couber.
    """
    refs = {
        ref: (ref, None) if isinstance(ref, str) else ref
        for ref in keys
        if (ref if isinstance(ref, str) else ref[0])
    }
    wanted = sorted(
        {meta_key(*pair) for pair in refs.values()}
        | {pair[0] for pair in refs.values()}
    )
    if not wanted or not path.is_file():
        return {}
    try:
        with contextlib.closing(
            sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        ) as connection:
            rows = connection.execute(
                f"SELECT key,payload FROM meta WHERE kind=? AND status='found' "
                f"AND key IN ({','.join('?' * len(wanted))})",
                (kind, *wanted),
            ).fetchall()
    except sqlite3.Error:
        return {}
    sheets = {str(key): json.loads(payload) for key, payload in rows}
    found: dict[TitleRef, Any] = {}
    for ref, (key, year) in refs.items():
        sheet = sheets.get(meta_key(key, year))
        if sheet is None and year is not None:
            plain = sheets.get(key)
            if plain is not None and sheet_fits(year, _year(plain.get("year"))):
                sheet = plain
        if sheet is not None:
            found[ref] = sheet
    return found


def keys_for_imdb(path: Path, kind: str, imdb_id: str) -> dict[str, int | None]:
    """Chaves de título do cache cuja ficha tem este id do IMDb, com o ano.

    O cache é indexado pela chave do título, não pelo id externo; a busca
    filtra o JSON por texto e confere o campo depois de decodificar. O ano da
    ficha vai junto porque a chave não o tem: "Duna" de 1984 e de 2021 têm a
    mesma chave e uma ficha só. Cache ausente ou ilegível devolve vazio.
    """
    if not re.fullmatch(r"tt\d{5,10}", imdb_id) or not path.is_file():
        return {}
    try:
        with contextlib.closing(
            sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        ) as connection:
            rows = connection.execute(
                "SELECT key,payload FROM meta WHERE kind=? AND status='found' "
                "AND payload LIKE ? ORDER BY key",
                (kind, f'%"{imdb_id}"%'),
            ).fetchall()
    except sqlite3.Error:
        return {}
    found: dict[str, int | None] = {}
    for key, payload in rows:
        sheet = json.loads(payload)
        if sheet.get("imdb_id") == imdb_id:
            # ``título|ano`` (AUD-26): a ponte procura pelo título; o ano da
            # ficha filtra os homônimos depois.
            found[str(key).split("|", 1)[0]] = _year(sheet.get("year"))
    return found


def _catalog_pairs(vod_db: Path, kind: str) -> set[tuple[str, int | None]]:
    """Pares ``(chave, ano)`` distintos do catálogo; homônimos ficam separados."""
    sql = (
        "SELECT DISTINCT title FROM series"
        if kind == "series"
        else "SELECT DISTINCT title FROM items WHERE kind='movie'"
    )
    connection = sqlite3.connect(f"file:{vod_db}?mode=ro", uri=True)
    try:
        titles = [row[0] for row in connection.execute(sql)]
    finally:
        connection.close()
    pairs: set[tuple[str, int | None]] = set()
    for title in titles:
        key, year = match_key(title)
        if len(key) >= 2:
            pairs.add((key, year))
    return pairs


def _pair_satisfied(
    key: str, year: int | None, fresh: Mapping[str, tuple[str, int | None]]
) -> bool:
    """O par já tem resposta fresca: a própria ou a do título com ano compatível."""
    if meta_key(key, year) in fresh:
        return True
    if year is None or key not in fresh:
        return False
    status, sheet_year = fresh[key]
    return status != "found" or sheet_fits(year, sheet_year)


def _catalog_weights(vod_db: Path, kind: str) -> dict[str, int]:
    """Itens de cada chave no catálogo: filmes por título, episódios por série.

    A fila do enrich segue esse peso (AUD-25): até 2026-12-10 ela era (sem
    ano, ordem alfabética), e 42.084 títulos sem ano ficavam sempre por
    último, mesmo os que têm centenas de itens.
    """
    sql = (
        "SELECT s.title, COUNT(i.id) FROM series s "
        "LEFT JOIN items i ON i.series_id = s.id GROUP BY s.id"
        if kind == "series"
        else "SELECT title, COUNT(*) FROM items WHERE kind='movie' GROUP BY title"
    )
    connection = sqlite3.connect(f"file:{vod_db}?mode=ro", uri=True)
    try:
        rows = connection.execute(sql).fetchall()
    finally:
        connection.close()
    weights: dict[str, int] = {}
    for title, count in rows:
        key = match_key(title)[0]
        if len(key) >= 2:
            weights[key] = weights.get(key, 0) + int(count)
    return weights


def enrich_catalog(
    vod_db: Path,
    cache: MetadataCache,
    client: TmdbClient,
    *,
    kinds: Iterable[str] = ("movie", "series"),
    budget: int = 3000,
    budgets: Mapping[str, int] | None = None,
    workers: int = 8,
    refresh: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, int]:
    """Consulta o TMDB para chaves sem cache fresco, até o orçamento do tipo.

    Cada tipo tem orçamento próprio (``budgets``, ou ``budget`` para todos;
    0 = todas). Até 2026-12-10 o orçamento era um só, e os filmes o consumiam
    inteiro: o run de 2026-12-07 fez 3.000 consultas de filme e 0 de série.
    """
    summary = {"found": 0, "miss": 0, "skipped": 0, "errors": 0}
    for kind in kinds:
        # Pares (chave, ano), não só a chave (AUD-26): antes, o primeiro ano
        # achado valia para todos os homônimos e a ficha ia para o errado.
        pairs = _catalog_pairs(vod_db, kind)
        weights = _catalog_weights(vod_db, kind)
        fresh = {} if refresh else cache.fresh_status(kind)
        pending = sorted(
            (pair for pair in pairs if not _pair_satisfied(*pair, fresh)),
            key=lambda pair: (
                -weights.get(pair[0], 0),
                pair[1] is None,
                pair[0],
                pair[1] or 0,
            ),
        )
        summary["skipped"] += len(pairs) - len(pending)
        kind_budget = (budgets or {}).get(kind, budget)
        if kind_budget:
            pending = pending[: max(0, kind_budget)]

        def resolve(
            pair: tuple[str, int | None], kind: str = kind
        ) -> tuple[str, dict[str, Any] | None, bool]:
            key, year = pair
            stored = meta_key(key, year)
            try:
                return stored, client.lookup(kind, key, year), True
            except HTTPError as exc:
                if exc.code in (401, 403):
                    raise
                return stored, None, False
            except (URLError, TimeoutError, ValueError):
                return stored, None, False

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for done, (key, payload, ok) in enumerate(
                pool.map(resolve, pending), start=1
            ):
                if not ok:
                    summary["errors"] += 1
                    continue
                cache.store(kind, key, payload)
                summary["found" if payload else "miss"] += 1
                if done % 250 == 0:
                    log(f"vod-enrich {kind}: {done}/{len(pending)}")
    log(
        "vod-enrich: {found} encontrados, {miss} sem correspondência, "
        "{skipped} em cache, {errors} erros".format(**summary)
    )
    return summary


def metadata_coverage(path: Path) -> dict[str, dict[str, int]]:
    """Contagem de fichas por tipo para o bot: ``found``, ``miss``, ``omdb_pending``."""
    coverage: dict[str, dict[str, int]] = {}
    try:
        with contextlib.closing(
            sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        ) as connection:
            rows = connection.execute(
                "SELECT kind, status, instr(payload, '\"omdb_pending\"') > 0, COUNT(*) "
                "FROM meta GROUP BY 1, 2, 3"
            ).fetchall()
    except sqlite3.Error:
        return {}
    for kind, status, pending, count in rows:
        bucket = coverage.setdefault(kind, {"found": 0, "miss": 0, "omdb_pending": 0})
        bucket["found" if status == "found" else "miss"] += count
        if pending:
            bucket["omdb_pending"] += count
    return coverage


def _write_state(path: Path | None, state: dict[str, Any]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _env_budgets() -> dict[str, int]:
    """Orçamento por tipo do ambiente (``IPTV_VOD_ENRICH_BUDGET_MOVIE``/``_SERIES``)."""
    budgets: dict[str, int] = {}
    for kind, name in (
        ("movie", "IPTV_VOD_ENRICH_BUDGET_MOVIE"),
        ("series", "IPTV_VOD_ENRICH_BUDGET_SERIES"),
    ):
        raw = os.environ.get(name, "").strip()
        if raw.isdigit():
            budgets[kind] = int(raw)
    return budgets


def omdb_refresh_from_env(
    cache_path: Path,
    *,
    limit: int = OMDB_DAILY_LIMIT,
    log: Callable[[str], None] = print,
) -> dict[str, int] | None:
    """Retry diário só do OMDb; sem ``OMDB_API_KEY`` não faz nada."""
    omdb_key = os.environ.get("OMDB_API_KEY", "").strip()
    if not omdb_key:
        return None
    client = TmdbClient("", omdb_key=omdb_key)
    return refresh_omdb(MetadataCache(cache_path), client, limit=limit, log=log)


def enrich_from_env(
    vod_db: Path,
    cache_path: Path,
    *,
    state_path: Path | None = None,
    log: Callable[[str], None] = print,
    **kwargs: Any,
) -> dict[str, int] | None:
    """Atalho do CLI e do pipeline; sem ``TMDB_API_TOKEN`` não faz nada.

    Com ``state_path``, grava início, progresso e resultado para o bot do
    Telegram acompanhar e notificar o fim sem depender de quem disparou.
    """
    token = os.environ.get("TMDB_API_TOKEN", "").strip()
    if not token:
        return None
    client = TmdbClient(token, omdb_key=os.environ.get("OMDB_API_KEY", "").strip())
    state: dict[str, Any] = {
        "status": "running",
        "started_at": _now_iso(),
        "kinds": list(kwargs.get("kinds", ("movie", "series"))),
        "budget": kwargs.get("budget", 3000),
    }
    _write_state(state_path, state)

    def progress(message: str) -> None:
        log(message)
        state["last_log"] = message
        _write_state(state_path, state)

    budgets = _env_budgets()
    if budgets and "budgets" not in kwargs:
        kwargs["budgets"] = budgets
        state["budgets"] = budgets
    try:
        summary = enrich_catalog(
            vod_db, MetadataCache(cache_path), client, log=progress, **kwargs
        )
    except Exception as exc:
        state.update(
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
            finished_at=_now_iso(),
        )
        _write_state(state_path, state)
        raise
    state.update(
        status="completed",
        summary=summary,
        omdb_exhausted=client.omdb_exhausted,
        finished_at=_now_iso(),
    )
    _write_state(state_path, state)
    return summary
