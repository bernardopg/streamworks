"""Progresso por título: mesclagem, relógio, exclusão, poda e cliente antigo."""

from __future__ import annotations

import json
import threading

import hub_preferences
import pytest
import watch_progress as wp
from hypothesis import given
from hypothesis import strategies as st

NOW = 1_800_000_000_000

records = st.one_of(
    st.fixed_dictionaries(
        {
            # Poucas marcas de propósito: o empate é o caso difícil.
            "updated_at": st.integers(0, 4),
            "position": st.integers(0, 3).map(float),
            "duration": st.just(100.0),
            "finished": st.booleans(),
        },
        optional={"title": st.sampled_from(["Lua", "Maré"])},
    ),
    st.integers(0, 4).map(lambda stamp: {"updated_at": stamp, "deleted": True}),
)
maps = st.dictionaries(st.sampled_from(["vod_a", "vod_b", "addon:movie:tt1"]), records)


def point(stamp: int, position: float = 60, **extra):
    return {"updated_at": stamp, "position": position, "duration": 100, **extra}


@given(maps, maps)
def test_merge_is_commutative(a, b) -> None:
    assert wp.merge(a, b) == wp.merge(b, a)


@given(maps, maps, maps)
def test_merge_is_associative(a, b, c) -> None:
    assert wp.merge(wp.merge(a, b), c) == wp.merge(a, wp.merge(b, c))


@given(maps, maps)
def test_merge_is_idempotent_and_loses_no_title(a, b) -> None:
    merged = wp.merge(a, b)
    assert wp.merge(a, a) == a
    assert wp.merge(merged, b) == merged
    assert merged.keys() == a.keys() | b.keys()
    for key, record in merged.items():
        stamps = [side[key]["updated_at"] for side in (a, b) if key in side]
        assert record["updated_at"] == max(stamps)


@given(maps)
def test_clean_keeps_valid_records_as_they_are(a) -> None:
    assert wp.clean(a) == a
    assert wp.clean(json.loads(json.dumps(a))) == a


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20),
    lambda s: (
        st.lists(s, max_size=3)
        | st.dictionaries(
            st.sampled_from(["updated_at", "position", "duration", "ids", "logo", "x"]),
            s,
            max_size=6,
        )
    ),
    max_leaves=20,
)


@given(json_values)
def test_clean_never_fails_and_never_keeps_unknown_fields(raw) -> None:
    for record in wp.clean({"vod_a": raw}).values():
        assert "x" not in record
        json.dumps(record, allow_nan=False)


def test_newest_wins_per_title_not_per_document() -> None:
    phone = {"vod_a": point(10, 30), "vod_b": point(50, 80)}
    tv = {"vod_a": point(20, 70), "vod_b": point(40, 10)}
    merged = wp.merge(phone, tv)
    assert merged["vod_a"]["position"] == 70
    assert merged["vod_b"]["position"] == 80


def test_clock_ahead_does_not_win_forever() -> None:
    ahead = wp.receive({}, {"vod_a": point(NOW + 86_400_000, 10)}, NOW)
    assert ahead["vod_a"]["updated_at"] == NOW
    # Minutos depois, outro aparelho com o relógio certo vence.
    later = wp.receive(ahead, {"vod_a": point(NOW + 60_000, 90)}, NOW + 60_000)
    assert later["vod_a"]["position"] == 90


def test_small_clock_difference_is_kept() -> None:
    near = NOW + wp.FUTURE_TOLERANCE_MS
    assert wp.receive({}, {"a": point(near)}, NOW)["a"]["updated_at"] == near


def test_stored_future_loses_to_a_write_that_arrives_now() -> None:
    """O relógio do servidor esteve adiantado e foi corrigido."""
    stored = {"a": point(NOW + 9_000_000, 10)}
    merged = wp.receive(stored, {"a": point(NOW + 9_000_001, 50)}, NOW)
    assert merged["a"]["position"] == 50
    assert merged["a"]["updated_at"] == NOW


