"""Motor de torrent do servidor (ADD-08), contra um motor sintético.

O "motor" daqui é um servidor HTTP local que imita as rotas do TorrServer que
o Control Room usa; nenhum torrent, tracker ou enxame de verdade entra.
"""

from __future__ import annotations

import http.client
import io
import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import addon_hub  # noqa: E402
import addon_torrent  # noqa: E402
import control_room_server as crs  # noqa: E402
from addon_registry import AddonRegistry  # noqa: E402
from test_addons import FakeNet, manifest  # noqa: E402
from test_control_room_http_endpoints import server_for  # noqa: E402

HASH = "ab" * 20
OTHER = "cd" * 20
VIDEO = bytes(range(256)) * 40
NOTE = b"leia-me"


class FakeMotor:
    """Estado do motor sintético, visível ao teste."""

    def __init__(self) -> None:
        self.alive = True
        #: hash -> arquivos (``None``: os metadados nunca chegam).
        self.catalog: dict[str, list[tuple[str, bytes]] | None] = {
            HASH: [("filme/leia.txt", NOTE), ("filme/video.mp4", VIDEO)],
            OTHER: [("outro/video.mkv", VIDEO[:100])],
        }
        self.added: dict[str, str] = {}
        self.dropped: list[str] = []
        self.settings: dict[str, Any] = {"CacheSize": 1, "FriendlyName": "motor"}
        self.broken_settings = False

    def stats(self, info_hash: str) -> dict[str, Any]:
        files = self.catalog.get(info_hash) if info_hash in self.added else None
        return {
            "hash": info_hash,
            "file_stats": [
                {"id": index, "path": path, "length": len(data)}
                for index, (path, data) in enumerate(files or [], start=1)
            ],
        }


def _handler(motor: FakeMotor) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            pass

        def _send(self, status: int, body: bytes, headers: dict[str, str]) -> None:
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload: object, status: int = 200) -> None:
            self._send(status, json.dumps(payload).encode(), {})

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if not motor.alive:
                self._send(500, b"", {})
                return
            if parsed.path == "/echo":
                self._send(200, b"MatriX.teste", {})
                return
            query = parse_qs(parsed.query)
            files = motor.catalog.get(query["link"][0]) or []
            index = int(query["index"][0])
            if not 1 <= index <= len(files):
                self._send(404, b"", {})
                return
            data = files[index - 1][1]
            headers = {"Content-Type": "video/mp4", "Accept-Ranges": "bytes"}
            wanted = self.headers.get("Range", "")
            if wanted:
                start, _, end = wanted.removeprefix("bytes=").partition("-")
                first, last = int(start), int(end or len(data) - 1)
                headers["Content-Range"] = f"bytes {first}-{last}/{len(data)}"
                self._send(206, data[first : last + 1], headers)
                return
            self._send(200, data, headers)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not motor.alive:
                self._send(500, b"", {})
                return
            if self.path == "/settings":
                if payload["action"] == "set":
                    motor.settings = payload["sets"]
                    self._json({})
                else:
                    self._json([] if motor.broken_settings else motor.settings)
                return
            action = payload["action"]
            if action == "add":
                info_hash = payload["link"].split("btih:")[1].split("&")[0]
                motor.added[info_hash] = payload["link"]
                self._json({"hash": info_hash})
            elif action == "drop":
                motor.dropped.append(payload["hash"])
                motor.added.pop(payload["hash"], None)
                self._json({})
            else:
                self._json(motor.stats(payload["hash"]))

    return Handler


@pytest.fixture
def motor() -> Iterator[tuple[FakeMotor, str]]:
    state = FakeMotor()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _engine(
    base: str, clock: Clock | None = None, **kwargs: Any
) -> addon_torrent.TorrentEngine:
    clock = clock or Clock()
    return addon_torrent.TorrentEngine(
        base, clock=clock, sleep=clock.sleep, secret=b"segredo-de-teste", **kwargs
    )


def _ticket(path: str) -> str:
    assert path.startswith(addon_torrent.ROUTE)
    return path[len(addon_torrent.ROUTE) :].split("/", 1)[0]


def _read(
    engine: addon_torrent.TorrentEngine, path: str, **kwargs: Any
) -> tuple[int, dict[str, str], bytes]:
    with engine.open(_ticket(path), **kwargs) as stream:
        sink = io.BytesIO()
        sent = stream.copy_to(sink)
        assert sent == len(sink.getvalue())
        return stream.status, stream.headers, sink.getvalue()


# -- trackers e configuração ---------------------------------------------------


