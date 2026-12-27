"""Motor de torrent do servidor: ``infoHash`` vira HTTP com ``Range`` (ADD-08).

O motor é o TorrServer num contêiner próprio (profile ``torrent`` do compose,
desligado por padrão). Só o Control Room fala com ele: o aparelho recebe um
caminho ``/api/addons/torrent/<bilhete>`` do próprio servidor, e o servidor
repassa os bytes. O aparelho nunca vê o endereço do motor nem entra no enxame.

Decisões:

- **Sem disco.** O cache do motor fica em memória (``CacheSize``); nada do
  filme é gravado. O teto de memória é o do cache mais o ``mem_limit`` do
  contêiner.
- **Bilhete assinado no caminho.** O ``<video>`` e o ExoPlayer não mandam o
  cabeçalho de autenticação; o bilhete (HMAC, com validade) só sai de
  ``/api/addons/streams``, que já é autenticado, e é o que autoriza o stream.
- **Um torrent por aparelho.** Ao abrir outro título, o anterior do mesmo
  aparelho sai do motor se ninguém mais o lê. Torrent parado sai depois de
  ``IDLE_SECONDS``; o motor larga o enxame sozinho 30 s depois do último leitor.
- **Arquivo certo.** O ``fileIdx`` do protocolo é a posição do arquivo no
  torrent, a partir de 0. O motor numera a partir de 1 e **na ordem do nome**,
  não na do torrent, e a API dele não devolve a ordem original. Num torrent
  com ``www.YTS.AM.jpg`` antes do ``.mp4``, o ``fileIdx: 1`` do addon é o
  vídeo, e o id 2 do motor é a imagem. Por isso o nome do arquivo que o addon
  manda (``behaviorHints.filename``) decide primeiro; o índice só vale quando
  aponta para um vídeo; no resto, toca o maior arquivo de vídeo.

API do motor conferida no TorrServer MatriX.152: ``GET /echo``,
``POST /torrents`` (``add``, ``get``, ``drop``), ``POST /settings`` (``set``) e
``GET /stream/<nome>?link=<hash>&index=<n>&play``, que aceita ``Range``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

ENV_URL = "STREAMWORKS_TORRENT_URL"
ENV_CACHE_MB = "STREAMWORKS_TORRENT_CACHE_MB"
ENV_DOWN_KBPS = "STREAMWORKS_TORRENT_DOWN_KBPS"
ENV_UP_KBPS = "STREAMWORKS_TORRENT_UP_KBPS"
ENV_CONNECTIONS = "STREAMWORKS_TORRENT_CONNECTIONS"

ROUTE = "/api/addons/torrent/"
#: Aviso que acompanha todo stream P2P tocável.
P2P_NOTICE = "P2P pelo servidor: o IP do servidor entra no enxame"
TICKET_SECONDS = 6 * 3600
HEALTH_SECONDS = 30.0
#: Torrent sem leitor por este tempo sai do motor (e o cache dele da memória).
IDLE_SECONDS = 15 * 60
#: Quanto o primeiro pedido espera o motor achar os metadados do torrent.
METADATA_SECONDS = 45.0
REQUEST_SECONDS = 10.0
CHUNK = 64 * 1024
MAX_TRACKERS = 20
#: Tamanho do nome do arquivo no fim do caminho do stream.
_NAME_LIMIT = 120
_MAX_REMEMBERED = 2000
_VIDEO_SUFFIXES = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".mpg")
#: Cabeçalhos do motor que o aparelho precisa para tocar e buscar (seek).
_RELAYED_HEADERS = (
    "Content-Type",
    "Content-Length",
    "Content-Range",
    "Accept-Ranges",
    "Last-Modified",
    "ETag",
)

Opener = Callable[..., Any]


class _Sink(Protocol):
    def write(self, data: bytes, /) -> Any: ...


def _file_name(path: str) -> str:
    """Nome do arquivo sem a pasta, no tamanho que cabe no caminho do stream."""
    return path.replace("\\", "/").rsplit("/", 1)[-1][:_NAME_LIMIT]


class TorrentError(Exception):
    """Falha com o status HTTP que o aparelho recebe."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def trackers(sources: object) -> tuple[str, ...]:
    """Trackers de ``sources`` do stream (``tracker:<url>``); o resto é ignorado."""
    found: list[str] = []
    for item in sources if isinstance(sources, list) else []:
        if not isinstance(item, str) or not item.startswith("tracker:"):
            continue
        url = item[len("tracker:") :].strip()
        if (
            urlsplit(url).scheme in {"http", "https", "udp"}
            and len(url) <= 300
            and url not in found
        ):
            found.append(url)
        if len(found) >= MAX_TRACKERS:
            break
    return tuple(found)


