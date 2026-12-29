"""Exportar e importar a biblioteca: sem segredo e sem apagar nada."""

from __future__ import annotations

import http.client
import json
import threading
import time
from contextlib import closing
from functools import partial

import control_room_server as crs
import hub_preferences
import library_transfer
import pytest
from addon_registry import AddonRegistry
from support import hub_preferences_1_28 as old_server
from support.addon_server import MANIFEST
from test_control_room_http_contracts import Store, payload, request, server_for

SECRET = "senha-sintetica"
NOTHING = {"groups": lambda keys: {}, "vod_item": lambda key: None}


def catalog(*names, country=""):
    """Catálogo sintético em que cada card tem uma fonte com URL."""

    def groups(keys):
        return {
            key: {
                "key": key,
                "country": country,
                "primary": {"id": f"id-{key}", "url": f"https://tv.example.test/{key}"},
            }
            for key in keys
            if key in names
        }

    return {"groups": groups, "vod_item": lambda key: None}


def android_1_28(document):
    """O que o app grava ao mudar um favorito: ``PreferencesDocument.build``.

    ``decodeChannel`` descarta canal sem URL, e a lista enviada é a dele.
    """
    kept = [entry for entry in document["favorites"] if entry["channel"].get("url")]
    return {**document, "favorites": kept, "updated_at": document["updated_at"] + 1}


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


def announce(port, path, size):
    """Status de um pedido que anuncia ``size`` bytes e ainda não os mandou.

    O servidor recusa pelo cabeçalho; mandar o corpo inteiro daria conexão
    interrompida em parte das execuções.
    """
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as link:
        link.putrequest("POST", path)
        link.putheader(crs.CONTROL_TOKEN_HEADER, crs.CONTROL_TOKEN)
        link.putheader("Content-Length", str(size))
        link.endheaders()
        with link.getresponse() as response:
            response.read()
            return response.status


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
        tmp_path, registry, document, apply=False, **catalog("globo", "sbt")
    )
    assert hub_preferences.path_for(tmp_path).read_bytes() == before
    assert summary == {
        "applied": False,
        "favorites": {"new": 1, "existing": 2, "waiting": 0, "over_limit": 0},
        "progress": {"new": 1, "updated": 1, "unchanged": 2, "over_limit": 0},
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
    applied = library_transfer.import_document(
        tmp_path, registry, document, apply=True, **catalog("globo", "sbt")
    )
    assert applied == {**summary, "applied": True}
    current = hub_preferences.load(tmp_path)
    assert [entry["key"] for entry in current["favorites"]] == ["globo", "sbt"]
    # O favorito que já existia continua com a URL dele.
    assert current["favorites"][0]["channel"]["url"]
    assert current["favorites"][1]["channel"]["url"] == "https://tv.example.test/sbt"
    assert current["updated_at"] > 5
    progress = current["progress"]
    assert progress["vod_novo"]["position"] == 90
    assert progress["vod_velho"]["position"] == 50
    assert progress["vod_fora"]["deleted"] is True
    # De novo: nada muda.
    again = library_transfer.import_document(
        tmp_path, registry, document, apply=True, **catalog("globo", "sbt")
    )
    assert again["favorites"]["new"] == again["progress"]["new"] == 0
    assert hub_preferences.load(tmp_path) == current


def test_export_and_import_restore_an_empty_server(tmp_path, registry) -> None:
    fill(tmp_path)
    document = json.loads(json.dumps(library_transfer.export(tmp_path, registry)))
    other = tmp_path / "outro"
    empty = AddonRegistry(other)
    library_transfer.import_document(other, empty, document, apply=True, **NOTHING)
    restored = library_transfer.export(other, empty)
    # Sem catálogo, os favoritos esperam; nenhum some.
    assert restored["waiting"] == document["favorites"]
    assert restored["progress"] == document["progress"]


def test_import_stops_at_the_favorites_limit(tmp_path) -> None:
    registry = AddonRegistry(tmp_path)
    full = [{"key": f"k{i}", "channel": {"id": f"k{i}"}} for i in range(499)]
    hub_preferences.save(tmp_path, {"updated_at": 1, "favorites": full})
    document = exported(favorites=[{"key": k, "channel": {}} for k in ("a", "b")])
    summary = library_transfer.import_document(
        tmp_path, registry, document, apply=True, **catalog("a", "b")
    )
    assert summary["favorites"] == {
        "new": 1,
        "existing": 0,
        "waiting": 1,
        "over_limit": 0,
    }
    assert len(hub_preferences.load(tmp_path)["favorites"]) == 500
    # O que não coube na lista espera por uma vaga, sem URL.
    assert [entry["key"] for entry in hub_preferences.parked(tmp_path)] == ["b"]
    assert hub_preferences.parked(tmp_path)[0]["channel"]["url"] == ""
    # A espera também tem limite, e o resumo conta o que ficou de fora.
    many = exported(favorites=[{"key": f"e{i}", "channel": {}} for i in range(500)])
    summary = library_transfer.import_document(
        tmp_path, registry, many, apply=True, **NOTHING
    )
    assert summary["favorites"] == {
        "new": 0,
        "existing": 0,
        "waiting": 499,
        "over_limit": 1,
    }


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
            tmp_path, AddonRegistry(tmp_path), raw, apply=True, **NOTHING
        )
    assert not hub_preferences.path_for(tmp_path).exists()


