"""Testes do agrupamento de canais por nome-base + variantes (control_room_server)."""

from __future__ import annotations

import collections
import json
from pathlib import Path

import pytest

import control_room_server as crs

_PARITY_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "channel_grouping_parity.json"
)


def _ch(
    title: str,
    url: str,
    source: str = "src",
    logo: str = "",
    logo_candidates: list[str] | None = None,
) -> dict:
    """Constrói um channel dict como o ChannelStore produz."""
    return {
        "id": crs._channel_id(url),
        "title": title,
        "url": url,
        "logo": logo,
        "group": "Esportes",
        "source": source,
        "quality": crs._detect_quality(title),
        "tvg_id": "",
        "logo_candidates": logo_candidates or ([logo] if logo else []),
    }


# ── _channel_base_name ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "title, expected",
    [
        ("ESPN HD", "ESPN"),
        ("ESPN HD [ALTER]", "ESPN"),
        ("ESPN SD", "ESPN"),
        ("ESPN 4K", "ESPN"),
        ("ESPN2 HD", "ESPN 2"),
        ("ESPN 2 HD", "ESPN 2"),
        ("ESPN3 SD", "ESPN 3"),
        ("ESPN6 HD [ALTER]", "ESPN 6"),
        ("COMBATE HD", "COMBATE"),
        ("COMBATE HD²", "COMBATE"),
        ("PREMIERE CLUBES HD²", "PREMIERE CLUBES"),
        ("CAZÉ TV FHD", "CAZE TV"),
        ("GE TV FHD (SAMSUNGTV)", "GE TV"),
        ("GE TV HD (TCL TV)", "GE TV"),
        ("SPORTV 2 HD", "SPORTV 2"),
        # Zero à esquerda: a fonte numera a família inteira, inclusive o canal 1.
        ("Sportv 01 UHD", "SPORTV"),
        ("Sportv 02 FHD", "SPORTV 2"),
        ("Espn 01 SD", "ESPN"),
        ("Premiere 03 Clubes HD", "PREMIERE 3 CLUBES"),
        # Número sem zero continua identificando outro canal.
        ("Arte 1 HD", "ARTE 1"),
    ],
)
def test_channel_base_name(title, expected):
    assert crs._channel_base_name(title) == expected


def test_padded_channel_number_merges_with_the_unpadded_spelling():
    """ "Sportv 01" é o SporTV e "Sportv 02" é o SPORTV 2 — não cards paralelos."""
    assert crs._channel_group_key("Sportv 01 UHD") == crs._channel_group_key(
        "SPORTV HD"
    )
    assert crs._channel_group_key("Sportv 02 FHD") == crs._channel_group_key(
        "SPORTV 2 HD"
    )
    assert crs._channel_display_name("Sportv 01 UHD") == "Sportv"


def test_premiere_clubes_aliases_land_on_a_single_group():
    """Premiere Clubes = Premiere 1 = Premiere 01 Clubes = Premiere FC."""
    aliases = (
        "Premiere Clubes 4K",
        "Premiere 1 HD²",
        "Premiere 01 Clubes FHD",
        "Premiere FC HD",
    )
    assert len({crs._channel_group_key(title) for title in aliases}) == 1
    # Os demais canais também casam com e sem o sufixo "Clubes".
    assert crs._channel_group_key("Premiere 02 Clubes SD") == crs._channel_group_key(
        "PREMIERE 2 FHD"
    )
    # Sem número nem sufixo não dá para afirmar que é o canal 1.
    assert crs._channel_group_key("Premiere HD") != crs._channel_group_key(
        "Premiere Clubes HD"
    )
    # Marcas vizinhas continuam intactas.
    assert crs._channel_group_key("Universal Premiere HD") == "UNIVERSALPREMIERE"
    assert crs._channel_group_key("PREMIERE MOSAICO") == "PREMIEREMOSAICO"


def _parity_cases() -> list[dict]:
    doc = json.loads(_PARITY_FIXTURE.read_text(encoding="utf-8"))
    return doc["cases"]


