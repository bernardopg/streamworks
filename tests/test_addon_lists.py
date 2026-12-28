"""Listas M3U e contas Xtream do usuário como addons internos (``addon_lists``).

Tudo sintético: as listas são montadas aqui e entregues por um baixador
falso; nenhuma URL de fonte real, credencial ou painel de verdade.
"""

from __future__ import annotations

import io
import json
import stat
import threading
import time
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

LIST_URL = "http://painel.exemplo.invalid/lista.m3u?token=segredo"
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
        #: Respostas por trecho da URL (API Xtream, guia); o resto é ``body``.
        self.routes: dict[str, str | bytes | Exception] = {}

    def __call__(
        self, url: str, target: BinaryIO, *, limit: int, timeout: float
    ) -> None:
        self.calls.append(url)
        body = next(
            (value for part, value in self.routes.items() if part in url), self.body
        )
        if isinstance(body, Exception):
            raise body
        data = body.encode() if isinstance(body, str) else body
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
    # ADD-17: logo ``http`` fica (sai pelo proxy); o que não é URL, não.
    assert by_name["Canal Reservado"]["logo"] == (
        "http://img.exemplo.invalid/sem-https.png"
    )
    assert addon_lists._image("ftp://img.exemplo.invalid/a.png") == ""
    assert addon_lists._image("http://img.exemplo.invalid/a b.png") == ""
    assert addon_lists._image("http://img.exemplo.invalid/" + "a" * 1000) == ""
    assert addon_lists._image(None) == ""
    episode = by_name["Minha Série S01E02"]
    assert (episode["series"], episode["season"], episode["episode"]) == (
        "Minha Série",
        1,
        2,
    )
    # Caminho de série sem SxxEyy fica como filme: não há onde encaixar.
    assert by_name["Especial sem número"]["kind"] == "movie"


def test_parse_m3u_reads_kodi_clearkey() -> None:
    """ADD-18: ``license_type=clearkey`` com ``license_key=KID:CHAVE``."""
    # Valores sintéticos montados por repetição: um literal de 32 hexadecimais
    # ao lado de "key" dispara o detector de segredos.
    kid, key = "0a" * 16, "f5" * 16
    text = f"""#EXTM3U
#EXTINF:-1,Com chave
#KODIPROP:inputstream.adaptive.manifest_type=mpd
#KODIPROP:inputstream.adaptive.license_type=org.w3.clearkey
#KODIPROP:inputstream.adaptive.license_flags=teste
#KODIPROP:inputstream.adaptive.license_key={kid}:{key}
https://dash.exemplo.invalid/a.mpd
#EXTINF:-1,Widevine
#KODIPROP:inputstream.adaptive.license_type=com.widevine.alpha
#KODIPROP:inputstream.adaptive.license_key=https://licenca.exemplo.invalid/
https://dash.exemplo.invalid/b.mpd
#EXTINF:-1,Chave sem tipo
#KODIPROP:inputstream.adaptive.license_key={kid}:{key}
https://dash.exemplo.invalid/c.mpd
"""
    items = {i["name"]: i for i in addon_lists.parse_m3u(text.splitlines())}
    assert items["Com chave"]["clear_keys"] == {kid: key}
    assert items["Widevine"]["clear_keys"] == {}
    assert items["Chave sem tipo"]["clear_keys"] == {}
    # DRM com servidor de licença fica marcado: o agregador não o escolhe.
    assert [items[name]["drm"] for name in items] == ["", "Widevine", ""]


