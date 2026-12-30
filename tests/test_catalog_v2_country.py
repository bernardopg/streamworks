"""ATV-14: recorte por país do catálogo v2 (`/api/catalog-v2/manifest?country=XX`).

Dados sintéticos. O que se prende aqui: sem o parâmetro nada muda, o recorte
segue a regra de país do índice único e o cache por (run, país) é limitado.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import control_room_server as crs
import pytest


def _variant(vid: str, country: str, quality: str, source: str = "fonte-a") -> dict:
    return {
        "id": vid,
        "title": vid,
        "url": f"https://stream.example/{vid}.m3u8",
        "logo": "",
        "group": "g",
        "source": source,
        "quality": quality,
        "country": country,
        "tvg_id": "",
        "label": quality,
    }


def _card(key: str, countries: list[str], variants: list[dict], brand: str) -> dict:
    qualities = sorted(
        {v["quality"] for v in variants}, key=lambda q: -crs._QUALITY_RANK.get(q, 0)
    )
    return {
        "key": key,
        "display_name": key.title(),
        "brand": brand,
        "logo": "https://logos.example/x.png",
        "group": "g",
        "quality": qualities[0],
        "qualities": qualities,
        "country": variants[0]["country"],
        "countries": countries,
        "variant_count": len(variants),
        "primary": {k: v for k, v in variants[0].items() if k != "label"},
        "variants": variants,
    }


def _payload(run_id: str = "run-pais-1") -> dict:
    card_a = _card(
        "canal-a",
        ["BR", "", "PT"],
        [
            _variant("a1", "BR", "HD"),
            _variant("a2", "PT", "FHD", "fonte-b"),
            _variant("a3", "", "SD", "fonte-c"),
        ],
        "Rede A",
    )
    card_b = _card(
        "canal-b",
        ["BR", "US"],
        [_variant("b1", "US", "FHD", "fonte-b"), _variant("b2", "BR", "HD")],
        "Rede B",
    )
    card_c = _card("canal-c", ["US"], [_variant("c1", "US", "HD")], "Rede C")
    # O corte de variantes do catálogo móvel tirou a edição BR deste card.
    card_d = _card("canal-d", ["BR", "US"], [_variant("d1", "US", "SD")], "Rede D")
    card_e = _card("canal-e", ["BR"], [_variant("e1", "BR", "HD")], "Rede E")
    card_f = _card("canal-f", ["FR"], [_variant("f1", "FR", "HD")], "Rede F")
    groups = {
        "esportes": [card_a, card_b, card_c, card_d],
        "noticias": [card_e],
        "internacional": [card_f],
    }
    return {
        "contract": "streamworks_catalog_snapshot_v1",
        "run_id": run_id,
        "snapshot": {
            "builtAt": 1726000000,
            "sourceCount": 3,
            "channelCount": 9,
            "categories": [
                {"slug": "esportes", "title": "Esportes", "count": 4},
                {"slug": "noticias", "title": "Notícias", "count": 1},
                {"slug": "internacional", "title": "Internacional", "count": 1},
            ],
            "groupsByCategory": groups,
            "brandsByCategory": {
                category: [{"brand": "Rede C", "count": 1, "kind": "brand"}]
                for category in groups
            },
        },
    }


@pytest.fixture
def store(monkeypatch):
    """ChannelStore real com o snapshot publicado sintético."""
    state = {"run": "run-pais-1", "payload": _payload}

    def fake_refresh(self):
        self._run_id = state["run"]

    monkeypatch.setattr(crs.ChannelStore, "_sync", fake_refresh)
    monkeypatch.setattr(
        crs.ChannelStore,
        "_mobile_catalog",
        lambda self: (
            None
            if (payload := state["payload"](str(self._run_id))) is None
            else (payload, [])
        ),
    )
    instance = crs.ChannelStore()
    instance.test_state = state
    return instance


class _Mpv:
    def state(self):
        return {"running": False}


@contextmanager
def _server(store):
    server = crs.ControlRoomHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(_Mpv(), crs.HlsRelay(), store)
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def _get(port: int, path: str, headers: dict | None = None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(
            "GET", path, headers={"Host": f"127.0.0.1:{port}", **(headers or {})}
        )
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def _scoped_groups(generation: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for descriptor in generation["manifest"]["chunks"]:
        body = json.loads(generation["chunks"][descriptor["id"]])
        out.setdefault(body["category"], []).extend(body["groups"])
    return out


def test_scope_group_keeps_only_cards_with_an_edition_of_the_country():
    payload = _payload()
    card_a, card_b, card_c, card_d = payload["snapshot"]["groupsByCategory"]["esportes"]

    scoped_a = crs._scope_group_to_country(card_a, "BR")
    assert [v["id"] for v in scoped_a["variants"]] == ["a1", "a3"]
    assert scoped_a["variant_count"] == 2
    assert scoped_a["qualities"] == ["HD", "SD"]
    assert scoped_a["quality"] == "HD"
    assert scoped_a["country"] == "BR"
    assert scoped_a["countries"] == ["BR", ""]
    assert scoped_a["primary"]["id"] == "a1"
    # O card do catálogo inteiro não é alterado.
    assert card_a["variant_count"] == 3
    assert [v["id"] for v in card_a["variants"]] == ["a1", "a2", "a3"]

    # A principal era de outro país: passa a ser a primeira que ficou.
    scoped_b = crs._scope_group_to_country(card_b, "BR")
    assert [v["id"] for v in scoped_b["variants"]] == ["b2"]
    assert scoped_b["primary"] == card_b["variants"][1]
    assert scoped_b["country"] == "BR"
    assert scoped_b["countries"] == ["BR"]
    assert scoped_b["quality"] == "HD"

    assert crs._scope_group_to_country(card_c, "BR") is None
    # Nenhuma variante do país nem sem país: o card vai como está.
    assert crs._scope_group_to_country(card_d, "BR") is card_d
    # Card pelo país da edição que abre, mesmo sem `countries` e sem variantes.
    bare = {"key": "x", "country": "BR"}
    assert crs._scope_group_to_country(bare, "BR") is bare
    assert crs._scope_group_to_country("não é card", "BR") is None


def test_scope_puts_the_country_first_and_country_less_variants_after():
    # Recorte que não é o do Brasil: a variante sem país vinha antes da de PT.
    card = _card(
        "canal-misto",
        ["BR", "", "PT"],
        [
            _variant("m1", "BR", "FHD"),
            _variant("m2", "", "SD", "fonte-c"),
            _variant("m3", "PT", "HD", "fonte-b"),
            _variant("m4", "", "HD", "fonte-c"),
            _variant("m5", "PT", "SD", "fonte-b"),
        ],
        "Rede M",
    )
    scoped = crs._scope_group_to_country(card, "PT")
    assert [v["id"] for v in scoped["variants"]] == ["m3", "m5", "m2", "m4"]
    assert scoped["primary"]["id"] == "m3"
    assert scoped["country"] == "PT"
    assert scoped["countries"] == ["PT", ""]
    assert scoped["qualities"] == ["HD", "SD"]
    assert scoped["quality"] == "HD"
    assert scoped["variant_count"] == 4


def test_scope_card_whose_edition_was_cut_keeps_the_country_less_variants():
    # O card lista BR, mas entre as variantes só há uma de US e as sem país.
    card = _card(
        "canal-cortado",
        ["US", "BR", ""],
        [
            _variant("k1", "US", "FHD"),
            _variant("k2", "", "HD", "fonte-b"),
            _variant("k3", "", "SD", "fonte-c"),
        ],
        "Rede K",
    )
    scoped = crs._scope_group_to_country(card, "BR")
    assert [v["id"] for v in scoped["variants"]] == ["k2", "k3"]
    assert scoped["primary"]["id"] == "k2"
    # Só ficaram variantes sem país: o país do card é o original.
    assert scoped["country"] == "US"
    assert scoped["countries"] == [""]
    assert scoped["quality"] == "HD"


def test_scope_card_with_only_country_less_variants():
    variants = [_variant("s1", "", "HD"), _variant("s2", "", "SD", "fonte-b")]
    listed = _card("canal-sem-pais", ["BR"], variants, "Rede S")
    listed["country"] = "BR"
    scoped = crs._scope_group_to_country(listed, "BR")
    assert [v["id"] for v in scoped["variants"]] == ["s1", "s2"]
    assert scoped["primary"]["id"] == "s1"
    assert scoped["country"] == "BR"
    assert scoped["countries"] == [""]
    # Sem edição nenhuma do país, o card não entra no recorte.
    unlisted = _card("canal-sem-pais-2", [""], variants, "Rede S")
    assert crs._scope_group_to_country(unlisted, "BR") is None


def test_scope_card_with_a_variant_that_is_not_an_object_goes_whole():
    card = _card(
        "canal-torto",
        ["BR", "US"],
        [_variant("t1", "US", "HD"), _variant("t2", "BR", "HD")],
        "Rede T",
    )
    card["variants"].append("variante-malformada")
    # Como no caminho sem recorte, que repassa a variante como veio.
    assert crs._scope_group_to_country(card, "BR") is card
    assert card["variants"][-1] == "variante-malformada"


def test_generation_records_the_countries_that_have_cards():
    generation = crs._catalog_v2_generation(_payload())
    assert generation["countries"] == frozenset({"BR", "PT", "US", "FR"})
    # Fica fora do manifesto: o que o cliente recebe não muda.
    assert "countries" not in generation["manifest"]
    odd = _payload()
    odd["snapshot"]["groupsByCategory"]["esportes"] = ["não é card"]
    odd["snapshot"]["groupsByCategory"]["noticias"] = "não é lista"
    assert crs._catalog_v2_generation(odd)["countries"] == frozenset({"FR"})


def test_scoped_generation_recomputes_categories_brands_and_counts():
    full = crs._catalog_v2_generation(_payload())
    scoped = crs._catalog_v2_scoped_generation(full, "BR")
    manifest = scoped["manifest"]

    assert manifest["country"] == "BR"
    assert manifest["run_id"] == full["run_id"] == "run-pais-1"
    assert "country" not in full["manifest"]
    groups = _scoped_groups(scoped)
    assert {c: [g["key"] for g in gs] for c, gs in groups.items()} == {
        "esportes": ["canal-a", "canal-b", "canal-d"],
        "noticias": ["canal-e"],
    }
    # "internacional" ficou vazia e sai das categorias e dos chunks.
    assert manifest["snapshot"]["categories"] == [
        {"slug": "esportes", "title": "Esportes", "count": 3},
        {"slug": "noticias", "title": "Notícias", "count": 1},
    ]
    # a1, a3, b2, d1, e1; fontes a e c.
    assert manifest["snapshot"]["channelCount"] == 5
    assert manifest["snapshot"]["sourceCount"] == 2
    assert manifest["snapshot"]["builtAt"] == 1726000000
    first = json.loads(scoped["chunks"][manifest["chunks"][0]["id"]])
    assert first["category"] == "esportes"
    assert first["brands"] == crs._brand_facets(groups["esportes"])
    assert {"brand": "Rede C", "count": 1, "kind": "brand"} not in first["brands"]
    for descriptor in manifest["chunks"]:
        raw = scoped["chunks"][descriptor["id"]]
        digest = hashlib.sha256(raw).hexdigest()
        assert descriptor["id"] == f"BR.{digest[:24]}"
        assert descriptor["sha256"] == digest
        assert descriptor["bytes"] == len(raw)
        assert descriptor["path"] == (
            f"/api/catalog-v2/chunks/run-pais-1/{descriptor['id']}"
        )
    # Mesmo (run, país): mesmo manifesto e mesmo ETag.
    again = crs._catalog_v2_scoped_generation(full, "BR")
    assert crs._json_etag(again["manifest"]) == crs._json_etag(manifest)
    assert crs._json_etag(manifest) != crs._json_etag(full["manifest"])


def _budgeted_store(tmp_path, monkeypatch, catch_all: list[dict]):
    """ChannelStore real com um run publicado e "todos" injetada."""
    store = crs.ChannelStore()
    store._run_id = "run-1"
    store._path = tmp_path / "snapshots" / "run-1" / "functional.m3u"
    store._mtime = 123.0
    store._channels = [v for card in catch_all for v in card["variants"]]
    named = _card("jornal", ["BR"], [_variant("j1", "BR", "HD")], "Jornal")
    store._categories = [
        {"slug": "noticias", "title": "Notícias", "count": 1},
        {"slug": "todos", "title": "Todos", "count": len(catch_all)},
    ]
    store._by_category_groups = {"noticias": [named], "todos": catch_all}
    monkeypatch.setattr(store, "refresh", lambda: None)
    monkeypatch.setattr(store, "_sync", lambda: None)
    return store


def _published_groups(generation: dict) -> list[dict]:
    return [
        group
        for raw in generation["chunks"].values()
        for group in json.loads(raw)["groups"]
    ]


def _published_keys(generation: dict) -> list[str]:
    return [group["key"] for group in _published_groups(generation)]


def test_world_budget_does_not_take_the_countrys_channels(tmp_path, monkeypatch):
    # AUD-55: os estrangeiros têm mais fontes e enchem o teto antes dos
    # brasileiros. O recorte do Brasil precisa sair completo mesmo assim.
    foreign = [
        _card(
            f"fr-{i:03d}",
            ["FR"],
            [_variant(f"fr{i}-{n}", "FR", "HD", f"fonte-{n}") for n in range(3)],
            f"Rede FR {i}",
        )
        for i in range(60)
    ]
    home = [
        _card(f"br-{i}", ["BR"], [_variant(f"br{i}", "BR", "SD")], f"Rede BR {i}")
        for i in range(5)
    ]
    only_omitted = _card("pt-1", ["PT"], [_variant("pt1", "PT", "SD")], "Rede PT")
    store = _budgeted_store(tmp_path, monkeypatch, [*foreign, *home, only_omitted])
    monkeypatch.setattr(
        crs, "MOBILE_CATALOG_BUDGET_BYTES", crs._snapshot_json_bytes(foreign) // 2
    )

    full = store.published_catalog_v2()
    assert not {key for key in _published_keys(full) if key.startswith(("br-", "pt-"))}

    scoped = store.published_catalog_v2_scoped("BR")
    assert sorted(_published_keys(scoped)) == [*(f"br-{i}" for i in range(5)), "jornal"]
    counts = {
        c["slug"]: c["count"] for c in scoped["manifest"]["snapshot"]["categories"]
    }
    assert counts == {"noticias": 1, "todos": 5}
    # País que só existe entre os cortados também tem recorte.
    assert _published_keys(store.published_catalog_v2_scoped("PT")) == ["pt-1"]
    # O cliente do catálogo inteiro não recebe nem fica sabendo dos cortados.
    assert "omitted" not in full["manifest"]


def test_the_budget_still_bounds_the_country_slice(tmp_path, monkeypatch):
    home = [
        _card(f"br-{i:03d}", ["BR"], [_variant(f"br{i}", "BR", "SD")], f"Rede {i}")
        for i in range(600)
    ]
    store = _budgeted_store(tmp_path, monkeypatch, home)
    budget = crs._snapshot_json_bytes(home) // 3
    monkeypatch.setattr(crs, "MOBILE_CATALOG_BUDGET_BYTES", budget)

    scoped = store.published_catalog_v2_scoped("BR")
    keys = _published_keys(scoped)

    # Mais de uma página de cortados foi relida e o teto continua valendo.
    assert len(store.published_catalog_v2()["omitted"]) == 2
    assert "jornal" in keys
    assert 100 < len(keys) < 300
    assert crs._snapshot_json_bytes(_published_groups(scoped)) <= budget


def test_scoped_generation_rejects_a_generation_without_manifest():
    with pytest.raises(ValueError, match="recorte por país"):
        crs._catalog_v2_scoped_generation({"run_id": "r", "chunks": {}}, "BR")


def test_scoped_generation_without_snapshot_metadata_or_cards():
    # Função pura: o país sem card nunca chega aqui pelo servidor (404 antes).
    full = crs._catalog_v2_generation(_payload())
    full["manifest"]["snapshot"] = None
    scoped = crs._catalog_v2_scoped_generation(full, "JP")
    assert scoped["chunks"] == {}
    assert scoped["manifest"]["chunks"] == []
    assert scoped["manifest"]["snapshot"] == {
        "builtAt": 0,
        "sourceCount": 0,
        "channelCount": 0,
        "categories": [],
    }


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["BR"], "BR"),
        (["br"], "BR"),
        (["Pt"], "PT"),
        ([""], None),
        (["B"], None),
        (["BRA"], None),
        (["B1"], None),
        (["ÇÃ"], None),
        (["BR", "PT"], None),
    ],
)
def test_catalog_scope_country_accepts_only_two_ascii_letters(values, expected):
    assert crs._catalog_scope_country(values) == expected


def _fixed_payload(run_id: str = "run-fixo-1") -> dict:
    """Catálogo pequeno e fixo: os literais abaixo são desta entrada."""

    def variant(vid: str, country: str, quality: str, source: str) -> dict:
        return _variant(vid, country, quality, source)

    def card(key: str, countries: list[str], variants: list[dict]) -> dict:
        return {
            "key": key,
            "display_name": key,
            "brand": key,
            "logo": "",
            "group": "g",
            "quality": variants[0]["quality"],
            "qualities": [item["quality"] for item in variants],
            "country": variants[0]["country"],
            "countries": countries,
            "variant_count": len(variants),
            "primary": variants[0],
            "variants": variants,
        }

    first = [variant("g1", "BR", "HD", "fonte-a"), variant("g2", "", "SD", "fonte-b")]
    second = [variant("g3", "US", "FHD", "fonte-b")]
    return {
        "contract": "streamworks_catalog_snapshot_v1",
        "run_id": run_id,
        "snapshot": {
            "builtAt": 1726000000,
            "sourceCount": 2,
            "channelCount": 3,
            "categories": [
                {"slug": "esportes", "title": "Esportes", "count": 1},
                {"slug": "noticias", "title": "Notícias", "count": 1},
            ],
            "groupsByCategory": {
                "esportes": [card("fixo-a", ["BR", ""], first)],
                "noticias": [card("fixo-b", ["US"], second)],
            },
            "brandsByCategory": {
                "esportes": [{"brand": "fixo-a", "count": 1}],
                "noticias": [],
            },
        },
    }


#: Resposta sem `?country=` para `_fixed_payload`, medida com o servidor de
#: antes da ATV-14 (origin/main em 2026-12-13). Se um destes valores mudar, o
#: caminho compartilhado mudou o que aparelhos já instalados recebem.
_FIXED_MANIFEST_SHA256 = (
    "bd8d62cdf51ff88c68420cced07564806f8ea967a9ef7ab421866b5b90b40c12"
)
_FIXED_MANIFEST_ETAG = (
    '"ecffe4db276ea55f34d5705928312951bd92be1e75f59f64227b34d5385d27a3"'
)
_FIXED_CHUNKS = {
    "a89cf73f161803a71cac9a24": (
        "a89cf73f161803a71cac9a240dbaf585e555957f04901c388763670b4fd266a6"
    ),
    "12542bc3eb9a2e79522343ed": (
        "12542bc3eb9a2e79522343ed397b8d966f964348860e4330e9b234fff2a1239e"
    ),
}


def test_unscoped_response_bytes_match_the_literals_recorded_before_scoping(store):
    store.test_state["run"] = "run-fixo-1"
    store.test_state["payload"] = _fixed_payload
    with _server(store) as port:

        def check_unscoped():
            status, headers, raw = _get(port, "/api/catalog-v2/manifest")
            assert status == 200
            assert hashlib.sha256(raw).hexdigest() == _FIXED_MANIFEST_SHA256
            assert headers["ETag"] == _FIXED_MANIFEST_ETAG
            assert headers["Cache-Control"] == "no-cache"
            chunks = json.loads(raw)["chunks"]
            assert [item["id"] for item in chunks] == list(_FIXED_CHUNKS)
            for chunk_id, digest in _FIXED_CHUNKS.items():
                path = f"/api/catalog-v2/chunks/run-fixo-1/{chunk_id}"
                chunk_status, chunk_headers, chunk_raw = _get(port, path)
                assert chunk_status == 200
                assert hashlib.sha256(chunk_raw).hexdigest() == digest
                assert chunk_headers["ETag"] == f'"{digest}"'

        check_unscoped()
        # Pedidos com país no meio não mudam o que sai sem o parâmetro.
        assert _get(port, "/api/catalog-v2/manifest?country=BR")[0] == 200
        assert _get(port, "/api/catalog-v2/manifest?country=JP")[0] == 404
        check_unscoped()


def test_unscoped_manifest_and_chunks_do_not_change_with_scoped_requests(store):
    golden = crs._catalog_v2_generation(_payload())
    with _server(store) as port:
        status, headers, raw = _get(port, "/api/catalog-v2/manifest")
        assert status == 200
        assert json.loads(raw) == golden["manifest"]
        assert headers["ETag"] == crs._json_etag(golden["manifest"])

        scoped_status, scoped_headers, scoped_raw = _get(
            port, "/api/catalog-v2/manifest?country=br"
        )
        assert scoped_status == 200
        scoped = json.loads(scoped_raw)
        assert scoped["country"] == "BR"
        assert scoped_headers["ETag"] != headers["ETag"]
        assert scoped_headers["Cache-Control"] == headers["Cache-Control"]
        upper = _get(port, "/api/catalog-v2/manifest?country=BR")
        assert upper[2] == scoped_raw
        assert upper[1]["ETag"] == scoped_headers["ETag"]

        after = _get(port, "/api/catalog-v2/manifest")
        assert after[2] == raw
        assert after[1]["ETag"] == headers["ETag"]
        for descriptor in golden["manifest"]["chunks"]:
            assert "." not in descriptor["id"]
            chunk = _get(port, descriptor["path"])
            assert chunk[0] == 200
            assert chunk[2] == golden["chunks"][descriptor["id"]]
            assert chunk[1]["ETag"] == f'"{descriptor["sha256"]}"'


def test_scoped_chunks_are_served_and_do_not_cross_scopes(store):
    with _server(store) as port:
        manifest = json.loads(_get(port, "/api/catalog-v2/manifest?country=BR")[2])
        full = json.loads(_get(port, "/api/catalog-v2/manifest")[2])
        keys: list[str] = []
        for descriptor in manifest["chunks"]:
            status, headers, raw = _get(port, descriptor["path"])
            assert status == 200
            assert hashlib.sha256(raw).hexdigest() == descriptor["sha256"]
            assert headers["ETag"] == f'"{descriptor["sha256"]}"'
            body = json.loads(raw)
            assert body["run_id"] == manifest["run_id"]
            keys.extend(group["key"] for group in body["groups"])
        assert sorted(keys) == ["canal-a", "canal-b", "canal-d", "canal-e"]

        base = f"/api/catalog-v2/chunks/{manifest['run_id']}"
        scoped_id = manifest["chunks"][0]["id"]
        full_id = full["chunks"][0]["id"]
        # Id do recorte sem o prefixo, e id do catálogo inteiro com prefixo.
        assert _get(port, f"{base}/{scoped_id.partition('.')[2]}")[0] == 404
        assert _get(port, f"{base}/BR.{full_id}")[0] == 404
        # Mesmo chunk pedido como se fosse de outro país ou de outro run.
        assert _get(port, f"{base}/PT.{scoped_id.partition('.')[2]}")[0] == 404
        assert _get(port, f"/api/catalog-v2/chunks/outro-run/{scoped_id}")[0] == 404
        # Prefixo que não é um país em maiúsculas.
        assert _get(port, f"{base}/br.{scoped_id.partition('.')[2]}")[0] == 404
        assert _get(port, f"{base}/BRA.{scoped_id.partition('.')[2]}")[0] == 404


@pytest.mark.parametrize(
    "query", ["country=", "country=B", "country=BRA", "country=1x"]
)
def test_invalid_country_is_a_bad_request(store, query):
    with _server(store) as port:
        status, _headers, raw = _get(port, f"/api/catalog-v2/manifest?{query}")
    assert status == 400
    body = json.loads(raw)
    assert body["ok"] is False
    assert "duas letras" in body["error"]


def test_repeated_country_is_a_bad_request(store):
    with _server(store) as port:
        status, _headers, _raw = _get(
            port, "/api/catalog-v2/manifest?country=BR&country=PT"
        )
    assert status == 400


def test_scoped_manifest_etag_revalidates_with_304(store):
    with _server(store) as port:
        status, headers, _raw = _get(port, "/api/catalog-v2/manifest?country=BR")
        assert status == 200
        etag = headers["ETag"]
        revalidated = _get(
            port, "/api/catalog-v2/manifest?country=BR", {"If-None-Match": etag}
        )
        assert revalidated[0] == 304
        assert revalidated[2] == b""
        # O ETag de um recorte não vale para o catálogo inteiro nem para outro.
        assert _get(port, "/api/catalog-v2/manifest", {"If-None-Match": etag})[0] == 200
        other = _get(
            port, "/api/catalog-v2/manifest?country=US", {"If-None-Match": etag}
        )
        assert other[0] == 200
        assert json.loads(other[2])["country"] == "US"


def test_well_formed_country_without_cards_is_not_found_and_builds_nothing(
    store, monkeypatch
):
    monkeypatch.setattr(
        crs,
        "_catalog_v2_scoped_generation",
        lambda *_args: pytest.fail("país sem card não monta recorte"),
    )
    with _server(store) as port:
        for query in ("country=JP", "country=jp"):
            status, _headers, raw = _get(port, f"/api/catalog-v2/manifest?{query}")
            assert status == 404
            assert json.loads(raw) == {
                "ok": False,
                "error": "country_not_available",
                "country": "JP",
            }
        base = "/api/catalog-v2/chunks/run-pais-1"
        assert _get(port, f"{base}/JP.{'0' * 24}")[0] == 404
        # País com card, mas de um run que não é o vigente.
        assert _get(port, f"/api/catalog-v2/chunks/run-antigo/BR.{'0' * 24}")[0] == 404
    assert store._v2_scoped == {}
    with pytest.raises(crs.CatalogCountryNotAvailable):
        store.published_catalog_v2_scoped("JP")


def test_scoped_chunk_rebuilds_a_scope_evicted_from_the_cache(store):
    first = store.published_catalog_v2_scoped("BR")
    chunk_id = first["manifest"]["chunks"][0]["id"]
    store.published_catalog_v2_scoped("PT")
    store.published_catalog_v2_scoped("US")
    assert ("run-pais-1", "BR") not in store._v2_scoped
    # O aparelho ainda baixa os chunks do manifesto que recebeu.
    assert store.catalog_v2_chunk("run-pais-1", chunk_id) == first["chunks"][chunk_id]
    assert ("run-pais-1", "BR") in store._v2_scoped


def test_scoped_routes_keep_the_catalog_auth_gate(store, monkeypatch):
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("token-valido",))
    bearer = {crs.CATALOG_TOKEN_HEADER: "Bearer token-valido"}
    with _server(store) as port:
        assert _get(port, "/api/catalog-v2/manifest?country=BR")[0] == 401
        wrong = {crs.CATALOG_TOKEN_HEADER: "Bearer errado"}
        assert _get(port, "/api/catalog-v2/manifest?country=BR", wrong)[0] == 401
        status, _headers, raw = _get(
            port, "/api/catalog-v2/manifest?country=BR", bearer
        )
        assert status == 200
        path = json.loads(raw)["chunks"][0]["path"]
        assert _get(port, path)[0] == 401
        assert _get(port, path, bearer)[0] == 200


def test_scoped_manifest_unavailable_without_a_scoped_store():
    class Bare:
        def published_catalog_v2(self):
            return None

    with _server(Bare()) as port:
        status, _headers, raw = _get(port, "/api/catalog-v2/manifest?country=BR")
    assert status == 503
    assert json.loads(raw)["ok"] is False


def test_scoped_generation_is_built_once_and_bounded(store, monkeypatch):
    built: list[tuple[str, str]] = []
    real = crs._catalog_v2_scoped_generation

    def counting(generation, country):
        built.append((str(generation["run_id"]), country))
        return real(generation, country)

    monkeypatch.setattr(crs, "_catalog_v2_scoped_generation", counting)

    first = store.published_catalog_v2_scoped("BR")
    assert store.published_catalog_v2_scoped("BR") is first
    assert built == [("run-pais-1", "BR")]
    chunk_id = first["manifest"]["chunks"][0]["id"]
    assert store.catalog_v2_chunk("run-pais-1", chunk_id) == first["chunks"][chunk_id]
    assert built == [("run-pais-1", "BR")]

    store.published_catalog_v2_scoped("PT")
    store.published_catalog_v2_scoped("BR")
    # O terceiro país tira o menos usado (PT entrou antes do último uso de BR).
    store.published_catalog_v2_scoped("US")
    assert list(store._v2_scoped) == [("run-pais-1", "BR"), ("run-pais-1", "US")]
    assert len(store._v2_scoped) == crs.CATALOG_V2_SCOPED_MAX

    # Run novo: os recortes do anterior saem e o chunk antigo não é servido.
    store.test_state["run"] = "run-pais-2"
    renewed = store.published_catalog_v2_scoped("BR")
    assert renewed["run_id"] == "run-pais-2"
    assert list(store._v2_scoped) == [("run-pais-2", "BR")]
    assert store.catalog_v2_chunk("run-pais-1", chunk_id) is None


def test_scoped_generation_none_without_published_snapshot(monkeypatch):
    monkeypatch.setattr(crs.ChannelStore, "_mobile_catalog", lambda _self: None)
    instance = crs.ChannelStore()
    assert instance.published_catalog_v2_scoped("BR") is None
    assert instance.catalog_v2_chunk("run-x", "BR.abc") is None


def test_run_change_during_a_build_keeps_the_newer_scope(store, monkeypatch):
    real = crs._catalog_v2_scoped_generation
    newer = {"run_id": "run-pais-2", "country": "BR", "chunks": {}}

    def run_changes_while_building(generation, country):
        built = real(generation, country)
        # Entre a captura do run e a gravação, o run vigente trocou e outro
        # pedido já guardou o recorte do run novo.
        store.test_state["run"] = "run-pais-2"
        store._run_id = "run-pais-2"
        store._v2_scoped[("run-pais-2", "BR")] = newer
        return built

    monkeypatch.setattr(
        crs, "_catalog_v2_scoped_generation", run_changes_while_building
    )

    stale = store.published_catalog_v2_scoped("BR")

    # Quem pediu recebe o recorte do run que viu, mas ele não fica guardado.
    assert stale["run_id"] == "run-pais-1"
    assert list(store._v2_scoped) == [("run-pais-2", "BR")]
    assert store._v2_scoped[("run-pais-2", "BR")] is newer
    chunk_id = stale["manifest"]["chunks"][0]["id"]
    assert store.catalog_v2_chunk("run-pais-1", chunk_id) is None


def test_two_threads_asking_a_new_country_build_it_once(store, monkeypatch):
    real = crs._catalog_v2_scoped_generation
    started = threading.Event()
    release = threading.Event()
    builds: list[str] = []

    def slow(generation, country):
        builds.append(country)
        started.set()
        assert release.wait(5)
        return real(generation, country)

    monkeypatch.setattr(crs, "_catalog_v2_scoped_generation", slow)
    store.published_catalog_v2()
    results: list[dict] = []

    def ask():
        results.append(store.published_catalog_v2_scoped("BR"))

    first = threading.Thread(target=ask)
    first.start()
    assert started.wait(5)
    # Segundo aparelho chega com a montagem em curso: espera e reaproveita.
    second = threading.Thread(target=ask)
    second.start()
    release.set()
    first.join(5)
    second.join(5)
    assert builds == ["BR"]
    assert len(results) == 2
    assert results[0] is results[1]
    assert list(store._v2_scoped) == [("run-pais-1", "BR")]


def test_scoped_chunk_of_a_scope_replaced_by_a_newer_run_is_not_served(
    store, monkeypatch
):
    store.published_catalog_v2()
    monkeypatch.setattr(
        crs.ChannelStore,
        "published_catalog_v2_scoped",
        lambda _self, _country: {"run_id": "run-pais-2", "chunks": {}},
    )
    assert store.catalog_v2_chunk("run-pais-1", "BR.abc") is None
    monkeypatch.setattr(
        crs.ChannelStore, "published_catalog_v2_scoped", lambda _self, _country: None
    )
    assert store.catalog_v2_chunk("run-pais-1", "BR.abc") is None


def test_scoped_generation_waits_for_a_build_in_progress(store, monkeypatch):
    """Quem esperou a trava usa o recorte que o outro pedido acabou de montar."""
    ready = {"run_id": "run-pais-1", "country": "BR", "chunks": {}}
    store.published_catalog_v2()

    class LockThatFillsTheCache:
        def __enter__(self):
            store._v2_scoped[("run-pais-1", "BR")] = ready

        def __exit__(self, *_exc):
            return False

    store._v2_build_lock = LockThatFillsTheCache()
    monkeypatch.setattr(
        crs,
        "_catalog_v2_scoped_generation",
        lambda *_args: pytest.fail("não deveria montar de novo"),
    )
    assert store.published_catalog_v2_scoped("BR") is ready
    # Geração guardada com chunks malformados não vira resposta.
    ready["chunks"] = None
    assert store.catalog_v2_chunk("run-pais-1", "BR.abc") is None
    ready["chunks"] = {"BR.abc": "texto"}
    assert store.catalog_v2_chunk("run-pais-1", "BR.abc") is None


def test_refresh_drops_scoped_generations(tmp_path, monkeypatch):
    instance = crs.ChannelStore()
    instance._v2_scoped[("run-antigo", "BR")] = {"run_id": "run-antigo"}
    instance._path = tmp_path / "outro.m3u"
    instance.refresh()
    assert instance._v2_scoped == {}


# --- Ronda que remonta o v2 depois de uma publicação -------------------------


def _without_category(run_id: str, category: str) -> dict:
    payload = _payload(run_id)
    del payload["snapshot"]["groupsByCategory"][category]
    return payload


def _count_builds(monkeypatch):
    full: list[str] = []
    scoped: list[tuple[str, str]] = []
    real_full = crs._catalog_v2_generation
    real_scoped = crs._catalog_v2_scoped_generation

    def counting_full(payload, omitted):
        full.append(str(payload["run_id"]))
        return real_full(payload, omitted)

    def counting_scoped(generation, country):
        scoped.append((str(generation["run_id"]), country))
        return real_scoped(generation, country)

    monkeypatch.setattr(crs, "_catalog_v2_generation", counting_full)
    monkeypatch.setattr(crs, "_catalog_v2_scoped_generation", counting_scoped)
    return full, scoped


def test_warm_builds_nothing_before_any_device_asked_for_v2(store, monkeypatch):
    full, scoped = _count_builds(monkeypatch)
    assert store.warm_catalog_v2() is False
    assert full == []
    assert scoped == []
    assert store._v2_generations == {}


def test_warm_rebuilds_the_run_and_the_asked_scopes_after_a_publication(
    store, monkeypatch
):
    full, scoped = _count_builds(monkeypatch)
    store.published_catalog_v2_scoped("BR")
    assert (full, scoped) == (["run-pais-1"], [("run-pais-1", "BR")])

    # Mesmo run: a ronda não remonta nada.
    assert store.warm_catalog_v2() is True
    assert (full, scoped) == (["run-pais-1"], [("run-pais-1", "BR")])

    store.test_state["run"] = "run-pais-2"
    assert store.warm_catalog_v2() is True
    assert full == ["run-pais-1", "run-pais-2"]
    assert scoped == [("run-pais-1", "BR"), ("run-pais-2", "BR")]

    # O pedido do aparelho depois da ronda já encontra tudo pronto.
    with _server(store) as port:
        status, _headers, raw = _get(port, "/api/catalog-v2/manifest?country=BR")
    assert status == 200
    assert json.loads(raw)["run_id"] == "run-pais-2"
    assert full == ["run-pais-1", "run-pais-2"]
    assert scoped == [("run-pais-1", "BR"), ("run-pais-2", "BR")]


def test_warm_without_scope_requests_rebuilds_only_the_full_catalog(store, monkeypatch):
    full, scoped = _count_builds(monkeypatch)
    store.published_catalog_v2()
    store.test_state["run"] = "run-pais-2"
    assert store.warm_catalog_v2() is True
    assert full == ["run-pais-1", "run-pais-2"]
    assert scoped == []


def test_warm_remembers_only_the_last_asked_countries(store, monkeypatch):
    _full, scoped = _count_builds(monkeypatch)
    for country in ("BR", "PT", "US"):
        store.published_catalog_v2_scoped(country)
    # País sem card não entra na lista da ronda.
    with pytest.raises(crs.CatalogCountryNotAvailable):
        store.published_catalog_v2_scoped("JP")
    assert list(store._v2_scope_recent) == ["PT", "US"]

    store.test_state["run"] = "run-pais-2"
    scoped.clear()
    assert store.warm_catalog_v2() is True
    assert scoped == [("run-pais-2", "PT"), ("run-pais-2", "US")]


def test_warm_skips_a_country_missing_from_the_new_run(store, monkeypatch):
    _full, scoped = _count_builds(monkeypatch)
    store.published_catalog_v2_scoped("FR")
    store.published_catalog_v2_scoped("BR")

    store.test_state["run"] = "run-pais-2"
    store.test_state["payload"] = lambda run: _without_category(run, "internacional")
    scoped.clear()
    assert store.warm_catalog_v2() is True
    assert scoped == [("run-pais-2", "BR")]
    # FR continua na lista: volta a ser montado quando reaparecer.
    assert list(store._v2_scope_recent) == ["FR", "BR"]


def test_warm_reports_false_without_a_published_snapshot(store):
    store.published_catalog_v2()
    store.test_state["run"] = "run-pais-2"
    store.test_state["payload"] = lambda _run: None
    assert store.warm_catalog_v2() is False


def test_warm_loop_survives_an_error_and_stops_on_shutdown(monkeypatch, capsys):
    calls: list[int] = []

    class Flaky:
        def warm_catalog_v2(self):
            calls.append(len(calls))
            if len(calls) == 1:
                raise RuntimeError("playlist ilegível")
            crs._server_shutting_down.set()
            return True

    monkeypatch.setattr(crs, "CATALOG_V2_WARM_INTERVAL", 0.01)
    monkeypatch.setattr(crs, "_server_shutting_down", threading.Event())
    crs._catalog_v2_warm_loop(Flaky())
    assert calls == [0, 1]
    assert "ronda do v2 falhou: RuntimeError: playlist ilegível" in (
        capsys.readouterr().err
    )


def test_idle_warm_round_checks_the_playlist_once_and_builds_nothing(
    store, monkeypatch
):
    store.published_catalog_v2_scoped("BR")
    store.published_catalog_v2_scoped("FR")
    # FR some do run novo; BR fica. Depois da primeira ronda nada está pendente.
    store.test_state["run"] = "run-pais-2"
    store.test_state["payload"] = lambda run: _without_category(run, "internacional")
    assert store.warm_catalog_v2() is True

    full, scoped = _count_builds(monkeypatch)
    refreshes: list[int] = []
    fake_refresh = crs.ChannelStore._sync

    def counting_refresh(self):
        refreshes.append(1)
        fake_refresh(self)

    monkeypatch.setattr(crs.ChannelStore, "_sync", counting_refresh)
    assert store.warm_catalog_v2() is True
    assert refreshes == [1]
    assert (full, scoped) == ([], [])


def _build_lines(capsys) -> list[str]:
    return [
        line.split(", ")[0] + ", " + line.split(", ")[1]
        for line in capsys.readouterr().err.splitlines()
        if line.startswith("[catalog] v2 montado")
    ]


def test_each_build_logs_who_triggered_it_and_the_run_and_scope(store, capsys):
    store.published_catalog_v2_scoped("BR")
    assert _build_lines(capsys) == [
        "[catalog] v2 montado pelo pedido: run run-pais, escopo completo",
        "[catalog] v2 montado pelo pedido: run run-pais, escopo BR",
    ]

    # Ronda sem nada a fazer não escreve nada.
    assert store.warm_catalog_v2() is True
    assert _build_lines(capsys) == []

    store.test_state["run"] = "run-pais-2"
    assert store.warm_catalog_v2() is True
    assert _build_lines(capsys) == [
        "[catalog] v2 montado pela ronda: run run-pais, escopo completo",
        "[catalog] v2 montado pela ronda: run run-pais, escopo BR",
    ]

    # Depois da ronda, a montagem de outro país volta a ser do pedido.
    store.published_catalog_v2_scoped("PT")
    assert _build_lines(capsys) == [
        "[catalog] v2 montado pelo pedido: run run-pais, escopo PT",
    ]


def test_build_log_carries_the_elapsed_time(store, capsys, monkeypatch):
    ticks = iter([10.0, 10.25])
    monkeypatch.setattr(crs.time, "perf_counter", lambda: next(ticks))
    store.published_catalog_v2()
    assert capsys.readouterr().err.splitlines() == [
        "[catalog] v2 montado pelo pedido: run run-pais, escopo completo, 250 ms"
    ]


def test_warm_round_that_fails_gives_the_next_build_back_to_the_request(
    store, capsys, monkeypatch
):
    store.published_catalog_v2()
    store.test_state["run"] = "run-pais-2"

    def broken(_payload, _omitted):
        raise RuntimeError("geração quebrada")

    real = crs._catalog_v2_generation
    monkeypatch.setattr(crs, "_catalog_v2_generation", broken)
    with pytest.raises(RuntimeError):
        store.warm_catalog_v2()
    monkeypatch.setattr(crs, "_catalog_v2_generation", real)
    capsys.readouterr()
    store.published_catalog_v2()
    assert _build_lines(capsys) == [
        "[catalog] v2 montado pelo pedido: run run-pais, escopo completo",
    ]


def test_manifest_miss_logs_exclusive_phases_once(store, monkeypatch, capsys):
    now = [0.0]
    monkeypatch.setattr(crs.time, "perf_counter", lambda: now[0])

    def delayed(fn, seconds):
        def call(*args, **kwargs):
            now[0] += seconds
            return fn(*args, **kwargs)

        return call

    class SlowLock:
        def __enter__(self):
            now[0] += 0.125

        def __exit__(self, *args):
            pass

    store._v2_build_lock = SlowLock()
    monkeypatch.setattr(store, "_sync", delayed(store._sync, 0.25))
    monkeypatch.setattr(
        store, "_build_catalog_v2", delayed(store._build_catalog_v2, 0.5)
    )
    monkeypatch.setattr(
        crs,
        "_catalog_v2_scoped_generation",
        delayed(crs._catalog_v2_scoped_generation, 0.25),
    )
    monkeypatch.setattr(crs, "_json_etag", delayed(crs._json_etag, 0.125))
    with _server(store) as port:
        for _ in range(2):
            assert _get(port, "/api/catalog-v2/manifest?country=BR")[0] == 200
    assert [
        line for line in capsys.readouterr().err.splitlines() if "manifesto v2" in line
    ] == [
        "[catalog] manifesto v2: locks 250 ms, snapshot 250 ms, montagem 750 ms, serialização 125 ms"
    ]


def test_manifest_waiting_for_another_builder_logs_only_wait(
    store, monkeypatch, capsys
):
    now = [0.0]
    monkeypatch.setattr(crs.time, "perf_counter", lambda: now[0])

    class FinishBuild:
        def __enter__(self):
            now[0] += 1
            store._v2_generations["run-pais-1"] = {"manifest": {"ready": True}}

        def __exit__(self, *args):
            pass

    store._v2_build_lock = FinishBuild()
    with _server(store) as port:
        status, _, raw = _get(port, "/api/catalog-v2/manifest")
    assert status == 200 and json.loads(raw) == {"ready": True}
    assert (
        "manifesto v2: locks 1000 ms, snapshot 0 ms, montagem 0 ms, serialização 0 ms"
        in capsys.readouterr().err
    )


def test_catalog_v3_http(tmp_path, monkeypatch, store):
    import gzip

    pointer = tmp_path / "current.json"
    monkeypatch.setattr(crs, "CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr(crs, "SNAPSHOTS_DIR", tmp_path)
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ())
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    _, token = crs.device_tokens.create(tmp_path, "tv", ("catalog",))
    _, prefs = crs.device_tokens.create(tmp_path, "outro", ("preferences",))
    pointer.write_text('{"run_id":"a"}')
    base = tmp_path / "a/derived/catalog-v3"
    (base / "BR").mkdir(parents=True)
    data = gzip.compress(b"{}", mtime=1)
    digest = hashlib.sha256(b"{}").hexdigest()
    (base / "BR" / f"{digest}.json.gz").write_bytes(data)
    (base / "BR/manifest.json").write_bytes(b'{"country":"BR"}')
    (base / "manifest.json").write_bytes(b'{"country":""}')
    manifest = "/api/catalog-v3/manifest"
    part = "/api/catalog-v3/parts/" + digest
    auth = {crs.CATALOG_TOKEN_HEADER: f"Bearer {token}", "Accept-Encoding": "gzip"}
    with _server(store) as port:

        def head(path, headers):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("HEAD", path, headers=headers)
                response = conn.getresponse()
                assert response.read() == b""
                return response.status, dict(response.getheaders())
            finally:
                conn.close()

        assert _get(port, manifest)[0] == head(part, {})[0] == 401
        assert head("/api/status", {})[0] == 501
        assert head(manifest, {crs.CATALOG_TOKEN_HEADER: f"Bearer {prefs}"})[0] == 401
        status, headers, body = _get(port, manifest, auth)
        assert status == 200 and body == b'{"country":""}'
        tag = headers["ETag"]
        assert tag == '"' + hashlib.sha256(body).hexdigest() + '"'
        assert head(manifest, auth)[1]["ETag"] == tag
        conditional = {"If-None-Match": tag}
        assert head(manifest, auth | conditional)[0] == 304
        assert _get(port, manifest, conditional)[0] == 401
        status, headers, body = _get(port, manifest, auth | conditional)
        assert (status, headers["ETag"], body) == (304, tag, b"")
        assert (
            _get(port, manifest + "?country=br", auth | conditional)[2]
            == b'{"country":"BR"}'
        )
        assert _get(port, manifest + "?country=JP", auth)[0] == 404
        # AUD-53: só o país publicado conta como demanda do próximo pacote.
        assert list(store._v2_scope_recent) == ["BR"]
        assert _get(port, manifest + "?country=../", auth)[0] == 400
        assert _get(port, part, auth)[0] == 404
        assert _get(port, part + "/../manifest", auth)[0] == 400
        scoped = part + "?country=BR"
        assert head(scoped, auth)[1]["Content-Length"] == str(len(data))
        assert _get(port, scoped, auth | {"Accept-Encoding": "gzip;q=0"})[0] == 406
        pointer.write_text('{"run_id":"b"}')
        assert _get(port, manifest, auth | conditional)[0] == 404
        status, headers, body = _get(port, scoped, auth)
        assert status == 200 and body == data
        assert headers["Content-Encoding"] == "gzip"
        assert "immutable" in headers["Cache-Control"]
        assert (
            "catalog_snapshot_v3"
            in json.loads(_get(port, "/api/state")[2])["capabilities"]
        )


@pytest.mark.parametrize(
    ("header", "accepted"),
    [
        ("br, GZIP ; q=0.5", True),
        ("gzip;q=1.0", True),
        ("deflate,gzip", True),
        ("", False),
        ("br", False),
        ("gzip;q=0.000", False),
        ("x-gzip", False),
    ],
)
def test_accept_encoding_honours_the_weight(header: str, accepted: bool) -> None:
    handler = SimpleNamespace(headers={"Accept-Encoding": header})
    assert crs._accepts_gzip(handler) is accepted


def test_warm_fills_pending_country_after_full_catalog_is_already_ready(
    store, monkeypatch
):
    full, scoped = _count_builds(monkeypatch)
    store.published_catalog_v2_scoped("BR")
    store.test_state["run"] = "run-pais-2"
    store.published_catalog_v2()
    assert store.warm_catalog_v2()
    assert full == ["run-pais-1", "run-pais-2"]
    assert scoped == [("run-pais-1", "BR"), ("run-pais-2", "BR")]


def test_warm_loop_never_loads_catalog_after_shutdown(monkeypatch):
    shutdown = threading.Event()
    shutdown.set()
    monkeypatch.setattr(crs, "_server_shutting_down", shutdown)
    calls = []
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "warm_catalog_v2", lambda: calls.append("warm"))
    crs._catalog_v2_warm_loop(store)
    assert calls == []
