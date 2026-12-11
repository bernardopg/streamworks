"""Comportamento do catálogo em memória usado pelos clientes do Control Room."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import control_room_server as crs


def _entry(title, url, *, source="src", group="TV", logo="", tvg_id=""):
    return SimpleNamespace(
        title=title,
        extra=["#EXTVLCOPT:http-user-agent=Channel UA"],
        url=url,
        source=source,
        attrs={
            "group-title": group,
            "tvg-logo": logo,
            "tvg-id": tvg_id,
        },
    )


def test_channel_store_refresh_categories_groups_search_and_logos(
    monkeypatch, tmp_path: Path
) -> None:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    logo = "https://logos.test/sportv.png"
    entries = [
        _entry("SporTV HD", "https://one.test/sport", source="br", group="Esportes"),
        _entry(
            "SporTV HD",
            "https://two.test/sport",
            source="br",
            group="Esportes",
            logo=logo,
        ),
        _entry("CNN Brasil", "https://news.test/live", source="br", group="News"),
        _entry("Canal Local", "rtmp://local.test/live", source="community"),
        _entry("---", "https://garbage.test/live"),
        _entry("Arquivo", "file:///tmp/video"),
    ]
    profiles = [
        {
            "slug": "brasil-esportes",
            "include": ["sport"],
            "exclude": ["adult"],
            "max_entries": 10,
        },
        {"slug": "brasil-noticias", "include": ["news", "cnn"]},
        {"slug": "desconhecido", "include": []},
    ]
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 1.0)
    monkeypatch.setattr(store, "_load_profiles", lambda: profiles)
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter(entries))

    categories = store.get_categories()
    slugs = [item["slug"] for item in categories]
    assert "destaque" in slugs
    assert "esportes" in slugs
    assert "noticias" in slugs
    assert "todos" in slugs

    sports = store.get_channels("esportes", limit=999, offset=-5)
    assert sports["limit"] == 200 and sports["offset"] == 0
    assert sports["total"] == 1
    assert sports["channels"][0]["logo"] == logo
    assert "raw_title" not in sports["channels"][0]
    assert sports["channels"][0]["headers"] == {"User-Agent": "Channel UA"}

    searched = store.get_channels(query="community")
    assert searched["total"] == 1
    groups = store.get_channel_groups("esportes", query="sport")
    assert groups["total"] >= 1
    assert groups["groups"][0]["variants"][0]["headers"] == {"User-Agent": "Channel UA"}
    assert all(not key.startswith("_") for key in groups["groups"][0])
    all_groups = store.get_channel_groups(query="cnn")
    assert all_groups["total"] == 1

    brands = store.get_category_brands("esportes")
    assert brands["category"] == "esportes" and brands["brands"]
    assert store.logo_allowed(logo) is True
    assert store.logo_allowed("file:///tmp/logo") is False
    assert store.logo_allowed("https://logos.test/missing.png") is False
    assert store.published_run_id() is None

    # Mesmo path/mtimes: refresh não relê a playlist.
    monkeypatch.setattr(
        crs,
        "parse_playlist_file",
        lambda _path: (_ for _ in ()).throw(AssertionError("refresh redundante")),
    )
    store.refresh()


def test_channel_store_missing_playlist_clears_state(
    monkeypatch, tmp_path: Path
) -> None:
    store = crs.ChannelStore()
    missing = tmp_path / "missing.m3u"
    store._channels = [{"id": "old"}]
    monkeypatch.setattr(store, "_playlist_path", lambda: missing)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 0.0)
    store.refresh()
    assert store.get_categories() == []
    assert store.get_channels()["channels"] == []
    assert store.published_catalog_snapshot() is None


def test_profile_matching_filters_source_include_and_exclude() -> None:
    channel = {"title": "Sports News", "group": "TV", "source": "good"}
    assert crs._profile_matches_channel(channel, {"sources": ["other"]}) is False
    assert crs._profile_matches_channel(channel, {"include": ["movie"]}) is False
    assert crs._profile_matches_channel(channel, {"exclude": ["sports"]}) is False
    assert crs._profile_matches_channel(channel, {"include": ["news"]}) is True


def test_profile_matching_uses_catalog_country_for_region() -> None:
    brazilian = {
        "title": "SporTV 3",
        "group": "Esportes",
        "source": "global-iptv-nexus-online",
        "catalog": {"country": "BR"},
    }
    assert crs._profile_matches_channel(brazilian, {"regions": ["br"]}) is True
    assert crs._profile_matches_channel(brazilian, {"regions": ["us"]}) is False


def test_refresh_skips_garbage_titles(monkeypatch, tmp_path: Path) -> None:
    """Títulos com marcadores de lixo (tvg-logo=, chrome/) são descartados (linha 1015)."""
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    entries = [
        _entry("Canal Bom", "https://good.test/live", group="TV"),
        _entry("tvg-logo=http://x/p.png spam", "https://garbage.test/live", group="TV"),
    ]
    store = crs.ChannelStore()
    _wire_store(store, monkeypatch, tmp_path, playlist, entries)
    store.refresh()
    titles = [c["title"] for c in store.get_channels()["channels"]]
    assert "Canal Bom" in titles
    assert all("tvg-logo" not in t for t in titles)


def test_refresh_respects_max_entries_break(monkeypatch, tmp_path: Path) -> None:
    """Profile com max_entries para de coletar ao atingir o teto (linha 1061)."""
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    marcas = ("Alfa", "Bravo", "Charlie", "Delta", "Echo")
    entries = [
        _entry(f"Sport {nome}", f"https://s{i}.test/live", group="Esportes")
        for i, nome in enumerate(marcas)
    ]
    profiles = [{"slug": "brasil-esportes", "include": ["sport"], "max_entries": 2}]
    store = crs.ChannelStore()
    _wire_store(store, monkeypatch, tmp_path, playlist, entries, profiles)
    store.refresh()
    esportes = store.get_channels("esportes", limit=999)
    assert esportes["total"] == 2


def test_thematic_shelf_absorbs_channels_from_unlisted_sources(
    monkeypatch, tmp_path: Path
) -> None:
    """Fonte fora do allowlist do profile ainda entra na prateleira temática.

    Era o bug do SporTV: o app mostrava um canal na prateleira Esportes
    enquanto a busca global achava 33, porque as fontes que carregam a família
    inteira não estavam listadas em `config/profiles.json`.
    """
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    entries = [
        _entry("SporTV 3 HD", "https://curada.test/sportv3", source="curada"),
        _entry("SporTV HD", "https://nova.test/sportv", source="descoberta"),
        _entry("SporTV 2 HD", "https://nova.test/sportv2", source="descoberta"),
        _entry("Premiere 2 FHD", "https://nova.test/premiere2", source="descoberta"),
        _entry("Filme Bom", "https://nova.test/filme", source="descoberta"),
    ]
    profiles = [
        {
            "slug": "brasil-esportes",
            "sources": ["curada"],
            "include": ["sportv", "premiere"],
            "max_entries": 500,
        }
    ]
    store = crs.ChannelStore()
    _wire_store(store, monkeypatch, tmp_path, playlist, entries, profiles)
    store.refresh()
    titulos = {
        c["title"] for c in store.get_channels("esportes", limit=999)["channels"]
    }
    assert titulos == {"SporTV 3 HD", "SporTV HD", "SporTV 2 HD", "Premiere 2 FHD"}


def test_padded_and_unpadded_first_channel_land_on_one_card(
    monkeypatch, tmp_path: Path
) -> None:
    """ "Dazn 01" e "Dazn 1" são o mesmo canal quando a família usa zero à esquerda.

    Duas fontes numeram a família de jeitos diferentes (01..05 e 1..5). Os
    canais 2..5 já casavam; só o canal 1 rachava em dois cards, porque o "01"
    é apagado e o "1" é preservado.
    """
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    entries = [
        _entry("Dazn 01 HD", "https://a.test/dazn01", source="curada"),
        _entry("Dazn 02 HD", "https://a.test/dazn02", source="curada"),
        _entry("Dazn 1", "https://b.test/dazn1", source="curada"),
        _entry("Dazn 2", "https://b.test/dazn2", source="curada"),
        # Controle: sem grafia "Arte 0N" no catálogo, "Arte 1" é nome próprio e
        # continua sendo um canal diferente do "Arte".
        _entry("Arte HD", "https://a.test/arte", source="curada"),
        _entry("Arte 1 HD", "https://a.test/arte1", source="curada"),
    ]
    profiles = [
        {
            "slug": "brasil-esportes",
            "sources": ["curada"],
            "include": ["dazn", "arte"],
            "max_entries": 500,
        }
    ]
    store = crs.ChannelStore()
    _wire_store(store, monkeypatch, tmp_path, playlist, entries, profiles)
    store.refresh()
    grupos = {
        g["key"]: sorted(v["title"] for v in g["variants"])
        for g in store.get_channel_groups("esportes", limit=99)["groups"]
    }
    assert grupos["DAZN"] == ["Dazn 01 HD", "Dazn 1"]
    assert grupos["DAZN2"] == ["Dazn 02 HD", "Dazn 2"]
    assert grupos["ARTE"] == ["Arte HD"]
    assert grupos["ARTE1"] == ["Arte 1 HD"]


def test_thematic_shelf_cap_never_splits_a_brand_already_on_it(
    monkeypatch, tmp_path: Path
) -> None:
    """Teto barra marca nova, mas não parte uma família já exibida ao meio."""
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    entries = [
        _entry("SporTV HD", "https://curada.test/sportv", source="curada"),
        _entry("SporTV 2 HD", "https://nova.test/sportv2", source="descoberta"),
        _entry("SporTV 4 HD", "https://nova.test/sportv4", source="descoberta"),
        # Marca nova fora do registro de famílias: o teto ainda a barra.
        _entry("Fishing TV HD", "https://nova.test/fishing", source="descoberta"),
    ]
    profiles = [
        {
            "slug": "brasil-esportes",
            "sources": ["curada"],
            "include": ["sportv", "fishing"],
            "max_entries": 1,
        }
    ]
    store = crs.ChannelStore()
    _wire_store(store, monkeypatch, tmp_path, playlist, entries, profiles)
    store.refresh()
    titulos = {
        c["title"] for c in store.get_channels("esportes", limit=999)["channels"]
    }
    assert titulos == {"SporTV HD", "SporTV 2 HD", "SporTV 4 HD"}


def test_refresh_dedups_repeated_channel_ids(monkeypatch, tmp_path: Path) -> None:
    """Mesmo id (URL) em entradas duplicadas cai no continue de dedup (linha 1069)."""
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    # Mesma URL → mesmo _channel_id → segunda entrada é descartada por id-dedup.
    entries = [
        _entry("Globo", "https://dup.test/live", group="TV"),
        _entry("Globo", "https://dup.test/live", group="TV"),
    ]
    store = crs.ChannelStore()
    _wire_store(store, monkeypatch, tmp_path, playlist, entries)
    store.refresh()
    todos = store.get_channels("todos", limit=999)
    assert todos["total"] == 1


def test_refresh_handles_stat_oserror(monkeypatch, tmp_path: Path) -> None:
    """path.stat() levantando OSError → mtime cai para 0.0 sem quebrar (linhas 975-976).

    Em Python <3.12, Path.exists() chama self.stat() internamente, então a
    subclasse sobrescreve ambos: stat() lança OSError na primeira chamada
    (cálculo do mtime, capturado pelo try do refresh) e exists() retorna True
    diretamente (para passar pela checagem da linha 989, fora do try).
    """
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")

    class _FlakyStatPath(type(playlist)):
        __slots__ = ()
        _calls = 0

        def stat(self, *args, **kwargs):
            type(self)._calls += 1
            if type(self)._calls == 1:
                raise OSError("simulado")
            return super().stat(*args, **kwargs)

        def exists(self, *args, **kwargs):
            return True

    flaky = _FlakyStatPath(playlist)

    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: flaky)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 0.0)
    monkeypatch.setattr(store, "_load_profiles", list)
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter([]))
    store.refresh()  # não deve lançar
    assert store.get_categories() == []


def test_get_profiles_mtime_handles_oserror(monkeypatch, tmp_path: Path) -> None:
    """_PROFILES_DIR.glob() falhando (ex.: path é arquivo, não dir) → 0.0 (linhas 932-933)."""
    not_a_dir = tmp_path / "not-a-dir"
    not_a_dir.write_text(
        "x", encoding="utf-8"
    )  # glob em arquivo → NotADirectoryError (OSError)
    store = crs.ChannelStore()
    monkeypatch.setattr(crs.ChannelStore, "_PROFILES_DIR", not_a_dir)
    assert store._get_profiles_mtime() == 0.0


def test_snapshot_playlist_path_returns_none_when_pointer_invalid(
    monkeypatch, tmp_path: Path
) -> None:
    """current.json com snapshot sem run_id válido → None (linha 914)."""
    pointer = tmp_path / "current.json"
    pointer.write_text(json.dumps({"snapshot": "/nonexistent"}), encoding="utf-8")
    monkeypatch.setattr(crs, "CURRENT_SNAPSHOT_POINTER", pointer)
    assert crs.ChannelStore._snapshot_playlist_path("functional.m3u") is None


def test_catalog_metadata_returns_empty_when_no_db(tmp_path: Path, monkeypatch) -> None:
    """Sem catalog.db → {} sem tentar abrir (linhas 952-955 bypassed via 948)."""
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    assert crs.ChannelStore._catalog_metadata("run-1", ["http://x/live"]) == {}


def test_catalog_metadata_logs_the_error_it_swallows(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """AUD-33: o catálogo quebrado volta {} mas aparece no log."""
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    (tmp_path / "catalog.db").write_bytes(b"isto nao e sqlite")

    def broken(_path):
        raise RuntimeError("banco corrompido")

    monkeypatch.setattr(crs, "CatalogStore", broken)

    assert crs.ChannelStore._catalog_metadata("run-12345678", ["http://x/l"]) == {}
    err = capsys.readouterr().err
    assert "metadados do run run-1234 indisponíveis" in err
    assert "RuntimeError: banco corrompido" in err


# ---------------------------------------------------------------------------
# Helper interno para ligar um ChannelStore sem depender do estado de publicação.
# ---------------------------------------------------------------------------


def _wire_store(store, monkeypatch, tmp_path, playlist, entries, profiles=None):
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 1.0)
    monkeypatch.setattr(store, "_load_profiles", lambda: profiles or [])
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter(entries))


def test_global_channel_groups_are_cached_by_refresh(
    monkeypatch, tmp_path: Path
) -> None:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    entries = [
        _entry("Canal Um", "https://one.test/live"),
        _entry("Canal Dois", "https://two.test/live"),
    ]
    store = crs.ChannelStore()
    _wire_store(store, monkeypatch, tmp_path, playlist, entries)
    store.refresh()
    monkeypatch.setattr(
        crs,
        "_build_channel_groups",
        lambda _channels: (_ for _ in ()).throw(AssertionError("reagrupou request")),
    )

    assert store.get_channel_groups(limit=1)["total"] == 2
    assert store.get_channel_groups(query="dois")["total"] == 1


def test_search_ignores_accents_and_case_in_channels_and_groups(
    monkeypatch, tmp_path: Path
) -> None:
    """COV-12: "noticias" não achava "Notícias do Dia" na busca global."""
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    entries = [
        _entry(
            "Notícias do Dia", "https://news.test/dia", source="br", group="Notícias"
        ),
        _entry("São Paulo TV", "https://sp.test/live", source="br", group="Variedades"),
        _entry("ESPN", "https://espn.test/live", source="br", group="Esportes"),
    ]
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 1.0)
    monkeypatch.setattr(store, "_load_profiles", lambda: [])
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter(entries))

    def titles(query: str) -> list[str]:
        return [c["title"] for c in store.get_channels(query=query)["channels"]]

    assert titles("noticias") == ["Notícias do Dia"]
    assert titles("NOTÍCIAS") == ["Notícias do Dia"]
    assert titles("sao paulo") == ["São Paulo TV"]
    assert titles("variedades") == ["São Paulo TV"]
    groups = store.get_channel_groups(query="sao paulo")["groups"]
    assert [group["display_name"] for group in groups] == ["São Paulo TV"]
    assert store.get_channel_groups(query="noticias")["total"] == 1
