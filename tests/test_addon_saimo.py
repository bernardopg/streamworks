"""Conversor das listas do Saimo (``addon_saimo``) e o tipo ``saimo`` das listas.

Tudo sintético: os arquivos são montados aqui e entregues por um baixador
falso; nenhum endereço, base ou credencial de verdade.
"""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import Any, BinaryIO

import addon_lists
import addon_saimo
import pytest
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from addon_lists import ListStore

BASE = "https://lista.exemplo.invalid/"
KID = "00112233445566778899aabbccddeeff"
KEY = "ffeeddccbbaa99887766554433221100"

CHANNELS = """﻿# LISTA DE CANAIS
# linhas com # e em branco são ignoradas

canal: Canal Um
qualidade: SD
categoria: Notícias
logo: https://img.exemplo.net/um.png

fonte: https://live.exemplo.net/um/index.m3u8
qualidade: FHD
atributo-desconhecido: ignorado
fonte: https://reserva.exemplo.net/um.m3u8
qualidade: hd
nome: Reserva
referer: https://site.exemplo.net/
agente: Player/2
fonte: https://live.exemplo.net/um/index.m3u8
fonte: https://dash.exemplo.net/um.mpd
chave: 00112233445566778899aabbccddeeff:ffeeddccbbaa99887766554433221100

canal: Canal Só DASH
fonte: https://dash.exemplo.net/dois.mpd
chave: 00:11

canal: Canal Desligado
fonte: http://desativado.invalid/tres.m3u8
fonte: rtmp://live.exemplo.net/tres
linha sem dois pontos

canal: Canal Dois
logo: http://img.exemplo.net/sem-https.png
fonte: http://live.exemplo.net/dois.ts
"""

RADIOS = """# nome|endereço|logo
Rádio Um|https://radio.exemplo.net/um|https://img.exemplo.net/radio.png
Rádio Dois|http://radio.exemplo.net/dois
Sem endereço
Rádio Morta|http://desativado.invalid/tres|
|https://radio.exemplo.net/sem-nome|
"""

INDEX = """base: 0 http://desativado.invalid/vod.exemplo.net/movie/u/p/
base: 1 http://vod.exemplo.net/movie/u/p/
base: 3 https://vod.exemplo.net/series/u/p/
base: x lixo
base: 999 http://fora.exemplo.net/
#\t1\t0\t0
A\t2\t1\t0
A\t2\t1\t0
linha qualquer
"""

MOVIES_A = """Aventura (2020)\tleg=1:10\tdub=1:11,0:12,https://outro.exemplo.net/filme.mkv
Animado\tdub=1:20.mkv
Só desligado\tdub=0:30
\tdub=1:40
Sem fonte
Fora da faixa\tdub=7:50,x:51,1:
"""

MOVIES_HASH = "9 Vidas\tdub=1:60\n"

SERIES_A = """Alfa\t2021\t0\t3
Alfa Dois\t\t0\t1
Sem pedaço\t\tx\t1
curta
"""

EPISODES_A0 = """1\t1\tdub\t3:fora-de-serie/1/1
@Alfa\t2021
1\t1\tdub\t3:100/1/1,https://outro.exemplo.net/alfa-1.mp4
1\t1\tleg\t3:100/1/1-leg
1\t2\tdub\t3:100/1/2
x\t3\tdub\t3:100/1/3
1\t4\tdub
1\t5\tdub\t0:desligado
1000\t1\tdub\t3:100/1000/1
@Alfa Dois
2\t7\toutra\t3:200/2/7
"""

CATEGORIES = """# tipo\ttítulo\tcategorias
f\tAnimado\tnada,kids
s\tAlfa\tanime
x\tOutro\tkids
f\tAventura (2020)\tdesconhecida
"""

FILES = {
    "canais.txt": CHANNELS,
    "radios.txt": RADIOS,
    "indice.txt": INDEX,
    "categorias.txt": CATEGORIES,
    "filmes-A.txt": MOVIES_A,
    "filmes-%23.txt": MOVIES_HASH,
    "series-A.txt": SERIES_A,
    "series-A-0.txt": EPISODES_A0,
}


def reader(files: dict[str, str]) -> addon_saimo.Reader:
    return lambda name: files[name].splitlines() if name in files else None


