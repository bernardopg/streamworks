"""Static contracts for the production catalog deployment boundary."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_compose_requires_a_token_unless_told_otherwise() -> None:
    """Sem o ``setup_local.sh`` o servidor herdaria ``local-open``."""
    compose = yaml.safe_load(
        (ROOT / "deploy/docker/compose.yml").read_text(encoding="utf-8")
    )
    service = compose["services"]["control-room"]
    environment = service["environment"]
    assert (
        environment["IPTV_CATALOG_AUTH_MODE"] == "${IPTV_CATALOG_AUTH_MODE:-required}"
    )
    # O bloco próprio não pode perder o ambiente comum dos outros serviços.
    assert compose["x-streamworks"]["environment"].items() <= environment.items()
    # A API só sai do contêiner pelo loopback; de fora, só pelo gateway.
    assert service["ports"] == ["127.0.0.1:8472:8472"]


def test_gateway_only_proxies_the_catalog_read_contract() -> None:
    config = (ROOT / "deploy/docker/Caddyfile").read_text(encoding="utf-8")
    start = config.index("@catalog_read path")
    block = config[start : config.index("@device_preferences", start)]
    assert "/catalog/api/catalog-snapshot" in block
    assert "/catalog/api/catalog-v2/manifest" in block
    assert "/catalog/api/catalog-v2/chunks/*" in block
    assert "uri strip_prefix /catalog" in block
    assert "header_up Host 127.0.0.1:8472" in block


def test_docker_gateway_marks_app_reads_and_drops_control_credentials() -> None:
    config = (ROOT / "deploy/docker/Caddyfile").read_text(encoding="utf-8")
    # AUD-39: o cliente de fora só lê o v3 se as duas rotas passarem.
    assert "/catalog/api/catalog-v3/manifest" in config
    assert "/catalog/api/catalog-v3/parts/*" in config
    start = config.index("@app_read {")
    block = config[start : config.index("handle /healthz", start)]
    assert "path /catalog/api/vod/* /catalog/api/stats /catalog/api/guide" in block
    for route in ("categories", "channel-groups", "category-brands"):
        assert f"/catalog/api/{route}" in block
    # Caminho exato, não curinga: o que vier depois de channel-groups/ não sai.
    assert "/catalog/api/channel-groups/lookup" in block.split()
    assert "/catalog/api/channel-groups/*" not in config
    assert "method GET" in block
    assert "header_up X-StreamWorks-Gateway 1" in block
    for removed in ("-Cookie", "-X-IPTV-Control-Token", "-Origin"):
        assert f"header_up {removed}" in block
    # Nunca um curinga que exponha o resto da API (operações, devices).
    assert "/catalog/api/*" not in config
