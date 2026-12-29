"""Streams que só tocam depois de um pedido: AceStream e NZB (ADD-21).

Junta os dois tipos novos ao que já resolve torrent por debrid (ADD-07): diz, em
cada item da lista, quem pode entregá-lo, e atende ``POST /api/addons/resolve``.

Um item destes nunca vem com ``playable: true``: ele não tem ``url``, e um
aplicativo que não conhece o tipo o mostra indisponível, com o motivo. Quem
conhece lê ``resolver`` e pede o link com ``{"kind", "id", "filename"}``. O id do
NZB é um resumo do endereço, que costuma levar a chave do indexador do usuário;
o endereço fica na memória do servidor. Cada tipo só usa o próprio caminho: NZB
não vira torrent nem AceStream, e vice-versa.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from typing import Any

import addon_acestream
import addon_debrid
from addon_acestream import AceEngine, EngineError
from addon_debrid import DebridDesk, DebridError

POST_PATHS = (
    *addon_debrid.POST_PATHS,
    addon_acestream.TEST_PATH,
    addon_acestream.STOP_PATH,
)
MAX_NZB = 4000
#: Aplicativo que ainda não chama ``/api/addons/resolve`` mostra estes textos.
_ACE_REASON = "toca pelo seu motor AceStream; atualize o aplicativo para usar"
_NZB_REASON = "toca pela sua conta {name}; atualize o aplicativo para usar"
_NO_ACCOUNT = "NZB precisa de uma conta debrid que aceite Usenet (TorBox ou Premiumize)"
_NO_USENET = "{names}: não aceita Usenet"

Response = tuple[int, dict[str, Any]]


def rank(item: Mapping[str, Any]) -> int:
    """Lugar na lista de streams, na escala de ``AddonHub.streams``."""
    resolver = item.get("resolver")
    if not resolver:
        return 4
    if item["kind"] == "acestream":
        return 3
    return 1 if resolver["cached"] else 2


class Resolvers:
    def __init__(self, engine: AceEngine | None, desk: DebridDesk | None) -> None:
        self.engine = engine or AceEngine(lambda: "")
        self.desk = desk or DebridDesk(lambda _key: "")
        self._lock = threading.Lock()
        self._nzb: OrderedDict[str, str] = OrderedDict()

    def close(self) -> None:
        self.engine.close()

    def undelivered(self, body: Mapping[str, Any]) -> None:
        """A resposta não chegou: encerra a transmissão que ela anunciava."""
        if body.get("service") == "acestream":
            self.engine.stop(body["url"])

    def _remember(self, url: str) -> str:
        key = addon_debrid.nzb_key(url)
        with self._lock:
            self._nzb.pop(key, None)
            self._nzb[key] = url
            while len(self._nzb) > MAX_NZB:
                self._nzb.popitem(last=False)
        return key

    def offers(
        self,
        streams: Iterable[Mapping[str, Any]],
        reachable: Callable[[str], bool],
        private_reason: str,
    ) -> Callable[[Mapping[str, Any]], tuple[dict[str, Any], str]]:
        """Consulta o motor e as contas uma vez, só se houver o que resolver.

        Devolve a função que completa cada item e diz o motivo dele.
        """
        kinds: dict[str, list[Mapping[str, Any]]] = {"acestream": [], "nzb": []}
        for stream in streams:
            if stream["kind"] in kinds:
                kinds[stream["kind"]].append(stream)
        problem = self.engine.problem() if kinds["acestream"] else ""
        keys = {
            item["nzb_url"]: self._remember(item["nzb_url"])
            for item in kinds["nzb"]
            if reachable(item["nzb_url"])
        }
        clients = self.desk.clients() if kinds["nzb"] else []
        found = self.desk.offers_nzb(list(keys.values())) if keys else {}
        if any(client.usenet for client in clients):
            missing = addon_debrid.ERRORS["not_cached"][1]
        elif clients:
            missing = _NO_USENET.format(names=", ".join(one.name for one in clients))
        else:
            missing = _NO_ACCOUNT

        def complete(stream: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
            item = dict(stream)
            if item["kind"] == "acestream":
                item |= {"p2p": True, "notice": addon_acestream.P2P_NOTICE}
                if problem:
                    return item, problem
                name = addon_acestream.NAME
                service = {"service": "acestream", "name": name, "cached": None}
                return {**item, "resolver": service}, _ACE_REASON
            url = item.pop("nzb_url")
            if url not in keys:
                return item, private_reason
            item["nzb_id"] = keys[url]
            offer = found.get(keys[url])
            if not offer:
                return item, missing
            return {**item, "resolver": offer}, _NZB_REASON.format(name=offer["name"])

        return complete

    def resolve(
        self, payload: Mapping[str, Any], cancelled: Callable[[], bool]
    ) -> Response:
        """``POST /api/addons/resolve`` dos dois tipos daqui."""
        filename = payload.get("filename") or ""
        if payload["kind"] == "acestream":
            ace_id = addon_acestream.valid_id(payload.get("id"))
            if ace_id:
                try:
                    url = self.engine.start(ace_id, cancelled)
                except EngineError as exc:
                    return exc.status, addon_acestream.error_body(exc)
                body = {"ok": True, "url": url, "filename": "", "size": 0}
                name = addon_acestream.NAME
                return 200, {**body, "service": "acestream", "name": name}
        elif payload["kind"] == "nzb" and isinstance(filename, str):
            key = payload.get("id")
            with self._lock:
                url = self._nzb.get(key, "") if isinstance(key, str) else ""
            if not url:
                error = "o endereço desta fonte venceu; abra o título de novo"
                return 410, {"ok": False, "code": "unknown_source", "error": error}
            try:
                return 200, self.desk.resolve_nzb(
                    url, filename=filename[:255], cancelled=cancelled
                )
            except DebridError as exc:
                return addon_debrid.error_response(exc)
        error = "tipo, id ou nome de arquivo inválido"
        return 400, {"ok": False, "code": "bad_request", "error": error}


def handle_post(
    resolvers: Resolvers,
    path: str,
    payload: object,
    cancelled: Callable[[], bool] = addon_debrid._never,
) -> Response:
    """Rotas de escrita dos resolvedores; sem ``kind``, é o torrent da ADD-07."""
    data = payload if isinstance(payload, dict) else {}
    if path in {addon_acestream.TEST_PATH, addon_acestream.STOP_PATH}:
        return addon_acestream.handle_post(resolvers.engine, path, data)
    if path == addon_debrid.RESOLVE_PATH and "kind" in data:
        return resolvers.resolve(data, cancelled)
    return addon_debrid.handle_post(resolvers.desk, path, payload, cancelled)
