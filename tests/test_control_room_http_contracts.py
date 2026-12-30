"""Contratos HTTP de leitura e mutação do Control Room em servidor real local."""

from __future__ import annotations

import http.client
import hashlib
import json
import re
import threading
import time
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

    def published_catalog_v2(self):
        return crs._catalog_v2_generation(self.snapshot) if self.snapshot else None

    def catalog_v2_chunk(self, run_id, chunk_id):
        generation = self.published_catalog_v2()
        if not generation or generation["run_id"] != run_id:
            return None
        return generation["chunks"].get(chunk_id)

    def get_category_brands(self, category):
        return {"category": category, "brands": [{"brand": "Canal", "count": 1}]}


class Mpv:
    def state(self):
        return {"running": False}

    def play(self, url, title, live=False):
        return {"running": True, "path": url, "title": title, "live": live}

    def stop(self):
        return {"running": False}


@contextmanager
def server_for(store=None, mpv=None):
    store = store or Store()
    server = crs.ControlRoomHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(mpv or Mpv(), crs.HlsRelay(), store)
    )
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield server.server_port, store
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def request(port, method, path, payload=None, *, token=False, bearer=None, raw=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Host": f"127.0.0.1:{port}"}
    if token:
        headers[crs.CONTROL_TOKEN_HEADER] = crs.CONTROL_TOKEN
    if bearer is not None:
        headers[crs.CATALOG_TOKEN_HEADER] = f"Bearer {bearer}"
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


def api_events_by_path(*expected: str, timeout: float = 3.0) -> dict[str, dict]:
    """Lê a trilha de eventos esperando os registros de `expected` aparecerem.

    O `ControlRoomHTTPServer` roda com `daemon_threads`, e o `_Threads.append`
    do `socketserver` descarta threads daemon: `server_close()` não espera o
    handler terminar. O evento `api` é emitido no `finally` de
    `handle_one_request`, ou seja, depois de a resposta já ter chegado ao
    cliente — ler o arquivo direto ao sair do servidor é uma corrida.
    """
    import iptv_events

    deadline = time.monotonic() + timeout
    while True:
        try:
            lines = iptv_events.event_file().read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        by_path = {
            record["path"]: record
            for record in (json.loads(line) for line in lines)
            if record["stage"] == "api"
        }
        if all(path in by_path for path in expected) or time.monotonic() > deadline:
            return by_path
        time.sleep(0.02)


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
        store.snapshot = {
            "contract": "streamworks_catalog_snapshot_v1",
            "run_id": "run-1",
            "snapshot": {
                "builtAt": 1,
                "sourceCount": 1,
                "channelCount": 1,
                "categories": [{"slug": "todos", "count": 1}],
                "groupsByCategory": {"todos": [{"key": "canal"}]},
                "brandsByCategory": {"todos": [{"brand": "Canal", "count": 1}]},
            },
        }
        assert payload(request(port, "GET", "/api/catalog-snapshot")[2])["ok"] is True
        status, headers, raw = request(port, "GET", "/api/catalog-v2/manifest")
        assert status == HTTPStatus.OK and headers["ETag"]
        manifest = payload(raw)
        descriptor = manifest["chunks"][0]
        status, _, raw = request(port, "GET", descriptor["path"])
        assert status == HTTPStatus.OK
        assert hashlib.sha256(raw).hexdigest() == descriptor["sha256"]
        assert payload(request(port, "GET", "/api/kodi/status")[2])["kodi"] == {
            "kodi_binary": ""
        }


def test_catalog_read_auth_fails_closed_and_supports_rotation(monkeypatch) -> None:
    monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
    monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("new-token", "old-token"))
    with server_for() as (port, store):
        store.snapshot = {
            "contract": "streamworks_catalog_snapshot_v1",
            "run_id": "r1",
            "snapshot": {"groupsByCategory": {}, "brandsByCategory": {}},
        }
        assert (
            request(port, "GET", "/api/catalog-snapshot")[0] == HTTPStatus.UNAUTHORIZED
        )
        assert (
            request(port, "GET", "/api/catalog-snapshot", bearer="bad")[0]
            == HTTPStatus.UNAUTHORIZED
        )
        assert (
            request(port, "GET", "/api/catalog-snapshot", bearer="new-token")[0]
            == HTTPStatus.OK
        )
        assert (
            request(port, "GET", "/api/catalog-snapshot", bearer="old-token")[0]
            == HTTPStatus.OK
        )
        # Rotação/revogação: remover o token antigo o invalida imediatamente.
        monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("new-token",))
        assert (
            request(port, "GET", "/api/catalog-snapshot", bearer="old-token")[0]
            == HTTPStatus.UNAUTHORIZED
        )


