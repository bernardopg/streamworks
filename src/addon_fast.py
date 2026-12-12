"""Canais FAST direto da origem, como provedor embutido (ADD-20).

Os canais FAST chegavam por listas de terceiros, que somem (um repositório
com listas do Pluto saiu do ar por DMCA em 2026-12-02) ou passam por proxy
de quem publica. A origem tem API pública: canais, categorias, logos,
endereço do fluxo e programação numa chamada só, sem login.

Aqui a resposta do **Pluto TV** vira os itens de ``addon_lists`` e um guia
XMLTV montado na hora, para o índice de guia das listas. A região é a do IP
de saída do servidor. O endereço do fluxo vem com os campos de sessão em
branco; cada carga gera um identificador de aparelho e de sessão próprios.

Só biblioteca padrão; a rede fica com quem chama.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from collections.abc import Iterable, Iterator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit
from xml.sax.saxutils import escape, quoteattr

import addon_contract

PLUTO = "pluto"
PROVIDERS = {PLUTO: "Pluto TV"}
#: Endereço guardado na lista: não é URL de rede, só diz qual é o provedor.
BASE = "internal://fast/"
PLUTO_API = "https://api.pluto.tv/v2/channels"
#: Horas de programação pedidas a cada carga (agora e as próximas).
GUIDE_HOURS = 12
API_MAX_BYTES = 64 * 1024 * 1024
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
_STAMP = "%Y-%m-%dT%H:00:00.000Z"
#: Campos de sessão que a origem deixa em branco no endereço do fluxo.
_SESSION = {
    "appName": "web",
    "appVersion": "9.0.0",
    "deviceType": "web",
    "deviceMake": "chrome",
    "deviceModel": "web",
    "deviceVersion": "124.0.0",
    "deviceDNT": "0",
    "serverSideAds": "false",
}


def provider(url: str) -> str:
    """O provedor de um endereço ``internal://fast/<nome>``, ou vazio."""
    name = url[len(BASE) :] if url.startswith(BASE) else ""
    return name if name in PROVIDERS else ""


def pluto_api_url(now: float, hours: int = GUIDE_HOURS) -> str:
    """A chamada da origem: canais com a programação de ``hours`` horas."""
    start = time.strftime(_STAMP, time.gmtime(now))
    stop = time.strftime(_STAMP, time.gmtime(now + hours * 3600))
    return f"{PLUTO_API}?{urlencode({'start': start, 'stop': stop})}"


def guide_id(row: dict[str, Any]) -> str:
    """Id de guia do canal (``<slug>.plutotv``), ou vazio se o slug é estranho."""
    slug = str(row.get("slug") or "").strip().lower()
    return f"{slug}.plutotv" if _SLUG_RE.fullmatch(slug) else ""


def _stream_url(row: dict[str, Any], device: str, session: str) -> str:
    stitched = row.get("stitched")
    urls = stitched.get("urls") if isinstance(stitched, dict) else None
    for entry in urls if isinstance(urls, list) else []:
        raw = entry.get("url") if isinstance(entry, dict) else None
        if not isinstance(raw, str) or not raw.startswith("https://"):
            continue
        parts = urlsplit(raw)
        if not parts.path.endswith(".m3u8"):
            continue
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query.update(_SESSION, deviceId=device, sid=session)
        return f"{parts.scheme}://{parts.netloc}{parts.path}?{urlencode(query)}"
    return ""


def _logo(row: dict[str, Any]) -> str:
    for field in ("colorLogoPNG", "logo"):
        image = row.get(field)
        path = image.get("path") if isinstance(image, dict) else None
        if isinstance(path, str) and path.startswith("https://") and len(path) < 1000:
            return path
    return ""


def parse_pluto(
    rows: Iterable[Any], *, device: str | None = None, session: str | None = None
) -> Iterator[dict[str, Any]]:
    """Canais do Pluto TV como itens de lista, na ordem do número do canal."""
    device = device or str(uuid.uuid4())
    session = session or str(uuid.uuid4())
    for row in rows:
        if not isinstance(row, dict) or row.get("isStitched") is False:
            continue
        name = addon_contract.clean_text(row.get("name"), 200)
        url = _stream_url(row, device, session)
        if not name or not url:
            continue
        yield {
            # O id não leva a sessão: o canal continua o mesmo a cada carga.
            "id": hashlib.sha256(
                f"pluto:{row.get('_id') or row.get('slug') or name}".encode()
            ).hexdigest()[:16],
            "kind": "tv",
            "name": name,
            "grp": addon_contract.clean_text(row.get("category"), 80),
            "logo": _logo(row),
            "url": url,
            "headers": {},
            "series_id": "",
            "series": "",
            "season": None,
            "episode": None,
            "tvg_id": guide_id(row),
            "stream_ref": "",
            "archive_days": 0,
        }


def _xmltv_time(value: object) -> str:
    """``2026-12-12T16:22:15.000Z`` no formato do XMLTV; vazio se não for data."""
    match = re.fullmatch(
        r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?Z", str(value or "")
    )
    return "".join(match.groups()) + " +0000" if match else ""


def pluto_xmltv(rows: Iterable[Any]) -> bytes:
    """A programação da resposta do Pluto como XMLTV, para o índice de guia."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<tv>"]
    programmes: list[str] = []
    for row in rows:
        channel = guide_id(row) if isinstance(row, dict) else ""
        if not channel:
            continue
        lines.append(f"<channel id={quoteattr(channel)}/>")
        timelines = row.get("timelines")
        for entry in timelines if isinstance(timelines, list) else []:
            if not isinstance(entry, dict):
                continue
            start, stop = (
                _xmltv_time(entry.get("start")),
                _xmltv_time(entry.get("stop")),
            )
            title = addon_contract.clean_text(entry.get("title"), 200)
            if not start or not stop or not title:
                continue
            episode = entry.get("episode")
            description = addon_contract.clean_text(
                episode.get("description") if isinstance(episode, dict) else "", 600
            )
            programmes.append(
                f"<programme start={quoteattr(start)} stop={quoteattr(stop)} "
                f"channel={quoteattr(channel)}><title>{escape(title)}</title>"
                + (f"<desc>{escape(description)}</desc>" if description else "")
                + "</programme>"
            )
    return "\n".join([*lines, *programmes, "</tv>"]).encode("utf-8")
