"""Ramos restantes do control_room_server: rotas HTTP, cache de logo e jobs."""

from __future__ import annotations

import json
import socket
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError

import pytest

import control_room_server as crs
from test_control_room_http_endpoints import (
    _get,
    _post,
    _vod_server,
    server_for,
)

# --- Rotas HTTP --------------------------------------------------------------------


def test_run_history_clamps_limit_and_tolerates_garbage(monkeypatch) -> None:
    seen: list[int] = []
    monkeypatch.setattr(
        crs, "full_run_history", lambda limit: seen.append(limit) or [{"id": "r"}]
    )
    with server_for() as port:
        status, body = _get(port, "/api/run-history?limit=500")
        _get(port, "/api/run-history?limit=abc")
        _get(port, "/api/run-history?limit=0")
    assert status == HTTPStatus.OK
    assert json.loads(body) == {
        "ok": True,
        "runs": [{"id": "r"}],
        "can_activate": True,
        "activate_hint": None,
    }
    assert seen == [100, 30, 1]


def test_run_history_activation_requires_run_id_and_maps_conflict(
    monkeypatch,
) -> None:
    calls: list[str] = []

    def activate(run_id: str) -> dict:
        calls.append(run_id)
        return {"ok": run_id == "bom", "run_id": run_id}

    monkeypatch.setattr(crs, "activate_full_run", activate)
    with server_for() as port:
        missing = _post(port, "/api/run-history/activate", {"run_id": "  "})
        ok = _post(port, "/api/run-history/activate", {"run_id": "bom"})
        conflict = _post(port, "/api/run-history/activate", {"run_id": "ruim"})
    assert missing[0] == 400
    assert json.loads(missing[1])["error"] == "run_id obrigatorio"
    assert ok[0] == 200
    assert conflict[0] == 409
    assert calls == ["bom", "ruim"]


def test_playlists_route_serves_payload(monkeypatch) -> None:
    monkeypatch.setattr(crs, "_playlists_payload", lambda _store: {"ok": True, "n": 2})
    with server_for() as port:
        status, body = _get(port, "/api/playlists")
    assert status == HTTPStatus.OK
    assert json.loads(body) == {"ok": True, "n": 2}


def test_stats_prefers_remote_payload(monkeypatch) -> None:
    monkeypatch.setattr(crs, "_remote_stats_payload", lambda: {"source": "remote"})
    monkeypatch.setattr(
        crs, "_stats_payload", lambda: pytest.fail("não deve ler o local")
    )
    with server_for() as port:
        status, body = _get(port, "/api/stats")
    assert status == HTTPStatus.OK
    assert json.loads(body) == {"source": "remote"}


def test_vod_series_pagination_and_episode_route_edges(
    monkeypatch, tmp_path: Path
) -> None:
    _vod_server(monkeypatch, tmp_path)
    with server_for() as port:
        series_status, series_body = _get(port, "/api/vod/series?limit=x&offset=y")
        series_id = json.loads(series_body)["items"][0]["id"]
        bad_season = _get(port, f"/api/vod/series/{series_id}/episodes?season=um")
        nested = _get(port, f"/api/vod/series/{series_id}/extra/episodes")
    assert series_status == HTTPStatus.OK
    assert json.loads(series_body)["total"] == 1
    # Temporada inválida vira "todas as temporadas" em vez de erro.
    assert bad_season[0] == HTTPStatus.OK
    assert json.loads(bad_season[1])["series"]["id"] == series_id
    assert nested[0] == HTTPStatus.NOT_FOUND
    assert json.loads(nested[1]) == {"ok": False, "error": "série inválida"}


# --- ChannelStore.refresh --------------------------------------------------------