def test_catalog_v2_reconstructs_v1_and_detects_corruption() -> None:
    original_groups = [{"key": f"canal-{index}"} for index in range(501)]
    payload_v1 = {
        "contract": "streamworks_catalog_snapshot_v1",
        "run_id": "run-contract",
        "snapshot": {
            "builtAt": 123,
            "sourceCount": 2,
            "channelCount": 501,
            "categories": [{"slug": "todos", "count": 501}],
            "groupsByCategory": {"todos": original_groups},
            "brandsByCategory": {"todos": [{"brand": "Canal", "count": 501}]},
        },
    }
    generation = crs._catalog_v2_generation(payload_v1)
    manifest = generation["manifest"]
    assert len(manifest["chunks"]) == 3
    rebuilt = []
    for descriptor in manifest["chunks"]:
        raw = generation["chunks"][descriptor["id"]]
        assert len(raw) == descriptor["bytes"]
        assert hashlib.sha256(raw).hexdigest() == descriptor["sha256"]
        rebuilt.extend(json.loads(raw)["groups"])
    assert rebuilt == original_groups

    corrupted = bytearray(generation["chunks"][manifest["chunks"][0]["id"]])
    corrupted[-2] ^= 1
    assert hashlib.sha256(corrupted).hexdigest() != manifest["chunks"][0]["sha256"]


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
        def responder(handler, *_args, **_kwargs):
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
        # Só o booleano liga o laço do ao vivo; texto vindo do cliente não.
        for sent, expected in ((None, False), ("true", False), (True, True)):
            body = {"url": "https://stream.test", "title": "Canal", "live": sent}
            reply = request(port, "POST", "/api/play", body, token=True)[2]
            assert payload(reply)["mpv"]["live"] is expected
        for bad in ("--script=/tmp/x.lua", "/etc/passwd", "file:///etc/passwd"):
            status, _, data = request(
                port, "POST", "/api/play", {"url": bad}, token=True
            )
            assert status == 400 and "esquemas aceitos" in payload(data)["error"]
        assert (
            payload(request(port, "POST", "/api/stop", {}, token=True)[2])["ok"] is True
        )
        assert (
            request(port, "POST", "/api/unknown", {}, token=True)[0]
            == HTTPStatus.NOT_FOUND
        )

    class BrokenMpv(Mpv):
        def play(self, _url, _title, live=False):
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
    monkeypatch.setenv("STREAMWORKS_KODI_BUILD_ROOT", "/srv/kodi-build")
    with server_for() as (port, _store):
        kodi = payload(request(port, "POST", "/api/kodi/setup", {}, token=True)[2])
        assert kodi["ok"] is False and "não foi encontrado" in kodi["message"]
        addon = payload(
            request(port, "POST", "/api/kodi/install-addon", {}, token=True)[2]
        )
        assert addon["ok"] is True
        assert addon["details"]["source"] == "/srv/kodi-build/pvr.iptvsimple"
        streams = payload(
            request(port, "POST", "/api/kodi/install-inputstreams", {}, token=True)[2]
        )
        assert streams["ok"] is True
        assert streams["details"]["source"] == "/srv/kodi-build"
        for path, field in (
            ("/api/kodi/setup", "list_path"),
            ("/api/kodi/install-addon", "source"),
            ("/api/kodi/install-inputstreams", "source_root"),
        ):
            status, _headers, data = request(
                port, "POST", path, {field: "/tmp/qualquer"}, token=True
            )
            assert status == 400
            assert field in payload(data)["error"]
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


