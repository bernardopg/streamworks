"""Leva para a máquina de cálculo o que o Hub mudou no host de publicação.

O Hub grava em ``config/`` do host, mas os jobs leem a ``config/`` da máquina
de cálculo, e a publicação copia esta por cima daquela: a mudança não valia em
run nenhum e sumia no ciclo seguinte (AUD-36). A fonte de verdade é a máquina
de cálculo. O host anota cada operação em ``data/config-changes/pending/``, o
``publish_to_host.sh`` a traz, este módulo a repete aqui com as mesmas regras
de validação e só então a configuração volta ao host.

Repete-se a operação, não o arquivo: enquanto o pedido viajava, a quarentena
ou o bot podem ter mudado outras linhas. Só a edição do arquivo inteiro exige
que ele esteja igual ao que a pessoa viu; se mudou, ela é recusada com motivo.

Credencial não passa por aqui: vale na máquina em que foi definida.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping

import config_entities
import runtime_config
import runtime_settings

PENDING = Path("config-changes") / "pending"
RESULTS = Path("config-changes") / "results.json"
ACTOR = "hub"
MAX_REJECTED = 20
REJECTED_DAYS = 7
#: Arquivos que o Hub grava inteiros (``/api/config/save``).
WHOLE_FILES = {
    "gui_settings": "gui_settings.json",
    **{
        name: config_entities.FILES[name]
        for name in ("sources", "filters", "blocked_hosts", "epgs")
    },
}


def is_publish_target(data_dir: Path) -> bool:
    """Este processo roda no host que só recebe a publicação (AUD-42)?"""
    marker = runtime_config.read(data_dir / "run-state" / "publish-source.json")
    return marker.get("role") == "publish-target"


def digest(path: Path) -> str:
    """Conteúdo do arquivo antes da edição; arquivo ausente vale vazio."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return hashlib.sha256(b"").hexdigest()


# --- Host de publicação -----------------------------------------------------
def record(data_dir: Path, change: Mapping[str, Any]) -> bool:
    """Anota a operação para a máquina de cálculo; ``False`` se é a mesma."""
    if not is_publish_target(data_dir):
        return False
    pending = data_dir / PENDING
    pending.mkdir(parents=True, exist_ok=True)
    # O nome dá a ordem da repetição, também se o relógio voltar. Quem chama
    # segura a trava da configuração. Arquivo 0600: o conteúdo é o do config.
    last = max((int(name[:20]) for name in pending_names(data_dir)), default=0)
    name = f"{max(time.time_ns(), last + 1):020d}-{secrets.token_hex(4)}.json"
    fd, tmp = tempfile.mkstemp(dir=pending, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"at": runtime_config.now(), **change}, handle)
        os.replace(tmp, pending / name)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True


def record_item(data_dir: Path, kind: str, payload: Mapping[str, Any]) -> bool:
    # A revisão é a do arquivo do host; na outra máquina vale a operação.
    operation = {
        key: payload[key]
        for key in ("action", "id", "fields", "state", "reason")
        if key in payload
    }
    return record(data_dir, {"type": "item", "kind": kind, "payload": operation})


def record_settings(
    data_dir: Path, before: Mapping[str, str], after: Mapping[str, str]
) -> bool:
    delta = {
        key: after.get(key)
        for key in sorted(before.keys() | after.keys())
        if before.get(key) != after.get(key)
    }
    return bool(delta) and record(data_dir, {"type": "settings", "env": delta})


def record_file(data_dir: Path, name: str, before: str, text: str) -> bool:
    return record(
        data_dir, {"type": "file", "name": name, "before": before, "text": text}
    )


def pending_names(data_dir: Path) -> list[str]:
    return sorted(path.name for path in (data_dir / PENDING).glob("*.json"))


def status(data_dir: Path) -> dict[str, Any]:
    """O que falta chegar aos jobs e o que a máquina de cálculo recusou."""
    results = runtime_config.read(data_dir / RESULTS)
    limit = time.time() - REJECTED_DAYS * 86400
    return {
        "ok": True,
        "enabled": is_publish_target(data_dir),
        "pending": len(pending_names(data_dir)),
        "rejected": [
            {key: row.get(key, "") for key in ("at", "kind", "id", "error")}
            for row in results.get("rejected", [])
            if row.get("rejected_at", 0) >= limit
        ],
    }


