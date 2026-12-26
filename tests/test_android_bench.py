"""Bancada do app Android (ATV-13): leitor das saídas do adb, script e relatório.

Tudo aqui é sintético: as saídas imitam o Android 7 da caixa de TV e um
Android atual, e o script roda contra um ``adb`` falso. Nenhum aparelho,
serial, host ou fonte real.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH_SH = ROOT / "tools" / "android_bench.sh"
DEVICE_SH = ROOT / "tools" / "android_device.sh"
SERIAL = "serial-de-teste"
PACKAGE = "com.streamworks.android"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


parse = _load("android_bench_parse")
report = _load("android_bench_report")

# --- saídas sintéticas do adb -------------------------------------------------

AM_START_API25 = """Starting: Intent { cmp=com.streamworks.android/.MainActivity }
Status: ok
Activity: com.streamworks.android/.MainActivity
ThisTime: 1880
TotalTime: 1880
WaitTime: 1921
Complete
"""

AM_START_NEW = """Starting: Intent { cmp=com.streamworks.android/.MainActivity }
Status: ok
LaunchState: COLD
Activity: com.streamworks.android/.MainActivity
TotalTime: 512
WaitTime: 520
Complete
"""

LOGCAT_API25 = """--------- beginning of system
12-13 10:00:01.000  1234  1260 I ActivityManager: Displayed com.outro.app/.Main: +9s1ms
12-13 10:00:02.000  1234  1260 I ActivityManager: Displayed com.streamworks.android/.MainActivity: +1s880ms
12-13 10:00:03.500  1234  1260 I ActivityManager: Fully drawn com.streamworks.android/.MainActivity: +3s120ms
"""

LOGCAT_NEW = """--------- beginning of main
12-13 10:00:02.000  1500  1600 I ActivityTaskManager: Displayed com.streamworks.android.debug/com.streamworks.android.MainActivity for user 0: +7s7ms
12-13 10:00:02.100  1500  1600 I ActivityTaskManager: Displayed com.streamworks.android/.MainActivity for user 0: +512ms (total +1s20ms)
12-13 10:00:02.900  1500  1600 I ActivityTaskManager: Fully drawn com.streamworks.android/.MainActivity: +1m2s3ms
"""

MEMINFO_API25 = """Applications Memory Usage (in Kilobytes):
Uptime: 100000 Realtime: 100000

** MEMINFO in pid 4321 [com.streamworks.android] **
                   Pss  Private  Private  SwapPss     Heap     Heap     Heap
                 Total    Dirty    Clean    Dirty     Size    Alloc     Free
                ------   ------   ------   ------   ------   ------   ------
  Native Heap    11000    10900        0        0    20000    15000     5000
  Dalvik Heap   104000   103900        0        0   120000   100000    20000
        TOTAL   146432   130000     5000        0   140000   115000    25000

 App Summary
                       Pss(KB)
                        ------
           Java Heap:   107520
         Native Heap:    11264
                Code:     9000
               Stack:      200
            Graphics:        0
       Private Other:     5000
              System:    13448

               TOTAL:   146432       TOTAL SWAP PSS:        0
"""

MEMINFO_NEW = """Applications Memory Usage (in Kilobytes):

** MEMINFO in pid 9876 [com.streamworks.android] **
 App Summary
                       Pss(KB)                        Rss(KB)
                        ------                         ------
           Java Heap:    15360                          22000
         Native Heap:     9216                          11000
                Code:     8000                          30000

           TOTAL PSS:    51200            TOTAL RSS:    95000       TOTAL SWAP PSS:      100
"""

MEMINFO_TABLE_ONLY = """** MEMINFO in pid 1 [com.streamworks.android] **
  Native Heap     1000     1000        0        0
        TOTAL    40960    30000     5000        0
"""

GFXINFO_API25 = """Applications Graphics Acceleration Info:
Uptime: 100000 Realtime: 100000

** Graphics info for pid 4321 [com.streamworks.android] **

Stats since: 99000000000ns
Total frames rendered: 320
Janky frames: 40 (12.50%)
50th percentile: 19ms
90th percentile: 24ms
95th percentile: 27ms
99th percentile: 40ms
Number Missed Vsync: 3
"""

GFXINFO_NEW = """** Graphics info for pid 9876 [com.streamworks.android] **

Total frames rendered: 412
Janky frames: 9 (2,18%)
Janky frames (legacy): 61 (14,81%)
50th percentile: 7ms
90th percentile: 11ms
95th percentile: 14ms
99th percentile: 22ms
"""

PACKAGE_DUMP = """Packages:
  Package [com.streamworks.android] (abc1234):
    versionCode=54 minSdk=24 targetSdk=36
    versionName=1.24.0
    flags=[ HAS_CODE ALLOW_CLEAR_USER_DATA ]
Dexopt state:
  [com.streamworks.android]
    Instruction Set: arm
      status: /data/app/com.streamworks.android-1/oat/arm/base.odex [compilation_filter=speed, status=kOatUpToDate]
