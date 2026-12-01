"""Jobs agendados recebem o ``environment:`` do compose por cima do ``.env``.

O cron do Debian inicia cada job com ambiente limpo e os wrappers relêem o
``.env``; sem o snapshot de ``tools/ci/container_env.py``, o override do
homelab (24 workers, fator de in-flight 2) nunca chegava ao daily.
"""

from __future__ import annotations

import os
import pwd
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CI_TOOLS = ROOT / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

import container_env  # noqa: E402
from container_env import (  # noqa: E402
    SESSION_KEYS,
    compose_overrides,
    main,
    read_dotenv,
    render,
    write_snapshot,
)

# Wrappers que releem o .env. notify_telegram.sh fica de fora: só precisa do
# token e aceita STREAMWORKS_ENV_FILE próprio.
ENV_LOADING_SCRIPTS = (
    "backup_state.sh",
    "host_block_remote.sh",
    "retention_remote.sh",
    "run_full_validation_remote.sh",
    "run_pipeline_remote.sh",
    "run_vod_remote.sh",
    "source_health_remote.sh",
    "watchdog.sh",
)


def _load(root: Path, snapshot: Path, *names: str) -> dict[str, str]:
    """Roda o loader real num bash sem ambiente e devolve as variáveis pedidas."""
    printer = "; ".join(
        f'printf "%s=%s\\n" {name} "${{{name}-<unset>}}"' for name in names
    )
    script = (
        f". {CI_TOOLS / 'load_env.sh'}; "
        f'STREAMWORKS_CONTAINER_ENV_FILE="$2" streamworks_load_env "$1"; {printer}'
    )
    result = subprocess.run(
        ["bash", "-c", script, "test", str(root), str(snapshot)],
        env={},
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines())


def test_read_dotenv_matches_how_the_wrappers_source_it(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comentário\n"
        "IPTV_WORKERS=56\n"
        'QUOTED="dois valores"\n'
        "SINGLE='$literal'\n"
        "DERIVED=${IPTV_WORKERS}x\n"
        "\n"
        "EMPTY=\n",
        encoding="utf-8",
    )

    values = read_dotenv(env_file)

    assert values["IPTV_WORKERS"] == "56"
    assert values["QUOTED"] == "dois valores"
    assert values["SINGLE"] == "$literal"
    assert values["DERIVED"] == "56x"
    assert values["EMPTY"] == ""
    # O bash define PWD/SHLVL sozinho; não são configuração.
    assert not SESSION_KEYS & values.keys()


def test_read_dotenv_of_a_missing_file_is_empty(tmp_path: Path) -> None:
    assert read_dotenv(tmp_path / "ausente.env") == {}


def test_overrides_keep_only_what_the_env_file_does_not_explain() -> None:
    environ = {
        "IPTV_WORKERS": "24",  # override do compose
        "IPTV_VALIDATION_INFLIGHT_FACTOR": "2",  # só existe no compose
        "TELEGRAM_CHAT_ID": "123",  # igual ao .env
        "HOME": "/root",
        "PATH": "/usr/bin",
        "bad-name": "x",
    }
    dotenv = {"IPTV_WORKERS": "56", "TELEGRAM_CHAT_ID": "123"}

    assert compose_overrides(environ, dotenv) == {
        "IPTV_WORKERS": "24",
        "IPTV_VALIDATION_INFLIGHT_FACTOR": "2",
    }


def test_render_round_trips_hostile_values_through_bash() -> None:
    values = {
        "A": "com espaço",
        "B": 'it\'s $HOME `id` "x"',
        "C": "linha\nnova",
        "D": "",
    }

    script = render(values) + 'printf "%s\\0" "$A" "$B" "$C" "$D"'
    result = subprocess.run(
        ["bash", "-c", script], env={}, capture_output=True, check=True
    )

    assert result.stdout.decode().split("\0")[:4] == [values[k] for k in "ABCD"]


def test_snapshot_is_private_and_replaced_atomically(tmp_path: Path) -> None:
    out = tmp_path / "run" / "container-env.sh"
    write_snapshot("export A=1\n", out)
    write_snapshot("export A=2\n", out)

    assert out.read_text(encoding="utf-8") == "export A=2\n"
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert [p.name for p in out.parent.iterdir()] == [out.name]


def test_snapshot_chowns_to_the_job_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[int, int]] = []
    entry = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(container_env.pwd, "getpwnam", lambda name: entry)
    monkeypatch.setattr(
        container_env.os, "chown", lambda path, uid, gid: calls.append((uid, gid))
    )

    write_snapshot("", tmp_path / "env.sh", owner="streamworks")

    assert calls == [(entry.pw_uid, entry.pw_gid)]


def test_failed_write_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(src: object, dst: object) -> None:
        raise OSError("disco cheio")

    monkeypatch.setattr(container_env.os, "replace", boom)

    with pytest.raises(OSError, match="disco cheio"):
        write_snapshot("export A=1\n", tmp_path / "env.sh")
    assert list(tmp_path.iterdir()) == []


def test_cli_snapshot_writes_only_compose_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("IPTV_WORKERS=56\nTELEGRAM_CHAT_ID=123\n", encoding="utf-8")
    out = tmp_path / "container-env.sh"
    monkeypatch.setattr(
        container_env.os,
        "environ",
        {"IPTV_WORKERS": "24", "TELEGRAM_CHAT_ID": "123", "HOME": "/root"},
    )

    assert main(["snapshot", "--env-file", str(env_file), "--out", str(out)]) == 0

    content = out.read_text(encoding="utf-8")
    assert "export IPTV_WORKERS=24" in content
    assert "TELEGRAM_CHAT_ID" not in content
    assert "HOME" not in content
    assert "1 variáveis do compose" in capsys.readouterr().out


