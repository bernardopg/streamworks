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
    try:
        return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise PreferencesError("texto com caractere invalido") from exc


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
        if name == "vod_progress" and value is None:
            # O Hub atual manda nulo de propósito: o servidor 1.28 o recusa sem
            # gravar, em vez de trocar o progresso dele por um mapa vazio.
            value = default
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
    """Favoritos importados à espera de canal no catálogo ou de vaga na lista."""
    try:
        raw = json.loads(parked_path(data_dir).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        # Ilegível: a próxima gravação guarda uma cópia antes. Outra falha de
        # leitura sobe, para ninguém regravar por cima do que não leu.
        return []
    entries = raw.get("favorites") if isinstance(raw, dict) else None
    return [
        entry
        for entry in (entries if isinstance(entries, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("key"), str)
    ]


def snapshot(data_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A biblioteca e a espera do mesmo instante.

    Lidas em separado, um favorito liberado no meio não estaria em nenhuma das
    duas: já fora da espera e ainda fora da lista que foi lida antes.
    """
    with _LOCK:
        return load(data_dir), parked(data_dir)


def _keys(entries: list[Any]) -> set[Any]:
    return {entry.get("key") for entry in entries if isinstance(entry, dict)}


def _append(current: dict[str, Any], entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Documento com os favoritos que couberem no fim; os de antes não mudam."""
    favorites = list(current["favorites"])
    # Marca nova: os aparelhos adotam a lista que cresceu. Entra na conta do
    # espaço, porque pode ter mais algarismos que a anterior.
    stamp = max(_now_ms(), int(current["updated_at"]) + 1)
    rest = {k: v for k, v in current.items() if k != "progress"}
    used = _size({**rest, "vod_progress": {}, "updated_at": stamp})
    for entry in entries:
        cost = _size(entry) + 2
        if len(favorites) < COLLECTION_LIMITS["favorites"] and (
            used + cost <= MAX_BYTES
        ):
            favorites.append(entry)
            used += cost
    if len(favorites) == len(current["favorites"]):
        return current
    return {**current, "favorites": favorites, "updated_at": stamp}


def _within_parking(
    held: list[dict[str, Any]], entries: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Os que ainda cabem na espera, que tem os mesmos limites da lista."""
    used = _size(held)
    kept: list[dict[str, Any]] = []
    for entry in entries:
        cost = _size(entry) + 2
        if len(held) + len(kept) < COLLECTION_LIMITS["favorites"] and (
            used + cost <= MAX_BYTES
        ):
            kept.append(entry)
            used += cost
    return kept


def import_library(
    data_dir: Path,
    entries: list[dict[str, Any]],
    channels: dict[str, Any],
    progress: watch_progress.Progress,
    *,
    apply: bool,
) -> dict[str, dict[str, int]]:
    """Acrescenta favoritos e progresso sem tirar nada, numa operação só.

    ``channels`` traz o canal de agora por chave. O favorito sem canal, ou sem
    vaga na lista, fica em espera. O resumo é contado sobre o que fica gravado,
    inclusive sem ``apply``, que faz a mesma conta e não grava.

    O documento vai primeiro e a espera depois: interrompida no meio, a
    importação pode ser repetida, e nada se perde nem se repete.
    """
    with _LOCK:
        current = load(data_dir)
        waiting = parked(data_dir)
        before = _keys(current["favorites"])
        document = _append(
            current,
            [
                {**entry, "channel": channels[entry["key"]]}
                for entry in entries
                if entry["key"] in channels and entry["key"] not in before
            ],
        )
        listed = _keys(document["favorites"])
        still = [entry for entry in waiting if entry["key"] not in listed]
        late = [entry for entry in entries if entry["key"] not in listed | _keys(still)]
        parking = _within_parking(still, late)
        known = current["progress"]
        merged, over = watch_progress.add_within(known, progress, _now_ms())
        if apply:
            if document is not current or merged != known:
                _write(data_dir, _with_progress(document, merged))
            if still + parking != waiting:
                _write_parked(data_dir, still + parking)
    added = len(document["favorites"]) - len(current["favorites"])
    new = len(merged) - len(known)
    updated = sum(merged[key] != record for key, record in known.items())
    return {
        "favorites": {
            "new": added,
            "existing": len(entries) - added - len(late),
            "waiting": len(parking),
            "over_limit": len(late) - len(parking),
        },
        "progress": {
            "new": new,
            "updated": updated,
            "unchanged": len(progress) - new - updated - len(over),
            "over_limit": len(over),
        },
    }


def release_parked(data_dir: Path, channels: dict[str, Any]) -> None:
    """Põe na lista os favoritos em espera cujo canal está no catálogo."""
    with _LOCK:
        waiting = parked(data_dir)
        current = load(data_dir)
        before = _keys(current["favorites"])
        document = _append(
            current,
            [
                {**entry, "channel": channels[entry["key"]]}
                for entry in waiting
                if entry["key"] in channels and entry["key"] not in before
            ],
        )
        if document is not current:
            _write(data_dir, _with_progress(document, current["progress"]))
        # Só sai da espera o que já está gravado na lista: sem espaço, ou se a
        # gravação acima falhar, continua guardado.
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
        if target.name == PARKED_NAME:
            return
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


def _readable_by_1_28(document: dict[str, Any]) -> bool:
    """As regras com que a 1.28.0 lê o arquivo; fora delas, ela lê vazio.

    Estão escritas à parte das de agora de propósito: mudar um limite aqui não
    muda o que a versão antiga aceita. ``tests/support/hub_preferences_1_28.py``
    é o módulo daquela versão, e os testes comparam os dois.
    """
    known = {
        name: document[name]
        for name in ("updated_at", "favorites", "history", "vod_progress", "workspace")
        if name in document
    }
    return (
        len(known["favorites"]) <= 500
        and len(known["history"]) <= 100
        and len(known["vod_progress"]) <= 1000
        and len(json.dumps(known.get("workspace", {})).encode()) <= 384 * 1024
        and _size(known) <= 1024 * 1024
    )


def _write(data_dir: Path, document: dict[str, Any]) -> None:
    """Único lugar que troca o documento.

    Relê o que vai gravar, pelas regras desta versão e pelas da 1.28.0, antes da
    troca atômica. As duas tratam um arquivo fora das regras como vazio, então
    recusar a gravação é sempre melhor do que fazê-la.
    """
    try:
        raw = _encode(document)
        final = json.loads(raw)
        again = validate(final)
        intact = _encode({**again, "vod_progress": final["vod_progress"]}) == _encode(
            {name: final[name] for name in again}
        )
    except ValueError as exc:
        raise PreferencesError("gravação recusada: documento ilegível") from exc
    if not intact or not _readable_by_1_28(final):
        raise PreferencesError("gravação recusada: documento fora dos limites")
    _preserve(path_for(data_dir))
    _replace(path_for(data_dir), raw)


def _write_parked(data_dir: Path, entries: list[dict[str, Any]]) -> None:
    _preserve(parked_path(data_dir))
    _replace(parked_path(data_dir), _encode({"favorites": entries}))
