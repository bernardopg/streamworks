"""Contratos do catálogo de leitura do snapshot VOD (``iptv_vod_catalog``).

Este módulo serve o Hub por HTTP, então os ramos que importam são os de
**disponibilidade**: apontador ausente, apontador corrompido, hash divergente,
fallback para o banco legado e a resolução de temporada em ``episodes``. São
caminhos que o operador vê como "catálogo vazio" em produção e que, sem teste,
só aparecem no meio de um run.

O apontador é montado no formato real publicado pelo pipeline: ``run_id``
apontando para ``vod-snapshots/<run_id>`` com ``manifest.json`` contendo
``contract`` e ``sha256`` de cada arquivo.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
from pathlib import Path

from iptv_pipeline import Entry
import pytest

from iptv_vod import build_vod_database, item_id
from iptv_vod_catalog import ADULT_GENRE, VOD_SNAPSHOT_CONTRACT, VodCatalog, _fold


def _entry(
    url: str,
    *,
    title: str = "Título",
    source: str = "fixture",
    group: str = "Teste",
    attrs: dict[str, str] | None = None,
) -> Entry:
    return Entry(
        source=source,
        source_url="https://source.example/list.m3u",
        source_group="country/br/test",
        source_notes="",
        url=url,
        title=title,
        attrs={"group-title": group, **(attrs or {})},
    )


def _fixture_entries() -> list[Entry]:
    """Duas temporadas da mesma série, dois filmes e um programa gravado."""
    episodes = [
        _entry(
            f"https://vod.example/series/show/S01E0{number}.mp4",
            title=f"Minha Série S01E0{number}",
            group="SERIE",
            attrs={
                "iptv-vod-kind": "series",
                "tvg-country": "BR",
                "genre": "Drama",
            },
        )
        for number in (1, 2)
    ]
    second_season = _entry(
        "https://vod.example/series/show/S02E01.mp4",
        title="Minha Série S02E01",
        group="SERIE",
        attrs={
            "iptv-vod-kind": "series",
            "tvg-country": "BR",
            "genre": "Drama",
        },
    )
    movies = [
        _entry(
            "https://vod.example/movie/acao.mp4",
            title="Filme de Ação (2025)",
            group="Filmes",
            attrs={
                "iptv-vod-kind": "movie",
                "tvg-country": "PT",
                "genre": "Ação",
            },
        ),
        _entry(
            "https://vod.example/movie/comedia.mp4",
            title="Comédia Nacional (2024)",
            group="Filmes",
            attrs={
                "iptv-vod-kind": "movie",
                "tvg-country": "BR",
                "genre": "Comédia",
            },
        ),
    ]
    recording = _entry(
        "https://vod.example/files/programa.mp4",
        title="Programa gravado",
        group="Programas gravados",
        attrs={"iptv-vod-kind": "recording", "tvg-country": "BR"},
    )
    return [*episodes, second_season, *movies, recording]


def _build_database(tmp_path: Path) -> Path:
    database = tmp_path / "vod.db"
    build_vod_database(_fixture_entries(), database, run_id="run-fixture")
    return database


def test_vod_database_is_private_to_backend_user(tmp_path: Path) -> None:
    database = _build_database(tmp_path)
    assert database.stat().st_mode & 0o777 == 0o600


def _build_signed_snapshot(tmp_path: Path) -> tuple[Path, Path]:
    """Monta apontador + snapshot com sha256 válido, como o pipeline publica.

    Retorna ``(pointer_path, database)``.
    """
    snapshot = tmp_path / "vod-snapshots" / "run-fixture"
    snapshot.mkdir(parents=True)
    database = snapshot / "vod.db"
    build_vod_database(_fixture_entries(), database, run_id="run-fixture")
    manifest = {
        "run_id": "run-fixture",
        "contract": VOD_SNAPSHOT_CONTRACT,
        "built_at": "2026-09-21T00:00:00+00:00",
        "sha256": {"vod.db": hashlib.sha256(database.read_bytes()).hexdigest()},
    }
    (snapshot / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    pointer = tmp_path / "vod-current.json"
    pointer.write_text(
        json.dumps({"run_id": "run-fixture", "snapshot": str(snapshot)}),
        encoding="utf-8",
    )
    return pointer, database


def test_fold_normalizes_accents_and_case() -> None:
    """``_fold`` é a chave de busca: acento, caixa e espaço redundante somem."""
    assert _fold("  Filme de Ação  ") == "filme de acao"
    assert _fold("SÉRIES") == "series"


def test_unavailable_catalog_returns_empty_contracts(tmp_path: Path) -> None:
    """Sem apontador e sem legado, toda consulta é vazio — nunca exceção."""
    catalog = VodCatalog(tmp_path / "ausente.json")

    summary = catalog.summary()
    assert summary["available"] is False
    assert summary["run_id"] is None
    assert (summary["movies"], summary["series"]) == (0, 0)
    assert summary["countries"] == [] and summary["genres"] == []

    for method in (catalog.movies, catalog.series, catalog.recordings):
        payload = method()
        assert payload["available"] is False
        assert payload["items"] == []

    episodes = catalog.episodes("qualquer")
    assert episodes["available"] is False
    assert episodes["seasons"] == [] and episodes["series"] is None


def test_summary_reports_counts_and_facets_from_signed_snapshot(
    tmp_path: Path,
) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)

    summary = VodCatalog(pointer).summary()

    assert summary["available"] is True
    assert summary["run_id"] == "run-fixture"
    assert summary["built_at"]  # carimbo do build, não vazio
    assert summary["movies"] == 2
    assert summary["recordings"] == 1
    assert summary["episodes"] == 3
    assert {row["value"] for row in summary["countries"]} == {"BR", "PT"}
    assert {row["value"] for row in summary["genres"]} >= {"Ação", "Drama"}


def test_pointer_is_read_once_and_reused_across_queries(tmp_path: Path) -> None:
    """``_refresh`` só relê quando o mtime muda: o cache por mtime é contrato."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)

    assert catalog.summary()["available"] is True
    first_mtime = catalog._pointer_mtime
    # Segunda consulta com o mesmo mtime não invalida o cache.
    assert catalog.movies()["available"] is True
    assert catalog._pointer_mtime == first_mtime


