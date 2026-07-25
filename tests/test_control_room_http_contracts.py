"""Contratos HTTP de leitura e mutação do Control Room em servidor real local."""

from __future__ import annotations

import http.client
import json
import threading
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path

import control_room_server as crs


class Store:
    def __init__(self):
        self.snapshot = None

    def get_categories(self):
        return [{"slug": "todos", "count": 1}]

    def published_run_id(self):
        return "run-1"

    def get_channels(self, **kwargs):
        return {"total": 1, "channels": [{"title": "Canal"}], "received": kwargs}

    def get_channel_groups(self, **kwargs):
        return {"total": 1, "groups": [{"display_name": "Canal"}], "received": kwargs}

    def published_catalog_snapshot(self):
        return self.snapshot

    def get_category_brands(self, category):
        return {"category": category, "brands": [{"brand": "Canal", "count": 1}]}


class Mpv:
    def state(self):
        return {"running": False}

    def play(self, url, title):
        return {"running": True, "path": url, "title": title}

    def stop(self):
        return {"running": False}


@contextmanager
def server_for(store=None, mpv=None):
    store = store or Store()
    server = crs.ControlRoomHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(mpv or Mpv(), crs.HlsRelay(), store)
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port, store
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def request(port, method, path, payload=None, *, token=False, raw=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Host": f"127.0.0.1:{port}"}
    if token:
        headers[crs.CONTROL_TOKEN_HEADER] = crs.CONTROL_TOKEN
    if raw is not None:
        body = raw
    elif payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    else:
        body = None
    if body is not None:
        headers["Content-Length"] = str(len(body))
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    data = response.read()
    result = (response.status, dict(response.getheaders()), data)
    connection.close()
    return result


def payload(data):
    return json.loads(data.decode())


def test_get_catalog_endpoints_and_pagination_fallback(monkeypatch) -> None:
    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})
    with server_for() as (port, store):
        status, _, data = request(port, "GET", "/api/state")
        assert status == 200 and payload(data)["api_version"] == crs.CONTROL_API_VERSION
        assert payload(request(port, "GET", "/api/categories")[2])["run_id"] == "run-1"

        channels = payload(
            request(
                port,
                "GET",
                "/api/channels?category=todos&q=canal&limit=bad&offset=bad",
            )[2]
        )
        assert channels["received"] == {
            "category": "todos",
            "query": "canal",
            "limit": 50,
            "offset": 0,
        }
        groups = payload(
            request(port, "GET", "/api/channel-groups?limit=3&offset=2")[2]
        )
        assert groups["received"]["limit"] == 3
        brands = payload(request(port, "GET", "/api/category-brands?category=todos")[2])
        assert brands["brands"][0]["brand"] == "Canal"

        status, _, data = request(port, "GET", "/api/catalog-snapshot")
        assert status == HTTPStatus.SERVICE_UNAVAILABLE
        store.snapshot = {"contract": "v1", "run_id": "run-1"}
        assert payload(request(port, "GET", "/api/catalog-snapshot")[2])["ok"] is True
        assert payload(request(port, "GET", "/api/kodi/status")[2])["kodi"] == {
            "kodi_binary": ""
        }


