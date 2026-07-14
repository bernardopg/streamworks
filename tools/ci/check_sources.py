#!/usr/bin/env python3
"""Vigia as fontes do sources.txt e imprime transições de estado (1 por linha).

Fontes ativas: reaproveita fetch.json + ranking.csv do último relatório do
pipeline (zero downloads extras). Fontes em quarentena (linhas comentadas):
baixa a playlist, resolve DNS dos hosts de stream e testa uma amostra HTTP.

Sem saída = nada mudou desde a última execução. O watchdog transforma cada
linha em alerta Telegram. Estado persistido em data/source_watch.json.
"""

from __future__ import annotations

import csv
import json
import os
import socket
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks"))
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) StreamWorks/1.0"
PLAYLIST_MAX_BYTES = 5 * 1024 * 1024
MAX_HOSTS = 10
MAX_SAMPLES = 3


def parse_sources(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Separa fontes ativas e em quarentena (comentadas). name -> url."""
    active: dict[str, str] = {}
    quarantined: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        commented = stripped.startswith("#")
        if commented:
            stripped = stripped.lstrip("#").strip()
        parts = stripped.split("|")
        if len(parts) < 2 or not parts[1].startswith(("http://", "https://")):
            continue
        (quarantined if commented else active)[parts[0]] = parts[1]
    return active, quarantined


def _latest_report_dir(root: Path) -> Path | None:
    reports = [path for path in (root / "data" / "reports").glob("*") if path.is_dir()]
    return max(reports, key=lambda path: path.name, default=None)


def active_status(report_dir: Path, names: set[str]) -> dict[str, tuple[bool, str]]:
    """Estado das fontes ativas a partir dos relatórios do pipeline."""
    status: dict[str, tuple[bool, str]] = {}
    try:
        fetched = json.loads((report_dir / "fetch.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return status
    for entry in fetched:
        name = entry.get("name")
        if name not in names:
            continue
        ok = entry.get("status") == "ok"
        detail = str(entry.get("detail", ""))[:80]
        # Fonte multiarquivo: um fetch com falha já marca a fonte.
        prev_ok, prev_detail = status.get(name, (True, ""))
        status[name] = (prev_ok and ok, detail if not ok else prev_detail)
    try:
        with (report_dir / "ranking.csv").open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                name = row.get("source", "")
                if name not in names or name not in status:
                    continue
                ok, detail = status[name]
                total = int(float(row.get("total") or 0))
                valid = int(float(row.get("valid") or 0))
                if ok and total >= 10 and valid == 0:
                    status[name] = (False, f"0/{total} streams válidos")
    except (OSError, ValueError):
        pass
    return status


def _resolves(host: str) -> bool:
    try:
        socket.getaddrinfo(host, None)
        return True
    except OSError:
        return False


def probe_quarantined(url: str) -> tuple[bool, str]:
    """True quando a playlist tem host de stream vivo respondendo HTTP 2xx."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = response.read(PLAYLIST_MAX_BYTES).decode("utf-8", "replace")
    except (OSError, ValueError):
        return False, "playlist inacessível"
    stream_urls: list[str] = []
    hosts: dict[str, str] = {}
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith(("http://", "https://")):
            continue
        stream_urls.append(line)
        host = urlsplit(line).hostname or ""
        if host and host not in hosts:
            hosts[host] = line
        if len(hosts) >= MAX_HOSTS:
            break
    if not hosts:
        return False, "playlist sem URLs de stream"
    alive_hosts = [host for host in hosts if _resolves(host)]
    if not alive_hosts:
        return False, f"nenhum dos {len(hosts)} hosts resolve DNS"
    for host in alive_hosts[:MAX_SAMPLES]:
        request = urllib.request.Request(
            hosts[host],
            headers={"User-Agent": USER_AGENT, "Range": "bytes=0-1023"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                if 200 <= response.status < 300:
                    return True, f"host {host} respondendo"
        except (OSError, ValueError):
            continue
    return False, f"{len(alive_hosts)} hosts resolvem mas amostra não responde"


def main() -> None:
    sources_file = ROOT / "config" / "sources.txt"
    state_file = ROOT / "data" / "source_watch.json"
    active, quarantined = parse_sources(sources_file.read_text(encoding="utf-8"))

    results: dict[str, tuple[bool, str]] = {}
    report_dir = _latest_report_dir(ROOT)
    if report_dir is not None:
        results.update(active_status(report_dir, set(active)))
    for name, url in quarantined.items():
        results[name] = probe_quarantined(url)

    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        state = {}

    for name, (ok, detail) in sorted(results.items()):
        previous = state.get(name)
        if previous is not None and previous != ok:
            if ok and name in quarantined:
                print(
                    f"Fonte em quarentena '{name}' REVIVEU ({detail}). "
                    "Considere reativar no sources.txt."
                )
            elif ok:
                print(f"Fonte '{name}' voltou ao normal ({detail}).")
            else:
                print(f"Fonte '{name}' QUEBROU ({detail}).")
        state[name] = ok

    # Remove fontes que saíram do sources.txt.
    state = {name: value for name, value in state.items() if name in results}
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
