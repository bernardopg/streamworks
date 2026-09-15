"""Fronteiras de segurança, integridade e rollback do catálogo SQLite."""

from __future__ import annotations

from pathlib import Path

import iptv_catalog as catalog_module
import pytest
from iptv_catalog import CatalogCorruptionError, CatalogStore, PipelineRun


class _RowResult:
    def __init__(self, value: str) -> None:
        self.value = value

    def fetchone(self):
        return (self.value,)


class _IntegrityConnection:
    def __init__(self, value: str) -> None:
        self.value = value

    def execute(self, _statement: str):
        return _RowResult(self.value)


class _FailingMigrationConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: str):
        normalized = " ".join(statement.split())
        self.statements.append(normalized)
        if normalized not in {"BEGIN IMMEDIATE", "ROLLBACK"}:
            raise RuntimeError("migration interrupted")
        return _RowResult("ok")


def _bare_store(path: Path, connection) -> CatalogStore:
    store = object.__new__(CatalogStore)
    store.path = path
    store.connection = connection
    return store


def test_url_security_helpers_cover_malformed_ipv6_and_explicit_secrets() -> None:
    assert catalog_module.sanitize_url("http://[::1]:8080/x?token=secret&x=1") == (
        "http://[::1]:8080/x?token=***&x=1"
    )
    assert catalog_module.sanitize_url("http://host:invalid/x") == "<url-invalida>"
    assert catalog_module.sanitize_url("not-a-url") == "<url-invalida>"
    malformed = catalog_module.canonicalize_stream_url("http://host:invalid/x#frag")
    assert malformed.canonical_url == "http://host:invalid/x"
    relative = catalog_module.canonicalize_stream_url("relative/path")
    assert relative.cache_key == "relative/path"
    assert (
        catalog_module.export_secret_fingerprint(
            "https://example.test/live?token=private",
            authorization_fingerprint="explicit-auth",
        )
        != ""
    )
    assert catalog_module.export_secret_fingerprint("https://example.test/live") == ""


def test_pipeline_run_hash_marks_missing_configuration(tmp_path: Path) -> None:
    missing = tmp_path / "missing.conf"
    present = tmp_path / "present.conf"
    present.write_text("enabled=true", encoding="utf-8")

    first = PipelineRun.create([missing, present])
    second = PipelineRun.create([missing, present])

    assert first.config_hash == second.config_hash
    assert first.run_id != second.run_id


def test_fsync_directory_handles_open_failure_and_closes_descriptor(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        catalog_module.os,
        "open",
        lambda *_args: (_ for _ in ()).throw(OSError("unsupported")),
    )
    catalog_module._fsync_directory(tmp_path)

    events: list[tuple[str, int]] = []
    monkeypatch.setattr(catalog_module.os, "open", lambda *_args: 42)
    monkeypatch.setattr(
        catalog_module.os, "fsync", lambda fd: events.append(("fsync", fd))
    )
    monkeypatch.setattr(
        catalog_module.os, "close", lambda fd: events.append(("close", fd))
    )
    catalog_module._fsync_directory(tmp_path)
    assert events == [("fsync", 42), ("close", 42)]


def test_publish_snapshot_fails_before_mutation_for_existing_run(
    tmp_path: Path,
) -> None:
    run = PipelineRun.create([])
    snapshots = tmp_path / "snapshots"
    snapshots.joinpath(run.run_id).mkdir(parents=True)

    with pytest.raises(FileExistsError, match="snapshot ja existe"):
        catalog_module.publish_snapshot(
            run,
            source_dir=tmp_path / "source",
            snapshots_dir=snapshots,
            pointer_path=tmp_path / "current.json",
            report_path=tmp_path / "report.json",
        )
    assert not (tmp_path / "current.json").exists()


