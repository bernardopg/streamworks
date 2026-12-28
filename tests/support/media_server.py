"""Servidores de mídia sintéticos em HTTP local (ADD-10).

Um processo HTTP serve de Jellyfin/Emby, de Plex (e ``plex.tv``) e de WebDAV,
conforme o estado passado. As respostas copiam o formato visto no Jellyfin
12.4.0, no Emby 4.10.3.0, no Plex Media Server 1.43.6 e no httpd 2.4; os nomes
e as credenciais são inventados.
"""

import base64
import json
import re
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit
from xml.sax.saxutils import escape

VIDEO = bytes(range(256)) * 40
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
SRT = "1\n00:00:01,000 --> 00:00:04,000\nOlá\n".encode()
PASSWORD = "senha-sintetica"


class Reply:
    def __init__(self, status=200, body=b"", kind="application/json", **headers):
        self.status = status
        #: Evento que a resposta espera depois do corpo, com a conexão aberta.
        self.stall = None
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = {"Content-Type": kind} | {
            name.replace("_", "-"): value for name, value in headers.items()
        }


def ranged(wanted, kind="video/mp4"):
    if not wanted:
        return Reply(200, VIDEO, kind, Accept_Ranges="bytes")
    first, _, last = wanted.removeprefix("bytes=").partition("-")
    start, end = int(first), int(last or len(VIDEO) - 1)
    if start >= len(VIDEO):
        return Reply(416)
    return Reply(
        206,
        VIDEO[start : end + 1],
        kind,
        Content_Range=f"bytes {start}-{end}/{len(VIDEO)}",
    )


class Backend:
    """Comum a todos: histórico de pedidos e respostas forçadas."""

    def __init__(self):
        #: ``(método, caminho, consulta, cabeçalhos, corpo)``
        self.calls = []
        #: Pedaço do caminho -> resposta no lugar da normal, ou função que a dá
        #: (``None``: a normal).
        self.answers = {}
        #: Pedaço do caminho -> evento que o pedido espera antes de responder.
        self.waits = {}

    def paths(self, method=None):
        return [call[1] for call in self.calls if method in (None, call[0])]

    def handle(self, method, target, headers, body):
        parsed = urlsplit(target)
        path = unquote(parsed.path)
        query = {name: values[0] for name, values in parse_qs(parsed.query).items()}
        self.calls.append((method, path, query, headers, body))
        for part, event in list(self.waits.items()):
            if part in path:
                event.wait(5)
        for part, answer in self.answers.items():
            if part in path:
                found = answer() if callable(answer) else answer
                if found is not None:
                    return found
        return self.answer(method, path, query, headers, body)


def movie(number, **extra):
    return {
        "Id": f"filme{number:04d}",
        "Name": f"Filme {number:04d}",
        "Type": "Movie",
        "ProductionYear": 2000 + number % 20,
        "RunTimeTicks": 600 * 10_000_000,
        "ImageTags": {"Primary": "capa1"},
        "BackdropImageTags": ["fundo1"],
        "Genres": ["Drama"],
        "CommunityRating": 7.25,
        "Overview": "Sinopse sintética.",
        **extra,
    }


