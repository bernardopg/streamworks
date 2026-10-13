"""Single entry point for every StreamWorks surface.

``streamworks`` opens the Hub by default, serves the same renderer as a PWA,
delegates operational commands to :mod:`iptv_ops`, and installs the Linux
desktop integration.  Keeping orchestration here avoids wrapper drift.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence


APP_NAME = "StreamWorks Hub"
APP_VERSION = "1.12.0"
DEFAULT_PORT = 8472
STALE_DESKTOP_FILES = (
    "iptv-control-room.desktop",
    "iptv-manager.desktop",
    "iptv-manager-gui.desktop",
)


def _is_project_root(path: Path) -> bool:
    return all(
        (path / marker).exists()
        for marker in (
            "pyproject.toml",
            "apps/hub/package.json",
            "src/control_room_server.py",
        )
    )


def project_root() -> Path:
    configured = os.environ.get("STREAMWORKS_ROOT")
    if configured:
        candidate = Path(configured).expanduser().resolve()
        if _is_project_root(candidate):
            return candidate
        raise RuntimeError(f"STREAMWORKS_ROOT inválido: {candidate}")

    here = Path(__file__).resolve()
    for candidate in (
        Path.cwd().resolve(),
        *Path.cwd().resolve().parents,
        here.parent,
        *here.parents,
    ):
        if _is_project_root(candidate):
            return candidate
    raise RuntimeError("checkout StreamWorks não encontrado")


# Ruído de stderr do Chromium/GBM que não indica falha: o playback já tem
# fallback para todos esses casos (transcode fMP4 quando a VA-API rejeita o TS,
# GL quando o Vulkan não sobe) e as linhas escondiam os logs úteis do Hub.
# `STREAMWORKS_VERBOSE_GPU_LOGS=1` volta a mostrar tudo.
_GPU_NOISE = re.compile(
    r"""(
        vaapi_video_decoder\.cc.*error\ decoding\ stream
      | wayland_surface_factory\.cc.*Vulkan
      | shared_image_manager\.cc.*ProduceSkia
      | Fontconfig\ warning:.*regenerate\ cache
      | libva\ (info|error):
    )""",
    re.VERBOSE,
)


def _is_gpu_noise(line: str) -> bool:
    return bool(_GPU_NOISE.search(line))


def _run(command: Sequence[str], *, cwd: Path, filter_gpu_noise: bool = False) -> int:
    try:
        if (
            not filter_gpu_noise
            or os.environ.get("STREAMWORKS_VERBOSE_GPU_LOGS") == "1"
        ):
            return subprocess.call(list(command), cwd=cwd)
        process = subprocess.Popen(
            list(command),
            cwd=cwd,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )
    except FileNotFoundError as exc:
        print(f"Dependência ausente: {exc.filename}", file=sys.stderr)
        return 127
    assert process.stderr is not None
    dropped = 0
    with process.stderr as stream:
        for line in stream:
            if _is_gpu_noise(line):
                dropped += 1
                continue
            sys.stderr.write(line)
            sys.stderr.flush()
    code = process.wait()
    if dropped:
        print(
            f"[StreamWorks] {dropped} linha(s) de ruído de GPU/fontes omitida(s) "
            "(STREAMWORKS_VERBOSE_GPU_LOGS=1 mostra tudo).",
            file=sys.stderr,
        )
    return code


HUB_BUILD_INPUTS = (
    "src",
    "package.json",
    "bun.lock",
    "electron.vite.config.ts",
    "tailwind.config.ts",
    "postcss.config.js",
)


def _hub_build_is_stale(hub: Path) -> bool:
    """Detecta build desatualizado comparando mtimes das entradas com ``out/``.

    Sem isso o Hub servia um bundle antigo indefinidamente — a versão e todo o
    resto da UI ficavam congelados no último build manual.
    """
    built = hub / "out" / "renderer" / "index.html"
    if not built.is_file():
        return True
    built_at = built.stat().st_mtime
    for name in HUB_BUILD_INPUTS:
        entry = hub / name
        if not entry.exists():
            continue
        if entry.is_file():
            if entry.stat().st_mtime > built_at:
                return True
            continue
        for path in entry.rglob("*"):
            if path.is_file() and path.stat().st_mtime > built_at:
                return True
    return False


def _prepare_hub(root: Path, *, rebuild: bool = False) -> int:
    hub = root / "apps" / "hub"
    if not (hub / "node_modules").is_dir():
        print("[StreamWorks] Instalando dependências do Hub…")
        code = _run(("bun", "install", "--frozen-lockfile"), cwd=hub)
        if code:
            return code
    if rebuild or _hub_build_is_stale(hub):
        print("[StreamWorks] Compilando o Hub…")
        return _run(("npm", "run", "build"), cwd=hub)
    return 0


def launch_desktop(root: Path, *, dev: bool = False, rebuild: bool = False) -> int:
    if dev:
        if not (root / "apps" / "hub" / "node_modules").is_dir():
            code = _prepare_hub(root)
            if code:
                return code
        return _run(("npm", "run", "dev"), cwd=root / "apps" / "hub")
    code = _prepare_hub(root, rebuild=rebuild)
    if code:
        return code
    return _run(("npm", "start"), cwd=root / "apps" / "hub", filter_gpu_noise=True)


def launch_web(root: Path, *, host: str, port: int, rebuild: bool = False) -> int:
    code = _prepare_hub(root, rebuild=rebuild)
    if code:
        return code
    url_host = "127.0.0.1" if host == "0.0.0.0" else host
    print(f"[StreamWorks] PWA: http://{url_host}:{port}/app/")
    return _run(
        (
            sys.executable,
            "-u",
            str(root / "src" / "control_room_server.py"),
            "--host",
            host,
            "--port",
            str(port),
        ),
        cwd=root,
    )


def desktop_entry(icon: str = "streamworks") -> str:
    return "\n".join(
        (
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            f"Name={APP_NAME}",
            "GenericName=Streaming Hub",
            "Comment=Organiza, valida e reproduz canais ao vivo em uma central única.",
            "Exec=streamworks desktop",
            "TryExec=streamworks",
            f"Icon={icon}",
            "Terminal=false",
            "Categories=AudioVideo;Player;Video;TV;",
            "Keywords=streamworks;iptv;tv;streaming;hub;pwa;android;",
            "StartupNotify=true",
            "StartupWMClass=streamworks",
            "X-GNOME-UsesNotifications=true",
            "",
        )
    )


def _write_hicolor_index(theme: Path) -> None:
    """Declara no `index.theme` local todo diretório de ícone presente.

    O lookup ignora diretório não declarado.  Um `index.theme` deixado por
    outro instalador costuma listar um único tamanho, e então todos os demais
    são descartados e o ambiente reescala aquele único arquivo.
    """
    directories: list[tuple[str, int | None]] = []
    for path in sorted(theme.iterdir()):
        if not path.is_dir() or not (path / "apps").is_dir():
            continue
        if path.name == "scalable":
            directories.append((path.name, None))
            continue
        width, _, height = path.name.partition("x")
        if width.isdigit() and width == height:
            directories.append((path.name, int(width)))

    lines = [
        "[Icon Theme]",
        "Name=Hicolor",
        "Comment=Fallback icon theme",
        "Directories=" + ",".join(f"{name}/apps" for name, _ in directories),
    ]
    for name, size in directories:
        lines += [
            "",
            f"[{name}/apps]",
            f"Size={size or 128}",
            "Context=Applications",
            "Type=" + ("Scalable" if size is None else "Fixed"),
        ]
        if size is None:
            lines += ["MinSize=8", "MaxSize=512"]
    (theme / "index.theme").write_text("\n".join(lines) + "\n", encoding="utf-8")


def install_linux_desktop(root: Path) -> int:
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    bin_home = Path.home() / ".local" / "bin"
    applications = data_home / "applications"
    applications.mkdir(parents=True, exist_ok=True)
    bin_home.mkdir(parents=True, exist_ok=True)

    launcher = bin_home / "streamworks"
    if launcher.exists() or launcher.is_symlink():
        launcher.unlink()
    launcher.symlink_to(root / "streamworks")

    for source in sorted(
        (root / "assets" / "icons" / "hicolor").glob("*x*/apps/streamworks.png")
    ):
        target = (
            data_home
            / "icons"
            / "hicolor"
            / source.parent.parent.name
            / "apps"
            / source.name
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)

    _write_hicolor_index(data_home / "icons" / "hicolor")

    # Nome de ícone, não caminho: todos os tamanhos acabaram de ser copiados
    # para o tema, e só pelo nome o ambiente escolhe o tamanho certo em vez de
    # reescalar um único arquivo.
    entry = applications / "streamworks.desktop"
    entry.write_text(desktop_entry(), encoding="utf-8")
    entry.chmod(0o644)

    for stale in STALE_DESKTOP_FILES:
        (applications / stale).unlink(missing_ok=True)
    (
        data_home / "icons" / "hicolor" / "256x256" / "apps" / "iptv-control-room.png"
    ).unlink(missing_ok=True)

    cache_commands = (
        ("update-desktop-database", str(applications)),
        ("gtk-update-icon-cache", "-f", "-t", str(data_home / "icons" / "hicolor")),
    )
    for command in cache_commands:
        if shutil.which(command[0]):
            subprocess.run(
                command,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    print(f"Instalado: {entry}")
    print(f"Launcher: {launcher}")
    return 0


def doctor(root: Path) -> int:
    checks = {
        "Python 3.11+": sys.version_info >= (3, 11),
        "Node.js": shutil.which("node") is not None,
        "npm": shutil.which("npm") is not None,
        "FFmpeg": shutil.which("ffmpeg") is not None,
        "mpv (opcional)": shutil.which("mpv") is not None,
        "Hub": (root / "apps" / "hub" / "package.json").is_file(),
        "Android": (root / "apps" / "android" / "gradlew").is_file(),
    }
    width = max(len(label) for label in checks)
    for label, ok in checks.items():
        optional = label.endswith("(opcional)")
        status = "ok" if ok else ("opcional" if optional else "ausente")
        print(f"{label:<{width}}  {status}")
    return (
        0
        if all(ok or label.endswith("(opcional)") for label, ok in checks.items())
        else 1
    )


def _desktop_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="streamworks desktop", description="Abre o StreamWorks Hub."
    )
    parser.add_argument(
        "--dev", action="store_true", help="Electron/Vite com hot reload"
    )
    parser.add_argument(
        "--rebuild", action="store_true", help="recompila antes de abrir"
    )
    return parser


def _web_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="streamworks web", description="Serve o Hub como PWA."
    )
    parser.add_argument(
        "--local", action="store_true", help="escuta apenas em 127.0.0.1"
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--rebuild", action="store_true")
    return parser


def print_help() -> None:
    print(
        f"""{APP_NAME} {APP_VERSION}