def test_trackers_keep_only_tracker_urls_without_repeats() -> None:
    sources = [
        "tracker:udp://t.exemplo.invalid:6969/announce",
        "tracker:udp://t.exemplo.invalid:6969/announce",
        "tracker:https://t2.exemplo.invalid/announce",
        "tracker:ftp://nao.exemplo.invalid",
        "dht:" + HASH,
        7,
    ]

    assert addon_torrent.trackers(sources) == (
        "udp://t.exemplo.invalid:6969/announce",
        "https://t2.exemplo.invalid/announce",
    )
    assert addon_torrent.trackers("tracker:udp://x.invalid") == ()
    many = [f"tracker:udp://t{n}.exemplo.invalid/announce" for n in range(40)]
    assert len(addon_torrent.trackers(many)) == addon_torrent.MAX_TRACKERS


def test_from_env_needs_an_http_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(addon_torrent.ENV_URL, raising=False)
    assert addon_torrent.TorrentEngine.from_env() is None
    monkeypatch.setenv(addon_torrent.ENV_URL, "torrent:8090")
    assert addon_torrent.TorrentEngine.from_env() is None

    monkeypatch.setenv(addon_torrent.ENV_URL, "http://torrent:8090/")
    monkeypatch.setenv(addon_torrent.ENV_CACHE_MB, "99999")
    monkeypatch.setenv(addon_torrent.ENV_UP_KBPS, "muito")
    engine = addon_torrent.TorrentEngine.from_env()

    assert engine is not None and engine.base_url == "http://torrent:8090"
    # Teto de cache respeitado; valor ilegível volta ao padrão.
    assert engine._settings["CacheSize"] == 2048 * 1024 * 1024
    assert engine._settings["UploadRateLimit"] == 128
    assert engine._settings["UseDisk"] is False


def test_available_probes_once_and_applies_the_limits(
    motor: tuple[FakeMotor, str],
) -> None:
    state, base = motor
    clock = Clock()
    engine = _engine(base, clock, settings={"CacheSize": 64, "UseDisk": False})

    assert engine.available() is True
    # Os tetos entram por cima; o que o motor já tinha continua lá.
    assert state.settings == {
        "CacheSize": 64,
        "UseDisk": False,
        "FriendlyName": "motor",
    }

    state.alive = False
    assert engine.available() is True  # dentro da validade da sonda
    clock.now += addon_torrent.HEALTH_SECONDS + 1
    assert engine.available() is False


def test_unreachable_or_misconfigured_engine_is_unavailable(
    motor: tuple[FakeMotor, str],
) -> None:
    state, base = motor
    assert _engine("http://127.0.0.1:9").available() is False

    state.broken_settings = True
    assert _engine(base, settings={"CacheSize": 64}).available() is False
    # Sem tetos para aplicar, responder ao /echo basta.
    assert _engine(base).available() is True


# -- bilhetes ----------------------------------------------------------------


def test_ticket_round_trip_and_rejections(motor: tuple[FakeMotor, str]) -> None:
    clock = Clock()
    engine = _engine(motor[1], clock)

    assert engine.read_ticket(_ticket(engine.path(HASH.upper(), 3))) == (HASH, 3)
    whole = _ticket(engine.path(HASH, None))
    assert engine.read_ticket(whole) == (HASH, None)

    tampered = whole.replace(HASH, OTHER)
    for bad in (
        tampered,
        "sem-pontos",
        whole[:-1] + ("0" if whole[-1] != "0" else "1"),
    ):
        with pytest.raises(addon_torrent.TorrentError) as caught:
            engine.read_ticket(bad)
        assert caught.value.status == 403

    clock.now += addon_torrent.TICKET_SECONDS + 1
    with pytest.raises(addon_torrent.TorrentError, match="vencido"):
        engine.read_ticket(whole)
    # Outro processo (outro segredo) não aceita o bilhete.
    fresh = _ticket(engine.path(HASH, None))
    with pytest.raises(addon_torrent.TorrentError):
        addon_torrent.TorrentEngine(motor[1], clock=clock).read_ticket(fresh)


# -- stream ------------------------------------------------------------------


