"""Bordas do exportador direto do catálogo (reidratação a partir do snapshot)."""

from __future__ import annotations

import pytest

import iptv_pipeline
from iptv_catalog import CatalogStore, PipelineRun


def _entry(url: str, **overrides) -> iptv_pipeline.Entry:
    values = {
        "source": "fonte",
        "source_url": "https://source.example/list.m3u",
        "source_group": "grupo",
        "source_notes": "",
        "url": url,
        "title": "Canal",
        "attrs": {"tvg-id": "canal"},
    }
    values.update(overrides)
    return iptv_pipeline.Entry(**values)


def _record(project_env, run, entries):
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        catalog.upsert_run(run, status="completed")
        for ordinal, entry in enumerate(entries, 1):
            catalog.record_entry(run, entry, ordinal)
            catalog.record_validation(run, entry, True, "ok", None, False)


def _snapshot(project_env, body: str):
    folder = project_env["tmp"] / "snapshot"
    folder.mkdir(exist_ok=True)
    folder.joinpath("normalized.m3u").write_text("#EXTM3U\n" + body, encoding="utf-8")
    return folder


@pytest.fixture
def candidates(project_env, monkeypatch):
    folder = project_env["tmp"] / "candidates"
    monkeypatch.setattr(iptv_pipeline, "CANDIDATES_DIR", folder)
    return folder


def test_snapshot_with_two_urls_for_the_same_credential_key_is_rejected(
    project_env,
):
    # Mesma credencial e mesmo endpoint saneado, tokens diferentes: o resolvedor
    # não saberia qual URL reidratar e falha fechado.
    path = _snapshot(
        project_env,
        "#EXTINF:-1,A\nhttp://u:p@a.example/x.m3u8?token=1\n"
        "#EXTINF:-1,B\nhttp://u:p@a.example/x.m3u8?token=2\n",
    ).joinpath("normalized.m3u")
    with pytest.raises(RuntimeError, match="ambíguo"):
        iptv_pipeline._catalog_snapshot_url_index(path)


def test_run_without_validations_cannot_be_exported(project_env, candidates):
    run = PipelineRun.create([])
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        catalog.upsert_run(run, status="completed")
    snapshot = _snapshot(project_env, "")
    with pytest.raises(ValueError, match="sem validações"):
        iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)


def test_richest_origin_of_a_variant_wins_the_export(project_env, candidates):
    run = PipelineRun.create([])
    url = "https://example.test/live.m3u8"
    rich = _entry(
        url,
        source="fonte-rica",
        attrs={"tvg-id": "canal", "tvg-country": "BR", "tvg-language": "pt"},
    )
    plain = _entry(url, source="fonte-simples")
    # A origem rica vem primeiro: a segunda, mais pobre, perde o desempate.
    _record(project_env, run, [rich, plain])
    snapshot = _snapshot(project_env, f"#EXTINF:-1,Canal\n{url}\n")

    result = iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)

    assert result["entries"] == 1
    rendered = (candidates / run.run_id / "normalized.m3u").read_text(encoding="utf-8")
    assert 'iptv-source="fonte-rica"' in rendered
    assert 'tvg-country="BR"' in rendered
    assert "fonte-simples" not in rendered


def test_validated_variant_outside_rendered_origins_fails_closed(
    project_env, candidates
):
    run = PipelineRun.create([])
    rendered = _entry(
        "https://example.test/a.m3u8",
        source_url=f"catalog-normalized-rendered://{run.run_id}",
        raw_extinf='#EXTINF:-1 tvg-id="canal",Canal',
    )
    raw_only = _entry("https://example.test/b.m3u8", title="Outro")
    _record(project_env, run, [rendered, raw_only])
    snapshot = _snapshot(
        project_env,
        f"#EXTINF:-1,Canal\n{rendered.url}\n#EXTINF:-1,Outro\n{raw_only.url}\n",
    )
    # Com origem renderizada no run, só ela vale; a variante validada que não
    # passou pela renderização não tem proveniência exportável.
    with pytest.raises(RuntimeError, match="sem proveniência exportável"):
        iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)


def test_export_rehydrates_attribute_and_extra_urls_from_snapshot(
    project_env, candidates
):
    run = PipelineRun.create([])
    url = "https://example.test/rendered.m3u8"
    logo = "https://logo.example/l.png?token=segredo"
    referrer = "#EXTVLCOPT:http-referrer=https://ref.example/p?token=segredo"
    epg = "https://epg.example/guia.xml"
    license_line = "#KODIPROP:license=https://lic.example/k?token=z"
    raw_extinf = f'#EXTINF:-1 tvg-id="canal" tvg-logo="{logo}" url-tvg="{epg}",Canal'
    entry = _entry(
        url,
        source_url=f"catalog-normalized-rendered://{run.run_id}",
        attrs={"tvg-id": "canal", "tvg-logo": logo, "url-tvg": epg},
        extra=["#EXTVLCOPT:http-user-agent=Agent", referrer],
        raw_extinf=raw_extinf,
    )
    _record(project_env, run, [entry])
    # O snapshot traz um extra com URL que o catálogo nunca registrou: ele não
    # tem par saneado e não é inventado na exportação.
    snapshot = _snapshot(
        project_env,
        f"{raw_extinf}\n#EXTVLCOPT:http-user-agent=Agent\n{referrer}\n"
        f"{license_line}\n{url}\n",
    )
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        stored = catalog.connection.execute(
            "SELECT raw_attrs_json, raw_extra_json FROM stream_origins_full"
        ).fetchone()
    # O catálogo guarda só a forma saneada; o segredo vive apenas no snapshot.
    assert "segredo" not in stored["raw_attrs_json"]
    assert "segredo" not in stored["raw_extra_json"]

    iptv_pipeline.catalog_export_candidate(run.run_id, snapshot_dir=snapshot)

    rendered = (candidates / run.run_id / "normalized.m3u").read_text(encoding="utf-8")
    assert f'tvg-logo="{logo}"' in rendered
    assert f'url-tvg="{epg}"' in rendered
    assert referrer in rendered
    assert "lic.example" not in rendered
    assert "#EXTVLCOPT:http-user-agent=Agent" in rendered


def test_stability_stats_need_a_completed_validated_run(project_env):
    assert iptv_pipeline.catalog_stability_stats() == {}
    run = PipelineRun.create([])
    with CatalogStore(project_env["data"] / "catalog.db") as catalog:
        # Run concluído, mas sem nenhuma validação: fora da janela.
        catalog.upsert_run(run, status="completed")
    assert iptv_pipeline.catalog_stability_stats() == {}
