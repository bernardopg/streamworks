"""tools/ci/post_publish.sh: derivados do snapshot em todo run publicado."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tools" / "ci" / "post_publish.sh"
sys.path.insert(0, str(REPO / "tools" / "ci"))

import run_state  # noqa: E402


def _fake_root(tmp_path: Path, *, fail: str = "") -> tuple[Path, Path]:
    """Raiz falsa: o "python" só registra os argumentos e falha no passo pedido."""
    calls = tmp_path / "calls.txt"
    python = tmp_path / "python"
    python.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$@" >> "{calls}"\n'
        f'case "$*" in *{fail or "nada-falha"}*) exit 3 ;; esac\n'
        "exit 0\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    return python, calls


def _run(tmp_path: Path, python: Path, **env: str) -> subprocess.CompletedProcess:
    log = tmp_path / "run.log"
    return subprocess.run(
        ["bash", str(SCRIPT), str(log)],
        env={
            **os.environ,
            "STREAMWORKS_ROOT": "/opt/x",
            "STREAMWORKS_PYTHON": str(python),
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_builds_country_playlist_then_index(tmp_path: Path) -> None:
    python, calls = _fake_root(tmp_path)
    result = _run(tmp_path, python)
    assert result.returncode == 0
    lines = calls.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "/opt/x/src/country_playlist.py --pais BR --refresh-reference",
        "/opt/x/src/channel_index_build.py",
        "/opt/x/src/channel_index_build.py --verify",
        "/opt/x/tools/audit_channel_classification.py --index "
        "/opt/x/data/channel_index.db --profiles /opt/x/config/profiles.json "
        "--limit 10 --json /opt/x/data/reports/classification-audit.json",
    ]
    log = (tmp_path / "run.log").read_text(encoding="utf-8")
    assert "playlist do Brasil ok" in log
    assert "índice de canais ok" in log
    assert "conferência do índice ok" in log
    assert "auditoria da classificação ok" in log


def test_failure_is_logged_and_never_fails_the_run(tmp_path: Path) -> None:
    python, calls = _fake_root(tmp_path, fail="country_playlist")
    result = _run(tmp_path, python)
    assert result.returncode == 0
    # O índice sai mesmo com a playlist do país falhando.
    assert "channel_index_build.py" in calls.read_text(encoding="utf-8")
    log = (tmp_path / "run.log").read_text(encoding="utf-8")
    assert "playlist do Brasil falhou (rc=3)" in log


def test_skip_switch(tmp_path: Path) -> None:
    python, calls = _fake_root(tmp_path)
    result = _run(tmp_path, python, STREAMWORKS_SKIP_POST_PUBLISH="1")
    assert result.returncode == 0
    assert not calls.exists()


def test_every_run_script_calls_it_and_the_laptop_job_does_not() -> None:
    """Gatilho nenhum (timer, cron, bot) pode publicar sem montar o índice."""
    ci = REPO / "tools" / "ci"
    for name in ("run_pipeline_remote.sh", "run_full_validation_remote.sh"):
        assert "tools/ci/post_publish.sh" in (ci / name).read_text(encoding="utf-8")
    laptop = (ci / "laptop_job.sh").read_text(encoding="utf-8")
    assert "channel_index_build.py" not in laptop
    assert "country_playlist.py" not in laptop


def _real_root(tmp_path: Path, *, fail: str) -> tuple[Path, Path, Path]:
    """Raiz com o run_state.py de verdade; os outros passos são falsos."""
    root = tmp_path / "root"
    (root / "tools" / "ci").mkdir(parents=True)
    (root / "tools" / "ci" / "run_state.py").symlink_to(
        REPO / "tools" / "ci" / "run_state.py"
    )
    python = tmp_path / "python"
    python.write_text(
        "#!/usr/bin/env bash\n"
        f'case "$1" in *run_state.py) exec "{sys.executable}" "$@" ;; esac\n'
        f'case "$*" in *{fail}*) exit 4 ;; esac\n'
        "exit 0\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    sent = tmp_path / "sent.txt"
    notify = tmp_path / "notify.sh"
    notify.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$STREAMWORKS_TELEGRAM_EVENT_KEY" "$@" >> "{sent}"\n',
        encoding="utf-8",
    )
    notify.chmod(0o755)
    run_state.record_start(
        root, run_id="run-ops02", kind="daily", preset="sweet-daily", slot="t"
    )
    return root, python, notify


def test_failed_step_is_recorded_and_warned_in_the_same_run(tmp_path: Path) -> None:
    """OPS-02: índice que não sai gera aviso no mesmo run."""
    root, python, notify = _real_root(tmp_path, fail="--verify")
    result = _run(
        tmp_path,
        python,
        STREAMWORKS_ROOT=str(root),
        STREAMWORKS_RUN_ID="run-ops02",
        STREAMWORKS_NOTIFY_SCRIPT=str(notify),
    )
    assert result.returncode == 0
    state = json.loads(
        (root / "data" / "run-state" / "run-run-ops02.json").read_text("utf-8")
    )
    block = state["post_publish"]
    assert block["status"] == "failed"
    assert block["failed_steps"] == ["index-check"]
    assert block["steps"]["channel-index"]["status"] == "ok"
    assert block["steps"]["index-check"]["detail"] == "rc=4"
    # O run segue publicado: o status terminal não muda.
    assert state["status"] == "running"
    sent = (tmp_path / "sent.txt").read_text("utf-8")
    assert sent.startswith("run-ops02:post-publish-failed\n--warn\n")
    assert "Derivados do snapshot falharam" in sent
    assert "conferência do índice (rc=4)" in sent


def test_no_warning_when_everything_passes_or_notify_is_off(tmp_path: Path) -> None:
    root, python, notify = _real_root(tmp_path, fail="nada-falha")
    env = {
        "STREAMWORKS_ROOT": str(root),
        "STREAMWORKS_RUN_ID": "run-ops02",
        "STREAMWORKS_NOTIFY_SCRIPT": str(notify),
    }
    assert _run(tmp_path, python, **env).returncode == 0
    state = run_state._read(root / "data" / "run-state" / "run-run-ops02.json")
    assert state["post_publish"]["status"] == "ok"
    assert not (tmp_path / "sent.txt").exists()

    root2, python2, _ = _real_root(tmp_path / "off", fail="channel_index_build")
    result = _run(
        tmp_path,
        python2,
        **{**env, "STREAMWORKS_ROOT": str(root2)},
        STREAMWORKS_POST_PUBLISH_NOTIFY="0",
    )
    assert result.returncode == 0
    assert not (tmp_path / "sent.txt").exists()


def test_manual_run_without_run_id_warns_without_event_key(tmp_path: Path) -> None:
    root, python, notify = _real_root(tmp_path, fail="country_playlist")
    result = _run(
        tmp_path,
        python,
        STREAMWORKS_ROOT=str(root),
        STREAMWORKS_RUN_ID="",
        STREAMWORKS_NOTIFY_SCRIPT=str(notify),
    )
    assert result.returncode == 0
    sent = (tmp_path / "sent.txt").read_text("utf-8")
    assert sent.startswith("\n--warn\n")
    assert "Run: manual" in sent
    state = run_state._read(root / "data" / "run-state" / "run-run-ops02.json")
    assert "post_publish" not in state


def test_unrecorded_step_and_failed_notify_are_logged(tmp_path: Path) -> None:
    root, python, _ = _real_root(tmp_path, fail="country_playlist")
    broken = tmp_path / "broken.sh"
    broken.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    broken.chmod(0o755)
    result = _run(
        tmp_path,
        python,
        STREAMWORKS_ROOT=str(root),
        STREAMWORKS_RUN_ID="run-desconhecido",
        STREAMWORKS_NOTIFY_SCRIPT=str(broken),
    )
    assert result.returncode == 0
    log = (tmp_path / "run.log").read_text("utf-8")
    assert "não foi possível gravar country-playlist no run-state" in log
    assert "aviso no Telegram não enviado" in log


def test_no_notify_flag_reaches_post_publish() -> None:
    script = (REPO / "tools" / "ci" / "run_pipeline_remote.sh").read_text("utf-8")
    assert 'STREAMWORKS_POST_PUBLISH_NOTIFY="$POST_PUBLISH_NOTIFY"' in script


def test_every_step_of_the_script_is_accepted_by_run_state(tmp_path: Path) -> None:
    """AUD-45: passo novo no post_publish.sh sem entrada em POST_PUBLISH_STEPS.

    O argparse do run_state.py recusava ``--step funnel`` e o passo nunca
    chegava ao run-state. Lê os nomes do próprio script para que o próximo
    passo novo não repita o erro.
    """
    script = SCRIPT.read_text(encoding="utf-8")
    steps = re.findall(r"^\s*step\s+([a-z][a-z0-9-]*)\s", script, flags=re.MULTILINE)
    assert "funnel" in steps
    assert len(steps) >= 5
    assert set(steps) <= run_state.POST_PUBLISH_STEPS
    root = tmp_path / "root"
    run_state.record_start(
        root, run_id="run-aud45", kind="daily", preset="sweet-daily", slot="t"
    )
    for name in steps:
        result = subprocess.run(
            [
                sys.executable,
                str(REPO / "tools" / "ci" / "run_state.py"),
                "--root",
                str(root),
                "post-publish",
                "--run-id",
                "run-aud45",
                "--step",
                name,
                "--status",
                "ok",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, (name, result.stderr)
    state = run_state._read(root / "data" / "run-state" / "run-run-aud45.json")
    assert set(state["post_publish"]["steps"]) == set(steps)


def test_post_publish_seals_only_verified_package(tmp_path: Path) -> None:
    root = tmp_path / "root"
    snap = root / "playlists/snapshots/run-b"
    snap.mkdir(parents=True, mode=0o700)
    (root / "playlists/current").mkdir()
    (root / "data/reports").mkdir(parents=True)
    (root / "playlists/current.json").write_text('{"run_id":"run-b"}')
    (snap / "manifest.json").write_text('{"sha256":{}}')
    (snap / "functional.m3u").write_text("B")
    (root / "playlists/current/pais-pt.m3u").write_text("antigo")
    python = tmp_path / "python"
    python.write_text("""#!/usr/bin/env bash
