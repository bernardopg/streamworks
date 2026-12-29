"""ADD-01..ADD-03: contrato, busca com guarda de SSRF, registro e agregador.

Tudo aqui é sintético: o addon de teste é um dicionário de respostas ou um
servidor HTTP local. Nenhum addon real, URL de fonte ou credencial.
"""

from __future__ import annotations

import argparse
import json
import stat
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote

import addon_contract
import addon_fetch
import addon_hub
import addon_registry
import control_room_server as crs
import iptv_ops
import pytest
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from addon_registry import AddonNeedsConfiguration, AddonNotFound, AddonRegistry
from test_control_room_http_contracts import request, server_for

VECTORS = Path(__file__).parent / "fixtures" / "addons"
BASE = "https://addon.exemplo.invalid/cfg-SEGREDO123"
SECRET = "SEGREDO123"


def manifest(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "org.exemplo.sintetico",
        "version": "1.0.0",
        "name": "Addon Sintético",
        "resources": ["catalog", "meta", "stream", "subtitles"],
        "types": ["movie", "series"],
        "catalogs": [
            {
                "type": "movie",
                "id": "destaques",
                "name": "Destaques",
                "extra": [
                    {"name": "search"},
                    {"name": "genre", "options": ["Ação"]},
                    {"name": "skip"},
                ],
            },
            {
                "type": "series",
                "id": "busca",
                "name": "Busca",
                "extra": [{"name": "search", "isRequired": True}],
            },
        ],
    }
    data.update(changes)
    return data


class FakeNet:
    """Addons sintéticos: ``url -> resposta`` (dict, bytes, exceção ou função)."""

    def __init__(self) -> None:
        self.routes: dict[str, Any] = {}
        self.calls: list[str] = []
        self.max_age: int | None = None

    def add(self, base: str, document: dict[str, Any], **resources: Any) -> None:
        self.routes[f"{base}/manifest.json"] = document
        for path, body in resources.items():
            self.routes[f"{base}/{path}"] = body

    def __call__(
        self, url: str, *, limit: int, timeout: float
    ) -> tuple[bytes, int | None]:
        self.calls.append(url)
        body = self.routes.get(url, AddonFetchError("http_404"))
        if callable(body):
            body = body()
        if isinstance(body, Exception):
            raise body
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return raw, self.max_age


@pytest.fixture
def net() -> FakeNet:
    return FakeNet()


@pytest.fixture
def hub(tmp_path: Path, net: FakeNet) -> Iterator[addon_hub.AddonHub]:
    registry = AddonRegistry(tmp_path, fetch=net)
    instance = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    yield instance
    instance.close()


# -- contrato -----------------------------------------------------------------


def _vectors(name: str, key: str) -> list[dict[str, Any]]:
    return json.loads((VECTORS / name).read_text(encoding="utf-8"))[key]


@pytest.mark.parametrize(
    "vector",
    _vectors("manifest_vectors.json", "manifests"),
    ids=lambda vector: vector["name"],
)
def test_manifest_vectors(vector: dict[str, Any]) -> None:
    if not vector["valid"]:
        with pytest.raises(AddonContractError, match=vector["error"]):
            addon_contract.parse_manifest(vector["manifest"])
        return
    parsed = addon_contract.parse_manifest(json.dumps(vector["manifest"]))
    expect = vector["expect"]
    assert parsed["id"] == expect["id"]
    assert len(parsed["catalogs"]) == expect["catalogs"]
    assert [item["name"] for item in parsed["resources"]] == expect["resources"]
    assert (parsed["adult"], parsed["p2p"], parsed["configurable"]) == (
        expect["adult"],
        expect["p2p"],
        expect["configurable"],
    )
    for field in ("logo", "name", "description"):
        if field in expect:
            assert parsed[field] == expect[field]


@pytest.mark.parametrize(
    "vector",
    _vectors("stream_vectors.json", "streams"),
    ids=lambda vector: vector["name"],
)
def test_stream_vectors(vector: dict[str, Any]) -> None:
    assert addon_contract.classify_stream(vector["stream"]) == vector["kind"]
    parsed = addon_contract.parse_stream(vector["stream"])
    if not vector["kind"]:
        assert parsed is None
        return
    assert parsed is not None and parsed["kind"] == vector["kind"]
    expect = vector.get("expect")
    if expect:
        assert parsed["name"] == expect["name"]
        assert parsed["title"] == expect["title"]
        assert parsed["headers"] == expect["headers"]
        assert parsed["not_web_ready"] is expect["not_web_ready"]
        assert parsed["size"] == expect["size"]
        assert len(parsed["subtitles"]) == expect["subtitles"]


def test_manifest_size_and_shape_limits() -> None:
    padding = "x" * addon_contract.MANIFEST_MAX_BYTES
    with pytest.raises(AddonContractError, match="maior que o limite"):
        addon_contract.parse_manifest(json.dumps(manifest(description=padding)))
    with pytest.raises(AddonContractError, match="JSON válido"):
        addon_contract.parse_manifest(b"\xff\xfe")
    with pytest.raises(AddonContractError, match="objeto JSON"):
        addon_contract.parse_manifest("[]")
    parsed = addon_contract.parse_manifest(manifest(description="a\x00b   c" * 200))
    assert len(parsed["description"]) == 500 and "\x00" not in parsed["description"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (f"{BASE}/manifest.json", BASE),
        (f"{BASE}/", BASE),
        (
            "stremio://Addon.Exemplo.invalid/manifest.json",
            "https://addon.exemplo.invalid",
        ),
        ("https://addon.exemplo.invalid:443/x", "https://addon.exemplo.invalid/x"),
        ("http://lan.exemplo.invalid:7000", "http://lan.exemplo.invalid:7000"),
        ("https://[2001:db8::1]:8443/a", "https://[2001:db8::1]:8443/a"),
    ],
)
def test_normalize_base_url(raw: str, expected: str) -> None:
    assert addon_contract.normalize_base_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "ftp://addon.exemplo.invalid",
        "https://",
        "https://user:senha@addon.exemplo.invalid",
        "https://addon.exemplo.invalid/a?token=1",
        "https://addon.exemplo.invalid/a#x",
        "https://addon.exemplo.invalid/a b",
        "https://addon.exemplo.invalid:99999",
        "https://" + "a" * 5000,
    ],
)
def test_normalize_base_url_refuses(raw: object) -> None:
    with pytest.raises(AddonContractError):
        addon_contract.normalize_base_url(raw)


def test_resource_url_and_support_rules() -> None:
    url = addon_contract.resource_url(
        BASE, "catalog", "movie", "top", {"search": "a b/c", "skip": "100", "x": "1"}
    )
    assert url == f"{BASE}/catalog/movie/top/search=a%20b%2Fc&skip=100.json"
    assert (
        addon_contract.resource_url(BASE, "stream", "series", "tt1:2:3")
        == f"{BASE}/stream/series/tt1:2:3.json"
    )
    for args in [
        ("eval", "movie", "x"),
        ("stream", "radio", "x"),
        ("stream", "movie", "a/b"),
    ]:
        with pytest.raises(AddonContractError):
            addon_contract.resource_url(BASE, *args)

    parsed = addon_contract.parse_manifest(
        manifest(
            resources=[
                {"name": "stream", "types": ["movie"], "idPrefixes": ["tt"]},
                "meta",
            ],
            idPrefixes=["sx:"],
        )
    )
    assert addon_contract.supports(parsed, "stream", "movie", "tt123")
    assert not addon_contract.supports(parsed, "stream", "movie", "sx:1")
    assert not addon_contract.supports(parsed, "stream", "series", "tt123")
    assert addon_contract.supports(parsed, "meta", "series", "sx:1")
    assert not addon_contract.supports(parsed, "meta", "series", "tt1")
    assert not addon_contract.supports(parsed, "subtitles", "movie", "tt1")
    open_manifest = addon_contract.parse_manifest(manifest())
    assert addon_contract.supports(open_manifest, "stream", "movie", "qualquer")


def test_clear_keys_are_validated_as_a_whole() -> None:
    """ADD-18: KID e chave com 32 hexadecimais; um par ruim invalida tudo."""
    # Valores sintéticos montados por repetição: um literal de 32 hexadecimais
    # ao lado de "key" dispara o detector de segredos.
    kid, key = "0a" * 16, "f5" * 16
    assert addon_contract.clear_keys({kid.upper(): f" {key} "}) == {kid: key}
    for bad in (
        None,
        {},
        {kid: "curta"},
        {"zz" * 16: key},
        {kid: key, "x": "y"},
        {kid: 7},
        {7: key},
        {f"{n:032x}": key for n in range(9)},
    ):
        assert addon_contract.clear_keys(bad) == {}
    assert addon_contract.parse_clear_key(f"{kid}:{key}") == {kid: key}
    other = "11" * 16
    assert addon_contract.parse_clear_key(f"{kid}:{key}, {other}:{key}") == {
        kid: key,
        other: key,
    }
    for bad_text in ("", kid, f"{kid}:", f"{kid}:{key},lixo", None):
        assert addon_contract.parse_clear_key(bad_text) == {}
    stream = addon_contract.parse_stream(
        {
            "url": "https://dash.exemplo.invalid/a.mpd",
            "behaviorHints": {"clearKeys": {kid: key}},
        }
    )
    assert stream is not None and stream["clear_keys"] == {kid: key}
    plain = addon_contract.parse_stream({"url": "https://x.exemplo.invalid/a.m3u8"})
    assert plain is not None and plain["clear_keys"] == {}


