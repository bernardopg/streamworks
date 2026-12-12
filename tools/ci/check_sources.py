#!/usr/bin/env python3
"""Vigia as fontes do sources.txt e imprime transições de estado (1 por linha).

Fontes ativas (configuradas e descobertas): reaproveita fetch.json + ranking.csv
do relatório corrente do pipeline (zero downloads extras). Fontes em quarentena
(linhas comentadas): baixa a playlist, resolve DNS dos hosts de stream e testa
uma amostra HTTP.

Sem saída = nada mudou desde a última execução. Relatório ausente, inválido ou
desatualizado vira um alerta único de cobertura parcial e nunca apaga o estado.
O watchdog transforma cada linha em alerta Telegram. Estado persistido em
data/source_watch.json.
"""

from __future__ import annotations

import csv
import concurrent.futures as cf
import json
import math
import os
import random
import re
import socket
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks"))
# AUD-47: formatador pt-BR único das mensagens (as linhas vão ao Telegram).
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from iptv_number_format import fmt_int  # noqa: E402

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) StreamWorks/1.0"
PLAYLIST_MAX_BYTES = 5 * 1024 * 1024
# AUD-49: o vigia testava os 3 primeiros hosts da playlist e julgava a fonte
# inteira por eles. Em 2026-12-12 uma fonte com metade da amostra aleatória
# respondendo foi dada como instável porque os três do topo estavam mortos.
# Agora a amostra é sorteada entre os hosts da playlist toda e o veredito é
# por proporção.
MAX_HOSTS = 400
MAX_SAMPLES = 8
#: Parte da amostra que precisa responder para a fonte contar como viva.
MIN_ALIVE_RATIO = 0.25
MAX_QUARANTINE_WORKERS = 6
ACTIVE_FAILURE_THRESHOLD = int(os.environ.get("IPTV_SOURCE_FAILURE_STREAK", "2"))
ACTIVE_RECOVERY_THRESHOLD = int(os.environ.get("IPTV_SOURCE_RECOVERY_STREAK", "2"))
QUARANTINE_REVIVAL_THRESHOLD = int(
    os.environ.get("IPTV_QUARANTINE_REVIVAL_STREAK", "3")
)
QUARANTINE_LOSS_THRESHOLD = int(os.environ.get("IPTV_QUARANTINE_LOSS_STREAK", "2"))


# Mesma regra de ``OPERATOR_ARCHIVE_TAG_RE`` em ``src/iptv_pipeline.py``; o
# vigia roda sem importar o pipeline, por isso a cópia.
ARCHIVE_TAG_RE = re.compile(r"^\[[^\]]+\]\s*")


def _today() -> str:
    """Data local do droplet, isolada para tornar as regras testáveis."""
    return date.today().isoformat()


