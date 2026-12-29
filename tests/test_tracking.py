"""Trakt e SIMKL contra um serviço sintético: login, renovação, fila e segredo."""

from __future__ import annotations

import json
import sqlite3
import stat
import threading
import time
from functools import partial

import addon_fetch
import control_room_server as crs
import pytest
import tracking
import tracking_services
from support.tracking_server import (
    ACCESS,
    CLIENT,
    DEVICE,
    REFRESH,
    SECRET,
    SECRETS,
    tracking_server,
)
from test_control_room_http_contracts import payload, request, server_for
from tracking_services import Simkl, Trakt

KEYS = {
    "TRAKT_CLIENT_ID": CLIENT,
    "TRAKT_CLIENT_SECRET": SECRET,
    "SIMKL_CLIENT_ID": CLIENT,
}
SESSION = "sessao-0001"
MOVIE = "addon:movie:tt1234567"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def service(monkeypatch):
    with tracking_server() as fake:
        monkeypatch.setattr(Trakt, "api", fake.url)
        monkeypatch.setattr(Trakt, "auth", fake.url)
        monkeypatch.setattr(Simkl, "api", fake.url)
        yield fake


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def tracker(tmp_path, service, clock):
    return make(tmp_path, clock)


def make(tmp_path, clock, **options):
    return tracking.Tracker(
        tmp_path,
        options.pop("credential", lambda key: KEYS.get(key, "")),
        exchange=partial(addon_fetch.exchange, allowed=frozenset({"127.0.0.1"})),
        clock=clock,
        background=options.pop("background", False),
        send_interval=0,
    )


def login(tracker, service, clock, name="trakt"):
    service.approved = True
    tracker.connect(name)
    clock.now += 6
    assert tracker.poll(name) == {"status": "connected"}


def paths(service):
    return [path.split("?")[0] for _, path, _, _ in service.requests]


def event(action="start", position=10.0, *, key=MOVIE, session=SESSION, **record):
    return {
        "action": action,
        "key": key,
        "session": session,
        "progress": {
            "updated_at": 1,
            "position": position,
            "duration": 100,
            "kind": "movie",
            **record,
        },
    }


def state(tracker, name="trakt"):
    return next(item for item in tracker.public() if item["id"] == name)


def test_off_by_default_and_nothing_leaves(tmp_path, service, clock) -> None:
    tracker = make(tmp_path, clock, credential=lambda _key: "")
    assert [item["configured"] for item in tracker.public()] == [False, False]
    with pytest.raises(tracking.TrackingError, match="Client ID do Trakt"):
        tracker.connect("trakt")
    # Com o identificador, mas sem conta, também não.
    assert make(tmp_path, clock).scrobble(event()) == 0
    assert service.requests == [] and list(tmp_path.iterdir()) == []


def test_device_login(tracker, service, clock) -> None:
    code = tracker.connect("trakt")
    assert code == {
        "user_code": "AB12CD34",
        "verification_url": "https://trakt.tv/activate",
        "expires_in": 600,
        "interval": 5,
    }
    # A tela pergunta antes da hora: o servidor não incomoda o Trakt.
    assert tracker.poll("trakt")["status"] == "pending"
    assert len(service.requests) == 1
    clock.now += 5
    assert tracker.poll("trakt") == {"status": "pending", "interval": 5}
    service.fail("/oauth/device/token", (429, None, {}))
    clock.now += 5
    assert tracker.poll("trakt") == {"status": "pending", "interval": 10}
    service.approved = True
    clock.now += 10
    assert tracker.poll("trakt") == {"status": "connected"}
    assert paths(service)[-1] == "/users/settings"
    assert service.requests[-2][3] == {
        "code": DEVICE,
        "client_id": CLIENT,
        "client_secret": SECRET,
    }
    assert state(tracker) == {
        "id": "trakt",
        "name": "Trakt",
        "configured": True,
        "keys": ["TRAKT_CLIENT_ID", "TRAKT_CLIENT_SECRET"],
        "connected": True,
        "enabled": True,
        "needs_login": False,
        "pending": 0,
        "error": "",
    }
    assert stat.S_IMODE(tracker.db_path.stat().st_mode) == 0o600
    assert tracker.poll("trakt") == {"status": "expired"}


