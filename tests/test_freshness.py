"""AUD-10: o host vigia a idade do que serve e avisa quando para de chegar."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

import control_room_server as crs
import freshness
from test_control_room_http_contracts import request, server_for

NOW = 1_800_000_000.0


def _touch(root: Path, relative: str, age_hours: float) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    stamp = NOW - age_hours * 3600
    os.utime(path, (stamp, stamp))


def _fresh(root: Path) -> None:
    for check in freshness.CHECKS:
        _touch(root, check.relative, 0.5)


def test_everything_fresh_is_ok(tmp_path: Path) -> None:
    _fresh(tmp_path)
    report = freshness.evaluate(tmp_path, NOW, env={})
    assert report["ok"] is True
    assert [c["name"] for c in report["checks"]] == [
        "publicacao",
        "canais",
        "guia",
        "vod",
    ]
    assert report["checks"][0]["age_hours"] == 0.5


def test_stale_and_missing_files_fail(tmp_path: Path) -> None:
    _fresh(tmp_path)
    # Laptop desligado: o status de publicação parou há 3 h.
    _touch(tmp_path, "data/dashboard/pipeline-status.json", 3)
    (tmp_path / "data/guide/index.json.gz").unlink()

    report = freshness.evaluate(tmp_path, NOW, env={})

    states = {c["name"]: c for c in report["checks"]}
    assert report["ok"] is False
    assert states["publicacao"]["ok"] is False
    assert states["publicacao"]["age_hours"] == 3.0
    assert states["guia"]["age_hours"] is None and states["guia"]["ok"] is False
    assert states["canais"]["ok"] and states["vod"]["ok"]


def test_limits_come_from_env_and_bad_values_fall_back(tmp_path: Path) -> None:
    _fresh(tmp_path)
    _touch(tmp_path, "playlists/current.json", 20)
    tight = {"STREAMWORKS_FRESHNESS_LIVE_HOURS": "12"}
    assert freshness.evaluate(tmp_path, NOW, env=tight)["ok"] is False
    for bad in ("x", "0", "-3"):
        env = {"STREAMWORKS_FRESHNESS_LIVE_HOURS": bad}
        assert freshness.evaluate(tmp_path, NOW, env=env)["ok"] is True


def test_alert_once_per_incident(tmp_path: Path) -> None:
    _fresh(tmp_path)
    _touch(tmp_path, "playlists/current.json", 40)
    sent: list[tuple[str, str, str]] = []

    def notifier(key: str, title: str, body: str) -> None:
        sent.append((key, title, body))

    assert freshness.alert_stale(tmp_path, notifier, NOW) == 1
    assert freshness.alert_stale(tmp_path, notifier, NOW + 600) == 1
    key, title, body = sent[0]
    assert title == "Host servindo catálogo de canais velho"
    assert "40.0 h" in body and "limite 30 h" in body
    # Mesma chave enquanto o arquivo não muda: a outbox entrega uma vez.
    assert sent[1][0] == key
    _touch(tmp_path, "playlists/current.json", 35)
    freshness.alert_stale(tmp_path, notifier, NOW)
    assert sent[2][0] != key
    missing = freshness.alert_text({"label": "guia", "age_hours": None})
    assert "não existe" in missing[1]


def test_notifier_failure_does_not_stop_other_alerts(tmp_path: Path) -> None:
    _touch(tmp_path, "data/dashboard/pipeline-status.json", 5)
    calls: list[str] = []

    def flaky(key: str, title: str, body: str) -> None:
        calls.append(key)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(1, "notify")

    # Quatro velhos (três ausentes): um falha, três saem.
    assert freshness.alert_stale(tmp_path, flaky, NOW) == 3
    assert len(calls) == 4


def test_notify_script_passes_the_event_key(tmp_path: Path) -> None:
    script = tmp_path / "tools" / "ci" / "notify_telegram.sh"
    script.parent.mkdir(parents=True)
    out = tmp_path / "out.txt"
    script.write_text(
        f'#!/usr/bin/env bash\necho "$STREAMWORKS_TELEGRAM_EVENT_KEY|$*" > {out}\n',
        encoding="utf-8",
    )
    script.chmod(0o755)

    freshness.notify_script(tmp_path)("freshness:x:1", "Título", "Corpo")

    assert (
        out.read_text(encoding="utf-8").strip() == "freshness:x:1|--warn Título Corpo"
    )


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        (
            {
                "STREAMWORKS_BACKEND_MODE": "docker-local",
                "TELEGRAM_BOT_TOKEN": "t",
                "TELEGRAM_CHAT_ID": "c",
            },
            True,
        ),
        ({"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "c"}, False),
        ({"STREAMWORKS_BACKEND_MODE": "docker-local"}, False),
        (
            {
                "STREAMWORKS_BACKEND_MODE": "docker-local",
                "TELEGRAM_BOT_TOKEN": "t",
                "TELEGRAM_CHAT_ID": "c",
                "STREAMWORKS_FRESHNESS_ALERTS": "0",
            },
            False,
        ),
    ],
)
def test_alerts_only_on_the_publish_host(env: dict, expected: bool) -> None:
    assert freshness.alerts_enabled(env) is expected


def test_alert_loop_checks_after_each_interval(tmp_path: Path) -> None:
    stop = threading.Event()
    seen = threading.Event()

    def notifier(key: str, title: str, body: str) -> None:
        seen.set()
        stop.set()

    thread = freshness.start_alert_loop(
        tmp_path, stop, interval=0.01, notifier=notifier
    )
    assert seen.wait(2)
    thread.join(2)
    assert not thread.is_alive()


def test_alert_loop_asks_each_time_if_alerts_are_on(tmp_path: Path) -> None:
    stop = threading.Event()
    answers = iter([False, True])
    sent: list[str] = []

    def notifier(key: str, title: str, body: str) -> None:
        sent.append(key)
        stop.set()

    thread = freshness.start_alert_loop(
        tmp_path,
        stop,
        interval=0.01,
        notifier=notifier,
        enabled=lambda: next(answers),
    )
    thread.join(2)
    assert not thread.is_alive() and sent and next(answers, None) is None


def test_freshness_route_returns_503_when_stale(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "ROOT", tmp_path)
    monkeypatch.setattr(freshness.time, "time", lambda: NOW)
    _fresh(tmp_path)
    with server_for() as (port, _store):
        status, _headers, body = request(port, "GET", "/api/freshness")
        assert status == 200 and json.loads(body)["ok"] is True
        _touch(tmp_path, "playlists/vod-current.json", 24 * 10)
        status, _headers, body = request(port, "GET", "/api/freshness")
        assert status == 503
        assert json.loads(body)["checks"][3]["ok"] is False
