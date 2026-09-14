"""Orquestração da validação completa com filesystem e estágios isolados."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import iptv_ops


def _patch_validation_environment(monkeypatch, tmp_path: Path):
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(iptv_ops, "ROOT", tmp_path)
    monkeypatch.setattr(iptv_ops, "RAW_DIR", raw)
    monkeypatch.setattr(iptv_ops, "today_str", lambda: "2026-07-22")
    notifications = []
    feedback = []
    monkeypatch.setattr(
        iptv_ops,
        "notify_desktop",
        lambda title, message, **kwargs: notifications.append((title, message, kwargs)),
    )
    monkeypatch.setattr(
        iptv_ops,
        "feedback",
        lambda message, **kwargs: feedback.append((message, kwargs)),
    )
    return raw, notifications, feedback


def test_full_validation_success_with_pre_normalize(
    monkeypatch, tmp_path: Path
) -> None:
    raw, notifications, feedback = _patch_validation_environment(monkeypatch, tmp_path)
    today = raw / "2026-07-22"
    today.mkdir()
    (today / "source.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    original = tmp_path / "input.m3u"
    normalized = tmp_path / "normalized.m3u"
    original.write_text("#EXTM3U\n", encoding="utf-8")
    normalized.write_text("#EXTM3U\n", encoding="utf-8")
    stages = []
    monkeypatch.setattr(
        iptv_ops,
        "merge_playlists",
        lambda source: stages.append(("merge", source)) or {},
    )
    monkeypatch.setattr(
        iptv_ops,
        "normalize_playlist",
        lambda: stages.append(("normalize", None)) or {"output": str(normalized)},
    )
    monkeypatch.setattr(
        iptv_ops,
        "validate_playlist",
        lambda *args, **kwargs: stages.append(("validate", args, kwargs)) or {},
    )
    monkeypatch.setattr(
        iptv_ops, "build_profiles", lambda: stages.append(("profiles", None)) or {}
    )
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {"ok": True})
    monkeypatch.setattr(
        iptv_ops,
        "render_dashboard",
        lambda stats: stages.append(("dashboard", stats)) or tmp_path / "index.html",
    )
    monkeypatch.setattr(
        iptv_ops, "archive_outputs", lambda: stages.append(("archive", None))
    )

    result = iptv_ops.run_full_validation(
        workers=2,
        timeout=3,
        input_file=original,
        progress_every=5,
        preset="overpowered",
        lock_dir=tmp_path / "lock",
    )
    assert result["input"] == str(normalized)
    assert stages[2][1][1:3] == (12, 56)
    assert [stage[0] for stage in stages] == [
        "merge",
        "normalize",
        "validate",
        "profiles",
        "dashboard",
        "archive",
    ]
    assert notifications[-1][2]["urgency"] == "normal"
    assert not (tmp_path / "lock").exists()
    assert any(
        "preset=overpowered workers=56 timeout=12s" in item[0] for item in feedback
    )


def test_full_validation_uses_latest_raw_snapshot(monkeypatch, tmp_path: Path) -> None:
    raw, _notifications, feedback = _patch_validation_environment(monkeypatch, tmp_path)
    older = raw / "2026-07-20"
    newer = raw / "2026-07-21"
    older.mkdir()
    newer.mkdir()
    (newer / "source.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    input_file = tmp_path / "input.m3u"
    input_file.write_text("#EXTM3U\n", encoding="utf-8")
    used = []
    monkeypatch.setattr(
        iptv_ops, "merge_playlists", lambda source: used.append(source) or {}
    )
    monkeypatch.setattr(
        iptv_ops, "normalize_playlist", lambda: {"output": str(input_file)}
    )
    monkeypatch.setattr(iptv_ops, "validate_playlist", lambda *_a, **_k: {})
    monkeypatch.setattr(iptv_ops, "build_profiles", lambda: {})
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {})
    monkeypatch.setattr(iptv_ops, "render_dashboard", lambda _stats: tmp_path / "x")
    monkeypatch.setattr(iptv_ops, "archive_outputs", lambda: None)
    iptv_ops.run_full_validation(
        workers=1,
        timeout=1,
        input_file=input_file,
        progress_every=1,
        lock_dir=tmp_path / "lock",
    )
    assert used == [newer]
    assert any("snapshot mais recente" in item[0] for item in feedback)


def test_full_validation_failure_publishes_partial_dashboard(
    monkeypatch, tmp_path: Path
) -> None:
    _raw, notifications, feedback = _patch_validation_environment(monkeypatch, tmp_path)
    input_file = tmp_path / "input.m3u"
    input_file.write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(
        iptv_ops,
        "validate_playlist",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("validação falhou")),
    )
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {"partial": True})
    published = []
    monkeypatch.setattr(
        iptv_ops, "render_dashboard", lambda stats: published.append(stats)
    )
    with pytest.raises(RuntimeError, match="validação falhou"):
        iptv_ops.run_full_validation(
            workers=1,
            timeout=1,
            input_file=input_file,
            progress_every=1,
            pre_normalize=False,
            lock_dir=tmp_path / "lock",
        )
    assert published == [{"partial": True}]
    assert notifications[-1][2]["urgency"] == "critical"
    assert any("estado parcial" in item[0] for item in feedback)
    assert not (tmp_path / "lock").exists()


def test_full_validation_rejects_missing_input_and_active_lock(
    monkeypatch, tmp_path: Path
) -> None:
    _patch_validation_environment(monkeypatch, tmp_path)
    with pytest.raises(FileNotFoundError, match="entrada"):
        iptv_ops.run_full_validation(
            workers=1,
            timeout=1,
            input_file=tmp_path / "missing.m3u",
            progress_every=1,
            lock_dir=tmp_path / "lock",
        )

    input_file = tmp_path / "input.m3u"
    input_file.write_text("#EXTM3U\n", encoding="utf-8")
    lock = tmp_path / "active-lock"
    lock.mkdir()
    (lock / "pid").write_text(str(os.getpid()), encoding="utf-8")
    with pytest.raises(RuntimeError, match="ja rodando"):
        iptv_ops.run_full_validation(
            workers=1,
            timeout=1,
            input_file=input_file,
            progress_every=1,
            lock_dir=lock,
        )


def test_full_validation_recovers_stale_lock(monkeypatch, tmp_path: Path) -> None:
    _patch_validation_environment(monkeypatch, tmp_path)
    input_file = tmp_path / "input.m3u"
    input_file.write_text("#EXTM3U\n", encoding="utf-8")
    lock = tmp_path / "stale-lock"
    lock.mkdir()
    (lock / "pid").write_text("inválido", encoding="utf-8")
    monkeypatch.setattr(iptv_ops, "validate_playlist", lambda *_a, **_k: {})
    monkeypatch.setattr(iptv_ops, "build_profiles", lambda: {})
    monkeypatch.setattr(iptv_ops, "build_stats", lambda: {})
    monkeypatch.setattr(iptv_ops, "render_dashboard", lambda _stats: tmp_path / "x")
    monkeypatch.setattr(iptv_ops, "archive_outputs", lambda: None)
    iptv_ops.run_full_validation(
        workers=1,
        timeout=1,
        input_file=input_file,
        progress_every=1,
        pre_normalize=False,
        lock_dir=lock,
    )
    assert not lock.exists()
