"""Conversor das listas do Saimo TV para os itens de ``addon_lists``.

O Saimo publica dois endereços estáticos, sem M3U:

- **canais** (``canais.txt``): um canal por bloco, linhas ``chave: valor``.
  ``canal:`` abre o bloco; ``fonte:`` acrescenta uma fonte, e ``qualidade``,
  ``nome``, ``referer``, ``agente`` e ``chave`` valem para a fonte logo acima.
  ``radios.txt`` traz as rádios, ``nome|endereço|logo`` por linha.
- **acervo** (``indice.txt``): filmes e séries fatiados por letra, para caber
  em TV box. O índice lista as bases (``base: N endereço``) e as letras; cada
  fonte é ``N:resto`` (base ``N`` + resto, ``.mp4`` se o resto não tem
  extensão) ou um endereço inteiro. ``filmes-<letra>.txt`` tem
  ``título<TAB>dub=…<TAB>leg=…``; ``series-<letra>.txt`` aponta o pedaço de
  cada série, e ``series-<letra>-<n>.txt`` tem ``@título<TAB>ano`` seguido de
  ``temporada<TAB>episódio<TAB>versão<TAB>fontes``.

Aqui isso vira o mesmo dicionário de :func:`addon_lists.parse_m3u`, com dois
campos a mais: ``label`` (o que diferencia a fonte principal) e ``alts`` (as
outras fontes do mesmo canal, filme ou episódio). Um canal com cinco fontes é
um item com quatro alternativas, não cinco canais repetidos.

A fonte DASH com ``chave:`` (ClearKey) leva a chave junto (ADD-18). Fica de
fora, de propósito: base desligada pelo próprio Saimo (host ``.invalid``),
chave malformada e o guia ``epg.json``, que não é XMLTV.

Só biblioteca padrão; a rede fica com quem chama (``read``).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from typing import Any
from urllib.parse import quote, urlsplit

import addon_contract
from iptv_playback_headers import sanitize_playback_headers

#: Lê um arquivo do endereço pelo nome; ``None`` quando ele não existe (404).
Reader = Callable[[str], Iterable[str] | None]

CHANNELS_FILE = "canais.txt"
RADIOS_FILE = "radios.txt"
INDEX_FILE = "indice.txt"
CATEGORIES_FILE = "categorias.txt"
RADIO_GROUP = "Rádios"
#: Fontes guardadas por item; o resto raramente toca e só incha o banco.
MAX_SOURCES = 8
_MAX_URL = 2000
_MAX_BASES = 400
_MAX_PIECES = 400
_VERSIONS = {"dub": "Dublado", "leg": "Legendado"}
_QUALITY = {"4k": "4K", "uhd": "4K", "fhd": "Full HD", "hd": "HD", "sd": "SD"}
_CATEGORIES = {
    "anime": "Anime",
    "dorama": "Dorama",
    "novela": "Novela",
    "kids": "Infantil",
}
_LETTER_RE = re.compile(r"^(?:#|[A-Z0-9])$")
_PIECE_RE = re.compile(r"^\d{1,4}$")


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold().strip()


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _playable(url: str) -> str:
    """A URL se ela pode virar stream; vazio para o resto."""
    candidate = url.strip()
    if not candidate.startswith(("http://", "https://")):
        return ""
    if len(candidate) > _MAX_URL or re.search(r"[\x00-\x20\x7f]", candidate):
        return ""
    try:
        host = urlsplit(candidate).hostname or ""
    except ValueError:
        return ""
    # ``desativado.invalid`` é como o Saimo desliga uma base sem renumerar.
    if not host or host == "invalid" or host.endswith(".invalid"):
        return ""
    return candidate


def _logo(value: str) -> str:
    logo = value.strip()
    # ``http`` também: a tela pede pelo proxy de imagens do servidor (ADD-17).
    return logo if logo.startswith(("https://", "http://")) and len(logo) < 1000 else ""


def _item(
    kind: str,
    name: str,
    sources: list[dict[str, Any]],
    *,
    grp: str = "",
    logo: str = "",
) -> dict[str, Any] | None:
    """Um item de ``addon_lists`` com a primeira fonte e as alternativas."""
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source in sources:
        if source["url"] not in seen:
            seen.add(source["url"])
            unique.append(source)
    if not unique or not name:
        return None
    first, rest = unique[0], unique[1:MAX_SOURCES]
    return {
        "id": _digest(first["url"]),
        "kind": kind,
        "name": name,
        "grp": addon_contract.clean_text(grp, 80),
        "logo": _logo(logo),
        "url": first["url"],
        "headers": first["headers"],
        "clear_keys": first.get("clear_keys", {}),
        "label": first["label"],
        "alts": rest,
        "series_id": "",
        "series": "",
        "season": None,
        "episode": None,
        "tvg_id": "",
        "stream_ref": "",
        "archive_days": 0,
    }


def _source(url: str, label: str = "") -> dict[str, Any]:
    return {
        "url": url,
        "label": addon_contract.clean_text(label, 60),
        "headers": {},
    }


# -- canais ------------------------------------------------------------------


def parse_channels(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Canais de um ``canais.txt``, um item por canal."""
    name = group = logo = ""
    sources: list[dict[str, Any]] = []
    #: A fonte que recebe ``qualidade``, ``nome``, ``referer`` e ``agente``.
    current: dict[str, Any] | None = None
    quality = label = ""

    def close_source() -> None:
        nonlocal current, quality, label
        if current is not None and not current["drm"]:
            source = {
                "url": current["url"],
                "label": addon_contract.clean_text(label or quality, 60),
                "headers": sanitize_playback_headers(current["headers"]),
            }
            if current.get("clear_keys"):
                source["clear_keys"] = current["clear_keys"]
            sources.append(source)
        current, quality, label = None, "", ""

    def close_channel() -> dict[str, Any] | None:
        close_source()
        item = _item("tv", name, sources, grp=group, logo=logo)
        sources.clear()
        return item

    for raw in lines:
        line = raw.strip("﻿ \t\r\n")
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition(":")
        if not separator:
            continue
        key, value = key.strip().casefold(), value.strip()
        if key == "canal":
            item = close_channel()
            if item is not None:
                yield item
            name = addon_contract.clean_text(value, 200)
            group = logo = ""
        elif key == "categoria":
            group = value
        elif key == "logo":
            logo = value
        elif key == "fonte":
            close_source()
            url = _playable(value)
            current = {"url": url, "headers": {}, "drm": not url}
        elif current is None:
            continue
        elif key == "qualidade":
            quality = _QUALITY.get(value.casefold(), value)
        elif key == "nome":
            label = value
        elif key == "referer":
            current["headers"]["Referer"] = value
        elif key == "agente":
            current["headers"]["User-Agent"] = value
        elif key == "chave":
            # DASH com ClearKey (ADD-18): a chave vai com a fonte; chave
            # malformada tira a fonte, que só daria tela preta.
            keys = addon_contract.parse_clear_key(value)
            current["clear_keys"] = keys
            current["drm"] = current["drm"] or not keys
    item = close_channel()
    if item is not None:
        yield item


