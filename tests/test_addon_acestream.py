"""Motor AceStream do usuário (``addon_acestream``) contra um motor sintético (ADD-21)."""

from __future__ import annotations

import http.client
import io
import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import addon_acestream
import addon_contract
import addon_debrid
import addon_fetch
import addon_hub
import control_room_server as crs
import device_tokens
import iptv_diagnostics
import pytest
import secret_store
from addon_acestream import ROUTE, SECRET, STOP_PATH, TEST_PATH, AceEngine, EngineError
from addon_registry import AddonRegistry
from support.acestream_server import ACE_ID, SEGMENT, Engine, acestream_server
from support.debrid_server import FakeTime
from test_catalog_contracts import request, server_for
from test_control_room_http_contracts import Store


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    monkeypatch.delenv(SECRET, raising=False)
    with acestream_server() as running:
        yield running


@pytest.fixture
def fake() -> FakeTime:
    clock = FakeTime()
    # Inteiro: com a fração do relógio da máquina, somar 45 vezes 1 s não dá 45 s.
    clock.now = 1_000_000.0
    return clock


@pytest.fixture
def client(engine: Engine, fake: FakeTime) -> Iterator[AceEngine]:
    made = AceEngine(lambda: engine.origin, clock=fake.clock, sleep=fake.sleep, limit=2)
    yield made
    made.close()


def failure(run: Callable[[], object]) -> EngineError:
    with pytest.raises(EngineError) as caught:
        run()
    assert "127.0.0.1" not in str(caught.value)
    return caught.value


def files(media: addon_acestream.Media) -> list[str]:
    lines = media.body.decode().splitlines()
    return [line for line in lines if line and not line.startswith("#")]


# -- contrato ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stream", "kind"),
    [
        ({"url": f"acestream://{ACE_ID}"}, "acestream"),
        ({"url": f" ACESTREAM://{ACE_ID.upper()}/ "}, "acestream"),
        ({"externalUrl": f"acestream://{ACE_ID}"}, "acestream"),
        ({"url": f"acestream://{ACE_ID[1:]}"}, ""),
        ({"url": f"acestream://{ACE_ID}0"}, ""),
        ({"url": f"acestream://{'g' * 40}"}, ""),
        ({"url": f"acestream://{ACE_ID}?x=1"}, ""),
        ({"url": f"acestream://host/{ACE_ID}"}, ""),
        ({"url": 3}, ""),
        ({"nzbUrl": "https://indexador.example.test/a.nzb"}, "nzb"),
        ({"nzbUrl": "ftp://indexador.example.test/a.nzb"}, ""),
        ({"nzbUrl": "file:///etc/passwd"}, ""),
        ({"nzbUrl": "https://indexador.example.test/a\r\nb"}, ""),
        ({"nzbUrl": "https:///a.nzb"}, ""),
        ({"nzbUrl": None}, ""),
        # Endereço HTTP comum continua vencendo.
        ({"url": "https://a.example.test/v", "nzbUrl": "https://b.test/n"}, "url"),
    ],
)
def test_new_kinds_are_recognized_only_when_valid(stream, kind):
    assert addon_contract.classify_stream(stream) == kind
    parsed = addon_contract.parse_stream(stream)
    assert (parsed["kind"] if parsed else "") == kind


def test_parsed_fields():
    ace = addon_contract.parse_stream({"url": f"acestream://{ACE_ID.upper()}"})
    assert ace["ace_id"] == ACE_ID and "url" not in ace
    nzb = addon_contract.parse_stream(
        {
            "nzbUrl": "https://indexador.example.test/a.nzb",
            "servers": ["nntps://usuario:senha@news.example.test:563/4"],
            "behaviorHints": {"filename": "lua.mkv"},
        }
    )
    assert nzb["nzb_url"].endswith("/a.nzb") and nzb["web_ready"] is False
    assert "senha" not in json.dumps(nzb)


# -- caminho bom ----------------------------------------------------------------------


