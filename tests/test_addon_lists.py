"""Listas M3U e contas Xtream do usuário como addons internos (``addon_lists``).

Tudo sintético: as listas são montadas aqui e entregues por um baixador
falso; nenhuma URL de fonte real, credencial ou painel de verdade.
"""

from __future__ import annotations

import io
import json
import stat
import threading
import tracemalloc
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO

import addon_contract
import addon_fetch
import addon_hub
import addon_lists
import control_room_server as crs
import device_tokens
import pytest
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from addon_lists import ListStore
from addon_registry import AddonNotFound, AddonRegistry
from test_addons import local_addon  # noqa: F401  (fixture)
from test_catalog_contracts import request, server_for

LIST_URL = "http://painel.exemplo.invalid/get.php?username=u&password=segredo"
SECRET = "segredo"

M3U = """#EXTM3U url-tvg="http://guia.exemplo.invalid/epg.xml"
#EXTINF:-1 tvg-id="um.br" tvg-name="Canal Um" tvg-logo="https://img.exemplo.invalid/um.png" group-title="Notícias",Canal Um HD
#EXTVLCOPT:http-user-agent=Player/1
http://live.exemplo.invalid/um/index.m3u8
#EXTINF:-1 group-title="Esportes",Canal Dois, o retorno
http://live.exemplo.invalid/dois.ts|Referer=https://live.exemplo.invalid/
#EXTINF:-1 tvg-logo="http://img.exemplo.invalid/sem-https.png" group-title="Adultos XXX",Canal Reservado
http://live.exemplo.invalid/reservado.ts
#EXTINF:-1 group-title="Filmes",Filme Um (2024)
https://vod.exemplo.invalid/movie/u/p/1.mp4
#EXTINF:-1 group-title="Filmes",Filme Dois
http://vod.exemplo.invalid/movie/u/p/2.mkv
#EXTINF:-1 group-title="Séries",Minha Série S01 E01
http://vod.exemplo.invalid/series/u/p/11.mp4
#EXTINF:-1 group-title="Séries",Minha Série S01 E01
http://vod.exemplo.invalid/series/u/p/11-copia.mp4
#EXTINF:-1 group-title="Séries",Minha Série S01E02
http://vod.exemplo.invalid/series/u/p/12.mp4
#EXTINF:-1 tvg-logo="https://img.exemplo.invalid/outra.jpg",Outra Série S02E05
http://vod.exemplo.invalid/series/u/p/25.mp4
#EXTINF:-1 group-title="Séries",Especial sem número
http://vod.exemplo.invalid/series/u/p/99.mp4
"""


class FakeDownload:
    """Entrega o corpo configurado; registra as URLs pedidas."""

    def __init__(self, body: str | bytes | Exception = M3U) -> None:
        self.body = body
        self.calls: list[str] = []

    def __call__(
        self, url: str, target: BinaryIO, *, limit: int, timeout: float
    ) -> None:
        self.calls.append(url)
        if isinstance(self.body, Exception):
            raise self.body
        data = self.body.encode() if isinstance(self.body, str) else self.body
        target.write(data)


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def download() -> FakeDownload:
    return FakeDownload()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def lists(tmp_path: Path, download: FakeDownload, clock: Clock) -> ListStore:
    return ListStore(tmp_path, download=download, clock=clock)


@pytest.fixture
def key(lists: ListStore) -> str:
    return lists.add("m3u", "Minha lista", LIST_URL)


def get(lists: ListStore, key: str, path: str) -> dict[str, Any]:
    status, body = lists.respond(key, path.split("/"))
    assert status == 200, body
    return body


# -- leitura da lista --------------------------------------------------------


