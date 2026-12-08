#!/usr/bin/env python3
"""Addon de exemplo: uma pasta de vídeos servida no protocolo de addons.

Serve de ponto de partida para quem quer escrever um addon e de addon
sintético para testar o StreamWorks de ponta a ponta. Não depende de nada
além da biblioteca padrão::

    python tools/addon_sdk/example_addon.py --media-dir ~/Videos --port 7000

Depois instale ``http://<este-host>:7000/manifest.json`` em Configurações →
Addons. Como o addon fala ``http`` na rede local, libere o host no servidor
do StreamWorks: ``STREAMWORKS_ADDON_ALLOWED_HOSTS=<este-host>``.

Rotas (as mesmas de qualquer addon, ``docs/architecture/addons.md``):

- ``/manifest.json``
- ``/catalog/movie/pasta.json`` e ``/catalog/movie/pasta/search=<texto>.json``
- ``/meta/movie/<id>.json`` e ``/stream/movie/<id>.json``
- ``/media/<arquivo>``: o vídeo, com ``Range`` para o player poder avançar.

Legenda: um ``.srt`` ou ``.vtt`` com o mesmo nome do vídeo vai junto do stream
(``Filme.mp4`` + ``Filme.pt.srt``; sem a língua no nome, vale ``und``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

ADDON_ID = "org.streamworks.exemplo.pasta"
VIDEO_SUFFIXES = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".ts", ".m3u8"}
SUBTITLE_SUFFIXES = {".srt", ".vtt"}
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z]{2})?$")
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CHUNK = 256 * 1024

MANIFEST = {
    "id": ADDON_ID,
    "version": "1.0.0",
    "name": "Pasta de vídeos",
    "description": "Addon de exemplo do StreamWorks: os vídeos de uma pasta.",
    "resources": ["catalog", "meta", "stream"],
    "types": ["movie"],
    "idPrefixes": ["pasta:"],
    "catalogs": [
        {
            "type": "movie",
            "id": "pasta",
            "name": "Minha pasta",
            "extra": [{"name": "search"}, {"name": "skip"}],
        }
    ],
}
PAGE = 100


def content_id(name: str) -> str:
    return "pasta:" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]  # noqa: S324


def title(name: str) -> str:
    return re.sub(r"[._]+", " ", Path(name).stem).strip() or name


class Library:
    """Vídeos de ``media_dir`` (só o primeiro nível), relidos a cada pedido."""

    def __init__(self, media_dir: Path, public_url: str) -> None:
        self.media_dir = media_dir
        self.public_url = public_url.rstrip("/")

    def files(self) -> dict[str, str]:
        try:
            names = sorted(
                path.name
                for path in self.media_dir.iterdir()
                if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES
            )
        except OSError:
            return {}
        return {content_id(name): name for name in names}

    def subtitles(self, name: str) -> list[dict[str, str]]:
        """Legendas ao lado do vídeo: ``<nome>.srt`` ou ``<nome>.<língua>.srt``."""
        stem = Path(name).stem
        found: list[dict[str, str]] = []
        try:
            siblings = sorted(path.name for path in self.media_dir.iterdir())
        except OSError:
            return found
        for sibling in siblings:
            path = Path(sibling)
            if path.suffix.lower() not in SUBTITLE_SUFFIXES:
                continue
            if path.stem != stem and not path.stem.startswith(stem + "."):
                continue
            lang = path.stem[len(stem) + 1 :]
            found.append(
                {
                    "id": sibling,
                    "url": f"{self.public_url}/media/{quote(sibling)}",
                    "lang": lang if _LANG_RE.fullmatch(lang) else "und",
                }
            )
        return found

    def preview(self, item_id: str, name: str) -> dict[str, object]:
        return {"id": item_id, "type": "movie", "name": title(name)}

    def catalog(self, search: str = "", skip: int = 0) -> dict[str, object]:
        wanted = search.casefold()
        metas = [
            self.preview(item_id, name)
            for item_id, name in self.files().items()
            if wanted in title(name).casefold()
        ]
        return {"metas": metas[skip : skip + PAGE]}

    def meta(self, item_id: str) -> dict[str, object]:
        name = self.files().get(item_id)
        return {"meta": self.preview(item_id, name) if name else None}

    def streams(self, item_id: str) -> dict[str, object]:
        name = self.files().get(item_id)
        if not name:
            return {"streams": []}
        path = self.media_dir / name
        return {
            "streams": [
                {
                    "url": f"{self.public_url}/media/{quote(name)}",
                    "name": "Arquivo local",
                    "title": name,
                    "subtitles": self.subtitles(name),
                    "behaviorHints": {
                        "filename": name,
                        "videoSize": path.stat().st_size,
                        "notWebReady": path.suffix.lower() in {".mkv", ".ts"},
                    },
                }
            ]
        }

    def media_path(self, name: str) -> Path | None:
        """Arquivo de ``media_dir`` (ou de uma subpasta, para segmentos HLS)."""
        candidate = (self.media_dir / name).resolve()
        root = self.media_dir.resolve()
        if root not in candidate.parents or not candidate.is_file():
            return None
        return candidate


def parse_extra(segment: str) -> dict[str, str]:
    extra: dict[str, str] = {}
    for pair in segment.split("&"):
        name, _, value = pair.partition("=")
        if name:
            extra[unquote(name)] = unquote(value)
    return extra


def route(library: Library, path: str) -> dict[str, object] | None:
    """Resposta JSON para ``path``, ou ``None`` quando a rota não existe."""
    if path == "/manifest.json":
        return MANIFEST
    if not path.endswith(".json"):
        return None
    parts = path[: -len(".json")].strip("/").split("/")
    if parts[:3] == ["catalog", "movie", "pasta"] and len(parts) in {3, 4}:
        extra = parse_extra(parts[3]) if len(parts) == 4 else {}
        skip = extra.get("skip", "0")
        return library.catalog(
            extra.get("search", ""), int(skip) if skip.isdigit() else 0
        )
    if len(parts) == 3 and parts[1] == "movie":
        if parts[0] == "meta":
            return library.meta(unquote(parts[2]))
        if parts[0] == "stream":
            return library.streams(unquote(parts[2]))
    return None


def parse_range(header: str, size: int) -> tuple[int, int] | None:
    """``(início, fim)`` de um ``Range`` simples; ``None`` se inválido."""
    match = _RANGE_RE.match(header.strip())
    if not match or (not match.group(1) and not match.group(2)):
        return None
    if not match.group(1):
        length = int(match.group(2))
        return (max(0, size - length), size - 1) if length else None
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else size - 1
    if start >= size or end < start:
        return None
    return start, min(end, size - 1)


def make_handler(library: Library) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args: object) -> None:
            return

        def _json(self, payload: dict[str, object]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            # Os clientes de addon rodam em outra origem (app, navegador).
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "max-age=60")
            self.end_headers()
            self.wfile.write(body)

        def _media(self, name: str) -> None:
            path = library.media_path(name)
            if path is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            size = path.stat().st_size
            start, end, status = 0, max(size - 1, 0), HTTPStatus.OK
            header = self.headers.get("Range")
            if header:
                wanted = parse_range(header, size)
                if wanted is None:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end = wanted
                status = HTTPStatus.PARTIAL_CONTENT
            length = end - start + 1 if size else 0
            kind = (
                "application/vnd.apple.mpegurl"
                if path.suffix.lower() == ".m3u8"
                else mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            )
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Access-Control-Allow-Origin", "*")
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            with path.open("rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(_CHUNK, remaining))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    remaining -= len(chunk)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path.startswith("/media/"):
                self._media(unquote(path[len("/media/") :]))
                return
            payload = route(library, path)
            if payload is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._json(payload)

        do_HEAD = do_GET  # noqa: N815

    return Handler


def build_server(
    media_dir: Path, host: str, port: int, public_url: str = ""
) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(Library(media_dir, "")))
    bound = server.server_address[1]
    library = Library(media_dir, public_url or f"http://{host}:{bound}")
    server.RequestHandlerClass = make_handler(library)
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--media-dir", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7000)
    parser.add_argument(
        "--public-url",
        default="",
        help="URL pela qual os players alcançam este addon (padrão: host e porta)",
    )
    args = parser.parse_args(argv)
    if not args.media_dir.is_dir():
        parser.error(f"pasta não encontrada: {args.media_dir}")
    server = build_server(args.media_dir, args.host, args.port, args.public_url)
    print(f"addon em http://{args.host}:{server.server_address[1]}/manifest.json")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