def test_catalog_meta_and_subtitles_drop_invalid_items() -> None:
    items = addon_contract.parse_catalog(
        {
            "metas": [
                {
                    "id": "sx:1",
                    "type": "movie",
                    "name": "Um",
                    "poster": "http://x/p.jpg",
                },
                {
                    "id": "sx:2",
                    "type": "movie",
                    "name": "Dois",
                    "poster": "https://img.exemplo.invalid/p.jpg",
                    "posterShape": "landscape",
                    "releaseInfo": 2024,
                    "imdbRating": 7.5,
                    "genres": ["Drama", "Drama", 3],
                },
                {"id": "sx:1", "type": "movie", "name": "Repetido"},
                {"id": "a/b", "type": "movie", "name": "Id com barra"},
                {"id": "sx:3", "type": "radio", "name": "Tipo estranho"},
                {"id": "sx:4", "type": "movie"},
                "lixo",
            ]
        }
    )
    assert [item["id"] for item in items] == ["sx:1", "sx:2"]
    # ADD-17: pôster ``http`` passa (o Hub pede pelo proxy de imagens).
    assert items[0]["poster"] == "http://x/p.jpg"
    assert items[0]["poster_shape"] == "poster"
    for bad in ("ftp://x/p.jpg", "http:///p.jpg", "http://x/a b.jpg", 7, "x" * 9000):
        assert addon_contract.image_url(bad) == ""
    assert addon_contract.image_url("http://[::1") == ""
    assert items[1]["release_info"] == "2024" and items[1]["imdb_rating"] == "7.5"
    assert items[1]["genres"] == ["Drama"]
    assert addon_contract.parse_catalog({"metas": "x"}) == []

    meta = addon_contract.parse_meta(
        {
            "meta": {
                "id": "sx:9",
                "type": "series",
                "name": "Série",
                "videos": [
                    {"id": "sx:9:1:1", "title": "Piloto", "season": 1, "episode": 1},
                    {"id": "sx:9:1:1", "title": "Repetido"},
                    {"id": "sx:9:1:2", "name": "Dois", "season": True, "episode": -1},
                    {"title": "sem id"},
                    7,
                ],
            }
        }
    )
    assert meta is not None and [video["id"] for video in meta["videos"]] == [
        "sx:9:1:1",
        "sx:9:1:2",
    ]
    assert meta["videos"][1]["title"] == "Dois" and meta["videos"][1]["season"] is None
    assert addon_contract.parse_meta({"meta": None}) is None

    subtitles = addon_contract.parse_subtitles(
        {
            "subtitles": [
                {"id": 7, "url": "https://s.exemplo.invalid/a.vtt", "lang": "POR"},
                {"url": "https://s.exemplo.invalid/a.vtt", "lang": "por"},
                {"url": "https://s.exemplo.invalid/b.vtt"},
                "x",
            ]
        }
    )
    assert subtitles == [
        {
            "id": "7",
            "url": "https://s.exemplo.invalid/a.vtt",
            "lang": "por",
            "label": "Português",
        }
    ]


def test_parsers_survive_garbage() -> None:
    """Fuzz barato: nenhuma entrada estranha vira exceção não tratada."""
    garbage: list[Any] = [
        None,
        0,
        True,
        "",
        [],
        {},
        [[]],
        {"a": {"b": []}},
        "x" * 300,
        {"url": 3},
        {"id": []},
        float("nan"),
    ]
    keys = ["id", "type", "name", "url", "infoHash", "resources", "catalogs", "extra"]
    for value in garbage:
        for key in keys:
            document = {key: value, "metas": [value, {key: value}], "meta": value}
            document.update(streams=[value, {key: value}], subtitles=[{key: value}])
            assert isinstance(addon_contract.parse_catalog(document), list)
            assert isinstance(addon_contract.parse_streams(document), list)
            assert isinstance(addon_contract.parse_subtitles(document), list)
            addon_contract.parse_meta(document)
            try:
                addon_contract.parse_manifest(manifest(**{key: value}))
            except AddonContractError:
                pass
    limited = addon_contract.parse_streams(
        {"streams": [{"url": f"https://c.exemplo.invalid/{n}"} for n in range(300)]}
    )
    assert len(limited) == addon_contract.MAX_STREAMS


# -- rede ---------------------------------------------------------------------


def _resolver(*addresses: str):
    return lambda _host, _port: list(addresses)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "192.168.1.9",
        "169.254.1.1",
        "100.64.0.7",
        "::1",
        "fd00::1",
    ],
)
def test_private_addresses_are_blocked(address: str) -> None:
    with pytest.raises(AddonFetchError) as error:
        addon_fetch.checked_address(
            "https://addon.exemplo.invalid/x",
            allowed=frozenset(),
            resolver=_resolver("93.184.216.34", address),
        )
    assert error.value.category == "blocked"


def test_checked_address_rules() -> None:
    public = _resolver("93.184.216.34")
    assert addon_fetch.checked_address(
        "https://addon.exemplo.invalid/x", allowed=frozenset(), resolver=public
    ) == ("addon.exemplo.invalid", 443, ["93.184.216.34"], True)
    # ``::ffff:10.0.0.1`` é rede privada disfarçada de IPv6.
    for url, resolver in [
        ("http://addon.exemplo.invalid/x", public),
        ("ftp://addon.exemplo.invalid/x", public),
        ("https:///x", public),
        ("https://addon.exemplo.invalid:99999/x", public),
        ("https://addon.exemplo.invalid/x", _resolver("::ffff:10.0.0.1")),
        ("https://addon.exemplo.invalid/x", _resolver("não é ip")),
    ]:
        with pytest.raises(AddonFetchError) as error:
            addon_fetch.checked_address(url, allowed=frozenset(), resolver=resolver)
        assert error.value.category == "blocked"

    def failing(_host: str, _port: int) -> list[str]:
        raise OSError("sem dns")

    for resolver in (failing, _resolver()):
        with pytest.raises(AddonFetchError) as error:
            addon_fetch.checked_address(
                "https://addon.exemplo.invalid/x",
                allowed=frozenset(),
                resolver=resolver,
            )
        assert error.value.category == "network"
    # IPv4 vem antes de IPv6, na ordem do resolvedor dentro de cada família.
    mixed = _resolver("2606:4700::1", "93.184.216.34", "2606:4700::2", "93.184.216.35")
    assert addon_fetch.checked_address(
        "https://addon.exemplo.invalid/x", allowed=frozenset(), resolver=mixed
    )[2] == ["93.184.216.34", "93.184.216.35", "2606:4700::1", "2606:4700::2"]
    # Host liberado pelo dono: http e rede privada passam.
    assert addon_fetch.checked_address(
        "http://nas.lan:7000/x",
        allowed=frozenset({"nas.lan"}),
        resolver=_resolver("10.0.0.5"),
    ) == ("nas.lan", 7000, ["10.0.0.5"], False)