def test_plays_through_the_server_and_stops(client, engine):
    url = client.start(ACE_ID)
    assert url.startswith(ROUTE) and url.endswith("/index.m3u8")
    media = client.read(url)
    assert media.content_type == addon_acestream.PLAYLIST_TYPE
    # Nem o endereço do motor nem o caminho dele chegam ao aparelho.
    for text in (url, media.body.decode()):
        assert "127.0.0.1" not in text and "/ace/" not in text
    names = files(media)
    assert len(names) == 2 and all(name.endswith(".ts") for name in names)
    segment = client.read(url.replace("index.m3u8", names[1]))
    assert segment == addon_acestream.Media("video/mp2t", SEGMENT)
    assert len(engine.sessions) == 1
    assert client.stop(url) is True
    assert engine.sessions == set() and len(engine.stopped) == 1
    assert failure(lambda: client.read(url)).code == "ended"
    assert client.stop(url) is False


def test_waits_for_the_first_segment(client, engine, fake):
    engine.buffering = 3
    before = fake.now
    client.start(ACE_ID)
    assert fake.now - before == 3 * addon_acestream.POLL_SECONDS


def test_nested_playlist_and_key_are_rewritten(client, engine):
    url = client.start(ACE_ID)
    body = (
        '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="/ace/k/1"\n\n'
        "#EXT-X-STREAM-INF:BANDWIDTH=1\nsub/v.m3u8\n"
    )
    engine.faults["playlist"] = (200, {}, body.encode())
    text = client.read(url).body.decode()
    assert "/ace/k/1" not in text and 'URI="' in text
    name = text.splitlines()[-1]
    # A lista de dentro também passa pela troca de endereços.
    engine.faults["playlist"] = (200, {}, b"#EXTM3U\n#EXTINF:4,\nx.ts\n")
    inner = client.read(url.replace("index.m3u8", name))
    assert files(inner)[0].endswith(".ts") and files(inner) != ["x.ts"]


# -- motor ausente, fora do ar ou com resposta ruim ----------------------------------------


def test_without_an_engine_nothing_is_asked(engine):
    client = AceEngine(lambda: " ")
    assert failure(lambda: client.start(ACE_ID)).code == "not_configured"
    assert client.problem() == "nenhum motor AceStream configurado"
    assert client.public()["defined"] is False
    assert engine.calls == []


@pytest.mark.parametrize(
    "address",
    [
        "maquina:6878",
        "ftp://maquina:6878",
        "http://",
        "http://usuario:senha@maquina:6878",
        "http://maquina:6878/ace",
        "http://maquina:6878/?x=1",
        "http://maquina:porta",
        "http://[::1",
    ],
)
def test_malformed_address(address):
    error = failure(lambda: AceEngine(lambda: address).start(ACE_ID))
    assert (error.code, error.status) == ("bad_address", 409)


def test_local_network_needs_the_owner_permission(client, engine, monkeypatch):
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "")
    assert failure(client.version).code == "blocked"
    assert "STREAMWORKS_ADDON_ALLOWED_HOSTS" in client.problem()
    assert engine.calls == []


def test_engine_that_is_down(fake):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
        with acestream_server() as gone:
            origin = gone.origin
        client = AceEngine(lambda: origin, clock=fake.clock)
        error = failure(lambda: client.start(ACE_ID))
        assert (error.code, error.status) == ("offline", 502)
        assert client.problem() == "o motor AceStream não respondeu"
        assert client.public()["sessions"] == 0