def test_snapshot_budget_blocks_before_the_android_ceiling() -> None:
    """M3-SIZE-BUDGET: o cliente recusa acima de 64 MiB.

    Sem medir do lado produtor, o catálogo cresce até o dia em que todos os
    dispositivos param de sincronizar de uma vez — e o run que estourou já foi
    publicado. O gate reprova antes, com margem para reagir.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_snapshot_budget",
        Path(__file__).resolve().parents[1] / "tools/check_snapshot_budget.py",
    )
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)

    warn = crs.SNAPSHOT_BUDGET_WARN_BYTES
    block = crs.SNAPSHOT_BUDGET_BLOCK_BYTES
    assert warn < block < crs.SNAPSHOT_CLIENT_MAX_BYTES

    assert gate.classify(warn - 1, warn, block) == "ok"
    assert gate.classify(warn, warn, block) == "warning"
    assert gate.classify(block, warn, block) == "over_budget"

    # Fixture grande: o tamanho medido é o do payload serializado como o
    # servidor o entrega, não o do dicionário em memória.
    payload = {"groups": [{"name": "canal", "url": "https://h.test/x.ts"}] * 20_000}
    measured = gate.measure(payload)
    assert measured > 500_000
    assert measured == len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    # Acentos contam como os bytes UTF-8 reais, não como caracteres.
    assert gate.measure({"k": "ç"}) > gate.measure({"k": "c"})


def test_snapshot_budget_verdict_uses_ptbr_numbers(monkeypatch, capsys) -> None:
    """AUD-47: o veredito chegava ao Telegram como "62.3 MiB · 135783 canais"."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_snapshot_budget",
        Path(__file__).resolve().parents[1] / "tools/check_snapshot_budget.py",
    )
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)

    class FakeStore:
        def catalog_snapshot_budget(self) -> dict:
            return {
                "available": True,
                "bytes": int(62.3 * 1024 * 1024),
                "run_id": "run-x",
                "channels": 135783,
            }

    monkeypatch.setattr(crs, "ChannelStore", FakeStore)

    assert gate.main([]) == 1
    verdict = capsys.readouterr().err
    assert "62,3 MiB · run run-x · 135.783 canais" in verdict
    assert "aviso 48 MiB, bloqueio 56 MiB, cliente 64 MiB" in verdict
    assert "62.3" not in verdict
    assert "135783" not in verdict


def _kotlin_data_class_fields(source: str, name: str) -> set[str]:
    """Campos declarados num `data class` do cliente Android.

    Balanceia parênteses porque os defaults trazem chamadas (`emptyList()`).
    """
    start = source.index(f"data class {name}(") + len(f"data class {name}")
    depth = 0
    for offset, char in enumerate(source[start:], start=start):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                body = source[start : offset + 1]
                break
    else:  # pragma: no cover - declaração malformada
        raise AssertionError(f"data class {name} sem fechamento")
    return set(re.findall(r"^\s*val\s+(\w+)\s*:", body, flags=re.MULTILINE))


def test_snapshot_variant_preserves_playback_headers() -> None:
    variant = {
        "id": "one",
        "url": "https://media/stream",
        "headers": {"Referer": "https://media/"},
        "discarded": "not-for-client",
    }
    assert crs._snapshot_variant(variant) == {
        "id": "one",
        "url": "https://media/stream",
        "headers": {"Referer": "https://media/"},
    }


