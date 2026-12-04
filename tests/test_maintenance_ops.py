"""Retenção de snapshots, adoção de logos e modo real do gate de cutover."""

from __future__ import annotations

import hashlib
import json
import os
import time

import pytest
from conftest import make_m3u

import iptv_logo
import iptv_pipeline
from iptv_catalog import CatalogStore, PipelineRun


def _make_snapshots(root, names):
    root.mkdir(parents=True, exist_ok=True)
    for offset, name in enumerate(names):
        snap = root / name
        snap.mkdir()
        (snap / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")
        stamp = time.time() - (len(names) - offset) * 3600
        os.utime(snap, (stamp, stamp))


def test_prune_snapshots_keeps_recent_and_pointer_referenced(project_env, monkeypatch):
    snapshots = project_env["tmp"] / "snapshots"
    _make_snapshots(snapshots, ["old-a", "old-b", "mid", "new-1", "new-2"])
    pointer = project_env["tmp"] / "current.json"
    pointer.write_text(json.dumps({"run_id": "old-a"}), encoding="utf-8")
    active = project_env["tmp"] / "catalog-active.json"
    active.write_text(
        json.dumps(
            {
                "run_id": "old-b",
                "previous_pointer": {"previous_active_run_id": "mid"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    monkeypatch.setattr(iptv_pipeline, "CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr(iptv_pipeline, "CATALOG_ACTIVE_POINTER", active)
    monkeypatch.setattr(
        iptv_pipeline,
        "CATALOG_PROMOTION_POINTER",
        project_env["tmp"] / "missing-promotion.json",
    )

    dry = iptv_pipeline.prune_snapshots(keep=2, apply=False)
    assert dry["removed"] == []  # todos protegidos ou dentro do keep
    assert sorted(dry["protected"]) == ["mid", "old-a", "old-b"]
    assert all((snapshots / name).exists() for name in dry["protected"])

    # Sem proteção de ponteiros, os antigos além do keep caem.
    pointer.unlink()
    active.unlink()
    result = iptv_pipeline.prune_snapshots(keep=2, apply=True)
    assert sorted(result["removed"]) == ["mid", "old-a", "old-b"]
    assert (snapshots / "new-1").exists() and (snapshots / "new-2").exists()
    assert not (snapshots / "old-a").exists()


def test_prune_snapshots_ignores_rollback_ancestors(project_env, monkeypatch):
    snapshots = project_env["tmp"] / "snapshots"
    _make_snapshots(
        snapshots,
        ["ancestor", "rollback", "active", "new-1", "new-2"],
    )
    active = project_env["tmp"] / "catalog-active.json"
    active.write_text(
        json.dumps(
            {
                "run_id": "active",
                "previous_pointer": {
                    "run_id": "rollback",
                    "previous_pointer": {"run_id": "ancestor"},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    monkeypatch.setattr(
        iptv_pipeline,
        "CURRENT_SNAPSHOT_POINTER",
        project_env["tmp"] / "missing-current.json",
    )
    monkeypatch.setattr(iptv_pipeline, "CATALOG_ACTIVE_POINTER", active)
    monkeypatch.setattr(
        iptv_pipeline,
        "CATALOG_PROMOTION_POINTER",
        project_env["tmp"] / "missing-promotion.json",
    )

    result = iptv_pipeline.prune_snapshots(keep=2, apply=True)

    assert sorted(result["protected"]) == ["active", "rollback"]
    assert sorted(result["removed"]) == ["ancestor"]
    assert (snapshots / "active").exists()
    assert (snapshots / "rollback").exists()
    assert not (snapshots / "ancestor").exists()


def _publish_snapshot_dir(root, name, *, body="#EXTM3U\n", stamp_offset=0):
    """Cria um snapshot com manifesto verificável, como ``publish_snapshot``."""
    snap = root / name
    snap.mkdir(parents=True, exist_ok=True)
    (snap / "functional.m3u").write_text(body, encoding="utf-8")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    (snap / "manifest.json").write_text(
        json.dumps({"run_id": name, "sha256": {"functional.m3u": digest}}),
        encoding="utf-8",
    )
    stamp = time.time() - stamp_offset
    os.utime(snap, (stamp, stamp))
    return snap


def test_snapshot_rollback_repoints_after_verifying_hashes(project_env, monkeypatch):
    snapshots = project_env["tmp"] / "snapshots"
    _publish_snapshot_dir(
        snapshots, "run-old", body="#EXTM3U\nold\n", stamp_offset=7200
    )
    _publish_snapshot_dir(snapshots, "run-new", body="#EXTM3U\nnew\n", stamp_offset=60)
    pointer = project_env["tmp"] / "current.json"
    pointer.write_text(json.dumps({"run_id": "run-new"}), encoding="utf-8")
    legacy_current = project_env["current"]
    (legacy_current / "functional.m3u").write_text("#EXTM3U\nnew\n", encoding="utf-8")
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    monkeypatch.setattr(iptv_pipeline, "CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr(iptv_pipeline, "CURRENT_DIR", legacy_current)

    dry = iptv_pipeline.snapshot_rollback()
    assert dry["status"] == "dry_run"
    assert dry["run_id"] == "run-old"
    assert json.loads(pointer.read_text(encoding="utf-8"))["run_id"] == "run-new"

    applied = iptv_pipeline.snapshot_rollback(apply=True)
    restored = json.loads(pointer.read_text(encoding="utf-8"))
    assert applied["status"] == "rolled_back"
    assert restored["run_id"] == "run-old"
    assert restored["previous_run_id"] == "run-new"
    assert restored["rolled_back_at"]
    assert (legacy_current / "functional.m3u").read_text() == "#EXTM3U\nold\n"

    # Roll forward pelo mesmo caminho: a recuperação não depende do pipeline.
    forward = iptv_pipeline.snapshot_rollback(run_id="run-new", apply=True)
    assert forward["run_id"] == "run-new"
    assert json.loads(pointer.read_text(encoding="utf-8"))["run_id"] == "run-new"
    assert (legacy_current / "functional.m3u").read_text() == "#EXTM3U\nnew\n"


def test_snapshot_rollback_refuses_corrupted_snapshot(project_env, monkeypatch):
    snapshots = project_env["tmp"] / "snapshots"
    corrupted = _publish_snapshot_dir(
        snapshots, "run-corrupted", body="#EXTM3U\nold\n", stamp_offset=7200
    )
    _publish_snapshot_dir(snapshots, "run-live", body="#EXTM3U\nnew\n", stamp_offset=60)
    (corrupted / "functional.m3u").write_text("#EXTM3U\ntruncado\n", encoding="utf-8")
    pointer = project_env["tmp"] / "current.json"
    pointer.write_text(json.dumps({"run_id": "run-live"}), encoding="utf-8")
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    monkeypatch.setattr(iptv_pipeline, "CURRENT_SNAPSHOT_POINTER", pointer)

    with pytest.raises(RuntimeError, match="hash divergente"):
        iptv_pipeline.snapshot_rollback(run_id="run-corrupted", apply=True)
    with pytest.raises(RuntimeError, match="nenhum snapshot anterior íntegro"):
        iptv_pipeline.snapshot_rollback(apply=True)
    # O ponteiro público não pode ter sido tocado por uma tentativa recusada.
    assert json.loads(pointer.read_text(encoding="utf-8"))["run_id"] == "run-live"


def test_full_run_history_merges_queue_state_quality_and_log(project_env, monkeypatch):
    data_dir = project_env["data"]
    root = project_env["tmp"]
    logs_dir = root / "logs"
    logs_dir.mkdir()
    (data_dir / "pipeline-queue" / "history").mkdir(parents=True)
    (data_dir / "run-state").mkdir(parents=True)
    snapshots = project_env["tmp"] / "snapshots"
    monkeypatch.setattr(iptv_pipeline, "ROOT", root)
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    pointer = project_env["tmp"] / "current.json"
    pointer.write_text(json.dumps({"run_id": "run-failed"}), encoding="utf-8")
    monkeypatch.setattr(iptv_pipeline, "CURRENT_SNAPSHOT_POINTER", pointer)

    (data_dir / "pipeline-queue" / "history" / "run-failed.json").write_text(
        json.dumps({"id": "run-failed", "kind": "full", "preset": "sweet-daily"}),
        encoding="utf-8",
    )
    (data_dir / "run-state" / "run-run-failed.json").write_text(
        json.dumps(
            {
                "run_id": "run-failed",
                "status": "failed",
                "exit_code": 1,
                "started_at": "2026-09-17T01:00:00+00:00",
                "finished_at": "2026-09-17T02:00:00+00:00",
                "duration": "1h00m",
                "log": "/opt/streamworks/logs/full-run-failed.log",
            }
        ),
        encoding="utf-8",
    )
    (logs_dir / "full-run-failed.log").write_text(
        "[info] validate: concluido total=100 valid=60 publicados=60 invalid=40 cache_hits=0\n",
        encoding="utf-8",
    )
    (data_dir / "reports" / "2026-09-17").mkdir(parents=True)
    (data_dir / "reports" / "2026-09-17" / "quality-run-failed.json").write_text(
        json.dumps(
            {
                "ok": False,
                "errors": ["falhas transitórias não resolvidas: 22.0%"],
                "transient_pct": 22.0,
                "held_pct": 0.0,
                "gate_mode": "enforcing",
                "gate_max_transient_pct": 15.0,
                "valid_drop_pct": None,
            }
        ),
        encoding="utf-8",
    )

    rows = iptv_pipeline.full_run_history(limit=10)
    assert len(rows) == 1
    row = rows[0]
    assert row["run_id"] == "run-failed"
    assert row["status"] == "failed"
    assert row["results"] == {
        "total": 100,
        "valid": 60,
        "published": 60,
        "invalid": 40,
        "cache_hits": 0,
    }
    assert row["quality"]["transient_pct"] == 22.0
    assert row["is_active"] is True
    assert row["has_snapshot"] is False


def test_run_history_helpers_handle_missing_and_partial_data(project_env, monkeypatch):
    data_dir = project_env["data"]
    root = project_env["tmp"]
    monkeypatch.setattr(iptv_pipeline, "ROOT", root)
    snapshots = root / "snapshots"
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    pointer = root / "current.json"
    pointer.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(iptv_pipeline, "CURRENT_SNAPSHOT_POINTER", pointer)

    assert iptv_pipeline._load_run_connection("") is None
    assert iptv_pipeline._load_run_connection("../unsafe") is None
    assert iptv_pipeline._load_run_connection("missing") is None
    state_dir = data_dir / "run-state"
    state_dir.mkdir()
    (state_dir / "run-invalid.json").write_text("[]", encoding="utf-8")
    assert iptv_pipeline._load_run_connection("invalid") is None
    (state_dir / "run-empty-connection.json").write_text("{}", encoding="utf-8")
    assert iptv_pipeline._load_run_connection("empty-connection") is None
    (state_dir / "run-connected.json").write_text(
        json.dumps({"connection": {"summary": "Mullvad ligada"}}),
        encoding="utf-8",
    )
    assert iptv_pipeline._load_run_connection("connected") == {
        "summary": "Mullvad ligada"
    }

    assert iptv_pipeline._read_log_tail(root / "missing.log") == ""
    large = root / "large.log"
    large.write_bytes(b"prefix\xff" + b"x" * 32 + b"tail")
    assert iptv_pipeline._read_log_tail(large, max_bytes=12) == "xxxxxxxx tail".replace(
        " ", ""
    )

    assert iptv_pipeline._full_run_quality("missing") is None
    reports = data_dir / "reports" / "2026-09-18"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "quality-empty.json").write_text("{}", encoding="utf-8")
    assert iptv_pipeline._full_run_quality("empty") is None
    (reports / "quality-approved.json").write_text(
        json.dumps({"ok": True}), encoding="utf-8"
    )
    assert iptv_pipeline._full_run_quality("approved") == {"ok": True}

    queue_dir = data_dir / "pipeline-queue" / "history"
    queue_dir.mkdir(parents=True)
    (queue_dir / "ignored.json").write_text("{}", encoding="utf-8")
    (queue_dir / "older.json").write_text(
        json.dumps({"id": "older", "started_at": "2026-09-17T01:00:00Z"}),
        encoding="utf-8",
    )
    (state_dir / "run-newer.json").write_text(
        json.dumps(
            {
                "run_id": "newer",
                "kind": "daily",
                "started_at": "2026-09-18T01:00:00Z",
                "connection": "invalid",
                "log": "no-summary.log",
            }
        ),
        encoding="utf-8",
    )
    (state_dir / "run-empty.json").write_text("{}", encoding="utf-8")
    (root / "logs").mkdir()
    (root / "logs" / "no-summary.log").write_text("sem resumo\n", encoding="utf-8")
    (snapshots / "newer").mkdir(parents=True)
    (snapshots / "newer" / "manifest.json").write_text("{}", encoding="utf-8")

    rows = iptv_pipeline.full_run_history(limit=0)

    assert len(rows) == 1
    assert rows[0]["run_id"] == "newer"
    assert rows[0]["kind"] == "daily"
    assert rows[0]["results"] is None
    assert rows[0]["quality"] is None
    assert rows[0]["connection"] is None
    assert rows[0]["has_snapshot"] is True
    assert rows[0]["is_active"] is False


def test_activate_full_run_publishes_verified_snapshot(project_env, monkeypatch):
    snapshots = project_env["tmp"] / "snapshots"
    _publish_snapshot_dir(snapshots, "run-new", body="#EXTM3U\nnew\n", stamp_offset=60)
    pointer = project_env["tmp"] / "current.json"
    pointer.write_text(json.dumps({"run_id": "run-old"}), encoding="utf-8")
    legacy_current = project_env["current"]
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    monkeypatch.setattr(iptv_pipeline, "CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr(iptv_pipeline, "CURRENT_DIR", legacy_current)

    result = iptv_pipeline.activate_full_run("run-new")
    assert result["ok"] is True
    assert result["status"] == "rolled_back"
    assert json.loads(pointer.read_text(encoding="utf-8"))["run_id"] == "run-new"
    assert (legacy_current / "functional.m3u").read_text() == "#EXTM3U\nnew\n"

    missing = iptv_pipeline.activate_full_run("does-not-exist")
    assert missing["ok"] is False
    assert "error" in missing

    invalid = iptv_pipeline.activate_full_run("../etc/passwd")
    assert invalid == {"ok": False, "error": "run_id inválido"}


def test_activate_full_run_refuses_failed_quality_gate(project_env, monkeypatch):
    snapshots = project_env["tmp"] / "snapshots"
    _publish_snapshot_dir(snapshots, "run-rejected", body="#EXTM3U\nrejected\n")
    monkeypatch.setattr(iptv_pipeline, "SNAPSHOTS_DIR", snapshots)
    reports = project_env["data"] / "reports" / "2026-09-18"
    reports.mkdir(parents=True)
    (reports / "quality-run-rejected.json").write_text(
        json.dumps({"ok": False, "errors": ["transient_pct acima do teto"]}),
        encoding="utf-8",
    )

    result = iptv_pipeline.activate_full_run("run-rejected")

    assert result == {
        "ok": False,
        "error": "run reprovado pelo quality gate não pode ser publicado",
    }


def test_apply_logo_overrides_fills_only_missing_logo(project_env):
    current = project_env["current"]
    content = (
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-id="a" tvg-logo="https://keep.example/a.png",Com Logo\n'
        "https://stream.example/a.m3u8\n"
        '#EXTINF:-1 tvg-id="b" group-title="Test",Sem Logo\n'
        "https://stream.example/b.m3u8\n"
        "#EXTINF:-1,Sem Atributos\n"
        "https://stream.example/c.m3u8\n"
    )
    (current / "functional.m3u").write_text(content, encoding="utf-8")
    (project_env["profile_current"] / "brasil.m3u").write_text(
        content, encoding="utf-8"
    )

    changed = iptv_pipeline._apply_logo_overrides(
        {
            "https://stream.example/b.m3u8": "https://logo.example/b.png",
            "https://stream.example/c.m3u8": "https://logo.example/c.png",
        }
    )
    assert changed == 4  # 2 entradas × 2 arquivos

    updated = (current / "functional.m3u").read_text(encoding="utf-8")
    assert 'tvg-logo="https://keep.example/a.png"' in updated
    assert updated.count('tvg-logo="https://logo.example/b.png"') == 1
    assert '#EXTINF:-1 tvg-logo="https://logo.example/c.png",Sem Atributos' in updated
    profile = (project_env["profile_current"] / "brasil.m3u").read_text(
        encoding="utf-8"
    )
    assert 'tvg-logo="https://logo.example/b.png"' in profile


def test_apply_logo_overrides_streams_files_without_loading_them(
    project_env, monkeypatch
):
    """Regressão do OOM de 2026-12-04: o master inteiro não pode ir à memória."""
    current = project_env["current"]
    functional = current / "functional.m3u"
    functional.write_text(
        "#EXTM3U\n"
        "#EXTINF:-1,Sem Logo\n"
        "#EXTVLCOPT:http-user-agent=Teste\n"
        "\n"
        "https://stream.example/b.m3u8\n"
        "https://orfao.example/sem-extinf.m3u8\n"
        '#EXTINF:-1 tvg-logo="https://morta.example/x.png",Logo Morta\n'
        "https://stream.example/x.m3u8\n"
        "#EXTINF:-1,Sem URL no fim\n",
        encoding="utf-8",
    )
    untouched = current / "vod-normalized.m3u"
    untouched.write_text(
        "#EXTM3U\n#EXTINF:-1,Filme\nhttps://vod.example/filme.mp4\n",
        encoding="utf-8",
    )
    os.utime(untouched, (1_000_000, 1_000_000))
    untouched_inode = untouched.stat().st_ino
    real_read_text = type(functional).read_text

    def forbid_whole_playlist(self, *args, **kwargs):
        if self.suffix == ".m3u":
            raise AssertionError(f"leitura integral proibida: {self.name}")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(type(functional), "read_text", forbid_whole_playlist)

    changed = iptv_pipeline._apply_logo_overrides(
        {
            "https://stream.example/b.m3u8": "https://logo.example/b.png",
            "https://stream.example/x.m3u8": "https://logo.example/x.png",
            "https://orfao.example/sem-extinf.m3u8": "https://logo.example/o.png",
        },
        replace_existing={"https://stream.example/x.m3u8"},
    )
    monkeypatch.undo()

    assert changed == 2
    assert functional.read_text(encoding="utf-8") == (
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-logo="https://logo.example/b.png",Sem Logo\n'
        "#EXTVLCOPT:http-user-agent=Teste\n"
        "\n"
        "https://stream.example/b.m3u8\n"
        "https://orfao.example/sem-extinf.m3u8\n"
        '#EXTINF:-1 tvg-logo="https://logo.example/x.png",Logo Morta\n'
        "https://stream.example/x.m3u8\n"
        "#EXTINF:-1,Sem URL no fim\n"
    )
    # Arquivo sem nenhuma adoção não é reescrito: VOD de gigabytes fica intacto.
    assert untouched.stat().st_mtime == 1_000_000
    assert untouched.stat().st_ino == untouched_inode
    assert not list(current.glob(".*.logos.tmp"))


def test_apply_logo_overrides_without_overrides_reads_nothing(project_env):
    playlist = project_env["current"] / "functional.m3u"
    playlist.write_text("#EXTM3U\n#EXTINF:-1,A\nhttps://a.example/1.ts\n")
    os.utime(playlist, (1_000_000, 1_000_000))

    assert iptv_pipeline._apply_logo_overrides({}) == 0
    assert playlist.stat().st_mtime == 1_000_000


def test_normalize_removes_malformed_logo_and_keeps_valid_logo(project_env):
    master = project_env["current"] / "master.m3u"
    master.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-logo="height=",Inválida\n'
        "https://stream.example/invalid.m3u8\n"
        '#EXTINF:-1 tvg-logo="https://cdn.example/valid.png",Válida\n'
        "https://stream.example/valid.m3u8\n",
        encoding="utf-8",
    )

    report = iptv_pipeline.normalize_playlist(master)

    assert report["invalid_logos_removed"] == 1
    normalized = (project_env["current"] / "normalized.m3u").read_text(encoding="utf-8")
    assert 'tvg-logo="height="' not in normalized
    assert 'tvg-logo="https://cdn.example/valid.png"' in normalized


def test_scan_logos_adopts_accessible_candidate_during_run(project_env, monkeypatch):
    current = project_env["current"]
    (current / "normalized.m3u").write_text(
        make_m3u(("one.br", "Canal", "https://stream.example/live.m3u8")),
        encoding="utf-8",
    )
    index = iptv_logo.TvLogoIndex.from_paths(
        ["countries/brazil/one-br.png"], tree_sha="test-sha"
    )
    monkeypatch.setattr(
        iptv_pipeline, "load_tv_logo_index", lambda *_args, **_kwargs: index
    )
    candidates = iptv_logo.logo_candidates(title="Canal", tvg_id="one.br", index=index)
    best_url = candidates[0][0]

    def fake_scan(**kwargs):
        return {
            url: iptv_logo.LogoResult(
                url,
                "accessible" if url == best_url else "unreachable",
                "image/png" if url == best_url else "",
                12 if url == best_url else 0,
                "a" * 64 if url == best_url else "",
                200 if url == best_url else None,
            )
            for url in kwargs["urls"]
        }

    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", fake_scan)
    run = PipelineRun.create([])
    monkeypatch.setattr(iptv_pipeline, "current_pipeline_run", lambda: run)

    report = iptv_pipeline.scan_logos(current / "normalized.m3u")
    assert report["adopted_logos"] == 1
    assert report["indexed_matches"] == 1
    assert report["fallback_attempted"] == 0
    assert report["fallback_successes"] == 0
    assert report["adopted_lines"] >= 1
    rewritten = (current / "normalized.m3u").read_text(encoding="utf-8")
    assert f'tvg-logo="{best_url}"' in rewritten

    # A adoção precisa re-registrar a estrutura renderizada, senão o
    # exportador direto reproduz a versão sem logo e o compare rejeita.
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        attrs = [
            str(r[0])
            for r in catalog.connection.execute(
                "SELECT o.raw_attrs_json FROM stream_origins_full o "
                "JOIN sources s ON s.source_id = o.source_id "
                "WHERE o.run_id = ? AND s.name = 'catalog-normalized-rendered'",
                (run.run_id,),
            ).fetchall()
        ]
    assert attrs and any(best_url in item for item in attrs)


def test_scan_logos_replaces_declared_logo_only_after_validated_fallback(
    project_env, monkeypatch
):
    current = project_env["current"]
    explicit = "https://dead.example/logo.png"
    content = (
        "#EXTM3U\n"
        f'#EXTINF:-1 tvg-id="canal.us" group-title="Test" tvg-logo="{explicit}",Canal News\n'
        "https://stream.example/news.m3u8\n"
    )
    (current / "normalized.m3u").write_text(content, encoding="utf-8")
    index = iptv_logo.TvLogoIndex.from_paths(
        ["countries/united-states/canal-news-us.png"], tree_sha="test-sha"
    )
    monkeypatch.setattr(
        iptv_pipeline, "load_tv_logo_index", lambda *_args, **_kwargs: index
    )
    fallback = iptv_logo.logo_candidates(
        title="Canal News",
        tvg_id="canal.us",
        explicit_url=explicit,
        country_code="us",
        fallback_with_explicit=True,
        index=index,
    )[1][0]

    def fake_scan(**kwargs):
        return {
            url: iptv_logo.LogoResult(
                url,
                "accessible" if url == fallback else "inaccessible",
                "image/png" if url == fallback else "",
                http_status=200 if url == fallback else 404,
            )
            for url in kwargs["urls"]
        }

    monkeypatch.setattr(iptv_pipeline, "run_logo_scan", fake_scan)
    run = PipelineRun.create([])
    monkeypatch.setattr(iptv_pipeline, "current_pipeline_run", lambda: run)

    report = iptv_pipeline.scan_logos(current / "normalized.m3u")

    assert report["fallback_successes"] == 1
    assert report["replaced_declared_logos"] == 1
    updated = (current / "normalized.m3u").read_text(encoding="utf-8")
    assert f'tvg-logo="{fallback}"' in updated
    assert explicit not in updated


def test_cutover_status_mode_follows_active_pointer(project_env, monkeypatch):
    monkeypatch.delenv("IPTV_CATALOG_MODE", raising=False)
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        catalog.upsert_run(PipelineRun.create([]), status="completed")

    pointer = project_env["tmp"] / "catalog-active.json"
    monkeypatch.setattr(iptv_pipeline, "CATALOG_ACTIVE_POINTER", pointer)
    assert iptv_pipeline.catalog_cutover_status(1)["mode"] == "shadow"

    pointer.write_text(
        json.dumps({"mode": "active", "run_id": "abc"}), encoding="utf-8"
    )
    assert iptv_pipeline.catalog_cutover_status(1)["mode"] == "active"