class SaimoDownload:
    """Entrega os arquivos de ``BASE`` pelo nome; o que falta responde 404."""

    def __init__(self, files: dict[str, str | Exception]) -> None:
        self.files = files
        self.calls: list[str] = []

    def __call__(
        self, url: str, target: BinaryIO, *, limit: int, timeout: float
    ) -> None:
        self.calls.append(url)
        assert url.startswith(BASE)
        body = self.files.get(url[len(BASE) :], AddonFetchError("http_404"))
        if isinstance(body, Exception):
            raise body
        target.write(body.encode())


def get(lists: ListStore, key: str, path: str) -> dict[str, Any]:
    status, body = lists.respond(key, path.split("/"))
    assert status == 200, body
    return body


# -- canais e rádios ---------------------------------------------------------


def test_channels_become_one_item_with_alternatives() -> None:
    items = list(addon_saimo.parse_channels(CHANNELS.splitlines()))
    # Só DASH com chave e só fonte desligada/não http: o canal não entra.
    assert [item["name"] for item in items] == ["Canal Um", "Canal Dois"]
    one = items[0]
    assert one["kind"] == "tv"
    assert one["grp"] == "Notícias"
    assert one["logo"] == "https://img.exemplo.net/um.png"
    assert one["url"] == "https://live.exemplo.net/um/index.m3u8"
    assert one["label"] == "Full HD"
    assert one["headers"] == {}
    # A fonte repetida fica de fora; a reserva leva o nome dela (não a
    # qualidade) e os cabeçalhos que vieram logo abaixo; a DASH leva a chave
    # ClearKey (ADD-18).
    assert one["alts"] == [
        {
            "url": "https://reserva.exemplo.net/um.m3u8",
            "label": "Reserva",
            "headers": {
                "Referer": "https://site.exemplo.net/",
                "User-Agent": "Player/2",
            },
        },
        {
            "url": "https://dash.exemplo.net/um.mpd",
            "label": "",
            "headers": {},
            "clear_keys": {
                "00112233445566778899aabbccddeeff": "ffeeddccbbaa99887766554433221100"
            },
        },
    ]
    assert one["clear_keys"] == {}
    two = items[1]
    # Logo ``http`` fica: a tela pede pelo proxy de imagens (ADD-17).
    assert two["logo"] == "http://img.exemplo.net/sem-https.png"
    assert (two["grp"], two["label"], two["alts"]) == ("", "", [])
    assert two["id"] != one["id"]


def test_a_channel_whose_first_source_is_clearkey_keeps_the_key(tmp_path: Path) -> None:
    """ADD-18: a chave da primeira fonte vai na linha do item, não nas alternativas."""
    text = (
        "canal: Só DASH\n"
        "fonte: https://dash.exemplo.net/a.mpd\n"
        "chave: %s:%s\n"
        "canal: Chave ruim\n"
        "fonte: https://dash.exemplo.net/b.mpd\n"
        "chave: %s:curta\n"
    )
    (item,) = addon_saimo.parse_channels((text % (KID.upper(), KEY, KID)).splitlines())
    assert item["name"] == "Só DASH"
    assert item["clear_keys"] == {KID: KEY}
    lists = ListStore(
        tmp_path, download=SaimoDownload({"canais.txt": text % (KID, KEY, KID)})
    )
    key = lists.add("saimo", "Saimo", BASE)
    channel = get(lists, key, "catalog/tv/canais.json")["metas"][0]
    (stream,) = get(lists, key, f"stream/tv/{channel['id']}.json")["streams"]
    assert stream["behaviorHints"]["clearKeys"] == {KID: KEY}


def test_radios_are_channels_in_their_own_group() -> None:
    items = list(addon_saimo.parse_radios(RADIOS.splitlines()))
    assert [(item["name"], item["grp"], item["logo"]) for item in items] == [
        ("Rádio Um", "Rádios", "https://img.exemplo.net/radio.png"),
        ("Rádio Dois", "Rádios", ""),
    ]
    assert items[1]["url"] == "http://radio.exemplo.net/dois"


def test_the_channels_file_is_recognised_by_its_first_line() -> None:
    assert addon_saimo.looks_like_channels(CHANNELS.splitlines())
    assert not addon_saimo.looks_like_channels(["#EXTM3U", "#EXTINF:-1,Um", "http://x"])
    assert not addon_saimo.looks_like_channels(["# só comentário", ""])


