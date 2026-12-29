"""Testes unitários para o servidor local do Streamworks."""

from __future__ import annotations

import json
import ssl
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import control_room_server as crs  # noqa: E402
from iptv_logo import TvLogoIndex  # noqa: E402
from control_room_server import (  # noqa: E402
    CONTROL_TOKEN,
    CONTROL_TOKEN_HEADER,
    ROOT,
    ChannelStore,
    _PIPELINE_ENDPOINTS,
    _MUTATING_PATHS,
    _authorized_mutation,
    _logo_candidates_for_channel,
    _logo_proxy_response,
    _request_host_allowed,
    _streamworks_command,
    _tor_proxy_environment,
    _validation_presets_payload,
    _write_binary_response,
    hls_proxy_response,
    json_response,
    resolve_static,
)
from iptv_pipeline import VALIDATION_PRESETS  # noqa: E402


class _MemoryWriter:
    def __init__(self) -> None:
        self.data = b""

    def write(self, raw: bytes) -> int:
        self.data += raw
        return len(raw)


class _BrokenWriter:
    def write(self, raw: bytes) -> int:
        raise BrokenPipeError("client disconnected")


class _DummyHandler:
    def __init__(self, writer, request_headers: dict[str, str] | None = None) -> None:
        self.wfile = writer
        self.headers = request_headers or {}
        self.status: int | None = None
        self.sent_headers: list[tuple[str, str]] = []
        self.ended = False

    def send_response(self, status: int) -> None:
        self.status = status

    def send_header(self, key: str, value: str) -> None:
        self.sent_headers.append((key, value))

    def end_headers(self) -> None:
        self.ended = True


class _ProxyHandler:
    def __init__(self, writer, request_headers: dict[str, str] | None = None) -> None:
        self.wfile = writer
        self.headers = request_headers or {}
        self.status: int | None = None
        self.sent_headers: list[tuple[str, str]] = []
        self.ended = False
        self.error: tuple[int, str] | None = None

    def send_response(self, status: int) -> None:
        self.status = status

    def send_header(self, key: str, value: str) -> None:
        self.sent_headers.append((key, value))

    def end_headers(self) -> None:
        self.ended = True

    def send_error(self, status: int, message: str = "") -> None:
        self.status = status
        self.error = (status, message)


class _FakeRelay:
    def __init__(self) -> None:
        self.remembered: list[str] = []

    def is_allowed(self, url: str) -> bool:
        return True

    def remember(self, url: str) -> None:
        self.remembered.append(url)

    def rewrite_manifest(self, raw: bytes, base_url: str) -> bytes:
        return raw


class _FakeHeaders:
    def __init__(self, content_type: str = "video/mp2t") -> None:
        self.content_type = content_type

    def get_content_type(self) -> str:
        return self.content_type

    def get(self, _key: str) -> str | None:
        return None


class _FakeResponse:
    status = 200
    headers = _FakeHeaders()

    def __init__(
        self, chunks: list[bytes] | None = None, content_type: str = "video/mp2t"
    ) -> None:
        self._chunks = list(chunks or [b"segment-data"])
        self.headers = _FakeHeaders(content_type)

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def read(self, _size: int = -1) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""

    def geturl(self) -> str:
        return "http://example.test/live/seg.ts"


def test_json_response_writes_utf8_json_with_existing_contract() -> None:
    writer = _MemoryWriter()
    handler = _DummyHandler(writer)

    json_response(handler, {"ok": True, "titulo": "Ação 🇧🇷"}, status=201)

    assert handler.status == 201
    assert ("Content-Type", "application/json; charset=utf-8") in handler.sent_headers
    assert (
        "Access-Control-Allow-Origin",
        "http://127.0.0.1:8472",
    ) in handler.sent_headers
    payload = json.loads(writer.data.decode("utf-8"))
    assert payload == {"ok": True, "titulo": "Ação 🇧🇷"}


def test_binary_response_ignores_client_disconnect() -> None:
    handler = _DummyHandler(_BrokenWriter())

    _write_binary_response(
        handler,
        b"static-bytes",
        content_type="application/octet-stream",
        cache_control="public, max-age=60",
    )

    assert handler.status == 200
    assert handler.ended is True


def test_json_response_ignores_client_disconnect_after_headers() -> None:
    handler = _DummyHandler(_BrokenWriter())

    json_response(handler, {"ok": True})

    assert handler.status == 200
    assert handler.ended is True


def test_hls_proxy_response_adds_cors_and_writes_segment(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server.urlopen", lambda *_args, **_kwargs: _FakeResponse()
    )
    writer = _MemoryWriter()
    handler = _ProxyHandler(writer)
    relay = _FakeRelay()

    hls_proxy_response(handler, relay, "http://example.test/live/seg.ts")

    assert handler.status == 200
    assert handler.ended is True
    assert writer.data == b"segment-data"
    assert (
        "Access-Control-Allow-Origin",
        "http://127.0.0.1:8472",
    ) in handler.sent_headers
    assert ("Cache-Control", "no-store") in handler.sent_headers
    assert relay.remembered == ["http://example.test/live/seg.ts"]


def test_hls_proxy_response_ignores_player_disconnect(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server.urlopen", lambda *_args, **_kwargs: _FakeResponse()
    )
    handler = _ProxyHandler(_BrokenWriter())

    hls_proxy_response(handler, _FakeRelay(), "http://example.test/live/seg.ts")

    assert handler.status == 200
    assert handler.ended is True