class Jellyfin(Backend):
    def __init__(self, product="Jellyfin Server", movies=3):
        super().__init__()
        self.product = product
        self.tokens = {}
        self.api_key = "chave-de-api-sintetica"
        self.users = [{"Id": "u1", "Name": "Ana"}]
        self.views = [
            {"Id": "v1", "Name": "Filmes", "CollectionType": "movies"},
            {"Id": "v2", "Name": "Séries", "CollectionType": "tvshows"},
            {"Id": "v3", "Name": "Tudo"},
            {"Id": "v4", "Name": "Músicas", "CollectionType": "music"},
            {"Id": "../v5", "Name": "Id ruim", "CollectionType": "movies"},
        ]
        self.movies = [movie(number) for number in range(movies)]
        #: Filmes e bibliotecas de outras contas; sem entrada, os de todos.
        self.movies_of = {}
        self.views_of = {}
        self.series = [{"Id": "serie1", "Name": "Série Um", "Type": "Series"}]
        self.episodes = [
            {
                "Id": f"ep{number}",
                "Name": f"Episódio {number}",
                "ParentIndexNumber": 1,
                "IndexNumber": number,
                "ImageTags": {"Primary": "e1"} if number == 1 else {},
            }
            for number in range(1, 4)
        ]
        self.direct = True
        self.positions = {}

    def expire(self):
        self.tokens.clear()

    def token_of(self, headers):
        found = re.search(r'Token="([^"]*)"', headers.get("Authorization", ""))
        return found.group(1) if found else ""

    def answer(self, method, path, query, headers, body):
        if path == "/System/Info/Public":
            public = {"Id": "srv", "Version": "12.4.0", "ServerName": "sintetico"}
            if self.product:
                public["ProductName"] = self.product
            return Reply(200, public)
        if path == "/Users/AuthenticateByName":
            sent = json.loads(body)
            user = next(
                (row for row in self.users if row["Name"] == sent["Username"]), None
            )
            if user is None or sent["Pw"] != PASSWORD:
                return Reply(401)
            token = f"token-sintetico-{len(self.calls):04d}"
            self.tokens[token] = user["Id"]
            return Reply(200, {"User": user, "AccessToken": token})
        if "/Images/" in path:
            return Reply(200, PNG, "image/png")
        token = self.token_of(headers)
        if token != self.api_key and token not in self.tokens:
            return Reply(401)
        if path == "/Users":
            return Reply(200, self.users)
        if path in {"/UserViews", "/Users/u1/Views"}:
            emby = "jellyfin" not in self.product.lower()
            if emby != (path == "/Users/u1/Views"):
                return Reply(404)
            return Reply(
                200, {"Items": self.views_of.get(self.tokens.get(token), self.views)}
            )
        if path == "/Items":
            return Reply(200, {"Items": self.items(query)})
        if path == "/Shows/serie1/Episodes":
            first = int(query["startIndex"])
            page = self.episodes[first : first + int(query["limit"])]
            return Reply(200, {"Items": page})
        if path.endswith("/PlaybackInfo"):
            return self.playback(path.split("/")[2], token)
        if path.endswith("/Stream.srt"):
            return Reply(200, SRT, "text/plain")
        if path.endswith("/master.m3u8"):
            return Reply(200, self.master(token), "application/vnd.apple.mpegurl")
        if path.endswith("/main.m3u8"):
            text = (
                "#EXTM3U\n#EXTINF:3,\n"
                f"hls1/main/0.ts?ApiKey={token}&runtimeTicks=0\n#EXT-X-ENDLIST\n"
            )
            return Reply(200, text.encode(), "application/x-mpegURL")
        if path.endswith(".ts"):
            return Reply(200, b"G" * 188, "video/mp2t")
        if "/stream." in path:
            return ranged(headers.get("Range"))
        if path == "/Sessions/Logout":
            self.tokens.pop(token, None)
            return Reply(204)
        if path.startswith("/Sessions/Playing") or path.endswith("/UserData"):
            self.positions[path] = json.loads(body)
            return Reply(204)
        return Reply(404)

    def items(self, query):
        movies = self.movies_of.get(query["userId"], self.movies)
        rows = self.series if query.get("includeItemTypes") == "Series" else movies
        if "ids" in query:
            rows = [row for row in [*movies, *self.series] if row["Id"] == query["ids"]]
        if "searchTerm" in query:
            rows = [
                row
                for row in rows
                if query["searchTerm"].lower() in row["Name"].lower()
            ]
        first = int(query.get("startIndex", 0))
        return rows[first : first + int(query.get("limit", 100))]

    def master(self, token):
        return (
            "#EXTM3U\n"
            f'#EXT-X-MEDIA:TYPE=SUBTITLES,URI="legenda.m3u8?api_key={token}"\n'
            "#EXT-X-STREAM-INF:BANDWIDTH=1\n"
            f"main.m3u8?MediaSourceId=m1&ApiKey={token}\n"
            f"https://fora.exemplo.invalid/x.m3u8?ApiKey={token}\n"
        ).encode()

    def playback(self, item, token):
        if item not in {row["Id"] for row in [*self.movies, *self.episodes]}:
            return Reply(404)
        media = {
            "Id": "m1",
            "Name": "Filme 1080p",
            "Container": "mp4" if self.direct else "mkv",
            "Size": len(VIDEO),
            "SupportsDirectPlay": self.direct,
            "MediaStreams": [
                {"Type": "Video", "Codec": "h264", "Height": 1080, "Width": 1920},
                {"Type": "Audio", "Codec": "aac"},
                {
                    "Type": "Subtitle",
                    "Index": 2,
                    "Language": "por",
                    "IsTextSubtitleStream": True,
                    "DeliveryUrl": f"/Videos/{item}/m1/Subtitles/2/0/Stream.srt?ApiKey={token}",
                },
                {"Type": "Subtitle", "Index": 3, "IsTextSubtitleStream": False},
            ],
        }
        if not self.direct:
            media["TranscodingUrl"] = (
                f"/videos/{item}/master.m3u8?MediaSourceId=m1&PlaySessionId=s1&ApiKey={token}"
            )
        return Reply(
            200, {"MediaSources": [media, {"Id": "../x"}], "PlaySessionId": "s1"}
        )


