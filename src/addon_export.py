"""O catálogo do StreamWorks servido como addon (protocolo do Stremio).

O caminho inverso de ``addon_hub``: em vez de consumir addons, o Control Room
vira um. Um cliente compatível (Stremio e derivados, ou outro StreamWorks)
instala ``<gateway>/catalog/addon/<token>/manifest.json`` e enxerga:

- filmes e séries do VOD publicado, com a ficha do cache TMDB quando existe;
- canais ao vivo, um item por grupo e um stream por variante;
- streams para ids do IMDb (``tt…``): quando a ficha de um título do VOD tem
  o id, o addon responde também nos títulos que outro addon catalogou.

Este módulo só monta as respostas. Quem autoriza o pedido (o token do
aparelho no caminho) é o ``control_room_server``; quem lê os dados são o
``VodCatalog`` e o ``ChannelStore``, passados no construtor.

As URLs de stream saem como estão no catálogo, com a credencial da fonte,
exatamente como o app as recebe em ``/api/vod/*``. Por isso a rota exige o
mesmo escopo ``catalog``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from http import HTTPStatus
from pathlib import Path
import re
from typing import Any, Protocol
from urllib.parse import parse_qsl, unquote, urlsplit

from iptv_vod_catalog import ADULT_GENRE
from iptv_vod_metadata import audio_flag, keys_for_imdb
from vod_titles import GENRES, shelf_genres

#: Versão do addon exportado (formato das respostas), não a do StreamWorks.
#: O conteúdo do catálogo muda sem mexer aqui; clientes guardam o manifesto
#: por versão.
EXPORT_VERSION = "1.0.0"
ADDON_ID = "org.streamworks.catalog"
ID_PREFIX = "streamworks:"
#: Tamanho de página que os clientes do protocolo esperam em ``skip``.
PAGE_SIZE = 100
MAX_GENRE_OPTIONS = 60
TMDB_IMAGE = "https://image.tmdb.org/t/p/"

CATALOG_MOVIES = "streamworks-movies"
CATALOG_SERIES = "streamworks-series"
CATALOG_LIVE = "streamworks-live"

_IMDB_RE = re.compile(r"^(tt\d{5,10})(?::(\d{1,4}):(\d{1,5}))?$")
_AUDIO_LABELS = {
    "dublado": "Dublado",
    "legendado": "Legendado",
    "dual": "Dual áudio",
}

Response = tuple[int, dict[str, Any]]


class VodSource(Protocol):
    """O que o exportador usa do ``VodCatalog``."""

    def available(self) -> bool: ...

    def summary(self, *, view: str) -> dict[str, Any]: ...

    def movies(
        self, *, query: str, genre: str, limit: int, offset: int, view: str
    ) -> dict[str, Any]: ...

    def series(
        self, *, query: str, genre: str, limit: int, offset: int, view: str
    ) -> dict[str, Any]: ...

    def item(self, item_id: str) -> dict[str, Any] | None: ...

    def copies(self, item_id: str) -> list[dict[str, Any]]: ...

    def series_videos(self, series_id: str) -> dict[str, Any] | None: ...

    def titles_matching(self, kind: str, key: str) -> list[dict[str, Any]]: ...

    def title_years(self, kind: str) -> Mapping[str, frozenset[int | None]]: ...


class LiveSource(Protocol):
    """O que o exportador usa do ``ChannelStore``."""

    def get_categories(self) -> list[dict]: ...

    def get_channel_groups(
        self, category: str = "", query: str = "", limit: int = 40, offset: int = 0
    ) -> dict: ...

    def lookup_groups(self, keys: list[str]) -> dict[str, dict]: ...


def _http_url(value: object) -> str:
    text = str(value or "")
    return text if text.startswith(("https://", "http://")) else ""


def _display_title(item: Mapping[str, Any]) -> str:
    meta = item.get("meta") or {}
    return str(meta.get("title") or item.get("title") or "").split(" • VOD ·", 1)[0]


def _poster(item: Mapping[str, Any]) -> str:
    meta = item.get("meta") or {}
    if meta.get("poster_path"):
        return f"{TMDB_IMAGE}w342{meta['poster_path']}"
    return _http_url(item.get("logo"))


def _preview(item: Mapping[str, Any], content_type: str) -> dict[str, Any]:
    """Item de catálogo (``metas[]``) de um filme ou de uma série do VOD."""
    meta = item.get("meta") or {}
    year = meta.get("year") or item.get("year")
    genres = [str(g) for g in meta.get("genres") or [] if g] or (
        [str(item["genre"])] if item.get("genre") else []
    )
    preview: dict[str, Any] = {
        "id": f"{ID_PREFIX}{content_type}:{item['id']}",
        "type": content_type,
        "name": _display_title(item),
        "posterShape": "poster",
    }
    poster = _poster(item)
    if poster:
        preview["poster"] = poster
    if year:
        preview["releaseInfo"] = str(year)
    if genres:
        preview["genres"] = genres
    if meta.get("overview"):
        preview["description"] = str(meta["overview"])
    if meta.get("imdb_rating"):
        preview["imdbRating"] = str(meta["imdb_rating"])
    return preview


def _full_meta(item: Mapping[str, Any], content_type: str) -> dict[str, Any]:
    meta = item.get("meta") or {}
    full = _preview(item, content_type)
    if meta.get("backdrop_path"):
        full["background"] = f"{TMDB_IMAGE}w1280{meta['backdrop_path']}"
    if meta.get("runtime"):
        full["runtime"] = f"{meta['runtime']} min"
    cast = [str(p.get("name")) for p in meta.get("cast") or [] if p.get("name")]
    if cast:
        full["cast"] = cast
    if meta.get("directors"):
        full["director"] = [str(name) for name in meta["directors"]]
    if meta.get("imdb_id"):
        full["imdb_id"] = str(meta["imdb_id"])
    return full


def _not_web_ready(url: str, headers: Mapping[str, str]) -> bool:
    """O protocolo pede o aviso quando o stream não é MP4 por ``https``."""
    parsed = urlsplit(url)
    return bool(
        headers or parsed.scheme != "https" or not parsed.path.lower().endswith(".mp4")
    )


def _stream(
    url: str,
    *,
    title: str,
    quality: str,
    source: str,
    headers: Mapping[str, str],
    audio: str = "",
) -> dict[str, Any]:
    details = [part for part in (quality, _AUDIO_LABELS.get(audio, ""), source) if part]
    hints: dict[str, Any] = {
        "bingeGroup": "-".join(["streamworks", *(p.lower() for p in details)])
    }
    if _not_web_ready(url, headers):
        hints["notWebReady"] = True
    if headers:
        hints["proxyHeaders"] = {"request": dict(headers)}
    return {
        "url": url,
        "name": "StreamWorks" + (f"\n{quality}" if quality else ""),
        "title": "\n".join(part for part in (title, " · ".join(details)) if part),
        "behaviorHints": hints,
    }


def _vod_stream(item: Mapping[str, Any]) -> dict[str, Any]:
    title = str(item.get("title") or "").split(" • VOD ·", 1)[0]
    return _stream(
        str(item["url"]),
        title=title,
        quality=str(item.get("quality") or ""),
        source=str(item.get("source") or ""),
        headers=item.get("headers") or {},
        audio=str(item.get("audio") or audio_flag(title)),
    )


def _year_fits(item_year: object, sheet_year: int | None) -> bool:
    """O título do catálogo pode ser o da ficha, pelo ano?

    A chave de título não tem o ano, então homônimos de anos diferentes
    dividem a ficha. Ano conhecido nos dois lados e mais de um de diferença
    é outro filme; sem ano em algum lado não há como dizer, e o título fica
    (o Cinema do Hub já mostra essa ficha para ele).
    """
    if not isinstance(item_year, int) or sheet_year is None:
        return True
    return abs(item_year - sheet_year) <= 1


def _same_episode(item: Mapping[str, Any], season: int, episode: int) -> bool:
    return _season(item) == season and item.get("episode") == episode


def _season(item: Mapping[str, Any]) -> int:
    """Sem temporada declarada é a primeira; a 0 é a dos especiais."""
    season = item.get("season")
    return 1 if season is None else int(season)


class CatalogExport:
    """Respostas do addon a partir do catálogo publicado."""

    def __init__(
        self,
        vod: VodSource,
        live: LiveSource,
        *,
        metadata_db: Path | None = None,
        imdb_keys: Callable[[Path, str, str], dict[str, int | None]] = keys_for_imdb,
    ) -> None:
        self.vod = vod
        self.live = live
        self.metadata_db = metadata_db
        self._imdb_keys = imdb_keys

    # -- manifesto ---------------------------------------------------------

    def manifest(self) -> dict[str, Any]:
        vod = self.vod.summary(view="titles") if self.vod.available() else {}
        categories = self.live.get_categories()
        vod_genres = [
            str(row["value"])
            for row in vod.get("genres") or []
            if not ADULT_GENRE.search(str(row["value"]))
        ][:MAX_GENRE_OPTIONS]
        vod_extra: list[dict[str, Any]] = [{"name": "search"}, {"name": "skip"}]
        if vod_genres:
            vod_extra.insert(1, {"name": "genre", "options": vod_genres})
        catalogs: list[dict[str, Any]] = []
        types: list[str] = []
        if vod.get("movies"):
            types.append("movie")
            catalogs.append(
                {
                    "type": "movie",
                    "id": CATALOG_MOVIES,
                    "name": "StreamWorks · Filmes",
                    "extra": vod_extra,
                }
            )
        if vod.get("series"):
            types.append("series")
            catalogs.append(
                {
                    "type": "series",
                    "id": CATALOG_SERIES,
                    "name": "StreamWorks · Séries",
                    "extra": vod_extra,
                }
            )
        if categories:
            types.append("tv")
            catalogs.append(
                {
                    "type": "tv",
                    "id": CATALOG_LIVE,
                    "name": "StreamWorks · Ao vivo",
                    "extra": [
                        {"name": "search"},
                        {
                            "name": "genre",
                            "options": [str(c["title"]) for c in categories][
                                :MAX_GENRE_OPTIONS
                            ],
                        },
                        {"name": "skip"},
                    ],
                }
            )
        # ``tt`` só para streams: a ficha desses títulos é de quem os catalogou.
        stream_prefixes = [ID_PREFIX]
        if self.metadata_db and {"movie", "series"} & set(types):
            stream_prefixes.append("tt")
        return {
            "id": ADDON_ID,
            "version": EXPORT_VERSION,
            "name": "StreamWorks",
            "description": "Filmes, séries e canais do seu catálogo StreamWorks.",
            "types": types,
            "catalogs": catalogs,
            "resources": [
                "catalog",
                {"name": "meta", "types": types, "idPrefixes": [ID_PREFIX]},
                {"name": "stream", "types": types, "idPrefixes": stream_prefixes},
            ],
            "idPrefixes": stream_prefixes,
            "behaviorHints": {"configurable": False},
        }

    # -- catálogo ----------------------------------------------------------

    def catalog(
        self, content_type: str, catalog_id: str, extra: Mapping[str, str]
    ) -> dict[str, Any] | None:
        search = extra.get("search", "").strip()
        genre = extra.get("genre", "").strip()
        try:
            skip = max(0, int(extra.get("skip", "0") or 0))
        except ValueError:
            skip = 0
        if (content_type, catalog_id) == ("tv", CATALOG_LIVE):
            return {"metas": self._live_page(search, genre, skip)}
        listing = {
            ("movie", CATALOG_MOVIES): self.vod.movies,
            ("series", CATALOG_SERIES): self.vod.series,
        }.get((content_type, catalog_id))
        if listing is None:
            return None
        # Gênero adulto não entra nas opções do manifesto e não é servido a
        # quem montar o pedido à mão.
        if ADULT_GENRE.search(genre):
            return {"metas": []}
        page = listing(
            query=search, genre=genre, limit=PAGE_SIZE, offset=skip, view="titles"
        )
        if (
            genre
            and genre not in GENRES
            and page.get("view") == "titles"
            and (current := next(iter(shelf_genres(genre)), ""))
        ):
            # Manifesto em cache no cliente, de antes dos gêneros únicos. Só
            # no banco agrupado: o anterior ainda guarda o nome da estante.
            page = listing(
                query=search, genre=current, limit=PAGE_SIZE, offset=skip, view="titles"
            )
        return {"metas": [_preview(item, content_type) for item in page["items"]]}

    def _live_page(self, search: str, genre: str, skip: int) -> list[dict[str, Any]]:
        slug = next(
            (
                str(category["slug"])
                for category in self.live.get_categories()
                if genre and genre in {category["title"], category["slug"]}
            ),
            "",
        )
        if genre and not slug:
            return []
        page = self.live.get_channel_groups(
            category=slug, query=search, limit=PAGE_SIZE, offset=skip
        )
        return [self._live_preview(group) for group in page["groups"]]

    @staticmethod
    def _live_preview(group: Mapping[str, Any]) -> dict[str, Any]:
        preview: dict[str, Any] = {
            "id": f"{ID_PREFIX}tv:{group['key']}",
            "type": "tv",
            "name": str(group.get("display_name") or group["key"]),
            "posterShape": "square",
        }
        logo = _http_url(group.get("logo"))
        if logo:
            preview["poster"] = logo
            preview["logo"] = logo
        if group.get("group"):
            preview["genres"] = [str(group["group"])]
        return preview

    # -- ficha -------------------------------------------------------------

    def meta(self, content_type: str, item_id: str) -> dict[str, Any] | None:
        kind, _, own_id = item_id.removeprefix(ID_PREFIX).partition(":")
        if not item_id.startswith(ID_PREFIX) or kind != content_type or not own_id:
            return None
        if content_type == "tv":
            group = self.live.lookup_groups([own_id]).get(own_id)
            if group is None:
                return None
            variants = len(group.get("variants") or [])
            return {
                "meta": {
                    **self._live_preview(group),
                    "description": f"{variants} fonte(s) no catálogo StreamWorks.",
                }
            }
        if content_type == "movie":
            item = self.vod.item(own_id)
            if item is None or item.get("kind") != "movie":
                return None
            return {"meta": _full_meta(item, "movie")}
        if content_type == "series":
            found = self.vod.series_videos(own_id)
            if found is None:
                return None
            return {
                "meta": {
                    **_full_meta(found["series"], "series"),
                    "videos": self._videos(found["items"]),
                }
            }
        return None

    @staticmethod
    def _videos(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Um vídeo por episódio; cópias do mesmo episódio viram streams."""
        videos: list[dict[str, Any]] = []
        seen: set[tuple[int, int]] = set()
        ordinal: dict[int, int] = {}
        for item in items:
            season = _season(item)
            ordinal[season] = ordinal.get(season, 0) + 1
            episode = item.get("episode")
            if episode is not None:
                if (season, int(episode)) in seen:
                    continue
                seen.add((season, int(episode)))
            video: dict[str, Any] = {
                "id": f"{ID_PREFIX}episode:{item['id']}",
                "title": str(item.get("title") or ""),
                "season": season,
                # Episódio sem número fica na ordem do catálogo.
                "episode": int(episode) if episode is not None else ordinal[season],
            }
            if item.get("year"):
                video["released"] = f"{int(item['year']):04d}-01-01T00:00:00.000Z"
            thumbnail = _http_url(item.get("logo"))
            if thumbnail:
                video["thumbnail"] = thumbnail
            videos.append(video)
        return videos

    # -- streams -----------------------------------------------------------

    def streams(self, content_type: str, item_id: str) -> dict[str, Any] | None:
        imdb = _IMDB_RE.fullmatch(item_id)
        if imdb:
            return {"streams": self._imdb_streams(content_type, imdb)}
        if not item_id.startswith(ID_PREFIX):
            return None
        kind, _, own_id = item_id.removeprefix(ID_PREFIX).partition(":")
        if not own_id:
            return None
        if content_type == "tv" and kind == "tv":
            group = self.live.lookup_groups([own_id]).get(own_id)
            if group is None:
                return None
            return {
                "streams": [
                    _stream(
                        str(variant["url"]),
                        title=str(variant.get("label") or variant.get("title") or ""),
                        quality=str(variant.get("quality") or ""),
                        source=str(variant.get("source") or ""),
                        headers=variant.get("headers") or {},
                    )
                    for variant in group.get("variants") or []
                    if _http_url(variant.get("url"))
                ]
            }
        if content_type == "movie" and kind == "movie":
            item = self.vod.item(own_id)
            if item is None or item.get("kind") != "movie":
                return None
            return {"streams": [_vod_stream(copy) for copy in self.vod.copies(own_id)]}
        if content_type == "series" and kind == "episode":
            item = self.vod.item(own_id)
            if item is None or item.get("kind") != "episode":
                return None
            copies = [item]
            if item.get("episode") is not None:
                found = self.vod.series_videos(str(item["series_id"]))
                copies = [
                    other
                    for other in (found or {"items": [item]})["items"]
                    if _same_episode(other, _season(item), item["episode"])
                ]
            return {"streams": [_vod_stream(copy) for copy in copies]}
        return None

    def bridged_streams(
        self, content_type: str, ids: tuple[str, ...]
    ) -> list[dict[str, Any]]:
        """Fontes do VOD para um título conhecido por id externo.

        ``ids`` são os ids do mesmo título (o pedido e os alternativos); vale
        o primeiro do IMDb que achar fonte. É o que o agregador usa para pôr o
        catálogo da casa na lista de streams de um título de addon.
        """
        for item_id in ids:
            imdb = _IMDB_RE.fullmatch(item_id)
            found = self._imdb_streams(content_type, imdb) if imdb else []
            if found:
                return found
        return []

    def owned_titles(self, content_type: str, ids: Iterable[str]) -> set[str]:
        """Dos ids do IMDb pedidos, os de título que o catálogo da casa tem.

        É a mesma ponte de :meth:`bridged_streams` (ficha, chave e ano), só que
        para uma fileira inteira: as chaves saem de um mapa em memória.
        """
        if self.metadata_db is None or content_type not in {"movie", "series"}:
            return set()
        years = self.vod.title_years(content_type)
        owned: set[str] = set()
        for item_id in ids:
            imdb = _IMDB_RE.fullmatch(item_id)
            if imdb is None:
                continue
            sheets = self._imdb_keys(self.metadata_db, content_type, imdb.group(1))
            if any(
                _year_fits(own, sheet_year)
                for key, sheet_year in sheets.items()
                for own in years.get(key, ())
            ):
                owned.add(item_id)
        return owned

    def _imdb_streams(
        self, content_type: str, imdb: re.Match[str]
    ) -> list[dict[str, Any]]:
        """Streams do VOD para um id do IMDb (ficha de outro addon)."""
        if self.metadata_db is None or content_type not in {"movie", "series"}:
            return []
        sheets = self._imdb_keys(self.metadata_db, content_type, imdb.group(1))
        if content_type == "movie":
            return [
                _vod_stream(item)
                for key, year in sheets.items()
                for item in self.vod.titles_matching("movie", key)
                if _year_fits(item.get("year"), year)
            ]
        if imdb.group(2) is None:
            return []
        season, episode = int(imdb.group(2)), int(imdb.group(3))
        streams: list[dict[str, Any]] = []
        for key, year in sheets.items():
            for series in self.vod.titles_matching("series", key):
                if not _year_fits(series.get("year"), year):
                    continue
                found = self.vod.series_videos(str(series["id"]))
                streams.extend(
                    _vod_stream(item)
                    for item in (found or {"items": []})["items"]
                    if _same_episode(item, season, episode)
                )
        return streams


