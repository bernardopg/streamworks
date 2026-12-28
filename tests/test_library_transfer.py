"""Exportar e importar a biblioteca: sem segredo e sem apagar nada."""

from __future__ import annotations

import json
import time

import control_room_server as crs
import hub_preferences
import library_transfer
import pytest
from addon_registry import AddonRegistry
from support.addon_server import MANIFEST
from test_control_room_http_contracts import payload, request, server_for

SECRET = "senha-sintetica"


def channel(name: str):
    return {
        "id": name,
        "title": name.title(),
        "url": f"https://painel.example.test/live/usuario/{SECRET}/1.ts",
        "headers": {"Authorization": SECRET},
        "clear_keys": {"a": SECRET},
        "logo": f"https://u:{SECRET}@img.example.test/a.png",
        "source": "provedor",
        "quality": "FHD",
        "catalog": {"kind": "movie", "x": SECRET},
    }


def point(stamp: int, position: float = 60, **extra):
    return {"updated_at": stamp, "position": position, "duration": 100, **extra}


@pytest.fixture
def registry(tmp_path):
    names = iter("abc")

    def fetch(url, **_options):
        name = next(names)
        return json.dumps({**MANIFEST, "id": f"org.invalid.{name}"}).encode(), None

    found = AddonRegistry(tmp_path, fetch=fetch)
    found.install("https://cinema.example.test/manifest.json")
    found.install(f"https://cinema.example.test/{SECRET}/manifest.json")
    found.install("internal://lista/abc", internal=True)
    return found


def fill(tmp_path) -> None:
    hub_preferences.save(
        tmp_path,
        {
            "updated_at": 5,
            "favorites": [
                {"key": "globo", "channel": channel("globo"), "addedAt": 3},
                {"key": "sem-canal"},
                {"key": "https://x.example.test/" + SECRET, "channel": channel("x")},
            ],
            "progress": {
                "vod_a": point(10, title="Lua", url=SECRET),
                "vod_fora": {"updated_at": int(time.time() * 1000), "deleted": True},
            },
        },
    )


def test_export_has_no_secret(tmp_path, registry) -> None:
    fill(tmp_path)
    document = library_transfer.export(tmp_path, registry)
    text = json.dumps(document)
    assert SECRET not in text and "painel" not in text and "provedor" not in text
    assert (document["format"], document["version"]) == ("streamworks-library", 1)
    assert document["favorites"] == [
        {
            "key": "globo",
            "addedAt": 3,
            "channel": {
                "id": "globo",
                "title": "Globo",
                "group": "",
                "genre": "",
                "tvg_id": "",
                "url": "",
                "logo": "",
                "source": "",
                "quality": "FHD",
                "catalog": {"kind": "movie"},
            },
        }
    ]
    assert list(document["progress"]) == ["vod_a"]
    assert [
        (addon["id"][-1], addon.get("url"), addon.get("needs_url"))
        for addon in document["addons"]
    ] == [
        ("a", "https://cinema.example.test/manifest.json", None),
        ("b", None, True),
        ("c", None, True),
    ]


@pytest.mark.parametrize(
    "url",
    [
        3,
        "https://[",
        "https://x.example.test:porta/",
        "ftp://x.example.test/",
        "https://u:p@x.example.test/",
        "https://x.example.test/?token=1",
        "https://x.example.test/config/manifest.json",
        "https://0123456789abcdef0123.example.test/",
        "https://x.example.test/" + "a" * 300,
    ],
)
def test_url_that_may_carry_a_credential_is_not_shared(url) -> None:
    assert library_transfer.shareable_url(url) == ""


def exported(**changes):
    return {
        "format": "streamworks-library",
        "version": 1,
        "favorites": [],
        "progress": {},
        "addons": [],
        **changes,
    }