"""
APK_SHA = "0123456789abcdef" * 4

EVENTS = "\n".join(
    [
        '{"ts":"2026-12-13T10:00:00Z","elapsed_ms":"1000","category":"catalog","event":"home_slice_loaded","run_id":"a"}',
        '{"ts":"2026-12-13T10:00:02Z","elapsed_ms":"3000","category":"catalog","event":"cache_loaded","sources":"10"}',
        "linha quebrada que não é JSON",
        '{"ts":"2026-12-13T10:05:00Z","elapsed_ms":"500000","category":"player","event":"ready"}',
        '{"ts":"2026-12-13T10:06:00Z","elapsed_ms":"600000","category":"catalog","event":"home_slice_loaded","run_id":"b"}',
        '{"ts":"2026-12-13T10:06:10Z","elapsed_ms":"610500","category":"catalog","event":"cache_loaded","sources":"10"}',
        "",
    ]
)

# --- leitor ------------------------------------------------------------------


def test_am_start_total_time_in_both_formats() -> None:
    assert parse.parse_am_start(AM_START_API25) == 1880
    assert parse.parse_am_start(AM_START_NEW) == 512
    assert parse.parse_am_start("Error: Activity class does not exist.") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1s880ms", 1880), ("512ms", 512), ("1m2s3ms", 62003), ("3s", 3000), ("?", None)],
)
def test_logcat_duration(text: str, expected: int | None) -> None:
    assert parse.parse_duration_ms(text) == expected


def test_launch_log_picks_the_package_and_both_formats() -> None:
    assert parse.parse_launch_log(LOGCAT_API25, PACKAGE) == {
        "displayed_ms": 1880,
        "fully_drawn_ms": 3120,
    }
    # O debug (outro pacote) e o "(total ...)" não confundem a leitura.
    assert parse.parse_launch_log(LOGCAT_NEW, PACKAGE) == {
        "displayed_ms": 512,
        "fully_drawn_ms": 62003,
    }
    assert (
        parse.parse_launch_log(LOGCAT_NEW, f"{PACKAGE}.debug")["displayed_ms"] == 7007
    )
    assert parse.parse_launch_log("", PACKAGE) == {
        "displayed_ms": None,
        "fully_drawn_ms": None,
    }


def test_launch_log_uses_the_last_occurrence() -> None:
    twice = LOGCAT_API25 + LOGCAT_API25.replace("+1s880ms", "+2s5ms")
    assert parse.parse_launch_log(twice, PACKAGE)["displayed_ms"] == 2005


def test_meminfo_in_both_formats() -> None:
    assert parse.parse_meminfo(MEMINFO_API25) == {
        "pss_kb": 146432,
        "java_heap_kb": 107520,
        "native_heap_kb": 11264,
    }
    assert parse.parse_meminfo(MEMINFO_NEW) == {
        "pss_kb": 51200,
        "java_heap_kb": 15360,
        "native_heap_kb": 9216,
    }
    assert parse.parse_meminfo(MEMINFO_TABLE_ONLY) == {
        "pss_kb": 40960,
        "java_heap_kb": None,
        "native_heap_kb": None,
    }
    assert parse.parse_meminfo("No process found for: x")["pss_kb"] is None


def test_gfxinfo_in_both_formats() -> None:
    assert parse.parse_gfxinfo(GFXINFO_API25) == {
        "frames": 320,
        "janky_frames": 40,
        "janky_pct": 12.5,
        "p50_ms": 19,
        "p90_ms": 24,
        "p95_ms": 27,
        "p99_ms": 40,
    }
    new = parse.parse_gfxinfo(GFXINFO_NEW)
    # Vírgula decimal do aparelho em pt-BR; a linha "(legacy)" fica de fora.
    assert (new["frames"], new["janky_frames"], new["janky_pct"]) == (412, 9, 2.18)
    assert (new["p50_ms"], new["p99_ms"]) == (7, 22)
    assert set(parse.parse_gfxinfo("").values()) == {None}


def test_package_version_and_du() -> None:
    assert parse.parse_package_version(PACKAGE_DUMP) == {
        "version_name": "1.24.0",
        "version_code": 54,
    }
    assert parse.parse_package_version("") == {
        "version_name": None,
        "version_code": None,
    }
    assert parse.parse_du_kb("198656\tfiles\n") == 198656
    assert parse.parse_du_kb("du: files: Permission denied\n") is None


def test_debuggable_flag_and_apk_hash() -> None:
    assert parse.parse_debuggable(PACKAGE_DUMP) is False
    debug = PACKAGE_DUMP.replace("flags=[ HAS_CODE", "pkgFlags=[ DEBUGGABLE HAS_CODE")
    assert parse.parse_debuggable(debug) is True
    assert parse.parse_debuggable("versionName=1.0\n") is None
    assert parse.parse_sha256(f"{APK_SHA}  /data/app/base.apk\n") == APK_SHA
    assert parse.parse_sha256("sha256sum: not found\n") is None
    assert parse.parse_sha256(APK_SHA + "0") is None


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("MXQ Pro 4K 5G\r\n", "MXQ Pro 4K 5G"),
        ("Caixa Sintética", "Caixa Sintetica"),
        ("<b>x</b> | `a` & 192.0.2.7:5555\nlinha", "bxb a 192.0.2.75555 linha"),
        ("m" * 90, "m" * 40),
        ("   \n", None),
        ("\u4e2d\u6587", None),
    ],
)
def test_device_text_is_sanitized(raw: str, clean: str | None) -> None:
    assert parse.sanitize_text(raw) == clean


def test_catalog_load_uses_the_last_pair_of_events() -> None:
    assert parse.catalog_load_ms(EVENTS) == 10500


def test_catalog_load_rejects_incomplete_or_rebooted_pairs() -> None:
    def line(event: str, elapsed: object) -> str:
        return json.dumps({"elapsed_ms": elapsed, "event": event})

    assert parse.catalog_load_ms("") is None
    assert parse.catalog_load_ms(line("home_slice_loaded", "10")) is None
    assert parse.catalog_load_ms(line("cache_loaded", "10")) is None
    # O relógio monotônico voltou a zero (aparelho reiniciou entre os dois).
    rebooted = "\n".join(
        [line("home_slice_loaded", "9000"), line("cache_loaded", "40")]
    )
    assert parse.catalog_load_ms(rebooted) is None
    garbage = "\n".join(['["lista"]', line("cache_loaded", "abc"), line("x", None)])
    assert parse.catalog_load_ms(garbage) is None


def _write_raw(raw: Path, *, api25: bool = True) -> None:
    raw.mkdir(parents=True, exist_ok=True)
    start, logcat, mem, gfx = (
        (AM_START_API25, LOGCAT_API25, MEMINFO_API25, GFXINFO_API25)
        if api25
        else (AM_START_NEW, LOGCAT_NEW, MEMINFO_NEW, GFXINFO_NEW)
    )
    (raw / "package.txt").write_text(PACKAGE_DUMP, encoding="utf-8")
    (raw / "run1-start.txt").write_text(start, encoding="utf-8")
    (raw / "run1-logcat.txt").write_text(logcat, encoding="utf-8")
    (raw / "run1-mem-idle.txt").write_text(mem, encoding="utf-8")
    (raw / "run1-gfx.txt").write_text(gfx, encoding="utf-8")
    (raw / "run1-mem-after.txt").write_text(MEMINFO_NEW, encoding="utf-8")


def _assemble(raw: Path, out: Path, *extra: str, expected: int = 0) -> dict[str, Any]:
    code = parse.main(
        [
            "assemble",
            *("--raw", str(raw), "--out", str(out)),
            *("--label", "antes", "--target", "tv", "--package", PACKAGE),
            *("--runs", "2", "--started-at", "2026-12-13T10:00:00Z"),
            *extra,
        ]
    )
    assert code == expected
    if expected != 0:
        assert not out.exists()
        return {}
    loaded: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return loaded


def test_assemble_writes_the_schema_with_nulls_for_what_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = tmp_path / "raw"
    _write_raw(raw)
    (raw / "events.jsonl").write_text(EVENTS, encoding="utf-8")
    (raw / "du.txt").write_text("198656\tfiles\n", encoding="utf-8")
    (raw / "sdk.txt").write_text("25\n", encoding="utf-8")
    (raw / "model.txt").write_text("Caixa Sintética <b>\n", encoding="utf-8")
    (raw / "apk-sha256.txt").write_text(
        f"{APK_SHA}  /data/app/base.apk\n", encoding="utf-8"
    )
    out = tmp_path / "saida" / "bench.json"
    bench = _assemble(
        raw,
        out,
        *("--git-sha", "abc1234", "--git-dirty", "true", "--physical", "true"),
        *("--shots", "home.png,rows.png,../fora.png,a/b.png"),
    )
    assert capsys.readouterr().out.strip() == str(out)
    assert list(bench) == [
        "schema",
        "label",
        "target",
        "package",
        "version_name",
        "version_code",
        "git_sha",
        "git_dirty",
        "apk_sha256",
        "debuggable",
        "android_sdk",
        "device_model",
        "physical",
        "started_at",
        "runs",
        "catalog_load_ms",
        "files_kb",
        "shots",
    ]
    assert bench["schema"] == "streamworks_android_bench_v1"
    assert (bench["version_name"], bench["version_code"]) == ("1.24.0", 54)
    assert (bench["git_sha"], bench["android_sdk"]) == ("abc1234", 25)
    assert (bench["git_dirty"], bench["physical"], bench["debuggable"]) == (
        True,
        True,
        False,
    )
    assert bench["apk_sha256"] == APK_SHA
    assert bench["device_model"] == "Caixa Sintetica b"
    assert (bench["catalog_load_ms"], bench["files_kb"]) == (10500, 198656)
    assert bench["shots"] == ["home.png", "rows.png"]
    assert bench["runs"][0] == {
        "cold_start_ms": 1880,
        "displayed_ms": 1880,
        "fully_drawn_ms": 3120,
        "pss_idle_kb": 146432,
        "java_heap_kb": 107520,
        "native_heap_kb": 11264,
        "frames": 320,
        "janky_frames": 40,
        "janky_pct": 12.5,
        "p50_ms": 19,
        "p90_ms": 24,
        "p95_ms": 27,
        "p99_ms": 40,
        "pss_after_kb": 51200,
    }
    # A segunda rodada não tem arquivo nenhum: tudo null, nada inventado.
    assert set(bench["runs"][1].values()) == {None}
    assert list(bench["runs"][1]) == list(bench["runs"][0])


def test_assemble_without_optional_data(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    _write_raw(raw, api25=False)
    bench = _assemble(
        raw,
        tmp_path / "bench.json",
        "--playback-pending",
        "--git-sha",
        "não é sha; rm -rf",
    )
    assert bench["git_sha"] is None
    assert bench["git_dirty"] is None
    assert bench["apk_sha256"] is None
    assert bench["physical"] is None
    assert bench["android_sdk"] is None
    assert bench["device_model"] is None
    assert bench["catalog_load_ms"] is None
    assert bench["files_kb"] is None
    assert bench["shots"] == []
    assert bench["playback"] is None
    assert bench["runs"][0]["cold_start_ms"] == 512
    assert bench["runs"][0]["janky_pct"] == 2.18


def test_no_measured_run_exits_5_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = tmp_path / "raw"
    _write_raw(raw)
    (raw / "run1-start.txt").write_text("Error: não abriu\n", encoding="utf-8")
    _assemble(raw, tmp_path / "a.json", expected=5)
    assert "nenhuma rodada mediu a abertura a frio" in capsys.readouterr().err
    _write_raw(raw)
    (raw / "run1-mem-idle.txt").write_text("No process found\n", encoding="utf-8")
    _assemble(raw, tmp_path / "b.json", expected=5)
    assert "nenhuma rodada mediu o PSS" in capsys.readouterr().err
    check = ["check", "--raw", str(raw), "--runs", "2", "--package", PACKAGE]
    assert parse.main(check) == 5
    _write_raw(raw)
    assert parse.main(check) == 0


def test_frames_command_reads_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(GFXINFO_API25))
    assert parse.main(["frames"]) == 0
    assert capsys.readouterr().out.strip() == "320"
    monkeypatch.setattr(sys, "stdin", io.StringIO("No process found"))
    assert parse.main(["frames"]) == 0
    assert capsys.readouterr().out.strip() == "0"


# --- script, contra um adb falso -------------------------------------------------

FAKE_ADB = r"""#!/usr/bin/env bash
# adb falso da bancada: registra a chamada e responde com dados sintéticos.
set -eu
dir=$FAKE_ADB_DIR
mode=${FAKE_ADB_MODE:-}
echo "adb $*" >>"$dir/calls.log"
[ "$1" = "-s" ] && shift 2
case "$1" in
pull)
    printf 'PNG sintético\n' >"$3"
    exit 0
    ;;
