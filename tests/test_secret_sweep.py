"""CFG-00: nenhum segredo em API, log, diagnóstico, relatório ou auditoria.

Cada lugar que guarda credencial recebe um valor sentinela próprio, pela API que
a interface usa. Depois o teste lê tudo o que o sistema mostra e procura cada
valor em claro, em base64 e percent-encoded, também dentro de URL.

As rotas GET saem do código da Control Room e do ``Caddyfile``. Rota nova sem
parâmetro entra sozinha. A que lê a consulta ou parte do caminho reprova até
ganhar em ``cases()`` um exemplo que responda 200: um 400 por falta de parâmetro
não prova nada. Todo cenário declara o status esperado.
"""

from __future__ import annotations

import ast
import base64
import fnmatch
import functools
import gzip
import hashlib
import inspect
import json
import re
import subprocess
import sys
import textwrap
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple
from urllib.parse import quote

import addon_hub
import catalog_v3
import channel_index
import control_room_server as crs
import pytest
import remote_servers
import secret_store
from iptv_pipeline import Entry
from iptv_vod import build_vod_database
from iptv_vod_catalog import VOD_SNAPSHOT_CONTRACT
from support import media_server
from support.control_room import (
    CHAT,
    REPO,
    ControlRoom,
    control_room,
    environment,
    make_root,
    running_stages,
)
from support.media_server import Backend, Dav, Jellyfin, Plex, Reply
from support.secret_sentinels import Sentinels
from support.stalker_portal import stalker_portal
from support.tracking_server import tracking_server

#: A exceção de docs/reference/configuration.md, "Trocar e revogar segredos":
#: "Copiar link" leva o ``PLAYLIST_TOKEN`` do ambiente, e a rota não sai pelo
#: gateway.
PLAYLISTS = "/api/playlists"
PLAYLIST_TOKEN = "ambiente:PLAYLIST_TOKEN"
#: Rotas que não dá para responder 200 aqui, com quem prova o caminho feliz.
WITHOUT_SUCCESS = {
    "/api/addons/torrent/": "motor de torrent externo: tests/test_addon_torrent.py",
    "/api/addons/acestream/": "motor AceStream: tests/test_addon_acestream.py",
    "/api/logo-proxy": "só busca imagem em host público: tests/test_logo_p3.py",
    "/stream-seg": "exige sessão do ffmpeg: tests/test_control_room_transcode.py",
}
#: Onde a credencial mora: arquivos 0600, fora de qualquer rota.
VAULTS = {
    "data/runtime_secrets.json",
    "data/addons.db",
    "data/addon_lists.db",
    "data/remote_servers.db",
    "data/tracking.db",
}
#: Configuração do operador, em claro por definição (``.env`` e ``config/``), e
#: o registro completo que docs/operations/live-configuration.md declara.
OPERATOR_FILES = (".env", "config/*", "data/config_audit.jsonl")
#: Destes, os que o sistema cria: podem ter credencial, e só o dono lê.
PRIVATE_COPIES = ("config/*.bak", "data/config_audit.jsonl")


# -- rotas ------------------------------------------------------------------------


def _do_get() -> ast.FunctionDef:
    return _read_do_get(inspect.getsource(crs))


@functools.lru_cache(maxsize=1)
def _read_do_get(source: str) -> ast.FunctionDef:
    # Só o método: analisar o módulo inteiro custava um terço de segundo.
    start = source.index("        def do_GET(self)")
    end = source.index("\n        def ", start + 1)
    (handler,) = ast.parse(textwrap.dedent(source[start:end])).body
    assert isinstance(handler, ast.FunctionDef)
    return handler


def _compared(tree: ast.AST) -> tuple[set[str], set[str]]:
    """``(exatas, prefixos)`` que ``tree`` compara com o caminho do pedido."""
    exact: set[str] = set()
    prefixes: set[str] = set()

    def value(node: ast.expr) -> Any:
        return eval(compile(ast.Expression(node), "do_GET", "eval"), vars(crs))

    for node in ast.walk(tree):
        text = ast.unparse(node) if isinstance(node, ast.Compare | ast.Call) else ""
        if isinstance(node, ast.Compare) and "parsed.path" in text:
            assert ast.unparse(node.left) == "parsed.path", f"rota não lida: {text}"
            (operator,) = node.ops
            found = value(node.comparators[0])
            assert isinstance(operator, ast.Eq | ast.In), f"rota não lida: {text}"
            exact |= {found} if isinstance(operator, ast.Eq) else set(found)
        elif text.startswith("parsed.path.startswith("):
            found = value(node.args[0])
            prefixes |= {found} if isinstance(found, str) else set(found)
    return exact, prefixes


def get_routes() -> tuple[set[str], set[str]]:
    return _compared(_do_get())


def parametrised_routes() -> set[str]:
    """Rotas exatas cujo ramo do ``do_GET`` lê o pedido além do caminho.

    Passar ``parsed`` inteiro a uma função conta: ela pode ler a consulta.
    """
    found = set()
    for branch in ast.walk(_do_get()):
        if not isinstance(branch, ast.If):
            continue
        body = "\n".join(map(ast.unparse, [branch.test, *branch.body]))
        if re.search(r"\bparsed\b(?!\.path\b)", body):
            found |= _compared(branch.test)[0]
    return found


