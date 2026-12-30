"""CLI dos jobs e arquivos operacionais em raiz descartável."""

import io
import json
import subprocess
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.ci import connection_context as network
from tools.ci import run_state, sync_config, telegram_outbox, validate_full_run


def test_late_context_does_not_replace_newer_run(tmp_path, monkeypatch):
    for run in ("old", "new"):
        run_state.record_start(
            tmp_path, run_id=run, kind="full", preset="normal", slot="weekly"
        )
    monkeypatch.setattr(run_state, "now_iso", lambda: "9999-01-01T00:00:00Z")
    run_state.record_connection(tmp_path, run_id="old", connection={"summary": "late"})
    state = tmp_path / "data/run-state"
    assert json.loads((state / "run-old.json").read_text())["connection"] == {
        "summary": "late"
    }
    assert json.loads((state / "latest-full.json").read_text())["run_id"] == "new"
    assert run_state.latest(tmp_path, "full")["run_id"] == "new"


def test_integrity_missing_pointer_is_a_gate_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["audit", "--root", str(tmp_path), "--integrity-only"]
    )
    assert validate_full_run.main() == 2
    assert "current.json" in json.loads(capsys.readouterr().out)["failures"][0]


def test_integrity_explicit_run_does_not_need_pointer(tmp_path, monkeypatch, capsys):
    report = tmp_path / "data/reports/day"
    report.mkdir(parents=True)
    snap = tmp_path / "playlists/snapshots/one"
    snap.mkdir(parents=True)
    (report / "daily.json").write_text('{"run_id":"one","status":"published"}')
    (report / "full-candidate-audit-one.json").write_text('{"run_id":"one","ok":true}')
    (snap / "manifest.json").write_text('{"run_id":"one","sha256":{"list":"bad"}}')
    monkeypatch.setattr(
        sys,
        "argv",
        ["audit", "--root", str(tmp_path), "--integrity-only", "--run-id", "one"],
    )
    assert validate_full_run.main() == 2
    assert "hash inválido" in json.loads(capsys.readouterr().out)["failures"][0]
    import hashlib

    (snap / "list").write_bytes(b"demo")
    manifest = {
        "run_id": "one",
        "sha256": {"list": hashlib.sha256(b"demo").hexdigest()},
    }
    (snap / "manifest.json").write_text(json.dumps(manifest))
    assert validate_full_run.main() == 0
    assert json.loads(capsys.readouterr().out)["verified"] == 1


def test_run_cli(tmp_path, monkeypatch, capsys):
    def cli(*args, rc=0):
        monkeypatch.setattr(sys, "argv", ["state", "--root", str(tmp_path), *args])
        assert run_state.main() == rc
        return json.loads(capsys.readouterr().out)

    assert cli("latest", "--kind", "full", rc=1) == {}
    run = ["--run-id", "test"]
    ctx = tmp_path / "ctx"
    ctx.write_text("bad")
    with pytest.raises(SystemExit, match="inválido"):
        cli("context", *run, "--context-file", str(ctx))
    ctx.write_text('{"summary":"first"}')
    start = cli(
        "start",
        *run,
        "--kind",
        "full",
        "--slot",
        "weekly",
        "--preset",
        "demo",
        "--context-file",
        str(ctx),
    )
    assert start["connection"]["summary"] == "first"
    ctx.write_text('{"summary":"second"}')
    assert (
        cli("context", *run, "--context-file", str(ctx))["connection"]["summary"]
        == "second"
    )
    assert cli("lock-wait", *run, "--holder", "daily")["lock_wait"]["holder"] == "daily"
    assert cli("lock-wait", *run, "--waited", "3")["lock_waited_s"] == 3
    assert (
        cli("finish", *run, "--status", "completed", "--exit-code", "0")["exit_code"]
        == 0
    )
    assert (
        cli("post-publish", *run, "--step", "funnel", "--status", "failed")[
            "post_publish"
        ]["status"]
        == "failed"
    )
    assert cli("latest", "--kind", "full", "--terminal-only")["status"] == "completed"
    assert cli("reconcile", "--lock", str(tmp_path / "lock")) == {"interrupted": []}
    assert cli("compute-versions", "--dirty", "--branch", "test")["dirty"]
    cli("aux", "--job", "backup", "--status", "failed", "--exit-code", "3")
    monkeypatch.setattr(sys, "argv", ["state", "--root", str(tmp_path), "aux-health"])
    assert run_state.main() == 0
    assert "backup_state.sh" in capsys.readouterr().out


