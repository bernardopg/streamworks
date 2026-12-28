"""Progresso de reprodução por título e a mesclagem entre aparelhos (ADD-11).

Cada título tem um registro próprio: posição, duração, concluído e marca de
tempo, mais o mínimo para mostrá-lo e reencontrá-lo. A URL do stream não entra:
ela vence, muda de fonte e costuma levar credencial.

O conflito é resolvido por título: vence o registro com a marca mais nova.
:func:`merge` é o máximo de uma ordem total, por isso é comutativa, associativa
e idempotente: a ordem em que os aparelhos chegam não muda o resultado. O que
depende do relógio (:func:`receive`) e a poda (:func:`prune`) ficam fora dela.

Exclusão é um registro com ``deleted`` (lápide), não uma ausência. Assim, um
aparelho atrasado não ressuscita o título, e um cliente que regrava o documento
sem conhecer o progresso não apaga nada.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

Record = dict[str, Any]
Progress = dict[str, Record]

#: Títulos guardados, lápides inclusive; passou disso, saem os mais antigos.
MAX_TITLES = 1000
#: Tamanho do mapa em JSON. Fica fora do limite de 1 MiB do resto do documento.
MAX_BYTES = 256 * 1024
MAX_KEY = 256
#: Depois disso a lápide sai. Aparelho parado há mais tempo pode trazer de volta.
TOMBSTONE_MS = 90 * 24 * 3600 * 1000
#: Folga para relógios que não batem; acima dela a marca vira a hora do servidor.
FUTURE_TOLERANCE_MS = 2 * 60 * 1000
#: Títulos que o Hub anterior à ADD-11 ainda recebe em ``vod_progress``.
LEGACY_LIMIT = 50
MAX_SECONDS = 7 * 24 * 3600

KINDS = ("movie", "episode", "recording")
_TEXT_LIMITS = {
    "title": 200,
    "logo": 400,
    "series_id": 200,
    "series_title": 200,
    "addon_type": 40,
    "imdb": 16,
}
_NUMBERS = ("season", "episode", "tmdb")
_IMDB_RE = re.compile(r"^tt\d{5,12}$")
_MAX_IDS = 6
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def safe_id(value: object) -> str:
    """Id de título sem URL nem caractere de controle; vazio quando não serve."""
    if not isinstance(value, str) or not value or len(value) > MAX_KEY:
        return ""
    # O app Android até a 1.26 salvava o filme como ``vod:vod_…``.
    text = value.removeprefix("vod:") if value.startswith("vod:vod_") else value
    return "" if "://" in text or _CONTROL_RE.search(text) else text


def safe_logo(value: object) -> str:
    """Endereço de imagem sem usuário, senha nem consulta."""
    if not isinstance(value, str) or len(value) > _TEXT_LIMITS["logo"]:
        return ""
    if _CONTROL_RE.search(value):
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if "@" in parsed.netloc or parsed.query or parsed.fragment:
        return ""
    return value


def _number(value: object, limit: float) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # ``not (0 <= x)`` também recusa NaN.
    return value if 0 <= value <= limit else None


def clean_record(raw: object) -> Record | None:
    """Só os campos conhecidos, dentro dos limites; ``None`` se não é progresso."""
    if not isinstance(raw, Mapping):
        return None
    stamp = _number(raw.get("updated_at"), 1e15)
    if stamp is None:
        return None
    if raw.get("deleted") is True:
        return {"updated_at": int(stamp), "deleted": True}
    position = _number(raw.get("position"), MAX_SECONDS)
    duration = _number(raw.get("duration"), MAX_SECONDS)
    if position is None or duration is None or duration < 1:
        return None
    record: Record = {
        "updated_at": int(stamp),
        # Décimos de segundo bastam e mantêm o documento pequeno.
        "position": round(float(position), 1),
        "duration": round(float(duration), 1),
        "finished": raw.get("finished") is True,
    }
    if raw.get("kind") in KINDS:
        record["kind"] = raw["kind"]
    for name, limit in _TEXT_LIMITS.items():
        value = raw.get(name)
        if name == "logo":
            value = safe_logo(value)
        elif name in {"series_id", "addon_type"}:
            value = safe_id(value)
        elif name == "imdb" and not _IMDB_RE.match(str(value)):
            value = ""
        if isinstance(value, str) and value:
            record[name] = _CONTROL_RE.sub(" ", value)[:limit]
    for name in _NUMBERS:
        number = _number(raw.get(name), 1e9)
        if number is not None:
            record[name] = int(number)
    ids = raw.get("ids")
    if isinstance(ids, list):
        kept = [item for item in map(safe_id, ids) if item][:_MAX_IDS]
        if kept:
            record["ids"] = kept
    return record


def clean(raw: object) -> Progress:
    """Mapa ``título -> registro`` só com entradas válidas.

    A entrada ruim é descartada sozinha: recusar o documento inteiro travaria a
    sincronização dos favoritos por causa de um título.
    """
    if not isinstance(raw, Mapping):
        return {}
    found: Progress = {}
    for name, value in raw.items():
        key = safe_id(name)
        record = clean_record(value)
        if key and record is not None:
            found[key] = newest(found[key], record) if key in found else record
    return found


#: Texto que só enfeita a tela, na ordem em que sai quando falta espaço.
DISPLAY_FIELDS = ("logo", "series_title", "title", "ids")


def _order(record: Record) -> tuple[Any, ...]:
    """A ordem que decide o conflito, a mesma de ``lib/progressOrder.ts``.

    A marca decide. O resto só desempata: excluído, concluído, posição e, por
    fim, o conteúdo, campo a campo. Os textos são comparados em UTF-16, que é
    como o JavaScript compara. Os casos dos dois lados estão em
    ``tests/fixtures/progress-order.json``.
    """
    return (
        record["updated_at"],
        record.get("deleted") is True,
        record.get("finished") is True,
        record.get("position", 0),
        record.get("duration", 0),
        *(record.get(name, -1) for name in ("season", "episode", "tmdb")),
        *(
            str(record.get(name, "")).encode("utf-16-be")
            for name in ("kind", "series_id", "addon_type", "imdb")
        ),
        "\n".join(record.get("ids", ())).encode("utf-16-be"),
        *(
            str(record.get(name, "")).encode("utf-16-be")
            for name in ("title", "series_title", "logo")
        ),
    )


def newest(left: Record, right: Record) -> Record:
    return max(left, right, key=_order)


def merge(left: Progress, right: Progress) -> Progress:
    """União por título; no conflito fica o registro mais novo."""
    merged = dict(left)
    for key, record in right.items():
        merged[key] = newest(merged[key], record) if key in merged else record
    return merged


def _capped(progress: Progress, now_ms: int, ceiling: int) -> Progress:
    limit = now_ms + FUTURE_TOLERANCE_MS
    return {
        key: {**record, "updated_at": ceiling}
        if record["updated_at"] > limit
        else record
        for key, record in progress.items()
    }


def receive(current: Progress, incoming: Progress, now_ms: int) -> Progress:
    """Mescla o que chegou, com o relógio do servidor como teto.

    Um aparelho com o relógio adiantado venceria todos os outros até o dia que
    ele acha que é. A marca além da folga vira a hora do servidor. O que já
    estava salvo no futuro (o relógio do servidor é que voltou) fica um
    instante atrás, para a escrita que chega agora valer.
    """
    return merge(
        _capped(current, now_ms, now_ms - 1), _capped(incoming, now_ms, now_ms)
    )


def _cost(key: str, record: Record) -> int:
    # Chave, dois-pontos, vírgula e espaços do JSON.
    return _size(key) + _size(record) + 4


def prune(progress: Progress, now_ms: int) -> Progress:
    """Tira lápide vencida e faz o mapa caber nos limites.

    Acima do número de títulos saem os mais antigos. Acima do tamanho sai
    primeiro o que só enfeita a tela (capa, nomes, outras fontes), dos já
    vistos e mais antigos para os demais; a posição é a última coisa a sair.
    """
    ordered = sorted(
        (
            (key, record)
            for key, record in progress.items()
            if not (
                record.get("deleted") and record["updated_at"] < now_ms - TOMBSTONE_MS
            )
        ),
        key=lambda item: (item[1]["updated_at"], item[0]),
        reverse=True,
    )[:MAX_TITLES]
    kept = dict(ordered)
    used = 2 + sum(_cost(key, record) for key, record in ordered)
    if used <= MAX_BYTES:
        return kept
    oldest = [key for key, _ in reversed(ordered)]
    # ``sorted`` é estável: dentro de cada grupo segue do mais antigo ao mais novo.
    victims = sorted(oldest, key=lambda key: not kept[key].get("finished"))
    for name in DISPLAY_FIELDS:
        for key in victims:
            if used <= MAX_BYTES:
                return kept
            if name in kept[key]:
                lighter = {k: v for k, v in kept[key].items() if k != name}
                used += _cost(key, lighter) - _cost(key, kept[key])
                kept[key] = lighter
    for key in oldest:
        if used <= MAX_BYTES:
            break
        used -= _cost(key, kept.pop(key))
    return kept


def add_within(
    known: Progress, incoming: Progress, now_ms: int
) -> tuple[Progress, set[str]]:
    """Mescla uma importação sem tirar nada do que já existia.

    Devolve o resultado e as chaves que não couberam. O que existe só muda
    para uma versão mais nova do mesmo título; os novos entram, do mais recente
    ao mais antigo, enquanto houver espaço.
    """
    result = dict(known)
    used = 2 + sum(_cost(key, record) for key, record in known.items())
    left_out: set[str] = set()
    arrived = _capped(incoming, now_ms, now_ms)
    for key in sorted(arrived, key=lambda k: (-arrived[k]["updated_at"], k)):
        current = result.get(key)
        record = arrived[key]
        if current is not None and newest(current, record) == current:
            continue
        before = _cost(key, current) if current is not None else 0
        bare = {k: v for k, v in record.items() if k not in DISPLAY_FIELDS}
        if current is not None:
            bare |= {k: current[k] for k in DISPLAY_FIELDS if k in current}
        for candidate in (record, bare):
            total = used - before + _cost(key, candidate)
            if total <= MAX_BYTES and (current is not None or len(result) < MAX_TITLES):
                result[key] = candidate
                used = total
                break
        else:
            left_out.add(key)
    return result, left_out


def active(progress: Progress) -> Progress:
    """Títulos em andamento: nem concluídos nem excluídos."""
    return {
        key: record
        for key, record in progress.items()
        if not record.get("deleted") and not record.get("finished")
    }


# -- cliente anterior à ADD-11 ---------------------------------------------


def from_legacy(raw: object, known: Progress, now_ms: int) -> Progress:
    """Converte o ``vod_progress`` do Hub antigo (``{canal, posição…}``).

    Ausência não é exclusão: esse formato não diz qual dos dois aconteceu. O
    registro só entra se for mais novo que o conhecido, e herda dele os campos
    que o formato antigo não tem. Marca no futuro não passa por cima do que já
    existe: esse cliente reenvia tudo a cada mudança, e ela venceria sempre.
    """
    found: Progress = {}
    for name, entry in raw.items() if isinstance(raw, Mapping) else ():
        if not isinstance(entry, Mapping) or not isinstance(
            entry.get("channel"), Mapping
        ):
            continue
        channel = entry["channel"]
        catalog = channel.get("catalog")
        key = safe_id(name)
        previous = known.get(key, {})
        kind = catalog.get("kind") if isinstance(catalog, Mapping) else None
        record = clean_record(
            {
                **{k: v for k, v in previous.items() if k != "deleted"},
                "title": channel.get("title"),
                "logo": channel.get("logo"),
                "kind": kind if kind in KINDS else previous.get("kind"),
                "ids": channel.get("source_ids") or previous.get("ids"),
                "position": entry.get("position"),
                "duration": entry.get("duration"),
                "finished": False,
                "updated_at": entry.get("updatedAt"),
            }
        )
        if not key or record is None:
            continue
        stamp = record["updated_at"]
        if previous and (
            stamp <= previous["updated_at"] or stamp > now_ms + FUTURE_TOLERANCE_MS
        ):
            continue
        found[key] = newest(found[key], record) if key in found else record
    return found


def to_legacy(progress: Progress, room: int) -> dict[str, Any]:
    """Os títulos do catálogo em andamento no formato do Hub antigo.

    Sem URL: ele a busca pelo id. Título de addon fica de fora, porque aquele
    Hub só sabia tocar a URL guardada. ``room`` é o que sobra, em bytes, no
    documento que o servidor antigo aceita: passar dele o faria tratar o arquivo
    inteiro como corrompido.
    """
    recent = sorted(
        (item for item in active(progress).items() if item[0].startswith("vod_")),
        key=lambda item: (item[1]["updated_at"], item[0]),
        reverse=True,
    )[:LEGACY_LIMIT]
    view: dict[str, Any] = {}
    for key, record in recent:
        entry = {
            "channel": {
                "id": key,
                "title": record.get("title", ""),
                "url": "",
                "logo": record.get("logo", ""),
                "group": "Cinema",
                "source": "",
                "quality": "HD",
                "tvg_id": key,
                "catalog": {"kind": record.get("kind", "movie")},
                **({"source_ids": record["ids"]} if "ids" in record else {}),
            },
            "position": record["position"],
            "duration": record["duration"],
            "updatedAt": record["updated_at"],
        }
        room -= _cost(key, entry)
        if room < 0:
            break
        view[key] = entry
    return view