def test_deleted_title_does_not_come_back() -> None:
    deleted = wp.receive(
        {"a": point(10)}, {"a": {"updated_at": 20, "deleted": True}}, NOW
    )
    again = wp.receive(deleted, {"a": point(15, 90)}, NOW)
    assert again["a"] == {"updated_at": 20, "deleted": True}
    assert wp.active(again) == {}
    # Assistir de novo, depois da exclusão, vale.
    assert wp.receive(again, {"a": point(30)}, NOW)["a"]["position"] == 60


def test_prune_drops_old_tombstones_and_the_oldest_titles() -> None:
    old = NOW - wp.TOMBSTONE_MS - 1
    progress = {
        "velha": {"updated_at": old, "deleted": True},
        "nova": {"updated_at": NOW, "deleted": True},
        "titulo-antigo": point(old),
    }
    assert set(wp.prune(progress, NOW)) == {"nova", "titulo-antigo"}

    many = {f"vod_{index}": point(index) for index in range(wp.MAX_TITLES + 5)}
    kept = wp.prune(many, NOW)
    assert len(kept) == wp.MAX_TITLES
    assert "vod_4" not in kept and "vod_5" in kept


def test_prune_respects_the_byte_limit() -> None:
    heavy = {
        f"vod_{index}": point(index, title="ç" * 200, series_title="ã" * 200)
        for index in range(wp.MAX_TITLES)
    }
    kept = wp.prune(wp.clean(heavy), NOW)
    size = len(json.dumps(kept, ensure_ascii=False).encode())
    assert wp.MAX_BYTES * 0.95 < size <= wp.MAX_BYTES
    assert f"vod_{wp.MAX_TITLES - 1}" in kept and "vod_0" not in kept


@pytest.mark.parametrize(
    "raw",
    [
        None,
        {},
        {"updated_at": True, "position": 1, "duration": 9},
        {"updated_at": -1, "position": 1, "duration": 9},
        {"updated_at": 1, "position": float("nan"), "duration": 9},
        {"updated_at": 1, "position": 1, "duration": 0},
        {"updated_at": 1, "position": "1", "duration": 9},
        {"updated_at": 1, "position": 1, "duration": 1e12},
    ],
)
def test_invalid_records_are_refused(raw) -> None:
    assert wp.clean_record(raw) is None


def test_record_never_carries_stream_url_or_credential() -> None:
    record = wp.clean_record(
        point(
            1,
            url="https://painel.example.test/movie/usuario/senha/1.mp4",
            headers={"Authorization": "senha"},
            title="Lua\n",
            kind="movie",
            logo="https://u:senha@img.example.test/a.jpg",
            series_id="https://painel.example.test/senha",
            ids=["vod_b", "http://x/senha", 7],
            imdb="tt1234567",
            tmdb=603,
            season=1,
        )
    )
    assert record is not None and "senha" not in json.dumps(record)
    assert record["title"] == "Lua " and record["ids"] == ["vod_b"]
    assert (record["imdb"], record["tmdb"], record["season"]) == ("tt1234567", 603, 1)


@pytest.mark.parametrize(
    ("logo", "kept"),
    [
        ("https://img.example.test/a.jpg", True),
        ("https://img.example.test/a.jpg?token=1", False),
        ("ftp://img.example.test/a.jpg", False),
        ("https://[", False),
        ("https://img.example.test/\n", False),
        ("https://img.example.test/" + "a" * 400, False),
        (3, False),
    ],
)
def test_logo(logo, kept) -> None:
    assert wp.safe_logo(logo) == (logo if kept else "")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("vod:vod_a", "vod_a"),
        ("addon:episode:tt1:1:2", "addon:episode:tt1:1:2"),
        ("http://x", ""),
        ("a\x00", ""),
        ("\ud800", ""),
        ("", ""),
        ("a" * 257, ""),
        (1, ""),
    ],
)
def test_title_id(raw, expected) -> None:
    assert wp.safe_id(raw) == expected


