"""Listas de configuração como itens editáveis.

Os itens continuam guardados nos arquivos de texto de ``config/`` (o pipeline,
o scheduler e o bot do Telegram leem esses arquivos a cada uso, então uma
mudança vale no próximo run e no próximo comando, sem recriar contêiner). Este
módulo dá a eles uma leitura estruturada, com estado, motivo e data, e
operações de item: adicionar, editar, mudar de estado e apagar.

Regras de preservação: cada operação reescreve só a linha do item. Cabeçalhos,
comentários de seção e linhas em branco ficam como estão, e a escrita é
atômica, com cópia ``.bak`` do arquivo anterior.

Estados por tipo:

- ``sources``: ``active``; ``quarantine`` (linha comentada com a nota
  ``(quarentena: …)``, gravada pela automação ou pela UI); ``disabled`` (linha
  comentada sem essa nota).
- ``blocked_hosts``: ``blocked``; ``ignored`` (linha comentada: o host volta a
  ser testado).
- ``filters``: ``active``; ``disabled`` (prefixo ``#off``, para não confundir
  com comentário livre).

Credencial: a API mostra a URL na forma pública (``public_url``). Quem edita
devolve o ``***`` como recebeu, e a escrita repõe o valor gravado. Desfazer uma
exclusão ou edição parte da auditoria, então a credencial nunca vai à tela.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Callable
from typing import Any, Mapping
from urllib.parse import urlparse

import runtime_config
from iptv_logo import normalize_logo_reference
from public_url import public_field, restore_field

_SPEC_KINDS = ("epgs", "discovery_seeds", "vod_sources")
_NEW_LISTS = (*_SPEC_KINDS, "logo_aliases")
FILES = {
    **{kind: f"{kind}.txt" for kind in _NEW_LISTS},
    "sources": "sources.txt",
    "vod_sources": "sources-vod.txt",
    "blocked_hosts": "blocked_hosts.txt",
    "filters": "filters.txt",
}
KINDS = tuple(FILES)
STATES = {
    "logo_aliases": ("active", "disabled"),
    **{kind: ("active", "quarantine", "disabled") for kind in _SPEC_KINDS},
    "sources": ("active", "quarantine", "disabled"),
    "blocked_hosts": ("blocked", "ignored"),
    "filters": ("active", "disabled"),
}
AUDIT_FILE = "config_audit.jsonl"
FILTER_OFF_PREFIX = "#off "

_GITHUB_PAGE_HOSTS = frozenset({"github.com", "www.github.com"})
_SOURCE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
# Sempre com ``fullmatch``: o ``$`` aceita um "\n" no fim, e o host
# "cdn.test\n" passava na validação e quebrava a linha no arquivo (COV-15).
_HOST_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})?)*$"
)
_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_QUARANTINE_RE = re.compile(r"\s*\(quarentena:\s*([^)]*)\)\s*$")
_REVIVED_RE = re.compile(r"\s*\(reativado\s+(20\d{2}-\d{2}-\d{2}):\s*([^)]*)\)\s*$")
# Uma fonte reativada e depois posta em quarentena acumula as duas notas.
_STATE_NOTE_RE = re.compile(r"(?:\s*\((?:quarentena|reativado)[^)]*\))+\s*$")
_EXPIRES_RE = re.compile(r"expira\s+(20\d{2}-\d{2}-\d{2})")
_STREAMS_RE = re.compile(r"(\d+)\s+(?:streams|urls)")
_RATE_RE = re.compile(r"(\d+(?:[.,]\d+)?)%")


def _breaks_line(value: str) -> bool:
    """O valor vira mais de uma linha quando o arquivo é relido.

    O arquivo é lido com ``splitlines``, que quebra também em ``\r``, ``\v``,
    ``\f``, ``\x1c``–``\x1e``, ``\x85``, ``\u2028`` e ``\u2029``: um filtro
    "a\r.*" gravado pela UI voltava como dois filtros, e o ``.*`` descartava o
    catálogo inteiro (achado pelo fuzzing da COV-15).
    """
    return bool(value) and value.splitlines() != [value]


def _hostname(url: str) -> str:
    """Host de uma URL colada no campo; IPv6 malformado vira host vazio.

    ``urlparse("http://[x").hostname`` levanta ``ValueError``, que escapava
    da validação como erro 500 em vez de mensagem para a UI (COV-15).
    """
    try:
        return urlparse(url).hostname or ""
    except ValueError:
        return ""


def public_item(kind: str, item: Mapping[str, Any]) -> dict[str, Any]:
    """O item como sai na API. Filtro é expressão regular, não endereço."""
    if kind == "filters":
        return dict(item)
    return {
        key: public_field(value) if isinstance(value, str) else value
        for key, value in item.items()
    }


class ConfigItemError(ValueError):
    """Entrada inválida do usuário; a mensagem vai direto para a UI."""


@dataclass
class Item:
    id: str
    line: int
    state: str
    fields: dict[str, str] = field(default_factory=dict)
    reason: str = ""
    state_date: str = ""
    auto: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "line": self.line,
            "state": self.state,
            "reason": self.reason,
            "state_date": self.state_date,
            "auto": self.auto,
            **self.fields,
        }


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise ConfigItemError(f"tipo de configuração desconhecido: {kind}")


def _path(config_dir: Path, kind: str) -> Path:
    return config_dir / FILES[kind]


def _read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return path.read_bytes().decode("utf-8").splitlines(keepends=True)


def _revision(lines: list[str]) -> str:
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def _last_date(text: str) -> str:
    dates = _DATE_RE.findall(text)
    return dates[-1] if dates else ""


# --- Fontes -------------------------------------------------------------------
def _parse_source(line: str, number: int) -> Item | None:
    raw = line.strip()
    commented = raw.startswith("#")
    body = raw.lstrip("#").strip() if commented else raw
    parts = [part.strip() for part in body.split("|")]
    if len(parts) < 2 or not re.match(r"^https?://", parts[1], re.IGNORECASE):
        return None
    if not _SOURCE_NAME_RE.fullmatch(parts[0]):
        return None
    notes = "|".join(parts[3:]) if len(parts) > 3 else ""
    state, reason, state_date, auto = "active", "", "", False
    quarantine = _QUARANTINE_RE.search(notes)
    revived = _REVIVED_RE.search(notes)
    if commented and quarantine:
        state = "quarantine"
        reason = quarantine.group(1).strip()
        state_date = _last_date(reason)
        auto = "cofre" in reason or bool(_RATE_RE.search(reason))
    elif commented:
        state = "disabled"
        state_date = _last_date(notes)
    elif revived:
        state_date = revived.group(1)
        reason = f"reativado: {revived.group(2).strip()}"
    return Item(
        id=parts[0],
        line=number,
        state=state,
        reason=reason,
        state_date=state_date,
        auto=auto,
        fields={
            "name": parts[0],
            "url": parts[1],
            "group": parts[2] if len(parts) > 2 and parts[2] else "ungrouped",
            "notes": _STATE_NOTE_RE.sub("", notes).strip(),
        },
    )


def _format_source(fields: Mapping[str, str], state: str, reason: str) -> str:
    notes = fields.get("notes", "").strip()
    if state == "quarantine":
        today = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
        detail = reason.strip() or "manual"
        if not _DATE_RE.search(detail):
            detail = f"{detail} {today}"
        notes = f"{notes} (quarentena: {detail})".strip()
    elif state == "active" and reason.startswith("reativado"):
        notes = f"{notes} ({reason.replace('reativado: ', 'reativado ', 1)})".strip()
    line = "|".join(
        [fields["name"], fields["url"], fields.get("group") or "ungrouped", notes]
    )
    return line if state == "active" else f"# {line}"


def _validate_source(
    fields: Mapping[str, str], previous: Mapping[str, str] | None = None
) -> dict[str, str]:
    name = str(fields.get("name", "")).strip()
    url = str(fields.get("url", "")).strip()
    group = str(fields.get("group", "")).strip() or "ungrouped"
    notes = " ".join(str(fields.get("notes", "")).split())
    if not _SOURCE_NAME_RE.fullmatch(name):
        raise ConfigItemError(
            "nome inválido: use letras, números, ponto, hífen e sublinhado"
        )
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
    except ValueError as exc:  # "http://[x": IPv6 malformado
        raise ConfigItemError("URL inválida") from exc
    if parsed.scheme not in ("http", "https") or not hostname:
        raise ConfigItemError("a URL precisa começar com http:// ou https://")
    # Host exato: "github.com" como substring casaria também
    # "github.com.exemplo.net" ou um caminho que cite o domínio.
    if hostname.lower() in _GITHUB_PAGE_HOSTS and "/blob/" in parsed.path:
        raise ConfigItemError(
            "use a URL raw do GitHub (raw.githubusercontent.com), não a página /blob/"
        )
    for label, value in (("url", url), ("grupo", group), ("notas", notes)):
        if "|" in value or _breaks_line(value):
            raise ConfigItemError(f"{label} não pode conter '|' nem quebra de linha")
    kept = previous is not None and previous.get("group") == fields.get("group")
    if not kept and not re.fullmatch(r"[A-Za-z0-9_./-]+", group):
        raise ConfigItemError("grupo inválido: use o formato country/br/community")
    return {"name": name, "url": url, "group": group, "notes": notes}


# --- Hosts bloqueados -----------------------------------------------------------
def _parse_host(line: str, number: int) -> Item | None:
    raw = line.strip()
    if not raw:
        return None
    commented = raw.startswith("#")
    body = raw.lstrip("#").strip() if commented else raw
    host, _, note = body.partition("#")
    host = host.strip()
    # Cabeçalho ("# Hosts bloqueados na etapa normalize.") tem espaço e não é
    # hostname; só linha comentada com um host sozinho conta como ignorada.
    if not host or " " in host or not _HOST_RE.fullmatch(host) or "." not in host:
        return None
    note = note.strip()
    expires = _EXPIRES_RE.search(note)
    streams = _STREAMS_RE.search(note)
    dated = _DATE_RE.search(note)
    return Item(
        id=host.lower(),
        line=number,
        state="ignored" if commented else "blocked",
        reason=note,
        state_date=dated.group(1) if dated else "",
        auto=note.startswith("auto:") or note.startswith("tripped"),
        fields={
            "host": host.lower(),
            "note": note,
            "expires": expires.group(1) if expires else "",
            "streams": streams.group(1) if streams else "",
        },
    )


def _format_host(fields: Mapping[str, str], state: str) -> str:
    note = fields.get("note", "").strip()
    line = f"{fields['host']}  # {note}" if note else fields["host"]
    return line if state == "blocked" else f"# {line}"


def _validate_host(fields: Mapping[str, str]) -> dict[str, str]:
    host = str(fields.get("host", "")).strip().lower()
    if "://" in host:
        host = _hostname(host)
    host = host.split("/", 1)[0].split(":", 1)[0]
    # "#" abre o comentário da linha; dentro da nota ele partiria o registro.
    note = " ".join(str(fields.get("note", "")).replace("#", " ").split())
    if not _HOST_RE.fullmatch(host) or "." not in host:
        raise ConfigItemError("host inválido: informe só o domínio ou o IP")
    return {"host": host, "note": note}


# --- Filtros ----------------------------------------------------------------------
def _parse_filter(line: str, number: int) -> Item | None:
    raw = line.strip()
    if not raw:
        return None
    disabled = raw.startswith(FILTER_OFF_PREFIX)
    if raw.startswith("#") and not disabled:
        return None
    # ``raw`` já vem sem espaço nas pontas, então o padrão nunca fica vazio.
    pattern = raw[len(FILTER_OFF_PREFIX) :].strip() if disabled else raw
    return Item(
        id=pattern,
        line=number,
        state="disabled" if disabled else "active",
        fields={"pattern": pattern},
    )


def _format_filter(fields: Mapping[str, str], state: str) -> str:
    pattern = fields["pattern"]
    return pattern if state == "active" else f"{FILTER_OFF_PREFIX}{pattern}"


def _validate_filter(fields: Mapping[str, str]) -> dict[str, str]:
    pattern = str(fields.get("pattern", "")).strip()
    if not pattern:
        raise ConfigItemError("a expressão não pode ficar vazia")
    if pattern.startswith("#"):
        raise ConfigItemError("a expressão não pode começar com '#'")
    if _breaks_line(pattern):
        raise ConfigItemError("a expressão precisa caber em uma linha")
    try:
        re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ConfigItemError(f"expressão regular inválida: {exc}") from exc
    return {"pattern": pattern}


def _alias_id(fields: Mapping[str, str]) -> str:
    # O pipeline aceita várias imagens de reserva para o mesmo canal.
    return "|".join(
        (
            fields["country"].casefold(),
            fields["slug"].casefold(),
            hashlib.sha256(fields["url"].encode()).hexdigest()[:16],
        )
    )


def _parse_alias(line: str, number: int) -> Item | None:
    raw = line.strip()
    parts = [part.strip() for part in raw.lstrip("#").strip().split("|")]
    if len(parts) != 3 or not all(parts) or not re.match(r"^https?://", parts[2], re.I):
        return None
    fields = dict(zip(("country", "slug", "url"), parts, strict=True))
    return Item(
        _alias_id(fields),
        number,
        "disabled" if raw.startswith("#") else "active",
        fields,
    )


def _validate_alias(fields: Mapping[str, str]) -> dict[str, str]:
    clean = {
        key: str(fields.get(key, "")).strip() for key in ("country", "slug", "url")
    }
    if clean["country"].startswith("#") or any(
        not v or "|" in v or _breaks_line(v) for v in clean.values()
    ):
        raise ConfigItemError("país, slug e URL obrigatórios, sem separadores")
    try:
        valid = normalize_logo_reference(clean["url"])
    except ValueError:
        valid = ""
    if not valid or re.search(r"\s", clean["url"]):
        raise ConfigItemError("URL de logo inválida")
    return clean


def _parse_spec(line: str, number: int) -> Item | None:
    parts = line.strip().split("|")
    item = _parse_source("|".join(parts[:4]), number)
    if item and len(parts) > 4:
        item.fields["mode"] = parts[4].strip()
        item.fields["mirror"] = parts[5].strip() if len(parts) > 5 else ""
    return item


def _validate_spec(
    fields: Mapping[str, str], previous: Mapping[str, str] | None = None
) -> dict[str, str]:
    clean = _validate_source(fields, previous)
    # A validação de fonte compacta espaços internos. Uma alteração no
    # grupo não deve modificar a descrição original, mesmo com notas de estado.
    if previous and previous.get("notes") == fields.get("notes"):
        clean["notes"] = previous["notes"]
    if re.search(r"\s", clean["url"]):
        raise ConfigItemError("URL inválida")
    mode = str(fields.get("mode", "")).strip()
    mirror = str(fields.get("mirror", "")).strip()
    if mode not in ("", "crawl", "fetch") and (
        not previous or mode != previous.get("mode")
    ):
        raise ConfigItemError("modo inválido: use crawl ou fetch")
    if mirror and (not previous or mirror != previous.get("mirror")):
        _validate_source({"name": "mirror", "url": mirror})
        if re.search(r"\s", mirror):
            raise ConfigItemError("URL de espelho inválida")
    return {**clean, "mode": mode, "mirror": mirror}


def _edit_columns(line: str, old: Item, fields: Mapping[str, str], kind: str) -> str:
    # Preserve espaços, notas de estado acumuladas e colunas não editadas.
    columns = line.split("|")
    keys = (
        ("country", "slug", "url")
        if kind == "logo_aliases"
        else ("name", "url", "group", "notes", "mode", "mirror")
    )
    for i, key in enumerate(keys):
        value = fields.get(key, "")
        if old.fields.get(key, "") == value:
            continue
        while len(columns) <= i:
            columns.append("")
        original = columns[i]
        prefix = re.match(r"^[#\s]*" if i == 0 else r"^\s*", original)
        start = prefix.end() if prefix else 0
        end = len(original.rstrip())
        if key == "notes" and (note := _STATE_NOTE_RE.search(original)):
            end = note.start()
        columns[i] = original[:start] + value + original[max(start, end) :]
    return "|".join(columns)


_PARSERS = {
    "logo_aliases": _parse_alias,
    **{kind: _parse_spec for kind in _SPEC_KINDS},
    "sources": _parse_source,
    "blocked_hosts": _parse_host,
    "filters": _parse_filter,
}
_VALIDATORS = {
    "logo_aliases": _validate_alias,
    **{kind: _validate_spec for kind in _SPEC_KINDS},
    "sources": _validate_source,
    "blocked_hosts": _validate_host,
    "filters": _validate_filter,
}
_DEFAULT_STATE = {kind: states[0] for kind, states in STATES.items()}


def _format(kind: str, fields: Mapping[str, str], state: str, reason: str) -> str:
    if kind == "logo_aliases":
        return ("" if state == "active" else "# ") + "|".join(
            fields[k] for k in ("country", "slug", "url")
        )
    if kind in _SPEC_KINDS:
        line = _format_source(fields, state, reason)
        if fields.get("mode") or fields.get("mirror"):
            line += "|" + (fields.get("mode") or "fetch")
        if fields.get("mirror"):
            line += "|" + fields["mirror"]
        return line
    if kind == "sources":
        return _format_source(fields, state, reason)
    if kind == "blocked_hosts":
        return _format_host(fields, state)
    return _format_filter(fields, state)


def parse_items(kind: str, lines: list[str]) -> list[Item]:
    _check_kind(kind)
    parser = _PARSERS[kind]
    items: list[Item] = []
    seen: set[str] = set()
    for number, line in enumerate(lines, start=1):
        item = parser(line, number)
        if item is None:
            continue
        # Duplicata no arquivo: a primeira ocorrência responde pelo id; as
        # outras ganham sufixo para continuarem editáveis.
        if item.id in seen:
            item.id = f"{item.id}@{number}"
        seen.add(item.id)
        items.append(item)
    return items


# --- Auditoria --------------------------------------------------------------------
def _audit(data_dir: Path | None, record: dict[str, Any]) -> None:
    """Uma linha no histórico. Ele guarda a URL completa: só o dono lê."""
    if data_dir is None:
        return
    record = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
    runtime_config.append_private(
        data_dir / AUDIT_FILE, json.dumps(record, ensure_ascii=False) + "\n"
    )


def protect_copies(config_dir: Path, data_dir: Path) -> None:
    """Fecha o histórico e os ``.bak`` que versões anteriores deixaram abertos."""
    for path in (data_dir / AUDIT_FILE, *config_dir.glob("*.bak")):
        runtime_config.make_private(path)


def read_audit(data_dir: Path, kind: str = "", limit: int = 100) -> list[dict]:
    """Últimas mudanças, da mais nova para a mais antiga."""
    path = data_dir / AUDIT_FILE
    if not path.exists():
        return []
    records: list[dict] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and (not kind or record.get("kind") == kind):
            records.append(record)
    return records[::-1][: max(1, limit)]


def public_audit(data_dir: Path, kind: str = "") -> list[dict]:
    """O histórico para a API: URL de fonte pode levar credencial no caminho."""

    def hide(record_kind: str, state: object) -> object:
        if not isinstance(state, dict):
            return state
        return {
            key: "••••" if isinstance(value, str) and "://" in value else value
            for key, value in public_item(record_kind, state).items()
        }

    return [
        {
            **record,
            "before": hide(str(record.get("kind")), record.get("before")),
            "after": hide(str(record.get("kind")), record.get("after")),
        }
        for record in read_audit(data_dir, kind)
    ]


def _last_changes(data_dir: Path | None, kind: str) -> dict[str, dict]:
    if data_dir is None:
        return {}
    latest: dict[str, dict] = {}
    for record in read_audit(data_dir, kind, limit=100_000):
        latest.setdefault(str(record.get("id")), record)
    return latest


# --- Leitura ------------------------------------------------------------------------
def list_items(
    kind: str,
    config_dir: Path,
    *,
    data_dir: Path | None = None,
    stats: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Itens do arquivo, com contagem por estado e a última mudança de cada um.

    ``stats`` é o resultado do último run por id (taxa de sucesso, válidos,
    status do download); quem chama decide de onde vem.
    """
    _check_kind(kind)
    path = _path(config_dir, kind)
    lines = _read_lines(path)
    items = parse_items(kind, lines)
    changes = _last_changes(data_dir, kind)
    counts = {state: 0 for state in STATES[kind]}
    rows = []
    for item in items:
        counts[item.state] += 1
        row = item.to_json()
        change = changes.get(item.id)
        row["updated_at"] = change.get("at", "") if change else ""
        row["updated_by"] = change.get("actor", "") if change else ""
        if stats and item.id in stats:
            row["stats"] = dict(stats[item.id])
        rows.append(row)
    return {
        "ok": True,
        "kind": kind,
        "file": FILES[kind],
        "revision": _revision(lines),
        "states": list(STATES[kind]),
        "counts": counts,
        "total": len(rows),
        "modified_at": (
            datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(
                timespec="seconds"
            )
            if path.exists()
            else ""
        ),
        "items": rows,
    }