case "$*" in
  *catalog_v3.py*)
    mkdir -p "$(dirname "$3")/catalog-v3"
    echo partial > "$(dirname "$3")/catalog-v3/manifest.json"
    case "$*" in *--verify*) exit 5 ;; esac
    exit 0 ;;
  *--verify*) exit "$VERIFY" ;;
esac
args="$*"
while [ "$#" -gt 1 ]; do
  case "$1" in
    --output|--json) echo "$args" > "$2" ;;
  esac
  shift
done
exit 0
""")
    python.chmod(0o755)
    env = {"STREAMWORKS_ROOT": str(root), "STREAMWORKS_POST_PUBLISH_NOTIFY": "0"}
    assert _run(tmp_path, python, VERIFY="2", **env).returncode == 0
    assert not (snap / "derived").exists()
    assert (snap / ".derived-failed").exists()
    assert _run(tmp_path, python, VERIFY="0", **env).returncode == 0
    assert not (snap / ".derived-failed").exists()
    index = snap / "derived/channel_index.db"
    assert "--pais PT" in (snap / "derived/pais-pt.m3u").read_text()
    assert index.samefile(root / "data/channel_index.db")
    assert "--run-id run-b" in index.read_text()
    assert str(snap / "functional.m3u") in index.read_text()
    assert (
        str(snap / "functional.m3u")
        in (snap / "derived/brasil-completa.m3u").read_text()
    )
    assert (snap / "manifest.json").read_text() == '{"sha256":{}}'
    assert "catálogo v3 falhou (rc=5)" in (tmp_path / "run.log").read_text()
    assert not (snap / "derived/catalog-v3").exists()
