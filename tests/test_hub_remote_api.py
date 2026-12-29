"""Cinema e guia do servidor no Hub desktop, e o que o proxy de logos aceita."""

from __future__ import annotations

import io
import json
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

import control_room_server as crs
import hub_preferences
from iptv_vod_catalog import VodCatalog
from test_control_room_http_contracts import payload, request, server_for
from test_control_room_server import _FakeStore, _MemoryWriter, _ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
PLAYLIST_URL = "https://hub.test/p/segredo/playlists/functional.m3u"
# O conftest desliga a API remota em toda a suíte; aqui ela é o assunto.
_REAL_REMOTE_API_URL = crs._remote_api_url


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = io.BytesIO(body)

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """Configuração com playlist remota e um `urlopen` que registra os pedidos."""
    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setattr(crs, "CONFIG_DIR", config)
    monkeypatch.setattr(crs, "_remote_api_url", _REAL_REMOTE_API_URL)
    monkeypatch.setattr(crs, "_REMOTE_GUIDE_CACHE", {})
    state: dict[str, object] = {"urls": [], "reply": {"ok": True}}

    def configure(url: str = PLAYLIST_URL) -> None:
        (config / "gui_settings.json").write_text(
            json.dumps({"remote_playlist": {"url": url}}), encoding="utf-8"
        )

    def urlopen(req, timeout=0):
        state["urls"].append(req.full_url)
        reply = state["reply"]
        if isinstance(reply, Exception):
            raise reply
        raw = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        return _Response(raw)

    monkeypatch.setattr(crs, "urlopen", urlopen)
    state["configure"] = configure
    configure()
    return state


def test_remote_api_url_is_derived_from_the_private_playlist(remote) -> None:
    assert (
        crs._remote_api_url("/api/vod/movies", "q=a&limit=2")
        == "https://hub.test/p/segredo/api/vod/movies?q=a&limit=2"
    )
    # Só a API: nada de usar a credencial da playlist para outro caminho.
    assert crs._remote_api_url("/dashboard/x") == ""
    remote["configure"]("https://hub.test/lista.m3u")
    assert crs._remote_api_url("/api/guide") == ""
    remote["configure"]("ftp://hub.test/p/t/playlists/functional.m3u")
    assert crs._remote_api_url("/api/guide") == ""
    remote["configure"]("")
    assert crs._remote_api_json("/api/guide") is None and remote["urls"] == []


@pytest.mark.parametrize(
    "reply",
    [
        HTTPError("u", 401, "Unauthorized", None, None),
        URLError("offline"),
        TimeoutError(),
        b"nao e json",
        b"\xff\xfe",
        [1, 2],
        {"ok": False, "error": "x"},
        {"sem": "ok"},
    ],
)
def test_remote_api_failures_fall_back_to_local(remote, reply) -> None:
    remote["reply"] = reply
    assert crs._remote_api_json("/api/vod/summary") is None


def test_remote_api_refuses_oversized_response(remote, monkeypatch) -> None:
    monkeypatch.setattr(crs, "REMOTE_API_MAX_BYTES", 16)
    remote["reply"] = {"ok": True, "enchimento": "x" * 64}
    assert crs._remote_api_json("/api/vod/summary") is None
    remote["reply"] = {"ok": True}
    assert crs._remote_api_json("/api/vod/summary") == {"ok": True}


def test_cinema_comes_from_the_server_when_there_is_no_local_catalog(remote) -> None:
    remote["reply"] = {"ok": True, "available": True, "movies": 7, "run_id": "r1"}
    with server_for() as (port, _store):
        status, headers, data = request(port, "GET", "/api/vod/summary")
        assert status == 200 and headers["Cache-Control"] == "no-cache"
        assert payload(data)["movies"] == 7
        request(port, "GET", "/api/vod/movies?q=noite&limit=5")
        request(port, "GET", "/api/vod/series/abc/episodes?season=2")
        assert remote["urls"] == [
            "https://hub.test/p/segredo/api/vod/summary",
            "https://hub.test/p/segredo/api/vod/movies?q=noite&limit=5",
            "https://hub.test/p/segredo/api/vod/series/abc/episodes?season=2",
        ]

        # Servidor fora do ar: o Hub responde o que tem, sem erro.
        remote["reply"] = URLError("offline")
        status, _, data = request(port, "GET", "/api/vod/summary")
        assert status == 200 and payload(data)["available"] is False


