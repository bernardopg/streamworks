"""Coleta opcional, limitada e segura de logos declaradas em playlists."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import socket
import tempfile
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import Request, urlopen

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


_CURATED_LOGO_TREE_URL = (
    "https://api.github.com/repos/tv-logo/tv-logos/git/trees/main?recursive=1"
)
_CURATED_LOGO_RAW_BASE = "https://raw.githubusercontent.com/tv-logo/tv-logos"
_CURATED_LOGO_CACHE_SCHEMA = "tv-logo-index/v1"

# O índice curado casa por nome normalizado e deixa a maior parte do catálogo
# sem correspondência. Este segundo índice casa por ``tvg-id`` — identidade
# exata publicada pelo próprio iptv-org — e por isso tem prioridade sobre ele.
_CHANNEL_LOGO_API_URL = "https://iptv-org.github.io/api/logos.json"
_CHANNEL_LOGO_CACHE_SCHEMA = "iptv-org-logo-index/v1"


@dataclass(frozen=True)
class ChannelLogoIndex:
    """Logos oficiais do iptv-org indexadas por identificador de canal."""

    by_channel: Mapping[str, str]
    entries: int = 0
    source: str = "unavailable"
    etag: str = ""
    error: str = ""

    @classmethod
    def empty(cls, *, source: str = "unavailable", error: str = "") -> ChannelLogoIndex:
        return cls({}, source=source, error=error)

    @classmethod
    def from_records(
        cls,
        records: Iterable[Mapping[str, object]],
        *,
        source: str = "memory",
        etag: str = "",
        error: str = "",
    ) -> ChannelLogoIndex:
        # Um canal costuma ter várias artes (feeds, resoluções, formatos).
        # ``in_use`` distingue a arte vigente da histórica; entre as vigentes,
        # a de maior área sobrevive melhor ao redimensionamento dos clientes.
        ranked: dict[str, tuple[int, int, str]] = {}
        for record in records:
            channel = str(record.get("channel") or "").strip()
            url = normalize_logo_reference(str(record.get("url") or ""))
            if not channel or not url:
                continue
            try:
                area = int(str(record.get("width") or 0)) * int(
                    str(record.get("height") or 0)
                )
            except (TypeError, ValueError):
                area = 0
            rank = (1 if record.get("in_use") else 0, area, url)
            current = ranked.get(channel)
            if current is None or rank > current:
                ranked[channel] = rank
        return cls(
            {channel: rank[2] for channel, rank in ranked.items()},
            entries=len(ranked),
            source=source,
            etag=etag,
            error=error,
        )

    def lookup(self, tvg_id: str) -> str:
        """Casa o id completo e, sem sucesso, a base antes do sufixo de feed."""
        candidate = tvg_id.strip()
        if not candidate:
            return ""
        direct = self.by_channel.get(candidate)
        if direct:
            return direct
        base = candidate.split("@", 1)[0]
        return self.by_channel.get(base, "") if base != candidate else ""


def load_channel_logo_index(
    cache_path: Path,
    *,
    ttl_seconds: int = 604_800,
    timeout_seconds: float = 10,
) -> ChannelLogoIndex:
    """Carrega as logos oficiais do iptv-org com cache, ETag e fallback stale."""
    cached = _read_channel_logo_cache(cache_path)
    cached_records = (
        cast(list[Mapping[str, object]], cached["records"]) if cached else []
    )
    now = int(time.time())
    if cached is not None:
        age = max(0, now - int(str(cached.get("fetched_at", 0) or 0)))
        if age <= max(0, ttl_seconds):
            return ChannelLogoIndex.from_records(
                cached_records, source="cache", etag=str(cached.get("etag") or "")
            )

    headers = {"User-Agent": "StreamWorks-logo-index/1"}
    if cached and cached.get("etag"):
        headers["If-None-Match"] = str(cached["etag"])
    request = Request(_CHANNEL_LOGO_API_URL, headers=headers)
    try:
        with urlopen(request, timeout=max(1, timeout_seconds)) as response:
            body = json.loads(response.read().decode("utf-8"))
            if not isinstance(body, list) or not body:
                raise ValueError("empty_logo_catalog")
            records = [
                {
                    key: row.get(key)
                    for key in ("channel", "url", "width", "height", "in_use")
                }
                for row in body
                if isinstance(row, dict) and row.get("channel") and row.get("url")
            ]
            if not records:
                raise ValueError("no_usable_logo")
            payload: dict[str, object] = {
                "schema": _CHANNEL_LOGO_CACHE_SCHEMA,
                "fetched_at": now,
                "etag": str(response.headers.get("ETag", "")),
                "records": records,
            }
            _write_logo_index_cache(cache_path, payload)
            return ChannelLogoIndex.from_records(
                records, source="remote", etag=str(payload["etag"])
            )
    except HTTPError as exc:
        if exc.code == 304 and cached is not None:
            cached["fetched_at"] = now
            _write_logo_index_cache(cache_path, cached)
            return ChannelLogoIndex.from_records(
                cached_records,
                source="revalidated",
                etag=str(cached.get("etag") or ""),
            )
        error = f"HTTPError:{exc.code}"
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        error = type(exc).__name__

    if cached is not None:
        return ChannelLogoIndex.from_records(
            cached_records,
            source="stale",
            etag=str(cached.get("etag") or ""),
            error=error,
        )
    return ChannelLogoIndex.empty(error=error)


@dataclass(frozen=True)
class TvLogoIndex:
    """Índice local de arquivos que existem no repositório ``tv-logos``."""

    by_country_slug: Mapping[str, Mapping[str, tuple[str, ...]]]
    entries: int = 0
    tree_sha: str = ""
    source: str = "unavailable"
    etag: str = ""
    error: str = ""

    @classmethod
    def empty(cls, *, source: str = "unavailable", error: str = "") -> TvLogoIndex:
        return cls({}, source=source, error=error)

    @classmethod
    def from_paths(
        cls,
        paths: Iterable[str],
        *,
        tree_sha: str = "main",
        source: str = "memory",
        etag: str = "",
        error: str = "",
    ) -> TvLogoIndex:
        indexed: dict[str, dict[str, list[str]]] = {}
        accepted = 0
        for path in sorted(set(paths)):
            parts = path.split("/")
            if (
                len(parts) < 3
                or parts[0] != "countries"
                or not parts[-1].endswith(".png")
                or {"old", "obsolete"} & set(parts[2:-1])
            ):
                continue
            filename = parts[-1]
            country_match = re.search(r"-([a-z]{2,3})\.png$", filename)
            if not country_match:
                continue
            country = country_match.group(1)
            stem = filename[:-4]
            suffix = f"-{country}"
            stem = stem.removesuffix(suffix)
            slug = _logo_slug(stem)
            if not slug:
                continue
            indexed.setdefault(country, {}).setdefault(slug, []).append(path)
            accepted += 1
        frozen = {
            country: {slug: tuple(sorted(values)) for slug, values in aliases.items()}
            for country, aliases in indexed.items()
        }
        return cls(
            frozen,
            entries=accepted,
            tree_sha=tree_sha,
            source=source,
            etag=etag,
            error=error,
        )

    def lookup(self, country_code: str, slugs: Iterable[str]) -> list[str]:
        code = country_code.lower()
        country_codes = (
            (code, "uk") if code == "gb" else (code, "gb") if code == "uk" else (code,)
        )
        paths: list[str] = []
        for country in country_codes:
            aliases = self.by_country_slug.get(country, {})
            for slug in slugs:
                paths.extend(aliases.get(slug, ()))
        ref = self.tree_sha or "main"
        return [
            f"{_CURATED_LOGO_RAW_BASE}/{quote(ref, safe='')}/{quote(path, safe='/')}"
            for path in dict.fromkeys(paths)
        ]


def _read_logo_index_cache(path: Path) -> dict[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if payload.get("schema") != _CURATED_LOGO_CACHE_SCHEMA:
        return None
    paths = payload.get("paths")
    if not isinstance(paths, list) or not all(isinstance(item, str) for item in paths):
        return None
    return payload


def _read_channel_logo_cache(path: Path) -> dict[str, object] | None:
    """Lê o cache das logos por id; o payload difere do índice curado."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("schema") != _CHANNEL_LOGO_CACHE_SCHEMA:
        return None
    records = payload.get("records")
    if not isinstance(records, list) or not all(
        isinstance(item, dict) for item in records
    ):
        return None
    return payload