def test_snapshot_allowlist_matches_the_android_model() -> None:
    """M3-SIZE-BUDGET: o servidor poda tudo que o cliente não declara.

    Se alguém acrescentar um campo em Models.kt sem acrescentá-lo à allowlist,
    o campo é silenciosamente removido do snapshot e o app fica com o valor
    default — falha muda e difícil de rastrear no dispositivo.
    """
    models = (
        Path(__file__).resolve().parents[1]
        / "apps/android/app/src/main/java/com/streamworks/android/catalog/Models.kt"
    ).read_text(encoding="utf-8")

    group_fields = _kotlin_data_class_fields(models, "ChannelGroup")
    variant_fields = _kotlin_data_class_fields(models, "ChannelVariant")

    assert group_fields, "não foi possível ler ChannelGroup do cliente"
    assert variant_fields, "não foi possível ler ChannelVariant do cliente"
    assert group_fields == set(crs.SNAPSHOT_GROUP_FIELDS), (
        "allowlist do snapshot divergiu de ChannelGroup: "
        f"só no cliente={group_fields - set(crs.SNAPSHOT_GROUP_FIELDS)}, "
        f"só no servidor={set(crs.SNAPSHOT_GROUP_FIELDS) - group_fields}"
    )
    assert variant_fields == set(crs.SNAPSHOT_VARIANT_FIELDS), (
        "allowlist do snapshot divergiu de ChannelVariant: "
        f"só no cliente={variant_fields - set(crs.SNAPSHOT_VARIANT_FIELDS)}, "
        f"só no servidor={set(crs.SNAPSHOT_VARIANT_FIELDS) - variant_fields}"
    )


def test_snapshot_group_drops_fields_the_client_never_reads() -> None:
    """`logo_candidates` e `catalog` somavam ~30 MiB de um snapshot de 62 MiB."""
    group = {
        "key": "k",
        "display_name": "Canal",
        "brand": "Canal",
        "logo": "https://h.test/a.png",
        "logo_candidates": ["https://h.test/b.png"] * 20,
        "catalog": {"extinf": "#EXTINF:-1 ...", "attrs": {"x": "y"}},
        "genre": "news",
        "group_raw": "BR | NEWS",
        "_internal": "nunca sai",
        "variant_count": 1,
        "primary": {"id": "1", "url": "https://h.test/x.ts", "catalog": {"a": 1}},
        "variants": [
            {"id": "1", "url": "https://h.test/x.ts", "logo_candidates": ["a", "b"]}
        ],
    }

    pruned = crs._snapshot_group(group)

    assert set(pruned) <= set(crs.SNAPSHOT_GROUP_FIELDS)
    for dropped in ("logo_candidates", "catalog", "genre", "group_raw", "_internal"):
        assert dropped not in pruned
    assert "catalog" not in pruned["primary"]
    assert "logo_candidates" not in pruned["variants"][0]
    # O que o cliente lê continua intacto.
    assert pruned["logo"] == "https://h.test/a.png"
    assert pruned["variants"][0]["url"] == "https://h.test/x.ts"


def test_snapshot_budget_matches_the_http_payload_bytes(monkeypatch) -> None:
    """O orçamento deve medir o corpo que `/api/catalog-snapshot` realmente envia."""
    snapshot = {
        "contract": "streamworks_catalog_snapshot_v1",
        "run_id": "run-budget",
        "snapshot": {
            "builtAt": 1,
            "sourceCount": 1,
            "channelCount": 1,
            "categories": [{"slug": "news", "title": "News", "count": 1}],
            "groupsByCategory": {},
            "brandsByCategory": {},
        },
    }
    monkeypatch.setattr(
        crs.ChannelStore, "published_catalog_snapshot", lambda _self: snapshot
    )

    store = crs.ChannelStore()
    with server_for(store=store) as (port, _):
        status, headers, body = request(port, "GET", "/api/catalog-snapshot")
        budget = payload(request(port, "GET", "/api/catalog-snapshot-budget")[2])

    assert status == HTTPStatus.OK
    assert int(headers["Content-Length"]) == len(body)
    assert budget["bytes"] == len(body)


