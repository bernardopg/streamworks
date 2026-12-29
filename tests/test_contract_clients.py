"""Contratos de resposta. Para regenerar: UPDATE_CONTRACTS=1 pytest tests/test_contract_clients.py."""

import gzip
import hashlib
import http.client
import json
import os
import re
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import addon_acestream
import addon_debrid
import addon_fetch
import addon_hub
import addon_lists
import addon_pairing
import addon_registry
import catalog_v3
import channel_index
import control_room_server as crs
import hub_preferences
import pytest
import tracking
import tracking_services
import remote_plex
import remote_servers
from addon_registry import AddonRegistry
from support.acestream_server import ACE_ID, acestream_server
from support.addon_server import MANIFEST, RESOURCES, addon_server
from support.media_server import PASSWORD, Jellyfin, Plex, media_server
from support.debrid_server import KEYS, NZB_READY, READY, debrid_server
from support.stalker_portal import MAC, stalker_portal
from support.tracking_server import CLIENT, tracking_server
from test_channel_index import _FakeGuide, _guide_cards, _programme
from test_control_room_http_contracts import Store, server_for
from iptv_pipeline import Entry
from iptv_vod import build_vod_database
from iptv_vod_catalog import VOD_SNAPSHOT_CONTRACT
from iptv_vod_metadata import MetadataCache
from test_playback_stats import event

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/contracts"


def compare(expected, actual, path="$"):
    assert type(expected) is type(actual), (
        f"{path}: esperado {type(expected).__name__}, recebido {type(actual).__name__}"
    )
    if isinstance(expected, dict):
        for key, value in expected.items():
            assert key in actual, f"{path}.{key}: campo ausente"
            compare(value, actual[key], f"{path}.{key}")
    elif isinstance(expected, list):
        assert len(actual) >= len(expected), f"{path}: faltam itens"
        for i, value in enumerate(expected):
            compare(value, actual[i], f"{path}[{i}]")


def test_contract_rejects_mutation():
    expected = json.loads(
        (FIXTURES / "channel-groups.json").read_text(encoding="utf-8")
    )
    for key, value in (("key", None), ("variant_count", True)):
        actual = json.loads(json.dumps(expected))
        if value is None:
            del actual["groups"][0][key]
        else:
            actual["groups"][0][key] = value
        with pytest.raises(AssertionError, match=rf"groups\[0\]\.{key}"):
            compare(expected, actual)


class Catalog(Store):
    def __init__(self, card):
        super().__init__()
        self.live = crs.ChannelStore()
        self.live._channels = [{**card["variants"][0], "group": "Notícias"}]
        self.live.refresh = lambda: None
        self.snapshot = {
            "contract": "streamworks_catalog_snapshot_v1",
            "run_id": "run-1",
            "snapshot": {
                "builtAt": 1,
                "sourceCount": 1,
                "channelCount": 1,
                "categories": [{"slug": "todos", "title": "Todos", "count": 1}],
                "groupsByCategory": {
                    "todos": [
                        {
                            "key": card["key"],
                            "display_name": card["name"],
                            "brand": card["brand"],
                            "primary": card["variants"][0],
                            "variants": card["variants"],
                        }
                    ]
                },
                "brandsByCategory": {"todos": [{"brand": "NEWS", "count": 1}]},
            },
        }

    def get_channels(self, **kwargs):
        return self.live.get_channels(**kwargs)


#: Ficha sintética da série, com a capa que a página dela mostra (ATV-23).
SHEET = {
    "tmdb_id": 101,
    "imdb_id": "tt0000101",
    "poster_path": "/capa-da-serie.jpg",
    "backdrop_path": "/fundo-da-serie.jpg",
    "title": "Minha Série",
    "original_title": "My Show",
    "year": 2020,
    "overview": "Uma série sintética para o contrato.",
    "genres": ["Drama"],
    "runtime": 45,
    "seasons": 2,
    "episodes": 2,
    "status": "Ended",
    "network": "Rede Sintética",
    "certification": "12",
    "vote": 7.5,
    "vote_count": 40,
    "directors": [],
    "cast": [],
    "imdb_rating": None,
    "metascore": None,
    "rt": "",
}