def test_publish_snapshot_cleans_temporary_directory_on_copy_failure(
    tmp_path: Path, monkeypatch
) -> None:
    run = PipelineRun.create([])
    source = tmp_path / "source"
    snapshots = tmp_path / "snapshots"
    source.mkdir()
    source.joinpath("master.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(
        catalog_module.shutil,
        "copy2",
        lambda *_args: (_ for _ in ()).throw(OSError("disk full")),
    )

    with pytest.raises(OSError, match="disk full"):
        catalog_module.publish_snapshot(
            run,
            source_dir=source,
            snapshots_dir=snapshots,
            pointer_path=tmp_path / "current.json",
            report_path=tmp_path / "report.json",
            artifacts=("master.m3u",),
        )
    assert list(snapshots.iterdir()) == []
    assert not (tmp_path / "current.json").exists()


def test_catalog_integrity_checks_are_opt_in_cached_and_fail_closed(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "catalog.db"
    catalog_module._QUICK_CHECKED_CATALOGS.discard(path.resolve())
    store = _bare_store(path, _IntegrityConnection("broken"))

    monkeypatch.delenv("IPTV_CATALOG_STARTUP_CHECK", raising=False)
    store._check_integrity()
    monkeypatch.setenv("IPTV_CATALOG_STARTUP_CHECK", "yes")
    with pytest.raises(CatalogCorruptionError, match="quick_check"):
        store._check_integrity()

    store.connection = _IntegrityConnection("ok")
    store._check_integrity()
    assert path.resolve() in catalog_module._QUICK_CHECKED_CATALOGS
    store.connection = _IntegrityConnection("should-not-run")
    store._check_integrity()
    catalog_module._QUICK_CHECKED_CATALOGS.discard(path.resolve())


def test_constructor_failure_closes_the_sqlite_connection(
    tmp_path: Path, monkeypatch
) -> None:
    closed: list[bool] = []

    class _RecordingConnection:
        row_factory = None

        def execute(self, _statement: str) -> None:
            return None

        def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(
        catalog_module.sqlite3, "connect", lambda *_a, **_k: _RecordingConnection()
    )

    def _explode(_self):
        raise RuntimeError("corrompido")

    monkeypatch.setattr(CatalogStore, "_check_integrity", _explode)

    with pytest.raises(RuntimeError, match="corrompido"):
        CatalogStore(tmp_path / "catalog.db")

    assert closed == [True]


def test_explicit_integrity_audit_rejects_corruption(tmp_path: Path) -> None:
    store = _bare_store(tmp_path / "catalog.db", _IntegrityConnection("corrupt"))
    with pytest.raises(CatalogCorruptionError, match="integrity_check"):
        store.verify_integrity()
    store.connection = _IntegrityConnection("ok")
    store.verify_integrity()


@pytest.mark.parametrize(
    "migration",
    [
        CatalogStore._migrate_v1_to_v2,
        CatalogStore._migrate_v2_to_v3,
        CatalogStore._migrate_v3_to_v4,
    ],
)
def test_catalog_migrations_roll_back_on_any_interruption(
    tmp_path: Path, migration
) -> None:
    connection = _FailingMigrationConnection()
    store = _bare_store(tmp_path / "catalog.db", connection)

    with pytest.raises(RuntimeError, match="migration interrupted"):
        migration(store)

    assert connection.statements[0] == "BEGIN IMMEDIATE"
    assert connection.statements[-1] == "ROLLBACK"


def test_catalog_permission_hardening_is_best_effort(
    tmp_path: Path, monkeypatch
) -> None:
    database = tmp_path / "catalog.db"
    database.write_bytes(b"")
    store = _bare_store(database, _IntegrityConnection("ok"))
    monkeypatch.setattr(
        Path,
        "chmod",
        lambda *_args: (_ for _ in ()).throw(OSError("read-only filesystem")),
    )

    catalog_module._private_directory(tmp_path / "private")
    store._secure_database_files()
    assert (tmp_path / "private").is_dir()
