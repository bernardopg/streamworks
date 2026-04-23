#!/usr/bin/env python3
"""IPTV Control Room — desktop GUI.

Pure-Python Tk application that replaces the old shell/zenity launcher.
It exposes the same actions (update, validate, serve, Kodi, play)
through a polished dark interface, runs long-running commands in a
worker thread, and streams their output into an integrated log pane so
the operator never has to juggle terminals.

The GUI is intentionally self-contained — it can launch the web server,
open the browser-based control room, or play an ad-hoc URL via mpv, all
without shelling out to auxiliary scripts beyond what Python itself
provides.
"""
from __future__ import annotations

import os
import queue
import shlex
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Callable, Iterable

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable or "python3"
OPS = ROOT / "src" / "iptv_ops.py"
PIPELINE = ROOT / "src" / "iptv_pipeline.py"
SERVER = ROOT / "src" / "control_room_server.py"

from iptv_ops import launch_kodi, launch_player  # noqa: E402

# --------------------------------------------------------------------------- theme
COLORS = {
    "bg":          "#0b0e14",
    "panel":       "#131a29",
    "panel_alt":   "#1a2235",
    "panel_high":  "#212b42",
    "line":        "#253047",
    "line_strong": "#334060",
    "ink":         "#e7ecf5",
    "ink_dim":     "#b6c0d4",
    "muted":       "#8794ac",
    "accent":      "#ff9557",
    "accent_soft": "#ff7a2a",
    "accent_ink":  "#0b0e14",
    "good":        "#4ade80",
    "warn":        "#f4c261",
    "bad":         "#ef4444",
    "chip":        "#1f2a40",
}
FONT_UI    = ("Inter", 10)
FONT_UI_BOLD = ("Inter", 10, "bold")
FONT_HEAD  = ("Chivo", 18, "bold")
FONT_SUB   = ("Inter", 11)
FONT_MONO  = ("JetBrains Mono", 9)
FONT_MICRO = ("Inter", 9)

SERVER_HOST = "127.0.0.1"
SERVER_PORT = 8472
SERVER_URL  = f"http://{SERVER_HOST}:{SERVER_PORT}/"