def test_rejects_snapshot_with_wrong_contract(tmp_path: Path) -> None:
    """Contrato divergente é recusado — protege contra schema de outra versão."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    manifest_path = tmp_path / "vod-snapshots" / "run-fixture" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["contract"] = "outro_contrato_v9"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assert VodCatalog(pointer).summary()["available"] is False


def test_rejects_snapshot_with_wrong_run_id(tmp_path: Path) -> None:
    """``run_id`` do manifest precisa bater com o do apontador."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    manifest_path = tmp_path / "vod-snapshots" / "run-fixture" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["run_id"] = "outro-run"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assert VodCatalog(pointer).summary()["available"] is False


def test_rejects_snapshot_when_hash_diverges(tmp_path: Path) -> None:
    """Banco adulterado (ou cópia parcial) não é servido."""
    pointer, database = _build_signed_snapshot(tmp_path)
    database.write_bytes(database.read_bytes() + b"-- adulterado")

    assert VodCatalog(pointer).summary()["available"] is False


def test_rejects_snapshot_with_empty_run_id(tmp_path: Path) -> None:
    """Apontador sem ``run_id`` é recusado mesmo com snapshot válido no disco."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    (tmp_path / "vod-current.json").write_text(
        json.dumps({"run_id": "", "snapshot": str(tmp_path)}), encoding="utf-8"
    )

    assert VodCatalog(pointer).summary()["available"] is False


def test_rejects_snapshot_when_sha256_is_absent(tmp_path: Path) -> None:
    """Manifest sem hash não é confiável: ausência de ``sha256`` recusa."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    manifest_path = tmp_path / "vod-snapshots" / "run-fixture" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["sha256"] = {}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assert VodCatalog(pointer).summary()["available"] is False


def test_corrupt_pointer_falls_back_to_legacy_database(tmp_path: Path) -> None:
    """Apontador ilegível não derruba o catálogo: usa o banco legado."""
    database = _build_database(tmp_path)
    pointer = tmp_path / "vod-current.json"
    pointer.write_text("{isto não é json", encoding="utf-8")

    summary = VodCatalog(pointer, database).summary()

    assert summary["available"] is True
    assert summary["run_id"] == "legacy"
    assert summary["movies"] == 2


def test_missing_pointer_and_absent_legacy_stay_unavailable(tmp_path: Path) -> None:
    """Legado apontando para arquivo inexistente também cai no vazio."""
    catalog = VodCatalog(tmp_path / "ausente.json", tmp_path / "sem-legado.db")

    assert catalog.summary()["available"] is False