def test_channel_store_refresh_dedupes_absorbs_and_filters(
    monkeypatch, tmp_path: Path
) -> None:
    from test_channel_store_behavior import _entry

    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n", encoding="utf-8")
    borrowed = "https://upload.example/Caz%C3%A9TV_logo.png"
    entries = [
        # Mesmo stream duas vezes: o id se repete e entra uma vez só.
        _entry("SporTV A", "https://a.test/1", group="Esportes"),
        _entry("SporTV A", "https://a.test/1", group="Esportes"),
        # Título repetido: a primeira variante já tem logo e é mantida.
        _entry("SporTV B", "https://b.test/1", logo="https://l.test/b.png"),
        _entry("SporTV B", "https://b.test/2"),
        # Override de gênero leva a uma prateleira sem profile próprio.
        _entry("Universal Premiere", "https://u.test/1"),
        _entry("Universal Premiere", "https://u.test/1"),
        _entry("Universal Premiere", "https://u.test/2"),
        # Logo de outra marca é descartada.
        _entry("Copinha Ao Vivo", "https://c.test/1", logo=borrowed),
        # Sem categoria e com título repetido: "todos" fica com um card.
        _entry("BR: Canal Z", "https://z.test/1"),
        _entry("BR: Canal Z", "https://z.test/2"),
        _entry("Canal Sem Pais", "https://n.test/1"),
    ]
    profiles = [
        {"slug": "brasil-esportes", "include": ["sportv"], "max_entries": 10},
        # O perfil de notícias também casa SporTV A, mas a família do registro
        # (src/channel_families.json) o tira de outra prateleira temática.
        {"slug": "brasil-noticias", "include": ["sportv a"]},
    ]
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_get_profiles_mtime", lambda: 1.0)
    monkeypatch.setattr(store, "_load_profiles", lambda: profiles)
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_args: {})
    monkeypatch.setattr(crs, "parse_playlist_file", lambda _path: iter(entries))

    sports = store.get_channels("esportes", limit=50)
    titles = [channel["title"] for channel in sports["channels"]]
    assert titles.count("SporTV A") == 1
    assert titles.count("SporTV B") == 1
    kept_b = next(ch for ch in sports["channels"] if ch["title"] == "SporTV B")
    assert kept_b["logo"] == "https://l.test/b.png"

    films = store.get_channels("filmes-series", limit=50)
    assert [ch["title"] for ch in films["channels"]] == ["Universal Premiere"]
    assert films["channels"][0]["group"] == "Filmes"

    assert store.get_channels("noticias", limit=50)["channels"] == []
    featured = store.get_channels("destaque", limit=50)["channels"]
    assert [ch["title"] for ch in featured].count("SporTV B") == 1

    everything = store.get_channels("todos", limit=50)["channels"]
    assert [ch["title"] for ch in everything].count("BR: Canal Z") == 1
    copinha = next(ch for ch in everything if ch["title"].startswith("Copinha"))
    assert copinha["logo"] == ""
    canal_z = next(ch for ch in everything if ch["title"] == "BR: Canal Z")
    assert canal_z["catalog"]["country"] == "BR"

    unknown = store.get_channel_groups(country="__unknown__", limit=50)
    assert all(not group.get("country") for group in unknown["groups"])
    assert any(group["display_name"] == "Canal Sem Pais" for group in unknown["groups"])


# --- Proxy e cache de logos --------------------------------------------------------


def test_logo_cache_rejects_expired_foreign_and_truncated_entries(
    monkeypatch, tmp_path: Path
) -> None:
    import os

    monkeypatch.setattr(crs, "LOGO_CACHE_DIR", tmp_path)
    png = b"\x89PNG\r\n\x1a\n...\x00\x00\x00\x00IEND\xaeB`\x82"

    url = "https://l.test/a.png"
    crs._write_logo_proxy_cache(url, png, "image/png")
    assert crs._read_logo_proxy_cache(url) == (png, "image/png")

    # Vencido pelo TTL: ignora sem apagar.
    monkeypatch.setattr(crs, "LOGO_CACHE_TTL", 10)
    body, meta = crs._logo_cache_paths(url)
    os.utime(body, (0, 0))
    assert crs._read_logo_proxy_cache(url) is None
    assert body.exists()
    monkeypatch.setattr(crs, "LOGO_CACHE_TTL", -1)

    # Metadado que não descreve uma imagem: ignora.
    meta.write_text('{"content_type": "text/html", "bytes": 3}', encoding="utf-8")
    assert crs._read_logo_proxy_cache(url) is None

    # Corpo truncado (sem IEND): os dois arquivos saem do cache.
    truncated = png[:12]
    meta.write_text(
        json.dumps({"content_type": "image/png", "bytes": len(truncated)}),
        encoding="utf-8",
    )
    body.write_bytes(truncated)
    assert crs._read_logo_proxy_cache(url) is None
    assert not body.exists() and not meta.exists()


