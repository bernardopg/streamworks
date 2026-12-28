"""Catálogo de addon que passa do prazo: avisa agora e termina depois (ADD-24).

O aparelho espera o mesmo de antes. O que muda é o destino do pedido lento: em
vez de ser abandonado no prazo, ele segue em segundo plano por até
``BACKGROUND_TIMEOUT_SECONDS`` e entra no cache, e a próxima leitura já traz o
catálogo. Quem pede o mesmo catálogo nesse meio tempo espera pelo pedido que
está em curso, sem abrir outro no addon.

No máximo ``BACKGROUND_SLOTS`` pedidos ganham o prazo longo ao mesmo tempo. Os
outros param no prazo normal, para um addon lento com muitas fileiras não
ocupar todos os trabalhadores do agregador.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable, Iterable, Mapping
from concurrent.futures import Executor, Future
from typing import Any

import cinema_sections
from addon_registry import Addon

BACKGROUND_TIMEOUT_SECONDS = 30.0
BACKGROUND_SLOTS = 8
#: Cache mínimo de uma resposta atrasada. Um addon que manda ``no-store`` nunca
#: seria lido: quem pediu já foi embora, e a próxima leitura estouraria de novo.
LATE_CACHE_SECONDS = 120

_REASONS = {
    "timeout": "demorou a responder",
    "circuit": "em pausa após falhas seguidas",
    "network": "não foi possível conectar",
    "blocked": "endereço bloqueado",
}
_OTHER_REASON = "respondeu com erro"

#: ``(prazo, atrasou?) -> dado``: ``atrasou`` diz se quem pediu já desistiu.
Work = Callable[[float, Callable[[], bool]], Any]


class Job:
    """Um pedido em curso, com quantos leitores esperam por ele."""

    def __init__(self) -> None:
        self.future: Future[Any]
        self.waiters = 1
        self.late = False
        #: Ganhou o prazo longo: continua depois que o leitor desiste.
        self.background = False


class LateJobs:
    def __init__(self, slots: int = BACKGROUND_SLOTS) -> None:
        # Reentrante: ``Future.cancel`` chama ``_forget`` na mesma thread.
        self._lock = threading.RLock()
        self._jobs: dict[Hashable, Job] = {}
        self._slots = threading.BoundedSemaphore(slots)

    def start(
        self, executor: Executor, key: Hashable, work: Work, timeout: float
    ) -> Job:
        """Começa o pedido ``key``, ou entra no que já está em curso."""
        with self._lock:
            running = self._jobs.get(key)
            if running is not None and not running.future.done():
                running.waiters += 1
                return running
            job = Job()
            job.future = executor.submit(self._run, job, work, timeout)
            self._jobs[key] = job
        job.future.add_done_callback(lambda _future: self._forget(key, job))
        return job

    def _run(self, job: Job, work: Work, timeout: float) -> Any:
        job.background = self._slots.acquire(blocking=False)
        try:
            return work(
                BACKGROUND_TIMEOUT_SECONDS if job.background else timeout,
                lambda: job.late,
            )
        finally:
            if job.background:
                self._slots.release()

    def _forget(self, key: Hashable, job: Job) -> None:
        with self._lock:
            if self._jobs.get(key) is job:
                del self._jobs[key]

    def give_up(self, job: Job) -> bool:
        """O leitor não espera mais. O pedido continua em segundo plano?

        O que ainda nem começou é cancelado quando ninguém mais o espera, como
        antes: a fila de uma busca abandonada não pode crescer sem fim.
        """
        with self._lock:
            job.waiters -= 1
            job.late = True
            if job.waiters == 0:
                job.future.cancel()
            return job.background


def reason(status: str) -> str:
    """Motivo curto, em pt-BR, para completar "<addon>: …" na tela."""
    return _REASONS.get(status, _OTHER_REASON)


def unanswered(
    misses: Iterable[tuple[Addon, Mapping[str, Any], str, bool]],
) -> list[dict[str, Any]]:
    """Campo ``unanswered``: um item por addon, com as fileiras que faltaram.

    Recebe ``(addon, catálogo, status, em segundo plano?)``. Leva o nome do
    addon, nunca a URL, que costuma carregar token.
    """
    found: dict[str, dict[str, Any]] = {}
    for addon, catalog, status, pending in misses:
        entry = found.setdefault(
            addon.key,
            {
                "addon": addon.key,
                "addon_name": addon.manifest.get("name") or addon.key,
                "status": status,
                "reason": reason(status),
                "pending": False,
                "catalogs": [],
            },
        )
        entry["pending"] = entry["pending"] or pending
        entry["catalogs"].append(
            {
                "type": catalog["type"],
                "id": catalog["id"],
                "name": catalog["name"],
                "section": cinema_sections.for_catalog(
                    catalog["type"], catalog["name"], catalog["id"]
                ),
            }
        )
    return list(found.values())