def test_static_resolver_does_not_serve_config_files() -> None:
    assert resolve_static("/config/sources.txt") is None


class _RemotePlaylistResponse:
    def __init__(
        self,
        body: bytes,
        *,
        etag: str = "",
        last_modified: str = "",
    ) -> None:
        self.body = body
        self.headers = {
            "ETag": etag,
            "Last-Modified": last_modified,
        }

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        return self.body if size < 0 else self.body[:size]


def test_remote_playlist_settings_are_optional_and_bounded(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    assert crs._remote_playlist_settings() == ("", 15)

    (tmp_path / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "url": " https://example.test/functional.m3u ",
                    "interval_minutes": -8,
                }
            }
        )
    )

    assert crs._remote_playlist_settings() == (
        "https://example.test/functional.m3u",
        1,
    )


def test_remote_status_url_is_derived_without_leaking_playlist_query(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    (tmp_path / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "url": "https://example.test/p/token/playlists/functional.m3u?old=1"
                }
            }
        )
    )

    assert crs._remote_status_url() == (
        "https://example.test/p/token/dashboard/pipeline-status.json"
    )


def test_remote_status_payload_proxies_valid_json(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    (tmp_path / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "status_url": "https://example.test/private/status.json"
                }
            }
        )
    )
    body = json.dumps(
        {
            "ok": True,
            "schema_version": 1,
            "active_job": {"kind": "full-validation", "status": "running"},
        }
    ).encode()
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _RemotePlaylistResponse(body),
    )

    payload = crs._remote_status_payload()

    assert payload["ok"] is True
    assert payload["configured"] is True
    assert payload["active_job"] == {
        "kind": "full-validation",
        "status": "running",
    }


def test_remote_stats_url_lives_next_to_remote_status(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    (tmp_path / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "url": "https://example.test/p/token/playlists/functional.m3u"
                }
            }
        )
    )

    assert (
        crs._remote_stats_url() == "https://example.test/p/token/dashboard/stats.json"
    )


def test_remote_stats_payload_proxies_compact_snapshot(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    (tmp_path / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "url": "https://example.test/p/token/playlists/functional.m3u"
                }
            }
        )
    )
    body = json.dumps(
        {
            "ok": True,
            "stats": {"today": "2026-07-14", "metrics": {}, "history": []},
            "latest_validation": {"total_checked": 40687, "source_ranking": []},
        }
    ).encode()
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _RemotePlaylistResponse(body),
    )

    payload = crs._remote_stats_payload()

    assert payload is not None
    assert payload["source"] == "remote"
    assert payload["generated"] is True
    assert payload["stats"]["today"] == "2026-07-14"
    assert payload["latest_validation"]["total_checked"] == 40687


def test_remote_stats_payload_is_none_without_config_or_on_error(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    assert crs._remote_stats_payload() is None

    (tmp_path / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "url": "https://example.test/p/token/playlists/functional.m3u"
                }
            }
        )
    )
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(URLError("offline")),
    )
    assert crs._remote_stats_payload() is None


def test_remote_playlist_sync_creates_parent_and_replaces_catalog_atomically(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    current_dir = tmp_path / "missing" / "playlists" / "current"
    config_dir.mkdir()
    (config_dir / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"url": "https://example.test/list.m3u"}})
    )
    body = b"#EXTM3U\n#EXTINF:-1,Canal\nhttps://stream.test/live\n"
    requests: list[Request] = []

    def fake_urlopen(request: Request, *, timeout: int):
        requests.append(request)
        # Caminho feliz não paga o timeout longo: falha em 10 s, não em 60 s.
        assert timeout == crs.REMOTE_PLAYLIST_TIMEOUTS[0]
        return _RemotePlaylistResponse(
            body,
            etag='"catalog-v2"',
            last_modified="Mon, 13 Jul 2026 12:00:00 GMT",
        )

    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "CURRENT_DIR", current_dir)
    monkeypatch.setattr(crs, "urlopen", fake_urlopen)
    state: dict[str, str] = {}

    # O status carrega a adoção do snapshot: sem republicar, a playlist nova em
    # current/ nunca chegaria ao catálogo servido.
    status = crs._sync_remote_playlist_once(state)
    assert status.startswith(f"atualizado ({len(body)} bytes); snapshot publicado")
    assert current_dir.is_dir()
    assert (current_dir / "functional.m3u").read_bytes() == body
    assert not (current_dir / "functional.m3u.tmp").exists()
    assert state == {
        "etag": '"catalog-v2"',
        "last_modified": "Mon, 13 Jul 2026 12:00:00 GMT",
    }

    crs._sync_remote_playlist_once(state)
    assert requests[1].get_header("If-none-match") == '"catalog-v2"'
    assert (
        requests[1].get_header("If-modified-since") == "Mon, 13 Jul 2026 12:00:00 GMT"
    )


