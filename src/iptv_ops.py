#!/usr/bin/env python3
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PYTHON = sys.executable or "python3"
CONTROL_ROOM = SRC / "control_room_server.py"
PIPELINE = SRC / "iptv_pipeline.py"
KODI_USERDATA = Path.home() / ".kodi" / "userdata"
KODI_ADDON_DATA = KODI_USERDATA / "addon_data" / "pvr.iptvsimple"
DEFAULT_KODI_LIST = ROOT / "playlists" / "current" / "functional.m3u"
CONTROL_ROOM_URL = "http://127.0.0.1:8472/"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from iptv_pipeline import (  # noqa: E402
    archive_outputs,
    build_profiles,
    build_stats,
    daily_refresh,
    fetch_sources,
    merge_playlists,
    normalize_playlist,
    render_dashboard,
    validate_playlist,
)


def which(binary: str) -> str | None:
    return shutil.which(binary)


def as_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def pipeline_cmd(*args: str) -> list[str]:
    return [PYTHON, str(PIPELINE), *args]


ALLOWED_AUTOMATION_COMMANDS = {
    "daily",
    "update",
    "validate",
    "full-validation",
    "fetch",
    "merge",
    "normalize",
    "profiles",
    "dashboard",
}


def normalize_automation_command(command: str) -> str:
    command = command.strip()
    if command not in ALLOWED_AUTOMATION_COMMANDS:
        raise ValueError(f"Comando de automação não suportado: {command}")
    return command


def automation_exec_start(command: str) -> str:
    command = normalize_automation_command(command)
    return f"{PYTHON} {SRC / 'iptv_ops.py'} {command}"


def automation_cron_line(schedule: str, command: str) -> str:
    command = normalize_automation_command(command)
    schedule = schedule.strip()
    if not schedule:
        raise ValueError("Agendamento cron vazio")
    return f"{schedule} cd '{ROOT}' && '{PYTHON}' '{SRC / 'iptv_ops.py'}' {command} >> '{ROOT / 'logs' / 'cron.log'}' 2>&1"


