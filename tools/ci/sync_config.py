#!/usr/bin/env python3
"""Sincroniza config entre o repo (versionado) e o dir vivo do docker.

O container só enxerga o dir vivo (bind STREAMWORKS_CONFIG_DIR); o repo é a
fonte versionada. Automações (bot /blockhosts, host-block, quarantine)
mutam o vivo, e edições curadas entram pelo repo — sem sync os dois divergem
nos dois sentidos (foi assim que 16 hosts 100% mortos ficaram só no repo e o
`goodiptv.club` auto ficou só no vivo).

Uso:
    python3 tools/ci/sync_config.py [--apply] [--pull-sources]
                                     [--repo-dir DIR] [--live-dir DIR]

Sem flags: dry-run, só relata. Com --apply: une blocked_hosts.txt nos dois
lados (união por host; em conflito vence a linha com TTL "expira", senão a do
repo). sources.txt nunca é escrito sem --pull-sources (o vivo vence: copia
vivo→repo com backup .bak, pois quarentenas/revives do bot são mais novos).
"""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent.parent
REPO_CONFIG = REPO_ROOT / "config"


def live_config_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("STREAMWORKS_CONFIG_DIR", "").strip()
    if env:
        return Path(env)
    for candidate in (
        REPO_ROOT / "deploy" / "docker" / ".env",
        Path("/opt/streamworks/.env"),
    ):
        try:
            for line in candidate.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("STREAMWORKS_CONFIG_DIR="):
                    value = line.split("=", 1)[1].strip()
                    if value:
                        return Path(value)
        except OSError:
            continue
    raise SystemExit(
        "dir vivo não encontrado: use --live-dir ou STREAMWORKS_CONFIG_DIR"
    )


def parse_blocked(path: Path) -> tuple[list[str], dict[str, str]]:
    """Retorna (linhas_cabecalho, {host: linha_completa})."""
    header: list[str] = []
    entries: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return header, entries
    seen_host = False
    for raw_line in text.splitlines():
        stripped = raw_line.split("#", 1)[0].strip().lower().strip(".")
        if not stripped:
            if not seen_host:
                header.append(raw_line)
            continue
        seen_host = True
        entries.setdefault(stripped, raw_line.rstrip())
    return header, entries


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sync_blocked(repo_path: Path, live_path: Path, apply: bool) -> dict:
    repo_header, repo_entries = parse_blocked(repo_path)
    _, live_entries = parse_blocked(live_path)
    merged: dict[str, str] = {}
    conflicts: list[str] = []
    for host, line in repo_entries.items():
        merged[host] = line
    for host, line in live_entries.items():
        if host not in merged:
            merged[host] = line
        elif merged[host] != line:
            conflicts.append(host)
            # TTL ("expira ...") é automação mais nova e reversível: vence.
            # Senão, a linha curada do repo vence.
            if "expira" in line and "expira" not in merged[host]:
                merged[host] = line
    # Ordem estável: repo primeiro (ordem original), depois só-vivo (ordem viva).
    ordered = [h for h in repo_entries if h in merged]
    ordered += [h for h in live_entries if h in merged and h not in repo_entries]
    header = repo_header or ["# Hosts bloqueados na etapa normalize."]
    body = "\n".join(header + [merged[h] for h in ordered]) + "\n"
    repo_current = repo_path.read_text(encoding="utf-8") if repo_path.exists() else ""
    live_current = live_path.read_text(encoding="utf-8") if live_path.exists() else ""
    changed = (repo_current != body) or (live_current != body)
    if apply and changed:
        atomic_write(repo_path, body)
        atomic_write(live_path, body)
    return {
        "repo_hosts": len(repo_entries),
        "live_hosts": len(live_entries),
        "merged_hosts": len(merged),
        "conflicts": conflicts,
        "changed": changed,
        "applied": bool(apply and changed),
    }


def parse_sources(path: Path) -> tuple[dict[str, str], set[str]]:
    """Retorna ({nome: linha}, {nomes_comentados})."""
    active: dict[str, str] = {}
    commented: set[str] = set()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return active, commented
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        is_comment = line.startswith("#")
        body = line[1:].strip() if is_comment else line
        if "|" not in body or body.startswith("#"):
            continue
        name = body.split("|", 1)[0].strip()
        if not name or " " in name or "://" in name:
            continue
        if is_comment:
            commented.add(name)
        else:
            active[name] = raw_line.rstrip()
    return active, commented


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--pull-sources", action="store_true")
    parser.add_argument("--repo-dir", default=str(REPO_CONFIG))
    parser.add_argument("--live-dir", default=None)
    args = parser.parse_args(argv)
    repo_dir = Path(args.repo_dir)
    live_dir = live_config_dir(args.live_dir)
    weekly, _ = parse_sources(live_dir / "sources-vod.txt")
    if weekly:
        print(f"sources-vod: vivo_ativas={len(weekly)} (configuração local)")

    print(f"repo: {repo_dir}")
    print(f"vivo: {live_dir}")
    blocked = sync_blocked(
        repo_dir / "blocked_hosts.txt", live_dir / "blocked_hosts.txt", args.apply
    )
    print(
        f"blocked_hosts: repo={blocked['repo_hosts']} vivo={blocked['live_hosts']} "
        f"unido={blocked['merged_hosts']} conflitos={len(blocked['conflicts'])} "
        f"{blocked['conflicts'] if blocked['conflicts'] else ''}"
    )
    print(
        f"  -> {'APLICADO nos dois lados' if blocked['applied'] else 'sem escrita' + (' (igual)' if not blocked['changed'] else ' (use --apply)')}"
    )

    repo_active, repo_commented = parse_sources(repo_dir / "sources.txt")
    live_active, live_commented = parse_sources(live_dir / "sources.txt")
    only_live = sorted(set(live_active) - set(repo_active) - repo_commented)
    only_repo = sorted(set(repo_active) - set(live_active) - live_commented)
    status_flips = sorted(
        (set(repo_active) & live_commented) | (set(live_active) & repo_commented)
    )
    print(f"sources: repo_ativas={len(repo_active)} vivo_ativas={len(live_active)}")
    print(f"  só no vivo ({len(only_live)}): {only_live[:10]}")
    print(f"  só no repo ({len(only_repo)}): {only_repo[:10]}")
    print(f"  status divergente ({len(status_flips)}): {status_flips[:10]}")
    if args.pull_sources:
        live_path = live_dir / "sources.txt"
        repo_path = repo_dir / "sources.txt"
        backup = repo_path.with_suffix(".txt.bak")
        shutil.copy2(repo_path, backup)
        shutil.copy2(live_path, repo_path)
        print(f"  -> vivo copiado para repo (backup em {backup})")
    elif only_live or only_repo or status_flips:
        print(
            "  -> sources só relata (vivo vence; use --pull-sources p/ trazer ao repo)"
        )

    for epg_file in ("epgs.txt", "epgs.local.txt"):
        repo_active, _ = parse_sources(repo_dir / epg_file)
        live_active, _ = parse_sources(live_dir / epg_file)
        if set(repo_active) != set(live_active):
            print(
                f"{epg_file}: DIVERGE repo={len(repo_active)} vivo={len(live_active)} "
                f"só-vivo={sorted(set(live_active) - set(repo_active))[:8]} "
                f"só-repo={sorted(set(repo_active) - set(live_active))[:8]} "
                "(EPGs são curadoria humana: sincronizar manualmente)"
            )
        else:
            print(f"{epg_file}: idêntico ({len(repo_active)} entradas)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