# --- Máquina de cálculo -----------------------------------------------------
def _mapping(source: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = source.get(key)
    return value if isinstance(value, dict) else {}


def _already_applied(kind: str, config_dir: Path, payload: Mapping[str, Any]) -> bool:
    """O item já está como a operação pede (repetição depois de uma queda)."""
    items = {
        item["id"]: item
        for item in config_entities.list_items(kind, config_dir)["items"]
    }
    action, item_id = payload.get("action"), str(payload.get("id", ""))
    if action == "delete":
        return item_id not in items
    if action not in ("add", "update"):
        return False
    wanted = {key: str(value) for key, value in _mapping(payload, "fields").items()}
    return bool(wanted) and any(
        all(item.get(key, "") == value for key, value in wanted.items())
        for item in items.values()
    )


def _apply_item(change: Mapping[str, Any], config_dir: Path, data_dir: Path) -> None:
    kind, payload = str(change.get("kind", "")), change.get("payload")
    if not isinstance(payload, dict):
        raise config_entities.ConfigItemError("operação ilegível")
    try:
        config_entities.apply(
            kind,
            config_dir,
            {key: value for key, value in payload.items() if key != "revision"},
            data_dir=data_dir,
            actor=ACTOR,
            # O host já validou. Uma seed antiga restaurada lá tem colunas que a
            # validação de item novo recusa.
            replayed=True,
        )
    except config_entities.ConfigItemError:
        if kind not in config_entities.KINDS or not _already_applied(
            kind, config_dir, payload
        ):
            raise


def _apply_settings(change: Mapping[str, Any], config_dir: Path) -> None:
    delta = change.get("env")
    if not isinstance(delta, dict):
        raise config_entities.ConfigItemError("ajustes ilegíveis")
    with runtime_config.locked(config_dir):
        env: dict[str, Any] = {**runtime_settings.load(config_dir), **delta}
        result = runtime_settings.save(
            config_dir, {key: value for key, value in env.items() if value is not None}
        )
    if not result["ok"]:
        raise config_entities.ConfigItemError(result["error"])


def _apply_file(change: Mapping[str, Any], config_dir: Path) -> None:
    name, text = change.get("name"), change.get("text")
    if name not in WHOLE_FILES or not isinstance(text, str):
        raise config_entities.ConfigItemError("arquivo fora da lista editável")
    path = config_dir / WHOLE_FILES[str(name)]
    with runtime_config.locked(config_dir):
        current = digest(path)
        if current == hashlib.sha256(text.encode()).hexdigest():
            return
        if current != change.get("before"):
            raise config_entities.ConfigItemError(
                "o arquivo mudou na máquina de cálculo depois da edição; "
                "recarregue e refaça"
            )
        config_entities._write_lines(path, [text])


def _label(change: Mapping[str, Any]) -> tuple[str, str]:
    """Tipo e item da mudança, para a mensagem de recusa."""
    if change.get("type") == "settings":
        return "runtime-settings", ", ".join(_mapping(change, "env"))
    if change.get("type") == "file":
        return str(change.get("name", "")), ""
    payload = _mapping(change, "payload")
    name = payload.get("id") or next(iter(_mapping(payload, "fields").values()), "")
    return str(change.get("kind", "")), str(name)


def apply_pending(config_dir: Path, data_dir: Path) -> tuple[int, int]:
    """Repete aqui as operações trazidas do host; devolve (aplicadas, recusadas).

    O arquivo só some depois da operação: uma queda no meio a repete, e a
    repetição do que já valeu não é recusa.
    """
    applied = 0
    rejected: list[dict[str, Any]] = []
    for name in pending_names(data_dir):
        path = data_dir / PENDING / name
        change: dict[str, Any] = {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise config_entities.ConfigItemError("operação ilegível")
            change = loaded
            kind = change.get("type")
            if kind == "item":
                _apply_item(change, config_dir, data_dir)
            elif kind == "settings":
                _apply_settings(change, config_dir)
            elif kind == "file":
                _apply_file(change, config_dir)
            else:
                raise config_entities.ConfigItemError("operação desconhecida")
            applied += 1
        except ValueError as exc:  # ConfigItemError, JSON e UTF-8 inválidos
            label, item = _label(change)
            rejected.append(
                {
                    "at": str(change.get("at", "")),
                    "rejected_at": time.time(),
                    "kind": label,
                    "id": item,
                    "error": str(exc),
                }
            )
        path.unlink(missing_ok=True)
    if rejected:
        results = data_dir / RESULTS
        previous = runtime_config.read(results).get("rejected", [])
        runtime_config.write(
            results, {"rejected": [*rejected[::-1], *previous][:MAX_REJECTED]}
        )
    return applied, len(rejected)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--config-dir", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    applied, rejected = apply_pending(args.config_dir, args.data_dir)
    if applied or rejected:
        print(f"configuração do Hub: {applied} aplicada(s), {rejected} recusada(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
