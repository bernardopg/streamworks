"""Regressões para evitar versionamento de artefatos gerados."""

from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_generated_artifacts_are_not_tracked() -> None:
    proc = subprocess.run(
        ["git", "ls-files"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    tracked = proc.stdout.splitlines()

    offenders = [
        path
        for path in tracked
        if path.startswith("apps/hub/out/")
        or path.startswith("graphify-out/")
        or path.startswith("apps/hub/graphify-out/")
        or path.endswith(".tsbuildinfo")
        or path == "ruvector.db"
        or path in {"COMMIT_NOTES.md", "DONE.md", "PLAN.md", "TODO.md"}
    ]

    assert offenders == []