def addon_resources() -> set[str]:
    """O primeiro pedaço de ``/api/addons/<recurso>`` que o agregador atende."""
    tree = ast.parse(inspect.getsource(addon_hub.handle_get))
    return {
        item.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and ast.unparse(node.left) in {"parts", "parts[0]"}
        for item in ast.walk(node.comparators[0])
        if isinstance(item, ast.Constant)
    }


def gateway_routes() -> list[tuple[str, bool]]:
    """``(caminho na Control Room, pede credencial)`` dos GET do ``Caddyfile``."""
    text = (REPO / "deploy" / "docker" / "Caddyfile").read_text(encoding="utf-8")
    text = text.replace("\\\n", " ")
    routes = []
    for name in re.findall(r"^\t@(\w+)", text, re.MULTILINE):
        matcher = re.search(rf"^\t@{name} (\{{.*?^\t\}}|.*?$)", text, re.M | re.S)
        handler = re.search(rf"^\thandle @{name} \{{(.*?)^\t\}}", text, re.M | re.S)
        assert matcher and handler, f"bloco do gateway não lido: {name}"
        method = re.search(r"method (.*)", matcher[1])
        if method and "GET" not in method[1]:
            continue
        prefix = re.search(r"uri strip_prefix (\S+)", handler[1])
        assert prefix, name
        paths = re.search(r"path (.*)", matcher[1])
        assert paths, name
        marked = "header_up X-StreamWorks-Gateway 1" in handler[1]
        routes += [(path.removeprefix(prefix[1]), marked) for path in paths[1].split()]
    return routes


# -- contas -----------------------------------------------------------------------


class Panel(Backend):
    """Painel Xtream, lista M3U com token, addon configurado e fonte do run."""

    def answer(self, method, path, query, headers, body):
        if path == "/get.php":
            account = f"{quote(query['username'], '')}/{quote(query['password'], '')}"
            url = f"{self.url}/live/{account}/101.ts"
            return Reply(200, f"#EXTM3U\n#EXTINF:-1,Canal da Conta\n{url}\n".encode())
        if path == "/lista.m3u":
            url = f"{self.url}/tv/ao-vivo.m3u8"
            return Reply(200, f"#EXTM3U\n#EXTINF:-1,Canal\n{url}\n".encode())
        if path.endswith("/manifest.json"):
            row = {"type": "movie", "id": "filmes", "name": "Filmes"}
            manifest = {"id": "org.invalid.x", "version": "1.0.0", "name": "Cinema"}
            manifest |= {"resources": ["catalog"], "types": ["movie"]}
            return Reply(200, {**manifest, "catalogs": [row]})
        if "/catalog/" in path:
            return Reply(200, {"metas": []})
        if path == "/fonte.m3u":
            url = f"{self.url}/ausente-{len(query)}-{len(headers)}.ts"
            return Reply(200, f"#EXTM3U\n#EXTINF:-1,Canal Um\n{url}\n".encode())
        if path == "/tv/ao-vivo.m3u8":
            text = "#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\n0.ts\n"
            return Reply(200, text.encode(), "application/vnd.apple.mpegurl")
        return Reply(404)


class World:
    """Os serviços externos falsos e os segredos que cada um conhece."""

    def __init__(self, keys: Sentinels) -> None:
        self.keys = keys
        self.backends: list[Backend] = []

    @contextmanager
    def running(self) -> Iterator[World]:
        keys = self.keys
        self.jellyfin, self.emby = Jellyfin(), Jellyfin("Emby Server")
        self.emby.api_key = keys.value("emby")
        self.plex, self.dav, self.panel = Plex(), Dav({"Lua.mp4": 3}), Panel()
        self.plex.token, self.plex.account = keys.value("plex"), keys.value("plex.tv")
        self.plex.linked = True
        self.dav.token = keys.value("webdav")
        #: Debrid, TMDB e o resto: só sabem repetir o que receberam.
        self.echo = Backend()
        self.backends = [self.jellyfin, self.emby, self.plex, self.dav, self.panel]
        self.make_hostile(self.echo)
        serve = media_server.media_server
        with (
            serve(self.jellyfin),
            serve(self.emby),
            serve(self.plex),
            serve(self.dav),
            serve(self.panel),
            serve(self.echo),
            stalker_portal() as self.portal,
            tracking_server() as self.tracking,
        ):
            yield self

    @staticmethod
    def make_hostile(backend: Backend) -> None:
        """Todo pedido passa a falhar com a própria credencial na mensagem."""

        def refuse() -> Reply:
            message = repr(backend.calls[-1])
            return Reply(500, {"error": message, "message": message})

        backend.answers = {"/": refuse}


