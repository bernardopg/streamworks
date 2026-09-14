"""Contratos de entrega e observabilidade dos jobs periódicos."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / "tools" / "ci"


def _make_fake_curl(path: Path) -> None:
    path.write_text(
        """#!/usr/bin/env python3
import json, os, sys
args=sys.argv[1:]
out=args[args.index('-o')+1]
status=os.environ.get('FAKE_HTTP_STATUS','200')
body=os.environ.get('FAKE_HTTP_BODY','{"ok":true}')
open(out,'w').write(body)
open(os.environ['FAKE_CURL_ARGS'],'w').write(json.dumps(args))
print(status,end='')
""",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _notify(tmp_path: Path, *args: str, status: str = "200", body: str = '{"ok":true}'):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _make_fake_curl(fake_bin / "curl")
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_BOT_TOKEN=test-token\nTELEGRAM_CHAT_ID=-123\n")
    sent = tmp_path / "telegram-sent.log"
    curl_args = tmp_path / "curl-args.json"
    result = subprocess.run(
        ["bash", str(CI / "notify_telegram.sh"), *args],
        env={
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "STREAMWORKS_ENV_FILE": str(env_file),
            "STREAMWORKS_TELEGRAM_LOG": str(sent),
            "FAKE_HTTP_STATUS": status,
            "FAKE_HTTP_BODY": body,
            "FAKE_CURL_ARGS": str(curl_args),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    return result, sent, json.loads(curl_args.read_text())


def test_telegram_logs_only_api_accepted_html_message(tmp_path: Path) -> None:
    result, sent, args = _notify(
        tmp_path, "--success", "A < B", "linha 1\nlinha 2 & ok"
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(args[args.index("-d") + 1])
    assert payload["chat_id"] == "-123"
    assert payload["parse_mode"] == "HTML"
    assert "<b>A &lt; B</b>" in payload["text"]
    assert "linha 1\nlinha 2 &amp; ok" in payload["text"]
    assert "aceito texto" in sent.read_text()
    assert sent.stat().st_mode & 0o777 == 0o600


def test_keyed_telegram_event_routes_through_idempotent_outbox(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "TELEGRAM_BOT_TOKEN=fake-token\nTELEGRAM_CHAT_ID=fake-chat\n",
        encoding="utf-8",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    invocation = tmp_path / "python-invocation.txt"
    fake_python = bin_dir / "python3"
    fake_python.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$STREAMWORKS_TELEGRAM_EVENT_KEY" "$@" '
        '> "$INVOCATION"\n',
        encoding="utf-8",
    )
    fake_python.chmod(0o755)

    result = subprocess.run(
        [str(CI / "notify_telegram.sh"), "--success", "Concluído", "Tudo certo"],
        env={
            **os.environ,
            "STREAMWORKS_ROOT": str(tmp_path),
            "STREAMWORKS_ENV_FILE": str(env_file),
            "STREAMWORKS_TELEGRAM_EVENT_KEY": "run-1:completed",
            "INVOCATION": str(invocation),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    recorded = invocation.read_text(encoding="utf-8").splitlines()
    assert recorded[0] == "run-1:completed"
    assert recorded[1].endswith("telegram_outbox.py")
    assert recorded[2:] == ["success", "Concluído", "Tudo certo"]


def test_telegram_rejects_http_or_bot_api_failure(tmp_path: Path) -> None:
    result, sent, _args = _notify(
        tmp_path,
        "--warn",
        "Falha",
        "corpo",
        status="400",
        body='{"ok":false,"description":"Bad Request"}',
    )

    assert result.returncode != 0
    assert "Telegram recusou" in result.stderr
    assert "falha texto http=400" in sent.read_text()
    assert "aceito texto" not in sent.read_text()


def test_cron_has_no_unlocked_monthly_truncate() -> None:
    cron = (CI / "install_cron_remote.sh").read_text()
    managed = cron.split("<<EOF", 1)[1]

    assert "truncate -s 0" not in managed
    retention = (CI / "retention_remote.sh").read_text()
    assert "rotate_operational_logs" in retention
    assert "sidecars SQLite residuais de backups" in retention


def test_backup_is_locked_verified_and_notifies() -> None:
    backup = (CI / "backup_state.sh").read_text()

    assert "flock -w" in backup
    assert "quick_check" in backup
    assert "tar -tzf" in backup
    assert 'tar -C "$ROOT"' in backup
    assert "2>/dev/null || true" not in backup
    assert "Backup semanal concluído" in backup
    assert "Backup semanal falhou" in backup
    assert 'rm -f "${DEST}/${name}-${DATE}.db-wal"' in backup


def test_maintenance_failures_have_notifications_and_nonzero_status() -> None:
    retention = (CI / "retention_remote.sh").read_text()
    source_health = (CI / "source_health_remote.sh").read_text()

    assert "Retenção falhou" in retention
    assert "Retenção adiada" in retention
    assert "STREAMWORKS_SOURCE_HEALTH_LOCK_WAIT:-14400" in source_health
    assert 'exit "$summary_rc"' in source_health
    assert '"$NOTIFY" --error "Saúde das fontes falhou"' in source_health
    assert "Discovery roda diariamente às 02:00" in source_health


def test_full_validation_messages_use_real_newlines_and_long_lock_wait() -> None:
    full = (CI / "run_full_validation_remote.sh").read_text()

    assert "STREAMWORKS_FULL_LOCK_WAIT:-14400" in full
    assert "\\nStreams funcionais" not in full
    assert "snapshot_files_verified" in full
    assert "streams_tested" in full
    assert 'gzip -f "$failed_cache"' in full