def _write_logo_index_cache(path: Path, payload: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=True, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def load_tv_logo_index(
    cache_path: Path,
    *,
    ttl_seconds: int = 604_800,
    timeout_seconds: float = 10,
) -> TvLogoIndex:
    """Carrega a árvore real do ``tv-logos`` com cache, ETag e fallback stale."""
    cached = _read_logo_index_cache(cache_path)
    cached_paths = cast(list[str], cached["paths"]) if cached is not None else []
    now = int(time.time())
    if cached is not None:
        age = max(0, now - int(str(cached.get("fetched_at", 0) or 0)))
        if age <= max(0, ttl_seconds):
            return TvLogoIndex.from_paths(
                cached_paths,
                tree_sha=str(cached.get("tree_sha") or "main"),
                source="cache",
                etag=str(cached.get("etag") or ""),
            )

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "StreamWorks-logo-index/1",
    }
    if cached and cached.get("etag"):
        headers["If-None-Match"] = str(cached["etag"])
    request = Request(_CURATED_LOGO_TREE_URL, headers=headers)
    try:
        with urlopen(request, timeout=max(1, timeout_seconds)) as response:
            body = json.loads(response.read().decode("utf-8"))
            if body.get("truncated") is not False or not isinstance(
                body.get("tree"), list
            ):
                raise ValueError("incomplete_tree")
            paths = [
                str(row["path"])
                for row in body["tree"]
                if isinstance(row, dict)
                and row.get("type") == "blob"
                and isinstance(row.get("path"), str)
                and str(row["path"]).startswith("countries/")
                and str(row["path"]).endswith(".png")
            ]
            if not paths:
                raise ValueError("empty_tree")
            payload: dict[str, object] = {
                "schema": _CURATED_LOGO_CACHE_SCHEMA,
                "fetched_at": now,
                "etag": str(response.headers.get("ETag", "")),
                "tree_sha": str(body.get("sha") or "main"),
                "paths": paths,
            }
            _write_logo_index_cache(cache_path, payload)
            return TvLogoIndex.from_paths(
                paths,
                tree_sha=str(payload["tree_sha"]),
                source="remote",
                etag=str(payload["etag"]),
            )
    except HTTPError as exc:
        if exc.code == 304 and cached is not None:
            cached["fetched_at"] = now
            _write_logo_index_cache(cache_path, cached)
            return TvLogoIndex.from_paths(
                cached_paths,
                tree_sha=str(cached.get("tree_sha") or "main"),
                source="revalidated",
                etag=str(cached.get("etag") or ""),
            )
        error = f"HTTPError:{exc.code}"
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        error = type(exc).__name__

    if cached is not None:
        return TvLogoIndex.from_paths(
            cached_paths,
            tree_sha=str(cached.get("tree_sha") or "main"),
            source="stale",
            etag=str(cached.get("etag") or ""),
            error=error,
        )
    return TvLogoIndex.empty(error=error)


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


