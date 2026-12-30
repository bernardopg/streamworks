"""Ajustes do pipeline editáveis pela UI, sem recriar contêineres.

O `.env` do compose só é relido quando o contêiner é recriado. Estes ajustes
ficam em `config/runtime_settings.json` (mesmo bind mount de `sources.txt`) e
os scripts de execução os aplicam por cima do `.env` no início de cada run.
Apenas chaves do catálogo entram no arquivo. Credenciais ficam em outro volume.
"""

from __future__ import annotations

import math
import os
import secrets
import shlex
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import runtime_config
import secret_store
from iptv_presets import DEFAULT_PIPELINE_PRESET, VALIDATION_PRESETS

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
        "int",
        2,
        60,
    ),
    Setting(
        "IPTV_ACTIVE_TRANSIENT_RETRIES",
        "Validação",
        "Retentativas de falha transitória",
        "Quantas vezes repetir uma sondagem após uma falha temporária.",
        "int",
        0,
        5,
    ),
    Setting(
        "IPTV_ACTIVE_DEFERRED_RETRIES",
        "Validação",
        "Passagens adiadas",
        "Zero desliga a segunda passagem. Qualquer valor positivo a habilita.",
        "int",
        0,
        5,
    ),
    Setting(
        "IPTV_ACTIVE_DEFERRED_RETRY_LIMIT",
        "Validação",
        "Teto de streams na 2ª passagem",
        "Limita os itens adiados quando o job não define seu próprio teto.",
        "int",
        0,
        100000,
    ),
    Setting(
        "STREAMWORKS_DAILY_DEFERRED_RETRY_LIMIT",
        "Validação",
        "Teto da 2ª passagem (daily)",
        "Substitui o limite geral na validação diária do preset sweet-full.",
        "int",
        0,
        100000,
    ),
    Setting(
        "STREAMWORKS_FULL_DEFERRED_RETRY_LIMIT",
        "Validação",
        "Teto da 2ª passagem (full)",
        "Substitui o limite geral na validação completa.",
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
        "Acima deste percentual, o modo enforcing impede a publicação.",
        "float",
        0,
        100,
    ),
    Setting(
        "IPTV_HEALTH_VALID_WARN_PCT",
        "Qualidade",
        "Queda de válidos para aviso (%)",
        "Dispara aviso quando a quantidade de canais válidos cai além deste percentual.",
        "float",
        0,
        100,
    ),
    Setting(
        "IPTV_HEALTH_VALID_CRITICAL_PCT",
        "Qualidade",
        "Queda de válidos crítica (%)",
        "Eleva o alerta para crítico quando a queda ultrapassa este percentual.",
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
        "Com o circuito aberto, testa um em cada N itens para detectar recuperação.",
        "int",
        1,
        10000,
    ),
    Setting(
        "IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS",
        "Hosts",
        "Quarentena de hosts transitórios",
        "Isola hosts com falhas temporárias recorrentes. O padrão depende do job.",
        "bool",
    ),
    Setting(
        "IPTV_SOURCE_FAILURE_STREAK",
        "Fontes",
        "Falhas seguidas para degradar",
        "Após esta sequência, a verificação de fontes degrada a fonte ativa.",
        "int",
        1,
        30,
    ),
    Setting(
        "IPTV_SOURCE_RECOVERY_STREAK",
        "Fontes",
        "Sucessos seguidos para recuperar",
        "Quantidade de verificações bem-sucedidas para recuperar uma fonte degradada.",
        "int",
        1,
        30,
    ),
    Setting(
        "IPTV_QUARANTINE_REVIVAL_STREAK",
        "Fontes",
        "Sucessos para sair da quarentena",
        "Quantidade de verificações bem-sucedidas antes de reativar uma fonte isolada.",
        "int",
        1,
        30,
    ),
    Setting(
        "IPTV_FFMPEG_MEMORY_LIMIT_MIB",
        "Recursos",
        "Memória por ffmpeg (MiB)",
        "Limita a memória de cada processo de sondagem, em MiB.",
        "int",
        64,
        8192,
    ),
    Setting(
        "IPTV_FFMPEG_THREADS",
        "Recursos",
        "Threads por ffmpeg",
        "Controla o paralelismo interno de cada processo de sondagem.",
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
        "Percentual das entradas em cache que voltam à validação.",
        "float",
        0,
        100,
    ),
    Setting(
        "IPTV_CACHE_ADAPTIVE_VALID_TTL",
        "Cache",
        "TTL adaptativo de válidos (s)",
        "Tempo de validade de uma confirmação adaptativa, em segundos.",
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
    Setting(
        "IPTV_LOG_REQUESTS",
        "Control Room",
        "Registrar pedidos",
        "Ativa o log HTTP no próximo pedido.",
        "bool",
    ),
    Setting(
        "IPTV_LOGO_SCAN",
        "Logos",
        "Varredura de logos",
        "Verifica as imagens dos canais.",
        "bool",
    ),
    Setting(
        "IPTV_LOGO_CONCURRENCY",
        "Logos",
        "Concorrência de logos",
        "Limita as verificações simultâneas de imagens.",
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
        except (TypeError, ValueError, OverflowError) as exc:
            errors[setting.key] = str(exc)
    return clean, errors


_DEFAULTS = {
    "STREAMWORKS_PIPELINE_PRESET": DEFAULT_PIPELINE_PRESET,
    "STREAMWORKS_DISCOVERY_SCHEDULE": "daily",
    "IPTV_PRESET_WORKERS": "",
    "IPTV_PRESET_WORKERS_VPN": "56",
    "IPTV_HTTP_MAX_CONNECTIONS": "",
    "IPTV_ACTIVE_FIRST_PASS_TIMEOUT": "8",
    "IPTV_ACTIVE_TRANSIENT_RETRIES": "1",
    "IPTV_ACTIVE_DEFERRED_RETRIES": "1",
    "IPTV_ACTIVE_DEFERRED_RETRY_LIMIT": "0",
    "STREAMWORKS_DAILY_DEFERRED_RETRY_LIMIT": "0",
    "STREAMWORKS_FULL_DEFERRED_RETRY_LIMIT": "0",
    "IPTV_FULL_GATE_MODE": "enforcing",
    "IPTV_FULL_MAX_TRANSIENT_PCT": "20",
    "IPTV_HEALTH_VALID_WARN_PCT": "8",
    "IPTV_HEALTH_VALID_CRITICAL_PCT": "15",
    "IPTV_HOST_CIRCUIT_BREAKER": "1",
    "IPTV_HOST_CIRCUIT_BREAKER_DAILY": "1",
    "IPTV_HOST_CIRCUIT_PROBE_EVERY": "50",
    "IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS": "",
    "IPTV_SOURCE_FAILURE_STREAK": "2",
    "IPTV_SOURCE_RECOVERY_STREAK": "2",
    "IPTV_QUARANTINE_REVIVAL_STREAK": "3",
    "IPTV_FFMPEG_MEMORY_LIMIT_MIB": "640",
    "IPTV_FFMPEG_THREADS": "1",
    "IPTV_FFMPEG_MIN_AVAILABLE_MIB": "512",
    "IPTV_CACHE_REVALIDATE_SAMPLE_PCT": "5",
    "IPTV_CACHE_ADAPTIVE_VALID_TTL": "3600",
    "IPTV_LOGO_SCAN": "1",
    "IPTV_LOGO_CONCURRENCY": "8",
    "IPTV_LOG_REQUESTS": "0",
    **{key: row[1] for key, row in JOB_CADENCES.items()},
}


def _schema(setting: Setting) -> dict:
    key = setting.key
    consumers = ["pipeline"]
    if key in JOB_CADENCES:
        consumers = ["scheduler"]
    elif key == "IPTV_LOG_REQUESTS":
        consumers = ["control-room"]
    elif key in {
        "IPTV_PRESET_WORKERS_VPN",
        "IPTV_PRESET_WORKERS",
        "STREAMWORKS_PIPELINE_PRESET",
    }:
        consumers.append("bot")
    default = _DEFAULTS[key]
    return dict(
        asdict(setting),
        default=default,
        placeholder=default or "Automático conforme o run",
        consumers=consumers,
        apply="immediate" if consumers == ["control-room"] else "next_run",
    )


def _values(raw: dict) -> dict[str, str]:
    return validate(raw.get("env"))[0]


def load(config_dir: Path) -> dict[str, str]:
    return _values(runtime_config.read(settings_path(config_dir)))


def get(config_dir: Path, key: str, fallback: str = "") -> str:
    env = runtime_config.read(settings_path(config_dir)).get("env")
    value = env.get(key) if isinstance(env, dict) else None
    if value is not None and key in BY_KEY:
        try:
            return _normalize(BY_KEY[key], value)
        except (TypeError, ValueError, OverflowError):
            pass
    return os.environ.get(key, fallback)


def save(config_dir: Path, values: object) -> dict:
    clean, errors = validate(values)
    if errors:
        summary = "; ".join(f"{key}: {msg}" for key, msg in errors.items())
        return {"ok": False, "errors": errors, "error": summary}
    record = {
        "env": clean,
        "version": secrets.token_hex(8),
        "updated_at": runtime_config.now(),
    }
    with runtime_config.locked(config_dir):
        runtime_config.write(settings_path(config_dir), record)
    return {"ok": True, "env": clean}


def _origins(path: Path, base: dict[str, str]) -> dict[str, str]:
    # Como container_env, compare o ambiente do processo com o arquivo
    # montado. Nunca execute o .env para atender a uma consulta HTTP.
    unknown = ".env ou compose"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return dict.fromkeys(base, unknown)
    origins = dict.fromkeys(base, "compose")
    for line in lines:
        key, sep, raw = line.strip().removeprefix("export ").partition("=")
        if not sep or key not in base:
            continue
        try:
            parts = shlex.split(raw, comments=True)
        except ValueError:
            origins[key] = unknown
            continue
        if "$" in raw or len(parts) > 1:
            origins[key] = unknown
        else:
            origins[key] = ".env" if (parts or [""])[0] == base[key] else "compose"
    return origins


def payload(config_dir: Path, environ: dict[str, str] | None = None) -> dict:
    env = os.environ if environ is None else environ
    raw = runtime_config.read(settings_path(config_dir))
    base = {s.key: env[s.key] for s in SETTINGS if s.key in env}
    return {
        "ok": True,
        "settings": [_schema(setting) for setting in SETTINGS],
        "values": _values(raw),
        "base": base,
        "origins": _origins(config_dir.parent / ".env", base),
        "version": raw.get("version", ""),
        "updated_at": raw.get("updated_at", ""),
        "run_version": runtime_config.read(config_dir / "runtime_run.json").get(
            "version", ""
        ),
    }


def job_environment(config_dir: Path) -> dict[str, str]:
    raw = runtime_config.read(settings_path(config_dir))
    values = _values(raw)
    # Só o runner consome estas duas chaves. Nunca exportar tokens de controle.
    for key, value in secret_store.overrides(config_dir).items():
        if key in {"TMDB_API_TOKEN", "TELEGRAM_BOT_TOKEN"}:
            values[key] = value
    version = raw.get("version", "")
    values["STREAMWORKS_SETTINGS_VERSION"] = version if isinstance(version, str) else ""
    if version or (config_dir / "runtime_run.json").exists():
        try:
            runtime_config.write(config_dir / "runtime_run.json", {"version": version})
        except OSError:
            # Uma montagem somente leitura não pode descartar os ajustes do job.
            print("Registro da versão indisponível", file=sys.stderr)
    return values


def shell_exports(config_dir: Path) -> str:
    return "".join(
        f"export {key}={shlex.quote(value)}\n"
        for key, value in job_environment(config_dir).items()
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