def test_allowed_hosts_and_cache_control(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", " NAS.lan, 127.0.0.1  outro ")
    assert addon_fetch.allowed_hosts() == {"nas.lan", "127.0.0.1", "outro"}
    assert addon_fetch.allowed_hosts("") == frozenset()
    assert addon_fetch.parse_max_age(None) is None
    assert addon_fetch.parse_max_age("public") is None
    assert addon_fetch.parse_max_age("public, max-age=120") == 120
    assert addon_fetch.parse_max_age("no-store, max-age=120") == 0
    assert addon_fetch.error_message("http_503") == "o addon respondeu HTTP 503"
    assert (
        addon_fetch.error_message("desconhecida")
        == addon_fetch.ERROR_MESSAGES["network"]
    )
    assert addon_fetch._resolve("127.0.0.1", 80) == ["127.0.0.1"]


class _AddonHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path.startswith("/to/"):
            # Outro host e outra porta: um salto para fora desta origem.
            self.send_response(307)
            # Só dígitos entram no cabeçalho: nada do pedido vai cru para ele.
            port = int(self.path[4:])
            self.send_header("Location", f"http://localhost:{port}/manifest.json")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/redirect-out":
            self.send_response(302)
            self.send_header("Location", "http://outro.exemplo.invalid/x")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/hop"):
            count = int(self.path[4:] or 0)
            target = "/manifest.json" if count == 0 else f"/hop{count - 1}"
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/missing":
            self.send_error(404)
            return
        if self.path == "/slow":
            time.sleep(0.5)
        body = b"x" * 5000 if self.path == "/big" else json.dumps(manifest()).encode()
        self.send_response(200)
        self.send_header("Cache-Control", "max-age=60")
        if self.path != "/stream":
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def local_addon() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _AddonHandler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_fetch_against_a_local_synthetic_addon(local_addon: str) -> None:
    allowed = frozenset({"127.0.0.1"})

    def get(path: str, **kwargs: Any) -> tuple[bytes, int | None]:
        options = {"limit": 4096, "timeout": 5.0, "allowed": allowed, **kwargs}
        return addon_fetch.fetch(f"{local_addon}{path}", **options)

    body, max_age = get("/manifest.json?x=1")
    assert json.loads(body)["id"] == "org.exemplo.sintetico" and max_age == 60
    # Redirecionamento é seguido, e cada salto é conferido como o primeiro:
    # para outra origem liberada passa; para host não liberado, é bloqueado.
    assert json.loads(get("/hop1")[0])["id"] == "org.exemplo.sintetico"
    port = local_addon.rsplit(":", 1)[1]
    both = frozenset({"127.0.0.1", "localhost"})
    assert (
        json.loads(get(f"/to/{port}", allowed=both)[0])["id"] == "org.exemplo.sintetico"
    )
    for path, category, kwargs in [
        (f"/to/{port}", "blocked", {}),
        ("/redirect-out", "blocked", {}),
        ("/hop9", "redirect", {}),
        ("/missing", "http_404", {}),
        ("/big", "too_large", {}),
        ("/stream", "too_large", {"limit": 10}),
        ("/slow", "timeout", {"timeout": 0.1}),
        ("/manifest.json", "blocked", {"allowed": frozenset()}),
    ]:
        with pytest.raises(AddonFetchError) as error:
            get(path, **kwargs)
        assert error.value.category == category, path

    ticks = iter([0.0, 10.0])
    with pytest.raises(AddonFetchError) as error:
        get("/manifest.json", clock=lambda: next(ticks))
    assert error.value.category == "timeout"
    slow_clock = iter([0.0, 0.0, 99.0])
    with pytest.raises(AddonFetchError) as error:
        get("/manifest.json", clock=lambda: next(slow_clock))
    assert error.value.category == "timeout"
    with pytest.raises(AddonFetchError) as error:
        addon_fetch.fetch(
            "http://127.0.0.1:1/x", limit=10, timeout=2.0, allowed=allowed
        )
    assert error.value.category == "network"
    # Primeiro endereço sem resposta (IPv6 sem rota): vale o seguinte.
    body, _ = addon_fetch.fetch(
        f"{local_addon}/manifest.json",
        limit=4096,
        timeout=5.0,
        allowed=allowed,
        resolver=lambda _host, _port: ["127.0.0.2", "127.0.0.1"],
    )
    assert json.loads(body)["id"] == "org.exemplo.sintetico"


# -- registro -----------------------------------------------------------------


def test_install_persists_and_never_exposes_the_url(
    tmp_path: Path, net: FakeNet
) -> None:
    net.add(BASE, manifest())
    registry = AddonRegistry(tmp_path, fetch=net, clock=lambda: 1_000_000.0)

    installed = registry.install(f"{BASE}/manifest.json")

    assert installed["id"] == "org.exemplo.sintetico" and installed["enabled"] is True
    assert installed["health"] == "ok" and installed["catalogs"] == 2
    assert SECRET not in json.dumps(registry.public_list())
    assert stat.S_IMODE(registry.db_path.stat().st_mode) == 0o600
    # Outro processo (reinício) enxerga o mesmo estado.
    reopened = AddonRegistry(tmp_path, fetch=net)
    assert reopened.get("org.exemplo.sintetico").url == BASE
    # Reinstalar com outra configuração troca a URL e mantém a posição.
    other = "https://addon.exemplo.invalid/cfg-OUTRO"
    net.add(other, manifest(version="1.1.0"))
    assert registry.install(other)["version"] == "1.1.0"
    assert [addon.url for addon in registry.all()] == [other]


def test_install_refuses_bad_addons_with_portuguese_messages(
    tmp_path: Path, net: FakeNet
) -> None:
    registry = AddonRegistry(tmp_path, fetch=net)
    with pytest.raises(AddonContractError, match="HTTP 404"):
        registry.install(BASE)
    net.routes[f"{BASE}/manifest.json"] = AddonFetchError("blocked")
    with pytest.raises(AddonContractError, match="bloqueado") as error:
        registry.install(BASE)
    assert SECRET not in str(error.value)
    net.add(BASE, manifest(id="x"))
    with pytest.raises(AddonContractError, match="id inválido"):
        registry.install(BASE)
    assert registry.all() == []

    for index in range(addon_contract.MAX_ADDONS):
        base = f"https://addon.exemplo.invalid/{index}"
        net.add(base, manifest(id=f"org.exemplo.n{index}"))
        registry.install(base)
    net.add(BASE, manifest())
    with pytest.raises(AddonContractError, match="limite de 32"):
        registry.install(BASE)


def test_update_order_remove_and_refresh(tmp_path: Path, net: FakeNet) -> None:
    registry = AddonRegistry(tmp_path, fetch=net)
    for name in ("a", "b", "c"):
        base = f"https://addon.exemplo.invalid/{name}"
        net.add(base, manifest(id=f"org.exemplo.{name}"))
        registry.install(base)
    order = lambda: [addon.key[-1] for addon in registry.all()]  # noqa: E731

    registry.update("org.exemplo.c", position=0)
    assert order() == ["c", "a", "b"]
    registry.update("org.exemplo.c", position=99)
    assert order() == ["a", "b", "c"]
    assert registry.update("org.exemplo.a", enabled=False)["enabled"] is False
    assert [addon.key[-1] for addon in registry.active()] == ["b", "c"]

    # Adulto fica fora das agregações até o dono liberar.
    net.add(
        "https://addon.exemplo.invalid/b",
        manifest(id="org.exemplo.b", behaviorHints={"adult": True}),
    )
    assert registry.refresh("org.exemplo.b")["adult"] is True
    assert [addon.key[-1] for addon in registry.active()] == ["c"]
    registry.update("org.exemplo.b", adult_allowed=True)
    assert [addon.key[-1] for addon in registry.active()] == ["b", "c"]

    # Manifesto que troca de id vira addon novo, desabilitado.
    net.add("https://addon.exemplo.invalid/c", manifest(id="org.exemplo.z"))
    renamed = registry.refresh("org.exemplo.c")
    assert renamed["id"] == "org.exemplo.z" and renamed["enabled"] is False
    with pytest.raises(AddonNotFound):
        registry.get("org.exemplo.c")

    registry.remove("org.exemplo.a")
    assert order() == ["b", "z"]
    for call in (
        lambda: registry.remove("org.exemplo.a"),
        lambda: registry.update("nada", enabled=True),
        lambda: registry.refresh("nada"),
    ):
        with pytest.raises(AddonNotFound):
            call()


def test_health_circuit_opens_after_five_failures(tmp_path: Path, net: FakeNet) -> None:
    now = [1_000_000.0]
    net.add(BASE, manifest())
    registry = AddonRegistry(tmp_path, fetch=net, clock=lambda: now[0])
    key = registry.install(BASE)["id"]

    def fail(category: str, times: int) -> None:
        for _ in range(times):
            now[0] += 31  # fora da janela: cada falha conta
            registry.record_failure(key, category)

    # Uma rajada (seis fileiras pedidas juntas, DNS lento) conta como uma falha.
    for _ in range(6):
        registry.record_failure(key, "timeout")
    listed = registry.public_list()[0]
    assert listed["health"] == "degraded" and listed["failures"] == 1
    assert listed["last_error_message"] == "o addon não respondeu a tempo"

    fail("timeout", 3)
    assert registry.public_list()[0]["failures"] == 4
    registry.record_success(key)
    assert registry.public_list()[0]["health"] == "ok"
    # Depois de uma resposta boa, a falha seguinte conta de imediato.
    registry.record_failure(key, "http_500")
    assert registry.public_list()[0]["failures"] == 1

    fail("http_500", 4)
    assert registry.public_list()[0]["health"] == "paused"
    assert registry.get(key).circuit_open(now[0])
    now[0] += 15 * 60 + 1
    assert registry.public_list()[0]["health"] == "degraded"
    # Habilitar de novo zera a contagem.
    assert registry.update(key, enabled=True)["health"] == "ok"

    assert registry.stale() == []
    now[0] += 24 * 3600 + 1
    assert registry.stale() == [key]


# -- agregador ----------------------------------------------------------------


def _install_two(hub: addon_hub.AddonHub, net: FakeNet) -> tuple[str, str]:
    fast = "https://rapido.exemplo.invalid/cfg-SEGREDO123"
    slow = "https://lento.exemplo.invalid"
    net.add(
        fast,
        manifest(id="org.exemplo.rapido", name="Rápido"),
        **{
            "catalog/movie/destaques.json": {
                "metas": [{"id": "sx:1", "type": "movie", "name": "Filme Um"}]
            },
            "catalog/movie/destaques/search=filme.json": {
                "metas": [{"id": "sx:1", "type": "movie", "name": "Filme Um"}]
            },
            "catalog/series/busca/search=filme.json": {"metas": []},
            "meta/movie/sx:1.json": {
                "meta": {"id": "sx:1", "type": "movie", "name": "Filme Um"}
            },
            "stream/movie/sx:1.json": {
                "streams": [
                    {"url": "https://cdn.exemplo.invalid/um.m3u8", "name": "1080p"},
                    {"infoHash": "ABCDEF0123456789ABCDEF0123456789ABCDEF01"},
                ]
            },
            "subtitles/movie/sx:1.json": {
                "subtitles": [{"url": "https://s.exemplo.invalid/pt.vtt", "lang": "pt"}]
            },
        },
    )
    net.add(
        slow,
        manifest(id="org.exemplo.lento", name="Lento", catalogs=[]),
        **{
            "stream/movie/sx:1.json": AddonFetchError("timeout"),
            "meta/movie/sx:1.json": b"isto nao e json",
            "subtitles/movie/sx:1.json": {
                "subtitles": [
                    {"url": "https://s.exemplo.invalid/pt.vtt", "lang": "pt"},
                    {"url": "https://s.exemplo.invalid/en.vtt", "lang": "en"},
                ]
            },
        },
    )
    hub.registry.install(slow)
    hub.registry.install(fast)
    return "org.exemplo.rapido", "org.exemplo.lento"


def test_streams_are_partial_when_one_addon_fails(
    hub: addon_hub.AddonHub, net: FakeNet
) -> None:
    fast, slow = _install_two(hub, net)

    result = hub.streams("movie", "sx:1")

    assert [stream["kind"] for stream in result["streams"]] == ["url", "infoHash"]
    first, torrent = result["streams"]
    assert first["addon"] == fast and first["addon_name"] == "Rápido"
    assert first["playable"] is True and first["reason"] == ""
    assert torrent["playable"] is False and "resolvedor" in torrent["reason"]
    reports = {report["id"]: report for report in result["addons"]}
    assert reports[slow]["status"] == "timeout" and reports[slow]["count"] == 0
    assert reports[slow]["message"] == "o addon não respondeu a tempo"
    assert reports[fast] == {
        "id": fast,
        "name": "Rápido",
        "status": "ok",
        "message": "",
        "count": 2,
    }
    assert SECRET not in json.dumps(result)
    assert hub.registry.get(slow).failures == 1

    # Lixo no lugar de JSON não derruba a ficha: vale o addon seguinte.
    meta = hub.meta("movie", "sx:1")
    assert meta["ok"] is True and meta["meta"]["addon"] == fast
    assert {report["id"]: report["status"] for report in meta["addons"]} == {
        slow: "invalid",
        fast: "ok",
    }
    subtitles = hub.subtitles("movie", "sx:1")
    assert [item["lang"] for item in subtitles["subtitles"]] == ["pt", "en"]
    assert hub.meta("movie", "sx:404")["ok"] is False
    for call in (
        lambda: hub.streams("radio", "sx:1"),
        lambda: hub.streams("movie", "a/b"),
    ):
        with pytest.raises(AddonContractError):
            call()


def test_slow_addon_does_not_hold_the_answer(
    hub: addon_hub.AddonHub, net: FakeNet, monkeypatch: pytest.MonkeyPatch
) -> None:
    fast, slow = _install_two(hub, net)
    release = threading.Event()

    def hang() -> dict[str, Any]:
        release.wait(5)
        return {"streams": []}

    net.routes["https://lento.exemplo.invalid/stream/movie/sx:1.json"] = hang
    monkeypatch.setitem(addon_hub._TIMEOUTS, "stream", -0.8)
    started = time.monotonic()
    try:
        result = hub.streams("movie", "sx:1")
    finally:
        release.set()
    assert time.monotonic() - started < 2
    reports = {report["id"]: report["status"] for report in result["addons"]}
    assert reports == {slow: "timeout", fast: "ok"}
    assert len(result["streams"]) == 2


def test_streams_to_the_internal_network_are_not_playable(
    tmp_path: Path, net: FakeNet
) -> None:
    net.add(
        BASE,
        manifest(),
        **{
            "stream/movie/sx:1.json": {
                "streams": [
                    {"url": "http://192.168.0.1/admin.mp4"},
                    {"url": "http://192.168.0.1/outro.mp4"},
                    {"url": "https://cdn.exemplo.invalid/ok.m3u8"},
                ]
            }
        },
    )
    seen: list[str] = []

    def guard(url: str) -> bool:
        seen.append(url)
        return "192.168" not in url

    registry = AddonRegistry(tmp_path, fetch=net)
    hub = addon_hub.AddonHub(registry, fetch=net, stream_guard=guard)
    try:
        registry.install(BASE)
        result = hub.streams("movie", "sx:1")
    finally:
        hub.close()
    # O que toca vem primeiro.
    assert [stream["playable"] for stream in result["streams"]] == [True, False, False]
    assert "rede interna" in result["streams"][1]["reason"]
    assert len(seen) == 2  # uma checagem por host
    assert addon_hub.playable_urls(result) == ["https://cdn.exemplo.invalid/ok.m3u8"]
    assert addon_hub.playable_urls({"streams": None}) == []


def test_stream_hints_from_the_addon_text() -> None:
    def parsed(**fields: Any) -> dict[str, Any]:
        stream = addon_contract.parse_stream(
            {"url": "https://cdn.exemplo.invalid/a.mp4", **fields}
        )
        assert stream is not None
        return stream

    assert parsed(name="Fonte 2160p HDR")["quality"] == "4K"
    assert parsed(title="WEB-DL 1080p Dublado")["quality"] == "FHD"
    assert parsed(title="WEB-DL 1080p Dublado")["audio"] == "dub"
    assert parsed(name="720p DUAL")["audio"] == "dual"
    assert parsed(name="HDTV legendado")["audio"] == "leg"
    assert parsed(name="DVDRip")["quality"] == "SD"
    assert parsed(name="Fonte")["quality"] == "" and parsed(name="Fonte")["audio"] == ""
    assert parsed()["web_ready"] is True
    assert parsed(url="https://cdn.exemplo.invalid/a.MKV?x=1")["web_ready"] is False
    assert parsed(behaviorHints={"notWebReady": True})["web_ready"] is False
    assert addon_contract.looks_adult(parsed(title="Filme XXX 1080p"))
    assert not addon_contract.looks_adult(parsed(title="Sexta-feira 13"))
    assert addon_contract.language_label("POB") == "Português"
    assert addon_contract.language_label("tlh") == "TLH"
    assert addon_contract.language_rank("eng") < addon_contract.language_rank("jpn")


def test_streams_are_ranked_and_adult_looking_ones_hidden(
    tmp_path: Path, net: FakeNet
) -> None:
    net.add(
        BASE,
        manifest(),
        **{
            "stream/movie/tt1.json": {
                "streams": [
                    {
                        "infoHash": "ABCDEF0123456789ABCDEF0123456789ABCDEF01",
                        "name": "4K",
                    },
                    {"url": "https://cdn.exemplo.invalid/a.mp4", "name": "720p"},
                    {"externalUrl": "https://loja.exemplo.invalid/t", "name": "Loja"},
                    {"url": "https://cdn.exemplo.invalid/b.mp4", "name": "2160p"},
                    {"url": "https://cdn.exemplo.invalid/c.mp4", "name": "XXX 1080p"},
                    {"url": "https://cdn.exemplo.invalid/d.mp4", "name": "1080p"},
                ]
            }
        },
    )
    registry = AddonRegistry(tmp_path, fetch=net)
    hub = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    try:
        key = registry.install(BASE)["id"]
        result = hub.streams("movie", "tt1")
        assert [stream["name"] for stream in result["streams"]] == [
            "2160p",
            "1080p",
            "720p",
            "Loja",
            "4K",
        ]
        assert result["hidden_adult"] == 1
        # Addon adulto liberado pelo dono mostra tudo.
        net.add(BASE, manifest(behaviorHints={"adult": True}))
        registry.refresh(key)
        registry.update(key, adult_allowed=True)
        again = hub.streams("movie", "tt1")
        assert again["hidden_adult"] == 0 and len(again["streams"]) == 6
    finally:
        hub.close()


def test_streams_follow_the_audio_preference_and_the_previous_binge_group(
    tmp_path: Path, net: FakeNet
) -> None:
    def stream(name: str, group: str = "") -> dict[str, Any]:
        hints = {"bingeGroup": group} if group else {}
        url = f"https://cdn.exemplo.invalid/{len(name)}-{group or 'x'}.mp4"
        return {"url": url, "name": name, "behaviorHints": hints}

    net.add(
        BASE,
        manifest(),
        **{
            "stream/series/sx:1:1:2.json": {
                "streams": [
                    stream("1080p Legendado", "rel-a"),
                    stream("1080p Dublado", "rel-b"),
                    stream("720p Dual", "rel-c"),
                    stream("1080p"),
                ]
            }
        },
    )
    registry = AddonRegistry(tmp_path, fetch=net)
    hub = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    get = addon_hub.handle_get
    path = "/api/addons/streams/series/sx:1:1:2"

    def names(query: dict[str, list[str]]) -> list[str]:
        status, body = get(hub, path, query)
        assert status == 200
        return [item["name"] for item in body["streams"]]

    try:
        registry.install(BASE)
        # Sem preferência: qualidade e a ordem do addon.
        assert names({}) == ["1080p Legendado", "1080p Dublado", "1080p", "720p Dual"]
        # Áudio decide só dentro da mesma qualidade; dual serve aos dois.
        assert names({"audio": ["dub"]}) == [
            "1080p Dublado",
            "1080p Legendado",
            "1080p",
            "720p Dual",
        ]
        assert names({"audio": ["leg"]})[:2] == ["1080p Legendado", "1080p Dublado"]
        # Valor desconhecido é ignorado.
        assert names({"audio": ["xx"]}) == names({})
        # O grupo do episódio anterior vem antes até de qualidade melhor.
        assert names({"binge": ["rel-c"], "audio": ["dub"]})[:2] == [
            "720p Dual",
            "1080p Dublado",
        ]
        status, body = get(hub, path, {"binge": ["rel-b"]})
        assert body["streams"][0]["binge_group"] == "rel-b"
        assert names({"binge": ["nenhum"]}) == names({})
    finally:
        hub.close()


def test_each_addon_gets_the_id_it_understands(tmp_path: Path, net: FakeNet) -> None:
    imdb, tmdb = "https://imdb.exemplo.invalid", "https://tmdb.exemplo.invalid"
    net.add(
        imdb,
        manifest(id="org.exemplo.imdb", catalogs=[], idPrefixes=["tt"]),
        **{
            "stream/movie/tt603.json": {
                "streams": [{"url": "https://cdn.exemplo.invalid/imdb.mp4"}]
            },
            "subtitles/movie/tt603.json": {
                "subtitles": [
                    {"url": "https://s.exemplo.invalid/en.srt", "lang": "eng"},
                    {"url": "https://s.exemplo.invalid/pt.srt", "lang": "pob"},
                ]
            },
        },
    )
    net.add(
        tmdb,
        manifest(id="org.exemplo.tmdb", catalogs=[], idPrefixes=["tmdb:"]),
        **{
            "stream/movie/tmdb:603.json": {
                "streams": [{"url": "https://cdn.exemplo.invalid/tmdb.mp4"}]
            }
        },
    )
    registry = AddonRegistry(tmp_path, fetch=net)
    hub = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    try:
        registry.install(imdb)
        registry.install(tmdb)
        result = hub.streams("movie", "tt603", ("tmdb:603",))
        assert [stream["url"].rsplit("/", 1)[1] for stream in result["streams"]] == [
            "imdb.mp4",
            "tmdb.mp4",
        ]
        # Sem o id alternativo, o addon de TMDB nem é consultado.
        assert len(hub.streams("movie", "tt603")["addons"]) == 1
        with pytest.raises(AddonContractError):
            hub.streams("movie", "tt603", ("a/b",))

        subtitles = hub.subtitles("movie", "tt603", ("tmdb:603",))["subtitles"]
        assert [item["label"] for item in subtitles] == ["Português", "Inglês"]
        track = subtitles[0]["track"]
        assert (
            track == "/api/addons/subtitle?url=https%3A%2F%2Fs.exemplo.invalid%2Fpt.srt"
        )

        net.routes["https://s.exemplo.invalid/pt.srt"] = (
            b"1\r\n00:00:01,5 --> 00:00:02,250\r\n<font color='red'>Ol\xe1</font>{\\an8}\r\n"
        )
        vtt = hub.subtitle_vtt("https://s.exemplo.invalid/pt.srt")
        assert vtt == "WEBVTT\n\n1\n00:00:01.500 --> 00:00:02.250\nOl\u00e1\n"
        get = addon_hub.subtitle_response
        assert get(hub, {"url": ["https://s.exemplo.invalid/pt.srt"]}) == (200, vtt)
        # Só legenda que o agregador entregou; o resto não é buscado.
        assert get(hub, {"url": ["https://outro.exemplo.invalid/x.srt"]})[0] == 404
        assert get(hub, {})[0] == 404
        status, message = get(hub, {"url": ["https://s.exemplo.invalid/en.srt"]})
        assert (status, message) == (502, "o addon respondeu HTTP 404")
        net.routes["https://s.exemplo.invalid/en.srt"] = b"<html>pagina de erro</html>"
        assert get(hub, {"url": ["https://s.exemplo.invalid/en.srt"]})[0] == 502
        status, _body = addon_hub.handle_get(
            hub, "/api/addons/streams/movie/tt603", {"alt": ["tmdb:603"]}
        )
        assert status == 200 and len(_body["streams"]) == 2
    finally:
        hub.close()


def test_subtitle_conversion_and_memory_bound(
    hub: addon_hub.AddonHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    vtt = addon_contract.subtitle_to_vtt(
        "\ufeffWEBVTT\n\n00:01.000 --> 00:02.000\nOi".encode()
    )
    assert vtt == "WEBVTT\n\n00:01.000 --> 00:02.000\nOi\n"
    with pytest.raises(AddonContractError, match="limite"):
        addon_contract.subtitle_to_vtt(b"x" * (addon_contract.SUBTITLE_MAX_BYTES + 1))
    with pytest.raises(AddonContractError, match="não é uma legenda"):
        addon_contract.subtitle_to_vtt(b"")
    monkeypatch.setattr(addon_hub, "_MAX_SUBTITLE_URLS", 2)
    for name in ("a", "b", "a", "c"):
        hub._track({"url": f"https://s.exemplo.invalid/{name}.srt"})
    assert list(hub._subtitle_urls) == [
        "https://s.exemplo.invalid/a.srt",
        "https://s.exemplo.invalid/c.srt",
    ]


def test_stream_url_guard() -> None:
    public, private = _resolver("93.184.216.34"), _resolver("10.0.0.7")
    check = addon_fetch.stream_url_allowed
    assert check(
        "http://cdn.exemplo.invalid/a.ts", allowed=frozenset(), resolver=public
    )
    assert not check("http://nas.lan/a.mp4", allowed=frozenset(), resolver=private)
    assert check(
        "http://nas.lan/a.mp4", allowed=frozenset({"nas.lan"}), resolver=private
    )
    assert not check(
        "ftp://cdn.exemplo.invalid/a", allowed=frozenset(), resolver=public
    )
    assert not check("http://x:99999/a", allowed=frozenset(), resolver=public)
    assert not check("http://x/a", allowed=frozenset(), resolver=_resolver())

    def failing(_host: str, _port: int) -> list[str]:
        raise OSError("sem dns")

    assert not check("https://x/a", allowed=frozenset(), resolver=failing)


def test_catalogs_rows_search_and_paging(hub: addon_hub.AddonHub, net: FakeNet) -> None:
    fast, _slow = _install_two(hub, net)

    rows = hub.catalogs()["catalogs"]
    assert [(row["addon"], row["id"], row["search_only"]) for row in rows] == [
        (fast, "destaques", False),
        (fast, "busca", True),
    ]
    assert rows[0]["genres"] == ["Ação"] and rows[0]["paged"] is True

    page = hub.catalog(fast, "movie", "destaques")
    assert page["ok"] is True and page["items"][0]["addon"] == fast
    assert page["has_more"] is True and page["next_skip"] == 1
    # A segunda leitura vem do cache em disco, sem novo pedido.
    calls = len(net.calls)
    assert hub.catalog(fast, "movie", "destaques")["items"] == page["items"]
    assert len(net.calls) == calls

    missing = hub.catalog(fast, "movie", "destaques", genre="Ação", skip=100)
    assert missing["ok"] is False and missing["error"] == "o addon respondeu HTTP 404"
    with pytest.raises(AddonContractError, match="só responde a uma busca"):
        hub.catalog(fast, "series", "busca")
    with pytest.raises(AddonNotFound):
        hub.catalog(fast, "movie", "inexistente")
    hub.registry.update(fast, enabled=False)
    with pytest.raises(AddonNotFound):
        hub.catalog(fast, "movie", "destaques")
    hub.registry.update(fast, enabled=True)

    found = hub.search("  filme ")
    assert found["query"] == "filme"
    assert [(row["id"], len(row["items"])) for row in found["rows"]] == [
        ("destaques", 1)
    ]
    with pytest.raises(AddonContractError, match="curta"):
        hub.search("a")


def test_cache_respects_the_addon_and_the_ceiling(tmp_path: Path, net: FakeNet) -> None:
    now = [1_000_000.0]
    registry = AddonRegistry(tmp_path, fetch=net, clock=lambda: now[0])
    hub = addon_hub.AddonHub(
        registry, fetch=net, clock=lambda: now[0], stream_guard=lambda _url: True
    )
    try:
        fast, _slow = _install_two(hub, net)
        url = "https://rapido.exemplo.invalid/cfg-SEGREDO123/stream/movie/sx:1.json"

        net.max_age = 0
        hub.streams("movie", "sx:1")
        hub.streams("movie", "sx:1")
        assert net.calls.count(url) == 2  # no-store: sem cache
        net.max_age = 10**8
        hub.streams("movie", "sx:1")
        now[0] += 3599
        hub.streams("movie", "sx:1")
        assert net.calls.count(url) == 3
        now[0] += 2  # passou do teto de 1 h
        hub.streams("movie", "sx:1")
        assert net.calls.count(url) == 4
        cached = list(registry.cache_dir(fast).glob("*.json"))
        assert cached and SECRET not in "".join(
            path.read_text(encoding="utf-8") for path in cached
        )
        registry.remove(fast)
        assert not registry.cache_dir(fast).exists()
    finally:
        hub.close()


def test_paused_and_adult_addons_stay_out(
    hub: addon_hub.AddonHub, net: FakeNet, monkeypatch: pytest.MonkeyPatch
) -> None:
    fast, slow = _install_two(hub, net)
    monkeypatch.setattr(addon_registry, "FAILURE_WINDOW_SECONDS", -1)
    for _ in range(5):
        hub.registry.record_failure(fast, "http_500")

    result = hub.streams("movie", "sx:1")
    reports = {report["id"]: report["status"] for report in result["addons"]}
    assert reports[fast] == "circuit" and result["streams"] == []
    assert hub.catalogs()["catalogs"] == []
    assert hub.search("filme")["rows"] == []
    paused = hub.catalog(fast, "movie", "destaques")
    assert paused["ok"] is False and "pausa" in paused["error"]

    net.add(
        "https://lento.exemplo.invalid",
        manifest(id=slow, behaviorHints={"adult": True}),
    )
    hub.registry.refresh(slow)
    assert [report["id"] for report in hub.streams("movie", "sx:1")["addons"]] == [fast]


def test_stale_manifests_refresh_in_background(tmp_path: Path, net: FakeNet) -> None:
    now = [1_000_000.0]
    registry = AddonRegistry(tmp_path, fetch=net, clock=lambda: now[0])
    hub = addon_hub.AddonHub(
        registry, fetch=net, clock=lambda: now[0], stream_guard=lambda _url: True
    )
    try:
        fast, slow = _install_two(hub, net)
        now[0] += 25 * 3600
        net.add(
            "https://rapido.exemplo.invalid/cfg-SEGREDO123",
            manifest(id=fast, version="2.0.0"),
        )
        net.routes["https://lento.exemplo.invalid/manifest.json"] = AddonFetchError(
            "timeout"
        )
        assert len(hub.installed()["addons"]) == 2
    finally:
        hub.close()
    assert registry.get(fast).manifest["version"] == "2.0.0"
    assert registry.get(slow).last_error == "invalid"


# -- rotas --------------------------------------------------------------------


def test_route_handlers(hub: addon_hub.AddonHub, net: FakeNet) -> None:
    net.add(BASE, manifest(), **{"stream/movie/sx:1.json": {"streams": []}})
    get, post = addon_hub.handle_get, addon_hub.handle_post

    status, body = post(hub, "/api/addons", {"url": BASE})
    assert status == 200 and body["addon"]["id"] == "org.exemplo.sintetico"
    key = body["addon"]["id"]
    assert get(hub, "/api/addons", {})[1]["addons"][0]["id"] == key
    assert get(hub, "/api/addons/catalogs", {})[1]["catalogs"][0]["id"] == "destaques"
    assert get(hub, "/api/addons/streams/movie/sx%3A1", {})[1]["streams"] == []
    assert get(hub, "/api/addons/meta/movie/sx:1", {})[1]["ok"] is False
    assert get(hub, "/api/addons/subtitles/movie/sx:1", {})[1]["subtitles"] == []
    status, body = get(
        hub, f"/api/addons/catalog/{key}/movie/destaques", {"skip": ["abc"], "q": ["x"]}
    )
    assert status == 200 and body["ok"] is False
    assert get(hub, "/api/addons/search", {"q": ["a"]})[0] == 400
    assert get(hub, "/api/addons/search", {"q": ["filme"]})[1]["rows"] == []
    assert get(hub, f"/api/addons/catalog/{key}/movie/nada", {})[0] == 404
    assert get(hub, "/api/addons/streams/radio/x", {})[0] == 400
    assert get(hub, "/api/addons/outra/coisa", {})[0] == 404

    assert post(hub, "/api/addons", [])[0] == 400
    assert post(hub, "/api/addons", {"url": "ftp://x"})[0] == 400
    assert post(hub, "/api/addons/update", {})[0] == 400
    assert post(hub, "/api/addons/update", {"id": key})[0] == 400
    assert post(hub, "/api/addons/update", {"id": "nada", "enabled": False})[0] == 404
    status, body = post(
        hub,
        "/api/addons/update",
        {"id": key, "enabled": False, "adult_allowed": True, "position": 0},
    )
    assert status == 200 and body["addon"]["enabled"] is False
    assert body["addon"]["adult_allowed"] is True
    # ``True`` não é uma posição.
    assert post(hub, "/api/addons/update", {"id": key, "position": True})[0] == 400
    assert post(hub, "/api/addons/refresh", {"id": key})[1]["addon"]["id"] == key
    assert post(hub, "/api/addons/remove", {"id": key}) == (
        200,
        {"ok": True, "id": key},
    )
    assert post(hub, "/api/addons/remove", {"id": key})[0] == 404
    assert post(hub, "/api/addons/outra", {"id": key})[0] == 404


def test_addon_id_with_pipe_installs_and_answers_by_encoded_path(
    hub: addon_hub.AddonHub, net: FakeNet
) -> None:
    """Regressão: o MediaFusion hospedado usa ``|`` no id e era recusado."""
    key = "stremio.addons.sintetico|hospedado"
    catalog = {"metas": [{"id": "sx:1", "type": "movie", "name": "Filme Sintético"}]}
    net.add(
        BASE,
        manifest(id=key),
        **{
            "catalog/movie/destaques.json": catalog,
            "stream/movie/sx:1.json": {
                "streams": [{"url": "https://cdn.exemplo.invalid/filme.mp4"}]
            },
        },
    )
    get, post = addon_hub.handle_get, addon_hub.handle_post

    status, body = post(hub, "/api/addons", {"url": BASE})
    assert status == 200 and body["addon"]["id"] == key
    assert get(hub, "/api/addons/catalogs", {})[1]["catalogs"][0]["addon"] == key
    # O Hub manda o id codificado no caminho (``%7C``); cru também resolve.
    for path_key in (quote(key, safe=""), key):
        status, body = get(hub, f"/api/addons/catalog/{path_key}/movie/destaques", {})
        assert status == 200 and [item["name"] for item in body["items"]] == [
            "Filme Sintético"
        ]
    streams = get(hub, "/api/addons/streams/movie/sx:1", {})[1]["streams"]
    assert [stream["addon"] for stream in streams] == [key]
    # O cache em disco não leva o id no nome: o diretório é o hash dele.
    assert "|" not in hub.registry.cache_dir(key).name
    assert post(hub, "/api/addons/update", {"id": key, "enabled": False})[0] == 200
    assert post(hub, "/api/addons/remove", {"id": key}) == (
        200,
        {"ok": True, "id": key},
    )


def test_addon_that_needs_configuration_is_not_installed(
    hub: addon_hub.AddonHub, net: FakeNet
) -> None:
    """``configurationRequired``: a URL de base não entrega nada; o app recebe
    a página de configuração para abrir no navegador e não instala.
    """
    bare = "https://addon.exemplo.invalid"
    net.add(
        bare,
        manifest(behaviorHints={"configurable": True, "configurationRequired": True}),
    )
    with pytest.raises(AddonNeedsConfiguration) as caught:
        hub.registry.install(bare + "/manifest.json")
    assert caught.value.configure_url == "https://addon.exemplo.invalid/configure"
    assert hub.registry.all() == []

    status, body = addon_hub.handle_post(hub, "/api/addons", {"url": bare})
    assert status == 200 and body["ok"] is False
    assert body["configure_url"] == "https://addon.exemplo.invalid/configure"
    assert "configurado" in body["error"]
    assert hub.registry.all() == []

    # A URL que a página gera (configuração no caminho) instala normalmente.
    net.add(BASE, manifest(behaviorHints={"configurable": True}))
    status, body = addon_hub.handle_post(hub, "/api/addons", {"url": BASE})
    assert status == 200 and body["addon"]["configurable"] is True


def test_configure_returns_the_page_of_an_installed_addon(
    hub: addon_hub.AddonHub, net: FakeNet
) -> None:
    post = addon_hub.handle_post
    key = "org.exemplo.sintetico"
    net.add(BASE, manifest(behaviorHints={"configurable": True}))
    post(hub, "/api/addons", {"url": BASE})
    status, body = post(hub, "/api/addons/configure", {"id": key})
    assert status == 200
    # Leva a configuração atual: a página abre já preenchida.
    assert body == {"ok": True, "configure_url": BASE + "/configure"}
    assert post(hub, "/api/addons/configure", {"id": "nada"})[0] == 404
    assert post(hub, "/api/addons/configure", {})[0] == 400

    net.add(BASE, manifest())
    post(hub, "/api/addons/refresh", {"id": key})
    status, body = post(hub, "/api/addons/configure", {"id": key})
    assert status == 400 and "não tem página de configuração" in body["error"]


def test_control_room_routes_require_the_right_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, net: FakeNet
) -> None:
    net.add(
        BASE,
        manifest(),
        **{
            "stream/movie/sx:1.json": {
                "streams": [{"url": "https://cdn.exemplo.invalid/um.m3u8"}]
            }
        },
    )
    net.routes["https://s.exemplo.invalid/pt.srt"] = (
        b"00:00:01,000 --> 00:00:02,000\nOi"
    )
    remembered: list[str] = []
    monkeypatch.setattr(
        crs.HlsRelay, "remember", lambda _self, url: remembered.append(url)
    )
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    monkeypatch.setattr(crs.addon_hub.addon_fetch, "fetch", net)
    registry = AddonRegistry(tmp_path, fetch=net)
    instance = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, instance))
    try:
        with server_for() as (port, _store):
            # Escrita só com o token de controle.
            assert request(port, "POST", "/api/addons", {"url": BASE})[0] == 401
            status, headers, data = request(
                port, "POST", "/api/addons", {"url": BASE}, token=True
            )
            assert status == 200 and headers["Cache-Control"] == "no-store"
            assert SECRET not in data.decode()
            # Na LAN a leitura é livre; pelo gateway exige o bearer do aparelho.
            status, _, data = request(port, "GET", "/api/addons")
            assert status == 200 and SECRET not in data.decode()
            assert json.loads(data)["addons"][0]["id"] == "org.exemplo.sintetico"
            status, _, data = request(port, "GET", "/api/addons/streams/movie/sx:1")
            assert status == 200 and json.loads(data)["ok"] is True
            # O stream liberado passa a ser aceito pela sonda do player.
            assert remembered == ["https://cdn.exemplo.invalid/um.m3u8"]
            assert request(port, "GET", "/api/addons/nada")[0] == 404
            # Legenda: WebVTT para a que o agregador entregou, 404 para o resto.
            track = instance._track({"url": "https://s.exemplo.invalid/pt.srt"})
            status, headers, data = request(port, "GET", track["track"])
            assert status == 200 and headers["Content-Type"].startswith("text/vtt")
            assert data.decode() == "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nOi\n"
            status, _, data = request(
                port, "GET", "/api/addons/subtitle?url=https%3A%2F%2Fx.invalid%2Fa"
            )
            assert status == 404 and json.loads(data)["ok"] is False
            status, _, _ = request(
                port,
                "POST",
                "/api/addons/remove",
                {"id": "org.exemplo.sintetico"},
                token=True,
            )
            assert status == 200
    finally:
        instance.close()