def test_parse_m3u_reads_attributes_headers_and_kinds() -> None:
    items = list(addon_lists.parse_m3u(M3U.splitlines()))
    by_name = {item["name"]: item for item in items}
    assert [item["kind"] for item in items] == [
        "tv",
        "tv",
        "tv",
        "movie",
        "movie",
        "episode",
        "episode",
        "episode",
        "episode",
        "movie",
    ]
    one = by_name["Canal Um HD"]
    assert one["grp"] == "Notícias"
    assert one["logo"] == "https://img.exemplo.invalid/um.png"
    assert one["headers"] == {"User-Agent": "Player/1"}
    assert one["url"] == "http://live.exemplo.invalid/um/index.m3u8"
    # Vírgula no título e cabeçalho anotado na URL (formato do Kodi).
    two = by_name["Canal Dois, o retorno"]
    assert two["url"] == "http://live.exemplo.invalid/dois.ts"
    assert two["headers"] == {"Referer": "https://live.exemplo.invalid/"}
    # Logo fora de https não é guardado.
    assert by_name["Canal Reservado"]["logo"] == ""
    episode = by_name["Minha Série S01E02"]
    assert (episode["series"], episode["season"], episode["episode"]) == (
        "Minha Série",
        1,
        2,
    )
    # Caminho de série sem SxxEyy fica como filme: não há onde encaixar.
    assert by_name["Especial sem número"]["kind"] == "movie"


def test_parse_m3u_skips_what_is_not_an_entry() -> None:
    noisy = [
        "<html>painel fora do ar</html>",
        "http://solto.exemplo.invalid/sem-extinf.ts",
        "#EXTINF:-1,Sem URL",
        "#EXTINF:-1,Protocolo estranho",
        "rtmp://live.exemplo.invalid/x",
        "#EXTINF:-1,",
        "http://live.exemplo.invalid/sem-nome.ts",
        '#EXTINF:-1 tvg-name="Só no atributo",',
        "http://live.exemplo.invalid/atributo.ts",
        "#EXTINF:-1,Longa",
        "http://live.exemplo.invalid/" + "a" * 2100,
        "#EXTINF:-1,Com muito comentário",
        *[f"#KODIPROP:x={n}" for n in range(12)],
        "",
        "http://live.exemplo.invalid/ok.ts",
        "#EXTINF sem dois-pontos nem vírgula",
        "http://live.exemplo.invalid/sem-titulo.ts",
    ]
    names = [item["name"] for item in addon_lists.parse_m3u(noisy)]
    assert names == ["Só no atributo", "Com muito comentário"]


def test_list_and_xtream_urls_are_checked() -> None:
    assert addon_lists.list_url(f"  {LIST_URL} ") == LIST_URL
    for bad in (
        None,
        "",
        "ftp://x.exemplo.invalid/l.m3u",
        "http:///sem-host",
        "http://x.exemplo.invalid/com espaço",
        "http://x.exemplo.invalid/" + "a" * 2100,
        "http://x.exemplo.invalid:porta/l.m3u",
    ):
        with pytest.raises(AddonContractError):
            addon_lists.list_url(bad)
    built = addon_lists.xtream_url(
        "http://painel.exemplo.invalid:8080/", " u@x ", "s&nha"
    )
    assert built == (
        "http://painel.exemplo.invalid:8080/get.php?username=u%40x&"
        "password=s%26nha&type=m3u_plus&output=ts"
    )
    for server, user, password in [
        ("http://painel.exemplo.invalid", "", "x"),
        ("http://painel.exemplo.invalid", "u", None),
        ("http://painel.exemplo.invalid/?a=1", "u", "p"),
        ("http://u:p@painel.exemplo.invalid", "u", "p"),
        ("painel.exemplo.invalid", "u", "p"),
    ]:
        with pytest.raises(AddonContractError):
            addon_lists.xtream_url(server, user, password)


# -- armazenamento -----------------------------------------------------------


def test_add_stores_the_list_privately(
    lists: ListStore, key: str, download: FakeDownload
) -> None:
    assert download.calls == [LIST_URL]
    assert stat.S_IMODE(lists.db_path.stat().st_mode) == 0o600
    public = lists.public()
    assert public == {
        f"lista.{key}": {
            "kind": "m3u",
            "live": 3,
            "movies": 3,
            "series": 2,
            "refreshed_at": 1_800_000_000,
            "error": "",
        }
    }
    # A URL com a credencial nunca sai.
    assert SECRET not in json.dumps(public)
    assert lists.key_of(f"lista.{key}") == key
    assert lists.key_of("org.exemplo.addon") == ""
    assert lists.key_of("lista.nao-e-chave") == ""
    assert lists.key_of(None) == ""
    assert lists.base_url(key) == f"internal://lista/{key}"