def _error(status: int, message: str) -> Response:
    return status, {"err": message}


def split_path(path: str) -> tuple[str, list[str]] | None:
    """``/addon/<token>/<recurso…>`` → ``(token, partes)``; outro caminho, ``None``.

    As partes voltam como vieram (com ``%xx``): o segmento de ``extra`` é uma
    query dentro do caminho e só pode ser decodificado depois de separado.
    """
    parts = path.strip("/").split("/")
    if len(parts) < 3 or parts[0] != "addon" or not parts[1]:
        return None
    return unquote(parts[1]), parts[2:]


def handle(export: CatalogExport, parts: list[str]) -> Response:
    """Responde um pedido do protocolo; ``parts`` vem de :func:`split_path`."""
    if parts == ["manifest.json"]:
        return HTTPStatus.OK, export.manifest()
    if not parts[-1].endswith(".json"):
        return _error(HTTPStatus.NOT_FOUND, "recurso desconhecido")
    parts = [*parts[:-1], parts[-1][: -len(".json")]]
    resource, args = parts[0], [unquote(part) for part in parts[1:3]]
    body: dict[str, Any] | None = None
    if resource == "catalog" and len(parts) in {3, 4}:
        extra = dict(parse_qsl(parts[3])) if len(parts) == 4 else {}
        body = export.catalog(args[0], args[1], extra)
    elif resource == "meta" and len(parts) == 3:
        body = export.meta(args[0], args[1])
    elif resource == "stream" and len(parts) == 3:
        body = export.streams(args[0], args[1])
    if body is None:
        return _error(HTTPStatus.NOT_FOUND, "não encontrado")
    return HTTPStatus.OK, body
