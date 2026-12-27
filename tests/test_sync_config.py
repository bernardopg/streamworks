"""Contratos do sync_config repo<->vivo (dry-run seguro por padrão)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "sync_config",
    Path(__file__).resolve().parent.parent / "tools" / "ci" / "sync_config.py",
)
assert SPEC is not None and SPEC.loader is not None
sync_config = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync_config)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_blocked_union_adds_live_only_host(tmp_path) -> None:
    repo = tmp_path / "repo"
    live = tmp_path / "live"
    _write(repo / "blocked_hosts.txt", "# cab\ndead-a.test # 10 streams\n")
    _write(
        live / "blocked_hosts.txt",
        "# cab\ndead-a.test # 10 streams\ndead-b.test # auto: 5 streams\n",
    )
    assert (
        sync_config.main(["--apply", "--repo-dir", str(repo), "--live-dir", str(live)])
        == 0
    )
    assert "dead-b.test" in (repo / "blocked_hosts.txt").read_text(encoding="utf-8")
    assert "dead-b.test" in (live / "blocked_hosts.txt").read_text(encoding="utf-8")


def test_blocked_conflict_ttl_wins_and_dry_run_writes_nothing(tmp_path) -> None:
    repo = tmp_path / "repo"
    live = tmp_path / "live"
    _write(repo / "blocked_hosts.txt", "dead.test # curadoria\n")
    _write(
        live / "blocked_hosts.txt",
        "dead.test # auto: colapso (2026-09-01 expira 2026-09-19)\n",
    )
    assert sync_config.main(["--repo-dir", str(repo), "--live-dir", str(live)]) == 0
    assert "expira" not in (repo / "blocked_hosts.txt").read_text(encoding="utf-8")
    assert (
        sync_config.main(["--apply", "--repo-dir", str(repo), "--live-dir", str(live)])
        == 0
    )
    assert "expira" in (repo / "blocked_hosts.txt").read_text(encoding="utf-8")


def test_sources_never_written_without_pull(tmp_path) -> None:
    repo = tmp_path / "repo"
    live = tmp_path / "live"
    _write(repo / "sources.txt", "a|https://a.test/x.m3u|g|\n")
    _write(live / "sources.txt", "# a|https://a.test/x.m3u|g|\n")
    assert (
        sync_config.main(["--apply", "--repo-dir", str(repo), "--live-dir", str(live)])
        == 0
    )
    assert (repo / "sources.txt").read_text(encoding="utf-8").startswith("a|")


def test_weekly_is_local(tmp_path, capsys):
    repo = tmp_path / "repo"
    live = tmp_path / "live"
    _write(live / "sources-vod.txt", "Cinema|https://example.test/list\n")
    repo.mkdir()
    assert sync_config.main(["--repo-dir", str(repo), "--live-dir", str(live)]) == 0
    output = capsys.readouterr().out
    assert "sources-vod: vivo_ativas=1" in output and "example.test" not in output
    assert not (repo / "sources-vod.txt").exists()