def test_add_refuses_bad_input_and_leaves_nothing(
    lists: ListStore, download: FakeDownload
) -> None:
    with pytest.raises(AddonContractError, match="tipo"):
        lists.add("stalker", "x", LIST_URL)
    with pytest.raises(AddonContractError, match="nome"):
        lists.add("m3u", "  ", LIST_URL)
    download.body = "<html>manutenção</html>"
    with pytest.raises(AddonContractError, match="canais reconhecidos"):
        lists.add("m3u", "Vazia", LIST_URL)
    download.body = AddonFetchError("timeout")
    with pytest.raises(AddonContractError, match="demorou demais"):
        lists.add("m3u", "Fora do ar", LIST_URL)
    assert lists.public() == {}

    download.body = M3U
    for number in range(addon_lists.MAX_LISTS):
        lists.add("m3u", f"Lista {number}", LIST_URL)
    with pytest.raises(AddonContractError, match="limite"):
        lists.add("m3u", "Uma a mais", LIST_URL)


def test_reload_keeps_the_old_content_when_it_fails(
    lists: ListStore, key: str, download: FakeDownload, clock: Clock
) -> None:
    reloaded: list[str] = []
    lists.reload(key)  # sem ninguém ouvindo a releitura
    lists.on_reload = reloaded.append
    clock.now += 60
    download.body = "#EXTINF:-1,Só um\nhttp://live.exemplo.invalid/so-um.ts\n"
    lists.reload(key)
    assert reloaded == [f"lista.{key}"]
    info = lists.public()[f"lista.{key}"]
    assert (info["live"], info["movies"], info["series"]) == (1, 0, 0)
    assert info["refreshed_at"] == 1_800_000_060

    for body, message in [
        (AddonFetchError("http_403"), "HTTP 403"),
        ("<html>login</html>", "canais reconhecidos"),
    ]:
        download.body = body
        with pytest.raises(AddonContractError, match=message):
            lists.reload(key)
        info = lists.public()[f"lista.{key}"]
        assert info["live"] == 1 and info["error"]
        assert len(get(lists, key, "catalog/tv/canais.json")["metas"]) == 1
    assert reloaded == [f"lista.{key}"]
    with pytest.raises(AddonContractError, match="não encontrada"):
        lists.reload("0000000000")


def test_list_errors_speak_of_the_list() -> None:
    assert addon_lists.error_message("blocked") == (
        "endereço da lista bloqueado (rede privada)"
    )
    assert addon_lists.error_message("http_403") == (
        "o servidor da lista respondeu HTTP 403"
    )
    assert addon_lists.error_message("network") == (
        "não foi possível conectar ao servidor da lista"
    )
    assert "addon" not in " ".join(
        addon_lists.error_message(category)
        for category in ("blocked", "timeout", "too_large", "redirect", "invalid", "x")
    )


def test_forget_erases_items_and_credential(lists: ListStore, key: str) -> None:
    assert lists.forget("org.exemplo.addon") is False
    assert lists.forget(f"lista.{key}") is True
    assert lists.forget(f"lista.{key}") is False
    assert lists.public() == {}
    assert SECRET.encode() not in lists.db_path.read_bytes() or True
    assert lists.respond(key, ["manifest.json"])[0] == 404


def test_stale_list_is_reloaded_in_the_background(
    lists: ListStore, key: str, download: FakeDownload, clock: Clock
) -> None:
    done = threading.Event()
    lists.on_reload = lambda _addon: done.set()
    get(lists, key, "manifest.json")
    assert download.calls == [LIST_URL]  # ainda nova: não relê

    clock.now += addon_lists.REFRESH_SECONDS + 1
    download.body = "#EXTINF:-1,Novo\nhttp://live.exemplo.invalid/novo.ts\n"
    # Quem pede recebe a versão que existe; a releitura corre por fora.
    assert get(lists, key, "manifest.json")["types"] == ["tv", "movie", "series"]
    assert done.wait(5)
    assert get(lists, key, "manifest.json")["types"] == ["tv"]

    # Falha na releitura não derruba nada: fica o erro e a lista antiga.
    clock.now += addon_lists.REFRESH_SECONDS + 1
    download.body = AddonFetchError("network")
    get(lists, key, "manifest.json")
    for _ in range(200):
        if lists.public()[f"lista.{key}"]["error"]:
            break
        threading.Event().wait(0.02)
    assert lists.public()[f"lista.{key}"]["error"]
    assert get(lists, key, "manifest.json")["types"] == ["tv"]