def test_silent_engine_ends_at_the_deadline(client, engine, monkeypatch):
    monkeypatch.setattr(addon_acestream, "REQUEST_SECONDS", 0.2)
    engine.faults["start"] = (0, {}, b"")
    began = time.monotonic()
    assert failure(lambda: client.start(ACE_ID)).code == "offline"
    assert time.monotonic() - began < 3


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ((200, {}, b"<html>"), "invalid"),
        ((200, {}, b"[" * 100_000), "invalid"),
        ((200, {}, b"x" * (addon_acestream.JSON_BYTES + 1)), "invalid"),
        ((200, {}, {"response": None, "error": None}), "invalid"),
        ((200, {}, {"response": {}, "error": None}), "invalid"),
        ((200, {}, {"response": None, "error": "http://127.0.0.1/x"}), "refused"),
        ((500, {}, b"erro"), "refused"),
        ((401, {}, {"response": {}}), "refused"),
        ((429, {}, {"response": {}}), "refused"),
        ((302, {"Location": "http://outro.example.test/"}, b""), "foreign"),
    ],
)
def test_bad_start_answers(client, engine, answer, code):
    engine.faults["start"] = answer
    assert failure(lambda: client.start(ACE_ID)).code == code
    assert client.public()["sessions"] == 0


@pytest.mark.parametrize("field", ["command_url", "playback_url", "stat_url"])
def test_session_address_of_another_host_is_refused(client, engine, field):
    good = {
        name: f"{engine.origin}/ace/{part}/x"
        for name, part in (
            ("command_url", "cmd"),
            ("playback_url", "m"),
            ("stat_url", "stat"),
        )
    }
    good[field] = "http://169.254.169.254/ace/m/x"
    engine.faults["start"] = (200, {}, {"response": good, "error": None})
    assert failure(lambda: client.start(ACE_ID)).code == "foreign"
    # Com o endereço de parada bom, a sessão aberta no motor é encerrada.
    assert engine.stopped == ([] if field == "command_url" else ["x"])
    assert "playlist" not in engine.routes()


@pytest.mark.parametrize(
    "uri",
    [
        "http://169.254.169.254/ace/c/1.ts",
        "//outro.example.test/ace/c/1.ts",
        "https://127.0.0.1/ace/c/1.ts",
        "http://127.0.0.1:1/ace/c/1.ts",
        "http://u:p@127.0.0.1/ace/c/1.ts",
        "http://[::1/ace/c/1.ts",
        "file:///etc/passwd",
        "data:text/plain,oi",
        "/webui/api/service?method=get_version",
        "/ace/c/%2e%2e/%2e%2e/webui",
        "/ace/../webui/app",
        "/ace/cmd/x/y?method=stop",
        "/ace/getstream?content_id=x",
    ],
)
@pytest.mark.parametrize("line", ["#EXTINF:4,\n{}", '#EXT-X-MAP:URI="{}"'])
def test_malicious_playlist_is_refused_whole(client, engine, uri, line):
    url = client.start(ACE_ID)
    known = len(engine.calls)
    body = "#EXTM3U\n#EXTINF:4,\n/ace/c/ok.ts\n" + line.format(uri) + "\n"
    engine.faults["playlist"] = (200, {}, body.encode())
    assert failure(lambda: client.read(url)).code == "foreign"
    assert engine.routes()[known:] == ["playlist"]


def test_bad_media_answers(client, engine, monkeypatch):
    url = client.start(ACE_ID)
    name = files(client.read(url))[0]
    segment = url.replace("index.m3u8", name)
    engine.faults["playlist"] = (200, {}, b"<html>")
    assert failure(lambda: client.read(url)).code == "invalid"
    engine.faults["playlist"] = (200, {}, b"#EXTM3U\n#EXTINF:4,\n/ace/\x01\n")
    assert failure(lambda: client.read(url)).code == "invalid"
    engine.faults["segment"] = (404, {}, b"")
    assert failure(lambda: client.read(segment)).code == "refused"
    # Página no lugar do vídeo não vira página na origem do Hub.
    engine.faults["segment"] = (200, {"Content-Type": "text/html"}, b"<script>")
    assert client.read(segment).content_type == "application/octet-stream"
    monkeypatch.setattr(addon_acestream, "MEDIA_BYTES", 5)
    assert failure(lambda: client.read(segment)).code == "invalid"


