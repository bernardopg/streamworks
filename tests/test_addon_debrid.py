"""Resolvedores debrid (``addon_debrid``) contra quatro APIs sintéticas (ADD-07)."""

from __future__ import annotations

import base64
import email.utils
import http.client
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import addon_debrid
import addon_fetch
import addon_hub
import control_room_server as crs
import device_tokens
import iptv_diagnostics
import pytest
import secret_store
from addon_debrid import Budget, DebridClient, DebridDesk, DebridError, File, pick
from addon_registry import AddonRegistry
from support.debrid_server import (
    KEYS,
    MISSING,
    READY,
    Debrid,
    FakeTime,
    debrid_server,
)
from test_catalog_contracts import request, server_for
from test_control_room_http_contracts import Store

SERVICES = list(KEYS)
KINDS = {kind.service: kind for kind in addon_debrid.SERVICES}
#: Rota que cada serviço chama para acrescentar o título, e a de listar.
ADD = {
    "realdebrid": "realdebrid/torrents/addMagnet",
    "alldebrid": "alldebrid/v4/magnet/upload",
    "torbox": "torbox/torrents/createtorrent",
}
ACCOUNT = {
    "realdebrid": "realdebrid/user",
    "alldebrid": "alldebrid/v4/user",
    "premiumize": "premiumize/account/info",
    "torbox": "torbox/user/me",
}


@pytest.fixture
def debrid(monkeypatch: pytest.MonkeyPatch) -> Iterator[Debrid]:
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    for kind in addon_debrid.SERVICES:
        monkeypatch.delenv(kind.secret, raising=False)
    with debrid_server() as running:
        monkeypatch.setenv(addon_debrid.ENV_ORIGIN, running.origin)
        yield running


@pytest.fixture
def fake() -> FakeTime:
    return FakeTime()


def client(service: str, fake: FakeTime, key: str | None = None) -> DebridClient:
    return KINDS[service](
        KEYS[service] if key is None else key, clock=fake.clock, sleep=fake.sleep
    )


def desk(fake: FakeTime, *services: str) -> DebridDesk:
    keys = {KINDS[name].secret: KEYS[name] for name in services}
    return DebridDesk(
        lambda secret: keys.get(secret, ""), clock=fake.clock, sleep=fake.sleep
    )


def failure(run: Callable[[], object]) -> DebridError:
    with pytest.raises(DebridError) as caught:
        run()
    text = str(caught.value)
    assert not any(key in text for key in KEYS.values())
    assert "http" not in text
    return caught.value


# -- o caminho bom ---------------------------------------------------------------


@pytest.mark.parametrize("service", SERVICES)
def test_cached_title_becomes_a_link_of_the_requested_file(debrid, fake, service):
    link = client(service, fake).resolve(READY, 3)
    assert link.url == debrid.link("lua.mp4")
    assert (link.filename, link.size) == ("lua.mp4", 500_000)


@pytest.mark.parametrize("service", SERVICES)
def test_without_index_the_largest_video_is_chosen(debrid, fake, service):
    assert client(service, fake).resolve(READY, None).filename == "lua.mkv"


@pytest.mark.parametrize("service", ["realdebrid", "alldebrid", "torbox"])
def test_second_request_reuses_what_is_already_in_the_account(debrid, fake, service):
    resolver = client(service, fake)
    first = resolver.resolve(READY, 3)
    assert resolver.resolve(READY, 3) == first
    assert debrid.routes(ADD[service]) == [ADD[service]]
    assert len(debrid.accounts[service]) == 1


def test_premiumize_leaves_nothing_in_the_account(debrid, fake):
    client("premiumize", fake).resolve(READY, 3)
    assert debrid.routes() == [
        "premiumize/cache/check",
        "premiumize/transfer/directdl",
    ]


# -- fora do cache, sem vídeo e limpeza ---------------------------------------------


@pytest.mark.parametrize("service", SERVICES)
def test_uncached_title_fails_and_leaves_nothing_behind(debrid, fake, service):
    error = failure(lambda: client(service, fake).resolve(MISSING, 3))
    assert (error.code, error.status) == ("not_cached", 404)
    assert debrid.accounts[service] == {}


@pytest.mark.parametrize("service", SERVICES)
def test_torrent_without_video_is_removed(debrid, fake, service):
    debrid.files[READY] = [("Lua/leia.txt", 10)]
    error = failure(lambda: client(service, fake).resolve(READY, None))
    assert (error.code, error.status) == ("no_video", 422)
    assert str(error).startswith(KINDS[service].name)
    assert debrid.accounts[service] == {}


def test_what_the_user_already_had_is_never_removed(debrid, fake):
    mine = debrid.add("alldebrid", MISSING)
    failure(lambda: client("alldebrid", fake).resolve(MISSING, 3))
    assert list(debrid.accounts["alldebrid"]) == [mine]
    mine = debrid.add("realdebrid", MISSING, status="downloading")
    failure(lambda: client("realdebrid", fake).resolve(MISSING, 3))
    assert list(debrid.accounts["realdebrid"]) == [mine]


@pytest.mark.parametrize("service", ["realdebrid", "alldebrid"])
def test_add_without_an_answer_is_found_and_removed(debrid, fake, service):
    """O serviço criou o torrent e a resposta se perdeu no caminho."""
    kept = debrid.add(service, MISSING, status="downloading")
    original = getattr(debrid, service)

    def lossy(route, data):
        answer = original(route, data)
        if f"{service}/{route}" == ADD[service]:
            return 502, {}, b"<html>"
        return answer

    setattr(debrid, service, lossy)
    error = failure(lambda: client(service, fake).resolve(READY, 3))
    assert error.code == "unavailable"
    assert list(debrid.accounts[service]) == [kept]