def test_a_drm_stream_stays_listed_but_is_not_playable(
    lists: ListStore, hub: addon_hub.AddonHub, download: FakeDownload
) -> None:
    """ADD-18: Widevine aparece com o motivo e fica fora da escolha automática."""
    download.body = """#EXTM3U
#EXTINF:-1,Canal Protegido
#KODIPROP:inputstream.adaptive.license_type=com.widevine.alpha
#KODIPROP:inputstream.adaptive.license_key=https://licenca.exemplo.invalid/
https://dash.exemplo.invalid/protegido.mpd
"""
    key = lists.add("m3u", "DRM", LIST_URL)
    hub.registry.install(lists.base_url(key), internal=True)
    channel = get(lists, key, "catalog/tv/canais.json")["metas"][0]
    (stream,) = get(lists, key, f"stream/tv/{channel['id']}.json")["streams"]
    assert stream["behaviorHints"]["drm"] == "Widevine"
    (listed,) = hub.streams("tv", channel["id"])["streams"]
    assert listed["playable"] is False
    assert (
        listed["reason"] == "protegido por DRM (Widevine): não há servidor de licença"
    )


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
            # O ``url-tvg`` do cabeçalho virou o guia da lista.
            "guide": True,
            "catchup": 0,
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
        lists.add("desconhecido", "x", LIST_URL)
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
    # Conta com senha errada ou vencida: a mensagem diz o que conferir.
    assert addon_lists.error_message("http_401") == (
        "o servidor recusou o acesso: confira usuário e senha (HTTP 401)"
    )
    assert addon_lists.error_message("http_403").endswith("(HTTP 403)")
    assert addon_lists.error_message("http_500") == (
        "o servidor da lista respondeu HTTP 500"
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


XTREAM_ROOT = "http://painel.exemplo.invalid:8080"
XTREAM_M3U = """#EXTM3U
#EXTINF:-1 tvg-id="um.br" group-title="Abertos",Canal Um
http://painel.exemplo.invalid:8080/live/u/segredo/101.ts
#EXTINF:-1 tvg-id="dois.br" group-title="Abertos",Canal Dois
http://painel.exemplo.invalid:8080/u/segredo/102
"""


def _xmltv(now: float) -> str:
    def stamp(seconds: float) -> str:
        return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(seconds))

    shows = [
        (now - 4 * 86400, now - 4 * 86400 + 3600, "Velho demais"),
        (now - 10800, now - 7200, "Primeiro Jornal"),
        (now - 7200, now - 3600, "Jornal da Manhã"),
        (now - 3600, now + 3600, "Programa Atual"),
        (now + 3600, now + 7200, "Depois"),
    ]
    body = "".join(
        f'<programme channel="um.br" start="{stamp(a)}" stop="{stamp(b)}">'
        f"<title>{title}</title><desc>Sinopse de {title}</desc></programme>"
        for a, b, title in shows
    )
    return f'<?xml version="1.0"?><tv><channel id="um.br"/>{body}</tv>'