@pytest.mark.parametrize(
    "url",
    [
        "ftp://live.exemplo.net/um",
        "http://live.exemplo.net/com espaço",
        "http://" + "a" * 2100,
        "http://[::1",
        "http:///sem-host",
        "http://invalid/um",
    ],
)
def test_unplayable_addresses_are_dropped(url: str) -> None:
    assert list(addon_saimo.parse_channels(["canal: Um", f"fonte: {url}"])) == []


# -- acervo ------------------------------------------------------------------


def test_index_lists_bases_and_letters() -> None:
    bases, letters = addon_saimo.parse_index(INDEX.splitlines())
    assert bases == [
        "http://desativado.invalid/vod.exemplo.net/movie/u/p/",
        "http://vod.exemplo.net/movie/u/p/",
        "",
        "https://vod.exemplo.net/series/u/p/",
    ]
    assert letters == ["#", "A"]


def test_movies_expand_bases_and_order_versions() -> None:
    bases, _ = addon_saimo.parse_index(INDEX.splitlines())
    groups = addon_saimo.parse_categories(CATEGORIES.splitlines())
    assert groups == {("f", "Animado"): "Infantil", ("s", "Alfa"): "Anime"}
    items = list(addon_saimo.parse_movies(MOVIES_A.splitlines(), bases, groups))
    assert [item["name"] for item in items] == ["Aventura (2020)", "Animado"]
    first = items[0]
    # Dublado antes de legendado; a base 0 está desligada.
    assert (first["kind"], first["url"], first["label"]) == (
        "movie",
        "http://vod.exemplo.net/movie/u/p/11.mp4",
        "Dublado",
    )
    assert [(alt["url"], alt["label"]) for alt in first["alts"]] == [
        ("https://outro.exemplo.net/filme.mkv", "Dublado"),
        ("http://vod.exemplo.net/movie/u/p/10.mp4", "Legendado"),
    ]
    # Resto com extensão não ganha ``.mp4``; o grupo vem das categorias.
    assert items[1]["url"] == "http://vod.exemplo.net/movie/u/p/20.mkv"
    assert items[1]["grp"] == "Infantil"
    assert first["grp"] == ""


def test_an_item_keeps_a_limited_number_of_sources() -> None:
    line = "Muitas\tdub=" + ",".join(f"1:{n}" for n in range(30))
    (item,) = addon_saimo.parse_movies([line], ["", "http://vod.exemplo.net/m/"])
    assert len(item["alts"]) == addon_saimo.MAX_SOURCES - 1


def test_episodes_follow_their_series() -> None:
    bases, _ = addon_saimo.parse_index(INDEX.splitlines())
    groups = addon_saimo.parse_categories(CATEGORIES.splitlines())
    assert addon_saimo.parse_series_list(SERIES_A.splitlines()) == ["0"]
    items = list(addon_saimo.parse_episodes(EPISODES_A0.splitlines(), bases, groups))
    assert [(i["series"], i["season"], i["episode"], i["label"]) for i in items] == [
        ("Alfa (2021)", 1, 1, "Dublado"),
        ("Alfa (2021)", 1, 1, "Legendado"),
        ("Alfa (2021)", 1, 2, "Dublado"),
        ("Alfa Dois", 2, 7, ""),
    ]
    first = items[0]
    assert first["kind"] == "episode"
    assert first["name"] == "Alfa (2021) S01E01"
    assert first["url"] == "https://vod.exemplo.net/series/u/p/100/1/1.mp4"
    assert [alt["url"] for alt in first["alts"]] == [
        "https://outro.exemplo.net/alfa-1.mp4"
    ]
    assert first["grp"] == "Anime"
    assert first["series_id"] == items[1]["series_id"] != items[3]["series_id"]
    assert first["id"] != items[1]["id"]


def test_items_reads_whatever_the_address_has() -> None:
    names = [item["name"] for item in addon_saimo.items(reader(FILES))]
    assert names == [
        "Canal Um",
        "Canal Dois",
        "Rádio Um",
        "Rádio Dois",
        "9 Vidas",
        "Aventura (2020)",
        "Animado",
        "Alfa (2021) S01E01",
        "Alfa (2021) S01E01",
        "Alfa (2021) S01E02",
        "Alfa Dois S02E07",
    ]
    # Endereço só de canais, sem rádios; e endereço só de acervo, sem
    # categorias, filmes de uma letra nem o pedaço de uma série.
    only = {"canais.txt": CHANNELS}
    assert len(list(addon_saimo.items(reader(only)))) == 2
    partial = {k: FILES[k] for k in ("indice.txt", "filmes-A.txt", "series-A.txt")}
    assert [i["name"] for i in addon_saimo.items(reader(partial))] == [
        "Aventura (2020)",
        "Animado",
    ]
    assert list(addon_saimo.items(reader({}))) == []