def test_stream_plays_the_largest_video_with_range(
    motor: tuple[FakeMotor, str],
) -> None:
    state, base = motor
    engine = _engine(base)
    path = engine.path(HASH, None, ("udp://t.exemplo.invalid:6969/announce",))

    status, headers, body = _read(engine, path)
    assert (status, body) == (200, VIDEO)
    assert (
        headers["Content-Type"] == "video/mp4" and headers["Accept-Ranges"] == "bytes"
    )
    # O magnet leva o tracker que veio no stream.
    assert state.added[HASH].endswith(
        "&tr=udp%3A%2F%2Ft.exemplo.invalid%3A6969%2Fannounce"
    )

    status, headers, body = _read(engine, path, range_header="bytes=1000-1099")
    assert (status, body) == (206, VIDEO[1000:1100])
    assert headers["Content-Range"] == f"bytes 1000-1099/{len(VIDEO)}"


def test_file_index_counts_from_zero_and_must_exist(
    motor: tuple[FakeMotor, str],
) -> None:
    engine = _engine(motor[1])

    assert _read(engine, engine.path(HASH, 1))[2] == VIDEO
    # Índice que cai num arquivo que não é vídeo é ordem trocada (o motor
    # lista por nome, o protocolo pela ordem do torrent): toca o vídeo.
    assert _read(engine, engine.path(HASH, 0))[2] == VIDEO
    with pytest.raises(addon_torrent.TorrentError) as caught:
        engine.open(_ticket(engine.path(HASH, 2)))
    assert caught.value.status == 404


def test_the_file_name_from_the_addon_beats_the_index(
    motor: tuple[FakeMotor, str],
) -> None:
    """Regressão: torrent do YTS tocava a imagem no lugar do filme.

    No torrent a ordem é imagem, filme, e o addon manda ``fileIdx: 1`` com o
    nome do filme. O motor lista por nome: filme (id 1), imagem (id 2). Somar
    1 ao índice entregava a imagem.
    """
    state, base = motor
    poster, episode = b"JPEG" * 10, VIDEO[:500]
    state.catalog[HASH] = [
        ("Filme (1921)/Filme.1921.1080p.mp4", VIDEO),
        ("Filme (1921)/www.exemplo.jpg", poster),
    ]
    engine = _engine(base)

    def play(file_idx: int | None, name: str) -> bytes:
        path = engine.path(HASH, file_idx, filename=name)
        ticket, _, last = path[len(addon_torrent.ROUTE) :].partition("/")
        with engine.open(ticket, filename=unquote(last)) as stream:
            sink = io.BytesIO()
            stream.copy_to(sink)
            return sink.getvalue()

    assert play(1, "Filme.1921.1080p.mp4") == VIDEO
    # Maiúsculas e a pasta do nome não atrapalham.
    assert play(1, "outra pasta\\FILME.1921.1080P.MP4") == VIDEO
    # Sem nome, o índice aponta a imagem e o filme toca do mesmo jeito.
    assert play(1, "") == VIDEO
    # Nome que não está no torrent não decide nada.
    assert play(0, "Outro.Filme.mkv") == VIDEO
    assert play(None, "Outro.Filme.mkv") == VIDEO

    # Pacote de temporada: dois vídeos, o nome escolhe o episódio certo mesmo
    # com o índice apontando o outro.
    state.catalog[HASH] = [
        ("Serie/Serie.S01E01.mkv", VIDEO),
        ("Serie/Serie.S01E02.mkv", episode),
        ("Serie/extras/Serie.S01E02.mkv", episode[:100]),
    ]
    assert play(0, "Serie.S01E02.mkv") == episode
    # Mesmo nome em duas pastas: vale o do índice, quando é um deles.
    assert play(2, "Serie.S01E02.mkv") == episode[:100]
    # Sem nome, o índice de um vídeo é respeitado.
    assert play(1, "") == episode
    # Nome comprido chega cortado no caminho e ainda casa.
    long_name = "Serie." + "x" * 150 + ".mkv"
    state.catalog[HASH] = [("Serie/a.mkv", VIDEO), (f"Serie/{long_name}", episode)]
    assert play(0, long_name) == episode


def test_index_is_kept_when_the_torrent_has_no_video(
    motor: tuple[FakeMotor, str],
) -> None:
    state, base = motor
    state.catalog[HASH] = [("album/01.flac", NOTE), ("album/02.flac", VIDEO[:50])]
    engine = _engine(base)
    assert _read(engine, engine.path(HASH, 0))[2] == NOTE
    assert _read(engine, engine.path(HASH, 1))[2] == VIDEO[:50]


def test_torrent_without_metadata_times_out_and_is_dropped(
    motor: tuple[FakeMotor, str],
) -> None:
    state, base = motor
    state.catalog["ef" * 20] = None
    engine = _engine(base)

    with pytest.raises(addon_torrent.TorrentError) as caught:
        engine.open(_ticket(engine.path("ef" * 20, None)))

    assert caught.value.status == 504
    assert state.dropped == ["ef" * 20]


