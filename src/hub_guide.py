"""Guia "agora / a seguir" do Hub a partir dos XMLTV de `config/epgs.txt`.

O pipeline só usa os EPGs no cabeçalho `url-tvg` das playlists; o Hub não
tinha guia nenhum. Este módulo baixa os XMLTV em segundo plano, lê em
streaming (`iterparse`) e guarda só o necessário: programas dos `tvg-id`
presentes no catálogo, dentro de uma janela curta em torno de agora. Assim um
guia de dezenas de MB vira um índice de poucos MB em memória.

Nada aqui bloqueia uma requisição: `/api/guide` responde com o que já estiver
indexado e dispara a atualização quando o índice está velho.
"""

from __future__ import annotations

import gzip
import io
import threading
import time
import xml.etree.ElementTree as ElementTree
from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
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
DOWNLOAD_TIMEOUT_SECONDS = 60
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


def parse_xmltv_time(value: str) -> float | None:
    """`20261101143000 +0000` (fuso opcional; sem fuso vale UTC) → epoch."""
    text = (value or "").strip()
    if len(text) < 14:
        return None
    stamp, _, offset = text.partition(" ")
    try:
        moment = datetime.strptime(stamp[:14], "%Y%m%d%H%M%S")
    except ValueError:
        return None
    if offset:
        try:
            moment = datetime.strptime(f"{stamp[:14]} {offset}", "%Y%m%d%H%M%S %z")
        except ValueError:
            return None
    else:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def _clip(text: str | None, limit: int) -> str:
    value = " ".join((text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def parse_xmltv(
    stream: IO[bytes],
    wanted_ids: set[str] | None,
    *,
    window_start: float,
    window_end: float,
) -> dict[str, list[Programme]]:
    """Lê `<programme>` em streaming, filtrando por canal e janela de tempo."""
    found: dict[str, list[Programme]] = {}
    for _event, element in ElementTree.iterparse(stream, events=("end",)):
        if element.tag != "programme":
            if element.tag == "channel":
                element.clear()
            continue
        channel = (element.get("channel") or "").strip().lower()
        start = parse_xmltv_time(element.get("start", ""))
        stop = parse_xmltv_time(element.get("stop", ""))
        if (
            channel
            and (wanted_ids is None or channel in wanted_ids)
            and start is not None
            and stop is not None
            and stop > start
            and stop >= window_start
            and start <= window_end
        ):
            title = _clip(element.findtext("title"), TITLE_LIMIT)
            if title:
                found.setdefault(channel, []).append(
                    Programme(
                        start,
                        stop,
                        title,
                        _clip(element.findtext("desc"), DESCRIPTION_LIMIT),
                    )
                )
        element.clear()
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
    ) -> None:
        self._urls = urls
        self._wanted_ids = wanted_ids
        self._fetch = fetch
        self._clock = clock
        self._start_thread = start_thread or self._daemon_thread
        self._lock = threading.Lock()
        self._programmes: dict[str, list[Programme]] = {}
        self._starts: dict[str, list[float]] = {}
        self._built_at = 0.0
        self._loading = False
        self._errors: list[str] = []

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

    def ensure_fresh(self) -> None:
        with self._lock:
            stale = self._clock() - self._built_at >= REFRESH_SECONDS
            if self._loading or not stale:
                return
            self._loading = True
        self._start_thread(self.rebuild)

    def rebuild(self) -> None:
        now = self._clock()
        wanted = {str(item).strip().lower() for item in self._wanted_ids() if item}
        merged: dict[str, list[Programme]] = {}
        errors: list[str] = []
        try:
            for url in self._urls():
                try:
                    found = parse_xmltv(
                        _open_guide(self._fetch(url)),
                        wanted or None,
                        window_start=now - WINDOW_BEFORE_SECONDS,
                        window_end=now + WINDOW_AFTER_SECONDS,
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
            with self._lock:
                self._programmes = indexed
                self._starts = {
                    channel: [item.start for item in items]
                    for channel, items in indexed.items()
                }
                self._built_at = now
                self._loading = False
                self._errors = errors

    def lookup(self, ids: Iterable[str]) -> dict[str, dict[str, object]]:
        now = self._clock()
        result: dict[str, dict[str, object]] = {}
        with self._lock:
            for raw_id in ids:
                channel = str(raw_id).strip().lower()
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


def _safe_host(url: str) -> str:
    # URLs de guia credenciado (epgs.local.txt) levam usuário/senha na query.
    return urlparse(url).hostname or "guia"