def test_movies_filter_by_query_country_and_genre(tmp_path: Path) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)

    assert catalog.movies()["total"] == 2
    # A busca dobra o acento: "comedia" encontra "Comédia Nacional (2024)".
    assert catalog.movies(query="comedia")["total"] == 1
    # Caixa e acento da busca também não importam, no meio do título.
    assert catalog.movies(query="NACIONAL")["total"] == 1
    assert catalog.movies(query="médi")["total"] == 1
    assert catalog.movies(country="pt")["total"] == 1
    # Gênero de série não vaza para o filtro de filmes.
    assert catalog.movies(genre="Drama")["total"] == 0
    assert catalog.movies(genre="Ação")["total"] == 1


def test_movies_pagination_reports_total_but_limits_items(tmp_path: Path) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)

    page = catalog.movies(limit=1, offset=0)
    assert page["total"] == 2
    assert page["limit"] == 1 and page["offset"] == 0
    assert len(page["items"]) == 1

    second = catalog.movies(limit=1, offset=1)
    assert len(second["items"]) == 1
    assert second["items"][0]["title"] != page["items"][0]["title"]


def test_movies_items_expose_catalog_fields(tmp_path: Path) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)

    item = VodCatalog(pointer).movies(country="PT")["items"][0]

    assert item["title"] == "Filme de Ação (2025)"
    assert item["country"] == "PT"
    assert item["year"] == 2025
    assert item["url"].startswith("https://vod.example/")


def test_series_and_recordings_are_separated_by_kind(tmp_path: Path) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)

    series = catalog.series()
    assert series["total"] == 1
    assert series["items"][0]["title"] == "Minha Série"
    assert series["items"][0]["episode_count"] == 3
    assert series["items"][0]["season_count"] == 2

    recordings = catalog.recordings()
    assert recordings["total"] == 1
    assert recordings["items"][0]["title"] == "Programa gravado"

    assert catalog.series(query="inexistente")["total"] == 0
    assert catalog.series(country="BR")["total"] == 1
    assert catalog.series(genre="Comédia")["total"] == 0


def test_episodes_defaults_to_first_season_and_lists_seasons(
    tmp_path: Path,
) -> None:
    """Sem ``season`` explícito, seleciona a menor temporada disponível."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    series_id = VodCatalog(pointer).series()["items"][0]["id"]

    detail = VodCatalog(pointer).episodes(series_id)

    assert detail["available"] is True
    assert detail["series"]["title"] == "Minha Série"
    # seasons[0] é a S01 → default; S02 existe mas não é a selecionada.
    assert detail["season"] == 1
    assert [row["season"] for row in detail["seasons"]] == [1, 2]
    assert [item["episode"] for item in detail["items"]] == [1, 2]


def test_episodes_accepts_explicit_season(tmp_path: Path) -> None:
    pointer, _database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)
    series_id = catalog.series()["items"][0]["id"]

    detail = catalog.episodes(series_id, season=2)

    assert detail["season"] == 2
    assert [item["episode"] for item in detail["items"]] == [1]


def test_episodes_unknown_series_returns_empty_shell(tmp_path: Path) -> None:
    """Série inexistente: disponível porém vazia, não 500."""
    pointer, _database = _build_signed_snapshot(tmp_path)

    detail = VodCatalog(pointer).episodes("serie-inexistente")

    assert detail == {
        "available": True,
        "series": None,
        "seasons": [],
        "items": [],
    }


def test_episodes_without_rows_falls_back_to_season_one(tmp_path: Path) -> None:
    """Série cadastrada sem episódios: ``seasons`` vazio → seleção é 1.

    Cobre o ramo ``seasons else 1`` de ``episodes``. O banco é montado à mão
    porque ``build_vod_database`` nunca cria uma série sem episódios.
    """
    database = _build_database(tmp_path)
    pointer = tmp_path / "vod-current.json"
    pointer.write_text("{ilegível", encoding="utf-8")
    catalog = VodCatalog(pointer, database)
    series_id = catalog.series()["items"][0]["id"]
    # Remove os episódios mantendo a linha da série: estado que só SQL cru
    # produz, e que o default de temporada precisa tolerar.
    with contextlib.closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("DELETE FROM items WHERE series_id=?", (series_id,))

    detail = catalog.episodes(series_id)

    assert detail["season"] == 1
    assert detail["seasons"] == []
    assert detail["items"] == []


def test_query_combines_with_country_and_genre_filters(tmp_path: Path) -> None:
    """``_where`` junta kind + query + país + gênero numa cláusula só."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)

    assert catalog.movies(query="comedia", country="BR", genre="Comédia")["total"] == 1
    assert catalog.movies(query="comedia", country="PT")["total"] == 0


