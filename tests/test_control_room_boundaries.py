"""Contratos defensivos do servidor local e do bootstrap operacional."""

from __future__ import annotations

import json
import socket
import subprocess
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import control_room_server as crs
import pytest


@pytest.mark.parametrize(
    ("user_agent", "label"),
    [
        ("Mozilla iPad Safari", "ipad-safari"),
        ("Mozilla iPhone Safari", "iphone-safari"),
        ("Android Mobile", "android"),
        ("StreamWorks Electron", "electron"),
        ("Mozilla Safari", "safari"),
        ("Mozilla Chromium", "chromium"),
        ("curl/8", "unknown"),
    ],
)
def test_user_agent_labels(user_agent: str, label: str) -> None:
    assert crs._user_agent_label(user_agent) == label


def test_private_network_detection_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr(
        crs.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(socket.gaierror()),
    )
    assert crs._is_private_network_host("missing.test") is True
    monkeypatch.setattr(crs.socket, "getaddrinfo", lambda *_args, **_kwargs: [])
    assert crs._is_private_network_host("empty.test") is True
    monkeypatch.setattr(
        crs.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("invalid-ip", 0))],
    )
    assert crs._is_private_network_host("invalid.test") is True
    monkeypatch.setattr(
        crs.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("127.0.0.1", 0))],
    )
    assert crs._is_private_network_host("local.test") is True
    monkeypatch.setattr(
        crs.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("8.8.8.8", 0))],
    )
    assert crs._is_private_network_host("public.test") is False