def test_removal_that_failed_is_tried_again_on_the_next_request(debrid, fake):
    resolver = client("alldebrid", fake)
    debrid.faults["alldebrid/v4/magnet/delete"] = [(500, {}, {})]
    failure(lambda: resolver.resolve(MISSING, 3))
    assert len(debrid.accounts["alldebrid"]) == 1
    resolver.resolve(READY, 3)
    left = [row["hash"] for row in debrid.accounts["alldebrid"].values()]
    assert left == [READY]


def test_list_of_pending_removals_is_bounded(debrid, fake, monkeypatch):
    monkeypatch.setattr(addon_debrid, "BATCH", 2)
    resolver = client("realdebrid", fake)
    for item in ("1", "2", "3"):
        resolver._discard(item)
    assert list(resolver._orphans) == ["2", "3"]


@pytest.mark.parametrize("service", ["realdebrid", "alldebrid", "torbox"])
def test_cancelled_request_cleans_the_account(debrid, fake, service):
    resolver = client(service, fake)
    budget = resolver.budget(25, lambda: ADD[service] in debrid.routes())
    error = failure(lambda: resolver.resolve(READY, 3, budget=budget))
    assert error.code == "cancelled"
    assert debrid.accounts[service] == {}


# -- erros estáveis -------------------------------------------------------------------


@pytest.mark.parametrize("service", SERVICES)
def test_wrong_key_has_a_stable_code(debrid, fake, service):
    resolver = client(service, fake, key="chave-trocada")
    for run in (lambda: resolver.resolve(READY, 3), resolver.account):
        error = failure(run)
        assert error.code == "invalid_key"
        assert error.status != 401
        assert "chave-trocada" not in str(error)


@pytest.mark.parametrize("service", SERVICES)
def test_account_check_reads_the_subscription(debrid, fake, service):
    assert client(service, fake).account() > 1_900_000_000
    debrid.premium = False
    assert failure(client(service, fake).account).code == "expired"


EXPIRED = {
    "realdebrid": (403, {}, {"error": "permission_denied", "error_code": 9}),
    "alldebrid": (
        200,
        {},
        {"status": "error", "error": {"code": "MAGNET_MUST_BE_PREMIUM"}},
    ),
    "torbox": (403, {}, {"success": False, "error": "PLAN_RESTRICTED_FEATURE"}),
}


@pytest.mark.parametrize("service", list(EXPIRED))
def test_expired_account_is_told_apart_when_resolving(debrid, fake, service):
    debrid.premium = False
    debrid.faults[ADD[service]] = EXPIRED[service]
    assert failure(lambda: client(service, fake).resolve(READY, 3)).code == "expired"


def test_blocked_account_in_good_standing_stays_refused(debrid, fake):
    debrid.faults[ADD["realdebrid"]] = EXPIRED["realdebrid"]
    error = failure(lambda: client("realdebrid", fake).resolve(READY, 3))
    assert error.code == "refused"


def test_refused_magnet_inside_a_successful_envelope(debrid, fake):
    magnet = {"magnet": "x", "error": {"code": "MAGNET_TOO_MANY_ACTIVE"}}
    debrid.faults[ADD["alldebrid"]] = (
        200,
        {},
        {"status": "success", "data": {"magnets": [magnet]}},
    )
    error = failure(lambda: client("alldebrid", fake).resolve(READY, 3))
    assert error.code == "rate_limited"


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("Account not premium.", "expired"),
        ("Fair use limit reached!", "rate_limited"),
        ("Not cached", "not_cached"),
        ("Falha nova", "unavailable"),
    ],
)
def test_premiumize_errors_come_from_the_text(debrid, fake, message, code):
    debrid.faults["premiumize/transfer/directdl"] = (
        200,
        {},
        {"status": "error", "message": message},
    )
    assert failure(lambda: client("premiumize", fake).resolve(READY, 3)).code == code


@pytest.mark.parametrize("service", SERVICES)
@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "invalid_key"), (402, "expired"), (403, "refused"), (500, "unavailable")],
)
def test_status_without_a_readable_body(debrid, fake, service, status, code):
    """Só a Real-Debrid deixa o corpo vazio decidir pelo status."""
    debrid.faults[ACCOUNT[service]] = (status, {}, b"")
    expected = code if service == "realdebrid" else "unavailable"
    assert failure(client(service, fake).account).code == expected


@pytest.mark.parametrize("service", SERVICES)
@pytest.mark.parametrize(
    "body",
    [
        b"{",
        b"[" * 5000 + b"]" * 5000,
        b" " * (1 << 16),
        b"[1]",
        b'"x"',
        b'{"error":[]}',
    ],
    ids=["cortado", "profundo", "enorme", "lista", "texto", "tipo-trocado"],
)
def test_bad_answers_are_a_service_failure(debrid, fake, service, body, monkeypatch):
    monkeypatch.setattr(addon_debrid, "RESPONSE_BYTES", 1 << 15)
    debrid.faults[ACCOUNT[service]] = (200, {}, body)
    code = failure(client(service, fake).account).code
    # A lista e o texto da Real-Debrid não têm a assinatura: conta sem ela.
    assert code in {"unavailable", "expired"}
    if service != "realdebrid":
        assert code == "unavailable"


