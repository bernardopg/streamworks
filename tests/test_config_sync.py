"""AUD-36: a mudança feita no Hub do host chega aos jobs e sobrevive à publicação.

Duas máquinas sintéticas em diretórios locais; o ``ssh`` do teste ponta a ponta
roda o comando aqui mesmo.
"""

from __future__ import annotations

import json
import runpy
import shutil
import stat
from pathlib import Path

import config_entities
import config_sync
import control_room_server as crs
import pytest
import runtime_settings
from test_catalog_contracts import request, server_for
from test_deploy_host import _publish_env, _run

SOURCES = (
    "# fontes sintéticas\n"
    "fonte-a|https://a.example/lista.m3u|country/br/test|\n"
    "fonte-b|https://b.example/lista.m3u|country/br/test|\n"
)


def _target(data: Path) -> None:
    (data / "run-state").mkdir(parents=True, exist_ok=True)
    (data / "run-state" / "publish-source.json").write_text(
        json.dumps({"role": "publish-target"}), encoding="utf-8"
    )


def _machine(root: Path, *, target: bool) -> tuple[Path, Path]:
    config, data = root / "config", root / "data"
    config.mkdir(parents=True)
    data.mkdir(exist_ok=True)
    (config / "sources.txt").write_text(SOURCES, encoding="utf-8")
    (config / "filters.txt").write_text("teste\n", encoding="utf-8")
    if target:
        _target(data)
    return config, data


def _carry(host_data: Path, data: Path) -> None:
    (data / config_sync.PENDING).mkdir(parents=True, exist_ok=True)
    for path in (host_data / config_sync.PENDING).glob("*.json"):
        shutil.move(path, data / config_sync.PENDING / path.name)


@pytest.fixture
def machines(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    return (
        *_machine(tmp_path / "host", target=True),
        *_machine(tmp_path / "calculo", target=False),
    )


def test_single_machine_records_nothing(tmp_path: Path) -> None:
    config, data = _machine(tmp_path, target=False)
    payload = {"action": "delete", "id": "fonte-a"}
    assert config_sync.record_item(data, "sources", payload) is False
    assert config_sync.record_file(data, "filters", "x", "y\n") is False
    assert not (data / "config-changes").exists()
    assert config_sync.status(data) == {
        "ok": True,
        "enabled": False,
        "pending": 0,
        "rejected": [],
    }
    assert config_sync.main(["--config-dir", str(config), "--data-dir", str(data)]) == 0


def test_command_line_reports_what_it_did(
    machines, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _host_config, host_data, config, data = machines
    config_sync.record_item(host_data, "filters", {"action": "delete", "id": "teste"})
    _carry(host_data, data)
    monkeypatch.setattr(
        "sys.argv",
        ["config_sync.py", "--config-dir", str(config), "--data-dir", str(data)],
    )
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(config_sync.__file__), run_name="__main__")
    assert done.value.code == 0
    assert "1 aplicada(s), 0 recusada(s)" in capsys.readouterr().out
    assert (config / "filters.txt").read_text() == ""


def test_item_changes_replay_over_a_file_the_automation_changed(machines) -> None:
    host_config, host_data, config, data = machines
    steps = [
        {
            "action": "add",
            "fields": {"name": "fonte-c", "url": "https://c.example/lista.m3u"},
            "revision": "do-host",
        },
        {"action": "state", "id": "fonte-a", "state": "disabled"},
        {"action": "delete", "id": "fonte-b"},
    ]
    for step in steps:
        config_sync.record_item(host_data, "sources", step)
    files = list((host_data / config_sync.PENDING).glob("*.json"))
    assert len(files) == 3
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in files)
    assert config_sync.status(host_data)["pending"] == 3
    # Enquanto o pedido viajava, a automação pôs outra fonte no arquivo daqui.
    with (config / "sources.txt").open("a", encoding="utf-8") as handle:
        handle.write("fonte-auto|https://auto.example/l.m3u|country/br/test|\n")

    _carry(host_data, data)
    copies = [
        (path.name, path.read_text()) for path in (data / config_sync.PENDING).iterdir()
    ]
    assert config_sync.apply_pending(config, data) == (3, 0)
    states = {
        item["id"]: item["state"]
        for item in config_entities.list_items("sources", config)["items"]
    }
    assert states == {
        "fonte-a": "disabled",
        "fonte-auto": "active",
        "fonte-c": "active",
    }
    assert config_entities.read_audit(data, "sources")[0]["actor"] == "hub"
    assert config_sync.pending_names(data) == []

    # Queda entre aplicar e apagar: repetir não recusa nem duplica.
    text = (config / "sources.txt").read_text()
    for name, content in copies:
        (data / config_sync.PENDING / name).write_text(content)
    assert config_sync.apply_pending(config, data) == (3, 0)
    assert (config / "sources.txt").read_text() == text