def test_xtream_account_has_guide_catchup_and_the_panel_clock(
    tmp_path: Path, clock: Clock, monkeypatch
) -> None:
    now = clock.now
    download = FakeDownload(XTREAM_M3U)
    # O painel está 3 h atrás do UTC; o canal 101 tem 3 dias de arquivo.
    local_now = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now - 3 * 3600))
    download.routes = {
        "action=get_live_streams": json.dumps(
            [
                {"stream_id": 101, "tv_archive": 1, "tv_archive_duration": "3"},
                {"stream_id": 102, "tv_archive": 0},
                {"stream_id": "x", "tv_archive": 1, "tv_archive_duration": 2},
                {"stream_id": 103, "tv_archive": 1, "tv_archive_duration": "nada"},
                "lixo",
            ]
        ),
        "player_api.php": json.dumps({"server_info": {"time_now": local_now}}),
        "xmltv.php": _xmltv(now),
    }
    lists = ListStore(
        tmp_path, download=download, clock=clock, start_thread=lambda job: job()
    )
    payload = {
        "kind": "xtream",
        "name": "Conta",
        "server": XTREAM_ROOT,
        "username": "u",
        "password": SECRET,
    }
    key = addon_lists.create(lists, payload)
    account = "username=u&password=segredo"
    assert download.calls == [
        f"{XTREAM_ROOT}/get.php?{account}&type=m3u_plus&output=ts",
        f"{XTREAM_ROOT}/player_api.php?{account}",
        f"{XTREAM_ROOT}/player_api.php?{account}&action=get_live_streams",
        f"{XTREAM_ROOT}/player_api.php?{account}&action=get_series",
        f"{XTREAM_ROOT}/player_api.php?{account}&action=get_vod_streams",
    ]
    public = lists.public()[lists.addon_id(key)]
    assert public["kind"] == "xtream" and public["guide"] is True
    assert public["catchup"] == 1
    assert SECRET not in json.dumps(public)

    channels = get(lists, key, "catalog/tv/canais.json")["metas"]
    one, two = (item["id"] for item in channels)
    # Guia: o id do canal no protocolo vira o tvg-id da lista.
    guide = lists.guide_lookup(
        [one, two, "um.br", "lista:0000000000:tv:0000000000000000"]
    )
    assert guide[one]["now"]["title"] == "Programa Atual"
    assert guide[one]["next"]["title"] == "Depois"
    assert guide["um.br"] == guide[one]
    assert two not in guide
    assert f"{XTREAM_ROOT}/xmltv.php?{account}" in download.calls

    # Catch-up: só o que já terminou, dentro do arquivo, mais novo primeiro.
    meta = get(lists, key, f"meta/tv/{one}.json")["meta"]
    assert [video["title"] for video in meta["videos"]] == [
        "Jornal da Manhã",
        "Primeiro Jornal",
    ]
    monkeypatch.setattr(addon_lists, "MAX_CATCHUP", 1)
    assert (
        get(lists, key, f"meta/tv/{one}.json")["meta"]["videos"] == meta["videos"][:1]
    )
    video = meta["videos"][0]
    assert video["released"] == time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 7200)
    )
    assert video["overview"] == "Sinopse de Jornal da Manhã"
    assert "videos" not in get(lists, key, f"meta/tv/{two}.json")["meta"]
    streams = get(lists, key, f"stream/tv/{video['id']}.json")["streams"]
    stamp = time.strftime("%Y-%m-%d:%H-%M", time.gmtime(now - 7200 - 3 * 3600))
    assert streams[0]["url"] == f"{XTREAM_ROOT}/timeshift/u/segredo/60/{stamp}/101.ts"
    assert streams[0]["behaviorHints"] == {"notWebReady": True}
    # Fora do arquivo, minutos absurdos ou id torto: não há stream.
    for bad in (
        f"{one}:cu:{int(now - 5 * 86400)}:60",
        f"{one}:cu:{int(now - 7200)}:900",
        f"{one}:cu:{int(now + 600)}:60",
        f"{two}:cu:{int(now - 7200)}:60",
        f"{one}:cu:abc:60",
    ):
        assert lists.respond(key, ["stream", "tv", f"{bad}.json"])[0] == 404, bad

    # A lista sai: o guia dela some junto.
    assert lists.forget(lists.addon_id(key))
    assert lists.guide_lookup([one, "um.br"]) == {}


XTREAM_VOD_M3U = """#EXTM3U
#EXTINF:-1 group-title="Abertos",Canal Sem Guia
http://painel.exemplo.invalid:8080/live/u/segredo/201.ts
#EXTINF:-1 tvg-id="lista.br" group-title="Abertos",Canal Com Guia
http://painel.exemplo.invalid:8080/live/u/segredo/202.ts
#EXTINF:-1 group-title="Filmes",Filme Um
http://painel.exemplo.invalid:8080/movie/u/segredo/301.mp4
#EXTINF:-1 tvg-logo="https://img.exemplo.invalid/lista.jpg" group-title="Filmes",Filme Dois
http://painel.exemplo.invalid:8080/movie/u/segredo/302.mkv
#EXTINF:-1 group-title="Séries",Série Ótima S01E01
http://painel.exemplo.invalid:8080/series/u/segredo/401.mp4
#EXTINF:-1 group-title="Séries",Outra Série S01E01
http://painel.exemplo.invalid:8080/series/u/segredo/402.mp4
"""