@pytest.mark.parametrize("service", SERVICES)
def test_redirect_is_not_followed_with_the_key(debrid, fake, service):
    debrid.faults[ACCOUNT[service]] = (
        302,
        {"Location": f"{debrid.origin}/{ACCOUNT[service]}?desvio=1"},
        b"",
    )
    assert failure(client(service, fake).account).code == "unavailable"
    assert debrid.routes() == [ACCOUNT[service]]


def test_silent_service_ends_at_the_deadline(debrid, monkeypatch):
    monkeypatch.setattr(addon_debrid, "REQUEST_SECONDS", 0.2)
    debrid.faults["torbox/user/me"] = (0, {}, b"")
    started = time.monotonic()
    resolver = KINDS["torbox"](KEYS["torbox"])
    assert failure(resolver.account).code == "unavailable"
    assert time.monotonic() - started < 3


def test_service_that_is_down(debrid, fake, monkeypatch):
    monkeypatch.setenv(addon_debrid.ENV_ORIGIN, "http://127.0.0.1:9")
    for service in SERVICES:
        error = failure(lambda name=service: client(name, fake).resolve(READY, 3))
        assert (error.code, error.status) == ("unavailable", 502)


# -- limite de taxa ----------------------------------------------------------------------


@pytest.mark.parametrize("service", SERVICES)
def test_retry_after_silences_the_client_until_it_expires(debrid, fake, service):
    route = ACCOUNT[service]
    debrid.faults[route] = [(429, {"Retry-After": "120"}, {})]
    resolver = client(service, fake)
    error = failure(resolver.account)
    assert (error.code, error.status, error.retry_after) == ("rate_limited", 429, 120)
    # Dentro da pausa nem chega ao serviço.
    assert failure(resolver.account).retry_after == 120
    assert debrid.routes() == [route]
    fake.now += 121
    assert resolver.account() > 0


def test_throttle_by_503(debrid, fake):
    """503 é limite na AllDebrid; nos outros, só com ``Retry-After``."""
    debrid.faults["alldebrid/v4/user"] = (503, {}, b"")
    error = failure(client("alldebrid", fake).account)
    assert error.retry_after == addon_debrid.DEFAULT_PAUSE
    debrid.faults["torbox/user/me"] = [
        (503, {}, b""),
        (503, {"Retry-After": "7"}, b""),
    ]
    resolver = client("torbox", fake)
    assert failure(resolver.account).code == "unavailable"
    assert failure(resolver.account).retry_after == 7


def test_retry_after_forms():
    later = email.utils.formatdate(time.time() + 90, usegmt=True)
    assert 85 < addon_debrid._retry_after(later) <= 90
    assert addon_debrid._retry_after("lixo") == addon_debrid.DEFAULT_PAUSE
    assert addon_debrid._retry_after("0") == 1
    assert addon_debrid._retry_after("99999999") == addon_debrid.MAX_PAUSE


def test_own_rate_limit_waits_or_gives_up(fake):
    limit = addon_debrid.RateLimit((2, 1.0), (3, 60.0))
    budget = Budget(5, name="X", clock=fake.clock, sleep=fake.sleep)
    start = fake.now
    for _ in range(3):
        limit.acquire(budget)
    # O terceiro esperou a janela de um segundo.
    assert fake.now - start == pytest.approx(1.0)
    error = failure(lambda: limit.acquire(budget))
    assert error.code == "rate_limited" and error.retry_after == 59
    assert fake.now - start == pytest.approx(1.0)


def test_budget_ends():
    fake = FakeTime()
    budget = Budget(1, name="X", clock=fake.clock, sleep=fake.sleep)
    error = failure(lambda: budget.pause(5))
    assert str(error).startswith("X: ") and error.code == "unavailable"


# -- disponibilidade ---------------------------------------------------------------------


@pytest.mark.parametrize("service", ["realdebrid", "alldebrid"])
def test_service_without_a_cache_check_says_unknown(debrid, fake, service):
    resolver = client(service, fake)
    unknown = {READY: None, MISSING: None}
    assert resolver.available([READY, MISSING]) == unknown
    failure(lambda: resolver.resolve(MISSING, 3))
    resolver.resolve(READY, 3)
    # Nem depois de resolver: o resultado de um pedido não vira consulta.
    assert resolver.available([READY, MISSING]) == unknown
    assert debrid.routes()


@pytest.mark.parametrize("service", ["premiumize", "torbox"])
def test_availability_is_cached_for_a_short_time(debrid, fake, service):
    resolver = client(service, fake)
    expected = {READY: True, MISSING: False}
    assert resolver.available([READY, MISSING]) == expected
    assert resolver.available([READY, MISSING]) == expected
    assert len(debrid.calls) == 1
    fake.now += addon_debrid.CACHE_SECONDS + 1
    debrid.cached.clear()
    assert resolver.available([READY]) == {READY: False}


def test_availability_cache_is_bounded(fake, monkeypatch):
    monkeypatch.setattr(addon_debrid, "CACHE_ENTRIES", 2)
    known = addon_debrid.Availability(fake.clock)
    for info_hash in ("1", "2", "3"):
        known.put(info_hash, True)
    assert [known.get(item) for item in "123"] == [None, True, True]