def test_remote_playlist_sync_retries_network_failures_with_escalating_timeout(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    current_dir = tmp_path / "current"
    config_dir.mkdir()
    current_dir.mkdir()
    (config_dir / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"url": "https://example.test/list.m3u"}})
    )
    body = b"#EXTM3U\n#EXTINF:-1,Canal\nhttps://stream.test/live\n"
    timeouts: list[int] = []

    def flaky_urlopen(_request: Request, *, timeout: int):
        timeouts.append(timeout)
        if len(timeouts) < 3:
            raise TimeoutError("urlopen timed out")
        return _RemotePlaylistResponse(body)

    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "CURRENT_DIR", current_dir)
    monkeypatch.setattr(crs, "REMOTE_PLAYLIST_RETRY_DELAY", 0)
    monkeypatch.setattr(crs, "urlopen", flaky_urlopen)

    assert crs._sync_remote_playlist_once({}).startswith(
        f"atualizado ({len(body)} bytes)"
    )
    assert timeouts == list(crs.REMOTE_PLAYLIST_TIMEOUTS)
    assert (current_dir / "functional.m3u").read_bytes() == body


def test_remote_playlist_sync_gives_up_after_all_attempts(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    current_dir = tmp_path / "current"
    config_dir.mkdir()
    current_dir.mkdir()
    (config_dir / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"url": "https://example.test/list.m3u"}})
    )
    target = current_dir / "functional.m3u"
    target.write_bytes(b"#EXTM3U\nlocal\n")
    calls = 0

    def always_down(_request: Request, *, timeout: int):
        nonlocal calls
        calls += 1
        raise URLError("offline")

    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "CURRENT_DIR", current_dir)
    monkeypatch.setattr(crs, "REMOTE_PLAYLIST_RETRY_DELAY", 0)
    monkeypatch.setattr(crs, "urlopen", always_down)

    status = crs._sync_remote_playlist_once({})
    assert calls == len(crs.REMOTE_PLAYLIST_TIMEOUTS)
    assert status.startswith("falha de rede:")
    assert "3 tentativas" in status
    # A playlist local sobrevive à indisponibilidade do host remoto.
    assert target.read_bytes() == b"#EXTM3U\nlocal\n"


def test_remote_playlist_sync_does_not_retry_http_errors(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"url": "https://example.test/list.m3u"}})
    )
    calls = 0

    def refuses(_request: Request, *, timeout: int):
        nonlocal calls
        calls += 1
        raise HTTPError("https://example.test/list.m3u", 403, "forbidden", {}, None)

    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "REMOTE_PLAYLIST_RETRY_DELAY", 0)
    monkeypatch.setattr(crs, "urlopen", refuses)

    # Um código de status não melhora por insistir; repetir só atrasaria o ciclo.
    assert crs._sync_remote_playlist_once({}) == "HTTP 403"
    assert calls == 1


def test_remote_playlist_sync_aborts_backoff_on_shutdown(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"url": "https://example.test/list.m3u"}})
    )
    calls = 0

    def always_down(_request: Request, *, timeout: int):
        nonlocal calls
        calls += 1
        crs._server_shutting_down.set()
        raise TimeoutError("urlopen timed out")

    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "urlopen", always_down)
    try:
        status = crs._sync_remote_playlist_once({})
    finally:
        crs._server_shutting_down.clear()
    # O backoff é aguardado no evento de shutdown: encerrar não espera o ciclo.
    assert calls == 1
    assert status.endswith("(encerrando)")


def test_remote_playlist_sync_rejects_invalid_or_oversized_response(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    current_dir = tmp_path / "current"
    config_dir.mkdir()
    current_dir.mkdir()
    (config_dir / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"url": "https://example.test/list.m3u"}})
    )
    target = current_dir / "functional.m3u"
    target.write_bytes(b"#EXTM3U\nold\n")
    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "CURRENT_DIR", current_dir)

    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _RemotePlaylistResponse(b"not a playlist"),
    )
    assert "não é M3U" in crs._sync_remote_playlist_once({})
    assert target.read_bytes() == b"#EXTM3U\nold\n"

    # O catálogo publicado passou de 64 MiB em 2026-12: o teto precisa de folga.
    assert crs.REMOTE_PLAYLIST_MAX_BYTES >= 128 * 1024 * 1024
    monkeypatch.setattr(crs, "REMOTE_PLAYLIST_MAX_BYTES", 2 * 1024 * 1024)
    oversized = b"#EXTM3U\n" + b"x" * crs.REMOTE_PLAYLIST_MAX_BYTES
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _RemotePlaylistResponse(oversized),
    )
    assert "excede 2 MiB" in crs._sync_remote_playlist_once({})
    assert target.read_bytes() == b"#EXTM3U\nold\n"


def test_mutating_api_requires_control_token() -> None:
    handler = _ProxyHandler(_MemoryWriter())

    assert _authorized_mutation(handler, "/api/play") is False
    assert handler.status == 401


def test_mutating_api_accepts_valid_control_token() -> None:
    handler = _ProxyHandler(
        _MemoryWriter(),
        request_headers={CONTROL_TOKEN_HEADER: CONTROL_TOKEN},
    )

    assert _authorized_mutation(handler, "/api/play") is True
    assert handler.status is None


def test_valid_cookie_is_not_masked_by_stale_electron_header() -> None:
    handler = _ProxyHandler(
        _MemoryWriter(),
        request_headers={
            CONTROL_TOKEN_HEADER: "token-from-new-electron-process",
            "Cookie": f"iptv_control_token={CONTROL_TOKEN}",
        },
    )

    assert _authorized_mutation(handler, "/api/play") is True