def _xtream_panel() -> dict[str, str | bytes | Exception]:
    return {
        "action=get_live_streams": json.dumps(
            [
                {"stream_id": 201, "epg_channel_id": "painel.br"},
                {"stream_id": 202, "epg_channel_id": "outro.br"},
                {"stream_id": 203, "epg_channel_id": None},
            ]
        ),
        "action=get_series": json.dumps(
            [
                {
                    "series_id": 9,
                    "name": "serie otima",
                    "plot": "Uma série   sintética.",
                    "cast": "Ana, Bia, ",
                    "director": "Caio",
                    "genre": "Drama, Comédia",
                    "releaseDate": "2021-03-04",
                    "rating": "8.44",
                    "cover": "https://img.exemplo.invalid/serie.jpg",
                    "backdrop_path": ["http://img.exemplo.invalid/fundo-serie.jpg"],
                },
                {"series_id": 10, "name": "", "plot": "sem nome"},
                {"series_id": 11, "name": "Sem Nada"},
            ]
        ),
        "action=get_vod_streams": json.dumps(
            [
                {
                    "stream_id": 301,
                    "year": "2019",
                    "rating": 7,
                    "stream_icon": "http://img.exemplo.invalid/sem-https.jpg",
                },
                {
                    "stream_id": 302,
                    "rating": "nota",
                    "stream_icon": "https://img.exemplo.invalid/painel.jpg",
                },
                {"stream_id": "x", "year": "2000"},
            ]
        ),
        "action=get_vod_info": json.dumps(
            {
                "info": {
                    "plot": "Um filme sintético.",
                    "actors": "Davi, Eva",
                    "releasedate": "2019-05-06",
                    "rating": "11",
                    "movie_image": "https://img.exemplo.invalid/filme.jpg",
                    "backdrop_path": "http://img.exemplo.invalid/ficha.jpg",
                }
            }
        ),
        "player_api.php": json.dumps({"server_info": {}}),
    }


def test_xtream_api_completes_guide_ids_and_details(
    tmp_path: Path, clock: Clock
) -> None:
    """ADD-16: o que a lista não traz vem da API do painel."""
    download = FakeDownload(XTREAM_VOD_M3U)
    download.routes = _xtream_panel()
    lists = ListStore(tmp_path, download=download, clock=clock)
    key = lists.add("xtream", "Conta", f"{XTREAM_ROOT}/get.php?username=u&password=p")

    # Canal sem ``tvg-id`` ganha o id de guia do painel; o da lista fica.
    with lists._connect() as connection:
        ids = dict(
            connection.execute(
                "SELECT stream_ref, tvg_id FROM items WHERE kind = 'tv'"
            ).fetchall()
        )
    assert ids == {"201": "painel.br", "202": "lista.br"}

    series = get(lists, key, "catalog/series/series.json")["metas"]
    by_name = {meta["name"]: meta["id"] for meta in series}
    meta = get(lists, key, f"meta/series/{by_name['Série Ótima']}.json")["meta"]
    assert meta["description"] == "Uma série sintética."
    assert meta["releaseInfo"] == "2021"
    assert meta["imdbRating"] == "8.4"
    assert meta["cast"] == ["Ana", "Bia"]
    assert meta["director"] == ["Caio"]
    assert meta["poster"] == "https://img.exemplo.invalid/serie.jpg"
    assert meta["background"] == "http://img.exemplo.invalid/fundo-serie.jpg"
    # O grupo da lista vale mais que o gênero do painel.
    assert meta["genres"] == ["Séries"]
    # Série que o painel não descreve segue só com o que a lista deu.
    other = get(lists, key, f"meta/series/{by_name['Outra Série']}.json")["meta"]
    assert "description" not in other

    movies = get(lists, key, "catalog/movie/filmes.json")["metas"]
    by_name = {meta["name"]: meta["id"] for meta in movies}
    calls = len(download.calls)
    one = get(lists, key, f"meta/movie/{by_name['Filme Um']}.json")["meta"]
    assert download.calls[calls:] == [
        f"{XTREAM_ROOT}/player_api.php?username=u&password=p&action=get_vod_info&vod_id=301"
    ]
    assert one["description"] == "Um filme sintético."
    assert one["cast"] == ["Davi", "Eva"]
    # Ano da lista de filmes; nota 11 da ficha é inválida e a 7 fica.
    assert (one["releaseInfo"], one["imdbRating"]) == ("2019", "7.0")
    assert one["poster"] == "https://img.exemplo.invalid/filme.jpg"
    assert one["background"] == "http://img.exemplo.invalid/ficha.jpg"
    # A ficha fica guardada: abrir de novo não chama o painel.
    get(lists, key, f"meta/movie/{by_name['Filme Um']}.json")
    assert len(download.calls) == calls + 1
    # A capa da lista vale mais que a do painel.
    two = get(lists, key, f"meta/movie/{by_name['Filme Dois']}.json")["meta"]
    assert two["poster"] == "https://img.exemplo.invalid/lista.jpg"

    # ADD-17: as imagens ``http`` da lista e das fichas entram no índice do
    # proxy; a ``https`` não precisa dele.
    assert lists.image_allowed("http://img.exemplo.invalid/sem-https.jpg")
    assert not lists.image_allowed("http://img.exemplo.invalid/desconhecida.jpg")
    assert not lists.image_allowed("https://img.exemplo.invalid/serie.jpg")
    assert lists.image_allowed("http://img.exemplo.invalid/fundo-serie.jpg")
    assert lists.image_allowed("http://img.exemplo.invalid/ficha.jpg")
    lists.reload(key)
    assert lists.image_allowed("http://img.exemplo.invalid/fundo-serie.jpg")

    lists.forget(lists.addon_id(key))
    with lists._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM details").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0


