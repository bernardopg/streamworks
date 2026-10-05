#!/usr/bin/env python3
"""Mantém só as N releases mais novas de um projeto GitLab e seus pacotes.

Cada release publica ~1 GB no Package Registry genérico, que não tem política
de retenção por versão. Sem poda, o namespace gratuito passou de 55 GB em
2026-10-05. Roda no fim de todo pipeline de tag (job ``prune-releases``) e
também à mão para a limpeza pontual:

    GITLAB_TOKEN=... tools/ci/prune_releases.py bernardopg/streamworks --keep 1

Autentica com ``GITLAB_TOKEN`` (PRIVATE-TOKEN) ou, na falta dele, com
``CI_JOB_TOKEN``. Releases são ordenadas por ``released_at``; um pacote é
removido quando sua versão não pertence às releases mantidas.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

API = os.environ.get("CI_API_V4_URL", "https://gitlab.com/api/v4")

Request = Callable[[str, str], Any]


def http(method: str, path: str) -> Any:
    token = os.environ.get("GITLAB_TOKEN")
    header = (
        ("PRIVATE-TOKEN", token) if token else ("JOB-TOKEN", os.environ["CI_JOB_TOKEN"])
    )
    request = urllib.request.Request(f"{API}{path}", method=method)
    request.add_header(*header)
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
    return json.loads(body) if body else None


def plan(releases: list[dict[str, Any]], packages: list[dict[str, Any]], keep: int):
    ordered = sorted(releases, key=lambda r: r.get("released_at") or "", reverse=True)
    kept = {r["tag_name"] for r in ordered[:keep]}
    old_releases = [r["tag_name"] for r in ordered[keep:]]
    old_packages = [p for p in packages if p["version"] not in kept]
    return kept, old_releases, old_packages


def prune(
    project: str, keep: int, package: str, dry_run: bool, call: Request = http
) -> int:
    pid = urllib.parse.quote(project, safe="")
    releases = call("GET", f"/projects/{pid}/releases?per_page=100")
    packages = call(
        "GET",
        f"/projects/{pid}/packages?per_page=100&package_name={package}"
        "&package_type=generic",
    )
    kept, old_releases, old_packages = plan(releases, packages, keep)
    print(f"{project}: mantém {sorted(kept)}")
    failures = 0
    actions = [
        (f"pacote {p['version']}", f"/projects/{pid}/packages/{p['id']}")
        for p in old_packages
    ] + [
        (
            f"release {tag}",
            f"/projects/{pid}/releases/{urllib.parse.quote(tag, safe='')}",
        )
        for tag in old_releases
    ]
    for label, path in actions:
        if dry_run:
            print(f"  dry-run: remove {label}")
            continue
        try:
            call("DELETE", path)
            print(f"  removido {label}")
        except OSError as exc:  # HTTPError/URLError herdam de OSError
            failures += 1
            print(f"  falhou {label}: {exc}", file=sys.stderr)
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", help="caminho do projeto, ex. grupo/projeto")
    parser.add_argument("--keep", type=int, default=1)
    parser.add_argument("--package", default="streamworks")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.keep < 1:
        parser.error("--keep precisa ser >= 1")
    return prune(args.project, args.keep, args.package, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
