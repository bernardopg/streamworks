"""Visão geral da aba Operações do Hub.

Junta, só lendo arquivos, o que o operador precisa ver sem abrir terminal:
- rede e VPN observadas no último run;
- agendamentos do cron do Docker e os jobs conhecidos que não estão agendados;
- integrações configuradas (só booleanos: nenhum segredo sai daqui);
- últimos runs;
- catálogo de presets com o benchmark medido em ``performance_history.json``.
"""

from __future__ import annotations

import json
import os
import re
import statistics
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from iptv_presets import PRESET_DESCRIPTIONS

CRON_RELATIVE = Path("deploy/docker/streamworks.cron")

# (id, trecho do comando, rótulo, descrição). A ordem é a da tela.
JOB_CATALOG: tuple[tuple[str, str, str, str], ...] = (
    (
        "daily",
        "run_pipeline_remote.sh",
        "Pipeline daily",
        "Busca as fontes, valida e publica a lista.",
    ),
    (
        "full",
        "run_full_validation_remote.sh",
        "Validação completa",
        "Revalida todo o catálogo, sem atalhos de cache.",
    ),
    (
        "vod",
        "run_vod_remote.sh",
        "Pipeline VOD",
        "Valida filmes e séries e publica o Cinema.",
    ),
    (
        "vod-enrich",
        "vod-enrich",
        "Capas e fichas (TMDB)",
        "Busca pôsteres e sinopses dos filmes e séries.",
    ),
    (
        "watchdog",
        "watchdog.sh",
        "Watchdog",
        "Avisa no Telegram quando um run atrasa ou falha.",
    ),
    (
        "backup",
        "backup_state.sh",
        "Backup do estado",
        "Copia bancos e estado para o diretório de backup.",
    ),
    (
        "source-health",
        "source_health_remote.sh",
        "Saúde das fontes",
        "Mede a confiabilidade de cada fonte.",
    ),
    (
        "host-block",
        "host_block_remote.sh",
        "Bloqueio de hosts",
        "Bloqueia por um tempo os hosts que colapsaram.",
    ),
    (
        "retention",
        "retention_remote.sh",
        "Retenção",
        "Comprime e apaga relatórios e dados antigos.",
    ),
    (
        "status",
        "publish_status.py",
        "Publicação de status",
        "Atualiza o pipeline-status.json lido pelo app e pelo bot.",
    ),
)

# (id, rótulo, variáveis exigidas, para que serve)
INTEGRATIONS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    (
        "telegram",
        "Bot do Telegram",
        ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"),
        "Alertas, progresso e comandos (/full, /enrich).",
    ),
    ("tmdb", "TMDB", ("TMDB_API_TOKEN",), "Capas e fichas do Cinema."),
    ("omdb", "OMDb", ("OMDB_API_KEY",), "Notas IMDb, Rotten Tomatoes e Metacritic."),
    (
        "playlist-token",
        "Token da playlist",
        ("PLAYLIST_TOKEN",),
        "Protege as playlists publicadas.",
    ),
    (
        "catalog-auth",
        "Autenticação do catálogo",
        ("IPTV_CATALOG_READ_TOKENS",),
        "Libera o catálogo v2 para o app Android.",
    ),
    (
        "public-url",
        "URL pública",
        ("STREAMWORKS_PUBLIC_BASE_URL",),
        "Endereço usado nos links das playlists.",
    ),
    (
        "tailnet",
        "Tailscale",
        ("STREAMWORKS_TAILNET_HOSTNAME",),
        "Acesso remoto pela tailnet.",
    ),
)

_WEEKDAYS = ("domingo", "segunda", "terça", "quarta", "quinta", "sexta", "sábado")
_LOG_TARGET_RE = re.compile(r">>\s*(\S+)")


def _field_values(field: str, low: int, high: int) -> set[int] | None:
    """Valores de um campo do cron; ``None`` quando o campo é ``*``."""
    if field == "*":
        return None
    values: set[int] = set()
    for part in field.split(","):
        step = 1
        if "/" in part:
            part, raw_step = part.split("/", 1)
            step = int(raw_step)
        if part == "*":
            start, end = low, high
        elif "-" in part:
            start, end = (int(value) for value in part.split("-", 1))
        else:
            start = end = int(part)
        values.update(range(start, end + 1, step))
    return values


