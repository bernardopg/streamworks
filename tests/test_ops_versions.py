"""OPS-02 e OPS-03: derivados do snapshot e versões visíveis no Control Room."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import channel_index
import channel_index_build
import control_room_overview as overview
import control_room_server as crs
from iptv_vod_metadata import MetadataCache

REPO = Path(__file__).resolve().parents[1]
CI_TOOLS = REPO / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

import run_state  # noqa: E402

SPEC = importlib.util.spec_from_file_location(
    "publish_status_ops", CI_TOOLS / "publish_status.py"
)
assert SPEC and SPEC.loader
publish_status = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish_status)

HEAD = "a" * 40
OTHER = "b" * 40


def _start(root: Path, run_id: str = "run-1", kind: str = "daily") -> None:
    run_state.record_start(root, run_id=run_id, kind=kind, preset="p", slot="s")


# ── run_state ──────────────────────────────────────────────────────────────


def test_post_publish_steps_accumulate_and_keep_the_run_status(tmp_path: Path) -> None:
    _start(tmp_path)
    run_state.record_post_publish(
        tmp_path, run_id="run-1", step="country-playlist", status="ok", seconds=3
    )
    payload = run_state.record_post_publish(
        tmp_path,
        run_id="run-1",
        step="channel-index",
        status="failed",
        seconds=9,
        detail="x" * 300,
        at="2026-12-09T10:00:00+00:00",
    )
    block = payload["post_publish"]
    assert block["status"] == "failed"
    assert block["failed_steps"] == ["channel-index"]
    assert block["steps"]["country-playlist"] == {
        "status": "ok",
        "at": block["steps"]["country-playlist"]["at"],
        "seconds": 3,
    }
    assert len(block["steps"]["channel-index"]["detail"]) == 200
    assert block["updated_at"] == "2026-12-09T10:00:00+00:00"
    assert payload["status"] == "running"
    latest = run_state.latest(tmp_path, "daily")
    assert latest["post_publish"]["status"] == "failed"

    # Reexecutar o passo com sucesso limpa a falha.
    again = run_state.record_post_publish(
        tmp_path, run_id="run-1", step="channel-index", status="ok"
    )
    assert again["post_publish"] == {
        **again["post_publish"],
        "status": "ok",
        "failed_steps": [],
    }
    # O terminal preserva o bloco dos derivados.
    finished = run_state.record_finish(
        tmp_path, run_id="run-1", status="completed", exit_code=0
    )
    assert finished["post_publish"]["status"] == "ok"


def test_post_publish_rejects_unknown_step_status_and_run(tmp_path: Path) -> None:
    _start(tmp_path)
    with pytest.raises(ValueError, match="passo"):
        run_state.record_post_publish(tmp_path, run_id="run-1", step="x", status="ok")
    with pytest.raises(ValueError, match="status"):
        run_state.record_post_publish(
            tmp_path, run_id="run-1", step="channel-index", status="talvez"
        )
    with pytest.raises(FileNotFoundError):
        run_state.record_post_publish(
            tmp_path, run_id="run-2", step="channel-index", status="ok"
        )


def test_compute_versions_drop_unknown_revision(tmp_path: Path) -> None:
    payload = run_state.record_compute_versions(
        tmp_path,
        checkout=HEAD,
        branch="main",
        dirty=False,
        image="streamworks-local:1",
        image_revision="unknown",
        at="2026-12-09T10:00:00+00:00",
    )
    assert payload["image_revision"] is None
    stored = json.loads(
        (tmp_path / "data" / "run-state" / "compute-versions.json").read_text("utf-8")
    )
    assert stored == payload
    assert stored["checkout"] == HEAD and stored["dirty"] is False


def _cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CI_TOOLS / "run_state.py"), "--root", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_post_publish_and_compute_versions(tmp_path: Path) -> None:
    _start(tmp_path)
    result = _cli(
        tmp_path,
        "post-publish",
        "--run-id",
        "run-1",
        "--step",
        "index-check",
        "--status",
        "failed",
        "--seconds",
        "2",
        "--detail",
        "rc=2",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["post_publish"]["failed_steps"] == ["index-check"]

    result = _cli(
        tmp_path,
        "compute-versions",
        "--checkout",
        HEAD,
        "--branch",
        "feat/x",
        "--dirty",
        "--image",
        "streamworks-local:1",
        "--image-revision",
        OTHER,
        "--main",
        HEAD,
    )
    assert result.returncode == 0, result.stderr
    stored = json.loads(result.stdout)
    assert stored["dirty"] is True and stored["image_revision"] == OTHER
    assert stored["main"] == HEAD


# ── publish_status ─────────────────────────────────────────────────────────


def test_status_carries_latest_derivatives_and_compute(tmp_path: Path) -> None:
    assert publish_status._derivatives(tmp_path) is None
    assert publish_status._compute_versions(tmp_path) is None
    _start(tmp_path, "run-old")
    _start(tmp_path, "run-new")
    _start(tmp_path, "run-none")
    run_state.record_post_publish(
        tmp_path,
        run_id="run-old",
        step="channel-index",
        status="ok",
        at="2026-12-08T10:00:00+00:00",
    )
    run_state.record_post_publish(
        tmp_path,
        run_id="run-new",
        step="index-check",
        status="failed",
        seconds=1,
        detail="rc=2",
        at="2026-12-09T10:00:00+00:00",
    )
    # Um bloco corrompido não derruba o status.
    broken = tmp_path / "data" / "run-state" / "run-broken.json"
    broken.write_text(
        json.dumps({"run_id": "run-broken", "post_publish": {"steps": [1]}}),
        encoding="utf-8",
    )
    run_state.record_compute_versions(
        tmp_path,
        checkout=HEAD,
        branch="main",
        dirty=False,
        image="img",
        image_revision=HEAD,
    )
    derivatives = publish_status._derivatives(tmp_path)
    assert derivatives == {
        "run_id": "run-new",
        "kind": "daily",
        "status": "failed",
        "failed_steps": ["index-check"],
        "steps": {
            "index-check": {
                "status": "failed",
                "seconds": 1,
                "detail": "rc=2",
                "at": "2026-12-09T10:00:00+00:00",
            }
        },
        "updated_at": "2026-12-09T10:00:00+00:00",
    }
    status = publish_status.build_status(tmp_path, process_commands=[])
    assert status["derivatives"] == derivatives
    assert status["compute"]["image_revision"] == HEAD
    assert set(status["compute"]) == set(publish_status._COMPUTE_FIELDS)


# ── channel_index_build --verify ───────────────────────────────────────────


def _write_index(path: Path, run_id: str, schema: str | None = None) -> None:
    channel_index.write(path, [], {"run_id": run_id, "cards": "0"})
    if schema is not None:
        import sqlite3

        with sqlite3.connect(path) as connection:
            connection.execute("UPDATE meta SET value=? WHERE key='schema'", (schema,))
        connection.close()


def test_verify_index_against_published_run(tmp_path: Path) -> None:
    index = tmp_path / "channel_index.db"
    assert channel_index.read_meta(index) is None
    assert channel_index_build.verify(index, "run-1") == (
        False,
        f"índice ausente ou ilegível: {index}",
    )
    _write_index(index, "run-1")
    assert channel_index.read_meta(index)["run_id"] == "run-1"
    ok, message = channel_index_build.verify(index, "run-1")
    assert ok and "run-1 com 0 cards" in message
    ok, message = channel_index_build.verify(index, "run-2")
    assert not ok and "índice do run run-1" in message and "run-2" in message
    ok, message = channel_index_build.verify(index, None)
    assert not ok and "nenhum snapshot publicado" in message
    _write_index(index, "run-1", schema="0")
    ok, message = channel_index_build.verify(index, "run-1")
    assert not ok and "esquema 0" in message


def test_read_meta_of_a_non_index_file_is_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bogus = tmp_path / "x.db"
    bogus.write_text("não é sqlite", encoding="utf-8")
    assert channel_index.read_meta(bogus) is None

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise channel_index.sqlite3.OperationalError("bloqueado")

    monkeypatch.setattr(channel_index.sqlite3, "connect", refuse)
    assert channel_index.read_meta(bogus) is None


def test_verify_cli_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    index = tmp_path / "channel_index.db"
    _write_index(index, "run-1")
    argv = ["--verify", "--output", str(index), "--run-id"]
    assert channel_index_build.main([*argv, "run-1"]) == 0
    assert "run-1" in capsys.readouterr().out
    assert channel_index_build.main([*argv, "run-9"]) == 2
    assert "run-9" in capsys.readouterr().err


# ── control_room_overview ──────────────────────────────────────────────────


def test_code_revision_from_env_head_ref_and_packed_refs(tmp_path: Path) -> None:
    assert overview.code_revision(tmp_path, {"STREAMWORKS_REVISION": HEAD}) == HEAD
    assert overview.code_revision(tmp_path, {"STREAMWORKS_REVISION": "unknown"}) is None
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text(f"{OTHER}\n", encoding="utf-8")
    assert overview.code_revision(tmp_path, {}) == OTHER
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "packed-refs").write_text(
        f"# pack-refs\n{OTHER} refs/heads/outro\n{HEAD} refs/heads/main\n",
        encoding="utf-8",
    )
    assert overview.code_revision(tmp_path, {}) == HEAD
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "refs" / "heads" / "main").write_text(f"{OTHER}\n", encoding="utf-8")
    assert overview.code_revision(tmp_path, {}) == OTHER
    (git / "refs" / "heads" / "main").write_text("lixo\n", encoding="utf-8")
    assert overview.code_revision(tmp_path, {}) is None


def test_versions_aligned_have_no_warnings() -> None:
    result = overview.versions_overview(
        code_revision=HEAD,
        index_meta={"run_id": "run-1", "built_at": "t", "cards": "10", "urls": "x"},
        published_run_id="run-1",
        pipeline_status={
            "compute": {"checkout": HEAD, "branch": "main", "image_revision": HEAD},
            "derivatives": {"run_id": "run-1", "status": "ok"},
        },
    )
    assert result["status"] == "ok" and result["warnings"] == []
    assert result["index"] == {
        "run_id": "run-1",
        "built_at": "t",
        "cards": 10,
        "urls": None,
        "matches_published": True,
    }


def test_versions_explain_every_divergence() -> None:
    result = overview.versions_overview(
        code_revision=OTHER,
        index_meta={"run_id": "run-old"},
        published_run_id="run-new",
        pipeline_status={
            "compute": {
                "checkout": HEAD,
                "branch": "feat/x",
                "dirty": True,
                "image_revision": "c" * 40,
            },
            "derivatives": {
                "run_id": "run-new",
                "status": "failed",
                "failed_steps": ["channel-index"],
            },
        },
    )
    warnings = "\n".join(result["warnings"])
    assert result["status"] == "warn"
    assert "Índice de canais do run run-old, mas o snapshot publicado é run-new" in (
        warnings
    )
    assert "Derivados do run run-new falharam: channel-index." in warnings
    assert f"Imagem do cálculo em {'c' * 12}, o checkout em {HEAD[:12]}" in warnings
    assert "fora do main ou com alterações locais" in warnings
    assert f"Host roda {OTHER[:12]}, cálculo roda {'c' * 12}." in warnings


def test_image_is_compared_with_main_when_recorded() -> None:
    """OPS-01: a imagem segue o origin/main; o branch do checkout não conta."""
    aligned = overview.versions_overview(
        code_revision=HEAD,
        index_meta={"run_id": "run-1"},
        published_run_id="run-1",
        pipeline_status={
            "compute": {
                "main": HEAD,
                "checkout": OTHER,
                "branch": "main",
                "image_revision": HEAD,
            }
        },
    )
    assert aligned["warnings"] == []
    behind = overview.versions_overview(
        code_revision=OTHER,
        index_meta={"run_id": "run-1"},
        published_run_id="run-1",
        pipeline_status={
            "compute": {"main": HEAD, "checkout": HEAD, "image_revision": OTHER}
        },
    )
    assert any(
        f"Imagem do cálculo em {OTHER[:12]}, o main em {HEAD[:12]}" in w
        for w in behind["warnings"]
    )


def test_versions_missing_pieces() -> None:
    result = overview.versions_overview(
        code_revision=None,
        index_meta=None,
        published_run_id=None,
        pipeline_status={
            "compute": {"checkout": HEAD, "image_revision": None},
            "derivatives": {"status": "failed"},
        },
    )
    warnings = "\n".join(result["warnings"])
    assert "Índice de canais ausente" in warnings
    assert "Derivados do run ? falharam: passo desconhecido." in warnings
    assert "Revisão do código do host desconhecida" in warnings
    assert "Imagem do cálculo sem revisão gravada" in warnings
    assert result["index"] is None and result["compute"]["checkout"] == HEAD
    empty = overview.versions_overview(
        code_revision=HEAD,
        index_meta={"run_id": ""},
        published_run_id=None,
        pipeline_status=None,
    )
    assert empty["compute"] is None and empty["derivatives"] is None
    assert empty["index"]["matches_published"] is False
    assert empty["warnings"] == []


# ── Control Room: contrato das rotas ───────────────────────────────────────


def test_versions_payload_reads_index_meta_status_and_pointer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(crs, "ROOT", tmp_path)
    monkeypatch.setenv("STREAMWORKS_REVISION", HEAD)
    data_dir = Path(crs.DATA_DIR)
    _write_index(data_dir / "channel_index.db", "run-1")
    crs.CURRENT_SNAPSHOT_POINTER.parent.mkdir(parents=True, exist_ok=True)
    crs.CURRENT_SNAPSHOT_POINTER.write_text(
        json.dumps({"run_id": "run-1"}), encoding="utf-8"
    )
    status_file = crs.DASHBOARD_FILE.parent / "pipeline-status.json"
    status_file.parent.mkdir(parents=True, exist_ok=True)
    status_file.write_text(
        json.dumps(
            {"compute": {"checkout": HEAD, "branch": "main", "image_revision": HEAD}}
        ),
        encoding="utf-8",
    )
    cache = MetadataCache(crs.VOD_METADATA_CACHE)
    cache.store("movie", "ben hur|1959", {"title": "Ben-Hur", "omdb_pending": True})
    cache.store("movie", "nada", None)
    cache.store("series", "lost", {"title": "Lost"})
    versions = crs._versions_payload()
    assert versions["code_revision"] == HEAD
    assert versions["index"]["matches_published"] is True
    assert versions["warnings"] == []
    metadata = versions["metadata"]
    assert metadata["available"] is True
    assert (metadata["movies"], metadata["series"], metadata["omdb_pending"]) == (
        1,
        1,
        1,
    )
    assert str(metadata["updated_at"]).endswith("+00:00")

    # Índice de outro esquema conta como ausente; status ilegível não quebra.
    _write_index(data_dir / "channel_index.db", "run-1", schema="0")
    status_file.write_text("[]", encoding="utf-8")
    versions = crs._versions_payload()
    assert versions["index"] is None and versions["compute"] is None
    status_file.write_text("{", encoding="utf-8")
    assert crs._versions_payload()["compute"] is None


def test_state_and_operations_routes_expose_versions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from test_control_room_http_contracts import payload, request, server_for

    monkeypatch.setattr(crs, "ROOT", tmp_path)
    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    monkeypatch.setenv("STREAMWORKS_REVISION", HEAD)
    keys = {
        "status",
        "code_revision",
        "compute",
        "index",
        "published_run_id",
        "derivatives",
        "metadata",
        "warnings",
    }
    with server_for() as (port, _store):
        state = payload(request(port, "GET", "/api/state")[2])
        ops = payload(request(port, "GET", "/api/operations/overview")[2])
    for body in (state, ops):
        assert set(body["versions"]) == keys
        assert body["versions"]["code_revision"] == HEAD
        assert body["versions"]["index"] is None
        assert any(
            "Índice de canais ausente" in w for w in body["versions"]["warnings"]
        )


def test_versions_warn_when_vod_metadata_missing_on_host() -> None:
    """AUD-07: o cache de fichas nunca chegava ao host, sem aviso nenhum."""
    result = overview.versions_overview(
        code_revision=HEAD,
        index_meta={"run_id": "run-1"},
        published_run_id="run-1",
        pipeline_status={},
        metadata={"available": False},
    )
    assert result["metadata"] == {"available": False}
    assert any("Fichas do Cinema ausentes" in w for w in result["warnings"])
    assert crs._vod_metadata_summary(Path("/nao/existe.db")) == {"available": False}


def test_vod_metadata_summary_is_counted_once_per_file_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AUD-18: contar as fichas custava ~400 ms em cada /api/state no host."""
    cache = MetadataCache(crs.VOD_METADATA_CACHE)
    cache.store("movie", "ben hur|1959", {"title": "Ben-Hur"})
    calls: list[Path] = []
    original = crs.metadata_coverage

    def counted(path: Path) -> dict:
        calls.append(path)
        return original(path)

    monkeypatch.setattr(crs, "metadata_coverage", counted)
    first = crs._vod_metadata_summary(crs.VOD_METADATA_CACHE)
    assert crs._vod_metadata_summary(crs.VOD_METADATA_CACHE) == first
    assert len(calls) == 1 and first["movies"] == 1

    # Cache atualizado pelo cálculo: conta de novo.
    cache.store("movie", "lost|2004", {"title": "Lost"})
    stat = crs.VOD_METADATA_CACHE.stat()
    os.utime(crs.VOD_METADATA_CACHE, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1))
    assert crs._vod_metadata_summary(crs.VOD_METADATA_CACHE)["movies"] == 2
    assert len(calls) == 2