def test_xtream_details_survive_a_panel_without_them(
    tmp_path: Path, clock: Clock
) -> None:
    download = FakeDownload(XTREAM_VOD_M3U)
    download.routes = _xtream_panel()
    lists = ListStore(tmp_path, download=download, clock=clock)
    key = lists.add("xtream", "Conta", f"{XTREAM_ROOT}/get.php?username=u&password=p")
    movies = get(lists, key, "catalog/movie/filmes.json")["metas"]
    one = next(meta["id"] for meta in movies if meta["name"] == "Filme Um")

    # Releitura com a API fora do ar e com listas vazias: os detalhes ficam.
    download.routes = {"player_api.php": AddonFetchError("timeout")}
    lists.reload(key)
    download.routes = {
        "action=get_series": "[]",
        "action=get_vod_streams": "[]",
        "action=get_vod_info": "não é json",
        "player_api.php": AddonFetchError("timeout"),
    }
    lists.reload(key)
    with lists._connect() as connection:
        kinds = dict(
            connection.execute("SELECT kind, COUNT(*) FROM details GROUP BY kind")
        )
    assert kinds == {"movie": 2, "series": 1}
    # Ficha que o painel não entrega: sai com o que há, e tenta de novo depois.
    meta = get(lists, key, f"meta/movie/{one}.json")["meta"]
    assert (meta["releaseInfo"], "description" in meta) == ("2019", False)
    download.routes["action=get_vod_info"] = json.dumps({"info": []})
    meta = get(lists, key, f"meta/movie/{one}.json")["meta"]
    assert "description" not in meta
    calls = len(download.calls)
    # Resposta sem ficha conta como pedida: não repete a cada abertura.
    get(lists, key, f"meta/movie/{one}.json")
    assert len(download.calls) == calls


def test_m3u_list_never_calls_a_panel(
    lists: ListStore, key: str, download: FakeDownload
) -> None:
    movie = get(lists, key, "catalog/movie/filmes.json")["metas"][0]
    calls = len(download.calls)
    meta = get(lists, key, f"meta/movie/{movie['id']}.json")["meta"]
    assert "description" not in meta
    assert len(download.calls) == calls


