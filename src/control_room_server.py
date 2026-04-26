#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_FILE = ROOT / "data" / "dashboard" / "index.html"
MPV_SOCKET = Path(os.environ.get("IPTV_MPV_SOCKET", "/tmp/iptv-control-room-mpv.sock"))
PROXY_TIMEOUT = int(os.environ.get("IPTV_HLS_PROXY_TIMEOUT", "20"))
URI_ATTR_RE = re.compile(r'URI="([^"]+)"')

if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from iptv_ops import install_kodi_inputstreams, install_kodi_iptv_simple, kodi_status, launch_kodi  # noqa: E402
from iptv_pipeline import CURRENT_DIR, USER_AGENT, build_stats, parse_playlist_file, render_dashboard  # noqa: E402


class MpvController:
    def __init__(self, socket_path: Path) -> None:
        self.socket_path = socket_path

    def exists(self) -> bool:
        return self.socket_path.exists()

    def socket_alive(self) -> bool:
        if not self.exists():
            return False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(0.5)
                client.connect(str(self.socket_path))
            return True
        except OSError:
            self.socket_path.unlink(missing_ok=True)
            return False

    def _send(self, command: list[object]) -> dict[str, object]:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(str(self.socket_path))
            client.sendall((json.dumps({"command": command}) + "\n").encode("utf-8"))
            buffer = b""
            while b"\n" not in buffer:
                chunk = client.recv(8192)
                if not chunk:
                    break
                buffer += chunk
        if not buffer:
            return {}
        line = buffer.splitlines()[0].decode("utf-8", errors="ignore")
        try:
            return json.loads(line or "{}")
        except json.JSONDecodeError:
            return {}

    def command(self, command: list[object]) -> dict[str, object]:
        if not self.socket_alive():
            raise RuntimeError("mpv IPC indisponivel")
        try:
            return self._send(command)
        except OSError:
            self.socket_path.unlink(missing_ok=True)
            raise RuntimeError("mpv IPC indisponivel")

    def ensure_started(self, url: str, title: str) -> None:
        if self.socket_alive():
            return
        self.socket_path.unlink(missing_ok=True)
        mpv = shutil_which("mpv")
        if not mpv:
            raise RuntimeError("mpv nao encontrado")
        args = [
            mpv,
            "--idle=yes",
            f"--input-ipc-server={self.socket_path}",
            "--title=IPTV Control Room",
            "--force-media-title=" + title,
        ]
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            args.extend(["--force-window=yes", url])
        else:
            # Keep mpv alive for server-side verification even without a GUI session.
            args.extend(["--vo=null", "--ao=null", url])
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = time.time() + 6
        while time.time() < deadline:
            if self.exists():
                return
            time.sleep(0.1)
        raise RuntimeError("mpv nao abriu o socket IPC a tempo")

    def play(self, url: str, title: str) -> dict[str, object]:
        self.ensure_started(url, title)
        self.command(["loadfile", url, "replace"])
        self.command(["set_property", "force-media-title", title])
        self.command(["set_property", "pause", False])
        return self.state()

    def stop(self) -> dict[str, object]:
        if not self.socket_alive():
            return {"running": False}
        try:
            self.command(["stop"])
        except RuntimeError:
            return {"running": False, "socket": str(self.socket_path)}
        return self.state()

    def state(self) -> dict[str, object]:
        if not self.socket_alive():
            return {"running": False, "socket": str(self.socket_path)}
        try:
            idle = self.command(["get_property", "idle-active"]).get("data")
            title = self.command(["get_property", "media-title"]).get("data")
            pause = self.command(["get_property", "pause"]).get("data")
            filename = self.command(["get_property", "path"]).get("data")
        except RuntimeError:
            return {"running": False, "socket": str(self.socket_path)}
        return {
            "running": True,
            "idle": bool(idle),
            "pause": bool(pause),
            "title": title,
            "path": filename,
            "socket": str(self.socket_path),
        }


def shutil_which(binary: str) -> str | None:
    from shutil import which

    return which(binary)


def ensure_dashboard() -> Path:
    return render_dashboard(build_stats())


