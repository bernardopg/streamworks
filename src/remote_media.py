"""Contrato interno dos servidores remotos (ADD-10).

Jellyfin/Emby, Plex e WebDAV falam línguas diferentes; ``remote_servers`` só
conhece o que está aqui. Um conector entrega bibliotecas, páginas de títulos,
ficha, episódios, fontes e recebe o progresso. Os endereços que ele devolve são
**caminhos relativos à base do servidor**, sem credencial: quem os transforma em
algo que o aparelho abre é o proxy (``remote_servers``), com bilhete assinado.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import addon_contract
import remote_http

#: Títulos por página: o agregador sabe que página menor é a última.
PAGE_SIZE = addon_contract.INTERNAL_PAGE_SIZE
MAX_EPISODES = 5000
#: Título dado como visto a partir daqui (é a regra dos próprios servidores).
WATCHED = 0.9
#: O que o cliente informa ao servidor sobre a reprodução.
EVENTS = ("start", "progress", "pause", "stop")

_REF_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_TOKEN_RE = re.compile(r"[\x21\x23-\x7e]{4,512}")
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


@dataclass(frozen=True)
class Library:
    ref: str
    name: str
    #: ``movie``, ``series`` ou os dois (biblioteca mista).
    types: tuple[str, ...]


@dataclass(frozen=True)
class ServerInfo:
    product: str
    version: str
    libraries: tuple[Library, ...]


@dataclass(frozen=True)
class Title:
    ref: str
    type: str
    name: str
    year: str = ""
    overview: str = ""
    #: Caminho no servidor, ou ``https://…`` (capa do TMDB).
    poster: str = ""
    background: str = ""
    genres: tuple[str, ...] = ()
    rating: str = ""
    minutes: int = 0


@dataclass(frozen=True)
class Episode:
    ref: str
    name: str
    season: int
    number: int
    released: str = ""
    thumbnail: str = ""


@dataclass(frozen=True)
class Subtitle:
    path: str
    lang: str


@dataclass(frozen=True)
class Source:
    """Uma forma de tocar o título: o arquivo original ou o HLS convertido."""

    path: str
    #: Nome no fim do endereço; o player escolhe o motor pelo sufixo.
    filename: str
    name: str
    detail: str = ""
    size: int | None = None
    #: Toca no navegador sem conversão. O cliente nativo pode preferir o original.
    web_ready: bool = True
    converted: bool = False
    #: O que o servidor precisa para ligar o progresso a esta reprodução.
    media: str = ""
    session: str = ""
    subtitles: tuple[Subtitle, ...] = field(default=())


@dataclass(frozen=True)
class Playback:
    """O que o cliente informa: posição e duração em segundos."""

    ref: str
    event: str
    position: float
    duration: float
    media: str = ""
    session: str = ""
    converted: bool = False

    @property
    def watched(self) -> bool:
        return self.duration > 0 and self.position >= self.duration * WATCHED


class Connector(Protocol):
    #: Cliente com a credencial já nos cabeçalhos; o proxy pede por ele.
    client: remote_http.Client
    #: O servidor guarda o progresso?
    progress: bool

    def info(self, seconds: float) -> ServerInfo: ...

    def catalog(
        self, library: str, kind: str, skip: int, search: str, seconds: float
    ) -> list[Title]: ...

    def title(self, kind: str, ref: str, seconds: float) -> Title | None: ...

    def episodes(self, ref: str, seconds: float) -> list[Episode]: ...

    def sources(self, ref: str, seconds: float) -> list[Source]: ...

    def report(self, playback: Playback, seconds: float) -> None: ...

    def close(self, seconds: float) -> None:
        """Invalida a credencial no servidor, quando ele permite."""


# -- leitura de JSON que veio da rede ------------------------------------------


def record(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def records(value: object) -> list[dict[str, Any]]:
    return (
        [item for item in value if isinstance(item, dict)]
        if isinstance(value, list)
        else []
    )


def text(value: object, limit: int = 200) -> str:
    """Texto puro e gravável: sem controle nem surrogate isolado."""
    if not isinstance(value, str):
        return ""
    return addon_contract.clean_text(_SURROGATE_RE.sub("", value[:8192]), limit)


def number(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value) if 0 <= value < 2**53 else 0


def reference(value: object) -> str:
    """Id de item do servidor, seguro para entrar num caminho; vazio se não for."""
    found = str(value) if isinstance(value, int) else value
    return found if isinstance(found, str) and _REF_RE.fullmatch(found) else ""


def token(value: object) -> str:
    """Credencial que cabe num cabeçalho (sem espaço, aspas nem controle)."""
    found = value.strip() if isinstance(value, str) else ""
    return found if _TOKEN_RE.fullmatch(found) else ""


def rating(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return f"{value:.1f}" if 0 < value <= 10 else ""


def names(value: object) -> tuple[str, ...]:
    found = [text(item, 40) for item in value] if isinstance(value, list) else []
    return tuple(name for name in found if name)[:6]


def language(value: object) -> str:
    """Código de língua para o seletor de legendas; ``und`` quando não há."""
    found = text(value, 12)
    return (
        found if re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?", found) else "und"
    )


def resolution(height: int, width: int = 0) -> str:
    """``1080p`` e afins; a largura decide nos filmes mais largos que 16:9."""
    size = max(height, width * 9 // 16)
    for floor, label in ((1700, "2160p"), (900, "1080p"), (650, "720p"), (1, "480p")):
        if size >= floor:
            return label
    return ""


def plays_on_web(container: str, video: str, audio: str) -> bool:
    """O navegador toca o arquivo como está? (perfil web do Hub)"""
    kinds = set(container.lower().split(","))
    if kinds & {"mp4", "m4v"}:
        return video == "h264" and audio in {"aac", "mp3", ""}
    return (
        "webm" in kinds
        and video in {"vp8", "vp9", "av1"}
        and audio
        in {
            "opus",
            "vorbis",
            "",
        }
    )
