"""ADD-24: catálogo de addon que passa do prazo avisa e termina depois."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import addon_hub
import addon_late
import addon_registry
import pytest
from addon_fetch import AddonFetchError
from addon_registry import AddonRegistry

FAST = "https://rapido.exemplo.invalid/cfg-SEGREDO123"
SLOW = "https://lento.exemplo.invalid/cfg-SEGREDO456"
BROKEN = "https://quebrado.exemplo.invalid/cfg-SEGREDO789"
ROW = {"type": "movie", "id": "filmes", "name": "Filmes", "section": "movie"}


def eventually(check: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not check():
        assert time.monotonic() < deadline, "não aconteceu a tempo"
        time.sleep(0.005)


class Net:
    """Três addons sintéticos: um responde, um espera ``release``, um falha."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.calls: list[str] = []
        self.timeouts: list[float] = []
        self.max_age: int | None = None
        self.late_error: AddonFetchError | None = None

    def __call__(
        self, url: str, *, limit: int, timeout: float
    ) -> tuple[bytes, int | None]:
        base = next(item for item in (FAST, SLOW, BROKEN) if url.startswith(item))
        if url.endswith("/manifest.json"):
            name = {FAST: "Rápido", SLOW: "Lento", BROKEN: "Quebrado"}[base]
            document: dict[str, Any] = {
                "id": f"org.exemplo.{ {FAST: 'a', SLOW: 'b', BROKEN: 'c'}[base] }",
                "version": "1.0.0",
                "name": name,
                "resources": ["catalog"],
                "types": ["movie"],
                "catalogs": [
                    {
                        "id": "filmes",
                        "type": "movie",
                        "name": "Filmes",
                        "extra": [{"name": "search"}],
                    }
                ],
            }
            return json.dumps(document).encode(), None
        self.calls.append(url)
        self.timeouts.append(timeout)
        if base == BROKEN:
            raise AddonFetchError("http_500")
        if base == SLOW:
            self.release.wait(5)
            if self.late_error:
                raise self.late_error
        metas = [{"id": "tt1", "type": "movie", "name": "Lua"}]
        return json.dumps({"metas": metas}).encode(), self.max_age

    def count(self, base: str) -> int:
        return sum(url.startswith(base) for url in self.calls)


@pytest.fixture
def net() -> Net:
    return Net()


@pytest.fixture
def hub(
    tmp_path: Path, net: Net, monkeypatch: pytest.MonkeyPatch
) -> Iterator[addon_hub.AddonHub]:
    monkeypatch.setitem(addon_hub._TIMEOUTS, "catalog", 0.3)
    registry = AddonRegistry(tmp_path, fetch=net)
    instance = addon_hub.AddonHub(registry, fetch=net, stream_guard=lambda _url: True)
    for base in (FAST, SLOW, BROKEN):
        registry.install(base)
    yield instance
    net.release.set()
    instance.close()


def test_search_names_the_slow_and_the_broken_addon(
    hub: addon_hub.AddonHub, net: Net
) -> None:
    started = time.monotonic()
    found = hub.search("lua")
    assert time.monotonic() - started < 2

    assert [row["addon_name"] for row in found["rows"]] == ["Rápido"]
    assert found["unanswered"] == [
        {
            "addon": "org.exemplo.b",
            "addon_name": "Lento",
            "status": "timeout",
            "reason": "demorou a responder",
            "pending": True,
            "catalogs": [ROW],
        },
        {
            "addon": "org.exemplo.c",
            "addon_name": "Quebrado",
            "status": "http_500",
            "reason": "respondeu com erro",
            "pending": False,
            "catalogs": [ROW],
        },
    ]
    assert "SEGREDO" not in json.dumps(found) and "https://" not in json.dumps(
        found["unanswered"]
    )


def test_late_catalog_finishes_in_background_and_enters_the_cache(
    hub: addon_hub.AddonHub, net: Net
) -> None:
    # ``no-store``: sem o cache mínimo, a resposta atrasada se perderia.
    net.max_age = 0
    late = hub.catalog("org.exemplo.b", "movie", "filmes")
    assert late["ok"] is False and late["items"] == []
    assert late["addon"]["status"] == "timeout"
    assert [entry["pending"] for entry in late["unanswered"]] == [True]
    assert net.timeouts == [addon_late.BACKGROUND_TIMEOUT_SECONDS]

    net.release.set()
    cache = hub.registry.cache_dir("org.exemplo.b")
    eventually(lambda: bool(list(cache.glob("*.json"))))
    page = hub.catalog("org.exemplo.b", "movie", "filmes")
    assert [item["name"] for item in page["items"]] == ["Lua"]
    assert page["unanswered"] == []
    assert net.count(SLOW) == 1

    # Quem responde no prazo continua mandando no próprio cache.
    hub.catalog("org.exemplo.a", "movie", "filmes")
    hub.catalog("org.exemplo.a", "movie", "filmes")
    assert net.count(FAST) == 2


