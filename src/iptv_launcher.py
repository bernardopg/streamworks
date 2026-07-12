"""Top-level Streamworks launcher.

This module provides a small first-run hub for the existing IPTV surfaces:
the operational Tk GUI, the Electron desktop app, and the LAN/local web server.
It deliberately delegates to the existing root launchers instead of duplicating
their boot/build logic.
"""

from __future__ import annotations

import argparse
import os
import queue
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING, Iterable, Mapping, Sequence

if TYPE_CHECKING:
    import tkinter


APP_NAME = "Streamworks IPTV Hub"
DEFAULT_PORT = 8472


@dataclass(frozen=True)
class LaunchOption:
    """One launchable Streamworks surface."""

    key: str
    title: str
    group: str
    summary: str
    command: tuple[str, ...]
    url: str | None = None
    long_running: bool = True
    environment: Mapping[str, str] = field(default_factory=dict)

    def command_text(self) -> str:
        env = " ".join(
            f"{key}={shlex.quote(value)}"
            for key, value in sorted(self.environment.items())
        )
        command = shlex.join(self.command)
        return f"{env} {command}".strip()

    def subprocess_env(self) -> dict[str, str]:
        return {**os.environ, **self.environment}


def _is_project_root(path: Path) -> bool:
    return all(
        (path / name).is_file() for name in ("iptv", "iptv-gui", "iptv-app", "iptv-web")
    )


def project_root() -> Path:
    """Return the repository root used by root-level wrapper scripts."""

    env_root = os.environ.get("STREAMWORKS_ROOT")
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if _is_project_root(candidate):
            return candidate
        raise RuntimeError(
            f"STREAMWORKS_ROOT nao aponta para um checkout Streamworks valido: {candidate}"
        )

    here = Path(__file__).resolve()
    cwd = Path.cwd().resolve()
    candidates = (cwd, *cwd.parents, here.parent, *here.parents)
    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if _is_project_root(candidate):
            return candidate
    raise RuntimeError(
        "Checkout Streamworks nao encontrado. Execute dentro do repositorio ou defina STREAMWORKS_ROOT."
    )


def _script(root: Path, name: str) -> str:
    return str(root / name)


def launch_options(
    root: Path | None = None, port: int = DEFAULT_PORT
) -> list[LaunchOption]:
    """Return the stable, user-facing launch catalog."""

    base = root or project_root()
    web_url = f"http://127.0.0.1:{port}/app/"
    web_environment = {"IPTV_WEB_PORT": str(port)}
    return [
        LaunchOption(
            key="gui",
            title="GUI operacional",
            group="Desktop",
            summary="Tk control room para pipeline, logs, presets, automacao e config.",
            command=(_script(base, "iptv-gui"),),
        ),
        LaunchOption(
            key="app",
            title="App desktop",
            group="Desktop",
            summary="Electron/React para navegar, buscar e reproduzir canais.",
            command=(_script(base, "iptv-app"),),
        ),
        LaunchOption(
            key="web-lan",
            title="Servidor Web LAN",
            group="Server",
            summary="PWA em 0.0.0.0 para browser, iPad, iPhone e outros hosts da rede.",
            command=(_script(base, "iptv-web"),),
            url=web_url,
            environment=web_environment,
        ),
        LaunchOption(
            key="web-local",
            title="Servidor Web local",
            group="Server",
            summary="PWA restrita a 127.0.0.1 para uso no proprio desktop.",
            command=(_script(base, "iptv-web"), "--local"),
            url=web_url,
            environment=web_environment,
        ),
        LaunchOption(
            key="web-build",
            title="Servidor Web com rebuild",
            group="Server",
            summary="Forca rebuild do renderer React antes de subir a PWA na LAN.",
            command=(_script(base, "iptv-web"), "--build"),
            url=web_url,
            environment=web_environment,
        ),
        LaunchOption(
            key="cli-help",
            title="CLI / pipeline",
            group="CLI",
            summary="Mostra a ajuda do wrapper principal ./iptv para operacao granular.",
            command=(_script(base, "iptv"), "--help"),
            long_running=False,
        ),
    ]


def find_option(
    key: str, options: Iterable[LaunchOption] | None = None
) -> LaunchOption:
    catalog = list(options or launch_options())
    for option in catalog:
        if option.key == key:
            return option
    valid = ", ".join(option.key for option in catalog)
    raise KeyError(f"Modo desconhecido: {key}. Modos validos: {valid}")


def lan_ip() -> str | None:
    """Best-effort LAN IP detection without shelling out."""

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("1.1.1.1", 80))
        ip = sock.getsockname()[0]
        return ip if ip and not ip.startswith("127.") else None
    except OSError:
        return None
    finally:
        sock.close()