def test_device_with_the_addons_scope_can_manage_addons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, net: FakeNet
) -> None:
    import device_tokens

    net.add(BASE, manifest())
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    registry = AddonRegistry(tmp_path, fetch=net)
    instance = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, instance))
    _reader, reader = device_tokens.create(tmp_path, "tv")
    _manager, manager = device_tokens.create(
        tmp_path, "celular", ("catalog", "preferences", "addons")
    )
    key = "org.exemplo.sintetico"
    try:
        with server_for() as (port, _store):
            # O token padrão do aparelho só lê.
            status, _, _ = request(
                port, "POST", "/api/addons", {"url": BASE}, bearer=reader
            )
            assert status == 401
            status, _, data = request(port, "GET", "/api/addons", bearer=reader)
            assert status == 200 and json.loads(data)["can_manage"] is False

            status, _, data = request(
                port, "POST", "/api/addons", {"url": BASE}, bearer=manager
            )
            assert status == 200 and json.loads(data)["addon"]["id"] == key
            assert SECRET not in data.decode()
            status, _, data = request(port, "GET", "/api/addons", bearer=manager)
            assert json.loads(data)["can_manage"] is True
            for path, body in [
                ("/api/addons/update", {"id": key, "enabled": False}),
                ("/api/addons/refresh", {"id": key}),
                ("/api/addons/remove", {"id": key}),
            ]:
                assert request(port, "POST", path, body, bearer=reader)[0] == 401
                assert request(port, "POST", path, body, bearer=manager)[0] == 200
            # O escopo vale só para addons: nenhuma outra escrita abre.
            assert request(port, "POST", "/api/stop", {}, bearer=manager)[0] == 401
            assert request(port, "GET", "/api/devices", bearer=manager)[0] == 401
            # Sem credencial nenhuma, e com o token de controle do Hub.
            status, _, data = request(port, "GET", "/api/addons")
            assert json.loads(data)["can_manage"] is False
            status, _, data = request(port, "GET", "/api/addons", token=True)
            assert json.loads(data)["can_manage"] is True
            # Só a lista leva o campo.
            status, _, data = request(port, "GET", "/api/addons/catalogs", token=True)
            assert "can_manage" not in json.loads(data)
    finally:
        instance.close()
    assert "addons" in device_tokens.SCOPES
    assert "addons" not in device_tokens.DEFAULT_SCOPES
    caddy = (Path(crs.ROOT) / "deploy/docker/Caddyfile").read_text(encoding="utf-8")
    block = caddy[caddy.index("@device_addons {") : caddy.index("@app_read {")]
    assert "method POST" in block and "header_up -X-IPTV-Control-Token" in block
    assert "header_up -Cookie" in block and "header_up X-StreamWorks-Gateway 1" in block


