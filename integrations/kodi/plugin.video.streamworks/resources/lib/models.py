"""Reduz as respostas da API ao que o addon usa, sem confiar no formato.

As funções que alimentam listas (``*_list``, ``*_page``) não devolvem URL de
stream nem cabeçalho: o resultado delas vai para o cache em disco. As fontes
saem só de :func:`group_sources` e :func:`item_sources`, na hora de tocar.
"""

import re
from urllib.parse import urlsplit

TMDB_IMAGE = "https://image.tmdb.org/t/p/"
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_EDITION_RE = re.compile(r"(.+)@([A-Z]{2,5})")
#: Mesmo país padrão das chaves do servidor (``apps/hub/.../lib/groups.ts``).
_HOME = "BR"
_UNKNOWN_EDITION = "ZZ"
_GUIDE_IDS_PER_CHANNEL = 3


class Source:
    """Uma fonte tocável. O ``repr`` não mostra a URL, que traz credencial."""

    def __init__(self, url, headers=None, media="", title=""):
        self.url = url
        self.title = title
        self.headers = headers or {}
        self.media = media

    def __repr__(self):
        return "<Source %s>" % (self.media or "?")


def text(value, limit=300):
    if not isinstance(value, str):
        return ""
    return _CONTROL_RE.sub(" ", value).strip()[:limit]


