#!/usr/bin/env python3
"""Streamworks — desktop GUI.

Pure-Python Tk application that replaces the old shell/zenity launcher.
It exposes the same actions (update, validate, serve, Kodi, play)
through a polished dark interface, runs long-running commands in a
worker thread, and streams their output into an integrated log pane so
the operator never has to juggle terminals.

The GUI is intentionally self-contained — it can launch the web server,
open the browser-based Streamworks, or play an ad-hoc URL via mpv, all
without shelling out to auxiliary scripts beyond what Python itself
provides.
"""

from __future__ import annotations

import os
import json
import queue
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from copy import deepcopy
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable or "python3"
OPS = ROOT / "src" / "iptv_ops.py"
PIPELINE = ROOT / "src" / "iptv_pipeline.py"
SERVER = ROOT / "src" / "control_room_server.py"

from iptv_ops import launch_kodi, launch_player  # noqa: E402

# --------------------------------------------------------------------------- theme
_DARK_COLORS: dict[str, str] = {
    "bg": "#07070d",
    "panel": "#0d0d1a",
    "panel_alt": "#121226",
    "panel_high": "#1a1837",
    "panel_lift": "#211f46",
    "line": "#2a2545",
    "line_strong": "#4c3f79",
    "ink": "#f4f2ff",
    "ink_dim": "#cac4e8",
    "muted": "#948db4",
    "accent": "#a78bfa",
    "accent_soft": "#7c3aed",
    "accent_subtle": "#22163f",
    "accent_ink": "#080712",
    "good": "#34d399",
    "warn": "#fbbf24",
    "bad": "#fb7185",
    "chip": "#1b1933",
}
_LIGHT_COLORS: dict[str, str] = {
    "bg": "#f5f4fb",
    "panel": "#ffffff",
    "panel_alt": "#ede9fb",
    "panel_high": "#ddd6f7",
    "panel_lift": "#c9bff2",
    "line": "#cdc7e8",
    "line_strong": "#9d8dd4",
    "ink": "#1a1535",
    "ink_dim": "#3d3560",
    "muted": "#6b639a",
    "accent": "#7c3aed",
    "accent_soft": "#5b21b6",
    "accent_subtle": "#ede9fb",
    "accent_ink": "#f5f4fb",
    "good": "#059669",
    "warn": "#d97706",
    "bad": "#e11d48",
    "chip": "#e8e2fa",
}
COLORS: dict[str, str] = dict(_DARK_COLORS)


def _apply_palette(palette: str) -> None:
    """Update global COLORS dict in-place from named palette."""
    source = _LIGHT_COLORS if palette == "light" else _DARK_COLORS
    COLORS.update(source)


FONT_UI = ("Inter", 10)
FONT_UI_BOLD = ("Inter", 10, "bold")
FONT_HEAD = ("Chivo", 18, "bold")
FONT_SUB = ("Inter", 11)
FONT_MONO = ("JetBrains Mono", 9)
FONT_MICRO = ("Inter", 9)

DEFAULT_SERVER_HOST = "127.0.0.1"
DEFAULT_SERVER_PORT = 8472
CONFIG_DIR = ROOT / "config"
ASSETS_DIR = ROOT / "assets"
APP_ICON_PNG = ASSETS_DIR / "streamworks.png"
APP_ICON_SVG = ASSETS_DIR / "streamworks.svg"
GUI_SETTINGS_FILE = CONFIG_DIR / "gui_settings.json"
DEFAULT_GUI_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "update": {
        "workers": 32,
        "timeout": 45,
        "progress_every": 25,
        "limit": 0,
    },
    "validate": {
        "workers": 32,
        "timeout": 15,
        "progress_every": 50,
        "limit": 0,
    },
    "full_validation": {
        "workers": 16,
        "timeout": 15,
        "progress_every": 50,
        "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
    },
    "control_room": {
        "host": DEFAULT_SERVER_HOST,
        "port": DEFAULT_SERVER_PORT,
    },
    "proxy": {
        "http_proxy": "",
        "https_proxy": "",
        "all_proxy": "",
        "no_proxy": "",
    },
}
EDITABLE_CONFIGS: tuple[tuple[str, Path, str], ...] = (
    ("sources", CONFIG_DIR / "sources.txt", "Fontes diretas consumidas pelo fetch."),
    (
        "discovery",
        CONFIG_DIR / "discovery_seeds.txt",
        "Seeds usados pelo discover/crawl controlado.",
    ),
    (
        "allowlist",
        CONFIG_DIR / "source_allowlist.txt",
        "Domínios/rotas permitidos para descoberta.",
    ),
    (
        "filters",
        CONFIG_DIR / "filters.txt",
        "Regex que removem lixo, placeholders e streams ruins.",
    ),
    (
        "epgs",
        CONFIG_DIR / "epgs.txt",
        "Guias XMLTV/EPG usados no cabeçalho url-tvg das playlists.",
    ),
    (
        "profiles",
        CONFIG_DIR / "profiles.json",
        "Perfis temáticos gerados em playlists/current/profiles/.",
    ),
)
PRESET_ORDER = (
    "economico",
    "rapido",
    "balanceado",
    "agressivo",
    "laboratorio",
    "overnight",
    "tor",
)
WINDOW_GEOMETRY = "1180x720"
WINDOW_MIN_SIZE = (980, 620)
SETTINGS_GEOMETRY = "1080x700"
SETTINGS_MIN_SIZE = (920, 600)
SIDEBAR_WIDE = 332
SIDEBAR_NARROW = 292
STAT_STACK_BREAKPOINT = 780


def make_server_url(host: str, port: int) -> str:
    return f"http://{host}:{port}/"


def clone_default_settings() -> dict:
    return deepcopy(DEFAULT_GUI_SETTINGS)


def _detect_memory_gib() -> int:
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        total_pages = os.sysconf("SC_PHYS_PAGES")
        if page_size > 0 and total_pages > 0:
            return max(1, int((page_size * total_pages) / (1024**3)))
    except (AttributeError, ValueError, OSError):
        pass
    return 8


def hardware_profile() -> dict[str, int | str]:
    logical_cpus = max(1, os.cpu_count() or 1)
    memory_gib = _detect_memory_gib()
    return {
        "logical_cpus": logical_cpus,
        "memory_gib": memory_gib,
        "summary": f"{logical_cpus} threads lógicos · {memory_gib} GiB RAM",
    }


