"""Testes de orçamento de snapshot e geração do catálogo v2.

Cobre _catalog_v2_generation (validação de payload, paginação de 250, hashing
determinístico) e ChannelStore.catalog_snapshot_budget (estados unavailable/
ok/warning/over_budget contra os tetos declarados no módulo). Usa um store fake
no estilo do test_control_room_http_contracts.py para controlar o snapshot sem
depender do estado interno do ChannelStore real.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import control_room_server as crs  # noqa: E402

# ---------------------------------------------------------------------------
# _catalog_v2_generation — validação de entrada
# ---------------------------------------------------------------------------


def test_catalog_v2_rejects_payload_without_run_id() -> None:
    with pytest.raises(ValueError, match="snapshot publicado inválido"):
        crs._catalog_v2_generation({"snapshot": {"groupsByCategory": {}}})


def test_catalog_v2_rejects_payload_with_non_dict_snapshot() -> None:
    with pytest.raises(ValueError, match="snapshot publicado inválido"):
        crs._catalog_v2_generation({"run_id": "r1", "snapshot": "not a dict"})


def test_catalog_v2_rejects_payload_without_groups_by_category() -> None:
    with pytest.raises(ValueError, match="grupos ausentes"):
        crs._catalog_v2_generation({"run_id": "r1", "snapshot": {}})


def test_catalog_v2_rejects_payload_with_non_dict_groups() -> None:
    with pytest.raises(ValueError, match="grupos ausentes"):
        crs._catalog_v2_generation(
            {"run_id": "r1", "snapshot": {"groupsByCategory": "not a dict"}}
        )


# ---------------------------------------------------------------------------
# _catalog_v2_generation — paginação e hashing
# ---------------------------------------------------------------------------


def _v1_payload(groups_by_category: dict, run_id: str = "run-1") -> dict:
    return {
        "run_id": run_id,
        "snapshot": {
            "builtAt": 1000,
            "sourceCount": 2,
            "channelCount": 5,
            "categories": list(groups_by_category),
            "groupsByCategory": groups_by_category,
            "brandsByCategory": {c: [] for c in groups_by_category},
        },
    }


def test_catalog_v2_emits_descriptors_and_deterministic_hashes() -> None:
    gen = crs._catalog_v2_generation(_v1_payload({"news": [{"k": "g1"}]}))
    assert gen["run_id"] == "run-1"
    manifest = gen["manifest"]
    assert manifest["contract"] == "streamworks_catalog_manifest_v2"
    assert len(manifest["chunks"]) == 1
    desc = manifest["chunks"][0]
    assert desc["category"] == "news"
    assert desc["page"] == 0
    assert desc["bytes"] == len(gen["chunks"][desc["id"]])
    # Re-geração deve produzir o mesmo hash (determinismo).
    gen2 = crs._catalog_v2_generation(_v1_payload({"news": [{"k": "g1"}]}))
    assert gen2["manifest"]["chunks"][0]["sha256"] == desc["sha256"]


def test_catalog_v2_paginates_groups_in_batches_of_250() -> None:
    groups = [{"k": f"g{i}"} for i in range(251)]
    gen = crs._catalog_v2_generation(_v1_payload({"movies": groups}))
    descs = [c for c in gen["manifest"]["chunks"] if c["category"] == "movies"]
    # 251 grupos → 2 páginas (250 + 1).
    assert len(descs) == 2
    assert descs[0]["page"] == 0
    assert descs[1]["page"] == 1


def test_catalog_v2_skips_non_list_groups_silently() -> None:
    # categoria com valor não-lista é pulada sem erro (linha 122).
    gen = crs._catalog_v2_generation(
        _v1_payload({"news": [{"k": "g1"}], "broken": "not a list"})
    )
    categories = {c["category"] for c in gen["manifest"]["chunks"]}
    assert "news" in categories
    assert "broken" not in categories


def test_catalog_v2_includes_brands_only_on_first_page() -> None:
    groups = [{"k": f"g{i}"} for i in range(300)]
    brands = {"movies": [{"brand": "BrandX", "count": 1}]}
    payload = _v1_payload({"movies": groups})
    payload["snapshot"]["brandsByCategory"] = brands
    gen = crs._catalog_v2_generation(payload)
    movie_chunks = [c for c in gen["manifest"]["chunks"] if c["category"] == "movies"]
    page0 = json.loads(gen["chunks"][movie_chunks[0]["id"]])
    page1 = json.loads(gen["chunks"][movie_chunks[1]["id"]])
    assert page0["brands"] == [{"brand": "BrandX", "count": 1}]
    assert page1["brands"] == []


# ---------------------------------------------------------------------------
# catalog_snapshot_budget — estados contra os tetos declarados
# ---------------------------------------------------------------------------


class _BudgetStore(crs.ChannelStore):
    """Store que retorna um snapshot controlado para catalog_snapshot_budget.

    Herda de ChannelStore para reusar catalog_snapshot_budget sem depender do
    estado interno de publicação; apenas published_catalog_snapshot é trocado.
    """

    def __init__(self, snapshot: dict | None) -> None:
        super().__init__()
        self._budget_snapshot = snapshot

    def published_catalog_snapshot(self) -> dict | None:
        return self._budget_snapshot


def _snapshot_with_bytes(approx_bytes: int) -> dict:
    """Constrói um snapshot cuja serialização tem ~approx_bytes bytes."""
    filler = "x" * max(0, approx_bytes)
    return {
        "run_id": "run-budget",
        "snapshot": {
            "channelCount": 1,
            "sourceCount": 1,
            "categories": ["news"],
            "groupsByCategory": {"news": [{"display_name": filler}]},
            "brandsByCategory": {"news": []},
        },
    }


def test_snapshot_budget_unavailable_when_store_has_no_snapshot() -> None:
    store = _BudgetStore(None)
    budget = store.catalog_snapshot_budget()
    assert budget["available"] is False
    assert budget["state"] == "unavailable"
    assert budget["bytes"] == 0


def test_snapshot_budget_ok_under_warn_threshold() -> None:
    store = _BudgetStore(_snapshot_with_bytes(1024))
    budget = store.catalog_snapshot_budget()
    assert budget["available"] is True
    assert budget["state"] == "ok"
    assert budget["bytes"] < crs.SNAPSHOT_BUDGET_WARN_BYTES


def test_snapshot_budget_warning_at_and_above_warn_threshold() -> None:
    # Serializa um snapshot grande o suficiente para cruzar o teto de aviso
    # mas abaixo do bloqueio.
    target = crs.SNAPSHOT_BUDGET_WARN_BYTES + 1024
    store = _BudgetStore(_snapshot_with_bytes(target))
    budget = store.catalog_snapshot_budget()
    assert budget["state"] == "warning"
    assert budget["bytes"] >= crs.SNAPSHOT_BUDGET_WARN_BYTES


def test_snapshot_budget_over_budget_at_block_threshold() -> None:
    target = crs.SNAPSHOT_BUDGET_BLOCK_BYTES + 1024
    store = _BudgetStore(_snapshot_with_bytes(target))
    budget = store.catalog_snapshot_budget()
    assert budget["state"] == "over_budget"
    assert budget["bytes"] >= crs.SNAPSHOT_BUDGET_BLOCK_BYTES
    # O relatório inclui os tetos para a UI.
    assert budget["warn_bytes"] == crs.SNAPSHOT_BUDGET_WARN_BYTES
    assert budget["block_bytes"] == crs.SNAPSHOT_BUDGET_BLOCK_BYTES
    assert budget["client_max_bytes"] == crs.SNAPSHOT_CLIENT_MAX_BYTES
