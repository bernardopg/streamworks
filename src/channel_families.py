"""Registro canônico de famílias de canais e regras de classificação.

Até 2026-12-09 a classificação do Hub vivia em regex espalhadas e em busca por
substring nos ``include`` de ``profiles.json``. O resultado medido no snapshot
``f8495fdb`` (75.807 cards):

- a prateleira Esportes enchia o teto de 600 cards com canais FAST estrangeiros
  (Cornhole, Strongman) e deixava de fora SporTV, SporTV 2 e Premiere 2 a 8;
- ``"premiere"`` como substring punha Golden Premiere, Universal Premiere,
  Paris Premiere e Film1 Premiere em Esportes;
- a marca vinha do primeiro título visto, com emoji e carimbo ("SPORTV 3 🇧🇷",
  "CANAIS | PREMIERE"), e partia o filtro Emissora;
- rádios ESPN americanas e a Ici Première eram tratadas como canal de TV.

Este módulo carrega ``channel_families.json`` (ao lado deste arquivo) e expõe
as decisões que o servidor, a auditoria e a playlist brasileira compartilham.
O Android lê uma cópia idêntica como recurso Java (``ChannelFamilies.kt``).
A chave do card continua calculada por ``control_room_server._channel_group_key``:
o registro só classifica.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

REGISTRY_PATH = Path(__file__).with_name("channel_families.json")


@dataclass(frozen=True)
class Family:
    """Uma família do registro (ver o cabeçalho de ``channel_families.json``)."""

    id: str
    brand: str
    country: str
    shelf: str
    sports: tuple[str, ...]
    keys: re.Pattern[str]
    keywords: frozenset[str]
    order: int


@dataclass(frozen=True)
class Registry:
    families: tuple[Family, ...]
    radio_groups: tuple[re.Pattern[str], ...]
    radio_titles: tuple[re.Pattern[str], ...]
    radio_blocked_shelves: frozenset[str]
    adult_groups: tuple[re.Pattern[str], ...]
    adult_titles: tuple[re.Pattern[str], ...]
    #: palavra-chave → id da família dona.
    keyword_owner: dict[str, str]


def _compile_registry(doc: dict) -> Registry:
    families: list[Family] = []
    owner: dict[str, str] = {}
    for order, raw in enumerate(doc.get("families", [])):
        keys = "|".join(f"(?:{pattern})" for pattern in raw["keys"])
        keywords = frozenset(str(word).casefold() for word in raw.get("keywords", []))
        family = Family(
            id=str(raw["id"]),
            brand=str(raw["brand"]),
            country=str(raw.get("country", "")).upper(),
            shelf=str(raw.get("shelf", "")),
            sports=tuple(str(sport) for sport in raw.get("sports", [])),
            keys=re.compile(keys),
            keywords=keywords,
            order=order,
        )
        for word in keywords:
            if word in owner:
                raise ValueError(f"palavra-chave {word!r} com duas famílias donas")
            owner[word] = family.id
        families.append(family)
    radio = doc.get("radio", {})
    adult = doc.get("adult", {})
    return Registry(
        adult_groups=tuple(re.compile(p, re.I) for p in adult.get("groups", [])),
        adult_titles=tuple(re.compile(p, re.I) for p in adult.get("titles", [])),
        families=tuple(families),
        radio_groups=tuple(re.compile(p, re.I) for p in radio.get("groups", [])),
        radio_titles=tuple(re.compile(p, re.I) for p in radio.get("titles", [])),
        radio_blocked_shelves=frozenset(radio.get("blocked_shelves", [])),
        keyword_owner=owner,
    )


@lru_cache(maxsize=1)
def registry() -> Registry:
    """Registro compilado; lido uma vez por processo."""
    return _compile_registry(json.loads(REGISTRY_PATH.read_text(encoding="utf-8")))


@lru_cache(maxsize=65536)
def family_for_key(key: str) -> Family | None:
    """Família dona da chave de card, ou ``None``."""
    for family in registry().families:
        if family.keys.fullmatch(key):
            return family
    return None


@lru_cache(maxsize=262144)
def is_radio(title: str, group: str = "", group_raw: str = "") -> bool:
    """Estação de rádio: grupo de rádio, frequência AM/FM ou "Rádio ..." no título."""
    reg = registry()
    if any(p.search(text) for p in reg.radio_groups for text in (group, group_raw)):
        return True
    return any(p.search(title) for p in reg.radio_titles)


@lru_cache(maxsize=262144)
def is_adult(title: str, group: str = "", group_raw: str = "") -> bool:
    """Conteúdo adulto pelos marcadores locais do registro (grupo ou título)."""
    reg = registry()
    if any(p.search(text) for p in reg.adult_groups for text in (group, group_raw)):
        return True
    return any(p.search(title) for p in reg.adult_titles)


def radio_blocked(shelf: str) -> bool:
    """A prateleira recusa rádios (Esportes, Notícias, Filmes e Séries, Infantil)."""
    return shelf in registry().radio_blocked_shelves


@lru_cache(maxsize=4096)
def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    # Começo de palavra, não substring: "rt" casava "spoRTs" e "sport" casava
    # "eSPORTes" no meio. Palavras de até 2 letras (rt, dw) também exigem fim
    # de palavra; as demais aceitam sufixo ("esporte" → "esportes", "hbo" →
    # "HBO2").
    end = "(?![a-z])" if len(keyword) <= 2 else ""
    return re.compile(rf"(?<![a-z0-9]){re.escape(keyword)}{end}")


def keyword_matches(keyword: str, text: str, family_id: str = "") -> bool:
    """``keyword`` aparece em ``text`` (minúsculo) como início de palavra.

    Uma palavra que tem família dona ("premiere", "espn", "sportv") só vale
    para os canais dessa família: o nome sozinho não diz que Golden Premiere
    ou "ESPN 690 Jacksonville" (rádio) são o canal de esporte.
    """
    word = keyword.casefold()
    owner = registry().keyword_owner.get(word)
    if owner is not None and owner != family_id:
        return False
    return bool(_keyword_pattern(word).search(text))


_TITLE_NOISE_RE = re.compile(
    r"[\[(][^\])]*[\])]|\b(?:UHD|FHD|HD|SD|4K|H\.?26[45]|HEVC|ALT|OP\.?\s*\d+)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=65536)
def approx_key(title: str) -> str:
    """Chave aproximada do título, sem depender do ``control_room_server``.

    Serve ao pipeline, que não importa o servidor: tira acento, conteúdo entre
    colchetes ou parênteses, qualidade e codec, e cola o resto em maiúsculas
    ("PREMIERE 4 FHD H.265" → "PREMIERE4"). Não substitui a chave do card.
    """
    # O marcador some na conversão ASCII. Remover antes apenas o sufixo
    # de categoria esportiva gerado pelo pipeline, preservando outras edições.
    title = re.sub(r"\s*•\s*Esportes\s*$", "", title, flags=re.I)
    folded = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    cleaned = _TITLE_NOISE_RE.sub(" ", folded)
    return re.sub(r"[^A-Z0-9+]", "", cleaned.upper())


def family_for_title(title: str) -> Family | None:
    """Família do título pela chave aproximada (uso no pipeline)."""
    key = approx_key(title)
    return family_for_key(key) if key else None