def test_resolve_static_handles_spa_aliases_and_traversal(
    tmp_path: Path, monkeypatch
) -> None:
    dashboard = tmp_path / "dashboard" / "index.html"
    web = tmp_path / "web"
    current = tmp_path / "current"
    dashboard.parent.mkdir()
    web.mkdir()
    current.mkdir()
    dashboard.write_text("dashboard", encoding="utf-8")
    web.joinpath("index.html").write_text("app", encoding="utf-8")
    current.joinpath("functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard)
    monkeypatch.setattr(crs, "WEB_APP_DIR", web)
    monkeypatch.setattr(
        crs,
        "STATIC_ALIASES",
        (("app", web), ("", dashboard.parent), ("playlists/current", current)),
    )

    assert crs.resolve_static("/") == dashboard
    assert crs.resolve_static("/app") == web / "index.html"
    assert crs.resolve_static("/app/") == web / "index.html"
    assert crs.resolve_static("/playlists/current/functional.m3u") == (
        current / "functional.m3u"
    )
    assert crs.resolve_static("/app/../../outside") is None
    assert crs.resolve_static("/tests/private.txt") is None


def test_http_event_logging_is_structured_bounded_and_optional(
    monkeypatch, capsys
) -> None:
    handler = SimpleNamespace(
        client_address=("127.0.0.1", 1234),
        path="/api/test?secret=x",
        headers={
            "User-Agent": "Mozilla Chromium\nInjected",
            "Host": "localhost:8472",
            "Origin": "http://localhost",
            "X-Forwarded-For": "100.64.0.1",
        },
    )
    monkeypatch.delenv("IPTV_LOG_REQUESTS", raising=False)
    crs._log_http_event(handler, "request", detail="x" * 300)
    assert capsys.readouterr().err == ""

    monkeypatch.setenv("IPTV_LOG_REQUESTS", "true")
    crs._log_http_event(handler, "request", detail="x" * 300)
    line = capsys.readouterr().err
    payload = json.loads(line.removeprefix("[http] "))
    assert payload["event"] == "request"
    assert payload["path"] == "/api/test"
    assert payload["ua"] == "chromium"
    assert payload["xff"] == "100.64.0.1"
    assert payload["user_agent"] == "Mozilla Chromium\\nInjected"
    assert payload["detail"].endswith("…")


def test_latest_validation_prefers_ranking_and_bounds_rows(
    tmp_path: Path, monkeypatch
) -> None:
    reports = tmp_path / "reports"
    newest = reports / "2026-07-22"
    newest.mkdir(parents=True)
    rows = ["source,total,valid,invalid,success_rate"]
    rows.extend(f"source-{index},10,8,2,80" for index in range(45))
    newest.joinpath("ranking.csv").write_text("\n".join(rows), encoding="utf-8")
    monkeypatch.setattr(crs, "REPORTS_DIR", reports)

    result = crs._latest_validation_report()

    assert result["today"] == "2026-07-22"
    assert result["total_checked"] == 450
    assert result["valid"] == 360
    assert len(result["source_ranking"]) == 40


def test_latest_validation_falls_back_after_invalid_ranking(
    tmp_path: Path, monkeypatch
) -> None:
    reports = tmp_path / "reports"
    day = reports / "2026-07-22"
    day.mkdir(parents=True)
    day.joinpath("ranking.csv").write_text(
        "source,total,valid\nbroken,not-a-number,1\n", encoding="utf-8"
    )
    day.joinpath("validation.json").write_text(
        json.dumps(
            {
                "today": "2026-07-22",
                "total_checked": 1,
                "valid": 1,
                "invalid": 0,
                "source_ranking": [{"source": str(index)} for index in range(45)],
                "private": "omitted",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(crs, "REPORTS_DIR", reports)

    result = crs._latest_validation_report()

    assert result["valid"] == 1
    assert "private" not in result
    assert len(result["source_ranking"]) == 40


def test_main_initializes_and_always_closes_server(monkeypatch) -> None:
    events: list[str] = []
    started: list[tuple[object, tuple[object, ...]]] = []

    class Relay:
        def refresh(self) -> None:
            events.append("relay.refresh")

    class Store:
        def refresh(self) -> None:
            events.append("store.refresh")

    class Thread:
        def __init__(self, *, target, args=(), **_kwargs) -> None:
            self.target = target
            started.append((target, args))

        def start(self) -> None:
            events.append("thread.start")

    class Server:
        def __init__(self, address, _handler) -> None:
            assert address == ("127.0.0.1", 9999)
            events.append("server.init")

        def serve_forever(self) -> None:
            events.append("server.serve")
            raise KeyboardInterrupt

        def server_close(self) -> None:
            events.append("server.close")

    monkeypatch.setattr(crs.sys, "argv", ["control-room", "--port", "9999", "--open"])
    monkeypatch.setattr(crs, "ensure_dashboard", lambda: events.append("dashboard"))
    monkeypatch.setattr(crs, "MpvController", lambda _socket: object())
    monkeypatch.setattr(crs, "HlsRelay", Relay)
    monkeypatch.setattr(crs, "ChannelStore", Store)
    monkeypatch.setattr(crs.threading, "Thread", Thread)
    monkeypatch.setattr(crs, "make_handler", lambda *_args: object())
    monkeypatch.setattr(crs, "ControlRoomHTTPServer", Server)
    monkeypatch.setattr(crs, "maybe_open", lambda _url: events.append("open"))
    monkeypatch.setattr(crs.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(
        crs, "_terminate_current_job", lambda: events.append("terminate")
    )
    monkeypatch.setattr(
        crs, "_stop_transcode_sessions", lambda: events.append("transcode.stop")
    )

    assert crs.main() == 0
    assert events == [
        "dashboard",
        # O catálogo VOD é conferido em segundo plano desde o começo.
        "thread.start",
        "relay.refresh",
        "thread.start",
        "thread.start",
        "thread.start",
        "thread.start",
        "server.init",
        "open",
        "server.serve",
        # Antes do job: ele pode levar 10 s, e o app mata o servidor em 3 s.
        "transcode.stop",
        "terminate",
        "server.close",
    ]
    # A ronda do catálogo v2 sobe com o mesmo store que atende os pedidos.
    warm = [args for target, args in started if target is crs._catalog_v2_warm_loop]
    assert len(warm) == 1
    assert isinstance(warm[0][0], Store)


class _Headers(dict):
    def get_content_type(self) -> str:
        return self.get("Content-Type", "application/octet-stream")


class _Upstream:
    def __init__(
        self,
        body: bytes,
        *,
        content_type: str = "application/octet-stream",
        url: str = "https://cdn.test/item",
        status: int = 200,
    ) -> None:
        self.body = BytesIO(body)
        self.headers = _Headers({"Content-Type": content_type})
        self.url = url
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        return self.body.read(size)

    def geturl(self) -> str:
        return self.url


def test_logo_proxy_answers_bad_gateway_for_host_without_dns(monkeypatch) -> None:
    """Host de logo que saiu do DNS: 502, e a consulta não se repete por card."""
    errors: list[tuple[int, str]] = []
    reasons: list[str] = []
    lookups: list[str] = []
    clock = [1000.0]

    def lookup(host, *_args, **_kwargs):
        lookups.append(host)
        raise socket.gaierror()

    monkeypatch.setattr(crs, "_LOGO_DEAD_HOSTS", {})
    monkeypatch.setattr(crs.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(crs.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(crs, "_read_logo_proxy_cache", lambda _url: None)
    monkeypatch.setattr(
        crs,
        "_log_http_event",
        lambda *_args, **kwargs: reasons.append(kwargs.get("reason", "")),
    )
    monkeypatch.setattr(
        crs,
        "_safe_send_error",
        lambda _handler, status, message: errors.append((int(status), message)),
    )
    store = SimpleNamespace(logo_allowed=lambda _url: True)
    handler = SimpleNamespace()

    crs._logo_proxy_response(handler, store, "http://gone.test/a.png")
    first = len(lookups)
    crs._logo_proxy_response(handler, store, "http://gone.test/b.png")

    assert errors == [(502, "logo host inexistente")] * 2
    assert reasons == ["upstream_dns_error"] * 2
    assert first > 0
    assert len(lookups) == first

    clock[0] += crs._LOGO_DEAD_HOST_TTL + 1
    crs._logo_proxy_response(handler, store, "http://gone.test/c.png")
    assert len(lookups) > first
    assert errors[-1][0] == 502


def test_logo_dead_host_memory_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(crs, "_LOGO_DEAD_HOSTS", {})
    monkeypatch.setattr(crs, "_LOGO_DEAD_HOST_LIMIT", 2)
    monkeypatch.setattr(
        crs.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(socket.gaierror()),
    )
    for host in ("a.test", "b.test", "c.test"):
        assert crs._logo_host_unresolved(host) is True
    assert list(crs._LOGO_DEAD_HOSTS) == ["c.test"]
    monkeypatch.setattr(crs.socket, "getaddrinfo", lambda *_args, **_kwargs: [])
    assert crs._logo_host_unresolved("alive.test") is False
    assert crs._logo_host_known_dead("alive.test") is False


def test_logo_proxy_rejects_unsafe_and_upstream_failures(monkeypatch) -> None:
    handler = SimpleNamespace()
    errors: list[tuple[int, str]] = []
    monkeypatch.setattr(crs, "_log_http_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        crs,
        "_safe_send_error",
        lambda _handler, status, message: errors.append((int(status), message)),
    )
    store = SimpleNamespace(logo_allowed=lambda _url: False)
    crs._logo_proxy_response(handler, store, "invalid")
    crs._logo_proxy_response(handler, store, "https://public.test/logo.png")
    assert [status for status, _message in errors] == [400, 403]

    store.logo_allowed = lambda _url: True
    monkeypatch.setattr(crs, "_is_private_network_host", lambda _host: True)
    monkeypatch.setattr(
        crs.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("10.0.0.7", 0))],
    )
    crs._logo_proxy_response(handler, store, "https://private.test/logo.png")
    assert errors[-1] == (403, "logo host bloqueado")

    monkeypatch.setattr(crs, "_is_private_network_host", lambda _host: False)
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _Upstream(b"text", content_type="text/plain"),
    )
    crs._logo_proxy_response(handler, store, "https://public.test/logo.png")
    assert errors[-1][0] == 502

    for exception in (
        HTTPError("https://x", 404, "missing", {}, None),
        URLError("offline"),
        RuntimeError("unexpected"),
    ):
        monkeypatch.setattr(
            crs,
            "urlopen",
            lambda *_args, failure=exception, **_kwargs: (_ for _ in ()).throw(failure),
        )
        crs._logo_proxy_response(handler, store, "https://public.test/logo.png")
        assert errors[-1][0] == 502


def test_logo_proxy_limits_payload_and_writes_success(monkeypatch, tmp_path) -> None:
    handler = SimpleNamespace()
    monkeypatch.setattr(crs, "LOGO_CACHE_DIR", tmp_path)
    store = SimpleNamespace(logo_allowed=lambda _url: True)
    errors: list[int] = []
    writes: list[tuple[bytes, str]] = []
    monkeypatch.setattr(crs, "_log_http_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(crs, "_is_private_network_host", lambda _host: False)
    monkeypatch.setattr(
        crs,
        "_safe_send_error",
        lambda _handler, status, _message: errors.append(int(status)),
    )
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _Upstream(b"image", content_type="image/png"),
    )
    monkeypatch.setattr(
        crs,
        "_read_limited_response",
        lambda *_args: (_ for _ in ()).throw(ValueError("too large")),
    )
    crs._logo_proxy_response(handler, store, "https://public.test/logo.png")
    assert errors == [502]

    monkeypatch.setattr(
        crs, "_read_limited_response", lambda response, _limit: response.read()
    )
    monkeypatch.setattr(
        crs,
        "_write_binary_response",
        lambda _handler, data, *, content_type, **_kwargs: writes.append(
            (data, content_type)
        ),
    )
    crs._logo_proxy_response(handler, store, "https://public.test/logo.png")
    assert writes == [(b"image", "image/png")]

    # O segundo acesso é servido localmente mesmo se o upstream cair.
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(URLError("offline")),
    )
    crs._logo_proxy_response(handler, store, "https://public.test/logo.png")
    assert writes == [(b"image", "image/png"), (b"image", "image/png")]


def test_hls_proxy_contains_upstream_errors_and_rewrites_manifest(monkeypatch) -> None:
    handler = SimpleNamespace(headers={}, wfile=BytesIO())
    responses: list[tuple[dict, int]] = []
    monkeypatch.setattr(
        crs,
        "json_response",
        lambda _handler, payload, status=200: responses.append((payload, int(status))),
    )
    denied = SimpleNamespace(is_allowed=lambda _url: False)
    crs.hls_proxy_response(handler, denied, "https://cdn.test/list.m3u8")
    assert responses[-1][1] == 403

    relay = SimpleNamespace(
        is_allowed=lambda _url: True,
        remember=lambda _url: None,
        rewrite_manifest=lambda raw, _url: raw.replace(b"segment.ts", b"proxied.ts"),
    )
    for exception in (
        HTTPError("https://x", 503, "down", {}, None),
        URLError("offline"),
    ):
        monkeypatch.setattr(
            crs,
            "urlopen",
            lambda *_args, failure=exception, **_kwargs: (_ for _ in ()).throw(failure),
        )
        crs.hls_proxy_response(handler, relay, "https://cdn.test/list.m3u8")
        assert responses[-1][1] == 502

    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _Upstream(
            b"#EXTM3U\nsegment.ts\n",
            content_type="application/vnd.apple.mpegurl",
            url="https://cdn.test/list.m3u8",
        ),
    )
    sent: list[tuple[int, str]] = []
    handler.send_response = lambda status: sent.append((int(status), "status"))
    handler.send_header = lambda key, value: sent.append((0, f"{key}:{value}"))
    handler.end_headers = lambda: None
    crs.hls_proxy_response(handler, relay, "https://cdn.test/list.m3u8")
    assert b"proxied.ts" in handler.wfile.getvalue()
    assert (200, "status") in sent


def test_hls_proxy_streams_non_manifest_and_rejects_oversize(monkeypatch) -> None:
    handler = SimpleNamespace(headers={})
    relay = SimpleNamespace(is_allowed=lambda _url: True, remember=lambda _url: None)
    streamed: list[str] = []
    monkeypatch.setattr(
        crs,
        "_send_upstream_stream",
        lambda _handler, _response, **_kwargs: streamed.append("streamed"),
    )
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _Upstream(
            b"video", content_type="video/mp2t", url="https://cdn.test/segment.ts"
        ),
    )
    crs.hls_proxy_response(handler, relay, "https://cdn.test/segment.ts")
    assert streamed == ["streamed"]

    errors: list[int] = []
    monkeypatch.setattr(
        crs,
        "json_response",
        lambda _handler, _payload, status=200: errors.append(int(status)),
    )
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: _Upstream(
            b"#EXTM3U\n", content_type="application/vnd.apple.mpegurl"
        ),
    )
    monkeypatch.setattr(
        crs,
        "_read_limited_response",
        lambda *_args: (_ for _ in ()).throw(ValueError("too large")),
    )
    crs.hls_proxy_response(handler, relay, "https://cdn.test/list.m3u8")
    assert errors == [502]