def test_event_trail_records_every_api_request(monkeypatch, tmp_path) -> None:
    """Cada chamada de API entra na trilha com status, bytes e correlação.

    É o insumo do `streamworks diagnostics-report`: sem isto o relatório não
    consegue separar "backend não subiu" de "backend respondeu 500".
    """
    import iptv_events

    monkeypatch.setattr(iptv_events, "EVENTS_DIR", tmp_path / "logs" / "events")
    monkeypatch.setenv("IPTV_EVENT_LOG", "1")
    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})

    with server_for() as (port, _):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        connection.request(
            "GET",
            "/api/state",
            headers={
                "Host": f"127.0.0.1:{port}",
                "X-Streamworks-Correlation-ID": "corr-123",
                "User-Agent": "StreamWorks-Android/1.0",
            },
        )
        connection.getresponse().read()
        connection.close()
        request(port, "GET", "/api/inexistente")

    by_path = api_events_by_path("/api/state", "/api/inexistente")
    state = by_path["/api/state"]
    assert state["status"] == HTTPStatus.OK and state["ok"] is True
    assert state["correlation_id"] == "corr-123"
    assert state["bytes"] > 0 and state["duration_ms"] >= 0
    assert state["client"] == "android"
    # 404 é resposta válida do servidor, não indisponibilidade: ok permanece.
    assert by_path["/api/inexistente"]["status"] == HTTPStatus.NOT_FOUND
    assert by_path["/api/inexistente"]["ok"] is True


