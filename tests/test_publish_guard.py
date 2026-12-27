"""AUD-52: trava de queda do catálogo publicado pelo daily."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import iptv_ops
import iptv_pipeline as pipeline
import publish_guard
import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools" / "ci" / "run_pipeline_remote.sh"


def _playlist(path: Path, sources: dict[str, int]) -> None:
    """Playlist sintética com ``n`` entradas por fonte (sem URL real)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    for source, count in sources.items():
        for index in range(count):
            lines.append(f'#EXTINF:-1 iptv-source="{source}",Canal {index}')
            lines.append(f"http://stream.invalid/{source}/{index}.ts")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _snapshot_dir(root: Path, published: dict[str, int], pool: dict[str, int]) -> Path:
    _playlist(root / "functional.m3u", published)
    _playlist(root / "normalized.m3u", pool)
    return root


# ── unidade ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 10.0),
        ("", 10.0),
        ("45", 45.0),
        ("12,5", 12.5),
        ("lixo", 10.0),
        ("0", 0.0),
        ("-5", 0.0),
        ("150", 100.0),
    ],
)
def test_max_drop_pct_reads_the_environment(raw, expected):
    env = {} if raw is None else {"IPTV_PUBLISH_MAX_DROP_PCT": raw}
    assert publish_guard.max_drop_pct(env) == expected


def test_drop_allowed_only_with_an_explicit_yes():
    assert publish_guard.drop_allowed({"IPTV_PUBLISH_ALLOW_DROP": "1"})
    assert publish_guard.drop_allowed({"IPTV_PUBLISH_ALLOW_DROP": " Sim "})
    assert not publish_guard.drop_allowed({"IPTV_PUBLISH_ALLOW_DROP": "0"})
    assert not publish_guard.drop_allowed({})


def test_an_85_percent_drop_is_held_and_names_the_sources(tmp_path):
    """O caso de 2026-12-15: uma fonte grande esvaziou."""
    previous = _snapshot_dir(
        tmp_path / "anterior",
        {"grande": 85, "media": 10, "pequena": 5},
        {"grande": 90, "media": 12, "pequena": 6},
    )
    candidate = _snapshot_dir(
        tmp_path / "novo",
        {"media": 10, "pequena": 5},
        {"media": 12, "pequena": 6, "nova": 3},
    )
    guard = publish_guard.evaluate(
        previous, candidate, limit_pct=30.0, previous_run_id="fd50a00d-aaaa"
    )
    assert guard["held"] is True
    assert guard["reason"] == "queda_acima_do_limite"
    assert guard["published"] == {"before": 100, "after": 15, "drop_pct": 85.0}
    assert guard["pool"] == {"before": 108, "after": 21, "drop_pct": 80.6}
    assert guard["sources"] == [{"source": "grande", "before": 90, "after": 0}]

    text = publish_guard.message("909aa9a5-bbbb", guard)
    assert "Publicados: 100 → 15 (−85,0%; limite 30,0%)" in text
    assert "Pool normalizado: 108 → 21 (−80,6%)" in text
    assert "• grande: 90 → 0" in text
    assert "Publicado no ar: fd50a00d" in text
    assert text.endswith("streamworks cli publish-held --run-id 909aa9a5-bbbb")


def test_a_drop_within_the_limit_publishes(tmp_path):
    previous = _snapshot_dir(tmp_path / "a", {"x": 100}, {"x": 120})
    candidate = _snapshot_dir(tmp_path / "b", {"x": 95}, {"x": 70})
    guard = publish_guard.evaluate(previous, candidate, limit_pct=30.0)
    assert guard["held"] is False
    assert guard["reason"] == "dentro_do_limite"
    assert guard["published"]["drop_pct"] == 5.0
    # O pool caiu 41,7%, mas só os publicados decidem.
    assert guard["pool"]["drop_pct"] == 41.7


