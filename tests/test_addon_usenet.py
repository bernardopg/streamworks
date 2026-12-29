"""NZB pelas contas que aceitam Usenet (``addon_debrid`` e ``addon_resolvers``, ADD-21)."""

# As fixtures vêm do módulo vizinho.
# ruff: noqa: F811
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import addon_debrid
import addon_hub
import addon_resolvers
import pytest
from addon_acestream import AceEngine
from addon_debrid import RESOLVE_PATH, DebridDesk, nzb_key
from addon_registry import AddonRegistry
from support.debrid_server import (
    KEYS,
    NZB_KEY,
    NZB_MISSING,
    NZB_READY,
    READY,
    Debrid,
    FakeTime,
)
from test_addon_debrid import (  # noqa: F401 - fixtures
    call,
    client,
    debrid,
    define,
    desk,
    failure,
    fake,
    server,
)

USENET = ["premiumize", "torbox"]
CREATE = {
    "premiumize": "premiumize/transfer/create",
    "torbox": "torbox/usenet/createusenetdownload",
}


def public_desk(fake: FakeTime, *services: str) -> DebridDesk:
    """A mesa dos testes vizinhos, sem consultar o DNS do indexador sintético."""
    made = desk(fake, *services)
    made._guard = lambda _url: True
    return made


# -- cada serviço -----------------------------------------------------------------------


@pytest.mark.parametrize("service", USENET)
def test_nzb_becomes_a_link_and_is_reused(debrid: Debrid, fake, service):
    resolver = client(service, fake)
    link = resolver.resolve_nzb(NZB_READY, filename="lua.mp4")
    assert link.url == debrid.link("lua.mp4")
    assert (link.filename, link.size) == ("lua.mp4", 500_000)
    # Sem nome, o maior vídeo; e o que já está na conta não entra de novo.
    assert resolver.resolve_nzb(NZB_READY).filename == "lua.mkv"
    assert debrid.routes(CREATE[service]) == [CREATE[service]]
    assert len(debrid.usenet[service]) == 1


@pytest.mark.parametrize("service", ["realdebrid", "alldebrid"])
def test_service_without_usenet_answers_without_a_request(debrid, fake, service):
    resolver = client(service, fake)
    error = failure(lambda: resolver.resolve_nzb(NZB_READY))
    assert (error.code, error.status) == ("no_usenet", 409)
    assert str(error) == f"{resolver.name}: não aceita Usenet"
    assert resolver.available_nzb(["x"]) == {"x": False}
    assert debrid.calls == []


@pytest.mark.parametrize("service", USENET)
def test_nzb_that_is_not_ready_leaves_nothing_behind(debrid, fake, service):
    mine = debrid.add_nzb(service, "https://indexador.example.test/meu.nzb")
    error = failure(lambda: client(service, fake).resolve_nzb(NZB_MISSING))
    assert (error.code, error.status) == ("not_cached", 404)
    assert list(debrid.usenet[service]) == [mine]


@pytest.mark.parametrize("service", USENET)
@pytest.mark.parametrize("files", [[("Lua/leia.txt", 10)], [("Lua/a.nfo", 1)] * 2])
def test_nzb_without_video_is_removed(debrid, fake, service, files):
    debrid.nzb_files = files
    error = failure(lambda: client(service, fake).resolve_nzb(NZB_READY))
    assert error.code == "no_video"
    assert debrid.usenet[service] == {}


@pytest.mark.parametrize("service", USENET)
def test_cancelled_nzb_cleans_the_account(debrid, fake, service):
    resolver = client(service, fake)
    budget = resolver.budget(25, lambda: CREATE[service] in debrid.routes())
    error = failure(lambda: resolver.resolve_nzb(NZB_READY, budget=budget))
    assert error.code == "cancelled"
    assert debrid.usenet[service] == {}