# --- Escrita -------------------------------------------------------------------------
def _write_lines(path: Path, lines: list[str]) -> None:
    runtime_config.backup(path)
    runtime_config.replace(path, "".join(lines))


def _validate(
    kind: str, fields: Mapping[str, str], previous: Mapping[str, str] | None
) -> dict[str, str]:
    if kind in _SPEC_KINDS:
        return _validate_spec(fields, previous)
    if kind == "sources":
        return _validate_source(fields, previous)
    return _VALIDATORS[kind](fields)


def _find(items: list[Item], item_id: str) -> Item:
    for item in items:
        if item.id == item_id:
            return item
    raise ConfigItemError(f"item não encontrado: {item_id}")


def _check_duplicates(
    kind: str, items: list[Item], fields: Mapping[str, str], skip: Item | None
) -> None:
    if kind == "logo_aliases":
        if any(
            other is not skip and _alias_id(other.fields) == _alias_id(fields)
            for other in items
        ):
            raise ConfigItemError("já existe um alias com esta imagem")
        return
    key = {"blocked_hosts": "host", "filters": "pattern"}.get(kind, "name")
    for other in items:
        if other is skip:
            continue
        if other.fields.get(key) == fields[key]:
            raise ConfigItemError(f"já existe um item com este valor: {fields[key]}")
        if kind == "sources" and other.fields.get("url") == fields["url"]:
            raise ConfigItemError(f"a fonte {other.id} já usa esta URL")