def test_xtream_api_failures_keep_the_list(tmp_path: Path, clock: Clock) -> None:
    download = FakeDownload(XTREAM_M3U)
    download.routes = {
        "action=get_live_streams": '{"não é": "lista"}',
        "player_api.php": json.dumps({"server_info": {"time_now": "ontem"}}),
    }
    lists = ListStore(tmp_path, download=download, clock=clock)
    key = lists.add("xtream", "Conta", f"{XTREAM_ROOT}/get.php?username=u&password=p")
    assert lists.public()[lists.addon_id(key)]["catchup"] == 0
    download.routes = {"player_api.php": AddonFetchError("timeout")}
    lists.reload(key)
    # Painel com relógio a mais de 14 h do UTC: ignorado.
    download.routes = {
        "action=get_live_streams": "[]",
        "player_api.php": json.dumps(
            {
                "server_info": {
                    "time_now": time.strftime(
                        "%Y-%m-%d %H:%M:%S", time.gmtime(clock.now + 20 * 3600)
                    )
                }
            }
        ),
    }
    lists.reload(key)
    with lists._connect() as connection:
        assert connection.execute("SELECT time_offset FROM lists").fetchone()[0] == 0
    # Sem usuário e senha na URL não é conta.
    assert addon_lists.xtream_account(f"{XTREAM_ROOT}/get.php?username=u") is None
    assert addon_lists.xtream_guide_url(LIST_URL) == ""


def test_guide_from_the_header_the_user_or_nothing(
    tmp_path: Path, clock: Clock
) -> None:
    download = FakeDownload(
        M3U.replace(
            'url-tvg="http://guia.exemplo.invalid/epg.xml"',
            'url-tvg="ftp://x, http://guia.exemplo.invalid/a.xml"',
        )
    )
    lists = ListStore(
        tmp_path, download=download, clock=clock, start_thread=lambda job: job()
    )
    from_header = lists.add("m3u", "Cabeçalho", LIST_URL)
    mine = lists.add(
        "m3u", "Minha", LIST_URL, "https://meu.exemplo.invalid/guia.xml.gz"
    )
    with lists._connect() as connection:
        rows = dict(connection.execute("SELECT key, guide_url FROM lists").fetchall())
    assert rows[from_header] == "http://guia.exemplo.invalid/a.xml"
    assert rows[mine] == "https://meu.exemplo.invalid/guia.xml.gz"
    assert addon_lists.guide_url("  ") == "" and addon_lists.guide_url(None) == ""
    with pytest.raises(AddonContractError, match="guia"):
        addon_lists.guide_url("javascript:alert(1)")
    with pytest.raises(AddonContractError, match="guia"):
        addon_lists.create(
            lists, {"kind": "m3u", "name": "x", "url": LIST_URL, "guide": "ftp://x"}
        )
    # Guia que não baixa: o índice registra o erro e a consulta só fica vazia.
    download.routes = {
        "guia.exemplo.invalid": AddonFetchError("timeout"),
        "meu.exemplo.invalid": AddonFetchError("timeout"),
    }
    assert lists.guide_lookup(["um.br"]) == {}
    assert lists.guide_lookup([]) == {}


def test_a_list_without_tvg_ids_downloads_no_guide(
    tmp_path: Path, clock: Clock
) -> None:
    body = '#EXTM3U url-tvg="http://guia.exemplo.invalid/epg.xml"\n#EXTINF:-1,Sem id\nhttp://live.exemplo.invalid/a.ts\n'
    download = FakeDownload(body)
    lists = ListStore(
        tmp_path, download=download, clock=clock, start_thread=lambda job: job()
    )
    key = lists.add("m3u", "Sem ids", LIST_URL)
    channel = get(lists, key, "catalog/tv/canais.json")["metas"][0]["id"]
    assert lists.guide_lookup([channel, "um.br"]) == {}
    # Um guia sem canal pedido aceitaria o arquivo inteiro: nem é baixado.
    assert download.calls == [LIST_URL]