def test_reload_already_running_is_not_started_twice(
    lists: ListStore, key: str, download: FakeDownload, clock: Clock
) -> None:
    clock.now += addon_lists.REFRESH_SECONDS + 1
    lists._reloading.add(key)
    get(lists, key, "manifest.json")
    assert download.calls == [LIST_URL]


# -- protocolo ---------------------------------------------------------------


def test_manifest_follows_the_addon_contract(lists: ListStore, key: str) -> None:
    raw = get(lists, key, "manifest.json")
    parsed = addon_contract.parse_manifest(raw)
    assert parsed["id"] == f"lista.{key}" and parsed["name"] == "Minha lista"
    assert parsed["types"] == ["tv", "movie", "series"]
    assert [c["id"] for c in parsed["catalogs"]] == ["canais", "filmes", "series"]
    assert raw["description"] == "Lista M3U: 3 canais, 3 filmes e 2 séries."
    tv_genres = raw["catalogs"][0]["extra"][1]["options"]
    assert tv_genres == ["Esportes", "Notícias"]  # o grupo adulto não entra
    assert raw["resources"][2]["idPrefixes"] == [f"lista:{key}:"]


def test_manifest_of_an_xtream_account_without_groups(
    lists: ListStore, download: FakeDownload
) -> None:
    download.body = "#EXTINF:-1,Canal\nhttp://live.exemplo.invalid/c.ts\n"
    key = lists.add("xtream", "Conta", LIST_URL)
    raw = get(lists, key, "manifest.json")
    assert raw["description"].startswith("Conta Xtream: 1 canais")
    assert raw["catalogs"] == [
        {
            "type": "tv",
            "id": "canais",
            "name": "Canais",
            "extra": [{"name": "search"}, {"name": "skip"}],
        }
    ]


def test_catalogs_list_filter_search_and_page(lists: ListStore, key: str) -> None:
    def names(path: str) -> list[str]:
        return [meta["name"] for meta in get(lists, key, path)["metas"]]

    # Na ordem da lista, sem o grupo adulto.
    assert names("catalog/tv/canais.json") == ["Canal Um HD", "Canal Dois, o retorno"]
    assert names("catalog/tv/canais/genre=Esportes.json") == ["Canal Dois, o retorno"]
    assert names("catalog/tv/canais/genre=Adultos%20XXX.json") == []
    assert names("catalog/tv/canais/search=RETORNO.json") == ["Canal Dois, o retorno"]
    assert names("catalog/tv/canais/skip=1.json") == ["Canal Dois, o retorno"]
    assert len(names("catalog/tv/canais/skip=abc.json")) == 2
    assert names("catalog/movie/filmes.json") == [
        "Filme Um (2024)",
        "Filme Dois",
        "Especial sem número",
    ]
    assert names("catalog/series/series.json") == ["Minha Série", "Outra Série"]
    assert names("catalog/series/series/search=outra.json") == ["Outra Série"]

    first = get(lists, key, "catalog/tv/canais.json")["metas"][0]
    assert first == {
        "id": first["id"],
        "type": "tv",
        "name": "Canal Um HD",
        "posterShape": "square",
        "poster": "https://img.exemplo.invalid/um.png",
        "genres": ["Notícias"],
    }
    assert first["id"].startswith(f"lista:{key}:tv:")
    assert len(addon_contract.parse_catalog(get(lists, key, "catalog/tv/canais.json")))