def test_logo_cache_write_failure_is_silent(monkeypatch, tmp_path: Path) -> None:
    blocker = tmp_path / "arquivo"
    blocker.write_text("não é diretório", encoding="utf-8")
    monkeypatch.setattr(crs, "LOGO_CACHE_DIR", blocker / "cache")
    crs._write_logo_proxy_cache("https://l.test/a.png", b"x", "image/png")
    assert blocker.read_text(encoding="utf-8") == "não é diretório"


@pytest.mark.parametrize(
    ("body", "headers"),
    [
        # Content-Length maior que o corpo recebido.
        (
            b"\x89PNG\r\n\x1a\n...\x00\x00\x00\x00IEND\xaeB`\x82",
            {"Content-Length": "99"},
        ),
        # Tamanho certo, mas PNG sem IEND.
        (b"\x89PNG\r\n\x1a\nabc", {}),
    ],
)
def test_logo_proxy_refuses_incomplete_upstream_images(
    monkeypatch, tmp_path: Path, body: bytes, headers: dict
) -> None:
    from types import SimpleNamespace

    from test_control_room_boundaries import _Upstream

    monkeypatch.setattr(crs, "LOGO_CACHE_DIR", tmp_path)
    errors: list[tuple[int, str]] = []
    monkeypatch.setattr(crs, "_log_http_event", lambda *_a, **_k: None)
    monkeypatch.setattr(crs, "_is_private_network_host", lambda _host: False)
    monkeypatch.setattr(
        crs,
        "_safe_send_error",
        lambda _h, status, message: errors.append((int(status), message)),
    )

    def upstream(*_args, **_kwargs):
        response = _Upstream(body, content_type="image/png")
        response.headers.update(headers)
        return response

    monkeypatch.setattr(crs, "urlopen", upstream)
    store = SimpleNamespace(logo_allowed=lambda _url: True)
    crs._logo_proxy_response(SimpleNamespace(), store, "https://public.test/l.png")
    assert errors == [(502, "logo upstream incompleta")]
    assert list(tmp_path.iterdir()) == []


def test_safe_send_error_swallows_client_disconnect() -> None:
    class Gone:
        def send_error(self, *_args) -> None:
            raise BrokenPipeError

    crs._safe_send_error(Gone(), HTTPStatus.NOT_FOUND, "x")


# --- Utilitários de resposta e log --------------------------------------------------


def test_log_http_event_records_correlation_without_user_agent(
    monkeypatch, capsys
) -> None:
    from types import SimpleNamespace

    monkeypatch.setenv("IPTV_LOG_REQUESTS", "1")

    handler = SimpleNamespace(
        headers={"X-Streamworks-Correlation-ID": "abc-123", "Host": "h"},
        path="/api/x?y=1",
        client_address=("127.0.0.1", 1),
    )
    crs._log_http_event(handler, "teste", status=200)
    line = capsys.readouterr().err.strip()
    payload = json.loads(line.removeprefix("[http] "))
    assert payload["correlation_id"] == "abc-123"
    assert "user_agent" not in payload
    assert "xff" not in payload


def test_compact_catalog_ignores_non_dict() -> None:
    assert crs._compact_catalog(None) is None
    assert crs._compact_catalog(["x"]) is None


# --- Relay HTTP/HLS ---------------------------------------------------------------


