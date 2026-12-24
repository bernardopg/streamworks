"""Seções do Cinema: Animes, Doramas, Novelas, Novelinhas e Desenhos.

Filme e série dizem o formato do título; a seção diz de que estante ele é. Um
anime é uma série (ou um filme) que o usuário procura na estante de animes, e o
mesmo vale para dorama, novela, novelinha (minissérie em pé, de episódios
curtos) e desenho.

A seção sai de três lugares, sempre pela mesma regra:

- **tipo do catálogo** de um addon: ``anime`` é do protocolo (Kitsu,
  Torrentio); os outros ids daqui valem como tipo também, para as listas do
  usuário e para addons próprios;
- **nome** do catálogo de um addon (``Crunchyroll``, ``K-Drama``);
- **grupo** de uma lista ou **gênero** do catálogo próprio
  (``Series | Dorama``, ``Animes Dublados``, ``Dramas Curtos``).

Só o nome da estante é lido, nunca o título da obra: um filme chamado
"A Novela" não vira novela. Módulo puro, sem rede e sem estado.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Section:
    id: str
    label: str
    description: str


SECTIONS = (
    Section("anime", "Animes", "Animação japonesa, em séries e filmes."),
    Section("dorama", "Doramas", "Séries da Coreia, do Japão e da China."),
    Section("novela", "Novelas", "Novelas brasileiras, mexicanas e turcas."),
    Section("novelinha", "Novelinhas", "Minisséries em pé, de episódios curtos."),
    Section("desenho", "Desenhos", "Desenhos e animações para a família."),
)
#: Ids na ordem em que as seções aparecem. Valem também como tipo de catálogo.
IDS = tuple(section.id for section in SECTIONS)
_BY_ID = {section.id: section for section in SECTIONS}

#: Estantes dos tipos do protocolo, para a fileira que não é de seção nenhuma.
MOVIE, SERIES, LIVE = "movie", "series", "live"
_BASE = {"movie": MOVIE, "series": SERIES, "tv": LIVE, "channel": LIVE}

# A ordem decide o empate. "Novelinha" contém "novela" e "Dramas Curtos" não é
# dorama, então novelinha vem antes dos dois; "Animes | Infantil" é anime.
_RULES = tuple(
    (section, re.compile(pattern))
    for section, pattern in (
        (
            "novelinha",
            r"\bnovelinhas?\b|\bmini ?novelas?\b|\bdramas? curtos?\b"
            r"|\bshort dramas?\b|\bmicro ?dramas?\b|\breels? ?shorts?\b"
            r"|\bdramas? verticais\b|\bdrama vertical\b",
        ),
        ("anime", r"\banimes?\b|\bdonghuas?\b|\bcruncho?y?roll\b|\bfunimation\b"),
        (
            "dorama",
            r"\bdoramas?\b|\b[kcj] ?dramas?\b"
            r"|\bdramas? (?:coreanos?|asiaticos?|japoneses?|chineses?)\b"
            r"|\b(?:korean|asian) dramas?\b",
        ),
        ("novela", r"\b(?:tele)?novelas?\b|\bsoap(?: operas?)?\b|\bturcas?\b"),
        (
            "desenho",
            r"\bdesenhos?\b|\bkids?\b|\binfanti(?:l|s)\b|\bcartoons?\b"
            r"|\bcriancas?\b|\banimac(?:ao|oes)\b|\banimations?\b",
        ),
    )
)
#: Grupos que as fontes usam para conteúdo adulto ("XXX_RUS", "FILMES | XXX
#: ADULTOS", "FILMES PORNO"). Casa pelo gênero declarado, não pelo título.
ADULT_GENRE = re.compile(
    # "Adult Swim" é o bloco de animação do Cartoon Network, não estante +18.
    r"xxx|adult(?!\s*swim)|porn|erotic|er[oó]tic|hentai|\+ ?18|18 ?\+",
    re.IGNORECASE,
)
_NOT_WORD_RE = re.compile(r"[^a-z0-9]+")


def _fold(value: object) -> str:
    """Minúsculas, sem acento, com a pontuação virando espaço."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return _NOT_WORD_RE.sub(" ", text).strip()


def classify(*names: object) -> str:
    """Seção do nome de uma estante (catálogo, grupo, gênero); vazio se nenhuma."""
    text = " ".join(filter(None, (_fold(name) for name in names)))
    if not text:
        return ""
    for section, pattern in _RULES:
        if pattern.search(text):
            return section
    return ""


#: Estantes do que o TMDB não cataloga, fora adulto e novelinha.
_UNCATALOGED = (
    ("music", re.compile(r"\bkaraokes?\b|\bvideoke\b|\bmv\b")),
    ("newsreel", re.compile(r"\bcinejorna(?:l|is)\b|\bnewsreels?\b")),
)
#: Estantes que não dizem o que o título é.
_GENERIC_SHELVES = frozenset({"", "filme", "filmes", "movie", "movies", "vod"})


def uncataloged(shelves: Iterable[object]) -> str:
    """Por que as estantes de um título o deixam fora da busca de fichas.

    ``adult``, ``vertical``, ``music`` ou ``newsreel``; vazio para o título
    comum. Nesses casos o TMDB só tinha a ficha de um filme homônimo. Uma
    estante comum com nome próprio basta para o título ser comum; "Filmes"
    não diz nada, e as fontes repetem os dramas verticais nela.
    """
    reasons = set()
    for shelf in shelves:
        text = _fold(shelf)
        if ADULT_GENRE.search(str(shelf)):
            reasons.add("adult")
        elif text in _GENERIC_SHELVES:
            continue
        elif classify(text) == "novelinha":
            reasons.add("vertical")
        else:
            reasons.add(
                next((name for name, rule in _UNCATALOGED if rule.search(text)), "")
            )
    return "" if "" in reasons else min(reasons, default="")


def for_catalog(content_type: object, *names: object) -> str:
    """Estante de um catálogo de addon.

    O tipo de seção vence o nome. Canal ao vivo é sempre ``live``: uma fileira
    "Canais de anime" continua sendo de canais. Tipo desconhecido não tem
    estante (vazio).
    """
    if content_type in _BY_ID:
        return str(content_type)
    base = _BASE.get(content_type if isinstance(content_type, str) else "", "")
    if base in {"", LIVE}:
        return base
    return classify(*names) or base


def label(section_id: str) -> str:
    """Rótulo de uma seção; o próprio id quando ela não é conhecida."""
    section = _BY_ID.get(section_id)
    return section.label if section else section_id


def public(section_id: str, **counts: int) -> dict[str, Any]:
    """A seção como a API a entrega, com as contagens de quem chama."""
    section = _BY_ID[section_id]
    return {
        "id": section.id,
        "label": section.label,
        "description": section.description,
        **counts,
    }
