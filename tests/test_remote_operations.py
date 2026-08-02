"""Contratos de deploy mutável e execução bloqueada do bot."""

from __future__ import annotations

import fcntl
import importlib
import sys
from pathlib import Path

CI_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

from bot_commands import CommandResult, run_command, run_locked_command  # noqa: E402
from merge_mutable_config import (  # noqa: E402
    main as merge_main,
    merge_blocked_hosts,
    reconcile,
    seed_sources,
)


def test_managed_cron_schedules_locked_weekly_full_validation_and_retention() -> None:
    cron = (CI_TOOLS / "install_cron_remote.sh").read_text(encoding="utf-8")
    watchdog = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")

    assert "30 6 * * 6" in cron
    assert "run_full_validation_remote.sh" in cron
    assert "--history-runs 60" in cron
    assert "IPTV_FULL_VALIDATION_MAX_AGE_DAYS" in watchdog
    assert "IPTV_CATALOG_WARN_BYTES" in watchdog


def test_reconcile_seeds_missing_sources_and_merges_blocked_hosts(
    tmp_path: Path,
) -> None:
    config = tmp_path / "config"
    defaults = tmp_path / "defaults"
    defaults.mkdir()
    sources_default = defaults / "sources.txt"
    sources_default.write_text(
        "repo|https://repo.example/list.m3u|x|y\n", encoding="utf-8"
    )
    blocked_default = defaults / "blocked_hosts.txt"
    blocked_default.write_text(
        "# defaults\nold.example\nnew.example  # versão\nsub.parent.example\n",
        encoding="utf-8",
    )
    config.mkdir()
    (config / "blocked_hosts.txt").write_text(
        "custom.example  # remoto\nparent.example\nold.example\n", encoding="utf-8"
    )

    result = reconcile(config, sources_default, blocked_default)

    assert result == {"sources_seeded": True, "blocked_hosts_added": ["new.example"]}
    assert (config / "sources.txt").read_text(
        encoding="utf-8"
    ) == sources_default.read_text(encoding="utf-8")
    merged = (config / "blocked_hosts.txt").read_text(encoding="utf-8")
    assert "custom.example  # remoto" in merged
    assert "new.example  # versão" in merged
    assert "sub.parent.example" not in merged  # já coberto pelo domínio pai

    assert reconcile(config, sources_default, blocked_default) == {
        "sources_seeded": False,
        "blocked_hosts_added": [],
    }


def test_seed_sources_never_reactivates_remote_quarantine(tmp_path: Path) -> None:
    default = tmp_path / "default.txt"
    live = tmp_path / "sources.txt"
    default.write_text("feed|https://example/list.m3u|x|y\n", encoding="utf-8")
    live.write_text(
        "# feed|https://example/list.m3u|x|y (quarentena: 0% valido)\n",
        encoding="utf-8",
    )

    assert seed_sources(default, live) is False
    assert live.read_text(encoding="utf-8").startswith("# feed|")


def test_merge_blocked_hosts_creates_missing_live_file(tmp_path: Path) -> None:
    default = tmp_path / "default.txt"
    live = tmp_path / "config" / "blocked_hosts.txt"
    default.write_text("# defaults\na.example\nb.example\n", encoding="utf-8")

    assert merge_blocked_hosts(default, live) == ["a.example", "b.example"]
    assert live.read_text(encoding="utf-8") == default.read_text(encoding="utf-8")


def test_run_command_preserves_nonzero_exit_and_stderr(tmp_path: Path) -> None:
    result = run_command(
        [
            sys.executable,
            "-c",
            "import sys; print('falhou', file=sys.stderr); sys.exit(9)",
        ],
        cwd=tmp_path,
    )

    assert result.returncode == 9
    assert result.ok is False
    assert result.stderr.strip() == "falhou"


def test_run_command_timeout_and_inaccessible_lock(tmp_path: Path) -> None:
    result = run_command(
        [sys.executable, "-c", "import time; time.sleep(1)"], timeout=0.01
    )
    assert result.timed_out is True
    assert result.returncode == 124
    locked = run_locked_command(
        tmp_path / "missing" / "pipeline.lock", [sys.executable, "-c", "pass"]
    )
    assert locked.returncode == 74
    assert "lock inacessível" in locked.stderr


def test_merge_main_prints_result_and_cleans_defaults(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    config = tmp_path / "config"
    sources = tmp_path / "sources.default"
    blocked = tmp_path / "blocked.default"
    sources.write_text("a|https://a.test/list|g|n\n", encoding="utf-8")
    blocked.write_text("dead.test\n", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "merge_mutable_config.py",
            "--config-dir",
            str(config),
            "--sources-default",
            str(sources),
            "--blocked-default",
            str(blocked),
            "--cleanup-defaults",
        ],
    )
    assert merge_main() == 0
    assert '"sources_seeded": true' in capsys.readouterr().out
    assert not sources.exists()
    assert not blocked.exists()


def test_run_locked_command_reports_busy_without_running(tmp_path: Path) -> None:
    lock_path = tmp_path / "pipeline.lock"
    marker = tmp_path / "executed"
    with lock_path.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = run_locked_command(
            lock_path,
            [
                sys.executable,
                "-c",
                f"from pathlib import Path; Path({str(marker)!r}).touch()",
            ],
        )

    assert result.busy is True
    assert result.returncode == 75
    assert not marker.exists()


def test_run_locked_command_holds_lock_for_child_lifetime(tmp_path: Path) -> None:
    lock_path = tmp_path / "pipeline.lock"
    probe = (
        "import fcntl, pathlib, sys; "
        f"fh=pathlib.Path({str(lock_path)!r}).open('a'); "
        "\ntry:\n fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "except BlockingIOError:\n sys.exit(23)\n"
        "sys.exit(0)"
    )

    result = run_locked_command(lock_path, [sys.executable, "-c", probe])

    assert result.returncode == 23
    assert result.ok is False


def test_bot_blockhosts_reports_busy_failure_and_success(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n", encoding="utf-8"
    )
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    sys.modules.pop("telegram_bot", None)
    telegram_bot = importlib.import_module("telegram_bot")

    monkeypatch.setattr(
        telegram_bot,
        "streamworks_cli_locked",
        lambda *_args: CommandResult(returncode=75, busy=True),
    )
    assert "Pipeline rodando" in telegram_bot.cmd_blockhosts()

    monkeypatch.setattr(
        telegram_bot,
        "streamworks_cli_locked",
        lambda *_args: CommandResult(stderr="db indisponível", returncode=3),
    )
    failed = telegram_bot.cmd_blockhosts()
    assert "não foi alterada" in failed
    assert "rc=3" in failed
    assert "db indisponível" in failed

    monkeypatch.setattr(
        telegram_bot,
        "streamworks_cli_locked",
        lambda *_args: CommandResult(stdout='{"applied": 2}'),
    )
    succeeded = telegram_bot.cmd_blockhosts()
    assert "aplicada" in succeeded
    assert '"applied": 2' in succeeded


def test_bot_counts_only_consecutive_active_canaries(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=test\nTELEGRAM_CHAT_ID=123\n", encoding="utf-8"
    )
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    sys.modules.pop("telegram_bot", None)
    telegram_bot = importlib.import_module("telegram_bot")
    pointer = {
        "mode": "active",
        "run_id": "run-3",
        "previous_pointer": {
            "mode": "active",
            "run_id": "run-2",
            "previous_pointer": {"mode": "shadow", "run_id": "run-1"},
        },
    }

    assert telegram_bot._active_chain_count(pointer) == 2