def test_offline_network_context(tmp_path, monkeypatch, capsys):
    answers = {
        "curl": '{"city":"Demo"}',
        "ip": "route dev wg0",
        "mullvad": "Connected\n relay",
        "python3": "ok",
    }

    def fake(cmd, **kwargs):
        if cmd[0] not in answers:
            raise OSError
        return subprocess.CompletedProcess(cmd, 0, answers[cmd[0]])

    monkeypatch.setattr(network.subprocess, "run", fake)
    monkeypatch.setattr(network.os, "uname", lambda: SimpleNamespace(nodename="test"))
    monkeypatch.setattr(network.time, "sleep", lambda _: None)
    monkeypatch.setenv("ALL_PROXY", "socks5://proxy.invalid:9050")
    monkeypatch.setenv("HTTP_PROXY", "proxy.invalid:bad")
    monkeypatch.setenv("HTTPS_PROXY", "https:///missing")
    monkeypatch.setenv("NO_PROXY", "demo.invalid")
    monkeypatch.setenv("IPTV_DNS_NAMESERVERS", "test")
    files = {
        "/etc/resolv.conf": "# demo\nnameserver 192.0.2.1",
        "/proc/net/route": "header\ntun0 00000000",
    }

    def read(path, **kwargs):
        if str(path) not in files:
            raise OSError
        return files[str(path)]

    out = tmp_path / "state/context.json"
    monkeypatch.setattr(sys, "argv", ["context", "--out", str(out), "--format", "text"])
    with monkeypatch.context() as m:
        m.setattr(Path, "read_text", read)
        assert network.main() == 0
        summary = capsys.readouterr().out.strip()
        del answers["ip"], answers["mullvad"]
        monkeypatch.setattr(sys, "argv", ["context"])
        assert network.main() == 0
        fallback = json.loads(capsys.readouterr().out)
        assert "Túnel ativo (tun0)" in fallback["summary"]
        files.clear()
        answers["curl"] = "bad"
        assert network.collect()["egress"]["parse_error"]
        del answers["curl"]
        unavailable = network.collect()
        assert unavailable["egress"]["ip"] is None
        assert not unavailable["vpn"]["active"]
        assert unavailable["dns"]["resolv_conf"] == []
    state = json.loads(out.read_text())
    assert summary == state["summary"]
    assert "Mullvad ON" in summary and "Demo" in summary
    assert state["dns"]["unbound"] and state["dns"]["resolv_conf"] == ["192.0.2.1"]
    assert state["proxy"]["tor_reachable"]
    assert state["proxy"]["http_proxy"] == "proxy.invalid"
    assert state["proxy"]["https_proxy"] is None


def test_sync_live_backup(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sync_config, "REPO_ROOT", tmp_path)
    repo = tmp_path / "repo"
    live = tmp_path / "live"
    repo.mkdir()
    live.mkdir()
    monkeypatch.setenv("STREAMWORKS_CONFIG_DIR", str(live))
    assert sync_config.live_config_dir(None) == live
    monkeypatch.delenv("STREAMWORKS_CONFIG_DIR")
    env = tmp_path / "deploy/docker/.env"
    env.parent.mkdir(parents=True)
    env.write_text(f"\nSTREAMWORKS_CONFIG_DIR={live}")
    (repo / "sources.txt").write_text("a|old")
    (live / "sources.txt").write_text("\n# note\nwrong name|x\nb|new\n")
    (live / "epgs.txt").write_text("guide|demo")
    assert sync_config.main(["--repo-dir", str(repo), "--pull-sources"]) == 0
    assert "epgs.txt: DIVERGE" in capsys.readouterr().out
    assert (repo / "sources.txt.bak").read_text() == "a|old"
    assert (repo / "sources.txt").read_bytes() == (live / "sources.txt").read_bytes()
    assert not (repo / "epgs.txt").exists()
    with pytest.raises(OSError):
        sync_config.runtime_config.replace(repo, "fail")
    assert not list(tmp_path.glob(".repo.*.tmp"))