# -- o tipo ``saimo`` das listas ---------------------------------------------


def test_saimo_url_is_reduced_to_the_folder() -> None:
    assert addon_lists.saimo_url("https://lista.exemplo.invalid") == BASE
    assert addon_lists.saimo_url(BASE + "canais.txt") == BASE
    assert (
        addon_lists.saimo_url("http://lista.exemplo.invalid/a/b/indice.TXT")
        == "http://lista.exemplo.invalid/a/b/"
    )
    assert addon_lists.saimo_url(BASE + "pasta") == BASE + "pasta/"
    for bad in (BASE + "?x=1", BASE + "#y", "https://u:p@lista.exemplo.invalid/", ""):
        with pytest.raises(AddonContractError):
            addon_lists.saimo_url(bad)


def test_a_saimo_address_becomes_a_list(tmp_path: Path) -> None:
    download = SaimoDownload(dict(FILES))
    lists = ListStore(tmp_path, download=download)
    key = addon_lists.create(
        lists, {"kind": "saimo", "name": "Saimo", "url": BASE + "canais.txt"}
    )
    info = lists.public()[lists.addon_id(key)]
    assert (info["kind"], info["live"], info["movies"], info["series"]) == (
        "saimo",
        4,
        3,
        2,
    )
    assert BASE + "filmes-%23.txt" in download.calls
    manifest = get(lists, key, "manifest.json")
    assert manifest["description"] == "Lista do Saimo: 4 canais, 3 filmes e 2 séries."
    # ADD-23: as categorias do Saimo ("Anime", "Infantil") viram seções.
    assert manifest["types"] == ["tv", "movie", "series", "anime", "desenho"]
    sections = {
        catalog["type"]: [
            (meta["type"], meta["name"])
            for meta in get(
                lists, key, f"catalog/{catalog['type']}/{catalog['id']}.json"
            )["metas"]
        ]
        for catalog in manifest["catalogs"][3:]
    }
    assert sections == {
        "anime": [("series", "Alfa (2021)")],
        "desenho": [("movie", "Animado")],
    }

    channels = get(lists, key, "catalog/tv/canais.json")["metas"]
    assert [meta["name"] for meta in channels][:2] == ["Canal Um", "Canal Dois"]
    streams = get(lists, key, f"stream/tv/{channels[0]['id']}.json")["streams"]
    # O nome do stream é o rótulo da fonte; sem rótulo, o nome da lista.
    assert [s["name"] for s in streams] == ["Full HD", "Reserva", "Saimo"]
    assert [(s["title"], s["url"]) for s in streams] == [
        ("Canal Um · Full HD", "https://live.exemplo.net/um/index.m3u8"),
        ("Canal Um · Reserva", "https://reserva.exemplo.net/um.m3u8"),
        ("Canal Um", "https://dash.exemplo.net/um.mpd"),
    ]
    assert streams[2]["behaviorHints"] == {
        "notWebReady": True,
        "clearKeys": {
            "00112233445566778899aabbccddeeff": "ffeeddccbbaa99887766554433221100"
        },
    }
    assert "proxyHeaders" not in streams[0]["behaviorHints"]
    assert streams[1]["behaviorHints"] == {
        "notWebReady": True,
        "proxyHeaders": {
            "request": {
                "Referer": "https://site.exemplo.net/",
                "User-Agent": "Player/2",
            }
        },
    }

    movies = get(lists, key, "catalog/movie/filmes/genre=Infantil.json")["metas"]
    assert [meta["name"] for meta in movies] == ["Animado"]
    series = get(lists, key, "catalog/series/series.json")["metas"]
    assert [meta["name"] for meta in series] == ["Alfa (2021)", "Alfa Dois"]
    videos = get(lists, key, f"meta/series/{series[0]['id']}.json")["meta"]["videos"]
    assert [(v["season"], v["episode"]) for v in videos] == [(1, 1), (1, 2)]
    # As duas versões do episódio e a fonte alternativa viram três streams.
    episode = get(lists, key, f"stream/series/{videos[0]['id']}.json")["streams"]
    assert [s["title"] for s in episode] == [
        "Alfa (2021) S01E01 · Dublado",
        "Alfa (2021) S01E01 · Dublado",
        "Alfa (2021) S01E01 · Legendado",
    ]
    assert episode[0]["behaviorHints"] == {}


