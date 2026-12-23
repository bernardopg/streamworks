"""Confere a migração declarada no linear contra o snapshot VOD já no destino.

Execute com a lista linear anterior à migração e o banco indicado pelo ponteiro
VOD publicado. A prova é de identidade, não de reprodução. Não ativa flags,
não altera o banco e nunca publica a lista candidata.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from iptv_pipeline import parse_extinf

KINDS = {
    **dict.fromkeys("film films filme filmes movie movies vod".split(), "movie"),
    **dict.fromkeys(
        "episode episodes serie series série séries tvshow tvshows".split(), "episode"
    ),
    **dict.fromkeys(
        "program programs programa programas recording recordings catchup replay".split(),
        "recording",
    ),
}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def clean(title: str) -> str:
    return " ".join(title.split()).casefold()


def candidates(path: Path) -> dict[str, tuple[str, str, str]]:
    selected = {}
    seen: set[str] = set()
    duplicates: set[str] = set()
    pending = None
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            line = line.strip()
            if line.startswith("#EXTINF:"):
                if pending is not None:
                    raise ValueError
                tags = re.findall(
                    r'\s(tvg-type|tvg-country|tvg-name|media-type|vod-type|type)="',
                    line,
                )
                if len(tags) != len(set(tags)):
                    raise ValueError
                pending = parse_extinf(line)
            elif line and not line.startswith("#"):
                if pending is None:
                    raise ValueError
                attrs, title = pending
                pending = None
                if line in seen:
                    duplicates.add(line)
                seen.add(line)
                kind = KINDS.get(clean(attrs.get("tvg-type", "")))
                if not kind:
                    continue
                parsed = urlsplit(line)
                if (
                    parsed.scheme not in ("https", "http")
                    or not parsed.hostname
                    or "|" in line
                ):
                    raise ValueError
                other = [
                    clean(attrs[k])
                    for k in (
                        "type",
                        "media-type",
                        "iptv-vod-kind",
                        "vod-type",
                        "content-type",
                    )
                    if attrs.get(k)
                ]
                if any(KINDS.get(tag, tag) != kind for tag in other) or (
                    kind == "movie"
                    and clean(attrs.get("group-title", "")) in {"series", "séries"}
                ):
                    kind = "conflict"
                if attrs.get("tvg-name") and clean(attrs["tvg-name"]) != clean(
                    title.split(" • ", 1)[0]
                ):
                    kind = "conflict"
                selected[line] = (
                    kind,
                    clean(attrs.get("tvg-name") or title),
                    attrs.get("tvg-country", "").strip().upper(),
                )
    if pending is not None or duplicates.intersection(selected):
        raise ValueError
    return selected


def audit(playlist: Path, destination: Path, run_id: str) -> dict:
    selected = candidates(playlist)
    results = {}
    with closing(
        sqlite3.connect(destination.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if not run_id.strip() or db.execute(
            "SELECT value FROM metadata WHERE key='run_id'"
        ).fetchall() != [(run_id,)]:
            raise ValueError
        for url, (kind, title, country) in selected.items():
            rows = db.execute(
                "SELECT kind,title,country FROM items WHERE url COLLATE BINARY = ?",
                (url,),
            ).fetchmany(2)
            if not rows:
                status = "missing"
            elif (
                kind == "conflict"
                or not title
                or not re.fullmatch("[A-Z]{2}", country)
                or country in {"XX", "ZZ"}
            ):
                status = "ambiguous"
            elif len(rows) != 1:
                status = "duplicate"
            else:
                typ, name, cc = rows[0]
                status = (
                    "confirmed"
                    if (typ, clean(name or ""), (cc or "").strip().upper())
                    == (kind, title, country)
                    else "conflict"
                )
            results[digest(url)] = status
    return {
        "approved": bool(results) and all(x == "confirmed" for x in results.values()),
        "destination_run_sha256": digest(run_id),
        "counts": dict(Counter(results.values())),
        "variants": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("playlist", "destination", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    try:
        report = audit(args.playlist, args.destination, args.run_id)
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump(report, out, sort_keys=True)
        print(json.dumps(report["counts"]))
        return 0 if report["approved"] else 3
    except (OSError, ValueError, sqlite3.Error):
        print(
            "Auditoria inconclusiva. Confira entradas, destino e saída inédita.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
