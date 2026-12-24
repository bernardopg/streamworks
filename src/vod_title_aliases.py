"""Dicionário permanente de correspondências revisadas entre VOD e TMDB.

O cache de fichas expira (180 dias) e pode ser refeito do zero; a revisão
humana não pode ir junto. ``vod_title_aliases.json`` guarda, por tipo e pela
chave ``título|ano`` do cache, o id do TMDB que alguém conferiu. O enrich
consulta este arquivo antes de qualquer busca e troca a ficha em cache que
aponta para outra obra.

Fica em ``src/`` e não em ``config/``: o ``config/`` do contêiner é bind mount
mutável e não teria este arquivo (mesmo motivo de ``channel_families.json``).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

REGISTRY_PATH = Path(__file__).with_name("vod_title_aliases.json")
KINDS = ("movie", "series")


@dataclass(frozen=True)
class Alias:
    tmdb_id: int
    title: str
    year: int | None


def load(path: Path = REGISTRY_PATH) -> dict[tuple[str, str], Alias]:
    """``(tipo, chave) -> obra``; registro malformado levanta ``ValueError``."""
    data = json.loads(path.read_text(encoding="utf-8"))
    aliases: dict[tuple[str, str], Alias] = {}
    for kind in KINDS:
        for key, entry in data[kind].items():
            tmdb_id, title, year = entry["tmdb_id"], entry["title"], entry["year"]
            if not isinstance(tmdb_id, int) or tmdb_id <= 0 or not title:
                raise ValueError(f"correspondência inválida: {kind} {key!r}")
            aliases[kind, key] = Alias(tmdb_id, title, year)
    return aliases


@lru_cache(maxsize=1)
def registry() -> Mapping[tuple[str, str], Alias]:
    """O registro versionado, lido uma vez por processo."""
    return MappingProxyType(load())