# --------------------------------------------------------------------------- theming
def apply_theme(root: tk.Tk) -> None:
    root.configure(bg=COLORS["bg"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    base_opts = dict(background=COLORS["bg"], foreground=COLORS["ink"],
                     fieldbackground=COLORS["panel_alt"],
                     lightcolor=COLORS["line"], darkcolor=COLORS["line"],
                     bordercolor=COLORS["line"], troughcolor=COLORS["panel"])
    style.configure("TFrame", background=COLORS["bg"])
    style.configure("Panel.TFrame", background=COLORS["panel"])
    style.configure("PanelAlt.TFrame", background=COLORS["panel_alt"])
    style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["ink"], font=FONT_UI)
    style.configure("Panel.TLabel", background=COLORS["panel"], foreground=COLORS["ink"], font=FONT_UI)
    style.configure("Head.TLabel", background=COLORS["bg"], foreground=COLORS["ink"], font=FONT_HEAD)
    style.configure("Sub.TLabel", background=COLORS["bg"], foreground=COLORS["ink_dim"], font=FONT_SUB)
    style.configure("Muted.TLabel", background=COLORS["bg"], foreground=COLORS["muted"], font=FONT_MICRO)
    style.configure("PanelMuted.TLabel", background=COLORS["panel"], foreground=COLORS["muted"], font=FONT_MICRO)
    style.configure("Eyebrow.TLabel", background=COLORS["bg"], foreground=COLORS["accent"], font=("Inter", 9, "bold"))
    style.configure("Stat.TLabel", background=COLORS["panel_alt"], foreground=COLORS["ink"], font=("Chivo", 18, "bold"))
    style.configure("StatSub.TLabel", background=COLORS["panel_alt"], foreground=COLORS["muted"], font=FONT_MICRO)

    style.configure("Accent.TButton", background=COLORS["accent"], foreground=COLORS["accent_ink"],
                    font=FONT_UI_BOLD, padding=(18, 10), relief="flat", borderwidth=0)
    style.map("Accent.TButton",
              background=[("active", COLORS["accent_soft"]), ("disabled", COLORS["panel_alt"])],
              foreground=[("disabled", COLORS["muted"])])

    style.configure("Ghost.TButton", background=COLORS["panel_alt"], foreground=COLORS["ink"],
                    font=FONT_UI, padding=(14, 9), relief="flat", borderwidth=1)
    style.map("Ghost.TButton",
              background=[("active", COLORS["panel_high"])],
              bordercolor=[("active", COLORS["accent"])])

    style.configure("Card.TButton", background=COLORS["panel"], foreground=COLORS["ink"],
                    font=FONT_UI_BOLD, padding=(14, 13), relief="flat", borderwidth=1,
                    anchor="w")
    style.map("Card.TButton",
              background=[("active", COLORS["panel_high"])],
              bordercolor=[("active", COLORS["accent"])])

    style.configure("TEntry", fieldbackground=COLORS["panel_alt"], foreground=COLORS["ink"],
                    insertcolor=COLORS["ink"], bordercolor=COLORS["line"], padding=6)
    style.map("TEntry",
              fieldbackground=[("focus", COLORS["panel_high"])],
              bordercolor=[("focus", COLORS["accent"])])

    style.configure("TCombobox", fieldbackground=COLORS["panel_alt"], background=COLORS["panel_alt"],
                    foreground=COLORS["ink"], arrowcolor=COLORS["ink_dim"])
    style.map("TCombobox", fieldbackground=[("readonly", COLORS["panel_alt"])])

    style.configure("Horizontal.TProgressbar", background=COLORS["accent"], troughcolor=COLORS["panel_alt"],
                    bordercolor=COLORS["line"], lightcolor=COLORS["accent"], darkcolor=COLORS["accent_soft"])

    # scrollbars
    style.configure("Vertical.TScrollbar", background=COLORS["panel_alt"],
                    troughcolor=COLORS["bg"], bordercolor=COLORS["bg"],
                    arrowcolor=COLORS["muted"])
    style.map("Vertical.TScrollbar", background=[("active", COLORS["panel_high"])])


# --------------------------------------------------------------------------- helpers
def have_gui() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def run_detached(cmd: list[str], env: dict | None = None) -> subprocess.Popen:
    kwargs: dict = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        stdin=subprocess.DEVNULL, start_new_session=True)
    if env:
        kwargs["env"] = {**os.environ, **env}
    return subprocess.Popen(cmd, **kwargs)


