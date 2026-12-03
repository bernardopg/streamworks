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


def test_dockerignore_keeps_secrets_and_data_copies_out_of_the_image() -> None:
    """O Dockerfile faz ``COPY . /opt/streamworks``: o que o .dockerignore não
    exclui vai para a imagem. Padrões sem ``**/`` só valem na raiz do contexto,
    e assim o ``deploy/docker/.env`` com o token do Telegram entrava na imagem
    local do homelab (2026-12-03)."""
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    patterns = {
        line.strip() for line in lines if line.strip() and not line.startswith("#")
    }

    assert {"**/.env", "**/.env.*", "**/*.env", "!**/.env.example"} <= patterns
    for base in ("data", "playlists", "logs"):
        assert {base, f"{base}.*", f"{base}-*"} <= patterns
