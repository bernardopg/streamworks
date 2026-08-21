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
