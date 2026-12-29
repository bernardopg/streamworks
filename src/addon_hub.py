"""Agregador de addons: o aparelho faz um pedido, o servidor consulta todos.

Cada addon habilitado é consultado em paralelo, com prazo próprio (8 s para
catálogo e ficha, 12 s para streams e legendas). A resposta é parcial quando
um addon falha ou estoura o prazo, e diz qual foi; o catálogo atrasado termina
em segundo plano (:mod:`addon_late`). Respostas boas ficam em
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
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from http import HTTPStatus
from typing import Any
from urllib.parse import quote, unquote

import addon_acestream
import addon_contract
import addon_debrid
import addon_fetch
import addon_late
import addon_resolvers
import addon_torrent
import cinema_sections
from addon_contract import AddonContractError
from addon_registry import Addon, AddonNeedsConfiguration, AddonNotFound, AddonRegistry

# O prazo inclui o DNS. Com 5 s, a primeira consulta a um host novo num
# resolvedor frio (unbound do homelab) estourava sozinha.
CATALOG_TIMEOUT_SECONDS = 8.0
STREAM_TIMEOUT_SECONDS = 12.0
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
#: Aplicativo que ainda não chama ``/api/addons/resolve`` mostra este texto.
_DEBRID_REASON = "toca pela sua conta debrid; atualize o aplicativo para usar"
_UNCACHED_REASON = "fora do cache do debrid, e o motor de torrent está desligado"
_PRIVATE_REASON = "endereço de rede interna; libere o host no servidor para tocar"
_DRM_REASON = "protegido por DRM ({drm}): não há servidor de licença"
#: Como as fontes do próprio catálogo aparecem na lista de streams.
LOCAL_KEY = "streamworks"
LOCAL_NAME = "StreamWorks"
#: ``(tipo, ids do título) -> streams`` no formato do protocolo.
LocalStreams = Callable[[str, tuple[str, ...]], list[dict[str, Any]]]
#: ``(tipo, ids) -> ids`` dos títulos que o catálogo da casa tem.
LocalTitles = Callable[[str, list[str]], set[str]]
#: Oito no prazo normal, como sempre, mais os que podem seguir em segundo plano.
_MAX_WORKERS = 8 + addon_late.BACKGROUND_SLOTS
_MAX_SUBTITLE_URLS = 4000

Response = tuple[int, dict[str, Any]]


class AddonHub:
    def __init__(
        self,
        registry: AddonRegistry,
        *,
        fetch: Callable[..., tuple[bytes, int | None]] = addon_fetch.fetch,
        clock: Callable[[], float] = time.time,
        stream_guard: Callable[[str], bool] = addon_fetch.stream_url_allowed,
        torrent: addon_torrent.TorrentEngine | None = None,
        debrid: addon_debrid.DebridDesk | None = None,
        acestream: addon_acestream.AceEngine | None = None,
    ) -> None:
        self.registry = registry
        #: Motor de torrent do servidor (ADD-08); sem ele, ``infoHash`` não toca.
        self.torrent = torrent
        #: Contas debrid do usuário (ADD-07); sem chave, nada muda nos streams.
        self.debrid = debrid
        #: AceStream e NZB (ADD-21): só tocam pelo que o usuário configurou.
        self.resolvers = addon_resolvers.Resolvers(acestream, debrid)
        self._fetch = fetch
        self._clock = clock
        self._stream_guard = stream_guard
        self._pool: ThreadPoolExecutor | None = None
        self._pool_lock = threading.Lock()
        self._refreshing = threading.Lock()
        self._late = addon_late.LateJobs()
        self._subtitle_lock = threading.Lock()
        self._subtitle_urls: dict[str, None] = {}

    def close(self) -> None:
        with self._pool_lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=True)
        self.resolvers.close()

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
        *,
        timeout: float | None = None,
        late: Callable[[], bool] = lambda: False,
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
                timeout=_TIMEOUTS[resource] if timeout is None else timeout,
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
        if late():
            ttl = max(ttl, addon_late.LATE_CACHE_SECONDS)
            # Removido enquanto respondia: gravar recriaria a pasta apagada.
            if all(kept.key != addon.key for kept in self.registry.all()):
                return payload
        if ttl > 0:
            self._cache_write(addon, url, payload, ttl)
        return payload

    def _fan_out(
        self,
        addons: list[Addon],
        resource: str,
        content_type: str,
        content_id: str,
        ids: Mapping[str, str] | None = None,
    ) -> list[tuple[Addon, str, Any]]:
        """Consulta ``addons`` em paralelo; devolve ``(addon, status, dado)``.

        ``ids`` troca o id pedido a cada addon (um usa ``tt…``, outro ``tmdb:``).
        """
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
                (ids or {}).get(addon.key, content_id),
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

    def _ask_catalogs(
        self, asks: Sequence[tuple[Addon, Mapping[str, Any], Mapping[str, str]]]
    ) -> list[tuple[str, list[dict[str, Any]], bool]]:
        """Pede ``(addon, catálogo, extra)`` em paralelo, na mesma ordem.

        Devolve ``(status, itens, em segundo plano?)``. A espera é o prazo do
        catálogo; o pedido que passa dele continua sem ninguém esperando.
        """
        now = self._clock()
        timeout = _TIMEOUTS["catalog"]

        def start(
            addon: Addon, catalog: Mapping[str, Any], extra: Mapping[str, str]
        ) -> addon_late.Job:
            content = (catalog["type"], catalog["id"])
            return self._late.start(
                self._executor(),
                (addon.key, addon.url, *content, *sorted(extra.items())),
                lambda limit, late: self._query(
                    addon, "catalog", *content, extra, timeout=limit, late=late
                ),
                timeout,
            )

        jobs = [None if ask[0].circuit_open(now) else start(*ask) for ask in asks]
        futures = [job.future for job in jobs if job is not None]
        if futures:
            wait(futures, timeout=timeout)
        answers: list[tuple[str, list[dict[str, Any]], bool]] = []
        for job in jobs:
            if job is None:
                answers.append(("circuit", [], False))
            elif not job.future.done():
                answers.append(("timeout", [], self._late.give_up(job)))
            else:
                try:
                    # Cópia: dois leitores podem dividir o mesmo pedido, e cada
                    # um marca os itens com o que sabe do título.
                    items = [dict(item) for item in job.future.result()]
                    answers.append(("ok", items, False))
                except addon_fetch.AddonFetchError as exc:
                    answers.append((exc.category, [], False))
        return answers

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
        paused: list[tuple[Addon, Mapping[str, Any], str, bool]] = []
        for addon in self.registry.active():
            if addon.circuit_open(now):
                paused += [
                    (addon, catalog, "circuit", False)
                    for catalog in addon.manifest.get("catalogs") or []
                ]
                continue
            for catalog in addon.manifest.get("catalogs") or []:
                section = cinema_sections.for_catalog(
                    catalog["type"], catalog["name"], catalog["id"]
                )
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
                        "section": section,
                    }
                )
        # Fileira que só responde a busca não aparece no Cinema, então também
        # não conta para a seção existir.
        shown = [row["section"] for row in rows if not row["search_only"]]
        sections = [
            cinema_sections.public(section, rows=shown.count(section))
            for section in cinema_sections.IDS
            if section in shown
        ]
        return {
            "ok": True,
            "catalogs": rows,
            "sections": sections,
            "unanswered": addon_late.unanswered(paused),
        }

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
        owned: LocalTitles | None = None,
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
        ((status, items, pending),) = self._ask_catalogs([(addon, declared, extra)])
        if status != "ok":
            return {
                "ok": False,
                "error": addon_fetch.error_message(status),
                "addon": self._report(addon, status, 0),
                "items": [],
                "unanswered": addon_late.unanswered(
                    [(addon, declared, status, pending)]
                ),
            }
        for item in items:
            item["addon"] = addon.key
        self._mark_sources(items, owned)
        # Addon interno (lista do usuário) tem página de tamanho conhecido:
        # página incompleta é a última, sem oferecer "Mais" à toa.
        short = (
            addon.url.startswith(addon_contract.INTERNAL_SCHEME)
            and len(items) < addon_contract.INTERNAL_PAGE_SIZE
        )
        return {
            "ok": True,
            "addon": self._report(addon, "ok", len(items)),
            "items": items,
            "has_more": bool(items) and "skip" in declared["extra"] and not short,
            "next_skip": skip + len(items),
            "unanswered": [],
        }

    def _mark_sources(
        self, items: list[dict[str, Any]], owned: LocalTitles | None
    ) -> None:
        """Diz em cada filme ou série se há de onde tocar (AUD-32).

        ``source`` vale ``own`` quando o catálogo da casa tem o título e
        ``none`` quando ele não tem e nenhum addon ligado atende streams desse
        id. Com addon de stream o campo não vem: só perguntando a ele se sabe,
        e uma fileira não pode custar cem pedidos.
        """
        if owned is None:
            return
        by_type: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            if item["type"] in {"movie", "series"}:
                by_type.setdefault(item["type"], []).append(item)
        active = self.registry.active() if by_type else []
        for content_type, group in by_type.items():
            ours = owned(content_type, [item["id"] for item in group])
            for item in group:
                if item["id"] in ours:
                    item["source"] = "own"
                elif not any(
                    addon_contract.supports(
                        addon.manifest, "stream", content_type, item["id"]
                    )
                    for addon in active
                ):
                    item["source"] = "none"

    def search(self, query: str, *, owned: LocalTitles | None = None) -> dict[str, Any]:
        """Busca em todo catálogo que declara ``search``."""
        text = addon_contract.clean_text(query, 200)
        if len(text) < 2:
            raise AddonContractError("busca curta demais")
        asks = [
            (addon, catalog, {"search": text})
            for addon in self.registry.active()
            for catalog in addon.manifest.get("catalogs") or []
            if "search" in catalog["extra"]
        ]
        rows: list[dict[str, Any]] = []
        misses: list[tuple[Addon, Mapping[str, Any], str, bool]] = []
        for (addon, catalog, _extra), (status, items, pending) in zip(
            asks, self._ask_catalogs(asks), strict=True
        ):
            if status != "ok":
                misses.append((addon, catalog, status, pending))
                continue
            if not items:
                continue
            for item in items:
                item["addon"] = addon.key
            self._mark_sources(items[:60], owned)
            rows.append(
                {
                    "addon": addon.key,
                    "addon_name": addon.manifest.get("name") or addon.key,
                    "type": catalog["type"],
                    "id": catalog["id"],
                    "name": catalog["name"],
                    "section": cinema_sections.for_catalog(
                        catalog["type"], catalog["name"], catalog["id"]
                    ),
                    "items": items[:60],
                }
            )
        return {
            "ok": True,
            "query": text,
            "rows": rows,
            "unanswered": addon_late.unanswered(misses),
        }

    def _supporting(
        self,
        resource: str,
        content_type: str,
        content_id: str,
        alternates: tuple[str, ...] = (),
    ) -> tuple[list[Addon], dict[str, str]]:
        """Addons que atendem o título e o id que cada um entende.

        O mesmo título tem ids diferentes conforme o addon (``tt…`` do IMDb,
        ``tmdb:…``). Cada addon recebe o primeiro candidato que declara aceitar.
        """
        if content_type not in addon_contract.TYPES:
            raise AddonContractError("tipo de conteúdo desconhecido")
        candidates = [content_id, *alternates]
        if not all(addon_contract.valid_content_id(item) for item in candidates):
            raise AddonContractError("id de conteúdo inválido")
        addons: list[Addon] = []
        chosen: dict[str, str] = {}
        for addon in self.registry.active():
            for candidate in candidates:
                if addon_contract.supports(
                    addon.manifest, resource, content_type, candidate
                ):
                    addons.append(addon)
                    chosen[addon.key] = candidate
                    break
        return addons, chosen

    def meta(self, content_type: str, content_id: str) -> dict[str, Any]:
        """Ficha: o primeiro addon, na ordem do usuário, que tiver uma."""
        addons, _ids = self._supporting("meta", content_type, content_id)
        reports: list[dict[str, Any]] = []
        found: dict[str, Any] | None = None
        for addon, status, meta in self._fan_out(
            addons, "meta", content_type, content_id
        ):
            reports.append(self._report(addon, status, 1 if meta else 0))
            if found is None and status == "ok" and meta:
                found = {**meta, "addon": addon.key}
        return {"ok": found is not None, "meta": found, "addons": reports}

    def _track(self, subtitle: Mapping[str, Any]) -> dict[str, Any]:
        """Legenda com o caminho do proxy que a converte para WebVTT."""
        url = str(subtitle["url"])
        with self._subtitle_lock:
            self._subtitle_urls.pop(url, None)
            self._subtitle_urls[url] = None
            while len(self._subtitle_urls) > _MAX_SUBTITLE_URLS:
                self._subtitle_urls.pop(next(iter(self._subtitle_urls)))
        return {**subtitle, "track": "/api/addons/subtitle?url=" + quote(url, safe="")}

    def streams(
        self,
        content_type: str,
        content_id: str,
        alternates: tuple[str, ...] = (),
        *,
        local: LocalStreams | None = None,
        audio: str = "",
        binge: str = "",
    ) -> dict[str, Any]:
        """Streams de todos os addons e, com ``local``, do próprio catálogo.

        ``audio`` (``dub`` ou ``leg``) é a preferência de áudio do usuário, e
        ``binge`` o ``bingeGroup`` do episódio anterior da mesma série: o
        stream do mesmo grupo vem antes, para o próximo episódio sair da mesma
        fonte (mesmo release, mesma qualidade, mesmo idioma).

        ``local`` devolve as fontes do VOD publicado para os ids do título
        (ponte de id externo). Elas entram primeiro: mesma qualidade, a fonte
        da casa fica na frente. Não passam pela guarda de rede interna, que
        existe para URL de terceiro; o catálogo já é tocado pelo player.
        """
        addons, ids = self._supporting("stream", content_type, content_id, alternates)
        reports: list[dict[str, Any]] = []
        streams: list[dict[str, Any]] = []
        guarded: dict[str, bool] = {}
        hidden_adult = 0
        if local is not None:
            for raw in local(content_type, (content_id, *alternates)):
                own = addon_contract.parse_stream(raw)
                if own is None or own["kind"] != "url" or not own["url"]:
                    continue
                if len(streams) >= addon_contract.MAX_STREAMS:
                    break
                streams.append(
                    {
                        **own,
                        "addon": LOCAL_KEY,
                        "addon_name": LOCAL_NAME,
                        "playable": True,
                        "reason": "",
                    }
                )
            if streams:
                reports.append(
                    {
                        "id": LOCAL_KEY,
                        "name": LOCAL_NAME,
                        "status": "ok",
                        "message": "",
                        "count": len(streams),
                    }
                )

        def reachable(url: str) -> bool:
            # ADD-10: servidor do usuário, já conferido por quem fala com ele.
            if addon_contract.server_path(url):
                return True
            # Uma checagem (e um DNS) por host, não por stream.
            origin = "/".join(url.split("/", 3)[:3])
            if origin not in guarded:
                guarded[origin] = self._stream_guard(url)
            return guarded[origin]

        def rank(item: Mapping[str, Any]) -> int:
            # HTTP direto; debrid em cache, que é HTTP com um passo a mais; e o
            # que demora a começar: motor de torrent (que ainda gasta a banda
            # de casa) e debrid que só responde pedindo. AceStream vem depois,
            # com o que abre fora do app: ele nunca é a escolha automática.
            if item["kind"] in addon_contract.RESOLVED_KINDS:
                return addon_resolvers.rank(item)
            if item["kind"] != "infoHash":
                return 0 if item["playable"] else 3
            if "debrid" in item:
                return 1 if item["debrid"]["cached"] else 2
            return 2 if item["playable"] else 4

        # Uma sonda ao motor por pedido de streams, não por stream.
        p2p = self.torrent if self.torrent and self.torrent.available() else None
        answers = self._fan_out(addons, "stream", content_type, content_id, ids=ids)
        offers = (
            self.debrid.offers(
                [
                    stream["info_hash"]
                    for _addon, _status, found in answers
                    for stream in found or []
                    if stream["kind"] == "infoHash"
                ]
            )
            if self.debrid
            else {}
        )
        pending = self.resolvers.offers(
            [stream for _addon, _status, found in answers for stream in found or []],
            reachable,
            _PRIVATE_REASON,
        )
        for addon, status, found in answers:
            reports.append(self._report(addon, status, len(found or [])))
            adult_addon = bool(addon.manifest.get("adult")) and addon.adult_allowed
            for stream in found or []:
                if len(streams) >= addon_contract.MAX_STREAMS:
                    break
                if not adult_addon and addon_contract.looks_adult(stream):
                    hidden_adult += 1
                    continue
                reason = _TORRENT_REASON if stream["kind"] == "infoHash" else ""
                playable = stream["kind"] == "url"
                if stream["kind"] in addon_contract.RESOLVED_KINDS:
                    stream, reason = pending(stream)
                if stream.get("info_hash") in offers:
                    offer = offers[stream["info_hash"]]
                    reason = _DEBRID_REASON if offer else _UNCACHED_REASON
                    if offer:
                        # ADD-07: ``playable`` continua dizendo se há ``url``;
                        # este se resolve em ``POST /api/addons/resolve``.
                        stream = {**stream, "debrid": offer}
                if stream["kind"] == "infoHash" and p2p:
                    # ADD-08: o aparelho toca pelo servidor; o caminho é do
                    # Control Room e leva o bilhete que autoriza o stream.
                    playable, reason = True, ""
                    stream = {
                        **stream,
                        "url": p2p.path(
                            stream["info_hash"],
                            stream["file_idx"],
                            stream.get("trackers") or (),
                            stream["filename"],
                        ),
                        "p2p": True,
                        "notice": addon_torrent.P2P_NOTICE,
                    }
                elif playable and not reachable(stream["url"]):
                    playable, reason = False, _PRIVATE_REASON
                elif playable and stream.get("drm"):
                    # ADD-18: fica na lista, com o motivo, e fora da escolha
                    # automática; só ClearKey (chave junto do fluxo) toca.
                    playable = False
                    reason = _DRM_REASON.format(drm=stream["drm"])
                streams.append(
                    {
                        **stream,
                        # Português na frente: é a que o player liga primeiro.
                        "subtitles": [
                            self._track(item)
                            for item in sorted(
                                stream["subtitles"],
                                key=lambda sub: addon_contract.language_rank(
                                    sub["lang"]
                                ),
                            )
                        ],
                        "addon": addon.key,
                        "addon_name": addon.manifest.get("name") or addon.key,
                        "playable": playable,
                        "reason": reason,
                    }
                )
        # O que toca vem primeiro; depois o mesmo grupo do episódio anterior,
        # a melhor qualidade e o áudio preferido. Dentro do mesmo nível vale a
        # ordem dos addons e a que cada addon escolheu.
        streams.sort(
            key=lambda item: (
                rank(item),
                0 if binge and item.get("binge_group") == binge else 1,
                -addon_contract.QUALITY_RANK.get(item["quality"], 0),
                0 if not audio or item.get("audio") in {audio, "dual"} else 1,
            )
        )
        return {
            "ok": True,
            "streams": streams,
            "addons": reports,
            "hidden_adult": hidden_adult,
        }

    def subtitles(
        self, content_type: str, content_id: str, alternates: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        addons, ids = self._supporting(
            "subtitles", content_type, content_id, alternates
        )
        reports: list[dict[str, Any]] = []
        subtitles: list[dict[str, Any]] = []
        seen: set[str] = set()
        for addon, status, found in self._fan_out(
            addons, "subtitles", content_type, content_id, ids=ids
        ):
            reports.append(self._report(addon, status, len(found or [])))
            for subtitle in found or []:
                if subtitle["url"] in seen or len(subtitles) >= 200:
                    continue
                seen.add(subtitle["url"])
                subtitles.append({**self._track(subtitle), "addon": addon.key})
        subtitles.sort(key=lambda item: addon_contract.language_rank(item["lang"]))
        return {"ok": True, "subtitles": subtitles, "addons": reports}

    def subtitle_vtt(self, url: str) -> str:
        """Baixa uma legenda que o agregador entregou e devolve WebVTT.

        Só URL que saiu de uma resposta daqui: a rota não vira proxy aberto.
        """
        with self._subtitle_lock:
            known = url in self._subtitle_urls
        if not known:
            raise AddonNotFound(url)
        try:
            body, _max_age = self._fetch(
                url,
                limit=addon_contract.SUBTITLE_MAX_BYTES,
                timeout=STREAM_TIMEOUT_SECONDS,
            )
        except addon_fetch.AddonFetchError as exc:
            raise AddonContractError(addon_fetch.error_message(exc.category)) from exc
        return addon_contract.subtitle_to_vtt(body)


def playable_urls(payload: Mapping[str, Any]) -> list[str]:
    """URLs que a resposta de streams liberou para a sonda e o proxy."""
    streams = payload.get("streams")
    return [
        stream["url"]
        for stream in (streams if isinstance(streams, list) else [])
        if stream.get("playable") and stream.get("kind") == "url"
    ]


def subtitle_response(hub: AddonHub, query: Mapping[str, list[str]]) -> tuple[int, str]:
    """``GET /api/addons/subtitle?url=``: a legenda em WebVTT, ou o erro."""
    try:
        return HTTPStatus.OK, hub.subtitle_vtt(_first(query, "url"))
    except AddonNotFound:
        return HTTPStatus.NOT_FOUND, "legenda desconhecida"
    except AddonContractError as exc:
        return HTTPStatus.BAD_GATEWAY, str(exc)


def _first(query: Mapping[str, list[str]], name: str) -> str:
    values = query.get(name) or [""]
    return values[0].strip()


def _error(status: int, message: str) -> Response:
    return status, {"ok": False, "error": message}


def handle_get(
    hub: AddonHub,
    path: str,
    query: Mapping[str, list[str]],
    *,
    local_streams: LocalStreams | None = None,
    local_titles: LocalTitles | None = None,
) -> Response:
    """Rotas de leitura ``/api/addons*``."""
    parts = [unquote(part) for part in path.strip("/").split("/")[2:]]
    try:
        if not parts:
            return HTTPStatus.OK, hub.installed()
        if parts == ["catalogs"]:
            return HTTPStatus.OK, hub.catalogs()
        if parts == ["debrid"]:
            desk = hub.debrid or addon_debrid.DebridDesk(lambda _key: "")
            return HTTPStatus.OK, desk.public()
        if parts == ["acestream"]:
            return HTTPStatus.OK, hub.resolvers.engine.public()
        if parts == ["search"]:
            return HTTPStatus.OK, hub.search(_first(query, "q"), owned=local_titles)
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
                owned=local_titles,
            )
        if len(parts) == 3 and parts[0] == "meta":
            return HTTPStatus.OK, hub.meta(parts[1], parts[2])
        if len(parts) == 3 and parts[0] in {"streams", "subtitles"}:
            # ``alt`` traz os outros ids do mesmo título (``tmdb:603``).
            alternates = tuple(item.strip() for item in query.get("alt") or [])[:4]
            if parts[0] == "subtitles":
                return HTTPStatus.OK, hub.subtitles(parts[1], parts[2], alternates)
            audio = _first(query, "audio")
            return HTTPStatus.OK, hub.streams(
                parts[1],
                parts[2],
                alternates,
                local=local_streams,
                audio=audio if audio in {"dub", "leg"} else "",
                binge=addon_contract.clean_text(_first(query, "binge"), 120),
            )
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
    "/api/addons/configure",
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
        if path == "/api/addons/configure":
            return HTTPStatus.OK, {
                "ok": True,
                "configure_url": registry.configure_url(key),
            }
    except AddonNeedsConfiguration as exc:
        # Resultado esperado, não falha: o app abre a página e espera a URL nova.
        return HTTPStatus.OK, {
            "ok": False,
            "error": str(exc),
            "configure_url": exc.configure_url,
        }
    except AddonNotFound:
        return _error(HTTPStatus.NOT_FOUND, "addon não instalado")
    except AddonContractError as exc:
        return _error(HTTPStatus.BAD_REQUEST, str(exc))
    return _error(HTTPStatus.NOT_FOUND, "rota de addons desconhecida")
