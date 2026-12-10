"""Ajustes do pipeline editáveis pela UI, sem recriar contêineres.

O `.env` do compose só é relido quando o contêiner é recriado. Estes ajustes
ficam em `config/runtime_settings.json` (mesmo bind mount de `sources.txt`) e
os scripts de execução os aplicam por cima do `.env` no início de cada run.
Só chaves do catálogo abaixo são aceitas: segredos e caminhos continuam no
`.env`, fora do alcance da UI.
"""

from __future__ import annotations

import json
import math
import os
import shlex
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from iptv_presets import VALIDATION_PRESETS

FILE_NAME = "runtime_settings.json"


@dataclass(frozen=True)
class Setting:
    key: str
    group: str
    label: str
    help: str
    kind: str  # int | float | bool | choice
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()


SETTINGS: tuple[Setting, ...] = (
    Setting(
        "STREAMWORKS_PIPELINE_PRESET",
        "Execução",
        "Preset do pipeline",
        "Preset usado pelo daily agendado e pelos disparos da UI.",
        "choice",
        choices=tuple(VALIDATION_PRESETS),
    ),
    Setting(
        "STREAMWORKS_DISCOVERY_SCHEDULE",
        "Execução",
        "Agenda do discovery",
        "daily: todo run da madrugada; weekly: só no de sábado; always/off.",
        "choice",
        choices=("daily", "weekly", "always", "off"),
    ),
    Setting(
        "IPTV_PRESET_WORKERS",
        "Validação",
        "Workers do preset",
        "Sobrescreve os workers do preset escolhido.",
        "int",
        1,
        256,
    ),
    Setting(
        "IPTV_PRESET_WORKERS_VPN",
        "Validação",
        "Workers com VPN ativa",
        "Workers usados quando o egress passa pela VPN.",
        "int",
        1,
        256,
    ),
    Setting(
        "IPTV_HTTP_MAX_CONNECTIONS",
        "Validação",
        "Conexões HTTP simultâneas",
        "Teto global do cliente aiohttp na validação.",
        "int",
        1,
        512,
    ),
    Setting(
        "IPTV_ACTIVE_FIRST_PASS_TIMEOUT",
        "Validação",
        "Timeout da 1ª passagem (s)",
        "Tempo do ffmpeg antes de adiar o stream para a 2ª passagem.",
        "float",
        2,
        60,
    ),
    Setting(
        "IPTV_ACTIVE_TRANSIENT_RETRIES",
        "Validação",
        "Retentativas de falha transitória",
        "",
        "int",
        0,
        5,
    ),
    Setting(
        "IPTV_ACTIVE_DEFERRED_RETRIES",
        "Validação",
        "Passagens adiadas",
        "",
        "int",
        0,
        5,
    ),
    Setting(
        "IPTV_ACTIVE_DEFERRED_RETRY_LIMIT",
        "Validação",
        "Teto de streams na 2ª passagem",
        "",
        "int",
        0,
        100000,
    ),
    Setting(
        "STREAMWORKS_DAILY_DEFERRED_RETRY_LIMIT",
        "Validação",
        "Teto da 2ª passagem (daily)",
        "",
        "int",
        0,
        100000,
    ),
    Setting(
        "STREAMWORKS_FULL_DEFERRED_RETRY_LIMIT",
        "Validação",
        "Teto da 2ª passagem (full)",
        "",
        "int",
        0,
        100000,
    ),
    Setting(
        "IPTV_FULL_GATE_MODE",
        "Qualidade",
        "Modo do full gate",
        "enforcing reprova o run acima do teto; audit só registra.",
        "choice",
        choices=("enforcing", "audit"),
    ),
    Setting(
        "IPTV_FULL_MAX_TRANSIENT_PCT",
        "Qualidade",
        "Teto de transitórios (%)",
        "",
        "float",
        0,
        100,
    ),
    Setting(
        "IPTV_HEALTH_VALID_WARN_PCT",
        "Qualidade",
        "Queda de válidos para aviso (%)",
        "",
        "float",
        0,
        100,
    ),
    Setting(
        "IPTV_HEALTH_VALID_CRITICAL_PCT",
        "Qualidade",
        "Queda de válidos crítica (%)",
        "",
        "float",
        0,
        100,
    ),
    Setting(
        "IPTV_HOST_CIRCUIT_BREAKER",
        "Hosts",
        "Circuit breaker por host",
        "Para de testar um host após falhas seguidas no run.",
        "bool",
    ),
    Setting(
        "IPTV_HOST_CIRCUIT_BREAKER_DAILY",
        "Hosts",
        "Circuit breaker no daily",
        "No daily com sweet-full este valor substitui o geral.",
        "bool",
    ),
    Setting(
        "IPTV_HOST_CIRCUIT_PROBE_EVERY",
        "Hosts",
        "Sondagem de host aberto a cada N",
        "",
        "int",
        1,
        10000,
    ),
    Setting(
        "IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS",
        "Hosts",
        "Quarentena de hosts transitórios",
        "",
        "bool",
    ),
    Setting(
        "IPTV_SOURCE_FAILURE_STREAK",
        "Fontes",
        "Falhas seguidas para degradar",
        "",
        "int",
        1,
        30,
    ),
    Setting(
        "IPTV_SOURCE_RECOVERY_STREAK",
        "Fontes",
        "Sucessos seguidos para recuperar",
        "",
        "int",
        1,
        30,
    ),
    Setting(
        "IPTV_QUARANTINE_REVIVAL_STREAK",
        "Fontes",
        "Sucessos para sair da quarentena",
        "",
        "int",
        1,
        30,
    ),
    Setting(
        "IPTV_FFMPEG_MEMORY_LIMIT_MIB",
        "Recursos",
        "Memória por ffmpeg (MiB)",
        "",
        "int",
        64,
        8192,
    ),
    Setting(
        "IPTV_FFMPEG_THREADS",
        "Recursos",
        "Threads por ffmpeg",
        "",
        "int",
        1,
        16,
    ),
    Setting(
        "IPTV_FFMPEG_MIN_AVAILABLE_MIB",
        "Recursos",
        "Memória livre mínima (MiB)",
        "Abaixo disto novos ffmpeg esperam.",
        "int",
        0,
        65536,
    ),
    Setting(
        "IPTV_CACHE_REVALIDATE_SAMPLE_PCT",
        "Cache",
        "Amostra revalidada do cache (%)",
        "",
        "float",
        0,
        100,
    ),
    Setting(
        "IPTV_CACHE_ADAPTIVE_VALID_TTL",
        "Cache",
        "TTL adaptativo de válidos (s)",
        "",
        "int",
        0,
        604800,
    ),
    # PIPE-04: cadência por tipo de run. Os timers do systemd da máquina de
    # cálculo leem estes valores (tools/ci/job_cadence.py) em até 5 minutos;
    # o lock global impede dois jobs pesados ao mesmo tempo.
    Setting(
        "STREAMWORKS_CADENCE_DAILY",
        "Agenda",
        "Cadência do daily linear",
        "24h: todo dia às 04:00; 12h, 8h e 6h repetem a partir das 04:00.",
        "choice",
        choices=("24h", "12h", "8h", "6h"),
    ),
    Setting(
        "STREAMWORKS_CADENCE_FULL",
        "Agenda",
        "Cadência da full-validation",
        "weekly: quarta às 12:00; twice-weekly: quarta e sábado às 12:00.",
        "choice",
        choices=("weekly", "twice-weekly"),
    ),
    Setting(
        "STREAMWORKS_CADENCE_VOD",
        "Agenda",
        "Cadência do VOD",
        "weekly: domingo às 12:00; twice-weekly: domingo e quinta às 12:00.",
        "choice",
        choices=("weekly", "twice-weekly"),
    ),
    Setting("IPTV_LOGO_SCAN", "Logos", "Varredura de logos", "", "bool"),
    Setting(
        "IPTV_LOGO_CONCURRENCY",
        "Logos",
        "Concorrência de logos",
        "",
        "int",
        1,
        128,
    ),
)
BY_KEY = {setting.key: setting for setting in SETTINGS}