class HlsRelay:
    def __init__(self) -> None:
        self.library_mtime = 0.0
        self.library_path: Path | None = None
        self.allowed_urls: set[str] = set()
        self.dynamic_urls: set[str] = set()

    def _current_library(self) -> Path:
        functional = CURRENT_DIR / "functional.m3u"
        if functional.exists():
            return functional
        return CURRENT_DIR / "normalized.m3u"

    def refresh(self) -> None:
        path = self._current_library()
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            mtime = 0.0
        if self.library_path == path and self.library_mtime == mtime:
            return
        self.library_path = path
        self.library_mtime = mtime
        self.dynamic_urls.clear()
        if not path.exists():
            self.allowed_urls = set()
            return
        self.allowed_urls = {
            entry.url.strip()
            for entry in parse_playlist_file(path)
            if self._is_http_url(entry.url.strip())
        }

    def _is_http_url(self, url: str) -> bool:
        parsed = urlparse(url)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    def is_allowed(self, url: str) -> bool:
        url = url.strip()
        if not self._is_http_url(url):
            return False
        self.refresh()
        return url in self.allowed_urls or url in self.dynamic_urls

    def remember(self, url: str) -> None:
        if self._is_http_url(url):
            self.dynamic_urls.add(url)

    def proxy_path(self, url: str) -> str:
        self.remember(url)
        return "/hls-proxy?url=" + quote(url, safe="")

    def rewrite_manifest(self, raw: bytes, base_url: str) -> bytes:
        text = raw.decode("utf-8", errors="replace")
        output: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                output.append(line)
                continue
            if stripped.startswith("#"):
                output.append(self._rewrite_uri_attributes(line, base_url))
                continue
            output.append(self.proxy_path(urljoin(base_url, stripped)))
        return ("\n".join(output) + "\n").encode("utf-8")

    def _rewrite_uri_attributes(self, line: str, base_url: str) -> str:
        def replace(match: re.Match[str]) -> str:
            uri = match.group(1)
            if uri.startswith("data:"):
                return match.group(0)
            return f'URI="{self.proxy_path(urljoin(base_url, uri))}"'

        return URI_ATTR_RE.sub(replace, line)


STATIC_ROOTS = (
    DASHBOARD_FILE.parent,  # so /styles.css and /app.js served next to index.html
    ROOT,                   # so /playlists/current/profiles/foo.m3u keeps working
)


def resolve_static(path: str) -> Path | None:
    relative = path.lstrip("/")
    if not relative:
        return DASHBOARD_FILE
    for base in STATIC_ROOTS:
        candidate = (base / relative).resolve()
        if base not in candidate.parents and candidate != base:
            continue
        if candidate.is_file():
            return candidate
    return None


def json_response(
    handler: BaseHTTPRequestHandler, payload: dict[str, object], status: int = 200
) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def is_hls_manifest(url: str, content_type: str, raw: bytes) -> bool:
    path = urlparse(url).path.lower()
    return (
        path.endswith((".m3u8", ".m3u"))
        or content_type in {"application/vnd.apple.mpegurl", "audio/x-mpegurl"}
        or raw.lstrip().startswith(b"#EXTM3U")
    )


def hls_proxy_response(handler: BaseHTTPRequestHandler, relay: HlsRelay, url: str) -> None:
    url = url.strip()
    if not relay.is_allowed(url):
        json_response(
            handler,
            {"ok": False, "error": "url fora da biblioteca local ou manifest HLS autorizado"},
            status=HTTPStatus.FORBIDDEN,
        )
        return

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
    }
    if range_header := handler.headers.get("Range"):
        headers["Range"] = range_header

    try:
        request = Request(url, headers=headers)
        with urlopen(request, timeout=PROXY_TIMEOUT) as response:
            raw = response.read()
            final_url = response.geturl() or url
            content_type = response.headers.get_content_type() or "application/octet-stream"
            status = getattr(response, "status", HTTPStatus.OK)
            content_range = response.headers.get("Content-Range")
            accept_ranges = response.headers.get("Accept-Ranges")
    except HTTPError as exc:
        json_response(
            handler,
            {"ok": False, "error": f"http upstream {exc.code}"},
            status=HTTPStatus.BAD_GATEWAY,
        )
        return
    except (TimeoutError, URLError, OSError) as exc:
        json_response(
            handler,
            {"ok": False, "error": f"upstream indisponivel: {exc}"},
            status=HTTPStatus.BAD_GATEWAY,
        )
        return

    relay.remember(final_url)
    if is_hls_manifest(final_url, content_type, raw):
        raw = relay.rewrite_manifest(raw, final_url)
        content_type = "application/vnd.apple.mpegurl"
        status = HTTPStatus.OK
        content_range = None
        accept_ranges = None

    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    if content_range:
        handler.send_header("Content-Range", content_range)
    if accept_ranges:
        handler.send_header("Accept-Ranges", accept_ranges)
    handler.end_headers()
    handler.wfile.write(raw)


