"""Contrato compartilhado do catálogo linear, sem fontes reais."""

import gzip
import hashlib
import json
from pathlib import Path

import pytest

import catalog_v3 as v3
import channel_index
import control_room_server as server

VECTORS = Path(__file__).parent / "fixtures/catalog_v3"


def variant(code, health="ok"):
    return dict(
        id=f"v-{code}",
        title="Edição",
        url=f"https://stream.invalid/{code}",
        headers={"Referer": "https://player.invalid/", "User-Agent": "Exemplo"},
        source="teste",
        logo="",
        tvg_id="",
        label="HD",
        country=code,
        quality="HD",
        format="HLS",
        health=health,
        reason="",
    )


def card(key):
    return dict(
        key=key,
        name="Ação 日本",
        brand="TV",
        genre="noticias",
        sports=[],
        adult=False,
        logo="https://logo.invalid/a",
        logo_candidates=["https://logo.invalid/b"],
        variants=[variant("US"), variant(""), variant("BR", "instavel")],
    )


def write(index, cards, run="run-1"):
    channel_index.write(index, cards, {"run_id": run, "cards": str(len(cards))})


def part(out, descriptor):
    return out / (descriptor["sha256"] + ".json.gz")


def test_vectors(tmp_path):
    index = tmp_path / "input.db"
    write(index, [card("ação@BR"), card("tv")])
    out = tmp_path / "catalog-v3"
    assert v3.main(["--index", str(index)]) == 0
    manifest = (out / "manifest.json").read_bytes()
    assert manifest == (VECTORS / "manifest.json").read_bytes()
    doc = json.loads(manifest)
    assert doc["contract"] == "streamworks_catalog_v3"
    assert doc["tabs"] == server._index_categories(channel_index.load(index))
    assert doc["tabs"][1] == dict(slug="noticias", title="Notícias", count=2)
    assert len(doc["parts"]) == 2
    for d in doc["parts"]:
        packed = part(out, d).read_bytes()
        assert packed[4:8] == bytes(4)
        raw = gzip.decompress(packed)
        assert raw == (VECTORS / f"bucket-{d['bucket']}.json").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == d["sha256"]
        assert len(raw) == d["bytes"]
        row = json.loads(raw)["cards"][0]
        assert row["name"] == "Ação 日本"
        assert row["variants"] == card("tv")["variants"]
        assert hashlib.sha256(row["key"].encode()).digest()[0] % 16 == d["bucket"]
    other = tmp_path / "other"
    write(index, [card("tv"), card("ação@BR")])
    v3.build(index, other)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == {
        p.name: p.read_bytes() for p in other.iterdir()
    }