@pytest.mark.parametrize("case", _parity_cases(), ids=lambda c: c["title"][:40])
def test_grouping_parity_fixture_matches_the_producer(case):
    """A fixture lida pelo Android reflete o veredito atual deste módulo.

    O app Android agrupa o catálogo localmente (`ChannelGrouping.kt`), então a
    regra existe duas vezes. Este teste prova que a fixture não envelheceu; o
    espelho em `ChannelGroupingTest.kt` prova que o port concorda com ela.
    Regenerar: `.venv/bin/python tools/gen_grouping_parity_fixture.py`.
    """
    clean = crs._clean_title(case["title"])
    assert clean == case["clean_title"]
    assert crs._channel_group_key(clean) == case["group_key"]
    assert crs._channel_base_name(clean) == case["base_name"]
    assert crs._channel_brand(clean) == case["brand"]
    assert crs._channel_display_name(clean) == case["display_name"]


def test_espn_and_espn2_are_different_groups():
    assert crs._channel_base_name("ESPN HD") != crs._channel_base_name("ESPN2 HD")


def test_clean_title_removes_enriched_suffix_after_mojibake_fix():
    assert (
        crs._clean_title("ESPN (720p) â\x80¢ Esportes â\x80¢ iptv-org-br")
        == "ESPN (720p)"
    )


def test_country_prefix_unifies_brand_but_not_channel_identity():
    assert crs._channel_brand("BR: ESPN 2 HD") == "ESPN"
    assert crs._channel_display_name("BR: ESPN 2 HD") == "ESPN 2"
    # Edição brasileira não é a mesma programação da edição sem país.
    assert crs._channel_group_key("BR: ESPN 2 HD") != crs._channel_group_key(
        "ESPN 2 HD"
    )


def test_country_suffix_separates_editions_without_splitting_the_brand():
    """ "Dazn 01 Br" e "Dazn 01 Pt" são edições do mesmo canal, não marcas novas."""
    assert crs._channel_brand("Dazn 01 Br HD") == "DAZN"
    assert crs._channel_brand("Dazn 01 Pt HD") == "DAZN"
    # O país sai do nome do card: quem sinaliza a edição é o distintivo.
    assert crs._channel_display_name("Dazn 01 Br HD") == "Dazn"
    assert crs._infer_channel_country("Dazn 01 Br HD") == "BR"
    # Mas a programação é outra: os cards continuam separados.
    assert crs._channel_group_key("Dazn 01 Br HD") != crs._channel_group_key(
        "Dazn 01 Pt HD"
    )
    # Sufixo com dois-pontos e sufixo solto descrevem a mesma edição.
    assert crs._channel_group_key("Dazn 02 Br HD") == crs._channel_group_key(
        "BR: Dazn 2"
    )


@pytest.mark.parametrize(
    "title, expected",
    [
        # Sigla de país de duas letras no fim vira edição.
        ("Dazn 01 Br", ("BR", "Dazn 01")),
        ("Canal 5 MX", ("MX", "Canal 5")),
        # Nome por extenso é nome, não país.
        ("TV Brasil", ("", "TV Brasil")),
        ("RTP Portugal", ("", "RTP Portugal")),
        # Sigla desconhecida fica no nome.
        ("Kanal D RO", ("", "Kanal D RO")),
        # Sigla sozinha é o próprio nome do canal.
        ("BR", ("", "BR")),
    ],
)
def test_strip_country_suffix(title, expected):
    assert crs._strip_country_suffix(title) == expected


