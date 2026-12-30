"""CFG-00: chave, fonte e host mudados pela API valem sem reiniciar nada.

A Control Room, o bot e o job são os de verdade, cada um no seu processo, sobre
a mesma raiz. O teste muda a configuração pela API que a interface usa e confere
o próximo pedido, o próximo comando do bot e o próximo run. O Telegram, a lista
de canais e o TMDB são servidores locais.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import runtime_settings
from iptv_catalog import CatalogStore, PipelineRun
from support.control_room import (
    CHAT,
    ControlRoom,
    Telegram,
    control_room,
    environment,
    make_root,
    run_job,
    telegram_bot,
)
from support.media_server import Backend, Reply, media_server

DEAD = "morto.invalid"
RETRIES = "IPTV_ACTIVE_TRANSIENT_RETRIES"


class Origin(Backend):
    """Duas listas de canais, uma lista de filmes sem capa e um TMDB vazio."""

    def answer(self, method, path, query, headers, body):
        if path == "/filmes.m3u":
            film = "https://a.invalid/movie/u/p/1.mp4"
            return Reply(200, f"#EXTM3U\n#EXTINF:-1,Filme Sem Capa\n{film}\n".encode())
        if path.endswith(".m3u"):
            name = path.strip("/").removesuffix(".m3u")
            rows = "".join(
                f"#EXTINF:-1,Canal {name} {host}\n{url}/{name}.ts\n"
                for host, url in (("vivo", self.url), ("morto", f"http://{DEAD}"))
            )
            return Reply(200, f"#EXTM3U\n{rows}".encode())
        return Reply(200, {"results": []}) if path.startswith("/3/") else Reply(404)


def seed_dead_host(root: Path) -> None:
    """Três runs em que o host nunca respondeu: o que o /hosts do bot sugere."""
    with CatalogStore(root / "data" / "catalog.db") as catalog, catalog.transaction():
        for day in (1, 2, 3):
            run = PipelineRun(f"run-{day}", f"2026-07-0{day}T00:00:00", "cfg")
            catalog.upsert_run(run, status="completed", finished_at=run.started_at)
            for number in range(100):
                entry = SimpleNamespace(url=f"http://{DEAD}/{number}.ts")
                catalog.record_validation(run, entry, False, "http=404", None, False)


def run_facts(root: Path) -> tuple[set[str], int]:
    """O que o último run validou e com quantas retentativas."""
    (report,) = (root / "data" / "reports").glob("*/validation.json")
    playlist = (root / "playlists" / "current" / "normalized.m3u").read_text()
    urls = {line for line in playlist.splitlines() if line.startswith("http")}
    return urls, json.loads(report.read_text())["active_transient_retries"]


def eventually(check: Any, message: str) -> None:
    deadline = time.monotonic() + 10
    while not check():
        assert time.monotonic() < deadline, message
        time.sleep(0.02)


def test_key_source_and_host_apply_without_restart(tmp_path) -> None:
    dotenv = {
        "TELEGRAM_BOT_TOKEN": "token-antigo",
        "TELEGRAM_CHAT_ID": str(CHAT),
        "IPTV_STREAM_VAULT": "0",
        # Na bancada local o 404 da origem não precisa de confirmação do ffmpeg.
        "IPTV_ACTIVE_PROBE": "0",
    }
    root = make_root(tmp_path / "raiz", dotenv)
    seed_dead_host(root)
    env = {**dotenv, "STREAMWORKS_ADDON_ALLOWED_HOSTS": "127.0.0.1"}
    with media_server(Origin()) as origin, media_server(Telegram()) as telegram:
        first = f"antiga|{origin.url}/antiga.m3u|country/br\n"
        (root / "config" / "sources.txt").write_text(first, encoding="utf-8")
        runtime_settings.save(root / "config", {"IPTV_LOG_REQUESTS": "0"})
        redirects = {"https://api.themoviedb.org": origin.url}
        with (
            control_room(root, {**env, "IPTV_CONTROL_TOKEN": "c"}, redirects) as room,
            telegram_bot(root, env, telegram) as bot,
        ):
            room.token = "c"
            # Antes: tudo lido uma vez, para um cache preso aparecer depois.
            room.call("GET", "/api/state")
            assert "[http]" not in room.log
            token, answer = telegram.command("/sources")
            assert token == "token-antigo" and "Ativas explícitas: 1" in answer
            assert DEAD in telegram.command("/hosts")[1]
            assert "8 workers" not in telegram.command("/full")[1]
            run_job(root)
            assert run_facts(root) == (
                {f"{origin.url}/antiga.ts", f"http://{DEAD}/antiga.ts"},
                1,
            )

            change_everything(room, origin)
            # Próximo pedido.
            room.call("GET", "/api/state")
            eventually(lambda: "/api/state" in room.log, "o registro HTTP não ligou")
            for kind, item in (("sources", "nova"), ("blocked_hosts", DEAD)):
                items = room.call("GET", f"/api/config-items?kind={kind}")["items"]
                assert item in {row["id"] for row in items}
            assert_tmdb_key(room, origin, "tmdb-novo")
            # Próximo comando do bot. O que já esperava resposta usa o antigo.
            telegram.command("/count")
            token, answer = telegram.command("/sources")
            assert token == "token-novo" and "Ativas explícitas: 2" in answer
            assert DEAD not in telegram.command("/hosts")[1]
            assert "8 workers" in telegram.command("/full")[1]
            # Próximo run.
            run_job(root)
            assert run_facts(root) == (
                {f"{origin.url}/antiga.ts", f"{origin.url}/nova.ts"},
                3,
            )
            assert room.process.poll() is None and bot.poll() is None


def change_everything(room: ControlRoom, origin: Backend) -> None:
    values = {"IPTV_LOG_REQUESTS": "1", RETRIES: 3, "IPTV_PRESET_WORKERS": 8}
    room.call("POST", "/api/runtime-settings", {"env": values})
    for key, value in (
        ("TELEGRAM_BOT_TOKEN", "token-novo"),
        ("TMDB_API_TOKEN", "tmdb-novo"),
    ):
        secret = {"action": "set", "key": key, "value": value}
        room.call("POST", "/api/secrets", secret)
    fields = {"name": "nova", "url": f"{origin.url}/nova.m3u", "group": "country/br"}
    for kind, row in (("sources", fields), ("blocked_hosts", {"host": DEAD})):
        body = {"kind": kind, "action": "add", "fields": row}
        room.call("POST", "/api/config-items", body)


def assert_tmdb_key(room: ControlRoom, origin: Backend, key: str) -> None:
    """A ficha de um título de lista consulta o TMDB com a chave da interface."""
    body = {"kind": "m3u", "name": "Filmes", "url": f"{origin.url}/filmes.m3u"}
    addon = room.call("POST", "/api/addons/lists", body)["addon"]["id"]
    page = room.call("GET", f"/api/addons/catalog/{addon}/movie/filmes")
    room.call("GET", f"/api/addons/meta/movie/{page['items'][0]['id']}")

    def asked() -> bool:
        return any(
            call[1].startswith("/3/") and call[3]["Authorization"] == f"Bearer {key}"
            for call in origin.calls
        )

    eventually(asked, "o TMDB não foi consultado com a chave nova")


# -- jobs -------------------------------------------------------------------------


@pytest.mark.parametrize("script", ["run_pipeline_remote.sh", "run_vod_remote.sh"])
def test_every_run_takes_the_saved_values(tmp_path: Path, script: str) -> None:
    root = make_root(tmp_path / "raiz", {RETRIES: "1", "TMDB_API_TOKEN": "antigo"})
    names = (RETRIES, "TMDB_API_TOKEN", "STREAMWORKS_SETTINGS_VERSION")
    (root / "streamworks").write_text(
        "import os, sys\n"
        f"print(*[os.environ.get(n) for n in {names}], file=open('env.txt', 'a'))\n"
    )
    config = root / "config"
    runtime_settings.save(config, {RETRIES: 4})
    secret = {"action": "set", "key": "TMDB_API_TOKEN", "value": "novo"}
    assert runtime_settings.secret_store.change(config, secret)["ok"]
    run_job(root, script)
    version = runtime_settings.payload(config, {})["version"]
    seen = set((root / "env.txt").read_text().splitlines())
    assert seen == {f"4 novo {version}"}


def test_every_accepted_value_starts_the_pipeline(tmp_path: Path) -> None:
    """O maior valor de cada ajuste e, nos decimais, um que não é inteiro."""
    values = {
        setting.key: setting.choices[-1]
        if setting.choices
        else True
        if setting.kind == "bool"
        else setting.maximum - (0.5 if setting.kind == "float" else 0)
        for setting in runtime_settings.SETTINGS
    }
    assert runtime_settings.save(tmp_path, values)["ok"]
    done = subprocess.run(
        [sys.executable, "-c", "import iptv_pipeline"],
        env={
            **environment(tmp_path, runtime_settings.load(tmp_path)),
            "PYTHONPATH": str(Path(runtime_settings.__file__).parent),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-600:]


def test_notifications_use_the_rotated_bot_token(tmp_path: Path) -> None:
    """O script relê o ``.env``; o token trocado pela interface vence."""
    dotenv = {"TELEGRAM_BOT_TOKEN": "token-antigo", "TELEGRAM_CHAT_ID": str(CHAT)}
    root = make_root(tmp_path / "raiz", dotenv)

    def notify() -> str:
        subprocess.run(
            ["bash", str(root / "tools/ci/notify_telegram.sh"), "--warn", "a", "b"],
            env=environment(root, {"STREAMWORKS_TELEGRAM_LOG": str(root / "sent.log")}),
            capture_output=True,
            check=False,
        )
        return (root / "curl.log").read_text().splitlines()[-1]

    assert "/bottoken-antigo/" in notify()
    secret = {"key": "TELEGRAM_BOT_TOKEN", "value": "token-novo"}
    change = runtime_settings.secret_store.change
    assert change(root / "config", {"action": "set", **secret})["ok"]
    assert "/bottoken-novo/" in notify()
    assert change(root / "config", {"action": "revoke", **secret})["ok"]
    assert "/bottoken-antigo/" in notify()