@pytest.mark.parametrize(
    ("status", "expected"),
    [(404, "expired"), (409, "expired"), (410, "expired"), (418, "denied")],
)
def test_login_refused(tracker, service, clock, status, expected) -> None:
    tracker.connect("trakt")
    service.fail("/oauth/device/token", (status, None, {}))
    clock.now += 5
    assert tracker.poll("trakt") == {"status": expected}
    assert tracker.poll("trakt") == {"status": "expired"}
    assert not state(tracker)["connected"]


def test_login_code_expires_without_asking_the_service(tracker, service, clock) -> None:
    tracker.connect("trakt")
    clock.now += 600
    assert tracker.poll("trakt") == {"status": "expired"}
    assert len(service.requests) == 1


def test_login_cancelled_while_the_service_answers(tracker, service, clock) -> None:
    tracker.connect("trakt")
    service.approved = True
    original = tracker.services["trakt"].poll

    def slow(code):
        tracker.disconnect("trakt")
        return original(code)

    tracker.services["trakt"].poll = slow
    clock.now += 5
    assert tracker.poll("trakt") == {"status": "cancelled"}
    assert not state(tracker)["connected"]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ((200, b"{", {}), "não é o esperado"),
        ((200, b"[]", {}), "não é o esperado"),
        ((422, None, {}), "recusou o pedido"),
        ((200, {"user_code": 5}, {}), "não é o esperado"),
        ((403, None, {}), "identificador do aplicativo"),
        ((401, None, {}), "identificador do aplicativo"),
        ((500, None, {}), "fora do ar"),
        ((302, None, {"Location": "https://outro.example.test/"}), "conectar"),
        ((429, None, {}), "esperar"),
        ((200, b" " * (tracking_services.RESPONSE_MAX_BYTES + 1), {}), "tamanho"),
    ],
)
@pytest.mark.parametrize("name", ["trakt", "simkl"])
def test_login_failures_have_a_safe_message(
    tracker, service, name, answer, message
) -> None:
    service.fail("/oauth/", answer)
    with pytest.raises(tracking_services.ServiceError) as failure:
        tracker.connect(name)
    assert message in tracking_services.message(failure.value.category)


def test_login_timeout(tracker, service, monkeypatch) -> None:
    monkeypatch.setattr(tracking_services, "TIMEOUT_SECONDS", 0.2)
    service.fail("/oauth/device/code", "slow")
    status, body = tracking.handle_post(
        tracker, tracking.CONNECT_PATH, {"service": "trakt"}
    )
    assert status == 504 and "a tempo" in body["error"]


def test_client_secret_is_optional(tmp_path, service, clock) -> None:
    tracker = make(
        tmp_path, clock, credential=lambda key: CLIENT if key.endswith("_ID") else ""
    )
    login(tracker, service, clock)
    assert "client_secret" not in service.requests[-2][3]


def test_verification_link_only_from_the_service(tracker, service) -> None:
    for url in ("https://trakt.example.test/", "http://trakt.tv/", "https://[", None):
        service.fail(
            "/oauth/device/code",
            (200, {"device_code": "d", "user_code": "U", "verification_url": url}, {}),
        )
        assert tracker.connect("trakt")["verification_url"] == "https://trakt.tv/"


def test_simkl_pin_login_and_scrobble(tracker, service, clock) -> None:
    code = tracker.connect("simkl")
    assert (code["user_code"], code["verification_url"]) == (
        "ABCDE",
        "https://simkl.com/pin",
    )
    clock.now += 5
    assert tracker.poll("simkl")["status"] == "pending"
    service.approved = True
    clock.now += 5
    assert tracker.poll("simkl") == {"status": "connected"}
    assert tracker.scrobble(event("stop", 95)) == 1
    tracker.deliver_due()
    assert service.scrobbles == [
        ("stop", {"progress": 95.0, "movie": {"ids": {"imdb": "tt1234567"}}})
    ]
    assert f"client_id={CLIENT}" in service.requests[-1][1]
    tracker.scrobble(event(key="addon:episode:tt7654321:2:3", kind="episode"))
    tracker.deliver_due()
    assert service.scrobbles[-1][1] == {
        "progress": 10.0,
        "show": {"ids": {"imdb": "tt7654321"}},
        "episode": {"season": 2, "number": 3},
    }


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ((429, None, {}), {"status": "pending", "interval": 10}),
        ((404, None, {}), {"status": "expired"}),
    ],
)
def test_simkl_poll_answers(tracker, service, clock, answer, expected) -> None:
    tracker.connect("simkl")
    clock.now += 5
    service.fail("/oauth/pin/", answer)
    assert tracker.poll("simkl") == expected


