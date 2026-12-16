"""AUD-20: uma definição única de resultado para validate, índice e relatórios."""

from __future__ import annotations

import json

import channel_index
import channel_index_build as builder
import control_room_server as crs
import iptv_pipeline
import iptv_quality
import pytest
import run_funnel
import validation_outcome as vo
from iptv_pipeline import validate_playlist

# ------------------------------------------------------------ regras unitárias


@pytest.mark.parametrize(
    ("ok", "detail", "drm", "expected"),
    [
        (True, "ok", False, "functional"),
        (False, "[http] http=404", True, "unsupported_drm"),
        (False, "[unsupported-drm] widevine", False, "unsupported_drm"),
        (False, "[circuit-breaker] host=x", False, "not_tested"),
        (False, "[host-prefilter] amostra morta", False, "not_tested"),
        (False, "[vault] rejeito ate 2026-12-18", False, "not_tested"),
        (False, "probe failure=skipped_host", False, "not_tested"),
        (False, "[http] timeout", False, "transient"),
        (False, "[http] http=503", False, "transient"),
        (False, "[http] http=401", False, "auth_required"),
        (False, "[http] http=403", False, "headers_or_geo_blocked"),
        (False, "[http] http=451", False, "geo_blocked"),
        (False, "[probe] content_invalid", False, "content_invalid"),
        (False, "[hls] segment_http=404", False, "segment_4xx"),
        (False, "[http] http=404", False, "dead_http"),
        (False, "[probe] decoder sem suporte", False, "decoder_failure"),
        (False, "", False, "other_failure"),
    ],
)
def test_classify_is_the_single_table(ok, detail, drm, expected) -> None:
    assert vo.classify(ok, detail, drm=drm) == expected


def test_pipeline_names_are_the_shared_rules() -> None:
    entry = iptv_pipeline.Entry(
        source="fonte",
        source_url="",
        source_group="",
        source_notes="",
        url="http://x.test/a",
        title="Canal",
    )
    for detail in ("[http] timeout", "[circuit-breaker] x", "[http] http=404", "ok"):
        assert iptv_pipeline._is_untested_skip(detail) == vo.is_untested_skip(detail)
        assert iptv_pipeline._is_transient_for_retry(detail) == vo.is_transient(detail)
        assert iptv_pipeline._is_host_down_failure(detail) == vo.is_host_down(detail)
        assert iptv_pipeline._is_inconclusive_failure(detail) == vo.is_inconclusive(
            detail
        )
        assert iptv_pipeline.classify_validation_outcome(
            entry, False, detail
        ) == vo.classify(False, detail)


def test_inconclusive_covers_every_transient_and_the_host_circuit() -> None:
    # A histerese tinha lista própria e deixava estes três caírem na hora.
    for detail in ("[http] http_5xx", "[http] rate-limited", "[transient] x"):
        assert vo.is_transient(detail) and vo.is_inconclusive(detail)
    assert vo.is_inconclusive("[circuit-breaker] host=x")
    assert vo.is_inconclusive("probe failure=skipped_host")
    assert not vo.is_inconclusive("[http] http=404")
    assert not vo.is_inconclusive("[host-prefilter] amostra")


def test_catalog_status_and_loss_reason_follow_the_class() -> None:
    assert vo.catalog_status(True, "ok") == "ok"
    assert vo.catalog_status(False, "[circuit-breaker] x") == "skipped"
    assert vo.catalog_status(False, "[http] timeout") == "failed"
    assert vo.loss_reason("[vault] rejeito") == vo.VAULT_REASON
    assert vo.loss_reason("[http] http=404") == "dead_http"
    assert vo.loss_reason("[circuit-breaker] x") == "not_tested"


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        ({}, 0),
        ({"failure_classes": {"transient": 7}}, 7),
        (
            {
                "failure_classes": {"transient": 7},
                "not_tested_reasons": {"retry_circuit": 3, "vault": 50},
                "transient_unresolved": 2,
            },
            10,
        ),
        # Relatório antigo, sem classes: vale o que foi adiado à 2ª passagem.
        ({"transient_unresolved": 4}, 4),
        ({"failure_classes": "quebrado", "transient_unresolved": "x"}, 0),
    ],
)
def test_transient_total_is_one_number(report, expected) -> None:
    assert vo.transient_total(report) == expected


def test_full_gate_funnel_and_candidate_report_the_same_transient_total() -> None:
    validation = {
        "total_checked": 100,
        "valid": 60,
        "published": 60,
        "failure_classes": {"functional": 60, "transient": 30, "dead_http": 7},
        "not_tested_reasons": {"retry_circuit": 3},
        "not_tested": 3,
        "transient_unresolved": 5,
        "fresh_tested": 97,
        "fresh_valid": 60,
    }
    gate = iptv_quality.full_quality_gate(validation)
    stage = run_funnel._validate_stage(validation)
    assert vo.transient_total(validation) == 33
    assert stage["transitorias"] == 33
    assert stage["transitorias_nao_resolvidas"] == 5
    assert any("33.0%" in error for error in gate["errors"])


# ------------------------------------------- validate e índice, mesma entrada