# --------------------------------------------------------------------------- main window
class IptvGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("IPTV Control Room")
        self.root.geometry("1180x760")
        self.root.minsize(920, 620)
        apply_theme(root)

        self._q: queue.Queue[tuple[str, str]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._worker_proc: subprocess.Popen | None = None
        self._server_proc: subprocess.Popen | None = None

        self._build_layout()
        self._tick_queue()
        self._refresh_status()
        # polite greeting
        self._log("IPTV Control Room pronto.", tag="ok")
        if not (OPS.exists() and PIPELINE.exists() and SERVER.exists()):
            self._log("Aviso: ops/pipeline/servidor nao encontrados — verifique src/", tag="warn")

        root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---- layout -----------------------------------------------------------
    def _build_layout(self) -> None:
        outer = ttk.Frame(self.root, style="TFrame", padding=(18, 16))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.columnconfigure(1, weight=3)
        outer.rowconfigure(1, weight=1)

        # top bar -------------------------------------------------------
        top = ttk.Frame(outer, style="Panel.TFrame", padding=(16, 12))
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        top.columnconfigure(1, weight=1)
        brand = tk.Frame(top, bg=COLORS["panel"])
        brand.grid(row=0, column=0, sticky="w")
        self._make_brand_mark(brand).pack(side="left", padx=(0, 10))
        brandtext = tk.Frame(brand, bg=COLORS["panel"])
        brandtext.pack(side="left", anchor="w")
        tk.Label(brandtext, text="IPTV CONTROL ROOM",
                 bg=COLORS["panel"], fg=COLORS["ink"], font=("Chivo", 12, "bold")).pack(anchor="w")
        tk.Label(brandtext, text="Broadcast desk — local workspace",
                 bg=COLORS["panel"], fg=COLORS["muted"], font=FONT_MICRO).pack(anchor="w", pady=(2, 0))

        self.status_bar = tk.Frame(top, bg=COLORS["panel"])
        self.status_bar.grid(row=0, column=1, sticky="e")
        self._build_status_bar(self.status_bar)

        # left sidebar -------------------------------------------------
        sidebar = ttk.Frame(outer, style="Panel.TFrame", padding=(14, 14))
        sidebar.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        sidebar.columnconfigure(0, weight=1)

        ttk.Label(sidebar, text="AÇÕES", style="Eyebrow.TLabel",
                  background=COLORS["panel"]).grid(row=0, column=0, sticky="w")
        ttk.Label(sidebar, text="Pipeline e rotina",
                  background=COLORS["panel"], foreground=COLORS["ink"],
                  font=("Chivo", 14, "bold")).grid(row=1, column=0, sticky="w", pady=(2, 10))

        action_defs: list[tuple[str, str, Callable, str]] = [
            ("Update lists",         "Baixa, unifica e normaliza (fetch + merge + normalize + profiles)",
                self._on_update,   "accent"),
            ("Validate streams",     "Valida toda a biblioteca e regenera funcional + perfis + dashboard",
                self._on_validate, "ghost"),
            ("Daily refresh",        "Pipeline diario completo (discover → fetch → validate → archive)",
                self._on_daily,    "ghost"),
            ("Rebuild dashboard",    "Regenera data/dashboard/index.html a partir dos reports atuais",
                self._on_dashboard, "ghost"),
        ]
        for i, (label, hint, cb, kind) in enumerate(action_defs, start=2):
            self._action_card(sidebar, label, hint, cb, primary=(kind == "accent")).grid(
                row=i, column=0, sticky="ew", pady=4)

        sep = tk.Frame(sidebar, bg=COLORS["line"], height=1)
        sep.grid(row=10, column=0, sticky="ew", pady=(14, 10))

        ttk.Label(sidebar, text="CONTROL ROOM", style="Eyebrow.TLabel",
                  background=COLORS["panel"]).grid(row=11, column=0, sticky="w")
        ttk.Label(sidebar, text="Playback e web",
                  background=COLORS["panel"], foreground=COLORS["ink"],
                  font=("Chivo", 14, "bold")).grid(row=12, column=0, sticky="w", pady=(2, 10))

        playback_defs: list[tuple[str, str, Callable, str]] = [
            ("Iniciar web control room", "Sobe o servidor local em 127.0.0.1:8472 com proxy HLS e ponte mpv",
                self._on_serve_toggle, "accent"),
            ("Abrir no navegador",       "Abre a URL do control room no navegador padrao do sistema",
                self._on_open_browser, "ghost"),
            ("Abrir playlist em mpv",    "Cola uma URL .m3u8/HTTP e roda em mpv fullscreen",
                self._on_play_url,     "ghost"),
            ("Abrir Kodi (IPTV Simple)", "Configura o addon Kodi com playlists/current/functional.m3u",
                self._on_kodi,         "ghost"),
        ]
        for i, (label, hint, cb, kind) in enumerate(playback_defs, start=13):
            self._action_card(sidebar, label, hint, cb, primary=(kind == "accent")).grid(
                row=i, column=0, sticky="ew", pady=4)

        self._serve_card: ttk.Button  # set later by _action_card pattern
        # quick-access footer
        foot = tk.Frame(sidebar, bg=COLORS["panel"])
        foot.grid(row=30, column=0, sticky="ew", pady=(14, 0))
        tk.Button(foot, text="Limpar log", command=self._clear_log,
                  bg=COLORS["panel_alt"], fg=COLORS["ink_dim"], activebackground=COLORS["panel_high"],
                  activeforeground=COLORS["ink"], relief="flat", borderwidth=0,
                  font=FONT_MICRO, padx=12, pady=6).pack(side="left")
        tk.Button(foot, text="Stats (JSON)", command=self._on_stats,
                  bg=COLORS["panel_alt"], fg=COLORS["ink_dim"], activebackground=COLORS["panel_high"],
                  activeforeground=COLORS["ink"], relief="flat", borderwidth=0,
                  font=FONT_MICRO, padx=12, pady=6).pack(side="left", padx=6)
        tk.Button(foot, text="Cancelar tarefa", command=self._cancel_worker,
                  bg=COLORS["panel_alt"], fg=COLORS["bad"], activebackground=COLORS["panel_high"],
                  activeforeground=COLORS["bad"], relief="flat", borderwidth=0,
                  font=FONT_MICRO, padx=12, pady=6).pack(side="right")

        # right workspace ---------------------------------------------
        right = ttk.Frame(outer, style="Panel.TFrame", padding=(16, 14))
        right.grid(row=1, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)

        header = tk.Frame(right, bg=COLORS["panel"])
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        tk.Label(header, text="WORKSPACE", bg=COLORS["panel"], fg=COLORS["accent"],
                 font=("Inter", 9, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(header, text="Pipeline em tempo real",
                 bg=COLORS["panel"], fg=COLORS["ink"], font=("Chivo", 16, "bold")
                 ).grid(row=1, column=0, sticky="w")
        tk.Label(header, text="Acione um cartao ao lado e acompanhe aqui. Use Cancelar para matar tarefas em curso.",
                 bg=COLORS["panel"], fg=COLORS["muted"], font=FONT_MICRO, wraplength=780, justify="left"
                 ).grid(row=2, column=0, sticky="w", pady=(2, 0))

        # stat strip
        stats = tk.Frame(right, bg=COLORS["panel"])
        stats.grid(row=1, column=0, sticky="ew", pady=(14, 12))
        self.stat_vars: dict[str, tk.StringVar] = {}
        for idx, (key, label) in enumerate([
            ("sources",     "Fontes"),
            ("master",      "Entradas no master"),
            ("validated",   "Links aprovados"),
            ("profiles",    "Perfis ativos"),
        ]):
            var = tk.StringVar(value="—")
            card = tk.Frame(stats, bg=COLORS["panel_alt"], highlightthickness=1,
                            highlightbackground=COLORS["line"], padx=14, pady=12)
            card.grid(row=0, column=idx, sticky="nsew", padx=(0 if idx == 0 else 8, 0))
            stats.columnconfigure(idx, weight=1)
            tk.Label(card, textvariable=var, bg=COLORS["panel_alt"], fg=COLORS["ink"],
                     font=("Chivo", 20, "bold"), anchor="w").pack(anchor="w")
            tk.Label(card, text=label, bg=COLORS["panel_alt"], fg=COLORS["muted"],
                     font=FONT_MICRO, anchor="w").pack(anchor="w")
            self.stat_vars[key] = var

        # log pane
        logwrap = tk.Frame(right, bg=COLORS["panel"], highlightthickness=1,
                           highlightbackground=COLORS["line"])
        logwrap.grid(row=2, column=0, sticky="nsew")
        logwrap.rowconfigure(0, weight=1)
        logwrap.columnconfigure(0, weight=1)

        self.log = tk.Text(logwrap, bg=COLORS["bg"], fg=COLORS["ink_dim"],
                           insertbackground=COLORS["ink"],
                           selectbackground=COLORS["accent"], selectforeground=COLORS["accent_ink"],
                           relief="flat", borderwidth=0, padx=14, pady=12,
                           wrap="word", font=FONT_MONO, state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(logwrap, orient="vertical", command=self.log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)
        for tag, color in (
            ("ok",   COLORS["good"]),
            ("warn", COLORS["warn"]),
            ("bad",  COLORS["bad"]),
            ("info", COLORS["accent"]),
            ("dim",  COLORS["muted"]),
        ):
            self.log.tag_configure(tag, foreground=color)

        # status footer
        statusbar = tk.Frame(right, bg=COLORS["panel"])
        statusbar.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.status_var = tk.StringVar(value="Ocioso.")
        tk.Label(statusbar, textvariable=self.status_var, bg=COLORS["panel"], fg=COLORS["muted"],
                 font=FONT_MICRO, anchor="w").pack(side="left")
        self.progress = ttk.Progressbar(statusbar, mode="indeterminate", length=160)
        # shown only while worker runs

    def _make_brand_mark(self, parent: tk.Widget) -> tk.Canvas:
        c = tk.Canvas(parent, width=34, height=34, bg=COLORS["panel"],
                      highlightthickness=0, bd=0)
        # soft amber square
        c.create_rectangle(1, 1, 33, 33, fill=COLORS["accent_soft"], outline="")
        c.create_rectangle(7, 7, 27, 27, fill=COLORS["bg"], outline="")
        # play triangle
        c.create_polygon(13, 11, 13, 23, 23, 17, fill=COLORS["accent"], outline="")
        return c

    def _build_status_bar(self, parent: tk.Frame) -> None:
        for widget in parent.winfo_children():
            widget.destroy()
        self._srv_dot = tk.Canvas(parent, width=10, height=10, bg=COLORS["panel"], highlightthickness=0, bd=0)
        self._srv_dot.pack(side="left", padx=(0, 6))
        self._srv_dot.create_oval(1, 1, 9, 9, fill=COLORS["muted"], outline="")
        self._srv_label = tk.Label(parent, text="servidor offline", bg=COLORS["panel"], fg=COLORS["muted"], font=FONT_MICRO)
        self._srv_label.pack(side="left", padx=(0, 14))

        tk.Label(parent, text=" · ", bg=COLORS["panel"], fg=COLORS["line_strong"], font=FONT_MICRO).pack(side="left")
        tk.Label(parent, text=f"workspace: {ROOT}", bg=COLORS["panel"], fg=COLORS["muted"],
                 font=FONT_MICRO).pack(side="left", padx=(6, 0))

    def _action_card(self, parent: tk.Widget, label: str, hint: str,
                     cmd: Callable, *, primary: bool = False) -> tk.Frame:
        bg = COLORS["accent"] if primary else COLORS["panel_alt"]
        fg = COLORS["accent_ink"] if primary else COLORS["ink"]
        hint_fg = "#000000" if primary else COLORS["muted"]

        card = tk.Frame(parent, bg=bg, highlightthickness=1,
                        highlightbackground=COLORS["accent"] if primary else COLORS["line"],
                        cursor="hand2")
        inner = tk.Frame(card, bg=bg, padx=14, pady=11)
        inner.pack(fill="both", expand=True)
        lbl = tk.Label(inner, text=label, bg=bg, fg=fg,
                       font=("Inter", 11, "bold"), anchor="w", justify="left")
        lbl.pack(anchor="w")
        sub = tk.Label(inner, text=hint, bg=bg, fg=hint_fg,
                       font=FONT_MICRO, anchor="w", justify="left", wraplength=260)
        sub.pack(anchor="w", pady=(4, 0))

        def _click(_event=None):
            cmd()

        def _enter(_e):
            new_bg = COLORS["accent_soft"] if primary else COLORS["panel_high"]
            card.configure(highlightbackground=COLORS["accent"])
            for w in (card, inner, lbl, sub):
                try:
                    w.configure(bg=new_bg)
                except tk.TclError:
                    pass

        def _leave(_e):
            for w in (card, inner, lbl, sub):
                try:
                    w.configure(bg=bg)
                except tk.TclError:
                    pass
            card.configure(highlightbackground=COLORS["accent"] if primary else COLORS["line"])

        for w in (card, inner, lbl, sub):
            w.bind("<Button-1>", _click)
            w.bind("<Enter>", _enter)
            w.bind("<Leave>", _leave)
        return card

    # ---- log helpers ------------------------------------------------------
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

    # ---- worker management ------------------------------------------------
    def _run_cmd(self, title: str, cmd: list[str], *, env: dict | None = None,
                 on_done: Callable[[int], None] | None = None) -> None:
        if self._worker and self._worker.is_alive():
            messagebox.showinfo("Tarefa em curso",
                                "Ja existe uma tarefa rodando. Aguarde ou cancele.")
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
        try:
            while True:
                kind, payload = self._q.get_nowait()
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
                    self._refresh_status()
                elif kind == "callback":
                    cb = getattr(self, "_on_done_cb", None)
                    code = getattr(self, "_on_done_code", 0)
                    if cb:
                        try:
                            cb(code)
                        except Exception as exc:
                            self._log(f"post-tarefa falhou: {exc}", tag="bad")
                    self._on_done_cb = None
        except queue.Empty:
            pass
        self.root.after(120, self._tick_queue)

    # ---- actions ----------------------------------------------------------
    def _ops(self, *args: str) -> list[str]:
        return [PY, str(OPS), *args]

    def _on_update(self) -> None:
        def after(_code: int):
            self._log("Biblioteca atualizada. Dashboard em data/dashboard/index.html", tag="ok")
        self._run_cmd("update (fetch → merge → normalize → profiles)",
                       self._ops("update"),
                       on_done=after)

    def _on_validate(self) -> None:
        self._run_cmd("validate", self._ops("validate"))

    def _on_daily(self) -> None:
        self._run_cmd("daily", self._ops("daily"))

    def _on_dashboard(self) -> None:
        def after(code: int):
            if code == 0:
                self._log(f"Dashboard: {ROOT/'data/dashboard/index.html'}", tag="ok")
        self._run_cmd("dashboard", self._ops("dashboard"), on_done=after)

    def _on_stats(self) -> None:
        self._run_cmd("stats", self._ops("stats"))

    def _on_serve_toggle(self) -> None:
        if self._server_proc and self._server_proc.poll() is None:
            try:
                os.killpg(os.getpgid(self._server_proc.pid), signal.SIGTERM)
                self._log("Servidor encerrado.", tag="warn")
            except ProcessLookupError:
                pass
            self._server_proc = None
            self._refresh_status()
            return
        if not SERVER.exists():
            self._log("control_room_server.py nao encontrado.", tag="bad")
            return
        try:
            self._server_proc = subprocess.Popen(
                [PY, str(SERVER), "--host", SERVER_HOST, "--port", str(SERVER_PORT)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, start_new_session=True,
            )
            self._log(f"Control room online em {SERVER_URL}", tag="ok")
            self._refresh_status()
            if messagebox.askyesno("Control room",
                                    f"Servidor iniciado em {SERVER_URL}\n\nAbrir no navegador agora?"):
                self._on_open_browser()
        except Exception as exc:
            self._log(f"Falha ao iniciar servidor: {exc}", tag="bad")

    def _on_open_browser(self) -> None:
        # if server not up, still open dashboard file
        if self._server_proc and self._server_proc.poll() is None:
            webbrowser.open(SERVER_URL)
            self._log(f"Navegador aberto em {SERVER_URL}", tag="ok")
        else:
            dash = ROOT / "data" / "dashboard" / "index.html"
            if dash.exists():
                webbrowser.open(dash.as_uri())
                self._log("Servidor offline — abrindo index.html diretamente no navegador.", tag="warn")
            else:
                messagebox.showwarning("Sem dashboard",
                                       "Rode 'Rebuild dashboard' ou 'Update lists' primeiro.")

    def _on_play_url(self) -> None:
        url = simpledialog.askstring("Abrir stream",
                                      "Cole a URL m3u8/HTTP:",
                                      parent=self.root)
        if not url:
            return
        title = simpledialog.askstring("Titulo do canal",
                                        "Nome do canal:",
                                        initialvalue="Canal",
                                        parent=self.root) or "Canal"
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
        # server dot
        if self._server_proc and self._server_proc.poll() is None:
            self._srv_dot.delete("all")
            self._srv_dot.create_oval(1, 1, 9, 9, fill=COLORS["good"], outline="")
            self._srv_label.configure(text=f"servidor online ({SERVER_URL})", fg=COLORS["good"])
        else:
            self._srv_dot.delete("all")
            self._srv_dot.create_oval(1, 1, 9, 9, fill=COLORS["muted"], outline="")
            self._srv_label.configure(text="servidor offline", fg=COLORS["muted"])

        # stat cards from data/dashboard/latest.json if present
        latest = ROOT / "data" / "dashboard" / "latest.json"
        try:
            if latest.exists():
                import json
                data = json.loads(latest.read_text(encoding="utf-8"))
                metrics = data.get("metrics", {})
                self.stat_vars["sources"].set(f"{metrics.get('sources_total', 0):,}".replace(",", "."))
                self.stat_vars["master"].set(f"{metrics.get('merged_entries', 0):,}".replace(",", "."))
                self.stat_vars["validated"].set(f"{metrics.get('validated_entries', 0):,}".replace(",", "."))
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
            except ProcessLookupError:
                pass
        self.root.destroy()


def main() -> int:
    if not have_gui():
        print("Sem DISPLAY/WAYLAND — rode o GUI dentro da sessao grafica.", file=sys.stderr)
        return 1
    # make the module importable siblings
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    root = tk.Tk()
    IptvGUI(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