class Plex(Backend):
    """O servidor e o ``plex.tv`` no mesmo endereço."""

    def __init__(self):
        super().__init__()
        self.url = ""
        self.token = "token-do-servidor-plex"
        self.account = "token-da-conta-plex"
        self.machine = "maquina1"
        self.linked = False
        self.pin = {"id": 77, "code": "AB12", "expiresIn": 900, "authToken": None}
        self.movies = [
            {
                "ratingKey": str(number),
                "title": f"Filme {number:03d}",
                "year": 2015,
                "summary": "Sinopse.",
                "thumb": f"/library/metadata/{number}/thumb/1",
                "art": "https://fora.exemplo.invalid/a.jpg",
                "duration": 600_000,
                "Genre": [{"tag": "Drama"}],
                "audienceRating": 8,
            }
            for number in range(1, 4)
        ]
        self.media = [self.version("mp4", "h264", "aac")]

    @staticmethod
    def version(container, video, audio, parts=1):
        return {
            "container": container,
            "videoCodec": video,
            "audioCodec": audio,
            "height": 720,
            "width": 1280,
            "Part": [
                {
                    "key": f"/library/parts/{number}/1/file.{container}",
                    "size": len(VIDEO),
                    "Stream": [
                        {"streamType": 1},
                        {
                            "streamType": 3,
                            "codec": "srt",
                            "key": "/library/streams/5",
                            "languageTag": "pt",
                        },
                        {"streamType": 3, "codec": "srt"},
                        {"streamType": 3, "codec": "pgs", "key": "/library/streams/6"},
                    ],
                }
                for number in range(1, parts + 1)
            ],
        }

    def resources(self):
        return [
            {
                "name": "Casa",
                "provides": "server",
                "clientIdentifier": self.machine,
                "accessToken": self.token,
                "owned": True,
                "connections": [
                    {"uri": "https://relay.exemplo.invalid:443", "relay": True},
                    {
                        "uri": "https://casa.exemplo.invalid:32400",
                        "address": "127.0.0.1",
                        "port": urlsplit(self.url).port,
                        "local": True,
                    },
                ],
            },
            {
                "name": "Player",
                "provides": "client",
                "clientIdentifier": "c",
                "accessToken": "abcdef",
            },
        ]

    def answer(self, method, path, query, headers, body):
        token = headers.get("X-Plex-Token", "")
        if path == "/api/v2/pins" and method == "POST":
            return Reply(201, self.pin)
        if path == "/api/v2/pins/77":
            return Reply(
                200, {**self.pin, "authToken": self.account if self.linked else None}
            )
        if path == "/api/v2/resources":
            return Reply(200, self.resources()) if token == self.account else Reply(401)
        if path == "/identity":
            return Reply(
                200,
                {
                    "MediaContainer": {
                        "machineIdentifier": self.machine,
                        "version": "1.43.6.1-ab",
                    }
                },
            )
        if token != self.token:
            return Reply(401)
        if path == "/library/sections":
            rows = [
                {"key": "1", "type": "movie", "title": "Filmes"},
                {"key": "2", "type": "show", "title": "Séries"},
                {"key": "3", "type": "artist", "title": "Músicas"},
            ]
            return self.container(Directory=rows)
        if path.startswith("/library/sections/"):
            first = int(query["X-Plex-Container-Start"])
            rows = [
                row for row in self.movies if query.get("title", "") in row["title"]
            ]
            return self.container(
                Metadata=rows[first : first + int(query["X-Plex-Container-Size"])]
            )
        if path.endswith("/allLeaves"):
            rows = [
                {"ratingKey": "50", "title": "Piloto", "parentIndex": 1, "index": 1},
                {"title": "sem id"},
            ]
            return self.container(
                Metadata=rows if query["X-Plex-Container-Start"] == "0" else []
            )
        found = re.fullmatch(r"/library/metadata/(\d+)", path)
        if found:
            rows = [row for row in self.movies if row["ratingKey"] == found.group(1)]
            if not rows:
                return Reply(404)
            return self.container(Metadata=[{**rows[0], "Media": self.media}])
        if path == "/photo/:/transcode":
            return Reply(200, PNG, "image/png")
        if path.startswith("/library/parts/"):
            return ranged(headers.get("Range"))
        if path == "/library/streams/5":
            return Reply(200, SRT, "text/plain")
        if path.endswith("/start.m3u8"):
            text = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nsession/x/base/index.m3u8\n"
            return Reply(200, text.encode(), "application/vnd.apple.mpegurl")
        if path in {"/:/timeline", "/:/scrobble"} or path.endswith("/universal/stop"):
            return Reply(200, b"", "text/plain")
        return Reply(404)

    @staticmethod
    def container(**fields):
        return Reply(200, {"MediaContainer": fields})