def test_growth_is_never_held(tmp_path):
    previous = _snapshot_dir(tmp_path / "a", {"x": 10}, {"x": 10})
    candidate = _snapshot_dir(tmp_path / "b", {"x": 30}, {"x": 30})
    guard = publish_guard.evaluate(previous, candidate, limit_pct=30.0)
    assert guard["held"] is False
    assert guard["published"]["drop_pct"] == -200.0


@pytest.mark.parametrize(
    ("limit", "previous", "reason"),
    [
        (0.0, "ok", "desligada"),
        (30.0, None, "sem_snapshot_publicado"),
        (30.0, "vazio", "snapshot_publicado_sem_playlist"),
    ],
)
def test_without_a_baseline_the_guard_does_not_hold(tmp_path, limit, previous, reason):
    candidate = _snapshot_dir(tmp_path / "novo", {"x": 1}, {"x": 1})
    previous_dir = None
    if previous == "ok":
        previous_dir = _snapshot_dir(tmp_path / "a", {"x": 100}, {"x": 100})
    elif previous == "vazio":
        previous_dir = tmp_path / "vazio"
        previous_dir.mkdir()
    guard = publish_guard.evaluate(previous_dir, candidate, limit_pct=limit)
    assert guard["held"] is False
    assert guard["reason"] == reason


def test_missing_candidate_playlist_counts_as_zero(tmp_path):
    previous = _snapshot_dir(tmp_path / "a", {"x": 10}, {"x": 10})
    candidate = tmp_path / "novo"
    candidate.mkdir()
    guard = publish_guard.evaluate(previous, candidate, limit_pct=30.0)
    assert guard["held"] is True
    assert guard["published"]["after"] == 0
    assert guard["pool"]["after"] is None
    assert guard["sources"] == [{"source": "x", "before": 10, "after": 0}]
    text = publish_guard.message("run", guard)
    assert "Pool normalizado" not in text
    assert "Publicado no ar: ?" in text


def test_entries_without_source_are_grouped(tmp_path):
    path = tmp_path / "p.m3u"
    path.write_text("#EXTM3U\n#EXTINF:-1,Sem fonte\nhttp://x.invalid/a\n")
    assert publish_guard.count_by_source(path) == {"(sem fonte)": 1}
    assert publish_guard.count_by_source(tmp_path / "ausente.m3u") == {}
    assert publish_guard.count_entries(tmp_path / "ausente.m3u") is None


# ── daily de ponta a ponta ────────────────────────────────────────────────


def _install_daily(monkeypatch, project_env, sources: dict[str, int]) -> None:
    """Estágios falsos; o normalize grava as playlists no staging do run."""
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", project_env["tmp"] / "snapshots")
    monkeypatch.setattr(
        pipeline, "CURRENT_SNAPSHOT_POINTER", project_env["tmp"] / "current.json"
    )
    monkeypatch.setattr(
        pipeline, "CATALOG_ACTIVE_POINTER", project_env["tmp"] / "catalog-active.json"
    )

    def normalize():
        current = pipeline.CURRENT_DIR
        _playlist(current / "functional.m3u", sources)
        _playlist(current / "normalized.m3u", sources)
        (current / "master.m3u").write_text("#EXTM3U\n", encoding="utf-8")
        return {"stage": "normalize"}

    monkeypatch.setattr(pipeline, "discover_sources", lambda: {"stage": "discover"})
    monkeypatch.setattr(pipeline, "fetch_sources", lambda: {"stage": "fetch"})
    monkeypatch.setattr(pipeline, "merge_playlists", lambda: {"stage": "merge"})
    monkeypatch.setattr(pipeline, "normalize_playlist", normalize)
    monkeypatch.setattr(pipeline, "validate_playlist", lambda: {"stage": "validate"})
    monkeypatch.setattr(pipeline, "build_profiles", lambda: {"stage": "profiles"})
    monkeypatch.setattr(pipeline, "scan_logos", lambda _path: {"stage": "logos"})
    monkeypatch.setattr(
        pipeline, "build_stats", lambda *_: {"today": pipeline.today_str()}
    )
    monkeypatch.setattr(
        pipeline, "render_dashboard", lambda _stats: project_env["tmp"] / "d.html"
    )
    monkeypatch.setattr(pipeline, "archive_outputs", lambda: {"stage": "archive"})