def test_import_into_a_full_library_removes_nothing(tmp_path) -> None:
    registry = AddonRegistry(tmp_path)
    now = int(time.time() * 1000)
    mine = {
        "vod_meu": point(now - 9_000, 70, title="Lua"),
        "vod_fora": {"updated_at": now - 9_000, "deleted": True},
    }
    hub_preferences.save(tmp_path, {"updated_at": 1, "progress": mine})
    many = {
        f"vod_{index}": point(now - index, title="t" * 200, series_title="s" * 200)
        for index in range(1000)
    }
    document = exported(progress=many)
    preview = library_transfer.import_document(
        tmp_path, registry, document, apply=False, **NOTHING
    )
    summary = library_transfer.import_document(
        tmp_path, registry, document, apply=True, **NOTHING
    )
    assert preview == {**summary, "applied": False}
    stored = hub_preferences.load(tmp_path)["progress"]
    assert stored["vod_meu"]["position"] == 70 and stored["vod_meu"]["title"] == "Lua"
    assert stored["vod_fora"]["deleted"] is True
    # O resumo conta o que ficou, e o que ficou resiste à gravação seguinte.
    assert summary["progress"]["new"] == len(stored) - 2
    assert summary["progress"]["new"] + summary["progress"]["over_limit"] == 1000
    hub_preferences.merge_progress(tmp_path, {"vod_meu": point(now, 71)})
    after = hub_preferences.load(tmp_path)["progress"]
    assert after.keys() == stored.keys()


def test_newer_import_updates_a_title_without_growing_past_the_limit(tmp_path) -> None:
    key = "k" * 250
    known = {f"{index:04}{key}": point(5) for index in range(1000)}
    hub_preferences.save(tmp_path, {"updated_at": 1, "progress": known})
    before = hub_preferences.load(tmp_path)["progress"]
    names = {name: point(6, 99, title="t" * 200) for name in before}
    summary = library_transfer.import_document(
        tmp_path,
        AddonRegistry(tmp_path),
        exported(progress=names),
        apply=True,
        **NOTHING,
    )
    after = hub_preferences.load(tmp_path)["progress"]
    assert after.keys() == before.keys()
    assert summary["progress"]["updated"] == len(before)
    # O nome não cabe; a posição nova, sim.
    assert all(record["position"] == 99 for record in after.values())


def test_android_1_28_keeps_every_imported_favorite(tmp_path) -> None:
    registry = AddonRegistry(tmp_path)
    keys = ("globo", "sumido")
    document = exported(
        favorites=[{"key": key, "channel": channel(key), "addedAt": 7} for key in keys]
    )
    summary = library_transfer.import_document(
        tmp_path, registry, document, apply=True, **catalog("globo")
    )
    assert summary["favorites"]["new"] == summary["favorites"]["waiting"] == 1
    current = hub_preferences.load(tmp_path)
    # O que não toca não aparece no documento, que é o que o app regrava.
    assert "sumido" not in json.dumps(current)
    hub_preferences.save(tmp_path, android_1_28(current))
    listed = hub_preferences.load(tmp_path)["favorites"]
    assert [(e["key"], e["addedAt"], bool(e["channel"]["url"])) for e in listed] == [
        ("globo", 7, True)
    ]
    # Importar de novo não duplica, e a exportação ainda leva os dois.
    again = library_transfer.import_document(
        tmp_path, registry, document, apply=True, **catalog("globo")
    )
    assert again["favorites"]["existing"] == 2
    copy = library_transfer.export(tmp_path, registry)
    assert [entry["key"] for entry in copy["favorites"]] == ["globo"]
    assert [entry["key"] for entry in copy["waiting"]] == ["sumido"]

    library_transfer.release(tmp_path, **NOTHING)
    assert len(hub_preferences.load(tmp_path)["favorites"]) == 1
    library_transfer.release(tmp_path, **catalog("sumido"))
    current = hub_preferences.load(tmp_path)
    hub_preferences.save(tmp_path, android_1_28(current))
    listed = hub_preferences.load(tmp_path)["favorites"]
    assert [entry["key"] for entry in listed] == ["globo", "sumido"]
    assert hub_preferences.parked(tmp_path) == []
    mode = hub_preferences.parked_path(tmp_path).stat().st_mode
    assert mode & 0o777 == 0o600


