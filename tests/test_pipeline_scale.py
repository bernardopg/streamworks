import contextlib
import http.client
import json
import re
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest
import yaml

from tools.ci import pipeline_scale as scale


def test_fixtures(tmp_path):
    scale.generate(tmp_path, 3, 7)
    original = (tmp_path / "vod.m3u").read_bytes()
    scale.generate(tmp_path, 3, 7)
    assert original == (tmp_path / "vod.m3u").read_bytes()
    assert original.count(b"#EXTINF") == 7
    assert (tmp_path / "live.m3u").read_bytes().count(b"#EXTINF") == 3
    assert len(ET.parse(tmp_path / "guide.xml").findall("programme")) == 3
    with scale.serve(tmp_path, 0, 502, 5, port=0) as address:
        with urlopen(address + "/vod.m3u", timeout=2) as response:
            assert response.read() == original
        with pytest.raises(HTTPError) as error:
            urlopen(address + "/error.m3u", timeout=2)
        error.value.close()
        assert error.value.code == 502
        with urlopen(address + "/short.m3u", timeout=2) as response:
            with pytest.raises(http.client.IncompleteRead) as exc:
                response.read()
            assert len(exc.value.partial) == 5


def test_scale_gate():
    scale.check_peak(999, 1000, 0)
    for peak, events in [(1001, 0), (900, 1), (0, 0)]:
        with pytest.raises(RuntimeError):
            scale.check_peak(peak, 1000, events)


def test_tv_is_only_experimental_image():
    jobs = yaml.safe_load(Path(".github/workflows/ci.yml").read_text())["jobs"]
    job = jobs["android-emulator-smoke"]
    assert job["continue-on-error"] == "${{ matrix.experimental }}"
    assert job["strategy"]["fail-fast"] is False
    assert {
        row["image"]: row["experimental"]
        for row in job["strategy"]["matrix"]["include"]
    } == {
        "system-images;android-24;android-tv;x86": True,
        "system-images;android-34;default;x86_64": False,
    }
    assert "android-emulator-smoke" in jobs["ci-ok"]["needs"]


