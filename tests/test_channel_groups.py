"""Testes do agrupamento de canais por nome-base + variantes (control_room_server)."""

from __future__ import annotations

import collections
import json
from pathlib import Path

import pytest

import channel_families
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


@pytest.mark.parametrize(
    "numbered, canonical",
    [
        ("802 Desimpedidos", "Desimpedidos"),
        ("2312 Desimpedidos (BR) alt H265", "Desimpedidos (BR) alt H265"),
        ("10022 Desimpedidos H265 (BR)", "Desimpedidos H265 (BR)"),
        ("805 CANAL GOAT", "CANAL GOAT"),
        ("1073 Glory Kick Boxing (BR)", "Glory Kick Boxing (BR)"),
        ("2328 Tennis TV Classics (BR)", "Tennis TV Classics (BR)"),
    ],
)
def test_fast_channel_numbers_are_source_variants(numbered, canonical):
    assert crs._clean_title(numbered) == canonical
    assert crs._channel_group_key(numbered) == crs._channel_group_key(canonical)
    assert crs._channel_brand(numbered) == crs._channel_brand(canonical)
    assert crs._channel_display_name(numbered) == crs._channel_display_name(canonical)
    groups = crs._build_channel_groups(
        [_ch(numbered, "http://one"), _ch(canonical, "http://two")]
    )
    assert len(groups) == 1
    assert len(groups[0]["variants"]) == 2


@pytest.mark.parametrize(
    "title", ["360 TuneBox", "1001 Noites", "24 Kitchen", "ESPN 2", "Canal Goat 3"]
)
def test_fast_number_cleanup_preserves_editorial_numbers(title):
    assert crs._clean_title(title) == title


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
    assert crs._title_group_country(clean) == case["edition"]
    assert crs._channel_base_name(clean) == case["base_name"]
    assert crs._channel_brand(clean) == case["brand"]
    assert crs._channel_display_name(clean) == case["display_name"]
    assert crs._pick_display_name([case["display_name"]]) == case["card_name"]
    family = channel_families.family_for_key(case["group_key"])
    assert (family.id if family else "") == case["family"]


def test_grouping_parity_fixture_card_names_match_the_producer():
    """CAT-08: nome do card de grupos com várias grafias, lido pelo Android."""
    doc = json.loads(_PARITY_FIXTURE.read_text(encoding="utf-8"))
    groups = doc["groups"]
    assert len(groups) >= 10
    by_key = {group["group_key"]: group for group in groups}
    # Casos de 2026-12-09: enfeite nas pontas e a grafia mais limpa vence.
    assert by_key["DRIVECHANNEL"]["card_name"] == "Drive Channel"
    assert by_key["CAZETV"]["card_name"] == "CazeTV"
    for group in groups:
        names = [
            crs._channel_display_name(crs._clean_title(title))
            for title in group["titles"]
        ]
        assert crs._pick_display_name(names) == group["card_name"], group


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
    # Um card por canal (decisão de 2026-12-08): a edição brasileira e a sem
    # país são o mesmo card; o país vira a edição da fonte.
    assert crs._channel_group_key("BR: ESPN 2 HD") == crs._channel_group_key(
        "ESPN 2 HD"
    )
    assert crs._title_group_country("BR: ESPN 2 HD") == "BR"
    assert crs._title_group_country("ESPN 2 HD") == ""


def test_infer_channel_country_uses_group_code_and_tvg_id_token():
    """Mesma correção do catálogo, no servidor que monta o card do Hub."""
    # Grupo que é exatamente a sigla do mercado.
    assert crs._infer_channel_country("FOX Sports", "", "LN_2D77A7BA", "US") == "US"
    # Último token do tvg-id no formato das fontes agregadoras.
    assert (
        crs._infer_channel_country(
            "fubo Sports", "", "br-tenorioabs-fubo-sports-us", ""
        )
        == "US"
    )
    # Rótulo de 2 letras fora do conjunto curado não vira bandeira ("TV" é
    # Tuvalu na tabela ISO, mas aqui é só o nome do grupo).
    assert crs._infer_channel_country("ESPN Deportes", "", "", "TV") == ""
    # Sem nenhum sinal, continua vazio em vez de adivinhar.
    assert crs._infer_channel_country("Canal Qualquer", "", "", "Esportes") == ""