def register_accounts(room: ControlRoom, world: World) -> dict[str, str]:
    """Uma credencial em cada lugar, pelas rotas da interface."""
    keys = world.keys
    ids = {}

    def server(name: str, backend: Backend, url: str = "", **login: str) -> None:
        # Jellyfin e Emby são o mesmo tipo: quem diz qual é o servidor.
        kind = "jellyfin" if name == "emby" else name
        body = {"kind": kind, "name": name, "url": url or backend.url, **login}
        ids[name] = room.call("POST", remote_servers.ADD_PATH, body)["addon"]["id"]

    def account(kind: str, **fields: str) -> None:
        body = {"kind": kind, "name": f"Conta {kind}", **fields}
        ids[kind] = room.call("POST", "/api/addons/lists", body)["addon"]["id"]

    server("jellyfin", world.jellyfin, username="Ana", password=media_server.PASSWORD)
    keys.known("jellyfin: sessão", next(iter(world.jellyfin.tokens)))
    server("emby", world.emby, api_key=world.emby.api_key)
    server("webdav", world.dav, world.dav.url + world.dav.root, token=world.dav.token)
    flow = room.call("POST", remote_servers.PLEX_START, {})["flow"]
    status = room.call("POST", remote_servers.PLEX_STATUS, {"flow": flow})
    assert status["status"] == "authorized", status
    server("plex", world.plex, flow=flow, server=world.plex.machine)

    account(
        "xtream",
        server=world.panel.url,
        username="ana",
        password=keys.value("lista xtream"),
    )
    token = quote(keys.value("lista m3u"), "")
    account("m3u", url=f"{world.panel.url}/lista.m3u?token={token}")
    account("stalker", portal=world.portal.url, mac=keys.mac("lista stalker"))
    room.call("POST", "/api/addons/update", {"id": ids["stalker"], "enabled": True})
    url = f"{world.panel.url}/{keys.core('url de addon')}/manifest.json"
    ids["addon"] = room.call("POST", "/api/addons", {"url": url})["addon"]["id"]

    service = world.tracking
    device = {"interval": 1, "user_code": "ABCDE", "expires_in": 600}
    device["device_code"] = keys.value("trakt: login")
    service.fail("/oauth/device/code", (200, device, {}))
    service.fail("/oauth/pin", (200, device, {}))
    service.approved = True
    service.refresh = keys.value("trakt: renovação")
    for name in ("trakt", "simkl"):
        room.call("POST", "/api/tracking/connect", {"service": name})
    time.sleep(1.05)
    for name in ("trakt", "simkl"):
        service.access = keys.value(f"{name}: acesso")
        answer = room.call("POST", "/api/tracking/poll", {"service": name})
        assert answer["status"] == "connected"

    made = room.call(
        "POST", "/api/devices", {"label": "tv", "scopes": ["catalog", "preferences"]}
    )
    keys.known("token de aparelho", made["token"])
    ids["device"] = made["token"]
    return ids


# -- varredura --------------------------------------------------------------------


class Case(NamedTuple):
    path: str
    status: int = 200


#: Rotas sem parâmetro, com o status esperado na raiz de teste. A lista é à mão
#: de propósito: quem cria uma rota declara aqui que ela não lê nada do pedido,
#: ou dá em ``cases()`` um exemplo com os parâmetros dela.
PLAIN = {
    "/": 200,
    "/api/catalog-snapshot": 200,
    "/api/catalog-snapshot-budget": 200,
    "/api/config-sync": 200,
    "/api/devices": 200,
    "/api/freshness": 503,
    "/api/kodi/status": 200,
    "/api/library/export": 200,
    "/api/operations/overview": 200,
    "/api/playlist-status": 200,
    "/api/playlists": 200,
    "/api/preferences": 200,
    "/api/presets": 200,
    "/api/remote-status": 200,
    "/api/run-insights": 200,
    "/api/runtime-settings": 200,
    "/api/secrets": 200,
    "/api/state": 200,
    "/api/stats": 200,
    "/api/status": 200,
    "/api/validate/status": 200,
    "/app": 301,
    "/favicon.ico": 404,
}