@pytest.mark.parametrize(
    ("answer", "category"),
    [((401, None, {}), "app"), ((200, {"access_token": "a\nb"}, {}), "invalid")],
)
def test_trakt_poll_failures(tracker, service, clock, answer, category) -> None:
    tracker.connect("trakt")
    clock.now += 5
    service.fail("/oauth/device/token", answer)
    with pytest.raises(tracking_services.ServiceError, match=category):
        tracker.poll("trakt")


def test_watchlist_ignores_broken_rows(tracker, service, clock) -> None:
    login(tracker, service, clock)
    login(tracker, service, clock, "simkl")
    service.fail("/sync/watchlist/movies", (200, [{"movie": {"title": 3}}, {}], {}))
    assert [item["title"] for item in tracker.watchlist("trakt")] == ["Maré"]
    service.fail("/sync/all-items/", (200, {"movies": 3}, {}))
    assert [item["title"] for item in tracker.watchlist("simkl")] == ["Maré"]
    service.fail("/sync/all-items/", (200, [], {}))
    clock.now += tracking.WATCHLIST_TTL
    with pytest.raises(tracking_services.ServiceError, match="invalid"):
        tracker.watchlist("simkl")


def test_simkl_expiring_token_asks_for_login(tracker, service, clock) -> None:
    """O PIN não dá renovação: mesmo com ``refresh`` guardado, só outro login."""
    with pytest.raises(tracking_services.ServiceError, match="auth"):
        tracker.services["simkl"].refresh("qualquer")


def test_simkl_poll_survives_invalid_answer(tracker, service, clock) -> None:
    tracker.connect("simkl")
    clock.now += 5
    service.fail("/oauth/pin/", (200, b"[]", {}))
    with pytest.raises(tracking_services.ServiceError):
        tracker.poll("simkl")
    service.approved = True
    clock.now += 5
    assert tracker.poll("simkl") == {"status": "connected"}


def test_simkl_token_refused_asks_for_login(tracker, service, clock) -> None:
    login(tracker, service, clock, "simkl")
    tracker.scrobble(event("stop", 95))
    service.access = "outro"
    tracker.deliver_due()
    assert state(tracker, "simkl")["needs_login"] is True
    # A fila espera a pessoa entrar de novo.
    assert state(tracker, "simkl")["pending"] == 1
    login(tracker, service, clock, "simkl")
    tracker.deliver_due()
    assert len(service.scrobbles) == 1


# -- scrobble ---------------------------------------------------------------


def test_start_pause_and_stop(tracker, service, clock) -> None:
    login(tracker, service, clock)
    for action, position in (("start", 0), ("pause", 40), ("stop", 50), ("stop", 90)):
        assert tracker.scrobble(event(action, position)) == 1
        assert tracker.deliver_due() is None
    # Parar no meio é pausa: só acima de 80% conta como assistido.
    assert [name for name, _ in service.scrobbles] == [
        "start",
        "pause",
        "pause",
        "stop",
    ]
    assert service.scrobbles[-1][1] == {
        "progress": 90.0,
        "movie": {"ids": {"imdb": "tt1234567"}},
    }
    headers = service.requests[-1][2]
    assert headers["trakt-api-version"] == "2" and headers["trakt-api-key"] == CLIENT


def test_one_playback_marks_the_title_once(tracker, service, clock) -> None:
    login(tracker, service, clock)
    assert tracker.scrobble(event("stop", 95)) == 1
    tracker.deliver_due()
    # O player fecha depois do fim e repete o evento.
    for action in ("stop", "pause", "start"):
        assert tracker.scrobble(event(action, 96)) == 0
    # Ver de novo é outra reprodução.
    assert tracker.scrobble(event("stop", 95, session="sessao-0002")) == 1
    tracker.deliver_due()
    assert len(service.scrobbles) == 2


def test_episode_uses_the_series_id(tracker, service, clock) -> None:
    login(tracker, service, clock)
    tracker.scrobble(event(key="addon:episode:tt7654321:2:3", kind="episode"))
    tracker.deliver_due()
    tracker.scrobble(
        event(
            key="vod_1", kind="episode", tmdb=77, season=1, episode=4, session="s" * 8
        )
    )
    tracker.deliver_due()
    bodies = [body for _, body in service.scrobbles]
    assert bodies[0]["show"] == {"ids": {"imdb": "tt7654321"}}
    assert bodies[0]["episode"] == {"season": 2, "number": 3}
    assert bodies[1]["show"] == {"ids": {"tmdb": 77}}
    assert bodies[1]["episode"] == {"season": 1, "number": 4}


