"""O merge repete o cálculo das entradas que não mudaram, e só o cálculo."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

import pytest

import iptv_catalog
import iptv_pipeline as pipeline
from iptv_catalog import CatalogStore, PipelineRun

A = '#EXTINF:-1 tvg-id="a" group-title="TV",Canal A\nhttps://a.example/live.m3u8\n'
B = '#EXTINF:-1 tvg-id="b" group-title="TV",Canal B\nhttps://b.example/live.m3u8\n'


@pytest.fixture
def feedback_log(monkeypatch):
    messages: list[tuple[str, str]] = []
    monkeypatch.setattr(
        pipeline,
        "feedback",
        lambda message, *, level="info": messages.append((level, message)),
    )
    return messages


def _raw(name: str, *entries: str, group: str = "mixed") -> Path:
    path = pipeline.RAW_DIR / pipeline.today_str() / group / f"{name}.m3u"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#EXTM3U\n" + "".join(entries), encoding="utf-8")
    return path


def _merge() -> tuple[str, int]:
    with pipeline.pipeline_run() as run:
        report = pipeline.merge_playlists()
    return run.run_id, report["catalog_ingest"]["reused_entries"]


def _rows(run_id: str) -> tuple[list[tuple], list[tuple]]:
    """Origens e resoluções do run, sem o que é próprio dele."""
    with contextlib.closing(sqlite3.connect(pipeline.DATA_DIR / "catalog.db")) as db:
        origins = db.execute(
            "SELECT s.name,s.source_group,o.variant_id,o.payload_id,o.ordinal "
            "FROM stream_origins o JOIN sources s USING(source_id) "
            "WHERE o.run_id=? ORDER BY 1,2,5",
            (run_id,),
        ).fetchall()
        resolutions = db.execute(
            "SELECT variant_id,channel_key,strategy,confidence,title_normalized,"
            "country,language,kind,genre,quality,reason FROM channel_resolutions "
            "WHERE run_id=? ORDER BY 1",
            (run_id,),
        ).fetchall()
    return origins, resolutions


def _memo_path() -> Path:
    return pipeline.DATA_DIR / "cache" / "ingest" / "origins.db"


def _cold(monkeypatch) -> str:
    with monkeypatch.context() as patch:
        patch.setenv("IPTV_INCREMENTAL_INGEST", "0")
        run_id, reused = _merge()
    assert reused == 0
    return run_id


def test_changed_file_still_reuses_its_unchanged_entries(project_env, monkeypatch):
    _raw("fonte", A, B)
    assert _merge()[1] == 0
    novo = B.replace("Canal B", "Canal B novo")
    _raw("fonte", novo, A)
    warm, reused = _merge()
    assert reused == 1
    assert _rows(warm) == _rows(_cold(monkeypatch))


def test_reuse_survives_what_does_not_decide_an_origin(project_env, monkeypatch):
    """O daily reescreve hosts bloqueados e muda IDs ambíguos de outras fontes."""
    _raw("fonte", A)
    _merge()
    (pipeline.CONFIG_DIR / "blocked_hosts.txt").write_text("blocked.example\n")
    monkeypatch.setenv("IPTV_MAX_WORKERS", "7")
    monkeypatch.setenv("STREAMWORKS_EGRESS_ID", "outra-saida")
    _raw("outra", B, B.replace("Canal B", "Rádio Zeta").replace("live.", "zeta."))
    assert _merge()[1] == 1


def test_shared_url_keeps_the_last_source_of_this_run(project_env, monkeypatch):
    """A resolução é uma por URL: não pode vir de quem a gravou no run anterior."""
    _raw("fonte-a", A)
    other = A.replace("Canal A", "Canal Outro").replace('tvg-id="a"', 'tvg-id="o"')
    _raw("fonte-b", other)
    first, _ = _merge()
    assert {row[1] for row in _rows(first)[1]} == {"id:o"}
    _raw("fonte-b", B)
    warm, reused = _merge()
    assert reused == 1
    assert {row[1] for row in _rows(warm)[1]} == {"id:a", "id:b"}
    assert _rows(warm) == _rows(_cold(monkeypatch))


@pytest.mark.parametrize(
    "change",
    ["token", "header", "position", "country", "salt", "schema", "code", "ambiguous"],
)
def test_what_decides_an_origin_invalidates_it(project_env, monkeypatch, change):
    _raw("fonte", A)
    _merge()
    expected = 0
    if change == "token":
        _raw("fonte", A.replace(".m3u8", ".m3u8?token=novo"))
    elif change == "header":
        _raw("fonte", A.replace("\nhttps", "\n#EXTVLCOPT:http-user-agent=X\nhttps"))
    elif change == "position":
        # A posição é do run atual; o cálculo continua valendo.
        _raw("fonte", B, A)
        expected = 1
    elif change == "country":
        curated = {"canal-a": "pt"}
        monkeypatch.setattr(pipeline, "channel_countries", lambda: curated)
        monkeypatch.setattr(
            iptv_catalog, "channel_countries", lambda path=None: curated
        )
    elif change == "salt":
        monkeypatch.setenv("IPTV_URL_FINGERPRINT_SALT", "outro-sal")
    elif change == "schema":
        monkeypatch.setattr(pipeline, "CATALOG_SCHEMA_VERSION", "outro-schema")
    elif change == "code":
        monkeypatch.setattr(pipeline, "_origin_code_signature", lambda: "outro")
    else:
        _raw("outra", B.replace('tvg-id="b"', 'tvg-id="a"'))
    warm, reused = _merge()
    assert reused == expected
    assert _rows(warm) == _rows(_cold(monkeypatch))


@pytest.mark.parametrize("table", ["stream_variants", "origin_payloads"])
def test_pruned_ids_are_recorded_again(project_env, monkeypatch, table):
    """O SQLite reaproveita IDs livres: um ID guardado apontaria para outro canal."""
    _raw("fonte", A)
    _merge()
    with contextlib.closing(sqlite3.connect(pipeline.DATA_DIR / "catalog.db")) as db:
        for name in ("stream_origins", "channel_resolutions", table):
            db.execute(f"DELETE FROM {name}")
        db.commit()
    warm, reused = _merge()
    assert reused == 0
    assert len(_rows(warm)[0]) == 1
    # O cálculo guardado segue bom para o próximo run.
    assert _merge()[1] == 1


def test_memo_forgets_sources_that_left_and_keeps_no_url(project_env):
    _raw("fica", A.replace(".m3u8", ".m3u8?token=segredo"))
    _raw("sai", B).unlink()
    _raw("sai", B)
    _merge()
    (pipeline.RAW_DIR / pipeline.today_str() / "mixed" / "sai.m3u").unlink()
    _merge()
    with contextlib.closing(sqlite3.connect(_memo_path())) as db:
        assert db.execute("SELECT batch FROM origins").fetchall() == [
            ("mixed/fica.m3u",)
        ]
    raw = _memo_path().read_bytes()
    assert b"segredo" not in raw and b"a.example" not in raw
    assert _memo_path().stat().st_mode & 0o777 == 0o600


def test_corrupt_memo_is_rebuilt(project_env):
    _raw("fonte", A)
    _merge()
    _memo_path().write_bytes(b"isto nao e um banco" * 400)
    assert _merge()[1] == 0
    assert _merge()[1] == 1


def test_unusable_memo_only_warns(project_env, feedback_log):
    _raw("fonte", A)
    _memo_path().mkdir(parents=True)
    run_id, reused = _merge()
    assert reused == 0
    assert len(_rows(run_id)[0]) == 1
    assert any("cache indisponível" in message for _level, message in feedback_log)


@pytest.mark.parametrize("step", ["load", "save", "commit"])
def test_memo_error_in_the_middle_keeps_the_merge(project_env, feedback_log, step):
    _raw("fonte", A)
    run = PipelineRun("run", "2026-12-27T00:00:00+00:00", "config")
    entries = [
        (entry, 1)
        for entry in pipeline.iter_playlist_file(
            pipeline.RAW_DIR / pipeline.today_str() / "mixed" / "fonte.m3u"
        )
    ]
    with (
        contextlib.closing(pipeline._OriginMemo()) as memo,
        CatalogStore(pipeline.DATA_DIR / "catalog.db") as catalog,
    ):
        catalog.upsert_run(run)
        assert memo._db is not None
        if step == "load":
            memo._db.execute("DROP TABLE origins")
        elif step == "save":
            memo._db.execute("DROP TABLE origins")
            memo.load = lambda batch: {}  # type: ignore[method-assign]
        assert pipeline._persist_origins(catalog, run, entries, "x", memo, set()) == 0
        if step == "commit":
            memo._db.execute("DROP TABLE origins")
        memo.commit()
        assert memo._db is None
        count = catalog.connection.execute("SELECT COUNT(*) FROM stream_origins")
        assert count.fetchone()[0] == 1
    assert any("cache indisponível" in message for _level, message in feedback_log)


def test_failed_stage_does_not_keep_partial_memo(project_env, monkeypatch):
    _raw("fonte-a", A)
    _raw("fonte-b", B)
    real = pipeline._persist_origins

    def broken(catalog, run, entries, batch, *rest):
        if batch.endswith("fonte-b.m3u"):
            raise sqlite3.OperationalError("disk full")
        return real(catalog, run, entries, batch, *rest)

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "_persist_origins", broken)
        with pipeline.pipeline_run():
            pipeline.merge_playlists()
    assert _merge()[1] == 0