@pytest.mark.parametrize(
    "title, expected",
    [
        # Carimbo de idioma/gênero/provedor: fica só o nome real.
        ("EN | Play TV", ("", "Play TV")),
        ("ENT | COLORS HD", ("", "COLORS HD")),
        ("MIXER | ESPN", ("", "ESPN")),
        # Carimbo que é país sai como país em vez de ser descartado.
        ("AR | SEE TV", ("AR", "SEE TV")),
        # Sentido oposto: nome + país. Cortar deixaria o grupo "CL".
        ("ADN | CL", ("", "ADN | CL")),
        # Prefixo longo demais ou com pontuação não é carimbo.
        ("24/7 | Friends", ("", "24/7 | Friends")),
        ("Discovery | Turbo", ("", "Discovery | Turbo")),
        # Sem barra, nada muda.
        ("ESPN HD", ("", "ESPN HD")),
    ],
)
def test_split_pipe_prefix(title, expected):
    assert crs._split_pipe_prefix(title) == expected


def test_pipe_stamp_does_not_orphan_the_channel_from_its_brand():
    """ "MIXER | ESPN" é o ESPN dessa fonte, não um card chamado "MIXER | ESPN"."""
    assert crs._channel_group_key("MIXER | ESPN") == crs._channel_group_key("ESPN HD")
    assert crs._channel_brand("EN | Play TV") == "PLAY TV"
    # Carimbo de país casa com a grafia de dois-pontos da mesma edição.
    assert crs._channel_group_key("AR | SEE TV") == crs._channel_group_key("AR: SEE TV")


def test_premiere_clubes_and_numbered_channels_share_the_premiere_brand():
    assert crs._channel_brand("PREMIERE 4 HD") == "PREMIERE"
    assert crs._channel_brand("BR: Premiere Clubes HD") == "PREMIERE"
    assert crs._channel_brand("Premiere FC HD") == "PREMIERE"
    assert crs._channel_display_name("BR: Premiere Clubes HD") == "Premiere Clubes"


def test_band_sports_spelling_variants_share_brand_and_group():
    aliases = ("Band Sports HD", "BandSports HD", "BANDSPORTS HD", "Band Esporte HD")
    assert {crs._channel_brand(title) for title in aliases} == {"BAND SPORTS"}
    assert len({crs._channel_group_key(title) for title in aliases}) == 1
    assert crs._channel_group_key("Band Sports 2 HD") != crs._channel_group_key(
        "Band Sports HD"
    )


def test_espn2_spacing_variants_merge():
    assert crs._channel_base_name("ESPN2 HD") == crs._channel_base_name("ESPN 2 SD")


# ── _build_channel_groups ───────────────────────────────────────────────────


def test_groups_collapse_quality_and_source_variants():
    channels = [
        _ch("ESPN HD", "http://a/espn-hd", "fonte-a"),
        _ch("ESPN HD [ALTER]", "http://b/espn-hd-alt", "fonte-a"),
        _ch("ESPN SD", "http://c/espn-sd", "fonte-b"),
        _ch("ESPN 4K", "http://d/espn-4k", "fonte-a"),
        _ch("ESPN2 HD", "http://e/espn2-hd", "fonte-a"),
        _ch("ESPN 2 SD", "http://f/espn2-sd", "fonte-b"),
    ]
    groups = crs._build_channel_groups(channels)
    by_name = {g["display_name"]: g for g in groups}

    assert set(by_name) == {"ESPN", "ESPN 2"}
    espn = by_name["ESPN"]
    assert espn["variant_count"] == 4
    # Variante primária = melhor qualidade (4K).
    assert espn["primary"]["quality"] == "4K"
    assert espn["quality"] == "4K"
    assert by_name["ESPN 2"]["variant_count"] == 2


def test_groups_dedup_same_url():
    channels = [
        _ch("ESPN HD", "http://a/espn", "fonte-a"),
        _ch("ESPN HD", "http://a/espn", "fonte-a"),  # URL duplicada
    ]
    groups = crs._build_channel_groups(channels)
    assert len(groups) == 1
    assert groups[0]["variant_count"] == 1


def test_groups_preserve_first_seen_order():
    channels = [
        _ch("BAND SPORTS HD", "http://1", "a"),
        _ch("ESPN HD", "http://2", "a"),
        _ch("CANAL OFF HD", "http://3", "a"),
    ]
    names = [g["display_name"] for g in crs._build_channel_groups(channels)]
    assert names == ["BAND SPORTS", "ESPN", "CANAL OFF"]


