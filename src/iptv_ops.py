#!/usr/bin/env python3
from __future__ import annotations

import argparse

try:
    from rich_argparse import RichHelpFormatter as _HelpFormatter
except ImportError:
    _HelpFormatter = argparse.HelpFormatter  # type: ignore[assignment,misc]
import contextlib
import difflib
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import textwrap
import time
import traceback
import webbrowser
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any, Callable, Iterable
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PYTHON = sys.executable or "python3"
CONTROL_ROOM = SRC / "control_room_server.py"
#: Código de saída do ``daily`` com a publicação segurada pela trava de queda.
PUBLICATION_HELD_EXIT = 3
PIPELINE = SRC / "iptv_pipeline.py"
KODI_USERDATA = Path.home() / ".kodi" / "userdata"
KODI_ADDON_DATA = KODI_USERDATA / "addon_data" / "pvr.iptvsimple"
KODI_ADDON_BACKUPS = Path.home() / ".kodi" / "addon-backups"
KODI_BUILD_ROOT = Path(
    os.environ.get(
        "STREAMWORKS_KODI_BUILD_ROOT",
        str(Path.home() / "git-clones" / "xbmc" / "addons-omega"),
    )
).expanduser()
KODI_IPTV_SIMPLE_ADDON_DIRS = (
    Path.home() / ".kodi" / "addons" / "pvr.iptvsimple",
    Path("/usr/lib/kodi/addons/pvr.iptvsimple"),
    Path("/usr/share/kodi/addons/pvr.iptvsimple"),
)
KODI_REQUIRED_INPUTSTREAMS = (
    "inputstream.ffmpegdirect",
    "inputstream.adaptive",
    "inputstream.rtmp",
)
DEFAULT_KODI_LIST = ROOT / "playlists" / "current" / "functional.m3u"
CONTROL_ROOM_URL = "http://127.0.0.1:8472/"
KODI_REMOTE_PLAYLIST_SCHEMES = {"http", "https", "smb", "nfs", "upnp"}
DASHBOARD_DIR = ROOT / "data" / "dashboard"
DASHBOARD_SNAPSHOTS_DIR = DASHBOARD_DIR / "snapshots"
DASHBOARD_COMPARE_DIR = DASHBOARD_DIR / "comparisons"
CRON_WORKSPACE_PATTERN = re.compile(
    r"^(?P<schedule>(?:\S+\s+){4}\S+)\s+cd '.*?' && '.*?/iptv_ops\.py' (?P<command>[\w-]+) >> '.*?/logs/cron\.log' 2>&1$"
)

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from iptv_vod_catalog import MAX_SOURCES, _verified_snapshot  # noqa: E402
from iptv_vod_metadata import (  # noqa: E402
    DEFAULT_CACHE_PATH as VOD_METADATA_CACHE,
)
from iptv_vod_metadata import (  # noqa: E402
    DEFAULT_STATE_PATH as VOD_ENRICH_STATE,
)
import secret_store  # noqa: E402
import vod_recheck  # noqa: E402
from iptv_vod_metadata import enrich_from_env, omdb_refresh_from_env  # noqa: E402
from iptv_source_triage import format_summary, run_source_triage  # noqa: E402
import iptv_source_policy  # noqa: E402
from iptv_report_archive import report_series  # noqa: E402
import device_tokens  # noqa: E402
import addon_check  # noqa: E402
from addon_contract import AddonContractError  # noqa: E402
from addon_registry import AddonNotFound, AddonRegistry  # noqa: E402
from iptv_pipeline import (  # noqa: E402
    CONFIG_DIR,
    DATA_DIR,
    DISCOVERED_QUARANTINE_PATH,
    load_discovered_specs,
    RAW_DIR,
    REPORTS_DIR,
    CURRENT_DIR,
    ValidationCache,
    archive_outputs,
    build_profiles,
    build_stats,
    catalog_compact,
    catalog_prune,
    catalog_cutover_status,
    catalog_compare_candidate,
    catalog_backfill_structure,
    catalog_backfill_legacy_structure,
    catalog_activate,
    catalog_cutover_advance,
    catalog_active_status,
    catalog_rollback,
    catalog_promote,
    catalog_export_candidate,
    catalog_stats,
    catalog_verify,
    compare_validations,
    configure_sources_parser,
    compress_old_data,
    daily_refresh,
    daily_cli_summary,
    publish_held,
    DEFAULT_DISCOVER_MAX_LINKS,
    DEFAULT_EPG_MAX_BYTES,
    DEFAULT_EPG_TIMEOUT,
    DEFAULT_EPG_WORKERS,
    discover_sources,
    fetch_fast_pluto,
    parse_cli_playlist,
    search_entries,
    VALIDATION_PRESETS,
    DEFAULT_ACTIVE_PROBE,
    DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE,
    is_socks_proxy_configured,
    extract_auth,
    feedback,
    fetch_sources,
    load_epg_urls,
    merge_playlists,
    normalize_playlist,
    notify_desktop,
    prune_snapshots,
    read_json_file,
    render_dashboard,
    render_validation_report_html,
    runs_list,
    scan_logos,
    snapshot_rollback,
    suggest_quarantine,
    suggest_quarantine_trend,
    source_reliability,
    apply_quarantine,
    suggest_revival,
    apply_revival,
    suggest_blocked_hosts,
    suggest_collapsed_hosts,
    apply_blocked_hosts,
    blocked_host_canary,
    stamp_blocked_hosts_ttl,
    host_concentration_alerts,
    stream_vault_report,
    stream_vault_seed,
    stream_vault_unretire,
    stream_vault_wake,
    today_str,
    validate_epg_sources,
    validate_playlist,
    validate_vod_playlist,
    USER_AGENT,
)
from iptv_http import FailureKind, run_http_validation_batch  # noqa: E402

import iptv_diagnostics  # noqa: E402


def which(binary: str) -> str | None:
    return shutil.which(binary)


