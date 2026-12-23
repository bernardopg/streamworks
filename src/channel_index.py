"""Índice único de canais: todas as URLs, com todos os classificadores.

Pedido de 2026-12-09: "quero todos os canais de volta, todas as URLs, numa
lista com todos os classificadores (país, qualidade, formato, categoria,
classificação, saúde) e, a partir dela, escolher na UI como em qualquer
streaming".

Até aqui o Hub só lia o ``functional.m3u``: das 247.137 URLs do
``normalized`` do run ``2057cb55``, 133.937 chegavam a ele, e o resto sumia.
Cada saída (Hub, Android, playlist por país) classificava de novo, do seu
jeito. Agora o índice é montado uma vez por run
(``channel_index_build.py``), guarda TODAS as URLs agrupadas em canais, e o
servidor só filtra: as abas da UI e as playlists exportadas são filtros
pré-aplicados.

Dimensões:

- do canal (card): ``genre`` (categoria), ``sport`` (modalidade), ``brand``
  (emissora), ``adult`` (classificação +18) e busca por nome;
- da URL (variante): ``country`` (edição), ``quality``, ``format``,
  ``health`` e ``source``. Um card entra quando ao menos uma variante passa
  nos filtros de variante; a resposta traz só as variantes que passaram, para
  o player não oferecer uma fonte morta quando a tela pediu as funcionais.

Este módulo não importa o ``control_room_server``: o servidor importa este.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import unicodedata
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import channel_families
import validation_outcome

SCHEMA_VERSION = 1
#: Respostas guardadas por índice (``ChannelIndex.memo``); passou disso, zera.
_MEMO_LIMIT = 128

#: Categorias (slug, rótulo), na ordem das abas.
GENRES: tuple[tuple[str, str], ...] = (
    ("abertos", "TV Aberta"),
    ("esportes", "Esportes"),
    ("noticias", "Notícias"),
    ("filmes", "Filmes"),
    ("series", "Séries"),
    ("infantil", "Infantil"),
    ("documentarios", "Documentários"),
    ("ciencia", "Ciência"),
    ("musica", "Música"),
    ("religiosos", "Religiosos"),
    ("entretenimento", "Entretenimento"),
    ("educacao", "Educação"),
    ("compras", "Compras"),
    ("radio", "Rádios"),
    ("outros", "Outros"),
)
GENRE_LABELS = dict(GENRES)

#: Saúde da URL, da melhor para a pior. "Funcionando" = ok + instável.
HEALTH: tuple[tuple[str, str], ...] = (
    ("ok", "Funcionando"),
    ("instavel", "Instável"),
    ("nao_testado", "Não testado"),
    ("descansando", "Descansando no cofre"),
    ("falhou", "Falhou"),
)
HEALTH_RANK = {slug: rank for rank, (slug, _) in enumerate(HEALTH)}
WORKING = validation_outcome.INDEX_WORKING
#: País da casa: suas seções abrem a ordem por país.
HOME_COUNTRY = "BR"
#: Sufixo de chave do card sem país que tem homônimo brasileiro ("ESPN@ZZ").
UNKNOWN_EDITION = "ZZ"

QUALITY_ORDER = ("4K", "FHD", "HD", "SD")
FORMATS = ("HLS", "TS", "DASH", "MP4", "RTMP", "RTSP", "Outro")

#: Abas antigas do Hub → filtros. Mantém favoritos e links salvos funcionando.
LEGACY_TABS: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "filmes-series": {"genre": ("filmes", "series")},
    "oficiais": {"genre": ("abertos",)},
    "portugues": {"country": ("BR", "PT")},
}

_VARIANT_DIMS = ("country", "quality", "format", "health", "source")
_CARD_DIMS = ("genre", "sport", "brand", "adult")
FACET_DIMS = ("genre", "country", "quality", "format", "health", "adult", "sport")


def fold(text: str) -> str:
    """Texto sem acento e em minúsculas, para busca e ordenação."""
    decomposed = unicodedata.normalize("NFKD", text)
    return decomposed.encode("ascii", "ignore").decode().casefold()


#: Nome de evento, campeonato ou pacote de jogos, não de emissora. Até
#: 2026-12-10 a lista "Emissoras" de Esportes trazia NHRA Championship Drag
#: Racing, NBA League Pass, Campeonato Paranaense, Brasileirão Série C e
#: "13:00 - Escócia x Belarus" entre ESPN e Premiere. Esses cards continuam na
#: busca e na modalidade; só saem da lista de emissoras.
_EVENT_BRAND_RE = re.compile(
    r"\b(?:campeonato|championship|copa|cup|liga|league|bundesliga|serie|"
    r"brasileirao|torneio|pass|jogos?|vs)\b"
    r"|\b\d{1,2}\s*[:h]\s*\d{2}\b"
    r"|\s[x×]\s"
)
#: Palavra de gênero sozinha não é emissora ("SPORT" juntava canais de cinco
#: países diferentes; "NEWS" e "CHANNEL", de Notícias e Entretenimento).
_GENERIC_BRANDS = frozenset(
    {
        "sport",
        "sports",
        "esporte",
        "esportes",
        "deporte",
        "deportes",
        "news",
        "noticias",
        "channel",
        "canal",
        "kanal",
        "tv",
    }
)


def is_event_brand(brand: str) -> bool:
    """A marca é nome de evento, campeonato, pacote ou palavra genérica?"""
    folded = fold(brand).strip()
    return folded in _GENERIC_BRANDS or bool(_EVENT_BRAND_RE.search(folded))


def network_brands(
    members: Iterable[tuple[str, Iterable[str], bool]],
    reference_brands: Iterable[str] = (),
) -> frozenset[str]:
    """Marcas que são emissoras de verdade (CAT-05).

    ``members`` traz, por card, ``(marca, países das variantes, tem logo)``.
    Entra a marca que é família do registro (``channel_families.json``); fora
    dele, a que não tem nome de evento e tem cards em mais de uma edição, ou
    logo próprio, ou casou com a base de referência (``reference_brands``,
    gravado pelo builder em ``meta``). Os eventos das listas brasileiras
    chegam sem logo e sem país; os pacotes FAST com logo caem pelo nome.
    """
    countries: dict[str, set[str]] = {}
    with_logo: set[str] = set()
    for brand, editions, has_logo in members:
        if not brand:
            continue
        countries.setdefault(brand, set()).update(c for c in editions if c)
        if has_logo:
            with_logo.add(brand)
    families = {family.brand for family in channel_families.registry().families}
    referenced = set(reference_brands)
    return frozenset(
        brand
        for brand, editions in countries.items()
        if brand in families
        or (
            not is_event_brand(brand)
            and (len(editions) > 1 or brand in with_logo or brand in referenced)
        )
    )


def released_key(key: str) -> str:
    """Chave que "ESPN@ZZ" usa sem homônimo brasileiro; vazia nas demais."""
    base, _, edition = key.rpartition("@")
    return base if edition == UNKNOWN_EDITION else ""


def natural_key(text: str) -> tuple[Any, ...]:
    """Ordem alfabética natural: "ESPN 2" antes de "ESPN 10".

    Nome sem letra latina (cirílico, chinês) vai depois do Z, em vez de
    abrir a lista: sem acento ele ficava vazio e ordenava antes do "A".
    """
    folded = fold(re.sub(r"^\d{3,5}\s+(?=\D)", "", text)).strip()
    latin = bool(re.search(r"[a-z0-9]", folded))
    parts = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"(\d+)", folded if latin else text.casefold())
        if part
    )
    return (0 if latin else 1, *parts)


@dataclass
class Card:
    key: str
    name: str
    brand: str
    genre: str
    sports: tuple[str, ...]
    adult: bool
    logo: str
    logo_candidates: list[str]
    variants: list[dict[str, Any]]
    search: str = ""
    order: tuple[Any, ...] = ()

    def __post_init__(self) -> None:
        # Sem o sufixo de país: a busca "us" acharia todo card "@US".
        base_key = self.key.partition("@")[0]
        self.search = fold(f"{self.name} {self.brand} {base_key}")
        self.order = natural_key(self.name)


@dataclass
class Filters:
    """Filtros de uma consulta; vazio = sem filtro naquela dimensão."""

    genre: frozenset[str] = frozenset()
    sport: frozenset[str] = frozenset()
    brand: frozenset[str] = frozenset()
    adult: str = "0"  # "0" livre, "1" só +18, "all" ambos
    country: frozenset[str] = frozenset()
    quality: frozenset[str] = frozenset()
    format: frozenset[str] = frozenset()
    health: frozenset[str] = WORKING
    source: frozenset[str] = frozenset()
    query: str = ""

    @staticmethod
    def _values(raw: str | None) -> frozenset[str]:
        return frozenset(
            item.strip() for item in (raw or "").split(",") if item.strip()
        )

    @classmethod
    def from_query(cls, params: Mapping[str, str]) -> Filters:
        """Filtros a partir da query string (``health=all`` mostra todas)."""
        health_raw = params.get("health", "")
        if health_raw in ("", "working"):
            health: frozenset[str] = WORKING
        elif health_raw == "all":
            health = frozenset()
        else:
            health = cls._values(health_raw)
        filters = cls(
            genre=cls._values(params.get("genre")),
            sport=cls._values(params.get("sport")),
            brand=cls._values(params.get("brand")),
            adult=params.get("adult", "0") or "0",
            country=frozenset(c.upper() for c in cls._values(params.get("country"))),
            quality=frozenset(q.upper() for q in cls._values(params.get("quality"))),
            format=cls._values(params.get("format")),
            health=health,
            source=cls._values(params.get("source")),
            query=fold(params.get("q", "").strip()),
        )
        tab = params.get("category", "")
        if tab in LEGACY_TABS:
            preset = LEGACY_TABS[tab]
            filters.genre = filters.genre or frozenset(preset.get("genre", ()))
            filters.country = filters.country or frozenset(preset.get("country", ()))
        elif tab in GENRE_LABELS and not filters.genre:
            filters.genre = frozenset({tab})
        return filters

    def without(self, dim: str) -> Filters:
        """Cópia sem a dimensão ``dim`` (contagem da faceta)."""
        clone = Filters(**self.__dict__)
        if dim == "adult":
            clone.adult = "all"
        elif dim == "health":
            clone.health = frozenset()
        else:
            setattr(clone, dim, frozenset())
        return clone


def _variant_ok(variant: Mapping[str, Any], filters: Filters) -> bool:
    if filters.health and variant["health"] not in filters.health:
        return False
    if filters.quality and variant["quality"] not in filters.quality:
        return False
    if filters.format and variant["format"] not in filters.format:
        return False
    if filters.source and variant["source"] not in filters.source:
        return False
    return True


def _card_ok(card: Card, filters: Filters) -> bool:
    if filters.genre and card.genre not in filters.genre:
        return False
    if filters.sport and not filters.sport.intersection(card.sports):
        return False
    # "brand" aceita emissora ou modalidade, como o filtro antigo da sidebar.
    if filters.brand and card.brand not in filters.brand:
        if not filters.brand.intersection(card.sports):
            return False
    if filters.adult == "0" and card.adult:
        return False
    if filters.adult == "1" and not card.adult:
        return False
    if filters.query and filters.query not in card.search:
        return False
    return True


def _matching_variants(card: Card, filters: Filters) -> list[dict[str, Any]]:
    variants = [v for v in card.variants if _variant_ok(v, filters)]
    if filters.country:
        # O país acha o card por qualquer edição; as edições pedidas vêm antes.
        if not any(v["country"] in filters.country for v in variants):
            return []
        variants.sort(key=lambda v: v["country"] not in filters.country)
    return variants


def matching_variants(card: Card, filters: Filters) -> list[dict[str, Any]]:
    """Fontes do card que passam nos filtros, como a grade as entrega.

    Vazio quando o card não entra na consulta. Com país pedido, o card entra
    por qualquer edição dele e as edições pedidas vêm antes; as outras
    continuam no card.
    """
    return _matching_variants(card, filters)


def _country_order(country: str, filters: Filters) -> tuple[int, str]:
    """Ordem das seções por país: pedidos, Brasil, demais por código, sem país.

    O Hub agrupa a página em seções contíguas por país; sem esta ordem, a
    ordem por nome espalha o mesmo país por várias seções.
    """
    if filters.country and country in filters.country:
        return (0, country)
    if not country:
        return (3, "")
    return (1 if country == HOME_COUNTRY else 2, country)


@dataclass
class QueryResult:
    total: int
    cards: list[tuple[Card, list[dict[str, Any]]]]
    facets: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


class ChannelIndex:
    """Índice carregado em memória a partir do SQLite do run."""

    def __init__(self, cards: list[Card], meta: Mapping[str, str]) -> None:
        self.cards = sorted(cards, key=lambda card: card.order)
        self.meta = dict(meta)
        self.urls = frozenset(v["url"] for card in cards for v in card.variants)
        self.by_variant_id = {
            str(v["id"]): (card, v) for card in cards for v in card.variants
        }
        #: Card por chave: favoritos e histórico pedem poucos cards por vez e
        #: não podem custar uma varredura do índice a cada pedido.
        self.by_key: dict[str, Card] = {}
        for card in cards:
            self.by_key.setdefault(card.key, card)
        self._facet_cache: dict[tuple[Any, ...], dict[str, list[dict[str, Any]]]] = {}
        self._facet_lock = threading.Lock()
        #: Assinatura do arquivo de onde veio (``IndexHolder``); entra no ETag.
        self.generation = ""
        self._memo: dict[Hashable, Any] = {}
        self._memo_lock = threading.Lock()
        try:
            reference = json.loads(self.meta.get("reference_brands") or "[]")
        except ValueError:
            reference = []
        self.networks = network_brands(
            (
                (
                    card.brand,
                    (v.get("country", "") for v in card.variants),
                    bool(card.logo),
                )
                for card in cards
            ),
            reference if isinstance(reference, list) else [],
        )

    @property
    def run_id(self) -> str:
        return self.meta.get("run_id", "")

    def has_url(self, url: str) -> bool:
        return url in self.urls

    def lookup(self, key: str) -> Card | None:
        """Card pela chave ou pelo id de uma de suas fontes.

        A chave é estável entre runs; o id da fonte (do favorito antigo e do
        histórico) muda quando a URL muda. A chave vence quando os dois casam.

        A chave sem sufixo nunca resolve para "@US": o favorito brasileiro
        abriria a transmissão americana quando a edição do Brasil saísse do ar.
        """
        card = self.by_key.get(key)
        if card is not None:
            return card
        found = self.by_variant_id.get(key)
        if found:
            return found[0]
        released = self.by_key.get(released_key(key))
        if released and not any(v.get("country") for v in released.variants):
            return released
        return None

    def memo(self, key: Hashable, compute: Callable[[], Any]) -> Any:
        """Resultado guardado enquanto este índice estiver em uso (AUD-18).

        O índice só muda com o run: a lista de categorias e as páginas mais
        pedidas não precisam varrer os cards de novo a cada troca de aba.
        """
        with self._memo_lock:
            if key in self._memo:
                return self._memo[key]
        value = compute()
        with self._memo_lock:
            if len(self._memo) >= _MEMO_LIMIT:
                self._memo.clear()
            self._memo[key] = value
        return value

    def query(
        self,
        filters: Filters,
        *,
        offset: int = 0,
        limit: int = 60,
        with_facets: bool = False,
        sort: str = "name",
    ) -> QueryResult:
        matched: list[tuple[Card, list[dict[str, Any]]]] = []
        for card in self.cards:
            if not _card_ok(card, filters):
                continue
            variants = _matching_variants(card, filters)
            if variants:
                matched.append((card, variants))
        if sort == "country":
            matched.sort(
                key=lambda item: _country_order(item[1][0]["country"], filters)
            )
        result = QueryResult(
            total=len(matched), cards=matched[offset : offset + max(0, limit)]
        )
        if with_facets:
            result.facets = self.facets(filters)
        return result

    def facets(self, filters: Filters) -> dict[str, list[dict[str, Any]]]:
        """Contagens das facetas, guardadas por combinação de filtros.

        Varrer os 135 mil cards custa ~1 s; a mesma tela pede as facetas de
        novo a cada troca de aba, e o índice só muda com o run.
        """
        key = tuple(
            sorted(
                (k, str(sorted(v)) if isinstance(v, frozenset) else v)
                for k, v in filters.__dict__.items()
            )
        )
        with self._facet_lock:
            cached = self._facet_cache.get(key)
        if cached is not None:
            return cached
        computed = self._compute_facets(filters)
        with self._facet_lock:
            if len(self._facet_cache) >= 256:
                self._facet_cache.clear()
            self._facet_cache[key] = computed
        return computed

    def _compute_facets(self, filters: Filters) -> dict[str, list[dict[str, Any]]]:
        """Contagem de cards por valor, cada dimensão ignorando o próprio filtro."""
        counters: dict[str, Counter[str]] = {dim: Counter() for dim in FACET_DIMS}
        brands: Counter[str] = Counter()
        relaxed = {dim: filters.without(dim) for dim in FACET_DIMS}
        relaxed_brand = filters.without("brand")
        for card in self.cards:
            for dim in FACET_DIMS:
                loose = relaxed[dim]
                if not _card_ok(card, loose):
                    continue
                variants = _matching_variants(card, loose)
                if not variants:
                    continue
                if dim in _VARIANT_DIMS:
                    counters[dim].update({str(v[dim]) for v in variants})
                elif dim == "genre":
                    counters[dim][card.genre] += 1
                elif dim == "adult":
                    counters[dim]["1" if card.adult else "0"] += 1
                elif dim == "sport":
                    counters[dim].update(card.sports)
            if _card_ok(card, relaxed_brand) and _matching_variants(
                card, relaxed_brand
            ):
                brands[card.brand] += 1
        ordered: dict[str, list[dict[str, Any]]] = {}
        orders: dict[str, tuple[str, ...]] = {
            "genre": tuple(slug for slug, _ in GENRES),
            "quality": QUALITY_ORDER,
            "format": FORMATS,
            "health": tuple(slug for slug, _ in HEALTH),
            "adult": ("0", "1"),
        }
        labels: dict[str, Mapping[str, str]] = {
            "genre": GENRE_LABELS,
            "health": dict(HEALTH),
            "adult": {"0": "Livre", "1": "+18"},
        }
        for dim, counter in counters.items():
            order = orders.get(dim)
            items = sorted(
                counter.items(),
                key=lambda kv: (
                    order.index(kv[0]) if order and kv[0] in order else 99,
                    -kv[1],
                    kv[0],
                ),
            )
            ordered[dim] = [
                {
                    "value": value,
                    "label": labels.get(dim, {}).get(value, value),
                    "count": n,
                }
                for value, n in items
                if value or dim == "country"
            ]
        ordered["brand"] = [
            {"value": brand, "label": brand, "count": n}
            for brand, n in brands.most_common()
            if brand in self.networks
        ][:80]
        return ordered


# ---------------------------------------------------------------------------
# Armazenamento (SQLite): uma linha por card, variantes em JSON.
# ---------------------------------------------------------------------------


def write(
    path: Path, cards: Iterable[Mapping[str, Any]], meta: Mapping[str, str]
) -> None:
    """Grava o índice de forma atômica (arquivo temporário + rename)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.unlink(missing_ok=True)
    connection = sqlite3.connect(tmp)
    try:
        connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute(
            "CREATE TABLE cards (key TEXT PRIMARY KEY, name TEXT, brand TEXT, "
            "genre TEXT, sports TEXT, adult INTEGER, logo TEXT, "
            "logo_candidates TEXT, variants TEXT)"
        )
        connection.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [*meta.items(), ("schema", str(SCHEMA_VERSION))],
        )
        connection.executemany(
            "INSERT INTO cards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    card["key"],
                    card["name"],
                    card["brand"],
                    card["genre"],
                    json.dumps(list(card["sports"]), ensure_ascii=False),
                    int(bool(card["adult"])),
                    card["logo"],
                    json.dumps(card["logo_candidates"], ensure_ascii=False),
                    json.dumps(
                        card["variants"], ensure_ascii=False, separators=(",", ":")
                    ),
                )
                for card in cards
            ),
        )
        connection.commit()
    finally:
        connection.close()
    tmp.replace(path)