def test_cli_reports_a_broken_env_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("A='sem fecho\n", encoding="utf-8")
    out = tmp_path / "container-env.sh"

    assert main(["snapshot", "--env-file", str(env_file), "--out", str(out)]) == 1

    assert not out.exists()
    assert "falha ao ler" in capsys.readouterr().err


def test_loader_applies_compose_overrides_over_the_env_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "IPTV_WORKERS=56\nIPTV_LOGO_CONCURRENCY=24\nSTREAMWORKS_PIPELINE_PRESET=sweet-full\n",
        encoding="utf-8",
    )
    snapshot = tmp_path / "container-env.sh"
    snapshot.write_text(
        render({"IPTV_WORKERS": "24", "IPTV_VALIDATION_INFLIGHT_FACTOR": "2"}),
        encoding="utf-8",
    )

    values = _load(
        tmp_path,
        snapshot,
        "IPTV_WORKERS",
        "IPTV_VALIDATION_INFLIGHT_FACTOR",
        "STREAMWORKS_PIPELINE_PRESET",
    )

    assert values == {
        "IPTV_WORKERS": "24",
        "IPTV_VALIDATION_INFLIGHT_FACTOR": "2",
        "STREAMWORKS_PIPELINE_PRESET": "sweet-full",
    }

    # Chave sem override continua seguindo o .env editado, sem recriar nada.
    (tmp_path / ".env").write_text(
        "STREAMWORKS_PIPELINE_PRESET=balanced\n", encoding="utf-8"
    )
    assert _load(tmp_path, snapshot, "STREAMWORKS_PIPELINE_PRESET") == {
        "STREAMWORKS_PIPELINE_PRESET": "balanced"
    }


def test_loader_without_snapshot_keeps_the_previous_behaviour(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("IPTV_WORKERS=56\n", encoding="utf-8")

    values = _load(tmp_path, tmp_path / "ausente.sh", "IPTV_WORKERS", "OTHER")

    assert values == {"IPTV_WORKERS": "56", "OTHER": "<unset>"}


def test_snapshot_end_to_end_through_the_loader(tmp_path: Path) -> None:
    """O processo real: compose sobe o contêiner, cron roda o wrapper limpo."""
    (tmp_path / ".env").write_text(
        "IPTV_WORKERS=56\nIPTV_PRESET_WORKERS=56\n", encoding="utf-8"
    )
    out = tmp_path / "container-env.sh"
    container = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "IPTV_WORKERS": "24",
        "IPTV_PRESET_WORKERS": "24",
        "IPTV_VALIDATION_INFLIGHT_FACTOR": "2",
    }
    subprocess.run(
        [
            sys.executable,
            str(CI_TOOLS / "container_env.py"),
            "snapshot",
            "--env-file",
            str(tmp_path / ".env"),
            "--out",
            str(out),
        ],
        env=container,
        check=True,
        capture_output=True,
    )

    assert _load(
        tmp_path,
        out,
        "IPTV_WORKERS",
        "IPTV_PRESET_WORKERS",
        "IPTV_VALIDATION_INFLIGHT_FACTOR",
    ) == {
        "IPTV_WORKERS": "24",
        "IPTV_PRESET_WORKERS": "24",
        "IPTV_VALIDATION_INFLIGHT_FACTOR": "2",
    }


@pytest.mark.parametrize("name", ENV_LOADING_SCRIPTS)
def test_wrappers_load_the_env_only_through_the_shared_loader(name: str) -> None:
    script = (CI_TOOLS / name).read_text(encoding="utf-8")

    assert '. "$(dirname "${BASH_SOURCE[0]}")/load_env.sh"' in script
    assert 'streamworks_load_env "$ROOT"' in script
    # Nenhum `. "$ENV_FILE"`/`. "${ROOT}/.env"` direto, que descartaria o compose.
    assert not re.search(
        r'^\s*\.\s+"(\$ENV_FILE|\$\{ROOT\}/\.env)"', script, re.MULTILINE
    )
    loader = script.index("streamworks_load_env")
    if "runtime_settings.py" in script:
        assert loader < script.index("runtime_settings.py")


def test_no_other_ci_script_sources_the_env_file_directly() -> None:
    allowed = {*ENV_LOADING_SCRIPTS, "load_env.sh", "notify_telegram.sh"}
    for path in CI_TOOLS.glob("*.sh"):
        if path.name in allowed:
            continue
        assert not re.search(
            r'^\s*\.\s+"[^"]*\.env"', path.read_text(encoding="utf-8"), re.MULTILINE
        ), path.name


def test_services_take_the_snapshot_before_running_jobs() -> None:
    compose = (ROOT / "deploy" / "docker" / "compose.yml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "deploy" / "docker" / "Dockerfile").read_text(encoding="utf-8")

    scheduler = compose.split("\n  scheduler:\n", 1)[1].split("\n  telegram-bot:\n", 1)[
        0
    ]
    assert "container_env.py" in scheduler
    assert "--owner streamworks" in scheduler
    assert scheduler.index("container_env.py") < scheduler.index("exec cron")

    runner = compose.split("\n  pipeline-runner:\n", 1)[1].split("\n  tor:\n", 1)[0]
    assert "container_env.py" in runner
    assert runner.index("container_env.py") < runner.index("exec ")

    # O pipeline-runner roda sem root: o diretório precisa existir com dono.
    assert (
        "install -d -m 0750 -o streamworks -g streamworks /run/streamworks"
        in dockerfile
    )
    assert str(container_env.DEFAULT_OUT).startswith("/run/streamworks/")
