"""Servidores remotos (ADD-10) contra servidores sintéticos em HTTP local."""

from __future__ import annotations

import base64
import io
import json
import re
import sqlite3
import stat
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import addon_contract
import addon_fetch
import addon_hub
import addon_lists
import control_room_server as crs
import device_tokens
import pytest
import remote_http
import remote_media
import remote_plex
import remote_servers
import remote_webdav
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from addon_registry import AddonRegistry
from remote_servers import RemoteServers, RemoteStreamError
from support.media_server import (
    PASSWORD,
    PNG,
    VIDEO,
    Dav,
    Jellyfin,
    Plex,
    Reply,
    media_server,
    movie,
)
from test_control_room_http_contracts import request, server_for

TREE = {
    "Filmes": {
        "Lua.Cheia.2015.1080p.mkv": 700,
        "Lua.Cheia.2015.1080p.pt-BR.srt": 10,
        "Blade 2049 (2017).mp4": 800,
        ".oculto.mp4": 1,
        "leia-me.txt": 3,
    },
    "Séries": {
        "Mar & Sol": {
            "Season 01": {"S01E01.mkv": 5, "S01E02.mkv": 6},
            "Mar & Sol 1x03.mp4": 7,
            "Mar & Sol S01E02 720p.mp4": 8,
        }
    },
}


@pytest.fixture(autouse=True)
def lan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


class Setup:
    """O conjunto que o Control Room monta, sem o servidor HTTP."""

    def __init__(self, root: Path, **options: Any) -> None:
        self.clock = Clock()
        self.servers = RemoteServers(root, clock=self.clock, **options)
        self.lists = addon_lists.ListStore(root, clock=self.clock)
        fetch = self.servers.wrap(self.lists.wrap(addon_fetch.fetch))
        self.registry = AddonRegistry(root, fetch=fetch, clock=self.clock)
        self.hub = addon_hub.AddonHub(self.registry, fetch=fetch, clock=self.clock)

    def post(self, path: str, payload: object) -> tuple[int, dict[str, Any]]:
        return remote_servers.handle_post(
            self.servers, self.lists, self.hub, path, payload
        )

    def get(self, path: str, remote: str = "1", **query: str) -> dict[str, Any]:
        """Leitura como o Hub faz; ``remote=""`` é o cliente que não conhece o proxy."""
        _status, body = remote_servers.handle_get(
            self.hub,
            path,
            {name: [value] for name, value in {"remote": remote, **query}.items()},
        )
        return body

    def add(self, **payload: Any) -> str:
        status, body = self.post(remote_servers.ADD_PATH, {"name": "Casa", **payload})
        assert status == 200, body
        return str(body["addon"]["id"])

    def jellyfin(self, backend: Jellyfin, **extra: Any) -> str:
        form = {"url": backend.url, "username": "Ana", "password": PASSWORD}
        return self.add(kind="jellyfin", **{**form, **extra})

    def dav(self, backend: Dav, **extra: Any) -> str:
        login = {"username": "ana", "password": PASSWORD}
        url = f"{backend.url}{backend.root}/"
        return self.add(kind="webdav", url=url, **{**login, **extra})

    def items(self, addon: str, kind: str, row: str, **query: str) -> dict[str, Any]:
        return self.get(f"/api/addons/catalog/{addon}/{kind}/{row}", **query)

    def streams(self, kind: str, content: str) -> dict[str, Any]:
        return self.get(f"/api/addons/streams/{kind}/{quote(content, safe='')}")

    def read(self, url: str, range_header: str = "") -> tuple[Any, bytes]:
        ticket = url.split(remote_servers.ROUTE)[1].partition("/")[0]
        with self.servers.open(ticket, range_header) as stream:
            return stream, b"".join(stream.chunks())


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[Setup]:
    made = Setup(tmp_path)
    try:
        yield made
    finally:
        made.hub.close()


@pytest.fixture
def jellyfin() -> Iterator[Jellyfin]:
    with media_server(Jellyfin()) as backend:
        yield backend


@pytest.fixture
def dav() -> Iterator[Dav]:
    with media_server(Dav(TREE)) as backend:
        yield backend


@pytest.fixture
def plex() -> Iterator[Plex]:
    with media_server(Plex()) as backend:
        yield backend


TICKETS = re.compile(r"[0-9a-f]{10}\.\d+\.([A-Za-z0-9_-]+)\.[0-9a-f]{32}")


def tickets(*texts: object) -> list[list[Any]]:
    """O conteúdo de todo bilhete que aparece nos textos, decodificado."""
    found = []
    for item in texts:
        body = item.decode() if isinstance(item, bytes) else json.dumps(item)
        for packed in TICKETS.findall(body):
            raw = base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4))
            found.append(json.loads(zlib.decompress(raw)))
    return found


def follow(manifest_url: str, reference: str) -> str:
    """O endereço que o player pede para uma linha do manifesto."""
    return urljoin(f"http://hub.invalid{manifest_url}", reference)


# -- Jellyfin e Emby ---------------------------------------------------------------


@pytest.mark.parametrize("product", ["Jellyfin Server", ""])
def test_login_stores_only_the_token_and_lists_libraries(
    setup: Setup, tmp_path: Path, product: str
) -> None:
    with media_server(Jellyfin(product)) as backend:
        addon = setup.jellyfin(backend, url=f"{backend.url}/web/#/home")
        (row,) = setup.registry.public_list()
        label = "Jellyfin" if product else "Emby"
        assert row["description"] == f"{label} 12.4.0: 3 bibliotecas."
        rows = setup.get("/api/addons/catalogs")["catalogs"]
        assert [(item["type"], item["name"]) for item in rows] == [
            ("movie", "Filmes"),
            ("series", "Séries"),
            ("movie", "Tudo"),
            ("series", "Tudo"),
        ]
        scheme = "MediaBrowser " if product else "Emby "
        assert backend.calls[-1][3]["Authorization"].startswith(scheme)
    raw = (tmp_path / remote_servers.DB_NAME).read_bytes()
    assert PASSWORD.encode() not in raw and next(iter(backend.tokens)).encode() in raw
    assert stat.S_IMODE((tmp_path / remote_servers.DB_NAME).stat().st_mode) == 0o600
    assert setup.servers.public()[addon] == {
        "kind": "jellyfin",
        "user": "Ana",
        "credential": True,
        "api_key": False,
        "progress": True,
        "partial": False,
        "error": "",
    }


def test_catalog_pages_until_the_last_one_and_searches(setup: Setup) -> None:
    with media_server(Jellyfin(movies=230)) as backend:
        addon = setup.jellyfin(backend)
        skip, names = 0, []
        while True:
            page = setup.items(addon, "movie", "v1", skip=str(skip))
            names += [item["name"] for item in page["items"]]
            if not page["has_more"]:
                break
            skip = page["next_skip"]
        assert names == [f"Filme {number:04d}" for number in range(230)]
        first = setup.items(addon, "movie", "v1")["items"][0]
        assert first["release_info"] == "2000" and first["imdb_rating"] == "7.2"
        assert first["runtime"] == "10 min" and first["genres"] == ["Drama"]
        assert first["poster"].startswith(remote_servers.ROUTE)
        found = setup.items(addon, "movie", "v1", q="0123")["items"]
        assert [item["name"] for item in found] == ["Filme 0123"]
        assert setup.items(addon, "movie", "v1", skip="9" * 12)["items"]
        # Biblioteca que o manifesto não declara não vira pedido ao servidor.
        assert setup.items(addon, "movie", "outra")["error"]


