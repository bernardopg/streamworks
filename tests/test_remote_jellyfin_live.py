"""Prova do conector contra um Jellyfin de verdade em contêiner (ADD-10).

Fora do CI: baixa uma imagem de centenas de MB. Precisa de Docker e FFmpeg.

    STREAMWORKS_LIVE_JELLYFIN=1 pytest tests/test_remote_jellyfin_live.py -s

``STREAMWORKS_LIVE_JELLYFIN_IMAGE`` troca a imagem. A mídia é gerada na hora.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import remote_servers
from test_remote_servers import Setup, follow, tickets

pytestmark = pytest.mark.skipif(
    os.environ.get("STREAMWORKS_LIVE_JELLYFIN") != "1",
    reason="prova manual: defina STREAMWORKS_LIVE_JELLYFIN=1",
)
IMAGE = os.environ.get("STREAMWORKS_LIVE_JELLYFIN_IMAGE", "jellyfin/jellyfin:latest")
PASSWORD = "senha-sintetica"
#: O Jellyfin não guarda a posição de título com menos de cinco minutos.
SECONDS = "600"


class Admin:
    """O mínimo da API para preparar o servidor e ler a posição de volta."""

    def __init__(self, url: str) -> None:
        self.url, self.token, self.user = url, "", ""
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def call(self, method: str, path: str, body: object = None) -> Any:
        request = urllib.request.Request(
            self.url + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": 'MediaBrowser Client="prova", Device="prova", '
                f'DeviceId="prova", Version="1", Token="{self.token}"',
            },
        )
        with self._open(request, timeout=30) as response:
            raw = response.read()
        return json.loads(raw) if raw else None

    def movies(self) -> dict[str, float]:
        found = self.call(
            "GET",
            f"/Items?userId={self.user}&recursive=true&includeItemTypes=Movie",
        )
        return {
            item["Name"]: item["UserData"]["PlaybackPositionTicks"] / 10_000_000
            for item in found["Items"]
        }


def run(*command: str) -> str:
    done = subprocess.run(command, check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def admin(tmp_path: Path) -> Iterator[Admin]:
    source = ["-f", "lavfi", "-i", "testsrc=size=320x180:rate=10"]
    source += ["-f", "lavfi", "-i", "sine=frequency=440", "-t", SECONDS]
    for name, codecs in (
        (
            "Direto (2020).mp4",
            ["libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac"],
        ),
        ("Convertido (2021).mkv", ["mpeg4", "-c:a", "ac3"]),
    ):
        folder = tmp_path / "media" / name.rsplit(".", 1)[0]
        folder.mkdir(parents=True)
        run("ffmpeg", "-v", "error", *source, "-c:v", *codecs, str(folder / name))
    media = f"{tmp_path / 'media'}:/media:ro"
    box = run(
        "docker", "run", "-d", "--rm", "-p", "127.0.0.1::8096", "-v", media, IMAGE
    )
    try:
        port = run("docker", "port", box, "8096/tcp").rsplit(":", 1)[1]
        made = Admin(f"http://127.0.0.1:{port}")
        until = time.monotonic() + 90
        while True:
            try:
                made.call("GET", "/Startup/User")
                break
            except OSError as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                assert time.monotonic() < until, "o Jellyfin não subiu"
                time.sleep(1)
        made.call("POST", "/Startup/User", {"Name": "Ana", "Password": PASSWORD})
        made.call("POST", "/Startup/Complete")
        login = made.call(
            "POST", "/Users/AuthenticateByName", {"Username": "Ana", "Pw": PASSWORD}
        )
        made.token, made.user = login["AccessToken"], login["User"]["Id"]
        made.call(
            "POST",
            "/Library/VirtualFolders?name=Filmes&collectionType=movies",
            {"LibraryOptions": {"PathInfos": [{"Path": "/media"}]}},
        )
        while len(made.movies()) < 2:
            assert time.monotonic() < until, "a biblioteca não foi lida"
            made.call("POST", "/Library/Refresh")
            time.sleep(3)
        yield made
    finally:
        run("docker", "stop", "-t", "1", box)


def test_browse_play_and_report(
    admin: Admin, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    setup = Setup(tmp_path / "data")
    addon = setup.add(kind="jellyfin", url=admin.url, username="Ana", password=PASSWORD)
    print(IMAGE, setup.registry.public_list()[0]["description"])
    (row,) = setup.get("/api/addons/catalogs")["catalogs"]
    items = setup.items(addon, "movie", row["id"])["items"]
    assert len(items) == 2
    issued = tickets(items)
    for item in items:
        stream = setup.streams("movie", item["id"])["streams"][0]
        assert stream["web_ready"], stream
        issued += tickets(stream)
        if stream["url"].endswith(".m3u8"):
            url = stream["url"]
            for _level in ("master", "mídia"):
                manifest = setup.read(url)[1]
                assert "ApiKey" not in manifest.decode()
                issued += tickets(manifest)
                line = next(x for x in manifest.decode().splitlines() if x[:2] == "..")
                url = follow(urlsplit(url).path, line)
            assert setup.read(url)[1][:1] == b"G"  # sincronismo do MPEG-TS
        else:
            answer, body = setup.read(stream["url"], "bytes=0-99")
            assert answer.status == 206 and len(body) == 100
        for event, position in (("start", 0), ("pause", 180), ("stop", 200.5)):
            report = {
                "stream": stream["url"],
                "event": event,
                "position": position,
                "duration": 600,
            }
            assert setup.post(remote_servers.PROGRESS_PATH, report)[0] == 200
            if event != "start":
                assert admin.movies()[item["name"]] == position
    # Nenhum bilhete leva o token, e nenhum sobrevive à troca de credencial.
    with closing(sqlite3.connect(setup.servers.db_path)) as connection:
        (saved,) = connection.execute("SELECT credential FROM servers").fetchone()
    assert len(issued) > 100 and json.loads(saved)["token"] not in json.dumps(issued)
    assert "apikey" not in json.dumps(issued).lower()
    login = {"id": addon, "username": "Ana", "password": PASSWORD}
    assert setup.post(remote_servers.LOGIN_PATH, login)[0] == 200
    for url in (stream["url"], items[0]["poster"]):
        with pytest.raises(remote_servers.RemoteStreamError, match="inválido"):
            setup.read(url)
    fresh = setup.items(addon, "movie", row["id"])["items"][0]
    assert len(setup.read(fresh["poster"])[1]) > 100
    assert setup.post("/api/addons/remove", {"id": addon})[0] == 200
    setup.hub.close()