def test_terminate_current_job_graceful_and_escalated(monkeypatch) -> None:
    class Graceful:
        def poll(self):
            return None

        def wait(self, timeout):
            assert timeout == 5
            return 0

    signals: list[int] = []
    graceful = Graceful()
    monkeypatch.setattr(crs, "_update_proc", graceful)
    monkeypatch.setattr(
        crs, "_signal_job_group", lambda _proc, sig: signals.append(sig)
    )
    crs._terminate_current_job()
    assert signals == [crs.signal.SIGINT]

    class Stubborn:
        def poll(self):
            return None

        def wait(self, timeout):
            raise subprocess.TimeoutExpired("job", timeout)

    stubborn = Stubborn()
    signals.clear()
    monkeypatch.setattr(crs, "_update_proc", stubborn)
    crs._terminate_current_job()
    assert signals == [crs.signal.SIGINT, crs.signal.SIGTERM, crs.signal.SIGKILL]


def test_terminate_current_job_contains_signal_failures(monkeypatch) -> None:
    class Stubborn:
        def poll(self):
            return None

        def wait(self, timeout):
            raise subprocess.TimeoutExpired("job", timeout)

    monkeypatch.setattr(crs, "_update_proc", Stubborn())
    monkeypatch.setattr(
        crs,
        "_signal_job_group",
        lambda *_args: (_ for _ in ()).throw(OSError("permission denied")),
    )
    crs._terminate_current_job()
    assert any("falhou" in line for line in crs._update_state["log"])