def test_every_pipeline_endpoint_requires_control_token() -> None:
    assert set(_PIPELINE_ENDPOINTS).issubset(_MUTATING_PATHS)
    for path in _PIPELINE_ENDPOINTS:
        handler = _ProxyHandler(_MemoryWriter())
        assert _authorized_mutation(handler, path) is False, path
        assert handler.status == 401, path


def test_streamworks_command_uses_current_python_and_consolidated_entrypoint() -> None:
    command = _streamworks_command("validate", "--preset", "overnight")

    assert command == [
        sys.executable,
        "-u",
        str(ROOT / "src" / "iptv_ops.py"),
        "validate",
        "--preset",
        "overnight",
    ]
    assert Path(command[2]).is_file()


def test_tor_proxy_environment_loads_settings_and_hardens_dns(
    monkeypatch, tmp_path
) -> None:
    settings = tmp_path / "gui_settings.json"
    settings.write_text(
        json.dumps(
            {"proxy": {"all_proxy": "socks5://127.0.0.1:9050", "no_proxy": "localhost"}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("control_room_server.CONFIG_DIR", tmp_path)

    env, error = _tor_proxy_environment()

    assert error is None
    assert env["ALL_PROXY"] == "socks5h://127.0.0.1:9050"
    assert env["HTTPS_PROXY"] == env["ALL_PROXY"]
    assert env["IPTV_ACTIVE_PROBE"] == "0"


@pytest.mark.parametrize("command", ["validate", *_PIPELINE_ENDPOINTS.values()])
def test_every_ui_operation_is_a_real_cli_command(tmp_path, command) -> None:
    completed = subprocess.run(
        _streamworks_command(command, "--help"),
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 0, completed.stderr
    assert "usage:" in completed.stdout
    assert command in completed.stdout.splitlines()[0]


def _post_json(port: int, path: str, payload: dict | None = None) -> dict:
    request = Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload or {}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Origin": "http://127.0.0.1:8472",
            CONTROL_TOKEN_HEADER: CONTROL_TOKEN,
        },
        method="POST",
    )
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def test_backend_state_advertises_the_operations_api_contract(monkeypatch) -> None:
    class _StateMpv:
        @staticmethod
        def state() -> dict:
            return {"running": False, "socket": "/tmp/test.sock"}

    def fail_if_dashboard_is_built() -> None:
        raise AssertionError("/api/state must not rebuild the dashboard")

    monkeypatch.setattr(crs, "ensure_dashboard", fail_if_dashboard_is_built)
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(_StateMpv(), object(), object())
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        with urlopen(
            f"http://127.0.0.1:{server.server_address[1]}/api/state", timeout=5
        ) as response:
            payload = json.load(response)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["api_version"] == crs.CONTROL_API_VERSION == 3
    assert "scoped_job_control" in payload["capabilities"]
    assert "published_catalog_snapshot" in payload["capabilities"]
    assert response.headers["ETag"].startswith('"')
    assert response.headers["Cache-Control"] == "no-cache"


def test_backend_state_returns_not_modified_for_matching_etag() -> None:
    class _StateMpv:
        @staticmethod
        def state() -> dict:
            return {"running": False, "socket": "/tmp/test.sock"}

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(_StateMpv(), object(), object())
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/api/state"
    try:
        with urlopen(url, timeout=5) as response:
            etag = response.headers["ETag"]

        request = Request(url, headers={"If-None-Match": f'W/{etag}, "other"'})
        try:
            urlopen(request, timeout=5)
        except HTTPError as exc:
            try:
                assert exc.code == HTTPStatus.NOT_MODIFIED
                assert exc.headers["ETag"] == etag
                assert exc.headers["Cache-Control"] == "no-cache"
                assert exc.read() == b""
            finally:
                exc.close()
        else:
            raise AssertionError("matching ETag must return 304")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_ensure_dashboard_reuses_the_materialized_artifact(
    tmp_path: Path, monkeypatch
) -> None:
    dashboard = tmp_path / "dashboard" / "index.html"
    dashboard.parent.mkdir()
    dashboard.write_text("ready", encoding="utf-8")

    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard)

    def fail_if_stats_are_built() -> None:
        raise AssertionError("existing dashboard must not rebuild stats")

    monkeypatch.setattr(crs, "build_stats", fail_if_stats_are_built)

    assert crs.ensure_dashboard() == dashboard


def test_ensure_dashboard_builds_a_missing_artifact(
    tmp_path: Path, monkeypatch
) -> None:
    dashboard = tmp_path / "dashboard" / "index.html"
    stats = {"run_id": "test-run"}
    calls: list[dict] = []

    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard)
    monkeypatch.setattr(crs, "build_stats", lambda: stats)

    def render(received: dict) -> Path:
        calls.append(received)
        return dashboard

    monkeypatch.setattr(crs, "render_dashboard", render)

    assert crs.ensure_dashboard() == dashboard
    assert calls == [stats]


def test_ensure_dashboard_builds_missing_artifact_once_under_concurrency(
    tmp_path: Path, monkeypatch
) -> None:
    dashboard = tmp_path / "dashboard" / "index.html"
    calls = 0

    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard)

    def build() -> dict:
        nonlocal calls
        calls += 1
        return {"run_id": "concurrent-test"}

    def render(_stats: dict) -> Path:
        dashboard.parent.mkdir()
        dashboard.write_text("ready", encoding="utf-8")
        return dashboard

    monkeypatch.setattr(crs, "build_stats", build)
    monkeypatch.setattr(crs, "render_dashboard", render)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: crs.ensure_dashboard(), range(20)))

    assert results == [dashboard] * 20
    assert calls == 1


