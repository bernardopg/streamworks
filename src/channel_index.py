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
import time
import unicodedata
from array import array
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from sys import intern
from typing import Any

import channel_families
import sports_events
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


class Variant(Mapping[str, Any]):
    """Uma fonte do card: lê como o dicionário do índice, ocupa bem menos.

    Com um ``dict`` por fonte, as 72 mil fontes do run de 24/12 custavam 186 MiB
    no host (CAT-06). Aqui os valores ficam em campos fixos, e os que se repetem
    (país, qualidade, rótulo) são um objeto só. Chave ausente na origem continua
    ausente; chave que não está em ``FIELDS`` fica em ``extra``.
    """

    FIELDS = (
        "id",
        "title",
        "url",
        "headers",
        "logo",
        "source",
        "tvg_id",
        "label",
        "country",
        "quality",
        "format",
        "health",
        "reason",
    )
    __slots__ = (*FIELDS, "extra")
    #: Poucos valores distintos no índice inteiro: um objeto por valor.
    _SHARED = frozenset(
        {"source", "label", "country", "quality", "format", "health", "reason"}
    )

    def __init__(self, values: Mapping[str, Any]) -> None:
        self.extra: dict[str, Any] | None = None
        for key, value in values.items():
            if key not in _VARIANT_FIELDS:
                self.extra = {**(self.extra or {}), key: value}
                continue
            if key in self._SHARED and type(value) is str:
                value = intern(value)
            setattr(self, key, value)

    def __getitem__(self, key: str) -> Any:
        if key in _VARIANT_FIELDS:
            try:
                return getattr(self, key)
            except AttributeError:
                raise KeyError(key) from None
        return (self.extra or {})[key]

    def __iter__(self) -> Iterator[str]:
        yield from (key for key in self.FIELDS if hasattr(self, key))
        yield from self.extra or ()

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __repr__(self) -> str:
        return f"Variant({dict(self)!r})"


_VARIANT_FIELDS = frozenset(Variant.FIELDS)


@dataclass(slots=True)
class Card:
    key: str
    name: str
    brand: str
    genre: str
    sports: tuple[str, ...]
    adult: bool
    logo: str
    logo_candidates: Sequence[str]
    variants: Sequence[Mapping[str, Any]]
    search: str = ""
    order: tuple[Any, ...] = ()

    def __post_init__(self) -> None:
        # Sem o sufixo de país: a busca "us" acharia todo card "@US".
        base_key = self.key.partition("@")[0]
        self.search = fold(f"{self.name} {self.brand} {base_key}")
        self.order = natural_key(self.name)
        self.variants = [
            v if isinstance(v, Variant) else Variant(v) for v in self.variants
        ]

    def with_variants(self, variants: Sequence[Mapping[str, Any]]) -> Card:
        """O mesmo card com parte das fontes, sem refazer a busca e a ordem."""
        if len(variants) == len(self.variants):
            return self
        clone = copy(self)
        clone.variants = variants
        return clone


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


def matching_variants(card: Card, filters: Filters) -> list[Mapping[str, Any]]:
    """Fontes do card que passam nos filtros, como a grade as entrega.

    Vazio quando o card não entra na consulta. Com país pedido, o card entra
    por qualquer edição dele e as edições pedidas vêm antes; as outras
    continuam no card.
    """
    variants = [
        v
        for v in card.variants
        if all(
            not wanted or v[dim] in wanted
            for dim, wanted in (
                ("health", filters.health),
                ("quality", filters.quality),
                ("format", filters.format),
                ("source", filters.source),
            )
        )
    ]
    if filters.country:
        if not any(v["country"] in filters.country for v in variants):
            return []
        variants.sort(key=lambda v: v["country"] not in filters.country)
    return variants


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


#: Card e as fontes dele que passaram nos filtros.
Match = tuple[Card, list[Mapping[str, Any]]]


@dataclass
class QueryResult:
    total: int
    cards: list[Match]
    facets: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


