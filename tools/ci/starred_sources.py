"""Inventário privado de candidatas de uma lista de estrelas, sem ativação.

Requer gh autenticado em github.com. Use --slug para outra lista e --output
para um destino privado. Um erro de consulta preserva o último inventário.
Só consulta metadados de repositórios públicos e nunca executa o conteúdo.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

LISTS = """
query($cursor:String) {
 viewer { lists(first:100,after:$cursor) {
   nodes { id slug } pageInfo { hasNextPage endCursor }
 } }
}"""
ITEMS = """
query($id:ID!, $cursor:String) {
 node(id:$id) { ... on UserList { items(first:100,after:$cursor) {
   nodes { ... on Repository {
     nameWithOwner isPrivate defaultBranchRef { target { oid } }
   } }
   pageInfo { hasNextPage endCursor }
 } } }
}"""


def api(endpoint: str, **variables: str) -> dict:
    args = ["gh", "api", "--hostname", "github.com", endpoint]
    for key, value in variables.items():
        args.extend(["-f", f"{key}={value}"])
    result = subprocess.run(args, capture_output=True, check=True, timeout=60)
    response = json.loads(result.stdout)
    if response.get("errors"):
        raise ValueError("Consulta parcial")
    return response


def pages(query: str, root: str, field: str, **variables: str):
    while True:
        page = api("graphql", query=query, **variables)["data"][root][field]
        yield from page["nodes"]
        info = page["pageInfo"]
        if not info["hasNextPage"]:
            return
        cursor = info["endCursor"]
        if not cursor or cursor == variables.get("cursor"):
            raise ValueError("Cursor inválido")
        variables["cursor"] = cursor


def classify(path: str) -> str | None:
    """Indica o que inspecionar. Extensão não comprova formato nem país."""
    name = path.casefold()
    parts = Path(name).parts
    if any(
        part
        in {
            ".github",
            "node_modules",
            "test",
            "tests",
            "fixtures",
            "android",
            "src",
            "vendor",
            "dist",
            "build",
            "__tests__",
        }
        for part in parts[:-1]
    ):
        return None
    base = Path(name).name
    if base.startswith(
        (
            "readme",
            "license",
            "requirements",
            "changelog",
            "package",
            "tsconfig",
            "composer",
            "androidmanifest",
            "strings.xml",
            "colors.xml",
        )
    ):
        return None
    if name.endswith(".json") and not re.search(
        r"iptv|channel|canais|canal|playlist|lista|futebol|sport|stream|movies|filmes|vod|series|eventos|jogos",
        name,
    ):
        return None
    if name.endswith((".xml", ".xml.gz", ".xmltv", ".xmltv.gz")):
        return "epg"
    if name.endswith((".m3u", ".m3u8", ".m3u.gz", ".txt", ".json")) or (
        "." not in Path(name).name
        and re.search(r"iptv|playlist|lista|canais|filmes|vod", name)
    ):
        if re.search(r"\b(?:vod|filmes?|movies?|s[eé]ries?)\b", name.replace("_", " ")):
            return "vod"
        return "playlist"
    return None


def candidates(repo: str, sha: str) -> list[dict]:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch(
        "[0-9a-f]{40}", sha
    ):
        raise ValueError("Referência inválida")
    tree = api(f"repos/{repo}/git/trees/{sha}?recursive=1")
    if tree["truncated"]:
        raise ValueError("Árvore incompleta")
    return [
        {"path": item["path"], "sha": item["sha"], "kind": kind}
        for item in tree["tree"]
        if item["type"] == "blob"
        and item["mode"] in {"100644", "100755"}
        and item["size"] > 0
        and (kind := classify(item["path"]))
    ]


def discover(slug: str, output: Path) -> int:
    previous = json.loads(output.read_bytes()) if output.exists() else {}
    cache = (
        previous["repos"]
        if previous.get("slug") == slug and previous.get("version") == 1
        else {}
    )
    list_id = next(
        (row["id"] for row in pages(LISTS, "viewer", "lists") if row["slug"] == slug),
        None,
    )
    if not list_id:
        raise ValueError("Lista ausente")
    repos = {}
    for row in pages(ITEMS, "node", "items", id=list_id):
        if not row or row["isPrivate"] or not row["defaultBranchRef"]:
            continue
        name = row["nameWithOwner"]
        sha = row["defaultBranchRef"]["target"]["oid"]
        old = cache.get(name)
        repos[name] = (
            old
            if old and old["sha"] == sha
            else {"sha": sha, "files": candidates(name, sha)}
        )
    data = {
        "version": 1,
        "slug": slug,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "repos": repos,
    }
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as tmp:
        try:
            tmp.write(json.dumps(data, ensure_ascii=False).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, output)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return sum(len(repo["files"]) for repo in repos.values())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", default="list-iptv")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        count = discover(args.slug, args.output)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print(
            "Falha ao consultar GitHub ou salvar inventário. Confira gh auth status e o destino.",
            file=sys.stderr,
        )
        return 1
    print(f"{count} arquivos candidatos. Nenhuma fonte ativada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