def cases(room: ControlRoom, world: World, ids: dict[str, str]) -> dict[str, list]:
    """Pedidos das rotas que leem parâmetro, com o status de cada um."""

    def first(kind: str, media: str, row: str) -> str:
        page = room.call("GET", f"/api/addons/catalog/{ids[kind]}/{media}/{row}")
        return quote(page["items"][0]["id"], "")

    channels = {k: first(k, "tv", "canais") for k in ("xtream", "m3u", "stalker")}
    movies = {
        "jellyfin": first("jellyfin", "movie", "v1"),
        "emby": first("emby", "movie", "v1"),
        "plex": first("plex", "movie", "1"),
    }
    account = quote(world.keys.value("lista xtream"), "")
    private = quote(f"{world.panel.url}/live/ana/{account}/101.ts", "")
    # O endereço do stream ainda não foi entregue: o proxy tem de recusar.
    refused = {
        route: Case(f"{route}?url={private}", 403)
        for route in ("/api/logo-proxy", "/api/probe", "/hls-proxy")
    }
    for case in refused.values():
        assert room.request("GET", case.path)[0] == case.status, case
    streams = [f"/api/addons/streams/tv/{item}" for item in channels.values()]
    streams += [f"/api/addons/streams/movie/{i}?remote=1" for i in movies.values()]
    remote = room.call("GET", streams[3])["streams"][0]
    room.call("GET", streams[1])
    live = quote(f"{world.panel.url}/tv/ao-vivo.m3u8", "")
    series = room.call("GET", "/api/vod/series?limit=5")["items"][0]["id"]
    episodes = f"/api/vod/series/{series}/episodes"
    episode = room.call("GET", episodes)["items"][0]["id"]
    chunk = json.loads(
        room.request("GET", "/api/catalog-v2/manifest", headers=bearer(ids))[2]
    )["chunks"][0]["path"]
    v3 = json.loads(
        room.request("GET", "/api/catalog-v3/manifest", headers=bearer(ids))[2]
    )["parts"][0]["sha256"]
    kinds = [*crs.config_entities.FILES, "secrets", "runtime-settings"]
    page = "limit=5&offset=0&q=canal&country=BR"
    return {
        "/addon/": [
            Case(f"/addon/{ids['device']}/manifest.json"),
            Case(f"/addon/{ids['device']}/catalog/movie/x.json", 404),
        ],
        "/api/addons/": [
            Case("/api/addons/catalogs"),
            Case("/api/addons/debrid"),
            Case("/api/addons/acestream"),
            Case("/api/addons/search?q=Canal"),
            *(Case(f"/api/addons/catalog/{ids[k]}/tv/canais") for k in channels),
            Case(f"/api/addons/catalog/{ids['jellyfin']}/movie/v1?remote=1"),
            Case(f"/api/addons/catalog/{ids['addon']}/movie/filmes"),
            *(Case(f"/api/addons/meta/tv/{item}") for item in channels.values()),
            *(Case(f"/api/addons/meta/movie/{item}") for item in movies.values()),
            *map(Case, streams),
            Case(f"/api/addons/subtitles/movie/{movies['jellyfin']}"),
        ],
        "/api/addons": [Case("/api/addons?remote=1")],
        "/api/addons/torrent/": [Case("/api/addons/torrent/bilhete/filme.mkv", 503)],
        "/api/addons/acestream/": [Case("/api/addons/acestream/a.b/lista.m3u8", 403)],
        "/api/addons/remote/": [
            Case(remote["url"]),
            Case("/api/addons/remote/bilhete/video.mp4", 403),
        ],
        "/api/addons/subtitle": [
            Case(remote["subtitles"][0]["track"]),
            Case(f"/api/addons/subtitle?url={private}", 404),
        ],
        "/api/vod/": [Case("/api/vod/desconhecida", 404), Case("/api/vod/summary")],
        "/api/vod/summary": [Case("/api/vod/summary?view=titles")],
        "/api/vod/sources": [
            Case(f"/api/vod/sources?id={episode}"),
            Case("/api/vod/sources?id=x", 404),
        ],
        "/api/vod/movies": [Case(f"/api/vod/movies?{page}")],
        "/api/vod/recordings": [Case(f"/api/vod/recordings?{page}")],
        "/api/vod/series": [Case(f"/api/vod/series?{page}")],
        "/api/vod/series/": [
            Case(f"{episodes}?season=1"),
            Case("/api/vod/series/x/episodes", 404),
        ],
        "/api/categories": [Case("/api/categories?playlists=functional")],
        "/api/channels": [Case(f"/api/channels?category=todos&{page}")],
        "/api/channel-groups": [
            Case(f"/api/channel-groups?playlists=functional&compact=1&{page}")
        ],
        "/api/channel-groups/lookup": [
            Case("/api/channel-groups/lookup?keys=CANAL,x&country=BR")
        ],
        "/api/category-brands": [Case("/api/category-brands?category=todos")],
        "/api/catalog.m3u": [Case("/api/catalog.m3u?playlists=functional")],
        "/api/catalog-v2/manifest": [
            Case("/api/catalog-v2/manifest"),
            Case("/api/catalog-v2/manifest?country=BR"),
            Case("/api/catalog-v2/manifest?country=x", 400),
        ],
        "/api/catalog-v2/chunks/": [
            Case(chunk),
            Case("/api/catalog-v2/chunks/run/parte", 404),
        ],
        "/api/catalog-v3/": [
            Case("/api/catalog-v3/manifest"),
            Case(f"/api/catalog-v3/parts/{v3}"),
            Case("/api/catalog-v3/parts/x", 400),
        ],
        "/api/config/": [Case(f"/api/config/{name}") for name in crs.EDITABLE_CONFIGS],
        "/api/config-items": [
            *(Case(f"/api/config-items?kind={k}&audit=1") for k in kinds),
            *(Case(f"/api/config-items?kind={k}") for k in crs.config_entities.FILES),
            Case("/api/config-items?kind=x", 400),
        ],
        "/api/guide": [Case("/api/guide?ids=canal.br")],
        "/api/guide/now": [Case("/api/guide/now?playlists=functional")],
        "/api/run-history": [Case("/api/run-history?limit=5")],
        "/internal/pipeline-queue": [Case("/internal/pipeline-queue?wait=0")],
        "/api/logo-proxy": [refused["/api/logo-proxy"]],
        "/api/probe": [Case(f"/api/probe?url={live}")],
        "/api/tracking": [Case("/api/tracking?service=trakt")],
        "/api/tracking/watchlist": [
            Case(f"/api/tracking/watchlist?service={name}")
            for name in ("simkl", "trakt")
        ],
        "/hls-proxy": [Case(f"/hls-proxy?url={live}")],
        "/stream-transcode": [
            Case(f"/stream-transcode?url={live}&vod=1&metadata=1"),
            Case("/stream-transcode?url=https%3A%2F%2Fa.invalid%2F1.ts", 403),
        ],
        "/stream-seg": [Case("/stream-seg?id=x&i=0", 404)],
    }


