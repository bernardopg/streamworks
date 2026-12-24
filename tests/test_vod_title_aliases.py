"""Dicionário revisado de correspondências VOD -> TMDB (``vod_title_aliases``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import vod_title_aliases
from iptv_vod_metadata import match_key, meta_key


def _write(path: Path, movie: dict[str, object]) -> Path:
    path.write_text(json.dumps({"movie": movie, "series": {}}), encoding="utf-8")
    return path


def test_registry_keys_are_the_ones_the_cache_uses() -> None:
    """Chave fora do formato de ``match_key`` nunca seria consultada."""
    registry = vod_title_aliases.registry()

    assert {kind for kind, _ in registry} == set(vod_title_aliases.KINDS)
    for _, stored in registry:
        key, _, year = stored.partition("|")
        title = f"{key} ({year})" if year else key
        assert meta_key(*match_key(title)) == stored
    assert vod_title_aliases.registry() is registry


def test_load_reads_the_work_of_each_key(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "aliases.json",
        {"obra|2001": {"tmdb_id": 7, "title": "A, Obra", "year": 2001}},
    )

    assert vod_title_aliases.load(path) == {
        ("movie", "obra|2001"): vod_title_aliases.Alias(7, "A, Obra", 2001)
    }


@pytest.mark.parametrize(
    "entry",
    [
        {"tmdb_id": 0, "title": "Obra", "year": None},
        {"tmdb_id": "7", "title": "Obra", "year": None},
        {"tmdb_id": 7, "title": "", "year": None},
    ],
)
def test_load_refuses_a_broken_entry(tmp_path: Path, entry: dict[str, object]) -> None:
    path = _write(tmp_path / "aliases.json", {"obra": entry})

    with pytest.raises(ValueError, match="correspondência inválida: movie 'obra'"):
        vod_title_aliases.load(path)
