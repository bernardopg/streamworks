"""AUD-51: histórico de falha de fetch e arquivamento de fonte morta.

Fontes, URLs e detalhes de erro são sintéticos.
"""

from __future__ import annotations

import iptv_fetch_health as health
import iptv_pipeline
import pytest


@pytest.mark.parametrize(
    ("detail", "status", "expected"),
    [
        ("http_4xx: http=404", 404, (health.PERMANENT, "http 404")),
        ("http_4xx: http=410", None, (health.PERMANENT, "http 410")),
        ("http_4xx: http=451", "451", (health.PERMANENT, "http 451 (DMCA)")),
        (
            "http=200 type=text/plain | rejeitado: conteúdo não contém playlist",
            200,
            (health.PERMANENT, "resposta sem playlist"),
        ),
        ("http=200 type=text/plain", 200, (health.TRANSIENT, "http 200")),
        ("http_4xx: http=403", 403, (health.TRANSIENT, "http 403")),
        ("http_5xx: http=503", None, (health.TRANSIENT, "http 503")),
        ("timeout", None, (health.TRANSIENT, "rede")),
        (None, None, (health.TRANSIENT, "rede")),
    ],
)
def test_classify_separates_what_never_comes_back(
    detail: object, status: object, expected: tuple[str, str]
) -> None:
    assert health.classify(detail, status) == expected


def test_versioned_file_names_are_recognised() -> None:
    assert health.versioned_name("https://x.test/a/Lista_Brasil_v17.m3u")
    assert health.versioned_name("https://x.test/lista-v2.m3u8?token=1")
    assert not health.versioned_name("https://x.test/lista.m3u")
    assert not health.versioned_name("https://x.test/v17/lista.m3u")
    assert not health.versioned_name(None)


def test_days_count_once_a_day_and_restart_when_the_class_changes() -> None:
    gone = ("alfa", False, "http_4xx: http=404", 404)
    state = health.update({}, [gone], "2026-12-01")
    # Dois fetches no mesmo dia (daily e full) contam um dia só.
    state = health.update(state, [gone], "2026-12-01")
    assert state["alfa"]["days"] == 1
    for day in ("2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"):
        state = health.update(state, [gone], day)
    assert state["alfa"] == {
        "class": health.PERMANENT,
        "reason": "http 404",
        "days": 5,
        "first": "2026-12-01",
        "last": "2026-12-05",
    }
    assert list(health.dead(state, 5)) == ["alfa"]
    assert health.dead(state, 6) == {}
    # Erro transitório no meio recomeça a contagem: o 404 não era definitivo.
    state = health.update(state, [("alfa", False, "timeout", None)], "2026-12-06")
    assert (state["alfa"]["class"], state["alfa"]["days"]) == (health.TRANSIENT, 1)
    assert health.dead(state, 1) == {}
    state = health.update(state, [("alfa", True, "http=200", 200)], "2026-12-07")
    assert state == {}


def test_timeouts_for_days_never_become_dead() -> None:
    state: dict = {}
    for day in range(1, 9):
        state = health.update(
            state, [("beta", False, "timeout", None)], f"2026-12-{day:02d}"
        )
    assert state["beta"]["days"] == 8
    assert health.dead(state, 5) == {}


def test_sources_that_left_the_config_leave_the_state() -> None:
    state = health.update(
        {},
        [("alfa", False, "http=404", 404), ("beta", False, "http=404", 404)],
        "2026-12-01",
    )
    kept = health.update(state, [], "2026-12-02", known=["beta"])
    assert list(kept) == ["beta"]
    # Fonte não observada no dia (pulada por backoff) fica como estava.
    assert kept["beta"]["days"] == 1


def test_clean_state_drops_malformed_rows() -> None:
    row = {"class": "permanent", "reason": "http 404", "days": 3}
    payload = {
        "sources": {
            "ok": row,
            "sem-dias": {"class": "permanent"},
            "texto": {"class": "permanent", "days": "x"},
            "classe": {"class": "outra", "days": 2},
            "lista": [],
            7: row,
        }
    }
    assert health.clean_state(payload) == {
        "ok": {**row, "first": "", "last": ""},
    }
    assert health.clean_state({"sources": []}) == {}
    assert health.clean_state(None) == {}
    assert health.payload({"b": row, "a": row}) == {
        "schema": health.SCHEMA,
        "sources": {"a": row, "b": row},
    }


# -- pipeline ----------------------------------------------------------------


def _dead_state(*names: str, days: int = 5) -> None:
    rows = {
        name: {
            "class": health.PERMANENT,
            "reason": "http 404",
            "days": days,
            "first": "2026-12-01",
            "last": "2026-12-05",
        }
        for name in names
    }
    iptv_pipeline.atomic_write_json(
        iptv_pipeline._fetch_failures_path(), health.payload(rows)
    )