def test_engine_down_or_refusing_is_reported(motor: tuple[FakeMotor, str]) -> None:
    state, base = motor
    clock = Clock()
    engine = _engine(base, clock)
    path = engine.path(HASH, None)
    assert _read(engine, path)[0] == 200

    # O motor aceita o torrent e depois recusa o stream.
    state.catalog[HASH] = [("filme/video.mp4", VIDEO)]
    original = engine._pick
    engine._pick = lambda files, idx, name: 9  # type: ignore[method-assign]
    with pytest.raises(addon_torrent.TorrentError) as refused:
        engine.open(_ticket(path))
    assert refused.value.status == 404
    engine._pick = original  # type: ignore[method-assign]

    state.alive = False
    clock.now += addon_torrent.HEALTH_SECONDS + 1
    with pytest.raises(addon_torrent.TorrentError) as down:
        engine.open(_ticket(path))
    assert down.value.status == 503
    engine.drop(HASH)  # falha do motor não vira exceção


def test_one_torrent_per_device_and_idle_torrents_leave(
    motor: tuple[FakeMotor, str],
) -> None:
    state, base = motor
    clock = Clock()
    engine = _engine(base, clock)

    _read(engine, engine.path(HASH, None), device="tv")
    assert state.dropped == []
    # A TV abre outro título: o anterior sai do motor.
    _read(engine, engine.path(OTHER, None), device="tv")
    assert state.dropped == [HASH]

    # O celular vê o mesmo título da TV; a TV troca e ele continua no motor.
    _read(engine, engine.path(OTHER, None), device="celular")
    _read(engine, engine.path(HASH, None), device="tv")
    assert state.dropped == [HASH]

    # Parado além do limite, sai mesmo ainda sendo "o título do celular".
    clock.now += addon_torrent.IDLE_SECONDS + 1
    _read(engine, engine.path(HASH, None), device="tv")
    assert state.dropped == [HASH, OTHER]


def test_closed_player_stops_the_copy(motor: tuple[FakeMotor, str]) -> None:
    engine = _engine(motor[1])

    class Closed:
        def write(self, _data: bytes) -> int:
            raise BrokenPipeError

    with engine.open(_ticket(engine.path(HASH, None))) as stream:
        assert stream.copy_to(Closed()) == 0
    assert engine._active[HASH][0] == 0


def test_invalid_file_list_from_the_engine_is_a_gateway_error() -> None:
    with pytest.raises(addon_torrent.TorrentError) as caught:
        addon_torrent.TorrentEngine._pick([{"path": "x.mp4", "length": 3}], None)
    assert caught.value.status == 502


# -- agregador ---------------------------------------------------------------


def _hub_with(
    tmp_path: Path, engine: addon_torrent.TorrentEngine | None
) -> addon_hub.AddonHub:
    net = FakeNet()
    url = "https://p2p.exemplo.invalid"
    net.add(
        url,
        manifest(id="org.exemplo.p2p", name="P2P", catalogs=[]),
        **{
            "stream/movie/sx:1.json": {
                "streams": [
                    {
                        "infoHash": HASH.upper(),
                        "fileIdx": 1,
                        "name": "4K",
                        "sources": ["tracker:udp://t.exemplo.invalid:6969/announce"],
                        "behaviorHints": {"filename": "Filme.2160p.mkv"},
                    },
                    {"url": "https://cdn.exemplo.invalid/um.mp4", "name": "720p"},
                ]
            }
        },
    )
    hub = addon_hub.AddonHub(
        AddonRegistry(tmp_path, fetch=net),
        fetch=net,
        stream_guard=lambda _url: True,
        torrent=engine,
    )
    hub.registry.install(url)
    return hub


def test_hub_marks_torrent_playable_through_the_server(
    tmp_path: Path, motor: tuple[FakeMotor, str]
) -> None:
    engine = _engine(motor[1])
    hub = _hub_with(tmp_path, engine)
    try:
        direct, torrent = hub.streams("movie", "sx:1")["streams"]
    finally:
        hub.close()

    # HTTP direto vem antes, mesmo com qualidade menor.
    assert direct["kind"] == "url" and torrent["kind"] == "infoHash"
    assert torrent["playable"] is True and torrent["reason"] == ""
    assert torrent["p2p"] is True and "IP do servidor" in torrent["notice"]
    assert torrent["web_ready"] is False  # .mkv
    assert engine.read_ticket(_ticket(torrent["url"])) == (HASH, 1)
    assert torrent["url"].endswith("/Filme.2160p.mkv")
    assert _read(engine, torrent["url"])[2] == VIDEO
    assert motor[0].added[HASH].count("&tr=") == 1
    # Caminho do próprio servidor: não entra na lista de URLs do proxy.
    assert addon_hub.playable_urls({"streams": [direct, torrent]}) == [direct["url"]]