class _Sink:
    """Handler mínimo que registra status, cabeçalhos e corpo enviados."""

    def __init__(self, headers: dict | None = None, *, end_error=None) -> None:
        self.headers = headers or {}
        self.status: int | None = None
        self.sent: list[tuple[str, str]] = []
        self.body = bytearray()
        self._end_error = end_error

    def send_response(self, code, *_args) -> None:
        self.status = int(code)

    def send_header(self, key, value) -> None:
        self.sent.append((key, value))

    def end_headers(self) -> None:
        if self._end_error is not None:
            raise self._end_error

    @property
    def wfile(self):
        return self

    def write(self, data) -> None:
        self.body.extend(data)

    def flush(self) -> None:
        return None


def test_json_response_not_modified_survives_disconnect_on_headers() -> None:
    sink = _Sink({"If-None-Match": '"v1"'}, end_error=ConnectionResetError())
    crs.json_response(sink, {"ok": True}, etag='"v1"', cache_control="no-cache")
    assert sink.status == HTTPStatus.NOT_MODIFIED
    assert ("Cache-Control", "no-cache") in sink.sent
    assert bytes(sink.body) == b""


def test_upstream_read_error_without_reopen_propagates() -> None:
    from types import SimpleNamespace

    def broken(_size):
        raise OSError("reset pelo upstream")

    upstream = SimpleNamespace(headers={}, read=broken)
    with pytest.raises(OSError, match="reset"):
        crs._send_upstream_stream(
            _Sink(),
            upstream,
            status=HTTPStatus.OK,
            content_type="video/mp2t",
            content_range=None,
            accept_ranges=None,
        )


def test_live_ts_stops_when_reconnection_is_not_continuous(monkeypatch) -> None:
    closed: list[str] = []

    class Headers(dict):
        def get_content_type(self) -> str:
            return self.get("Content-Type", "")

    class Response:
        def __init__(self, name: str, headers: dict, chunks: list[bytes]) -> None:
            self.name = name
            self.status = 200
            self.headers = Headers(headers)
            self._chunks = list(chunks)

        def read(self, _size):
            if self._chunks:
                return self._chunks.pop(0)
            raise TimeoutError("fim do ao vivo")

        def close(self) -> None:
            closed.append(self.name)

    packet = b"\x47" + b"\x00" * 187
    first = Response("primeira", {"Content-Type": "video/mp2t"}, [packet * 3])
    # A reconexão voltou como arquivo com tamanho: não é mais o mesmo ao vivo.
    second = Response(
        "segunda", {"Content-Type": "video/mp2t", "Content-Length": "10"}, []
    )
    monkeypatch.setattr(crs.time, "sleep", lambda _s: None)
    sink = _Sink()
    crs._send_upstream_stream(
        sink,
        first,
        status=HTTPStatus.OK,
        content_type="video/mp2t",
        content_range=None,
        accept_ranges=None,
        reopen=lambda: second,
    )
    assert bytes(sink.body) == packet * 3
    # A primeira é fechada pelo laço; a segunda, pelo ``finally``.
    assert closed == ["primeira", "segunda"]


def test_probe_without_curl_reports_the_urllib_error() -> None:
    from test_control_room_transcode import Handler, Relay, Runtime

    runtime = Runtime(responses=[URLError(ConnectionRefusedError())])
    handler, relay = Handler(), Relay()
    crs.stream_probe_response(handler, relay, "https://stream.test", runtime=runtime)
    payload = json.loads(handler.wfile.getvalue())
    # Sem curl não há fallback: o erro do urllib é o veredito.
    assert payload["ok"] is False
    assert payload["errorCode"] == "refused"
    assert runtime.commands == []
    assert relay.remembered == []


def test_probe_curl_output_without_status_code_keeps_the_urllib_error() -> None:
    from test_control_room_transcode import Handler, Relay, Runtime

    runtime = Runtime(
        binaries={"curl": "/bin/curl"},
        responses=[URLError(socket.gaierror("dns"))],
        runs=[SimpleNamespace(stdout="curl: (6) resolve\n")],
    )
    handler, relay = Handler(), Relay()
    crs.stream_probe_response(handler, relay, "https://stream.test", runtime=runtime)
    payload = json.loads(handler.wfile.getvalue())
    assert payload["ok"] is False
    assert payload["errorCode"] == "dns"
    assert len(runtime.commands) == 1
    assert relay.remembered == []