@pytest.mark.parametrize("service", USENET)
@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ((401, {}, {}), {"torbox": "unavailable"}),
        ((429, {"Retry-After": "7"}, {}), "rate_limited"),
        ((500, {}, b"<html>"), "unavailable"),
        ((200, {}, b"{"), "unavailable"),
        ((200, {}, {"success": True, "status": "success"}), "unavailable"),
    ],
)
def test_bad_answers_when_creating(debrid, fake, service, answer, code):
    debrid.faults[CREATE[service]] = answer
    error = failure(lambda: client(service, fake).resolve_nzb(NZB_READY))
    expected = code if isinstance(code, str) else code.get(service, "unavailable")
    assert error.code == expected
    assert error.retry_after == (7 if expected == "rate_limited" else 0)
    assert debrid.usenet[service] == {}


def test_huge_answer_is_a_service_failure(debrid, fake, monkeypatch):
    monkeypatch.setattr(addon_debrid, "RESPONSE_BYTES", 10)
    error = failure(lambda: client("torbox", fake).resolve_nzb(NZB_READY))
    assert error.code == "unavailable"


def test_silent_service_ends_at_the_deadline(debrid, monkeypatch):
    monkeypatch.setattr(addon_debrid, "REQUEST_SECONDS", 0.2)
    debrid.faults[CREATE["torbox"]] = (0, {}, b"")
    began = time.monotonic()
    resolver = addon_debrid.TorBox(KEYS["torbox"])
    assert failure(lambda: resolver.resolve_nzb(NZB_READY)).code == "unavailable"
    assert time.monotonic() - began < 5


def test_torbox_add_without_an_answer_is_found_and_removed(debrid, fake):
    mine = debrid.add_nzb("torbox", "https://indexador.example.test/meu.nzb")
    real = debrid.torbox

    def torbox(route, data):
        answer = real(route, data)
        return (500, {}, b"") if "create" in route else answer

    debrid.torbox = torbox
    error = failure(lambda: client("torbox", fake).resolve_nzb(NZB_READY))
    assert error.code == "unavailable"
    assert list(debrid.usenet["torbox"]) == [mine]


def test_torbox_limits_its_own_nzb_requests(debrid, fake):
    resolver = client("torbox", fake)
    for number in range(50):
        failure(lambda n=number: resolver.resolve_nzb(f"{NZB_MISSING}&n={n}"))
        fake.sleep(1)
    asked = len(debrid.routes(CREATE["torbox"]))
    error = failure(lambda: resolver.resolve_nzb(NZB_MISSING))
    assert (asked, error.code) == (50, "rate_limited")
    assert len(debrid.routes(CREATE["torbox"])) == asked


def test_torbox_says_what_is_ready_but_never_no(debrid, fake):
    ready, missing = nzb_key(NZB_READY), nzb_key(NZB_MISSING)
    resolver = client("torbox", fake)
    assert resolver.available_nzb([ready, missing]) == {ready: True, missing: None}
    # Pedir e ouvir "não está em cache" é o que corrige.
    failure(lambda: resolver.resolve_nzb(NZB_MISSING))
    assert resolver.available_nzb([missing]) == {missing: False}


def test_premiumize_does_not_inform_and_is_not_asked(debrid, fake):
    assert client("premiumize", fake).available_nzb(["k"]) == {"k": None}
    assert debrid.calls == []


def test_premiumize_single_file_is_read_and_removed_by_its_id(debrid, fake):
    debrid.nzb_files = [("Lua/lua.mp4", 500)]
    resolver = client("premiumize", fake)
    assert resolver.resolve_nzb(NZB_READY).filename == "lua.mp4"
    debrid.nzb_files = [("Sol/leia.txt", 5)]
    debrid.nzb_cached.add(NZB_MISSING)
    failure(lambda: resolver.resolve_nzb(NZB_MISSING))
    removed = [(path, data["id"]) for path, data in debrid.calls if "delete" in path]
    assert removed == [
        ("premiumize/transfer/delete", "102"),
        ("premiumize/item/delete", "arquivo-102"),
    ]


def test_premiumize_never_plays_or_removes_another_folder(debrid, fake):
    """A pasta indicada pode ser a do usuário: só vale a da transferência."""
    debrid.folder_name = "Meus vídeos"
    error = failure(lambda: client("premiumize", fake).resolve_nzb(NZB_READY))
    assert error.code == "unavailable"
    assert not [path for path in debrid.routes() if path.endswith("folder/delete")]
    assert debrid.usenet["premiumize"] == {}