def test_reject_missing_vod_and_progress(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reports = Path("data/reports/day")
    reports.mkdir(parents=True)
    (reports / "run-scale.json").write_text(
        '{"status":"completed","stages":{"normalize_vod":{}}}'
    )
    playlist = Path("playlists/current/vod-normalized.m3u")
    playlist.parent.mkdir(parents=True)
    playlist.write_text("#EXTM3U\n")
    args = SimpleNamespace(stage="vod", live=1, vod=1)
    with pytest.raises(RuntimeError, match="vod-normalized"):
        scale.verify(args)
    playlist.write_text("#EXTM3U\n#EXTINF:-1,Filme\nhttp://localhost/vod/0.mp4\n")
    progress = Path("data/run-progress/scale.json")
    progress.parent.mkdir(parents=True)
    progress.write_text('{"phase_timings":[]}')
    with pytest.raises(RuntimeError, match="normalize"):
        scale.verify(args)
    event = {"stage": "normalize", "status": "completed"}
    progress.write_text(json.dumps({"phase_timings": [event, event]}))
    assert scale.verify(args)["playlists"] == {"vod-normalized": 1}


def test_scale_schedule_is_separate_from_pr():
    workflow = yaml.safe_load(Path(".github/workflows/pipeline-scale.yml").read_text())
    assert set(workflow.get("on", workflow.get(True))) == {
        "schedule",
        "workflow_dispatch",
    }
    job = workflow["jobs"]["scale"]
    step = next(
        step for step in job["steps"] if "pipeline_scale.sh" in step.get("run", "")
    )
    # O agendamento não tem inputs: vale o número depois do ``||``.
    assert '--vod "$VOD"' in step["run"]
    scheduled = re.search(r"\|\| '(\d+)'", step["env"]["VOD"])
    assert scheduled is not None and int(scheduled[1]) >= 1200000
    # O daily real passa de 170 mil canais; mil não provam o limite de 1 GiB.
    assert '--live "$LIVE"' in step["run"]
    live = re.search(r"\|\| '(\d+)'", step["env"]["LIVE"])
    assert live is not None and int(live[1]) >= 180000
    artifact = job["steps"][-1]
    assert artifact["if"] == "always()"
    assert artifact["with"]["path"] == "coverage/pipeline-scale.jsonl"


@pytest.fixture
def container(tmp_path, monkeypatch):
    """Diretórios do contêiner e um cgroup falso, sem Docker nem porta fixa."""
    work, cgroup, app = (tmp_path / name for name in ("fixture", "cgroup", "app"))
    for folder in (work, cgroup, app / "config", app / "data/reports/day"):
        folder.mkdir(parents=True)
    (cgroup / "memory.peak").write_text("900\n")
    (cgroup / "memory.max").write_text("1000\n")
    (cgroup / "memory.events").write_text("oom 0\noom_kill 0\n")
    monkeypatch.chdir(app)
    monkeypatch.setattr(scale, "WORK", work)
    monkeypatch.setattr(scale, "CGROUP", cgroup)
    monkeypatch.setattr(scale, "serve", lambda *_: contextlib.nullcontext())
    return SimpleNamespace(work=work, cgroup=cgroup, app=app)


def run_main(monkeypatch, *argv, returncode=0):
    commands = []

    def fake_run(command, **_):
        commands.append(command)
        return subprocess.CompletedProcess(command, returncode)

    monkeypatch.setattr(scale.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["pipeline_scale.py", *argv])
    scale.main()
    return commands


def report_rows(container):
    return [
        json.loads(line)
        for line in (container.work / "report.jsonl").read_text().splitlines()
    ]


def test_prepare_writes_sources_and_fixture(container, monkeypatch):
    commands = run_main(monkeypatch, "prepare", "--live", "2", "--vod", "3")
    sources = Path("config/sources.txt").read_text().splitlines()
    assert [line.split("|")[0] for line in sources] == ["live", "vod", "error", "short"]
    assert Path("config/epgs.txt").read_text().startswith("guide|http://127.0.0.1")
    assert (container.work / "vod.m3u").read_text().count("#EXTINF") == 3
    assert commands[0][0] == "ffmpeg"
    assert report_rows(container)[0]["vod"] == 3


@pytest.mark.parametrize("option", [("--live", "0"), ("--error", "404")])
def test_invalid_options_are_refused(container, monkeypatch, option):
    with pytest.raises(SystemExit) as error:
        run_main(monkeypatch, "prepare", *option)
    assert error.value.code == 2


def write_validation(valid):
    reports = Path("data/reports/day")
    (reports / "run-scale.json").write_text(
        '{"status":"completed","stages":{"validate":{}}}'
    )
    (reports / "validation.json").write_text(
        json.dumps({"total_checked": 2, "valid": valid, "published": valid})
    )
    playlist = Path("playlists/current/functional.m3u")
    playlist.parent.mkdir(parents=True, exist_ok=True)
    playlist.write_text("#EXTM3U\n" + "#EXTINF:-1,Canal\nhttp://localhost/a.ts\n" * 2)


def test_stage_reports_peak_and_counts(container, monkeypatch):
    write_validation(valid=2)
    commands = run_main(monkeypatch, "validate")
    assert commands == [[sys.executable, "streamworks", *scale.STAGES["validate"]]]
    (row,) = report_rows(container)
    assert row["ok"] is True
    assert (row["peak_bytes"], row["limit_bytes"]) == (900, 1000)
    assert row["playlists"] == {"functional": 2}


def test_failed_stage_still_leaves_its_measurement(container, monkeypatch):
    write_validation(valid=1)
    with pytest.raises(RuntimeError, match="valid"):
        run_main(monkeypatch, "validate")
    with pytest.raises(subprocess.CalledProcessError):
        run_main(monkeypatch, "validate", returncode=3)
    (container.cgroup / "memory.events").write_text("oom 1\n")
    with pytest.raises(RuntimeError, match="OOM=1"):
        run_main(monkeypatch, "validate")
    assert [(r["ok"], r["exit_code"]) for r in report_rows(container)] == [
        (False, 0),
        (False, 3),
        (False, 0),
    ]


def test_fetch_keeps_good_sources_and_names_the_broken_ones(container):
    reports = Path("data/reports/day")
    (reports / "run-scale.json").write_text(
        '{"status":"completed","stages":{"fetch":{}}}'
    )
    rows = [
        {"name": name, "status": status, "detail": "", "http_status": code}
        for name, status, code in [
            ("live", "ok", 200),
            ("vod", "ok", 200),
            ("error", "fail", 503),
            ("short", "fail", 200),
        ]
    ]
    (reports / "fetch.json").write_text(json.dumps(rows))
    with contextlib.closing(sqlite3.connect("data/catalog.db")) as db, db:
        db.execute("CREATE TABLE source_fetches (status TEXT)")
        db.executemany(
            "INSERT INTO source_fetches VALUES (?)", [(r["status"],) for r in rows]
        )
    args = SimpleNamespace(stage="fetch", live=1, vod=1, error=503)
    assert set(scale.verify(args)["sources"]) == {"live", "vod", "error", "short"}
    args.error = 500
    with pytest.raises(RuntimeError, match="5xx"):
        scale.verify(args)
