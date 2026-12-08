"""HUB-F5-ANDROID: credenciais por aparelho, revogáveis e com escopo.

O Android só alcança o gateway Caddy, que até aqui encaminhava apenas leituras
do catálogo com o bearer de leitura. ``/api/preferences`` exige o token de
controle da PWA, que não deve sair do navegador. A decisão registrada no TODO
foi um token **por aparelho**:

- cada aparelho recebe um segredo próprio (``swd_`` + 256 bits aleatórios),
  mostrado uma única vez; o servidor guarda só o SHA-256;
- escopos fechados: ``catalog`` (snapshot/v2), ``preferences`` e ``addons``
  (instalar e remover addons pelo aparelho; fora do padrão, o dono marca ao
  emitir o token);
- revogar um aparelho não afeta os outros nem o token de controle;
- ``last_used_at`` é gravado no máximo uma vez por hora por aparelho, para uma
  leitura de catálogo não virar escrita em disco.

O arquivo ``data/device-tokens.json`` fica em modo 0600 e é gravado de forma
atômica sob ``flock``.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any

FILE_NAME = "device-tokens.json"
SCHEMA = "streamworks-device-tokens/v1"
TOKEN_PREFIX = "swd_"
SCOPES = frozenset({"catalog", "preferences", "addons"})
DEFAULT_SCOPES = ("catalog", "preferences")
MAX_DEVICES = 64
LAST_USED_RESOLUTION_SECONDS = 3600
_LABEL_RE = re.compile(r"^[\w .:@()+-]{1,64}$", re.UNICODE)
_ID_RE = re.compile(r"^[a-f0-9]{12}$")


class DeviceTokenError(ValueError):
    """Pedido recusado; a mensagem vai para a resposta HTTP/CLI."""


def path_for(data_dir: Path) -> Path:
    return data_dir / FILE_NAME


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> int:
    return int(time.time())


def _load(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema": SCHEMA, "devices": []}
    devices = document.get("devices") if isinstance(document, dict) else None
    if not isinstance(devices, list):
        return {"schema": SCHEMA, "devices": []}
    return {
        "schema": SCHEMA,
        "devices": [row for row in devices if isinstance(row, dict)],
    }


def _write(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".device-tokens.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class _Locked:
    """Seção crítica entre processos (control-room, CLI) sobre o arquivo."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: Any = None

    def __enter__(self) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = (self.path.parent / f".{self.path.name}.lock").open("a")
        fcntl.flock(self._handle, fcntl.LOCK_EX)
        return _load(self.path)

    def __exit__(self, *_exc: object) -> None:
        fcntl.flock(self._handle, fcntl.LOCK_UN)
        self._handle.close()


def _public(row: dict[str, Any]) -> dict[str, Any]:
    """Visão sem segredo: nunca devolve o hash."""
    return {
        "id": row.get("id"),
        "label": row.get("label"),
        "scopes": list(row.get("scopes") or []),
        "created_at": row.get("created_at"),
        "last_used_at": row.get("last_used_at"),
        "revoked_at": row.get("revoked_at"),
    }


def create(
    data_dir: Path, label: str, scopes: tuple[str, ...] | list[str] = DEFAULT_SCOPES
) -> tuple[dict[str, Any], str]:
    """Emite um token novo. Retorna ``(registro_público, token)``.

    O token só existe neste retorno; perdê-lo exige emitir outro.
    """
    clean_label = " ".join(str(label or "").split())
    if not _LABEL_RE.match(clean_label):
        raise DeviceTokenError("nome do aparelho inválido (1-64 caracteres)")
    requested = tuple(dict.fromkeys(str(scope) for scope in scopes))
    if not requested or any(scope not in SCOPES for scope in requested):
        raise DeviceTokenError(f"escopos aceitos: {', '.join(sorted(SCOPES))}")
    path = path_for(data_dir)
    with _Locked(path) as document:
        active = [row for row in document["devices"] if not row.get("revoked_at")]
        if len(active) >= MAX_DEVICES:
            raise DeviceTokenError(f"limite de {MAX_DEVICES} aparelhos ativos")
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        existing = {row.get("id") for row in document["devices"]}
        device_id = secrets.token_hex(6)
        while device_id in existing:  # pragma: no cover - 48 bits aleatórios
            device_id = secrets.token_hex(6)
        row = {
            "id": device_id,
            "label": clean_label,
            "scopes": list(requested),
            "token_sha256": _digest(token),
            "created_at": _now(),
            "last_used_at": None,
            "revoked_at": None,
        }
        document["devices"].append(row)
        _write(path, document)
    return _public(row), token


def list_devices(data_dir: Path) -> list[dict[str, Any]]:
    return [_public(row) for row in _load(path_for(data_dir))["devices"]]


def revoke(data_dir: Path, device_id: str) -> bool:
    """Revoga o aparelho; ``False`` quando não existe ou já estava revogado."""
    if not _ID_RE.match(str(device_id or "")):
        raise DeviceTokenError("id de aparelho inválido")
    path = path_for(data_dir)
    with _Locked(path) as document:
        for row in document["devices"]:
            if row.get("id") == device_id and not row.get("revoked_at"):
                row["revoked_at"] = _now()
                _write(path, document)
                return True
    return False


def verify(data_dir: Path, token: str, scope: str) -> str | None:
    """Id do aparelho ativo dono de ``token`` com ``scope``; senão ``None``.

    A comparação percorre todos os registros com ``compare_digest`` para não
    vazar, pelo tempo, qual prefixo bateu.
    """
    if scope not in SCOPES or not token.startswith(TOKEN_PREFIX) or len(token) > 512:
        return None
    path = path_for(data_dir)
    if not path.exists():
        return None
    presented = _digest(token)
    matched: dict[str, Any] | None = None
    for row in _load(path)["devices"]:
        stored = str(row.get("token_sha256") or "")
        if secrets.compare_digest(stored, presented):
            matched = row
    if matched is None or matched.get("revoked_at"):
        return None
    if scope not in (matched.get("scopes") or []):
        return None
    device_id = str(matched.get("id"))
    last_used = matched.get("last_used_at")
    if not isinstance(last_used, int) or (
        _now() - last_used >= LAST_USED_RESOLUTION_SECONDS
    ):
        _touch(path, device_id)
    return device_id


def _touch(path: Path, device_id: str) -> None:
    try:
        with _Locked(path) as document:
            for row in document["devices"]:
                if row.get("id") == device_id:
                    row["last_used_at"] = _now()
                    _write(path, document)
                    return
    except OSError:
        # Uso é telemetria; disco cheio não pode negar uma credencial válida.
        return


def bearer_from_header(raw: str) -> str:
    scheme, _, token = str(raw or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""