def test_remote_playlist_sync_handles_protocol_and_atomic_write(
    tmp_path: Path, monkeypatch
) -> None:
    state: dict[str, str] = {}
    monkeypatch.setattr(crs, "_remote_playlist_settings", lambda: ("", 5))
    assert crs._sync_remote_playlist_once(state) == "disabled"

    url = "https://droplet.test/playlists/functional.m3u"
    monkeypatch.setattr(crs, "_remote_playlist_settings", lambda: (url, 5))
    for code, expected in ((304, "not-modified"), (503, "HTTP 503")):
        monkeypatch.setattr(
            crs,
            "urlopen",
            lambda *_args, current=code, **_kwargs: (_ for _ in ()).throw(
                HTTPError(url, current, "status", {}, None)
            ),
        )
        assert crs._sync_remote_playlist_once(state) == expected

    monkeypatch.setattr(crs, "REMOTE_PLAYLIST_RETRY_DELAY", 0)
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(URLError("offline")),
    )
    assert crs._sync_remote_playlist_once(state).startswith("falha de rede:")

    monkeypatch.setattr(crs, "REMOTE_PLAYLIST_MAX_BYTES", 8)
    monkeypatch.setattr(crs, "urlopen", lambda *_args, **_kwargs: _Upstream(b"x" * 9))
    assert "excede" in crs._sync_remote_playlist_once(state)
    monkeypatch.setattr(crs, "urlopen", lambda *_args, **_kwargs: _Upstream(b"not-m3u"))
    assert "não é M3U" in crs._sync_remote_playlist_once(state)

    current = tmp_path / "current"
    current.mkdir()
    monkeypatch.setattr(crs, "CURRENT_DIR", current)
    response = _Upstream(b"#EXTM3U\n")
    response.headers["ETag"] = '"v2"'
    response.headers["Last-Modified"] = "today"
    monkeypatch.setattr(crs, "urlopen", lambda *_args, **_kwargs: response)
    assert crs._sync_remote_playlist_once(state).startswith("atualizado (8 bytes)")
    assert current.joinpath("functional.m3u").read_bytes() == b"#EXTM3U\n"
    assert state == {"etag": '"v2"', "last_modified": "today"}