def plan(examples: dict[str, list[Case]]) -> dict[str, list[Case]]:
    """Todas as rotas GET com o que pedir em cada uma; reprova a que faltar."""
    exact, prefixes = get_routes()
    works = {
        route: [case.path for case in found if case.status == 200]
        for route, found in examples.items()
    }
    missing = {
        route
        for route in parametrised_routes()
        if not any("?" in path for path in works.get(route, []))
    }
    missing |= {route for route in prefixes if not works.get(route)}
    missing |= exact - set(PLAIN) - set(examples)
    missing -= set(WITHOUT_SUCCESS)
    asked = {path.split("?")[0] for paths in works.values() for path in paths}
    missing |= {
        f"/api/addons/{name}"
        for name in addon_resources()
        if not any(path.startswith(f"/api/addons/{name}") for path in asked)
    }
    missing |= {
        f"gateway {route}"
        for route, _marked in gateway_routes()
        if route not in exact and not fnmatch.filter(asked, route)
    }
    assert not missing, (
        "sem cenário declarado; acrescente em cases() um exemplo que responda 200, "
        f"ou em PLAIN se não lê nada do pedido: {sorted(missing)}"
    )
    assert set(PLAIN) <= exact, f"rota que não existe mais: {set(PLAIN) - exact}"
    return {
        **{route: [Case(route, status)] for route, status in PLAIN.items()},
        **examples,
    }


def bearer(ids: dict[str, str]) -> dict[str, str]:
    # As partes do catálogo v3 só saem comprimidas.
    return {"Authorization": f"Bearer {ids['device']}", "Accept-Encoding": "gzip"}


def anonymous_status(case: Case, marked: bool) -> int:
    """Pelo gateway e sem credencial: 401 no que é protegido."""
    handler = SimpleNamespace(headers={crs.GATEWAY_HEADER: "1"} if marked else {})
    path = case.path.split("?")[0]
    protected = crs._catalog_read_protected(handler, path)
    return 401 if protected or path in crs._PRIVATE_READ_PATHS else case.status


def without_stream_urls(body: bytes) -> bytes:
    """Tira só o endereço do canal, que o player precisa receber.

    docs/integrations/addons.md, linha "Credencial" das listas e do portal: a
    credencial da conta vai no caminho do stream, montado pelo painel.
    """
    page = json.loads(body)
    for stream in page.get("streams") or []:
        stream.pop("url", None)
    return json.dumps(page).encode()


class Sweep:
    def __init__(self, keys: Sentinels) -> None:
        self.keys = keys
        self.leaks: set[tuple[str, str]] = set()
        self.wrong: list[str] = []

    def look(self, place: str, data: bytes | str, allowed: str = "") -> None:
        self.leaks |= {
            (place, name) for name in self.keys.found_in(data) if name != allowed
        }

    def get(self, room: ControlRoom, case: Case, headers: Any, status: int) -> None:
        got, head, body = room.request("GET", case.path, headers=headers)
        label = re.sub(r"[0-9a-f]{12,}|swd_[\w-]+", "…", case.path)
        if got != status:
            self.wrong.append(f"GET {label}: {got}, esperado {status}")
        if body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        if case.path.startswith("/api/addons/streams/") and got == 200:
            body = without_stream_urls(body)
        allowed = PLAYLIST_TOKEN if case.path == PLAYLISTS else ""
        self.look(f"GET {label}", head.encode() + body, allowed)

    def post(self, room: ControlRoom, path: str, body: Any, headers: Any = None):
        status, head, data = room.request("POST", path, body, headers=headers)
        self.look(f"POST {path} {status}", head.encode() + data)
        return status, data


#: Escritas que aceitam qualquer corpo: não há recusa a provocar.
ALWAYS_OK = {"/api/stop"}
#: Escritas em que um id desconhecido não é erro.
IGNORES_ID = ALWAYS_OK | {
    "/api/addons/servers/plex/status",
    "/api/addons/servers/plex/cancel",
    "/api/addons/pair",
    "/api/addons/pair/status",
}