shell) shift ;;
*) exit 0 ;;
esac
data=/data/data/com.streamworks.android/files
case "$*" in
"pm path "*)
    [ "$mode" = not-installed ] || echo "package:/data/app/com.streamworks.android-1/base.apk"
    ;;
"sha256sum /data/app/com.streamworks.android-1/base.apk") echo "$FAKE_APK_SHA  $2" ;;
"getprop ro.build.version.sdk") printf '25\r\n' ;;
"getprop ro.product.model") printf 'Caixa Sintética <b>&\r\n' ;;
"getprop ro.kernel.qemu") printf '\r\n' ;;
"dumpsys package "*) cat "$dir/package.txt" ;;
"am start -W "*)
    if [ "$mode" = hang ]; then
        touch "$dir/hung"
        exec sleep 60
    fi
    if [ "$mode" = no-start ]; then
        echo "Error: Activity class does not exist. texto-cru-do-aparelho"
    else
        cat "$dir/start.txt"
    fi
    ;;
"logcat -d -v raw -s SWBench"*)
    sample=$(sed -n 's/.*--es sample \([0-9]*\).*/\1/p' "$dir/calls.log" | tail -n 1)
    printf '%s 1100 OMX.fixture.avc 2 1280 720\r\n' "$sample"
    ;;
"logcat -d "*) cat "$dir/logcat.txt" ;;
"dumpsys meminfo "*)
    if [ "$mode" = crash ]; then
        echo "No process found for: $3"
    else
        cat "$dir/meminfo.txt"
    fi
    ;;
"dumpsys gfxinfo "*" reset") echo 0 >"$dir/keys" ;;
"dumpsys gfxinfo "*)
    printf 'Total frames rendered: %s\nJanky frames: 12 (3.33%%)\n' "$(($(cat "$dir/keys") * 10))"
    printf '50th percentile: 19ms\n90th percentile: 24ms\n'
    printf '95th percentile: 27ms\n99th percentile: 40ms\n'
    ;;
"input keyevent "*) echo "$(($(cat "$dir/keys") + $# - 2))" >"$dir/keys" ;;
"run-as "*" id")
    if [ "$mode" = su ] || [ "$mode" = no-root ]; then
        echo "run-as: Package '$2' is not debuggable"
    else
        echo "uid=10099(u0_a99) gid=10099(u0_a99)"
    fi
    ;;
"run-as "*" du -sk files") printf '1234\tfiles\n' ;;
"run-as "*" cat files/diagnostics/events.jsonl") cat "$dir/events.jsonl" ;;
"su -c 'id'")
    if [ "$mode" = su ]; then
        echo "uid=0(root) gid=0(root)"
    else
        echo "su: not found"
    fi
    ;;
