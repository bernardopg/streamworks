"""Conector Jellyfin e Emby (ADD-10).

Os dois nasceram do mesmo servidor e dividem quase toda a API. O que muda, e
foi conferido no Jellyfin 12.4.0 e no Emby 4.10.3.0: o esquema do cabeçalho
``Authorization``, a rota das bibliotecas e a de gravar a posição por chave.

- **Login:** usuário e senha viram um token, e só o token é guardado. A chave de
  API é de administrador e não tem usuário: ele é escolhido pelo nome.
- **Conversão:** ``PlaybackInfo`` recebe o perfil do navegador; o que não couber
  nele volta com um HLS pronto. Quem converte é o servidor de origem.
- **Progresso:** ``Sessions/Playing*``. Com chave de API o servidor aceita esses
  pedidos e não grava nada, então a posição vai direto nos dados do usuário.

Referência: https://api.jellyfin.org e https://dev.emby.media.
"""

from __future__ import annotations

import contextlib
from typing import Any
from urllib.parse import quote, urlencode

import remote_http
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
    rating,
    record,
    records,
    reference,
    resolution,
    text,
    token,
)

NEEDS_USER = "remote_user"
_TICKS = 10_000_000
_EPISODE_PAGE = 500
_KINDS = {"movie": "Movie", "series": "Series"}
_LIBRARY_TYPES = {
    "movies": ("movie",),
    "tvshows": ("series",),
    # Biblioteca mista: o servidor não diz o tipo.
    "": ("movie", "series"),
    "mixed": ("movie", "series"),
}
#: O que o navegador toca. O resto volta convertido em HLS (H.264 e AAC).
WEB_PROFILE = {
    "MaxStreamingBitrate": 120_000_000,
    "DirectPlayProfiles": [
        {
            "Container": "mp4,m4v",
            "Type": "Video",
            "VideoCodec": "h264",
            "AudioCodec": "aac,mp3",
        },
        {
            "Container": "webm",
            "Type": "Video",
            "VideoCodec": "vp8,vp9,av1",
            "AudioCodec": "vorbis,opus",
        },
    ],
    "TranscodingProfiles": [
        {
            "Container": "ts",
            "Type": "Video",
            "VideoCodec": "h264",
            "AudioCodec": "aac",
            "Protocol": "hls",
            "Context": "Streaming",
            "MaxAudioChannels": "2",
            "MinSegments": 1,
            "BreakOnNonKeyFrames": True,
        }
    ],
    "ContainerProfiles": [],
    "CodecProfiles": [],
    "SubtitleProfiles": [
        {"Format": "srt", "Method": "External"},
        {"Format": "vtt", "Method": "External"},
    ],
}


def _authorization(product: str, device: str, secret: str = "") -> dict[str, str]:
    scheme = "MediaBrowser" if product == "jellyfin" else "Emby"
    value = (
        f'{scheme} Client="StreamWorks", Device="StreamWorks", '
        f'DeviceId="{device}", Version="1.0.0"'
    )
    return {"Authorization": f'{value}, Token="{secret}"' if secret else value}


def _public_info(client: remote_http.Client, deadline: float) -> tuple[str, str]:
    """``(produto, versão)``; quem não responde isto não é Jellyfin nem Emby."""
    found = record(client.json("GET", "/System/Info/Public", deadline))
    version = text(found.get("Version"), 24)
    if not version or not found.get("Id"):
        raise AddonFetchError(remote_http.INVALID)
    named = text(found.get("ProductName"))
    return ("jellyfin" if "jellyfin" in named.lower() else "emby"), version


def login(
    client: remote_http.Client,
    device: str,
    seconds: float,
    *,
    username: str = "",
    password: str = "",
    api_key: str = "",
) -> dict[str, Any]:
    """Troca usuário e senha (ou confere a chave) pela credencial a guardar."""
    deadline = client.deadline(seconds)
    product, _version = _public_info(client, deadline)
    client.headers = _authorization(product, device, api_key)
    if api_key:
        users = records(client.json("GET", "/Users", deadline))
        wanted = [
            user
            for user in users
            if not username
            or text(user.get("Name")).casefold() == username.strip().casefold()
        ]
        # Vários usuários e nenhum nome: o progresso iria para a pessoa errada.
        if len(wanted) != 1:
            raise AddonFetchError(NEEDS_USER)
        user, secret = wanted[0], api_key
    else:
        answer = record(
            client.json(
                "POST",
                "/Users/AuthenticateByName",
                deadline,
                {"Username": username, "Pw": password},
            )
        )
        user, secret = record(answer.get("User")), token(answer.get("AccessToken"))
    if not secret or not reference(user.get("Id")):
        if secret and not api_key:
            # A sessão abriu, mas não serve: não fica aberta no servidor.
            client.headers = _authorization(product, device, secret)
            with contextlib.suppress(AddonFetchError):
                client.request("POST", "/Sessions/Logout", client.deadline(seconds))
        raise AddonFetchError(remote_http.INVALID)
    return {
        "product": product,
        "token": secret,
        "user": user["Id"],
        "user_name": text(user.get("Name"), 60),
        "api_key": bool(api_key),
        "device": device,
    }


