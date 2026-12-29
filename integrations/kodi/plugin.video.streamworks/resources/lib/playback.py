"""Prepara a fonte para o player do Kodi e escolhe a próxima que responde."""

import http.client
import ipaddress
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

HLS, DASH, OTHER = "hls", "dash", "other"
#: Fontes tentadas por pedido, prazo de cada sonda e do conjunto.
MAX_SOURCES = 8
PROBE_SECONDS = 6.0
TOTAL_SECONDS = 40.0
MAX_REDIRECTS = 5
_MIME = {HLS: "application/vnd.apple.mpegurl", DASH: "application/dash+xml"}
#: Mesma lista de ``src/iptv_playback_headers.py``.
_HEADERS = {
    "user-agent": "User-Agent",
    "referer": "Referer",
    "referrer": "Referer",
    "origin": "Origin",
    "cookie": "Cookie",
}
#: Fora daqui o Kodi abriria arquivo local, compartilhamento ou outro addon.
_SCHEMES = ("http", "https", "rtmp", "rtmps", "rtsp")


class Stream:
    """O que vai para o ``ListItem``: caminho, título, tipo e propriedades."""

    def __init__(self, path, title="", mime="", properties=None):
        self.path = path
        self.title = title
        self.mime = mime
        self.properties = properties or {}

    def __repr__(self):
        return "<Stream %s>" % (self.mime or "?")


def safe_url(url):
    """URL sem controle, espaço nem ``|``; vazio quando o esquema não serve.

    No Kodi, o que vem depois de ``|`` são opções do cURL (inclusive desligar
    a conferência do certificado): a fonte não pode escolhê-las.
    """
    if not isinstance(url, str) or re.search(r"[\x00-\x20\x7f]", url.strip()):
        return ""
    clean = url.strip().replace("|", "%7C")
    try:
        parts = urlsplit(clean)
        host = parts.hostname
        parts.port  # noqa: B018 - levanta ValueError se a porta for inválida
    except ValueError:
        return ""
    return clean if parts.scheme.lower() in _SCHEMES and host else ""


def safe_headers(headers):
    result = {}
    for name, value in headers.items():
        known = _HEADERS.get(name.strip().lower())
        if (
            known
            and 0 < len(value) <= 2048
            and not re.search(r"[\x00-\x1f\x7f]", value)
        ):
            result[known] = value
    return result


def encode_headers(headers):
    """Cabeçalhos no formato do Kodi: ``Nome=valor`` codificado, com ``&``."""
    return "&".join(
        "%s=%s" % (name, quote(value, safe="")) for name, value in headers.items()
    )


def media_kind(source, content_type=""):
    declared = (content_type or "").lower()
    if "mpegurl" in declared or source.media.upper() == "HLS":
        return HLS
    if "dash+xml" in declared or source.media.upper() == "DASH":
        return DASH
    path = urlsplit(source.url).path.lower()
    if path.endswith((".m3u8", ".m3u")):
        return HLS
    return DASH if path.endswith(".mpd") else OTHER


def prepare(source, adaptive, content_type=""):
    """:class:`Stream` da fonte já conferida por :func:`safe_url`."""
    kind = media_kind(source, content_type)
    encoded = encode_headers(safe_headers(source.headers))
    if kind != OTHER and adaptive:
        # O inputstream.adaptive não lê as opções do caminho: manifesto e
        # segmentos recebem os cabeçalhos por propriedade.
        properties = {"inputstream": "inputstream.adaptive"}
        if encoded:
            properties["inputstream.adaptive.manifest_headers"] = encoded
            properties["inputstream.adaptive.stream_headers"] = encoded
        return Stream(source.url, source.title, _MIME[kind], properties)
    web = source.url.lower().startswith(("http://", "https://"))
    path = source.url + "|" + encoded if encoded and web else source.url
    return Stream(path, source.title, _MIME.get(kind, ""))


def _addresses(host):
    return [
        info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    ]


def is_local(host, resolve=_addresses):
    """O host aponta para rede privada, loopback, link-local ou reservada?"""
    for raw in resolve(host):
        address = ipaddress.ip_address(raw.split("%", 1)[0])
        address = getattr(address, "ipv4_mapped", None) or address
        if not address.is_global or address.is_multicast:
            return True
    return False


class Guard:
    """Barra fonte na rede local, salvo no próprio servidor ou com permissão.

    A playlist é pública: sem isto, uma entrada maliciosa faria o Kodi bater
    no roteador ou em outro serviço da casa.
    """

    def __init__(self, server, allow_local=False, resolve=_addresses):
        self._server = (urlsplit(server).hostname or "").lower()
        self._allow_local = allow_local
        self._resolve = resolve

    def allows(self, url):
        host = (urlsplit(url).hostname or "").lower()
        if self._allow_local or host == self._server:
            return True
        try:
            return not is_local(host, self._resolve)
        except (OSError, ValueError):  # sem DNS, a fonte está fora do ar
            return False


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def __init__(self, guard):
        self._guard = guard

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not safe_url(newurl) or not self._guard.allows(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def probe(source, guard, seconds=PROBE_SECONDS):
    """``(responde, tipo)``. Pede a fonte com os cabeçalhos dela e lê o começo.

    Só diz "não" diante de prova: HTTP de erro, rede ou corpo vazio. Falha de
    certificado fica para o player, que tem a própria lista de autoridades.
    """
    if not source.url.lower().startswith(("http://", "https://")):
        return True, ""
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _GuardedRedirect(guard)
    )
    try:
        request = urllib.request.Request(
            source.url, headers=safe_headers(source.headers)
        )
        with opener.open(request, timeout=seconds) as response:
            return bool(response.read1(512)), response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as error:
        error.close()
        return False, ""
    except (OSError, http.client.HTTPException, ValueError) as error:
        return isinstance(getattr(error, "reason", error), ssl.SSLError), ""


def playable(sources, guard, adaptive, cancelled=lambda: False, seconds=TOTAL_SECONDS):
    """Gera, na ordem do servidor, os :class:`Stream` que vale a pena abrir.

    Com uma fonte só não há o que escolher, e a sonda gastaria a única conexão
    que muitos provedores permitem: ela vai direto para o player.
    """
    limit = time.monotonic() + seconds
    usable = []
    for source in sources:
        source.url = safe_url(source.url)
        if source.url:
            usable.append(source)
    for source in usable[:MAX_SOURCES]:
        if cancelled() or time.monotonic() > limit:
            return
        if not guard.allows(source.url):
            continue
        answers, content_type = (True, "") if len(usable) == 1 else probe(source, guard)
        if answers:
            yield prepare(source, adaptive, content_type)
