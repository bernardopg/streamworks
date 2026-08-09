"""Testes de endpoints HTTP do control_room_server via servidor real.

Cobre branches do do_GET/do_POST com baixa cobertura: catálogo v2 indisponível,
manifesto v2 inválido, chunk v2 não encontrado, favicon ausente, host bloqueado
em POST, e redirect /app. Sobe o ControlRoomHTTPServer real em porta efêmera no
padrão do test_control_room_http_contracts.py.
"""

from __future__ import annotations

import http.client
import json
import sys
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import control_room_server as crs  # noqa: E402


class _Store:
    """Store fake mínimo para os endpoints testados."""

    def __init__(self, *, v2=None, v2_manifest=None) -> None:
        self._v2 = v2
        self._v2_manifest = v2_manifest

    def get_categories(self):
        return []

    def published_run_id(self):
        return "run-x"

    def get_channels(self, **kwargs):
        return {"total": 0, "channels": [], "received": kwargs}

    def get_channel_groups(self, **kwargs):
        return {"total": 0, "groups": [], "received": kwargs}

    def published_catalog_snapshot(self):
        return None

    def published_catalog_v2(self):
        if self._v2 is None and self._v2_manifest is None:
            return None
        return {"manifest": self._v2_manifest, "run_id": "run-x", "chunks": {}}

    def catalog_v2_chunk(self, run_id, chunk_id):
        return None

    def get_category_brands(self, category):
        return {"category": category, "brands": []}


class _Mpv:
    def state(self):
        return {"running": False}

    def play(self, url, title):
        return {"running": True}

    def stop(self):
        return {"running": False}


@contextmanager
def server_for(store=None):
    store = store or _Store()
    server = crs.ControlRoomHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(_Mpv(), crs.HlsRelay(), store)
    )
    import threading

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def _get(port, path, *, host="127.0.0.1"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    conn.request("GET", path, headers={"Host": host})
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, body


def _post(port, path, payload=None, *, host="127.0.0.1"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Host": host}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(body))
    headers[crs.CONTROL_TOKEN_HEADER] = crs.CONTROL_TOKEN
    conn.request("POST", path, body=body, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data


# ---------------------------------------------------------------------------
# Catálogo v2 — branches de indisponibilidade/invalidade
# ---------------------------------------------------------------------------


def test_catalog_v2_manifest_unavailable_when_store_has_no_generation() -> None:
    with server_for(_Store(v2=None)) as port:
        status, body = _get(port, "/api/catalog-v2/manifest")
    assert status == HTTPStatus.SERVICE_UNAVAILABLE
    assert json.loads(body)["error"] == "catálogo v2 indisponível"


def test_catalog_v2_manifest_invalid_returns_500() -> None:
    # published_catalog_v2 retorna um manifest que não é dict.
    store = _Store(v2_manifest="not a dict")
    with server_for(store) as port:
        status, body = _get(port, "/api/catalog-v2/manifest")
    assert status == HTTPStatus.INTERNAL_SERVER_ERROR
    assert json.loads(body)["error"] == "manifesto v2 inválido"


def test_catalog_v2_chunk_not_found() -> None:
    with server_for() as port:
        status, body = _get(port, "/api/catalog-v2/chunks/run-x/missingchunk")
    assert status == HTTPStatus.NOT_FOUND
    assert json.loads(body)["error"] == "chunk não encontrado"


# ---------------------------------------------------------------------------
# Favicon ausente
# ---------------------------------------------------------------------------


def test_favicon_returns_404_when_no_file_present(monkeypatch) -> None:
    # Aponta FAVICON_FILES para caminhos inexistentes.
    monkeypatch.setattr(crs, "FAVICON_FILES", (Path("/nonexistent/favicon.ico"),))
    with server_for() as port:
        status, _body = _get(port, "/favicon.ico")
    assert status == HTTPStatus.NOT_FOUND


# ---------------------------------------------------------------------------
# Host bloqueado em POST (do_POST)
# ---------------------------------------------------------------------------


def test_post_rejects_foreign_host_header() -> None:
    """Cobre o branch de host bloqueado em do_POST (linhas 3564-3569)."""
    with server_for() as port:
        status, _body = _post(
            port, "/api/validate", {"preset": "fast"}, host="evil.test"
        )
    assert status == HTTPStatus.FORBIDDEN


# ---------------------------------------------------------------------------
# Redirect /app → /app/
# ---------------------------------------------------------------------------


def test_app_path_redirects_to_app_slash() -> None:
    with server_for() as port:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("GET", "/app", headers={"Host": "127.0.0.1"})
        resp = conn.getresponse()
        status = resp.status
        location = resp.getheader("Location")
        resp.read()
        conn.close()
    assert status == HTTPStatus.MOVED_PERMANENTLY
    assert location == "/app/"


# ---------------------------------------------------------------------------
# do_GET — parsing de offset/limit válido e inválido
# ---------------------------------------------------------------------------


def test_channels_accepts_explicit_valid_offset_and_limit() -> None:
    """Cobre o caminho de sucesso do parse de offset (linha 3335)."""
    with server_for() as port:
        status, body = _get(port, "/api/channels?limit=10&offset=5")
    assert status == HTTPStatus.OK
    data = json.loads(body)
    assert data["received"]["limit"] == 10
    assert data["received"]["offset"] == 5


def test_channel_groups_invalid_offset_falls_back_to_defaults() -> None:
    """limit/offset inválidos em channel-groups caem no except → defaults (linhas 3353-3354)."""
    with server_for() as port:
        status, body = _get(port, "/api/channel-groups?limit=bad&offset=bad")
    assert status == HTTPStatus.OK
    data = json.loads(body)
    # Defaults do branch channel-groups: limit=40, offset=0.
    assert data["received"]["limit"] == 40
    assert data["received"]["offset"] == 0


# ---------------------------------------------------------------------------
# GET / — serve o dashboard após ensure_dashboard()
# ---------------------------------------------------------------------------


def test_root_serves_dashboard_when_file_exists(monkeypatch, tmp_path: Path) -> None:
    """Cobre GET / chamando ensure_dashboard e servindo DASHBOARD_FILE (linhas 3541-3542)."""
    dashboard = tmp_path / "index.html"
    dashboard.write_text("<html>dashboard</html>", encoding="utf-8")
    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard)
    with server_for() as port:
        status, body = _get(port, "/")
    assert status == HTTPStatus.OK
    assert b"dashboard" in body
