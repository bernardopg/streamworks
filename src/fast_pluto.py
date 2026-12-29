"""Cliente único do Pluto TV: busca, validação e conversão (ADD-20).

Dois lugares falam com a origem, cada um com a sua saída:

- ``addon_fast`` (provedor embutido do Hub) monta itens de lista e XMLTV;
- ``iptv_pipeline.fetch_fast_pluto`` (``streamworks discover-fast``) grava M3U.

A origem tem dois endereços, e cada saída continua no seu:

- **catálogo** (``api.pluto.tv/v2/channels``): uma chamada, sem token, com a
  programação junto. O servidor do Hub usa este;
- **sessão** (``boot.pluto.tv`` e o servidor de canais que ele indica): token
  por sessão e parâmetros de fluxo da região. O M3U do pipeline sai daqui;
  trocar o endereço mudaria host, logo e URL de canais já conhecidos.

As duas respostas viram o mesmo :class:`Channel`. O transporte é de quem chama:
o Hub passa a busca segura de ``addon_fetch``; o pipeline passa ``http_text``,
que segue o proxy configurado para escolher a região. A conferência do aviso usa
sempre ``addon_fetch``, sem proxy: a playlist é que escolhe o próximo endereço.
Se só o proxy tem saída, ninguém responde e a lista segue como antes.

Desde 2026 o servidor de fluxo responde a quem não é um aplicativo do Pluto com
um clipe de aviso ("That's a wrap!") no lugar do canal, com HTTP 200 e playlist
válida, até para canal que não existe. :func:`only_notice` reconhece isso, para
ninguém receber uma lista em que nenhum canal toca.
"""

from __future__ import annotations

import io
import itertools
import json
import re
import tempfile
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPException
from typing import Any, BinaryIO
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

import addon_contract
import addon_fetch
import addon_list_formats
import notice_slates

CATALOG_URL = "https://api.pluto.tv/v2/channels"
BOOT_URL = "https://boot.pluto.tv/v4/start"
#: Horas de programação pedidas a cada carga (agora e as próximas).
GUIDE_HOURS = 12
MAX_BYTES = 64 * 1024 * 1024
#: Conferência do aviso: canais por carga, prazo do total e teto da playlist.
NOTICE_SAMPLE = 3
NOTICE_SECONDS = 20.0
PLAYLIST_BYTES = 1024 * 1024
NOTICE = "o Pluto TV mostra um aviso no lugar dos canais fora dos aplicativos dele"
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
_COUNTRY_RE = re.compile(r"^[A-Za-z]{2}$")
_STAMP = "%Y-%m-%dT%H:00:00.000Z"
_LOGO_TYPES = ("colorLogoPNG", "logo")
#: Campos de sessão que o catálogo deixa em branco no endereço do fluxo.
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


class PlutoError(RuntimeError):
    """Resposta da origem que não serve; a mensagem nunca leva URL nem token."""


@dataclass(frozen=True)
class Channel:
    """Um canal da origem, sem os parâmetros de sessão do fluxo."""

    #: Identificador estável na origem.
    ref: str
    slug: str
    name: str
    number: object
    category: str
    #: Logos na ordem de preferência da resposta; quem usa filtra o esquema.
    logos: tuple[str, ...]
    #: URL completa (catálogo) ou caminho no servidor de fluxo (sessão).
    stream: str


@dataclass(frozen=True)
class Programme:
    start: str
    stop: str
    title: str
    description: str


@dataclass(frozen=True)
class Session:
    """O que o boot devolve para montar os endereços do fluxo."""

    stitcher: str
    channels: str
    token: str
    params: str
    country: str

    def stream_url(self, path: str) -> str:
        return f"{self.stitcher}{path}?{self.params}"


# -- conversão ---------------------------------------------------------------


def _text(value: object) -> str:
    """Texto numa linha só: quebra de linha criaria uma entrada falsa no M3U."""
    return " ".join(value.splitlines()) if isinstance(value, str) else ""


def _logos(row: Mapping[str, Any]) -> tuple[str, ...]:
    images = row.get("images")
    if isinstance(images, list):
        found = [
            image.get("url")
            for image in images
            if isinstance(image, dict) and image.get("type") in _LOGO_TYPES
        ]
    else:
        fields = [row.get(field) for field in _LOGO_TYPES]
        found = [image.get("path") for image in fields if isinstance(image, dict)]
    return tuple(_text(url) for url in found)


