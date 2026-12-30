"""A trava e a escrita comuns a todos os que mudam ``config/`` (CFG-00)."""

from __future__ import annotations

import json
import multiprocessing
import os
import subprocess
import tarfile
import threading
import time
from pathlib import Path

import config_entities
import config_sync
import control_room_server as crs
import iptv_pipeline
import pytest
import runtime_config
import runtime_settings
import secret_store
from tests.support.config_lock import watch
from tests.test_control_room_http_contracts import request, server_for
from tools.ci import merge_mutable_config, sync_config

#: Processo novo, sem herdar trava nem thread: é o caso de um job ou do bot.
SPAWN = multiprocessing.get_context("spawn")
WAIT = 20


def _slow_settings_save(config: str, reading, release, result) -> None:
    """Outra Control Room, que para entre ler o arquivo e gravá-lo."""
    path = Path(config) / "gui_settings.json"
    crs.EDITABLE_CONFIGS["gui_settings"] = (path, "json")
    shown = crs._config_payload("gui_settings")["content"]
    unmask = crs._unmask_settings

    def slow(value, saved):
        if not reading.is_set():
            reading.set()
            release.wait(0.5)
        return unmask(value, saved)

    crs._unmask_settings = slow
    crs.DATA_DIR = Path(config).parent / "data"
    result.put(crs._save_config("gui_settings", {**shown, "n": 2})["ok"])


def test_a_slow_process_does_not_bring_the_old_credential_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config"
    config.mkdir()
    path = config / "gui_settings.json"
    path.write_text(json.dumps({"p": "http://u:antiga@px.test", "n": 1}))
    monkeypatch.setitem(crs.EDITABLE_CONFIGS, "gui_settings", (path, "json"))
    reading, release, result = SPAWN.Event(), SPAWN.Event(), SPAWN.Queue()
    other = SPAWN.Process(
        target=_slow_settings_save, args=(str(config), reading, release, result)
    )
    other.start()
    try:
        assert reading.wait(WAIT)
        new = {"p": "http://u:nova@px.test", "n": 3}
        assert crs._save_config("gui_settings", new)["ok"]
        release.set()
        assert result.get(timeout=WAIT)
    finally:
        other.join(WAIT)
    assert other.exitcode == 0
    assert json.loads(path.read_text()) == new


def _hold(config: str, ready, release) -> None:
    with runtime_config.locked(Path(config)):
        ready.set()
        release.wait(WAIT)


def _writers(config: Path, other: Path, monkeypatch: pytest.MonkeyPatch):
    """Um escritor de cada processo: interface, bot, jobs e ferramentas."""
    sources = config / "sources.txt"
    line = sources.read_text().splitlines()[0]
    item = {"action": "add", "fields": {"pattern": "novo"}}
    quarantine = {"source": "a", "line": line, "success_rate": 1.0}
    data = other / "data"
    pending = data / config_sync.PENDING
    pending.mkdir(parents=True)
    change = {"type": "item", "kind": "filters", "payload": {**item}}
    change["payload"]["fields"] = {"pattern": "do-host"}
    (pending / "1.json").write_text(json.dumps(change))
    for name in ("sources", "blocked_hosts"):
        (other / f"{name}.txt").write_text("padrao.test\n")
    merge = ["merge", "--config-dir", str(config)]
    merge += ["--sources-default", str(other / "sources.txt")]
    merge += ["--blocked-default", str(other / "blocked_hosts.txt")]
    monkeypatch.setattr("sys.argv", merge)
    sync = ["--apply", "--live-dir", str(config), "--repo-dir", str(other)]
    revive = {"source": "b", "line": "# b|https://b.test/|g|", "config_name": "b"}
    return {
        "item da interface": lambda: config_entities.apply("filters", config, item),
        "ajustes": lambda: runtime_settings.save(config, {"IPTV_LOGO_SCAN": 1}),
        "segredo": lambda: secret_store.change(
            config, {"action": "set", "key": "TMDB_API_TOKEN", "value": "x"}
        ),
        "quarentena": lambda: iptv_pipeline.apply_quarantine([quarantine]),
        "retorno": lambda: iptv_pipeline.apply_revival([revive]),
        "fetch morto": lambda: iptv_pipeline.apply_dead_fetch_archive(
            [{"line": line, "reason": "dns"}]
        ),
        "bloqueio": lambda: iptv_pipeline.apply_blocked_hosts([{"host": "m.test"}]),
        "mudança do host": lambda: config_sync.apply_pending(config, data),
        "sync_config": lambda: sync_config.main(sync),
        "merge_mutable_config": merge_mutable_config.main,
        "prazo vencido": iptv_pipeline.expire_blocked_hosts,
        "prazo novo": lambda: iptv_pipeline.stamp_blocked_hosts_ttl(3, apply=True),
    }