def make_handler(mpv: MpvController, relay: HlsRelay):
    class Handler(BaseHTTPRequestHandler):
        server_version = "IPTVControlRoom/1.0"

        def log_message(self, format: str, *args) -> None:
            return

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/state":
                ensure_dashboard()
                json_response(
                    self,
                    {
                        "ok": True,
                        "mpv": mpv.state(),
                        "dashboard": str(DASHBOARD_FILE),
                        "hls_proxy": True,
                    },
                )
                return

            if parsed.path == "/api/kodi/status":
                json_response(self, {"ok": True, "kodi": kodi_status()})
                return

            if parsed.path == "/hls-proxy":
                query = parse_qs(parsed.query)
                hls_proxy_response(self, relay, query.get("url", [""])[0])
                return

            if parsed.path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.end_headers()
                return

            target: Path | None
            if parsed.path == "/":
                ensure_dashboard()
                target = DASHBOARD_FILE
            else:
                target = resolve_static(unquote(parsed.path))

            if not target:
                self.send_error(HTTPStatus.NOT_FOUND, "not found")
                return

            data = target.read_bytes()
            mime, _ = mimetypes.guess_type(target.name)
            self.send_response(HTTPStatus.OK)
            self.send_header(
                "Content-Type",
                (mime or "application/octet-stream")
                + ("; charset=utf-8" if mime and mime.startswith("text/") else ""),
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            size = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(size) if size > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                json_response(self, {"ok": False, "error": "json invalido"}, status=400)
                return

            try:
                if parsed.path == "/api/play":
                    url = str(payload.get("url", "")).strip()
                    title = str(payload.get("title", "Canal")).strip() or "Canal"
                    if not url:
                        json_response(
                            self, {"ok": False, "error": "url obrigatoria"}, status=400
                        )
                        return
                    state = mpv.play(url, title)
                    json_response(self, {"ok": True, "mpv": state})
                    return

                if parsed.path == "/api/stop":
                    state = mpv.stop()
                    json_response(self, {"ok": True, "mpv": state})
                    return

                if parsed.path == "/api/kodi/setup":
                    list_path_raw = str(payload.get("list_path", "")).strip()
                    epg_url = str(payload.get("epg_url", "")).strip() or None
                    list_path = Path(list_path_raw).expanduser() if list_path_raw else None
                    state = launch_kodi(list_path, epg_url)
                    json_response(self, {"ok": True, "kodi": state})
                    return

                if parsed.path == "/api/kodi/install-addon":
                    source_raw = str(payload.get("source", "")).strip()
                    source = Path(source_raw).expanduser() if source_raw else Path("/home/bitter/git-clones/xbmc/addons-omega/pvr.iptvsimple")
                    state = install_kodi_iptv_simple(source)
                    json_response(self, {"ok": True, "kodi": state})
                    return

                if parsed.path == "/api/kodi/install-inputstreams":
                    source_raw = str(payload.get("source_root", "")).strip()
                    source_root = Path(source_raw).expanduser() if source_raw else Path("/home/bitter/git-clones/xbmc/addons-omega")
                    state = install_kodi_inputstreams(source_root)
                    json_response(self, {"ok": True, "kodi": state})
                    return
            except Exception as exc:
                json_response(self, {"ok": False, "error": str(exc)}, status=500)
                return

            self.send_error(HTTPStatus.NOT_FOUND, "not found")

    return Handler


def maybe_open(url: str) -> None:
    opener = shutil_which("xdg-open")
    if opener:
        subprocess.Popen(
            [opener, url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Serve local control room with mpv IPC integration"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8472)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()

    ensure_dashboard()
    mpv = MpvController(MPV_SOCKET)
    relay = HlsRelay()
    relay.refresh()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(mpv, relay))
    url = f"http://{args.host}:{args.port}/"
    print(url)
    if args.open:
        maybe_open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