def test_local_cinema_is_never_replaced_by_the_server(remote, monkeypatch) -> None:
    monkeypatch.setattr(VodCatalog, "available", lambda self: True)
    with server_for() as (port, _store):
        status, _, data = request(port, "GET", "/api/vod/summary")
    assert status == 200 and payload(data)["ok"] is True
    assert remote["urls"] == []


def test_vod_catalog_reports_whether_it_has_a_database(tmp_path) -> None:
    catalog = VodCatalog(tmp_path / "vod-current.json", tmp_path / "vod.db")
    assert catalog.available() is False
    (tmp_path / "vod.db").write_bytes(b"")
    (tmp_path / "vod-current.json").write_text("{}", encoding="utf-8")
    assert catalog.available() is True


class _LocalGuide:
    def ensure_fresh(self) -> None:
        pass

    def status(self) -> dict[str, object]:
        return {"ready": True, "loading": False, "channels": 1}

    def lookup(self, ids):
        return {item: {"now": {"title": "local"}} for item in ids}


def test_guide_prefers_the_server_and_caches_by_ids(remote, monkeypatch) -> None:
    monkeypatch.setattr(crs, "_GUIDE_INDEX", _LocalGuide())
    remote["reply"] = {
        "ok": True,
        "ready": True,
        "guide": {"globo.br": {"now": {"title": "do servidor"}}},
    }
    with server_for() as (port, _store):
        first = payload(request(port, "GET", "/api/guide?ids=globo.br")[2])
        second = payload(request(port, "GET", "/api/guide?ids=globo.br")[2])
        assert first["guide"]["globo.br"]["now"]["title"] == "do servidor"
        assert second == first
        # O mesmo pedido dentro de 1 min não volta ao servidor.
        assert remote["urls"] == ["https://hub.test/p/segredo/api/guide?ids=globo.br"]

        # Resposta sem o campo do guia, ou servidor fora: guia local.
        remote["reply"] = {"ok": True}
        local = payload(request(port, "GET", "/api/guide?ids=sbt.br")[2])
        assert local["guide"]["sbt.br"]["now"]["title"] == "local"
        remote["reply"] = URLError("offline")
        local = payload(request(port, "GET", "/api/guide?ids=record.br")[2])
        assert local["guide"]["record.br"]["now"]["title"] == "local"

    remote["configure"]("")
    assert crs._remote_guide_payload("globo.br") is None


def test_guide_cache_is_bounded_and_expires(remote, monkeypatch) -> None:
    clock = {"now": 1000.0}
    monkeypatch.setattr(crs.time, "monotonic", lambda: clock["now"])
    remote["reply"] = {"ok": True, "guide": {}}
    for index in range(257):
        assert crs._remote_guide_payload(f"id{index}") is not None
    assert len(crs._REMOTE_GUIDE_CACHE) == 1  # esvaziou ao chegar em 256

    calls = len(remote["urls"])
    crs._remote_guide_payload("id256")
    assert len(remote["urls"]) == calls
    clock["now"] += crs.REMOTE_GUIDE_TTL_SECONDS
    crs._remote_guide_payload("id256")
    assert len(remote["urls"]) == calls + 1