def write_errors(room: ControlRoom, sweep: Sweep, ids: dict[str, str]) -> None:
    """Toda rota de escrita recusada: sem token, corpo inválido e origem ruim."""
    jobs = {"/api/validate", *crs._PIPELINE_ENDPOINTS}
    upload = crs.addon_lists.UPLOAD_PATH
    for path in sorted(crs._MUTATING_PATHS):
        expected: list[tuple[Any, Any, set[int]]] = [({}, {}, {401})]
        if path != upload:
            expected.append((b"{", None, {400}))
        # Começariam um job de verdade.
        if path not in jobs:
            refused = {400, 403, 404, 409, 500, 502}
            expected += [
                ([], None, {200} if path in ALWAYS_OK else refused),
                # ``source`` faz as rotas do Kodi recusarem, em vez de configurá-lo.
                (
                    {"id": "x", "source": "/x"},
                    None,
                    {200} if path in IGNORES_ID else refused,
                ),
            ]
        for body, headers, statuses in expected:
            status, _data = sweep.post(room, path, body, headers)
            if status not in statuses:
                sweep.wrong.append(f"POST {path} {body!r}: {status} fora de {statuses}")
    failing: list[tuple[str, dict[str, Any], int]] = [
        *(
            ("/api/addons/refresh", {"id": ids[kind]}, 502)
            for kind in ("webdav", "xtream", "m3u", "stalker")
        ),
        *(
            ("/api/addons/refresh", {"id": ids[kind]}, 400)
            for kind in ("jellyfin", "emby", "plex", "addon")
        ),
        *(
            (remote_servers.TEST_PATH, {"id": ids[kind]}, 502)
            for kind in ("jellyfin", "emby", "plex", "webdav")
        ),
        *(
            ("/api/addons/debrid/test", {"service": name}, 502)
            for name in ("realdebrid", "alldebrid", "premiumize", "torbox")
        ),
        ("/api/addons/resolve", {"info_hash": "a" * 40, "file_idx": 0}, 502),
        # O host sentinela não está liberado: a recusa vem antes da rede.
        ("/api/addons/acestream/test", {}, 409),
        ("/api/tracking/connect", {"service": "trakt"}, 502),
        ("/api/tracking/connect", {"service": "simkl"}, 502),
    ]
    for path, body, wanted in failing:
        status, data = sweep.post(room, path, body)
        if status != wanted or b'"ok": false' not in data:
            sweep.wrong.append(f"POST {path} {body}: {status} {data[:200]!r}")


def edit_lists(room: ControlRoom, sweep: Sweep, world: World) -> None:
    """Fontes, EPG, seed e Cinema com credencial: incluir, apagar e desfazer."""
    keys = world.keys
    for kind in ("sources", "epgs", "discovery_seeds", "vod_sources"):
        query = f"qualquer={quote(keys.value(f'{kind}: consulta'), '')}"
        fields = {
            "name": f"editada-{kind[:4]}",
            "url": f"https://ana:{keys.core(f'{kind}: senha')}@a.invalid/l?{query}",
            "group": "country/br",
        }
        if kind == "discovery_seeds":
            mirror = quote(keys.value("espelho"), "")
            fields["mirror"] = f"https://m.invalid/?p={mirror}"
        for action in (
            {"action": "add", "fields": fields},
            {"action": "delete", "id": fields["name"]},
            {"action": "restore", "id": fields["name"]},
        ):
            status, data = sweep.post(
                room, "/api/config-items", {"kind": kind, **action}
            )
            assert status == 200, data
        saved = (room.root / "config" / crs.config_entities.FILES[kind]).read_text()
        assert fields["url"] in saved


def publish_catalogs(root: Path, panel_url: str) -> None:
    """Uma playlist, um índice de canais, o catálogo v3 e um título no Cinema."""
    row = '#EXTINF:-1 tvg-id="canal.br" group-title="Notícias",Canal Um\n'
    playlist = root / "playlists/current/functional.m3u"
    playlist.write_text(f"#EXTM3U\n{row}{panel_url}/tv/ao-vivo.m3u8\n")
    entry = Entry(
        source="fixture",
        source_url="https://source.invalid/list.m3u",
        source_group="country/br/test",
        source_notes="",
        url="https://vod.invalid/series/show/S01E01.mp4",
        title="Minha Série S01E01",
        attrs={"iptv-vod-kind": "series", "tvg-country": "BR"},
    )
    snapshot = root / "playlists/vod-snapshots/run-vod"
    snapshot.mkdir(parents=True)
    build_vod_database([entry], snapshot / "vod.db", run_id="run-vod")
    digest = hashlib.sha256((snapshot / "vod.db").read_bytes()).hexdigest()
    pointer = {"run_id": "run-vod", "snapshot": str(snapshot)}
    manifest = {
        **pointer,
        "contract": VOD_SNAPSHOT_CONTRACT,
        "sha256": {"vod.db": digest},
    }
    (snapshot / "manifest.json").write_text(json.dumps(manifest))
    (root / "playlists/vod-current.json").write_text(json.dumps(pointer))


def publish_index(room: ControlRoom) -> None:
    """O índice do run que o servidor adotou no início."""
    run = json.loads((room.root / "playlists/current.json").read_text())["run_id"]
    variant = {
        "id": "1",
        "title": "Canal Um",
        "url": "https://a.invalid/1.m3u8",
        "headers": {},
        "source": "fixture",
        "logo": "",
        "tvg_id": "canal.br",
        "label": "HD",
        "country": "BR",
        "quality": "HD",
        "format": "HLS",
        "health": "ok",
        "reason": "",
    }
    card = {
        "key": "CANAL",
        "name": "Canal Um",
        "brand": "Canal",
        "genre": "noticias",
        "sports": [],
        "adult": False,
        "logo": "",
        "logo_candidates": [],
        "variants": [variant],
    }
    derived = room.root / "playlists/snapshots" / run / "derived"
    derived.mkdir(parents=True, exist_ok=True)
    index = derived / "channel_index.db"
    channel_index.write(index, [card], {"run_id": run, "cards": "1"})
    catalog_v3.build(index, derived / "catalog-v3")