def _pointer_run(project_env) -> str:
    pointer = project_env["tmp"] / "current.json"
    return json.loads(pointer.read_text(encoding="utf-8"))["run_id"]


def test_daily_holds_a_large_drop_and_release_publishes_it(project_env, monkeypatch):
    monkeypatch.delenv("IPTV_PUBLISH_ALLOW_DROP", raising=False)
    monkeypatch.delenv("IPTV_PUBLISH_MAX_DROP_PCT", raising=False)
    _install_daily(monkeypatch, project_env, {"grande": 85, "media": 15})
    good = pipeline.daily_refresh()
    assert good["status"] == "published"
    legacy = project_env["current"] / "functional.m3u"
    assert legacy.read_text(encoding="utf-8").count("#EXTINF") == 100

    (project_env["tmp"] / "catalog-active.json").write_text(
        json.dumps({"mode": "active"}), encoding="utf-8"
    )
    advanced: list[str] = []
    monkeypatch.setattr(
        pipeline,
        "catalog_cutover_advance",
        lambda run_id: advanced.append(run_id) or {"status": "advanced"},
    )
    _install_daily(monkeypatch, project_env, {"media": 15})
    held = pipeline.daily_refresh()

    # Ponteiro, árvore legada e cutover seguem no run bom.
    assert held["status"] == "held"
    assert held["publication_guard"]["published"] == {
        "before": 100,
        "after": 15,
        "drop_pct": 85.0,
    }
    assert _pointer_run(project_env) == good["run_id"]
    assert legacy.read_text(encoding="utf-8").count("#EXTINF") == 100
    assert advanced == []
    snapshot = Path(held["snapshot"]["snapshot"])
    assert (snapshot / "manifest.json").is_file()
    report_dir = project_env["reports"] / pipeline.today_str()
    run_report = json.loads((report_dir / "run.json").read_text(encoding="utf-8"))
    assert run_report["status"] == "held"
    held_file = report_dir / f"held-{held['run_id']}.json"
    held_payload = json.loads(held_file.read_text(encoding="utf-8"))
    assert held_payload["status"] == "held"
    assert "• grande: 85 → 0" in held_payload["message"]

    summary = pipeline.daily_cli_summary(held)
    assert summary["status"] == "held"
    assert summary["publication_guard"]["held"] is True
    assert "sources" not in summary["publication_guard"]

    calls: list[dict[str, str]] = []
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda argv, env, check: (
            calls.append({"argv": argv[0], **env}) or SimpleNamespace(returncode=0)
        ),
    )
    released = pipeline.publish_held(held["run_id"])
    assert released["status"] == "released"
    assert released["post_publish"] == "ok"
    assert released["catalog_cutover"] == {"status": "advanced"}
    assert advanced == [held["run_id"]]
    assert _pointer_run(project_env) == held["run_id"]
    assert legacy.read_text(encoding="utf-8").count("#EXTINF") == 15
    assert calls[0]["argv"].endswith("tools/ci/post_publish.sh")
    assert calls[0]["STREAMWORKS_RUN_ID"] == held["run_id"]
    assert json.loads(held_file.read_text(encoding="utf-8"))["status"] == "released"

    with pytest.raises(RuntimeError, match="já foi liberado"):
        pipeline.publish_held(held["run_id"], post_publish=False)