def test_series_episodes_are_paged(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("remote_jellyfin._EPISODE_PAGE", 2)
    jellyfin.episodes[1]["LocationType"] = "Virtual"
    addon = setup.jellyfin(jellyfin)
    (item,) = setup.items(addon, "series", "v2")["items"]
    meta = setup.get(f"/api/addons/meta/series/{item['id']}")["meta"]
    assert [(v["season"], v["episode"], v["title"]) for v in meta["videos"]] == [
        (1, 1, "Episódio 1"),
        (1, 3, "Episódio 3"),
    ]
    assert meta["videos"][0]["thumbnail"].startswith(remote_servers.ROUTE)
    (stream,) = setup.streams("series", meta["videos"][0]["id"])["streams"]
    assert stream["playable"] and stream["web_ready"]


def test_direct_stream_keeps_the_range_and_the_subtitle(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    (stream,) = setup.streams("movie", item["id"])["streams"]
    assert stream["name"] == "Original 1080p" and stream["quality"] == "FHD"
    assert stream["size"] == len(VIDEO) and stream["expires"] is True
    assert stream["url"].endswith("/video.mp4")
    answer, body = setup.read(stream["url"], "bytes=10-19")
    assert (answer.status, body) == (206, VIDEO[10:20])
    assert answer.headers["Content-Range"] == f"bytes 10-19/{len(VIDEO)}"
    assert answer.headers["Content-Type"] == "video/mp4"
    # Cabeçalho que não é um trecho simples não chega ao servidor.
    answer, body = setup.read(stream["url"], "bytes=0-1,5-6")
    assert (answer.status, body) == (200, VIDEO)
    with pytest.raises(RemoteStreamError) as failure:
        setup.read(stream["url"], "bytes=999999-")
    assert failure.value.status == 416
    (subtitle,) = stream["subtitles"]
    assert subtitle["lang"] == "por"
    status, text = addon_hub.subtitle_response(setup.hub, {"url": [subtitle["url"]]})
    assert status == 200 and text.startswith("WEBVTT") and "Olá" in text
    answer, body = setup.read(item["poster"])
    assert body == PNG and answer.headers["Cache-Control"].startswith("private")


def test_converted_hls_hides_the_token_at_every_level(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    jellyfin.direct = False
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    converted, original = setup.streams("movie", item["id"])["streams"]
    assert converted["name"] == "Convertido pelo servidor 1080p"
    assert converted["web_ready"] and converted["url"].endswith("/video.m3u8")
    # O original segue na lista para o cliente que decodifica MKV.
    assert original["url"].endswith("/video.mkv") and not original["web_ready"]
    (token,) = jellyfin.tokens
    answer, master = setup.read(converted["url"])
    assert answer.headers["Content-Type"] == "application/vnd.apple.mpegurl"
    assert answer.headers["Content-Length"] == str(len(master))
    lines = master.decode().splitlines()
    assert re.fullmatch(r'#EXT-X-MEDIA:.*URI="\.\./[^"]+"', lines[1])
    # O endereço de outro servidor não vira bilhete.
    assert lines[3].startswith("../") and lines[4] == ""
    variant = follow(converted["url"], lines[3])
    _answer, media = setup.read(variant)
    segment = media.decode().splitlines()[2]
    answer, body = setup.read(follow(variant, segment))
    assert body == b"G" * 188 and answer.headers["Content-Type"] == "video/mp2t"
    _method, path, query, headers, _body = jellyfin.calls[-1]
    assert path.endswith("/hls1/main/0.ts") and query == {"runtimeTicks": "0"}
    assert token in headers["Authorization"]
    for text in (json.dumps([converted, original]), master.decode(), media.decode()):
        assert token not in text and "127.0.0.1" not in text


@pytest.mark.parametrize("product", ["Jellyfin Server", ""])
def test_no_ticket_carries_the_token(setup: Setup, product: str) -> None:
    """O bilhete é assinado e comprimido, não cifrado: quem o tem lê o conteúdo."""
    with media_server(Jellyfin(product)) as backend:
        backend.direct = False
        addon = setup.jellyfin(backend)
        (token,) = backend.tokens
        page = setup.items(addon, "movie", "v1")
        meta = setup.get(f"/api/addons/meta/movie/{page['items'][0]['id']}")
        found = setup.streams("movie", page["items"][0]["id"])
        master_url = found["streams"][0]["url"]
        master = setup.read(master_url)[1]
        variant_url = follow(master_url, master.decode().splitlines()[3])
        variant = setup.read(variant_url)[1]
        segment_url = follow(variant_url, variant.decode().splitlines()[2])
        assert setup.read(segment_url)[1] == b"G" * 188
        report = {
            "stream": master_url,
            "event": "pause",
            "position": 1,
            "duration": 9,
        }
        assert setup.post(remote_servers.PROGRESS_PATH, report)[0] == 200
        contents = tickets(page, meta, found, master, variant, report)
        paths = [content[1] for content in contents]
        for part in (
            "/master.m3u8",
            "/legenda.m3u8",
            "/main.m3u8",
            "0.ts",
            "/Stream.srt",
            "/Images/",
        ):
            assert any(part in path for path in paths), part
        assert token not in json.dumps(contents)
        assert "apikey" not in json.dumps(contents).lower().replace("_", "")
        # O token foi a cada um deles, só que no cabeçalho.
        for call in backend.calls[-4:]:
            assert token in call[3]["Authorization"] and token not in str(call[2])


def test_a_server_that_hides_the_token_elsewhere_gets_no_ticket(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    jellyfin.direct = False
    addon = setup.jellyfin(jellyfin)
    (token,) = jellyfin.tokens
    item = setup.items(addon, "movie", "v1")["items"][0]
    coded = quote(quote(token.replace("-", "%2D"), safe=""), safe="")
    answers = {
        # Parâmetro com outro nome: sai pelo valor, e a fonte continua.
        f"/v/master.m3u8?chave={coded}&a=1": ["/v/master.m3u8?a=1"],
        # No caminho não há o que limpar: a fonte não sai.
        f"/v/{token}/master.m3u8": [],
        f"/v/{coded}/master.m3u8": [],
    }
    for address, expected in answers.items():
        media = {"Id": "m1", "Container": "mkv", "TranscodingUrl": address}
        jellyfin.answers["/PlaybackInfo"] = Reply(200, {"MediaSources": [media]})
        streams = setup.streams("movie", item["id"])["streams"]
        found = [t[1] for t in tickets(streams) if "m3u8" in t[1]]
        assert found == expected, address
    # A sessão de reprodução também entra no bilhete, para o progresso.
    body = {"MediaSources": [{"Id": "m1"}], "PlaySessionId": token}
    jellyfin.answers["/PlaybackInfo"] = Reply(200, body)
    assert setup.streams("movie", item["id"])["streams"] == []


@pytest.mark.parametrize("prefix", ["", "/catalog"])
def test_hls_works_behind_the_gateway_prefix(
    setup: Setup, jellyfin: Jellyfin, prefix: str
) -> None:
    """O gateway publica ``/catalog/api/…`` e tira o prefixo ao encaminhar."""
    jellyfin.direct = False
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]

    def fetch(url: str) -> list[str]:
        path = urlsplit(url).path
        assert path.startswith(f"{prefix}{remote_servers.ROUTE}"), url
        return setup.read(path.removeprefix(prefix))[1].decode().splitlines()

    master_url = f"https://casa.invalid{prefix}{stream}"
    master = fetch(master_url)
    subtitles = re.search(r'URI="([^"]+)"', master[1])
    assert subtitles is not None
    jellyfin.answers["/legenda.m3u8"] = Reply(
        200, b"#EXTM3U\nl.vtt\n", "application/x-mpegurl"
    )
    assert fetch(urljoin(master_url, subtitles[1]))[1].startswith("../")
    variant_url = urljoin(master_url, master[3])
    segment = fetch(variant_url)[2]
    assert fetch(urljoin(variant_url, segment)) == ["G" * 188]


def test_progress_follows_the_playing_stream(setup: Setup, jellyfin: Jellyfin) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]
    # Fechar no dia seguinte um filme pausado ainda grava onde ele parou.
    setup.clock.now += remote_servers.TICKET_SECONDS + 1
    with pytest.raises(RemoteStreamError, match="vencido"):
        setup.read(stream)
    for event, route in (
        ("start", "/Sessions/Playing"),
        ("pause", "/Sessions/Playing/Progress"),
        ("stop", "/Sessions/Playing/Stopped"),
    ):
        body = {
            "stream": f"http://hub.invalid{stream}",
            "event": event,
            "position": 12.5,
            "duration": 600,
        }
        assert setup.post(remote_servers.PROGRESS_PATH, body) == (
            200,
            {"ok": True, "saved": True},
        )
        sent = jellyfin.positions[route]
        assert sent["ItemId"] == "filme0000" and sent["PositionTicks"] == 125_000_000
        assert sent["PlaySessionId"] == "s1" and sent["IsPaused"] is (event == "pause")


@pytest.mark.parametrize("product", ["Jellyfin Server", ""])
def test_api_key_writes_the_position_in_the_user_data(
    setup: Setup, product: str
) -> None:
    with media_server(Jellyfin(product)) as backend:
        backend.users.append({"Id": "u2", "Name": "Bia"})
        access = {"username": "", "password": "", "api_key": backend.api_key}
        body = {"kind": "jellyfin", "name": "x", "url": backend.url, **access}
        status, answer = setup.post(remote_servers.ADD_PATH, body)
        assert status == 502 and "nome de um usuário" in answer["error"]
        addon = setup.jellyfin(backend, **{**access, "username": " ana "})
        assert setup.servers.public()[addon]["api_key"] is True
        item = setup.items(addon, "movie", "v1")["items"][0]
        stream = setup.streams("movie", item["id"])["streams"][0]["url"]
        report = {"stream": stream, "event": "start", "position": 1, "duration": 100}
        setup.post(remote_servers.PROGRESS_PATH, report)
        assert backend.positions == {}
        setup.post(remote_servers.PROGRESS_PATH, {**report, "event": "pause"})
        setup.post(
            remote_servers.PROGRESS_PATH, {**report, "event": "stop", "position": 95}
        )
        ((path, sent),) = backend.positions.items()
        assert path == (
            "/UserItems/filme0000/UserData"
            if product
            else "/Users/u1/Items/filme0000/UserData"
        )
        assert sent == {"PlaybackPositionTicks": 0, "Played": True}
        # A chave é do dono: remover não a encerra.
        setup.post("/api/addons/remove", {"id": addon})
        assert "/Sessions/Logout" not in backend.paths()


def test_expired_token_asks_for_a_new_login_and_recovers(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]
    jellyfin.expire()
    page = setup.items(addon, "movie", "v1")
    assert page["ok"] is False and "entre de novo" in page["error"]
    assert setup.registry.get(addon).last_error == remote_http.AUTH
    with pytest.raises(RemoteStreamError, match="entre de novo") as failure:
        setup.read(stream)
    assert failure.value.status == 502
    status, body = setup.post(remote_servers.TEST_PATH, {"id": addon})
    assert status == 502 and body["auth"] is True
    assert "entre de novo" in setup.servers.public()[addon]["error"]

    login = {"id": addon, "username": "Ana", "password": "errada"}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 502
    status, body = setup.post(
        remote_servers.LOGIN_PATH, {**login, "password": PASSWORD}
    )
    assert status == 200 and body["addon"]["health"] == "ok"
    assert setup.servers.public()[addon]["error"] == ""
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]
    assert setup.read(stream)[1] == VIDEO
    assert setup.post(remote_servers.TEST_PATH, {"id": addon})[1]["server"] == {
        "product": "Jellyfin",
        "version": "12.4.0",
        "libraries": ["Filmes", "Séries", "Tudo"],
    }


def test_changing_the_account_invalidates_every_old_ticket(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]
    subtitle = stream["subtitles"][0]["url"]
    report = {"stream": stream["url"], "event": "pause", "position": 1, "duration": 9}
    assert addon_hub.subtitle_response(setup.hub, {"url": [subtitle]})[0] == 200
    cache = setup.registry.cache_dir(addon)
    cache.mkdir(parents=True)
    (cache / "atrasada.json").write_text("{}")

    login = {"id": addon, "username": "Ana", "password": PASSWORD}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    assert not cache.exists()
    asked = len(jellyfin.calls)
    for url in (stream["url"], item["poster"], item["background"]):
        with pytest.raises(RemoteStreamError, match="bilhete inválido"):
            setup.read(url)
    assert addon_hub.subtitle_response(setup.hub, {"url": [subtitle]})[0] == 502
    assert setup.post(remote_servers.PROGRESS_PATH, report)[0] == 403
    assert len(jellyfin.calls) == asked and jellyfin.positions == {}
    # Os novos funcionam.
    item = setup.items(addon, "movie", "v1")["items"][0]
    assert setup.read(item["poster"])[1] == PNG


@pytest.mark.parametrize("read", ["catalog", "search"])
def test_a_late_write_from_the_old_account_is_never_read(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    """A gravação para depois da última conferência, e só anda após a troca."""
    jellyfin.users.append({"Id": "u2", "Name": "Bia"})
    jellyfin.movies_of["u2"] = [movie(1, Name="Filme da Bia")]
    addon = setup.jellyfin(jellyfin)

    def names() -> list[str]:
        if read == "catalog":
            page = setup.items(addon, "movie", "v1")
            return [item["name"] for item in page["items"]]
        rows = setup.get("/api/addons/search", q="Filme")["rows"]
        return [item["name"] for row in rows for item in row["items"]]

    before = names()
    assert "Filme 0000" in before
    reached, resume, written = (threading.Event() for _ in range(3))
    write = setup.hub._cache_write

    def paused(*args: Any) -> None:
        reached.set()
        assert resume.wait(10)
        write(*args)
        written.set()

    monkeypatch.setattr(setup.hub, "_cache_write", paused)
    # O servidor só responde quando o teste manda: o prazo sempre passa antes.
    jellyfin.waits["/Items"] = threading.Event()
    with monkeypatch.context() as patch:
        patch.setitem(addon_hub._TIMEOUTS, "catalog", 0.05)
        assert names() == []
    jellyfin.waits["/Items"].set()
    assert reached.wait(10)
    login = {"id": addon, "username": "Bia", "password": PASSWORD}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    resume.set()
    assert written.wait(10)
    assert set(names()) == {"Filme da Bia"}


def test_a_late_manifest_from_the_old_account_is_discarded(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    jellyfin.users.append({"Id": "u2", "Name": "Bia"})
    jellyfin.views_of["u2"] = [
        {"Id": "v9", "Name": "Da Bia", "CollectionType": "movies"}
    ]
    addon = setup.jellyfin(jellyfin)
    load = setup.registry._load_manifest
    reached, resume = threading.Event(), threading.Event()

    def paused(url: str) -> dict[str, Any]:
        found = load(url)
        reached.set()
        assert resume.wait(10)
        return found

    setup.registry._load_manifest = paused  # type: ignore[method-assign]
    late = threading.Thread(target=setup.registry.refresh, args=(addon,))
    late.start()
    assert reached.wait(10)
    login = {"id": addon, "username": "Bia", "password": PASSWORD}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    resume.set()
    late.join(10)
    rows = setup.get("/api/addons/catalogs")["catalogs"]
    assert [row["name"] for row in rows] == ["Da Bia"]


def test_the_new_generation_waits_for_the_swap_to_finish(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    """O registro muda antes do ``commit``: quem lê ali não vê a conta anterior."""
    jellyfin.users.append({"Id": "u2", "Name": "Bia"})
    jellyfin.movies_of["u2"] = [movie(1, Name="Filme da Bia")]
    addon = setup.jellyfin(jellyfin)
    replace = setup.registry.replace
    waiting = threading.Event()

    class Lock:
        """A trava de verdade, que avisa quando alguém chega nela."""

        def __init__(self) -> None:
            self.real = threading.Lock()

        def __enter__(self) -> None:
            if self.real.locked():
                waiting.set()
            self.real.acquire()

        def __exit__(self, *_exc: object) -> None:
            self.real.release()

    setup.servers._swapping = Lock()  # type: ignore[assignment]
    found: list[str] = []
    readers: list[threading.Thread] = []

    def published(*args: Any) -> dict[str, Any]:
        done = replace(*args)

        def read() -> None:
            page = setup.items(addon, "movie", "v1")
            found.extend(item["name"] for item in page["items"])

        readers.append(threading.Thread(target=read))
        readers[0].start()
        # O leitor já tem a URL nova e está parado: o ``commit`` ainda não saiu.
        assert waiting.wait(10)
        return done

    setup.registry.replace = published  # type: ignore[method-assign]
    login = {"id": addon, "username": "Bia", "password": PASSWORD}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    readers[0].join(10)
    assert found == ["Filme da Bia"]


def state(setup: Setup, addon: str) -> tuple[Any, ...]:
    """Tudo que uma troca de conta muda, no banco dos servidores e no registro."""
    with closing(sqlite3.connect(setup.servers.db_path)) as connection:
        server = connection.execute("SELECT * FROM servers").fetchall()
        files = connection.execute("SELECT * FROM files ORDER BY id").fetchall()
    row = setup.registry.get(addon)
    return server, files, row.url, row.manifest


def test_login_never_fails_after_the_swap(setup: Setup, jellyfin: Jellyfin) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    before, sessions = state(setup, addon), dict(jellyfin.tokens)
    login = {"id": addon, "username": "Ana", "password": PASSWORD}
    # As bibliotecas falham antes da troca: nada muda.
    jellyfin.answers["/UserViews"] = Reply(503)
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 502
    assert state(setup, addon) == before and jellyfin.tokens == sessions
    assert setup.read(item["poster"])[1] == PNG
    # Respondem uma vez e caem: a troca não depende de outra leitura.
    replies = iter([None])
    jellyfin.answers["/UserViews"] = lambda: next(replies, Reply(503))
    status, body = setup.post(remote_servers.LOGIN_PATH, login)
    assert status == 200 and body["addon"]["catalogs"] == 4
    assert len(jellyfin.tokens) == 1 and jellyfin.tokens != sessions
    del jellyfin.answers["/UserViews"]
    assert setup.items(addon, "movie", "v1")["ok"] is True


def test_webdav_login_reads_the_folder_before_the_swap(setup: Setup, dav: Dav) -> None:
    addon = setup.dav(dav)
    before = state(setup, addon)
    login = {"id": addon, "username": "ana", "password": PASSWORD}
    # A raiz abre na conferência e cai na leitura da pasta.
    replies = iter([None])
    dav.answers["/dav"] = lambda: next(replies, Reply(503))
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 502
    assert state(setup, addon) == before
    del dav.answers["/dav"]
    dav.tree = {"Novo (2020).mp4": 1}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    (item,) = setup.items(addon, "movie", "filmes")["items"]
    assert item["name"] == "Novo (2020)"


@pytest.mark.parametrize("broken", ["registry", "commit", "removed"])
def test_a_swap_that_cannot_be_saved_changes_nothing(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    addon = setup.jellyfin(jellyfin)
    before, sessions = state(setup, addon), dict(jellyfin.tokens)
    login = {"id": addon, "username": "Ana", "password": PASSWORD}
    if broken == "removed":
        with closing(sqlite3.connect(setup.registry.db_path)) as connection:
            connection.execute("DELETE FROM addons")
            connection.commit()
        assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 400
        assert jellyfin.tokens == sessions
        return
    if broken == "registry":

        def refuse(*_args: Any) -> Any:
            raise sqlite3.OperationalError("disco cheio")

        monkeypatch.setattr(setup.registry, "replace", refuse)
    else:
        connect = setup.servers._connect

        @contextmanager
        def failing() -> Iterator[sqlite3.Connection]:
            with connect() as connection:
                yield connection
                changed = connection.total_changes
                if changed:
                    raise sqlite3.OperationalError("disco cheio")

        monkeypatch.setattr(setup.servers, "_connect", failing)
    with pytest.raises(sqlite3.OperationalError):
        setup.post(remote_servers.LOGIN_PATH, login)
    monkeypatch.undo()
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    assert state(setup, addon) == before and jellyfin.tokens == sessions
    assert setup.items(addon, "movie", "v1")["ok"] is True


def test_a_slow_answer_from_the_old_account_is_asked_again(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    addon = setup.jellyfin(jellyfin)
    jellyfin.waits["/Items"] = threading.Event()
    fetch = setup.servers.wrap(addon_fetch.fetch)
    base = setup.servers.base_url(addon.removeprefix("servidor."))
    found: list[bytes] = []
    reader = threading.Thread(
        target=lambda: found.append(
            fetch(f"{base}/catalog/movie/v1.json", limit=1, timeout=5)[0]
        )
    )
    reader.start()
    while "/Items" not in jellyfin.paths():
        time.sleep(0.01)
    login = {"id": addon, "username": "Ana", "password": PASSWORD}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    jellyfin.waits["/Items"].set()
    reader.join(5)
    poster = json.loads(found[0])["metas"][0]["poster"]
    assert jellyfin.paths().count("/Items") == 2
    assert setup.read(poster)[1] == PNG


def test_a_failed_login_closes_the_new_session_and_keeps_the_old(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    addon = setup.jellyfin(jellyfin)
    before = dict(jellyfin.tokens)
    item = setup.items(addon, "movie", "v1")["items"][0]
    login = {"id": addon, "username": "Ana", "password": PASSWORD}

    def still_the_old_one() -> None:
        assert jellyfin.tokens == before
        assert setup.read(item["poster"])[1] == PNG
        assert setup.items(addon, "movie", "v1")["ok"] is True

    # A validação falha.
    views, jellyfin.views = jellyfin.views, []
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 400
    jellyfin.views = views
    still_the_old_one()
    # A resposta do login não serve.
    users, jellyfin.users = jellyfin.users, [{"Id": "../x", "Name": "Ana"}]
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 502
    jellyfin.users = users
    still_the_old_one()
    # A gravação falha.
    trigger = "CREATE TRIGGER cheio BEFORE UPDATE OF credential ON servers "
    with closing(sqlite3.connect(setup.servers.db_path)) as connection:
        connection.execute(trigger + "BEGIN SELECT RAISE(ABORT, 'disco'); END")
        connection.commit()
        with pytest.raises(sqlite3.IntegrityError):
            setup.post(remote_servers.LOGIN_PATH, login)
        still_the_old_one()
        connection.execute("DROP TRIGGER cheio")
        connection.commit()
    # O servidor foi removido enquanto o login acontecia.
    check = setup.servers._check

    def removed(connector: Any) -> Any:
        found = check(connector)
        setup.servers.forget(addon)
        return found

    monkeypatch.setattr(setup.servers, "_check", removed)
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 400
    assert jellyfin.tokens == {}


def test_two_logins_at_once_leave_one_session(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    addon = setup.jellyfin(jellyfin)
    login = {"id": addon, "username": "Ana", "password": PASSWORD}
    both = threading.Barrier(2, timeout=5)
    check = setup.servers._check

    def together(connector: Any) -> Any:
        found = check(connector)
        both.wait()
        return found

    monkeypatch.setattr(setup.servers, "_check", together)
    threads = [
        threading.Thread(target=setup.servers.login, args=(login, setup.registry))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert len(jellyfin.tokens) == 1
    assert setup.items(addon, "movie", "v1")["ok"] is True


def test_concurrent_additions_respect_the_limit(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(remote_servers, "MAX_SERVERS", 2)
    setup.jellyfin(jellyfin)
    both = threading.Barrier(3, timeout=5)
    check = setup.servers._check

    def together(connector: Any) -> Any:
        found = check(connector)
        both.wait()
        return found

    monkeypatch.setattr(setup.servers, "_check", together)
    form = {
        "kind": "jellyfin",
        "name": "Casa",
        "url": jellyfin.url,
        "username": "Ana",
        "password": PASSWORD,
    }
    answers: list[tuple[int, dict[str, Any]]] = []
    threads = [
        threading.Thread(
            target=lambda: answers.append(setup.post(remote_servers.ADD_PATH, form))
        )
        for _ in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert sorted(status for status, _body in answers) == [200, 400, 400]
    assert all("limite de 2" in b["error"] for s, b in answers if s == 400)
    # A sessão das recusadas foi encerrada na origem.
    assert len(setup.servers.public()) == 2 and len(jellyfin.tokens) == 2


def test_older_clients_get_no_relative_address(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    """Sem ``remote=1``, só sai o que todo aplicativo abre."""
    addon = setup.jellyfin(jellyfin)
    known = setup.items(addon, "movie", "v1")["items"][0]
    assert known["poster"].startswith(remote_servers.ROUTE)
    (series,) = setup.items(addon, "series", "v2")["items"]
    old = [
        setup.items(addon, "movie", "v1", remote=""),
        setup.items(addon, "movie", "v1", remote="0", q="0001"),
        setup.get("/api/addons/search", remote="", q="Filme"),
        setup.get(f"/api/addons/meta/movie/{known['id']}", remote=""),
        setup.get(f"/api/addons/meta/series/{series['id']}", remote=""),
        setup.get(f"/api/addons/streams/movie/{known['id']}", remote=""),
    ]
    assert remote_servers.ROUTE not in json.dumps(old)
    assert "%2Fapi%2Faddons%2Fremote" not in json.dumps(old)
    assert old[0]["items"][0]["poster"] == "" and old[0]["items"][0]["name"]
    assert len(old[4]["meta"]["videos"]) == 3
    (stream,) = old[5]["streams"]
    assert stream["playable"] is False and "url" not in stream
    assert "atualize o aplicativo" in stream["reason"]
    # A fonte de um addon comum passa como veio, na frente da que não abre.
    body = {
        "streams": [
            {"url": known["poster"], "playable": True},
            # Fonte que se resolve depois (debrid) já vem na frente do torrent.
            {"kind": "infoHash", "playable": False},
            {"url": "https://cdn.invalid/a.mp4", "playable": True},
        ]
    }
    remote_servers._for_older_clients(body)
    assert [item.get("url", item.get("reason")) for item in body["streams"]] == [
        None,
        "https://cdn.invalid/a.mp4",
        remote_servers.OUTDATED_REASON,
    ]


def test_testing_a_new_server_saves_nothing_and_closes_its_session(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    body = {
        "kind": "jellyfin",
        "url": jellyfin.url,
        "username": "Ana",
        "password": PASSWORD,
    }
    assert setup.post(remote_servers.TEST_PATH, body)[0] == 200
    assert jellyfin.tokens == {} and setup.servers.public() == {}
    # Cada login é um aparelho: o teste não derruba a sessão já guardada.
    setup.jellyfin(jellyfin)
    devices = {
        re.search(r'DeviceId="([^"]+)"', call[3]["Authorization"])[1]  # type: ignore[index]
        for call in jellyfin.calls
        if call[1] == "/Users/AuthenticateByName"
    }
    assert len(devices) == 2


def test_removing_revokes_the_token_and_erases_everything(
    setup: Setup, jellyfin: Jellyfin, tmp_path: Path
) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    (token,) = jellyfin.tokens
    assert setup.post("/api/addons/remove", {"id": addon})[0] == 200
    assert jellyfin.tokens == {} and setup.servers.public() == {}
    for path in tmp_path.rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            assert token.encode() not in raw and jellyfin.url.encode() not in raw
    with pytest.raises(RemoteStreamError, match="bilhete inválido"):
        setup.read(item["poster"])
    assert setup.servers.forget(addon) is False


def test_removing_works_with_the_server_offline(setup: Setup) -> None:
    with media_server(Jellyfin()) as backend:
        addon = setup.jellyfin(backend)
    assert setup.post("/api/addons/remove", {"id": addon})[0] == 200
    assert setup.servers.public() == {}


def test_stream_without_a_session_and_with_the_server_offline(setup: Setup) -> None:
    with media_server(Jellyfin()) as backend:
        addon = setup.jellyfin(backend)
        item = setup.items(addon, "movie", "v1")["items"][0]
        media = {"MediaSources": [{"Id": "m1", "Container": "m/4"}]}
        backend.answers["/PlaybackInfo"] = Reply(200, media)
        (stream,) = setup.streams("movie", item["id"])["streams"]
        assert stream["url"].endswith("/video.mp4") and stream["size"] is None
        report = {
            "stream": stream["url"],
            "event": "stop",
            "position": 0,
            "duration": 0,
        }
        assert setup.post(remote_servers.PROGRESS_PATH, report)[0] == 200
        assert "PlaySessionId" not in backend.positions["/Sessions/Playing/Stopped"]
    with pytest.raises(RemoteStreamError, match="conectar ao servidor") as failure:
        setup.read(stream["url"])
    assert failure.value.status == 502


def test_deleted_item_is_not_a_server_failure(setup: Setup, jellyfin: Jellyfin) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]
    jellyfin.movies.clear()
    assert setup.get(f"/api/addons/meta/movie/{item['id']}")["meta"] is None
    gone = setup.streams("movie", item["id"])
    assert gone["streams"] == [] and gone["addons"][0]["status"] == "ok"
    assert setup.registry.get(addon).failures == 0
    jellyfin.answers["/stream."] = Reply(404)
    with pytest.raises(RemoteStreamError, match="não existe mais") as failure:
        setup.read(stream)
    assert failure.value.status == 404


def test_slow_server_times_out_and_the_catalog_arrives_later(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    addon = setup.jellyfin(jellyfin)
    monkeypatch.setitem(addon_hub._TIMEOUTS, "catalog", 0.2)
    jellyfin.waits["/Items"] = threading.Event()
    page = setup.items(addon, "movie", "v1")
    assert page["unanswered"][0]["status"] == "timeout"
    assert page["unanswered"][0]["pending"] is True
    jellyfin.waits["/Items"].set()
    monkeypatch.setitem(addon_hub._TIMEOUTS, "catalog", 5.0)
    assert len(setup.items(addon, "movie", "v1")["items"]) == 3
    monkeypatch.setattr(remote_servers, "QUERY_SECONDS", 0.1)
    jellyfin.waits["/Sessions"] = threading.Event()
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]
    report = {"stream": stream, "event": "stop", "position": 1, "duration": 2}
    status, body = setup.post(remote_servers.PROGRESS_PATH, report)
    assert (status, body["error"]) == (502, "o servidor não respondeu a tempo")


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (Reply(200, b"{"), "não respondeu como o servidor escolhido"),
        (Reply(200, b"[" * 3000), "não respondeu como o servidor escolhido"),
        (Reply(200, {"Version": "1"}), "não respondeu como o servidor escolhido"),
        (Reply(200, b"x", Content_Length=str(2**40)), "passou do limite"),
        (Reply(429), "pediu para esperar"),
        (Reply(503), "HTTP 503"),
        (Reply(302, Location="//["), "endereço bloqueado"),
        (Reply(302, Location="https://10.0.0.1/"), "endereço bloqueado"),
        (Reply(302, Location="/System/Info/Public"), "vezes demais"),
    ],
)
def test_bad_answers_have_a_reason_and_leave_nothing(
    setup: Setup, jellyfin: Jellyfin, answer: Reply, message: str
) -> None:
    jellyfin.answers["/System/Info/Public"] = answer
    body = {
        "kind": "jellyfin",
        "name": "Casa",
        "url": jellyfin.url,
        "username": "Ana",
        "password": PASSWORD,
    }
    status, found = setup.post(remote_servers.ADD_PATH, body)
    assert status == 502 and message in found["error"], found
    assert setup.servers.public() == {} and setup.registry.all() == []


def test_a_login_is_never_repeated_in_another_address(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    jellyfin.answers["/Users/AuthenticateByName"] = Reply(307, Location="/outro")
    body = {
        "kind": "jellyfin",
        "name": "Casa",
        "url": jellyfin.url,
        "username": "Ana",
        "password": PASSWORD,
    }
    status, found = setup.post(remote_servers.ADD_PATH, body)
    assert status == 502 and "endereço final" in found["error"]
    assert "/outro" not in jellyfin.paths()
    jellyfin.answers["/Users/AuthenticateByName"] = Reply(200, {"User": {"Id": "u1"}})
    assert "não respondeu como" in setup.post(remote_servers.ADD_PATH, body)[1]["error"]


def test_malformed_payloads_from_the_server(setup: Setup, jellyfin: Jellyfin) -> None:
    addon = setup.jellyfin(jellyfin)
    (token,) = jellyfin.tokens
    jellyfin.movies = [
        {"Id": "a/b", "Name": "id ruim"},
        {"Id": "ok", "Name": f"\ud800 {token}", "Genres": [1], "RunTimeTicks": "x"},
        movie(1, Name=None, ProductionYear=True, CommunityRating=True),
    ]
    items = setup.items(addon, "movie", "v1")["items"]
    assert [item["name"] for item in items] == ["Sem título"]
    jellyfin.answers["/Items"] = Reply(200, {"Items": None})
    assert setup.items(addon, "movie", "v1")["ok"] is False
    jellyfin.answers = {"/PlaybackInfo": Reply(500)}
    found = setup.streams("movie", items[0]["id"])
    assert found["streams"] == [] and found["addons"][0]["status"] == "http_500"


# -- endereço e bilhete ----------------------------------------------------------------


def test_a_local_server_needs_the_explicit_permission(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STREAMWORKS_ADDON_ALLOWED_HOSTS")
    for url in (jellyfin.url, jellyfin.url.replace("http:", "https:")):
        status, body = setup.post(
            remote_servers.ADD_PATH,
            {"kind": "jellyfin", "name": "x", "url": url, "username": "Ana"},
        )
        assert status == 502 and "STREAMWORKS_ADDON_ALLOWED_HOSTS" in body["error"]
    assert jellyfin.calls == []


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {"kind": "smb", "name": "x"},
        {"kind": "jellyfin", "name": ""},
        {"kind": "jellyfin", "name": "x", "url": 3},
        {"kind": "jellyfin", "name": "x", "url": "ftp://a"},
        {"kind": "jellyfin", "name": "x", "url": "https://a:porta"},
        {"kind": "jellyfin", "name": "x", "url": "https://ana:1@a"},
        {"kind": "jellyfin", "name": "x", "url": "https://é.invalid"},
        {"kind": "jellyfin", "name": "x", "url": "https://a.invalid"},
        {
            "kind": "jellyfin",
            "name": "x",
            "url": "https://a.invalid",
            "username": "a\n",
        },
        {"kind": "jellyfin", "name": "x", "url": "https://a.invalid", "api_key": 'a"b'},
        {"kind": "webdav", "name": "x", "url": "https://a.invalid", "username": "a:b"},
        {"kind": "plex", "name": "x", "flow": "nenhum"},
    ],
)
def test_refused_forms(setup: Setup, payload: Any) -> None:
    status, body = setup.post(remote_servers.ADD_PATH, payload)
    assert status == 400 and body["error"], body


def test_unknown_servers_and_the_limit(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    ghost = "servidor.0123456789"
    for path in (remote_servers.TEST_PATH, remote_servers.LOGIN_PATH):
        assert setup.post(path, {"id": ghost})[0] == 400
        assert setup.post(path, {"id": "lista.0123456789"})[0] == 400
    assert setup.post("/api/addons/refresh", {"id": ghost})[0] == 400
    assert setup.post("/api/addons/remove", {"id": ghost})[0] == 404
    monkeypatch.setattr(remote_servers, "MAX_SERVERS", 0)
    status, body = setup.post(remote_servers.ADD_PATH, {"kind": "plex", "name": "x"})
    assert status == 400 and "limite de 0" in body["error"]


def test_nothing_is_left_when_the_addon_cannot_be_installed(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(addon_contract, "MAX_ADDONS", 0)
    body = {
        "kind": "jellyfin",
        "name": "Casa",
        "url": jellyfin.url,
        "username": "Ana",
        "password": PASSWORD,
    }
    assert setup.post(remote_servers.ADD_PATH, body)[0] == 400
    jellyfin.views = []
    status, found = setup.post(remote_servers.ADD_PATH, body)
    assert status == 400 and "não tem biblioteca" in found["error"]
    assert setup.servers.public() == {} and jellyfin.tokens == {}


def test_tickets_cannot_be_forged_or_reused(setup: Setup, jellyfin: Jellyfin) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    (stream,) = setup.streams("movie", item["id"])["streams"]
    ticket = stream["url"][len(remote_servers.ROUTE) :].split("/")[0]
    key, expires, payload, signature = ticket.split(".")
    for forged in (
        "",
        "a.b.c",
        f"{key}.{int(expires) + 1}.{payload}.{signature}",
        f"0123456789.{expires}.{payload}.{signature}",
        f"{key}.{expires}.{payload[:-1]}.{signature}",
    ):
        with pytest.raises(RemoteStreamError, match="bilhete inválido") as failure:
            setup.servers.open(forged)
        assert failure.value.status == 403
    # O bilhete de vídeo não serve à rota de legenda, nem o de capa ao progresso.
    for url in (stream["url"], stream["url"].replace(key, "0123456789")):
        with pytest.raises(AddonFetchError, match="http_403"):
            setup.servers.wrap(addon_fetch.fetch)(url, limit=10, timeout=1)
    good = {"stream": stream["url"], "event": "pause", "position": 1, "duration": 2}
    for change in (
        {"stream": item["poster"]},
        {"stream": "/api/addons/remote/"},
        {"stream": None},
        {"event": "fim"},
        {"position": -1},
        {"position": True},
        {"duration": float("nan")},
        {"duration": "10"},
    ):
        assert setup.post(remote_servers.PROGRESS_PATH, {**good, **change})[0] == 400
    forged = {**good, "stream": stream["url"].replace(key, "0123456789")}
    assert setup.post(remote_servers.PROGRESS_PATH, forged)[0] == 403


def test_the_proxy_never_serves_markup_from_our_origin(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]
    page = b"<script>1</script>"
    jellyfin.answers["/stream."] = Reply(200, page, "text/html")
    answer, _body = setup.read(stream)
    assert answer.headers["Content-Type"] == "application/octet-stream"
    assert answer.headers["X-Content-Type-Options"] == "nosniff"
    jellyfin.answers["/Images/"] = Reply(200, page, "image/svg+xml")
    with pytest.raises(RemoteStreamError, match="não é uma imagem"):
        setup.read(item["poster"])
    huge = str(remote_servers.IMAGE_LIMIT + 1)
    jellyfin.answers["/Images/"] = Reply(200, b"x", "image/png", Content_Length=huge)
    with pytest.raises(RemoteStreamError, match="passou do limite"):
        setup.read(item["poster"])
    jellyfin.answers["/stream."] = Reply(200, page, "application/x-mpegurl")
    with pytest.raises(RemoteStreamError, match="não respondeu como"):
        setup.read(stream)


def test_a_redirect_never_reaches_another_allowed_private_host(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A permissão de rede local é da origem conectada, não da lista do dono."""
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1 localhost")
    addon = setup.jellyfin(jellyfin)
    item = setup.items(addon, "movie", "v1")["items"][0]
    stream = setup.streams("movie", item["id"])["streams"][0]["url"]
    with media_server(Jellyfin()) as neighbour:
        for target in (
            # Outro host liberado, outra porta do mesmo host e https na rede local.
            neighbour.url.replace("127.0.0.1", "localhost"),
            neighbour.url,
            neighbour.url.replace("http:", "https:"),
        ):
            jellyfin.answers["/stream."] = Reply(302, Location=f"{target}/arquivo")
            with pytest.raises(RemoteStreamError, match="endereço bloqueado"):
                setup.read(stream, "bytes=0-9")
        assert neighbour.calls == []
    # Na própria origem o salto vale, com a credencial.
    jellyfin.answers = {
        "/stream.": Reply(302, Location="/arquivo"),
        "/arquivo": Reply(200, b"video", "video/mp4"),
    }
    assert setup.read(stream)[1] == b"video"
    assert "Token=" in jellyfin.calls[-1][3]["Authorization"]


def test_a_redirect_to_a_public_host_loses_the_credential(
    jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    jellyfin.answers["/filme"] = Reply(302, Location="https://cdn.invalid/arquivo")
    addresses = {"cdn.invalid": "93.184.216.34"}
    hops: list[tuple[str, dict[str, str]]] = []
    real = remote_http._send

    def send(method: str, url: str, headers: Any, *args: Any, **options: Any) -> Any:
        hops.append((url, dict(headers)))
        if "cdn.invalid" in url:
            # A checagem é a de verdade; só a conexão com a internet não existe.
            addon_fetch.checked_address(
                url, allowed=options["allowed"], resolver=options["resolver"]
            )
            url = f"{jellyfin.url}/publico"
            options["allowed"] = frozenset({"127.0.0.1"})
        return real(method, url, headers, *args, **options)

    monkeypatch.setattr(remote_http, "_send", send)
    client = remote_http.Client(
        jellyfin.url,
        {"Authorization": "segredo"},
        resolver=lambda host, _port: [addresses.get(host, host)],
    )
    jellyfin.answers["/publico"] = Reply(200, b"video")
    with client.exchange(
        "GET", "/filme", client.deadline(5), headers={"Range": "bytes=0-9"}
    ) as answer:
        assert answer.body(10) == b"video"
    assert hops[0][1]["Authorization"] == "segredo"
    assert hops[1] == ("https://cdn.invalid/arquivo", {"Range": "bytes=0-9"})
    # O mesmo nome apontando para dentro é barrado.
    addresses["cdn.invalid"] = "10.0.0.5"
    with pytest.raises(AddonFetchError, match="blocked"):
        client.exchange("GET", "/filme", client.deadline(5))


BAD_ADDRESSES = [
    "https://bad.invalid:oops/x",
    "https://bad.invalid:99999/x",
    f"https://{'a' * 70}.invalid/x",
    "https://a..b/x",
    "https://[x",
    "/caf\u00e9",
]


@pytest.mark.parametrize("target", BAD_ADDRESSES)
def test_a_malformed_redirect_is_blocked(jellyfin: Jellyfin, target: str) -> None:
    jellyfin.answers["/filme"] = Reply(302, Location=target)
    client = remote_http.Client(jellyfin.url)
    with pytest.raises(AddonFetchError) as failure:
        client.exchange("GET", "/filme", client.deadline(5))
    assert failure.value.category == "blocked"
    assert jellyfin.paths() == ["/filme"]


@pytest.mark.parametrize("target", BAD_ADDRESSES)
@pytest.mark.parametrize("headers", [None, {"X-Credencial": "a"}])
def test_addon_fetch_blocks_the_same_redirects(
    jellyfin: Jellyfin, target: str, headers: Any
) -> None:
    jellyfin.answers["/lista"] = Reply(302, Location=target)
    with pytest.raises(AddonFetchError) as failure:
        addon_fetch.download(
            f"{jellyfin.url}/lista", io.BytesIO(), limit=9, timeout=5, headers=headers
        )
    assert failure.value.category == "blocked"
    assert jellyfin.paths() == ["/lista"]


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("seg.ts?a=1", "/hls/seg.ts?a=1"),
        ("/base/outro/x.ts", "/outro/x.ts"),
        ("/fora/x.ts", ""),
        ("../../x.ts", ""),
        ("%2e%2e/%2e%2e/x.ts", ""),
        ("https://h.invalid/base/x.ts", ""),
        ("http://[", ""),
    ],
)
def test_manifest_addresses_stay_inside_the_server(uri: str, expected: str) -> None:
    current = "http://s.invalid/base/hls/main.m3u8"
    assert remote_servers._inside("http://s.invalid/base", current, uri) == expected


# -- Plex -----------------------------------------------------------------------------------


@pytest.fixture
def plexed(tmp_path: Path, plex: Plex) -> Iterator[Setup]:
    made = Setup(tmp_path, plex_tv=plex.url)
    made.servers.pins._clock = made.clock
    try:
        yield made
    finally:
        made.hub.close()


def link(setup: Setup, plex: Plex) -> tuple[str, list[dict[str, Any]]]:
    started = setup.post(remote_servers.PLEX_START, {})[1]
    assert started["code"] == "AB12" and started["link"] == "https://plex.tv/link"
    flow = {"flow": started["flow"]}
    waiting = setup.post(remote_servers.PLEX_STATUS, flow)[1]
    assert waiting["status"] == "waiting" and waiting["servers"] == []
    plex.linked = True
    # Antes do intervalo o serviço nem é consultado.
    asked = len(plex.calls)
    assert setup.post(remote_servers.PLEX_STATUS, flow)[1]["status"] == "waiting"
    assert len(plex.calls) == asked
    setup.clock.now += remote_plex.POLL_SECONDS
    done = setup.post(remote_servers.PLEX_STATUS, flow)[1]
    assert done["status"] == "authorized"
    return started["flow"], done["servers"]


def test_plex_pin_login_choice_and_playback(plexed: Setup, plex: Plex) -> None:
    flow, servers = link(plexed, plex)
    assert servers == [{"id": "maquina1", "name": "Casa", "owned": True}]
    wrong = {"kind": "plex", "name": "x", "flow": flow, "server": "outro"}
    assert plexed.post(remote_servers.ADD_PATH, wrong)[0] == 400
    addon = plexed.add(kind="plex", flow=flow, server="maquina1")
    # O login acabou: o código não serve para outro servidor.
    assert plexed.post(remote_servers.PLEX_CANCEL, {"flow": flow})[1] == {
        "ok": True,
        "cancelled": False,
    }
    rows = plexed.get("/api/addons/catalogs")["catalogs"]
    assert [(row["type"], row["name"]) for row in rows] == [
        ("movie", "Filmes"),
        ("series", "Séries"),
    ]
    items = plexed.items(addon, "movie", "1")["items"]
    assert [item["name"] for item in items] == ["Filme 001", "Filme 002", "Filme 003"]
    assert items[0]["background"] == "" and items[0]["runtime"] == "10 min"
    assert plexed.read(items[0]["poster"])[1] == PNG
    assert len(plexed.items(addon, "movie", "1", q="002")["items"]) == 1
    (stream,) = plexed.streams("movie", items[0]["id"])["streams"]
    assert stream["name"] == "Original 720p" and stream["web_ready"]
    assert [sub["lang"] for sub in stream["subtitles"]] == ["pt"]
    assert plexed.read(stream["url"], "bytes=0-3")[1] == VIDEO[:4]
    assert plex.calls[-1][3]["X-Plex-Token"] == plex.token
    meta = plexed.get(
        f"/api/addons/meta/series/{items[0]['id'].replace('movie', 'series')}"
    )
    assert [video["title"] for video in meta["meta"]["videos"]] == ["Piloto"]


def add_plex(setup: Setup, plex: Plex) -> str:
    flow, _servers = link(setup, plex)
    return setup.add(kind="plex", flow=flow, server="maquina1")


def test_plex_conversion_and_timeline(plexed: Setup, plex: Plex) -> None:
    addon = add_plex(plexed, plex)
    plex.media = [
        plex.version("mkv", "hevc", "eac3"),
        plex.version("mp4", "h264", "aac", parts=2),
        {"Part": [{"key": "/fora"}]},
    ]
    item = plexed.items(addon, "movie", "1")["items"][0]
    streams = plexed.streams("movie", item["id"])["streams"]
    assert [stream["name"] for stream in streams] == [
        "Convertido pelo servidor 720p",
        "Original 720p",
        "Convertido pelo servidor 720p",
    ]
    _answer, manifest = plexed.read(streams[0]["url"])
    assert manifest.decode().splitlines()[2].startswith("../")
    session = plex.calls[-1][2]["session"]
    report = {"stream": streams[0]["url"], "position": 95, "duration": 100}
    for event in ("start", "pause", "stop"):
        plexed.post(remote_servers.PROGRESS_PATH, {**report, "event": event})
    told = [call for call in plex.calls if call[1] == "/:/timeline"]
    assert [call[2]["state"] for call in told] == ["playing", "paused", "stopped"]
    assert told[0][2]["time"] == "95000" and told[0][2]["duration"] == "100000"
    assert told[0][3]["X-Plex-Session-Identifier"] == session
    assert plex.calls[-2][1] == "/:/scrobble" and plex.calls[-2][2]["key"] == "1"
    assert plex.calls[-1][1].endswith("/universal/stop")
    assert plex.calls[-1][2] == {"session": session}


def test_plex_stopping_early_only_tells_the_position(
    plexed: Setup, plex: Plex, monkeypatch: pytest.MonkeyPatch
) -> None:
    addon = add_plex(plexed, plex)
    item = plexed.items(addon, "movie", "1")["items"][0]
    stream = plexed.streams("movie", item["id"])["streams"][0]["url"]
    report = {"stream": stream, "event": "stop", "position": 5, "duration": 100}
    assert plexed.post(remote_servers.PROGRESS_PATH, report)[0] == 200
    assert plex.calls[-1][1] == "/:/timeline"
    monkeypatch.setattr(remote_plex, "_EPISODE_PAGE", 1)
    monkeypatch.setattr(remote_plex, "MAX_EPISODES", 1)
    series = item["id"].replace("movie", "series")
    meta = plexed.get(f"/api/addons/meta/series/{series}")["meta"]
    assert len(meta["videos"]) == 1


def test_plex_failures(plexed: Setup, plex: Plex) -> None:
    addon = add_plex(plexed, plex)
    item = plexed.items(addon, "movie", "1")["items"][0]
    plex.movies = []
    assert plexed.streams("movie", item["id"])["streams"] == []
    assert plexed.get(f"/api/addons/meta/movie/{item['id']}")["meta"] is None
    plex.answers["/library/metadata"] = Reply(500)
    assert plexed.streams("movie", item["id"])["addons"][0]["status"] == "http_500"
    plex.answers["/library/sections"] = Reply(200, {"outro": 1})
    assert "remote_invalid" in str(plexed.items(addon, "movie", "1")["addon"]["status"])
    assert plexed.post("/api/addons/remove", {"id": addon})[0] == 200


def test_plex_pin_expires_and_can_be_cancelled(plexed: Setup, plex: Plex) -> None:
    def start() -> dict[str, Any]:
        return {"flow": plexed.post(remote_servers.PLEX_START, {})[1]["flow"]}

    def status(flow: dict[str, Any]) -> str:
        return str(plexed.post(remote_servers.PLEX_STATUS, flow)[1]["status"])

    flow = start()
    assert plexed.post(remote_servers.PLEX_CANCEL, flow)[1]["cancelled"] is True
    assert status(flow) == "expired" and status({"flow": 3}) == "expired"
    flow = start()
    plexed.clock.now += remote_plex.PIN_SECONDS + 1
    assert status(flow) == "expired"
    # O serviço esqueceu o código antes do prazo.
    flow = start()
    plex.answers["/api/v2/pins/77"] = Reply(404)
    assert status(flow) == "expired"
    flow = start()
    plex.answers["/api/v2/pins/77"] = Reply(429)
    code, body = plexed.post(remote_servers.PLEX_STATUS, flow)
    assert code == 502 and "esperar" in body["error"]
    for _ in range(remote_plex.MAX_FLOWS - 1):
        start()
    code, body = plexed.post(remote_servers.PLEX_START, {})
    assert code == 400 and "cancele" in body["error"]
    plex.answers["/api/v2/pins"] = Reply(200, {"id": 1, "code": "<b>"})
    plexed.clock.now += remote_plex.PIN_SECONDS + 1
    assert plexed.post(remote_servers.PLEX_START, {})[0] == 502


def test_plex_token_only_goes_to_the_chosen_machine(plexed: Setup, plex: Plex) -> None:
    flow, _servers = link(plexed, plex)
    plex.answers["/identity"] = Reply(
        200, {"MediaContainer": {"machineIdentifier": "x"}}
    )
    body = {"kind": "plex", "name": "x", "flow": flow, "server": "maquina1"}
    status, found = plexed.post(remote_servers.ADD_PATH, body)
    assert status == 502 and "nenhum endereço" in found["error"]
    assert (
        all(call[3].get("X-Plex-Token") != plex.token for call in plex.calls)
        and "/identity" in plex.paths()
    )


def test_plex_addresses_prefer_direct_and_need_permission() -> None:
    rows: list[dict[str, Any]] = [
        {"uri": "https://relay.invalid", "relay": True},
        {"uri": "https://lan.invalid/", "address": "fd00::1", "local": True},
        {"uri": "https://direto.invalid:32400"},
        {"uri": "http://sem-tls.invalid"},
        {"uri": "ftp://["},
    ]
    assert remote_plex._addresses(rows, frozenset({"fd00::1"})) == [
        "https://direto.invalid:32400",
        "http://[fd00::1]:32400",
        "https://lan.invalid",
        "https://relay.invalid",
    ]


# -- WebDAV ----------------------------------------------------------------------------------------


class Artwork:
    """Fichas do TMDB em memória."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def sheets(self, kind: str, names: Any) -> dict[str, Any]:
        known = {"Lua Cheia (2015)": {"poster": "https://img.invalid/lua.jpg"}}
        return {name: known[name] for name in names if name in known}

    @staticmethod
    def fields(sheet: dict[str, Any]) -> dict[str, Any]:
        return {**sheet, "description": "Da ficha.", "genres": ["Drama"]}

    def request(self, kind: str, name: str) -> None:
        self.asked.append((kind, name))


def test_folder_becomes_movies_and_series(setup: Setup, dav: Dav) -> None:
    setup.servers.artwork = artwork = Artwork()
    addon = setup.dav(dav)
    movies = setup.items(addon, "movie", "filmes")["items"]
    assert [item["name"] for item in movies] == [
        "Blade 2049 (2017)",
        "Lua Cheia (2015)",
    ]
    # A capa é a da ficha do TMDB, pelo caminho das listas.
    assert movies[1]["poster"] == "https://img.invalid/lua.jpg"
    meta = setup.get(f"/api/addons/meta/movie/{movies[1]['id']}")["meta"]
    assert meta["description"] == "Da ficha."
    setup.get(f"/api/addons/meta/movie/{movies[0]['id']}")
    assert artwork.asked == [("movie", "Blade 2049 (2017)")]
    assert len(setup.items(addon, "movie", "filmes", q="lua")["items"]) == 1

    (series,) = setup.items(addon, "series", "series")["items"]
    assert series["name"] == "Mar & Sol"
    videos = setup.get(f"/api/addons/meta/series/{series['id']}")["meta"]["videos"]
    assert [(video["season"], video["episode"]) for video in videos] == [
        (1, 1),
        (1, 2),
        (1, 3),
    ]
    copies = setup.streams("series", videos[1]["id"])["streams"]
    assert {stream["title"] for stream in copies} == {
        "S01E02.mkv",
        "Mar & Sol S01E02 720p.mp4",
    }
    (stream,) = setup.streams("movie", movies[1]["id"])["streams"]
    assert not stream["web_ready"] and stream["size"] == 700
    assert [sub["lang"] for sub in stream["subtitles"]] == ["pt-br"]
    status, text = addon_hub.subtitle_response(
        setup.hub, {"url": [stream["subtitles"][0]["url"]]}
    )
    assert status == 200 and "Olá" in text
    answer, body = setup.read(stream["url"], "bytes=0-4")
    assert body == VIDEO[:5]
    assert answer.headers["Content-Type"] == "application/octet-stream"
    assert setup.post(
        remote_servers.PROGRESS_PATH,
        {"stream": stream["url"], "event": "pause", "position": 1, "duration": 2},
    ) == (200, {"ok": True, "saved": False})
    assert setup.get("/api/addons/meta/movie/" + movies[0]["id"][:-2])["meta"] is None
    assert setup.streams("movie", movies[0]["id"][:-2])["streams"] == []


def test_bearer_token_and_open_folder(setup: Setup, dav: Dav) -> None:
    dav.token = "token-da-pasta"
    addon = setup.dav(dav, token=dav.token)
    assert setup.servers.public()[addon]["credential"] is True
    assert (
        setup.post(remote_servers.TEST_PATH, {"id": addon})[1]["server"]["product"]
        == "WebDAV"
    )
    body = {"kind": "webdav", "name": "x", "url": dav.url + dav.root}
    status, found = setup.post(remote_servers.ADD_PATH, body)
    assert status == 502 and found["auth"] is True
    assert "Authorization" not in dav.calls[-1][3]


def test_refresh_keeps_the_index_when_the_server_fails(setup: Setup, dav: Dav) -> None:
    addon = setup.dav(dav)
    dav.answers["/dav"] = Reply(500)
    status, body = setup.post("/api/addons/refresh", {"id": addon})
    assert (status, body["error"]) == (502, "o servidor respondeu HTTP 500")
    assert setup.servers.public()[addon]["error"] == "o addon respondeu HTTP 500"
    assert len(setup.items(addon, "movie", "filmes")["items"]) == 2
    dav.answers.clear()
    dav.tree = {"Novo (2020).mp4": 1}
    assert setup.post("/api/addons/refresh", {"id": addon})[0] == 200
    assert setup.servers.public()[addon]["error"] == ""
    (item,) = setup.items(addon, "movie", "filmes")["items"]
    assert item["name"] == "Novo (2020)"
    assert [row["type"] for row in setup.get("/api/addons/catalogs")["catalogs"]] == [
        "movie"
    ]
    assert setup.post("/api/addons/remove", {"id": addon})[0] == 200
    with sqlite3.connect(setup.servers.db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM files").fetchone() == (0,)
    connection.close()


def test_old_index_is_read_again_in_the_background(tmp_path: Path, dav: Dav) -> None:
    jobs: list[Callable[[], None]] = []
    setup = Setup(tmp_path, start_thread=jobs.append)
    addon = setup.dav(dav)
    setup.clock.now += remote_servers.REFRESH_SECONDS
    dav.tree = {"Novo (2020).mp4": 1}
    # Várias fileiras pedidas juntas abrem uma leitura só.
    for _ in range(2):
        assert len(setup.items(addon, "movie", "filmes")["items"]) == 2
    (job,) = jobs
    job()
    assert len(setup.items(addon, "movie", "filmes")["items"]) == 1
    setup.clock.now += remote_servers.REFRESH_SECONDS
    dav.answers["/dav"] = Reply(500)
    setup.items(addon, "movie", "filmes")
    jobs[1]()
    assert "HTTP 500" in setup.servers.public()[addon]["error"]
    setup.hub.close()
    done = threading.Event()
    RemoteServers._thread(done.set)
    assert done.wait(5)


def test_a_scan_from_the_old_account_does_not_fill_the_new_index(
    setup: Setup, dav: Dav
) -> None:
    addon = setup.dav(dav)
    key = addon.removeprefix("servidor.")
    dav.waits["Filmes"] = threading.Event()
    old = threading.Thread(target=setup.servers.reload, args=(key,))
    listed = dav.paths().count("/dav/Filmes/")
    old.start()
    while dav.paths().count("/dav/Filmes/") == listed:
        time.sleep(0.01)
    login = {"id": addon, "username": "ana", "password": PASSWORD}
    # A conta nova vê outra pasta; a leitura antiga ainda está parada na rede.
    release = dav.waits.pop("Filmes")
    tree, dav.tree = dav.tree, {"Novo (2020).mp4": 1}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    dav.tree = tree
    release.set()
    old.join(5)
    (item,) = setup.items(addon, "movie", "filmes")["items"]
    assert item["name"] == "Novo (2020)"


def scan(dav: Dav) -> tuple[list[str], bool]:
    client = remote_http.Client(dav.url + dav.root)
    credential = {"username": "ana", "password": PASSWORD}
    connector = remote_webdav.WebDavConnector(client, credential, "k", None)  # type: ignore[arg-type]
    files, cut = connector.walk(5)
    return [entry.path for entry in files], cut


def test_folder_limits(dav: Dav, monkeypatch: pytest.MonkeyPatch) -> None:
    assert scan(dav)[1] is False
    monkeypatch.setattr(remote_webdav, "MAX_DEPTH", 2)
    files, cut = scan(dav)
    assert cut and "Filmes/leia-me.txt" in files and not any("S01" in f for f in files)
    monkeypatch.setattr(remote_webdav, "MAX_FOLDERS", 1)
    assert scan(dav) == ([], True)
    monkeypatch.setattr(remote_webdav, "MAX_FOLDERS", 9)
    monkeypatch.setattr(remote_webdav, "MAX_FILES", 1)
    files, cut = scan(dav)
    assert cut and len(files) == 1


def test_unreadable_folder_is_skipped(dav: Dav) -> None:
    dav.answers["Filmes"] = Reply(403)
    files, cut = scan(dav)
    assert cut and len(files) == 4
    dav.answers = {"Filmes": Reply(207, b"x" * 10, Content_Length="9" * 12)}
    assert scan(dav)[1] is True


def test_the_scan_stops_at_its_deadline(
    dav: Dav, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = remote_http.Client(dav.url + dav.root)
    login = {"username": "ana", "password": PASSWORD}
    connector = remote_webdav.WebDavConnector(client, login, "k", None)  # type: ignore[arg-type]
    dav.waits["Séries"] = threading.Event()
    files, cut = connector.walk(0.4)
    assert cut and len(files) == 4
    dav.waits["Séries"].set()
    monkeypatch.setattr(
        connector,
        "_list",
        lambda *_a: (_ for _ in ()).throw(AddonFetchError("network")),
    )
    with pytest.raises(AddonFetchError, match="network"):
        connector.walk(1)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_with_a_doctype_is_refused(encoding: str) -> None:
    text = (
        '<!DOCTYPE m [<!ENTITY a SYSTEM "file:///etc/passwd">]>'
        '<m xmlns="DAV:"><response><href>&a;</href></response></m>'
    )
    with pytest.raises(AddonFetchError, match="remote_invalid"):
        remote_webdav.parse_listing(text.encode(encoding), "/dav/", "")


@pytest.mark.parametrize("raw", [b"", b"<html/>", b"<a", b'<multistatus xmlns="x"/>'])
def test_other_documents_are_refused(raw: bytes) -> None:
    with pytest.raises(AddonFetchError, match="remote_invalid"):
        remote_webdav.parse_listing(raw, "/dav/", "")


def test_listing_never_leaves_the_folder() -> None:
    hrefs = [
        "/dav/a/",
        "/dav/a/ok.mp4",
        "http://outro.invalid/dav/a/inteiro.mp4",
        "/dav/a/sub/neto.mp4",
        "/dav/fora.mp4",
        "/etc/passwd",
        "/dav/a/%00.mp4",
        "/dav/a/%ff.mp4",
        "/dav/a/.oculto",
        "/dav/a/" + "x" * 1600,
        "http://[",
    ]
    rows = "".join(f"<response><href>{href}</href></response>" for href in hrefs)
    raw = f'<multistatus xmlns="DAV:">{rows}</multistatus>'.encode()
    found = remote_webdav.parse_listing(raw, "/dav/", "a/")
    assert [entry.path for entry in found] == ["a/ok.mp4", "a/inteiro.mp4"]


@pytest.mark.parametrize(
    ("stem", "name"),
    [
        ("Um.Filme.2015.1080p.WEB-DL", "Um Filme (2015)"),
        ("Blade Runner 2049 (2017) 4K", "Blade Runner 2049 (2017)"),
        ("Um Filme [1999]", "Um Filme (1999)"),
        ("Sem_Ano_720p_x264", "Sem Ano"),
        ("2012", "2012"),
        ("1917 (2019)", "1917 (2019)"),
        ("1080p", "1080p"),
    ],
)
def test_movie_names(stem: str, name: str) -> None:
    assert remote_webdav.movie_name(stem) == name


@pytest.mark.parametrize(
    ("path", "found"),
    [
        ("A Série/Season 01/S01E02.mkv", ("A Série", 1, 2)),
        ("x/A.Serie.S02E10.1080p.mkv", ("A Serie", 2, 10)),
        ("x/A Série - 3x04 - Nome.mkv", ("A Série", 3, 4)),
        ("S01E01.mkv", None),
        ("Filme 1920x1080.mkv", None),
    ],
)
def test_episode_names(path: str, found: object) -> None:
    assert remote_webdav.episode_of(path) == found


# -- contrato, rotas e segredos --------------------------------------------------------------------


def test_media_helpers() -> None:
    assert remote_media.resolution(0) == "" and remote_media.resolution(480) == "480p"
    # 2,39:1 em 1080p tem 800 linhas.
    assert remote_media.resolution(800, 1920) == "1080p"
    assert remote_media.resolution(2160) == "2160p"
    assert remote_media.plays_on_web("webm", "vp9", "opus")
    assert not remote_media.plays_on_web("mkv", "h264", "aac")
    assert remote_media.language("x") == "und" and remote_media.number(-1) == 0


def test_internal_route_answers_only_the_protocol(
    setup: Setup, jellyfin: Jellyfin
) -> None:
    addon = setup.jellyfin(jellyfin)
    fetch = setup.servers.wrap(addon_fetch.fetch)
    base = setup.servers.base_url(addon.removeprefix("servidor."))
    with pytest.raises(AddonContractError, match="não encontrado"):
        setup.servers.base_url("0123456789")
    for path in (
        f"{base}/manifest.txt",
        f"{base}/catalog/tv/x.json",
        f"{base}/subtitles/movie/x.json",
        f"{remote_servers.BASE}/0123456789/x/manifest.json",
    ):
        with pytest.raises(AddonFetchError, match="http_404"):
            fetch(path, limit=10)
    raw, _age = fetch(f"{base}/catalog/movie/a%20b.json", limit=10)
    assert json.loads(raw) == {"metas": []}
    raw, _age = fetch(f"{base}/stream/movie/a%2Fb.json", limit=10)
    assert json.loads(raw) == {"streams": []}


def test_http_limits(jellyfin: Jellyfin) -> None:
    client = remote_http.Client(jellyfin.url)
    for size in ("", "100"):
        jellyfin.answers["/grande"] = Reply(200, b"x" * 100, Content_Length=size)
        with pytest.raises(AddonFetchError, match="too_large"):
            client.request("GET", "/grande", client.deadline(5), limit=10)
    with pytest.raises(AddonFetchError, match="timeout"):
        client.request("GET", "/grande", client.deadline(-1))
    # O DNS respondeu, mas o prazo acabou nele.
    ticks = iter([0.0, 9.0])
    late = remote_http.Client(jellyfin.url, clock=lambda: next(ticks))
    with pytest.raises(AddonFetchError, match="timeout"):
        late.request("GET", "/grande", 5.0)
    with pytest.raises(AddonFetchError, match="network"):
        client.request("GET", "/com espaço", client.deadline(5))


def test_a_body_that_stops_in_the_middle(jellyfin: Jellyfin) -> None:
    client = remote_http.Client(jellyfin.url)
    # A origem fechou antes do tamanho que prometeu.
    jellyfin.answers["/cortado"] = Reply(200, b"x", Content_Length="100")
    with pytest.raises(AddonFetchError, match="network"):
        client.request("GET", "/cortado", client.deadline(5))
    stuck = Reply(200, b"x" * 5, Content_Length="100")
    stuck.stall = threading.Event()
    jellyfin.answers["/parado"] = stuck
    try:
        # O prazo total vale também depois do cabeçalho; no fluxo, o de cada leitura.
        with pytest.raises(AddonFetchError, match="timeout"):
            client.request("GET", "/parado", client.deadline(0.3))
        with client.exchange("GET", "/parado", client.deadline(0.3)) as answer:
            answer.keep_open()
            answer._reader.idle = 0.1
            assert answer.read(5) == b"x" * 5
            with pytest.raises(AddonFetchError, match="timeout"):
                answer.read(5)
        broken = client.exchange("GET", "/parado", client.deadline(5))
        broken._reader._sock.close()
        broken._reader._raw.close()
        with broken, pytest.raises((AddonFetchError, ValueError)):
            broken.read(50)
    finally:
        stuck.stall.set()


def test_an_addon_request_still_goes_to_the_network(setup: Setup) -> None:
    fetch = setup.servers.wrap(lambda url, **_options: (url.encode(), 7))
    assert fetch("https://a.invalid/x", limit=1) == (b"https://a.invalid/x", 7)


def test_episode_ceiling(
    setup: Setup, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("remote_jellyfin._EPISODE_PAGE", 1)
    monkeypatch.setattr("remote_jellyfin.MAX_EPISODES", 2)
    addon = setup.jellyfin(jellyfin)
    (item,) = setup.items(addon, "series", "v2")["items"]
    meta = setup.get(f"/api/addons/meta/series/{item['id']}")["meta"]
    assert len(meta["videos"]) == 2


@pytest.fixture
def room(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    for name in ("_ADDON_HUB", "_ADDON_LISTS", "_REMOTE_SERVERS"):
        monkeypatch.setattr(crs, name, None)
    monkeypatch.setattr(crs, "_log_requests_enabled", lambda: True)
    yield tmp_path
    if crs._ADDON_HUB is not None:
        crs._ADDON_HUB[1].close()


def test_secrets_stay_out_of_responses_logs_and_errors(
    room: Path, jellyfin: Jellyfin, dav: Dav, capfd: pytest.CaptureFixture[str]
) -> None:
    jellyfin.direct = False
    seen = b""
    with server_for() as (port, _store):

        def call(method: str, path: str, body: Any = None) -> tuple[int, Any]:
            nonlocal seen
            status, _headers, data = request(port, method, path, body, token=True)
            seen += data
            return status, json.loads(data) if data[:1] == b"{" else data

        form = {
            "kind": "jellyfin",
            "name": "Casa",
            "url": jellyfin.url,
            "username": "Ana",
            "password": PASSWORD,
        }
        addon = call("POST", "/api/addons/servers", form)[1]["addon"]["id"]
        (token,) = jellyfin.tokens
        dav_form = {
            **form,
            "kind": "webdav",
            "username": "ana",
            "url": dav.url + "/dav",
        }
        assert call("POST", "/api/addons/servers", dav_form)[0] == 200
        listed = call("GET", "/api/addons")[1]
        assert listed["servers"][addon]["credential"] is True
        page = call("GET", f"/api/addons/catalog/{addon}/movie/v1?remote=1")[1]
        item = page["items"][0]
        found = call("GET", f"/api/addons/streams/movie/{item['id']}?remote=1")[1]
        stream = found["streams"][0]
        status, manifest = call("GET", stream["url"])
        assert status == 200 and manifest.startswith(b"#EXTM3U")
        assert call("GET", item["poster"]) == (200, PNG)
        assert call("GET", stream["subtitles"][0]["track"])[0] == 200
        report = {
            "stream": stream["url"],
            "event": "pause",
            "position": 1,
            "duration": 9,
        }
        assert call("POST", "/api/addons/progress", report)[1]["saved"] is True
        # O catálogo exportado não conhece os servidores do usuário.
        exported = call("GET", f"/addon/x/stream/movie/{item['id']}.json")
        assert exported[0] in {200, 404} and not exported[1].get("streams")
        jellyfin.expire()
        assert call("GET", stream["url"])[0] == 502
        assert call("POST", "/api/addons/servers/test", {"id": addon})[0] == 502
        assert call("POST", "/api/addons/progress", report)[0] == 502
        jellyfin.answers["/Users/AuthenticateByName"] = Reply(500)
        assert call("POST", "/api/addons/servers", form)[0] == 502
    output = capfd.readouterr()
    assert "/addon/[token]/video.m3u8" in output.err
    ticket = stream["url"].split("/")[4]
    for text in (seen.decode(errors="replace"), output.err, output.out):
        for secret in (PASSWORD, token, jellyfin.url, dav.url):
            assert secret not in text
    assert ticket not in output.err


def test_routes_follow_the_access_rules_of_their_neighbours(
    room: Path, jellyfin: Jellyfin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    _, reader = device_tokens.create(room, "tv")
    _, manager = device_tokens.create(room, "celular", ("catalog", "addons"))
    form = {
        "kind": "jellyfin",
        "name": "Casa",
        "url": jellyfin.url,
        "username": "Ana",
        "password": PASSWORD,
    }
    with server_for() as (port, _store):
        for path in remote_servers.POST_PATHS:
            assert request(port, "POST", path, {})[0] == 401, path
            assert request(port, "POST", path, {}, bearer=reader)[0] == 401, path
        added = request(port, "POST", "/api/addons/servers", form, bearer=manager)
        addon = json.loads(added[2])["addon"]["id"]
        hub = crs._addon_hub()
        (item, *_rest) = hub.catalog(addon, "movie", "v1")["items"]
        stream = hub.streams("movie", item["id"])["streams"][0]["url"]
        report = {"stream": stream, "event": "start", "position": 0, "duration": 9}
        path = "/api/addons/progress"
        assert request(port, "POST", path, report)[0] == 401
        assert request(port, "POST", path, report, bearer=reader)[0] == 200
        # O player não manda cabeçalho: o bilhete é a credencial, e só o dele.
        status, headers, body = request(port, "GET", stream)
        assert (status, body) == (200, VIDEO)
        assert headers["Cache-Control"] == "no-store"
        assert "Access-Control-Allow-Origin" in headers
        assert request(port, "GET", stream.replace("remote/", "remote/x"))[0] == 403


def test_a_broken_origin_or_a_closed_player_ends_the_stream(
    room: Path, jellyfin: Jellyfin
) -> None:
    servers = crs._remote_servers()
    assert crs._remote_servers() is servers
    key = servers.add(
        {
            "kind": "jellyfin",
            "name": "Casa",
            "url": jellyfin.url,
            "username": "Ana",
            "password": PASSWORD,
        }
    )
    row = servers._row(key)
    assert row is not None
    path = servers._path(row, remote_servers.VIDEO, "/Videos/x/stream.mp4", "video.mp4")

    class Handler:
        headers: dict[str, str] = {}
        close_connection = False

        def __init__(self, failure: Exception | None = None) -> None:
            self.failure = failure
            self.sent = b""
            self.wfile = self

        def send_response(self, status: int) -> None:
            self.status = status

        def send_header(self, _name: str, _value: str) -> None:
            pass

        def end_headers(self) -> None:
            if self.failure:
                raise self.failure

        def write(self, data: bytes) -> None:
            self.sent += data

    def serve(handler: Handler) -> Handler:
        remote_servers.serve(handler, servers, path, lambda _handler: None)  # type: ignore[arg-type]
        return handler

    assert serve(Handler()).sent == VIDEO
    assert serve(Handler(BrokenPipeError())).sent == b""
    jellyfin.answers["/stream."] = Reply(200, b"ab", "video/mp4", Content_Length="9")
    assert serve(Handler()).close_connection is True


def test_server_paths_are_the_only_relative_addresses() -> None:
    good = f"{remote_servers.ROUTE}a.0.b.c/video.mp4"
    parsed = addon_contract.parse_stream({"url": good})
    assert parsed is not None and parsed["url"] == good
    assert addon_contract.image_url(good) == good
    for bad in (
        "/api/state",
        f"{remote_servers.ROUTE}a/../../state",
        f"{good}?x=1",
        f"//fora.invalid{good}",
        3,
    ):
        assert addon_contract.server_path(bad) == ""
        assert addon_contract.parse_stream({"url": bad}) is None


def test_failed_scan_after_saving_leaves_no_row(
    setup: Setup, dav: Dav, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object) -> bool:
        raise AddonFetchError("timeout")

    monkeypatch.setattr(remote_webdav.WebDavConnector, "read", broken)
    body = {
        "kind": "webdav",
        "name": "x",
        "url": dav.url + dav.root,
        "username": "ana",
        "password": PASSWORD,
    }
    assert setup.post(remote_servers.ADD_PATH, body)[0] == 502
    assert setup.servers.public() == {}
    with pytest.raises(AddonContractError, match="não encontrado"):
        setup.servers.reload("0123456789")
