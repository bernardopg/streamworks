"""AUD-54: a ronda retoma a demanda dos aparelhos, sem renová-la sozinha."""

import json
import os
import threading

import pytest
import control_room_server as crs


@pytest.fixture
def clock(monkeypatch):
    now = [1_800_000_000]
    monkeypatch.setattr(crs.time, "time", lambda: now[0])
    monkeypatch.setattr(
        crs.ChannelStore, "_sync", lambda self: setattr(self, "_run_id", "novo")
    )
    monkeypatch.setattr(
        crs.ChannelStore,
        "_build_catalog_v2",
        lambda self: {"run_id": "novo", "countries": frozenset(("BR", "US", "PT"))},
    )
    monkeypatch.setattr(
        crs, "_catalog_v2_scoped_generation", lambda base, country: {"country": country}
    )
    return now


def test_restart_warms_before_first_wait(clock, monkeypatch, capsys):
    crs.ChannelStore().published_catalog_v2_scoped("BR")
    store = crs.ChannelStore()
    stop = threading.Event()
    monkeypatch.setattr(crs, "_server_shutting_down", stop)
    monkeypatch.setattr(stop, "wait", lambda interval: True)
    crs._catalog_v2_warm_loop(store)
    assert "pela ronda: run novo, escopo BR" in capsys.readouterr().err
    assert store.published_catalog_v2_scoped("BR") == {"country": "BR"}
    assert capsys.readouterr().err == ""


def test_restart_full_only(clock):
    crs.ChannelStore().published_catalog_v2()
    store = crs.ChannelStore()
    assert store.warm_catalog_v2()
    assert not store._v2_scoped


def test_round_does_not_extend_expiry(clock):
    crs.ChannelStore().published_catalog_v2_scoped("BR")
    clock[0] += 7 * 86400
    store = crs.ChannelStore()
    assert store.warm_catalog_v2()
    assert ("novo", "BR") in store._v2_scoped
    clock[0] += 1
    store._v2_scoped.clear()
    assert store.warm_catalog_v2()
    assert not store._v2_scoped
    restarted = crs.ChannelStore()
    assert restarted.warm_catalog_v2()
    assert not restarted._v2_scoped


def test_unasked_v2_stops_being_rebuilt(clock):
    crs.ChannelStore().published_catalog_v2()
    clock[0] += 30 * 86400
    store = crs.ChannelStore()
    assert store.warm_catalog_v2()
    clock[0] += 1
    assert not store.warm_catalog_v2()
    assert not crs.ChannelStore().warm_catalog_v2()
    # Um aparelho antigo que volta religa a ronda.
    store.published_catalog_v2()
    assert crs.ChannelStore().warm_catalog_v2()


def test_v3_country_stays_in_the_package_without_reviving_v2(clock):
    store = crs.ChannelStore()
    store.remember_catalog_country("BR")
    clock[0] += 6 * 86400
    store.remember_catalog_country("BR")
    clock[0] += 6 * 86400
    asked, countries = crs._read_v2_state()
    assert (asked, list(countries)) == (0, ["BR"])
    assert not store.warm_catalog_v2()
    assert not crs.ChannelStore().warm_catalog_v2()


@pytest.mark.parametrize("asked", [None, "ontem", True, -1, 1_800_000_001])
def test_state_without_a_valid_request_time(clock, asked):
    crs.atomic_write_json(
        crs.CATALOG_V2_STATE_PATH,
        {"requested": True, "requested_at": asked, "countries": {}},
    )
    assert crs._read_v2_state() == (0, {})


def test_state_from_the_previous_version_uses_the_file_time(clock):
    path = crs.CATALOG_V2_STATE_PATH
    crs.atomic_write_json(path, {"requested": True, "countries": {}})
    os.utime(path, (clock[0] - 60, clock[0] - 60))
    assert crs._read_v2_state()[0] == clock[0] - 60
    assert crs.ChannelStore().warm_catalog_v2()


@pytest.mark.parametrize(
    "raw",
    [b"{", b"\xff", b"[]", b'{"requested":1}', b'{"requested":true,"countries":[]}'],
)
def test_invalid_state(clock, raw):
    path = crs.CATALOG_V2_STATE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    assert not crs.ChannelStore().warm_catalog_v2()


def test_restore_newest_valid_only(clock):
    now = clock[0]
    crs.atomic_write_json(
        crs.CATALOG_V2_STATE_PATH,
        {
            "requested": True,
            "countries": {
                "PT": now - 1,
                "BR": now - 3,
                "US": now - 2,
                "XX": now + 1,
                "ZZZ": now,
                "FR": "bad",
                "JP": True,
            },
        },
    )
    store = crs.ChannelStore()
    assert store.warm_catalog_v2()
    assert list(store._v2_scoped) == [("novo", "US"), ("novo", "PT")]


def test_writes_throttled_and_retried_outside_lock(clock, monkeypatch):
    store = crs.ChannelStore()
    path = crs.CATALOG_V2_STATE_PATH
    write = crs.atomic_write_json
    calls = []

    def save(target, payload):
        assert not store._lock.locked()
        calls.append(target)
        if len(calls) == 1:
            raise OSError
        write(target, payload)

    monkeypatch.setattr(crs, "atomic_write_json", save)
    assert store.published_catalog_v2()
    assert not path.exists()
    store.published_catalog_v2_scoped("BR")
    count = len(calls)
    clock[0] += 60
    store.published_catalog_v2_scoped("BR")
    assert len(calls) == count
    clock[0] += 6 * 3600
    store.published_catalog_v2_scoped("BR")
    # A hora do pedido v2 e a do país vencem juntas e são gravadas em separado.
    assert len(calls) == count + 2
    assert json.loads(path.read_text())["countries"] == {"BR": clock[0]}


def test_build_publishes_before_unlock(clock):
    store = crs.ChannelStore()
    published = []

    class ObserveUnlock:
        def __enter__(self):
            pass

        def __exit__(self, *args):
            published.append((list(store._v2_generations), list(store._v2_scoped)))

    store._v2_build_lock = ObserveUnlock()
    store.published_catalog_v2_scoped("BR")
    assert published == [(["novo"], []), (["novo"], [("novo", "BR")])]


def test_idle_release_preserves_warmed_caches(clock, monkeypatch, capsys):
    crs.ChannelStore().published_catalog_v2_scoped("BR")
    store = crs.ChannelStore()
    store._loaded = True
    store._used_at = crs.time.monotonic() - crs.STORE_IDLE_SECONDS - 1
    monkeypatch.setattr(crs, "_active_channel_index", lambda: object())
    monkeypatch.setattr(crs, "_free_memory", lambda: None)
    assert store.warm_catalog_v2()
    assert store.release_idle()
    capsys.readouterr()
    assert store.published_catalog_v2_scoped("BR") == {"country": "BR"}
    assert not store._loaded
    assert capsys.readouterr().err == ""