def test_pointer_without_snapshot_path_falls_back_to_default_layout(
    tmp_path: Path,
) -> None:
    """Sem ``snapshot`` explícito, resolve para ``vod-snapshots/<run_id>``."""
    snapshot = tmp_path / "vod-snapshots" / "run-fixture"
    snapshot.mkdir(parents=True)
    database = snapshot / "vod.db"
    build_vod_database(_fixture_entries(), database, run_id="run-fixture")
    manifest = {
        "run_id": "run-fixture",
        "contract": VOD_SNAPSHOT_CONTRACT,
        "built_at": "2026-09-21T00:00:00+00:00",
        "sha256": {"vod.db": hashlib.sha256(database.read_bytes()).hexdigest()},
    }
    (snapshot / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    pointer = tmp_path / "vod-current.json"
    pointer.write_text(
        json.dumps({"run_id": "run-fixture", "snapshot": "/nao-existe"}),
        encoding="utf-8",
    )

    summary = VodCatalog(pointer).summary()

    assert summary["available"] is True
    assert summary["run_id"] == "run-fixture"


def test_has_url_recognizes_only_published_items(tmp_path: Path) -> None:
    """A allowlist do proxy web depende disto para liberar filmes no Safari."""
    pointer, _database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)

    assert catalog.has_url("https://vod.example/movie/acao.mp4") is True
    assert catalog.has_url("https://vod.example/series/show/S02E01.mp4") is True
    assert catalog.has_url("https://intruso.example/filme.mp4") is False


def test_has_url_without_catalog_denies(tmp_path: Path) -> None:
    assert VodCatalog(tmp_path / "ausente.json").has_url("https://x/y.mp4") is False


def test_item_id_finds_the_url_without_an_index_of_urls(tmp_path: Path) -> None:
    """Uma varredura por Range do player leria o vod.db inteiro."""
    database = _build_database(tmp_path)
    with contextlib.closing(sqlite3.connect(database)) as connection:
        items = connection.execute("SELECT id,url FROM items").fetchall()
        plan = connection.execute(
            "EXPLAIN QUERY PLAN SELECT 1 FROM items WHERE id=? AND url=?", ("", "")
        ).fetchall()
    assert items and all(found == item_id(url) for found, url in items)
    assert "SEARCH items USING INDEX sqlite_autoindex_items_1" in plan[0][3]


def test_published_database_carries_no_dead_weight(tmp_path: Path) -> None:
    """AUD-37: o banco vai inteiro ao host a cada run."""
    database = tmp_path / "vod.db"
    build_vod_database(
        [
            _entry(
                f"https://vod.example/movie/{number}.mp4",
                title=f"Filme {number}",
                attrs={"genre": "Drama", "tvg-id": tvg_id},
            )
            for number, tvg_id in enumerate(("tt0111161", "fonte-0a1b2c", "tt12"))
        ],
        database,
    )
    with contextlib.closing(sqlite3.connect(database)) as connection:
        ids = connection.execute("SELECT tvg_id FROM items ORDER BY title").fetchall()
        title_indexes = dict(
            connection.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='index' "
                "AND sql LIKE '%items(kind%'"
            )
        )
        assert connection.execute("PRAGMA freelist_count").fetchone() == (0,)
    assert ids == [("tt0111161",), ("",), ("",)]
    # O quarto é o da ordem padrão (CAT-09): só tipo e posição, sem o título.
    assert len(title_indexes) == 4
    assert all("WHERE kind<>'episode'" in sql for sql in title_indexes.values())
    assert [path.name for path in tmp_path.iterdir()] == ["vod.db"]


def test_search_count_reads_only_the_covering_index(tmp_path: Path) -> None:
    """AUD-31: a contagem da busca lia cada linha só para pegar o título."""
    database = _build_database(tmp_path)
    where, params = VodCatalog._where(query="filme", kind="movie", hidden=["XXX"])
    with contextlib.closing(sqlite3.connect(database)) as connection:
        plan = " ".join(
            str(row[3])
            for row in connection.execute(
                f"EXPLAIN QUERY PLAN SELECT COUNT(*) FROM items WHERE {where}", params
            )
        )
    assert "COVERING INDEX idx_items_kind_genre_title" in plan


