"""Exportar e importar a biblioteca em JSON versionado (ADD-11).

O arquivo leva favoritos, progresso e a lista de addons, sem segredo:

- favorito e progresso saem sem URL de stream, cabeçalho nem nome da fonte: a
  URL de lista leva usuário e senha no caminho, e não há como reconhecer todas.
  Quem importa reencontra o canal no catálogo pela chave do grupo;
- a capa só sai quando é de um serviço público conhecido: a de painel de lista
  leva credencial no caminho, como o stream;
- a URL de um addon só sai quando é a raiz do servidor. No protocolo, a
  configuração (às vezes com token) é um pedaço do caminho. Nos outros casos
  vai o nome, e a pessoa cola a URL de novo.

Importar nunca apaga: favorito que já existe fica como está, e no progresso só
entra o que couber no espaço que sobra. Favorito cujo canal não está no catálogo
fica em espera no servidor, fora da lista que os aparelhos leem. O arquivo não é confiável: só entram
os campos conhecidos. Os addons não são instalados aqui; a tela mostra a lista
e instala cada um pela rota comum, que confere a URL e o manifesto.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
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
#: Lista e espera cheias (1 MiB cada), progresso e addons, com folga.
MAX_BODY_BYTES = 4 * 1024 * 1024

_CHANNEL_TEXT = {"title": 200, "group": 100, "genre": 60, "tvg_id": 200}
_QUALITIES = {"SD", "HD", "FHD", "4K"}
#: Rótulo de host comprido demais para ser nome: costuma ser id ou token.
_OPAQUE_LABEL_RE = re.compile(r"(?=[^.]*\d)[a-z0-9-]{20,}", re.IGNORECASE)
#: Capas públicas, sem credencial no caminho.
_PUBLIC_IMAGES = {
    "image.tmdb.org",
    "images.metahub.space",
    "live.metahub.space",
    "episodes.metahub.space",
    "artworks.thetvdb.com",
    "m.media-amazon.com",
}
_EDITION_RE = re.compile(r"^(.+)@([A-Z]{2,5})$")

#: ``chaves -> grupos do catálogo`` e ``id -> filme ou episódio``.
Groups = Callable[[list[str]], Mapping[str, Mapping[str, Any]]]
VodItem = Callable[[str], Mapping[str, Any] | None]


class TransferError(ValueError):
    """Arquivo recusado; a mensagem vai para a resposta HTTP."""


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str) or "://" in value:
        return ""
    return "".join(char for char in value if char.isprintable())[:limit]


def public_cover(value: object) -> str:
    """Capa de serviço público conhecido, ou vazio."""
    logo = watch_progress.safe_logo(value)
    if not logo.startswith("https://"):
        return ""
    return logo if (urlsplit(logo).hostname or "").lower() in _PUBLIC_IMAGES else ""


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
    country = channel.get("country")
    raw_ids = channel.get("source_ids")
    ids = [
        found
        for found in map(
            watch_progress.safe_id, raw_ids if isinstance(raw_ids, list) else []
        )
        if found
    ][:6]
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
            "logo": public_cover(channel.get("logo")),
            "source": "",
            "quality": quality
            if isinstance(quality, str) and quality in _QUALITIES
            else "HD",
            # Sem a edição, "ESPN" dos Estados Unidos voltaria como a do Brasil.
            **({"country": _text(country, 5)} if isinstance(country, str) else {}),
            **({"source_ids": ids} if ids else {}),
            **({"catalog": {"kind": kind}} if kind in watch_progress.KINDS else {}),
        },
    }


def _progress(records: watch_progress.Progress) -> watch_progress.Progress:
    """Registros sem lápide e só com capa pública."""
    return {
        key: {
            name: value
            for name, value in record.items()
            if name != "logo" or public_cover(value)
        }
        for key, record in records.items()
        if not record.get("deleted")
    }


def _group_channel(entry: Mapping[str, Any], groups: Groups) -> dict[str, Any] | None:
    """Canal de agora do favorito, sem trocar a edição dele por outra.

    A mesma regra de ``resolveFavorite`` no Hub: a chave exata, a sem sufixo e a
    do país salvo, desde que o país do card seja o do favorito.
    """
    key = entry["key"]
    channel = entry["channel"]
    edition = _EDITION_RE.match(key)
    country = channel.get("country")
    saved = country.upper() if isinstance(country, str) else None
    if edition:
        keys = [key, edition[1]]
        wanted: str | None = "" if edition[2] == "ZZ" else edition[2]
    else:
        keys = [key, *([f"{key}@{saved or 'ZZ'}"] if saved not in {None, "BR"} else [])]
        wanted = saved
    found = groups(keys)
    for name in keys:
        group = found.get(name)
        if not group:
            continue
        if wanted is not None and str(group.get("country") or "").upper() != wanted:
            continue
        for option in (group.get("primary"), *(group.get("variants") or [])):
            if isinstance(option, Mapping) and option.get("url"):
                return {k: v for k, v in option.items() if k != "group_raw"}
    return None


def _vod_channel(entry: Mapping[str, Any], vod_item: VodItem) -> dict[str, Any] | None:
    channel = entry["channel"]
    for name in dict.fromkeys(
        (entry["key"], channel["id"], *channel.get("source_ids", []))
    ):
        item = vod_item(name) if name.startswith("vod_") else None
        if item and item.get("url"):
            return {
                **channel,
                "title": channel["title"] or str(item.get("title") or ""),
                "url": item["url"],
                "logo": channel["logo"] or str(item.get("logo") or ""),
                "source": str(item.get("source") or ""),
                **({"headers": item["headers"]} if item.get("headers") else {}),
            }
    return None


def resolve(
    entries: list[dict[str, Any]], groups: Groups, vod_item: VodItem
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(com o canal de agora, sem canal no catálogo)``. Nunca inventa URL."""
    found, missing = [], []
    for entry in entries:
        channel = (
            _vod_channel(entry, vod_item)
            if entry["key"].startswith("vod_")
            else _group_channel(entry, groups)
        )
        if channel is None:
            missing.append(entry)
        else:
            found.append({**entry, "channel": channel})
    return found, missing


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
    favorites = [entry for entry in map(_favorite, document["favorites"]) if entry]
    listed = {entry["key"] for entry in favorites}
    # O favorito em espera também é da pessoa: sem ele, a cópia o perderia. Vai à
    # parte, porque a lista cheia mais a espera passam do limite de uma lista.
    waiting = [
        entry
        for entry in map(_favorite, hub_preferences.parked(data_dir))
        if entry and entry["key"] not in listed
    ]
    return {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": int(time.time() * 1000),
        "favorites": favorites,
        "waiting": waiting,
        "progress": _progress(document["progress"]),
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
    waiting = raw.get("waiting", [])
    progress = raw.get("progress", {})
    addons = raw.get("addons", [])
    if (
        not isinstance(favorites, list)
        or not isinstance(waiting, list)
        or not isinstance(progress, Mapping)
        or not isinstance(addons, list)
    ):
        raise TransferError("arquivo de exportação danificado")
    if (
        max(len(favorites), len(waiting))
        > hub_preferences.COLLECTION_LIMITS["favorites"]
        or len(progress) > watch_progress.MAX_TITLES
        or len(addons) > addon_contract.MAX_ADDONS
    ):
        raise TransferError("o arquivo tem itens demais")
    return {
        # Os da lista primeiro: se faltar vaga, quem espera são os que já esperavam.
        "favorites": [e for e in map(_favorite, [*favorites, *waiting]) if e],
        # Importar não apaga: uma lápide no arquivo não vale.
        "progress": _progress(watch_progress.clean(progress)),
        "addons": addons,
        "total": len(favorites) + len(waiting) + len(progress),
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


def _channels(
    entries: list[dict[str, Any]], groups: Groups, vod_item: VodItem
) -> dict[str, Any]:
    found, _ = resolve(entries, groups, vod_item)
    return {entry["key"]: entry["channel"] for entry in found}


def import_document(
    data_dir: Path,
    registry: AddonRegistry,
    raw: object,
    *,
    apply: bool,
    groups: Groups,
    vod_item: VodItem,
) -> dict[str, Any]:
    """Resumo do que muda; com ``apply``, mescla favoritos e progresso."""
    document = _validate(raw)
    unique = {entry["key"]: entry for entry in reversed(document["favorites"])}
    entries = list(reversed(unique.values()))
    summary = hub_preferences.import_library(
        data_dir,
        entries,
        _channels(entries, groups, vod_item),
        document["progress"],
        apply=apply,
    )
    # A mesma chave duas vezes no arquivo: a segunda já está na lista.
    summary["favorites"]["existing"] += len(document["favorites"]) - len(entries)
    valid = len(document["favorites"]) + len(document["progress"])
    return {
        "applied": apply,
        **summary,
        "ignored": document["total"] - valid,
        "addons": _addon_plan(
            document["addons"], {addon.key for addon in registry.all()}
        ),
    }


def release(data_dir: Path, groups: Groups, vod_item: VodItem) -> None:
    """Confere se o canal de algum favorito em espera voltou ao catálogo."""
    entries = [
        entry for entry in map(_favorite, hub_preferences.parked(data_dir)) if entry
    ]
    # Mesmo sem canal novo: tira da espera o que uma interrupção deixou nos dois.
    hub_preferences.release_parked(data_dir, _channels(entries, groups, vod_item))
