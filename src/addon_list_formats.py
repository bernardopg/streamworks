"""Outros formatos de playlist para as listas do usuário (ADD-19).

"Sua lista ou conta" lia M3U em texto e o formato do Saimo. Aqui entram as
outras formas comuns de publicar a mesma coisa, reconhecidas pelo começo do
arquivo (nunca pela extensão nem pelo ``Content-Type``, que mentem):

- **gzip** (``.m3u.gz``): aberto em streaming para um arquivo temporário, com
  teto para o conteúdo aberto (bomba de compressão é recusada);
- **XSPF**: ``<track>`` com ``<location>``, ``<title>``, ``<image>`` e
  ``<album>``; documento com ``DOCTYPE`` ou entidade é recusado;
- **PLS**: ``FileN=``/``TitleN=``;
- **JSON**: lista de objetos com nome e URL (formato de ``streams.json`` do
  iptv-org e parecidos), lida objeto a objeto.

Cada leitor devolve entradas simples (``name``, ``url``, ``group``, ``logo``,
``tvg_id``, ``headers``); quem decide canal, filme ou episódio é
``addon_lists``. Só biblioteca padrão.
"""

from __future__ import annotations

import codecs
import json
import re
import zlib
from collections.abc import Iterable, Iterator
from typing import Any, BinaryIO
from xml.etree import ElementTree

from addon_contract import AddonContractError

GZIP = "gzip"
XSPF = "xspf"
PLS = "pls"
JSON = "json"
#: Como cada formato aparece na mensagem de erro.
LABELS = {XSPF: "XSPF", PLS: "PLS", JSON: "JSON"}
_CHUNK = 64 * 1024
_MAX_PLS_ENTRIES = 100_000
_MAX_JSON_OBJECT = 256 * 1024
_FORBIDDEN_XML = (b"<!DOCTYPE", b"<!ENTITY")
_PLS_RE = re.compile(r"^(file|title)(\d{1,6})\s*=\s*(.*)$", re.IGNORECASE)
_NAME_KEYS = ("name", "title", "channel", "tvg_name")
_URL_KEYS = ("url", "stream", "stream_url", "link")
_LOGO_KEYS = ("logo", "icon", "tvg_logo", "image")
_GROUP_KEYS = ("group", "category", "group_title", "genre")
_ID_KEYS = ("tvg_id", "epg_id")
_HEADER_KEYS = {
    "referrer": "Referer",
    "referer": "Referer",
    "http_referrer": "Referer",
    "user_agent": "User-Agent",
    "http_user_agent": "User-Agent",
}


def sniff(head: bytes) -> str:
    """O formato pelo começo do arquivo; vazio para M3U e o que não se conhece."""
    if head[:2] == b"\x1f\x8b":
        return GZIP
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n")[:400].lower()
    if text.startswith(b"[playlist]"):
        return PLS
    if text.startswith((b"<?xml", b"<playlist")) and b"<playlist" in text:
        return XSPF
    if text.startswith(b"[") and text[1:].lstrip().startswith((b"{", b"]")):
        return JSON
    return ""


def gunzip(source: BinaryIO, target: BinaryIO, limit: int) -> None:
    """Abre ``source`` em ``target``; conteúdo aberto acima de ``limit`` é recusado."""
    inflater = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
    written = 0
    try:
        while chunk := source.read(_CHUNK):
            data = inflater.decompress(chunk, _CHUNK)
            while data:
                written += len(data)
                if written > limit:
                    raise AddonContractError(
                        "a lista compactada passa do limite de tamanho ao abrir"
                    )
                target.write(data)
                data = inflater.decompress(inflater.unconsumed_tail, _CHUNK)
            if inflater.eof:
                break
    except zlib.error as exc:
        raise AddonContractError("a lista compactada está corrompida") from exc
    if not inflater.eof:
        raise AddonContractError("a lista compactada está incompleta")


