"""Cliente HTTP do Control Room, sem nenhum módulo ``xbmc*``.

Regras que valem para todo pedido:

- o token de aparelho só vai no cabeçalho ``Authorization``, nunca na URL;
- redirecionamento é recusado: seguir levaria o token para outro host;
- o proxy do ambiente é ignorado, para o token não passar por terceiros;
- prazo total e teto de bytes, inclusive depois de descomprimir;
- a falha sai como :class:`ApiError` com uma categoria curta. Endereço e token
  não entram na mensagem, porque o Kodi grava no log a exceção que escapa.
"""

import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlencode, urlsplit

USER_AGENT = "StreamWorks-Kodi/1"
MAX_BYTES = 8 * 1024 * 1024
SOCKET_SECONDS = 10.0
TOTAL_SECONDS = 25.0
_CHUNK = 64 * 1024
_TOKEN_RE = re.compile(r"[\x21-\x7e]{1,512}")
_PATH_RE = re.compile(r"(/[A-Za-z0-9._~%-]+)*")


class ApiError(Exception):
    """Falha de um pedido; ``kind`` escolhe a mensagem mostrada ao usuário."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def normalize_server(raw):
    """Endereço base sem barra final; :class:`ApiError` se não servir.

    Sem esquema vale ``https``. O ``/app`` que a pessoa copia do navegador sai:
    a API fica na raiz do Control Room.
    """
    text = (raw or "").strip()
    if not text:
        raise ApiError("not_configured")
    if "://" not in text:
        text = "https://" + text
    text = text.split("#", 1)[0]
    try:
        parts = urlsplit(text)
        port = parts.port
        host = (parts.hostname or "").encode("idna").decode("ascii")
    except ValueError:
        raise ApiError("bad_address") from None
    path = re.sub(r"/app$", "", parts.path.rstrip("/"))
    if (
        parts.scheme not in ("http", "https")
        or not re.fullmatch(r"[A-Za-z0-9._:-]+", host)
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or not _PATH_RE.fullmatch(path)
    ):
        raise ApiError("bad_address")
    if ":" in host:
        host = "[" + host + "]"
    return "%s://%s%s%s" % (parts.scheme, host, ":%d" % port if port else "", path)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


class Cache:
    """Respostas com ETag em disco, só para revalidar.

    Guarda o que as listas mostram. As URLs e os cabeçalhos das fontes trazem
    credencial e nunca chegam aqui: ``Client.get`` grava o resultado de
    ``shape``, e a reprodução pede as fontes sem cache.
    """

    MAX_FILES = 64
    MAX_ENTRY = 512 * 1024

    def __init__(self, folder):
        self.folder = folder

    def _path(self, key):
        return os.path.join(self.folder, key + ".json")

    def load(self, key):
        """``(etag, valor)``, ou ``None`` se não há entrada legível."""
        try:
            with open(self._path(key), encoding="utf-8") as handle:
                entry = json.load(handle)
            etag, value = entry["etag"], entry["value"]
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return None
        return (etag, value) if isinstance(etag, str) else None

    def save(self, key, etag, value):
        """Grava de forma atômica; disco cheio ou só leitura não atrapalha."""
        body = json.dumps({"etag": etag, "value": value}, ensure_ascii=False)
        if len(body.encode("utf-8")) > self.MAX_ENTRY:
            return
        temporary = None
        try:
            os.makedirs(self.folder, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(body)
            os.replace(temporary, self._path(key))
            self._prune()
        except OSError:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    def _prune(self):
        paths = [os.path.join(self.folder, name) for name in os.listdir(self.folder)]
        for path in sorted(paths, key=os.path.getmtime, reverse=True)[self.MAX_FILES :]:
            os.unlink(path)


def _status_kind(status):
    if 300 <= status < 400:
        return "redirect"
    return {
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        429: "rate_limited",
    }.get(status, "server")


def _network_kind(error):
    reason = getattr(error, "reason", error)
    if isinstance(reason, ssl.SSLError) and not isinstance(reason, TimeoutError):
        return "tls"
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return "timeout"
    return "offline"


class Client:
    """Leituras da API com o token do aparelho."""

    def __init__(
        self,
        server,
        token="",
        cache=None,
        cancelled=lambda: False,
        socket_seconds=SOCKET_SECONDS,
        total_seconds=TOTAL_SECONDS,
        max_bytes=MAX_BYTES,
    ):
        self.server = normalize_server(server)
        self._token = (token or "").strip()
        # ``http.client`` põe o valor recusado no texto da exceção: um token
        # colado com quebra de linha iria parar no log do Kodi.
        if self._token and not _TOKEN_RE.fullmatch(self._token):
            raise ApiError("bad_token")
        self.cache = cache
        self._cancelled = cancelled
        self._socket_seconds = socket_seconds
        self._total_seconds = total_seconds
        self._max_bytes = max_bytes
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )

    def get(self, path, params=None, shape=None):
        """JSON de ``path``; com ``shape``, o resultado dela sobre o JSON.

        Só resposta com ``shape`` e ETag entra no cache, e ela é revalidada a
        cada pedido: catálogo velho não serve, porque as fontes já mudaram.
        """
        query = "?" + urlencode(params) if params else ""
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "User-Agent": USER_AGENT,
        }
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        key = cached = None
        if shape and self.cache:
            key = self._cache_key(path + query, shape.__name__)
            cached = self.cache.load(key)
            if cached:
                headers["If-None-Match"] = cached[0]
        request = urllib.request.Request(self.server + path + query, headers=headers)
        limit = time.monotonic() + self._total_seconds
        try:
            with self._opener.open(request, timeout=self._socket_seconds) as response:
                etag = response.headers.get("ETag", "")
                body = self._read(response, limit)
        except urllib.error.HTTPError as error:
            status = error.code
            error.close()
            if status == 304 and cached:
                return cached[1]
            raise ApiError(_status_kind(status)) from None
        except (OSError, http.client.HTTPException) as error:
            raise ApiError(_network_kind(error)) from None
        try:
            payload = json.loads(body)
        except (ValueError, RecursionError):
            raise ApiError("invalid") from None
        if not isinstance(payload, dict):
            raise ApiError("invalid")
        if not shape:
            return payload
        value = shape(payload)
        if key and etag:
            self.cache.save(key, etag, value)
        return value

    def _cache_key(self, target, shape):
        """O token entra como resumo: outro aparelho não herda a lista."""
        identity = "\n".join((self.server, self._token, target, shape))
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def _read(self, response, limit):
        gzipped = response.headers.get("Content-Encoding", "").lower() == "gzip"
        inflate = zlib.decompressobj(16 + zlib.MAX_WBITS) if gzipped else None
        body = bytearray()
        while True:
            if self._cancelled():
                raise ApiError("cancelled")
            if time.monotonic() > limit:
                raise ApiError("timeout")
            chunk = response.read1(_CHUNK)
            if not chunk:
                break
            if inflate:
                try:
                    chunk = inflate.decompress(chunk, self._max_bytes + 1 - len(body))
                except zlib.error:
                    raise ApiError("invalid") from None
            body += chunk
            if len(body) > self._max_bytes:
                raise ApiError("too_large")
        return bytes(body)