def _matches(values: set[int] | None, value: int) -> bool:
    return values is None or value in values


def _two(value: int) -> str:
    return f"{value:02d}"


def describe_schedule(fields: list[str]) -> str:
    """Frase curta em pt-BR para os padrões usados no cron do projeto."""
    minute, hour, _dom, _month, dow = fields
    if minute == "*" and hour == "*":
        return "a cada minuto"
    minutes = _field_values(minute, 0, 59) or set()
    hours = _field_values(hour, 0, 23)
    if hours is None:
        times = f"a cada hora, no minuto {_two(min(minutes))}"
    else:
        times = ", ".join(
            f"{_two(h)}:{_two(m)}" for h in sorted(hours) for m in sorted(minutes)
        )
    days = _field_values(dow, 0, 6)
    if days is None:
        return f"todo dia, {times}" if hours is not None else times
    names = ", ".join(_WEEKDAYS[day % 7] for day in sorted(days))
    return f"{names}, {times}"


def next_run(fields: list[str], now: datetime) -> datetime | None:
    """Próximo disparo a partir de ``now`` (com fuso), minuto a minuto."""
    minute, hour, dom, month, dow = (
        _field_values(fields[0], 0, 59),
        _field_values(fields[1], 0, 23),
        _field_values(fields[2], 1, 31),
        _field_values(fields[3], 1, 12),
        _field_values(fields[4], 0, 7),
    )
    if dow is not None and 7 in dow:
        dow.add(0)
    candidate = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    # ponytail: varredura de até 8 dias minuto a minuto (~11,5 mil passos por
    # job); troque por aritmética de campos se o cron ganhar agendas mensais.
    for _ in range(8 * 24 * 60):
        if (
            _matches(minute, candidate.minute)
            and _matches(hour, candidate.hour)
            and _matches(dom, candidate.day)
            and _matches(month, candidate.month)
            and _matches(dow, (candidate.weekday() + 1) % 7)
        ):
            return candidate
        candidate += timedelta(minutes=1)
    return None


