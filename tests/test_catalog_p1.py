"""P1: catálogo SQLite, proveniência, taxonomia e identidade auditável."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import iptv_catalog
from iptv_catalog import (
    CATALOG_SCHEMA_VERSION,
    CatalogStore,
    PipelineRun,
    ambiguous_tvg_ids,
    canonical_group_label,
    catalog_variant_fingerprint,
    classify_category,
    repair_mojibake,
    resolve_channel_identity,
)
import iptv_pipeline
from conftest import make_m3u


def test_consumer_fingerprint_index_is_created_on_existing_catalog(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.db"
    with CatalogStore(path) as store:
        store.connection.execute("DROP INDEX idx_stream_variants_secret_fingerprint")
    with CatalogStore(path) as store:
        plan = store.connection.execute(
            "EXPLAIN QUERY PLAN SELECT variant_id FROM stream_variants WHERE secret_fingerprint=?",
            ("safe-hmac",),
        ).fetchall()
        assert any(
            "idx_stream_variants_secret_fingerprint" in str(row[3]) for row in plan
        )


def _entry(url: str, title: str = "Canal Teste", **attrs: str) -> SimpleNamespace:
    return SimpleNamespace(
        url=url,
        title=title,
        attrs=attrs,
        source="fonte",
        source_url="https://source.example/list.m3u",
        source_group="Brasil Esportes",
        extra=[],
    )


def test_catalog_migrates_idempotently_preserves_n_to_one_origins_and_permissions(
    tmp_path,
):
    path = tmp_path / "data" / "catalog.db"
    run = PipelineRun.create([])
    first = _entry(
        "HTTP://media.example:80/live.m3u8#fragment",
        "Canal Ã‰xito",
        **{"tvg-id": "canal"},
    )
    second = _entry(
        "http://media.example/live.m3u8", "Canal Êxito", **{"tvg-id": "canal"}
    )

    with CatalogStore(path) as store:
        store.upsert_run(run)
        with store.transaction():
            store.record_entry(run, first, 1)
            store.record_entry(run, second, 2)
        assert (
            store.connection.execute("PRAGMA user_version").fetchone()[0]
            == CATALOG_SCHEMA_VERSION
        )
        assert (
            store.connection.execute("SELECT count(*) FROM streams").fetchone()[0] == 1
        )
        assert (
            store.connection.execute("SELECT count(*) FROM stream_origins").fetchone()[
                0
            ]
            == 2
        )
        assert (
            store.connection.execute("SELECT count(*) FROM stream_variants").fetchone()[
                0
            ]
            == 2
        )
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
    with CatalogStore(path) as reopened:
        assert (
            reopened.connection.execute(
                "SELECT count(*) FROM pipeline_runs"
            ).fetchone()[0]
            == 1
        )


def test_catalog_transaction_rolls_back_and_foreign_keys_are_enforced(tmp_path):
    path = tmp_path / "catalog.db"
    with CatalogStore(path) as store:
        with pytest.raises(RuntimeError):
            with store.transaction():
                store.connection.execute(
                    "INSERT INTO pipeline_runs(run_id,started_at,config_hash,status,schema_version) VALUES ('r','x','x','running',1)"
                )
                raise RuntimeError("abort")
        assert (
            store.connection.execute("SELECT count(*) FROM pipeline_runs").fetchone()[0]
            == 0
        )
        with pytest.raises(sqlite3.IntegrityError):
            store.connection.execute(
                "INSERT INTO validation_results(run_id,variant_id,status,stage,detail_sanitized,checked_at,cache_hit) VALUES ('missing',1,'ok','active','', 'x',0)"
            )


def test_catalog_does_not_persist_inline_basic_auth_secret(tmp_path):
    path = tmp_path / "catalog.db"
    run = PipelineRun.create([])
    with CatalogStore(path) as store:
        store.upsert_run(run)
        store.record_entry(run, _entry("https://user:secret@example.test/live.m3u8"), 1)
        row = store.connection.execute(
            "SELECT export_url_ref, authorization_fingerprint FROM stream_variants"
        ).fetchone()
        assert "secret" not in row[0]
        assert "user" not in row[0]
        assert row[1]


def test_consumer_metadata_is_keyed_by_opaque_fingerprint(tmp_path):
    path = tmp_path / "catalog.db"
    run = PipelineRun.create([])
    url = "https://user:secret@example.test/live.m3u8?token=private"
    entry = _entry(url, "Canal Seguro", **{"tvg-id": "canal.seguro"})
    with CatalogStore(path) as store:
        store.upsert_run(run)
        store.record_entry(run, entry, 1)
        store.record_validation(run, entry, True, "ok", 12.0, False)
        metadata = store.consumer_metadata(
            run.run_id, [catalog_variant_fingerprint(url)]
        )

    value = metadata[catalog_variant_fingerprint(url)]
    assert value["validation_status"] == "ok"
    assert value["channel_key"]
    assert "secret" not in repr(value)
    assert "private" not in repr(value)


def test_catalog_preload_avoids_rewriting_existing_variant(tmp_path):
    path = tmp_path / "catalog.db"
    run = PipelineRun.create([])
    entry = _entry("https://stream.test/live.m3u8")
    with CatalogStore(path) as store:
        store.upsert_run(run)
        store.record_entry(run, entry, 1)

    with CatalogStore(path) as store:
        counts = store.preload_identity_caches(variants=True)
        statements: list[str] = []
        store.connection.set_trace_callback(statements.append)
        store.record_validation(run, entry, True, "ok", 1.0, False)

    assert counts["variants"] == 1
    assert not any("INSERT INTO streams" in sql for sql in statements)
    assert not any("INSERT INTO stream_variants" in sql for sql in statements)


def test_catalog_identity_cache_is_cleared_after_rollback(tmp_path):
    path = tmp_path / "catalog.db"
    run = PipelineRun.create([])
    entry = _entry("https://stream.test/live.m3u8")
    with CatalogStore(path) as store:
        store.upsert_run(run)
        with pytest.raises(RuntimeError):
            with store.transaction():
                store.record_entry(run, entry, 1)
                raise RuntimeError("abort")
        with store.transaction():
            store.record_entry(run, entry, 1)
        assert (
            store.connection.execute("SELECT count(*) FROM streams").fetchone()[0] == 1
        )


def test_catalog_records_unobserved_validation_as_skipped(tmp_path):
    path = tmp_path / "catalog.db"
    run = PipelineRun.create([])
    entry = _entry("https://stream.test/live.m3u8")
    with CatalogStore(path) as store:
        store.upsert_run(run)
        store.record_entry(run, entry, 1)
        store.record_validation(
            run, entry, False, "[circuit-breaker]", None, False, tested=False
        )
        row = store.connection.execute(
            "SELECT status, stage FROM validation_results"
        ).fetchone()

    assert tuple(row) == ("skipped", "skipped")


def test_catalog_persists_only_opaque_identity_for_tokenized_url(tmp_path):
    path = tmp_path / "catalog.db"
    run = PipelineRun.create([])
    secret_url = (
        "https://user:secret@example.test/live.m3u8?token=ultra-private&quality=hd"
    )
    with CatalogStore(path) as store:
        store.upsert_run(run)
        store.record_entry(run, _entry(secret_url), 1)
        stream = store.connection.execute(
            "SELECT canonical_url, cache_key FROM streams"
        ).fetchone()
        variant = store.connection.execute(
            "SELECT export_url_ref, authorization_fingerprint, secret_fingerprint FROM stream_variants"
        ).fetchone()

    assert stream["canonical_url"].startswith("url:")
    assert stream["cache_key"].startswith("url:")
    assert "secret" not in variant["export_url_ref"]
    assert "ultra-private" not in variant["export_url_ref"]
    assert "quality=hd" in variant["export_url_ref"]
    assert variant["authorization_fingerprint"]
    assert variant["secret_fingerprint"]
    for stored in (path, path.with_name(path.name + "-wal")):
        if stored.exists():
            assert b"user:secret" not in stored.read_bytes()
            assert b"ultra-private" not in stored.read_bytes()


def test_catalog_v1_migration_scrubs_tokenized_urls_from_operational_database(tmp_path):
    path = tmp_path / "catalog.db"
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE streams (
              stream_id INTEGER PRIMARY KEY, canonical_url TEXT NOT NULL UNIQUE,
              cache_key TEXT NOT NULL UNIQUE, host TEXT, scheme TEXT,
              first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
            );
            CREATE TABLE stream_variants (
              variant_id INTEGER PRIMARY KEY, stream_id INTEGER NOT NULL,
              export_url_ref TEXT NOT NULL, authorization_fingerprint TEXT NOT NULL DEFAULT '',
              first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
              UNIQUE(stream_id, export_url_ref, authorization_fingerprint)
            );
            PRAGMA user_version=1;
            """
        )
        url = "https://user:secret@example.test/live.m3u8?token=legacy-private"
        conn.execute(
            "INSERT INTO streams(canonical_url,cache_key,host,scheme,first_seen_at,last_seen_at) VALUES(?,?,?,?,?,?)",
            (url, url, "example.test", "https", "x", "x"),
        )
        conn.execute(
            "INSERT INTO stream_variants(stream_id,export_url_ref,authorization_fingerprint,first_seen_at,last_seen_at) VALUES(?,?,?,?,?)",
            (1, url, "", "x", "x"),
        )
        conn.execute(
            "INSERT INTO stream_variants(stream_id,export_url_ref,authorization_fingerprint,first_seen_at,last_seen_at) VALUES(?,?,?,?,?)",
            (1, url.replace("legacy-private", "legacy-private-two"), "", "x", "x"),
        )
        conn.commit()
    finally:
        conn.close()

    with CatalogStore(path) as store:
        assert (
            store.connection.execute("PRAGMA user_version").fetchone()[0]
            == CATALOG_SCHEMA_VERSION
        )
        row = store.connection.execute(
            "SELECT s.canonical_url, v.export_url_ref, v.secret_fingerprint "
            "FROM streams s JOIN stream_variants v ON v.stream_id=s.stream_id"
        ).fetchone()
        assert row["canonical_url"].startswith("url:")
        assert "legacy-private" not in row["export_url_ref"]
        assert row["secret_fingerprint"]
        assert (
            store.connection.execute(
                "SELECT COUNT(DISTINCT export_url_ref) FROM stream_variants"
            ).fetchone()[0]
            == 2
        )

    for stored in (path, path.with_name(path.name + "-wal")):
        if stored.exists():
            contents = stored.read_bytes()
            assert b"user:secret" not in contents
            assert b"legacy-private" not in contents
            assert b"legacy-private-two" not in contents