def test_availability_is_asked_in_batches(debrid, fake, monkeypatch):
    monkeypatch.setattr(addon_debrid, "BATCH", 1)
    found = client("premiumize", fake).available([READY, MISSING])
    assert found == {READY: True, MISSING: False}
    assert len(debrid.calls) == 2


@pytest.mark.parametrize("answer", [[], None, ["sim"], [True, True]])
def test_premiumize_answer_that_does_not_match_is_unknown(debrid, fake, answer):
    debrid.faults["premiumize/cache/check"] = (
        200,
        {},
        {"status": "success", "response": answer},
    )
    resolver = client("premiumize", fake)
    assert resolver.available([READY]) == {READY: None}
    # Sem saber, o erro é do serviço: "fora do cache" seria inventado.
    assert failure(lambda: resolver.resolve(READY, 3)).code == "unavailable"


@pytest.mark.parametrize(
    ("data", "expected"), [("x", None), (None, False), ([{"hash": READY}], True)]
)
def test_torbox_cache_answer(debrid, fake, data, expected):
    debrid.faults["torbox/torrents/checkcached"] = (
        200,
        {},
        {"success": True, "data": data},
    )
    assert client("torbox", fake).available([READY]) == {READY: expected}


def test_miss_when_resolving_corrects_the_availability(debrid, fake):
    resolver = client("torbox", fake)
    resolver.known.put(MISSING, True)
    failure(lambda: resolver.resolve(MISSING, 3))
    assert resolver.available([MISSING]) == {MISSING: False}


# -- particularidades de cada serviço -------------------------------------------------------


def rd_info(status: str, **extra: Any) -> tuple[int, dict[str, str], Any]:
    return 200, {}, {"id": "101", "hash": READY, "status": status, **extra}


def test_realdebrid_waits_for_the_metadata(debrid, fake):
    route = "realdebrid/torrents/info/101"
    debrid.faults[route] = [rd_info("magnet_conversion"), None]
    assert client("realdebrid", fake).resolve(READY, 3).filename == "lua.mp4"
    # Só o arquivo pedido é selecionado, com o id do serviço (a partir de 1).
    assert ("realdebrid/torrents/selectFiles/101", {"files": "4"}) in debrid.calls


def test_realdebrid_magnet_that_never_converts(debrid, fake):
    debrid.faults["realdebrid/torrents/info/101"] = rd_info("magnet_conversion")
    start = fake.now
    error = failure(lambda: client("realdebrid", fake).resolve(READY, 3))
    assert error.code == "not_cached"
    assert fake.now - start < addon_debrid.RESOLVE_SECONDS
    assert debrid.accounts["realdebrid"] == {}


def test_realdebrid_magnet_ready_without_selection(debrid, fake):
    files = [{"id": 1, "path": "/lua.mp4", "bytes": 5, "selected": 1}]
    debrid.faults["realdebrid/torrents/info/101"] = rd_info(
        "downloaded", files=files, links=["https://hoster.example.test/d/lua.mp4"]
    )
    assert client("realdebrid", fake).resolve(READY, 0).filename == "lua.mp4"
    assert "realdebrid/torrents/selectFiles/101" not in debrid.routes()


def test_realdebrid_torrent_with_another_selection_is_asked_again(debrid, fake):
    mine = debrid.add("realdebrid", READY, status="downloaded", selected={2})
    assert client("realdebrid", fake).resolve(READY, 3).filename == "lua.mp4"
    assert len(debrid.accounts["realdebrid"]) == 2
    assert mine in debrid.accounts["realdebrid"]


def test_realdebrid_packed_selection_does_not_play(debrid, fake):
    debrid.add("realdebrid", READY, status="downloaded", selected={3, 4}, links=["x"])
    # O pacote é ignorado, e o pedido novo traz só o arquivo.
    assert client("realdebrid", fake).resolve(READY, 3).filename == "lua.mp4"


def test_realdebrid_failure_on_the_link_of_an_existing_torrent(debrid, fake):
    debrid.add("realdebrid", READY, status="downloaded", selected={4})
    debrid.faults["realdebrid/unrestrict/link"] = (
        503,
        {},
        {"error": "service_unavailable", "error_code": 25},
    )
    error = failure(lambda: client("realdebrid", fake).resolve(READY, 3))
    assert error.code == "unavailable"
    assert len(debrid.accounts["realdebrid"]) == 1


@pytest.mark.parametrize("service", ["realdebrid", "alldebrid", "torbox"])
def test_add_without_an_id(debrid, fake, service):
    envelope = {"status": "success", "success": True, "data": {"magnets": []}}
    debrid.faults[ADD[service]] = (200, {}, envelope)
    assert failure(lambda: client(service, fake).resolve(READY, 3)).code == (
        "unavailable"
    )


def delayed(status: int, **extra: Any) -> tuple[int, dict[str, str], Any]:
    return 200, {}, {"status": "success", "data": {"status": status, **extra}}


def test_alldebrid_delayed_link(debrid, fake):
    debrid.faults["alldebrid/v4/link/unlock"] = delayed(0, delayed=7)
    debrid.faults["alldebrid/v4/link/delayed"] = [
        delayed(1),
        delayed(2, link=debrid.link("lua.mp4")),
    ]
    start = fake.now
    link = client("alldebrid", fake).resolve(READY, 3)
    assert link.url == debrid.link("lua.mp4")
    assert fake.now - start == pytest.approx(2 * addon_debrid.DELAYED_POLL_SECONDS)
    assert debrid.calls[-1] == ("alldebrid/v4/link/delayed", {"id": "7"})