def test_run_insights_endpoint_surfaces_d10_d11_counters(
    monkeypatch, tmp_path: Path
) -> None:
    """O endpoint /api/run-insights lê logo_report.json e normalize.json do
    último run e devolve só os contadores da UI de Operações."""
    reports = tmp_path / "reports"
    day = reports / "2026-07-25"
    day.mkdir(parents=True)
    (day / "logo_report.json").write_text(
        json.dumps(
            {
                "sibling_reuse_enabled": True,
                "reused_from_sibling": 1026,
                "streams_with_accessible_logo": 8200,
                "streams_with_logo_after_reuse": 9226,
                "adopted_logos": 150,
            }
        ),
        encoding="utf-8",
    )
    (day / "normalize.json").write_text(
        json.dumps(
            {
                "canonical_groups": True,
                "canonical_groups_applied": 14800,
                "canonical_group_counts": {
                    "Brasil": 3670,
                    "Esportes": 2200,
                    "Notícias": 1100,
                },
            }
        ),
        encoding="utf-8",
    )
    # Dia mais antigo sem relatórios novos — deve ser ignorado pelo iterador.
    (reports / "2026-07-24").mkdir()
    monkeypatch.setattr(crs, "REPORTS_DIR", reports)

    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    with server_for() as (port, _store):
        data = payload(request(port, "GET", "/api/run-insights")[2])

    assert data["ok"] is True
    assert data["date"] == "2026-07-25"
    assert data["logos"]["reused_from_sibling"] == 1026
    assert data["logos"]["streams_with_logo_after_reuse"] == 9226
    assert data["categories"]["canonical_groups_applied"] == 14800
    assert data["categories"]["distinct_groups"] == 3
    assert data["categories"]["top_groups"][0] == ["Brasil", 3670]
    assert len(data["categories"]["top_groups"]) == 3