def open_url(url: str) -> None:
    opener = which("xdg-open")
    if opener:
        subprocess.Popen(
            [opener, url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return
    webbrowser.open(url)


def launch_player(url: str, player: str = "mpv", title: str = "Canal") -> None:
    url = url.strip()
    title = title.strip() or "Canal"
    if not url:
        raise ValueError("URL obrigatoria")

    match player:
        case "mpv":
            binary = which("mpv")
            args = [binary, "--fs", f'--force-media-title={title}', url] if binary else None
        case "vlc":
            binary = which("vlc")
            args = [binary, f'--meta-title={title}', url] if binary else None
        case "ffplay":
            binary = which("ffplay")
            args = [binary, "-fs", "-window_title", title, url] if binary else None
        case _:
            raise ValueError(f"Player desconhecido: {player}")

    if not args or args[0] is None:
        raise FileNotFoundError(f"Executavel nao encontrado para player: {player}")

    subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def setup_kodi_addon(list_path: Path | None = None) -> Path:
    playlist = (list_path or DEFAULT_KODI_LIST).expanduser().resolve()
    if not playlist.exists():
        raise FileNotFoundError(f"Playlist nao encontrada: {playlist}")

    KODI_ADDON_DATA.mkdir(parents=True, exist_ok=True)
    KODI_USERDATA.mkdir(parents=True, exist_ok=True)

    (KODI_ADDON_DATA / "settings.xml").write_text(
        textwrap.dedent(
            f"""\
            <settings>
              <setting id="m3uPathType" value="1" />
              <setting id="m3uPath" value="{playlist}" />
              <setting id="epgPathType" value="0" />
              <setting id="epgPath" value="" />
              <setting id="logoPathType" value="0" />
              <setting id="logoPath" value="" />
              <setting id="startGroupChannelNumberFromOne" value="true" />
              <setting id="useProviderChannelNumbers" value="false" />
              <setting id="sepinateGroups" value="true" />
            </settings>
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )

    (KODI_USERDATA / "sources.xml").write_text(
        textwrap.dedent(
            f"""\
            <sources>
              <programs>
                <default pathversion="1"></default>
              </programs>
              <video>
                <default pathversion="1"></default>
                <source>
                  <name>IPTV</name>
                  <path pathversion="1">{ROOT}/</path>
                </source>
              </video>
            </sources>
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )

    return playlist


def launch_kodi(list_path: Path | None = None) -> dict[str, str]:
    playlist = setup_kodi_addon(list_path)
    kodi = which("kodi")
    if kodi:
        subprocess.Popen(
            [kodi],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    return {
        "playlist": str(playlist),
        "kodi": "started" if kodi else "not-found",
    }


def open_control_room(host: str = "127.0.0.1", port: int = 8472, open_browser: bool = True) -> dict[str, object]:
    proc = subprocess.Popen(
        [PYTHON, str(CONTROL_ROOM), "--host", host, "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    if open_browser:
        time.sleep(0.4)
        open_url(f"http://{host}:{port}/")
    return {"pid": proc.pid, "url": f"http://{host}:{port}/"}


def build_dashboard(open_browser: bool = False) -> Path:
    path = render_dashboard(build_stats())
    if open_browser:
        open_url(path.as_uri())
    return path


def write_systemd_user_unit(
    dry_run: bool = False,
    *,
    calendar: str = "*-*-* 05,17:00:00",
    command: str = "daily",
) -> dict[str, str]:
    command = normalize_automation_command(command)
    calendar = calendar.strip() or "*-*-* 05,17:00:00"
    systemd_user_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    service_path = systemd_user_dir / "iptv-refresh.service"
    timer_path = systemd_user_dir / "iptv-refresh.timer"
    service_text = textwrap.dedent(
        f"""\
        [Unit]
        Description=IPTV automation workflow ({command})

        [Service]
        Type=oneshot
        WorkingDirectory={ROOT}
        ExecStart={automation_exec_start(command)}
        """
    ).strip()
    timer_text = textwrap.dedent(
        f"""\
        [Unit]
        Description=Run IPTV automation via systemd user timer

        [Timer]
        OnCalendar={calendar}
        Persistent=true

        [Install]
        WantedBy=timers.target
        """
    ).strip()

    if dry_run:
        return {
            "service_path": str(service_path),
            "service": service_text,
            "timer_path": str(timer_path),
            "timer": timer_text,
            "command": command,
            "calendar": calendar,
        }

    systemd_user_dir.mkdir(parents=True, exist_ok=True)
    service_path.write_text(service_text + "\n", encoding="utf-8")
    timer_path.write_text(timer_text + "\n", encoding="utf-8")
    systemctl = which("systemctl")
    if systemctl:
        subprocess.run([systemctl, "--user", "daemon-reload"], check=False)
        subprocess.run([systemctl, "--user", "enable", "--now", timer_path.name], check=False)
    return {
        "service_path": str(service_path),
        "timer_path": str(timer_path),
        "command": command,
        "calendar": calendar,
    }


def remove_systemd_user_unit() -> dict[str, str]:
    systemd_user_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    service_path = systemd_user_dir / "iptv-refresh.service"
    timer_path = systemd_user_dir / "iptv-refresh.timer"
    systemctl = which("systemctl")
    if systemctl:
        subprocess.run([systemctl, "--user", "disable", "--now", timer_path.name], check=False)
        subprocess.run([systemctl, "--user", "daemon-reload"], check=False)
    service_path.unlink(missing_ok=True)
    timer_path.unlink(missing_ok=True)
    return {"service_path": str(service_path), "timer_path": str(timer_path), "status": "removed"}


def write_cron_entry(
    schedule: str = "0 5 * * *",
    *,
    command: str = "daily",
    dry_run: bool = False,
    replace_existing: bool = False,
) -> dict[str, str]:
    cron_line = automation_cron_line(schedule, command)
    crontab = which("crontab")
    if not crontab:
        raise FileNotFoundError("crontab nao encontrado")
    current = subprocess.run(
        [crontab, "-l"],
        capture_output=True,
        text=True,
        check=False,
    )
    existing = current.stdout if current.returncode == 0 else ""
    existing_lines = [line for line in existing.splitlines() if str(SRC / "iptv_ops.py") not in line]
    had_existing = existing != "\n".join(existing_lines) + ("\n" if existing_lines else "")

    if dry_run:
        return {
            "status": "preview",
            "line": cron_line,
            "command": normalize_automation_command(command),
            "schedule": schedule.strip(),
            "had_existing": str(had_existing).lower(),
        }

    if had_existing and not replace_existing:
        return {"status": "exists", "line": cron_line}

    updated_lines = existing_lines + [cron_line]
    updated = "\n".join(updated_lines).strip() + "\n"
    proc = subprocess.run([crontab, "-"], input=updated, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "falha ao instalar cron").strip())
    return {"status": "installed", "line": cron_line, "command": normalize_automation_command(command), "schedule": schedule.strip()}


def remove_cron_entry() -> dict[str, str]:
    crontab = which("crontab")
    if not crontab:
        raise FileNotFoundError("crontab nao encontrado")
    current = subprocess.run(
        [crontab, "-l"],
        capture_output=True,
        text=True,
        check=False,
    )
    existing = current.stdout if current.returncode == 0 else ""
    filtered = [line for line in existing.splitlines() if str(SRC / "iptv_ops.py") not in line]
    updated = ("\n".join(filtered).strip() + "\n") if filtered else ""
    proc = subprocess.run([crontab, "-"], input=updated, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "falha ao remover cron").strip())
    return {"status": "removed"}


@dataclass
class Tee:
    streams: tuple[object, ...]

    def write(self, data: str) -> int:
        for stream in self.streams:
            stream.write(data)
        return len(data)

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


def run_full_validation(
    *,
    workers: int,
    timeout: int,
    input_file: Path,
    progress_every: int,
) -> dict[str, object]:
    log_dir = ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    log_file = log_dir / f"full-validation-{run_id}.log"
    lock_dir = Path("/tmp/iptv-full-validation.lock")

    if not input_file.exists():
        raise FileNotFoundError(f"Playlist de entrada nao encontrada: {input_file}")
    try:
        lock_dir.mkdir(exist_ok=False)
    except FileExistsError as exc:
        raise RuntimeError(f"Ja existe uma validacao completa rodando: {lock_dir}") from exc

    try:
        with log_file.open("w", encoding="utf-8") as handle, contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(Tee((sys.stdout, handle))))
            stack.enter_context(contextlib.redirect_stderr(Tee((sys.stderr, handle))))
            print("== IPTV full validation ==")
            print(f"started_at={time.strftime('%Y-%m-%dT%H:%M:%S')}")
            print(f"root={ROOT}")
            print(f"input={input_file}")
            print(f"workers={workers}")
            print(f"timeout={timeout}")
            print(f"progress_every={progress_every}")
            print()

            print("== validate ==")
            validate_playlist(input_file, timeout, workers, 0, progress_every)
            print()
            print("== profiles ==")
            build_profiles()
            print()
            print("== dashboard ==")
            render_dashboard(build_stats())
            print()
            print("== archive ==")
            archive_outputs()
            print()
            print(f"finished_at={time.strftime('%Y-%m-%dT%H:%M:%S')}")
    finally:
        with contextlib.suppress(FileNotFoundError):
            lock_dir.rmdir()

    return {
        "log_file": str(log_file),
        "input": str(input_file),
        "workers": workers,
        "timeout": timeout,
        "progress_every": progress_every,
    }


def run_update(**kwargs: object) -> None:
    fetch_result = fetch_sources(
        int(kwargs.get("timeout", 45)),
        int(kwargs.get("workers", 16)),
        int(kwargs.get("progress_every", 25)),
        int(kwargs.get("limit", 0)),
    )
    print("== fetch ==")
    print_json(fetch_result)
    print()

    merge_result = merge_playlists()
    print("== merge ==")
    print_json(merge_result)
    print()

    normalize_result = normalize_playlist()
    print("== normalize ==")
    print_json(normalize_result)
    print()

    profiles_result = build_profiles()
    print("== profiles ==")
    print_json(profiles_result)
    print()

    render_dashboard(build_stats())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="IPTV workspace helpers")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("play", help="abre uma URL em mpv, vlc ou ffplay")
    p.add_argument("url")
    p.add_argument("player", nargs="?", default="mpv")
    p.add_argument("title", nargs="?", default="Canal")
    p.set_defaults(func=lambda args: launch_player(args.url, args.player, args.title))

    p = sub.add_parser("kodi-addon", help="configura o addon Kodi para a playlist atual")
    p.add_argument("--list", dest="list_path", default=str(DEFAULT_KODI_LIST))
    p.set_defaults(func=lambda args: setup_kodi_addon(Path(args.list_path).expanduser()))

    p = sub.add_parser("kodi-setup", help="configura o Kodi e tenta iniciá-lo")
    p.add_argument("--list", dest="list_path", default=str(DEFAULT_KODI_LIST))
    p.set_defaults(func=lambda args: launch_kodi(Path(args.list_path).expanduser()))

    p = sub.add_parser("control-room", help="inicia o servidor local do control room")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8472)
    p.add_argument("--no-open", action="store_true")
    p.set_defaults(func=lambda args: open_control_room(args.host, args.port, not args.no_open))

    p = sub.add_parser("dashboard", help="gera o dashboard local")
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=lambda args: build_dashboard(args.open))

    p = sub.add_parser("daily", help="executa o fluxo diário completo")
    p.set_defaults(func=lambda args: daily_refresh())

    p = sub.add_parser("update", help="fetch -> merge -> normalize -> profiles")
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--timeout", type=int, default=45)
    p.add_argument("--progress-every", type=int, default=25)
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(func=lambda args: run_update(workers=args.workers, timeout=args.timeout, progress_every=args.progress_every, limit=args.limit))

    p = sub.add_parser("fetch", help="baixa fontes diretas e descobertas")
    p.add_argument("--timeout", type=int, default=45)
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--progress-every", type=int, default=25)
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(
        func=lambda args: fetch_sources(args.timeout, args.workers, args.progress_every, args.limit)
    )

    p = sub.add_parser("merge", help="une as listas brutas em um master")
    p.add_argument("--input-dir", default="")
    p.set_defaults(
        func=lambda args: merge_playlists(Path(args.input_dir).expanduser()) if args.input_dir else merge_playlists()
    )

    p = sub.add_parser("normalize", help="filtra, deduplica e enriquece o master")
    p.add_argument("--input", default="")
    p.set_defaults(
        func=lambda args: normalize_playlist(Path(args.input).expanduser()) if args.input else normalize_playlist()
    )

    p = sub.add_parser("validate", help="valida streams e gera a playlist funcional")
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=12)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--progress-every", type=int, default=50)
    p.set_defaults(
        func=lambda args: validate_playlist(
            Path(args.input).expanduser() if args.input else None,
            args.timeout,
            args.workers,
            args.limit,
            args.progress_every,
        )
    )

    p = sub.add_parser("profiles", help="gera playlists personalizadas")
    p.set_defaults(func=lambda args: build_profiles())

    p = sub.add_parser("stats", help="mostra estatísticas em JSON")
    p.set_defaults(func=lambda args: build_stats())

    p = sub.add_parser("archive", help="arquiva a saída atual")
    p.set_defaults(func=lambda args: archive_outputs())

    p = sub.add_parser("full-validation", help="executa validacao completa com log e lock")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--timeout", type=int, default=12)
    p.add_argument("--input", default=str(ROOT / "playlists" / "current" / "normalized.m3u"))
    p.add_argument("--progress-every", type=int, default=50)
    p.set_defaults(
        func=lambda args: run_full_validation(
            workers=args.workers,
            timeout=args.timeout,
            input_file=Path(args.input).expanduser(),
            progress_every=args.progress_every,
        )
    )

    p = sub.add_parser("install-systemd-user", help="instala service/timer de usuario")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--calendar", default="*-*-* 05,17:00:00")
    p.add_argument("--command", default="daily")
    p.set_defaults(func=lambda args: write_systemd_user_unit(args.dry_run, calendar=args.calendar, command=args.command))

    p = sub.add_parser("remove-systemd-user", help="remove service/timer de usuario")
    p.set_defaults(func=lambda args: remove_systemd_user_unit())

    p = sub.add_parser("install-cron", help="instala uma entrada de cron para daily")
    p.add_argument("--schedule", default="0 5 * * *")
    p.add_argument("--command", default="daily")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--replace-existing", action="store_true")
    p.set_defaults(func=lambda args: write_cron_entry(args.schedule, command=args.command, dry_run=args.dry_run, replace_existing=args.replace_existing))

    p = sub.add_parser("remove-cron", help="remove entradas cron do workspace IPTV")
    p.set_defaults(func=lambda args: remove_cron_entry())

    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    result = args.func(args)
    if isinstance(result, Path):
        print(result)
    elif isinstance(result, (dict, list)):
        print_json(result)
    elif result is not None and not isinstance(result, int):
        print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