def test_main_without_open_returns_after_serve_and_wires_signals(
    monkeypatch, tmp_path
) -> None:
    events: list[str] = []
    on: list = []
    handlers: dict[int, object] = {}

    class Server:
        def __init__(self, _address, _handler) -> None:
            pass

        def serve_forever(self) -> None:
            # Encerramento limpo (``shutdown()``), sem KeyboardInterrupt.
            events.append("serve")

        def server_close(self) -> None:
            events.append("close")

    monkeypatch.setattr(crs.sys, "argv", ["control_room_server.py"])
    monkeypatch.setattr(crs, "ensure_dashboard", lambda: None)
    monkeypatch.setattr(crs, "_ensure_active_snapshot", lambda: "ok")
    monkeypatch.setattr(crs, "MpvController", lambda _socket: object())
    relay = crs.HlsRelay()
    monkeypatch.setattr(relay, "refresh", lambda: None)
    monkeypatch.setattr(crs, "HlsRelay", lambda: relay)
    vod = SimpleNamespace(
        has_url={"https://tv.test/movie"}.__contains__, warm=lambda: None
    )
    index = SimpleNamespace(has_url={"https://tv.test/index"}.__contains__)
    monkeypatch.setattr(crs, "_vod_catalog", lambda **kw: vod)
    monkeypatch.setattr(crs, "_active_channel_index", lambda: index)
    monkeypatch.setattr(
        crs, "ChannelStore", lambda: type("S", (), {"refresh": lambda _s: None})()
    )
    monkeypatch.setattr(
        crs.threading,
        "Thread",
        lambda **_kwargs: type("T", (), {"start": lambda _s: None})(),
    )
    monkeypatch.setattr(crs.iptv_events, "prune", lambda: None)
    monkeypatch.setattr(crs.iptv_events, "emit", lambda *_a, **_k: None)
    monkeypatch.setattr(crs, "make_handler", lambda *_a: None)
    monkeypatch.setattr(crs, "ControlRoomHTTPServer", Server)
    monkeypatch.setattr(crs, "maybe_open", lambda _url: events.append("open"))
    monkeypatch.setattr(crs, "_terminate_current_job", lambda: events.append("term"))
    monkeypatch.setattr(
        crs.signal, "signal", lambda signum, handler: handlers.update({signum: handler})
    )
    # AUD-10: no host de publicação o alarme de frescor sobe junto.
    # O token que a interface gravou também conta.
    config = tmp_path / "config"
    monkeypatch.setattr(crs, "CONFIG_DIR", config)
    monkeypatch.setattr(crs, "BACKEND_MODE", "docker-local")
    monkeypatch.setenv("STREAMWORKS_BACKEND_MODE", "docker-local")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setattr(
        crs.freshness,
        "start_alert_loop",
        lambda root, stop, enabled: events.append("freshness") or on.append(enabled),
    )

    assert crs.main() == 0
    assert relay.catalog_lookup("https://tv.test/movie")
    assert relay.catalog_lookup("https://tv.test/index")
    assert not relay.catalog_lookup("https://tv.test/unknown")
    assert events == ["freshness", "serve", "term", "close"]
    assert not on[0]()
    secret = {"action": "set", "key": "TELEGRAM_BOT_TOKEN", "value": "sintetico"}
    assert crs.secret_store.change(config, secret)["ok"]
    assert on[0]()
    assert set(handlers) == {crs.signal.SIGINT, crs.signal.SIGTERM}

    # O handler instalado marca o desligamento antes de interromper o serve.
    crs._server_shutting_down.clear()
    with pytest.raises(KeyboardInterrupt):
        handlers[crs.signal.SIGTERM](crs.signal.SIGTERM, None)
    assert crs._server_shutting_down.is_set()
    crs._server_shutting_down.clear()