def parse_radios(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Rádios de um ``radios.txt`` (``nome|endereço|logo``)."""
    for raw in lines:
        line = raw.strip("﻿ \t\r\n")
        if not line or line.startswith("#"):
            continue
        fields = [field.strip() for field in line.split("|")]
        if len(fields) < 2:
            continue
        url = _playable(fields[1])
        if not url:
            continue
        # Rádio sem nome cai aqui: ``_item`` não aceita nome vazio.
        item = _item(
            "tv",
            addon_contract.clean_text(fields[0], 200),
            [_source(url)],
            grp=RADIO_GROUP,
            logo=fields[2] if len(fields) > 2 else "",
        )
        if item is not None:
            yield item


def looks_like_channels(lines: Iterable[str]) -> bool:
    """A primeira linha útil é ``canal:``? (arquivo do Saimo enviado como lista)"""
    for raw in lines:
        line = raw.strip("﻿ \t\r\n")
        if line and not line.startswith("#"):
            return line.casefold().startswith("canal:")
    return False


# -- acervo ------------------------------------------------------------------


def _expand(value: str, bases: list[str]) -> str:
    """``N:resto`` vira a base ``N`` mais o resto; endereço inteiro passa."""
    item = value.strip()
    if item.startswith(("http://", "https://")):
        return _playable(item)
    number, separator, rest = item.partition(":")
    if not separator or not rest or not number.isdigit():
        return ""
    index = int(number)
    if index >= len(bases) or not bases[index]:
        return ""
    return _playable(bases[index] + (rest if "." in rest else f"{rest}.mp4"))


def _sources(field: str, label: str, bases: list[str]) -> list[dict[str, Any]]:
    found = []
    for part in field.split(","):
        url = _expand(part, bases)
        if url:
            found.append(_source(url, label))
    return found


def parse_index(lines: Iterable[str]) -> tuple[list[str], list[str]]:
    """``(bases, letras)`` de um ``indice.txt``."""
    bases: list[str] = []
    letters: list[str] = []
    for raw in lines:
        line = raw.strip("﻿\r\n")
        if line.startswith("base:"):
            number, _, address = line[5:].strip().partition(" ")
            if number.isdigit() and int(number) < _MAX_BASES:
                index = int(number)
                bases.extend([""] * (index + 1 - len(bases)))
                bases[index] = address.strip()
            continue
        letter = line.split("\t", 1)[0].strip()
        if _LETTER_RE.fullmatch(letter) and letter not in letters:
            letters.append(letter)
    return bases, letters


def parse_categories(lines: Iterable[str]) -> dict[tuple[str, str], str]:
    """``(tipo, título) -> grupo`` de um ``categorias.txt`` (``f``/``s``)."""
    groups: dict[tuple[str, str], str] = {}
    for raw in lines:
        fields = raw.strip("﻿\r\n").split("\t")
        if len(fields) < 3 or fields[0] not in {"f", "s"}:
            continue
        for category in fields[2].split(","):
            group = _CATEGORIES.get(category.strip().casefold())
            if group:
                groups[(fields[0], fields[1])] = group
                break
    return groups


def parse_movies(
    lines: Iterable[str],
    bases: list[str],
    groups: dict[tuple[str, str], str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Filmes de um ``filmes-<letra>.txt``; dublado antes de legendado."""
    for raw in lines:
        fields = raw.strip("﻿\r\n").split("\t")
        name = addon_contract.clean_text(fields[0], 200)
        if len(fields) < 2 or not name:
            continue
        sources: list[dict[str, Any]] = []
        for version, label in _VERSIONS.items():
            for field in fields[1:]:
                if field.startswith(f"{version}="):
                    sources.extend(_sources(field[len(version) + 1 :], label, bases))
        item = _item(
            "movie", name, sources, grp=(groups or {}).get(("f", fields[0]), "")
        )
        if item is not None:
            yield item


def parse_series_list(lines: Iterable[str]) -> list[str]:
    """Os pedaços citados num ``series-<letra>.txt``, na ordem."""
    pieces: list[str] = []
    for raw in lines:
        fields = raw.strip("﻿\r\n").split("\t")
        if len(fields) >= 4 and fields[0] and _PIECE_RE.fullmatch(fields[2]):
            if fields[2] not in pieces and len(pieces) < _MAX_PIECES:
                pieces.append(fields[2])
    return pieces


def parse_episodes(
    lines: Iterable[str],
    bases: list[str],
    groups: dict[tuple[str, str], str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Episódios de um ``series-<letra>-<n>.txt``, um item por versão."""
    series = series_id = group = ""
    for raw in lines:
        line = raw.strip("﻿\r\n")
        if line.startswith("@"):
            title, _, year = line[1:].partition("\t")
            year = year.strip()
            plain = addon_contract.clean_text(title, 190)
            series = f"{plain} ({year})" if plain and year.isdigit() else plain
            series_id = _digest(_fold(series)) if series else ""
            group = (groups or {}).get(("s", title), "")
            continue
        fields = line.split("\t")
        if not series or len(fields) < 4:
            continue
        if not (fields[0].isdigit() and fields[1].isdigit()):
            continue
        season, number = int(fields[0]), int(fields[1])
        if season > 999 or number > 9999:
            continue
        label = _VERSIONS.get(fields[2].strip().casefold(), "")
        item = _item(
            "episode",
            f"{series} S{season:02d}E{number:02d}",
            _sources(fields[3], label, bases),
            grp=group,
        )
        if item is None:
            continue
        item.update(series=series, series_id=series_id, season=season, episode=number)
        yield item


def _file(letter: str) -> str:
    return quote(letter, safe="")


def items(read: Reader) -> Iterator[dict[str, Any]]:
    """Tudo o que o endereço publica: canais, rádios, filmes e séries.

    O mesmo código serve aos dois endereços do Saimo: o que não existe ali
    (``read`` devolve ``None``) é pulado.
    """
    channels = read(CHANNELS_FILE)
    if channels is not None:
        yield from parse_channels(channels)
        radios = read(RADIOS_FILE)
        if radios is not None:
            yield from parse_radios(radios)
    index = read(INDEX_FILE)
    if index is None:
        return
    bases, letters = parse_index(index)
    categories = read(CATEGORIES_FILE)
    groups = parse_categories(categories) if categories is not None else {}
    for letter in letters:
        movies = read(f"filmes-{_file(letter)}.txt")
        if movies is not None:
            yield from parse_movies(movies, bases, groups)
    for letter in letters:
        listing = read(f"series-{_file(letter)}.txt")
        if listing is None:
            continue
        for piece in parse_series_list(listing):
            episodes = read(f"series-{_file(letter)}-{piece}.txt")
            if episodes is not None:
                yield from parse_episodes(episodes, bases, groups)