def test_a_saimo_address_pasted_as_a_plain_list_still_works(tmp_path: Path) -> None:
    """ADD-22: o celular e a TV só têm "Lista M3U"; a pasta é lida como Saimo."""
    download = SaimoDownload(dict(FILES))
    lists = ListStore(tmp_path, download=download)
    key = addon_lists.create(lists, {"kind": "m3u", "name": "Colada", "url": BASE})
    info = lists.public()[lists.addon_id(key)]
    assert (info["kind"], info["live"], info["movies"]) == ("saimo", 4, 3)
    # A tentativa como M3U não deixa lista pela metade.
    assert len(lists.public()) == 1

    # Pasta sem nada do Saimo: fica o erro da lista, e nada é criado.
    empty = ListStore(tmp_path / "vazio", download=SaimoDownload({}))
    with pytest.raises(AddonContractError, match="HTTP 404"):
        addon_lists.create(empty, {"kind": "m3u", "name": "Nada", "url": BASE})
    assert empty.public() == {}
    # URL de arquivo que falha não é tentada como pasta.
    calls = len(download.calls)
    with pytest.raises(AddonContractError, match="HTTP 404"):
        addon_lists.create(
            lists, {"kind": "m3u", "name": "Arquivo", "url": BASE + "nao-existe.m3u"}
        )
    assert len(download.calls) == calls + 1


def test_a_saimo_address_with_nothing_is_refused(tmp_path: Path) -> None:
    lists = ListStore(tmp_path, download=SaimoDownload({}))
    with pytest.raises(AddonContractError, match="canais reconhecidos"):
        lists.add("saimo", "Vazia", BASE)
    assert lists.public() == {}


def test_a_saimo_reload_that_fails_keeps_the_content(tmp_path: Path) -> None:
    download = SaimoDownload(dict(FILES))
    lists = ListStore(tmp_path, download=download)
    key = lists.add("saimo", "Saimo", BASE)
    # Falha que não é 404 no meio da leitura: nada é trocado.
    download.files["series-A.txt"] = AddonFetchError("timeout")
    with pytest.raises(AddonContractError, match="demorou demais"):
        lists.reload(key)
    info = lists.public()[lists.addon_id(key)]
    assert (info["live"], info["movies"], info["series"]) == (4, 3, 2)
    assert info["error"] == "a lista demorou demais para baixar"


def test_the_channels_file_works_as_a_plain_list_or_upload(tmp_path: Path) -> None:
    import io

    lists = ListStore(tmp_path, download=SaimoDownload({"canais.txt": CHANNELS}))
    key = lists.add("m3u", "Colada", BASE + "canais.txt")
    assert lists.public()[lists.addon_id(key)]["live"] == 2
    uploaded = lists.add_file("Enviada", io.BytesIO(CHANNELS.encode()))
    assert lists.public()[lists.addon_id(uploaded)]["live"] == 2


def test_lists_without_alternatives_keep_a_single_stream(tmp_path: Path) -> None:
    m3u = "#EXTM3U\n#EXTINF:-1,Canal\nhttp://live.exemplo.net/um.ts\n"
    lists = ListStore(tmp_path, download=SaimoDownload({"lista.m3u": m3u}))
    key = lists.add("m3u", "Lista", BASE + "lista.m3u")
    # ``closing``: o ``with`` da conexão só encerra a transação, e o 3.14
    # reprova conexão aberta (ResourceWarning com ``-W error``).
    with contextlib.closing(sqlite3.connect(lists.db_path)) as connection:
        assert connection.execute("SELECT label, alts FROM items").fetchall() == [
            ("", "[]")
        ]
    channel = get(lists, key, "catalog/tv/canais.json")["metas"][0]
    streams = get(lists, key, f"stream/tv/{channel['id']}.json")["streams"]
    assert [s["title"] for s in streams] == ["Canal"]