def _stream(row: Mapping[str, Any]) -> str:
    stitched = row.get("stitched")
    if not isinstance(stitched, dict):
        return ""
    path = stitched.get("path")
    if isinstance(path, str) and path:
        # Só caminho: "@outro.host/…" depois do servidor trocaria o destino.
        return path if path.startswith("/") and not re.search(r"\s", path) else ""
    urls = stitched.get("urls")
    for entry in urls if isinstance(urls, list) else []:
        raw = entry.get("url") if isinstance(entry, dict) else None
        if (
            isinstance(raw, str)
            and raw.startswith("https://")
            and urlsplit(raw).path.endswith(".m3u8")
        ):
            return raw
    return ""


def channel(row: object) -> Channel | None:
    """Um canal de qualquer dos dois endereços; ``None`` se não tem fluxo."""
    stream = _stream(row) if isinstance(row, dict) else ""
    if not isinstance(row, dict) or not stream:
        return None
    slug = _text(row.get("slug"))
    name = _text(row.get("name"))
    number = row.get("number", "")
    return Channel(
        ref=str(row.get("_id") or row.get("id") or slug or name),
        slug=slug,
        name=name,
        number=number if isinstance(number, int) else _text(number),
        category=_text(row.get("category")),
        logos=_logos(row),
        stream=stream,
    )


def guide_id(slug: object) -> str:
    """Id de guia do canal (``<slug>.plutotv``), ou vazio se o slug é estranho."""
    clean = str(slug or "").strip().lower()
    return f"{clean}.plutotv" if _SLUG_RE.fullmatch(clean) else ""


def _xmltv_time(value: object) -> str:
    """``2026-12-12T16:22:15.000Z`` no formato do XMLTV; vazio se não for data."""
    match = re.fullmatch(
        r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?Z", str(value or "")
    )
    return "".join(match.groups()) + " +0000" if match else ""


def programmes(row: Mapping[str, Any]) -> Iterator[Programme]:
    """A programação de um canal do catálogo, só com horário e título válidos."""
    timelines = row.get("timelines")
    for entry in timelines if isinstance(timelines, list) else []:
        if not isinstance(entry, dict):
            continue
        start, stop = _xmltv_time(entry.get("start")), _xmltv_time(entry.get("stop"))
        title = addon_contract.clean_text(entry.get("title"), 200)
        if not start or not stop or not title:
            continue
        episode = entry.get("episode")
        yield Programme(
            start,
            stop,
            title,
            addon_contract.clean_text(
                episode.get("description") if isinstance(episode, dict) else "", 600
            ),
        )


# -- aviso no lugar do canal -------------------------------------------------


def _shows_notice(read: Callable[[str], str], url: str) -> bool:
    """O canal toca o clipe de aviso? Playlist principal e a primeira variante."""
    text = read(url)
    if "#EXT-X-STREAM-INF" in text:
        lines = (line.strip() for line in text.splitlines())
        variant = next((line for line in lines if line and line[0] != "#"), "")
        text = read(urljoin(url, variant))
    if "#EXTINF" not in text:
        # Página de erro ou corpo vazio com HTTP 200 não é canal que toca.
        raise ValueError("resposta sem trecho de vídeo")
    return bool(notice_slates.slate_in_playlist(text))