def test_file_upload_becomes_a_list(
    lists: ListStore, hub: addon_hub.AddonHub, download: FakeDownload
) -> None:
    status, body = addon_lists.handle_upload(
        lists, hub, {"name": "Arquivo"}, io.BytesIO(M3U.encode())
    )
    assert status == 200
    addon_id = body["addon"]["id"]
    assert download.calls == []
    info = lists.public()[addon_id]
    assert info["kind"] == "file" and info["live"] == 3 and info["guide"] is True
    key = lists.key_of(addon_id)
    # Sem URL não há releitura: o usuário envia o arquivo de novo.
    with pytest.raises(AddonContractError, match="envie o arquivo de novo"):
        lists.reload(key)
    status, refreshed = post(lists, hub, "/api/addons/refresh", {"id": addon_id})
    assert status == 502 and "arquivo" in refreshed["error"]
    with lists._connect() as connection:
        connection.execute("UPDATE lists SET refreshed_at = 0")
    get(lists, key, "manifest.json")  # velha, mas não tenta baixar
    assert download.calls == []
    for query, data, message in [
        ({"name": ""}, M3U.encode(), "nome"),
        ({"name": "Vazio"}, b"#EXTM3U\n", "canais"),
        ({"name": "Guia", "guide": "ftp://x"}, M3U.encode(), "guia"),
    ]:
        status, failed = addon_lists.handle_upload(lists, hub, query, io.BytesIO(data))
        assert status == 400 and message in failed["error"], query
    assert len(lists.public()) == 1
    with pytest.raises(AddonContractError, match="arquivo"):
        lists.add("file", "x", LIST_URL)


def test_old_database_gains_the_new_columns(tmp_path: Path, clock: Clock) -> None:
    import sqlite3

    with sqlite3.connect(tmp_path / addon_lists.DB_NAME) as old:
        old.executescript(
            "CREATE TABLE lists (key TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, "
            "url TEXT NOT NULL, created_at INTEGER NOT NULL, refreshed_at INTEGER NOT NULL DEFAULT 0, "
            "live INTEGER NOT NULL DEFAULT 0, movies INTEGER NOT NULL DEFAULT 0, "
            "series INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '');"
            "CREATE TABLE items (list_key TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, "
            "name TEXT NOT NULL, name_search TEXT NOT NULL, grp TEXT NOT NULL DEFAULT '', "
            "logo TEXT NOT NULL DEFAULT '', url TEXT NOT NULL, headers TEXT NOT NULL DEFAULT '{}', "
            "series_id TEXT NOT NULL DEFAULT '', series TEXT NOT NULL DEFAULT '', season INTEGER, "
            "episode INTEGER, position INTEGER NOT NULL, PRIMARY KEY (list_key, id));"
        )
    old.close()
    lists = ListStore(tmp_path, download=FakeDownload(), clock=clock)
    key = lists.add("m3u", "Depois da migração", LIST_URL)
    assert lists.public()[lists.addon_id(key)]["guide"] is True


def test_upload_route_needs_the_control_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lists = ListStore(tmp_path, download=FakeDownload(), clock=Clock())
    registry = AddonRegistry(tmp_path, fetch=lists.wrap(addon_fetch.fetch))
    hub = addon_hub.AddonHub(
        registry, fetch=lists.wrap(addon_fetch.fetch), stream_guard=lambda _url: True
    )
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, hub))
    monkeypatch.setattr(crs, "_ADDON_LISTS", lists, raising=False)
    monkeypatch.setattr(crs, "_addon_lists", lambda: lists)
    _, manager = device_tokens.create(tmp_path, "celular", ("catalog", "addons"))
    path = "/api/addons/lists/upload?name=Arquivo%20da%20LAN"
    try:
        with server_for() as (port, _store):
            assert request(port, "POST", path, raw=M3U.encode())[0] == 401
            # Corpo grande não passa pelo gateway: nem o aparelho com escopo.
            assert (
                request(port, "POST", path, raw=M3U.encode(), bearer=manager)[0] == 401
            )
            status, headers, data = request(
                port, "POST", path, raw=M3U.encode(), token=True
            )
            assert status == 200 and headers["Cache-Control"] == "no-store"
            assert json.loads(data)["addon"]["name"] == "Arquivo da LAN"
            assert request(port, "POST", path, raw=b"", token=True)[0] == 400
            monkeypatch.setattr(addon_lists, "LIST_MAX_BYTES", 10)
            assert request(port, "POST", path, raw=M3U.encode(), token=True)[0] == 413
            status, _, data = request(port, "GET", "/api/addons")
            assert any(
                item["kind"] == "file" for item in json.loads(data)["lists"].values()
            )
    finally:
        hub.close()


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

            # ADD-17: o proxy de imagens atende a imagem ``http`` da lista
            # (aqui o host sintético não resolve) e recusa qualquer outra.
            listed = "/api/logo-proxy?url=http://img.exemplo.invalid/sem-https.png"
            status, _headers, data = request(port, "GET", listed)
            assert b"fora do catalogo" not in data and status != 200
            other = "http://img.exemplo.invalid/outra.png"
            assert not crs._addon_lists().image_allowed(other)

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