def _check_other_schedule(
    kind: str, config_dir: Path, fields: Mapping[str, str]
) -> None:
    """A mesma URL ativa nas duas listas de coleta sairia do daily em silêncio."""
    other = {"sources": "vod_sources", "vod_sources": "sources"}.get(kind)
    if not other:
        return
    for item in parse_items(other, _read_lines(_path(config_dir, other))):
        if item.state == "active" and item.fields["url"] == fields["url"]:
            raise ConfigItemError(
                f"a fonte {item.id} já usa esta URL em {FILES[other]}"
            )


def apply(
    kind: str,
    config_dir: Path,
    payload: Mapping[str, Any],
    *,
    data_dir: Path | None = None,
    actor: str = "ui",
    replayed: bool = False,
) -> dict[str, Any]:
    """``replayed``: outra máquina já validou e aplicou esta operação."""
    with runtime_config.locked(config_dir):
        result, _operation = _apply(
            kind,
            config_dir,
            payload,
            data_dir=data_dir,
            actor=actor,
            trusted=replayed,
        )
        return result


def apply_public(
    kind: str,
    config_dir: Path,
    payload: Mapping[str, Any],
    *,
    data_dir: Path,
    record: Callable[[Path, str, Mapping[str, Any]], object],
) -> dict[str, Any]:
    """Escrita da interface: a resposta sai sem credencial.

    ``record`` recebe a operação com os valores repostos, para a máquina dos
    jobs repeti-la. Roda ainda com a trava: fora dela, outra edição podia ser
    anotada antes desta, e a máquina dos jobs terminava com o valor antigo.
    """
    with runtime_config.locked(config_dir):
        result, operation = _apply(kind, config_dir, payload, data_dir=data_dir)
        record(data_dir, kind, operation)
    if result["item"] is not None:
        result = {**result, "item": public_item(kind, result["item"])}
    return result


