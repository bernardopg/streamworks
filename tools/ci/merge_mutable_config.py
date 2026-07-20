#!/usr/bin/env python3
"""Concilia defaults versionados com configuração mutável do droplet.

``sources.txt`` é estado operacional porque a quarentena comenta e reativa
linhas: o default do repositório só é usado para criar uma instalação ainda
sem arquivo. ``blocked_hosts.txt`` também recebe entradas operacionais, mas os
defaults versionados são monotônicos e podem ser mesclados sem apagar o estado
remoto.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as fh:
        temp = Path(fh.name)
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        temp.chmod(previous_mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _blocked_host(line: str) -> str:
    return line.split("#", 1)[0].strip().lower().strip(".")


def seed_sources(default_path: Path, live_path: Path) -> bool:
    """Cria ``sources.txt`` apenas quando ainda não existe no destino."""
    if live_path.exists():
        return False
    _atomic_write(live_path, default_path.read_text(encoding="utf-8"))
    return True


def merge_blocked_hosts(default_path: Path, live_path: Path) -> list[str]:
    """Acrescenta defaults ainda não cobertos, preservando o arquivo remoto."""
    default_lines = default_path.read_text(encoding="utf-8").splitlines()
    if not live_path.exists():
        _atomic_write(live_path, "\n".join(default_lines) + "\n")
        return [host for line in default_lines if (host := _blocked_host(line))]

    existing_text = live_path.read_text(encoding="utf-8")
    covered = {
        host for line in existing_text.splitlines() if (host := _blocked_host(line))
    }
    additions: list[tuple[str, str]] = []
    for line in default_lines:
        host = _blocked_host(line)
        if not host or any(
            host == item or host.endswith(f".{item}") for item in covered
        ):
            continue
        covered.add(host)
        additions.append((host, line.rstrip()))
    if not additions:
        return []

    content = existing_text.rstrip("\n")
    if content:
        content += "\n\n"
    content += "# Defaults versionados adicionados pelo deploy.\n"
    content += "\n".join(line for _host, line in additions) + "\n"
    _atomic_write(live_path, content)
    return [host for host, _line in additions]


def reconcile(
    config_dir: Path, sources_default: Path, blocked_default: Path
) -> dict[str, object]:
    return {
        "sources_seeded": seed_sources(sources_default, config_dir / "sources.txt"),
        "blocked_hosts_added": merge_blocked_hosts(
            blocked_default, config_dir / "blocked_hosts.txt"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config-dir", type=Path, required=True)
    parser.add_argument("--sources-default", type=Path, required=True)
    parser.add_argument("--blocked-default", type=Path, required=True)
    parser.add_argument("--cleanup-defaults", action="store_true")
    args = parser.parse_args()
    try:
        result = reconcile(args.config_dir, args.sources_default, args.blocked_default)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    finally:
        if args.cleanup_defaults:
            args.sources_default.unlink(missing_ok=True)
            args.blocked_default.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
