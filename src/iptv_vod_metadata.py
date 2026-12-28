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
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import cinema_sections
import vod_title_aliases
from iptv_vod import _QUALITY_RE, IMDB_ID_RE, _fold, repair_title, title_year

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
#: Versão das regras de casamento. Subir o número faz todo ``miss`` antigo ser
#: consultado de novo no enrich seguinte, sem esperar os 7 dias.
MATCHER_VERSION = 3
#: Candidatos cujas capas são conferidas por título sem ficha (uma chamada cada).
POSTER_MAX_CHECKS = 4
SEARCH_RESULTS = 10
#: Quantas vezes mais votado é o homônimo famoso que desmente a capa da fonte.
FAMOUS_RATIO = 50
#: Obra antiga com menos votos que isto só leva a capa depois da busca.
OBSCURE_VOTES = 200
OBSCURE_BEFORE = 2000
#: Cortes do título tentados por série sem ficha (busca por pedaço, AUD-27).
SPLIT_MAX_CUTS = 4
#: Filmes candidatos a começo da série de uma sequência numerada ("Shrek 4").
COLLECTION_BASES = 3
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
# Rótulo da estante na frente do nome: "Série | DOM S03", "Dorama | KARMA".
_SHELF_PREFIX_RE = re.compile(
    r"^\s*(?:s[eé]ries?|doramas?|reality|novelas?|animes?|filmes?)\s*\|\s*",
    re.IGNORECASE,
)
# Marca de arquivo ou de versão que não é nome da obra.
_JUNK_RE = re.compile(
    r"\.(?:mkv|avi|mp4)\s*$|\|\s*latino\s*$|%20"
    r"|\b(?:hybrid|hybird|colorized|kvcd|subtitulado|repack|0000|\d{2}\s?fps"
    r"|eng(?:lish)?\s+sub(?:s|bed|titles?)?)\b",
    re.IGNORECASE,
)
# Cópias numeradas do mesmo arquivo ("Cavaleiros de Camelot.27"). "Vol.2" e
# "11.6" ficam: ali o número é da obra.
_COPY_RE = re.compile(r"\b(?!(?:vol|parte?|cap)\.)([^\W\d_]{3,})\.\d{1,2}\s*$", re.I)

Fetch = Callable[[str, dict[str, str]], Any]


@dataclass(frozen=True)
class TitleHints:
    """Evidências que o catálogo tem além do título (2026-12-23).

    Mais da metade dos filmes traz a capa do próprio TMDB, e o nome do arquivo
    da capa diz de que obra ela é. A capa nunca decide sozinha: fontes repetem
    a capa de outra obra, então ela só confirma um título já parecido.
    """

    posters: frozenset[str] = frozenset()
    #: As capas mais repetidas entre as cópias do título. Só elas desempatam
    #: homônimos: a cópia avulsa com a capa de outra obra é comum.
    main_posters: frozenset[str] = frozenset()
    imdb_ids: frozenset[str] = frozenset()
    #: Resultados no formato da busca, das fichas em cache com a mesma capa.
    known: tuple[dict[str, Any], ...] = ()
    #: Título com acentos e pontuação, para o alfabeto que ``match_key`` mutila.
    query: str = ""
    #: Pedaços do título cru entre " - ": "PT - original turco - inglês".
    parts: tuple[str, ...] = ()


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
    title = repair_title(title).split(" • VOD ·", 1)[0]
    found = title_year(title)
    year = found[0] if found else None
    if found:
        head = title[: found[1]].rstrip(" ([")
        if title[len(head) : found[1]].strip() and re.search(
            r"\w", _NOISE_RE.sub(" ", head)
        ):
            # "Laura (1944) Dir: Otto Preminger Starring ...": acaba no ano.
            title = head
        else:
            title = head + " " + title[found[1] + 4 :]
        # "Detour 1945 Colorized (1945)": o ano repetido também sai.
        title = re.sub(rf"(?<!\w){year}(?!\w)", " ", title)
    cleaned = _SHELF_PREFIX_RE.sub("", _COPY_RE.sub(r"\1", title))
    for noise in (_JUNK_RE, _AUDIO_RE, _QUALITY_RE, _NOISE_RE):
        cleaned = noise.sub(" ", cleaned)
    folded = " ".join(_fold(cleaned.replace("_", " ")).split())
    key = _SERIES_NOISE_RE.sub(" ", folded).strip()
    if not key and year:
        # "(1917)": o ano é o título inteiro, não um sufixo.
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


#: Sem I, V e X, que sozinhos também são letra ("V de Vingança", "Malcolm X").
_ROMAN = {
    "ii": "2",
    "iii": "3",
    "iv": "4",
    "vi": "6",
    "vii": "7",
    "viii": "8",
    "ix": "9",
}
_CONNECTIVES = frozenset({"e", "and", "y", "et", "und"})


def _canon(text: str) -> str:
    """Forma de comparação: sem acento, pontuação e conectivos (AUD-27).

    "Lei e Ordem" e "Lei & Ordem: ..." diferiam só no conectivo, e a fonte
    perde acento ("Calca" por "Calça"). ``_fold`` já tira o acento; aqui o
    "&" vira espaço e o conectivo some dos dois lados.
    """
    # "ı" turco não tem decomposição Unicode: "Altın" e "Altin" são o mesmo.
    folded = _fold(_NOISE_RE.sub(" ", text.replace("&", " "))).replace("ı", "i")
    return " ".join(
        _ROMAN.get(word, word) for word in folded.split() if word not in _CONNECTIVES
    )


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


_PART_WORDS = frozenset({"parte", "part", "pt", "vol", "volume", "capitulo", "chapter"})
_NUMERALS = {"i": 1, "v": 5, "x": 10}
_WRITTEN = {
    word: number
    for number, words in enumerate(
        ("um one uno", "dois duas two dos", "tres three", "quatro four cuatro"), 1
    )
    for word in words.split()
}
#: Maior número lido como sequência; acima disso é nome ("Área 51").
MAX_SEQUEL = 20


def _sequel(text: str) -> tuple[str, int | None]:
    """``(base, número)`` de um título que termina no número da sequência."""
    words = _canon(text).split()
    if len(words) < 2:
        return " ".join(words), None
    *base, last = words
    number = int(last) if last.isdecimal() else _NUMERALS.get(last)
    if number is None and base[-1] in _PART_WORDS:
        number = _WRITTEN.get(last)
    if not number or number > MAX_SEQUEL:
        return " ".join(words), None
    if len(base) > 1 and base[-1] in _PART_WORDS:
        base.pop()
    return " ".join(base), number