def _fields_of(state: Mapping[str, Any]) -> dict[str, str]:
    """Só os campos do tipo num item gravado pela auditoria."""
    meta = {"id", "line", "state", "reason", "state_date", "auto"}
    return {key: str(value) for key, value in state.items() if key not in meta}


def _undo(
    kind: str, items: list[Item], data_dir: Path | None, item_id: str, op: str
) -> dict[str, Any]:
    """A operação que desfaz a última exclusão ou edição registrada do item.

    A busca para na primeira inclusão, exclusão ou edição do item: o que veio
    antes é de outra vida dele. ``op`` é o que a escrita devolveu, e garante que
    se desfaz aquela alteração, e não outra feita depois.
    """
    current = next((item for item in items if item.id == item_id), None)
    refused = ConfigItemError(f"nada a desfazer para este item: {item_id}")
    records = read_audit(data_dir, kind, limit=100_000) if data_dir else []
    for record in records:
        action, before, after = (record.get(k) for k in ("action", "before", "after"))
        ids = {record.get("id")} | {
            state.get("id") for state in (before, after) if isinstance(state, dict)
        }
        if item_id not in ids or action not in ("add", "update", "delete"):
            continue
        if action == "add" or not isinstance(before, dict):
            raise refused
        if op and record.get("op") != op:
            raise ConfigItemError("houve outra alteração neste item depois desta")
        fields = _fields_of(before)
        if action == "delete":
            if current is not None or record.get("id") != item_id:
                raise refused
            state = str(before.get("state", ""))
            reason = str(before.get("reason", "")) if state == "quarantine" else ""
            return {
                "action": "add",
                "fields": fields,
                "state": state,
                "reason": reason,
            }
        if current is None or not isinstance(after, dict) or after.get("id") != item_id:
            raise refused
        # O motivo de um host muda com o estado, que tem o próprio "Desfazer".
        free = {"note", "expires", "streams"}
        if any(
            str(after.get(key, "")) != value
            for key, value in current.fields.items()
            if key not in free
        ):
            raise ConfigItemError("o item mudou depois desta edição")
        return {"action": "update", "id": item_id, "fields": fields}
    raise refused