def test_held_daily_still_hands_the_vod_inventory_over(project_env, monkeypatch):
    """O job semanal de VOD tem trava própria e não pode ler a lista da véspera."""
    monkeypatch.delenv("IPTV_PUBLISH_ALLOW_DROP", raising=False)
    monkeypatch.delenv("IPTV_PUBLISH_MAX_DROP_PCT", raising=False)
    monkeypatch.setenv("IPTV_DAILY_VOD", "0")
    legacy = project_env["current"]

    def install(sources, vod_titles):
        _install_daily(monkeypatch, project_env, sources)
        normalize = pipeline.normalize_playlist

        def with_vod():
            _playlist(pipeline.CURRENT_DIR / "vod-merged.m3u", {"filmes": vod_titles})
            return normalize()

        monkeypatch.setattr(pipeline, "normalize_playlist", with_vod)

    install({"grande": 85, "media": 15}, 3)
    assert pipeline.daily_refresh()["status"] == "published"
    install({"media": 15}, 7)
    grace = pipeline.FUNCTIONAL_GRACE_PATH
    grace.write_text('{"published": {"no-ar": 1}}', encoding="utf-8")
    monkeypatch.setattr(
        pipeline,
        "build_stats",
        lambda *_: {
            "today": pipeline.today_str(),
            "source_health": {
                "emptied_sources": [{"name": "grande", "before": 9, "after": 0}]
            },
        },
    )
    monkeypatch.setattr(
        pipeline,
        "validate_playlist",
        lambda: {"written": pipeline.FUNCTIONAL_GRACE_PATH.write_text("{}")},
    )
    held = pipeline.daily_refresh()
    assert held["status"] == "held"
    # O run retido não gasta a carência de quem segue no ar.
    assert "no-ar" in grace.read_text(encoding="utf-8")
    day = project_env["reports"] / pipeline.today_str()
    message = json.loads((day / f"held-{held['run_id']}.json").read_text())["message"]
    assert "Atenção: fontes grandes esvaziaram: grande (9 → 0 linhas)" in message

    def count(name):
        return (legacy / name).read_text(encoding="utf-8").count("#EXTINF")

    assert count("vod-merged.m3u") == 7
    assert count("functional.m3u") == 100


def test_allow_drop_publishes_the_drop(project_env, monkeypatch):
    monkeypatch.delenv("IPTV_PUBLISH_MAX_DROP_PCT", raising=False)
    _install_daily(monkeypatch, project_env, {"grande": 85, "media": 15})
    pipeline.daily_refresh()
    _install_daily(monkeypatch, project_env, {"media": 15})
    monkeypatch.setenv("IPTV_PUBLISH_ALLOW_DROP", "1")
    report = pipeline.daily_refresh()
    assert report["status"] == "published"
    assert report["publication_guard"]["reason"] == (
        "liberada_por_IPTV_PUBLISH_ALLOW_DROP"
    )
    assert _pointer_run(project_env) == report["run_id"]


def test_publish_held_refuses_unknown_or_malformed_runs(project_env, monkeypatch):
    with pytest.raises(ValueError, match="run_id inválido"):
        pipeline.publish_held("../x")
    with pytest.raises(FileNotFoundError, match="não foi segurado"):
        pipeline.publish_held("abc-123")
    stray = project_env["reports"] / "2026-12-15" / "held-abc-123.json"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text(json.dumps({"run_id": "outro"}), encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        pipeline.publish_held("abc-123")


def test_publish_held_survives_a_cutover_failure(project_env, monkeypatch):
    run_id = "held-run-1"
    held = project_env["reports"] / "2026-12-16" / f"held-{run_id}.json"
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_text(json.dumps({"run_id": run_id, "status": "held"}), encoding="utf-8")
    active = project_env["tmp"] / "catalog-active.json"
    active.write_text(json.dumps({"mode": "active"}), encoding="utf-8")
    monkeypatch.setattr(pipeline, "CATALOG_ACTIVE_POINTER", active)
    monkeypatch.setattr(
        pipeline,
        "snapshot_rollback",
        lambda run, apply: {"run_id": run, "apply": apply},
    )

    def boom(_run_id):
        raise RuntimeError("catálogo recusou")

    monkeypatch.setattr(pipeline, "catalog_cutover_advance", boom)
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_a, **_k: SimpleNamespace(returncode=1),
    )
    result = pipeline.publish_held(run_id)
    assert result["rollback"] == {"run_id": run_id, "apply": True}
    assert result["catalog_cutover"]["status"] == "failed"
    assert result["post_publish"] == "failed"


