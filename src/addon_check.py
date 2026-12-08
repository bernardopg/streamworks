"""Verificador de addons: o que o StreamWorks aceita e o que ele ignora.

Para quem escreve um addon ou quer saber por que um addon instalado não
mostra o que devia. Busca o manifesto e uma amostra de cada recurso com as
mesmas regras da instalação (``addon_fetch`` e ``addon_contract``) e compara
o que o addon mandou com o que sobra depois da leitura.

Uso: ``python src/addon_registry.py check <url>`` ou ``streamworks addons
check <url>``. Nada é gravado: o addon não é instalado.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import addon_contract
import addon_fetch
from addon_contract import AddonContractError

Fetcher = Callable[..., tuple[bytes, int | None]]
_TIMEOUT_SECONDS = 12.0
_MAX_CATALOGS = 3


def _raw_object(body: bytes) -> dict[str, Any]:
    try:
        loaded = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _count(value: object) -> int:
    return len(value) if isinstance(value, list) else 0


def _manifest_notes(raw: dict[str, Any], parsed: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    declared = [
        item if isinstance(item, str) else str(item.get("name", "?"))
        for item in raw.get("resources") or []
        if isinstance(item, (str, dict))
    ]
    ignored = [name for name in declared if name not in addon_contract.RESOURCES]
    if ignored:
        notes.append(f"recursos ignorados: {', '.join(sorted(set(ignored)))}")
    raw_types = [item for item in raw.get("types") or [] if isinstance(item, str)]
    unknown = [item for item in raw_types if item not in addon_contract.TYPES]
    if unknown:
        notes.append(f"tipos ignorados: {', '.join(sorted(set(unknown)))}")
    dropped = _count(raw.get("catalogs")) - len(parsed["catalogs"])
    if dropped > 0:
        notes.append(
            f"{dropped} catálogo(s) ignorado(s): tipo desconhecido ou parâmetro "
            "obrigatório que o app não preenche"
        )
    if raw.get("logo") and not parsed["logo"]:
        notes.append("logo ignorado: só https")
    if parsed["adult"]:
        notes.append("marcado como adulto: fica oculto até o dono liberar")
    if parsed["p2p"]:
        notes.append("declara P2P: torrents não tocam sem um resolvedor")
    if parsed["configuration_required"]:
        notes.append("exige configuração: instale a URL que o site do addon gera")
    return notes


def check_addon(url: object, *, fetch: Fetcher = addon_fetch.fetch) -> dict[str, Any]:
    """Relatório do addon em ``url``; ``ok`` é falso quando ele não instalaria."""
    report: dict[str, Any] = {"ok": False, "notes": [], "checks": []}
    try:
        base = addon_contract.normalize_base_url(url)
        body, _age = fetch(
            addon_contract.manifest_url(base),
            limit=addon_contract.MANIFEST_MAX_BYTES,
            timeout=_TIMEOUT_SECONDS,
        )
        manifest = addon_contract.parse_manifest(body)
    except AddonContractError as exc:
        report["error"] = str(exc)
        return report
    except addon_fetch.AddonFetchError as exc:
        report["error"] = addon_fetch.error_message(exc.category)
        return report
    report.update(
        ok=True,
        id=manifest["id"],
        name=manifest["name"],
        version=manifest["version"],
        resources=[item["name"] for item in manifest["resources"]],
        types=manifest["types"],
        catalogs=len(manifest["catalogs"]),
        notes=_manifest_notes(_raw_object(body), manifest),
    )

    def sample(
        resource: str, content_type: str, content_id: str, list_key: str
    ) -> tuple[Any, dict[str, Any]]:
        """Busca um recurso e diz quantos itens o addon mandou e quantos valem."""
        entry: dict[str, Any] = {
            "resource": resource,
            "target": f"{content_type}/{content_id}",
        }
        try:
            raw, _max_age = fetch(
                addon_contract.resource_url(base, resource, content_type, content_id),
                limit=addon_contract.RESPONSE_MAX_BYTES,
                timeout=_TIMEOUT_SECONDS,
            )
            parser: Callable[[bytes], Any] = {
                "catalog": addon_contract.parse_catalog,
                "meta": addon_contract.parse_meta,
                "stream": addon_contract.parse_streams,
                "subtitles": addon_contract.parse_subtitles,
            }[resource]
            parsed: Any = parser(raw)
        except addon_fetch.AddonFetchError as exc:
            entry.update(
                status="falhou", detail=addon_fetch.error_message(exc.category)
            )
            return None, entry
        except AddonContractError as exc:
            entry.update(status="falhou", detail=str(exc))
            return None, entry
        if resource == "meta":
            entry.update(
                status="ok" if parsed else "vazio",
                detail=f"{len(parsed['videos'])} episódio(s)"
                if parsed
                else "sem ficha",
            )
            return parsed, entry
        sent = _count(_raw_object(raw).get(list_key))
        entry.update(
            status="ok" if parsed else "vazio",
            sent=sent,
            accepted=len(parsed),
            detail=(
                f"{len(parsed)} de {sent} item(ns) aceito(s)"
                if sent != len(parsed)
                else f"{len(parsed)} item(ns)"
            ),
        )
        return parsed, entry

    first: dict[str, Any] | None = None
    browsable = [item for item in manifest["catalogs"] if not item["required"]]
    for catalog in browsable[:_MAX_CATALOGS]:
        items, entry = sample("catalog", catalog["type"], catalog["id"], "metas")
        report["checks"].append(entry)
        if items and first is None:
            first = items[0]
    if manifest["catalogs"] and not browsable:
        report["notes"].append("todos os catálogos pedem busca: nenhuma fileira")
    if first is None:
        report["notes"].append(
            "sem título de amostra: ficha, streams e legendas não foram testados"
        )
        return report
    for resource, list_key in (
        ("meta", ""),
        ("stream", "streams"),
        ("subtitles", "subtitles"),
    ):
        if not addon_contract.supports(manifest, resource, first["type"], first["id"]):
            continue
        parsed, entry = sample(resource, first["type"], first["id"], list_key)
        if resource == "stream" and parsed:
            kinds: dict[str, int] = {}
            for stream in parsed:
                kinds[stream["kind"]] = kinds.get(stream["kind"], 0) + 1
            entry["kinds"] = kinds
            if not kinds.get("url"):
                report["notes"].append(
                    "nenhum stream toca no app: só torrent ou link externo"
                )
        report["checks"].append(entry)
    return report