@dataclass(frozen=True)
class OpsRuntime:
    """Fronteira injetável para efeitos externos dos comandos operacionais.

    Os métodos consultam os símbolos do módulo no momento da chamada. Isso
    preserva compatibilidade com integrações e testes que já substituem
    ``which``/``subprocess`` e permite runtimes determinísticos novos.
    """

    def find_binary(self, binary: str) -> str | None:
        return which(binary)

    def popen(self, argv: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        return subprocess.Popen(argv, **kwargs)

    def run(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.run(argv, **kwargs)

    def open_browser(self, url: str) -> bool:
        return webbrowser.open(url)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def connect_sqlite(self, path: Path) -> sqlite3.Connection:
        return sqlite3.connect(path)


DEFAULT_OPS_RUNTIME = OpsRuntime()


def _ops_runtime(runtime: OpsRuntime | None) -> OpsRuntime:
    return runtime or DEFAULT_OPS_RUNTIME


def as_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def print_json(value: object) -> None:
    raw = json.dumps(value, ensure_ascii=False, indent=2)
    # JSON em pipe ou arquivo é contrato de máquina: o rich obedece a
    # FORCE_COLOR mesmo sem TTY e injetaria ANSI no meio do documento.
    if not sys.stdout.isatty():
        print(raw)
        return
    try:
        from rich import print_json as _rich_print_json

        _rich_print_json(raw)
    except ImportError:
        print(raw)


def pipeline_cmd(*args: str) -> list[str]:
    return [PYTHON, str(PIPELINE), *args]


ALLOWED_AUTOMATION_COMMANDS = {
    "daily",
    "update",
    "validate",
    "vod",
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


def open_url(url: str, *, runtime: OpsRuntime | None = None) -> None:
    runtime = _ops_runtime(runtime)
    opener = runtime.find_binary("xdg-open")
    if opener:
        runtime.popen(
            [opener, url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return
    runtime.open_browser(url)


def launch_player(
    url: str,
    player: str = "mpv",
    title: str = "Canal",
    *,
    runtime: OpsRuntime | None = None,
) -> None:
    runtime = _ops_runtime(runtime)
    url = url.strip()
    title = title.strip() or "Canal"
    if not url:
        raise ValueError("URL obrigatoria")

    match player:
        case "mpv":
            binary = runtime.find_binary("mpv")
            args = (
                [binary, "--fs", f"--force-media-title={title}", url]
                if binary
                else None
            )
        case "vlc":
            binary = runtime.find_binary("vlc")
            args = [binary, f"--meta-title={title}", url] if binary else None
        case "ffplay":
            binary = runtime.find_binary("ffplay")
            args = [binary, "-fs", "-window_title", title, url] if binary else None
        case _:
            raise ValueError(f"Player desconhecido: {player}")

    if not args or args[0] is None:
        raise FileNotFoundError(f"Executavel nao encontrado para player: {player}")

    runtime.popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def kodi_iptv_simple_installed() -> bool:
    return any(path.exists() for path in KODI_IPTV_SIMPLE_ADDON_DIRS)


def kodi_addon_dirs(addon_id: str) -> list[Path]:
    return [
        Path.home() / ".kodi" / "addons" / addon_id,
        Path("/usr/lib/kodi/addons") / addon_id,
        Path("/usr/share/kodi/addons") / addon_id,
    ]


def kodi_addon_installed(addon_id: str) -> bool:
    return any(path.exists() for path in kodi_addon_dirs(addon_id))


def enable_kodi_addon_db(addon_id: str, *, runtime: OpsRuntime | None = None) -> None:
    runtime = _ops_runtime(runtime)
    db_path = KODI_USERDATA / "Database" / "Addons33.db"
    if not db_path.exists():
        return
    with contextlib.closing(runtime.connect_sqlite(db_path)) as conn:
        with conn:
            conn.execute(
                """
                insert into installed(addonID, enabled, installDate, lastUpdated, lastUsed, origin, disabledReason)
                values(?, 1, datetime('now'), datetime('now'), '', '', 0)
                on conflict(addonID) do update set
                  enabled = 1,
                  disabledReason = 0,
                  lastUpdated = datetime('now')
                """,
                (addon_id,),
            )


def install_kodi_addon_from_build(
    addon_id: str,
    source_dir: Path,
    *,
    runtime: OpsRuntime | None = None,
) -> dict[str, str]:
    source_dir = source_dir.expanduser().resolve()
    if not (source_dir / "addon.xml").exists():
        raise FileNotFoundError(f"addon.xml nao encontrado em {source_dir}")
    if not any(source_dir.glob(f"{addon_id}.so*")):
        raise FileNotFoundError(
            f"biblioteca {addon_id}.so nao encontrada em {source_dir}"
        )

    target_dir = Path.home() / ".kodi" / "addons" / addon_id
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    backup = ""
    if target_dir.exists():
        KODI_ADDON_BACKUPS.mkdir(parents=True, exist_ok=True)
        backup_path = (
            KODI_ADDON_BACKUPS
            / f"{target_dir.name}.backup-{time.strftime('%Y%m%d-%H%M%S')}"
        )
        shutil.move(str(target_dir), str(backup_path))
        backup = str(backup_path)
    shutil.copytree(source_dir, target_dir)
    enable_kodi_addon_db(addon_id, runtime=runtime)
    return {
        "addon": addon_id,
        "installed": str(target_dir),
        "source": str(source_dir),
        "backup": backup,
    }


def install_kodi_inputstreams(
    source_root: Path = KODI_BUILD_ROOT,
    *,
    runtime: OpsRuntime | None = None,
) -> dict[str, object]:
    source_root = source_root.expanduser().resolve()
    installed = [
        install_kodi_addon_from_build(addon_id, source_root / addon_id, runtime=runtime)
        for addon_id in KODI_REQUIRED_INPUTSTREAMS
    ]
    return {
        "installed": installed,
        "status": kodi_status(runtime=runtime),
    }


def kodi_control_room_playlist_url(control_room_url: str = CONTROL_ROOM_URL) -> str:
    base = control_room_url.rstrip("/") + "/"
    return urljoin(base, "playlists/current/functional.m3u")


def _validate_kodi_remote_playlist(url: str) -> str:
    value = url.strip()
    parsed = urlparse(value)
    if parsed.scheme.lower() not in KODI_REMOTE_PLAYLIST_SCHEMES or not parsed.netloc:
        allowed = ", ".join(sorted(KODI_REMOTE_PLAYLIST_SCHEMES))
        raise ValueError(f"URL remota Kodi invalida; esquemas aceitos: {allowed}")
    return value


def _kodi_source_root(reference: str, is_remote: bool) -> str:
    if not is_remote:
        return f"{ROOT}/"
    parsed = urlparse(reference)
    path = parsed.path.rsplit("/", 1)[0]
    root_path = f"{path}/" if path else "/"
    return parsed._replace(path=root_path, params="", query="", fragment="").geturl()


def resolve_kodi_playlist_reference(
    list_path: Path | None = None,
    playlist_url: str | None = None,
    *,
    prefer_remote: bool = False,
    control_room_url: str = CONTROL_ROOM_URL,
) -> tuple[str, bool]:
    if playlist_url:
        return _validate_kodi_remote_playlist(playlist_url), True

    playlist = (list_path or DEFAULT_KODI_LIST).expanduser().resolve()
    if not playlist.exists():
        raise FileNotFoundError(f"Playlist nao encontrada: {playlist}")

    if prefer_remote:
        return kodi_control_room_playlist_url(control_room_url), True
    return str(playlist), False


def install_kodi_iptv_simple(
    source_dir: Path = KODI_BUILD_ROOT / "pvr.iptvsimple",
    list_path: Path | None = None,
    epg_url: str | None = None,
    playlist_url: str | None = None,
    prefer_remote: bool = False,
    control_room_url: str = CONTROL_ROOM_URL,
    runtime: OpsRuntime | None = None,
) -> dict[str, object]:
    source_dir = source_dir.expanduser().resolve()
    if not (source_dir / "addon.xml").exists():
        raise FileNotFoundError(f"addon.xml nao encontrado em {source_dir}")
    if not any(source_dir.glob("pvr.iptvsimple.so*")):
        raise FileNotFoundError(
            f"biblioteca pvr.iptvsimple.so nao encontrada em {source_dir}"
        )

    target_dir = Path.home() / ".kodi" / "addons" / "pvr.iptvsimple"
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    backup = ""
    if target_dir.exists():
        KODI_ADDON_BACKUPS.mkdir(parents=True, exist_ok=True)
        backup_path = (
            KODI_ADDON_BACKUPS
            / f"{target_dir.name}.backup-{time.strftime('%Y%m%d-%H%M%S')}"
        )
        shutil.move(str(target_dir), str(backup_path))
        backup = str(backup_path)
    shutil.copytree(source_dir, target_dir)

    playlist_ref = setup_kodi_addon(
        list_path,
        epg_url,
        playlist_url=playlist_url,
        prefer_remote=prefer_remote,
        control_room_url=control_room_url,
    )
    enable_kodi_addon_db("pvr.iptvsimple", runtime=runtime)

    return {
        "installed": str(target_dir),
        "source": str(source_dir),
        "backup": backup,
        "playlist": str(playlist_ref),
        "settings": str(KODI_ADDON_DATA / "settings.xml"),
        "status": kodi_status(runtime=runtime),
    }


def setup_kodi_addon(
    list_path: Path | None = None,
    epg_url: str | None = None,
    *,
    playlist_url: str | None = None,
    prefer_remote: bool = False,
    control_room_url: str = CONTROL_ROOM_URL,
) -> str:
    playlist_ref, playlist_is_remote = resolve_kodi_playlist_reference(
        list_path,
        playlist_url,
        prefer_remote=prefer_remote,
        control_room_url=control_room_url,
    )
    configured_epg = epg_url or next(iter(load_epg_urls()), "")
    epg_is_remote = configured_epg.startswith(("http://", "https://"))
    epg_path_type = "1" if epg_is_remote else "0"
    epg_path = "" if epg_is_remote else configured_epg
    epg_remote_url = configured_epg if epg_is_remote else ""
    playlist_path_type = "1" if playlist_is_remote else "0"
    playlist_path = "" if playlist_is_remote else playlist_ref
    playlist_url_value = playlist_ref if playlist_is_remote else ""
    playlist_path_attr = html.escape(playlist_path, quote=True)
    playlist_url_attr = html.escape(playlist_url_value, quote=True)
    epg_path_attr = html.escape(epg_path, quote=True)
    epg_remote_url_attr = html.escape(epg_remote_url, quote=True)
    source_root = html.escape(
        _kodi_source_root(playlist_ref, playlist_is_remote),
        quote=True,
    )

    KODI_ADDON_DATA.mkdir(parents=True, exist_ok=True)
    KODI_USERDATA.mkdir(parents=True, exist_ok=True)

    (KODI_ADDON_DATA / "settings.xml").write_text(
        textwrap.dedent(f"""\
            <settings>
              <setting id="m3uPathType" value="{playlist_path_type}" />
              <setting id="m3uPath" value="{playlist_path_attr}" />
              <setting id="m3uUrl" value="{playlist_url_attr}" />
              <setting id="epgPathType" value="{epg_path_type}" />
              <setting id="epgPath" value="{epg_path_attr}" />
              <setting id="epgUrl" value="{epg_remote_url_attr}" />
              <setting id="logoPathType" value="0" />
              <setting id="logoPath" value="" />
              <setting id="startGroupChannelNumberFromOne" value="true" />
              <setting id="useProviderChannelNumbers" value="false" />
              <setting id="sepinateGroups" value="true" />
            </settings>
            """).strip()
        + "\n",
        encoding="utf-8",
    )

    instance_settings = KODI_ADDON_DATA / "instance-settings-1.xml"
    if instance_settings.exists():
        tree = ET.parse(instance_settings)
        root = tree.getroot()
    else:
        root = ET.Element("settings", {"version": "2"})
        tree = ET.ElementTree(root)

    def set_instance_value(setting_id: str, value: str) -> None:
        node = root.find(f"./setting[@id='{setting_id}']")
        if node is None:
            node = ET.SubElement(root, "setting", {"id": setting_id})
        node.attrib.pop("default", None)
        node.text = value

    set_instance_value("kodi_addon_instance_name", "IPTV")
    set_instance_value("kodi_addon_instance_enabled", "true")
    set_instance_value("m3uPathType", playlist_path_type)
    set_instance_value("m3uPath", playlist_path)
    set_instance_value("m3uUrl", playlist_url_value)
    set_instance_value("epgPathType", epg_path_type)
    set_instance_value("epgPath", epg_path)
    set_instance_value("epgUrl", epg_remote_url)
    set_instance_value("logoPathType", "0")
    set_instance_value("logoPath", "")
    set_instance_value("useFFmpegReconnect", "true")
    ET.indent(tree, space="    ")
    tree.write(instance_settings, encoding="utf-8", xml_declaration=False)

    (KODI_USERDATA / "sources.xml").write_text(
        textwrap.dedent(f"""\
            <sources>
              <programs>
                <default pathversion="1"></default>
              </programs>
              <video>
                <default pathversion="1"></default>
                <source>
                  <name>IPTV</name>
                  <path pathversion="1">{source_root}</path>
                </source>
              </video>
            </sources>
            """).strip()
        + "\n",
        encoding="utf-8",
    )

    return playlist_ref


def launch_kodi(
    list_path: Path | None = None,
    epg_url: str | None = None,
    *,
    playlist_url: str | None = None,
    prefer_remote: bool = False,
    control_room_url: str = CONTROL_ROOM_URL,
    runtime: OpsRuntime | None = None,
) -> dict[str, str]:
    runtime = _ops_runtime(runtime)
    playlist = setup_kodi_addon(
        list_path,
        epg_url,
        playlist_url=playlist_url,
        prefer_remote=prefer_remote,
        control_room_url=control_room_url,
    )
    kodi = runtime.find_binary("kodi")
    if kodi:
        runtime.popen(
            [kodi],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    return {
        "playlist": str(playlist),
        "kodi": "started" if kodi else "not-found",
        "pvr_iptvsimple": "installed" if kodi_iptv_simple_installed() else "missing",
        "settings": str(KODI_ADDON_DATA / "settings.xml"),
    }


def kodi_status(*, runtime: OpsRuntime | None = None) -> dict[str, object]:
    runtime = _ops_runtime(runtime)
    missing_inputstreams = [
        addon_id
        for addon_id in KODI_REQUIRED_INPUTSTREAMS
        if not kodi_addon_installed(addon_id)
    ]
    return {
        "kodi_binary": runtime.find_binary("kodi") or "",
        "pvr_iptvsimple": "installed" if kodi_iptv_simple_installed() else "missing",
        "checked_addon_dirs": [str(path) for path in KODI_IPTV_SIMPLE_ADDON_DIRS],
        "missing_inputstreams": missing_inputstreams,
        "settings_file": str(KODI_ADDON_DATA / "settings.xml"),
        "settings_exists": (KODI_ADDON_DATA / "settings.xml").exists(),
        "default_playlist": str(DEFAULT_KODI_LIST),
        "default_playlist_url": kodi_control_room_playlist_url(),
        "default_playlist_exists": DEFAULT_KODI_LIST.exists(),
    }


def open_control_room(
    host: str = "127.0.0.1",
    port: int = 8472,
    open_browser: bool = True,
    *,
    runtime: OpsRuntime | None = None,
) -> dict[str, object]:
    runtime = _ops_runtime(runtime)
    proc = runtime.popen(
        [PYTHON, str(CONTROL_ROOM), "--host", host, "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    if open_browser:
        runtime.sleep(0.4)
        open_url(f"http://{host}:{port}/", runtime=runtime)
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
    runtime: OpsRuntime | None = None,
) -> dict[str, object]:
    runtime = _ops_runtime(runtime)
    command = normalize_automation_command(command)
    calendar = calendar.strip() or "*-*-* 05,17:00:00"
    systemd_user_dir = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "systemd"
        / "user"
    )
    service_path = systemd_user_dir / "iptv-refresh.service"
    timer_path = systemd_user_dir / "iptv-refresh.timer"
    service_text = textwrap.dedent(f"""\
        [Unit]
        Description=IPTV automation workflow ({command})

        [Service]
        Type=oneshot
        WorkingDirectory={ROOT}
        ExecStart={automation_exec_start(command)}
        """).strip()
    timer_text = textwrap.dedent(f"""\
        [Unit]
        Description=Run IPTV automation via systemd user timer

        [Timer]
        OnCalendar={calendar}
        Persistent=true

        [Install]
        WantedBy=timers.target
        """).strip()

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

    systemctl = runtime.find_binary("systemctl")
    warnings: list[str] = []

    if systemctl:
        runtime.run([systemctl, "--user", "daemon-reload"], check=False)
        enable_proc = runtime.run(
            [systemctl, "--user", "enable", "--now", timer_path.name],
            capture_output=True,
            text=True,
            check=False,
        )
        if enable_proc.returncode != 0:
            err = (enable_proc.stderr or enable_proc.stdout or "").strip()
            warnings.append(
                f"systemctl enable falhou (returncode={enable_proc.returncode}): {err}"
            )

        # Detecta se o timer ficou realmente ativo
        active_proc = runtime.run(
            [systemctl, "--user", "is-active", timer_path.name],
            capture_output=True,
            text=True,
            check=False,
        )
        timer_active = active_proc.returncode == 0

        if not timer_active:
            # Verifica se o daemon do usuario esta rodando
            daemon_proc = runtime.run(
                [systemctl, "--user", "status"],
                capture_output=True,
                text=True,
                check=False,
            )
            daemon_ok = daemon_proc.returncode == 0

            if not daemon_ok:
                user = os.environ.get("USER", os.environ.get("LOGNAME", "$(whoami)"))
                warnings.append(
                    "systemd --user nao esta ativo: o timer nao iniciara automaticamente "
                    f"no proximo boot. Execute: loginctl enable-linger {user}"
                )
            else:
                warnings.append(
                    "timer nao ficou ativo apos enable; verifique: "
                    f"systemctl --user status {timer_path.name}"
                )
    else:
        warnings.append("systemctl nao encontrado; timer nao foi ativado")

    result: dict[str, object] = {
        "service_path": str(service_path),
        "timer_path": str(timer_path),
        "command": command,
        "calendar": calendar,
    }
    if warnings:
        for w in warnings:
            feedback(f"write_systemd_user_unit: {w}", level="warn")
        result["warnings"] = warnings
    return result


def remove_systemd_user_unit(*, runtime: OpsRuntime | None = None) -> dict[str, str]:
    runtime = _ops_runtime(runtime)
    systemd_user_dir = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "systemd"
        / "user"
    )
    service_path = systemd_user_dir / "iptv-refresh.service"
    timer_path = systemd_user_dir / "iptv-refresh.timer"
    systemctl = runtime.find_binary("systemctl")
    if systemctl:
        runtime.run(
            [systemctl, "--user", "disable", "--now", timer_path.name], check=False
        )
        runtime.run([systemctl, "--user", "daemon-reload"], check=False)
    service_path.unlink(missing_ok=True)
    timer_path.unlink(missing_ok=True)
    return {
        "service_path": str(service_path),
        "timer_path": str(timer_path),
        "status": "removed",
    }


def write_cron_entry(
    schedule: str = "0 5 * * *",
    *,
    command: str = "daily",
    dry_run: bool = False,
    replace_existing: bool = False,
    runtime: OpsRuntime | None = None,
) -> dict[str, str]:
    runtime = _ops_runtime(runtime)
    cron_line = automation_cron_line(schedule, command)
    crontab = runtime.find_binary("crontab")
    if not crontab:
        raise FileNotFoundError("crontab nao encontrado")
    current = runtime.run(
        [crontab, "-l"],
        capture_output=True,
        text=True,
        check=False,
    )
    existing = current.stdout if current.returncode == 0 else ""
    existing_lines = [
        line for line in existing.splitlines() if str(SRC / "iptv_ops.py") not in line
    ]
    had_existing = existing != "\n".join(existing_lines) + (
        "\n" if existing_lines else ""
    )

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
    proc = runtime.run(
        [crontab, "-"], input=updated, text=True, capture_output=True, check=False
    )
    if proc.returncode != 0:
        raise RuntimeError(
            (proc.stderr or proc.stdout or "falha ao instalar cron").strip()
        )
    return {
        "status": "installed",
        "line": cron_line,
        "command": normalize_automation_command(command),
        "schedule": schedule.strip(),
    }


def remove_cron_entry(*, runtime: OpsRuntime | None = None) -> dict[str, str]:
    runtime = _ops_runtime(runtime)
    crontab = runtime.find_binary("crontab")
    if not crontab:
        raise FileNotFoundError("crontab nao encontrado")
    current = runtime.run(
        [crontab, "-l"],
        capture_output=True,
        text=True,
        check=False,
    )
    existing = current.stdout if current.returncode == 0 else ""
    filtered = [
        line for line in existing.splitlines() if str(SRC / "iptv_ops.py") not in line
    ]
    updated = ("\n".join(filtered).strip() + "\n") if filtered else ""
    proc = runtime.run(
        [crontab, "-"], input=updated, text=True, capture_output=True, check=False
    )
    if proc.returncode != 0:
        raise RuntimeError(
            (proc.stderr or proc.stdout or "falha ao remover cron").strip()
        )
    return {"status": "removed"}


def _extract_command_from_execstart(text: str) -> str:
    match = re.search(r"iptv_ops\.py\s+([\w-]+)", text)
    return match.group(1) if match else "daily"


def get_systemd_user_status(*, runtime: OpsRuntime | None = None) -> dict[str, object]:
    runtime = _ops_runtime(runtime)
    systemd_user_dir = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "systemd"
        / "user"
    )
    service_path = systemd_user_dir / "iptv-refresh.service"
    timer_path = systemd_user_dir / "iptv-refresh.timer"
    service_text = (
        service_path.read_text(encoding="utf-8") if service_path.exists() else ""
    )
    timer_text = timer_path.read_text(encoding="utf-8") if timer_path.exists() else ""
    command = _extract_command_from_execstart(service_text) if service_text else ""
    calendar_match = re.search(r"^OnCalendar=(.+)$", timer_text, re.MULTILINE)
    calendar = calendar_match.group(1).strip() if calendar_match else ""

    enabled = False
    active = False
    systemctl = runtime.find_binary("systemctl")
    if systemctl and timer_path.exists():
        enabled_proc = runtime.run(
            [systemctl, "--user", "is-enabled", timer_path.name],
            capture_output=True,
            text=True,
            check=False,
        )
        active_proc = runtime.run(
            [systemctl, "--user", "is-active", timer_path.name],
            capture_output=True,
            text=True,
            check=False,
        )
        enabled = enabled_proc.returncode == 0
        active = active_proc.returncode == 0

    return {
        "installed": service_path.exists() and timer_path.exists(),
        "enabled": enabled,
        "active": active,
        "command": command,
        "calendar": calendar,
        "service_path": str(service_path),
        "timer_path": str(timer_path),
    }


def get_cron_status(*, runtime: OpsRuntime | None = None) -> dict[str, object]:
    runtime = _ops_runtime(runtime)
    crontab = runtime.find_binary("crontab")
    if not crontab:
        return {
            "installed": False,
            "available": False,
            "schedule": "",
            "command": "",
            "line": "",
        }
    current = runtime.run([crontab, "-l"], capture_output=True, text=True, check=False)
    existing = current.stdout if current.returncode == 0 else ""
    for line in existing.splitlines():
        if str(SRC / "iptv_ops.py") not in line:
            continue
        match = CRON_WORKSPACE_PATTERN.match(line.strip())
        return {
            "installed": True,
            "available": True,
            "schedule": match.group("schedule") if match else "",
            "command": (
                match.group("command")
                if match
                else _extract_command_from_execstart(line)
            ),
            "line": line.strip(),
        }
    return {
        "installed": False,
        "available": True,
        "schedule": "",
        "command": "",
        "line": "",
    }


def _dashboard_snapshot_slug(label: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", label.strip().lower())
    return clean.strip("-")[:32]


def create_dashboard_snapshot(label: str = "") -> dict[str, object]:
    dashboard_path = render_dashboard(build_stats())
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    suffix = _dashboard_snapshot_slug(label)
    snap_name = f"{timestamp}-{suffix}" if suffix else timestamp
    snap_dir = DASHBOARD_SNAPSHOTS_DIR / snap_name
    snap_dir.mkdir(parents=True, exist_ok=True)

    copied = []
    for name in ("index.html", "styles.css", "app.js", "latest.json"):
        src = DASHBOARD_DIR / name
        if src.exists():
            shutil.copy2(src, snap_dir / name)
            copied.append(name)

    stats = read_json_file(DASHBOARD_DIR / "latest.json", build_stats())
    metadata = {
        "snapshot": snap_name,
        "label": label.strip(),
        "created_at": timestamp,
        "source_dashboard": str(dashboard_path),
        "metrics": stats.get("metrics", {}),
    }
    (snap_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"snapshot_dir": str(snap_dir), "files": copied, "metadata": metadata}


def list_dashboard_snapshots() -> list[dict[str, Any]]:
    if not DASHBOARD_SNAPSHOTS_DIR.exists():
        return []
    snapshots = []
    for snap_dir in sorted(
        [p for p in DASHBOARD_SNAPSHOTS_DIR.iterdir() if p.is_dir()], reverse=True
    ):
        metadata_path = snap_dir / "metadata.json"
        metadata = read_json_file(
            metadata_path, {"snapshot": snap_dir.name, "created_at": snap_dir.name}
        )
        metadata["path"] = str(snap_dir)
        snapshots.append(metadata)
    return snapshots


def compare_dashboard_snapshots(
    left: str | None = None, right: str | None = None
) -> dict[str, Any]:
    snapshots = list_dashboard_snapshots()
    if len(snapshots) < 2 and (not left or not right):
        raise FileNotFoundError("São necessários ao menos dois snapshots para comparar")

    available = {Path(item["path"]).name: item for item in snapshots}
    left_meta = available.get(left) if left else snapshots[1]
    right_meta = available.get(right) if right else snapshots[0]
    if not left_meta or not right_meta:
        raise FileNotFoundError("Snapshot solicitado não encontrado")

    left_dir = Path(str(left_meta["path"]))
    right_dir = Path(str(right_meta["path"]))
    left_stats = read_json_file(left_dir / "latest.json", {})
    right_stats = read_json_file(right_dir / "latest.json", {})
    left_json = json.dumps(left_stats, ensure_ascii=False, indent=2)
    right_json = json.dumps(right_stats, ensure_ascii=False, indent=2)
    left_metrics = left_stats.get("metrics", {})
    right_metrics = right_stats.get("metrics", {})

    metric_keys = sorted(set(left_metrics) | set(right_metrics))
    rows = []
    for key in metric_keys:
        left_value = left_metrics.get(key, 0)
        right_value = right_metrics.get(key, 0)
        try:
            delta = right_value - left_value
        except TypeError:
            delta = "n/a"
        rows.append((key, left_value, right_value, delta))

    diff_html = difflib.HtmlDiff(wrapcolumn=100).make_table(
        left_json.splitlines(),
        right_json.splitlines(),
        fromdesc=html.escape(Path(left_dir).name),
        todesc=html.escape(Path(right_dir).name),
        context=True,
        numlines=3,
    )

    DASHBOARD_COMPARE_DIR.mkdir(parents=True, exist_ok=True)
    compare_path = (
        DASHBOARD_COMPARE_DIR
        / f"compare-{Path(left_dir).name}-vs-{Path(right_dir).name}.html"
    )
    metrics_rows = "".join(
        f"<tr><td>{html.escape(key)}</td><td>{left}</td><td>{right}</td><td>{delta}</td></tr>"
        for key, left, right, delta in rows
    )
    compare_html = f"""<!doctype html>
<html lang='pt-BR'>
<head>
<meta charset='utf-8'>
<title>Dashboard snapshot compare</title>
<style>
body {{ font-family: Inter, system-ui, sans-serif; background:#0b0e14; color:#e7ecf5; margin:0; padding:24px; }}
a {{ color:#ff9557; }}
.grid {{ display:grid; grid-template-columns: 1fr 1fr; gap:16px; margin:20px 0; }}
.card {{ background:#131a29; border:1px solid #253047; border-radius:16px; padding:16px; }}
iframe {{ width:100%; height:540px; border:1px solid #253047; border-radius:12px; background:#fff; }}
table {{ width:100%; border-collapse: collapse; margin-top:12px; }}
th, td {{ border-bottom:1px solid #253047; padding:8px; text-align:left; }}
.diff {{ overflow:auto; background:#131a29; border:1px solid #253047; border-radius:16px; padding:16px; }}
</style>
</head>
<body>
<h1>Comparador visual de snapshots do dashboard</h1>
<p><strong>Esquerda:</strong> {html.escape(Path(left_dir).name)} · <strong>Direita:</strong> {html.escape(Path(right_dir).name)}</p>
<div class='card'>
  <table>
    <thead><tr><th>Métrica</th><th>Anterior</th><th>Atual</th><th>Delta</th></tr></thead>
    <tbody>{metrics_rows}</tbody>
  </table>
</div>
<div class='grid'>
  <div class='card'><h2>{html.escape(Path(left_dir).name)}</h2><iframe src='../snapshots/{html.escape(Path(left_dir).name)}/index.html'></iframe></div>
  <div class='card'><h2>{html.escape(Path(right_dir).name)}</h2><iframe src='../snapshots/{html.escape(Path(right_dir).name)}/index.html'></iframe></div>
</div>
<div class='diff'>
  <h2>Diff de latest.json</h2>
  {diff_html}
</div>
</body>
</html>
"""
    compare_path.write_text(compare_html, encoding="utf-8")
    return {
        "left": str(left_dir),
        "right": str(right_dir),
        "compare_path": str(compare_path),
        "rows": rows,
    }


@dataclass
class Tee:
    streams: tuple[IO[str], ...]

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
    limit: int = 0,
    use_cache: bool = True,
    preset: str | None = None,
    lock_dir: Path | None = None,
    pre_normalize: bool = True,
) -> dict[str, object]:
    if preset:
        pr = VALIDATION_PRESETS[preset]
        workers, timeout = pr["workers"], pr["timeout"]
        feedback(
            f"full-validation: preset={preset} workers={workers} timeout={timeout}s"
        )
    log_dir = ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    log_file = log_dir / f"full-validation-{run_id}.log"
    lock_dir = lock_dir or Path(
        os.environ.get(
            "IPTV_FULL_VALIDATION_LOCK_DIR", "/tmp/iptv-full-validation.lock"
        )
    )

    if not input_file.exists():
        raise FileNotFoundError(f"Playlist de entrada nao encontrada: {input_file}")

    pid_file = lock_dir / "pid"
    try:
        lock_dir.mkdir(exist_ok=False)
    except FileExistsError:
        # verificar se o processo dono ainda está vivo (stale lock)
        stale = True
        try:
            owner_pid = int(pid_file.read_text(encoding="utf-8").strip())
            os.kill(owner_pid, 0)  # sinal 0 apenas verifica existência
            stale = False
        except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
            pass  # pid ausente ou processo morto → lock obsoleto

        if stale:
            with contextlib.suppress(OSError):
                pid_file.unlink(missing_ok=True)
                lock_dir.rmdir()
            lock_dir.mkdir(exist_ok=False)
        else:
            raise RuntimeError(
                f"Validacao completa ja rodando (PID {owner_pid}): {lock_dir}"
            )

    pid_file.write_text(str(os.getpid()), encoding="utf-8")

    def find_latest_raw_snapshot() -> Path | None:
        if not RAW_DIR.exists():
            return None
        candidates = sorted((p for p in RAW_DIR.iterdir() if p.is_dir()), reverse=True)
        for candidate in candidates:
            try:
                if any(candidate.rglob("*.m3u")):
                    return candidate
            except OSError:
                continue
        return None

    def run_stage(name: str, action: Callable[[], Any]) -> Any:
        started = time.monotonic()
        print(f"== {name} ==", flush=True)
        try:
            result = action()
        except Exception as exc:
            elapsed = time.monotonic() - started
            feedback(
                f"full-validation: etapa '{name}' falhou apos {elapsed:.1f}s: "
                f"{type(exc).__name__}: {exc}",
                level="error",
            )
            raise
        elapsed = time.monotonic() - started
        feedback(f"full-validation: etapa '{name}' concluida em {elapsed:.1f}s")
        print()
        return result

    dashboard_ran = False
    try:
        with (
            log_file.open("w", encoding="utf-8") as handle,
            contextlib.ExitStack() as stack,
        ):
            stack.enter_context(contextlib.redirect_stdout(Tee((sys.stdout, handle))))
            stack.enter_context(contextlib.redirect_stderr(Tee((sys.stderr, handle))))
            print("== IPTV full validation ==")
            print(f"started_at={time.strftime('%Y-%m-%dT%H:%M:%S')}")
            print(f"root={ROOT}")
            print(f"input={input_file}")
            print(f"workers={workers}")
            print(f"timeout={timeout}")
            print(f"limit={limit}")
            print(f"use_cache={use_cache}")
            print(f"progress_every={progress_every}")
            print(f"pre_normalize={'on' if pre_normalize else 'off'}")
            print()

            if pre_normalize:
                today_raw = RAW_DIR / today_str()
                merge_input: Path | None = None
                if today_raw.exists() and any(today_raw.rglob("*.m3u")):
                    merge_input = today_raw
                else:
                    latest_raw = find_latest_raw_snapshot()
                    if latest_raw is not None:
                        merge_input = latest_raw
                        feedback(
                            f"full-validation: raw do dia ausente; usando snapshot mais recente: {latest_raw}",
                            level="warn",
                        )
                if merge_input is not None:
                    run_stage("merge", lambda: merge_playlists(merge_input))
                    normalize_result = run_stage("normalize", normalize_playlist)
                    input_file = Path(normalize_result["output"])
                    feedback(f"full-validation: entrada atualizada para {input_file}")
                else:
                    feedback(
                        "full-validation: sem snapshot raw disponivel; pulando merge/normalize e mantendo --input",
                        level="warn",
                    )

            run_stage(
                "validate",
                lambda: validate_playlist(
                    input_file,
                    timeout,
                    workers,
                    limit,
                    progress_every,
                    use_cache=use_cache,
                ),
            )
            run_stage("profiles", build_profiles)
            run_stage("dashboard", lambda: render_dashboard(build_stats()))
            dashboard_ran = True
            run_stage("archive", archive_outputs)
            print(f"finished_at={time.strftime('%Y-%m-%dT%H:%M:%S')}")
            notify_desktop(
                "IPTV — Validação concluída",
                "full-validation terminou com sucesso.",
                urgency="normal",
                icon="dialog-information",
            )
    except Exception:
        notify_desktop(
            "IPTV — Erro na validação",
            "full-validation falhou. Verifique o log.",
            urgency="critical",
            icon="dialog-error",
        )
        if not dashboard_ran:
            try:
                render_dashboard(build_stats())
                feedback(
                    "full-validation: latest.json atualizado com estado parcial apos falha",
                    level="warn",
                )
            except Exception as exc2:
                feedback(
                    f"full-validation: nao foi possivel atualizar latest.json: {exc2}",
                    level="error",
                )
        raise
    finally:
        with contextlib.suppress(OSError):
            pid_file.unlink(missing_ok=True)
            lock_dir.rmdir()

    return {
        "log_file": str(log_file),
        "input": str(input_file),
        "workers": workers,
        "timeout": timeout,
        "limit": limit,
        "use_cache": use_cache,
        "progress_every": progress_every,
        "pre_normalize": pre_normalize,
    }


def run_update(**kwargs: Any) -> None:
    t0 = time.monotonic()

    def stage(name: str) -> None:
        feedback(f"update: ── {name} ──")

    stage("fetch")
    fetch_result = fetch_sources(
        int(kwargs.get("timeout", 45)),
        int(kwargs.get("workers", 56)),
        int(kwargs.get("progress_every", 25)),
        int(kwargs.get("limit", 0)),
    )
    feedback(
        f"update: fetch concluído — ok={fetch_result['ok']} fail={fetch_result['fail']} "
        f"total={fetch_result['total']} ({time.monotonic() - t0:.1f}s)"
    )

    t1 = time.monotonic()
    stage("merge")
    merge_result = merge_playlists()
    feedback(
        f"update: merge concluído — {merge_result['entries']} entradas em {merge_result['files']} arquivos "
        f"({time.monotonic() - t1:.1f}s)"
    )

    t2 = time.monotonic()
    stage("normalize")
    normalize_result = normalize_playlist()
    feedback(
        f"update: normalize concluído — {normalize_result['entries_out']} entradas "
        f"(descartadas: {normalize_result['dropped']}) ({time.monotonic() - t2:.1f}s)"
    )

    t3 = time.monotonic()
    stage("profiles")
    profiles_result = build_profiles()
    feedback(
        f"update: profiles concluído — {profiles_result.get('count', 0)} perfis gerados "
        f"({time.monotonic() - t3:.1f}s)"
    )

    stage("dashboard")
    render_dashboard(build_stats())
    elapsed = time.monotonic() - t0
    feedback(f"update: concluído em {elapsed:.1f}s no total")
    notify_desktop(
        "IPTV — Update concluído",
        f"Pipeline update terminou em {elapsed:.0f}s.",
        urgency="low",
        icon="dialog-information",
    )


def _country_playlist_arguments(parser: argparse.ArgumentParser) -> None:
    # Espelha country_playlist.add_arguments sem importá-lo: ele carrega o
    # control_room_server, e montar o parser não pode pagar isso em todo comando.
    parser.add_argument("--pais", default="BR", help="código ISO do país (padrão: BR)")
    parser.add_argument(
        "--playlist", type=Path, default=None, help="padrão: snapshot ativo"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="padrão: playlists/current/brasil-completa.m3u (BR) ou pais-xx.m3u",
    )
    parser.add_argument(
        "--profiles", type=Path, default=None, help="padrão: config/profiles.json"
    )
    parser.add_argument(
        "--normalized",
        type=Path,
        default=None,
        help="playlist antes da validação, para o funil (padrão: current/)",
    )
    parser.add_argument(
        "--refresh-reference",
        action="store_true",
        help="renova antes o cache do catálogo de referência (faz rede)",
    )


def _cmd_channel_index(args: argparse.Namespace) -> dict[str, object]:
    # Import tardio pelo mesmo motivo de _cmd_country_playlist.
    import channel_index_build

    argv = ["--refresh-reference"] if args.refresh_reference else []
    code = channel_index_build.main(argv)
    if code:
        raise RuntimeError("índice de canais não foi montado")
    return {"ok": True}


def _cmd_funnel(args: argparse.Namespace) -> dict[str, object]:
    """Funil de URLs, canais e títulos de um run (AUD-19)."""
    import iptv_pipeline
    import run_funnel

    argv = [args.run_id, "--data-dir", str(iptv_pipeline.DATA_DIR)]
    if args.vod_db:
        argv += ["--vod-db", str(args.vod_db)]
    if args.stdout:
        argv.append("--stdout")
    if run_funnel.main(argv):
        raise RuntimeError(f"funil do run {args.run_id} não foi gerado")
    return {"ok": True}


def _cmd_country_playlist(args: argparse.Namespace) -> dict[str, object]:
    # Import tardio: country_playlist carrega o control_room_server, que importa
    # este módulo.
    import country_playlist

    stats = country_playlist.run(args)
    funnel = stats.get("funnel")
    if isinstance(funnel, dict):
        # O funil completo fica no relatório; o terminal mostra só os números.
        stats["funnel"] = {k: v for k, v in funnel.items() if not isinstance(v, list)}
    return stats


def _cmd_report_html(args: argparse.Namespace) -> dict[str, str]:
    date = args.date.strip() or today_str()
    report_dir = REPORTS_DIR / date
    validation_path = report_dir / "validation.json"
    if not validation_path.exists():
        raise FileNotFoundError(
            f"validation.json nao encontrado para {date}: {validation_path}"
        )
    import json as _json

    report_data = _json.loads(validation_path.read_text(encoding="utf-8"))
    out = render_validation_report_html(report_data, report_dir)
    if getattr(args, "open", False):
        import webbrowser

        webbrowser.open(out.as_uri())
    return {"report_html": str(out), "date": date}


def _cmd_quarantine_check(args: argparse.Namespace) -> dict[str, Any]:
    vod = getattr(args, "vod", False)
    if vod and getattr(args, "revive", False):
        raise ValueError("--revive só se aplica à lista linear")
    options = {}
    if vod:
        options = dict(
            vod=True,
            vod_min_total=args.vod_min_total,
            vod_min_success_pct=10.0
            if args.min_success_pct is None
            else args.min_success_pct,
        )
    if getattr(args, "revive", False):
        min_pct = args.min_success_pct if args.min_success_pct is not None else 25.0
        candidates = suggest_revival(
            min_success_pct=min_pct,
            sample_size=args.sample_size,
            max_viable_entries=args.max_viable_entries,
        )
        if not args.apply:
            return {
                "mode": "revive-dry-run",
                "candidates": len(candidates),
                "sources": candidates,
            }
        applied = apply_revival(candidates, date=args.date)
        return {"mode": "revive-apply", "reactivated": applied, "sources": candidates}
    if getattr(args, "trend", False):
        # F6: quarentena por tendência (série temporal), não pelo snapshot do dia.
        suggestions = suggest_quarantine_trend(runs=args.runs, **options)
    else:
        min_pct = args.min_success_pct if args.min_success_pct is not None else 5.0
        suggestions = suggest_quarantine(
            date=args.date,
            min_success_pct=min_pct,
            min_total=args.min_total,
            **options,
        )
    wanted = getattr(args, "source", None)
    if wanted:
        # F3: quarentena de fontes específicas (botão inline do bot).
        names = set(wanted)
        suggestions = [s for s in suggestions if s.get("name") in names]
    if not args.apply:
        return {
            "mode": "dry-run",
            "suggested": len(suggestions),
            "sources": suggestions,
        }
    applied = apply_quarantine(suggestions, date=args.date)
    return {"mode": "apply", "applied": applied, "sources": suggestions}


def _cmd_source_triage(args: argparse.Namespace) -> dict[str, Any] | str:
    """E3/R8: ranking sanitizado com decisão por fonte (sem URL nem token)."""
    report = run_source_triage(
        reports_dir=REPORTS_DIR,
        catalog_path=DATA_DIR / "catalog.db",
        sources_path=CONFIG_DIR / "sources.txt",
        report_date=args.date or today_str(),
        limit=args.limit,
        write=not args.no_write,
        discovered_urls={
            spec.name: spec.url
            for spec in load_discovered_specs(include_quarantined=True)
        },
        quarantine_path=DISCOVERED_QUARANTINE_PATH,
        apply_discovered=args.apply,
    )
    if args.summary:
        return format_summary(report, limit=args.limit)
    return {key: value for key, value in report.items() if key != "sources"}


def _cmd_source_policy(args: argparse.Namespace) -> dict[str, Any] | str:
    """PIPE-06: ordem, frequência e quarentena por custo, em modo sombra."""
    report = iptv_source_policy.run_source_policy(
        reports_dir=REPORTS_DIR,
        catalog_path=DATA_DIR / "catalog.db",
        report_date=args.date or today_str(),
        write=not args.no_write,
    )
    if args.summary:
        return iptv_source_policy.format_summary(report, limit=args.limit)
    return {
        key: value for key, value in report.items() if key not in {"sources", "hosts"}
    }


def _cmd_addons(args: argparse.Namespace) -> dict[str, Any]:
    """ADD-02: instala, lista e altera addons no registro do servidor."""
    if args.action == "check":
        return addon_check.check_addon(args.target or "")
    registry = AddonRegistry(DATA_DIR)
    try:
        if args.action == "add":
            return {"addon": registry.install(args.target or "")}
        if args.action == "remove":
            registry.remove(args.target or "")
            return {"removed": args.target}
        if args.action in {"enable", "disable"}:
            enabled = args.action == "enable"
            return {"addon": registry.update(args.target or "", enabled=enabled)}
        if args.action == "refresh":
            return {"addon": registry.refresh(args.target or "")}
    except AddonNotFound as exc:
        raise SystemExit(f"addon não instalado: {exc}") from exc
    except AddonContractError as exc:
        raise SystemExit(f"addon recusado: {exc}") from exc
    return {"addons": registry.public_list()}


def _cmd_device_token(args: argparse.Namespace) -> dict[str, Any]:
    """HUB-F5-ANDROID: emite, lista e revoga credenciais por aparelho."""
    if args.action == "create":
        device, token = device_tokens.create(
            DATA_DIR, args.label or "", args.scope or device_tokens.DEFAULT_SCOPES
        )
        # Única vez em que o segredo aparece; o arquivo guarda só o SHA-256.
        return {"device": device, "token": token}
    if args.action == "revoke":
        return {"id": args.id, "revoked": device_tokens.revoke(DATA_DIR, args.id or "")}
    return {"devices": device_tokens.list_devices(DATA_DIR)}


def _cmd_report_series(args: argparse.Namespace) -> dict[str, Any]:
    """E7: série diária lendo diretório quente e ``.tar.gz`` da retenção."""
    rows = report_series(
        REPORTS_DIR, args.name, days=args.days, end=args.end or today_str()
    )
    summary: list[dict[str, Any]] = []
    for row in rows:
        payload = row["payload"] if isinstance(row["payload"], dict) else {}
        summary.append(
            {
                "date": row["date"],
                "location": row["location"],
                "status": payload.get("status"),
                "run_id": payload.get("run_id"),
            }
        )
    return {
        "name": args.name,
        "days": args.days,
        "hot": sum(1 for row in rows if row["location"] == "hot"),
        "archive": sum(1 for row in rows if row["location"] == "archive"),
        "missing": [row["date"] for row in rows if row["location"] == "missing"],
        "rows": summary,
    }


def _cmd_source_reliability(args: argparse.Namespace) -> dict[str, Any]:
    sources = source_reliability(runs=args.runs, min_total=args.min_total)
    return {"runs": args.runs, "sources": sources, "count": len(sources)}


def _cmd_hosts_block(args: argparse.Namespace) -> dict[str, Any]:
    host = getattr(args, "host", None)
    if host:
        # F3: bloqueio de um host específico (botão inline do bot).
        suggestions = [{"host": host}]
        if not args.apply:
            return {"mode": "dry-run", "suggested": 1, "hosts": suggestions}
        applied = apply_blocked_hosts(suggestions)
        return {"mode": "apply", "applied": applied, "hosts": suggestions}
    if getattr(args, "collapse", False):
        # F2: hosts que colapsaram (não zeraram) em runs consecutivos; TTL para
        # reavaliação automática.
        suggestions = suggest_collapsed_hosts(
            runs=args.runs, floor=args.floor, drop_pct=args.drop_pct
        )
        if getattr(args, "with_dead", False):
            # Painéis que nunca responderam (0 ok na janela) não "colapsam": sem
            # pico não há queda. Na full a4d99766 (2026-09-29) onze hosts assim
            # somaram ~28 mil URLs e ~25 min de preflight em rodadas de
            # reenfileiramento por circuito. Entram com o mesmo TTL.
            seen = {str(row.get("host")) for row in suggestions}
            suggestions += [
                row
                for row in suggest_blocked_hosts(
                    runs=args.runs, min_streams=args.min_streams
                )
                if str(row.get("host")) not in seen
            ]
        if not args.apply:
            return {
                "mode": "dry-run",
                "suggested": len(suggestions),
                "hosts": suggestions,
            }
        applied = apply_blocked_hosts(suggestions, ttl_days=args.ttl_days)
        return {"mode": "apply", "applied": applied, "hosts": suggestions}
    suggestions = suggest_blocked_hosts(runs=args.runs, min_streams=args.min_streams)
    if not args.apply:
        return {"mode": "dry-run", "suggested": len(suggestions), "hosts": suggestions}
    applied = apply_blocked_hosts(suggestions)
    return {"mode": "apply", "applied": applied, "hosts": suggestions}


def _cmd_vault(args: argparse.Namespace) -> dict[str, Any]:
    if args.action == "retest":
        woken = stream_vault_wake(
            host=args.host or "", source=args.source or "", everything=args.all
        )
        return {"action": "retest", "woken": woken}
    if args.action == "seed":
        return {"action": "seed", **stream_vault_seed(args.runs, force=args.force)}
    if args.action == "unretire":
        if not args.source:
            raise ValueError("vault unretire exige --source")
        return {"action": "unretire", **stream_vault_unretire(args.source)}
    return {"action": "stats", **stream_vault_report()}


def _cmd_dashboard_compare(args: argparse.Namespace) -> dict[str, Any]:
    result = compare_dashboard_snapshots(args.left or None, args.right or None)
    if getattr(args, "open", False):
        open_url(Path(result["compare_path"]).as_uri())
    return result


def _cloud_sync_candidate_files() -> list[Path]:
    config_dir = ROOT / "config"
    candidates: list[Path] = []
    if config_dir.exists():
        candidates.extend(p for p in sorted(config_dir.rglob("*")) if p.is_file())
    for rel in (
        "master.m3u",
        "normalized.m3u",
        "functional.m3u",
        "qos_best.m3u",
    ):
        candidates.append(CURRENT_DIR / rel)
    profiles_dir = CURRENT_DIR / "profiles"
    if profiles_dir.exists():
        candidates.extend(p for p in sorted(profiles_dir.rglob("*.m3u")) if p.is_file())
    for rel in ("latest.json", "index.html", "styles.css", "app.js"):
        candidates.append(DASHBOARD_DIR / rel)
    seen: set[Path] = set()
    files: list[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if path.exists() and path.is_file() and resolved not in seen:
            seen.add(resolved)
            files.append(path)
    return files


def create_cloud_sync_bundle(target_dir: Path | str | None = None) -> dict[str, Any]:
    """Cria bundle ZIP portátil para sincronizar config + saídas atuais."""
    target = (
        Path(target_dir).expanduser()
        if target_dir is not None
        else ROOT / "data" / "sync"
    )
    target.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    bundle = target / f"iptv-cloud-sync-{timestamp}.zip"
    files = _cloud_sync_candidate_files()
    manifest_files: dict[str, dict[str, object]] = {}

    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            rel = path.resolve().relative_to(ROOT.resolve()).as_posix()
            data = path.read_bytes()
            zf.writestr(rel, data)
            manifest_files[rel] = {
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        manifest = {
            "schema": "iptv-cloud-sync/v1",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "workspace": str(ROOT),
            "files": manifest_files,
        }
        zf.writestr(
            "sync-manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )

    return {"bundle": str(bundle), "files": len(files), "bytes": bundle.stat().st_size}


def _validate_cloud_sync_member(name: str) -> Path:
    rel = Path(name)
    if name.startswith("/") or ".." in rel.parts:
        raise ValueError(f"caminho inseguro no bundle: {name}")
    allowed_prefixes = ("config/", "playlists/current/", "data/dashboard/")
    if name == "sync-manifest.json":
        return rel
    if not any(name.startswith(prefix) for prefix in allowed_prefixes):
        raise ValueError(f"caminho não permitido no bundle: {name}")
    return rel


def import_cloud_sync_bundle(
    bundle_path: Path | str, *, dry_run: bool = False
) -> dict[str, Any]:
    """Importa bundle de sync com proteção contra Zip Slip e escopo restrito."""
    bundle = Path(bundle_path).expanduser()
    imported: list[str] = []
    with zipfile.ZipFile(bundle) as zf:
        for info in zf.infolist():
            rel = _validate_cloud_sync_member(info.filename)
            if info.is_dir() or rel.as_posix() == "sync-manifest.json":
                continue
            target = ROOT / rel
            imported.append(rel.as_posix())
            if dry_run:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info.filename))
    return {"bundle": str(bundle), "imported": imported, "dry_run": dry_run}


def push_cloud_sync_bundle(
    remote: str, bundle_path: Path | str, *, dry_run: bool = False
) -> dict[str, Any]:
    """Envia bundle para remoto rclone/S3 compatível."""
    bundle = Path(bundle_path).expanduser()
    cmd = ["rclone", "copy", str(bundle), remote]
    if dry_run:
        cmd.append("--dry-run")
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            proc.stderr.strip() or proc.stdout.strip() or "rclone copy falhou"
        )
    return {
        "remote": remote,
        "bundle": str(bundle),
        "dry_run": dry_run,
        "stdout": proc.stdout.strip(),
    }


def _cmd_cloud_sync_push(args: argparse.Namespace) -> dict[str, Any]:
    bundle = (
        Path(args.bundle).expanduser()
        if args.bundle
        else Path(create_cloud_sync_bundle()["bundle"])
    )
    return push_cloud_sync_bundle(args.remote, bundle, dry_run=args.dry_run)


def _run_omdb_refresh(args: argparse.Namespace) -> object:
    summary = omdb_refresh_from_env(VOD_METADATA_CACHE, limit=args.limit, log=feedback)
    return summary if summary is not None else {"skipped": "sem OMDB_API_KEY"}


def _run_vod_recheck(args: argparse.Namespace) -> object:
    playlists = ROOT / "playlists"
    database, manifest = _verified_snapshot(playlists / "vod-current.json")
    if database is None:
        raise RuntimeError(
            "nenhuma geração VOD publicada; rode `streamworks vod` antes"
        )

    def probe(targets: list[tuple[str, dict[str, str]]]) -> dict[str, bool]:
        # A API responde por URL sem credencial; a primeira de cada uma decide.
        clean: dict[str, tuple[str, str | None, dict[str, str]]] = {}
        for url, headers in targets:
            address, auth = extract_auth(url)
            clean.setdefault(address, (url, auth, headers))
        answers, _ = run_http_validation_batch(
            urls=[(key, auth, headers) for key, (_, auth, headers) in clean.items()],
            timeout_seconds=args.timeout,
            user_agent=USER_AGENT,
            max_connections=args.workers,
            max_per_host=args.max_per_host,
            retries=1,
        )
        return {
            clean[key][0]: outcome.ok
            for key, outcome in answers.items()
            if key in clean
            # Host pulado ou que pediu calma não prova que o filme morreu.
            and outcome.failure
            not in (FailureKind.SKIPPED_HOST, FailureKind.RATE_LIMITED)
        }

    summary = vod_recheck.recheck(
        database=database,
        metadata_db=VOD_METADATA_CACHE,
        run_id=str(manifest.get("run_id") or ""),
        dead_path=playlists / vod_recheck.DEAD_FILE,
        reports_dir=DATA_DIR / "vod-recheck",
        probe=probe,
        max_sources=MAX_SOURCES,
        titles=args.titles,
    )
    feedback("vod-recheck: " + json.dumps(summary, ensure_ascii=False))
    return summary


def _run_vod_enrich(args: argparse.Namespace) -> object:
    playlists = ROOT / "playlists"
    database, _ = _verified_snapshot(playlists / "vod-current.json")
    database = database or playlists / "current" / "vod.db"
    if not database.is_file():
        raise RuntimeError("catálogo VOD ausente; rode `streamworks vod` antes")
    # O job avulso da fila não passa pelo export dos wrappers. Dentro de
    # um run, mantenha a credencial congelada no início, mesmo se revogada.
    key = "TMDB_API_TOKEN"
    previous = os.environ.get(key)
    override = None
    if "STREAMWORKS_SETTINGS_VERSION" not in os.environ:
        override = secret_store.overrides(ROOT / "config").get(key)
    if override:
        os.environ[key] = override
    try:
        summary = enrich_from_env(
            database,
            VOD_METADATA_CACHE,
            state_path=VOD_ENRICH_STATE,
            kinds=("movie", "series") if args.kind == "all" else (args.kind,),
            budget=args.budget,
            workers=args.workers,
            refresh=args.refresh,
            log=feedback,
        )
    finally:
        if override:
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous
    if summary is None:
        raise RuntimeError(
            "defina TMDB_API_TOKEN (API Read Access Token em "
            "themoviedb.org/settings/api); OMDB_API_KEY é opcional"
        )
    return summary


def _run_validate_ops(args: argparse.Namespace) -> object:
    workers, timeout = args.workers, args.timeout
    if args.preset:
        preset = VALIDATION_PRESETS[args.preset]
        workers, timeout = preset["workers"], preset["timeout"]
        feedback(f"preset={args.preset} workers={workers} timeout={timeout}s")
    if is_socks_proxy_configured():
        hint = "preset=tor em uso" if args.preset == "tor" else "use --preset tor"
        probe = (
            "probe ffmpeg ATIVO (IPTV_ACTIVE_PROBE=1) — vaza IP real"
            if DEFAULT_ACTIVE_PROBE
            else "probe ffmpeg desligado (anti-vazamento); validacao via preflight curl"
        )
        feedback(
            f"proxy SOCKS/Tor ativo: preflight="
            f"{DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE}s, "
            f"latencia alta esperada ({hint}); {probe}",
            level="warn",
        )
    return validate_playlist(
        Path(args.input).expanduser() if args.input else None,
        timeout,
        workers,
        args.limit,
        args.progress_every,
        use_cache=not args.no_cache,
    )


def _run_full_validation_cmd(args: argparse.Namespace) -> object:
    return run_full_validation(
        workers=args.workers,
        timeout=args.timeout,
        input_file=Path(args.input).expanduser(),
        progress_every=args.progress_every,
        limit=args.limit,
        use_cache=not args.no_cache,
        preset=args.preset or None,
        lock_dir=Path(args.lock_dir).expanduser() if args.lock_dir else None,
        pre_normalize=args.pre_normalize,
    )


def diagnostics_report(
    *,
    days: int = 1,
    output_format: str = "text",
    slo_path: Path | None = None,
    events_path: Path | None = None,
    save: Path | None = None,
    strict: bool = False,
) -> object:
    """Monta o diagnóstico ponta a ponta e localiza o estágio da falha.

    Com ``strict`` o comando sai com código 2 quando algum SLO é violado, que é
    o gancho usado pelo canário de release para pausar a publicação.
    """
    report = iptv_diagnostics.build_report(
        days=days,
        events_path=events_path,
        slo_path=slo_path,
    )
    if save is not None:
        save.parent.mkdir(parents=True, exist_ok=True)
        save.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if strict and not report.get("healthy"):
        if output_format == "json":
            print_json(report)
        else:
            print(iptv_diagnostics.format_text(report))
        raise SystemExit(2)
    if output_format == "json":
        return report
    return iptv_diagnostics.format_text(report)


def release_canary(
    *,
    stages_min: list[int],
    min_events: int = 20,
    auto_rollback: bool = False,
    slo_path: Path | None = None,
    events_path: Path | None = None,
    save: Path | None = None,
    sleeper: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> dict[str, object]:
    """Observa a geração recém-publicada em janelas crescentes.

    Web, Electron e Android não têm rollout por porcentagem: cada cliente
    sincroniza quando abre. A exposição, então, cresce com o tempo, e é o tempo
    que este comando escalona — 5, 15, 30 minutos, por exemplo. A cada parada o
    diagnóstico é remontado desde o início do canário; um SLO violado
    interrompe a promoção na hora, em vez de esperar a reclamação do usuário.

    Um canário sem tráfego não é canário: abaixo de ``min_events`` no estágio a
    promoção é recusada, porque SLO sem amostra nunca reprova. Com
    ``auto_rollback`` o ponteiro volta para o snapshot anterior íntegro antes de
    o comando sair com código 2.
    """
    if not stages_min:
        raise ValueError("informe ao menos um estágio de observação")
    started = clock()
    stages: list[dict[str, object]] = []
    elapsed = 0
    for index, minutes in enumerate(sorted(stages_min), start=1):
        wait = max(minutes - elapsed, 0)
        if wait:
            sleeper(wait * 60)
            elapsed = minutes
        report = iptv_diagnostics.build_report(
            since=started, events_path=events_path, slo_path=slo_path
        )
        window = report.get("window")
        seen = int(window.get("events", 0)) if isinstance(window, dict) else 0
        healthy = bool(report.get("healthy"))
        enough = seen >= min_events
        stage = {
            "stage": index,
            "minutes": minutes,
            "events": seen,
            "healthy": healthy,
            "enough_traffic": enough,
            "finding": report.get("summary", ""),
        }
        stages.append(stage)
        if healthy and enough:
            feedback(
                f"canário {index}/{len(stages_min)} ok em {minutes} min ({seen} eventos)"
            )
            continue
        reason = "slo_violado" if not healthy else "trafego_insuficiente"
        result: dict[str, object] = {
            "status": "paused",
            "reason": reason,
            "started_at": started.isoformat(timespec="seconds"),
            "stages": stages,
            "report": report,
        }
        if auto_rollback:
            result["rollback"] = snapshot_rollback(apply=True)
        if save is not None:
            save.parent.mkdir(parents=True, exist_ok=True)
            save.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        print(iptv_diagnostics.format_text(report))
        feedback(f"canário pausado no estágio {index}: {reason}")
        raise SystemExit(2)
    result = {
        "status": "promoted",
        "reason": "",
        "started_at": started.isoformat(timespec="seconds"),
        "stages": stages,
    }
    if save is not None:
        save.parent.mkdir(parents=True, exist_ok=True)
        save.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    feedback(f"canário promovido após {len(stages)} estágios")
    return result


_HAS_RICH_ARGPARSE = _HelpFormatter is not argparse.HelpFormatter


def build_parser() -> argparse.ArgumentParser:
    desc = (
        "[bold]Streamworks helpers[/bold] — pipeline de playlists M3U"
        if _HAS_RICH_ARGPARSE
        else "Streamworks helpers — pipeline de playlists M3U"
    )
    parser = argparse.ArgumentParser(
        description=desc,
        formatter_class=_HelpFormatter,
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    configure_sources_parser(sub.add_parser("sources", help="relatórios de fontes"))
    preset_names = "|".join(VALIDATION_PRESETS)
    preset_help = (
        f"aplica preset de workers/timeout ({preset_names}); "
        "sobrescreve --workers e --timeout se especificado"
    )

    p = sub.add_parser("play", help="abre uma URL em mpv, vlc ou ffplay")
    p.add_argument("url")
    p.add_argument("player", nargs="?", default="mpv")
    p.add_argument("title", nargs="?", default="Canal")
    p.set_defaults(func=lambda args: launch_player(args.url, args.player, args.title))

    p = sub.add_parser(
        "kodi-addon", help="configura o addon Kodi para a playlist atual"
    )
    p.add_argument("--list", dest="list_path", default=str(DEFAULT_KODI_LIST))
    p.add_argument(
        "--url",
        dest="playlist_url",
        default="",
        help="usa playlist remota HTTP/SMB/NFS/UPnP no Kodi em vez de arquivo local",
    )
    p.add_argument(
        "--remote",
        action="store_true",
        help="configura o Kodi para consumir a playlist via Streamworks HTTP",
    )
    p.add_argument("--control-room-url", default=CONTROL_ROOM_URL)
    p.add_argument("--epg", dest="epg_url", default="")
    p.set_defaults(
        func=lambda args: setup_kodi_addon(
            Path(args.list_path).expanduser(),
            args.epg_url or None,
            playlist_url=args.playlist_url or None,
            prefer_remote=args.remote,
            control_room_url=args.control_room_url,
        )
    )

    p = sub.add_parser(
        "kodi-install-addon",
        help="instala pvr.iptvsimple compilado no perfil local do Kodi",
    )
    p.add_argument(
        "--source",
        default=str(KODI_BUILD_ROOT / "pvr.iptvsimple"),
        help="diretorio compilado contendo addon.xml e pvr.iptvsimple.so",
    )
    p.add_argument("--list", dest="list_path", default=str(DEFAULT_KODI_LIST))
    p.add_argument(
        "--url",
        dest="playlist_url",
        default="",
        help="usa playlist remota HTTP/SMB/NFS/UPnP no Kodi em vez de arquivo local",
    )
    p.add_argument(
        "--remote",
        action="store_true",
        help="configura o Kodi para consumir a playlist via Streamworks HTTP",
    )
    p.add_argument("--control-room-url", default=CONTROL_ROOM_URL)
    p.add_argument("--epg", dest="epg_url", default="")
    p.set_defaults(
        func=lambda args: install_kodi_iptv_simple(
            Path(args.source),
            Path(args.list_path).expanduser(),
            args.epg_url or None,
            playlist_url=args.playlist_url or None,
            prefer_remote=args.remote,
            control_room_url=args.control_room_url,
        )
    )

    p = sub.add_parser(
        "kodi-install-inputstreams",
        help="instala dependencias inputstream compiladas no perfil local do Kodi",
    )
    p.add_argument(
        "--source-root",
        default=str(KODI_BUILD_ROOT),
        help="diretorio contendo inputstream.ffmpegdirect, inputstream.adaptive e inputstream.rtmp",
    )
    p.set_defaults(func=lambda args: install_kodi_inputstreams(Path(args.source_root)))

    p = sub.add_parser("kodi-setup", help="configura o Kodi e tenta iniciá-lo")
    p.add_argument("--list", dest="list_path", default=str(DEFAULT_KODI_LIST))
    p.add_argument(
        "--url",
        dest="playlist_url",
        default="",
        help="usa playlist remota HTTP/SMB/NFS/UPnP no Kodi em vez de arquivo local",
    )
    p.add_argument(
        "--remote",
        action="store_true",
        help="configura o Kodi para consumir a playlist via Streamworks HTTP",
    )
    p.add_argument("--control-room-url", default=CONTROL_ROOM_URL)
    p.add_argument("--epg", dest="epg_url", default="")
    p.set_defaults(
        func=lambda args: launch_kodi(
            Path(args.list_path).expanduser(),
            args.epg_url or None,
            playlist_url=args.playlist_url or None,
            prefer_remote=args.remote,
            control_room_url=args.control_room_url,
        )
    )

    p = sub.add_parser(
        "kodi-status", help="diagnostica instalacao/configuracao do Kodi IPTV Simple"
    )
    p.set_defaults(func=lambda args: kodi_status())

    p = sub.add_parser("control-room", help="inicia o servidor local do Streamworks")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8472)
    p.add_argument("--no-open", action="store_true")
    p.set_defaults(
        func=lambda args: open_control_room(args.host, args.port, not args.no_open)
    )

    p = sub.add_parser("dashboard", help="gera o dashboard local")
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=lambda args: build_dashboard(args.open))

    p = sub.add_parser("report-html", help="gera relatório HTML da última validação")
    p.add_argument("--date", default="", help="data YYYY-MM-DD (padrão: hoje)")
    p.add_argument("--open", action="store_true", help="abre no browser após gerar")
    p.set_defaults(func=lambda args: _cmd_report_html(args))

    p = sub.add_parser("compare", help="compara dois relatórios de validação")
    p.add_argument("--date-a", required=True, metavar="YYYY-MM-DD")
    p.add_argument("--date-b", required=True, metavar="YYYY-MM-DD")
    p.set_defaults(func=lambda args: compare_validations(args.date_a, args.date_b))

    p = sub.add_parser(
        "quarantine-check",
        help="sugere (ou aplica) quarentena de fontes com taxa de sucesso muito baixa",
    )
    p.add_argument(
        "--vod",
        action="store_true",
        help="usa só testes frescos de VOD (limiar de 10%%)",
    )
    p.add_argument("--vod-min-total", type=int, default=8)
    p.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="padrao: hoje")
    p.add_argument(
        "--min-success-pct",
        type=float,
        default=None,
        help="limiar de sucesso (padrao: 5%% em quarentena, 25%% em --revive)",
    )
    p.add_argument("--min-total", type=int, default=20)
    p.add_argument(
        "--trend",
        action="store_true",
        help="F6: usa a série temporal de catalog.db (fontes sangrando ao longo dos runs) em vez do snapshot de hoje",
    )
    p.add_argument(
        "--runs",
        type=int,
        default=10,
        help="F6: janela de runs completos para a análise de tendência (padrão: 10)",
    )
    p.add_argument(
        "--source",
        action="append",
        metavar="NOME",
        help="F3: restringe a quarentena a estas fontes (repetível; botão do bot)",
    )
    p.add_argument(
        "--revive",
        action="store_true",
        help="modo inverso: re-sonda fontes em quarentena e sugere/reativa as que voltaram",
    )
    p.add_argument(
        "--sample-size",
        type=int,
        default=12,
        help="quantos streams amostrar por fonte no --revive (padrao: 12)",
    )
    p.add_argument(
        "--max-viable-entries",
        type=int,
        default=50000,
        help="no --revive, fontes acima deste nº de entradas seguem inviáveis (0 = sem limite)",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="aplica em config/sources.txt: comenta (quarentena) ou descomenta (--revive)",
    )
    p.set_defaults(func=_cmd_quarantine_check)

    p = sub.add_parser(
        "source-reliability",
        help="F6: série temporal de uptime%%/volatilidade por fonte (catalog.db)",
    )
    p.add_argument("--runs", type=int, default=10, help="janela de runs (padrão: 10)")
    p.add_argument(
        "--min-total",
        type=int,
        default=20,
        help="ignora runs em que a fonte teve menos variantes que isto (padrão: 20)",
    )
    p.set_defaults(func=_cmd_source_reliability)

    p = sub.add_parser(
        "addons",
        help="ADD-02: addons instalados por URL (protocolo do Stremio)",
    )
    p.add_argument(
        "action",
        choices=["list", "add", "remove", "enable", "disable", "refresh", "check"],
    )
    p.add_argument("target", nargs="?", help="URL do addon (add, check) ou id (demais)")
    p.set_defaults(func=_cmd_addons)

    p = sub.add_parser(
        "device-token",
        help="HUB-F5-ANDROID: credencial por aparelho (catálogo e preferências)",
    )
    p.add_argument("action", choices=["create", "list", "revoke"])
    p.add_argument("--label", help="nome do aparelho (create)")
    p.add_argument(
        "--scope",
        action="append",
        choices=sorted(device_tokens.SCOPES),
        help="escopo; repita para vários (padrão: catalog e preferences)",
    )
    p.add_argument("--id", help="id do aparelho (revoke)")
    p.set_defaults(func=_cmd_device_token)

    p = sub.add_parser(
        "report-series",
        help="E7: série diária de um relatório (quente ou .tar.gz), com lacunas",
    )
    p.add_argument("--name", default="daily.json", help="arquivo (padrão: daily.json)")
    p.add_argument("--days", type=int, default=10, help="dias (padrão: 10)")
    p.add_argument("--end", default=None, help="último dia (padrão: hoje)")
    p.set_defaults(func=_cmd_report_series)

    p = sub.add_parser(
        "source-triage",
        help="E3/R8: decisão por fonte (manter/corrigir/quarentenar/revisar), sem URL",
    )
    p.add_argument("--date", default=None, help="data do relatório (padrão: hoje)")
    p.add_argument(
        "--limit", type=int, default=10, help="piores fontes listadas (padrão: 10)"
    )
    p.add_argument(
        "--no-write",
        action="store_true",
        help="não grava data/reports/<data>/source_triage.json",
    )
    p.add_argument("--summary", action="store_true", help="imprime o resumo de texto")
    p.add_argument(
        "--apply",
        action="store_true",
        help="aplica a quarentena por TTL às descobertas com decisão quarantine",
    )
    p.set_defaults(func=_cmd_source_triage)

    p = sub.add_parser(
        "source-policy",
        help="PIPE-06: ordem, frequência e quarentena por custo (modo sombra)",
    )
    p.add_argument("--date", default=None, help="data do relatório (padrão: hoje)")
    p.add_argument(
        "--limit", type=int, default=10, help="fontes listadas no resumo (padrão: 10)"
    )
    p.add_argument(
        "--no-write",
        action="store_true",
        help="não grava data/reports/<data>/source_policy.json",
    )
    p.add_argument("--summary", action="store_true", help="imprime o resumo de texto")
    p.set_defaults(func=_cmd_source_policy)

    p = sub.add_parser("daily", help="executa o fluxo diário completo")
    p.add_argument(
        "--preset",
        choices=list(VALIDATION_PRESETS),
        default=None,
        help="aplica preset de validação à etapa validate",
    )
    p.add_argument(
        "--no-discover",
        action="store_true",
        help="pula descoberta; útil em execuções intradiárias do droplet",
    )
    p.set_defaults(
        func=lambda args: daily_cli_summary(
            daily_refresh(
                validation_preset=args.preset,
                include_discovery=not args.no_discover,
            )
        )
    )

    p = sub.add_parser(
        "publish-held",
        help="publica um run segurado pela trava de queda do daily (AUD-52)",
    )
    p.add_argument("--run-id", required=True, help="run segurado a publicar")
    p.add_argument(
        "--no-post-publish",
        action="store_true",
        help="não roda tools/ci/post_publish.sh (índice e playlist por país)",
    )
    p.set_defaults(
        func=lambda args: publish_held(
            args.run_id, post_publish=not args.no_post_publish
        )
    )

    p = sub.add_parser(
        "catalog-stats", help="mostra estatísticas seguras do catálogo SQLite"
    )
    p.set_defaults(func=lambda args: catalog_stats())

    p = sub.add_parser("catalog-verify", help="verifica catálogo e snapshot atual")
    p.add_argument(
        "--deep",
        action="store_true",
        help="executa integrity_check completo (uso semanal, pode levar horas)",
    )
    p.set_defaults(func=lambda args: catalog_verify(deep=args.deep))

    p = sub.add_parser("catalog-compact", help="compacta catálogo; requer --apply")
    p.add_argument(
        "--apply", action="store_true", help="executa VACUUM; sem a flag apenas simula"
    )
    p.set_defaults(func=lambda args: catalog_compact(dry_run=not args.apply))

    p = sub.add_parser(
        "catalog-prune",
        help="D2: remove fatos de runs fora da janela; requer --apply",
    )
    p.add_argument(
        "--keep-runs",
        type=int,
        default=10,
        help="runs preservados (padrão: 10, a janela que source-reliability lê)",
    )
    p.add_argument(
        "--history-runs",
        type=int,
        default=60,
        help="runs preservados em validações/fetches (padrão: 60)",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="executa a remoção; sem a flag apenas conta",
    )
    p.set_defaults(
        func=lambda args: catalog_prune(
            keep_runs=args.keep_runs,
            history_runs=args.history_runs,
            dry_run=not args.apply,
        )
    )

    p = sub.add_parser("runs", help="lista execuções recentes do catálogo")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=lambda args: runs_list(args.limit))

    p = sub.add_parser(
        "catalog-cutover-status", help="mostra evidência de promoção do catálogo"
    )
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(func=lambda args: catalog_cutover_status(args.required_runs))

    p = sub.add_parser(
        "catalog-export", help="gera M3U candidato do catálogo sem promover"
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_export_candidate(args.run_id))

    p = sub.add_parser(
        "catalog-backfill-structure",
        help="completa detalhes v3 a partir de raw local do run",
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_backfill_structure(args.run_id))

    p = sub.add_parser(
        "catalog-backfill-legacy-structure",
        help="recupera metadados estruturais de snapshot pré-v3",
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_backfill_legacy_structure(args.run_id))

    p = sub.add_parser(
        "catalog-compare", help="compara candidato e snapshot sem promover"
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_compare_candidate(args.run_id))

    p = sub.add_parser(
        "catalog-promote", help="promove candidato aprovado por ponteiro atômico"
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(
        func=lambda args: catalog_promote(args.run_id, required_runs=args.required_runs)
    )

    p = sub.add_parser(
        "catalog-activate", help="ativa candidato promovido mantendo rollback legado"
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(
        func=lambda args: catalog_activate(
            args.run_id, required_runs=args.required_runs
        )
    )

    p = sub.add_parser(
        "catalog-active-status", help="verifica ponteiro e evidências do modo active"
    )
    p.set_defaults(func=lambda args: catalog_active_status())

    p = sub.add_parser(
        "catalog-rollback", help="restaura atomicamente o ponteiro active anterior"
    )
    p.set_defaults(func=lambda args: catalog_rollback())

    p = sub.add_parser(
        "catalog-advance",
        help="avança o ponteiro active para um run publicado (export+compare+promote+activate)",
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(
        func=lambda args: catalog_cutover_advance(
            args.run_id, required_runs=args.required_runs
        )
    )

    p = sub.add_parser("logos", help="escaneia logos declaradas e gera relatório")
    p.add_argument(
        "--input", default="", help="playlist de entrada (padrão: normalized.m3u)"
    )
    p.set_defaults(
        func=lambda args: scan_logos(
            Path(args.input).expanduser() if args.input else None
        )
    )

    p = sub.add_parser("update", help="fetch -> merge -> normalize -> profiles")
    p.add_argument("--workers", type=int, default=56)
    p.add_argument("--timeout", type=int, default=45)
    p.add_argument("--progress-every", type=int, default=25)
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(
        func=lambda args: run_update(
            workers=args.workers,
            timeout=args.timeout,
            progress_every=args.progress_every,
            limit=args.limit,
        )
    )

    p = sub.add_parser("fetch", help="baixa fontes diretas e descobertas")
    p.add_argument("--timeout", type=int, default=45)
    p.add_argument("--workers", type=int, default=56)
    p.add_argument("--progress-every", type=int, default=25)
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(
        func=lambda args: fetch_sources(
            args.timeout, args.workers, args.progress_every, args.limit
        )
    )

    p = sub.add_parser("merge", help="une as listas brutas em um master")
    p.add_argument("--input-dir", default="")
    p.set_defaults(
        func=lambda args: (
            merge_playlists(Path(args.input_dir).expanduser())
            if args.input_dir
            else merge_playlists()
        )
    )

    p = sub.add_parser("normalize", help="filtra, deduplica e enriquece o master")
    p.add_argument("--input", default="")
    p.add_argument(
        "--vod-only",
        action="store_true",
        help="normaliza só o VOD separado no merge (vod-merged.m3u)",
    )
    p.set_defaults(
        func=lambda args: normalize_playlist(
            *([Path(args.input).expanduser()] if args.input else []),
            **({"scope": "vod"} if args.vod_only else {}),
        )
    )

    p = sub.add_parser("validate", help="valida streams e gera a playlist funcional")
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=15)
    p.add_argument("--workers", type=int, default=56)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--progress-every", type=int, default=50)
    p.add_argument(
        "--no-cache", action="store_true", help="ignora e descarta o cache de validacao"
    )
    p.add_argument(
        "--preset",
        choices=list(VALIDATION_PRESETS),
        default=None,
        help=preset_help,
    )

    p.set_defaults(func=_run_validate_ops)

    p = sub.add_parser(
        "vod", help="valida filmes e séries sem bloquear o pipeline de canais"
    )
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=12)
    p.add_argument("--workers", type=int, default=64)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--progress-every", type=int, default=1_000)
    p.add_argument("--no-cache", action="store_true")
    p.add_argument(
        "--active-probe",
        action="store_true",
        help="confirma cada VOD com FFmpeg (muito mais lento)",
    )
    p.set_defaults(
        func=lambda args: validate_vod_playlist(
            Path(args.input).expanduser() if args.input else None,
            timeout=args.timeout,
            workers=args.workers,
            limit=args.limit,
            progress_every=args.progress_every,
            use_cache=not args.no_cache,
            active_probe=args.active_probe,
        )
    )

    p = sub.add_parser(
        "vod-enrich", help="busca capas e ficha técnica no TMDB para o Cinema"
    )
    p.add_argument(
        "--budget",
        type=int,
        default=3000,
        help="títulos novos por execução (0 = todos)",
    )
    p.add_argument("--kind", choices=("movie", "series", "all"), default="all")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--refresh", action="store_true", help="ignora o cache fresco")
    p.set_defaults(func=_run_vod_enrich)

    p = sub.add_parser(
        "vod-omdb-refresh",
        help="AUD-25: busca só a nota do OMDb das fichas pendentes, sem o TMDB",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=900,
        help="fichas por execução, abaixo da cota grátis de 1.000/dia",
    )
    p.set_defaults(func=_run_omdb_refresh)

    p = sub.add_parser(
        "vod-recheck",
        help="AUD-29: testa todo dia os filmes mais procurados e esconde os mortos",
    )
    p.add_argument(
        "--titles", type=int, default=1000, help="filmes mais votados no TMDB"
    )
    p.add_argument("--timeout", type=int, default=12)
    p.add_argument("--workers", type=int, default=64)
    p.add_argument("--max-per-host", type=int, default=8)
    p.set_defaults(func=_run_vod_recheck)

    p = sub.add_parser("epgs", help="valida todas as fontes XMLTV/EPG")
    p.add_argument("--timeout", type=int, default=DEFAULT_EPG_TIMEOUT)
    p.add_argument("--workers", type=int, default=DEFAULT_EPG_WORKERS)
    p.add_argument("--max-bytes", type=int, default=DEFAULT_EPG_MAX_BYTES)
    p.set_defaults(
        func=lambda args: validate_epg_sources(
            timeout=args.timeout,
            workers=args.workers,
            max_bytes=args.max_bytes,
        )
    )

    p = sub.add_parser("cache-stats", help="mostra estatísticas do cache de validacao")
    p.set_defaults(func=lambda args: print_json(ValidationCache().stats()))

    p = sub.add_parser(
        "cache-purge", help="remove entradas expiradas do cache de validacao"
    )
    p.set_defaults(
        func=lambda args: print_json({"removed": ValidationCache().purge_expired()})
    )

    p = sub.add_parser("profiles", help="gera playlists personalizadas")
    p.set_defaults(func=lambda args: build_profiles())

    p = sub.add_parser(
        "channel-index",
        help="monta o índice único de canais (todas as URLs, com filtros)",
    )
    p.add_argument("--refresh-reference", action="store_true")
    p.set_defaults(func=_cmd_channel_index)

    p = sub.add_parser(
        "funnel", help="funil de URLs, canais e títulos de um run (AUD-19)"
    )
    p.add_argument("run_id")
    p.add_argument("--vod-db", type=Path, default=None)
    p.add_argument("--stdout", action="store_true", help="só imprime, não grava")
    p.set_defaults(func=_cmd_funnel)

    for name, help_text in (
        ("playlist-pais", "gera a playlist completa de um país, organizada por seção"),
        ("playlist-brasil", "atalho de playlist-pais --pais BR"),
    ):
        p = sub.add_parser(name, help=help_text)
        _country_playlist_arguments(p)
        p.set_defaults(func=_cmd_country_playlist)

    p = sub.add_parser("stats", help="mostra estatísticas em JSON")
    p.set_defaults(func=lambda args: build_stats())

    p = sub.add_parser("archive", help="arquiva a saída atual")
    p.set_defaults(func=lambda args: archive_outputs())

    p = sub.add_parser(
        "cloud-sync-export", help="gera bundle ZIP de sync config + playlists atuais"
    )
    p.add_argument(
        "--output-dir", default="", help="diretório de saída (padrão: data/sync)"
    )
    p.set_defaults(
        func=lambda args: create_cloud_sync_bundle(
            Path(args.output_dir).expanduser() if args.output_dir else None
        )
    )

    p = sub.add_parser(
        "cloud-sync-import", help="importa bundle ZIP de sync com escopo seguro"
    )
    p.add_argument("bundle")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(
        func=lambda args: import_cloud_sync_bundle(
            Path(args.bundle).expanduser(), dry_run=args.dry_run
        )
    )

    p = sub.add_parser(
        "cloud-sync-push", help="envia bundle de sync para remoto rclone"
    )
    p.add_argument("remote", help="destino rclone, ex: remote:iptv")
    p.add_argument(
        "--bundle", default="", help="bundle existente; se omitido, gera um novo"
    )
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=_cmd_cloud_sync_push)

    p = sub.add_parser(
        "compress-old",
        help="comprime dirs antigos de reports e archive em tar.gz",
    )
    p.add_argument(
        "--min-age-days",
        type=int,
        default=7,
        help="mínimo de dias para comprimir (padrão: 7)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="mostra o que seria comprimido sem executar",
    )
    p.set_defaults(
        func=lambda args: compress_old_data(
            min_age_days=args.min_age_days, dry_run=args.dry_run
        )
    )

    p = sub.add_parser(
        "snapshots-prune",
        help="remove snapshots antigos preservando os apontados por ponteiros",
    )
    p.add_argument(
        "--keep",
        type=int,
        default=10,
        help="quantos snapshots recentes manter (padrão: 10)",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="remove de fato; sem esta flag é dry-run",
    )
    p.set_defaults(func=lambda args: prune_snapshots(keep=args.keep, apply=args.apply))

    p = sub.add_parser(
        "snapshot-rollback",
        help="reaponta current.json para um snapshot publicado anterior",
    )
    p.add_argument(
        "--run-id",
        default="",
        help="snapshot alvo; vazio usa o anterior íntegro mais recente",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="troca o ponteiro de fato; sem esta flag é dry-run",
    )
    p.set_defaults(
        func=lambda args: snapshot_rollback(run_id=args.run_id, apply=args.apply)
    )

    p = sub.add_parser(
        "diagnostics-report",
        help="diagnóstico ponta a ponta com SLOs e localização da falha",
    )
    p.add_argument(
        "--days", type=int, default=1, help="janela de eventos em dias (padrão: 1)"
    )
    p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="formato de saída (padrão: text)",
    )
    p.add_argument("--slo-file", default="", help="arquivo de SLOs alternativo")
    p.add_argument("--events-file", default="", help="trilha JSONL específica")
    p.add_argument("--save", default="", help="grava o relatório JSON neste caminho")
    p.add_argument(
        "--strict",
        action="store_true",
        help="sai com código 2 quando o diagnóstico não está saudável",
    )
    p.set_defaults(
        func=lambda args: diagnostics_report(
            days=args.days,
            output_format=args.output_format,
            slo_path=Path(args.slo_file).expanduser() if args.slo_file else None,
            events_path=(
                Path(args.events_file).expanduser() if args.events_file else None
            ),
            save=Path(args.save).expanduser() if args.save else None,
            strict=args.strict,
        )
    )

    p = sub.add_parser(
        "release-canary",
        help="observa a geração publicada em janelas crescentes e pausa em SLO violado",
    )
    p.add_argument(
        "--stages",
        default="5,15,30",
        help="minutos acumulados de observação por estágio (padrão: 5,15,30)",
    )
    p.add_argument(
        "--min-events",
        type=int,
        default=20,
        help="amostra mínima por estágio; abaixo disso o canário não promove",
    )
    p.add_argument(
        "--auto-rollback",
        action="store_true",
        help="reaponta current.json para o snapshot anterior ao pausar",
    )
    p.add_argument("--slo-file", default="", help="arquivo de SLOs alternativo")
    p.add_argument("--events-file", default="", help="trilha JSONL específica")
    p.add_argument("--save", default="", help="grava o resultado JSON neste caminho")
    p.set_defaults(
        func=lambda args: release_canary(
            stages_min=[int(part) for part in args.stages.split(",") if part.strip()],
            min_events=args.min_events,
            auto_rollback=args.auto_rollback,
            slo_path=Path(args.slo_file).expanduser() if args.slo_file else None,
            events_path=(
                Path(args.events_file).expanduser() if args.events_file else None
            ),
            save=Path(args.save).expanduser() if args.save else None,
        )
    )

    p = sub.add_parser(
        "hosts-block",
        help="sugere/aplica hosts 100%% mortos para config/blocked_hosts.txt",
    )
    p.add_argument(
        "--runs", type=int, default=3, help="janela de runs do catálogo (padrão: 3)"
    )
    p.add_argument(
        "--min-streams",
        type=int,
        default=100,
        help="mínimo de streams do host na janela (padrão: 100)",
    )
    p.add_argument(
        "--collapse",
        action="store_true",
        help="F2: pega hosts que colapsaram (não zeraram) em runs consecutivos",
    )
    p.add_argument(
        "--floor",
        type=int,
        default=50,
        help="teto absoluto de streams ok por run no modo --collapse (padrão: 50)",
    )
    p.add_argument(
        "--drop-pct",
        type=float,
        default=90.0,
        help="queda mínima vs pico no modo --collapse (padrão: 90)",
    )
    p.add_argument(
        "--ttl-days",
        type=int,
        default=14,
        help="dias até reavaliar o auto-bloqueio de colapso (padrão: 14)",
    )
    p.add_argument(
        "--with-dead",
        action="store_true",
        help="com --collapse, inclui hosts com 0 ok na janela (mesmo TTL)",
    )
    p.add_argument(
        "--host",
        help="F3: bloqueia exatamente este host (ignora sugestão automática)",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="anexa ao blocked_hosts.txt; sem esta flag é dry-run",
    )
    p.set_defaults(func=_cmd_hosts_block)

    p = sub.add_parser(
        "hosts-block-ttl",
        help="AUD-23: dá prazo (expira) e motivo aos bloqueios que não têm",
    )
    p.add_argument(
        "--days", type=int, default=30, help="dias até reavaliar (padrão: 30)"
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="regrava o blocked_hosts.txt; sem esta flag é dry-run",
    )
    p.set_defaults(
        func=lambda args: {
            "mode": "apply" if args.apply else "dry-run",
            "hosts": stamp_blocked_hosts_ttl(args.days, apply=args.apply),
        }
    )

    p = sub.add_parser(
        "hosts-block-canary",
        help="AUD-23: testa uma amostra de cada host bloqueado (validador completo)",
    )
    p.add_argument("--sample", type=int, default=5, help="URLs por host (padrão: 5)")
    p.add_argument("--timeout", type=int, default=12)
    p.add_argument("--workers", type=int, default=8)
    p.set_defaults(
        func=lambda args: blocked_host_canary(
            sample=args.sample, timeout=args.timeout, workers=args.workers
        )
    )

    p = sub.add_parser(
        "vault",
        help="cofre de streams: estados, reteste antecipado, reconstrução e reativação",
    )
    p.add_argument(
        "action",
        nargs="?",
        default="stats",
        choices=["stats", "retest", "seed", "unretire"],
        help="stats (padrão), retest, seed a partir do catalog.db, unretire",
    )
    p.add_argument("--host", help="retest: rejeitos deste host")
    p.add_argument("--source", help="retest/unretire: fonte pelo nome")
    p.add_argument("--all", action="store_true", help="retest: todos os rejeitos")
    p.add_argument(
        "--runs", type=int, default=14, help="seed: runs do histórico (padrão: 14)"
    )
    p.add_argument(
        "--force", action="store_true", help="seed: recria o cofre existente"
    )
    p.set_defaults(func=_cmd_vault)

    p = sub.add_parser(
        "hosts-concentration",
        help="alerta quedas de streams funcionais por host grande",
    )
    p.add_argument("--min-streams", type=int, default=500)
    p.add_argument("--drop-pct", type=float, default=30.0)
    p.set_defaults(
        func=lambda args: {
            "alerts": host_concentration_alerts(
                min_streams=args.min_streams, drop_pct=args.drop_pct
            )
        }
    )

    p = sub.add_parser(
        "full-validation", help="executa validacao completa com log e lock"
    )
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--timeout", type=int, default=15)
    p.add_argument(
        "--input", default=str(ROOT / "playlists" / "current" / "normalized.m3u")
    )
    p.add_argument("--progress-every", type=int, default=50)
    p.add_argument(
        "--limit", type=int, default=0, help="validar só N streams (0 = todos)"
    )
    p.add_argument(
        "--no-cache", action="store_true", help="ignora e descarta o cache de validacao"
    )
    p.add_argument(
        "--lock-dir",
        default="",
        help="diretorio do lock de execucao (padrao: /tmp/iptv-full-validation.lock)",
    )
    p.add_argument(
        "--preset",
        choices=list(VALIDATION_PRESETS),
        default=None,
        help=preset_help,
    )
    p.add_argument(
        "--pre-normalize",
        dest="pre_normalize",
        action="store_true",
        default=True,
        help="executa merge + normalize antes da etapa de validate (padrao: ligado)",
    )
    p.add_argument(
        "--no-pre-normalize",
        dest="pre_normalize",
        action="store_false",
        help="pula merge + normalize e usa diretamente o --input",
    )

    p.set_defaults(func=_run_full_validation_cmd)

    p = sub.add_parser("install-systemd-user", help="instala service/timer de usuario")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--calendar", default="*-*-* 05,17:00:00")
    p.add_argument("--command", default="daily")
    p.set_defaults(
        func=lambda args: write_systemd_user_unit(
            args.dry_run, calendar=args.calendar, command=args.command
        )
    )

    p = sub.add_parser(
        "status-systemd-user", help="mostra o status do timer systemd do workspace"
    )
    p.set_defaults(func=lambda args: get_systemd_user_status())

    p = sub.add_parser("remove-systemd-user", help="remove service/timer de usuario")
    p.set_defaults(func=lambda args: remove_systemd_user_unit())

    p = sub.add_parser("install-cron", help="instala uma entrada de cron para daily")
    p.add_argument("--schedule", default="0 5 * * *")
    p.add_argument("--command", default="daily")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--replace-existing", action="store_true")
    p.set_defaults(
        func=lambda args: write_cron_entry(
            args.schedule,
            command=args.command,
            dry_run=args.dry_run,
            replace_existing=args.replace_existing,
        )
    )

    p = sub.add_parser(
        "status-cron", help="mostra o status da entrada cron do workspace"
    )
    p.set_defaults(func=lambda args: get_cron_status())

    p = sub.add_parser("remove-cron", help="remove entradas cron do workspace IPTV")
    p.set_defaults(func=lambda args: remove_cron_entry())

    p = sub.add_parser(
        "dashboard-snapshot", help="captura um snapshot interno do dashboard"
    )
    p.add_argument("--label", default="")
    p.set_defaults(func=lambda args: create_dashboard_snapshot(args.label))

    p = sub.add_parser(
        "dashboard-snapshots", help="lista snapshots internos do dashboard"
    )
    p.set_defaults(func=lambda args: list_dashboard_snapshots())

    p = sub.add_parser(
        "dashboard-compare",
        help="gera um comparador visual entre snapshots do dashboard",
    )
    p.add_argument("--left", default="")
    p.add_argument("--right", default="")
    p.add_argument(
        "--open", action="store_true", help="abre o comparador no browser após gerar"
    )
    p.set_defaults(func=lambda args: _cmd_dashboard_compare(args))

    p = sub.add_parser("discover", help="descobre novas fontes M3U a partir dos seeds")
    p.add_argument("--max-links", type=int, default=DEFAULT_DISCOVER_MAX_LINKS)
    p.add_argument("--workers", type=int, default=8)
    p.set_defaults(func=lambda args: discover_sources(args.max_links, args.workers))

    p = sub.add_parser(
        "discover-fast",
        help="gera M3U de canais FAST direto da API (Pluto TV) na árvore raw do dia",
    )
    p.add_argument("--provider", default="pluto", choices=["pluto"])
    p.add_argument("--limit", type=int, default=0, help="máximo de canais (0 = todos)")
    p.set_defaults(func=lambda args: fetch_fast_pluto(limit=args.limit))

    p = sub.add_parser("search", help="busca entradas nas playlists atuais")
    p.add_argument("query")
    p.add_argument(
        "--input", default="", help="playlist de entrada (padrão: normalized.m3u)"
    )
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(
        func=lambda args: search_entries(
            args.query,
            Path(args.input).expanduser() if args.input else None,
            args.limit,
        )
    )

    p = sub.add_parser("parse", help="imprime TSV da playlist para uso com fzf")
    p.add_argument(
        "--input",
        default=str(CURRENT_DIR / "normalized.m3u"),
        help="playlist de entrada",
    )
    p.set_defaults(func=lambda args: parse_cli_playlist(Path(args.input).expanduser()))

    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        result = args.func(args)
    except KeyboardInterrupt:
        feedback("comando interrompido pelo usuario", level="error")
        return 130
    except Exception as exc:
        feedback(f"comando falhou: {type(exc).__name__}: {exc}", level="error")
        if os.environ.get("IPTV_DEBUG") == "1":
            traceback.print_exc()
        else:
            feedback("use IPTV_DEBUG=1 para ver traceback completo", level="info")
        return 1
    if isinstance(result, Path):
        print(result)
    elif isinstance(result, (dict, list)):
        print_json(result)
    elif result is not None and not isinstance(result, int):
        print(result)
    if isinstance(result, dict) and result.get("status") == "held":
        # AUD-52: o run terminou, mas a publicação ficou segurada; o
        # run_pipeline_remote.sh reconhece este código e avisa à parte.
        return PUBLICATION_HELD_EXIT
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