def test_same_title_with_and_without_the_old_prefix() -> None:
    assert wp.clean({"vod:vod_a": point(5, 90), "vod_a": point(2, 10)}) == {
        "vod_a": {**point(5, 90), "finished": False}
    }


# -- documento -------------------------------------------------------------


@pytest.fixture
def clock(monkeypatch):
    current = [NOW]
    monkeypatch.setattr(hub_preferences, "_now_ms", lambda: current[0])
    return current


def legacy(stamp: int, position: float = 60, key: str = "vod_a"):
    return {
        "channel": {
            "id": key,
            "title": "Lua",
            "url": "https://painel.example.test/movie/usuario/senha/1.mp4",
            "logo": "https://img.example.test/lua.jpg",
            "catalog": {"kind": "movie"},
            "source_ids": ["vod_b"],
        },
        "position": position,
        "duration": 100,
        "updatedAt": stamp,
    }


def test_stale_document_still_delivers_its_progress(tmp_path, clock) -> None:
    hub_preferences.save(tmp_path, {"updated_at": 50, "favorites": [{"key": "globo"}]})
    saved, current = hub_preferences.save(
        tmp_path, {"updated_at": 10, "progress": {"vod_a": point(NOW)}}
    )
    # Favoritos atrasados não valem; o filme visto agora vale.
    assert saved is False
    assert current["favorites"] == [{"key": "globo"}]
    assert current["progress"]["vod_a"]["position"] == 60
    assert hub_preferences.load(tmp_path) == current


def test_client_that_ignores_progress_erases_nothing(tmp_path, clock) -> None:
    hub_preferences.save(
        tmp_path, {"updated_at": 1, "progress": {"addon:movie:tt1234567": point(NOW)}}
    )
    saved, current = hub_preferences.save(
        tmp_path, {"updated_at": 2, "favorites": [], "history": [], "vod_progress": {}}
    )
    assert saved is True
    assert current["progress"]["addon:movie:tt1234567"]["position"] == 60


def test_document_from_before_the_field_is_converted(tmp_path, clock) -> None:
    path = hub_preferences.path_for(tmp_path)
    path.write_text(
        json.dumps({"updated_at": 1, "vod_progress": {"vod:vod_a": legacy(9), "x": 3}})
    )
    document = hub_preferences.load(tmp_path)
    assert document["progress"] == {
        "vod_a": {
            "updated_at": 9,
            "position": 60.0,
            "duration": 100.0,
            "finished": False,
            "kind": "movie",
            "title": "Lua",
            "logo": "https://img.example.test/lua.jpg",
            "ids": ["vod_b"],
        }
    }
    # Para o Hub antigo o título volta sem a URL, que ele busca pelo id.
    old = document["vod_progress"]["vod_a"]
    assert old["channel"]["url"] == "" and old["channel"]["source_ids"] == ["vod_b"]
    assert "senha" not in json.dumps(document)


def test_old_client_updates_the_title_and_keeps_what_it_does_not_know(
    tmp_path, clock
) -> None:
    known = point(NOW - 100, 10, kind="episode", series_id="serie", season=1, episode=2)
    hub_preferences.save(tmp_path, {"updated_at": 1, "progress": {"vod_a": known}})
    _, current = hub_preferences.save(
        tmp_path, {"updated_at": 2, "vod_progress": {"vod_a": legacy(NOW, 80)}}
    )
    record = current["progress"]["vod_a"]
    assert (record["position"], record["series_id"], record["episode"]) == (
        80,
        "serie",
        2,
    )
    # O reenvio do mesmo ponto e o relógio adiantado não passam por cima.
    for stamp in (NOW, NOW + 10**9):
        _, again = hub_preferences.save(
            tmp_path, {"updated_at": 3, "vod_progress": {"vod_a": legacy(stamp, 5)}}
        )
        assert again["progress"]["vod_a"]["position"] == 80