#: Ajuste de cadência → (job do timer, padrão, ``OnCalendar`` por escolha).
#: O padrão repete o ``deploy/systemd/laptop/streamworks-job@<job>.timer``.
JOB_CADENCES: dict[str, tuple[str, str, dict[str, str]]] = {
    "STREAMWORKS_CADENCE_DAILY": (
        "daily",
        "24h",
        {
            "24h": "*-*-* 04:00",
            "12h": "*-*-* 04,16:00",
            "8h": "*-*-* 04,12,20:00",
            "6h": "*-*-* 04,10,16,22:00",
        },
    ),
    "STREAMWORKS_CADENCE_FULL": (
        "full",
        "weekly",
        {"weekly": "Wed *-*-* 12:00", "twice-weekly": "Wed,Sat *-*-* 12:00"},
    ),
    "STREAMWORKS_CADENCE_VOD": (
        "vod",
        "weekly",
        {"weekly": "Sun *-*-* 12:00", "twice-weekly": "Sun,Thu *-*-* 12:00"},
    ),
}


def job_calendars(values: dict[str, str]) -> dict[str, tuple[str, bool]]:
    """``job → (OnCalendar, é o padrão)`` para os timers da máquina de cálculo.

    ``values`` junta o ``.env`` e os ajustes salvos pela UI (estes por cima).
    Valor fora das escolhas vale o padrão: um ajuste estragado nunca deixa o
    timer sem horário.
    """
    calendars: dict[str, tuple[str, bool]] = {}
    for key, (job, default, choices) in JOB_CADENCES.items():
        choice = values.get(key, default)
        if choice not in choices:
            choice = default
        calendars[job] = (choices[choice], choice == default)
    return calendars


