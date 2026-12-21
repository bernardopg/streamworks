"""Preferências pessoais do Hub (favoritos, recentes e progresso de VOD).

O Electron carrega a PWA de `127.0.0.1:8472` e o iPad/iPhone abre a mesma PWA
por outro host: cada origem tinha o seu `localStorage`, então favoritos e
"continuar assistindo" não se encontravam. O backend guarda um documento único
em `data/hub-preferences.json` e resolve conflitos por "última escrita vence"
usando o `updated_at` (ms) enviado pelo cliente.

O conteúdo dos itens é opaco para o servidor (o Hub define o formato), mas o
tamanho e as coleções são limitados: o arquivo nunca cresce sem controle.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

FILE_NAME = "hub-preferences.json"
MAX_BYTES = 1024 * 1024
#: Coleções aceitas e o limite de itens de cada uma.
COLLECTION_LIMITS: dict[str, int] = {
    "favorites": 500,
    "history": 100,
    "vod_progress": 1000,
}


class PreferencesError(ValueError):
    """Documento recusado; a mensagem vai para a resposta HTTP."""


def path_for(data_dir: Path) -> Path:
    return data_dir / FILE_NAME


def empty() -> dict[str, object]:
    return {
        "updated_at": 0,
        "favorites": [],
        "history": [],
        "vod_progress": {},
    }


def load(data_dir: Path) -> dict[str, object]:
    """Lê o documento salvo; arquivo ausente ou corrompido vira documento vazio."""
    try:
        raw = path_for(data_dir).read_text(encoding="utf-8")
        return validate(json.loads(raw))
    except (OSError, ValueError):
        return empty()


def validate(document: object) -> dict[str, object]:
    if not isinstance(document, dict):
        raise PreferencesError("preferencias devem ser um objeto JSON")
    updated_at = document.get("updated_at", 0)
    if (
        isinstance(updated_at, bool)
        or not isinstance(updated_at, (int, float))
        or updated_at < 0
    ):
        raise PreferencesError("updated_at invalido")
    clean: dict[str, object] = {"updated_at": updated_at}
    for name, limit in COLLECTION_LIMITS.items():
        default: object = {} if name == "vod_progress" else []
        value = document.get(name, default)
        expected = dict if name == "vod_progress" else list
        if not isinstance(value, expected):
            raise PreferencesError(f"{name} invalido")
        if len(value) > limit:
            raise PreferencesError(f"{name} excede {limit} itens")
        clean[name] = value
    if "workspace" in document:
        workspace = document["workspace"]
        if (
            not isinstance(workspace, dict)
            or len(json.dumps(workspace).encode()) > 384 * 1024
        ):
            raise PreferencesError("preferencias de navegacao invalidas")
        clean["workspace"] = workspace
    if len(json.dumps(clean, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise PreferencesError("preferencias excedem 1 MiB")
    return clean


def save(data_dir: Path, document: object) -> tuple[bool, dict[str, object]]:
    """Grava se for mais novo que o salvo.

    Retorna `(gravou, documento_atual)`; quando o cliente está atrasado, o
    documento atual volta para ele adotar.
    """
    incoming = validate(document)
    current = load(data_dir)
    if float(incoming["updated_at"]) < float(current["updated_at"]):  # type: ignore[arg-type]
        return False, current
    # Clientes anteriores só conhecem canais, histórico e progresso.
    if "workspace" not in incoming and "workspace" in current:
        incoming = validate({**incoming, "workspace": current["workspace"]})
    target = path_for(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".hub-preferences.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(incoming, handle, ensure_ascii=False, separators=(",", ":"))
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return True, incoming
