"""Sequências aleatórias sobre o documento de preferências (ADD-11).

A invariante: favorito e progresso só somem por ação explícita da pessoa ou pela
poda documentada. Cada sequência mistura importação, clientes antigos e novos,
favorito em espera, falha de escrita e volta para a 1.28.0, com os limites
reduzidos para o documento viver perto deles.
"""

from __future__ import annotations

import json
import random

import hub_preferences
import library_transfer
import pytest
import watch_progress
from addon_registry import AddonRegistry
from support import hub_preferences_1_28 as old_server

LIMIT = 1_500
MAX_FAVORITES = 12
STEPS = 60


class World:
    """O servidor de verdade e, ao lado, o que a pessoa espera encontrar."""

    def __init__(self, path, monkeypatch, seed: int) -> None:
        self.path = path
        self.random = random.Random(seed)
        self.registry = AddonRegistry(path)
        # Marcas de 12 algarismos no começo: a primeira gravação ganha um.
        self.now = 999_999_990_000
        self.favorites: set[str] = set()
        #: Título -> marca mais nova que alguém gravou; ``None`` se foi excluído.
        self.progress: dict[str, tuple[int, bool]] = {}
        self.fail_after = -1
        self.done: list[str] = []
        #: O que a última ação desmarcou: só isso pode sumir se ela falhar.
        self.removing: set[str] = set()
        self.failures = 0
        replace = hub_preferences.os.replace

        def flaky(source, target):
            if self.fail_after == 0:
                raise OSError("disco cheio")
            self.fail_after -= 1
            replace(source, target)

        monkeypatch.setattr(hub_preferences.os, "replace", flaky)
        monkeypatch.setattr(hub_preferences, "_now_ms", lambda: self.now)
        monkeypatch.setattr(library_transfer.time, "time", lambda: self.now / 1000)

        if seed % 2:
            self.start_at_the_edge()

    def start_at_the_edge(self) -> None:
        """Um favorito a mais cabe, ou não, por um ou dois bytes.

        A marca salva tem 12 algarismos e a próxima terá 13.
        """
        self.now = 999_999_999_999
        document = {**hub_preferences.empty(), "updated_at": self.now}
        del document["progress"]
        document["favorites"] = [self.favorite("c0")]
        self.favorites = {"c0"}
        entry = library_transfer._favorite(self.favorite("c1"))
        (listed,), _ = library_transfer.resolve([entry], self.always, lambda _: None)
        padded = {
            **document,
            "history": [""],
            "favorites": [*document["favorites"], listed],
        }
        used = len(json.dumps(padded, ensure_ascii=False).encode())
        spare = self.random.randrange(4)
        document["history"] = ["h" * (LIMIT - used - spare)]
        hub_preferences.save(self.path, document)
        self.now += 1
        self.import_file(["c1"])

    def always(self, keys):
        url = "https://tv.example.test/"
        return {k: {"key": k, "primary": {"id": k, "url": url + k}} for k in keys}

    # -- o que existe -------------------------------------------------------

    def document(self):
        return hub_preferences.load(self.path)

    def held(self) -> set[str]:
        entries = [*self.document()["favorites"], *hub_preferences.parked(self.path)]
        return {entry["key"] for entry in entries}

    def groups(self, keys):
        """Metade dos canais está no catálogo, e ele muda com o tempo."""
        return {
            key: {
                "key": key,
                "primary": {"id": key, "url": f"https://tv.example.test/{key}"},
            }
            for key in keys
            if (int(key[1:]) + self.now // 50_000) % 2
        }

    def favorite(self, key: str):
        size = self.random.choice((0, 10, 400))
        url = f"https://tv.example.test/{key}"
        return {
            "key": key,
            "channel": {"id": key, "title": "t" * min(size, 200), "url": url},
            "addedAt": 1,
        }

    def point(self):
        duration = 100
        return {
            "updated_at": self.now,
            "position": self.random.randint(1, 99),
            "duration": duration,
            "title": "ç" * self.random.choice((0, 20, 200)),
        }

    # -- ações ---------------------------------------------------------------

    def import_file(self, only: list[str] | None = None) -> None:
        keys = only or [f"c{self.random.randrange(40)}" for _ in range(3)]
        titles = {f"vod_{self.random.randrange(30)}": self.point() for _ in range(2)}
        summary = library_transfer.import_document(
            self.path,
            self.registry,
            {
                "format": "streamworks-library",
                "version": 1,
                "favorites": [self.favorite(key) for key in keys],
                "progress": titles,
            },
            apply=True,
            groups=self.always if only else self.groups,
            vod_item=lambda _key: None,
        )
        # O resumo não mente: ou entrou, ou foi contado como excedente.
        missing = set(keys) - self.held()
        assert len(missing) == summary["favorites"]["over_limit"]
        self.favorites |= set(keys) - missing
        left = {key for key in titles if key not in self.document()["progress"]}
        assert len(left) <= summary["progress"]["over_limit"]
        for key in titles.keys() - left:
            self.progress[key] = (self.now, False)

    def new_hub(self) -> None:
        """Hub atual: lê, às vezes demora, muda um favorito e manda a revisão."""
        document = self.document()
        seen = hub_preferences.revision(document)
        if self.random.random() < 0.4:
            self.old_hub()  # outro aparelho grava entre a leitura e o envio
        favorites = list(document["favorites"])
        added, removed = self.change(favorites)
        try:
            saved, _ = hub_preferences.save(
                self.path,
                {
                    "updated_at": max(self.now, document["updated_at"] + 1),
                    "favorites": favorites,
                    "history": document["history"],
                    "vod_progress": None,
                },
                seen,
            )
        except hub_preferences.PreferencesError:
            return  # grande demais: recusado por inteiro
        if saved:
            self.favorites = (self.favorites | added) - removed

    def old_hub(self) -> None:
        """Hub 1.28, que acabou de ler: troca a lista e não conhece ``progress``."""
        document = json.loads(json.dumps(self.document()))
        del document["progress"]
        self.write_whole(document)

    def android(self) -> None:
        """Android 1.28: devolve o documento lido e descarta canal sem URL."""
        document = json.loads(json.dumps(self.document()))
        document["favorites"] = [
            entry for entry in document["favorites"] if entry["channel"]["url"]
        ]
        self.write_whole(document)

    def write_whole(self, document) -> None:
        added, removed = self.change(document["favorites"])
        document["updated_at"] = max(self.now, document["updated_at"] + 1)
        try:
            hub_preferences.save(self.path, document)
        except hub_preferences.PreferencesError:
            return
        self.favorites = (self.favorites | added) - removed

    def change(self, favorites) -> tuple[set[str], set[str]]:
        """A ação explícita: marcar ou desmarcar um favorito."""
        if favorites and self.random.random() < 0.3:
            gone = favorites.pop(self.random.randrange(len(favorites)))["key"]
            self.removing.add(gone)
            return set(), {gone}
        key = f"c{self.random.randrange(40)}"
        if len(favorites) >= MAX_FAVORITES or key in self.held():
            return set(), set()
        favorites.insert(0, self.favorite(key))
        return {key}, set()

    def watch(self) -> None:
        key = f"vod_{self.random.randrange(30)}"
        if self.random.random() < 0.2:
            record = {"updated_at": self.now, "deleted": True}
        else:
            record = self.point()
        hub_preferences.merge_progress(self.path, {key: record})
        self.progress[key] = (self.now, "deleted" in record)

    def release(self) -> None:
        library_transfer.release(self.path, self.groups, lambda _key: None)

    def interrupted(self) -> None:
        """Qualquer ação, com o disco falhando na primeira ou na segunda troca."""
        action = self.random.choice(
            (self.import_file, self.new_hub, self.old_hub, self.watch, self.release)
        )
        self.fail_after = self.random.randrange(2)
        favorites, progress = set(self.favorites), dict(self.progress)
        try:
            action()
        except OSError:
            # Falhou no meio: o que havia continua, salvo o que a ação desmarcou.
            self.failures += 1
            self.favorites = favorites - (self.removing - self.held())
            records = self.document()["progress"]
            for key, (stamp, _) in progress.items():
                if key in records and records[key]["updated_at"] > stamp:
                    progress[key] = (
                        records[key]["updated_at"],
                        "deleted" in records[key],
                    )
            self.progress = progress
        finally:
            self.fail_after = -1

    def downgrade(self) -> None:
        """A 1.28.0 lê, grava uma mudança, e a versão nova volta."""
        document = old_server.load(self.path)
        visible = set(document["vod_progress"])
        added, removed = self.change(document["favorites"])
        document["updated_at"] = max(self.now, document["updated_at"] + 1)
        try:
            saved, _ = old_server.save(self.path, document)
        except old_server.PreferencesError:
            return
        assert saved
        self.favorites = (self.favorites | added) - removed
        # Documentado: ela só guarda os títulos da cópia legada.
        self.progress = {k: v for k, v in self.progress.items() if k in visible}

    # -- passo e conferência ----------------------------------------------------

    def step(self) -> None:
        self.now += self.random.randrange(1, 9_000)
        self.removing = set()
        action = self.random.choice(
            (
                self.import_file,
                self.new_hub,
                self.old_hub,
                self.android,
                self.watch,
                self.watch,
                self.release,
                self.interrupted,
                self.interrupted,
                self.downgrade,
            )
        )
        self.done.append(action.__name__)
        action()
        self.verify()

    def verify(self) -> None:
        trail = " > ".join(self.done[-6:])
        document = self.document()
        listed = [entry["key"] for entry in document["favorites"]]
        assert self.favorites <= self.held(), trail
        assert len(listed) == len(set(listed)), trail
        for key, (stamp, deleted) in self.progress.items():
            record = document["progress"][key]
            assert record["updated_at"] >= stamp, trail
            assert deleted == ("deleted" in record), trail
        # As duas versões leem a mesma lista, e nunca um arquivo vazio.
        previous = old_server.load(self.path)
        assert previous["favorites"] == document["favorites"], trail
        assert previous["updated_at"] == document["updated_at"], trail
        assert not list(self.path.glob(".hub-preferences.*")), trail


@pytest.fixture(autouse=True)
def tight_limits(monkeypatch):
    limits = {**hub_preferences.COLLECTION_LIMITS, "favorites": MAX_FAVORITES}
    for module in (hub_preferences, old_server):
        monkeypatch.setattr(module, "MAX_BYTES", LIMIT)
        monkeypatch.setattr(module, "COLLECTION_LIMITS", limits)
    # A regra da 1.28 tem os números dela; aqui vale o módulo, com os reduzidos.
    monkeypatch.setattr(hub_preferences, "_readable_by_1_28", readable)
    # Sem poda por número: 30 títulos cabem, e os nomes disputam o espaço.
    monkeypatch.setattr(watch_progress, "MAX_BYTES", 9_000)


def readable(document) -> bool:
    try:
        old_server.validate(document)
    except old_server.PreferencesError:
        return False
    return True


@pytest.mark.parametrize("seed", range(40))
def test_favorites_and_progress_survive_any_sequence(
    tmp_path, monkeypatch, seed
) -> None:
    world = World(tmp_path, monkeypatch, seed)
    for _ in range(STEPS):
        world.step()


def test_the_sequences_reach_the_cases_that_matter(tmp_path, monkeypatch) -> None:
    """Sem isto, a invariante poderia passar por nunca chegar perto dos limites."""
    failures = full = near = waiting = 0
    for seed in range(12):
        folder = tmp_path / str(seed)
        folder.mkdir()
        with monkeypatch.context() as patch:
            world = World(folder, patch, seed)
            for _ in range(STEPS):
                world.step()
                document = world.document()
                rest = {**document, "vod_progress": {}}
                del rest["progress"]
                size = len(json.dumps(rest, ensure_ascii=False).encode())
                full += len(document["favorites"]) == MAX_FAVORITES
                near += LIMIT - 300 < size
                waiting += bool(hub_preferences.parked(folder))
            failures += world.failures
    assert min(failures, full, near, waiting) > 5, (failures, full, near, waiting)