@pytest.mark.parametrize(
    ("url", "trusted"),
    [
        ("https://image.tmdb.org/t/p/w342/abc.jpg", True),
        ("http://image.tmdb.org/t/p/w342/abc.jpg", False),
        ("https://image.tmdb.org/outra/abc.jpg", False),
        ("https://image.tmdb.org.evil.test/t/p/w342/abc.jpg", False),
        ("https://cdn.example/t/p/logo.png", False),
    ],
)
def test_only_tmdb_artwork_is_trusted_outside_the_catalog(url, trusted) -> None:
    assert crs._is_trusted_artwork_url(url) is trusted


def test_logo_proxy_accepts_cinema_artwork_and_saved_logos(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_PREFERENCE_LOGOS", (-1.0, frozenset()))
    monkeypatch.setattr(
        crs, "_read_logo_proxy_cache", lambda _url: (b"\x89PNG", "image/png")
    )
    outside = _FakeStore(False)

    def proxied(url: str) -> int:
        handler = _ProxyHandler(_MemoryWriter())
        crs._logo_proxy_response(handler, outside, url)
        return handler.status

    saved = "https://cdn.antigo.test/logo.png"
    assert proxied("https://image.tmdb.org/t/p/w342/capa.jpg") == 200
    assert proxied(saved) == 403  # sem preferências salvas ainda
    assert crs._preference_logo_urls() == frozenset()

    hub_preferences.save(
        tmp_path,
        {
            "updated_at": 5,
            "favorites": [
                {"key": "k", "channel": {"id": "a", "logo": saved}},
                {"key": "sem-canal"},
                "lixo",
            ],
            "history": [
                {"id": "b", "logo": "//cdn.antigo.test/b.png", "logo_candidates": [7]},
                {"id": "c", "logo": None, "logo_candidates": ["ftp://x/y.png"]},
                "lixo",
            ],
            "vod_progress": {
                "v": {
                    "channel": {"id": "v", "logo": "https://cdn.vod.test/p.jpg"},
                    "position": 60,
                    "duration": 100,
                    "updatedAt": 1,
                },
                "ruim": "lixo",
            },
        },
    )
    assert crs._preference_logo_urls() == frozenset(
        {saved, "https://cdn.antigo.test/b.png", "https://cdn.vod.test/p.jpg"}
    )
    assert proxied(saved) == 200
    assert proxied("https://cdn.vod.test/p.jpg") == 200
    assert proxied("https://cdn.outro.test/logo.png") == 403

    # Mesmo mtime: não relê o arquivo.
    monkeypatch.setattr(
        hub_preferences, "load", lambda _dir: pytest.fail("releu as preferências")
    )
    assert saved in crs._preference_logo_urls()


def test_gateway_serves_cinema_and_guide_next_to_the_private_playlist() -> None:
    config = (ROOT / "deploy/docker/Caddyfile").read_text(encoding="utf-8")
    start = config.index("@playlist_api {")
    block = config[start : config.index("handle /healthz", start)]
    assert "path /p/{$PLAYLIST_TOKEN}/api/vod/* /p/{$PLAYLIST_TOKEN}/api/guide" in block
    assert "method GET" in block
    assert "uri strip_prefix /p/{$PLAYLIST_TOKEN}" in block
    # O cliente não escolhe o modo de autorização nem repassa credencial.
    for removed in (
        "-X-StreamWorks-Gateway",
        "-Authorization",
        "-Cookie",
        "-X-IPTV-Control-Token",
        "-Origin",
    ):
        assert f"header_up {removed}" in block
    # Nunca um curinga que exponha operações ou tokens de aparelho.
    assert "/p/{$PLAYLIST_TOKEN}/api/*" not in config


def test_gateway_can_read_the_dashboard_without_other_capabilities() -> None:
    # data/ no host é 0700: com cap_drop ALL e nada mais, o dashboard dava 403.
    compose = (ROOT / "deploy/docker/compose.yml").read_text(encoding="utf-8")
    start = compose.index("\n  gateway:\n")
    block = compose[start : compose.index("\n  unbound:\n", start)]
    assert "<<: *hardening" in block
    assert "cap_add:\n      - DAC_READ_SEARCH" in block