Uso:
  streamworks                     abre o Hub
  streamworks desktop [opções]    abre Electron (ou --dev)
  streamworks web [opções]        serve a PWA na rede
  streamworks install             instala integração Linux/XDG
  streamworks doctor              verifica o ambiente
  streamworks <comando pipeline>  executa a CLI operacional

Exemplos:
  streamworks update
  streamworks validate --preset moderate
  streamworks web --local --port 9000
"""
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        root = project_root()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if not args:
        return launch_desktop(root)
    command, *rest = args
    if command in {"-h", "--help", "help"}:
        print_help()
        return 0
    if command in {"desktop", "hub"}:
        parsed = _desktop_parser().parse_args(rest)
        return launch_desktop(root, dev=parsed.dev, rebuild=parsed.rebuild)
    if command == "web":
        parsed = _web_parser().parse_args(rest)
        return launch_web(
            root,
            host="127.0.0.1" if parsed.local else "0.0.0.0",
            port=parsed.port,
            rebuild=parsed.rebuild,
        )
    if command == "install":
        if sys.platform != "linux":
            print("A instalação XDG está disponível apenas no Linux.", file=sys.stderr)
            return 2
        return install_linux_desktop(root)
    if command == "doctor":
        return doctor(root)
    if command == "version":
        print(APP_VERSION)
        return 0
    if command == "cli":
        args = rest

    from iptv_ops import main as operations_main

    return operations_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
