"""Canais FAST direto da origem como provedor embutido (ADD-20).

A resposta da origem é sintética; nenhum pedido sai para a rede.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, BinaryIO

import addon_fast
import addon_lists
import fast_pluto
import pytest
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from addon_lists import ListStore

NOW = 1_800_000_000.0  # 2027-01-15T08:00:00Z


def channel(number: int, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "_id": f"{number:024x}",
        "slug": f"canal-{number}",
        "name": f"Canal {number}",
        "number": number,
        "category": "Filmes",
        "isStitched": True,
        "colorLogoPNG": {"path": f"https://img.exemplo.invalid/{number}.png"},
        "stitched": {
            "urls": [
                {
                    "type": "hls",
                    "url": f"https://fluxo.exemplo.invalid/stitch/hls/channel/{number}/master.m3u8"
                    "?appName=&deviceId=unknown&sid=&marketingRegion=BR&deviceLat=1.5",
                }
            ]
        },
        "timelines": [
            {
                "start": "2027-01-15T07:30:00.000Z",
                "stop": "2027-01-15T09:00:00.000Z",
                "title": f"Programa <{number}> & cia",
                "episode": {"description": "Sinopse   sintética."},
            },
            {
                "start": "2027-01-15T09:00:00.000Z",
                "stop": "2027-01-15T10:00:00.000Z",
                "title": "A seguir",
            },
        ],
    }
    row.update(over)
    return row


ROWS = [
    channel(1),
    channel(2, category="Notícias", colorLogoPNG=None, logo={"path": "http://img/x"}),
    channel(3, isStitched=False),
    channel(4, name=""),
    channel(5, stitched={"urls": [{"url": "http://fluxo.exemplo.invalid/a.m3u8"}]}),
    channel(
        6, stitched={"urls": [{"url": "https://fluxo.exemplo.invalid/a.mpd"}, "x"]}
    ),
    channel(7, stitched=None),
    channel(8, slug="Slug Estranho!", timelines=[{"start": "ontem", "title": "x"}]),
    "lixo",
]


class Origin:
    def __init__(self, body: Any = ROWS) -> None:
        self.body = body
        self.calls: list[str] = []

    def __call__(
        self, url: str, target: BinaryIO, *, limit: int, timeout: float
    ) -> None:
        self.calls.append(url)
        if isinstance(self.body, Exception):
            raise self.body
        text = self.body if isinstance(self.body, str) else json.dumps(self.body)
        target.write(text.encode())


def get(lists: ListStore, key: str, path: str) -> dict[str, Any]:
    status, body = lists.respond(key, path.split("/"))
    assert status == 200, body
    return body


def test_api_url_asks_for_the_next_hours() -> None:
    assert fast_pluto.catalog_url(NOW, hours=6) == (
        "https://api.pluto.tv/v2/channels"
        "?start=2027-01-15T08%3A00%3A00.000Z&stop=2027-01-15T14%3A00%3A00.000Z"
    )
    assert addon_fast.provider("internal://fast/pluto") == "pluto"
    assert addon_fast.provider("internal://fast/outro") == ""
    assert addon_fast.provider("https://api.pluto.tv/") == ""


def test_channels_become_items_with_a_session_of_their_own() -> None:
    items = list(addon_fast.parse_pluto(ROWS, device="aparelho", session="sessao"))
    # Não costurado, sem nome, fluxo http, fluxo que não é HLS e sem fluxo: fora.
    assert [item["name"] for item in items] == ["Canal 1", "Canal 2", "Canal 8"]
    one, two, eight = items
    assert one["kind"] == "tv" and one["grp"] == "Filmes"
    assert one["logo"] == "https://img.exemplo.invalid/1.png"
    assert one["tvg_id"] == "canal-1.plutotv"
    assert one["url"] == (
        "https://fluxo.exemplo.invalid/stitch/hls/channel/1/master.m3u8"
        "?appName=web&deviceId=aparelho&sid=sessao&marketingRegion=BR&deviceLat=1.5"
        "&appVersion=9.0.0&deviceType=web&deviceMake=chrome&deviceModel=web"
        "&deviceVersion=124.0.0&deviceDNT=0&serverSideAds=false"
    )
    # Logo http não serve; slug estranho fica sem id de guia.
    assert (two["logo"], two["grp"]) == ("", "Notícias")
    assert eight["tvg_id"] == ""
    # O id do canal não muda com a sessão, e cabe no formato das listas.
    again = list(addon_fast.parse_pluto(ROWS))
    assert [i["id"] for i in again] == [i["id"] for i in items]
    assert all(len(i["id"]) == 16 for i in items)
    assert again[0]["url"] != one["url"]


def test_timelines_become_xmltv() -> None:
    xml = addon_fast.pluto_xmltv(ROWS).decode()
    assert '<channel id="canal-1.plutotv"/>' in xml
    assert (
        '<programme start="20270115073000 +0000" stop="20270115090000 +0000" '
        'channel="canal-1.plutotv"><title>Programa &lt;1&gt; &amp; cia</title>'
        "<desc>Sinopse sintética.</desc></programme>" in xml
    )
    # Programa sem sinopse sai sem <desc>; data inválida e slug estranho, fora.
    assert "<title>A seguir</title></programme>" in xml
    assert "ontem" not in xml and "Slug" not in xml
    assert xml.startswith('<?xml version="1.0"') and xml.endswith("</tv>")


def test_the_provider_becomes_a_list_with_guide(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(fast_pluto, "only_notice", lambda get_text, urls: False)
    origin = Origin()
    lists = ListStore(
        tmp_path, download=origin, clock=lambda: NOW, start_thread=lambda job: job()
    )
    key = addon_lists.create(
        lists, {"kind": "fast", "name": "Pluto TV", "provider": "pluto"}
    )
    info = lists.public()[lists.addon_id(key)]
    assert (info["kind"], info["live"], info["guide"]) == ("fast", 3, True)
    assert origin.calls == [fast_pluto.catalog_url(NOW)]
    manifest = get(lists, key, "manifest.json")
    assert manifest["description"] == "Canais FAST: 3 canais, 0 filmes e 0 séries."
    channels = get(lists, key, "catalog/tv/canais/genre=Filmes.json")["metas"]
    assert [meta["name"] for meta in channels] == ["Canal 1", "Canal 8"]
    (stream,) = get(lists, key, f"stream/tv/{channels[0]['id']}.json")["streams"]
    assert stream["url"].startswith(
        "https://fluxo.exemplo.invalid/stitch/hls/channel/1/"
    )

    # O guia sai da mesma origem, pelo id do canal da lista.
    guide = lists.guide_lookup([channels[0]["id"]])
    assert guide[channels[0]["id"]]["now"]["title"] == "Programa <1> & cia"
    assert len(origin.calls) == 2

    # Releitura com a origem fora do ar mantém os canais e guarda o erro.
    origin.body = AddonFetchError("timeout")
    with pytest.raises(AddonContractError, match="demorou demais"):
        lists.reload(key)
    info = lists.public()[lists.addon_id(key)]
    assert (info["live"], info["error"]) == (3, "a lista demorou demais para baixar")


def test_unknown_provider_and_empty_origin_are_refused(tmp_path: Path) -> None:
    lists = ListStore(tmp_path, download=Origin([]), clock=lambda: NOW)
    for payload in (
        {"kind": "fast", "name": "X", "provider": "outro"},
        {"kind": "fast", "name": "X"},
    ):
        with pytest.raises(AddonContractError, match="provedor FAST desconhecido"):
            addon_lists.create(lists, payload)
    with pytest.raises(AddonContractError, match="canais reconhecidos"):
        addon_lists.create(lists, {"kind": "fast", "name": "X", "provider": "pluto"})
    with pytest.raises(AddonContractError, match="provedor FAST desconhecido"):
        lists.add("fast", "X", "internal://fast/outro")
    assert lists.public() == {}


def test_incomplete_programmes_do_not_affect_the_guide():
    row = channel(1)
    expected = addon_fast.pluto_xmltv([row])
    assert (
        addon_fast.pluto_xmltv(
            [{**row, "timelines": [None, {"title": "Sem horário"}, *row["timelines"]]}]
        )
        == expected
    )
