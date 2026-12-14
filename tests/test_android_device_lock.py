"""Trava por aparelho de ``tools/android_device.sh`` (ATV-13).

Nenhum teste toca em aparelho: o ``adb`` é um script falso que só registra
como foi chamado, e as travas ficam num diretório temporário.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEVICE_SH = ROOT / "tools" / "android_device.sh"
SERIAL = "serial-de-teste"
LOCK_BUSY = 4
HOLD = "echo pronto; read _ || true"

pytestmark = pytest.mark.skipif(
    shutil.which("flock") is None, reason="a trava usa flock (util-linux)"
)

FAKE_ADB = """#!/bin/sh
# adb falso: registra a chamada e quem segurava a trava da TV naquele momento.
{
    echo "adb $*"
    owner="$XDG_RUNTIME_DIR/streamworks-device-tv.lock.owner"
    if [ -f "$owner" ]; then
        sed 's/^/  dono: /' "$owner"
    fi
} >>"$FAKE_ADB_LOG"
if [ -n "${FAKE_ADB_HANG:-}" ]; then
    exec sleep 60
fi
"""


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    adb = bin_dir / "adb"
    adb.write_text(FAKE_ADB, encoding="utf-8")
    adb.chmod(0o755)
    base = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("STREAMWORKS_", "ANDROID_"))
    }
    base.update(
        {
            "PATH": f"{bin_dir}{os.pathsep}{base['PATH']}",
            "ADB": str(adb),
            "HOME": str(tmp_path / "home"),
            "XDG_RUNTIME_DIR": str(runtime),
            "STREAMWORKS_DEVICES_ENV": str(tmp_path / "sem-configuracao.env"),
            "STREAMWORKS_DEVICE": SERIAL,
            "FAKE_ADB_LOG": str(tmp_path / "adb.log"),
        }
    )
    return base


def run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(DEVICE_SH), *args],
        env=env,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def adb_calls(env: dict[str, str]) -> str:
    log = Path(env["FAKE_ADB_LOG"])
    return log.read_text(encoding="utf-8") if log.exists() else ""


def owner_file(env: dict[str, str], target: str = "tv") -> Path:
    return Path(env["XDG_RUNTIME_DIR"]) / f"streamworks-device-{target}.lock.owner"


def wait_until(condition: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 20
    while not condition():
        assert time.monotonic() < deadline, f"não aconteceu em 20 s: {what}"
        time.sleep(0.05)


def start_holder(
    env: dict[str, str], target: str, *extra: str
) -> subprocess.Popen[str]:
    holder = subprocess.Popen(
        [str(DEVICE_SH), "lock", target, "--", "sh", "-c", HOLD, *extra],
        env=env,
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None
    assert holder.stdout.readline().strip() == "pronto"
    return holder


@contextmanager
def holding(
    env: dict[str, str], target: str, *extra: str
) -> Iterator[subprocess.Popen[str]]:
    """Outro processo segura a trava até o bloco terminar."""
    with start_holder(env, target, *extra) as holder:
        assert holder.stdin is not None
        try:
            yield holder
        finally:
            holder.stdin.close()
            holder.wait(timeout=30)


def test_second_lock_is_refused_and_names_the_owner(env: dict[str, str]) -> None:
    with holding(env, "tv") as holder:
        second = run(env, "lock", "tv", "--", "echo", "nao-deve-rodar")
        assert second.returncode == LOCK_BUSY
        assert "nao-deve-rodar" not in second.stdout
        assert "trava 'tv' ocupada" in second.stderr
        assert f"pid {holder.pid}, há " in second.stderr
        assert " s, comando: sh." in second.stderr
        status = run(env, "lock-status", "tv")
        assert status.stdout.startswith(f"tv: pid {holder.pid}, há ")
        assert status.stdout.strip().endswith("comando: sh")
    assert holder.returncode == 0


def test_owner_file_and_messages_never_carry_arguments(env: dict[str, str]) -> None:
    secret_url = "http://stream-sintetico.invalid/ao-vivo.m3u8?token=segredo"
    with holding(env, "tv", "bancada", "--play", secret_url) as holder:
        owner = owner_file(env).read_text(encoding="utf-8").splitlines()
        assert owner[0] == f"pid={holder.pid}"
        assert owner[1].startswith("start=") and owner[1][6:].isdigit()
        assert owner[2:] == ["command=sh"]
        refused = run(env, "keys", "tv", "down")
        status = run(env, "lock-status")
        for text in (refused.stderr, status.stdout, "\n".join(owner)):
            for leaked in ("segredo", "invalid", "--play", "pronto", "bancada"):
                assert leaked not in text


def test_lock_is_released_when_the_command_exits(env: dict[str, str]) -> None:
    with holding(env, "tv"):
        assert owner_file(env).exists()
    assert not owner_file(env).exists()
    assert run(env, "lock-status").stdout.splitlines() == [
        "phone: livre",
        "tv: livre",
        "emulator: livre",
    ]
    again = run(env, "lock", "tv", "--", "echo", "livre-de-novo")
    assert again.returncode == 0
    assert again.stdout.strip() == "livre-de-novo"


def test_lock_exports_target_and_returns_the_command_exit_code(
    env: dict[str, str],
) -> None:
    result = run(
        env,
        "lock",
        "phone",
        "--",
        "sh",
        "-c",
        'echo "$STREAMWORKS_DEVICE_LOCK"; exit 7',
    )
    assert result.returncode == 7
    assert result.stdout.strip() == "phone"


def test_mutating_command_is_refused_while_another_process_holds_the_lock(
    env: dict[str, str], tmp_path: Path
) -> None:
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")
    with holding(env, "tv") as holder:
        for command in (
            ["install", "tv", str(apk)],
            ["open", "tv"],
            ["keys", "tv", "down"],
            ["shot", "tv", os.devnull],
            ["mem", "tv"],
            ["gfx", "tv", "dump"],
        ):
            refused = run(env, *command)
            assert refused.returncode == LOCK_BUSY, command
            assert f"pid {holder.pid}," in refused.stderr
        # Nenhum deles chegou ao aparelho.
        assert adb_calls(env) == ""
        # logs só lê: não entra pela trava.
        logs = run(env, "logs", "tv")
        assert logs.returncode == 0
        assert f"adb -s {SERIAL} logcat -d" in adb_calls(env)


def test_usage_errors_are_reported_before_the_lock(env: dict[str, str]) -> None:
    with holding(env, "tv"):
        for command, message in (
            (["keys", "tv", "tecla-ruim"], "tecla desconhecida"),
            (["keys", "tv"], "keys precisa"),
            (["install", "tv", "inexistente.apk"], "APK não encontrado"),
            (["shot", "tv"], "shot precisa"),
            (["gfx", "tv", "talvez"], "use: gfx"),
            (["open", "geladeira"], "alvo inválido"),
        ):
            wrong = run(env, *command)
            assert wrong.returncode == 1, command
            assert message in wrong.stderr
            assert "ocupada" not in wrong.stderr
    with holding(env, "emulator"):
        wrong = run(env, "emulator", "talvez")
        assert wrong.returncode == 1
        assert "use: emulator up" in wrong.stderr
    assert adb_calls(env) == ""


def test_locks_are_per_target(env: dict[str, str]) -> None:
    with holding(env, "tv"):
        phone = run(env, "keys", "phone", "down")
        assert phone.returncode == 0
        assert f"adb -s {SERIAL} shell input keyevent DPAD_DOWN" in adb_calls(env)


def test_command_nested_inside_the_lock_proceeds(env: dict[str, str]) -> None:
    result = run(env, "lock", "tv", "--", str(DEVICE_SH), "keys", "tv", "down", "ok")
    assert result.returncode == 0, result.stderr
    calls = adb_calls(env)
    assert f"adb -s {SERIAL} shell input keyevent DPAD_DOWN" in calls
    assert f"adb -s {SERIAL} shell input keyevent DPAD_CENTER" in calls
    # O dono registrado é o "lock" de fora; só o programa e o subcomando.
    assert calls.count("dono: command=android_device.sh keys\n") == 2
    assert run(env, "lock-status", "tv").stdout.strip() == "tv: livre"


def test_nested_locks_keep_every_target_held(env: dict[str, str]) -> None:
    script = (
        'echo "$STREAMWORKS_DEVICE_LOCK"; '
        f"{DEVICE_SH} keys tv down && {DEVICE_SH} keys phone up && "
        f"{DEVICE_SH} lock-status tv phone"
    )
    result = run(
        env,
        "lock",
        "tv",
        "--",
        str(DEVICE_SH),
        "lock",
        "phone",
        "--",
        "sh",
        "-c",
        script,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "tv phone"
    assert lines[1].startswith("tv: pid ")
    assert lines[2].startswith("phone: pid ")
    calls = adb_calls(env)
    assert f"adb -s {SERIAL} shell input keyevent DPAD_DOWN" in calls
    assert f"adb -s {SERIAL} shell input keyevent DPAD_UP" in calls
    assert run(env, "lock-status", "tv", "phone").stdout.splitlines() == [
        "tv: livre",
        "phone: livre",
    ]


def test_mutating_command_alone_takes_the_lock_for_its_duration(
    env: dict[str, str],
) -> None:
    result = run(env, "keys", "tv", "down")
    assert result.returncode == 0, result.stderr
    calls = adb_calls(env)
    assert f"adb -s {SERIAL} shell input keyevent DPAD_DOWN" in calls
    # Enquanto o adb rodava, a trava tinha dono; depois, ficou livre.
    assert "dono: pid=" in calls
    assert "dono: command=android_device.sh keys\n" in calls
    assert run(env, "lock-status", "tv").stdout.strip() == "tv: livre"
    assert not owner_file(env).exists()


def test_forged_lock_variable_does_not_bypass_the_owner(env: dict[str, str]) -> None:
    with holding(env, "tv") as holder:
        forged = {
            **env,
            "STREAMWORKS_DEVICE_LOCK": "tv",
            "STREAMWORKS_DEVICE_LOCK_PID": str(holder.pid),
        }
        refused = run(forged, "keys", "tv", "down")
        assert refused.returncode == LOCK_BUSY
        assert run(forged, "holds", "tv").returncode == 1
        assert adb_calls(env) == ""


def test_wait_gives_up_with_the_same_refusal(env: dict[str, str]) -> None:
    with holding(env, "tv"):
        waited = run(env, "lock", "tv", "--wait", "1", "--", "echo", "nao")
        assert waited.returncode == LOCK_BUSY
        assert "nao" not in waited.stdout


def test_emulator_commands_use_the_emulator_lock(env: dict[str, str]) -> None:
    with holding(env, "emulator"):
        refused = run(env, "emulator", "down")
        assert refused.returncode == LOCK_BUSY
        assert "trava 'emulator' ocupada" in refused.stderr
        assert adb_calls(env) == ""
    free = run(env, "emulator", "down")
    assert free.returncode == 0
    assert "adb devices" in adb_calls(env)


def test_killing_the_lock_wrapper_keeps_the_lock_with_the_running_child(
    env: dict[str, str],
) -> None:
    holder = start_holder(env, "tv")
    assert holder.stdin is not None
    try:
        holder.send_signal(signal.SIGKILL)
        holder.wait(timeout=30)
        # O filho ("sh -c ...") continua vivo e é ele quem segura a trava.
        status = run(env, "lock-status", "tv")
        assert status.stdout.startswith(f"tv: pid {holder.pid}, há ")
        assert (
            "esse processo terminou; um filho dele ainda usa o aparelho"
            in status.stdout
        )
        for command in (["lock", "tv", "--", "echo", "nao"], ["keys", "tv", "down"]):
            refused = run(env, *command)
            assert refused.returncode == LOCK_BUSY, command
            assert "nao" not in refused.stdout
        assert adb_calls(env) == ""
    finally:
        holder.stdin.close()  # o filho sai do read e termina
    wait_until(
        lambda: run(env, "lock-status", "tv").stdout.strip() == "tv: livre",
        "trava livre depois que o filho terminou",
    )
    holder.stdout.close()  # type: ignore[union-attr]
    holder.stderr.close()  # type: ignore[union-attr]
    again = run(env, "lock", "tv", "--", "echo", "agora-sim")
    assert again.returncode == 0
    assert again.stdout.strip() == "agora-sim"


def test_stale_owner_file_reads_free_and_the_next_taker_overwrites_it(
    env: dict[str, str],
) -> None:
    # "keys" segura a trava no próprio processo; o adb (aqui preso num sleep)
    # roda sem o descritor dela, como o servidor do adb de verdade.
    hang = {**env, "FAKE_ADB_HANG": "1"}
    with subprocess.Popen(
        [str(DEVICE_SH), "keys", "tv", "down"],
        env=hang,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as holder:
        try:
            wait_until(lambda: "input keyevent" in adb_calls(env), "adb chamado")
            assert run(env, "lock-status", "tv").stdout.startswith(
                f"tv: pid {holder.pid},"
            )
            holder.send_signal(signal.SIGKILL)
            holder.wait(timeout=30)
            # O dono morreu sem apagar o arquivo, e o adb órfão não herdou a trava.
            assert (
                owner_file(env)
                .read_text(encoding="utf-8")
                .startswith(f"pid={holder.pid}\n")
            )
            assert run(env, "lock-status", "tv").stdout.strip() == "tv: livre"
            taker = run(env, "lock", "tv", "--", "cat", str(owner_file(env)))
            assert taker.returncode == 0, taker.stderr
            new_owner = taker.stdout.splitlines()
            assert new_owner[0].startswith("pid=")
            assert new_owner[0] != f"pid={holder.pid}"
            assert new_owner[2] == "command=cat"
            assert not owner_file(env).exists()
        finally:
            os.killpg(holder.pid, signal.SIGKILL)


def test_status_probe_does_not_make_a_taker_fail(
    env: dict[str, str], tmp_path: Path
) -> None:
    stop = tmp_path / "parar"
    loop = f'while [ ! -e "{stop}" ]; do "{DEVICE_SH}" lock-status tv >/dev/null; done'
    with subprocess.Popen(["sh", "-c", loop], env=env, cwd=ROOT) as prober:
        try:
            for attempt in range(25):
                taken = run(env, "lock", "tv", "--", "true")
                assert taken.returncode == 0, (attempt, taken.stderr)
        finally:
            stop.touch()
            prober.wait(timeout=30)


def test_lock_directory_has_no_tmp_fallback(
    env: dict[str, str], tmp_path: Path
) -> None:
    missing = {**env, "STREAMWORKS_LOCK_DIR": str(tmp_path / "nao-existe")}
    for command in (
        ["lock", "tv", "--", "echo", "nao"],
        ["keys", "tv", "down"],
        ["lock-status"],
    ):
        result = run(missing, *command)
        assert result.returncode == 1, command
        assert "sem diretório gravável para as travas" in result.stderr
        assert "ocupada" not in result.stderr
        assert "nao" not in result.stdout
    assert adb_calls(env) == ""

    chosen = tmp_path / "travas"
    chosen.mkdir()
    override = {**env, "STREAMWORKS_LOCK_DIR": str(chosen)}
    assert run(override, "lock", "tv", "--", "true").returncode == 0
    assert [path.name for path in chosen.iterdir()] == ["streamworks-device-tv.lock"]
    assert not list(Path(env["XDG_RUNTIME_DIR"]).iterdir())


def test_missing_flock_is_an_environment_error_not_a_busy_lock(
    env: dict[str, str], tmp_path: Path
) -> None:
    only_sh = tmp_path / "so-sh"
    only_sh.mkdir()
    shell = shutil.which("sh")
    assert shell is not None
    (only_sh / "sh").symlink_to(shell)
    result = subprocess.run(
        [shell, str(DEVICE_SH), "lock", "tv", "--", "echo", "nao"],
        env={**env, "PATH": str(only_sh)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 1
    assert "precisa do flock" in result.stderr
    assert "nao" not in result.stdout


def test_lock_rejects_bad_usage(env: dict[str, str]) -> None:
    bad_target = run(env, "lock", "geladeira", "--", "true")
    assert bad_target.returncode == 1
    assert "trava inválida" in bad_target.stderr
    no_command = run(env, "lock", "tv", "--")
    assert no_command.returncode == 1
    assert "use: lock" in no_command.stderr
    bad_wait = run(env, "lock", "tv", "--wait", "já", "--", "true")
    assert bad_wait.returncode == 1
    assert "--wait precisa de segundos inteiros" in bad_wait.stderr
    # Todo argumento do lock-status é conferido, não só o primeiro.
    mixed = run(env, "lock-status", "tv", "geladeira")
    assert mixed.returncode == 1
    assert "trava inválida: 'geladeira'" in mixed.stderr
    assert mixed.stdout == ""
    usage = run(env, "help")
    assert "lock <phone|tv|emulator>" in usage.stdout
    assert "lock-status" in usage.stdout
    assert "STREAMWORKS_LOCK_DIR" in usage.stdout


def test_refusal_does_not_depend_on_the_decimal_separator_of_the_locale(
    env: dict[str, str],
) -> None:
    # Na caixa (2026-12-14), com o locale pt_BR, o `flock -w 0.3` da segunda
    # tentativa falhava com "valor de inacção inválido" antes da recusa.
    locales = subprocess.run(
        ["locale", "-a"], capture_output=True, text=True, check=False
    ).stdout
    comma = next(
        (
            name
            for name in locales.split()
            if name.lower().startswith(("pt_br", "de_de", "fr_fr"))
        ),
        None,
    )
    if comma is None:
        pytest.skip("sem locale de vírgula decimal instalado")
    localized = {**env, "LC_ALL": comma, "LANG": comma}
    with holding(env, "tv"):
        second = run(localized, "lock", "tv", "--", "echo", "nao-deve-rodar")
        assert second.returncode == LOCK_BUSY
        assert "flock:" not in second.stderr
        assert "nao-deve-rodar" not in second.stdout