URLS = {
    "ok-a": "http://a.test/a.m3u8",
    "ok-b": "http://a.test/b.m3u8",
    "morto": "http://b.test/morto.m3u8",
    "lento": "http://c.test/lento.m3u8",
    "segurado": "http://d.test/segurado.m3u8",
}
PROBES = {
    URLS["ok-a"]: (True, "ok"),
    URLS["ok-b"]: (True, "ok"),
    URLS["morto"]: (False, "[http] http=404"),
}
RUN_ID = "run-aud20-indice"


def test_validate_and_index_agree_on_ok_for_the_same_input(
    project_env, monkeypatch, tmp_path
) -> None:
    """O índice conta como funcionando exatamente o que o validate publicou.

    O validate testou 2 ok; publicou 3, porque a histerese segurou um stream
    que já estava publicado e caiu por timeout. O índice tem de mostrar os 3
    funcionando e, para cada falha, o motivo com a classe do validate.
    """
    current = project_env["current"]
    (current / "normalized.m3u").write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-source="fonte",{name}\n{url}\n'
            for name, url in URLS.items()
        ),
        encoding="utf-8",
    )
    # O "segurado" estava no publicado do run anterior.
    iptv_pipeline.FUNCTIONAL_GRACE_PATH.write_text(
        json.dumps(
            {"published": {iptv_pipeline._grace_key(URLS["segurado"]): 1}, "misses": {}}
        ),
        encoding="utf-8",
    )

    def probe(url, *_args, **_kwargs):
        return PROBES.get(url, (False, "[http] timeout"))

    monkeypatch.setattr(iptv_pipeline, "validate_stream", probe)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ACTIVE_DEFERRED_RETRIES", False)
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False)
    monkeypatch.setenv("STREAMWORKS_RUN_ID", RUN_ID)

    report = validate_playlist(use_cache=False, workers=1)
    assert (report["valid"], report["published"]) == (2, 3)
    assert report["failure_classes"] == {
        "functional": 2,
        "dead_http": 1,
        "transient": 2,
    }

    monkeypatch.setattr(crs, "DATA_DIR", iptv_pipeline.DATA_DIR)
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    output = tmp_path / "index.db"
    stats = builder.build(
        current / "normalized.m3u",
        current / "functional.m3u",
        current / "at_risk.m3u",
        tmp_path / "sem-perfis.json",
        output,
        RUN_ID,
    )
    loaded = channel_index.load(output)
    assert loaded is not None
    variants = {v["url"]: v for card in loaded.cards for v in card.variants}
    working = [
        url for url, v in variants.items() if v["health"] in channel_index.WORKING
    ]

    # Mesmo número de "ok": o que o validate publicou.
    assert len(working) == report["published"] == 3
    assert sum(stats["health"].get(h, 0) for h in channel_index.WORKING) == 3
    assert set(working) == {URLS["ok-a"], URLS["ok-b"], URLS["segurado"]}
    # Mesmo motivo: a classe do validate para cada URL que saiu.
    assert (variants[URLS["morto"]]["health"], variants[URLS["morto"]]["reason"]) == (
        "falhou",
        "dead_http",
    )
    assert (variants[URLS["lento"]]["health"], variants[URLS["lento"]]["reason"]) == (
        "falhou",
        "transient",
    )

    # O funil do run lê a saúde por URL do índice e fecha a conta: diferença 0.
    health = run_funnel.load_index_health(output, RUN_ID)
    assert health is not None
    funnel = run_funnel.build_funnel(
        {"run_id": RUN_ID, "stages": {"validate": report}}, index_health=health
    )
    assert funnel["concordancia_ok"] == {
        "validate_publicadas": 3,
        "indice_funcionando": 3,
        "diferenca": 0,
    }


def test_index_health_is_read_only_for_the_same_run(tmp_path) -> None:
    assert run_funnel.load_index_health(tmp_path / "nada.db", RUN_ID) is None
    output = tmp_path / "index.db"
    channel_index.write(output, [], {"run_id": "outro-run", "health_urls": "{}"})
    assert run_funnel.load_index_health(output, RUN_ID) is None
    channel_index.write(output, [], {"run_id": RUN_ID, "health_urls": "quebrado"})
    assert run_funnel.load_index_health(output, RUN_ID) is None
    channel_index.write(output, [], {"run_id": RUN_ID, "health_urls": "[1]"})
    assert run_funnel.load_index_health(output, RUN_ID) is None
    channel_index.write(output, [], {"run_id": RUN_ID})
    assert run_funnel.load_index_health(output, RUN_ID) is None
    channel_index.write(
        output, [], {"run_id": RUN_ID, "health_urls": '{"ok": 4, "instavel": 1}'}
    )
    assert run_funnel.load_index_health(output, RUN_ID) == {"ok": 4, "instavel": 1}


def test_ok_agreement_shows_the_gap_when_the_index_lost_urls() -> None:
    assert vo.ok_agreement(
        {"published": 10}, {"ok": 7, "instavel": 1, "falhou": 5}
    ) == {
        "validate_publicadas": 10,
        "indice_funcionando": 8,
        "diferenca": -2,
    }
