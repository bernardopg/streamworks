"""Preferências pessoais do Hub (favoritos, recentes e progresso de VOD).

O Electron carrega a PWA de `127.0.0.1:8472` e o iPad/iPhone abre a mesma PWA
por outro host: cada origem tinha o seu `localStorage`, então favoritos e
"continuar assistindo" não se encontravam. O backend guarda um documento único
em `data/hub-preferences.json` e resolve conflitos por "última escrita vence"
usando o `updated_at` (ms) enviado pelo cliente.

O conteúdo dos itens é opaco para o servidor (o Hub define o formato), mas o
tamanho e as coleções são limitados: o arquivo nunca cresce sem controle.

A exceção é ``progress`` (ADD-11): o servidor conhece o formato e resolve o
conflito por título (:mod:`watch_progress`), qualquer que seja o ``updated_at``
do documento. ``vod_progress`` é o campo anterior: o que chega nele é
convertido, e o que sai é uma cópia curta para o Hub que só conhece ele.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import watch_progress

FILE_NAME = "hub-preferences.json"
MAX_BYTES = 1024 * 1024
#: Coleções aceitas e o limite de itens de cada uma.
COLLECTION_LIMITS: dict[str, int] = {
    "favorites": 500,
    "history": 100,
    "vod_progress": 1000,
}
#: Ler, mesclar e gravar é uma operação só: dois aparelhos ao mesmo tempo não
#: podem perder o progresso um do outro.
_LOCK = threading.Lock()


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
        "progress": {},
    }


def _now_ms() -> int:
    return int(time.time() * 1000)


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def load(data_dir: Path) -> dict[str, Any]:
    """Lê o documento salvo; arquivo ausente ou corrompido vira documento vazio."""
    try:
        raw = path_for(data_dir).read_text(encoding="utf-8")
        document = validate(json.loads(raw))
    except (OSError, ValueError):
        return empty()
    # Documento gravado antes da ADD-11: o progresso só existe no campo antigo.
    known = document["progress"]
    old = watch_progress.from_legacy(document["vod_progress"], known, _now_ms())
    return _with_progress(document, watch_progress.merge(known, old))


def _with_progress(
    document: dict[str, Any], progress: watch_progress.Progress
) -> dict[str, Any]:
    return {
        **document,
        "vod_progress": watch_progress.to_legacy(progress),
        "progress": progress,
    }


def validate(document: object) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise PreferencesError("preferencias devem ser um objeto JSON")
    updated_at = document.get("updated_at", 0)
    if (
        isinstance(updated_at, bool)
        or not isinstance(updated_at, (int, float))
        or updated_at < 0
    ):
        raise PreferencesError("updated_at invalido")
    clean: dict[str, Any] = {"updated_at": updated_at}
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
    # O progresso tem limite próprio e não gasta o dos favoritos: sem isso, um
    # documento cheio pararia de aceitar favorito por causa de um filme.
    legacy = clean["vod_progress"]
    if _size({**clean, "vod_progress": {}}) > MAX_BYTES or _size(legacy) > MAX_BYTES:
        raise PreferencesError("preferencias excedem 1 MiB")
    clean["progress"] = watch_progress.clean(document.get("progress"))
    return clean


def save(data_dir: Path, document: object) -> tuple[bool, dict[str, Any]]:
    """Grava favoritos, recentes e navegação se forem mais novos que os salvos.

    Retorna `(gravou, documento_atual)`; quando o cliente está atrasado, o
    documento atual volta para ele adotar. O progresso é mesclado nos dois
    casos: o aparelho atrasado nos favoritos pode ter visto um filme agora.
    """
    incoming = validate(document)
    with _LOCK:
        current = load(data_dir)
        now = _now_ms()
        known = current["progress"]
        arrived = watch_progress.merge(
            incoming["progress"],
            watch_progress.from_legacy(incoming["vod_progress"], known, now),
        )
        progress = watch_progress.prune(
            watch_progress.receive(known, arrived, now), now
        )
        accepted = float(incoming["updated_at"]) >= float(current["updated_at"])
        if not accepted and progress == known:
            return False, current
        # Clientes anteriores só conhecem canais, histórico e progresso.
        if accepted and "workspace" not in incoming and "workspace" in current:
            incoming = validate({**incoming, "workspace": current["workspace"]})
        result = _with_progress(incoming if accepted else current, progress)
        _write(data_dir, result)
        return accepted, result


def merge_progress(data_dir: Path, raw: object) -> watch_progress.Progress:
    """Mescla só o progresso (gravação durante a reprodução).

    Devolve como ficou cada título enviado: o cliente troca a marca de tempo
    dele pela que o servidor aceitou, ou pelo registro mais novo de outro
    aparelho.
    """
    if not isinstance(raw, dict) or len(raw) > watch_progress.MAX_TITLES:
        raise PreferencesError("progress invalido")
    arrived = watch_progress.clean(raw)
    with _LOCK:
        current = load(data_dir)
        now = _now_ms()
        progress = watch_progress.prune(
            watch_progress.receive(current["progress"], arrived, now), now
        )
        if progress != current["progress"]:
            _write(data_dir, _with_progress(current, progress))
    return {key: progress[key] for key in arrived if key in progress}


def add_favorites(data_dir: Path, entries: list[dict[str, Any]]) -> None:
    """Acrescenta favoritos no fim, sem tocar nos que existem (importação)."""
    with _LOCK:
        current = load(data_dir)
        known = {
            entry.get("key")
            for entry in current["favorites"]
            if isinstance(entry, dict)
        }
        added = [entry for entry in entries if entry["key"] not in known]
        if not added:
            return
        favorites = [*current["favorites"], *added][: COLLECTION_LIMITS["favorites"]]
        # Marca nova: os aparelhos adotam a lista que cresceu.
        stamp = max(_now_ms(), int(current["updated_at"]) + 1)
        document = validate({**current, "favorites": favorites, "updated_at": stamp})
        _write(data_dir, _with_progress(document, current["progress"]))


def _write(data_dir: Path, document: dict[str, Any]) -> None:
    target = path_for(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".hub-preferences.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, separators=(",", ":"))
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
