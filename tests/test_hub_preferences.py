"""Preferências pessoais do Hub persistidas no backend."""

from __future__ import annotations

import json
import stat
from http import HTTPStatus

import pytest

import control_room_server as crs
import hub_preferences
from test_control_room_http_contracts import payload, request, server_for


def test_load_returns_empty_document_when_missing_or_corrupted(tmp_path) -> None:
    assert hub_preferences.load(tmp_path) == hub_preferences.empty()
    hub_preferences.path_for(tmp_path).write_text("{", encoding="utf-8")
    assert hub_preferences.load(tmp_path) == hub_preferences.empty()
    hub_preferences.path_for(tmp_path).write_text("[]", encoding="utf-8")
    assert hub_preferences.load(tmp_path) == hub_preferences.empty()


def test_save_is_last_writer_wins_and_private(tmp_path) -> None:
    newer = {"updated_at": 20, "favorites": [{"key": "espn"}], "extra": "x"}
    saved, current = hub_preferences.save(tmp_path, newer)
    assert saved is True
    assert current == {
        "updated_at": 20,
        "favorites": [{"key": "espn"}],
        "history": [],
        "vod_progress": {},
        "progress": {},
    }
    mode = stat.S_IMODE(hub_preferences.path_for(tmp_path).stat().st_mode)
    assert mode == 0o600

    saved, current = hub_preferences.save(tmp_path, {"updated_at": 10})
    assert saved is False and current["favorites"] == [{"key": "espn"}]
    assert hub_preferences.load(tmp_path) == current


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ([], "objeto JSON"),
        ({"updated_at": "ontem"}, "updated_at"),
        ({"updated_at": True}, "updated_at"),
        ({"updated_at": -1}, "updated_at"),
        ({"favorites": {}}, "favorites invalido"),
        ({"vod_progress": []}, "vod_progress invalido"),
        ({"history": [0] * 101}, "history excede 100"),
        ({"favorites": ["x" * 4096] * 300}, "1 MiB"),
    ],
)
def test_validate_rejects_bad_documents(document, message) -> None:
    with pytest.raises(hub_preferences.PreferencesError, match=message):
        hub_preferences.validate(document)


def test_save_cleans_temporary_file_when_write_fails(tmp_path, monkeypatch) -> None:
    def broken_replace(*_args, **_kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(hub_preferences.os, "replace", broken_replace)
    with pytest.raises(OSError, match="disco cheio"):
        hub_preferences.save(tmp_path, {"updated_at": 1})
    assert list(tmp_path.iterdir()) == []


def test_preferences_endpoints_require_control_token(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    document = {"updated_at": 5, "favorites": [{"key": "globo"}]}
    with server_for() as (port, _store):
        assert request(port, "GET", "/api/preferences")[0] == HTTPStatus.UNAUTHORIZED
        assert (
            request(port, "POST", "/api/preferences", {"preferences": document})[0]
            == HTTPStatus.UNAUTHORIZED
        )

        status, _, data = request(
            port, "POST", "/api/preferences", {"preferences": document}, token=True
        )
        assert status == 200 and payload(data)["saved"] is True

        status, headers, data = request(port, "GET", "/api/preferences", token=True)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert payload(data)["preferences"]["favorites"] == [{"key": "globo"}]

        stale = {"preferences": {"updated_at": 1}}
        result = payload(
            request(port, "POST", "/api/preferences", stale, token=True)[2]
        )
        assert result["saved"] is False
        assert result["preferences"]["updated_at"] == 5

        status, _, data = request(
            port, "POST", "/api/preferences", {"preferences": []}, token=True
        )
        assert status == 400 and "objeto" in payload(data)["error"]
    saved = json.loads(hub_preferences.path_for(tmp_path).read_text(encoding="utf-8"))
    assert saved["updated_at"] == 5


def test_workspace_survives_legacy_client(tmp_path):
    import hub_preferences as prefs
    import pytest

    value = {"home": "__live__", "saved": []}
    prefs.save(tmp_path, {"updated_at": 1, "workspace": value})
    prefs.save(tmp_path, {"updated_at": 2})
    assert prefs.load(tmp_path)["workspace"] == value
    for bad in ([], {"huge": "x" * 400000}):
        with pytest.raises(prefs.PreferencesError):
            prefs.validate({"workspace": bad})