def test_delta_and_atomicity(tmp_path, monkeypatch):
    index, out = tmp_path / "db", tmp_path / "out"
    cards = [card("tv"), card("ação@BR")]
    write(index, cards)
    before = v3.build(index, out)
    old = (out / "manifest.json").read_bytes()
    for d in before["parts"]:
        part(out, d).touch()
    stats = {p: p.stat().st_mtime_ns for p in out.iterdir()}
    write(index, cards, "run-2")
    assert v3.build(index, out)["parts"] == before["parts"]
    cards.insert(0, card("000"))
    write(index, cards, "run-3")
    previous = (out / "manifest.json").read_bytes()
    assert previous != old
    replace = Path.replace

    def interrupt(path, target):
        if target.name == "manifest.json":
            raise OSError("interrupção")
        return replace(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        with pytest.raises(OSError, match="interrupção"):
            v3.build(index, out)
    assert (out / "manifest.json").read_bytes() == previous
    after = v3.build(index, out)

    def changed(a, b):
        return {d["sha256"] for d in a["parts"]} - {d["sha256"] for d in b["parts"]}

    assert len(changed(after, before)) == 1
    cards[0]["variants"][0]["headers"]["User-Agent"] = "Novo"
    write(index, cards)
    assert len(changed(v3.build(index, out), after)) == 1
    for d in before["parts"]:
        path = part(out, d)
        assert path.stat().st_mtime_ns == stats[path]


def test_country(tmp_path):
    index, out = tmp_path / "db", tmp_path / "out"
    write(
        index,
        [
            card("tv"),
            dict(card("x"), variants=[variant("US"), variant("")]),
            dict(card("y"), adult=True),
            dict(card("z"), variants=[variant("BR", "falhou")]),
        ],
    )
    doc = v3.build(index, out, country="br")
    assert doc["country"] == "BR" and doc["tabs"][-1]["count"] == 1
    rows = {
        r["key"]: r
        for d in doc["parts"]
        for r in json.loads(gzip.decompress(part(out, d).read_bytes()))["cards"]
    }
    assert set(rows) == {"tv", "y", "z"}
    assert rows["tv"]["variants"] == [variant("BR", "instavel"), variant("")]
    for code in ("XX", "../"):
        with pytest.raises(ValueError):
            v3.build(index, out, country=code)


def test_verify(tmp_path):
    index, out = tmp_path / "db", tmp_path / "out"
    write(index, [card("tv")])
    args = ["--index", str(index), "--output", str(out), "--country", "BR"]
    assert v3.main(args) == 0
    assert v3.main(args + ["--verify"]) == 0
    manifest = out / "manifest.json"
    manifest.write_text("{}")
    assert v3.main(args + ["--verify"]) == 2
    assert manifest.read_text() == "{}"
    assert v3.main(args) == 0
    path = next(out.glob("*.gz"))
    path.write_bytes(gzip.compress(b"{}"))
    assert v3.main(args + ["--verify"]) == 2
    assert v3.main(args) == 2
    path.unlink()
    assert v3.main(args + ["--verify"]) == 2
    assert not path.exists()


def test_invalid(tmp_path):
    index = tmp_path / "db"
    args = ["--index", str(index)]
    assert v3.main(args) == 2
    assert not index.exists()
    index.write_bytes(b"ruim")
    assert v3.main(args) == 2
    channel_index.write(index, [], {})
    assert v3.main(args) == 2
    write(index, [dict(card("x"), variants=[])])
    assert v3.main(args) == 2
    assert not (tmp_path / "catalog-v3/manifest.json").exists()


@pytest.mark.parametrize(
    "bad",
    [
        dict(genre="inexistente"),
        dict(logo_candidates=[None]),
        dict(variants=[dict(variant("BR"), headers={"Referer": 123})]),
        dict(variants=[dict(variant("BR"), health="incerta")]),
    ],
)
def test_reject_malformed_card(tmp_path, bad):
    index = tmp_path / "db"
    write(index, [dict(card("tv"), **bad)])
    assert v3.main(["--index", str(index)]) == 2
    assert not (tmp_path / "catalog-v3/manifest.json").exists()


def test_default_scope_dir(tmp_path):
    index = tmp_path / "db"
    write(index, [card("tv")])
    args = ["--index", str(index), "--country", "br"]
    assert v3.main(args) == 0
    manifest = tmp_path / "catalog-v3/BR/manifest.json"
    stamp = manifest.stat().st_mtime_ns
    assert v3.main(args) == 0
    assert manifest.stat().st_mtime_ns == stamp
    assert not (tmp_path / "catalog-v3/manifest.json").exists()


def test_interrupted_second_part(tmp_path, monkeypatch):
    index, out = tmp_path / "db", tmp_path / "out"
    cards = [card("tv"), card("ação@BR")]
    write(index, cards)
    doc = v3.build(index, out)
    old = (out / "manifest.json").read_bytes()
    for row in cards:
        row["name"] = "Mudou"
    write(index, cards, "run-2")
    replace = Path.replace
    calls = 0

    def stop(path, target):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("sem espaço")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", stop)
    with pytest.raises(OSError, match="sem espaço"):
        v3.build(index, out)
    assert (out / "manifest.json").read_bytes() == old
    for d in doc["parts"]:
        assert (
            hashlib.sha256(gzip.decompress(part(out, d).read_bytes())).hexdigest()
            == d["sha256"]
        )
    assert len(list(out.iterdir())) == 4


def test_warm_scopes_and_reuse(tmp_path, capsys):
    import time

    state = tmp_path / "state.json"
    now = time.time()
    state.write_text(
        json.dumps(
            {
                "requested": True,
                "countries": {"BR": now, "PT": now, "US": now - 8 * 86400},
            }
        )
    )
    index = tmp_path / "input.db"
    write(index, [card(str(i)) for i in range(100)])
    args = ["--index", str(index), "--warm-state", str(state)]
    assert v3.main(args) == 0
    old = tmp_path / "old"
    out = tmp_path / "catalog-v3"
    out.rename(old)
    assert v3.main(args + ["--reuse", str(old)]) == 0
    assert v3.main(args + ["--verify"]) == 0
    assert (out / "BR/manifest.json").is_file()
    assert not (out / "US").exists() and not (out / "PT").exists()
    parts = list(out.rglob("*.json.gz"))
    assert parts and all(p.samefile(old / p.relative_to(out)) for p in parts)
    assert not (out / "manifest.json").samefile(old / "manifest.json")
    assert "reutilizados" in capsys.readouterr().out


def test_warm_state_rejects_explicit_country(tmp_path, capsys):
    with pytest.raises(SystemExit) as exit_info:
        v3.main(["--warm-state", str(tmp_path / "state"), "--country", "BR"])
    assert exit_info.value.code == 2
    assert "--warm-state não aceita --country" in capsys.readouterr().err


@pytest.mark.parametrize("damaged", [True, False])
def test_reuse_preserves_new_part_when_previous_is_missing_or_corrupt(
    tmp_path, damaged, capsys
):
    index = tmp_path / "input.db"
    write(index, [card("canal")])
    old = tmp_path / "old"
    doc = v3.build(index, old)
    name = doc["parts"][0]["sha256"] + ".json.gz"
    expected = (old / name).read_bytes()
    if damaged:
        (old / name).write_bytes(b"invalido")
    else:
        (old / name).unlink()
    assert v3.main(["--index", str(index), "--reuse", str(old)]) == 0
    assert (tmp_path / "catalog-v3" / name).read_bytes() == expected
    assert "0 B reutilizados" in capsys.readouterr().out


def test_script_prints_help_without_running_job(monkeypatch, capsys):
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", [v3.__file__, "--help"])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(v3.__file__, run_name="__main__")
    assert result.value.code == 0
    assert "--help" in capsys.readouterr().out


def test_explicit_country_without_channels_is_an_error(tmp_path):
    index = tmp_path / "db"
    write(index, [card("tv")])
    assert v3.main(["--index", str(index), "--country", "PT"]) == 2
    assert not (tmp_path / "catalog-v3" / "PT" / "manifest.json").exists()
