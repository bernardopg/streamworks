"""O prazo de ``addon_fetch`` é absoluto, contra servidores lentos de verdade."""

from __future__ import annotations

import io
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import addon_fetch
import pytest
from addon_fetch import AddonFetchError
from addon_lists import ListStore, xtream_url

HOSTS = frozenset({"127.0.0.1"})
HEAD = b"HTTP/1.1 200 OK\r\n"
M3U = (
    '#EXTM3U\n#EXTINF:-1 group-title="Notícias",Canal Um\n'
    "http://live.exemplo.invalid/live/u/p/1.ts\n"
    "#EXTINF:-1,Filme (2024)\nhttp://vod.exemplo.invalid/movie/u/p/2.mp4\n"
)


@contextmanager
def tcp_server(answer: Callable[[socket.socket, bytes], None]) -> Iterator[str]:
    """Servidor TCP cru: ``answer`` recebe a conexão e a primeira linha."""
    listener = socket.create_server(("127.0.0.1", 0))

    def serve(connection: socket.socket) -> None:
        with connection:
            try:
                answer(connection, connection.recv(4096).split(b"\r\n")[0])
            except OSError:
                pass  # o cliente desistiu, como deve

    def accept() -> None:
        while True:
            try:
                connection, _peer = listener.accept()
            except OSError:
                return
            threading.Thread(target=serve, args=(connection,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        listener.shutdown(socket.SHUT_RDWR)
        listener.close()


def drip(prefix: bytes, unit: bytes = b"x") -> Callable[[socket.socket, bytes], None]:
    """Manda ``prefix`` e depois ``unit`` a cada 40 ms, por 2 s."""

    def answer(connection: socket.socket, _line: bytes) -> None:
        connection.sendall(prefix)
        for _turn in range(50):
            connection.sendall(unit)
            time.sleep(0.04)

    return answer


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(drip(HEAD + b"Content-Length: 1000\r\n\r\n"), id="corpo"),
        pytest.param(drip(HEAD + b"\r\n"), id="corpo sem tamanho"),
        pytest.param(drip(HEAD + b"X-Lento: "), id="cabeçalho"),
        pytest.param(
            drip(HEAD + b"Transfer-Encoding: chunked\r\n\r\n", b"1\r\nx\r\n"),
            id="blocos",
        ),
        pytest.param(
            drip(HEAD + b"Transfer-Encoding: chunked\r\n\r\n", b"0"),
            id="tamanho do bloco",
        ),
    ],
)
@pytest.mark.parametrize("reader", ["fetch", "download"])
def test_a_dripping_server_does_not_stretch_the_deadline(
    reader: str, answer: Callable[[socket.socket, bytes], None]
) -> None:
    with tcp_server(answer) as base:
        started = time.monotonic()
        with pytest.raises(AddonFetchError, match="timeout"):
            if reader == "fetch":
                addon_fetch.fetch(f"{base}/", limit=4096, timeout=0.1, allowed=HOSTS)
            else:
                addon_fetch.download(
                    f"{base}/", io.BytesIO(), limit=4096, timeout=0.1, allowed=HOSTS
                )
        assert time.monotonic() - started < 0.3


def test_a_slow_server_inside_the_deadline_is_read_whole() -> None:
    def answer(connection: socket.socket, _line: bytes) -> None:
        connection.sendall(HEAD + b"Content-Length: 5\r\n\r\n")
        for byte in b"lento":
            connection.sendall(bytes([byte]))
            time.sleep(0.02)

    with tcp_server(answer) as base:
        body, _age = addon_fetch.fetch(f"{base}/", limit=5, timeout=5, allowed=HOSTS)
    assert body == b"lento"


def test_silent_addresses_share_one_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[float] = []

    def silent(_address: object, timeout: float) -> socket.socket:
        attempts.append(timeout)
        time.sleep(timeout)
        raise TimeoutError

    monkeypatch.setattr(socket, "create_connection", silent)
    monkeypatch.setattr(addon_fetch, "CONNECT_ATTEMPT_SECONDS", 0.06)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        addon_fetch._connect_any(["11.0.0.1"] * 9, 80, 0.1)
    assert time.monotonic() - started < 0.3
    assert len(attempts) == 2 and attempts[1] < 0.05


def test_a_slow_resolver_is_inside_the_deadline() -> None:
    release = threading.Event()

    def slow(_host: str, _port: int) -> list[str]:
        release.wait(5)
        return ["127.0.0.1"]

    try:
        for reader in ("fetch", "download"):
            started = time.monotonic()
            with pytest.raises(AddonFetchError, match="timeout"):
                if reader == "fetch":
                    addon_fetch.fetch(
                        "https://a.invalid/", limit=9, timeout=0.05, resolver=slow
                    )
                else:
                    addon_fetch.download(
                        "http://a.invalid/",
                        io.BytesIO(),
                        limit=9,
                        timeout=0.05,
                        resolver=slow,
                    )
            assert time.monotonic() - started < 0.2
    finally:
        release.set()


