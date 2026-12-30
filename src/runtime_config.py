"""Leitura por geração de arquivo e publicação atômica no diretório compartilhado."""

from __future__ import annotations

import fcntl
import json
import os
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock, RLock

#: Nunca é trocado nem apagado: a trava vale para o inode. A publicação o
#: exclui da cópia de ``config/`` (``tools/ci/publish_to_host.sh``).
LOCK_NAME = ".config.lock"
LOCK_TIMEOUT = 30.0


class _DirectoryLock:
    def __init__(self) -> None:
        self.thread = RLock()
        self.depth = 0
        self.fd = -1


_locks: dict[Path, _DirectoryLock] = {}
_locks_guard = Lock()


def _forget_locks() -> None:
    """Um filho de ``fork`` não herda travas de threads que não existem nele."""
    global _locks_guard
    for lock in _locks.values():
        if lock.fd >= 0:
            os.close(lock.fd)
    _locks.clear()
    _locks_guard = Lock()


os.register_at_fork(after_in_child=_forget_locks)


def _busy() -> TimeoutError:
    return TimeoutError("configuração em uso por outro processo; tente de novo")


def _flock(path: Path, deadline: float) -> int:
    # Quem consegue abrir consegue segurar a trava: fica só com o dono da pasta,
    # mesmo quando o root é o primeiro a usá-la.
    fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        folder = path.parent.stat()
        with suppress(OSError):
            os.fchown(fd, folder.st_uid, folder.st_gid)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise _busy() from None
                time.sleep(0.01)
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def locked(config_dir: Path) -> Iterator[None]:
    """Uma alteração da configuração por vez, entre threads e processos.

    Ler, decidir e gravar têm de caber no mesmo ``with``. A mesma thread pode
    entrar de novo. Todo escritor de ``config/`` usa esta trava: Control Room,
    bot, jobs e as ferramentas de ``tools/ci``.
    """
    config_dir.mkdir(parents=True, exist_ok=True)
    key = config_dir.resolve()
    with _locks_guard:
        lock = _locks.setdefault(key, _DirectoryLock())
    # Um prazo só para as duas esperas: a de outra thread e a de outro processo.
    deadline = time.monotonic() + LOCK_TIMEOUT
    if not lock.thread.acquire(timeout=LOCK_TIMEOUT):
        raise _busy()
    try:
        if lock.depth == 0:
            lock.fd = _flock(key / LOCK_NAME, deadline)
        lock.depth += 1
        try:
            yield
        finally:
            lock.depth -= 1
            if lock.depth == 0:
                fd, lock.fd = lock.fd, -1
                os.close(fd)
    finally:
        lock.thread.release()


def _inherit(fd: int, original: os.stat_result, mode: int) -> None:
    """Dono, grupo e modo do arquivo substituído, até onde o sistema deixa."""
    try:
        os.fchown(fd, original.st_uid, original.st_gid)
    except OSError:
        try:
            os.fchown(fd, -1, original.st_gid)
        except OSError:
            # O grupo do novo arquivo é outro: a permissão não era para ele.
            mode &= ~0o070
    os.fchmod(fd, mode)


def replace(
    path: Path,
    content: str | bytes,
    *,
    mode: int | None = None,
    like: Path | None = None,
) -> None:
    """Troca o arquivo de uma vez. Sem ``mode``, mantém a permissão que ele tinha.

    Arquivo novo nasce 0600. ``like`` é de onde vêm dono e grupo.
    """
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode() if isinstance(content, str) else content
    try:
        original = (like or path).stat()
    except FileNotFoundError:
        original = None
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            if original is not None:
                kept = stat.S_IMODE(original.st_mode) & 0o777
                _inherit(handle.fileno(), original, kept if mode is None else mode)
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def backup(path: Path) -> None:
    """``<arquivo>.bak`` da versão atual: só o dono lê, com ou sem credencial."""
    if path.exists():
        target = path.with_suffix(path.suffix + ".bak")
        replace(target, path.read_bytes(), mode=0o600, like=path)


def append_private(path: Path, line: str) -> None:
    """Acrescenta uma linha a um registro que só o dono lê."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        make_private(path)
        handle.write(line)


def make_private(path: Path) -> None:
    """Tira de um arquivo existente o acesso de grupo e outros."""
    try:
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            path.chmod(0o600)
    except OSError:
        pass  # ausente, ou de outro dono: quem pode corrigir é ele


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
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    replace(path, text + "\n", mode=0o600)