@pytest.mark.parametrize(("peers", "code"), [(0, "no_peers"), (3, "slow")])
def test_transmission_that_never_starts(client, engine, fake, peers, code):
    engine.buffering, engine.peers = 10_000, peers
    before = fake.now
    assert failure(lambda: client.start(ACE_ID)).code == code
    assert fake.now - before == addon_acestream.START_SECONDS
    assert engine.sessions == set()


def test_slow_playlist_is_asked_again_and_a_dead_one_is_not(client, monkeypatch):
    real, outcomes = client._transport, ["timeout", "", "network"]

    def transport(method, url, **options):
        if "/ace/m/" in url and (category := outcomes.pop(0)):
            raise addon_fetch.AddonFetchError(category)
        return real(method, url, **options)

    monkeypatch.setattr(client, "_transport", transport)
    client.start(ACE_ID)
    assert failure(lambda: client.start(ACE_ID)).code == "offline"


# -- sessões ----------------------------------------------------------------------------


def test_cancelling_stops_the_session(client, engine):
    engine.buffering = 10_000
    answers = iter([False, False, True])
    error = failure(lambda: client.start(ACE_ID, lambda: next(answers)))
    assert (error.code, error.status) == ("cancelled", 408)
    assert engine.sessions == set() and client.public()["sessions"] == 0


def test_simultaneous_sessions_are_limited(client, engine):
    first = client.start(ACE_ID)
    client.start(ACE_ID)
    asked = len(engine.calls)
    error = failure(lambda: client.start(ACE_ID))
    assert (error.code, error.status) == ("busy", 429)
    assert len(engine.calls) == asked
    client.stop(first)
    client.start(ACE_ID)


def test_limit_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv(addon_acestream.ENV_SESSIONS, "5")
    assert AceEngine(lambda: "").limit == 5


def test_forgotten_session_expires(client, engine, fake):
    url = client.start(ACE_ID)
    fake.sleep(addon_acestream.IDLE_SECONDS - 1)
    client.read(url)
    fake.sleep(addon_acestream.IDLE_SECONDS - 1)
    assert client.sweep() == 0
    fake.sleep(2)
    assert client.sweep() == 1
    assert engine.sessions == set()
    assert failure(lambda: client.read(url)).code == "ended"


def test_expiry_does_not_depend_on_another_request(engine, monkeypatch):
    monkeypatch.setattr(addon_acestream, "SWEEP_SECONDS", 0.02)
    monkeypatch.setattr(addon_acestream, "IDLE_SECONDS", 0.1)
    client = AceEngine(lambda: engine.origin)
    client.start(ACE_ID)
    limit = time.monotonic() + 5
    while not engine.stopped:
        assert time.monotonic() < limit
        time.sleep(0.02)
    assert client.public()["sessions"] == 0
    client.close()


def test_changing_the_engine_ends_the_old_sessions(engine, fake, monkeypatch):
    address = [engine.origin]
    client = AceEngine(lambda: address[0], clock=fake.clock, sleep=fake.sleep)
    client.start(ACE_ID)
    address[0] = ""
    assert client.sweep() == 1 and engine.sessions == set()
    # E a que ainda estava abrindo também não sobra no motor.
    address[0] = engine.origin
    engine.buffering = 1
    monkeypatch.setattr(client, "_sleep", lambda _s: (address.clear(), client.sweep()))
    monkeypatch.setattr(client, "_address", lambda: address[0] if address else "")
    assert failure(lambda: client.start(ACE_ID)).code == "ended"
    assert engine.sessions == set() and len(engine.stopped) == 2
    client.close()


class Scripted:
    """Transporte que roda uma ação num ponto exato da abertura."""

    def __init__(self, client: AceEngine, **actions: Callable[[], None]) -> None:
        self.real = client._transport
        self.actions = actions
        client._transport = self

    def __call__(self, method: str, url: str, **options: Any) -> addon_fetch.Reply:
        reply = self.real(method, url, **options)
        step = "playlist" if "/ace/m/" in url else "start" if "pid=" in url else ""
        if action := self.actions.get(step):
            action()
        return reply


