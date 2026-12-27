"""AUD-42: histórico de runs no host que só recebe a publicação.

Desde 2026-12-05 o cálculo roda na máquina de cálculo e o host só recebe o
publish. A aba Execuções do host ficou com um daily "em execução" desde a
migração e sem os runs novos: os ``run-<id>.json`` não iam ao host, os
resultados só existiam no log (que fica na máquina de cálculo) e a ativação
manual do host era desfeita no ciclo seguinte do publish.

Fixtures sintéticas em ``tmp_path``; nada do ``data/`` real.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from pathlib import Path

import pytest

import control_room_server as crs
import iptv_pipeline
from test_control_room_http_endpoints import _get, _post, server_for

CI_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

import run_state  # noqa: E402

SUMMARY = (
    "[info] validate: concluido total={t} valid={v} publicados={p} "
    "invalid={i} cache_hits={c}\n"
)
RESULTS = {"total": 90, "valid": 70, "published": 65, "invalid": 20, "cache_hits": 5}


def _summary(**values: int) -> str:
    return SUMMARY.format(**values)


# ── run_state.py finish ────────────────────────────────────────────────────


def test_finish_records_last_validation_summary_from_log(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "pipeline-2026-12-11.log"
    log.parent.mkdir()
    log.write_text("início\n", encoding="utf-8")
    run_state.record_start(
        tmp_path,
        run_id="r1",
        kind="daily",
        preset="sweet-daily",
        slot="s",
        log=str(log),
    )
    with log.open("a", encoding="utf-8") as handle:
        handle.write(_summary(t=10, v=5, p=5, i=5, c=0))
        handle.write("x" * 1000 + "\n")
        handle.write(_summary(t=90, v=70, p=65, i=20, c=5))
        handle.write("fim\n")

    payload = run_state.record_finish(
        tmp_path, run_id="r1", status="completed", exit_code=0
    )

    assert payload["results"] == RESULTS
    stored = json.loads(run_state.state_path(tmp_path, "r1").read_text("utf-8"))
    assert stored["results"] == RESULTS
    latest = tmp_path / "data" / "run-state" / "latest-daily.json"
    assert json.loads(latest.read_text("utf-8"))["results"] == RESULTS


def test_finish_cli_records_results_from_relative_log(tmp_path: Path) -> None:
    """O subcomando ``finish`` dos runners grava o mesmo ``results``."""
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "full-r2.log").write_text(
        _summary(t=90, v=70, p=65, i=20, c=5), encoding="utf-8"
    )
    script = str(CI_TOOLS / "run_state.py")
    base = [sys.executable, script, "--root", str(tmp_path)]
    subprocess.run(
        [*base, "start", "--run-id", "r2", "--kind", "full", "--preset", "p"]
        + ["--slot", "s", "--log", "logs/full-r2.log"],
        check=True,
        capture_output=True,
    )
    # O resumo escrito antes do start não é deste run: o start mede o log e
    # o finish só lê o que veio depois.
    with (tmp_path / "logs" / "full-r2.log").open("a", encoding="utf-8") as handle:
        handle.write(_summary(t=1, v=1, p=1, i=0, c=1))
    subprocess.run(
        [*base, "finish", "--run-id", "r2", "--status", "completed"]
        + ["--exit-code", "0"],
        check=True,
        capture_output=True,
    )
    stored = json.loads(run_state.state_path(tmp_path, "r2").read_text("utf-8"))
    assert stored["results"] == {
        "total": 1,
        "valid": 1,
        "published": 1,
        "invalid": 0,
        "cache_hits": 1,
    }


def test_finish_ignores_summary_of_previous_run_in_shared_daily_log(
    tmp_path: Path,
) -> None:
    """O log do daily é um por dia: um run pulado não herda o resumo anterior."""
    log = tmp_path / "logs" / "pipeline-2026-12-11.log"
    log.parent.mkdir()
    log.write_text(_summary(t=90, v=70, p=65, i=20, c=5), encoding="utf-8")
    run_state.record_start(
        tmp_path, run_id="r3", kind="daily", preset="p", slot="s", log=str(log)
    )
    # O start repetido (espera do lock) não move o início do run no log.
    with log.open("a", encoding="utf-8") as handle:
        handle.write("aguardando o lock\n")
    again = run_state.record_start(
        tmp_path, run_id="r3", kind="daily", preset="p", slot="s", log=str(log)
    )
    assert again["log_offset"] == len(_summary(t=90, v=70, p=65, i=20, c=5))
    with log.open("a", encoding="utf-8") as handle:
        handle.write("pipeline ignorado: outra execução está ativa\n")

    payload = run_state.record_finish(
        tmp_path, run_id="r3", status="skipped", exit_code=75
    )

    assert "results" not in payload


def test_skipped_run_ignores_summary_written_while_it_waited(tmp_path: Path) -> None:
    """Revisão AUD-42: quem segura o lock escreve no mesmo log durante a espera."""
    log = tmp_path / "logs" / "pipeline-2026-12-11.log"
    log.parent.mkdir()
    log.write_text("daily A em andamento\n", encoding="utf-8")
    run_state.record_start(
        tmp_path, run_id="wait-b", kind="daily", preset="p", slot="s", log=str(log)
    )
    run_state.record_lock_wait(tmp_path, run_id="wait-b", holder="daily A")
    # O daily A termina e grava o resumo dele depois do offset de B.
    with log.open("a", encoding="utf-8") as handle:
        handle.write(_summary(t=9, v=8, p=7, i=1, c=0))

    payload = run_state.record_finish(
        tmp_path, run_id="wait-b", status="skipped", exit_code=75, reason="lock_timeout"
    )

    assert "results" not in payload


def test_lock_acquired_moves_offset_past_the_holder_summary(tmp_path: Path) -> None:
    """Run que esperou e falhou antes de validar não herda o resumo do outro."""
    log = tmp_path / "logs" / "pipeline-2026-12-11.log"
    log.parent.mkdir()
    log.write_text("daily A em andamento\n", encoding="utf-8")
    run_state.record_start(
        tmp_path, run_id="wait-c", kind="daily", preset="p", slot="s", log=str(log)
    )
    run_state.record_lock_wait(tmp_path, run_id="wait-c", holder="daily A")
    with log.open("a", encoding="utf-8") as handle:
        handle.write(_summary(t=9, v=8, p=7, i=1, c=0))

    acquired = run_state.record_lock_wait(tmp_path, run_id="wait-c", waited_s=120)
    assert acquired["log_offset"] == log.stat().st_size
    with log.open("a", encoding="utf-8") as handle:
        handle.write("fetch falhou\n")
    failed = run_state.record_finish(
        tmp_path, run_id="wait-c", status="failed", exit_code=1
    )
    assert "results" not in failed

    # Mesmo cenário, agora o run valida: o resumo é o dele.
    run_state.record_start(
        tmp_path, run_id="wait-d", kind="daily", preset="p", slot="s", log=str(log)
    )
    run_state.record_lock_wait(tmp_path, run_id="wait-d", waited_s=0)
    with log.open("a", encoding="utf-8") as handle:
        handle.write(_summary(t=50, v=40, p=38, i=10, c=3))
    done = run_state.record_finish(
        tmp_path, run_id="wait-d", status="completed", exit_code=0
    )
    assert done["results"] == {
        "total": 50,
        "valid": 40,
        "published": 38,
        "invalid": 10,
        "cache_hits": 3,
    }


def test_finish_without_log_or_summary_records_no_results(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "sem-resumo.log"
    log.parent.mkdir()
    run_state.record_start(
        tmp_path, run_id="sem", kind="daily", preset="p", slot="s", log=str(log)
    )
    # Log que não existia no start nasce com o run.
    assert (
        json.loads(run_state.state_path(tmp_path, "sem").read_text("utf-8"))[
            "log_offset"
        ]
        == 0
    )
    log.write_text("validate: concluido total=abc\nfalhou antes\n", encoding="utf-8")
    run_state.record_start(tmp_path, run_id="nolog", kind="full", preset="p", slot="s")
    run_state.record_start(
        tmp_path,
        run_id="gone",
        kind="vod",
        preset="p",
        slot="s",
        log=str(tmp_path / "outra" / "sumiu.log"),
    )

    for run_id in ("sem", "nolog", "gone"):
        payload = run_state.record_finish(
            tmp_path, run_id=run_id, status="failed", exit_code=1
        )
        assert "results" not in payload
        stored = json.loads(run_state.state_path(tmp_path, run_id).read_text("utf-8"))
        assert stored["status"] == "failed"
        assert "results" not in stored


def test_parse_log_results_reads_only_the_tail(tmp_path: Path, monkeypatch) -> None:
    log = tmp_path / "big.log"
    log.write_text(
        _summary(t=1, v=1, p=1, i=0, c=0) + "y" * 200 + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(run_state, "RESULTS_TAIL_BYTES", 100)
    assert run_state.parse_log_results(tmp_path, str(log)) is None
    # Offset além do fim (log trocado): vale só o fim, sem quebrar.
    assert run_state.parse_log_results(tmp_path, str(log), 10**9) is None
    monkeypatch.setattr(run_state, "RESULTS_TAIL_BYTES", 10_000)
    assert run_state.parse_log_results(tmp_path, str(log), 10**9) == {
        "total": 1,
        "valid": 1,
        "published": 1,
        "invalid": 0,
        "cache_hits": 0,
    }
    assert run_state.parse_log_results(tmp_path, "") is None


def test_parse_log_results_survives_unreadable_log(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("como root o arquivo continua legível")
    log = tmp_path / "logs" / "trancado.log"
    log.parent.mkdir()
    log.write_text(_summary(t=1, v=1, p=1, i=0, c=0), encoding="utf-8")
    log.chmod(0)
    try:
        assert run_state.parse_log_results(tmp_path, str(log)) is None
    finally:
        log.chmod(0o644)


def test_log_size_tolerates_log_vanishing(tmp_path: Path, monkeypatch) -> None:
    """Log apagado entre achar e medir: o start segue, com offset 0."""
    monkeypatch.setattr(run_state, "_log_path", lambda root, log: tmp_path / "x.log")
    assert run_state._log_size(tmp_path, "x.log") is None
    payload = run_state.record_start(
        tmp_path, run_id="v", kind="daily", preset="p", slot="s", log="x.log"
    )
    assert payload["log_offset"] == 0


# ── full_run_history ───────────────────────────────────────────────────────


def _history_env(tmp_path: Path, monkeypatch) -> Path:
    data = tmp_path / "data"
    (data / "run-state").mkdir(parents=True)
    monkeypatch.setattr(iptv_pipeline, "DATA_DIR", data)
    monkeypatch.setattr(iptv_pipeline, "ROOT", tmp_path)
    return data / "run-state"


def _write_state(state_dir: Path, run_id: str, **fields: object) -> None:
    payload = {"run_id": run_id, "kind": "daily", "preset": "p", **fields}
    (state_dir / f"run-{run_id}.json").write_text(json.dumps(payload), "utf-8")


def _rows() -> dict[str, dict[str, object]]:
    return {str(row["run_id"]): row for row in iptv_pipeline.full_run_history()}


def test_history_uses_state_results_without_log(tmp_path: Path, monkeypatch) -> None:
    """No host não há log: os resultados vêm do run-state publicado."""
    state_dir = _history_env(tmp_path, monkeypatch)
    _write_state(
        state_dir,
        "pub",
        status="completed",
        started_at="2026-12-11T03:00:00+00:00",
        log="/opt/streamworks/logs/pipeline-2026-12-11.log",
        results=RESULTS,
    )
    # Resultado parcial ou com bool não serve; volta ao log, que aqui existe.
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "full-partial.log").write_text(
        _summary(t=3, v=2, p=2, i=1, c=0), encoding="utf-8"
    )
    _write_state(
        state_dir,
        "partial",
        status="completed",
        started_at="2026-12-10T03:00:00+00:00",
        log="full-partial.log",
        results={"total": 3, "valid": True},
    )
    _write_state(
        state_dir,
        "bogus",
        status="completed",
        started_at="2026-12-09T03:00:00+00:00",
        results="90",
    )

    rows = _rows()

    assert rows["pub"]["results"] == RESULTS
    assert rows["partial"]["results"] == {
        "total": 3,
        "valid": 2,
        "published": 2,
        "invalid": 1,
        "cache_hits": 0,
    }
    assert rows["bogus"]["results"] is None


def test_history_marks_stale_running_run_as_interrupted(
    tmp_path: Path, monkeypatch
) -> None:
    state_dir = _history_env(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    old = (now - timedelta(hours=150, minutes=20)).isoformat(timespec="seconds")
    recent = (now - timedelta(hours=2)).isoformat(timespec="seconds")
    _write_state(
        state_dir,
        "ghost",
        status="running",
        started_at=old,
        lock_wait={"holder": "full"},
    )
    _write_state(state_dir, "live", status="running", started_at=recent)
    _write_state(state_dir, "bad-date", status="running", started_at="ontem")
    _write_state(state_dir, "no-date", status="running")
    _write_state(
        state_dir,
        "done",
        status="failed",
        started_at=old,
        reason="exit 1",
    )
    before = (state_dir / "run-ghost.json").read_bytes()

    rows = _rows()

    assert rows["ghost"]["status"] == "interrupted"
    assert rows["ghost"]["reason"] == "sem conclusão há 150h"
    assert rows["ghost"]["lock_wait"] is None
    assert rows["live"]["status"] == "running"
    assert rows["live"]["reason"] is None
    assert rows["bad-date"]["status"] == "running"
    assert rows["no-date"]["status"] == "running"
    # Terminal antigo fica como está, com o próprio motivo.
    assert rows["done"]["status"] == "failed"
    assert rows["done"]["reason"] == "exit 1"
    # Somente leitura: o arquivo do run não muda.
    assert (state_dir / "run-ghost.json").read_bytes() == before


def test_history_stale_deadline_follows_env(tmp_path: Path, monkeypatch) -> None:
    state_dir = _history_env(tmp_path, monkeypatch)
    started = datetime.now(timezone.utc) - timedelta(hours=3, minutes=5)
    # Sem fuso: lido como UTC.
    naive = started.replace(tzinfo=None).isoformat(timespec="seconds")
    _write_state(state_dir, "short", status="running", started_at=naive)

    monkeypatch.setenv("IPTV_RUN_STALE_HOURS", "2.5")
    assert _rows()["short"]["status"] == "interrupted"
    assert _rows()["short"]["reason"] == "sem conclusão há 3h"

    for value in ("abc", "0", "-1"):
        monkeypatch.setenv("IPTV_RUN_STALE_HOURS", value)
        assert _rows()["short"]["status"] == "running"


# ── publish_only_host e rotas /api/run-history ─────────────────────────────


def _mark_publish_target(role: str = "publish-target") -> Path:
    marker = iptv_pipeline.DATA_DIR / "run-state" / "publish-source.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            {
                "schema": "streamworks-publish-source/v1",
                "role": role,
                "recorded_at": "2026-12-11T10:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    return marker


def test_publish_only_host_reads_marker() -> None:
    assert iptv_pipeline.publish_only_host() is False
    marker = _mark_publish_target(role="compute")
    assert iptv_pipeline.publish_only_host() is False
    marker.write_text("[]", encoding="utf-8")
    assert iptv_pipeline.publish_only_host() is False
    marker.write_text("{quebrado", encoding="utf-8")
    assert iptv_pipeline.publish_only_host() is False
    _mark_publish_target()
    assert iptv_pipeline.publish_only_host() is True


def test_hint_names_the_real_rollback_command() -> None:
    import iptv_ops

    parser = iptv_ops.build_parser()
    args = parser.parse_args(["snapshot-rollback", "--run-id", "abc", "--apply"])
    assert args.run_id == "abc" and args.apply is True
    hint = iptv_pipeline.PUBLISH_ONLY_ACTIVATE_HINT
    assert "snapshot-rollback --run-id <id> --apply" in hint
    # O Hub mostra o texto puro: crase de Markdown apareceria na tela.
    assert "`" not in hint
    # A dica aponta para a doc, que traz o comando completo do contêiner.
    doc = (
        Path(__file__).resolve().parents[1] / "docs/operations/docker-local.md"
    ).read_text(encoding="utf-8")
    assert "docs/operations/docker-local.md" in hint
    assert (
        "/opt/streamworks/.venv/bin/streamworks snapshot-rollback --run-id <id> --apply"
        in doc
    )


def test_run_history_get_reports_activation_capability(monkeypatch) -> None:
    monkeypatch.setattr(crs, "full_run_history", lambda limit: [{"run_id": "r"}])

    with server_for() as port:
        status, body = _get(port, "/api/run-history")
    assert status == HTTPStatus.OK
    assert json.loads(body) == {
        "ok": True,
        "runs": [{"run_id": "r"}],
        "can_activate": True,
        "activate_hint": None,
    }

    _mark_publish_target()
    with server_for() as port:
        status, body = _get(port, "/api/run-history")
    assert status == HTTPStatus.OK
    payload = json.loads(body)
    assert payload["can_activate"] is False
    assert payload["activate_hint"] == iptv_pipeline.PUBLISH_ONLY_ACTIVATE_HINT
    assert payload["runs"] == [{"run_id": "r"}]


def test_activation_on_publish_target_is_refused_with_409(monkeypatch) -> None:
    _mark_publish_target()
    monkeypatch.setattr(
        crs,
        "activate_full_run",
        lambda run_id: pytest.fail("host de publicação não pode trocar o run"),
    )
    pointer = iptv_pipeline.CURRENT_SNAPSHOT_POINTER
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text('{"run_id": "laptop"}', encoding="utf-8")

    with server_for() as port:
        status, body = _post(port, "/api/run-history/activate", {"run_id": "velho"})

    assert status == HTTPStatus.CONFLICT
    assert json.loads(body) == {
        "ok": False,
        "error": iptv_pipeline.PUBLISH_ONLY_ACTIVATE_HINT,
    }
    assert json.loads(pointer.read_text("utf-8")) == {"run_id": "laptop"}


@pytest.mark.parametrize("path", ["/api/validate", *crs._PIPELINE_ENDPOINTS])
def test_pipeline_job_on_publish_target_is_refused(monkeypatch, path: str) -> None:
    _mark_publish_target()
    monkeypatch.setattr(
        crs.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("host de publicação não roda pipeline"),
    )

    with server_for() as port:
        status, body = _post(port, path, {})

    assert status == HTTPStatus.OK
    payload = json.loads(body)
    assert payload["ok"] is False
    assert payload["message"] == iptv_pipeline.PUBLISH_ONLY_JOB_HINT
    assert payload["job_id"] is None
    assert crs._update_state["running"] is False