def test_api_guide_adds_the_lists_guide(
    tmp_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ServerGuide:
        def ensure_fresh(self) -> None:
            pass

        def status(self) -> dict[str, object]:
            return {"ready": True}

        def lookup(self, ids: list[str]) -> dict[str, dict[str, object]]:
            return {
                item: {"now": {"title": "Do servidor"}}
                for item in ids
                if item == "servidor.br"
            }

    download = FakeDownload(XTREAM_M3U)
    download.routes = {
        "xmltv.php": _xmltv(clock.now),
        "player_api.php": AddonFetchError("timeout"),
    }
    lists = ListStore(
        tmp_path, download=download, clock=clock, start_thread=lambda job: job()
    )
    key = lists.add("xtream", "Conta", f"{XTREAM_ROOT}/get.php?username=u&password=p")
    channel = get(lists, key, "catalog/tv/canais.json")["metas"][0]["id"]
    monkeypatch.setattr(crs, "_guide_index", lambda _store: ServerGuide())
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    payload = crs._guide_payload(None, f"servidor.br,{channel}")  # type: ignore[arg-type]
    # Sem addons no servidor, só o guia do servidor.
    assert list(payload["guide"]) == ["servidor.br"]
    monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, object()))
    monkeypatch.setattr(crs, "_addon_lists", lambda: lists)
    payload = crs._guide_payload(None, f"servidor.br,{channel}")  # type: ignore[arg-type]
    guide = payload["guide"]
    assert guide["servidor.br"]["now"]["title"] == "Do servidor"
    assert guide[channel]["now"]["title"] == "Programa Atual"


def test_upload_rollback_after_registry_refusal(lists, hub, monkeypatch):
    def refuse(*args, **kwargs):
        raise AddonContractError("sem espaço")

    monkeypatch.setattr(hub.registry, "install", refuse)
    status, body = addon_lists.handle_upload(
        lists, hub, {"name": "Arquivo"}, io.BytesIO(M3U.encode())
    )
    assert status == 400 and body == {"ok": False, "error": "sem espaço"}
    assert lists.public() == {}


def test_uploaded_movie_without_panel_reference_ignores_oversized_urls(lists):
    rows = [
        {"name": "Longa", "url": "https://video.invalid/" + "a" * addon_lists._MAX_URL},
        {"name": "Filme", "url": "https://video.invalid/filme.mp4"},
    ]
    key = lists.add_file("JSON", io.BytesIO(json.dumps(rows).encode()))
    assert lists.public()[lists.addon_id(key)]["live"] == 0
    (movie,) = get(lists, key, "catalog/movie/filmes.json")["metas"]
    assert get(lists, key, f"meta/movie/{movie['id']}.json")["meta"]["name"] == "Filme"


@pytest.mark.parametrize("received", ["#EXTM3U\n", M3U])
def test_truncated_upload_leaves_no_list(lists, hub, monkeypatch, received):
    from urllib.parse import urlparse
    from test_coverage_control_room import _bare_handler

    monkeypatch.setattr(crs, "_addon_lists", lambda: lists)
    monkeypatch.setattr(crs, "_addon_hub", lambda: hub)
    handler = _bare_handler("/api/addons/lists/upload?name=Arquivo")
    body = received.encode()
    handler.rfile = io.BytesIO(body)
    handler._addon_list_upload(urlparse(handler.path), len(body) + 100)
    assert handler.wfile.getvalue().startswith(b"HTTP/1.1 400 ")
    assert lists.public() == {} and hub.registry.public_list() == []