def test_catalog_v3_migration_scrubs_logo_query_values(tmp_path):
    path = tmp_path / "catalog.db"
    secret_logo = "https://logos.example/channel.png?token=legacy-logo-secret"
    with CatalogStore(path):
        pass
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO logo_assets(canonical_url,original_url_ref,declared_ext,first_seen_at,last_seen_at) VALUES(?,?,?,?,?)",
            (secret_logo, secret_logo, "png", "x", "x"),
        )
        conn.execute("PRAGMA user_version=3")
        conn.commit()
    finally:
        conn.close()

    with CatalogStore(path) as store:
        row = store.connection.execute(
            "SELECT canonical_url,original_url_ref FROM logo_assets"
        ).fetchone()
        assert row["canonical_url"].startswith("logo:")
        assert "legacy-logo-secret" not in row["original_url_ref"]

    for stored in (path, path.with_name(path.name + "-wal")):
        if stored.exists():
            assert b"legacy-logo-secret" not in stored.read_bytes()


def test_category_mojibake_and_ambiguous_channel_identity_are_conservative():
    corrected, reason = repair_mojibake("NotÃ­cias")
    assert (corrected, reason) == ("Notícias", "latin1_as_utf8_improved_readability")
    category = classify_category(
        "Globo News HD", {"tvg-language": "pt"}, "Brasil Notícias", "fonte"
    )
    assert category.country == "br"
    assert category.genre == "news"
    assert category.quality == "hd"
    assert category.content_kind == "linear"

    sp = _entry("https://a.example/x", "Globo SP HD", **{"tvg-id": "globo"})
    rio = _entry("https://b.example/x", "Globo Rio HD", **{"tvg-id": "globo"})
    ambiguous = ambiguous_tvg_ids([sp, rio])
    assert ambiguous == {"globo"}
    resolved = resolve_channel_identity(
        sp.title, sp.attrs, source_group_raw=sp.source_group, ambiguous_ids=ambiguous
    )
    assert resolved.strategy == "composite"
    assert resolved.key.startswith("name:")


