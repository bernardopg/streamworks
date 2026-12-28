"""Nome dos episódios do Cinema (ATV-23).

A página da série listava os episódios só por número. O nome tem duas origens:
o título que a fonte escreveu ("Série S01E02 - O Nome") e a temporada no TMDB.
A fonte vem primeiro, porque descreve o arquivo que vai tocar; o TMDB completa
o que falta. Sem nenhum dos dois o campo ``episode_title`` é ``null``: quem
escreve "Episódio N" é o cliente.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from iptv_vod import _EPISODE_RE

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
        names = sorted(
            {_untagged(name) for name in (title[: code.start()], *series)},
            key=lambda name: (-len(name), name),
        )
        name = _drop_series(_untagged(rest), names)
        again = _EPISODE_RE.match(name)
        if again and not again.group("s2"):
            # "Série S01E01 - Série S01E01 - Nome": o código repetido também sai.
            name = _drop_series(_trim(name[again.end() :]), names)
        return real_name(name)
    return None


def attach(
    items: Iterable[dict[str, Any]], series: Mapping[str, Any], season: int
) -> None:
    """Grava ``episode_title`` em cada episódio de uma temporada.

    Qualquer cópia serve: a melhor fonte para tocar nem sempre é a que traz o
    nome.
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