"su -c 'du -sk $data'") printf '154540\t%s\n' "$data" ;;
"su -c 'cat $data/diagnostics/events.jsonl'") cat "$dir/events.jsonl" ;;
"su "*) echo "su: not found" ;;
esac
"""

needs_flock = pytest.mark.skipif(
    shutil.which("flock") is None, reason="a trava usa flock (util-linux)"
)
SEQUENCE = "input keyevent 20 20 22 22 22 22 21 21 21 21 19 19"
DEVICE_SHOT = "/data/local/tmp/streamworks-bench-shot.png"


@pytest.fixture
def bench_env(tmp_path: Path) -> dict[str, str]:
    fake = tmp_path / "adb-falso"
    fake.mkdir()
    (fake / "package.txt").write_text(PACKAGE_DUMP, encoding="utf-8")
    (fake / "start.txt").write_text(AM_START_API25, encoding="utf-8")
    (fake / "logcat.txt").write_text(LOGCAT_API25, encoding="utf-8")
    (fake / "meminfo.txt").write_text(MEMINFO_API25, encoding="utf-8")
    (fake / "events.jsonl").write_text(EVENTS, encoding="utf-8")
    (fake / "keys").write_text("0\n", encoding="utf-8")
    adb = fake / "adb"
    adb.write_text(FAKE_ADB, encoding="utf-8")
    adb.chmod(0o755)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    work = tmp_path / "tmp"
    work.mkdir()
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("STREAMWORKS_", "ANDROID_"))
    }
    env.update(
        {
            "PATH": f"{fake}{os.pathsep}{env['PATH']}",
            "ADB": str(adb),
            "PYTHON": sys.executable,
            "HOME": str(tmp_path / "home"),
            "TMPDIR": str(work),
            "XDG_RUNTIME_DIR": str(runtime),
            "STREAMWORKS_DEVICES_ENV": str(tmp_path / "sem-configuracao.env"),
            "STREAMWORKS_DEVICE": SERIAL,
            "FAKE_ADB_DIR": str(fake),
            "FAKE_APK_SHA": APK_SHA,
        }
    )
    return env


def _bench(
    env: dict[str, str], *args: str, cwd: Path = ROOT
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BENCH_SH), *args],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _calls(env: dict[str, str]) -> list[str]:
    log = Path(env["FAKE_ADB_DIR"]) / "calls.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _lock_status(env: dict[str, str], target: str = "tv") -> str:
    status = subprocess.run(
        [str(DEVICE_SH), "lock-status", target],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return status.stdout.strip()


def _no_leftovers(env: dict[str, str]) -> None:
    """Sem saída crua no disco e sem dono registrado depois da bancada."""
    assert not list(Path(env["TMPDIR"]).iterdir())
    assert not list(Path(env["XDG_RUNTIME_DIR"]).glob("*.owner"))


@needs_flock
@pytest.mark.parametrize(
    "state",
    [
        "interpret-only, status=kOatUpToDate",
        "speed-profile, status=kOatUpToDate",
        "speed, status=kOatOutOfDate",
        "",
    ],
)
def test_tv_bench_rejects_unverified_aot_before_launch(
    bench_env: dict[str, str], tmp_path: Path, state: str
) -> None:
    raw = Path(bench_env["FAKE_ADB_DIR"]) / "package.txt"
    raw.write_text(PACKAGE_DUMP.replace("speed, status=kOatUpToDate", state))
    out = tmp_path / "invalida"
    result = _bench(
        bench_env, "tv", "antes", "--runs", "1", "--settle", "0", "--out", str(out)
    )
    assert result.returncode == 5
    assert "compile -m speed" in result.stderr
    assert not (out / "bench.json").exists()
    assert not any(
        "am start" in call or "force-stop" in call for call in _calls(bench_env)
    )
    _no_leftovers(bench_env)


@needs_flock
def test_tv_playback_runs_without_aot_and_says_the_frames_do_not_count(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    raw = Path(bench_env["FAKE_ADB_DIR"]) / "package.txt"
    raw.write_text(
        PACKAGE_DUMP.replace(
            "speed, status=kOatUpToDate", "interpret-only, status=kOatUpToDate"
        )
    )
    out = tmp_path / "video"
    result = _bench(
        bench_env,
        *("tv", "video", "--runs", "1", "--settle", "0", "--no-shots"),
        *("--play", "http://stream-sintetico.invalid/ao-vivo.ts", "--out", str(out)),
    )
    assert result.returncode == 0, result.stderr
    assert "sem AOT, só a reprodução vale" in result.stderr
    bench = json.loads((out / "bench.json").read_text(encoding="utf-8"))
    assert bench["playback"] == {
        "first_ready_ms": 1100,
        "decoder": "OMX.fixture.avc",
        "dropped_frames": 2,
        "width": 1280,
        "height": 720,
    }


@needs_flock
def test_tv_bench_accepts_the_state_split_by_dumpsys(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    """O dumpsys quebra a linha comprida: com ``.debug`` o estado vem partido."""
    raw = Path(bench_env["FAKE_ADB_DIR"]) / "package.txt"
    raw.write_text(PACKAGE_DUMP.replace("kOatUpToDate]", "kOatUpToDate\n      ]"))
    out = tmp_path / "partida"
    result = _bench(
        bench_env, "tv", "antes", "--runs", "1", "--settle", "0", "--out", str(out)
    )
    assert result.returncode == 0, result.stderr
    assert (out / "bench.json").exists()


@needs_flock
def test_bench_measures_with_keys_only_and_leaves_no_serial(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    out = tmp_path / "medida"
    result = _bench(
        bench_env, "tv", "antes", "--runs", "2", "--settle", "0", "--out", str(out)
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(out / "bench.json")
    text = (out / "bench.json").read_text(encoding="utf-8")
    bench = json.loads(text)

    assert bench["schema"] == "streamworks_android_bench_v1"
    assert (bench["label"], bench["target"], bench["package"]) == (
        "antes",
        "tv",
        PACKAGE,
    )
    assert (bench["version_name"], bench["version_code"]) == ("1.24.0", 54)
    # O modelo vem do aparelho: só [A-Za-z0-9 ._-] chega ao JSON.
    assert (bench["android_sdk"], bench["device_model"]) == (25, "Caixa Sintetica b")
    assert (bench["physical"], bench["debuggable"]) == (True, False)
    assert bench["apk_sha256"] == APK_SHA
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", bench["started_at"])
    assert bench["git_sha"] is None or re.fullmatch(r"[0-9a-f]{7,40}", bench["git_sha"])
    assert bench["git_dirty"] in (True, False, None)
    assert (bench["git_dirty"] is None) == (bench["git_sha"] is None)
    assert len(bench["runs"]) == 2
    for run in bench["runs"]:
        assert run["cold_start_ms"] == 1880
        assert run["displayed_ms"] == 1880
        assert run["fully_drawn_ms"] == 3120
        assert run["pss_idle_kb"] == run["pss_after_kb"] == 146432
        assert run["java_heap_kb"] == 107520
        # 12 teclas por repetição, 10 quadros por tecla: passa de 300 na terceira.
        assert run["frames"] == 360
        assert (run["janky_frames"], run["janky_pct"]) == (12, 3.33)
        assert (run["p50_ms"], run["p90_ms"], run["p95_ms"], run["p99_ms"]) == (
            19,
            24,
            27,
            40,
        )
    assert bench["catalog_load_ms"] == 10500
    assert bench["files_kb"] == 1234
    assert bench["shots"] == ["home.png", "rows.png", "detail.png"]
    for name in bench["shots"]:
        assert (out / name).read_text(encoding="utf-8") == "PNG sintético\n"
    assert "playback" not in bench

    # Nada do aparelho além do modelo: nem serial no JSON, nem saída crua no disco.
    assert SERIAL not in text
    assert sorted(path.name for path in out.iterdir()) == [
        "bench.json",
        "detail.png",
        "home.png",
        "rows.png",
    ]
    _no_leftovers(bench_env)

    calls = _calls(bench_env)
    assert all(call.startswith(f"adb -s {SERIAL} ") for call in calls)
    joined = "\n".join(calls)
    for forbidden in (
        "input tap",
        "input swipe",
        "input text",
        "uninstall",
        "pm clear",
    ):
        assert forbidden not in joined
    # A sequência vai num comando só por repetição; três repetições por rodada.
    keys = [call.split(" shell ", 1)[1] for call in calls if " input keyevent " in call]
    assert keys == [SEQUENCE] * 6 + [
        "input keyevent 20 20",
        "input keyevent 23",
        "input keyevent 4 4 3",
    ]
    # Duas rodadas, a abertura das capturas e a parada final (o OK pode tocar).
    assert joined.count(f"am force-stop {PACKAGE}") == 4
    assert calls.index(f"adb -s {SERIAL} shell input keyevent 4 4 3") < max(
        i for i, call in enumerate(calls) if call.endswith(f"am force-stop {PACKAGE}")
    )
    assert f"am start -W -n {PACKAGE}/com.streamworks.android.MainActivity" in joined
    assert _lock_status(bench_env) == "tv: livre"


@needs_flock
def test_bench_holds_the_lock_itself_without_arguments_in_the_owner_file(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    url = "http://stream-sintetico.invalid/ao-vivo.m3u8?token=segredo"
    env = {**bench_env, "FAKE_ADB_MODE": "hang"}
    out = tmp_path / "presa"
    with subprocess.Popen(
        [
            str(BENCH_SH),
            "tv",
            "rotulo-reservado",
            "--settle",
            "0",
            "--play",
            url,
            "--out",
            str(out),
        ],
        env=env,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as bench:
        _wait_for(Path(env["FAKE_ADB_DIR"]) / "hung")
        owner = (
            Path(env["XDG_RUNTIME_DIR"]) / "streamworks-device-tv.lock.owner"
        ).read_text(encoding="utf-8")
        # O dono é a própria bancada (não um invólucro), só com o nome do programa.
        assert owner.splitlines()[0] == f"pid={bench.pid}"
        assert owner.splitlines()[2] == "command=android_bench.sh"
        status = _lock_status(env)
        second = _bench(
            env, "tv", "outra", "--settle", "0", "--out", str(tmp_path / "outra")
        )
        assert second.returncode == 4
        for text in (owner, status, second.stderr):
            for leaked in (
                "segredo",
                "invalid",
                "--play",
                "rotulo-reservado",
                str(tmp_path),
            ):
                assert leaked not in text
        bench.send_signal(signal.SIGTERM)
        assert bench.wait(timeout=30) == 143
    assert _lock_status(env) == "tv: livre"


def _wait_for(path: Path) -> None:
    deadline = time.monotonic() + 30
    while not path.exists():
        assert time.monotonic() < deadline, f"{path.name} não apareceu"
        time.sleep(0.05)


@needs_flock
@pytest.mark.parametrize(("sig", "code"), [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_signal_stops_the_bench_promptly_without_writing(
    bench_env: dict[str, str], tmp_path: Path, sig: signal.Signals, code: int
) -> None:
    env = {**bench_env, "FAKE_ADB_MODE": "hang"}
    out = tmp_path / "interrompida"
    with subprocess.Popen(
        [str(BENCH_SH), "tv", "antes", "--settle", "0", "--out", str(out)],
        env=env,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        # Um pytest iniciado com "&" herda SIGINT ignorado, e o shell não
        # consegue armar trap para sinal ignorado na entrada.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    ) as bench:
        _wait_for(Path(env["FAKE_ADB_DIR"]) / "hung")
        started = time.monotonic()
        bench.send_signal(sig)
        # O adb falso ficaria 60 s preso: a bancada o mata e sai na hora.
        assert bench.wait(timeout=30) == code
        assert time.monotonic() - started < 15
        assert bench.stderr is not None
        assert "interrompida; nada foi gravado" in bench.stderr.read()
    assert not out.exists()
    calls = _calls(env)
    assert calls[-1] == f"adb -s {SERIAL} shell rm -f {DEVICE_SHOT}"
    assert _lock_status(env) == "tv: livre"
    _no_leftovers(env)


@needs_flock
def test_second_bench_is_refused_without_touching_the_device(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    with subprocess.Popen(
        [str(DEVICE_SH), "lock", "tv", "--", "sh", "-c", "echo pronto; read _ || true"],
        env=bench_env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as holder:
        assert holder.stdout is not None
        assert holder.stdin is not None
        assert holder.stdout.readline().strip() == "pronto"
        out = tmp_path / "recusada"
        result = _bench(bench_env, "tv", "depois", "--settle", "0", "--out", str(out))
        # Variáveis de ambiente não provam que a trava é de quem chama.
        forged = {
            **bench_env,
            "STREAMWORKS_BENCH_INNER": "tv",
            "STREAMWORKS_DEVICE_LOCK": "tv",
            "STREAMWORKS_DEVICE_LOCK_PID": str(holder.pid),
        }
        forged_result = _bench(
            forged, "tv", "depois", "--settle", "0", "--out", str(out)
        )
        holder.stdin.close()
    for refused in (result, forged_result):
        assert refused.returncode == 4
        assert "trava 'tv' ocupada" in refused.stderr
        assert f"pid {holder.pid}," in refused.stderr
    assert _calls(bench_env) == []
    assert not out.exists()
    _no_leftovers(bench_env)


@needs_flock
def test_bench_inside_the_lock_uses_the_owner_lock(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    out = tmp_path / "aninhada"
    result = subprocess.run(
        [str(DEVICE_SH), "lock", "tv", "--", str(BENCH_SH), "tv", "antes"]
        + ["--runs", "1", "--settle", "0", "--no-shots", "--out", str(out)],
        env=bench_env,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (
        json.loads((out / "bench.json").read_text(encoding="utf-8"))["runs"][0][
            "frames"
        ]
        == 360
    )
    assert _lock_status(bench_env) == "tv: livre"


@needs_flock
def test_bench_reads_app_data_through_su_with_one_quoted_command(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    out = tmp_path / "su"
    env = {**bench_env, "FAKE_ADB_MODE": "su"}
    result = _bench(
        env,
        "tv",
        "antes",
        "--runs",
        "1",
        "--settle",
        "0",
        "--no-shots",
        "--out",
        str(out),
    )
    assert result.returncode == 0, result.stderr
    bench = json.loads((out / "bench.json").read_text(encoding="utf-8"))
    assert bench["files_kb"] == 154540
    assert bench["catalog_load_ms"] == 10500
    data = f"/data/data/{PACKAGE}/files"
    calls = _calls(env)
    # O comando do su chega como um argumento só, entre aspas.
    assert f"adb -s {SERIAL} shell su -c 'du -sk {data}'" in calls
    assert f"adb -s {SERIAL} shell su -c 'cat {data}/diagnostics/events.jsonl'" in calls
    assert not any(" su 0 " in call for call in calls)


@needs_flock
def test_bench_without_run_as_or_su_omits_app_data_and_marks_playback_pending(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    out = tmp_path / "release"
    url = "http://stream-sintetico.invalid/ao-vivo.m3u8"
    env = {**bench_env, "FAKE_ADB_MODE": "no-root"}
    result = _bench(
        env,
        # Zeros à esquerda são decimais: "08" não é octal inválido.
        *(
            "phone",
            "release-1",
            "--runs",
            "01",
            "--settle",
            "00",
            "--min-frames",
            "0100",
        ),
        *("--no-shots", "--play", url, "--out", str(out)),
    )
    assert result.returncode == 0, result.stderr
    assert "modo de reprodução pendente" in result.stderr
    assert "sem run-as nem su" in result.stderr
    text = (out / "bench.json").read_text(encoding="utf-8")
    bench = json.loads(text)
    assert bench["target"] == "phone"
    assert bench["catalog_load_ms"] is None
    assert bench["files_kb"] is None
    assert bench["shots"] == []
    assert bench["playback"] is None
    assert len(bench["runs"]) == 1
    assert bench["runs"][0]["frames"] == 120
    # A URL não é aberta nem gravada.
    assert url not in text
    joined = "\n".join(_calls(env))
    assert url not in joined
    assert "screencap" not in joined
    assert "su 0 id" in joined


@needs_flock
@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("not-installed", "não está instalado"),
        ("no-start", "o app não abriu (am start devolveu erro)"),
        ("crash", "nenhuma rodada mediu o PSS"),
    ],
)
def test_bench_that_measured_nothing_exits_5_without_writing(
    bench_env: dict[str, str], tmp_path: Path, mode: str, message: str
) -> None:
    out = tmp_path / "vazia"
    env = {**bench_env, "FAKE_ADB_MODE": mode}
    result = _bench(
        env, "tv", "antes", "--runs", "2", "--settle", "0", "--out", str(out)
    )
    assert result.returncode == 5
    assert "aviso: " in result.stderr
    assert message in result.stderr
    # A saída crua do adb não vai para o terminal.
    assert "texto-cru-do-aparelho" not in result.stderr
    assert not out.exists()
    assert "screencap" not in "\n".join(_calls(env))
    assert _lock_status(env) == "tv: livre"
    _no_leftovers(env)


@needs_flock
def test_out_directory_starting_with_a_hyphen(
    bench_env: dict[str, str], tmp_path: Path
) -> None:
    result = _bench(
        bench_env,
        *(
            "tv",
            "antes",
            "--runs",
            "1",
            "--settle",
            "0",
            "--no-shots",
            "--out",
            "-saida",
        ),
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "-saida/bench.json"
    assert (tmp_path / "-saida" / "bench.json").is_file()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "alvo inválido"),
        (["geladeira", "antes"], "alvo inválido"),
        (["tv"], "rótulo inválido"),
        (["tv", "../fora"], "rótulo inválido"),
        (["tv", "-antes"], "opção desconhecida"),
        (
            ["tv", "antes", "--runs", "0"],
            "--runs precisa de um número inteiro de 1 a 20",
        ),
        (
            ["tv", "antes", "--runs", "21"],
            "--runs precisa de um número inteiro de 1 a 20",
        ),
        (
            ["tv", "antes", "--runs", "9" * 30],
            "--runs precisa de um número inteiro de 1 a 20",
        ),
        (
            ["tv", "antes", "--runs", "0x3"],
            "--runs precisa de um número inteiro de 1 a 20",
        ),
        (
            ["tv", "antes", "--settle", "já"],
            "--settle precisa de um número inteiro de 0 a 600",
        ),
        (
            ["tv", "antes", "--settle", "601"],
            "--settle precisa de um número inteiro de 0 a 600",
        ),
        (
            ["tv", "antes", "--settle", "-1"],
            "--settle precisa de um número inteiro de 0 a 600",
        ),
        (
            ["tv", "antes", "--min-frames", "0"],
            "--min-frames precisa de um número inteiro de 1 a 5000",
        ),
        (
            ["tv", "antes", "--min-frames", "5001"],
            "--min-frames precisa de um número inteiro",
        ),
        (["tv", "antes", "--package", "com.x; reboot"], "pacote inválido"),
        (["tv", "antes", "--desconhecida"], "opção desconhecida"),
        (["tv", "antes", "--out"], "--out precisa de um valor"),
    ],
)
def test_bench_rejects_bad_usage_before_any_adb_call(
    bench_env: dict[str, str], args: list[str], message: str
) -> None:
    result = _bench(bench_env, *args)
    assert result.returncode == 2
    assert message in result.stderr
    assert "Uso: tools/android_bench.sh" in result.stderr
    assert _calls(bench_env) == []
    assert not list(Path(bench_env["XDG_RUNTIME_DIR"]).iterdir())


# --- relatório ----------------------------------------------------------------


def _run(**overrides: Any) -> dict[str, Any]:
    run: dict[str, Any] = {
        "cold_start_ms": 1880,
        "displayed_ms": 1900,
        "fully_drawn_ms": None,
        "pss_idle_kb": 146432,
        "java_heap_kb": 107520,
        "native_heap_kb": 11264,
        "frames": 320,
        "janky_frames": 40,
        "janky_pct": 12.5,
        "p50_ms": 19,
        "p90_ms": 24,
        "p95_ms": 27,
        "p99_ms": 40,
        "pss_after_kb": 146432,
    }
    run.update(overrides)
    return run


def _bench_json(
    label: str, runs: list[dict[str, Any]], **overrides: Any
) -> dict[str, Any]:
    bench: dict[str, Any] = {
        "schema": "streamworks_android_bench_v1",
        "label": label,
        "target": "tv",
        "package": PACKAGE,
        "version_name": "1.24.0",
        "version_code": 54,
        "git_sha": "abc1234",
        "git_dirty": False,
        "apk_sha256": None,
        "debuggable": False,
        "android_sdk": 25,
        "device_model": "Caixa Sintetica",
        "physical": True,
        "started_at": "2026-12-13T10:00:00Z",
        "runs": runs,
        "catalog_load_ms": 10500,
        "files_kb": 198656,
        "shots": ["home.png", "rows.png"],
    }
    bench.update(overrides)
    return bench


BEFORE = _bench_json(
    "completo",
    [
        _run(),
        _run(cold_start_ms=1860, pss_idle_kb=145408, p95_ms=40),
        _run(cold_start_ms=1920, pss_idle_kb=147456, p95_ms=30),
    ],
)
AFTER = _bench_json(
    "so-brasil",
    [
        _run(
            cold_start_ms=1600,
            pss_idle_kb=51200,
            java_heap_kb=15360,
            pss_after_kb=52224,
            p50_ms=20,
        ),
        _run(
            cold_start_ms=1160,
            pss_idle_kb=51200,
            java_heap_kb=15360,
            pss_after_kb=52224,
            p50_ms=20,
        ),
        _run(
            cold_start_ms=1850,
            pss_idle_kb=51200,
            java_heap_kb=15360,
            pss_after_kb=52224,
            p50_ms=20,
        ),
    ],
    catalog_load_ms=1300,
    git_sha="def5678",
)


def _write(path: Path, bench: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bench), encoding="utf-8")
    return path


def _table(markdown: str) -> dict[str, list[str]]:
    rows = {}
    for line in markdown.splitlines():
        if line.startswith("| "):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            rows[cells[0]] = cells[1:]
    return rows


def test_number_format_is_pt_br() -> None:
    assert report.format_number(143) == "143"
    assert report.format_number(22275) == "22.275"
    assert report.format_number(1.875) == "1,88"
    assert report.format_number(10.5) == "10,5"
    assert report.format_number(1234.56) == "1.235"
    assert report.format_number(-2.5) == "\u22122,50"
    assert report.format_number(2, 2) == "2,00"
    assert report.format_number(-0.001, 2) == "0,00"
    assert report.format_signed(0.001, 2) == "0,00"
    assert report.format_signed(3) == "+3"
    assert report.format_signed(0) == "0"
    assert report.format_signed(-93) == "\u221293"


def test_report_table_has_medians_ranges_and_differences(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "relatorio"
    code = report.main(
        [
            str(_write(tmp_path / "antes" / "bench.json", BEFORE)),
            str(_write(tmp_path / "depois" / "bench.json", AFTER)),
            *("--out", str(out), "--title", "Completo contra só Brasil"),
        ]
    )
    assert code == 0
    printed = capsys.readouterr()
    assert printed.out.split() == [
        str(out / "report.md"),
        str(out / "chart.svg"),
        str(out / "report.html"),
    ]
    markdown = (out / "report.md").read_text(encoding="utf-8")
    assert markdown.startswith("# Completo contra só Brasil\n")
    table = _table(markdown)
    assert table["Rótulo"] == ["completo", "so-brasil"]
    assert table["Versão"] == ["1.24.0 (54)", "1.24.0 (54)"]
    assert table["SHA do checkout"] == ["abc1234", "def5678"]
    assert table["APK (sha256)"] == ["n/d", "n/d"]
    assert table["Aparelho"] == ["Caixa Sintetica, API 25", "Caixa Sintetica, API 25"]
    assert table["Aparelho físico"] == ["sim", "sim"]
    assert table["Build depurável"] == ["não", "não"]
    assert table["Rodadas"] == ["3", "3"]
    # Mediana (mínimo–máximo) e diferença com percentual, em vírgula decimal.
    assert table["Abertura a frio (s)"] == [
        "1,88 (1,86\u20131,92)",
        "1,60 (1,16\u20131,85)",
        "\u22120,28 (\u221215%)",
    ]
    assert table["PSS na tela inicial (MB)"] == [
        "143 (142\u2013144)",
        "50",
        "\u221293 (\u221265%)",
    ]
    assert table["Heap Java (MB)"] == ["105", "15", "\u221290 (\u221286%)"]
    # As mesmas casas nos dois lados da linha e na diferença.
    assert table["Carga do catálogo (s)"] == ["10,50", "1,30", "\u22129,20 (\u221288%)"]
    assert table["Dados do app (MB)"] == ["194", "194", "0 (0%)"]
    assert table["Quadro p50 (ms)"] == ["19", "20", "+1 (+5,3%)"]
    assert table["Quadro p95 (ms)"] == ["30 (27\u201340)", "27", "\u22123 (\u221210%)"]
    assert table["Fully drawn (s)"] == ["n/d", "n/d", "n/d"]
    assert table["Quadros medidos"] == ["320", "320", "0 (0%)"]
    # p50 subiu 1 ms, dentro dos ±2 ms: não é regressão.
    assert "Nenhuma métrica piorou além da margem de ruído." in markdown
    assert "Regressão:" not in markdown
    assert printed.err == ""
    assert "![Barras: Completo contra só Brasil](chart.svg)" in markdown


def test_chart_is_well_formed_accessible_svg(tmp_path: Path) -> None:
    out = tmp_path / "relatorio"
    report.main(
        [
            str(_write(tmp_path / "a.json", BEFORE)),
            str(_write(tmp_path / "b.json", AFTER)),
            *("--out", str(out), "--title", "Antes & <depois>"),
        ]
    )
    root = ET.fromstring((out / "chart.svg").read_text(encoding="utf-8"))
    ns = "{http://www.w3.org/2000/svg}"
    assert root.tag == f"{ns}svg"
    assert root.attrib["role"] == "img"
    assert root.attrib["aria-labelledby"] == "t d"
    title, desc = root.find(f"{ns}title"), root.find(f"{ns}desc")
    assert title is not None and title.text == "Antes & <depois>"
    assert desc is not None and desc.text and "menor é melhor" in desc.text
    rects = root.findall(f"{ns}rect")
    assert rects[0].attrib["fill"] == "#ffffff"
    texts = [node.text for node in root.findall(f"{ns}text")]
    assert "Antes: completo" in texts
    assert "Depois: so-brasil" in texts
    assert "PSS na tela inicial (MB)" in texts
    assert "1,88" in texts  # vírgula decimal nos rótulos das barras
    # "Fully drawn" não tem dado em nenhum lado, e "Quadros medidos" é só contexto.
    assert "Fully drawn (s)" not in texts
    assert "Quadros medidos" not in texts
    # Cada métrica na escala do próprio maior valor: a maior barra tem 440.
    bars = [r for r in rects if r.attrib.get("rx") == "2"]
    assert len(bars) == 2 * 13
    pss_before, pss_after = bars[6], bars[7]
    assert pss_before.attrib["fill"] == "#5b4bd6"
    assert pss_before.attrib["width"] == "440.0"
    assert pss_after.attrib["fill"] == "#1f9d78"
    assert pss_after.attrib["width"] == "153.8"
    assert all(float(bar.attrib["width"]) <= 440 for bar in bars)


def test_html_is_self_contained_and_shots_are_copied_into_the_report(
    tmp_path: Path,
) -> None:
    before_dir, after_dir = tmp_path / "antes da tarefa", tmp_path / "medida-depois"
    odd = "tela 100%.png"
    _write(
        before_dir / "bench.json", {**BEFORE, "shots": ["home.png", "rows.png", odd]}
    )
    _write(
        after_dir / "bench.json",
        {**AFTER, "shots": ["home.png", "../segredo.png", "sub/x.png", "..", 7]},
    )
    (before_dir / "home.png").write_bytes(b"png-antes")
    (after_dir / "home.png").write_bytes(b"png-depois")
    (before_dir / "rows.png").write_bytes(b"fileiras")
    (before_dir / odd).write_bytes(b"estranha")
    (tmp_path / "segredo.png").write_bytes(b"fora")
    out = tmp_path / "saida" / "relatorio"
    code = report.main(
        [
            str(before_dir / "bench.json"),
            str(after_dir / "bench.json"),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    # As capturas vão para dentro do relatório: ele vale sozinho.
    assert (out / "antes" / "home.png").read_bytes() == b"png-antes"
    assert (out / "depois" / "home.png").read_bytes() == b"png-depois"
    assert (out / "antes" / "rows.png").read_bytes() == b"fileiras"
    assert (out / "antes" / odd).read_bytes() == b"estranha"
    assert sorted(path.name for path in (out / "depois").iterdir()) == ["home.png"]
    assert sorted(path.name for path in out.iterdir()) == [
        "antes",
        "chart.svg",
        "depois",
        "report.html",
        "report.md",
    ]
    page = (out / "report.html").read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>")
    assert '<html lang="pt-BR">' in page
    assert "<title>Bancada Android: completo contra so-brasil</title>" in page
    assert "<svg xmlns=" in page
    assert '<img src="antes/home.png" alt="Tela inicial, antes">' in page
    assert '<img src="depois/home.png" alt="Tela inicial, depois">' in page
    assert '<img src="antes/rows.png" alt="Fileiras, antes">' in page
    assert '<img src="antes/tela%20100%25.png"' in page  # caminho escapado para URL
    assert "<td>sem captura</td>" in page  # rows.png não existe no depois
    # Nome com separador de caminho vindo do JSON é descartado.
    assert "segredo" not in page
    assert "sub/x" not in page
    sources = re.findall(r'src="([^"]+)"', page)
    assert sources and all(src.startswith(("antes/", "depois/")) for src in sources)
    for external in (
        "<script",
        "http://",
        "https://",
        "<link",
        "@import",
        "url(",
        "../",
    ):
        assert external not in page.replace('xmlns="http://www.w3.org/2000/svg"', "")
    assert "143 (142\u2013144)" in page
    markdown = (out / "report.md").read_text(encoding="utf-8")
    assert (
        "| Tela inicial | ![Tela inicial, antes](antes/home.png) "
        "| ![Tela inicial, depois](depois/home.png) |"
    ) in markdown
    assert "| Fileiras | ![Fileiras, antes](antes/rows.png) | sem captura |" in markdown

    # Rodar de novo com as capturas já no lugar não falha nem as estraga.
    again = report.main(
        [
            str(before_dir / "bench.json"),
            str(after_dir / "bench.json"),
            *("--out", str(out), "--shots-before", str(out / "antes")),
        ]
    )
    assert again == 0
    assert (out / "antes" / "home.png").read_bytes() == b"png-antes"


def test_shots_directories_can_be_given(tmp_path: Path) -> None:
    shots = tmp_path / "capturas"
    (shots / "a").mkdir(parents=True)
    (shots / "a" / "home.png").write_bytes(b"png")
    out = tmp_path / "relatorio"
    report.main(
        [
            str(_write(tmp_path / "a.json", BEFORE)),
            str(_write(tmp_path / "b.json", {**AFTER, "shots": []})),
            *("--out", str(out)),
            *("--shots-before", str(shots / "a"), "--shots-after", str(shots / "b")),
        ]
    )
    page = (out / "report.html").read_text(encoding="utf-8")
    assert '<img src="antes/home.png" alt="Tela inicial, antes">' in page
    assert (out / "antes" / "home.png").read_bytes() == b"png"
    assert not (out / "depois").exists()
    no_shots = tmp_path / "sem"
    report.main(
        [
            str(_write(tmp_path / "c.json", {**BEFORE, "shots": []})),
            str(tmp_path / "b.json"),
            *("--out", str(no_shots)),
        ]
    )
    assert "Capturas" not in (no_shots / "report.html").read_text(encoding="utf-8")
    assert "Capturas" not in (no_shots / "report.md").read_text(encoding="utf-8")
    assert sorted(path.name for path in no_shots.iterdir()) == [
        "chart.svg",
        "report.html",
        "report.md",
    ]


def _worse() -> dict[str, Any]:
    return _bench_json(
        "pior",
        [
            _run(
                pss_idle_kb=160000,
                p90_ms=27,
                p50_ms=21,
                cold_start_ms=1970,
                janky_pct=12.9,
            ),
            _run(
                pss_idle_kb=160000,
                p90_ms=27,
                p50_ms=21,
                cold_start_ms=1970,
                janky_pct=12.9,
            ),
        ],
        device_model="Outra Caixa",
    )


def test_regressions_beyond_noise_are_flagged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _write(tmp_path / "a.json", _bench_json("base", [_run(), _run()]))
    after = _write(tmp_path / "b.json", _worse())
    out = tmp_path / "relatorio"
    assert report.main([str(before), str(after), "--out", str(out)]) == 0
    err = capsys.readouterr().err
    markdown = (out / "report.md").read_text(encoding="utf-8")
    flagged = [
        line for line in markdown.splitlines() if line.startswith("- Regressão: ")
    ]
    # PSS +9% (margem 5%) e p90 +3 ms (margem 2 ms) passam da margem.
    assert [line.split(":")[1].strip() for line in flagged] == [
        "PSS na tela inicial (MB)",
        "Quadro p90 (ms)",
    ]
    assert "143 antes, 156 depois, +13 (+9,3%); margem de ±5%." in flagged[0]
    assert "24 antes, 27 depois, +3 (+12%); margem de ±2 ms." in flagged[1]
    assert err.count("Regressão: ") == 2
    # Dentro do ruído: p50 +2 ms, abertura +4,8%, quadros lentos +3,2%.
    for label in ("Quadro p50", "Abertura a frio", "Quadros lentos"):
        assert label not in "\n".join(flagged)
    assert "Atenção: As medições têm aparelho diferente" in markdown
    page = (out / "report.html").read_text(encoding="utf-8")
    assert page.count('<li class="regression">') == 2
    assert '<td class="num regression">+3 (+12%)</td>' in page

    assert (
        report.main(
            [str(before), str(after), "--out", str(out), "--fail-on-regression"]
        )
        == 3
    )
    assert (
        report.main(
            [str(before), str(before), "--out", str(out), "--fail-on-regression"]
        )
        == 0
    )


def test_metric_missing_in_the_after_is_listed_and_fails_the_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _write(
        tmp_path / "a.json", _bench_json("a", [_run()], catalog_load_ms=None)
    )
    after = _write(
        tmp_path / "b.json", _bench_json("b", [_run(janky_pct=None)], files_kb=None)
    )
    out = tmp_path / "relatorio"
    assert report.main([str(before), str(after), "--out", str(out)]) == 0
    err = capsys.readouterr().err
    assert "Sem medição no depois: Quadros lentos (%): 12,5 antes" in err
    assert "Sem medição no depois: Dados do app (MB): 194 antes" in err
    markdown = (out / "report.md").read_text(encoding="utf-8")
    table = _table(markdown)
    # Só no depois: não é falha, e não há diferença a mostrar.
    assert table["Carga do catálogo (s)"] == ["n/d", "10,5", "n/d"]
    assert table["Quadros lentos (%)"] == ["12,5", "n/d", "n/d"]
    section = markdown.split("## Sem medição no depois", 1)[1].split("![Barras", 1)[0]
    assert section.strip().splitlines() == [
        "- Dados do app (MB): 194 antes, sem medição no depois.",
        "- Quadros lentos (%): 12,5 antes, sem medição no depois.",
    ]
    assert "Nenhuma métrica piorou além da margem de ruído." in markdown
    page = (out / "report.html").read_text(encoding="utf-8")
    assert "<h2>Sem medição no depois</h2>" in page
    assert page.count('<li class="regression">') == 2
    root = ET.fromstring((out / "chart.svg").read_text(encoding="utf-8"))
    assert "n/d" in [
        node.text for node in root.iter("{http://www.w3.org/2000/svg}text")
    ]

    assert (
        report.main(
            [str(before), str(after), "--out", str(out), "--fail-on-regression"]
        )
        == 3
    )
    # Medição que só existe no depois não reprova.
    assert (
        report.main([str(after), str(after), "--out", str(out), "--fail-on-regression"])
        == 0
    )
    assert "Sem medição no depois" not in (out / "report.md").read_text(
        encoding="utf-8"
    )


def test_same_apk_and_different_build_kind_are_warned(tmp_path: Path) -> None:
    sha = "ab" * 32
    before = _write(
        tmp_path / "a.json", _bench_json("a", [_run()], apk_sha256=sha, git_dirty=True)
    )
    after = _write(
        tmp_path / "b.json",
        _bench_json("b", [_run()], apk_sha256=sha, debuggable=True, physical=False),
    )
    out = tmp_path / "relatorio"
    assert report.main([str(before), str(after), "--out", str(out)]) == 0
    markdown = (out / "report.md").read_text(encoding="utf-8")
    table = _table(markdown)
    assert table["APK (sha256)"] == ["abababababab", "abababababab"]
    assert table["SHA do checkout"] == ["abc1234 (árvore suja)", "abc1234"]
    assert table["Aparelho físico"] == ["sim", "não"]
    assert table["Build depurável"] == ["não", "sim"]
    assert "Atenção: Mesmo APK no antes e no depois (sha256 igual)" in markdown
    assert (
        "Atenção: Só uma das medições é de aparelho físico (antes: sim; depois: não)."
        in markdown
    )
    assert (
        "Atenção: Só uma das medições é de build depurável (antes: não; depois: sim)."
        in markdown
    )
    page = (out / "report.html").read_text(encoding="utf-8")
    assert "Mesmo APK no antes e no depois" in page
    # APKs diferentes e mesmo tipo de build: nenhum aviso.
    other = _write(
        tmp_path / "c.json", _bench_json("c", [_run()], apk_sha256="cd" * 32)
    )
    report.main([str(before), str(other), "--out", str(out)])
    assert "Atenção" not in (out / "report.md").read_text(encoding="utf-8")


def test_markdown_escapes_free_text(tmp_path: Path) -> None:
    hostile = "a|b `c` <img src=x> & [link](http://x.invalid) \\ fim\nsegunda linha"
    before = _write(
        tmp_path / "a.json",
        _bench_json(hostile, [_run()], device_model="<b>Caixa</b>|x"),
    )
    after = _write(tmp_path / "b.json", _bench_json("b", [_run()]))
    out = tmp_path / "relatorio"
    assert (
        report.main([str(before), str(after), "--out", str(out), "--title", hostile])
        == 0
    )
    markdown = (out / "report.md").read_text(encoding="utf-8")
    escaped = "a\\|b \\`c\\` &lt;img src=x&gt; &amp; \\[link\\](http://x.invalid) \\\\ fim segunda linha"
    lines = markdown.splitlines()
    assert lines[0] == f"# {escaped}"
    assert f"| Rótulo | {escaped} | b |" in lines
    assert (
        "| Aparelho | &lt;b&gt;Caixa&lt;/b&gt;\\|x, API 25 | Caixa Sintetica, API 25 |"
        in lines
    )
    assert f"![Barras: {escaped}](chart.svg)" in lines
    assert any(
        line.startswith("Atenção: As medições têm aparelho diferente: &lt;b&gt;")
        for line in lines
    )
    for raw in ("<img", "<b>", "`c`"):
        assert raw not in markdown
    # Toda linha de tabela continua com o mesmo número de colunas.
    summary = [line for line in lines if line.startswith("| Rótulo")]
    assert len(re.findall(r"(?<!\\)\|", summary[0])) == 4
    page = (out / "report.html").read_text(encoding="utf-8")
    assert "<img src=x>" not in page
    assert "&lt;img src=x&gt;" in page


def test_zero_baseline_has_no_percentage_and_any_increase_is_flagged(
    tmp_path: Path,
) -> None:
    before = _write(tmp_path / "a.json", _bench_json("a", [_run(janky_pct=0)]))
    after = _write(tmp_path / "b.json", _bench_json("b", [_run(janky_pct=1.5)]))
    out = tmp_path / "relatorio"
    assert (
        report.main(
            [str(before), str(after), "--out", str(out), "--fail-on-regression"]
        )
        == 3
    )
    table = _table((out / "report.md").read_text(encoding="utf-8"))
    assert table["Quadros lentos (%)"] == ["0,00", "1,50", "+1,50"]


def test_report_ignores_unknown_fields_so_nothing_private_leaks(tmp_path: Path) -> None:
    leaky = {
        **BEFORE,
        "serial": "SERIAL-QUE-NAO-PODE-SAIR",
        "host": "host-privado.invalid",
        "source_url": "http://fonte-privada.invalid/lista.m3u",
    }
    leaky["runs"] = [{**run, "device": "192.0.2.77:5555"} for run in BEFORE["runs"]]
    out = tmp_path / "relatorio"
    report.main(
        [
            str(_write(tmp_path / "a.json", leaky)),
            str(_write(tmp_path / "b.json", AFTER)),
            *("--out", str(out)),
        ]
    )
    for name in ("report.md", "chart.svg", "report.html"):
        text = (out / name).read_text(encoding="utf-8")
        for secret in (
            "SERIAL-QUE-NAO-PODE-SAIR",
            "host-privado",
            "fonte-privada",
            "192.0.2.77",
        ):
            assert secret not in text, name


@pytest.mark.parametrize(
    "content",
    [
        "isto não é JSON",
        json.dumps(["lista"]),
        json.dumps({"schema": "outro_v1", "runs": []}),
        json.dumps({"schema": "streamworks_android_bench_v1", "runs": "três"}),
        json.dumps({"schema": "streamworks_android_bench_v1", "runs": [1]}),
        '{"schema": "streamworks_android_bench_v1", "runs": [{"p50_ms": NaN}]}',
        '{"schema": "streamworks_android_bench_v1", "runs": [], "files_kb": Infinity}',
        '{"schema": "streamworks_android_bench_v1", "runs": [{"p90_ms": -Infinity}]}',
        '{"schema": "streamworks_android_bench_v1", "runs": [{"pss_idle_kb": 1e999}]}',
    ],
)
def test_invalid_input_exits_2_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    bad = tmp_path / "ruim.json"
    bad.write_text(content, encoding="utf-8")
    good = _write(tmp_path / "bom.json", BEFORE)
    out = tmp_path / "relatorio"
    assert report.main([str(bad), str(good), "--out", str(out)]) == 2
    assert "ruim.json" in capsys.readouterr().err
    assert not out.exists()
    assert (
        report.main([str(good), str(tmp_path / "ausente.json"), "--out", str(out)]) == 2
    )
