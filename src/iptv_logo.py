"""Coleta opcional, limitada e segura de logos declaradas em playlists."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import socket
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp.abc import ResolveResult


@dataclass(frozen=True)
class LogoResult:
    url: str
    status: str
    content_type: str = ""
    bytes_count: int = 0
    sha256: str = ""
    http_status: int | None = None
    error: str = ""
    duration_ms: float = 0.0
    final_url: str = ""
    etag: str = ""
    last_modified: str = ""


_CURATED_LOGO_BASE = "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries"
_COUNTRY_DIRECTORIES = {
    "ar": "argentina",
    "at": "austria",
    "au": "australia",
    "be": "belgium",
    "bo": "bolivia",
    "br": "brazil",
    "ca": "canada",
    "ch": "switzerland",
    "cl": "chile",
    "cn": "china",
    "co": "colombia",
    "cr": "costa-rica",
    "cz": "czech-republic",
    "de": "germany",
    "dk": "denmark",
    "do": "dominican-republic",
    "ec": "ecuador",
    "es": "spain",
    "fi": "finland",
    "fr": "france",
    "gb": "united-kingdom",
    "gr": "greece",
    "gt": "guatemala",
    "hk": "hong-kong",
    "hn": "honduras",
    "hu": "hungary",
    "ie": "ireland",
    "in": "india",
    "is": "iceland",
    "it": "italy",
    "jp": "japan",
    "kr": "south-korea",
    "lu": "luxembourg",
    "mx": "mexico",
    "my": "malaysia",
    "ni": "nicaragua",
    "nl": "netherlands",
    "no": "norway",
    "nz": "new-zealand",
    "pa": "panama",
    "pe": "peru",
    "ph": "philippines",
    "pl": "poland",
    "pr": "puerto-rico",
    "pt": "portugal",
    "py": "paraguay",
    "ro": "romania",
    "ru": "russia",
    "se": "sweden",
    "sg": "singapore",
    "sv": "el-salvador",
    "th": "thailand",
    "tr": "turkey",
    "tw": "taiwan",
    "ua": "ukraine",
    "uk": "united-kingdom",
    "us": "united-states",
    "uy": "uruguay",
    "ve": "venezuela",
    "za": "south-africa",
}


def normalize_logo_reference(value: str) -> str:
    """Retorna uma URL HTTP(S) de logo utilizável ou string vazia.

    Playlists públicas frequentemente colocam fragmentos de HTML, ``height=``
    ou esquemas digitados incorretamente em ``tvg-logo``. Remover esses valores
    cedo libera o fallback e evita repassar lixo aos clientes.
    """
    cleaned = value.strip()
    if not cleaned or any(ord(char) < 32 for char in cleaned):
        return ""
    parsed = urlsplit(cleaned)
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return ""
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        pass
    else:
        if not _is_public_address(str(address)):
            return ""
    return cleaned


def _logo_slug(value: str) -> str:
    value = value.replace("&", " and ")
    ascii_value = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    )
    ascii_value = re.sub(
        r"\b(?:fhd|uhd|hd|sd|4k|backup|live|canal|channel|tv|\d{3,4}p)\b",
        "",
        ascii_value.casefold(),
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")


def logo_candidates(
    *,
    title: str,
    tvg_id: str = "",
    explicit_url: str = "",
    country_code: str | None = None,
    fallback_with_explicit: bool = False,
    limit: int = 3,
) -> list[tuple[str, str, int]]:
    """Prioridade estável: declarada, curada conhecida e fallback gerado."""
    values: list[tuple[str, str, int]] = []
    explicit = normalize_logo_reference(explicit_url)
    if explicit:
        values.append((explicit, "playlist_explicit", 1))
    if explicit and not fallback_with_explicit:
        return values
    tvg_country = ""
    match = re.search(r"\.([a-z]{2})$", tvg_id.casefold())
    if match:
        tvg_country = match.group(1)
    # ``None`` mantém compatibilidade com chamadas antigas; o pipeline passa
    # explicitamente o país inferido (ou "" quando realmente desconhecido).
    code = (country_code if country_code is not None else tvg_country or "br").lower()
    directory = _COUNTRY_DIRECTORIES.get(code)
    if not directory:
        return values[:limit]
    base = _logo_slug(title)
    tvg = _logo_slug(re.sub(r"\.[a-z]{2,3}$", "", tvg_id.casefold()))
    for slug in (base, tvg):
        if slug and all(slug not in value[0] for value in values):
            values.append(
                (
                    f"{_CURATED_LOGO_BASE}/{directory}/{slug}-{code}.png",
                    "curated_generated",
                    2,
                )
            )
        if len(values) >= limit:
            break
    return values[:limit]


def _is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _valid_logo_target(url: str) -> bool:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    try:
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return True
    return _is_public_address(parsed.hostname)


def is_public_logo_url(url: str) -> bool:
    parsed = urlsplit(url.strip())
    if not _valid_logo_target(url) or not parsed.hostname:
        return False
    try:
        addresses = {
            row[4][0]
            for row in socket.getaddrinfo(
                parsed.hostname, None, type=socket.SOCK_STREAM
            )
        }
    except socket.gaierror:
        return False
    return bool(addresses) and all(
        _is_public_address(str(address)) for address in addresses
    )


class PublicLogoResolver(aiohttp.abc.AbstractResolver):
    """Resolver fail-closed que impede DNS rebinding para redes privadas."""

    def __init__(self) -> None:
        self._delegate = aiohttp.resolver.DefaultResolver()

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_UNSPEC
    ) -> list[ResolveResult]:
        rows = await self._delegate.resolve(host, port, family)
        if not rows or any(not _is_public_address(str(row["host"])) for row in rows):
            raise OSError("logo target resolved to non-public address")
        return rows

    async def close(self) -> None:
        await self._delegate.close()


async def _scan_one(
    session: aiohttp.ClientSession,
    url: str,
    max_bytes: int,
    validators: tuple[str, str] = ("", ""),
) -> LogoResult:
    started = time.monotonic()
    if not _valid_logo_target(url):
        return LogoResult(url, "blocked", error="non_public_or_invalid_url")
    try:
        current_url = url
        etag, last_modified = validators
        for _redirect in range(4):
            if not _valid_logo_target(current_url):
                return LogoResult(url, "blocked", error="non_public_or_invalid_url")
            headers = {}
            if etag:
                headers["If-None-Match"] = etag
            if last_modified:
                headers["If-Modified-Since"] = last_modified
            response = await session.get(
                current_url, allow_redirects=False, headers=headers
            )
            if 300 <= response.status < 400 and response.headers.get("Location"):
                location = response.headers["Location"]
                response.release()
                current_url = urljoin(current_url, location)
                continue
            async with response:
                content_type = (
                    response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                )
                response_etag = response.headers.get("ETag", etag)
                response_last_modified = response.headers.get(
                    "Last-Modified", last_modified
                )
                duration = round((time.monotonic() - started) * 1000, 2)
                if response.status == 304:
                    return LogoResult(
                        url,
                        "not_modified",
                        http_status=304,
                        duration_ms=duration,
                        final_url=current_url,
                        etag=response_etag,
                        last_modified=response_last_modified,
                    )
                if not (200 <= response.status < 300):
                    return LogoResult(
                        url,
                        "inaccessible",
                        http_status=response.status,
                        error=f"http={response.status}",
                        duration_ms=duration,
                        final_url=current_url,
                        etag=response_etag,
                        last_modified=response_last_modified,
                    )
                if not content_type.startswith("image/"):
                    return LogoResult(
                        url,
                        "invalid",
                        content_type=content_type,
                        http_status=response.status,
                        error="non_image_content_type",
                        duration_ms=duration,
                        final_url=current_url,
                        etag=response_etag,
                        last_modified=response_last_modified,
                    )
                body = await response.content.read(max_bytes + 1)
                if len(body) > max_bytes:
                    return LogoResult(
                        url,
                        "too_large",
                        content_type=content_type,
                        http_status=response.status,
                        bytes_count=len(body),
                        error="max_bytes",
                        duration_ms=duration,
                        final_url=current_url,
                        etag=response_etag,
                        last_modified=response_last_modified,
                    )
                return LogoResult(
                    url,
                    "accessible",
                    content_type=content_type,
                    bytes_count=len(body),
                    sha256=hashlib.sha256(body).hexdigest(),
                    http_status=response.status,
                    duration_ms=duration,
                    final_url=current_url,
                    etag=response_etag,
                    last_modified=response_last_modified,
                )
        return LogoResult(url, "blocked", error="too_many_redirects")
    except (asyncio.TimeoutError, aiohttp.ClientError, OSError) as exc:
        return LogoResult(
            url,
            "inaccessible",
            error=type(exc).__name__,
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )


async def scan_logo_urls(
    urls: Iterable[str],
    *,
    timeout_seconds: float = 8,
    max_bytes: int = 2_097_152,
    concurrency: int = 8,
    max_per_host: int = 4,
    validators: Mapping[str, tuple[str, str]] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, LogoResult]:
    """Escaneia cada URL única uma vez; falhas nunca propagam ao pipeline."""
    unique = list(dict.fromkeys(url.strip() for url in urls if url.strip()))
    timeout = aiohttp.ClientTimeout(total=max(1, timeout_seconds))
    connector = aiohttp.TCPConnector(
        limit=max(1, concurrency),
        limit_per_host=max(1, min(max_per_host, concurrency)),
        ttl_dns_cache=300,
        resolver=PublicLogoResolver(),
    )
    async with aiohttp.ClientSession(
        timeout=timeout, connector=connector, trust_env=False
    ) as session:
        semaphore = asyncio.Semaphore(max(1, concurrency))

        async def scan_with_slot(url: str) -> LogoResult:
            # ClientTimeout inclui o tempo aguardando uma conexão do pool. Sem
            # esta barreira, dezenas de milhares de corrotinas entram em
            # ``session.get`` ao mesmo tempo e expiram na fila antes de sequer
            # resolver/conectar. Adquirir a vaga primeiro faz o timeout medir
            # somente a tentativa real e mantém o teto global explícito.
            async with semaphore:
                return await _scan_one(
                    session,
                    url,
                    max_bytes,
                    (validators or {}).get(url, ("", "")),
                )

        tasks = [asyncio.create_task(scan_with_slot(url)) for url in unique]
        results = []
        for completed, task in enumerate(asyncio.as_completed(tasks), 1):
            results.append(await task)
            if progress is not None:
                progress(completed, len(tasks))
    return {result.url: result for result in results}


def run_logo_scan(
    urls: Iterable[str],
    *,
    timeout_seconds: float = 8,
    max_bytes: int = 2_097_152,
    concurrency: int = 8,
    max_per_host: int = 4,
    validators: Mapping[str, tuple[str, str]] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, LogoResult]:
    return asyncio.run(
        scan_logo_urls(
            urls,
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
            concurrency=concurrency,
            max_per_host=max_per_host,
            validators=validators,
            progress=progress,
        )
    )