def test_group_picks_first_non_empty_logo():
    channels = [
        _ch("ESPN HD", "http://1", "a", logo=""),
        _ch("ESPN SD", "http://2", "a", logo="http://logo/espn.png"),
    ]
    groups = crs._build_channel_groups(channels)
    assert groups[0]["logo"] == "http://logo/espn.png"


def test_group_aggregates_logo_candidates_and_uses_first_as_fallback():
    channels = [
        _ch(
            "ESPN HD",
            "http://1",
            "a",
            logo="",
            logo_candidates=["https://cdn.example/espn-a.png"],
        ),
        _ch(
            "ESPN SD",
            "http://2",
            "b",
            logo="",
            logo_candidates=[
                "https://cdn.example/espn-a.png",
                "https://cdn.example/espn-b.png",
            ],
        ),
    ]

    groups = crs._build_channel_groups(channels)

    assert groups[0]["logo"] == "https://cdn.example/espn-a.png"
    assert groups[0]["logo_candidates"] == [
        "https://cdn.example/espn-a.png",
        "https://cdn.example/espn-b.png",
    ]
    assert groups[0]["variants"][1]["logo_candidates"] == [
        "https://cdn.example/espn-a.png",
        "https://cdn.example/espn-b.png",
    ]


def test_group_prefers_explicit_logo_over_an_earlier_generated_fallback():
    groups = crs._build_channel_groups(
        [
            _ch(
                "ESPN HD",
                "http://1",
                "a",
                logo_candidates=["https://fallback.example/espn.png"],
            ),
            _ch(
                "ESPN SD",
                "http://2",
                "b",
                logo="https://playlist.example/espn.png",
            ),
        ]
    )

    assert groups[0]["logo"] == "https://playlist.example/espn.png"


@pytest.mark.parametrize(
    "title, brand",
    [
        ("ESPN HD", "ESPN"),
        ("ESPN2 HD", "ESPN"),
        ("ESPN6 SD", "ESPN"),
        ("SPORTV 2 HD", "SPORTV"),
        ("PREMIERE 3 HD", "PREMIERE"),
        ("BAND SPORTS HD", "BAND SPORTS"),
        ("GE TV HD (TCL TV)", "GE TV"),
    ],
)
def test_channel_brand(title, brand):
    assert crs._channel_brand(title) == brand


def test_group_exposes_brand():
    groups = crs._build_channel_groups(
        [_ch("ESPN 2 HD", "http://1"), _ch("ESPN 2 SD", "http://2")]
    )
    assert groups[0]["brand"] == "ESPN"
    assert groups[0]["display_name"] == "ESPN 2"


def test_group_exposes_detected_country_for_card_badge():
    channel = _ch("BR: ESPN 2 HD", "http://1")
    channel["catalog"] = {"country": "BR"}

    group = crs._build_channel_groups([channel])[0]

    assert group["brand"] == "ESPN"
    assert group["display_name"] == "ESPN 2"
    assert group["country"] == "BR"


def test_variant_label_includes_quality_and_source():
    ch = _ch("ESPN HD [ALTER]", "http://1", "br-rcrodrigues")
    label = crs._variant_label(ch)
    assert "HD" in label and "br-rcrodrigues" in label and "[ALTER]" in label


# ── get_category_brands ─────────────────────────────────────────────────────


def test_get_category_brands_aggregates_and_sorts(monkeypatch):
    store = crs.ChannelStore()
    groups = crs._build_channel_groups(
        [
            _ch("ESPN HD", "http://1"),
            _ch("ESPN 2 HD", "http://2"),
            _ch("ESPN 3 HD", "http://3"),
            _ch("SPORTV HD", "http://4"),
            _ch("SPORTV 2 HD", "http://5"),
            _ch("BAND SPORTS HD", "http://6"),
        ]
    )
    # Injeta direto o índice pré-computado e neutraliza refresh().
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {"esportes": groups}

    result = store.get_category_brands("esportes")
    assert result["category"] == "esportes"
    brands = result["brands"]
    # Ordenado por contagem desc: ESPN(3) > SPORTV(2) > BAND SPORTS(1)
    assert brands[0] == {"brand": "ESPN", "count": 3}
    assert brands[1] == {"brand": "SPORTV", "count": 2}
    assert {"brand": "BAND SPORTS", "count": 1} in brands