def test_dedup_dry_run_and_host_denylist_do_not_publish_or_drop_variants(
    project_env, monkeypatch
):
    raw = project_env["raw"] / iptv_pipeline.today_str() / "source"
    raw.mkdir(parents=True)
    raw.joinpath("input.m3u").write_text(
        make_m3u(
            ("one", "Canal", "https://EXAMPLE.test:443/live.m3u8"),
            ("two", "Canal HD", "https://example.test/live.m3u8"),
        ),
        encoding="utf-8",
    )
    dry = iptv_pipeline.merge_playlists(raw.parent, dry_run=True)
    assert dry["entries"] == 1
    assert dry["dry_run"] is True
    assert not (project_env["current"] / "master.m3u").exists()
    monkeypatch.setenv("IPTV_DEDUP_CANONICAL_DENYLIST", "example.test")
    denied = iptv_pipeline.merge_playlists(raw.parent)
    assert denied["entries"] == 2


def test_merge_persists_all_origins_in_shadow_catalog(project_env):
    raw = project_env["raw"] / iptv_pipeline.today_str() / "source"
    raw.mkdir(parents=True)
    raw.joinpath("input.m3u").write_text(
        make_m3u(
            ("one", "Canal A", "https://example.test/live.m3u8"),
            ("two", "Canal A cópia", "https://EXAMPLE.test:443/live.m3u8"),
        ),
        encoding="utf-8",
    )
    report = iptv_pipeline.merge_playlists(raw.parent)
    with CatalogStore(project_env["data"] / "catalog.db") as store:
        assert (
            store.connection.execute("SELECT count(*) FROM streams").fetchone()[0] == 1
        )
        assert (
            store.connection.execute("SELECT count(*) FROM stream_origins").fetchone()[
                0
            ]
            == 2
        )
        row = store.connection.execute(
            "SELECT status FROM pipeline_runs WHERE run_id=?", (report["run_id"],)
        ).fetchone()
        assert row[0] == "completed"


