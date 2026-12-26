"""Leitura por geração de arquivo e publicação atômica no diretório compartilhado."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import RLock

# Serializa alterações concorrentes dos handlers da Control Room.
write_lock = RLock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@lru_cache(maxsize=16)
def _read(path: Path, stamp: tuple[int, int, int]) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("objeto de configuração inválido")
    return data


def read(path: Path, *, strict: bool = False) -> dict:
    """Não alterar o resultado compartilhado. O inode distingue trocas do mesmo tamanho."""
    try:
        stat = path.stat()
        return _read(path, (stat.st_mtime_ns, stat.st_size, stat.st_ino))
    except FileNotFoundError:
        return {}
    except (ValueError, OSError):
        if strict:
            raise
        return {}


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
