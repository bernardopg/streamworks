"""CAT-11: país das emissoras conhecidas, com a curadoria versionada de verdade."""

from __future__ import annotations

import pytest

import control_room_server as crs
import iptv_catalog
import iptv_pipeline as pipeline


@pytest.mark.parametrize(
    ("title", "country"),
    [
        ("Al Jazeera", "qa"),
        ("Al Jazeera English HD", "qa"),
        ("AlJazeera", "qa"),
        ("BBC World News", "gb"),
        ("DW Español", "de"),
        ("France 24", "fr"),
        ("Euronews Português", "fr"),
        ("NHK World", "jp"),
        ("CGTN", "cn"),
        ("KBS World", "kr"),
        ("TRT World", "tr"),
        ("RT en Español", "ru"),
        ("teleSUR", "ve"),
        ("RAI Italia", "it"),
        ("TVE Internacional", "es"),
        ("Bloomberg TV", "us"),
    ],
)
def test_international_broadcaster_beats_the_brazilian_list(title, country) -> None:
    """Fonte ``br-*``, grupo "Brasil" e ``tvg-country`` BR concordavam em errar."""
    category = iptv_catalog.classify_category(
        title, {"tvg-country": "BR"}, "Brasil | Notícias", "br-lista"
    )
    assert category.country == country


@pytest.mark.parametrize(
    "title", ["CNN Brasil", "RT Brasil", "BBC News Brasil", "Record News"]
)
def test_local_edition_keeps_brazil(title) -> None:
    assert iptv_catalog.classify_category(title, {}, "", "br-lista").country == "br"


@pytest.mark.parametrize(
    "title",
    [
        "TV Senado",
        "TV Senado HD",
        "TV Câmara",
        "TV Justiça",
        "TV Cultura",
        "TV Aparecida",
        "Canal Gov",
        "RedeTV!",
        "Rede Vida",
        "GloboNews",
        "BandNews",
        "Canção Nova",
        "Jovem Pan News",
    ],
)
def test_brazilian_broadcaster_without_any_signal_is_brazilian(title) -> None:
    category = iptv_catalog.classify_category(title, {}, "Geral", "lista-neutra")
    assert category.country == "br"


@pytest.mark.parametrize(
    ("title", "attrs", "group", "source", "country"),
    [
        ("TV Senado", {"tvg-id": "TVSenado.cl"}, "", "lista-neutra", "cl"),
        ("TV Senado", {}, "Chile", "lista-neutra", "cl"),
        ("TV Senado", {}, "", "cl-lista", "cl"),
        ("TV Senado", {"tvg-country": "CL"}, "", "br-lista", "cl"),
        ("Senado TV", {}, "", "lista-neutra", "unknown"),
        ("TV Cámara", {}, "", "lista-neutra", "unknown"),
        ("Canal Neutro", {}, "", "lista-neutra", "unknown"),
    ],
)
def test_homonyms_abroad_do_not_become_brazilian(
    title, attrs, group, source, country
) -> None:
    category = iptv_catalog.classify_category(title, attrs, group, source)
    assert category.country == country


def test_hub_shows_the_corrected_countries() -> None:
    """O card usa a mesma referência, e "QA" não é mais descartado."""
    channels = {}
    for title, source, country in (
        ("Al Jazeera English", "br-lista", "BR"),
        ("TV Senado", "lista-neutra", ""),
    ):
        attrs = {"tvg-country": country}
        entry = pipeline.Entry(
            source=source,
            source_url="",
            source_group="",
            source_notes="",
            url=f"https://canal.example/{source}.m3u8",
            title=title,
            attrs=attrs,
            extra=[],
            raw_extinf="",
        )
        found = iptv_catalog.classify_category(title, attrs, "", source).country
        channel = crs._channel_from_entry(entry, {entry.url: {"country": found}})
        assert channel is not None
        channels[title] = channel
    groups = crs._build_channel_groups(list(channels.values()), {}, by_country=True)
    assert {g["display_name"].upper(): g["country"] for g in groups} == {
        "AL JAZEERA ENGLISH": "QA",
        "TV SENADO": "BR",
    }


def test_published_playlist_drops_the_false_brazilian_and_marks_the_real_one(
    project_env, monkeypatch
) -> None:
    """Recorte de produção: só o canal brasileiro sai, já com ``tvg-country`` BR."""
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    pipeline.CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    (pipeline.CURRENT_DIR / "master.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 iptv-source="br-lista" tvg-country="BR" group-title="Brasil",Al Jazeera\n'
        "https://jazeera.example/live.m3u8\n"
        '#EXTINF:-1 iptv-source="lista-neutra" group-title="Geral",TV Senado\n'
        "https://senado.example/live.m3u8\n",
        encoding="utf-8",
    )

    report = pipeline.normalize_playlist(scope="linear")

    published = pipeline.parse_playlist_file(pipeline.CURRENT_DIR / "normalized.m3u")
    assert [(e.title, e.attrs.get("tvg-country")) for e in published] == [
        ("TV Senado • Legislativo", "BR")
    ]
    assert report["dropped_country_counts"] == {"qa": 1}