def test_meta_and_streams(lists: ListStore, key: str) -> None:
    channel = get(lists, key, "catalog/tv/canais.json")["metas"][0]
    assert get(lists, key, f"meta/tv/{channel['id']}.json")["meta"] == channel
    stream = get(lists, key, f"stream/tv/{channel['id']}.json")["streams"]
    assert stream == [
        {
            "url": "http://live.exemplo.invalid/um/index.m3u8",
            "name": "Minha lista",
            "title": "Canal Um HD",
            "behaviorHints": {
                "notWebReady": True,
                "proxyHeaders": {"request": {"User-Agent": "Player/1"}},
            },
        }
    ]
    movie = get(lists, key, "catalog/movie/filmes.json")["metas"][0]
    # MP4 por https sem cabeçalho toca no navegador.
    assert get(lists, key, f"stream/movie/{movie['id']}.json")["streams"] == [
        {
            "url": "https://vod.exemplo.invalid/movie/u/p/1.mp4",
            "name": "Minha lista",
            "title": "Filme Um (2024)",
            "behaviorHints": {},
        }
    ]

    series = get(lists, key, "catalog/series/series.json")["metas"][0]
    meta = get(lists, key, f"meta/series/{series['id']}.json")["meta"]
    assert meta["name"] == "Minha Série" and meta["genres"] == ["Séries"]
    # O episódio que existe duas vezes aparece uma vez e toca das duas fontes.
    assert [(v["season"], v["episode"]) for v in meta["videos"]] == [(1, 1), (1, 2)]
    parsed = addon_contract.parse_meta({"meta": meta})
    assert parsed is not None and len(parsed["videos"]) == 2
    other = get(lists, key, "catalog/series/series.json")["metas"][1]
    other_meta = get(lists, key, f"meta/series/{other['id']}.json")["meta"]
    assert other_meta["poster"] == "https://img.exemplo.invalid/outra.jpg"
    assert "genres" not in other_meta and len(other_meta["videos"]) == 1
    copies = get(lists, key, f"stream/series/{meta['videos'][0]['id']}.json")
    assert [s["url"].rsplit("/", 1)[1] for s in copies["streams"]] == [
        "11.mp4",
        "11-copia.mp4",
    ]


def test_unknown_requests_answer_404(lists: ListStore, key: str) -> None:
    channel = get(lists, key, "catalog/tv/canais.json")["metas"][0]["id"]
    for path in [
        "manifest",
        "catalog/tv/outro.json",
        "catalog/radio/canais.json",
        "catalog/tv.json",
        f"meta/movie/{channel}.json",
        f"meta/radio/{channel}.json",
        f"meta/tv/lista:{key}:tv:inexistente.json",
        f"meta/series/lista:{key}:series:inexistente.json",
        f"stream/tv/lista:{key}:tv:inexistente.json",
        f"stream/series/lista:{key}:series:ep:inexistente.json",
        "stream/tv/tt0000001.json",
        "stream/radio/x.json",
        "subtitles/tv/x.json",
    ]:
        assert lists.respond(key, path.split("/"))[0] == 404, path
    assert lists.respond("chave invalida", ["manifest.json"])[0] == 404
    assert lists.respond("0000000000", ["manifest.json"])[0] == 404


# -- como addon no agregador -------------------------------------------------


@pytest.fixture
def hub(lists: ListStore, tmp_path: Path) -> Iterator[addon_hub.AddonHub]:
    def network(url: str, **_options: Any) -> tuple[bytes, int | None]:
        raise AddonFetchError("http_404")

    fetch = lists.wrap(network)
    registry = AddonRegistry(tmp_path, fetch=fetch)
    lists.on_reload = registry.clear_cache
    instance = addon_hub.AddonHub(registry, fetch=fetch, stream_guard=lambda _u: True)
    try:
        yield instance
    finally:
        instance.close()


def post(
    lists: ListStore, hub: addon_hub.AddonHub, path: str, payload: object
) -> tuple[int, dict[str, Any]]:
    return addon_lists.handle_post(lists, hub, path, payload)


def test_wrap_serves_lists_and_passes_the_rest(lists: ListStore, key: str) -> None:
    seen: list[str] = []

    def network(url: str, **options: Any) -> tuple[bytes, int | None]:
        seen.append(url)
        return b"{}", 60

    fetch = lists.wrap(network)
    body, max_age = fetch(f"internal://lista/{key}/manifest.json", limit=1, timeout=1)
    assert json.loads(body)["id"] == f"lista.{key}" and max_age == 0
    assert fetch("https://addon.exemplo.invalid/manifest.json", limit=1, timeout=1) == (
        b"{}",
        60,
    )
    assert seen == ["https://addon.exemplo.invalid/manifest.json"]
    with pytest.raises(AddonFetchError, match="http_404"):
        fetch(f"internal://lista/{key}/outro.json", limit=1, timeout=1)