def _entry(
    name: object,
    url: object,
    *,
    group: object = "",
    logo: object = "",
    tvg_id: object = "",
    headers: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(name, str) or not isinstance(url, str):
        return None
    name, url = name.strip(), url.strip()
    if not name or not url.startswith(("http://", "https://")):
        return None
    return {
        "name": name,
        "url": url,
        "group": group if isinstance(group, str) else "",
        "logo": logo if isinstance(logo, str) else "",
        "tvg_id": tvg_id if isinstance(tvg_id, str) else "",
        "headers": headers or {},
    }


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_xspf(raw: BinaryIO) -> Iterator[dict[str, Any]]:
    """Faixas de um XSPF, uma por vez.

    O XSPF não precisa de ``DOCTYPE``; documento que traz um (ou uma
    entidade) é recusado antes de chegar ao leitor XML: é assim que vêm a
    expansão exponencial e a leitura de arquivo local.
    """
    # ``Any``: o typeshed tipa ``read_events`` por evento, e aqui só há "end".
    parser: Any = ElementTree.XMLPullParser(events=("end",))
    tail = b""
    try:
        while chunk := raw.read(_CHUNK):
            window = (tail + chunk).upper()
            if any(mark in window for mark in _FORBIDDEN_XML):
                raise AddonContractError("lista XSPF com DOCTYPE ou entidade: recusada")
            tail = chunk[-16:]
            parser.feed(chunk)
            for _event, element in parser.read_events():
                if not isinstance(element, ElementTree.Element):
                    continue
                if _local(element.tag) != "track":
                    continue
                fields = {_local(child.tag): child.text or "" for child in element}
                entry = _entry(
                    fields.get("title") or fields.get("creator"),
                    fields.get("location"),
                    group=fields.get("album", ""),
                    logo=fields.get("image", ""),
                )
                element.clear()
                if entry is not None:
                    yield entry
        parser.close()
    except ElementTree.ParseError as exc:
        raise AddonContractError("lista XSPF com XML inválido") from exc


def parse_pls(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Entradas de um PLS; ``TitleN`` pode vir antes ou depois de ``FileN``."""
    files: dict[int, str] = {}
    titles: dict[int, str] = {}
    for raw in lines:
        match = _PLS_RE.match(raw.strip("﻿ \t\r\n"))
        if match is None:
            continue
        number = int(match.group(2))
        bucket = files if match.group(1).lower() == "file" else titles
        if number in bucket or len(bucket) < _MAX_PLS_ENTRIES:
            bucket[number] = match.group(3).strip()
    for number in sorted(files):
        entry = _entry(titles.get(number) or f"Entrada {number}", files[number])
        if entry is not None:
            yield entry


def _first(row: dict[str, Any], keys: tuple[str, ...]) -> object:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _json_entry(row: object) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    folded = {str(key).lower().replace("-", "_"): value for key, value in row.items()}
    headers = {
        header: value
        for key, header in _HEADER_KEYS.items()
        if isinstance(value := folded.get(key), str) and value.strip()
    }
    return _entry(
        _first(folded, _NAME_KEYS),
        _first(folded, _URL_KEYS),
        group=_first(folded, _GROUP_KEYS),
        logo=_first(folded, _LOGO_KEYS),
        tvg_id=_first(folded, _ID_KEYS),
        headers=headers,
    )


def parse_json(raw: BinaryIO) -> Iterator[dict[str, Any]]:
    """Entradas de uma lista JSON (``[{…}, {…}]``) com nome e URL."""
    for row in iter_json_rows(raw):
        entry = _json_entry(row)
        if entry is not None:
            yield entry


def iter_json_rows(raw: BinaryIO) -> Iterator[Any]:
    """Elementos de uma lista JSON, decodificados um a um.

    O arquivo inteiro não passa pela memória: o buffer guarda só o elemento
    em leitura, com teto de tamanho por elemento. Serve também às respostas
    grandes da API Xtream (``get_vod_streams`` passa de 10 MB).
    """
    decoder = json.JSONDecoder()
    # Decodificador incremental: um caractere UTF-8 partido entre dois blocos
    # espera o resto em vez de virar "�".
    text = codecs.getincrementaldecoder("utf-8")("replace")
    buffer = ""
    started = finished = False
    while True:
        chunk = raw.read(_CHUNK)
        buffer += text.decode(chunk, final=not chunk)
        while not finished:
            buffer = buffer.lstrip("﻿ \t\r\n,")
            if not buffer:
                break
            if not started:
                if buffer[0] != "[":
                    raise AddonContractError(
                        "lista JSON precisa ser uma lista de objetos"
                    )
                started, buffer = True, buffer[1:]
                continue
            if buffer[0] == "]":
                finished = True
                break
            try:
                row, end = decoder.raw_decode(buffer)
            except json.JSONDecodeError as exc:
                if chunk and len(buffer) <= _MAX_JSON_OBJECT:
                    break  # objeto ainda incompleto: lê mais
                raise AddonContractError("lista JSON inválida") from exc
            buffer = buffer[end:]
            yield row
        if finished or not chunk:
            break
    if started and not finished:
        raise AddonContractError("lista JSON incompleta")
