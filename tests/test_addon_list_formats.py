"""Formatos de playlist além do M3U (ADD-19): gzip, XSPF, PLS e JSON.

Arquivos sintéticos; nenhum endereço de fonte real.
"""

from __future__ import annotations

import gzip
import io
import json
from pathlib import Path
from typing import Any

import addon_list_formats as formats
import pytest
from addon_contract import AddonContractError
from addon_lists import ListStore

M3U = '#EXTM3U\n#EXTINF:-1 group-title="Notícias",Canal Um\nhttp://live.exemplo.net/um.m3u8\n'

XSPF = """<?xml version="1.0" encoding="UTF-8"?>
<playlist version="1" xmlns="http://xspf.org/ns/0/">
  <title>Lista</title>
  <trackList>
    <track>
      <location>http://live.exemplo.net/um.m3u8</location>
      <title>Canal Um</title>
      <album>Notícias</album>
      <image>https://img.exemplo.net/um.png</image>
    </track>
    <track><location>https://vod.exemplo.net/movie/u/p/1.mp4</location><creator>Filme Um</creator></track>
    <track><location>file:///etc/passwd</location><title>Local</title></track>
    <track><title>Sem endereço</title></track>
  </trackList>
</playlist>
"""

PLS = """[playlist]
NumberOfEntries=3
Title1=Rádio Um
File1=http://radio.exemplo.net/um
File2=https://radio.exemplo.net/dois
Length2=-1
File3=mms://radio.exemplo.net/tres
Title3=Outro protocolo
Version=2
"""

JSON_ROWS = [
    {
        "channel": "Canal Um",
        "url": "http://live.exemplo.net/um.m3u8",
        "group-title": "Notícias",
        "logo": "https://img.exemplo.net/um.png",
        "tvg_id": "um.br",
        "referrer": "https://site.exemplo.net/",
        "user_agent": "Player/2",
    },
    {"name": "Série S01E02", "stream_url": "https://vod.exemplo.net/series/u/p/12.mp4"},
    {"name": "Sem URL"},
    {"url": "http://live.exemplo.net/sem-nome.m3u8"},
    "texto solto",
    {"title": "Com espaço", "url": "http://live.exemplo.net/com espaço"},
]


def store(tmp_path: Path) -> ListStore:
    def download(url: str, target: Any, *, limit: int, timeout: float) -> None:
        raise AssertionError("nenhum download nestes testes")

    return ListStore(tmp_path, download=download)


def catalog(lists: ListStore, key: str, kind: str, catalog_id: str) -> list[dict]:
    status, body = lists.respond(key, ["catalog", kind, f"{catalog_id}.json"])
    assert status == 200, body
    return body["metas"]


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        # ``mtime`` fixo: o conteúdo vira nome do teste, e com a hora no
        # cabeçalho cada processo do pytest-xdist coletava um nome diferente.
        (gzip.compress(b"#EXTM3U", mtime=0), formats.GZIP),
        (b"\xef\xbb\xbf  [playlist]\nFile1=x", formats.PLS),
        (b"[PLAYLIST]\n", formats.PLS),
        (b'<?xml version="1.0"?>\n<playlist xmlns="x">', formats.XSPF),
        (b"<playlist version='1'>", formats.XSPF),
        (b'<?xml version="1.0"?><tv></tv>', ""),
        (b'  [ {"name": "x"}]', formats.JSON),
        (b"[]", formats.JSON),
        (b"[playlist", ""),
        (b"#EXTM3U\n", ""),
        (b"", ""),
    ],
)
def test_format_is_recognised_by_the_start_of_the_file(
    head: bytes, expected: str
) -> None:
    assert formats.sniff(head) == expected


def test_gzip_list_is_opened_and_read_as_m3u(tmp_path: Path) -> None:
    lists = store(tmp_path)
    key = lists.add_file("Compactada", io.BytesIO(gzip.compress(M3U.encode())))
    (channel,) = catalog(lists, key, "tv", "canais")
    assert (channel["name"], channel["genres"]) == ("Canal Um", ["Notícias"])


