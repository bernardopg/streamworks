"""Playlists publicadas: recorte classificado, títulos limpos e lista no Hub."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import control_room_server as crs  # noqa: E402
from iptv_catalog import Category  # noqa: E402
from iptv_pipeline import (  # noqa: E402
    Entry,
    build_display_name,
    build_profiles,
    classified_matches,
    profile_accepts,
    profile_category,
)


def _entry(title: str, attrs: dict | None = None, source: str = "fonte-x") -> Entry:
    return Entry(
        source=source,
        source_url="http://src",
        source_group="grp",
        source_notes="",
        url=f"http://h/{title.replace(' ', '-')}.m3u8",
        title=title,
        attrs=dict(attrs or {}),
        extra=[],
        raw_extinf="",
    )


def _category(country: str = "br", genre: str = "sports") -> Category:
    return Category(country, "unknown", "linear", genre, "hd", "x", 0.5, "rules")


def test_display_name_no_longer_leaks_the_internal_source_id() -> None:
    entry = _entry(
        "Zee News",
        {"group-title": "Esportes"},
        source="disc-sportlive18-readme-raw-001",
    )

    assert build_display_name(entry) == "Zee News • Esportes"


def test_profile_category_rebuilds_country_and_genre() -> None:
    category = profile_category(
        _entry("SporTV 2", {"group-title": "Esportes", "tvg-id": "SporTV2.br"})
    )

    assert category.country == "br"
    assert category.genre == "sports"


def test_classified_matches_requires_every_declared_key() -> None:
    br_sports = _category("br", "sports")

    assert classified_matches(br_sports, {"countries": ["BR"], "genres": ["sports"]})
    assert classified_matches(br_sports, {"genres": ["news", "sports"]})
    assert not classified_matches(
        br_sports, {"countries": ["mx"], "genres": ["sports"]}
    )
    assert not classified_matches(br_sports, {"countries": ["br"], "genres": ["news"]})
    assert not classified_matches(
        br_sports, {"exclude_genres": ["sports"], "countries": ["br"]}
    )
    # Sem critério nenhum o recorte é vazio, nunca "tudo".
    assert not classified_matches(br_sports, {})
    assert not classified_matches(br_sports, {"countries": [""]})


def test_profile_accepts_widens_curation_without_replacing_it() -> None:
    curated = {"sources": ["br-pluto"], "classified": {"countries": ["br"]}}
    entry = _entry("Canal", source="outra-fonte")

    # Fonte fora da curadoria, mas classificada como Brasil: entra.
    assert profile_accepts(entry, curated, category=_category("br"))
    # Fora dos dois critérios: fica de fora.
    assert not profile_accepts(entry, curated, category=_category("mx"))
    # Curadoria por fonte continua valendo sem classificação.
    assert profile_accepts(_entry("Canal", source="br-pluto"), curated, category=None)
    # ``exclude`` vale também para o recorte classificado.
    excluding = {**curated, "exclude": ["adult"]}
    assert not profile_accepts(
        _entry("Canal adult"), excluding, category=_category("br")
    )


def test_classified_only_profile_never_matches_everything() -> None:
    profile = {"classified": {"genres": ["kids"]}}

    assert not profile_accepts(
        _entry("Canal"), profile, category=_category("br", "news")
    )
    assert not profile_accepts(_entry("Canal"), profile, category=None)
    assert profile_accepts(_entry("Canal"), profile, category=_category("br", "kids"))


def test_build_profiles_slices_by_classification_and_groups_by_country(
    project_env,
) -> None:
    env = project_env
    (env["current"] / "normalized.m3u").write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 iptv-source="a" tvg-id="SporTV2.br" group-title="Esportes",SporTV 2\n'
        "http://h/sportv2.m3u8\n"
        '#EXTINF:-1 iptv-source="b" tvg-id="TUDN.mx" group-title="Esportes",TUDN\n'
        "http://h/tudn.m3u8\n"
        '#EXTINF:-1 iptv-source="c" tvg-id="GloboNews.br" group-title="Notícias",GloboNews\n'
        "http://h/globonews.m3u8\n",
        encoding="utf-8",
    )
    (env["config"] / "profiles.json").write_text(
        json.dumps(
            [
                {
                    "slug": "brasil-esportes",
                    "title": "Brasil · Esportes",
                    "sources": ["inexistente"],
                    "classified": {"countries": ["br"], "genres": ["sports"]},
                },
                {
                    "slug": "mundo-esportes",
                    "title": "Mundo · Esportes",
                    "classified": {"genres": ["sports"]},
                    "group_by": "country",
                },
            ]
        ),
        encoding="utf-8",
    )

    rows = {row["slug"]: row for row in build_profiles()["profiles"]}

    assert rows["brasil-esportes"]["entries"] == 1
    assert rows["mundo-esportes"]["entries"] == 2
    brasil = (env["profile_current"] / "brasil-esportes.m3u").read_text(
        encoding="utf-8"
    )
    assert "SporTV 2" in brasil and "TUDN" not in brasil and "GloboNews" not in brasil
    assert 'tvg-country="BR"' in brasil
    mundo = (env["profile_current"] / "mundo-esportes.m3u").read_text(encoding="utf-8")
    assert 'group-title="Brasil"' in mundo
    assert 'group-title="México"' in mundo
    assert 'tvg-country="MX"' in mundo


def test_versioned_profiles_are_organized_by_section() -> None:
    profiles = json.loads(
        (ROOT / "config" / "profiles.json").read_text(encoding="utf-8")
    )
    sections = [
        "Brasil",
        "Países",
        "Regiões",
        "Idiomas",
        "Conteúdo",
        "Serviços",
        "Players",
    ]

    assert [p["section"] for p in profiles] == sorted(
        (p["section"] for p in profiles), key=sections.index
    )
    for profile in profiles:
        assert " · " in profile["title"], profile["slug"]
        if profile.get("group_by"):
            assert profile.get("epg_groups"), profile["slug"]
    slugs = {p["slug"] for p in profiles}
    # Slugs são URL de player externo e chave do Hub: nenhum some.
    assert {
        "brasil-todos",
        "brasil-esportes",
        "latam-esportes",
        "mexico-esportes",
        "kodi-ready",
        "news-and-docs",
    } <= slugs
    by_slug = {p["slug"]: p for p in profiles}
    assert by_slug["mundo-esportes"]["group_by"] == "country"
    assert by_slug["idioma-espanhol"]["classified"]["countries"]
    # Recortes que ficavam quase vazios agora usam a classificação.
    for slug in ("brasil-esportes", "mexico-esportes", "latam-esportes"):
        assert by_slug[slug]["classified"]["genres"] == ["sports"]


def test_logo_fetch_url_turns_github_pages_into_raw_files() -> None:
    page = "https://github.com/tv-logo/tv-logos/blob/main/countries/argentina/tyc.png"

    assert crs.logo_fetch_url(page) == (
        "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/argentina/tyc.png"
    )
    assert crs.logo_fetch_url(page + "?raw=true") == crs.logo_fetch_url(page)
    assert crs.logo_fetch_url("https://github.com/o/r/raw/main/a.png").startswith(
        "https://raw.githubusercontent.com/o/r/main/"
    )
    other = "https://i.imgur.com/x.png"
    assert crs.logo_fetch_url(other) == other


def test_playlists_payload_lists_sections_counts_and_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = tmp_path / "current"
    (current / "profiles").mkdir(parents=True)
    (current / "functional.m3u").write_text(
        "#EXTM3U\n#EXTINF:-1,A\nhttp://a\n#EXTINF:-1,B\nhttp://b\n", encoding="utf-8"
    )
    (current / "profiles" / "brasil-todos.m3u").write_text(
        "#EXTM3U\n#EXTINF:-1,A\nhttp://a\n", encoding="utf-8"
    )
    profiles = tmp_path / "profiles.json"
    profiles.write_text(
        json.dumps(
            [
                {
                    "slug": "brasil-todos",
                    "title": "Brasil · Todos",
                    "section": "Brasil",
                },
                {"slug": "sem-arquivo", "title": "Sem arquivo"},
                {"title": "sem slug"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(crs, "CURRENT_DIR", current)
    monkeypatch.setattr(crs, "PROFILES_PATH", profiles)
    monkeypatch.setenv("STREAMWORKS_PUBLIC_BASE_URL", "https://tv.example/")
    monkeypatch.setenv("PLAYLIST_TOKEN", "t/ok")

    payload = crs._playlists_payload()

    rows = {row["slug"]: row for row in payload["playlists"]}
    assert payload["links"] is True
    assert list(rows) == ["functional", "brasil-todos", "sem-arquivo"]
    assert rows["functional"]["entries"] == 2
    assert (
        rows["functional"]["url"]
        == "https://tv.example/p/t%2Fok/playlists/functional.m3u"
    )
    assert rows["brasil-todos"]["entries"] == 1
    assert rows["brasil-todos"]["section"] == "Brasil"
    assert rows["brasil-todos"]["url"].endswith("/playlists/profiles/brasil-todos.m3u")
    assert rows["sem-arquivo"]["entries"] is None
    assert rows["sem-arquivo"]["section"] == "Outras"

    # Cache por mtime: o segundo acesso não relê o arquivo.
    assert crs._playlist_entry_count(current / "functional.m3u") == 2

    monkeypatch.delenv("PLAYLIST_TOKEN")
    payload = crs._playlists_payload()
    assert payload["links"] is False
    assert all(row["url"] is None for row in payload["playlists"])

    profiles.write_text("{quebrado", encoding="utf-8")
    assert [row["slug"] for row in crs._playlists_payload()["playlists"]] == [
        "functional"
    ]