def test_group_search_matches_variant_titles_and_brand(monkeypatch):
    """O card exibe uma grafia só; a busca precisa enxergar todas as variantes."""
    store = crs.ChannelStore()
    groups = crs._build_channel_groups(
        [
            _ch("Premiere 1 HD", "http://1"),
            _ch("Premiere Clubes 4K", "http://2"),
            _ch("Sportv 01 HD", "http://3", source="descoberta"),
        ]
    )
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {"esportes": groups}

    def _names(query: str) -> list[str]:
        found = store.get_channel_groups("esportes", query=query)
        return [g["display_name"] for g in found["groups"]]

    assert len(_names("clubes")) == 1
    assert len(_names("premiere")) == 1
    assert _names("sportv") == ["Sportv"]
    assert _names("descoberta") == ["Sportv"]


def test_group_brand_filter_is_applied_server_side(monkeypatch):
    """Filtrar marca no cliente só alcançava as páginas já baixadas."""
    store = crs.ChannelStore()
    groups = crs._build_channel_groups(
        [_ch(f"Canal {i} HD", f"http://c{i}") for i in range(60)]
        + [
            _ch("SporTV HD", "http://sportv"),
            _ch("SporTV 2 HD", "http://sportv2"),
            _ch("SPORTV 4 HD", "http://sportv4"),
        ]
    )
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {"esportes": groups}

    found = store.get_channel_groups("esportes", brand="SPORTV", limit=60)
    assert found["total"] == 3
    assert [g["display_name"] for g in found["groups"]] == [
        "SporTV",
        "SporTV 2",
        "SPORTV 4",
    ]
    assert store.get_channel_groups("esportes", brand="marca inexistente")["total"] == 0


def test_get_category_brands_unknown_category(monkeypatch):
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {}
    assert store.get_category_brands("naoexiste") == {
        "category": "naoexiste",
        "brands": [],
    }


# ── _channel_group_key ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "title, expected",
    [
        # Grafias do mesmo canal espalhadas por fontes diferentes.
        ("CazeTV", "CAZETV"),
        ("Cazé TV", "CAZETV"),
        ("CAZÉ TV FHD", "CAZETV"),
        ("Caze TV (BR)", "CAZETV"),
        ("Cazetv 🇧🇷⚽️🎾🏐", "CAZETV"),
        ("Canal Goat", "CANALGOAT"),
        ("Canal Goat!", "CANALGOAT"),
        ("Canal Goat (BR)", "CANALGOAT"),
        ("Canal Goat (BR) alt H265", "CANALGOAT"),
        ("☆ DUCK TV 🇧🇷", "DUCKTV"),
        ("DUCKTV", "DUCKTV"),
    ],
)
def test_channel_group_key_merges_spelling_variants(title, expected):
    assert crs._channel_group_key(title) == expected


@pytest.mark.parametrize(
    "left, right",
    [
        # Colar espaços não pode fundir canais distintos.
        ("SporTV", "Sport TV"),
        # `+` faz parte do nome: METV+ é outro canal.
        ("ME TV", "METV+"),
        ("&TV", "TV"),
        # NFKD decompõe Ⓢ em S: sem cuidado, o XSport ucraniano virava XSPORTS.
        ("XSport Ⓢ", "XSPORTS"),
        # O número do canal continua significativo.
        ("ESPN", "ESPN 2"),
    ],
)
def test_channel_group_key_keeps_distinct_channels_apart(left, right):
    assert crs._channel_group_key(left) != crs._channel_group_key(right)