def test_canonical_taxonomy_covers_multilingual_groups_and_labels_them():
    """Categorias coerentes: o rótulo publicado não depende do idioma da fonte."""
    cases = {
        "ESPN Brasil": "sports",
        "Sky Sport Bundesliga": "sports",
        "中央电视台 体育": "sports",
        "Al Jazeera": "news",
        "Discovery Kids": "kids",
        "Telecine Premium": "movies",
        "Universal TV Séries": "series",
        "MTV Live": "music",
        "National Geographic Wild": "documentary",
        "Rede Vida": "religious",
        "TV Senado": "legislative",
        "Canal Futura": "education",
        "Food Network": "lifestyle",
        # Bloomberg/CNBC ficam em notícias de propósito: é o recorte que o
        # usuário procura na grade. "business" cobre economia/mercado.
        "Bloomberg Television": "news",
        "InfoMoney Negócios": "business",
        "Comedy Central": "comedy",
        "Polishop TV": "shopping",
    }
    for title, expected in cases.items():
        assert classify_category(title, {}).genre == expected, title

    assert canonical_group_label("sports") == "Esportes"
    assert canonical_group_label("kids", "br") == "Infantil"
    # Sem gênero, o país ainda separa; sem país, um balde único e explícito.
    assert canonical_group_label("unknown", "br") == "Brasil"


