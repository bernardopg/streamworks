"""Trilha de eventos estruturados para correlação ponta a ponta.

Backend, Electron e clientes escrevem no mesmo arquivo JSONL diário. Cada
evento carrega `boot_id` (processo) e/ou `correlation_id` (requisição), que é
o que permite ligar um sintoma no renderer a uma chamada de API, a um estágio
do pipeline e a um sync Android sem reproduzir a falha manualmente.

O arquivo é apêndice puro, com uma linha JSON por evento, para que Electron
(Node) e backend (Python) escrevam concorrentemente sem coordenação: escritas
menores que PIPE_BUF em modo append são atômicas no Linux.

Nada aqui pode conter URL de stream, token, credencial ou conteúdo do usuário:
`sanitize_value` corta o payload e `redact` remove os campos sensíveis.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
EVENTS_DIR = ROOT / "logs" / "events"

# Um dia de eventos é diagnóstico; além disso vira arquivo de log comum.
EVENT_RETENTION_DAYS = int(os.environ.get("IPTV_EVENT_RETENTION_DAYS", "14"))
# Teto por arquivo. Estourou, o evento é descartado em silêncio: telemetria
# nunca pode derrubar o servidor nem encher o disco do droplet.
EVENT_FILE_MAX_BYTES = int(
    os.environ.get("IPTV_EVENT_MAX_BYTES", str(16 * 1024 * 1024))
)

_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "token",
        "tokens",
        "bearer",
        "password",
        "secret",
        "url",
        "stream_url",
        "credential",
        "cookie",
        "x-streamworks-token",
        "x-streamworks-catalog-token",
    }
)

_BOOT_ID = ""


def events_enabled() -> bool:
    """Trilha ativa por padrão; `IPTV_EVENT_LOG=0` desliga."""
    return os.environ.get("IPTV_EVENT_LOG", "1").lower() not in {"0", "false", "no"}


def boot_id() -> str:
    """ID do processo atual, herdado do pai quando existe.

    O Electron exporta `IPTV_BOOT_ID` ao subir o backend, então main process e
    backend compartilham o mesmo identificador e o relatório consegue provar
    que aquele backend pertence àquele boot do Hub.
    """
    global _BOOT_ID
    if not _BOOT_ID:
        inherited = os.environ.get("IPTV_BOOT_ID", "").strip()
        _BOOT_ID = inherited or uuid.uuid4().hex[:16]
    return _BOOT_ID


def new_correlation_id() -> str:
    return uuid.uuid4().hex[:16]


def sanitize_value(value: object, limit: int = 220) -> object:
    if isinstance(value, bool | int | float) or value is None:
        return value
    text = str(value).replace("\n", "\\n").replace("\r", "\\r")
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def redact(fields: dict[str, object]) -> dict[str, object]:
    clean: dict[str, object] = {}
    for key, value in fields.items():
        if key.lower() in _SENSITIVE_KEYS:
            clean[key] = "[redacted]"
            continue
        clean[key] = sanitize_value(value)
    return clean


def event_file(day: date | None = None) -> Path:
    stamp = (day or datetime.now(timezone.utc).date()).isoformat()
    return EVENTS_DIR / f"events-{stamp}.jsonl"


def emit(
    stage: str,
    event: str,
    *,
    correlation_id: str = "",
    duration_ms: float | None = None,
    ok: bool | None = None,
    **fields: object,
) -> dict[str, object]:
    """Registra um evento e devolve o payload gravado.

    `stage` é o bucket usado pelo relatório para localizar a falha: `process`,
    `api`, `contract`, `network`, `cache`, `renderer` ou `pipeline`.
    """
    payload: dict[str, object] = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "stage": stage,
        "event": event,
        "boot_id": boot_id(),
        "pid": os.getpid(),
    }
    if correlation_id:
        payload["correlation_id"] = sanitize_value(correlation_id, 64)
    if duration_ms is not None:
        payload["duration_ms"] = round(float(duration_ms), 3)
    if ok is not None:
        payload["ok"] = bool(ok)
    payload.update(redact(fields))
    if not events_enabled():
        return payload
    _append(payload)
    return payload


def _append(payload: dict[str, object]) -> None:
    try:
        target = event_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.stat().st_size >= EVENT_FILE_MAX_BYTES:
            return
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        # Telemetria nunca propaga erro para o caminho de request.
        return


class Timer:
    """Mede um trecho e emite o evento no fim, com sucesso ou falha.

    ```python
    with Timer("api", "catalog_snapshot", correlation_id=cid) as timer:
        timer.detail(bytes=len(body))
    ```
    """

    def __init__(
        self, stage: str, event: str, *, correlation_id: str = "", **fields: object
    ) -> None:
        self.stage = stage
        self.event = event
        self.correlation_id = correlation_id
        self.fields = dict(fields)
        self.started = 0.0

    def detail(self, **fields: object) -> None:
        self.fields.update(fields)

    def __enter__(self) -> Timer:
        self.started = time.monotonic()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> Literal[False]:
        elapsed = (time.monotonic() - self.started) * 1000
        if exc_type is not None:
            self.fields.setdefault("error", getattr(exc_type, "__name__", "erro"))
        emit(
            self.stage,
            self.event,
            correlation_id=self.correlation_id,
            duration_ms=elapsed,
            ok=exc_type is None,
            **self.fields,
        )
        return False


def read_events(
    *, days: int = 1, since: datetime | None = None, path: Path | None = None
) -> Iterator[dict[str, object]]:
    """Lê a trilha dos últimos `days` dias, mais antigo primeiro."""
    if path is not None:
        files: Iterable[Path] = [path]
    else:
        today = datetime.now(timezone.utc).date()
        files = [
            event_file(today - timedelta(days=offset))
            for offset in range(max(days, 1) - 1, -1, -1)
        ]
    for file in files:
        if not file.is_file():
            continue
        with file.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(record, dict):
                    continue
                if since is not None:
                    stamp = _parse_ts(record.get("ts"))
                    if stamp is None or stamp < since:
                        continue
                yield record


def _parse_ts(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def prune(retention_days: int | None = None) -> int:
    """Remove trilhas fora da retenção. Devolve quantos arquivos saíram."""
    keep = retention_days if retention_days is not None else EVENT_RETENTION_DAYS
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=max(keep, 1))
    removed = 0
    if not EVENTS_DIR.is_dir():
        return 0
    for file in EVENTS_DIR.glob("events-*.jsonl"):
        stamp = file.stem.removeprefix("events-")
        try:
            day = date.fromisoformat(stamp)
        except ValueError:
            continue
        if day < cutoff:
            try:
                file.unlink()
                removed += 1
            except OSError:
                continue
    return removed