def test_adult_genres_only_show_when_chosen_on_purpose(tmp_path: Path) -> None:
    database = tmp_path / "vod.db"
    build_vod_database(
        [
            _entry(
                "https://vod.example/movie/a.mp4",
                title="#14",
                attrs={"genre": "XXX_RUS"},
            ),
            _entry(
                "https://vod.example/movie/b.mp4",
                title="Noite (2020)",
                attrs={"genre": "FILMES | XXX ADULTOS"},
            ),
            _entry(
                "https://vod.example/movie/c.mp4",
                title="Noite Feliz",
                attrs={"genre": "Ação"},
            ),
        ],
        database,
        run_id="run-adulto",
    )
    catalog = VodCatalog(tmp_path / "ausente.json", database)
    genres = {row["value"] for row in catalog.summary()["genres"]}
    adult = sorted(genre for genre in genres if ADULT_GENRE.search(genre))
    assert len(adult) == 2

    # Lista padrão e busca: só o que não é adulto.
    assert [item["title"] for item in catalog.movies()["items"]] == ["Noite Feliz"]
    assert catalog.movies(query="noite")["total"] == 1
    # Escolher o gênero mostra o conteúdo dele.
    assert catalog.movies(genre=adult[0])["total"] == 1
    assert catalog.recordings()["total"] == 0
    assert catalog.series()["total"] == 0


@pytest.mark.parametrize(
    ("genre", "adult"),
    [
        ("XXX_movies_OLD", True),
        ("FILMES | XXX ADULTOS", True),
        ("FILMES PORNO", True),
        ("Filmes +18", True),
        ("Eróticos", True),
        ("Ação", False),
        ("Filmes 1080p", False),
        ("Documentários", False),
    ],
)
def test_adult_genre_pattern(genre: str, adult: bool) -> None:
    assert bool(ADULT_GENRE.search(genre)) is adult