def test_cors_preflight_emits_credentials_header_once() -> None:
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(object(), object(), object())
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_address[1]}/api/categories",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": CONTROL_TOKEN_HEADER,
            },
            method="OPTIONS",
        )
        with urlopen(request, timeout=5) as response:
            credentials = response.headers.get_all("Access-Control-Allow-Credentials")
            allowed_origin = response.headers.get("Access-Control-Allow-Origin")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert credentials == ["true"]
    assert allowed_origin == "http://localhost:5173"


def test_every_pipeline_http_button_dispatches_the_expected_command(
    monkeypatch,
) -> None:
    calls: list[tuple[list[str], str]] = []
    monkeypatch.setattr(crs, "_streamworks_command", lambda *args: ["python", *args])
    monkeypatch.setattr(
        crs,
        "_start_pipeline_cmd",
        lambda command, label, **_kwargs: (
            calls.append((command, label)) or (True, "ok", f"job-{label}")
        ),
    )
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(object(), object(), object())
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        for endpoint, command in _PIPELINE_ENDPOINTS.items():
            response = _post_json(port, endpoint)
            assert response["ok"] is True
            assert response["job_id"] == f"job-{command}"
            assert calls[-1] == (["python", command], command)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_validate_http_returns_the_job_id_captured_by_start(monkeypatch) -> None:
    monkeypatch.setattr(
        crs, "_start_validate", lambda _preset: (True, "ok", "job-from-start")
    )
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(object(), object(), object())
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        response = _post_json(
            server.server_address[1], "/api/validate", {"preset": "overnight"}
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert response["job_id"] == "job-from-start"


def test_cancel_rejects_a_stale_job_id_without_signalling(monkeypatch) -> None:
    class _RunningProcess:
        pid = 12345

        @staticmethod
        def poll() -> None:
            return None

    original_state = dict(crs._update_state)
    monkeypatch.setattr(crs, "_update_proc", _RunningProcess())
    signal_calls: list[tuple[int, int]] = []
    monkeypatch.setattr(
        crs.os, "killpg", lambda pid, sig: signal_calls.append((pid, sig))
    )
    try:
        crs._update_state.update(
            {"running": True, "job_id": "job-current", "cancelled": False, "log": []}
        )
        ok, message, status = crs._cancel_current_job("job-stale")
    finally:
        crs._update_state.clear()
        crs._update_state.update(original_state)

    assert ok is False
    assert status == 409
    assert "operação ativa mudou" in message.lower()
    assert signal_calls == []


def test_server_shutdown_escalates_until_the_active_job_exits(monkeypatch) -> None:
    class _StubbornProcess:
        pid = 12345

        def __init__(self) -> None:
            self.wait_calls: list[int] = []

        @staticmethod
        def poll() -> None:
            return None

        def wait(self, timeout: int) -> int:
            self.wait_calls.append(timeout)
            if timeout in {5, 3}:
                raise crs.subprocess.TimeoutExpired("streamworks", timeout)
            return -9

    process = _StubbornProcess()
    original_state = dict(crs._update_state)
    monkeypatch.setattr(crs, "_update_proc", process)
    signals: list[int] = []
    monkeypatch.setattr(
        crs,
        "_signal_job_group",
        lambda _process, signum: signals.append(signum),
    )
    try:
        crs._update_state.update({"running": True, "cancelled": False, "log": []})
        crs._terminate_current_job()
        cancelled = crs._update_state["cancelled"]
        log = list(crs._update_state["log"])
    finally:
        crs._update_state.clear()
        crs._update_state.update(original_state)

    assert signals == [crs.signal.SIGINT, crs.signal.SIGTERM, crs.signal.SIGKILL]
    assert process.wait_calls == [5, 3, 2]
    assert cancelled is True
    assert any("SIGTERM" in line for line in log)
    assert any("forçado" in line for line in log)


def test_kodi_setup_http_contract_always_returns_normalized_status(monkeypatch) -> None:
    normalized = {
        "kodi_binary": "",
        "pvr_iptvsimple": "installed",
        "checked_addon_dirs": [],
        "missing_inputstreams": [],
        "settings_file": "/tmp/settings.xml",
        "settings_exists": True,
        "default_playlist": "/tmp/functional.m3u",
        "default_playlist_exists": True,
    }
    monkeypatch.setattr(
        crs,
        "launch_kodi",
        lambda *_args, **_kwargs: {
            "kodi": "not-found",
            "settings": "/tmp/settings.xml",
        },
    )
    monkeypatch.setattr(crs, "kodi_status", lambda: normalized)
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(object(), object(), object())
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        result = _post_json(
            server.server_address[1], "/api/kodi/setup", {"remote": True}
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert result["ok"] is False
    assert result["kodi"] == normalized
    assert result["details"]["kodi"] == "not-found"
    assert "não foi encontrado" in result["message"]


def test_request_host_allows_android_emulator_loopback_alias() -> None:
    handler = _ProxyHandler(_MemoryWriter(), request_headers={"Host": "10.0.2.2:8472"})

    assert _request_host_allowed(handler) is True


def test_request_host_allows_tailscale_cgnat_range() -> None:
    # Tailscale usa 100.64.0.0/10 (CGNAT, RFC 6598) — iPad/iPhone via VPN mesh.
    for ip in ("100.64.0.10", "100.120.92.69", "100.121.71.70", "100.127.255.255"):
        handler = _ProxyHandler(_MemoryWriter(), request_headers={"Host": f"{ip}:8472"})
        assert _request_host_allowed(handler) is True, ip


def test_request_host_rejects_public_and_adjacent_ranges() -> None:
    # IPs fora do CGNAT (inclusive adjacentes aos limites) e DNS names são bloqueados.
    for ip in ("100.63.255.255", "100.128.0.1", "8.8.8.8", "1.1.1.1"):
        handler = _ProxyHandler(_MemoryWriter(), request_headers={"Host": f"{ip}:8472"})
        assert _request_host_allowed(handler) is False, ip
    handler = _ProxyHandler(
        _MemoryWriter(), request_headers={"Host": "evil.example:8472"}
    )
    assert _request_host_allowed(handler) is False


def test_request_host_allows_tailscale_ipv6_ula() -> None:
    handler = _ProxyHandler(
        _MemoryWriter(), request_headers={"Host": "[fd7a:115c:a1e0:ab12::1]:8472"}
    )
    assert _request_host_allowed(handler) is True


def test_validation_presets_payload_uses_pipeline_contract() -> None:
    payload = _validation_presets_payload()
    preset_ids = [preset["id"] for preset in payload["presets"]]

    assert payload["default"] == "fast"
    assert preset_ids == list(VALIDATION_PRESETS)
    for preset in payload["presets"]:
        source = VALIDATION_PRESETS[preset["id"]]
        assert preset["workers"] == source["workers"]
        assert preset["timeout"] == source["timeout"]
        assert preset["hint"] == f"{source['workers']}w · {source['timeout']}s"


class _FakeStore:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed

    def logo_allowed(self, _url: str) -> bool:
        return self.allowed


def test_logo_proxy_rejects_urls_outside_catalog() -> None:
    handler = _ProxyHandler(_MemoryWriter())

    _logo_proxy_response(handler, _FakeStore(False), "https://cdn.example/logo.png")

    assert handler.status == 403


def test_logo_candidates_include_curated_and_generated_fallbacks() -> None:
    curated_channel = {
        "title": "ESPN 4 HD",
        "logo": "",
        "tvg_id": "ESPN4.br",
    }
    generated_channel = {
        "title": "ESPN 2 HD",
        "logo": "",
        "tvg_id": "ESPN2.br",
    }

    index = TvLogoIndex.from_paths(
        [
            "countries/brazil/espn-4-br.png",
            "countries/brazil/espn-2-br.png",
            "countries/brazil/espn2-br.png",
        ]
    )
    curated = _logo_candidates_for_channel(curated_channel, index=index)
    generated = _logo_candidates_for_channel(generated_channel, index=index)

    assert curated[0].endswith("/brazil/espn-4-br.png")
    assert generated[0].endswith("/brazil/espn-2-br.png")
    assert (
        "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/brazil/espn2-br.png"
        in generated
    )
    assert all("/countries/" in candidate for candidate in [*curated, *generated])


def test_logo_candidates_only_offer_files_the_index_confirms() -> None:
    channel = {"title": "ESPN 2 HD", "logo": "", "tvg_id": "ESPN2.br"}
    index = TvLogoIndex.from_paths(["countries/portugal/espn-2-pt.png"])

    assert _logo_candidates_for_channel(channel, index=index) == [
        "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/portugal/espn-2-pt.png"
    ]
    # Dica curada que saiu do repositório também deixa de ser oferecida.
    stale_hint = {"title": "Globo HD", "logo": "", "tvg_id": ""}
    assert _logo_candidates_for_channel(stale_hint, index=index) == []


def test_logo_candidates_without_index_keep_hints_and_drop_guesses() -> None:
    empty = TvLogoIndex.empty(source="test")

    hinted = _logo_candidates_for_channel({"title": "Globo HD"}, index=empty)
    guessed = _logo_candidates_for_channel({"title": "Canal Xyz"}, index=empty)

    assert hinted == [
        "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/brazil/globo-br.png"
    ]
    assert guessed == []


def test_tv_logo_index_is_loaded_once_and_failures_are_retried_later(
    monkeypatch, tmp_path: Path
) -> None:
    calls: list[Path] = []
    loaded = TvLogoIndex.from_paths(["countries/brazil/globo-br.png"])
    results = [TvLogoIndex.empty(error="URLError"), loaded]
    clock = [1000.0]

    def fake_load(path: Path, **_kwargs: object) -> TvLogoIndex:
        calls.append(path)
        return results[min(len(calls), len(results)) - 1]

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "load_tv_logo_index", fake_load)
    monkeypatch.setattr(crs, "_TV_LOGO_INDEX", (0.0, None))
    monkeypatch.setattr(crs.time, "monotonic", lambda: clock[0])

    assert crs._tv_logo_index().entries == 0
    assert crs._tv_logo_index().entries == 0
    assert calls == [tmp_path / "cache" / "tv_logos_index.json"]

    clock[0] += crs._TV_LOGO_INDEX_RETRY_SECONDS + 1
    assert crs._tv_logo_index() is loaded
    clock[0] += crs._TV_LOGO_INDEX_RETRY_SECONDS + 1
    assert crs._tv_logo_index() is loaded
    assert len(calls) == 2


def test_channel_store_logo_allowed_accepts_logo_candidates(monkeypatch) -> None:
    store = ChannelStore()
    candidate = "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries/brazil/espn-br.png"
    store._logo_urls = ChannelStore._logo_allowlist(
        [
            {"logo": "", "logo_candidates": [candidate]},
            {"logo": "//cdn.example/relative.png"},
            {"logo": "file:///tmp/local.png", "logo_candidates": None},
        ]
    )
    monkeypatch.setattr(store, "refresh", lambda: None)

    assert store.logo_allowed(candidate) is True
    assert store.logo_allowed("https://cdn.example/relative.png") is True
    assert store.logo_allowed("https://cdn.example/other.png") is False
    assert store.logo_allowed("file:///tmp/local.png") is False


def test_channel_groups_sort_and_filter_by_country(monkeypatch) -> None:
    store = ChannelStore()
    monkeypatch.setattr(store, "refresh", lambda: None)
    groups = [
        {"key": "z", "display_name": "Zeta", "country": "BR", "variants": []},
        {"key": "a", "display_name": "Álpha", "country": "AR", "variants": []},
        {"key": "b", "display_name": "Beta", "country": "BR", "variants": []},
    ]
    store._by_category_groups = {"esportes": groups}
    store._all_channel_groups = groups

    result = store.get_channel_groups(category="esportes", sort_by="country")
    assert [(item["country"], item["display_name"]) for item in result["groups"]] == [
        ("AR", "Álpha"),
        ("BR", "Beta"),
        ("BR", "Zeta"),
    ]
    assert result["countries"] == [
        {"country": "AR", "count": 1},
        {"country": "BR", "count": 2},
    ]
    filtered = store.get_channel_groups(
        category="esportes", country="BR", sort_by="country"
    )
    assert [item["display_name"] for item in filtered["groups"]] == ["Beta", "Zeta"]


def test_image_payload_complete_rejects_truncated_known_formats() -> None:
    png_prefix = b"\x89PNG\r\n\x1a\nbody"
    assert not crs._image_payload_complete(png_prefix, "image/png")
    assert crs._image_payload_complete(
        png_prefix + b"\x00\x00\x00\x00IEND\xaeB`\x82",
        "image/png",
    )
    # Metadado depois do IEND (logo do Paulistão na Wikipédia) não é truncamento.
    assert crs._image_payload_complete(
        png_prefix + b"\x00\x00\x00\x00IEND\xaeB`\x82" + b"SEFT\x00",
        "image/png",
    )
    assert not crs._image_payload_complete(b"not xml", "image/svg+xml")
    assert not crs._image_payload_complete(b"<svg>", "image/svg+xml")
    assert crs._image_payload_complete(
        b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        "image/svg+xml",
    )
    assert not crs._image_payload_complete(b"", "image/jpeg")
    assert crs._image_payload_complete(b"\xff\xd8body\xff\xd9\n", "image/jpeg")
    assert not crs._image_payload_complete(b"\xff\xd8body", "image/jpg")
    assert crs._image_payload_complete(b"GIF89abody;\n", "image/gif")
    assert not crs._image_payload_complete(b"GIF87abody", "image/gif")
    webp = b"RIFF" + (8).to_bytes(4, "little") + b"WEBPdata"
    assert crs._image_payload_complete(webp, "image/webp")
    assert not crs._image_payload_complete(webp[:-1], "image/webp")
    assert crs._image_payload_complete(b"opaque", "image/avif; charset=binary")


def test_channel_store_prefers_complete_snapshot(monkeypatch, tmp_path) -> None:
    import hashlib

    snapshot = tmp_path / "snapshots" / "run-1"
    snapshot.mkdir(parents=True)
    playlist = snapshot / "functional.m3u"
    playlist.write_text(
        "#EXTM3U\n#EXTINF:-1,Canal\nhttps://stream.example/live.m3u8\n",
        encoding="utf-8",
    )
    digest = hashlib.sha256(playlist.read_bytes()).hexdigest()
    (snapshot / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "artifacts": ["functional.m3u"],
                "sha256": {"functional.m3u": digest},
            }
        ),
        encoding="utf-8",
    )
    pointer = tmp_path / "current.json"
    pointer.write_text(
        json.dumps({"run_id": "run-1", "snapshot": str(snapshot)}), encoding="utf-8"
    )
    monkeypatch.setattr("control_room_server.CURRENT_SNAPSHOT_POINTER", pointer)
    assert ChannelStore()._playlist_path() == playlist