def test_cancelling_during_the_first_good_playlist_frees_the_slot(client, engine):
    """O motor respondeu bem, mas quem pediu saiu enquanto ele respondia."""
    gone = threading.Event()
    Scripted(client, playlist=gone.set)
    error = failure(lambda: client.start(ACE_ID, gone.is_set))
    assert error.code == "cancelled"
    assert engine.routes().count("playlist") == 1
    assert engine.routes().count("stop") == 1
    assert client.public()["sessions"] == 0 and engine.sessions == set()


def broken() -> None:
    raise addon_fetch.AddonFetchError("network")


@pytest.mark.parametrize("step", ["start", "playlist"])
@pytest.mark.parametrize(("fails", "code"), [(True, "offline"), (False, "ended")])
def test_engine_removed_while_opening_is_stopped_once(
    client, engine, monkeypatch, step, fails, code
):
    """Removido antes ou depois de se conhecer o endereço de parada."""

    def remove() -> None:
        monkeypatch.setattr(client, "_address", lambda: "")
        assert client.sweep() == 1
        if fails and step == "playlist":
            broken()

    actions = {step: remove}
    if fails and step == "start":
        actions["playlist"] = broken
    Scripted(client, **actions)
    assert failure(lambda: client.start(ACE_ID)).code == code
    assert engine.routes().count("stop") == 1
    assert engine.sessions == set()


def test_every_way_out_stops_exactly_once(client, engine):
    """Prazo, erro e fechamento repetido, cada um com uma parada."""
    engine.buffering, engine.peers = 10_000, 0
    assert failure(lambda: client.start(ACE_ID)).code == "no_peers"
    assert engine.routes().count("stop") == 1
    engine.buffering = 0
    Scripted(client, playlist=broken)
    assert failure(lambda: client.start(ACE_ID)).code == "offline"
    assert engine.routes().count("stop") == 2
    client._transport = client._transport.real
    url = client.start(ACE_ID)
    client.stop(url)
    client.stop(url)
    client.close()
    assert engine.routes().count("stop") == 3


def test_session_is_closed_once(client, engine):
    """O player fecha ao mesmo tempo em que a varredura encerra."""
    client.start(ACE_ID)
    (session,) = client._sessions.values()
    client._close(session)
    client._close(session)
    assert len(engine.stopped) == 1


def test_engine_that_does_not_answer_the_stop(client, engine):
    url = client.start(ACE_ID)
    engine.faults["stop"] = (302, {"Location": "/"}, b"")
    assert client.stop(url) is True
    assert client.public()["sessions"] == 0


def test_ticket_is_signed_and_expires(client, fake):
    url = client.start(ACE_ID)
    ticket = url[len(ROUTE) :].partition("/")[0]
    session, expires, signature = ticket.split(".")
    forged = [
        "",
        "x",
        f"{session}.{int(expires) + 1}.{signature}",
        f"{'0' * 16}.{expires}.{signature}",
        f"{ticket}é",
    ]
    for wrong in forged:
        error = failure(lambda wrong=wrong: client.read(f"{ROUTE}{wrong}/index.m3u8"))
        assert (error.code, error.status) == ("ticket", 403)
    assert failure(lambda: client.stop(None)).code == "ticket"
    assert failure(lambda: client.read(f"{ROUTE}{ticket}/outro.ts")).code == "missing"
    fake.sleep(addon_acestream.TICKET_SECONDS + 1)
    assert failure(lambda: client.read(url)).code == "ended"


def test_addresses_per_session_are_bounded(client, engine, monkeypatch):
    monkeypatch.setattr(addon_acestream, "MAX_FILES", 1)
    url = client.start(ACE_ID)
    first, last = files(client.read(url))
    assert failure(lambda: client.read(url.replace("index.m3u8", first))).status == 404
    assert client.read(url.replace("index.m3u8", last)).body == SEGMENT