def test_no_secret_leaves_the_vault(tmp_path, monkeypatch) -> None:
    keys = Sentinels()
    monkeypatch.setattr(media_server, "PASSWORD", keys.value("jellyfin: senha"))
    host = keys.core("ACESTREAM_ENGINE_URL")
    ambient = {
        key: f"http://{keys.core(f'ambiente:{key}')}.invalid:6878"
        if key == "ACESTREAM_ENGINE_URL"
        else keys.value(f"ambiente:{key}")
        for key in [*secret_store.SECRETS, "OMDB_API_KEY", "IPTV_BEARER_127_0_0_1"]
    }
    settings = {
        "TELEGRAM_CHAT_ID": str(CHAT),
        "STREAMWORKS_PUBLIC_BASE_URL": "https://gateway.invalid",
        "STREAMWORKS_ADDON_ALLOWED_HOSTS": "127.0.0.1",
        "IPTV_CATALOG_AUTH_MODE": "required",
        "IPTV_CATALOG_MODE": "shadow",
        "IPTV_STREAM_VAULT": "0",
        "IPTV_ACTIVE_PROBE": "0",
    }
    root = make_root(tmp_path / "raiz", {**ambient, **settings})
    sweep = Sweep(keys)
    with World(keys).running() as world:
        panel = world.panel.url
        remote = f"{panel}/p/{quote(keys.value('playlist remota'), '')}"
        login = f"u:{keys.core('proxy')}@tor:1"
        reserve = {"url": f"http://{panel[7:]}/?x={keys.core('proxy reserva')}"}
        gui = {
            "remote_playlist": {"url": f"{remote}/playlists/functional.m3u"},
            "proxy": {"all_proxy": f"socks5h://{login}", "reservas": [reserve]},
        }
        (root / "config" / "gui_settings.json").write_text(json.dumps(gui))
        # Senha em ``usuario:senha@`` e em parâmetros de nome qualquer, numa
        # fonte que baixa e numa que falha.
        rows = [
            f"basica|{panel.replace('//', '//ana:' + keys.core('fonte: senha') + '@')}/fonte.m3u|g",
            f"consulta|{panel}/fonte.m3u?pass={quote(keys.value('fonte: pass'), '')}|g",
            f"falha|{panel}/404?u=ana&chave={quote(keys.value('fonte: chave'), '')}|g",
        ]
        (root / "config" / "sources.txt").write_text("\n".join(rows) + "\n")
        publish_catalogs(root, panel)
        redirects = {
            "https://api.trakt.tv": world.tracking.url,
            "https://plex.tv": world.plex.url,
            "https://api.themoviedb.org": world.echo.url,
        }
        env = {
            **ambient,
            **settings,
            "STREAMWORKS_DEBRID_TEST_ORIGIN": world.echo.url,
        }
        with control_room(root, env, redirects) as room:
            # O run gera os relatórios enquanto as contas são cadastradas.
            with running_stages(root, **env) as finish:
                room.token = ambient[secret_store.CONTROL]
                values = {"env": {"IPTV_LOG_REQUESTS": "1"}}
                room.call("POST", "/api/runtime-settings", values)
                for key in secret_store.SECRETS:
                    value = keys.value(key)
                    if key == "ACESTREAM_ENGINE_URL":
                        value = f"http://{host}.invalid:6878"
                    secret = {"action": "set", "key": key, "value": value}
                    status, data = sweep.post(room, "/api/secrets", secret)
                    assert status == 200, data
                    if key == secret_store.CONTROL:
                        room.token = value
                edit_lists(room, sweep, world)
                ids = register_accounts(room, world)
                publish_index(room)
                sweep.look("saída do job", finish())
            assert sum(call[1] == "/fonte.m3u" for call in world.panel.calls) == 2

            routes = plan(cases(room, world, ids))
            everything = {case for found in routes.values() for case in found}
            both = {"X-IPTV-Control-Token": room.token, **bearer(ids)}
            for case in sorted(everything):
                sweep.get(room, case, both, case.status)
            for route, marked in gateway_routes():
                assert not fnmatch.fnmatch(PLAYLISTS, route)
                assert not fnmatch.fnmatch("/api/secrets", route)
                via = {"X-StreamWorks-Gateway": "1"} if marked else {}
                for case in sorted(everything):
                    if fnmatch.fnmatch(case.path.split("?")[0], route):
                        sweep.get(room, case, {**via, **bearer(ids)}, case.status)
                        sweep.get(room, case, via, anonymous_status(case, marked))
            # Relatório HTML e os arquivos que o gateway serve direto do disco.
            for served in ("data/dashboard", "playlists/current"):
                for file in (root / served).rglob("*"):
                    if file.is_file():
                        sweep.look(served + "/" + file.name, file.read_bytes())

            for backend in world.backends:
                world.make_hostile(backend)
            world.portal.expire()
            world.portal.profile = {"blocked": 1}
            broken = (500, {"error": repr(world.tracking.requests)}, {})
            world.tracking.plan = {"/": [broken] * 50}
            write_errors(room, sweep, ids)
            # O estado de erro que ficou gravado em cada conta.
            for path in ("/api/addons", "/api/tracking"):
                sweep.get(room, Case(path), both, 200)
            for case in routes["/api/addons/"]:
                if "/streams/" not in case.path:
                    _status, head, body = room.request("GET", case.path)
                    sweep.look(f"GET {case.path} com erro", head.encode() + body)
            log = room.log
    assert '"event": "access"' in log and "/hls-proxy" in log
    sweep.look("log do processo", log)
    report = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json, iptv_diagnostics as d; r = d.build_report();"
            "print(json.dumps(r), d.format_text(r))",
        ],
        env=environment(root, env),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert '"api"' in report
    sweep.look("diagnóstico exportado", report)

    generated = {file.name for file in root.rglob("*") if file.is_file()}
    assert {"report.html", "validation.json", "index.html", "catalog.db"} <= generated
    copies = set()
    for file in root.rglob("*"):
        name = file.relative_to(root).as_posix()
        if not file.is_file() or name.startswith(("src/", "tools/")):
            continue
        # O SQLite deixa -wal e -shm ao lado do banco enquanto está aberto.
        if re.sub(r"-(wal|shm)$", "", name) in VAULTS:
            assert file.stat().st_mode & 0o077 == 0, f"{name} legível por outros"
        elif any(fnmatch.fnmatch(name, pattern) for pattern in PRIVATE_COPIES):
            copies.add(name)
            assert file.stat().st_mode & 0o077 == 0, f"{name} legível por outros"
        elif not any(fnmatch.fnmatch(name, pattern) for pattern in OPERATOR_FILES):
            sweep.look(f"arquivo {name}", file.read_bytes())
    assert {"config/sources.txt.bak", "data/config_audit.jsonl"} <= copies
    held = b"".join((root / name).read_bytes() for name in VAULTS)
    missing = set(secret_store.SECRETS) - keys.found_in(held)
    assert not missing, f"o segredo nem chegou ao cofre: {missing}"
    assert not sweep.leaks, sorted(sweep.leaks)
    assert not sweep.wrong, "\n".join(sweep.wrong)


