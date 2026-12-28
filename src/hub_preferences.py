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

import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import watch_progress

FILE_NAME = "hub-preferences.json"
#: Favoritos importados cujo canal não está no catálogo. Ficam fora do documento
#: porque o app Android descarta favorito sem URL e regrava a lista sem ele.
PARKED_NAME = "hub-favorites-waiting.json"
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
    # O servidor anterior soma ``vod_progress`` ao limite de 1 MiB e zera tudo
    # quando o arquivo passa dele: a cópia usa só o espaço que sobra.
    rest = {k: v for k, v in document.items() if k != "progress"}
    room = MAX_BYTES - _size({**rest, "vod_progress": {}})
    return {
        **rest,
        "vod_progress": watch_progress.to_legacy(progress, room),
        "progress": progress,
    }


def revision(document: dict[str, Any]) -> str:
    """Identifica a lista de favoritos: muda só quando ela muda.

    Vai ao lado do documento na resposta, nunca dentro dele: o app Android
    devolve o documento que leu junto com a lista *dele*, e uma revisão ali
    diria que ele viu favoritos que nunca mesclou.
    """
    text = json.dumps(document["favorites"], sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()[:16]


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


def save(
    data_dir: Path, document: object, seen: object = None
) -> tuple[bool, dict[str, Any]]:
    """Grava favoritos, recentes e navegação se forem mais novos que os salvos.

    Retorna `(gravou, documento_atual)`; quando o cliente está atrasado, o
    documento atual volta para ele adotar. O progresso é mesclado nos dois
    casos: o aparelho atrasado nos favoritos pode ter visto um filme agora.

    ``seen`` é a :func:`revision` que o cliente leu. Se a lista mudou depois, nada
    dela é trocado: sem isso, abrir um canal num aparelho atrasado apagava os
    favoritos feitos nos outros. Cliente que não a manda segue a regra antiga.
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
        accepted = float(incoming["updated_at"]) >= float(current["updated_at"]) and (
            seen is None or seen == revision(current)
        )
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


# -- importação e favoritos em espera ----------------------------------------


def parked_path(data_dir: Path) -> Path:
    return data_dir / PARKED_NAME


def parked(data_dir: Path) -> list[dict[str, Any]]:
    """Favoritos importados à espera do canal reaparecer no catálogo."""
    try:
        raw = json.loads(parked_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = raw.get("favorites") if isinstance(raw, dict) else None
    return [
        entry
        for entry in (entries if isinstance(entries, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("key"), str)
    ]


def _keys(entries: list[Any]) -> set[Any]:
    return {entry.get("key") for entry in entries if isinstance(entry, dict)}


def _append(
    current: dict[str, Any], entries: list[dict[str, Any]]
) -> tuple[dict[str, Any], int]:
    """``(documento, quantos não couberam)``; o que já existe não é tocado."""
    favorites = list(current["favorites"])
    rest = {k: v for k, v in current.items() if k != "progress"}
    used = _size({**rest, "vod_progress": {}})
    left_out = 0
    for entry in entries:
        used += _size(entry) + 2
        if len(favorites) >= COLLECTION_LIMITS["favorites"] or used > MAX_BYTES:
            used -= _size(entry) + 2
            left_out += 1
        else:
            favorites.append(entry)
    if len(favorites) == len(current["favorites"]):
        return current, left_out
    # Marca nova: os aparelhos adotam a lista que cresceu.
    stamp = max(_now_ms(), int(current["updated_at"]) + 1)
    return {**current, "favorites": favorites, "updated_at": stamp}, left_out


def import_library(
    data_dir: Path,
    found: list[dict[str, Any]],
    missing: list[dict[str, Any]],
    progress: watch_progress.Progress,
    *,
    apply: bool,
) -> dict[str, dict[str, int]]:
    """Acrescenta favoritos e progresso sem tirar nada, numa operação só.

    ``found`` são os favoritos com o canal de agora; ``missing``, os que ficam em
    espera. O resumo é contado sobre o que fica gravado, inclusive sem ``apply``,
    que faz a mesma conta e não grava.
    """
    with _LOCK:
        current = load(data_dir)
        waiting = parked(data_dir)
        listed = _keys(current["favorites"])
        fresh = [entry for entry in found if entry["key"] not in listed]
        document, left_out = _append(current, fresh)
        held = _keys(waiting) - _keys(document["favorites"])
        still = [entry for entry in waiting if entry["key"] in held]
        room = COLLECTION_LIMITS["favorites"] - len(document["favorites"]) - len(still)
        late = [
            entry
            for entry in missing
            if entry["key"] not in listed and entry["key"] not in held
        ]
        parking = late[: max(0, room)]
        known = current["progress"]
        merged, over = watch_progress.add_within(known, progress, _now_ms())
        if apply:
            if still + parking != waiting:
                _write_parked(data_dir, still + parking)
            if document is not current or merged != known:
                _write(data_dir, _with_progress(document, merged))
    new = len(merged) - len(known)
    updated = sum(merged[key] != record for key, record in known.items())
    return {
        "favorites": {
            "new": len(document["favorites"]) - len(current["favorites"]),
            "existing": len(found) + len(missing) - len(fresh) - len(late),
            "waiting": len(parking),
            "over_limit": left_out + len(late) - len(parking),
        },
        "progress": {
            "new": new,
            "updated": updated,
            "unchanged": len(progress) - new - updated - len(over),
            "over_limit": len(over),
        },
    }


def release_parked(data_dir: Path, found: list[dict[str, Any]]) -> None:
    """Põe na lista os favoritos em espera cujo canal voltou ao catálogo."""
    with _LOCK:
        waiting = parked(data_dir)
        held = _keys(waiting)
        current = load(data_dir)
        listed = _keys(current["favorites"])
        ready = [e for e in found if e["key"] in held and e["key"] not in listed]
        document, _ = _append(current, ready)
        if document is not current:
            _write(data_dir, _with_progress(document, current["progress"]))
        # Só sai da espera o que está na lista: sem espaço, continua guardado.
        listed = _keys(document["favorites"])
        still = [entry for entry in waiting if entry["key"] not in listed]
        if still != waiting:
            _write_parked(data_dir, still)


# -- arquivo -----------------------------------------------------------------


def _preserve(target: Path) -> None:
    """Guarda o arquivo que a próxima gravação não saberia refazer.

    É o caso do documento anterior ao campo ``progress`` (a volta para o servidor
    antigo depende dele) e do arquivo que não deu para ler. A cópia leva a data
    de modificação no nome e nunca é apagada. Sem conseguir copiar, a gravação
    falha: melhor não salvar do que perder os dados.
    """
    try:
        raw = target.read_bytes()
        stamp = target.stat().st_mtime_ns // 1_000_000
    except FileNotFoundError:
        return
    try:
        document = json.loads(raw)
        validate(document)
        if "progress" in document:
            return
        reason = "antes-do-progresso"
    except ValueError:
        reason = "ilegivel"
    copy = target.with_name(f"{target.stem}.{reason}-{stamp}.json")
    if not copy.exists():
        _replace(copy, raw)


def _replace(target: Path, raw: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".hub-preferences.", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _encode(document: dict[str, Any]) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()


def _write(data_dir: Path, document: dict[str, Any]) -> None:
    _preserve(path_for(data_dir))
    _replace(path_for(data_dir), _encode(document))


def _write_parked(data_dir: Path, entries: list[dict[str, Any]]) -> None:
    _replace(parked_path(data_dir), _encode({"favorites": entries}))