# ── CLI e orquestrador ────────────────────────────────────────────────────


def test_cli_daily_exits_3_when_held(monkeypatch, capsys):
    monkeypatch.setattr(
        iptv_ops,
        "daily_refresh",
        lambda **_kwargs: {"run_id": "r1", "status": "held"},
    )
    assert iptv_ops.main(["daily"]) == iptv_ops.PUBLICATION_HELD_EXIT == 3
    assert '"status": "held"' in capsys.readouterr().out


def test_cli_publish_held_passes_the_options(monkeypatch):
    seen: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        iptv_ops,
        "publish_held",
        lambda run_id, post_publish: (
            seen.append((run_id, post_publish)) or {"status": "released"}
        ),
    )
    assert iptv_ops.main(["publish-held", "--run-id", "r1", "--no-post-publish"]) == 0
    assert seen == [("r1", False)]


def _make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_runner_reports_a_held_publication(tmp_path: Path) -> None:
    """Exit 3 do daily vira aviso próprio, sem post_publish nem "falhou"."""
    date = datetime.now(ZoneInfo("UTC")).date().isoformat()
    run_id = "11111111-2222-3333-4444-555555555555"
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").symlink_to(sys.executable)
    report_dir = tmp_path / "data/reports" / date
    report_dir.mkdir(parents=True)
    held = {"run_id": run_id, "status": "held", "message": "Publicados: 100 → 15"}
    _make_executable(
        tmp_path / "streamworks",
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"path = {str(report_dir)!r} + '/held-' + os.environ['STREAMWORKS_RUN_ID']"
        " + '.json'\n"
        f"open(path, 'w').write(json.dumps({held!r}))\n"
        "sys.exit(3)\n",
    )
    tools = tmp_path / "tools/ci"
    tools.mkdir(parents=True)
    _make_executable(
        tools / "notify_telegram.sh", '#!/usr/bin/env bash\nprintf "%s\\n" "$*"\n'
    )
    _make_executable(
        tools / "post_publish.sh", "#!/usr/bin/env bash\necho POST_PUBLISH\n"
    )

    result = subprocess.run(
        ["bash", str(RUNNER)],
        cwd=tmp_path,
        env={
            **os.environ,
            "STREAMWORKS_ROOT": str(tmp_path),
            "STREAMWORKS_RUN_ID": run_id,
            "STREAMWORKS_PIPELINE_TZ": "UTC",
            "STREAMWORKS_PIPELINE_LOCK": str(tmp_path / "pipeline.lock"),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert "⏸️ daily: publicação segurada pela trava de queda (exit 3)" in result.stdout
    assert "Publicação segurada: queda grande do catálogo" in result.stdout
    assert "Publicados: 100 → 15" in result.stdout
    assert "Pipeline falhou" not in result.stdout
    assert "POST_PUBLISH" not in result.stdout
    log = next((tmp_path / "logs").glob("pipeline-*.log")).read_text(encoding="utf-8")
    assert "status: held" in log
    assert "POST_PUBLISH" not in log


def test_message_for_legacy_guard_without_counts():
    notice = publish_guard.message("run", {})
    assert "Publicados: ? → ?" in notice
    assert "Variantes ausentes" not in notice


def test_release_without_active_catalog_or_post_publish(project_env, monkeypatch):
    held = project_env["reports"] / "2026-12-16" / "held-run-test.json"
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_text(json.dumps({"run_id": "run-test", "status": "held"}))
    monkeypatch.setattr(
        pipeline, "CATALOG_ACTIVE_POINTER", project_env["tmp"] / "absent.json"
    )
    monkeypatch.setattr(
        pipeline,
        "snapshot_rollback",
        lambda run, apply: {"run_id": run, "apply": apply},
    )
    result = pipeline.publish_held("run-test", post_publish=False)
    assert json.loads(held.read_text())["status"] == "released"
    assert "catalog_cutover" not in result and "post_publish" not in result
