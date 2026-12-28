"""Exportar e importar a biblioteca em JSON versionado (ADD-11).

O arquivo leva favoritos, progresso e a lista de addons, sem segredo:

- favorito e progresso saem sem URL de stream, cabeçalho nem nome da fonte: a
  URL de lista leva usuário e senha no caminho, e não há como reconhecer todas.
  Quem importa reencontra o canal pela chave do grupo;
- a URL de um addon só sai quando é a raiz do servidor. No protocolo, a
  configuração (às vezes com token) é um pedaço do caminho. Nos outros casos
  vai o nome, e a pessoa cola a URL de novo.

Importar nunca apaga: favorito que já existe fica como está, e o progresso
passa pela mesma mesclagem dos aparelhos. O arquivo não é confiável: só entram
os campos conhecidos. Os addons não são instalados aqui; a tela mostra a lista
e instala cada um pela rota comum, que confere a URL e o manifesto.
"""

from __future__ import annotations

import re
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import addon_contract
import hub_preferences
import watch_progress
from addon_registry import AddonRegistry

FORMAT = "streamworks-library"
VERSION = 1
EXPORT_PATH = "/api/library/export"
IMPORT_PATH = "/api/library/import"
MAX_BODY_BYTES = 2 * 1024 * 1024

_CHANNEL_TEXT = {"title": 200, "group": 100, "genre": 60, "tvg_id": 200}
_QUALITIES = {"SD", "HD", "FHD", "4K"}
#: Rótulo de host comprido demais para ser nome: costuma ser id ou token.
_OPAQUE_LABEL_RE = re.compile(r"(?=[^.]*\d)[a-z0-9-]{20,}", re.IGNORECASE)


class TransferError(ValueError):
    """Arquivo recusado; a mensagem vai para a resposta HTTP."""


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str) or "://" in value:
        return ""
    return "".join(char for char in value if char.isprintable())[:limit]


def shareable_url(value: object) -> str:
    """URL de addon que não carrega configuração, ou vazio."""
    if not isinstance(value, str) or len(value) > 300:
        return ""
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        _ = parsed.port
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not host or "@" in parsed.netloc:
        return ""
    if (
        parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/", "/manifest.json"}
    ):
        return ""
    if any(_OPAQUE_LABEL_RE.fullmatch(label) for label in host.split(".")):
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/manifest.json"


def _favorite(entry: object) -> dict[str, Any] | None:
    """Favorito sem URL nem credencial, só com os campos conhecidos."""
    if not isinstance(entry, Mapping) or not isinstance(entry.get("channel"), Mapping):
        return None
    channel = entry["channel"]
    key = watch_progress.safe_id(entry.get("key"))
    channel_id = watch_progress.safe_id(channel.get("id")) or key
    if not key:
        return None
    added = entry.get("addedAt")
    catalog = channel.get("catalog")
    kind = catalog.get("kind") if isinstance(catalog, Mapping) else None
    quality = channel.get("quality")
    return {
        "key": key,
        "addedAt": int(added)
        if isinstance(added, (int, float)) and 0 <= added < 1e15
        else 0,
        "channel": {
            "id": channel_id,
            **{
                name: _text(channel.get(name), limit)
                for name, limit in _CHANNEL_TEXT.items()
            },
            "url": "",
            "logo": watch_progress.safe_logo(channel.get("logo")),
            "source": "",
            "quality": quality
            if isinstance(quality, str) and quality in _QUALITIES
            else "HD",
            **({"catalog": {"kind": kind}} if kind in watch_progress.KINDS else {}),
        },
    }


def _addons(registry: AddonRegistry) -> list[dict[str, Any]]:
    found = []
    for addon in registry.all():
        url = shareable_url(addon.url)
        found.append(
            {
                "id": _text(addon.key, 200),
                "name": _text(addon.manifest.get("name"), 200) or "Addon",
                "enabled": addon.enabled,
                **({"url": url} if url else {"needs_url": True}),
            }
        )
    return found


