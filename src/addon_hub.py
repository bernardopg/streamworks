"""Agregador de addons: o aparelho faz um pedido, o servidor consulta todos.

Cada addon habilitado é consultado em paralelo, com prazo próprio (5 s para
catálogo e ficha, 10 s para streams e legendas). A resposta é parcial quando
um addon falha ou estoura o prazo, e diz qual foi. Respostas boas ficam em
cache no disco pelo tempo que o addon pedir em ``Cache-Control``, limitado a
um teto por recurso.

As funções :func:`handle_get` e :func:`handle_post` traduzem as rotas
``/api/addons*`` do Control Room em chamadas daqui, sem depender do servidor
HTTP, para serem testadas direto.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from http import HTTPStatus
from typing import Any
from urllib.parse import unquote

import addon_contract
import addon_fetch
from addon_contract import AddonContractError
from addon_registry import Addon, AddonNotFound, AddonRegistry

CATALOG_TIMEOUT_SECONDS = 5.0
STREAM_TIMEOUT_SECONDS = 10.0
#: ``(padrão, teto)`` do cache em segundos, por recurso.
CACHE_TTL = {
    "catalog": (900, 3600),
    "meta": (3600, 86_400),
    "stream": (300, 3600),
    "subtitles": (3600, 86_400),
}
_TIMEOUTS = {
    "catalog": CATALOG_TIMEOUT_SECONDS,
    "meta": CATALOG_TIMEOUT_SECONDS,
    "stream": STREAM_TIMEOUT_SECONDS,
    "subtitles": STREAM_TIMEOUT_SECONDS,
}
_PARSERS: dict[str, Callable[[bytes], Any]] = {
    "catalog": addon_contract.parse_catalog,
    "meta": addon_contract.parse_meta,
    "stream": addon_contract.parse_streams,
    "subtitles": addon_contract.parse_subtitles,
}
_TORRENT_REASON = (
    "torrent precisa de um resolvedor (debrid ou motor), ainda indisponível"
)
_PRIVATE_REASON = "endereço de rede interna; libere o host no servidor para tocar"
_MAX_WORKERS = 8

Response = tuple[int, dict[str, Any]]


class AddonHub:
    def __init__(
        self,
        registry: AddonRegistry,
        *,
        fetch: Callable[..., tuple[bytes, int | None]] = addon_fetch.fetch,
        clock: Callable[[], float] = time.time,
        stream_guard: Callable[[str], bool] = addon_fetch.stream_url_allowed,
    ) -> None:
        self.registry = registry
        self._fetch = fetch
        self._clock = clock
        self._stream_guard = stream_guard
        self._pool: ThreadPoolExecutor | None = None
        self._pool_lock = threading.Lock()
        self._refreshing = threading.Lock()

    def close(self) -> None:
        with self._pool_lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=True)

    def _executor(self) -> ThreadPoolExecutor:
        with self._pool_lock:
            if self._pool is None:
                self._pool = ThreadPoolExecutor(
                    max_workers=_MAX_WORKERS, thread_name_prefix="addon"
                )
            return self._pool

    # -- cache em disco -------------------------------------------------------

    def _cache_path(self, addon: Addon, url: str):
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.registry.cache_dir(addon.key) / f"{digest}.json"

    def _cache_read(self, addon: Addon, url: str) -> tuple[bool, Any]:
        try:
            raw = self._cache_path(addon, url).read_text(encoding="utf-8")
            entry = json.loads(raw)
            if entry["expires"] > self._clock():
                return True, entry["payload"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return False, None

    def _cache_write(self, addon: Addon, url: str, payload: Any, ttl: int) -> None:
        path = self._cache_path(addon, url)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump({"expires": self._clock() + ttl, "payload": payload}, handle)
            os.replace(temporary, path)
        except OSError:
            return

    # -- uma consulta a um addon ----------------------------------------------

    def _query(
        self,
        addon: Addon,
        resource: str,
        content_type: str,
        content_id: str,
        extra: Mapping[str, str] | None = None,
    ) -> Any:
        url = addon_contract.resource_url(
            addon.url, resource, content_type, content_id, extra
        )
        hit, cached = self._cache_read(addon, url)
        if hit:
            return cached
        try:
            body, max_age = self._fetch(
                url,
                limit=addon_contract.RESPONSE_MAX_BYTES,
                timeout=_TIMEOUTS[resource],
            )
            payload = _PARSERS[resource](body)
        except addon_fetch.AddonFetchError as exc:
            self.registry.record_failure(addon.key, exc.category)
            raise
        except AddonContractError as exc:
            self.registry.record_failure(addon.key, "invalid")
            raise addon_fetch.AddonFetchError("invalid") from exc
        self.registry.record_success(addon.key)
        default, ceiling = CACHE_TTL[resource]
        ttl = default if max_age is None else min(max_age, ceiling)
        if ttl > 0:
            self._cache_write(addon, url, payload, ttl)
        return payload

    def _fan_out(
        self,
        addons: list[Addon],
        resource: str,
        content_type: str,
        content_id: str,
        extras: Mapping[str, Mapping[str, str]] | None = None,
    ) -> list[tuple[Addon, str, Any]]:
        """Consulta ``addons`` em paralelo; devolve ``(addon, status, dado)``."""
        now = self._clock()
        futures: dict[str, Future[Any]] = {}
        for addon in addons:
            if addon.circuit_open(now):
                continue
            futures[addon.key] = self._executor().submit(
                self._query,
                addon,
                resource,
                content_type,
                content_id,
                (extras or {}).get(addon.key),
            )
        if futures:
            wait(futures.values(), timeout=_TIMEOUTS[resource] + 1.0)
        results: list[tuple[Addon, str, Any]] = []
        for addon in addons:
            future = futures.get(addon.key)
            if future is None:
                results.append((addon, "circuit", None))
            elif not future.done():
                future.cancel()
                results.append((addon, "timeout", None))
            else:
                try:
                    results.append((addon, "ok", future.result()))
                except addon_fetch.AddonFetchError as exc:
                    results.append((addon, exc.category, None))
        return results

    @staticmethod
    def _report(addon: Addon, status: str, count: int) -> dict[str, Any]:
        return {
            "id": addon.key,
            "name": addon.manifest.get("name") or addon.key,
            "status": status,
            "message": "" if status == "ok" else addon_fetch.error_message(status),
            "count": count,
        }

    def _refresh_stale(self) -> None:
        """Relê em segundo plano manifestos com mais de 24 h."""
        stale = self.registry.stale()
        if not stale or not self._refreshing.acquire(blocking=False):
            return

        def run() -> None:
            try:
                for key in stale:
                    try:
                        self.registry.refresh(key)
                    except (AddonContractError, AddonNotFound):
                        self.registry.record_failure(key, "invalid")
            finally:
                self._refreshing.release()

        self._executor().submit(run)

    # -- API ------------------------------------------------------------------

    def installed(self) -> dict[str, Any]:
        self._refresh_stale()
        return {
            "ok": True,
            "addons": self.registry.public_list(),
            "limits": {"addons": addon_contract.MAX_ADDONS},
        }

    def catalogs(self) -> dict[str, Any]:
        """Fileiras que os addons habilitados oferecem, na ordem do usuário."""
        now = self._clock()
        rows: list[dict[str, Any]] = []
        for addon in self.registry.active():
            if addon.circuit_open(now):
                continue
            for catalog in addon.manifest.get("catalogs") or []:
                rows.append(
                    {
                        "addon": addon.key,
                        "addon_name": addon.manifest.get("name") or addon.key,
                        "type": catalog["type"],
                        "id": catalog["id"],
                        "name": catalog["name"],
                        "search": "search" in catalog["extra"],
                        "search_only": "search" in catalog["required"],
                        "genres": catalog["genres"],
                        "paged": "skip" in catalog["extra"],
                    }
                )
        return {"ok": True, "catalogs": rows}

    def _declared_catalog(
        self, addon: Addon, content_type: str, catalog_id: str
    ) -> dict[str, Any]:
        for catalog in addon.manifest.get("catalogs") or []:
            if catalog["type"] == content_type and catalog["id"] == catalog_id:
                return catalog
        raise AddonNotFound(catalog_id)

    def catalog(
        self,
        addon_key: str,
        content_type: str,
        catalog_id: str,
        *,
        search: str = "",
        genre: str = "",
        skip: int = 0,
    ) -> dict[str, Any]:
        addon = self.registry.get(addon_key)
        if not addon.enabled or addon.hidden_adult():
            raise AddonNotFound(addon_key)
        declared = self._declared_catalog(addon, content_type, catalog_id)
        extra: dict[str, str] = {}
        if search and "search" in declared["extra"]:
            extra["search"] = search[:200]
        if genre and "genre" in declared["extra"]:
            extra["genre"] = genre[:60]
        if skip > 0 and "skip" in declared["extra"]:
            extra["skip"] = str(skip)
        if "search" in declared["required"] and "search" not in extra:
            raise AddonContractError("este catálogo só responde a uma busca")
        ((_addon, status, items),) = self._fan_out(
            [addon], "catalog", content_type, catalog_id, {addon.key: extra}
        )
        if status != "ok":
            return {
                "ok": False,
                "error": addon_fetch.error_message(status),
                "addon": self._report(addon, status, 0),
                "items": [],
            }
        for item in items:
            item["addon"] = addon.key
        return {
            "ok": True,
            "addon": self._report(addon, "ok", len(items)),
            "items": items,
            "has_more": bool(items) and "skip" in declared["extra"],
            "next_skip": skip + len(items),
        }

    def search(self, query: str) -> dict[str, Any]:
        """Busca em todo catálogo que declara ``search``."""
        text = addon_contract.clean_text(query, 200)
        if len(text) < 2:
            raise AddonContractError("busca curta demais")
        now = self._clock()
        jobs: list[tuple[Addon, dict[str, Any], Future[Any]]] = []
        for addon in self.registry.active():
            if addon.circuit_open(now):
                continue
            for catalog in addon.manifest.get("catalogs") or []:
                if "search" not in catalog["extra"]:
                    continue
                future = self._executor().submit(
                    self._query,
                    addon,
                    "catalog",
                    catalog["type"],
                    catalog["id"],
                    {"search": text},
                )
                jobs.append((addon, catalog, future))
        if jobs:
            wait([job[2] for job in jobs], timeout=CATALOG_TIMEOUT_SECONDS + 1.0)
        rows: list[dict[str, Any]] = []
        for addon, catalog, future in jobs:
            if not future.done():
                future.cancel()
                continue
            try:
                items = future.result()
            except addon_fetch.AddonFetchError:
                continue
            if not items:
                continue
            for item in items:
                item["addon"] = addon.key
            rows.append(
                {
                    "addon": addon.key,
                    "addon_name": addon.manifest.get("name") or addon.key,
                    "type": catalog["type"],
                    "id": catalog["id"],
                    "name": catalog["name"],
                    "items": items[:60],
                }
            )
        return {"ok": True, "query": text, "rows": rows}

    def _supporting(
        self, resource: str, content_type: str, content_id: str
    ) -> list[Addon]:
        if content_type not in addon_contract.TYPES:
            raise AddonContractError("tipo de conteúdo desconhecido")
        if not addon_contract.valid_content_id(content_id):
            raise AddonContractError("id de conteúdo inválido")
        return [
            addon
            for addon in self.registry.active()
            if addon_contract.supports(
                addon.manifest, resource, content_type, content_id
            )
        ]

    def meta(self, content_type: str, content_id: str) -> dict[str, Any]:
        """Ficha: o primeiro addon, na ordem do usuário, que tiver uma."""
        addons = self._supporting("meta", content_type, content_id)
        reports: list[dict[str, Any]] = []
        found: dict[str, Any] | None = None
        for addon, status, meta in self._fan_out(
            addons, "meta", content_type, content_id
        ):
            reports.append(self._report(addon, status, 1 if meta else 0))
            if found is None and status == "ok" and meta:
                found = {**meta, "addon": addon.key}
        return {"ok": found is not None, "meta": found, "addons": reports}

    def streams(self, content_type: str, content_id: str) -> dict[str, Any]:
        addons = self._supporting("stream", content_type, content_id)
        reports: list[dict[str, Any]] = []
        streams: list[dict[str, Any]] = []
        guarded: dict[str, bool] = {}

        def reachable(url: str) -> bool:
            # Uma checagem (e um DNS) por host, não por stream.
            origin = "/".join(url.split("/", 3)[:3])
            if origin not in guarded:
                guarded[origin] = self._stream_guard(url)
            return guarded[origin]

        for addon, status, found in self._fan_out(
            addons, "stream", content_type, content_id
        ):
            reports.append(self._report(addon, status, len(found or [])))
            for stream in found or []:
                if len(streams) >= addon_contract.MAX_STREAMS:
                    break
                reason = _TORRENT_REASON if stream["kind"] == "infoHash" else ""
                playable = stream["kind"] == "url"
                if playable and not reachable(stream["url"]):
                    playable, reason = False, _PRIVATE_REASON
                streams.append(
                    {
                        **stream,
                        "addon": addon.key,
                        "addon_name": addon.manifest.get("name") or addon.key,
                        "playable": playable,
                        "reason": reason,
                    }
                )
        return {"ok": True, "streams": streams, "addons": reports}

    def subtitles(self, content_type: str, content_id: str) -> dict[str, Any]:
        addons = self._supporting("subtitles", content_type, content_id)
        reports: list[dict[str, Any]] = []
        subtitles: list[dict[str, Any]] = []
        seen: set[str] = set()
        for addon, status, found in self._fan_out(
            addons, "subtitles", content_type, content_id
        ):
            reports.append(self._report(addon, status, len(found or [])))
            for subtitle in found or []:
                if subtitle["url"] in seen or len(subtitles) >= 200:
                    continue
                seen.add(subtitle["url"])
                subtitles.append({**subtitle, "addon": addon.key})
        return {"ok": True, "subtitles": subtitles, "addons": reports}


def playable_urls(payload: Mapping[str, Any]) -> list[str]:
    """URLs que a resposta de streams liberou para a sonda e o proxy."""
    streams = payload.get("streams")
    return [
        stream["url"]
        for stream in (streams if isinstance(streams, list) else [])
        if stream.get("playable") and stream.get("kind") == "url"
    ]


def _first(query: Mapping[str, list[str]], name: str) -> str:
    values = query.get(name) or [""]
    return values[0].strip()


def _error(status: int, message: str) -> Response:
    return status, {"ok": False, "error": message}


def handle_get(hub: AddonHub, path: str, query: Mapping[str, list[str]]) -> Response:
    """Rotas de leitura ``/api/addons*``."""
    parts = [unquote(part) for part in path.strip("/").split("/")[2:]]
    try:
        if not parts:
            return HTTPStatus.OK, hub.installed()
        if parts == ["catalogs"]:
            return HTTPStatus.OK, hub.catalogs()
        if parts == ["search"]:
            return HTTPStatus.OK, hub.search(_first(query, "q"))
        if len(parts) == 4 and parts[0] == "catalog":
            try:
                skip = max(0, int(_first(query, "skip") or 0))
            except ValueError:
                skip = 0
            return HTTPStatus.OK, hub.catalog(
                parts[1],
                parts[2],
                parts[3],
                search=_first(query, "q"),
                genre=_first(query, "genre"),
                skip=skip,
            )
        if len(parts) == 3 and parts[0] in {"meta", "streams", "subtitles"}:
            method = getattr(hub, parts[0])
            return HTTPStatus.OK, method(parts[1], parts[2])
    except AddonNotFound:
        return _error(HTTPStatus.NOT_FOUND, "addon ou catálogo não encontrado")
    except AddonContractError as exc:
        return _error(HTTPStatus.BAD_REQUEST, str(exc))
    return _error(HTTPStatus.NOT_FOUND, "rota de addons desconhecida")


#: Rotas de escrita; todas exigem o token de controle no Control Room.
POST_PATHS = (
    "/api/addons",
    "/api/addons/update",
    "/api/addons/remove",
    "/api/addons/refresh",
)


def handle_post(hub: AddonHub, path: str, payload: object) -> Response:
    """Rotas de escrita ``/api/addons*`` (instalar, alterar, remover)."""
    if not isinstance(payload, dict):
        return _error(HTTPStatus.BAD_REQUEST, "corpo inválido")
    registry = hub.registry
    try:
        if path == "/api/addons":
            return HTTPStatus.OK, {
                "ok": True,
                "addon": registry.install(payload.get("url")),
            }
        key = payload.get("id")
        if not isinstance(key, str) or not key:
            return _error(HTTPStatus.BAD_REQUEST, "informe o id do addon")
        if path == "/api/addons/update":
            changes: dict[str, Any] = {}
            for name in ("enabled", "adult_allowed"):
                if isinstance(payload.get(name), bool):
                    changes[name] = payload[name]
            position = payload.get("position")
            if isinstance(position, int) and not isinstance(position, bool):
                changes["position"] = position
            if not changes:
                return _error(HTTPStatus.BAD_REQUEST, "nada para alterar")
            return HTTPStatus.OK, {"ok": True, "addon": registry.update(key, **changes)}
        if path == "/api/addons/remove":
            registry.remove(key)
            return HTTPStatus.OK, {"ok": True, "id": key}
        if path == "/api/addons/refresh":
            return HTTPStatus.OK, {"ok": True, "addon": registry.refresh(key)}
    except AddonNotFound:
        return _error(HTTPStatus.NOT_FOUND, "addon não instalado")
    except AddonContractError as exc:
        return _error(HTTPStatus.BAD_REQUEST, str(exc))
    return _error(HTTPStatus.NOT_FOUND, "rota de addons desconhecida")