def test_premiumize_memory_is_bounded(debrid, fake, monkeypatch):
    monkeypatch.setattr(addon_debrid, "CACHE_ENTRIES", 1)
    debrid.nzb_cached.add(NZB_MISSING)
    resolver = client("premiumize", fake)
    resolver.resolve_nzb(NZB_READY)
    resolver.resolve_nzb(NZB_MISSING)
    assert list(resolver._transfers) == [nzb_key(NZB_MISSING)]


# -- contas e lista de streams --------------------------------------------------------------


def aggregator(tmp_path: Path, accounts: DebridDesk | None, **options: Any):
    documents = {
        "manifest.json": {
            "id": "org.invalid.usenet",
            "version": "1.0.0",
            "name": "Usenet",
            "resources": ["stream"],
            "types": ["movie"],
            "catalogs": [],
        },
        "stream/movie/tt1234567.json": {
            "streams": [
                {"externalUrl": "https://loja.example.test/lua", "name": "Loja"},
                {"nzbUrl": NZB_MISSING, "name": "Sol"},
                {"nzbUrl": NZB_READY, "name": "Lua"},
                {"nzbUrl": "http://10.0.0.1/x.nzb", "name": "Interno"},
            ]
        },
    }

    def fetch(url, **_options):
        path = url.removeprefix("https://addon.example.test/")
        return json.dumps(documents[path]).encode(), 0

    registry = AddonRegistry(tmp_path, fetch=fetch)
    registry.install("https://addon.example.test/manifest.json")
    options.setdefault("stream_guard", lambda url: "10.0.0.1" not in url)
    return addon_hub.AddonHub(registry, fetch=fetch, debrid=accounts, **options)


def listed(hub: addon_hub.AddonHub) -> dict[str, dict[str, Any]]:
    streams = hub.streams("movie", "tt1234567")["streams"]
    hub.close()
    # Nenhum aparelho recebe o endereço do indexador, e nada promete tocar.
    assert NZB_KEY not in json.dumps(streams)
    assert not any(item["playable"] or item.get("url") for item in streams)
    return {item["name"]: item for item in streams}


def test_offers_say_who_delivers(debrid, fake, tmp_path):
    hub = aggregator(tmp_path, public_desk(fake, "realdebrid", "torbox"))
    streams = listed(hub)
    assert list(streams) == ["Lua", "Sol", "Loja", "Interno"]
    torbox = {"service": "torbox", "name": "TorBox"}
    assert streams["Lua"]["resolver"] == {**torbox, "cached": True}
    assert streams["Sol"]["resolver"] == {**torbox, "cached": None}
    assert "TorBox" in streams["Lua"]["reason"]
    assert "rede interna" in streams["Interno"]["reason"]
    assert "nzb_id" not in streams["Interno"]


def test_reason_without_a_usable_account(debrid, fake, tmp_path):
    lua = listed(aggregator(tmp_path / "a", None))["Lua"]
    assert "conta debrid que aceite Usenet" in lua["reason"]
    accounts = public_desk(fake, "realdebrid", "alldebrid")
    lua = listed(aggregator(tmp_path / "b", accounts))["Lua"]
    assert lua["reason"] == "Real-Debrid, AllDebrid: não aceita Usenet"
    assert "resolver" not in lua
    assert debrid.calls == []


def test_reason_when_every_account_said_no(debrid, fake, tmp_path):
    accounts = public_desk(fake, "torbox")
    failure(lambda: accounts.resolve_nzb(NZB_MISSING))
    sol = listed(aggregator(tmp_path, accounts))["Sol"]
    assert "não está em cache" in sol["reason"] and "resolver" not in sol


def test_listing_without_the_new_kinds_asks_nobody(debrid, fake):
    def forbidden() -> str:
        raise AssertionError("o motor não devia ser consultado")

    resolvers = addon_resolvers.Resolvers(
        AceEngine(forbidden), public_desk(fake, "torbox")
    )
    resolvers.offers([{"kind": "url"}], lambda _url: True, "")
    assert debrid.calls == []


