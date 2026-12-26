#!/usr/bin/env python3
"""Estado estruturado e atômico das execuções operacionais do StreamWorks.

Logs continuam úteis para diagnóstico, mas não são autoridade de lifecycle.
Cada run possui um documento imutavelmente identificado por ``run_id`` e um
ponteiro ``latest-<kind>.json`` atualizado a cada transição.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TERMINAL_STATUSES = {"completed", "failed", "skipped", "interrupted"}
RUN_KINDS = {"daily", "full", "vod"}

# R4-CRON-CADENCE: jobs auxiliares que disputam o flock do pipeline. A cadência
# (dias) define quando a ausência de conclusão vira atraso; o script e o log são
# o que o watchdog relança quando o job foi adiado pelo lock.
AUX_JOBS: dict[str, dict[str, Any]] = {
    "retention": {"cadence_days": 1, "script": "retention_remote.sh"},
    "host-block": {"cadence_days": 1, "script": "host_block_remote.sh"},
    "source-health": {"cadence_days": 7, "script": "source_health_remote.sh"},
    "backup": {"cadence_days": 7, "script": "backup_state.sh"},
}
AUX_STATUSES = {"started", "completed", "failed", "deferred_lock"}
AUX_HISTORY_LIMIT = 30
# OPS-02: derivados do snapshot gravados por tools/ci/post_publish.sh no run
# que os gerou. "failed" em qualquer passo vira aviso no Telegram e no Hub.
# Todo passo chamado por ``step <nome>`` em tools/ci/post_publish.sh precisa
# estar aqui: o argparse recusa nome fora do conjunto e o passo some do
# run-state (AUD-45: o ``funnel`` do AUD-19 ficou de fora e falhava a cada run).
POST_PUBLISH_STEPS = {
    "country-playlist",
    "channel-index",
    "index-check",
    "catalog-v3",
    "funnel",
    "classification-audit",
}
POST_PUBLISH_STATUSES = {"ok", "failed"}
# OPS-03: versões da máquina de cálculo, gravadas por tools/ci/laptop_job.sh e
# levadas ao host pelo pipeline-status.json.
COMPUTE_VERSIONS_FILE = "compute-versions.json"
# AUD-42: o host de publicação não recebe os logs, só o run-state. O resumo da
# validação sai do log aqui, na máquina que roda o job, e vai no próprio estado.
# O resumo é das últimas linhas do run; 256 KB do fim bastam e não leem um log
# de vários GB inteiro.
RESULTS_RE = re.compile(
    r"validate: concluido total=(\d+) valid=(\d+) publicados=(\d+) "
    r"invalid=(\d+) cache_hits=(\d+)"
)
RESULTS_TAIL_BYTES = 256 * 1024
# Um job auxiliar dura minutos; "started" sem conclusão depois disso é um
# processo morto (SIGKILL do recreate) e não deve ficar invisível.
AUX_STALE_STARTED_SECONDS = 6 * 3600


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _state_dir(root: Path) -> Path:
    return root / "data" / "run-state"


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _read(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_latest_if_matching(root: Path, payload: dict[str, Any]) -> None:
    """Atualizar um run antigo não troca a identidade do ponteiro atual."""
    path = _state_dir(root) / f"latest-{payload['kind']}.json"
    current = _read(path)
    if not current or current.get("run_id") == payload["run_id"]:
        _atomic_write(path, payload)


def _log_path(root: Path, log: Any) -> Path | None:
    """Arquivo do log de um run, ou ``None`` se não existe nesta máquina.

    Os runners gravam o caminho absoluto de dentro do contêiner; um caminho
    relativo vale a partir da raiz, e o nome em ``logs/`` é o último recurso
    (mesma regra de ``full_run_history``).
    """
    text = str(log or "").strip()
    if not text:
        return None
    given = Path(text)
    candidates = [given if given.is_absolute() else root / given]
    candidates.append(root / "logs" / given.name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _log_size(root: Path, log: Any) -> int | None:
    path = _log_path(root, log)
    if path is None:
        return None
    try:
        return path.stat().st_size
    except OSError:
        return None


def parse_log_results(
    root: Path, log: Any, offset: Any = None
) -> dict[str, int] | None:
    """Último ``validate: concluido ...`` do log, a partir de ``offset``.

    O log do daily é um por dia (``pipeline-<data>.log``) e recebe mais de um
    run. ``offset`` é o tamanho do log no início do run: sem ele, um run pulado
    pelo lock herdaria o resumo do run anterior do mesmo dia.
    """
    path = _log_path(root, log)
    if path is None:
        return None
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            start = max(0, size - RESULTS_TAIL_BYTES)
            # Offset maior que o arquivo: o log foi truncado ou trocado, e
            # então só o fim é confiável.
            if isinstance(offset, int) and start < offset <= size:
                start = offset
            handle.seek(start)
            text = handle.read(size - start).decode("utf-8", errors="ignore")
    except OSError:
        return None
    match = None
    for match in RESULTS_RE.finditer(text):
        pass
    if match is None:
        return None
    total, valid, published, invalid, cache_hits = (int(v) for v in match.groups())
    return {
        "total": total,
        "valid": valid,
        "published": published,
        "invalid": invalid,
        "cache_hits": cache_hits,
    }


def state_path(root: Path, run_id: str) -> Path:
    safe = "".join(ch for ch in run_id if ch.isalnum() or ch in {"-", "_"})
    if not safe or safe != run_id:
        raise ValueError("run_id inválido")
    return _state_dir(root) / f"run-{safe}.json"


def record_start(
    root: Path,
    *,
    run_id: str,
    kind: str,
    preset: str,
    slot: str,
    log: str = "",
    requested_by: str = "scheduler",
    started_at: str | None = None,
    connection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if kind not in RUN_KINDS:
        raise ValueError(f"kind inválido: {kind}")
    payload: dict[str, Any] = {
        "schema": "streamworks-run-state/v1",
        "run_id": run_id,
        "kind": kind,
        "preset": preset,
        "slot": slot,
        "requested_by": requested_by,
        "status": "running",
        "started_at": started_at or now_iso(),
        "updated_at": now_iso(),
        "finished_at": None,
        "exit_code": None,
        "duration": None,
        "log": log or None,
    }
    if isinstance(connection, dict) and connection:
        payload["connection"] = connection
    path = state_path(root, run_id)
    existing = _read(path)
    if existing.get("started_at") and existing.get("status") == "running":
        payload["started_at"] = existing["started_at"]
    for key in ("attempt", "previous_started_at", "lock_waited_s"):
        if existing.get(key) is not None:
            payload[key] = existing[key]
    # AUD-42: onde o run começa no log compartilhado do dia. O start se repete
    # (espera do lock, retry); vale o primeiro, do mesmo log.
    if isinstance(existing.get("log_offset"), int) and existing.get("log") == (
        log or None
    ):
        payload["log_offset"] = existing["log_offset"]
    elif log:
        # Log que ainda não existe nasce com este run: tudo nele é dele.
        payload["log_offset"] = _log_size(root, log) or 0
    _atomic_write(path, payload)
    _atomic_write(_state_dir(root) / f"latest-{kind}.json", payload)
    return payload


def record_retry(root: Path, run_id: str, attempt: int) -> None:
    """Reabre lifecycle antes do claim; preserva o início da tentativa anterior."""
    path = state_path(root, run_id)
    payload = _read(path)
    if not payload:
        return
    payload.update(
        status="pending",
        attempt=attempt,
        previous_started_at=payload.get("started_at"),
        updated_at=now_iso(),
        finished_at=None,
        exit_code=None,
        duration=None,
        report=None,
        reason=None,
    )
    _atomic_write(path, payload)
    _write_latest_if_matching(root, payload)


def reconcile_queue_state(root: Path, payload: dict[str, Any]) -> None:
    """Fecha o ponteiro fantasma, mantendo running/ para recuperação do runner."""
    queue = root / "data" / "pipeline-queue"
    queue.mkdir(parents=True, exist_ok=True)
    with (queue / ".queue.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        current = _read(queue / "current.json")
        if (
            current.get("id") != payload.get("run_id")
            or current.get("status") != "running"
        ):
            return
        current.update(
            status=payload["status"],
            exit_code=payload["exit_code"],
            finished_at=payload["finished_at"],
            reason=payload.get("reason"),
        )
        _atomic_write(queue / "current.json", current)


def record_connection(
    root: Path, *, run_id: str, connection: dict[str, Any]
) -> dict[str, Any]:
    """Anexa/atualiza o contexto de conexão de um run já registrado.

    A full coleta o contexto só depois de adquirir o lock (o estado inicial
    nasce antes, para o watchdog enxergar o run), então este update pontual
    preenche ``connection`` sem tocar nos demais campos.
    """
    if not isinstance(connection, dict) or not connection:
        raise ValueError("connection vazio")
    path = state_path(root, run_id)
    payload = _read(path)
    if not payload:
        raise FileNotFoundError(f"run sem estado inicial: {run_id}")
    payload["connection"] = connection
    payload["updated_at"] = now_iso()
    _atomic_write(path, payload)
    _atomic_write(
        _state_dir(root) / f"latest-{payload.get('kind', 'full')}.json", payload
    )
    return payload


def record_lock_wait(
    root: Path,
    *,
    run_id: str,
    holder: str = "",
    waited_s: int | None = None,
) -> dict[str, Any]:
    """Marca o run como aguardando o lock global, ou o fim da espera (PIPE-04).

    Sem ``waited_s``: o run espera o lock dos jobs pesados e ``lock_wait``
    diz desde quando e quem o registrou; a aba Operações mostra "aguardando
    lock". Com ``waited_s``: o lock veio, a marca sai e fica o tempo de espera.
    """
    path = state_path(root, run_id)
    payload = _read(path)
    if not payload:
        raise FileNotFoundError(f"run sem estado inicial: {run_id}")
    if waited_s is None:
        payload["lock_wait"] = {"since": now_iso(), "holder": holder or None}
    else:
        payload["lock_wait"] = None
        payload["lock_waited_s"] = max(0, int(waited_s))
        # AUD-42: durante a espera, quem segurava o lock escreveu no mesmo log
        # do dia. O run só começa de fato agora, então o offset é medido de novo.
        if payload.get("log"):
            payload["log_offset"] = _log_size(root, payload["log"]) or 0
    payload["updated_at"] = now_iso()
    _atomic_write(path, payload)
    _write_latest_if_matching(root, payload)
    return payload


def record_finish(
    root: Path,
    *,
    run_id: str,
    status: str,
    exit_code: int,
    duration: str = "",
    report: str = "",
    reason: str = "",
    finished_at: str | None = None,
    attempt: int | None = None,
) -> dict[str, Any]:
    if status not in TERMINAL_STATUSES:
        raise ValueError(f"status terminal inválido: {status}")
    path = state_path(root, run_id)
    payload = _read(path)
    if not payload:
        raise FileNotFoundError(f"run sem estado inicial: {run_id}")
    payload.update(
        {
            "status": status,
            "exit_code": int(exit_code),
            "duration": duration or None,
            "report": report or None,
            "reason": reason or None,
            # Um run que desistiu do lock não está mais "aguardando".
            "lock_wait": None,
            "finished_at": finished_at or now_iso(),
            "updated_at": now_iso(),
        }
    )
    # O runner conhece o ordinal de recovery até quando o retry é esgotado;
    # publicá-lo junto ao terminal evita uma janela artificial de pending.
    if attempt is not None:
        payload["attempt"] = attempt
    # AUD-42: o resumo da validação vai no estado, que o publish leva ao host.
    # Um run pulado (lock ocupado ou espera esgotada) não validou nada: o
    # resumo que estiver no log depois do offset é de quem segurava o lock.
    results = (
        None
        if status == "skipped"
        else parse_log_results(root, payload.get("log"), payload.get("log_offset"))
    )
    if results is not None:
        payload["results"] = results
    _atomic_write(path, payload)
    _write_latest_if_matching(root, payload)
    reconcile_queue_state(root, payload)
    return payload


def reconcile_orphans(
    root: Path, lock_path: Path, kinds: tuple[str, ...] = ("daily", "full")
) -> list[str]:
    """Fecha como ``interrupted`` runs ``running`` sem dono vivo.

    Daily e full só gravam ``running`` segurando o flock do pipeline. Parar os
    containers mata os jobs do cron com SIGKILL (o cron não repassa o SIGTERM),
    então nenhum trap chega a gravar o estado terminal e o watchdog acusava
    "preso em running" para sempre. Se o lock está livre, ninguém executa: todo
    ``running`` desses tipos é órfão. Lock ocupado significa run vivo, e nada
    é tocado.
    """
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    closed: list[str] = []
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return closed
        for path in sorted(_state_dir(root).glob("run-*.json")):
            payload = _read(path)
            if payload.get("status") != "running" or payload.get("kind") not in kinds:
                continue
            payload.update(
                {
                    "status": "interrupted",
                    "exit_code": 137,
                    "reason": "orphaned_after_restart",
                    "finished_at": now_iso(),
                }
            )
            # ``updated_at`` fica como estava: ``latest()`` ordena por ele, e
            # fechar um órfão antigo não pode fazê-lo passar à frente de um run
            # mais novo.
            _atomic_write(path, payload)
            # O ponteiro só acompanha se ainda aponta para este run: fechar um
            # órfão antigo não pode esconder um run mais novo.
            pointer = _state_dir(root) / f"latest-{payload['kind']}.json"
            if _read(pointer).get("run_id") == payload["run_id"]:
                _atomic_write(pointer, payload)
            reconcile_queue_state(root, payload)
            closed.append(str(payload["run_id"]))
    return closed


def latest(root: Path, kind: str, *, terminal_only: bool = False) -> dict[str, Any]:
    if kind not in RUN_KINDS:
        raise ValueError(f"kind inválido: {kind}")
    candidates: list[dict[str, Any]] = []
    pointer = _read(_state_dir(root) / f"latest-{kind}.json")
    if pointer:
        candidates.append(pointer)
    for path in _state_dir(root).glob("run-*.json"):
        payload = _read(path)
        if payload.get("kind") == kind:
            candidates.append(payload)
    if terminal_only:
        candidates = [
            row for row in candidates if row.get("status") in TERMINAL_STATUSES
        ]
    return max(
        candidates,
        key=lambda row: str(row.get("updated_at") or row.get("started_at") or ""),
        default={},
    )


def _aux_path(root: Path, job: str) -> Path:
    if job not in AUX_JOBS:
        raise ValueError(f"job auxiliar inválido: {job}")
    return _state_dir(root) / f"aux-{job}.json"


def record_aux(
    root: Path,
    *,
    job: str,
    status: str,
    lock_waited_s: int | None = None,
    exit_code: int | None = None,
    detail: str = "",
    at: str | None = None,
) -> dict[str, Any]:
    """Registra uma transição de job auxiliar com histórico curto.

    ``deferred_lock`` marca o job como pendente de reagendamento até a próxima
    conclusão; ``completed`` limpa a pendência e o contador de adiamentos.
    """
    if status not in AUX_STATUSES:
        raise ValueError(f"status auxiliar inválido: {status}")
    path = _aux_path(root, job)
    payload = _read(path) or {
        "schema": "streamworks-aux-job/v1",
        "job": job,
        "history": [],
    }
    stamp = at or now_iso()
    event: dict[str, Any] = {"status": status, "at": stamp}
    if lock_waited_s is not None:
        event["lock_waited_s"] = int(lock_waited_s)
    if exit_code is not None:
        event["exit_code"] = int(exit_code)
    if detail:
        event["detail"] = detail[:200]
    history = payload.get("history")
    history = list(history) if isinstance(history, list) else []
    history.append(event)
    payload["history"] = history[-AUX_HISTORY_LIMIT:]
    payload["status"] = status
    payload["updated_at"] = stamp
    if status == "started":
        payload["last_started_at"] = stamp
        if lock_waited_s is not None:
            payload["last_lock_waited_s"] = int(lock_waited_s)
    elif status == "completed":
        payload["last_completed_at"] = stamp
        payload["pending_reschedule"] = False
        payload["deferred_count"] = 0
    elif status == "deferred_lock":
        payload["pending_reschedule"] = True
        payload["deferred_count"] = int(payload.get("deferred_count") or 0) + 1
    else:
        payload["last_failed_at"] = stamp
    _atomic_write(path, payload)
    return payload


def record_post_publish(
    root: Path,
    *,
    run_id: str,
    step: str,
    status: str,
    seconds: int | None = None,
    detail: str = "",
    at: str | None = None,
) -> dict[str, Any]:
    """Anexa o resultado de um passo do post_publish ao estado do run.

    O run já foi publicado quando os derivados rodam; falha aqui não muda o
    status terminal, só marca ``post_publish.status = failed``.
    """
    if step not in POST_PUBLISH_STEPS:
        raise ValueError(f"passo de post_publish inválido: {step}")
    if status not in POST_PUBLISH_STATUSES:
        raise ValueError(f"status de post_publish inválido: {status}")
    path = state_path(root, run_id)
    payload = _read(path)
    if not payload:
        raise FileNotFoundError(f"run sem estado inicial: {run_id}")
    stamp = at or now_iso()
    block = payload.get("post_publish")
    steps = dict(block.get("steps") or {}) if isinstance(block, dict) else {}
    entry: dict[str, Any] = {"status": status, "at": stamp}
    if seconds is not None:
        entry["seconds"] = int(seconds)
    if detail:
        entry["detail"] = detail[:200]
    steps[step] = entry
    failed = sorted(name for name, row in steps.items() if row["status"] == "failed")
    payload["post_publish"] = {
        "status": "failed" if failed else "ok",
        "failed_steps": failed,
        "steps": steps,
        "updated_at": stamp,
    }
    payload["updated_at"] = now_iso()
    _atomic_write(path, payload)
    _write_latest_if_matching(root, payload)
    return payload


def record_compute_versions(
    root: Path,
    *,
    checkout: str,
    branch: str,
    dirty: bool,
    image: str,
    image_revision: str,
    main: str = "",
    at: str | None = None,
) -> dict[str, Any]:
    """Revisão do checkout e da imagem que rodam os jobs na máquina de cálculo.

    ``main`` é o origin/main de onde a imagem é reconstruída (OPS-01); o
    checkout só fornece os scripts que os timers chamam.
    """
    payload: dict[str, Any] = {
        "schema": "streamworks-compute-versions/v1",
        "checkout": checkout or None,
        "branch": branch or None,
        "dirty": bool(dirty),
        "main": main or None,
        "image": image or None,
        "image_revision": (
            image_revision if image_revision and image_revision != "unknown" else None
        ),
        "recorded_at": at or now_iso(),
    }
    _atomic_write(_state_dir(root) / COMPUTE_VERSIONS_FILE, payload)
    return payload


def _parse_iso(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def aux_health(root: Path, now: datetime | None = None) -> list[dict[str, Any]]:
    """Diagnóstico dos jobs auxiliares para o watchdog.

    Retorna somente problemas: adiado pelo lock (reagendável), falha, início
    sem término ou conclusão mais velha que 1,5x a cadência. Job sem nenhum
    histórico é tolerado (instalação nova ainda sem o primeiro disparo).
    """
    current = now or datetime.now(timezone.utc)
    issues: list[dict[str, Any]] = []
    for job, spec in AUX_JOBS.items():
        payload = _read(_aux_path(root, job))
        if not payload:
            continue
        status = payload.get("status")
        updated = _parse_iso(payload.get("updated_at"))
        if payload.get("pending_reschedule") or status == "deferred_lock":
            count = int(payload.get("deferred_count") or 1)
            issues.append(
                {
                    "job": job,
                    "severity": "warning",
                    "reschedule": True,
                    "message": f"{job} adiado pelo lock do pipeline ({count}x).",
                }
            )
            continue
        if status == "failed":
            issues.append(
                {
                    "job": job,
                    "severity": "warning",
                    "reschedule": False,
                    "message": f"{job} terminou com falha; veja logs/{job}.log.",
                }
            )
            continue
        if (
            status == "started"
            and updated is not None
            and (current - updated).total_seconds() > AUX_STALE_STARTED_SECONDS
        ):
            issues.append(
                {
                    "job": job,
                    "severity": "warning",
                    "reschedule": True,
                    "message": f"{job} iniciou e não registrou término.",
                }
            )
            continue
        completed = _parse_iso(payload.get("last_completed_at"))
        limit = float(spec["cadence_days"]) * 1.5 * 86400
        if completed is not None and (current - completed).total_seconds() > limit:
            days = (current - completed).total_seconds() / 86400
            issues.append(
                {
                    "job": job,
                    "severity": "warning",
                    "reschedule": False,
                    # AUD-47: vai ao Telegram pelo watchdog. Dias inteiros não
                    # têm separador a escolher ("11.0 dias" era o ponto decimal
                    # inglês), e este módulo não depende de src/.
                    "message": f"{job} sem conclusão há {round(days)} dias"
                    f" (cadência {spec['cadence_days']}d).",
                }
            )
    return issues


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks")),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    start = sub.add_parser("start")
    start.add_argument("--run-id", required=True)
    start.add_argument("--kind", choices=sorted(RUN_KINDS), required=True)
    start.add_argument("--preset", required=True)
    start.add_argument("--slot", required=True)
    start.add_argument("--log", default="")
    start.add_argument("--requested-by", default="scheduler")
    start.add_argument("--started-at")
    start.add_argument(
        "--context-file",
        type=Path,
        help="JSON do connection_context.py embutido como ``connection``",
    )

    context = sub.add_parser("context", help="anexa contexto de conexão a um run")
    context.add_argument("--run-id", required=True)
    context.add_argument("--context-file", type=Path, required=True)

    finish = sub.add_parser("finish")
    finish.add_argument("--run-id", required=True)
    finish.add_argument("--status", choices=sorted(TERMINAL_STATUSES), required=True)
    finish.add_argument("--exit-code", type=int, required=True)
    finish.add_argument("--duration", default="")
    finish.add_argument("--report", default="")
    finish.add_argument("--reason", default="")
    finish.add_argument("--finished-at")

    lock_wait = sub.add_parser(
        "lock-wait", help="run aguardando o lock dos jobs pesados (PIPE-04)"
    )
    lock_wait.add_argument("--run-id", required=True)
    lock_wait.add_argument("--holder", default="")
    lock_wait.add_argument(
        "--waited", type=int, help="segundos esperados; encerra a espera"
    )

    reconcile = sub.add_parser(
        "reconcile", help="fecha runs running órfãos quando o lock está livre"
    )
    reconcile.add_argument(
        "--lock",
        type=Path,
        default=Path(
            os.environ.get(
                "STREAMWORKS_PIPELINE_LOCK", "/run/lock/streamworks-pipeline.lock"
            )
        ),
    )

    aux = sub.add_parser("aux", help="registra transição de job auxiliar (R4)")
    aux.add_argument("--job", choices=sorted(AUX_JOBS), required=True)
    aux.add_argument("--status", choices=sorted(AUX_STATUSES), required=True)
    aux.add_argument("--lock-waited", type=int)
    aux.add_argument("--exit-code", type=int)
    aux.add_argument("--detail", default="")

    sub.add_parser(
        "aux-health",
        help="lista problemas dos jobs auxiliares (TSV: severidade, job, "
        "reagendar, script, mensagem)",
    )

    post = sub.add_parser(
        "post-publish", help="registra um passo dos derivados do snapshot (OPS-02)"
    )
    post.add_argument("--run-id", required=True)
    post.add_argument("--step", choices=sorted(POST_PUBLISH_STEPS), required=True)
    post.add_argument("--status", choices=sorted(POST_PUBLISH_STATUSES), required=True)
    post.add_argument("--seconds", type=int)
    post.add_argument("--detail", default="")

    versions = sub.add_parser(
        "compute-versions", help="grava as versões da máquina de cálculo (OPS-03)"
    )
    versions.add_argument("--checkout", default="")
    versions.add_argument("--branch", default="")
    versions.add_argument("--dirty", action="store_true")
    versions.add_argument("--main", default="")
    versions.add_argument("--image", default="")
    versions.add_argument("--image-revision", default="")

    show = sub.add_parser("latest")
    show.add_argument("--kind", choices=sorted(RUN_KINDS), required=True)
    show.add_argument("--terminal-only", action="store_true")
    return parser


def _load_context(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) and value else None


def main() -> int:
    args = _parser().parse_args()
    if args.command == "start":
        payload = record_start(
            args.root,
            run_id=args.run_id,
            kind=args.kind,
            preset=args.preset,
            slot=args.slot,
            log=args.log,
            requested_by=args.requested_by,
            started_at=args.started_at,
            connection=_load_context(args.context_file),
        )
    elif args.command == "context":
        connection = _load_context(args.context_file)
        if not connection:
            raise SystemExit(f"contexto ausente ou inválido: {args.context_file}")
        payload = record_connection(
            args.root, run_id=args.run_id, connection=connection
        )
    elif args.command == "finish":
        payload = record_finish(
            args.root,
            run_id=args.run_id,
            status=args.status,
            exit_code=args.exit_code,
            duration=args.duration,
            report=args.report,
            reason=args.reason,
            finished_at=args.finished_at,
        )
    elif args.command == "lock-wait":
        payload = record_lock_wait(
            args.root, run_id=args.run_id, holder=args.holder, waited_s=args.waited
        )
    elif args.command == "aux":
        payload = record_aux(
            args.root,
            job=args.job,
            status=args.status,
            lock_waited_s=args.lock_waited,
            exit_code=args.exit_code,
            detail=args.detail,
        )
    elif args.command == "post-publish":
        payload = record_post_publish(
            args.root,
            run_id=args.run_id,
            step=args.step,
            status=args.status,
            seconds=args.seconds,
            detail=args.detail,
        )
    elif args.command == "compute-versions":
        payload = record_compute_versions(
            args.root,
            checkout=args.checkout,
            branch=args.branch,
            dirty=args.dirty,
            image=args.image,
            image_revision=args.image_revision,
            main=args.main,
        )
    elif args.command == "aux-health":
        for issue in aux_health(args.root):
            script = AUX_JOBS[issue["job"]]["script"]
            print(
                "\t".join(
                    [
                        issue["severity"],
                        issue["job"],
                        "1" if issue["reschedule"] else "0",
                        script,
                        issue["message"],
                    ]
                )
            )
        return 0
    elif args.command == "reconcile":
        closed = reconcile_orphans(args.root, args.lock)
        print(json.dumps({"interrupted": closed}, ensure_ascii=False))
        return 0
    else:
        payload = latest(args.root, args.kind, terminal_only=args.terminal_only)
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if payload else 1


if __name__ == "__main__":
    raise SystemExit(main())