def test_channel_store_published_snapshot_requires_atomic_source(
    monkeypatch, tmp_path
) -> None:
    store = ChannelStore()
    store._run_id = "run-1"
    store._path = tmp_path / "snapshots" / "run-1" / "functional.m3u"
    store._mtime = 123.456
    store._channels = [{"source": "source-a"}, {"source": "source-b"}]
    store._categories = [{"slug": "todos", "title": "Todos", "count": 1}]
    store._by_category_groups = {
        "todos": [
            {
                "display_name": "Canal",
                "brand": "Canal",
                "variants": [],
                "_internal": "x",
            }
        ]
    }
    monkeypatch.setattr(store, "refresh", lambda: None)

    payload = store.published_catalog_snapshot()

    assert payload is not None
    assert payload["contract"] == "streamworks_catalog_snapshot_v1"
    assert payload["run_id"] == "run-1"
    snapshot = payload["snapshot"]
    assert isinstance(snapshot, dict)
    assert snapshot["channelCount"] == 2
    assert snapshot["sourceCount"] == 2
    assert "_internal" not in snapshot["groupsByCategory"]["todos"][0]

    store._path = tmp_path / "current" / "functional.m3u"
    assert store.published_catalog_snapshot() is None


def test_catalog_snapshot_endpoint_returns_versioned_complete_contract(
    monkeypatch,
) -> None:
    class SnapshotStore:
        def published_catalog_snapshot(self):
            return {
                "contract": "streamworks_catalog_snapshot_v1",
                "run_id": "run-1",
                "snapshot": {
                    "builtAt": 1,
                    "sourceCount": 1,
                    "channelCount": 1,
                    "categories": [],
                    "groupsByCategory": {},
                    "brandsByCategory": {},
                },
            }

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(object(), object(), SnapshotStore())
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        with urlopen(
            f"http://127.0.0.1:{server.server_address[1]}/api/catalog-snapshot",
            timeout=5,
        ) as response:
            payload = json.load(response)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["ok"] is True
    assert payload["contract"] == "streamworks_catalog_snapshot_v1"
    assert payload["run_id"] == "run-1"