def test_legacy_view_has_only_unfinished_catalog_titles(tmp_path, clock) -> None:
    progress = {f"vod_{i}": point(NOW - i) for i in range(wp.LEGACY_LIMIT + 3)}
    progress["vod_fim"] = point(NOW, 100, finished=True)
    progress["vod_fora"] = {"updated_at": NOW, "deleted": True}
    progress["addon:movie:tt1234567"] = point(NOW)
    hub_preferences.save(tmp_path, {"updated_at": 1, "progress": progress})
    view = hub_preferences.load(tmp_path)["vod_progress"]
    assert len(view) == wp.LEGACY_LIMIT
    assert "vod_0" in view and not view.keys() & {"vod_fim", "vod_fora"}


def test_full_documents_still_accept_favorites(tmp_path, clock) -> None:
    """O progresso tem limite próprio e não tranca o resto do documento."""
    progress = {
        f"vod_{index}": point(index, title="t" * 200) for index in range(wp.MAX_TITLES)
    }
    hub_preferences.save(tmp_path, {"updated_at": 1, "progress": progress})
    big = [{"key": str(index), "x": "x" * 2000} for index in range(500)]
    saved, _ = hub_preferences.save(tmp_path, {"updated_at": 2, "favorites": big})
    document = hub_preferences.load(tmp_path)
    assert saved and len(document["favorites"]) == 500
    assert len(document["progress"]) > 500
    with pytest.raises(hub_preferences.PreferencesError, match="1 MiB"):
        hub_preferences.validate({"vod_progress": {"a": "x" * 1_100_000}})


def test_progress_only_write(tmp_path, clock) -> None:
    hub_preferences.save(tmp_path, {"updated_at": 7, "favorites": [{"key": "globo"}]})
    sent = {"vod_a": point(NOW + 10**9), "http://ruim": point(1)}
    answer = hub_preferences.merge_progress(tmp_path, sent)
    assert answer == {"vod_a": {**point(NOW), "finished": False}}
    document = hub_preferences.load(tmp_path)
    # Os favoritos e a marca do documento não mudam.
    assert document["updated_at"] == 7 and document["favorites"] == [{"key": "globo"}]
    # Atrasado: recebe de volta o registro mais novo.
    clock[0] += 5
    assert hub_preferences.merge_progress(tmp_path, {"vod_a": point(1, 5)}) == answer
    assert wp.from_legacy({"http://x": legacy(1), "a": {"channel": 1}}, {}, NOW) == {}
    for bad in ([], None, {str(i): point(1) for i in range(wp.MAX_TITLES + 1)}):
        with pytest.raises(hub_preferences.PreferencesError, match="progress"):
            hub_preferences.merge_progress(tmp_path, bad)


def test_simultaneous_devices_lose_nothing(tmp_path) -> None:
    def device(name: str) -> None:
        for index in range(15):
            hub_preferences.merge_progress(
                tmp_path, {f"vod_{name}{index}": point(index)}
            )

    workers = [threading.Thread(target=device, args=(name,)) for name in "abcd"]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert len(hub_preferences.load(tmp_path)["progress"]) == 60


def test_android_echo_with_an_old_copy_changes_no_progress(tmp_path, clock) -> None:
    """O app devolve o documento que leu, com ``progress`` e campos extras intactos."""
    hub_preferences.save(tmp_path, {"updated_at": 1, "progress": {"vod_a": point(10)}})
    read = json.loads(json.dumps(hub_preferences.load(tmp_path)))
    hub_preferences.merge_progress(
        tmp_path,
        {"vod_a": point(NOW, 90), "vod_b": {"updated_at": NOW, "deleted": True}},
    )
    saved, current = hub_preferences.save(
        tmp_path, {**read, "updated_at": 2, "favorites": [{"key": "globo"}]}
    )
    assert saved and current["favorites"] == [{"key": "globo"}]
    assert current["progress"]["vod_a"]["position"] == 90
    assert current["progress"]["vod_b"]["deleted"] is True