def test_title_without_reliable_id_is_not_sent(tracker, service, clock) -> None:
    login(tracker, service, clock)
    assert tracker.scrobble(event(key="vod_1", title="Lua [L] 4K")) == 0
    assert tracker.scrobble(event(key="vod_1", kind="episode", imdb="tt1234567")) == 0
    assert tracker.scrobble(event(key="vod_1", kind="recording", tmdb=1)) == 0
    assert tracker.scrobble(event("pause", 0.5)) == 0
    assert tracking.identify("addon:movie:tmdb:603", {}) == {
        "kind": "movie",
        "ids": {"tmdb": 603},
    }


@pytest.mark.parametrize(
    "bad",
    [
        {},
        event("fim"),
        event(session="x"),
        event(session=3),
        event(key="http://x"),
        {**event(), "progress": {}},
        {**event(), "progress": {"updated_at": 1, "deleted": True}},
    ],
)
def test_invalid_event(tracker, bad) -> None:
    status, body = tracking.handle_post(tracker, tracking.SCROBBLE_PATH, bad)
    assert status == 400 and "inválido" in body["error"]


def test_queue_survives_outage_and_restart(tmp_path, tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", (503, None, {}), (503, None, {}))
    tracker.scrobble(event("stop", 95))
    assert tracker.deliver_due() == tracking.FIRST_RETRY
    assert state(tracker)["pending"] == 1 and "fora do ar" in state(tracker)["error"]
    clock.now += tracking.FIRST_RETRY
    assert tracker.deliver_due() == 2 * tracking.FIRST_RETRY

    # Horas depois, noutro processo.
    clock.now += 6 * 3600
    again = make(tmp_path, clock)
    assert again.deliver_due() is None
    assert [name for name, _ in service.scrobbles] == ["stop"]
    assert state(again)["pending"] == 0 and state(again)["error"] == ""


def test_new_events_respect_the_wait(tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", (429, None, {"Retry-After": "120"}))
    tracker.scrobble(event())
    assert tracker.deliver_due() == 120
    calls = len(service.requests)
    tracker.scrobble(event("pause", 30))
    assert tracker.deliver_due() == 120 and len(service.requests) == calls
    clock.now += 120
    tracker.deliver_due()
    # Só o estado mais novo do título sai.
    assert [name for name, _ in service.scrobbles] == ["pause"]


def test_simkl_user_lock_is_a_wait_not_a_refusal(tracker, service, clock) -> None:
    login(tracker, service, clock, "simkl")
    service.fail("/scrobble/", (400, {"error": "RATE_LIMIT"}, {}), (409, None, {}))
    tracker.scrobble(event("stop", 95))
    assert tracker.deliver_due() == tracking.FIRST_RETRY
    clock.now += 30
    assert tracker.deliver_due() is None
    assert state(tracker, "simkl")["pending"] == 0


def test_lost_answer_is_retried_and_409_ends_it(tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", "drop", (409, {"watched_at": "x"}, {}))
    tracker.scrobble(event("stop", 95))
    assert tracker.deliver_due() == tracking.FIRST_RETRY
    clock.now += 30
    tracker.deliver_due()
    assert len(service.scrobbles) == 1 and state(tracker)["pending"] == 0


def test_lost_answer_is_not_repeated_after_the_service_forgets(
    tracker, service, clock
) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", "drop")
    tracker.scrobble(event("stop", 95))
    tracker.deliver_due()
    clock.now += 2 * 3600
    tracker.deliver_due()
    assert len(service.scrobbles) == 1 and state(tracker)["pending"] == 0


@pytest.mark.parametrize(
    "body", [b"{", b" " * (tracking_services.RESPONSE_MAX_BYTES + 1)]
)
def test_accepted_with_a_bad_body_is_not_sent_again(
    tracker, service, clock, body
) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", (201, body, {}))
    tracker.scrobble(event("stop", 95))
    assert tracker.deliver_due() is None
    assert state(tracker)["pending"] == 0


def test_refused_event_leaves_the_queue(tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", (404, None, {}))
    tracker.scrobble(event("stop", 95))
    tracker.deliver_due()
    assert state(tracker)["pending"] == 0 and "recusou" in state(tracker)["error"]


def test_old_events_expire_by_kind(tracker, service, clock) -> None:
    login(tracker, service, clock)
    tracker.scrobble(event(key="addon:movie:tt0000001"))
    tracker.scrobble(event("pause", 30, key="addon:movie:tt0000002"))
    tracker.scrobble(event("stop", 95, key="addon:movie:tt0000003"))
    clock.now += tracking.PAUSE_MAX_AGE + 1
    tracker.deliver_due()
    assert [name for name, _ in service.scrobbles] == ["stop"]


def test_queue_is_bounded_and_keeps_what_was_watched(
    tracker, service, clock, monkeypatch
) -> None:
    monkeypatch.setattr(tracking, "MAX_QUEUE", 3)
    monkeypatch.setattr(tracking, "MAX_DONE", 2)
    login(tracker, service, clock)
    for index in range(2):
        tracker.scrobble(event("stop", 95, key=f"addon:movie:tt000001{index}"))
    for index in range(4):
        tracker.scrobble(event(key=f"addon:movie:tt000002{index}"))
    assert state(tracker)["pending"] == 3
    tracker.deliver_due()
    assert [name for name, _ in service.scrobbles] == ["stop", "stop", "start"]


# -- renovação ----------------------------------------------------------------


def test_token_is_renewed_before_it_expires(tracker, service, clock) -> None:
    service.expires_in = 7200
    login(tracker, service, clock)
    clock.now += 3700
    tracker.scrobble(event())
    tracker.deliver_due()
    renewals = [body for _, path, _, body in service.requests if path == "/oauth/token"]
    assert renewals == [
        {
            "refresh_token": REFRESH,
            "client_id": CLIENT,
            "client_secret": SECRET,
            "redirect_uri": "urn:ietf:wg:oauth:2.0:oob",
            "grant_type": "refresh_token",
        }
    ]
    assert len(service.scrobbles) == 1


def test_401_renews_once_and_repeats(tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", (401, None, {}))
    tracker.scrobble(event())
    tracker.deliver_due()
    assert len(service.scrobbles) == 1 and not state(tracker)["needs_login"]


def test_refused_renewal_asks_for_login(tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.access = service.refresh = "revogado"
    tracker.scrobble(event("stop", 95))
    tracker.deliver_due()
    now = state(tracker)
    assert now["needs_login"] and now["pending"] == 1 and "conecte" in now["error"]
    calls = len(service.requests)
    tracker.deliver_due()
    assert len(service.requests) == calls
    assert (
        tracking.handle_get(tracker, tracking.WATCHLIST_PATH, {"service": ["trakt"]})[0]
        == 502
    )


def test_outage_during_renewal_does_not_disconnect(tracker, service, clock) -> None:
    service.expires_in = 60
    login(tracker, service, clock)
    service.fail("/oauth/token", (503, None, {}))
    tracker.scrobble(event("stop", 95))
    tracker.deliver_due()
    assert not state(tracker)["needs_login"]
    service.expires_in = 604800
    clock.now += 30
    tracker.deliver_due()
    assert len(service.scrobbles) == 1


def test_parallel_requests_renew_the_token_once(tracker, service, clock) -> None:
    login(tracker, service, clock)
    trakt = tracker.services["trakt"]
    owner = tracker._account("trakt")["owner"]
    found = []
    workers = [
        threading.Thread(
            target=lambda: found.append(tracker._token(trakt, owner, rejected=ACCESS))
        )
        for _ in range(4)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert found == [ACCESS + "x"] * 4
    assert sum(path == "/oauth/token" for _, path, _, _ in service.requests) == 1


# -- conta ------------------------------------------------------------------


def test_disable_and_disconnect(tracker, service, clock) -> None:
    for call in (
        partial(tracker.update, "trakt", False),
        partial(tracker.watchlist, "trakt"),
    ):
        with pytest.raises(tracking.TrackingError, match="não conectada"):
            call()
    tracker.disconnect("trakt")
    login(tracker, service, clock)
    with pytest.raises(tracking.TrackingError, match="enabled"):
        tracker.update("trakt", "sim")
    tracker.scrobble(event())
    tracker.update("trakt", False)
    assert tracker.scrobble(event("pause", 50)) == 0
    assert state(tracker)["pending"] == 0 and state(tracker)["connected"]
    tracker.update("trakt", True)
    tracker.scrobble(event())
    tracker.disconnect("trakt")
    assert not state(tracker)["connected"] and state(tracker)["pending"] == 0
    # Nem nas páginas livres do banco.
    raw = tracker.db_path.read_bytes()
    assert ACCESS.encode() not in raw and REFRESH.encode() not in raw


@pytest.mark.parametrize("name", ["trakt", "simkl"])
def test_watchlist(tracker, service, clock, name) -> None:
    login(tracker, service, clock, name)
    items = tracker.watchlist(name)
    assert items == [
        {
            "kind": "movie",
            "title": "Lua",
            "year": 2020,
            "imdb": "tt1234567",
            "tmdb": 603,
        },
        {
            "kind": "series",
            "title": "Maré",
            "year": 2021,
            "imdb": "tt7654321",
            "tmdb": None,
        },
    ]
    calls = len(service.requests)
    assert tracker.watchlist(name) is items and len(service.requests) == calls
    clock.now += tracking.WATCHLIST_TTL
    service.fail("/sync/", (200, b"3", {}))
    with pytest.raises(tracking_services.ServiceError, match="invalid"):
        tracker.watchlist(name)


def test_background_worker_delivers_and_closes(tmp_path, service) -> None:
    tracker = make(tmp_path, time.time, background=True)
    tracker.resume()  # sem banco não há fila nem thread
    assert tracker._worker is None
    service.approved = True
    tracker.connect("trakt")
    tracker._logins["trakt"].next_poll = 0
    assert tracker.poll("trakt") == {"status": "connected"}
    tracker.scrobble(event())
    deadline = time.monotonic() + 5
    while not service.scrobbles and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(service.scrobbles) == 1
    tracker.close()
    assert not tracker._worker.is_alive()
    tracker.resume()
    assert not tracker._worker.is_alive()


def test_worker_survives_a_database_error(tmp_path, clock, monkeypatch) -> None:
    tracker = make(tmp_path, clock, background=True)
    tracker.db_path.touch()
    calls = threading.Semaphore(0)

    def broken():
        calls.release()
        raise sqlite3.OperationalError("disco cheio")

    monkeypatch.setattr(tracker, "deliver_due", broken)
    tracker.resume()
    assert calls.acquire(timeout=5)
    tracker.resume()
    assert calls.acquire(timeout=5)
    tracker.close()


# -- troca de conta, pausa e cancelamento ----------------------------------------


@pytest.mark.parametrize("name", ["trakt", "simkl"])
@pytest.mark.parametrize(
    ("account", "delivered"),
    [("conta-sintetica-a", 1), ("conta-sintetica-b", 0), (None, 0)],
)
def test_queue_belongs_to_the_account(
    tracker, service, clock, name, account, delivered
) -> None:
    login(tracker, service, clock, name)
    service.fail("/scrobble/", (503, None, {}))
    tracker.scrobble(event("stop", 95))
    tracker.deliver_due()
    assert state(tracker, name)["pending"] == 1
    service.account = account
    login(tracker, service, clock, name)
    clock.now += tracking.FIRST_RETRY
    tracker.deliver_due()
    assert len(service.scrobbles) == delivered
    # A outra conta não herda o "já marcado": a mesma reprodução conta para ela.
    assert tracker.scrobble(event("stop", 95)) == 1 - delivered


def test_unconfirmed_identity_discards_the_queue(tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", (503, None, {}))
    tracker.scrobble(event("stop", 95))
    tracker.deliver_due()
    service.fail("/users/settings", (500, None, {}))
    login(tracker, service, clock)
    assert state(tracker)["connected"] and state(tracker)["pending"] == 0


def test_event_in_flight_does_not_reach_another_account(
    tracker, service, clock
) -> None:
    login(tracker, service, clock)
    tracker.scrobble(event("stop", 95))
    row, _ = tracker._next()
    service.account = "conta-sintetica-b"
    login(tracker, service, clock)
    tracker._deliver(row)
    assert service.scrobbles == [] and state(tracker)["error"] == ""


@pytest.mark.parametrize("name", ["trakt", "simkl"])
def test_paused_account_makes_no_request(tracker, service, clock, name) -> None:
    service.expires_in = 60  # qualquer uso do token o renovaria
    login(tracker, service, clock, name)
    tracker.scrobble(event("stop", 95))
    row, _ = tracker._next()
    tracker.update(name, False)
    calls = len(service.requests)
    tracker._deliver(row)  # já tinha saído da fila quando a pessoa pausou
    tracker.deliver_due()
    with pytest.raises(tracking.TrackingError, match="pausada"):
        tracker.watchlist(name)
    assert tracker.scrobble(event("stop", 95, session="sessao-0002")) == 0
    assert len(service.requests) == calls
    assert not state(tracker, name)["needs_login"]


def test_cached_watchlist_is_not_served_while_paused(tracker, service, clock) -> None:
    login(tracker, service, clock)
    tracker.watchlist("trakt")
    tracker.update("trakt", False)
    with pytest.raises(tracking.TrackingError, match="pausada"):
        tracker.watchlist("trakt")


@pytest.mark.parametrize("name", ["trakt", "simkl"])
def test_late_watchlist_of_the_previous_account_is_dropped(
    tracker, service, clock, name
) -> None:
    login(tracker, service, clock, name)
    kind = type(tracker.services[name])
    original = kind.watchlist

    def slow(self, token, check):
        found = original(self, token, check)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(kind, "watchlist", original)
            service.account = "conta-sintetica-b"
            login(tracker, service, clock, name)
        return found

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(kind, "watchlist", slow)
        with pytest.raises(tracking.TrackingError, match="conta mudou"):
            tracker.watchlist(name)
    path = "/sync/watchlist/movies" if name == "trakt" else "/sync/all-items/movies"
    calls = sum(path in item for item in paths(service))
    assert tracker.watchlist(name)[0]["title"] == "Lua"
    # A lista da conta nova foi pedida de novo, não lida do cache.
    assert sum(path in item for item in paths(service)) == calls + 1
    assert not state(tracker, name)["needs_login"]


def test_watchlist_stops_between_requests_when_paused(tracker, service, clock) -> None:
    login(tracker, service, clock)
    original = service.answer

    def answer(method, path, body, bearer):
        if path == "/sync/watchlist/movies":
            tracker.update("trakt", False)
        return original(method, path, body, bearer)

    service.answer = answer
    with pytest.raises(tracking.TrackingError, match="conta mudou"):
        tracker.watchlist("trakt")
    assert "/sync/watchlist/shows" not in paths(service)


@pytest.mark.parametrize("change", ["pausa", "pausa e volta", "troca"])
@pytest.mark.parametrize("reason", ["vencido", "recusado"])
def test_change_during_the_renewal_stops_the_delivery(
    tracker, service, clock, monkeypatch, change, reason
) -> None:
    service.expires_in = 60 if reason == "vencido" else 604800
    login(tracker, service, clock)
    if reason == "recusado":
        service.fail("/scrobble/", (401, None, {}))
    tracker.scrobble(event("stop", 95))
    original = Trakt.refresh

    def refresh(self, token):
        tokens = original(self, token)
        if change == "troca":
            with tracker._connect() as db:
                db.execute("UPDATE accounts SET owner = 'outra'")
        else:
            tracker.update("trakt", False)
            # Religada, a conta aceita eventos novos; o que a pausa apagou não.
            tracker.update("trakt", change == "pausa e volta")
        return tokens

    monkeypatch.setattr(Trakt, "refresh", refresh)
    tracker.deliver_due()
    assert service.scrobbles == []
    assert state(tracker)["pending"] == 0 and not state(tracker)["needs_login"]


def test_pause_waits_for_the_delivery_in_progress(tracker, service, clock) -> None:
    """Quando ``update`` volta, nada mais sai."""
    login(tracker, service, clock)
    tracker.scrobble(event("stop", 95))
    service.fail("/scrobble/", "slow")
    delivery = threading.Thread(target=tracker.deliver_due)
    delivery.start()
    while "/scrobble/stop" not in paths(service):
        time.sleep(0.005)
    pause = threading.Thread(target=tracker.update, args=("trakt", False))
    pause.start()
    pause.join(timeout=0.2)
    assert pause.is_alive()
    service.release.set()
    pause.join(timeout=5)
    delivery.join(timeout=5)
    assert not state(tracker)["enabled"]


def test_late_error_does_not_mark_the_new_account(tracker, service, clock) -> None:
    login(tracker, service, clock)
    tracker._note("trakt", "conexao-anterior", "auth", needs_login=True)
    assert not state(tracker)["needs_login"] and state(tracker)["error"] == ""


def test_cancelling_a_new_login_keeps_the_account(tracker, service, clock) -> None:
    login(tracker, service, clock)
    service.fail("/scrobble/", (503, None, {}))
    tracker.scrobble(event("stop", 95))
    tracker.deliver_due()
    tracker.connect("trakt")
    status, body = tracking.handle_post(
        tracker, tracking.CANCEL_PATH, {"service": "trakt"}
    )
    assert status == 200
    assert body["services"][0]["connected"] and body["services"][0]["pending"] == 1
    clock.now += 60
    assert tracker.poll("trakt") == {"status": "expired"}
    tracker.deliver_due()
    assert len(service.scrobbles) == 1


def test_two_playbacks_while_offline_are_two_deliveries(
    tracker, service, clock
) -> None:
    login(tracker, service, clock)
    first, second = event("stop", 95), event("stop", 90, session="sessao-0002")
    assert [tracker.scrobble(item) for item in (first, second, second)] == [1, 1, 0]
    assert state(tracker)["pending"] == 2
    tracker.deliver_due()
    assert [body["progress"] for _, body in service.scrobbles] == [95.0, 90.0]


# -- rotas e segredo ----------------------------------------------------------


def test_routes_need_the_control_token(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    with server_for() as (port, _store):
        for path in tracking.GET_PATHS:
            assert request(port, "GET", path)[0] == 401
        for path in tracking.POST_PATHS:
            assert request(port, "POST", path, {})[0] == 401
        big = {"x": "x" * tracking.MAX_BODY_BYTES}
        assert request(port, "POST", tracking.SCROBBLE_PATH, big, token=True)[0] == 413
        status, headers, raw = request(port, "GET", "/api/tracking", token=True)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert [item["id"] for item in payload(raw)["services"]] == ["trakt", "simkl"]
        body = {"service": "outro"}
        assert request(port, "POST", tracking.CONNECT_PATH, body, token=True)[0] == 404


def test_secrets_never_leave_the_server(
    tmp_path, service, clock, monkeypatch, capfd
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setenv("IPTV_CONTROL_LOG_REQUESTS", "1")
    tracker = make(tmp_path, clock)
    monkeypatch.setattr(crs, "_TRACKING", (tmp_path, tracker))
    seen = []
    with server_for() as (port, _store):

        def call(method, path, body=None):
            result = request(port, method, path, body, token=True)
            seen.append(result[2].decode() + json.dumps(result[1]))
            return result[0], payload(result[2])

        assert call("POST", tracking.CONNECT_PATH, {"service": "trakt"})[0] == 200
        service.approved = True
        clock.now += 5
        assert call("POST", tracking.POLL_PATH, {"service": "trakt"})[1] == {
            "ok": True,
            "status": "connected",
        }
        assert call("GET", "/api/tracking/watchlist?service=trakt")[0] == 200
        assert call("POST", tracking.SCROBBLE_PATH, event("stop", 95))[1] == {
            "ok": True,
            "accepted": 1,
        }
        # O serviço devolve o token dentro do erro, e a renovação também falha.
        leak = {"error": f"token {ACCESS} {REFRESH} {SECRET}"}
        service.fail("/scrobble/", (401, leak, {}))
        service.fail("/oauth/token", (400, leak, {}))
        tracker.deliver_due()
        assert call("GET", "/api/tracking")[1]["services"][0]["needs_login"] is True
        assert call("GET", "/api/library/export")[0] == 200
        assert call("GET", "/api/preferences")[0] == 200
        body = {"service": "trakt", "enabled": True}
        assert call("POST", tracking.UPDATE_PATH, body)[0] == 200
        assert call("POST", tracking.DISCONNECT_PATH, {"service": "trakt"})[0] == 200
    out, err = capfd.readouterr()
    text = "".join(seen) + out + err
    for secret in SECRETS:
        assert secret not in text


def test_exchange_failures_say_if_the_request_left(service) -> None:
    call = partial(
        addon_fetch.exchange,
        "POST",
        headers={},
        body=b"{}",
        limit=100,
        allowed=frozenset({"127.0.0.1"}),
    )
    with pytest.raises(addon_fetch.AddonFetchError) as blocked:
        addon_fetch.exchange(
            "GET", service.url, headers={}, limit=1, timeout=1, allowed=frozenset()
        )
    assert (blocked.value.category, blocked.value.sent) == ("blocked", False)
    with pytest.raises(addon_fetch.AddonFetchError) as closed:
        call("http://127.0.0.1:1/", timeout=2)
    assert (closed.value.category, closed.value.sent) == ("network", False)
    service.fail("/scrobble/", "slow")
    with pytest.raises(addon_fetch.AddonFetchError) as slow:
        call(f"{service.url}/scrobble/stop", timeout=0.2)
    assert (slow.value.category, slow.value.sent, slow.value.status) == (
        "timeout",
        True,
        0,
    )
    service.fail("/scrobble/", (307, b"", {"Location": "https://x.example.test/"}))
    with pytest.raises(addon_fetch.AddonFetchError, match="redirect") as moved:
        call(f"{service.url}/scrobble/stop", timeout=2)
    assert moved.value.status == 307