def test_group_merges_variants_from_distinct_sources():
    channels = [
        _ch("CAZÉ TV FHD", "http://a/1", source="br-billy-krek"),
        _ch("CazeTV (1080i)", "http://b/2", source="br-iptv-org-por"),
        _ch("Cazetv 🇧🇷⚽️🎾🏐", "http://c/3", source="br-iprtl-freetv"),
        _ch(
            "CazéTV", "http://d/4", source="br-tenorioabs", logo="http://logo/caze.png"
        ),
    ]
    groups = crs._build_channel_groups(channels)
    assert len(groups) == 1
    assert groups[0]["key"] == "CAZETV"
    assert len(groups[0]["variants"]) == 4
    # A logo de qualquer variante serve o grupo inteiro.
    assert groups[0]["logo"] == "http://logo/caze.png"


def test_brand_still_groups_channel_families():
    # A chave agressiva não pode estragar a família da sidebar.
    assert crs._channel_brand("ESPN 2 HD") == crs._channel_brand("ESPN 6 HD") == "ESPN"


# ── _pick_group_label ───────────────────────────────────────────────────────


def test_pick_group_label_prefers_genre_over_country():
    votes = collections.Counter({"Brasil": 3, "Esportes": 1})
    assert crs._pick_group_label(votes) == "Esportes"


def test_pick_group_label_prefers_genre_over_fallback():
    votes = collections.Counter({"Geral": 5, "Notícias": 1})
    assert crs._pick_group_label(votes) == "Notícias"


def test_pick_group_label_uses_most_voted_genre():
    votes = collections.Counter({"Esportes": 3, "Filmes": 1, "Brasil": 9})
    assert crs._pick_group_label(votes) == "Esportes"


def test_pick_group_label_breaks_ties_alphabetically():
    # Sem desempate estável, o rótulo dependeria da ordem de leitura das fontes.
    votes = collections.Counter({"Filmes": 2, "Esportes": 2})
    assert crs._pick_group_label(votes) == "Esportes"


def test_pick_group_label_falls_back_to_country_when_no_genre():
    votes = collections.Counter({"Brasil": 2, "Portugal": 1})
    assert crs._pick_group_label(votes) == "Brasil"


def test_pick_group_label_empty():
    assert crs._pick_group_label(collections.Counter()) == ""


def test_group_recovers_genre_from_a_sibling_variant():
    channels = [
        _ch("CAZÉ TV FHD", "http://a/1", source="br-billy-krek"),
        _ch("CazeTV (1080i)", "http://b/2", source="br-iptv-org-por"),
    ]
    # A fonte que arquivou o canal em "TCL Brasil" caiu no rótulo de país.
    channels[0]["group"] = "Brasil"
    channels[1]["group"] = "Esportes"
    groups = crs._build_channel_groups(channels)
    assert len(groups) == 1
    assert groups[0]["group"] == "Esportes"


# ── _pick_display_name ──────────────────────────────────────────────────────


def test_pick_display_name_prefers_the_cleanest_variant():
    assert (
        crs._pick_display_name(["Cazetv 🇧🇷⚽️🎾🏐", "CazeTV", "☆ Caze TV"]) == "CazeTV"
    )


def test_pick_display_name_keeps_legitimate_accents():
    # Acento não é enfeite: só emoji e símbolo decorativo contam como ruído.
    assert crs._pick_display_name(["Cazé TV", "Cazetv 🇧🇷"]) == "Cazé TV"


def test_pick_display_name_is_stable_without_decoration():
    assert crs._pick_display_name(["ESPN 3", "ESPN 3"]) == "ESPN 3"


def test_pick_display_name_empty():
    assert crs._pick_display_name([]) == ""


def test_group_display_name_avoids_decorated_variant():
    channels = [
        _ch("Cazetv 🇧🇷⚽️🎾🏐", "http://a/1", source="br-iprtl-freetv"),
        _ch("CazeTV (1080i)", "http://b/2", source="br-iptv-org-por"),
    ]
    groups = crs._build_channel_groups(channels)
    assert len(groups) == 1
    assert groups[0]["display_name"] == "CazeTV"