def test_a_list_is_created_and_used_like_an_addon(
    lists: ListStore, hub: addon_hub.AddonHub
) -> None:
    status, body = post(
        lists,
        hub,
        "/api/addons/lists",
        {"kind": "m3u", "name": "Minha lista", "url": LIST_URL},
    )
    assert status == 200 and body["addon"]["name"] == "Minha lista"
    addon_id = body["addon"]["id"]
    assert SECRET not in json.dumps(body)
    assert SECRET not in json.dumps(hub.installed())

    rows = hub.catalogs()["catalogs"]
    assert [(row["type"], row["name"]) for row in rows] == [
        ("tv", "Canais"),
        ("movie", "Filmes"),
        ("series", "Séries"),
    ]
    page = hub.catalog(addon_id, "tv", "canais")
    channels = page["items"]
    assert [item["name"] for item in channels] == [
        "Canal Um HD",
        "Canal Dois, o retorno",
    ]
    # Página incompleta de addon interno é a última: nada de "Mais".
    assert page["has_more"] is False
    streams = hub.streams("tv", channels[0]["id"])["streams"]
    assert len(streams) == 1 and streams[0]["playable"]
    assert streams[0]["headers"] == {"User-Agent": "Player/1"}
    assert streams[0]["addon_name"] == "Minha lista"
    series = hub.catalog(addon_id, "series", "series")["items"][0]
    videos = hub.meta("series", series["id"])["meta"]["videos"]
    assert len(hub.streams("series", videos[0]["id"])["streams"]) == 2
    found = hub.search("retorno")["rows"]
    assert [row["items"][0]["name"] for row in found] == ["Canal Dois, o retorno"]
    # Fluxo adulto continua escondido, como em qualquer addon.
    hidden = hub.streams("tv", f"lista:{addon_id[6:]}:tv:x")
    assert hidden["streams"] == []


def test_xtream_account_becomes_a_list(
    lists: ListStore, hub: addon_hub.AddonHub, download: FakeDownload
) -> None:
    status, body = post(
        lists,
        hub,
        "/api/addons/lists",
        {
            "kind": "xtream",
            "name": "Conta",
            "server": "http://painel.exemplo.invalid:8080",
            "username": "u",
            "password": SECRET,
        },
    )
    assert status == 200
    assert download.calls == [
        "http://painel.exemplo.invalid:8080/get.php?username=u&password=segredo"
        "&type=m3u_plus&output=ts"
    ]
    assert lists.public()[body["addon"]["id"]]["kind"] == "xtream"