def parse_cron(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Fuso (``CRON_TZ``) e entradas ``m h dom mon dow usuário comando``."""
    zone = "UTC"
    entries: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("CRON_TZ="):
            zone = line.split("=", 1)[1].strip() or zone
            continue
        parts = line.split(None, 6)
        if len(parts) < 7 or "=" in parts[0]:
            continue
        entries.append({"fields": parts[:5], "user": parts[5], "command": parts[6]})
    return zone, entries


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def latest_runs(root: Path) -> dict[str, dict[str, Any]]:
    """Resumo de ``data/run-state/latest-*.json`` (daily, full, vod, enrich)."""
    runs: dict[str, dict[str, Any]] = {}
    for kind in ("daily", "full", "vod", "vod-enrich"):
        state = _read_json(root / "data" / "run-state" / f"latest-{kind}.json")
        if not state:
            continue
        runs[kind] = {
            key: state.get(key)
            for key in (
                "status",
                "preset",
                "started_at",
                "finished_at",
                "duration",
                "exit_code",
                "slot",
                "requested_by",
                "last_log",
            )
            if state.get(key) is not None
        }
    return runs


# AUD-33: desde 2026-12-05 a agenda real são os timers do systemd da máquina de
# cálculo. O laptop grava os próximos disparos em ``schedule.json`` e a
# publicação o leva ao host; o cron do contêiner só vale sem esse arquivo. Antes,
# a aba Operações do host mostrava o cron antigo (daily 00:00, full sábado).
SYSTEMD_SCHEDULE_RELATIVE = Path("data/run-state/schedule.json")
TIMERS_RELATIVE = Path("deploy/systemd/laptop")
# Jobs do catálogo que, nos timers, têm outro nome ou vão dentro de outro job.
_TIMER_ALIASES = {"status": "publish", "vod-enrich": "vod"}
_SYSTEMD_WEEKDAYS = {
    "Mon": "seg",
    "Tue": "ter",
    "Wed": "qua",
    "Thu": "qui",
    "Fri": "sex",
    "Sat": "sáb",
    "Sun": "dom",
}


def describe_calendar(spec: str) -> str:
    """``Sun *-*-* 10:00`` vira ``dom 10:00``; o que não reconhece volta igual."""
    parts = spec.split()
    weekday = _SYSTEMD_WEEKDAYS.get(parts[0]) if parts else None
    if weekday:
        parts = parts[1:]
    if len(parts) != 2 or parts[0] != "*-*-*":
        return spec
    hours, _, minutes = parts[1].partition(":")
    try:
        times = ", ".join(
            f"{int(hour):02d}:{int(minutes[:2]):02d}" for hour in hours.split(",")
        )
    except ValueError:
        return spec
    return f"{weekday} {times}" if weekday else f"todo dia, {times}"


def _timer_calendars(root: Path, job: str) -> list[str]:
    path = root / TIMERS_RELATIVE / f"streamworks-job@{job}.timer"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [
        line.split("=", 1)[1].strip()
        for line in lines
        if line.startswith("OnCalendar=")
    ]


def systemd_schedule(root: Path) -> dict[str, Any] | None:
    """Agenda dos timers do cálculo, quando o ``schedule.json`` chegou ao host."""
    data = _read_json(root / SYSTEMD_SCHEDULE_RELATIVE)
    rows = data.get("jobs")
    if data.get("source") != "systemd" or not isinstance(rows, list):
        return None
    upcoming = {
        str(row["job"]): str(row["next"])
        for row in rows
        if isinstance(row, dict) and row.get("job") and row.get("next")
    }
    runs = latest_runs(root)
    jobs: list[dict[str, Any]] = []
    for job_id, _marker, label, description in JOB_CATALOG:
        timer = _TIMER_ALIASES.get(job_id, job_id)
        job: dict[str, Any] = {
            "id": job_id,
            "label": label,
            "description": description,
            "scheduled": timer in upcoming,
        }
        if timer in upcoming:
            job["next_run"] = upcoming[timer]
            calendars = _timer_calendars(root, timer)
            if timer != job_id:
                job["when"] = f"junto com o job {timer}"
            elif calendars:
                job["when"] = "; ".join(describe_calendar(c) for c in calendars)
        if job_id in runs:
            job["last_run"] = runs[job_id]
        jobs.append(job)
    return {
        "available": True,
        "source": "systemd",
        "generated_at": data.get("generated_at"),
        "timezone": os.environ.get("STREAMWORKS_PIPELINE_TZ", "America/Sao_Paulo"),
        "jobs": jobs,
    }


def schedule_overview(root: Path, now: datetime | None = None) -> dict[str, Any]:
    """Jobs agendados com próximo disparo e último run.

    Usa os timers da máquina de cálculo (``schedule.json``) quando existem; o
    cron do contêiner fica como fallback para quem roda o pipeline no host.
    """
    timers = systemd_schedule(root)
    if timers is not None:
        return timers
    cron_path = root / CRON_RELATIVE
    try:
        text = cron_path.read_text(encoding="utf-8")
    except OSError:
        return {"available": False, "timezone": None, "jobs": []}
    zone_name, entries = parse_cron(text)
    try:
        zone: timezone | ZoneInfo = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError):
        zone, zone_name = timezone.utc, "UTC"
    current = (now or datetime.now(timezone.utc)).astimezone(zone)
    runs = latest_runs(root)
    jobs: list[dict[str, Any]] = []
    for job_id, marker, label, description in JOB_CATALOG:
        # Um job pode ter várias linhas (o daily roda às 02:00 e às 14:00).
        matched = [entry for entry in entries if marker in entry["command"]]
        job: dict[str, Any] = {
            "id": job_id,
            "label": label,
            "description": description,
            "scheduled": bool(matched),
        }
        if matched:
            job["cron"] = "; ".join(" ".join(e["fields"]) for e in matched)
            whens = [describe_schedule(e["fields"]) for e in matched]
            daily = "todo dia, "
            job["when"] = (
                daily + ", ".join(w.removeprefix(daily) for w in whens)
                if all(w.startswith(daily) for w in whens)
                else "; ".join(whens)
            )
            upcoming = [next_run(e["fields"], current) for e in matched]
            job["next_run"] = _iso(min((t for t in upcoming if t), default=None))
            logs = {
                root / "logs" / Path(target.group(1)).name
                for e in matched
                if (target := _LOG_TARGET_RE.search(e["command"]))
            }
            mtimes = [log.stat().st_mtime for log in logs if log.is_file()]
            if mtimes:
                job["last_activity"] = _iso(datetime.fromtimestamp(max(mtimes), zone))
        if job_id in runs:
            job["last_run"] = runs[job_id]
        jobs.append(job)
    return {"available": True, "timezone": zone_name, "jobs": jobs}


def integrations_overview(env: Mapping[str, str]) -> list[dict[str, Any]]:
    """Quais integrações têm as variáveis preenchidas. Nunca devolve valores."""
    items = []
    for item_id, label, keys, description in INTEGRATIONS:
        missing = [key for key in keys if not str(env.get(key, "")).strip()]
        items.append(
            {
                "id": item_id,
                "label": label,
                "description": description,
                "configured": not missing,
                "missing": missing,
            }
        )
    return items


def network_overview(root: Path) -> dict[str, Any]:
    """VPN, egress, DNS e proxy do run mais recente que registrou conexão."""
    newest: dict[str, Any] = {}
    for kind in ("daily", "full", "vod"):
        state = _read_json(root / "data" / "run-state" / f"latest-{kind}.json")
        connection = state.get("connection")
        if isinstance(connection, dict) and str(
            connection.get("collected_at") or ""
        ) > str(newest.get("collected_at") or ""):
            newest = connection
    if not newest:
        return {"observed": False}
    vpn, egress, dns, proxy = (
        section if isinstance(section := newest.get(name), dict) else {}
        for name in ("vpn", "egress", "dns", "proxy")
    )
    head = str(newest.get("summary") or "").split(" · ", 1)[0]
    vpn_on = bool(
        egress.get("mullvad_exit_ip")
        or vpn.get("active")
        or vpn.get("tunnel_interface")
    )
    return {
        "observed": True,
        "observed_at": newest.get("collected_at"),
        "run_id": newest.get("run_id"),
        "run_kind": newest.get("run_kind"),
        "vpn_on": vpn_on,
        "vpn_label": head.removeprefix("VPN: ")
        if head.startswith("VPN: ")
        else ("ligada" if vpn_on else "desligada"),
        "egress": {
            key: egress.get(key)
            for key in ("ip", "city", "country", "organization")
            if egress.get(key)
        },
        "dns": {
            "unbound": bool(dns.get("unbound")),
            "resolvers": list(dns.get("resolv_conf") or []),
        },
        "tor_socks": bool(proxy.get("tor_socks")),
        "http_proxy": bool(
            proxy.get("http_proxy")
            or proxy.get("https_proxy")
            or proxy.get("all_proxy")
        ),
    }


def queue_overview(root: Path) -> dict[str, Any] | None:
    """Job ativo da fila durável, se houver."""
    state = _read_json(root / "data" / "pipeline-queue" / "state.json")
    if state.get("status") not in {"pending", "running"}:
        return None
    return {
        key: state.get(key)
        for key in ("id", "kind", "preset", "status", "requested_by", "created_at")
        if state.get(key) is not None
    }


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def preset_catalog(
    presets: Mapping[str, Mapping[str, int]],
    labels: Mapping[str, str],
    history_path: Path,
) -> list[dict[str, Any]]:
    """Presets com descrição, benchmark medido e estimativa de tempo."""
    history = _read_json(history_path).get("runs", [])
    rows = [row for row in history if isinstance(row, dict)]
    measured: dict[str, dict[str, Any]] = {}
    for preset_id in presets:
        runs = [row for row in rows if row.get("preset") == preset_id]
        stages = [
            row["stage_durations_seconds"]
            for row in runs
            if isinstance(row.get("stage_durations_seconds"), dict)
        ]
        validate = [
            float(stage["validate"]) for stage in stages if stage.get("validate")
        ]
        if not validate:
            continue
        measured[preset_id] = {
            "runs": len(validate),
            "validate_seconds": _median(validate),
            "total_seconds": _median([float(sum(stage.values())) for stage in stages]),
            "urls": _median([float(row["total"]) for row in runs if row.get("total")]),
            "valid": _median([float(row["valid"]) for row in runs if row.get("valid")]),
            "success_rate": _median(
                [float(row["success_rate"]) for row in runs if row.get("success_rate")]
            ),
            "kinds": sorted({str(row.get("run_kind")) for row in runs}),
            "last_date": max(str(row.get("date") or "") for row in runs) or None,
        }
    reference = max(measured, key=lambda key: measured[key]["runs"], default=None)
    catalog = []
    for preset_id, config in presets.items():
        workers, timeout = int(config["workers"]), int(config["timeout"])
        item: dict[str, Any] = {
            "id": preset_id,
            "label": labels.get(preset_id, preset_id.title()),
            "workers": workers,
            "timeout": timeout,
            "hint": f"{workers}w · {timeout}s",
            "description": PRESET_DESCRIPTIONS.get(preset_id, ""),
            "benchmark": measured.get(preset_id),
            "estimate_seconds": None,
            "estimate_basis": None,
        }
        if preset_id in measured:
            item["estimate_seconds"] = measured[preset_id]["validate_seconds"]
            item["estimate_basis"] = "benchmark"
        elif reference is not None:
            ref = presets[reference]
            # ponytail: a cauda de timeouts domina, então o tempo escala com
            # timeout/workers. Estimativa grosseira; o benchmark real substitui
            # assim que o preset rodar no pipeline.
            scale = (int(ref["workers"]) / workers) * (timeout / int(ref["timeout"]))
            item["estimate_seconds"] = round(
                measured[reference]["validate_seconds"] * scale, 1
            )
            item["estimate_basis"] = reference
        catalog.append(item)
    return catalog


def operations_overview(
    root: Path,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    return {
        "ok": True,
        "generated_at": _iso(now or datetime.now(timezone.utc)),
        "network": network_overview(root),
        "schedule": schedule_overview(root, now),
        "integrations": integrations_overview(os.environ if env is None else env),
        "runs": latest_runs(root),
        "queue": queue_overview(root),
        "classification": classification_overview(root),
    }


CLASSIFICATION_REPORT = Path("data") / "reports" / "classification-audit.json"


def classification_overview(root: Path) -> dict[str, Any]:
    """CAT-03: resumo da auditoria de classificação do último run publicado.

    ``tools/audit_channel_classification.py --index`` grava o relatório no
    ``post_publish.sh`` de cada run, e a publicação o leva ao host. A aba
    Operações mostra o total e as palavras-chave que mais puxam canais de
    outra categoria.
    """
    try:
        report = json.loads((root / CLASSIFICATION_REPORT).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"available": False}
    if not isinstance(report, Mapping):
        return {"available": False}
    findings = report.get("findings")
    findings = findings if isinstance(findings, Mapping) else {}
    keywords = [
        {
            "keyword": str(item.get("keyword", "")),
            "profile": str(item.get("profile", "")),
            "cards": _int_or_none(item.get("cards")) or 0,
        }
        for item in (findings.get("keyword_cross_category") or [])[:5]
        if isinstance(item, Mapping)
    ]
    families = [
        {
            "key": str(item.get("key", "")),
            "family": str(item.get("family", "")),
            "genre": str(item.get("genre", "")),
            "expected": str(item.get("expected", "")),
        }
        for item in (findings.get("index_family_outside_genre") or [])[:5]
        if isinstance(item, Mapping)
    ]
    totals = report.get("totals")
    return {
        "available": True,
        "run_id": report.get("run_id") or None,
        "generated_at": report.get("generated_at") or None,
        "cards": _int_or_none(report.get("cards")),
        "total": _int_or_none(report.get("total")) or 0,
        "totals": {
            str(name): _int_or_none(count) or 0
            for name, count in (totals.items() if isinstance(totals, Mapping) else [])
        },
        "keywords": keywords,
        "families": families,
    }


# ---------------------------------------------------------------------------
# OPS-03: versões do host, do cálculo, do índice e dos derivados
# ---------------------------------------------------------------------------

_REVISION_RE = re.compile(r"^[0-9a-f]{7,40}$")


def _read_small(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def code_revision(root: Path, env: Mapping[str, str] | None = None) -> str | None:
    """Commit do código que este processo roda.

    No contêiner vem de ``STREAMWORKS_REVISION`` (ENV do Dockerfile, gravado
    no build); fora dele, do ``.git`` do checkout. ``unknown`` vira ``None``.
    """
    value = (os.environ if env is None else env).get("STREAMWORKS_REVISION", "")
    value = value.strip()
    if _REVISION_RE.match(value):
        return value
    git = root / ".git"
    head = _read_small(git / "HEAD").strip()
    if head.startswith("ref: "):
        ref = head[5:].strip()
        value = _read_small(git / ref).strip()
        if not value:
            for line in _read_small(git / "packed-refs").splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    value = parts[0]
                    break
    else:
        value = head
    return value if _REVISION_RE.match(value) else None


def _short(value: object, size: int = 12) -> str:
    text = str(value or "")
    return text[:size] if text else "?"


def _int_or_none(value: object) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def versions_overview(
    *,
    code_revision: str | None,
    index_meta: Mapping[str, str] | None,
    published_run_id: str | None,
    pipeline_status: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Revisões e run_id que precisam bater para o catálogo valer.

    O host recebe o snapshot do cálculo, mas o código de cada lado é
    atualizado em momentos diferentes, e um índice de outro run some do Hub
    sem erro visível. Os avisos dizem o que diverge e o efeito na tela.
    """
    status = pipeline_status or {}
    compute = status.get("compute")
    compute = dict(compute) if isinstance(compute, Mapping) else None
    derivatives = status.get("derivatives")
    derivatives = dict(derivatives) if isinstance(derivatives, Mapping) else None
    index: dict[str, Any] | None = None
    if index_meta is not None:
        run_id = index_meta.get("run_id") or None
        index = {
            "run_id": run_id,
            "built_at": index_meta.get("built_at") or None,
            "cards": _int_or_none(index_meta.get("cards")),
            "urls": _int_or_none(index_meta.get("urls")),
            "matches_published": bool(published_run_id and run_id == published_run_id),
        }

    warnings: list[str] = []
    if index is None:
        warnings.append(
            "Índice de canais ausente: o Hub mostra o catálogo funcional, "
            "sem os filtros do índice."
        )
    elif published_run_id and not index["matches_published"]:
        warnings.append(
            f"Índice de canais do run {_short(index['run_id'], 8)}, mas o "
            f"snapshot publicado é {_short(published_run_id, 8)}: o Hub mostra "
            "o catálogo funcional."
        )
    if derivatives and derivatives.get("status") == "failed":
        steps = ", ".join(str(step) for step in derivatives.get("failed_steps") or [])
        warnings.append(
            f"Derivados do run {_short(derivatives.get('run_id'), 8)} "
            f"falharam: {steps or 'passo desconhecido'}."
        )
    if metadata is not None and not metadata.get("available"):
        # AUD-07: até 2026-12-10 o cache de fichas nunca chegava ao host, e o
        # Cinema ficava sem pôster e sinopse sem aviso nenhum.
        warnings.append(
            "Fichas do Cinema ausentes no host: filmes e séries aparecem sem "
            "pôster, sinopse e nota."
        )
    if code_revision is None:
        warnings.append(
            "Revisão do código do host desconhecida: a imagem foi construída "
            "sem STREAMWORKS_REVISION."
        )
    if compute:
        image_revision = compute.get("image_revision")
        # Desde a OPS-01 a imagem sai do origin/main, não do checkout; quem
        # ainda não grava ``main`` compara com o checkout, como antes.
        source = compute.get("main") or compute.get("checkout")
        source_name = "o main" if compute.get("main") else "o checkout"
        if not image_revision:
            warnings.append(
                "Imagem do cálculo sem revisão gravada: reconstrua com "
                "tools/ci/laptop_job.sh ou STREAMWORKS_REVISION no build."
            )
        elif source and image_revision != source:
            warnings.append(
                f"Imagem do cálculo em {_short(image_revision)}, {source_name} em "
                f"{_short(source)}: os jobs rodam o código da imagem até o "
                "próximo job reconstruí-la."
            )
        if compute.get("dirty") or (
            compute.get("branch") and compute.get("branch") != "main"
        ):
            warnings.append(
                "Checkout do cálculo fora do main ou com alterações locais: os "
                "scripts dos timers (laptop_job.sh, publish_to_host.sh) rodam "
                "dele; a imagem segue o main."
            )
        if code_revision and image_revision and code_revision != image_revision:
            warnings.append(
                f"Host roda {_short(code_revision)}, cálculo roda "
                f"{_short(image_revision)}."
            )
    return {
        "status": "warn" if warnings else "ok",
        "code_revision": code_revision,
        "compute": compute,
        "index": index,
        "published_run_id": published_run_id,
        "derivatives": derivatives,
        "metadata": dict(metadata) if metadata is not None else None,
        "warnings": warnings,
    }
