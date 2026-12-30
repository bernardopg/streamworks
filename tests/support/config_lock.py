"""Confere se a trava de ``config/`` está tomada num ponto do código (CFG-00)."""

from __future__ import annotations

import fcntl
from collections.abc import Callable
from pathlib import Path
from typing import Any

import runtime_config


def held(config_dir: Path) -> bool:
    """Se outro processo teria de esperar agora. Pergunta sem esperar."""
    with (config_dir / runtime_config.LOCK_NAME).open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def watch(monkeypatch: Any, target: Any, name: str, config_dir: Path) -> list[bool]:
    """Anota, a cada chamada de ``target.name``, se a trava estava tomada."""
    original: Callable[..., Any] = getattr(target, name)
    seen: list[bool] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(held(config_dir))
        return original(*args, **kwargs)

    monkeypatch.setattr(target, name, spy)
    return seen