def test_module_bootstrap_adds_src_and_trusts_the_tailnet_host(monkeypatch) -> None:
    import runpy
    import sys

    src = str(crs.ROOT / "src")
    # O Hub sobe o servidor com ``python3 -I``: ``src/`` não está em sys.path.
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != src])
    monkeypatch.setenv("STREAMWORKS_TAILNET_HOSTNAME", " Host.Tailnet.ts.net ")
    namespace = runpy.run_path(crs.__file__, run_name="crs_bootstrap")
    assert sys.path[0] == src
    # Igualdade de conjuntos: o env acrescenta exatamente o host normalizado.
    added = namespace["_LOCAL_ORIGIN_HOSTS"] - crs._LOCAL_ORIGIN_HOSTS
    assert added == {"host.tailnet.ts.net"}

    # Como script, o guard ``__main__`` entrega o controle ao ``main()``.
    monkeypatch.setattr(sys, "argv", ["control_room_server.py", "--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(crs.__file__, run_name="__main__")

    assert exc.value.code == 0


def test_catalog_metadata_maps_urls_through_opaque_fingerprints(
    monkeypatch, tmp_path: Path
) -> None:
    from iptv_catalog import CatalogStore, PipelineRun
    from test_catalog_p1 import _entry as catalog_entry

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    run = PipelineRun.create([])
    known = "https://user:secret@example.test/live.m3u8?token=private"
    unknown = "https://example.test/fora-do-catalogo.m3u8"
    entry = catalog_entry(known, "Canal Seguro", **{"tvg-id": "canal.seguro"})
    with CatalogStore(tmp_path / "catalog.db") as store:
        store.upsert_run(run)
        store.record_entry(run, entry, 1)
        store.record_validation(run, entry, True, "ok", 12.0, False)

    metadata = crs.ChannelStore._catalog_metadata(run.run_id, [known, unknown])

    assert metadata[known]["validation_status"] == "ok"
    assert metadata[known]["channel_key"]
    # URL sem variante no catálogo recebe dict vazio, não some do mapa.
    assert metadata[unknown] == {}


def test_mpv_already_running_is_reused_without_spawning(monkeypatch) -> None:
    class NoBinaries:
        def find_binary(self, name):
            raise AssertionError(f"não deveria procurar {name}")

    controller = crs.MpvController(Path("/nao/existe.sock"), runtime=NoBinaries())
    monkeypatch.setattr(controller, "socket_alive", lambda: True)
    controller.ensure_started("https://stream.test/live.m3u8", "Canal")


def test_dashboard_built_by_another_thread_is_not_rebuilt(monkeypatch) -> None:
    class Dashboard:
        # Ausente na checagem rápida; outro request terminou o build antes de
        # este pegar o lock.
        def __init__(self) -> None:
            self.answers = iter([False, True])

        def is_file(self) -> bool:
            return next(self.answers)

    dashboard = Dashboard()
    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard)
    monkeypatch.setattr(
        crs, "render_dashboard", lambda _stats: pytest.fail("rebuild duplicado")
    )
    monkeypatch.setattr(crs, "build_stats", lambda: {})
    assert crs.ensure_dashboard() is dashboard


def test_relay_never_remembers_non_http_urls() -> None:
    relay = crs.HlsRelay()
    relay.remember("rtmp://stream.test/live")
    relay.remember("file:///etc/passwd")
    relay.remember("https://stream.test/live.m3u8")
    assert relay.dynamic_urls == {"https://stream.test/live.m3u8"}


def test_cors_headers_are_not_sent_to_foreign_origins() -> None:
    sink = _Sink({"Origin": "https://evil.example"})
    crs._send_cors_headers(sink)
    assert sink.sent == []


def _bare_handler(path: str = "/api/status"):
    """Instância do handler real sem socket: só o estado que os métodos leem."""
    import io

    cls = crs.make_handler(object(), crs.HlsRelay(), object())
    handler = cls.__new__(cls)
    handler.wfile = io.BytesIO()
    handler.request_version = "HTTP/1.1"
    handler.path = path
    handler.command = "GET"
    handler.requestline = f"GET {path} HTTP/1.1"
    handler.client_address = ("127.0.0.1", 50000)
    handler.headers = {}
    handler.close_connection = False
    return handler


def test_invalid_content_length_counts_as_zero_bytes() -> None:
    handler = _bare_handler()
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Length", "desconhecido")
    assert handler._has_length is True
    assert handler._bytes == 0


def test_response_without_length_closes_the_keep_alive_connection() -> None:
    handler = _bare_handler()
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", "text/plain")
    handler.end_headers()
    # Sem Content-Length, só o fim da conexão delimita o corpo.
    assert handler.close_connection is True
    assert b"Connection: close" in handler.wfile.getvalue()


def test_access_log_keeps_format_when_arguments_do_not_match(monkeypatch) -> None:
    logged: list[dict] = []
    monkeypatch.setattr(
        crs, "_log_http_event", lambda _handler, kind, **fields: logged.append(fields)
    )
    handler = _bare_handler()
    handler.log_message("%s %s %s", "só um")
    assert logged == [{"message": "%s %s %s"}]


@pytest.mark.parametrize(
    ("run", "status", "error"),
    [(None, 404, "catalog_v3_unavailable"), ("run-1", 503, "catalog_read_failed")],
)
def test_catalog_manifest_distinguishes_missing_run_and_read_error(
    tmp_path, monkeypatch, run, status, error
):
    monkeypatch.setattr(crs, "SNAPSHOTS_DIR", tmp_path)
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: run)
    )
    (tmp_path / "run-1/derived/catalog-v3/manifest.json").mkdir(parents=True)
    sink = _Sink()
    crs._serve_catalog_v3(sink, "/api/catalog-v3/manifest", "")
    assert sink.status == status
    assert json.loads(sink.body) == {"ok": False, "error": error}