def _logo_lookup_slugs(title: str, tvg_id: str, country_code: str) -> list[str]:
    """Extrai aliases determinísticos sem fazer correspondência fuzzy."""
    primary_title = title.split("•", 1)[0]
    channel_title = primary_title.split(" | ", 1)[0]
    tvg_without_country = re.sub(r"\.[a-z]{2,3}(?:\([^)]*\))?$", "", tvg_id.casefold())
    values = [
        _logo_slug(title),
        _logo_slug(primary_title),
        _logo_slug(channel_title),
        _logo_slug(tvg_without_country),
    ]
    code_prefix = f"{country_code}-"
    values.extend(
        value.removeprefix(code_prefix)
        for value in list(values)
        if value.startswith(code_prefix)
    )
    return list(dict.fromkeys(value for value in values if value))


def logo_candidates(
    *,
    title: str,
    tvg_id: str = "",
    explicit_url: str = "",
    country_code: str | None = None,
    fallback_with_explicit: bool = False,
    limit: int = 3,
    index: TvLogoIndex | None = None,
    channel_index: ChannelLogoIndex | None = None,
) -> list[tuple[str, str, int]]:
    """Prioridade estável: declarada, identidade exata e índice curado."""
    values: list[tuple[str, str, int]] = []
    explicit = normalize_logo_reference(explicit_url)
    if explicit:
        values.append((explicit, "playlist_explicit", 1))
    if explicit and not fallback_with_explicit:
        return values
    if channel_index is not None and tvg_id:
        official = channel_index.lookup(tvg_id)
        if official and all(official != value[0] for value in values):
            values.append((official, "iptv_org_channel", 2))
    tvg_country = ""
    match = re.search(r"\.([a-z]{2})$", tvg_id.casefold())
    if match:
        tvg_country = match.group(1)
    # ``None`` mantém compatibilidade com chamadas antigas; o pipeline passa
    # explicitamente o país inferido (ou "" quando realmente desconhecido).
    code = (country_code if country_code is not None else tvg_country or "br").lower()
    if not code or index is None:
        return values[:limit]
    urls = index.lookup(code, _logo_lookup_slugs(title, tvg_id, code))
    for url in urls:
        if all(url != value[0] for value in values):
            values.append((url, "curated_indexed", 3))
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