def test_adult_genres_are_computed_once_per_database_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AUD-31: o ``SELECT DISTINCT genre`` era 60% do tempo de cada busca."""
    database = tmp_path / "vod.db"
    entries = [
        _entry(
            "https://vod.example/movie/a.mp4", title="Noite", attrs={"genre": "XXX"}
        ),
        _entry("https://vod.example/movie/b.mp4", title="Dia", attrs={"genre": "Ação"}),
    ]
    build_vod_database(entries, database, run_id="gen-1")
    calls: list[str] = []
    original = VodCatalog._adult_genres

    def counted(connection: sqlite3.Connection, table: str) -> list[str]:
        calls.append(table)
        return original(connection, table)

    monkeypatch.setattr(VodCatalog, "_adult_genres", staticmethod(counted))
    catalog = VodCatalog(tmp_path / "ausente.json", database)
    for _ in range(3):
        assert [item["title"] for item in catalog.movies()["items"]] == ["Dia"]
    catalog.recordings()
    catalog.series()
    assert calls == ["items", "series"]

    # Banco novo no mesmo caminho: o filtro é recalculado, sem servir o antigo.
    build_vod_database(entries[1:], database, run_id="gen-2")
    stat = database.stat()
    os.utime(database, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert catalog.movies()["total"] == 1
    assert calls == ["items", "series", "items"]


# -- seções do Cinema (ADD-23) -------------------------------------------------


def _section_entries() -> list[Entry]:
    def movie(number: int, title: str, genre: str) -> Entry:
        return _entry(
            f"https://vod.example/movie/secao-{number}.mp4",
            title=title,
            attrs={"iptv-vod-kind": "movie", "genre": genre},
        )

    def episode(show: str, number: int, genre: str) -> Entry:
        return _entry(
            f"https://vod.example/series/{show}/S01E0{number}.mp4",
            title=f"{show} S01E0{number}",
            attrs={"iptv-vod-kind": "series", "genre": genre},
        )

    return [
        movie(1, "Filme Comum (2024)", "Filmes | Drama"),
        movie(2, "Desenho Um (2023)", "Filmes | Animacao"),
        movie(3, "Desenho Dois (2022)", "Infantil"),
        movie(4, "Novelinha Um", "Dramas Curtos"),
        movie(5, "Anime Reservado", "Animes XXX"),
        episode("Lamina Um", 1, "Animes Dublados"),
        episode("Lamina Um", 2, "Animes Dublados"),
        episode("Lamina Dois", 1, "Series | Crunchyroll"),
        episode("Dorama Um", 1, "Series | Dorama"),
        episode("Serie Comum", 1, "Series | Netflix"),
    ]


def _section_catalog(tmp_path: Path) -> VodCatalog:
    database = tmp_path / "vod.db"
    build_vod_database(_section_entries(), database, run_id="run-secoes")
    return VodCatalog(tmp_path / "ausente.json", database)


def test_summary_lists_the_cinema_sections_with_titles(tmp_path: Path) -> None:
    sections = _section_catalog(tmp_path).summary()["sections"]
    # Na ordem fixa, só as seções com título; novela não tem gênero aqui e o
    # gênero adulto ("Animes XXX") não entra na conta.
    assert [(item["id"], item["movies"], item["series"]) for item in sections] == [
        ("anime", 0, 2),
        ("dorama", 0, 1),
        ("novelinha", 1, 0),
        ("desenho", 2, 0),
    ]
    assert sections[0]["label"] == "Animes" and sections[0]["description"]


def test_section_filters_movies_and_series_by_its_genres(tmp_path: Path) -> None:
    catalog = _section_catalog(tmp_path)

    def titles(result: dict) -> list[str]:
        return [item["title"] for item in result["items"]]

    desenhos = catalog.movies(section="desenho")
    assert desenhos["total"] == 2
    assert titles(desenhos) == ["Desenho Um (2023)", "Desenho Dois (2022)"]
    assert titles(catalog.movies(section="novelinha")) == ["Novelinha Um"]
    animes = catalog.series(section="anime")
    assert animes["total"] == 2 and titles(animes) == ["Lamina Dois", "Lamina Um"]
    assert titles(catalog.series(section="dorama")) == ["Dorama Um"]
    # A busca soma à seção.
    assert titles(catalog.series(section="anime", query="dois")) == ["Lamina Dois"]
    # Seção sem título do tipo pedido, ou desconhecida, não devolve o catálogo
    # inteiro: devolve vazio.
    for empty in (
        catalog.movies(section="anime"),
        catalog.series(section="desenho"),
        catalog.movies(section="novela"),
        catalog.series(section="outra"),
    ):
        assert empty["total"] == 0 and empty["items"] == []
    # Sem seção, nada muda: tudo que não é adulto.
    assert catalog.movies()["total"] == 4 and catalog.series()["total"] == 4


def test_sections_are_computed_once_per_database_generation(tmp_path: Path) -> None:
    catalog = _section_catalog(tmp_path)
    statements: list[str] = []
    original = catalog._connect

    def traced() -> sqlite3.Connection | None:
        connection = original()
        assert connection is not None
        connection.set_trace_callback(statements.append)
        return connection

    catalog._connect = traced  # type: ignore[method-assign]
    catalog.summary()
    catalog.movies(section="desenho")
    catalog.series(section="anime")
    # A classificação dos gêneros roda uma vez, na primeira leitura, e serve
    # ao resumo e aos dois filtros.
    grouped = [sql for sql in statements if "kind='movie' AND genre<>''" in sql]
    assert len(grouped) == 1

    # Banco novo no mesmo caminho: as seções são as da geração nova.
    database = tmp_path / "vod.db"
    build_vod_database(_section_entries()[:1], database, run_id="run-novo")
    stat = database.stat()
    os.utime(database, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert catalog.summary()["sections"] == []
    assert catalog.movies(section="desenho")["total"] == 0


def test_sections_survive_a_database_that_cannot_be_stat(tmp_path: Path) -> None:
    catalog = _section_catalog(tmp_path)
    connection = catalog._connect()
    assert connection is not None
    try:
        (tmp_path / "vod.db").unlink()
        # Arquivo removido com a conexão aberta: a leitura segue, sem carimbo.
        found = catalog._sections(connection)
    finally:
        connection.close()
    assert [item["id"] for item in found["public"]][0] == "anime"


def test_legacy_series_lookup_and_episodes(tmp_path):
    database = _build_database(tmp_path)
    with contextlib.closing(sqlite3.connect(database)) as conn:
        conn.execute("DROP TABLE titles")
    catalog = VodCatalog(tmp_path / "missing.json", database)
    assert "minha serie" in catalog.title_years("series")
    assert catalog.title_years("movie")
    (series,) = catalog.titles_matching("series", "minha serie")
    assert series["title"] == "Minha Série"
    assert catalog.episodes(series["id"])["seasons"]


def test_snapshot_remains_readable_after_transient_stat_failure(tmp_path, monkeypatch):
    pointer, database = _build_signed_snapshot(tmp_path)
    catalog = VodCatalog(pointer)
    catalog.warm()
    stat = Path.stat

    def unavailable(path, *args, **kwargs):
        if path == database:
            raise OSError("stat indisponível")
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", unavailable)
    assert catalog.series()["items"][0]["title"] == "Minha Série"
