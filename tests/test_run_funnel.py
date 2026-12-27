"""AUD-19: funil de URLs, canais e títulos por run, a régua dos benchmarks."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path

import run_funnel

RUN = "run-aaa"


def _report(**stages: object) -> dict:
    return {
        "run_id": RUN,
        "run_kind": "daily",
        "started_at": "2026-12-10T04:00:00+00:00",
        "finished_at": "2026-12-10T06:00:00+00:00",
        "stage_timings": {"validate": {"duration_seconds": 120.5}, "x": "lixo"},
        "stages": stages,
    }


FETCH = {"total": 10, "ok": 7, "recovered": 1, "fail": 1, "backoff_skipped": 1}
MERGE = {
    "catalog_ingest": {"entries": 100},
    "entries": 60,
    "canonical_duplicates": 40,
    "vod": {"kept": 5},
}
NORMALIZE = {
    "entries_in": 60,
    "entries_out": 40,
    "entries_out_total": 45,
    "vod_entries": 5,
    "dropped": 12,
    "dropped_blocked_host": 8,
    "dropped_non_stream": 1,
    "dropped_garbage_title": 1,
    "dropped_country_scope": 3,
    "country_scope": ["br"],
    "country_from_source": 2,
}
VALIDATE = {
    "total_checked": 40,
    "valid": 20,
    "published": 22,
    "not_tested": 11,
    "not_tested_reasons": {
        "vault_rejected": 9,
        "host_circuit": 1,
        "unsupported_drm": 1,
    },
    "failure_classes": {
        "functional": 20,
        "not_tested": 10,
        "unsupported_drm": 1,
        "dead_http": 6,
        "transient": 3,
    },
    "cache_hits": 15,
    "fresh_tested": 15,
    "fresh_valid": 5,
    "transient_unresolved": 4,
    "deferred_retries_attempted": 6,
    "deferred_retries_recovered": 2,
    "hysteresis": {"held": 2},
}


def test_build_funnel_accounts_every_stage() -> None:
    funnel = run_funnel.build_funnel(
        _report(fetch=FETCH, merge=MERGE, normalize=NORMALIZE, validate=VALIDATE)
    )
    stages = {s["stage"]: s for s in funnel["stages"]}

    assert [s["stage"] for s in funnel["stages"]] == [
        "fontes",
        "merge",
        "normalize",
        "validacao",
        "publicacao",
    ]
    assert stages["fontes"]["saida"] == 8
    assert stages["fontes"]["perdas"] == {"falha": 1, "backoff": 1}
    # Duplicata não é perda: fica à parte.
    assert stages["merge"]["perdas_total"] == 0
    assert stages["merge"]["duplicatas"] == 40
    assert stages["normalize"]["perdas"] == {
        "host_bloqueado": 8,
        "fora_do_escopo_de_pais": 3,
        "filtro_ou_repeticao": 2,
        "nao_stream": 1,
        "titulo_invalido": 1,
    }
    assert stages["normalize"]["pais_herdado_da_fonte"] == 2
    assert stages["validacao"]["perdas"] == {
        "nao_testado:vault_rejected": 9,
        "falha:dead_http": 6,
        "inconclusivo": 3,
        "nao_testado:host_circuit": 1,
        "nao_testado:unsupported_drm": 1,
    }
    assert stages["validacao"]["testadas"] == 29
    assert stages["validacao"]["segunda_passagem"] == {"tentadas": 6, "recuperadas": 2}
    assert stages["publicacao"]["segurados_pela_histerese"] == 2
    assert funnel["stage_seconds"] == {"validate": 120.5}
    assert "canais" not in funnel and "titulos" not in funnel


def test_merge_without_ingest_counts_entries_plus_duplicates() -> None:
    funnel = run_funnel.build_funnel(
        _report(merge={"entries": 7, "canonical_duplicates": "3"})
    )
    assert funnel["stages"][0]["entrada"] == 10


def test_bad_numbers_and_missing_stages_do_not_break() -> None:
    funnel = run_funnel.build_funnel(
        {"stages": {"fetch": {"total": "x", "ok": None}, "validate": "lixo"}}
    )
    assert [s["stage"] for s in funnel["stages"]] == ["fontes"]
    assert funnel["stages"][0]["entrada"] == 0
    assert funnel["run_id"] == ""


def test_card_funnel_counts_channels_by_majority_state() -> None:
    cards = [
        {"variants": [{"health": "ok"}, {"health": "falhou"}]},
        {"variants": [{"health": "descansando"}, {"health": "descansando"}]},
        {"variants": [{"health": "falhou"}]},
        {"variants": [{}]},
    ]
    result = run_funnel.card_funnel(cards)
    assert result["cards"] == 4
    assert result["com_variante_ok"] == 1
    assert result["sem_variante_ok"] == {
        "descansando": 1,
        "falhou": 1,
        "desconhecido": 1,
    }
    assert result["variantes"]["descansando"] == 2


def test_title_funnel_counts_distinct_titles_with_year() -> None:
    rows = [
        ("movie", "Ben-Hur (1959)", ""),
        ("movie", "Ben-Hur 1959 HD", ""),
        ("movie", "Ben-Hur (2016)", ""),
        ("episode", "S01E01", "One Piece"),
        ("episode", "S01E02", "One Piece"),
        ("episode", "S01E01", ""),
        ("recording", "Show", ""),
    ]
    result = run_funnel.title_funnel(rows)
    assert result["filmes_distintos"] == 2
    assert result["series_distintas"] == 1
    assert result["itens"] == {"episode": 3, "movie": 3, "recording": 1}


def test_phase_seconds_sums_by_phase_and_skips_broken_rows() -> None:
    phases = [
        {
            "stage": "validate.preflight.batch",
            "started_at": "2026-12-10T05:00:00+00:00",
            "finished_at": "2026-12-10T05:01:00+00:00",
        },
        {
            "stage": "validate.preflight.batch",
            "started_at": "2026-12-10T05:01:00+00:00",
            "finished_at": "2026-12-10T05:01:30+00:00",
        },
        {"stage": "merge", "started_at": "2026-12-10T04:00:00+00:00"},
        {"stage": "x", "started_at": "ontem", "finished_at": "hoje"},
    ]
    assert run_funnel.phase_seconds(phases) == {
        "validate.preflight.batch": {"seconds": 90.0, "n": 2}
    }


def _index(path: Path, run_id: str) -> None:
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute(
            "CREATE TABLE cards (key TEXT, genre TEXT, logo TEXT, variants TEXT)"
        )
        conn.execute("INSERT INTO meta VALUES ('run_id', ?)", (run_id,))
        conn.execute(
            "INSERT INTO cards VALUES ('a', 'abertos', 'https://x/l.png', ?)",
            (json.dumps([{"health": "ok"}]),),
        )
        conn.execute("INSERT INTO cards VALUES ('b', NULL, NULL, NULL)")


def _vod(path: Path) -> None:
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE items (kind TEXT, title TEXT, series_title TEXT)")
        conn.executemany(
            "INSERT INTO items VALUES (?, ?, ?)",
            [("movie", "Filme (2001)", ""), ("episode", "E1", "Série")],
        )


def _data_dir(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    day = data / "reports" / "2026-12-10"
    day.mkdir(parents=True)
    (day / f"run-{RUN}.json").write_text(
        json.dumps(_report(fetch=FETCH, validate=VALIDATE)), encoding="utf-8"
    )
    progress = data / "run-progress"
    progress.mkdir()
    (progress / f"{RUN}.json").write_text(
        json.dumps(
            {
                "phase_timings": [
                    {
                        "stage": "validate",
                        "started_at": "2026-12-10T05:00:00+00:00",
                        "finished_at": "2026-12-10T05:00:10+00:00",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return data


def test_cli_writes_funnel_next_to_run_report(tmp_path: Path, capsys) -> None:
    data = _data_dir(tmp_path)
    _index(data / "channel_index.db", RUN)
    vod = tmp_path / "vod.db"
    _vod(vod)

    assert run_funnel.main([RUN, "--data-dir", str(data), "--vod-db", str(vod)]) == 0

    out = data / "reports" / "2026-12-10" / f"funnel-{RUN}.json"
    funnel = json.loads(out.read_text(encoding="utf-8"))
    assert funnel["canais"]["cards"] == 2
    assert funnel["canais"]["com_variante_ok"] == 1
    assert funnel["canais"]["sem_variante_ok"] == {"sem_variantes": 1}
    assert funnel["titulos"]["filmes_distintos"] == 1
    # PIPE-08: o vod.db deste teste não tem as tabelas de título, então só o
    # linear entra; o card sem variante boa fica fora do denominador.
    assert set(funnel["consumo"]) == {"linear"}
    assert funnel["consumo"]["linear"]["canais"] == 1
    assert funnel["phase_seconds"] == {"validate": {"seconds": 10.0, "n": 1}}
    latest = data / "run-state" / "latest-funnel-daily.json"
    assert json.loads(latest.read_text(encoding="utf-8")) == funnel
    assert str(out) in capsys.readouterr().out


def test_cli_stdout_skips_index_of_another_run(tmp_path: Path, capsys) -> None:
    data = _data_dir(tmp_path)
    _index(data / "channel_index.db", "outro-run")

    assert run_funnel.main([RUN, "--data-dir", str(data), "--stdout"]) == 0

    funnel = json.loads(capsys.readouterr().out)
    assert "canais" not in funnel
    assert "consumo" not in funnel
    assert not list((data / "reports").glob("*/funnel-*.json"))


def test_cli_finds_vod_reports_and_tolerates_missing_files(tmp_path: Path) -> None:
    data = tmp_path / "data"
    day = data / "vod-reports" / "2026-12-07"
    day.mkdir(parents=True)
    report = {"run_id": "vod-1", "run_kind": "vod", "stages": {"validate": VALIDATE}}
    (day / "run-vod-1.json").write_text(json.dumps(report), encoding="utf-8")
    (data / "run-progress").mkdir()
    (data / "run-progress" / "vod-1.json").write_text("[]", encoding="utf-8")

    assert run_funnel.main(["vod-1", "--data-dir", str(data), "--vod-db", "x.db"]) == 0

    funnel = json.loads((day / "funnel-vod-1.json").read_text(encoding="utf-8"))
    assert funnel["run_kind"] == "vod"
    assert funnel["phase_seconds"] == {}
    assert "titulos" not in funnel
    assert (data / "run-state" / "latest-funnel-vod.json").is_file()


def test_cli_without_report_fails(tmp_path: Path, capsys) -> None:
    assert run_funnel.main(["nada", "--data-dir", str(tmp_path)]) == 1
    assert "não encontrado" in capsys.readouterr().err
    assert run_funnel.load_phases(tmp_path, "nada") == []


def test_funnel_closes_entrada_equals_saida_plus_perdas() -> None:
    """Cada degrau com perda fecha: nada é contado duas vezes nem some."""
    funnel = run_funnel.build_funnel(
        _report(fetch=FETCH, normalize=NORMALIZE, validate=VALIDATE)
    )
    stages = {s["stage"]: s for s in funnel["stages"]}
    for name in ("fontes", "validacao"):
        stage = stages[name]
        assert stage["entrada"] == stage["saida"] + stage["perdas_total"], name
    normalize = stages["normalize"]
    assert normalize["entrada"] == (
        normalize["saida"] + normalize["perdas_total"] + normalize["vod_separado"]
    )


def test_streamworks_cli_funnel_uses_pipeline_data_dir(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import iptv_ops
    import iptv_pipeline

    data = _data_dir(tmp_path)
    vod = tmp_path / "vod.db"
    _vod(vod)
    monkeypatch.setattr(iptv_pipeline, "DATA_DIR", data)

    assert iptv_ops.main(["funnel", RUN, "--vod-db", str(vod), "--stdout"]) == 0
    assert '"filmes_distintos": 1' in capsys.readouterr().out
    assert iptv_ops.main(["funnel", RUN]) == 0
    assert (data / "reports" / "2026-12-10" / f"funnel-{RUN}.json").is_file()
    assert iptv_ops.main(["funnel", "sem-relatorio"]) == 1


def test_script_prints_help_without_running_job(monkeypatch, capsys):
    import runpy
    import sys
    import pytest

    monkeypatch.setattr(sys, "argv", [run_funnel.__file__, "--help"])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(run_funnel.__file__, run_name="__main__")
    assert result.value.code == 0
    assert "--help" in capsys.readouterr().out
