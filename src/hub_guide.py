"""Guia "agora / a seguir" do Hub e do app a partir dos XMLTV de `config/epgs.txt`.

O pipeline só usa os EPGs no cabeçalho `url-tvg` das playlists; o Hub não
tinha guia nenhum. Este módulo baixa os XMLTV em segundo plano, lê em
streaming (`iterparse`) e guarda só o necessário: programas dos `tvg-id`
presentes no catálogo, dentro de uma janela curta em torno de agora. Assim um
guia de dezenas de MB vira um índice de poucos MB em memória.

Nada aqui bloqueia uma requisição: `/api/guide` responde com o que já estiver
indexado e dispara a atualização quando o índice está velho.

Montar o índice é trabalho de CPU (dezenas de XMLTV). Onde o servidor é fraco,
quem monta é a máquina de cálculo: `python src/hub_guide.py build` grava o
índice pronto em `data/guide/index.json.gz`, a publicação o leva ao host e o
control-room só o carrega. Sem esse arquivo, ou com ele velho, o control-room
volta a montar sozinho.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import re
import sys
import threading
import time
import unicodedata
import xml.etree.ElementTree as ElementTree
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, cast
from urllib.parse import urlparse
from urllib.request import Request, urlopen

#: Reindexa a cada 6 h; os XMLTV públicos costumam sair 1x por dia.
REFRESH_SECONDS = 6 * 3600
#: Janela guardada: 2 h para trás (programa em curso) e 18 h para frente.
WINDOW_BEFORE_SECONDS = 2 * 3600
WINDOW_AFTER_SECONDS = 18 * 3600
#: Guias comunitários chegam a ~30 MB sem compressão; acima disso, desiste.
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 30
#: Downloads simultâneos. O parse segue em série, na ordem de `epgs.txt`.
FETCH_PARALLEL = 4
#: Sem nenhum guia indexado e com erro de download, tenta de novo em 15 min em
#: vez de ficar 6 h vazio por causa de uma queda de rede.
RETRY_SECONDS = 15 * 60
SNAPSHOT_SCHEMA = "streamworks-guide/v1"
#: O índice pronto vale 12 h: a janela guarda 18 h para frente e a máquina de
#: cálculo o refaz a cada 6 h. Passou disso, ela está fora do ar.
SNAPSHOT_MAX_AGE_SECONDS = 12 * 3600
_TVG_ID = re.compile(r'tvg-id="([^"]+)"')
_TVG_NAME = re.compile(r'tvg-name="([^"]+)"')
_TVG_COUNTRY = re.compile(r'tvg-country="([A-Za-z]{2})"')
MAX_IDS_PER_REQUEST = 200
TITLE_LIMIT = 160
DESCRIPTION_LIMIT = 280


@dataclass(frozen=True)
class Programme:
    start: float
    stop: float
    title: str
    description: str = ""

    def as_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "title": self.title,
            "start": int(self.start),
            "stop": int(self.stop),
        }
        if self.description:
            data["description"] = self.description
        return data


_QUALITY_TOKEN = re.compile(
    r"\b(?:uhd|fhd|hd|sd|4k|hevc|h265|1080p?|720p?|576p?|480p?)\b"
)
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
#: Alguns guias preenchem o canal sem programação com um programa fictício
#: ("No Data"). Mostrar "Agora No Data" é pior do que não mostrar guia.
_PLACEHOLDER_TITLE = re.compile(
    r"no data|no information|no programme? (?:data|info(?:rmation)?)( available)?"
    r"|sem (?:informa[cç][aã]o|programa[cç][aã]o|dados)|to be announced|tba|n/?a|-+",
    re.IGNORECASE,
)
#: Chaves curtas ("tv", "a1") casariam canais sem relação.
_MIN_KEY_LENGTH = 3


def guide_key(text: str) -> str:
    """Forma comparável de um id ou nome de canal, sem acento, caixa e qualidade.

    `TyC Sports.ar`, `TyCSports.ar` e `tyc sports.ar` viram `tycsportsar`. O
    sufixo de país fica na chave, então `canal5.mx` não casa com `canal5.sv`.
    """
    plain = unicodedata.normalize("NFKD", text or "")
    plain = plain.encode("ascii", "ignore").decode("ascii").lower()
    key = _NOT_ALNUM.sub("", _QUALITY_TOKEN.sub(" ", plain))
    return key if len(key) >= _MIN_KEY_LENGTH else ""


def name_key(name: str, country: str) -> str:
    """Nome de canal com o país: "Globo RJ" do Brasil vira `globorj.br`.

    O país é obrigatório porque o mesmo nome existe em vários lugares com
    grades diferentes ("Cartoon Network", "24 Horas").
    """
    key = guide_key(name)
    return f"{key}.{country.strip().lower()}" if key and country.strip() else ""


def _offset_seconds(offset: str) -> float | None:
    """`+0100`/`-0330` sem passar pelo `strptime`, que é o gargalo do parse."""
    if len(offset) == 5 and offset[0] in "+-" and offset[1:].isdigit():
        seconds = int(offset[1:3]) * 3600 + int(offset[3:5]) * 60
        return float(-seconds if offset[0] == "-" else seconds)
    try:
        parsed = datetime.strptime(offset, "%z").utcoffset()
    except ValueError:
        return None
    return parsed.total_seconds() if parsed is not None else None


def parse_xmltv_time(value: str) -> float | None:
    """`20261101143000 +0000` (fuso opcional; sem fuso vale UTC) → epoch."""
    text = (value or "").strip()
    if len(text) < 14:
        return None
    stamp, _, offset = text.partition(" ")
    digits = stamp[:14]
    if not digits.isdigit():
        return None
    try:
        moment = datetime(
            int(digits[0:4]),
            int(digits[4:6]),
            int(digits[6:8]),
            int(digits[8:10]),
            int(digits[10:12]),
            int(digits[12:14]),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None
    shift = 0.0
    if offset:
        parsed = _offset_seconds(offset.strip())
        if parsed is None:
            return None
        shift = parsed
    return moment.timestamp() - shift


def _clip(text: str | None, limit: int) -> str:
    value = " ".join((text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def parse_xmltv(
    stream: IO[bytes],
    wanted_ids: set[str] | None,
    *,
    window_start: float,
    window_end: float,
    wanted_keys: set[str] | frozenset[str] | None = None,
    aliases: dict[str, str] | None = None,
    wanted_names: set[str] | frozenset[str] = frozenset(),
    names: dict[str, str] | None = None,
) -> dict[str, list[Programme]]:
    """Lê `<programme>` em streaming, filtrando por canal e janela de tempo.

    Um canal entra quando o id dele está em `wanted_ids` ou quando a chave
    (`guide_key`) do id ou de um `display-name` está em `wanted_keys`. Os ids
    do catálogo raramente batem letra por letra com os do guia. `aliases`
    recebe chave → id do guia para os canais que tiveram programa.

    `wanted_names` são nomes com país (`name_key`) de canais cujo id pode não
    existir em guia nenhum. O país do lado do guia é o sufixo do id
    (`globorj.br`); id sem ele não casa por nome. `names` recebe nome → id do
    guia.

    O canal é decidido antes das datas: a maior parte de um guia é de canal
    fora do catálogo, e converter as datas de todos custava minutos de CPU.
    """
    found: dict[str, list[Programme]] = {}
    accepted: dict[str, bool] = {}
    keys_of: dict[str, set[str]] = {}
    names_of: dict[str, set[str]] = {}

    def accept(channel: str, display_names: Iterable[str] = ()) -> bool:
        display_names = list(display_names)
        keys = {key for key in map(guide_key, (channel, *display_names)) if key}
        keys_of[channel] = keys
        if wanted_names:
            stem, _, country = channel.rpartition(".")
            named = {name_key(name, country) for name in (stem, *display_names)}
            names_of[channel] = named & wanted_names
        decision = (
            wanted_ids is None
            or channel in wanted_ids
            or bool(wanted_keys and not keys.isdisjoint(wanted_keys))
            or bool(names_of.get(channel))
        )
        accepted[channel] = decision
        return decision

    for _event, element in ElementTree.iterparse(stream, events=("end",)):
        if element.tag != "programme":
            if element.tag == "channel":
                channel = (element.get("id") or "").strip().lower()
                if channel:
                    accept(
                        channel,
                        [item.text or "" for item in element.iter("display-name")],
                    )
                element.clear()
            continue
        channel = (element.get("channel") or "").strip().lower()
        wanted = accepted.get(channel) if channel else False
        if wanted is None:
            wanted = accept(channel)
        if wanted:
            start = parse_xmltv_time(element.get("start", ""))
            stop = parse_xmltv_time(element.get("stop", ""))
            if (
                start is not None
                and stop is not None
                and stop > start
                and stop >= window_start
                and start <= window_end
            ):
                title = _clip(element.findtext("title"), TITLE_LIMIT)
                if title and not _PLACEHOLDER_TITLE.fullmatch(title):
                    found.setdefault(channel, []).append(
                        Programme(
                            start,
                            stop,
                            title,
                            _clip(element.findtext("desc"), DESCRIPTION_LIMIT),
                        )
                    )
        element.clear()
    if aliases is not None:
        for channel in found:
            for key in keys_of.get(channel, ()):
                aliases.setdefault(key, channel)
    if names is not None:
        for channel in found:
            for name in names_of.get(channel, ()):
                names.setdefault(name, channel)
    return found


def _open_guide(raw: bytes) -> IO[bytes]:
    if raw[:2] == b"\x1f\x8b":
        # Streaming: descomprimir tudo de uma vez custaria centenas de MB.
        return cast(IO[bytes], gzip.GzipFile(fileobj=io.BytesIO(raw)))
    return io.BytesIO(raw)


def download_guide(url: str, user_agent: str) -> bytes:
    request = Request(url, headers={"User-Agent": user_agent, "Accept": "*/*"})
    with urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        data = response.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise ValueError("guia excede o limite de download")
    return data


class GuideIndex:
    """Índice em memória, atualizado em uma thread de fundo."""

    def __init__(
        self,
        urls: Callable[[], list[str]],
        wanted_ids: Callable[[], Iterable[str]],
        *,
        fetch: Callable[[str], bytes],
        clock: Callable[[], float] = time.time,
        start_thread: Callable[[Callable[[], None]], None] | None = None,
        snapshot_path: Path | None = None,
        window_before: float = WINDOW_BEFORE_SECONDS,
        window_after: float = WINDOW_AFTER_SECONDS,
        channel_names: Mapping[str, set[str]] | None = None,
    ) -> None:
        #: `tvg-id` → nomes com país (`name_key`) das entradas que o usam.
        self._channel_names = channel_names or {}
        self._urls = urls
        self._wanted_ids = wanted_ids
        self._fetch = fetch
        self._clock = clock
        self._start_thread = start_thread or self._daemon_thread
        self._lock = threading.Lock()
        self._programmes: dict[str, list[Programme]] = {}
        self._starts: dict[str, list[float]] = {}
        self._aliases: dict[str, str] = {}
        self._built_at = 0.0
        self._refresh_after = REFRESH_SECONDS
        self._snapshot_path = snapshot_path
        # O guia das listas do usuário guarda dias para trás (catch-up).
        self._window_before = window_before
        self._window_after = window_after
        self._snapshot_mtime = 0.0
        self._snapshot_built_at = 0.0
        self._loading = False
        self._errors: list[str] = []
        self._built = threading.Event()

    @staticmethod
    def _daemon_thread(target: Callable[[], None]) -> None:
        threading.Thread(target=target, name="hub-guide", daemon=True).start()

    def status(self) -> dict[str, object]:
        with self._lock:
            return {
                "ready": self._built_at > 0,
                "loading": self._loading,
                "built_at": int(self._built_at),
                "channels": len(self._programmes),
                "errors": list(self._errors),
            }

    def _adopt_snapshot(self) -> bool:
        """Carrega o índice pronto; True enquanto ele dispensa montar aqui."""
        path = self._snapshot_path
        if path is None:
            return False
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return False
        with self._lock:
            if mtime != self._snapshot_mtime:
                # Arquivo ilegível também marca o mtime: não se relê a cada pedido.
                self._snapshot_mtime = mtime
                loaded = read_snapshot(path)
                self._snapshot_built_at = loaded.built_at if loaded else 0.0
                if loaded is not None and loaded.built_at >= self._built_at:
                    self._programmes = loaded.programmes
                    self._starts = {
                        channel: [item.start for item in items]
                        for channel, items in loaded.programmes.items()
                    }
                    self._aliases = loaded.aliases
                    self._built_at = loaded.built_at
                    self._errors = loaded.errors
            age = self._clock() - self._snapshot_built_at
        return age < SNAPSHOT_MAX_AGE_SECONDS

    def snapshot(self) -> dict[str, object]:
        """Índice inteiro em tipos de JSON, para `write_snapshot`."""
        with self._lock:
            return {
                "schema": SNAPSHOT_SCHEMA,
                "built_at": int(self._built_at),
                "errors": list(self._errors),
                "aliases": dict(self._aliases),
                "programmes": {
                    channel: [
                        [int(item.start), int(item.stop), item.title, item.description]
                        for item in items
                    ]
                    for channel, items in self._programmes.items()
                },
            }

    def wait_ready(self, timeout: float) -> bool:
        """Espera a primeira montagem terminar; ``True`` se já há índice."""
        with self._lock:
            if self._built_at > 0:
                return True
        return self._built.wait(timeout)

    def invalidate(self) -> None:
        """Força remontar no próximo uso (a lista de canais ou de guias mudou)."""
        with self._lock:
            self._built_at = 0.0

    def ensure_fresh(self) -> None:
        if self._adopt_snapshot():
            return
        with self._lock:
            stale = self._clock() - self._built_at >= self._refresh_after
            if self._loading or not stale:
                return
            self._loading = True
        self._start_thread(self.rebuild)

    def _fetch_all(self, urls: list[str]) -> Iterable[tuple[str, bytes | Exception]]:
        """Baixa em paralelo e entrega na ordem declarada, um lote por vez.

        O lote limita a memória: cada guia chega a dezenas de MB e o parse, que
        é em série, é mais lento que o download.
        """

        def fetch(url: str) -> tuple[str, bytes | Exception]:
            try:
                return url, self._fetch(url)
            except Exception as exc:  # um guia ruim não derruba os outros
                return url, exc

        with ThreadPoolExecutor(
            max_workers=FETCH_PARALLEL, thread_name_prefix="hub-guide-fetch"
        ) as pool:
            for start in range(0, len(urls), FETCH_PARALLEL):
                yield from pool.map(fetch, urls[start : start + FETCH_PARALLEL])

    def rebuild(self) -> None:
        now = self._clock()
        wanted = {str(item).strip().lower() for item in self._wanted_ids() if item}
        wanted_keys = {key for key in map(guide_key, wanted) if key}
        merged: dict[str, list[Programme]] = {}
        aliases: dict[str, str] = {}
        wanted_names = {
            name for names in self._channel_names.values() for name in names if name
        }
        by_name: dict[str, str] = {}
        errors: list[str] = []
        try:
            for url, raw in self._fetch_all(list(self._urls())):
                if isinstance(raw, Exception):
                    errors.append(f"{_safe_host(url)}: {type(raw).__name__}")
                    continue
                try:
                    found = parse_xmltv(
                        _open_guide(raw),
                        wanted or None,
                        window_start=now - self._window_before,
                        window_end=now + self._window_after,
                        wanted_keys=wanted_keys,
                        aliases=aliases,
                        wanted_names=wanted_names,
                        names=by_name,
                    )
                except Exception as exc:  # um guia ruim não derruba os outros
                    errors.append(f"{_safe_host(url)}: {type(exc).__name__}")
                    continue
                for channel, programmes in found.items():
                    # O 1º guia que cobre o canal vence: a ordem de epgs.txt é a
                    # preferência declarada e misturar fontes duplicaria horários.
                    merged.setdefault(channel, programmes)
        finally:
            indexed = {
                channel: sorted(items, key=lambda item: item.start)
                for channel, items in merged.items()
            }
            self._alias_by_name(indexed, aliases, by_name)
            with self._lock:
                self._programmes = indexed
                self._starts = {
                    channel: [item.start for item in items]
                    for channel, items in indexed.items()
                }
                self._aliases = {
                    key: channel
                    for key, channel in aliases.items()
                    if channel in indexed
                }
                self._built_at = now
                self._refresh_after = (
                    RETRY_SECONDS if errors and not indexed else REFRESH_SECONDS
                )
                self._loading = False
                self._errors = errors
            self._built.set()

    def _alias_by_name(
        self,
        indexed: Mapping[str, list[Programme]],
        aliases: dict[str, str],
        by_name: Mapping[str, str],
    ) -> None:
        """Dá guia, pelo nome, ao `tvg-id` que nenhum guia conhece.

        Metade dos canais de TV publicados tem um id que só a fonte ou o
        normalize entende. O apelido resolve no servidor: o id do canal, que é
        a identidade dele nas preferências, não muda. Id usado por canais de
        nomes diferentes só ganha guia se todos levarem ao mesmo.
        """
        for tvg_id, names in self._channel_names.items():
            key = guide_key(tvg_id)
            if not key or tvg_id in indexed or aliases.get(key) in indexed:
                continue
            targets = {by_name.get(name, "") for name in names}
            if len(targets) == 1 and (target := targets.pop()):
                aliases[key] = target

    def programmes(self, channel_id: str, start: float, end: float) -> list[Programme]:
        """Programas de um canal entre ``start`` e ``end`` (para o catch-up)."""
        channel = channel_id.strip().lower()
        with self._lock:
            if channel not in self._programmes:
                channel = self._aliases.get(guide_key(channel), "")
            return [
                item
                for item in self._programmes.get(channel, [])
                if item.start >= start and item.stop <= end
            ]

    def lookup(self, ids: Iterable[str]) -> dict[str, dict[str, object]]:
        now = self._clock()
        result: dict[str, dict[str, object]] = {}
        with self._lock:
            for raw_id in ids:
                channel = str(raw_id).strip().lower()
                if channel not in self._programmes:
                    # Sem id idêntico, vale o canal do guia de mesma chave.
                    channel = self._aliases.get(guide_key(channel), "")
                programmes = self._programmes.get(channel)
                if not programmes:
                    continue
                index = bisect_right(self._starts[channel], now) - 1
                current = programmes[index] if index >= 0 else None
                if current is not None and current.stop <= now:
                    current = None
                upcoming = (
                    programmes[index + 1] if index + 1 < len(programmes) else None
                )
                entry: dict[str, object] = {}
                if current is not None:
                    entry["now"] = current.as_dict()
                if upcoming is not None:
                    entry["next"] = upcoming.as_dict()
                if entry:
                    result[str(raw_id)] = entry
        return result


@dataclass(frozen=True)
class GuideSnapshot:
    built_at: float
    programmes: dict[str, list[Programme]]
    aliases: dict[str, str]
    errors: list[str]


def write_snapshot(index: GuideIndex, path: Path) -> None:
    """Grava o índice comprimido, com troca atômica do arquivo."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        with gzip.open(temporary, "wt", encoding="utf-8") as stream:
            json.dump(index.snapshot(), stream, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_snapshot(path: Path) -> GuideSnapshot | None:
    """Lê o índice pronto; None se o arquivo não é um índice válido."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            data = json.load(stream)
        if data["schema"] != SNAPSHOT_SCHEMA:
            return None
        programmes = {
            str(channel): [
                Programme(float(start), float(stop), str(title), str(description))
                for start, stop, title, description in items
            ]
            for channel, items in data["programmes"].items()
        }
        return GuideSnapshot(
            built_at=float(data["built_at"]),
            programmes=programmes,
            aliases={str(k): str(v) for k, v in data["aliases"].items()},
            errors=[str(item) for item in data["errors"]],
        )
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
        return None


def playlist_tvg_ids(path: Path) -> set[str]:
    """`tvg-id` das entradas de uma playlist M3U, em minúsculas."""
    ids: set[str] = set()
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if line.startswith("#EXTINF"):
                match = _TVG_ID.search(line)
                if match and match.group(1).strip():
                    ids.add(match.group(1).strip().lower())
    return ids


def playlist_channel_names(path: Path) -> dict[str, set[str]]:
    """`tvg-id` → nomes com país das entradas da playlist, para o guia.

    Entrada sem país entra com nome vazio: não casa com nada e impede que um
    id compartilhado por outro canal ganhe guia por engano.
    """
    names: dict[str, set[str]] = {}
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if not line.startswith("#EXTINF"):
                continue
            tvg_id, name, country = (
                match.group(1).strip() if match else ""
                for match in (
                    _TVG_ID.search(line),
                    _TVG_NAME.search(line),
                    _TVG_COUNTRY.search(line),
                )
            )
            if tvg_id:
                names.setdefault(tvg_id.lower(), set()).add(name_key(name, country))
    return names


def build_snapshot(
    playlist: Path,
    output: Path,
    *,
    urls: Callable[[], list[str]],
    fetch: Callable[[str], bytes],
    clock: Callable[[], float] = time.time,
) -> dict[str, object]:
    """Monta o índice dos canais da playlist e o grava em `output`.

    Sem nenhum canal indexado o arquivo anterior fica: um índice de 6 h atrás
    serve melhor do que um vazio.
    """
    wanted = playlist_tvg_ids(playlist)
    index = GuideIndex(
        urls,
        lambda: wanted,
        fetch=fetch,
        clock=clock,
        channel_names=playlist_channel_names(playlist),
    )
    index.rebuild()
    status = index.status()
    if status["channels"]:
        write_snapshot(index, output)
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Monta o índice do guia fora do control-room."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="baixa os XMLTV e grava o índice")
    build.add_argument("--playlist", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    from iptv_pipeline import USER_AGENT, load_epg_urls

    started = time.monotonic()
    status = build_snapshot(
        args.playlist,
        args.output,
        urls=load_epg_urls,
        fetch=lambda url: download_guide(url, USER_AGENT),
    )
    errors = cast(list[str], status["errors"])
    print(
        f"guia: {status['channels']} canais indexados em "
        f"{time.monotonic() - started:.0f}s; {len(errors)} guias com erro"
        + (f" ({', '.join(errors)})" if errors else "")
    )
    return 0 if status["channels"] else 1


def _safe_host(url: str) -> str:
    """Rótulo do guia para a lista de erros, que vai na resposta do `/api/guide`.

    Guia credenciado (usuário no endereço ou parâmetros na URL, como os
    `xmltv.php?username=...` de `epgs.local.txt`) não mostra nem o host: quem
    tem só um token de leitura não precisa saber qual painel o dono assina.
    """
    parsed = urlparse(url)
    if parsed.username is not None or parsed.query:
        return "guia privado"
    return parsed.hostname or "guia"


if __name__ == "__main__":
    sys.exit(main())  # pragma: no cover
