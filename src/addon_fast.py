"""Canais FAST direto da origem, como provedor embutido (ADD-20).

Os canais FAST chegavam por listas de terceiros, que somem (um repositório
com listas do Pluto saiu do ar por DMCA em 2026-12-02) ou passam por proxy
de quem publica. A origem tem API pública: canais, categorias, logos,
endereço do fluxo e programação numa chamada só, sem login.

Aqui a resposta do **Pluto TV** vira os itens de ``addon_lists`` e um guia
XMLTV montado na hora, para o índice de guia das listas. A região é a do IP
de saída do servidor. O endereço do fluxo vem com os campos de sessão em
branco; cada carga gera um identificador de aparelho e de sessão próprios.

A busca, a validação e a conversão ficam em ``fast_pluto``, o mesmo cliente do
pipeline; aqui só se monta a saída do Hub.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable, Iterator
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import addon_contract
import fast_pluto

PLUTO = "pluto"
PROVIDERS = {PLUTO: "Pluto TV"}
#: Endereço guardado na lista: não é URL de rede, só diz qual é o provedor.
BASE = "internal://fast/"


def provider(url: str) -> str:
    """O provedor de um endereço ``internal://fast/<nome>``, ou vazio."""
    name = url[len(BASE) :] if url.startswith(BASE) else ""
    return name if name in PROVIDERS else ""


def tap_url(url: str) -> str:
    """O fluxo de um canal com sessão nova, para cada vez que ele é aberto.

    A sessão da carga vence antes da releitura de 12 horas; o player pede o
    stream de novo ao tocar e ao reconectar.
    """
    return fast_pluto.with_session(url)


def _logo(logos: Iterable[str]) -> str:
    return next(
        (url for url in logos if url.startswith("https://") and len(url) < 1000), ""
    )


def parse_pluto(
    rows: Iterable[Any], *, device: str | None = None, session: str | None = None
) -> Iterator[dict[str, Any]]:
    """Canais do Pluto TV como itens de lista, na ordem do número do canal."""
    device = device or str(uuid.uuid4())
    session = session or str(uuid.uuid4())
    for row in rows:
        channel = fast_pluto.channel(row)
        if channel is None or row.get("isStitched") is False:
            continue
        name = addon_contract.clean_text(channel.name, 200)
        if not name or not channel.stream.startswith("https://"):
            continue
        yield {
            # O id não leva a sessão: o canal continua o mesmo a cada carga.
            "id": hashlib.sha256(f"pluto:{channel.ref}".encode()).hexdigest()[:16],
            "kind": "tv",
            "name": name,
            "grp": addon_contract.clean_text(channel.category, 80),
            "logo": _logo(channel.logos),
            "url": fast_pluto.with_session(channel.stream, device, session),
            "headers": {},
            "series_id": "",
            "series": "",
            "season": None,
            "episode": None,
            "tvg_id": fast_pluto.guide_id(channel.slug),
            "stream_ref": "",
            "archive_days": 0,
        }


def pluto_xmltv(rows: Iterable[Any]) -> bytes:
    """A programação da resposta do Pluto como XMLTV, para o índice de guia."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<tv>"]
    programmes: list[str] = []
    for row in rows:
        channel = fast_pluto.guide_id(row.get("slug")) if isinstance(row, dict) else ""
        if not channel:
            continue
        lines.append(f"<channel id={quoteattr(channel)}/>")
        for item in fast_pluto.programmes(row):
            programmes.append(
                f"<programme start={quoteattr(item.start)} "
                f"stop={quoteattr(item.stop)} "
                f"channel={quoteattr(channel)}><title>{escape(item.title)}</title>"
                + (
                    f"<desc>{escape(item.description)}</desc>"
                    if item.description
                    else ""
                )
                + "</programme>"
            )
    return "\n".join([*lines, *programmes, "</tv>"]).encode("utf-8")