def test_outbox_fake_http(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    monkeypatch.setenv("STREAMWORKS_TELEGRAM_DEFER", "0")
    monkeypatch.setenv("STREAMWORKS_TELEGRAM_EVENT_KEY", "demo")
    monkeypatch.setenv("STREAMWORKS_TELEGRAM_API_BASE", "https://example.invalid")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    requests = []

    def post(req, timeout):
        requests.append(req)
        if len(requests) == 1:
            raise urllib.error.HTTPError(
                req.full_url,
                429,
                "slow",
                {},
                io.BytesIO(b'{"parameters":{"retry_after":300}}'),
            )
        return io.BytesIO(b'{"ok":true}')

    monkeypatch.setattr(telegram_outbox.urllib.request, "urlopen", post)
    monkeypatch.setattr(sys, "argv", ["notify", "warn", "<title>", "a&b"])
    telegram_outbox.main()
    assert "persisted" in capsys.readouterr().out
    assert requests[0].full_url.endswith("/sendMessage")
    assert json.loads(requests[0].data)["text"] == "⚠️ <b>&lt;title&gt;</b>\n\na&amp;b"
    queue = tmp_path / "data/telegram-outbox"
    item = next(queue.glob("[!.]*.json"))
    pending = json.loads(item.read_text())
    assert pending["attempts"] == 1
    assert pending["next_at"] > telegram_outbox.time.time() + 290
    assert telegram_outbox.drain(tmp_path, "fake", "123") == 0
    pending["next_at"] = 0
    item.write_text(json.dumps(pending))
    assert telegram_outbox.drain(tmp_path, "fake", "123") == 1
    assert not item.exists()
    attachment = tmp_path / 'demo".txt'
    attachment.write_bytes(b"documento")
    monkeypatch.setenv("STREAMWORKS_TELEGRAM_EVENT_KEY", "file")
    monkeypatch.setattr(sys, "argv", ["notify", "file", str(attachment)])
    telegram_outbox.main()
    assert requests[-1].full_url.endswith("/sendDocument")
    assert (
        b'filename="demo_.txt"' in requests[-1].data
        and b"documento" in requests[-1].data
    )
    assert not list(queue.glob("*.attachment"))
    assert len(json.loads((queue / ".delivered.json").read_text())) == 2


def test_bot_requests_and_failed_send(tmp_path, monkeypatch):
    import importlib

    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools/ci"))
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n")
    monkeypatch.delitem(sys.modules, "telegram_bot", raising=False)
    calls = []

    def fake(req, timeout):
        calls.append((req.full_url.split("/")[-1], json.loads(req.data)))
        if len(calls) == 3:
            raise TimeoutError
        return io.BytesIO(b'{"ok":true,"result":{"message_id":42}}')

    monkeypatch.setattr(telegram_outbox.urllib.request, "urlopen", fake)
    try:
        bot = importlib.import_module("telegram_bot")
        buttons = [[{"text": "demo", "callback_data": "test"}]]
        assert bot.send("a" * 4100, buttons, silent=True) == 42
        assert bot.edit(42, "updated")
        with pytest.raises(TimeoutError):
            bot.send("retry")
        assert calls[0] == (
            "sendMessage",
            {
                "chat_id": 123,
                "text": "a" * 4000,
                "reply_markup": {"inline_keyboard": buttons},
                "disable_notification": True,
            },
        )
        assert calls[1] == (
            "editMessageText",
            {"message_id": 42, "chat_id": 123, "text": "updated"},
        )
        assert "falha bot: retry" in bot.TELEGRAM_SENT_LOG.read_text()
    finally:
        sys.modules.pop("telegram_bot", None)


def test_full_validation_cooldown(tmp_path, monkeypatch, capsys):
    from tools.ci import full_validation_guard as guard

    def invoke(action):
        monkeypatch.setattr(sys, "argv", ["guard", action, "--root", str(tmp_path)])
        guard.main()

    invoke("fingerprint")
    first = capsys.readouterr().out.strip()
    invoke("record")
    assert (
        json.loads((tmp_path / "data/full-validation-state.json").read_text())[
            "fingerprint"
        ]
        == first
    )
    with pytest.raises(SystemExit) as skipped:
        invoke("check")
    assert skipped.value.code == 75
    (tmp_path / "streamworks").write_text("changed")
    with pytest.raises(SystemExit) as changed:
        invoke("check")
    assert changed.value.code == 0
