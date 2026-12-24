"""O filme que passou ao VOD só deixa de contar como perda com prova individual."""

import hashlib
import json
from pathlib import Path

import iptv_pipeline as pipeline
import publish_guard as guard
import pytest
from iptv_vod import build_vod_database

MOVIE = "https://test.invalid/filme"
CUT = "https://test.invalid/cortado"
LIVE = "https://test.invalid/canal"
NAMES = {MOVIE: "Filme Sintético (2020)", CUT: "Bio-Teste", LIVE: "Canal"}


def write(path: Path, urls) -> None:
    lines = ["#EXTM3U"]
    for url in urls:
        name = NAMES[url]
        kind = "live" if url.startswith(LIVE) else "movie"
        lines += [
            f'#EXTINF:-1 tvg-name="{name}" tvg-type="{kind}" group-title="G",'
            f"{name} • G",
            url,
        ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def publish_vod(root: Path, titles) -> Path:
    database = root / "vod-snapshots" / "vod-run" / "vod.db"
    build_vod_database(
        [
            pipeline.Entry("s", "", "", "", url, title, attrs={"tvg-type": "movie"})
            for url, title in titles.items()
        ],
        database,
        run_id="vod-run",
    )
    pointer = root / "vod-current.json"
    digest = hashlib.sha256(database.read_bytes()).hexdigest()
    pointer.write_text(json.dumps({"run_id": "vod-run", "sha256": {"vod.db": digest}}))
    return pointer


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    monkeypatch.setenv("IPTV_PROTECT_SNAPSHOT", "previous")
    old, new = tmp_path / "old", tmp_path / "new"
    write(old / guard.PUBLISHED_FILE, [MOVIE, CUT, LIVE])
    write(new / guard.PUBLISHED_FILE, [LIVE])
    write(new / guard.POOL_FILE, [LIVE])
    # O catálogo refaz o título que a fonte cortou.
    pointer = publish_vod(
        tmp_path, {MOVIE: NAMES[MOVIE], CUT: "Saga: O Combate, Bio-Teste"}
    )
    return old, new, pointer


def check(catalog, *, pointer=True):
    old, new, vod = catalog
    return guard.evaluate(
        old,
        new,
        previous_run_id="previous",
        limit_pct=1,
        vod_pointer=vod if pointer else None,
    )


def test_movies_served_by_the_published_vod_are_not_a_loss(catalog):
    result = check(catalog)
    assert result["held"] is False
    assert result["published"] == {"before": 3, "after": 1, "drop_pct": 66.7}
    assert result["migration"] == {
        "moved": 2,
        "eligible": 1,
        "missing": 0,
        "drop_pct": 0.0,
    }
    assert "Passaram ao VOD publicado: 2 • perdas elegíveis: 0 de 1" in guard.message(
        "daily", result
    )


@pytest.mark.parametrize(
    "case",
    [
        "flag-off",
        "missing-pointer",
        "bad-pointer",
        "bad-hash",
        "bad-database",
        "other-title",
        "other-url",
        "still-in-pool",
        "undeclared",
        "live-lost",
    ],
)
def test_without_individual_proof_the_run_is_held(catalog, tmp_path, monkeypatch, case):
    old, new, pointer = catalog
    if case == "flag-off":
        monkeypatch.delenv("IPTV_TVG_TYPE_VOD")
    elif case == "missing-pointer":
        pointer.unlink()
    elif case == "bad-pointer":
        pointer.write_text("{}")
    elif case == "bad-hash":
        pointer.write_text(
            json.dumps({"run_id": "vod-run", "sha256": {"vod.db": "0" * 64}})
        )
    elif case == "bad-database":
        database = tmp_path / "vod-snapshots" / "vod-run" / "vod.db"
        database.write_bytes(b"nada")
        digest = hashlib.sha256(b"nada").hexdigest()
        pointer.write_text(
            json.dumps({"run_id": "vod-run", "sha256": {"vod.db": digest}})
        )
    elif case == "other-title":
        publish_vod(tmp_path, {MOVIE: "Outra Obra", CUT: NAMES[CUT]})
    elif case == "other-url":
        publish_vod(tmp_path, {MOVIE + "-2": NAMES[MOVIE], CUT: NAMES[CUT]})
    elif case == "still-in-pool":
        write(new / guard.POOL_FILE, [LIVE, MOVIE])
    elif case == "undeclared":
        path = old / guard.PUBLISHED_FILE
        path.write_text(path.read_text().replace('tvg-type="movie" ', ""))
    else:
        NAMES[LIVE + "-2"] = "Canal 2"
        write(old / guard.PUBLISHED_FILE, [MOVIE, CUT, LIVE, LIVE + "-2"])
        del NAMES[LIVE + "-2"]
    assert check(catalog)["held"] is True


def test_the_pipeline_only_reads_the_vod_with_the_migration_on(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(pipeline, "CURRENT_SNAPSHOT_POINTER", tmp_path / "current.json")
    monkeypatch.setattr(
        pipeline.publish_guard,
        "evaluate",
        lambda *_args, **options: (
            seen.append(options["vod_pointer"]) or {"held": False}
        ),
    )
    run = pipeline.PipelineRun.create(())
    monkeypatch.delenv("IPTV_TVG_TYPE_VOD", raising=False)
    pipeline._publication_guard(run)
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    pipeline._publication_guard(run)
    assert seen == [None, tmp_path / "vod-current.json"]
