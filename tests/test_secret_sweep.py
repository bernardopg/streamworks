"""CFG-00: nenhum segredo em API, log, diagnóstico, relatório ou auditoria.

Cada lugar que guarda credencial recebe um valor sentinela próprio, pela API que
a interface usa. Depois o teste lê tudo o que o sistema mostra e procura cada
valor em claro, em base64 e percent-encoded, também dentro de URL. As rotas GET
saem do código da Control Room e do ``Caddyfile``: rota nova sem parâmetro entra
sozinha, e a que precisa de um exemplo reprova até ganhar um em ``samples``.
"""

from __future__ import annotations

import ast
import base64
import fnmatch
import inspect
import json
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import quote

import addon_hub
import control_room_server as crs
import pytest
import remote_servers
import secret_store
from support import media_server
from support.control_room import (
    CHAT,
    REPO,
    ControlRoom,
    control_room,
    environment,
    make_root,
    run_job,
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
#: Pendência registrada em .tasks/testing/BUGS.md, e não exceção aceita: o editor
#: de fontes recebe a URL inteira, com a senha de ``http://usuario:senha@…``.
#: Resolvida a decisão, este conjunto fica vazio e o teste cobra a mudança.
PENDING = {
    ("GET /api/config/sources", "fonte"),
    ("GET /api/config-items?kind=sources", "fonte"),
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


# -- rotas ------------------------------------------------------------------------


def get_routes() -> tuple[set[str], set[str]]:
    """``(exatas, prefixos)`` que o ``do_GET`` compara com o caminho do pedido."""
    tree = ast.parse(inspect.getsource(crs))
    (handler,) = (
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "do_GET"
    )
    exact: set[str] = set()
    prefixes: set[str] = set()

    def value(node: ast.expr) -> Any:
        return eval(compile(ast.Expression(node), "do_GET", "eval"), vars(crs))

    for node in ast.walk(handler):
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
            return Reply(200, b"#EXTM3U\n#EXTINF:-1,Canal\nhttps://a.invalid/1.ts\n")
        if path.endswith("/manifest.json"):
            row = {"type": "movie", "id": "filmes", "name": "Filmes"}
            manifest = {"id": "org.invalid.x", "version": "1.0.0", "name": "Cinema"}
            manifest |= {"resources": ["catalog"], "types": ["movie"]}
            return Reply(200, {**manifest, "catalogs": [row]})
        if "/catalog/" in path:
            return Reply(200, {"metas": []})
        if path == "/fonte.m3u":
            url = f"{self.url}/ausente.ts"
            return Reply(200, f"#EXTM3U\n#EXTINF:-1,Canal Um\n{url}\n".encode())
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

    made = room.call("POST", "/api/devices", {"label": "tv", "scopes": ["catalog"]})
    keys.known("token de aparelho", made["token"])
    ids["device"] = made["token"]
    return ids


# -- varredura --------------------------------------------------------------------


def samples(room: ControlRoom, world: World, ids: dict[str, str]) -> dict[str, list]:
    """Exemplos das rotas que só respondem algo útil com parâmetro."""

    def first(kind: str, media: str, row: str) -> str:
        page = room.call("GET", f"/api/addons/catalog/{ids[kind]}/{media}/{row}")
        return quote(page["items"][0]["id"], "")

    channels = {k: first(k, "tv", "canais") for k in ("xtream", "m3u", "stalker")}
    movies = {
        "jellyfin": first("jellyfin", "movie", "v1"),
        "emby": first("emby", "movie", "v1"),
        "plex": first("plex", "movie", "1"),
    }
    streams = [f"/api/addons/streams/tv/{item}" for item in channels.values()]
    streams += [f"/api/addons/streams/movie/{i}?remote=1" for i in movies.values()]
    played = room.call("GET", streams[3])["streams"][0]["url"]
    account = quote(world.keys.value("lista xtream"), "")
    private = quote(f"{world.panel.url}/live/ana/{account}/101.ts", "")
    kinds = [*crs.config_entities.FILES, "secrets", "runtime-settings"]
    return {
        "/addon/": [
            f"/addon/{ids['device']}/manifest.json",
            f"/addon/{ids['device']}/catalog/movie/x.json",
        ],
        "/api/addons/": [
            "/api/addons/catalogs",
            "/api/addons/debrid",
            "/api/addons/acestream",
            "/api/addons/search?q=Canal",
            *(f"/api/addons/catalog/{ids[k]}/tv/canais" for k in channels),
            f"/api/addons/catalog/{ids['jellyfin']}/movie/v1?remote=1",
            f"/api/addons/catalog/{ids['addon']}/movie/filmes",
            *(f"/api/addons/meta/tv/{item}" for item in channels.values()),
            *(f"/api/addons/meta/movie/{item}" for item in movies.values()),
            *streams,
            f"/api/addons/subtitles/movie/{movies['jellyfin']}",
        ],
        "/api/addons/torrent/": ["/api/addons/torrent/bilhete/filme.mkv"],
        "/api/addons/acestream/": ["/api/addons/acestream/a.b/lista.m3u8"],
        "/api/addons/remote/": [played, "/api/addons/remote/bilhete/video.mp4"],
        "/api/addons/subtitle": [f"/api/addons/subtitle?url={private}"],
        "/api/vod/": ["/api/vod/desconhecida"],
        "/api/vod/series/": ["/api/vod/series/x/episodes"],
        "/api/catalog-v2/chunks/": ["/api/catalog-v2/chunks/run/parte"],
        "/api/catalog-v3/": [
            "/api/catalog-v3/manifest",
            "/api/catalog-v3/parts/x.json",
        ],
        "/api/config/": [f"/api/config/{name}" for name in crs.EDITABLE_CONFIGS],
        "/api/config-items": [
            *(f"/api/config-items?kind={k}&audit=1" for k in kinds),
            *(f"/api/config-items?kind={k}" for k in crs.config_entities.FILES),
        ],
        "/api/logo-proxy": [f"/api/logo-proxy?url={private}"],
        "/api/probe": [f"/api/probe?url={private}"],
        "/api/tracking/watchlist": [
            f"/api/tracking/watchlist?service={name}" for name in ("simkl", "trakt")
        ],
        "/hls-proxy": [f"/hls-proxy?url={private}"],
        "/stream-transcode": ["/stream-transcode?url=https%3A%2F%2Fa.invalid%2F1.ts"],
        "/stream-seg": ["/stream-seg?id=x&i=0"],
    }


def expand(examples: dict[str, list[str]]) -> dict[str, list[str]]:
    """Todas as rotas GET com o que pedir em cada uma; reprova a que faltar."""
    exact, prefixes = get_routes()
    unknown = {p for p in prefixes if not examples.get(p)}
    asked = {path.split("?")[0] for paths in examples.values() for path in paths}
    unknown |= {
        f"/api/addons/{name}"
        for name in addon_resources()
        if not any(path.startswith(f"/api/addons/{name}") for path in asked)
    }
    unknown |= {
        f"gateway {route}"
        for route, _marked in gateway_routes()
        if route not in exact and not fnmatch.filter(asked, route)
    }
    assert not unknown, (
        f"rota GET sem exemplo: acrescente em samples() {sorted(unknown)}"
    )
    return {**{route: [route] for route in exact}, **examples}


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
        self.leaks: list[tuple[str, str]] = []
        self.asked = 0

    def look(self, place: str, data: bytes | str, allowed: str = "") -> None:
        self.asked += 1
        self.leaks += [
            (place, name)
            for name in sorted(self.keys.found_in(data))
            if name != allowed
        ]

    def get(self, room: ControlRoom, path: str, headers: Any = None) -> int:
        status, head, body = room.request("GET", path, headers=headers)
        if path.startswith("/api/addons/streams/") and status == 200:
            body = without_stream_urls(body)
        allowed = PLAYLIST_TOKEN if path == PLAYLISTS else ""
        label = re.sub(r"[0-9a-f]{12,}|swd_[\w-]+", "…", path)
        self.look(f"GET {label}", head.encode() + body, allowed)
        return status


def write_errors(room: ControlRoom, sweep: Sweep, ids: dict[str, str]) -> None:
    """Toda rota de escrita recusada: sem token, corpo inválido e origem ruim."""
    jobs = {"/api/validate", *crs._PIPELINE_ENDPOINTS}
    for path in sorted(crs._MUTATING_PATHS):
        attempts: list[tuple[Any, Any]] = [({}, {}), (b"{", None)]
        # Estas ignoram o corpo e começariam um job, ou não têm como falhar.
        if path not in jobs | {"/api/stop"}:
            attempts += [([], None), ({"id": "x", "service": "x"}, None)]
        for body, headers in attempts:
            status, head, data = room.request("POST", path, body, headers=headers)
            sweep.look(f"POST {path} {status}", head.encode() + data)
            assert status >= 400 or path in {
                addon for addon in crs._MUTATING_PATHS if headers is None
            }, path
    failing: list[tuple[str, dict[str, Any]]] = [
        *(("/api/addons/refresh", {"id": item}) for item in list(ids.values())[:-1]),
        *(
            (remote_servers.TEST_PATH, {"id": ids[kind]})
            for kind in ("jellyfin", "emby", "plex", "webdav")
        ),
        *(
            ("/api/addons/debrid/test", {"service": name})
            for name in ("realdebrid", "alldebrid", "premiumize", "torbox")
        ),
        ("/api/addons/resolve", {"info_hash": "a" * 40, "file_idx": 0}),
        ("/api/addons/acestream/test", {}),
        ("/api/tracking/connect", {"service": "trakt"}),
        ("/api/tracking/connect", {"service": "simkl"}),
    ]
    for path, body in failing:
        status, head, data = room.request("POST", path, body)
        sweep.look(f"POST {path} {status}", head.encode() + data)
        assert status != 200 or b'"ok": false' in data or path.endswith("refresh"), (
            path,
            data,
        )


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
        "IPTV_STREAM_VAULT": "0",
    }
    root = make_root(tmp_path / "raiz", {**ambient, **settings})
    channel = '#EXTINF:-1 group-title="Notícias",Canal Um\nhttps://a.invalid/1.m3u8\n'
    (root / "playlists/current/functional.m3u").write_text(f"#EXTM3U\n{channel}")
    sweep = Sweep(keys)
    with World(keys).running() as world:
        remote = f"{world.panel.url}/p/{quote(keys.value('playlist remota'), '')}"
        (root / "config" / "gui_settings.json").write_text(
            json.dumps(
                {
                    "remote_playlist": {"url": f"{remote}/playlists/functional.m3u"},
                    "proxy": {"all_proxy": f"socks5h://u:{keys.core('proxy')}@tor:1"},
                }
            )
        )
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
            room.token = ambient[secret_store.CONTROL]
            room.call(
                "POST", "/api/runtime-settings", {"env": {"IPTV_LOG_REQUESTS": "1"}}
            )
            for key in secret_store.SECRETS:
                value = keys.value(key)
                if key == "ACESTREAM_ENGINE_URL":
                    value = f"http://{host}.invalid:6878"
                saved = room.call(
                    "POST",
                    "/api/secrets",
                    {"action": "set", "key": key, "value": value},
                )
                sweep.look(f"POST /api/secrets {key}", json.dumps(saved))
                if key == secret_store.CONTROL:
                    room.token = value
            password = keys.core("fonte")
            source = {
                "name": "fonte-privada",
                "url": f"{world.panel.url.replace('//', f'//ana:{password}@')}/fonte.m3u",
                "group": "country/br",
            }
            room.call(
                "POST",
                "/api/config-items",
                {"kind": "sources", "action": "add", "fields": source},
            )
            ids = register_accounts(room, world)
            # O run gera os relatórios enquanto a Control Room serve a raiz.
            sweep.look("saída do job", run_job(root, **env))
            assert any("ana" in str(call) for call in world.panel.calls)

            routes = expand(samples(room, world, ids))
            bearer = {"Authorization": f"Bearer {ids['device']}"}
            for paths in routes.values():
                for path in paths:
                    sweep.get(room, path)
            asked = {path for paths in routes.values() for path in paths}
            for route, marked in gateway_routes():
                assert not fnmatch.fnmatch(PLAYLISTS, route)
                assert not fnmatch.fnmatch("/api/secrets", route)
                for path in fnmatch.filter(asked, f"{route}*"):
                    via = {"X-StreamWorks-Gateway": "1"} if marked else {}
                    sweep.get(room, path, {**via, **bearer})
                    sweep.get(room, path, via)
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
            for path in ("/api/addons", "/api/tracking", *routes["/api/addons/"]):
                sweep.get(room, path)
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
    assert {"report.html", "validation.json", "index.html"} <= generated
    for file in root.rglob("*"):
        name = file.relative_to(root).as_posix()
        if not file.is_file() or name.startswith(("src/", "tools/")):
            continue
        # O SQLite deixa -wal e -shm ao lado do banco enquanto está aberto.
        if re.sub(r"-(wal|shm)$", "", name) in VAULTS:
            assert file.stat().st_mode & 0o077 == 0, f"{name} legível por outros"
        elif not any(fnmatch.fnmatch(name, pattern) for pattern in OPERATOR_FILES):
            sweep.look(f"arquivo {name}", file.read_bytes())
    held = b"".join((root / name).read_bytes() for name in VAULTS)
    missing = set(secret_store.SECRETS) - keys.found_in(held)
    assert not missing, f"o segredo nem chegou ao cofre: {missing}"
    leaks = set(sweep.leaks)
    assert not leaks - PENDING, sorted(leaks - PENDING)
    assert leaks == PENDING, "pendência resolvida: tire-a de PENDING e do BUGS.md"


def test_new_routes_cannot_be_missed(monkeypatch) -> None:
    exact, prefixes = get_routes()
    assert {"/api/state", "/api/secrets", "/api/tracking"} <= exact
    assert ("/api/addons/*", True) in gateway_routes()
    known = {prefix: [f"{prefix}x"] for prefix in prefixes}
    known["/api/addons/"] = [f"/api/addons/{name}" for name in addon_resources()]
    known["/api/catalog-v3/"] = ["/api/catalog-v3/manifest", "/api/catalog-v3/parts/x"]
    monkeypatch.setitem(globals(), "get_routes", lambda: (exact | {"/nova"}, prefixes))
    assert expand(known)["/nova"] == ["/nova"]
    monkeypatch.setitem(
        globals(), "get_routes", lambda: (exact, prefixes | {"/api/nova/"})
    )
    with pytest.raises(AssertionError, match="/api/nova/"):
        expand(known)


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