def test_hub_keeps_torrent_disabled_without_a_running_engine(
    tmp_path: Path, motor: tuple[FakeMotor, str]
) -> None:
    motor[0].alive = False
    for engine in (None, _engine(motor[1])):
        hub = _hub_with(tmp_path / str(id(engine)), engine)
        try:
            _direct, torrent = hub.streams("movie", "sx:1")["streams"]
        finally:
            hub.close()
        assert torrent["playable"] is False and "resolvedor" in torrent["reason"]
        assert "url" not in torrent and "p2p" not in torrent


# -- rota do Control Room ----------------------------------------------------


def _request(
    port: int, path: str, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", path, headers=headers or {})
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), body


def test_control_room_relays_the_stream_with_range(
    monkeypatch: pytest.MonkeyPatch, motor: tuple[FakeMotor, str]
) -> None:
    engine = _engine(motor[1])
    monkeypatch.setattr(crs, "_addon_hub", lambda: SimpleNamespace(torrent=engine))
    path = engine.path(HASH, None)

    with server_for() as port:
        assert path.endswith("/video")
        status, headers, body = _request(port, path)
        assert (status, body) == (200, VIDEO)
        assert headers["Content-Type"] == "video/mp4"
        assert headers["Cache-Control"] == "no-store"

        status, headers, body = _request(
            port,
            engine.path(HASH, None, filename="pasta/Um Filme.mp4"),
            {"Range": "bytes=5-9", "X-Forwarded-For": "203.0.113.7, 10.0.0.1"},
        )
        assert (status, body) == (206, VIDEO[5:10])
        # O nome no fim do caminho chega ao motor e escolhe o arquivo: aqui o
        # índice 1 seria o vídeo, e o nome pede a nota.
        status, _headers, body = _request(
            port, engine.path(HASH, 1, filename="filme/leia.txt")
        )
        assert (status, body) == (200, NOTE)
        assert headers["Content-Range"] == f"bytes 5-9/{len(VIDEO)}"
        assert engine._devices == {"127.0.0.1": HASH, "203.0.113.7": HASH}

        status, _headers, body = _request(port, addon_torrent.ROUTE + "bilhete.falso")
        assert status == 403 and json.loads(body)["error"] == "bilhete inválido"


def test_control_room_without_engine_answers_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(crs, "_addon_hub", lambda: SimpleNamespace(torrent=None))

    with server_for() as port:
        status, _headers, body = _request(port, addon_torrent.ROUTE + "x.y.z.w")

    assert status == 503 and "desligado" in json.loads(body)["error"]


def test_ticket_route_does_not_ask_for_the_device_bearer() -> None:
    gateway = SimpleNamespace(headers={crs.GATEWAY_HEADER: "1"})

    # O bilhete no caminho é a credencial; as outras rotas de addons seguem
    # exigindo o bearer quando o pedido vem pelo gateway.
    assert (
        crs._catalog_read_protected(gateway, addon_torrent.ROUTE + "a.b.c.d") is False
    )
    assert crs._catalog_read_protected(gateway, "/api/addons/streams/movie/x") is True


@pytest.mark.parametrize("endpoint", ["/settings", "/torrents", "/stream/video"])
def test_motor_disconnect_during_playback(motor, endpoint):
    from urllib.request import urlopen

    def opener(request, **kwargs):
        if urlparse(request.full_url).path == endpoint:
            raise ConnectionResetError
        return urlopen(request, **kwargs)

    engine = _engine(motor[1], opener=opener, settings={"CacheSize": 64})
    with pytest.raises(addon_torrent.TorrentError) as error:
        engine.open(_ticket(engine.path(HASH, None)))
    assert error.value.status == (503 if endpoint == "/settings" else 502)


def test_evicted_trackers_do_not_invalidate_tickets(motor, monkeypatch):
    state, base = motor
    monkeypatch.setattr(addon_torrent, "_MAX_REMEMBERED", 1)
    engine = _engine(base)
    path = engine.path(HASH, None, ["udp://tracker.invalid:123"])
    engine.path(OTHER, None)
    assert _read(engine, path)[2] == VIDEO
    assert "tracker.invalid" not in state.added[HASH]
