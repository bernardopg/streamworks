"""Testes do agrupamento de canais por nome-base + variantes (control_room_server)."""

from __future__ import annotations

import pytest

import control_room_server as crs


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
    ],
)
def test_channel_base_name(title, expected):
    assert crs._channel_base_name(title) == expected


def test_espn_and_espn2_are_different_groups():
    assert crs._channel_base_name("ESPN HD") != crs._channel_base_name("ESPN2 HD")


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


def test_get_category_brands_unknown_category(monkeypatch):
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    store._by_category_groups = {}
    assert store.get_category_brands("naoexiste") == {
        "category": "naoexiste",
        "brands": [],
    }
