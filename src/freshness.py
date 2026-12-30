"""Frescor do que o host serve e alarme quando para de chegar (AUD-10).

O cálculo, a publicação, o bot e o watchdog moram na máquina de cálculo. Se ela
desliga ou o disco falha (2026-12-06: 44 publicações falharam sem aviso), nada
do lado dela avisa. Quem percebe é o host de publicação, que está sempre no ar:
este módulo mede a idade do que ele serve, e o control-room do host

- expõe ``/api/freshness`` (HTTP 200 com tudo em dia, 503 com algo velho),
  para o uptime-kuma do host monitorar;
- avisa no Telegram, pela outbox, uma vez por incidente.

Só lê ``mtime``: o rsync da publicação preserva o horário em que o cálculo
gravou cada arquivo, então a idade é a do dado, não a da cópia.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HOUR = 3600.0


@dataclass(frozen=True)
class Check:
    name: str
    label: str
    relative: str
    limit_env: str
    default_hours: float


# Limites: o daily sai às 04:00 e leva até ~3 h; o guia é refeito a cada 6 h; o
# VOD é semanal; o status de publicação é regravado a cada ciclo de 5 min.
CHECKS = (
    Check("publicacao", "publicação", "data/dashboard/pipeline-status.json",
          "STREAMWORKS_FRESHNESS_PUBLISH_HOURS", 1.0),
    Check("canais", "catálogo de canais", "playlists/current.json",
          "STREAMWORKS_FRESHNESS_LIVE_HOURS", 30.0),
    Check("guia", "guia de programação", "data/guide/index.json.gz",
          "STREAMWORKS_FRESHNESS_GUIDE_HOURS", 12.0),
    Check("vod", "catálogo de filmes e séries", "playlists/vod-current.json",
          "STREAMWORKS_FRESHNESS_VOD_HOURS", 8 * 24.0),
)  # fmt: skip


def _limit_hours(check: Check, env: Mapping[str, str]) -> float:
    try:
        value = float(env.get(check.limit_env, "") or check.default_hours)
    except ValueError:
        return check.default_hours
    return value if value > 0 else check.default_hours


def evaluate(
    root: Path, now: float | None = None, env: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Idade e estado de cada artefato servido; ``ok`` só com todos em dia."""
    now = time.time() if now is None else now
    env = os.environ if env is None else env
    items: list[dict[str, Any]] = []
    for check in CHECKS:
        limit = _limit_hours(check, env)
        try:
            mtime = (root / check.relative).stat().st_mtime
        except OSError:
            mtime = None
        age = None if mtime is None else max(0.0, (now - mtime) / HOUR)
        items.append(
            {
                "name": check.name,
                "label": check.label,
                "age_hours": None if age is None else round(age, 2),
                "limit_hours": limit,
                "updated_at": None if mtime is None else int(mtime),
                "ok": age is not None and age <= limit,
            }
        )
    return {"ok": all(item["ok"] for item in items), "checks": items}


def alert_key(item: Mapping[str, Any]) -> str:
    """Um aviso por incidente: muda só quando o arquivo volta a ser atualizado."""
    stamp = str(item.get("updated_at") or "ausente")
    digest = hashlib.sha256(f"{item['name']}:{stamp}".encode()).hexdigest()[:16]
    return f"freshness:{item['name']}:{digest}"


def alert_text(item: Mapping[str, Any]) -> tuple[str, str]:
    title = f"Host servindo {item['label']} velho"
    if item.get("age_hours") is None:
        body = "O arquivo não existe no host de publicação."
    else:
        body = (
            f"Última atualização há {item['age_hours']:.1f} h "
            f"(limite {item['limit_hours']:g} h). Confira a máquina de cálculo, "
            "o disco /mnt/devcache e o timer de publicação."
        )
    return title, body


Notifier = Callable[[str, str, str], None]


def notify_script(root: Path) -> Notifier:
    """Envia pelo ``notify_telegram.sh`` com chave de evento (dedup na outbox)."""
    script = root / "tools" / "ci" / "notify_telegram.sh"

    def send(key: str, title: str, body: str) -> None:
        subprocess.run(
            [str(script), "--warn", title, body],
            env={**os.environ, "STREAMWORKS_TELEGRAM_EVENT_KEY": key},
            check=True,
            capture_output=True,
            timeout=60,
        )

    return send


def alert_stale(root: Path, notifier: Notifier, now: float | None = None) -> int:
    """Avisa cada artefato velho; a outbox não repete a mesma chave."""
    sent = 0
    for item in evaluate(root, now)["checks"]:
        if item["ok"]:
            continue
        title, body = alert_text(item)
        try:
            notifier(alert_key(item), title, body)
        except (OSError, subprocess.SubprocessError):
            continue
        sent += 1
    return sent


def alerts_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Só no host de publicação: contêiner docker-local com Telegram configurado.

    O mesmo control-room roda no Hub desktop e na PWA da LAN, onde não há o que
    vigiar. ``STREAMWORKS_FRESHNESS_ALERTS=0`` desliga.
    """
    env = os.environ if env is None else env
    return (
        env.get("STREAMWORKS_BACKEND_MODE") == "docker-local"
        and bool(env.get("TELEGRAM_BOT_TOKEN"))
        and bool(env.get("TELEGRAM_CHAT_ID"))
        and env.get("STREAMWORKS_FRESHNESS_ALERTS", "1") != "0"
    )


def start_alert_loop(
    root: Path,
    stop: threading.Event,
    *,
    interval: float = 600.0,
    notifier: Notifier | None = None,
    enabled: Callable[[], bool] = lambda: True,
) -> threading.Thread:
    send = notifier or notify_script(root)

    def loop() -> None:
        # A primeira checagem espera um ciclo: no boot o publish ainda pode
        # estar a caminho.
        while not stop.wait(interval):
            if enabled():
                alert_stale(root, send)

    thread = threading.Thread(target=loop, daemon=True, name="freshness-alerts")
    thread.start()
    return thread