class Dav(Backend):
    """Pastas como dicionário aninhado; arquivo é o tamanho."""

    def __init__(self, tree, root="/dav"):
        super().__init__()
        self.tree = tree
        self.root = root
        self.token = ""

    def answer(self, method, path, query, headers, body):
        pair = base64.b64encode(f"ana:{PASSWORD}".encode()).decode()
        wanted = f"Bearer {self.token}" if self.token else f"Basic {pair}"
        if headers.get("Authorization") != wanted:
            return Reply(401)
        node = self.tree
        for part in path.removeprefix(self.root).strip("/").split("/"):
            if part:
                node = node.get(part) if isinstance(node, dict) else None
        if node is None:
            return Reply(404)
        if method == "GET":
            if path.endswith(".srt"):
                return Reply(200, SRT, "text/plain")
            return ranged(headers.get("Range"), "text/html")
        assert headers["Depth"] == "1" and b"propfind" in body
        base = path.rstrip("/") + "/"
        rows = [self.row(base, None)]
        for name, child in node.items():
            folder = isinstance(child, dict)
            rows.append(
                self.row(
                    base + name + ("/" if folder else ""), None if folder else child
                )
            )
        text = '<?xml version="1.0"?><D:multistatus xmlns:D="DAV:">' + "".join(rows)
        return Reply(207, (text + "</D:multistatus>").encode(), "application/xml")

    @staticmethod
    def row(path, size):
        prop = (
            "<D:resourcetype><D:collection/></D:resourcetype>"
            if size is None
            else f"<D:resourcetype/><D:getcontentlength>{size}</D:getcontentlength>"
        )
        return (
            f"<D:response><D:href>{escape(quote(path))}</D:href><D:propstat>"
            f"<D:prop>{prop}</D:prop></D:propstat></D:response>"
        )


@contextmanager
def media_server(backend):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self):
            size = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(size)
            answer = backend.handle(self.command, self.path, dict(self.headers), body)
            try:
                self.send_response(answer.status)
                for name, value in answer.headers.items():
                    if value:
                        self.send_header(name, value)
                # Valor vazio: resposta sem tamanho, que acaba com a conexão.
                if "Content-Length" not in answer.headers:
                    self.send_header("Content-Length", str(len(answer.body)))
                self.end_headers()
                self.wfile.write(answer.body)
                if answer.stall:
                    self.wfile.flush()
                    answer.stall.wait(5)
            except ConnectionError:
                pass  # o cliente desistiu: é o que alguns testes provocam

        do_GET = do_POST = do_PROPFIND = reply

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    backend.url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield backend
    finally:
        for event in backend.waits.values():
            event.set()
        server.shutdown()
        server.server_close()
        thread.join()
