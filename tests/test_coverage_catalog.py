"""Ramos de borda do catálogo: países, mojibake, migrações e integridade."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import iptv_catalog
from iptv_catalog import (
    CatalogCorruptionError,
    CatalogStore,
    PipelineRun,
    classify_category,
    publish_snapshot,
    resolve_channel_identity,
)


def _bare_store(path: Path, connection) -> CatalogStore:
    store = object.__new__(CatalogStore)
    store.path = path
    store.connection = connection
    return store


def _raw_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection


# --- URLs ---------------------------------------------------------------------


def test_sanitize_url_rejects_unbalanced_ipv6_bracket():
    assert iptv_catalog.sanitize_url("http://[::1/x") == "<url-invalida>"


def test_sanitize_logo_url_guards_unparseable_sanitized_value(monkeypatch):
    monkeypatch.setattr(iptv_catalog, "sanitize_url", lambda _url: "http://[::1/x")
    assert iptv_catalog.sanitize_logo_url("https://a.example/l.png") == (
        "<url-invalida>"
    )


# --- Rótulos, mojibake e país ---------------------------------------------------


def test_group_label_falls_back_for_non_iso_code():
    assert (
        iptv_catalog.canonical_group_label("", "xyz")
        == iptv_catalog.CANONICAL_GROUP_FALLBACK
    )


def test_mojibake_repair_is_skipped_when_it_does_not_improve_reading():
    # O primeiro par vira "ê", mas os blocos seguintes viram letras de outra
    # escrita e o texto perde mais caracteres legíveis do que ganha.
    value = "Ãª" + "àªª" * 2
    assert iptv_catalog.repair_mojibake(value) == (value, None)


def test_channel_country_curation_edges(tmp_path):
    assert iptv_catalog.load_channel_countries(tmp_path) == {}
    curation = tmp_path / "countries.txt"
    curation.write_text("|globo\nbr|\nbr|globo\n", encoding="utf-8")
    assert iptv_catalog.load_channel_countries(curation) == {"globo": "br"}
    assert iptv_catalog.channel_countries(tmp_path / "ausente.txt") == {}
    assert iptv_catalog.channel_country("Globo", curation={}) == ""


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("\U0001f1ff\U0001f1ff Canal \U0001f1e7\U0001f1f7", "br"),
        ("ZZ: Canal (BR)", "br"),
        ("Матч ТВ", "ru"),
        ("आज तक", "in"),
        ("Ελληνικά", "gr"),
        ("חדשות", "il"),
    ],
)
def test_title_country_skips_unknown_marks(title, expected):
    assert iptv_catalog.title_country(title) == expected


def test_source_prefix_only_counts_known_countries():
    assert iptv_catalog._structured_country("", "", "zz-lista") == ""
    assert iptv_catalog._structured_country("", "", "br-lista") == "br"


def test_category_marks_vod_kind_and_mojibake_correction():
    category = classify_category("NotÃ­cias", {"iptv-vod-kind": "movie"})
    assert category.content_kind == "vod"
    assert category.title_corrected == "Notícias"
    assert category.reason == "rules+latin1_as_utf8_improved_readability"


def test_identity_without_normalized_title_is_raw():
    identity = resolve_channel_identity("  HD  ", {})
    assert identity.key == "raw:hd"
    assert identity.strategy == "raw"
    assert identity.title_normalized == "unknown"


# --- Snapshot -------------------------------------------------------------------


def test_publish_snapshot_copies_nested_artifact_directories(tmp_path):
    source = tmp_path / "current"
    nested = source / "profiles" / "kodi"
    nested.mkdir(parents=True)
    (nested / "lista.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    run = PipelineRun.create([])
    published = publish_snapshot(
        run,
        source_dir=source,
        snapshots_dir=tmp_path / "snapshots",
        pointer_path=tmp_path / "current.json",
        report_path=tmp_path / "report.json",
        artifacts=("profiles",),
    )
    snapshot = Path(str(published["snapshot"]))
    assert (snapshot / "profiles" / "kodi" / "lista.m3u").is_file()


# --- Integridade e migrações ---------------------------------------------------


class _Result:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        return (self.value,)


class _QuickCheck:
    def execute(self, _statement):
        return _Result("*** in database main ***")


def test_quick_integrity_rejects_damaged_catalog(tmp_path):
    store = _bare_store(tmp_path / "catalog.db", _QuickCheck())
    with pytest.raises(CatalogCorruptionError, match="quick_check failed"):
        store.verify_quick_integrity()


def test_migrate_refuses_newer_schema(tmp_path):
    path = tmp_path / "catalog.db"
    connection = _raw_connection(path)
    connection.execute("PRAGMA user_version=99")
    try:
        with pytest.raises(RuntimeError, match="schema 99 is newer"):
            _bare_store(path, connection).migrate()
    finally:
        connection.close()


def test_v2_to_v3_adds_structure_columns_to_existing_origins(tmp_path):
    path = tmp_path / "catalog.db"
    connection = _raw_connection(path)
    try:
        connection.execute("CREATE TABLE stream_origins(origin_id INTEGER PRIMARY KEY)")
        _bare_store(path, connection)._migrate_v2_to_v3()
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(stream_origins)")
        }
        assert {"raw_extra_json", "raw_source_notes"} <= columns
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
    finally:
        connection.close()


@pytest.mark.parametrize("with_observations", [True, False])
def test_v3_to_v4_opacifies_logos_with_or_without_observations(
    tmp_path, with_observations
):
    path = tmp_path / "catalog.db"
    connection = _raw_connection(path)
    raw = "https://cdn.example/logo.png?token=segredo"
    try:
        connection.execute(
            "CREATE TABLE logo_assets(logo_key INTEGER PRIMARY KEY, "
            "canonical_url TEXT, original_url_ref TEXT)"
        )
        connection.execute("INSERT INTO logo_assets VALUES(1, ?, ?)", (raw, raw))
        if with_observations:
            connection.execute(
                "CREATE TABLE logo_observations(logo_key INTEGER, etag TEXT)"
            )
        _bare_store(path, connection)._migrate_v3_to_v4()
        row = connection.execute(
            "SELECT canonical_url, original_url_ref FROM logo_assets"
        ).fetchone()
        assert row[0] == iptv_catalog.logo_url_key(raw)
        assert "segredo" not in row[1]
        if with_observations:
            columns = [
                row[1]
                for row in connection.execute("PRAGMA table_info(logo_observations)")
            ]
            assert columns == [
                "logo_key",
                "etag",
                "last_modified",
                "final_url_ref",
                "duration_ms",
            ]
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
    finally:
        connection.close()


_V4_SCHEMA = """
CREATE TABLE pipeline_runs(run_id TEXT PRIMARY KEY);
CREATE TABLE stream_variants(variant_id INTEGER PRIMARY KEY);
CREATE TABLE sources(source_id INTEGER PRIMARY KEY);
CREATE TABLE stream_origins(
  origin_id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, variant_id INTEGER NOT NULL,
  source_id INTEGER NOT NULL, raw_title TEXT NOT NULL, raw_attrs_json TEXT NOT NULL,
  raw_extra_json TEXT NOT NULL DEFAULT '[]', raw_source_notes TEXT NOT NULL DEFAULT '',
  source_group_raw TEXT NOT NULL, ordinal INTEGER NOT NULL,
  UNIQUE(run_id,source_id,ordinal)
);
INSERT INTO pipeline_runs VALUES('run-a');
INSERT INTO stream_variants VALUES(1);
INSERT INTO sources VALUES(1);
PRAGMA user_version=4;
"""


def _v4_catalog(path: Path, origins: int) -> sqlite3.Connection:
    connection = _raw_connection(path)
    connection.executescript(_V4_SCHEMA)
    # Uma transação só: sem ela cada linha custa um fsync.
    connection.execute("BEGIN")
    connection.executemany(
        "INSERT INTO stream_origins(run_id,variant_id,source_id,raw_title,"
        "raw_attrs_json,source_group_raw,ordinal) VALUES('run-a',1,1,'Canal','{}','g',?)",
        ((ordinal,) for ordinal in range(origins)),
    )
    connection.execute("COMMIT")
    return connection


def test_v4_to_v5_reuses_payloads_across_fetch_batches(tmp_path):
    path = tmp_path / "catalog.db"
    # Mais de um lote de 5000: o segundo só encontra payloads já inseridos.
    connection = _v4_catalog(path, 5001)
    try:
        _bare_store(path, connection)._migrate_v4_to_v5()
        assert (
            connection.execute("SELECT COUNT(*) FROM origin_payloads").fetchone()[0]
            == 1
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM stream_origins").fetchone()[0]
            == 5001
        )
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5
    finally:
        connection.close()


class _CountMismatch:
    """Conexão real que mente na contagem de conferência da migração."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def execute(self, statement, *args):
        if " ".join(statement.split()) == "SELECT COUNT(*) FROM stream_origins":
            return self._connection.execute("SELECT 999")
        return self._connection.execute(statement, *args)

    def executemany(self, statement, rows):
        return self._connection.executemany(statement, rows)