def test_import_shows_a_summary_and_merges_without_erasing(tmp_path, registry) -> None:
    now = int(time.time() * 1000)
    hub_preferences.save(
        tmp_path,
        {
            "updated_at": 5,
            "favorites": [{"key": "globo", "channel": channel("globo")}],
            "progress": {
                "vod_novo": point(now, 90),
                "vod_velho": point(10, 10),
                "vod_fora": {"updated_at": now, "deleted": True},
            },
        },
    )
    document = exported(
        favorites=[
            {"key": "globo", "channel": channel("globo")},
            {"key": "sbt", "channel": channel("sbt"), "addedAt": "x"},
            {"key": "sbt", "channel": channel("sbt")},
            "lixo",
        ],
        progress={
            "vod_novo": point(20, 5),
            "vod_velho": point(20, 50),
            "vod_fora": point(20),
            "addon:movie:tt1234567": point(20),
            "vod_apaga": {"updated_at": now, "deleted": True},
        },
        addons=[
            {"id": "org.invalid.a", "name": "Já tenho"},
            {"id": "org.invalid.z", "name": "Novo", "url": "https://z.example.test"},
            {"id": "org.invalid.w", "url": f"https://w.example.test/{SECRET}"},
            3,
        ],
    )
    before = hub_preferences.path_for(tmp_path).read_bytes()
    summary = library_transfer.import_document(
        tmp_path, registry, document, apply=False
    )
    assert hub_preferences.path_for(tmp_path).read_bytes() == before
    assert summary == {
        "applied": False,
        "favorites": {"new": 1, "existing": 2, "over_limit": 0},
        "progress": {"new": 1, "updated": 1, "unchanged": 2},
        "ignored": 2,
        "addons": [
            {
                "id": "org.invalid.a",
                "name": "Já tenho",
                "url": "",
                "state": "installed",
            },
            {
                "id": "org.invalid.z",
                "name": "Novo",
                "url": "https://z.example.test/manifest.json",
                "state": "new",
            },
            {"id": "org.invalid.w", "name": "Addon", "url": "", "state": "needs_url"},
        ],
    }
    applied = library_transfer.import_document(tmp_path, registry, document, apply=True)
    assert applied == {**summary, "applied": True}
    current = hub_preferences.load(tmp_path)
    assert [entry["key"] for entry in current["favorites"]] == ["globo", "sbt"]
    # O favorito que já existia continua com a URL dele.
    assert current["favorites"][0]["channel"]["url"]
    assert current["favorites"][1]["channel"]["url"] == ""
    assert current["updated_at"] > 5
    progress = current["progress"]
    assert progress["vod_novo"]["position"] == 90
    assert progress["vod_velho"]["position"] == 50
    assert progress["vod_fora"]["deleted"] is True
    # De novo: nada muda.
    again = library_transfer.import_document(tmp_path, registry, document, apply=True)
    assert again["favorites"]["new"] == again["progress"]["new"] == 0
    assert hub_preferences.load(tmp_path) == current


def test_export_and_import_restore_an_empty_server(tmp_path, registry) -> None:
    fill(tmp_path)
    document = json.loads(json.dumps(library_transfer.export(tmp_path, registry)))
    other = tmp_path / "outro"
    empty = AddonRegistry(other)
    library_transfer.import_document(other, empty, document, apply=True)
    restored = library_transfer.export(other, empty)
    assert restored["favorites"] == document["favorites"]
    assert restored["progress"] == document["progress"]


def test_import_stops_at_the_favorites_limit(tmp_path) -> None:
    registry = AddonRegistry(tmp_path)
    full = [{"key": f"k{i}", "channel": {"id": f"k{i}"}} for i in range(499)]
    hub_preferences.save(tmp_path, {"updated_at": 1, "favorites": full})
    document = exported(favorites=[{"key": k, "channel": {}} for k in ("a", "b")])
    summary = library_transfer.import_document(tmp_path, registry, document, apply=True)
    assert summary["favorites"] == {"new": 1, "existing": 0, "over_limit": 1}
    assert len(hub_preferences.load(tmp_path)["favorites"]) == 500


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([], "não é uma exportação"),
        ({"format": "outro"}, "não é uma exportação"),
        (exported(version="1"), "versão do arquivo"),
        (exported(version=True), "versão do arquivo"),
        (exported(version=2), "mais nova"),
        (exported(favorites={}), "danificado"),
        (exported(progress=[]), "danificado"),
        (exported(addons=None), "danificado"),
        (exported(favorites=[0] * 501), "itens demais"),
        (exported(addons=[0] * 33), "itens demais"),
    ],
)
def test_import_refuses_bad_files(tmp_path, raw, message) -> None:
    with pytest.raises(library_transfer.TransferError, match=message):
        library_transfer.import_document(
            tmp_path, AddonRegistry(tmp_path), raw, apply=True
        )
    assert not hub_preferences.path_for(tmp_path).exists()


def test_routes(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    fill(tmp_path)
    with server_for() as (port, _store):
        export, load = library_transfer.EXPORT_PATH, library_transfer.IMPORT_PATH
        assert request(port, "GET", export)[0] == 401
        assert request(port, "POST", load, {})[0] == 401
        status, headers, raw = request(port, "GET", export, token=True)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        document = payload(raw)
        assert SECRET not in raw.decode()
        status, _, raw = request(port, "POST", load, {"document": document}, token=True)
        assert status == 200 and payload(raw)["applied"] is False
        status, _, raw = request(port, "POST", load, {"document": 3}, token=True)
        assert status == 400 and "exportação" in payload(raw)["error"]
        big = b"x" * (library_transfer.MAX_BODY_BYTES + 1)
        assert request(port, "POST", load, raw=big, token=True)[0] == 413

        # Durante a reprodução vai só o progresso, pela rota das preferências.
        sent = {"progress": {"vod_a": point(50, 99)}}
        status, _, raw = request(port, "POST", "/api/preferences", sent, token=True)
        assert status == 200 and payload(raw)["progress"]["vod_a"]["position"] == 99
        status, _, raw = request(
            port, "POST", "/api/preferences", {"progress": 3}, token=True
        )
        assert status == 400 and "progress" in payload(raw)["error"]
    monkeypatch.setattr(crs, "_ADDON_HUB", None)


def test_progress_covers_pass_through_the_logo_proxy(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_PREFERENCE_LOGOS", (0.0, frozenset()))
    logo = "http://img.example.test/capa.jpg"
    progress = {"addon:movie:tt1234567": point(1, logo=logo)}
    hub_preferences.save(tmp_path, {"updated_at": 1, "progress": progress})
    assert logo in crs._preference_logo_urls()
