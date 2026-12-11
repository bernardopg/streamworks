"""Regressões dos corretivos operacionais E1 e E2."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

from iptv_pipeline import build_profiles


ROOT = Path(__file__).resolve().parents[1]
HOST_BLOCK = ROOT / "tools" / "ci" / "host_block_remote.sh"
PIPELINE = ROOT / "tools" / "ci" / "run_pipeline_remote.sh"


def _executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def test_host_block_notifies_the_hosts_it_applied(tmp_path: Path) -> None:
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / "tools" / "ci").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "python").symlink_to(sys.executable)
    _executable(
        tmp_path / "streamworks",
        "import json\nprint(json.dumps({'mode': 'apply', 'applied': 2, 'hosts': [{'host': 'one.test', 'streams': 3}, {'host': 'two.test', 'streams': 1}]}))\n",
    )
    _executable(
        tmp_path / "tools" / "ci" / "notify_telegram.sh",
        '#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$STREAMWORKS_ROOT/notifications.log"\n',
    )

    result = subprocess.run(
        [str(HOST_BLOCK)],
        env={
            **os.environ,
            "STREAMWORKS_ROOT": str(tmp_path),
            "STREAMWORKS_PIPELINE_LOCK": str(tmp_path / "pipeline.lock"),
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert (
        "Auto-block de colapso/mortos: 2 hosts — one.test (3), two.test (1)"
        in result.stdout
    )
    assert "Auto-block de hosts" in (tmp_path / "notifications.log").read_text()


def test_pipeline_lock_skip_is_a_terminal_state_and_warns(tmp_path: Path) -> None:
    lock_path = tmp_path / "pipeline.lock"
    (tmp_path / "tools" / "ci").mkdir(parents=True)
    _executable(
        tmp_path / "tools" / "ci" / "notify_telegram.sh",
        '#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$STREAMWORKS_ROOT/notifications.log"\n',
    )

    with lock_path.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(
            [str(PIPELINE)],
            env={
                **os.environ,
                "STREAMWORKS_ROOT": str(tmp_path),
                "STREAMWORKS_PIPELINE_TZ": "UTC",
                "STREAMWORKS_PIPELINE_LOCK": str(lock_path),
                # O padrão espera 6 h pelo lock (AUD-11); 0 mantém o pulo
                # imediato que este teste confere.
                "STREAMWORKS_DAILY_LOCK_WAIT": "0",
            },
            text=True,
            capture_output=True,
            check=False,
        )

    assert result.returncode == 75
    assert "status: skipped_lock" in result.stdout
    assert (
        "Pipeline diário ignorado por lock"
        in (tmp_path / "notifications.log").read_text()
    )


def test_empty_profile_reports_its_input_and_reason(project_env) -> None:
    env = project_env
    (env["current"] / "normalized.m3u").write_text(
        "#EXTM3U\n#EXTINF:-1,Canal Brasil\nhttps://stream.test/live.m3u8\n",
        encoding="utf-8",
    )
    (env["config"] / "profiles.json").write_text(
        json.dumps([{"slug": "iberia-focus", "include": ["Portugal"]}]),
        encoding="utf-8",
    )

    profile = build_profiles()["profiles"][0]

    assert profile["status"] == "empty"
    assert profile["reason"] == "no-matching-entries"
    assert profile["input_entries"] == 1
    assert profile["matched_before_limit"] == 0