def test_country_suffix_separates_editions_without_splitting_the_brand():
    """ "Dazn 01 Br" e "Dazn 01 Pt" são edições do mesmo canal, não marcas novas."""
    assert crs._channel_brand("Dazn 01 Br HD") == "DAZN"
    assert crs._channel_brand("Dazn 01 Pt HD") == "DAZN"
    # O país sai do nome do card: quem sinaliza a edição é o distintivo.
    assert crs._channel_display_name("Dazn 01 Br HD") == "Dazn"
    assert crs._infer_channel_country("Dazn 01 Br HD") == "BR"
    # Um card por canal: o país vira a edição escolhida dentro do card.
    assert crs._channel_group_key("Canal 5 MX") == crs._channel_group_key("Canal 5 CO")
    assert crs._title_group_country("Canal 5 MX") == "MX"
    # O DAZN é exceção a pedido do usuário: toda edição vai para o card BR.
    assert crs._channel_group_key("Dazn 01 Br HD") == crs._channel_group_key(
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
    # Band Sports e ESPN são famílias padronizadas: nome oficial no card.
    assert names == ["BandSports", "ESPN", "Canal OFF"]


def test_group_picks_first_non_empty_logo():
    channels = [
        _ch("CANAL TESTE HD", "http://1", "a", logo=""),
        _ch("CANAL TESTE SD", "http://2", "a", logo="http://logo/espn.png"),
    ]
    groups = crs._build_channel_groups(channels)
    assert groups[0]["logo"] == "http://logo/espn.png"


def test_group_aggregates_logo_candidates_and_uses_first_as_fallback():
    channels = [
        _ch(
            "CANAL TESTE HD",
            "http://1",
            "a",
            logo="",
            logo_candidates=["https://cdn.example/espn-a.png"],
        ),
        _ch(
            "CANAL TESTE SD",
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
                "CANAL TESTE HD",
                "http://1",
                "a",
                logo_candidates=["https://fallback.example/espn.png"],
            ),
            _ch(
                "CANAL TESTE SD",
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
        ("GE TV HD (TCL TV)", "GE"),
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
    # HUB-09: o nome técnico da fonte vira nome legível.
    assert label == "HD · Rcrodrigues [ALTER]"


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
    assert brands[0] == {"brand": "ESPN", "count": 3, "kind": "brand"}
    assert brands[1] == {"brand": "SPORTV", "count": 2, "kind": "brand"}
    assert {"brand": "BAND SPORTS", "count": 1, "kind": "brand"} in brands


def _country_ch(title: str, url: str, country: str = "") -> dict:
    channel = _ch(title, url)
    channel["catalog"] = {"country": country} if country else {}
    return channel


def test_country_editions_share_one_card_brazil_first() -> None:
    """Um card por canal: a edição é da fonte, e a brasileira abre primeiro."""
    groups = crs._build_channel_groups(
        [
            _country_ch("Dazn 02 HD", "http://1", "br"),
            _country_ch("Dazn 02 Br HD", "http://2", "br"),
            _country_ch("Dazn Sports 2", "http://3", "br"),
            _country_ch("Dazn 02 Pt HD", "http://4", "br"),
            _country_ch("ESPN BRASIL 4", "http://5"),
            _country_ch("ESPN 4", "http://6", "br"),
        ]
    )
    by_key = {group["key"]: len(group["variants"]) for group in groups}
    assert by_key == {"DAZN2": 4, "ESPN4": 2}
    assert {group["brand"] for group in groups} == {"DAZN", "ESPN"}
    # DAZN é forçado ao Brasil; o título vence o país do catálogo.
    dazn = next(group for group in groups if group["key"] == "DAZN2")
    assert {variant["country"] for variant in dazn["variants"]} == {"BR"}
    assert dazn["country"] == "BR" and dazn["countries"] == ["BR"]


def test_one_card_lists_every_edition_and_opens_the_brazilian_one() -> None:
    groups = crs._build_channel_groups(
        [
            _country_ch("ESPN 2 SD", "http://ar", "ar"),
            _country_ch("ESPN 2 Latin America FHD", "http://lat", "us"),
            _country_ch("ESPN 2 HD", "http://sem"),
            _country_ch("ESPN 2 HD", "http://br", "br"),
            _country_ch("3 ESPN 2._a0u 2", "http://lixo"),
            _country_ch("ESPN 2-IXP", "http://ixp"),
        ]
    )
    assert len(groups) == 1
    espn2 = groups[0]
    assert espn2["display_name"] == "ESPN 2"
    assert espn2["countries"] == ["BR", "", "LATAM", "AR"]
    # Abre na brasileira mesmo havendo FHD na latino-americana.
    assert espn2["country"] == "BR"
    assert espn2["primary"]["url"] == "http://br"
    assert [v["country"] for v in espn2["variants"]][:2] == ["BR", ""]
    # A família padronizada usa a logo oficial em todas as edições.
    assert espn2["logo"] == "https://img.nnl.pw/draco/espn-2.png"
    assert {v["logo"] for v in espn2["variants"]} == {espn2["logo"]}


def test_spelling_aliases_share_one_card() -> None:
    groups = crs._build_channel_groups(
        [
            _ch("DESEMPEDIDO FHD", "http://1"),
            _ch("Desimpedidos ᴴᴰ 🟢", "http://2"),
            _ch("Pfc", "http://3"),
            _ch("Premiere Clubes", "http://4"),
        ]
    )
    assert sorted(len(group["variants"]) for group in groups) == [2, 2]
    names = sorted(group["display_name"] for group in groups)
    # O apelido nunca nomeia o card quando o nome oficial aparece.
    assert names[0].startswith("Desimpedidos")
    assert names[1] == "Premiere Clubes"
    assert {group["brand"] for group in groups} == {"DESIMPEDIDOS", "PREMIERE"}


def test_sport_facets_come_first_and_filter_groups(monkeypatch) -> None:
    groups = crs._build_channel_groups(
        [
            _ch("ESPN NBA", "http://1"),
            _ch("UFC Fight Pass", "http://2"),
            _ch("Combate HD", "http://3"),
            _ch("Premiere 2", "http://4"),
            _ch("NFL Network", "http://5"),
        ]
    )
    facets = crs._brand_facets(groups)
    sports = [facet for facet in facets if facet["kind"] == "sport"]
    assert [facet["brand"] for facet in sports] == ["Futebol", "NBA", "NFL", "Lutas"]
    assert next(f for f in sports if f["brand"] == "Lutas")["count"] == 2
    assert facets[len(sports)]["kind"] == "brand"

    store = crs.ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {"esportes": groups}
    store._all_channel_groups = groups
    page = store.get_channel_groups(category="esportes", brand="lutas")
    assert {group["display_name"] for group in page["groups"]} == {
        "UFC Fight Pass",
        "Combate",
    }


def test_title_country_beats_source_country() -> None:
    assert crs.title_country("Матч!Футбол 1🇷🇺") == "ru"
    assert crs.title_country("SS Select 1 🇮🇳") == "in"
    assert crs.title_country("Kanal Україна") == "ua"
    assert crs.title_country("Desimpedidos (BR)") == "br"
    assert crs.title_country("AR: TyC Sports") == "ar"
    assert crs.title_country("Dazn 01 Pt HD") == "pt"
    assert crs.title_country("ESPN 2 HD") == ""
    assert crs._catalog_country("ru") == "RU"
    assert crs._catalog_country("EN") == ""
    # Sigla solta em título continua restrita à tabela curta.
    assert crs._country_code("ve") == ""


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
    # Família padronizada: o card leva o nome oficial.
    assert _names("sportv") == ["SporTV"]
    assert _names("descoberta") == ["SporTV"]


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
        "SporTV 4",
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
        # O número do canal continua significativo.
        ("ESPN", "ESPN 2"),
    ],
)
def test_channel_group_key_keeps_distinct_channels_apart(left, right):
    assert crs._channel_group_key(left) != crs._channel_group_key(right)


def test_group_merges_variants_from_distinct_sources():
    channels = [
        _ch("TNT Sports FHD", "http://a/1", source="br-billy-krek"),
        _ch("TNTSports (1080i)", "http://b/2", source="br-iptv-org-por"),
        _ch("Tnt Sports 🇧🇷⚽️🎾🏐", "http://c/3", source="br-iprtl-freetv"),
        _ch(
            "TNT Sports",
            "http://d/4",
            source="br-tenorioabs",
            logo="http://logo/tnt.png",
        ),
    ]
    groups = crs._build_channel_groups(channels)
    assert len(groups) == 1
    assert len(groups[0]["variants"]) == 4
    # A logo de qualquer variante serve o grupo inteiro (fora das famílias
    # com logo padronizada).
    assert groups[0]["logo"] == "http://logo/tnt.png"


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
    # CazéTV tem nome oficial numerado; a regra do nome mais limpo vale fora
    # das famílias padronizadas.
    assert groups[0]["display_name"] == "CazéTV 01"


def test_brazilian_families_share_key_name_and_logo() -> None:
    """Grafias, typos e rebatismos caem no card oficial com uma logo só."""
    groups = crs._build_channel_groups(
        [
            _country_ch("ESPN", "http://1", "br"),
            _country_ch("ESPN BRASIL 1", "http://2"),
            _country_ch("BR SPORT", "http://3", "br"),
            _country_ch("BR SPORT 2", "http://4"),
            _country_ch("Espn 2 HD", "http://5", "br"),
            _country_ch("sportv", "http://6", "br"),
            _country_ch("SPORTV 2 HD", "http://7", "br"),
            _country_ch("Premiere Clubes 2", "http://8", "br"),
            _country_ch("PFC 2", "http://9", "br"),
            _country_ch("PREMEIRE 2", "http://10", "br"),
            _country_ch("Pfc", "http://11", "br"),
            _country_ch("Cazé TV 01", "http://12", "br"),
            _country_ch("CAZE TV 2", "http://13"),
            _country_ch("Dazn 02 Pt HD", "http://14", "pt"),
            _country_ch("Dazn 02 HD", "http://15", "pt"),
        ]
    )
    by_key = {group["key"]: group for group in groups}
    assert len(by_key["ESPN"]["variants"]) == 3
    assert len(by_key["ESPN2"]["variants"]) == 2
    assert len(by_key["PREMIERE2"]["variants"]) == 3
    assert len(by_key["DAZN2"]["variants"]) == 2
    assert by_key["DAZN2"]["country"] == "BR"
    names = {key: group["display_name"] for key, group in by_key.items()}
    assert names["ESPN2"] == "ESPN 2"
    assert names["SPORTV"] == "SporTV"
    assert names["PREMIERE2"] == "Premiere 2"
    assert names["PREMIERECLUBES"] == "Premiere Clubes"
    assert names["CAZETV"] == "CazéTV 01"
    assert names["CAZETV2"] == "CazéTV 02"
    assert names["DAZN2"] == "DAZN 2"
    premiere_logo = crs._DRACO_LOGO.format("premiere")
    assert by_key["PREMIERE2"]["logo"] == premiere_logo
    assert {v["logo"] for v in by_key["PREMIERE2"]["variants"]} == {premiere_logo}
    assert by_key["PREMIERE2"]["primary"]["logo_candidates"][0] == premiere_logo
    assert by_key["ESPN2"]["logo"].endswith("/espn-2.png")
    assert by_key["DAZN2"]["logo"].endswith("/belgium/dazn-2-be.png")
    assert crs._canonical_presentation("BRDAZN7") == ("DAZN 7", "")


def test_premiere_rules_do_not_swallow_unrelated_names() -> None:
    assert crs._channel_group_key("Premiere") == "PREMIERE"
    assert crs._channel_group_key("Premier 2") == "PREMIER2"
    assert crs._channel_group_key("Premiere Clubes +") == "PREMIERECLUBES+"
    assert crs._channel_group_key("Premiere 02 Clubes") == "PREMIERE2"
    assert crs._channel_brand("BR SPORT 3") == "ESPN"
    assert crs._canonical_presentation("MXESPN2") is None
    assert crs._canonical_presentation("BRESPN7") == ("ESPN 7", "")


def test_channel_groups_sport_param_combines_with_brand(monkeypatch) -> None:
    groups = crs._build_channel_groups(
        [
            _ch("ESPN NBA", "http://1"),
            _ch("ESPN 2", "http://2"),
            _ch("NBA TV", "http://3"),
        ]
    )
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {"esportes": groups}
    store._all_channel_groups = groups
    page = store.get_channel_groups(category="esportes", sport="NBA")
    names = {group["display_name"] for group in page["groups"]}
    assert names == {"ESPN NBA", "NBA TV"}
    page = store.get_channel_groups(category="esportes", brand="NBA TV", sport="NBA")
    assert [group["display_name"] for group in page["groups"]] == ["NBA TV"]


def test_canonical_logos_pass_the_logo_proxy_allowlist(monkeypatch) -> None:
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._channels = []
    assert store.logo_allowed(crs._DRACO_LOGO.format("sportv"))
    assert store.logo_allowed(crs._DRACO_LOGO.format("premiere"))
    assert store.logo_allowed(f"{crs._TV_LOGO_RAW_BASE}/belgium/dazn-2-be.png")
    assert not store.logo_allowed("https://evil.test/logo.png")


def test_brazilian_sport_families_normalized_2026_09_30(monkeypatch) -> None:
    key = crs._channel_group_key
    # Versaletes não abrem card à parte do Globo/Record SP.
    assert key(crs._clean_title("Globo sᴘ ⚽️ 🇧🇷")) == "GLOBOSP"
    assert key(crs._clean_title("Record sᴘ")) == "RECORDSP"
    # XSport é o X Sports; o 2 continua separado.
    assert key("Xsport FHD") == key("X Sports") == "XSPORTS"
    assert key("X SPORTS 2") == "XSPORTS2"
    # "SportTV 1" é o Sport TV português, canal 1.
    assert key("SportTV 1") == key("Sport TV 01") == "SPORTTV"
    assert crs._canonical_presentation("BRBANDSPORTS") == (
        "BandSports",
        crs._DRACO_LOGO.format("band-sports"),
    )
    assert crs._canonical_presentation("BRXSPORTS2")[0] == "X Sports 2"
    assert crs._canonical_presentation("BRGLOBOSP") == (
        "Globo SP",
        crs._DRACO_LOGO.format("globo"),
    )
    assert crs._canonical_presentation("BRSPORTYNET3") == (
        "SportyNet 3",
        crs._SPORTYNET_LOGO,
    )
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._channels = []
    assert store.logo_allowed(crs._SPORTYNET_LOGO)
    assert store.logo_allowed(crs._DRACO_LOGO.format("x-sports"))


def test_foreign_editions_and_non_sport_channels() -> None:
    edition = crs._foreign_edition_country
    assert edition("SportTV 2", "BR") == "PT"
    assert edition("Eurosport 2 HD", "BR") == "EU"
    assert edition("Red Bull TV", "BR") == "GB"
    # País declarado por outra fonte não é trocado.
    assert edition("Eurosport 1 HD", "RU") == "RU"
    assert edition("SporTV 2", "BR") == "BR"

    sports = {"slug": "brasil-esportes", "include": ["esporte", "premiere"]}
    news = {"slug": "brasil-noticias", "include": ["noticia"]}
    universal = {**_ch("Universal Premiere HD", "http://1"), "group": "Brasil"}
    parana = {**_ch("TV Parana Turismo", "http://2"), "group": "✅ ESPORTES ESTADUAIS"}
    globo = {**_ch("Globo SP", "http://3"), "group": "All Sports"}
    for channel in (universal, parana, globo):
        assert not crs._profile_matches_channel(channel, sports)
    assert crs._fallback_category(
        globo, [("esportes", sports), ("noticias", news)]
    ) == ("noticias")
    assert crs._fallback_category(parana, [("esportes", sports)]) == ""


@pytest.mark.parametrize(
    ("title", "key", "name"),
    [
        ("Sportv 5 Sinal Extra", "BRSPORTV5", "SporTV 5"),
        ("NBA Pass 10", "BRNBALEAGUEPASS10", "NBA League Pass 10"),
        (
            "Mls 05 New York RB Vs Inter Miami 7 30 PM ET Sat",
            "BRMLSSEASONPASS5",
            "MLS Season Pass 5",
        ),
        ("Furacao TV", "BRREDEFURACAO", "Rede Furacão"),
        ("Hard Knocks Fight Championship", "BRHARDKNOCKSFIGHTING", None),
        ("Paulistao Play 02", "BRPAULISTAOPLAY2", "Paulistão Play 2"),
        ("Camp Alemao 01", "BRCAMPALEMAO", "Bundesliga"),
        ("Disney+ Tenis 02 HD", "BRDISNEY+TENIS2", "Disney+ Tênis 2"),
        ("Canal Goat 03", "BRCANALGOAT3", "Canal GOAT 3"),
    ],
)
def test_brazilian_sport_feeds_share_family_name_and_logo(
    title: str, key: str, name: str | None
) -> None:
    card_key = "BR" + crs._group_key_parts(crs._clean_title(title))[1]
    assert card_key == key
    presentation = crs._canonical_presentation(card_key)
    assert presentation is not None
    if name:
        assert presentation[0] == name


def test_borrowed_logo_is_dropped_and_sport_tags_cover_competitions() -> None:
    caze = "https://upload.wikimedia.org/x/1280px-Caz%C3%A9TV_logo.svg.png"
    assert crs._borrowed_logo("Copinha 01", caze)
    assert not crs._borrowed_logo("Caze TV 02", caze)
    assert crs._sport_tags("Superliga de Vôlei") == ("Vôlei",)
    assert "Futebol" in crs._sport_tags("Paulistão Play 2")
    assert "Lutas" in crs._sport_tags("FloGrappling")
    store = crs.ChannelStore()
    store._channels = []
    assert store.logo_allowed(crs._canonical_presentation("BRLNF2")[1])


def test_international_sport_brands_get_edition_and_logo() -> None:
    def card(title: str, country: str = "BR") -> str:
        clean = crs._clean_title(title)
        edition = crs._foreign_edition_country(clean, country)
        return edition + crs._group_key_parts(clean)[1]

    assert card("Hard Knocks") == card("Hard Knocks Fight Championship")
    assert card("Hard Knocks") == "CAHARDKNOCKSFIGHTING"
    assert card("TNA Wrestling") == "USTNAWRESTLING"
    assert card("Flograppliing Eventos") == "USFLOGRAPPLING"
    assert card("SportOutdoor.TV") == "ITSPORTOUTDOORTV"
    assert crs._channel_group_key("801 NSports") == "NSPORTS"
    assert crs._title_group_country("801 NSports") == "BR"
    for key in ("BRNSPORTS", "BRNSPORTS2SC", "ITSPORTOUTDOORTV", "BRPFLMMA"):
        presentation = crs._canonical_presentation(key)
        assert presentation is not None and presentation[1]
    assert (
        crs._canonical_presentation("BRNSPORTS2")[1]
        == (crs._canonical_presentation("BRNSPORTS")[1])
    )


def test_intl_family_prefix_is_a_real_country_code() -> None:
    # "WIN SPORTS" não é "WI" + NSports.
    assert crs._canonical_presentation("WINSPORTS") is None
    assert crs._canonical_presentation("COWINSPORTS") is None
    assert crs._canonical_presentation("NSPORTS")[0] == "NSports"


@pytest.mark.parametrize(
    "title, expected",
    [
        ("3 ESPN 2._a0u 2", "ESPN 2"),
        ("6 ESPN 2 4k_a0ue", "ESPN 2 4k"),
        ("ESPN 3-IXP", "ESPN 3"),
        ("ESPN 5HD", "ESPN 5 HD"),
        # Sem o código do provedor, o número inicial é nome: "5 Kids".
        ("5 Kids", "5 Kids"),
        ("Canal_Teste", "Canal_Teste"),
    ],
)
def test_provider_noise_leaves_the_channel_name(title, expected) -> None:
    assert crs._strip_provider_noise(title) == expected


def test_latin_american_feeds_are_editions_of_the_same_channel() -> None:
    for title in ("ESPN 2 Latin America", "ESPN 2 SUR", "ESPN2 Centro", "ESPN LAM"):
        assert crs._group_key_parts(crs._clean_title(title))[0] == crs.LATAM, title
    assert crs._channel_group_key("ESPN 2 Latin America") == "ESPN2"
    assert crs._channel_brand("ESPN 2 Latin America") == "ESPN"
    assert crs._group_key_parts("ESPN COL")[0] == "CO"
    # Fora das marcas internacionais, "Sur" continua sendo nome.
    assert crs._channel_group_key("Canal Sur") == "CANALSUR"


def test_country_filter_finds_a_card_by_any_edition(monkeypatch) -> None:
    store = crs.ChannelStore()
    groups = crs._build_channel_groups(
        [
            _country_ch("ESPN 2 HD", "http://br", "br"),
            _country_ch("ESPN 2 SD", "http://ar", "ar"),
            _country_ch("Canal Sem País", "http://x"),
        ]
    )
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {"esportes": groups}
    found = store.get_channel_groups("esportes", country="ar")
    assert [g["display_name"] for g in found["groups"]] == ["ESPN 2"]
    counts = {c["country"]: c["count"] for c in found["countries"]}
    assert counts == {"": 1, "AR": 1, "BR": 1}
    unknown = store.get_channel_groups("esportes", country="__UNKNOWN__")
    assert [g["display_name"] for g in unknown["groups"]] == ["Canal Sem País"]
    # Card antigo, sem a lista de edições, ainda filtra pelo país principal.
    assert crs._group_countries({"country": "br"}) == {"BR"}


def test_family_logos_follow_the_provider_most_of_the_family_uses() -> None:
    def card(title: str, *logos: str) -> dict:
        return _ch(title, f"http://{title}", logo=logos[0], logo_candidates=list(logos))

    groups = crs._build_channel_groups(
        [
            card("Rede Teste", "https://a.test/pack/rede.png"),
            card(
                "Rede Teste 2",
                "https://b.test/x/2.png",
                "https://a.test/pack/rede-2.png",
            ),
            card("Rede Teste 3", "https://c.test/y/3.png"),
            card("Outra Marca", "https://z.test/o.png"),
        ]
    )
    logos = {g["display_name"]: g["logo"] for g in groups}
    # "a.test/pack" cobre dois cards da família: o 2 troca para a logo de lá.
    assert logos["Rede Teste 2"] == "https://a.test/pack/rede-2.png"
    assert {v["logo"] for v in groups[1]["variants"]} == {logos["Rede Teste 2"]}
    # Sem logo daquele provedor, o card mantém a sua; outra marca nem entra.
    assert logos["Rede Teste 3"] == "https://c.test/y/3.png"
    assert logos["Outra Marca"] == "https://z.test/o.png"
    # Família em que nenhum provedor se repete fica como está.
    solo = crs._build_channel_groups(
        [card("Solo 1", "https://p.test/1.png"), card("Solo 2", "https://q.test/2.png")]
    )
    assert [g["logo"] for g in solo] == ["https://p.test/1.png", "https://q.test/2.png"]


def test_mobile_snapshot_keeps_a_source_per_edition_and_quality() -> None:
    def variant(index: int, country: str, quality: str) -> dict:
        return {
            "id": str(index),
            "url": f"http://{index}",
            "country": country,
            "quality": quality,
        }

    variants = [
        variant(0, "BR", "FHD"),
        variant(1, "BR", "FHD"),
        variant(2, "BR", "FHD"),
        variant(3, "BR", "HD"),
        *[variant(10 + i, "", "SD") for i in range(5)],
        variant(20, "AR", "SD"),
        variant(21, "AR", "SD"),
    ]
    group = {"key": "ESPN2", "primary": variants[0], "variants": variants}
    kept = crs._snapshot_group(group, max_variants=4)
    ids = [v["id"] for v in kept["variants"]]
    # Duas da edição que abre (reserva na mesma qualidade), uma das outras.
    assert ids == ["0", "1", "3", "10", "20"]
    assert kept["variant_count"] == 5
    assert kept["qualities"] == ["FHD", "HD", "SD"]
    # O teto vale mesmo com muitas combinações.
    many = [variant(i, f"C{i}", "SD") for i in range(40)]
    capped = crs._mobile_variants(many, 4)
    assert len(capped) == crs.MOBILE_CATALOG_MAX_EDITION_VARIANTS
    # Card pequeno completa pela ordem até o limite normal.
    assert crs._mobile_variants(
        [variant(0, "BR", "HD"), variant(1, "BR", "HD"), variant(2, "BR", "HD")], 3
    ) == [
        variant(0, "BR", "HD"),
        variant(1, "BR", "HD"),
        variant(2, "BR", "HD"),
    ]


def test_fast_platform_tails_and_decor_do_not_split_cards() -> None:
    """Plataforma FAST, link, número FAST e enfeite não abrem card à parte."""
    channels = [
        {
            "id": f"c{index}",
            "title": crs._clean_title(title),
            "url": f"https://tv.test/{index}.m3u8",
            "group": "Esportes",
            "group_raw": "",
            "source": "br-a",
            "quality": "HD",
            "logo": "",
            "catalog": {},
        }
        for index, title in enumerate(
            [
                "XFC TV | Distro TV",
                "XFC TV | Distro TV | link 2",
                "10025 Fifa Plus (BR)",
                "FIFA+",
                "☆ Drive Channel 🇧🇷",
            ]
        )
    ]
    groups = {g["key"]: g for g in crs._build_channel_groups(channels)}
    assert groups["XFCTV"]["display_name"] == "XFC TV"
    assert len(groups["XFCTV"]["variants"]) == 2
    assert groups["FIFA+"]["display_name"] == "FIFA+"
    assert len(groups["FIFA+"]["variants"]) == 2
    (drive,) = [g for key, g in groups.items() if "DRIVE" in key]
    assert drive["display_name"] == "Drive Channel"
    assert crs._tidy_display_name("Canal+") == "Canal+"
    assert crs._tidy_display_name("🇧🇷") == "🇧🇷"


def test_state_championship_needs_context() -> None:
    """Gentílico sozinho não é futebol: "TV Aliança Catarinense" é TV aberta."""
    assert crs._sport_tags("TV Alianca Catarinense", "", "TVALIANCACATARINENSE") == ()
    assert crs._sport_tags("Campeonato Catarinense", "", "X") == ("Futebol",)
    assert crs._sport_tags("Paranaense 2026", "", "X") == ("Futebol",)