def test_desk_falls_to_the_account_that_accepts(debrid, fake):
    accounts = public_desk(fake, "realdebrid", "torbox")
    assert accounts.resolve_nzb(NZB_READY)["service"] == "torbox"
    # O erro útil vence o "não aceita".
    assert failure(lambda: accounts.resolve_nzb(NZB_MISSING)).code == "not_cached"
    only = public_desk(fake, "alldebrid")
    assert failure(lambda: only.resolve_nzb(NZB_READY)).code == "no_usenet"
    none = public_desk(fake)
    assert failure(lambda: none.resolve_nzb(NZB_READY)).code == "not_configured"


def test_private_address_is_refused_when_resolving(debrid, fake):
    accounts = desk(fake, "torbox")
    error = failure(lambda: accounts.resolve_nzb("http://10.0.0.1/x.nzb"))
    assert error.code == "unavailable" and debrid.calls == []


# -- rota ------------------------------------------------------------------------------------


def test_resolution_by_id(debrid, fake, tmp_path):
    hub = aggregator(tmp_path, public_desk(fake, "torbox"))
    lua = listed(hub)["Lua"]
    body = {"kind": "nzb", "id": lua["nzb_id"], "filename": "lua.mp4"}
    status, answer = addon_resolvers.handle_post(hub.resolvers, RESOLVE_PATH, body)
    assert (status, answer["url"]) == (200, debrid.link("lua.mp4"))
    # NZB fora do cache falha como NZB: nenhum outro caminho é tentado.
    sol = hub.resolvers._remember(NZB_MISSING)
    known = len(debrid.calls)
    status, answer = addon_resolvers.handle_post(
        hub.resolvers, RESOLVE_PATH, {"kind": "nzb", "id": sol}
    )
    assert (status, answer["code"]) == (404, "not_cached")
    assert all("/usenet/" in path for path in debrid.routes()[known:])


@pytest.mark.parametrize("item", ["desconhecido", None, 3, []])
def test_unknown_id(item):
    resolvers = addon_resolvers.Resolvers(None, None)
    status, answer = addon_resolvers.handle_post(
        resolvers, RESOLVE_PATH, {"kind": "nzb", "id": item}
    )
    assert (status, answer["code"]) == (410, "unknown_source")


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "outro", "id": "x"},
        {"kind": None},
        {"kind": []},
        {"kind": "acestream", "id": "x"},
        {"kind": "acestream", "id": 3},
        {"kind": "nzb", "id": "x", "filename": 3},
    ],
)
def test_bad_request(body):
    resolvers = addon_resolvers.Resolvers(None, None)
    status, answer = addon_resolvers.handle_post(resolvers, RESOLVE_PATH, body)
    assert (status, answer["code"]) == (400, "bad_request")


def test_remembered_addresses_are_bounded(monkeypatch):
    monkeypatch.setattr(addon_resolvers, "MAX_NZB", 1)
    resolvers = addon_resolvers.Resolvers(None, None)
    resolvers._remember(NZB_READY)
    resolvers._remember(NZB_MISSING)
    assert list(resolvers._nzb.values()) == [NZB_MISSING]


def test_indexer_key_does_not_leak(server, debrid, monkeypatch, capfd):
    import control_room_server as crs

    port, known = server
    define(port, "torbox")
    hub = crs._addon_hub()
    monkeypatch.setattr(hub.resolvers.desk, "_guard", lambda _url: True)
    ready = hub.resolvers._remember(NZB_READY)
    missing = hub.resolvers._remember(NZB_MISSING)
    seen = []
    for item, expected in ((ready, 200), (missing, 404)):
        body = {"kind": "nzb", "id": item}
        status, answer = call(port, RESOLVE_PATH, body, token=True)
        assert status == expected
        seen.append(json.dumps(answer))
    # O link do serviço entra na lista da sonda e do proxy, como no torrent.
    assert known == [debrid.link("lua.mkv")]
    log = "".join(capfd.readouterr())
    assert '"event": "access"' in log
    for text in (*seen, log):
        assert NZB_KEY not in text and KEYS["torbox"] not in text


def test_torrent_request_is_unchanged(debrid, fake):
    resolvers = addon_resolvers.Resolvers(None, desk(fake, "torbox"))
    body = {"info_hash": READY, "file_idx": 3}
    status, answer = addon_resolvers.handle_post(resolvers, RESOLVE_PATH, body)
    assert (status, answer["service"]) == (200, "torbox")