def test_health_is_remembered_for_a_while(client, engine, fake):
    assert client.problem() == "" and client.problem() == ""
    assert engine.routes() == ["version"]
    fake.sleep(addon_acestream.HEALTH_SECONDS)
    engine.faults["version"] = (500, {}, b"")
    assert client.problem() == client.problem() != ""
    assert engine.routes() == ["version"] * 2


def test_version_is_plain_text(client, engine):
    assert client.version() == "3.2.3"
    result = {"version": "<b>9</b>"}
    engine.faults["version"] = (200, {}, {"result": result, "error": None})
    assert client.version() == "b9b"
    engine.faults["version"] = (200, {}, {"result": {}, "error": None})
    assert client.version() == ""


# -- agregador ------------------------------------------------------------------------------


def aggregator(tmp_path: Path, **options: Any) -> addon_hub.AddonHub:
    documents = {
        "manifest.json": {
            "id": "org.invalid.esporte",
            "version": "1.0.0",
            "name": "Esporte",
            "resources": ["stream"],
            "types": ["tv"],
            "catalogs": [],
        },
        "stream/tv/jogo.json": {
            "streams": [
                {"url": f"acestream://{ACE_ID}", "name": "Ace"},
                {"externalUrl": "https://loja.example.test/jogo", "name": "Loja"},
                {"url": "https://cdn.example.test/jogo.m3u8", "name": "HTTP"},
            ]
        },
    }

    def fetch(url, **_options):
        path = url.removeprefix("https://addon.example.test/")
        return json.dumps(documents[path]).encode(), 0

    registry = AddonRegistry(tmp_path, fetch=fetch)
    registry.install("https://addon.example.test/manifest.json")
    return addon_hub.AddonHub(
        registry, fetch=fetch, stream_guard=lambda _url: True, **options
    )


def test_listing_offers_without_starting_anything(client, engine, tmp_path):
    hub = aggregator(tmp_path, acestream=client)
    streams = hub.streams("tv", "jogo")["streams"]
    hub.close()
    assert [item["name"] for item in streams] == ["HTTP", "Ace", "Loja"]
    ace = streams[1]
    # Cliente antigo não recebe endereço nem promessa de que toca.
    assert ace["playable"] is False and "url" not in ace
    assert "atualize o aplicativo" in ace["reason"]
    assert ace["resolver"] == {
        "service": "acestream",
        "name": "AceStream",
        "cached": None,
    }
    assert "IP" in ace["notice"] and ace["p2p"] is True
    assert engine.routes() == ["version"]


def test_without_the_engine_the_stream_is_disabled_with_the_reason(tmp_path, engine):
    hub = aggregator(tmp_path)
    streams = hub.streams("tv", "jogo")["streams"]
    status, listing = addon_hub.handle_get(hub, "/api/addons/acestream", {})
    hub.close()
    assert [item["name"] for item in streams] == ["HTTP", "Loja", "Ace"]
    assert "resolver" not in streams[2] and streams[2]["playable"] is False
    assert streams[2]["reason"] == "nenhum motor AceStream configurado"
    assert status == 200 and listing["defined"] is False


# -- rotas ------------------------------------------------------------------------------------


@pytest.fixture
def server(engine, tmp_path, monkeypatch):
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
    monkeypatch.setattr(store, "get_categories", lambda: [{"title": "Notícias"}])
    with server_for(store) as (port, _store):
        yield port, known
    if crs._ADDON_HUB is not None:
        crs._ADDON_HUB[1].close()


RESOLVE = {"kind": "acestream", "id": ACE_ID}


def call(port, path, body, **options) -> tuple[int, dict[str, Any]]:
    status, _headers, raw = request(port, "POST", path, body, **options)
    return status, json.loads(raw)


