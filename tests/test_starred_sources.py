"""Inventário por SHA e preservação da última consulta completa."""

import json
import stat
import subprocess
import sys

import pytest

from tools.ci import starred_sources as stars


def page(rows, cursor=None):
    return {
        "nodes": rows,
        "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor},
    }


def repo(name="owner/media", sha="a" * 40):
    return {
        "nameWithOwner": name,
        "isPrivate": False,
        "defaultBranchRef": {"target": {"oid": sha}},
    }


def blob(path, mode="100644", size=42):
    return {"path": path, "mode": mode, "type": "blob", "size": size, "sha": "c" * 40}


@pytest.fixture
def github(monkeypatch):
    calls = []
    source = {
        "truncated": False,
        "tree": [
            blob("br.m3u"),
            blob("vod_movies.txt"),
            blob("grid.xml.gz"),
            blob("lista"),
            blob("empty.m3u", size=0),
            blob("app.py"),
            blob("link.m3u", mode="120000"),
            {"type": "tree"},
        ],
    }
    rows = [repo()]

    def run(args, **kwargs):
        assert kwargs == {"capture_output": True, "check": True, "timeout": 60}
        assert args[:4] == ["gh", "api", "--hostname", "github.com"]
        calls.append(args[4])
        if args[4] != "graphql":
            answer = source
        elif f"query={stars.LISTS}" in args:
            found = (
                page([{"slug": "list-iptv", "id": "list"}])
                if "cursor=next" in args
                else page([{"slug": "another"}], "next")
            )
            answer = {"data": {"viewer": {"lists": found}}}
        else:
            assert "id=list" in args
            items = (
                page(rows)
                if "cursor=next" in args
                else page(
                    [
                        None,
                        {},
                        dict(repo(), isPrivate=True),
                        dict(repo(), defaultBranchRef=None),
                    ],
                    "next",
                )
            )
            answer = {"data": {"node": {"items": items}}}
        return subprocess.CompletedProcess(args, 0, json.dumps(answer).encode())

    monkeypatch.setattr(subprocess, "run", run)
    return calls, source, rows


def test_inventory_atomic_cache_and_removal(tmp_path, github):
    calls, source, rows = github
    output = tmp_path / "state" / "inventory.json"
    assert stars.discover("list-iptv", output) == 4
    inventory = json.loads(output.read_bytes())
    assert set(inventory["repos"]) == {"owner/media"}
    assert [x["kind"] for x in inventory["repos"]["owner/media"]["files"]] == [
        "playlist",
        "vod",
        "epg",
        "playlist",
    ]
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert stat.S_IMODE(output.parent.stat().st_mode) == 0o700
    assert calls[-1] == "repos/owner/media/git/trees/" + "a" * 40 + "?recursive=1"
    calls.clear()
    assert stars.discover("list-iptv", output) == 4
    assert calls == ["graphql"] * 4
    source["tree"] = [blob("nova.m3u8")]
    rows[:] = [repo(sha="b" * 40)]
    assert stars.discover("list-iptv", output) == 1
    assert (
        json.loads(output.read_bytes())["repos"]["owner/media"]["files"][0]["path"]
        == "nova.m3u8"
    )
    rows.clear()
    assert stars.discover("list-iptv", output) == 0
    assert json.loads(output.read_bytes())["repos"] == {}


def test_partial_or_missing_list_keeps_last_good(github, tmp_path, monkeypatch, capsys):
    _, source, rows = github
    output = tmp_path / "inventory.json"
    monkeypatch.setattr(sys, "argv", ["starred_sources", "--output", str(output)])
    assert stars.main() == 0
    assert "Nenhuma fonte ativada" in capsys.readouterr().out
    previous = output.read_bytes()
    rows[:] = [repo(sha="b" * 40)]
    source["truncated"] = True
    assert stars.main() == 1
    assert "Falha" in capsys.readouterr().err
    with pytest.raises(ValueError, match="Lista ausente"):
        stars.discover("unknown", output)
    assert output.read_bytes() == previous


def test_graphql_error_and_cursor_loop(monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess([], 0, b'{"errors":[{}]}'),
    )
    with pytest.raises(ValueError, match="parcial"):
        stars.api("graphql")
    monkeypatch.setattr(
        stars, "api", lambda *a, **kw: {"data": {"viewer": {"lists": page([], "same")}}}
    )
    with pytest.raises(ValueError, match="Cursor"):
        list(stars.pages(stars.LISTS, "viewer", "lists"))
    with pytest.raises(ValueError, match="Referência"):
        stars.candidates("owner/name?oops", "a" * 40)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/fixtures/mock.m3u", None),
        ("app/src/main/res/colors.xml", None),
        (".github/test.json", None),
        ("LICENSE.txt", None),
        ("requirements-dev.txt", None),
        ("package.json", None),
        ("app/config.json", None),
        ("playlist.m3u8", "playlist"),
        ("br/grade.xml.gz", "epg"),
        ("sports/eventos.json", "playlist"),
        ("Filmes/sessão.M3U", "vod"),
        ("VOD_2026.txt", "vod"),
    ],
)
def test_classify_candidates(path, expected):
    assert stars.classify(path) == expected