def read_meta(path: Path) -> dict[str, str] | None:
    """Só os metadados do índice (run, data, contagens), sem carregar os cards."""
    if not path.is_file():
        return None
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        return {
            str(k): str(v) for k, v in connection.execute("SELECT key, value FROM meta")
        }
    except sqlite3.Error:
        return None
    finally:
        connection.close()


def load(path: Path) -> ChannelIndex | None:
    """Índice do arquivo, ou ``None`` se ausente ou de outro esquema."""
    if not path.is_file():
        return None
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        meta = {
            str(k): str(v) for k, v in connection.execute("SELECT key, value FROM meta")
        }
        if meta.get("schema") != str(SCHEMA_VERSION):
            return None
        cards = [
            Card(
                key=row[0],
                name=row[1],
                brand=row[2],
                genre=row[3],
                sports=tuple(json.loads(row[4])),
                adult=bool(row[5]),
                logo=row[6],
                logo_candidates=json.loads(row[7]),
                variants=json.loads(row[8]),
            )
            for row in connection.execute(
                "SELECT key, name, brand, genre, sports, adult, logo, "
                "logo_candidates, variants FROM cards"
            )
        ]
    except (sqlite3.Error, ValueError):
        return None
    finally:
        connection.close()
    return ChannelIndex(cards, meta)


class IndexHolder:
    """Índice em memória, recarregado quando o arquivo muda."""

    def __init__(
        self,
        path_fn: Any,
        on_load: Callable[[ChannelIndex], None] | None = None,
    ) -> None:
        self._path_fn = path_fn
        self._on_load = on_load
        self._lock = threading.Lock()
        self._signature: tuple[str, int] = ("", -1)
        self._index: ChannelIndex | None = None

    def get(self) -> ChannelIndex | None:
        path: Path = self._path_fn()
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            mtime = -1
        signature = (str(path), mtime)
        with self._lock:
            if signature != self._signature:
                self._index = load(path) if mtime >= 0 else None
                self._signature = signature
                if self._index is not None:
                    self._index.generation = str(mtime)
                    if self._on_load is not None:
                        self._on_load(self._index)
            return self._index