def test_remote_playlist_sync_preserves_current_on_write_failure(
    tmp_path: Path, monkeypatch
) -> None:
    current = tmp_path / "current"
    current.mkdir()
    monkeypatch.setattr(crs, "CURRENT_DIR", current)
    monkeypatch.setattr(
        crs,
        "_remote_playlist_settings",
        lambda: ("https://droplet.test/playlists/functional.m3u", 5),
    )
    monkeypatch.setattr(
        crs, "urlopen", lambda *_args, **_kwargs: _Upstream(b"#EXTM3U\n")
    )
    original_replace = Path.replace

    def fail_tmp(self, target):
        if self.name.endswith(".tmp"):
            raise OSError("read-only")
        return original_replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_tmp)
    assert crs._sync_remote_playlist_once({}) == "falha ao gravar: read-only"
    assert not current.joinpath("functional.m3u").exists()


def test_mutation_requires_local_origin_and_control_token(monkeypatch) -> None:
    responses: list[tuple[dict, int]] = []
    monkeypatch.setattr(
        crs,
        "json_response",
        lambda _handler, payload, status=200: responses.append((payload, int(status))),
    )
    path = next(iter(crs._MUTATING_PATHS))

    assert crs._authorized_mutation(SimpleNamespace(headers={}), "/api/state") is True

    foreign = SimpleNamespace(headers={"Origin": "https://evil.test"})
    assert crs._authorized_mutation(foreign, path) is False
    assert responses[-1][1] == 403
    assert responses[-1][0]["error"] == "origin nao autorizado"

    no_token = SimpleNamespace(headers={"Origin": "http://127.0.0.1:8472"})
    assert crs._authorized_mutation(no_token, path) is False
    assert responses[-1][1] == 401

    with_token = SimpleNamespace(
        headers={
            "Origin": "http://127.0.0.1:8472",
            crs.CONTROL_TOKEN_HEADER: crs.CONTROL_TOKEN,
        }
    )
    assert crs._authorized_mutation(with_token, path) is True


