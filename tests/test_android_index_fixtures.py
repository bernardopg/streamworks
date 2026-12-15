"""CAT-02: respostas das rotas do índice que o cliente Android lê nos testes.

O parser Kotlin (``ChannelIndexClientTest``) lê os arquivos de
``apps/android/app/src/test/resources/channel-index/``. Eles são o que este
servidor responde, byte a byte, para um índice sintético: se o formato de uma
rota mudar, este teste falha e os arquivos precisam ser regravados, o que
obriga a rodar os testes do app contra o formato novo.

Para regravar: ``STREAMWORKS_WRITE_INDEX_FIXTURES=1 pytest
tests/test_android_index_fixtures.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import quote

import channel_index as ci
import control_room_server as crs

FIXTURES = (
    Path(__file__).resolve().parents[1]
    / "apps/android/app/src/test/resources/channel-index"
)


def _variant(vid, *, country="BR", quality="HD", fmt="HLS", health="ok", **extra):
    row = {
        "id": vid,
        "title": f"Canal {vid}",
        "url": f"https://stream.example.test/{vid}.m3u8",
        "headers": {"User-Agent": "Player/1.0"},
        "logo": "",
        "source": "lista-exemplo",
        "tvg_id": f"{vid}.ex",
        "label": f"{quality} · lista-exemplo",
        "country": country,
        "quality": quality,
        "format": fmt,
        "health": health,
        "reason": "",
    }
    row.update(extra)
    return row


def _card(key, name, brand, genre, variants, *, sports=(), adult=False, logo=""):
    return {
        "key": key,
        "name": name,
        "brand": brand,
        "genre": genre,
        "sports": list(sports),
        "adult": adult,
        "logo": logo,
        "logo_candidates": [logo] if logo else [],
        "variants": variants,
    }


def _cards() -> list[dict]:
    logo = "https://logo.example.test"
    cards = [
        _card(
            "CANAL EXEMPLO",
            "Canal Exemplo",
            "Exemplo",
            "esportes",
            [
                _variant("ex-br-fhd", quality="FHD"),
                _variant("ex-br-hd", health="instavel", fmt="TS", headers=""),
                _variant("ex-pt-hd", country="PT", health="falhou", headers={}),
                _variant("ex-sem-pais", country="", quality="SD"),
                _variant(
                    "ex-latam-4k",
                    country="LATAM",
                    quality="4K",
                    fmt="DASH",
                    health="nao_testado",
                ),
                # Mesma URL de outra fonte e uma fonte sem URL.
                _variant("ex-br-dup", url="https://stream.example.test/ex-br-fhd.m3u8"),
                _variant("ex-ar-vazia", country="AR", url=""),
            ],
            sports=["Futebol"],
            logo=f"{logo}/exemplo.png",
        ),
        _card(
            "NOTICIAS 24H",
            "Notícias & Cia 24h",
            "Notícias, Ltda",
            "noticias",
            [_variant("not-1", country="", quality="SD")],
        ),
        _card("ADULTO", "Canal Adulto", "Adulto", "entretenimento", [_variant("ad-1")]),
        _card(
            "CINE AR",
            "Cine Ação",
            "Cine",
            "filmes",
            [_variant("cine-1", country="AR", quality="4K")],
            logo=f"{logo}/cine.png",
        ),
    ]
    cards[2]["adult"] = True
    for n in range(1, 8):
        cards.append(
            _card(
                f"ESPORTE {n}",
                f"Esporte {n}",
                "Exemplo",
                "esportes",
                [
                    _variant(f"esp-{n}-a", quality="FHD"),
                    _variant(f"esp-{n}-b", country="US", health="descansando"),
                ],
                sports=["Futebol"] if n % 2 else ["Tênis"],
                logo=f"{logo}/e{n}.png",
            )
        )
    return cards


_DEFAULTS = "health=working&adult=0"
#: Queries como o cliente Kotlin as monta (ordem fixa, health e adult sempre).
REQUESTS = {
    "categories": "/api/categories",
    "groups-all-esportes-p0": (
        "/api/channel-groups?category=esportes&health=all&adult=0&offset=0&limit=3"
    ),
    "groups-all-esportes-p1": (
        "/api/channel-groups?category=esportes&health=all&adult=0&offset=3&limit=3"
    ),
    "groups-past-the-end": f"/api/channel-groups?{_DEFAULTS}&offset=999&limit=40",
    "groups-unknown-country": (
        f"/api/channel-groups?country=__UNKNOWN__&{_DEFAULTS}&offset=0&limit=40"
    ),
    "groups-featured": (
        f"/api/channel-groups?category=destaque&{_DEFAULTS}&offset=0&limit=40"
    ),
    "groups-search-accent": (
        f"/api/channel-groups?{_DEFAULTS}&q={quote('Notícias & Cia')}&offset=0&limit=40"
    ),
    # Chave do card, id de fonte, chave com acento e uma que não existe.
    "lookup": (
        "/api/channel-groups/lookup?keys="
        + quote("CANAL EXEMPLO,esp-3-b,NOTICIAS 24H,nao-existe", safe="")
    ),
    # Com país pedido: a edição pedida vem na frente; quem não a tem vem igual.
    "lookup-country": (
        "/api/channel-groups/lookup?keys="
        + quote("CANAL EXEMPLO,ESPORTE 3", safe="")
        + "&country=__UNKNOWN__"
    ),
    "brands-esportes": f"/api/category-brands?category=esportes&{_DEFAULTS}",
    "brands-unknown-country": f"/api/category-brands?country=__UNKNOWN__&{_DEFAULTS}",
}
#: Rotas que o servidor sem índice responde pelos handlers antigos.
LEGACY = ("categories", "groups-featured", "brands-esportes", "lookup")
LEGACY_REQUESTS = {
    **{name: REQUESTS[name] for name in LEGACY},
    "groups-default": f"/api/channel-groups?{_DEFAULTS}&offset=0&limit=40",
}


def _responses(tmp_path, monkeypatch) -> dict[str, bytes]:
    from test_control_room_http_contracts import request, server_for

    run_id = "run-sintetico"
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    ci.write(tmp_path / "channel_index.db", _cards(), {"run_id": run_id})
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: run_id)
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: crs.DATA_DIR / "channel_index.db")
    )
    found: dict[str, bytes] = {}
    with server_for() as (port, store):
        # O store de teste não tem a busca por chave; a resposta antiga é a
        # de um card no formato do store, sem saúde nem formato nas fontes.
        source = {
            "id": "ex-br-fhd",
            "title": "Canal Exemplo FHD",
            "url": "https://stream.example.test/ex-br-fhd.m3u8",
            "quality": "FHD",
            "source": "lista-exemplo",
            "label": "FHD · lista-exemplo",
        }
        old_card = {
            "key": "CANAL EXEMPLO",
            "display_name": "Canal Exemplo",
            "brand": "Exemplo",
            "quality": "FHD",
            "primary": source,
            "variants": [source],
        }
        monkeypatch.setattr(
            store,
            "lookup_groups",
            lambda keys: {key: old_card for key in keys if key == old_card["key"]},
            raising=False,
        )
        for name, path in REQUESTS.items():
            status, _, data = request(port, "GET", path)
            assert status == 200, (name, status)
            found[name] = data
        # Mesma publicação e filtros. O Hub usa o formato compacto e pode
        # pedir páginas menores. A ordem das chaves também precisa coincidir.
        sports = f"/api/channel-groups?category=esportes&country=BR&{_DEFAULTS}"
        status, _, body = request(port, "GET", sports + "&offset=0&limit=40")
        assert status == 200
        android = json.loads(body)
        assert android["run_id"] == run_id
        assert android["total"] == 8
        hub_keys = []
        for offset in range(0, android["total"], 3):
            status, _, body = request(
                port, "GET", sports + f"&limit=3&offset={offset}&compact=1"
            )
            assert status == 200
            hub = json.loads(body)
            assert hub["run_id"] == run_id
            hub_keys.extend(group["key"] for group in hub["groups"])
        assert len(set(hub_keys)) == 8
        assert hub_keys == [group["key"] for group in android["groups"]]
        # Sem índice: os handlers antigos respondem as mesmas rotas.
        monkeypatch.setattr(
            crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: tmp_path / "ausente.db")
        )
        for name, path in LEGACY_REQUESTS.items():
            status, _, data = request(port, "GET", path)
            assert status == 200, (name, status)
            found[f"legacy-{name}"] = data
    return found


def test_android_fixtures_are_what_the_index_routes_answer(
    tmp_path, monkeypatch
) -> None:
    responses = _responses(tmp_path, monkeypatch)
    if os.environ.get("STREAMWORKS_WRITE_INDEX_FIXTURES") == "1":
        FIXTURES.mkdir(parents=True, exist_ok=True)
        for stale in FIXTURES.glob("*.json"):
            stale.unlink()
        for name, data in responses.items():
            (FIXTURES / f"{name}.json").write_bytes(data + b"\n")
    assert {path.stem for path in FIXTURES.glob("*.json")} == set(responses)
    for name, data in responses.items():
        # O arquivo termina com uma quebra de linha (end-of-file-fixer).
        assert (FIXTURES / f"{name}.json").read_bytes() == data + b"\n", name