def test_country_from_explicit_group_and_tvg_id_token_beats_source_prefix():
    """Agregador br- que republica canal de fora não carimba o canal como BR.

    ``br-tenorioabs``/``br-meutedio`` são fontes brasileiras; o canal que elas
    republicam tem o país no grupo (``iptv-group="US"``) ou no fim do tvg-id
    (``...-fubo-sports-us``). Sem esses dois sinais, a classificação caía na
    convenção do prefixo da fonte e todo canal estrangeiro dessas listas
    aparecia com bandeira do Brasil no Hub.
    """
    cases = (
        # Grupo que é exatamente a sigla do mercado.
        # A curadoria da marca mexicana vence o balde genérico "US".
        ("AYM Sports", {"tvg-id": "aymsports"}, "US", "mx"),
        ("FOX Sports", {}, "US", "us"),
        ("NHRA TV", {"tvg-id": "nhratv"}, "US", "us"),
        # Último token do tvg-id no formato das fontes agregadoras (grupo sem
        # país, senão o sinal forte mascararia o teste).
        (
            "fubo Sports",
            {"tvg-id": "br-tenorioabs-fubo-sports-us"},
            "Others",
            "us",
        ),
        (
            "NBC Sports NOW",
            {"tvg-id": "br-tenorioabs-nbc-sports-now-us"},
            "Others",
            "us",
        ),
        # País escrito no título em português ("Choppertown | EUA").
        ("Choppertown | EUA", {}, "Esportes em inglês", "us"),
        # Sigla de país abrindo o título ("MX AYM SPORTS").
        ("MX AYM SPORTS", {}, "Uncategorized", "mx"),
    )
    for title, attrs, group, expected in cases:
        category = classify_category(title, attrs, group, "br-tenorioabs")
        assert category.country == expected, (title, category.country)


def test_country_weak_signals_stay_curated_and_do_not_invent_countries():
    """Rótulos de 2 letras fora do conjunto curado não viram país.

    "TV" é Tuvalu e "NO" é Noruega na tabela ISO, mas são rótulos operacionais
    reais nas fontes LatAm: aceitar qualquer sigla transformaria o grupo "TV"
    em bandeira de Tuvalu. O conjunto curado limita os sinais fracos.
    """
    assert classify_category("ESPN Deportes", {}, "TV", "").country == "unknown"
    assert (
        classify_category("Canal X", {"tvg-id": "fonte-canal-x-tv"}, "TV", "").country
        == "unknown"
    )
    assert classify_category("Canal X", {}, "UK", "br-agg").country == "gb"
    assert (
        classify_category(
            "Canal X", {"tvg-id": "br-agg-canal-x-uk"}, "Others", "br-agg"
        ).country
        == "gb"
    )
    # Canais brasileiros seguem brasileiros: o prefixo da fonte continua valendo
    # quando nenhum sinal melhor aparece.
    assert (
        classify_category("Canal Goat 02 HD", {}, "Esportes PPV", "br-galsfw").country
        == "br"
    )
    assert (
        classify_category("DESIMPEDIDOS", {}, "TV AO VIVO", "br-newclews").country
        == "br"
    )
    assert canonical_group_label("unknown", "zz") == "ZZ"
    assert canonical_group_label("unknown", "unknown") == "Geral"


def test_country_curation_parses_valid_rows_and_matches_parenthesized_usa(tmp_path):
    path = tmp_path / "channel_countries.txt"
    path.write_text("us|slopes\nxx|erro\nmalformada\n", encoding="utf-8")
    curated = iptv_catalog.load_channel_countries(path)
    assert curated == {"slopes": "us"}
    assert iptv_catalog.channel_country("Slopes (USA)", curation=curated) == "us"
    assert iptv_catalog.channel_country("Slopes (USA) (🇺🇸)", curation=curated) == "us"
    assert (
        classify_category(
            "Slopes (USA)", {"tvg-country": "BR"}, "Others", "br-agg"
        ).country
        == "us"
    )