def test_fetch_records_the_failure_class_before_the_cache_recovery(
    project_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = iptv_pipeline.SourceSpec("gone", "https://x.test/gone_v3.m3u", "g")
    fine = iptv_pipeline.SourceSpec("fine", "https://x.test/fine.m3u", "g")
    monkeypatch.setattr(iptv_pipeline, "load_all_fetch_specs", lambda: [gone, fine])
    monkeypatch.setattr(iptv_pipeline, "DEFAULT_ASYNC_HTTP", False)

    def fetch_one(spec, out_dir, timeout, limiter=None, **_kwargs):
        target = out_dir / "g" / f"{spec.name}.m3u"
        if spec.name == "gone":
            return iptv_pipeline._fetch_manifest_entry(
                spec, target, False, "http_4xx: http=404", 0
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("#EXTM3U\n#EXTINF:-1,C\nhttps://s.test/a.m3u8\n")
        return iptv_pipeline._fetch_manifest_entry(
            spec, target, True, "http=200", target.stat().st_size
        )

    monkeypatch.setattr(iptv_pipeline, "fetch_one_source", fetch_one)
    # O F4 "recupera" a fonte do cache; o erro de origem tem de ficar no estado.
    recovered = {"status": "recovered", "detail": "cache reutilizado", "name": "gone"}
    monkeypatch.setattr(
        iptv_pipeline,
        "_recover_failed_fetch",
        lambda spec, target, *_a: {
            **recovered,
            "group": "g",
            "url": spec.url,
            "file": str(target),
            "bytes": 10,
            "lines": 1,
            "mode": spec.mode,
        },
    )
    _dead_state("saiu-da-config")

    iptv_pipeline.fetch_sources(workers=1)

    state = iptv_pipeline.load_fetch_failures()
    assert list(state) == ["gone"]
    assert (state["gone"]["class"], state["gone"]["reason"], state["gone"]["days"]) == (
        health.PERMANENT,
        "http 404",
        1,
    )
    assert "x.test" not in iptv_pipeline._fetch_failures_path().read_text()


def test_dead_fetch_is_suggested_and_archived_with_the_operator_tag(
    project_env, monkeypatch
) -> None:
    sources = iptv_pipeline.CONFIG_DIR / "sources.txt"
    sources.write_text(
        "alfa|https://x.test/alfa_v17.m3u|g|Alfa\n"
        "beta|https://x.test/beta.m3u|g|Beta\n"
        "# gama|https://x.test/gama.m3u|g|Gama (quarentena: 0% valido)\n"
        "delta|https://x.test/delta.m3u|g|Delta\n",
        encoding="utf-8",
    )
    assert iptv_pipeline.suggest_dead_fetch() == []
    # ``gama`` já está comentada e ``fora`` não é fonte configurada.
    _dead_state("alfa", "delta", "gama", "fora")
    _dead_state_days = iptv_pipeline.load_fetch_failures()
    _dead_state_days["delta"]["days"] = 4
    iptv_pipeline.atomic_write_json(
        iptv_pipeline._fetch_failures_path(), health.payload(_dead_state_days)
    )

    suggestions = iptv_pipeline.suggest_dead_fetch()
    assert [
        (s["source"], s["reason"], s["days"], s["versioned"]) for s in suggestions
    ] == [("alfa", "http 404", 5, True)]
    assert iptv_pipeline.apply_dead_fetch_archive([]) == 0
    assert iptv_pipeline.apply_dead_fetch_archive(suggestions, date="2026-12-12") == 1
    lines = sources.read_text(encoding="utf-8").splitlines()
    assert lines[0] == (
        "# [fetch http 404 2026-12-12] alfa|https://x.test/alfa_v17.m3u|g|Alfa"
    )
    assert lines[1:] == [
        "beta|https://x.test/beta.m3u|g|Beta",
        "# gama|https://x.test/gama.m3u|g|Gama (quarentena: 0% valido)",
        "delta|https://x.test/delta.m3u|g|Delta",
    ]
    # A etiqueta é a da AUD-43: o revive automático não enxerga a linha. Toda
    # fonte sondada responde bem, então só a quarentena comum vira candidata.
    monkeypatch.setattr(
        iptv_pipeline,
        "probe_playlist_health",
        lambda url, **_kw: {"url": url, "entries": 10, "success_pct": 100.0},
    )
    assert [c["config_name"] for c in iptv_pipeline.suggest_revival()] == ["gama"]
    # Aplicar de novo não acha a linha ativa: nada muda.
    assert iptv_pipeline.apply_dead_fetch_archive(suggestions) == 0


def _summary(source_health: dict) -> dict:
    history = [
        {"date": f"2026-12-0{day}", "valid": 1000, "total": 1200, "success_rate": 83.0}
        for day in range(1, 6)
    ]
    return iptv_pipeline._performance_summary(
        today="2026-12-05",
        metrics={
            "validated_entries": 1000,
            "checked_entries": 1200,
            "normalized_entries": 1200,
            "logos_accessible": 900,
        },
        history=history,
        source_health=source_health,
    )


def test_known_dead_sources_do_not_degrade_the_run() -> None:
    # 12 de 172 falham (7%): sem a correção o run sai "degraded".
    before = _summary({"fetch_total": 172, "fetch_failed": 12})
    assert before["status"] == "degraded"
    after = _summary(
        {"fetch_total": 172, "fetch_failed": 12, "fetch_failed_permanent": 12}
    )
    assert after["status"] == "healthy"
    codes = {alert["code"]: alert for alert in after["alerts"]}
    assert set(codes) == {"source_fetch_dead"}
    assert codes["source_fetch_dead"]["level"] == "info"
    assert codes["source_fetch_dead"]["message"].startswith("12 fontes com fetch morto")
    # Falha nova, além das conhecidas, continua avisando.
    mixed = _summary(
        {"fetch_total": 172, "fetch_failed": 20, "fetch_failed_permanent": 12}
    )
    assert mixed["status"] == "degraded"
    failures = next(a for a in mixed["alerts"] if a["code"] == "source_fetch_failures")
    assert failures["message"] == "8/172 fontes falharam no fetch"
