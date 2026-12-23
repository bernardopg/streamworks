"""Gate offline de migração por identidade contra um banco sintético."""

import json
import sqlite3
from contextlib import closing

import pytest

from tools.ci import vod_migration_audit as gate

URL = "https://fixture.test/Film.txt?key=synthetic"
ROW = (URL, "movie", "Filme A", "BR")


@pytest.fixture
def setup_audit(tmp_path):
    src = tmp_path / "linear.m3u"
    dest = tmp_path / "vod?#.db"
    out = tmp_path / "report.json"
    src.write_text(
        f'#EXTM3U\n#EXTINF:-1 tvg-type="movie" tvg-country="BR",Filme A\n{URL}\n'
    )
    with closing(sqlite3.connect(dest)) as db:
        db.executescript("""
        CREATE TABLE metadata(key,value);
        INSERT INTO metadata VALUES ('run_id','v1');
        CREATE TABLE items(url TEXT COLLATE NOCASE,kind,title,country);
        """)
    return (
        src,
        dest,
        out,
        [
            "--playlist",
            str(src),
            "--destination",
            str(dest),
            "--output",
            str(out),
            "--run-id",
            "v1",
        ],
    )


@pytest.mark.parametrize(
    ("rows", "status"),
    [
        ([ROW], "confirmed"),
        ([], "missing"),
        ([ROW, ROW], "duplicate"),
        ([(URL.lower(), *ROW[1:])], "missing"),
        ([(URL.split("?")[0], *ROW[1:])], "missing"),
        ([(URL, "episode", "Filme A", "BR")], "conflict"),
        ([(URL, "movie", "Filme B", "BR")], "conflict"),
        ([(URL, "movie", "Filme A", "US")], "conflict"),
        ([(URL, "movie", "Filme A", "")], "conflict"),
    ],
)
def test_exact_identity_readonly(setup_audit, rows, status, capsys):
    _, dest, out, args = setup_audit
    with closing(sqlite3.connect(dest)) as db:
        db.executemany("INSERT INTO items VALUES(?,?,?,?)", rows)
        db.commit()
    before = dest.read_bytes()
    assert gate.main(args) == (0 if status == "confirmed" else 3)
    assert dest.read_bytes() == before
    assert out.stat().st_mode & 0o777 == 0o600
    report = json.loads(out.read_text())
    assert report["variants"] == {gate.digest(URL): status}
    assert report["approved"] is (status == "confirmed")
    assert gate.main(args) == 2
    assert json.loads(out.read_text()) == report
    logs = capsys.readouterr()
    for secret in ("synthetic", "fixture.test", "Filme A"):
        assert secret not in out.read_text() + logs.out + logs.err


@pytest.mark.parametrize(
    ("replacement", "rc"),
    [
        ('tvg-type="live"', 3),
        ('tvg-type="movie" tvg-name="Outro filme"', 3),
        ('tvg-type="movie" type="live"', 3),
        ('tvg-type="movie" group-title="Séries"', 3),
    ],
)
def test_empty_or_ambiguous_pool(setup_audit, replacement, rc):
    src, dest, out, args = setup_audit
    with closing(sqlite3.connect(dest)) as db:
        db.execute("INSERT INTO items VALUES(?,?,?,?)", ROW)
        db.commit()
    src.write_text(src.read_text().replace('tvg-type="movie"', replacement))
    assert gate.main(args) == rc
    assert not json.loads(out.read_text())["approved"]


def test_missing_destination_or_wrong_run(setup_audit):
    src, dest, out, args = setup_audit
    assert gate.main([*args[:-1], "v2"]) == 2
    dest.unlink()
    assert gate.main(args) == 2
    assert not dest.exists()
    assert not out.exists()


@pytest.mark.parametrize(
    "text",
    [
        "#EXTINF:-1,Teste",
        "invalid",
        "duplicate",
        "#EXTINF:-1,Teste\n#EXTINF:-1,Outro",
        '#EXTINF:-1 tvg-type="movie",Teste\nfile:///test',
        '#EXTINF:-1 tvg-type="live" tvg-type="movie",Teste\nhttps://example.test/a',
    ],
)
def test_bad_input_never_authorizes(setup_audit, text):
    src, _, out, args = setup_audit
    src.write_text(src.read_text() * 2 if text == "duplicate" else text)
    assert gate.main(args) == 2
    assert not out.exists()
