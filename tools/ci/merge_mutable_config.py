#!/usr/bin/env python3
"""Concilia defaults versionados com configuração mutável do droplet.

``sources.txt`` é estado operacional porque a quarentena comenta e reativa
linhas. Uma instalação nova recebe o arquivo completo; instalações existentes
recebem somente fontes versionadas ainda ausentes, sem reativar quarentenas nem
apagar fontes operacionais. ``blocked_hosts.txt`` também recebe entradas
operacionais, mas os defaults versionados são monotônicos e podem ser mesclados
sem apagar o estado remoto.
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


def _source_identity(line: str) -> tuple[str, str, bool] | None:
    stripped = line.strip()
    commented = stripped.startswith("#")
    if commented:
        stripped = stripped[1:].strip()
    parts = stripped.split("|")
    if len(parts) < 2 or not parts[1].strip().startswith(("http://", "https://")):
        return None
    name = parts[0].strip()
    url = parts[1].strip()
    if not name or not url:
        return None
    return name, url, commented


def merge_sources(default_path: Path, live_path: Path) -> list[str]:
    """Acrescenta fontes novas e aplica políticas versionadas monotônicas.

    Nome ou URL já presentes — inclusive em linha comentada — cobrem o default.
    Assim um deploy nunca reativa uma quarentena nem duplica uma fonte que foi
    renomeada localmente. A única atualização permitida é ``fetch`` →
    ``exhaustive`` numa identidade exata e ativa: reduz custo sem reativar nem
    remover fonte, preservando notas operacionais do droplet.
    """
    if not live_path.exists():
        seed_sources(default_path, live_path)
        return []

    existing_text = live_path.read_text(encoding="utf-8")
    default_lines = default_path.read_text(encoding="utf-8").splitlines()
    exhaustive = {
        (identity[0], identity[1])
        for line in default_lines
        if (identity := _source_identity(line)) is not None
        and not identity[2]
        and len(line.split("|")) > 4
        and line.split("|")[4].strip() == "exhaustive"
    }
    live_lines = existing_text.splitlines()
    policy_updated = False
    for index, line in enumerate(live_lines):
        identity = _source_identity(line)
        if identity is None or identity[2] or identity[:2] not in exhaustive:
            continue
        parts = line.split("|")
        while len(parts) < 4:
            parts.append("")
        if len(parts) == 4:
            parts.append("exhaustive")
        elif parts[4].strip() != "exhaustive":
            parts[4] = "exhaustive"
        else:
            continue
        live_lines[index] = "|".join(parts)
        policy_updated = True
    if policy_updated:
        existing_text = "\n".join(live_lines) + (
            "\n" if existing_text.endswith("\n") else ""
        )

    identities = [
        identity
        for line in existing_text.splitlines()
        if (identity := _source_identity(line)) is not None
    ]
    covered_names = {name for name, _url, _commented in identities}
    covered_urls = {url for _name, url, _commented in identities}
    weekly = live_path.with_name("sources-vod.txt")
    if weekly.exists():
        for line in weekly.read_text(encoding="utf-8").splitlines():
            if identity := _source_identity(line):
                covered_urls.add(identity[1])
    additions: list[tuple[str, str]] = []
    for line in default_lines:
        identity = _source_identity(line)
        if identity is None:
            continue
        name, url, commented = identity
        if commented or name in covered_names or url in covered_urls:
            continue
        covered_names.add(name)
        covered_urls.add(url)
        additions.append((name, line.rstrip()))
    if not additions:
        if policy_updated:
            _atomic_write(live_path, existing_text)
        return []

    content = existing_text.rstrip("\n")
    if content:
        content += "\n\n"
    content += "# Fontes versionadas adicionadas pelo deploy.\n"
    content += "\n".join(line for _name, line in additions) + "\n"
    _atomic_write(live_path, content)
    return [name for name, _line in additions]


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
    live_sources = config_dir / "sources.txt"
    sources_seeded = seed_sources(sources_default, live_sources)
    return {
        "sources_seeded": sources_seeded,
        "sources_added": []
        if sources_seeded
        else merge_sources(sources_default, live_sources),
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