def test_released_favorite_waits_while_the_list_is_full(tmp_path) -> None:
    document = exported(favorites=[{"key": "a", "channel": channel("a")}])
    registry = AddonRegistry(tmp_path)
    library_transfer.import_document(
        tmp_path, registry, document, apply=True, **NOTHING
    )
    full = [{"key": f"k{i}", "channel": {"id": f"k{i}"}} for i in range(500)]
    hub_preferences.save(tmp_path, {"updated_at": 1, "favorites": full})
    library_transfer.release(tmp_path, **catalog("a"))
    assert len(hub_preferences.load(tmp_path)["favorites"]) == 500
    assert [entry["key"] for entry in hub_preferences.parked(tmp_path)] == ["a"]


@pytest.mark.parametrize(
    ("key", "saved", "card", "country", "found"),
    [
        ("ESPN", None, "ESPN", "BR", True),
        ("ESPN", "US", "ESPN", "BR", False),
        ("ESPN", "US", "ESPN@US", "US", True),
        ("ESPN", "", "ESPN@ZZ", "", True),
        ("ESPN@US", None, "ESPN", "BR", False),
        ("ESPN@ZZ", None, "ESPN", "", True),
    ],
)
def test_favorite_never_changes_country(key, saved, card, country, found) -> None:
    entry = {"key": key, "channel": {"id": key}}
    if saved is not None:
        entry["channel"]["country"] = saved
    done, missing = library_transfer.resolve([entry], **catalog(card, country=country))
    assert (len(done), len(missing)) == (int(found), int(not found))


def test_movie_favorite_is_found_by_any_of_its_sources() -> None:
    entry = {
        "key": "vod_a",
        "channel": {
            "id": "vod_a",
            "title": "",
            "logo": "",
            "source_ids": ["vod_b", "x"],
        },
    }
    item = {
        "title": "Lua",
        "url": "https://v.example.test/b.mp4",
        "headers": {"A": "b"},
    }

    def vod_item(key):
        return item if key == "vod_b" else {"url": ""} if key == "vod_a" else None

    (found,), missing = library_transfer.resolve([entry], NOTHING["groups"], vod_item)
    assert missing == []
    assert found["channel"]["url"] == item["url"] and found["channel"]["title"] == "Lua"
    assert found["channel"]["headers"] == {"A": "b"}
    # Card sem nenhuma fonte com endereço não serve.
    empty = {"key": "a", "channel": {"id": "a"}}
    groups = {"a": {"variants": [{"id": "a", "url": ""}]}}
    assert library_transfer.resolve([empty], lambda _: groups, vod_item)[0] == []


@pytest.mark.parametrize(
    ("logo", "kept"),
    [
        ("https://image.tmdb.org/t/p/w342/lua.jpg", True),
        ("https://images.metahub.space/poster/small/tt1234567/img", True),
        ("http://image.tmdb.org/t/p/w342/lua.jpg", False),
        (f"https://painel.example.test/usuario/{SECRET}/lua.png", False),
        ("https://image.tmdb.org.example.test/lua.jpg", False),
    ],
)
def test_only_public_covers_are_exported(tmp_path, logo, kept) -> None:
    favorite = {"key": "a", "channel": {**channel("a"), "logo": logo}}
    progress = {"vod_a": point(1, logo=logo)}
    hub_preferences.save(
        tmp_path, {"updated_at": 1, "favorites": [favorite], "progress": progress}
    )
    document = library_transfer.export(tmp_path, AddonRegistry(tmp_path))
    assert document["favorites"][0]["channel"]["logo"] == (logo if kept else "")
    assert document["progress"]["vod_a"].get("logo") == (logo if kept else None)


