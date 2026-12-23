"""Controles de saída do daily com respostas de transporte sintéticas."""

import json
import sqlite3
import subprocess

import pytest

import daily_network as net
import iptv_pipeline as p


@pytest.mark.parametrize(
    ("code", "timing", "outcome"),
    [
        (0, "403 .001 .003 .004", "ok"),
        (0, "000 0 0 0", "other"),
        (6, "", "dns"),
        (7, "", "tcp"),
        (60, "", "tls"),
        (28, "000 0.000 0 0", "dns_timeout"),
        (28, "000 .001 0.000 0", "tcp_timeout"),
        (28, "000 .001 .002 0.000", "tls_timeout"),
        (28, "000 .001 .002 .004", "timeout"),
    ],
)
def test_probe_uses_protocol_milestones(monkeypatch, code, timing, outcome):
    def fake(cmd, **kwargs):
        assert cmd[-1] == "https://control.example/" and kwargs["timeout"] == 7
        return subprocess.CompletedProcess(cmd, code, timing, "segredo")

    monkeypatch.setattr(net.subprocess, "run", fake)
    assert net._probe("https://control.example/") == outcome


@pytest.mark.parametrize(
    ("exc", "outcome"),
    [
        (FileNotFoundError(), "unavailable"),
        (subprocess.TimeoutExpired("x", 2), "timeout"),
    ],
)
def test_probe_execution_error(monkeypatch, exc, outcome):
    def fail(*args, **kwargs):
        raise exc

    monkeypatch.setattr(net.subprocess, "run", fail)
    assert net._probe("https://control.example/") == outcome


def test_guard_recovers_without_disclosing_targets(monkeypatch, tmp_path):
    monitor = net.DailyNetwork(tmp_path / "status.json")
    monkeypatch.setattr(
        net,
        "_probe",
        lambda url: "ok" if monitor.samples and url == net._CONTROLS[0] else "dns",
    )
    monkeypatch.setattr(net.time, "sleep", lambda _: None)
    monitor.check("start")
    monitor.check("recent")
    assert [x["outcomes"] for x in monitor.samples] == [{"dns": 3}, {"dns": 2, "ok": 1}]
    assert "https" not in monitor.path.read_text()
    assert json.loads(monitor.path.read_text()) == monitor.summary()


@pytest.mark.parametrize("kind", ["daily", "full"])
def test_daily_stops_before_acquisition_on_confirmed_outage(
    project_env, monkeypatch, kind
):
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", kind)
    monkeypatch.setattr(net, "_probe", lambda url: "tls_timeout")
    monkeypatch.setattr(net.time, "sleep", lambda _: None)
    monkeypatch.setattr(p, "fetch_sources", lambda: pytest.fail("não deveria baixar"))
    run = p.PipelineRun.create([])
    with (
        p.pipeline_run(run),
        pytest.raises(RuntimeError, match="rede indisponível em start"),
    ):
        p._daily_refresh_in_run(run, project_env["current"], include_discovery=False)
    data = json.loads(next(project_env["reports"].glob("*/network-*.json")).read_text())
    assert data["checks"] == 2
    assert data["samples"][-1]["outcomes"] == {"tls_timeout": 3}


def test_outage_before_checkpoint_does_not_cache_failure(project_env, monkeypatch):
    path = project_env["current"] / "normalized.m3u"
    path.write_text("#EXTM3U\n#EXTINF:-1,Teste\nhttps://stream.example/test.m3u8\n")
    monitor = net.DailyNetwork(project_env["tmp"] / "status.json")
    monkeypatch.setattr(
        net, "_probe", lambda url: "ok" if not monitor.samples else "tcp"
    )
    monkeypatch.setattr(net.time, "sleep", lambda _: None)
    monkeypatch.setattr(p, "DEFAULT_CACHE_FLUSH_BATCH_SIZE", 1)
    monkeypatch.setattr(p, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(
        p, "_validate_stream_timed_compat", lambda *args: (False, "http=404", 1.0)
    )
    with pytest.raises(RuntimeError, match="validate.cache"):
        p.validate_playlist(path, network=monitor, workers=1)
    with sqlite3.connect(p.VALIDATION_CACHE_PATH) as db:
        assert db.execute("SELECT count(*) FROM stream_cache").fetchone() == (0,)
    db.close()
    assert not path.with_name("functional.m3u").exists()