def settings_path(config_dir: Path) -> Path:
    return config_dir / FILE_NAME


def _normalize(setting: Setting, value: object) -> str:
    """Converte o valor da UI para a forma que o `.env` usaria."""
    if setting.kind == "bool":
        if isinstance(value, bool):
            return "1" if value else "0"
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return "1"
        if text in {"0", "false", "no", "off"}:
            return "0"
        raise ValueError("esperado verdadeiro/falso")
    if setting.kind == "choice":
        text = str(value).strip()
        if text not in setting.choices:
            raise ValueError(f"valor fora de {', '.join(setting.choices)}")
        return text
    if isinstance(value, bool):
        raise ValueError("esperado número")
    number = float(value)  # type: ignore[arg-type]
    # "1e999", "Infinity" e "NaN" viram float válido; infinito derrubava o
    # int() com OverflowError e NaN passava por todos os limites (COV-15).
    if not math.isfinite(number):
        raise ValueError("esperado número finito")
    if setting.kind == "int":
        if number != int(number):
            raise ValueError("esperado inteiro")
        number = int(number)
    if setting.minimum is not None and number < setting.minimum:
        raise ValueError(f"mínimo {setting.minimum:g}")
    if setting.maximum is not None and number > setting.maximum:
        raise ValueError(f"máximo {setting.maximum:g}")
    return str(number)


def validate(values: object) -> tuple[dict[str, str], dict[str, str]]:
    """Retorna (valores normalizados, erros por chave). Vazio/None remove o ajuste."""
    if not isinstance(values, dict):
        return {}, {"_": "esperado objeto chave→valor"}
    clean: dict[str, str] = {}
    errors: dict[str, str] = {}
    for key, value in values.items():
        setting = BY_KEY.get(str(key))
        if setting is None:
            errors[str(key)] = "chave não editável pela UI"
            continue
        if value is None or value == "":
            continue
        try:
            clean[setting.key] = _normalize(setting, value)
        except (TypeError, ValueError) as exc:
            errors[setting.key] = str(exc)
    return clean, errors


def load(config_dir: Path) -> dict[str, str]:
    """Overrides válidos gravados; arquivo ausente ou corrompido não derruba o run."""
    try:
        raw = json.loads(settings_path(config_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    clean, _ = validate(raw.get("env") if isinstance(raw, dict) else None)
    return clean


def save(config_dir: Path, values: object) -> dict:
    clean, errors = validate(values)
    if errors:
        summary = "; ".join(f"{key}: {msg}" for key, msg in errors.items())
        return {"ok": False, "errors": errors, "error": summary}
    path = settings_path(config_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"env": clean}, ensure_ascii=False, indent=2, sort_keys=True)
    # Escrita atômica: um run que começa no meio do save lê o arquivo antigo.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".runtime_settings.")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text + "\n")
    os.replace(tmp, path)
    return {"ok": True, "env": clean}


def payload(config_dir: Path, environ: dict[str, str] | None = None) -> dict:
    """Schema + valores salvos + o que o `.env` define, para a UI comparar."""
    env = os.environ if environ is None else environ
    return {
        "ok": True,
        "settings": [asdict(setting) for setting in SETTINGS],
        "values": load(config_dir),
        "base": {s.key: env[s.key] for s in SETTINGS if s.key in env},
    }


def shell_exports(config_dir: Path) -> str:
    return "".join(
        f"export {key}={shlex.quote(value)}\n"
        for key, value in load(config_dir).items()
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] != "--export":
        print("uso: runtime_settings.py --export CONFIG_DIR", file=sys.stderr)
        return 2
    sys.stdout.write(shell_exports(Path(args[1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