def test_registry_command_line_runs_without_the_pipeline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    net: FakeNet,
    capsys: pytest.CaptureFixture[str],
) -> None:
    net.add(BASE, manifest())
    real = addon_registry.AddonRegistry
    monkeypatch.setattr(
        addon_registry, "AddonRegistry", lambda data_dir: real(data_dir, fetch=net)
    )

    def run(*args: str) -> tuple[int, str, str]:
        code = addon_registry.main([*args, "--data-dir", str(tmp_path)])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    code, out, _ = run("add", BASE)
    key = json.loads(out)["id"]
    assert code == 0 and SECRET not in out
    assert json.loads(run("disable", key)[1])["enabled"] is False
    assert json.loads(run("enable", key)[1])["enabled"] is True
    assert json.loads(run("refresh", key)[1])["id"] == key
    assert [row["id"] for row in json.loads(run("list")[1])] == [key]
    assert json.loads(run("remove", key)[1]) == {"removed": key}
    code, out, err = run("remove", key)
    assert (code, out) == (1, "") and "não instalado" in err
    code, _, err = run("add", "ftp://x")
    assert code == 1 and "recusado" in err


def test_database_from_the_first_release_is_migrated(tmp_path: Path) -> None:
    import sqlite3

    connection = sqlite3.connect(tmp_path / "addons.db")
    try:
        connection.execute(
            "CREATE TABLE addons (key TEXT PRIMARY KEY, url TEXT NOT NULL, "
            "manifest TEXT NOT NULL, position INTEGER NOT NULL, "
            "enabled INTEGER NOT NULL DEFAULT 1, "
            "adult_allowed INTEGER NOT NULL DEFAULT 0, installed_at INTEGER NOT NULL, "
            "checked_at INTEGER NOT NULL, failures INTEGER NOT NULL DEFAULT 0, "
            "circuit_until INTEGER NOT NULL DEFAULT 0, "
            "last_error TEXT NOT NULL DEFAULT '')"
        )
        connection.execute(
            "INSERT INTO addons (key, url, manifest, position, installed_at, "
            "checked_at) VALUES ('org.exemplo.antigo', ?, '{}', 0, 1, 1)",
            (BASE,),
        )
        connection.commit()
    finally:
        connection.close()
    registry = AddonRegistry(tmp_path, clock=lambda: 1_000_000.0)
    registry.record_failure("org.exemplo.antigo", "timeout")
    assert registry.get("org.exemplo.antigo").failures == 1
    assert registry.public_list()[0]["health"] == "degraded"