def _apply(
    kind: str,
    config_dir: Path,
    payload: Mapping[str, Any],
    *,
    data_dir: Path | None = None,
    actor: str = "ui",
    trusted: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Executa uma operação de item; devolve o resultado e a operação completa.

    ``payload["action"]``: ``add``, ``update``, ``state``, ``delete`` ou
    ``restore``, que desfaz a última exclusão ou edição do ``id``. ``trusted``
    aceita o texto livre que um item antigo já tinha nas colunas opcionais.
    """
    _check_kind(kind)
    action = str(payload.get("action", "")).strip()
    path = _path(config_dir, kind)
    lines = _read_lines(path)
    items = parse_items(kind, lines)
    revision = _revision(lines)
    if payload.get("revision", revision) != revision:
        raise ConfigItemError("revisão desatualizada, recarregue a lista")
    undoing = action == "restore"
    if undoing:
        payload = _undo(
            kind,
            items,
            data_dir,
            str(payload.get("id", "")),
            str(payload.get("op") or ""),
        )
        action = payload["action"]
    trusted = trusted or undoing
    raw_fields = payload.get("fields")
    fields_in: Mapping[str, Any] = raw_fields if isinstance(raw_fields, Mapping) else {}
    if fields_in and not trusted and kind != "filters":
        stored = (
            _find(items, str(payload.get("id", ""))).fields
            if action == "update"
            else {}
        )
        try:
            fields_in = {
                key: restore_field(value, stored.get(key))
                if isinstance(value, str)
                else value
                for key, value in fields_in.items()
            }
        except ValueError as exc:
            raise ConfigItemError(str(exc)) from exc
    operation = {
        key: payload[key]
        for key in ("action", "id", "state", "reason")
        if key in payload
    }
    if fields_in:
        operation["fields"] = dict(fields_in)
    reason = " ".join(str(payload.get("reason", "")).split()).replace("|", "/")
    state = str(payload.get("state", "")).strip()
    before: dict[str, Any] | None = None

    if action == "add":
        fields = _validate(kind, fields_in, fields_in if trusted else None)
        _check_duplicates(kind, items, fields, None)
        _check_other_schedule(kind, config_dir, fields)
        state = state or _DEFAULT_STATE[kind]
        if state not in STATES[kind]:
            raise ConfigItemError(f"estado inválido: {state}")
        if kind not in _NEW_LISTS and lines and not lines[-1].strip():
            lines.pop()
        newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
        if lines and not lines[-1].endswith(("\r", "\n")):
            lines[-1] += newline
        lines.append(_format(kind, fields, state, reason) + newline)
        item_id = (
            _alias_id(fields) if kind == "logo_aliases" else next(iter(fields.values()))
        )
    else:
        item = _find(items, str(payload.get("id", "")))
        before = item.to_json()
        item_id = item.id
        index = item.line - 1
        body = lines[index].rstrip("\r\n")
        ending = lines[index][len(body) :]
        if kind in _NEW_LISTS and (
            (action == "state" and state == item.state)
            or (
                action == "update"
                and all(item.fields.get(k, "") == str(v) for k, v in fields_in.items())
            )
        ):
            return {
                "ok": True,
                "kind": kind,
                "action": action,
                "id": item_id,
                "item": before,
                "revision": revision,
            }, operation
        if action == "delete":
            del lines[index]
        elif action == "update":
            merged = {**item.fields, **{k: str(v) for k, v in fields_in.items()}}
            # Algumas seeds antigas têm texto livre nas colunas opcionais.
            # Não force a correção delas ao editar outro campo.
            fields = _validate(kind, merged, merged if trusted else item.fields)
            _check_duplicates(kind, items, fields, item)
            if fields.get("url") != item.fields.get("url"):
                _check_other_schedule(kind, config_dir, fields)
            keep_reason = reason
            if not keep_reason and item.state == "quarantine":
                keep_reason = item.reason
            elif not keep_reason and item.reason.startswith("reativado: "):
                # Editar uma fonte ativa não apaga a nota de reativação.
                detail = item.reason.removeprefix("reativado: ")
                keep_reason = f"reativado: {item.state_date}: {detail}"
            if kind in _NEW_LISTS:
                lines[index] = _edit_columns(body, item, fields, kind) + ending
            else:
                lines[index] = _format(kind, fields, item.state, keep_reason) + ending
            item_id = (
                _alias_id(fields)
                if kind == "logo_aliases"
                else next(iter(fields.values()))
            )
        elif action == "state":
            if state not in STATES[kind]:
                raise ConfigItemError(f"estado inválido: {state}")
            if state == "active":
                _check_other_schedule(kind, config_dir, item.fields)
            if (
                kind == "sources"
                and state == "active"
                and item.state != "active"
                and not reason
            ):
                today = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
                reason = f"reativado: {today}: manual"
            elif kind == "sources" and state == "active" and reason:
                today = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
                # O "Desfazer" devolve o motivo lido, que já vem com o prefixo.
                detail = reason.removeprefix("reativado: ")
                reason = f"reativado: {today}: {detail}"
            fields = dict(item.fields)
            if kind == "blocked_hosts" and reason:
                fields["note"] = reason
            if kind in _NEW_LISTS and "quarantine" not in (state, item.state):
                lines[index] = (
                    "# " + body
                    if state == "disabled"
                    else body.lstrip().lstrip("#").lstrip()
                ) + ending
            else:
                lines[index] = _format(kind, fields, state, reason) + ending
        else:
            raise ConfigItemError(f"ação desconhecida: {action or '(vazia)'}")

    _write_lines(path, lines)
    after_items = parse_items(kind, lines)
    after = next((i.to_json() for i in after_items if i.id == item_id), None)
    op = secrets.token_hex(8)
    _audit(
        data_dir,
        {
            "kind": kind,
            "action": action,
            "id": item_id,
            "actor": actor,
            "before": before,
            "after": after,
            "op": op,
        },
    )
    return {
        "ok": True,
        "kind": kind,
        "action": action,
        "id": item_id,
        "op": op,
        "item": after,
        "revision": _revision(lines),
    }, operation