def test_run_insights_returns_empty_when_no_reports(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(crs, "REPORTS_DIR", tmp_path / "missing")
    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    with server_for() as (port, _store):
        data = payload(request(port, "GET", "/api/run-insights")[2])
    assert data == {"ok": False}


def test_get_proxy_status_config_and_static_routes(monkeypatch, tmp_path: Path) -> None:
    routed = []

    def route(name):
        def responder(handler, *_args):
            routed.append(name)
            crs.json_response(handler, {"ok": True, "route": name})

        return responder

    monkeypatch.setattr(crs, "hls_proxy_response", route("hls"))
    monkeypatch.setattr(crs, "stream_probe_response", route("probe"))
    monkeypatch.setattr(crs, "transcode_proxy_response", route("transcode"))
    monkeypatch.setattr(crs, "transcode_segment_response", route("segment"))
    monkeypatch.setattr(crs, "_logo_proxy_response", route("logo"))
    monkeypatch.setattr(crs, "_playlist_status_data", lambda: {"age_seconds": 5})
    monkeypatch.setattr(
        crs, "_remote_status_payload", lambda: {"ok": True, "remote": True}
    )
    monkeypatch.setattr(crs, "_remote_stats_payload", lambda: None)
    monkeypatch.setattr(crs, "_stats_payload", lambda: {"ok": True, "stats": {}})
    monkeypatch.setattr(crs, "_latest_validation_report", lambda: {"valid": 1})
    monkeypatch.setattr(crs, "_config_payload", lambda name: {"ok": True, "name": name})
    static = tmp_path / "asset.txt"
    static.write_text("asset", encoding="utf-8")
    monkeypatch.setattr(
        crs, "resolve_static", lambda path: static if path == "/asset.txt" else None
    )
    favicon = tmp_path / "favicon.ico"
    favicon.write_bytes(b"ico")
    monkeypatch.setattr(crs, "FAVICON_FILES", (favicon,))

    with server_for() as (port, _store):
        for path in (
            "/hls-proxy?url=x",
            "/api/probe?url=x",
            "/stream-transcode?url=x",
            "/stream-seg?id=s&i=1",
            "/api/logo-proxy?url=x",
        ):
            assert request(port, "GET", path)[0] == 200
        assert routed == ["hls", "probe", "transcode", "segment", "logo"]
        assert (
            payload(request(port, "GET", "/api/playlist-status")[2])["age_seconds"] == 5
        )
        assert payload(request(port, "GET", "/api/remote-status")[2])["remote"] is True
        assert payload(request(port, "GET", "/api/presets")[2])["default"] == "fast"
        assert payload(request(port, "GET", "/api/status")[2])["ok"] is True
        stats = payload(request(port, "GET", "/api/stats")[2])
        assert stats["source"] == "local" and stats["latest_validation"] == {"valid": 1}
        assert (
            payload(request(port, "GET", "/api/config/sources")[2])["name"] == "sources"
        )
        assert request(port, "GET", "/favicon.ico")[2] == b"ico"
        assert request(port, "GET", "/asset.txt")[2] == b"asset"
        assert request(port, "GET", "/missing")[0] == HTTPStatus.NOT_FOUND
        status, headers, _ = request(port, "GET", "/app")
        assert status == HTTPStatus.MOVED_PERMANENTLY and headers["Location"] == "/app/"


def test_post_play_stop_invalid_json_errors_and_unknown() -> None:
    with server_for() as (port, _store):
        assert request(port, "POST", "/api/play", {}, token=True, raw=b"{")[0] == 400
        status, _, data = request(port, "POST", "/api/play", {}, token=True)
        assert status == 400 and payload(data)["error"] == "url obrigatoria"
        played = payload(
            request(
                port,
                "POST",
                "/api/play",
                {"url": "https://stream.test", "title": "Canal\n\0"},
                token=True,
            )[2]
        )
        assert played["mpv"]["title"] == "Canal"
        assert (
            payload(request(port, "POST", "/api/stop", {}, token=True)[2])["ok"] is True
        )
        assert (
            request(port, "POST", "/api/unknown", {}, token=True)[0]
            == HTTPStatus.NOT_FOUND
        )

    class BrokenMpv(Mpv):
        def play(self, _url, _title):
            raise RuntimeError("mpv falhou")

    with server_for(mpv=BrokenMpv()) as (port, _store):
        status, _, data = request(
            port,
            "POST",
            "/api/play",
            {"url": "https://stream.test"},
            token=True,
        )
        assert status == 500 and payload(data)["error"] == "mpv falhou"


def test_post_kodi_install_validate_cancel_config_and_pipeline(monkeypatch) -> None:
    monkeypatch.setattr(
        crs,
        "launch_kodi",
        lambda *_a, **_k: {"kodi": "not-found", "playlist": "configured"},
    )
    monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})
    monkeypatch.setattr(
        crs, "install_kodi_iptv_simple", lambda source: {"source": str(source)}
    )
    monkeypatch.setattr(
        crs, "install_kodi_inputstreams", lambda source: {"source": str(source)}
    )
    monkeypatch.setattr(crs, "_start_validate", lambda preset: (True, preset, "job-v"))
    monkeypatch.setattr(
        crs, "_cancel_current_job", lambda job_id: (True, job_id, HTTPStatus.OK)
    )
    monkeypatch.setattr(crs, "_save_config", lambda *args: {"ok": True, "args": args})
    monkeypatch.setattr(
        crs, "_start_pipeline_cmd", lambda command, label: (True, label, "job-p")
    )
    with server_for() as (port, _store):
        kodi = payload(request(port, "POST", "/api/kodi/setup", {}, token=True)[2])
        assert kodi["ok"] is False and "não foi encontrado" in kodi["message"]
        addon = payload(
            request(
                port,
                "POST",
                "/api/kodi/install-addon",
                {"source": "/tmp/addon"},
                token=True,
            )[2]
        )
        assert addon["ok"] is True
        streams = payload(
            request(
                port,
                "POST",
                "/api/kodi/install-inputstreams",
                {"source_root": "/tmp/addons"},
                token=True,
            )[2]
        )
        assert streams["ok"] is True
        validated = payload(
            request(port, "POST", "/api/validate", {"preset": "invalid"}, token=True)[2]
        )
        assert validated["message"] == "fast" and validated["job_id"] == "job-v"
        cancelled = payload(
            request(port, "POST", "/api/cancel", {"job_id": "j"}, token=True)[2]
        )
        assert cancelled["message"] == "j"
        saved = payload(
            request(
                port,
                "POST",
                "/api/config/save",
                {"name": "sources", "content": "x"},
                token=True,
            )[2]
        )
        assert saved["ok"] is True
        pipeline = payload(request(port, "POST", "/api/update", {}, token=True)[2])
        assert pipeline["job_id"] == "job-p"