def test_logo_proxy_accepts_catalog_image(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server._is_private_network_host", lambda _host: False
    )
    monkeypatch.setattr(
        "control_room_server.urlopen",
        lambda *_args, **_kwargs: _FakeResponse([b"png"], "image/png"),
    )
    handler = _ProxyHandler(_MemoryWriter())

    _logo_proxy_response(handler, _FakeStore(True), "https://cdn.example/logo.png")

    assert handler.status == 200
    assert handler.wfile.data == b"png"


def test_logo_proxy_rejects_tls_verification_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        "control_room_server._is_private_network_host", lambda _host: False
    )
    calls: list[dict] = []

    def fake_urlopen(*_args, **kwargs):
        calls.append(kwargs)
        raise URLError(ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED"))

    monkeypatch.setattr("control_room_server.urlopen", fake_urlopen)
    handler = _ProxyHandler(_MemoryWriter())

    _logo_proxy_response(
        handler,
        _FakeStore(True),
        "https://tvpnlogopus.samsungcloud.tv/logo.png",
    )

    assert handler.status == 502
    assert len(calls) == 1
    assert "context" not in calls[0]


def test_logo_proxy_ignores_disconnect_while_sending_upstream_error(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "control_room_server._is_private_network_host", lambda _host: False
    )
    monkeypatch.setattr(
        "control_room_server.urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(URLError("offline")),
    )
    handler = _ProxyHandler(_BrokenWriter())

    def disconnected_send_error(_status: int, _message: str = "") -> None:
        raise BrokenPipeError("client disconnected")

    handler.send_error = disconnected_send_error  # type: ignore[method-assign]

    # A desconexão é esperada quando o <img> avança para o próximo candidato.
    _logo_proxy_response(handler, _FakeStore(True), "https://cdn.example/logo.png")


def test_channel_store_resolves_snapshot_by_run_id_when_path_is_foreign(
    monkeypatch, tmp_path
) -> None:
    """Ponteiro vindo do droplet traz caminho absoluto de lá (/opt/streamworks).

    O run_id é portável: o snapshot sincronizado tem de ser encontrado no
    diretório local, senão a UI cai calada na playlist legada.
    """
    import hashlib

    snapshots_dir = tmp_path / "snapshots"
    snapshot = snapshots_dir / "run-remoto"
    snapshot.mkdir(parents=True)
    playlist = snapshot / "functional.m3u"
    playlist.write_text(
        "#EXTM3U\n#EXTINF:-1,Canal\nhttps://stream.example/live.m3u8\n",
        encoding="utf-8",
    )
    digest = hashlib.sha256(playlist.read_bytes()).hexdigest()
    (snapshot / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "run-remoto",
                "artifacts": ["functional.m3u"],
                "sha256": {"functional.m3u": digest},
            }
        ),
        encoding="utf-8",
    )
    pointer = tmp_path / "current.json"
    pointer.write_text(
        json.dumps(
            {
                "run_id": "run-remoto",
                "snapshot": "/opt/streamworks/playlists/snapshots/run-remoto",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("control_room_server.CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr("control_room_server.SNAPSHOTS_DIR", snapshots_dir)
    assert ChannelStore()._playlist_path() == playlist


def test_channel_store_rejects_run_id_fallback_with_wrong_manifest(
    monkeypatch, tmp_path
) -> None:
    """A resolução por run_id não pode afrouxar a validação do manifesto."""
    snapshots_dir = tmp_path / "snapshots"
    snapshot = snapshots_dir / "run-remoto"
    snapshot.mkdir(parents=True)
    (snapshot / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    (snapshot / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "outro-run",
                "artifacts": ["functional.m3u"],
                "sha256": {"functional.m3u": "0" * 64},
            }
        ),
        encoding="utf-8",
    )
    pointer = tmp_path / "current.json"
    pointer.write_text(
        json.dumps({"run_id": "run-remoto", "snapshot": "/opt/streamworks/x"}),
        encoding="utf-8",
    )
    monkeypatch.setattr("control_room_server.CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr("control_room_server.SNAPSHOTS_DIR", snapshots_dir)
    assert ChannelStore()._snapshot_playlist_path("functional.m3u") is None