def desktop_entry(root: Path | None = None) -> str:
    base = root or project_root()
    icon = base / "assets" / "streamworks.png"
    icon_value = str(icon) if icon.exists() else "streamworks"
    return "\n".join(
        [
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            f"Name={APP_NAME}",
            "Comment=Menu inicial para GUI, app desktop e servidor web IPTV",
            f"Exec={base / 'iptv-launcher'}",
            f"TryExec={base / 'iptv-launcher'}",
            f"Icon={icon_value}",
            "Terminal=false",
            "Categories=AudioVideo;Video;Player;TV;",
            "Keywords=iptv;streamworks;tv;gui;desktop;server;web;pwa;",
            "StartupNotify=true",
            f"Path={base}",
            "",
        ]
    )


class ProcessHandle:
    def __init__(self, option: LaunchOption, process: subprocess.Popen[str]) -> None:
        self.option = option
        self.process = process
        self.started_at = time.monotonic()


class LauncherApp:
    """Tk UI kept isolated so importing this module stays headless-safe."""

    def __init__(
        self, root_path: Path, options: Sequence[LaunchOption], port: int = DEFAULT_PORT
    ) -> None:
        import tkinter as tk
        from tkinter import messagebox, ttk

        self.tk = tk
        self.ttk = ttk
        self.messagebox = messagebox
        self.root_path = root_path
        self.options = list(options)
        self.port = port
        self.handles: dict[str, ProcessHandle] = {}
        self.log_queue: queue.Queue[tuple[str, str]] = queue.Queue()

        self.window = tk.Tk()
        self.window.title(APP_NAME)
        self.window.geometry("1040x680")
        self.window.minsize(900, 600)
        self.window.configure(bg="#101114")
        self.window.protocol("WM_DELETE_WINDOW", self._on_close)

        self.selected = tk.StringVar(value=self.options[0].key)
        self.status = tk.StringVar(value="Pronto")
        self.detail_title = tk.StringVar(value="")
        self.detail_body = tk.StringVar(value="")
        self.command_text = tk.StringVar(value="")
        self.url_text = tk.StringVar(value="")
        self.logo_image = self._load_logo_image(max_px=72)
        self.window_icon_image = self._load_logo_image(max_px=256)
        if self.window_icon_image is not None:
            self.window.iconphoto(True, self.window_icon_image)

        self._configure_style()
        self._build()
        self._select(self.options[0].key)
        self._poll()

    def run(self) -> int:
        self.window.mainloop()
        return 0

    def _configure_style(self) -> None:
        style = self.ttk.Style()
        try:
            style.theme_use("clam")
        except self.tk.TclError:
            pass
        style.configure(
            ".", background="#101114", foreground="#f4f4f5", fieldbackground="#17191f"
        )
        style.configure("TFrame", background="#101114")
        style.configure("Surface.TFrame", background="#17191f")
        style.configure(
            "Card.TButton", anchor="w", padding=(14, 12), font=("Inter", 11, "bold")
        )
        style.configure("Accent.TButton", padding=(14, 10), font=("Inter", 10, "bold"))
        style.configure("TLabel", background="#101114", foreground="#f4f4f5")
        style.configure("Muted.TLabel", background="#101114", foreground="#a1a1aa")
        style.configure("Surface.TLabel", background="#17191f", foreground="#f4f4f5")
        style.configure("Status.TLabel", background="#17191f", foreground="#c4b5fd")

    def _load_logo_image(self, max_px: int) -> tkinter.PhotoImage | None:
        logo = self.root_path / "assets" / "streamworks.png"
        if not logo.exists():
            return None
        try:
            image = self.tk.PhotoImage(file=str(logo))
        except self.tk.TclError:
            return None
        largest = max(image.width(), image.height())
        if largest > max_px:
            factor = max(1, (largest + max_px - 1) // max_px)
            image = image.subsample(factor, factor)
        return image

    def _build(self) -> None:
        tk = self.tk
        ttk = self.ttk

        main = ttk.Frame(self.window, padding=18)
        main.pack(fill="both", expand=True)

        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 16))
        brand = ttk.Frame(header)
        brand.pack(side="left")
        if self.logo_image is not None:
            ttk.Label(brand, image=self.logo_image).pack(side="left", padx=(0, 12))
        title_stack = ttk.Frame(brand)
        title_stack.pack(side="left")
        ttk.Label(title_stack, text="Streamworks", font=("Inter", 24, "bold")).pack(
            anchor="w"
        )
        ttk.Label(
            title_stack,
            text="IPTV Hub",
            style="Muted.TLabel",
            font=("Inter", 10, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            header, textvariable=self.status, style="Status.TLabel", padding=(12, 6)
        ).pack(side="right")

        body = ttk.Frame(main)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        sidebar = ttk.Frame(body, style="Surface.TFrame", padding=12)
        sidebar.grid(row=0, column=0, sticky="ns", padx=(0, 14))

        for option in self.options:
            button = ttk.Button(
                sidebar,
                text=f"{option.group.upper()}  {option.title}",
                style="Card.TButton",
                command=lambda key=option.key: self._select(key),
                width=34,
            )
            button.pack(fill="x", pady=5)

        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(2, weight=1)
        right.columnconfigure(0, weight=1)

        detail = ttk.Frame(right, style="Surface.TFrame", padding=16)
        detail.grid(row=0, column=0, sticky="ew")
        ttk.Label(
            detail,
            textvariable=self.detail_title,
            style="Surface.TLabel",
            font=("Inter", 17, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            detail,
            textvariable=self.detail_body,
            style="Surface.TLabel",
            wraplength=640,
            justify="left",
            padding=(0, 8, 0, 0),
        ).pack(anchor="w")
        ttk.Label(
            detail,
            textvariable=self.command_text,
            style="Surface.TLabel",
            font=("JetBrains Mono", 10),
        ).pack(anchor="w", pady=(8, 0))
        ttk.Label(
            detail,
            textvariable=self.url_text,
            style="Surface.TLabel",
            foreground="#93c5fd",
        ).pack(anchor="w", pady=(6, 0))

        actions = ttk.Frame(right)
        actions.grid(row=1, column=0, sticky="ew", pady=12)
        self.start_button = ttk.Button(
            actions,
            text="Iniciar",
            style="Accent.TButton",
            command=self._start_selected,
        )
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(
            actions, text="Parar", command=self._stop_selected
        )
        self.stop_button.pack(side="left", padx=8)
        ttk.Button(actions, text="Abrir URL", command=self._open_url).pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(actions, text="Copiar comando", command=self._copy_command).pack(
            side="left"
        )
        ttk.Button(actions, text="Limpar log", command=self._clear_log).pack(
            side="right"
        )

        log_frame = ttk.Frame(right, style="Surface.TFrame", padding=10)
        log_frame.grid(row=2, column=0, sticky="nsew")
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

        self.log = tk.Text(
            log_frame,
            bg="#0b0c10",
            fg="#e5e7eb",
            insertbackground="#e5e7eb",
            relief="flat",
            height=20,
            wrap="word",
            font=("JetBrains Mono", 10),
        )
        self.log.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scrollbar.set)
        self._write_log("hub", f"{APP_NAME} pronto em {self.root_path}")
        ip = lan_ip()
        if ip:
            self._write_log("rede", f"URL LAN provavel: http://{ip}:{self.port}/app/")

    def _option(self) -> LaunchOption:
        return find_option(self.selected.get(), self.options)

    def _select(self, key: str) -> None:
        self.selected.set(key)
        option = self._option()
        self.detail_title.set(option.title)
        self.detail_body.set(option.summary)
        self.command_text.set(option.command_text())
        self.url_text.set(option.url or "")
        self._refresh_buttons()

    def _start_selected(self) -> None:
        option = self._option()
        if (
            option.key in self.handles
            and self.handles[option.key].process.poll() is None
        ):
            self._write_log(option.key, "Processo ja esta em execucao.")
            return

        try:
            process = subprocess.Popen(
                option.command,
                cwd=self.root_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
                env=option.subprocess_env(),
            )
        except FileNotFoundError as exc:
            self.messagebox.showerror(
                APP_NAME, f"Executavel nao encontrado: {exc.filename}"
            )
            return
        except OSError as exc:
            self.messagebox.showerror(
                APP_NAME, f"Falha ao iniciar {option.title}: {exc}"
            )
            return

        self.handles[option.key] = ProcessHandle(option, process)
        self._write_log(
            option.key, f"Iniciado PID {process.pid}: {option.command_text()}"
        )
        if process.stdout is not None:
            threading.Thread(
                target=self._read_stdout, args=(option.key, process.stdout), daemon=True
            ).start()
        self._refresh_buttons()

    def _stop_selected(self) -> None:
        option = self._option()
        handle = self.handles.get(option.key)
        if handle is None or handle.process.poll() is not None:
            self._write_log(option.key, "Nenhum processo ativo para parar.")
            return
        self._write_log(option.key, f"Enviando SIGTERM para PID {handle.process.pid}.")
        try:
            os.killpg(handle.process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        threading.Thread(target=self._kill_later, args=(handle,), daemon=True).start()

    def _kill_later(self, handle: ProcessHandle) -> None:
        try:
            handle.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.log_queue.put(
                (
                    handle.option.key,
                    f"SIGKILL em PID {handle.process.pid} apos timeout.",
                )
            )
            try:
                os.killpg(handle.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def _open_url(self) -> None:
        option = self._option()
        if not option.url:
            self._write_log(option.key, "Este modo nao expoe URL direta.")
            return
        webbrowser.open(option.url)
        self._write_log(option.key, f"Abrindo {option.url}")

    def _copy_command(self) -> None:
        self.window.clipboard_clear()
        self.window.clipboard_append(self._option().command_text())
        self._write_log("hub", "Comando copiado para a area de transferencia.")

    def _clear_log(self) -> None:
        self.log.delete("1.0", "end")

    def _read_stdout(self, key: str, stream: IO[str]) -> None:
        for line in stream:
            self.log_queue.put((key, str(line).rstrip()))

    def _write_log(self, key: str, line: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        self.log.insert("end", f"[{timestamp}] [{key}] {line}\n")
        self.log.see("end")

    def _poll(self) -> None:
        drained = 0
        while drained < 100:
            try:
                key, line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self._write_log(key, line)
            drained += 1

        for key, handle in list(self.handles.items()):
            code = handle.process.poll()
            if code is not None:
                self._write_log(key, f"Processo finalizado com codigo {code}.")
                self.handles.pop(key, None)

        running = [
            handle.option.title
            for handle in self.handles.values()
            if handle.process.poll() is None
        ]
        self.status.set("Rodando: " + ", ".join(running) if running else "Pronto")
        self._refresh_buttons()
        self.window.after(900, self._poll)

    def _refresh_buttons(self) -> None:
        option = self._option()
        running = (
            option.key in self.handles
            and self.handles[option.key].process.poll() is None
        )
        self.start_button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")

    def _on_close(self) -> None:
        running = [
            handle for handle in self.handles.values() if handle.process.poll() is None
        ]
        if running:
            names = ", ".join(handle.option.title for handle in running)
            ok = self.messagebox.askyesno(
                APP_NAME, f"Parar processos ativos antes de sair?\n{names}"
            )
            if ok:
                for handle in running:
                    try:
                        os.killpg(handle.process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
            else:
                self.window.destroy()
                return
        self.window.destroy()


def run_text_menu(root: Path, options: Sequence[LaunchOption]) -> int:
    print(APP_NAME)
    print("=" * len(APP_NAME))
    for idx, option in enumerate(options, start=1):
        print(f"{idx}. [{option.group}] {option.title}")
        print(f"   {option.summary}")
        print(f"   {option.command_text()}")
    print("0. Sair")

    choice = input("Escolha: ").strip()
    if choice in {"", "0", "q", "Q"}:
        return 0
    try:
        option = options[int(choice) - 1]
    except (ValueError, IndexError):
        print("Opcao invalida.", file=sys.stderr)
        return 2
    return subprocess.call(option.command, cwd=root, env=option.subprocess_env())


def launch_direct(option: LaunchOption, root: Path) -> int:
    if option.long_running:
        process = subprocess.Popen(
            option.command,
            cwd=root,
            start_new_session=True,
            env=option.subprocess_env(),
        )
        print(f"{option.title} iniciado com PID {process.pid}")
        if option.url:
            print(option.url)
        return 0
    return subprocess.call(option.command, cwd=root, env=option.subprocess_env())


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Menu inicial para as superficies IPTV Streamworks."
    )
    parser.add_argument("mode", nargs="?", help="Modo para iniciar diretamente.")
    parser.add_argument(
        "--list", action="store_true", help="Lista os modos disponiveis."
    )
    parser.add_argument(
        "--text", action="store_true", help="Forca menu interativo em terminal."
    )
    parser.add_argument(
        "--desktop-entry",
        action="store_true",
        help="Imprime o .desktop XDG recomendado.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help="Porta usada para montar URLs informativas.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        root = project_root()
    except RuntimeError as exc:
        print(f"Falha ao localizar o checkout Streamworks: {exc}", file=sys.stderr)
        return 2
    options = launch_options(root, args.port)

    if args.desktop_entry:
        print(desktop_entry(root), end="")
        return 0

    if args.list:
        for option in options:
            print(
                f"{option.key}\t{option.group}\t{option.title}\t{option.command_text()}"
            )
        return 0

    if args.mode:
        try:
            option = find_option(args.mode, options)
        except KeyError as exc:
            print(exc, file=sys.stderr)
            return 2
        return launch_direct(option, root)

    if (
        args.text
        or not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
    ):
        return run_text_menu(root, options)

    try:
        return LauncherApp(root, options, args.port).run()
    except Exception as exc:
        print(f"Falha ao abrir GUI do launcher: {exc}", file=sys.stderr)
        print("Usando menu de terminal.", file=sys.stderr)
        return run_text_menu(root, options)


if __name__ == "__main__":
    raise SystemExit(main())