def _valid_image_payload(content_type: str, body: bytes) -> bool:
    """Confirma assinatura mínima; ``Content-Type: image/*`` sozinho mente."""
    if not body:
        return False
    kind = content_type.casefold()
    # Para ``application/octet-stream``/MIME ausente, qualquer assinatura
    # binária reconhecida basta. Para image/* declarado, a assinatura ainda
    # precisa corresponder ao tipo anunciado.
    generic = kind in {"", "application/octet-stream", "binary/octet-stream"}
    if kind in {"image/png", "image/x-png"} or generic:
        if body.startswith(b"\x89PNG\r\n\x1a\n"):
            return True
    if kind in {"image/jpeg", "image/jpg", "image/pjpeg"} or generic:
        if body.startswith(b"\xff\xd8\xff"):
            return True
    if kind == "image/gif" or generic:
        if body.startswith((b"GIF87a", b"GIF89a")):
            return True
    if kind == "image/webp" or generic:
        if len(body) >= 12 and body.startswith(b"RIFF") and body[8:12] == b"WEBP":
            return True
    if kind in {"image/bmp", "image/x-ms-bmp"} or generic:
        if body.startswith(b"BM"):
            return True
    if kind in {"image/x-icon", "image/vnd.microsoft.icon"} or generic:
        if body.startswith((b"\x00\x00\x01\x00", b"\x00\x00\x02\x00")):
            return True
    if kind == "image/svg+xml":
        sample = body[:4096].lstrip().lower()
        return sample.startswith(b"<svg") or (
            sample.startswith(b"<?xml") and b"<svg" in sample
        )
    if kind in {"image/avif", "image/heif", "image/heic"} or generic:
        # ISO-BMFF também é contêiner de MP4/MOV; ``ftyp`` sozinho aceitaria
        # vídeo servido como octet-stream. Exija uma brand de imagem HEIF/AVIF.
        image_brands = {
            b"avif",
            b"avis",
            b"heic",
            b"heix",
            b"hevc",
            b"hevx",
            b"mif1",
            b"msf1",
        }
        return len(body) >= 12 and body[4:8] == b"ftyp" and body[8:12] in image_brands
    return False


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
                if not content_type.startswith("image/") and content_type not in {
                    "",
                    "application/octet-stream",
                    "binary/octet-stream",
                }:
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
                if not _valid_image_payload(content_type, body):
                    return LogoResult(
                        url,
                        "invalid",
                        content_type=content_type,
                        bytes_count=len(body),
                        http_status=response.status,
                        error="invalid_image_payload",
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
    except (TimeoutError, aiohttp.ClientError, OSError) as exc:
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
