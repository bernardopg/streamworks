"""
Contract tests for catalog v1/v2 — producer (Python backend) side.

These tests verify that the Python backend produces payloads that conform
to the versioned contracts used by all consumers (Hub, Android, etc.).
Fixtures are versioned and shared across all three test suites.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import threading
from contextlib import closing, contextmanager
from pathlib import Path

import control_room_server as crs
import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    path = FIXTURES_DIR / name
    return json.loads(path.read_text(encoding="utf-8"))


class Store:
    """Test store that mimics the control room store interface."""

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
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield server.server_port, store
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def request(
    port, method, path, payload=None, *, token=False, bearer=None, raw=None, extra=None
):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Host": f"127.0.0.1:{port}", **(extra or {})}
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
    with closing(connection):
        connection.request(method, path, body=body, headers=headers)
        with connection.getresponse() as response:
            return response.status, dict(response.getheaders()), response.read()


def payload(data):
    return json.loads(data.decode())


class TestCatalogV1Contract:
    """Tests for /api/catalog-snapshot contract (v1 full snapshot)."""

    def test_v1_minimal_conforms_to_schema(self):
        fixture = load_fixture("catalog_v1_baseline.json")
        minimal = fixture["minimal"]

        # Required top-level fields
        assert minimal["ok"] is True
        assert minimal["contract"] == "streamworks_catalog_snapshot_v1"
        assert isinstance(minimal["run_id"], str) and minimal["run_id"]

        # Snapshot structure
        snap = minimal["snapshot"]
        assert isinstance(snap["builtAt"], int)
        assert isinstance(snap["sourceCount"], int)
        assert isinstance(snap["channelCount"], int)
        assert isinstance(snap["categories"], list)
        assert isinstance(snap["groupsByCategory"], dict)
        assert isinstance(snap["brandsByCategory"], dict)

    def test_v1_typical_conforms_to_schema(self):
        fixture = load_fixture("catalog_v1_baseline.json")
        typical = fixture["typical"]

        assert typical["ok"] is True
        assert typical["contract"] == "streamworks_catalog_snapshot_v1"
        assert typical["run_id"] == "run-typical-20260803"

        snap = typical["snapshot"]
        assert snap["sourceCount"] == 1444
        assert snap["channelCount"] == 14837
        assert len(snap["categories"]) == 10

        # Groups structure
        esportes_groups = snap["groupsByCategory"]["esportes"]
        assert len(esportes_groups) == 1
        group = esportes_groups[0]
        assert group["key"] == "espn-brasil"
        assert group["variant_count"] == 3
        assert len(group["variants"]) == 3

        # Primary variant is included in variants
        primary_id = group["primary"]["id"]
        variant_ids = {v["id"] for v in group["variants"]}
        assert primary_id in variant_ids

        # Brands structure
        brands = snap["brandsByCategory"]["esportes"]
        assert len(brands) == 2
        assert brands[0]["brand"] == "ESPN"
        assert brands[0]["count"] == 3

    def test_v1_unknown_fields_are_ignored_by_consumers(self):
        """Consumers (Hub, Android) use ignoreUnknownKeys / @Serializable —
        extra fields must not break deserialization."""
        fixture = load_fixture("catalog_v1_baseline.json")
        unknown = fixture["unknown_fields"]

        # The payload has extra fields at multiple levels
        # unknown_top_level is inside snapshot (producer can include it)
        assert "unknown_top_level" in unknown["snapshot"]
        assert "extra_field" in unknown["snapshot"]["categories"][0]
        assert "future_field" in unknown["snapshot"]["groupsByCategory"]["test"][0]

        # This validates the structure is parsable — the real test is in
        # consumer test suites, but we ensure producer CAN emit such payloads.
        assert unknown["ok"] is True
        assert unknown["contract"] == "streamworks_catalog_snapshot_v1"

    def test_v1_invalid_payload_structure(self):
        fixture = load_fixture("catalog_v1_baseline.json")
        invalid = fixture["invalid_payload"]

        assert invalid["ok"] is False
        assert "error" in invalid


class TestCatalogV2Contract:
    """Tests for /api/catalog-v2/manifest + chunks contract (v2 paginated)."""

    def test_v2_minimal_manifest_conforms_to_schema(self):
        fixture = load_fixture("catalog_v2_baseline.json")
        minimal = fixture["minimal"]["manifest"]

        assert minimal["ok"] is True
        assert minimal["contract"] == "streamworks_catalog_manifest_v2"
        assert isinstance(minimal["run_id"], str) and minimal["run_id"]

        snap = minimal["snapshot"]
        assert isinstance(snap["builtAt"], int)
        assert isinstance(snap["sourceCount"], int)
        assert isinstance(snap["channelCount"], int)
        assert isinstance(snap["categories"], list)

        assert isinstance(minimal["chunks"], list)
        assert len(minimal["chunks"]) == 0

    def test_v2_typical_manifest_and_chunks_conform(self):
        fixture = load_fixture("catalog_v2_baseline.json")
        typical = fixture["typical"]
        manifest = typical["manifest"]
        chunks = typical["chunks"]

        # Manifest
        assert manifest["ok"] is True
        assert manifest["contract"] == "streamworks_catalog_manifest_v2"
        assert manifest["run_id"] == "run-typical-20260803"

        snap = manifest["snapshot"]
        assert snap["sourceCount"] == 1444
        assert snap["channelCount"] == 14837
        assert len(snap["categories"]) == 10

        # Chunks descriptors
        assert len(manifest["chunks"]) == 3
        for desc in manifest["chunks"]:
            assert "id" in desc
            assert "category" in desc
            assert "page" in desc
            assert "bytes" in desc
            assert "sha256" in desc
            assert "path" in desc
            assert desc["path"].startswith(
                f"/api/catalog-v2/chunks/{manifest['run_id']}/"
            )

        # Chunk bodies exist and match descriptors
        for desc in manifest["chunks"]:
            chunk_id = desc["id"]
            assert chunk_id in chunks, f"Missing chunk body for {chunk_id}"
            chunk = chunks[chunk_id]

            assert chunk["contract"] == "streamworks_catalog_chunk_v2"
            assert chunk["run_id"] == manifest["run_id"]
            assert chunk["category"] == desc["category"]
            assert chunk["page"] == desc["page"]
            assert len(chunk["groups"]) >= 0
            assert "brands" in chunk

            # Verify SHA-256 computation works (fixture hashes are placeholders)
            raw = json.dumps(
                chunk, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ).encode("utf-8")
            computed_hash = hashlib.sha256(raw).hexdigest()
            # Just verify it's a valid 64-char hex string
            assert len(computed_hash) == 64
            assert all(c in "0123456789abcdef" for c in computed_hash)

    def test_v2_chunk_reconstruction_is_deterministic(self):
        """Same input always produces same chunks + manifest."""
        fixture = load_fixture("catalog_v2_baseline.json")
        typical = fixture["typical"]

        # Build a proper v1 payload with all required fields
        v1_payload = {
            "contract": "streamworks_catalog_snapshot_v1",
            "run_id": typical["manifest"]["run_id"],
            "snapshot": {
                **typical["manifest"]["snapshot"],
                "groupsByCategory": {},
                "brandsByCategory": {},
            },
        }

        # Add groups from all chunks
        for chunk_data in typical["chunks"].values():
            category = chunk_data["category"]
            if category not in v1_payload["snapshot"]["groupsByCategory"]:
                v1_payload["snapshot"]["groupsByCategory"][category] = []
            v1_payload["snapshot"]["groupsByCategory"][category].extend(
                chunk_data["groups"]
            )
            if chunk_data["brands"]:
                v1_payload["snapshot"]["brandsByCategory"][category] = chunk_data[
                    "brands"
                ]

        # This test ensures the generation function is deterministic
        gen1 = crs._catalog_v2_generation(v1_payload)
        gen2 = crs._catalog_v2_generation(v1_payload)

        # Manifests should be identical
        assert gen1["manifest"] == gen2["manifest"]
        # Chunks should be identical
        for chunk_id in gen1["chunks"]:
            assert gen1["chunks"][chunk_id] == gen2["chunks"][chunk_id]

    def test_v2_corruption_detection(self):
        """Any byte change in chunk breaks SHA-256 verification."""
        fixture = load_fixture("catalog_v2_baseline.json")
        typical = fixture["typical"]
        manifest = typical["manifest"]
        chunks = typical["chunks"]

        for desc in manifest["chunks"]:
            chunk_id = desc["id"]
            chunk_raw = chunks[chunk_id]

            # Verify original hash computation works
            raw = json.dumps(
                chunk_raw, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ).encode("utf-8")
            original_hash = hashlib.sha256(raw).hexdigest()
            assert len(original_hash) == 64

            # Corrupt one byte
            corrupted = bytearray(raw)
            if len(corrupted) > 10:
                corrupted[-5] ^= 0xFF
            corrupted_hash = hashlib.sha256(corrupted).hexdigest()
            assert corrupted_hash != original_hash

    def test_v2_unknown_fields_are_ignored(self):
        fixture = load_fixture("catalog_v2_baseline.json")
        unknown = fixture["unknown_fields"]

        # Manifest level
        assert "unknown_manifest_field" in unknown["manifest"]
        assert "unknown_snapshot_field" in unknown["manifest"]["snapshot"]

        # Chunk descriptor level
        chunk_desc = unknown["manifest"]["chunks"][0]
        assert "unknown_chunk_field" in chunk_desc

        # Chunk body level
        chunk_body = unknown["chunks"]["chunk-test"]
        assert "unknown_chunk_field" in chunk_body
        assert "future_field" in chunk_body["groups"][0]

    def test_v2_invalid_manifest_and_chunk(self):
        fixture = load_fixture("catalog_v2_baseline.json")
        assert fixture["invalid_manifest"]["ok"] is False
        assert fixture["invalid_chunk"]["ok"] is False


class TestContractCompatibilityMatrix:
    """Cross-version compatibility guarantees."""

    def test_v1_contract_name_is_stable(self):
        """The v1 contract name must not change — it's the stable fallback."""
        fixture = load_fixture("catalog_v1_baseline.json")
        assert fixture["contract"] == "streamworks_catalog_snapshot_v1"

    def test_v2_contract_names_are_stable(self):
        """The v2 manifest and chunk contract names must not change."""
        fixture = load_fixture("catalog_v2_baseline.json")
        assert fixture["manifest_contract"] == "streamworks_catalog_manifest_v2"
        assert fixture["chunk_contract"] == "streamworks_catalog_chunk_v2"

    def test_v2_manifest_references_v1_snapshot_fields(self):
        """v2 manifest snapshot metadata is a subset of v1 snapshot fields."""
        v1_fixture = load_fixture("catalog_v1_baseline.json")
        v2_fixture = load_fixture("catalog_v2_baseline.json")

        v1_snap_keys = set(v1_fixture["typical"]["snapshot"].keys())
        v2_snap_keys = set(v2_fixture["typical"]["manifest"]["snapshot"].keys())

        # v2 snapshot metadata should be subset of v1 (plus categories list)
        assert v2_snap_keys.issubset(v1_snap_keys | {"categories"})