def test_settings_travel_as_a_difference(machines) -> None:
    _host_config, host_data, config, data = machines
    keys = [s.key for s in runtime_settings.SETTINGS if s.kind == "bool"][:3]
    first, second, third = keys
    assert runtime_settings.save(config, {first: "1", third: "1"})["ok"]
    before = {second: "0"}
    assert config_sync.record_settings(host_data, before, before) is False
    assert config_sync.record_settings(
        host_data, {second: "0", third: "1"}, {second: "1"}
    )
    _carry(host_data, data)
    assert config_sync.apply_pending(config, data) == (1, 0)
    # O ajuste daqui fica, o novo entra e o revogado sai.
    assert set(runtime_settings.load(config)) == {first, second}


def test_whole_file_needs_the_version_the_person_saw(machines) -> None:
    host_config, host_data, config, data = machines
    before = config_sync.digest(host_config / "filters.txt")
    config_sync.record_file(host_data, "filters", before, "novo\n")
    _carry(host_data, data)
    assert config_sync.apply_pending(config, data) == (1, 0)
    assert (config / "filters.txt").read_text() == "novo\n"

    for text in ("novo\n", "outro\n"):  # o primeiro já vale; o segundo é velho
        config_sync.record_file(host_data, "filters", before, text)
    _carry(host_data, data)
    assert config_sync.apply_pending(config, data) == (1, 1)
    assert (config / "filters.txt").read_text() == "novo\n"
    _target(data)
    (row,) = config_sync.status(data)["rejected"]
    assert row["kind"] == "filters" and "recarregue" in row["error"]
    assert config_sync.digest(config / "ausente.txt") == config_sync.digest(
        config / "tambem-nao.txt"
    )


def test_bad_operations_are_refused_with_a_reason(machines) -> None:
    _host_config, _host_data, config, data = machines
    pending = data / config_sync.PENDING
    pending.mkdir(parents=True)
    bad = [
        "isto não é json",
        "[]",
        json.dumps({"type": "outra"}),
        json.dumps({"type": "item", "kind": "sources", "payload": []}),
        json.dumps(
            {"type": "item", "kind": "segredos", "payload": {"action": "delete"}}
        ),
        json.dumps(
            {
                "type": "item",
                "kind": "sources",
                "payload": {"action": "state", "id": "sumiu", "state": "active"},
            }
        ),
        json.dumps(
            {
                "type": "item",
                "kind": "sources",
                "payload": {"action": "add", "fields": {"name": "x", "url": "ftp://x"}},
            }
        ),
        json.dumps({"type": "settings", "env": []}),
        json.dumps({"type": "settings", "env": {"NAO_EXISTE": "1"}}),
        json.dumps({"type": "file", "name": "../fora", "text": "x"}),
    ]
    for number, text in enumerate(bad):
        (pending / f"{number}.json").write_text(text, encoding="utf-8")
    assert config_sync.apply_pending(config, data) == (0, len(bad))
    assert (config / "sources.txt").read_text(encoding="utf-8") == SOURCES
    rows = config_sync.status(data)["rejected"]
    assert len(rows) == len(bad) and all(row["error"] for row in rows)
    assert {"kind": "sources", "id": "sumiu"}.items() <= rows[4].items()
    # Recusa antiga sai do aviso sem precisar de limpeza.
    results = data / config_sync.RESULTS
    document = json.loads(results.read_text())
    document["rejected"] = [{**row, "rejected_at": 0} for row in document["rejected"]]
    results.write_text(json.dumps(document))
    assert config_sync.status(data)["rejected"] == []