def test_alldebrid_delayed_link_that_fails(debrid, fake):
    debrid.faults["alldebrid/v4/link/unlock"] = delayed(0, delayed=7)
    debrid.faults["alldebrid/v4/link/delayed"] = delayed(3)
    error = failure(lambda: client("alldebrid", fake).resolve(READY, 3))
    assert error.code == "unavailable"
    assert debrid.accounts["alldebrid"] == {}


def test_alldebrid_without_files_is_a_broken_answer(debrid, fake):
    debrid.faults["alldebrid/v4/magnet/files"] = delayed(0, magnets=[])
    error = failure(lambda: client("alldebrid", fake).resolve(READY, 3))
    assert error.code == "unavailable" and str(error).startswith("AllDebrid: ")


def test_torbox_waits_for_the_files_of_a_new_torrent(debrid, fake):
    empty = (200, {}, {"success": True, "data": {"files": []}})
    debrid.faults["torbox/torrents/mylist"] = [None, empty, None]
    assert client("torbox", fake).resolve(READY, 3).filename == "lua.mp4"
    debrid.accounts["torbox"].clear()
    debrid.faults["torbox/torrents/mylist"] = [None, *[empty] * 20]
    error = failure(lambda: client("torbox", fake).resolve(READY, 3))
    assert error.code == "unavailable"


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "https://[",
        "https://cdn.example.test/a\nb",
        "http://cdn.example.test/lua.mp4",
        "ftp://cdn.example.test/lua.mp4",
        f"https://cdn.example.test/lua.mp4?apikey={KEYS['torbox']}",
        "https://10.0.0.1/lua.mp4",
    ],
)
def test_link_that_cannot_be_handed_to_the_player(debrid, fake, url):
    debrid.faults["torbox/torrents/requestdl"] = (
        200,
        {},
        {"success": True, "data": url},
    )
    error = failure(lambda: client("torbox", fake).resolve(READY, 3))
    assert error.code == "unavailable"
    assert debrid.accounts["torbox"] == {}


def test_public_https_link_is_accepted(debrid, fake):
    resolver = client("torbox", fake)
    resolver._guard = lambda url: url.startswith("https://cdn.example.test/")
    url = "https://cdn.example.test/lua.mp4?assinatura=1"
    assert resolver._playable(url) == url


# -- escolha do arquivo ----------------------------------------------------------------------


def files(*paths: str) -> list[File]:
    return [File(n, path, 100 - n) for n, path in enumerate(paths)]


@pytest.mark.parametrize(
    ("listed", "index", "name", "expected"),
    [
        (files("s/e1.mkv", "s/e2.mkv"), 1, "", 1),
        # Outra ordem que a do torrent: o nome dado pelo addon vence o índice.
        (files("s/e1.mkv", "s/e2.mkv"), 0, "E2.mkv", 1),
        (files("a/x.mkv", "b/x.mkv"), 1, "x.mkv", 1),
        (files("a/x.mkv", "b/x.mkv"), None, "x.mkv", 0),
        (files("capa.jpg", "x.mkv"), 0, "", 1),
        (files("e1.mkv", "e2.mkv"), None, "outro.mkv", 0),
    ],
)
def test_pick(listed, index, name, expected):
    assert pick(listed, index, name).id == expected


def test_pick_without_an_answer():
    assert failure(lambda: pick(files("e1.mkv"), 1)).code == "no_video"
    assert failure(lambda: pick(files("leia.txt"), None)).code == "no_video"
    assert failure(lambda: pick([], None)).code == "unavailable"


def test_hash_forms():
    raw = bytes(range(20))
    assert addon_debrid.normal_hash(base64.b32encode(raw).decode()) == raw.hex()
    assert addon_debrid.normal_hash(" " + "AB" * 20) == "ab" * 20
    assert [addon_debrid.normal_hash(bad) for bad in ("x", None, 7)] == [""] * 3


def test_dates():
    assert addon_debrid._epoch("2026-01-01T00:00:00Z") == 1_767_225_600
    assert [addon_debrid._epoch(bad) for bad in ("lixo", None, [], "12")] == [
        0,
        0,
        0,
        12,
    ]


# -- várias contas ------------------------------------------------------------------------------


def test_desk_prefers_who_said_it_is_cached(debrid, fake):
    accounts = desk(fake, *SERVICES)
    assert accounts.offers([READY, READY.upper(), "lixo"]) == {
        READY: {"service": "premiumize", "name": "Premiumize", "cached": True},
        READY.upper(): {"service": "premiumize", "name": "Premiumize", "cached": True},
        "lixo": None,
    }
    assert accounts.resolve(READY, 3)["service"] == "premiumize"
    # Só pedindo para saber: a oferta existe, sem o "em cache".
    assert accounts.offers([MISSING])[MISSING] == {
        "service": "realdebrid",
        "name": "Real-Debrid",
        "cached": None,
    }


def test_desk_falls_to_the_next_account(debrid, fake):
    debrid.faults["realdebrid/torrents"] = (500, {}, {})
    found = desk(fake, "realdebrid", "alldebrid").resolve(READY, 3)
    assert found == {
        "ok": True,
        "url": debrid.link("lua.mp4"),
        "filename": "lua.mp4",
        "size": 500_000,
        "service": "alldebrid",
        "name": "AllDebrid",
    }