def test_gzip_bomb_truncated_and_nested_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import addon_lists

    lists = store(tmp_path)
    monkeypatch.setattr(addon_lists, "LIST_MAX_BYTES", 64 * 1024)
    bomb = gzip.compress(b"#" * (4 * 1024 * 1024))
    assert len(bomb) < 16 * 1024
    with pytest.raises(AddonContractError, match="limite de tamanho ao abrir"):
        lists.add_file("Bomba", io.BytesIO(bomb))
    whole = gzip.compress(M3U.encode() * 50)
    with pytest.raises(AddonContractError, match="incompleta"):
        lists.add_file("Cortada", io.BytesIO(whole[: len(whole) // 2]))
    with pytest.raises(AddonContractError, match="corrompida"):
        lists.add_file("Lixo", io.BytesIO(b"\x1f\x8b" + b"\x00" * 64))
    with pytest.raises(AddonContractError, match="duas vezes"):
        lists.add_file("Dupla", io.BytesIO(gzip.compress(gzip.compress(M3U.encode()))))
    assert lists.public() == {}


def test_gunzip_stops_at_the_end_of_the_stream() -> None:
    target = io.BytesIO()
    formats.gunzip(io.BytesIO(gzip.compress(b"abc") + b"sobra"), target, 100)
    assert target.getvalue() == b"abc"


def test_xspf_tracks_become_channels_and_movies(tmp_path: Path) -> None:
    lists = store(tmp_path)
    key = lists.add_file("XSPF", io.BytesIO(XSPF.encode()))
    info = lists.public()[lists.addon_id(key)]
    assert (info["live"], info["movies"]) == (1, 1)
    (channel,) = catalog(lists, key, "tv", "canais")
    assert channel["name"] == "Canal Um"
    assert channel["genres"] == ["Notícias"]
    assert channel["poster"] == "https://img.exemplo.net/um.png"
    (movie,) = catalog(lists, key, "movie", "filmes")
    assert movie["name"] == "Filme Um"


@pytest.mark.parametrize(
    "body",
    [
        '<?xml version="1.0"?><!DOCTYPE playlist [<!ENTITY a "aaaa">]>'
        "<playlist><trackList><track><title>&a;</title></track></trackList></playlist>",
        '<?xml version="1.0"?><!doctype playlist SYSTEM "file:///etc/passwd">'
        "<playlist></playlist>",
    ],
)
def test_xspf_with_doctype_or_entity_is_refused(tmp_path: Path, body: str) -> None:
    with pytest.raises(AddonContractError, match="DOCTYPE ou entidade"):
        store(tmp_path).add_file("Entidade", io.BytesIO(body.encode()))


def test_xspf_doctype_split_between_chunks_is_still_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(formats, "_CHUNK", 30)
    body = b'<?xml version="1.0"?><playlist><!DOCTYPE x><trackList/></playlist>'
    with pytest.raises(AddonContractError, match="DOCTYPE"):
        list(formats.parse_xspf(io.BytesIO(body)))


def test_broken_or_empty_xspf_says_which_format(tmp_path: Path) -> None:
    lists = store(tmp_path)
    with pytest.raises(AddonContractError, match="XML inválido"):
        lists.add_file("Quebrada", io.BytesIO(b"<playlist><trackList><track>"))
    with pytest.raises(AddonContractError, match="lista XSPF não tem entradas"):
        lists.add_file("Vazia", io.BytesIO(b"<playlist><trackList/></playlist>"))


def test_pls_entries_keep_order_and_titles(tmp_path: Path) -> None:
    entries = list(formats.parse_pls(PLS.splitlines()))
    assert [(e["name"], e["url"]) for e in entries] == [
        ("Rádio Um", "http://radio.exemplo.net/um"),
        ("Entrada 2", "https://radio.exemplo.net/dois"),
    ]
    lists = store(tmp_path)
    key = lists.add_file("PLS", io.BytesIO(PLS.encode()))
    assert [m["name"] for m in catalog(lists, key, "tv", "canais")] == [
        "Rádio Um",
        "Entrada 2",
    ]
    with pytest.raises(AddonContractError, match="lista PLS não tem entradas"):
        lists.add_file("Vazia", io.BytesIO(b"[playlist]\nNumberOfEntries=0\n"))


def test_pls_stops_taking_new_entries_at_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(formats, "_MAX_PLS_ENTRIES", 2)
    lines = [f"File{n}=http://radio.exemplo.net/{n}" for n in range(1, 6)]
    # Linha repetida de uma entrada já guardada continua valendo.
    lines.append("File1=http://radio.exemplo.net/um-novo")
    entries = list(formats.parse_pls(lines))
    assert [e["url"] for e in entries] == [
        "http://radio.exemplo.net/um-novo",
        "http://radio.exemplo.net/2",
    ]


def test_json_rows_become_items_with_headers(tmp_path: Path) -> None:
    lists = store(tmp_path)
    key = lists.add_file("JSON", io.BytesIO(json.dumps(JSON_ROWS).encode()))
    info = lists.public()[lists.addon_id(key)]
    assert (info["live"], info["movies"], info["series"]) == (1, 0, 1)
    (channel,) = catalog(lists, key, "tv", "canais")
    assert channel["name"] == "Canal Um"
    assert channel["genres"] == ["Notícias"]
    status, body = lists.respond(key, ["stream", "tv", f"{channel['id']}.json"])
    assert status == 200
    assert body["streams"][0]["behaviorHints"]["proxyHeaders"] == {
        "request": {"Referer": "https://site.exemplo.net/", "User-Agent": "Player/2"}
    }


def test_json_is_read_object_by_object(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(formats, "_CHUNK", 7)
    rows = [
        {"name": f"Canal é {n}", "url": f"http://live.exemplo.net/{n}"}
        for n in range(40)
    ]
    body = ("﻿" + json.dumps(rows, ensure_ascii=False, indent=1)).encode()
    entries = list(formats.parse_json(io.BytesIO(body)))
    assert [e["name"] for e in entries] == [row["name"] for row in rows]
    assert list(formats.parse_json(io.BytesIO(b"[]"))) == []
    assert list(formats.parse_json(io.BytesIO(b""))) == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b'{"name": "x"}', "lista de objetos"),
        (b'[{"name": "x", "url": "http://a.exemplo.net/1"}', "incompleta"),
        (b'[{"name": }]', "JSON inválida"),
    ],
)
def test_bad_json_is_refused(body: bytes, message: str) -> None:
    with pytest.raises(AddonContractError, match=message):
        list(formats.parse_json(io.BytesIO(body)))


def test_json_object_larger_than_the_cap_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(formats, "_CHUNK", 16)
    monkeypatch.setattr(formats, "_MAX_JSON_OBJECT", 32)
    body = json.dumps([{"name": "x" * 200, "url": "http://a.exemplo.net/1"}]).encode()
    with pytest.raises(AddonContractError, match="JSON inválida"):
        list(formats.parse_json(io.BytesIO(body)))


def test_empty_json_list_says_which_format(tmp_path: Path) -> None:
    with pytest.raises(AddonContractError, match="lista JSON não tem entradas"):
        store(tmp_path).add_file("Vazia", io.BytesIO(b"[]"))
