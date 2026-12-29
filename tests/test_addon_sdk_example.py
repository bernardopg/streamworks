"""ADD-12: o addon de exemplo, instalado e consultado de ponta a ponta.

O servidor de exemplo roda em 127.0.0.1 e o Control Room fala com ele pela
busca real (``addon_fetch``), com o host liberado como faria o dono de um
addon na rede local.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from functools import partial
from pathlib import Path

import addon_fetch
import addon_hub
import pytest
from addon_registry import AddonRegistry

from tools.addon_sdk import example_addon


@pytest.fixture
def media(tmp_path: Path) -> Path:
    folder = tmp_path / "videos"
    (folder / "sub").mkdir(parents=True)
    (folder / "Filme.Um_2024.mp4").write_bytes(bytes(range(256)) * 4)
    (folder / "outro filme.mkv").write_bytes(b"mkv")
    (folder / "lista.m3u8").write_text("#EXTM3U\n", encoding="utf-8")
    (folder / "vazio.mp4").write_bytes(b"")
    (folder / "notas.txt").write_text("não é vídeo", encoding="utf-8")
    cue = "1\n00:00:01,000 --> 00:00:03,000\nOlá\n"
    (folder / "Filme.Um_2024.pt.srt").write_text(cue, encoding="utf-8")
    (folder / "Filme.Um_2024.srt").write_text(cue, encoding="utf-8")
    (folder / "Filme.Um_2024.final-cut.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (folder / "Filme.Um_20245.srt").write_text(cue, encoding="utf-8")
    (folder / "sub" / "seg0.ts").write_bytes(b"segmento")
    (tmp_path / "fora.mp4").write_bytes(b"fora da pasta")
    return folder


@pytest.fixture
def addon_url(media: Path) -> Iterator[str]:
    server = example_addon.build_server(media, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _get(url: str, **headers: str) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, dict(error.headers), error.read()


def test_installed_through_the_real_fetch_and_played(
    tmp_path: Path, addon_url: str
) -> None:
    fetch = partial(addon_fetch.fetch, allowed=frozenset({"127.0.0.1"}))
    registry = AddonRegistry(tmp_path / "data", fetch=fetch)
    guard = partial(addon_fetch.stream_url_allowed, allowed=frozenset({"127.0.0.1"}))
    hub = addon_hub.AddonHub(registry, fetch=fetch, stream_guard=guard)
    try:
        installed = registry.install(f"{addon_url}/manifest.json")
        assert installed["id"] == example_addon.ADDON_ID and installed["catalogs"] == 1

        page = hub.catalog(example_addon.ADDON_ID, "movie", "pasta")
        names = [item["name"] for item in page["items"]]
        assert names == ["Filme Um 2024", "lista", "outro filme", "vazio"]
        found = hub.search("OUTRO")["rows"][0]["items"]
        assert [item["name"] for item in found] == ["outro filme"]

        movie = page["items"][0]
        assert hub.meta("movie", movie["id"])["meta"]["name"] == "Filme Um 2024"
        (stream,) = hub.streams("movie", movie["id"])["streams"]
        assert stream["playable"] is True and stream["size"] == 1024
        assert stream["url"] == f"{addon_url}/media/Filme.Um_2024.mp4"
        assert hub.streams("movie", "pasta:inexistente")["streams"] == []
        assert hub.meta("movie", "pasta:inexistente")["ok"] is False

        # As legendas ao lado do vídeo chegam ao player já em WebVTT.
        # Português vem na frente: é a que o player liga primeiro.
        assert [(item["lang"], item["label"]) for item in stream["subtitles"]] == [
            ("pt", "Português"),
            ("und", "UND"),
            ("und", "UND"),
        ]
        track = stream["subtitles"][0]
        assert hub.subtitle_vtt(track["url"]) == (
            "WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\nOlá\n"
        )

        status, headers, body = _get(stream["url"], Range="bytes=10-19")
        assert status == 206 and body == bytes(range(10, 20))
        assert headers["Content-Range"] == "bytes 10-19/1024"
    finally:
        hub.close()


def test_media_ranges_and_paths(addon_url: str) -> None:
    media = f"{addon_url}/media"
    status, headers, body = _get(f"{media}/Filme.Um_2024.mp4")
    assert status == 200 and len(body) == 1024 and headers["Accept-Ranges"] == "bytes"
    assert _get(f"{media}/Filme.Um_2024.mp4", Range="bytes=-4")[2] == bytes(
        range(252, 256)
    )
    assert len(_get(f"{media}/Filme.Um_2024.mp4", Range="bytes=1000-")[2]) == 24
    for bad in ("bytes=2000-", "bytes=5-1", "bytes=-0", "bytes=-", "itens=1-2"):
        status, headers, _ = _get(f"{media}/Filme.Um_2024.mp4", Range=bad)
        assert status == 416 and headers["Content-Range"] == "bytes */1024", bad
    assert _get(f"{media}/vazio.mp4")[:1] == (200,)
    assert _get(f"{media}/sub/seg0.ts")[2] == b"segmento"
    status, headers, _ = _get(f"{media}/lista.m3u8")
    assert status == 200 and headers["Content-Type"] == "application/vnd.apple.mpegurl"
    # Nada fora da pasta, por ``..`` codificado ou não.
    for escape in ("../fora.mp4", "..%2Ffora.mp4", "inexistente.mp4", "sub"):
        assert _get(f"{media}/{escape}")[0] == 404, escape
    head = urllib.request.Request(f"{media}/Filme.Um_2024.mp4", method="HEAD")  # noqa: S310
    with urllib.request.urlopen(head, timeout=5) as response:  # noqa: S310
        assert response.headers["Content-Length"] == "1024" and response.read() == b""


def test_routes_and_json_shape(addon_url: str, media: Path) -> None:
    status, headers, body = _get(f"{addon_url}/manifest.json")
    assert status == 200 and headers["Access-Control-Allow-Origin"] == "*"
    assert json.loads(body)["id"] == example_addon.ADDON_ID
    library = example_addon.Library(media, "http://exemplo.invalid/")
    assert len(library.catalog(skip=3)["metas"]) == 1
    assert example_addon.route(
        library, "/catalog/movie/pasta/skip=x&search=um.json"
    ) == {
        "metas": [
            {
                "id": example_addon.content_id("Filme.Um_2024.mp4"),
                "type": "movie",
                "name": "Filme Um 2024",
            }
        ]
    }
    mkv = example_addon.content_id("outro filme.mkv")
    stream = library.streams(mkv)["streams"][0]
    assert stream["url"] == "http://exemplo.invalid/media/outro%20filme.mkv"
    assert stream["behaviorHints"]["notWebReady"] is True
    for missing in (
        "/nada",
        "/nada.json",
        "/catalog/series/pasta.json",
        "/outro/movie/x.json",
    ):
        assert example_addon.route(library, missing) is None
        assert _get(f"{addon_url}{missing}")[0] == 404
    assert example_addon.Library(media / "nao-existe", "").files() == {}
    assert example_addon.Library(media / "nao-existe", "").subtitles("a.mp4") == []
    assert example_addon.parse_extra("&a=1&b") == {"a": "1", "b": ""}
    # Nome que vira vazio depois da limpeza cai no nome do arquivo.
    assert example_addon.title("___.mp4") == "___.mp4"


def test_main_refuses_a_missing_folder_and_serves(
    tmp_path: Path,
    media: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        example_addon.main(["--media-dir", str(tmp_path / "nao-existe")])

    def interrupted(_self: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(example_addon.ThreadingHTTPServer, "serve_forever", interrupted)
    assert example_addon.main(["--media-dir", str(media), "--port", "0"]) == 0
    assert "/manifest.json" in capsys.readouterr().out