def test_preferences_body_limit_is_enforced_by_the_server(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    limit = crs._BODY_LIMITS["/api/preferences"]
    body = json.dumps({"progress": {"vod_a": point(1)}}).encode()
    with server_for() as (port, _store):
        send = partial(request, port, "POST", "/api/preferences", token=True)
        assert send(raw=body.ljust(limit))[0] == 200
        assert announce(port, "/api/preferences", limit + 1) == 413


def test_waiting_favorite_enters_the_list_when_the_catalog_brings_it(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    monkeypatch.setattr(crs, "_RELEASED", ())
    monkeypatch.setattr(crs, "_active_channel_index", lambda: None)
    run, names, calls = ["run-1"], set(), []

    class Catalog(Store):
        def published_run_id(self):
            return run[0]

        def lookup_groups(self, keys):
            calls.append(keys)
            if names == {"quebrado"}:
                raise OSError("disco")
            return catalog(*names)["groups"](keys)

    with server_for(Catalog()) as (port, _store):

        def favorites():
            status, _, raw = request(port, "GET", "/api/preferences", token=True)
            assert status == 200 and len(payload(raw)["revision"]) == 16
            return [e["key"] for e in payload(raw)["preferences"]["favorites"]]

        document = exported(favorites=[{"key": "globo", "channel": channel("globo")}])
        body = {"document": document, "apply": True}
        path = library_transfer.IMPORT_PATH
        raw = request(port, "POST", path, body, token=True)[2]
        assert payload(raw)["favorites"]["waiting"] == 1
        assert favorites() == [] == favorites()
        assert len(calls) == 2  # a importação e uma conferência por catálogo
        run[0], names = "run-2", {"quebrado"}
        assert favorites() == []
        run[0], names = "run-3", {"globo"}
        assert favorites() == ["globo"]
    monkeypatch.setattr(crs, "_ADDON_HUB", None)


def test_full_export_comes_back_whole(tmp_path, monkeypatch) -> None:
    """500 na lista e 500 em espera, com nomes longos, pela rota de verdade."""
    names = [f"a{i:03}" for i in range(500)], [f"e{i:03}" for i in range(500)]
    long = {"title": "ç" * 200, "group": "ã" * 100, "genre": "é" * 60}
    listed, waiting = (
        [{"key": k, "channel": {"id": k, **long}, "addedAt": 1} for k in part]
        for part in names
    )
    registry = AddonRegistry(tmp_path)
    everything = catalog(*names[0], *names[1])
    for part, sources in ((waiting, NOTHING), (listed, everything)):
        library_transfer.import_document(
            tmp_path, registry, exported(favorites=part), apply=True, **sources
        )
    document = library_transfer.export(tmp_path, registry)
    assert [len(document[name]) for name in ("favorites", "waiting")] == [500, 500]

    other = tmp_path / "outro"
    monkeypatch.setattr(crs, "DATA_DIR", other)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    store = Store()
    store.lookup_groups = everything["groups"]
    with server_for(store) as (port, _store):
        body = {"document": document, "apply": True}
        status, _, raw = request(
            port, "POST", library_transfer.IMPORT_PATH, body, token=True
        )
        assert status == 200
        assert payload(raw)["favorites"] == {
            "new": 500,
            "existing": 0,
            "waiting": 500,
            "over_limit": 0,
        }
        assert payload(raw)["ignored"] == 0
    copy = library_transfer.export(other, AddonRegistry(other))
    assert copy["favorites"] == document["favorites"]
    assert copy["waiting"] == document["waiting"]
    monkeypatch.setattr(crs, "_ADDON_HUB", None)


def test_export_does_not_lose_a_favorite_released_meanwhile(
    tmp_path, monkeypatch
) -> None:
    """Outro aparelho abre a biblioteca enquanto a cópia é montada."""
    registry = AddonRegistry(tmp_path)
    waiting = exported(favorites=[{"key": "a", "channel": {"id": "a"}, "addedAt": 1}])
    library_transfer.import_document(tmp_path, registry, waiting, apply=True, **NOTHING)
    channels = {"a": {"id": "a", "title": "A"}}
    release = threading.Thread(
        target=hub_preferences.release_parked, args=(tmp_path, channels)
    )
    original = hub_preferences.parked

    def parked(data_dir):
        if threading.current_thread() is not release:
            release.start()
            # Sem a trava, termina aqui, entre as duas leituras.
            release.join(timeout=0.3)
        return original(data_dir)

    monkeypatch.setattr(hub_preferences, "parked", parked)
    document = library_transfer.export(tmp_path, registry)
    release.join(timeout=5)
    assert not release.is_alive()
    assert [len(document[name]) for name in ("favorites", "waiting")] == [0, 1]


def full_but_one(entry, spare: int):
    """499 favoritos que, com ``entry``, deixam ``spare`` bytes livres em 1 MiB."""
    favorites = [{"key": f"f{i:03}", "x": "x" * 2050} for i in range(499)]
    document = {
        "updated_at": 999_999_999_999,
        "favorites": [*favorites, entry],
        "history": [],
        "vod_progress": {},
    }
    size = len(json.dumps(document, ensure_ascii=False).encode())
    favorites[0]["x"] += "x" * (hub_preferences.MAX_BYTES - spare - size)
    return favorites


@pytest.mark.parametrize(("spare", "fits"), [(0, False), (1, True)])
@pytest.mark.parametrize("waited", [False, True])
def test_longer_stamp_does_not_push_the_document_over_the_limit(
    tmp_path, spare, fits, waited
) -> None:
    """A marca nova tem um algarismo a mais que a salva."""
    registry = AddonRegistry(tmp_path)
    entry = {"key": "novo", "channel": channel("novo"), "addedAt": 7}
    sources = catalog("novo")
    clean = library_transfer._favorite(entry)
    (listed,), _ = library_transfer.resolve([clean], **sources)
    favorites = full_but_one(listed, spare)
    hub_preferences.save(
        tmp_path,
        {
            "updated_at": 999_999_999_999,
            "favorites": favorites,
            "progress": {"vod_a": point(1)},
        },
    )
    document = exported(favorites=[entry])
    if waited:
        library_transfer.import_document(
            tmp_path, registry, document, apply=True, **NOTHING
        )
        library_transfer.release(tmp_path, **sources)
    else:
        summary = library_transfer.import_document(
            tmp_path, registry, document, apply=True, **sources
        )
        assert summary["favorites"]["new"] == int(fits)
        assert summary["favorites"]["waiting"] == int(not fits)
    for reader in (hub_preferences, old_server):
        assert len(reader.load(tmp_path)["favorites"]) == 499 + fits
    assert len(hub_preferences.parked(tmp_path)) == int(not fits)
    assert "vod_a" in hub_preferences.load(tmp_path)["progress"]


@pytest.mark.parametrize("broken", ["principal", "espera"])
def test_interrupted_release_loses_and_repeats_nothing(
    tmp_path, monkeypatch, broken
) -> None:
    document = exported(favorites=[{"key": "a", "channel": channel("a")}])
    args = tmp_path, AddonRegistry(tmp_path), document
    library_transfer.import_document(*args, apply=True, **NOTHING)
    target = {
        "principal": hub_preferences.path_for(tmp_path),
        "espera": hub_preferences.parked_path(tmp_path),
    }[broken]
    replace = hub_preferences.os.replace

    def failing(source, destination):
        if destination == target:
            raise OSError("disco cheio")
        replace(source, destination)

    def everywhere():
        listed = hub_preferences.load(tmp_path)["favorites"]
        return {e["key"] for e in [*listed, *hub_preferences.parked(tmp_path)]}

    for attempt in (
        partial(library_transfer.release, tmp_path, **catalog("a")),
        partial(library_transfer.import_document, *args, apply=True, **catalog("a")),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(hub_preferences.os, "replace", failing)
            with pytest.raises(OSError, match="disco cheio"):
                attempt()
        assert everywhere() == {"a"}
    copy = library_transfer.export(tmp_path, AddonRegistry(tmp_path))
    assert len(copy["favorites"]) + len(copy["waiting"]) == 1
    library_transfer.release(tmp_path, **catalog("a"))
    assert len(hub_preferences.load(tmp_path)["favorites"]) == 1
    assert hub_preferences.parked(tmp_path) == []


def test_unreadable_waiting_list_is_copied_before_it_is_replaced(tmp_path) -> None:
    path = hub_preferences.parked_path(tmp_path)
    path.write_text('{"favorites": [')
    document = exported(favorites=[{"key": "a", "channel": channel("a")}])
    library_transfer.import_document(
        tmp_path, AddonRegistry(tmp_path), document, apply=True, **NOTHING
    )
    (copy,) = tmp_path.glob("hub-favorites-waiting.ilegivel-*.json")
    assert copy.read_text() == '{"favorites": ['


def test_routes(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    fill(tmp_path)
    store = Store()
    store.lookup_groups = catalog()["groups"]
    with server_for(store) as (port, _store):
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
        assert announce(port, load, library_transfer.MAX_BODY_BYTES + 1) == 413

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
