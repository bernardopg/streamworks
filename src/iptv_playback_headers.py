"""Contexto HTTP de playlists compartilhado pelo validador e pelos catálogos."""

from __future__ import annotations

from typing import Iterable, Mapping
from urllib.parse import parse_qsl, urlencode

_PLAYBACK_HEADER_NAMES = {
    "user-agent": "User-Agent",
    "referer": "Referer",
    "referrer": "Referer",
    "origin": "Origin",
    "cookie": "Cookie",
}
_FORBIDDEN_PLAYBACK_HEADERS = {
    "authorization",
    "connection",
    "content-length",
    "host",
    "proxy-authorization",
    "proxy-connection",
    "transfer-encoding",
}


def _safe_playback_header(name: str, value: str) -> tuple[str, str] | None:
    """Normaliza headers M3U sem permitir injeção CRLF ou hop-by-hop."""
    clean_name = name.strip().casefold().removeprefix("http-")
    clean_value = value.strip().strip('"')
    if (
        not clean_value
        or len(clean_value) > 2048
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
        or clean_name in _FORBIDDEN_PLAYBACK_HEADERS
    ):
        return None
    canonical = _PLAYBACK_HEADER_NAMES.get(clean_name)
    if canonical is None:
        return None
    return canonical, clean_value


def playback_headers(extra: Iterable[str]) -> dict[str, str]:
    """Extrai contexto HTTP seguro de EXTVLCOPT/KODIPROP da entrada."""
    headers: dict[str, str] = {}
    for raw in extra:
        name = value = ""
        if raw.startswith("#EXTVLCOPT:") and "=" in raw:
            name, value = raw.removeprefix("#EXTVLCOPT:").split("=", 1)
            if name.casefold() == "http-extra-headers":
                for nested_name, nested_value in parse_qsl(
                    value, keep_blank_values=False
                ):
                    safe = _safe_playback_header(nested_name, nested_value)
                    if safe:
                        headers[safe[0]] = safe[1]
                continue
        elif raw.startswith("#KODIPROP:inputstream.adaptive.stream_headers="):
            value = raw.split("=", 1)[1]
            for nested_name, nested_value in parse_qsl(value, keep_blank_values=False):
                safe = _safe_playback_header(nested_name, nested_value)
                if safe:
                    headers[safe[0]] = safe[1]
            continue
        else:
            continue
        safe = _safe_playback_header(name, value)
        if safe:
            headers[safe[0]] = safe[1]
    return headers


def sanitize_playback_headers(values: Mapping[str, object]) -> dict[str, str]:
    """Filtra também o JSON do catálogo antes de entregá-lo ao cliente."""
    headers: dict[str, str] = {}
    for name, value in values.items():
        if isinstance(value, str):
            safe = _safe_playback_header(name, value)
            if safe:
                headers[safe[0]] = safe[1]
    return headers


def split_playback_url(url: str) -> tuple[str, list[str]]:
    """Converte a anotação Kodi URL|headers para metadata M3U preservável."""
    clean, separator, query = url.partition("|")
    if not separator or "=" not in query:
        return url, []
    headers = sanitize_playback_headers(dict(parse_qsl(query)))
    return clean, (
        ["#EXTVLCOPT:http-extra-headers=" + urlencode(headers)] if headers else []
    )