def test_retry_joins_the_request_in_progress(
    hub: addon_hub.AddonHub, net: Net, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert hub.catalog("org.exemplo.b", "movie", "filmes")["ok"] is False
    monkeypatch.setitem(addon_hub._TIMEOUTS, "catalog", 5.0)
    with ThreadPoolExecutor(2) as readers:
        retries = [
            readers.submit(
                hub.catalog,
                "org.exemplo.b",
                "movie",
                "filmes",
                owned=lambda _type, _ids, own=own: own,
            )
            for own in ({"tt1"}, set())
        ]
        (job,) = hub._late._jobs.values()
        eventually(lambda: job.waiters == 2)
        net.release.set()
        pages = [retry.result(timeout=5) for retry in retries]
    assert [page["items"][0]["source"] for page in pages] == ["own", "none"]
    assert net.count(SLOW) == 1


def test_late_failure_is_recorded_and_the_next_read_asks_again(
    hub: addon_hub.AddonHub, net: Net
) -> None:
    net.late_error = AddonFetchError("network")
    hub.catalog("org.exemplo.b", "movie", "filmes")
    assert hub.registry.get("org.exemplo.b").failures == 0
    net.release.set()
    eventually(lambda: hub.registry.get("org.exemplo.b").failures == 1)
    eventually(lambda: not hub._late._jobs)

    failed = hub.catalog("org.exemplo.b", "movie", "filmes")
    assert failed["unanswered"][0]["reason"] == "não foi possível conectar"
    assert net.count(SLOW) == 2


def test_addon_removed_while_answering_leaves_no_cache(
    hub: addon_hub.AddonHub, net: Net
) -> None:
    hub.catalog("org.exemplo.b", "movie", "filmes")
    cache = hub.registry.cache_dir("org.exemplo.b")
    hub.registry.remove("org.exemplo.b")
    net.release.set()
    eventually(lambda: not hub._late._jobs)
    assert not cache.exists()


def test_paused_addon_is_named_in_the_rows(
    hub: addon_hub.AddonHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert hub.catalogs()["unanswered"] == []
    monkeypatch.setattr(addon_registry, "FAILURE_WINDOW_SECONDS", -1)
    for _ in range(addon_registry.FAILURES_TO_OPEN):
        hub.registry.record_failure("org.exemplo.c", "http_500")

    listed = hub.catalogs()
    assert [row["addon_name"] for row in listed["catalogs"]] == ["Rápido", "Lento"]
    assert listed["unanswered"] == [
        {
            "addon": "org.exemplo.c",
            "addon_name": "Quebrado",
            "status": "circuit",
            "reason": "em pausa após falhas seguidas",
            "pending": False,
            "catalogs": [ROW],
        }
    ]


def test_background_slots_are_limited_and_the_queue_is_dropped() -> None:
    jobs = addon_late.LateJobs(slots=1)
    release = threading.Event()
    started: list[float] = []

    def work(timeout: float, _late: Callable[[], bool]) -> str:
        started.append(timeout)
        release.wait(5)
        return "ok"

    with ThreadPoolExecutor(2) as pool:
        first = jobs.start(pool, "a", work, 8.0)
        eventually(lambda: len(started) == 1)
        second = jobs.start(pool, "b", work, 8.0)
        eventually(lambda: len(started) == 2)
        queued = jobs.start(pool, "c", work, 8.0)
        shared = jobs.start(pool, "d", work, 8.0)
        assert jobs.start(pool, "d", work, 8.0) is shared
        # Só o primeiro ganhou o prazo longo e segue depois da desistência.
        assert started == [addon_late.BACKGROUND_TIMEOUT_SECONDS, 8.0]
        assert jobs.give_up(first) is True
        assert jobs.give_up(second) is False
        assert jobs.give_up(queued) is False
        assert queued.future.cancelled()
        # Outro leitor ainda espera por este: não é cancelado.
        jobs.give_up(shared)
        assert not shared.future.cancelled()
        release.set()
        assert shared.future.result(timeout=5) == "ok"
    assert len(started) == 3 and jobs._jobs == {}


def test_a_finished_job_is_not_reused_nor_forgets_its_successor() -> None:
    jobs = addon_late.LateJobs()
    with ThreadPoolExecutor(1) as pool:
        old = jobs.start(pool, "a", lambda _timeout, _late: 1, 1.0)
        assert old.future.result(timeout=5) == 1
        eventually(lambda: not jobs._jobs)
        # O aviso de fim ainda não rodou e já há outro pedido no lugar.
        jobs._jobs["a"] = old
        new = jobs.start(pool, "a", lambda _timeout, _late: 2, 1.0)
        assert new is not old and new.future.result(timeout=5) == 2
        successor = addon_late.Job()
        jobs._jobs["a"] = successor
        jobs._forget("a", old)
        assert jobs._jobs == {"a": successor}