def build_runtime_presets(hardware: dict[str, int | str]) -> dict[str, dict]:
    logical = int(hardware["logical_cpus"])
    memory_gib = int(hardware["memory_gib"])

    fast_update_workers = max(4, min(8, logical // 2 or 1))
    fast_validate_workers = max(3, min(4, logical // 3 or 1))

    eco_update_workers = max(2, min(4, logical // 3 or 1))
    eco_validate_workers = max(2, min(3, logical // 4 or 1))

    balanced_update_workers = max(10, min(18, logical + 4))
    balanced_validate_workers = max(5, min(8, max(4, logical // 2 + 1)))

    aggressive_update_workers = max(balanced_update_workers, min(24, logical * 2))
    aggressive_validate_workers = max(
        balanced_validate_workers, min(10, logical - 1 if logical > 4 else logical)
    )
    aggressive_full_workers = max(aggressive_validate_workers, min(12, logical))

    laboratorio_update_workers = max(
        aggressive_update_workers, min(28, logical * 2 + 4)
    )
    laboratorio_validate_workers = max(aggressive_validate_workers, min(12, logical))
    laboratorio_full_workers = max(aggressive_full_workers, min(14, logical + 2))

    overnight_update_workers = max(6, min(10, logical // 2 + 2))
    overnight_validate_workers = max(4, min(6, logical // 2))
    overnight_full_workers = max(overnight_validate_workers, min(8, logical // 2 + 2))

    if memory_gib < 12:
        aggressive_update_workers = min(aggressive_update_workers, 16)
        aggressive_validate_workers = min(aggressive_validate_workers, 8)
        aggressive_full_workers = min(aggressive_full_workers, 8)
        laboratorio_update_workers = min(laboratorio_update_workers, 18)
        laboratorio_validate_workers = min(laboratorio_validate_workers, 8)
        laboratorio_full_workers = min(laboratorio_full_workers, 8)

    return {
        "economico": {
            "label": "Econômico",
            "description": f"Poupa CPU e bateria em {hardware['summary']} para ajustes rápidos e uso paralelo.",
            "settings": {
                "update": {
                    "workers": eco_update_workers,
                    "timeout": 18,
                    "progress_every": 15,
                    "limit": 80,
                },
                "validate": {
                    "workers": eco_validate_workers,
                    "timeout": 6,
                    "progress_every": 20,
                    "limit": 80,
                },
                "full_validation": {
                    "workers": max(3, eco_validate_workers),
                    "timeout": 6,
                    "progress_every": 20,
                    "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
                },
                "control_room": {
                    "host": DEFAULT_SERVER_HOST,
                    "port": DEFAULT_SERVER_PORT,
                },
            },
        },
        "rapido": {
            "label": "Rápido",
            "description": f"Teste leve para esta máquina ({hardware['summary']}).",
            "settings": {
                "update": {
                    "workers": fast_update_workers,
                    "timeout": 20,
                    "progress_every": 20,
                    "limit": 120,
                },
                "validate": {
                    "workers": fast_validate_workers,
                    "timeout": 8,
                    "progress_every": 25,
                    "limit": 120,
                },
                "full_validation": {
                    "workers": max(4, fast_validate_workers + 1),
                    "timeout": 8,
                    "progress_every": 25,
                    "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
                },
                "control_room": {
                    "host": DEFAULT_SERVER_HOST,
                    "port": DEFAULT_SERVER_PORT,
                },
            },
        },
        "balanceado": {
            "label": "Balanceado",
            "description": f"Ponto de operação recomendado para {hardware['summary']}.",
            "settings": {
                "update": {
                    "workers": balanced_update_workers,
                    "timeout": 40,
                    "progress_every": 25,
                    "limit": 0,
                },
                "validate": {
                    "workers": balanced_validate_workers,
                    "timeout": 10,
                    "progress_every": 40,
                    "limit": 0,
                },
                "full_validation": {
                    "workers": max(balanced_validate_workers, min(10, logical)),
                    "timeout": 10,
                    "progress_every": 40,
                    "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
                },
                "control_room": {
                    "host": DEFAULT_SERVER_HOST,
                    "port": DEFAULT_SERVER_PORT,
                },
            },
        },
        "agressivo": {
            "label": "Agressivo",
            "description": f"Explora o teto útil de {hardware['summary']} sem extrapolar muito a CPU U-series.",
            "settings": {
                "update": {
                    "workers": aggressive_update_workers,
                    "timeout": 55,
                    "progress_every": 50,
                    "limit": 0,
                },
                "validate": {
                    "workers": aggressive_validate_workers,
                    "timeout": 12,
                    "progress_every": 50,
                    "limit": 0,
                },
                "full_validation": {
                    "workers": aggressive_full_workers,
                    "timeout": 12,
                    "progress_every": 50,
                    "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
                },
                "control_room": {
                    "host": DEFAULT_SERVER_HOST,
                    "port": DEFAULT_SERVER_PORT,
                },
            },
        },
        "laboratorio": {
            "label": "Laboratório",
            "description": f"Maximiza paralelismo para stress e comparação de throughput em {hardware['summary']}.",
            "settings": {
                "update": {
                    "workers": laboratorio_update_workers,
                    "timeout": 70,
                    "progress_every": 60,
                    "limit": 0,
                },
                "validate": {
                    "workers": laboratorio_validate_workers,
                    "timeout": 14,
                    "progress_every": 60,
                    "limit": 0,
                },
                "full_validation": {
                    "workers": laboratorio_full_workers,
                    "timeout": 14,
                    "progress_every": 60,
                    "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
                },
                "control_room": {
                    "host": DEFAULT_SERVER_HOST,
                    "port": DEFAULT_SERVER_PORT,
                },
            },
        },
        "overnight": {
            "label": "Overnight",
            "description": f"Rodada longa e estável para deixar trabalhando por horas em {hardware['summary']}.",
            "settings": {
                "update": {
                    "workers": overnight_update_workers,
                    "timeout": 90,
                    "progress_every": 100,
                    "limit": 0,
                },
                "validate": {
                    "workers": overnight_validate_workers,
                    "timeout": 18,
                    "progress_every": 100,
                    "limit": 0,
                },
                "full_validation": {
                    "workers": overnight_full_workers,
                    "timeout": 18,
                    "progress_every": 100,
                    "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
                },
                "control_room": {
                    "host": DEFAULT_SERVER_HOST,
                    "port": DEFAULT_SERVER_PORT,
                },
            },
        },
        "tor": {
            "label": "Tor / SOCKS",
            "description": (
                "Sintonizado para proxy SOCKS/Tor: poucos workers e timeouts altos "
                "para tolerar a latência da rede Tor."
            ),
            "settings": {
                "update": {
                    "workers": 6,
                    "timeout": 120,
                    "progress_every": 25,
                    "limit": 0,
                },
                "validate": {
                    "workers": 6,
                    "timeout": 35,
                    "progress_every": 25,
                    "limit": 0,
                },
                "full_validation": {
                    "workers": 6,
                    "timeout": 35,
                    "progress_every": 25,
                    "input": str(ROOT / "playlists" / "current" / "normalized.m3u"),
                },
                "control_room": {
                    "host": DEFAULT_SERVER_HOST,
                    "port": DEFAULT_SERVER_PORT,
                },
            },
        },
    }


def merge_settings(base: dict, overrides: dict) -> dict:
    merged = deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_settings(merged[key], value)
        else:
            merged[key] = value
    return merged


# --------------------------------------------------------------------------- theming
def apply_theme(root: tk.Tk | tk.Toplevel) -> None:
    root.configure(bg=COLORS["bg"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure("TFrame", background=COLORS["bg"])
    style.configure("Panel.TFrame", background=COLORS["panel"])
    style.configure("PanelAlt.TFrame", background=COLORS["panel_alt"])
    style.configure(
        "TLabel", background=COLORS["bg"], foreground=COLORS["ink"], font=FONT_UI
    )
    style.configure(
        "Panel.TLabel",
        background=COLORS["panel"],
        foreground=COLORS["ink"],
        font=FONT_UI,
    )
    style.configure(
        "Head.TLabel", background=COLORS["bg"], foreground=COLORS["ink"], font=FONT_HEAD
    )
    style.configure(
        "Sub.TLabel",
        background=COLORS["bg"],
        foreground=COLORS["ink_dim"],
        font=FONT_SUB,
    )
    style.configure(
        "Muted.TLabel",
        background=COLORS["bg"],
        foreground=COLORS["muted"],
        font=FONT_MICRO,
    )
    style.configure(
        "PanelMuted.TLabel",
        background=COLORS["panel"],
        foreground=COLORS["muted"],
        font=FONT_MICRO,
    )
    style.configure(
        "Eyebrow.TLabel",
        background=COLORS["bg"],
        foreground=COLORS["accent"],
        font=("Inter", 9, "bold"),
    )
    style.configure(
        "Stat.TLabel",
        background=COLORS["panel_alt"],
        foreground=COLORS["ink"],
        font=("Chivo", 18, "bold"),
    )
    style.configure(
        "StatSub.TLabel",
        background=COLORS["panel_alt"],
        foreground=COLORS["muted"],
        font=FONT_MICRO,
    )

    style.configure(
        "Accent.TButton",
        background=COLORS["accent"],
        foreground=COLORS["accent_ink"],
        font=FONT_UI_BOLD,
        padding=(18, 10),
        relief="flat",
        borderwidth=0,
        focuscolor=COLORS["accent"],
    )
    style.map(
        "Accent.TButton",
        background=[
            ("active", COLORS["accent_soft"]),
            ("disabled", COLORS["panel_alt"]),
        ],
        foreground=[("disabled", COLORS["muted"])],
    )

    style.configure(
        "Ghost.TButton",
        background=COLORS["panel_alt"],
        foreground=COLORS["ink"],
        font=FONT_UI,
        padding=(14, 9),
        relief="flat",
        borderwidth=1,
        focuscolor=COLORS["accent"],
    )
    style.map(
        "Ghost.TButton",
        background=[("active", COLORS["panel_high"])],
        bordercolor=[("active", COLORS["accent"])],
    )

    style.configure(
        "Card.TButton",
        background=COLORS["panel"],
        foreground=COLORS["ink"],
        font=FONT_UI_BOLD,
        padding=(14, 13),
        relief="flat",
        borderwidth=1,
        anchor="w",
    )
    style.map(
        "Card.TButton",
        background=[("active", COLORS["panel_high"])],
        bordercolor=[("active", COLORS["accent"])],
    )

    style.configure(
        "TEntry",
        fieldbackground=COLORS["panel_alt"],
        foreground=COLORS["ink"],
        insertcolor=COLORS["ink"],
        bordercolor=COLORS["line"],
        padding=6,
    )
    style.map(
        "TEntry",
        fieldbackground=[("focus", COLORS["panel_high"])],
        bordercolor=[("focus", COLORS["accent"])],
    )

    style.configure(
        "TCombobox",
        fieldbackground=COLORS["panel_alt"],
        background=COLORS["panel_alt"],
        foreground=COLORS["ink"],
        arrowcolor=COLORS["ink_dim"],
    )
    style.map("TCombobox", fieldbackground=[("readonly", COLORS["panel_alt"])])

    style.configure(
        "Horizontal.TProgressbar",
        background=COLORS["accent"],
        troughcolor=COLORS["panel_alt"],
        bordercolor=COLORS["line"],
        lightcolor=COLORS["accent"],
        darkcolor=COLORS["accent_soft"],
    )

    style.configure("TNotebook", background=COLORS["bg"], borderwidth=0)
    style.configure(
        "TNotebook.Tab",
        background=COLORS["panel_alt"],
        foreground=COLORS["ink_dim"],
        padding=(14, 8),
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", COLORS["panel"]), ("active", COLORS["panel_high"])],
        foreground=[("selected", COLORS["ink"]), ("active", COLORS["ink"])],
    )

    # scrollbars
    style.configure(
        "Vertical.TScrollbar",
        background=COLORS["panel_alt"],
        troughcolor=COLORS["panel"],
        bordercolor=COLORS["panel"],
        arrowcolor=COLORS["muted"],
        relief="flat",
        width=12,
    )
    style.map("Vertical.TScrollbar", background=[("active", COLORS["panel_high"])])
    style.configure(
        "Horizontal.TScrollbar",
        background=COLORS["panel_alt"],
        troughcolor=COLORS["panel"],
        bordercolor=COLORS["panel"],
        arrowcolor=COLORS["muted"],
        relief="flat",
        width=12,
    )
    style.map("Horizontal.TScrollbar", background=[("active", COLORS["panel_high"])])


# --------------------------------------------------------------------------- helpers
def have_gui() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def run_detached(cmd: list[str], env: dict | None = None) -> subprocess.Popen:
    kwargs: dict = dict(
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    if env:
        kwargs["env"] = {**os.environ, **env}
    return subprocess.Popen(cmd, **kwargs)


# --------------------------------------------------------------------------- worker mixin
class _WorkerMixin:
    """Worker-thread and log-pane methods shared by IptvGUI.

    Attributes and methods below are declared (not assigned) here so mypy can
    check the mixin body; the concrete values are set by the subclass
    (`IptvGUI.__init__`) and `_refresh_status` is implemented there too. This
    mixin is never instantiated on its own — it only exists to be combined
    with `IptvGUI`, so declaring the contract here (Protocol-style) is
    correct without giving `_WorkerMixin` its own `__init__`.
    """

    root: tk.Tk
    log: tk.Text
    status_var: tk.StringVar
    progress: ttk.Progressbar
    _q: queue.Queue[tuple[str, str]]
    _worker: threading.Thread | None
    _worker_proc: subprocess.Popen | None
    _on_done_cb: Callable[[int], None] | None
    _on_done_code: int

    def _refresh_status(self) -> None: ...

    _TICK_BATCH = 40  # max messages per tick so event loop stays responsive

    def _log(self, text: str, tag: str | None = None) -> None:
        self.log.configure(state="normal")
        ts = time.strftime("%H:%M:%S")
        prefix = f"[{ts}] "
        self.log.insert("end", prefix, "dim")
        if tag:
            self.log.insert("end", text + "\n", tag)
        else:
            self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self._log("Log limpo.", tag="dim")

    def _run_cmd(
        self,
        title: str,
        cmd: list[str],
        *,
        env: dict | None = None,
        on_done: Callable[[int], None] | None = None,
    ) -> None:
        if self._worker and self._worker.is_alive():
            messagebox.showinfo(
                "Tarefa em curso", "Ja existe uma tarefa rodando. Aguarde ou cancele."
            )
            return

        self._log(f"▶ {title}", tag="info")
        self._log("  " + " ".join(shlex.quote(c) for c in cmd), tag="dim")
        self.status_var.set(f"executando: {title}")
        self.progress.pack(side="right")
        self.progress.start(12)

        def worker():
            try:
                full_env = {**os.environ, **(env or {})}
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    bufsize=1,
                    text=True,
                    env=full_env,
                    start_new_session=True,
                )
                self._worker_proc = proc
                assert proc.stdout is not None
                for line in proc.stdout:
                    self._q.put(("line", line.rstrip("\n")))
                code = proc.wait()
            except FileNotFoundError as exc:
                self._q.put(("bad", f"executavel nao encontrado: {exc}"))
                code = 127
            except Exception as exc:
                self._q.put(("bad", f"erro ao rodar: {exc}"))
                code = 1
            finally:
                self._worker_proc = None
            self._q.put(("done", str(code)))
            if on_done:
                self._q.put(("callback", ""))
                self._on_done_cb = on_done
                self._on_done_code = code

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _cancel_worker(self) -> None:
        proc = self._worker_proc
        if not proc:
            self._log("Nada a cancelar.", tag="dim")
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            self._log("Enviado SIGTERM para a tarefa em curso.", tag="warn")
        except ProcessLookupError:
            self._log("Tarefa ja encerrou.", tag="dim")
        except Exception as exc:
            self._log(f"Falha ao cancelar: {exc}", tag="bad")

    def _tick_queue(self) -> None:
        has_done = False
        for _ in range(self._TICK_BATCH):
            try:
                kind, payload = self._q.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self._log(payload)
            elif kind == "bad":
                self._log(payload, tag="bad")
            elif kind == "warn":
                self._log(payload, tag="warn")
            elif kind == "ok":
                self._log(payload, tag="ok")
            elif kind == "done":
                code = int(payload)
                if code == 0:
                    self._log("✔ tarefa concluida", tag="ok")
                else:
                    self._log(f"✖ tarefa falhou (exit {code})", tag="bad")
                self.status_var.set("Ocioso.")
                self.progress.stop()
                self.progress.forget()
                has_done = True
            elif kind == "callback":
                cb = getattr(self, "_on_done_cb", None)
                code = getattr(self, "_on_done_code", 0)
                if cb:
                    try:
                        cb(code)
                    except Exception as exc:
                        self._log(f"post-tarefa falhou: {exc}", tag="bad")
                self._on_done_cb = None
        if has_done:
            self._refresh_status()
        self.root.after(120, self._tick_queue)


# --------------------------------------------------------------------------- main window
class IptvGUI(_WorkerMixin):
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Streamworks")
        self.root.geometry(WINDOW_GEOMETRY)
        self.root.minsize(*WINDOW_MIN_SIZE)
        apply_theme(root)

        self._icon_image: tk.PhotoImage | None = None
        self._brand_image: tk.PhotoImage | None = None
        self.hardware = hardware_profile()
        self.preset_settings = build_runtime_presets(self.hardware)
        self.settings = self._load_settings()
        self._settings_window: tk.Toplevel | None = None
        self._help_window: tk.Toplevel | None = None
        self._settings_vars: dict[str, tk.StringVar] = {}
        self._automation_vars: dict[str, tk.StringVar] = {}
        self._automation_status_vars: dict[str, tk.StringVar] = {}
        self._automation_preview: tk.Text | None = None
        self._snapshot_listbox: tk.Listbox | None = None
        self._snapshot_detail: tk.Text | None = None
        self._config_editors: dict[str, tk.Text] = {}
        self._config_paths = {key: path for key, path, _ in EDITABLE_CONFIGS}
        self._pe: dict = {}  # profile editor state
        self._sidebar_mousewheel_bound = False
        self._last_compact_layout: bool | None = None
        self._stat_cards: list[tk.Frame] = []

        self._q: queue.Queue[tuple[str, str]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._worker_proc: subprocess.Popen | None = None
        self._server_proc: subprocess.Popen | None = None

        self._apply_window_icon(root)
        self._bind_shortcuts()
        self._build_layout()
        self._tick_queue()
        self._refresh_status()
        # polite greeting
        self._log("Streamworks pronto.", tag="ok")
        missing = [str(p) for p in (OPS, PIPELINE, SERVER) if not p.exists()]
        if missing:
            self._log(
                f"ERRO: arquivos ausentes em src/ — ações do pipeline desabilitadas: {', '.join(missing)}",
                tag="bad",
            )
            for card in getattr(self, "_pipeline_cards", []):
                try:
                    card.configure(cursor="arrow")
                    for w in card.winfo_children():
                        try:
                            w.configure(state="disabled")
                        except tk.TclError:
                            pass
                    card.unbind("<Button-1>")
                    card.unbind("<Return>")
                    card.unbind("<space>")
                except tk.TclError:
                    pass

        root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _load_settings(self) -> dict:
        settings = clone_default_settings()
        if not GUI_SETTINGS_FILE.exists():
            return settings
        try:
            raw = json.loads(GUI_SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return settings
        if isinstance(raw, dict):
            return merge_settings(settings, raw)
        return settings

    def _write_settings(self, settings: dict | None = None) -> None:
        GUI_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        GUI_SETTINGS_FILE.write_text(
            json.dumps(settings or self.settings, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def _section(self, name: str) -> dict:
        value = self.settings.get(name, {})
        return value if isinstance(value, dict) else {}

    def _proxy_env(self) -> dict[str, str]:
        """Return env overrides for proxy settings (empty dict if none configured).

        Suporta HTTP CONNECT (HTTP_PROXY/HTTPS_PROXY) e SOCKS5/Tor via ALL_PROXY.
        Loopback é sempre isento em NO_PROXY para não quebrar o control-room local
        nem streams servidos pelo próprio backend (127.0.0.1:8472).
        """
        proxy = self._section("proxy")
        env: dict[str, str] = {}
        no_proxy_parts: list[str] = []

        def _emit(key: str, env_var: str) -> str:
            val = str(proxy.get(key, "")).strip()
            if val:
                env[env_var] = val
                env[env_var.lower()] = val
            return val

        _emit("http_proxy", "HTTP_PROXY")
        _emit("https_proxy", "HTTPS_PROXY")
        _emit("all_proxy", "ALL_PROXY")

        configured = str(proxy.get("no_proxy", "")).strip()
        if configured:
            no_proxy_parts.append(configured)
        no_proxy_parts.append("127.0.0.1,::1,localhost")
        no_proxy_val = ",".join(no_proxy_parts)
        env["NO_PROXY"] = no_proxy_val
        env["no_proxy"] = no_proxy_val
        return env

    def _control_room_host(self) -> str:
        host = str(
            self._section("control_room").get("host", DEFAULT_SERVER_HOST)
        ).strip()
        return host or DEFAULT_SERVER_HOST

    def _control_room_port(self) -> int:
        raw = self._section("control_room").get("port", DEFAULT_SERVER_PORT)
        try:
            port = int(raw)
        except (TypeError, ValueError):
            return DEFAULT_SERVER_PORT
        return port if 1 <= port <= 65535 else DEFAULT_SERVER_PORT

    def _server_url(self) -> str:
        return make_server_url(self._control_room_host(), self._control_room_port())

    def _apply_window_icon(self, window: tk.Tk | tk.Toplevel) -> None:
        if not APP_ICON_PNG.exists():
            return
        try:
            if self._icon_image is None:
                self._icon_image = tk.PhotoImage(file=str(APP_ICON_PNG))
            window.iconphoto(True, self._icon_image)
        except tk.TclError:
            pass

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-comma>", lambda _event: self._open_settings_window())
        self.root.bind("<F1>", lambda _event: self._show_help())
        self.root.bind("<F5>", lambda _event: self._on_update())
        self.root.bind("<F6>", lambda _event: self._on_validate())
        self.root.bind("<F7>", lambda _event: self._on_full_validation())
        self.root.bind("<F8>", lambda _event: self._on_daily())
        self.root.bind("<Escape>", lambda _event: self._cancel_worker())
        self.root.bind("<Control-o>", lambda _event: self._on_play_url())

    def _show_help(self) -> None:
        if self._help_window and self._help_window.winfo_exists():
            self._help_window.lift()
            self._help_window.focus_force()
            return
        win = tk.Toplevel(self.root)
        self._help_window = win
        win.title("Atalhos de teclado — Streamworks")
        win.geometry("500x400")
        win.minsize(420, 320)
        win.resizable(True, True)
        apply_theme(win)
        self._apply_window_icon(win)

        outer = tk.Frame(win, bg=COLORS["panel"])
        outer.pack(fill="both", expand=True, padx=18, pady=16)

        tk.Label(
            outer,
            text="ATALHOS DE TECLADO",
            bg=COLORS["panel"],
            fg=COLORS["accent"],
            font=("Inter", 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            outer,
            text="Referência rápida",
            bg=COLORS["panel"],
            fg=COLORS["ink"],
            font=("Chivo", 15, "bold"),
        ).pack(anchor="w", pady=(0, 12))

        shortcuts = [
            ("F1", "Esta janela de ajuda"),
            ("F5", "Update — fetch → merge → normalize → profiles"),
            ("F6", "Validate — testa streams, gera functional.m3u"),
            ("F7", "Full-validation — validação longa com lock PID"),
            ("F8", "Daily — ciclo completo (discover → … → archive)"),
            ("Escape", "Cancelar tarefa em andamento"),
            ("Ctrl+,", "Abrir painel de configurações"),
            ("Ctrl+S", "Salvar configurações (quando painel aberto)"),
            ("Ctrl+O", "Abrir stream ad-hoc no mpv"),
        ]
        table = tk.Frame(outer, bg=COLORS["panel"])
        table.pack(fill="both", expand=True)
        for i, (key, desc) in enumerate(shortcuts):
            row_bg = COLORS["panel_alt"] if i % 2 == 0 else COLORS["panel"]
            row = tk.Frame(table, bg=row_bg)
            row.pack(fill="x")
            tk.Label(
                row,
                text=key,
                bg=row_bg,
                fg=COLORS["accent"],
                font=("JetBrains Mono", 10, "bold"),
                width=12,
                anchor="w",
                padx=10,
                pady=6,
            ).pack(side="left")
            tk.Label(
                row,
                text=desc,
                bg=row_bg,
                fg=COLORS["ink_dim"],
                font=("Inter", 10),
                anchor="w",
                padx=8,
                pady=6,
            ).pack(side="left", fill="x", expand=True)

        btn = tk.Button(
            outer,
            text="Fechar",
            bg=COLORS["accent"],
            fg=COLORS["accent_ink"],
            font=("Inter", 10, "bold"),
            relief="flat",
            padx=16,
            pady=6,
            command=win.destroy,
            cursor="hand2",
        )
        btn.pack(side="right", pady=(12, 0))
        win.bind("<Escape>", lambda _e: win.destroy())
        win.bind("<Return>", lambda _e: win.destroy())
        win.focus_force()

    # ---- layout -----------------------------------------------------------
    def _build_layout(self) -> None:
        outer = ttk.Frame(self.root, style="TFrame", padding=(14, 12))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=0, minsize=SIDEBAR_WIDE)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(1, weight=1)

        # top bar -------------------------------------------------------
        top = ttk.Frame(outer, style="Panel.TFrame", padding=(14, 10))
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        top.columnconfigure(1, weight=1)
        brand = tk.Frame(top, bg=COLORS["panel"])
        brand.grid(row=0, column=0, sticky="w")
        self._make_brand_mark(brand).pack(side="left", padx=(0, 10))
        brandtext = tk.Frame(brand, bg=COLORS["panel"])
        brandtext.pack(side="left", anchor="w")
        tk.Label(
            brandtext,
            text="STREAMWORKS",
            bg=COLORS["panel"],
            fg=COLORS["ink"],
            font=("Chivo", 12, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brandtext,
            text="Broadcast desk — local workspace",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).pack(anchor="w", pady=(2, 0))

        self.status_bar = tk.Frame(top, bg=COLORS["panel"])
        self.status_bar.grid(row=0, column=1, sticky="e")
        self._build_status_bar(self.status_bar)

        # left sidebar -------------------------------------------------
        sidebar_shell = ttk.Frame(
            outer, style="Panel.TFrame", padding=(0, 0), width=SIDEBAR_WIDE
        )
        self._sidebar_shell = sidebar_shell
        sidebar_shell.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        sidebar_shell.grid_propagate(False)
        sidebar_shell.columnconfigure(0, weight=1)
        sidebar_shell.rowconfigure(0, weight=1)

        self.sidebar_canvas = tk.Canvas(
            sidebar_shell, bg=COLORS["panel"], highlightthickness=0, bd=0, takefocus=1
        )
        self.sidebar_canvas.grid(row=0, column=0, sticky="nsew")
        sidebar_scroll = ttk.Scrollbar(
            sidebar_shell, orient="vertical", command=self.sidebar_canvas.yview
        )
        sidebar_scroll.grid(row=0, column=1, sticky="ns")
        self.sidebar_canvas.configure(yscrollcommand=sidebar_scroll.set)

        sidebar = tk.Frame(self.sidebar_canvas, bg=COLORS["panel"], padx=12, pady=12)
        self._sidebar_window = self.sidebar_canvas.create_window(
            (0, 0), window=sidebar, anchor="nw"
        )
        sidebar.columnconfigure(0, weight=1)
        sidebar.bind("<Configure>", self._sync_sidebar_scroll)
        self.sidebar_canvas.bind("<Configure>", self._resize_sidebar_window)
        self.sidebar_canvas.bind("<Enter>", self._enable_sidebar_mousewheel)
        self.sidebar_canvas.bind("<Leave>", self._disable_sidebar_mousewheel)

        ttk.Label(
            sidebar, text="AÇÕES", style="Eyebrow.TLabel", background=COLORS["panel"]
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            sidebar,
            text="Pipeline e rotina",
            background=COLORS["panel"],
            foreground=COLORS["ink"],
            font=("Chivo", 14, "bold"),
        ).grid(row=1, column=0, sticky="w", pady=(2, 10))

        action_defs: list[tuple[str, str, Callable, str]] = [
            (
                "Atualizar listas",
                "Fetch, merge, normalize e perfis sem validar streams",
                self._on_update,
                "accent",
            ),
            (
                "Validar streams",
                "Gera functional.m3u, perfis e dashboard",
                self._on_validate,
                "ghost",
            ),
            (
                "Validação completa",
                "Roda com lock, log dedicado e parâmetros ajustáveis",
                self._on_full_validation,
                "ghost",
            ),
            (
                "Rotina diária",
                "Discover, fetch, validate e archive",
                self._on_daily,
                "ghost",
            ),
            (
                "Regenerar dashboard",
                "Atualiza data/dashboard/index.html e latest.json",
                self._on_dashboard,
                "ghost",
            ),
        ]
        self._pipeline_cards: list[tk.Frame] = []
        for i, (label, hint, cb, kind) in enumerate(action_defs, start=2):
            card = self._action_card(
                sidebar, label, hint, cb, primary=(kind == "accent")
            )
            card.grid(row=i, column=0, sticky="ew", pady=4)
            self._pipeline_cards.append(card)

        sep = tk.Frame(sidebar, bg=COLORS["line"], height=1)
        sep.grid(row=12, column=0, sticky="ew", pady=(14, 10))

        ttk.Label(
            sidebar,
            text="STREAMWORKS",
            style="Eyebrow.TLabel",
            background=COLORS["panel"],
        ).grid(row=13, column=0, sticky="w")
        ttk.Label(
            sidebar,
            text="Playback, web e ajustes",
            background=COLORS["panel"],
            foreground=COLORS["ink"],
            font=("Chivo", 14, "bold"),
        ).grid(row=14, column=0, sticky="w", pady=(2, 10))

        playback_defs: list[tuple[str, str, Callable, str]] = [
            (
                "Iniciar Streamworks web",
                "Servidor local com proxy HLS e ponte mpv",
                self._on_serve_toggle,
                "accent",
            ),
            (
                "Abrir no navegador",
                "Abre a URL do Streamworks no navegador padrão do sistema",
                self._on_open_browser,
                "ghost",
            ),
            (
                "Abrir playlist em mpv",
                "Cole uma URL .m3u8/HTTP e rode em mpv fullscreen",
                self._on_play_url,
                "ghost",
            ),
            (
                "Abrir Kodi",
                "Configura IPTV Simple com functional.m3u",
                self._on_kodi,
                "ghost",
            ),
            (
                "Configurações",
                "Parâmetros, automação e arquivos em config/",
                self._open_settings_window,
                "ghost",
            ),
        ]
        for i, (label, hint, cb, kind) in enumerate(playback_defs, start=15):
            self._action_card(
                sidebar, label, hint, cb, primary=(kind == "accent")
            ).grid(row=i, column=0, sticky="ew", pady=4)

        tip = tk.Label(
            sidebar,
            text="Atalhos: Ctrl+, ajustes · F5 atualizar · F6 validar.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=260,
            justify="left",
        )
        tip.grid(row=25, column=0, sticky="ew", pady=(12, 0))

        foot = tk.Frame(sidebar, bg=COLORS["panel"])
        foot.grid(row=30, column=0, sticky="ew", pady=(12, 0))
        foot.columnconfigure(0, weight=1)
        foot.columnconfigure(1, weight=1)
        foot.columnconfigure(2, weight=1)
        tk.Button(
            foot,
            text="Limpar log",
            command=self._clear_log,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=10,
            pady=7,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        tk.Button(
            foot,
            text="Stats (JSON)",
            command=self._on_stats,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=10,
            pady=7,
        ).grid(row=0, column=1, sticky="ew", padx=4)
        tk.Button(
            foot,
            text="Cancelar tarefa",
            command=self._cancel_worker,
            bg=COLORS["panel_alt"],
            fg=COLORS["bad"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["bad"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=10,
            pady=7,
        ).grid(row=0, column=2, sticky="ew", padx=(4, 0))

        # right workspace ---------------------------------------------
        right = ttk.Frame(outer, style="Panel.TFrame", padding=(16, 14))
        right.grid(row=1, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)
        right.bind("<Configure>", self._on_workspace_resize)
        self.root.bind("<Configure>", self._on_root_resize, add="+")

        header = tk.Frame(right, bg=COLORS["panel"])
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        tk.Label(
            header,
            text="WORKSPACE",
            bg=COLORS["panel"],
            fg=COLORS["accent"],
            font=("Inter", 9, "bold"),
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            header,
            text="Pipeline em tempo real",
            bg=COLORS["panel"],
            fg=COLORS["ink"],
            font=("Chivo", 16, "bold"),
        ).grid(row=1, column=0, sticky="w")
        tk.Label(
            header,
            text="Controle rápido da ingestão, validação, publicação e playback local.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=780,
            justify="left",
        ).grid(row=2, column=0, sticky="w", pady=(2, 0))

        # stat strip
        stats = tk.Frame(right, bg=COLORS["panel"])
        stats.grid(row=1, column=0, sticky="ew", pady=(14, 12))
        self._stats_frame = stats
        self.stat_vars: dict[str, tk.StringVar] = {}
        self._stat_cards = []
        for idx, (key, label) in enumerate(
            [
                ("sources", "Fontes"),
                ("master", "Entradas no master"),
                ("validated", "Links aprovados"),
                ("profiles", "Perfis ativos"),
            ]
        ):
            var = tk.StringVar(value="—")
            card = tk.Frame(
                stats,
                bg=COLORS["panel_alt"],
                highlightthickness=1,
                highlightbackground=COLORS["line"],
                padx=14,
                pady=12,
            )
            card.grid(
                row=0, column=idx, sticky="nsew", padx=(0 if idx == 0 else 8, 0), pady=0
            )
            stats.columnconfigure(idx, weight=1)
            self._stat_cards.append(card)
            tk.Label(
                card,
                textvariable=var,
                bg=COLORS["panel_alt"],
                fg=COLORS["ink"],
                font=("Chivo", 20, "bold"),
                anchor="w",
            ).pack(anchor="w")
            tk.Label(
                card,
                text=label,
                bg=COLORS["panel_alt"],
                fg=COLORS["muted"],
                font=FONT_MICRO,
                anchor="w",
            ).pack(anchor="w")
            self.stat_vars[key] = var

        # log pane
        logwrap = tk.Frame(
            right,
            bg=COLORS["panel"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        logwrap.grid(row=2, column=0, sticky="nsew")
        logwrap.rowconfigure(1, weight=1)
        logwrap.columnconfigure(0, weight=1)
        console_head = tk.Frame(logwrap, bg=COLORS["bg"])
        console_head.grid(row=0, column=0, columnspan=2, sticky="ew")
        tk.Label(
            console_head,
            text="LOG OPERACIONAL",
            bg=COLORS["bg"],
            fg=COLORS["muted"],
            font=("Inter", 8, "bold"),
        ).pack(side="left", padx=12, pady=(10, 0))

        self.log = tk.Text(
            logwrap,
            bg=COLORS["bg"],
            fg=COLORS["ink_dim"],
            insertbackground=COLORS["ink"],
            selectbackground=COLORS["accent"],
            selectforeground=COLORS["accent_ink"],
            relief="flat",
            borderwidth=0,
            padx=14,
            pady=12,
            wrap="word",
            font=FONT_MONO,
            state="disabled",
        )
        self.log.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(logwrap, orient="vertical", command=self.log.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)
        for tag, color in (
            ("ok", COLORS["good"]),
            ("warn", COLORS["warn"]),
            ("bad", COLORS["bad"]),
            ("info", COLORS["accent"]),
            ("dim", COLORS["muted"]),
        ):
            self.log.tag_configure(tag, foreground=color)

        # status footer
        statusbar = tk.Frame(right, bg=COLORS["panel"])
        statusbar.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.status_var = tk.StringVar(value="Ocioso.")
        tk.Label(
            statusbar,
            textvariable=self.status_var,
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            anchor="w",
        ).pack(side="left")
        self.progress = ttk.Progressbar(statusbar, mode="indeterminate", length=160)
        # shown only while worker runs

    def _make_brand_mark(self, parent: tk.Widget) -> tk.Widget:
        if APP_ICON_PNG.exists():
            try:
                if self._brand_image is None:
                    # subsample(4) == subsample(4, 4): Tk usa x para y quando
                    # omitido. Forma unária evita o stub typeshed 3.13+, que só
                    # aceita Literal[""] para y (não int) — bug conhecido do
                    # stub, não da API real do Tk.
                    self._brand_image = tk.PhotoImage(file=str(APP_ICON_PNG)).subsample(
                        4
                    )
                return tk.Label(
                    parent,
                    image=self._brand_image,
                    bg=COLORS["panel"],
                    bd=0,
                    highlightthickness=0,
                )
            except tk.TclError:
                pass
        c = tk.Canvas(
            parent, width=34, height=34, bg=COLORS["panel"], highlightthickness=0, bd=0
        )
        c.create_rectangle(1, 1, 33, 33, fill=COLORS["accent_soft"], outline="")
        c.create_rectangle(7, 7, 27, 27, fill=COLORS["bg"], outline="")
        c.create_polygon(13, 11, 13, 23, 23, 17, fill=COLORS["accent"], outline="")
        return c

    def _build_status_bar(self, parent: tk.Frame) -> None:
        for widget in parent.winfo_children():
            widget.destroy()
        self._srv_dot = tk.Canvas(
            parent, width=10, height=10, bg=COLORS["panel"], highlightthickness=0, bd=0
        )
        self._srv_dot.pack(side="left", padx=(0, 6))
        self._srv_dot.create_oval(1, 1, 9, 9, fill=COLORS["muted"], outline="")
        self._srv_label = tk.Label(
            parent,
            text="servidor offline",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        )
        self._srv_label.pack(side="left", padx=(0, 14))

        tk.Label(
            parent,
            text="workspace",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).pack(side="left", padx=(0, 6))
        tk.Label(
            parent,
            text=ROOT.name,
            bg=COLORS["chip"],
            fg=COLORS["ink_dim"],
            font=FONT_MICRO,
            padx=8,
            pady=2,
        ).pack(side="left")
        tk.Label(
            parent,
            text=" · ",
            bg=COLORS["panel"],
            fg=COLORS["line_strong"],
            font=FONT_MICRO,
        ).pack(side="left", padx=(8, 2))
        tk.Label(
            parent,
            text=f"hardware: {self.hardware['summary']}",
            bg=COLORS["panel"],
            fg=COLORS["accent"],
            font=FONT_MICRO,
        ).pack(side="left")

    def _action_card(
        self,
        parent: tk.Widget,
        label: str,
        hint: str,
        cmd: Callable,
        *,
        primary: bool = False,
    ) -> tk.Frame:
        bg = COLORS["panel_high"] if primary else COLORS["panel_alt"]
        fg = COLORS["ink"]
        hint_fg = COLORS["ink_dim"] if primary else COLORS["muted"]
        rail_bg = COLORS["accent"] if primary else COLORS["line_strong"]

        card = tk.Frame(
            parent,
            bg=bg,
            highlightthickness=1,
            highlightbackground=COLORS["accent"] if primary else COLORS["line"],
            cursor="hand2",
            takefocus=True,
        )
        rail = tk.Frame(card, bg=rail_bg, width=4)
        rail.pack(side="left", fill="y")
        inner = tk.Frame(card, bg=bg, padx=13, pady=10)
        inner.pack(side="left", fill="both", expand=True)
        lbl = tk.Label(
            inner,
            text=label,
            bg=bg,
            fg=fg,
            font=("Inter", 11, "bold"),
            anchor="w",
            justify="left",
        )
        lbl.pack(anchor="w")
        sub = tk.Label(
            inner,
            text=hint,
            bg=bg,
            fg=hint_fg,
            font=FONT_MICRO,
            anchor="w",
            justify="left",
            wraplength=246,
        )
        sub.pack(anchor="w", pady=(4, 0))

        def _click(_event=None):
            cmd()

        def _enter(_e):
            new_bg = COLORS["panel_lift"] if primary else COLORS["panel_high"]
            card.configure(highlightbackground=COLORS["accent"])
            for w in (card, inner, lbl, sub):
                try:
                    w.configure(bg=new_bg)
                except tk.TclError:
                    pass
            rail.configure(bg=COLORS["accent_soft"])

        def _leave(_e):
            for w in (card, inner, lbl, sub):
                try:
                    w.configure(bg=bg)
                except tk.TclError:
                    pass
            rail.configure(bg=rail_bg)
            card.configure(
                highlightbackground=COLORS["accent"] if primary else COLORS["line"]
            )

        def _focus(_e):
            card.configure(highlightbackground=COLORS["accent"])

        def _blur(_e):
            card.configure(
                highlightbackground=COLORS["accent"] if primary else COLORS["line"]
            )

        for w in (card, rail, inner, lbl, sub):
            w.bind("<Button-1>", _click)
            w.bind("<Enter>", _enter)
            w.bind("<Leave>", _leave)
        card.bind("<Return>", _click)
        card.bind("<space>", _click)
        card.bind("<FocusIn>", _focus)
        card.bind("<FocusOut>", _blur)
        return card

    def _on_workspace_resize(self, event: tk.Event) -> None:
        compact = event.width < STAT_STACK_BREAKPOINT
        if compact == self._last_compact_layout:
            return
        self._last_compact_layout = compact
        self._layout_stat_cards(compact=compact)

    def _on_root_resize(self, event: tk.Event) -> None:
        if event.widget is not self.root or not hasattr(self, "_sidebar_shell"):
            return
        target = SIDEBAR_NARROW if event.width < 1120 else SIDEBAR_WIDE
        if self._sidebar_shell.cget("width") != target:
            self._sidebar_shell.configure(width=target)

    def _layout_stat_cards(self, *, compact: bool) -> None:
        if not hasattr(self, "_stats_frame"):
            return
        columns = 2 if compact else 4
        for col in range(4):
            self._stats_frame.columnconfigure(col, weight=1 if col < columns else 0)
        for idx, card in enumerate(self._stat_cards):
            row, col = divmod(idx, columns)
            card.grid_configure(
                row=row,
                column=col,
                padx=(0 if col == 0 else 8, 0),
                pady=(0 if row == 0 else 8, 0),
            )

    def _sync_sidebar_scroll(self, _event=None) -> None:
        self.sidebar_canvas.configure(scrollregion=self.sidebar_canvas.bbox("all"))

    def _resize_sidebar_window(self, event: tk.Event) -> None:
        self.sidebar_canvas.itemconfigure(self._sidebar_window, width=event.width)

    def _enable_sidebar_mousewheel(self, _event=None) -> None:
        if self._sidebar_mousewheel_bound:
            return
        self.sidebar_canvas.focus_set()
        self.sidebar_canvas.bind("<MouseWheel>", self._on_sidebar_mousewheel)
        self.sidebar_canvas.bind("<Button-4>", self._on_sidebar_mousewheel)
        self.sidebar_canvas.bind("<Button-5>", self._on_sidebar_mousewheel)
        self._sidebar_mousewheel_bound = True

    def _disable_sidebar_mousewheel(self, _event=None) -> None:
        if not self._sidebar_mousewheel_bound:
            return
        self.sidebar_canvas.unbind("<MouseWheel>")
        self.sidebar_canvas.unbind("<Button-4>")
        self.sidebar_canvas.unbind("<Button-5>")
        self._sidebar_mousewheel_bound = False

    def _on_sidebar_mousewheel(self, event: tk.Event) -> None:
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            raw = getattr(event, "delta", 0)
            delta = -1 if raw > 0 else 1
        self.sidebar_canvas.yview_scroll(delta, "units")

    def _open_settings_window(self) -> None:
        if self._settings_window and self._settings_window.winfo_exists():
            self._settings_window.deiconify()
            self._settings_window.lift()
            self._settings_window.focus_force()
            return

        win = tk.Toplevel(self.root)
        self._settings_window = win
        win.title("Streamworks — Configurações")
        win.geometry(SETTINGS_GEOMETRY)
        win.minsize(*SETTINGS_MIN_SIZE)
        apply_theme(win)
        self._apply_window_icon(win)

        outer = ttk.Frame(win, style="TFrame", padding=(14, 12))
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer, style="Panel.TFrame", padding=(14, 10))
        header.pack(fill="x", pady=(0, 10))
        tk.Label(
            header,
            text="CONFIGURAÇÕES",
            bg=COLORS["panel"],
            fg=COLORS["accent"],
            font=("Inter", 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Ajustes de execução e arquivos editáveis",
            bg=COLORS["panel"],
            fg=COLORS["ink"],
            font=("Chivo", 16, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Workers, timeouts, automação e arquivos em config/ no mesmo painel.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=880,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        notebook = ttk.Notebook(outer)
        notebook.pack(fill="both", expand=True)

        self._settings_vars = {}
        self._automation_vars = {}
        self._automation_status_vars = {}
        self._build_runtime_settings_tab(notebook)
        self._build_automation_tab(notebook)
        self._build_dashboard_snapshots_tab(notebook)
        self._build_profiles_editor_tab(notebook)
        for key, path, description in EDITABLE_CONFIGS:
            self._build_config_tab(notebook, key, path, description)

        win.protocol("WM_DELETE_WINDOW", self._close_settings_window)
        win.bind("<Control-s>", lambda _event: self._save_runtime_settings())
        win.bind(
            "<Escape>",
            lambda _event: (
                None
                if isinstance(win.focus_get(), tk.Text)
                else self._close_settings_window()
            ),
        )

    def _close_settings_window(self) -> None:
        if self._settings_window and self._settings_window.winfo_exists():
            self._settings_window.destroy()
        self._settings_window = None
        self._settings_vars = {}
        self._automation_vars = {}
        self._automation_status_vars = {}
        self._automation_preview = None
        self._snapshot_listbox = None
        self._snapshot_detail = None
        self._config_editors = {}
        self._pe = {}  # profile editor state

    def _build_runtime_settings_tab(self, notebook: ttk.Notebook) -> None:
        tab = tk.Frame(notebook, bg=COLORS["panel"])
        notebook.add(tab, text="Parâmetros")

        shell = tk.Frame(tab, bg=COLORS["panel"])
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(0, weight=1)

        canvas = tk.Canvas(shell, bg=COLORS["panel"], highlightthickness=0, bd=0)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        canvas.configure(yscrollcommand=scrollbar.set)

        body = tk.Frame(canvas, bg=COLORS["panel"], padx=14, pady=14)
        body.columnconfigure(0, weight=1)
        window_id = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind(
            "<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.bind(
            "<Configure>", lambda e: canvas.itemconfigure(window_id, width=e.width)
        )

        intro = tk.Label(
            body,
            text=(
                "Esses valores afetam os botões da GUI. Salve uma vez para persistir em config/gui_settings.json. "
                f"Hardware detectado: {self.hardware['summary']}."
            ),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=820,
            justify="left",
        )
        intro.grid(row=0, column=0, sticky="ew", pady=(0, 14))

        # theme selector
        theme_frame = tk.Frame(
            body,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=14,
            pady=12,
        )
        theme_frame.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        tk.Label(
            theme_frame,
            text="Tema da interface",
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            font=("Chivo", 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            theme_frame,
            text="Muda cor de fundo e elementos. Reinicie a GUI para aplicar.",
            bg=COLORS["panel_alt"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).pack(anchor="w", pady=(2, 8))
        theme_var = tk.StringVar(value=self.settings.get("theme", "dark"))
        self._settings_vars["theme"] = theme_var
        theme_btn_row = tk.Frame(theme_frame, bg=COLORS["panel_alt"])
        theme_btn_row.pack(anchor="w")
        for label, value in [("Escuro", "dark"), ("Claro", "light")]:
            tk.Radiobutton(
                theme_btn_row,
                text=label,
                variable=theme_var,
                value=value,
                bg=COLORS["panel_alt"],
                fg=COLORS["ink"],
                selectcolor=COLORS["panel_high"],
                activebackground=COLORS["panel_alt"],
                activeforeground=COLORS["ink"],
                font=FONT_UI,
            ).pack(side="left", padx=(0, 16))

        presets = tk.Frame(
            body,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=14,
            pady=12,
        )
        presets.grid(row=2, column=0, sticky="ew", pady=6)
        presets.columnconfigure(0, weight=1)
        tk.Label(
            presets,
            text="Presets de performance",
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            font=("Chivo", 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            presets,
            text="Troque rapidamente entre perfis de carga para comparar desempenho e estabilidade.",
            bg=COLORS["panel_alt"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=820,
            justify="left",
        ).pack(anchor="w", pady=(2, 10))
        preset_buttons = tk.Frame(presets, bg=COLORS["panel_alt"])
        preset_buttons.pack(fill="x")
        for col in range(3):
            preset_buttons.columnconfigure(col, weight=1)
        for idx, preset_key in enumerate(PRESET_ORDER):
            meta = self.preset_settings[preset_key]
            tk.Button(
                preset_buttons,
                text=meta["label"],
                command=partial(self._apply_preset, preset_key),
                bg=COLORS["panel_high"],
                fg=COLORS["ink"],
                activebackground=COLORS["line_strong"],
                activeforeground=COLORS["ink"],
                relief="flat",
                borderwidth=0,
                font=FONT_UI_BOLD,
                padx=12,
                pady=8,
            ).grid(
                row=idx // 3,
                column=idx % 3,
                sticky="ew",
                padx=(0 if idx % 3 == 0 else 8, 0),
                pady=(0 if idx < 3 else 8, 0),
            )

        self._create_settings_section(
            body,
            row=3,
            title="Atualizar listas",
            description="Controla fetch → merge → normalize → profiles.",
            fields=[
                ("Workers", "update", "workers", 10),
                ("Timeout (s)", "update", "timeout", 10),
                ("Progress every", "update", "progress_every", 10),
                ("Limit", "update", "limit", 10),
            ],
        )
        self._create_settings_section(
            body,
            row=4,
            title="Validar streams",
            description="Controla a validação rápida usada pelo card principal.",
            fields=[
                ("Workers", "validate", "workers", 10),
                ("Timeout (s)", "validate", "timeout", 10),
                ("Progress every", "validate", "progress_every", 10),
                ("Limit", "validate", "limit", 10),
            ],
        )
        self._create_settings_section(
            body,
            row=5,
            title="Validação completa",
            description="Executa validação completa com lock, log dedicado e playlist de entrada configurável.",
            fields=[
                ("Workers", "full_validation", "workers", 10),
                ("Timeout (s)", "full_validation", "timeout", 10),
                ("Progress every", "full_validation", "progress_every", 10),
                ("Input playlist", "full_validation", "input", 54),
            ],
            browse_key=("full_validation", "input"),
        )
        self._create_settings_section(
            body,
            row=6,
            title="Streamworks",
            description="Host/porta usados ao iniciar o servidor local pelo botão da GUI.",
            fields=[
                ("Host", "control_room", "host", 24),
                ("Porta", "control_room", "port", 10),
            ],
        )
        self._create_settings_section(
            body,
            row=7,
            title="Proxy / VPN / Tor",
            description=(
                "Proxy HTTP(S) ou SOCKS5 injetado nas operações de rede (update, validate, daily).\n"
                "Exemplos: http://proxy:3128   socks5h://127.0.0.1:9050 (Tor)\n"
                "Deixe em branco para usar as variáveis de ambiente do sistema."
            ),
            fields=[
                ("HTTP_PROXY", "proxy", "http_proxy", 40),
                ("HTTPS_PROXY", "proxy", "https_proxy", 40),
                ("ALL_PROXY (SOCKS/Tor)", "proxy", "all_proxy", 40),
                ("NO_PROXY", "proxy", "no_proxy", 40),
            ],
        )

        actions = tk.Frame(body, bg=COLORS["panel"])
        actions.grid(row=8, column=0, sticky="ew", pady=(18, 0))
        tk.Button(
            actions,
            text="Salvar ajustes",
            command=self._save_runtime_settings,
            bg=COLORS["accent"],
            fg=COLORS["accent_ink"],
            activebackground=COLORS["accent_soft"],
            activeforeground=COLORS["accent_ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_UI_BOLD,
            padx=16,
            pady=8,
        ).pack(side="left")
        tk.Button(
            actions,
            text="Recarregar do disco",
            command=self._reload_runtime_settings,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left", padx=6)
        tk.Button(
            actions,
            text="Restaurar padrões",
            command=self._reset_runtime_settings,
            bg=COLORS["panel_alt"],
            fg=COLORS["warn"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left")
        tk.Button(
            actions,
            text="Exportar bundle",
            command=self._export_config_bundle,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left", padx=6)
        tk.Button(
            actions,
            text="Importar bundle",
            command=self._import_config_bundle,
            bg=COLORS["panel_alt"],
            fg=COLORS["accent"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left")

    def _build_automation_tab(self, notebook: ttk.Notebook) -> None:
        tab = tk.Frame(notebook, bg=COLORS["panel"])
        notebook.add(tab, text="Automação")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(3, weight=1)

        intro = tk.Frame(
            tab,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=16,
            pady=14,
        )
        intro.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 10))
        tk.Label(
            intro,
            text="Systemd + Cron cockpit",
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            font=("Chivo", 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            intro,
            text="Programe o workspace sem sair da GUI. Use systemd para timers mais confiáveis e cron como fallback simples. O status abaixo é lido do sistema em tempo real.",
            bg=COLORS["panel_alt"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=880,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        status_strip = tk.Frame(tab, bg=COLORS["panel"])
        status_strip.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 10))
        status_strip.columnconfigure(0, weight=1)
        status_strip.columnconfigure(1, weight=1)
        self._build_automation_status_card(
            status_strip, column=0, mode="systemd", title="Status systemd"
        )
        self._build_automation_status_card(
            status_strip, column=1, mode="cron", title="Status cron"
        )

        grid = tk.Frame(tab, bg=COLORS["panel"])
        grid.grid(row=2, column=0, sticky="ew", padx=16)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        systemd_card = tk.Frame(
            grid,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=16,
            pady=14,
        )
        systemd_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        cron_card = tk.Frame(
            grid,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=16,
            pady=14,
        )
        cron_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        for name, value in {
            "systemd.command": "daily",
            "systemd.calendar": "*-*-* 05,17:00:00",
            "cron.command": "daily",
            "cron.schedule": "0 5 * * *",
        }.items():
            self._automation_vars[name] = tk.StringVar(value=value)

        self._build_automation_card(
            systemd_card,
            title="Timer systemd do usuário",
            description="Escreve ~/.config/systemd/user/iptv-refresh.service e .timer, depois habilita o timer.",
            mode="systemd",
        )
        self._build_automation_card(
            cron_card,
            title="Cron diário",
            description="Escreve uma linha no crontab apontando para ./iptv daily ou outro comando permitido.",
            mode="cron",
        )

        preview_wrap = tk.Frame(
            tab,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        preview_wrap.grid(row=3, column=0, sticky="nsew", padx=16, pady=(12, 16))
        preview_wrap.rowconfigure(0, weight=1)
        preview_wrap.columnconfigure(0, weight=1)
        self._automation_preview = tk.Text(
            preview_wrap,
            bg=COLORS["bg"],
            fg=COLORS["ink_dim"],
            insertbackground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            padx=14,
            pady=12,
            wrap="word",
            font=FONT_MONO,
        )
        self._automation_preview.grid(row=0, column=0, sticky="nsew")
        preview_scroll = ttk.Scrollbar(
            preview_wrap, orient="vertical", command=self._automation_preview.yview
        )
        preview_scroll.grid(row=0, column=1, sticky="ns")
        self._automation_preview.configure(yscrollcommand=preview_scroll.set)
        self._set_automation_preview(
            "Use os botões de preview para inspecionar o que será gravado em systemd ou cron."
        )
        self._refresh_automation_status()

    def _build_automation_status_card(
        self, parent: tk.Widget, *, column: int, mode: str, title: str
    ) -> None:
        card = tk.Frame(
            parent,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=14,
            pady=12,
        )
        card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 8, 0))
        title_var = tk.StringVar(value="—")
        detail_var = tk.StringVar(value="Aguardando leitura")
        hint_var = tk.StringVar(value="")
        self._automation_status_vars[f"{mode}.title"] = title_var
        self._automation_status_vars[f"{mode}.detail"] = detail_var
        self._automation_status_vars[f"{mode}.hint"] = hint_var
        tk.Label(
            card,
            text=title,
            bg=COLORS["panel_alt"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).pack(anchor="w")
        tk.Label(
            card,
            textvariable=title_var,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            font=("Chivo", 14, "bold"),
        ).pack(anchor="w", pady=(6, 0))
        tk.Label(
            card,
            textvariable=detail_var,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            font=FONT_MICRO,
            justify="left",
            wraplength=380,
        ).pack(anchor="w", pady=(4, 0))
        tk.Label(
            card,
            textvariable=hint_var,
            bg=COLORS["panel_alt"],
            fg=COLORS["accent"],
            font=FONT_MICRO,
            justify="left",
            wraplength=380,
        ).pack(anchor="w", pady=(4, 0))

    def _build_automation_card(
        self, parent: tk.Widget, *, title: str, description: str, mode: str
    ) -> None:
        tk.Label(
            parent,
            text=title,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            font=("Chivo", 13, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w")
        tk.Label(
            parent,
            text=description,
            bg=COLORS["panel_alt"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=360,
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 10))

        command_var = self._automation_vars[f"{mode}.command"]
        schedule_key = "calendar" if mode == "systemd" else "schedule"
        schedule_label = "OnCalendar" if mode == "systemd" else "Cron expression"
        schedule_var = self._automation_vars[f"{mode}.{schedule_key}"]

        tk.Label(
            parent,
            text="Comando",
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            font=FONT_MICRO,
        ).grid(row=2, column=0, sticky="w", pady=4)
        combo = ttk.Combobox(
            parent,
            textvariable=command_var,
            state="readonly",
            values=(
                "daily",
                "update",
                "validate",
                "full-validation",
                "fetch",
                "normalize",
                "profiles",
                "dashboard",
            ),
        )
        combo.grid(row=3, column=0, sticky="ew", pady=(0, 8))

        tk.Label(
            parent,
            text=schedule_label,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            font=FONT_MICRO,
        ).grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=schedule_var, width=28).grid(
            row=5, column=0, sticky="ew"
        )
        parent.columnconfigure(0, weight=1)

        actions = tk.Frame(parent, bg=COLORS["panel_alt"])
        actions.grid(row=6, column=0, sticky="ew", pady=(12, 0))
        tk.Button(
            actions,
            text="Preview",
            command=partial(self._preview_automation, mode),
            bg=COLORS["panel_high"],
            fg=COLORS["ink"],
            activebackground=COLORS["line_strong"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left")
        tk.Button(
            actions,
            text="Instalar",
            command=partial(self._install_automation, mode),
            bg=COLORS["accent"],
            fg=COLORS["accent_ink"],
            activebackground=COLORS["accent_soft"],
            activeforeground=COLORS["accent_ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_UI_BOLD,
            padx=14,
            pady=8,
        ).pack(side="left", padx=6)
        tk.Button(
            actions,
            text="Remover",
            command=partial(self._remove_automation, mode),
            bg=COLORS["panel_alt"],
            fg=COLORS["bad"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["bad"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left")
        tk.Button(
            actions,
            text="Atualizar status",
            command=self._refresh_automation_status,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left", padx=6)

    def _automation_cmd(self, *args: str) -> list[str]:
        return [PY, str(OPS), *args]

    def _set_automation_preview(self, text: str) -> None:
        if not self._automation_preview:
            return
        self._automation_preview.configure(state="normal")
        self._automation_preview.delete("1.0", "end")
        self._automation_preview.insert("1.0", text.strip() + "\n")
        self._automation_preview.configure(state="disabled")

    def _refresh_automation_status(self) -> None:
        try:
            systemd = json.loads(
                subprocess.run(
                    self._automation_cmd("status-systemd-user"),
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout
            )
            cron = json.loads(
                subprocess.run(
                    self._automation_cmd("status-cron"),
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout
            )
        except Exception as exc:
            self._log(f"Falha ao ler status de automação: {exc}", tag="bad")
            return

        self._automation_vars["systemd.command"].set(
            str(systemd.get("command") or "daily")
        )
        self._automation_vars["systemd.calendar"].set(
            str(systemd.get("calendar") or "*-*-* 05,17:00:00")
        )
        self._automation_vars["cron.command"].set(str(cron.get("command") or "daily"))
        self._automation_vars["cron.schedule"].set(
            str(cron.get("schedule") or "0 5 * * *")
        )

        self._automation_status_vars["systemd.title"].set(
            "instalado" if systemd.get("installed") else "não instalado"
        )
        self._automation_status_vars["systemd.detail"].set(
            f"command={systemd.get('command') or '—'} · calendar={systemd.get('calendar') or '—'}"
        )
        self._automation_status_vars["systemd.hint"].set(
            "habilitado e ativo"
            if systemd.get("enabled") and systemd.get("active")
            else (
                "arquivo existe, mas o timer não está ativo"
                if systemd.get("installed")
                else "nenhum timer do workspace foi encontrado"
            )
        )

        self._automation_status_vars["cron.title"].set(
            "instalado" if cron.get("installed") else "não instalado"
        )
        self._automation_status_vars["cron.detail"].set(
            f"command={cron.get('command') or '—'} · schedule={cron.get('schedule') or '—'}"
        )
        self._automation_status_vars["cron.hint"].set(
            cron.get("line")
            or (
                "crontab indisponível"
                if not cron.get("available", True)
                else "nenhuma linha do workspace encontrada"
            )
        )

    def _preview_automation(self, mode: str) -> None:
        try:
            cmd = self._automation_preview_command(mode)
            result = subprocess.run(cmd, capture_output=True, text=True, check=False)
            output = (result.stdout or result.stderr or "sem saída").strip()
            if result.returncode != 0:
                self._set_automation_preview(output)
                self._log(f"Preview de automação falhou: {output}", tag="bad")
                return
            self._set_automation_preview(output)
            self._log(f"Preview de {mode} atualizado.", tag="dim")
        except Exception as exc:
            self._set_automation_preview(str(exc))
            self._log(f"Falha no preview de {mode}: {exc}", tag="bad")

    def _automation_preview_command(self, mode: str) -> list[str]:
        command = self._automation_vars[f"{mode}.command"].get().strip()
        if mode == "systemd":
            calendar = self._automation_vars["systemd.calendar"].get().strip()
            return self._automation_cmd(
                "install-systemd-user",
                "--dry-run",
                "--calendar",
                calendar,
                "--command",
                command,
            )
        schedule = self._automation_vars["cron.schedule"].get().strip()
        return self._automation_cmd(
            "install-cron",
            "--dry-run",
            "--schedule",
            schedule,
            "--command",
            command,
            "--replace-existing",
        )

    def _install_automation(self, mode: str) -> None:
        command = self._automation_vars[f"{mode}.command"].get().strip()

        def after(_code: int) -> None:
            self._refresh_automation_status()

        if mode == "systemd":
            calendar = self._automation_vars["systemd.calendar"].get().strip()
            self._run_cmd(
                "install-systemd-user",
                self._automation_cmd(
                    "install-systemd-user", "--calendar", calendar, "--command", command
                ),
                on_done=after,
            )
            return
        schedule = self._automation_vars["cron.schedule"].get().strip()
        self._run_cmd(
            "install-cron",
            self._automation_cmd(
                "install-cron",
                "--schedule",
                schedule,
                "--command",
                command,
                "--replace-existing",
            ),
            on_done=after,
        )

    def _remove_automation(self, mode: str) -> None:
        def after(_code: int) -> None:
            self._refresh_automation_status()

        if mode == "systemd":
            self._run_cmd(
                "remove-systemd-user",
                self._automation_cmd("remove-systemd-user"),
                on_done=after,
            )
            return
        self._run_cmd("remove-cron", self._automation_cmd("remove-cron"), on_done=after)

    def _build_dashboard_snapshots_tab(self, notebook: ttk.Notebook) -> None:
        tab = tk.Frame(notebook, bg=COLORS["panel"])
        notebook.add(tab, text="Snapshots")
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(1, weight=1)

        header = tk.Frame(
            tab,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=16,
            pady=14,
        )
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(16, 10))
        tk.Label(
            header,
            text="Snapshots internos do dashboard",
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            font=("Chivo", 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Capture o estado atual do Streamworks e gere um comparador visual entre snapshots antigos e novos.",
            bg=COLORS["panel_alt"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=900,
            justify="left",
        ).pack(anchor="w", pady=(4, 8))
        actions = tk.Frame(header, bg=COLORS["panel_alt"])
        actions.pack(anchor="w")
        tk.Button(
            actions,
            text="Capturar snapshot",
            command=self._capture_dashboard_snapshot,
            bg=COLORS["accent"],
            fg=COLORS["accent_ink"],
            activebackground=COLORS["accent_soft"],
            activeforeground=COLORS["accent_ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_UI_BOLD,
            padx=14,
            pady=8,
        ).pack(side="left")
        tk.Button(
            actions,
            text="Atualizar lista",
            command=self._refresh_dashboard_snapshots,
            bg=COLORS["panel_high"],
            fg=COLORS["ink"],
            activebackground=COLORS["line_strong"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left", padx=6)
        tk.Button(
            actions,
            text="Comparar 2 mais recentes",
            command=self._compare_latest_dashboard_snapshots,
            bg=COLORS["panel_alt"],
            fg=COLORS["accent"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left")

        list_wrap = tk.Frame(
            tab,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        list_wrap.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=(0, 16))
        list_wrap.rowconfigure(0, weight=1)
        list_wrap.columnconfigure(0, weight=1)
        self._snapshot_listbox = tk.Listbox(
            list_wrap,
            bg=COLORS["bg"],
            fg=COLORS["ink"],
            selectbackground=COLORS["accent"],
            selectforeground=COLORS["accent_ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MONO,
        )
        self._snapshot_listbox.grid(row=0, column=0, sticky="nsew")
        self._snapshot_listbox.bind("<<ListboxSelect>>", self._on_snapshot_selected)
        snap_scroll = ttk.Scrollbar(
            list_wrap, orient="vertical", command=self._snapshot_listbox.yview
        )
        snap_scroll.grid(row=0, column=1, sticky="ns")
        self._snapshot_listbox.configure(yscrollcommand=snap_scroll.set)

        detail_wrap = tk.Frame(
            tab,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        detail_wrap.grid(row=1, column=1, sticky="nsew", padx=(8, 16), pady=(0, 16))
        detail_wrap.rowconfigure(0, weight=1)
        detail_wrap.columnconfigure(0, weight=1)
        self._snapshot_detail = tk.Text(
            detail_wrap,
            bg=COLORS["bg"],
            fg=COLORS["ink_dim"],
            insertbackground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            padx=14,
            pady=12,
            wrap="word",
            font=FONT_MONO,
        )
        self._snapshot_detail.grid(row=0, column=0, sticky="nsew")
        detail_scroll = ttk.Scrollbar(
            detail_wrap, orient="vertical", command=self._snapshot_detail.yview
        )
        detail_scroll.grid(row=0, column=1, sticky="ns")
        self._snapshot_detail.configure(yscrollcommand=detail_scroll.set)
        self._set_snapshot_detail("Sem snapshots carregados ainda.")
        self._refresh_dashboard_snapshots()

    def _set_snapshot_detail(self, text: str) -> None:
        if not self._snapshot_detail:
            return
        self._snapshot_detail.configure(state="normal")
        self._snapshot_detail.delete("1.0", "end")
        self._snapshot_detail.insert("1.0", text.strip() + "\n")
        self._snapshot_detail.configure(state="disabled")

    def _refresh_dashboard_snapshots(self) -> None:
        if not self._snapshot_listbox:
            return
        result = subprocess.run(
            self._automation_cmd("dashboard-snapshots"),
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            snapshots = (
                json.loads(result.stdout)
                if result.returncode == 0 and result.stdout.strip()
                else []
            )
        except json.JSONDecodeError:
            snapshots = []
            self._log("Falha ao ler lista de snapshots do dashboard.", tag="warn")
        self._snapshot_listbox.delete(0, "end")
        for item in snapshots:
            label = item.get("label") or item.get("snapshot")
            self._snapshot_listbox.insert(
                "end", f"{item.get('created_at', '')} · {label}"
            )
        self._dashboard_snapshots_cache = snapshots
        if snapshots:
            self._snapshot_listbox.selection_set(0)
            self._on_snapshot_selected()
        else:
            self._set_snapshot_detail(
                "Nenhum snapshot interno encontrado. Capture o primeiro para começar."
            )

    def _on_snapshot_selected(self, _event=None) -> None:
        if not self._snapshot_listbox:
            return
        selection = self._snapshot_listbox.curselection()
        if not selection:
            return
        index = selection[0]
        cache = getattr(self, "_dashboard_snapshots_cache", [])
        if index >= len(cache):
            return
        item = cache[index]
        self._set_snapshot_detail(json.dumps(item, ensure_ascii=False, indent=2))

    def _capture_dashboard_snapshot(self) -> None:
        label = (
            simpledialog.askstring(
                "Snapshot do dashboard",
                "Rótulo opcional para este snapshot:",
                parent=self._settings_window,
            )
            or ""
        )
        result = subprocess.run(
            self._automation_cmd("dashboard-snapshot", "--label", label),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            self._log(
                (
                    result.stderr or result.stdout or "falha ao capturar snapshot"
                ).strip(),
                tag="bad",
            )
            return
        self._log(f"Snapshot do dashboard criado: {label or 'sem rótulo'}", tag="ok")
        self._refresh_dashboard_snapshots()

    def _compare_latest_dashboard_snapshots(self) -> None:
        result = subprocess.run(
            self._automation_cmd("dashboard-compare"),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            self._log(
                (
                    result.stderr or result.stdout or "falha ao comparar snapshots"
                ).strip(),
                tag="bad",
            )
            return
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            self._log(
                "Resposta inválida ao comparar snapshots do dashboard.", tag="bad"
            )
            return
        compare_path = payload.get("compare_path")
        self._set_snapshot_detail(json.dumps(payload, ensure_ascii=False, indent=2))
        if compare_path:
            webbrowser.open(Path(compare_path).resolve().as_uri())
            self._log(f"Comparador visual aberto: {compare_path}", tag="ok")

    def _create_settings_section(
        self,
        parent: tk.Widget,
        *,
        row: int,
        title: str,
        description: str,
        fields: list[tuple[str, str, str, int]],
        browse_key: tuple[str, str] | None = None,
    ) -> None:
        card = tk.Frame(
            parent,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=14,
            pady=12,
        )
        card.grid(row=row, column=0, sticky="ew", pady=6)
        card.columnconfigure(1, weight=1)

        tk.Label(
            card,
            text=title,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            font=("Chivo", 13, "bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w")
        tk.Label(
            card,
            text=description,
            bg=COLORS["panel_alt"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            wraplength=780,
            justify="left",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 10))

        for idx, (label, section, key, width) in enumerate(fields, start=2):
            var_key = f"{section}.{key}"
            initial = str(
                self._section(section).get(
                    key, DEFAULT_GUI_SETTINGS.get(section, {}).get(key, "")
                )
            )
            var = tk.StringVar(value=initial)
            self._settings_vars[var_key] = var

            tk.Label(
                card,
                text=label,
                bg=COLORS["panel_alt"],
                fg=COLORS["ink_dim"],
                font=FONT_MICRO,
            ).grid(row=idx, column=0, sticky="w", pady=4)
            entry = ttk.Entry(card, textvariable=var, width=width)
            entry.grid(row=idx, column=1, sticky="ew", pady=4, padx=(12, 0))

            if browse_key and browse_key == (section, key):
                tk.Button(
                    card,
                    text="Selecionar arquivo",
                    command=self._browse_full_validation_input,
                    bg=COLORS["panel_high"],
                    fg=COLORS["ink_dim"],
                    activebackground=COLORS["line_strong"],
                    activeforeground=COLORS["ink"],
                    relief="flat",
                    borderwidth=0,
                    font=FONT_MICRO,
                    padx=10,
                    pady=6,
                ).grid(row=idx, column=2, sticky="w", padx=(10, 0))

    def _browse_full_validation_input(self) -> None:
        current = self._settings_vars.get("full_validation.input")
        initialdir = str((ROOT / "playlists" / "current").resolve())
        initialfile = current.get().strip() if current else ""
        selected = filedialog.askopenfilename(
            parent=self._settings_window,
            title="Selecione a playlist de entrada",
            initialdir=initialdir,
            initialfile=initialfile,
        )
        if selected and current:
            current.set(selected)

    def _apply_preset(self, preset_key: str) -> None:
        preset = self.preset_settings[preset_key]
        merged = merge_settings(clone_default_settings(), preset.get("settings", {}))
        for key, var in self._settings_vars.items():
            section, field = key.split(".", 1)
            var.set(str(merged.get(section, {}).get(field, "")))
        self._log(f"Preset aplicado: {preset['label']}", tag="info")

    def _collect_runtime_settings(self) -> dict:
        settings = clone_default_settings()
        int_fields = [
            ("update", "workers", 1, None),
            ("update", "timeout", 1, None),
            ("update", "progress_every", 0, None),
            ("update", "limit", 0, None),
            ("validate", "workers", 1, None),
            ("validate", "timeout", 1, None),
            ("validate", "progress_every", 0, None),
            ("validate", "limit", 0, None),
            ("full_validation", "workers", 1, None),
            ("full_validation", "timeout", 1, None),
            ("full_validation", "progress_every", 0, None),
            ("control_room", "port", 1, 65535),
        ]
        for section, key, minimum, maximum in int_fields:
            raw = self._settings_vars[f"{section}.{key}"].get().strip()
            try:
                value = int(raw)
            except ValueError as exc:
                raise ValueError(f"{section}.{key} precisa ser inteiro.") from exc
            if value < minimum or (maximum is not None and value > maximum):
                if maximum is None:
                    raise ValueError(f"{section}.{key} precisa ser >= {minimum}.")
                raise ValueError(
                    f"{section}.{key} precisa ficar entre {minimum} e {maximum}."
                )
            settings[section][key] = value

        host = self._settings_vars["control_room.host"].get().strip()
        if not host:
            raise ValueError("control_room.host não pode ficar vazio.")
        settings["control_room"]["host"] = host

        input_path = self._settings_vars["full_validation.input"].get().strip()
        if not input_path:
            raise ValueError("full_validation.input não pode ficar vazio.")
        settings["full_validation"]["input"] = input_path

        for field in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            var = self._settings_vars.get(f"proxy.{field}")
            if var:
                settings.setdefault("proxy", {})[field] = var.get().strip()

        theme = self._settings_vars.get("theme")
        if theme:
            settings["theme"] = (
                theme.get() if theme.get() in ("dark", "light") else "dark"
            )
        return settings

    def _save_runtime_settings(self) -> None:
        old_url = self._server_url()
        try:
            new_settings = self._collect_runtime_settings()
        except ValueError as exc:
            messagebox.showerror(
                "Configurações inválidas",
                str(exc),
                parent=self._settings_window or self.root,
            )
            return
        old_theme = self.settings.get("theme", "dark")
        self.settings = new_settings
        self._write_settings()
        self._refresh_status()
        self._log(f"Ajustes gráficos salvos em {GUI_SETTINGS_FILE}", tag="ok")
        if new_settings.get("theme", "dark") != old_theme:
            self._log("Tema alterado — reinicie a GUI para aplicar.", tag="warn")
        if (
            self._server_proc
            and self._server_proc.poll() is None
            and self._server_url() != old_url
        ):
            self._log(
                "Host/porta mudaram. Reinicie o servidor do Streamworks para aplicar.",
                tag="warn",
            )

    def _reload_runtime_settings(self) -> None:
        self.settings = self._load_settings()
        for key, var in self._settings_vars.items():
            if "." not in key:
                var.set(str(self.settings.get(key, DEFAULT_GUI_SETTINGS.get(key, ""))))
                continue
            section, field = key.split(".", 1)
            var.set(
                str(
                    self._section(section).get(
                        field, DEFAULT_GUI_SETTINGS.get(section, {}).get(field, "")
                    )
                )
            )
        self._refresh_status()
        self._log("Ajustes recarregados de config/gui_settings.json.", tag="dim")

    def _reset_runtime_settings(self) -> None:
        defaults = clone_default_settings()
        for key, var in self._settings_vars.items():
            if "." not in key:
                var.set(str(defaults.get(key, DEFAULT_GUI_SETTINGS.get(key, ""))))
                continue
            section, field = key.split(".", 1)
            var.set(str(defaults.get(section, {}).get(field, "")))

    def _export_config_bundle(self) -> None:
        target_dir = filedialog.askdirectory(
            parent=self._settings_window, title="Escolha a pasta para exportar o bundle"
        )
        if not target_dir:
            return
        export_dir = (
            Path(target_dir) / f"iptv-config-export-{time.strftime('%Y%m%d-%H%M%S')}"
        )
        export_dir.mkdir(parents=True, exist_ok=True)
        (export_dir / "gui_settings.json").write_text(
            json.dumps(self._collect_runtime_settings(), ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
        for _key, path, _description in EDITABLE_CONFIGS:
            if path.exists():
                shutil.copy2(path, export_dir / path.name)
        metadata = {
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "workspace": str(ROOT),
            "hardware": self.hardware,
            "presets": self.preset_settings,
        }
        (export_dir / "metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self._log(f"Bundle exportado para {export_dir}", tag="ok")

    def _import_config_bundle(self) -> None:
        source_dir = filedialog.askdirectory(
            parent=self._settings_window, title="Escolha a pasta do bundle a importar"
        )
        if not source_dir:
            return
        source = Path(source_dir)
        gui_settings = source / "gui_settings.json"
        if not gui_settings.exists():
            messagebox.showerror(
                "Bundle inválido",
                "gui_settings.json não encontrado na pasta selecionada.",
                parent=self._settings_window or self.root,
            )
            return
        if not messagebox.askyesno(
            "Importar bundle",
            "Isso vai sobrescrever gui_settings.json e os arquivos equivalentes em config/. Continuar?",
            parent=self._settings_window or self.root,
        ):
            return
        try:
            bundle_settings = json.loads(gui_settings.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror(
                "Bundle inválido",
                f"gui_settings.json inválido: {exc}",
                parent=self._settings_window or self.root,
            )
            return
        self.settings = merge_settings(clone_default_settings(), bundle_settings)
        self._write_settings()
        for _key, path, _description in EDITABLE_CONFIGS:
            candidate = source / path.name
            if candidate.exists():
                path.write_text(candidate.read_text(encoding="utf-8"), encoding="utf-8")
        self._reload_runtime_settings()
        for key in self._config_editors:
            self._reload_config_editor(key)
        self._log(f"Bundle importado de {source}", tag="ok")

    # ---- profiles editor tab -------------------------------------------------

    def _build_profiles_editor_tab(self, notebook: ttk.Notebook) -> None:
        """Visual editor for config/profiles.json — no JSON hand-editing needed."""
        PROFILES_PATH = CONFIG_DIR / "profiles.json"

        tab = tk.Frame(notebook, bg=COLORS["panel"])
        notebook.add(tab, text="Perfis (editor)")

        tab.columnconfigure(0, weight=0)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(1, weight=1)

        # ---- header
        hdr = tk.Frame(tab, bg=COLORS["panel"])
        hdr.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(14, 8))
        tk.Label(
            hdr,
            text="Editor de perfis",
            bg=COLORS["panel"],
            fg=COLORS["ink"],
            font=("Chivo", 14, "bold"),
        ).pack(side="left")
        tk.Label(
            hdr,
            text=f"  {PROFILES_PATH}",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).pack(side="left", padx=(8, 0))

        # ---- left panel: profile list
        lp = tk.Frame(tab, bg=COLORS["panel_alt"], width=220)
        lp.grid(row=1, column=0, sticky="nsew", padx=(16, 0), pady=(0, 16))
        lp.pack_propagate(False)

        list_hdr = tk.Frame(lp, bg=COLORS["panel_alt"])
        list_hdr.pack(fill="x", padx=8, pady=(10, 4))
        tk.Label(
            list_hdr,
            text="Perfis",
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            font=FONT_MICRO,
        ).pack(side="left")

        lb_frame = tk.Frame(lp, bg=COLORS["panel_alt"])
        lb_frame.pack(fill="both", expand=True, padx=8)
        lb_sb = tk.Scrollbar(lb_frame)
        lb_sb.pack(side="right", fill="y")
        lb = tk.Listbox(
            lb_frame,
            yscrollcommand=lb_sb.set,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            selectbackground=COLORS["accent_subtle"],
            selectforeground=COLORS["accent"],
            activestyle="none",
            borderwidth=0,
            highlightthickness=0,
            font=FONT_MICRO,
        )
        lb.pack(side="left", fill="both", expand=True)
        lb_sb.configure(command=lb.yview)

        btns_lp = tk.Frame(lp, bg=COLORS["panel_alt"])
        btns_lp.pack(fill="x", padx=8, pady=(6, 10))

        def _btn(parent, text, cmd, accent=False):
            fg = COLORS["accent_ink"] if accent else COLORS["ink_dim"]
            bg = COLORS["accent"] if accent else COLORS["chip"]
            abg = COLORS["accent_soft"] if accent else COLORS["panel_high"]
            return tk.Button(
                parent,
                text=text,
                command=cmd,
                bg=bg,
                fg=fg,
                activebackground=abg,
                activeforeground=fg,
                relief="flat",
                borderwidth=0,
                font=FONT_MICRO,
                padx=8,
                pady=4,
            )

        state = self._pe  # shared mutable dict for this editor's lifetime
        state.clear()
        state["profiles"] = []
        state["selected_idx"] = -1

        # ---- right panel: form
        rp = tk.Frame(tab, bg=COLORS["panel"])
        rp.grid(row=1, column=1, sticky="nsew", padx=16, pady=(0, 16))
        rp.columnconfigure(1, weight=1)

        def _label(row, text):
            tk.Label(
                rp,
                text=text,
                bg=COLORS["panel"],
                fg=COLORS["muted"],
                font=FONT_MICRO,
                anchor="e",
            ).grid(row=row, column=0, sticky="e", padx=(0, 8), pady=3)

        _label(0, "slug")
        slug_var = tk.StringVar()
        tk.Entry(
            rp,
            textvariable=slug_var,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            insertbackground=COLORS["ink"],
            relief="flat",
            font=FONT_MONO,
            bd=4,
        ).grid(row=0, column=1, sticky="ew", pady=3)

        _label(1, "title")
        title_var = tk.StringVar()
        tk.Entry(
            rp,
            textvariable=title_var,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            insertbackground=COLORS["ink"],
            relief="flat",
            font=FONT_UI,
            bd=4,
        ).grid(row=1, column=1, sticky="ew", pady=3)

        _label(2, "description")
        desc_text = tk.Text(
            rp,
            height=2,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            insertbackground=COLORS["ink"],
            relief="flat",
            font=FONT_MICRO,
            bd=4,
            wrap="word",
        )
        desc_text.grid(row=2, column=1, sticky="ew", pady=3)

        _label(3, "sources")
        src_frame = tk.Frame(rp, bg=COLORS["panel"])
        src_frame.grid(row=3, column=1, sticky="ew", pady=3)
        src_frame.columnconfigure(0, weight=1)
        src_sb = tk.Scrollbar(src_frame)
        src_sb.grid(row=0, column=1, sticky="ns")
        src_lb = tk.Listbox(
            src_frame,
            yscrollcommand=src_sb.set,
            height=5,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            selectbackground=COLORS["accent_subtle"],
            selectforeground=COLORS["accent"],
            activestyle="none",
            borderwidth=0,
            highlightthickness=0,
            font=FONT_MONO,
            exportselection=False,
        )
        src_lb.grid(row=0, column=0, sticky="ew")
        src_sb.configure(command=src_lb.yview)

        src_entry = tk.Entry(
            src_frame,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            insertbackground=COLORS["ink"],
            relief="flat",
            font=FONT_MONO,
            bd=4,
        )
        src_entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        src_btns = tk.Frame(src_frame, bg=COLORS["panel"])
        src_btns.grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 0))

        def _src_add():
            val = src_entry.get().strip()
            if val and val not in src_lb.get(0, "end"):
                src_lb.insert("end", val)
                src_entry.delete(0, "end")

        def _src_remove():
            sel = src_lb.curselection()
            for i in reversed(sel):
                src_lb.delete(i)

        _btn(src_btns, "Adicionar", _src_add).pack(side="left", padx=(0, 4))
        _btn(src_btns, "Remover selecionado", _src_remove).pack(side="left")

        _label(4, "include")
        include_var = tk.StringVar()
        tk.Entry(
            rp,
            textvariable=include_var,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            insertbackground=COLORS["ink"],
            relief="flat",
            font=FONT_MONO,
            bd=4,
        ).grid(row=4, column=1, sticky="ew", pady=3)
        tk.Label(
            rp,
            text="(termos separados por vírgula)",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).grid(row=5, column=1, sticky="w")

        _label(6, "exclude")
        exclude_var = tk.StringVar()
        tk.Entry(
            rp,
            textvariable=exclude_var,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            insertbackground=COLORS["ink"],
            relief="flat",
            font=FONT_MONO,
            bd=4,
        ).grid(row=6, column=1, sticky="ew", pady=3)
        tk.Label(
            rp,
            text="(termos separados por vírgula)",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).grid(row=7, column=1, sticky="w")

        _label(8, "prefer_validated")
        pv_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            rp,
            variable=pv_var,
            text="Preferir streams validados",
            bg=COLORS["panel"],
            fg=COLORS["ink"],
            selectcolor=COLORS["panel_alt"],
            activebackground=COLORS["panel"],
            activeforeground=COLORS["ink"],
            font=FONT_MICRO,
        ).grid(row=8, column=1, sticky="w", pady=3)

        _label(9, "max_entries")
        max_var = tk.IntVar(value=0)
        tk.Spinbox(
            rp,
            from_=0,
            to=99999,
            textvariable=max_var,
            width=8,
            bg=COLORS["panel_alt"],
            fg=COLORS["ink"],
            insertbackground=COLORS["ink"],
            relief="flat",
            font=FONT_MONO,
            buttonbackground=COLORS["panel_high"],
        ).grid(row=9, column=1, sticky="w", pady=3)
        tk.Label(
            rp,
            text="(0 = sem limite)",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
        ).grid(row=10, column=1, sticky="w")

        # form action row
        form_btns = tk.Frame(rp, bg=COLORS["panel"])
        form_btns.grid(row=11, column=0, columnspan=2, sticky="ew", pady=(12, 0))

        # ---- helpers
        def _parse_csv(s: str) -> list[str]:
            return [x.strip() for x in s.split(",") if x.strip()]

        def _join_csv(lst: list) -> str:
            return ", ".join(lst)

        def _load_form(p: dict):
            slug_var.set(p.get("slug", ""))
            title_var.set(p.get("title", ""))
            desc_text.delete("1.0", "end")
            desc_text.insert("1.0", p.get("description", ""))
            src_lb.delete(0, "end")
            for s in p.get("sources", []):
                src_lb.insert("end", s)
            include_var.set(_join_csv(p.get("include", [])))
            exclude_var.set(_join_csv(p.get("exclude", [])))
            pv_var.set(bool(p.get("prefer_validated", True)))
            max_var.set(int(p.get("max_entries", 0)))

        def _collect_form() -> dict:
            return {
                "slug": slug_var.get().strip(),
                "title": title_var.get().strip(),
                "description": desc_text.get("1.0", "end").strip(),
                "sources": list(src_lb.get(0, "end")),
                "include": _parse_csv(include_var.get()),
                "exclude": _parse_csv(exclude_var.get()),
                "prefer_validated": pv_var.get(),
                "max_entries": max_var.get(),
            }

        def _refresh_listbox():
            lb.delete(0, "end")
            for p in state["profiles"]:
                lb.insert("end", f"  {p.get('title', p.get('slug', '?'))}")

        def _on_lb_select(event=None):
            sel = lb.curselection()
            if not sel:
                return
            idx = sel[0]
            if state["selected_idx"] >= 0 and state["selected_idx"] < len(
                state["profiles"]
            ):
                state["profiles"][state["selected_idx"]] = _collect_form()
            state["selected_idx"] = idx
            _load_form(state["profiles"][idx])

        lb.bind("<<ListboxSelect>>", _on_lb_select)

        def _new_profile():
            if state["selected_idx"] >= 0 and state["selected_idx"] < len(
                state["profiles"]
            ):
                state["profiles"][state["selected_idx"]] = _collect_form()
            p = {
                "slug": "novo-perfil",
                "title": "Novo perfil",
                "description": "",
                "sources": [],
                "include": [],
                "exclude": [],
                "prefer_validated": True,
                "max_entries": 0,
            }
            state["profiles"].append(p)
            _refresh_listbox()
            lb.selection_clear(0, "end")
            lb.selection_set("end")
            lb.see("end")
            state["selected_idx"] = len(state["profiles"]) - 1
            _load_form(p)

        def _duplicate_profile():
            if state["selected_idx"] < 0:
                return
            if state["selected_idx"] < len(state["profiles"]):
                state["profiles"][state["selected_idx"]] = _collect_form()
            p = dict(state["profiles"][state["selected_idx"]])
            p["slug"] = p.get("slug", "perfil") + "-copia"
            p["title"] = p.get("title", "Perfil") + " (cópia)"
            state["profiles"].append(p)
            _refresh_listbox()
            lb.selection_clear(0, "end")
            lb.selection_set("end")
            lb.see("end")
            state["selected_idx"] = len(state["profiles"]) - 1
            _load_form(p)

        def _delete_profile():
            idx = state["selected_idx"]
            if idx < 0 or idx >= len(state["profiles"]):
                return
            name = state["profiles"][idx].get(
                "title", state["profiles"][idx].get("slug", "?")
            )
            if not messagebox.askyesno("Confirmar", f"Remover perfil '{name}'?"):
                return
            state["profiles"].pop(idx)
            state["selected_idx"] = -1
            _refresh_listbox()
            if state["profiles"]:
                new_idx = min(idx, len(state["profiles"]) - 1)
                lb.selection_set(new_idx)
                state["selected_idx"] = new_idx
                _load_form(state["profiles"][new_idx])

        def _move_up():
            idx = state["selected_idx"]
            if idx <= 0:
                return
            if idx < len(state["profiles"]):
                state["profiles"][idx] = _collect_form()
            state["profiles"][idx], state["profiles"][idx - 1] = (
                state["profiles"][idx - 1],
                state["profiles"][idx],
            )
            state["selected_idx"] = idx - 1
            _refresh_listbox()
            lb.selection_clear(0, "end")
            lb.selection_set(idx - 1)
            lb.see(idx - 1)

        def _move_down():
            idx = state["selected_idx"]
            if idx < 0 or idx >= len(state["profiles"]) - 1:
                return
            if idx < len(state["profiles"]):
                state["profiles"][idx] = _collect_form()
            state["profiles"][idx], state["profiles"][idx + 1] = (
                state["profiles"][idx + 1],
                state["profiles"][idx],
            )
            state["selected_idx"] = idx + 1
            _refresh_listbox()
            lb.selection_clear(0, "end")
            lb.selection_set(idx + 1)
            lb.see(idx + 1)

        def _save_profiles():
            if state["selected_idx"] >= 0 and state["selected_idx"] < len(
                state["profiles"]
            ):
                state["profiles"][state["selected_idx"]] = _collect_form()
            # strip empty optional fields to keep JSON tidy
            out = []
            for p in state["profiles"]:
                entry: dict = {"slug": p.get("slug", ""), "title": p.get("title", "")}
                if p.get("description"):
                    entry["description"] = p["description"]
                if p.get("sources"):
                    entry["sources"] = p["sources"]
                if p.get("include"):
                    entry["include"] = p["include"]
                if p.get("exclude"):
                    entry["exclude"] = p["exclude"]
                entry["prefer_validated"] = bool(p.get("prefer_validated", True))
                entry["max_entries"] = int(p.get("max_entries", 0))
                out.append(entry)
            try:
                PROFILES_PATH.write_text(
                    json.dumps(out, ensure_ascii=False, indent=4) + "\n",
                    encoding="utf-8",
                )
                self._log(f"profiles.json salvo — {len(out)} perfis.", tag="ok")
                # refresh raw config editor if open
                if "profiles" in self._config_editors:
                    self._reload_config_editor("profiles")
            except Exception as exc:
                messagebox.showerror(
                    "Erro ao salvar",
                    str(exc),
                    parent=self._settings_window or self.root,
                )

        def _reload_profiles():
            try:
                raw = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
                if not isinstance(raw, list):
                    raise ValueError("JSON raiz deve ser uma lista")
                state["profiles"] = raw
                state["selected_idx"] = -1
                _refresh_listbox()
                _load_form({})
                self._log("profiles.json recarregado.", tag="dim")
            except Exception as exc:
                messagebox.showerror("Erro ao carregar", str(exc))

        # list panel buttons
        _btn(btns_lp, "Novo", _new_profile, accent=True).pack(side="left", padx=(0, 4))
        _btn(btns_lp, "Duplicar", _duplicate_profile).pack(side="left", padx=(0, 4))
        _btn(btns_lp, "▲", _move_up).pack(side="left", padx=(0, 2))
        _btn(btns_lp, "▼", _move_down).pack(side="left", padx=(0, 4))
        _btn(btns_lp, "Remover", _delete_profile).pack(side="left")

        # form buttons
        _btn(form_btns, "Salvar JSON", _save_profiles, accent=True).pack(
            side="left", padx=(0, 8)
        )
        _btn(form_btns, "Recarregar", _reload_profiles).pack(side="left")

        # initial load
        _reload_profiles()

    def _build_config_tab(
        self, notebook: ttk.Notebook, key: str, path: Path, description: str
    ) -> None:
        tab = tk.Frame(notebook, bg=COLORS["panel"])
        notebook.add(tab, text=path.name)

        header = tk.Frame(tab, bg=COLORS["panel"])
        header.pack(fill="x", padx=16, pady=(16, 10))
        tk.Label(
            header,
            text=path.name,
            bg=COLORS["panel"],
            fg=COLORS["ink"],
            font=("Chivo", 14, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text=f"{description}\n{path}",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=FONT_MICRO,
            justify="left",
            wraplength=980,
        ).pack(anchor="w", pady=(4, 0))

        actions = tk.Frame(tab, bg=COLORS["panel"])
        actions.pack(fill="x", padx=16, pady=(0, 10))
        tk.Button(
            actions,
            text="Salvar",
            command=partial(self._save_config_editor, key),
            bg=COLORS["accent"],
            fg=COLORS["accent_ink"],
            activebackground=COLORS["accent_soft"],
            activeforeground=COLORS["accent_ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_UI_BOLD,
            padx=14,
            pady=8,
        ).pack(side="left")
        tk.Button(
            actions,
            text="Recarregar",
            command=partial(self._reload_config_editor, key),
            bg=COLORS["panel_alt"],
            fg=COLORS["ink_dim"],
            activebackground=COLORS["panel_high"],
            activeforeground=COLORS["ink"],
            relief="flat",
            borderwidth=0,
            font=FONT_MICRO,
            padx=12,
            pady=8,
        ).pack(side="left", padx=6)

        editor_wrap = tk.Frame(
            tab,
            bg=COLORS["panel_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        editor_wrap.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        editor_wrap.rowconfigure(0, weight=1)
        editor_wrap.columnconfigure(0, weight=1)

        editor = tk.Text(
            editor_wrap,
            bg=COLORS["bg"],
            fg=COLORS["ink_dim"],
            insertbackground=COLORS["ink"],
            selectbackground=COLORS["accent"],
            selectforeground=COLORS["accent_ink"],
            relief="flat",
            borderwidth=0,
            padx=14,
            pady=12,
            wrap="none",
            font=FONT_MONO,
        )
        editor.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(editor_wrap, orient="vertical", command=editor.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        editor.configure(yscrollcommand=scroll.set)

        self._config_editors[key] = editor
        self._reload_config_editor(key)

    def _reload_config_editor(self, key: str) -> None:
        editor = self._config_editors.get(key)
        path = self._config_paths[key]
        if not editor:
            return
        content = path.read_text(encoding="utf-8") if path.exists() else ""
        editor.delete("1.0", "end")
        editor.insert("1.0", content)

    def _save_config_editor(self, key: str) -> None:
        editor = self._config_editors.get(key)
        path = self._config_paths[key]
        if not editor:
            return
        content = editor.get("1.0", "end-1c")
        try:
            if path.suffix == ".json":
                parsed = json.loads(content or "{}")
                payload = json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
            else:
                payload = content.rstrip() + "\n" if content.strip() else ""
            path.write_text(payload, encoding="utf-8")
        except json.JSONDecodeError as exc:
            messagebox.showerror(
                "JSON inválido",
                f"{path.name}: {exc}",
                parent=self._settings_window or self.root,
            )
            return
        self._log(f"Arquivo salvo: {path}", tag="ok")
        if key == "profiles":
            self._reload_config_editor(key)

    # ---- actions ----------------------------------------------------------
    def _ops(self, *args: str) -> list[str]:
        return [PY, str(OPS), *args]

    def _on_update(self) -> None:
        update = self._section("update")

        def after(_code: int):
            self._log(
                "Biblioteca atualizada. Dashboard em data/dashboard/index.html",
                tag="ok",
            )

        self._run_cmd(
            "update (fetch → merge → normalize → profiles)",
            self._ops(
                "update",
                "--workers",
                str(update.get("workers", DEFAULT_GUI_SETTINGS["update"]["workers"])),
                "--timeout",
                str(update.get("timeout", 45)),
                "--progress-every",
                str(update.get("progress_every", 25)),
                "--limit",
                str(update.get("limit", 0)),
            ),
            env=self._proxy_env() or None,
            on_done=after,
        )

    def _on_validate(self) -> None:
        validate = self._section("validate")
        self._run_cmd(
            "validate",
            self._ops(
                "validate",
                "--workers",
                str(
                    validate.get("workers", DEFAULT_GUI_SETTINGS["validate"]["workers"])
                ),
                "--timeout",
                str(
                    validate.get("timeout", DEFAULT_GUI_SETTINGS["validate"]["timeout"])
                ),
                "--progress-every",
                str(validate.get("progress_every", 50)),
                "--limit",
                str(validate.get("limit", 0)),
            ),
            env=self._proxy_env() or None,
        )

    def _on_full_validation(self) -> None:
        full = self._section("full_validation")
        self._run_cmd(
            "full-validation",
            self._ops(
                "full-validation",
                "--workers",
                str(
                    full.get(
                        "workers", DEFAULT_GUI_SETTINGS["full_validation"]["workers"]
                    )
                ),
                "--timeout",
                str(
                    full.get(
                        "timeout", DEFAULT_GUI_SETTINGS["full_validation"]["timeout"]
                    )
                ),
                "--progress-every",
                str(full.get("progress_every", 50)),
                "--input",
                str(
                    full.get("input", ROOT / "playlists" / "current" / "normalized.m3u")
                ),
            ),
        )

    def _on_daily(self) -> None:
        self._run_cmd("daily", self._ops("daily"), env=self._proxy_env() or None)

    def _on_dashboard(self) -> None:
        def after(code: int):
            if code == 0:
                self._log(f"Dashboard: {ROOT / 'data/dashboard/index.html'}", tag="ok")

        self._run_cmd("dashboard", self._ops("dashboard"), on_done=after)

    def _on_stats(self) -> None:
        self._run_cmd("stats", self._ops("stats"))

    @staticmethod
    def _port_in_use(port: int) -> bool:
        """Return True if the given TCP port on 127.0.0.1 is already bound."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(("127.0.0.1", port)) == 0

    def _on_serve_toggle(self) -> None:
        server_url = self._server_url()
        # If we already own a server process, stop it.
        if self._server_proc and self._server_proc.poll() is None:
            try:
                os.killpg(os.getpgid(self._server_proc.pid), signal.SIGTERM)
                self._log("Servidor encerrado.", tag="warn")
            except (ProcessLookupError, OSError):
                pass
            self._server_proc = None
            self._refresh_status()
            return

        # If we don't own a server, check whether the port is already in use
        # (e.g. Electron started it). If so, surface a clear message instead of
        # failing silently in the log.
        port = self._control_room_port()
        if self._port_in_use(port):
            self._log(
                f"Porta {port} já em uso (provavelmente pelo app Electron). "
                f"O Streamworks já está acessível em {server_url}.",
                tag="warn",
            )
            if messagebox.askyesno(
                "Servidor já ativo",
                f"A porta {port} já está ocupada — o Streamworks provavelmente "
                f"já roda via o app Electron.\n\nDeseja abrir {server_url} no navegador?",
            ):
                self._on_open_browser()
            return

        if not SERVER.exists():
            self._log("control_room_server.py nao encontrado.", tag="bad")
            return
        try:
            # Herda o proxy configurado (HTTP/SOCKS/Tor) para que o HLS proxy
            # reverso e o fetch de logo do servidor também saiam pela mesma rede;
            # sem isso o control_room vazaria o IP real mesmo com Tor ativo.
            server_env = {**os.environ, **self._proxy_env()}
            self._server_proc = subprocess.Popen(
                [
                    PY,
                    str(SERVER),
                    "--host",
                    self._control_room_host(),
                    "--port",
                    str(port),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=server_env,
            )
            self._log(f"Streamworks online em {server_url}", tag="ok")
            self._refresh_status()
            if messagebox.askyesno(
                "Streamworks",
                f"Servidor iniciado em {server_url}\\n\\nAbrir no navegador agora?",
            ):
                self._on_open_browser()
        except Exception as exc:
            self._log(f"Falha ao iniciar servidor: {exc}", tag="bad")

    def _on_open_browser(self) -> None:
        server_url = self._server_url()
        # if server not up, still open dashboard file
        if self._server_proc and self._server_proc.poll() is None:
            webbrowser.open(server_url)
            self._log(f"Navegador aberto em {server_url}", tag="ok")
        else:
            dash = ROOT / "data" / "dashboard" / "index.html"
            if dash.exists():
                webbrowser.open(dash.as_uri())
                self._log(
                    "Servidor offline — abrindo index.html diretamente no navegador.",
                    tag="warn",
                )
            else:
                messagebox.showwarning(
                    "Sem dashboard",
                    "Rode 'Regenerar dashboard' ou 'Atualizar listas' primeiro.",
                )

    def _on_play_url(self) -> None:
        url = simpledialog.askstring(
            "Abrir stream", "Cole a URL m3u8/HTTP:", parent=self.root
        )
        if not url:
            return
        title = (
            simpledialog.askstring(
                "Titulo do canal",
                "Nome do canal:",
                initialvalue="Canal",
                parent=self.root,
            )
            or "Canal"
        )
        try:
            launch_player(url.strip(), "mpv", title)
            self._log(f"mpv aberto em: {title}", tag="ok")
        except FileNotFoundError as exc:
            self._log(str(exc), tag="bad")
        except Exception as exc:
            self._log(f"Falha ao abrir mpv: {exc}", tag="bad")

    def _on_kodi(self) -> None:
        try:
            result = launch_kodi()
            self._log(
                f"Kodi pronto para {result['playlist']} ({result['kodi']}).",
                tag="ok",
            )
        except FileNotFoundError as exc:
            self._log(str(exc), tag="warn")
        except Exception as exc:
            self._log(f"Falha no Kodi: {exc}", tag="bad")

    # ---- status refresh ---------------------------------------------------
    def _refresh_status(self) -> None:
        server_url = self._server_url()
        # server dot
        if self._server_proc and self._server_proc.poll() is None:
            self._srv_dot.delete("all")
            self._srv_dot.create_oval(1, 1, 9, 9, fill=COLORS["good"], outline="")
            self._srv_label.configure(
                text=f"servidor online ({server_url})", fg=COLORS["good"]
            )
        else:
            self._srv_dot.delete("all")
            self._srv_dot.create_oval(1, 1, 9, 9, fill=COLORS["muted"], outline="")
            self._srv_label.configure(
                text=f"servidor offline ({server_url})", fg=COLORS["muted"]
            )

        # stat cards from data/dashboard/latest.json if present
        latest = ROOT / "data" / "dashboard" / "latest.json"
        try:
            if latest.exists():
                data = json.loads(latest.read_text(encoding="utf-8"))
                metrics = data.get("metrics", {})
                self.stat_vars["sources"].set(
                    f"{metrics.get('sources_total', 0):,}".replace(",", ".")
                )
                self.stat_vars["master"].set(
                    f"{metrics.get('merged_entries', 0):,}".replace(",", ".")
                )
                self.stat_vars["validated"].set(
                    f"{metrics.get('validated_entries', 0):,}".replace(",", ".")
                )
                self.stat_vars["profiles"].set(str(metrics.get("profiles_total", 0)))
            else:
                for key in self.stat_vars:
                    self.stat_vars[key].set("—")
        except Exception:
            pass

    # ---- lifecycle --------------------------------------------------------
    def _on_close(self) -> None:
        # don't orphan the server if the GUI owns it
        if self._server_proc and self._server_proc.poll() is None:
            try:
                os.killpg(os.getpgid(self._server_proc.pid), signal.SIGTERM)
            except (ProcessLookupError, OSError):
                pass
        self.root.destroy()


def main() -> int:
    if not have_gui():
        print(
            "Sem DISPLAY/WAYLAND — rode o GUI dentro da sessao grafica.",
            file=sys.stderr,
        )
        return 1
    # make the module importable siblings
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    # apply palette before building any widgets
    try:
        raw = json.loads(GUI_SETTINGS_FILE.read_text(encoding="utf-8"))
        _apply_palette(raw.get("theme", "dark"))
    except Exception:
        pass
    root = tk.Tk()
    IptvGUI(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
