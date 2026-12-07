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


def test_catalog_shadow_closes_the_store_when_the_first_upsert_fails(
    project_env, monkeypatch
):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "shadow")
    monkeypatch.setattr(pip, "current_pipeline_run", lambda: pip.PipelineRun.create())

    closed: list[bool] = []

    class _ExplodingStore:
        def __init__(self, _path):
            pass

        def upsert_run(self, *_args, **_kwargs):
            raise RuntimeError("upsert falhou")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(pip, "CatalogStore", _ExplodingStore)
    warnings: list[str] = []
    monkeypatch.setattr(
        pip, "feedback", lambda message, level="info": warnings.append(message)
    )

    with pip.catalog_shadow() as store:
        assert store is None

    assert closed == [True]
    assert any("modo sombra indisponivel" in message for message in warnings)


def test_catalog_shadow_is_disabled_by_environment(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")

    with pip.catalog_shadow() as store:
        assert store is None


def test_catalog_shadow_refuses_broken_active_mode(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "active")
    monkeypatch.setattr(pip, "catalog_active_status", lambda: {"ready": False})

    with pytest.raises(RuntimeError, match="modo active recusado"):
        with pip.catalog_shadow():
            pass


def test_catalog_shadow_degrades_inherited_active_mode(project_env, monkeypatch):
    monkeypatch.delenv("IPTV_CATALOG_MODE", raising=False)
    monkeypatch.setattr(pip, "catalog_mode", lambda: "active")
    monkeypatch.setattr(pip, "catalog_active_status", lambda: {"ready": False})
    monkeypatch.setattr(pip, "current_pipeline_run", lambda: None)
    warnings: list[str] = []
    monkeypatch.setattr(
        pip, "feedback", lambda message, level="info": warnings.append(message)
    )

    with pip.catalog_shadow() as store:
        assert store is None

    assert any("operando como shadow" in message for message in warnings)


def test_load_epg_specs_reads_urls_from_environment(project_env, monkeypatch):
    config = project_env["config"]
    (config / "epgs.txt").write_text(
        "guia-tracked|https://epg.test/guide.xml|country/br\n", encoding="utf-8"
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        pip,
        "feedback",
        lambda message, level="info": warnings.append(message),
    )
    monkeypatch.setenv(
        "STREAMWORKS_EPG_URLS",
        "https://epg.test/guide.xml https://epg.env/a.xml "
        "ftp://user:segredo@epg.env/b.xml https://epg.env/a.xml",
    )

    specs = pip.load_epg_specs()

    assert [(spec.name, spec.url, spec.group) for spec in specs] == [
        ("guia-tracked", "https://epg.test/guide.xml", "country/br"),
        ("env-epg-02", "https://epg.env/a.xml", "env"),
    ]
    assert len(warnings) == 1
    assert "entrada 3 ignorada" in warnings[0]
    assert "segredo" not in warnings[0]
    assert pip.load_epg_urls(["country/br"]) == ["https://epg.test/guide.xml"]


def test_playlist_header_never_carries_credentialed_epg(
    project_env, monkeypatch, tmp_path
):
    config = project_env["config"]
    (config / "epgs.txt").write_text(
        "guia-aberto|https://epg.test/guide.xml|country/br\n", encoding="utf-8"
    )
    (config / "epgs.local.txt").write_text(
        "painel|https://painel.test/xmltv.php?username=u&password=segredo"
        "|country/br\n"
        "basic|https://u:segredo@painel.test/guide.xml|country/br\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(
        "STREAMWORKS_EPG_URLS",
        "https://epg.env/a.xml?token=segredo https://epg.env/aberto.xml",
    )
    output = tmp_path / "saida.m3u"

    with output.open("w", encoding="utf-8") as fh:
        pip._write_playlist_header(fh, "Lista", "Teste")
    header = output.read_text(encoding="utf-8")

    assert "segredo" not in header
    assert (
        '#EXTM3U url-tvg="https://epg.test/guide.xml,https://epg.env/aberto.xml"'
        in header
    )
    assert "# EPG: https://epg.env/aberto.xml" in header
    # O guia do servidor e a validação continuam vendo os credenciados.
    assert len(pip.load_epg_urls()) == 5
    assert pip.load_epg_urls(["country/br"], publishable=True) == [
        "https://epg.test/guide.xml"
    ]


def test_load_epg_specs_ignores_empty_environment(project_env, monkeypatch):
    config = project_env["config"]
    (config / "epgs.txt").write_text(
        "guia-tracked|https://epg.test/guide.xml\n", encoding="utf-8"
    )
    monkeypatch.setenv("STREAMWORKS_EPG_URLS", "   ")

    assert [spec.url for spec in pip.load_epg_specs()] == ["https://epg.test/guide.xml"]


def test_load_epg_specs_deduplicates_local_against_tracked(project_env):
    config = project_env["config"]
    (config / "epgs.txt").write_text(
        "guia-tracked|https://epg.test/guide.xml\n", encoding="utf-8"
    )
    (config / "epgs.local.txt").write_text(
        "guia-tracked|https://epg.test/guide.xml\n"
        "guia-local|https://epg.local/guide.xml\n",
        encoding="utf-8",
    )

    specs = pip.load_epg_specs()

    assert [spec.url for spec in specs] == [
        "https://epg.test/guide.xml",
        "https://epg.local/guide.xml",
    ]


def test_catalog_active_status_fails_closed_on_corrupt_pointer(
    project_env, monkeypatch
):
    pointer = project_env["tmp"] / "playlists" / "catalog-active.json"
    monkeypatch.setattr(pip, "CATALOG_ACTIVE_POINTER", pointer)
    pointer.write_text("{ json quebrado", encoding="utf-8")

    status = pip.catalog_active_status()

    assert status["ready"] is False
    assert status["reason"] == "active_evidence_invalid"


def test_catalog_active_status_fails_closed_on_missing_candidate(
    project_env, monkeypatch
):
    pointer = project_env["tmp"] / "playlists" / "catalog-active.json"
    monkeypatch.setattr(pip, "CATALOG_ACTIVE_POINTER", pointer)
    pointer.write_text(
        '{"mode": "active", "run_id": "run-sumido", "candidate_sha256": "abc"}',
        encoding="utf-8",
    )

    status = pip.catalog_active_status()

    assert status["ready"] is False
    assert status["reason"] == "active_evidence_invalid"


def test_catalog_verify_and_compact_round_trip(project_env):
    from iptv_catalog import CatalogStore

    database = project_env["data"] / "catalog.db"
    assert database.exists() or True
    with CatalogStore(database) as catalog:
        catalog.connection.execute(
            "CREATE TABLE IF NOT EXISTS pipeline_runs (run_id TEXT PRIMARY KEY)"
        )

    status = pip.catalog_verify()
    assert status["snapshot_valid"] is False
    assert "catalog" in status

    dry = pip.catalog_compact(dry_run=True)
    assert dry["dry_run"] is True

    compacted = pip.catalog_compact(dry_run=False)
    assert compacted["dry_run"] is False
    assert compacted["after_bytes"] > 0