def test_desk_reports_the_error_the_user_can_fix(debrid, fake):
    keys = {"REALDEBRID_API_KEY": KEYS["realdebrid"], "TORBOX_API_KEY": "errada"}
    accounts = DebridDesk(
        lambda name: keys.get(name, ""), clock=fake.clock, sleep=fake.sleep
    )
    assert failure(lambda: accounts.resolve(MISSING, 3)).code == "invalid_key"
    keys["TORBOX_API_KEY"] = KEYS["torbox"]
    assert failure(lambda: accounts.resolve(MISSING, 3)).code == "not_cached"


def test_desk_stops_when_no_other_account_would_help(debrid, fake):
    debrid.files[READY] = [("leia.txt", 1)]
    accounts = desk(fake, "realdebrid", "alldebrid")
    assert failure(lambda: accounts.resolve(READY, None)).code == "no_video"
    assert not debrid.routes("alldebrid")


def test_total_deadline_covers_every_account(debrid, fake, monkeypatch):
    monkeypatch.setattr(addon_debrid, "TOTAL_SECONDS", 3.0)
    debrid.faults["realdebrid/torrents/info/101"] = rd_info("magnet_conversion")
    accounts = desk(fake, "realdebrid", "alldebrid")
    assert failure(lambda: accounts.resolve(READY, 3)).code == "unavailable"
    assert not debrid.routes("alldebrid")


def test_changing_the_key_drops_the_old_client(debrid, fake):
    keys = {"TORBOX_API_KEY": KEYS["torbox"]}
    accounts = DebridDesk(lambda name: keys.get(name, ""))
    (first,) = accounts.clients()
    assert accounts.clients() == [first]
    keys["TORBOX_API_KEY"] = "outra"
    (second,) = accounts.clients()
    assert second is not first
    keys.clear()
    assert accounts.clients() == [] and accounts._clients == {}
    assert accounts.offers([READY]) == {}
    assert failure(lambda: accounts.resolve(READY, 3)).code == "not_configured"


def test_failed_availability_is_unknown(debrid, fake):
    debrid.faults["torbox/torrents/checkcached"] = (500, {}, {})
    offer = desk(fake, "torbox").offers([READY])[READY]
    assert offer == {"service": "torbox", "name": "TorBox", "cached": None}


def test_same_title_on_two_devices_is_resolved_once(debrid):
    """O segundo espera e reaproveita, em vez de apagar o do primeiro."""
    resolver = KINDS["alldebrid"](KEYS["alldebrid"])
    lock = resolver._locks[int(READY[:2], 16) % addon_debrid._LOCKS]
    lock.acquire()
    found: list[str] = []
    waiting = threading.Thread(
        target=lambda: found.append(resolver.resolve(READY, 3).filename)
    )
    waiting.start()
    waiting.join(0.4)
    assert waiting.is_alive() and not debrid.calls
    lock.release()
    waiting.join(5)
    assert found == ["lua.mp4"]


# -- streams do agregador ---------------------------------------------------------------------------


def aggregator(tmp_path: Path, accounts: DebridDesk | None, motor=None):
    streams = [
        {"infoHash": MISSING, "title": "Lua 4K"},
        {"infoHash": READY, "title": "Lua 720p", "fileIdx": 3},
        {"url": "https://cdn.example.test/lua.mp4", "title": "Lua SD"},
        {"externalUrl": "https://loja.example.test/lua"},
    ]
    documents = {
        "manifest.json": {
            "id": "org.invalid.lua",
            "version": "1.0.0",
            "name": "Lua",
            "resources": ["stream"],
            "types": ["movie"],
            "catalogs": [],
        },
        "stream/movie/tt1234567.json": {"streams": streams},
    }

    def fetch(url, **_options):
        path = url.removeprefix("https://addon.example.test/")
        return json.dumps(documents[path]).encode(), 0

    registry = AddonRegistry(tmp_path, fetch=fetch)
    registry.install("https://addon.example.test/manifest.json")
    return addon_hub.AddonHub(
        registry,
        fetch=fetch,
        stream_guard=lambda _url: True,
        torrent=motor,
        debrid=accounts,
    )


def listed(hub: addon_hub.AddonHub) -> list[dict[str, Any]]:
    try:
        return hub.streams("movie", "tt1234567")["streams"]
    finally:
        hub.close()


def shape(streams: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            item["title"] or "loja",
            item["playable"],
            (item.get("debrid") or {}).get("cached", "sem oferta"),
        )
        for item in streams
    ]


def test_cached_torrent_comes_after_direct_http(debrid, fake, tmp_path):
    streams = listed(aggregator(tmp_path, desk(fake, "torbox")))
    assert shape(streams) == [
        ("Lua SD", True, "sem oferta"),
        ("Lua 720p", False, True),
        ("loja", False, "sem oferta"),
        ("Lua 4K", False, "sem oferta"),
    ]
    assert "url" not in streams[1]
    assert "motor de torrent está desligado" in streams[3]["reason"]


def test_unknown_availability_is_offered_without_the_badge(debrid, fake, tmp_path):
    streams = listed(aggregator(tmp_path, desk(fake, "realdebrid")))
    assert shape(streams) == [
        ("Lua SD", True, "sem oferta"),
        ("Lua 4K", False, None),
        ("Lua 720p", False, None),
        ("loja", False, "sem oferta"),
    ]
    assert not debrid.calls


