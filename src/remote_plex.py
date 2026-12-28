"""Conector Plex e login por PIN (ADD-10).

O login não passa senha pelo StreamWorks: ``plex.tv`` dá um código curto, o
usuário o digita em ``plex.tv/link`` e o servidor pergunta até ele valer. O
código vence, pode ser cancelado, e tudo isso fica só na memória. A conta
serve para listar os servidores; o que se guarda é o token do servidor
escolhido, não o da conta.

O arquivo que o navegador toca vai direto. Para o resto, o Plex converte
(``/video/:/transcode/universal``) e devolve HLS. O progresso vai por
``/:/timeline``, e o fim por ``/:/scrobble``.

Bibliotecas, ficha, arquivo, legenda e progresso foram conferidos no Plex Media
Server 1.43.6. O login e a conversão, não: exigem uma conta e os codecs que o
servidor baixa de ``plex.tv``. Referência: https://developer.plex.tv/pms/.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import addon_fetch
import remote_http
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from remote_media import (
    MAX_EPISODES,
    PAGE_SIZE,
    Episode,
    Library,
    Playback,
    ServerInfo,
    Source,
    Subtitle,
    Title,
    language,
    names,
    number,
    plays_on_web,
    rating,
    record,
    records,
    reference,
    resolution,
    text,
    token,
)

PLEX_TV = "https://plex.tv"
LINK_URL = "https://plex.tv/link"
UNREACHABLE = "remote_plex_unreachable"
#: Vida do código quando o serviço não diz, e o teto do que ele disser.
PIN_SECONDS = 900
#: Depois de autorizado, quanto tempo há para escolher o servidor.
CHOICE_SECONDS = 600
POLL_SECONDS = 3
MAX_FLOWS = 8
_MAX_ADDRESSES = 8
_ADDRESS_SECONDS = 5.0
_EPISODE_PAGE = 500
_KINDS = {"movie": ("movie", 1), "show": ("series", 2)}
_TYPES = {"movie": 1, "series": 2}
_TEXT_SUBTITLES = {"srt", "subrip", "vtt", "webvtt"}


def identity(device: str, secret: str = "") -> dict[str, str]:
    """Quem pede, nos cabeçalhos que o Plex exige."""
    headers = {
        "X-Plex-Client-Identifier": device,
        "X-Plex-Product": "StreamWorks",
        "X-Plex-Version": "1.0.0",
        "X-Plex-Device-Name": "StreamWorks",
        # O perfil de conversão do navegador: HLS com H.264 e AAC.
        "X-Plex-Platform": "Chrome",
    }
    return {**headers, "X-Plex-Token": secret} if secret else headers


# -- login por PIN --------------------------------------------------------------


@dataclass
class _Server:
    ref: str
    name: str
    owned: bool
    secret: str
    addresses: list[str]


@dataclass
class _Flow:
    pin: str
    code: str
    expires: float
    asked: float = 0.0
    servers: list[_Server] = field(default_factory=list)
    authorized: bool = False


def _addresses(rows: list[dict[str, Any]], allowed: frozenset[str]) -> list[str]:
    """Endereços de um servidor, do melhor ao pior.

    Público direto, depois rede local e, por último, a retransmissão do Plex,
    que tem banda limitada. O nome ``*.plex.direct`` de um endereço local cai na
    guarda de rede privada; se o dono liberou o IP, ele entra por ``http``.
    """

    def order(row: dict[str, Any]) -> tuple[bool, bool]:
        return row.get("relay") is True, row.get("local") is True

    found: list[str] = []
    for row in sorted(rows, key=order):
        host = text(row.get("address"), 100).lower()
        if host in allowed:
            shown = f"[{host}]" if ":" in host else host
            found.append(f"http://{shown}:{number(row.get('port')) or 32400}")
        uri = text(row.get("uri"), 300)
        if urlsplit(uri).scheme == "https":
            found.append(uri.rstrip("/"))
    return list(dict.fromkeys(found))[:_MAX_ADDRESSES]


class PinDesk:
    """Logins por PIN em curso, só na memória do processo."""

    def __init__(
        self,
        client: Callable[..., remote_http.Client] = remote_http.Client,
        *,
        base: str = PLEX_TV,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._base = base
        self._clock = clock
        self._lock = threading.Lock()
        self._flows: dict[str, _Flow] = {}

    def _account(self, device: str, secret: str = "") -> remote_http.Client:
        return self._client(self._base, identity(device, secret))

    def _alive(self, handle: object) -> _Flow | None:
        with self._lock:
            now = self._clock()
            for key in [k for k, flow in self._flows.items() if flow.expires <= now]:
                del self._flows[key]
            return self._flows.get(handle) if isinstance(handle, str) else None

    def start(self, device: str, seconds: float) -> dict[str, Any]:
        client = self._account(device)
        self._alive("")
        with self._lock:
            if len(self._flows) >= MAX_FLOWS:
                raise AddonContractError(
                    "há logins do Plex demais em aberto; cancele um"
                )
        answer = record(
            # Sem ``strong``: o código curto que ``plex.tv/link`` aceita.
            client.json("POST", "/api/v2/pins", client.deadline(seconds))
        )
        pin, code = reference(answer.get("id")), text(answer.get("code"), 12)
        if not pin or not code.isalnum():
            raise AddonFetchError(remote_http.INVALID)
        life = min(number(answer.get("expiresIn")) or PIN_SECONDS, PIN_SECONDS)
        handle = secrets.token_urlsafe(24)
        with self._lock:
            self._flows[handle] = _Flow(pin, code, self._clock() + life)
        return {
            "flow": handle,
            "code": code,
            "link": LINK_URL,
            "expires_in": life,
            "poll_seconds": POLL_SECONDS,
        }

    def status(self, handle: object, device: str, seconds: float) -> dict[str, Any]:
        flow = self._alive(handle)
        if flow is None:
            return {"status": "expired", "servers": []}
        now = self._clock()
        with self._lock:
            # Duas abas abertas não dobram os pedidos ao serviço.
            due = not flow.authorized and now - flow.asked >= POLL_SECONDS - 1
            if due:
                flow.asked = now
        if due and not self._authorize(flow, device, seconds):
            self.cancel(handle)
            return {"status": "expired", "servers": []}
        return {
            "status": "authorized" if flow.authorized else "waiting",
            "expires_in": max(0, int(flow.expires - self._clock())),
            "servers": [
                {"id": item.ref, "name": item.name, "owned": item.owned}
                for item in flow.servers
            ],
        }

    def _authorize(self, flow: _Flow, device: str, seconds: float) -> bool:
        """Pergunta pelo PIN; ``False`` quando ele não existe mais."""
        client = self._account(device)
        deadline = client.deadline(seconds)
        try:
            answer = record(client.json("GET", f"/api/v2/pins/{flow.pin}", deadline))
        except AddonFetchError as exc:
            if exc.category == "http_404":
                return False
            raise
        secret = token(answer.get("authToken"))
        if not secret:
            return True
        client = self._account(device, secret)
        rows = client.json(
            "GET", "/api/v2/resources?includeHttps=1&includeRelay=1", deadline
        )
        allowed = addon_fetch.allowed_hosts()
        servers = []
        for row in records(rows):
            ref, own = (
                reference(row.get("clientIdentifier")),
                token(row.get("accessToken")),
            )
            if ref and own and "server" in text(row.get("provides")).split(","):
                servers.append(
                    _Server(
                        ref,
                        text(row.get("name"), 60) or "Plex",
                        row.get("owned") is True,
                        own,
                        _addresses(records(row.get("connections")), allowed),
                    )
                )
        with self._lock:
            flow.servers, flow.authorized = servers, True
            flow.expires = self._clock() + CHOICE_SECONDS
        return True

    def cancel(self, handle: object) -> bool:
        with self._lock:
            return isinstance(handle, str) and self._flows.pop(handle, None) is not None

    def choose(
        self, handle: object, server: object, device: str
    ) -> tuple[str, dict[str, Any]]:
        """``(endereço, credencial)`` do servidor escolhido."""
        flow = self._alive(handle)
        if flow is None:
            raise AddonContractError("o login do Plex venceu; gere um código novo")
        chosen = next((item for item in flow.servers if item.ref == server), None)
        if chosen is None:
            raise AddonContractError("escolha um servidor da sua conta do Plex")
        for address in chosen.addresses:
            # Sem o token: ele só vai a quem provar que é o servidor escolhido.
            client = self._client(address, identity(device))
            try:
                found = record(
                    client.json("GET", "/identity", client.deadline(_ADDRESS_SECONDS))
                )
            except AddonFetchError:
                continue
            if (
                record(found.get("MediaContainer")).get("machineIdentifier")
                == chosen.ref
            ):
                return address, {"token": chosen.secret, "device": device}
        raise AddonFetchError(UNREACHABLE)


# -- servidor -------------------------------------------------------------------


class PlexConnector:
    progress = True

    def __init__(self, client: remote_http.Client, credential: dict[str, Any]) -> None:
        self.client = client
        client.headers = identity(credential["device"], credential["token"])

    def _container(self, path: str, deadline: float) -> dict[str, Any]:
        answer = record(self.client.json("GET", path, deadline)).get("MediaContainer")
        if not isinstance(answer, dict):
            raise AddonFetchError(remote_http.INVALID)
        return answer

    def info(self, seconds: float) -> ServerInfo:
        deadline = self.client.deadline(seconds)
        version = text(self._container("/identity", deadline).get("version"), 24)
        found = []
        for row in records(
            self._container("/library/sections", deadline).get("Directory")
        ):
            kind = _KINDS.get(text(row.get("type")))
            ref = reference(row.get("key"))
            if kind and ref:
                found.append(
                    Library(ref, text(row.get("title"), 80) or ref, (kind[0],))
                )
        return ServerInfo("Plex", version.split("-")[0], tuple(found))

    @staticmethod
    def _image(path: object, width: int, height: int) -> str:
        """Imagem reduzida pelo servidor: a original de um fundo passa de 5 MB."""
        found = text(path, 300)
        if not found.startswith("/library/"):
            return ""
        query = urlencode(
            {"width": width, "height": height, "minSize": 1, "url": found}
        )
        return f"/photo/:/transcode?{query}"

    def _title(self, row: dict[str, Any], kind: str) -> Title | None:
        ref = reference(row.get("ratingKey"))
        if not ref:
            return None
        year = number(row.get("year"))
        return Title(
            ref=ref,
            type=kind,
            name=text(row.get("title")) or "Sem título",
            year=str(year) if year else "",
            overview=text(row.get("summary"), 2000),
            poster=self._image(row.get("thumb"), 300, 450),
            background=self._image(row.get("art"), 1280, 720),
            genres=names([item.get("tag") for item in records(row.get("Genre"))]),
            rating=rating(row.get("audienceRating") or row.get("rating")),
            minutes=number(row.get("duration")) // 60_000,
        )

    def catalog(
        self, library: str, kind: str, skip: int, search: str, seconds: float
    ) -> list[Title]:
        params: dict[str, object] = {
            "type": _TYPES[kind],
            "sort": "titleSort",
            "X-Plex-Container-Start": skip,
            "X-Plex-Container-Size": PAGE_SIZE,
        }
        if search:
            params["title"] = search
        rows = self._container(
            f"/library/sections/{library}/all?{urlencode(params)}",
            self.client.deadline(seconds),
        ).get("Metadata")
        return [title for row in records(rows) if (title := self._title(row, kind))]

    def _metadata(self, ref: str, seconds: float) -> dict[str, Any]:
        """A ficha de um item; vazia quando ele foi apagado."""
        try:
            answer = self._container(
                f"/library/metadata/{ref}", self.client.deadline(seconds)
            )
        except AddonFetchError as exc:
            if exc.category == "http_404":
                return {}
            raise
        rows = records(answer.get("Metadata"))
        return rows[0] if rows else {}

    def title(self, kind: str, ref: str, seconds: float) -> Title | None:
        return self._title(self._metadata(ref, seconds), kind)

    def episodes(self, ref: str, seconds: float) -> list[Episode]:
        deadline = self.client.deadline(seconds)
        found: list[Episode] = []
        for start in range(0, MAX_EPISODES, _EPISODE_PAGE):
            rows = records(
                self._container(
                    f"/library/metadata/{ref}/allLeaves?X-Plex-Container-Start={start}"
                    f"&X-Plex-Container-Size={_EPISODE_PAGE}",
                    deadline,
                ).get("Metadata")
            )
            for row in rows:
                own = reference(row.get("ratingKey"))
                if own:
                    found.append(
                        Episode(
                            ref=own,
                            name=text(row.get("title")),
                            season=number(row.get("parentIndex")),
                            number=number(row.get("index")),
                            released=text(row.get("originallyAvailableAt"), 40),
                            thumbnail=self._image(row.get("thumb"), 320, 180),
                        )
                    )
            if len(rows) < _EPISODE_PAGE:
                break
        return found

    def sources(self, ref: str, seconds: float) -> list[Source]:
        found: list[Source] = []
        for index, media in enumerate(
            records(self._metadata(ref, seconds).get("Media"))
        ):
            found.extend(self._media(ref, index, media))
        return found

    @staticmethod
    def _media(ref: str, index: int, media: dict[str, Any]) -> list[Source]:
        parts = records(media.get("Part"))
        # Filme em vários arquivos só toca inteiro convertido.
        part = parts[0] if parts else {}
        path = text(part.get("key"), 500)
        if not path.startswith("/library/parts/"):
            return []
        container = text(media.get("container") or part.get("container"), 20)
        video = text(media.get("videoCodec"), 20)
        audio = text(media.get("audioCodec"), 20)
        label = resolution(number(media.get("height")), number(media.get("width")))
        detail = " · ".join(part for part in (container, video, audio) if part)
        subtitles = tuple(
            Subtitle(key, language(item.get("languageTag") or item.get("languageCode")))
            for item in records(part.get("Stream"))
            if item.get("streamType") == 3
            and item.get("codec") in _TEXT_SUBTITLES
            # Só a legenda externa tem endereço próprio.
            and (key := text(item.get("key"), 300)).startswith("/library/streams/")
        )
        direct = len(parts) == 1 and plays_on_web(container, video, audio)
        session = secrets.token_hex(12)
        suffix = container if container.isalnum() else "mp4"
        original = Source(
            path=path,
            filename=f"video.{suffix}",
            name=f"Original {label}".strip(),
            detail=detail,
            size=number(part.get("size")) or None,
            web_ready=direct,
            session=session,
            subtitles=subtitles,
        )
        if direct:
            return [original]
        query = urlencode(
            {
                "path": f"/library/metadata/{ref}",
                "mediaIndex": index,
                "partIndex": 0,
                "protocol": "hls",
                "directPlay": 0,
                "directStream": 1,
                "fastSeek": 1,
                "videoQuality": 100,
                "session": session,
            },
            quote_via=quote,
        )
        converted = Source(
            path=f"/video/:/transcode/universal/start.m3u8?{query}",
            filename="video.m3u8",
            name=f"Convertido pelo servidor {label}".strip(),
            detail=detail,
            converted=True,
            session=session,
            subtitles=subtitles,
        )
        return [converted, original] if len(parts) == 1 else [converted]

    def report(self, playback: Playback, seconds: float) -> None:
        deadline = self.client.deadline(seconds)
        state = {"pause": "paused", "stop": "stopped"}.get(playback.event, "playing")
        query = urlencode(
            {
                "ratingKey": playback.ref,
                "key": f"/library/metadata/{playback.ref}",
                "identifier": "com.plexapp.plugins.library",
                "state": state,
                "time": int(playback.position * 1000),
                "duration": int(playback.duration * 1000),
            }
        )
        session = {"X-Plex-Session-Identifier": playback.session or "streamworks"}
        self.client.request("GET", f"/:/timeline?{query}", deadline, headers=session)
        if playback.event != "stop":
            return
        if playback.watched:
            self.client.request(
                "GET",
                "/:/scrobble?identifier=com.plexapp.plugins.library"
                f"&key={playback.ref}",
                deadline,
            )
        if playback.converted and playback.session:
            # Sem isto a conversão segue ocupando o servidor por alguns minutos.
            self.client.request(
                "GET",
                f"/video/:/transcode/universal/stop?session={playback.session}",
                deadline,
                accept=(200, 204, 404),
            )

    def close(self, seconds: float) -> None:
        """O Plex não invalida o token de um servidor: o dono o revoga na conta."""