def export(data_dir: Path, registry: AddonRegistry) -> dict[str, Any]:
    document = hub_preferences.load(data_dir)
    favorites = [_favorite(entry) for entry in document["favorites"]]
    return {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": int(time.time() * 1000),
        "favorites": [entry for entry in favorites if entry],
        "progress": {
            key: record
            for key, record in document["progress"].items()
            if not record.get("deleted")
        },
        "addons": _addons(registry),
    }


def _validate(raw: object) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or raw.get("format") != FORMAT:
        raise TransferError("este arquivo não é uma exportação do StreamWorks")
    version = raw.get("version")
    if type(version) is not int or version < 1:
        raise TransferError("versão do arquivo inválida")
    if version > VERSION:
        raise TransferError(
            "arquivo de uma versão mais nova do StreamWorks: atualize o servidor"
        )
    favorites = raw.get("favorites", [])
    progress = raw.get("progress", {})
    addons = raw.get("addons", [])
    if (
        not isinstance(favorites, list)
        or not isinstance(progress, Mapping)
        or not isinstance(addons, list)
    ):
        raise TransferError("arquivo de exportação danificado")
    if (
        len(favorites) > hub_preferences.COLLECTION_LIMITS["favorites"]
        or len(progress) > watch_progress.MAX_TITLES
        or len(addons) > addon_contract.MAX_ADDONS
    ):
        raise TransferError("o arquivo tem itens demais")
    return {
        "favorites": [entry for entry in map(_favorite, favorites) if entry],
        "progress": {
            key: record
            for key, record in watch_progress.clean(progress).items()
            # Importar não apaga: uma lápide no arquivo não vale.
            if not record.get("deleted")
        },
        "addons": addons,
        "total": len(favorites) + len(progress),
    }


def _addon_plan(addons: list[Any], installed: set[str]) -> list[dict[str, Any]]:
    plan = []
    for entry in addons:
        if not isinstance(entry, Mapping):
            continue
        key = _text(entry.get("id"), 200)
        url = shareable_url(entry.get("url"))
        plan.append(
            {
                "id": key,
                "name": _text(entry.get("name"), 200) or "Addon",
                "url": url,
                "state": "installed"
                if key in installed
                else ("new" if url else "needs_url"),
            }
        )
    return plan


def import_document(
    data_dir: Path, registry: AddonRegistry, raw: object, *, apply: bool
) -> dict[str, Any]:
    """Resumo do que muda; com ``apply``, mescla favoritos e progresso."""
    document = _validate(raw)
    current = hub_preferences.load(data_dir)
    keys = {
        entry.get("key") for entry in current["favorites"] if isinstance(entry, Mapping)
    }
    fresh: dict[str, dict[str, Any]] = {}
    for entry in document["favorites"]:
        if entry["key"] not in keys:
            fresh.setdefault(entry["key"], entry)
    room = hub_preferences.COLLECTION_LIMITS["favorites"] - len(current["favorites"])
    added = list(fresh.values())[: max(0, room)]

    known = current["progress"]
    arrived = document["progress"]
    merged = watch_progress.receive(known, arrived, int(time.time() * 1000))
    new = sum(key not in known for key in arrived)
    updated = sum(key in known and merged[key] != known[key] for key in arrived)
    if apply:
        hub_preferences.add_favorites(data_dir, added)
        hub_preferences.merge_progress(data_dir, arrived)
    valid = len(document["favorites"]) + len(arrived)
    return {
        "applied": apply,
        "favorites": {
            "new": len(added),
            "existing": len(document["favorites"]) - len(fresh),
            "over_limit": len(fresh) - len(added),
        },
        "progress": {
            "new": new,
            "updated": updated,
            "unchanged": len(arrived) - new - updated,
        },
        "ignored": document["total"] - valid,
        "addons": _addon_plan(
            document["addons"], {addon.key for addon in registry.all()}
        ),
    }
