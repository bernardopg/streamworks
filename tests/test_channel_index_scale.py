"""CAT-06: índice no host com memória e carga sob controle.

O índice por bits precisa responder o mesmo que a varredura simples que ele
substituiu, e a loja antiga só pode entrar na memória quando alguém a usa.
Dados sintéticos.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
import tracemalloc
from collections import Counter
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest

import channel_index as ci
import control_room_server as crs

COUNTRIES = ("BR", "US", "AR", "PT", "")
SPORTS = ("Futebol", "Basquete", "Tênis")
BRANDS = ("ESPN", "GLOBO", "SBT", "CNN", "REDE X", "CANAL Y")


def _cards(count: int, seed: int = 7) -> list[ci.Card]:
    pick = random.Random(seed)
    cards = []
    for number in range(count):
        genre = pick.choice([slug for slug, _ in ci.GENRES])
        variants = [
            {
                "id": f"v{number}-{position}",
                "title": f"Canal {number}",
                "url": f"https://tv.test/{number}/{position}",
                "headers": {},
                "logo": "",
                "source": f"fonte-{pick.randrange(4)}",
                "tvg_id": f"canal{number}.br",
                "label": "HD",
                "country": pick.choice(COUNTRIES),
                "quality": pick.choice(ci.QUALITY_ORDER),
                "format": pick.choice(ci.FORMATS),
                "health": pick.choice([slug for slug, _ in ci.HEALTH]),
                "reason": "",
            }
            for position in range(pick.randint(0, 5))
        ]
        brand = pick.choice(BRANDS)
        cards.append(
            ci.Card(
                key=f"C{number}" + pick.choice(["", "", "@US", "@ZZ"]),
                name=f"{brand} {pick.randrange(count)}",
                brand=brand,
                genre=genre,
                sports=tuple(pick.sample(SPORTS, pick.randint(0, 2)))
                if genre == "esportes"
                else (),
                adult=pick.random() < 0.1,
                logo=pick.choice(["", "https://l.test/a.png"]),
                logo_candidates=[],
                variants=variants,
            )
        )
    return cards


def _naive(cards: list[ci.Card], filters: ci.Filters, sort: str = "name"):
    """A varredura que o índice por bits substituiu."""
    found = []
    for card in cards:
        own_brand = filters.brand & {card.brand, *card.sports}
        if (
            (filters.genre and card.genre not in filters.genre)
            or (filters.sport and not filters.sport & set(card.sports))
            or (filters.brand and not own_brand)
            or (filters.adult in ("0", "1") and card.adult != (filters.adult == "1"))
            or filters.query not in card.search
        ):
            continue
        variants = ci.matching_variants(card, filters)
        if variants:
            found.append((card, variants))
    if sort == "country":
        found.sort(key=lambda m: ci._country_order(m[1][0]["country"], filters))
    return found


def _naive_facets(cards: list[ci.Card], filters: ci.Filters) -> dict[str, Counter]:
    counts: dict[str, Counter] = {dim: Counter() for dim in ci.FACET_DIMS}
    for dim in ci.FACET_DIMS:
        for card, variants in _naive(cards, filters.without(dim)):
            values = {
                "genre": [card.genre],
                "sport": card.sports,
                "adult": ["1" if card.adult else "0"],
            }.get(dim) or (
                {v[dim] for v in variants} if dim in ci._VARIANT_DIMS else ()
            )
            counts[dim].update(values)
    return counts


def _random_filters(pick: random.Random) -> ci.Filters:
    def some(values, chance=0.3):
        if pick.random() > chance:
            return frozenset()
        return frozenset(pick.sample(list(values), pick.randint(1, 2)))

    return ci.Filters(
        genre=some(slug for slug, _ in ci.GENRES),
        sport=some(SPORTS, 0.15),
        brand=some((*BRANDS, *SPORTS, "desconhecida")),
        adult=pick.choice(["0", "0", "1", "all"]),
        country=some(COUNTRIES),
        quality=some(ci.QUALITY_ORDER),
        format=some((*ci.FORMATS, "inexistente")),
        health=pick.choice([ci.WORKING, frozenset(), frozenset({"falhou"})]),
        source=some([f"fonte-{n}" for n in range(4)], 0.2),
        query=pick.choice(["", "", "", "espn", "7"]),
    )


@pytest.mark.parametrize("seed", range(4))
def test_bits_answer_the_same_as_the_scan(seed: int) -> None:
    pick = random.Random(seed)
    base = ci.ChannelIndex(_cards(300, seed), {"run_id": "r"})
    allowed = {url for url in base.urls if pick.random() < 0.5}
    view = base.view(lambda _card, variant: variant["url"] in allowed)
    assert view.urls == allowed and base.urls != allowed
    for index in (base, view):
        for _ in range(40):
            filters = _random_filters(pick)
            sort = pick.choice(["name", "country"])
            offset, limit = pick.choice([0, 3]), pick.choice([0, 5, 1000])
            expected = _naive(index.cards, filters, sort)
            result = index.query(filters, offset=offset, limit=limit, sort=sort)
            assert result.total == len(expected)
            assert [
                (card.key, [v["id"] for v in variants])
                for card, variants in result.cards
            ] == [
                (card.key, [v["id"] for v in variants])
                for card, variants in expected[offset : offset + limit]
            ]
            facets = index.facets(filters)
            for dim, counts in _naive_facets(index.cards, filters).items():
                shown = {item["value"]: item["count"] for item in facets[dim]}
                if dim != "country":
                    counts.pop("", None)
                assert shown == dict(counts), dim


def test_view_looks_up_only_what_it_shows() -> None:
    cards = _cards(1)[:0]
    for key, country in (("GLOBO", "BR"), ("ESPN", "")):
        cards.append(
            ci.Card(
                key=key,
                name=key,
                brand=key,
                genre="abertos",
                sports=(),
                adult=False,
                logo="",
                logo_candidates=[],
                variants=[
                    {"id": f"{key}-{n}", "url": f"u{key}{n}", "country": country}
                    for n in range(2)
                ],
            )
        )
    index = ci.ChannelIndex(cards, {})
    view = index.view(lambda _card, variant: variant["url"] in {"uGLOBO1"})
    assert [c.key for c in view.cards] == ["GLOBO"]
    found = view.lookup("GLOBO")
    assert found is not None and [v["id"] for v in found.variants] == ["GLOBO-1"]
    # A fonte que ficou fora do recorte não abre o card, nem o card vazio.
    assert view.lookup("GLOBO-1") is not None
    assert view.lookup("GLOBO-0") is None
    assert view.lookup("ESPN") is None and view.lookup("ESPN@ZZ") is None
    assert index.lookup("ESPN@ZZ") is index.lookup("ESPN")
    assert view.has_url("uGLOBO1") and not view.has_url("uGLOBO0")
    # Recorte de recorte não devolve o que o primeiro tirou.
    assert view.view(lambda _card, _variant: True).urls == {"uGLOBO1"}


def test_variant_reads_like_the_dict_it_came_from() -> None:
    source = {
        "id": "a",
        "url": "u",
        "country": "BR",
        "copies": 3,
        "headers": {"A": "b"},
    }
    variant = ci.Variant(source)
    assert dict(variant) == source and variant == source
    assert len(variant) == 5 and "copies" in variant and "logo" not in variant
    assert variant.get("logo", "nenhum") == "nenhum"
    for missing in ("logo", "campo-novo"):
        with pytest.raises(KeyError):
            variant[missing]
    assert "'copies': 3" in repr(variant)
    assert json.loads(json.dumps({**variant})) == source


def test_index_stays_light_and_fast_at_production_size(tmp_path: Path) -> None:
    """Com um dict por fonte eram ~2,7 KB cada, e ~100 ms por consulta."""
    path = tmp_path / "index.db"
    ci.write(
        path,
        (
            {
                **{name: getattr(card, name) for name in card.__slots__},
                "variants": [dict(variant) for variant in card.variants],
            }
            for card in _cards(12_000)
        ),
        {"run_id": "r"},
    )
    tracemalloc.start()
    try:
        index = ci.load(path)
        used = tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()
    assert index is not None
    variants = sum(len(card.variants) for card in index.cards)
    assert used / variants < 1_100
    index.facets(ci.Filters())
    pick = random.Random(1)
    started = time.perf_counter()
    for _ in range(50):
        index.query(_random_filters(pick), with_facets=True, sort="country")
    # Folga de 5× sobre o medido: a varredura antiga levava mais de 5 s.
    assert time.perf_counter() - started < 2.5


# ── troca de run ───────────────────────────────────────────────────────────


def _write(path: Path, run_id: str, stamp: int) -> None:
    ci.write(path, [], {"run_id": run_id})
    os.utime(path, ns=(stamp, stamp))


def _wait_reload(holder: ci.IndexHolder) -> None:
    deadline = time.monotonic() + 10
    while holder.reloading and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not holder.reloading


def test_previous_index_answers_while_the_new_one_loads(tmp_path: Path) -> None:
    path = tmp_path / "index.db"
    _write(path, "run-1", 10**18)
    gate = threading.Event()
    gate.set()
    holder = ci.IndexHolder(
        lambda: path, on_load=lambda _index: gate.wait(10), background=True
    )
    first = holder.get()
    assert first is not None and first.run_id == "run-1"
    gate.clear()
    _write(path, "run-2", 2 * 10**18)
    assert holder.get() is first and holder.reloading
    assert holder.get() is first
    gate.set()
    _wait_reload(holder)
    second = holder.get()
    assert second is not None and second.run_id == "run-2"
    # Arquivo ilegível não deixa o índice velho no ar para sempre.
    path.write_bytes(b"lixo")
    holder.get()
    _wait_reload(holder)
    assert holder.get() is None


def test_previous_index_only_during_reload_of_published_package(
    tmp_path, monkeypatch
) -> None:
    pointer = tmp_path / "current.json"
    pointer.write_text('{"run_id":"run-2"}')
    monkeypatch.setattr(crs, "CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "SNAPSHOTS_DIR", tmp_path / "snapshots")
    gate = threading.Event()
    gate.set()
    holder = ci.IndexHolder(
        crs._channel_index_path, on_load=lambda _index: gate.wait(10), background=True
    )
    monkeypatch.setattr(crs, "_CHANNEL_INDEX", holder)
    ci.write(tmp_path / "channel_index.db", [], {"run_id": "run-1"})
    # Partida com pacote antigo e índice legado de outro run.
    assert crs._active_channel_index() is None
    pointer.write_text('{"run_id":"run-1"}')
    previous = crs._active_channel_index()
    assert previous.run_id == "run-1"
    derived = tmp_path / "snapshots/run-2/derived"
    derived.mkdir(parents=True)
    ci.write(derived / "channel_index.db", [], {"run_id": "run-2"})
    pointer.write_text('{"run_id":"run-2"}')
    gate.clear()
    try:
        assert crs._active_channel_index() is previous and holder.reloading
        pointer.write_text('{"run_id":"run-3"}')
        assert crs._active_channel_index() is None
    finally:
        gate.set()
        _wait_reload(holder)
    pointer.write_text('{"run_id":"run-2"}')
    assert crs._active_channel_index().run_id == "run-2"
    # Processo novo com pacote pronto: carrega direto do snapshot.
    monkeypatch.setattr(crs, "_CHANNEL_INDEX", ci.IndexHolder(crs._channel_index_path))
    assert crs._active_channel_index().run_id == "run-2"
    pointer.write_text('{"run_id":"run-3"}')
    assert crs._active_channel_index() is None


# ── loja antiga ────────────────────────────────────────────────────────────


@pytest.fixture
def playlist(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "snapshots" / "run-1" / "functional.m3u"
    path.parent.mkdir(parents=True)
    path.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="a.br" tvg-logo="https://l.test/a.png",Canal A\n'
        "https://tv.test/a\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(crs, "_active_playlist_path", lambda: path)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    return path


def _use_index(monkeypatch, cards: list[ci.Card]) -> ci.ChannelIndex:
    index = ci.ChannelIndex(cards, {"run_id": "run-1"})
    monkeypatch.setattr(crs, "_active_channel_index", lambda: index)
    return index


def test_index_screens_do_not_load_the_old_store(playlist, monkeypatch) -> None:
    index = _use_index(monkeypatch, _cards(20))
    store = crs.ChannelStore()
    crs._warm_catalog(store)
    assert store.published_run_id() == "run-1"
    assert store.logo_allowed("https://l.test/a.png")
    assert not store.logo_allowed("https://l.test/b.png")
    working = {
        v["tvg_id"]
        for c in index.cards
        for v in c.variants
        if v["health"] in ci.WORKING
    }
    assert crs._guide_channel_ids(store) == working
    assert store._loaded is False


def test_without_index_the_old_store_answers(playlist, monkeypatch) -> None:
    monkeypatch.setattr(crs, "_active_channel_index", lambda: None)
    store = crs.ChannelStore()
    crs._warm_catalog(store)
    assert store._loaded is True
    assert crs._guide_channel_ids(store) == {"a.br"}
    # Sem índice, a loja nunca sai da memória.
    store._used_at -= crs.STORE_IDLE_SECONDS + 1
    assert store.release_idle() is False and store._channels


def test_idle_store_leaves_the_memory_and_comes_back(playlist, monkeypatch) -> None:
    _use_index(monkeypatch, [])
    store = crs.ChannelStore()
    assert store.release_idle() is False
    assert store.get_channels()["total"] == 1
    assert store.release_idle() is False
    store._used_at -= crs.STORE_IDLE_SECONDS + 1
    assert store.release_idle() is True and store._channels == []
    assert store.get_channels()["total"] == 1


def test_mobile_catalog_is_built_in_another_process(playlist, monkeypatch) -> None:
    _use_index(monkeypatch, [])
    built: list[object] = []

    class Pool:
        error: Exception | None = None

        def __init__(self, **kwargs) -> None:
            assert kwargs["mp_context"].get_start_method() == "spawn"

        def __enter__(self):
            return self

        def __exit__(self, *_exc) -> None:
            return None

        def submit(self, body):
            if self.error is not None:
                raise self.error
            built.append(body)
            return type("F", (), {"result": lambda _s: body()})()

    monkeypatch.setattr(crs, "ProcessPoolExecutor", Pool)
    store = crs.ChannelStore()
    store.isolated = True
    generation = store.published_catalog_v2()
    assert generation is not None and generation["run_id"] == "run-1"
    assert built == [crs._isolated_catalog_v2]
    assert store._loaded is False
    # O processo filho morreu: o aparelho ainda recebe o catálogo.
    Pool.error = BrokenProcessPool("morto")
    fallback = crs.ChannelStore()
    fallback.isolated = True
    again = fallback.published_catalog_v2()
    assert again is not None and again["manifest"] == generation["manifest"]
    assert fallback._loaded is True


@pytest.mark.parametrize(
    ("attrs", "vod"),
    [
        ('tvg-type="movie"', True),
        ('group-title="Filmes On Demand"', True),
        ('iptv-group-raw="VOD | Ação"', True),
        ('group-title="Filmes"', False),
        ('tvg-type="live" group-title="Vodka TV"', False),
    ],
)
def test_vod_line_is_recognized_by_type_or_group(attrs: str, vod: bool) -> None:
    assert crs._is_vod_extinf(f"#EXTINF:-1 {attrs},HBO") is vod
