"""Gera ou confere o catálogo linear estático a partir de um índice fechado."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sqlite3
import sys
import tempfile
import zlib
from collections import Counter
from contextlib import closing
from itertools import groupby
from pathlib import Path
from typing import Any

import channel_index

CONTRACT = "streamworks_catalog_v3"
BUCKETS = 16


def _bucket(key: str) -> int:
    return hashlib.sha256(key.encode()).digest()[0] % BUCKETS


def _encode(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _part(
    out: Path, bucket: int, cards: list[dict[str, Any]], verify: bool
) -> dict[str, Any]:
    raw = _encode({"bucket": bucket, "cards": cards})
    digest = hashlib.sha256(raw).hexdigest()
    path = out / f"{digest}.json.gz"
    if verify or path.exists():
        # Nunca reparar no lugar um objeto que algum cliente já pode ter em cache.
        with gzip.open(path, "rb") as stream:
            if stream.read(len(raw) + 1) != raw:
                raise ValueError("parte v3 divergente")
    else:
        _atomic(path, gzip.compress(raw, compresslevel=6, mtime=0))
    return {"bucket": bucket, "sha256": digest, "bytes": len(raw), "cards": len(cards)}


def _strings(raw: str) -> list[str]:
    values = json.loads(raw)
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError("lista de textos inválida")
    return values


_VARIANT_TEXT = (
    "id",
    "title",
    "url",
    "source",
    "logo",
    "tvg_id",
    "label",
    "country",
    "quality",
    "format",
    "health",
    "reason",
)


def _card(row: sqlite3.Row, country: str) -> dict[str, Any] | None:
    if (
        not all(isinstance(row[k], str) for k in ("key", "name", "brand", "logo"))
        or not row["key"]
        or row["genre"] not in channel_index.GENRE_LABELS
        or row["adult"] not in (0, 1)
    ):
        raise ValueError("card inválido")
    variants = json.loads(row["variants"])
    if not isinstance(variants, list) or not variants:
        raise ValueError("card sem variantes")
    for v in variants:
        if (
            not isinstance(v, dict)
            or not all(isinstance(v[k], str) for k in _VARIANT_TEXT)
            or not isinstance(v["headers"], dict)
            or not all(isinstance(value, str) for value in v["headers"].values())
            or v["health"] not in channel_index.HEALTH_RANK
            or type(v.get("copies", 1)) is not int
            or not v["url"]
            or not v["id"]
        ):
            raise ValueError("variante inválida")
    if country:
        # Mesmo recorte do v2, mas antes de qualquer limite de variantes.
        local = [v for v in variants if v["country"] == country]
        if not local:
            return None
        variants = local + [v for v in variants if not v["country"]]
    return {
        "key": row["key"],
        "name": row["name"],
        "brand": row["brand"],
        "genre": row["genre"],
        "adult": bool(row["adult"]),
        "sports": _strings(row["sports"]),
        "logo": row["logo"],
        "logo_candidates": _strings(row["logo_candidates"]),
        "variants": variants,
    }


def _tabs(counts: Counter[str]) -> list[dict[str, Any]]:
    return [
        {"slug": "destaque", "title": "Em Destaque", "count": 24},
        *(
            {"slug": slug, "title": title, "count": counts[slug]}
            for slug, title in channel_index.GENRES
            if counts[slug]
        ),
        {"slug": "todos", "title": "Todos os Canais", "count": counts.total()},
    ]


class EmptyCatalog(ValueError):
    """Um recorte recente pode desaparecer entre dois runs."""


def build(
    index: Path, output: Path, *, country: str = "", verify: bool = False
) -> dict[str, Any]:
    """Um diretório por escopo. Verificação compara tudo com o índice, sem gravar."""
    country = country.upper()
    if country and not re.fullmatch("[A-Z]{2}", country):
        raise ValueError("país inválido")
    parts = []
    counts: Counter[str] = Counter()
    with closing(
        sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("BEGIN")
        meta = dict(db.execute("SELECT key,value FROM meta"))
        if meta.get("schema") != str(channel_index.SCHEMA_VERSION) or not meta.get(
            "run_id"
        ):
            raise ValueError("esquema ou run inválido")
        db.create_function("bucket", 1, _bucket, deterministic=True)
        db.row_factory = sqlite3.Row
        # Ordenar apenas as chaves evita materializar todos os JSONs no sort.
        keys = db.execute("SELECT bucket(key),key FROM cards ORDER BY 1,2")
        for number, group in groupby(keys, lambda item: item[0]):
            cards = []
            for _, key in group:
                row = db.execute("SELECT * FROM cards WHERE key=?", (key,)).fetchone()
                card = _card(row, country)
                if card is None:
                    continue
                cards.append(card)
                if not card["adult"] and any(
                    v["health"] in channel_index.WORKING for v in card["variants"]
                ):
                    counts[card["genre"]] += 1
            if cards:
                parts.append(_part(output, number, cards, verify))
    if not parts:
        raise EmptyCatalog("índice vazio ou país indisponível")
    manifest = {
        "contract": CONTRACT,
        "run_id": meta["run_id"],
        "country": country,
        "tabs": _tabs(counts),
        "working": sorted(channel_index.WORKING),
        "health": dict(channel_index.HEALTH),
        "qualities": list(channel_index.QUALITY_ORDER),
        "parts": parts,
    }
    path = output / "manifest.json"
    data = _encode(manifest)
    if verify:
        if path.read_bytes() != data:
            raise ValueError("manifesto v3 divergente")
    elif not path.exists() or path.read_bytes() != data:
        _atomic(path, data)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=Path("data/channel_index.db"))
    parser.add_argument("--output", type=Path, help="diretório exclusivo do escopo")
    parser.add_argument("--country", default="")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument(
        "--warm-state", type=Path, help="estado recente do v2 mais o global"
    )
    parser.add_argument("--reuse", type=Path, help="catálogo do snapshot anterior")
    args = parser.parse_args(argv)
    if args.warm_state and args.country:
        parser.error("--warm-state não aceita --country")
    output = args.output or args.index.parent / "catalog-v3"
    if args.country and not args.output:
        output = output / args.country.upper()
    try:
        countries = [args.country]
        if args.warm_state:
            # Só a publicação consulta a demanda. O gerador avulso continua leve.
            from control_room_server import _read_v2_state

            countries.extend(_read_v2_state(args.warm_state)[1])
        for code in countries:
            target = output / code if args.warm_state else output
            try:
                doc = build(args.index, target, country=code, verify=args.verify)
            except EmptyCatalog:
                if args.warm_state and code:
                    continue
                raise
            reused = 0
            if args.reuse and not args.verify:
                for item in doc["parts"]:
                    path = target / (item["sha256"] + ".json.gz")
                    previous = args.reuse / code / path.name
                    link = path.with_suffix(".link")
                    try:
                        if previous.read_bytes() == path.read_bytes():
                            link.hardlink_to(previous)
                            link.replace(path)
                            reused += path.stat().st_size
                    except OSError:
                        # Sem o anterior ou em volumes distintos, basta a cópia nova.
                        continue
                    finally:
                        link.unlink(missing_ok=True)
            print(
                f"Catálogo v3 {code or 'global'}: {len(doc['parts'])} partes, {reused} B reutilizados"
            )
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        TypeError,
        KeyError,
        EOFError,
        zlib.error,
    ):
        print(
            "Índice ou catálogo v3 ausente, inválido ou inacessível.", file=sys.stderr
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