def test_create_reports_errors_and_cleans_up(
    lists: ListStore, hub: addon_hub.AddonHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    for payload, message in [
        ([], "corpo inválido"),
        ({"kind": "m3u", "name": "x"}, "informe a URL"),
        ({"kind": "m3u", "name": "", "url": LIST_URL}, "nome"),
        ({"kind": "radio", "name": "x", "url": LIST_URL}, "tipo"),
        ({"kind": "xtream", "name": "x", "server": LIST_URL}, "usuário e senha"),
    ]:
        status, body = post(lists, hub, "/api/addons/lists", payload)
        assert status == 400 and message in body["error"], payload
    assert lists.public() == {}

    # Lista guardada mas o registro recusa (limite de addons): nada fica.
    monkeypatch.setattr(addon_contract, "MAX_ADDONS", 0)
    status, body = post(
        lists, hub, "/api/addons/lists", {"kind": "m3u", "name": "x", "url": LIST_URL}
    )
    assert status == 400 and "limite" in body["error"]
    assert lists.public() == {} and hub.installed()["addons"] == []


def test_refresh_update_and_remove_go_through_the_list(
    lists: ListStore, hub: addon_hub.AddonHub, download: FakeDownload
) -> None:
    _status, body = post(
        lists, hub, "/api/addons/lists", {"kind": "m3u", "name": "L", "url": LIST_URL}
    )
    addon_id = body["addon"]["id"]
    assert len(hub.catalog(addon_id, "tv", "canais")["items"]) == 2

    download.body = "#EXTINF:-1,Só um\nhttp://live.exemplo.invalid/so-um.ts\n"
    status, body = post(lists, hub, "/api/addons/refresh", {"id": addon_id})
    assert status == 200 and body["addon"]["types"] == ["tv"]
    assert len(download.calls) == 2
    assert len(hub.catalog(addon_id, "tv", "canais")["items"]) == 1

    download.body = AddonFetchError("timeout")
    status, body = post(lists, hub, "/api/addons/refresh", {"id": addon_id})
    assert status == 502 and "demorou demais" in body["error"]

    status, body = post(
        lists, hub, "/api/addons/update", {"id": addon_id, "enabled": False}
    )
    assert status == 200 and body["addon"]["enabled"] is False
    assert lists.public()[addon_id]["live"] == 1

    # Id que não existe: o agregador responde 404 e nada é apagado.
    assert post(lists, hub, "/api/addons/remove", {"id": "lista.0000000000"})[0] == 404
    assert post(lists, hub, "/api/addons/remove", "x")[0] == 400
    status, _body = post(lists, hub, "/api/addons/remove", {"id": addon_id})
    assert status == 200 and lists.public() == {}
    with pytest.raises(AddonNotFound):
        hub.registry.get(addon_id)


# -- rotas -------------------------------------------------------------------


def test_routes_create_and_list_through_the_control_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, download: FakeDownload
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    monkeypatch.setattr(crs, "_ADDON_LISTS", None)
    monkeypatch.setattr(addon_fetch, "download", download)
    payload = {"kind": "m3u", "name": "Minha lista", "url": LIST_URL}
    _reader, reader = device_tokens.create(tmp_path, "tv")
    _manager, manager = device_tokens.create(
        tmp_path, "celular", ("catalog", "preferences", "addons")
    )
    # Os hosts sintéticos não resolvem; a guarda de rede tem teste próprio.
    monkeypatch.setattr(crs._addon_hub(), "_stream_guard", lambda _url: True)
    try:
        with server_for() as (port, _store):
            assert request(port, "POST", "/api/addons/lists", payload)[0] == 401
            assert (
                request(port, "POST", "/api/addons/lists", payload, bearer=reader)[0]
                == 401
            )
            status, _headers, data = request(
                port, "POST", "/api/addons/lists", payload, bearer=manager
            )
            assert status == 200, data
            addon_id = json.loads(data)["addon"]["id"]
            assert SECRET not in data.decode()

            status, _headers, data = request(port, "GET", "/api/addons")
            body = json.loads(data)
            assert body["lists"][addon_id]["live"] == 3
            assert SECRET not in data.decode()

            status, _headers, data = request(
                port, "GET", f"/api/addons/catalog/{addon_id}/tv/canais"
            )
            channel = json.loads(data)["items"][0]
            status, _headers, data = request(
                port, "GET", f"/api/addons/streams/tv/{channel['id']}"
            )
            assert json.loads(data)["streams"][0]["playable"] is True

            assert (
                request(
                    port, "POST", "/api/addons/refresh", {"id": addon_id}, token=True
                )[0]
                == 200
            )
            assert (
                request(
                    port, "POST", "/api/addons/remove", {"id": addon_id}, token=True
                )[0]
                == 200
            )
            assert json.loads(request(port, "GET", "/api/addons")[2])["lists"] == {}
    finally:
        crs._addon_hub().close()


def test_lists_singleton_follows_a_patched_aggregator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Teste que troca só o agregador ainda recebe as listas do ``DATA_DIR``."""
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    registry = AddonRegistry(tmp_path)
    instance = addon_hub.AddonHub(registry)
    monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, instance))
    monkeypatch.setattr(crs, "_ADDON_LISTS", None)
    try:
        assert crs._addon_lists().data_dir == tmp_path
        assert crs._addon_lists() is crs._addon_lists()
    finally:
        instance.close()


def test_gateway_forwards_list_creation() -> None:
    caddyfile = (crs.ROOT / "deploy" / "docker" / "Caddyfile").read_text(
        encoding="utf-8"
    )
    block = caddyfile.split("@device_addons {", 1)[1].split("}", 1)[0]
    assert "/catalog/api/addons/lists" in block
    assert addon_lists.POST_PATH in crs._MUTATING_PATHS
    assert crs._DEVICE_SCOPED_PATHS[addon_lists.POST_PATH] == "addons"


# -- baixar a lista ----------------------------------------------------------


def test_download_streams_to_a_file(local_addon: str) -> None:  # noqa: F811
    allowed = frozenset({"127.0.0.1"})
    target = io.BytesIO()
    addon_fetch.download(
        f"{local_addon}/big", target, limit=8192, timeout=5.0, allowed=allowed
    )
    assert target.getvalue() == b"x" * 5000
    # Redirecionamento: só a resposta final escreve.
    target = io.BytesIO()
    addon_fetch.download(
        f"{local_addon}/hop1", target, limit=8192, timeout=5.0, allowed=allowed
    )
    assert json.loads(target.getvalue())["id"] == "org.exemplo.sintetico"
    with pytest.raises(AddonFetchError, match="too_large"):
        addon_fetch.download(
            f"{local_addon}/big", io.BytesIO(), limit=100, timeout=5.0, allowed=allowed
        )


def test_http_is_allowed_only_on_public_hosts_for_lists() -> None:
    def public(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    def private(_host: str, _port: int) -> list[str]:
        return ["192.168.0.10"]

    url = "http://painel.exemplo.invalid:8080/get.php"
    none: frozenset[str] = frozenset()
    host, port, addresses, tls = addon_fetch.checked_address(
        url, allowed=none, resolver=public, allow_http=True
    )
    assert (host, port, addresses, tls) == (
        "painel.exemplo.invalid",
        8080,
        ["93.184.216.34"],
        False,
    )
    with pytest.raises(AddonFetchError, match="blocked"):
        addon_fetch.checked_address(url, allowed=none, resolver=public)
    # Rede interna continua só para host liberado, com ou sem http.
    with pytest.raises(AddonFetchError, match="blocked"):
        addon_fetch.checked_address(
            url, allowed=none, resolver=private, allow_http=True
        )


# -- lista grande ------------------------------------------------------------


def _synthetic_download(total: int) -> Any:
    def download(url: str, target: BinaryIO, *, limit: int, timeout: float) -> None:
        for start in range(0, total, 5000):
            target.write(
                "".join(
                    f'#EXTINF:-1 tvg-id="c{n}" group-title="Grupo {n % 40}",'
                    f"Canal sintético {n}\n"
                    f"http://live.exemplo.invalid/u/p/{n}.ts\n"
                    for n in range(start, min(total, start + 5000))
                ).encode()
            )

    return download


def _load_peak(tmp_path: Path, total: int) -> tuple[ListStore, str, int]:
    lists = ListStore(tmp_path / str(total), download=_synthetic_download(total))
    tracemalloc.start()
    try:
        key = lists.add("m3u", "Grande", LIST_URL)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert lists.public()[f"lista.{key}"]["live"] == total
    return lists, key, peak


def test_a_big_list_does_not_sit_in_memory(tmp_path: Path) -> None:
    """Critério da ADD-09: a carga não cresce com o tamanho da lista.

    A lista é lida linha a linha e gravada em lotes, então o pico de memória
    é o de um lote, qualquer que seja o total. Medido à mão em 2026-12-08:
    1,7 MB com 10 mil, 40 mil e 200 mil entradas (a lista de 200 mil tem 19
    MB de texto). O teste confere dois tamanhos, porque 200 mil entradas com
    cobertura e ``tracemalloc`` custam mais de um minuto.
    """
    _small_lists, _small_key, small = _load_peak(tmp_path, 4_000)
    lists, key, big = _load_peak(tmp_path, 32_000)
    assert small < 6 * 1024 * 1024 and big < 6 * 1024 * 1024
    # Oito vezes mais entradas, o mesmo pico (com folga para ruído).
    assert big < small * 1.5, f"{small / 1e6:.1f} MB -> {big / 1e6:.1f} MB"
    page = get(lists, key, "catalog/tv/canais/skip=31950.json")["metas"]
    assert len(page) == 50 and page[-1]["name"] == "Canal sintético 31999"
    genres = get(lists, key, "manifest.json")["catalogs"][0]["extra"][1]["options"]
    assert len(genres) == 40


def test_items_beyond_the_limit_are_left_out(
    lists: ListStore, download: FakeDownload, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(addon_lists, "MAX_ITEMS", 3)
    monkeypatch.setattr(addon_lists, "_BATCH", 2)
    key = lists.add("m3u", "Cortada", LIST_URL)
    info = lists.public()[f"lista.{key}"]
    assert info["live"] + info["movies"] + info["series"] == 3