def define(port, value: str) -> None:
    body = {"action": "set", "key": SECRET, "value": value}
    assert call(port, "/api/secrets", body, token=True)[0] == 200


def test_engine_is_defined_tested_used_and_removed(server, engine):
    port, known = server
    status, body = call(port, TEST_PATH, {}, token=True)
    assert (status, body["code"]) == (409, "not_configured")
    define(port, engine.origin)
    status, body = call(port, TEST_PATH, {}, token=True)
    assert (status, body["version"]) == (200, "3.2.3")

    status, body = call(port, addon_debrid.RESOLVE_PATH, RESOLVE, token=True)
    assert status == 200
    # A sonda e o proxy não precisam conhecer um caminho do próprio servidor.
    assert known == []
    status, headers, raw = request(port, "GET", body["url"])
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert headers["Content-Type"] == addon_acestream.PLAYLIST_TYPE
    name = raw.decode().splitlines()[-1]
    found = request(port, "GET", body["url"].replace("index.m3u8", name))
    assert (found[0], found[2]) == (200, SEGMENT)

    listing = json.loads(request(port, "GET", "/api/addons/acestream")[2])
    assert (listing["defined"], listing["sessions"]) == (True, 1)
    assert call(port, STOP_PATH, {"url": body["url"]}, token=True) == (
        200,
        {"ok": True, "stopped": True},
    )
    assert engine.sessions == set()
    assert request(port, "GET", body["url"])[0] == 410

    revoke = {"action": "revoke", "key": SECRET}
    assert call(port, "/api/secrets", revoke, token=True)[0] == 200
    assert call(port, addon_debrid.RESOLVE_PATH, RESOLVE, token=True)[0] == 409


def test_access_control_matches_the_neighbour_routes(server, engine, tmp_path):
    port, _known = server
    define(port, engine.origin)
    _, reader = device_tokens.create(tmp_path / "data", "tv")
    gateway = {crs.GATEWAY_HEADER: "1"}
    path = addon_debrid.RESOLVE_PATH
    assert call(port, path, RESOLVE)[0] == 401
    assert call(port, STOP_PATH, {})[0] == 401
    assert call(port, TEST_PATH, {}, bearer=reader)[0] == 401
    status, body = call(port, path, RESOLVE, bearer=reader, extra=gateway)
    assert status == 200
    # O player não manda cabeçalho: o bilhete é a credencial.
    assert request(port, "GET", body["url"], extra=gateway)[0] == 200
    forged = f"{ROUTE}x.1.y/index.m3u8"
    assert request(port, "GET", forged, extra=gateway)[0] == 403
    stop = {"url": body["url"]}
    assert call(port, STOP_PATH, stop, bearer=reader, extra=gateway)[0] == 200
    listing = "/api/addons/acestream"
    assert request(port, "GET", listing, extra=gateway)[0] == 401
    assert request(port, "GET", listing, extra=gateway, bearer=reader)[0] == 200


def test_gateway_lets_the_stop_through_but_not_the_test():
    caddy = Path(crs.__file__).parents[1] / "deploy/docker/Caddyfile"
    text = caddy.read_text(encoding="utf-8")
    block = text.split("@device_addons {", 1)[1].split("}", 1)[0]
    assert "/catalog/api/addons/acestream/stop" in block
    assert "acestream/test" not in text


def test_closing_the_connection_cancels(server, engine):
    port, _known = server
    define(port, engine.origin)
    engine.buffering = 10_000
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {crs.CONTROL_TOKEN_HEADER: crs.CONTROL_TOKEN}
    body = json.dumps(RESOLVE)
    connection.request("POST", addon_debrid.RESOLVE_PATH, body, headers)
    limit = time.monotonic() + 5
    while "playlist" not in engine.routes():
        assert time.monotonic() < limit
        time.sleep(0.02)
    connection.close()
    while not engine.stopped:
        assert time.monotonic() < limit
        time.sleep(0.02)
    assert engine.sessions == set()