def _bits(positions: Iterable[int], width: int) -> int:
    """Inteiro com os bits ``positions`` acesos."""
    raw = bytearray(width // 8 + 1)
    for position in positions:
        raw[position >> 3] |= 1 << (position & 7)
    return int.from_bytes(raw, "little")


#: Atributos calculados sob demanda, próprios de cada recorte.
_DERIVED = ("cards", "urls", "networks")


class ChannelIndex:
    """Índice carregado em memória a partir do SQLite do run.

    Cada valor de filtro é um inteiro com um bit por fonte, na ordem dos cards,
    e um bit de guarda no fim de cada card. Filtrar é um ``&`` de inteiros de
    13 KB, e somar ``_low`` leva ao bit de guarda todo card com alguma fonte
    acesa: contar cards é contar guardas. Varrer os 31 mil cards custava ~0,5 s
    por consulta no host (CAT-06).
    """

    def __init__(self, cards: list[Card], meta: Mapping[str, str]) -> None:
        self._cards = sorted(cards, key=lambda card: card.order)
        self.meta = dict(meta)
        self._offsets = array("L")
        position = 0
        for card in self._cards:
            self._offsets.append(position)
            position += len(card.variants) + 1
        self._width = position
        guards = [
            offset + len(card.variants)
            for offset, card in zip(self._offsets, self._cards, strict=True)
        ]
        self._guard = _bits(guards, position)
        self._low = ((1 << position) - 1) ^ self._guard
        self._mask = self._low
        self._dims = self._dimension_bits()
        self._reset()

    def _reset(self) -> None:
        """Estado que é de cada índice e de cada recorte dele."""
        self._facet_cache: dict[tuple[Any, ...], dict[str, list[dict[str, Any]]]] = {}
        self._facet_lock = threading.Lock()
        #: Assinatura do arquivo de onde veio (``IndexHolder``); entra no ETag.
        self.generation = ""
        self._memo: dict[Hashable, Any] = {}
        self._memo_lock = threading.Lock()
        #: Último recorte sem eventos encerrados e quantos ele tirou.
        #: ``None`` é o próprio índice: guardá-lo aqui o prenderia num ciclo.
        self._ongoing: tuple[int, ChannelIndex | None] = (0, None)

    def _dimension_bits(self) -> dict[str, dict[str, int]]:
        positions: dict[str, dict[str, array[int]]] = {
            dim: {} for dim in (*_VARIANT_DIMS, "genre", "sport", "adult")
        }
        for offset, card in zip(self._offsets, self._cards, strict=True):
            own = range(offset, offset + len(card.variants))
            for dim, values in (
                ("genre", (card.genre,)),
                ("sport", card.sports),
                ("adult", ("1" if card.adult else "0",)),
            ):
                for value in values:
                    positions[dim].setdefault(value, array("L")).extend(own)
            for position, variant in zip(own, card.variants, strict=True):
                for dim in _VARIANT_DIMS:
                    value = str(variant.get(dim, ""))
                    positions[dim].setdefault(value, array("L")).append(position)
        return {
            dim: {value: _bits(found, self._width) for value, found in values.items()}
            for dim, values in positions.items()
        }

    def view(self, keep: Callable[[Card, Mapping[str, Any]], bool]) -> ChannelIndex:
        """Recorte com as fontes que ``keep`` aceita; os cards são os mesmos."""
        kept = array("L")
        for offset, card in zip(self._offsets, self._cards, strict=True):
            for position, variant in enumerate(card.variants, offset):
                if keep(card, variant):
                    kept.append(position)
        return self._masked(_bits(kept, self._width))

    def _masked(self, accepted: int) -> ChannelIndex:
        clone = copy(self)
        for name in _DERIVED:
            clone.__dict__.pop(name, None)
        clone._mask = self._mask & accepted
        clone._reset()
        return clone

    @cached_property
    def _event_ends(self) -> list[tuple[float, int]]:
        """``(fim, fonte)`` dos eventos de esporte com data no nome, por fim."""
        now = time.time()
        ends = []
        for offset, card in zip(self._offsets, self._cards, strict=True):
            if card.genre != "esportes" and not card.sports:
                continue
            for position, variant in enumerate(card.variants, offset):
                end = sports_events.event_end(
                    str(variant.get("title") or card.name),
                    country=str(variant.get("country", "")),
                    now=now,
                )
                if end is not None:
                    ends.append((end, position))
        return sorted(ends)

    def ongoing(self, now: float) -> ChannelIndex:
        """Recorte sem as fontes de eventos que já terminaram (CAT-10).

        As rotas contam e listam por ele, então o número da categoria e a lista
        saem do mesmo conjunto. Só o último recorte fica guardado: cada um leva
        as próprias respostas, e o conjunto só cresce até o próximo run.
        """
        ended = bisect_right(self._event_ends, now, key=lambda event: event[0])
        with self._memo_lock:
            count, view = self._ongoing
        if count == ended:
            return view or self
        gone = _bits(
            (position for _, position in self._event_ends[:ended]), self._width
        )
        view = None
        if gone & self._mask:
            view = self._masked(self._low & ~gone)
            view.generation = f"{self.generation}-e{ended}"
            # Evento não é emissora: a lista delas não muda, e refazê-la
            # varreria todos os cards.
            view.__dict__["networks"] = self.networks
        with self._memo_lock:
            self._ongoing = (ended, view)
        return view or self

    @cached_property
    def cards(self) -> list[Card]:
        """Cards do índice; num recorte, só os que têm fonte, com as fontes dele."""
        if self._mask == self._low:
            return self._cards
        return [
            self._cards[number].with_variants(self._variants(number, self._mask))
            for number in self._numbers(self._with_any(self._mask))
        ]

    @cached_property
    def urls(self) -> frozenset[str]:
        return frozenset(v["url"] for card in self.cards for v in card.variants)

    @cached_property
    def by_key(self) -> dict[str, int]:
        """Posição do card por chave: favoritos e histórico pedem poucos por vez."""
        found: dict[str, int] = {}
        for number, card in enumerate(self._cards):
            found.setdefault(card.key, number)
        return found

    @cached_property
    def _by_variant_id(self) -> dict[str, int]:
        return {
            str(v["id"]): number
            for number, card in enumerate(self._cards)
            for v in card.variants
        }

    @cached_property
    def networks(self) -> frozenset[str]:
        """Marcas da lista de emissoras (``network_brands``)."""
        try:
            reference = json.loads(self.meta.get("reference_brands") or "[]")
        except ValueError:
            reference = []
        return network_brands(
            (
                (
                    card.brand,
                    (v.get("country", "") for v in card.variants),
                    bool(card.logo),
                )
                for card in self.cards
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
        card = self._own(self.by_key.get(key))
        if card is not None:
            return card
        card = self._own(self._by_variant_id.get(key))
        if card is not None and any(str(v["id"]) == key for v in card.variants):
            return card
        released = self._own(self.by_key.get(released_key(key)))
        if released and not any(v.get("country") for v in released.variants):
            return released
        return None

    def _own(self, number: int | None) -> Card | None:
        if number is None:
            return None
        variants = self._variants(number, self._mask)
        card = self._cards[number]
        if not variants and card.variants:
            return None
        return card.with_variants(variants)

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

    # ── bits ────────────────────────────────────────────────────────────────

    def _any_of(self, dim: str, values: Iterable[str]) -> int:
        """Fontes com algum dos valores."""
        known = self._dims[dim]
        found = 0
        for value in values:
            found |= known.get(value, 0)
        return found

    def _cards_where(self, test: Callable[[Card], bool]) -> int:
        """Todas as fontes dos cards que passam em ``test``."""
        found = array("L")
        for offset, card in zip(self._offsets, self._cards, strict=True):
            if test(card):
                found.extend(range(offset, offset + len(card.variants)))
        return _bits(found, self._width)

    def _matching(self, filters: Filters) -> dict[str, int]:
        """Fontes aceitas por cada filtro ativo, menos o de país."""
        active: dict[str, int] = {}
        for dim in ("health", "quality", "format", "source", "genre", "sport"):
            values = getattr(filters, dim)
            if values:
                active[dim] = self._any_of(dim, values)
        if filters.adult in ("0", "1"):
            active["adult"] = self._any_of("adult", (filters.adult,))
        if wanted := filters.brand:
            # "brand" aceita emissora ou modalidade, como o filtro antigo da
            # sidebar.
            active["brand"] = self._any_of("sport", wanted) | self._cards_where(
                lambda card: card.brand in wanted
            )
        if query := filters.query:
            active["query"] = self._cards_where(lambda card: query in card.search)
        return active

    def _intersection(self, active: Mapping[str, int], without: str = "") -> int:
        found = self._mask
        for dim, accepted in active.items():
            if dim != without:
                found &= accepted
        return found

    def _with_any(self, variants: int) -> int:
        """Guardas dos cards com pelo menos uma das fontes."""
        return (variants + self._low) & self._guard

    def _numbers(self, guards: int) -> list[int]:
        """Posição, em ``_cards``, de cada guarda acesa."""
        if not guards:
            return []
        flags = f"{guards:0{self._width}b}"[::-1]
        ends = (match.start() for match in re.finditer("1", flags))
        return [bisect_right(self._offsets, end) - 1 for end in ends]

    def _variants(self, number: int, accepted: int) -> list[Mapping[str, Any]]:
        variants = self._cards[number].variants
        own = (accepted >> self._offsets[number]) & ((1 << len(variants)) - 1)
        return [v for position, v in enumerate(variants) if own >> position & 1]

    def _sections(self, variants: int, filters: Filters) -> Iterator[int]:
        """Guardas de cada seção de país, na ordem de ``_country_order``.

        O país do card é o da primeira fonte que ele mostra: com ``_guard``
        aceso, subtrair o primeiro bit de cada card isola a primeira acesa.
        """
        if filters.country:
            variants &= self._any_of("country", filters.country)
        first_bits = ((self._guard << 1) | 1) & self._low
        first = variants & ~((variants | self._guard) - first_bits)
        countries = self._dims["country"]
        for country in sorted(countries, key=lambda c: _country_order(c, filters)):
            yield self._with_any(first & countries[country])

    def query(
        self,
        filters: Filters,
        *,
        offset: int = 0,
        limit: int = 60,
        with_facets: bool = False,
        sort: str = "name",
    ) -> QueryResult:
        accepted = self._intersection(self._matching(filters))
        # O país acha o card por qualquer edição; as edições pedidas vêm antes.
        guards = self._with_any(
            accepted & self._any_of("country", filters.country)
            if filters.country
            else accepted
        )
        end = offset + max(0, limit)
        numbers: list[int] = []
        if end > offset:
            for section in (
                self._sections(accepted, filters) if sort == "country" else (guards,)
            ):
                numbers += self._numbers(section)
                if len(numbers) >= end:
                    break
        page = []
        for number in numbers[offset:end]:
            variants = self._variants(number, accepted)
            if filters.country:
                variants.sort(key=lambda v: v["country"] not in filters.country)
            page.append((self._cards[number], variants))
        result = QueryResult(total=guards.bit_count(), cards=page)
        if with_facets:
            result.facets = self.facets(filters)
        return result

    def facets(self, filters: Filters) -> dict[str, list[dict[str, Any]]]:
        """Contagens das facetas, guardadas por combinação de filtros.

        A mesma tela pede as facetas de novo a cada troca de aba, e o índice só
        muda com o run.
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
        active = self._matching(filters)
        wanted = (
            self._any_of("country", filters.country) if filters.country else self._mask
        )
        counters: dict[str, dict[str, int]] = {}
        for dim in FACET_DIMS:
            accepted = self._intersection(active, dim)
            guards = self._with_any(accepted if dim == "country" else accepted & wanted)
            counters[dim] = {
                value: count
                for value, bits in self._dims[dim].items()
                if (count := (self._with_any(accepted & bits) & guards).bit_count())
            }
        brands = Counter(
            self._cards[number].brand
            for number in self._numbers(
                self._with_any(self._intersection(active, "brand") & wanted)
            )
        )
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
    """Índice em memória, recarregado quando o arquivo muda.

    Com ``background``, o índice anterior continua respondendo enquanto o novo
    carrega: no host a carga leva segundos, e todo pedido esperava por ela.
    """

    def __init__(
        self,
        path_fn: Any,
        on_load: Callable[[ChannelIndex], None] | None = None,
        *,
        background: bool = False,
    ) -> None:
        self._path_fn = path_fn
        self._on_load = on_load
        self._background = background
        self._lock = threading.Lock()
        self._signature: tuple[str, int] = ("", -1)
        self._index: ChannelIndex | None = None
        #: Carga em curso, com o índice anterior ainda respondendo.
        self.reloading = False
        self.loading_path: Path | None = None

    def get(self) -> ChannelIndex | None:
        path: Path = self._path_fn()
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            mtime = -1
        signature = (str(path), mtime)
        with self._lock:
            if signature != self._signature and not self.reloading:
                if self._background and self._index is not None and mtime >= 0:
                    self.loading_path = path
                    self.reloading = True
                    threading.Thread(
                        target=self._reload, args=(path, signature), daemon=True
                    ).start()
                else:
                    self._index = self._load(path, mtime)
                    self._signature = signature
            return self._index

    def _load(self, path: Path, mtime: int) -> ChannelIndex | None:
        index = load(path) if mtime >= 0 else None
        if index is not None:
            index.generation = str(mtime)
            if self._on_load is not None:
                self._on_load(index)
        return index

    def _reload(self, path: Path, signature: tuple[str, int]) -> None:
        index: ChannelIndex | None = None
        try:
            index = self._load(path, signature[1])
        finally:
            with self._lock:
                self._index = index
                self._signature = signature
                self.loading_path = None
                self.reloading = False