def test_every_writer_waits_for_the_other_process(
    project_env, monkeypatch, tmp_path_factory
) -> None:
    config = project_env["config"]
    (config / "sources.txt").write_text(
        "a|https://a.test/|g|\n# b|https://b.test/|g|\n"
    )
    (config / "blocked_hosts.txt").write_text("x.test  # auto expira 2020-01-01\n")
    before = {f.name: f.read_bytes() for f in config.glob("*.txt")}
    monkeypatch.setattr(runtime_config, "LOCK_TIMEOUT", 0.02)
    ready, release = SPAWN.Event(), SPAWN.Event()
    other = SPAWN.Process(target=_hold, args=(str(config), ready, release))
    other.start()
    writers = _writers(config, tmp_path_factory.mktemp("outra"), monkeypatch)
    try:
        assert ready.wait(WAIT)
        for name, write in writers.items():
            with pytest.raises(TimeoutError, match="em uso por outro processo"):
                write()
                pytest.fail(f"{name} gravou sem esperar")
        assert {f.name: f.read_bytes() for f in config.glob("*.txt")} == before
    finally:
        release.set()
        other.join(WAIT)
    for write in writers.values():
        write()
    text = (config / "sources.txt").read_text()
    # A mudança trazida do host esperou na fila, em vez de ser recusada.
    assert "do-host" in (config / "filters.txt").read_text()
    assert "# a|https://a.test/|g| (quarentena:" in text and "\nb|https" in text


@pytest.mark.parametrize(
    ("target", "name", "change"),
    [
        (
            runtime_settings,
            "load",
            {"type": "settings", "env": {"IPTV_LOGO_SCAN": "1"}},
        ),
        (
            config_sync,
            "digest",
            {"type": "file", "name": "filters", "before": "", "text": "novo\n"},
        ),
    ],
    ids=["ajustes", "arquivo"],
)
def test_the_jobs_read_and_write_in_the_same_turn(
    tmp_path: Path, monkeypatch, target, name, change
) -> None:
    """Ler antes da trava devolveria o que outro processo acabou de trocar."""
    config, data = tmp_path / "config", tmp_path / "data"
    config.mkdir()
    if change["type"] == "file":
        (config / "filters.txt").write_text("velho\n")
        change = {**change, "before": config_sync.digest(config / "filters.txt")}
    (data / config_sync.PENDING).mkdir(parents=True)
    (data / config_sync.PENDING / "1.json").write_text(json.dumps(change))
    seen = watch(monkeypatch, target, name, config)
    assert config_sync.apply_pending(config, data) == (1, 0)
    assert seen and seen[0]