def test_catalog_v4_migration_deduplicates_origin_payloads(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "catalog.db"
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE pipeline_runs(
              run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL,
              finished_at TEXT, config_hash TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL, schema_version INTEGER NOT NULL DEFAULT 4
            );
            CREATE TABLE stream_variants(variant_id INTEGER PRIMARY KEY);
            CREATE TABLE sources(source_id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE validation_results(
              run_id TEXT NOT NULL, variant_id INTEGER NOT NULL, status TEXT NOT NULL
            );
            CREATE TABLE stream_origins(
              origin_id INTEGER PRIMARY KEY,
              run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id),
              variant_id INTEGER NOT NULL REFERENCES stream_variants(variant_id),
              source_id INTEGER NOT NULL REFERENCES sources(source_id),
              raw_title TEXT NOT NULL,
              raw_attrs_json TEXT NOT NULL,
              raw_extra_json TEXT NOT NULL DEFAULT '[]',
              raw_source_notes TEXT NOT NULL DEFAULT '',
              source_group_raw TEXT NOT NULL,
              ordinal INTEGER NOT NULL,
              UNIQUE(run_id,source_id,ordinal)
            );
            CREATE INDEX idx_origins_run_variant
              ON stream_origins(run_id,variant_id);
            INSERT INTO pipeline_runs(run_id,started_at,status)
              VALUES('run-a','2026-08-18T00:00:00+00:00','completed'),
                    ('run-b','2026-08-19T00:00:00+00:00','completed');
            INSERT INTO stream_variants VALUES(1),(2);
            INSERT INTO sources VALUES(1,'fonte-a'),(2,'fonte-b');
            INSERT INTO validation_results VALUES
              ('run-a',1,'ok'),('run-b',1,'ok'),('run-b',2,'failed');
            INSERT INTO stream_origins VALUES
              (1,'run-a',1,1,'Canal','{}','[]','nota','grupo',1),
              (2,'run-b',1,1,'Canal','{}','[]','nota','grupo',1),
              (3,'run-b',2,2,'Outro','{}','[]','','grupo',1);
            PRAGMA user_version=4;
            """
        )
        connection.commit()
    finally:
        connection.close()

    monkeypatch.setattr(iptv_pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(iptv_catalog, "CATALOG_SCHEMA_VERSION", 4)
    reliability_before = iptv_pipeline.source_reliability(runs=2, min_total=1)
    cutover_before = iptv_pipeline.catalog_cutover_status(required_runs=2)
    monkeypatch.setattr(iptv_catalog, "CATALOG_SCHEMA_VERSION", 5)

    with CatalogStore(path) as catalog:
        assert catalog.connection.execute("PRAGMA user_version").fetchone()[0] == 5
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM stream_origins"
            ).fetchone()[0]
            == 3
        )
        assert (
            catalog.connection.execute(
                "SELECT COUNT(*) FROM origin_payloads"
            ).fetchone()[0]
            == 2
        )
        rows = catalog.connection.execute(
            "SELECT raw_title FROM stream_origins_full ORDER BY origin_id"
        ).fetchall()
        assert [row[0] for row in rows] == ["Canal", "Canal", "Outro"]
        assert catalog.connection.execute("PRAGMA foreign_key_check").fetchall() == []

    assert iptv_pipeline.source_reliability(runs=2, min_total=1) == reliability_before
    assert iptv_pipeline.catalog_cutover_status(required_runs=2) == cutover_before

    with CatalogStore(path) as reopened:
        assert (
            reopened.connection.execute(
                "SELECT COUNT(*) FROM origin_payloads"
            ).fetchone()[0]
            == 2
        )


def test_normalize_publishes_canonical_group_and_keeps_the_raw_one(
    project_env, monkeypatch
):
    master = project_env["current"] / "master.m3u"
    master.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-id="espn.br" group-title="国际 · 综合",ESPN Brasil HD\n'
        "https://a.example/live.m3u8\n"
        '#EXTINF:-1 tvg-id="semdica" group-title="Others",Canal Sem Pista\n'
        "https://b.example/live.m3u8\n"
        '#EXTINF:-1 tvg-id="local" group-title="country-pe-community",Canal Local\n'
        "https://c.example/live.m3u8\n",
        encoding="utf-8",
    )

    report = iptv_pipeline.normalize_playlist(master)
    published = (project_env["current"] / "normalized.m3u").read_text(encoding="utf-8")

    assert report["canonical_groups"] is True
    assert report["canonical_groups_applied"] == 3
    assert 'group-title="Esportes"' in published
    assert 'iptv-group-raw="国际 · 综合"' in published
    # Sem gênero nem país: balde único e explícito.
    assert 'group-title="Geral"' in published
    # Sem gênero, mas com país declarado na convenção de nome do grupo.
    assert 'group-title="Peru"' in published

    monkeypatch.setattr(iptv_pipeline, "DEFAULT_CANONICAL_GROUPS", False)
    plain = iptv_pipeline.normalize_playlist(master)
    assert plain["canonical_groups_applied"] == 0
    assert "国际 · 综合" in (project_env["current"] / "normalized.m3u").read_text(
        encoding="utf-8"
    )