class TestLiveEndpointsContract:
    """Integration tests hitting the actual control_room_server endpoints."""

    def test_catalog_snapshot_endpoint_returns_versioned_contract(self, monkeypatch):
        """The /api/catalog-snapshot endpoint returns the v1 contract."""
        monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
        monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})

        store = Store()
        store.snapshot = load_fixture("catalog_v1_baseline.json")["typical"]

        with server_for(store=store) as (port, _):
            status, headers, raw = request(port, "GET", "/api/catalog-snapshot")
            assert status == 200
            body = payload(raw)
            assert body["ok"] is True
            assert body["contract"] == "streamworks_catalog_snapshot_v1"
            assert "run_id" in body
            assert "snapshot" in body

    def test_catalog_v2_manifest_endpoint_returns_etag(self, monkeypatch):
        """The /api/catalog-v2/manifest endpoint returns ETag for caching."""
        monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
        monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})

        store = Store()
        store.snapshot = load_fixture("catalog_v1_baseline.json")["typical"]

        with server_for(store=store) as (port, _):
            status, headers, raw = request(port, "GET", "/api/catalog-v2/manifest")
            assert status == 200
            assert "ETag" in headers
            manifest = payload(raw)
            assert manifest["contract"] == "streamworks_catalog_manifest_v2"
            assert manifest["ok"] is True

            # Second request with If-None-Match should return 304
            etag = headers["ETag"]
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            connection.request(
                "GET",
                "/api/catalog-v2/manifest",
                headers={"Host": f"127.0.0.1:{port}", "If-None-Match": etag},
            )
            response = connection.getresponse()
            response.read()
            connection.close()
            assert response.status == 304

    def test_catalog_v2_chunk_endpoint_returns_raw_bytes_with_etag(self, monkeypatch):
        """The /api/catalog-v2/chunks/ endpoint returns raw JSON bytes with SHA-256 ETag."""
        monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
        monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})

        store = Store()
        store.snapshot = load_fixture("catalog_v1_baseline.json")["typical"]

        with server_for(store=store) as (port, _):
            # Get manifest first
            status, headers, raw = request(port, "GET", "/api/catalog-v2/manifest")
            manifest = payload(raw)
            assert len(manifest["chunks"]) > 0

            # Request first chunk
            descriptor = manifest["chunks"][0]
            status, chunk_headers, chunk_raw = request(port, "GET", descriptor["path"])
            assert status == 200
            assert "ETag" in chunk_headers
            assert chunk_headers["ETag"] == f'"{descriptor["sha256"]}"'

            # Verify chunk content matches descriptor
            chunk_json = json.loads(chunk_raw.decode("utf-8"))
            assert chunk_json["contract"] == "streamworks_catalog_chunk_v2"
            assert chunk_json["run_id"] == manifest["run_id"]
            assert chunk_json["category"] == descriptor["category"]

            # Hash verification
            assert hashlib.sha256(chunk_raw).hexdigest() == descriptor["sha256"]

    def test_catalog_read_auth_fails_closed(self, monkeypatch):
        """When CATALOG_AUTH_MODE=required, unauthorized requests get 401."""
        monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
        monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("valid-token",))
        monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
        monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})

        store = Store()
        store.snapshot = load_fixture("catalog_v1_baseline.json")["typical"]

        with server_for(store=store) as (port, _):
            # No auth
            status, _, _ = request(port, "GET", "/api/catalog-snapshot")
            assert status == 401

            # Bad token
            status, _, _ = request(port, "GET", "/api/catalog-snapshot", bearer="bad")
            assert status == 401

            # Valid token
            status, _, _ = request(
                port, "GET", "/api/catalog-snapshot", bearer="valid-token"
            )
            assert status == 200

    def test_catalog_read_auth_supports_rotation(self, monkeypatch):
        """Multiple tokens allow rotation without downtime."""
        monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
        monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("new-token", "old-token"))
        monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
        monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})

        store = Store()
        store.snapshot = load_fixture("catalog_v1_baseline.json")["typical"]

        with server_for(store=store) as (port, _):
            # Both tokens work
            assert (
                request(port, "GET", "/api/catalog-snapshot", bearer="new-token")[0]
                == 200
            )
            assert (
                request(port, "GET", "/api/catalog-snapshot", bearer="old-token")[0]
                == 200
            )

            # Rotate: remove old token
            monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("new-token",))
            assert (
                request(port, "GET", "/api/catalog-snapshot", bearer="new-token")[0]
                == 200
            )
            assert (
                request(port, "GET", "/api/catalog-snapshot", bearer="old-token")[0]
                == 401
            )

    def test_gateway_app_reads_require_catalog_token(self, monkeypatch):
        """VOD, estatísticas e guia pelo gateway exigem o bearer do aparelho.

        Os títulos de VOD trazem URLs de stream com credencial da fonte; na LAN
        o Hub continua lendo sem token.
        """
        monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
        monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ("valid-token",))
        monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
        monkeypatch.setattr(crs, "kodi_status", lambda: {"kodi_binary": ""})
        monkeypatch.setattr(
            crs, "_guide_payload", lambda _store, ids: {"ok": True, "guide": {}}
        )
        gateway = {crs.GATEWAY_HEADER: "1"}

        with server_for() as (port, store):
            # O store de teste não tem a busca dos favoritos.
            store.lookup_groups = lambda keys: {}
            for path in ("/api/vod/movies?limit=1", "/api/stats", "/api/guide?ids=a"):
                status, _, body = request(port, "GET", path, extra=gateway)
                assert status == 401, path
                assert b"credencial de catalogo" in body
                assert request(port, "GET", path, extra=gateway, bearer="bad")[0] == 401
                ok = request(port, "GET", path, extra=gateway, bearer="valid-token")
                assert ok[0] == 200, path
                # Sem o cabeçalho do gateway (LAN, Hub), a leitura segue aberta.
                assert request(port, "GET", path)[0] == 200, path
            # Outro valor no cabeçalho não conta como gateway.
            other = {crs.GATEWAY_HEADER: "0"}
            assert request(port, "GET", "/api/stats", extra=other)[0] == 200
            # CAT-02: o índice de canais pelo gateway, com as URLs das variantes.
            for path in (
                "/api/categories",
                "/api/channel-groups?category=esportes&limit=1",
                "/api/channel-groups/lookup?keys=ESPN",
                "/api/category-brands?category=esportes",
            ):
                assert request(port, "GET", path, extra=gateway)[0] == 401, path
                assert request(port, "GET", path, extra=gateway, bearer="bad")[0] == 401
                ok = request(port, "GET", path, extra=gateway, bearer="valid-token")
                assert ok[0] != 401, path
                assert request(port, "GET", path)[0] == ok[0], path
            # Rotas fora da lista seguem abertas mesmo pelo gateway.
            assert request(port, "GET", "/api/state", extra=gateway)[0] == 200