def test_check_reports_what_the_app_accepts_and_ignores(
    net: FakeNet, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import addon_check

    document = manifest(
        logo="http://addon.exemplo.invalid/logo.png",
        types=["movie", "series", "podcast"],
        resources=["catalog", "meta", "stream", "subtitles", "addon_catalog"],
        behaviorHints={"adult": True, "p2p": True, "configurationRequired": True},
    )
    document["catalogs"].append(
        {
            "type": "movie",
            "id": "agenda",
            "extra": [{"name": "dia", "isRequired": True}],
        }
    )
    net.add(
        BASE,
        document,
        **{
            "catalog/movie/destaques.json": {
                "metas": [
                    {"id": "sx:1", "type": "movie", "name": "Filme Um"},
                    {"id": "a/b", "type": "movie", "name": "Id inválido"},
                ]
            },
            "meta/movie/sx:1.json": {
                "meta": {"id": "sx:1", "type": "movie", "name": "Filme Um"}
            },
            "stream/movie/sx:1.json": {
                "streams": [
                    {"infoHash": "ABCDEF0123456789ABCDEF0123456789ABCDEF01"},
                    {"externalUrl": "https://loja.exemplo.invalid/t"},
                    {"url": "javascript:alert(1)"},
                ]
            },
            "subtitles/movie/sx:1.json": b"isto nao e json",
        },
    )

    report = addon_check.check_addon(f"{BASE}/manifest.json", fetch=net)

    assert report["ok"] is True and report["id"] == "org.exemplo.sintetico"
    assert report["catalogs"] == 2
    assert report["notes"] == [
        "recursos ignorados: addon_catalog",
        "tipos ignorados: podcast",
        "1 catálogo(s) ignorado(s): tipo desconhecido ou parâmetro obrigatório "
        "que o app não preenche",
        "logo ignorado: só https",
        "marcado como adulto: fica oculto até o dono liberar",
        "declara P2P: torrents não tocam sem um resolvedor",
        "exige configuração: instale a URL que o site do addon gera",
        "nenhum stream toca no app: só torrent ou link externo",
    ]
    checks = {entry["resource"]: entry for entry in report["checks"]}
    assert checks["catalog"]["detail"] == "1 de 2 item(ns) aceito(s)"
    assert checks["meta"] == {
        "resource": "meta",
        "target": "movie/sx:1",
        "status": "ok",
        "detail": "0 episódio(s)",
    }
    assert checks["stream"]["kinds"] == {"infoHash": 1, "externalUrl": 1}
    assert checks["stream"]["detail"] == "2 de 3 item(ns) aceito(s)"
    assert checks["subtitles"]["status"] == "falhou"
    assert SECRET not in json.dumps(report)

    # Addon que não instalaria: o motivo, em pt-BR, e nenhum outro pedido.
    assert addon_check.check_addon("ftp://x", fetch=net) == {
        "ok": False,
        "notes": [],
        "checks": [],
        "error": "a URL do addon precisa começar com https://",
    }
    missing = addon_check.check_addon("https://outro.exemplo.invalid", fetch=net)
    assert missing["ok"] is False and missing["error"] == "o addon respondeu HTTP 404"

    # Só catálogos de busca, catálogo vazio e ficha ausente.
    search_only = "https://busca.exemplo.invalid"
    net.add(search_only, manifest(catalogs=[document["catalogs"][1]]))
    notes = addon_check.check_addon(search_only, fetch=net)["notes"]
    assert notes == [
        "todos os catálogos pedem busca: nenhuma fileira",
        "sem título de amostra: ficha, streams e legendas não foram testados",
    ]
    empty = "https://vazio.exemplo.invalid"
    net.add(
        empty,
        manifest(resources=["catalog", "meta"]),
        **{
            "catalog/movie/destaques.json": {"metas": []},
        },
    )
    report = addon_check.check_addon(empty, fetch=net)
    assert report["checks"][0]["status"] == "vazio"
    only_meta = "https://ficha.exemplo.invalid"
    net.add(
        only_meta,
        manifest(resources=["catalog", "meta"]),
        **{
            "catalog/movie/destaques.json": {
                "metas": [{"id": "sx:1", "type": "movie", "name": "Filme Um"}]
            },
            "meta/movie/sx:1.json": {"meta": None},
            "catalog/movie/destaques2.json": b"\xff",
        },
    )
    report = addon_check.check_addon(only_meta, fetch=net)
    assert [entry["status"] for entry in report["checks"]] == ["ok", "vazio"]
    assert (
        addon_check._raw_object(b"\xff") == {} and addon_check._raw_object(b"[]") == {}
    )

    # Pela linha de comando: sai 0 quando instalaria, 1 quando não.
    monkeypatch.setattr(addon_check.addon_fetch, "fetch", net)
    monkeypatch.setattr(addon_check.check_addon, "__kwdefaults__", {"fetch": net})
    assert addon_registry.main(["check", BASE]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "org.exemplo.sintetico"
    assert addon_registry.main(["check", "ftp://x"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    args = argparse.Namespace(action="check", target=BASE)
    assert iptv_ops._cmd_addons(args)["id"] == "org.exemplo.sintetico"


def test_addon_hub_is_built_once_per_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    first = crs._addon_hub()
    assert crs._addon_hub() is first and first.registry.data_dir == tmp_path
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "outro")
    assert crs._addon_hub() is not first
    assert "/api/addons" in crs._MUTATING_PATHS
    assert "/api/addons" in crs.GATEWAY_PROTECTED_PREFIXES


def test_addons_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, net: FakeNet
) -> None:
    net.add(BASE, manifest())
    monkeypatch.setattr(iptv_ops, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        iptv_ops, "AddonRegistry", lambda data_dir: AddonRegistry(data_dir, fetch=net)
    )

    def run(action: str, target: str | None = None) -> dict[str, Any]:
        return iptv_ops._cmd_addons(argparse.Namespace(action=action, target=target))

    added = run("add", BASE)
    key = added["addon"]["id"]
    assert SECRET not in json.dumps(added)
    assert run("disable", key)["addon"]["enabled"] is False
    assert run("enable", key)["addon"]["enabled"] is True
    assert run("refresh", key)["addon"]["id"] == key
    assert [row["id"] for row in run("list")["addons"]] == [key]
    assert run("remove", key) == {"removed": key}
    with pytest.raises(SystemExit, match="não instalado"):
        run("remove", key)
    with pytest.raises(SystemExit, match="recusado"):
        run("add", "ftp://x")
    parsed = iptv_ops.build_parser().parse_args(["addons", "add", BASE])
    assert parsed.func is iptv_ops._cmd_addons and parsed.target == BASE


@pytest.mark.parametrize("logo", ["https://img.invalid/a\nb", "https://[bad"])
def test_invalid_logo_does_not_hide_the_addon(logo):
    assert addon_contract.parse_manifest(manifest(logo=logo))["logo"] == ""


def test_catalog_limits_keep_first_unique_entries_and_legacy_requirements():
    limit = addon_contract.MAX_CATALOGS
    first = dict(
        type="movie",
        id="a",
        extra=[
            None,
            {
                "name": "genre",
                "isRequired": True,
                "options": [str(i) for i in range(101)],
            },
        ],
        extraRequired=["genre", "search"],
    )
    catalogs = [first, first, {"type": "movie", "id": ""}] + [
        dict(type="movie", id=str(i)) for i in range(limit)
    ]
    parsed = addon_contract.parse_manifest(manifest(catalogs=catalogs))["catalogs"]
    assert [row["id"] for row in parsed] == ["a", *map(str, range(limit - 1))]
    assert parsed[0]["required"] == ["genre", "search"]
    assert parsed[0]["genres"] == list(map(str, range(100)))


def test_catalog_video_and_subtitle_limits_preserve_order():
    preview = dict(type="series", name="Série", id="serie")
    page = addon_contract.MAX_PAGE_ITEMS
    items = addon_contract.parse_catalog(
        {"metas": [{**preview, "id": str(i)} for i in range(page + 1)]}
    )
    assert [item["id"] for item in items] == list(map(str, range(page)))
    limit = addon_contract.MAX_VIDEOS
    meta = addon_contract.parse_meta(
        {"meta": {**preview, "videos": [{"id": str(i)} for i in range(limit + 1)]}}
    )
    assert [item["id"] for item in meta["videos"]] == list(map(str, range(limit)))
    urls = [f"https://sub.invalid/{i}" for i in range(addon_contract.MAX_SUBTITLES + 1)]
    subs = addon_contract.parse_subtitles(
        {"subtitles": [{"lang": "pt", "url": u} for u in ["https://[bad", *urls]]}
    )
    assert [item["url"] for item in subs] == urls[:-1]


def test_check_reports_missing_catalog(net):
    import addon_check

    net.add(BASE, manifest())
    report = addon_check.check_addon(BASE, fetch=net)
    assert report["checks"][0]["status"] == "falhou"
    assert "404" in report["checks"][0]["detail"]


def test_catalog_still_answers_without_a_writable_cache(hub, net):
    key, _ = _install_two(hub, net)
    hub.registry.cache_root.parent.mkdir(exist_ok=True)
    hub.registry.cache_root.touch()
    for _ in range(2):
        assert hub.catalog(key, "movie", "destaques")["items"][0]["name"] == "Filme Um"
    assert sum(url.endswith("/destaques.json") for url in net.calls) == 2


def test_search_skips_unsearchable_and_unfinished_catalogs(hub, net, monkeypatch):
    doc = manifest()
    doc["catalogs"][0]["extra"] = []
    release = threading.Event()

    def pending():
        release.wait(timeout=5)
        return {"metas": [dict(type="series", id="1", name="Série")]}

    net.add(BASE, doc, **{"catalog/series/busca/search=serie.json": pending})
    hub.registry.install(BASE)
    from concurrent.futures import wait

    monkeypatch.setattr(
        addon_hub, "wait", lambda futures, timeout: wait(futures, timeout=0)
    )
    try:
        assert hub.search("serie")["rows"] == []
        assert not any("destaques" in url for url in net.calls)
    finally:
        release.set()


def test_stream_limit_applies_across_addons(hub, net, monkeypatch):
    monkeypatch.setattr(addon_contract, "MAX_STREAMS", 1)
    for i in range(2):
        net.add(
            f"https://addon{i}.invalid",
            manifest(id=f"org.test.a{i}"),
            **{
                "stream/movie/sx:1.json": {
                    "streams": [{"url": f"https://video.invalid/{i}"}]
                }
            },
        )
        hub.registry.install(f"https://addon{i}.invalid")
    assert len(hub.streams("movie", "sx:1")["streams"]) == 1


def test_broken_manifest_can_be_recovered_by_refresh(hub, net):
    import sqlite3
    from contextlib import closing

    key, _ = _install_two(hub, net)
    with closing(sqlite3.connect(hub.registry.db_path)) as db, db:
        db.execute("UPDATE addons SET manifest='{' WHERE key=?", (key,))
    assert hub.registry.get(key).manifest == {}
    hub.registry.refresh(key)
    assert hub.registry.get(key).manifest["name"] == "Rápido"


def test_registry_cli_lists_empty_directory(tmp_path, monkeypatch, capsys):
    import runpy
    import sys

    monkeypatch.setattr(
        sys, "argv", ["addon_registry", "list", "--data-dir", str(tmp_path)]
    )
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(addon_registry.__file__, run_name="__main__")
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out) == []


def test_https_fetch_reports_tls_connection_failure(monkeypatch):
    def refuse(self):
        raise ConnectionRefusedError

    monkeypatch.setattr(addon_fetch._PinnedHTTPSConnection, "connect", refuse)
    with pytest.raises(AddonFetchError) as exc:
        addon_fetch.fetch(
            "https://127.0.0.1/manifest.json",
            allowed=frozenset({"127.0.0.1"}),
            limit=1024,
            timeout=1,
        )
    assert exc.value.category == "network"
