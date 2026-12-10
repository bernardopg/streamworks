"""tools/ci/post_publish.sh: derivados do snapshot em todo run publicado."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tools" / "ci" / "post_publish.sh"


def _fake_root(tmp_path: Path, *, fail: str = "") -> tuple[Path, Path]:
    """Raiz falsa: o "python" só registra os argumentos e falha no passo pedido."""
    calls = tmp_path / "calls.txt"
    python = tmp_path / "python"
    python.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$@" >> "{calls}"\n'
        f'case "$1" in *{fail or "nada-falha"}*) exit 3 ;; esac\n'
        "exit 0\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    return python, calls


def _run(tmp_path: Path, python: Path, **env: str) -> subprocess.CompletedProcess:
    log = tmp_path / "run.log"
    return subprocess.run(
        ["bash", str(SCRIPT), str(log)],
        env={
            **os.environ,
            "STREAMWORKS_ROOT": "/opt/x",
            "STREAMWORKS_PYTHON": str(python),
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_builds_country_playlist_then_index(tmp_path: Path) -> None:
    python, calls = _fake_root(tmp_path)
    result = _run(tmp_path, python)
    assert result.returncode == 0
    lines = calls.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "/opt/x/src/country_playlist.py --pais BR --refresh-reference",
        "/opt/x/src/channel_index_build.py",
    ]
    log = (tmp_path / "run.log").read_text(encoding="utf-8")
    assert "playlist do Brasil ok" in log
    assert "índice de canais ok" in log


def test_failure_is_logged_and_never_fails_the_run(tmp_path: Path) -> None:
    python, calls = _fake_root(tmp_path, fail="country_playlist")
    result = _run(tmp_path, python)
    assert result.returncode == 0
    # O índice sai mesmo com a playlist do país falhando.
    assert "channel_index_build.py" in calls.read_text(encoding="utf-8")
    log = (tmp_path / "run.log").read_text(encoding="utf-8")
    assert "playlist do Brasil falhou (rc=3)" in log


def test_skip_switch(tmp_path: Path) -> None:
    python, calls = _fake_root(tmp_path)
    result = _run(tmp_path, python, STREAMWORKS_SKIP_POST_PUBLISH="1")
    assert result.returncode == 0
    assert not calls.exists()


def test_every_run_script_calls_it_and_the_laptop_job_does_not() -> None:
    """Gatilho nenhum (timer, cron, bot) pode publicar sem montar o índice."""
    ci = REPO / "tools" / "ci"
    for name in ("run_pipeline_remote.sh", "run_full_validation_remote.sh"):
        assert "tools/ci/post_publish.sh" in (ci / name).read_text(encoding="utf-8")
    laptop = (ci / "laptop_job.sh").read_text(encoding="utf-8")
    assert "channel_index_build.py" not in laptop
    assert "country_playlist.py" not in laptop