class JellyfinConnector:
    progress = True

    def __init__(self, client: remote_http.Client, credential: dict[str, Any]) -> None:
        self.client = client
        self._product = credential["product"]
        self._user = credential["user"]
        self._by_key = bool(credential["api_key"])
        client.headers = _authorization(
            self._product, credential["device"], credential["token"]
        )

    def info(self, seconds: float) -> ServerInfo:
        deadline = self.client.deadline(seconds)
        _product, version = _public_info(self.client, deadline)
        path = (
            f"/UserViews?userId={self._user}"
            if self._product == "jellyfin"
            else f"/Users/{self._user}/Views"
        )
        found = []
        for row in records(
            record(self.client.json("GET", path, deadline)).get("Items")
        ):
            types = _LIBRARY_TYPES.get(text(row.get("CollectionType")).lower())
            ref = reference(row.get("Id"))
            if types and ref:
                found.append(Library(ref, text(row.get("Name"), 80) or ref, types))
        label = "Jellyfin" if self._product == "jellyfin" else "Emby"
        return ServerInfo(label, version, tuple(found))

    def _items(self, deadline: float, **params: object) -> list[dict[str, Any]]:
        query = urlencode(
            {
                "userId": self._user,
                "fields": "Overview,Genres,ProductionYear,CommunityRating",
                "enableTotalRecordCount": "false",
                **params,
            }
        )
        answer = record(self.client.json("GET", f"/Items?{query}", deadline))
        if not isinstance(answer.get("Items"), list):
            raise AddonFetchError(remote_http.INVALID)
        return records(answer["Items"])

    @staticmethod
    def _title(row: dict[str, Any], kind: str) -> Title | None:
        ref = reference(row.get("Id"))
        if not ref:
            return None
        year = number(row.get("ProductionYear"))
        primary = text(record(row.get("ImageTags")).get("Primary"), 80)
        backdrops = row.get("BackdropImageTags")
        backdrop = (
            text(backdrops[0], 80) if isinstance(backdrops, list) and backdrops else ""
        )
        return Title(
            ref=ref,
            type=kind,
            name=text(row.get("Name")) or "Sem título",
            year=str(year) if year else "",
            overview=text(row.get("Overview"), 2000),
            poster=f"/Items/{ref}/Images/Primary?maxHeight=450&tag={quote(primary)}"
            if primary
            else "",
            background=f"/Items/{ref}/Images/Backdrop/0?maxWidth=1280&tag={quote(backdrop)}"
            if backdrop
            else "",
            genres=names(row.get("Genres")),
            rating=rating(row.get("CommunityRating")),
            minutes=number(row.get("RunTimeTicks")) // _TICKS // 60,
        )

    def catalog(
        self, library: str, kind: str, skip: int, search: str, seconds: float
    ) -> list[Title]:
        params: dict[str, object] = {
            "parentId": library,
            "includeItemTypes": _KINDS[kind],
            "recursive": "true",
            "sortBy": "SortName",
            "sortOrder": "Ascending",
            "startIndex": skip,
            "limit": PAGE_SIZE,
        }
        if search:
            params["searchTerm"] = search
        rows = self._items(self.client.deadline(seconds), **params)
        return [title for row in rows if (title := self._title(row, kind))]

    def title(self, kind: str, ref: str, seconds: float) -> Title | None:
        # Por ``ids``: item apagado é lista vazia, e a rota serve aos dois.
        rows = self._items(self.client.deadline(seconds), ids=ref)
        return self._title(rows[0], kind) if rows else None

    def episodes(self, ref: str, seconds: float) -> list[Episode]:
        deadline = self.client.deadline(seconds)
        found: list[Episode] = []
        for start in range(0, MAX_EPISODES, _EPISODE_PAGE):
            query = urlencode(
                {
                    "userId": self._user,
                    "isMissing": "false",
                    "startIndex": start,
                    "limit": _EPISODE_PAGE,
                }
            )
            rows = records(
                record(
                    self.client.json("GET", f"/Shows/{ref}/Episodes?{query}", deadline)
                ).get("Items")
            )
            for row in rows:
                own = reference(row.get("Id"))
                # Episódio sem arquivo, só anunciado pela ficha da série.
                if not own or row.get("LocationType") == "Virtual":
                    continue
                primary = text(record(row.get("ImageTags")).get("Primary"), 80)
                found.append(
                    Episode(
                        ref=own,
                        name=text(row.get("Name")),
                        season=number(row.get("ParentIndexNumber")),
                        number=number(row.get("IndexNumber")),
                        released=text(row.get("PremiereDate"), 40),
                        thumbnail=f"/Items/{own}/Images/Primary?maxHeight=200"
                        f"&tag={quote(primary)}"
                        if primary
                        else "",
                    )
                )
            if len(rows) < _EPISODE_PAGE:
                break
        return found

    def sources(self, ref: str, seconds: float) -> list[Source]:
        try:
            answer = record(
                self.client.json(
                    "POST",
                    f"/Items/{ref}/PlaybackInfo?userId={self._user}",
                    self.client.deadline(seconds),
                    {"DeviceProfile": WEB_PROFILE},
                )
            )
        except AddonFetchError as exc:
            # Item apagado depois que a fileira foi lida: título sem fonte.
            if exc.category == "http_404":
                return []
            raise
        session = reference(answer.get("PlaySessionId"))
        found: list[Source] = []
        for media in records(answer.get("MediaSources")):
            found.extend(self._media(ref, session, media))
        return found

    @staticmethod
    def _media(ref: str, session: str, media: dict[str, Any]) -> list[Source]:
        own = reference(media.get("Id"))
        if not own:
            return []
        streams = records(media.get("MediaStreams"))
        kinds = {text(item.get("Type")): item for item in reversed(streams)}
        video = record(kinds.get("Video"))
        label = resolution(number(video.get("Height")), number(video.get("Width")))
        container = text(media.get("Container"), 40).split(",")[0]
        suffix = container if container.isalnum() else "mp4"
        subtitles = tuple(
            Subtitle(
                f"/Videos/{ref}/{own}/Subtitles/{number(item.get('Index'))}/0/Stream.srt",
                language(item.get("Language")),
            )
            for item in streams
            if item.get("Type") == "Subtitle"
            and item.get("IsTextSubtitleStream") is True
        )
        detail = " · ".join(
            part
            for part in (
                text(media.get("Name"), 120),
                container,
                text(video.get("Codec"), 20),
                text(record(kinds.get("Audio")).get("Codec"), 20),
            )
            if part
        )
        direct = media.get("SupportsDirectPlay") is True
        query = urlencode(
            {"static": "true", "mediaSourceId": own, "playSessionId": session}
        )
        original = Source(
            path=f"/Videos/{ref}/stream.{suffix}?{query}",
            filename=f"video.{suffix}",
            name=f"Original {label}".strip(),
            detail=detail,
            size=number(media.get("Size")) or None,
            web_ready=direct,
            media=own,
            session=session,
            subtitles=subtitles,
        )
        converted = media.get("TranscodingUrl")
        if direct or not isinstance(converted, str) or not converted.startswith("/"):
            return [original]
        # O que toca vem antes; o original fica para o cliente que o decodifica.
        return [
            Source(
                path=converted,
                filename="video.m3u8",
                name=f"Convertido pelo servidor {label}".strip(),
                detail=detail,
                converted=True,
                media=own,
                session=session,
                subtitles=subtitles,
            ),
            original,
        ]

    def report(self, playback: Playback, seconds: float) -> None:
        deadline = self.client.deadline(seconds)
        ticks = int(playback.position * _TICKS)
        if self._by_key:
            if playback.event == "start":
                return
            path = (
                f"/UserItems/{playback.ref}/UserData?userId={self._user}"
                if self._product == "jellyfin"
                else f"/Users/{self._user}/Items/{playback.ref}/UserData"
            )
            state: dict[str, Any] = {
                "PlaybackPositionTicks": 0 if playback.watched else ticks,
                "Played": playback.watched,
            }
            self._post(path, state, deadline)
            return
        route = {"start": "", "stop": "/Stopped"}.get(playback.event, "/Progress")
        body: dict[str, Any] = {
            "ItemId": playback.ref,
            "MediaSourceId": playback.media or playback.ref,
            "PositionTicks": ticks,
            "IsPaused": playback.event == "pause",
            "CanSeek": True,
            "PlayMethod": "Transcode" if playback.converted else "DirectPlay",
        }
        if playback.session:
            body["PlaySessionId"] = playback.session
        self._post(f"/Sessions/Playing{route}", body, deadline)

    def _post(self, path: str, body: dict[str, Any], deadline: float) -> None:
        # A resposta é vazia (204) na maior parte das versões: não é lida.
        self.client.request(
            "POST",
            path,
            deadline,
            headers={"Content-Type": "application/json"},
            body=remote_http.json.dumps(body).encode(),
        )

    def close(self, seconds: float) -> None:
        """Encerra a sessão do token. A chave de API é do dono: fica."""
        if not self._by_key:
            self._post("/Sessions/Logout", {}, self.client.deadline(seconds))