def _stated_number(name: str) -> int | None:
    """Número da sequência no fim do nome ou antes do subtítulo ("Farol XI: X")."""
    return _sequel(name)[1] or _sequel(name.partition(":")[0])[1]


def _sequel_conflict(
    query: str, names: Iterable[str], *, same_year: bool = False, tv: bool = False
) -> bool:
    """O número da sequência diz que é outro filme da mesma série?

    "Homem-Formiga 3" se parece 97% com "Homem-Formiga", e a semelhança dava a
    ficha do primeiro filme. Só os nomes parecidos opinam. Com o ano exato, o
    número que falta de um lado não é conflito ("Riddick 3" é "Riddick", de
    2013); em série, o número a mais no pedido costuma ser a temporada.
    """
    alike = [name for name in names if _name_score(query, [name]) >= MIN_SCORE]
    mine = _sequel(query)[1]
    compact = _canon(query).replace(" ", "")
    for name in alike:
        # Sem número no pedido, o do meio do nome não desmente: o pedido pode ter
        # só o subtítulo.
        theirs = _stated_number(name) if mine else _sequel(name)[1]
        if (
            (mine or 1) == (theirs or 1)
            or compact == _canon(name).replace(" ", "")
            or _title_part(query, name)
            or (same_year and (mine is None or theirs is None))
            or (tv and theirs is None)
        ):
            return False
    return bool(alike)


_SEGMENT_RE = re.compile(r"\s*,\s*|\s*:\s*|\s+[-–—]\s+")


def comma_tail(query: str, name: str) -> bool:
    """``query`` é o que sobra de ``name`` cortado numa vírgula?

    Há fonte que entrega "Cravo e Canela" no lugar de "Gabriela, Cravo e
    Canela": leu o ``#EXTINF`` a partir da última vírgula.
    """
    parts = name.split(",")
    wanted = _canon(query)
    return bool(wanted) and any(
        _canon(",".join(parts[index:])) == wanted for index in range(1, len(parts))
    )


def _title_part(query: str, name: str) -> bool:
    """``query`` é um começo ou um fim de ``name``, cortado num separador?

    Cobre o título truncado e o subtítulo omitido ("Vai que Cola 2" no lugar
    de "Vai que Cola 2: O Começo"). Só vale em fronteira de separador: pedaço
    solto de frase não é prova.
    """
    wanted = _canon(query)
    parts = _SEGMENT_RE.split(name)
    return bool(wanted) and any(
        wanted in (_canon(" ".join(parts[:cut])), _canon(" ".join(parts[cut:])))
        for cut in range(1, len(parts))
    )


def _corroborates(query: str, names: list[str], *, same_year: bool = False) -> bool:
    """O título sustenta a outra prova (capa ou id externo)?

    Sustenta o título parcial em fronteira de separador, ou um título dentro
    do outro com três palavras (duas com o ano exato). Semelhança média nunca
    basta: a fonte cola em "O Desejo Dele e Dela" a capa de "Desejo de Matar",
    do mesmo ano. O número da sequência tem de existir nos dois lados.
    """
    wanted = _canon(query).split()
    canon = [_canon(name).split() for name in names]
    numbers = {word for word in wanted if word.isdigit() and word != "1"}
    if not any(numbers <= set(words) for words in canon):
        return False
    if any(_title_part(query, name) for name in names):
        return True
    if _name_score(query, names) >= MIN_SCORE:
        return True
    least = 2 if same_year else 3
    return any(
        min(len(wanted), len(words)) >= least
        and (set(wanted) <= set(words) or set(words) <= set(wanted))
        for words in canon
    )


def _result_names(result: Mapping[str, Any]) -> list[str]:
    fields = ("name", "original_name", "title", "original_title")
    return [str(result[field]) for field in fields if result.get(field)]


def _result_year(result: Mapping[str, Any]) -> int | None:
    return _year(result.get("first_air_date") or result.get("release_date"))


def poster_name(url: object) -> str:
    """Nome do arquivo de uma capa do TMDB; vazio para outra hospedagem."""
    match = re.fullmatch(
        r"https?://image\.tmdb\.org/t/p/[^/]+/([\w-]+\.\w+)", str(url or "").strip()
    )
    return match.group(1) if match else ""


def _ordinal(match: re.Match[str]) -> str:
    return match.group(1) + ("ª" if match.group(2) == "a" else "º")


def _query_variants(key: str) -> list[str]:
    """Consultas extras: o conectivo " e " vira "&", como o TMDB costuma grafar."""
    variants: list[str] = []
    if " e " in f" {key} ":
        variants.append(" ".join("&" if w == "e" else w for w in key.split()))
    # "a profecia 4" e "2a guerra" só são achados como "IV" e "2ª".
    romans = {number: roman for roman, number in _ROMAN.items()}
    spelled = " ".join(
        romans.get(word, re.sub(r"^(\d+)([ao])$", _ordinal, word))
        for word in key.split()
    )
    if spelled != key:
        variants.append(spelled)
    if key.endswith(" the"):
        # "Mummy Strikes The": o arquivo ordena pelo nome sem o artigo.
        variants.append(f"the {key[:-4]}")
    return variants


def _year(value: object) -> int | None:
    text = str(value or "")[:4]
    return int(text) if text.isdigit() else None


_ARTICLES = frozenset({"o", "a", "os", "as", "the", "um", "uma"})


def _same_name(query: str, names: Iterable[str]) -> bool:
    """Mesmo nome, fora acento, pontuação, conectivo e o artigo do começo?"""

    def bare(text: str) -> list[str]:
        words = _canon(text).split()
        return words[1:] if len(words) > 1 and words[0] in _ARTICLES else words

    return any(bare(query) == bare(name) for name in names)


def _outshone(result: Mapping[str, Any], namesakes: Iterable[Any]) -> bool:
    """Obra antiga e quase desconhecida ao lado de um homônimo famoso e mais novo.

    A fonte põe a capa do "Velozes e Furiosos" de 1954 no filme de 2001: neste
    caso a capa é o erro. Homônimo novo e pouco votado continua valendo, porque
    lançamento tem poucos votos.
    """
    year, votes = _result_year(result), int(result.get("vote_count") or 0)
    return year is not None and any(
        (_result_year(other) or 0) > year
        and int(other.get("vote_count") or 0) >= FAMOUS_RATIO * max(votes, 4)
        for other in namesakes
    )