def test_catalog_read_fails_closed_when_auth_is_misconfigured(monkeypatch) -> None:
    responses: list[tuple[dict, int]] = []
    monkeypatch.setattr(
        crs,
        "json_response",
        lambda _handler, payload, status=200: responses.append((payload, int(status))),
    )
    handler = SimpleNamespace(headers={})

    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ())
    assert crs._authorized_catalog_read(handler, "/api/catalog-snapshot") is False
    assert responses[-1][1] == 503

    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "local-open")
    assert crs._authorized_catalog_read(handler, "/api/catalog-snapshot") is True
    assert crs._authorized_catalog_read(handler, "/api/state") is True


def test_remote_status_url_is_derived_from_the_private_playlist(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(
        crs,
        "_remote_playlist_settings",
        lambda: ("https://host.test/base/playlists/functional.m3u?token=abc", 30),
    )
    assert (
        crs._remote_status_url()
        == "https://host.test/base/dashboard/pipeline-status.json"
    )

    monkeypatch.setattr(
        crs, "_remote_playlist_settings", lambda: ("https://host.test/outra.m3u", 30)
    )
    assert crs._remote_status_url() == ""

    monkeypatch.setattr(crs, "_remote_playlist_settings", lambda: ("", 30))
    assert crs._remote_status_url() == ""

    (tmp_path / "gui_settings.json").write_text(
        '{"remote_playlist": {"status_url": "https://host.test/status.json"}}',
        encoding="utf-8",
    )
    assert crs._remote_status_url() == "https://host.test/status.json"


def test_remote_status_payload_reports_upstream_failures(monkeypatch) -> None:
    monkeypatch.setattr(crs, "_remote_status_url", lambda: "")
    unconfigured = crs._remote_status_payload()
    assert unconfigured["configured"] is False

    monkeypatch.setattr(crs, "_remote_status_url", lambda: "https://host.test/s.json")
    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_a, **_k: (_ for _ in ()).throw(
            HTTPError("https://host.test/s.json", 503, "down", {}, None)
        ),
    )
    http_failure = crs._remote_status_payload()
    assert http_failure["ok"] is False
    assert "HTTP 503" in str(http_failure["error"])

    monkeypatch.setattr(
        crs,
        "urlopen",
        lambda *_a, **_k: (_ for _ in ()).throw(URLError("offline")),
    )
    network_failure = crs._remote_status_payload()
    assert network_failure["ok"] is False
    assert network_failure["configured"] is True