def _raw_get(port, path, method="GET", **extra_headers):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Host": f"127.0.0.1:{port}"}
    headers.update(extra_headers)
    connection.request(method, path, headers=headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data


def test_preflight_rejects_a_foreign_origin():
    with server_for() as (port, _):
        status, _ = _raw_get(
            port, "/api/state", method="OPTIONS", Origin="https://evil.test"
        )
    assert status == HTTPStatus.FORBIDDEN


def test_preflight_answers_no_content_for_a_local_origin():
    with server_for() as (port, _):
        status, _ = _raw_get(
            port, "/api/state", method="OPTIONS", Origin="http://127.0.0.1:5173"
        )
    assert status == HTTPStatus.NO_CONTENT


def test_get_rejects_a_foreign_host_header():
    with server_for() as (port, _):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        connection.request("GET", "/api/state", headers={"Host": "evil.test"})
        status = connection.getresponse().status
        connection.close()
    assert status == HTTPStatus.FORBIDDEN


def test_validate_status_exposes_the_update_snapshot():
    with server_for() as (port, _):
        status, data = _raw_get(port, "/api/validate/status")
    payload = json.loads(data)
    assert status == HTTPStatus.OK
    assert payload["ok"] is True
    assert "running" in payload and isinstance(payload["log"], list)


def test_catalog_v2_chunk_path_without_a_chunk_id_is_not_found():
    with server_for() as (port, _):
        status, data = _raw_get(port, "/api/catalog-v2/chunks/run-1")
    assert status == HTTPStatus.NOT_FOUND
    assert json.loads(data)["error"] == "chunk inválido"


def test_operations_overview_endpoint_serves_backend_snapshot(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(crs, "ROOT", tmp_path)
    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    with server_for() as (port, _store):
        data = payload(request(port, "GET", "/api/operations/overview")[2])
        presets = payload(request(port, "GET", "/api/presets")[2])

    assert data["ok"] is True
    assert data["schedule"] == {"available": False, "timezone": None, "jobs": []}
    assert data["network"] == {"observed": False}
    assert {item["id"] for item in data["integrations"]} >= {"telegram", "tmdb"}
    assert all("description" in item for item in presets["presets"])


def _get_with_headers(port, path, **extra_headers):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Host": f"127.0.0.1:{port}"}
    headers.update(extra_headers)
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    data = response.read()
    headers = dict(response.getheaders())
    # Vary aparece duas vezes (Origin do CORS e Accept-Encoding); junta as duas.
    headers["Vary"] = ", ".join(response.msg.get_all("Vary") or [])
    connection.close()
    return response.status, headers, data


def test_pwa_assets_are_gzipped_and_immutable(monkeypatch, tmp_path: Path) -> None:
    import gzip

    web = tmp_path / "renderer"
    (web / "assets").mkdir(parents=True)
    script = "console.log('streamworks');\n" * 200
    (web / "assets" / "index-abc123.js").write_text(script, encoding="utf-8")
    (web / "assets" / "tiny-abc123.js").write_text("x", encoding="utf-8")
    (web / "index.html").write_text("<!doctype html>" + " " * 2000, encoding="utf-8")
    monkeypatch.setattr(crs, "WEB_APP_DIR", web)
    monkeypatch.setattr(
        crs, "STATIC_ALIASES", (("app", web),) + tuple(crs.STATIC_ALIASES[1:])
    )
    crs._gzip_static.cache_clear()

    with server_for() as (port, _):
        status, headers, data = _get_with_headers(
            port, "/app/assets/index-abc123.js", **{"Accept-Encoding": "gzip"}
        )
        assert status == 200
        assert headers["Content-Encoding"] == "gzip"
        assert "Accept-Encoding" in headers["Vary"]
        assert headers["Cache-Control"] == "public, max-age=31536000, immutable"
        assert gzip.decompress(data).decode() == script

        status, headers, data = _get_with_headers(port, "/app/assets/index-abc123.js")
        assert "Content-Encoding" not in headers and data.decode() == script

        _, headers, data = _get_with_headers(
            port, "/app/assets/tiny-abc123.js", **{"Accept-Encoding": "gzip"}
        )
        assert "Content-Encoding" not in headers and data == b"x"

        _, headers, _ = _get_with_headers(port, "/app/", **{"Accept-Encoding": "gzip"})
        assert headers["Cache-Control"] == "no-cache"
        assert headers["Content-Encoding"] == "gzip"


def test_large_json_is_gzipped_only_when_accepted() -> None:
    import gzip

    class BigStore(Store):
        def get_channel_groups(self, **kwargs):
            groups = [{"display_name": f"Canal {i}"} for i in range(200)]
            return {"total": len(groups), "groups": groups, "received": kwargs}

    with server_for(BigStore()) as (port, _):
        path = "/api/channel-groups?category=todos"
        _, headers, data = _get_with_headers(port, path, **{"Accept-Encoding": "gzip"})
        assert headers["Content-Encoding"] == "gzip"
        assert len(payload(gzip.decompress(data))["groups"]) == 200
        _, headers, data = _get_with_headers(port, path)
        assert "Content-Encoding" not in headers
        assert len(payload(data)["groups"]) == 200


def test_channel_groups_compact_drops_duplicated_fields() -> None:
    variant = {
        "id": "a",
        "url": "https://stream.test/a.m3u8",
        "headers": {"Referer": "https://ref.test"},
        "logo": "https://logo.test/a.png",
        "logo_candidates": ["https://logo.test/a.png", "https://logo.test/b.png"],
        "group_raw": "Esportes 🇧🇷",
        "tvg_id": "Canal.br",
        "catalog": {"country": "BR", "validation_status": "ok", "confidence": 0.9},
    }
    second = {**variant, "id": "b", "url": "https://stream.test/b.m3u8"}
    other_primary = {**variant, "id": "z"}

    class GroupStore(Store):
        def get_channel_groups(self, **kwargs):
            group = {
                "key": "canal",
                "logo_candidates": variant["logo_candidates"],
                "group_raw": "Esportes",
                "catalog": {"country": "BR", "strategy": "tvg_id"},
                "primary": variant,
                "variants": [variant, second],
            }
            odd = {**group, "key": "odd", "primary": other_primary}
            return {"total": 2, "groups": [group, odd]}

    with server_for(GroupStore()) as (port, _):
        full = payload(request(port, "GET", "/api/channel-groups?category=x")[2])
        compact = payload(
            request(port, "GET", "/api/channel-groups?category=x&compact=1")[2]
        )
    assert full["groups"][0]["primary"] == variant
    group, odd = compact["groups"]
    assert "primary" not in group and "logo_candidates" not in group
    assert group["catalog"] == {"country": "BR"}
    first, rest = group["variants"]
    assert first["logo_candidates"] == variant["logo_candidates"]
    assert first["headers"] == variant["headers"] and first["tvg_id"] == "Canal.br"
    assert first["catalog"] == {"country": "BR", "validation_status": "ok"}
    assert "group_raw" not in first and "logo_candidates" not in rest
    assert odd["primary"]["id"] == "z" and "group_raw" not in odd["primary"]


def test_channel_groups_lookup_returns_compact_groups() -> None:
    class LookupStore(Store):
        def lookup_groups(self, keys):
            self.keys = keys
            variant = {"id": "v1", "url": "u", "group_raw": "x", "logo_candidates": []}
            return {"ESPN": {"key": "ESPN", "primary": variant, "variants": [variant]}}

    store = LookupStore()
    with server_for(store) as (port, _):
        body = payload(
            request(port, "GET", "/api/channel-groups/lookup?keys=ESPN,%20v9")[2]
        )
    assert store.keys == ["ESPN", "v9"]
    assert body["run_id"] == "run-1"
    assert body["groups"]["ESPN"]["variants"] == [
        {"id": "v1", "url": "u", "logo_candidates": []}
    ]
    assert "primary" not in body["groups"]["ESPN"]


def test_channel_store_lookup_groups_by_key_and_variant(monkeypatch) -> None:
    store = crs.ChannelStore()
    store._all_channel_groups = [
        {"key": "A", "variants": [{"id": "a1"}]},
        {"key": "B", "variants": [{"id": "b1"}, {"id": "b2"}]},
        {"key": "C", "variants": [{"id": "c1"}]},
    ]
    monkeypatch.setattr(store, "refresh", lambda: None)
    found = store.lookup_groups(["A", "b2", "", "zz"])
    assert {key: group["key"] for key, group in found.items()} == {"A": "A", "b2": "B"}
    assert store.lookup_groups([]) == {}


def test_keep_alive_reuses_connection_and_closes_when_needed(monkeypatch) -> None:
    import socket

    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})

    with server_for() as (port, _):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        host = {"Host": f"127.0.0.1:{port}"}
        connection.request("GET", "/api/state", headers=host)
        first = connection.getresponse()
        first.read()
        sock = connection.sock
        connection.request("GET", "/api/categories", headers=host)
        second = connection.getresponse()
        second.read()
        # Mesmo socket: o servidor manteve a conexão aberta entre pedidos.
        assert connection.sock is sock
        assert first.status == second.status == 200
        assert second.getheader("Connection") != "close"

        # POST recusado antes de ler o corpo: a conexão não pode ser reusada.
        connection.request(
            "POST",
            "/api/play",
            body=b'{"url": "x"}',
            headers={**host, "Content-Type": "application/json"},
        )
        refused = connection.getresponse()
        refused.read()
        assert refused.status == HTTPStatus.UNAUTHORIZED
        assert refused.getheader("Connection") == "close"
        connection.close()

        # HTTP/1.0 continua fechando como antes.
        raw = socket.create_connection(("127.0.0.1", port), timeout=3)
        raw.sendall(
            f"GET /api/state HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode()
        )
        data = b""
        while chunk := raw.recv(65536):
            data += chunk
        raw.close()
        assert data.startswith(b"HTTP/1.1 200")