def number(value, default=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        return int(value)
    except (ValueError, OverflowError):  # NaN e infinito
        return default


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return (
        [row for row in value if isinstance(row, dict)]
        if isinstance(value, list)
        else []
    )


def image(value):
    """URL de imagem que o Kodi pode abrir, ou vazio.

    O Kodi aceita caminho local e ``plugin://`` em arte; daqui só sai HTTP.
    """
    url = text(value, 2048)
    if "|" in url or " " in url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    return url if parts.scheme in ("http", "https") and parts.netloc else ""


def _tmdb(path, size):
    name = text(path)
    return TMDB_IMAGE + size + name if re.fullmatch(r"/[\w.-]+", name) else ""


# --- Ao vivo -----------------------------------------------------------------


def category_list(payload):
    return [
        {
            "slug": text(row.get("slug")),
            "title": text(row.get("title")) or text(row.get("slug")),
            "count": number(row.get("count")),
        }
        for row in _rows(payload.get("categories"))
        if text(row.get("slug"))
    ]


def _variants(group):
    variants = _rows(group.get("variants"))
    return variants or _rows([group.get("primary")])


def _channel(group):
    variants = _variants(group)
    guide_ids = dict.fromkeys(text(row.get("tvg_id")) for row in variants)
    return {
        "key": text(group.get("key")),
        "name": text(group.get("display_name")) or text(group.get("key")),
        "logo": image(group.get("logo")),
        "quality": text(group.get("quality"), 20),
        "country": text(group.get("country"), 8).upper(),
        "ids": [text(row.get("id")) for row in variants],
        "guide_ids": [item for item in guide_ids if item and "," not in item][
            :_GUIDE_IDS_PER_CHANNEL
        ],
    }


def channel_page(payload):
    items = [_channel(group) for group in _rows(payload.get("groups"))]
    return {
        "total": number(payload.get("total")),
        "items": [item for item in items if item["key"]],
    }


def channel_lookup(payload):
    """``{chave pedida: canal}`` de ``/api/channel-groups/lookup``."""
    groups = _dict(payload.get("groups"))
    return {key: _channel(row) for key, row in groups.items() if isinstance(row, dict)}


def guide_now(payload):
    result = {}
    for key, entry in _dict(payload.get("guide")).items():
        shows = {}
        for slot in ("now", "next"):
            show = _dict(_dict(entry).get(slot))
            if text(show.get("title")):
                shows[slot] = {
                    "title": text(show.get("title")),
                    "start": number(show.get("start")),
                    "stop": number(show.get("stop")),
                }
        if shows:
            result[key] = shows
    return result


# --- Cinema ------------------------------------------------------------------


def _title(row):
    meta = _dict(row.get("meta"))
    genres = meta.get("genres") if isinstance(meta.get("genres"), list) else []
    vote = meta.get("vote")
    return {
        "id": text(row.get("id")),
        "name": text(row.get("title")) or text(meta.get("title")),
        "year": number(row.get("year")) or number(meta.get("year")),
        "plot": text(meta.get("overview"), 4000),
        "genres": [text(genre) for genre in genres if text(genre)],
        "rating": float(vote) if isinstance(vote, (int, float)) else 0.0,
        "minutes": number(meta.get("runtime")),
        "poster": _tmdb(meta.get("poster_path"), "w500") or image(row.get("logo")),
        "fanart": _tmdb(meta.get("backdrop_path"), "w1280"),
    }


def title_page(payload):
    items = [_title(row) for row in _rows(payload.get("items"))]
    return {
        "available": payload.get("available") is not False,
        "total": number(payload.get("total")),
        "items": [item for item in items if item["id"]],
    }


def genre_list(payload, kind):
    """Gêneros de ``movies`` ou ``series`` em ``/api/vod/summary``."""
    rows = _dict(payload.get("genres_by")).get(kind)
    return [
        {"value": text(row.get("value")), "count": number(row.get("count"))}
        for row in _rows(rows)
        if text(row.get("value"))
    ]


def episode_page(payload):
    series = _dict(payload.get("series"))
    items = []
    for row in _rows(payload.get("items")):
        if text(row.get("id")):
            name = text(row.get("episode_title")) or text(row.get("title"))
            items.append(
                {
                    "id": text(row.get("id")),
                    "name": name,
                    "season": number(row.get("season"), 1),
                    "episode": number(row.get("episode")),
                }
            )
    return {
        "series": _title(series),
        "seasons": [
            {
                "season": number(row.get("season"), 1),
                "count": number(row.get("episode_count")),
            }
            for row in _rows(payload.get("seasons"))
        ],
        "items": items,
    }


# --- Favoritos ---------------------------------------------------------------


def _catalog_id(value):
    """O Android até a 1.26 gravava ``vod:vod_…``; o catálogo usa ``vod_…``."""
    key = text(value)
    return key[4:] if key.startswith("vod:vod_") else key


def _lookup_keys(key, channel):
    """Chaves que podem achar o favorito, como ``favoriteKeys`` no Hub."""
    edition = _EDITION_RE.fullmatch(key)
    if edition:
        return [key, edition.group(1)]
    if key == channel.get("id"):
        return [key]
    country = _country(channel)
    if not country:
        country = _UNKNOWN_EDITION if channel.get("country") == "" else _HOME
    return [key] if country == _HOME else [key, "%s@%s" % (key, country)]


def _country(channel):
    if isinstance(channel.get("country"), str):
        return text(channel["country"], 8).upper()
    return text(_dict(channel.get("catalog")).get("country"), 8).upper()


def favorite_list(payload):
    """Favoritos e "Minha lista" do documento de ``/api/preferences``."""
    document = _dict(payload.get("preferences"))
    result, seen = [], set()
    for entry in _rows(document.get("favorites")):
        channel = _dict(entry.get("channel"))
        key = _catalog_id(entry.get("key"))
        if not key or key in seen:
            continue
        seen.add(key)
        kind = "movie" if key.startswith("vod_") else "channel"
        result.append(
            {
                "kind": kind,
                "id": key,
                "name": text(channel.get("title")) or key,
                "poster": image(channel.get("logo")),
                "keys": _lookup_keys(key, channel) if kind == "channel" else [],
                "country": _country(channel),
                "strict": bool(_country(channel) or channel.get("country") == ""),
                "source_id": text(channel.get("id")),
            }
        )
    for entry in _rows(_dict(document.get("workspace")).get("saved")):
        item = _title(_dict(entry.get("item")))
        # ``addon`` aponta para um catálogo que este cliente não abre.
        if entry.get("kind") not in ("movie", "series") or not item["id"]:
            continue
        if item["id"] not in seen:
            seen.add(item["id"])
            result.append({**item, "kind": entry["kind"]})
    return result


def resolve_favorite(favorite, found):
    """Canal atual do favorito, ou ``None`` se a edição dele saiu do catálogo.

    Mesma regra de ``resolveFavorite`` no Hub: o favorito brasileiro nunca vira
    em silêncio o canal homônimo de outro país.
    """
    editions = [found[key] for key in favorite["keys"] if key in found]
    edition = _EDITION_RE.fullmatch(favorite["id"])
    if edition or favorite["strict"]:
        wanted = edition.group(2) if edition else favorite["country"]
        wanted = "" if wanted == _UNKNOWN_EDITION else wanted
        editions = [item for item in editions if item["country"] == wanted]
    known = {favorite["id"], favorite["source_id"]}
    for item in editions:
        if known.intersection(item["ids"]):
            return item
    for item in editions:
        if item["key"] == favorite["id"]:
            return item
    return editions[0] if len({item["key"] for item in editions}) == 1 else None


# --- Fontes (nunca vão para o cache) -----------------------------------------


def _source(row, title=""):
    headers = {
        name: value
        for name, value in _dict(row.get("headers")).items()
        if isinstance(name, str) and isinstance(value, str)
    }
    url = row.get("url")
    return Source(
        url if isinstance(url, str) else "",
        headers,
        text(row.get("format"), 10),
        title or text(row.get("title")),
    )


def _unique(sources):
    seen = {}
    for source in sources:
        if source.url:
            seen.setdefault(source.url, source)
    return list(seen.values())


def group_sources(payload, key):
    """Fontes do canal ``key`` na resposta crua de ``lookup``."""
    group = _dict(_dict(payload.get("groups")).get(key))
    name = text(group.get("display_name"))
    return _unique(_source(row, name) for row in _variants(group))


def favorite_sources(payload, key):
    """Cópia guardada no favorito, para o canal que saiu do catálogo."""
    entries = _rows(_dict(payload.get("preferences")).get("favorites"))
    return _unique(
        _source(_dict(entry.get("channel")))
        for entry in entries
        if _catalog_id(entry.get("key")) == key
    )


def item_sources(payload):
    """Fontes de um filme ou episódio em ``/api/vod/sources``."""
    return _unique(_source(row) for row in _rows(payload.get("items")))