def test_engine_comes_after_the_cached_debrid(debrid, fake, tmp_path):
    motor = SimpleNamespace(
        available=lambda: True, path=lambda *_stream: "/api/addons/torrent/bilhete"
    )
    streams = listed(aggregator(tmp_path, desk(fake, "torbox"), motor))
    assert shape(streams) == [
        ("Lua SD", True, "sem oferta"),
        ("Lua 720p", True, True),
        ("Lua 4K", True, "sem oferta"),
        ("loja", False, "sem oferta"),
    ]
    # Com o motor ligado, o caminho P2P continua lá para quem não resolve.
    assert streams[1]["p2p"] is True and streams[1]["reason"] == ""


def test_without_an_account_nothing_changes(tmp_path, fake, debrid):
    plain = listed(aggregator(tmp_path / "a", None))
    assert listed(aggregator(tmp_path / "b", desk(fake))) == plain
    assert not any("debrid" in item for item in plain)


# -- rotas -------------------------------------------------------------------------------------------


@pytest.fixture
def server(debrid, tmp_path, monkeypatch):
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ())
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    monkeypatch.setattr(crs, "_ADDON_LISTS", None)
    monkeypatch.setenv("IPTV_LOG_REQUESTS", "1")
    known: list[str] = []
    monkeypatch.setattr(crs.HlsRelay, "remember", lambda _self, url: known.append(url))
    store = Store()
    # O addon exportado lê o título de cada categoria.
    monkeypatch.setattr(store, "get_categories", lambda: [{"title": "Notícias"}])
    with server_for(store) as (port, _store):
        yield port, known
    if crs._ADDON_HUB is not None:
        crs._ADDON_HUB[1].close()


def call(port, path, body, **options) -> tuple[int, dict[str, Any]]:
    status, headers, raw = request(port, "POST", path, body, **options)
    if status == 200:
        assert headers["Cache-Control"] == "no-store"
    return status, json.loads(raw)


def define(port, service: str, key: str | None = None) -> None:
    body = {
        "action": "set",
        "key": KINDS[service].secret,
        "value": key or KEYS[service],
    }
    assert call(port, "/api/secrets", body, token=True)[0] == 200


def test_key_is_defined_tested_used_and_revoked(server, debrid):
    port, known = server
    resolve = {"info_hash": READY.upper(), "file_idx": 3}

    def services():
        raw = request(port, "GET", "/api/addons/debrid")[2]
        return {row["id"]: row["defined"] for row in json.loads(raw)["services"]}

    assert services() == dict.fromkeys(SERVICES, False)
    status, body = call(port, addon_debrid.RESOLVE_PATH, resolve, token=True)
    assert (status, body["code"]) == (409, "not_configured")

    define(port, "torbox")
    assert services() == {**dict.fromkeys(SERVICES, False), "torbox": True}
    check = {"service": "torbox"}
    status, body = call(port, addon_debrid.TEST_PATH, check, token=True)
    assert status == 200 and body["expires_at"] > 1_900_000_000
    status, body = call(port, addon_debrid.RESOLVE_PATH, resolve, token=True)
    assert status == 200 and body["url"] == debrid.link("lua.mp4")
    # A sonda e o proxy só abrem URL conhecida.
    assert known == [body["url"]]

    revoke = {"action": "revoke", "key": "TORBOX_API_KEY"}
    assert call(port, "/api/secrets", revoke, token=True)[0] == 200
    assert services()["torbox"] is False
    assert call(port, addon_debrid.TEST_PATH, check, token=True)[0] == 409


def test_access_control_matches_the_neighbour_routes(server, debrid, tmp_path):
    port, _known = server
    define(port, "torbox")
    _, reader = device_tokens.create(tmp_path / "data", "tv")
    gateway = {crs.GATEWAY_HEADER: "1"}
    resolve = {"info_hash": READY, "file_idx": 3}
    path = addon_debrid.RESOLVE_PATH
    assert call(port, path, resolve)[0] == 401
    assert call(port, path, resolve, bearer="x", extra=gateway)[0] == 401
    assert call(port, path, resolve, bearer=reader, extra=gateway)[0] == 200
    # Testar a chave é gestão: nem o aparelho pareado pode.
    check = {"service": "torbox"}
    assert call(port, addon_debrid.TEST_PATH, check, bearer=reader)[0] == 401
    listing = "/api/addons/debrid"
    assert request(port, "GET", listing, extra=gateway)[0] == 401
    assert request(port, "GET", listing, extra=gateway, bearer=reader)[0] == 200


def test_gateway_lets_only_the_resolution_through():
    caddy = Path(crs.__file__).parents[1] / "deploy/docker/Caddyfile"
    text = caddy.read_text(encoding="utf-8")
    block = text.split("@device_addons {", 1)[1].split("}", 1)[0]
    assert "/catalog/api/addons/resolve" in block
    assert "debrid/test" not in text


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"info_hash": "x"},
        {"info_hash": READY, "file_idx": -1},
        {"info_hash": READY, "file_idx": True},
        {"info_hash": READY, "file_idx": "1"},
        {"info_hash": READY, "filename": 3},
        [],
    ],
)
def test_bad_request(body, fake):
    status, answer = addon_debrid.handle_post(
        desk(fake), addon_debrid.RESOLVE_PATH, body
    )
    assert (status, answer["code"]) == (400, "bad_request")