def test_new_routes_cannot_be_missed(monkeypatch) -> None:
    exact, prefixes = get_routes()
    reads_query = parametrised_routes()
    assert {"/api/state", "/api/secrets", "/api/tracking"} <= exact
    assert {"/api/vod/sources", "/api/config-items", "/api/guide"} <= reads_query
    assert "/api/state" not in reads_query
    assert ("/api/addons/*", True) in gateway_routes()
    good = {route: [Case(f"{route}?x=1")] for route in reads_query}
    good |= {prefix: [Case(f"{prefix}x")] for prefix in prefixes}
    good["/api/addons/"] = [Case(f"/api/addons/{name}") for name in addon_resources()]
    good["/api/catalog-v3/"] = [
        Case("/api/catalog-v3/manifest"),
        Case("/api/catalog-v3/parts/x"),
    ]
    assert plan(good)["/api/state"] == [Case("/api/state")]

    source = inspect.getsource(crs)

    def with_route(line: str) -> None:
        anchor = '            if parsed.path == "/api/presets":'
        assert source.count(anchor) == 1
        changed = source.replace(anchor, f"{line}\n{anchor}")
        monkeypatch.setattr(inspect, "getsource", lambda _module: changed)

    with monkeypatch.context() as patch:
        patch.setitem(globals(), "addon_resources", lambda: set())
        # Nem a rota mais simples entra sem declaração.
        for body in ("return", "return helper(self)", "return helper(parsed)"):
            with_route(
                f'            if parsed.path == "/nova":\n                {body}'
            )
            with pytest.raises(AssertionError, match="'/nova'"):
                plan(good)
        # Declarada sem parâmetro, mas a função recebe o pedido inteiro.
        patch.setitem(PLAIN, "/nova", 200)
        with pytest.raises(AssertionError, match="'/nova'"):
            plan(good)
        with_route('            if parsed.path == "/nova":\n                return')
        assert plan(good)["/nova"] == [Case("/nova")]
        patch.delitem(PLAIN, "/nova")
        with_route(
            '            if parsed.path == "/nova":\n'
            "                query = parse_qs(parsed.query)"
        )
        with pytest.raises(AssertionError, match="'/nova'"):
            plan(good)
        # Um exemplo que só mostra a recusa não basta.
        with pytest.raises(AssertionError, match="'/nova'"):
            plan({**good, "/nova": [Case("/nova", 400), Case("/nova?x=", 400)]})
        assert plan({**good, "/nova": [Case("/nova?x=1")]})
        with_route(
            '            if parsed.path.startswith("/api/nova/"):\n                return'
        )
        with pytest.raises(AssertionError, match="/api/nova/"):
            plan(good)


# -- o detector -------------------------------------------------------------------


@pytest.mark.parametrize("pad", ["", "u", "us", "usr"])
def test_every_encoding_is_recognised(pad: str) -> None:
    keys = Sentinels()
    value = keys.value("x")
    mac = keys.mac("portal")
    basic = f"{pad}:{value}".encode()
    for text in (
        f"https://{pad}:{value}@a.invalid/",
        quote(value, ""),
        quote(quote(f"https://a.invalid/?k={value}", ""), ""),
        "".join(f"%{byte:02x}" for byte in value.encode()),
        base64.b64encode(basic).decode(),
        quote(base64.b64encode(basic), ""),
        base64.urlsafe_b64encode(basic).decode(),
    ):
        assert keys.found_in(text) == {"x"}, text
    for text in (mac, mac.lower(), quote(mac, ""), mac.replace(":", "-")):
        assert keys.found_in(f"mac={text}") == {"portal"}, text
    assert keys.found_in("nada aqui") == set()