def test_answer_that_nobody_received_ends_the_session(server, engine, monkeypatch):
    port, _known = server
    define(port, engine.origin)
    real = crs.json_response

    def lost(handler, payload, *args, **options):
        real(handler, payload, *args, **options)
        return False

    monkeypatch.setattr(crs, "json_response", lost)
    assert call(port, addon_debrid.RESOLVE_PATH, RESOLVE, token=True)[0] == 200
    assert wait_until(lambda: engine.stopped)
    # Resposta sem transmissão não tem o que encerrar.
    engine.faults["start"] = (500, {}, b"")
    assert call(port, addon_debrid.RESOLVE_PATH, RESOLVE, token=True)[0] == 502
    assert len(engine.stopped) == 1


@pytest.mark.parametrize("fails", [True, False])
def test_json_response_says_whether_it_was_delivered(fails):
    handler = SimpleNamespace(
        headers={},
        command="GET",
        wfile=io.BytesIO(),
        send_response=lambda *_a: None,
        send_header=lambda *_a: None,
        end_headers=lambda: None,
    )
    if fails:
        handler.wfile = SimpleNamespace(write=broken_pipe)
    assert crs.json_response(handler, {"ok": True}) is not fails


def broken_pipe(_data: bytes) -> None:
    raise BrokenPipeError


def wait_until(done: Callable[[], object]) -> bool:
    limit = threading.Event()
    for _ in range(500):
        if done():
            return True
        limit.wait(0.01)
    return False


def test_engine_address_and_ticket_do_not_leak(
    server, engine, tmp_path, capfd, monkeypatch
):
    port, _known = server
    events: list[str] = []
    monkeypatch.setattr(
        crs.iptv_events, "emit", lambda *_a, **fields: events.append(repr(fields))
    )
    define(port, engine.origin)
    seen: list[bytes] = []

    def post(path, body):
        raw = request(port, "POST", path, body, token=True)[2]
        seen.append(raw)
        return json.loads(raw)

    post(TEST_PATH, {})
    url = post(addon_debrid.RESOLVE_PATH, RESOLVE)["url"]
    seen.append(request(port, "GET", url)[2])
    engine.faults["start"] = (200, {}, {"error": f"falha em {engine.origin}"})
    post(addon_debrid.RESOLVE_PATH, RESOLVE)
    for path in (
        "/api/addons",
        "/api/addons/acestream",
        "/api/secrets",
        "/api/config-items?kind=secrets&audit=1",
        "/api/config-sync",
        "/api/operations/overview",
        "/addon/lan/manifest.json",
    ):
        status, _, raw = request(port, "GET", path, token=True)
        assert status == 200, path
        seen.append(raw)
    seen.append(json.dumps(iptv_diagnostics.build_report(manifests=[])).encode())
    log = "".join(capfd.readouterr()) + "".join(events)
    assert '"event": "access"' in log and "[bilhete]" in log
    assert any("[bilhete]" in event for event in events)
    everything = b"".join(seen).decode() + log
    vault = secret_store.path_for(tmp_path / "config")
    for file in tmp_path.rglob("*"):
        if file.is_file() and file != vault:
            everything += file.read_bytes().decode("utf-8", "replace")
    assert engine.origin in vault.read_text()
    assert engine.origin.removeprefix("http://") not in everything
    # O bilhete aparece só na resposta de quem o pediu.
    assert url[len(ROUTE) :].partition("/")[0] not in log


def test_sessions_are_safe_across_threads(client, engine):
    """Dois pedidos ao mesmo tempo não passam do limite."""
    codes: list[str] = []

    def run() -> None:
        try:
            client.start(ACE_ID)
            codes.append("ok")
        except EngineError as exc:
            codes.append(exc.code)

    threads = [threading.Thread(target=run) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert sorted(codes) == ["busy"] * 4 + ["ok"] * 2
    assert len(engine.sessions) == 2
