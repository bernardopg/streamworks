"""Contratos de deploy mutável e execução bloqueada do bot."""

from __future__ import annotations

import fcntl
import importlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

CI_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "ci"
sys.path.insert(0, str(CI_TOOLS))

from bot_commands import CommandResult, run_command, run_locked_command  # noqa: E402
from merge_mutable_config import (  # noqa: E402
    main as merge_main,
    merge_blocked_hosts,
    merge_sources,
    reconcile,
    seed_sources,
)


def test_deploy_restarts_the_resident_control_room() -> None:
    deploy = (CI_TOOLS / "droplet.sh").read_text(encoding="utf-8")

    assert "systemctl restart streamworks-control-room" in deploy
    assert "systemctl is-active --quiet streamworks-control-room" in deploy
    assert "chown -R root:root" in deploy
    assert deploy.index("chown -R root:root") < deploy.index("install_cron_remote.sh")


def test_watchdog_accepts_only_a_newer_successful_full_validation() -> None:
    watchdog = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")

    assert "latest_full_success()" in watchdog
    assert "grep -q 'sucesso duration='" in watchdog
    assert '"$FULL_LOG_MTIME" -ge "$PIPELINE_LOG_MTIME"' in watchdog
    assert '"$(date -d "@${FULL_LOG_MTIME}" +%F)" = "$DATE"' in watchdog
    assert "FULL_COMPLETES_TODAY" in watchdog


def test_managed_cron_schedules_locked_weekly_full_validation_and_retention() -> None:
    cron = (CI_TOOLS / "install_cron_remote.sh").read_text(encoding="utf-8")
    watchdog = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")

    assert "30 6 * * 6" in cron
    assert "run_full_validation_remote.sh" in cron
    assert "IPTV_FULL_VALIDATION_MAX_AGE_DAYS" in watchdog
    assert "IPTV_CATALOG_WARN_BYTES" in watchdog


def test_retention_runs_only_through_the_locked_wrapper() -> None:
    """C1: nenhuma entrada de cron pode chamar a retenção fora do flock."""
    cron = (CI_TOOLS / "install_cron_remote.sh").read_text(encoding="utf-8")
    retention = (CI_TOOLS / "retention_remote.sh").read_text(encoding="utf-8")

    # O heredoc é o bloco instalado; antes dele vem o awk que remove o antigo.
    managed = cron.split("<<EOF")[1]
    for command in ("catalog-prune", "snapshots-prune", "compress-old"):
        assert command not in managed
        assert command in retention

    assert "0 6 * * * ${ROOT}/tools/ci/retention_remote.sh" in managed
    # O daily passou de 0h59m para 4h22m com o catálogo ampliado. Com a espera
    # antiga de 2h a retenção das 04:00 desistia todo dia e o catalog.db
    # dobrava de tamanho sem poda.
    wait_default = re.search(r"STREAMWORKS_RETENTION_LOCK_WAIT:-(\d+)", retention)
    assert wait_default is not None
    assert int(wait_default.group(1)) >= 4 * 3600 + 22 * 60
    # C6: os logs do runner de full-validation ficavam fora de qualquer poda.


