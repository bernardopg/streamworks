"""``world-news`` em ``IPTV_COUNTRY_SCOPE``: notícia internacional sem abrir o país."""

from __future__ import annotations

from datetime import date

import pytest

import control_room_server as crs
import iptv_catalog
import iptv_pipeline as p
import publish_guard as guard
import run_funnel
from test_published_retention import entry, publish, staging, write  # noqa: F401

#: (título, atributos, país gravado) do que o recorte aceita.
NEWS = [
    ("Al Jazeera", {"tvg-country": "BR", "group-title": "Brasil"}, "QA"),
    ("BBC News HD", {}, "GB"),
    ("France 24 [Not 24/7]", {}, "FR"),
    ("Euronews Português", {"group-title": "Portugal"}, "FR"),
    ("DW English (1080p) [Geo-blocked]", {"tvg-id": "DWEnglish.de"}, "DE"),
    # Os EUA passam pelo mesmo caminho do us-sports; o BR da lista não vale.
    ("Bloomberg TV", {"tvg-country": "BR"}, "US"),
]
OTHERS = [
    ("beIN Sports", {"tvg-country": "QA"}),
    ("ITV", {"tvg-country": "GB"}),
    ("TF1", {"tvg-country": "FR"}),
    ("ABC News", {"tvg-country": "US"}),
    # Curadas, mas não são de notícias.
    ("RAI Italia", {}),
    ("Al Jazeera Documentary", {}),
    # ``tvg-id`` copiado não abre o recorte.
    ("Canal Qualquer", {"tvg-id": "AlJazeera.qa"}),
]


def _normalize(monkeypatch, scope: str) -> tuple[dict[str, str], dict]:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", scope)
    rows = [("Canal Local", {"tvg-country": "BR"})]
    rows += [(title, attrs) for title, attrs, _ in NEWS] + OTHERS
    write(
        p.CURRENT_DIR / "master.m3u",
        [entry(f"c{i}", title, **attrs) for i, (title, attrs) in enumerate(rows)],
    )
    report = p.normalize_playlist(scope="linear")
    kept = p.parse_playlist_file(p.CURRENT_DIR / "normalized.m3u")
    return {
        p._source_title(item): item.attrs.get("tvg-country", "") for item in kept
    }, report


@pytest.mark.parametrize("scope", ["br,us-sports,world-news", "br,world-news"])
def test_scope_accepts_only_the_news_broadcasters(
    project_env, monkeypatch, scope
) -> None:
    kept, report = _normalize(monkeypatch, scope)
    assert kept == {
        "Canal Local": "BR",
        **{title: country for title, _, country in NEWS},
    }
    assert report["dropped_country_scope"] == len(OTHERS)
    stage = run_funnel._normalize_stage(report)
    assert stage["escopo_de_pais"] == sorted(scope.split(","))


def test_without_the_value_nothing_changes(project_env, monkeypatch) -> None:
    kept, report = _normalize(monkeypatch, "br,us-sports")
    # A Bloomberg segue como antes: o BR que a lista declarou.
    assert kept == {"Canal Local": "BR", "Bloomberg TV": "BR"}
    assert report["dropped_country_scope"] == len(NEWS) - 1 + len(OTHERS)


def _scope(monkeypatch, *extra: str) -> None:
    values = frozenset({"br", "us-sports", *extra})
    monkeypatch.setattr(p, "country_scope", lambda: values)


@pytest.mark.parametrize(("extra", "kept"), [((), False), (("world-news",), True)])
def test_copy_on_air_returns_when_the_source_disappears(
    staging,  # noqa: F811
    monkeypatch,
    extra,
    kept,
) -> None:
    _scope(monkeypatch, *extra)
    publish(
        [
            entry("aj", "Al Jazeera", **{"tvg-country": "QA"}),
            entry("bein", "beIN Sports", **{"tvg-country": "QA"}),
        ]
    )
    write(staging / "master.m3u", [entry("br", "Local", **{"tvg-country": "BR"})])

    p.normalize_playlist(scope="linear")

    published = p.parse_playlist_file(staging / "normalized.m3u")
    countries = {item.url: item.attrs.get("tvg-country") for item in published}
    assert countries.get(entry("aj", "").url) == ("QA" if kept else None)
    assert entry("bein", "").url not in countries