def test_v4_to_v5_rolls_back_when_copy_count_diverges(tmp_path):
    path = tmp_path / "catalog.db"
    connection = _v4_catalog(path, 2)
    try:
        store = _bare_store(path, _CountMismatch(connection))
        with pytest.raises(RuntimeError, match="copied 2/999 rows"):
            store._migrate_v4_to_v5()
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "origin_payloads" not in tables
        assert "stream_origins_v5" not in tables
    finally:
        connection.close()


# --- Escrita de origens ---------------------------------------------------------


def _entry(**overrides):
    values = {
        "source": "fonte",
        "source_url": "https://lista.example/a.m3u",
        "source_group": "grupo",
        "source_notes": "",
        "url": "https://stream.example/live.m3u8",
        "title": "Canal",
        "attrs": {},
        "extra": [],
        "raw_extinf": "",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_preload_sources_only_and_payload_collision(tmp_path, monkeypatch):
    with CatalogStore(tmp_path / "catalog.db") as store:
        run = PipelineRun.create([])
        store.upsert_run(run, status="running")
        store.record_entry(run, _entry(), 1)
        store._source_ids.clear()
        counts = store.preload_identity_caches(sources=True)
        assert counts["sources"] == 1
        assert counts["variants"] == 1  # cache já populado pela gravação

        monkeypatch.setattr(iptv_catalog, "_origin_payload_hash", lambda *_v: "x")
        store._origin_payload_ids.clear()
        store._origin_payload_id("A", "{}", "[]", "", "")
        store._origin_payload_ids.clear()
        with pytest.raises(RuntimeError, match="hash collision"):
            store._origin_payload_id("B", "{}", "[]", "", "")


def test_rendered_origin_without_extinf_keeps_only_render_marker(tmp_path):
    with CatalogStore(tmp_path / "catalog.db") as store:
        run = PipelineRun.create([])
        store.upsert_run(run, status="running")
        entry = _entry(
            source_url=f"catalog-normalized-rendered://{run.run_id}",
            raw_extinf="sem cabeçalho",
        )
        store.record_entry(run, entry, 1)
        assert store.backfill_variant_structure(run, entry) == 1
        rows = store.connection.execute(
            "SELECT raw_attrs_json FROM stream_origins_full"
        ).fetchall()
        attrs = json.loads(rows[0][0])
        assert attrs == {"_catalog_title_rendered": "1"}


def test_empty_title_is_not_evidence_of_ambiguity():
    entries = [
        SimpleNamespace(title=title, attrs={"tvg-id": "canal"})
        for title in ("", "Leste", "Oeste")
    ]
    assert iptv_catalog.ambiguous_tvg_ids(entries[:2]) == set()
    assert iptv_catalog.ambiguous_tvg_ids(entries) == {"canal"}