def test_hub_without_a_desk(tmp_path):
    status, answer = addon_debrid.handle_post(None, addon_debrid.TEST_PATH, {})
    assert (status, answer["code"]) == (409, "not_configured")
    hub = aggregator(tmp_path, None)
    status, answer = addon_hub.handle_get(hub, "/api/addons/debrid", {})
    assert status == 200
    assert [row["defined"] for row in answer["services"]] == [False] * 4


def test_retry_after_reaches_the_client(server, debrid):
    port, _known = server
    define(port, "torbox")
    debrid.faults["torbox/user/me"] = (429, {"Retry-After": "42"}, {})
    status, body = call(port, addon_debrid.TEST_PATH, {"service": "torbox"}, token=True)
    assert status == 429
    assert body == {
        "ok": False,
        "code": "rate_limited",
        "error": f"TorBox: {addon_debrid.ERRORS['rate_limited'][1]}",
        "retry_after": 42,
    }


def test_closing_the_connection_cancels_and_cleans(server, debrid):
    """O player desistiu no meio: o torrent recém-criado sai da conta."""
    port, _known = server
    define(port, "realdebrid")
    debrid.faults["realdebrid/torrents/info/101"] = rd_info("magnet_conversion")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request(
        "POST",
        addon_debrid.RESOLVE_PATH,
        json.dumps({"info_hash": READY}),
        {crs.CONTROL_TOKEN_HEADER: crs.CONTROL_TOKEN},
    )

    def wait_for(route: str) -> None:
        limit = time.monotonic() + 4
        while route not in debrid.routes():
            assert time.monotonic() < limit, debrid.routes()
            time.sleep(0.02)

    wait_for("realdebrid/torrents/info/101")
    connection.close()
    # Bem antes dos 5 s que a conversão do magnet esperaria.
    wait_for("realdebrid/torrents/delete/101")
    assert debrid.accounts["realdebrid"] == {}


def test_client_gone():
    here, there = socket.socketpair()
    with here, there:
        assert not addon_debrid.client_gone(here)
        there.send(b"x")
        assert not addon_debrid.client_gone(here)
        here.recv(1)
        there.close()
        assert addon_debrid.client_gone(here)
    assert addon_debrid.client_gone(here)


def test_no_key_or_signed_link_leaks(server, debrid, tmp_path, capfd):
    """Procura as chaves em resposta, erro, log, auditoria e exportação."""
    port, _known = server
    for service in SERVICES:
        define(port, service)
    seen: list[bytes] = []

    def post(path, body):
        seen.append(request(port, "POST", path, body, token=True)[2])

    for service in SERVICES:
        post(addon_debrid.TEST_PATH, {"service": service})
    post(addon_debrid.RESOLVE_PATH, {"info_hash": MISSING, "file_idx": 3})
    debrid.faults |= {
        "premiumize/cache/check": (
            200,
            {},
            {"status": "error", "message": f"key {KEYS['premiumize']} is bad"},
        ),
        "torbox/torrents/mylist": (500, {}, f"<b>{KEYS['torbox']}</b>".encode()),
    }
    post(addon_debrid.RESOLVE_PATH, {"info_hash": READY, "file_idx": 9})
    for path in (
        "/api/addons",
        "/api/addons/debrid",
        "/api/secrets",
        "/api/config-items?kind=secrets&audit=1",
        "/api/config-sync",
        "/api/operations/overview",
        "/addon/lan/manifest.json",
    ):
        status, _, raw = request(port, "GET", path, token=True)
        assert status == 200, path
        seen.append(raw)
    # O diagnóstico que se anexa a uma issue.
    seen.append(json.dumps(iptv_diagnostics.build_report(manifests=[])).encode())
    log = "".join(capfd.readouterr())
    assert '"event": "access"' in log
    everything = b"".join(seen).decode() + log
    # No disco, só o cofre guarda a chave.
    vault = secret_store.path_for(tmp_path / "config")
    for file in tmp_path.rglob("*"):
        if file.is_file() and file != vault:
            everything += file.read_bytes().decode("utf-8", "replace")
    assert vault.stat().st_mode & 0o077 == 0
    for key in KEYS.values():
        assert key in vault.read_text()
        assert key not in everything

    debrid.faults.clear()
    raw = request(
        port,
        "POST",
        addon_debrid.RESOLVE_PATH,
        {"info_hash": READY, "file_idx": 3},
        token=True,
    )[2]
    assert b"segredo-do-link" in raw
    assert "segredo-do-link" not in "".join(capfd.readouterr())


# -- pedido com credencial -------------------------------------------------------------------------------


def test_exchange_guards_the_network():
    def private(_host: str, _port: int) -> list[str]:
        return ["10.0.0.1"]

    for url, category in (
        ("http://api.example.test/", "blocked"),
        ("https://api.example.test/", "blocked"),
    ):
        with pytest.raises(addon_fetch.AddonFetchError) as caught:
            addon_fetch.exchange(
                "GET",
                url,
                limit=10,
                timeout=1,
                allowed=frozenset(),
                resolver=private,
            )
        assert caught.value.category == category


def test_header_with_a_forbidden_character_does_not_reveal_it(debrid):
    with pytest.raises(addon_fetch.AddonFetchError) as caught:
        addon_fetch.exchange(
            "GET",
            debrid.origin,
            limit=10,
            timeout=1,
            headers={"Authorization": "chave\nquebrada"},
        )
    assert caught.value.category == "invalid"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