def publish_vod(root):
    folder = root / "playlists/vod-snapshots/run-http"
    folder.mkdir(parents=True)
    entries = [
        Entry(
            source="fixture",
            source_url="https://source.example/list.m3u",
            source_group="country/br/test",
            source_notes="",
            url=f"https://vod.example/{path}.mp4",
            title=title,
            attrs={"iptv-vod-kind": kind, "tvg-country": "BR"},
        )
        for kind, path, title in [
            ("series", "series/show/S01E01", "Minha Série S01E01 - A Chegada"),
            # Sem nome na fonte nem no TMDB: a segunda temporada mostra a ausência.
            ("series", "series/show/S02E01", "Minha Série S02E01"),
            ("movie", "movie/lua", "Lua"),
            ("recording", "recording/jornal", "Jornal"),
        ]
    ]
    db = folder / "vod.db"
    build_vod_database(entries, db, run_id="run-http")
    pointer = {"run_id": "run-http", "snapshot": str(folder)}
    manifest = {
        "run_id": "run-http",
        "contract": VOD_SNAPSHOT_CONTRACT,
        "sha256": {"vod.db": hashlib.sha256(db.read_bytes()).hexdigest()},
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (root / "playlists/vod-current.json").write_text(json.dumps(pointer))


def test_real_responses(tmp_path, monkeypatch):
    publish_vod(tmp_path)
    # Estado de job do módulo: um teste anterior no mesmo processo o deixa cheio.
    idle = dict.fromkeys(crs._update_state) | {
        "running": False,
        "cancelled": False,
        "log": [],
    }
    monkeypatch.setattr(crs, "_update_state", idle)
    monkeypatch.setattr(crs, "ROOT", tmp_path)
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path / "current")
    monkeypatch.setattr(crs, "VOD_METADATA_CACHE", tmp_path / "vod_metadata.db")
    monkeypatch.setattr(crs.runtime_config, "now", lambda: "2023-11-14T22:13:20+00:00")
    monkeypatch.setattr(
        crs, "_streamworks_command", lambda label: ["streamworks", label]
    )
    monkeypatch.setattr(crs, "WEB_APP_DIR", tmp_path / "web")
    monkeypatch.setattr(crs, "BACKEND_MODE", "local-process")
    monkeypatch.setattr(crs, "_start_validate", lambda preset: (True, preset, "job-1"))
    monkeypatch.setattr(crs, "_cancel_current_job", lambda job_id: (True, job_id, 200))
    monkeypatch.setattr(
        crs, "_start_pipeline_cmd", lambda command, label: (True, label, "job-2")
    )
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "LATEST_STATS_FILE", tmp_path / "stats.json")
    crs.LATEST_STATS_FILE.write_text('{"metrics":{"live_channels":1}}')
    monkeypatch.setattr(crs, "DASHBOARD_FILE", Path("synthetic/index.html"))
    monkeypatch.setattr(crs, "shutil_which", lambda _: None)
    monkeypatch.setattr(crs, "code_revision", lambda _: "synthetic")
    monkeypatch.setattr(
        crs,
        "_update_state",
        {
            **crs._update_state,
            "running": True,
            "job_id": "job-1",
            "kind": "validate",
            "preset": "fast",
            "log": ["Início"],
        },
    )
    for setting in crs.runtime_settings.SETTINGS:
        monkeypatch.delenv(setting.key, raising=False)
    for key in crs.secret_store.SECRETS:
        monkeypatch.delenv(key, raising=False)
    card = next(c for c in _guide_cards() if c["key"] == "NEWS")
    index = crs.SNAPSHOTS_DIR / "run-1/derived/channel_index.db"
    index.parent.mkdir(parents=True)
    channel_index.write(index, [card], {"run_id": "run-1", "cards": "1"})
    assert catalog_v3.main(["--index", str(index)]) == 0
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    monkeypatch.setattr(crs, "_CHANNEL_INDEX", channel_index.IndexHolder(lambda: index))
    monkeypatch.setattr(
        crs,
        "_GUIDE_INDEX",
        _FakeGuide({"news.br": {"now": _programme("Jornal", 0, 4000000000)}}),
    )

    # O portal sintético atende em 127.0.0.1, como um servidor da rede local.
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    # Só as listas: o pareamento da TV sorteia os próprios bilhetes.
    monkeypatch.setattr(
        addon_lists, "secrets", SimpleNamespace(token_hex=lambda _size: "0123456789")
    )
    # Chaves fixas: o exemplo do stream remoto traz um bilhete que nada abre.
    monkeypatch.setattr(
        remote_servers,
        "secrets",
        SimpleNamespace(token_hex=lambda size: ("0123456789abcdef" * 8)[: size * 2]),
    )
    monkeypatch.setattr(
        remote_plex,
        "secrets",
        SimpleNamespace(token_urlsafe=lambda _size: "login-sintetico"),
    )
    with (
        addon_server() as (base, _),
        stalker_portal() as portal,
        tracking_server() as watched,
        media_server(Jellyfin()) as media,
        media_server(Plex()) as plex,
        debrid_server() as debrid,
        acestream_server() as ace,
        server_for(Catalog(card)) as (port, _store),
    ):
        answer = threading.Event()

        def fetch(url, **kwargs):
            if url == "https://lento.invalid/manifest.json":
                document = {**MANIFEST, "id": "org.invalid.lento"}
                document["name"] = "Cinema Lento"
                return json.dumps(document).encode(), None
            if url.startswith("https://lento.invalid/"):
                answer.wait(10)
                return json.dumps(RESOURCES["catalog"]).encode(), None
            assert url.startswith("https://cinema.invalid/")
            return addon_fetch.fetch(
                base + "/ok/" + url.removeprefix("https://cinema.invalid/"),
                allowed=frozenset({"127.0.0.1"}),
                **kwargs,
            )

        def clock():
            return 1700000000.0

        # ADD-21: sessão e assinatura fixas; o exemplo não leva bilhete real.
        monkeypatch.setattr(
            addon_acestream,
            "secrets",
            SimpleNamespace(
                token_hex=lambda size: "0" * size * 2,
                token_bytes=lambda size: bytes(size),
            ),
        )
        lists = addon_lists.ListStore(tmp_path, clock=clock)
        monkeypatch.setattr(crs, "_ADDON_LISTS", (tmp_path, lists))
        servers = remote_servers.RemoteServers(tmp_path, clock=clock, plex_tv=plex.url)
        monkeypatch.setattr(crs, "_REMOTE_SERVERS", (tmp_path, servers))
        fetch = servers.wrap(lists.wrap(fetch))
        registry = AddonRegistry(tmp_path, fetch=fetch, clock=clock)
        hub = addon_hub.AddonHub(
            registry,
            fetch=fetch,
            clock=clock,
            stream_guard=lambda _: True,
            # ADD-07: só a TorBox tem chave; o link é sintético e fixo.
            debrid=addon_debrid.DebridDesk(
                lambda key: KEYS["torbox"] if key == "TORBOX_API_KEY" else "",
                guard=lambda _url: True,
            ),
            acestream=addon_acestream.AceEngine(lambda: ace.origin, clock=clock),
        )
        monkeypatch.setenv(addon_debrid.ENV_ORIGIN, debrid.origin)
        monkeypatch.setattr(
            debrid, "link", lambda name: f"https://cdn.example.test/{name}?assinatura=x"
        )
        monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, hub))
        monkeypatch.setenv("STREAMWORKS_HUB_URL", "http://192.168.0.10:8472")
        # Segredos sintéticos: regenerar os exemplos não grava bilhete real.
        pair_secrets = iter(
            ["bilhete-sintetico-do-aparelho", "recibo-sintetico-de-quem-enviou"]
        )
        monkeypatch.setattr(
            crs,
            "_ADDON_PAIRING",
            addon_pairing.PairingDesk(
                clock=clock,
                make_code=lambda: "KTR4X9",
                make_secret=lambda: next(pair_secrets),
            ),
        )
        seen = set()

        def request(route, body=None):
            headers = {
                crs.CONTROL_TOKEN_HEADER: crs.CONTROL_TOKEN,
                "Accept-Encoding": "gzip",
                "Content-Type": "application/json",
            }
            with closing(
                http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            ) as conn:
                conn.request(
                    "GET" if body is None else "POST",
                    "/api/" + route,
                    json.dumps(body) if body is not None else None,
                    headers,
                )
                with conn.getresponse() as response:
                    raw = response.read()
                    assert response.status == 200, (route, response.status, raw[:150])
                    if response.getheader("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
            return raw

        def capture(route, body=None, *, name=None):
            raw = request(route, body)
            result = json.loads(raw)
            # Os dois relógios são voláteis. Preserve o tipo na comparação.
            if os.getenv("UPDATE_CONTRACTS") == "1":
                if route == "library/export":
                    result["exported_at"] = 1700000000000
                if route == "guide/now" and type(result.get("now")) is int:
                    result["now"] = 1700000000
                if route.startswith("vod/summary") and isinstance(
                    result.get("built_at"), str
                ):
                    result["built_at"] = "2023-11-14T22:13:20+00:00"
            stem = name or route.split("?")[0].replace("/", "-")
            path = FIXTURES / (stem + ".json")
            seen.add(path)
            if os.getenv("UPDATE_CONTRACTS") == "1":
                if stem in {"catalog-v2-chunks", "catalog-v3-parts"}:
                    path.write_bytes(raw)
                else:
                    path.write_text(
                        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
                        + "\n",
                        encoding="utf-8",
                    )
            compare(json.loads(path.read_text(encoding="utf-8")), result, stem)
            return result

        with closing(hub):
            # AUD-36: um host de publicação com uma alteração recusada.
            marker = crs.DATA_DIR / "run-state/publish-source.json"
            results = crs.DATA_DIR / crs.config_sync.RESULTS
            for path, document in (
                (marker, {"role": "publish-target"}),
                (
                    results,
                    {
                        "rejected": [
                            {
                                "at": "2023-11-14T22:13:20+00:00",
                                "rejected_at": 4000000000,
                                "kind": "sources",
                                "id": "fonte-a",
                                "error": "item não encontrado: fonte-a",
                            }
                        ]
                    },
                ),
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(document), encoding="utf-8")
            assert capture("config-sync")["enabled"] is True
            marker.unlink()
            for route in (
                "categories",
                "channels?q=news",
                "category-brands?category=noticias",
                "channel-groups?category=noticias&q=Jornal&compact=1",
                "channel-groups/lookup?keys=NEWS",
                "guide?ids=news.br",
                "guide/now",
                "catalog-snapshot",
                "state",
                "stats",
                "validate/status",
                "runtime-settings",
                "vod/summary?view=titles",
                "vod/movies?view=titles",
                "vod/recordings",
            ):
                capture(route)
            capture(
                "runtime-settings",
                {"env": {"IPTV_LOGO_SCAN": "1"}},
                name="runtime-settings-save",
            )
            revoked = capture(
                "secrets",
                {"action": "revoke", "key": "TMDB_API_TOKEN"},
                name="secrets-revoke",
            )
            # A lista repete, por chave, o formato do item revogado. Compare com
            # ele e não versione um arquivo com nome de cofre de segredos.
            listed = json.loads(request("secrets"))["secrets"]
            assert revoked["secret"]["key"] in {item["key"] for item in listed}
            for item in listed:
                compare(revoked["secret"], item, "secrets")
            manifest = capture("catalog-v2/manifest")
            capture(
                manifest["chunks"][0]["path"].removeprefix("/api/"),
                name="catalog-v2-chunks",
            )
            v3 = capture("catalog-v3/manifest")
            capture(
                "catalog-v3/parts/" + v3["parts"][0]["sha256"], name="catalog-v3-parts"
            )
            # Só agora: "state" acima registra o aviso de host sem fichas.
            MetadataCache(crs.VOD_METADATA_CACHE).store("series", "minha serie", SHEET)
            series = capture("vod/series?view=titles")["items"][0]
            episodes = capture(
                f"vod/series/{series['id']}/episodes?view=titles",
                name="vod-series-episodes",
            )
            assert series["meta"]["poster_path"] == SHEET["poster_path"]
            assert episodes["items"][0]["episode_title"] == "A Chegada"
            unnamed = capture(
                f"vod/series/{series['id']}/episodes?season=2&view=titles",
                name="vod-series-episodes-unnamed",
            )
            assert unnamed["items"][0]["episode_title"] is None
            capture("vod/sources?id=" + episodes["items"][0]["id"])
            capture(
                "preferences",
                {
                    "preferences": {
                        "updated_at": 5,
                        "favorites": [
                            {
                                "key": "NEWS",
                                "addedAt": 1,
                                "channel": card["variants"][0],
                            }
                        ],
                    }
                },
                name="preferences-save",
            )
            capture("preferences")
            assert (
                capture(
                    "playback-events",
                    {"events": [event(1, kind="live", run_id="synthetic-run")]},
                )["accepted"]
                == 1
            )
            capture(
                "play", {"url": "https://tv.test/news", "title": "Jornal", "live": True}
            )
            capture("stop", {})
            capture("presets")
            capture("validate", {"preset": "fast"})
            capture("cancel", {"job_id": "job-1"})
            for job in (
                "update",
                "fetch",
                "merge",
                "normalize",
                "profiles",
                "archive",
                "dashboard",
                "validate-vod",
            ):
                capture(job, {})
            key = capture(
                "addons", {"url": "https://cinema.invalid"}, name="addons-install"
            )["addon"]["id"]
            capture("addons")
            capture("addons/catalogs")
            capture(f"addons/catalog/{key}/movie/filmes", name="addons-catalog")
            capture("addons/search?q=Lua")
            for resource in ("meta", "streams", "subtitles"):
                capture(f"addons/{resource}/movie/tt1234567", name="addons-" + resource)
            capture("addons/debrid")
            capture("addons/debrid/test", {"service": "torbox"})
            capture("addons/resolve", {"info_hash": READY, "file_idx": 3})
            with monkeypatch.context() as patch:
                torrent = {"infoHash": READY, "fileIdx": 3, "name": "Lua"}
                patch.setitem(RESOURCES, "stream", {"streams": [torrent]})
                registry.clear_cache(key)
                (stream,) = capture(
                    "addons/streams/movie/tt1234567", name="addons-streams-debrid"
                )["streams"]
                assert stream["debrid"]["cached"] is True
                # ADD-21: os dois tipos que só tocam depois de um pedido.
                pending = [
                    {"nzbUrl": NZB_READY, "name": "Lua NZB"},
                    {"url": f"acestream://{ACE_ID}", "name": "Lua ao vivo"},
                ]
                patch.setitem(RESOURCES, "stream", {"streams": pending})
                registry.clear_cache(key)
                nzb, live = capture(
                    "addons/streams/movie/tt1234567", name="addons-streams-resolver"
                )["streams"]
                assert (nzb["playable"], live["playable"]) == (False, False)
                registry.clear_cache(key)
            capture("addons/acestream")
            capture("addons/acestream/test", {})
            capture(
                "addons/resolve",
                {"kind": "nzb", "id": nzb["nzb_id"], "filename": "lua.mp4"},
                name="addons-resolve-nzb",
            )
            opened = capture(
                "addons/resolve",
                {"kind": "acestream", "id": live["ace_id"]},
                name="addons-resolve-acestream",
            )
            capture("addons/acestream/stop", {"url": opened["url"]})
            # ADD-24: um addon que passa do prazo e, depois, um em pausa.
            slow = json.loads(request("addons", {"url": "https://lento.invalid"}))
            late = f"addons/catalog/{slow['addon']['id']}/movie/filmes"
            with monkeypatch.context() as patch:
                patch.setitem(addon_hub._TIMEOUTS, "catalog", 0.5)
                try:
                    capture(late, name="addons-catalog-late")
                    capture("addons/search?q=Lua", name="addons-search-late")
                finally:
                    answer.set()
            assert json.loads(request(late))["items"][0]["name"] == "Lua"
            assert json.loads(request("addons/search?q=Lua"))["unanswered"] == []
            monkeypatch.setattr(addon_registry, "FAILURE_WINDOW_SECONDS", 0)
            for _ in range(addon_registry.FAILURES_TO_OPEN):
                registry.record_failure(slow["addon"]["id"], "timeout")
            capture("addons/catalogs", name="addons-catalogs-paused")
            request("addons/remove", {"id": slow["addon"]["id"]})
            capture("addons/update", {"id": key, "enabled": False})
            capture("addons/refresh", {"id": key})
            capture("addons/remove", {"id": key})
            # ADD-09: portal Stalker, que entra desabilitado e cujo link vence.
            added = capture(
                "addons/lists",
                {
                    "kind": "stalker",
                    "name": "Meu portal",
                    "portal": portal.url,
                    "mac": MAC,
                },
            )["addon"]
            assert added["enabled"] is False
            request("addons/update", {"id": added["id"], "enabled": True})
            listed = json.loads(request(f"addons/catalog/{added['id']}/tv/canais"))
            (stream,) = capture(
                f"addons/streams/tv/{listed['items'][0]['id']}",
                name="addons-streams-portal",
            )["streams"]
            assert stream["expires"] is True
            # ADD-11: progresso, exportação e contas de acompanhamento.
            monkeypatch.setattr(hub_preferences, "_now_ms", lambda: 1700000000000)
            point = {
                "updated_at": 1700000000000,
                "position": 1830.5,
                "duration": 3600,
                "kind": "episode",
                "title": "Maré · T1E2",
                "series_id": "tt7654321",
                "series_title": "Maré",
                "season": 1,
                "episode": 2,
                "addon_type": "series",
            }
            episode = "addon:episode:tt7654321:1:2"
            capture(
                "preferences",
                {"progress": {episode: point}},
                name="preferences-progress",
            )
            library = capture("library/export")
            assert library["progress"][episode]["position"] == 1830.5
            capture("library/import", {"document": library})
            for client in (tracking_services.Trakt, tracking_services.Simkl):
                monkeypatch.setattr(client, "api", watched.url)
            monkeypatch.setattr(tracking_services.Trakt, "auth", watched.url)
            now = [1700000000.0]
            tracker = tracking.Tracker(
                tmp_path, lambda _key: CLIENT, clock=lambda: now[0], background=False
            )
            monkeypatch.setattr(crs, "_TRACKING", (tmp_path, tracker))
            account = {"service": "trakt"}
            capture("tracking/cancel", account)
            capture("tracking/connect", account)
            now[0] += 5
            watched.approved = True
            assert capture("tracking/poll", account)["status"] == "connected"
            capture("tracking/update", {**account, "enabled": True})
            capture("tracking")
            capture("tracking/watchlist?service=trakt")
            scrobble = {
                "action": "pause",
                "key": episode,
                "session": "sessao-sintetica",
                "progress": point,
            }
            assert capture("tracking/scrobble", scrobble)["accepted"] == 1
            capture("tracking/disconnect", account)
            # ADD-10: servidor remoto; o stream é um caminho do próprio servidor.
            form = {
                "kind": "jellyfin",
                "name": "Casa",
                "url": media.url,
                "username": "Ana",
                "password": PASSWORD,
            }
            capture("addons/servers/test", form)
            server = capture("addons/servers", form)["addon"]["id"]
            login = {"id": server, "username": "Ana", "password": PASSWORD}
            capture("addons/servers/login", login)
            # O Hub declara que abre o proxy; o aplicativo Android ainda não.
            shelf = f"addons/catalog/{server}/movie/v1"
            listed = capture(f"{shelf}?remote=1", name="addons-catalog-remote")
            assert listed["items"][0]["poster"].startswith(remote_servers.ROUTE)
            older = capture(shelf, name="addons-catalog-remote-older")
            assert older["items"][0]["poster"] == ""
            title = f"addons/streams/movie/{listed['items'][0]['id']}"
            (refused,) = capture(title, name="addons-streams-remote-older")["streams"]
            assert refused["playable"] is False and "url" not in refused
            (stream,) = capture(f"{title}?remote=1", name="addons-streams-remote")[
                "streams"
            ]
            playing = {"stream": stream["url"], "position": 90, "duration": 600}
            capture("addons/progress", {**playing, "event": "pause"})
            capture("addons", name="addons-with-servers")
            flow = {"flow": capture("addons/servers/plex/start", {})["flow"]}
            plex.linked = True
            capture("addons/servers/plex/status", flow)
            capture("addons/servers/plex/cancel", flow)
            pair = capture("addons/pair", {})
            ticket = {"ticket": pair["ticket"]}
            capture("addons/pair/status", ticket)
            sent = capture(
                "addons/pair/send",
                {"code": pair["code"], "url": "https://cinema.invalid/manifest.json"},
            )
            capture("addons/pair/status", ticket, name="addons-pair-status-received")
            capture("addons/pair/finish", {**ticket, "installed": True})
            capture(
                "addons/pair/status",
                {"receipt": sent["receipt"]},
                name="addons-pair-status-installed",
            )
        assert seen == set(FIXTURES.glob("*.json"))


# Cada exceção identifica uma rota, sem liberar famílias inteiras por prefixo.
EXCEPTIONS = {
    "addons/remote": "fluxo binário de mídia de servidor remoto",
    "secrets": "conferida ao vivo contra o item de secrets-revoke.json",
    "logo-proxy": "imagem binária",
    "addons/torrent": "fluxo binário de mídia",
    "addons/subtitle": "legenda WebVTT",
    "addons/configure": "URL privada do addon configurável",
    "addons/lists/upload": "upload binário de playlist",
    "devices": "pareamento emite uma credencial descartável",
    "devices/revoke": "depende do pareamento de um aparelho",
    "probe": "sonda de mídia externa",
    "kodi/status": "depende da instalação local do Kodi",
    "kodi/setup": "abre o Kodi do host",
    "kodi/install-addon": "instala extensão no host",
    "kodi/install-inputstreams": "instala extensão no host",
    "config": "conteúdo de arquivo do operador",
    "config/save": "grava arquivo do operador",
    "config-items": "itens e auditoria da configuração do operador",
    "operations/overview": "telemetria do host e dos processos locais",
    "run-history": "histórico operacional dos snapshots",
    "run-history/activate": "substitui a publicação ativa",
    "run-insights": "relatório histórico do pipeline",
    "playlist-status": "estado da playlist configurada no host",
    "playlists": "seleção local de listas publicadas",
    "remote-status": "conectividade do servidor remoto",
}


def client_routes(source):
    # Literais Kotlin/TS, inclusive templates com prefixo de origem.
    routes = set()
    for token in re.findall(r"""(?:["'`]|/)api/([a-z0-9/-]+)""", source):
        routes.add(token.rstrip("/"))
    routes.update(
        "addons/" + name for name in re.findall(r"addonPath\(['\"]([a-z-]+)", source)
    )
    if "vod/$" in source:
        routes.discard("vod")
        routes.update(
            "vod/" + kind for kind in re.findall(r"vodListPath\(['\"]([a-z-]+)", source)
        )
        if 'request("api/vod/$kind"' in source:
            routes.update({"vod/movies", "vod/series", "vod/recordings"})
    if "vod/series/" in source and "/episodes" in source:
        routes.add("vod/series/episodes")
    if "catalog-v3" in routes:
        routes.remove("catalog-v3")
        routes.update(
            "catalog-v3/" + part
            for part in re.findall(r'"\$base/([a-z-]+)', source)
            if part != "api"
        )
    return routes


def test_client_routes_have_examples():
    hub = ROOT / "apps/hub/src/renderer/src/api/client.ts"
    android = ROOT / "apps/android/app/src/main/java"
    assert android.is_dir()
    routes = set()
    for path in (hub, *android.rglob("*.kt")):
        source = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        routes.update(client_routes(re.sub(r"(?m)^\s*//.*", "", source)))
    assert {
        "channel-groups",
        "addons/streams",
        "catalog-v3/manifest",
        "vod/series/episodes",
    } <= routes
    missing = {
        r
        for r in routes
        if not EXCEPTIONS.get(r)
        and not (FIXTURES / (r.replace("/", "-") + ".json")).is_file()
    }
    assert not missing, f"Rotas sem exemplo ou justificativa: {sorted(missing)}"
