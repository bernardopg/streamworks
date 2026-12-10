"""Catálogo de referência de canais (base pública do iptv-org).

Pesquisa de 2026-12-09 sobre o snapshot ``2057cb55``: dos 800 canais
brasileiros ativos da base do iptv-org, 562 apareciam nas nossas listas e 341
chegavam ao ``functional``. Mesmo esses ficavam mal classificados: 220
entradas de canais que só existem no Brasil (Telecine, HBO Family, Multishow,
Gloob, Megapix, GloboNews) chegavam sem país e de lista não brasileira, e por
isso saíam da playlist brasileira e do filtro de país.

A base traz, por canal: id (o ``tvg-id`` que as listas usam), nome, nomes
alternativos, país, categorias e a marcação de conteúdo adulto. A lista de
bloqueio (``blocklist.json``) acrescenta os canais retirados por conteúdo
adulto; os retirados por direito autoral ("dmca") não contam. Com isso cada entrada das nossas listas
ganha:

- país, quando o canal só existe num país ou o ``tvg-id`` o identifica;
- categorias, que viram prateleira quando nenhuma palavra-chave decidiu;
- a marcação de adulto, que tira o canal das prateleiras temáticas.

Quando o mesmo nome existe em vários países (HBO, AXN, Cinemax), vale a pista
de edição: país no título, país do catálogo, ou "Dublado", "Legendado" e
"(Opção N)", que são de listas brasileiras.

O cache segue o das logos do iptv-org (``iptv_logo.load_channel_logo_index``):
o pipeline o renova; o Hub só o lê e nunca faz rede no caminho da requisição.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CHANNELS_URL = "https://iptv-org.github.io/api/channels.json"
BLOCKLIST_URL = "https://iptv-org.github.io/api/blocklist.json"
# v2: ``blocked`` só com o motivo "nsfw" (a v1 incluía "dmca").
CACHE_SCHEMA = "iptv-org-channel-reference/v2"
CACHE_NAME = "iptv_org_channels.json"

#: Categoria da base → prateleira temática do Hub.
CATEGORY_SHELVES: tuple[tuple[str, str], ...] = (
    ("sports", "esportes"),
    ("news", "noticias"),
    ("movies", "filmes-series"),
    ("series", "filmes-series"),
    ("kids", "infantil"),
    ("animation", "infantil"),
    ("music", "musica"),
    ("religious", "religiosos"),
)

#: Pista de edição brasileira no título ou no grupo da lista.
_BRAZILIAN_HINT_RE = re.compile(
    r"\b(?:dublado|legendado|op[cç][aã]o\s*\d+)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class RefChannel:
    id: str
    name: str
    country: str
    categories: tuple[str, ...]
    nsfw: bool


@dataclass(frozen=True)
class Resolution:
    """O que a referência sabe da entrada; vazio quando nada casou."""

    channel: RefChannel | None = None
    country: str = ""
    categories: tuple[str, ...] = ()
    nsfw: bool = False

    @property
    def shelf(self) -> str:
        for category, shelf in CATEGORY_SHELVES:
            if category in self.categories:
                return shelf
        return ""


@dataclass
class ReferenceIndex:
    by_id: dict[str, RefChannel] = field(default_factory=dict)
    by_key: dict[str, tuple[RefChannel, ...]] = field(default_factory=dict)
    #: Chaves de nome de cada id, para conferir um ``tvg-id`` contra o título.
    keys_by_id: dict[str, frozenset[str]] = field(default_factory=dict)
    source: str = "unavailable"
    error: str = ""

    @property
    def entries(self) -> int:
        return len(self.by_id)

    def resolve(self, tvg_id: str, key: str, hints: Iterable[str] = ()) -> Resolution:
        """Resolve pelo ``tvg-id`` e depois pela chave do nome.

        ``hints`` são países candidatos em ordem de força (título, catálogo,
        pista de idioma); desempatam um nome que existe em vários países.
        """
        found = self.by_id.get(_id_key(tvg_id)) if tvg_id else None
        if found is not None and self._id_matches_name(found, key):
            return _resolution(found)
        candidates = self.by_key.get(key, ()) if key else ()
        if not candidates:
            return Resolution()
        countries = {item.country for item in candidates}
        if len(countries) == 1:
            return _resolution(candidates[0])
        for hint in hints:
            for item in candidates:
                if hint and item.country == hint:
                    return _resolution(item)
        # Vários países e nenhuma pista: o país fica em aberto, mas o gênero
        # vale quando todas as edições o compartilham (HBO é filme em todas).
        shared = set(candidates[0].categories)
        for item in candidates[1:]:
            shared &= set(item.categories)
        ordered = tuple(c for c in candidates[0].categories if c in shared)
        return Resolution(
            categories=ordered, nsfw=all(item.nsfw for item in candidates)
        )

    def _id_matches_name(self, channel: RefChannel, key: str) -> bool:
        """O ``tvg-id`` vale se o nome do canal de referência bate com o título.

        Listas copiam ``tvg-id`` de outro canal: o Cartoonito de uma fonte vinha
        com o id de um telejornal e ia para Notícias. Nome em outro alfabeto
        (chave sem letra latina) não dá para conferir e o id vale.
        """
        keys = self.keys_by_id.get(_id_key(channel.id))
        if not key or not keys or not re.search(r"[A-Z]", key):
            return True
        return any(
            min(len(known), len(key)) >= 3
            and (known.startswith(key) or key.startswith(known))
            for known in keys
        )


def _id_key(tvg_id: str) -> str:
    return tvg_id.split("@", 1)[0].strip().casefold()


def _resolution(channel: RefChannel) -> Resolution:
    return Resolution(channel, channel.country, channel.categories, channel.nsfw)


def language_country_hint(*texts: str) -> str:
    """``BR`` quando o título ou o grupo traz pista de lista brasileira."""
    return "BR" if any(_BRAZILIAN_HINT_RE.search(text or "") for text in texts) else ""


def build_index(
    records: Iterable[Mapping[str, object]],
    blocked: Iterable[str],
    key_fn: Callable[[str], str],
    *,
    source: str = "memory",
    error: str = "",
) -> ReferenceIndex:
    """Índice por id e por chave de nome (``key_fn``: nome → chave do card)."""
    blocked_ids = {_id_key(item) for item in blocked if item}
    index = ReferenceIndex(source=source, error=error)
    by_key: dict[str, dict[str, RefChannel]] = {}
    for record in records:
        raw_id = str(record.get("id") or "").strip()
        if not raw_id or record.get("closed"):
            continue
        raw_categories = record.get("categories")
        categories = tuple(
            str(item)
            for item in (raw_categories if isinstance(raw_categories, list) else [])
        )
        channel = RefChannel(
            id=raw_id,
            name=str(record.get("name") or raw_id),
            country=str(record.get("country") or "").upper(),
            categories=categories,
            # ``is_nsfw`` sozinho pega canal comum com madrugada adulta (Canal
            # Brasil, Retroclub); só vale junto da categoria "xxx".
            nsfw=(bool(record.get("is_nsfw")) and "xxx" in categories)
            or _id_key(raw_id) in blocked_ids,
        )
        index.by_id[_id_key(raw_id)] = channel
        raw_alt = record.get("alt_names")
        names = [channel.name, *(raw_alt if isinstance(raw_alt, list) else [])]
        name_keys = set()
        for name in names:
            key = key_fn(str(name))
            if key:
                by_key.setdefault(key, {})[channel.id] = channel
                name_keys.add(key)
        index.keys_by_id[_id_key(raw_id)] = frozenset(name_keys)
    index.by_key = {key: tuple(items.values()) for key, items in by_key.items()}
    return index


def read_cache(path: Path) -> dict[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("schema") != CACHE_SCHEMA:
        return None
    if not isinstance(payload.get("channels"), list):
        return None
    return payload


def _write_cache(path: Path, payload: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=True, separators=(",", ":"))
            handle.write("\n")
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _fetch_json(url: str, timeout: float) -> object:
    request = Request(url, headers={"User-Agent": "StreamWorks-channel-reference/1"})
    with urlopen(request, timeout=max(1.0, timeout)) as response:
        return json.loads(response.read().decode("utf-8"))


_KEPT_FIELDS = ("id", "name", "alt_names", "country", "categories", "is_nsfw", "closed")


def refresh_cache(
    path: Path, *, ttl_seconds: int = 86_400, timeout_seconds: float = 30
) -> str:
    """Renova o cache se venceu; devolve ``cache``, ``remote`` ou ``stale:<erro>``.

    Sem rede, o cache antigo continua valendo: a referência muda devagar e
    perdê-la custaria a classificação inteira.
    """
    cached = read_cache(path)
    now = int(time.time())
    if cached is not None:
        age = now - int(str(cached.get("fetched_at", 0) or 0))
        if 0 <= age <= ttl_seconds:
            return "cache"
    try:
        channels = _fetch_json(CHANNELS_URL, timeout_seconds)
        blocklist = _fetch_json(BLOCKLIST_URL, timeout_seconds)
        if not isinstance(channels, list) or not channels:
            raise ValueError("empty_channel_reference")
        payload: dict[str, object] = {
            "schema": CACHE_SCHEMA,
            "fetched_at": now,
            "channels": [
                {key: row.get(key) for key in _KEPT_FIELDS}
                for row in channels
                if isinstance(row, dict) and row.get("id")
            ],
            # Só o motivo "nsfw": a lista também traz pedidos de remoção por
            # direito autoral ("dmca"), e CazéTV e Canal Brasil estão lá por
            # isso, não por conteúdo adulto.
            "blocked": sorted(
                {
                    str(row.get("channel"))
                    for row in (blocklist if isinstance(blocklist, list) else [])
                    if isinstance(row, dict)
                    and row.get("channel")
                    and row.get("reason") == "nsfw"
                }
            ),
        }
        _write_cache(path, payload)
        return "remote"
    except HTTPError as exc:
        exc.close()
        error = f"HTTPError:{exc.code}"
    except (OSError, TypeError, ValueError) as exc:
        error = type(exc).__name__
    return f"stale:{error}" if cached is not None else f"unavailable:{error}"


def load_index(path: Path, key_fn: Callable[[str], str]) -> ReferenceIndex:
    """Índice a partir do cache em disco; vazio se não houver cache."""
    cached = read_cache(path)
    if cached is None:
        return ReferenceIndex(error="no_cache")
    channels = cached["channels"]
    blocked = cached.get("blocked")
    return build_index(
        channels if isinstance(channels, list) else [],
        blocked if isinstance(blocked, list) else [],
        key_fn,
        source="cache",
    )