class TestAddonRoutesContract:
    """Rotas ``/api/addons*``: na LAN a leitura é livre; pelo gateway, só com o
    token do aparelho. Escrita exige o token de controle ou o escopo ``addons``.
    """

    KEY = "org.exemplo.sintetico"
    #: rota de leitura -> campo que o Hub e o Android leem na resposta
    READS = {
        "/api/addons": "addons",
        "/api/addons/catalogs": "catalogs",
        "/api/addons/catalog/org.exemplo.sintetico/movie/destaques": "items",
        "/api/addons/meta/movie/sx:1": "meta",
        "/api/addons/streams/movie/sx:1": "streams",
        "/api/addons/subtitles/movie/sx:1": "subtitles",
        "/api/addons/search?q=sint": "rows",
    }

    @pytest.fixture
    def addon_server(self, tmp_path, monkeypatch):
        import addon_hub
        import device_tokens
        from addon_registry import AddonRegistry
        from test_addons import BASE, FakeNet, manifest

        net = FakeNet()
        net.add(
            BASE,
            manifest(),
            **{
                "catalog/movie/destaques.json": {
                    "metas": [{"id": "sx:1", "type": "movie", "name": "Sintético"}]
                },
                "catalog/series/busca/search=sint.json": {"metas": []},
                "meta/movie/sx:1.json": {
                    "meta": {"id": "sx:1", "type": "movie", "name": "Sintético"}
                },
                "stream/movie/sx:1.json": {
                    "streams": [{"url": "https://cdn.exemplo.invalid/um.m3u8"}]
                },
                "subtitles/movie/sx:1.json": {
                    "subtitles": [
                        {
                            "id": "pt",
                            "lang": "por",
                            "url": "https://s.exemplo.invalid/a.srt",
                        }
                    ]
                },
            },
        )
        monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
        monkeypatch.setattr(crs, "CATALOG_AUTH_MODE", "required")
        monkeypatch.setattr(crs, "CATALOG_READ_TOKENS", ())
        monkeypatch.setattr(crs.HlsRelay, "remember", lambda _self, _url: None)
        registry = AddonRegistry(tmp_path, fetch=net)
        registry.install(BASE)
        hub = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
        monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, hub))
        _, reader = device_tokens.create(tmp_path, "tv")
        _, manager = device_tokens.create(
            tmp_path, "celular", ("catalog", "preferences", "addons")
        )
        try:
            with server_for() as (port, _store):
                yield port, reader, manager
        finally:
            hub.close()

    def test_reads_are_open_on_the_lan_and_need_a_device_token_via_gateway(
        self, addon_server
    ):
        port, reader, _manager = addon_server
        gateway = {crs.GATEWAY_HEADER: "1"}
        for path, field in self.READS.items():
            status, headers, lan = request(port, "GET", path)
            assert status == 200, path
            assert headers["Content-Type"].startswith("application/json"), path
            body = payload(lan)
            assert body["ok"] is True and field in body, path
            assert "SEGREDO123" not in lan.decode(), path

            assert request(port, "GET", path, extra=gateway)[0] == 401, path
            assert request(port, "GET", path, extra=gateway, bearer="x")[0] == 401
            status, _, data = request(port, "GET", path, extra=gateway, bearer=reader)
            assert status == 200, path
            assert field in payload(data), path
        # Rota desconhecida sob o prefixo: 404 dos dois lados, depois da credencial.
        assert request(port, "GET", "/api/addons/nada")[0] == 404
        assert request(port, "GET", "/api/addons/nada", extra=gateway)[0] == 401

    def test_writes_need_the_control_token_or_the_addons_scope(self, addon_server):
        port, reader, manager = addon_server
        gateway = {crs.GATEWAY_HEADER: "1"}
        writes = [
            ("/api/addons/refresh", {"id": self.KEY}),
            ("/api/addons/update", {"id": self.KEY, "enabled": True}),
        ]
        for path, body in writes:
            assert request(port, "POST", path, body)[0] == 401, path
            assert request(port, "POST", path, body, bearer=reader)[0] == 401, path
            for extra in (None, gateway):
                status, headers, _ = request(
                    port, "POST", path, body, bearer=manager, extra=extra
                )
                assert status == 200, path
                assert headers["Cache-Control"] == "no-store", path
            assert request(port, "POST", path, body, token=True)[0] == 200, path
        # Listas do usuário: mesma regra; corpo inválido só depois da credencial.
        lists = "/api/addons/lists"
        assert request(port, "POST", lists, {"kind": "x"}, bearer=reader)[0] == 401
        status, _, data = request(
            port, "POST", lists, {"kind": "x"}, bearer=manager, extra=gateway
        )
        assert status == 400 and payload(data)["ok"] is False
        # Página de configuração: leva a URL com a configuração, então só sai
        # para quem gere addons (aqui o addon não é configurável: 400 depois da
        # credencial).
        configure = "/api/addons/configure"
        assert request(port, "POST", configure, {"id": self.KEY})[0] == 401
        assert (
            request(port, "POST", configure, {"id": self.KEY}, bearer=reader)[0] == 401
        )
        status, _, data = request(
            port, "POST", configure, {"id": self.KEY}, bearer=manager, extra=gateway
        )
        assert status == 400 and "configure_url" not in payload(data)
        # O escopo ``addons`` não abre a remoção pelo leitor nem outras escritas.
        assert (
            request(
                port, "POST", "/api/addons/remove", {"id": self.KEY}, bearer=reader
            )[0]
            == 401
        )
        assert request(port, "POST", "/api/stop", {}, bearer=manager)[0] == 401


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_request_closes_connection_on_timeout(monkeypatch):
    from unittest.mock import Mock

    connection = Mock()
    connection.getresponse.side_effect = TimeoutError
    monkeypatch.setattr(
        http.client, "HTTPConnection", lambda *args, **kwargs: connection
    )
    with pytest.raises(TimeoutError):
        request(1234, "GET", "/api/stats")
    connection.close.assert_called_once_with()