def only_notice(
    download: Callable[..., None],
    urls: Iterable[str],
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Todos os canais da amostra que responderam mostram o aviso?

    ``download`` é o de ``addon_fetch``: a playlist escolhe o endereço da
    variante, e ele recusa rede privada também depois de redirecionar. Falha de
    rede não prova nada: sem resposta nenhuma, a lista segue o caminho de
    sempre. A conferência toda cabe em ``NOTICE_SECONDS``.
    """
    deadline = clock() + NOTICE_SECONDS

    def read(url: str) -> str:
        left = deadline - clock()
        if left <= 0:
            raise TimeoutError
        body = io.BytesIO()
        download(url, body, limit=PLAYLIST_BYTES, timeout=min(left, 10.0))
        return body.getvalue().decode("utf-8", "replace")

    seen = False
    for url in itertools.islice(urls, NOTICE_SAMPLE):
        try:
            if not _shows_notice(read, url):
                return False
        except (addon_fetch.AddonFetchError, HTTPException, OSError, ValueError):
            continue
        seen = True
    return seen


# -- catálogo, sem token -----------------------------------------------------


def catalog_url(now: float, hours: int = GUIDE_HOURS) -> str:
    """A chamada do catálogo: canais com a programação de ``hours`` horas."""
    start = time.strftime(_STAMP, time.gmtime(now))
    stop = time.strftime(_STAMP, time.gmtime(now + hours * 3600))
    return f"{CATALOG_URL}?{urlencode({'start': start, 'stop': stop})}"


@contextmanager
def catalog_rows(
    download: Callable[..., None], now: float, *, timeout: float
) -> Iterator[Iterator[Any]]:
    """As linhas do catálogo, já baixadas e lidas do disco uma a uma.

    O download termina antes de entregar as linhas: quem grava no banco abre a
    transação depois, sem segurá-la durante a rede.
    """
    with tempfile.TemporaryFile() as raw:
        target: BinaryIO = raw
        download(catalog_url(now), target, limit=MAX_BYTES, timeout=timeout)
        raw.seek(0)
        yield addon_list_formats.iter_json_rows(raw)


def with_session(
    url: str, device: str | None = None, session: str | None = None
) -> str:
    """O endereço do catálogo com aparelho e sessão; sem eles, sorteia novos."""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(
        _SESSION,
        deviceId=device or str(uuid.uuid4()),
        sid=session or str(uuid.uuid4()),
    )
    return f"{parts.scheme}://{parts.netloc}{parts.path}?{urlencode(query)}"


# -- sessão com token --------------------------------------------------------


def _json(text: str) -> Any:
    if len(text) > MAX_BYTES:
        raise PlutoError("a resposta do pluto passou do limite de tamanho")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        # Sem encadear: a exceção do json guarda o corpo, que tem o token.
        raise PlutoError("o pluto respondeu JSON inválido") from None


def _server(value: object) -> str:
    """Servidor indicado pelo boot: só ``https``, ou host liberado pelo dono."""
    base = value.rstrip("/") if isinstance(value, str) else ""
    try:
        parts = urlsplit(base)
        host = (parts.hostname or "").lower()
    except ValueError:
        return ""
    trusted = parts.scheme == "http" and host in addon_fetch.allowed_hosts()
    if not host or not (parts.scheme == "https" or trusted):
        return ""
    # Credencial, consulta ou espaço no servidor desviariam o token do pedido.
    clean = not (parts.query or parts.fragment or "@" in parts.netloc)
    return base if clean and not re.search(r"\s", base) else ""


def boot(get_text: Callable[..., str], *, timeout: int) -> Any:
    """Abre uma sessão; a região é a do IP de saída."""
    query = urlencode(
        {
            "appName": "web",
            "appVersion": "7",
            "deviceVersion": "120",
            "deviceModel": "web",
            "deviceMake": "chrome",
            "deviceType": "web",
            "clientID": str(uuid.uuid4()),
            "clientModelNumber": "1",
            "serverSideAds": "false",
        }
    )
    return _json(get_text(f"{BOOT_URL}?{query}", timeout=timeout, max_bytes=MAX_BYTES))


def session(payload: object) -> Session:
    """Confere a resposta do boot."""
    body = payload if isinstance(payload, dict) else {}
    servers = body.get("servers")
    servers = servers if isinstance(servers, dict) else {}
    stitcher, channels = (
        _server(servers.get("stitcher")),
        _server(servers.get("channels")),
    )
    token = body.get("sessionToken")
    if not (stitcher and channels and isinstance(token, str) and token):
        raise PlutoError("pluto boot incompleto (sem stitcher/channels/token)")
    if not token.isprintable():
        raise PlutoError("pluto boot com token inválido")
    raw = body.get("stitcherParams")
    # Sem serverSideAds: duplicaria o parâmetro do stitcher (HTTP 400).
    pairs = [
        (key, value)
        for key, value in parse_qsl(
            raw if isinstance(raw, str) else "", keep_blank_values=True
        )
        if key != "serverSideAds"
    ]
    # O país vira nome de arquivo e grupo: só código de duas letras.
    country = dict(pairs).get("country", "")
    return Session(
        stitcher=stitcher,
        channels=channels,
        token=token,
        params=urlencode(pairs),
        country=country if _COUNTRY_RE.fullmatch(country) else "??",
    )


def session_channels(
    get_text: Callable[..., str], opened: Session, *, timeout: int
) -> list[Channel]:
    """Os canais da região da sessão. Região sem canal é erro, não lista vazia."""
    payload = _json(
        get_text(
            f"{opened.channels}/v2/guide/channels?offset=0&limit=1000&sort=number:asc",
            timeout=timeout,
            extra_headers={"Authorization": f"Bearer {opened.token}"},
            max_bytes=MAX_BYTES,
        )
    )
    # O endereço às vezes responde {"data": [...]}, às vezes uma lista direta.
    rows = payload.get("data") if isinstance(payload, dict) else payload
    found = [channel(row) for row in rows] if isinstance(rows, list) else []
    # Aqui o fluxo é um caminho no servidor da sessão; endereço completo colado
    # depois dele daria uma URL com dois servidores.
    channels = [item for item in found if item and item.stream.startswith("/")]
    if not channels:
        raise PlutoError(f"o pluto não entregou canais para a região {opened.country}")
    return channels