def test_streaming_paths_and_unknown_length_close_the_connection(monkeypatch) -> None:
    def stream_without_length(handler, *_args, **_kwargs):
        handler.send_response(HTTPStatus.OK)
        handler.send_header("Content-Type", "video/mp2t")
        handler.end_headers()
        handler.wfile.write(b"ts-bytes")

    monkeypatch.setattr(crs, "hls_proxy_response", stream_without_length)
    with server_for() as (port, _):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        connection.request(
            "GET", "/hls-proxy?url=x", headers={"Host": f"127.0.0.1:{port}"}
        )
        response = connection.getresponse()
        assert response.read() == b"ts-bytes"
        assert response.getheader("Connection") == "close"
        connection.close()


def test_idle_keep_alive_connection_times_out(monkeypatch) -> None:
    import socket

    monkeypatch.setattr(crs, "_KEEPALIVE_IDLE_SECONDS", 0.2)
    with server_for() as (port, _):
        raw = socket.create_connection(("127.0.0.1", port), timeout=3)
        raw.sendall(
            f"GET /api/state HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode()
        )
        first = raw.recv(65536)
        assert first.startswith(b"HTTP/1.1 200")
        rest = b""
        # Sem novo pedido, o servidor encerra a conexão ociosa.
        while chunk := raw.recv(65536):
            rest += chunk
        raw.close()
        assert rest == b"" or rest.endswith(b"}")