def test_foreign_origin_cannot_manage_addons_with_control_header(monkeypatch):
    monkeypatch.setattr(crs, "_control_token", lambda: "test")
    handler = _bare_handler()
    handler.headers = {
        crs.CONTROL_TOKEN_HEADER: "test",
        "Origin": "https://external.invalid",
    }
    assert not crs._can_manage_addons(handler)
    handler.headers.pop("Origin")
    assert crs._can_manage_addons(handler)


def test_client_disconnect_during_addon_export_preserves_error_headers():
    sink = _Sink(end_error=BrokenPipeError())
    crs._serve_addon_export(sink, "/addon/", None, None)
    assert sink.status == 404 and ("Cache-Control", "no-store") in sink.sent
    assert not sink.body


def test_saving_identical_runtime_settings_does_not_duplicate_audit(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    payload = {"env": {"IPTV_PRESET_WORKERS": "48"}}
    for _ in range(2):
        assert crs._save_runtime("/api/runtime", payload)["ok"]
    (row,) = crs.config_entities.read_audit(crs.DATA_DIR)
    assert (row["id"], row["action"]) == ("IPTV_PRESET_WORKERS", "set")


def test_one_channel_matching_two_profiles_is_featured_once(tmp_path, monkeypatch):
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n#EXTINF:-1,Canal Misto\nhttps://tv.test/misto\n")
    profiles = [
        {"slug": slug, "include": ["misto"]}
        for slug in ("brasil-esportes", "brasil-noticias")
    ]
    store = crs.ChannelStore()
    monkeypatch.setattr(store, "_playlist_path", lambda: playlist)
    monkeypatch.setattr(store, "_load_profiles", lambda: profiles)
    monkeypatch.setattr(store, "_catalog_metadata", lambda *_: {})
    monkeypatch.setattr(store, "_published_run_id", lambda: None)
    for category in ("esportes", "noticias", "destaque"):
        assert [ch["title"] for ch in store.get_channels(category)["channels"]] == [
            "Canal Misto"
        ]
