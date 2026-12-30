"""Capa e sinopse por TMDB para títulos de lista sem arte (ADD-17).

Filme e série de lista M3U ou do acervo do Saimo chegam sem capa: o card
mostra só o nome. O pipeline já mantém um cache de fichas do TMDB para o VOD
(``iptv_vod_metadata``); aqui ele é lido, sem escrita, para os títulos das
listas do usuário, casando pelo título e pelo ano ("Nome (2015)").

Título fora do cache entra numa fila com orçamento diário próprio e é
consultado em segundo plano, sem travar a resposta da página; a capa aparece
na abertura seguinte. O resultado vai para um cache só das listas
(``addon_lists_meta.db``): o do pipeline é publicado pela máquina de cálculo
e seria sobrescrito. Sem ``TMDB_API_TOKEN`` nada é consultado e nada falha.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

from iptv_vod_metadata import (
    MetadataCache,
    TmdbClient,
    lookup_cached,
    match_key,
    meta_key,
)

DB_NAME = "addon_lists_meta.db"
TMDB_IMAGE = "https://image.tmdb.org/t/p/"
KINDS = ("movie", "series")
#: Consultas novas ao TMDB por dia, só para títulos que alguém abriu.
DAILY_BUDGET = max(0, int(os.environ.get("STREAMWORKS_LIST_TMDB_DAILY_BUDGET", "300")))
_MAX_QUEUE = 500


class Lookup(Protocol):
    def lookup(
        self, kind: str, key: str, year: int | None
    ) -> dict[str, Any] | None: ...


def fields(sheet: dict[str, Any]) -> dict[str, Any]:
    """Campos de ficha do protocolo a partir de uma ficha do cache do TMDB."""
    meta: dict[str, Any] = {}
    if sheet.get("poster_path"):
        meta["poster"] = f"{TMDB_IMAGE}w500{sheet['poster_path']}"
    if sheet.get("backdrop_path"):
        meta["background"] = f"{TMDB_IMAGE}w1280{sheet['backdrop_path']}"
    if sheet.get("overview"):
        meta["description"] = str(sheet["overview"])[:2000]
    if sheet.get("year"):
        meta["releaseInfo"] = str(sheet["year"])
    vote = sheet.get("imdb_rating") or sheet.get("vote")
    if isinstance(vote, (int, float)) and 0 < vote <= 10:
        meta["imdbRating"] = f"{vote:.1f}"
    genres = [str(name) for name in sheet.get("genres") or [] if name][:6]
    if genres:
        meta["genres"] = genres
    return meta


class ListArtwork:
    """Fichas do TMDB para os títulos das listas: leitura do cache e fila."""

    #: Para quem só tem a instância (``ListStore.artwork``).
    fields = staticmethod(fields)

    def __init__(
        self,
        data_dir: Path,
        *,
        shared_cache: Path | None = None,
        client: Lookup | None = None,
        budget: int = DAILY_BUDGET,
        clock: Callable[[], float] = time.time,
        start_thread: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self.own_cache = data_dir / DB_NAME
        self.shared_cache = shared_cache
        #: Lê a chave a cada uso: a que a interface troca vale na hora.
        self._credential: Callable[[str], str] | None = None
        #: ``(chave, cliente)`` numa atribuição só: outra thread nunca vê a
        #: chave nova com o cliente da antiga.
        self._current: tuple[str, Lookup | None] = ("", client)
        self.budget = budget
        self._clock = clock
        self._start_thread = start_thread
        self._lock = threading.Lock()
        self._queue: list[tuple[str, str, int | None]] = []
        self._running = False
        self._day = ""
        self._spent = 0

    @classmethod
    def from_env(
        cls,
        data_dir: Path,
        shared_cache: Path | None,
        credential: Callable[[str], str] = lambda key: os.environ.get(key, ""),
    ) -> ListArtwork:
        found = cls(data_dir, shared_cache=shared_cache)
        found._credential = credential
        return found

    @property
    def client(self) -> Lookup | None:
        """O TMDB com a chave de agora; ``None`` sem chave."""
        current = self._current
        if self._credential is not None:
            token = self._credential("TMDB_API_TOKEN").strip()
            if token != current[0]:
                current = (token, TmdbClient(token) if token else None)
                self._current = current
        return current[1]

    def sheets(self, kind: str, names: Iterable[str]) -> dict[str, dict[str, Any]]:
        """``nome -> ficha`` do que está em cache (o do pipeline e o das listas)."""
        if kind not in KINDS:
            return {}
        refs = {name: match_key(name) for name in names}
        wanted = {ref for ref in refs.values() if ref[0]}
        found: dict[tuple[str, int | None], Any] = {}
        for path in (self.own_cache, self.shared_cache):
            missing = wanted - set(found)
            if path is not None and missing:
                found.update(lookup_cached(path, kind, missing))  # type: ignore[arg-type]
        return {name: found[ref] for name, ref in refs.items() if ref in found}

    def request(self, kind: str, name: str) -> bool:
        """Põe o título na fila do TMDB; ``False`` se não há por que consultar."""
        key, year = match_key(name)
        if self.client is None or kind not in KINDS or not key:
            return False
        if meta_key(key, year) in MetadataCache(self.own_cache).fresh_keys(
            kind, now=self._clock()
        ):
            return False  # já consultado (achado ou não) dentro da validade
        with self._lock:
            day = time.strftime("%Y-%m-%d", time.gmtime(self._clock()))
            if day != self._day:
                self._day, self._spent = day, 0
            entry = (kind, key, year)
            if entry in self._queue:
                return True
            if self._spent >= self.budget or len(self._queue) >= _MAX_QUEUE:
                return False
            self._spent += 1
            self._queue.append(entry)
            if self._running:
                return True
            self._running = True
        start = self._start_thread or self._thread
        start(self._drain)
        return True

    @staticmethod
    def _thread(job: Callable[[], None]) -> None:
        threading.Thread(target=job, name="addon-list-artwork", daemon=True).start()

    def _drain(self) -> None:
        cache = MetadataCache(self.own_cache)
        while True:
            with self._lock:
                if not self._queue:
                    self._running = False
                    return
                kind, key, year = self._queue[0]
            sheet: dict[str, Any] | None = None
            failed = False
            try:
                client = self.client
                assert client is not None
                sheet = client.lookup(kind, key, year)
            except Exception:  # noqa: BLE001 - rede do TMDB não derruba a fila
                failed = True
            if not failed:
                # "Não achou" também é gravado: não se pergunta de novo a cada
                # abertura. Falha de rede não grava nada e tenta outra hora.
                cache.store(kind, meta_key(key, year), sheet)
            with self._lock:
                self._queue.pop(0)