def test_stuck_resolvers_do_not_pile_up_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(addon_fetch, "_RESOLVING", threading.BoundedSemaphore(2))
    release = threading.Event()
    asked: list[str] = []

    def stuck(host: str, _port: int) -> list[str]:
        asked.append(host)
        release.wait(5)
        return ["11.0.0.1"]

    try:
        for number in range(5):
            with pytest.raises(AddonFetchError, match="timeout"):
                addon_fetch._resolve_within(stuck, f"h{number}", 80, 0.02)
        assert asked == ["h0", "h1"]
    finally:
        release.set()
    # As vagas voltam quando o sistema enfim responde.
    assert addon_fetch._resolve_within(lambda *_: ["11.0.0.2"], "h", 80, 2) == [
        "11.0.0.2"
    ]


def test_resolver_failures_keep_their_meaning(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(_host: str, _port: int) -> list[str]:
        raise OSError("não existe")

    with pytest.raises(AddonFetchError, match="network"):
        addon_fetch.fetch("https://a.invalid/", limit=9, timeout=2, resolver=missing)
    with pytest.raises(AddonFetchError, match="timeout"):
        addon_fetch._resolve_within(missing, "h", 80, 0)

    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(addon_fetch, "_RESOLVING", slots)

    def refuse(_thread: threading.Thread) -> None:
        raise RuntimeError("sem threads")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        with pytest.raises(AddonFetchError, match="network"):
            addon_fetch._resolve_within(missing, "h", 80, 1)
    assert slots.acquire(blocking=False)


@pytest.mark.parametrize("sized", [True, False])
def test_a_slow_target_does_not_end_in_success(sized: bool) -> None:
    class Slow(io.BytesIO):
        def write(self, data: bytes) -> int:  # type: ignore[override]
            time.sleep(0.15)
            return super().write(data)

    def answer(connection: socket.socket, _line: bytes) -> None:
        length = b"Content-Length: 5\r\n" if sized else b""
        connection.sendall(HEAD + length + b"\r\nlento")

    with tcp_server(answer) as base:
        with pytest.raises(AddonFetchError, match="timeout"):
            addon_fetch.download(
                f"{base}/", Slow(), limit=99, timeout=0.05, allowed=HOSTS
            )


def test_reading_after_the_deadline_does_not_wait() -> None:
    near, far = socket.socketpair()
    with near, far:
        far.sendall(b"x")
        reader = addon_fetch._DeadlineReader(near, 10.0, lambda: 10.0)
        with pytest.raises(TimeoutError):
            reader.read(1)
        reader.close()


def test_connection_without_a_deadline() -> None:
    with tcp_server(lambda _connection, _line: None) as base:
        port = int(base.rsplit(":", 1)[1])
        with addon_fetch._connect_any(["127.0.0.1"], port, None) as connection:
            assert connection.gettimeout() is None


@pytest.mark.parametrize("chunked", [False, True])
def test_m3u_and_xtream_load_the_same_over_a_real_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chunked: bool
) -> None:
    """A leitura com prazo não muda o que as listas recebem."""
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    text = M3U + "".join(
        f"#EXTINF:-1,Canal {n}\nhttp://live.exemplo.invalid/live/u/p/{n}.ts\n"
        for n in range(10, 3000)
    )
    archive = b'[{"stream_id": 1, "tv_archive": 1, "tv_archive_duration": 3}]'

    def answer(connection: socket.socket, line: bytes) -> None:
        body = b"[]"
        if b"get.php" in line or b"lista.m3u" in line:
            body = text.encode()
        elif b"get_live_streams" in line:
            body = archive
        if chunked:
            connection.sendall(HEAD + b"Transfer-Encoding: chunked\r\n\r\n")
            for start in range(0, len(body), 1000):
                part = body[start : start + 1000]
                connection.sendall(b"%x\r\n%s\r\n" % (len(part), part))
            connection.sendall(b"0\r\n\r\n")
        else:
            connection.sendall(HEAD + b"Content-Length: %d\r\n\r\n" % len(body) + body)

    with tcp_server(answer) as base:
        lists = ListStore(tmp_path)
        m3u = lists.add("m3u", "Lista", f"{base}/lista.m3u")
        xtream = lists.add("xtream", "Conta", xtream_url(base, "u", "p"))
    public = lists.public()
    for key, catchup in ((m3u, 0), (xtream, 1)):
        info = public[lists.addon_id(key)]
        assert (info["live"], info["movies"], info["error"]) == (2991, 1, "")
        assert info["catchup"] == catchup
