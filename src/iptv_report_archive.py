"""E7: leitura única de relatórios quentes e arquivados (``.tar.gz``).

A retenção compacta ``data/reports/<data>/`` em ``data/reports/<data>.tar.gz``
depois de sete dias. Quem lia só o diretório quente perdia a série de 30 dias
(estabilidade por fonte, alertas de tendência) e confundia compressão com
lacuna real. Aqui um relatório é procurado primeiro no diretório e depois no
arquivo, sem descompactar nada em disco.
"""

from __future__ import annotations

import json
import re
import tarfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _safe_part(value: str) -> bool:
    return bool(value) and "/" not in value and "\\" not in value and ".." not in value


def report_location(reports_dir: Path, day: str, name: str) -> str:
    """``hot``, ``archive`` ou ``missing`` para o relatório ``name`` do dia."""
    if not (_DAY_RE.match(day) and _safe_part(name)):
        return "missing"
    if (reports_dir / day / name).is_file():
        return "hot"
    archive = reports_dir / f"{day}.tar.gz"
    if archive.is_file():
        try:
            with tarfile.open(archive, "r:gz") as tar:
                tar.getmember(f"{day}/{name}")
                return "archive"
        except (KeyError, OSError, tarfile.TarError, EOFError):
            return "missing"
    return "missing"


def read_report_text(reports_dir: Path, day: str, name: str) -> str | None:
    """Conteúdo do relatório do diretório quente ou do ``.tar.gz`` do dia."""
    if not (_DAY_RE.match(day) and _safe_part(name)):
        return None
    hot = reports_dir / day / name
    try:
        return hot.read_text(encoding="utf-8")
    except FileNotFoundError:
        pass
    except OSError:
        return None
    archive = reports_dir / f"{day}.tar.gz"
    if not archive.is_file():
        return None
    try:
        with tarfile.open(archive, "r:gz") as tar:
            member = tar.getmember(f"{day}/{name}")
            handle = tar.extractfile(member) if member.isfile() else None
            if handle is None:
                return None
            return handle.read().decode("utf-8")
    except (KeyError, OSError, tarfile.TarError, EOFError, UnicodeDecodeError):
        return None


def read_report_json(reports_dir: Path, day: str, name: str) -> Any:
    """JSON do relatório ou ``None`` quando ausente/ilegível."""
    text = read_report_text(reports_dir, day, name)
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def available_report_days(reports_dir: Path) -> list[str]:
    """Dias com relatório, quentes ou arquivados, em ordem crescente."""
    days: set[str] = set()
    try:
        for path in reports_dir.iterdir():
            if path.is_dir() and _DAY_RE.match(path.name):
                days.add(path.name)
            elif path.name.endswith(".tar.gz") and _DAY_RE.match(path.name[:-7]):
                days.add(path.name[:-7])
    except OSError:
        return []
    return sorted(days)


def report_series(
    reports_dir: Path, name: str, *, days: int, end: str
) -> list[dict[str, Any]]:
    """Série diária de ``name`` nos ``days`` dias até ``end`` (inclusive).

    Cada linha diz onde o relatório estava (``hot``/``archive``/``missing``),
    de modo que uma lacuna real aparece como ``missing`` e não como efeito da
    retenção.
    """
    reference = date.fromisoformat(end)
    rows: list[dict[str, Any]] = []
    for offset in range(max(1, days) - 1, -1, -1):
        day = (reference - timedelta(days=offset)).isoformat()
        payload = read_report_json(reports_dir, day, name)
        rows.append(
            {
                "date": day,
                "location": report_location(reports_dir, day, name),
                "payload": payload,
            }
        )
    return rows