def parse_sources(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Separa fontes ativas e em quarentena (comentadas). name -> url."""
    active: dict[str, str] = {}
    quarantined: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        commented = stripped.startswith("#")
        if commented:
            stripped = stripped.lstrip("#").strip()
            # ``# [motivo data] <linha>`` é arquivamento do operador (AUD-43),
            # não quarentena: o vigia não sonda nem sugere reativar.
            if ARCHIVE_TAG_RE.match(stripped):
                continue
        parts = stripped.split("|")
        if len(parts) < 2 or not parts[1].startswith(("http://", "https://")):
            continue
        (quarantined if commented else active)[parts[0]] = parts[1]
    return active, quarantined


def archived_active_lines(text: str) -> list[str]:
    """Linhas ativas cujo nome traz etiqueta de arquivamento (AUD-43).

    ``# [motivo data] <linha>`` é arquivamento do operador. Sem o ``#`` a
    etiqueta vira parte do nome e a fonte volta ao fetch com nome inválido;
    o pipeline a recusa e o vigia reprova para o erro não passar calado.
    """
    found: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name = stripped.split("|", 1)[0].strip()
        if ARCHIVE_TAG_RE.match(name):
            found.append(f"linha {number} ({name})")
    return found


def _latest_report_dir(root: Path) -> Path | None:
    reports = [path for path in (root / "data" / "reports").glob("*") if path.is_dir()]
    return max(reports, key=lambda path: path.name, default=None)


def active_status(
    report_dir: Path, names: set[str]
) -> tuple[dict[str, tuple[bool, str]], list[str], bool]:
    """Estado das fontes ativas a partir dos relatórios do pipeline.

    O terceiro retorno indica se ``fetch.json`` pôde ser usado.  Essa distinção
    é importante: relatório indisponível é estado *desconhecido*, nunca uma
    lista vazia de fontes saudáveis ou quebradas.
    """
    status: dict[str, tuple[bool, str]] = {}
    try:
        fetched = json.loads((report_dir / "fetch.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return status, ["fetch.json ausente ou inválido"], False
    if not isinstance(fetched, list):
        return status, ["fetch.json tem formato inválido"], False

    fetched_names: set[str] = set()
    for entry in fetched:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        if not isinstance(name, str) or name not in names:
            continue
        fetched_names.add(name)
        # ``recovered`` usa mirror ou cache recente e participa do merge. É
        # degradação operacional, não fonte quebrada; alertas próprios já
        # expõem a recuperação sem alimentar uma quarentena falsa.
        ok = entry.get("status") in {"ok", "recovered"}
        detail = str(entry.get("detail", ""))[:80]
        # Fonte multiarquivo: um fetch com falha já marca a fonte.
        prev_ok, prev_detail = status.get(name, (True, ""))
        status[name] = (
            prev_ok and ok,
            detail if (not ok or entry.get("status") == "recovered") else prev_detail,
        )

    # Um item configurado que não chegou ao manifest também precisa ser
    # investigado; antes ele era silenciosamente removido do estado do vigia.
    for name in names - fetched_names:
        status[name] = (False, "ausente do fetch.json")

    warnings: list[str] = []
    try:
        with (report_dir / "ranking.csv").open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                name = row.get("source", "")
                if name not in names or name not in status:
                    continue
                ok, detail = status[name]
                total = int(float(row.get("total") or 0))
                tested = int(float(row.get("tested") or total))
                valid = int(float(row.get("valid") or 0))
                if ok and tested >= 10 and valid == 0:
                    status[name] = (
                        False,
                        f"0/{fmt_int(tested)} streams testados válidos",
                    )
    except (OSError, ValueError, csv.Error):
        warnings.append("ranking.csv ausente ou inválido; checagem de 0 válidos pulada")
    return status, warnings, True


def active_and_quarantined_sources(root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Carrega fontes configuradas e as descobertas que entram no fetch diário."""
    active, quarantined = parse_sources(
        (root / "config" / "sources.txt").read_text(encoding="utf-8")
    )
    # O pipeline publica em ``data/discovered``; ``data/discovery`` existiu em
    # versões antigas e continua aceito durante migração de droplets.
    discovered = list(
        (root / "data" / "discovered").glob("*/discovered_sources.txt")
    ) + list((root / "data" / "discovery").glob("*/discovered_sources.txt"))
    if discovered:
        latest = max(discovered, key=lambda path: path.parent.name)
        discovered_active, _ = parse_sources(latest.read_text(encoding="utf-8"))
        # A configuração explícita é a fonte de verdade em caso de colisão.
        active.update(
            {name: url for name, url in discovered_active.items() if name not in active}
        )
    return active, quarantined


def _resolves(host: str) -> bool:
    try:
        socket.getaddrinfo(host, None)
        return True
    except OSError:
        return False


def _sample_hosts(hosts: list[str], seed: str) -> list[str]:
    """Até ``MAX_SAMPLES`` hosts sorteados; mesma semente, mesma amostra."""
    if len(hosts) <= MAX_SAMPLES:
        return list(hosts)
    return random.Random(seed).sample(hosts, MAX_SAMPLES)


def probe_quarantined(url: str) -> tuple[bool, str]:
    """True quando parte suficiente de uma amostra de hosts responde HTTP 2xx.

    A amostra é sorteada com semente estável (URL da fonte e data): dois
    vigias do mesmo dia olham os mesmos hosts, e o seguinte olha outros.
    """
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = response.read(PLAYLIST_MAX_BYTES).decode("utf-8", "replace")
    except (OSError, ValueError):
        return False, "playlist inacessível"
    hosts: dict[str, str] = {}
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith(("http://", "https://")):
            continue
        host = urlsplit(line).hostname or ""
        if host and host not in hosts:
            hosts[host] = line
        if len(hosts) >= MAX_HOSTS:
            break
    if not hosts:
        return False, "playlist sem URLs de stream"
    sample = _sample_hosts(list(hosts), f"{url}|{_today()}")
    resolved = [host for host in sample if _resolves(host)]
    if not resolved:
        return False, f"nenhum dos {fmt_int(len(sample))} hosts da amostra resolve DNS"
    alive = 0
    for host in resolved:
        request = urllib.request.Request(
            hosts[host],
            headers={"User-Agent": USER_AGENT, "Range": "bytes=0-1023"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                if 200 <= response.status < 300:
                    alive += 1
        except (OSError, ValueError):
            continue
    needed = max(1, math.ceil(len(sample) * MIN_ALIVE_RATIO))
    detail = f"{fmt_int(alive)}/{fmt_int(len(sample))} hosts da amostra respondem"
    return alive >= needed, detail


def probe_all_quarantined(quarantined: dict[str, str]) -> dict[str, tuple[bool, str]]:
    """Sonda quarentenas em paralelo, com limite para não sobrecarregar a rede."""
    if not quarantined:
        return {}
    results: dict[str, tuple[bool, str]] = {}
    with cf.ThreadPoolExecutor(
        max_workers=min(MAX_QUARANTINE_WORKERS, len(quarantined))
    ) as pool:
        futures = {
            pool.submit(probe_quarantined, url): name
            for name, url in quarantined.items()
        }
        for future in cf.as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
            except Exception as exc:  # uma fonte não pode abortar o vigia inteiro
                results[name] = (False, f"erro na sonda: {exc}")
    return results


def _read_state(state_file: Path) -> tuple[dict[str, dict[str, object]], list[str]]:
    """Lê o formato atual e migra em memória o estado booleano legado."""
    try:
        raw = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}, []
    if not isinstance(raw, dict):
        return {}, []
    if isinstance(raw.get("sources"), dict):
        sources = {
            name: value
            for name, value in raw["sources"].items()
            if isinstance(name, str) and isinstance(value, dict)
        }
        monitor = raw.get("monitor", {})
        issues = monitor.get("issues", []) if isinstance(monitor, dict) else []
        return sources, [issue for issue in issues if isinstance(issue, str)]
    return {
        name: {"ok": value} for name, value in raw.items() if isinstance(value, bool)
    }, []


def _detail_suffix(detail: str) -> str:
    """Evita mensagens operacionais com contexto vazio, como ``()``."""
    clean = detail.strip()
    return f" ({clean})" if clean else ""


def _advance_observation(
    previous: dict[str, object], *, observed_ok: bool, detail: str, kind: str
) -> tuple[dict[str, object], bool]:
    """Aplica histerese e retorna (novo estado, houve transição estável)."""
    stable = previous.get("ok")
    success_streak = int(str(previous.get("success_streak", 0) or 0))
    failure_streak = int(str(previous.get("failure_streak", 0) or 0))
    if observed_ok:
        success_streak += 1
        failure_streak = 0
    else:
        failure_streak += 1
        success_streak = 0
    if not isinstance(stable, bool):
        stable = observed_ok
        transitioned = False
    else:
        threshold = (
            QUARANTINE_REVIVAL_THRESHOLD
            if kind == "quarantined" and observed_ok
            else QUARANTINE_LOSS_THRESHOLD
            if kind == "quarantined"
            else ACTIVE_RECOVERY_THRESHOLD
            if observed_ok
            else ACTIVE_FAILURE_THRESHOLD
        )
        streak = success_streak if observed_ok else failure_streak
        transitioned = observed_ok != stable and streak >= max(1, threshold)
        if transitioned:
            stable = observed_ok
    return (
        {
            **previous,
            "ok": stable,
            "observed_ok": observed_ok,
            "success_streak": success_streak,
            "failure_streak": failure_streak,
            "detail": detail,
            "kind": kind,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        },
        transitioned,
    )


def main() -> int:
    state_file = ROOT / "data" / "source_watch.json"
    # Reprova antes de sondar ou gravar estado: o watchdog só repassa a última
    # linha quando o vigia falha, e transições calculadas aqui se perderiam.
    tagged = archived_active_lines(
        (ROOT / "config" / "sources.txt").read_text(encoding="utf-8")
    )
    if tagged:
        print(
            f"sources.txt tem {len(tagged)} linha(s) ativa(s) com etiqueta de "
            "arquivamento sem '#': "
            + ", ".join(tagged[:5])
            + (" ..." if len(tagged) > 5 else "")
            + ". Comente a linha ou reative com 'vault unretire'.",
            file=sys.stderr,
        )
        return 1
    active, quarantined = active_and_quarantined_sources(ROOT)

    results: dict[str, tuple[bool, str]] = {}
    monitor_issues: list[str] = []
    report_dir = _latest_report_dir(ROOT)
    expected_date = _today()
    if report_dir is None:
        monitor_issues.append("nenhum relatório do pipeline foi encontrado")
    elif report_dir.name != expected_date:
        monitor_issues.append(
            f"relatório mais recente é de {report_dir.name}; esperado {expected_date}"
        )
    else:
        active_results, warnings, usable = active_status(report_dir, set(active))
        monitor_issues.extend(warnings)
        if usable:
            results.update(active_results)
    results.update(probe_all_quarantined(quarantined))

    state, previous_issues = _read_state(state_file)
    if monitor_issues != previous_issues:
        if monitor_issues:
            print(
                f"Vigia de fontes com cobertura parcial: {'; '.join(monitor_issues)}."
            )
        elif previous_issues:
            print("Vigia de fontes voltou a ter relatórios íntegros.")

    for name, (ok, detail) in sorted(results.items()):
        kind = "quarantined" if name in quarantined else "active"
        current, transitioned = _advance_observation(
            state.get(name, {}), observed_ok=ok, detail=detail, kind=kind
        )
        if transitioned:
            if ok and name in quarantined:
                print(
                    f"Fonte em quarentena '{name}' REVIVEU{_detail_suffix(detail)}. "
                    f"Estável por {current['success_streak']} verificações; "
                    "considere reativar no sources.txt."
                )
            elif ok:
                print(f"Fonte '{name}' voltou ao normal{_detail_suffix(detail)}.")
            elif name in quarantined:
                print(
                    f"Fonte em quarentena '{name}' perdeu estabilidade"
                    f"{_detail_suffix(detail)}; permanece desativada."
                )
            else:
                print(f"Fonte '{name}' QUEBROU{_detail_suffix(detail)}.")
        state[name] = current

    # Resultados desconhecidos (por exemplo, fetch.json indisponível) preservam
    # o último estado; fontes removidas de toda a configuração são descartadas.
    monitored_names = set(active) | set(quarantined)
    state = {name: value for name, value in state.items() if name in monitored_names}
    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 3,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "report_date": report_dir.name if report_dir else None,
        "monitor": {"issues": monitor_issues},
        "sources": state,
    }
    state_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