def cover_owner(
    kind: str, key: str, year: int | None, hints: TitleHints
) -> dict[str, Any] | None:
    """Obra do cache dona da capa da fonte e com o mesmo nome, se for uma só.

    "Peter Pan" sem ano tem oito homônimos, e a popularidade escolhia um
    enquanto a capa ao lado mostrava outro. O ano escrito vence a capa. Se uma
    das capas principais não é conhecida, a busca decide, conferindo as imagens.
    """
    main = [
        result
        for result in hints.known
        if str(result.get("poster_path") or "").rsplit("/", 1)[-1] in hints.main_posters
    ]
    if len({result["id"] for result in main}) != 1 or len(main) < len(
        hints.main_posters
    ):
        return None
    owner, found_year = main[0], _result_year(main[0])
    if year is None and int(owner.get("vote_count") or 0) < OBSCURE_VOTES:
        if found_year is not None and found_year < OBSCURE_BEFORE:
            return None  # a busca confere se há um homônimo famoso
    in_year = year is None or (found_year is not None and abs(found_year - year) <= 1)
    return owner if in_year and _same_name(key, _result_names(owner)) else None


class TmdbClient:
    """Busca pt-BR com aceite por similaridade e detalhe em uma chamada."""

    def __init__(
        self,
        token: str,
        *,
        omdb_key: str = "",
        fetch: Fetch | None = None,
        aliases: Mapping[tuple[str, str], vod_title_aliases.Alias] | None = None,
    ) -> None:
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        self.omdb_key = omdb_key
        self.omdb_exhausted = False
        self.fetch: Fetch = fetch or _http_json
        self.aliases = vod_title_aliases.registry() if aliases is None else aliases

    def _get(self, path: str, **params: object) -> Any:
        query = urlencode({k: v for k, v in params.items() if v not in (None, "")})
        return self.fetch(f"{TMDB_API}{path}?{query}", self.headers)

    def lookup(
        self,
        kind: str,
        key: str,
        year: int | None,
        hints: TitleHints | None = None,
    ) -> dict[str, Any] | None:
        """Ficha do título: dicionário revisado, id externo, busca e evidências."""
        alias = self.aliases.get((kind, meta_key(key, year)))
        if alias is not None:
            sheet = self._details(kind, alias.tmdb_id)
            if sheet is not None:
                return sheet
        hints = hints or TitleHints()
        best = cover_owner(kind, key, year, hints) or self._by_imdb(
            kind, key, year, hints
        )
        if best is None:
            seen: dict[int, dict[str, Any]] = {int(r["id"]): r for r in hints.known}
            best = self._by_title(kind, key, year, hints, seen)
            if best is None:
                best = self._by_evidence(kind, key, year, hints, seen)
            if best is None and kind == "movie":
                best = self._by_collection(key, year, hints)
        return self._details(kind, int(best["id"])) if best is not None else None

    def _by_collection(
        self, key: str, year: int | None, hints: TitleHints
    ) -> dict[str, Any] | None:
        """Sequência numerada que o TMDB chama pelo subtítulo ("Shrek 4").

        Acha o começo da série pelo nome sem o número e lê a coleção dele. A
        capa ou o ano escolhem a parte. Sem os dois, vale a ordem de estreia,
        se nenhuma parte numerada a desmente ("Star Wars 4" estreou primeiro).
        """
        base, number = _sequel(key)
        if number is None:
            return None
        search = self._get(
            "/search/movie", query=base, language="pt-BR", include_adult="false"
        )
        bases = [
            result
            for result in (search or {}).get("results", [])[:SEARCH_RESULTS]
            if _name_score(base, _result_names(result)) >= MIN_SCORE
            and not _sequel_conflict(base, _result_names(result))
        ]
        bases.sort(key=lambda r: -float(r.get("popularity") or 0))
        tried: set[int] = set()
        for first in bases[:COLLECTION_BASES]:
            detail = self._get(f"/movie/{first['id']}", language="pt-BR") or {}
            collection = int((detail.get("belongs_to_collection") or {}).get("id") or 0)
            if not collection or collection in tried:
                continue
            tried.add(collection)
            data = self._get(f"/collection/{collection}", language="pt-BR") or {}
            parts = sorted(
                (part for part in data.get("parts") or [] if part.get("release_date")),
                key=lambda part: str(part["release_date"]),
            )
            part = self._collection_part(parts, first, number, year, hints)
            if part is not None:
                return part
        return None

    def _collection_part(
        self,
        parts: list[dict[str, Any]],
        first: Mapping[str, Any],
        number: int,
        year: int | None,
        hints: TitleHints,
    ) -> dict[str, Any] | None:
        for part in parts:
            stated = {_stated_number(name) for name in _result_names(part)} - {None}
            if stated and number not in stated:
                continue  # a capa da parte XI no título "1" é erro da fonte
            if str(part.get("poster_path") or "").rsplit("/", 1)[-1] in hints.posters:
                return part
        if year is not None:
            for distance in (0, 1):
                # Fora do ano exato, o número também tem de bater.
                near = [
                    part
                    for index, part in enumerate(parts, start=1)
                    if abs((_result_year(part) or 0) - year) <= distance
                    and (distance == 0 or index == number)
                ]
                if near:
                    return near[0] if len(near) == 1 else None
            return None
        ordered = all(
            stated in (None, index)
            for index, part in enumerate(parts, start=1)
            for stated in map(_stated_number, _result_names(part))
        )
        if not ordered or number > len(parts) or parts[0]["id"] != first["id"]:
            return None
        return parts[number - 1]

    def _by_segments(
        self, kind: str, parts: tuple[str, ...], year: int | None
    ) -> dict[str, Any] | None:
        """Obra que o título cru nomeia em mais de uma língua, entre " - ".

        "Amor Amargo - Acı Aşk - Bitter Love": cada pedaço é buscado sozinho,
        e vale a obra em que dois pedaços diferentes batem, contando os
        títulos alternativos. Em série, basta o nome original inteiro num
        pedaço que não é o primeiro, em língua que não é português nem inglês,
        se for de uma obra só.
        """
        unique = {_canon(part): part for part in parts if len(_canon(part)) >= 4}
        if len(unique) < 2:
            return None
        tv = kind == "series"
        found: dict[int, dict[str, Any]] = {}
        hits: dict[int, set[str]] = {}
        foreign: dict[int, dict[str, Any]] = {}
        for position, (canon, part) in enumerate(unique.items()):
            search = self._get(
                "/search/tv" if tv else "/search/movie",
                query=part,
                language="pt-BR",
                include_adult="false",
            )
            for result in (search or {}).get("results", [])[:SEARCH_RESULTS]:
                names, tmdb_id = _result_names(result), int(result["id"])
                found_year = _result_year(result)
                if year and abs((found_year or 0) - year) > 1:
                    continue
                if _name_score(part, names) < MIN_SCORE or _sequel_conflict(
                    part, names, tv=tv
                ):
                    continue
                found[tmdb_id] = result
                hits.setdefault(tmdb_id, set()).add(canon)
                original = str(result.get("original_name") or "")
                if (
                    position
                    and _canon(original) == canon
                    and result.get("original_language") not in {None, "pt", "en"}
                ):
                    foreign[tmdb_id] = result
        for tmdb_id in sorted(found, key=lambda i: (-len(hits[i]), i)):
            names = _result_names(found[tmdb_id])
            others = [
                part for canon, part in unique.items() if canon not in hits[tmdb_id]
            ]
            if len({_canon(name) for name in names}) > 1 and len(hits[tmdb_id]) > 1:
                return found[tmdb_id]
            alternatives = self._alternative_names(kind, tmdb_id) if others else []
            if alternatives and any(
                _name_score(part, alternatives) >= MIN_SCORE for part in others
            ):
                return found[tmdb_id]
        return next(iter(foreign.values())) if len(foreign) == 1 else None

    def _by_imdb(
        self, kind: str, key: str, year: int | None, hints: TitleHints
    ) -> dict[str, Any] | None:
        """Id do IMDb que a fonte declarou, se o título ou o ano não o desmente."""
        for imdb_id in sorted(hints.imdb_ids):
            found = self._get(
                f"/find/{imdb_id}", external_source="imdb_id", language="pt-BR"
            )
            field = "tv_results" if kind == "series" else "movie_results"
            for result in (found or {}).get(field) or []:
                if sheet_fits(year, _result_year(result)) and _corroborates(
                    key, _result_names(result)
                ):
                    return dict(result)
        return None

    def _by_evidence(
        self,
        kind: str,
        key: str,
        year: int | None,
        hints: TitleHints,
        seen: Mapping[int, dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Candidato recusado pela semelhança, aceito por duas provas juntas.

        Título parcial em fronteira de separador com o ano exato, ou capa do
        TMDB com título compatível. Nos dois casos a prova tem de apontar uma
        obra só; empate fica sem ficha.
        """
        candidates = [
            result
            for result in seen.values()
            if year is None
            or (_result_year(result) is not None)
            and abs(int(_result_year(result) or 0) - year) <= 1
        ]
        candidates.sort(
            key=lambda r: (
                -_name_score(key, _result_names(r)),
                -float(r.get("popularity") or 0),
                int(r["id"]),
            )
        )

        number = _sequel(key)[1] if kind == "movie" else None

        def supported(result: dict[str, Any]) -> bool:
            stated = {_stated_number(name) for name in _result_names(result)} - {None}
            if number and stated and number not in stated:
                return False  # a capa do "Farol XI" no "Farol 1" é erro da fonte
            return _corroborates(
                key,
                _result_names(result),
                same_year=year is not None and _result_year(result) == year,
            )

        if hints.posters:
            candidates = [result for result in candidates if supported(result)]
            owners = [
                result
                for result in candidates
                if str(result.get("poster_path") or "").rsplit("/", 1)[-1]
                in hints.posters
            ]
            if not owners:
                owners = [
                    result
                    for result in candidates[:POSTER_MAX_CHECKS]
                    if hints.posters & self._poster_names(kind, int(result["id"]))
                ]
            if len(owners) == 1:
                return owners[0]
        if year is None or len(_canon(key).split()) < 2:
            return None
        partial = [
            result
            for result in candidates
            if _result_year(result) == year
            and any(_title_part(key, name) for name in _result_names(result))
        ]
        return partial[0] if len(partial) == 1 else None

    def _poster_names(self, kind: str, tmdb_id: int) -> set[str]:
        path = f"/tv/{tmdb_id}" if kind == "series" else f"/movie/{tmdb_id}"
        images = self._get(f"{path}/images") or {}
        return {
            str(poster.get("file_path") or "").rsplit("/", 1)[-1]
            for poster in images.get("posters") or []
        }

    def _by_title(
        self,
        kind: str,
        key: str,
        year: int | None,
        hints: TitleHints,
        seen: dict[int, dict[str, Any]],
    ) -> dict[str, Any] | None:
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
                posters=hints.main_posters,
                seen=seen,
            )
            if best is not None:
                return best
        # AUD-27: só quando a busca pt-BR falhou, a variante com "&" e depois a
        # busca em en-US, que acha pelo título original ("Law & Order...").
        # Séries com mais de mil episódios ficavam sem ficha.
        if not key:
            return None
        tolerance = 3 if year else 0
        fallbacks = [(variant, "pt-BR") for variant in _query_variants(key)]
        fallbacks += [(query, "en-US") for query in [key, *_query_variants(key)]]
        if hints.parts and hints.parts[0].isdecimal() and " " in key:
            # "2 - Harry Potter E A Camera Secreta": ordem na lista da fonte.
            fallbacks.append((key.split(" ", 1)[1], "pt-BR"))
        if hints.query and not key.isascii():
            # ``match_key`` tira os sinais vocálicos do devanágari e do télugo
            # ("धुरंधर" vira "ध र धर"): a busca precisa do título inteiro.
            fallbacks.insert(0, (hints.query, "pt-BR"))
        for query, language in fallbacks:
            best = self._search(
                kind,
                query,
                None,
                year,
                tolerance,
                language=language,
                posters=hints.main_posters,
                seen=seen,
            )
            if best is not None:
                return best
        best = self._by_segments(kind, hints.parts, year)
        if best is not None:
            return best
        # Filme de duas línguas ("Filha Perdida Lost Daughter") só com ano: sem
        # ele o corte achou 1 em 40 com 274 chamadas (AUD-27).
        if kind == "series" or year:
            best = self._split_search(kind, key, year)
            if best is not None:
                return best
        return None

    def _alternative_names(self, kind: str, tmdb_id: int) -> list[str]:
        tv = kind == "series"
        path = f"/tv/{tmdb_id}" if tv else f"/movie/{tmdb_id}"
        data = self._get(f"{path}/alternative_titles") or {}
        entries = data.get("results" if tv else "titles") or []
        return [str(entry.get("title") or "") for entry in entries]

    def _split_search(
        self, kind: str, key: str, year: int | None
    ) -> dict[str, Any] | None:
        """Série, ou filme com ano, com o título de duas línguas colado (AUD-27, 2026-12-16).

        As novelas da fonte vêm como "Vidas Partidas Paramparca" (pt-BR e
        turco) ou "A Promessa La Promesa", e a busca pela frase inteira não
        acha nada. Aqui o título é cortado em duas partes, cada parte vira
        uma busca, e um resultado só vale com prova das duas: uma parte bate
        com o nome ou o nome original, e a outra com o outro nome ou com um
        título alternativo do TMDB. Só séries: nos 40 filmes sem ficha mais
        frequentes de 2026-12-16 o corte achou 1 com 274 chamadas, nas 30
        séries achou 10 (4.632 de 12.414 episódios) com 140. Desde 2026-12-23
        vale também para filme com ano no título, que limita os candidatos.

        Quando o TMDB não tem nome pt-BR ("Altın Kafes" nos dois campos), a
        metade em português não tem com que ser comparada. A outra metade basta
        se for o nome original inteiro, com duas palavras ou mais, em língua
        que não é português nem inglês, e de uma obra só.
        """
        tv = kind == "series"
        words = key.split()
        tried: set[str] = set()
        alternatives: dict[int, list[str]] = {}
        for cut in range(len(words) - 1, 0, -1)[:SPLIT_MAX_CUTS]:
            left, right = " ".join(words[:cut]), " ".join(words[cut:])
            for query, other in ((left, right), (right, left)):
                if len(_canon(query)) < 4 or query in tried:
                    continue
                # Filme pede duas palavras de cada lado: "Janela 3" cortada em
                # "Janela" e "3" casava com o primeiro filme.
                if not tv and min(len(_canon(p).split()) for p in (left, right)) < 2:
                    continue
                tried.add(query)
                search = self._get(
                    "/search/tv" if tv else "/search/movie",
                    query=query,
                    language="pt-BR",
                    include_adult="false",
                )
                foreign: list[dict[str, Any]] = []
                for result in (search or {}).get("results", [])[:SEARCH_RESULTS]:
                    found_year = _result_year(result)
                    if not tv and found_year is None:
                        continue
                    tolerance = YEAR_TOLERANCE if tv else 1
                    if year and found_year and abs(found_year - year) > tolerance:
                        continue
                    name = str(result.get("name" if tv else "title") or "")
                    original = str(
                        result.get("original_name" if tv else "original_title") or ""
                    )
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
                        alternatives[tmdb_id] = self._alternative_names(kind, tmdb_id)
                    names = alternatives[tmdb_id]
                    if names and (
                        _name_score(other, names) >= MIN_SCORE
                        or _name_score(key, names) >= MIN_SCORE
                    ):
                        return result
                    if (
                        tv
                        # Em espanhol só a metade da direita é o original: a
                        # da esquerda se confunde com o português ("Vidas
                        # Cruzadas" é outra série, da Espanha).
                        and (query == right or result.get("original_language") != "es")
                        and _canon(query) == _canon(original) == _canon(name)
                        and len(_canon(query).split()) >= 2
                        and result.get("original_language") not in {None, "pt", "en"}
                    ):
                        foreign.append(result)
                if len(foreign) == 1:
                    return foreign[0]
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
        posters: frozenset[str] = frozenset(),
        seen: dict[int, dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        tv = kind == "series"
        search = self._get(
            "/search/tv" if tv else "/search/movie",
            query=query,
            language=language,
            include_adult="false",
            **({"first_air_date_year": year_param} if tv else {"year": year_param}),
        )
        ranked: list[tuple[float, float, dict[str, Any]]] = []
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
            if seen is not None:
                seen.setdefault(int(result["id"]), result)
            score = _name_score(query, names)
            same_year = check_year is not None and found_year == check_year
            if score < MIN_SCORE or _sequel_conflict(
                query, names, same_year=same_year, tv=tv
            ):
                rejected.append(result)
                continue
            ranked.append((score, float(result.get("popularity") or 0), result))
        ranked.sort(key=lambda rank: rank[:2], reverse=True)
        if not ranked and alternatives:
            for result in rejected[:3]:
                path = f"/tv/{result['id']}" if tv else f"/movie/{result['id']}"
                data = self._get(f"{path}/alternative_titles") or {}
                entries = data.get("results" if tv else "titles") or []
                names = [str(entry.get("title") or "") for entry in entries]
                if _name_score(query, names) >= MIN_SCORE and not _sequel_conflict(
                    query, names, tv=tv
                ):
                    return result
        if not ranked:
            return None
        # A capa desempata homônimos antes da popularidade. A da fonte nem
        # sempre é a principal da obra, por isso as imagens são conferidas.
        namesakes = [result for score, _, result in ranked if score == ranked[0][0]]
        if posters and len(namesakes) > 1:
            for result in namesakes[:POSTER_MAX_CHECKS]:
                if _outshone(result, namesakes):
                    continue
                poster = str(result.get("poster_path") or "").rsplit("/", 1)[-1]
                if poster in posters or posters & self._poster_names(
                    kind, int(result["id"])
                ):
                    return result
        return ranked[0][2]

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


#: O ``miss`` guarda a versão das regras que falharam (``MATCHER_VERSION``).
_MISS_PAYLOAD = json.dumps({"matcher": MATCHER_VERSION})
#: A expressão e o ``status`` repetem os do índice ``meta_imdb``; diferença de
#: texto entre os dois faz o SQLite voltar a varrer a tabela. Sem ``ORDER BY
#: key``: ele fazia o planejador preferir a chave primária e varrer o tipo todo.
_IMDB_LOOKUP = (
    "SELECT key, json_extract(payload, '$.year') FROM meta WHERE kind=? "
    "AND status='found' AND json_extract(payload, '$.imdb_id')=?"
)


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
        # Ponte dos addons (``keys_for_imdb``): o host só lê a cópia publicada,
        # então o índice nasce aqui, em quem grava. Só fichas achadas, que são
        # as únicas com JSON garantido e com id externo.
        connection.execute(
            "CREATE INDEX IF NOT EXISTS meta_imdb ON meta "
            "(kind, json_extract(payload, '$.imdb_id')) WHERE status='found'"
        )
        return connection

    def fresh_keys(self, kind: str, *, now: float | None = None) -> set[str]:
        now = time.time() if now is None else now
        with contextlib.closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT key FROM meta WHERE kind=? AND fetched_at >= "
                "CASE WHEN status<>'found' THEN ? ELSE ? END "
                "AND (status='found' OR payload=?)",
                (
                    kind,
                    now - MISS_TTL_DAYS * 86400,
                    now - FOUND_TTL_DAYS * 86400,
                    _MISS_PAYLOAD,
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
                "CASE WHEN status<>'found' THEN ? ELSE ? END "
                "AND (status='found' OR payload=?)",
                (
                    kind,
                    now - MISS_TTL_DAYS * 86400,
                    now - FOUND_TTL_DAYS * 86400,
                    _MISS_PAYLOAD,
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
                    json.dumps(payload, ensure_ascii=False)
                    if payload
                    else _MISS_PAYLOAD,
                    time.time(),
                ),
            )

    def dated(self, kind: str) -> dict[str, tuple[float, dict[str, Any]]]:
        """Tudo o que há do tipo: ``chave -> (quando, conteúdo)``."""
        with contextlib.closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT key,fetched_at,payload FROM meta WHERE kind=?", (kind,)
            ).fetchall()
        return {str(key): (float(at), json.loads(raw)) for key, at, raw in rows}

    def current_matches(self, kind: str) -> set[str]:
        """Chaves cuja ficha foi casada com as regras de hoje."""
        with contextlib.closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT key FROM meta WHERE kind=? AND status='found' "
                "AND json_extract(payload,'$.matcher')=?",
                (kind, MATCHER_VERSION),
            ).fetchall()
        return {str(key) for (key,) in rows}

    def forget(self, kind: str, keys: Iterable[str]) -> int:
        """Apaga as respostas destas chaves; devolve quantas eram fichas."""
        with contextlib.closing(self._connect()) as connection, connection:
            rows = [
                connection.execute(
                    "DELETE FROM meta WHERE kind=? AND key=? RETURNING status",
                    (kind, key),
                ).fetchall()
                for key in keys
            ]
        return sum(status == "found" for deleted in rows for (status,) in deleted)

    def posters(self, kind: str) -> dict[str, dict[str, Any]]:
        """``capa -> obra`` das fichas achadas, no formato da busca do TMDB."""
        with contextlib.closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT json_extract(payload,'$.poster_path'),"
                "json_extract(payload,'$.tmdb_id'),json_extract(payload,'$.title'),"
                "json_extract(payload,'$.original_title'),"
                "json_extract(payload,'$.year'),"
                "json_extract(payload,'$.vote_count') FROM meta "
                "WHERE kind=? AND status='found'",
                (kind,),
            ).fetchall()
        return {
            str(poster).rsplit("/", 1)[-1]: {
                "id": int(tmdb_id),
                "title": title or "",
                "original_title": original or "",
                "release_date": str(year or ""),
                "poster_path": poster,
                "vote_count": int(votes or 0),
            }
            for poster, tmdb_id, title, original, year, votes in rows
            if poster and tmdb_id
        }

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


#: Chaves por consulta: o SQLite recusa mais de 32.766 parâmetros.
LOOKUP_BATCH = 5000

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
            rows = [
                row
                for start in range(0, len(wanted), LOOKUP_BATCH)
                for batch in (wanted[start : start + LOOKUP_BATCH],)
                for row in connection.execute(
                    f"SELECT key,payload FROM meta WHERE kind=? AND status='found' "
                    f"AND key IN ({','.join('?' * len(batch))})",
                    (kind, *batch),
                )
            ]
    except sqlite3.Error:
        return {}
    sheets = {str(key): json.loads(payload) for key, payload in rows}
    for sheet in sheets.values():
        sheet.pop("matcher", None)  # controle do cache, não da ficha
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

    A busca usa o índice ``meta_imdb``; numa cópia publicada antes dele a
    mesma consulta varre a tabela e dá o mesmo resultado. O ano da ficha vai
    junto porque a chave não o tem: "Duna" de 1984 e de 2021 têm a mesma chave
    e uma ficha só. Cache ausente ou ilegível devolve vazio.
    """
    if not re.fullmatch(r"tt\d{5,10}", imdb_id) or not path.is_file():
        return {}
    try:
        with contextlib.closing(
            sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        ) as connection:
            rows = connection.execute(_IMDB_LOOKUP, (kind, imdb_id)).fetchall()
    except sqlite3.Error:
        return {}
    # ``título|ano`` (AUD-26): a ponte procura pelo título; o ano da ficha
    # filtra os homônimos depois.
    return {str(key).split("|", 1)[0]: _year(year) for key, year in sorted(rows)}


def _catalog_shelves(vod_db: Path, kind: str) -> dict[tuple[str, int | None], set[str]]:
    """Estantes de cada par ``(chave, ano)``; homônimos ficam separados."""
    table, where = (
        ("series", "") if kind == "series" else ("items", " WHERE kind='movie'")
    )
    with contextlib.closing(
        sqlite3.connect(f"file:{vod_db}?mode=ro", uri=True)
    ) as connection:
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        genre = "genre" if "genre" in columns else "''"
        rows = connection.execute(
            f"SELECT DISTINCT title,{genre} FROM {table}{where}"
        ).fetchall()
    shelves: dict[tuple[str, int | None], set[str]] = {}
    for title, shelf in rows:
        pair = match_key(str(title))
        if len(pair[0]) >= 2:
            shelves.setdefault(pair, set()).add(str(shelf))
    return shelves


def _uncataloged_pairs(
    shelves: Mapping[tuple[str, int | None], set[str]],
    kind: str,
    aliases: Mapping[tuple[str, str], vod_title_aliases.Alias],
) -> dict[tuple[str, int | None], str]:
    """Pares fora da busca e o motivo; quem está no dicionário revisado fica."""
    reasons = {
        pair: cinema_sections.uncataloged(names)
        for pair, names in shelves.items()
        if (kind, meta_key(*pair)) not in aliases
    }
    return {pair: reason for pair, reason in reasons.items() if reason}


def _catalog_hints(
    vod_db: Path, kind: str, known: Mapping[str, dict[str, Any]]
) -> dict[tuple[str, int | None], TitleHints]:
    """Capas, ids externos e pedaços do título de cada par do catálogo."""
    table = "series" if kind == "series" else "items"
    connection = sqlite3.connect(f"file:{vod_db}?mode=ro", uri=True)
    try:
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        fields = ",".join(
            name if name in columns else "''" for name in ("logo", "tvg_id")
        )
        where = "" if kind == "series" else " WHERE kind='movie'"
        rows = connection.execute(
            f"SELECT title,{fields},COUNT(*) FROM {table}{where} GROUP BY 1,2,3"
        ).fetchall()
    finally:
        connection.close()
    posters: dict[tuple[str, int | None], Counter[str]] = {}
    imdb_ids: dict[tuple[str, int | None], set[str]] = {}
    queries: dict[tuple[str, int | None], str] = {}
    segments: dict[tuple[str, int | None], tuple[str, ...]] = {}
    for title, logo, tvg_id, count in rows:
        pair = match_key(str(title))
        if poster := poster_name(logo):
            posters.setdefault(pair, Counter())[poster] += int(count)
        if IMDB_ID_RE.fullmatch(str(tvg_id or "")):
            imdb_ids.setdefault(pair, set()).add(str(tvg_id))
        if not pair[0].isascii():
            queries.setdefault(pair, re.split(r"\s*[\[(]", str(title), maxsplit=1)[0])
        if len(parts := _title_segments(str(title))) > 1:
            segments.setdefault(pair, parts)
    return {
        pair: TitleHints(
            posters=frozenset(posters.get(pair, ())),
            main_posters=_most_common(posters.get(pair, Counter())),
            imdb_ids=frozenset(imdb_ids.get(pair, ())),
            known=tuple(
                known[poster]
                for poster in sorted(posters.get(pair, ()))
                if poster in known
            ),
            query=queries.get(pair, ""),
            parts=segments.get(pair, ()),
        )
        for pair in {*posters, *imdb_ids, *queries, *segments}
    }


def _most_common(counts: Counter[str]) -> frozenset[str]:
    top = max(counts.values(), default=0)
    return frozenset(name for name, count in counts.items() if count == top)


def _title_segments(title: str) -> tuple[str, ...]:
    """Pedaços do título entre " - ", sem marcas nem ano."""
    title = _SHELF_PREFIX_RE.sub("", repair_title(title))
    parts = (match_key(part)[0] for part in re.split(r"\s+[-–—]\s+", title))
    return tuple(part for part in parts if part)


def _suspect_sheets(
    cache: MetadataCache,
    kind: str,
    pairs: Iterable[tuple[str, int | None]],
    hints: Mapping[tuple[str, int | None], TitleHints],
    aliases: Mapping[tuple[str, str], vod_title_aliases.Alias],
) -> set[tuple[str, int | None]]:
    """Pares cuja ficha em cache as regras de hoje não dariam.

    A ficha vale 180 dias; sem isto, o homônimo achado por uma regra antiga
    ficaria no catálogo até vencer. A capa com outra dona é conferida sempre.
    Sequência trocada e título em pedaços são conferidos uma vez por versão das regras (campo ``matcher`` da ficha).
    """
    wanted = [pair for pair in pairs if (kind, meta_key(*pair)) not in aliases]
    found: dict[Any, Any] = lookup_cached(cache.path, kind, wanted)
    current = cache.current_matches(kind)
    suspects: set[tuple[str, int | None]] = set()
    for pair, sheet in found.items():
        own = hints.get(pair) or TitleHints()
        owner = None if own.imdb_ids else cover_owner(kind, pair[0], pair[1], own)
        if owner is not None:
            if owner["id"] != sheet.get("tmdb_id"):
                suspects.add(pair)
            continue
        if meta_key(*pair) in current:
            continue
        names = [str(sheet.get("title") or ""), str(sheet.get("original_title") or "")]
        if (kind == "series" and len(own.parts) > 1) or _sequel_conflict(
            pair[0],
            names,
            same_year=pair[1] is not None and pair[1] == _year(sheet.get("year")),
            tv=kind == "series",
        ):
            suspects.add(pair)
    return suspects


def _alias_mismatches(
    cache: MetadataCache,
    kind: str,
    pairs: Iterable[tuple[str, int | None]],
    aliases: Mapping[tuple[str, str], vod_title_aliases.Alias],
) -> set[tuple[str, int | None]]:
    """Pares do dicionário cuja ficha em cache é de outra obra."""
    wanted = {
        pair: aliases[kind, meta_key(*pair)].tmdb_id
        for pair in pairs
        if (kind, meta_key(*pair)) in aliases
    }
    found: dict[Any, Any] = lookup_cached(cache.path, kind, wanted)
    return {
        pair
        for pair, tmdb_id in wanted.items()
        if (found.get(pair) or {}).get("tmdb_id") != tmdb_id
    }


def title_restorer(cache_path: Path) -> Callable[[str], str]:
    """Função que devolve o título inteiro de um filme cortado na vírgula.

    A fonte entrega "Cravo e Canela (1983)" e a ficha diz "Gabriela, Cravo e
    Canela". O dicionário revisado vence o cache; sem prova de que o título é
    a sobra de uma vírgula, ele sai como entrou.
    """
    full: dict[str, str] = {
        key: alias.title
        for (kind, key), alias in vod_title_aliases.registry().items()
        if kind == "movie"
    }
    if cache_path.is_file():
        with (
            contextlib.suppress(sqlite3.Error),
            contextlib.closing(
                sqlite3.connect(f"file:{cache_path}?mode=ro", uri=True, timeout=5)
            ) as connection,
        ):
            for key, title in connection.execute(
                "SELECT key,json_extract(payload,'$.title') FROM meta "
                "WHERE kind='movie' AND status='found' "
                "AND instr(json_extract(payload,'$.title'),',')"
            ):
                full.setdefault(str(key), str(title))
    full = {
        key: title
        for key, title in full.items()
        if comma_tail(key.partition("|")[0], title)
    }
    # "Charlie Brown" sem ano é a sobra de quinze especiais: não há como saber
    # qual, e os episódios diferentes ficariam todos com o nome de um só.
    dated: dict[str, set[str]] = {}
    for key, title in full.items():
        base, _, year = key.partition("|")
        if year:
            dated.setdefault(base, set()).add(_canon(title))
    for base, names in dated.items():
        if base in full and names != {_canon(full[base])}:
            del full[base]

    def restore(title: str) -> str:
        key, year = match_key(title)
        name = full.get(meta_key(key, year))
        mark = re.search(r"\s*[\[(]", title)
        base, suffix = (
            (title[: mark.start()], title[mark.start() :]) if mark else (title, "")
        )
        # "Título HD": o que não é nome fica dentro da base, e trocá-la o apagaria.
        if name is None or _canon(base) != _canon(key):
            return title
        return name + suffix

    return restore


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
    summary = {
        "found": 0,
        "miss": 0,
        "vertical": 0,
        "aside": 0,
        "skipped": 0,
        "errors": 0,
    }
    aliases: Mapping[tuple[str, str], vod_title_aliases.Alias] = getattr(
        client, "aliases", {}
    )
    for kind in kinds:
        # Pares (chave, ano), não só a chave (AUD-26): antes, o primeiro ano
        # achado valia para todos os homônimos e a ficha ia para o errado.
        shelves = _catalog_shelves(vod_db, kind)
        aside = _uncataloged_pairs(shelves, kind, aliases)
        cache.forget(kind, (meta_key(*pair) for pair in aside))
        summary["vertical"] += sum(reason == "vertical" for reason in aside.values())
        summary["aside"] += len(aside)
        pairs = shelves.keys() - aside.keys()
        weights = _catalog_weights(vod_db, kind)
        hints = _catalog_hints(vod_db, kind, cache.posters(kind))
        wrong = _alias_mismatches(cache, kind, pairs, aliases)
        wrong |= _suspect_sheets(cache, kind, pairs, hints, aliases)
        fresh = {} if refresh else cache.fresh_status(kind)
        # "Farol (2006)" usa emprestada a ficha de "Farol": quando ela troca de
        # obra, os títulos com ano que dependiam dela também são consultados.
        replaced = {key for key, year in wrong if year is None}
        wrong |= {
            pair
            for pair in pairs
            if pair[0] in replaced and pair[1] and meta_key(*pair) not in fresh
        }
        pending = sorted(
            (
                pair
                for pair in pairs
                if pair in wrong or not _pair_satisfied(*pair, fresh)
            ),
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
            pair: tuple[str, int | None],
            kind: str = kind,
            hints: Mapping[tuple[str, int | None], TitleHints] = hints,
        ) -> tuple[str, dict[str, Any] | None, bool]:
            key, year = pair
            stored = meta_key(key, year)
            try:
                if pair in hints:
                    return stored, client.lookup(kind, key, year, hints[pair]), True
                return stored, client.lookup(kind, key, year), True
            except HTTPError as exc:
                if exc.code in (401, 403):
                    raise
                return stored, None, False
            except (URLError, TimeoutError, ValueError):
                return stored, None, False

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for done, (pair, (key, payload, ok)) in enumerate(
                zip(pending, pool.map(resolve, pending), strict=True), start=1
            ):
                if not ok:
                    summary["errors"] += 1
                    continue
                cache.store(
                    kind, key, payload and {**payload, "matcher": MATCHER_VERSION}
                )
                summary["found" if payload else "miss"] += 1
                if done % 250 == 0:
                    log(f"vod-enrich {kind}: {done}/{len(pending)}")
    log(
        "vod-enrich: {found} encontrados, {miss} sem correspondência, "
        "{aside} fora da busca ({vertical} minisséries verticais), "
        "{skipped} em cache, {errors} erros".format(**summary)
    )
    return summary


def catalog_coverage(
    vod_db: Path,
    cache_path: Path,
    aliases: Mapping[tuple[str, str], vod_title_aliases.Alias] | None = None,
) -> dict[str, dict[str, int]]:
    """Títulos do catálogo de hoje, por tipo: total, com ficha, sem ficha e fora.

    O resumo do enrich só conta o que foi consultado naquele run, e o cache
    guarda títulos que já saíram do catálogo. Nenhum dos dois responde quantos
    títulos estão sem ficha: em 2026-12-23 o aviso dizia 462, e eram 10.351.
    """
    aliases = vod_title_aliases.registry() if aliases is None else aliases
    coverage: dict[str, dict[str, int]] = {}
    for kind in vod_title_aliases.KINDS:
        try:
            shelves = _catalog_shelves(vod_db, kind)
        except sqlite3.Error:
            return {}  # sem catálogo legível, o enrich segue sem o total
        aside = _uncataloged_pairs(shelves, kind, aliases)
        pairs = shelves.keys() - aside.keys()
        found = len(lookup_cached(cache_path, kind, pairs))
        coverage[kind] = {
            "titles": len(shelves),
            "found": found,
            "missing": len(pairs) - found,
            "aside": len(aside),
        }
    return coverage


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


def _enrich_episodes(
    vod_db: Path,
    cache: MetadataCache,
    client: TmdbClient,
    *,
    log: Callable[[str], None],
    budget: int | None = None,
    budgets: Mapping[str, int] | None = None,
    workers: int = 8,
    refresh: bool = False,
    **_: Any,
) -> dict[str, int]:
    """Nome dos episódios, dentro do orçamento de séries e do teto de tempo.

    Só o ``--budget 0`` escrito no comando ("todas") tira o teto de tempo: no
    run do pipeline ele vale sempre.
    """
    # O módulo dos nomes lê o cache de fichas, que mora aqui.
    import vod_episode_names

    limit = (budgets or {}).get("series", budget)
    if limit is None:
        limit = vod_episode_names.SERIES_BUDGET
    elif limit:
        limit = max(1, min(limit, vod_episode_names.SERIES_BUDGET))
    try:
        return vod_episode_names.enrich(
            vod_db,
            cache,
            client,
            budget=limit,
            workers=workers,
            refresh=refresh,
            max_seconds=None if budget == 0 else vod_episode_names.MAX_SECONDS,
            log=log,
        )
    except sqlite3.Error as exc:
        # As fichas já foram gravadas: o nome do episódio não as reprova.
        log(f"vod-episodes ignorado: {exc}")
        return {}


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
        cache = MetadataCache(cache_path)
        summary = enrich_catalog(vod_db, cache, client, log=progress, **kwargs)
        if "series" in state["kinds"]:
            state["episodes"] = _enrich_episodes(
                vod_db, cache, client, log=progress, **kwargs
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
        catalog=catalog_coverage(vod_db, cache_path),
        omdb_exhausted=client.omdb_exhausted,
        finished_at=_now_iso(),
    )
    _write_state(state_path, state)
    return summary