def _int_env(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.environ.get(name, "") or default)
    except ValueError:
        return default
    return max(low, min(high, value))


class TorrentEngine:
    """Cliente do motor e dono dos bilhetes; um por processo."""

    def __init__(
        self,
        base_url: str,
        *,
        opener: Opener = urllib.request.urlopen,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        secret: bytes | None = None,
        settings: Mapping[str, Any] | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self._opener = opener
        self._clock = clock
        self._sleep = sleep
        self._secret = secret or secrets.token_bytes(32)
        self._settings = dict(settings or {})
        self._lock = threading.Lock()
        self._health: tuple[float, bool] = (0.0, False)
        self._configured = False
        self._trackers: OrderedDict[str, tuple[str, ...]] = OrderedDict()
        #: hash -> (leitores abertos, último uso).
        self._active: dict[str, list[float]] = {}
        #: aparelho -> hash que ele toca.
        self._devices: dict[str, str] = {}

    @classmethod
    def from_env(cls) -> TorrentEngine | None:
        """O motor de ``STREAMWORKS_TORRENT_URL``; sem a variável, não há motor."""
        base = os.environ.get(ENV_URL, "").strip()
        if urlsplit(base).scheme not in {"http", "https"}:
            return None
        return cls(
            base,
            settings={
                # Cache em memória: nada do filme vai para o disco.
                "CacheSize": _int_env(ENV_CACHE_MB, 128, 32, 2048) * 1024 * 1024,
                "UseDisk": False,
                "DownloadRateLimit": _int_env(ENV_DOWN_KBPS, 0, 0, 1_000_000),
                "UploadRateLimit": _int_env(ENV_UP_KBPS, 128, 0, 1_000_000),
                "ConnectionsLimit": _int_env(ENV_CONNECTIONS, 25, 5, 200),
                "TorrentDisconnectTimeout": 30,
                # O motor não se anuncia na rede local nem abre porta no roteador.
                "EnableDLNA": False,
                "EnableBonjour": False,
                "DisableUPNP": True,
                "EnableRutorSearch": False,
                "EnableTorznabSearch": False,
            },
        )

    # -- motor --------------------------------------------------------------

    def _call(self, path: str, payload: Mapping[str, Any] | None = None) -> bytes:
        request = urllib.request.Request(
            self.base_url + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self._opener(request, timeout=REQUEST_SECONDS) as response:
                body: bytes = response.read(1 << 20)
        except urllib.error.HTTPError as exc:
            # O erro HTTP carrega o corpo aberto: sem fechar, vira ResourceWarning.
            exc.close()
            raise
        return body

    def available(self) -> bool:
        """O motor responde? (uma sonda a cada ``HEALTH_SECONDS``)"""
        now = self._clock()
        with self._lock:
            checked, alive = self._health
            if checked and now - checked < HEALTH_SECONDS:
                return alive
        try:
            alive = bool(self._call("/echo").strip())
        except (OSError, ValueError):
            alive = False
        if alive and not self._configured and self._settings:
            alive = self._configure()
        with self._lock:
            self._health = (now, alive)
        return alive

    def _configure(self) -> bool:
        """Aplica os tetos por cima dos ajustes que o motor já tem."""
        try:
            current = json.loads(self._call("/settings", {"action": "get"}))
            if not isinstance(current, dict):
                return False
            self._call(
                "/settings", {"action": "set", "sets": {**current, **self._settings}}
            )
        except (OSError, ValueError):
            return False
        self._configured = True
        return True

    def _status(self, info_hash: str) -> dict[str, Any]:
        try:
            data = json.loads(
                self._call("/torrents", {"action": "get", "hash": info_hash})
            )
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _files(self, info_hash: str) -> list[dict[str, Any]]:
        """Arquivos do torrent; adiciona ao motor e espera os metadados."""
        files = self._status(info_hash).get("file_stats")
        if isinstance(files, list) and files:
            return files
        with self._lock:
            known = self._trackers.get(info_hash, ())
        magnet = "magnet:?xt=urn:btih:" + info_hash
        magnet += "".join("&tr=" + quote(url, safe="") for url in known)
        try:
            self._call(
                "/torrents", {"action": "add", "link": magnet, "save_to_db": False}
            )
        except (OSError, ValueError) as exc:
            raise TorrentError(502, "motor de torrent não respondeu") from exc
        deadline = self._clock() + METADATA_SECONDS
        while self._clock() < deadline:
            files = self._status(info_hash).get("file_stats")
            if isinstance(files, list) and files:
                return files
            self._sleep(1.0)
        self.drop(info_hash)
        raise TorrentError(504, "torrent sem fontes: os metadados não chegaram")

    def drop(self, info_hash: str) -> None:
        """Tira o torrent do motor; falha aqui não é do aparelho."""
        try:
            self._call("/torrents", {"action": "drop", "hash": info_hash})
        except (OSError, ValueError):
            pass

    # -- bilhetes -----------------------------------------------------------

    def _sign(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]

    def path(
        self,
        info_hash: str,
        file_idx: int | None,
        sources: Iterable[str] = (),
        filename: str = "",
    ) -> str:
        """Caminho do stream no Control Room, com o bilhete assinado.

        O nome do arquivo no fim não entra na assinatura: serve para o player
        escolher o decodificador pelo sufixo.
        """
        info_hash = info_hash.lower()
        with self._lock:
            self._trackers.pop(info_hash, None)
            self._trackers[info_hash] = tuple(sources)[:MAX_TRACKERS]
            while len(self._trackers) > _MAX_REMEMBERED:
                self._trackers.pop(next(iter(self._trackers)))
        index = "-" if file_idx is None else str(int(file_idx))
        expires = int(self._clock()) + TICKET_SECONDS
        body = f"{info_hash}.{index}.{expires}"
        name = quote(_file_name(filename), safe=".-_")
        return f"{ROUTE}{body}.{self._sign(body)}/{name or 'video'}"

    def read_ticket(self, ticket: str) -> tuple[str, int | None]:
        """``(hash, fileIdx)`` de um bilhete válido; senão ``TorrentError`` 403."""
        parts = ticket.split(".")
        if len(parts) != 4:
            raise TorrentError(403, "bilhete inválido")
        info_hash, index, expires, signature = parts
        body = f"{info_hash}.{index}.{expires}"
        if not hmac.compare_digest(signature, self._sign(body)):
            raise TorrentError(403, "bilhete inválido")
        if not expires.isdigit() or int(expires) < self._clock():
            raise TorrentError(403, "bilhete vencido: abra o título de novo")
        return info_hash, None if index == "-" else int(index)

    # -- stream -------------------------------------------------------------

    @staticmethod
    def _pick(
        files: list[dict[str, Any]], file_idx: int | None, filename: str = ""
    ) -> int:
        """Id do arquivo no motor (a partir de 1).

        O motor lista os arquivos na ordem do nome, e o ``fileIdx`` do
        protocolo conta na ordem do torrent: as duas só coincidem quando o
        torrent já está em ordem. A escolha vai do sinal mais seguro ao menos:

        1. o arquivo com o nome que o addon mandou (``filename``);
        2. o arquivo do índice, se for um vídeo (ou se o torrent não tiver
           vídeo nenhum);
        3. o maior arquivo de vídeo.

        Índice além do fim da lista não é questão de ordem: o arquivo não
        existe (404).
        """

        def is_video(item: dict[str, Any]) -> bool:
            return str(item.get("path") or "").lower().endswith(_VIDEO_SUFFIXES)

        def weight(item: dict[str, Any]) -> tuple[bool, int]:
            length = item.get("length")
            return (is_video(item), length if isinstance(length, int) else 0)

        def chosen(item: dict[str, Any]) -> int:
            found = item.get("id")
            if not isinstance(found, int):
                raise TorrentError(502, "motor devolveu uma lista de arquivos inválida")
            return found

        by_id = {item["id"]: item for item in files if isinstance(item.get("id"), int)}
        indexed = None
        if file_idx is not None:
            indexed = by_id.get(file_idx + 1)
            if indexed is None:
                raise TorrentError(404, "arquivo não existe neste torrent")
        wanted = _file_name(filename).casefold()
        if wanted:
            named = [
                item
                for item in files
                # O nome viaja no caminho já cortado no mesmo tamanho.
                if _file_name(str(item.get("path") or "")).casefold() == wanted
            ]
            if named:
                # Mesmo nome em duas pastas: o do índice, se for um deles.
                return chosen(indexed if indexed in named else max(named, key=weight))
        if indexed is not None and (
            is_video(indexed) or not any(is_video(item) for item in files)
        ):
            return chosen(indexed)
        return chosen(max(files, key=weight))

    def _enter(self, info_hash: str, device: str) -> None:
        """Marca o leitor e solta o torrent anterior do aparelho, se for outro."""
        stale: list[str] = []
        now = self._clock()
        with self._lock:
            previous = self._devices.get(device)
            self._devices[device] = info_hash
            entry = self._active.setdefault(info_hash, [0, now])
            entry[0] += 1
            entry[1] = now
            for other, (readers, used) in list(self._active.items()):
                if other == info_hash or readers > 0:
                    continue
                unused = other not in self._devices.values()
                if (other == previous and unused) or now - used > IDLE_SECONDS:
                    stale.append(other)
                    del self._active[other]
        for other in stale:
            self.drop(other)

    def _leave(self, info_hash: str) -> None:
        with self._lock:
            # Torrent com leitor não sai de ``_active``: a entrada existe.
            entry = self._active[info_hash]
            entry[0] = max(0, entry[0] - 1)
            entry[1] = self._clock()

    def open(
        self,
        ticket: str,
        *,
        range_header: str = "",
        device: str = "",
        filename: str = "",
    ) -> TorrentStream:
        """Abre o stream do bilhete no motor. Quem chama fecha (``with``).

        ``filename`` é o nome no fim do caminho. Ele não é assinado, e não
        precisa: só escolhe entre os arquivos do torrent que o bilhete libera.
        """
        info_hash, file_idx = self.read_ticket(ticket)
        if not self.available():
            raise TorrentError(503, "motor de torrent desligado")
        index = self._pick(self._files(info_hash), file_idx, filename)
        request = urllib.request.Request(
            f"{self.base_url}/stream/video?link={info_hash}&index={index}&play"
        )
        if range_header:
            request.add_header("Range", range_header)
        try:
            response = self._opener(request, timeout=METADATA_SECONDS)
        except urllib.error.HTTPError as exc:
            exc.close()
            status = exc.code if exc.code in {404, 416} else 502
            raise TorrentError(status, "motor de torrent recusou o stream") from exc
        except OSError as exc:
            raise TorrentError(502, "motor de torrent não respondeu") from exc
        self._enter(info_hash, device or "-")
        return TorrentStream(self, info_hash, response)


class TorrentStream:
    """Resposta aberta do motor: status, cabeçalhos a repassar e o corpo."""

    def __init__(self, engine: TorrentEngine, info_hash: str, response: Any) -> None:
        self._engine = engine
        self._info_hash = info_hash
        self._response = response
        self.status = int(getattr(response, "status", 200))
        self.headers = {
            name: response.headers[name]
            for name in _RELAYED_HEADERS
            if response.headers.get(name)
        }

    def __enter__(self) -> TorrentStream:
        return self

    def __exit__(self, *_exc: object) -> None:
        self._response.close()
        self._engine._leave(self._info_hash)

    def copy_to(self, sink: _Sink) -> int:
        """Copia o corpo até acabar ou o aparelho fechar; devolve os bytes."""
        sent = 0
        while True:
            chunk = self._response.read(CHUNK)
            if not chunk:
                return sent
            try:
                sink.write(chunk)
            except OSError:
                # Player fechado ou busca (seek): o pedido novo vem em seguida.
                return sent
            sent += len(chunk)