def test_json_bytes_response_honours_if_none_match_and_gzip() -> None:
    sent: list[tuple[str, object]] = []
    handler = SimpleNamespace(
        headers={"If-None-Match": '"v1"'},
        wfile=BytesIO(),
        send_response=lambda status: sent.append(("status", int(status))),
        send_header=lambda key, value: sent.append((key, value)),
        end_headers=lambda: None,
    )

    crs.json_bytes_response(handler, b'{"ok":true}', etag='"v1"')
    assert ("status", 304) in sent
    assert handler.wfile.getvalue() == b""

    sent.clear()
    handler.headers = {"If-None-Match": '"outro"', "Accept-Encoding": "gzip, deflate"}
    crs.json_bytes_response(handler, b'{"ok":true}', etag='"v1"')
    assert ("status", 200) in sent
    assert ("Content-Encoding", "gzip") in sent
    assert handler.wfile.getvalue().startswith(b"\x1f\x8b")


def test_binary_response_swallows_client_disconnects() -> None:
    class Broken(BytesIO):
        def write(self, _data):  # type: ignore[override]
            raise BrokenPipeError("cliente desistiu do segmento")

    handler = SimpleNamespace(
        headers={},
        wfile=Broken(),
        send_response=lambda _status: None,
        send_header=lambda _key, _value: None,
        end_headers=lambda: None,
    )

    crs._write_binary_response(handler, b"segmento", content_type="video/mp2t")


def test_pipeline_job_reports_spawn_failures_without_leaking_state(monkeypatch):
    monkeypatch.setattr(
        crs.subprocess,
        "Popen",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("binário ausente")),
    )
    crs._update_state["running"] = False
    crs._server_shutting_down.clear()

    ok, message, job_id = crs._start_pipeline_cmd(["streamworks", "daily"], "daily")

    assert ok is False
    assert job_id is None
    assert "binário ausente" in message
    assert crs._update_state["running"] is False
    assert crs._update_state["exitcode"] == -1


def test_logo_proxy_serves_cache_without_dns_lookup(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(crs, "LOGO_CACHE_DIR", tmp_path)
    monkeypatch.setattr(crs, "_log_http_event", lambda *_args, **_kwargs: None)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x00IEND\xaeB`\x82"
    url = "https://public.test/logo.png"
    crs._write_logo_proxy_cache(url, png, "image/png")
    monkeypatch.setattr(
        crs,
        "_is_private_network_host",
        lambda _host: (_ for _ in ()).throw(AssertionError("DNS no cache hit")),
    )
    sent: list[tuple[bytes, str]] = []
    monkeypatch.setattr(
        crs,
        "_write_binary_response",
        lambda _handler, data, *, content_type, cache_control: sent.append(
            (data, content_type)
        ),
    )
    store = SimpleNamespace(logo_allowed=lambda _url: True)
    crs._logo_proxy_response(SimpleNamespace(), store, url)
    assert sent == [(png, "image/png")]