def test_settings_and_their_audit_share_one_turn(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    seen = watch(monkeypatch, config_entities, "_audit", tmp_path)
    with server_for() as (port, _store):
        for path, body in (
            ("/api/runtime-settings", {"env": {"IPTV_LOGO_SCAN": "1"}}),
            (
                "/api/secrets",
                {"action": "set", "key": "TMDB_API_TOKEN", "value": "sintetico"},
            ),
        ):
            assert request(port, "POST", path, body, token=True)[0] == 200
    assert seen == [True, True]


def test_the_lock_is_reentrant_and_survives_an_error(tmp_path: Path) -> None:
    lock = runtime_config._locks
    with runtime_config.locked(tmp_path), runtime_config.locked(tmp_path / "."):
        assert lock[tmp_path.resolve()].depth == 2
        done = threading.Event()

        def other() -> None:
            with runtime_config.locked(tmp_path):
                done.set()

        thread = threading.Thread(target=other)
        thread.start()
        assert not done.wait(0.05)
    thread.join(5)
    assert done.is_set()
    with pytest.raises(RuntimeError), runtime_config.locked(tmp_path):
        raise RuntimeError
    assert lock[tmp_path.resolve()].depth == 0
    # O arquivo da trava continua o mesmo: trocá-lo partiria a trava em duas.
    inode = (tmp_path / runtime_config.LOCK_NAME).stat().st_ino
    with runtime_config.locked(tmp_path):
        runtime_config.replace(tmp_path / "a", "x")
    assert (tmp_path / runtime_config.LOCK_NAME).stat().st_ino == inode


def test_another_thread_waits_only_until_the_deadline(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(runtime_config, "LOCK_TIMEOUT", 0.02)
    seen: list[str] = []

    def other() -> None:
        try:
            with runtime_config.locked(tmp_path):
                seen.append("entrou")
        except TimeoutError:
            seen.append("prazo")

    with runtime_config.locked(tmp_path):
        thread = threading.Thread(target=other)
        thread.start()
        thread.join(5)
        assert seen == ["prazo"]
    other()
    assert seen == ["prazo", "entrou"]


def test_only_the_owner_of_the_folder_can_hold_the_lock(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        os.chown(tmp_path, 12345, 12345)
    with runtime_config.locked(tmp_path):
        pass
    lock, folder = (tmp_path / runtime_config.LOCK_NAME).stat(), tmp_path.stat()
    assert lock.st_mode & 0o777 == 0o600
    assert (lock.st_uid, lock.st_gid) == (folder.st_uid, folder.st_gid)


def test_a_forked_child_does_not_keep_the_lock(tmp_path: Path) -> None:
    with runtime_config.locked(tmp_path):
        # O que o filho de um ``fork`` executa logo ao nascer, noutra cópia.
        held = runtime_config._locks[tmp_path.resolve()]
        copy = os.dup(held.fd)
        original, held.fd = held.fd, copy
        try:
            runtime_config._forget_locks()
            assert not runtime_config._locks
            with pytest.raises(OSError):
                os.fstat(copy)
        finally:
            held.fd = original
    started = time.monotonic()
    with runtime_config.locked(tmp_path):
        assert time.monotonic() - started < 1


def test_the_publication_never_replaces_the_lock() -> None:
    script = (Path(crs.__file__).parents[1] / "tools/ci/publish_to_host.sh").read_text()
    (line,) = (row for row in script.splitlines() if '"${CONFIG_DIR}/"' in row)
    assert f"--exclude '{runtime_config.LOCK_NAME}'" in line


def test_backup_and_setup_leave_the_lock_behind(tmp_path: Path) -> None:
    tools = Path(crs.__file__).parents[1] / "tools"
    for name in ("config/sources.txt", f"config/{runtime_config.LOCK_NAME}"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    env = {"PATH": os.environ["PATH"], "ROOT": str(tmp_path)}

    def run(script: str, start: str, **extra: str) -> None:
        # A linha de verdade do script, não uma cópia dela.
        rows = (tools / script).read_text().splitlines()
        (line,) = (row for row in rows if row.startswith(start))
        command = ["bash", "-euc", f"state_paths=(config)\n{line}"]
        subprocess.run(command, env=env | extra, check=True)

    archive = tmp_path / "estado.tar.gz"
    run("ci/backup_state.sh", 'tar -C "$ROOT"', STATE_ARCHIVE=str(archive))
    with tarfile.open(archive) as saved:
        assert [m.name for m in saved if m.isfile()] == ["config/sources.txt"]
    run("docker/setup_local.sh", "rsync -a", STATE_CONFIG=str(tmp_path / "novo"))
    assert [f.name for f in (tmp_path / "novo").iterdir()] == ["sources.txt"]