def test_failed_record_leaves_no_partial_file(
    machines, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config, host_data, _calc, _data = machines

    def full(*_args: object) -> None:
        raise OSError("disco cheio")

    monkeypatch.setattr(config_sync.os, "replace", full)
    with pytest.raises(OSError, match="disco cheio"):
        config_sync.record_file(host_data, "filters", "", "x\n")
    assert list((host_data / config_sync.PENDING).iterdir()) == []


def test_hub_change_reaches_the_jobs_and_survives_the_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ponta a ponta: rota HTTP do host, publicação real e o arquivo dos jobs."""
    env, data, remote = _publish_env(tmp_path)
    config, _ = _machine(tmp_path / "calculo", target=False)
    host_config = tmp_path / "host-config"
    shutil.copytree(config, host_config)
    _target(remote / "data")
    with Path(env["STREAMWORKS_ENV_FILE"]).open("a", encoding="utf-8") as handle:
        handle.write(f"STREAMWORKS_CONFIG_DIR={config}\n")
        handle.write(f"STREAMWORKS_PUBLISH_CONFIG_DIR={host_config}\n")
    monkeypatch.setattr(crs, "CONFIG_DIR", host_config)
    monkeypatch.setattr(crs, "DATA_DIR", remote / "data")
    monkeypatch.setitem(
        crs.EDITABLE_CONFIGS, "filters", (host_config / "filters.txt", "text")
    )
    key = next(s.key for s in runtime_settings.SETTINGS if s.kind == "bool")

    with server_for(None) as (port, _store):

        def post(path: str, body: dict[str, object]) -> None:
            status, _headers, raw = request(port, "POST", path, body, token=True)
            assert status == 200, raw

        # Host que nunca teve mudança: só o primeiro ciclo avisa.
        assert _run("publish_to_host.sh", env=env).returncode == 0
        quiet = _run("publish_to_host.sh", "--heartbeat", env=env)
        assert quiet.returncode == 0
        assert "mudanças de configuração" not in quiet.stderr

        def sync() -> dict[str, object]:
            status, _headers, raw = request(port, "GET", "/api/config-sync")
            assert status == 200
            return json.loads(raw)

        post(
            "/api/config-items",
            {"kind": "sources", "action": "delete", "id": "fonte-b"},
        )
        post("/api/runtime-settings", {"env": {key: "1"}})
        post("/api/config/save", {"name": "filters", "content": "novo"})
        assert sync()["pending"] == 3
        assert crs._queue_signal()[0] == 3

        # Batimento sem catálogo novo: é o caminho de todo pedido do Hub.
        assert _run("publish_to_host.sh", env=env).returncode == 0
        assert _run("publish_to_host.sh", "--heartbeat", env=env).returncode == 0
        assert sync() == {"ok": True, "enabled": True, "pending": 0, "rejected": []}

    for folder in (config, host_config):
        assert "fonte-b" not in (folder / "sources.txt").read_text()
        assert (folder / "filters.txt").read_text() == "novo\n"
        assert key in runtime_settings.load(folder)

    # Se a repetição falha, a configuração antiga não volta ao host.
    monkeypatch.setattr(crs, "DATA_DIR", remote / "data")
    config_sync.record_item(
        remote / "data", "sources", {"action": "delete", "id": "fonte-a"}
    )
    (host_config / "sources.txt").write_text("# editado no host\n")
    broken = tmp_path / "bin" / "python3"
    real = shutil.which("python3")
    broken.write_text(
        "#!/usr/bin/env bash\n"
        'case "$*" in *config_sync.py*) exit 1 ;; esac\n'
        f'exec {real} "$@"\n'
    )
    broken.chmod(0o755)
    result = _run("publish_to_host.sh", "--heartbeat", env=env)
    assert result.returncode == 0 and "por aplicar" in result.stderr
    assert (host_config / "sources.txt").read_text() == "# editado no host\n"
    broken.unlink()
    assert _run("publish_to_host.sh", "--heartbeat", env=env).returncode == 0
    assert "fonte-a" not in (host_config / "sources.txt").read_text()