def test_retention_reclaims_staging_left_by_interrupted_runs(tmp_path: Path) -> None:
    """Um daily interrompido deixa o staging inteiro em disco.

    A retenção roda segurando o lock do pipeline, então nenhum daily/full está
    ativo: qualquer diretório em ``playlists/.staging`` é residual por definição.
    Executa o trecho real do script, não uma cópia dele.
    """
    retention = (CI_TOOLS / "retention_remote.sh").read_text(encoding="utf-8")
    # A limpeza só é segura depois do flock; nunca antes.
    step_block = retention.split('step "staging residual de execuções interrompidas"')[
        1
    ].split("step ")[0]
    command = "find" + step_block.split("find", 1)[1]

    staging = tmp_path / "playlists" / ".staging"
    (staging / "run-interrompido" / "current").mkdir(parents=True)
    (staging / "run-interrompido" / "current" / "master.m3u").write_text(
        "#EXTM3U\n", encoding="utf-8"
    )
    published = tmp_path / "playlists" / "snapshots" / "run-publicado"
    published.mkdir(parents=True)
    (published / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")

    subprocess.run(
        [
            "bash",
            "-uo",
            "pipefail",
            "-c",
            f'ROOT="$1"\n{command}',
            "bash",
            str(tmp_path),
        ],
        check=True,
    )

    assert not (staging / "run-interrompido").exists(), "staging residual deve sumir"
    assert (published / "functional.m3u").is_file(), "snapshot publicado é intocado"

    # Sem nenhum daily anterior o diretório não existe; o passo nao pode falhar.
    shutil.rmtree(staging)
    subprocess.run(
        [
            "bash",
            "-uo",
            "pipefail",
            "-c",
            f'ROOT="$1"\n{command}',
            "bash",
            str(tmp_path),
        ],
        check=True,
    )


def test_periodic_jobs_wait_for_the_pipeline_lock_instead_of_skipping() -> None:
    """Jobs periódicos não podem desaparecer quando uma validação se alonga."""
    for name in ("source_health_remote.sh", "host_block_remote.sh"):
        script = (CI_TOOLS / name).read_text(encoding="utf-8")
        code = [
            line for line in script.splitlines() if not line.lstrip().startswith("#")
        ]
        assert any("flock -w" in line for line in code)
        assert not any("flock -n" in line for line in code)
    # A full espera pelo helper do lock global (PIPE-04), com 4 h de prazo.
    full = (CI_TOOLS / "run_full_validation_remote.sh").read_text(encoding="utf-8")
    assert 'LOCK_WAIT="${STREAMWORKS_FULL_LOCK_WAIT:-14400}"' in full
    assert 'heavy_lock_acquire 9 "$PIPELINE_LOCK" "$LOCK_WAIT" full' in full
    assert "flock -n" not in full


def test_source_health_reports_the_revival_candidate_name() -> None:
    source_health = (CI_TOOLS / "source_health_remote.sh").read_text(encoding="utf-8")

    assert 'c.get("config_name"' in source_health


def test_status_publisher_heartbeat_keeps_only_stderr() -> None:
    """C5: 1.440 execuções/dia não podem escrever stdout no disco."""
    cron = (CI_TOOLS / "install_cron_remote.sh").read_text(encoding="utf-8")
    retention = (CI_TOOLS / "retention_remote.sh").read_text(encoding="utf-8")

    assert "publish_status.py >/dev/null 2>> ${ROOT}/logs/status-publisher.log" in cron
    assert "truncate -s 0" not in cron.split("<<EOF", 1)[1]
    for log in ("status-publisher", "host-block", "full-cron"):
        assert log in retention


def test_backup_retention_keeps_four_newest_of_each_orphan_pattern(
    tmp_path: Path,
) -> None:
    """C7: 1,01 GB de `catalog-*.db` legado ficava fora dos globs."""
    backup = (CI_TOOLS / "backup_state.sh").read_text(encoding="utf-8")
    # Executa o trecho real de retenção, não uma cópia dele.
    prune_block = backup.split("# Retenção: mantém os 4 mais recentes de cada tipo.")[
        1
    ].split('\nsize="', 1)[0]

    families = (
        "validation_cache-{}.db.gz",
        "validation_cache-pre-full-{}.db.gz",
        "validation_cache-pre-recovery-{}.db.gz",
        "validation_cache-failed-{}.db.gz",
        "catalog-{}.db.gz",
        "catalog-{}.db",
        "playlist-state-{}.tar.gz",
        "env-{}.bak",
    )
    for template in families:
        for index in range(6):
            path = tmp_path / template.format(f"2026-08-0{index}")
            path.write_text("x", encoding="utf-8")
            os.utime(path, (1_700_000_000 + index, 1_700_000_000 + index))

    subprocess.run(
        [
            "bash",
            "-euo",
            "pipefail",
            "-c",
            f'DEST="$1"\n{prune_block}',
            "bash",
            str(tmp_path),
        ],
        check=True,
    )

    for template in families:
        survivors = sorted(
            path.name for path in tmp_path.glob(template.format("*")) if path.is_file()
        )
        if template == "validation_cache-{}.db.gz":
            # O glob genérico não pode canibalizar famílias especiais.
            survivors = [
                name
                for name in survivors
                if "pre-full" not in name
                and "pre-recovery" not in name
                and "failed" not in name
            ]
        expected = [template.format(f"2026-08-0{index}") for index in range(2, 6)]
        assert survivors == expected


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

    assert result == {
        "sources_seeded": True,
        "sources_added": [],
        "blocked_hosts_added": ["new.example"],
    }
    assert (config / "sources.txt").read_text() == sources_default.read_text(
        encoding="utf-8"
    )
    merged = (config / "blocked_hosts.txt").read_text(encoding="utf-8")
    assert "custom.example  # remoto" in merged
    assert "new.example  # versão" in merged
    assert "sub.parent.example" not in merged  # já coberto pelo domínio pai

    assert reconcile(config, sources_default, blocked_default) == {
        "sources_seeded": False,
        "sources_added": [],
        "blocked_hosts_added": [],
    }


def test_merge_sources_adds_only_new_active_defaults(tmp_path: Path) -> None:
    default = tmp_path / "default.txt"
    live = tmp_path / "sources.txt"
    default.write_text(
        "\n".join(
            [
                "same-name|https://repo.example/new.m3u|repo|updated",
                "same-url|https://shared.example/list.m3u|repo|duplicate URL",
                "quarantined|https://repo.example/quarantined.m3u|repo|active default",
                "new|https://repo.example/new-source.m3u|repo|new source",
                "# disabled|https://repo.example/disabled.m3u|repo|disabled default",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    original = (
        "\n".join(
            [
                "# remote header",
                "same-name|https://remote.example/old.m3u|remote|keep local URL",
                "renamed|https://shared.example/list.m3u|remote|same URL",
                "# quarantined|https://repo.example/quarantined.m3u|remote|0% valid",
                "custom|https://remote.example/custom.m3u|remote|operator source",
            ]
        )
        + "\n"
    )
    live.write_text(original, encoding="utf-8")

    assert merge_sources(default, live) == ["new"]
    merged = live.read_text(encoding="utf-8")
    assert merged.startswith(original)
    assert "# quarantined|" in merged
    assert "custom|" in merged
    assert merged.count("https://shared.example/list.m3u") == 1
    assert "new|https://repo.example/new-source.m3u" in merged
    assert "disabled|" not in merged
    assert merge_sources(default, live) == []


def test_merge_sources_propagates_exhaustive_policy_without_reactivating(
    tmp_path: Path,
) -> None:
    default = tmp_path / "default.txt"
    live = tmp_path / "sources.txt"
    default.write_text(
        "giant|https://repo.example/giant.m3u|global|zero yield|exhaustive\n"
        "dead|https://repo.example/dead.m3u|global|dead|exhaustive\n",
        encoding="utf-8",
    )
    live.write_text(
        "giant|https://repo.example/giant.m3u|global|nota operacional\n"
        "# dead|https://repo.example/dead.m3u|global|quarentena\n",
        encoding="utf-8",
    )

    assert merge_sources(default, live) == []

    merged = live.read_text(encoding="utf-8")
    assert (
        "giant|https://repo.example/giant.m3u|global|nota operacional|exhaustive"
        in merged
    )
    assert "# dead|https://repo.example/dead.m3u|global|quarentena" in merged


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


def test_droplet_deploy_requires_the_expected_version() -> None:
    deploy = (CI_TOOLS / "droplet.sh").read_text(encoding="utf-8")

    assert "expected_version=" in deploy
    assert "remote_version=" in deploy
    assert 'if [ -z "$expected_version" ]' in deploy
    assert '"$remote_version" != "$expected_version"' in deploy


def test_watchdog_counts_source_recovery_as_context(tmp_path) -> None:
    """'Fonte X voltou ao normal' entrava em "N ponto(s) requer(em) atenção"."""
    script = (CI_TOOLS / "watchdog.sh").read_text(encoding="utf-8")
    start = script.index('CRITICAL_ALERTS=""')
    end = script.index("\n}\n", script.index("add_classified() {")) + 3
    probe = tmp_path / "probe.sh"
    probe.write_text(
        script[start:end]
        + "add_classified \"Fonte 'x' voltou ao normal.\"\n"
        + "add_classified \"Fonte 'y' QUEBROU (ausente do fetch.json).\"\n"
        + 'printf "W=%s\\nR=%s" "$WARNING_ALERTS" "$RECOVERY_NOTES"\n',
        encoding="utf-8",
    )
    output = subprocess.run(
        ["bash", str(probe)], capture_output=True, text=True, check=True
    ).stdout
    warnings, recoveries = output.split("R=", 1)
    assert "QUEBROU" in warnings and "voltou ao normal" not in warnings
    assert "voltou ao normal" in recoveries


def test_retention_keeps_raw_for_mirror_and_only_recent_derived(tmp_path: Path) -> None:
    """V4-ARTIFACT-STORAGE: raw cobre o espelho de 7 dias; merged/normalized,
    que só são lidos no dia corrente, ficam com dois dias."""
    retention = (CI_TOOLS / "retention_remote.sh").read_text(encoding="utf-8")
    start = retention.index("prune_intermediates() {")
    end = retention.index("\n}\n", start) + 3
    import time as _time

    now = _time.time()
    for area in ("raw", "merged", "normalized"):
        for age in (0, 1, 3, 9):
            folder = tmp_path / "data" / area / f"d{age}"
            folder.mkdir(parents=True)
            stamp = now - age * 86400 - 3600
            os.utime(folder, (stamp, stamp))

    script = (
        'ROOT="$1"\nINTERMEDIATE_MAX_AGE_DAYS=14\n'
        'RAW_MAX_AGE_DAYS="${RAW:-7}"\nDERIVED_MAX_AGE_DAYS="${DERIVED:-1}"\n'
        + retention[start:end]
        + "prune_intermediates\n"
    )
    subprocess.run(["bash", "-c", script, "bash", str(tmp_path)], check=True)

    def kept(area: str) -> list[str]:
        return sorted(path.name for path in (tmp_path / "data" / area).iterdir())

    assert kept("raw") == ["d0", "d1", "d3"]
    assert kept("merged") == ["d0", "d1"]
    assert kept("normalized") == ["d0", "d1"]
    assert 'RAW_MAX_AGE_DAYS="${STREAMWORKS_RAW_MAX_AGE_DAYS:-' in retention
    assert 'DERIVED_MAX_AGE_DAYS="${STREAMWORKS_DERIVED_MAX_AGE_DAYS:-1}"' in retention


def test_deploy_does_not_restore_moved_source(tmp_path):
    defaults = tmp_path / "default.txt"
    live = tmp_path / "sources.txt"
    live.write_text("# linear\n")
    defaults.write_text("Original|https://weekly.example/list\n")
    (tmp_path / "sources-vod.txt").write_text(
        "Renamed | https://weekly.example/list | mix\n"
    )
    assert merge_sources(defaults, live) == []
    assert live.read_text() == "# linear\n"
