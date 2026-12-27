"""Índice único de canais: consulta, armazenamento, construção e rotas."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

import channel_index as ci
import channel_index_build as builder
import channel_reference
import control_room_server as crs


def _variant(vid, *, country="BR", quality="HD", fmt="HLS", health="ok", source="br-a"):
    return {
        "id": vid,
        "title": vid,
        "url": f"https://tv.test/{vid}",
        "headers": {"User-Agent": "UA"},
        "logo": "",
        "source": source,
        "tvg_id": f"{vid}.br",
        "label": f"{quality} · {source}",
        "country": country,
        "quality": quality,
        "format": fmt,
        "health": health,
        "reason": "",
    }


def _cards() -> list[dict]:
    return [
        {
            "key": "ESPN2",
            "name": "ESPN 2",
            "brand": "ESPN",
            "genre": "esportes",
            "sports": [],
            "adult": False,
            "logo": "https://l.test/espn2.png",
            "logo_candidates": ["https://l.test/espn2.png"],
            "variants": [
                _variant("e2-br", quality="FHD"),
                _variant("e2-ar", country="AR", health="falhou", fmt="TS"),
            ],
        },
        {
            "key": "ESPN10",
            "name": "ESPN 10",
            "brand": "ESPN",
            "genre": "esportes",
            "sports": ["Futebol"],
            "adult": False,
            "logo": "",
            "logo_candidates": [],
            "variants": [_variant("e10", health="descansando")],
        },
        {
            "key": "TELECINE",
            "name": "Telecine",
            "brand": "TELECINE",
            "genre": "filmes",
            "sports": [],
            "adult": False,
            "logo": "",
            "logo_candidates": [],
            "variants": [_variant("tc", quality="4K", health="instavel")],
        },
        {
            "key": "XXX",
            "name": "Canal Quente",
            "brand": "XXX",
            "genre": "entretenimento",
            "sports": [],
            "adult": True,
            "logo": "",
            "logo_candidates": [],
            "variants": [_variant("x")],
        },
        {
            "key": "CCTV",
            "name": "大象资讯台",
            "brand": "CCTV",
            "genre": "noticias",
            "sports": [],
            "adult": False,
            "logo": "",
            "logo_candidates": [],
            "variants": [_variant("c", country="CN")],
        },
    ]


@pytest.fixture
def index(tmp_path: Path) -> ci.ChannelIndex:
    path = tmp_path / "index.db"
    ci.write(path, _cards(), {"run_id": "run-1"})
    loaded = ci.load(path)
    assert loaded is not None
    return loaded


def _names(result: ci.QueryResult) -> list[str]:
    return [card.name for card, _ in result.cards]


def test_default_shows_working_free_channels_by_name(index) -> None:
    result = index.query(ci.Filters.from_query({}))
    # Funcionando e livre; ESPN 10 descansa e o adulto fica de fora; o nome
    # chinês vai depois do Z.
    assert _names(result) == ["ESPN 2", "Telecine", "大象资讯台"]
    espn = result.cards[0][1]
    assert [v["id"] for v in espn] == ["e2-br"]
    assert index.run_id == "run-1"
    assert index.has_url("https://tv.test/e10")


def test_filters_by_every_dimension(index) -> None:
    def names(**params: str) -> list[str]:
        return _names(index.query(ci.Filters.from_query(params)))

    assert names(health="all", category="esportes") == ["ESPN 2", "ESPN 10"]
    assert names(health="descansando") == ["ESPN 10"]
    assert names(quality="4k") == ["Telecine"]
    assert names(format="TS", health="all") == ["ESPN 2"]
    assert names(adult="1") == ["Canal Quente"]
    assert names(adult="all") == ["Canal Quente", "ESPN 2", "Telecine", "大象资讯台"]
    assert names(sport="Futebol", health="all") == ["ESPN 10"]
    assert names(brand="Futebol", health="all") == ["ESPN 10"]
    assert names(q="telecine") == ["Telecine"]
    assert names(category="filmes-series") == ["Telecine"]
    assert names(category="portugues") == ["ESPN 2", "Telecine"]
    assert names(source="br-a", genre="noticias") == ["大象资讯台"]
    # País acha o card por qualquer edição e põe a pedida na frente.
    found = index.query(ci.Filters.from_query({"country": "ar", "health": "all"}))
    assert _names(found) == ["ESPN 2"]
    assert found.cards[0][1][0]["country"] == "AR"
    by_country = index.query(
        ci.Filters.from_query({"country": "BR", "health": "all"}), sort="country"
    )
    # Só canais com edição brasileira; a ordem por nome se mantém.
    assert _names(by_country) == ["ESPN 2", "ESPN 10", "Telecine"]


def test_country_sort_groups_home_country_first_and_unknown_last(index) -> None:
    """O Hub monta seções contíguas por país: a página tem de vir agrupada."""
    result = index.query(
        ci.Filters.from_query({"health": "all", "adult": "all"}), sort="country"
    )
    countries = [variants[0]["country"] for _, variants in result.cards]
    assert countries[0] == "BR"
    assert countries == sorted(countries, key=lambda c: (c != "BR", not c, c))
    by_name = index.query(ci.Filters.from_query({"health": "all", "adult": "all"}))
    assert {c.key for c, _ in by_name.cards} == {c.key for c, _ in result.cards}


def test_facets_count_cards_ignoring_their_own_filter(index) -> None:
    facets = index.facets(ci.Filters.from_query({"category": "esportes"}))
    health = {item["value"]: item["count"] for item in facets["health"]}
    assert health == {"ok": 1, "descansando": 1, "falhou": 1}
    assert facets["health"][0]["label"] == "Funcionando"
    genre = {item["value"]: item["count"] for item in facets["genre"]}
    assert genre == {"esportes": 1, "filmes": 1, "noticias": 1}
    adult = index.facets(ci.Filters.from_query({}))["adult"]
    assert adult == [
        {"value": "0", "label": "Livre", "count": 3},
        {"value": "1", "label": "+18", "count": 1},
    ]
    assert {item["value"] for item in facets["brand"]} == {"ESPN"}
    # Segunda chamada sai do cache.
    assert index.facets(ci.Filters.from_query({"category": "esportes"})) is facets


def test_load_rejects_missing_and_old_schema(tmp_path: Path) -> None:
    assert ci.load(tmp_path / "nada.db") is None
    path = tmp_path / "old.db"
    ci.write(path, [], {})
    import sqlite3

    # ``with sqlite3.connect`` só faz commit: sem close() o Python 3.14 acusa a
    # conexão no GC, no setup de outro teste (-W error na matriz).
    with contextlib.closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE meta SET value='0' WHERE key='schema'")
    assert ci.load(path) is None
    broken = tmp_path / "broken.db"
    broken.write_text("não é sqlite", encoding="utf-8")
    assert ci.load(broken) is None


def test_holder_reloads_when_the_file_changes(tmp_path: Path) -> None:
    path = tmp_path / "index.db"
    holder = ci.IndexHolder(lambda: path)
    assert holder.get() is None
    ci.write(path, _cards(), {"run_id": "a"})
    first = holder.get()
    assert first is not None and first.run_id == "a"
    assert holder.get() is first


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://x.test/live.m3u8?token=1", "HLS"),
        ("https://x.test/a.ts", "TS"),
        ("http://painel.test:8080/live/u/p/123", "TS"),
        ("https://x.test/manifest.mpd", "DASH"),
        ("https://x.test/filme.mp4", "MP4"),
        ("rtmp://x.test/app", "RTMP"),
        ("rtsp://x.test/cam", "RTSP"),
        ("https://x.test/stream", "Outro"),
    ],
)
def test_stream_format(url: str, expected: str) -> None:
    assert builder.stream_format(url) == expected


def test_stream_quality_and_health() -> None:
    assert builder.stream_quality("ESPN FHD", "720p") == "FHD"
    assert builder.stream_quality("ESPN", "2160p") == "4K"
    assert builder.stream_quality("ESPN", "1080p") == "FHD"
    assert builder.stream_quality("ESPN", "720p") == "HD"
    assert builder.stream_quality("ESPN", "480p") == "SD"
    assert builder.stream_quality("ESPN", "") == "SD"
    functional, at_risk = {"u1", "u2"}, {"u2"}
    assert builder.stream_health("u1", functional, at_risk, None) == ("ok", "")
    assert builder.stream_health("u2", functional, at_risk, None) == ("instavel", "")
    assert builder.stream_health("u3", functional, at_risk, None) == ("nao_testado", "")
    rest = ("skipped", "[vault] rejeito ate 2026-12-18 falhas=6")
    assert builder.stream_health("u3", functional, at_risk, rest) == (
        "descansando",
        "cofre",
    )
    # AUD-20: o motivo é a classe do validate (``validation_outcome``).
    failed = ("failed", "[http] failure=http_4xx")
    assert builder.stream_health("u3", functional, at_risk, failed) == (
        "falhou",
        "dead_http",
    )
    slow = ("failed", "[http] timeout")
    assert builder.stream_health("u3", functional, at_risk, slow) == (
        "falhou",
        "transient",
    )
    assert builder.stream_health("u3", functional, at_risk, ("ok", "ok")) == (
        "instavel",
        "",
    )
    assert builder.stream_health("u3", functional, at_risk, ("skipped", "x"))[0] == (
        "nao_testado"
    )


def _m3u(path: Path, rows: list[tuple[str, str, str]]) -> Path:
    lines = ["#EXTM3U"]
    for title, url, group in rows:
        lines.append(
            f'#EXTINF:-1 group-title="{group}" iptv-source="br-a" tvg-id="",{title}'
        )
        lines.append(url)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_build_keeps_every_url_with_its_classifiers(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    normalized = _m3u(
        tmp_path / "normalized.m3u",
        [
            ("PREMIERE 4 FHD", "https://tv.test/p4.m3u8", "Esportes"),
            ("PREMIERE 4 HD", "https://tv.test/p4b.ts", "Esportes"),
            ("Globo SP", "https://tv.test/globo.m3u8", "Geral"),
            ("Rádio Gaúcha", "https://tv.test/radio.mp3", "Rádio"),
            ("15:45 - Cuiabá x Coritiba", "https://tv.test/jogo.m3u8", "Geral"),
            ("Canal Sem Nada", "https://tv.test/nada", "Geral"),
        ],
    )
    functional = _m3u(
        tmp_path / "functional.m3u",
        [("PREMIERE 4 FHD", "https://tv.test/p4.m3u8", "Esportes")],
    )
    output = tmp_path / "index.db"
    stats = builder.build(
        normalized, functional, None, tmp_path / "sem-perfis.json", output, "run-x"
    )
    assert stats["urls"] == 6
    assert stats["health"] == {"ok": 1, "nao_testado": 5}
    loaded = ci.load(output)
    assert loaded is not None and loaded.run_id == "run-x"
    by_key = {card.key: card for card in loaded.cards}
    premiere = by_key["PREMIERE4"]
    assert premiere.genre == "esportes"
    assert [(v["health"], v["format"], v["quality"]) for v in premiere.variants] == [
        ("ok", "HLS", "FHD"),
        ("nao_testado", "TS", "HD"),
    ]
    assert by_key["GLOBOSP"].genre == "abertos"
    assert any(card.genre == "radio" for card in loaded.cards)
    assert by_key["CANALSEMNADA"].genre == "outros"
    assert any(
        card.genre == "esportes" and "Cuiab" in card.name for card in loaded.cards
    )


def test_source_group_beats_title_keyword_and_pipeline_label(
    tmp_path, monkeypatch
) -> None:
    """O ``group-title`` publicado é o gênero do pipeline; o grupo da fonte manda.

    Filme com "combate" no nome, telejornal e rádio esportiva vinham todos com
    ``group-title="Esportes"`` e caíam na aba Esportes.
    """
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    profiles = tmp_path / "profiles.json"
    profiles.write_text(
        json.dumps([{"slug": "brasil-esportes", "include": ["esporte"]}]),
        encoding="utf-8",
    )
    rows = [
        ("Alita Anjo de Combate (Dublado)", "Filmes - Ação", "alita"),
        ("Actualidad RT", "TV NOTICIAS", "rt"),
        ("Adler Mannheim - 128 kbit/s", "WR SPORT Radio", "adler"),
        ("Arena Esporte Clube", "Canais", "arena"),
        ("Canal Neutro", "Canais", "neutro"),
        ("Bob Esponja - 24h", "ANIMAÇÕES CLASSICAS E INFANTIL", "bob"),
        ("Cartoonito", "Canais ⫸ Infantil", "cartoonito"),
        ("Shrek (Dublado)", "Filmes - Animação", "shrek"),
    ]
    lines = ["#EXTM3U"]
    for title, group_raw, slug in rows:
        lines.append(
            f'#EXTINF:-1 group-title="Esportes" iptv-group-raw="{group_raw}" '
            f'iptv-source="br-a",{title}'
        )
        lines.append(f"https://tv.test/{slug}.m3u8")
    normalized = tmp_path / "normalized.m3u"
    normalized.write_text("\n".join(lines) + "\n", encoding="utf-8")
    output = tmp_path / "index.db"
    builder.build(normalized, normalized, None, profiles, output, "run-g")
    loaded = ci.load(output)
    assert loaded is not None
    genres = {card.name: card.genre for card in loaded.cards}
    assert any("Alita" in name and genre == "filmes" for name, genre in genres.items())
    assert any("RT" in name and genre == "noticias" for name, genre in genres.items())
    assert any(genre == "radio" for genre in genres.values())
    # Grupo infantil em qualquer posição (depois de "Canais ⫸"); filme
    # animado continua filme.
    assert any("Bob Esponja" in n and g == "infantil" for n, g in genres.items())
    assert genres["Cartoonito"] == "infantil"
    assert any("Shrek" in n and g == "filmes" for n, g in genres.items())
    # O rótulo "Esportes" do pipeline sozinho não põe o canal na aba.
    assert genres["Canal Neutro"] == "outros"
    # A palavra-chave segue valendo quando está no nome, não só no rótulo.
    assert any(
        "Arena" in name and genre == "esportes" for name, genre in genres.items()
    )
    # Outdoor (agro, cães) é estilo de vida.
    outdoor = channel_reference.Resolution(categories=("outdoor",))
    channel = crs._channel_from_entry(
        next(iter(builder.parse_playlist_file(normalized))), {}
    )
    assert channel is not None
    channel = {**channel, "title": "AgroBrasil TV", "group_raw": "Outdoor"}
    assert builder.channel_genre(channel, outdoor, [], "") == "entretenimento"


def test_build_main_errors_without_playlist(tmp_path, capsys) -> None:
    assert builder.main(["--functional", str(tmp_path / "x.m3u")]) == 1
    assert "playlist não encontrada" in capsys.readouterr().err


def test_routes_serve_from_the_index(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": "run-1"})
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: crs.DATA_DIR / "channel_index.db")
    )
    index = crs._active_channel_index()
    assert index is not None
    tabs = {tab["slug"]: tab["count"] for tab in crs._index_categories(index)}
    assert tabs == {
        "destaque": 24,
        "esportes": 1,
        "filmes": 1,
        "noticias": 1,
        "todos": 3,
    }
    response = crs._index_channel_groups(
        index, {"category": "esportes", "health": "all", "limit": "10"}
    )
    assert response["total"] == 2
    group = response["groups"][0]
    assert group["display_name"] == "ESPN 2"
    assert group["countries"] == ["BR", "AR"]
    assert group["health"] == "ok"
    assert group["variants"][1]["label"].endswith("· Falhou")
    assert response["countries"][0]["country"] == "BR"
    unknown = crs._index_channel_groups(index, {"country": "__unknown__"})
    assert unknown["total"] == 0
    featured = crs._index_channel_groups(index, {"category": "destaque"})
    assert [g["key"] for g in featured["groups"]] == ["ESPN2"]
    # A vitrine também diz de que países são os canais: sem isso o filtro
    # "País" da aba abria vazio.
    assert featured["countries"] == [{"country": "BR", "count": 1}]
    elsewhere = crs._index_channel_groups(
        index, {"category": "destaque", "country": "PT"}
    )
    assert elsewhere["groups"] == []
    assert elsewhere["countries"] == [{"country": "BR", "count": 1}]
    # A vitrine do índice se identifica como as outras páginas (CAT-02).
    assert featured["source"] == elsewhere["source"] == "channel_index"
    brands = crs._index_category_brands(index, {"category": "esportes"})
    assert {"brand": "ESPN", "count": 1, "kind": "brand"} in brands["brands"]
    playlist = crs._index_m3u(index, {"country": "BR", "genre": "esportes"})
    assert playlist.startswith("#EXTM3U\n")
    assert "#EXTVLCOPT:http-user-agent=UA" in playlist
    assert "https://tv.test/e2-br" in playlist
    # O proxy de logo aceita os logos dos cards do índice.
    assert crs._index_logo_allowed("https://l.test/espn2.png")
    assert not crs._index_logo_allowed("https://l.test/outro.png")
    # Índice de outro run não responde.
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-2")
    )
    assert crs._active_channel_index() is None
    assert not crs._index_logo_allowed("https://l.test/espn2.png")


def test_unknown_country_marker_means_no_country_on_every_index_route(
    tmp_path, monkeypatch
) -> None:
    """``country=__UNKNOWN__`` é "sem país" na lista, nas emissoras e na playlist.

    Até 2026-12-14 só ``/api/channel-groups`` trocava o marcador: com o mesmo
    filtro, ``/api/category-brands`` e ``/api/catalog.m3u`` vinham vazias.
    """
    cards = _cards()
    cards.append(
        {
            "key": "SEMPAIS",
            "name": "Sem País Esportes",
            "brand": "ESPN",
            "genre": "esportes",
            "sports": ["Futebol"],
            "adult": False,
            "logo": "https://l.test/sempais.png",
            "logo_candidates": [],
            "variants": [_variant("sem-pais", country="")],
        }
    )
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", cards, {"run_id": "run-1"})
    index = ci.load(tmp_path / "channel_index.db")
    assert index is not None
    params = {"country": "__UNKNOWN__"}

    groups = crs._index_channel_groups(index, params)
    assert [group["key"] for group in groups["groups"]] == ["SEMPAIS"]

    brands = crs._index_category_brands(index, params)
    assert {"brand": "Futebol", "count": 1, "kind": "sport"} in brands["brands"]
    assert {"brand": "ESPN", "count": 1, "kind": "brand"} in brands["brands"]
    assert brands["facets"]["genre"] == [
        {"value": "esportes", "label": "Esportes", "count": 1}
    ]

    playlist = crs._index_m3u(index, params)
    assert "https://tv.test/sem-pais" in playlist
    assert "https://tv.test/e2-br" not in playlist
    # O marcador em minúsculas vale igual (a query sobe a caixa do país).
    lower = crs._index_category_brands(index, {"country": "__unknown__"})
    assert lower["brands"] == brands["brands"]


def test_index_json_roundtrip_keeps_headers(index) -> None:
    card, variants = index.query(ci.Filters.from_query({}), limit=1).cards[0]
    assert variants[0]["headers"] == {"User-Agent": "UA"}
    assert json.loads(json.dumps(dict(variants[0])))["format"] == "HLS"


def test_ad_session_copies_collapse_into_one_variant() -> None:
    """FAST com ``ads.did``/``ads.sid`` novos por captura é o mesmo stream."""
    base = "https://fast.test/goal/master.m3u8?ads.tag_id=1&token=abc"
    copies = [
        {"url": f"{base}&ads.did={n}&ads.sid={n}", "health": "ok"} for n in range(3)
    ]
    other_token = {
        "url": "https://fast.test/goal/master.m3u8?token=xyz",
        "health": "ok",
    }
    plain = {"url": "https://fast.test/goal/master.m3u8", "health": "falhou"}
    kept = builder.collapse_copies([*copies, other_token, plain])
    assert [v["url"] for v in kept] == [
        copies[0]["url"],
        other_token["url"],
        plain["url"],
    ]
    assert kept[0]["copies"] == 3
    assert "copies" not in kept[1]
    assert builder.stream_identity(plain["url"]) == plain["url"]
    assert builder.stream_identity(f"{base}&cb=9#t") == (
        "https://fast.test/goal/master.m3u8?token=abc"
    )


def test_better_quality_without_country_stays_out_of_the_home_card(
    tmp_path, monkeypatch
) -> None:
    """ESPN 2 4K sem país não pode tirar o card da seção Brasil."""
    monkeypatch.setattr(
        crs.ChannelStore,
        "_catalog_metadata",
        staticmethod(lambda *_: {"https://tv.test/e2-br.m3u8": {"country": "br"}}),
    )
    rows = [
        ("ESPN 2 4K", "https://tv.test/e2-4k.m3u8", "Esportes"),
        ("ESPN 2 FHD", "https://tv.test/e2-br.m3u8", "Esportes"),
    ]
    playlist = _m3u(tmp_path / "normalized.m3u", rows)
    output = tmp_path / "index.db"
    builder.build(playlist, playlist, None, tmp_path / "x.json", output, "run-e")
    loaded = ci.load(output)
    assert loaded is not None
    assert {
        card.key: [(v["country"], v["quality"]) for v in card.variants]
        for card in loaded.cards
    } == {"ESPN2": [("BR", "FHD")], "ESPN2@ZZ": [("", "4K")]}


def test_specific_pipeline_genre_beats_generic_profile_keyword(
    tmp_path, monkeypatch
) -> None:
    """ "cultura" num perfil de notícias não tira o Animal Planet de Documentários."""
    url = "https://tv.test/animal.m3u8"
    monkeypatch.setattr(
        crs.ChannelStore,
        "_catalog_metadata",
        staticmethod(lambda *_: {url: {"genre": "documentary"}}),
    )
    profiles = tmp_path / "profiles.json"
    profiles.write_text(
        json.dumps([{"slug": "brasil-noticias", "include": ["cultura"]}]),
        encoding="utf-8",
    )
    playlist = tmp_path / "normalized.m3u"
    playlist.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 group-title="Documentários" iptv-group-raw="Artes&Cultura" '
        'iptv-source="br-a",Animal Planet\n'
        f"{url}\n",
        encoding="utf-8",
    )
    output = tmp_path / "index.db"
    builder.build(playlist, playlist, None, profiles, output, "run-d")
    loaded = ci.load(output)
    assert loaded is not None
    assert [card.genre for card in loaded.cards] == ["documentarios"]


def _catalog_with_results(path: Path, rows: list[tuple[str, str, str, str]]) -> None:
    """``catalog.db`` mínimo: variantes e o resultado da validação por run."""
    import sqlite3

    with contextlib.closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE stream_variants (variant_id INTEGER PRIMARY KEY, "
            "secret_fingerprint TEXT)"
        )
        connection.execute(
            "CREATE TABLE validation_results (variant_id INTEGER, run_id TEXT, "
            "status TEXT, detail_sanitized TEXT)"
        )
        for number, (url, run_id, status, detail) in enumerate(rows, 1):
            connection.execute(
                "INSERT INTO stream_variants VALUES (?, ?)",
                (number, builder.catalog_variant_fingerprint(url)),
            )
            connection.execute(
                "INSERT INTO validation_results VALUES (?, ?, ?, ?)",
                (number, run_id, status, detail),
            )


def test_validation_rows_read_the_run_results_from_the_catalog(
    tmp_path, monkeypatch
) -> None:
    """O status e o motivo da validação saem do catalog.db, só do run pedido."""
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    urls = [f"https://tv.test/{n}.m3u8" for n in range(3)]
    assert builder._validation_rows("run-1", urls) == {}
    _catalog_with_results(
        tmp_path / "catalog.db",
        [
            (urls[0], "run-1", "valid", ""),
            (urls[1], "run-1", "invalid", "HTTP 404"),
            (urls[2], "run-0", "valid", "outro run"),
        ],
    )
    assert builder._validation_rows(None, urls) == {}
    assert builder._validation_rows("run-1", urls) == {
        urls[0]: ("valid", ""),
        urls[1]: ("invalid", "HTTP 404"),
    }
    # Mais de 500 URLs vão em lotes e a resposta junta todos.
    many = [*urls, *(f"https://tv.test/x{n}" for n in range(600))]
    assert len(builder._validation_rows("run-1", many)) == 2


def test_validation_rows_survive_a_catalog_without_results(
    tmp_path, monkeypatch
) -> None:
    import sqlite3

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    with contextlib.closing(sqlite3.connect(tmp_path / "catalog.db")) as connection:
        connection.execute("CREATE TABLE outra (x)")
    assert builder._validation_rows("run-1", ["https://tv.test/a"]) == {}


def test_build_main_writes_the_index_and_refreshes_the_reference(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    refreshed: list[Path] = []
    monkeypatch.setattr(channel_reference, "refresh_cache", refreshed.append)
    functional = _m3u(
        tmp_path / "functional.m3u",
        [("Globo SP", "https://tv.test/globo.m3u8", "Geral")],
    )
    output = tmp_path / "index.db"
    args = [
        "--refresh-reference",
        "--functional",
        str(functional),
        "--normalized",
        str(functional),
        "--at-risk",
        str(tmp_path / "sem-risco.m3u"),
        "--profiles",
        str(tmp_path / "sem-perfis.json"),
        "--output",
        str(output),
        "--run-id",
        "run-main",
    ]
    assert builder.main(args) == 0
    assert refreshed == [tmp_path / "cache" / channel_reference.CACHE_NAME]
    stats = json.loads(capsys.readouterr().out)
    assert stats["run_id"] == "run-main" and stats["urls"] == 1
    assert ci.read_meta(output)["run_id"] == "run-main"


def test_index_routes_answer_over_http(tmp_path, monkeypatch) -> None:
    """Categorias, grupos, marcas e playlist saem do índice ativo pela rota."""
    from test_control_room_http_contracts import request, server_for

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": "run-1"})
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: crs.DATA_DIR / "channel_index.db")
    )
    with server_for() as (port, _store):
        status, _, data = request(port, "GET", "/api/categories")
        categories = json.loads(data)
        groups_status, _, groups = request(
            port, "GET", "/api/channel-groups?category=esportes&health=all&limit=x"
        )
        brands = json.loads(
            request(port, "GET", "/api/category-brands?category=esportes")[2]
        )
        m3u_status, headers, playlist = request(
            port, "GET", "/api/catalog.m3u?country=BR&genre=esportes"
        )
    assert status == 200
    assert categories["source"] == "channel_index"
    assert categories["run_id"] == "run-1"
    assert {tab["slug"] for tab in categories["categories"]} >= {"esportes", "todos"}
    assert groups_status == 200
    body = json.loads(groups)
    # ``limit`` inválido volta ao padrão em vez de derrubar a rota.
    assert body["run_id"] == "run-1" and body["total"] == 2
    assert {"brand": "ESPN", "count": 1, "kind": "brand"} in brands["brands"]
    assert m3u_status == 200
    assert headers["Content-Type"] == "audio/x-mpegurl; charset=utf-8"
    assert int(headers["Content-Length"]) == len(playlist)
    assert playlist.decode().startswith("#EXTM3U\n")
    assert "https://tv.test/e2-br" in playlist.decode()


def test_index_looks_cards_up_by_key_and_by_source_id(index) -> None:
    assert index.lookup("ESPN2").name == "ESPN 2"
    # Id de fonte (favorito antigo, histórico) acha o card dela.
    assert index.lookup("e2-ar").key == "ESPN2"
    assert index.lookup("tc").key == "TELECINE"
    assert index.lookup("nao-existe") is None
    assert index.lookup("") is None
    assert set(index.by_key) == {"ESPN2", "ESPN10", "TELECINE", "XXX", "CCTV"}


def test_lookup_key_wins_over_a_source_id_with_the_same_text(tmp_path: Path) -> None:
    cards = _cards()
    cards[1]["variants"] = [_variant("ESPN2", health="descansando")]
    ci.write(tmp_path / "index.db", cards, {"run_id": "run-1"})
    loaded = ci.load(tmp_path / "index.db")
    assert loaded is not None
    assert loaded.lookup("ESPN2").key == "ESPN2"


def test_lookup_keys_are_trimmed_deduplicated_and_capped() -> None:
    assert crs._lookup_keys(" a ,b,,a, c ") == ["a", "b", "c"]
    assert crs._lookup_keys("") == []
    many = ",".join(f"k{n}" for n in range(crs._LOOKUP_MAX_KEYS + 50))
    capped = crs._lookup_keys(many)
    assert len(capped) == crs._LOOKUP_MAX_KEYS == 500
    assert capped[-1] == "k499"


def test_lookup_route_answers_from_the_index(tmp_path, monkeypatch) -> None:
    """Favoritos e histórico acham o card pelo índice, sem varrer o catálogo.

    O card vem no formato de ``/api/channel-groups`` (o que o Hub e o app já
    leem), com todas as fontes, por chave do card ou por id de fonte.
    """
    from test_control_room_http_contracts import request, server_for

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": "run-1"})
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: crs.DATA_DIR / "channel_index.db")
    )
    path = "/api/channel-groups/lookup?keys=ESPN2,%20e2-ar,ESPN10,XXX,nada,,ESPN2"
    with server_for() as (port, store):
        # O store antigo não é consultado quando há índice.
        monkeypatch.setattr(
            store,
            "lookup_groups",
            lambda keys: pytest.fail("store consultado"),
            raising=False,
        )
        status, headers, data = _get(port, path)
        again = _get(port, path, headers["ETag"])
        other = _get(port, "/api/channel-groups/lookup?keys=ESPN2", headers["ETag"])
        empty = json.loads(request(port, "GET", "/api/channel-groups/lookup")[2])
    body = json.loads(data)
    assert status == 200
    assert body["ok"] is True
    assert body["run_id"] == "run-1"
    assert body["source"] == "channel_index"
    # Chave pedida -> card; o que não existe fica de fora.
    assert list(body["groups"]) == ["ESPN2", "e2-ar", "ESPN10", "XXX"]
    by_key = body["groups"]["ESPN2"]
    assert body["groups"]["e2-ar"] == by_key
    # Campos que o Hub lê do grupo (``expandCompactGroup``, ``ChannelCard``).
    assert by_key["key"] == "ESPN2"
    assert by_key["display_name"] == "ESPN 2"
    assert by_key["primary"] == by_key["variants"][0]
    assert by_key["logo_candidates"] == ["https://l.test/espn2.png"]
    # Como na grade: só as fontes funcionando contam no card do favorito,
    # mesmo quando a chave pedida é o id de uma fonte que falhou.
    assert by_key["variant_count"] == 1
    assert [v["id"] for v in by_key["variants"]] == ["e2-br"]
    assert [v["health"] for v in by_key["variants"]] == ["ok"]
    # Card sem fonte funcionando vem com todas, e o +18 continua resolvendo.
    resting = body["groups"]["ESPN10"]
    assert resting["health"] == "descansando"
    assert resting["variant_count"] == len(resting["variants"]) >= 1
    assert all(v["health"] not in ci.WORKING for v in resting["variants"])
    assert body["groups"]["XXX"]["adult"] is True
    # ETag por run e por chaves: 304 só para o mesmo pedido.
    assert again[0] == 304 and again[2] == b""
    assert other[0] == 200
    assert empty["groups"] == {} and empty["source"] == "channel_index"


def test_lookup_country_puts_the_asked_edition_first_like_the_grid(
    tmp_path, monkeypatch
) -> None:
    """``country`` no lookup é o filtro de país da grade, com a mesma regra.

    O card com edição do país vem com ela na frente (e como principal); o que
    não tem vem como sem o parâmetro, para o favorito não sumir. Sem o
    parâmetro a resposta é a de sempre, byte a byte.
    """
    from test_control_room_http_contracts import server_for

    cards = _cards()
    cards[0]["variants"] = [
        _variant("e2-ar", country="AR", quality="FHD"),
        _variant("e2-br"),
        _variant("e2-sem", country=""),
        _variant("e2-pt", country="PT", health="falhou"),
    ]
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", cards, {"run_id": "run-1"})
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: crs.DATA_DIR / "channel_index.db")
    )
    index = crs._active_channel_index()
    assert index is not None

    def ids(group: dict) -> list[str]:
        return [variant["id"] for variant in group["variants"]]

    plain = crs._index_lookup(index, ["ESPN2", "CCTV"])
    assert ids(plain["groups"]["ESPN2"]) == ["e2-ar", "e2-br", "e2-sem"]

    brazil = crs._index_lookup(index, ["ESPN2", "CCTV"], "br")
    espn = brazil["groups"]["ESPN2"]
    assert ids(espn) == ["e2-br", "e2-ar", "e2-sem"]
    assert espn["primary"]["id"] == "e2-br" and espn["country"] == "BR"
    # As mesmas fontes, na mesma ordem, que a grade entrega com o filtro.
    grid = crs._index_channel_groups(index, {"country": "BR", "q": "espn 2"})
    assert ids(grid["groups"][0]) == ids(espn)
    # Canal sem edição do país: vem como sem o parâmetro.
    assert brazil["groups"]["CCTV"] == plain["groups"]["CCTV"]
    # Vários países e o marcador de "sem país".
    assert ids(crs._index_lookup(index, ["ESPN2"], "__UNKNOWN__")["groups"]["ESPN2"])[
        0
    ] == ("e2-sem")
    both = ids(crs._index_lookup(index, ["ESPN2"], "PT,AR")["groups"]["ESPN2"])
    assert both == ["e2-ar", "e2-br", "e2-sem"]
    # País cuja única edição do card falhou: como sem o parâmetro.
    assert crs._index_lookup(index, ["ESPN2"], "PT") == crs._index_lookup(
        index, ["ESPN2"]
    )

    path = "/api/channel-groups/lookup?keys=ESPN2,CCTV"
    with server_for() as (port, _store):
        bare = _get(port, path)
        again = _get(port, path)
        scoped = _get(port, path + "&country=BR")
        blank = _get(port, path + "&country=")
        cached = _get(port, path + "&country=BR", scoped[1]["ETag"])
        crossed = _get(port, path + "&country=BR", bare[1]["ETag"])
    # Sem o parâmetro (ou com ele vazio): corpo e ETag de sempre.
    assert bare[2] == again[2] == blank[2]
    assert bare[1]["ETag"] == again[1]["ETag"] == blank[1]["ETag"]
    assert json.loads(bare[2])["groups"] == plain["groups"]
    # O país entra no ETag.
    assert scoped[1]["ETag"] != bare[1]["ETag"]
    assert json.loads(scoped[2])["groups"] == brazil["groups"]
    assert cached[0] == 304 and crossed[0] == 200


def test_lookup_route_keeps_the_old_answer_without_index(tmp_path, monkeypatch) -> None:
    from test_control_room_http_contracts import request, server_for

    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: tmp_path / "ausente.db")
    )
    asked: list[list[str]] = []
    group = {"key": "ESPN", "primary": {"id": "v1"}, "variants": [{"id": "v1"}]}
    with server_for() as (port, store):
        monkeypatch.setattr(
            store,
            "lookup_groups",
            lambda keys: asked.append(keys) or {"ESPN": group},
            raising=False,
        )
        body = json.loads(
            request(port, "GET", "/api/channel-groups/lookup?keys=ESPN,%20v9,ESPN")[2]
        )
    assert asked == [["ESPN", "v9"]]
    assert "source" not in body
    assert body["groups"]["ESPN"]["key"] == "ESPN"


@pytest.mark.parametrize(
    ("brand", "event"),
    [
        ("NHRA CHAMPIONSHIP DRAG RACING", True),
        ("NBA LEAGUE PASS", True),
        ("CAMPEONATO PARANAENSE", True),
        ("BRASILEIRÃO SÉRIE C", True),
        ("13:00 - ESCOCIA X BELARUS", True),
        ("Flamengo vs Vasco", True),
        ("SPORT", True),
        ("News", True),
        ("ESPN", False),
        ("SETANTA SPORTS", False),
        ("TV CULTURA", False),
        ("SPORT TV", False),
    ],
)
def test_is_event_brand(brand: str, event: bool) -> None:
    assert ci.is_event_brand(brand) is event


def test_network_brands_criteria() -> None:
    networks = ci.network_brands(
        [
            # Família do registro entra mesmo sem logo nem país.
            ("SPORTV", [""], False),
            # Duas edições.
            ("MOTORVISION", ["DE"], False),
            ("MOTORVISION", ["US", ""], False),
            # Logo próprio.
            ("DIGI SPORT", ["RO"], True),
            # Casou com a referência.
            ("BEIN SPORTS", [""], False),
            # Uma edição, sem logo, fora da referência: não é emissora.
            ("NORDESTE FC", ["", ""], False),
            # Nome de evento sai mesmo com logo e duas edições.
            ("NBA LEAGUE PASS", ["US", "CA"], True),
            ("", ["BR"], True),
        ],
        reference_brands=["BEIN SPORTS"],
    )
    assert networks == {"SPORTV", "MOTORVISION", "DIGI SPORT", "BEIN SPORTS"}


def _sports_card(key: str, brand: str, *, country: str = "", logo: str = "") -> dict:
    return {
        "key": key,
        "name": key,
        "brand": brand,
        "genre": "esportes",
        "sports": ["Futebol"],
        "adult": False,
        "logo": logo,
        "logo_candidates": [logo] if logo else [],
        "variants": [_variant(key.lower(), country=country)],
    }


def test_sports_brand_facet_lists_only_networks(tmp_path: Path) -> None:
    """Aceite do CAT-05: em Esportes, as 12 primeiras emissoras são redes de TV.

    Os eventos têm mais cards que as redes, como no índice real de
    2026-12-10 (NBA League Pass, NHRA e campeonatos estaduais entre ESPN e
    Premiere); antes do critério eles ocupavam o topo da lista.
    """
    networks = [
        "ESPN",
        "PREMIERE",
        "SPORTV",
        "DAZN",
        "CAZE TV",
        "TNT SPORTS",
        "FOX SPORTS",
        "MOTORVISION",
        "DIGI SPORT",
        "SETANTA SPORTS",
        "TSN",
        "BEIN SPORTS",
    ]
    events = [
        "NBA LEAGUE PASS",
        "NHRA CHAMPIONSHIP DRAG RACING",
        "CAMPEONATO PARANAENSE",
        "CONMEBOL TV",
        "BRASILEIRAO SERIE C",
    ]
    cards = [
        _sports_card(f"EV{i}{j}", brand, logo="https://l.test/e.png" if i < 2 else "")
        for i, brand in enumerate(events)
        for j in range(5)
    ]
    for i, brand in enumerate(networks):
        for j in range(2):
            cards.append(
                _sports_card(
                    f"NET{i}{j}",
                    brand,
                    country=("BR", "AR")[j] if brand == "MOTORVISION" else "",
                    logo="" if brand in ("MOTORVISION", "BEIN SPORTS") else "x.png",
                )
            )
    path = tmp_path / "index.db"
    ci.write(
        path,
        cards,
        {"run_id": "run-1", "reference_brands": json.dumps(["BEIN SPORTS"])},
    )
    index = ci.load(path)
    assert index is not None
    facets = index.facets(ci.Filters.from_query({"category": "esportes"}))
    brands = [item["value"] for item in facets["brand"]]
    assert set(brands[:12]) == set(networks)
    assert not set(brands) & set(events)
    # Os eventos seguem na modalidade e no filtro por marca (busca, links).
    assert facets["sport"] == [{"value": "Futebol", "label": "Futebol", "count": 49}]
    pinned = index.query(ci.Filters.from_query({"brand": "CAMPEONATO PARANAENSE"}))
    assert pinned.total == 5


def test_index_tolerates_bad_reference_brands_meta(tmp_path: Path) -> None:
    for raw in ("{", '{"a": 1}'):
        path = tmp_path / "index.db"
        ci.write(
            path,
            [_sports_card("A1", "BEIN SPORTS")],
            {"run_id": "r", "reference_brands": raw},
        )
        index = ci.load(path)
        assert index is not None
        assert index.networks == frozenset()


def test_build_records_brands_that_matched_the_reference(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    bein = channel_reference.RefChannel(
        id="beInSports.qa", name="beIN Sports", country="QA", categories=(), nsfw=False
    )

    class _Reference(channel_reference.ReferenceIndex):
        def resolve(self, tvg_id, key, hints=()):
            if key.startswith("BEIN"):
                return channel_reference.Resolution(channel=bein, country="QA")
            return channel_reference.Resolution()

    logos = crs.ChannelLogoIndex.empty()
    monkeypatch.setattr(crs, "_reference", lambda: (_Reference(), logos))
    playlist = _m3u(
        tmp_path / "functional.m3u",
        [
            ("beIN Sports 3", "https://tv.test/bein3.m3u8", "Esportes"),
            ("Nordeste FC", "https://tv.test/nfc.m3u8", "Esportes"),
        ],
    )
    output = tmp_path / "index.db"
    builder.build(playlist, playlist, None, tmp_path / "sem.json", output, "run-r")
    loaded = ci.load(output)
    assert loaded is not None
    assert json.loads(loaded.meta["reference_brands"]) == ["BEIN SPORTS"]
    assert "BEIN SPORTS" in loaded.networks
    assert "NORDESTE FC" not in loaded.networks


def test_build_records_pipeline_genre_agreement(tmp_path, monkeypatch) -> None:
    # CAT-04: o índice grava a matriz gênero do pipeline × categoria do índice.
    playlist = _m3u(
        tmp_path / "functional.m3u",
        [
            ("Rádio Alfa 98.1 FM", "https://tv.test/alfa.m3u8", "Ciência"),
            ("Canal Notícia 24h", "https://tv.test/n24.m3u8", "Canais | Notícias"),
            ("Canal Livre", "https://tv.test/livre.m3u8", "Variedades"),
        ],
    )
    genres = {
        "https://tv.test/alfa.m3u8": "science",
        "https://tv.test/n24.m3u8": "news",
    }
    monkeypatch.setattr(
        crs.ChannelStore,
        "_catalog_metadata",
        staticmethod(lambda _run, urls: {u: {"genre": genres[u]} for u in genres}),
    )
    output = tmp_path / "index.db"
    result = builder.build(
        playlist, playlist, None, tmp_path / "sem.json", output, "run-g"
    )
    matrix = json.loads(ci.read_meta(output)["genre_agreement"])
    assert matrix == {
        "ciencia": {"radio": 1},
        "noticias": {"noticias": 1},
        "outros": {"outros": 1},
    }
    # Só Notícias é prateleira temática: concorda em 1 de 1.
    assert result["thematic_agreement"] == 1.0


def test_genre_agreement_per_category_and_thematic_shelf() -> None:
    summary = builder.genre_agreement(
        {
            "esportes": {"esportes": 9, "entretenimento": 1},
            "filmes": {"filmes": 6, "series": 2, "infantil": 2},
            "series": {"filmes": 1},
            "ciencia": {"radio": 5},
        }
    )
    assert summary["categories"]["esportes"] == {
        "urls": 10,
        "agree": 9,
        "ratio": 0.9,
        "mismatches": {"entretenimento": 1},
    }
    assert summary["categories"]["filmes"]["mismatches"] == {"series": 2, "infantil": 2}
    assert summary["categories"]["ciencia"]["ratio"] == 0.0
    # Filmes e séries são uma prateleira só; Ciência não é temática.
    assert summary["thematic"] == {
        "esportes": {"urls": 10, "agree": 9, "ratio": 0.9},
        "filmes-series": {"urls": 11, "agree": 9, "ratio": 0.8182},
    }
    assert summary["thematic_ratio"] == 0.8571
    assert builder.genre_agreement({}) == {
        "categories": {},
        "thematic": {},
        "thematic_ratio": None,
    }


def _get(port: int, path: str, etag: str = "") -> tuple[int, dict[str, str], bytes]:
    import http.client

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Host": f"127.0.0.1:{port}"}
    if etag:
        headers["If-None-Match"] = etag
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    result = (response.status, dict(response.getheaders()), response.read())
    connection.close()
    return result


def test_index_routes_answer_304_without_rebuilding(tmp_path, monkeypatch) -> None:
    """AUD-18: o 304 sai antes de montar a resposta; a repetida vem do memo."""
    from test_control_room_http_contracts import server_for

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": "run-1"})
    published = {"run": "run-1"}
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: published["run"])
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: crs.DATA_DIR / "channel_index.db")
    )
    calls: list[str] = []
    original_groups = crs._index_channel_groups
    original_categories = crs._index_categories

    def counted_groups(index, params):
        calls.append("groups")
        return original_groups(index, params)

    def counted_categories(index, **kwargs):
        calls.append("categories")
        return original_categories(index, **kwargs)

    monkeypatch.setattr(crs, "_index_channel_groups", counted_groups)
    monkeypatch.setattr(crs, "_index_categories", counted_categories)
    path = "/api/channel-groups?category=esportes&health=all"
    with server_for() as (port, _store):
        status, headers, body = _get(port, path)
        etag = headers["ETag"]
        assert status == 200 and headers["Cache-Control"] == "no-cache"
        assert _get(port, path, etag)[0] == 304
        assert _get(port, path)[2] == body
        # Outra query, outro ETag; categorias também respondem 304.
        assert _get(port, path + "&limit=1")[1]["ETag"] != etag
        cat_etag = _get(port, "/api/categories")[1]["ETag"]
        assert _get(port, "/api/categories", cat_etag)[0] == 304
        brands = _get(port, "/api/category-brands?category=esportes")[1]["ETag"]
        assert _get(port, "/api/category-brands?category=esportes", brands)[0] == 304
        assert calls == ["groups", "groups", "categories"]

        # Run novo: o ETag antigo não vale mais e a resposta é recalculada.
        ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": "run-2"})
        published["run"] = "run-2"
        status, headers, _body = _get(port, path, etag)
        assert status == 200 and headers["ETag"] != etag
        assert calls[-1] == "groups"


def test_index_holder_tags_generation_and_calls_on_load(tmp_path) -> None:
    loaded: list[ci.ChannelIndex] = []
    ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": "run-1"})
    holder = ci.IndexHolder(
        lambda: tmp_path / "channel_index.db", on_load=loaded.append
    )
    first = holder.get()
    assert first is not None and holder.get() is first
    assert loaded == [first]
    assert first.generation == str((tmp_path / "channel_index.db").stat().st_mtime_ns)
    assert first.memo("k", lambda: 1) == 1
    assert first.memo("k", lambda: 2) == 1


def test_index_memo_is_bounded(tmp_path) -> None:
    ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": "run-1"})
    index = ci.load(tmp_path / "channel_index.db")
    assert index is not None
    for number in range(ci._MEMO_LIMIT + 1):
        index.memo(number, lambda number=number: number)
    # Passou do limite: zera e guarda só o novo.
    assert index.memo(0, lambda: "novo") == "novo"


def test_freeze_heap_moves_live_objects_to_the_permanent_generation() -> None:
    import gc

    try:
        crs._freeze_heap(None)  # type: ignore[arg-type]
        assert gc.get_freeze_count() > 0
    finally:
        gc.unfreeze()


class _FakeGuide:
    """Guia com programas fixos por ``tvg_id``."""

    def __init__(self, entries: dict[str, dict]) -> None:
        self.entries = entries
        self.fresh = 0

    def ensure_fresh(self) -> None:
        self.fresh += 1

    def status(self) -> dict[str, object]:
        return {"ready": True, "loading": False, "built_at": 1, "channels": 3}

    def lookup(self, ids):
        return {item: self.entries[item] for item in ids if item in self.entries}


def _programme(title: str, start: int, stop: int) -> dict[str, object]:
    return {"title": title, "start": start, "stop": stop}


def _guide_cards() -> list[dict]:
    def card(key: str, name: str, genre: str, variants: list[dict]) -> dict:
        return {
            "key": key,
            "name": name,
            "brand": key,
            "genre": genre,
            "sports": [],
            "adult": False,
            "logo": "",
            "logo_candidates": [],
            "variants": variants,
        }

    return [
        card("AGRO", "Agro Esporte", "esportes", [_variant("agro")]),
        card("ZETA", "Zeta Sports", "esportes", [_variant("zeta", country="AR")]),
        card("MUDO", "Sem Guia", "esportes", [_variant("mudo")]),
        card(
            "DUPLO",
            "Duas Fontes",
            "esportes",
            [_variant("d1"), _variant("d2")],
        ),
        card("CAIU", "Fora do Ar", "esportes", [_variant("caiu", health="falhou")]),
        card("NEWS", "Jornal", "noticias", [_variant("news")]),
        card("CINE", "Cine", "filmes", [_variant("cine")]),
    ]


def test_guide_now_groups_what_is_on_air_by_category(tmp_path: Path) -> None:
    path = tmp_path / "index.db"
    ci.write(path, _guide_cards(), {"run_id": "run-1"})
    loaded = ci.load(path)
    assert loaded is not None
    now = 10_000
    guide = _FakeGuide(
        {
            "agro.br": {
                "now": _programme("Mesa Redonda", 9_000, 11_000),
                "next": _programme("Tarde", now + 13 * 3600, now + 14 * 3600),
            },
            # Evento ao vivo de fora do país vem antes do programa comum.
            "zeta.br": {
                "now": _programme("River x Boca", 9_500, 12_000),
                "next": _programme("Pós-jogo", 12_000, 13_000),
            },
            # A segunda fonte do card tem guia; a primeira, não.
            "d2.br": {"next": _programme("Luta Principal", 11_000, 12_500)},
            "caiu.br": {"now": _programme("Não entra", 9_000, 11_000)},
            "news.br": {"now": _programme("Jornal da Tarde", 9_000, 10_500)},
        }
    )

    body = crs._guide_now_payload(loaded, guide, float(now))

    assert body["ok"] is True and body["ready"] is True and body["now"] == now
    assert guide.fresh == 1
    sections = {section["slug"]: section for section in body["sections"]}
    # Esportes abre; categoria sem programa (filmes) não aparece.
    assert [section["slug"] for section in body["sections"]] == ["esportes", "noticias"]
    sports = sections["esportes"]
    assert sports["title"] == "Esportes" and sports["total"] == 2
    assert [item["group"]["display_name"] for item in sports["live"]] == [
        "Zeta Sports",
        "Agro Esporte",
    ]
    assert sports["live"][0]["now"]["title"] == "River x Boca"
    assert sports["live"][0]["next"]["title"] == "Pós-jogo"
    # Sem "a seguir" quando o guia não traz: a chave some.
    assert "next" not in sections["noticias"]["live"][0]
    # Próximos em ordem de horário, só dentro das 12 h seguintes.
    assert [
        (item["group"]["display_name"], item["next"]["title"])
        for item in sports["upcoming"]
    ] == [("Duas Fontes", "Luta Principal"), ("Zeta Sports", "Pós-jogo")]
    assert sections["noticias"]["upcoming"] == []
    # O grupo vai no formato compacto da grade, pronto para tocar.
    group = sports["live"][0]["group"]
    assert group["key"] == "ZETA" and group["variants"][0]["url"].endswith("/zeta")


def test_guide_now_respects_the_limits_and_survives_without_index(
    tmp_path: Path, monkeypatch
) -> None:
    guide = _FakeGuide({})
    empty = crs._guide_now_payload(None, guide, 5.0)
    assert empty["sections"] == [] and empty["now"] == 5 and guide.fresh == 1

    cards = [
        {
            **_guide_cards()[0],
            "key": f"C{n}",
            "name": f"Canal {n:02d}",
            "variants": [_variant(f"c{n}")],
        }
        for n in range(5)
    ]
    path = tmp_path / "index.db"
    ci.write(path, cards, {"run_id": "run-1"})
    loaded = ci.load(path)
    assert loaded is not None
    guide = _FakeGuide(
        {
            f"c{n}.br": {
                "now": _programme("Programa", 0, 100),
                "next": _programme("Depois", 100 + n, 200),
            }
            for n in range(5)
        }
    )
    assert crs.GUIDE_NOW_VARIANTS == 4
    monkeypatch.setattr(crs, "GUIDE_NOW_VARIANTS", 1)
    monkeypatch.setattr(crs, "GUIDE_NOW_SPORTS_LIMIT", 2)
    monkeypatch.setattr(crs, "GUIDE_NOW_UPCOMING_LIMIT", 3)
    section = crs._guide_now_payload(loaded, guide, 50.0)["sections"][0]
    assert section["total"] == 5
    assert [item["group"]["display_name"] for item in section["live"]] == [
        "Canal 00",
        "Canal 01",
    ]
    assert len(section["upcoming"]) == 3


def test_guide_now_sends_only_the_first_sources_of_a_channel(tmp_path: Path) -> None:
    many = {
        **_guide_cards()[0],
        "variants": [_variant(f"v{n}") for n in range(7)],
    }
    path = tmp_path / "index.db"
    ci.write(path, [many], {"run_id": "run-1"})
    loaded = ci.load(path)
    assert loaded is not None
    # Só a sexta fonte tem guia: o card entra mesmo assim.
    guide = _FakeGuide({"v5.br": {"now": _programme("Jogo", 0, 100)}})
    item = crs._guide_now_payload(loaded, guide, 50.0)["sections"][0]["live"][0]
    assert [variant["id"] for variant in item["group"]["variants"]] == [
        "v0",
        "v1",
        "v2",
        "v3",
    ]
    assert item["group"]["variant_count"] == 4


def test_guide_now_route_answers_over_http(tmp_path, monkeypatch) -> None:
    from test_control_room_http_contracts import request, server_for

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", _guide_cards(), {"run_id": "run-1"})
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: crs.DATA_DIR / "channel_index.db")
    )
    monkeypatch.setattr(
        crs,
        "_GUIDE_INDEX",
        _FakeGuide({"news.br": {"now": _programme("Jornal", 0, 4_000_000_000)}}),
    )
    with server_for() as (port, _store):
        status, headers, data = request(port, "GET", "/api/guide/now")
    body = json.loads(data)
    assert status == 200 and headers["Cache-Control"] == "no-cache"
    assert [section["slug"] for section in body["sections"]] == ["noticias"]
    assert body["sections"][0]["live"][0]["now"]["title"] == "Jornal"


def test_playlists_live_only_and_union(tmp_path, monkeypatch):
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    (tmp_path / "profiles").mkdir()
    (tmp_path / "functional.m3u").write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-type="movie",Matrix\nhttps://tv.test/movie.txt\n#EXTINF:-1 iptv-group-raw="Filmes On Demand",Batman\nhttps://tv.test/batman\n#EXTINF:-1 tvg-type="live",HBO\nhttps://tv.test/live\n'
    )
    (tmp_path / "profiles" / "br.m3u").write_text(
        "https://tv.test/live\nhttps://tv.test/movie.txt\n"
    )

    def card(name, genre, *variants):
        return ci.Card(name, name, name, genre, (), False, "", [], list(variants))

    index = ci.ChannelIndex(
        [
            card("Matrix", "filmes", _variant("movie.txt")),
            card("Batman", "filmes", _variant("batman")),
            card("HBO", "filmes", _variant("live")),
            card("Sports", "esportes", _variant("us", country="US"), _variant("br")),
            card("NFL Channel", "esportes", _variant("nfl")),
            card("Radio", "radio", _variant("radio")),
        ],
        {},
    )
    monkeypatch.setattr(crs, "_active_channel_index", lambda: index)

    def selected(key):
        return crs._request_index("playlists=" + key)

    assert selected("functional").urls == index.urls - {
        "https://tv.test/movie.txt",
        "https://tv.test/batman",
    }
    assert selected("br").urls == {"https://tv.test/live"}
    assert selected("us-sports").urls == {"https://tv.test/us", "https://tv.test/nfl"}
    assert (
        selected("br,us-sports").urls
        == selected("br").urls | selected("us-sports").urls
    )
    assert not selected("none").cards
    assert crs._index_categories(selected("none"), filtered=True)[0]["count"] == 0
    assert not selected("../functional").cards
    assert crs._request_index("") is index
    assert selected("br").generation != selected("us-sports").generation
    monkeypatch.setattr(crs, "PROFILES_PATH", tmp_path / "profiles.json")
    crs.PROFILES_PATH.write_text('[{"slug":"br"}]')
    rows = crs._playlists_payload()["playlists"]
    assert rows[0]["live_entries"] == 4
    assert rows[1]["live_entries"] == 1
    assert rows[-1]["entries"] == 2


def test_legacy_menu_counts_only_selected_live_groups(tmp_path, monkeypatch):
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    monkeypatch.setattr(crs, "PROFILES_PATH", tmp_path / "profiles.json")
    monkeypatch.setattr(crs, "_active_channel_index", lambda: None)
    (tmp_path / "functional.m3u").write_text(
        "#EXTM3U\n#EXTINF:-1,Filme\nhttps://tv.test/movie.mp4\n#EXTINF:-1,NFL\nhttps://tv.test/live\n"
    )
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    movie = {
        "display_name": "Filme",
        "variants": [{"url": "https://tv.test/movie.mp4"}],
    }
    sport = {
        "display_name": "NFL",
        "variants": [{"url": "https://tv.test/live", "categories": ["esportes"]}],
    }
    store._categories = [
        {"slug": "filmes", "count": 1},
        {"slug": "esportes", "count": 1},
    ]
    store._by_category_groups = {"filmes": [movie], "esportes": [sport]}
    store._all_channel_groups = [movie, sport]
    assert store.get_categories("functional") == [{"slug": "esportes", "count": 1}]
    assert store.get_categories("none") == []
    assert (
        store.get_channel_groups(playlists="us-sports")["groups"][0]["display_name"]
        == "NFL"
    )
    assert crs._playlists_payload(store)["playlists"][0]["live_entries"] == 1
    assert len(store.get_categories()) == 2


def test_legacy_radio_is_available_without_a_radio_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    monkeypatch.setattr(crs, "PROFILES_PATH", tmp_path / "profiles.json")
    playlist = tmp_path / "functional.m3u"
    playlist.write_text(
        '#EXTM3U\n#EXTINF:-1 group-title="Rádio",Rádio Teste\nhttps://tv.test/radio.mp3\n'
        '#EXTINF:-1 group-title="Esportes",Esporte Um\nhttps://tv.test/live.m3u8\n'
    )
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    result = store.get_channel_groups(category="radio", playlists="functional")
    assert [g["display_name"] for g in result["groups"]] == ["Rádio Teste"]
    assert store.get_channel_groups(category="radio", playlists="none")["groups"] == []


def test_state_cards_keep_only_same_state_playback_variants(tmp_path, monkeypatch):
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    path = tmp_path / "normalized.m3u"
    cases = [
        ("Globo PE HD", ""),
        ("Globo FHD", "PE"),
        ("Globo [ES]", ""),
        ("Globo", "GO"),
        ("Globo", ""),
        ("Globo (SP)", ""),
        ("Globo RJ HD", ""),
        ("Globo SP FHD", ""),
        ("Globo", "RJ"),
    ]
    path.write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 tvg-country="BR" tvg-state="{uf}" tvg-id="globo.br",{title}\nhttps://regional.example/{i}\n'
            for i, (title, uf) in enumerate(cases)
        )
    )
    output = tmp_path / "index.db"
    builder.build(path, path, None, tmp_path / "x.json", output, "states")
    loaded = ci.load(output)
    assert loaded is not None
    assert len(loaded.cards) == 6
    assert {
        card.name: {v["url"].split("/")[-1] for v in card.variants}
        for card in loaded.cards
    } == {
        "Globo PE": {"0", "1"},
        "Globo ES": {"2"},
        "Globo GO": {"3"},
        "Globo": {"4"},
        "Globo SP": {"5", "7"},
        "Globo RJ": {"6", "8"},
    }
    assert all(v["country"] == "BR" for card in loaded.cards for v in card.variants)


def test_reviewed_sports_survive_scope_and_us_view(project_env, tmp_path, monkeypatch):
    import iptv_pipeline as pipeline

    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    names = [
        "XFC TV | Distro TV",
        "SportsGrid • Esportes",
        "Wired2Fish TV | Plex",
        "Shooting Sports Life (720p)",
        "Willow 2",
        "NBA TV",
        "Impact Wrestling",
        "XFC TV LATAM",
        "Willow 2",
        "SportsGrid",
        "Willow Creek",
        "XFC TV",
    ]
    blocks, rows = [], []
    for i, title in enumerate(names):
        url = f"https://sport.example/{i}"
        attrs = {8: 'tvg-country="MX"', 9: 'tvg-country="CA"'}.get(i, "")
        blocks.append(f'#EXTINF:-1 group-title="Geral" {attrs},{title}\n{url}\n')
        if i != 11:
            rows.append("us|" + pipeline._variant_country_key(url, title))
    pipeline.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    pipeline.CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    (pipeline.CONFIG_DIR / "variant_countries.txt").write_text("\n".join(rows))
    (pipeline.CURRENT_DIR / "master.m3u").write_text("#EXTM3U\n" + "".join(blocks))
    pipeline.normalize_playlist(scope="linear")
    playlist = pipeline.CURRENT_DIR / "normalized.m3u"
    expected = {f"https://sport.example/{i}" for i in range(7)}
    assert {e.url for e in pipeline.iter_playlist_file(playlist)} == expected
    output = tmp_path / "index.db"
    builder.build(playlist, playlist, None, tmp_path / "empty.json", output, "sports")
    index = ci.load(output)
    assert index is not None
    assert crs._live_view(index, frozenset(), frozenset(), True).urls == expected


def test_facets_survive_more_than_one_cache_of_searches(index):
    expected = index.facets(ci.Filters())
    for n in range(256):
        index.facets(ci.Filters(query=f"ausente{n}"))
    assert index.facets(ci.Filters()) == expected


def test_load_tolerates_index_removed_between_stat_and_open(tmp_path, monkeypatch):
    path = tmp_path / "index.db"
    path.touch()
    connect = ci.sqlite3.connect

    def disappear(*args, **kwargs):
        path.unlink()
        return connect(*args, **kwargs)

    monkeypatch.setattr(ci.sqlite3, "connect", disappear)
    assert ci.load(path) is None
    assert not path.exists()


@pytest.mark.parametrize(
    ("title", "genre", "expected"),
    [
        ("Canal Teste", "series", "series"),
        ("Canal Teste 24h", "", "series"),
        ("Futebol", "", "esportes"),
    ],
)
def test_unknown_reference_category_falls_back_to_programming(title, genre, expected):
    channel = dict(title=title, raw_title=title, group="", source="", url="")
    reference = channel_reference.Resolution(categories=("unknown",))
    profiles = [("filmes-series", {"include": ["canal"]})]
    assert builder.channel_genre(channel, reference, profiles, genre) == expected


def test_repeated_channel_with_implicit_source_has_one_variant(tmp_path, monkeypatch):
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    playlist = tmp_path / "lista.m3u"
    playlist.write_text(
        "#EXTM3U\n" + "#EXTINF:-1,Canal Único\nhttps://tv.test/unico.ts\n" * 2
    )
    output = tmp_path / "index.db"
    builder.build(playlist, playlist, None, tmp_path / "profiles.json", output, "run")
    index = ci.load(output)
    assert index is not None
    card, variants = index.query(ci.Filters()).cards[0]
    assert len(index.cards) == 1 and len(variants) == 1
    assert variants[0]["url"] == "https://tv.test/unico.ts"


def test_verify_cli_reports_missing_default_index(tmp_path, monkeypatch, capsys):
    import runpy
    import sys

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["channel_index_build", "--verify", "--run-id", "run"]
    )
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(builder.__file__, run_name="__main__")
    assert exc.value.code == 2
    assert "índice" in capsys.readouterr().err


def test_playlist_does_not_export_unsupported_headers():
    variant = _variant("live")
    variant["headers"]["Origin"] = "https://example.invalid"
    card = ci.Card("TV", "TV", "TV", "esportes", (), False, "", [], [variant])
    text = crs._index_m3u(ci.ChannelIndex([card], {}), {})
    assert "#EXTVLCOPT:http-user-agent=UA" in text
    assert "example.invalid" not in text


@pytest.mark.parametrize("indexed", [False, True])
def test_missing_playlist_does_not_claim_a_live_count(
    indexed, index, tmp_path, monkeypatch
):
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    monkeypatch.setattr(crs, "PROFILES_PATH", tmp_path / "profiles.json")
    monkeypatch.setattr(
        crs, "_active_channel_index", lambda: index if indexed else None
    )
    row = crs._playlists_payload(crs.ChannelStore())["playlists"][0]
    assert row["entries"] is None and "live_entries" not in row