def test_conflicting_label_keeps_the_copy_on_air_with_its_real_country(
    staging,  # noqa: F811
    monkeypatch,
) -> None:
    """Outra fonte renomeia o mesmo endereço: vale a cópia no ar, já corrigida."""
    _scope(monkeypatch, "world-news")
    publish([entry("aj", "Al Jazeera", **{"tvg-country": "BR"})])
    write(
        staging / "master.m3u",
        [entry("aj", "Canal de Madrid", **{"tvg-country": "ES"})],
    )

    report = p.normalize_playlist(scope="linear")

    published = p.parse_playlist_file(staging / "normalized.m3u")
    assert [(p._source_title(e), e.attrs["tvg-country"]) for e in published] == [
        ("Al Jazeera", "QA")
    ]
    assert report["dropped_country_scope"] == 0


def test_guard_proof_does_not_release_a_broadcaster_in_scope(
    staging,  # noqa: F811
    monkeypatch,
) -> None:
    """A exclusão revisada só libera a trava para quem está fora do recorte."""
    old = entry("aj", "Al Jazeera", **{"tvg-country": "QA"})
    p.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    (p.CONFIG_DIR / "variant_exclusions.txt").write_text(
        p._variant_country_key(old.url, old.title) + "\n", encoding="utf-8"
    )
    publish([old])
    write(staging / "master.m3u", [old])
    proof = staging / guard.SCOPE_EXCLUDED_FILE

    _scope(monkeypatch)
    p.normalize_playlist(scope="linear")
    assert proof.read_text(encoding="utf-8") != ""

    _scope(monkeypatch, "world-news")
    p.normalize_playlist(scope="linear")
    assert proof.read_text(encoding="utf-8") == ""


def test_published_copy_is_judged_by_the_same_scope() -> None:
    copy = entry("aj", "Al Jazeera • Notícias", **{"group-title": "Notícias"})
    assert p._published_in_scope(copy, frozenset({"br", "world-news"}))
    assert not p._published_in_scope(copy, frozenset({"br", "us-sports"}))


def test_the_list_has_one_source(tmp_path, monkeypatch) -> None:
    """A nota do arquivo decide; sem arquivo, o recorte não aceita ninguém."""
    curation = tmp_path / "channel_countries.txt"
    curation.write_text(
        "qa|emissora-nova|World-News\nfr|outro|nota livre\nde|sem-nota\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_catalog, "COUNTRY_CURATION_PATH", curation)
    assert iptv_catalog.world_news_country("Emissora Nova HD") == "qa"
    assert iptv_catalog.world_news_country("Outro") == ""
    assert iptv_catalog.channel_country("Outro") == "fr"
    assert iptv_catalog.channel_country("Sem Nota") == "de"
    curation.unlink()
    assert iptv_catalog.world_news_country("Emissora Nova HD") == ""


def test_hub_card_shows_the_written_country() -> None:
    channel = crs._channel_from_entry(
        entry("aj", "Al Jazeera [Not 24/7]", **{"tvg-country": "QA"}), {}
    )
    assert channel is not None
    assert crs._catalog_country(channel["catalog"]["country"]) == "QA"


def test_retention_window_still_applies(monkeypatch) -> None:
    _scope(monkeypatch, "world-news")
    old = entry("aj", "Al Jazeera", **{"tvg-country": "QA"})
    recent = list(p._retain_linear([], [old], date(2026, 1, 1), date(2026, 1, 3)))
    assert [item.url for item in recent] == [old.url]
    assert not list(p._retain_linear([], [old], date(2026, 1, 1), date(2026, 1, 20)))
