"""Limites de configuração declarativa e do avanço de cutover do catálogo.

Entrada malformada em `epgs.txt` e `filters.txt` chega de fontes externas: o
pipeline precisa degradar com aviso em vez de abortar a rotina inteira.
"""

from __future__ import annotations

import pytest

import iptv_pipeline as pip


def test_load_epg_urls_skips_invalid_and_duplicated_entries(project_env, monkeypatch):
    (project_env["config"] / "epgs.txt").write_text(
        "\n".join(
            [
                "guia|https://epg.test/guide.xml",
                "guia-repetido|https://epg.test/guide.xml",
                "ftp|ftp://epg.test/guide.xml",
                "sem-host|https:///sem-host.xml",
                "espaco|https://epg.test/com espaco.xml",
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        pip, "feedback", lambda message, level="info": warnings.append(message)
    )

    assert pip.load_epg_urls() == ["https://epg.test/guide.xml"]
    assert len(warnings) == 3
    assert all("EPG ignorado" in message for message in warnings)


def test_load_epg_urls_filters_exact_profile_groups(project_env):
    (project_env["config"] / "epgs.txt").write_text(
        "br|https://epg.test/br.xml|country/br|Brasil\n"
        "us|https://epg.test/us.xml|country/us|Estados Unidos\n"
        "pluto|https://epg.test/pluto.xml|service/pluto|Pluto\n",
        encoding="utf-8",
    )

    assert pip.load_epg_urls(["country/br", "service/pluto"]) == [
        "https://epg.test/br.xml",
        "https://epg.test/pluto.xml",
    ]
    assert pip.load_epg_urls([]) == []
    assert pip.load_epg_urls() == [
        "https://epg.test/br.xml",
        "https://epg.test/us.xml",
        "https://epg.test/pluto.xml",
    ]


def test_load_filters_treats_invalid_regex_as_literal(project_env, monkeypatch):
    (project_env["config"] / "filters.txt").write_text(
        "# comentário\n[invalido\nadulto\n", encoding="utf-8"
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        pip, "feedback", lambda message, level="info": warnings.append(message)
    )

    patterns = pip.load_filters()

    assert any("regex invalido" in message for message in warnings)
    assert any(p.search("canal [invalido demais") for p in patterns)
    assert any(p.search("CANAL ADULTO") for p in patterns)


def test_catalog_cutover_advance_requires_a_run_id():
    with pytest.raises(ValueError, match="run_id obrigatório"):
        pip.catalog_cutover_advance("   ")


def test_catalog_cutover_advance_refuses_a_rejected_comparison(monkeypatch):
    monkeypatch.setattr(pip, "catalog_export_candidate", lambda _run: {"entries": 10})
    monkeypatch.setattr(
        pip,
        "catalog_compare_candidate",
        lambda _run: {
            "status": "rejected",
            "missing_entries": 2,
            "unexpected_entries": 1,
        },
    )
    promoted: list[str] = []
    monkeypatch.setattr(pip, "catalog_promote", lambda run, **_k: promoted.append(run))

    with pytest.raises(RuntimeError, match="comparação do candidato rejeitada"):
        pip.catalog_cutover_advance("run-1")

    assert promoted == []


def test_catalog_cutover_advance_chains_export_promote_and_activate(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        pip, "catalog_cutover_status", lambda required_runs: {"ready": True}
    )
    monkeypatch.setattr(pip, "catalog_verify", lambda: {"snapshot_valid": True})
    monkeypatch.setattr(
        pip,
        "catalog_export_candidate",
        lambda run: calls.append(f"export:{run}") or {"entries": 42},
    )
    monkeypatch.setattr(
        pip,
        "catalog_compare_candidate",
        lambda run: calls.append(f"compare:{run}") or {"status": "accepted"},
    )
    monkeypatch.setattr(
        pip,
        "catalog_promote",
        lambda run, required_runs, **_kwargs: calls.append(
            f"promote:{run}:{required_runs}"
        ),
    )
    monkeypatch.setattr(
        pip,
        "catalog_activate",
        lambda run, required_runs, **_kwargs: (
            calls.append(f"activate:{run}") or {"candidate_sha256": "abc"}
        ),
    )
    monkeypatch.setattr(pip, "feedback", lambda *_a, **_k: None)

    result = pip.catalog_cutover_advance("run-2", required_runs=3)

    assert result == {
        "run_id": "run-2",
        "status": "advanced",
        "entries": 42,
        "candidate_sha256": "abc",
    }
    assert calls == [
        "export:run-2",
        "compare:run-2",
        "promote:run-2:3",
        "activate:run-2",
    ]


def test_catalog_shadow_degrades_when_the_database_cannot_open(
    project_env, monkeypatch
):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "shadow")
    monkeypatch.setattr(pip, "current_pipeline_run", lambda: pip.PipelineRun.create())

    def explode(_path):
        raise RuntimeError("banco corrompido")

    monkeypatch.setattr(pip, "CatalogStore", explode)
    warnings: list[str] = []
    monkeypatch.setattr(
        pip, "feedback", lambda message, level="info": warnings.append(message)
    )

    with pip.catalog_shadow() as store:
        assert store is None

    assert any("modo sombra indisponivel" in message for message in warnings)


def test_catalog_shadow_is_disabled_by_environment(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")

    with pip.catalog_shadow() as store:
        assert store is None
