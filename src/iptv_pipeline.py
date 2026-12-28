#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import codecs
import collections
import concurrent.futures as cf
import contextlib
import csv
import functools
import hashlib
import html
import ipaddress
import itertools
import json
import os
import random
import re
import shutil
import signal
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zlib
from collections.abc import Collection, Container, Sequence
from collections.abc import Set as AbstractSet
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import iptv_fetch_health
import iptv_vod_sources as vod_sources
from iptv_number_format import fmt_decimal, fmt_int
from iptv_presets import VALIDATION_PRESETS
from iptv_run_progress import advance as advance_run_progress
from iptv_run_progress import observe_phase
from iptv_quality import full_candidate_gate, full_quality_gate
from iptv_report_archive import available_report_days, read_report_json
from typing import (
    Any,
    Callable,
    Generator,
    Iterable,
    Iterator,
    Mapping,
    TextIO,
    TypeVar,
    cast,
)
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse, urlsplit

from iptv_playback_headers import playback_headers, split_playback_url
from urllib.request import OpenerDirector, ProxyHandler, Request, build_opener, urlopen

from iptv_catalog import (
    CATALOG_SCHEMA_VERSION,
    CacheTtlPolicy,
    CatalogStore,
    Category,
    PipelineRun,
    TvgTitles,
    atomic_write_json,
    canonical_group_label,
    canonicalize_stream_url,
    catalog_url_key,
    catalog_variant_fingerprint,
    channel_country,
    OriginFacts,
    WORLD_NEWS,
    channel_countries,
    world_news_country,
    entry_tvg_id,
    classify_category,
    file_sha256,
    normalize_channel_title,
    publish_snapshot,
    run_metadata,
    sanitize_url,
    title_country,
)
from iptv_catalog import _SENSITIVE_QUERY_KEY as _TOKEN_QUERY_KEY
from iptv_catalog import _structured_country
from iptv_http import (
    AdaptiveHostController,
    FailureKind,
    HttpDownloadJob,
    HttpDownloadResult,
    HttpValidationResult,
    run_http_download_batch,
    run_http_validation_batch,
    http_batch_scope,
    socks_proxy_configured,
)
from iptv_vod import VodClassification, build_vod_database, classify_vod
from iptv_vod_metadata import DEFAULT_CACHE_PATH as VOD_METADATA_CACHE
from iptv_vod_metadata import DEFAULT_STATE_PATH as VOD_ENRICH_STATE
from iptv_vod_metadata import enrich_from_env, title_restorer
import channel_families
import channel_reference
import publish_guard
from notice_slates import is_slate_detail
from daily_network import DailyNetwork
from stage_resources import StageResources
import validation_outcome
from iptv_vault import StreamVault, VaultPolicy
from iptv_logo import (
    ChannelLogoIndex,
    LogoResult,
    LogoScanState,
    LOGO_RATE_LIMITED_HOSTS,
    LOGO_USER_AGENT,
    _denoise_logo_title,
    _source_noise_tokens,
    _logo_slug,
    load_channel_logo_index,
    load_logo_aliases,
    load_tv_logo_index,
    logo_candidates,
    normalize_logo_reference,
    run_logo_scan,
    shared_placeholder_logos,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
MERGED_DIR = DATA_DIR / "merged"
NORMALIZED_DIR = DATA_DIR / "normalized"
VALIDATED_DIR = DATA_DIR / "validated"
REPORTS_DIR = DATA_DIR / "reports"
DASHBOARD_DIR = DATA_DIR / "dashboard"
DISCOVERY_DIR = DATA_DIR / "discovered"
PLAYLIST_DIR = ROOT / "playlists"
CURRENT_DIR = PLAYLIST_DIR / "current"
ARCHIVE_DIR = PLAYLIST_DIR / "archive"
PROFILE_CURRENT_DIR = CURRENT_DIR / "profiles"
SNAPSHOTS_DIR = PLAYLIST_DIR / "snapshots"
CANDIDATES_DIR = PLAYLIST_DIR / "candidates"
CURRENT_SNAPSHOT_POINTER = PLAYLIST_DIR / "current.json"
CATALOG_PROMOTION_POINTER = PLAYLIST_DIR / "catalog-promotion.json"
CATALOG_ACTIVE_POINTER = PLAYLIST_DIR / "catalog-active.json"
PERFORMANCE_HISTORY_PATH = DATA_DIR / "performance_history.json"

_PIPELINE_RUN: ContextVar[PipelineRun | None] = ContextVar("pipeline_run", default=None)
# Data de relatório do run ativo. Congelada na entrada do ``pipeline_run``:
# fetch/merge/validate precisam concordar mesmo que o run cruze a meia-noite
# local (merge leria ``data/raw/<amanhã>`` vazio caso recalculasse sozinho).
_REPORT_DATE: ContextVar[str | None] = ContextVar("report_date", default=None)
_CATALOG_MODES = {"off", "shadow", "candidate", "active"}
_M3U_INLINE_URL = re.compile(r"(?:https?|rtmps?)://[^\s\"']+", re.IGNORECASE)

USER_AGENT = os.environ.get(
    "IPTV_USER_AGENT",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
)

# Suporte a proxy HTTP/SOCKS — lido das variáveis de ambiente padrão.
# HTTP/HTTPS CONNECT proxies: HTTP_PROXY/HTTPS_PROXY/NO_PROXY (curl e urllib).
# SOCKS (ex.: Tor socks5h://127.0.0.1:9050): ALL_PROXY/all_proxy — curl lê
# nativamente; o fallback urllib é atendido via override de socket.create_connection,
# pois o ProxyHandler do stdlib não suporta SOCKS.


def _harden_socks_dns() -> None:
    """Reescreve socks5://→socks5h:// (e socks4://→socks4a://) no ambiente.

    Sem o sufixo de resolução remota (`h`/`a`) o curl e demais processos filhos
    resolvem o DNS localmente, vazando os hostnames acessados para o resolver do
    sistema mesmo com o tráfego indo pela rede SOCKS/Tor. Normalizar aqui garante
    que curl, ffmpeg (quando aplicável) e o override de urllib façam DNS remoto.
    """
    remap = {"socks5": "socks5h", "socks4": "socks4a"}
    for var in (
        "ALL_PROXY",
        "all_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "HTTP_PROXY",
        "http_proxy",
    ):
        val = os.environ.get(var)
        if not val:
            continue
        scheme, sep, rest = val.partition("://")
        if sep and scheme.lower() in remap:
            os.environ[var] = f"{remap[scheme.lower()]}{sep}{rest}"


_harden_socks_dns()
_HTTP_PROXY = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or ""
_HTTPS_PROXY = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""
_ALL_PROXY = os.environ.get("ALL_PROXY") or os.environ.get("all_proxy") or ""
_NO_PROXY = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""


def _no_proxy_hosts() -> set[str]:
    """Hosts que nunca passam pelo proxy — sempre inclui loopback."""
    raw = _NO_PROXY or os.environ.get("NO_PROXY", "")
    hosts = {h.strip().lower().lstrip(".") for h in raw.split(",") if h.strip()}
    hosts.update({"127.0.0.1", "::1", "localhost", "0.0.0.0"})
    return hosts


def _is_no_proxy_host(host: str) -> bool:
    host = (host or "").lower()
    if not host:
        return True
    bypass = _no_proxy_hosts()
    if host in bypass:
        return True
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_private:
            return True
    except ValueError:
        pass
    return any(host == b or host.endswith("." + b) for b in bypass)


def is_socks_proxy_configured() -> bool:
    """True quando há proxy SOCKS ativo no ambiente (ex.: Tor)."""
    for candidate in (_HTTPS_PROXY, _HTTP_PROXY, _ALL_PROXY):
        if candidate.split("://", 1)[0].lower().startswith("socks"):
            return True
    return False


def _socks_settings() -> tuple[int, str, int] | None:
    """Extrai (tipo, host, porta) do proxy SOCKS configurado; tipo 5=SOCKS5, 4=SOCKS4."""
    for candidate in (_HTTPS_PROXY, _HTTP_PROXY, _ALL_PROXY):
        scheme = candidate.split("://", 1)[0].lower()
        if not scheme.startswith("socks"):
            continue
        ptype = 5 if scheme in {"socks5", "socks5h"} else 4
        rest = candidate.split("://", 1)[1] if "://" in candidate else candidate
        parsed = urlparse("scheme://" + rest)
        return (ptype, parsed.hostname or "127.0.0.1", parsed.port or 9050)
    return None


_SOCKET_PATCHED = False
# Sob importlib.reload, socket.create_connection pode já ser o patch SOCKS de
# um import anterior. Recapturá-lo como "original" fazia o closure chamar a
# si mesmo pelo global (RecursionError em conexões de loopback). O patch
# guarda o original verdadeiro num atributo, recuperado aqui.
_ORIG_CREATE_CONNECTION = getattr(
    socket.create_connection, "_streamworks_original", socket.create_connection
)


def _install_socks_patch() -> None:
    """Faz urllib usar SOCKS via override de socket.create_connection.

    Conexões para loopback, redes privadas e hosts em NO_PROXY permanecem diretas.
    curl e ffmpeg são processos separados e leem ALL_PROXY/NO_PROXY do ambiente.
    Sem efeito quando não há proxy SOCKS ou PySocks não está disponível.
    """
    global _SOCKET_PATCHED
    if _SOCKET_PATCHED:
        return
    settings = _socks_settings()
    if not settings:
        return
    try:
        import socks  # type: ignore[import-untyped]  # PySocks (opcional)
    except ImportError:
        return
    ptype, addr, port = settings
    socks_type = socks.SOCKS5 if ptype == 5 else socks.SOCKS4

    def _socks_create_connection(
        address,
        timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
        source_address=None,
    ):
        host = address[0] if address else ""
        if _is_no_proxy_host(host):
            return _ORIG_CREATE_CONNECTION(address, timeout, source_address)
        s = socks.socksocket()
        s.set_proxy(socks_type, addr, port, rdns=True)
        if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
            s.settimeout(timeout)
        s.connect(address)
        return s

    setattr(_socks_create_connection, "_streamworks_original", _ORIG_CREATE_CONNECTION)  # noqa: B010
    socket.create_connection = _socks_create_connection  # type: ignore[assignment]
    _SOCKET_PATCHED = True


# Ativa o patch SOCKS no import quando um proxy SOCKS estiver no ambiente.
_install_socks_patch()


def _build_urllib_opener() -> OpenerDirector | None:
    """Constrói opener urllib com ProxyHandler para proxies HTTP CONNECT.

    SOCKS é tratado em _install_socks_patch() (ProxyHandler não suporta SOCKS).
    """
    proxies: dict[str, str] = {}
    if _HTTP_PROXY and not _HTTP_PROXY.split("://", 1)[0].lower().startswith("socks"):
        proxies["http"] = _HTTP_PROXY
    if _HTTPS_PROXY and not _HTTPS_PROXY.split("://", 1)[0].lower().startswith("socks"):
        proxies["https"] = _HTTPS_PROXY
    if proxies or _NO_PROXY:
        handler = ProxyHandler(proxies)
        return build_opener(handler)
    return None  # usa o opener global padrão (que já lê env vars)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


DEFAULT_TIMEOUT = int(os.environ.get("IPTV_TIMEOUT", "20"))
DEFAULT_WORKERS = int(os.environ.get("IPTV_WORKERS", "56"))
DEFAULT_VALIDATION_LIMIT = int(os.environ.get("VALIDATION_LIMIT", "0"))
DEFAULT_VALIDATION_INFLIGHT_FACTOR = int(
    os.environ.get("IPTV_VALIDATION_INFLIGHT_FACTOR", "4")
)

# Publica ``group-title`` canônico (taxonomia de ``classify_category``) em vez
# do grupo cru da fonte. ``IPTV_CANONICAL_GROUPS=0`` reverte sem reprocessar,
# porque o grupo original fica preservado em ``iptv-group-raw``.
DEFAULT_CANONICAL_GROUPS = _env_flag("IPTV_CANONICAL_GROUPS", True)


def country_scope() -> frozenset[str]:
    """Países aceitos para canais lineares (``IPTV_COUNTRY_SCOPE``).

    Lista separada por vírgula com os códigos de ``classify_category``
    (``br``, ``pt``...) e, se quiser manter entradas sem sinal de país,
    ``unknown``. ``us-sports`` e ``world-news`` aceitam só uma seleção de
    emissoras, não o país inteiro. Vazio desliga o filtro. Lido a cada run para que o ajuste do
    ``.env`` valha sem reconstruir a imagem (AUD-41).
    """
    raw = os.environ.get("IPTV_COUNTRY_SCOPE", "")
    return frozenset(
        token.strip().casefold() for token in raw.split(",") if token.strip()
    )


# "us-sports" é uma seleção de redes, não uma abertura do país inteiro.
# Algumas listas dão IDs .us também às edições da ESPN da América Latina.
_US_SPORTS = re.compile(
    r"^(?:(?:US|USA)\s*[:|\-]\s*)?(?:NFL|UFC|(?:The )?NBA|WNBA|MLB|NHL|"
    r"ESPN(?:[1-9]|U|NEWS)?|CBS Sports|NBC Sports|Fox Sports|FS[12]|"
    r"Paramount(?:\+| Plus)|Prime Video|Amazon Prime Video)"
    r"(?=$|[\s:(|\[+\-])",
    re.IGNORECASE,
)
_FOREIGN_EDITION = re.compile(
    r"\b(?:latam|latin(?:o|a|os|as)?(?:[ -]?am[eé]rica)?|panregional|"
    r"suram[eé]rica|sudam[eé]rica|centroam[eé]rica|caribe|cono sur|"
    r"Argentina|Colombia|M[eé]xico|Chile|Per[uú]|Uruguay|Paraguay|Venezuela|"
    r"Bolivia|Ecuador|Panam[aá]|Costa Rica|Guatemala|Dominicana|Honduras|"
    r"Nicaragua|El Salvador|Cuba|Puerto Rico|Espa[ñn]a|Spain|Portugal|"
    r"Australia|Germany|Deutschland|Angola|UK|Canada|ESPN Deportes)\b",
    re.IGNORECASE,
)
_NETWORK_ID = re.compile(r"\.([a-z]{2})[0-9]*(?:@([^@]+))?$", re.I)
_BR_CATALOGUE_GROUP = re.compile(
    r"^(?:filmes - .+|animes dublados|filmes e séries|filmes on demand|canais 24hs|"
    r"canais abertos e regionais|canais \| (?:s[eé]ries \[24h\]|24 horas|filmes e séries|"
    r"variedades|documentários|abertos|desenhos 24h|telecine|religiosos|infantis|legendados))$",
    re.I,
)
_BR_EDITION = {"br", "brazil", "brasil"}
_US_EDITION = {"us", "usa", "eua", "united states", "estados unidos"}


def _variant_countries(path: Path) -> dict[str, str]:
    """Curadoria local país|sha256 por transmissão. Divergência invalida a chave."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return {}
    editions: dict[str, str] = {}
    for line in lines:
        country, _, key = line.strip().casefold().partition("|")
        if country in {"br", "us"} and re.fullmatch("[a-f0-9]{64}", key):
            if editions.setdefault(key, country) != country:
                editions[key] = ""
    return editions


def _variant_country_key(url: str, title: str) -> str:
    """O mesmo endereço pode ser reutilizado amanhã para outro canal."""
    return hashlib.sha256(
        f"{url.strip()}\n{title.strip().casefold()}".encode()
    ).hexdigest()


_BR_STATES = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)
_STATE_NETWORK = re.compile(
    r"^(?:REDE\s+)?(?:GLOBO|BAND|SBT|RECORD(?:TV)?|REDETV!?|TV CULTURA)\s*[-|:]?\s*[(\[]?([A-Z]{2})[)\]]?(?=$|[\s²³¹])",
    re.I,
)


def brazilian_state(title: str, attrs: Mapping[str, str]) -> str:
    """UF da edição, usada só com país BR confirmado pelo catálogo."""
    state = attrs.get("tvg-state", "").strip().upper()
    if state in _BR_STATES:
        return state
    match = _STATE_NETWORK.match(title)
    if match and match[1].upper() in _BR_STATES:
        return match[1].upper()
    group = (
        (attrs.get("iptv-group-raw") or attrs.get("group-title", "")).strip().upper()
    )
    return group if group in _BR_STATES else ""


def _local_state(entry: Entry, reviewed: bool) -> str:
    """Só desambiguar sigla estadual mediante revisão ou evidência brasileira."""
    a = entry.attrs
    declared = (a.get("tvg-country") or a.get("country") or "").strip().casefold()
    if declared and declared not in _BR_EDITION:
        return ""
    if not reviewed and declared not in _BR_EDITION:
        return ""
    state = brazilian_state(entry.title, a)
    network = _NETWORK_ID.search(a.get("tvg-id", ""))
    if not state and reviewed and network and declared in _BR_EDITION:
        suffix = network[1].upper()
        if suffix in _BR_STATES and re.search(
            rf"\b{suffix}\s+Brasil\b", entry.title, re.I
        ):
            state = suffix
    if not state or (
        network and (network[2] or network[1].upper() not in {"BR", state})
    ):
        return ""
    if (
        not reviewed
        and not _STATE_NETWORK.match(entry.title)
        and not a.get("tvg-state")
    ):
        return ""
    group = a.get("iptv-group-raw") or a.get("group-title", "")
    text = " ".join(
        (entry.title, a.get("tvg-name", ""), group, a.get("iptv-group", ""))
    )
    if _FOREIGN_EDITION.search(text) or re.search(
        r"\b(?:US|USA|EUA|United States|Estados Unidos)\b|[🇦-🇿]", text, re.I
    ):
        return ""
    if any(
        code and code.upper() not in {"BR", state}
        for code in (
            title_country(entry.title),
            title_country(group),
            _structured_country(group, "", ""),
        )
    ):
        return ""
    return state


def _reviewed_film_title(entry: Entry) -> bool:
    """Um lugar no título de um filme não identifica o mercado de distribuição."""
    attrs = entry.attrs
    group = attrs.get("iptv-group-raw") or attrs.get("group-title", "")
    name = attrs.get("tvg-name", "").strip()
    return (
        group.casefold().startswith("filmes - ")
        and not _FOREIGN_EDITION.search(group)
        and not _FOREIGN_EDITION.search(attrs.get("iptv-group", ""))
        and not attrs.get("tvg-country")
        and not attrs.get("country")
        and not _US_SPORTS.match(entry.title.strip())
        and not re.search(
            r"\b(?:ESPN|UFC|NFL|NBA|LATAM|Deportes)\b|[🇦-🇿]", entry.title, re.I
        )
        and (not name or entry.title.startswith(name))
        and bool(
            re.search(
                r"\((?:Dublado|Legendado)(?: - Opção [0-9]+)?\)$", entry.title, re.I
            )
        )
    )


def _linear_edition(entry: Entry, classified: str) -> str:
    """Resolve a edição antes do agrupamento. Uma lista mista não prova o país."""
    attrs = entry.attrs
    network = _NETWORK_ID.search(attrs.get("tvg-id", "").casefold())
    edition = (network.group(2) or "") if network else ""
    declared = (
        (attrs.get("tvg-country") or attrs.get("country") or "").strip().casefold()
    )
    if declared in _BR_EDITION:
        declared = "br"
    elif declared in _US_EDITION:
        declared = "us"
    elif declared in {"all", "unknown"}:
        declared = ""
    group = attrs.get("iptv-group-raw") or attrs.get("group-title", "")
    text = " ".join((entry.title, attrs.get("tvg-name", ""), group, edition))
    # A curadoria manual também é aplicada pelo índice. Ignorá-la aqui
    # deixaria Motorvision.br passar como BR e virar um card alemão.
    if classified not in {"br", "us", "unknown"}:
        curated = channel_country(entry.title, attrs.get("tvg-id", ""), entry.source)
        if curated:
            return curated
    if re.match(
        r"^(?:sport\s+tv|eurosport|red bull tv|sportoutdoor\.tv)\b", entry.title, re.I
    ):
        return "foreign"
    if _FOREIGN_EDITION.search(text) or _FOREIGN_EDITION.search(
        attrs.get("iptv-group", "")
    ):
        return "foreign"
    signals = {
        declared,
        title_country(entry.title),
        title_country(group),
        _structured_country(group, "", ""),
    }
    if re.search(r"\b(?:USA|EUA|United States|Estados Unidos)\b", text, re.I):
        signals.add("us")
    if re.search(r"\b(?:Brasil|Brazil)\b", text, re.I):
        signals.add("br")
    # Os identificadores XMLTV numerados preservam a edição (.us2, .br2).
    # Uma bandeira explícita também precisa concordar com os outros sinais.
    for flag in re.findall("[🇦-🇿]{2}", text):
        signals.add("".join(chr(ord(ch) - ord("🇦") + ord("a")) for ch in flag))
    if network:
        # .us@Brazil identifica a edição local, não o país da rede.
        signals.add("br" if edition in _BR_EDITION else network.group(1))
        if edition in _US_EDITION:
            signals.add("us")
        elif (
            edition
            and edition not in _BR_EDITION
            and edition
            not in {
                "sd",
                "hd",
                "fhd",
                "uhd",
                "4k",
                "east",
                "west",
                "national",
            }
        ):
            # Uma edição regional desconhecida não equivale à sede da rede.
            return "unknown"
    signals.discard("")
    if len(signals) > 1:
        return "conflict"
    if signals:
        return signals.pop()
    # O prefixo da fonte sozinho também pode ser de uma lista mista.
    if (
        classified in {"us", "br"}
        and _structured_country("", "", entry.source) == classified
    ):
        classified = classify_category(
            entry.title, attrs, source_group_raw=group
        ).country
    if classified == "unknown":
        local_title = re.sub(r"^Canais\s*\|\s*", "", entry.title, flags=re.I)
        family = channel_families.family_for_title(local_title)
        if family and family.country == "BR" and family.id != "dazn":
            return "br"
    return classified


def us_sports_network(title: str) -> bool:
    """Redes esportivas adicionais cuja edição americana precisa de confirmação."""
    return bool(
        re.match(
            r"^(?:XFC TV|SportsGrid|Wired2Fish TV|Shooting Sports Life|Willow (?:2|Xtra)|NBA TV|Impact Wrestling)"
            r"(?=$|[\s:(|\[+\-])",
            title.strip(),
            re.I,
        )
    )


def _in_linear_scope(country: str, title: str, scope: frozenset[str]) -> bool:
    return country in scope or (
        "us-sports" in scope
        and country == "us"
        and (bool(_US_SPORTS.match(title.strip())) or us_sports_network(title))
        or WORLD_NEWS in scope
        and bool(country)
        and country == world_news_country(title)
    )


def _mark_world_news(entry: Entry, scope: frozenset[str]) -> bool:
    """Grava o país da emissora internacional que o recorte ``world-news`` aceita.

    Vence os sinais da lista: a Bloomberg de uma lista brasileira vinha com
    ``tvg-country`` BR e entraria no recorte como canal do Brasil.
    """
    home = world_news_country(entry.title, entry.source) if WORLD_NEWS in scope else ""
    if home:
        entry.attrs["tvg-country"] = home.upper()
    return bool(home)


def _index_country(entry: Entry) -> str:
    """País que o índice de canais do Hub dará à entrada, em minúsculas.

    O filtro de país (AUD-41) usava só ``classify_category``; o índice também
    consulta a curadoria, o catálogo de referência e a edição estrangeira.
    Sem esta segunda opinião, canal brasileiro sem sinal de país na entrada
    saía do escopo e sumia do índice. Import tardio: ``control_room_server``
    importa este módulo.
    """
    import control_room_server  # noqa: PLC0415

    channel = control_room_server._channel_from_entry(entry, {})
    if not channel:
        return ""
    return str((channel.get("catalog") or {}).get("country") or "").casefold()


def _dominant_source_countries(
    entries: Iterable[Entry], countries: Mapping[int, str]
) -> dict[str, str]:
    """País dominante de cada fonte entre as entradas com país conhecido.

    Só conta quando um país tem pelo menos ``IPTV_COUNTRY_SCOPE_SOURCE_SHARE``
    (padrão 0,5) das entradas com país da fonte. É o sinal mais fraco: vale
    apenas para entrada sem nenhum outro sinal de país.
    """
    try:
        share = float(os.environ.get("IPTV_COUNTRY_SCOPE_SOURCE_SHARE", "0.5"))
    except ValueError:
        share = 0.5
    per_source: dict[str, dict[str, int]] = {}
    for entry in entries:
        country = countries.get(id(entry), "unknown")
        if country == "unknown":
            continue
        counts = per_source.setdefault(entry.source, {})
        counts[country] = counts.get(country, 0) + 1
    dominant: dict[str, str] = {}
    for source, counts in per_source.items():
        country, top = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
        if top / sum(counts.values()) >= share:
            dominant[source] = country
    return dominant


DEFAULT_FETCH_TIMEOUT = int(os.environ.get("IPTV_FETCH_TIMEOUT", "45"))
DEFAULT_FETCH_WORKERS = int(os.environ.get("IPTV_FETCH_WORKERS", "32"))
DEFAULT_FETCH_RETRIES = int(os.environ.get("IPTV_FETCH_RETRIES", "1"))
DEFAULT_FETCH_LIMIT = int(os.environ.get("IPTV_FETCH_LIMIT", "0"))
DEFAULT_EPG_VALIDATION = _env_flag("IPTV_EPG_VALIDATION", True)
DEFAULT_EPG_TIMEOUT = max(1, int(os.environ.get("IPTV_EPG_TIMEOUT", "30")))
DEFAULT_EPG_WORKERS = max(1, int(os.environ.get("IPTV_EPG_WORKERS", "4")))
DEFAULT_EPG_MAX_BYTES = max(65536, int(os.environ.get("IPTV_EPG_MAX_BYTES", "4194304")))
DEFAULT_EPG_BACKOFF_FAILURES = max(
    1, int(os.environ.get("IPTV_EPG_BACKOFF_FAILURES", "2"))
)
DEFAULT_EPG_BACKOFF_MAX_DAYS = max(
    1, int(os.environ.get("IPTV_EPG_BACKOFF_MAX_DAYS", "7"))
)
# Teto de bytes por fonte no download (0 = ilimitado). Fontes gigantes (dumps de
# centenas de MB) são truncadas via Range HTTP em vez de abortadas, permitindo
# ingerir a cabeça da lista sem estourar o merge/validate diário.
DEFAULT_FETCH_MAX_BYTES = int(os.environ.get("IPTV_FETCH_MAX_BYTES", "0"))
# Teto de entradas por fonte no parse (0 = ilimitado). Complementa o teto de
# bytes cortando no nível de #EXTINF, independente do tamanho em disco.
DEFAULT_SOURCE_MAX_ENTRIES = int(os.environ.get("IPTV_SOURCE_MAX_ENTRIES", "0"))
# Fontes encontradas pelo crawler são externas ao inventário versionado e podem
# permanecer indisponíveis por muitos dias. Depois de falhas reais consecutivas,
# pula-se um número limitado de runs (1, 2, 4...) sem jamais afetar sources.txt.
DEFAULT_DISCOVER_FETCH_BACKOFF = _env_flag("IPTV_DISCOVER_FETCH_BACKOFF", True)
DEFAULT_DISCOVER_FETCH_BACKOFF_MIN_FAILURES = max(
    1, int(os.environ.get("IPTV_DISCOVER_FETCH_BACKOFF_MIN_FAILURES", "3"))
)
DEFAULT_DISCOVER_FETCH_BACKOFF_MAX_RUNS = max(
    1, int(os.environ.get("IPTV_DISCOVER_FETCH_BACKOFF_MAX_RUNS", "14"))
)

# Feature: validation cache (IPTV_CACHE_TTL=0 desativa). Full-validations usam
# um caminho privado vazio por run, preservando re-teste fresco das URLs
# (cache_hits=0 nas 5 fulls até 09-08),
# e só o promovem ao cache ativo depois do gate.
VALIDATION_CACHE_PATH = Path(
    os.environ.get("IPTV_VALIDATION_CACHE_PATH", str(DATA_DIR / "validation_cache.db"))
)
DEFAULT_CACHE_TTL = int(os.environ.get("IPTV_CACHE_TTL", "604800"))
DEFAULT_CACHE_TTL_VALID = int(
    os.environ.get("IPTV_CACHE_TTL_VALID", str(DEFAULT_CACHE_TTL))
)
DEFAULT_CACHE_TTL_INVALID = int(
    os.environ.get("IPTV_CACHE_TTL_INVALID", str(min(DEFAULT_CACHE_TTL, 86400)))
)
DEFAULT_CACHE_POLICY = CacheTtlPolicy.from_environment()
VOD_VALIDATION_CACHE_PATH = Path(
    os.environ.get(
        "IPTV_VOD_VALIDATION_CACHE_PATH", str(DATA_DIR / "vod_validation_cache.db")
    )
)
DEFAULT_VOD_CACHE_TTL_VALID = int(
    os.environ.get("IPTV_VOD_CACHE_TTL_VALID", str(8 * 86400))
)
# Trava de publicação do VOD. Um painel Xtream concentra quase todo o catálogo
# e oscila entre runs semanais (cerejadoce.live: 58 mil títulos em 25/10, 7 mil
# em 01/11, 22 mil em 08/11, 3 mil em 15/11). Sem trava, uma queda pontual
# trocava o Cinema publicado por um catálogo com 1/5 do tamanho. Acima deste
# percentual de queda o snapshot anterior fica no ar; a geração menor só é
# publicada com liberação explícita (ver _vod_publish_gate).
DEFAULT_VOD_MAX_DROP_PCT = float(os.environ.get("IPTV_VOD_MAX_DROP_PCT", "4"))
# Quatro runs semanais: tempo para a fonte voltar ou alguém trocar a lista, sem
# manter para sempre um catálogo que nenhuma lista publica mais.
DEFAULT_VOD_CARRY_DAYS = int(os.environ.get("IPTV_VOD_CARRY_DAYS", "28"))
VOD_CARRIED_ATTR = "iptv-vod-carried-since"
# Abaixo deste tamanho o catálogo anterior é pequeno demais para a comparação
# significar algo (primeiro run, ambiente de teste).
DEFAULT_VOD_GATE_MIN_PREVIOUS = int(
    os.environ.get("IPTV_VOD_GATE_MIN_PREVIOUS", "1000")
)
VOD_PUBLISH_GATE_PATH = DATA_DIR / "vod_publish_gate.json"
DEFAULT_CACHE_INCREMENTAL_VACUUM_PAGES = int(
    os.environ.get("IPTV_CACHE_INCREMENTAL_VACUUM_PAGES", "0")
)
DEFAULT_CACHE_BATCHED = _env_flag("IPTV_CACHE_BATCHED", True)
# Full-validations podem forçar o re-teste de todo negativo. Isso evita que
# 000/DNS/timeouts e até 401/403 temporários (como os redirects do jmp2.uk)
# contaminem a rodada seguinte durante todo o TTL do cache.
DEFAULT_CACHE_REUSE_INVALID = _env_flag("IPTV_CACHE_REUSE_INVALID", True)
DEFAULT_CACHE_FLUSH_BATCH_SIZE = max(
    1, int(os.environ.get("IPTV_CACHE_FLUSH_BATCH_SIZE", "500"))
)
# Amostra determinística dos cache hits revalidada em toda rodada. Evita que o
# número de "válidos" seja interpretado como teste atual e mede o desvio do
# cache sem transformar o daily em full-validation. Zero desabilita.
try:
    DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT = min(
        100.0, max(0.0, float(os.environ.get("IPTV_CACHE_REVALIDATE_SAMPLE_PCT", "5")))
    )
except ValueError:
    DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT = 5.0
# Loop vicioso quebrado em 2026-09-09: com confirm=50/min_samples=5, a queda de
# qualidade dos dailies da tarde degradava hosts na amostra, o TTL válido
# encolhia para 1h, o run seguinte re-testava ~11k entradas e virava 3h43m —
# e a carga extra gerava mais transientes. confirm=30 exige fracasso real
# (<30% de confirmação) para degradar; min_samples=20 evita degradar por ruído.
DEFAULT_CACHE_ADAPTIVE_MIN_SAMPLES = max(
    1, int(os.environ.get("IPTV_CACHE_ADAPTIVE_MIN_SAMPLES", "20"))
)
DEFAULT_CACHE_ADAPTIVE_CONFIRM_PCT = min(
    100.0,
    max(0.0, float(os.environ.get("IPTV_CACHE_ADAPTIVE_CONFIRM_PCT", "30"))),
)
DEFAULT_CACHE_ADAPTIVE_VALID_TTL = max(
    0, int(os.environ.get("IPTV_CACHE_ADAPTIVE_VALID_TTL", "3600"))
)
# AUD-22: 84% do publicado vinha do cache de válido com TTL fixo de 7 dias, a
# revalidação achava 3,2% de mortas e o limiar acima (30% de confirmação)
# nunca disparava. O TTL do válido passa a seguir o decaimento medido por host
# na revalidação: com ``_DECAY_FLOOR_PCT`` de mortas ou mais o host cai ao
# piso; sem decaimento fica no teto.
DEFAULT_CACHE_DECAY_MIN_SAMPLES = max(
    1, int(os.environ.get("IPTV_CACHE_DECAY_MIN_SAMPLES", "5"))
)
DEFAULT_CACHE_DECAY_FLOOR_PCT = max(0.1, _env_float("IPTV_CACHE_DECAY_FLOOR_PCT", 20.0))
DEFAULT_CACHE_HOST_TTL_MIN = max(
    0, int(os.environ.get("IPTV_CACHE_HOST_TTL_MIN", str(86400)))
)
DEFAULT_CACHE_HOST_TTL_MAX = max(
    0, int(os.environ.get("IPTV_CACHE_HOST_TTL_MAX", str(7 * 86400)))
)
# Backoff para mortos crônicos: falhas definitivas consecutivas escalonam o
# TTL de reteste (1×, 3×, 7×, 14× o invalid_definitive). Com a base de 1 dia,
# um stream morto há 4+ runs só volta à fila a cada 2 semanas.
DEFAULT_CACHE_BACKOFF = _env_flag("IPTV_CACHE_BACKOFF", True)
_CACHE_BACKOFF_FACTORS = (1, 3, 7, 14)
# Entradas inválidas expiradas ficam retidas por este período para preservar o
# contador de falhas consecutivas entre retestes (o purge normal as apagaria).
_CACHE_INVALID_RETENTION = int(
    os.environ.get("IPTV_CACHE_INVALID_RETENTION", str(30 * 86400))
)

# Feature: per-host rate limiting
DEFAULT_HOST_CONCURRENCY = int(os.environ.get("IPTV_HOST_CONCURRENCY", "48"))
DEFAULT_HOST_DELAY_MS = int(os.environ.get("IPTV_HOST_DELAY_MS", "0"))

# Feature: preflight rápido antes da validação pesada
DEFAULT_HTTP_PREFLIGHT = _env_flag("IPTV_HTTP_PREFLIGHT", True)
DEFAULT_HTTP_PREFLIGHT_TIMEOUT = int(os.environ.get("IPTV_HTTP_PREFLIGHT_TIMEOUT", "4"))
# Com proxy SOCKS (ex.: Tor) a latência exige preflight maior. Auto-eleva o teto
# do preflight para 20s APENAS quando o usuário não definir IPTV_HTTP_PREFLIGHT_TIMEOUT
# explicitamente. O preflight real ainda é limitado pelo timeout da validação.
_SOCKS_PREFLIGHT_FLOOR = 20
DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE = (
    max(DEFAULT_HTTP_PREFLIGHT_TIMEOUT, _SOCKS_PREFLIGHT_FLOOR)
    if (is_socks_proxy_configured() and "IPTV_HTTP_PREFLIGHT_TIMEOUT" not in os.environ)
    else DEFAULT_HTTP_PREFLIGHT_TIMEOUT
)
DEFAULT_ASYNC_HTTP = _env_flag("IPTV_ASYNC_HTTP", True)
DEFAULT_HTTP_MAX_CONNECTIONS = int(
    os.environ.get("IPTV_HTTP_MAX_CONNECTIONS", str(DEFAULT_WORKERS))
)
# O preflight é a única fase sem ffmpeg concorrente: puro I/O HTTP com teto de
# 4s por request. A calibração (docs/operations/docker-local.md) mediu o limiar
# de HTTP puro em 64 conns (RTT p95 142ms); o colapso de DNS só aparecia com
# probes ffmpeg somados (48 conns + 24 ffmpeg → DNS p95 6s). Durante o
# preflight nenhum ffmpeg roda, então o orçamento pode ser o dobro da fase
# ativa sem tocar no mesmo limite. O scheduler ficava em ~8% CPU no preflight:
# o gargalo é espera de rede, não CPU local.
DEFAULT_HTTP_PREFLIGHT_MAX_CONNECTIONS = int(
    os.environ.get("IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS", "64")
)
# O preflight retém um resultado compacto por URL até o lote terminar. Catálogos
# exaustivos com centenas de milhares de entradas são divididos para manter o
# pico de memória independente do tamanho total.
DEFAULT_HTTP_PREFLIGHT_BATCH_SIZE = max(
    1, int(os.environ.get("IPTV_HTTP_PREFLIGHT_BATCH_SIZE", "10000"))
)
# URLs sem resultado ao estourar o prazo seguem para a fase ativa, sem falso
# negativo e sem perder resultados já concluídos.
DEFAULT_HTTP_PREFLIGHT_BATCH_DEADLINE = max(
    1.0, float(os.environ.get("IPTV_HTTP_PREFLIGHT_BATCH_DEADLINE", "600"))
)
# URLs puladas pelo circuito do preflight (SKIPPED_HOST) voltam ao próprio
# preflight depois do cooldown, até N rodadas, antes de cair na fase ativa.
# No VOD de 2026-09-22, 209.588 URLs de um host saudável foram para a fase
# ativa sequencial (4h30) porque o circuito abriu por uma rajada curta.
DEFAULT_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS = max(
    0, int(os.environ.get("IPTV_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS", "3"))
)
DEFAULT_HTTP_PREFLIGHT_REQUEUE_MAX_WAIT = max(
    0.0, float(os.environ.get("IPTV_HTTP_PREFLIGHT_REQUEUE_MAX_WAIT", "120"))
)
DEFAULT_HTTP_MAX_PER_HOST = int(os.environ.get("IPTV_HTTP_MAX_PER_HOST", "8"))
# Teto do AIMD por host só no preflight (começa em IPTV_HTTP_MAX_PER_HOST e sobe
# +1 a cada 3 sucessos, caindo à metade na falha). Com teto = piso = 8, os hosts
# gigantes (streams2.sofast.tv com 12 mil URLs, ~820 por lote) seguravam a
# barreira de cada lote em ~280s: a full de 2026-10-17 fez 12 req/s com 64
# conexões e timeout de 4s, ou seja, conexões ociosas esperando a cauda.
DEFAULT_HTTP_PREFLIGHT_MAX_PER_HOST = max(
    DEFAULT_HTTP_MAX_PER_HOST,
    int(os.environ.get("IPTV_HTTP_PREFLIGHT_MAX_PER_HOST", "24")),
)
# Os probes via curl só leem o status. Sem teto, um arquivo de filme era baixado
# até o --max-time: o host-prefilter do VOD de 2026-09-24 puxou 11 GB em 13 min
# em amostras de 4 s. Com Content-Length acima do teto o curl aborta logo após
# os headers (exit 63) e o -w ainda imprime o status recebido.
CURL_PROBE_MAX_FILESIZE = 1024 * 1024
DEFAULT_HTTP_MAX_BYTES = int(os.environ.get("IPTV_HTTP_MAX_BYTES", "32768"))
# O preflight usa este módulo só na chamada de validação (fetch tem o próprio
# DEFAULT_FETCH_RETRIES). Retry=0 é seguro aqui: falhas transitórias
# (timeout/DNS/5xx/conexão) não viram veredito — são adiadas ao probe ativo
# com timeout cheio. O retry=1 anterior só re-esperava até 4s antes de adiar,
# dobrando o custo de host morto sem mudar nenhum veredito. Falhas
# determinísticas (4xx/auth/conteúdo) jamais seriam salvas por retry.
DEFAULT_HTTP_RETRIES = int(os.environ.get("IPTV_HTTP_RETRIES", "0"))
DEFAULT_HTTP_RETRY_BUDGET_PER_HOST = int(
    os.environ.get("IPTV_HTTP_RETRY_BUDGET_PER_HOST", "2")
)
# Observabilidade de recursos durante a validação ativa. A amostragem é rara e
# agregada: mede pressão real sem registrar URLs, títulos ou FDs individuais.
DEFAULT_RESOURCE_SAMPLE_SECONDS = max(
    1.0, float(os.environ.get("IPTV_RESOURCE_SAMPLE_SECONDS", "15"))
)
DEFAULT_RESOURCE_MAX_SAMPLES = max(
    1, int(os.environ.get("IPTV_RESOURCE_MAX_SAMPLES", "240"))
)
DEFAULT_LOGO_SCAN = _env_flag("IPTV_LOGO_SCAN", True)
DEFAULT_LOGO_TIMEOUT = int(os.environ.get("IPTV_LOGO_TIMEOUT", "8"))
DEFAULT_LOGO_MAX_BYTES = int(os.environ.get("IPTV_LOGO_MAX_BYTES", "2097152"))
DEFAULT_LOGO_CONCURRENCY = int(os.environ.get("IPTV_LOGO_CONCURRENCY", "8"))
DEFAULT_LOGO_MAX_PER_HOST = int(os.environ.get("IPTV_LOGO_MAX_PER_HOST", "4"))
DEFAULT_LOGO_TTL = int(os.environ.get("IPTV_LOGO_TTL", "86400"))
# A configuração explícita de TTL do operador continua soberana.
DEFAULT_LOGO_STABLE_TTL = int(
    os.environ.get("IPTV_LOGO_STABLE_TTL", os.environ.get("IPTV_LOGO_TTL", "259200"))
)
DEFAULT_LOGO_NEGATIVE_TTL = int(os.environ.get("IPTV_LOGO_NEGATIVE_TTL", "604800"))
# 429/cooldown são falhas transitórias do scanner, não evidência de logo morta.
DEFAULT_LOGO_TRANSIENT_TTL = int(os.environ.get("IPTV_LOGO_TRANSIENT_TTL", "900"))
DEFAULT_LOGO_RATE_LIMIT_HOST_BUDGET = int(
    os.environ.get("IPTV_LOGO_RATE_LIMIT_HOST_BUDGET", "300")
)
DEFAULT_LOGO_RATE_LIMIT_HOST_INTERVAL = float(
    os.environ.get("IPTV_LOGO_RATE_LIMIT_HOST_INTERVAL", "0.2")
)
DEFAULT_LOGO_RATE_LIMIT_COOLDOWN = float(
    os.environ.get("IPTV_LOGO_RATE_LIMIT_COOLDOWN", "300")
)
DEFAULT_LOGO_CANDIDATE_LIMIT = max(
    1, int(os.environ.get("IPTV_LOGO_CANDIDATE_LIMIT", "5"))
)
DEFAULT_LOGO_CACHE_MAX_BYTES = max(
    0, int(os.environ.get("IPTV_LOGO_CACHE_MAX_BYTES", "536870912"))
)
DEFAULT_LOGO_ADOPT = _env_flag("IPTV_LOGO_ADOPT", True)
DEFAULT_LOGO_INDEX_TTL = int(os.environ.get("IPTV_LOGO_INDEX_TTL", "604800"))
# Logos oficiais do iptv-org casadas por ``tvg-id``. O índice curado por nome
# deixava 13.608 títulos sem correspondência; a identidade exata cobre 41% dos
# ids publicados, inclusive onde a logo declarada está morta.
DEFAULT_LOGO_CHANNEL_INDEX = _env_flag("IPTV_LOGO_CHANNEL_INDEX", True)
DEFAULT_LOGO_INDEX_TIMEOUT = int(os.environ.get("IPTV_LOGO_INDEX_TIMEOUT", "10"))
DEFAULT_LOGO_DEAD_HOST_MIN_URLS = int(
    os.environ.get("IPTV_LOGO_DEAD_HOST_MIN_URLS", "20")
)
DEFAULT_LOGO_UNMATCHED_REPORT_LIMIT = max(
    0, int(os.environ.get("IPTV_LOGO_UNMATCHED_REPORT_LIMIT", "1000"))
)
# Herança de logo entre o mesmo canal vindo de fontes diferentes; não faz
# nenhuma requisição nova, só reutiliza um resultado já verificado no run.
DEFAULT_LOGO_SIBLING_REUSE = _env_flag("IPTV_LOGO_SIBLING_REUSE", True)

# Probe ativo com ffmpeg: ffmpeg NÃO suporta proxy SOCKS (não há protocolo `socks`
# em `ffmpeg -protocols`), então sob Tor/SOCKS ele conectaria DIRETO ao stream e
# vazaria o IP real. Dois modos anti-vazamento:
#   1. torsocks presente → o ffmpeg é envelopado em `torsocks`, que intercepta as
#      syscalls de socket e tunela pela rede SOCKS sem vazar. O probe ativo
#      permanece LIGADO (validação real preservada sob Tor).
#   2. torsocks ausente → o probe ffmpeg é DESLIGADO sob SOCKS; a validação passa
#      a depender só do preflight curl, que tunela nativamente via ALL_PROXY.
# Override manual sempre vence: IPTV_ACTIVE_PROBE=1/0.
_TORSOCKS_BIN = shutil.which("torsocks")
USE_TORSOCKS_FOR_FFMPEG = is_socks_proxy_configured() and _TORSOCKS_BIN is not None
if "IPTV_ACTIVE_PROBE" in os.environ:
    DEFAULT_ACTIVE_PROBE = _env_flag("IPTV_ACTIVE_PROBE", True)
elif not is_socks_proxy_configured():
    DEFAULT_ACTIVE_PROBE = True
else:
    # sob SOCKS: só mantém o probe ativo se puder tunelar via torsocks
    DEFAULT_ACTIVE_PROBE = USE_TORSOCKS_FOR_FFMPEG
# O preset overnight eleva ``timeout`` para 60 s, mas deixar cada ffmpeg ocupar
# todo esse teto criou uma cauda p95 próxima de 50 s em produção. O probe ativo
# tem orçamento próprio: 0 herda o timeout geral; o padrão de 30 s ainda tolera
# manifests lentos e mantém a falha inconclusiva elegível à histerese.
DEFAULT_ACTIVE_PROBE_TIMEOUT = int(os.environ.get("IPTV_ACTIVE_PROBE_TIMEOUT", "30"))
# Streams malformados podem induzir o decoder a reservar centenas de MiB. No
# droplet de 4 GiB isso já fez vários ffmpeg e o processo Python serem mortos
# pelo OOM killer. ``prlimit`` limita o espaço de endereçamento de cada probe;
# os limites internos reduzem paralelismo e buffers sem enfraquecer o teste de
# áudio/vídeo. Zero desativa cada limite explicitamente.
DEFAULT_FFMPEG_MEMORY_LIMIT_MIB = max(
    0, int(os.environ.get("IPTV_FFMPEG_MEMORY_LIMIT_MIB", "640"))
)
DEFAULT_FFMPEG_MAX_ALLOC_BYTES = max(
    0, int(os.environ.get("IPTV_FFMPEG_MAX_ALLOC_BYTES", "134217728"))
)
DEFAULT_FFMPEG_THREADS = max(1, int(os.environ.get("IPTV_FFMPEG_THREADS", "1")))
DEFAULT_FFMPEG_PROBESIZE = max(
    0, int(os.environ.get("IPTV_FFMPEG_PROBESIZE", "10000000"))
)
DEFAULT_FFMPEG_ANALYZE_DURATION_US = max(
    0, int(os.environ.get("IPTV_FFMPEG_ANALYZE_DURATION_US", "5000000"))
)
# O teto por processo contém um decoder isolado, mas um host que serve milhares
# de streams malformados ocupa todos os workers ao mesmo tempo. Antes de gastar
# memória nova, cada probe espera haver folga real no host. Como todo probe tem
# timeout próprio, a espera termina sozinha; pressão nunca vira veredito.
DEFAULT_FFMPEG_MIN_AVAILABLE_MIB = max(
    0, int(os.environ.get("IPTV_FFMPEG_MIN_AVAILABLE_MIB", "512"))
)
DEFAULT_FFMPEG_HEADROOM_WAIT_SECONDS = max(
    0.0, float(os.environ.get("IPTV_FFMPEG_HEADROOM_WAIT_SECONDS", "120"))
)
DEFAULT_HOST_PREFILTER = _env_flag("IPTV_HOST_PREFILTER", True)
# O limiar antigo (5000) foi calibrado para uma forma de catálogo que não existe
# mais: em 2026-08-03 o maior host tinha 442 URLs e só 3 passavam de 300, então
# o prefiltro nunca disparava (``host_prefilter_skipped: 0`` em todos os runs) e
# o circuit-breaker ficava como único freio, já com o host testado. Com 150 o
# amostrador cobre a cauda pesada gastando ``_SAMPLE`` probes por host.
DEFAULT_HOST_PREFILTER_MIN_URLS = int(
    os.environ.get("IPTV_HOST_PREFILTER_MIN_URLS", "150")
)
DEFAULT_HOST_PREFILTER_SAMPLE = int(os.environ.get("IPTV_HOST_PREFILTER_SAMPLE", "25"))
DEFAULT_HOST_PREFILTER_SAMPLE_LARGE = int(
    os.environ.get("IPTV_HOST_PREFILTER_SAMPLE_LARGE", "100")
)
DEFAULT_HOST_PREFILTER_LARGE_HOST_URLS = int(
    os.environ.get("IPTV_HOST_PREFILTER_LARGE_HOST_URLS", "100000")
)
DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT = float(
    os.environ.get("IPTV_HOST_PREFILTER_MIN_SUCCESS_PCT", "2")
)
# AUD-01: a amostra do prefiltro usa o mesmo timeout da validação. Com 5 s
# (até 2026-12-11) um painel lento reprovava a amostra e o host inteiro saía
# sem teste, embora passasse nos 12 s da validação normal. 0 = timeout da
# validação; um valor positivo volta a limitar a amostra a ele.
DEFAULT_HOST_PREFILTER_TIMEOUT = int(os.environ.get("IPTV_HOST_PREFILTER_TIMEOUT", "0"))
# Fonte com uptime acima deste percentual em ``source_reliability`` ganha uma
# segunda amostra (resgate) antes de o host ser cortado.
DEFAULT_HOST_PREFILTER_RESCUE_UPTIME_PCT = float(
    os.environ.get("IPTV_HOST_PREFILTER_RESCUE_UPTIME_PCT", "50")
)
# Um estrato (fonte, credencial) só é cortado sozinho, com o resto do host
# vivo, depois de pelo menos esta quantidade de amostras sem nenhum sucesso.
DEFAULT_HOST_PREFILTER_STRATUM_MIN_SAMPLE = max(
    1, int(os.environ.get("IPTV_HOST_PREFILTER_STRATUM_MIN_SAMPLE", "3"))
)
DEFAULT_HOST_PREFILTER_SAMPLE_WORKERS = max(
    1, int(os.environ.get("IPTV_HOST_PREFILTER_SAMPLE_WORKERS", "16"))
)

# F1: circuit-breaker por host dentro do estágio de validação. Um host morto
# (DNS caído, connection refused, timeout) faz cada stream restante gastar o
# timeout inteiro — uma tempestade de timeouts que domina as 3-4h do estágio.
# Após K falhas de conexão consecutivas no mesmo host, abrimos o circuito e
# pulamos os streams restantes daquele host sem sondá-los. Códigos HTTP reais
# (404/403) NÃO abrem o circuito: respondem rápido e provam que o host vive.
DEFAULT_HOST_CIRCUIT_BREAKER = _env_flag("IPTV_HOST_CIRCUIT_BREAKER", True)
# Cofre de streams (``iptv_vault``): URLs com falhas seguidas descansam fora da
# bateia com reteste espaçado (7, 14, 28, 56 dias). Vale para daily, full e
# disparos manuais; 0 volta a testar tudo a cada run.
DEFAULT_STREAM_VAULT = _env_flag("IPTV_STREAM_VAULT", True)
# AUD-02: a full é o único run sem cache e deve testar o cofre inteiro. Com o
# pulo do cofre aceito no gate, a full 2057cb55 deixou 84.466 URLs (34,2%) sem
# teste. Ligada no run_full_validation_remote.sh; o resultado recalibra o
# descanso de cada classe (``vault_recovery``).
DEFAULT_STREAM_VAULT_IGNORE = _env_flag("IPTV_STREAM_VAULT_IGNORE", False)
# Liberação parcial do cofre: a cada run, uma fatia dos streams em descanso é
# testada mesmo assim. Em 2026-12-09, 81% das 6.514 entradas brasileiras fora
# do functional estavam descansando (6 a 12 falhas, volta só em 7 a 56 dias),
# e 30% de uma amostra de 200 delas respondia na hora. Canal de família do
# registro (Premiere, SporTV...) volta com fatia maior: perder um desses custa
# mais que retestar um FAST qualquer.
DEFAULT_VAULT_PROBATION_PCT = max(
    0.0, min(100.0, _env_float("IPTV_STREAM_VAULT_PROBATION_PCT", 5.0))
)
DEFAULT_VAULT_PROBATION_KNOWN_PCT = max(
    0.0, min(100.0, _env_float("IPTV_STREAM_VAULT_PROBATION_KNOWN_PCT", 25.0))
)
# Inventário VOD no catalog.db do run linear. Nenhum leitor o consome: o
# exportador direto e a série F6 juntam com ``validation_results`` (só linear) e
# o Cinema lê o ``vod.db`` do pipeline VOD. Em 2026-10-18 eram 2,59 M das 5,97 M
# origens por run e ~37 min de daily/full (persistência + estrutura renderizada).
DEFAULT_CATALOG_PERSIST_VOD = _env_flag("IPTV_CATALOG_PERSIST_VOD", False)
# O merge separa o VOD por entrada e o grava em streaming num arquivo ao lado do
# master, com dedup por hash de 8 bytes. Em 2026-12-02 o VOD era 92% das 1,57 M
# entradas do daily e as fulls com 3,89 M morreram por OOM (7 GB+ no merge só
# para guardar representantes e origens). Com o inventário VOD no catálogo
# ligado o merge volta ao caminho integral, que precisa das origens VOD.
DEFAULT_MERGE_SPLIT_VOD = _env_flag("IPTV_MERGE_SPLIT_VOD", True)


def daily_includes_vod() -> bool:
    """O daily normaliza e publica o VOD junto com os canais lineares?

    ``IPTV_DAILY_VOD=0`` deixa o daily só linear: o VOD (3,5 M de 3,95 M
    entradas em 2026-12-05) dominava merge, normalize e snapshot e derrubou
    dailies por OOM. O merge continua separando o VOD em ``vod-merged.m3u``,
    que o daily devolve a ``current/``, e o job semanal de VOD roda
    ``normalize --vod-only`` antes de validar. Lido a cada chamada para que o
    ambiente do job (e os testes) decidam.
    """
    return _env_flag("IPTV_DAILY_VOD", True)


DEFAULT_HOST_CIRCUIT_THRESHOLD = int(
    os.environ.get("IPTV_HOST_CIRCUIT_THRESHOLD", "12")
)
# Breaker próprio da 2ª passagem tardia. Vale também na full (cujo breaker
# principal é desligado para a cobertura ficar integral): os candidatos já foram
# testados na 1ª passagem, então pular o restante de um host que segue sem
# responder não reduz cobertura. Em 2026-10-17 um único host mediatailor
# consumiu 2.876 retentativas e ~20 min sem nenhuma recuperação.
DEFAULT_DEFERRED_RETRY_HOST_BREAKER = _env_flag(
    "IPTV_DEFERRED_RETRY_HOST_BREAKER", True
)
# D3: a cada N streams pulados de um host aberto, um vira sonda de
# meia-abertura. Sem isso o host colapsado fica fora do run inteiro — eram
# ~7,3 mil streams por dia nunca testados. 0 desliga a meia-abertura.
DEFAULT_HOST_CIRCUIT_PROBE_EVERY = int(
    os.environ.get("IPTV_HOST_CIRCUIT_PROBE_EVERY", "50")
)
# AUD-04: o breaker abria depois de 12 falhas seguidas mesmo em host que vinha
# respondendo. No VOD 38c9ec76, 17.901 transitórias saíram do breaker de um
# host com 96% de sucesso na amostra. Host saudável no run (acima de
# ``_HEALTHY_PCT`` com ao menos ``_HEALTHY_MIN_SEEN`` testes) só abre depois
# de ``_HEALTHY_FACTOR`` vezes o limiar, e aberto manda uma sonda a cada
# ``_HEALTHY_PROBE_EVERY`` pulos em vez de 50.
DEFAULT_HOST_CIRCUIT_HEALTHY_PCT = _env_float("IPTV_HOST_CIRCUIT_HEALTHY_PCT", 50.0)
DEFAULT_HOST_CIRCUIT_HEALTHY_MIN_SEEN = max(
    1, int(os.environ.get("IPTV_HOST_CIRCUIT_HEALTHY_MIN_SEEN", "20"))
)
DEFAULT_HOST_CIRCUIT_HEALTHY_FACTOR = max(
    1, int(os.environ.get("IPTV_HOST_CIRCUIT_HEALTHY_FACTOR", "4"))
)
DEFAULT_HOST_CIRCUIT_HEALTHY_PROBE_EVERY = max(
    1, int(os.environ.get("IPTV_HOST_CIRCUIT_HEALTHY_PROBE_EVERY", "5"))
)
# Timeout ativo adaptativo por latência de preflight. O preflight mede o TTFB
# de cada URL (latency_ms); host que respondeu perto do teto de 4s raramente
# sustenta o probe ffmpeg até o timeout cheio — cada um desses ocupa um worker
# pelo timeout inteiro e forma a cauda da fase ativa. URLs com preflight lento
# usam um teto menor (piso conservador = nível do overpowered, 12s, que já
# entregava 21% de válidos). Vereditos não mudam de natureza: rápido continua
# com timeout cheio; lento ganha fail-fast em vez de timeout integral.
# IPTV_ACTIVE_ADAPTIVE_TIMEOUT=0 desliga (volta ao timeout único).
DEFAULT_ACTIVE_ADAPTIVE_TIMEOUT = _env_flag("IPTV_ACTIVE_ADAPTIVE_TIMEOUT", True)
DEFAULT_ACTIVE_SLOW_HOST_MS = max(
    1, int(os.environ.get("IPTV_ACTIVE_SLOW_HOST_MS", "3000"))
)
DEFAULT_ACTIVE_SLOW_HOST_TIMEOUT = max(
    1, int(os.environ.get("IPTV_ACTIVE_SLOW_HOST_TIMEOUT", "12"))
)
# Retry transitório exclusivo da fase ativa. O preflight usa retry=0 por
# desenho (transitório adia p/ probe ativo em vez de re-esperar 4s); sem
# retry no ativo, um timeout isolado vira `transient_unresolved` e reprova o
# quality gate do full. 1 retry recupera jitter/DNS sem pagar cauda de timeout
# cheio em host morto (host morto cai no circuit-breaker antes do retry em
# massa). 0 desliga (volta ao comportamento anterior).
DEFAULT_ACTIVE_TRANSIENT_RETRIES = max(
    0, int(os.environ.get("IPTV_ACTIVE_TRANSIENT_RETRIES", "1"))
)
# Retentativas transitórias podem ser adiadas para uma segunda passagem. Assim
# endpoints rápidos não ficam atrás da cauda de timeout.
DEFAULT_ACTIVE_DEFERRED_RETRIES = _env_flag("IPTV_ACTIVE_DEFERRED_RETRIES", True)
DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT = max(
    1, int(os.environ.get("IPTV_ACTIVE_FIRST_PASS_TIMEOUT", "8"))
)
# AUD-04: toda transitória da 1ª passagem chega à 2ª. Com o teto antigo
# (2000, ou 15000 nos scripts) o resto ficava como inválido sem nova chance.
# 0 = sem teto; um valor positivo volta a limitar.
DEFAULT_ACTIVE_DEFERRED_RETRY_LIMIT = max(
    0, int(os.environ.get("IPTV_ACTIVE_DEFERRED_RETRY_LIMIT", "0"))
)
# Intervalo mínimo, em segundos, entre a última falha transitória da 1ª
# passagem e o início da 2ª: a retentativa imediata repete a mesma rajada.
DEFAULT_ACTIVE_DEFERRED_RETRY_MIN_GAP = max(
    0.0, _env_float("IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP", 0.0)
)
# AUD-21: a 2ª passagem recuperava 32,5% das transitórias no daily e o p95 do
# probe ativo batia no teto de 14 s: o timeout fixo cortava host lento e bom.
# Nas retentativas o timeout passa a seguir o p95 de sucesso do host no run
# (com folga), entre o timeout da retentativa e este teto.
DEFAULT_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX = max(
    1, int(os.environ.get("IPTV_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX", "45"))
)
# 3ª passagem para o que seguiu transitório, depois de um intervalo e dentro de
# um orçamento de segundos (0 = sem orçamento). Desligada por padrão no código;
# os scripts de daily, full e VOD a ligam.
DEFAULT_ACTIVE_THIRD_PASS = _env_flag("IPTV_ACTIVE_THIRD_PASS", False)
DEFAULT_ACTIVE_THIRD_PASS_MIN_GAP = max(
    0.0, _env_float("IPTV_ACTIVE_THIRD_PASS_MIN_GAP", 0.0)
)
DEFAULT_ACTIVE_THIRD_PASS_BUDGET = max(
    0.0, _env_float("IPTV_ACTIVE_THIRD_PASS_BUDGET", 900.0)
)
# Diagnóstico de 2026-09-16/17: a 2ª passagem reusava o timeout da 1ª passagem
# (ex.: 18s), mas hosts que só respondem sob rede congestionada precisam de
# mais tempo, não de uma segunda tentativa igual à primeira. 0 preserva o
# comportamento antigo (timeout da 1ª passagem); >0 vira um piso aplicado só
# na retentativa tardia.
DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT = max(
    0, int(os.environ.get("IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT", "0"))
)
# Slow lane: hosts cronicamente lentos nas últimas N fulls (falha ≥6s média e
# quase sempre inválidos) são re-testados ao FINAL do run com timeout longo, em
# vez de pagarem timeout cheio na 1ª passada e contaminarem a fase ativa.
# Critério conservador: o host precisa qualificar em TODAS as últimas N
# execuções full — colapso isolado de egress não coloca ninguém na lane.
DEFAULT_SLOW_LANE = _env_flag("IPTV_SLOW_LANE", True)
DEFAULT_SLOW_LANE_RUNS = max(1, int(os.environ.get("IPTV_SLOW_LANE_RUNS", "3")))
DEFAULT_SLOW_LANE_MIN_FAILS = max(
    1, int(os.environ.get("IPTV_SLOW_LANE_MIN_FAILS", "5"))
)
DEFAULT_SLOW_LANE_MIN_AVG_SECONDS = max(
    0.0, float(os.environ.get("IPTV_SLOW_LANE_MIN_AVG_SECONDS", "15"))
)
DEFAULT_SLOW_LANE_MAX_SUCCESS_PCT = max(
    0.0, float(os.environ.get("IPTV_SLOW_LANE_MAX_SUCCESS_PCT", "15"))
)
# Lane de início lento: hosts que FUNCIONAM, mas cujo primeiro frame demora mais
# que o 1º passe. No full a3954b69 (2026-09-25), 96% dos 4.707 recuperados na
# 2ª passagem levaram 18–32 s (FAST com SSAI: wurl, amagi, cloudfront): o
# 1º passe de 10 s gastava ~12,6 h-worker só para adiá-los. A slow lane acima
# não os pega porque exige sucesso < 15%. Critério: no full mais recente em que o
# host teve ≥ MIN_VALID válidos frescos, a latência média dos válidos passou do
# timeout do 1º passe (padrão). Válidos no 1º passe ficam sempre abaixo dele,
# então média acima significa que a maioria só passou no timeout longo; a
# medição dentro da lane continua acima do limiar, sem oscilar entre runs.
DEFAULT_SLOW_START_LANE = _env_flag("IPTV_SLOW_START_LANE", True)
DEFAULT_SLOW_START_MIN_VALID = max(
    1, int(os.environ.get("IPTV_SLOW_START_MIN_VALID", "3"))
)
DEFAULT_SLOW_START_MIN_AVG_SECONDS = max(
    0.0,
    float(
        os.environ.get("IPTV_SLOW_START_MIN_AVG_SECONDS")
        or DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT
    ),
)
# Full gate auditável. `audit` (padrão) sempre grava quality-*.json e só avisa;
# `enforcing` volta a levantar RuntimeError. O teto padrão de 15% dá folga
# sobre o colapso de 27.4% observado em 2026-09-08 até a rede/fontes
# estabilizarem; o gate de 20% em iptv_quality.py continua como referência.
DEFAULT_FULL_GATE_MODE = (
    os.environ.get("IPTV_FULL_GATE_MODE", "enforcing").strip().lower() or "enforcing"
)
try:
    DEFAULT_FULL_MAX_TRANSIENT_PCT = float(
        os.environ.get("IPTV_FULL_MAX_TRANSIENT_PCT", "20.0")
    )
except ValueError:
    DEFAULT_FULL_MAX_TRANSIENT_PCT = 20.0
# Quarentena automática de hosts transitórios. Ligada por padrão desde
# 2026-09-09: hosts com circuito aberto eram re-testados a cada run, pagavam
# o timeout cheio, contaminavam a amostra do TTL adaptativo e formavam a
# cauda dos dailies da tarde. Com =1, hosts com circuito aberto no run são
# anexados a blocked_hosts.txt com TTL de 14 dias; o validate continua
# expondo `transient_host_suggestions` para auditoria manual.
DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS = _env_flag(
    "IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS", True
)
DEFAULT_PREFLIGHT000_QUARANTINE_MIN_URLS = max(
    1, int(os.environ.get("IPTV_PREFLIGHT000_QUARANTINE_MIN_URLS", "100"))
)
DEFAULT_PREFLIGHT000_QUARANTINE_MIN_PCT = max(
    0.0, float(os.environ.get("IPTV_PREFLIGHT000_QUARANTINE_MIN_PCT", "50.0"))
)
# D4: quantos runs consecutivos um stream já publicado sobrevive a falhas
# inconclusivas antes de sair do funcional. 0 desliga a histerese.
DEFAULT_FUNCTIONAL_GRACE_RUNS = int(os.environ.get("IPTV_FUNCTIONAL_GRACE_RUNS", "2"))
# Carência maior para quem sequer foi testado: um stream pulado pelo
# circuit-breaker ou pelo prefiltro não produziu veredito nenhum, e gastar a
# mesma carência de uma falha real derrubava streams sadios só porque o host
# ficou fora do run. Em 2026-08-03, 2193 streams foram pulados e a histerese
# segurou apenas 767. O teto continua existindo para que um host morto de vez
# não fique publicado para sempre: 6 runs ≈ 3 dias nas duas janelas diárias.
DEFAULT_UNTESTED_GRACE_RUNS = int(os.environ.get("IPTV_UNTESTED_GRACE_RUNS", "6"))
FUNCTIONAL_GRACE_PATH = DATA_DIR / "functional_grace.json"
#: Marca, no detalhe, o segundo teste de quem está no ar e reprovou.
PUBLISHED_RETRY_MARKER = "published_retry=1"

URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
DISCOVERY_RE = re.compile(
    r"https?://[^\s\"'<>]+?(?:\.m3u8?|\.m3u|\.pls)(?:\?[^\s\"'<>]*)?", re.I
)
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="((?:\\.|[^"\\])*)"')
TVG_ID_QUALITY_SUFFIX_RE = re.compile(r"@(?:SD|HD|FHD|UHD|4K)$", re.IGNORECASE)
HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
BLOCK_PATTERNS = [
    re.compile(r"token=\*\*\*", re.I),
    re.compile(r"example\.com", re.I),
    re.compile(r"localhost", re.I),
    re.compile(r"placeholder", re.I),
    re.compile(r"sample\s*stream", re.I),
    re.compile(r"test\s*stream", re.I),
]

_CREDENTIALS_RE = re.compile(r"^(https?://)([^@/:]+:[^@/]+)@(.+)$")


_SD_PRIORITY = {"error": "<3>", "warn": "<4>", "info": "<6>", "debug": "<7>"}
_USE_JOURNAL: bool | None = None


def feedback(message: str, *, level: str = "info") -> None:
    """Emite uma linha de log para stderr no formato `[level] message`.

    Quando executado sob systemd (JOURNAL_STREAM presente no ambiente),
    adiciona prefixo de prioridade SD_JOURNAL para nível correto no journal.
    """
    global _USE_JOURNAL
    if _USE_JOURNAL is None:
        _USE_JOURNAL = "JOURNAL_STREAM" in os.environ
    if _USE_JOURNAL:
        prefix = _SD_PRIORITY.get(level, "<6>")
        print(f"{prefix}[{level}] {message}", file=sys.stderr, flush=True)
    else:
        print(f"[{level}] {message}", file=sys.stderr, flush=True)


def notify_desktop(
    title: str,
    body: str = "",
    *,
    urgency: str = "normal",
    icon: str = "dialog-information",
) -> bool:
    """Envia notificação desktop via notify-send se disponível e não suprimida.

    Retorna True se enviou, False se notify-send não encontrado ou IPTV_NO_NOTIFY=1.
    Urgency: low | normal | critical.
    """
    if os.environ.get("IPTV_NO_NOTIFY") == "1":
        return False
    binary = shutil.which("notify-send")
    if not binary:
        return False
    try:
        subprocess.run(
            [binary, f"--urgency={urgency}", f"--icon={icon}", title, body],
            check=False,
            capture_output=True,
            timeout=5,
        )
        return True
    except Exception:
        return False


# ──────────────────────────────────────────────────────────── Feature: Auth ──


def extract_auth(url: str) -> tuple[str, str | None]:
    """Extrai credenciais de URL (user:pass@host) ou lê Bearer de env.

    Retorna (url_sem_credenciais, valor_do_header_Authorization).
    A senha nunca aparece em logs — use a url retornada para logar.
    Env: IPTV_BEARER_<HOST_EM_MAIUSCULAS_COM_UNDERSCORE> para Bearer tokens.
    """
    m = _CREDENTIALS_RE.match(url)
    if m:
        scheme, credentials, rest = m.groups()
        token = base64.b64encode(credentials.encode()).decode()
        return f"{scheme}{rest}", f"Basic {token}"
    host_key = (
        (urlparse(url).hostname or "").upper().replace(".", "_").replace("-", "_")
    )
    bearer = os.environ.get(f"IPTV_BEARER_{host_key}")
    if bearer:
        return url, f"Bearer {bearer}"
    return url, None


def entry_playback_headers(entry: "Entry") -> dict[str, str]:
    """Extrai contexto HTTP seguro de EXTVLCOPT/KODIPROP da entrada."""
    return playback_headers(entry.extra)


def entry_request_context(entry: "Entry") -> str:
    """Fingerprint opaco dos headers que alteram a resposta da mesma URL."""
    headers = entry_playback_headers(entry)
    if not headers:
        return ""
    payload = json.dumps(
        sorted((key.casefold(), value) for key, value in headers.items()),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def entry_uses_drm(entry: "Entry") -> bool:
    """Indica entradas que dependem de licença/inputstream, não de ffmpeg puro."""
    return any(
        raw.startswith(
            (
                "#KODIPROP:inputstream.adaptive.license_type=",
                "#KODIPROP:inputstream.adaptive.license_key=",
            )
        )
        for raw in entry.extra
    )


# ─────────────────────────────────────────────── Feature: Validation Cache ──


class ValidationCache:
    """Cache SQLite thread-safe, canônico e batelado de validações.

    A API unitária permanece por compatibilidade; ``get_many`` e ``set_many``
    evitam abrir uma conexão por stream no caminho quente da validação.
    """

    def __init__(
        self,
        path: Path | None = None,
        ttl: int | None = None,
        policy: CacheTtlPolicy | None = None,
    ) -> None:
        # Resolvidos em tempo de chamada para que patches de teste funcionem
        self._path = path if path is not None else VALIDATION_CACHE_PATH
        self._ttl_valid = ttl if ttl is not None else DEFAULT_CACHE_TTL_VALID
        self._ttl_invalid = ttl if ttl is not None else DEFAULT_CACHE_TTL_INVALID
        # TTL legado para entradas antigas sem expires_at
        self._ttl_legacy = ttl if ttl is not None else DEFAULT_CACHE_TTL
        self._policy = policy or DEFAULT_CACHE_POLICY
        if ttl is not None:
            self._policy = CacheTtlPolicy(ttl, ttl, ttl, ttl, ttl)
        self._lock = threading.Lock()
        if self._ttl_valid > 0 or self._ttl_invalid > 0 or self._ttl_legacy > 0:
            self._init_db()

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(str(self._path), check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA secure_delete=ON")
            return conn
        except sqlite3.Error as exc:
            parent = self._path.parent
            raise RuntimeError(
                "falha ao abrir cache SQLite: "
                f"path={self._path} parent_exists={parent.exists()} "
                f"parent_writable={os.access(parent, os.W_OK) if parent.exists() else False} "
                f"cwd={Path.cwd()} error={exc}"
            ) from exc

    @contextlib.contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            conn.execute("""CREATE TABLE IF NOT EXISTS stream_cache (
                    url       TEXT PRIMARY KEY,
                    ok        INTEGER NOT NULL,
                    detail    TEXT NOT NULL,
                    checked_at REAL NOT NULL,
                    expires_at REAL,
                    latency_ms REAL,
                    cache_key TEXT
                )""")
            cols = {
                row[1]
                for row in conn.execute("PRAGMA table_info(stream_cache)").fetchall()
            }
            if "expires_at" not in cols:
                conn.execute("ALTER TABLE stream_cache ADD COLUMN expires_at REAL")
            # P4-FEAT-019: coluna de latência para QoS; migração in-place idempotente.
            if "latency_ms" not in cols:
                conn.execute("ALTER TABLE stream_cache ADD COLUMN latency_ms REAL")
            if "cache_key" not in cols:
                conn.execute("ALTER TABLE stream_cache ADD COLUMN cache_key TEXT")
            # Falhas definitivas consecutivas, para o backoff de reteste.
            if "fail_count" not in cols:
                conn.execute(
                    "ALTER TABLE stream_cache "
                    "ADD COLUMN fail_count INTEGER NOT NULL DEFAULT 0"
                )
            conn.execute(
                "UPDATE stream_cache SET cache_key = url WHERE cache_key IS NULL"
            )
            # Migra entradas antigas com Basic Auth inline sem reter a senha na
            # coluna primária. Tokens de query permanecem locais por desenho,
            # mas credenciais user:pass nunca devem sobreviver no cache.
            legacy_auth_rows = conn.execute(
                "SELECT url, ok, detail, checked_at, expires_at, latency_ms "
                "FROM stream_cache WHERE url LIKE '%@%'"
            ).fetchall()
            for (
                raw_url,
                ok,
                detail,
                checked_at,
                expires_at,
                latency_ms,
            ) in legacy_auth_rows:
                identity = canonicalize_stream_url(str(raw_url))
                if not identity.authorization_fingerprint:
                    continue
                storage_url = f"{identity.sanitized_url}|auth={identity.authorization_fingerprint}"
                conn.execute(
                    "INSERT OR REPLACE INTO stream_cache "
                    "(url, cache_key, ok, detail, checked_at, expires_at, latency_ms) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        storage_url,
                        identity.cache_key,
                        ok,
                        detail,
                        checked_at,
                        expires_at,
                        latency_ms,
                    ),
                )
                conn.execute("DELETE FROM stream_cache WHERE url = ?", (raw_url,))
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_checked_at ON stream_cache(checked_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_expires_at ON stream_cache(expires_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_key ON stream_cache(cache_key)"
            )
        with contextlib.suppress(OSError):
            self._path.chmod(0o600)

    @staticmethod
    def _unexpired(row: tuple[object, ...], now: float, legacy_ttl: int) -> bool:
        _url, _key, _ok, _detail, checked_at, expires_at, _latency = row
        if expires_at is not None:
            return now <= float(cast(Any, expires_at))
        return legacy_ttl > 0 and now - float(cast(Any, checked_at)) <= legacy_ttl

    @staticmethod
    def _contextual_key(url: str, context: str = "") -> str:
        key = canonicalize_stream_url(url).cache_key
        return f"{key}|headers={context}" if context else key

    def get_many(
        self,
        urls: Iterable[str],
        contexts: dict[str, str] | None = None,
    ) -> dict[str, tuple[bool, str, float | None]]:
        """Retorna resultados ainda válidos por URL e contexto de headers."""
        requested = list(dict.fromkeys(urls))
        if not requested or (
            self._ttl_valid <= 0 and self._ttl_invalid <= 0 and self._ttl_legacy <= 0
        ):
            return {}
        contexts = contexts or {}
        requested_keys = {
            url: self._contextual_key(url, contexts.get(url, "")) for url in requested
        }
        rows: list[tuple[object, ...]] = []
        # SQLite aceita normalmente 999 parâmetros; deixa margem para os dois INs.
        chunk_size = 400
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            for offset in range(0, len(requested), chunk_size):
                chunk = requested[offset : offset + chunk_size]
                keys = [requested_keys[url] for url in chunk]
                placeholders = ",".join("?" for _ in chunk)
                rows.extend(
                    conn.execute(
                        "SELECT url, cache_key, ok, detail, checked_at, expires_at, latency_ms "
                        f"FROM stream_cache WHERE cache_key IN ({placeholders}) OR url IN ({placeholders})",
                        (*keys, *chunk),
                    ).fetchall()
                )
        now = time.time()
        result: dict[str, tuple[bool, str, float | None]] = {}
        rows_by_key: dict[str, list[tuple[object, ...]]] = {}
        rows_by_url: dict[str, list[tuple[object, ...]]] = {}
        for row in rows:
            if not self._unexpired(row, now, self._ttl_legacy):
                continue
            rows_by_url.setdefault(str(row[0]), []).append(row)
            rows_by_key.setdefault(str(row[1]), []).append(row)
        for url in requested:
            requested_key = requested_keys[url]
            # As consultas já são bateladas; indexar as linhas também precisa
            # ser O(n). Varrer todas as linhas para cada URL tornava 40 mil
            # hits de cache um cruzamento quadrático de bilhões de comparações.
            matches = [
                *rows_by_key.get(requested_key, ()),
                # Fallback literal só vale sem contexto. Um resultado obtido
                # sem Referer/UA não pode contaminar a variante com headers.
                *(rows_by_url.get(url, ()) if not contexts.get(url) else ()),
            ]
            if not matches:
                continue
            # A chave canônica vence uma entrada legada literal; depois, a mais nova.
            matches.sort(
                key=lambda row: (
                    row[1] == requested_key,
                    float(cast(Any, row[4])),
                ),
                reverse=True,
            )
            _raw, _key, ok, detail, _checked_at, _expires_at, latency_ms = matches[0]
            result[url] = (
                bool(ok),
                str(detail),
                float(cast(Any, latency_ms)) if latency_ms is not None else None,
            )
        return result

    def get(self, url: str) -> tuple[bool, str] | None:
        """Retorna `(ok, detalhe)` do cache se TTL não expirou; None se ausente ou expirado."""
        cached = self.get_many([url]).get(url)
        return (cached[0], cached[1]) if cached is not None else None

    def set(
        self,
        url: str,
        ok: bool,
        detail: str,
        latency_ms: float | None = None,
        context: str = "",
    ) -> None:
        """Grava ou substitui resultado no cache com timestamp atual.

        `latency_ms` (P4-FEAT-019) é a latência observada do teste ativo, usada
        posteriormente pela análise de QoS. Pode ser None quando não medida.
        """
        self.set_many([(url, ok, detail, latency_ms, context)])

    def set_many(
        self,
        values: Iterable[
            tuple[str, bool, str, float | None]
            | tuple[str, bool, str, float | None, str]
        ],
    ) -> None:
        """Grava resultados em uma única transação, substituindo chave canônica.

        Falhas definitivas consecutivas escalonam o TTL de reteste
        (``_CACHE_BACKOFF_FACTORS``); um sucesso zera o contador. Falhas
        transitórias preservam o contador sem escalonar.
        """
        staged = []
        now = time.time()
        for value in values:
            url, ok, detail, latency_ms = value[:4]
            context = str(value[4]) if len(value) > 4 else ""
            ttl = self._policy.ttl_for(url, ok, detail)
            if ttl <= 0:
                continue
            identity = canonicalize_stream_url(url)
            contextual_key = self._contextual_key(url, context)
            storage_url = url
            if identity.authorization_fingerprint:
                storage_url = f"{identity.sanitized_url}|auth={identity.authorization_fingerprint}"
            if context:
                storage_url = f"{storage_url}|headers={context}"
            definitive = not ok and ttl == self._policy.invalid_definitive
            staged.append(
                (
                    storage_url,
                    contextual_key,
                    bool(ok),
                    detail,
                    ttl,
                    latency_ms,
                    definitive,
                )
            )
        if not staged:
            return
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            previous_fails: dict[str, int] = {}
            failed_keys = [item[1] for item in staged if not item[2]]
            if DEFAULT_CACHE_BACKOFF and failed_keys:
                for offset in range(0, len(failed_keys), 400):
                    chunk = failed_keys[offset : offset + 400]
                    placeholders = ",".join("?" for _ in chunk)
                    previous_fails.update(
                        (str(row[0]), int(row[1] or 0))
                        for row in conn.execute(
                            "SELECT cache_key, fail_count FROM stream_cache "
                            f"WHERE cache_key IN ({placeholders})",
                            chunk,
                        )
                    )
            prepared = []
            for (
                storage_url,
                cache_key,
                ok,
                detail,
                ttl,
                latency_ms,
                definitive,
            ) in staged:
                fail_count = 0
                if not ok:
                    fail_count = previous_fails.get(cache_key, 0)
                    if definitive:
                        fail_count += 1
                        if DEFAULT_CACHE_BACKOFF:
                            ttl *= _CACHE_BACKOFF_FACTORS[
                                min(fail_count - 1, len(_CACHE_BACKOFF_FACTORS) - 1)
                            ]
                prepared.append(
                    (
                        storage_url,
                        cache_key,
                        int(ok),
                        detail,
                        now,
                        now + ttl,
                        latency_ms,
                        fail_count,
                    )
                )
            for offset in range(0, len(prepared), 400):
                batch = prepared[offset : offset + 400]
                keys = [item[1] for item in batch]
                placeholders = ",".join("?" for _ in keys)
                conn.execute(
                    f"DELETE FROM stream_cache WHERE cache_key IN ({placeholders})",
                    keys,
                )
                conn.executemany(
                    "INSERT OR REPLACE INTO stream_cache "
                    "(url, cache_key, ok, detail, checked_at, expires_at, "
                    "latency_ms, fail_count) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    batch,
                )

    def shorten_valid_hosts(self, hosts: AbstractSet[str], ttl_seconds: int) -> int:
        """Reduz TTL de válidos cacheados em hosts reprovados pela amostra."""
        if not hosts:
            return 0
        deadline = time.time() + max(0, ttl_seconds)
        changed = 0
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            rows = conn.execute(
                "SELECT url, cache_key, expires_at FROM stream_cache WHERE ok=1"
            ).fetchall()
            keys = [
                str(key)
                for url, key, expires_at in rows
                if (urlparse(str(url)).hostname or "") in hosts
                and (expires_at is None or float(expires_at) > deadline)
            ]
            for offset in range(0, len(keys), 400):
                batch = keys[offset : offset + 400]
                placeholders = ",".join("?" for _ in batch)
                cur = conn.execute(
                    f"UPDATE stream_cache SET expires_at = MIN(COALESCE(expires_at, ?), ?) "
                    f"WHERE cache_key IN ({placeholders}) AND ok=1",
                    (deadline, deadline, *batch),
                )
                changed += cur.rowcount
        return changed

    def get_latency(self, url: str) -> float | None:
        """Retorna a latência (ms) em cache para a URL, ou None se ausente."""
        cached = self.get_many([url]).get(url)
        return cached[2] if cached is not None else None

    def purge_expired(self) -> int:
        """Remove entradas expiradas; retorna número de linhas apagadas.

        Entradas inválidas expiradas ficam retidas por
        ``_CACHE_INVALID_RETENTION`` para que o contador de falhas
        consecutivas sobreviva entre retestes; ``get_many`` já as ignora.
        """
        if self._ttl_valid <= 0 and self._ttl_invalid <= 0 and self._ttl_legacy <= 0:
            return 0
        now = time.time()
        cutoff_legacy = now - self._ttl_legacy if self._ttl_legacy > 0 else 0
        invalid_cutoff = (
            now - _CACHE_INVALID_RETENTION if DEFAULT_CACHE_BACKOFF else now
        )
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            cur = conn.execute(
                "DELETE FROM stream_cache "
                "WHERE (expires_at IS NOT NULL AND expires_at < ? "
                "       AND (ok = 1 OR expires_at < ?)) "
                "   OR (expires_at IS NULL AND checked_at < ?)",
                (now, invalid_cutoff, cutoff_legacy),
            )
            return cur.rowcount

    def maintain(
        self, vacuum_pages: int = DEFAULT_CACHE_INCREMENTAL_VACUUM_PAGES
    ) -> dict[str, int]:
        """Expurga expirados e opcionalmente recupera páginas livres fora do hot path."""
        removed = self.purge_expired()
        pages = max(0, int(vacuum_pages)) if removed else 0
        if pages:
            with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
                conn.execute(f"PRAGMA incremental_vacuum({pages})")
        return {"removed": removed, "vacuum_pages": pages}

    def stats(self) -> dict[str, int]:
        """Retorna `{total, valid, invalid}` contando entradas na tabela de cache."""
        if self._ttl_valid <= 0 and self._ttl_invalid <= 0 and self._ttl_legacy <= 0:
            return {"total": 0, "valid": 0, "invalid": 0}
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            total = conn.execute("SELECT COUNT(*) FROM stream_cache").fetchone()[0]
            valid = conn.execute(
                "SELECT COUNT(*) FROM stream_cache WHERE ok = 1"
            ).fetchone()[0]
        return {"total": total, "valid": valid, "invalid": total - valid}


# ──────────────────────────────────────────────── Feature: Host Rate Limiter ──


class HostRateLimiter:
    """Limita concorrência e frequência de requests por hostname."""

    def __init__(
        self,
        max_per_host: int = DEFAULT_HOST_CONCURRENCY,
        delay_ms: int = DEFAULT_HOST_DELAY_MS,
    ) -> None:
        self._max = max(1, max_per_host)
        self._delay = delay_ms / 1000.0
        self._sems: dict[str, threading.Semaphore] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def _semaphore(self, host: str) -> threading.Semaphore:
        with self._lock:
            if host not in self._sems:
                self._sems[host] = threading.Semaphore(self._max)
            return self._sems[host]

    @contextlib.contextmanager
    def borrow(self, url: str) -> Generator[None, None, None]:
        """Context manager que adquire o semáforo do host e aplica o delay mínimo configurado."""
        host = urlparse(url).hostname or url
        sem = self._semaphore(host)
        sem.acquire()
        try:
            if self._delay > 0:
                with self._lock:
                    wait = self._delay - (time.monotonic() - self._last.get(host, 0.0))
                    if wait > 0:
                        time.sleep(wait)
                    self._last[host] = time.monotonic()
            yield
        finally:
            sem.release()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def vault_probation_selected(entry: Entry, day: str) -> bool:
    """O stream em descanso entra na fatia de reteste deste dia?

    A escolha é determinística por dia e URL: o mesmo run reproduz a mesma
    fatia, e dias seguidos sorteiam fatias diferentes.
    """
    known = channel_families.family_for_title(entry.title or "") is not None
    pct = DEFAULT_VAULT_PROBATION_KNOWN_PCT if known else DEFAULT_VAULT_PROBATION_PCT
    if pct <= 0:
        return False
    digest = hashlib.sha256(f"{day}|{entry.url}".encode()).hexdigest()
    return int(digest[:8], 16) % 10_000 < pct * 100


def report_date_str() -> str:
    """Data de relatório do run ativo; fora de um run, o dia corrente."""
    return _REPORT_DATE.get() or today_str()


def current_pipeline_run() -> PipelineRun | None:
    """Retorna a execução ativa, ou ``None`` fora de uma orquestração."""
    return _PIPELINE_RUN.get()


def catalog_mode() -> str:
    """Retorna um modo explícito de catálogo, rejeitando typos perigosos.

    Sem ``IPTV_CATALOG_MODE`` no ambiente, o padrão segue o ponteiro
    ``catalog-active.json``: uma instalação ativada opera em ``active`` sem
    exigir plumbing de env em cron/bot/manual. O env continua vencendo para
    rollback explícito (``IPTV_CATALOG_MODE=off|shadow``).
    """
    raw = os.environ.get("IPTV_CATALOG_MODE", "").strip().lower()
    if not raw:
        pointer = read_json_file(CATALOG_ACTIVE_POINTER, {})
        pointer_mode = (
            str(pointer.get("mode", "")).strip().lower()
            if isinstance(pointer, dict)
            else ""
        )
        return pointer_mode if pointer_mode in _CATALOG_MODES else "shadow"
    mode = {"0": "off", "disabled": "off"}.get(raw, raw)
    if mode not in _CATALOG_MODES:
        raise ValueError("IPTV_CATALOG_MODE deve ser off, shadow, candidate ou active")
    return mode


@contextlib.contextmanager
def catalog_shadow() -> Iterator[CatalogStore | None]:
    """Abre o catálogo em modo sombra sem transformar falha local em falha da playlist.

    ``IPTV_CATALOG_MODE=off`` desativa o caminho para rollback. O modo padrão
    ``shadow`` apenas registra fatos; M3U/XMLTV continuam sendo a saída oficial.
    """
    mode = catalog_mode()
    if mode == "off":
        yield None
        return
    if mode == "active" and not catalog_active_status().get("ready"):
        if os.environ.get("IPTV_CATALOG_MODE", "").strip():
            raise RuntimeError(
                "modo active recusado: promoção do catálogo não está íntegra"
            )
        # Modo herdado do ponteiro: evidência quebrada não pode derrubar o
        # pipeline inteiro; a coleta continua em shadow e o watchdog alerta.
        feedback(
            "catalog: evidência do modo active inválida; operando como shadow",
            level="warn",
        )
    run = current_pipeline_run()
    if run is None:
        yield None
        return
    store: CatalogStore | None = None
    try:
        # Calculado tardiamente para respeitar workspaces de teste/operação que
        # redirecionam ``DATA_DIR`` sem reimportar o módulo.
        store = CatalogStore(DATA_DIR / "catalog.db")
        store.upsert_run(run)
    except Exception as exc:
        if store is not None:
            store.close()
        feedback(
            f"catalog: modo sombra indisponivel ({type(exc).__name__}: {exc})",
            level="warn",
        )
        yield None
        return
    try:
        yield store
    finally:
        store.close()


@contextlib.contextmanager
def pipeline_run(run: PipelineRun | None = None) -> Iterator[PipelineRun]:
    """Agrupa estágios em um ``run_id`` propagado para M3U e relatórios."""
    active = run or PipelineRun.create(
        [
            CONFIG_DIR / "sources.txt",
            CONFIG_DIR / "filters.txt",
            CONFIG_DIR / "profiles.json",
        ]
    )
    requested_run_id = os.environ.get("STREAMWORKS_RUN_ID", "").strip()
    if requested_run_id:
        active = PipelineRun(
            run_id=requested_run_id,
            started_at=active.started_at,
            config_hash=active.config_hash,
        )
    _recover_orphaned_catalog_runs(active.run_id)
    token = _PIPELINE_RUN.set(active)
    date_token = _REPORT_DATE.set(today_str())
    _preserve_previous_run_reports(active.run_id)
    try:
        yield active
    except BaseException:
        _finish_pipeline_run(active, "failed")
        raise
    else:
        _finish_pipeline_run(active, "completed")
    finally:
        _PIPELINE_RUN.reset(token)
        _REPORT_DATE.reset(date_token)


# Relatórios que já levam o run no nome e não colidem entre runs do mesmo dia.
_RUN_SCOPED_REPORT_RE = re.compile(
    r"^(?:run|funnel|quality|full-candidate-audit)-.+\.json$|-vod\.json$"
)
# Onde procurar o dono dos relatórios soltos do dia, do mais ao menos completo.
_REPORT_OWNER_FILES = (
    "run.json",
    "daily.json",
    "validation.json",
    "normalize.json",
    "merge.json",
    "fetch.json",
)


def _preserve_previous_run_reports(current_run_id: str) -> int:
    """Move os relatórios soltos de outro run do dia para ``runs/<run_id>/``.

    O diretório de relatórios é por data: uma full e um daily no mesmo dia
    gravam ``fetch.json``, ``validation.json``, ``ranking.csv``, ``qos.json``
    e o resto por cima um do outro, e o ``run-<id>.json`` só guarda a versão
    compacta de cada estágio (AUD-20). Antes do primeiro estágio de um daily
    ou de uma full, o que é de outro run sai do caminho por rename, sem cópia.
    """
    if os.environ.get("STREAMWORKS_RUN_KIND", "") not in {"daily", "full"}:
        return 0
    day = REPORTS_DIR / today_str()
    if not day.is_dir():
        return 0
    owner = ""
    for name in _REPORT_OWNER_FILES:
        data = read_json_file(day / name, {})
        if isinstance(data, dict) and data.get("run_id"):
            owner = str(data["run_id"])
            break
    if not owner or owner == current_run_id:
        return 0
    safe_owner = re.sub(r"[^A-Za-z0-9._-]", "_", owner)
    destination = day / "runs" / safe_owner
    destination.mkdir(parents=True, exist_ok=True)
    moved = 0
    for path in sorted(day.iterdir()):
        if not path.is_file() or _RUN_SCOPED_REPORT_RE.search(path.name):
            continue
        path.replace(destination / path.name)
        moved += 1
    if moved:
        feedback(
            f"relatórios: {moved} arquivo(s) do run {owner[:8]} preservados em "
            f"{destination.relative_to(REPORTS_DIR)}"
        )
    return moved


def _recover_orphaned_catalog_runs(current_run_id: str) -> None:
    """Fecha runs abandonados por SIGTERM, OOM ou reboot anterior.

    O wrapper mantém lock exclusivo, então ao entrar aqui não pode existir
    outra orquestração legítima. Atualizar antes de registrar o run atual evita
    que interrupções assíncronas permaneçam eternamente como ``running``.
    """
    if catalog_mode() == "off":
        return
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return
    try:
        with CatalogStore(path) as catalog:
            finished_at = now_iso()
            catalog.connection.execute(
                "UPDATE pipeline_runs SET status='failed',finished_at=? "
                "WHERE status='running' AND run_id<>?",
                (finished_at, current_run_id),
            )
    except Exception as exc:
        feedback(f"catalog: não foi possível fechar runs órfãos ({exc})", level="warn")


def _finish_pipeline_run(run: PipelineRun, status: str) -> None:
    """Fecha de forma coerente o catálogo e o manifesto lateral da execução."""
    finished_at = now_iso()
    _finish_catalog_run(run, status, finished_at=finished_at)
    _finish_run_report(run, status, finished_at=finished_at)


def _finish_catalog_run(
    run: PipelineRun, status: str, *, finished_at: str | None = None
) -> None:
    """Fecha o histórico de execução; falha no catálogo não altera o pipeline."""
    if catalog_mode() == "off":
        return
    try:
        with CatalogStore(DATA_DIR / "catalog.db") as catalog:
            catalog.upsert_run(
                run,
                status=status,
                finished_at=finished_at or now_iso(),
            )
    except Exception as exc:
        feedback(f"catalog: nao foi possivel finalizar run ({exc})", level="warn")


def _operational_run_metadata(run: PipelineRun | None = None) -> dict[str, str]:
    """Dimensões estáveis usadas para auditoria e comparação entre coortes."""
    active = run or current_pipeline_run()
    image_digest = os.environ.get("STREAMWORKS_IMAGE_DIGEST", "").strip()
    if not image_digest:
        try:
            image_digest = (ROOT / ".image-digest").read_text(encoding="utf-8").strip()
        except OSError:
            image_digest = "unknown"
    values = {
        "run_kind": os.environ.get(
            "STREAMWORKS_RUN_KIND", os.environ.get("IPTV_RUN_TYPE", "partial")
        ).strip(),
        "preset": os.environ.get("STREAMWORKS_RUN_PRESET", "unknown").strip(),
        "slot": os.environ.get("STREAMWORKS_RUN_SLOT", "manual").strip(),
        "config_hash": active.config_hash if active is not None else "unknown",
        "image_digest": image_digest or "unknown",
        "egress_id": os.environ.get("STREAMWORKS_EGRESS_ID", "unknown").strip()
        or "unknown",
    }
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    values["cohort_key"] = hashlib.sha256(encoded).hexdigest()[:20]
    values["attempt"] = os.environ.get("STREAMWORKS_RUN_ATTEMPT", "0")
    return values


def attach_run_metadata(
    report: dict[str, Any], *, status: str = "completed"
) -> dict[str, Any]:
    """Acrescenta metadados de execução sem alterar chamadas de estágio isolado."""
    run = current_pipeline_run()
    if run is not None:
        report.update(run_metadata(run, status=status))
        report.update(_operational_run_metadata(run))
    return report


def record_run_stage(stage: str, report: dict[str, Any]) -> None:
    """Anexa resultado de estágio ao manifesto local de uma execução isolada."""
    run = current_pipeline_run()
    if run is None:
        return
    path = _run_report_path(run)
    existing = read_json_file(path, {})
    stages = existing.get("stages", {}) if isinstance(existing, dict) else {}
    if not isinstance(stages, dict):
        stages = {}
    # D1: o manifesto é reescrito a cada estágio; embutir as listas por stream
    # o levava a 60 MB e tornava a regravação quadrática. O conteúdo integral
    # continua no relatório do próprio estágio.
    stages[stage] = compact_daily_report(report, key=stage)
    atomic_write_json(
        path,
        {
            **(existing if isinstance(existing, dict) else {}),
            **run_metadata(run, status="running"),
            **_operational_run_metadata(run),
            "run_type": os.environ.get("IPTV_RUN_TYPE", "partial"),
            "stages": stages,
        },
    )


def _run_report_path(run: PipelineRun) -> Path:
    """Reutiliza o manifesto existente mesmo quando uma execução cruza a meia-noite."""
    name = f"run-{run.run_id}.json"
    existing = sorted(REPORTS_DIR.glob(f"*/{name}"))
    return existing[-1] if existing else REPORTS_DIR / today_str() / name


def record_run_timing(stage: str, timing: dict[str, Any]) -> None:
    """Checkpoint pequeno de timing, inclusive quando um estágio falha."""
    run = current_pipeline_run()
    if run is None:
        return
    path = _run_report_path(run)
    existing = read_json_file(path, {})
    if not isinstance(existing, dict):
        existing = {}
    timings = existing.get("stage_timings", {})
    if not isinstance(timings, dict):
        timings = {}
    timings[stage] = timing
    atomic_write_json(path, {**existing, "stage_timings": timings})


def _finish_run_report(
    run: PipelineRun, status: str, *, finished_at: str | None = None
) -> None:
    """Finaliza o manifesto lateral sem criar um arquivo para runs sem estágios."""
    path = _run_report_path(run)
    existing = read_json_file(path, {})
    if not isinstance(existing, dict) or not existing:
        return
    stages = existing.get("stages", {})
    if not isinstance(stages, dict):
        stages = {}
    atomic_write_json(
        path,
        {
            **existing,
            **run_metadata(
                run,
                status=status,
                finished_at=finished_at or now_iso(),
            ),
            **_operational_run_metadata(run),
            "run_type": existing.get(
                "run_type", os.environ.get("IPTV_RUN_TYPE", "partial")
            ),
            "stages": stages,
        },
    )


def operation_phase(name: str) -> contextlib.AbstractContextManager[None]:
    """Subfase sanitizada; execução isolada sem run continua sem efeitos."""
    run = current_pipeline_run()
    return (
        observe_phase(DATA_DIR, run.run_id, name)
        if run is not None
        else contextlib.nullcontext()
    )


def observed_operation(
    name: str,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Instrumenta operação inteira, incluindo períodos sem contadores."""

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            with operation_phase(name):
                return func(*args, **kwargs)

        return wrapped

    return decorate


def _validation_input_identity(path: Path, entries: list[Entry]) -> dict[str, str]:
    """Identidade opaca da entrada e população selecionada, sem exportar streams."""
    try:
        with operation_phase("validate.fingerprint"):
            with path.open("rb") as stream:
                input_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
            cohort = hashlib.sha256()
            for index, entry in enumerate(entries, 1):
                payload = json.dumps(
                    [
                        entry.url,
                        entry.title,
                        entry.attrs,
                        entry.extra,
                        entry.source,
                        entry.source_group,
                    ],
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
                cohort.update(len(payload).to_bytes(8, "big"))
                cohort.update(payload)
                if index == 1 or index % 1000 == 0:
                    advance_run_progress(index, len(entries))
            advance_run_progress(len(entries), len(entries))
            return {"input_sha256": input_sha256, "cohort_sha256": cohort.hexdigest()}
    except OSError:
        # Ausência de telemetria impede comparação, nunca a validação de streams.
        feedback("validate: fingerprint indisponivel (erro de leitura)", level="warn")
        return {}


@observed_operation("validate.preflight.batch")
def _observed_http_preflight_batch(**kwargs: Any) -> Any:
    """Lote inteiro, incluindo fila/retries; nunca criar uma fase por URL."""
    total = len(kwargs["urls"])
    advance_run_progress(0, total)
    result = run_http_validation_batch(**kwargs)
    advance_run_progress(len(result[0]), total)
    return result


def pipeline_stage(func: Callable[..., Any]) -> Callable[..., Any]:
    """Garante run_id também para comandos de estágio executados isoladamente."""

    @functools.wraps(func)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if current_pipeline_run() is not None:
            return func(*args, **kwargs)
        with pipeline_run():
            return func(*args, **kwargs)

    return wrapped


@contextlib.contextmanager
def daily_workspace(run: PipelineRun) -> Iterator[tuple[Path, Path]]:
    """Desvia ``current/`` para staging durante um daily e o restaura ao sair."""
    global CURRENT_DIR, PROFILE_CURRENT_DIR, FUNCTIONAL_GRACE_PATH
    legacy_current = CURRENT_DIR
    # Uma nova tentativa nunca reutiliza intermediários parcialmente gravados.
    # O staging abandonado fica preservado para diagnóstico/retenção.
    stage_root = legacy_current.parent / ".staging" / f"{run.run_id}-{uuid.uuid4().hex}"
    stage_current = stage_root / "current"
    stage_root.parent.mkdir(parents=True, exist_ok=True)
    if legacy_current.exists():
        shutil.copytree(legacy_current, stage_current)
    else:
        stage_current.mkdir(parents=True)
    old_current, old_profiles = CURRENT_DIR, PROFILE_CURRENT_DIR
    CURRENT_DIR = stage_current
    PROFILE_CURRENT_DIR = stage_current / "profiles"
    old_grace = FUNCTIONAL_GRACE_PATH
    FUNCTIONAL_GRACE_PATH = stage_root / "functional_grace.json"
    if old_grace.exists():
        shutil.copy2(old_grace, FUNCTIONAL_GRACE_PATH)
    try:
        yield stage_current, legacy_current
        if FUNCTIONAL_GRACE_PATH.exists():
            _atomic_copy_file(FUNCTIONAL_GRACE_PATH, old_grace)
    finally:
        CURRENT_DIR, PROFILE_CURRENT_DIR = old_current, old_profiles
        FUNCTIONAL_GRACE_PATH = old_grace
        shutil.rmtree(stage_root, ignore_errors=True)


def _atomic_copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        shutil.copy2(source, tmp)
        with tmp.open("rb") as handle:
            os.fsync(handle.fileno())
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def sync_legacy_current(
    snapshot_source: Path, legacy_current: Path, *, include_vod: bool = True
) -> None:
    """Atualiza arquivos legados após publicar snapshot; cada arquivo é atômico.

    Com o daily só linear (``include_vod=False``), o inventário VOD de
    ``current/`` fica intacto e o ``vod-merged.m3u`` do merge do dia vai para
    lá, como entrada do job semanal de VOD.
    """
    names = [
        "master.m3u",
        "normalized.m3u",
        "functional.m3u",
        "qos_best.m3u",
        "at_risk.m3u",
        "live.m3u",
    ]
    names.append("vod-normalized.m3u" if include_vod else VOD_MERGED_NAME)
    for name in names:
        source = snapshot_source / name
        if source.is_file():
            _atomic_copy_file(source, legacy_current / name)
    profiles = snapshot_source / "profiles"
    if profiles.is_dir():
        tmp_profiles = legacy_current / f".profiles.{uuid.uuid4().hex}.tmp"
        shutil.copytree(profiles, tmp_profiles)
        target_profiles = legacy_current / "profiles"
        if target_profiles.exists():
            shutil.rmtree(target_profiles)
        tmp_profiles.replace(target_profiles)


def ensure_parent(path: Path) -> None:
    """Cria o diretório pai de *path* se não existir."""
    path.parent.mkdir(parents=True, exist_ok=True)


def slugify(text: str) -> str:
    """Converte texto em slug path-safe `[a-zA-Z0-9-]`."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return slug or "item"


def _detect_text_encoding(path: Path, sample_bytes: int = 131_072) -> str:
    with path.open("rb") as fh:
        sample = fh.read(sample_bytes)
    for enc in ("utf-8-sig", "utf-8"):
        try:
            codecs.getincrementaldecoder(enc)().decode(sample, final=False)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


def iter_text_lines(path: Path) -> Generator[str, None, None]:
    """Itera linhas de texto detectando encoding sem carregar o arquivo inteiro."""
    if not path.exists():
        return
    encoding = _detect_text_encoding(path)
    with path.open("r", encoding=encoding, errors="replace") as fh:
        for line in fh:
            yield line.rstrip("\n")


def read_lines(path: Path) -> list[str]:
    """Lê arquivo detectando encoding (utf-8-sig → utf-8 → latin-1 → replace)."""
    if not path.exists():
        return []
    return list(iter_text_lines(path))


def read_json_file(path: Path, default: Any) -> Any:
    """Lê JSON de *path*; retorna *default* se ausente ou inválido."""
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def load_filters() -> list[re.Pattern[str]]:
    filters_file = CONFIG_DIR / "filters.txt"
    patterns: list[re.Pattern[str]] = []
    for line in read_lines(filters_file):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        try:
            patterns.append(re.compile(raw, re.I))
        except re.error as exc:
            feedback(
                f"load_filters: regex invalido em filters.txt (tratado como literal): "
                f"{raw!r} — {exc}",
                level="warn",
            )
            patterns.append(re.compile(re.escape(raw), re.I))
    if not patterns:
        patterns = [
            re.compile(r"token=\*\*\*", re.I),
            re.compile(r"example\.com", re.I),
        ]
    return patterns


def load_allowlist() -> list[str]:
    allowlist_file = CONFIG_DIR / "source_allowlist.txt"
    hosts: list[str] = []
    for line in read_lines(allowlist_file):
        raw = line.strip().lower()
        if raw and not raw.startswith("#"):
            hosts.append(raw)
    return hosts


# Bloqueio automático tirado de runs de canais: o VOD do mesmo host pode estar
# vivo (archive.org tinha 18 canais e 2.652 títulos), então ele não vale no
# normalize do VOD (AUD-08).
BLOCKED_SCOPE_LIVE = "escopo canais"


def load_blocked_hosts(scope: str | None = None) -> set[str]:
    """Hosts bloqueados; ``scope="vod"`` ignora os bloqueios só de canais."""
    blocked_file = CONFIG_DIR / "blocked_hosts.txt"
    blocked: set[str] = set()
    for line in read_lines(blocked_file):
        raw, _, comment = line.partition("#")
        raw = raw.strip().lower().strip(".")
        if not raw:
            continue
        if scope == "vod" and BLOCKED_SCOPE_LIVE in comment:
            continue
        blocked.add(raw)
    return blocked


def _vod_run_ids() -> list[str]:
    """Runs VOD, pelos relatórios em ``data/vod-reports/<dia>/run-<id>.json``.

    O ``catalog.db`` não guarda o tipo do run, e um run VOD valida milhões de
    URLs: sem separá-lo, o pico de um host no VOD fazia o run de canais
    parecer colapso (AUD-08).
    """
    return sorted(
        path.stem.removeprefix("run-")
        for path in (DATA_DIR / "vod-reports").glob("*/run-*.json")
    )


def is_host_blocked(host: str, blocked_hosts: set[str]) -> bool:
    """Host exato ou subdomínio de um host bloqueado.

    Percorre os sufixos do host rótulo a rótulo em vez de varrer a lista:
    com milhares de hosts bloqueados e ~1M entradas, o ``any(endswith)``
    custava minutos no normalize.
    """
    labels = host.split(".")
    return any(".".join(labels[i:]) in blocked_hosts for i in range(len(labels)))


def load_epg_specs() -> list[SourceSpec]:
    """Carrega EPGs de ``config/epgs.txt`` e, se existir, ``config/epgs.local.txt``.

    O arquivo ``.local.txt`` é gitignored (``config/*.local.txt``) e existe para
    guias credenciados (ex.: ``xmltv.php?username=...&password=...`` de painéis
    Xtream) que não podem ir ao repositório. Entradas duplicadas por URL são
    descartadas — o arquivo rastreado tem precedência.
    """
    specs = load_specs(CONFIG_DIR / "epgs.txt")
    local_path = CONFIG_DIR / "epgs.local.txt"
    if local_path.is_file():
        seen = {spec.url for spec in specs}
        for spec in load_specs(local_path):
            if spec.url and spec.url not in seen:
                seen.add(spec.url)
                specs.append(spec)
    # Guias vindos do ambiente, para o segredo ficar só no ``.env`` do host
    # (``deploy/docker/.env`` nos contêineres, ``EnvironmentFile=`` no systemd).
    # ``STREAMWORKS_EPG_URLS``: URLs http(s) separadas por espaço, numa linha
    # só, porque ``EnvironmentFile=`` não aceita valor de várias linhas. Ex.:
    #   STREAMWORKS_EPG_URLS='https://h/a.xml https://h/b.xml'
    # O grupo ``env`` deixa esses guias fora de perfis com ``epg_groups``, e
    # ``load_epg_urls(publishable=True)`` tira do cabeçalho da playlist os que
    # têm credencial. O aviso de entrada inválida não traz a URL pelo mesmo
    # motivo.
    env_urls = os.environ.get("STREAMWORKS_EPG_URLS", "").split()
    if env_urls:
        seen = {spec.url for spec in specs}
        for idx, url in enumerate(env_urls, 1):
            if reason := _validate_epg_url(url):
                feedback(
                    f"STREAMWORKS_EPG_URLS: entrada {idx} ignorada ({reason})",
                    level="warn",
                )
                continue
            if url in seen:
                continue
            seen.add(url)
            specs.append(SourceSpec(name=f"env-epg-{idx:02d}", url=url, group="env"))
    return specs


def _validate_epg_url(url: str) -> str | None:
    """Retorna None se URL for válida, ou string com motivo se inválida."""
    if not url:
        return "URL vazia"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return f"esquema invalido: {parsed.scheme!r} (esperado http ou https)"
    if not parsed.netloc:
        return "hostname ausente"
    if " " in url or "\t" in url:
        return "URL contem espacos"
    return None


def _epg_url_has_credential(url: str) -> bool:
    """Diz se a URL do guia carrega usuário, senha ou token."""
    parsed = urlparse(url)
    if parsed.username is not None or parsed.password is not None:
        return True
    return any(
        _TOKEN_QUERY_KEY.search(key)
        for key, _value in parse_qsl(parsed.query, keep_blank_values=True)
    )


def load_epg_urls(
    groups: Iterable[str] | None = None, *, publishable: bool = False
) -> list[str]:
    """Retorna EPGs válidos, opcionalmente limitados a grupos exatos.

    ``publishable=True`` deixa de fora os guias com credencial na URL
    (``xmltv.php?username=...&password=...`` de painel Xtream, por exemplo).
    É o que o cabeçalho da playlist usa: a playlist sai da máquina, e quem a
    recebesse levaria junto a conta do guia. O ``/api/guide`` e a validação
    continuam lendo todos, porque baixam o guia no servidor.
    """
    selected = (
        {str(group).strip().lower() for group in groups if str(group).strip()}
        if groups is not None
        else None
    )
    urls: list[str] = []
    seen: set[str] = set()
    for spec in load_epg_specs():
        if selected is not None and spec.group.strip().lower() not in selected:
            continue
        url = spec.url
        if not url or url in seen:
            continue
        if publishable and _epg_url_has_credential(url):
            continue
        reason = _validate_epg_url(url)
        if reason:
            feedback(
                f"load_epg_urls: EPG ignorado ({reason}): {url!r}",
                level="warn",
            )
            continue
        seen.add(url)
        urls.append(url)
    return urls


def host_allowed(host: str, allowlist: list[str] | None = None) -> bool:
    host = host.lower().strip(".")
    allowlist = allowlist if allowlist is not None else load_allowlist()
    if not allowlist:
        return True
    return any(host == allowed or host.endswith(f".{allowed}") for allowed in allowlist)


@dataclass(frozen=True)
class SourceSpec:
    name: str
    url: str
    group: str = "ungrouped"
    notes: str = ""
    mode: str = "fetch"
    mirror: str = ""  # F4: URL alternativa para SPOF (ex.: raw.githubusercontent)
    discovered: bool = False


@dataclass(slots=True)
class Entry:
    # ``slots`` corta ~30% da memória por entrada; o merge chega a milhões.
    source: str
    source_url: str
    source_group: str
    source_notes: str
    url: str
    title: str
    attrs: dict[str, str] = field(default_factory=dict)
    extra: list[str] = field(default_factory=list)
    raw_extinf: str = ""
    title_rendered: bool = False
    catalog_extinf: str = ""


def parse_source_line(line: str) -> SourceSpec | None:
    raw = line.strip()
    if not raw or raw.startswith("#"):
        return None
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) < 2 or not parts[1]:
        return None
    name = parts[0] or slugify(parts[1])
    url = parts[1]
    group = parts[2] if len(parts) > 2 and parts[2] else "ungrouped"
    notes = parts[3] if len(parts) > 3 else ""
    mode = parts[4] if len(parts) > 4 and parts[4] else "fetch"
    mirror = parts[5] if len(parts) > 5 and parts[5] else ""
    return SourceSpec(
        name=name, url=url, group=group, notes=notes, mode=mode, mirror=mirror
    )


# AUD-43: o operador arquiva uma fonte comentando a linha com uma etiqueta de
# decisão, ``# [motivo AAAA-MM-DD] <linha original>``. A etiqueta separa a
# decisão humana da quarentena automática: o revive não a toca e só
# ``vault unretire`` (decisão manual) devolve a linha, já sem a etiqueta.
OPERATOR_ARCHIVE_TAG_RE = re.compile(r"^\[[^\]]+\]\s*")


def load_specs(path: Path) -> list[SourceSpec]:
    specs: list[SourceSpec] = []
    for line in read_lines(path):
        spec = parse_source_line(line)
        if spec is None:
            continue
        # ``parse_source_line`` segue genérico; quem carrega fontes recusa a
        # linha ativa com etiqueta. Em 2026-12-11 o revive tirou só o ``#`` e a
        # fonte voltou ao fetch com nome ``[br-only 2026-12-10] <nome>``.
        if spec.name.startswith("["):
            feedback(
                f"fonte ignorada em {path.name}: '{spec.name}' começa com "
                "etiqueta de arquivamento sem '#'; comente a linha ou reative "
                "com 'vault unretire'",
                level="warn",
            )
            continue
        specs.append(spec)
    return specs


def suggest_quarantine(
    date: str | None = None,
    min_success_pct: float = 5.0,
    min_total: int = 20,
    volume_success_pct: float = 15.0,
    volume_min_invalid: int = 1000,
    untested_min_total: int = 5000,
    *,
    vod: bool = False,
    vod_min_total: int = 8,
    vod_min_success_pct: float = 10.0,
) -> list[dict[str, object]]:
    """Le ranking.csv do dia e sugere fontes ativas com taxa de sucesso muito baixa.

    `min_total` evita marcar fontes com poucas URLs testadas (amostra pequena
    demais para julgar a saude real do host). Alem do limiar de taxa
    (`reason: low_rate`), fontes grandes que despejam mais de
    `volume_min_invalid` streams invalidas com taxa abaixo de
    `volume_success_pct` entram como `reason: high_volume`. Uma fonte com pelo
    menos `untested_min_total` entradas e nenhuma URL testada entra como
    `reason: untested_volume`: sem essa regra, o circuit breaker podia torná-la
    invisível indefinidamente. A automação semanal deixa apenas `high_volume`
    para decisão humana.
    """
    today = date or today_str()
    if vod:
        return vod_sources.suggestions(today, vod_min_total, vod_min_success_pct)
    ranking_path = REPORTS_DIR / today / "ranking.csv"
    if not ranking_path.exists():
        raise FileNotFoundError(
            f"ranking.csv nao encontrado para {today}: {ranking_path}"
        )

    low_health: dict[str, dict[str, object]] = {}
    with ranking_path.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            try:
                total = int(row.get("total", 0) or 0)
                tested = int(row.get("tested", total) or 0)
                not_tested = int(row.get("not_tested", max(0, total - tested)) or 0)
                # Com o contrato novo, quarentena só usa observações frescas.
                # Cache é útil para publicação, mas não é evidência para retirar
                # uma fonte da malha. CSV legado mantém o comportamento anterior.
                has_fresh_metrics = bool(row.get("fresh_tested", "")) or (
                    "fresh_success_rate" in row
                )
                if has_fresh_metrics:
                    # Streams descansando no cofre falharam em runs seguidos:
                    # são evidência fresca de terra, não ausência de sinal. Sem
                    # somá-los, a taxa de uma fonte ruim subiria justamente
                    # porque o cofre parou de testá-la.
                    vault_skipped = int(row.get("vault_skipped", 0) or 0)
                    tested = int(row.get("fresh_tested", 0) or 0) + vault_skipped
                    valid = int(row.get("fresh_valid", 0) or 0)
                    fresh_rate = row.get("fresh_success_rate")
                    success_rate = (
                        float(fresh_rate)
                        if fresh_rate not in (None, "") and not vault_skipped
                        else (valid / tested * 100 if tested else 0.0)
                    )
                else:
                    valid = int(row.get("valid", 0) or 0)
                    success_rate = float(row.get("success_rate", 0) or 0)
            except ValueError:
                continue
            if (
                total >= untested_min_total
                and tested == 0
                and not_tested >= total
                and valid == 0
            ):
                reason = "untested_volume"
            elif tested >= min_total and success_rate < min_success_pct:
                reason = "low_rate"
            elif (
                tested - valid >= volume_min_invalid
                and success_rate < volume_success_pct
            ):
                reason = "high_volume"
            else:
                continue
            source = str(row.get("source") or "")
            if not source:
                continue
            low_health[slugify(source)] = {
                "source": source,
                "total": total,
                "tested": tested,
                "not_tested": not_tested,
                "valid": valid,
                "success_rate": success_rate,
                "reason": reason,
            }

    return _attach_source_lines(low_health)


def _attach_source_lines(
    by_slug: dict[str, dict[str, object]],
) -> list[dict[str, object]]:
    """Casa candidatos (chaveados pelo slug da fonte) com as linhas ativas de
    config/sources.txt, anexando ``line`` e ``config_name`` — o que
    ``apply_quarantine`` precisa para comentar a fonte certa."""
    if not by_slug:
        return []
    sources_path = CONFIG_DIR / "sources.txt"
    lines = (
        sources_path.read_text(encoding="utf-8").splitlines()
        if sources_path.exists()
        else []
    )
    suggestions: list[dict[str, object]] = []
    for line in lines:
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 2 or not parts[1]:
            continue
        name = parts[0] or slugify(parts[1])
        info = by_slug.get(slugify(name))
        if info is None:
            continue
        suggestions.append({**info, "line": line, "config_name": name})
    return suggestions


VAULT_SOURCE_NAME = "streamworks-vault"


def _is_tokenized_stream(url: str) -> bool:
    """URL que só funciona enquanto a fonte reemite o link (token, assinatura).

    Guardá-la no cofre sem a fonte seria guardar uma pepita que apodrece: o
    token expira e ninguém mais entrega o link novo.
    """
    try:
        query = urlsplit(url).query
    except ValueError:
        return True
    return any(
        _TOKEN_QUERY_KEY.search(key)
        for key, _value in parse_qsl(query, keep_blank_values=True)
    )


def rescue_sources_to_vault(
    sources: Iterable[str], *, dry_run: bool = False, date: str | None = None
) -> dict[str, dict[str, int]]:
    """Copia para o cofre (``vault.m3u``) os streams funcionais das *sources*.

    Lê a playlist publicada, não o raw: só pepitas já validadas entram. URLs
    tokenizadas são contadas e deixadas de fora (ver ``_is_tokenized_stream``).
    Retorna ``{slug: {"rescued", "already", "tokenized"}}``; ``rescued`` inclui as
    que já estavam no cofre. Com ``dry_run`` nada é gravado.
    """
    report = {
        slugify(name): {"rescued": 0, "already": 0, "tokenized": 0}
        for name in sources
        if name
    }
    functional = CURRENT_DIR / "functional.m3u"
    if not report or not functional.is_file():
        return report
    vault_path = stream_vault_playlist_path()
    kept: dict[str, Entry] = {}
    if vault_path.is_file():
        for entry in iter_playlist_file(vault_path):
            kept[canonicalize_stream_url(entry.url).cache_key] = entry
    added = 0
    today = date or today_str()
    for entry in iter_playlist_file(functional):
        origin = entry.attrs.get("iptv-source") or entry.source
        stats = report.get(slugify(origin))
        if stats is None:
            continue
        if _is_tokenized_stream(entry.url):
            stats["tokenized"] += 1
            continue
        stats["rescued"] += 1
        key = canonicalize_stream_url(entry.url).cache_key
        if key in kept:
            stats["already"] += 1
            continue
        attrs = dict(entry.attrs)
        attrs["iptv-source"] = VAULT_SOURCE_NAME
        attrs["iptv-vault-origin"] = origin
        attrs["iptv-vault-added"] = today
        kept[key] = replace(
            entry,
            source=VAULT_SOURCE_NAME,
            source_group="vault",
            attrs=attrs,
            raw_extinf="",
            catalog_extinf="",
            title_rendered=True,
        )
        added += 1
    if added and not dry_run:
        vault_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = vault_path.with_name(f".{vault_path.name}.tmp")
        write_playlist(
            temporary,
            kept.values(),
            "StreamWorks Vault",
            "Streams resgatados de fontes aposentadas",
        )
        os.replace(temporary, vault_path)
    return report


def release_sources_from_vault(sources: Iterable[str]) -> int:
    """Remove do ``vault.m3u`` os streams resgatados das *sources* reativadas.

    A fonte volta a entregá-los pelo fetch; manter a cópia no cofre só
    duplicaria a origem. Retorna quantos streams saíram.
    """
    slugs = {slugify(name) for name in sources if name}
    vault_path = stream_vault_playlist_path()
    if not slugs or not vault_path.is_file():
        return 0
    kept: list[Entry] = []
    released = 0
    for entry in iter_playlist_file(vault_path):
        if slugify(entry.attrs.get("iptv-vault-origin", "")) in slugs:
            released += 1
            continue
        kept.append(entry)
    if released:
        temporary = vault_path.with_name(f".{vault_path.name}.tmp")
        write_playlist(
            temporary,
            kept,
            "StreamWorks Vault",
            "Streams resgatados de fontes aposentadas",
        )
        os.replace(temporary, vault_path)
    return released


def stream_vault_report() -> dict[str, object]:
    """Resumo do cofre para CLI, bot e ``stats.json``: estados e jazida própria."""
    report: dict[str, object] = {"enabled": DEFAULT_STREAM_VAULT}
    path = stream_vault_path()
    if path.is_file():
        with StreamVault(path) as vault:
            report["states"] = dict(sorted(vault.stats().items()))
    else:
        report["states"] = {}
    origins: collections.Counter[str] = collections.Counter()
    vault_playlist = stream_vault_playlist_path()
    if vault_playlist.is_file():
        for entry in iter_playlist_file(vault_playlist):
            origins[entry.attrs.get("iptv-vault-origin") or "?"] += 1
    report["rescued_streams"] = sum(origins.values())
    report["rescued_by_source"] = dict(origins.most_common())
    return report


def stream_vault_wake(
    *, host: str = "", source: str = "", everything: bool = False
) -> int:
    """Antecipa o reteste de rejeitos de um host, de uma fonte ou de todos.

    O cofre só guarda HMAC; o catálogo liga host e fonte às chaves.
    """
    if not (host or source or everything):
        raise ValueError("informe host, fonte ou todos")
    with StreamVault(stream_vault_path()) as vault:
        if everything:
            return vault.wake()
        catalog_path = DATA_DIR / "catalog.db"
        if not catalog_path.exists():
            return 0
        with CatalogStore(catalog_path) as catalog:
            if host:
                rows = catalog.connection.execute(
                    "SELECT cache_key FROM streams WHERE host=?",
                    (host.strip().casefold(),),
                ).fetchall()
            else:
                rows = catalog.connection.execute(
                    """SELECT DISTINCT s.cache_key
                         FROM sources src
                         JOIN stream_origins o ON o.source_id=src.source_id
                         JOIN stream_variants v ON v.variant_id=o.variant_id
                         JOIN streams s ON s.stream_id=v.stream_id
                        WHERE src.name=?""",
                    (source.strip(),),
                ).fetchall()
        return vault.wake(str(row[0]) for row in rows)


def stream_vault_seed(runs: int = 14, *, force: bool = False) -> dict[str, object]:
    """Reconstrói o cofre a partir do histórico fresco do ``catalog.db``.

    Reproduz os últimos *runs* runs com validação em ordem cronológica, como se
    o cofre já existisse: falhas de quem estaria descansando não contam, oks
    sempre contam. Sem isso um cofre perdido leva três runs para voltar a
    economizar. Recusa sobrescrever estado existente sem ``force``.
    """
    path = stream_vault_path()
    if path.exists() and not force:
        raise FileExistsError(f"{path} já existe; use force para recriar")
    catalog_path = DATA_DIR / "catalog.db"
    if not catalog_path.exists():
        raise FileNotFoundError(catalog_path)
    for suffix in ("", "-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    placeholder = Entry("", "", "", "", "", "")
    replayed: list[dict[str, object]] = []
    with CatalogStore(catalog_path) as catalog:
        window = catalog.connection.execute(
            """SELECT run_id, started_at FROM pipeline_runs p
                WHERE status='completed'
                  AND EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=p.run_id)
                ORDER BY started_at DESC LIMIT ?""",
            (max(1, runs),),
        ).fetchall()[::-1]
        with StreamVault(path, VaultPolicy.from_env()) as vault:
            for run_id, started_at in window:
                observations: dict[str, tuple[bool, str]] = {}
                for key, status, detail in catalog.connection.execute(
                    """SELECT s.cache_key, v.status, v.detail_sanitized
                         FROM validation_results v
                         JOIN stream_variants sv ON sv.variant_id=v.variant_id
                         JOIN streams s ON s.stream_id=sv.stream_id
                        WHERE v.run_id=? AND v.cache_hit=0
                          AND v.status IN ('ok','failed')""",
                    (run_id,),
                ):
                    ok = status == "ok"
                    if observations.get(str(key), (False, ""))[0]:
                        continue
                    observations[str(key)] = (
                        ok,
                        "functional"
                        if ok
                        else classify_validation_outcome(
                            placeholder, False, str(detail or "")
                        ),
                    )
                moment = datetime.fromisoformat(str(started_at)).timestamp()
                resting = vault.resting(observations, now=moment)
                transitions = vault.record(
                    (
                        (key, ok, failure_class)
                        for key, (ok, failure_class) in observations.items()
                        if ok or key not in resting
                    ),
                    now=moment,
                )
                replayed.append(
                    {
                        "run_id": str(run_id),
                        "observations": len(observations),
                        "transitions": dict(sorted(transitions.items())),
                    }
                )
            states = dict(sorted(vault.stats().items()))
    return {"runs": replayed, "states": states}


def suggest_dead_fetch(
    min_days: int = iptv_fetch_health.MIN_DAYS,
) -> list[dict[str, object]]:
    """AUD-51: fontes ativas do ``sources.txt`` com fetch morto há dias.

    Só fontes configuradas: as descobertas saem pelo backoff e pela
    redescoberta. Nome de arquivo com versão (``…_v17.m3u``) ganha a dica de
    conferir a versão seguinte antes de arquivar.
    """
    dead = iptv_fetch_health.dead(load_fetch_failures(), min_days)
    if not dead:
        return []
    suggestions: list[dict[str, object]] = []
    sources_path = CONFIG_DIR / "sources.txt"
    for line in sources_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split("|")
        row = dead.get(fields[0].strip())
        if row is None or len(fields) < 2:
            continue
        suggestions.append(
            {
                "source": fields[0].strip(),
                "line": line,
                "reason": row["reason"],
                "days": row["days"],
                "versioned": iptv_fetch_health.versioned_name(fields[1]),
            }
        )
    return suggestions


def apply_dead_fetch_archive(
    suggestions: list[dict[str, object]], date: str | None = None
) -> int:
    """Comenta as fontes de *suggestions* com a etiqueta de operador.

    A etiqueta ``# [fetch <motivo> <data>]`` é a da AUD-43: o revive
    automático não desfaz, e a volta é só por ``vault unretire``.
    """
    if not suggestions:
        return 0
    today = date or today_str()
    reasons = {str(item["line"]): str(item["reason"]) for item in suggestions}
    sources_path = CONFIG_DIR / "sources.txt"
    lines = sources_path.read_text(encoding="utf-8").splitlines()
    archived = 0
    for index, line in enumerate(lines):
        reason = reasons.get(line)
        if reason is None:
            continue
        lines[index] = f"# [fetch {reason} {today}] {line}"
        archived += 1
    if archived:
        sources_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return archived


def apply_quarantine(
    suggestions: list[dict[str, object]],
    date: str | None = None,
    *,
    protect_tokenized: bool = False,
) -> int:
    """Comenta em config/sources.txt as fontes de *suggestions*; retorna quantas foram comentadas.

    Antes de comentar, os streams funcionais da fonte vão para o cofre: a
    jazida sai do fetch, as pepitas continuam na vitrine. Com
    ``protect_tokenized`` (automação), uma fonte que ainda entrega streams
    tokenizados válidos fica ativa, porque sem ela o link não se renova.
    """
    if not suggestions:
        return 0
    today = date or today_str()
    if any(item.get("file") == vod_sources.VOD for item in suggestions):
        return vod_sources.quarantine(suggestions, today)
    sources_path = CONFIG_DIR / "sources.txt"
    lines = sources_path.read_text(encoding="utf-8").splitlines()

    def names(item: dict[str, object]) -> list[str]:
        return [
            str(item.get(key) or "")
            for key in ("source", "config_name")
            if item.get(key)
        ]

    preview = rescue_sources_to_vault(
        [name for item in suggestions for name in names(item)],
        dry_run=True,
        date=today,
    )

    def rescue_of(item: dict[str, object]) -> dict[str, int]:
        totals = {"rescued": 0, "already": 0, "tokenized": 0}
        for slug in {slugify(name) for name in names(item)}:
            for key, value in preview.get(slug, {}).items():
                totals[key] += value
        return totals

    accepted = [
        item
        for item in suggestions
        if not (protect_tokenized and rescue_of(item)["tokenized"])
    ]
    if not accepted:
        return 0
    rescue_sources_to_vault(
        [name for item in accepted for name in names(item)], date=today
    )
    by_line = {s["line"]: s for s in accepted}
    applied = 0
    new_lines: list[str] = []
    for line in lines:
        info = by_line.get(line)
        if info is not None:
            rescued = rescue_of(info)["rescued"]
            new_lines.append(
                f"# {line} (quarentena: {_coerce_float(info['success_rate']):.0f}% "
                f"valido, cofre {rescued} {today})"
            )
            applied += 1
        else:
            new_lines.append(line)
    if applied:
        sources_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return applied


def source_fresh_stability(
    current_rows: list[dict[str, object]],
    *,
    today: str | None = None,
    days: tuple[int, ...] = (7, 30),
    min_tested: int = 10,
) -> dict[str, dict[str, float | int | None]]:
    """Calcula estabilidade diária apenas com observações frescas por source.

    Cache e itens não testados não entram no denominador. Relatórios legados,
    sem ``fresh_tested``, também são ignorados: inventar frescor a partir deles
    reintroduziria exatamente o viés que esta métrica deve remover.
    """
    reference = datetime.strptime(today or today_str(), "%Y-%m-%d").date()
    windows = tuple(sorted({max(1, int(window)) for window in days}))
    samples: dict[str, list[tuple[date, float]]] = {}

    def add_rows(rows: list[dict[str, object]], run_date: date) -> None:
        for row in rows:
            source = str(row.get("source") or "")
            if not source or "fresh_tested" not in row:
                continue
            tested = _coerce_int(row.get("fresh_tested"))
            if tested < min_tested:
                continue
            valid = _coerce_int(row.get("fresh_valid"))
            samples.setdefault(source, []).append((run_date, 100.0 * valid / tested))

    add_rows(current_rows, reference)
    for offset in range(1, max(windows)):
        report_date = reference - timedelta(days=offset)
        # E7: dias além de sete já estão em <data>.tar.gz; sem o leitor único
        # a janela de 30 dias encolhia silenciosamente para sete.
        report = read_report_json(
            REPORTS_DIR, report_date.isoformat(), "validation.json"
        )
        rows = report.get("source_ranking") if isinstance(report, dict) else None
        if isinstance(rows, list):
            add_rows([row for row in rows if isinstance(row, dict)], report_date)

    result: dict[str, dict[str, float | int | None]] = {}
    for source in {str(row.get("source") or "") for row in current_rows}:
        values = samples.get(source, [])
        summary: dict[str, float | int | None] = {}
        for window in windows:
            rates = [
                rate
                for observed, rate in values
                if (reference - observed).days < window
            ]
            summary[f"fresh_uptime_{window}d"] = (
                round(statistics.mean(rates), 2) if rates else None
            )
            summary[f"fresh_days_{window}d"] = len(rates)
        result[source] = summary
    return result


def source_reliability(runs: int = 10, min_total: int = 20) -> list[dict[str, object]]:
    """F6: série temporal de confiabilidade por fonte a partir de catalog.db.

    Streams descansando no cofre (``[vault]``) contam como falha: são rejeitos
    com falhas seguidas, e sem eles a taxa de uma fonte ruim subiria só porque
    o cofre parou de testá-los.

    Para cada fonte e cada um dos últimos ``runs`` runs completos, calcula a
    taxa de sucesso (variantes ``ok`` / variantes originadas daquela fonte) e
    resume em ``uptime_pct`` (média), ``volatility`` (desvio-padrão em pontos)
    e ``trend_pp`` (metade recente − metade antiga; negativo = piorando).
    ``rates`` traz a série do mais recente ao mais antigo. Só considera runs em
    que a fonte teve ao menos ``min_total`` variantes (amostra confiável).
    """
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return []
    by_source: dict[int, dict[int, float]] = {}
    names: dict[int, str] = {}
    with CatalogStore(path) as catalog:
        for sid, name in catalog.connection.execute(
            "SELECT source_id, name FROM sources"
        ).fetchall():
            names[int(sid)] = str(name)
        # Catálogos legados (v4) não têm detail_sanitized; sem ele não há como
        # distinguir descanso do cofre, e a série segue só com ok/failed.
        columns = {
            str(row[1])
            for row in catalog.connection.execute(
                "PRAGMA table_info(validation_results)"
            )
        }
        vault_rest = (
            "OR vr.detail_sanitized LIKE '[vault]%'"
            if "detail_sanitized" in columns
            else ""
        )
        for sid, rn, total, ok in catalog.connection.execute(
            f"""
            WITH recent AS (
              SELECT run_id, ROW_NUMBER() OVER (ORDER BY started_at DESC) AS rn
              FROM pipeline_runs WHERE status='completed'
                AND EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=pipeline_runs.run_id)
              ORDER BY started_at DESC LIMIT ?
            )
            SELECT so.source_id AS sid, r.rn AS rn,
                   COUNT(DISTINCT CASE WHEN vr.status IN ('ok','failed')
                                         {vault_rest}
                                       THEN so.variant_id END) AS total,
                   COUNT(DISTINCT CASE WHEN vr.status='ok' THEN so.variant_id END) AS ok
            FROM stream_origins so
            JOIN recent r ON r.run_id = so.run_id
            LEFT JOIN validation_results vr
              ON vr.run_id = so.run_id AND vr.variant_id = so.variant_id
            GROUP BY so.source_id, r.rn
            """,
            (max(1, runs),),
        ).fetchall():
            if int(total) < max(1, min_total):
                continue
            by_source.setdefault(int(sid), {})[int(rn)] = 100.0 * int(ok) / int(total)
    result: list[dict[str, object]] = []
    for sid, per_run in by_source.items():
        # Toda fonte em ``by_source`` nasce com ao menos uma taxa.
        rates = [per_run[rn] for rn in sorted(per_run)]  # rn=1 é o mais recente
        half = len(rates) // 2
        # metade recente vs antiga; sem metade cheia o trend fica 0.
        trend = (
            statistics.mean(rates[:half]) - statistics.mean(rates[half:])
            if half
            else 0.0
        )
        result.append(
            {
                "source_id": sid,
                "name": names.get(sid, str(sid)),
                "uptime_pct": round(statistics.mean(rates), 1),
                "volatility": round(
                    statistics.pstdev(rates) if len(rates) > 1 else 0.0, 1
                ),
                "trend_pp": round(trend, 1),
                "runs_seen": len(rates),
                "rates": [round(r, 1) for r in rates],
            }
        )
    result.sort(key=lambda item: (item["trend_pp"], item["uptime_pct"]))  # type: ignore[index]
    return result


def suggest_quarantine_trend(
    runs: int = 10,
    min_runs: int = 4,
    max_uptime_pct: float = 40.0,
    decline_pp: float = 15.0,
    *,
    vod: bool = False,
    vod_min_total: int = 8,
    vod_min_success_pct: float = 10.0,
) -> list[dict[str, object]]:
    """F6: quarentena por tendência, não por snapshot do dia.

    ``suggest_quarantine`` olha só o ranking.csv de hoje. Aqui uma fonte é
    candidata quando, na janela de ``runs`` runs (vista em ao menos
    ``min_runs``), a confiabilidade média caiu abaixo de ``max_uptime_pct`` OU
    a tendência piorou ao menos ``decline_pp`` pontos — pega a fonte que vem
    sangrando aos poucos antes de zerar. Devolve linhas de config/sources.txt
    prontas para ``apply_quarantine``.
    """
    if vod:
        return vod_sources.suggestions(
            None, vod_min_total, vod_min_success_pct, runs, min_runs
        )
    by_slug: dict[str, dict[str, object]] = {}
    for info in source_reliability(runs=runs):
        if _coerce_int(info["runs_seen"]) < max(1, min_runs):
            continue
        uptime = float(info["uptime_pct"])  # type: ignore[arg-type]
        trend = float(info["trend_pp"])  # type: ignore[arg-type]
        raw_rates = info.get("rates") or []
        rates = (
            [float(rate) for rate in raw_rates] if isinstance(raw_rates, list) else []
        )
        if rates and max(rates) <= 0.0:
            # D9: 0% em toda a janela não é tendência, é fonte morta. O rótulo
            # separado permite aplicar sem revisão humana.
            reason = "dead"
        elif uptime < max_uptime_pct:
            reason = "low_uptime"
        elif trend <= -decline_pp:
            reason = "declining"
        else:
            continue
        by_slug[slugify(str(info["name"]))] = {
            "source": info["name"],
            "uptime_pct": uptime,
            "trend_pp": trend,
            "runs_seen": info["runs_seen"],
            "success_rate": uptime,  # apply_quarantine carimba este campo
            "reason": reason,
        }
    return _attach_source_lines(by_slug)


# Variantes distintas com falha testada para dar um host como morto. O circuito
# abre com cerca de 14 falhas por run.
DEAD_HOST_MIN_TESTED = 10


def suggest_blocked_hosts(
    runs: int = 3, min_streams: int = 100
) -> list[dict[str, object]]:
    """Sugere hosts 100% mortos para ``config/blocked_hosts.txt``.

    Um host é candidato quando soma pelo menos ``min_streams`` variantes nos
    últimos ``runs`` runs completos do catálogo e nenhuma respondeu ``ok`` em
    nenhum deles. Hosts já bloqueados são omitidos.

    O que o circuit breaker pulou conta para o **tamanho** do host, nunca como
    prova de morte: a prova são falhas testadas em cada um dos ``runs`` e, no
    total, em pelo menos ``DEAD_HOST_MIN_TESTED`` variantes. Sem isso o host
    morto de 920 canais nunca somava 100 testados (o circuito abre com ~14),
    escapava do bloqueio e pesava como transitório em toda validação completa
    (2026-12-26). Descanso no cofre continua fora das duas contas.
    """
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return []
    already = load_blocked_hosts()
    rows: list[tuple[str, int, int]] = []
    with CatalogStore(path) as catalog:
        rows = [
            (str(row[0]), int(row[1]), int(row[2]))
            for row in catalog.connection.execute(
                """
                WITH recent AS (
                  SELECT run_id FROM pipeline_runs
                  WHERE status='completed'
                    AND run_id NOT IN (SELECT value FROM json_each(?))
                    AND EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=pipeline_runs.run_id)
                  ORDER BY started_at DESC LIMIT ?
                )
                SELECT s.host,
                       COUNT(DISTINCT vr.variant_id) AS streams,
                       COUNT(DISTINCT CASE WHEN vr.status != 'skipped'
                                           THEN vr.run_id END) AS runs_seen,
                       COUNT(DISTINCT CASE WHEN vr.status != 'skipped'
                                           THEN vr.variant_id END) AS tested
                FROM validation_results vr
                JOIN recent r ON r.run_id = vr.run_id
                JOIN stream_variants v ON v.variant_id = vr.variant_id
                JOIN streams s ON s.stream_id = v.stream_id
                WHERE s.host IS NOT NULL AND s.host != ''
                  AND (vr.status IN ('ok', 'failed')
                       OR (vr.status = 'skipped'
                           AND vr.detail_sanitized LIKE '[circuit-breaker]%'))
                GROUP BY s.host
                HAVING streams >= ?
                   AND runs_seen >= ?
                   AND tested >= ?
                   AND SUM(CASE WHEN vr.status='ok' THEN 1 ELSE 0 END) = 0
                ORDER BY streams DESC
                """,
                (
                    json.dumps(_vod_run_ids()),
                    max(1, runs),
                    max(1, min_streams),
                    max(1, runs),
                    min(max(1, min_streams), DEAD_HOST_MIN_TESTED),
                ),
            ).fetchall()
        ]
    suggestions = []
    for host, streams, runs_seen in rows:
        normalized = host.lower().strip(".")
        if any(
            normalized == blocked or normalized.endswith(f".{blocked}")
            for blocked in already
        ):
            continue
        suggestions.append({"host": normalized, "streams": streams, "runs": runs_seen})
    return suggestions


def suggest_collapsed_hosts(
    runs: int = 3,
    floor: int = 50,
    drop_pct: float = 90.0,
    baseline_runs: int = 10,
    min_peak: int = 200,
) -> list[dict[str, object]]:
    """F2: sugere hosts que colapsaram (mas não zeraram) em runs consecutivos.

    ``suggest_blocked_hosts`` só pega hosts 100%% mortos (0 ok). Um host como
    jmp2.uk que despenca de 1793 para 40 streams funcionais escapa daquele
    critério mas está efetivamente morto. Aqui um host é candidato quando, em
    CADA um dos últimos ``runs`` runs completos, os streams ok ficaram abaixo
    de ``floor`` E abaixo de ``pico * (1 - drop_pct/100)`` — desde que o pico na
    janela de ``baseline_runs`` tenha sido ao menos ``min_peak`` (host já foi
    grande). Exige presença testada em todos os ``runs`` recentes para não
    bloquear por ausência de sinal: um run em que o host só teve ``skipped``
    (cofre/circuit breaker) não conta como presença. O bloqueio deve ser aplicado com TTL (ver
    ``apply_blocked_hosts(ttl_days=...)``) para ser reavaliado depois.
    """
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return []
    already = load_blocked_hosts()
    by_host: dict[str, dict[int, int]] = {}
    with CatalogStore(path) as catalog:
        for host_raw, rn, ok_count in catalog.connection.execute(
            """
            WITH recent AS (
              SELECT run_id,
                     ROW_NUMBER() OVER (ORDER BY started_at DESC) AS rn
              FROM pipeline_runs
              WHERE status='completed'
                AND run_id NOT IN (SELECT value FROM json_each(?))
                AND EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=pipeline_runs.run_id)
              ORDER BY started_at DESC LIMIT ?
            )
            SELECT s.host AS host, r.rn AS rn,
                   SUM(CASE WHEN vr.status='ok' THEN 1 ELSE 0 END) AS ok_count
            FROM validation_results vr
            JOIN recent r ON r.run_id = vr.run_id
            JOIN stream_variants v ON v.variant_id = vr.variant_id
            JOIN streams s ON s.stream_id = v.stream_id
            WHERE s.host IS NOT NULL AND s.host != ''
              AND vr.status IN ('ok', 'failed')
            GROUP BY s.host, r.rn
            """,
            (json.dumps(_vod_run_ids()), max(1, baseline_runs)),
        ).fetchall():
            host = str(host_raw).lower().strip(".")
            if host:
                by_host.setdefault(host, {})[int(rn)] = int(ok_count)
    window = range(1, max(1, runs) + 1)
    suggestions: list[dict[str, object]] = []
    for host, per_run in by_host.items():
        if any(host == blocked or host.endswith(f".{blocked}") for blocked in already):
            continue
        peak = max(per_run.values(), default=0)
        if peak < min_peak:
            continue
        if any(rn not in per_run for rn in window):
            continue  # sem sinal em algum run recente: não força bloqueio
        collapse_floor = peak * (1 - drop_pct / 100.0)
        recent = [per_run[rn] for rn in window]
        if all(ok < floor and ok < collapse_floor for ok in recent):
            suggestions.append(
                {
                    "host": host,
                    "streams": recent[0],
                    "peak": peak,
                    "runs": max(1, runs),
                }
            )
    suggestions.sort(key=lambda item: _coerce_int(item["peak"]), reverse=True)
    return suggestions


def apply_blocked_hosts(
    suggestions: list[dict[str, object]], ttl_days: int | None = None
) -> int:
    """Anexa atomicamente hosts de *suggestions* a ``blocked_hosts.txt``.

    Se ``ttl_days`` for informado, carimba ``expira YYYY-MM-DD`` no comentário;
    ``expire_blocked_hosts`` remove a linha quando a data passa, reabrindo o
    host para reavaliação (reversível via fluxo de revive).
    """
    if not suggestions:
        return 0
    blocked_file = CONFIG_DIR / "blocked_hosts.txt"
    already = load_blocked_hosts()
    expiry = ""
    if ttl_days is not None and ttl_days > 0:
        expiry = (
            f" expira {(datetime.now() + timedelta(days=ttl_days)).date().isoformat()}"
        )
    lines: list[str] = []
    for item in suggestions:
        host = str(item.get("host", "")).lower().strip(".")
        if not host or host in already:
            continue
        already.add(host)
        if "peak" in item:
            note = f"colapso {item.get('peak', '?')}->{item.get('streams', '?')}"
        else:
            note = f"{item.get('streams', '?')} streams 0% ok"
        lines.append(
            f"{host}  # auto: {note} ({today_str()}{expiry}; {BLOCKED_SCOPE_LIVE})"
        )
    if not lines:
        return 0
    existing = blocked_file.read_text(encoding="utf-8") if blocked_file.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    blocked_file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=blocked_file.parent,
        prefix=f".{blocked_file.name}.",
        suffix=".tmp",
        delete=False,
    ) as fh:
        temporary = Path(fh.name)
        fh.write(existing + "\n".join(lines) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    try:
        if blocked_file.exists():
            temporary.chmod(blocked_file.stat().st_mode & 0o777)
        os.replace(temporary, blocked_file)
    finally:
        temporary.unlink(missing_ok=True)
    return len(lines)


_BLOCKED_EXPIRY_RE = re.compile(r"expira\s+(\d{4}-\d{2}-\d{2})")


def expire_blocked_hosts(today: str | None = None) -> list[str]:
    """F2: remove de ``blocked_hosts.txt`` linhas auto cujo ``expira`` já passou.

    Só afeta linhas com carimbo ``expira YYYY-MM-DD`` (auto-bloqueios com TTL);
    entradas manuais sem carimbo ficam intactas. Reabre o host para
    reavaliação — se ainda estiver colapsado, o próximo run o bloqueia de novo.
    Retorna a lista de hosts reabertos.
    """
    blocked_file = CONFIG_DIR / "blocked_hosts.txt"
    if not blocked_file.exists():
        return []
    cutoff = today or datetime.now().date().isoformat()
    kept: list[str] = []
    reopened: list[str] = []
    changed = False
    for line in blocked_file.read_text(encoding="utf-8").splitlines():
        match = _BLOCKED_EXPIRY_RE.search(line)
        if match and match.group(1) <= cutoff:
            host = line.split("#", 1)[0].strip().lower().strip(".")
            if host:
                reopened.append(host)
            changed = True
            continue
        kept.append(line)
    if not changed:
        return []
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=blocked_file.parent,
        prefix=f".{blocked_file.name}.",
        suffix=".tmp",
        delete=False,
    ) as fh:
        temporary = Path(fh.name)
        fh.write("\n".join(kept) + ("\n" if kept else ""))
        fh.flush()
        os.fsync(fh.fileno())
    try:
        temporary.chmod(blocked_file.stat().st_mode & 0o777)
        os.replace(temporary, blocked_file)
    finally:
        temporary.unlink(missing_ok=True)
    return reopened


def _write_blocklist(blocked_file: Path, lines: list[str]) -> None:
    """Regrava ``blocked_hosts.txt`` de forma atômica, preservando a permissão."""
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=blocked_file.parent,
        prefix=f".{blocked_file.name}.",
        suffix=".tmp",
        delete=False,
    ) as fh:
        temporary = Path(fh.name)
        fh.write("\n".join(lines) + ("\n" if lines else ""))
        fh.flush()
        os.fsync(fh.fileno())
    try:
        temporary.chmod(blocked_file.stat().st_mode & 0o777)
        os.replace(temporary, blocked_file)
    finally:
        temporary.unlink(missing_ok=True)


def stamp_blocked_hosts_ttl(
    days: int, *, apply: bool = False, today: str | None = None
) -> list[dict[str, str]]:
    """AUD-23: dá prazo (``expira``) e motivo a todo bloqueio que não tem.

    Bloqueios manuais (Pluto, Plex, Jio, YouTube...) ficavam para sempre: o
    critério "0 ok em 3 runs" podia ser defeito do validador, e ninguém
    reavaliava. Com o carimbo, ``expire_blocked_hosts`` reabre o host na data,
    e o auto-block o devolve se ele seguir morto. Sem *apply* só relata.
    """
    blocked_file = CONFIG_DIR / "blocked_hosts.txt"
    if days <= 0 or not blocked_file.exists():
        return []
    base = date.fromisoformat(today) if today else datetime.now().date()
    expiry = (base + timedelta(days=days)).isoformat()
    lines = blocked_file.read_text(encoding="utf-8").splitlines()
    stamped: list[dict[str, str]] = []
    out: list[str] = []
    for line in lines:
        raw, sep, comment = line.partition("#")
        host = raw.strip().lower().strip(".")
        if not host or _BLOCKED_EXPIRY_RE.search(line):
            out.append(line)
            continue
        reason = comment.strip() or "manual sem motivo registrado"
        stamped.append({"host": host, "reason": reason, "expira": expiry})
        out.append(f"{raw.rstrip()}  # manual: {reason} (expira {expiry})")
    if apply and stamped:
        _write_blocklist(blocked_file, out)
    return stamped


def blocked_host_canary(
    sample: int = 5, timeout: int = DEFAULT_TIMEOUT, workers: int = 8
) -> dict[str, Any]:
    """AUD-23: canário dos hosts bloqueados, pelo validador completo.

    Pega o ``master.m3u`` do merge mais recente, separa as entradas de cada
    host bloqueado e testa uma amostra estratificada (a mesma do prefiltro).
    Host com alguma resposta vira candidato a desbloqueio; nada é desbloqueado
    sozinho. Grava ``reports/<dia>/blocked-canary.json``.
    """
    blocked = load_blocked_hosts()
    merged_days = sorted(
        path for path in (DATA_DIR / "merged").glob("*/master.m3u") if path.is_file()
    )
    by_host: dict[str, list[Entry]] = {}
    if blocked and merged_days:
        for entry in iter_playlist_file(merged_days[-1]):
            host = (urlparse(entry.url).hostname or "").lower().strip(".")
            if host and is_host_blocked(host, blocked):
                by_host.setdefault(host, []).append(entry)
    day = today_str()
    probes: list[tuple[str, Entry]] = []
    for host, entries in sorted(by_host.items()):
        for entry in prefilter_sample(entries, sample, f"canario:{day}:{host}"):
            probes.append((host, entry))
    hosts: dict[str, dict[str, int]] = {
        host: {"entries": len(entries), "sample": 0, "ok": 0}
        for host, entries in by_host.items()
    }
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        outcomes = pool.map(
            lambda item: validate_stream(item[1].url, timeout, USER_AGENT)[0], probes
        )
        for (host, _entry), ok in zip(probes, outcomes, strict=True):
            hosts[host]["sample"] += 1
            hosts[host]["ok"] += int(ok)
    report = {
        "date": day,
        "merged": merged_days[-1].parent.name if merged_days else None,
        "blocked_hosts": len(blocked),
        "hosts_seen": len(by_host),
        "probed": len(probes),
        "unblock_candidates": sorted(h for h, row in hosts.items() if row["ok"]),
        "hosts": dict(sorted(hosts.items())),
    }
    target = REPORTS_DIR / day / "blocked-canary.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(target, report)
    return report


def host_concentration_alerts(
    min_streams: int = 500, drop_pct: float = 30.0
) -> list[str]:
    """Compara streams funcionais por host com a última medição e alerta quedas.

    Mantém o estado em ``data/host_counts.json``. Só olha hosts que tinham ao
    menos ``min_streams`` streams funcionais na medição anterior — queda de um
    host grande (ex.: jmp2.uk) some no total agregado do watchdog.
    """
    functional = CURRENT_DIR / "functional.m3u"
    if not functional.is_file():
        return []
    counts: dict[str, int] = {}
    with functional.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line.startswith(("http://", "https://")):
                continue
            host = (urlparse(line).hostname or "").lower().strip(".")
            if host:
                counts[host] = counts.get(host, 0) + 1
    state_path = DATA_DIR / "host_counts.json"
    previous = read_json_file(state_path, {})
    # Host bloqueado de propósito (bot, auto-block) some da playlist por decisão
    # nossa; acusar a "queda" dele no watchdog seria alarme falso.
    blocked = load_blocked_hosts()
    drops: list[tuple[str, int, int, int]] = []
    if isinstance(previous, dict):
        for host, before in previous.items():
            before_count = _coerce_int(before)
            if before_count < min_streams:
                continue
            if any(host == b or host.endswith(f".{b}") for b in blocked):
                continue
            now_count = counts.get(str(host), 0)
            if now_count < before_count * (1 - drop_pct / 100.0):
                drops.append(
                    (str(host), before_count, now_count, before_count - now_count)
                )
    atomic_write_json(state_path, counts)
    if not drops:
        return []
    drops.sort(key=lambda d: d[3], reverse=True)
    # AUD-47: as linhas vão ao Telegram pelo watchdog; milhar com ponto.
    alerts = [
        f"Host {host}: streams funcionais caíram de {fmt_int(before)} "
        f"para {fmt_int(now)} (-{lost * 100 // before}%)."
        for host, before, now, lost in drops
    ]
    # F5: quando vários hosts caem no mesmo run, atribui a degradação total num
    # único cabeçalho — root-cause no bolso em vez de N alertas soltos.
    if len(drops) >= 2:
        total_lost = sum(lost for _, _, _, lost in drops)
        contributors = ", ".join(
            f"{host} (-{fmt_int(lost)})" for host, _, _, lost in drops[:4]
        )
        alerts.insert(
            0,
            f"Degradação: -{fmt_int(total_lost)} streams funcionais atribuída a "
            f"{contributors}.",
        )
    return alerts


# Teto de bytes ao sondar a saúde de uma fonte (Range HTTP). 5 MB cobre a cabeça
# de qualquer playlist para amostragem sem baixar dumps inteiros.
REVIVAL_PROBE_MAX_BYTES = int(
    os.environ.get("IPTV_REVIVAL_PROBE_MAX_BYTES", str(5 * 1024 * 1024))
)


def probe_playlist_health(
    url: str,
    sample_size: int = 12,
    timeout: int = 8,
    max_bytes: int = REVIVAL_PROBE_MAX_BYTES,
    source_name: str = "probe",
) -> dict[str, object]:
    """Baixa a cabeça de uma playlist e testa uma amostra distribuída de streams.

    Retorna dict com `entries`, `bytes`, `truncated`, `sample_total`, `sample_ok`
    e `success_pct`. Usado pelo fluxo de revive para re-sondar fontes em quarentena
    sem baixar arquivos gigantes por inteiro (corta em *max_bytes* via Range HTTP).
    """
    result: dict[str, object] = {
        "url": url,
        "entries": 0,
        "bytes": 0,
        "truncated": False,
        "sample_total": 0,
        "sample_ok": 0,
        "success_pct": 0.0,
        "error": "",
    }
    with tempfile.TemporaryDirectory(prefix="iptv-revive-") as tmp:
        target = Path(tmp) / "probe.m3u"
        ok, detail, size = download_file(
            url, target, timeout=max(timeout, 30), max_bytes=max_bytes
        )
        result["bytes"] = size
        result["truncated"] = "(truncado)" in detail
        if not ok or not target.exists():
            result["error"] = detail or "download falhou"
            return result
        source = SourceSpec(name=source_name, url=url, group="probe")
        entries = parse_playlist_file(target, source)
        result["entries"] = len(entries)
        stream_urls = [
            e.url for e in entries if e.url.lower().startswith(("http://", "https://"))
        ]
        if not stream_urls:
            result["error"] = "sem URLs http na amostra"
            return result
        # amostra distribuída ao longo da lista
        step = max(1, len(stream_urls) // sample_size)
        sample = stream_urls[::step][:sample_size]
        limiter = HostRateLimiter()
        ok_count = 0
        for stream_url in sample:
            valid, _detail = validate_stream(
                stream_url, timeout, USER_AGENT, limiter=limiter
            )
            if valid:
                ok_count += 1
        result["sample_total"] = len(sample)
        result["sample_ok"] = ok_count
        result["success_pct"] = (
            round(100.0 * ok_count / len(sample), 1) if sample else 0.0
        )
    return result


def _coerce_float(value: object, default: float = 0.0) -> float:
    """Converte valores JSON-like sem passar object direto para float()."""
    if value is None or value == "":
        return default
    if isinstance(value, str | bytes | bytearray | int | float):
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _coerce_int(value: object, default: int = 0) -> int:
    """Converte valores JSON-like sem passar object direto para int()."""
    if value is None or value == "":
        return default
    if isinstance(value, str | bytes | bytearray | int | float):
        try:
            return int(value)
        except ValueError:
            return default
    return default


def _iter_quarantined_lines(
    lines: list[str], *, include_operator_archived: bool = False
):
    """Gera (índice, linha, spec) para cada linha comentada que é uma spec de fonte.

    Reconhece o padrão de quarentena: linha começando com `#` cujo conteúdo, após
    remover o `#` e uma eventual nota `(quarentena: ...)`/`(reativado ...)` no fim,
    parseia como SourceSpec válida com URL http.

    Linha arquivada pelo operador (``# [motivo data] <linha>``, AUD-43) não é
    quarentena automática e fica de fora, salvo com *include_operator_archived*
    (``vault unretire``). Nesse caso a spec sai sem a etiqueta, para o nome
    casar com o nome real da fonte.
    """
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        body = stripped.lstrip("#").strip()
        # ignora comentários puros (cabeçalhos, separadores)
        if "|" not in body or "http" not in body.lower():
            continue
        tag = OPERATOR_ARCHIVE_TAG_RE.match(body)
        if tag:
            if not include_operator_archived:
                continue
            body = body[tag.end() :]
        spec = parse_source_line(body)
        if spec is None or not spec.url.lower().startswith(("http://", "https://")):
            continue
        yield idx, line, spec


def suggest_revival(
    min_success_pct: float = 25.0,
    sample_size: int = 12,
    timeout: int = 8,
    max_viable_entries: int = 50000,
    cooldown_days: int = 7,
) -> list[dict[str, object]]:
    """Re-sonda fontes comentadas (quarentena) e retorna as candidatas a reativação.

    Uma fonte é candidata quando a amostra de streams supera *min_success_pct* E o
    total de entradas não excede *max_viable_entries* (dumps gigantes continuam
    inviáveis no fetch diário mesmo com streams válidos). *max_viable_entries*=0
    desativa o limite de tamanho.
    """
    sources_path = CONFIG_DIR / "sources.txt"
    if not sources_path.exists():
        return []
    lines = sources_path.read_text(encoding="utf-8").splitlines()
    candidates: list[dict[str, object]] = []
    today = datetime.strptime(today_str(), "%Y-%m-%d")
    for idx, line, spec in _iter_quarantined_lines(lines):
        quarantined = re.search(r"\(quarentena:.*?\b(\d{4}-\d{2}-\d{2})\)\s*$", line)
        if (
            quarantined
            and (today - datetime.strptime(quarantined.group(1), "%Y-%m-%d")).days
            < cooldown_days
        ):
            continue
        health = probe_playlist_health(
            spec.url, sample_size=sample_size, timeout=timeout, source_name=spec.name
        )
        success = _coerce_float(health.get("success_pct"))
        entries = _coerce_int(health.get("entries"))
        truncated = bool(health.get("truncated"))
        # truncou o download no teto de probe → arquivo é grande demais para o
        # fetch diário; conta como inviável (a Ramys de ~100MB cai aqui) a menos
        # que o operador rode com IPTV_FETCH_MAX_BYTES para cortá-la também.
        too_large = truncated or (
            bool(max_viable_entries) and entries > max_viable_entries
        )
        viable = success >= min_success_pct and not too_large
        feedback(
            f"revive-probe {spec.name}: {health.get('sample_ok')}/"
            f"{health.get('sample_total')} ok ({success}%), {entries} entradas"
            + (" [grande demais]" if too_large else "")
            + (" [VIÁVEL]" if viable else "")
        )
        if viable:
            candidates.append(
                {
                    "line_index": idx,
                    "line": line,
                    "config_name": spec.name,
                    "success_pct": success,
                    "sample_ok": _coerce_int(health.get("sample_ok")),
                    "sample_total": _coerce_int(health.get("sample_total")),
                    "entries": entries,
                }
            )
    return candidates


def stream_vault_unretire(source: str, date: str | None = None) -> dict[str, int]:
    """Desfaz a aposentadoria de *source*: descomenta a linha e tira do cofre.

    Decisão manual; não exige amostra como ``suggest_revival``. É o único
    caminho que reativa linha arquivada pelo operador (``# [motivo data]``),
    e grava a linha sem a etiqueta.
    """
    lines = (CONFIG_DIR / "sources.txt").read_text(encoding="utf-8").splitlines()
    target = slugify(source)
    matches = [
        {"line": line, "config_name": spec.name, "source": spec.name}
        for _idx, line, spec in _iter_quarantined_lines(
            lines, include_operator_archived=True
        )
        if slugify(spec.name) == target
    ]
    before = stream_vault_report()["rescued_by_source"]
    released = sum(
        int(count)
        for name, count in cast(dict[str, int], before).items()
        if slugify(name) == target
    )
    revived = apply_revival(matches, date=date, allow_operator_archived=True)
    if not revived:
        released = release_sources_from_vault([source])
    return {"revived": revived, "released": released}


def apply_revival(
    candidates: list[dict[str, object]],
    date: str | None = None,
    *,
    allow_operator_archived: bool = False,
) -> int:
    """Descomenta em config/sources.txt as fontes de *candidates*; retorna quantas foram reativadas.

    Linha arquivada pelo operador (``# [motivo data] <linha>``) é recusada e
    fica intacta, venha a candidata de onde vier (AUD-43). Só
    ``stream_vault_unretire`` passa *allow_operator_archived*; aí a linha volta
    sem a etiqueta.
    """
    if not candidates:
        return 0
    today = date or today_str()
    sources_path = CONFIG_DIR / "sources.txt"
    lines = sources_path.read_text(encoding="utf-8").splitlines()
    by_line = {c["line"]: c for c in candidates}
    applied = 0
    revived: list[dict[str, object]] = []
    new_lines: list[str] = []
    for line in lines:
        info = by_line.get(line)
        if info is not None:
            body = line.strip().lstrip("#").strip()
            tag = OPERATOR_ARCHIVE_TAG_RE.match(body)
            if tag and not allow_operator_archived:
                feedback(
                    f"revive recusado: '{info.get('config_name', '?')}' foi "
                    "arquivada pelo operador; use 'vault unretire'",
                    level="warn",
                )
                new_lines.append(line)
                continue
            if tag:
                body = body[tag.end() :]
            # remove nota final de quarentena/reativação anterior
            body = re.sub(r"\s*\((?:quarentena|reativado)[^)]*\)\s*$", "", body)
            evidence = (
                f"amostra {info['sample_ok']}/{info['sample_total']} ok"
                if "sample_ok" in info
                else "manual"
            )
            new_lines.append(f"{body} (reativado {today}: {evidence})")
            applied += 1
            revived.append(info)
        else:
            new_lines.append(line)
    if applied:
        sources_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        # A fonte volta a entregar os streams; a cópia do cofre sai. Só das
        # reativadas: a recusada segue fora do fetch e o cofre a cobre.
        release_sources_from_vault(
            str(item.get(key) or "")
            for item in revived
            for key in ("source", "config_name")
        )
    return applied


def default_seed_specs() -> list[SourceSpec]:
    return [
        SourceSpec(
            "iptv_org_repo",
            "https://github.com/iptv-org/iptv",
            "discovery",
            "repo principal do ecossistema iptv-org",
            "crawl",
        ),
        SourceSpec(
            "iptv_org_playlists",
            "https://github.com/iptv-org/iptv/blob/master/PLAYLISTS.md",
            "discovery",
            "indice oficial de playlists",
            "crawl",
        ),
        SourceSpec(
            "iptv_org_index",
            "https://iptv-org.github.io/iptv/index.m3u",
            "discovery",
            "playlist principal publicada",
            "fetch",
        ),
    ]


def load_seed_specs() -> list[SourceSpec]:
    seeds = load_specs(CONFIG_DIR / "discovery_seeds.txt")
    return seeds or default_seed_specs()


def latest_discovered_file() -> Path | None:
    if not DISCOVERY_DIR.exists():
        return None
    candidates = sorted(DISCOVERY_DIR.glob("*/discovered_sources.txt"))
    return candidates[-1] if candidates else None


DISCOVERED_QUARANTINE_PATH = DATA_DIR / "discovered_quarantine.json"


def load_discovered_specs(*, include_quarantined: bool = False) -> list[SourceSpec]:
    """Fontes do discovery vigente.

    R8: descobertas em quarentena por TTL (``data/discovered_quarantine.json``,
    chave = SHA-256 da URL) ficam fora do fetch até expirar; na expiração
    voltam sozinhas e são medidas de novo.
    """
    latest = latest_discovered_file()
    if not latest:
        return []
    specs = [replace(spec, discovered=True) for spec in load_specs(latest)]
    if include_quarantined:
        return specs
    from iptv_source_triage import active_discovered_quarantine, url_fingerprint

    blocked = active_discovered_quarantine(DISCOVERED_QUARANTINE_PATH, today_str())
    if not blocked:
        return specs
    kept = [spec for spec in specs if url_fingerprint(spec.url) not in blocked]
    if len(kept) != len(specs):
        feedback(
            f"discovery: {len(specs) - len(kept)} fonte(s) descoberta(s) em "
            "quarentena por TTL (data/discovered_quarantine.json)"
        )
    return kept


def load_all_fetch_specs() -> list[SourceSpec]:
    specs = load_specs(CONFIG_DIR / "sources.txt") + load_discovered_specs()
    seen = {s.url for s in vod_sources.active_specs()}
    result: list[SourceSpec] = []
    allowlist = load_allowlist()
    dropped_hosts: dict[str, int] = {}
    # Fontes marcadas ``exhaustive`` são catálogos enormes cujo host colapsa: o
    # circuit breaker do daily pula quase tudo, então elas custam fetch, merge,
    # normalize e catálogo sem publicar stream algum. A validação exaustiva
    # semanal declara ``IPTV_FETCH_EXHAUSTIVE_SOURCES`` e cobre todas.
    include_exhaustive = _env_flag("IPTV_FETCH_EXHAUSTIVE_SOURCES", False)
    skipped_exhaustive = 0
    for spec in specs:
        if spec.mode == "exhaustive" and not include_exhaustive:
            skipped_exhaustive += 1
            continue
        host = urlparse(spec.url).hostname or ""
        if host and not host_allowed(host, allowlist):
            dropped_hosts[host] = dropped_hosts.get(host, 0) + 1
            continue
        if spec.url in seen:
            continue
        seen.add(spec.url)
        result.append(spec)
    if dropped_hosts:
        resumo = ", ".join(
            f"{host} (x{count})"
            for host, count in sorted(
                dropped_hosts.items(), key=lambda kv: (-kv[1], kv[0])
            )
        )
        feedback(
            f"allowlist: {sum(dropped_hosts.values())} fonte(s) descartada(s) por "
            f"host fora de source_allowlist.txt: {resumo}",
            level="warn",
        )
    if skipped_exhaustive:
        feedback(
            f"fontes: {skipped_exhaustive} reservada(s) para a validação exaustiva "
            "(mode=exhaustive)"
        )
    return result


def _charset_from_content_type(content_type: str) -> str | None:
    match = re.search(r'charset\s*=\s*"?([^";\s]+)', content_type, re.I)
    return match.group(1).strip() if match else None


def _last_content_type(headers: str) -> str:
    content_type = ""
    for line in headers.splitlines():
        name, sep, value = line.partition(":")
        if sep and name.strip().lower() == "content-type":
            content_type = value.strip()
    return content_type


def _decode_http_bytes(raw: bytes, content_type: str = "") -> str:
    declared = _charset_from_content_type(content_type)
    if declared:
        try:
            return raw.decode(declared, errors="replace")
        except LookupError:
            pass
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def http_text(
    url: str, timeout: int = 45, extra_headers: dict[str, str] | None = None
) -> str:
    """Baixa URL como texto via curl (fallback urllib); detecta charset do Content-Type.

    *extra_headers* adiciona cabeçalhos arbitrários (ex.: `Authorization: Bearer ...`
    para APIs que exigem token de sessão).
    """
    clean_url, auth = extract_auth(url)
    extra_headers = extra_headers or {}
    curl = shutil.which("curl")
    if curl:
        with tempfile.NamedTemporaryFile(
            prefix="iptv-http-",
            suffix=".headers",
            delete=False,
        ) as header_file:
            header_path = Path(header_file.name)
        cmd = [
            curl,
            "-fsSL",
            "--compressed",
            "--retry",
            "3",
            "--retry-all-errors",
            "--connect-timeout",
            "15",
            "--max-time",
            str(timeout),
            "-D",
            str(header_path),
            "-A",
            USER_AGENT,
        ]
        if auth:
            cmd += ["-H", f"Authorization: {auth}"]
        for name, value in extra_headers.items():
            cmd += ["-H", f"{name}: {value}"]
        # curl lê HTTP_PROXY / HTTPS_PROXY / NO_PROXY automaticamente do ambiente
        cmd.append(clean_url)
        try:
            proc = subprocess.run(cmd, capture_output=True)
            if proc.returncode == 0:
                header_text = _decode_http_bytes(
                    header_path.read_bytes(),
                    "text/plain; charset=iso-8859-1",
                )
                return _decode_http_bytes(proc.stdout, _last_content_type(header_text))
            detail = _decode_http_bytes(proc.stderr or proc.stdout).strip()
            raise RuntimeError(detail or f"curl failed for {clean_url}")
        finally:
            with contextlib.suppress(OSError):
                header_path.unlink()

    headers = {"User-Agent": USER_AGENT}
    if auth:
        headers["Authorization"] = auth
    headers.update(extra_headers)
    req = Request(clean_url, headers=headers)
    opener = _build_urllib_opener()
    open_fn = opener.open if opener else urlopen
    with open_fn(req, timeout=timeout) as resp:
        raw = resp.read()
        return _decode_http_bytes(raw, resp.headers.get("Content-Type", ""))


def download_file(
    url: str,
    target: Path,
    timeout: int = DEFAULT_FETCH_TIMEOUT,
    retries: int = DEFAULT_FETCH_RETRIES,
    max_bytes: int = 0,
) -> tuple[bool, str, int]:
    """Baixa *url* para *target* via curl (fallback urllib); retorna `(ok, detalhe, bytes)`.

    Com *max_bytes* > 0 o download é truncado nos primeiros N bytes via Range HTTP
    (curl `-r 0-N`) — fontes gigantes são ingeridas parcialmente em vez de abortadas.
    Sem `--compressed` no modo truncado, pois o Range refere-se ao corpo comprimido.
    """
    ensure_parent(target)
    clean_url, auth = extract_auth(url)
    capped = max_bytes if max_bytes and max_bytes > 0 else 0
    curl = shutil.which("curl")
    if curl:
        connect_timeout = max(5, min(20, timeout // 2 or 5))
        cmd = [
            curl,
            "-L",
            "-sS",
            "--retry",
            str(max(0, retries)),
            "--retry-all-errors",
            "--connect-timeout",
            str(connect_timeout),
            "--max-time",
            str(timeout),
            "-A",
            USER_AGENT,
        ]
        if capped:
            cmd += ["-r", f"0-{capped - 1}"]
        else:
            cmd.append("--compressed")
        if auth:
            cmd += ["-H", f"Authorization: {auth}"]
        cmd += [
            clean_url,
            "-o",
            str(target),
            "-w",
            "%{http_code}\t%{size_download}\t%{content_type}",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        if proc.returncode == 0:
            http_code, size_download, content_type = (
                proc.stdout.strip().split("\t") + ["", "", ""]
            )[0:3]
            downloaded = int(size_download or 0)
            truncado = " (truncado)" if capped and downloaded >= capped else ""
            return (
                True,
                f"http={http_code or '200'} type={content_type or 'unknown'}{truncado}",
                downloaded,
            )
        target.unlink(missing_ok=True)
        return False, (proc.stderr or proc.stdout or "curl failed").strip(), 0

    headers = {"User-Agent": USER_AGENT}
    if auth:
        headers["Authorization"] = auth
    if capped:
        headers["Range"] = f"bytes=0-{capped - 1}"
    req = Request(clean_url, headers=headers)
    opener = _build_urllib_opener()
    open_fn = opener.open if opener else urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            data = resp.read(capped) if capped else resp.read()
            target.write_bytes(data)
            truncado = " (truncado)" if capped and len(data) >= capped else ""
            return (
                True,
                f"http={getattr(resp, 'status', 200)} type={resp.headers.get_content_type()}{truncado}",
                len(data),
            )
    except Exception as exc:
        target.unlink(missing_ok=True)
        return False, str(exc), 0


def _memory_available_mib() -> int | None:
    """Memória realmente disponível em MiB, ou ``None`` fora do Linux."""
    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _await_probe_memory_headroom() -> bool:
    """Aguarda folga de memória antes de lançar um decoder; nunca decide o stream.

    Retorna ``False`` apenas quando a espera esgota. O chamador segue com o
    probe mesmo assim: o teto de endereçamento já contém cada processo, e
    inventar ``inválido`` por pressão de memória corromperia o catálogo.
    """
    floor = DEFAULT_FFMPEG_MIN_AVAILABLE_MIB
    if floor <= 0:
        return True
    started = time.monotonic()
    while True:
        available = _memory_available_mib()
        if available is None or available >= floor:
            return True
        if time.monotonic() - started >= DEFAULT_FFMPEG_HEADROOM_WAIT_SECONDS:
            return False
        time.sleep(0.25)


_XMLTV_ROOT_RE = re.compile(rb"<tv(?:\s|>)", re.IGNORECASE)


def _xmltv_payload_prefix(payload: bytes) -> tuple[bytes, bool]:
    """Retorna um prefixo descompactado suficiente para identificar XMLTV."""
    compressed = payload.startswith(b"\x1f\x8b")
    if not compressed:
        return payload[:262144], False
    try:
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        return inflater.decompress(payload, 262144), True
    except zlib.error:
        return b"", True


@pipeline_stage
def validate_epg_sources(
    *,
    timeout: int = DEFAULT_EPG_TIMEOUT,
    workers: int = DEFAULT_EPG_WORKERS,
    max_bytes: int = DEFAULT_EPG_MAX_BYTES,
) -> dict[str, Any]:
    """Testa todas as fontes EPG e exige uma assinatura XMLTV real.

    O relatório nunca persiste URL, autenticação ou erro bruto do downloader.
    Downloads são limitados a um prefixo: a raiz ``<tv>`` fica no início do
    XMLTV, portanto baixar guias inteiros de centenas de MiB não aumenta a
    confiança da validação.
    """
    specs = load_epg_specs()
    timeout = max(1, timeout)
    workers = max(1, workers)
    max_bytes = max(65536, max_bytes)
    active_hashes = {hashlib.sha256(spec.url.encode()).hexdigest() for spec in specs}
    epg_backoff_path = DATA_DIR / "epg-validation-backoff.json"
    raw_backoff = read_json_file(epg_backoff_path, {})
    backoff_state = (
        raw_backoff.get("sources", {}) if isinstance(raw_backoff, dict) else {}
    )
    if not isinstance(backoff_state, dict):
        backoff_state = {}
    apply_backoff = os.environ.get("STREAMWORKS_RUN_KIND", "partial") == "daily"
    now_epoch = time.time()

    def check(index_spec: tuple[int, SourceSpec]) -> dict[str, Any]:
        index, spec = index_spec
        safe_name = spec.name[:120] if "://" not in spec.name else f"epg-{index + 1}"
        source_hash = hashlib.sha256(spec.url.encode()).hexdigest()
        source_state = backoff_state.get(source_hash, {})
        if (
            apply_backoff
            and isinstance(source_state, dict)
            and float(source_state.get("next_retry_at", 0) or 0) > now_epoch
        ):
            return {
                "name": safe_name,
                "status": "backoff",
                "detail": "temporarily_deferred",
                "bytes": 0,
                "compressed": False,
                "source_hash": source_hash,
            }
        if reason := _validate_epg_url(spec.url):
            return {
                "name": safe_name,
                "status": "invalid",
                "detail": f"config_{reason.replace(' ', '_')[:80]}",
                "bytes": 0,
                "compressed": False,
            }
        with tempfile.TemporaryDirectory(prefix="streamworks-epg-") as temp:
            target = Path(temp) / f"epg-{index}.payload"
            ok, _detail, size = download_file(
                spec.url,
                target,
                timeout=timeout,
                retries=1,
                max_bytes=max_bytes,
            )
            if not ok or not target.is_file():
                return {
                    "name": safe_name,
                    "status": "invalid",
                    "detail": "download_failed",
                    "bytes": 0,
                    "compressed": False,
                    "source_hash": source_hash,
                }
            with target.open("rb") as handle:
                payload = handle.read(max_bytes)
        prefix, compressed = _xmltv_payload_prefix(payload)
        valid = bool(_XMLTV_ROOT_RE.search(prefix.lstrip(b"\xef\xbb\xbf\x00\t\r\n ")))
        return {
            "name": safe_name,
            "status": "valid" if valid else "invalid",
            "detail": "xmltv" if valid else "invalid_xmltv_signature",
            "bytes": min(int(size or len(payload)), len(payload)),
            "compressed": compressed,
            "source_hash": source_hash,
        }

    results: list[dict[str, Any]] = []
    if specs:
        with cf.ThreadPoolExecutor(max_workers=min(workers, len(specs))) as pool:
            for checked, row in enumerate(
                pool.map(check, enumerate(specs)),
                start=1,
            ):
                results.append(row)
                if checked == 1 or checked == len(specs) or checked % 10 == 0:
                    valid_so_far = sum(item["status"] == "valid" for item in results)
                    feedback(
                        f"epgs: {checked}/{len(specs)} valid={valid_so_far} "
                        f"invalid={checked - valid_so_far}"
                    )
    next_state: dict[str, dict[str, int | float]] = {}
    for row in results:
        source_hash = str(row.pop("source_hash", ""))
        if not source_hash:
            continue
        previous = backoff_state.get(source_hash, {})
        if row["status"] == "valid":
            continue
        if row["status"] == "backoff" and isinstance(previous, dict):
            next_state[source_hash] = previous
            continue
        failures = (
            int(previous.get("failures", 0) or 0) + 1
            if isinstance(previous, dict)
            else 1
        )
        retry_days = min(
            DEFAULT_EPG_BACKOFF_MAX_DAYS,
            2 ** max(0, failures - DEFAULT_EPG_BACKOFF_FAILURES),
        )
        next_state[source_hash] = {
            "failures": failures,
            "next_retry_at": now_epoch + retry_days * 86400
            if failures >= DEFAULT_EPG_BACKOFF_FAILURES
            else 0,
        }
    atomic_write_json(
        epg_backoff_path,
        {
            "version": 1,
            "sources": {
                key: value for key, value in next_state.items() if key in active_hashes
            },
        },
    )
    results.sort(key=lambda row: str(row["name"]))
    valid_count = sum(row["status"] == "valid" for row in results)
    backoff_count = sum(row["status"] == "backoff" for row in results)
    tested_count = len(results) - backoff_count
    report: dict[str, Any] = {
        "today": today_str(),
        "status": "completed",
        "total": len(specs),
        "tested": tested_count,
        "valid": valid_count,
        "invalid": tested_count - valid_count,
        "backoff": backoff_count,
        "timeout": timeout,
        "workers": workers,
        "max_bytes": max_bytes,
        "results": results,
    }
    attach_run_metadata(report)
    report_dir = REPORTS_DIR / today_str()
    report_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(report_dir / "epg_report.json", report)
    record_run_stage("epgs", report)
    return report


def _split_extinf_body(body: str) -> tuple[str, str]:
    """Separa metadados/título na primeira vírgula fora de aspas."""
    quoted = False
    backslashes = 0
    for index, char in enumerate(body):
        if char == "\\":
            backslashes += 1
            continue
        escaped = backslashes % 2 == 1
        backslashes = 0
        if char == '"' and not escaped:
            quoted = not quoted
        elif char == "," and not quoted:
            return body[:index], body[index + 1 :]
    return body, ""


def _unescape_extinf_attr(value: str) -> str:
    """Reverte apenas escapes que o serializador EXTINF produz."""
    return re.sub(r'\\(["\\])', r"\1", value)


def parse_extinf(line: str) -> tuple[dict[str, str], str]:
    """Parseia linha `#EXTINF` → `(attrs_dict, title)`."""
    body = line[8:] if line.startswith("#EXTINF:") else line
    metadata, title = _split_extinf_body(body)
    attrs = {k: _unescape_extinf_attr(v) for k, v in ATTR_RE.findall(metadata)}
    return attrs, title.strip()


def build_display_name(entry: Entry) -> str:
    """Compõe nome de exibição enriquecido: título • grupo (sem duplicatas).

    O nome da fonte (``disc-sportlive18-readme-raw-001``) já vai no atributo
    ``iptv-source``; no título ele aparecia para quem usa a playlist num player
    externo como parte do nome do canal.
    """
    title = (
        entry.title.strip() or urlparse(entry.url).path.rsplit("/", 1)[-1] or entry.url
    )
    parts = [title]
    group = entry.attrs.get("group-title") or entry.source_group
    # Grupo contido no título não se repete; título vazio só ocorre sem URL.
    if group and group.lower() not in title.lower():
        parts.append(group)
    return " • ".join(part for part in parts if part)


def escape_attr(value: str) -> str:
    """Escapa `\\` e `"` para uso seguro em atributos EXTINF."""
    return value.replace("\\", "\\\\").replace('"', r"\"")


def normalize_tvg_id(tvg_id: str) -> str:
    """Remove sufixos de qualidade (HD, FHD, 4K…) do tvg-id."""
    return TVG_ID_QUALITY_SUFFIX_RE.sub("", tvg_id.strip())


def render_extinf(entry: Entry, rich: bool = False) -> str:
    """Serializa uma Entry em linha `#EXTINF` com atributos ordenados e escapados."""
    attrs = dict(entry.attrs)
    base_title = (
        entry.title.strip() or urlparse(entry.url).path.rsplit("/", 1)[-1] or entry.url
    )
    display = (
        base_title
        if entry.title_rendered
        else (build_display_name(entry) if rich else base_title)
    )
    attrs.setdefault("tvg-name", display)
    attrs.setdefault("group-title", entry.source_group or "sem-grupo")
    attrs.setdefault("iptv-source", entry.source)
    attrs.setdefault("iptv-group", entry.source_group)
    attrs.setdefault("iptv-notes", entry.source_notes[:120])
    if "tvg-id" not in attrs:
        attrs["tvg-id"] = slugify(f"{entry.source}-{base_title}-{entry.source_group}")
    else:
        attrs["tvg-id"] = normalize_tvg_id(attrs["tvg-id"])
    attr_text = " ".join(
        f'{k}="{escape_attr(v)}"' for k, v in sorted(attrs.items()) if v
    )
    return f"#EXTINF:-1 {attr_text},{display}".rstrip()


_PARSE_PROGRESS_EVERY = 100_000  # reportar a cada N entradas em arquivos grandes
_NORMALIZE_PROGRESS_EVERY = 250_000  # idem para o normalize


def _parse_m3u_file(
    path: Path,
    source: SourceSpec | None = None,
    max_entries: int = 0,
) -> list[Entry]:
    source = source or SourceSpec(path.stem, str(path), path.parent.name)
    entries: list[Entry] = []
    pending_meta: list[str] = []
    pending_extinf = ""
    _progress_milestone = _PARSE_PROGRESS_EVERY

    for raw in iter_text_lines(path):
        line = raw.strip("\ufeff\r\n")
        if not line or line == "#EXTM3U":
            continue
        if line.startswith("#EXTINF:"):
            pending_extinf = line
            pending_meta.append(line)
            continue
        if (
            line.startswith("#EXTVLCOPT")
            or line.startswith("#KODIPROP")
            or line.startswith("#EXTGRP")
        ):
            pending_meta.append(line)
            continue
        if line.startswith("#"):
            pending_meta.append(line)
            continue
        if URL_RE.match(line):
            line, url_meta = split_playback_url(line)
            pending_meta.extend(url_meta)
            attrs, title = parse_extinf(pending_extinf)
            if not title:
                title = urlparse(line).path.rsplit("/", 1)[-1] or line
            derived_source = attrs.get("iptv-source") or source.name
            derived_group = (
                attrs.get("iptv-group") or attrs.get("group-title") or source.group
            )
            derived_notes = attrs.get("iptv-notes") or source.notes
            entries.append(
                Entry(
                    source=derived_source,
                    source_url=source.url,
                    source_group=derived_group,
                    source_notes=derived_notes,
                    url=line,
                    title=title,
                    attrs=attrs,
                    extra=[m for m in pending_meta if m != pending_extinf],
                    raw_extinf=pending_extinf,
                )
            )
            pending_meta = []
            pending_extinf = ""
            n = len(entries)
            if n == _progress_milestone:
                feedback(f"parse: {path.name} \u2014 {n:,} entradas lidas...")
                _progress_milestone += _PARSE_PROGRESS_EVERY
            if max_entries > 0 and n >= max_entries:
                break
        else:
            pending_meta = []
            pending_extinf = ""
    return entries


def _iter_m3u_file(
    path: Path,
    source: SourceSpec | None = None,
) -> Generator[Entry, None, None]:
    """Gerador: itera entries de um arquivo M3U sem carregar tudo em memória."""
    source = source or SourceSpec(path.stem, str(path), path.parent.name)
    pending_meta: list[str] = []
    pending_extinf = ""

    for raw in iter_text_lines(path):
        line = raw.strip("﻿\r\n")
        if not line or line == "#EXTM3U":
            continue
        if line.startswith("#EXTINF:"):
            pending_extinf = line
            pending_meta.append(line)
            continue
        if (
            line.startswith("#EXTVLCOPT")
            or line.startswith("#KODIPROP")
            or line.startswith("#EXTGRP")
        ):
            pending_meta.append(line)
            continue
        if line.startswith("#"):
            pending_meta.append(line)
            continue
        if URL_RE.match(line):
            line, url_meta = split_playback_url(line)
            pending_meta.extend(url_meta)
            attrs, title = parse_extinf(pending_extinf)
            if not title:
                title = urlparse(line).path.rsplit("/", 1)[-1] or line
            derived_source = attrs.get("iptv-source") or source.name
            derived_group = (
                attrs.get("iptv-group") or attrs.get("group-title") or source.group
            )
            derived_notes = attrs.get("iptv-notes") or source.notes
            yield Entry(
                source=derived_source,
                source_url=source.url,
                source_group=derived_group,
                source_notes=derived_notes,
                url=line,
                title=title,
                attrs=attrs,
                extra=[m for m in pending_meta if m != pending_extinf],
                raw_extinf=pending_extinf,
            )
            pending_meta = []
            pending_extinf = ""
        else:
            pending_meta = []
            pending_extinf = ""


def iter_playlist_file(
    path: Path,
    source: SourceSpec | None = None,
) -> Generator[Entry, None, None]:
    """Dispatcher gerador: detecta formato e itera entries sem carregar em memória."""
    fmt = detect_playlist_format(path)
    src = source or SourceSpec(path.stem, str(path), path.parent.name)
    if fmt == "xspf":
        yield from parse_xspf(path, src)
        return
    if fmt == "pls":
        yield from parse_pls(path, src)
        return
    yield from _iter_m3u_file(path, src)


def _make_entry(
    source: SourceSpec, url: str, title: str, attrs: dict[str, str] | None = None
) -> Entry:
    return Entry(
        source=source.name,
        source_url=source.url,
        source_group=source.group,
        source_notes=source.notes,
        url=url,
        title=title or urlparse(url).path.rsplit("/", 1)[-1] or url,
        attrs=dict(attrs or {}),
        extra=[],
        raw_extinf="",
    )


def parse_xspf(path: Path, source: SourceSpec) -> list[Entry]:
    """Parseia playlist XSPF (XML Shareable Playlist Format) para lista de Entry."""
    try:
        tree = ET.parse(path)
    except ET.ParseError as exc:
        feedback(f"parse_xspf: falha ao parsear {path}: {exc}", level="warn")
        return []
    root = tree.getroot()
    # Namespace XSPF (versão 0 ou 1)
    ns_match = re.match(r"\{([^}]+)\}", root.tag or "")
    ns = f"{{{ns_match.group(1)}}}" if ns_match else ""
    entries: list[Entry] = []
    for track in root.iter(f"{ns}track"):
        location = track.findtext(f"{ns}location") or ""
        if not location or not URL_RE.match(location):
            continue
        title = (track.findtext(f"{ns}title") or "").strip()
        image = track.findtext(f"{ns}image") or ""
        creator = track.findtext(f"{ns}creator") or ""
        attrs: dict[str, str] = {}
        if image:
            attrs["tvg-logo"] = image
        if creator:
            attrs["tvg-name"] = creator
        entries.append(_make_entry(source, location, title or creator, attrs))
    return entries


def parse_pls(path: Path, source: SourceSpec) -> list[Entry]:
    """Parseia playlist PLS (formato INI usado por Winamp/VLC)."""
    import configparser

    cfg = configparser.RawConfigParser()
    try:
        cfg.read_string(path.read_text(encoding="utf-8", errors="replace"))
    except Exception as exc:
        feedback(f"parse_pls: falha ao ler {path}: {exc}", level="warn")
        return []
    if not cfg.has_section("playlist"):
        return []
    entries: list[Entry] = []
    count = cfg.getint("playlist", "numberofentries", fallback=0)
    if count == 0:
        # Fallback: achar chaves File<N> manualmente
        keys = [k for k in cfg.options("playlist") if k.startswith("file")]
        count = len(keys)
    for i in range(1, min(count, 1000) + 1):
        url = cfg.get("playlist", f"file{i}", fallback="").strip()
        if not url:
            break
        if not URL_RE.match(url):
            continue
        title = cfg.get("playlist", f"title{i}", fallback="").strip()
        entries.append(_make_entry(source, url, title))
    return entries


def detect_playlist_format(path: Path) -> str:
    """Retorna 'm3u', 'xspf' ou 'pls' baseado no conteúdo e extensão."""
    ext = path.suffix.lower()
    if ext == ".xspf":
        return "xspf"
    if ext == ".pls":
        return "pls"
    # Inspeciona as primeiras linhas não vazias
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                if line.startswith("<"):
                    return "xspf"
                if line.lower() == "[playlist]":
                    return "pls"
                return "m3u"
    except OSError:
        pass
    return "m3u"


def parse_playlist_file(
    path: Path,
    source: SourceSpec | None = None,
    max_entries: int = 0,
) -> list[Entry]:
    """Parseia playlist detectando formato (M3U / XSPF / PLS) → lista de Entry."""
    fmt = detect_playlist_format(path)
    if fmt == "xspf":
        return parse_xspf(
            path, source or SourceSpec(path.stem, str(path), path.parent.name)
        )
    if fmt == "pls":
        return parse_pls(
            path, source or SourceSpec(path.stem, str(path), path.parent.name)
        )
    return _parse_m3u_file(path, source, max_entries=max_entries)


def entry_text_blob(entry: Entry) -> str:
    """Concatena todos os campos textuais da Entry em minúsculas para busca/filtro."""
    return " \n".join(
        [
            entry.source,
            entry.source_url,
            entry.source_group,
            entry.source_notes,
            entry.title,
            entry.url,
            entry.raw_extinf,
            " ".join(entry.extra),
            " ".join(f"{k}={v}" for k, v in sorted(entry.attrs.items())),
        ]
    ).lower()


def load_profiles() -> list[dict[str, Any]]:
    """Carrega `config/profiles.json`; retorna lista de dicts com campo `slug`."""
    profiles_file = CONFIG_DIR / "profiles.json"
    data = read_json_file(profiles_file, [])
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict) and item.get("slug")]


def match_tokens(text: str, tokens: list[str]) -> bool:
    if not tokens:
        return True
    return any(token.lower() in text for token in tokens)


def entry_host(entry: Entry) -> str:
    """Retorna o hostname da URL da Entry (vazio em caso de erro de parse)."""
    try:
        from urllib.parse import urlparse

        return (urlparse(entry.url).hostname or "").lower()
    except Exception:
        return ""


def profile_matches(
    entry: Entry,
    profile: Mapping[str, Any],
    aliases: Mapping[str, AbstractSet[str]] | None = None,
) -> bool:
    """Retorna True se a Entry satisfaz todos os critérios do perfil (sources/groups/hosts/include/exclude/languages/regions).

    ``aliases`` (URL -> fontes) faz o filtro ``sources`` aceitar qualquer fonte
    que também entregou o stream, não só o representante escolhido no merge.
    """
    text = entry_text_blob(entry)
    sources = {item.lower() for item in profile.get("sources", [])}
    groups = {item.lower() for item in profile.get("groups", [])}
    hosts = {item.lower() for item in profile.get("hosts", [])}
    include = [item.lower() for item in profile.get("include", [])]
    exclude = [item.lower() for item in profile.get("exclude", [])]
    languages = {item.lower() for item in profile.get("languages", [])}
    regions = {item.lower() for item in profile.get("regions", [])}

    if sources and entry.source.lower() not in sources:
        alternatives = (aliases or {}).get(entry.url, ())
        if not any(name.lower() in sources for name in alternatives):
            return False
    if groups and entry.source_group.lower() not in groups:
        return False
    if hosts and entry_host(entry) not in hosts:
        return False
    if include and not match_tokens(text, include):
        return False
    if exclude and any(token in text for token in exclude):
        return False
    if languages:
        entry_lang = entry.attrs.get("tvg-language", "").lower()
        if not any(lang in entry_lang for lang in languages):
            return False
    if regions:
        entry_region = entry.attrs.get("tvg-country", "").lower()
        if not any(reg in entry_region for reg in regions):
            return False
    return True


#: Critérios de ``profile_matches``; um perfil sem nenhum deles casa tudo.
_PROFILE_LEGACY_KEYS = ("sources", "groups", "hosts", "include", "languages", "regions")
_CLASSIFIED_KEYS = {"genres": "genre", "countries": "country", "languages": "language"}


def profile_category(entry: Entry) -> Category:
    """Classificação do catálogo (país, idioma, gênero) para recortar perfis.

    O M3U publicado não carrega o país inferido (só 27% das entradas têm
    ``tvg-country``), então recortar por ``tvg-country`` deixava "Brasil -
    Esportes" com uma fração do que o Hub mostra. A mesma ``classify_category``
    da normalização reconstrói país e gênero a partir de curadoria, título,
    sufixo do ``tvg-id``, grupo e fonte.
    """
    group = " ".join(
        value
        for value in (
            str(entry.attrs.get("group-title", "")),
            str(entry.attrs.get("iptv-group-raw", "")),
        )
        if value
    )
    return classify_category(
        entry.title,
        entry.attrs,
        source_group_raw=group,
        source=entry.source,
        url=entry.url,
    )


def classified_matches(category: Category, spec: Mapping[str, Any]) -> bool:
    """``classified`` do perfil: cada chave presente precisa casar (E lógico).

    ``genres``/``countries``/``languages`` usam os códigos de
    ``classify_category`` (``sports``, ``br``...). Sem nenhuma dessas chaves o
    recorte é vazio, nunca "tudo".
    """
    used = False
    for key, attr_name in _CLASSIFIED_KEYS.items():
        wanted = {str(item).casefold() for item in spec.get(key, []) if str(item)}
        if not wanted:
            continue
        used = True
        if str(getattr(category, attr_name, "")).casefold() not in wanted:
            return False
    excluded = {str(item).casefold() for item in spec.get("exclude_genres", [])}
    if category.genre.casefold() in excluded:
        return False
    return used


def profile_accepts(
    entry: Entry,
    profile: Mapping[str, Any],
    aliases: Mapping[str, AbstractSet[str]] | None = None,
    category: Category | None = None,
) -> bool:
    """Critérios legados (``profile_matches``) OU recorte ``classified``.

    ``classified`` só amplia: a curadoria por fonte continua valendo, e o Hub,
    que lê os mesmos perfis, ignora a chave. ``exclude`` vale para os dois.
    """
    spec = profile.get("classified")
    if isinstance(spec, Mapping) and spec:
        exclude = [str(item).lower() for item in profile.get("exclude", [])]
        excluded = bool(exclude) and any(
            token in entry_text_blob(entry) for token in exclude
        )
        if not excluded and category is not None and classified_matches(category, spec):
            return True
        if not any(profile.get(key) for key in _PROFILE_LEGACY_KEYS):
            return False
    return profile_matches(entry, profile, aliases)


def entries_to_cards(entries: list[Entry], limit: int = 3000) -> list[dict[str, str]]:
    """Converte lista de Entry em dicts JSON-serializáveis para o dashboard/payload."""
    cards: list[dict[str, str]] = []
    for entry in entries[:limit]:
        cards.append(
            {
                "display": build_display_name(entry),
                "title": entry.title,
                "group": entry.source_group,
                "source": entry.source,
                "host": entry_host(entry),
                "url": entry.url,
                "logo": entry.attrs.get("tvg-logo", ""),
                "tvg_id": entry.attrs.get("tvg-id", ""),
                "tvg_name": entry.attrs.get("tvg-name", ""),
                "language": entry.attrs.get("tvg-language", ""),
                "country": entry.attrs.get("tvg-country", ""),
            }
        )
    return cards


def iter_playlist_files(root: Path) -> Iterable[Path]:
    """Itera recursivamente todos os `.m3u` dentro de *root*, ordenados por path."""
    yield from sorted(p for p in root.rglob("*.m3u") if p.is_file())


def _write_playlist_header(
    fh: Any,
    title: str,
    subtitle: str,
    extra_comments: list[str] | None = None,
    epg_groups: Iterable[str] | None = None,
) -> None:
    epg_urls = load_epg_urls(epg_groups, publishable=True)
    if epg_urls:
        epg_attr = ",".join(epg_urls)
        fh.write(f'#EXTM3U url-tvg="{epg_attr}" x-tvg-url="{epg_attr}"\n')
    else:
        fh.write("#EXTM3U\n")
    fh.write(f"# GENERATED: {now_iso()}\n")
    if (run := current_pipeline_run()) is not None:
        fh.write(f"# RUN_ID: {run.run_id}\n")
    fh.write(f"# TITLE: {title}\n")
    fh.write(f"# SUBTITLE: {subtitle}\n")
    for epg_url in epg_urls:
        fh.write(f"# EPG: {epg_url}\n")
    for comment in extra_comments or []:
        fh.write(f"# {comment}\n")
    fh.write("\n")


def _write_playlist_entry(
    fh: Any, entry: Entry, *, rich_titles: bool, current_section: str | None
) -> str:
    """Grava uma entrada; devolve a seção corrente para a próxima chamada."""
    section = f"{entry.source_group} / {entry.source}"
    if section != current_section:
        fh.write(f"# === {section} ===\n")
    playback_meta = [
        meta
        for meta in entry.extra
        if meta.startswith(("#EXTVLCOPT", "#KODIPROP", "#EXTGRP"))
    ]
    for meta in entry.extra:
        if not meta.startswith(("#EXTINF:", "#EXTVLCOPT", "#KODIPROP", "#EXTGRP")):
            fh.write(f"{meta}\n")
    fh.write((entry.catalog_extinf or render_extinf(entry, rich=rich_titles)) + "\n")
    # VLC/Kodi associam opções ao item quando ficam entre EXTINF e URL.
    for meta in playback_meta:
        fh.write(f"{meta}\n")
    fh.write(entry.url + "\n\n")
    return section


@observed_operation("playlist.serialize")
def write_playlist(
    path: Path,
    entries: Iterable[Entry],
    title: str,
    subtitle: str,
    rich_titles: bool = False,
    extra_comments: list[str] | None = None,
    epg_groups: Iterable[str] | None = None,
) -> None:
    """Serializa lista M3U, opcionalmente limitando os grupos EPG do cabeçalho."""
    ensure_parent(path)
    with path.open("w", encoding="utf-8") as fh:
        _write_playlist_header(fh, title, subtitle, extra_comments, epg_groups)
        current_section: str | None = None
        ordinal = 0
        for ordinal, entry in enumerate(entries, 1):
            current_section = _write_playlist_entry(
                fh, entry, rich_titles=rich_titles, current_section=current_section
            )
            if ordinal == 1 or ordinal % 1000 == 0:
                advance_run_progress(ordinal)
        advance_run_progress(ordinal, ordinal)


_DISCOVER_CACHE_TTL = int(os.environ.get("IPTV_DISCOVER_CACHE_TTL", "86400"))
_DISCOVER_WORKERS = int(os.environ.get("IPTV_DISCOVER_WORKERS", "8"))
# O índice oficial do iptv-org sozinho já saturava o teto de 500 links por seed
# (raw_links=500, found=499 em 2026-07-25), ou seja, a descoberta vinha sendo
# truncada. Cada link virou candidato a fonte, não a stream: o custo real fica
# no fetch, que tem os próprios limites.
# Medição em produção com teto 3.000: quatro índices do iptv-org saturaram,
# mas produziram zero links novos porque a seed principal já os cobria. Manter
# 1.500 preserva as 1.473 fontes encontradas e evita trabalho duplicado.
DEFAULT_DISCOVER_MAX_LINKS = int(os.environ.get("IPTV_DISCOVER_MAX_LINKS", "1500"))

# --------------------------------------------------------------------------- #
# Descoberta FAST direta via API (canais gratuitos ad-supported)
#
# Em vez de depender de repos de terceiros que morrem, gera M3U próprio direto
# das APIs públicas dos serviços FAST. A saída é escrita na mesma árvore que o
# fetch produz (data/raw/<data>/<grupo>/), então o merge subsequente já a inclui.
# --------------------------------------------------------------------------- #
_PLUTO_BOOT_URL = "https://boot.pluto.tv/v4/start"


def _pluto_boot(timeout: int = 25) -> dict:
    """Inicia uma sessão Pluto TV e retorna o JSON de boot (servers, token, params).

    A região é inferida pelo IP de saída (útil com proxy/Tor num país-alvo).
    """
    query = urlencode(
        {
            "appName": "web",
            "appVersion": "7",
            "deviceVersion": "120",
            "deviceModel": "web",
            "deviceMake": "chrome",
            "deviceType": "web",
            "clientID": str(uuid.uuid4()),
            "clientModelNumber": "1",
            "serverSideAds": "false",
        }
    )
    return json.loads(http_text(f"{_PLUTO_BOOT_URL}?{query}", timeout=max(10, timeout)))


def fetch_fast_pluto(limit: int = 0, out_root: Path | None = None) -> dict:
    """Gera um M3U dos canais FAST do Pluto TV e escreve em data/raw/<data>/fast-pluto/.

    Retorna dict com contagem, país detectado e caminho de saída. As URLs HLS são
    montadas com os `stitcherParams` da sessão (menos `serverSideAds`, que o
    stitcher rejeita duplicado). Reexecutar sobrescreve o arquivo do dia.
    """
    boot = _pluto_boot()
    servers = boot.get("servers", {})
    stitcher = servers.get("stitcher", "")
    channels_srv = servers.get("channels", "")
    token = boot.get("sessionToken", "")
    if not (stitcher and channels_srv and token):
        raise RuntimeError("pluto boot incompleto (sem stitcher/channels/token)")
    # stitcherParams sem serverSideAds (duplicaria o header do stitcher → HTTP 400)
    param_pairs = [
        (k, v)
        for k, v in parse_qsl(boot.get("stitcherParams", ""), keep_blank_values=True)
        if k != "serverSideAds"
    ]
    params = urlencode(param_pairs)
    country = dict(param_pairs).get("country", "??")

    guide = http_text(
        f"{channels_srv}/v2/guide/channels?offset=0&limit=1000&sort=number:asc",
        timeout=30,
        extra_headers={"Authorization": f"Bearer {token}"},
    )
    # o endpoint às vezes responde {"data": [...]}, às vezes uma lista direta
    payload = json.loads(guide)
    channels = payload.get("data", []) if isinstance(payload, dict) else payload
    channels = [c for c in channels if isinstance(c, dict)]

    out_root = out_root or (RAW_DIR / today_str())
    out_dir = out_root / "fast-pluto"
    out_path = out_dir / f"pluto_{country.lower()}.m3u"
    ensure_parent(out_path)

    written = 0
    lines = ["#EXTM3U"]
    for ch in channels:
        if limit and written >= limit:
            break
        path = (ch.get("stitched") or {}).get("path")
        if not path:
            continue
        name = ch.get("name") or ch.get("slug") or "Pluto"
        number = ch.get("number", "")
        logo = ""
        for img in ch.get("images", []) or []:
            if isinstance(img, dict) and img.get("type") in {"colorLogoPNG", "logo"}:
                logo = img.get("url", "")
                break
        tvg_id = f"{ch.get('slug', '')}.plutotv"
        url = f"{stitcher}{path}?{params}"
        lines.append(
            f'#EXTINF:-1 tvg-id="{tvg_id}" tvg-name="{name}" '
            f'tvg-logo="{logo}" tvg-chno="{number}" '
            f'group-title="Pluto TV {country}",{name}'
        )
        lines.append(url)
        written += 1

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    feedback(f"discover-fast pluto: {written} canais ({country}) → {out_path}")
    return {
        "provider": "pluto",
        "country": country,
        "channels": written,
        "output": str(out_path),
    }


def _discover_fetch_seed(
    seed: SourceSpec,
    allowlist: list[str],
    out_dir: Path,
    cache_dir: Path,
) -> tuple[SourceSpec, str | None, str | None]:
    """Faz download de uma seed e retorna (seed, texto_da_pagina, mensagem_de_erro)."""
    if not host_allowed(urlparse(seed.url).netloc, allowlist):
        return seed, None, "host fora da allowlist"

    slug = slugify(seed.name)
    cache_file = cache_dir / f"{slug}.html"
    cache_meta = cache_dir / f"{slug}.meta"

    if _DISCOVER_CACHE_TTL > 0 and cache_file.exists() and cache_meta.exists():
        try:
            cached_at = float(cache_meta.read_text(encoding="utf-8").strip())
            if time.time() - cached_at < _DISCOVER_CACHE_TTL:
                page = cache_file.read_text(encoding="utf-8")
                return seed, page, None
        except (OSError, ValueError):
            pass

    try:
        page = http_text(seed.url, timeout=60)
    except Exception as exc:
        return seed, None, str(exc)

    try:
        cache_file.write_text(page, encoding="utf-8")
        cache_meta.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass

    (out_dir / f"{slug}.html").write_text(page, encoding="utf-8")
    return seed, page, None


_GITHUB_BLOB_RE = re.compile(
    r"^https?://github\.com/([^/]+/[^/]+)/blob/(.+)$", re.IGNORECASE
)


def _discover_normalize_url(url: str) -> str:
    """Converte link de página do GitHub na URL crua equivalente.

    `github.com/<dono>/<repo>/blob/<ref>/<arquivo>` devolve HTML, nunca a
    playlist. Sem essa conversão a fonte descoberta falha em toda rodada.
    """
    match = _GITHUB_BLOB_RE.match(url)
    if not match:
        return url
    return f"https://raw.githubusercontent.com/{match.group(1)}/{match.group(2)}"


def _discover_extract_links(
    seed: SourceSpec,
    page: str,
    max_links: int,
    allowlist: list[str],
) -> tuple[set[str], int]:
    """Extrai URLs de playlist de uma página HTML."""
    page = html.unescape(page)
    found: set[str] = set()
    for match in DISCOVERY_RE.finditer(page):
        # O padrão termina na extensão (ou query), então o ``rstrip`` nunca
        # esvazia o candidato.
        candidate = match.group(0).rstrip(').,;]}">')
        found.add(_discover_normalize_url(candidate))
    for href in HREF_RE.findall(page):
        absolute = urljoin(seed.url, href)
        if re.search(r"\.(?:m3u8?|pls)(?:\?|$)", absolute, re.I):
            found.add(_discover_normalize_url(absolute))
    if len(found) > max_links:
        found = set(sorted(found)[:max_links])

    valid: set[str] = set()
    for url in found:
        parsed = urlparse(url)
        if not parsed.scheme.startswith("http"):
            continue
        if not host_allowed(parsed.netloc, allowlist):
            continue
        lowered = unquote(url).casefold()
        path_lowered = unquote(parsed.path).casefold()
        if "/xxx.m3u" in lowered or "nsfw" in lowered:
            continue
        # README/índices frequentemente publicam templates, não arquivos. Eles
        # têm extensão válida e antes viravam fetch 404 garantido em todo run.
        if re.search(r"[<>{}\[\]]", path_lowered) or re.search(
            r"(?:^|/)(?:filename|country)(?:\.(?:m3u8?|pls)|/|$)", path_lowered
        ):
            continue
        valid.add(url)
    return valid, len(found)


@pipeline_stage
def discover_sources(
    max_links: int = DEFAULT_DISCOVER_MAX_LINKS, workers: int = _DISCOVER_WORKERS
) -> dict:
    """Crawla seeds em paralelo, extrai URLs M3U e salva em `data/discovered/<data>/`."""
    today = report_date_str()
    out_dir = DISCOVERY_DIR / today
    cache_dir = DISCOVERY_DIR / "_cache"
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    allowlist = load_allowlist()
    seeds = load_seed_specs()
    latest = DISCOVERY_DIR / "latest"
    latest_file = latest / "discovered_sources.txt"
    previous_by_seed: dict[str, list[SourceSpec]] = {}
    if latest_file.exists():
        for previous in load_specs(latest_file):
            marker = previous.notes.split(";", 1)[0]
            if marker.startswith("seed="):
                previous_by_seed.setdefault(marker.removeprefix("seed="), []).append(
                    previous
                )
    workers = max(1, workers)
    feedback(
        f"discover: iniciando com {len(seeds)} seeds "
        f"workers={workers} cache_ttl={_DISCOVER_CACHE_TTL}s"
    )

    discovered: dict[str, SourceSpec] = {}
    manifest: list[dict[str, object]] = []
    preserved_from_previous = 0

    def preserve_failed_seed(seed: SourceSpec) -> int:
        """Mantém candidatos da seed indisponível até ela voltar a responder."""
        nonlocal preserved_from_previous
        preserved = 0
        for previous in previous_by_seed.get(seed.name, []):
            if previous.url in discovered:
                continue
            discovered[previous.url] = previous
            preserved += 1
        preserved_from_previous += preserved
        return preserved

    # O download continua paralelo, mas a atribuição de nome/grupo acontece na
    # ordem estável de ``discovery_seeds.txt``. Antes, a primeira thread a
    # terminar ganhava URLs duplicadas; a mesma URL trocava de nome entre runs,
    # zerando backoff, histórico e proveniência.
    outcomes: list[tuple[SourceSpec, str | None, str | None] | None] = [None] * len(
        seeds
    )
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_discover_fetch_seed, seed, allowlist, out_dir, cache_dir): idx
            for idx, seed in enumerate(seeds)
        }
        for fut in cf.as_completed(futures):
            idx = futures[fut]
            seed = seeds[idx]
            try:
                outcomes[idx] = fut.result()
            except Exception as exc:  # uma seed não pode abortar toda a descoberta
                outcomes[idx] = (seed, None, f"{type(exc).__name__}: {exc}")

    for done_count, outcome in enumerate(outcomes, 1):
        assert outcome is not None
        seed, page, error = outcome
        if error == "host fora da allowlist":
            manifest.append(
                {
                    "seed": seed.name,
                    "url": seed.url,
                    "status": "skipped",
                    "detail": error,
                    "found": 0,
                }
            )
            feedback(
                f"discover: [{done_count}/{len(seeds)}] {seed.name} ignorado (allowlist)"
            )
            continue
        if error is not None:
            preserved = preserve_failed_seed(seed)
            manifest.append(
                {
                    "seed": seed.name,
                    "url": seed.url,
                    "status": "fail",
                    "detail": error,
                    "found": 0,
                    "preserved": preserved,
                }
            )
            feedback(
                f"discover: [{done_count}/{len(seeds)}] {seed.name} falhou: {error}",
                level="warn",
            )
            continue

        assert page is not None
        valid_urls, raw_count = _discover_extract_links(
            seed, page, max_links, allowlist
        )
        added = 0
        for idx, url in enumerate(sorted(valid_urls), 1):
            if url in discovered:
                continue
            discovered[url] = SourceSpec(
                name=f"disc_{slugify(seed.name)}_{idx:03d}",
                url=url,
                group=seed.group or "discovered",
                notes=f"seed={seed.name};host={urlparse(url).netloc}",
                mode="fetch",
            )
            added += 1

        manifest.append(
            {
                "seed": seed.name,
                "url": seed.url,
                "status": "ok",
                "raw_links": raw_count,
                "found": added,
            }
        )
        feedback(
            f"discover: [{done_count}/{len(seeds)}] {seed.name} "
            f"links_brutos={raw_count} novos={added}"
        )

    discovered_file = out_dir / "discovered_sources.txt"
    with discovered_file.open("w", encoding="utf-8") as fh:
        fh.write("# name|url|group|notes|mode\n")
        for spec in sorted(discovered.values(), key=lambda s: (s.group, s.name, s.url)):
            fh.write(f"{spec.name}|{spec.url}|{spec.group}|{spec.notes}|{spec.mode}\n")

    latest.mkdir(parents=True, exist_ok=True)
    latest_updated = bool(discovered) or not latest_file.exists()
    if latest_updated:
        latest_file.write_text(
            discovered_file.read_text(encoding="utf-8"), encoding="utf-8"
        )
    else:
        feedback(
            "discover: nenhuma fonte encontrada; preservando último inventário "
            "não vazio em data/discovered/latest",
            level="warn",
        )
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    feedback(
        f"discover: concluido seeds={len(seeds)} descobertos={len(discovered)} "
        f"output={discovered_file}"
    )
    summary = attach_run_metadata(
        {
            "today": today,
            "seeds": len(seeds),
            "discovered": len(discovered),
            "latest_updated": latest_updated,
            "preserved_from_previous": preserved_from_previous,
            "output": str(discovered_file),
        }
    )
    record_run_stage("discover", summary)
    return summary


_ERROR_PAGE_MARKERS = (
    "<!doctype html",
    "<html",
    "404 not found",
    "page not found",
    "<b>warning</b>",
    "<b>fatal error</b>",
    "internal server error",
    "access denied",
)


def _looks_like_error_page(path: Path, sample_bytes: int = 4096) -> str | None:
    """Detecta se o arquivo baixado e uma pagina de erro HTML/PHP, nao uma playlist.

    O discover crawla URLs que podem ter saido do ar; sem essa checagem, paginas
    de erro (404 do GitHub Pages, warning de PHP, etc.) sao tratadas como XSPF
    por `detect_playlist_format` (qualquer conteudo iniciando com "<" cai nesse
    ramo), gerando falhas de parse e lixo silencioso no master.m3u.
    """
    try:
        with path.open("rb") as fh:
            sample = fh.read(sample_bytes).decode("utf-8", errors="ignore").lower()
    except OSError:
        return None
    stripped = sample.lstrip()
    if "#extm3u" in sample:
        return None
    if stripped.startswith("<?xml") and (
        "<playlist" in sample or "<tracklist" in sample
    ):
        return None
    if stripped.startswith("[playlist]"):
        return None
    for marker in _ERROR_PAGE_MARKERS:
        if marker in sample:
            return marker
    return None


def _dedup_fetch_manifest(
    manifest: list[dict[str, object]],
) -> dict[str, object]:
    """Remove do disco arquivos raw byte-idênticos baixados no mesmo run.

    Espelhos descobertos do mesmo upstream (ex.: centenas de disc-* da mesma
    PLAYLISTS.md) chegam idênticos: 59% dos bytes do fetch de 2026-09-08 não
    geravam nenhuma entrada única no merge. O vencedor por hash é o menor nome
    de fonte, replicando exato o desempate do rank no merge — merge/validate
    produzem resultado idêntico com menos parse e menos disco. Perdedores
    mantêm status ok (sem backoff indevido) e apontam para o arquivo vencedor.
    """
    groups: dict[str, list[dict[str, object]]] = {}
    for item in manifest:
        if item.get("status") != "ok":
            continue
        path = Path(str(item.get("file") or ""))
        if not path.is_file():
            continue
        try:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1048576), b""):
                    digest.update(chunk)
        except OSError:
            continue
        item["sha256"] = digest.hexdigest()
        groups.setdefault(digest.hexdigest(), []).append(item)
    skipped = 0
    saved = 0
    group_rows: list[dict[str, object]] = []
    for items in groups.values():
        if len(items) < 2:
            continue
        ordered = sorted(
            items,
            key=lambda it: (
                str(it.get("name", "")).casefold(),
                str(it.get("file", "")),
            ),
        )
        winner = ordered[0]
        winner_path = Path(str(winner.get("file") or "")).resolve()
        dup_names: list[str] = []
        for loser in ordered[1:]:
            loser_path = Path(str(loser.get("file") or ""))
            try:
                if loser_path.resolve() == winner_path:
                    continue
                size = loser_path.stat().st_size
            except OSError:
                continue
            try:
                loser_path.unlink()
            except OSError:
                continue
            loser["file"] = winner["file"]
            loser["detail"] = (
                f"{loser.get('detail', '')} | duplicate_of={winner.get('name')} "
                f"({size} B reaproveitados)"
            )
            dup_names.append(str(loser.get("name", "")))
            skipped += 1
            saved += size
        if dup_names:
            group_rows.append(
                {
                    "winner": winner.get("name"),
                    "duplicates": dup_names[:20],
                    "duplicate_count": len(dup_names),
                }
            )
    return {
        "duplicate_files_skipped": skipped,
        "duplicate_bytes_saved": saved,
        "duplicate_groups": group_rows[:25],
    }


def fetch_one_source(
    spec: SourceSpec,
    out_dir: Path,
    timeout: int,
    limiter: HostRateLimiter | None = None,
    max_bytes: int = DEFAULT_FETCH_MAX_BYTES,
) -> dict[str, object]:
    """Baixa uma fonte e salva em *out_dir*; retorna dict com status, bytes e linhas."""
    target = out_dir / slugify(spec.group) / f"{slugify(spec.name)}.m3u"
    if limiter:
        with limiter.borrow(spec.url):
            ok, detail, size = download_file(
                spec.url, target, timeout=timeout, max_bytes=max_bytes
            )
    else:
        ok, detail, size = download_file(
            spec.url, target, timeout=timeout, max_bytes=max_bytes
        )

    return _fetch_manifest_entry(spec, target, ok, detail, size)


def _looks_like_hls_manifest(path: Path, sample_bytes: int = 262_144) -> bool:
    """Distingue um stream HLS direto de uma lista IPTV de canais."""
    try:
        with path.open("rb") as handle:
            sample = handle.read(sample_bytes).decode("utf-8", errors="ignore")
    except OSError:
        return False
    # Há listas IPTV com uma diretiva HLS no meio de centenas de canais.
    # EXTINF também descreve segmentos HLS, mas nestes a duração não é
    # negativa e não há atributos de canal antes da vírgula.
    hls = False
    for raw in sample.splitlines():
        line = raw.lstrip()
        if line.startswith(("#EXT-X-TARGETDURATION:", "#EXT-X-STREAM-INF:")):
            hls = True
        elif line.startswith("#EXTINF:") and re.match(
            r"#EXTINF:\s*(?:-\d|[^,]*\s(?:tvg-\w+|group-title)\s*=)", line, re.I
        ):
            return False
    return hls


def _looks_like_playlist_content(path: Path, sample_bytes: int = 262_144) -> bool:
    """Aceita M3U/XSPF/PLS e listas simples; rejeita texto 200 sem streams."""
    try:
        with path.open("rb") as handle:
            sample = handle.read(sample_bytes).decode("utf-8", errors="ignore")
    except OSError:
        return False
    lowered = sample.lstrip().casefold()
    if "#extm3u" in lowered or lowered.startswith("[playlist]"):
        return True
    if lowered.startswith("<?xml") and (
        "<playlist" in lowered or "<tracklist" in lowered
    ):
        return True
    return any(URL_RE.match(line.strip()) for line in sample.splitlines())


def _playlist_without_entries(path: Path, sample_bytes: int = 262_144) -> bool:
    """M3U que só traz o cabeçalho e comentários, sem nenhuma entrada.

    Em 2026-12-15 uma fonte de 109 mil entradas passou a responder só
    ``#EXTM3U``: o fetch contava isso como sucesso, o cache do dia anterior
    não entrava e o daily publicou 85% menos streams. Arquivo maior que a
    amostra nunca é tratado como vazio.
    """
    try:
        with path.open("rb") as handle:
            sample = handle.read(sample_bytes + 1)
    except OSError:
        return False
    if len(sample) > sample_bytes:
        return False
    text = sample.decode("utf-8", errors="ignore")
    if "#extm3u" not in text.casefold():
        return False
    return not any(
        line.strip() and not line.lstrip().startswith("#") for line in text.splitlines()
    )


def _materialize_direct_hls_source(spec: SourceSpec, target: Path) -> None:
    """Transforma a URL HLS descoberta em uma fonte IPTV de uma entrada.

    Analisar o manifesto baixado como lista de canais produzia zero entradas
    (segmentos normalmente são relativos) ou, pior, publicava variantes/segmentos
    internos. O stream correto é a URL da própria fonte.
    """
    title = spec.name or "stream-hls"
    target.write_text(
        "#EXTM3U\n"
        f'#EXTINF:-1 tvg-name="{escape_attr(title)}" '
        f'group-title="{escape_attr(spec.group)}",{title}\n'
        f"{spec.url}\n",
        encoding="utf-8",
    )


def _fetch_manifest_entry(
    spec: SourceSpec, target: Path, ok: bool, detail: str, size: int
) -> dict[str, object]:
    """Converte resultado de download síncrono ou assíncrono no manifesto comum."""
    error_marker = _looks_like_error_page(target) if ok and target.exists() else None
    if error_marker:
        target.unlink(missing_ok=True)
        ok = False
        detail = f"{detail} | rejeitado: conteudo parece pagina de erro (marcador: {error_marker!r})"
        size = 0

    direct_stream = bool(ok and target.exists() and _looks_like_hls_manifest(target))
    if direct_stream:
        _materialize_direct_hls_source(spec, target)
        # ``bytes`` continua sendo o volume realmente baixado; ``lines``
        # descreve o artefato materializado que seguirá para o merge.
        detail = f"{detail} | direct_hls=materialized"
    elif ok and target.exists() and _playlist_without_entries(target):
        # Fonte esvaziada conta como falha para o mirror e o cache entrarem.
        target.unlink(missing_ok=True)
        ok = False
        size = 0
        detail = f"{detail} | rejeitado: playlist sem nenhuma entrada"
    elif ok and target.exists() and not _looks_like_playlist_content(target):
        target.unlink(missing_ok=True)
        ok = False
        size = 0
        detail = f"{detail} | rejeitado: conteúdo não contém playlist nem stream"

    status_match = re.search(r"\bhttp=(\d{3})\b", detail, re.IGNORECASE)
    entry: dict[str, object] = {
        "name": spec.name,
        "group": spec.group,
        "url": spec.url,
        "file": str(target),
        "status": "ok" if ok and size > 0 else "fail",
        "bytes": size,
        "detail": detail,
        "http_status": int(status_match.group(1)) if status_match else None,
        "mode": spec.mode,
        "direct_stream": direct_stream,
    }
    if ok and target.exists():
        with target.open("r", encoding="utf-8", errors="ignore") as fh:
            entry["lines"] = sum(1 for _ in fh)
    else:
        entry["lines"] = 0
    return entry


_DEFAULT_FETCH_ONE_SOURCE = fetch_one_source


DEFAULT_MIRROR_MAX_AGE_DAYS = int(os.environ.get("IPTV_FETCH_MIRROR_MAX_AGE_DAYS", "7"))


def _mirror_oldest_allowed_day(reference_day: str) -> str:
    """Dia mais antigo (``YYYY-MM-DD``) que o cache de fetch ainda pode servir."""
    if DEFAULT_MIRROR_MAX_AGE_DAYS <= 0:
        return ""
    try:
        reference = datetime.strptime(reference_day, "%Y-%m-%d").date()
    except ValueError:
        return ""
    return (reference - timedelta(days=DEFAULT_MIRROR_MAX_AGE_DAYS)).isoformat()


#: Arquivo ao lado de uma cópia recuperada com o dia do download real (AUD-56).
RAW_ORIGIN_SUFFIX = ".origin"


def _raw_origin_path(raw: Path) -> Path:
    return raw.with_name(raw.name + RAW_ORIGIN_SUFFIX)


def _raw_origin_day(raw: Path) -> str:
    """Dia do download real que gerou ``raw`` (``YYYY-MM-DD``).

    Uma cópia recuperada fica no raw do dia em que foi feita, mas os dados são
    do download real de outro dia. Sem o ``.origin``, a janela de
    ``IPTV_FETCH_MIRROR_MAX_AGE_DAYS`` recomeçava a cada daily e uma fonte vazia
    nunca saía do catálogo (AUD-56, visto em 2026-12-16). Arquivo ausente,
    ilegível, malformado ou com dia posterior ao do diretório vale como
    download real do próprio dia.
    """
    day = raw.parent.parent.name
    try:
        recorded = _raw_origin_path(raw).read_text(encoding="utf-8").strip()
        datetime.strptime(recorded, "%Y-%m-%d")
    except (OSError, ValueError):
        return day
    return recorded if recorded <= day else day


def _copy_cached_raw(cached: Path, target: Path) -> str:
    """Copia um raw em cache para o dia e grava a origem; volta o dia de origem.

    Recuperar de uma cópia propaga a origem do download real, não o dia da
    cópia.
    """
    origin = _raw_origin_day(cached)
    ensure_parent(target)
    shutil.copyfile(cached, target)
    _raw_origin_path(target).write_text(origin + "\n", encoding="utf-8")
    return origin


def _newest_cached_raw(
    group: str, name: str, exclude_day: str, *, respect_age: bool = True
) -> Path | None:
    """Arquivo raw bom mais recente desta fonte em dias anteriores (F4 cache).

    D6: um mirror velho demais é pior que uma fonte ausente — ele entra no
    merge como se fosse do dia e mascara a indisponibilidade para a quarentena.
    Acima de ``IPTV_FETCH_MIRROR_MAX_AGE_DAYS`` (7) o cache é ignorado, contado
    a partir do download real (``_raw_origin_day``), não do dia da cópia.
    ``respect_age=False`` ignora a janela e serve só para o log distinguir
    "sem cache" de "cache expirado".
    """
    rel = Path(slugify(group)) / f"{slugify(name)}.m3u"
    best: tuple[str, str, Path] | None = None
    if not RAW_DIR.is_dir():
        return None
    oldest_allowed = _mirror_oldest_allowed_day(exclude_day) if respect_age else ""
    for day_dir in RAW_DIR.iterdir():
        if not day_dir.is_dir() or day_dir.name == exclude_day:
            continue
        if oldest_allowed and day_dir.name < oldest_allowed:
            continue
        candidate = day_dir / rel
        try:
            good = (
                candidate.is_file()
                and candidate.stat().st_size > 0
                and not _playlist_without_entries(candidate)
                and not _looks_like_error_page(candidate)
                and (
                    _looks_like_playlist_content(candidate)
                    or _looks_like_hls_manifest(candidate)
                )
            )
        except OSError:
            continue
        if not good:
            continue
        origin = _raw_origin_day(candidate)
        if oldest_allowed and origin < oldest_allowed:
            continue
        rank = (origin, day_dir.name, candidate)
        if best is None or rank[:2] > best[:2]:
            best = rank
    return best[2] if best else None


def _recover_failed_fetch(
    spec: SourceSpec, target: Path, today: str, timeout: int
) -> dict[str, object] | None:
    """F4: tenta salvar uma fonte que falhou o fetch — mirror, depois último
    snapshot bom em cache. Retorna o manifest recuperado (status ``recovered``)
    ou ``None`` se nada disponível."""
    if spec.mirror:
        ok, detail, size = download_file(spec.mirror, target, timeout=timeout)
        entry = _fetch_manifest_entry(spec, target, ok, detail, size)
        if entry["status"] == "ok":
            entry["status"] = "recovered"
            entry["detail"] = f"mirror ok: {detail}"
            entry["recovered_from"] = "mirror"
            return entry
    cached = _newest_cached_raw(spec.group, spec.name, today)
    if cached is not None:
        origin = _copy_cached_raw(cached, target)
        entry = _fetch_manifest_entry(
            spec, target, True, "cache", target.stat().st_size
        )
        entry["status"] = "recovered"
        entry["detail"] = f"cache reutilizado de {origin}"
        entry["recovered_from"] = origin
        return entry
    expired = _newest_cached_raw(spec.group, spec.name, today, respect_age=False)
    if expired is not None:
        # D6: existe cache, mas fora da janela. A fonte precisa contar como
        # indisponível para a quarentena em vez de reviver um snapshot velho.
        feedback(
            f"fetch: fonte {spec.name} sem mirror válido — cache de "
            f"{_raw_origin_day(expired)} excede "
            f"{DEFAULT_MIRROR_MAX_AGE_DAYS} dias e foi descartado"
        )
    return None


def _discover_fetch_backoff_path() -> Path:
    return DATA_DIR / "source_fetch_backoff.json"


def _fetch_failures_path() -> Path:
    return DATA_DIR / "source_fetch_failures.json"


def load_fetch_failures() -> dict[str, dict[str, Any]]:
    """AUD-51: histórico de falha de fetch por fonte (``iptv_fetch_health``)."""
    return iptv_fetch_health.clean_state(read_json_file(_fetch_failures_path(), {}))


def _discover_fetch_backoff_key(spec: SourceSpec) -> str:
    """Identificador opaco: o estado persistido nunca contém URL ou credencial."""
    material = f"{spec.name}\0{spec.url}".encode()
    return hashlib.sha256(material).hexdigest()


def _load_discover_fetch_backoff() -> dict[str, dict[str, int]]:
    payload = read_json_file(_discover_fetch_backoff_path(), {})
    rows = payload.get("sources", {}) if isinstance(payload, dict) else {}
    if not isinstance(rows, dict):
        return {}
    clean: dict[str, dict[str, int]] = {}
    for key, value in rows.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        try:
            failures = max(0, int(value.get("consecutive_failures", 0)))
            remaining = max(0, int(value.get("remaining_runs", 0)))
        except (TypeError, ValueError):
            continue
        if failures:
            clean[key] = {
                "consecutive_failures": failures,
                "remaining_runs": remaining,
            }
    return clean


def _save_discover_fetch_backoff(state: dict[str, dict[str, int]]) -> None:
    atomic_write_json(
        _discover_fetch_backoff_path(),
        {
            "schema": "iptv-source-fetch-backoff/v1",
            "sources": dict(sorted(state.items())),
        },
    )


def _recover_backoff_fetch(
    spec: SourceSpec, target: Path, today: str, remaining_runs: int
) -> dict[str, object]:
    """Em run pulado, reutiliza somente cache recente; nunca tenta rede/mirror."""
    cached = _newest_cached_raw(spec.group, spec.name, today)
    if cached is not None:
        origin = _copy_cached_raw(cached, target)
        entry = _fetch_manifest_entry(
            spec, target, True, "cache", target.stat().st_size
        )
        entry["status"] = "recovered"
        entry["detail"] = f"backoff: cache reutilizado de {origin}"
        entry["recovered_from"] = origin
    else:
        entry = {
            "name": spec.name,
            "group": spec.group,
            "url": spec.url,
            "file": str(target),
            "status": "backoff",
            "bytes": 0,
            "detail": "backoff: fetch adiado; cache recente indisponivel",
            "mode": spec.mode,
            "lines": 0,
        }
    entry["backoff_skipped"] = True
    entry["backoff_remaining_runs"] = remaining_runs
    return entry


@pipeline_stage
def fetch_sources(
    timeout: int = DEFAULT_FETCH_TIMEOUT,
    workers: int = DEFAULT_FETCH_WORKERS,
    progress_every: int = 25,
    limit: int = DEFAULT_FETCH_LIMIT,
) -> dict:
    """Download paralelo de todas as fontes configuradas → `data/raw/<data>/`."""
    today = report_date_str()
    out_dir = RAW_DIR / today
    report_dir = REPORTS_DIR / today
    report_dir.mkdir(parents=True, exist_ok=True)

    source_revision = vod_sources.revision()
    all_specs = load_all_fetch_specs()
    active_discovered_keys = {
        _discover_fetch_backoff_key(spec) for spec in all_specs if spec.discovered
    }
    specs = all_specs
    if limit > 0:
        specs = specs[:limit]

    # A pasta raw é por data, mas há dois dailies e execuções manuais no mesmo
    # dia. Sem reset, arquivos de uma fonte removida/movida para ``exhaustive``
    # sobrevivem ao fetch seguinte e o merge os reingere silenciosamente. Cache
    # de recuperação vem somente de dias anteriores por ``_newest_cached_raw``.
    if out_dir.is_symlink():
        raise RuntimeError(f"raw diário não pode ser symlink: {out_dir}")
    replaced_raw_files = (
        sum(1 for path in out_dir.rglob("*") if path.is_file())
        if out_dir.exists()
        else 0
    )
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if replaced_raw_files:
        feedback(
            f"fetch: removidos {replaced_raw_files} arquivos raw do run anterior "
            f"de {today}"
        )

    manifest: list[dict[str, object] | None] = [None] * len(specs)
    backoff_state = (
        _load_discover_fetch_backoff() if DEFAULT_DISCOVER_FETCH_BACKOFF else {}
    )
    backoff_state = {
        key: value
        for key, value in backoff_state.items()
        if key in active_discovered_keys
    }
    fetch_specs: list[tuple[int, SourceSpec]] = []
    backoff_skipped = 0
    for idx, spec in enumerate(specs):
        key = _discover_fetch_backoff_key(spec)
        state = backoff_state.get(key, {})
        remaining = int(state.get("remaining_runs", 0))
        if spec.discovered and DEFAULT_DISCOVER_FETCH_BACKOFF and remaining > 0:
            remaining -= 1
            state["remaining_runs"] = remaining
            target = out_dir / slugify(spec.group) / f"{slugify(spec.name)}.m3u"
            manifest[idx] = _recover_backoff_fetch(spec, target, today, remaining)
            backoff_skipped += 1
        else:
            fetch_specs.append((idx, spec))
    ok_seen = 0
    fail_seen = 0
    total = len(specs)

    limiter = HostRateLimiter()
    feedback(
        f"fetch: total={total} workers={workers} timeout={timeout} "
        f"host_concurrency={DEFAULT_HOST_CONCURRENCY}"
    )
    use_async_fetch = (
        DEFAULT_ASYNC_HTTP
        and not socks_proxy_configured()
        and fetch_one_source is _DEFAULT_FETCH_ONE_SOURCE
    )
    if use_async_fetch and fetch_specs:
        try:
            jobs = []
            for idx, spec in fetch_specs:
                clean_url, authorization = extract_auth(spec.url)
                jobs.append(
                    HttpDownloadJob(
                        key=str(idx),
                        # aiohttp recusa URL com userinfo quando o mesmo request
                        # também leva Authorization. A extração precisa ocorrer
                        # antes de montar o job, não apenas para o header.
                        url=clean_url,
                        target=out_dir
                        / slugify(spec.group)
                        / f"{slugify(spec.name)}.m3u",
                        authorization=authorization,
                        max_bytes=DEFAULT_FETCH_MAX_BYTES,
                    )
                )
            downloaded, _host_stats = run_http_download_batch(
                jobs=jobs,
                timeout_seconds=timeout,
                user_agent=USER_AGENT,
                max_connections=max(1, min(DEFAULT_HTTP_MAX_CONNECTIONS, workers)),
                max_per_host=max(1, DEFAULT_HTTP_MAX_PER_HOST),
                retries=DEFAULT_FETCH_RETRIES,
                retry_budget_per_host=max(0, DEFAULT_HTTP_RETRY_BUDGET_PER_HOST),
            )
            for checked, (idx, spec) in enumerate(fetch_specs, 1):
                result: HttpDownloadResult = downloaded[str(idx)]
                target = out_dir / slugify(spec.group) / f"{slugify(spec.name)}.m3u"
                detail = (
                    f"http={result.status or '000'} type={result.content_type or 'unknown'}"
                    if result.ok
                    else f"{result.failure.value}: {result.detail}"
                )
                entry = _fetch_manifest_entry(
                    spec, target, result.ok, detail, result.bytes_written
                )
                manifest[idx] = entry
                ok_seen += int(entry["status"] == "ok")
                fail_seen += int(entry["status"] != "ok")
                if progress_every > 0 and (
                    checked == 1
                    or checked % progress_every == 0
                    or checked == len(fetch_specs)
                ):
                    pct = round((checked / max(1, len(fetch_specs))) * 100, 2)
                    feedback(
                        f"fetch: {checked}/{len(fetch_specs)} ({pct}%) "
                        f"ok={ok_seen} fail={fail_seen} last={entry['name']}"
                    )
        except Exception as exc:
            feedback(
                f"fetch: HTTP async indisponivel; fallback legado ({type(exc).__name__}: {exc})",
                level="warn",
            )
            use_async_fetch = False
    if not use_async_fetch:
        with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            future_map = {
                pool.submit(fetch_one_source, spec, out_dir, timeout, limiter): (
                    idx,
                    spec,
                )
                for idx, spec in fetch_specs
            }
            for checked, fut in enumerate(cf.as_completed(future_map), 1):
                idx, spec = future_map[fut]
                try:
                    entry = fut.result()
                except Exception as exc:
                    entry = {
                        "name": spec.name,
                        "group": spec.group,
                        "url": spec.url,
                        "file": str(
                            out_dir / slugify(spec.group) / f"{slugify(spec.name)}.m3u"
                        ),
                        "status": "fail",
                        "bytes": 0,
                        "detail": f"exception: {exc}",
                        "mode": spec.mode,
                        "lines": 0,
                    }
                manifest[idx] = entry
                ok_seen += int(entry["status"] == "ok")
                fail_seen += int(entry["status"] != "ok")
                if progress_every > 0 and (
                    checked == 1
                    or checked % progress_every == 0
                    or checked == len(fetch_specs)
                ):
                    pct = round((checked / max(1, len(fetch_specs))) * 100, 2)
                    feedback(
                        f"fetch: {checked}/{len(fetch_specs)} ({pct}%) "
                        f"ok={ok_seen} fail={fail_seen} last={entry['name']}"
                    )

    # AUD-51: a classe da falha é registrada antes do F4, que troca a linha
    # por "recuperada do cache" e esconde o erro de origem. Fonte pulada por
    # backoff não foi pedida, então não é observação.
    observed = [
        (
            spec.name,
            slot["status"] == "ok",
            slot.get("detail"),
            slot.get("http_status"),
        )
        for spec, slot in zip(specs, manifest)
        if slot is not None and not bool(slot.get("backoff_skipped"))
    ]
    atomic_write_json(
        _fetch_failures_path(),
        iptv_fetch_health.payload(
            iptv_fetch_health.update(
                load_fetch_failures(),
                observed,
                today,
                known=None if limit > 0 else [spec.name for spec in all_specs],
            )
        ),
    )

    # F4: mirror/cache para fontes que falharam — não perde a fonte inteira no run.
    for idx, spec in enumerate(specs):
        slot = manifest[idx]
        if slot is None or slot["status"] == "ok" or bool(slot.get("backoff_skipped")):
            continue
        target = out_dir / slugify(spec.group) / f"{slugify(spec.name)}.m3u"
        recovered = _recover_failed_fetch(spec, target, today, timeout)
        if recovered is not None:
            manifest[idx] = recovered
            fail_seen -= 1
            feedback(
                f"fetch: fonte {spec.name} recuperada ({recovered['detail']})",
                level="warn",
            )

    if DEFAULT_DISCOVER_FETCH_BACKOFF:
        for idx, spec in fetch_specs:
            if not spec.discovered:
                continue
            key = _discover_fetch_backoff_key(spec)
            slot = manifest[idx]
            if slot is not None and slot["status"] in {"ok", "recovered"}:
                backoff_state.pop(key, None)
                continue
            previous = backoff_state.get(key, {})
            failures = int(previous.get("consecutive_failures", 0)) + 1
            remaining_runs = 0
            if failures >= DEFAULT_DISCOVER_FETCH_BACKOFF_MIN_FAILURES:
                exponent = failures - DEFAULT_DISCOVER_FETCH_BACKOFF_MIN_FAILURES
                remaining_runs = min(
                    2**exponent, DEFAULT_DISCOVER_FETCH_BACKOFF_MAX_RUNS
                )
            backoff_state[key] = {
                "consecutive_failures": failures,
                "remaining_runs": remaining_runs,
            }
        _save_discover_fetch_backoff(backoff_state)

    complete_manifest = [item for item in manifest if item is not None]

    dedup_stats: dict[str, object] = {
        "duplicate_files_skipped": 0,
        "duplicate_bytes_saved": 0,
        "duplicate_groups": [],
    }
    if _env_flag("IPTV_FETCH_DEDUP_CONTENT", True):
        dedup_stats = _dedup_fetch_manifest(complete_manifest)
        if _coerce_int(dedup_stats.get("duplicate_files_skipped", 0)):
            saved_mb = _coerce_int(dedup_stats.get("duplicate_bytes_saved", 0)) / 1e6
            feedback(
                f"fetch: {dedup_stats['duplicate_files_skipped']} arquivos "
                f"byte-idênticos removidos ({saved_mb:.1f} MB reaproveitados)"
            )

    # Proveniência da aquisição: detalhes e URL são saneados pelo repositório;
    # arquivos locais continuam apenas como referência para a execução atual.
    with catalog_shadow() as catalog:
        run = current_pipeline_run()
        if catalog is not None and run is not None:
            try:
                with catalog.transaction():
                    for item in complete_manifest:
                        catalog.record_fetch(
                            run,
                            name=str(item["name"]),
                            url_ref=str(item["url"]),
                            group=str(item["group"]),
                            status=str(item["status"]),
                            http_status=(
                                int(cast(Any, item["http_status"]))
                                if item.get("http_status") is not None
                                else None
                            ),
                            bytes_count=int(cast(Any, item.get("bytes", 0))),
                            detail=str(item.get("detail", "")),
                            raw_path=str(item.get("file", "")),
                        )
            except Exception as exc:
                feedback(
                    f"catalog: nao foi possivel registrar fetch ({exc})", level="warn"
                )

    report_stem = "fetch" if limit <= 0 else f"fetch-limit-{limit}"
    for item in complete_manifest:
        raw_path = Path(str(item["file"]))
        if vod_sources.fresh(item) and raw_path.is_file():
            item.update(
                id=vod_sources.url_fingerprint(str(item["url"])),
                revision=source_revision,
                measured_at=today,
                version=list(_merge_file_version(raw_path)),
            )
            if "sha256" not in item:
                item["sha256"] = vod_sources.digest(raw_path)
    (report_dir / f"{report_stem}.json").write_text(
        json.dumps(complete_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (report_dir / f"{report_stem}.tsv").open(
        "w", encoding="utf-8", newline=""
    ) as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(
            ["name", "group", "status", "lines", "bytes", "url", "file", "detail"]
        )
        for item in complete_manifest:
            writer.writerow(
                [
                    item["name"],
                    item["group"],
                    item["status"],
                    item["lines"],
                    item["bytes"],
                    item["url"],
                    item["file"],
                    str(item["detail"]).replace("\t", " "),
                ]
            )

    summary = attach_run_metadata(
        {
            "today": today,
            "total": len(complete_manifest),
            "ok": sum(1 for m in complete_manifest if m["status"] == "ok"),
            "recovered": sum(
                1 for m in complete_manifest if m["status"] == "recovered"
            ),
            "fail": sum(
                1
                for m in complete_manifest
                if m["status"] not in ("ok", "recovered", "backoff")
            ),
            "backoff_enabled": DEFAULT_DISCOVER_FETCH_BACKOFF,
            "backoff_skipped": backoff_skipped,
            "backoff_tracked": len(backoff_state),
            "backoff_min_failures": DEFAULT_DISCOVER_FETCH_BACKOFF_MIN_FAILURES,
            "backoff_max_runs": DEFAULT_DISCOVER_FETCH_BACKOFF_MAX_RUNS,
            "workers": workers,
            "timeout": timeout,
            "limit": limit,
            "replaced_raw_files": replaced_raw_files,
            "duplicate_files_skipped": dedup_stats.get("duplicate_files_skipped", 0),
            "duplicate_bytes_saved": dedup_stats.get("duplicate_bytes_saved", 0),
            "duplicate_groups": dedup_stats.get("duplicate_groups", []),
            "output": str(out_dir),
        }
    )
    record_run_stage("fetch", summary)
    return summary


@functools.lru_cache(maxsize=1)
def _ingest_code_signature() -> str:
    digest = hashlib.sha256()
    for name in ("iptv_pipeline.py", "iptv_catalog.py", "iptv_vod.py", "iptv_slug.py"):
        digest.update(Path(__file__).with_name(name).read_bytes())
    return digest.hexdigest()


def _ingest_signature(run: PipelineRun) -> str:
    config = hashlib.sha256()
    for path in sorted(CONFIG_DIR.iterdir()):
        if path.is_file() and path.suffix in {".txt", ".json"}:
            config.update(path.name.encode())
            config.update(path.read_bytes())
    policy = {
        "config": run.config_hash,
        "effective_config": config.hexdigest(),
        "egress": os.environ.get("STREAMWORKS_EGRESS_ID", "").strip() or "unknown",
        "code": _ingest_code_signature(),
        "schema": CATALOG_SCHEMA_VERSION,
        "canonical_groups": DEFAULT_CANONICAL_GROUPS,
        "country_curation": dict(channel_countries()),
        "environment": {k: v for k, v in os.environ.items() if k.startswith("IPTV_")},
    }
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


@functools.lru_cache(maxsize=1)
def _origin_code_signature() -> str:
    """Código e dados que ``record_entry`` lê além da própria entrada."""
    digest = hashlib.sha256()
    for name in ("iptv_catalog.py", "iptv_slug.py", "channel_families.py"):
        digest.update(Path(__file__).with_name(name).read_bytes())
    digest.update(channel_families.REGISTRY_PATH.read_bytes())
    return digest.hexdigest()


def _origin_signature() -> str:
    """Tudo que decide uma origem do catálogo além da entrada, e só isso.

    Hosts bloqueados, filtros e limites ficam de fora de propósito: o próprio
    daily reescreve ``blocked_hosts.txt``, e com a configuração inteira na
    assinatura o cache do merge nunca acertou em produção.
    """
    policy = {
        "code": _origin_code_signature(),
        "schema": CATALOG_SCHEMA_VERSION,
        "country_curation": dict(channel_countries()),
        "url_salt": os.environ.get("IPTV_URL_FINGERPRINT_SALT", ""),
    }
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


class _OriginMemo:
    """Cálculo das origens do merge guardado entre runs, uma linha por entrada.

    De um dia para o outro 95% das entradas se repetem, mas quase todo arquivo
    grande muda alguma. Guarda só o cálculo puro (``OriginFacts``); IDs e ordem
    de gravação são sempre os do run atual. O arquivo é descartável: qualquer
    erro nele volta ao processamento integral.
    """

    def __init__(self) -> None:
        self._db: sqlite3.Connection | None = None
        self._batches: set[str] = set()
        if not _env_flag("IPTV_INCREMENTAL_INGEST", True):
            return
        path = DATA_DIR / "cache" / "ingest" / "origins.db"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.parent.chmod(0o700)
            try:
                self._open(path)
            except sqlite3.DatabaseError:
                # Arquivo corrompido ou de outro formato: refaça do zero.
                self.close()
                path.unlink(missing_ok=True)
                self._open(path)
        except (OSError, sqlite3.Error) as exc:
            self._disable(exc)

    def _open(self, path: Path) -> None:
        self._db = db = sqlite3.connect(path, isolation_level=None)
        path.chmod(0o600)
        db.execute("CREATE TABLE IF NOT EXISTS meta(signature TEXT NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS origins(batch TEXT NOT NULL, key BLOB NOT "
            "NULL, facts TEXT NOT NULL, PRIMARY KEY(batch,key)) WITHOUT ROWID"
        )
        signature = _origin_signature()
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT signature FROM meta").fetchall() != [(signature,)]:
            db.execute("DELETE FROM origins")
            db.execute("DELETE FROM meta")
            db.execute("INSERT INTO meta VALUES(?)", (signature,))

    def _disable(self, exc: Exception) -> None:
        self.close()
        feedback(
            f"ingest: cache indisponível ({type(exc).__name__}); processamento integral preservado",
            level="warn",
        )

    def close(self) -> None:
        """Fecha sem gravar o que ``commit`` não confirmou."""
        if self._db is not None:
            self._db.close()
            self._db = None

    @property
    def enabled(self) -> bool:
        return self._db is not None

    def load(self, batch: str) -> dict[bytes, str]:
        self._batches.add(batch)
        if self._db is None:
            return {}
        try:
            return dict(
                self._db.execute(
                    "SELECT key,facts FROM origins WHERE batch=?", (batch,)
                )
            )
        except sqlite3.Error as exc:
            self._disable(exc)
            return {}

    def save(self, batch: str, stale: Iterable[bytes], new: dict[bytes, str]) -> None:
        if self._db is None:
            return
        try:
            self._db.executemany(
                "DELETE FROM origins WHERE batch=? AND key=?",
                ((batch, key) for key in stale),
            )
            self._db.executemany(
                "INSERT INTO origins VALUES(?,?,?)",
                ((batch, key, facts) for key, facts in new.items()),
            )
        except sqlite3.Error as exc:
            self._disable(exc)

    def commit(self) -> None:
        """Confirma e esquece as fontes que saíram do merge."""
        if self._db is None:
            return
        try:
            known = {
                row[0] for row in self._db.execute("SELECT DISTINCT batch FROM origins")
            }
            self._db.executemany(
                "DELETE FROM origins WHERE batch=?",
                ((batch,) for batch in known - self._batches),
            )
            self._db.execute("COMMIT")
        except sqlite3.Error as exc:
            self._disable(exc)


def _origin_key(entry: Entry, ambiguous: bool) -> bytes:
    """Hash de tudo que ``record_entry`` lê da entrada."""
    return hashlib.blake2b(
        json.dumps(
            [
                entry.source,
                entry.source_group,
                entry.source_notes,
                entry.url,
                entry.title,
                entry.attrs,
                entry.extra,
                ambiguous,
            ],
            sort_keys=True,
            separators=(",", ":"),
        ).encode(),
        digest_size=16,
    ).digest()


def _persist_origins(
    catalog: CatalogStore,
    run: PipelineRun,
    entries: list[tuple[Entry, int]],
    batch: str,
    memo: _OriginMemo,
    ambiguous_ids: set[str],
) -> int:
    """Grava as origens de um arquivo na ordem dele; devolve quantas repetiu."""
    if not catalog._variant_ids:
        catalog.preload_identity_caches(variants=True)
    cached = memo.load(batch)
    used: set[bytes] = set()
    new: dict[bytes, str] = {}
    reused = 0
    for completed, (entry, ordinal) in enumerate(entries, 1):
        key = b""
        line = None
        if memo.enabled:
            key = _origin_key(entry, entry_tvg_id(entry) in ambiguous_ids)
            used.add(key)
            line = cached.get(key) or new.get(key)
        replayed = False
        if line is not None:
            secret, payload, resolution = json.loads(line)
            replayed = catalog.replay_entry(
                run, entry, ordinal, OriginFacts(secret, payload, tuple(resolution))
            )
        if replayed:
            reused += 1
        else:
            _, facts = catalog.record_entry_facts(
                run, entry, ordinal, ambiguous_ids=ambiguous_ids
            )
            if key and line is None:
                new[key] = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
        if completed == 1 or completed % 1000 == 0 or completed == len(entries):
            advance_run_progress(completed, len(entries))
    memo.save(batch, cached.keys() - used, new)
    return reused


def _ingest_fingerprint(entries: Iterable[tuple[Entry, int]]) -> str:
    digest = hashlib.sha256()
    for entry, ordinal in entries:
        digest.update(
            json.dumps(
                [
                    ordinal,
                    entry.source,
                    entry.source_group,
                    entry.source_notes,
                    entry.url,
                    entry.title,
                    entry.attrs,
                    entry.extra,
                    entry.raw_extinf,
                    entry.title_rendered,
                    entry.catalog_extinf,
                ],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        )
        digest.update(b"\n")
    return digest.hexdigest()


def _save_ingest_state(path: Path, state: dict[str, Any]) -> None:
    try:
        atomic_write_json(path, state)
    except OSError as exc:
        feedback(
            f"ingest: cache indisponível ({type(exc).__name__}); processamento integral preservado",
            level="warn",
        )


def _persist_ingest_batch(
    catalog: CatalogStore,
    run: PipelineRun,
    entries: list[tuple[Entry, int]] | _NormalizedOrigins,
    key: str,
) -> bool:
    """Cache só de ingestão: identidade e decisões de playback continuam frescas."""
    if not entries:
        return False
    enabled = _env_flag("IPTV_INCREMENTAL_INGEST", True)
    path = (
        DATA_DIR
        / "cache"
        / "ingest"
        / f"{hashlib.sha256(key.encode()).hexdigest()}.json"
    )
    signature = _ingest_signature(run) if enabled else ""
    digest = _ingest_fingerprint(entries) if enabled else ""
    ref = sanitize_url(next(iter(entries))[0].source_url)
    names = sorted({entry.source for entry, _ in entries})
    cached = read_json_file(path, {}) if enabled else {}
    if (
        isinstance(cached, dict)
        and cached.get("digest") == digest
        and cached.get("signature") == signature
        and cached.get("count") == len(entries)
        and catalog.copy_entry_origins(
            run,
            str(cached.get("run_id", "")),
            str(cached.get("ref", "")),
            ref,
            expected_count=len(entries),
            source_names=names,
        )
    ):
        advance_run_progress(len(entries), len(entries))
        _save_ingest_state(path, {**cached, "run_id": run.run_id, "ref": ref})
        return True
    if not catalog._variant_ids:
        catalog.preload_identity_caches(variants=True)
    for completed, (entry, ordinal) in enumerate(entries, 1):
        catalog.record_entry(run, entry, ordinal)
        if completed == 1 or completed % 1000 == 0 or completed == len(entries):
            advance_run_progress(completed, len(entries))
    if enabled:
        _save_ingest_state(
            path,
            {
                "digest": digest,
                "signature": signature,
                "run_id": run.run_id,
                "ref": ref,
                "count": len(entries),
            },
        )
    return False


def _write_vod_inventory(path: Path, entries: _VodInventory | list[Entry]) -> bool:
    """VOD só muda de inventário quando conteúdo/configuração/semântica mudam."""
    run = current_pipeline_run()
    enabled = run is not None and _env_flag("IPTV_INCREMENTAL_INGEST", True)
    cache_dir = DATA_DIR / "cache" / "ingest"
    state_path = cache_dir / "vod-inventory.json"
    template = cache_dir / "vod-inventory.m3u"
    digest = (
        _ingest_fingerprint(
            (entry, ordinal) for ordinal, entry in enumerate(entries, 1)
        )
        if enabled
        else ""
    )
    signature = _ingest_signature(run) if enabled and run is not None else ""
    state = read_json_file(state_path, {}) if enabled else {}
    reused = False
    if (
        isinstance(state, dict)
        and state.get("digest") == digest
        and state.get("signature") == signature
        and template.is_file()
    ):
        try:
            with template.open("rb") as handle:
                valid = hashlib.file_digest(handle, "sha256").hexdigest() == state.get(
                    "sha256"
                )
        except OSError:
            valid = False
        if valid:
            # Header fresco (EPGs, data e run); o corpo completo conserva URLs,
            # títulos, opções de playback, grupos e a ordem da geração anterior.
            write_playlist(
                path,
                (),
                "StreamWorks VOD Normalized",
                "Filmes e séries separados do pipeline de canais lineares",
                rich_titles=True,
            )
            try:
                with template.open("rb") as source, path.open("ab") as target:
                    for line in source:
                        if not line.strip():
                            break
                    else:
                        # Sem a linha em branco que separa cabeçalho e corpo o
                        # modelo está truncado; reescrever é o único caminho seguro.
                        raise OSError("modelo de inventário VOD sem corpo")
                    shutil.copyfileobj(source, target)
            except OSError:
                # Cache é opcional; uma leitura parcial exige reescrever tudo.
                pass
            else:
                advance_run_progress(len(entries), len(entries))
                reused = True
    if not reused:
        write_playlist(
            path,
            entries,
            "StreamWorks VOD Normalized",
            "Filmes e séries separados do pipeline de canais lineares",
            rich_titles=True,
        )
    if enabled and not reused:
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_dir.chmod(0o700)
            _atomic_copy_file(path, template)
            template.chmod(0o600)
            with template.open("rb") as handle:
                artifact_digest = hashlib.file_digest(handle, "sha256").hexdigest()
            _save_ingest_state(
                state_path,
                {
                    "digest": digest,
                    "signature": signature,
                    "sha256": artifact_digest,
                    "count": len(entries),
                },
            )
        except OSError as exc:
            feedback(
                f"ingest: inventário de cache indisponível ({type(exc).__name__}); VOD integral preservado",
                level="warn",
            )
    return reused


SOURCE_ALIASES_NAME = "source_aliases.tsv.gz"


def write_source_aliases(
    path: Path, rows: Iterable[tuple[str, AbstractSet[str]]]
) -> int:
    """Grava ``url<TAB>fonte1,fonte2`` (gzip) das URLs vindas de várias fontes.

    O merge mantém um único representante por identidade e o ``iptv-source``
    dele é o que vai para a playlist. Perfis recortados por fonte (E4) usam
    este sidecar para enxergar as demais fontes que também entregaram o
    stream. A URL é a do representante exportado, a mesma da playlist.
    """
    import gzip

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    count = 0
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        for url, names in rows:
            if "\t" in url or "\n" in url:
                continue
            handle.write(f"{url}\t{','.join(sorted(names))}\n")
            count += 1
    temporary.replace(path)
    return count


def load_source_aliases(
    path: Path, urls: AbstractSet[str] | None = None
) -> dict[str, set[str]]:
    """Lê o sidecar; com ``urls`` guarda só as linhas dessas URLs."""
    import gzip

    aliases: dict[str, set[str]] = {}
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                url, _, names = line.rstrip("\n").partition("\t")
                if not names or (urls is not None and url not in urls):
                    continue
                aliases[url] = {name for name in names.split(",") if name}
    except (OSError, EOFError):
        return {}
    return aliases


VOD_MERGED_NAME = "vod-merged.m3u"


@contextlib.contextmanager
def _vod_scratch() -> Iterator[sqlite3.Connection]:
    """Área privada no volume de dados, inclusive para URLs com credenciais."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA_DIR, prefix=".vod-") as root:
        with contextlib.closing(sqlite3.connect(Path(root) / "spill.db")) as db:
            # Só intermediários descartáveis. Nunca aplicar ao catálogo publicado.
            db.executescript("""
                PRAGMA journal_mode=OFF;
                PRAGMA synchronous=OFF;
                PRAGMA temp_store=FILE;
                PRAGMA cache_size=-8192;
                CREATE TABLE seen (id INTEGER PRIMARY KEY);
            """)
            yield db


def _first_url(db: sqlite3.Connection, key: str) -> bool:
    digest = hashlib.blake2b(
        key.encode("utf-8", "surrogatepass"), digest_size=8
    ).digest()
    return (
        db.execute(
            "INSERT OR IGNORE INTO seen VALUES (?)",
            (int.from_bytes(digest, "big", signed=True),),
        ).rowcount
        == 1
    )


def _pack_entry(entry: Entry) -> str:
    return json.dumps(
        {name: getattr(entry, name) for name in Entry.__slots__},
        ensure_ascii=False,
        separators=(",", ":"),
    )


class _VodInventory:
    """Ordem Python preservada pelo índice BINARY e pelo rowid no empate."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.count = 0
        db.execute("CREATE TABLE inventory (grp, source, title, url, payload)")
        db.execute("CREATE INDEX ordering ON inventory(grp, source, title, url)")

    def append(self, entry: Entry) -> None:
        self.db.execute(
            "INSERT INTO inventory VALUES (?,?,?,?,?)",
            (
                entry.source_group,
                entry.source,
                entry.title.lower(),
                entry.url,
                _pack_entry(entry),
            ),
        )
        self.count += 1

    def __iter__(self) -> Iterator[Entry]:
        for (payload,) in self.db.execute(
            "SELECT payload FROM inventory ORDER BY grp, source, title, url, rowid"
        ):
            yield Entry(**json.loads(payload))

    def __len__(self) -> int:
        return self.count


@dataclass
class _NormalizedOrigins:
    """Permite recalcular o digest e persistir sem copiar o inventário."""

    entries: list[Entry] | _VodInventory
    source_url: str

    def __iter__(self) -> Iterator[tuple[Entry, int]]:
        for ordinal, entry in enumerate(self.entries, 1):
            yield replace(entry, source_url=self.source_url), ordinal

    def __len__(self) -> int:
        return len(self.entries)


class _VodMergeSpill:
    """VOD do merge em disco: dedup por hash e escrita na ordem de chegada.

    O representante VOD é o primeiro visto (o linear segue o ranking por
    completude). O índice de hashes de 8 bytes fica no disco.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._tmp = path.with_name(path.name + ".tmp")
        ensure_parent(self._tmp)
        with contextlib.ExitStack() as stack:
            self._db = stack.enter_context(_vod_scratch())
            self._handle = stack.enter_context(self._tmp.open("w", encoding="utf-8"))
            _write_playlist_header(
                self._handle,
                "IPTV Master VOD",
                "VOD separado no merge; o normalize o lê junto do master",
            )
            self._stack = stack.pop_all()
        self._section: str | None = None
        self.entries_in = 0
        self.kept = 0
        self.duplicates = 0

    def offer(self, entry: Entry, identity_key: str) -> bool:
        """Grava a entrada se a identidade é nova; ``False`` para duplicata."""
        self.entries_in += 1
        if not _first_url(self._db, identity_key):
            self.duplicates += 1
            return False
        self._section = _write_playlist_entry(
            self._handle, entry, rich_titles=False, current_section=self._section
        )
        self.kept += 1
        return True

    def close(self) -> None:
        """Fecha o arquivo temporário e libera os hashes; idempotente."""
        self._stack.close()

    def commit(self) -> None:
        self.close()
        self._tmp.replace(self.path)

    def discard(self) -> None:
        self.close()
        self._tmp.unlink(missing_ok=True)

    def report(self) -> dict[str, int]:
        return {
            "entries_in": self.entries_in,
            "kept": self.kept,
            "duplicates": self.duplicates,
        }


def _filtered_origin(
    entry: Entry, patterns: list[re.Pattern[str]], *, merged: bool
) -> bool:
    # No merge, avalie a mesma linha que o normalize vai receber.
    extinf = (
        (entry.catalog_extinf or render_extinf(entry)) if merged else entry.raw_extinf
    )
    text = "\n".join([entry.url, entry.title, extinf, entry.source, entry.source_group])
    return any(p.search(text) for p in patterns) or any(
        p.search(text) for p in BLOCK_PATTERNS
    )


def _prefer_origin(
    entry: Entry, previous: Entry, better_rank: bool, patterns: list[re.Pattern[str]]
) -> bool:
    # Só comparar os filtros nas colisões. Manter toda a proveniência e o
    # desempate histórico quando ambas as origens têm a mesma elegibilidade.
    preferred, other = (entry, previous) if better_rank else (previous, entry)
    if _filtered_origin(preferred, patterns, merged=True) and not _filtered_origin(
        other, patterns, merged=True
    ):
        return not better_rank
    return better_rank


def _merge_file_version(path: Path) -> tuple[int, int, int, int]:
    """Não misture a identidade do primeiro passe com outra versão da fonte."""
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@pipeline_stage
@observed_operation("merge")
def merge_playlists(
    input_root: Path | None = None, *, dry_run: bool | None = None
) -> dict:
    """Consolida todos os arquivos de `data/raw/<data>/` em `playlists/current/master.m3u` com dedup por URL."""
    today = report_date_str()
    input_root = input_root or (RAW_DIR / today)
    out_dir = MERGED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)

    files = list(iter_playlist_files(input_root)) if input_root.exists() else []
    manifest = read_json_file(REPORTS_DIR / today / "fetch.json", [])
    origins = vod_sources.origins(manifest)
    if input_root == RAW_DIR / today:
        files.extend(vod_sources.inventories("linear"))
    # O cofre é uma jazida própria: entra no merge como qualquer fonte baixada,
    # e seus streams passam pela mesma bateia e pelo mesmo estado do cofre.
    vault_playlist = stream_vault_playlist_path()
    if DEFAULT_STREAM_VAULT and vault_playlist.is_file():
        files.append(vault_playlist)
    if dry_run is None:
        dry_run = _env_flag("IPTV_DEDUP_DRY_RUN", False)
    allowlist = {
        host.strip().casefold()
        for host in os.environ.get("IPTV_DEDUP_CANONICAL_ALLOWLIST", "").split(",")
        if host.strip()
    }
    denylist = {
        host.strip().casefold()
        for host in os.environ.get("IPTV_DEDUP_CANONICAL_DENYLIST", "").split(",")
        if host.strip()
    }
    # Conserva toda origem e escolhe representante determinístico só ao final.
    origin_filters = load_filters()
    candidates: dict[str, tuple[tuple[object, ...], Entry]] = {}
    # E4: fontes de todas as cópias de uma identidade. Só identidades com
    # duplicata ganham conjunto, para não alocar 1,6 M sets no catálogo amplo.
    source_aliases: dict[str, set[str]] = {}
    kept_by_source_url: collections.Counter[str] = collections.Counter()
    titles = TvgTitles()
    track_titles = current_pipeline_run() is not None and catalog_mode() != "off"
    origin_counts: list[int] = []
    versions: dict[Path, tuple[int, int, int, int]] = {}
    seen_literal: set[bytes] = set()
    canonical_duplicates = 0
    literal_duplicates = 0
    duplicates_by_host: dict[str, int] = {}
    query_endpoints: dict[str, str | set[str]] = {}
    file_stats: list[dict[str, object]] = []
    vod_sidecar = CURRENT_DIR / VOD_MERGED_NAME
    spill = (
        _VodMergeSpill(vod_sidecar)
        if DEFAULT_MERGE_SPLIT_VOD and not DEFAULT_CATALOG_PERSIST_VOD
        else None
    )

    feedback(f"merge: {len(files)} arquivos em {input_root}")
    try:
        for i, file in enumerate(files, 1):
            if track_titles:
                versions[file] = _merge_file_version(file)
            source = SourceSpec(
                file.stem, str(file), file.parent.name, "raw download", "fetch"
            )
            parsed_count = 0
            vod_count = 0
            measured_vod = 0
            capped = False
            for ordinal, entry in enumerate(
                iter_playlist_file(
                    file,
                    source,
                ),
                1,
            ):
                if (
                    DEFAULT_SOURCE_MAX_ENTRIES
                    and parsed_count >= DEFAULT_SOURCE_MAX_ENTRIES
                ):
                    capped = True
                    break
                parsed_count += 1
                identity = canonicalize_stream_url(entry.url)
                host = (urlparse(identity.canonical_url).hostname or "").casefold()
                # Hosts explicitamente negados (ou fora de allowlist explícita)
                # preservam variantes; a igualdade literal ainda colapsa.
                collapse_allowed = host not in denylist and (
                    not allowlist or host in allowlist
                )
                identity_key = (
                    identity.cache_key if collapse_allowed else f"literal:{entry.url}"
                )
                classification = classify_vod(entry)
                is_vod = classification is not None
                if classification and (
                    classification.reason != "source-vod"
                    or classify_vod(replace(entry, source="", source_group=""))
                ):
                    measured_vod += 1
                if is_vod:
                    vod_count += 1
                if spill is not None and is_vod:
                    if spill.offer(entry, identity_key):
                        kept_by_source_url[entry.source_url] += 1
                    continue
                if track_titles:
                    titles.add(entry)
                literal = hashlib.blake2b(entry.url.encode(), digest_size=8).digest()
                if literal in seen_literal:
                    literal_duplicates += 1
                seen_literal.add(literal)
                endpoint = identity.canonical_url.split("?", 1)[0]
                variant = query_endpoints.setdefault(endpoint, identity.canonical_url)
                if isinstance(variant, set):
                    variant.add(identity.canonical_url)
                elif variant != identity.canonical_url:
                    query_endpoints[endpoint] = {variant, identity.canonical_url}
                previous = candidates.get(identity_key)
                if previous is not None:
                    aliases = source_aliases.setdefault(
                        identity_key, {previous[1].source}
                    )
                    aliases.add(entry.source)
                    canonical_duplicates += 1
                    duplicates_by_host[host or "unknown"] = (
                        duplicates_by_host.get(host or "unknown", 0) + 1
                    )
                # Primeira rodada não possui saúde histórica; completude e campos
                # estáveis tornam a seleção independente da ordem de chegada.
                rank: tuple[object, ...] = (
                    -(len(entry.attrs) + len(entry.extra)),
                    entry.source.casefold(),
                    entry.title.casefold(),
                    entry.url,
                    ordinal,
                )
                if previous is None or _prefer_origin(
                    entry, previous[1], rank < previous[0], origin_filters
                ):
                    if previous is not None:
                        kept_by_source_url[previous[1].source_url] -= 1
                    candidates[identity_key] = (rank, entry)
                    kept_by_source_url[entry.source_url] += 1
            # Métrica incremental: varrer todos os candidatos para cada arquivo
            # seria O(arquivos × entradas), justamente a forma do catálogo amplo.
            kept = kept_by_source_url[str(file)]
            stat: dict[str, object] = {
                "file": str(file),
                "parsed": parsed_count,
                "kept": kept,
                "linear": parsed_count - vod_count,
                "vod": vod_count,
            }
            if capped:
                stat["capped_at"] = DEFAULT_SOURCE_MAX_ENTRIES
            origin_counts.append(
                parsed_count - vod_count if spill is not None else parsed_count
            )
            origin = origins.get(str(file))
            if origin and origin["version"] == list(_merge_file_version(file)):
                stat.update(
                    origin, linear=parsed_count - measured_vod, vod=measured_vod
                )
            file_stats.append(stat)
            advance_run_progress(i, len(files))
            if i == 1 or i % 100 == 0 or i == len(files):
                vod_note = f", {spill.kept} VOD em disco" if spill is not None else ""
                feedback(
                    f"merge: {i}/{len(files)} arquivos processados, "
                    f"{len(candidates)} entradas únicas{vod_note}"
                )
    except BaseException:
        if spill is not None:
            spill.discard()
        raise
    if spill is not None:
        spill.close()

    entries = [entry for _rank, entry in candidates.values()]
    del seen_literal
    with operation_phase("merge.sort"):
        entries.sort(key=lambda e: (e.source_group, e.source, e.title.lower(), e.url))
    master_current = CURRENT_DIR / "master.m3u"
    if not dry_run:
        write_playlist(
            master_current,
            entries,
            "IPTV Master",
            "Lista unificada com metadados preservados",
            rich_titles=False,
        )
        write_playlist(
            out_dir / "master.m3u",
            entries,
            "IPTV Master",
            "Lista unificada com metadados preservados",
            rich_titles=False,
            extra_comments=[f"INPUT_ROOT: {input_root}"],
        )
    # O VOD só troca junto com o master: dry-run mantém o par vigente.
    if spill is not None:
        if dry_run:
            spill.discard()
        else:
            spill.commit()
    elif not dry_run:
        # Sem separação o master já traz o VOD; um arquivo de execução
        # anterior duplicaria o VOD no normalize.
        vod_sidecar.unlink(missing_ok=True)

    alias_rows = 0
    if not dry_run:
        alias_rows = write_source_aliases(
            out_dir / SOURCE_ALIASES_NAME,
            (
                (candidates[key][1].url, names)
                for key, names in source_aliases.items()
                if len(names) > 1
            ),
        )

    del candidates, source_aliases
    report = {
        "today": today,
        "files": len(files),
        "entries": len(entries),
        "source_alias_urls": alias_rows,
        "literal_duplicates": literal_duplicates,
        "canonical_duplicates": canonical_duplicates,
        "dry_run": dry_run,
        "source_files": file_stats,
        "output": "" if dry_run else str(master_current),
    }
    if spill is not None:
        report["vod"] = {
            **spill.report(),
            "output": "" if dry_run else str(vod_sidecar),
        }
    attach_run_metadata(report)
    (report_dir := REPORTS_DIR / today).mkdir(parents=True, exist_ok=True)
    (report_dir / "merge.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    query_variants = [
        {
            "endpoint": sanitize_url(endpoint),
            "variants": len(variants),
            "examples": [sanitize_url(value) for value in sorted(variants)[:3]],
            "decision": "review_only_query_preserved",
        }
        for endpoint, variants in query_endpoints.items()
        if isinstance(variants, set)
    ]
    del query_endpoints
    dedup_report = attach_run_metadata(
        {
            "schema": "iptv-dedup/v1",
            "input_entries": sum(origin_counts)
            + (spill.entries_in if spill is not None else 0),
            "vod": spill.report() if spill is not None else None,
            "literal_duplicates": literal_duplicates,
            "canonical_duplicates_removed": canonical_duplicates,
            "canonical_unique": len(entries),
            "query_variants": sorted(
                query_variants,
                key=lambda item: (-int(item["variants"]), str(item["endpoint"])),
            ),
            "duplicates_by_host": dict(
                sorted(duplicates_by_host.items(), key=lambda item: (-item[1], item[0]))
            ),
            "policy": {
                "query": "preserved_review_only",
                "dry_run": dry_run,
                "canonical_allowlist": sorted(allowlist),
                "canonical_denylist": sorted(denylist),
            },
        }
    )
    atomic_write_json(report_dir / "dedup.json", dedup_report)
    with catalog_shadow() as catalog:
        run = current_pipeline_run()
        if catalog is not None and run is not None:
            with operation_phase("merge.catalog_identity"):
                ids = titles.ambiguous
                del titles
            try:
                with (
                    contextlib.closing(_OriginMemo()) as memo,
                    catalog.transaction(),
                    operation_phase("merge.catalog_persist"),
                ):
                    reused_entries = 0
                    for file, count, stat in zip(
                        files, origin_counts, file_stats, strict=True
                    ):
                        if not count:
                            continue
                        source = SourceSpec(
                            file.stem,
                            str(file),
                            file.parent.name,
                            "raw download",
                            "fetch",
                        )
                        # O corte vem antes do filtro VOD e a posição original
                        # conta também as linhas desviadas para o inventário.
                        rows = itertools.islice(
                            iter_playlist_file(file, source),
                            DEFAULT_SOURCE_MAX_ENTRIES or None,
                        )
                        batch = [
                            (item, position)
                            for position, item in enumerate(rows, 1)
                            if spill is None
                            or not stat["vod"]
                            or classify_vod(item) is None
                        ]
                        if (
                            len(batch) != count
                            or _merge_file_version(file) != versions[file]
                        ):
                            raise ValueError("fonte mudou durante o merge")
                        reused_entries += _persist_origins(
                            catalog,
                            run,
                            batch,
                            f"{file.parent.name}/{file.name}",
                            memo,
                            ids,
                        )
                        del batch
                    memo.commit()
                    report["catalog_ingest"] = {
                        "reused_entries": reused_entries,
                        "entries": sum(origin_counts),
                    }
            except Exception as exc:
                feedback(
                    f"catalog: nao foi possivel registrar proveniencia ({exc})",
                    level="warn",
                )
    with (report_dir / "merged.tsv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(["source_group", "source", "title", "url"])
        for e in entries:
            writer.writerow([e.source_group, e.source, e.title, e.url])
    record_run_stage("merge", report)
    return report


@observed_operation("catalog.rendered_structure")
def _record_rendered_structure(playlist: Path) -> None:
    """Registra no catálogo a estrutura exata de um M3U já renderizado.

    Usado após o normalize e após mutações tardias da mesma geração (ex.:
    adoção de logos), para que o exportador direto reproduza byte a byte o
    contrato publicado no snapshot.
    """
    with catalog_shadow() as catalog:
        run = current_pipeline_run()
        if catalog is None or run is None:
            return
        try:
            suffix = "/vod" if playlist.name == "vod-normalized.m3u" else ""
            source = SourceSpec(
                "catalog-normalized-rendered",
                f"catalog-normalized-rendered://{run.run_id}{suffix}",
                "catalog",
                "rendered",
                "catalog",
            )
            path = DATA_DIR / "cache" / "ingest" / f"rendered-{playlist.name}.json"
            enabled = _env_flag("IPTV_INCREMENTAL_INGEST", True)
            signature = _ingest_signature(run) if enabled else ""
            with playlist.open("rb") as handle:
                for line in handle:
                    if not line.strip():
                        break
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            cached = read_json_file(path, {}) if enabled else {}
            with catalog.transaction():
                if (
                    isinstance(cached, dict)
                    and cached.get("digest") == digest
                    and cached.get("signature") == signature
                    and isinstance(cached.get("count"), int)
                    and catalog.copy_entry_origins(
                        run,
                        str(cached.get("run_id", "")),
                        str(cached.get("ref", "")),
                        source.url,
                        expected_count=cached["count"],
                    )
                ):
                    count = cached["count"]
                    # O parser anexa o header à primeira entrada. Atualize só
                    # ela para não carregar data/run_id da geração anterior.
                    # ``copy_entry_origins`` só aceita ``count >= 1`` e o digest
                    # é o mesmo daquela geração: a primeira entrada existe.
                    first = next(iter_playlist_file(playlist, source))
                    catalog.record_entry(run, first, 1)
                    advance_run_progress(count, count)
                else:
                    catalog.preload_identity_caches(variants=True)
                    count = 0
                    for count, entry in enumerate(
                        iter_playlist_file(playlist, source), 1
                    ):
                        catalog.record_entry(run, entry, count)
                        if count == 1 or count % 1000 == 0:
                            advance_run_progress(count)
            if enabled:
                _save_ingest_state(
                    path,
                    {
                        "digest": digest,
                        "signature": signature,
                        "run_id": run.run_id,
                        "ref": source.url,
                        "count": count,
                    },
                )
        except Exception as exc:
            feedback(
                f"catalog: nao foi possivel registrar normalizacao renderizada ({exc})",
                level="warn",
            )


# D7: extensões que nunca são stream. O casamento é só no path — query string
# fica de fora porque token e referer costumam carregar nomes de arquivo.
_NON_STREAM_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".svg",
    ".ico",
    ".pdf",
    ".zip",
    ".css",
    ".js",
    ".woff",
    ".woff2",
    ".ttf",
)


#: Marcas de título que não é nome de canal: user-agent colado no lugar do
#: título ou a linha ``#EXTINF`` da fonte repetida dentro dele.
TITLE_GARBAGE_MARKERS = (
    "chrome/",
    "mozilla/",
    "gecko)",
    "tvg-id=",
    "iptv-group=",
    "tvg-logo=",
    "tvg-name=",
)
# Aspas e vírgula coladas no texto seguinte só aparecem quando o ``#EXTINF``
# vazou para o título. Com espaço depois é título de verdade: 'de "1Q84", l…'.
_LEAKED_EXTINF_RE = re.compile(r'",(?=\S)')


def is_garbage_title(title: str) -> bool:
    """Título que não é nome de canal; o índice do Hub não faz card dele."""
    if len(title) > 250:
        return True
    lowered = title.casefold()
    return any(marker in lowered for marker in TITLE_GARBAGE_MARKERS) or bool(
        _LEAKED_EXTINF_RE.search(title)
    )


def repair_garbage_title(title: str) -> str | None:
    """O nome de verdade quando a fonte colou atributos ou repetições no título.

    A fonte quebrada repete o ``#EXTINF`` ou o user-agent antes do nome
    (``-1 tvg-id="",Real Crime Uncovered (720p)``) ou repete o nome inteiro
    separado por ``",``. Vale o trecho que mais se repete; sem repetição, o
    último. Devolve ``None`` quando nenhum trecho é nome de canal.
    """
    parts = [part.strip() for part in _LEAKED_EXTINF_RE.split(title) if part.strip()]
    if not parts or not _LEAKED_EXTINF_RE.search(title):
        return None
    name, count = collections.Counter(parts).most_common(1)[0]
    candidate = name if count > 1 else parts[-1]
    return None if is_garbage_title(candidate) else candidate


def is_non_stream_url(url: str) -> bool:
    """D7: imagem, documento e asset de site nunca são stream de vídeo."""
    return urlsplit(url).path.lower().endswith(_NON_STREAM_SUFFIXES)


def partition_normalized_media(
    entries: Iterable[Entry],
) -> tuple[list[Entry], list[Entry], dict[str, Any]]:
    """Separa canais lineares de VOD sem inferir apenas pelo nome editorial.

    Entradas VOD recebem atributos estáveis para o futuro catálogo do Hub. O
    grupo original permanece em ``iptv-group-raw`` para auditoria e eventual
    reclassificação sem novo download.
    """
    streams: list[Entry] = []
    vod: list[Entry] = []
    by_kind: collections.Counter[str] = collections.Counter()
    by_reason: collections.Counter[str] = collections.Counter()
    for entry in entries:
        if _partition_entry(entry, by_kind, by_reason):
            vod.append(entry)
        else:
            streams.append(entry)
    return streams, vod, _partition_stats(by_kind, by_reason)


def _partition_entry(
    entry: Entry, by_kind: collections.Counter[str], by_reason: collections.Counter[str]
) -> bool:
    classification: VodClassification | None = classify_vod(entry)
    if classification is None:
        return False
    raw_group = str(entry.attrs.get("group-title", "")).strip()
    if raw_group:
        entry.attrs.setdefault("iptv-group-raw", raw_group)
    entry.attrs["group-title"] = {
        "series": "VOD · Séries",
        "recording": "VOD · Programas",
    }.get(classification.kind, "VOD · Filmes")
    entry.attrs["iptv-content-kind"] = "vod"
    entry.attrs["iptv-vod-kind"] = classification.kind
    by_kind[classification.kind] += 1
    by_reason[classification.reason] += 1
    return True


def _partition_stats(
    by_kind: collections.Counter[str], by_reason: collections.Counter[str]
) -> dict[str, Any]:
    return {
        "total": sum(by_kind.values()),
        "by_kind": dict(sorted(by_kind.items())),
        "by_reason": dict(sorted(by_reason.items())),
    }


def _retain_linear(
    incoming: Iterable[Entry], previous: Iterable[Entry], published: date, today: date
) -> Iterator[Entry]:
    """Reapresenta o que está no ar e sumiu da fonte, antes de todos os filtros.

    O prazo é ``IPTV_LINEAR_CARRY_DAYS`` (7 dias): a fonte sumir não prova que o
    canal morreu, e a validação do dia testa cada um de novo. Entrada sem país
    também volta; só um país declarado fora do escopo a tira daqui.
    """
    limit = _linear_carry_days()
    pending: dict[str, Entry] = {}
    scope = frozenset({"br", "us-sports"}) | (country_scope() & {WORLD_NEWS})
    for old in previous:
        country = old.attrs.get("tvg-country", "").casefold()
        if country and not _in_linear_scope(country, old.title, scope):
            continue
        try:
            since = date.fromisoformat(
                old.attrs.get("iptv-retained-since", published.isoformat())
            )
        except ValueError:
            continue
        if not 0 <= (today - since).days <= limit or since > published:
            continue
        old.attrs["iptv-retained-since"] = since.isoformat()
        pending[old.url] = old
    for fresh in incoming:
        old_entry = pending.pop(fresh.url, None)
        if (old_entry and old_entry.attrs.get("tvg-country")) and not (
            fresh.attrs.get("tvg-country") or fresh.attrs.get("country")
        ):
            attrs = old_entry.attrs
            original = old_entry.title.removesuffix(
                " • " + attrs.get("group-title", "")
            )
            if (
                fresh.title.casefold()
                in {original.casefold(), old_entry.title.casefold()}
                and not _NETWORK_ID.search(fresh.attrs.get("tvg-id", "").casefold())
                and _linear_edition(fresh, "unknown")
                in {"unknown", attrs["tvg-country"].casefold()}
                and not (
                    brazilian_state(fresh.title, fresh.attrs)
                    and brazilian_state(fresh.title, fresh.attrs)
                    != attrs.get("tvg-state")
                )
            ):
                for attr_name in ("tvg-country", "tvg-state", "iptv-retained-since"):
                    if attrs.get(attr_name):
                        fresh.attrs[attr_name] = attrs[attr_name]
        yield fresh
    for retained in pending.values():
        retained.title_rendered = True
        yield retained


def _linear_carry_days() -> int:
    """Dias que um canal no ar sobrevive fora da fonte; inválido volta a 7."""
    try:
        return max(0, int(os.environ.get("IPTV_LINEAR_CARRY_DAYS", "") or 7))
    except ValueError:
        return 7


def _published_playlist() -> tuple[Path, dict[str, Any]] | None:
    """Lista de canais no ar (a apontada por ``current.json``) e o ponteiro."""
    pointer = read_json_file(CURRENT_SNAPSHOT_POINTER, {})
    if not isinstance(pointer, dict) or not re.fullmatch(
        r"[a-zA-Z0-9_-]+", str(pointer.get("run_id", ""))
    ):
        return None
    path = SNAPSHOTS_DIR / str(pointer["run_id"]) / publish_guard.PUBLISHED_FILE
    return (path, pointer) if path.is_file() else None


def _stream_identity(url: str) -> str:
    """A mesma identidade do merge e da trava; o texto da URL pode variar."""
    return canonicalize_stream_url(url).cache_key


def _published_entries() -> dict[str, list[Entry]]:
    """O que está no ar. O último run pode ter sido retido e não serve de base."""
    found = _published_playlist()
    entries: dict[str, list[Entry]] = {}
    for entry in iter_playlist_file(found[0]) if found else ():
        entry.title_rendered = True
        entries.setdefault(_stream_identity(entry.url), []).append(entry)
    return entries


def _raw_group(entry: Entry) -> str:
    return entry.attrs.get("iptv-group-raw") or entry.attrs.get("group-title", "")


def _source_title(entry: Entry) -> str:
    """Título sem o " • grupo" que a publicação acrescenta."""
    group = entry.attrs.get("group-title", "")
    return entry.title.removesuffix(f" • {group}") if group else entry.title


def _published_in_scope(entry: Entry, scope: frozenset[str]) -> bool:
    """A cópia no ar é uma edição aceita, pelos sinais dela mesma?"""
    category = classify_category(
        entry.title, entry.attrs, source_group_raw=_raw_group(entry), url=entry.url
    )
    edition = _linear_edition(entry, category.country.casefold())
    return _in_linear_scope(edition, _source_title(entry), scope)


def _reviewed_keys(entry: Entry, reviewed: set[str]) -> set[str]:
    """Chaves da revisão privada que dão a cópia no ar como estrangeira."""
    titles = {entry.title, _source_title(entry)}
    return {_variant_country_key(entry.url, title) for title in titles} & reviewed


def _films_awaiting_vod(
    films: Iterable[Entry], on_air: Mapping[str, list[Entry]]
) -> list[Entry]:
    """Filmes que estão na lista de canais e o VOD publicado ainda não serve.

    Tirá-los antes disso apagaria um título que ainda abre. Eles seguem para a
    validação dos canais, onde ganham reteste e prova de morte, e saem quando o
    job de VOD os publicar.
    """
    found = _published_playlist()
    if found is None or not on_air:
        return []
    waiting = [
        identity for film in films if (identity := _stream_identity(film.url)) in on_air
    ]
    if not waiting:
        return []
    served = publish_guard.migrated_ids(
        found[0], CURRENT_SNAPSHOT_POINTER.parent / "vod-current.json"
    )
    return [
        on_air[identity][0]
        for identity in waiting
        if hashlib.sha256(identity.encode()).digest() not in served
    ]


def _daily_retention(entries: Iterable[Entry], today: str) -> Iterable[Entry]:
    found = _published_playlist()
    if found is None:
        return entries
    path, pointer = found
    try:
        published = date.fromisoformat(str(pointer.get("started_at", ""))[:10])
        day = date.fromisoformat(today)
    except ValueError:
        return entries
    return _retain_linear(entries, iter_playlist_file(path), published, day)


@pipeline_stage
@observed_operation("normalize")
def normalize_playlist(
    input_file: Path | None = None, *, scope: str | None = None
) -> dict:
    """Aplica filtros/regex, rejeita esquemas não-media e dedup; gera `normalized.m3u`.

    ``scope``: ``"all"`` (lineares e VOD), ``"linear"`` (ignora o VOD do merge e
    não grava ``vod-normalized.m3u``) ou ``"vod"`` (lê ``vod-merged.m3u`` e só
    grava ``vod-normalized.m3u``). Sem valor, segue ``daily_includes_vod()``.
    """
    with _vod_scratch() as db:
        return _normalize_inventory(input_file, scope, db)


def _normalize_inventory(
    input_file: Path | None, scope: str | None, db: sqlite3.Connection
) -> dict:
    if scope is None:
        scope = "all" if daily_includes_vod() else "linear"
    if scope not in {"all", "linear", "vod"}:
        raise ValueError(f"scope de normalize inválido: {scope}")
    today = report_date_str()
    default_input = VOD_MERGED_NAME if scope == "vod" else "master.m3u"
    weekly = (
        vod_sources.inventories("vod")
        if input_file is None and scope != "linear"
        else []
    )
    input_file = input_file or (CURRENT_DIR / default_input)
    if scope == "vod" and weekly and not input_file.exists():
        master = CURRENT_DIR / "master.m3u"
        input_file = master if master.is_file() else weekly.pop(0)
    if not input_file.exists():
        raise FileNotFoundError(f"playlist nao encontrada: {input_file}")

    patterns = load_filters()
    # F2: reabre auto-bloqueios com TTL vencido antes de aplicar o filtro.
    reopened = expire_blocked_hosts()
    if reopened:
        feedback(
            f"normalize: {len(reopened)} host(s) auto-bloqueado(s) expiraram e "
            f"voltam a ser validados: {', '.join(reopened[:10])}"
        )
    blocked_hosts = load_blocked_hosts(scope="vod" if scope == "vod" else None)
    feedback(f"normalize: lendo {input_file}")
    entry_iter: Iterable[Entry] = iter_playlist_file(
        input_file,
        SourceSpec(input_file.stem, str(input_file), "current", "master", "merge"),
    )
    # O merge grava o VOD ao lado do master (``DEFAULT_MERGE_SPLIT_VOD``). Os
    # dois seguem pelo mesmo filtro, dedup e partição, como se fossem um só.
    vod_sidecar = input_file.with_name(VOD_MERGED_NAME)
    vod_input: Path | None = None
    if scope == "all" and input_file.name == "master.m3u" and vod_sidecar.is_file():
        vod_input = vod_sidecar
        feedback(f"normalize: lendo VOD separado no merge {vod_input}")
        entry_iter = itertools.chain(
            entry_iter,
            iter_playlist_file(
                vod_input,
                SourceSpec(
                    vod_input.stem, str(vod_input), "current", "master-vod", "merge"
                ),
            ),
        )
    if weekly:
        # Entre a transferência e o primeiro daily, o inventário antigo ainda
        # contém a fonte. A versão semanal substitui essa cópia por inteiro.
        moved = {path.stem for path in weekly}
        entry_iter = itertools.chain(
            (entry for entry in entry_iter if entry.source not in moved),
            *(iter_playlist_file(path) for path in weekly),
        )
    feedback("normalize: aplicando filtros em streaming...")
    vod_normalized = _VodInventory(db)
    by_kind: collections.Counter[str] = collections.Counter()
    by_reason: collections.Counter[str] = collections.Counter()
    normalized: list[Entry] = []
    kept = 0
    total_in = 0
    dropped = 0
    dropped_blocked_host = 0
    blocked_by_host: dict[str, int] = {}
    db.execute(
        "CREATE TABLE blocked (host, title, PRIMARY KEY(host,title)) WITHOUT ROWID"
    )
    dropped_non_stream = 0
    dropped_garbage_title = 0
    repaired_titles = 0
    invalid_logos_removed = 0
    canonical_groups_applied = 0
    canonical_group_counts: dict[str, int] = {}
    scope_countries = country_scope()
    staging = CURRENT_DIR.parent.parent.name == ".staging" and scope != "vod"
    exclusions: list[str] = []
    reviewed_exclusions: set[str] = set()
    on_air: dict[str, list[Entry]] = {}
    dropped_on_air: set[str] = set()
    manual_blocks: set[str] = set()
    if staging and "us-sports" in scope_countries:
        on_air = _published_entries()
        # O bloqueio automático mede o host, não o canal. Quem está no ar passa
        # pela validação: ou responde e fica, ou sai com a morte provada. Sem
        # isso, 238 canais sumiam sem prova e a trava segurava o daily.
        manual_blocks = load_blocked_hosts(scope="vod")
        entry_iter = _daily_retention(entry_iter, today)
        path_exclusions = CONFIG_DIR / "variant_exclusions.txt"
        if path_exclusions.is_file():
            reviewed_exclusions = set(
                path_exclusions.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
            )
    # País de cada entrada, calculado uma vez no mesmo passo do grupo canônico
    # e usado pelo filtro de país depois da partição linear/VOD.
    entry_countries: dict[int, str] = {}
    _norm_milestone = _NORMALIZE_PROGRESS_EVERY

    for i, entry in enumerate(entry_iter, 1):
        total_in = i
        if i == 1 or i % 1000 == 0:
            advance_run_progress(i)
        if not entry.url.startswith(
            ("http://", "https://", "rtmp://", "rtmps://", "rtp://", "udp://")
        ):
            dropped += 1
            continue
        if is_non_stream_url(entry.url):
            dropped += 1
            dropped_non_stream += 1
            continue
        if is_garbage_title(entry.title):
            # AUD-20: o índice do Hub não faz card de título lixo, mas a URL
            # seguia para a validação e para a playlist publicada.
            repaired = repair_garbage_title(entry.title)
            if repaired is None:
                dropped += 1
                dropped_garbage_title += 1
                continue
            entry.title = repaired
            if is_garbage_title(str(entry.attrs.get("tvg-name", ""))):
                entry.attrs["tvg-name"] = repaired
            repaired_titles += 1
        host = (urlparse(entry.url).hostname or "").lower().strip(".")
        if (
            host
            and blocked_hosts
            and is_host_blocked(host, blocked_hosts)
            and not (
                on_air
                and not is_host_blocked(host, manual_blocks)
                and _stream_identity(entry.url) in on_air
            )
        ):
            dropped += 1
            dropped_blocked_host += 1
            # AUD-23: o custo de cada bloqueio, em URLs e em canais (títulos).
            blocked_by_host[host] = blocked_by_host.get(host, 0) + 1
            db.execute(
                "INSERT OR IGNORE INTO blocked VALUES (?,?)",
                (host, entry.title.casefold().strip()),
            )
            continue
        if _filtered_origin(entry, patterns, merged=False):
            dropped += 1
            continue
        identity_key = canonicalize_stream_url(entry.url).cache_key
        if not _first_url(db, identity_key):
            dropped += 1
            continue
        kept += 1
        entry.attrs.setdefault("group-title", entry.source_group or "sem-grupo")
        entry.attrs.setdefault("tvg-name", entry.title)
        if DEFAULT_CANONICAL_GROUPS or scope_countries:
            # A entrada reapresentada já tem o grupo da publicação; o país pode
            # estar só no da fonte ("BR | Current Affairs").
            raw_group = (
                _raw_group(entry)
                if entry.title_rendered
                else str(entry.attrs.get("group-title", ""))
            )
            category = classify_category(
                entry.title,
                entry.attrs,
                source_group_raw=raw_group,
                source=entry.source,
                url=entry.url,
            )
            if scope_countries:
                entry_countries[id(entry)] = category.country.casefold()
        if DEFAULT_CANONICAL_GROUPS:
            label = canonical_group_label(category.genre, category.country)
            # O gênero em si não vai para o M3U: o rótulo já o codifica e o
            # catálogo o persiste. Cada atributo extra custa ~20 B × 35 mil
            # entradas no artefato que o Android baixa.
            if entry.title_rendered:
                label = str(entry.attrs["group-title"])
            elif label != raw_group:
                # O grupo declarado pela fonte continua disponível para
                # auditoria e para reverter a mudança sem reprocessar.
                entry.attrs["iptv-group-raw"] = raw_group
                entry.attrs["group-title"] = label
                canonical_groups_applied += 1
            canonical_group_counts[label] = canonical_group_counts.get(label, 0) + 1
        raw_logo = str(entry.attrs.get("tvg-logo", "")).strip()
        if raw_logo:
            clean_logo = normalize_logo_reference(raw_logo)
            if clean_logo:
                entry.attrs["tvg-logo"] = clean_logo
            else:
                entry.attrs.pop("tvg-logo", None)
                invalid_logos_removed += 1
        entry.extra = [
            m
            for m in entry.extra
            if m.startswith("#EXTVLCOPT") or m.startswith("#KODIPROP")
        ]
        # Como no M3U, materialize o tvg-id antes de classificar e persistir.
        base_title = (
            entry.title.strip()
            or urlparse(entry.url).path.rsplit("/", 1)[-1]
            or entry.url
        )
        if "tvg-id" in entry.attrs:
            entry.attrs["tvg-id"] = normalize_tvg_id(entry.attrs["tvg-id"])
        else:
            entry.attrs["tvg-id"] = slugify(
                f"{entry.source}-{base_title}-{entry.source_group}"
            )

        if _partition_entry(entry, by_kind, by_reason):
            entry_countries.pop(id(entry), None)
            if scope != "linear" or on_air:
                vod_normalized.append(entry)
        elif scope != "vod":
            normalized.append(entry)
        else:
            entry_countries.pop(id(entry), None)
        # ``>=``: a entrada exata do marco pode ter sido descartada antes daqui,
        # e com ``==`` todo o progresso restante sumia do log.
        if i >= _norm_milestone:
            feedback(
                f"normalize: {i:,} entradas processadas, mantidas={kept:,} descartadas={dropped:,}"
            )
            _norm_milestone += _NORMALIZE_PROGRESS_EVERY

    feedback(
        f"normalize: {kept:,} entradas mantidas, {dropped:,} descartadas "
        f"(blocked_hosts={dropped_blocked_host:,} "
        f"nao_stream={dropped_non_stream:,} titulo_invalido={dropped_garbage_title:,})"
    )
    with operation_phase("normalize.sort"):
        normalized.sort(
            key=lambda e: (e.source_group, e.source, e.title.lower(), e.url)
        )
    vod_partition = _partition_stats(by_kind, by_reason)
    awaiting_vod: list[Entry] = []
    if scope == "linear":
        awaiting_vod = _films_awaiting_vod(vod_normalized, on_air)
    vod_count = 0 if scope == "linear" else len(vod_normalized)
    # AUD-41: com ``IPTV_COUNTRY_SCOPE`` (ex.: ``br``), só canais lineares dos
    # países aceitos seguem para a validação. O VOD não tem país confiável e
    # fica intacto. Depois da partição, para nunca tirar filme do VOD.
    dropped_country_scope = 0
    dropped_country_counts: dict[str, int] = {}
    country_from_source = 0
    country_from_index = 0
    country_from_variant = 0
    kept_on_air = 0
    if scope_countries and normalized:
        # Entrada sem sinal de país herda o país dominante da própria fonte: o
        # canal "ESPN" de uma lista de provedor brasileiro é o feed brasileiro.
        # No daily 48dc5477, 53.845 das 101.117 entradas ``unknown`` vinham de
        # fontes com maioria BR; sem a herança, elas sairiam do escopo.
        source_dominant = _dominant_source_countries(normalized, entry_countries)
        variants = (
            _variant_countries(CONFIG_DIR / "variant_countries.txt")
            if "us-sports" in scope_countries
            else {}
        )
        kept_linear: list[Entry] = []
        for entry in normalized:
            if _mark_world_news(entry, scope_countries):
                kept_linear.append(entry)
                continue
            country = entry_countries.get(id(entry), "unknown")
            if "us-sports" in scope_countries:
                country = _linear_edition(entry, country)
                reviewed = (
                    variants.get(_variant_country_key(entry.url, entry.title))
                    if variants and country != "br"
                    else ""
                )
                if (
                    country not in {"br", "foreign", "us"}
                    and (
                        reviewed == "br"
                        or entry.attrs.get("tvg-country", "").casefold() in _BR_EDITION
                    )
                    and (state := _local_state(entry, reviewed == "br"))
                ):
                    country = "br"
                    entry.attrs["tvg-state"] = state
                    country_from_variant += int(reviewed == "br")
                # Preencher apenas lacunas. Um novo sinal explícito tem precedência.
                if (
                    variants
                    and country in {"unknown", "foreign"}
                    and not _NETWORK_ID.search(entry.attrs.get("tvg-id", ""))
                    and (edition := reviewed)
                    and (
                        country == "unknown"
                        or (
                            edition == "br"
                            and entry_countries.get(id(entry), "unknown")
                            in {"unknown", "br"}
                            and _reviewed_film_title(entry)
                        )
                    )
                ):
                    country = edition
                    country_from_variant += int(
                        _in_linear_scope(country, entry.title, scope_countries)
                    )
                # Só os grupos conhecidos do acervo em português podem
                # herdar BR. Nunca sobrepor uma edição XMLTV desconhecida.
                if (
                    country == "unknown"
                    and _BR_CATALOGUE_GROUP.fullmatch(
                        entry.attrs.get("iptv-group-raw")
                        or entry.attrs.get("group-title", "")
                    )
                    and not _NETWORK_ID.search(entry.attrs.get("tvg-id", ""))
                    and not _US_SPORTS.match(entry.title.strip())
                    and source_dominant.get(entry.source) == "br"
                ):
                    country = "br"
                    country_from_source += 1
                # Não reintroduzir pela maioria da lista ou por um homônimo
                # do índice. O país resolvido acompanha a variante até a UI.
                if _in_linear_scope(country, entry.title, scope_countries):
                    entry.attrs["tvg-country"] = country.upper()
                    kept_linear.append(entry)
                    continue
                # Falta de sinal não prova que o canal é estrangeiro. Quem já
                # está no ar segue para a validação, sem ganhar país algum.
                identity = _stream_identity(entry.url) if on_air else ""
                published = on_air.get(identity, [])
                if published and country in {"unknown", "conflict", "all"}:
                    kept_linear.append(entry)
                    kept_on_air += 1
                    continue
                # Outra fonte dá ao mesmo endereço um país de fora ("Globo ES"
                # lida como Espanha). São dois rótulos em conflito, não uma
                # prova: fica a cópia no ar até alguém revisar.
                if any(
                    _published_in_scope(old, scope_countries) for old in published
                ) and not any(
                    _reviewed_keys(old, reviewed_exclusions) for old in published
                ):
                    _mark_world_news(published[0], scope_countries)
                    kept_linear.append(published[0])
                    kept_on_air += 1
                    continue
                if published:
                    dropped_on_air.add(identity)
            else:
                if country == "unknown" and entry.source in source_dominant:
                    country = source_dominant[entry.source]
                    country_from_source += 1
                if country in scope_countries:
                    kept_linear.append(entry)
                    continue
                # No modo histórico, a curadoria do índice recupera títulos
                # sem país e falsos positivos, como band.rs.
                if _index_country(entry) in scope_countries:
                    kept_linear.append(entry)
                    country_from_index += 1
                    continue
            if reviewed_exclusions and country not in {
                "unknown",
                "conflict",
                "br",
                "us",
            }:
                key_excluded = _variant_country_key(entry.url, entry.title)
                if key_excluded in reviewed_exclusions:
                    exclusions.append(
                        key_excluded
                        + "|"
                        + hashlib.sha256(entry.url.strip().encode()).hexdigest()
                        + "\n"
                    )
            dropped_country_scope += 1
            dropped_country_counts[country] = dropped_country_counts.get(country, 0) + 1
        normalized = kept_linear
        feedback(
            f"normalize: escopo de país {','.join(sorted(scope_countries))} "
            f"manteve {len(normalized):,} canais lineares e descartou "
            f"{dropped_country_scope:,} ({country_from_source:,} com país herdado "
            f"da fonte, {country_from_index:,} resgatados pelo país do índice, "
            f"{kept_on_air:,} mantidos por já estarem no ar)"
        )
    normalized.extend(awaiting_vod)
    if awaiting_vod:
        feedback(
            f"normalize: {len(awaiting_vod):,} filmes seguem na lista de canais "
            "até o VOD publicado os servir"
        )
    if staging:
        # A prova usa a cópia que está no ar: é ela que a trava vai procurar. A
        # de país declarado fora do escopo nem chega a ser reapresentada.
        for identity, copies in on_air.items() if reviewed_exclusions else ():
            for old in copies:
                declared = old.attrs.get("tvg-country", "").casefold()
                if identity in dropped_on_air or (
                    declared
                    and not _in_linear_scope(declared, old.title, scope_countries)
                ):
                    address = hashlib.sha256(old.url.strip().encode()).hexdigest()
                    exclusions.extend(
                        f"{key}|{address}\n"
                        for key in sorted(_reviewed_keys(old, reviewed_exclusions))
                    )
        (CURRENT_DIR / publish_guard.SCOPE_EXCLUDED_FILE).write_text(
            "".join(exclusions), encoding="utf-8"
        )
    feedback(
        f"normalize: streams={len(normalized):,} vod={vod_count:,} "
        f"(filmes={vod_partition['by_kind'].get('movie', 0):,} "
        f"series={vod_partition['by_kind'].get('series', 0):,})"
    )

    # A escolha do representante já foi materializada pelo merge/normalize.
    # Persisti-la como proveniência própria evita que o exportador direto tenha
    # de inferir novamente uma decisão histórica a partir de todas as origens
    # brutas. URLs continuam protegidas pelo CatalogStore.
    with catalog_shadow() as catalog:
        run = current_pipeline_run()
        if catalog is not None and run is not None:
            try:
                with (
                    catalog.transaction(),
                    operation_phase("normalize.catalog_persist"),
                ):
                    populations: list[tuple[str, list[Entry] | _VodInventory]] = []
                    if scope != "vod":
                        populations.append(("linear", normalized))
                    if DEFAULT_CATALOG_PERSIST_VOD and scope != "linear":
                        populations.append(("vod", vod_normalized))
                    for kind, population in populations:
                        suffix = "/vod" if kind == "vod" else ""
                        selected = _NormalizedOrigins(
                            population, f"catalog-normalized://{run.run_id}{suffix}"
                        )
                        _persist_ingest_batch(
                            catalog, run, selected, f"normalize:{kind}"
                        )
            except Exception as exc:
                feedback(
                    f"catalog: nao foi possivel registrar normalizacao ({exc})",
                    level="warn",
                )
    normalized_current = CURRENT_DIR / "normalized.m3u"
    vod_normalized_current = CURRENT_DIR / "vod-normalized.m3u"
    out_dir = NORMALIZED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    vod_reused = 0
    if scope != "vod":
        write_playlist(
            normalized_current,
            normalized,
            "IPTV Normalized",
            "Canais lineares organizados com nomes ricos e filtros aplicados",
            rich_titles=True,
        )
    if scope != "linear":
        with operation_phase("normalize.vod_inventory"):
            vod_reused = _write_vod_inventory(vod_normalized_current, vod_normalized)
    # Releia os artefatos já serializados: ``render_extinf`` pode enriquecer
    # título e atributos. Esta é a estrutura exata que o exportador direto
    # precisa reproduzir, sem recorrer ao snapshot de uma execução anterior.
    if scope != "vod":
        _record_rendered_structure(normalized_current)
    if DEFAULT_CATALOG_PERSIST_VOD and scope != "linear":
        _record_rendered_structure(vod_normalized_current)
    if scope != "vod":
        write_playlist(
            out_dir / "normalized.m3u",
            normalized,
            "IPTV Normalized",
            "Canais lineares organizados com nomes ricos e filtros aplicados",
            rich_titles=True,
            extra_comments=[f"INPUT: {input_file}", f"DROPPED: {dropped}"],
        )
    if scope != "linear":
        write_playlist(
            out_dir / "vod-normalized.m3u",
            vod_normalized,
            "StreamWorks VOD Normalized",
            "Filmes e séries separados do pipeline de canais lineares",
            rich_titles=True,
            extra_comments=[f"INPUT: {input_file}", f"VOD: {vod_count}"],
        )

    report = {
        "today": today,
        "input": str(input_file),
        "scope": scope,
        "vod_input": str(vod_input) if vod_input is not None else "",
        "output": str(normalized_current),
        "entries_in": total_in,
        "entries_out": len(normalized),
        "entries_out_total": kept,
        "vod_output": str(vod_normalized_current),
        "vod_entries": vod_count,
        "vod_ingest": {"reused": vod_reused, "entries": vod_count},
        "vod_partition": vod_partition,
        "dropped": dropped,
        "dropped_blocked_host": dropped_blocked_host,
        "dropped_blocked_by_host": [
            {
                "host": host,
                "urls": count,
                "canais": db.execute(
                    "SELECT count(*) FROM blocked WHERE host=?", (host,)
                ).fetchone()[0],
            }
            for host, count in sorted(
                blocked_by_host.items(), key=lambda item: (-item[1], item[0])
            )[:50]
        ],
        "dropped_blocked_hosts_total": len(blocked_by_host),
        "dropped_non_stream": dropped_non_stream,
        "dropped_garbage_title": dropped_garbage_title,
        "repaired_titles": repaired_titles,
        "country_scope": sorted(scope_countries),
        "country_from_source": country_from_source,
        "country_from_index": country_from_index,
        "country_from_variant": country_from_variant,
        "dropped_country_scope": dropped_country_scope,
        "dropped_country_counts": dict(
            sorted(dropped_country_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ),
        "invalid_logos_removed": invalid_logos_removed,
        "blocked_hosts_count": len(blocked_hosts),
        "unique_urls": kept,
        "canonical_unique_urls": kept,
        "canonical_groups": DEFAULT_CANONICAL_GROUPS,
        "canonical_groups_applied": canonical_groups_applied,
        "canonical_group_counts": dict(
            sorted(canonical_group_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ),
    }
    attach_run_metadata(report)
    report_dir = REPORTS_DIR / today
    report_dir.mkdir(parents=True, exist_ok=True)
    # O normalize do VOD roda no job semanal, com o daily do dia já gravado.
    report_name = "normalize-vod.json" if scope == "vod" else "normalize.json"
    (report_dir / report_name).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    record_run_stage("normalize_vod" if scope == "vod" else "normalize", report)
    return report


def _ffmpeg_media_complete(progress: str) -> bool:
    """Um pipe vazio e um EOF prematuro também podem encerrar com código zero."""
    fields = dict(line.split("=", 1) for line in progress.splitlines() if "=" in line)
    if fields.get("progress") != "end":
        return False
    try:
        # A saída de rádio não traz frame. Se houver vídeo, exija quadros.
        return int(fields.get("out_time_us", "0")) >= 5_500_000 and (
            "frame" not in fields or int(fields["frame"]) > 0
        )
    except ValueError:
        return False


def _ffmpeg_failure(stderr: str) -> str:
    """Classifica antes de descartar o stderr, que pode conter URL e headers."""
    error = stderr.casefold()
    code = re.search(r"\b(?:http (?:error )?|server returned )([45]\d\d)\b", error)
    if code:
        return f"http={code[1]}"
    for markers, label in (
        (
            ("failed to resolve", "name or service not known", "name resolution"),
            "failed to resolve",
        ),
        (("timed out", "timeout"), "timeout"),
        (("connection refused",), "connection refused"),
        (
            ("connection reset", "network is unreachable", "no route to host"),
            "connection failed",
        ),
        (("tls handshake", "tls error", "ssl error"), "transient tls"),
        (("non-existing pps",), "decoder pps"),
        (("invalid data",), "decoder invalid data"),
    ):
        if any(marker in error for marker in markers):
            return label
    return "ffmpeg_failure"


def validate_stream(
    url: str,
    timeout: int,
    user_agent: str,
    *,
    auth: str | None = None,
    limiter: HostRateLimiter | None = None,
    preflighted: bool = False,
    headers: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """Testa um stream com preflight HTTP rápido e validação ativa; retorna `(ok, detalhe_falha)`."""
    clean_url, url_auth = extract_auth(url)
    effective_auth = auth or url_auth
    playback_headers = dict(headers or {})
    effective_user_agent = playback_headers.pop("User-Agent", user_agent)
    parsed = urlparse(clean_url)
    scheme = parsed.scheme.lower()

    ctx = limiter.borrow(clean_url) if limiter else contextlib.nullcontext()
    with ctx:
        curl = shutil.which("curl")
        preflight_code: str | None = None
        if (
            (not preflighted)
            and curl
            and DEFAULT_HTTP_PREFLIGHT
            and scheme in {"http", "https"}
        ):
            preflight_timeout = max(
                1, min(timeout, DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE)
            )
            pre_cmd = [
                curl,
                "-L",
                "-sS",
                "--max-time",
                str(preflight_timeout),
                "--max-filesize",
                str(CURL_PROBE_MAX_FILESIZE),
                "--connect-timeout",
                str(min(3, preflight_timeout)),
                "-A",
                effective_user_agent,
            ]
            for header_name, header_value in playback_headers.items():
                pre_cmd += ["-H", f"{header_name}: {header_value}"]
            if effective_auth:
                pre_cmd += ["-H", f"Authorization: {effective_auth}"]
            pre_cmd += ["-o", "/dev/null", "-w", "%{http_code}", clean_url]
            try:
                pre = subprocess.run(
                    pre_cmd,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=preflight_timeout + 2,
                )
                preflight_code = (pre.stdout or "").strip()
                if not (
                    preflight_code.startswith("2") or preflight_code.startswith("3")
                ):
                    return False, f"preflight_http={preflight_code or '000'}"
            except subprocess.TimeoutExpired:
                return False, "preflight_timeout"

        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg and DEFAULT_ACTIVE_PROBE:
            active_probe_timeout = max(1, timeout)
            if DEFAULT_ACTIVE_PROBE_TIMEOUT > 0:
                active_probe_timeout = min(
                    active_probe_timeout,
                    DEFAULT_ACTIVE_PROBE_TIMEOUT,
                )
            # ffmpeg recebe Referer/Origin/Cookie e Authorization via -headers.
            ffmpeg_headers = dict(playback_headers)
            if effective_auth:
                ffmpeg_headers["Authorization"] = effective_auth
            headers_opt = []
            if ffmpeg_headers:
                header_blob = "".join(
                    f"{name}: {value}\r\n" for name, value in ffmpeg_headers.items()
                )
                headers_opt = ["-headers", header_blob]
            # sob SOCKS/Tor, envelopa em torsocks para tunelar sem vazar o IP real
            # (ffmpeg não fala SOCKS nativamente); --isolate-user isola o DNS também.
            prefix = (
                [_TORSOCKS_BIN, "--isolate"]
                if USE_TORSOCKS_FOR_FFMPEG and _TORSOCKS_BIN
                else []
            )
            _await_probe_memory_headroom()
            prlimit = shutil.which("prlimit")
            if prlimit:
                # Streams hostis derrubam o ffmpeg (SIGSEGV/SIGABRT) com
                # frequência; core=0 evita que cada crash esperado grave um
                # coredump e polua o journal do host com centenas de linhas.
                limits = ["--core=0"]
                if DEFAULT_FFMPEG_MEMORY_LIMIT_MIB > 0:
                    limits.append(
                        f"--as={DEFAULT_FFMPEG_MEMORY_LIMIT_MIB * 1024 * 1024}"
                    )
                prefix = [prlimit, *limits, "--", *prefix]
            resource_options: list[str] = []
            if DEFAULT_FFMPEG_MAX_ALLOC_BYTES > 0:
                resource_options += [
                    "-max_alloc",
                    str(DEFAULT_FFMPEG_MAX_ALLOC_BYTES),
                ]
            if DEFAULT_FFMPEG_PROBESIZE > 0:
                resource_options += ["-probesize", str(DEFAULT_FFMPEG_PROBESIZE)]
            if DEFAULT_FFMPEG_ANALYZE_DURATION_US > 0:
                resource_options += [
                    "-analyzeduration",
                    str(DEFAULT_FFMPEG_ANALYZE_DURATION_US),
                ]
            # Mesmo motivo do Dockerfile: limita arenas do glibc para o ffmpeg 7
            # caber no prlimit --as fora do contêiner também.
            probe_env = {
                **os.environ,
                "MALLOC_ARENA_MAX": os.environ.get("MALLOC_ARENA_MAX", "2"),
            }
            try:
                proc = subprocess.run(
                    [
                        *prefix,
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        *resource_options,
                        "-user_agent",
                        effective_user_agent,
                        *headers_opt,
                        # Opção de ENTRADA: limita as threads do decoder. Depois do
                        # -i ela só vale para a saída; o h264/hevc do ffmpeg 7 abria
                        # threads por núcleo e estourava o prlimit --as com
                        # "get_buffer() failed"/"pthread_create() failed" (A/B de
                        # 2026-11-14: 57/100 -> 75/100 no controle, 2/44 -> 43/44
                        # nos streams perdidos na full).
                        "-threads",
                        str(DEFAULT_FFMPEG_THREADS),
                        "-i",
                        clean_url,
                        "-t",
                        "6",
                        "-progress",
                        "pipe:1",
                        "-nostats",
                        "-threads",
                        str(DEFAULT_FFMPEG_THREADS),
                        "-f",
                        "null",
                        "-",
                    ],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=active_probe_timeout,
                    env=probe_env,
                )
                if proc.returncode < 0:
                    signum = -proc.returncode
                    try:
                        signal_name = signal.Signals(signum).name
                    except ValueError:
                        signal_name = f"SIG{signum}"
                    return False, f"[transient] ffmpeg_signal={signal_name}"
                if proc.returncode:
                    return False, _ffmpeg_failure(proc.stderr or "")
                if not _ffmpeg_media_complete(proc.stdout or ""):
                    return False, "[transient] ffmpeg_incomplete"
                return True, "ok"
            except subprocess.TimeoutExpired:
                return False, "timeout"

        if curl:
            if preflighted or preflight_code is not None:
                return True, f"http={preflight_code}"
            cmd = [
                curl,
                "-L",
                "-sS",
                "--max-time",
                str(timeout),
                "--max-filesize",
                str(CURL_PROBE_MAX_FILESIZE),
                "-A",
                effective_user_agent,
            ]
            for header_name, header_value in playback_headers.items():
                cmd += ["-H", f"{header_name}: {header_value}"]
            if effective_auth:
                cmd += ["-H", f"Authorization: {effective_auth}"]
            cmd += ["-o", "/dev/null", "-w", "%{http_code}", clean_url]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=timeout + 3,
                )
                code = (proc.stdout or "").strip()
                return (
                    code.startswith("2") or code.startswith("3"),
                    f"http={code or '000'}",
                )
            except subprocess.TimeoutExpired:
                return False, "timeout"

        if scheme in {"http", "https"}:
            request_headers = {
                "User-Agent": effective_user_agent,
                **playback_headers,
            }
            if effective_auth:
                request_headers["Authorization"] = effective_auth
            request = Request(clean_url, headers=request_headers)
            opener = _build_urllib_opener()
            try:
                response = (
                    opener.open(request, timeout=timeout)
                    if opener
                    else urlopen(request, timeout=timeout)
                )
                with response:
                    status_code = int(response.getcode() or 0)
                    response.read(1)
                return (
                    200 <= status_code < 400,
                    f"http={status_code or '000'} (urllib)",
                )
            except (TimeoutError, socket.timeout):
                return False, "timeout"
            except OSError as exc:
                return False, f"urllib={str(exc)[:480]}"

    return False, "protocolo requer ffmpeg ou curl"


def validate_stream_timed(
    url: str,
    timeout: int,
    user_agent: str,
    *,
    auth: str | None = None,
    limiter: HostRateLimiter | None = None,
    preflighted: bool = False,
    headers: dict[str, str] | None = None,
    max_retries: int | None = None,
) -> tuple[bool, str, float]:
    """Wrapper de `validate_stream` que mede latência de parede em ms (P4-FEAT-019).

    Mantém `validate_stream` com assinatura/retorno `(ok, detail)` intactos para
    não quebrar mocks e chamadas existentes; aqui apenas cronometramos a chamada.
    `time.monotonic()` é usado por ser imune a ajustes do relógio de parede.
    """
    start = time.monotonic()
    attempts = 1 + max(0, int(globals().get("DEFAULT_ACTIVE_TRANSIENT_RETRIES", 1)))
    # Env vence o default importado (testes monkeypatcham o env).
    try:
        attempts = 1 + max(
            0, int(os.environ.get("IPTV_ACTIVE_TRANSIENT_RETRIES", str(attempts - 1)))
        )
    except ValueError:
        pass
    if max_retries is not None:
        attempts = 1 + max(0, max_retries)
    attempts = max(1, attempts)
    retries_used = 0
    attempt = 0
    while True:
        probe_kwargs: dict[str, Any] = {
            "auth": auth,
            "limiter": limiter,
        }
        if preflighted:
            probe_kwargs["preflighted"] = True
        if headers:
            probe_kwargs["headers"] = headers
        ok, detail = validate_stream(
            url,
            timeout,
            user_agent,
            **probe_kwargs,
        )
        attempt += 1
        # A última tentativa sempre sai pelo ``break`` (``attempt >= attempts``).
        if ok or attempt >= attempts or not _is_transient_for_retry(detail):
            break
        retries_used += 1
    if retries_used:
        detail = f"{detail} | retry={retries_used}"
    latency_ms = round((time.monotonic() - start) * 1000.0, 2)
    return ok, detail, latency_ms


_DEFAULT_VALIDATE_STREAM = validate_stream
_DEFAULT_VALIDATE_STREAM_TIMED = validate_stream_timed


_EXTINF_HEAD_RE = re.compile(r"^(#EXTINF:[^\s,]*)([ ,])(.*)$", re.DOTALL)


def _apply_logo_overrides(
    overrides: dict[str, str], *, replace_existing: set[str] | None = None
) -> int:
    """Adota logos acessíveis nas playlists correntes.

    Por padrão só preenche atributos ausentes. URLs presentes em
    ``replace_existing`` tiveram a logo declarada comprovadamente inacessível e
    podem substituí-la pelo fallback validado; com fallback vazio, a perdem.
    """
    replace_existing = replace_existing or set()
    if not overrides:
        return 0
    targets = sorted(CURRENT_DIR.glob("*.m3u"))
    if PROFILE_CURRENT_DIR.is_dir():
        targets.extend(sorted(PROFILE_CURRENT_DIR.glob("*.m3u")))
    changed_total = 0
    for path in targets:
        # Streaming linha a linha: ``read_text`` + ``splitlines`` + ``join``
        # mantinham três cópias do arquivo em memória. Com o pool de
        # 2026-12-03 (master e VOD com milhões de entradas) o processo passou
        # de 13 GiB no fim dos logos e o daily morreu por OOM após 31 h.
        # A primeira passagem só procura uma adoção; arquivo sem nenhuma
        # (VOD, normalizado) não é reescrito.
        if not _logo_override_lines(path, overrides, replace_existing, None):
            continue
        tmp = path.with_name(f".{path.name}.{os.getpid()}.logos.tmp")
        try:
            with tmp.open("w", encoding="utf-8", newline="") as out:
                changed = _logo_override_lines(path, overrides, replace_existing, out)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        changed_total += changed
    return changed_total


_LOGO_ATTR_RE = re.compile(r'\s+tvg-logo="[^"]*"')


def _logo_override_lines(
    path: Path,
    overrides: Mapping[str, str],
    replace_existing: set[str],
    out: TextIO | None,
) -> int:
    """Aplica as adoções de ``path`` em streaming, escrevendo em ``out``.

    Sem ``out`` apenas detecta se existe ao menos uma adoção e para nela.
    ``pending`` guarda o ``#EXTINF`` e as diretivas até a URL do stream,
    única parte do arquivo que precisa ficar em memória.
    """
    changed = 0
    pending: list[str] = []

    def flush() -> None:
        if out is not None:
            out.writelines(pending)
        pending.clear()

    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped.startswith("#EXTINF:"):
                flush()
                pending.append(line)
                continue
            if not stripped or stripped.startswith("#") or not pending:
                if pending:
                    pending.append(line)
                elif out is not None:
                    out.write(line)
                continue
            logo = overrides.get(stripped)
            extinf = pending[0]
            if logo is not None:
                if 'tvg-logo="' in extinf:
                    if stripped in replace_existing:
                        attribute = f' tvg-logo="{escape_attr(logo)}"' if logo else ""
                        pending[0] = _LOGO_ATTR_RE.sub(
                            attribute.replace("\\", r"\\"), extinf, count=1
                        )
                        changed += 1
                elif logo and (match := _EXTINF_HEAD_RE.match(extinf)):
                    head, sep, rest = match.groups()
                    glue = " " if sep == " " else ","
                    pending[0] = f'{head} tvg-logo="{escape_attr(logo)}"{glue}{rest}'
                    changed += 1
                if changed and out is None:
                    return changed
            pending.append(line)
            flush()
    flush()
    return changed


_COUNTRY_NAME_TO_CODE = {
    "argentina": "ar",
    "australia": "au",
    "brasil": "br",
    "brazil": "br",
    "canada": "ca",
    "chile": "cl",
    "colombia": "co",
    "deutschland": "de",
    "ecuador": "ec",
    "espana": "es",
    "españa": "es",
    "france": "fr",
    "germany": "de",
    "italia": "it",
    "italy": "it",
    "mexico": "mx",
    "méxico": "mx",
    "peru": "pe",
    "perú": "pe",
    "portugal": "pt",
    "spain": "es",
    "united kingdom": "gb",
    "united states": "us",
    "uruguay": "uy",
    "venezuela": "ve",
}


def _entry_logo_country(entry: Entry) -> str:
    """Infere país sem forçar Brasil em canais realmente globais."""
    if curated := channel_country(
        entry.title, str(entry.attrs.get("tvg-id", "")), entry.source
    ):
        return curated
    for raw in (
        str(entry.attrs.get("tvg-country", "")),
        str(entry.attrs.get("country", "")),
    ):
        value = raw.strip().casefold()
        if re.fullmatch(r"[a-z]{2}", value):
            return value
        if value in _COUNTRY_NAME_TO_CODE:
            return _COUNTRY_NAME_TO_CODE[value]
    tvg_id = str(entry.attrs.get("tvg-id", "")).casefold()
    if match := re.search(r"\.([a-z]{2})$", tvg_id):
        return match.group(1)
    if structured := _structured_country("", tvg_id, ""):
        return structured
    group = entry.source_group.casefold()
    if structured := _structured_country(group, "", ""):
        return structured
    # Grupo operacional com país explícito ("Portugal Esportes",
    # "country-br-ramys"): o rótulo do upstream identifica o mercado do
    # canal mesmo quando a fonte agregadora tem outro prefixo
    # (ex.: "Portugal Sportv" dentro de br-galsfw-live é conteúdo PT).
    # Só topônimos inequívocos entram aqui — nunca palavra de marca.
    for placename, code in (
        ("portugal", "pt"),
        ("portuguesa", "pt"),
        ("português", "pt"),
        ("portugues", "pt"),
        ("brasil", "br"),
        ("brazil", "br"),
        ("españa", "es"),
        ("espana", "es"),
        ("argentina", "ar"),
        ("méxico", "mx"),
        ("mexico", "mx"),
        ("colombia", "co"),
        ("colômbia", "co"),
        ("chile", "cl"),
        ("uruguay", "uy"),
        ("uruguai", "uy"),
    ):
        if placename in group:
            return code
    if match := re.search(r"(?:^|/)(?:country/)?([a-z]{2})(?:/|$)", group):
        return match.group(1)
    source_folded = entry.source.casefold()
    if match := re.match(r"^([a-z]{2})[-_]", source_folded):
        return match.group(1)
    # Fonte global com sufixo de país ("global-bugsfree-br"): a única pista
    # de mercado está no fim do nome, sem prefixo xx-. Aceita só quando o
    # tvg-id também não termina em .xx (esse já teria retornado acima).
    if (match := re.search(r"[-_]([a-z]{2})$", source_folded)) and (
        match.group(1) not in _SOURCE_SUFFIX_NOT_COUNTRY
    ):
        return match.group(1)
    return ""


# Sufixos de duas letras que nomeiam formato, não mercado: "latam-maximax150-tv"
# virava Tuvalu e 71 títulos LATAM caíam no índice de logo de um país sem canal.
_SOURCE_SUFFIX_NOT_COUNTRY = frozenset({"tv", "fm", "hd", "sd", "hq", "lq", "ok"})


def _logo_tvg_identity(entry: Entry) -> tuple[str, str]:
    """Identidade forte por tvg-id, sempre isolada por país."""
    tvg_id = normalize_tvg_id(str(entry.attrs.get("tvg-id", ""))).casefold()
    tvg_id = tvg_id.split("@", 1)[0].strip()
    if not tvg_id:
        return ("", "")
    return (tvg_id, _entry_logo_country(entry))


def _logo_identity(entry: Entry) -> tuple[str, str]:
    """Identidade de canal usada para herdar logo entre fontes diferentes.

    Título normalizado (sem sufixo técnico) mais país, para não unir um "Globo"
    brasileiro a um homônimo de outro mercado. Título vazio devolve identidade
    vazia, que o chamador ignora.
    """
    title = normalize_channel_title(entry.title)
    if not title:
        return ("", "")
    # Mesma remoção de ruído da busca no índice: irmãos vindos de fontes
    # diferentes ("jtbc brasil br tenorioabs" vs "jtbc") agrupam na mesma
    # identidade e herdam a logo verificada. Afeta só logos, nunca streams.
    country = _entry_logo_country(entry)
    title = _denoise_logo_title(title, _source_noise_tokens(entry.source), country)
    if not title:
        return ("", "")
    return (title, country)


def _safe_logo_source_label(value: str) -> str:
    """Mantém nomes operacionais úteis sem copiar URL/credencial para D10."""
    cleaned = value.strip()
    parsed = urlsplit(cleaned)
    if (
        parsed.scheme
        or "@" in cleaned
        or re.search(r"(?i)(?:token|secret|password|api[_-]?key)\s*=", cleaned)
    ):
        digest = hashlib.sha256(cleaned.encode()).hexdigest()[:12]
        return f"source-{digest}"
    return slugify(cleaned)[:80] or "unknown"


def _safe_logo_report_title(value: str) -> str:
    """Normaliza canal, substituindo texto que pareça URL/segredo por hash."""
    cleaned = value.strip()
    if re.search(
        r"(?i)(?:https?://|(?:token|secret|password|api[_-]?key)\s*=)",
        cleaned,
    ):
        digest = hashlib.sha256(cleaned.encode()).hexdigest()[:12]
        return f"title-{digest}"
    return normalize_channel_title(cleaned)


def _logo_alias_suggestions(
    rows: list[dict[str, object]], logo_index=None, *, limit: int = 150
) -> list[dict[str, object]]:
    """Sugere aliases exatos verificados contra o índice (só sugestão).

    Para títulos sem acerto no próprio país, verifica se o slug denoised
    existe no índice sob OUTRO país. Quase sempre é falso cognato
    ("sbs" australiana vs coreana) — por isso nada é aplicado: um humano
    confirma o arquivo real e adiciona em config/logo_aliases.txt.
    Slugs curtos (<3) são ignorados (ex.: "a" casaria com qualquer coisa).
    """
    suggestions: list[dict[str, object]] = []
    if logo_index is None:
        return suggestions
    by_country = getattr(logo_index, "by_country_slug", None) or {}
    for row in rows[: max(0, limit)]:
        country = str(row.get("country", "")).casefold()
        title = str(row.get("normalized_title", ""))
        sources = row.get("sources") or []
        top_source = ""
        if isinstance(sources, list) and sources and isinstance(sources[0], dict):
            top_source = str(sources[0].get("name", ""))
        denoised = _denoise_logo_title(title, _source_noise_tokens(top_source), country)
        slug = _logo_slug(denoised)
        if len(slug) < 3:
            continue
        hits: dict[str, list[str]] = {}
        for code, slugs in by_country.items():
            if code == country:
                continue
            paths = slugs.get(slug, ())
            if paths:
                hits[code] = list(paths[:2])
        if hits:
            suggestions.append(
                {
                    "country": country,
                    "title": title,
                    "slug": slug,
                    "streams": row.get("streams", 0),
                    "file_countries": sorted(hits),
                    "example_files": hits,
                }
            )
    return suggestions


def _logo_unmatched_report(
    entries: list[Entry],
    indexed_entry_ids: set[int],
    *,
    today: str,
    index_source: str,
    index_tree_sha: str,
    logo_index=None,
) -> dict[str, object]:
    """Ranking D10 seguro para criar aliases exatos no índice curado."""
    grouped: dict[tuple[str, str], collections.Counter[str]] = {}
    unmatched_streams = 0
    for entry in entries:
        country = _entry_logo_country(entry)
        if not country or id(entry) in indexed_entry_ids:
            continue
        title = _safe_logo_report_title(entry.title)
        if not title:
            continue
        # Use o mesmo saneamento do lookup para tornar o ranking acionável.
        title = _denoise_logo_title(title, _source_noise_tokens(entry.source), country)
        if not title:
            continue
        unmatched_streams += 1
        grouped.setdefault((country, title), collections.Counter())[
            _safe_logo_source_label(entry.source)
        ] += 1

    ranked = sorted(
        grouped.items(),
        key=lambda item: (
            -sum(item[1].values()),
            item[0][0],
            item[0][1],
        ),
    )
    rows = [
        {
            "country": country,
            "normalized_title": title,
            "streams": sum(sources.values()),
            "sources": [
                {"name": name, "streams": count}
                for name, count in sorted(
                    sources.items(), key=lambda item: (-item[1], item[0])
                )
            ],
        }
        for (country, title), sources in ranked[:DEFAULT_LOGO_UNMATCHED_REPORT_LIMIT]
    ]
    return {
        "schema": "iptv-logo-unmatched/v2",
        "today": today,
        "matching_policy": "country_plus_exact_alias",
        "fuzzy_matching": False,
        "contains_urls": False,
        "index_source": _safe_logo_source_label(index_source),
        "index_tree_sha": index_tree_sha,
        "unmatched_streams": unmatched_streams,
        "unmatched_unique_titles": len(grouped),
        "reported_titles": len(rows),
        "report_limit": DEFAULT_LOGO_UNMATCHED_REPORT_LIMIT,
        "next_action": (
            "confirmar o arquivo real no indice e adicionar somente um alias exato "
            "para os titulos de maior volume"
        ),
        "rows": rows,
        "alias_suggestions": _logo_alias_suggestions(rows, logo_index),
    }


def _definitive_logo_failure(result: LogoResult) -> bool:
    return result.status in {"blocked", "invalid", "too_large"} or (
        result.http_status in {404, 410}
    )


def _logo_coverage_percentages(
    values: dict[str, dict[str, int]],
) -> dict[str, dict[str, int | float]]:
    return {
        key: {
            **value,
            "accessible_pct": round(
                value.get("accessible", 0) / value.get("streams", 0) * 100, 2
            )
            if value.get("streams", 0)
            else 0.0,
        }
        for key, value in values.items()
    }


@pipeline_stage
def scan_logos(input_file: Path | None = None) -> dict[str, object]:
    """Coleta opcional de logos; falhas não afetam a playlist funcional."""
    today = report_date_str()
    input_file = input_file or (CURRENT_DIR / "normalized.m3u")
    if not input_file.exists():
        raise FileNotFoundError(f"playlist nao encontrada: {input_file}")
    source = SourceSpec(input_file.stem, str(input_file), "normalized", "logo", "logo")
    entries = list(iter_playlist_file(input_file, source))
    # Logo que a fonte repete em canais sem relação entre si vale como ausente:
    # o canal segue para os índices e, sem nada lá, fica com as iniciais.
    placeholder_logos = shared_placeholder_logos(
        (entry.title, logo)
        for entry in entries
        if (logo := str(entry.attrs.get("tvg-logo", "")).strip())
    )
    placeholder_urls: set[str] = set()
    for entry in entries:
        if str(entry.attrs.get("tvg-logo", "")).strip() in placeholder_logos:
            del entry.attrs["tvg-logo"]
            placeholder_urls.add(entry.url)
    if placeholder_urls:
        feedback(
            f"logos: {len(placeholder_logos)} logos genéricas de fonte retiradas "
            f"de {len(placeholder_urls)} streams"
        )
    declared = [
        (entry, logo)
        for entry in entries
        if (logo := normalize_logo_reference(str(entry.attrs.get("tvg-logo", ""))))
    ]
    invalid_declared = sum(
        1
        for entry in entries
        if str(entry.attrs.get("tvg-logo", "")).strip()
        and not normalize_logo_reference(str(entry.attrs.get("tvg-logo", "")))
    )
    logo_index = load_tv_logo_index(
        DATA_DIR / "cache" / "tv_logos_index.json",
        ttl_seconds=DEFAULT_LOGO_INDEX_TTL,
        timeout_seconds=DEFAULT_LOGO_INDEX_TIMEOUT,
    )
    feedback(
        f"logos: índice tv-logos source={logo_index.source} "
        f"entries={logo_index.entries}"
        + (f" error={logo_index.error}" if logo_index.error else "")
    )
    logo_alias_index = load_logo_aliases(CONFIG_DIR / "logo_aliases.txt")
    alias_count = sum(len(slugs) for slugs in logo_alias_index.values())
    if alias_count:
        feedback(f"logos: {alias_count} aliases exatos carregados de logo_aliases.txt")
    channel_logo_index = (
        load_channel_logo_index(
            DATA_DIR / "cache" / "iptv_org_logos.json",
            ttl_seconds=DEFAULT_LOGO_INDEX_TTL,
            timeout_seconds=DEFAULT_LOGO_INDEX_TIMEOUT,
        )
        if DEFAULT_LOGO_CHANNEL_INDEX
        else ChannelLogoIndex.empty(source="disabled")
    )
    if DEFAULT_LOGO_CHANNEL_INDEX:
        # Catálogo de referência de canais (país, categorias, adulto): o Hub e
        # a playlist por país leem este cache; ver channel_reference.
        reference_status = channel_reference.refresh_cache(
            DATA_DIR / "cache" / channel_reference.CACHE_NAME,
            timeout_seconds=max(DEFAULT_LOGO_INDEX_TIMEOUT, 30),
        )
        feedback(f"logos: catálogo de referência iptv-org {reference_status}")
    feedback(
        f"logos: índice iptv-org por id source={channel_logo_index.source} "
        f"entries={channel_logo_index.entries}"
        + (f" error={channel_logo_index.error}" if channel_logo_index.error else "")
    )
    all_rows_by_entry: dict[int, list[tuple[Entry, str, str, int]]] = {}
    primary_rows: list[tuple[Entry, str, str, int]] = []
    for entry in entries:
        candidates = logo_candidates(
            title=entry.title,
            tvg_id=str(entry.attrs.get("tvg-id", "")),
            explicit_url=str(entry.attrs.get("tvg-logo", "")),
            country_code=_entry_logo_country(entry),
            fallback_with_explicit=True,
            index=logo_index,
            channel_index=channel_logo_index,
            source=entry.source,
            alias_index=logo_alias_index,
            limit=DEFAULT_LOGO_CANDIDATE_LIMIT,
        )
        rows = [(entry, url, origin, priority) for url, origin, priority in candidates]
        all_rows_by_entry[id(entry)] = rows
        explicit_rows = [row for row in rows if row[2] == "playlist_explicit"]
        primary_rows.extend(explicit_rows or rows)
    all_candidate_rows = [row for rows in all_rows_by_entry.values() for row in rows]
    cached_urls: set[str] = set()
    latest_by_url: dict[str, dict[str, object]] = {}
    results: dict[str, LogoResult] = {}
    with catalog_shadow() as catalog:
        if catalog is not None:
            latest_by_url = catalog.latest_logo_observations(
                url for _entry, url, _origin, _priority in all_candidate_rows
            )
            cache_now = datetime.now(timezone.utc)
            for url, cached in latest_by_url.items():
                fresh = bool(cached.get("fresh"))
                if fresh and (
                    cached.get("http_status") == 429
                    or str(cached.get("status") or "") in {"rate_limited", "deferred"}
                ):
                    try:
                        checked_at = datetime.fromisoformat(
                            str(cached.get("checked_at") or "")
                        )
                        if checked_at.tzinfo is None:
                            checked_at = checked_at.replace(tzinfo=timezone.utc)
                        fresh = (
                            cache_now - checked_at
                        ).total_seconds() < DEFAULT_LOGO_TRANSIENT_TTL
                    except ValueError:
                        fresh = False
                if not fresh:
                    continue
                cached_urls.add(url)
                results[url] = LogoResult(
                    url=url,
                    status=str(cached["status"]),
                    content_type=str(cached["content_type"] or ""),
                    bytes_count=int(cast(Any, cached["bytes"] or 0)),
                    sha256=str(cached["sha256"] or ""),
                    http_status=(
                        int(cast(Any, cached["http_status"]))
                        if cached["http_status"] is not None
                        else None
                    ),
                    error=str(cached["error_sanitized"] or ""),
                    duration_ms=float(cast(Any, cached["duration_ms"] or 0.0)),
                    final_url=str(cached["final_url_ref"] or ""),
                    etag=str(cached["etag"] or ""),
                    last_modified=str(cached["last_modified"] or ""),
                )
    revalidated_not_modified = 0
    logo_scan_state = LogoScanState()

    def resolve_rows(rows: list[tuple[Entry, str, str, int]]) -> None:
        nonlocal revalidated_not_modified
        to_scan = list(
            dict.fromkeys(
                url for _entry, url, _origin, _priority in rows if url not in results
            )
        )
        if not to_scan:
            return
        # O orçamento por host (i.imgur.com: 300 de ~5 mil URLs por run) é gasto
        # na ordem da fila. Nunca checadas e observações mais antigas primeiro
        # fazem o orçamento girar pelo acervo, em vez de revalidar sempre o
        # mesmo começo da playlist.
        to_scan.sort(
            key=lambda url: str((latest_by_url.get(url) or {}).get("checked_at") or "")
        )
        validators = {
            url: (
                str(latest_by_url[url].get("etag") or ""),
                str(latest_by_url[url].get("last_modified") or ""),
            )
            for url in to_scan
            if url in latest_by_url
        }
        scanned = run_logo_scan(
            urls=to_scan,
            timeout_seconds=DEFAULT_LOGO_TIMEOUT,
            max_bytes=DEFAULT_LOGO_MAX_BYTES,
            concurrency=DEFAULT_LOGO_CONCURRENCY,
            max_per_host=DEFAULT_LOGO_MAX_PER_HOST,
            validators=validators,
            user_agent=LOGO_USER_AGENT,
            rate_limited_hosts=LOGO_RATE_LIMITED_HOSTS,
            rate_limited_host_budget=DEFAULT_LOGO_RATE_LIMIT_HOST_BUDGET,
            rate_limited_host_interval_seconds=DEFAULT_LOGO_RATE_LIMIT_HOST_INTERVAL,
            rate_limit_default_cooldown_seconds=DEFAULT_LOGO_RATE_LIMIT_COOLDOWN,
            state=logo_scan_state,
            cache_dir=DATA_DIR / "cache" / "logo_proxy",
            cache_max_bytes=DEFAULT_LOGO_CACHE_MAX_BYTES,
            progress=lambda completed, total: (
                feedback(
                    f"logos: {completed}/{total} ({completed / max(1, total) * 100:.1f}%)"
                )
                if completed == 1 or completed % 500 == 0 or completed == total
                else None
            ),
        )
        for url, result in scanned.items():
            previous = latest_by_url.get(url)
            # Adiado pelo orçamento do host (i.imgur.com ~5 mil URLs vs 300
            # requisições/run): mantém a última logo acessível, ainda vencida,
            # em vez de derrubar o stream para "sem logo". A validade antiga é
            # preservada (cached_urls) para a URL voltar à fila do orçamento.
            stale_accessible = (
                result.status == "deferred"
                and previous is not None
                and previous.get("status") == "accessible"
            )
            if previous is None or (
                result.status != "not_modified" and not stale_accessible
            ):
                results[url] = result
                continue
            if stale_accessible:
                cached_urls.add(url)
            else:
                revalidated_not_modified += 1
            results[url] = LogoResult(
                url=url,
                status=str(previous["status"]),
                content_type=str(previous["content_type"] or ""),
                bytes_count=int(cast(Any, previous["bytes"] or 0)),
                sha256=str(previous["sha256"] or ""),
                http_status=(
                    304
                    if not stale_accessible
                    else cast(Any, previous.get("http_status"))
                ),
                error="",
                duration_ms=result.duration_ms,
                final_url=result.final_url or str(previous["final_url_ref"] or ""),
                etag=result.etag or str(previous["etag"] or ""),
                last_modified=(
                    result.last_modified or str(previous["last_modified"] or "")
                ),
            )

    resolve_rows(primary_rows)

    # Uma logo explícita morta não bloqueia mais o fallback para sempre. O
    # segundo lote só contém canais cuja prioridade 1 falhou, preservando custo
    # e limites por host quando a logo declarada está saudável.
    fallback_rows: list[tuple[Entry, str, str, int]] = []
    for entry in entries:
        rows = all_rows_by_entry.get(id(entry), [])
        explicit_rows = [row for row in rows if row[2] == "playlist_explicit"]
        if not explicit_rows:
            continue
        explicit_result = results.get(explicit_rows[0][1])
        if explicit_result is None or explicit_result.status != "accessible":
            fallback_rows.extend(row for row in rows if row[2] != "playlist_explicit")
    resolve_rows(fallback_rows)
    fallback_urls_by_entry: dict[int, set[str]] = {}
    for entry, url, _origin, _priority in fallback_rows:
        fallback_urls_by_entry.setdefault(id(entry), set()).add(url)
    candidate_rows = primary_rows + fallback_rows
    indexed_entry_ids = {
        id(entry)
        for entry, _url, origin, _priority in all_candidate_rows
        if origin in {"iptv_org_channel", "curated_alias", "curated_indexed"}
    }
    index_eligible_entry_ids = {
        id(entry) for entry in entries if _entry_logo_country(entry)
    }
    unmatched_report = _logo_unmatched_report(
        entries,
        indexed_entry_ids,
        today=today,
        index_source=logo_index.source,
        index_tree_sha=logo_index.tree_sha,
        logo_index=logo_index,
    )
    selected_rows_by_entry: dict[int, list[tuple[Entry, str, str, int]]] = {}
    for row in candidate_rows:
        selected_rows_by_entry.setdefault(id(row[0]), []).append(row)
    statuses: dict[str, int] = {}
    extensions: dict[str, int] = {}
    mime_types: dict[str, int] = {}
    by_source: dict[str, dict[str, int]] = {}
    by_group: dict[str, dict[str, int]] = {}
    by_country: dict[str, dict[str, int]] = {}
    by_category: dict[str, dict[str, int]] = {}
    for _entry, url in declared:
        result = results[url]
        statuses[result.status] = statuses.get(result.status, 0) + 1
        suffix = Path(urlparse(url).path).suffix.lower().lstrip(".") or "unknown"
        extensions[suffix] = extensions.get(suffix, 0) + 1
        if result.content_type:
            mime_types[result.content_type] = mime_types.get(result.content_type, 0) + 1
    candidate_statuses: dict[str, int] = {}
    used_candidate_urls = {url for _entry, url, _origin, _priority in candidate_rows}
    for url in used_candidate_urls:
        result = results[url]
        candidate_statuses[result.status] = candidate_statuses.get(result.status, 0) + 1

    streams_with_accessible_logo = 0
    adopted_logos: dict[str, str] = {}
    replace_existing_logos: set[str] = set()
    fallback_successes = 0
    sibling_logos: dict[tuple[str, str, str], str] = {}
    sibling_missing: list[tuple[Entry, list[tuple[str, str, str]]]] = []
    for entry in entries:
        entry_rows = selected_rows_by_entry.get(id(entry), [])
        candidate_results = [results[row[1]] for row in entry_rows if row[1] in results]
        accessible_results = [
            results[row[1]]
            for row in entry_rows
            if row[1] in results and results[row[1]].status == "accessible"
        ]
        # ``fallback_attempted`` descreve somente a segunda passagem, feita
        # quando uma logo explícita falha. Mantenha o sucesso no mesmo
        # universo: candidatos indexados de primeira prioridade para entradas
        # sem logo explícita são adoções, mas não fallbacks.
        fallback_accessible = any(
            url in results and results[url].status == "accessible"
            for url in fallback_urls_by_entry.get(id(entry), ())
        )
        explicit_url = normalize_logo_reference(str(entry.attrs.get("tvg-logo", "")))
        explicit_accessible = bool(
            explicit_url
            and explicit_url in results
            and results[explicit_url].status == "accessible"
        )
        accessible = bool(accessible_results)
        observed = bool(candidate_results)
        streams_with_accessible_logo += int(accessible)
        fallback_successes += int(fallback_accessible)
        if accessible and not explicit_accessible and entry.url not in adopted_logos:
            adopted_logos[entry.url] = accessible_results[0].url
            if explicit_url:
                replace_existing_logos.add(entry.url)
        category = classify_category(
            entry.title,
            entry.attrs,
            source_group_raw=str(entry.attrs.get("iptv-group-raw", entry.source_group)),
            source=entry.source,
            url=entry.url,
        )
        for bucket, key in (
            (by_source, entry.source or "unknown"),
            (by_group, entry.source_group or "unknown"),
            (by_country, category.country or "unknown"),
            (by_category, category.genre or "unknown"),
        ):
            coverage_row = bucket.setdefault(
                key,
                {
                    "streams": 0,
                    "declared": 0,
                    "accessible": 0,
                    "inaccessible": 0,
                    "not_tested": 0,
                },
            )
            coverage_row["streams"] += 1
            coverage_row["declared"] += int(
                bool(str(entry.attrs.get("tvg-logo", "")).strip())
            )
            coverage_row["accessible"] += int(accessible)
            coverage_row["inaccessible"] += int(observed and not accessible)
            coverage_row["not_tested"] += int(not observed)
        title_identity = _logo_identity(entry)
        tvg_identity = _logo_tvg_identity(entry)
        identities: list[tuple[str, str, str]] = []
        if tvg_identity[0]:
            identities.append(("tvg_id", tvg_identity[0], tvg_identity[1]))
        if title_identity[0]:
            identities.append(("title", title_identity[0], title_identity[1]))
        if identities:
            if accessible:
                for identity in identities:
                    sibling_logos.setdefault(identity, accessible_results[0].url)
            else:
                sibling_missing.append((entry, identities))

    # O mesmo canal chega por várias fontes: basta uma delas ter logo acessível
    # para as demais herdarem, sem nenhuma requisição extra. É a maior fonte de
    # cobertura disponível de graça — a adivinhação de URL curada acerta menos
    # de 1% das tentativas.
    reused_from_sibling = 0
    reused_from_tvg_id = 0
    if DEFAULT_LOGO_SIBLING_REUSE:
        for entry, identities in sibling_missing:
            matched_identity = next(
                (identity for identity in identities if identity in sibling_logos), None
            )
            if matched_identity is None or entry.url in adopted_logos:
                continue
            adopted_logos[entry.url] = sibling_logos[matched_identity]
            if str(entry.attrs.get("tvg-logo", "")).strip():
                replace_existing_logos.add(entry.url)
            reused_from_sibling += 1
            reused_from_tvg_id += int(matched_identity[0] == "tvg_id")
            category = classify_category(
                entry.title,
                entry.attrs,
                source_group_raw=str(
                    entry.attrs.get("iptv-group-raw", entry.source_group)
                ),
                source=entry.source,
                url=entry.url,
            )
            for bucket, key in (
                (by_source, entry.source or "unknown"),
                (by_group, entry.source_group or "unknown"),
                (by_country, category.country or "unknown"),
                (by_category, category.genre or "unknown"),
            ):
                coverage_row = bucket[key]
                coverage_row["accessible"] += 1
                # Cada entrada sem logo somou 1 em ``inaccessible`` ou em
                # ``not_tested`` deste mesmo balde; um dos dois ainda tem saldo.
                if coverage_row["inaccessible"]:
                    coverage_row["inaccessible"] -= 1
                else:
                    coverage_row["not_tested"] -= 1
        if reused_from_sibling:
            feedback(
                f"logos: {reused_from_sibling} streams herdaram logo de um "
                f"canal irmão já verificado"
            )

    # Um host só é considerado comprovadamente inútil com uma amostra mínima
    # de URLs únicas, zero sucesso e resultados todos definitivos. No primeiro
    # encontro ainda persistimos uma observação por URL (para alimentar o
    # cache); nos runs seguintes, uma amostra por host basta para auditoria.
    host_results: dict[str, dict[str, LogoResult]] = {}
    # Toda candidata passou por ``normalize_logo_reference`` (exige host) e foi
    # resolvida acima: o scanner devolve um resultado por URL pedida.
    for _entry, url, _origin, _priority in candidate_rows:
        host = (urlparse(url).hostname or "").casefold()
        host_results.setdefault(host, {})[url] = results[url]

    zero_access_hosts = {
        host
        for host, host_rows in host_results.items()
        if len(host_rows) >= max(1, DEFAULT_LOGO_DEAD_HOST_MIN_URLS)
        and not any(row.status == "accessible" for row in host_rows.values())
        and all(_definitive_logo_failure(row) for row in host_rows.values())
    }
    # Só estender após duas leituras positivas idênticas. Distribuir o
    # vencimento entre metade e o teto do intervalo adicional evita que
    # todas as logos voltem à fila no mesmo dia. Hits não renovam o prazo.
    stable_ttls: dict[str, int] = {}
    if 0 < DEFAULT_LOGO_TTL < DEFAULT_LOGO_STABLE_TTL:
        extra = DEFAULT_LOGO_STABLE_TTL - DEFAULT_LOGO_TTL
        for url, result in results.items():
            previous = latest_by_url.get(url)
            if (
                url not in cached_urls
                and result.status == "accessible"
                and result.sha256
                and previous is not None
                and previous.get("status") == "accessible"
                and result.sha256 == previous.get("sha256")
            ):
                spread = int(hashlib.sha256(url.encode()).hexdigest()[:8], 16)
                stable_ttls[url] = DEFAULT_LOGO_STABLE_TTL - spread % (extra // 2 + 1)
    suppressed_observations = 0
    suppressed_hosts: set[str] = set()
    with catalog_shadow() as catalog:
        run = current_pipeline_run()
        if catalog is not None and run is not None:
            try:
                catalog.preload_identity_caches(variants=True, logo_assets=True)
                with catalog.transaction():
                    # Merge e normalize já registraram proveniência e estrutura.
                    # Repetir ``record_entry`` para todos os streams aqui fazia
                    # milhares de UPSERTs aleatórios num catálogo de vários GB,
                    # sem acrescentar informação; a observação abaixo cria a
                    # variante pontualmente caso este estágio rode isolado.
                    recorded_dead_urls: set[str] = set()
                    cached_dead_host_sample: set[str] = set()
                    for entry, url, origin, priority in candidate_rows:
                        result = results[url]
                        host = (urlparse(url).hostname or "").casefold()
                        if host in zero_access_hosts:
                            duplicate_url = url in recorded_dead_urls
                            redundant_cached = (
                                url in cached_urls and host in cached_dead_host_sample
                            )
                            if duplicate_url or redundant_cached:
                                suppressed_observations += 1
                                suppressed_hosts.add(host)
                                continue
                            recorded_dead_urls.add(url)
                            if url in cached_urls:
                                cached_dead_host_sample.add(host)
                        ttl = stable_ttls.get(url, DEFAULT_LOGO_TTL)
                        if result.status in {"rate_limited", "deferred"} or (
                            result.http_status == 429
                        ):
                            ttl = min(ttl, DEFAULT_LOGO_TRANSIENT_TTL)
                        if result.status in {"blocked", "invalid", "too_large"} or (
                            result.http_status in {404, 410}
                        ):
                            ttl = max(ttl, DEFAULT_LOGO_NEGATIVE_TTL)
                        refreshed_expires_at = (
                            datetime.now().astimezone() + timedelta(seconds=max(0, ttl))
                        ).isoformat(timespec="seconds")
                        expires_at = (
                            str(latest_by_url[url].get("expires_at") or "")
                            if url in cached_urls
                            else refreshed_expires_at
                        )
                        catalog.record_logo_observation(
                            run,
                            entry,
                            logo_url=url,
                            origin=origin,
                            priority=priority,
                            status=result.status,
                            content_type=result.content_type,
                            bytes_count=result.bytes_count,
                            sha256=result.sha256,
                            http_status=result.http_status,
                            expires_at=expires_at,
                            error=result.error,
                            etag=result.etag,
                            last_modified=result.last_modified,
                            final_url=result.final_url,
                            duration_ms=result.duration_ms,
                        )
            except Exception as exc:
                feedback(
                    f"catalog: nao foi possivel registrar logos ({exc})", level="warn"
                )

    adopted_lines = 0
    # Vazio tira o atributo: a logo genérica sai mesmo sem substituta.
    overrides = {url: "" for url in placeholder_urls} | adopted_logos
    if DEFAULT_LOGO_ADOPT and overrides and current_pipeline_run() is not None:
        # Só durante um daily (staging): as playlists ainda não foram publicadas
        # no snapshot, então a adoção entra na mesma geração atômica.
        adopted_lines = _apply_logo_overrides(
            overrides, replace_existing=replace_existing_logos | placeholder_urls
        )
        feedback(
            f"logos: {len(adopted_logos)} streams adotaram logo acessível "
            f"({adopted_lines} linhas reescritas)"
        )
        if adopted_lines:
            # A adoção muda o M3U depois que o normalize registrou a estrutura
            # renderizada; sem re-registrar, o exportador direto reproduz a
            # versão sem logo e o compare do cutover rejeita o candidato.
            _record_rendered_structure(CURRENT_DIR / "normalized.m3u")

    streams_with_logo_after_reuse = streams_with_accessible_logo + reused_from_sibling
    report = attach_run_metadata(
        {
            "schema": "iptv-logo-report/v1",
            "today": today,
            "input": str(input_file),
            "streams_total": len(entries),
            "with_declared_logo": len(declared),
            "invalid_declared_logo": invalid_declared,
            "without_declared_logo": len(entries) - len(declared),
            "streams_with_accessible_logo": streams_with_logo_after_reuse,
            "streams_without_accessible_logo": len(entries)
            - streams_with_logo_after_reuse,
            "streams_with_accessible_logo_before_reuse": streams_with_accessible_logo,
            "streams_without_accessible_logo_before_reuse": len(entries)
            - streams_with_accessible_logo,
            "unique_logo_urls": len(used_candidate_urls),
            "statuses": dict(sorted(statuses.items())),
            "candidate_statuses": dict(sorted(candidate_statuses.items())),
            "candidate_urls": len(candidate_rows),
            "declared_extensions": dict(sorted(extensions.items())),
            "content_types": dict(sorted(mime_types.items())),
            "by_source": _logo_coverage_percentages(dict(sorted(by_source.items()))),
            "by_group": _logo_coverage_percentages(dict(sorted(by_group.items()))),
            "by_country": _logo_coverage_percentages(by_country),
            "by_category": _logo_coverage_percentages(by_category),
            "timeout_seconds": DEFAULT_LOGO_TIMEOUT,
            "max_bytes": DEFAULT_LOGO_MAX_BYTES,
            "concurrency": DEFAULT_LOGO_CONCURRENCY,
            "max_per_host": DEFAULT_LOGO_MAX_PER_HOST,
            "ttl_seconds": DEFAULT_LOGO_TTL,
            "stable_revalidations": len(stable_ttls),
            "stable_ttl_seconds": DEFAULT_LOGO_STABLE_TTL,
            "negative_ttl_seconds": DEFAULT_LOGO_NEGATIVE_TTL,
            "transient_ttl_seconds": DEFAULT_LOGO_TRANSIENT_TTL,
            "user_agent": LOGO_USER_AGENT,
            "rate_limited_hosts": sorted(LOGO_RATE_LIMITED_HOSTS),
            "rate_limited_host_budget": DEFAULT_LOGO_RATE_LIMIT_HOST_BUDGET,
            "rate_limited_host_interval_seconds": DEFAULT_LOGO_RATE_LIMIT_HOST_INTERVAL,
            "rate_limit_default_cooldown_seconds": DEFAULT_LOGO_RATE_LIMIT_COOLDOWN,
            "candidate_limit": DEFAULT_LOGO_CANDIDATE_LIMIT,
            "cache_max_bytes": DEFAULT_LOGO_CACHE_MAX_BYTES,
            "logo_index_source": logo_index.source,
            "logo_index_entries": logo_index.entries,
            "logo_index_tree_sha": logo_index.tree_sha,
            "channel_logo_index_source": channel_logo_index.source,
            "channel_logo_index_entries": channel_logo_index.entries,
            "channel_logo_index_error": channel_logo_index.error,
            "logo_index_error": logo_index.error,
            "indexed_matches": len(indexed_entry_ids),
            "index_unmatched_entries": len(
                index_eligible_entry_ids - indexed_entry_ids
            ),
            "index_unmatched_unique_titles": unmatched_report[
                "unmatched_unique_titles"
            ],
            "index_unmatched_report": "logo_unmatched.json",
            "cached": len(used_candidate_urls & cached_urls),
            "revalidated_not_modified": revalidated_not_modified,
            "fallback_attempted": len(fallback_rows),
            "fallback_successes": fallback_successes,
            "sibling_reuse_enabled": DEFAULT_LOGO_SIBLING_REUSE,
            "reused_from_sibling": reused_from_sibling,
            "reused_from_tvg_id": reused_from_tvg_id,
            "streams_with_logo_after_reuse": streams_with_logo_after_reuse,
            "adopted_logos": len(adopted_logos),
            "replaced_declared_logos": len(replace_existing_logos),
            "adopted_lines": adopted_lines,
            "placeholder_logos": len(placeholder_logos),
            "placeholder_logo_streams": len(placeholder_urls),
            "zero_access_hosts": len(zero_access_hosts),
            "suppressed_logo_observations": suppressed_observations,
            "suppressed_logo_hosts": len(suppressed_hosts),
        }
    )
    report_dir = REPORTS_DIR / today
    report_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(report_dir / "logo_unmatched.json", unmatched_report)
    atomic_write_json(report_dir / "logo_report.json", report)
    record_run_stage("logos", report)
    return report


_ALERT_DROP_THRESHOLD = float(os.environ.get("IPTV_ALERT_DROP_PCT", "10"))
_ALERT_MIN_ENTRIES = int(os.environ.get("IPTV_ALERT_MIN_ENTRIES", "50"))
_ALERT_HISTORY_DAYS = 7


def _compute_validation_baseline(today: str, source_ranking: list[dict]) -> None:
    """Compara resultados de hoje com baseline histórico e emite alertas se necessário."""
    if not source_ranking:
        return

    # Taxa de sucesso global desta rodada
    total_checked = sum(r.get("tested", r["total"]) for r in source_ranking)
    if total_checked < _ALERT_MIN_ENTRIES:
        return
    total_valid = sum(r["valid"] for r in source_ranking)
    current_rate = (total_valid / total_checked) * 100

    # Coleta histórico dos últimos N dias (excluindo hoje)
    historical_rates: list[float] = []
    historical_sources: dict[str, list[float]] = {}
    from datetime import date, timedelta

    base_date = date.fromisoformat(today)
    for delta in range(1, _ALERT_HISTORY_DAYS + 1):
        day = (base_date - timedelta(days=delta)).isoformat()
        data = read_report_json(REPORTS_DIR, day, "validation.json")
        if not isinstance(data, dict):
            continue
        try:
            checked = data.get("total_checked", 0)
            valid = data.get("valid", 0)
            if checked >= _ALERT_MIN_ENTRIES:
                historical_rates.append((valid / checked) * 100)
            for row in data.get("source_ranking", []) or []:
                if (
                    not isinstance(row, dict)
                    or int(row.get("tested", row.get("total", 0)) or 0) < 10
                ):
                    continue
                historical_sources.setdefault(str(row.get("source", "")), []).append(
                    float(row.get("success_rate", 0) or 0)
                )
        except (
            OSError,
            AttributeError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
            ZeroDivisionError,
        ):
            continue

    if len(historical_rates) < 2:
        return

    baseline = float(statistics.median(historical_rates))
    drop = baseline - current_rate
    if drop >= _ALERT_DROP_THRESHOLD:
        feedback(
            f"ALERTA: taxa de sucesso caiu {drop:.1f}pp em relacao ao baseline "
            f"(hoje={current_rate:.1f}% baseline={baseline:.1f}% "
            f"historico={len(historical_rates)} dias threshold={_ALERT_DROP_THRESHOLD}pp)",
            level="error",
        )
    elif drop >= _ALERT_DROP_THRESHOLD * 0.6:
        feedback(
            f"AVISO: taxa de sucesso {drop:.1f}pp abaixo do baseline "
            f"(hoje={current_rate:.1f}% baseline={baseline:.1f}%)",
            level="warn",
        )

    regressions: list[tuple[float, dict[str, Any], float]] = []
    for row in source_ranking:
        source = str(row.get("source", ""))
        samples = historical_sources.get(source, [])
        if row.get("tested", row.get("total", 0)) < 10 or len(samples) < 2:
            continue
        source_baseline = float(statistics.median(samples))
        source_drop = source_baseline - float(row.get("success_rate", 0) or 0)
        if source_drop >= max(15.0, _ALERT_DROP_THRESHOLD * 1.5):
            regressions.append((source_drop, row, source_baseline))
    for source_drop, row, source_baseline in sorted(
        regressions, key=lambda item: item[0], reverse=True
    )[:10]:
        feedback(
            f"ALERTA fonte={row['source']!r} success_rate={row['success_rate']:.1f}% "
            f"(queda={source_drop:.1f}pp vs mediana própria={source_baseline:.1f}%)",
            level="warn",
        )


# AUD-20: a lista vive em ``validation_outcome``, a definição única.
_HOST_DOWN_MARKERS = validation_outcome.HOST_DOWN_MARKERS


def adaptive_host_timeout(
    latencies_ms: Sequence[float], floor: int, ceiling: int
) -> int:
    """Timeout das retentativas para um host, a partir do que já respondeu.

    p95 das latências de sucesso do host no run, vezes 1,5, mais 2 s; nunca
    abaixo de *floor* (o timeout da retentativa) nem acima de *ceiling*. Com
    menos de 3 amostras não há base: fica o *floor* (AUD-21).
    """
    if len(latencies_ms) < 3:
        return floor
    ordered = sorted(latencies_ms)
    p95 = ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]
    wanted = int(p95 * 1.5 / 1000 + 2 + 0.999)
    return max(floor, min(max(floor, ceiling), wanted))


def _cache_sample_day() -> int:
    """Dia que desloca a janela da reamostra do cache."""
    return datetime.now().toordinal()


def host_valid_ttl(decay_pct: float, ceiling: int, floor: int) -> int:
    """TTL do válido em cache para um host com *decay_pct* de mortas (AUD-22).

    Linear entre o teto (0% de decaimento) e o piso
    (``DEFAULT_CACHE_DECAY_FLOOR_PCT`` ou mais). O teto nunca passa do TTL
    geral do válido.
    """
    top = max(floor, ceiling)
    share = min(1.0, max(0.0, decay_pct / DEFAULT_CACHE_DECAY_FLOOR_PCT))
    return int(round(top - (top - floor) * share))


def _cache_decay_path() -> Path:
    """Decaimento por host medido na revalidação; segue ``DATA_DIR``."""
    if VALIDATION_CACHE_PATH == VOD_VALIDATION_CACHE_PATH:
        return DATA_DIR / "vod_cache_host_decay.json"
    return DATA_DIR / "cache_host_decay.json"


def load_cache_host_decay() -> dict[str, float]:
    """Decaimento (% de mortas) por host da última medição, ``{host: pct}``."""
    try:
        raw = json.loads(_cache_decay_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    hosts = raw.get("hosts") if isinstance(raw, dict) else None
    if not isinstance(hosts, dict):
        return {}
    decay: dict[str, float] = {}
    for host, value in hosts.items():
        try:
            decay[str(host)] = float(value)
        except (TypeError, ValueError):
            continue
    return decay


def update_cache_host_decay(
    by_host: Mapping[str, Sequence[bool]], previous: Mapping[str, float]
) -> dict[str, float]:
    """Funde a amostra do run com a medição anterior (média 50/50) e grava.

    Só hosts com ``DEFAULT_CACHE_DECAY_MIN_SAMPLES`` ou mais entram; os outros
    mantêm o valor anterior.
    """
    merged = dict(previous)
    for host, outcomes in by_host.items():
        if len(outcomes) < DEFAULT_CACHE_DECAY_MIN_SAMPLES:
            continue
        dead_pct = (1 - sum(outcomes) / len(outcomes)) * 100
        old = previous.get(host)
        merged[host] = round(dead_pct if old is None else (dead_pct + old) / 2, 2)
    atomic_write_json(_cache_decay_path(), {"hosts": dict(sorted(merged.items()))})
    return merged


def host_run_healthy(seen: int, ok: int) -> bool:
    """Host que vinha respondendo no run: o breaker exige mais prova (AUD-04)."""
    return (
        seen >= DEFAULT_HOST_CIRCUIT_HEALTHY_MIN_SEEN
        and ok * 100 > DEFAULT_HOST_CIRCUIT_HEALTHY_PCT * seen
    )


def host_circuit_trip_streak(seen: int, ok: int) -> int:
    """Falhas de conexão seguidas que abrem o breaker de um host."""
    base = max(1, DEFAULT_HOST_CIRCUIT_THRESHOLD)
    if host_run_healthy(seen, ok):
        return base * DEFAULT_HOST_CIRCUIT_HEALTHY_FACTOR
    return base


def _is_host_down_failure(detail: str) -> bool:
    """True quando *detail* indica falha de conexão (host inacessível), não uma
    resposta HTTP válida. Alimenta o circuit-breaker por host do validate: um
    ``http=404`` prova que o host vive, um ``timeout``/``=000`` prova o oposto."""
    return validation_outcome.is_host_down(detail)


_PREFLIGHT_ANSWERED_RE = re.compile(r"preflight=http=[23]\d\d")


def _host_answered_preflight(detail: str) -> bool:
    """True quando o preflight HTTP do mesmo stream recebeu 2xx/3xx.

    Um timeout do probe depois disso prova host lento, não host fora do ar. Em
    2026-10-17, via Mullvad, CDNs FAST respondiam ``http=206`` e estouravam o
    probe; contadas como queda, abriram 221 circuitos (130 no dia anterior) e
    pularam centenas de streams vivos.
    """
    return bool(_PREFLIGHT_ANSWERED_RE.search(detail))


# D4: falhas que não provam que o stream morreu. Um 404/403 é veredito; um
# timeout, um 5xx ou um host que colapsou no run é ruído de uma execução.
def _is_inconclusive_failure(detail: str) -> bool:
    """D4: True quando a falha não permite concluir que o stream morreu."""
    return validation_outcome.is_inconclusive(detail)


def _is_transient_for_retry(detail: str) -> bool:
    """True quando a falha merece 1 retry na fase ativa.

    Transitório = host-down (timeout/=000/conexão/DNS) ou 5xx/429/rate_limit.
    4xx/auth/conteúdo são vereditos definitivos e jamais são repetidos.
    """
    return validation_outcome.is_transient(detail)


def resolve_full_gate_mode() -> str:
    """Modo efetivo do full gate: `audit` (padrão) ou `enforcing`."""
    mode = (os.environ.get("IPTV_FULL_GATE_MODE", None) or "").strip().lower()
    if mode in {"audit", "enforcing"}:
        return mode
    fallback = str(globals().get("DEFAULT_FULL_GATE_MODE", "enforcing")).lower()
    return fallback if fallback in {"audit", "enforcing"} else "enforcing"


def resolve_full_max_transient_pct() -> float:
    """Teto efetivo de transitórios do full gate (padrão 20%)."""
    raw = os.environ.get("IPTV_FULL_MAX_TRANSIENT_PCT", None)
    if raw is not None:
        try:
            value = float(raw)
            if 0 <= value <= 100:
                return value
        except ValueError:
            pass
    try:
        fallback = float(globals().get("DEFAULT_FULL_MAX_TRANSIENT_PCT", 20.0))
    except (TypeError, ValueError):
        return 20.0
    return fallback if 0 <= fallback <= 100 else 20.0


def suggest_transient_hosts(
    tripped_hosts: set[str] | list[str],
    host_skip_counts: dict[str, int] | None = None,
    *,
    min_urls: int = 100,
    min_transient_pct: float = 50.0,
    total_by_host: dict[str, int] | None = None,
) -> list[dict[str, object]]:
    """Sugestões de quarentena p/ hosts que colapsaram no run corrente.

    Entrada primária: `tripped_hosts` (circuito aberto na fase ativa, i.e.
    falhas de conexão consecutivas >= threshold, incluindo trips herdadas do
    preflight com `=000`/timeout). Quando `total_by_host` é informado, exige
    `min_urls` e estima `transient_pct ~= skips/total`; sem ele, todo host com
    circuito aberto vira sugestão (o circuito já exige K falhas consecutivas).
    Retorna lista ordenada por skips desc, pronta p/ `apply_blocked_hosts`.
    """
    suggestions: list[dict[str, object]] = []
    host_skip_counts = host_skip_counts or {}
    total_by_host = total_by_host or {}
    for host in sorted(set(tripped_hosts)):
        skips = int(host_skip_counts.get(host, 0))
        total = int(total_by_host.get(host, 0))
        if total_by_host:
            if total < max(1, min_urls):
                continue
            pct = (skips / max(1, total)) * 100 if skips else 100.0
            if pct < min_transient_pct and skips < max(1, min_urls):
                continue
        suggestions.append(
            {
                "host": host,
                "streams": total or skips,
                "reason": "circuit-open-transient",
                "skips": skips,
            }
        )
    suggestions.sort(
        key=lambda i: (-_coerce_int(i.get("skips", 0)), str(i.get("host")))
    )
    return suggestions


def classify_validation_outcome(entry: Entry, ok: bool, detail: str) -> str:
    """Classificação operacional estável; detalhes brutos continuam no relatório."""
    return validation_outcome.classify(ok, detail, drm=entry_uses_drm(entry))


def _is_untested_skip(detail: str) -> bool:
    """True quando o stream não chegou a ser testado no run.

    Vale para o prefiltro por host e para o stream pulado com o circuito do host
    aberto. É a mesma regra usada por ``_summarize_validation_outcomes`` para
    contar ``not_tested``, para que a histerese e o relatório nunca discordem
    sobre o que foi testado.
    """
    return validation_outcome.is_untested_skip(detail)


def stream_vault_path() -> Path:
    """Estado do cofre; resolvido na chamada para seguir ``DATA_DIR``."""
    configured = os.environ.get("IPTV_STREAM_VAULT_PATH", "")
    return Path(configured) if configured else DATA_DIR / "stream_vault.db"


def stream_vault_playlist_path() -> Path:
    """Jazida própria: pepitas resgatadas de fontes aposentadas."""
    configured = os.environ.get("IPTV_STREAM_VAULT_PLAYLIST", "")
    return Path(configured) if configured else DATA_DIR / "vault" / "vault.m3u"


def _grace_key(url: str) -> str:
    """Identidade estável e sem segredo para o estado de histerese."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def _load_functional_grace() -> dict[str, dict[str, int]]:
    try:
        data = json.loads(FUNCTIONAL_GRACE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"published": {}, "misses": {}}
    published = data.get("published")
    misses = data.get("misses")
    return {
        "published": published if isinstance(published, dict) else {},
        "misses": misses if isinstance(misses, dict) else {},
    }


def _apply_functional_hysteresis(
    results: list[tuple[Entry, bool, str]],
    on_air: Collection[str] = (),
    confirmed_dead: set[str] | None = None,
) -> tuple[list[Entry], dict[str, int]]:
    """D4: segura no funcional, por até K runs, o stream que estava publicado e
    caiu por falha inconclusiva.

    O funcional oscilava ±10% entre execuções consecutivas (14.603 → 16.172) e
    o usuário via canais sumindo e voltando. Falha definitiva (404, 403, 410,
    conteúdo inválido) continua removendo na hora — a carência só cobre ruído.
    O estado guarda hash de URL, nunca a URL com credencial.

    ``on_air`` são os endereços publicados: um run retido não troca a lista no
    ar, então o estado dele não diz o que o usuário está vendo. Quem esgota a
    carência com testes reais entra em ``confirmed_dead``.
    """
    state = _load_functional_grace()
    previous = state["published"]
    misses = state["misses"]
    published: list[Entry] = []
    now_published: dict[str, int] = {}
    new_misses: dict[str, int] = {}
    held = 0
    held_untested = 0
    expired = 0
    for entry, ok, detail in results:
        key = _grace_key(entry.url)
        if ok:
            published.append(entry)
            now_published[key] = 1
            continue
        untested = _is_untested_skip(detail)
        limit = (
            DEFAULT_UNTESTED_GRACE_RUNS if untested else DEFAULT_FUNCTIONAL_GRACE_RUNS
        )
        known = key in previous or entry.url in on_air
        if limit <= 0 or not known or not _is_inconclusive_failure(detail):
            continue
        count = misses.get(key, 0) + 1
        if count > limit:
            expired += 1
            if confirmed_dead is not None and not untested:
                confirmed_dead.add(entry.url)
            continue
        new_misses[key] = count
        now_published[key] = 1
        published.append(entry)
        held += 1
        if untested:
            held_untested += 1
    atomic_write_json(
        FUNCTIONAL_GRACE_PATH, {"published": now_published, "misses": new_misses}
    )
    return published, {
        "held": held,
        "held_untested": held_untested,
        "expired": expired,
        "grace_runs": DEFAULT_FUNCTIONAL_GRACE_RUNS,
        "untested_grace_runs": DEFAULT_UNTESTED_GRACE_RUNS,
    }


def _recheck_notice_slates(entries: Sequence[Entry], timeout: int) -> set[str]:
    """Quais dos canais no ar continuam mostrando a placa numa segunda leitura.

    Um painel no limite de conexões da conta pode mostrar "OFFLINE" por um
    minuto; por isso a releitura usa uma conexão por host. Quem falhar de outro
    jeito não conta como placa e segue para a sonda ativa.
    """
    if not entries:
        return set()
    feedback(f"validate: segunda leitura de {len(entries)} placas de aviso no ar")
    pairs: list[tuple[str, str | None, dict[str, str]]] = [
        (entry.url, extract_auth(entry.url)[1], entry_playback_headers(entry))
        for entry in entries
    ]

    async def keep_going(_outcome: HttpValidationResult) -> None:
        """Liga o modo contínuo: só nele o prazo do lote cancela os pedidos."""

    with operation_phase("validate.notice_slates"):
        checked, _stats = run_http_validation_batch(
            on_live=keep_going,
            urls=pairs,
            timeout_seconds=max(
                1, min(timeout, DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE)
            ),
            user_agent=USER_AGENT,
            max_connections=16,
            max_per_host=1,
            max_bytes=max(1024, DEFAULT_HTTP_MAX_BYTES),
            batch_deadline_seconds=DEFAULT_HTTP_PREFLIGHT_BATCH_DEADLINE,
        )
    back = {
        url for url, outcome in checked.items() if not is_slate_detail(outcome.detail)
    }
    still = {entry.url for entry in entries} - back
    feedback(f"validate: placas confirmadas={len(still)} voltaram={len(back)}")
    return still


def _summarize_validation_outcomes(
    results: list[tuple[Entry, bool, str]],
    *,
    published_count: int,
    held_count: int,
) -> dict[str, object]:
    """Separa falha real, não testado e publicação após histerese."""
    invalid_samples: list[str] = []
    invalid_count = 0
    not_tested_count = 0
    not_tested_reasons: dict[str, int] = {}
    failure_reasons: dict[str, int] = {}
    for entry, ok, detail in results:
        if ok:
            continue
        if _is_untested_skip(detail):
            not_tested_count += 1
            reason = (
                "host_prefilter"
                if detail.startswith("[host-prefilter]")
                else "unsupported_drm"
                if detail.startswith("[unsupported-drm]")
                else "vault_rejected"
                if detail.startswith("[vault]")
                # Pulo do breaker da 2ª passagem: o stream teve um teste
                # fresco inconclusivo na 1ª. O gate da full conta como
                # transitório não resolvido, não como buraco de cobertura.
                else "retry_circuit"
                if "deferred_retry=1" in detail
                else "host_circuit"
            )
            not_tested_reasons[reason] = not_tested_reasons.get(reason, 0) + 1
            continue
        invalid_count += 1
        if len(invalid_samples) < 50:
            invalid_samples.append(entry.url)
        reason = detail.split("|", 1)[0].strip()[:120] or "sem detalhe"
        failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
    tested_total = len(results) - not_tested_count
    validated_ok = published_count - held_count
    return {
        "invalid_samples": invalid_samples,
        "invalid_count": invalid_count,
        "not_tested_count": not_tested_count,
        "not_tested_reasons": not_tested_reasons,
        "top_failures": sorted(
            failure_reasons.items(), key=lambda item: (-item[1], item[0])
        )[:10],
        "tested_total": tested_total,
        "validated_ok": validated_ok,
        "tested_success_rate": (
            round((validated_ok / tested_total) * 100, 2) if tested_total > 0 else 0.0
        ),
        "raw_success_rate": round((validated_ok / max(1, len(results))) * 100, 2),
    }


def _validation_metric_contract(report: dict[str, Any]) -> dict[str, Any]:
    """Valida o contrato canônico antes de qualquer snapshot ser promovido."""
    pool = _coerce_int(report.get("total_checked"))
    tested = _coerce_int(report.get("tested_total"))
    not_tested = _coerce_int(report.get("not_tested"))
    fresh_tested = _coerce_int(report.get("fresh_tested"))
    cache_hits = _coerce_int(report.get("cache_hits"))
    validated = _coerce_int(report.get("valid"))
    fresh_valid = _coerce_int(report.get("fresh_valid"))
    cached_valid = _coerce_int(report.get("cached_valid"))
    cached_invalid = _coerce_int(report.get("cached_invalid"))
    invalid = _coerce_int(report.get("invalid"))
    published = _coerce_int(report.get("published"))
    hysteresis = report.get("hysteresis") or {}
    held = _coerce_int(hysteresis.get("held")) if isinstance(hysteresis, dict) else 0

    equations = {
        "pool_equals_tested_plus_not_tested": pool == tested + not_tested,
        "tested_equals_fresh_plus_cache": tested == fresh_tested + cache_hits,
        "cache_equals_valid_plus_invalid": cache_hits == cached_valid + cached_invalid,
        "validated_equals_fresh_plus_cached": validated == fresh_valid + cached_valid,
        "tested_equals_valid_plus_invalid": tested == validated + invalid,
        "published_equals_validated_plus_hysteresis": published == validated + held,
    }
    errors = [name for name, valid in equations.items() if not valid]
    return {
        "schema": "streamworks-validation-metrics/v1",
        "valid": not errors,
        "errors": errors,
        "equations": equations,
        "canonical": {
            "pool_total": pool,
            "tested_total": tested,
            "not_tested_total": not_tested,
            "fresh_tested": fresh_tested,
            "cache_hits": cache_hits,
            "validated_total": validated,
            "fresh_valid": fresh_valid,
            "cached_valid": cached_valid,
            "invalid_total": invalid,
            "published_total": published,
            "hysteresis_held": held,
        },
    }


def _host_probe_ranking(
    results: list[tuple[Entry, bool, str]], latency_map: dict[str, float]
) -> list[dict[str, Any]]:
    """Agrega contribuição e custo observado por host sem expor URLs."""
    rows: dict[str, dict[str, Any]] = {}
    for entry, ok, detail in results:
        host = (urlparse(entry.url).hostname or "unknown").casefold()
        row = rows.setdefault(
            host,
            {
                "host": host,
                "total": 0,
                "tested": 0,
                "not_tested": 0,
                "fresh_tested": 0,
                "fresh_valid": 0,
                "cache_hits": 0,
                "cached_valid": 0,
                "valid": 0,
                "fresh_probe_seconds": 0.0,
                "wasted_probe_seconds": 0.0,
            },
        )
        row["total"] += 1
        if _is_untested_skip(detail):
            row["not_tested"] += 1
            continue
        row["tested"] += 1
        if ok:
            row["valid"] += 1
        if detail.startswith("[cache]"):
            row["cache_hits"] += 1
            if ok:
                row["cached_valid"] += 1
            continue
        row["fresh_tested"] += 1
        if ok:
            row["fresh_valid"] += 1
        elapsed = max(0.0, float(latency_map.get(entry.url, 0.0) or 0.0)) / 1000.0
        row["fresh_probe_seconds"] += elapsed
        if not ok:
            row["wasted_probe_seconds"] += elapsed

    ranked = []
    for row in rows.values():
        row["fresh_probe_seconds"] = round(row["fresh_probe_seconds"], 3)
        row["wasted_probe_seconds"] = round(row["wasted_probe_seconds"], 3)
        row["fresh_success_rate"] = (
            round(row["fresh_valid"] / row["fresh_tested"] * 100, 2)
            if row["fresh_tested"]
            else None
        )
        row["probe_cost_per_fresh_valid_seconds"] = (
            round(row["fresh_probe_seconds"] / row["fresh_valid"], 3)
            if row["fresh_valid"]
            else None
        )
        ranked.append(row)
    return sorted(
        ranked,
        key=lambda row: (
            -float(row["wasted_probe_seconds"]),
            -int(row["fresh_tested"]),
            str(row["host"]),
        ),
    )


def _host_balanced_batches(
    entries: list[Entry], batch_size: int
) -> Iterator[list[Entry]]:
    """Distribui hosts entre batches com stride para uniformizar a duração.

    O preenchimento guloso anterior (lote 1 = passes 1-2 de todos os hosts,
    lote N = passes finais só dos hosts gigantes) concentrava os hosts pesados
    nos últimos lotes: no run 2026-09-07 os lotes 9-10 consumiram 44% do
    preflight (410s + 1145s) em 20% das URLs. Aqui cada lote recebe 1 de cada
    N entradas da sequência round-robin (stride), então todos os lotes têm o
    mesmo mix de hosts/passes e tamanhos que diferem em no máximo 1 — o
    makespan tende a total/N em vez de max(lote).
    """
    grouped: dict[str, collections.deque[Entry]] = {}
    for entry in entries:
        host = (urlparse(entry.url).hostname or "").casefold()
        grouped.setdefault(host, collections.deque()).append(entry)
    if not grouped:
        return
    num_batches = max(1, -(-len(entries) // max(1, batch_size)))
    buckets: list[list[Entry]] = [[] for _ in range(num_batches)]
    sizes = [0] * num_batches
    # Deal em ordem pass-major (passo 0 de todos os hosts, depois passo 1,
    # ...) sempre para o lote atualmente menor. Todo lote recebe o mesmo mix
    # de hosts/passes com tamanhos que diferem em no máximo ~nº de hosts, em
    # vez de concentrar os passes finais dos hosts gigantes nos últimos lotes
    # (o guloso anterior punha 44% do preflight em 20% das URLs).
    hosts = collections.deque(grouped)
    pass_index = 0
    while hosts:
        # Rotação acumulada: sem ela a ordem dos hosts se repete idêntica a
        # cada passo e cada host cai sempre no mesmo lote (o min-deal vira
        # ciclo determinístico). Rodando 1 posição por passo, as entradas de
        # um host gigante espalham-se por todos os lotes.
        if pass_index:
            hosts.rotate(-1)
        for _ in range(len(hosts)):
            host = hosts.popleft()
            entry = grouped[host].popleft()
            smallest = min(range(num_batches), key=sizes.__getitem__)
            buckets[smallest].append(entry)
            sizes[smallest] += 1
            if grouped[host]:
                hosts.append(host)
            else:
                del grouped[host]
        pass_index += 1
    # ``num_batches`` nunca passa do número de entradas e cada entrada vai
    # para o lote menor: nenhum lote sai vazio.
    yield from buckets


def _validation_resource_snapshot(
    *, active_probes: int = 0, queued_probes: int = 0
) -> dict[str, int]:
    """Snapshot agregado do processo e dos filhos ffmpeg visíveis em Linux."""
    signal: dict[str, int] = {
        "active_probes": max(0, active_probes),
        "queued_probes": max(0, queued_probes),
        "ffmpeg_processes": 0,
        "ffmpeg_rss_kib": 0,
    }
    try:
        fd_paths = list(Path("/proc/self/fd").iterdir())
    except OSError:
        return signal
    sockets = 0
    for fd_path in fd_paths:
        try:
            if fd_path.resolve().name.startswith("socket:"):
                sockets += 1
        except OSError:
            continue
    signal.update({"open_fds": len(fd_paths), "open_sockets": sockets})
    try:
        status = Path("/proc/self/status").read_text(encoding="utf-8")
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                signal["rss_kib"] = int(line.split()[1])
                break
    except (OSError, ValueError, IndexError):
        pass
    # O container contém somente os processos StreamWorks; ainda assim a
    # assinatura é limitada a executáveis ffmpeg, sem cmdline nem URLs.
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            cmdline = (proc / "cmdline").read_bytes()
            if b"ffmpeg" not in cmdline:
                continue
            status = (proc / "status").read_text(encoding="utf-8")
            rss = next(
                (
                    int(line.split()[1])
                    for line in status.splitlines()
                    if line.startswith("VmRSS:")
                ),
                0,
            )
        except (OSError, ValueError, IndexError):
            continue
        signal["ffmpeg_processes"] += 1
        signal["ffmpeg_rss_kib"] += rss
    try:
        import resource

        signal["fd_limit_soft"] = int(resource.getrlimit(resource.RLIMIT_NOFILE)[0])
    except (ImportError, OSError, ValueError):
        pass
    return signal


def _validation_memory_pressure(
    proc: Path = Path("/proc"), cgroup: Path = Path("/sys/fs/cgroup")
) -> bool:
    """Só freia com pouca folga real. Swap usada e cache de disco não bastam."""
    try:
        limit = int((cgroup / "memory.max").read_text())
        used = int((cgroup / "memory.current").read_text())
        inactive = next(
            (
                int(row.split()[1])
                for row in (cgroup / "memory.stat").read_text().splitlines()
                if row.startswith("inactive_file ")
            ),
            0,
        )
        if limit > 0 and used - inactive >= limit * 0.90:
            return True
    except (OSError, ValueError, IndexError):
        # Fora do Docker ou cgroup sem teto ("max").
        pass
    try:
        available = next(
            int(row.split()[1])
            for row in (proc / "meminfo").read_text().splitlines()
            if row.startswith("MemAvailable:")
        )
        if available < 1024**2:
            return True
        if available < 4 * 1024**2:
            psi = (proc / "pressure/memory").read_text()
            match = re.search(r"^full avg10=([\d.]+)", psi, re.M)
            return bool(match and float(match[1]) >= 2)
    except (OSError, ValueError, IndexError, StopIteration):
        pass
    return False


class _ProbeConcurrency:
    """Limita a admissão de sondas, sem cancelar as ativas nem descartar a fila."""

    def __init__(self, workers: int) -> None:
        self.ceiling = max(workers, 1)
        self.limit = self.lowest = self.ceiling
        self.running = self.peak = 0
        self.next_check = 0.0
        self.samples = self.failures = 0
        self.failed_hosts: set[str] = set()
        self.adjustments: collections.Counter[str] = collections.Counter()
        self.condition = threading.Condition()
        self.enabled = _env_flag("IPTV_ADAPTIVE_PROBE_CONCURRENCY", True)

    def _adjust(self, now: float) -> None:
        if not self.enabled or now < self.next_check:
            return
        self.next_check = now + 10
        # Um servidor fora do ar já tem breaker próprio. Só uma onda de
        # erros de conexão em vários destinos reduz o teto global.
        network = (
            self.samples >= 16
            and self.failures * 4 >= self.samples * 3
            and len(self.failed_hosts) >= 4
        )
        self.samples = self.failures = 0
        self.failed_hosts.clear()
        previous = self.limit
        if _validation_memory_pressure():
            self.limit = max(1, self.limit // 2)
            reason = "memory"
        elif network:
            self.limit = min(self.limit, max(1, self.ceiling // 4, self.limit * 3 // 4))
            reason = "network"
        else:
            self.limit = min(self.ceiling, self.limit + max(1, self.ceiling // 8))
            reason = "recovery"
        if self.limit != previous:
            self.lowest = min(self.lowest, self.limit)
            self.adjustments[reason] += 1
            if self.limit > previous:
                self.condition.notify_all()

    def probe(
        self,
        url: str,
        timeout: int,
        user_agent: str,
        kwargs: dict[str, Any],
        *,
        deadline: float | None = None,
    ) -> tuple[bool, str, float]:
        with self.condition:
            while True:
                now = time.monotonic()
                if deadline is not None and now >= deadline:
                    return False, "[retry-budget] orcamento esgotado", 0.0
                self._adjust(now)
                if self.running < self.limit:
                    break
                self.condition.wait(timeout=10)
            self.running += 1
            self.peak = max(self.peak, self.running)
        ok, detail = False, ""
        try:
            ok, detail, latency = _validate_stream_timed_compat(
                url, timeout, user_agent, kwargs
            )
            return ok, detail, latency
        finally:
            with self.condition:
                self.running -= 1
                self.condition.notify()
                self.samples += 1
                if not ok and _is_host_down_failure(detail):
                    self.failures += 1
                    with contextlib.suppress(ValueError):
                        if host := urlsplit(url).hostname:
                            self.failed_hosts.add(host)

    def summary(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "ceiling": self.ceiling,
            "minimum": self.lowest,
            "final": self.limit,
            "peak_active": self.peak,
            "adjustments": dict(self.adjustments),
        }


class _ValidationResourceSampler:
    """Amostra recursos em cadência fixa e retém somente máximos e série curta."""

    def __init__(
        self, interval_seconds: float = DEFAULT_RESOURCE_SAMPLE_SECONDS
    ) -> None:
        self.interval_seconds = interval_seconds
        self.started_at = time.monotonic()
        self.last_sample_at = 0.0
        self.samples: list[dict[str, int | float]] = []
        self.maxima: dict[str, int] = {}
        self.sample_count = 0

    def sample(
        self, *, active_probes: int, queued_probes: int, force: bool = False
    ) -> None:
        now = time.monotonic()
        if not force and now - self.last_sample_at < self.interval_seconds:
            return
        snapshot: dict[str, int | float] = dict(
            _validation_resource_snapshot(
                active_probes=active_probes, queued_probes=queued_probes
            )
        )
        snapshot["elapsed_seconds"] = round(now - self.started_at, 2)
        self.sample_count += 1
        for key, value in snapshot.items():
            if isinstance(value, int):
                self.maxima[key] = max(self.maxima.get(key, 0), value)
        if len(self.samples) < DEFAULT_RESOURCE_MAX_SAMPLES:
            self.samples.append(snapshot)
        elif force:
            # Preserva o início da série e garante que a amostra terminal apareça.
            self.samples[-1] = snapshot
        self.last_sample_at = now

    def summary(self) -> dict[str, Any]:
        return {
            "samples": self.samples,
            "sample_count": self.sample_count,
            "samples_truncated": self.sample_count > len(self.samples),
            "maxima": self.maxima,
        }


def _validation_resource_signal(
    top_failures: list[tuple[str, int]],
) -> dict[str, int] | None:
    """Captura o mínimo de estado local quando a validação esgota recurso.

    O snapshot é deliberadamente condicional: enumerar `/proc/self/fd` em todo
    run não melhora a validação. A assinatura é agregada e não contém URLs.
    """
    if not any(
        "resource temporarily unavailable" in detail.lower()
        for detail, _ in top_failures
    ):
        return None
    return _validation_resource_snapshot()


_HostItem = TypeVar("_HostItem")


def _host_fair_order(
    items: Iterable[_HostItem], url_of: Callable[[_HostItem], str]
) -> list[_HostItem]:
    """Mesmos candidatos; threads não ficam presas atrás do limite de um host."""
    queues: dict[str, collections.deque[_HostItem]] = {}
    for item in items:
        url = url_of(item)
        try:
            host = urlsplit(url).hostname or url
        except ValueError:
            host = url
        queues.setdefault(host, collections.deque()).append(item)
    ordered: list[_HostItem] = []
    while queues:
        for host in list(queues):
            ordered.append(queues[host].popleft())
            if not queues[host]:
                del queues[host]
    return ordered


# Sem @pipeline_stage de propósito: roda em threads do pool, sem o contextvar do
# run, e o decorator abria um pipeline_run no catalog.db a cada probe (~31 mil
# por full), marcando o run como completed no meio da validação.
def _validate_stream_timed_compat(
    url: str,
    timeout: int,
    user_agent: str,
    kwargs: dict[str, Any],
) -> tuple[bool, str, float]:
    """Chama probes novos sem quebrar doubles legados de testes/extensões."""
    try:
        return validate_stream_timed(url, timeout, user_agent, **kwargs)
    except TypeError as exc:
        if "unexpected keyword argument" not in str(exc):
            raise
        legacy_kwargs = {
            key: value for key, value in kwargs.items() if key in {"auth", "limiter"}
        }
        return validate_stream_timed(url, timeout, user_agent, **legacy_kwargs)


_XTREAM_PATH_KINDS = frozenset({"live", "movie", "series", "timeshift"})
_XTREAM_SHORT_ID_RE = re.compile(r"^\d+(\.[A-Za-z0-9]{1,5})?$")


def prefilter_credential(url: str) -> str:
    """Conta Xtream da URL, para a amostra do prefiltro cobrir cada credencial.

    Fica só em memória: a credencial nunca vai para relatório nem log.
    """
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 4 and parts[0].casefold() in _XTREAM_PATH_KINDS:
        return f"{parts[1]}:{parts[2]}"
    # Forma curta do live Xtream: /usuario/senha/123(.ts)
    if len(parts) == 3 and _XTREAM_SHORT_ID_RE.match(parts[2]):
        return f"{parts[0]}:{parts[1]}"
    query = dict(parse_qsl(parsed.query))
    if query.get("username"):
        return f"{query['username']}:{query.get('password', '')}"
    return ""


def prefilter_strata(entries: Sequence[Entry]) -> dict[tuple[str, str], list[Entry]]:
    """Agrupa as entradas de um host por (fonte, credencial), na ordem de chegada."""
    strata: dict[tuple[str, str], list[Entry]] = {}
    for entry in entries:
        key = (entry.source, prefilter_credential(entry.url))
        strata.setdefault(key, []).append(entry)
    return strata


def prefilter_sample(entries: Sequence[Entry], size: int, seed: str) -> list[Entry]:
    """Amostra do host aleatória com semente e estratificada por (fonte, credencial).

    Até 2026-12-11 a amostra era ``host_entries[:size]``: as primeiras URLs da
    playlist, quase sempre da mesma fonte, conta e categoria. Se o começo da
    lista estava morto, o host inteiro saía sem teste, toda semana com o mesmo
    veredito (AUD-01: 1,5 milhão de URLs VOD puladas no run ``38c9ec76``).
    Agora cada estrato entra em rodízio, então com ``size`` maior ou igual ao
    número de estratos todos aparecem na amostra.
    """
    if size <= 0 or not entries:
        return []
    rng = random.Random(seed)
    groups = [list(group) for group in prefilter_strata(entries).values()]
    for group in groups:
        rng.shuffle(group)
    rng.shuffle(groups)
    sample: list[Entry] = []
    depth = 0
    while len(sample) < size:
        added = False
        for group in groups:
            if depth < len(group):
                sample.append(group[depth])
                added = True
                if len(sample) >= size:
                    break
        if not added:
            break
        depth += 1
    return sample


def prefilter_verdict(
    sample_results: Sequence[tuple[Entry, bool]],
    *,
    min_success_pct: float,
    stratum_min_sample: int,
) -> tuple[str, set[tuple[str, str]]]:
    """Decide o corte a partir da amostra: ``cut``, ``partial`` ou ``keep``.

    O host só é cortado inteiro quando nenhum estrato responde. Com algum
    estrato vivo, só caem os estratos que tiveram ``stratum_min_sample``
    amostras ou mais sem nenhum sucesso; os outros seguem para a validação.
    Devolve a decisão e os estratos cortados.
    """
    sampled: dict[tuple[str, str], list[bool]] = {}
    for entry, ok in sample_results:
        key = (entry.source, prefilter_credential(entry.url))
        sampled.setdefault(key, []).append(ok)
    if not sampled:
        return "keep", set()
    total = sum(len(oks) for oks in sampled.values())
    success_pct = 100.0 * sum(sum(oks) for oks in sampled.values()) / total
    approved = {key for key, oks in sampled.items() if any(oks)}
    if not approved:
        if success_pct < min_success_pct:
            return "cut", set(sampled)
        return "keep", set()
    dead = {
        key
        for key, oks in sampled.items()
        if key not in approved and len(oks) >= stratum_min_sample
    }
    return ("partial", dead) if dead else ("keep", set())


def _prefilter_reliable_sources(min_uptime_pct: float) -> set[str]:
    """Fontes com histórico bom, que ganham re-amostra antes do corte do host."""
    try:
        return {
            str(item["name"])
            for item in source_reliability()
            if float(str(item.get("uptime_pct", 0))) > min_uptime_pct
        }
    except (sqlite3.Error, OSError) as exc:
        feedback(
            f"validate: host-prefilter sem histórico de fontes: {exc}", level="warn"
        )
        return set()


@pipeline_stage
@observed_operation("validate")
@http_batch_scope()
def validate_playlist(
    input_file: Path | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    workers: int = DEFAULT_WORKERS,
    limit: int = DEFAULT_VALIDATION_LIMIT,
    progress_every: int = 50,
    use_cache: bool = True,
    *,
    include_auxiliary: bool = True,
    ignore_vault: bool | None = None,
    network: DailyNetwork | None = None,
) -> dict:
    """Valida streams em paralelo com cache SQLite e rate limiter; gera `functional.m3u` e `report.html`."""
    if ignore_vault is None:
        ignore_vault = DEFAULT_STREAM_VAULT_IGNORE
    today = report_date_str()
    requested_input = input_file
    input_file = input_file or (CURRENT_DIR / "normalized.m3u")
    if not input_file.exists():
        if requested_input is not None:
            raise FileNotFoundError(f"playlist de entrada nao encontrada: {input_file}")
        feedback(
            f"playlist principal nao encontrada, tentando fallback: {CURRENT_DIR / 'master.m3u'}",
            level="warn",
        )
        input_file = CURRENT_DIR / "master.m3u"
    if not input_file.exists():
        raise FileNotFoundError(f"playlist nao encontrada: {input_file}")

    feedback(
        f"validate: lendo playlist input={input_file} timeout={timeout}s "
        f"workers={workers} limit={limit or 'sem limite'} cache={'on' if use_cache else 'off'}"
    )
    entry_source = SourceSpec(
        input_file.stem, str(input_file), "normalized", "validate", "validate"
    )
    entries = iter_playlist_file(input_file, entry_source)
    feedback("validate: lendo entradas em streaming")

    cache: ValidationCache | None
    if use_cache:
        try:
            cache = ValidationCache()
            cache_maintenance_start = cache.maintain()
            feedback(
                f"validate: cache SQLite ativo path={VALIDATION_CACHE_PATH} "
                f"ttl_http={DEFAULT_CACHE_POLICY.valid_http}s "
                f"ttl_hls={DEFAULT_CACHE_POLICY.valid_hls}s "
                f"purged={cache_maintenance_start['removed']}"
            )
        except RuntimeError as exc:
            feedback(f"validate: cache desativado; {exc}", level="error")
            cache = None
            cache_maintenance_start = {"removed": 0, "vacuum_pages": 0}
    else:
        cache = None
        cache_maintenance_start = {"removed": 0, "vacuum_pages": 0}
        feedback("validate: cache desativado por parametro")
    limiter = HostRateLimiter()

    # Separar entradas com resultado em cache das que precisam ser testadas
    results: list[tuple[Entry, bool, str]] = []
    to_test: list[Entry] = []
    source_richness: dict[str, float] = {}
    # P4-FEAT-019: latência observada por URL (ms), p/ análise de QoS.
    latency_map: dict[str, float] = {}
    cache_hits = 0
    cache_revalidation_selected: set[str] = set()
    total_entries = 0
    entries_limited: list[Entry] = []
    for i, entry in enumerate(entries, 1):
        if limit > 0 and i > limit:
            break
        total_entries = i
        richness = min(10.0, len(entry.attrs) * 0.5 + len(entry.extra) * 0.2)
        source_richness[entry.source] = max(
            source_richness.get(entry.source, 0.0), richness
        )
        entries_limited.append(entry)
        if i % 2000 == 0:
            feedback(f"validate: leitura {i}/{total_entries} entradas...")

    validation_identity = _validation_input_identity(input_file, entries_limited)
    cache_context_by_url = {
        entry.url: entry_request_context(entry) for entry in entries_limited
    }
    cached_by_url: dict[str, tuple[bool, str, float | None]] = {}
    if cache is not None:
        try:
            if DEFAULT_CACHE_BATCHED:
                cached_by_url = cache.get_many(
                    (entry.url for entry in entries_limited),
                    cache_context_by_url,
                )
            else:
                for entry in entries_limited:
                    legacy_cached = cache.get(entry.url)
                    if legacy_cached is None:
                        continue
                    cached_by_url[entry.url] = (
                        legacy_cached[0],
                        legacy_cached[1],
                        cache.get_latency(entry.url),
                    )
        except RuntimeError as exc:
            feedback(
                f"validate: erro lendo cache; seguindo sem cache. {exc}", level="error"
            )
            cache = None
    revalidate_threshold = int(DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT * 100)
    sample_day = _cache_sample_day()
    revalidation_priority_urls: set[str] = set()
    # AUD-22: hosts que decaem acima da média ganham amostra triplicada.
    previous_decay = load_cache_host_decay()
    mean_decay = (
        sum(previous_decay.values()) / len(previous_decay) if previous_decay else 0.0
    )
    hot_decay_hosts = {
        host for host, value in previous_decay.items() if value > mean_decay
    }
    drm_unsupported = 0
    vault_keys: dict[str, str] = {}
    vault_resting: dict[str, tuple[float, int]] = {}
    # Classe da última falha de quem estava em descanso, para medir na full o
    # quanto cada classe volta (AUD-02).
    vault_review: dict[str, str] = {}
    published_now = _published_entries()
    on_air = {old.url for copies in published_now.values() for old in copies}
    if published_now:
        on_air.update(
            entry.url
            for entry in entries_limited
            if _stream_identity(entry.url) in published_now
        )
    vault_enabled = DEFAULT_STREAM_VAULT
    if vault_enabled:
        try:
            vault_keys = {
                entry.url: catalog_url_key(entry.url) for entry in entries_limited
            }
            with StreamVault(stream_vault_path()) as vault:
                vault_resting = vault.resting(vault_keys.values())
                if ignore_vault:
                    vault_review = vault.resting_classes(vault_resting)
                    vault_resting = {}
        except (sqlite3.Error, OSError) as exc:
            feedback(f"validate: cofre desativado; {exc}", level="error")
            vault_enabled = False
    vault_skipped = 0
    vault_probation = 0
    probation_day = report_date_str()
    for entry in entries_limited:
        if entry_uses_drm(entry):
            results.append((entry, False, "[unsupported-drm] license-required"))
            drm_unsupported += 1
            continue
        resting = vault_resting.get(vault_keys.get(entry.url, ""))
        if resting is not None and vault_probation_selected(entry, probation_day):
            # Volta à bateia neste run; se responder, o cofre o devolve a ouro.
            vault_probation += 1
            to_test.append(entry)
            continue
        if resting is not None:
            next_check = datetime.fromtimestamp(resting[0]).date().isoformat()
            results.append(
                (
                    entry,
                    False,
                    f"[vault] rejeito ate {next_check} falhas={resting[1]}",
                )
            )
            vault_skipped += 1
            continue
        cached = cached_by_url.get(entry.url)
        if cached is None:
            to_test.append(entry)
            continue
        if not cached[0] and not DEFAULT_CACHE_REUSE_INVALID:
            to_test.append(entry)
            continue
        # A escolha usa a identidade da URL, não a ordem da playlist: a amostra
        # não concentra sempre no início. A janela anda a cada dia; com a janela
        # fixa, os sorteados que morriam saíam do cache e o resto do host nunca
        # mais era conferido (267 canais mortos no ar em 2026-12-26).
        bucket = (
            int(hashlib.sha256(entry.url.encode("utf-8")).hexdigest()[:8], 16) % 10_000
        )
        parsed = urlparse(entry.url)
        sensitive_query = any(
            key in parsed.query.lower() for key in ("token", "auth", "sig", "expires")
        )
        priority = parsed.path.lower().endswith(".m3u8") or sensitive_query
        hot = (parsed.hostname or "") in hot_decay_hosts
        threshold = min(
            10_000, revalidate_threshold * (3 if priority else 1) * (3 if hot else 1)
        )
        if (bucket - sample_day * threshold) % 10_000 < threshold:
            cache_revalidation_selected.add(entry.url)
            if priority:
                revalidation_priority_urls.add(entry.url)
            to_test.append(entry)
            continue
        ok, detail, cached_latency = cached
        results.append((entry, ok, f"[cache] {detail}"))
        cache_hits += 1
        if cached_latency is not None:
            latency_map[entry.url] = cached_latency

    feedback(
        f"validate: cache_hits={cache_hits}/{total_entries} "
        f"cofre_descansando={vault_skipped} "
        f"cofre_liberados={vault_probation} "
        f"cache_revalidar={len(cache_revalidation_selected)} "
        f"pendentes_para_teste={len(to_test)}"
    )

    # Slow lane: URLs de hosts cronicamente lentos saem da fila principal e
    # voltam ao final do run com timeout longo (ver _load_slow_lane_hosts).
    # Placeholders ocupam a posição do resultado desde já; o passe tardio os
    # sobrescreve — contrato de cobertura fresca fica intacto.
    slow_lane_hosts: set[str] = set()
    slow_start_hosts: set[str] = set()
    slow_lane_entries: list[Entry] = []
    slow_lane_slots: dict[str, int] = {}
    if to_test:
        # As duas lanes compartilham o passe tardio de timeout longo: uma adia
        # hosts quase mortos, a outra hosts vivos que só abrem depois do 1º passe.
        if DEFAULT_SLOW_LANE:
            slow_lane_hosts = _load_slow_lane_hosts()
        slow_start_hosts = _load_slow_start_hosts() - slow_lane_hosts
        slow_lane_hosts |= slow_start_hosts
    if slow_lane_hosts:
        remaining_to_test: list[Entry] = []
        for entry in to_test:
            host = (urlparse(entry.url).hostname or "").casefold()
            if host in slow_lane_hosts:
                slow_lane_entries.append(entry)
                slow_lane_slots[entry.url] = len(results)
                results.append((entry, False, "[slow-lane] aguardando re-teste tardio"))
            else:
                remaining_to_test.append(entry)
        if slow_lane_entries:
            to_test = remaining_to_test
            feedback(
                f"validate: slow-lane {len(slow_lane_entries)} URLs de "
                f"{len(slow_lane_hosts)} hosts adiadas para o fim do run "
                f"(cronicamente lentos={len(slow_lane_hosts - slow_start_hosts)} "
                f"início lento={len(slow_start_hosts)})",
                level="warn",
            )
        else:
            slow_lane_hosts = set()
            slow_start_hosts = set()

    host_prefilter_skipped = 0
    host_prefilter_hosts: list[dict[str, Any]] = []
    # AUD-05: URLs cujo preflight só falhou no segmento e foram ao probe ativo.
    segment_deferred_urls: set[str] = set()
    if to_test and DEFAULT_HOST_PREFILTER:
        by_host: dict[str, list[Entry]] = {}
        for entry in to_test:
            prefilter_host = urlparse(entry.url).hostname
            if not prefilter_host:
                continue
            by_host.setdefault(prefilter_host, []).append(entry)

        # Host cortado -> (taxa da amostra, estratos cortados; None = host inteiro).
        blocked_hosts: dict[str, tuple[float, set[tuple[str, str]] | None]] = {}
        probe_timeout = (
            max(1, min(timeout, DEFAULT_HOST_PREFILTER_TIMEOUT))
            if DEFAULT_HOST_PREFILTER_TIMEOUT > 0
            else max(1, timeout)
        )
        sample_size_default = max(1, DEFAULT_HOST_PREFILTER_SAMPLE)
        sample_size_large = max(
            sample_size_default, DEFAULT_HOST_PREFILTER_SAMPLE_LARGE
        )
        # Semente por run: a amostra muda a cada run e se repete ao refazer o
        # mesmo run, o que deixa um corte reproduzível.
        prefilter_run = current_pipeline_run()
        prefilter_seed = os.environ.get("IPTV_HOST_PREFILTER_SEED") or (
            prefilter_run.run_id if prefilter_run else today
        )
        reliable_sources: set[str] | None = None

        def probe_sample(sample: list[Entry]) -> list[tuple[Entry, bool]]:
            # Amostras em paralelo (o limiter segue impondo o teto por host):
            # em série, 100 amostras de 1,5 s num painel VOD custavam 2,5 min.
            with cf.ThreadPoolExecutor(
                max_workers=min(len(sample), DEFAULT_HOST_PREFILTER_SAMPLE_WORKERS)
            ) as sample_pool:
                outcomes = list(
                    sample_pool.map(
                        lambda sample_entry: validate_stream(
                            sample_entry.url,
                            probe_timeout,
                            USER_AGENT,
                            limiter=limiter,
                        ),
                        sample,
                    )
                )
            return [
                (entry, ok) for entry, (ok, _) in zip(sample, outcomes, strict=True)
            ]

        for host, host_entries in sorted(
            by_host.items(), key=lambda item: len(item[1]), reverse=True
        ):
            if len(host_entries) < DEFAULT_HOST_PREFILTER_MIN_URLS:
                continue
            desired_sample = (
                sample_size_large
                if len(host_entries) >= DEFAULT_HOST_PREFILTER_LARGE_HOST_URLS
                else sample_size_default
            )
            sample_size = min(desired_sample, len(host_entries))
            sample_started = time.monotonic()
            sample_results = probe_sample(
                prefilter_sample(host_entries, sample_size, f"{prefilter_seed}:{host}")
            )
            verdict, cut_strata = prefilter_verdict(
                sample_results,
                min_success_pct=DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT,
                stratum_min_sample=DEFAULT_HOST_PREFILTER_STRATUM_MIN_SAMPLE,
            )
            rescued = 0
            if verdict == "cut":
                # Resgate: fonte com histórico bom ganha uma segunda amostra,
                # só com URLs que ainda não foram sondadas, antes do corte.
                if reliable_sources is None:
                    reliable_sources = _prefilter_reliable_sources(
                        DEFAULT_HOST_PREFILTER_RESCUE_UPTIME_PCT
                    )
                probed = {entry.url for entry, _ in sample_results}
                rescue_pool = [
                    entry
                    for entry in host_entries
                    if entry.source in reliable_sources and entry.url not in probed
                ]
                if rescue_pool:
                    rescue_results = probe_sample(
                        prefilter_sample(
                            rescue_pool, sample_size, f"{prefilter_seed}:{host}:resgate"
                        )
                    )
                    rescued = sum(1 for _, ok in rescue_results if ok)
                    sample_results += rescue_results
                    verdict, cut_strata = prefilter_verdict(
                        sample_results,
                        min_success_pct=DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT,
                        stratum_min_sample=DEFAULT_HOST_PREFILTER_STRATUM_MIN_SAMPLE,
                    )
            sample_ok = sum(1 for _, ok in sample_results if ok)
            probed_total = len(sample_results)
            success_pct = (sample_ok / probed_total) * 100 if probed_total else 100.0
            strata = prefilter_strata(host_entries)
            sampled_strata = {
                (entry.source, prefilter_credential(entry.url))
                for entry, _ in sample_results
            }
            approved_strata = {
                (entry.source, prefilter_credential(entry.url))
                for entry, ok in sample_results
                if ok
            }
            # Sem credencial no relatório: estratos só por contagem.
            host_prefilter_hosts.append(
                {
                    "host": host,
                    "sample_size": probed_total,
                    "sample_success": sample_ok,
                    "sample_success_pct": round(success_pct, 2),
                    "entries": len(host_entries),
                    "strata": len(strata),
                    "strata_sampled": len(sampled_strata),
                    "strata_approved": len(approved_strata),
                    "strata_cut": len(cut_strata),
                    "rescue_success": rescued,
                    "decision": verdict,
                    "sample_seconds": round(time.monotonic() - sample_started, 2),
                    "probe_timeout": probe_timeout,
                }
            )
            if verdict == "cut":
                blocked_hosts[host] = (success_pct, None)
                feedback(
                    f"validate: host-prefilter host={host} "
                    f"sample_success={success_pct:.2f}% "
                    f"(sample={probed_total} estratos={len(strata)} "
                    f"total={len(host_entries)}) -> pulando host",
                    level="warn",
                )
            elif verdict == "partial":
                blocked_hosts[host] = (success_pct, cut_strata)
                feedback(
                    f"validate: host-prefilter host={host} cortou "
                    f"{len(cut_strata)} de {len(strata)} estratos sem resposta "
                    f"(sample={probed_total} total={len(host_entries)})",
                    level="warn",
                )

        if blocked_hosts:
            prefilter_remaining: list[Entry] = []
            for entry in to_test:
                host = urlparse(entry.url).hostname or ""
                blocked = blocked_hosts.get(host)
                if blocked is not None and (
                    blocked[1] is None
                    or (entry.source, prefilter_credential(entry.url)) in blocked[1]
                ):
                    host_prefilter_skipped += 1
                    scope = "host" if blocked[1] is None else "estrato"
                    results.append(
                        (
                            entry,
                            False,
                            f"[host-prefilter] host={host} "
                            f"sample_success={blocked[0]:.2f}% corte={scope}",
                        )
                    )
                else:
                    prefilter_remaining.append(entry)
            to_test = prefilter_remaining
            feedback(
                f"validate: host-prefilter removeu {host_prefilter_skipped} URLs "
                f"de {len(blocked_hosts)} host(s) com baixa saude",
                level="warn",
            )

    valid_seen = sum(1 for _, ok, _ in results if ok)
    checked_so_far = len(results)
    cache_updates: list[tuple[str, bool, str, float | None, str]] = []
    cache_flushes = 0

    def flush_cache_updates(*, force: bool = False) -> None:
        """Cria checkpoints limitados para que uma interrupção não perca o run."""
        nonlocal cache, cache_flushes
        if cache is None or not cache_updates:
            return
        if not force and len(cache_updates) < DEFAULT_CACHE_FLUSH_BATCH_SIZE:
            return
        # Sem saída, o erro é do lote, não um novo negativo por URL.
        if network and any(not update[1] for update in cache_updates):
            network.check("validate.cache", force=True)
        pending = list(cache_updates)
        try:
            if DEFAULT_CACHE_BATCHED:
                cache.set_many(pending)
            else:
                for update in pending:
                    cache.set(*update)
        except RuntimeError as exc:
            feedback(
                f"validate: erro gravando checkpoint de cache; {exc}", level="error"
            )
            cache = None
        else:
            cache_flushes += 1
        finally:
            cache_updates.clear()

    transient_urls: set[str] = set()
    preflighted_urls: set[str] = set()
    preflight_details: dict[str, str] = {}
    http_stage_counts: dict[str, int] = {}
    http_stage_durations: dict[str, list[float]] = {}
    adaptive_host_stats: dict[str, dict[str, int | float]] = {}
    circuit_skipped = 0
    async_preflight_deferred = 0
    preflight_skip_requeued = 0
    preflight_deadline_deferred = 0
    async_http_batches = 0
    async_http_batch_timings: list[dict[str, Any]] = []
    use_async_http = (
        DEFAULT_ASYNC_HTTP
        and DEFAULT_HTTP_PREFLIGHT
        and not socks_proxy_configured()
        and validate_stream is _DEFAULT_VALIDATE_STREAM
        and validate_stream_timed is _DEFAULT_VALIDATE_STREAM_TIMED
    )
    import asyncio

    preflight_controller: AdaptiveHostController | None = None
    streaming = (
        use_async_http
        and DEFAULT_ACTIVE_PROBE
        and _env_flag("IPTV_HTTP_PREFLIGHT_STREAM", False)
    )
    max_inflight = max(1, max(1, workers) * max(1, DEFAULT_VALIDATION_INFLIGHT_FACTOR))
    http_limit = max(1, min(DEFAULT_HTTP_PREFLIGHT_MAX_CONNECTIONS, max_inflight))
    # O teto de 64 foi medido sem ffmpeg. Na sobreposição dividimos o
    # orçamento entre sockets HTTP e sondas, sem keep-alive ocioso.
    stream_limit = min(max(1, workers), 32) if streaming else 0
    per_host = max(1, min(DEFAULT_HTTP_MAX_PER_HOST, DEFAULT_HOST_CONCURRENCY))
    http_host_limit = max(1, DEFAULT_HTTP_PREFLIGHT_MAX_PER_HOST)
    if streaming:
        http_limit = min(http_limit, 64 - stream_limit)
        http_host_limit = max(1, http_host_limit - per_host)
    streamed: set[str] = set()
    callback_failed = False

    def preflight() -> None:
        nonlocal to_test, preflight_controller, checked_so_far, valid_seen
        nonlocal preflight_skip_requeued, preflight_deadline_deferred
        nonlocal async_preflight_deferred, async_http_batches
        http_remaining: list[Entry] = []
        batch_size = DEFAULT_HTTP_PREFLIGHT_BATCH_SIZE
        batches = list(_host_balanced_batches(to_test, batch_size))
        batch_total = len(batches)
        batch_rounds = [0] * batch_total
        skipped_for_requeue: list[Entry] = []
        requeue_round = 0
        processed = 0
        aggregate_max_fields = {"limit", "active", "circuit_open_for_ms"}
        # Um controller por run (não por lote): hosts que colapsaram no lote 1
        # entram nos seguintes já em cooldown, sem reaprender o colapso a 4s
        # por URL. Cooldowns são temporais com meia-abertura, então host
        # recuperado volta a ser sondado normalmente.
        preflight_controller = AdaptiveHostController(
            initial_limit=max(1, min(DEFAULT_HTTP_MAX_PER_HOST, http_host_limit)),
            max_limit=http_host_limit,
            failure_threshold=max(1, DEFAULT_HOST_CIRCUIT_THRESHOLD),
            retry_budget_per_host=max(0, DEFAULT_HTTP_RETRY_BUDGET_PER_HOST),
        )
        batch_index = 0
        while True:
            if batch_index >= len(batches):
                if (
                    not skipped_for_requeue
                    or requeue_round >= DEFAULT_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS
                ):
                    break
                requeue_round += 1
                requeue_hosts = {
                    (urlparse(entry.url).hostname or "").lower()
                    for entry in skipped_for_requeue
                }
                wait_seconds = min(
                    DEFAULT_HTTP_PREFLIGHT_REQUEUE_MAX_WAIT,
                    preflight_controller.seconds_until_closed(requeue_hosts),
                )
                feedback(
                    f"validate: preflight rodada {requeue_round} reenfileira "
                    f"{len(skipped_for_requeue)} URLs puladas por circuito "
                    f"({len(requeue_hosts)} hosts, espera {wait_seconds:.0f}s)"
                )
                if wait_seconds > 0:
                    with operation_phase("validate.preflight.cooldown"):
                        time.sleep(wait_seconds)
                preflight_controller.wait_for_probe = True
                requeue_batches = list(
                    _host_balanced_batches(skipped_for_requeue, batch_size)
                )
                skipped_for_requeue = []
                batches.extend(requeue_batches)
                batch_rounds.extend([requeue_round] * len(requeue_batches))
                batch_total = len(batches)
                continue
            if network:
                network.check("validate.preflight")
            batch = batches[batch_index]
            batch_round = batch_rounds[batch_index]
            batch_index += 1
            requeued_in_batch = 0
            http_entries = [
                entry
                for entry in batch
                if urlparse(entry.url).scheme.lower() in {"http", "https"}
            ]
            if not http_entries:
                http_remaining.extend(batch)
                processed += len(batch)
                feedback(
                    f"validate: preflight HTTP lote {batch_index}/{batch_total} "
                    f"processado={processed}/{len(to_test)} sem URLs HTTP"
                )
                continue
            pairs: list[
                tuple[str, str | None] | tuple[str, str | None, dict[str, str]]
            ] = []
            for entry in http_entries:
                authorization = extract_auth(entry.url)[1]
                playback_headers = entry_playback_headers(entry)
                if playback_headers:
                    pairs.append((entry.url, authorization, playback_headers))
                else:
                    pairs.append((entry.url, authorization))
            batch_started = time.monotonic()
            # O controller é compartilhado entre lotes (ver acima): as
            # estatísticas vindas da chamada são acumuladas do run, então o
            # merge abaixo consome deltas contra este snapshot — sem isso as
            # contagens somadas (successes/failures/trips/...) seriam
            # contadas uma vez por lote.
            stats_before = preflight_controller.stats()
            by_url = {item.url: item for item in http_entries} if streaming else {}

            async def on_live(outcome: HttpValidationResult) -> None:
                nonlocal callback_failed
                try:
                    await admit_live(by_url[outcome.url], outcome)
                except Exception:
                    # Erros de cache/rede do consumidor não são fallback HTTP.
                    callback_failed = True
                    raise

            try:
                http_results, batch_host_stats = _observed_http_preflight_batch(
                    urls=pairs,
                    timeout_seconds=max(
                        1, min(timeout, DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE)
                    ),
                    user_agent=USER_AGENT,
                    max_connections=http_limit,
                    **({"on_live": on_live} if streaming else {}),
                    # O conector só fixa o teto; quem decide a concorrência
                    # real por host é o AIMD do ``preflight_controller``.
                    max_per_host=http_host_limit,
                    max_bytes=max(1024, DEFAULT_HTTP_MAX_BYTES),
                    retries=max(0, DEFAULT_HTTP_RETRIES),
                    retry_budget_per_host=max(0, DEFAULT_HTTP_RETRY_BUDGET_PER_HOST),
                    # Usa o mesmo limiar do breaker ativo. O padrão interno de
                    # três falhas abria cedo demais e devolvia milhares de
                    # SKIPPED_HOST antes de observar URLs suficientes.
                    failure_threshold=max(1, DEFAULT_HOST_CIRCUIT_THRESHOLD),
                    controller=preflight_controller,
                    batch_deadline_seconds=DEFAULT_HTTP_PREFLIGHT_BATCH_DEADLINE,
                )
                async_http_batches += 1
            except Exception as exc:
                if callback_failed:
                    raise
                duration_seconds = round(time.monotonic() - batch_started, 2)
                async_http_batch_timings.append(
                    {
                        "batch": batch_index,
                        "items": len(batch),
                        "duration_seconds": duration_seconds,
                        "status": "fallback",
                    }
                )
                http_remaining.extend(batch)
                processed += len(batch)
                feedback(
                    f"validate: lote HTTP {batch_index}/{batch_total} indisponivel; "
                    f"fallback ativo ({type(exc).__name__}: {exc}) "
                    f"processado={processed}/{len(to_test)} duration={duration_seconds}s",
                    level="warn",
                )
                continue
            batch_missing = len(
                {entry.url for entry in (http_entries if streaming else batch)}
                - http_results.keys()
            )
            preflight_deadline_deferred += batch_missing
            for host, host_stats in batch_host_stats.items():
                aggregate = adaptive_host_stats.setdefault(host, {})
                base_stats = stats_before.get(host, {})
                for key, metric_value in host_stats.items():
                    previous = aggregate.get(key, 0)
                    if key in aggregate_max_fields:
                        aggregate[key] = max(previous, metric_value)
                    else:
                        # Contadores monotônicos: consome só o delta do lote.
                        delta = metric_value - base_stats.get(key, 0)
                        aggregate[key] = previous + max(0, delta)
            for entry in batch:
                outcome: HttpValidationResult | None = http_results.get(entry.url)
                if outcome is None:
                    http_remaining.append(entry)
                    continue
                for stage_result in outcome.stages:
                    http_stage_counts[stage_result.stage] = (
                        http_stage_counts.get(stage_result.stage, 0) + 1
                    )
                    http_stage_durations.setdefault(stage_result.stage, []).append(
                        stage_result.duration_ms
                    )
                if not outcome.ok:
                    if (
                        outcome.failure is FailureKind.SKIPPED_HOST
                        and batch_round < DEFAULT_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS
                        and preflight_controller.host_successes(
                            (urlparse(entry.url).hostname or "").lower()
                        )
                        > 0
                    ):
                        # Host que já respondeu neste run: o circuito abriu por
                        # uma rajada, não por o host estar morto. A URL volta ao
                        # preflight depois do cooldown em vez da fase ativa.
                        skipped_for_requeue.append(entry)
                        preflight_skip_requeued += 1
                        requeued_in_batch += 1
                        continue
                    if outcome.failure is FailureKind.SKIPPED_HOST or (
                        DEFAULT_ACTIVE_PROBE
                        and outcome.failure
                        in {
                            FailureKind.DNS,
                            FailureKind.TIMEOUT,
                            FailureKind.CONNECT,
                            FailureKind.RATE_LIMITED,
                            FailureKind.HTTP_5XX,
                        }
                    ):
                        # O circuito adaptativo do preflight protege a sessão,
                        # mas não observou esta URL; o probe ativo ainda a testa.
                        http_remaining.append(entry)
                        async_preflight_deferred += 1
                        if outcome.failure is not FailureKind.SKIPPED_HOST:
                            transient_urls.add(entry.url)
                            # Bypass the short HTTP check, NOT the decoder.
                            preflighted_urls.add(entry.url)
                            preflight_details[entry.url] = "transient_recovery"
                        continue
                    if DEFAULT_ACTIVE_PROBE and outcome.segment_only_failure:
                        # AUD-05: manifesto ok e só o segmento sondado em 4xx é
                        # sinal fraco (URL montada errada, token expirado entre
                        # os GETs). O ffmpeg, que segue a playlist como um
                        # player, decide. Eram 3.740 vereditos diretos no daily.
                        http_remaining.append(entry)
                        preflighted_urls.add(entry.url)
                        preflight_details[entry.url] = outcome.detail
                        segment_deferred_urls.add(entry.url)
                        continue
                    detail = f"[http] {outcome.compact_detail()}"
                    results.append((entry, False, detail))
                    cache_updates.append(
                        (
                            entry.url,
                            False,
                            detail,
                            outcome.latency_ms,
                            cache_context_by_url.get(entry.url, ""),
                        )
                    )
                    continue
                preflighted_urls.add(entry.url)
                preflight_details[entry.url] = outcome.detail
                if entry.url not in streamed:
                    latency_map[entry.url] = outcome.latency_ms
                if DEFAULT_ACTIVE_PROBE:
                    http_remaining.append(entry)
                else:
                    detail = f"[http] {outcome.compact_detail()}"
                    results.append((entry, True, detail))
                    cache_updates.append(
                        (
                            entry.url,
                            True,
                            detail,
                            outcome.latency_ms,
                            cache_context_by_url.get(entry.url, ""),
                        )
                    )
                    valid_seen += 1
            duration_seconds = round(time.monotonic() - batch_started, 2)
            batch_timing: dict[str, Any] = {
                "batch": batch_index,
                "items": len(batch),
                "duration_seconds": duration_seconds,
                "status": "deadline" if batch_missing else "completed",
            }
            if batch_missing:
                batch_timing["deadline_deferred"] = batch_missing
            async_http_batch_timings.append(batch_timing)
            processed += len(batch) - requeued_in_batch
            if streaming:
                consume([f for f in future_map if f.done()], refill=False)
                checked_so_far = len(results)
            flush_cache_updates(force=True)
            requeue_note = (
                f" reenfileiradas={requeued_in_batch}" if requeued_in_batch else ""
            )
            feedback(
                f"validate: preflight HTTP lote {batch_index}/{batch_total} "
                f"processado={processed}/{len(to_test)} "
                f"duration={duration_seconds}s{requeue_note}"
            )
        preflight_controller.wait_for_probe = False
        to_test = http_remaining
        # O preflight já resolveu definitivamente parte do catálogo. Sem esta
        # atualização, o progresso terminava abaixo de 100% e omitia inválidos.
        checked_so_far = len(results)
        valid_seen = sum(1 for _, ok, _ in results if ok)

    active_tests = len(to_test)
    active_done = 0
    # F1: streak de falhas de conexão por host e circuitos abertos no run.
    host_down_streak: dict[str, int] = {}
    tripped_hosts: set[str] = set()
    # AUD-04: sucesso por host no run, para o breaker poupar host saudável.
    host_seen: dict[str, int] = {}
    host_ok: dict[str, int] = {}
    soft_tripped_hosts: set[str] = set()
    # AUD-21: latências de sucesso por host na 1ª passagem, para o timeout
    # adaptativo das retentativas.
    host_ok_latencies: dict[str, list[float]] = {}
    healthy_holds = 0
    healthy_trips = 0
    last_transient_at: float | None = None
    # D3: meia-abertura. Conta os pulos por host aberto e libera uma sonda a
    # cada janela, para que um host que voltou não fique fora do run inteiro.
    host_skips_since_probe: dict[str, int] = {}
    host_probes_sent: dict[str, int] = {}
    half_open_probes = 0
    half_open_recoveries = 0
    adaptive_timeouts_applied = 0
    concurrency = _ProbeConcurrency(workers)
    resource_sampler = _ValidationResourceSampler()
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_map: dict[cf.Future[tuple[bool, str, float]], Entry] = {}

        def submit_next(pending_iter: Iterator[Entry], *, live: bool = False) -> bool:
            nonlocal circuit_skipped, half_open_probes, adaptive_timeouts_applied
            while True:
                try:
                    next_entry = next(pending_iter)
                except StopIteration:
                    return False
                skip_host = urlparse(next_entry.url).hostname or ""
                if DEFAULT_HOST_CIRCUIT_BREAKER and skip_host in tripped_hosts:
                    skipped = host_skips_since_probe.get(skip_host, 0) + 1
                    probe_every = (
                        DEFAULT_HOST_CIRCUIT_HEALTHY_PROBE_EVERY
                        if skip_host in soft_tripped_hosts
                        else DEFAULT_HOST_CIRCUIT_PROBE_EVERY
                    )
                    if probe_every > 0 and skipped >= probe_every:
                        # D3: janela cumprida — esta entrada vira sonda. Se
                        # passar, o host reabre e o restante volta a ser testado.
                        host_skips_since_probe[skip_host] = 0
                        host_probes_sent[skip_host] = (
                            host_probes_sent.get(skip_host, 0) + 1
                        )
                        half_open_probes += 1
                        break
                    host_skips_since_probe[skip_host] = skipped
                    # circuito aberto: host já colapsou neste run; pula sem gastar
                    # o timeout. Não grava no cache — trip é heurística local do
                    # run, não veredito definitivo sobre a URL.
                    circuit_skipped += 1
                    results.append(
                        (next_entry, False, f"[circuit-breaker] host={skip_host} down")
                    )
                    continue
                break
            entry_timeout = timeout
            if DEFAULT_ACTIVE_ADAPTIVE_TIMEOUT and next_entry.url in preflighted_urls:
                preflight_ms = latency_map.get(next_entry.url)
                if (
                    preflight_ms is not None
                    and preflight_ms >= DEFAULT_ACTIVE_SLOW_HOST_MS
                ):
                    entry_timeout = max(
                        1, min(timeout, DEFAULT_ACTIVE_SLOW_HOST_TIMEOUT)
                    )
                    if entry_timeout < timeout:
                        adaptive_timeouts_applied += 1
            playback_headers = entry_playback_headers(next_entry)
            first_pass_timeout = entry_timeout
            first_pass_retries: int | None = None
            if DEFAULT_ACTIVE_DEFERRED_RETRIES:
                first_pass_timeout = min(
                    entry_timeout, DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT
                )
                first_pass_retries = 0
            probe_kwargs: dict[str, Any] = {
                "limiter": limiter,
                "max_retries": first_pass_retries,
            }
            if next_entry.url in preflighted_urls:
                probe_kwargs["preflighted"] = True
            if playback_headers:
                probe_kwargs["headers"] = playback_headers
            future = pool.submit(
                concurrency.probe,
                next_entry.url,
                first_pass_timeout,
                USER_AGENT,
                probe_kwargs,
            )
            future_map[future] = next_entry
            if live:
                loop = asyncio.get_running_loop()
                future.add_done_callback(lambda _: loop.call_soon_threadsafe(ready.set))
            return True

        def consume(
            done: Iterable[cf.Future[tuple[bool, str, float]]], *, refill: bool
        ) -> None:
            nonlocal valid_seen, checked_so_far, active_done, last_transient_at
            nonlocal healthy_holds, healthy_trips, half_open_recoveries
            for fut in done:
                entry = future_map.pop(fut)
                if refill:
                    submit_next(pending_iter)
                latency_ms: float | None
                try:
                    ok, detail, latency_ms = fut.result()
                except Exception as exc:
                    ok, detail, latency_ms = False, f"exception: {exc}", None
                    feedback(
                        f"validate: excecao url={entry.url} error={exc}",
                        level="error",
                    )
                if latency_ms is not None:
                    latency_map[entry.url] = latency_ms
                if entry.url in preflighted_urls:
                    detail = f"{detail} | preflight={preflight_details[entry.url]}"
                    http_stage_counts["active_probe"] = (
                        http_stage_counts.get("active_probe", 0) + 1
                    )
                    http_stage_durations.setdefault("active_probe", []).append(
                        latency_ms or 0.0
                    )
                if entry.url in transient_urls and not ok:
                    detail = f"[transient] {detail}"
                if cache is not None and (ok or entry.url not in transient_urls):
                    cache_updates.append(
                        (
                            entry.url,
                            ok,
                            detail,
                            latency_ms,
                            cache_context_by_url.get(entry.url, ""),
                        )
                    )
                    flush_cache_updates()
                if ok:
                    valid_seen += 1
                elif _is_transient_for_retry(detail):
                    last_transient_at = time.monotonic()
                result_host = urlparse(entry.url).hostname or ""
                if result_host:
                    # Também sem o breaker principal (full): a 2ª passagem usa.
                    host_seen[result_host] = host_seen.get(result_host, 0) + 1
                    if ok:
                        host_ok[result_host] = host_ok.get(result_host, 0) + 1
                        if latency_ms:
                            host_ok_latencies.setdefault(result_host, []).append(
                                latency_ms
                            )
                if DEFAULT_HOST_CIRCUIT_BREAKER:
                    if result_host and (
                        ok
                        or not _is_host_down_failure(detail)
                        or not _host_answered_preflight(detail)
                    ):
                        if ok or not _is_host_down_failure(detail):
                            host_down_streak[result_host] = 0
                            if result_host in tripped_hosts:
                                # D3: a sonda respondeu — o host volta ao ciclo.
                                tripped_hosts.discard(result_host)
                                soft_tripped_hosts.discard(result_host)
                                host_skips_since_probe[result_host] = 0
                                half_open_recoveries += 1
                                feedback(
                                    "validate: circuit-breaker fechou "
                                    f"host={result_host} apos sonda de "
                                    "meia-abertura; streams restantes voltam "
                                    "ao ciclo"
                                )
                        else:
                            streak = host_down_streak.get(result_host, 0) + 1
                            host_down_streak[result_host] = streak
                            # Taxa de antes da rajada: a própria rajada não
                            # pode diluir a prova de que o host respondia.
                            seen_ok = (
                                host_seen.get(result_host, 0) - streak,
                                host_ok.get(result_host, 0),
                            )
                            needed = host_circuit_trip_streak(*seen_ok)
                            if (
                                result_host not in tripped_hosts
                                and streak == DEFAULT_HOST_CIRCUIT_THRESHOLD
                                and needed > streak
                            ):
                                healthy_holds += 1
                            if result_host not in tripped_hosts and streak >= needed:
                                tripped_hosts.add(result_host)
                                healthy = host_run_healthy(*seen_ok)
                                if healthy:
                                    soft_tripped_hosts.add(result_host)
                                    healthy_trips += 1
                                feedback(
                                    f"validate: circuit-breaker abriu host={result_host} "
                                    f"apos {streak} falhas de conexao consecutivas; "
                                    + (
                                        "host saudavel no run, sonda a cada "
                                        f"{DEFAULT_HOST_CIRCUIT_HEALTHY_PROBE_EVERY} pulos"
                                        if healthy
                                        else "pulando streams restantes deste host"
                                    ),
                                    level="warn",
                                )
                results.append((entry, ok, detail))
                checked_so_far = len(results) if streaming else checked_so_far + 1
                active_done += 1
                if refill:
                    advance_run_progress(active_done, active_tests)
                resource_sampler.sample(
                    active_probes=len(future_map),
                    queued_probes=max(0, active_tests - active_done - len(future_map)),
                )
                if (
                    progress_every > 0
                    and (not streaming or len(results) < total_entries)
                    and (
                        active_done == 1
                        or active_done % progress_every == 0
                        or active_done == active_tests
                    )
                ):
                    pct = round((checked_so_far / max(1, total_entries)) * 100, 2)
                    feedback(
                        f"validate: {checked_so_far}/{total_entries} ({pct}%) "
                        f"valid={valid_seen} invalid={checked_so_far - valid_seen} "
                        f"[ativos {active_done}/{active_tests}]"
                    )

        ready = asyncio.Event()

        async def admit_live(entry: Entry, outcome: HttpValidationResult) -> None:
            # Cada produtor retém no máximo uma resposta enquanto espera.
            # Só a thread do loop altera o mapa, o cache e os contadores.
            host = urlparse(entry.url).hostname or ""
            while True:
                # Vários produtores podem acordar no mesmo giro do loop,
                # antes que gather propague a exceção e cancele os demais.
                if callback_failed:
                    return
                ready.clear()
                consume([f for f in future_map if f.done()], refill=False)
                if entry.url in streamed or preflight_controller is None:
                    return
                if preflight_controller.retry_delay(
                    host
                ) or preflight_controller.seconds_until_closed([host]):
                    return
                if (
                    len(future_map) < stream_limit
                    and sum(
                        urlparse(item.url).hostname == host
                        for item in future_map.values()
                    )
                    < per_host
                ):
                    break
                await ready.wait()
            if network:
                network.check("validate.probes")
            preflighted_urls.add(entry.url)
            preflight_details[entry.url] = outcome.detail
            latency_map[entry.url] = outcome.latency_ms
            streamed.add(entry.url)
            submit_next(iter((entry,)), live=True)

        if use_async_http and to_test:
            preflight()
        active_tests = len(to_test)
        max_inflight = min(max_inflight, active_tests)
        if DEFAULT_HOST_CIRCUIT_BREAKER and preflight_controller is not None:
            # Propaga trips do preflight: hosts com circuito aberto agora pulam a
            # fase ativa sem gastar timeouts de ffmpeg. Host recuperado (cooldown
            # vencido) não é propagado; as sondas de meia-abertura da fase ativa
            # continuam reavaliando. Full-validation (breaker off) não herda nada.
            tripped_hosts.update(preflight_controller.open_hosts())
            if tripped_hosts:
                feedback(
                    f"validate: circuit-breaker herdou {len(tripped_hosts)} hosts com "
                    "circuito aberto do preflight"
                )
        resource_sampler.sample(
            active_probes=len(future_map),
            queued_probes=max(0, active_tests - active_done - len(future_map)),
            force=True,
        )
        if active_tests > 0:
            feedback(
                f"validate: iniciando {active_tests} testes ativos "
                f"(workers={workers} timeout={timeout}s max_inflight={max_inflight})"
            )

        def pending_probes() -> Iterator[Entry]:
            nonlocal circuit_skipped
            remaining = (
                [item for item in to_test if item.url not in streamed]
                if streaming
                else to_test
            )
            delayed: list[tuple[float, Entry]] = []
            for item in next(_host_balanced_batches(remaining, len(remaining)), []):
                if streaming and preflight_controller is not None:
                    delay = preflight_controller.retry_delay(
                        urlparse(item.url).hostname or ""
                    )
                    if delay:
                        delayed.append((time.monotonic() + delay, item))
                        continue
                yield item
            # Uma resposta 429 não pode antecipar o próximo GET via ffmpeg.
            # Não deixar um prazo arbitrário do servidor paralisar o run.
            for until, item in sorted(delayed, key=lambda pair: pair[0]):
                delay = until - time.monotonic()
                if delay > DEFAULT_HTTP_PREFLIGHT_BATCH_DEADLINE:
                    circuit_skipped += 1
                    results.append((item, False, "[circuit-breaker] Retry-After"))
                    continue
                if delay > 0:
                    time.sleep(delay)
                yield item

        pending_iter = pending_probes()
        with operation_phase("validate.probes"):
            for _ in range(max_inflight - len(future_map)):
                submit_next(pending_iter)

            while future_map:
                if network:
                    network.check("validate.probes")
                done, _pending = cf.wait(
                    future_map,
                    return_when=cf.FIRST_COMPLETED,
                )
                consume(done, refill=True)
            if streaming:
                advance_run_progress(active_done + circuit_skipped, active_tests)
                if (
                    progress_every > 0
                    and total_entries
                    and len(results) == total_entries
                ):
                    feedback(
                        f"validate: {len(results)}/{total_entries} (100.0%) "
                        f"valid={valid_seen} invalid={len(results) - valid_seen} "
                        f"[ativos {active_done}/{active_tests}]"
                    )
    # O reteste de 23/12 recuperou 51 transmissões acima de 14 s (mediana
    # 22,4 s). O teto adicional não se aplica à fila normal nem a hosts mortos.
    slow_retry_timeout = min(26, DEFAULT_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX)
    if DEFAULT_ACTIVE_PROBE_TIMEOUT > 0:
        slow_retry_timeout = min(slow_retry_timeout, DEFAULT_ACTIVE_PROBE_TIMEOUT)
    slow_retry_urls: set[str] = set()
    deferred_retries_attempted = 0
    deferred_retries_recovered = 0
    third_pass_attempted = 0
    third_pass_recovered = 0
    if DEFAULT_ACTIVE_DEFERRED_RETRIES and DEFAULT_ACTIVE_TRANSIENT_RETRIES > 0:
        active_urls = {entry.url for entry in to_test}
        candidates = [
            (index, entry, detail)
            for index, (entry, ok, detail) in enumerate(results)
            if (
                entry.url in active_urls
                and not ok
                and _is_transient_for_retry(detail)
                and not _is_untested_skip(detail)
            )
        ]
        # Primeiro preserva canais publicados no run anterior (na full o cache
        # vem vazio, e sem isso a histerese segurava sem prova 21% do
        # publicado e reprovava o gate), depois os que já funcionaram e os que
        # passaram pelo preflight HTTP; riqueza de metadados desempata.
        previously_published = {
            *_load_functional_grace()["published"],
            *map(_grace_key, on_air),
        }
        candidates.sort(
            key=lambda item: (
                _grace_key(item[1].url) not in previously_published,
                not bool(cached_by_url.get(item[1].url, (False, "", None))[0]),
                item[1].url not in preflighted_urls,
                -source_richness.get(item[1].source, 0.0),
                item[1].url,
            )
        )
        if DEFAULT_ACTIVE_DEFERRED_RETRY_LIMIT > 0:
            candidates = candidates[:DEFAULT_ACTIVE_DEFERRED_RETRY_LIMIT]
        candidates = _host_fair_order(candidates, lambda item: item[1].url)
        deferred_retries_attempted = len(candidates)
        if candidates and last_transient_at is not None:
            wait = DEFAULT_ACTIVE_DEFERRED_RETRY_MIN_GAP - (
                time.monotonic() - last_transient_at
            )
            if wait > 0:
                feedback(
                    f"validate: segunda passagem espera {wait:.0f}s depois da "
                    "ultima falha transitoria"
                )
                time.sleep(wait)
        retry_timeout = max(timeout, DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT)
        # O p95 dos sucessos não aprende um host que nunca abriu no teto
        # curto. Só ampliar timeouts de leitura com sinal prévio de vida.
        if DEFAULT_ACTIVE_ADAPTIVE_TIMEOUT and slow_retry_timeout > retry_timeout:
            slow_samples = {
                entry.url: urlparse(entry.url).hostname
                for _, entry, detail in candidates
                if "timeout" in detail.split(" | ", 1)[0]
                and "preflight_timeout" not in detail
                and (
                    entry.url in preflighted_urls
                    or _grace_key(entry.url) in previously_published
                )
            }
            sample_counts = collections.Counter(slow_samples.values())
            slow_retry_urls = {
                url
                for url, host in slow_samples.items()
                if host and sample_counts[host] >= 3
            }
        # A retentativa também pode executar FFmpeg. Conserva o cap 32 e
        # o limite por host: a fila justa evita ocupar threads esperando
        # o mesmo host sem aumentar probes, timeout ou pressão de memória.
        try:
            retry_workers_cap = max(
                1,
                int(
                    os.environ.get(
                        "IPTV_ACTIVE_DEFERRED_RETRY_WORKERS",
                        str(DEFAULT_WORKERS),
                    )
                ),
            )
        except ValueError:
            retry_workers_cap = DEFAULT_WORKERS
        retry_workers = max(1, min(workers * 2, retry_workers_cap))

        def run_retry_pass(
            pass_no: int,
            pass_candidates: list[tuple[int, Entry, str]],
            deadline: float | None,
        ) -> tuple[int, int]:
            """Retesta *pass_candidates*; devolve (tentadas, recuperadas).

            A 2ª passagem usa o breaker próprio; a 3ª (AUD-21) é pequena e
            respeita ``deadline``: o que não couber fica com o veredito da 2ª.
            """
            name = "segunda" if pass_no == 2 else "terceira"
            attempted = 0
            recovered = 0
            feedback(
                f"validate: iniciando {name} passagem tardia "
                f"candidatos={len(pass_candidates)} timeout={retry_timeout}s "
                f"workers={retry_workers} "
                f"eta_max_s={len(pass_candidates) * retry_timeout // retry_workers}"
            )
            with (
                operation_phase("validate.retests"),
                cf.ThreadPoolExecutor(max_workers=retry_workers) as retry_pool,
            ):
                retry_futures: dict[
                    cf.Future[tuple[bool, str, float]], tuple[int, Entry, str]
                ] = {}
                retry_host_streak: dict[str, int] = {}
                retry_dead_hosts: set[str] = set()
                retry_breaker_lock = threading.Lock()

                def retry_probe(
                    url: str, retry_kwargs: dict[str, Any]
                ) -> tuple[bool, str, float]:
                    host = urlparse(url).hostname or ""
                    if deadline is not None and time.monotonic() >= deadline:
                        return False, "[retry-budget] orcamento esgotado", 0.0
                    breaker = (
                        pass_no == 2
                        and DEFAULT_DEFERRED_RETRY_HOST_BREAKER
                        and bool(host)
                    )
                    if breaker:
                        with retry_breaker_lock:
                            if host in retry_dead_hosts:
                                return False, f"[circuit-breaker] host={host} down", 0.0
                    ok, detail, latency = concurrency.probe(
                        url,
                        adaptive_host_timeout(
                            host_ok_latencies.get(host, ()),
                            slow_retry_timeout
                            if url in slow_retry_urls
                            else retry_timeout,
                            DEFAULT_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX,
                        ),
                        USER_AGENT,
                        retry_kwargs,
                        deadline=deadline,
                    )
                    if not breaker:
                        return ok, detail, latency
                    # Contado no worker: a fila já está toda submetida, e só
                    # assim o host morto é cortado antes das próximas retiradas.
                    with retry_breaker_lock:
                        if ok or not _is_host_down_failure(detail):
                            retry_host_streak[host] = 0
                        else:
                            streak = retry_host_streak.get(host, 0) + 1
                            retry_host_streak[host] = streak
                            if host not in retry_dead_hosts and streak >= (
                                host_circuit_trip_streak(
                                    host_seen.get(host, 0), host_ok.get(host, 0)
                                )
                            ):
                                retry_dead_hosts.add(host)
                                feedback(
                                    "validate: segunda passagem desistiu de "
                                    f"host={host} apos {streak} falhas de "
                                    "conexao seguidas",
                                    level="warn",
                                )
                    return ok, detail, latency

                for index, entry, first_detail in pass_candidates:
                    kwargs: dict[str, Any] = {
                        "limiter": limiter,
                        "max_retries": 0,
                    }
                    if entry.url in preflighted_urls:
                        kwargs["preflighted"] = True
                    playback_headers = entry_playback_headers(entry)
                    if playback_headers:
                        kwargs["headers"] = playback_headers
                    future = retry_pool.submit(retry_probe, entry.url, kwargs)
                    retry_futures[future] = (index, entry, first_detail)
                done = 0
                for future in cf.as_completed(retry_futures):
                    index, entry, first_detail = retry_futures[future]
                    try:
                        ok, detail, retry_latency = future.result()
                    except Exception as exc:
                        ok, detail, retry_latency = False, f"exception: {exc}", None
                    done += 1
                    advance_run_progress(done, len(pass_candidates))
                    if done % 250 == 0:
                        feedback(
                            f"validate: {name} passagem "
                            f"{done}/{len(pass_candidates)} "
                            f"({done / max(1, len(pass_candidates)) * 100:.1f}%) "
                            f"recuperados={recovered}"
                        )
                    if detail.startswith("[retry-budget]"):
                        # Fora do orçamento: o veredito anterior continua.
                        continue
                    attempted += 1
                    total_latency = (latency_map.get(entry.url) or 0.0) + (
                        retry_latency or 0.0
                    )
                    latency_map[entry.url] = total_latency
                    if ok:
                        recovered += 1
                    retry_skipped = detail.startswith("[circuit-breaker]")
                    marker = f"deferred_retry={pass_no - 1}"
                    # O marcador do pulo precisa abrir o detalhe: é por ele que
                    # ``_is_untested_skip`` reconhece o stream não testado. Com
                    # o prefixo ``[transient]`` na frente, o catálogo gravava
                    # ``failed`` e cofre, auto-block e gate contavam falhas que
                    # ninguém testou (AUD-03).
                    if ok:
                        final_detail = f"{detail} | {marker}"
                    elif retry_skipped:
                        final_detail = (
                            f"{detail} | {marker}; first={first_detail[:160]}"
                        )
                    else:
                        final_detail = (
                            f"[transient] {detail} | {marker}; "
                            f"first={first_detail[:160]}"
                        )
                    results[index] = (entry, ok, final_detail)
                    # Pulo do breaker não é veredito sobre a URL; não vai ao cache.
                    if cache is not None and not retry_skipped:
                        cache_updates.append(
                            (
                                entry.url,
                                ok,
                                final_detail,
                                total_latency,
                                cache_context_by_url.get(entry.url, ""),
                            )
                        )
            flush_cache_updates(force=True)
            feedback(
                f"validate: {name} passagem concluida "
                f"recuperados={recovered}/{attempted}"
            )
            return attempted, recovered

        if candidates:
            _, deferred_retries_recovered = run_retry_pass(2, candidates, None)
        # AUD-21: a 2ª passagem recuperava um terço das transitórias, sinal de
        # que um único retry é pouco. O que segue transitório (e foi testado)
        # ganha uma 3ª tentativa, minutos depois e dentro de um orçamento.
        third = [
            (index, entry, first_detail)
            for index, entry, first_detail in candidates
            if not results[index][1] and results[index][2].startswith("[transient]")
        ]
        if DEFAULT_ACTIVE_THIRD_PASS and third:
            if DEFAULT_ACTIVE_THIRD_PASS_MIN_GAP > 0:
                feedback(
                    "validate: terceira passagem espera "
                    f"{DEFAULT_ACTIVE_THIRD_PASS_MIN_GAP:.0f}s depois da segunda"
                )
                time.sleep(DEFAULT_ACTIVE_THIRD_PASS_MIN_GAP)
            third_deadline = (
                time.monotonic() + DEFAULT_ACTIVE_THIRD_PASS_BUDGET
                if DEFAULT_ACTIVE_THIRD_PASS_BUDGET > 0
                else None
            )
            third_pass_attempted, third_pass_recovered = run_retry_pass(
                3, third, third_deadline
            )

    slow_lane_recovered = 0
    if slow_lane_entries:
        lane_timeout = max(timeout, DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT)
        try:
            lane_workers_cap = max(
                1,
                int(
                    os.environ.get(
                        "IPTV_ACTIVE_DEFERRED_RETRY_WORKERS",
                        str(DEFAULT_WORKERS),
                    )
                ),
            )
        except ValueError:
            lane_workers_cap = DEFAULT_WORKERS
        lane_workers = max(1, min(workers * 2, lane_workers_cap))
        feedback(
            f"validate: slow-lane re-testando {len(slow_lane_entries)} URLs adiadas "
            f"timeout={lane_timeout}s workers={lane_workers}"
        )
        with (
            operation_phase("validate.slow_lane"),
            cf.ThreadPoolExecutor(max_workers=lane_workers) as lane_pool,
        ):
            lane_futures: dict[
                cf.Future[tuple[bool, str, float]], tuple[Entry, int]
            ] = {}
            for entry in _host_fair_order(slow_lane_entries, lambda item: item.url):
                kwargs_lane: dict[str, Any] = {"limiter": limiter, "max_retries": 0}
                playback_headers = entry_playback_headers(entry)
                if playback_headers:
                    kwargs_lane["headers"] = playback_headers
                future = lane_pool.submit(
                    concurrency.probe,
                    entry.url,
                    max(lane_timeout, slow_retry_timeout)
                    if DEFAULT_ACTIVE_ADAPTIVE_TIMEOUT
                    and urlparse(entry.url).hostname in slow_start_hosts
                    else lane_timeout,
                    USER_AGENT,
                    kwargs_lane,
                )
                lane_futures[future] = (entry, slow_lane_slots[entry.url])
            lane_done = 0
            for future in cf.as_completed(lane_futures):
                entry, slot = lane_futures[future]
                try:
                    ok, detail, lane_latency = future.result()
                except Exception as exc:
                    ok, detail, lane_latency = False, f"exception: {exc}", None
                if ok:
                    slow_lane_recovered += 1
                results[slot] = (entry, ok, f"[slow-lane] {detail}")
                if cache is not None:
                    cache_updates.append(
                        (
                            entry.url,
                            ok,
                            f"[slow-lane] {detail}",
                            lane_latency,
                            cache_context_by_url.get(entry.url, ""),
                        )
                    )
                lane_done += 1
                advance_run_progress(lane_done, len(slow_lane_entries))
                if lane_done % 250 == 0:
                    feedback(
                        f"validate: slow-lane {lane_done}/{len(slow_lane_entries)} "
                        f"recuperados={slow_lane_recovered}"
                    )
        flush_cache_updates(force=True)
        feedback(
            "validate: slow-lane concluida "
            f"recuperados={slow_lane_recovered}/{len(slow_lane_entries)}"
        )

    # O que está no ar só sai com dois testes. As transitórias já passaram pela
    # 2ª passagem; aqui entram o 404, a recusa, o resultado de cache e o cofre.
    # A placa de aviso abre e decodifica: a sonda ativa a aprovaria. O segundo
    # teste dela é outra leitura do começo do vídeo, e só quem deixou de
    # mostrar a placa segue para a sonda.
    still_slates = _recheck_notice_slates(
        [
            entry
            for entry, ok, detail in results
            if not ok and entry.url in on_air and is_slate_detail(detail)
        ],
        timeout,
    )
    published_retry = [
        (index, entry, detail)
        for index, (entry, ok, detail) in enumerate(results)
        if not ok
        and entry.url in on_air
        and entry.url not in still_slates
        and "deferred_retry=" not in detail
        and not entry_uses_drm(entry)
        and (
            detail.startswith(validation_outcome.VAULT_PREFIX)
            or not _is_untested_skip(detail)
        )
    ]
    published_recovered = 0
    if published_retry:
        published_timeout = max(timeout, DEFAULT_ACTIVE_DEFERRED_RETRY_TIMEOUT)
        feedback(
            f"validate: segundo teste de {len(published_retry)} streams no ar "
            f"que reprovaram timeout={published_timeout}s"
        )
        with (
            operation_phase("validate.published_retry"),
            cf.ThreadPoolExecutor(
                max_workers=max(1, min(workers, DEFAULT_WORKERS))
            ) as published_pool,
        ):
            published_futures = {
                published_pool.submit(
                    concurrency.probe,
                    entry.url,
                    published_timeout,
                    USER_AGENT,
                    {
                        "limiter": limiter,
                        "max_retries": 0,
                        **(
                            {"headers": headers}
                            if (headers := entry_playback_headers(entry))
                            else {}
                        ),
                    },
                ): (index, entry, first)
                for index, entry, first in _host_fair_order(
                    published_retry, lambda item: item[1].url
                )
            }
            for checked, future in enumerate(cf.as_completed(published_futures), 1):
                index, entry, first = published_futures[future]
                try:
                    ok, detail, retry_latency = future.result()
                except Exception as exc:
                    ok, detail, retry_latency = False, f"exception: {exc}", None
                advance_run_progress(checked, len(published_retry))
                published_recovered += int(ok)
                final = f"{detail} | {PUBLISHED_RETRY_MARKER}"
                if not ok:
                    final += f"; first={first[:160]}"
                if retry_latency is not None:
                    latency_map[entry.url] = retry_latency
                results[index] = (entry, ok, final)
                if cache is not None:
                    cache_updates.append(
                        (
                            entry.url,
                            ok,
                            final,
                            retry_latency,
                            cache_context_by_url.get(entry.url, ""),
                        )
                    )
        flush_cache_updates(force=True)
        feedback(
            "validate: segundo teste dos streams no ar concluido "
            f"recuperados={published_recovered}/{len(published_retry)}"
        )

    if network:
        network.check("validate.results", force=True)
    resource_sampler.sample(active_probes=0, queued_probes=0, force=True)
    resource_summary = resource_sampler.summary()
    to_test.clear()
    cache_maintenance_end = {"removed": 0, "vacuum_pages": 0}
    flush_cache_updates(force=True)
    if cache is not None:
        try:
            cache_maintenance_end = cache.maintain()
        except RuntimeError as exc:
            feedback(
                f"validate: erro mantendo cache; ignorando. {exc}",
                level="error",
            )
            cache = None

    results.sort(
        key=lambda item: (
            item[0].source_group,
            item[0].source,
            item[0].title.lower(),
            item[0].url,
        )
    )
    with catalog_shadow() as catalog:
        run = current_pipeline_run()
        if catalog is not None and run is not None:
            try:
                catalog.preload_identity_caches(variants=True)
                with catalog.transaction():
                    for ordinal, (entry, ok, detail) in enumerate(results, 1):
                        # A validação lê a M3U normalizada já serializada; este
                        # registro é a fronteira definitiva entre a seleção
                        # publicada e o exportador direto, mesmo se um estágio
                        # anterior não tiver conseguido gravar a proveniência.
                        catalog.record_entry(
                            run,
                            replace(
                                entry, source_url=f"catalog-normalized://{run.run_id}"
                            ),
                            ordinal,
                        )
                        catalog.record_validation(
                            run,
                            entry,
                            ok,
                            detail,
                            latency_map.get(entry.url),
                            detail.startswith("[cache]"),
                            tested=not _is_untested_skip(detail),
                        )
            except Exception as exc:
                feedback(
                    f"catalog: nao foi possivel registrar validacao ({exc})",
                    level="warn",
                )
    vault_report: dict[str, object] = {
        "enabled": vault_enabled,
        "ignored": bool(ignore_vault and vault_enabled),
        "skipped": vault_skipped,
        "probation": vault_probation,
        "reviewed": len(vault_review),
        "transitions": {},
        "states": {},
        "by_class": {},
        "recovery": {},
    }
    if vault_enabled:
        try:
            with StreamVault(stream_vault_path(), VaultPolicy.from_env()) as vault:
                if vault_review:
                    review_tested: collections.Counter[str] = collections.Counter()
                    review_recovered: collections.Counter[str] = collections.Counter()
                    for entry, ok, detail in results:
                        failure_class = vault_review.get(vault_keys.get(entry.url, ""))
                        if failure_class is None or _is_untested_skip(detail):
                            continue
                        review_tested[failure_class] += 1
                        if ok:
                            review_recovered[failure_class] += 1
                    vault.record_recovery(review_tested, review_recovered)
                    vault_report["recovery"] = {
                        failure_class: {
                            "tested": total,
                            "recovered": review_recovered[failure_class],
                        }
                        for failure_class, total in sorted(review_tested.items())
                    }
                transitions = vault.record(
                    (
                        vault_keys.get(entry.url) or catalog_url_key(entry.url),
                        ok,
                        classify_validation_outcome(entry, ok, detail),
                    )
                    for entry, ok, detail in results
                    if not _is_untested_skip(detail)
                    and not detail.startswith("[cache]")
                )
                vault_report["transitions"] = dict(sorted(transitions.items()))
                vault_report["states"] = dict(sorted(vault.stats().items()))
                by_class: dict[str, dict[str, int]] = {}
                for (transition, failure_class), count in sorted(
                    vault.last_by_class.items()
                ):
                    side = "saidas" if transition == "recuperado" else "entradas"
                    class_counts = by_class.setdefault(
                        failure_class or "?", {"entradas": 0, "saidas": 0}
                    )
                    class_counts[side] += count
                vault_report["by_class"] = by_class
            feedback(
                f"validate: cofre descansando={vault_skipped} "
                f"transicoes={vault_report['transitions']} "
                f"estados={vault_report['states']}"
            )
        except (sqlite3.Error, OSError) as exc:
            feedback(f"validate: cofre nao atualizado; {exc}", level="error")
    confirmed_dead = {
        entry.url
        for entry, ok, detail in results
        if not ok
        and entry.url in on_air
        and PUBLISHED_RETRY_MARKER in detail
        and not _is_untested_skip(detail)
        and not _is_inconclusive_failure(detail)
    }
    valid, grace_stats = _apply_functional_hysteresis(results, on_air, confirmed_dead)
    if CURRENT_DIR.parent.parent.name == ".staging":
        publish_guard.write_confirmed_dead(CURRENT_DIR, confirmed_dead & on_air)
        publish_guard.write_confirmed_dead(
            CURRENT_DIR, still_slates, publish_guard.NOTICE_SLATE_FILE
        )
    if grace_stats["held"] or grace_stats["expired"]:
        feedback(
            f"validate: histerese manteve {grace_stats['held']:,} streams no "
            f"funcional ({grace_stats['held_untested']:,} sequer testados) e "
            f"aposentou {grace_stats['expired']:,} apos "
            f"{grace_stats['grace_runs']} runs de carencia "
            f"({grace_stats['untested_grace_runs']} para nao testados)"
        )
    outcome_summary = _summarize_validation_outcomes(
        results, published_count=len(valid), held_count=grace_stats["held"]
    )
    invalid_samples = cast(list[str], outcome_summary["invalid_samples"])
    invalid_count = _coerce_int(outcome_summary["invalid_count"])
    not_tested_count = _coerce_int(outcome_summary["not_tested_count"])
    not_tested_reasons = cast(dict[str, int], outcome_summary["not_tested_reasons"])
    top_failures = cast(list[tuple[str, int]], outcome_summary["top_failures"])
    failure_classes = collections.Counter(
        classify_validation_outcome(entry, ok, detail) for entry, ok, detail in results
    )
    resource_signal = _validation_resource_signal(top_failures)
    resource_summary["eagain_failures"] = sum(
        count
        for detail, count in top_failures
        if "resource temporarily unavailable" in detail.lower()
    )
    tested_total = _coerce_int(outcome_summary["tested_total"])
    validated_ok = _coerce_int(outcome_summary["validated_ok"])
    tested_success_rate = _coerce_float(outcome_summary["tested_success_rate"])
    raw_success_rate = _coerce_float(outcome_summary["raw_success_rate"])
    cached_valid = sum(
        1 for _entry, ok, detail in results if ok and detail.startswith("[cache]")
    )
    cached_invalid = sum(
        1 for _entry, ok, detail in results if not ok and detail.startswith("[cache]")
    )
    fresh_tested = max(0, tested_total - cache_hits)
    fresh_valid = max(0, validated_ok - cached_valid)
    fresh_success_rate = (
        round((fresh_valid / fresh_tested) * 100, 2) if fresh_tested > 0 else 0.0
    )
    revalidation_results = [
        (ok, detail)
        for entry, ok, detail in results
        if entry.url in cache_revalidation_selected and not _is_untested_skip(detail)
    ]
    revalidation_by_host: dict[str, list[bool]] = {}
    for entry, ok, detail in results:
        if entry.url in cache_revalidation_selected and not _is_untested_skip(detail):
            host = urlparse(entry.url).hostname or ""
            if host:
                revalidation_by_host.setdefault(host, []).append(ok)
    # Host médio não junta a amostra mínima com 5% do cache. Se ninguém da
    # amostra respondeu, os testes frescos do mesmo host completam a prova.
    fresh_by_host: dict[str, list[bool]] = {}
    for entry, ok, detail in results:
        if detail.startswith("[cache]") or _is_untested_skip(detail):
            continue
        fresh_by_host.setdefault(urlparse(entry.url).hostname or "", []).append(ok)
    degraded_hosts = set()
    for host, outcomes in revalidation_by_host.items():
        evidence = outcomes if any(outcomes) else fresh_by_host[host]
        if (
            len(evidence) >= DEFAULT_CACHE_ADAPTIVE_MIN_SAMPLES
            and sum(evidence) / len(evidence) * 100 < DEFAULT_CACHE_ADAPTIVE_CONFIRM_PCT
        ):
            degraded_hosts.add(host)
    shortened_cache_entries = 0
    if cache is not None and degraded_hosts:
        shortened_cache_entries = cache.shorten_valid_hosts(
            degraded_hosts, DEFAULT_CACHE_ADAPTIVE_VALID_TTL
        )
    host_decay: dict[str, float] = previous_decay
    host_ttl_seconds: dict[str, int] = {}
    decay_shortened_entries = 0
    if revalidation_by_host:
        try:
            host_decay = update_cache_host_decay(revalidation_by_host, previous_decay)
        except OSError as exc:
            feedback(f"validate: decaimento do cache nao gravado: {exc}", level="warn")
    # O decaimento diário encurtava quase todo o cache semanal antes da
    # próxima execução. Hosts degradados continuam no reteste curto acima.
    ceiling = min(DEFAULT_CACHE_TTL_VALID, DEFAULT_CACHE_HOST_TTL_MAX)
    for host, value in host_decay.items():
        if VALIDATION_CACHE_PATH == VOD_VALIDATION_CACHE_PATH or host in degraded_hosts:
            continue
        host_ttl = host_valid_ttl(value, ceiling, DEFAULT_CACHE_HOST_TTL_MIN)
        if host_ttl < ceiling:
            host_ttl_seconds[host] = host_ttl
    if cache is not None and host_ttl_seconds:
        by_ttl: dict[int, set[str]] = {}
        for host, host_ttl in host_ttl_seconds.items():
            by_ttl.setdefault(host_ttl, set()).add(host)
        for host_ttl, hosts in by_ttl.items():
            decay_shortened_entries += cache.shorten_valid_hosts(hosts, host_ttl)
    cache_adaptation = {
        "min_samples": DEFAULT_CACHE_ADAPTIVE_MIN_SAMPLES,
        "confirm_pct_threshold": DEFAULT_CACHE_ADAPTIVE_CONFIRM_PCT,
        "reduced_valid_ttl_seconds": DEFAULT_CACHE_ADAPTIVE_VALID_TTL,
        "degraded_hosts": sorted(degraded_hosts),
        "stale_cache_invalidations": shortened_cache_entries,
        "decay_hosts_measured": len(host_decay),
        "decay_hot_hosts": len(hot_decay_hosts),
        "decay_ttl_hosts": len(host_ttl_seconds),
        "decay_shortened_entries": decay_shortened_entries,
        "host_confirmation": {
            host: round(sum(outcomes) / len(outcomes) * 100, 2)
            for host, outcomes in sorted(revalidation_by_host.items())
        },
    }
    cache_revalidation = {
        "enabled": DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT > 0,
        "sample_pct": DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT,
        "selected": len(cache_revalidation_selected),
        "tested": len(revalidation_results),
        "valid": sum(1 for ok, _detail in revalidation_results if ok),
        "invalid": sum(1 for ok, _detail in revalidation_results if not ok),
        "priority_selected": len(revalidation_priority_urls),
    }

    feedback(
        f"validate: concluido total={len(results)} valid={validated_ok} "
        f"publicados={len(valid)} invalid={invalid_count} cache_hits={cache_hits}"
    )
    if host_prefilter_skipped:
        feedback(
            f"validate: taxa bruta={raw_success_rate}% "
            f"taxa efetiva (excl. {host_prefilter_skipped} prefiltrados)={tested_success_rate}%",
            level="warn",
        )
    if top_failures:
        feedback(
            "validate: principais falhas: "
            + "; ".join(f"{reason}={count}" for reason, count in top_failures[:5]),
            level="warn",
        )
    resource_maxima = cast(dict[str, int], resource_summary.get("maxima", {}))
    feedback(
        "validate: recursos "
        f"amostras={len(resource_summary['samples'])} "
        f"ffmpeg_peak={resource_maxima.get('ffmpeg_processes', 0)} "
        f"rss_peak_kib={resource_maxima.get('rss_kib', 0)} "
        f"fds_peak={resource_maxima.get('open_fds', 0)} "
        f"eagain={resource_summary['eagain_failures']}",
    )
    if resource_signal is not None:
        feedback(
            "validate: sinal de recurso local "
            + ", ".join(f"{key}={value}" for key, value in resource_signal.items()),
            level="warn",
        )

    source_total: dict[str, int] = {}
    source_tested: dict[str, int] = {}
    source_not_tested: dict[str, int] = {}
    source_ok: dict[str, int] = {}
    source_fresh_tested: dict[str, int] = {}
    source_fresh_ok: dict[str, int] = {}
    source_cached_valid: dict[str, int] = {}
    source_fresh_probe_ms: dict[str, float] = {}
    source_wasted_probe_ms: dict[str, float] = {}
    source_failure_classes: dict[str, collections.Counter[str]] = {}
    source_hosts: dict[str, set[str]] = {}
    source_score: dict[str, float] = {}
    source_vault_skipped: dict[str, int] = {}
    for entry, ok, detail in results:
        source = entry.source
        source_total[source] = source_total.get(source, 0) + 1
        stat_host = urlparse(entry.url).hostname
        if stat_host:
            source_hosts.setdefault(source, set()).add(stat_host)
        if _is_untested_skip(detail):
            source_not_tested[source] = source_not_tested.get(source, 0) + 1
            if detail.startswith("[vault]"):
                source_vault_skipped[source] = source_vault_skipped.get(source, 0) + 1
            continue
        source_tested[source] = source_tested.get(source, 0) + 1
        if detail.startswith("[cache]"):
            if ok:
                source_cached_valid[source] = source_cached_valid.get(source, 0) + 1
            continue
        source_fresh_tested[source] = source_fresh_tested.get(source, 0) + 1
        probe_ms = float(latency_map.get(entry.url) or 0.0)
        source_fresh_probe_ms[source] = (
            source_fresh_probe_ms.get(source, 0.0) + probe_ms
        )
        failure_class = classify_validation_outcome(entry, ok, detail)
        source_failure_classes.setdefault(source, collections.Counter())[
            failure_class
        ] += 1
        if ok:
            source_ok[source] = source_ok.get(source, 0) + 1
            source_fresh_ok[source] = source_fresh_ok.get(source, 0) + 1
        else:
            source_wasted_probe_ms[source] = (
                source_wasted_probe_ms.get(source, 0.0) + probe_ms
            )

    for source in source_total:
        ok_count = source_ok.get(source, 0)
        tested_count = source_tested.get(source, 0)
        richness = source_richness.get(source, 0.0)
        source_score[source] = round(
            (ok_count / max(1, tested_count)) * 100 + richness,
            2,
        )

    ranked_valid = sorted(
        valid,
        key=lambda e: (
            -source_score.get(e.source, 0.0),
            e.source_group,
            e.source,
            e.title.lower(),
            e.url,
        ),
    )

    validated_current = CURRENT_DIR / "functional.m3u"
    out_dir = VALIDATED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    write_playlist(
        validated_current,
        ranked_valid,
        "IPTV Functional",
        "Playlist validada, enriquecida e ranqueada",
        rich_titles=True,
    )
    write_playlist(
        out_dir / "functional.m3u",
        ranked_valid,
        "IPTV Functional",
        "Playlist validada, enriquecida e ranqueada",
        rich_titles=True,
        extra_comments=[
            f"INPUT: {input_file}",
            f"TIMEOUT: {timeout}",
            f"WORKERS: {workers}",
        ],
    )

    ranking_rows = []
    for source, total in sorted(
        source_total.items(),
        key=lambda kv: (
            -source_ok.get(kv[0], 0) / max(1, source_tested.get(kv[0], 0)),
            -source_tested.get(kv[0], 0),
            kv[0],
        ),
    ):
        valid_count = source_ok.get(source, 0) + source_cached_valid.get(source, 0)
        tested_count = source_tested.get(source, 0)
        fresh_tested_count = source_fresh_tested.get(source, 0)
        fresh_valid_count = source_fresh_ok.get(source, 0)
        cached_valid_count = source_cached_valid.get(source, 0)
        not_tested_source = source_not_tested.get(source, 0)
        failure_count = tested_count - valid_count
        success = round((valid_count / tested_count) * 100, 2) if tested_count else 0.0
        ranking_rows.append(
            {
                "source": source,
                "total": total,
                "tested": tested_count,
                "fresh_tested": fresh_tested_count,
                "fresh_valid": fresh_valid_count,
                "fresh_success_rate": (
                    round((fresh_valid_count / fresh_tested_count) * 100, 2)
                    if fresh_tested_count
                    else None
                ),
                "cached_valid": cached_valid_count,
                "unique_streams": total,
                "host_diversity": len(source_hosts.get(source, set())),
                "net_contribution": round(
                    fresh_valid_count + cached_valid_count * 0.1, 2
                ),
                "fresh_probe_seconds": round(
                    source_fresh_probe_ms.get(source, 0.0) / 1000.0, 2
                ),
                "wasted_probe_seconds": round(
                    source_wasted_probe_ms.get(source, 0.0) / 1000.0, 2
                ),
                "failure_classes": dict(
                    sorted(source_failure_classes.get(source, {}).items())
                ),
                "not_tested": not_tested_source,
                "vault_skipped": source_vault_skipped.get(source, 0),
                "valid": valid_count,
                "invalid": failure_count,
                "success_rate": success,
                "score": source_score.get(source, 0.0),
            }
        )
    fresh_stability = source_fresh_stability(ranking_rows, today=today)
    for row in ranking_rows:
        row.update(fresh_stability.get(str(row["source"]), {}))
        row["unique_valid_contribution"] = row["valid"]
        uptime_30d = row.get("fresh_uptime_30d")
        row["stability_30d_pct"] = uptime_30d
        row["status_churn_30d_pct"] = (
            round(2 * min(float(uptime_30d), 100.0 - float(uptime_30d)), 2)
            if isinstance(uptime_30d, (int, float))
            else None
        )
        row_fresh_valid = _coerce_int(row["fresh_valid"])
        row["probe_cost_per_fresh_valid_seconds"] = (
            round(_coerce_float(row["fresh_probe_seconds"]) / row_fresh_valid, 3)
            if row_fresh_valid
            else None
        )
    # Favorece contribuição válida única e estável, usando o custo como
    # desempate. Uma fonte volumosa/redundante não domina apenas por tamanho.
    ranking_rows.sort(
        key=lambda row: (
            -_coerce_float(row["unique_valid_contribution"]),
            -_coerce_float(row["stability_30d_pct"]),
            _coerce_float(row["probe_cost_per_fresh_valid_seconds"]),
            -_coerce_int(row["host_diversity"]),
            str(row["source"]),
        )
    )

    stage_metrics: dict[str, dict[str, float | int]] = {}
    for stage, values in http_stage_durations.items():
        # Cada estágio só entra no dicionário junto com sua primeira duração.
        ordered = sorted(values)
        p95_index = min(len(ordered) - 1, int((len(ordered) - 1) * 0.95))
        stage_metrics[stage] = {
            "count": http_stage_counts.get(stage, 0),
            "duration_ms_total": round(sum(ordered), 2),
            "duration_ms_p50": round(ordered[len(ordered) // 2], 2),
            "duration_ms_p95": round(ordered[p95_index], 2),
        }

    report = {
        "today": today,
        "input": str(input_file),
        "output": str(validated_current),
        "total_checked": len(results),
        "valid": validated_ok,
        "published": len(valid),
        "transient_deferred": len(transient_urls),
        "transient_recovered": sum(
            1 for entry, ok, _ in results if ok and entry.url in transient_urls
        ),
        "transient_unresolved": sum(
            1 for entry, ok, _ in results if not ok and entry.url in transient_urls
        ),
        "hysteresis": grace_stats,
        "invalid": invalid_count,
        # AUD-04: transitório é "não sei", não "morto". ``invalid`` segue
        # fechando o contrato (testadas = válidas + inválidas); estes dois
        # separam o que é veredito do que ficou inconclusivo.
        "inconclusive": failure_classes.get("transient", 0),
        "segment_deferred_to_probe": len(segment_deferred_urls),
        "segment_deferred_recovered": sum(
            1 for entry, ok, _ in results if ok and entry.url in segment_deferred_urls
        ),
        "invalid_definitive": invalid_count - failure_classes.get("transient", 0),
        "not_tested": not_tested_count,
        "not_tested_reasons": not_tested_reasons,
        **validation_identity,
        "cache_mode": "reuse" if use_cache else "refresh",
        "include_auxiliary": include_auxiliary,
        "cache_hits": cache_hits,
        "cache_reuse_invalid": DEFAULT_CACHE_REUSE_INVALID,
        "cached_valid": cached_valid,
        "cached_invalid": cached_invalid,
        "fresh_tested": fresh_tested,
        "fresh_valid": fresh_valid,
        "fresh_success_rate": fresh_success_rate,
        "cache_revalidation": cache_revalidation,
        "cache_adaptation": cache_adaptation,
        "cache_ttl": DEFAULT_CACHE_TTL,
        "cache_ttl_valid": DEFAULT_CACHE_TTL_VALID,
        "cache_ttl_invalid": DEFAULT_CACHE_TTL_INVALID,
        "cache_policy": {
            "valid_http": DEFAULT_CACHE_POLICY.valid_http,
            "valid_hls": DEFAULT_CACHE_POLICY.valid_hls,
            "valid_tokenized": DEFAULT_CACHE_POLICY.valid_tokenized,
            "invalid_transient": DEFAULT_CACHE_POLICY.invalid_transient,
            "invalid_definitive": DEFAULT_CACHE_POLICY.invalid_definitive,
        },
        "cache_batched": DEFAULT_CACHE_BATCHED,
        "cache_maintenance_start": cache_maintenance_start,
        "cache_maintenance_end": cache_maintenance_end,
        "timeout": timeout,
        "workers": workers,
        "max_inflight": max_inflight,
        "validation_inflight_factor": DEFAULT_VALIDATION_INFLIGHT_FACTOR,
        "http_preflight_enabled": DEFAULT_HTTP_PREFLIGHT,
        "http_preflight_timeout": DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE,
        "http_preflight_timeout_base": DEFAULT_HTTP_PREFLIGHT_TIMEOUT,
        "async_http": {
            "enabled": DEFAULT_ASYNC_HTTP,
            "used": bool(http_stage_counts),
            "fallback_reason": "socks_proxy"
            if socks_proxy_configured()
            else "preflight_disabled"
            if not DEFAULT_HTTP_PREFLIGHT
            else ""
            if use_async_http
            else "legacy_or_monkeypatched",
            "max_connections": DEFAULT_HTTP_MAX_CONNECTIONS,
            "preflight_max_connections": DEFAULT_HTTP_PREFLIGHT_MAX_CONNECTIONS,
            **(
                {
                    "stream": True,
                    "stream_probes": len(streamed),
                    "stream_http_limit": http_limit,
                    "stream_probe_limit": stream_limit,
                }
                if streaming
                else {}
            ),
            "batch_size": DEFAULT_HTTP_PREFLIGHT_BATCH_SIZE,
            "batch_deadline_seconds": DEFAULT_HTTP_PREFLIGHT_BATCH_DEADLINE,
            "deadline_deferred": preflight_deadline_deferred,
            "batches": async_http_batches,
            "batch_timings": async_http_batch_timings,
            "cache_checkpoint_flushes": cache_flushes,
            "max_per_host": DEFAULT_HTTP_MAX_PER_HOST,
            "max_bytes": DEFAULT_HTTP_MAX_BYTES,
            "retries": DEFAULT_HTTP_RETRIES,
            "retry_budget_per_host": DEFAULT_HTTP_RETRY_BUDGET_PER_HOST,
            "failure_threshold": DEFAULT_HOST_CIRCUIT_THRESHOLD,
        },
        "validation_stages": stage_metrics,
        "adaptive_hosts": adaptive_host_stats,
        "resource_samples": resource_summary,
        "probe_concurrency": concurrency.summary(),
        "circuit_skipped": circuit_skipped,
        "stream_vault": vault_report,
        "async_preflight_deferred": async_preflight_deferred,
        "preflight_skip_requeued": preflight_skip_requeued,
        "circuit_breaker": {
            "active_probes_avoided": circuit_skipped,
            "preflight_probes_avoided": preflight_skip_requeued,
            "trips": sum(
                int(row.get("circuit_trips", 0)) for row in adaptive_host_stats.values()
            ),
            "half_open_canaries": sum(
                int(row.get("half_open_probes", 0))
                for row in adaptive_host_stats.values()
            ),
            "recoveries": sum(
                int(row.get("circuit_recoveries", 0))
                for row in adaptive_host_stats.values()
            ),
        },
        "circuit_breaker_enabled": DEFAULT_HOST_CIRCUIT_BREAKER,
        "circuit_breaker_threshold": DEFAULT_HOST_CIRCUIT_THRESHOLD,
        "circuit_tripped_hosts": sorted(tripped_hosts),
        "transient_host_suggestions": suggest_transient_hosts(
            tripped_hosts,
            {
                h: int(host_skips_since_probe.get(h, 0))
                + (1 if h in tripped_hosts else 0)
                for h in tripped_hosts
            },
        ),
        "active_transient_retries": DEFAULT_ACTIVE_TRANSIENT_RETRIES,
        "active_deferred_retries": DEFAULT_ACTIVE_DEFERRED_RETRIES,
        "active_first_pass_timeout": DEFAULT_ACTIVE_FIRST_PASS_TIMEOUT,
        "deferred_retries_attempted": deferred_retries_attempted,
        "third_pass_attempted": third_pass_attempted,
        "third_pass_recovered": third_pass_recovered,
        "deferred_retries_recovered": deferred_retries_recovered,
        "slow_lane": {
            "enabled": DEFAULT_SLOW_LANE,
            "slow_start_enabled": DEFAULT_SLOW_START_LANE,
            "hosts": len(slow_lane_hosts),
            "slow_start_hosts": len(slow_start_hosts),
            "deferred": len(slow_lane_entries),
            "recovered": slow_lane_recovered,
        },
        "unsupported_drm": drm_unsupported,
        "failure_classes": dict(sorted(failure_classes.items())),
        "circuit_half_open_probes": half_open_probes,
        "circuit_half_open_recoveries": half_open_recoveries,
        "circuit_probe_every": DEFAULT_HOST_CIRCUIT_PROBE_EVERY,
        "active_adaptive_timeout": DEFAULT_ACTIVE_ADAPTIVE_TIMEOUT,
        "active_adaptive_applied": adaptive_timeouts_applied,
        "slow_retry_candidates": len(slow_retry_urls),
        "active_slow_host_ms": DEFAULT_ACTIVE_SLOW_HOST_MS,
        "active_slow_host_timeout": DEFAULT_ACTIVE_SLOW_HOST_TIMEOUT,
        "socks_proxy": is_socks_proxy_configured(),
        "active_probe": DEFAULT_ACTIVE_PROBE,
        "active_probe_timeout": (
            max(1, min(timeout, DEFAULT_ACTIVE_PROBE_TIMEOUT))
            if DEFAULT_ACTIVE_PROBE_TIMEOUT > 0
            else max(1, timeout)
        ),
        "ffmpeg_via_torsocks": USE_TORSOCKS_FOR_FFMPEG and DEFAULT_ACTIVE_PROBE,
        "ffmpeg_memory_limit_mib": DEFAULT_FFMPEG_MEMORY_LIMIT_MIB,
        "ffmpeg_max_alloc_bytes": DEFAULT_FFMPEG_MAX_ALLOC_BYTES,
        "ffmpeg_threads": DEFAULT_FFMPEG_THREADS,
        "ffmpeg_probesize": DEFAULT_FFMPEG_PROBESIZE,
        "ffmpeg_analyze_duration_us": DEFAULT_FFMPEG_ANALYZE_DURATION_US,
        "ffmpeg_min_available_mib": DEFAULT_FFMPEG_MIN_AVAILABLE_MIB,
        "host_prefilter_enabled": DEFAULT_HOST_PREFILTER,
        "host_prefilter_min_urls": DEFAULT_HOST_PREFILTER_MIN_URLS,
        "host_prefilter_sample": DEFAULT_HOST_PREFILTER_SAMPLE,
        "host_prefilter_sample_large": DEFAULT_HOST_PREFILTER_SAMPLE_LARGE,
        "host_prefilter_large_host_urls": DEFAULT_HOST_PREFILTER_LARGE_HOST_URLS,
        "host_prefilter_min_success_pct": DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT,
        "host_prefilter_skipped": host_prefilter_skipped,
        "host_prefilter_hosts": host_prefilter_hosts,
        "tested_total": tested_total,
        "raw_success_rate": raw_success_rate,
        "tested_success_rate": tested_success_rate,
        "source_ranking": ranking_rows,
        "host_probe_ranking": _host_probe_ranking(results, latency_map),
        "probe_optimization": {
            "strategy": "within_run_circuit_breaker_with_half_open_canaries",
            "active_probes_avoided": circuit_skipped,
            "half_open_canary_probes": half_open_probes,
            "half_open_recoveries": half_open_recoveries,
            "canary_every_skipped": DEFAULT_HOST_CIRCUIT_PROBE_EVERY,
            "healthy_canary_every_skipped": DEFAULT_HOST_CIRCUIT_HEALTHY_PROBE_EVERY,
            "healthy_host_holds": healthy_holds,
            "healthy_host_trips": healthy_trips,
        },
        "invalid_samples": invalid_samples,
        "top_failures": [
            {"detail": detail, "count": count} for detail, count in top_failures
        ],
    }
    if resource_signal is not None:
        report["resource_signal"] = resource_signal
    if DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS and tripped_hosts:
        try:
            applied = apply_blocked_hosts(
                [{"host": h, "streams": 0} for h in sorted(tripped_hosts)],
                ttl_days=14,
            )
            report["auto_quarantine_applied"] = applied
            if applied:
                feedback(
                    f"validate: auto-quarentena aplicou {applied} hosts transitórios (TTL 14d)"
                )
        except OSError as exc:
            report["auto_quarantine_applied"] = 0
            feedback(f"validate: auto-quarentena falhou: {exc}", level="warn")
    else:
        report["auto_quarantine_applied"] = 0
    metrics_contract = _validation_metric_contract(report)
    report["metrics_contract"] = metrics_contract
    if not metrics_contract["valid"]:
        failures = ", ".join(metrics_contract["errors"])
        raise ValueError(f"contrato de métricas da validação violado: {failures}")
    attach_run_metadata(report)
    report_dir = REPORTS_DIR / today
    report_dir.mkdir(parents=True, exist_ok=True)
    with (report_dir / "ranking.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "source",
                "total",
                "tested",
                "fresh_tested",
                "fresh_valid",
                "fresh_success_rate",
                "cached_valid",
                "unique_streams",
                "host_diversity",
                "net_contribution",
                "unique_valid_contribution",
                "fresh_probe_seconds",
                "wasted_probe_seconds",
                "probe_cost_per_fresh_valid_seconds",
                "stability_30d_pct",
                "status_churn_30d_pct",
                "fresh_uptime_7d",
                "fresh_days_7d",
                "fresh_uptime_30d",
                "fresh_days_30d",
                "not_tested",
                "vault_skipped",
                "valid",
                "invalid",
                "success_rate",
                "score",
            ]
        )
        for row in ranking_rows:
            writer.writerow(
                [
                    row["source"],
                    row["total"],
                    row["tested"],
                    row["fresh_tested"],
                    row["fresh_valid"],
                    row["fresh_success_rate"],
                    row["cached_valid"],
                    row["unique_streams"],
                    row["host_diversity"],
                    row["net_contribution"],
                    row["unique_valid_contribution"],
                    row["fresh_probe_seconds"],
                    row["wasted_probe_seconds"],
                    row["probe_cost_per_fresh_valid_seconds"],
                    row["stability_30d_pct"],
                    row["status_churn_30d_pct"],
                    row.get("fresh_uptime_7d"),
                    row.get("fresh_days_7d"),
                    row.get("fresh_uptime_30d"),
                    row.get("fresh_days_30d"),
                    row["not_tested"],
                    row["vault_skipped"],
                    row["valid"],
                    row["invalid"],
                    row["success_rate"],
                    row["score"],
                ]
            )

    _compute_validation_baseline(today, ranking_rows)

    # Análises auxiliares são úteis para canais lineares, mas não pertencem ao
    # pipeline VOD. Esvaziar temporariamente a coleção preserva as integrações
    # existentes sem gerar rankings QoS/live gigantes para filmes e séries.
    validation_results = results
    if not include_auxiliary:
        results = []
        report["auxiliary_analysis"] = False

    # P4-FEAT-019: análise de QoS por stream (latência + histórico) e clustering
    # em tiers. Isolada em iptv_qos para manter validate_playlist focado.
    # ``pipeline_stage`` envolve o validate inteiro numa execução, então há
    # sempre um run ativo aqui; os resumos levam o mesmo ``run_id``.
    active_run = current_pipeline_run()
    assert active_run is not None
    run_id = active_run.run_id
    qos_summary: dict[str, Any] = {}
    try:
        import iptv_qos

        qos_summary = iptv_qos.build_qos_report(
            today=today,
            results=results,
            latency_map=latency_map,
            reports_dir=REPORTS_DIR,
        )
        qos_summary["run_id"] = run_id
        iptv_qos.write_qos_report(qos_summary, today, REPORTS_DIR)
        qos_playlist = iptv_qos.write_qos_playlist(
            qos_summary,
            results,
            CURRENT_DIR / "qos_best.m3u",
            run_id=run_id,
        )
        report["qos_playlist"] = str(qos_playlist)
        feedback(
            f"validate: QoS scored={qos_summary.get('scored', 0)} "
            f"tiers={qos_summary.get('tiers', {})} "
            f"recs={len(qos_summary.get('recommendations', []))}"
        )
    except Exception as exc:  # QoS é best-effort; nunca deve quebrar a validação
        feedback(f"validate: analise de QoS falhou (ignorando): {exc}", level="warn")
    report["qos"] = qos_summary

    # P4-FEAT-018: predição determinística de streams propensos a quebrar.
    # Best-effort como QoS: falha não invalida playlist funcional.
    predictions_summary: dict[str, Any] = {}
    try:
        import iptv_predictive

        predictions_summary = iptv_predictive.build_prediction_report(
            today=today,
            results=results,
            latency_map=latency_map,
            reports_dir=REPORTS_DIR,
            archive_dir=ARCHIVE_DIR,
        )
        predictions_summary["run_id"] = run_id
        iptv_predictive.write_prediction_report(predictions_summary, today, REPORTS_DIR)
        at_risk_playlist = iptv_predictive.write_at_risk_playlist(
            predictions_summary,
            results,
            CURRENT_DIR / "at_risk.m3u",
            run_id=run_id,
        )
        report["at_risk_playlist"] = str(at_risk_playlist)
        feedback(
            f"validate: predictions scored={predictions_summary.get('scored', 0)} "
            f"risk_tiers={predictions_summary.get('risk_tiers', {})} "
            f"at_risk={len(predictions_summary.get('at_risk', []) or [])}"
        )
    except Exception as exc:
        feedback(f"validate: predicao de falha falhou (ignorando): {exc}", level="warn")
    report["predictions"] = predictions_summary

    # P4-FEAT-020: detecção heurística de livestreams e guia dinâmico rolling.
    # Best-effort como QoS: falha não invalida playlist funcional.
    live_guide_summary: dict[str, Any] = {}
    try:
        import iptv_live

        live_guide_summary = iptv_live.build_live_guide_report(
            today=today,
            results=results,
        )
        live_guide_summary["run_id"] = run_id
        iptv_live.write_live_guide_report(live_guide_summary, today, REPORTS_DIR)
        live_playlist = iptv_live.write_live_playlist(
            live_guide_summary,
            results,
            CURRENT_DIR / "live.m3u",
            run_id=run_id,
        )
        report["live_playlist"] = str(live_playlist)
        feedback(
            f"validate: live_guide streams={live_guide_summary.get('live_count', 0)} "
            f"channels={live_guide_summary.get('channels', 0)}"
        )
    except Exception as exc:
        feedback(f"validate: guia live falhou (ignorando): {exc}", level="warn")
    report["live_guide"] = live_guide_summary
    results = validation_results

    report_html = render_validation_report_html(report, report_dir)
    report["report_html"] = str(report_html)
    # D1: ``qos``, ``predictions`` e ``live_guide`` já foram gravados como
    # relatórios próprios neste mesmo diretório. Em disco basta o resumo com o
    # ponteiro; o dicionário devolvido segue completo para o chamador.
    on_disk = dict(report)
    # Os três resumos são sempre dicionários (vazios quando o estágio falha).
    for key in ("qos", "predictions", "live_guide"):
        on_disk[key] = compact_daily_report(on_disk[key], key=key)
    (report_dir / "validation.json").write_text(
        json.dumps(on_disk, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    record_run_stage("validate", report)
    return report


def _vod_title_counts(counts: Mapping[str, object]) -> tuple[int, int] | None:
    # "titles" já existia no ponteiro e conta exclusivamente filmes.
    movies, series = counts.get("titles"), counts.get("distinct_series")
    if type(movies) is int and type(series) is int and min(movies, series) >= 0:
        return movies, series
    return None


def _vod_publish_gate(
    current: Mapping[str, object],
    *,
    run_id: str,
    pointer_path: Path,
    state_path: Path,
    max_drop_pct: float | None = None,
    min_previous: int | None = None,
) -> dict[str, object]:
    """Protege filmes e séries separadamente. O piso continua em URLs."""
    from vod_titles import published_counts

    limit = DEFAULT_VOD_MAX_DROP_PCT if max_drop_pct is None else max_drop_pct
    floor = DEFAULT_VOD_GATE_MIN_PREVIOUS if min_previous is None else min_previous
    raw_total = current.get("total")
    current_total = int(raw_total) if isinstance(raw_total, (int, float)) else 0
    pointer = read_json_file(pointer_path, {})
    counts = pointer.get("counts") if isinstance(pointer, dict) else None
    previous_total = int(counts.get("total") or 0) if isinstance(counts, dict) else 0
    previous = _vod_title_counts(counts) if isinstance(counts, dict) else None
    candidate = _vod_title_counts(current)
    if previous is None and isinstance(pointer, dict) and candidate is not None:
        previous = published_counts(pointer_path, pointer)
    comparisons = {"urls": (previous_total, current_total)}
    if previous and candidate and sum(previous):
        comparisons = {
            "movies": (previous[0], candidate[0]),
            "series": (previous[1], candidate[1]),
        }
    # A maior queda decide. Ganhos em uma categoria não compensam a outra.
    metric = max(
        (key for key, (before, _) in comparisons.items() if before),
        key=lambda key: 1 - comparisons[key][1] / comparisons[key][0],
        default="urls",
    )
    before, after = comparisons.get(metric, (previous_total, current_total))
    url_drop = (previous_total - current_total) * 100
    url_pct = round(url_drop / previous_total, 1) if previous_total else None
    measures = (
        f"{current_total} URLs contra {previous_total}, "
        f"{sum(candidate) if candidate else '?'} títulos contra {sum(previous) if previous else '?'}"
    )
    if previous and candidate:
        measures += f" (filmes {candidate[0]} contra {previous[0]}, séries {candidate[1]} contra {previous[1]})"
    decision: dict[str, object] = {
        "metric": metric,
        "url_drop_pct": url_pct,
        "current_titles": sum(candidate) if candidate else None,
        "previous_titles": sum(previous) if previous else None,
        "current_movies": candidate[0] if candidate else None,
        "previous_movies": previous[0] if previous else None,
        "current_series": candidate[1] if candidate else None,
        "previous_series": previous[1] if previous else None,
        "measures": measures,
        "held": False,
        "reason": "ok",
        "current_total": current_total,
        "previous_total": previous_total,
        "previous_run_id": (
            pointer.get("run_id") if isinstance(pointer, dict) else None
        ),
        "max_drop_pct": limit,
        "drop_pct": None,
    }
    if previous_total < max(floor, 1):
        decision["reason"] = "no_baseline"
        return decision
    drop_pct = round((before - after) * 100 / before, 1)
    decision["drop_pct"] = drop_pct
    if metric != "urls" and url_drop > limit * previous_total:
        decision["warning"] = (
            f"Possível perda de redundância (-{url_pct}% de URLs). {measures}."
        )
    if (before - after) * 100 <= limit * before:
        state_path.unlink(missing_ok=True)
        return decision
    if _env_flag("IPTV_VOD_FORCE_PUBLISH", False):
        decision["reason"] = "forced"
        state_path.unlink(missing_ok=True)
        return decision
    decision["held"] = True
    decision["reason"] = "drop_above_limit"
    atomic_write_json(
        state_path,
        {
            **decision,
            "held_run_id": run_id,
            "held_total": current_total,
            "held_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )
    return decision


def _vod_sample_key(entry: Entry) -> tuple[str, ...] | None:
    """Nunca estender uma prova a outra conta, porta, origem ou tipo de mídia."""
    try:
        u = urlparse(entry.url)
        if u.scheme not in {"https", "http"} or not u.hostname or u.port == 0:
            return None
    except ValueError:
        return None
    parts = u.path.strip("/").split("/")
    account = (
        "/".join(parts[:3])
        if len(parts) >= 4 and parts[0].lower() in {"movie", "series", "live"}
        else ""
    )
    kind = (
        entry.attrs.get("iptv-vod-kind")
        or entry.attrs.get("tvg-type")
        or entry.attrs.get("group-title", "")
    )
    return (
        u.scheme,
        u.netloc,
        account,
        kind,
        entry.attrs.get("iptv-source", entry.source),
        entry_request_context(entry),
        # Há painéis com um único endpoint e o filme indicado por ?id=.
        # Preserve a rota e todos os demais parâmetros, inclusive credenciais.
        u.path if u.query else "",
        "&".join(part for part in u.query.split("&") if not part.startswith("id=")),
        Path(u.path).suffix.lower(),
    )


class _VodKeys:
    """Conjuntos da amostragem isolados por finalidade no banco temporário."""

    def __init__(self, db: sqlite3.Connection, name: str):
        self.db = db
        self.name = name

    def __contains__(self, key: object) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM keys WHERE kind=? AND value=?",
                (self.name, json.dumps(key)),
            ).fetchone()
            is not None
        )

    def add(self, key: object) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO keys VALUES (?,?)", (self.name, json.dumps(key))
        )


def _vod_carry_over(
    published: Iterable[Entry],
    fresh_keys: Container[tuple[str, ...]],
    fresh_urls: Container[int],
    *,
    seen: set[int] | _VodKeys | None = None,
) -> Iterator[Entry]:
    """Títulos publicados cuja origem inteira sumiu do inventário novo.

    Fonte retirada por falhar nos canais, ou fora do ar no dia do merge, levava
    junto os filmes que ainda abrem (289 mil itens de uma fonte só em
    2026-12-23). A origem que está no inventário responde por si: título que
    ela não lista mais não volta. A que faltou passa pelo mesmo teste das
    outras e vale por ``IPTV_VOD_CARRY_DAYS`` desde o primeiro run sem ela.
    """
    if DEFAULT_VOD_CARRY_DAYS <= 0:
        return
    now = datetime.now(timezone.utc).date()
    blocked = load_blocked_hosts("vod")
    if seen is None:
        seen = set()
    for entry in published:
        key = _vod_sample_key(entry)
        address = hash(entry.url)
        if key is None or key in fresh_keys or address in fresh_urls or address in seen:
            continue
        seen.add(address)
        if is_host_blocked(urlsplit(entry.url).hostname or "", blocked):
            continue
        since = entry.attrs.setdefault(VOD_CARRIED_ATTR, now.isoformat())
        try:
            age = (now - date.fromisoformat(since)).days
        except ValueError:
            continue
        if age < DEFAULT_VOD_CARRY_DAYS:
            yield entry


def _films_on_air(published: Path) -> Iterator[Entry]:
    """Filmes que ainda estão na lista de canais, prontos para o inventário VOD.

    Até 2026-12-24 a retenção só olhava o VOD anterior, e 217 títulos que só
    existiam na lista de canais nunca chegavam a ele quando a fonte esvaziava.
    """
    # Sem o rótulo "vod" na origem, que faria todo canal da lista virar filme.
    for entry in iter_playlist_file(published):
        entry.title = _source_title(entry)
        entry.attrs["group-title"] = _raw_group(entry)
        yield from partition_normalized_media([entry])[1]


def _sample_vod(
    source: Path,
    generated: Path,
    timeout: int,
    workers: int,
    max_per_host: int,
    published_playlist: Path | None = None,
) -> dict[str, Any]:
    """Amostra rotativa sem gravar presunções no cache de validação."""
    with _vod_scratch() as db:
        return _sample_inventory(
            db, source, generated, timeout, workers, max_per_host, published_playlist
        )


def _sample_inventory(
    db: sqlite3.Connection,
    source: Path,
    generated: Path,
    timeout: int,
    workers: int,
    max_per_host: int,
    published_playlist: Path | None,
) -> dict[str, Any]:
    rng = random.Random(os.environ.get("STREAMWORKS_RUN_ID") or uuid.uuid4().hex)
    # Uma conta ou query por URL pode criar tantos grupos quanto títulos.
    # O reservatório limita cada grupo, o SQLite limita o conjunto deles.
    db.executescript("""
        CREATE TABLE keys(kind, value, PRIMARY KEY(kind,value)) WITHOUT ROWID;
        CREATE TABLE groups(id INTEGER PRIMARY KEY, name UNIQUE, n DEFAULT 1,
                            size DEFAULT 0, expanded DEFAULT 0, accepted DEFAULT 0);
        CREATE TABLE pool(gid, pos, clean, url, payload,
                          PRIMARY KEY(gid,pos), UNIQUE(gid,clean)) WITHOUT ROWID;
        CREATE TABLE forced(payload);
        CREATE TABLE results(name,url,ok, PRIMARY KEY(name,url)) WITHOUT ROWID;
    """)
    retry = _VodKeys(db, "retry")
    has_retry = False
    for path in (DATA_DIR / "vod-recheck").glob("*.txt"):
        if path.stat().st_mtime >= time.time() - 7 * 86400:
            with path.open() as handle:
                for line in handle:
                    retry.add(line.rstrip("\n"))
                    has_retry = True

    fresh_keys = _VodKeys(db, "fresh")
    fresh_urls = _VodKeys(db, "url")

    def previous() -> Iterator[Entry]:
        if published_playlist is not None and published_playlist.is_file():
            yield from iter_playlist_file(
                published_playlist,
                SourceSpec("vod", str(published_playlist), "vod", "published"),
            )
        if found := _published_playlist():
            yield from _films_on_air(found[0])

    def entries(*, collect: bool = False) -> Iterator[Entry]:
        for entry in iter_playlist_file(
            source, SourceSpec("vod", str(source), "vod", "inventory")
        ):
            if collect and published_playlist is not None:
                if key := _vod_sample_key(entry):
                    fresh_keys.add(key)
                fresh_urls.add(hash(entry.url))
            yield entry
        if published_playlist is not None:
            db.execute("DELETE FROM keys WHERE kind='carry'")
            yield from _vod_carry_over(
                previous(), fresh_keys, fresh_urls, seen=_VodKeys(db, "carry")
            )

    total = 0
    for entry in entries(collect=True):
        total += 1
        key = _vod_sample_key(entry)
        if key is None:
            continue
        if has_retry and hashlib.sha256(entry.url.encode()).hexdigest() in retry:
            db.execute("INSERT INTO forced VALUES (?)", (_pack_entry(entry),))
            continue
        gid, n, size = db.execute(
            """
            INSERT INTO groups(name) VALUES (?) ON CONFLICT(name)
            DO UPDATE SET n=n+1 RETURNING id,n,size
        """,
            (json.dumps(key),),
        ).fetchone()
        pos = size if size < 8 else rng.randrange(n)
        if pos >= 8:
            continue
        clean_url = urlsplit(entry.url)._replace(fragment="").geturl()
        if db.execute(
            "SELECT 1 FROM pool WHERE gid=? AND clean=?", (gid, clean_url)
        ).fetchone():
            continue
        db.execute(
            "INSERT OR REPLACE INTO pool VALUES (?,?,?,?,?)",
            (gid, pos, clean_url, entry.url, _pack_entry(entry)),
        )
        if pos == size:
            db.execute("UPDATE groups SET size=size+1 WHERE id=?", (gid,))

    failures: collections.Counter[str] = collections.Counter()
    skipped = 0
    health: dict[str, collections.Counter[str]] = {
        slugify(spec.name): collections.Counter() for spec in vod_sources.active_specs()
    }

    def probe(items: Iterable[Entry]) -> None:
        # A API HTTP devolve um mapa por URL limpa. Nunca colidir contextos.
        batch: dict[str, tuple[Entry, str | None]] = {}

        def flush() -> None:
            nonlocal skipped
            if not batch:
                return
            answers, _ = run_http_validation_batch(
                urls=[
                    (url, auth, entry_playback_headers(e))
                    for url, (e, auth) in batch.items()
                ],
                timeout_seconds=timeout,
                user_agent=USER_AGENT,
                max_connections=max(1, workers),
                max_per_host=max_per_host,
                retries=1,
            )
            for url, (item, _) in batch.items():
                group = _vod_sample_key(item)
                assert group is not None
                outcome = answers.get(url)
                db.execute(
                    "INSERT OR REPLACE INTO results VALUES (?,?,?)",
                    (json.dumps(group), item.url, bool(outcome and outcome.ok)),
                )
                if outcome is None or outcome.failure == FailureKind.SKIPPED_HOST:
                    skipped += 1
                    if item.source in health:
                        health[item.source]["not_tested"] += 1
                else:
                    if item.source in health:
                        health[item.source]["fresh_tested"] += 1
                        health[item.source]["fresh_valid"] += int(outcome.ok)
                    if not outcome.ok:
                        failures[outcome.failure.value] += 1
            batch.clear()

        for item in items:
            clean, auth = extract_auth(item.url)
            if clean in batch or len(batch) >= 2000:
                flush()
            batch[clean] = (item, auth)
        flush()

    def samples(query: str) -> Iterator[Entry]:
        for (payload,) in db.execute(query):
            yield Entry(**json.loads(payload))

    groups = db.execute("SELECT count(*) FROM groups").fetchone()[0]
    feedback(f"vod: amostragem de {total} entradas em {groups} grupos")
    probe(
        itertools.chain(
            samples("SELECT payload FROM forced ORDER BY rowid"),
            samples("SELECT payload FROM pool WHERE pos<2 ORDER BY gid,pos"),
        )
    )
    # Rechecagens individuais nunca contam para as duas provas do grupo.
    successes = """SELECT count(*) FROM pool p JOIN results r
                   ON r.name=groups.name AND r.url=p.url
                   WHERE p.gid=groups.id AND r.ok=1"""
    db.execute(f"UPDATE groups SET expanded=(size>2 AND ({successes})<2)")
    probe(
        samples("""SELECT payload FROM pool JOIN groups ON gid=id
                     WHERE expanded AND pos>=2 ORDER BY gid,pos""")
    )
    db.execute(f"UPDATE groups SET accepted=(({successes})>=2)")
    accepted, expanded = db.execute(
        "SELECT total(accepted),total(expanded) FROM groups"
    ).fetchone()
    assumed = 0
    published = 0
    carried = 0

    def selected() -> Iterator[Entry]:
        nonlocal assumed, published, carried
        for item in entries():
            group = _vod_sample_key(item)
            if group is None:
                continue
            name = json.dumps(group)
            row = db.execute(
                "SELECT ok FROM results WHERE name=? AND url=?", (name, item.url)
            ).fetchone()
            ok = bool(row[0]) if row else None
            if ok is False or (
                ok is None
                and not db.execute(
                    "SELECT 1 FROM groups WHERE name=? AND accepted", (name,)
                ).fetchone()
            ):
                continue
            assumed += int(ok is None)
            if ok is None and item.source in health:
                health[item.source]["assumed"] += 1
            published += 1
            carried += int(VOD_CARRIED_ATTR in item.attrs)
            item.attrs["iptv-validation"] = "sampled" if ok is None else "verified"
            item.catalog_extinf = ""
            item.title_rendered = True
            yield item

    write_playlist(generated, selected(), "VOD", "Verificação por amostra")
    valid, tests = db.execute(
        "SELECT coalesce(sum(ok),0),count(*) FROM results"
    ).fetchone()
    tested = tests - skipped
    rate = round(100 * valid / max(1, tested), 2)
    today = today_str()
    _atomic_copy_file(generated, VALIDATED_DIR / today / "functional.m3u")
    return dict(
        today=today,
        tested_total=tested,
        total_checked=total,
        valid=valid,
        invalid=tested - valid,
        not_tested=total - tested,
        fresh_tested=tested,
        fresh_valid=valid,
        cache_hits=0,
        cached_valid=0,
        fresh_success_rate=rate,
        tested_success_rate=rate,
        published=published,
        domain_sampling=True,
        skipped_probes=skipped,
        failure_counts=dict(failures),
        sample_groups=groups,
        accepted_groups=int(accepted),
        expanded_groups=int(expanded),
        assumed_available=assumed,
        individual_rechecks=db.execute("SELECT count(*) FROM forced").fetchone()[0],
        carried_over=carried,
        **(
            {
                "source_ranking": [
                    dict(source=name, **counts) for name, counts in health.items()
                ]
            }
            if health
            else {}
        ),
    )


def validate_vod_playlist(
    input_file: Path | None = None,
    timeout: int = 12,
    workers: int = 64,
    limit: int = 0,
    progress_every: int = 1_000,
    use_cache: bool = True,
    *,
    active_probe: bool = False,
) -> dict[str, object]:
    """Valida o catálogo VOD sem bloquear nem sobrescrever canais lineares.

    Reutiliza a implementação madura de validação em um workspace isolado.
    VOD usa HTTP range como verificação padrão; ``active_probe`` habilita o
    FFmpeg quando uma auditoria mais cara for desejada. O cache SQLite continua
    compartilhado, portanto execuções posteriores aproveitam todo o trabalho.
    """
    global CURRENT_DIR, PROFILE_CURRENT_DIR, REPORTS_DIR, VALIDATED_DIR
    global FUNCTIONAL_GRACE_PATH, PERFORMANCE_HISTORY_PATH, DEFAULT_ACTIVE_PROBE
    global DEFAULT_HTTP_MAX_CONNECTIONS, DEFAULT_HTTP_PREFLIGHT_MAX_CONNECTIONS
    global DEFAULT_HTTP_MAX_PER_HOST, DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS
    global VALIDATION_CACHE_PATH, DEFAULT_CACHE_POLICY

    source = (input_file or (CURRENT_DIR / "vod-normalized.m3u")).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"playlist VOD não encontrada: {source}")

    live_current = CURRENT_DIR
    vod_reports_root = DATA_DIR / "vod-reports"
    vod_validated_root = DATA_DIR / "vod-validated"
    work_root = DATA_DIR / "vod-work" / uuid.uuid4().hex
    work_current = work_root / "current"
    work_current.mkdir(parents=True, exist_ok=True)
    target = live_current / "vod.m3u"
    max_per_host = max(1, int(os.environ.get("IPTV_VOD_HTTP_MAX_PER_HOST", "24")))

    previous = (
        CURRENT_DIR,
        PROFILE_CURRENT_DIR,
        REPORTS_DIR,
        VALIDATED_DIR,
        FUNCTIONAL_GRACE_PATH,
        PERFORMANCE_HISTORY_PATH,
        DEFAULT_ACTIVE_PROBE,
        DEFAULT_HTTP_MAX_CONNECTIONS,
        DEFAULT_HTTP_PREFLIGHT_MAX_CONNECTIONS,
        DEFAULT_HTTP_MAX_PER_HOST,
        DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS,
        VALIDATION_CACHE_PATH,
        DEFAULT_CACHE_POLICY,
    )
    try:
        CURRENT_DIR = work_current
        PROFILE_CURRENT_DIR = work_current / "profiles"
        REPORTS_DIR = vod_reports_root
        VALIDATED_DIR = vod_validated_root
        FUNCTIONAL_GRACE_PATH = DATA_DIR / "vod_grace.json"
        PERFORMANCE_HISTORY_PATH = DATA_DIR / "vod_performance_history.json"
        DEFAULT_ACTIVE_PROBE = active_probe
        DEFAULT_HTTP_MAX_CONNECTIONS = max(workers, 1)
        DEFAULT_HTTP_PREFLIGHT_MAX_CONNECTIONS = max(workers, 1)
        DEFAULT_HTTP_MAX_PER_HOST = max_per_host
        # Falhas VOD não podem colocar um host compartilhado em quarentena no
        # pipeline de canais lineares.
        DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS = False
        # Cache próprio: a full linear troca o validation_cache.db pelo cache
        # privado dela no fim do run, e o VOD de 2026-09-24 começou com
        # cache_hits=0 de 288 mil. Arquivo de filme não muda de veredito em
        # dias, então o válido dura VOD_CACHE_TTL_VALID; tokens seguem curtos.
        VALIDATION_CACHE_PATH = VOD_VALIDATION_CACHE_PATH
        DEFAULT_CACHE_POLICY = replace(
            DEFAULT_CACHE_POLICY,
            valid_http=DEFAULT_VOD_CACHE_TTL_VALID,
            valid_hls=DEFAULT_VOD_CACHE_TTL_VALID,
        )

        generated = work_current / "functional.m3u"
        sampled = (
            use_cache
            and not limit
            and not active_probe
            and _env_flag(
                "IPTV_VOD_DOMAIN_SAMPLE",
                os.environ.get("STREAMWORKS_RUN_KIND") == "vod",
            )
        )
        if sampled:
            report = _sample_vod(
                source, generated, timeout, workers, max_per_host, target
            )
        else:
            report = validate_playlist(
                source,
                timeout=timeout,
                workers=workers,
                limit=limit,
                progress_every=progress_every,
                use_cache=use_cache,
                include_auxiliary=False,
            )
        if not generated.is_file():
            raise RuntimeError("validação VOD não gerou functional.m3u intermediário")
        if not limit and load_specs(CONFIG_DIR / vod_sources.VOD):
            vod_sources.record_health(report)

        # Catálogo e playlist formam uma geração VOD independente. O ponteiro
        # só muda depois que ambos estão completos; o daily linear nunca lê ou
        # publica esses artefatos.
        vod_run = PipelineRun.create((source,))
        requested_run_id = os.environ.get("STREAMWORKS_RUN_ID", "").strip()
        if requested_run_id:
            vod_run = PipelineRun(
                run_id=requested_run_id,
                started_at=vod_run.started_at,
                config_hash=vod_run.config_hash,
            )
        publish_dir = work_root / "publish"
        publish_dir.mkdir(parents=True, exist_ok=True)
        publish_playlist = publish_dir / "vod.m3u"
        publish_database = publish_dir / "vod.db"
        _atomic_copy_file(generated, publish_playlist)
        database = build_vod_database(
            iter_playlist_file(
                generated,
                SourceSpec("vod-validated", str(generated), "vod", "validated"),
            ),
            publish_database,
            source_playlist=str(source),
            run_id=vod_run.run_id,
            restore_title=title_restorer(VOD_METADATA_CACHE),
            metadata_cache=VOD_METADATA_CACHE,
        )
        pointer_path = live_current.parent / "vod-current.json"
        publish_gate = _vod_publish_gate(
            database,
            run_id=vod_run.run_id,
            pointer_path=pointer_path,
            state_path=VOD_PUBLISH_GATE_PATH,
        )
        vod_snapshot: dict[str, object] | None = None
        if warning := publish_gate.get("warning"):
            feedback(f"vod: {warning}", level="warn")
        if publish_gate["held"]:
            label = {"movies": "filmes", "series": "séries", "urls": "URLs"}[
                str(publish_gate["metric"])
            ]
            feedback(
                "vod: publicação RETIDA — "
                f"{publish_gate['measures']}. Queda de {publish_gate['drop_pct']}% "
                f"em {label} (limite {publish_gate['max_drop_pct']}%). O snapshot anterior "
                "continua no ar até recuperação ou liberação manual.",
                level="warn",
            )
        else:
            vod_snapshot = publish_snapshot(
                vod_run,
                source_dir=publish_dir,
                snapshots_dir=live_current.parent / "vod-snapshots",
                pointer_path=pointer_path,
                report_path=vod_reports_root / "published.json",
                artifacts=("vod.m3u", "vod.db"),
                metadata={
                    "contract": "streamworks_vod_snapshot_v1",
                    "database_schema": database["schema_version"],
                    "counts": {
                        "movies": database["movies"],
                        "series": database["series"],
                        "recordings": database["recordings"],
                        "episodes": database["episodes"],
                        "total": database["total"],
                        "titles": database["titles"],
                        "distinct_series": database["distinct_series"],
                        "distinct_titles": publish_gate["current_titles"],
                    },
                },
            )
            _atomic_copy_file(publish_playlist, target)
            _atomic_copy_file(publish_database, live_current / "vod.db")
            # Capas e ficha técnica do TMDB entram num cache fora do snapshot;
            # falha de rede ou cota nunca derruba a geração VOD já publicada.
            try:
                enrich_from_env(
                    publish_database,
                    VOD_METADATA_CACHE,
                    state_path=VOD_ENRICH_STATE,
                    log=feedback,
                )
            except Exception as exc:  # noqa: BLE001
                feedback(
                    f"vod-enrich ignorado: {type(exc).__name__}: {exc}", level="warn"
                )

        today = str(report.get("today") or today_str())
        archive_target = ARCHIVE_DIR / today / "vod.m3u"
        _atomic_copy_file(publish_playlist, archive_target)
        _atomic_copy_file(publish_database, vod_validated_root / today / "vod.db")
        dated_functional = vod_validated_root / today / "functional.m3u"
        if dated_functional.is_file():
            _atomic_copy_file(dated_functional, vod_validated_root / today / "vod.m3u")
            dated_functional.unlink()

        report.update(
            {
                "validation_kind": "vod",
                "input": str(source),
                "output": str(target),
                "archive_output": str(archive_target),
                "active_probe": active_probe,
                "http_max_per_host": max_per_host,
                "database": database,
                "snapshot": vod_snapshot,
                "publish_gate": publish_gate,
            }
        )
        report_path = vod_reports_root / today / "validation.json"
        ensure_parent(report_path)
        try:
            on_disk = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            on_disk = {}
        if sampled or on_disk.get("domain_sampling"):
            on_disk = dict(report)
        on_disk.update(
            {
                key: report[key]
                for key in (
                    "validation_kind",
                    "input",
                    "output",
                    "archive_output",
                    "active_probe",
                    "http_max_per_host",
                    "database",
                    "snapshot",
                    "publish_gate",
                )
            }
        )
        report_path.write_text(
            json.dumps(on_disk, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return report
    finally:
        (
            CURRENT_DIR,
            PROFILE_CURRENT_DIR,
            REPORTS_DIR,
            VALIDATED_DIR,
            FUNCTIONAL_GRACE_PATH,
            PERFORMANCE_HISTORY_PATH,
            DEFAULT_ACTIVE_PROBE,
            DEFAULT_HTTP_MAX_CONNECTIONS,
            DEFAULT_HTTP_PREFLIGHT_MAX_CONNECTIONS,
            DEFAULT_HTTP_MAX_PER_HOST,
            DEFAULT_AUTO_QUARANTINE_TRANSIENT_HOSTS,
            VALIDATION_CACHE_PATH,
            DEFAULT_CACHE_POLICY,
        ) = previous
        shutil.rmtree(work_root, ignore_errors=True)


def render_validation_report_html(report: dict, report_dir: Path) -> Path:
    """Gera relatório HTML visual de validação em report_dir/report.html."""
    today = report.get("today", today_str())
    total = max(0, int(report.get("total_checked", 0) or 0))
    tested = max(0, int(report.get("tested_total", total) or 0))
    not_tested = max(0, int(report.get("not_tested", total - tested) or 0))
    valid = report.get("valid", 0)
    invalid = report.get("invalid", 0)
    cache_hits = int(report.get("cache_hits", 0) or 0)
    fresh_tested = int(report.get("fresh_tested", max(0, tested - cache_hits)) or 0)
    fresh_valid = int(report.get("fresh_valid", max(0, valid - cache_hits)) or 0)
    cached_valid = int(report.get("cached_valid", 0) or 0)
    cache_revalidation = report.get("cache_revalidation")
    if not isinstance(cache_revalidation, dict):
        cache_revalidation = {}
    cache_adaptation = report.get("cache_adaptation")
    if not isinstance(cache_adaptation, dict):
        cache_adaptation = {}
    revalidated = int(cache_revalidation.get("tested", 0) or 0)
    revalidated_valid = int(cache_revalidation.get("valid", 0) or 0)
    cache_confirmed_rate = (
        round(revalidated_valid / revalidated * 100, 1) if revalidated else 0.0
    )
    stale_cache_invalidations = int(
        cache_adaptation.get("stale_cache_invalidations", 0) or 0
    )
    success_pct = round((valid / tested) * 100, 1) if tested else 0.0
    fresh_success_pct = float(
        report.get(
            "fresh_success_rate",
            round((fresh_valid / fresh_tested) * 100, 1) if fresh_tested else 0.0,
        )
        or 0.0
    )
    color_pct = (
        "#34d399"
        if success_pct >= 70
        else ("#fbbf24" if success_pct >= 40 else "#fb7185")
    )
    ranking = report.get("source_ranking", [])
    top_failures = report.get("top_failures", [])
    invalid_samples = report.get("invalid_samples", [])
    raw_success_rate = report.get("raw_success_rate")

    raw_rate_card = ""
    if not_tested:
        raw_pct = (
            float(raw_success_rate)
            if raw_success_rate is not None
            else round(valid / max(1, total) * 100, 1)
        )
        raw_color = (
            "#34d399" if raw_pct >= 70 else ("#fbbf24" if raw_pct >= 40 else "#fb7185")
        )
        raw_rate_card = (
            f'<div class="card"><div class="val" style="color:{raw_color}">{raw_pct}%</div>'
            '<div class="lbl">taxa sobre o pool inteiro</div></div>'
        )

    def esc(s: str) -> str:
        return html.escape(str(s))

    # ── tabela de fontes ──────────────────────────────────────────────────────
    ranking_rows_html = ""
    for row in ranking:
        rate = row.get("success_rate", 0)
        bar_color = (
            "#34d399" if rate >= 70 else ("#fbbf24" if rate >= 40 else "#fb7185")
        )
        bar = (
            f'<div style="background:{bar_color};width:{rate:.0f}%;height:6px;'
            f'border-radius:3px;min-width:2px"></div>'
        )
        ranking_rows_html += (
            f"<tr>"
            f"<td>{esc(row.get('source', ''))}</td>"
            f"<td class='num'>{row.get('total', 0)}</td>"
            f"<td class='num'>{row.get('fresh_tested', row.get('tested', row.get('total', 0)))}</td>"
            f"<td class='num'>{row.get('fresh_valid', row.get('valid', 0))}</td>"
            f"<td class='num'>{row.get('cached_valid', 0)}</td>"
            f"<td class='num'>{row.get('host_diversity', 0)}</td>"
            f"<td class='num'>{row.get('not_tested', 0)}</td>"
            f"<td class='num' style='color:#34d399'>{row.get('net_contribution', row.get('valid', 0))}</td>"
            f"<td class='num' style='color:#fb7185'>{row.get('invalid', 0)}</td>"
            f"<td class='num' style='color:{bar_color}'><b>{rate:.1f}%</b>{bar}</td>"
            f"</tr>\n"
        )

    # ── tabela de falhas ──────────────────────────────────────────────────────
    failures_html = ""
    for item in top_failures[:10]:
        count = item.get("count", 0)
        pct_f = round((count / max(1, invalid)) * 100, 1)
        bar = (
            f'<div style="background:#fb7185;width:{min(100, pct_f):.0f}%;height:6px;'
            f'border-radius:3px;min-width:2px"></div>'
        )
        failures_html += (
            f"<tr>"
            f"<td><code>{esc(item.get('detail', ''))}</code></td>"
            f"<td class='num'>{count}</td>"
            f"<td class='num'>{pct_f}%{bar}</td>"
            f"</tr>\n"
        )

    # ── amostras de URLs inválidas ────────────────────────────────────────────
    samples_html = "".join(
        f"<li><code>{esc(u)}</code></li>\n" for u in invalid_samples[:30]
    )

    qos = report.get("qos") if isinstance(report.get("qos"), dict) else {}
    qos_html = ""
    if qos:
        tiers = qos.get("tiers", {}) if isinstance(qos.get("tiers"), dict) else {}
        latency_stats = (
            qos.get("latency_stats", {})
            if isinstance(qos.get("latency_stats"), dict)
            else {}
        )
        qos_html = f"""
<h2>QoS por stream</h2>
<div class="cards">
  <div class="card"><div class="val">{int(qos.get("scored", 0) or 0):,}</div><div class="lbl">streams pontuados</div></div>
  <div class="card"><div class="val" style="color:#34d399">{int(tiers.get("excellent", 0) or 0):,}</div><div class="lbl">excellent</div></div>
  <div class="card"><div class="val" style="color:#a78bfa">{int(tiers.get("good", 0) or 0):,}</div><div class="lbl">good</div></div>
  <div class="card"><div class="val" style="color:#fbbf24">{int(tiers.get("marginal", 0) or 0):,}</div><div class="lbl">marginal</div></div>
  <div class="card"><div class="val" style="color:#22d3ee">{latency_stats.get("p50", "n/a")} ms</div><div class="lbl">latência p50</div></div>
  <div class="card"><div class="val" style="color:#fb7185">{latency_stats.get("p90", "n/a")} ms</div><div class="lbl">latência p90</div></div>
</div>
<p class="sub">Playlist recomendada: <code>{esc(report.get("qos_playlist", ""))}</code> · recomendações={len(qos.get("recommendations", []) or [])}</p>
"""

    predictions = (
        report.get("predictions") if isinstance(report.get("predictions"), dict) else {}
    )
    prediction_html = ""
    if predictions:
        risk_tiers = (
            predictions.get("risk_tiers", {})
            if isinstance(predictions.get("risk_tiers"), dict)
            else {}
        )
        prediction_html = f"""
<h2>Predição de falha</h2>
<div class="cards">
  <div class="card"><div class="val">{int(predictions.get("scored", 0) or 0):,}</div><div class="lbl">streams avaliados</div></div>
  <div class="card"><div class="val" style="color:#fb7185">{int(risk_tiers.get("high", 0) or 0):,}</div><div class="lbl">alto risco</div></div>
  <div class="card"><div class="val" style="color:#fbbf24">{int(risk_tiers.get("medium", 0) or 0):,}</div><div class="lbl">risco médio</div></div>
  <div class="card"><div class="val" style="color:#34d399">{int(risk_tiers.get("low", 0) or 0):,}</div><div class="lbl">baixo risco</div></div>
  <div class="card"><div class="val" style="color:#22d3ee">{len(predictions.get("at_risk", []) or []):,}</div><div class="lbl">em observação</div></div>
</div>
<p class="sub">Playlist de observação: <code>{esc(report.get("at_risk_playlist", ""))}</code></p>
"""

    revalidation_note = ""
    if cache_revalidation.get("enabled"):
        revalidation_note = (
            f" · amostra cache: {int(cache_revalidation.get('tested', 0) or 0):,}/"
            f"{int(cache_revalidation.get('selected', 0) or 0):,} testada"
        )

    page = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Relatório de Validação — {esc(today)}</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Segoe UI',system-ui,sans-serif;background:radial-gradient(900px 420px at 10% -10%,rgba(124,58,237,.22),transparent 60%),radial-gradient(760px 360px at 100% 0%,rgba(52,211,153,.1),transparent 55%),#07070d;color:#f4f2ff;padding:24px;font-size:14px}}
h1{{color:#c4b5fd;font-size:1.5rem;margin-bottom:4px;text-shadow:0 0 24px rgba(124,58,237,.38)}}
h2{{color:#a78bfa;font-size:1rem;margin:24px 0 8px;text-transform:uppercase;letter-spacing:.05em}}
.sub{{color:#928bb2;font-size:.85rem;margin-bottom:20px}}
.cards{{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:24px}}
.card{{background:rgba(13,13,26,.82);border:1px solid rgba(167,139,250,.18);border-radius:8px;padding:16px 20px;min-width:120px;box-shadow:0 16px 44px rgba(0,0,0,.35);backdrop-filter:blur(18px)}}
.card .val{{font-size:2rem;font-weight:700;line-height:1}}
.card .lbl{{color:#928bb2;font-size:.8rem;margin-top:4px}}
table{{width:100%;border-collapse:collapse;background:rgba(13,13,26,.82);border:1px solid rgba(255,255,255,.1);border-radius:8px;overflow:hidden;margin-bottom:24px;backdrop-filter:blur(18px)}}
th{{background:rgba(124,58,237,.12);color:#c9c3e8;font-size:.78rem;text-transform:uppercase;letter-spacing:.04em;padding:8px 12px;text-align:left;border-bottom:1px solid rgba(167,139,250,.18)}}
td{{padding:7px 12px;border-bottom:1px solid rgba(255,255,255,.08);vertical-align:middle}}
tr:last-child td{{border-bottom:none}}
tr:hover td{{background:rgba(167,139,250,.08)}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}
code{{background:rgba(255,255,255,.055);border:1px solid rgba(167,139,250,.18);border-radius:4px;padding:1px 5px;font-size:.82rem;color:#22d3ee;word-break:break-all}}
ul{{list-style:none;padding:0}}
li{{padding:3px 0;border-bottom:1px solid rgba(255,255,255,.08)}}
li:last-child{{border-bottom:none}}
.footer{{color:#6f6988;font-size:.78rem;margin-top:32px;text-align:center}}
</style>
</head>
<body>
<h1>Relatório de Validação</h1>
<p class="sub">{esc(today)} · {esc(report.get("input", ""))} · timeout={report.get("timeout", 0)}s · workers={report.get("workers", 0)}</p>

<div class="cards">
  <div class="card"><div class="val">{total:,}</div><div class="lbl">pool</div></div>
  <div class="card"><div class="val">{fresh_tested:,}</div><div class="lbl">testados agora</div></div>
  <div class="card"><div class="val" style="color:#8b949e">{cache_hits:,}</div><div class="lbl">resultados do cache</div></div>
  <div class="card"><div class="val" style="color:#8b949e">{not_tested:,}</div><div class="lbl">não testados</div></div>
  <div class="card"><div class="val" style="color:#34d399">{fresh_valid:,}</div><div class="lbl">válidos testados agora</div></div>
  <div class="card"><div class="val" style="color:#a78bfa">{cached_valid:,}</div><div class="lbl">válidos do cache</div></div>
  <div class="card"><div class="val" style="color:#22d3ee">{cache_confirmed_rate}%</div><div class="lbl">cache confirmado na amostra</div></div>
  <div class="card"><div class="val" style="color:#fb7185">{stale_cache_invalidations:,}</div><div class="lbl">TTL de cache reduzido</div></div>
  <div class="card"><div class="val" style="color:#34d399">{valid:,}</div><div class="lbl">válidos totais (fresco + cache)</div></div>
  <div class="card"><div class="val" style="color:#fb7185">{invalid:,}</div><div class="lbl">inválidos testados</div></div>
  <div class="card"><div class="val" style="color:{color_pct}">{fresh_success_pct}%</div><div class="lbl">taxa de sucesso em testes atuais</div></div>
  <div class="card"><div class="val" style="color:{color_pct}">{success_pct}%</div><div class="lbl">taxa incluindo cache</div></div>
  {raw_rate_card}
</div>
<p class="sub">Cobertura fresca: {fresh_tested:,} testados agora; cache não é teste atual{esc(revalidation_note)}.</p>

<h2>Ranking por fonte ({len(ranking)} fontes)</h2>
<table>
<thead><tr><th>Fonte</th><th class="num">Pool único</th><th class="num">Testados agora</th><th class="num">Válidos agora</th><th class="num">Cache válido</th><th class="num">Hosts</th><th class="num">Não testados</th><th class="num">Contribuição líquida</th><th class="num">Inválidos</th><th class="num">Taxa testada</th></tr></thead>
<tbody>{ranking_rows_html}</tbody>
</table>

{qos_html}
{prediction_html}

<h2>Principais causas de falha</h2>
{"<table><thead><tr><th>Detalhe</th><th class='num'>Ocorrências</th><th class='num'>% do inválido</th></tr></thead><tbody>" + failures_html + "</tbody></table>" if failures_html else "<p style='color:#6f6988'>Nenhuma falha registrada.</p>"}

<h2>Amostras de URLs inválidas ({len(invalid_samples)} total)</h2>
{"<ul>" + samples_html + "</ul>" if samples_html else "<p style='color:#6f6988'>Nenhuma URL inválida.</p>"}

<p class="footer">Gerado em {esc(now_iso())} · Streamworks</p>
</body>
</html>"""

    out = report_dir / "report.html"
    out.write_text(page, encoding="utf-8")
    return out


def _load_validation(date: str) -> dict:
    data = read_report_json(REPORTS_DIR, date, "validation.json")
    if not isinstance(data, dict):
        path = REPORTS_DIR / date / "validation.json"
        raise FileNotFoundError(f"validation.json nao encontrado para {date}: {path}")
    return data


def compare_validations(date_a: str, date_b: str) -> dict:
    """Compara dois relatórios de validação e retorna diff estruturado."""
    a = _load_validation(date_a)
    b = _load_validation(date_b)

    def pct(r: dict) -> float:
        tested = max(1, r.get("tested_total", r.get("total_checked", 1)))
        return round((r.get("valid", 0) / tested) * 100, 2)

    rate_a, rate_b = pct(a), pct(b)
    delta_pct = round(rate_b - rate_a, 2)
    delta_valid = b.get("valid", 0) - a.get("valid", 0)
    delta_invalid = b.get("invalid", 0) - a.get("invalid", 0)
    delta_total = b.get("total_checked", 0) - a.get("total_checked", 0)

    # Por fonte: intersecção e novidades
    sources_a = {r["source"]: r for r in a.get("source_ranking", [])}
    sources_b = {r["source"]: r for r in b.get("source_ranking", [])}
    all_sources = sorted(sources_a.keys() | sources_b.keys())

    source_diff: list[dict] = []
    for src in all_sources:
        ra = sources_a.get(src)
        rb = sources_b.get(src)
        if ra and rb:
            d_rate = round(rb["success_rate"] - ra["success_rate"], 2)
            source_diff.append(
                {
                    "source": src,
                    "rate_a": ra["success_rate"],
                    "rate_b": rb["success_rate"],
                    "delta_rate": d_rate,
                    "total_a": ra["total"],
                    "total_b": rb["total"],
                    "status": (
                        "improved"
                        if d_rate > 5
                        else ("regressed" if d_rate < -5 else "stable")
                    ),
                }
            )
        elif rb:
            source_diff.append(
                {
                    "source": src,
                    "rate_a": None,
                    "rate_b": rb["success_rate"],
                    "delta_rate": None,
                    "status": "new",
                }
            )
        else:
            assert ra is not None
            source_diff.append(
                {
                    "source": src,
                    "rate_a": ra["success_rate"],
                    "rate_b": None,
                    "delta_rate": None,
                    "status": "removed",
                }
            )

    source_diff.sort(
        key=lambda r: (
            (
                0
                if r["status"] == "regressed"
                else (1 if r["status"] == "improved" else 2)
            ),
            -(abs(r["delta_rate"] or 0)),
            r["source"],
        )
    )

    trend = "melhora" if delta_pct > 2 else ("queda" if delta_pct < -2 else "estavel")
    result = {
        "date_a": date_a,
        "date_b": date_b,
        "trend": trend,
        "rate_a": rate_a,
        "rate_b": rate_b,
        "delta_pct": delta_pct,
        "delta_valid": delta_valid,
        "delta_invalid": delta_invalid,
        "delta_total": delta_total,
        "total_a": a.get("total_checked", 0),
        "total_b": b.get("total_checked", 0),
        "source_diff": source_diff,
        "regressions": [r for r in source_diff if r["status"] == "regressed"],
        "improvements": [r for r in source_diff if r["status"] == "improved"],
    }

    # Salva o resultado lado a lado do relatório mais recente
    later = max(date_a, date_b)
    out_dir = REPORTS_DIR / later
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / f"compare_{date_a}_vs_{date_b}.json"
    out_json.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    feedback(
        f"compare: {date_a} vs {date_b} trend={trend} "
        f"delta={delta_pct:+.1f}pp valid_a={a.get('valid', 0)} valid_b={b.get('valid', 0)}"
    )
    return result


def resolve_profile_input(profile: dict[str, Any]) -> Path:
    """Escolhe a melhor playlist de entrada para o perfil: functional → normalized → master."""
    functional = CURRENT_DIR / "functional.m3u"
    normalized = CURRENT_DIR / "normalized.m3u"
    if (
        profile.get("prefer_validated")
        and functional.exists()
        and functional.stat().st_size > 200
    ):
        return functional
    if normalized.exists():
        return normalized
    return CURRENT_DIR / "master.m3u"


@pipeline_stage
def build_profiles() -> dict:
    """Gera recortes temáticos de `functional.m3u` conforme `config/profiles.json`."""
    today = report_date_str()
    profiles = load_profiles()
    PROFILE_CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    out_dir = ARCHIVE_DIR / today / "profiles"
    out_dir.mkdir(parents=True, exist_ok=True)
    # O workspace diário parte de uma cópia do snapshot anterior. Remova os
    # artefatos gerados para que perfis excluídos da configuração não sejam
    # republicados silenciosamente nem incluídos no manifesto de hashes.
    for directory in (PROFILE_CURRENT_DIR, out_dir):
        for stale_profile in directory.glob("*.m3u"):
            stale_profile.unlink()

    manifest: list[dict[str, Any]] = []
    # Classificação por URL, compartilhada entre perfis: a mesma entrada
    # aparece em vários recortes e classificar custa regex sobre o título.
    categories: dict[str, Category] = {}
    aliases_path = MERGED_DIR / today / SOURCE_ALIASES_NAME
    aliases_cache: dict[Path, dict[str, set[str]]] = {}
    # Parse único por arquivo de entrada (AUD-24): os 41 perfis leem quase
    # sempre o mesmo `functional.m3u`, e reparsear para cada um era 75% do
    # tempo da etapa. As entradas são compartilhadas; quem entra no perfil
    # vira cópia antes de qualquer mutação, para um perfil não vazar
    # `group-title`, `tvg-country` ou `extra` para o próximo.
    parsed_cache: dict[Path, tuple[list[Entry], list[bool]]] = {}
    for profile in profiles:
        slug = slugify(str(profile["slug"]))
        input_file = resolve_profile_input(profile)
        if not input_file.exists():
            manifest.append(
                {
                    "slug": slug,
                    "title": profile.get("title", slug),
                    "status": "missing-input",
                    "input": str(input_file),
                    "entries": 0,
                }
            )
            continue

        if input_file not in parsed_cache:
            parsed = parse_playlist_file(
                input_file,
                SourceSpec(input_file.stem, str(input_file), "profile", "", "profile"),
            )
            # Sem `iptv-notes`, a nota da entrada é o slug do perfil, como
            # no parse por perfil; o filtro `exclude` lê essa nota.
            parsed_cache[input_file] = (
                parsed,
                [not entry.attrs.get("iptv-notes") for entry in parsed],
            )
        entries, notes_from_profile = parsed_cache[input_file]
        for entry, from_profile in zip(entries, notes_from_profile):
            if from_profile:
                entry.source_notes = slug
        input_entries = len(entries)
        aliases: dict[str, set[str]] = {}
        if profile.get("sources") and aliases_path.exists():
            if input_file not in aliases_cache:
                aliases_cache[input_file] = load_source_aliases(
                    aliases_path, {entry.url for entry in entries}
                )
            aliases = aliases_cache[input_file]
        matched = []
        via_alias = 0
        classified = isinstance(profile.get("classified"), Mapping)
        group_by = str(profile.get("group_by", "") or "")
        for entry in entries:
            category: Category | None = None
            if classified or group_by == "country":
                category = categories.get(entry.url)
                if category is None:
                    category = categories[entry.url] = profile_category(entry)
            if not profile_accepts(entry, profile, aliases, category):
                continue
            entry = replace(entry, attrs=dict(entry.attrs))
            if category is not None and category.country != "unknown":
                # Players externos agrupam e filtram por país com este
                # atributo; o M3U grande não o grava para poupar bytes.
                entry.attrs.setdefault("tvg-country", category.country.upper())
            if group_by == "country" and category is not None:
                entry.attrs["group-title"] = canonical_group_label("", category.country)
            if profile.get("sources") and entry.source.lower() not in {
                str(item).lower() for item in profile.get("sources", [])
            }:
                via_alias += 1
            entry.extra = [
                item
                for item in entry.extra
                if item.startswith("#EXTVLCOPT") or item.startswith("#KODIPROP")
            ]
            matched.append(entry)
        matched_before_limit = len(matched)
        max_entries = int(profile.get("max_entries", 0) or 0)
        if max_entries > 0:
            matched = matched[:max_entries]

        title = str(profile.get("title", slug))
        description = str(
            profile.get("description", "Playlist personalizada gerada pelo workspace")
        )
        current_path = PROFILE_CURRENT_DIR / f"{slug}.m3u"
        archive_path = out_dir / f"{slug}.m3u"
        configured_epg_groups = profile.get("epg_groups")
        epg_groups = (
            [str(group) for group in configured_epg_groups]
            if isinstance(configured_epg_groups, list)
            else None
        )
        write_playlist(
            current_path,
            matched,
            title,
            description,
            rich_titles=True,
            epg_groups=epg_groups,
        )
        write_playlist(
            archive_path,
            matched,
            title,
            description,
            rich_titles=True,
            extra_comments=[f"PROFILE: {slug}", f"INPUT: {input_file}"],
            epg_groups=epg_groups,
        )
        # E4: contrato explícito por perfil. ``min_entries`` (padrão 1) define
        # o mínimo esperado; ``optional`` aceita vazio legítimo. Só quebra de
        # contrato vira aviso nos gates de qualidade.
        min_entries = max(0, int(profile.get("min_entries", 1) or 0))
        optional = bool(profile.get("optional", False))
        contract_ok = optional or len(matched) >= min_entries
        if not matched:
            reason: str | None = "no-matching-entries"
        elif not contract_ok:
            reason = "below-min-entries"
        else:
            reason = None
        manifest.append(
            {
                "slug": slug,
                "title": title,
                "description": description,
                "input": str(input_file),
                "input_entries": input_entries,
                "matched_before_limit": matched_before_limit,
                "matched_via_alias": via_alias,
                "entries": len(matched),
                "min_entries": min_entries,
                "optional": optional,
                "contract_ok": contract_ok,
                "status": "empty" if not matched else "completed",
                "reason": reason,
                "output": str(current_path),
            }
        )

    report = {
        "today": today,
        "profiles": manifest,
        "output_dir": str(PROFILE_CURRENT_DIR),
        "count": len(manifest),
    }
    attach_run_metadata(report)
    (REPORTS_DIR / today).mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / today / "profiles.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    record_run_stage("profiles", report)
    return report


def _percentage_delta(current: float, baseline: float) -> float | None:
    if baseline == 0:
        return None
    return round((current - baseline) / baseline * 100, 2)


def _median_metric(rows: list[dict[str, Any]], key: str) -> float:
    values = [float(row.get(key, 0) or 0) for row in rows]
    values = [value for value in values if value >= 0]
    return round(float(statistics.median(values)), 2) if values else 0.0


def _source_failure_kind(row: dict[str, Any]) -> str:
    """Classifica falhas de aquisição sem expor URL ou detalhes sensíveis."""
    detail = str(row.get("detail", "")).casefold()
    status = str(row.get("status", "")).casefold()
    text = f"{status} {detail}"
    if "mirror" in text and ("expir" in text or "cache" in text):
        return "mirror_expired"
    if "dns" in text or "resolve" in text or "name or service" in text:
        return "dns"
    if "timeout" in text or "timed out" in text:
        return "timeout"
    if "http=4" in text or "http_4" in text or " 4xx" in text:
        return "http_4xx"
    if "http=5" in text or "http_5" in text or " 5xx" in text:
        return "http_5xx"
    return "other"


def _emptied_sources(rows: list[dict[str, Any]], today: str) -> list[dict[str, Any]]:
    """AUD-56: fontes grandes vazias hoje, contra o fetch do dia anterior."""
    days = sorted(
        path.parent.name
        for path in REPORTS_DIR.glob("????-??-??/fetch.json")
        if path.parent.name < today
    )
    if not rows or not days:
        return []
    previous = read_json_file(REPORTS_DIR / days[-1] / "fetch.json", [])
    return iptv_fetch_health.emptied(
        rows,
        previous if isinstance(previous, list) else [],
        load_fetch_failures(),
        today,
        DEFAULT_MIRROR_MAX_AGE_DAYS,
    )


def _source_health_summary(
    *,
    fetch_rows: list[dict[str, Any]],
    ranking: list[dict[str, Any]],
    previous_ranking: list[dict[str, Any]],
) -> dict[str, Any]:
    """Resume cobertura, contribuição e regressões por fonte.

    Fontes pequenas continuam visíveis, mas regressões só são classificadas
    com volume mínimo. Isso preserva a malha ampla sem deixar listas de um ou
    dois streams dominarem os alertas operacionais.
    """
    configured = load_specs(CONFIG_DIR / "sources.txt")
    discovered = load_discovered_specs()
    fetch_ok = [row for row in fetch_rows if str(row.get("status", "")) == "ok"]
    fetch_recovered = [
        row for row in fetch_rows if str(row.get("status", "")) == "recovered"
    ]
    fetch_backoff_skipped = [
        row
        for row in fetch_rows
        if bool(row.get("backoff_skipped")) or str(row.get("status", "")) == "backoff"
    ]
    # ``recovered`` e ``backoff`` são estados operacionais relevantes, mas não
    # falhas reais de aquisição. Misturá-los aqui inflava alertas mesmo quando a
    # fonte continuava contribuindo via mirror/cache.
    fetch_failed = [
        row
        for row in fetch_rows
        if str(row.get("status", "")) not in {"ok", "recovered", "backoff"}
        and not bool(row.get("backoff_skipped"))
    ]
    dead_fetch = iptv_fetch_health.dead(load_fetch_failures())
    fetch_usable = [
        row for row in fetch_rows if str(row.get("status", "")) in {"ok", "recovered"}
    ]
    current_rows = [row for row in ranking if isinstance(row, dict)]
    previous_by_source = {
        str(row.get("source", "")): row
        for row in previous_ranking
        if isinstance(row, dict) and row.get("source")
    }
    total_valid = sum(_coerce_int(row.get("valid")) for row in current_rows)
    total_fresh_valid = sum(
        _coerce_int(row.get("fresh_valid", row.get("valid"))) for row in current_rows
    )
    comparisons: list[dict[str, Any]] = []
    for row in current_rows:
        source = str(row.get("source", ""))
        total = _coerce_int(row.get("total"))
        tested = _coerce_int(row.get("tested", total))
        not_tested = _coerce_int(row.get("not_tested", max(0, total - tested)))
        valid = _coerce_int(row.get("valid"))
        fresh_tested = _coerce_int(row.get("fresh_tested", tested))
        fresh_valid = _coerce_int(row.get("fresh_valid", valid))
        cached_valid = _coerce_int(row.get("cached_valid"))
        host_diversity = _coerce_int(row.get("host_diversity"))
        net_contribution = float(row.get("net_contribution", fresh_valid) or 0)
        rate = float(row.get("success_rate", 0) or 0)
        previous = previous_by_source.get(source, {})
        previous_total = _coerce_int(previous.get("total"))
        previous_tested = _coerce_int(previous.get("tested", previous_total))
        previous_valid = _coerce_int(previous.get("valid"))
        previous_rate = float(previous.get("success_rate", 0) or 0)
        comparisons.append(
            {
                "source": source,
                "total": total,
                "tested": tested,
                "not_tested": not_tested,
                "valid": valid,
                "success_rate": round(rate, 2),
                "fresh_tested": fresh_tested,
                "fresh_valid": fresh_valid,
                "cached_valid": cached_valid,
                "host_diversity": host_diversity,
                "net_contribution": round(net_contribution, 2),
                "fresh_contribution_pct": (
                    round(fresh_valid / total_fresh_valid * 100, 2)
                    if total_fresh_valid
                    else 0.0
                ),
                "contribution_pct": (
                    round(valid / total_valid * 100, 2) if total_valid else 0.0
                ),
                "previous_total": previous_total,
                "previous_tested": previous_tested,
                "previous_valid": previous_valid,
                "valid_delta": valid - previous_valid,
                "valid_delta_pct": _percentage_delta(valid, previous_valid),
                "rate_delta_pp": (
                    round(rate - previous_rate, 2) if previous_tested else None
                ),
            }
        )

    comparable = [
        row
        for row in comparisons
        if row["previous_tested"] >= 10 and row["tested"] >= 10
    ]
    regressions = sorted(
        [
            row
            for row in comparable
            if row["valid_delta"] < 0 or float(row["rate_delta_pp"] or 0) <= -10
        ],
        key=lambda row: (row["valid_delta"], float(row["rate_delta_pp"] or 0)),
    )[:20]
    gains = sorted(
        [row for row in comparable if row["valid_delta"] > 0],
        key=lambda row: row["valid_delta"],
        reverse=True,
    )[:10]
    low_yield = sorted(
        [
            row
            for row in comparisons
            if row["tested"] >= 20 and row["success_rate"] < 10
        ],
        key=lambda row: (row["success_rate"], -row["tested"]),
    )[:20]
    contributors = sorted(
        comparisons,
        key=lambda row: (
            float(row["net_contribution"]),
            _coerce_int(row["fresh_valid"]),
            _coerce_int(row["host_diversity"]),
        ),
        reverse=True,
    )[:20]
    failure_reasons: dict[str, int] = {}
    for row in fetch_failed:
        kind = _source_failure_kind(row)
        failure_reasons[kind] = failure_reasons.get(kind, 0) + 1

    return {
        "configured_active": len(configured),
        "discovered": len(discovered),
        "fetch_total": len(fetch_rows),
        "fetch_ok": len(fetch_ok),
        "fetch_usable": len(fetch_usable),
        "fetch_recovered": len(fetch_recovered),
        "fetch_backoff_skipped": len(fetch_backoff_skipped),
        "fetch_failed": len(fetch_failed),
        # AUD-51: falhas que não voltam sozinhas (404, 410, 451, arquivo
        # vazio) há dias seguidos; o source-health propõe arquivar.
        "fetch_failed_permanent": sum(
            1 for row in fetch_failed if str(row.get("name", "")) in dead_fetch
        ),
        "failure_reasons": dict(sorted(failure_reasons.items())),
        "fetch_success_pct": (
            round(len(fetch_usable) / len(fetch_rows) * 100, 2) if fetch_rows else 0.0
        ),
        "sources_with_normalized_entries": len(current_rows),
        "zero_valid": sum(
            1 for row in comparisons if row["tested"] >= 10 and row["valid"] == 0
        ),
        "low_yield": low_yield,
        "regressions": regressions,
        "gains": gains,
        "top_contributors": contributors,
        "top_source_concentration_pct": (
            contributors[0]["contribution_pct"] if contributors else 0.0
        ),
    }


def _performance_summary(
    *,
    today: str,
    metrics: dict[str, Any],
    history: list[dict[str, Any]],
    source_health: dict[str, Any],
    current_run_id: str = "",
    window: int = 7,
    comparison_scope: str = "",
    current_config_runs: int | None = None,
    min_config_runs: int = 3,
) -> dict[str, Any]:
    """Cria baseline robusto e classifica a qualidade da publicação atual.

    ``comparison_scope`` é o escopo escolhido por ``_select_comparison_history``
    e ``current_config_runs`` conta os runs com o mesmo ``config_hash`` do run
    atual, **incluindo o próprio run** (``None`` quando o hash é desconhecido).
    É o número mostrado ao operador: o 2º daily da configuração nova diz
    "2/3 runs".
    """
    current_valid = float(metrics.get("validated_entries", 0) or 0)
    current_checked = float(metrics.get("checked_entries", 0) or 0)
    # A taxa mede saúde por stream *testado*. Dividir pelo pool inteiro joga os
    # pulados pelo circuit-breaker no denominador: em 2026-08 eles oscilaram
    # entre 1326 e 2193 por run e sozinhos derrubaram a taxa de 52,4% para
    # 49,1%, abrindo alerta de degradação enquanto a taxa por stream testado
    # ficava estável entre 53,4% e 54,9%. ``checked_entries`` continua sendo o
    # pool, que alimenta o baseline de volume; só o denominador da taxa muda.
    current_not_tested = float(metrics.get("validation_not_tested", 0) or 0)
    current_tested = max(0.0, current_checked - current_not_tested)
    current_rate = (
        round(current_valid / current_tested * 100, 2) if current_tested else 0.0
    )
    prior = [
        row
        for row in history
        if (
            str(row.get("run_id", "")) != current_run_id
            if current_run_id
            else str(row.get("date", "")) != today
        )
        and float(row.get("total", 0) or 0) > 0
    ][-max(1, window) :]
    previous = prior[-1] if prior else {}
    baseline: dict[str, Any] = {
        "runs": len(prior),
        "window": window,
        "valid_median": _median_metric(prior, "valid"),
        "checked_median": _median_metric(prior, "total"),
        "success_rate_median": _median_metric(prior, "success_rate"),
    }
    has_baseline = bool(prior)
    valid_delta_pct = (
        _percentage_delta(current_valid, baseline["valid_median"])
        if has_baseline
        else None
    )
    checked_delta_pct = (
        _percentage_delta(current_checked, baseline["checked_median"])
        if has_baseline
        else None
    )
    rate_delta_pp = (
        round(current_rate - baseline["success_rate_median"], 2)
        if has_baseline
        else None
    )
    previous_valid = float(previous.get("valid", 0) or 0)
    previous_rate = float(previous.get("success_rate", 0) or 0)

    valid_warn = float(os.environ.get("IPTV_HEALTH_VALID_WARN_PCT", "8"))
    valid_critical = float(os.environ.get("IPTV_HEALTH_VALID_CRITICAL_PCT", "15"))
    rate_warn = float(os.environ.get("IPTV_HEALTH_RATE_WARN_PP", "5"))
    rate_critical = float(os.environ.get("IPTV_HEALTH_RATE_CRITICAL_PP", "10"))
    alerts: list[dict[str, Any]] = []

    def add_alert(level: str, code: str, message: str) -> None:
        alerts.append({"level": level, "code": code, "message": message})

    def dec(value: float) -> str:
        # As mensagens aparecem no Hub e no Telegram, em pt-BR: vírgula decimal
        # (formatador único de AUD-47).
        return fmt_decimal(value)

    def signed_dec(value: float) -> str:
        return fmt_decimal(value, signed=True)

    # Piso absoluto: detector de colapso do validador, não meta de catálogo. O
    # piso anterior (45%) disparava critical em 12/12 runs de 2026-09-03/08
    # (série 21-40%, mediana ~29%): fadiga de alarme que enterrava regressões
    # reais. Regressões normais já são cobertas pelos gates relativos à mediana
    # (±pp); aqui só colapso (<20%) é critical.
    success_floor = float(os.environ.get("IPTV_HEALTH_SUCCESS_MIN_PCT", "20"))
    if current_tested and current_rate < success_floor:
        add_alert(
            "critical",
            "below_success_slo",
            f"taxa de sucesso {dec(current_rate)}% abaixo do SLO {dec(success_floor)}%",
        )

    # AUD-44: quando a configuração de fontes muda de propósito (AUD-41 deixou
    # só fontes brasileiras em 2026-12-11), a configuração nova ainda não tem
    # ``min_config_runs`` e a comparação cai para ``compatible_kind``, que mede
    # o run contra dailies com outro conjunto de fontes. Os dois dailies de
    # 2026-12-11 saíram como "degradação crítica" com válidos -59% e taxa
    # +13,7 pp. Se o pool mudou junto com os válidos e a taxa não piorou além
    # do aviso, a queda é efeito da mudança, não degradação: vira contexto
    # (``info``) e a baseline fica "em formação". Taxa pior ou pool estável
    # continuam alarmando, como no egress do Mullvad de 2026-10, em que a taxa
    # caiu de 47% para 37% com a mesma comparação.
    #
    # O ``config_hash`` também muda quando a quarentena ou o revive reescrevem
    # ``sources.txt`` sozinhos: em 51 de 99 dailies a configuração atual tinha
    # até 3 runs no escopo ``compatible_kind``. Sem outra trava, a regra
    # esconderia a queda de uma fonte ou host grande com taxa estável. Por isso
    # o número de fontes (``sources_total``, o ``fetch_total`` gravado em cada
    # ponto do histórico) precisa mudar de verdade: foi de 1.751 para 175 em
    # 2026-12-11, e as trocas automáticas variaram até ~2%. Sem o campo no run
    # atual ou no histórico a regra não dispara.
    pool_shift = float(os.environ.get("IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT", "30"))
    sources_shift = float(os.environ.get("IPTV_HEALTH_CONFIG_SOURCES_SHIFT_PCT", "10"))
    current_sources = _coerce_int(source_health.get("fetch_total"))
    prior_sources = [row for row in prior if _coerce_int(row.get("sources_total")) > 0]
    sources_median = (
        _median_metric(prior_sources, "sources_total") if prior_sources else 0.0
    )
    sources_delta_pct = (
        _percentage_delta(current_sources, sources_median)
        if current_sources > 0 and sources_median > 0
        else None
    )
    config_changed = False
    if (
        comparison_scope == "compatible_kind"
        and current_config_runs is not None
        # Inclui o run atual: "<= min" equivale a "anteriores < min", a mesma
        # condição em que ``_select_comparison_history`` ainda não aceita o
        # escopo ``compatible_config``.
        and current_config_runs <= min_config_runs
        and len(prior) >= 2
        and valid_delta_pct is not None
        and checked_delta_pct is not None
        and rate_delta_pp is not None
        and sources_delta_pct is not None
    ):
        same_direction = (checked_delta_pct > 0) == (valid_delta_pct > 0)
        config_changed = (
            abs(checked_delta_pct) >= pool_shift
            and valid_delta_pct != 0
            and same_direction
            and rate_delta_pp > -rate_warn
            and abs(sources_delta_pct) >= sources_shift
        )
        if config_changed:
            add_alert(
                "info",
                "config_changed",
                "configuração de fontes mudou: "
                f"fontes {fmt_int(sources_median)} → {fmt_int(current_sources)}, "
                f"pool {signed_dec(checked_delta_pct)}% e "
                f"válidos {signed_dec(valid_delta_pct)}% vs mediana; baseline nova "
                f"em formação ({current_config_runs}/{min_config_runs} runs)",
            )

    if len(prior) >= 2 and valid_delta_pct is not None and not config_changed:
        if valid_delta_pct <= -valid_critical:
            add_alert(
                "critical",
                "functional_drop",
                f"streams funcionais {dec(abs(valid_delta_pct))}% abaixo da mediana",
            )
        elif valid_delta_pct <= -valid_warn:
            add_alert(
                "warning",
                "functional_drop",
                f"streams funcionais {dec(abs(valid_delta_pct))}% abaixo da mediana",
            )
    if len(prior) >= 2 and valid_delta_pct is not None:
        if rate_delta_pp is not None and rate_delta_pp <= -rate_critical:
            add_alert(
                "critical",
                "success_rate_drop",
                f"taxa de sucesso {dec(abs(rate_delta_pp))}pp abaixo da mediana",
            )
        elif rate_delta_pp is not None and rate_delta_pp <= -rate_warn:
            add_alert(
                "warning",
                "success_rate_drop",
                f"taxa de sucesso {dec(abs(rate_delta_pp))}pp abaixo da mediana",
            )

    fetch_total = _coerce_int(source_health.get("fetch_total"))
    # AUD-51: fonte com erro permanente há dias é causa conhecida, já proposta
    # para arquivo; contar de novo deixava todo daily "degradado" por ela.
    fetch_dead = _coerce_int(source_health.get("fetch_failed_permanent"))
    fetch_failed = max(0, _coerce_int(source_health.get("fetch_failed")) - fetch_dead)
    if fetch_dead:
        add_alert(
            "info",
            "source_fetch_dead",
            f"{fmt_int(fetch_dead)} fontes com fetch morto há "
            f"{fmt_int(iptv_fetch_health.MIN_DAYS)} dias ou mais; o source-health "
            "propõe arquivar",
        )
    if emptied := source_health.get("emptied_sources"):
        share = sum(float(item.get("share_pct") or 0) for item in emptied)
        add_alert(
            "critical" if share >= iptv_fetch_health.CRITICAL_SHARE_PCT else "warning",
            "source_emptied",
            iptv_fetch_health.emptied_message(emptied),
        )
    fetch_fail_pct = fetch_failed / fetch_total * 100 if fetch_total else 0.0
    if fetch_failed >= 3 and fetch_fail_pct >= 10:
        add_alert(
            "critical",
            "source_fetch_failures",
            f"{fmt_int(fetch_failed)}/{fmt_int(fetch_total)} fontes falharam no fetch",
        )
    elif fetch_fail_pct >= 3:
        # Só a proporção conta: com ~1,8 mil fontes (a maioria descoberta
        # automaticamente) sempre há mais de 3 falhas, e o aviso por número
        # absoluto deixava o catálogo "degradado" todos os dias.
        add_alert(
            "warning",
            "source_fetch_failures",
            f"{fmt_int(fetch_failed)}/{fmt_int(fetch_total)} fontes falharam no fetch",
        )

    # Alertas ``info`` são contexto: não mudam status nem descontam score.
    actionable = [alert for alert in alerts if alert["level"] != "info"]
    status = "healthy"
    if any(alert["level"] == "critical" for alert in actionable):
        status = "critical"
    elif actionable:
        status = "degraded"
    elif len(prior) < 2 or config_changed:
        status = "warming_up"
    if comparison_scope:
        baseline["scope"] = comparison_scope
    if config_changed:
        baseline["reason"] = "config_changed"
    baseline["current_config_runs"] = current_config_runs
    # Quantos runs a configuração precisa para virar escopo próprio; a
    # mensagem do daily, o watchdog e o Hub mostram "n/<min> runs".
    baseline["config_min_runs"] = min_config_runs
    if sources_median:
        baseline["sources_median"] = sources_median

    logo_total = float(metrics.get("normalized_entries", 0) or 0)
    logo_accessible = float(metrics.get("logos_accessible", 0) or 0)
    return {
        "status": status,
        "quality_score": max(
            0,
            100
            - sum(25 if alert["level"] == "critical" else 10 for alert in actionable),
        ),
        "alerts": alerts,
        "baseline": baseline,
        "current": {
            "valid": int(current_valid),
            "checked": int(current_checked),
            "tested": int(current_tested),
            "not_tested": int(current_not_tested),
            "success_rate": current_rate,
        },
        "vs_baseline": {
            "valid_delta": (
                int(current_valid - baseline["valid_median"]) if has_baseline else None
            ),
            "valid_delta_pct": valid_delta_pct,
            "checked_delta_pct": checked_delta_pct,
            "success_rate_delta_pp": rate_delta_pp,
        },
        "vs_previous": {
            "date": previous.get("date"),
            "valid_delta": int(current_valid - previous_valid) if previous else None,
            "valid_delta_pct": _percentage_delta(current_valid, previous_valid),
            "success_rate_delta_pp": (
                round(current_rate - previous_rate, 2) if previous else None
            ),
        },
        "logos": {
            "accessible": int(logo_accessible),
            "total": int(logo_total),
            "coverage_pct": (
                round(logo_accessible / logo_total * 100, 2) if logo_total else 0.0
            ),
        },
    }


def _load_performance_history() -> list[dict[str, Any]]:
    payload = read_json_file(PERFORMANCE_HISTORY_PATH, {})
    rows = payload.get("runs", []) if isinstance(payload, dict) else []
    return [row for row in rows if isinstance(row, dict)]


def _load_run_connection(run_id: str) -> dict[str, Any] | None:
    """Contexto de conexão (VPN/egress/DNS/proxy) registrado pelo runner.

    O runner grava o snapshot em ``data/run-state/run-<run_id>.json`` no início
    do run; aqui apenas refletimos no histórico de performance para permitir
    benchmarks por egress (ex.: mesma coorte com Mullvad ligado/desligado).
    """
    if not run_id:
        return None
    safe = "".join(ch for ch in run_id if ch.isalnum() or ch in {"-", "_"})
    if not safe or safe != run_id:
        return None
    state = read_json_file(DATA_DIR / "run-state" / f"run-{safe}.json", {})
    if not isinstance(state, dict):
        return None
    connection = state.get("connection")
    return connection if isinstance(connection, dict) and connection else None


def _load_slow_lane_hosts() -> set[str]:
    """Hosts cronicamente lentos nas últimas N execuções full.

    Fonte: ``host_probe_ranking`` dos ``validation.json`` mais recentes cujo
    ``run_kind`` seja ``full``. Critério por run (todos precisam qualificar):
    falhas ≥ ``IPTV_SLOW_LANE_MIN_FAILS``, custo médio por falha ≥
    ``IPTV_SLOW_LANE_MIN_AVG_SECONDS`` e taxa de sucesso <
    ``IPTV_SLOW_LANE_MAX_SUCCESS_PCT``. Com menos de N fulls no histórico, a
    lane fica desligada — preferimos subestimar do que adiá-la injustamente.
    """
    if not DEFAULT_SLOW_LANE:
        return set()
    qualifying: set[str] | None = None
    used = 0
    for ranking in _recent_full_host_rankings(DEFAULT_SLOW_LANE_RUNS):
        used += 1
        ok_hosts: set[str] = set()
        for row in ranking:
            if "fresh_tested" in row or "fresh_valid" in row:
                tested = int(row.get("fresh_tested") or 0)
                valid = int(row.get("fresh_valid") or 0)
            else:
                # Compatibilidade com relatórios anteriores ao contrato de
                # métricas frescas.
                tested = int(row.get("total") or 0)
                valid = int(row.get("valid") or 0)
            fails = max(0, tested - valid)
            if fails < DEFAULT_SLOW_LANE_MIN_FAILS:
                continue
            wasted = float(row.get("wasted_probe_seconds") or 0)
            if wasted / fails < DEFAULT_SLOW_LANE_MIN_AVG_SECONDS:
                continue
            if (
                float(row.get("fresh_success_rate") or 0)
                >= DEFAULT_SLOW_LANE_MAX_SUCCESS_PCT
            ):
                continue
            host = str(row.get("host") or "").casefold()
            if host:
                ok_hosts.add(host)
        qualifying = ok_hosts if qualifying is None else qualifying & ok_hosts
        if not qualifying:
            break
    if used < DEFAULT_SLOW_LANE_RUNS or not qualifying:
        return set()
    return qualifying


def _recent_full_host_rankings(limit: int) -> Iterator[list[dict[str, Any]]]:
    """``host_probe_ranking`` dos ``limit`` fulls mais recentes, do mais novo."""
    if not REPORTS_DIR.is_dir():
        return
    used = 0
    for directory in sorted(
        (p for p in REPORTS_DIR.iterdir() if p.is_dir()),
        key=lambda p: p.name,
        reverse=True,
    ):
        path = directory / "validation.json"
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not re.search(r'"run_kind"\s*:\s*"full"', raw):
            continue
        try:
            report = json.loads(raw)
        except json.JSONDecodeError:
            continue
        rows = report.get("host_probe_ranking") if isinstance(report, dict) else None
        yield [row for row in rows or [] if isinstance(row, dict)]
        used += 1
        if used >= limit:
            return


def _load_slow_start_hosts() -> set[str]:
    """Hosts válidos cujo primeiro frame costuma passar do timeout do 1º passe.

    Decide pelo full mais recente em que o host teve amostra suficiente, olhando
    até ``IPTV_SLOW_LANE_RUNS`` fulls. A latência dos válidos é derivada do
    ranking já publicado (``fresh_probe_seconds`` − ``wasted_probe_seconds``).
    Só faz sentido com a 2ª passagem ligada: sem ela o 1º passe já usa o
    timeout cheio e não há o que antecipar.
    """
    if not (DEFAULT_SLOW_START_LANE and DEFAULT_ACTIVE_DEFERRED_RETRIES):
        return set()
    decided: dict[str, bool] = {}
    for ranking in _recent_full_host_rankings(DEFAULT_SLOW_LANE_RUNS):
        for row in ranking:
            host = str(row.get("host") or "").casefold()
            valid = int(row.get("fresh_valid") or 0)
            if not host or host in decided or valid < DEFAULT_SLOW_START_MIN_VALID:
                continue
            valid_seconds = float(row.get("fresh_probe_seconds") or 0) - float(
                row.get("wasted_probe_seconds") or 0
            )
            decided[host] = valid_seconds / valid >= DEFAULT_SLOW_START_MIN_AVG_SECONDS
    return {host for host, slow in decided.items() if slow}


def _record_performance_run(
    row: dict[str, Any], keep: int = 180
) -> list[dict[str, Any]]:
    """Persiste um ponto por run_id; chamadas repetidas apenas atualizam o ponto."""
    history = _load_performance_history()
    run_id = str(row.get("run_id", ""))
    if run_id:
        existing = next(
            (item for item in history if str(item.get("run_id", "")) == run_id),
            {},
        )
        if existing.get("generated_at"):
            row["generated_at"] = existing["generated_at"]
        if existing.get("stage_durations_seconds"):
            row["stage_durations_seconds"] = existing["stage_durations_seconds"]
        history = [item for item in history if str(item.get("run_id", "")) != run_id]
    history.append(row)
    history = history[-max(1, keep) :]
    atomic_write_json(
        PERFORMANCE_HISTORY_PATH,
        {"schema": "streamworks-performance-history/v2", "runs": history},
    )
    return history


def _record_stage_durations(
    run_id: str, durations: dict[str, float]
) -> list[dict[str, Any]]:
    history = _load_performance_history()
    for row in history:
        if str(row.get("run_id", "")) == run_id:
            row["stage_durations_seconds"] = dict(durations)
            break
    atomic_write_json(
        PERFORMANCE_HISTORY_PATH,
        {"schema": "streamworks-performance-history/v2", "runs": history},
    )
    return history


def _select_comparison_history(
    history: list[dict[str, Any]],
    cohort: Mapping[str, str],
    *,
    exclude_run_id: str = "",
    min_runs: int = 3,
) -> tuple[list[dict[str, Any]], str]:
    """Escolhe o baseline mais estrito disponível sem depender do slot.

    ``slot`` e ``image_digest`` identificam implantação/agenda, não a carga de
    trabalho. Se a coorte exata ainda está fria, preservamos preset, config e
    egress antes de relaxar apenas o egress. Nunca misturamos tipos de run.

    Cada escopo precisa de ``min_runs`` execuções antes de ser aceito: em
    2026-10 o egress do Mullvad mudava a cada conexão e a quarentena automática
    reescrevia ``sources.txt`` (novo ``config_hash``), então o escopo estrito
    tinha 0 ou 1 run e o catálogo ficava em "baseline em formação" enquanto a
    taxa caía de 47% para 37% sem alerta. O último escopo (tipo + preset)
    sobrevive a essas trocas; sem nenhum com ``min_runs``, vale o mais estrito
    não vazio.
    """
    eligible = [
        row
        for row in history
        if not exclude_run_id or str(row.get("run_id", "")) != exclude_run_id
    ]
    scopes = (
        ("exact", ("cohort_key",)),
        ("compatible_egress", ("run_kind", "preset", "config_hash", "egress_id")),
        ("compatible_config", ("run_kind", "preset", "config_hash")),
        ("compatible_kind", ("run_kind", "preset")),
    )
    fallback: tuple[list[dict[str, Any]], str] = ([], "unavailable")
    for scope, dimensions in scopes:
        if any(
            not cohort.get(key) or cohort.get(key) == "unknown" for key in dimensions
        ):
            continue
        rows = [
            row
            for row in eligible
            if all(str(row.get(key, "")) == cohort[key] for key in dimensions)
        ]
        if len(rows) >= max(1, min_runs):
            return rows, scope
        if rows and not fallback[0]:
            fallback = (rows, scope)
    return fallback


def _current_config_runs(
    history: list[dict[str, Any]],
    cohort: Mapping[str, str],
    *,
    exclude_run_id: str = "",
) -> int | None:
    """Conta os runs da configuração do run atual, incluindo o próprio run.

    Usa as dimensões do escopo ``compatible_config`` (tipo, preset e
    ``config_hash``). Os anteriores são a contagem que
    ``_select_comparison_history`` compara com ``min_runs``; somamos o run atual
    porque o operador lê "2/3 runs" no 2º daily da configuração nova, não
    "1/3". ``None`` quando alguma dimensão é desconhecida, porque aí não há
    como afirmar que a configuração mudou.
    """
    dimensions = ("run_kind", "preset", "config_hash")
    if any(not cohort.get(key) or cohort.get(key) == "unknown" for key in dimensions):
        return None
    previous = sum(
        1
        for row in history
        if (not exclude_run_id or str(row.get("run_id", "")) != exclude_run_id)
        and all(str(row.get(key, "")) == cohort[key] for key in dimensions)
    )
    return previous + 1


def build_stats(report_date: str | None = None) -> dict:
    """Agrega métricas dos relatórios da data do run para o dashboard.

    ``report_date`` impede que um daily iniciado antes da meia-noite publique
    métricas vazias ao terminar no dia seguinte.
    """
    today = report_date or report_date_str()
    fetch_path = REPORTS_DIR / today / "fetch.json"
    merge_path = REPORTS_DIR / today / "merge.json"
    normalize_path = REPORTS_DIR / today / "normalize.json"
    validation_path = REPORTS_DIR / today / "validation.json"
    profiles_path = REPORTS_DIR / today / "profiles.json"
    qos_path = REPORTS_DIR / today / "qos.json"
    predictions_path = REPORTS_DIR / today / "predictions.json"
    live_guide_path = REPORTS_DIR / today / "live_guide.json"
    logo_report_path = REPORTS_DIR / today / "logo_report.json"

    stats = {
        "today": today,
        "fetch": read_json_file(fetch_path, []),
        "merge": read_json_file(merge_path, {}),
        "normalize": read_json_file(normalize_path, {}),
        "validation": read_json_file(validation_path, {}),
        "profiles": read_json_file(profiles_path, {}),
        "qos": read_json_file(qos_path, {}),
        "predictions": read_json_file(predictions_path, {}),
        "live_guide": read_json_file(live_guide_path, {}),
        "logos": read_json_file(logo_report_path, {}),
    }
    for stage_name in ("validation", "normalize", "merge", "profiles"):
        stage = stats.get(stage_name)
        if isinstance(stage, dict) and stage.get("run_id"):
            stats["run_id"] = stage["run_id"]
            break
    qos_tiers = stats["qos"].get("tiers", {}) if isinstance(stats["qos"], dict) else {}
    qos_recommendations = (
        stats["qos"].get("recommendations", [])
        if isinstance(stats["qos"], dict)
        else []
    )
    live_guide = stats["live_guide"] if isinstance(stats["live_guide"], dict) else {}
    logos = stats["logos"] if isinstance(stats["logos"], dict) else {}
    predictions = stats["predictions"] if isinstance(stats["predictions"], dict) else {}
    prediction_tiers = (
        predictions.get("risk_tiers", {})
        if isinstance(predictions.get("risk_tiers"), dict)
        else {}
    )
    prediction_at_risk = (
        predictions.get("at_risk", [])
        if isinstance(predictions.get("at_risk"), list)
        else []
    )
    live_slots = live_guide.get("slots", []) if isinstance(live_guide, dict) else []
    live_programs_now = 0
    if live_slots:
        first_slot = live_slots[0] if isinstance(live_slots[0], dict) else {}
        live_programs_now = len(first_slot.get("programs", []) or [])
    stats["metrics"] = {
        "sources_total": len(load_all_fetch_specs()),
        "raw_files": (
            len(list((RAW_DIR / today).rglob("*.m3u")))
            if (RAW_DIR / today).exists()
            else 0
        ),
        "merged_entries": stats["merge"].get("entries", 0),
        "normalized_entries": stats["normalize"].get("entries_out", 0),
        "validated_entries": stats["validation"].get("valid", 0),
        "fresh_tested_entries": _coerce_int(stats["validation"].get("fresh_tested")),
        "fresh_valid_entries": _coerce_int(stats["validation"].get("fresh_valid")),
        "fresh_success_rate": _coerce_float(
            stats["validation"].get("fresh_success_rate")
        ),
        "cached_valid_entries": _coerce_int(stats["validation"].get("cached_valid")),
        "published_entries": stats["validation"].get(
            "published", stats["validation"].get("valid", 0)
        ),
        "hysteresis_held": (stats["validation"].get("hysteresis") or {}).get("held", 0),
        "checked_entries": stats["validation"].get("total_checked", 0),
        "profiles_total": len(stats["profiles"].get("profiles", [])),
        "qos_recommendations": len(qos_recommendations),
        "qos_excellent": int(qos_tiers.get("excellent", 0) or 0),
        "predicted_high_risk": int(prediction_tiers.get("high", 0) or 0),
        "predicted_at_risk": len(prediction_at_risk),
        "live_streams": int(live_guide.get("live_count", 0) or 0),
        "live_channels": int(live_guide.get("channels", 0) or 0),
        "live_programs_now": live_programs_now,
        "logos_declared": int(logos.get("with_declared_logo", 0) or 0),
        "logos_accessible": int(logos.get("streams_with_accessible_logo", 0) or 0),
        "logo_candidates_accessible": int(
            (logos.get("candidate_statuses", {}) or {}).get("accessible", 0) or 0
        ),
        "blocked_host_entries_dropped": _coerce_int(
            stats["normalize"].get("dropped_blocked_host")
        ),
        "validation_cache_hits": _coerce_int(stats["validation"].get("cache_hits")),
        "validation_not_tested": _coerce_int(stats["validation"].get("not_tested")),
        "validation_circuit_skipped": _coerce_int(
            stats["validation"].get("circuit_skipped")
        ),
    }
    checked_entries = _coerce_int(stats["validation"].get("total_checked"))
    cache_hits = _coerce_int(stats["validation"].get("cache_hits"))
    stats["metrics"]["validation_cache_hit_pct"] = (
        round(cache_hits / checked_entries * 100, 2) if checked_entries else 0.0
    )

    # Cofre: quanto ficou fora da validação e quanto veio de fontes aposentadas.
    vault_run = stats["validation"].get("stream_vault") or {}
    try:
        vault_summary = stream_vault_report()
    except (sqlite3.Error, OSError) as exc:
        feedback(f"stats: cofre indisponivel ({exc})", level="warn")
        vault_summary = {}
    stats["stream_vault"] = vault_summary
    stats["metrics"].update(
        {
            "vault_resting": _coerce_int(
                vault_run.get("skipped") if isinstance(vault_run, dict) else 0
            ),
            "vault_rescued": _coerce_int(vault_summary.get("rescued_streams")),
        }
    )

    # Estabilidade da base validada (catálogo); falha aqui não derruba stats.
    try:
        stability = catalog_stability_stats()
    except Exception as exc:
        feedback(f"stats: estabilidade indisponivel ({exc})", level="warn")
        stability = {}
    stats["stability"] = stability
    if stability:
        stats["metrics"].update(
            {
                "stability_always_ok": _coerce_int(stability.get("always_ok")),
                "stability_persistent_dead": _coerce_int(
                    stability.get("persistent_dead")
                ),
                "stability_flapping": _coerce_int(stability.get("flapping")),
            }
        )

    # Histórico dos últimos 30 dias para gráficos do dashboard
    history: list[dict[str, Any]] = []
    if REPORTS_DIR.exists():
        date_dirs = sorted(
            [p for p in REPORTS_DIR.iterdir() if p.is_dir() and p.name[:4].isdigit()],
            reverse=True,
        )[:30]
        for d in reversed(date_dirs):
            v = read_json_file(d / "validation.json", {})
            m = read_json_file(d / "merge.json", {})
            n = read_json_file(d / "normalize.json", {})
            f = read_json_file(d / "fetch.json", [])
            logo = read_json_file(d / "logo_report.json", {})
            if v:
                total = v.get("total_checked", 0)
                valid = v.get("valid", 0)
                fetch_rows = f if isinstance(f, list) else []
                logo_total = _coerce_int(logo.get("streams_total"))
                logo_accessible = _coerce_int(logo.get("streams_with_accessible_logo"))
                history.append(
                    {
                        "date": d.name,
                        "success_rate": round(valid / total * 100, 1) if total else 0,
                        "valid": valid,
                        "total": total,
                        "merged": m.get("entries", 0),
                        "normalized": n.get("entries_out", 0),
                        "sources_total": len(fetch_rows),
                        "sources_failed": sum(
                            1
                            for row in fetch_rows
                            if isinstance(row, dict)
                            and row.get("status") not in {"ok", "recovered", "backoff"}
                            and not bool(row.get("backoff_skipped"))
                        ),
                        "logo_coverage_pct": (
                            round(logo_accessible / logo_total * 100, 2)
                            if logo_total
                            else 0.0
                        ),
                        "cache_hits": _coerce_int(v.get("cache_hits")),
                        "cache_hit_pct": (
                            round(_coerce_int(v.get("cache_hits")) / total * 100, 2)
                            if total
                            else 0.0
                        ),
                        "not_tested": _coerce_int(v.get("not_tested")),
                        "circuit_skipped": _coerce_int(v.get("circuit_skipped")),
                    }
                )
    stats["history"] = history
    persisted_run_history = _load_performance_history()
    cohort = _operational_run_metadata()
    performance_run_id = str(stats.get("run_id") or f"legacy:{today}")
    comparable_runs, comparison_scope = _select_comparison_history(
        persisted_run_history,
        cohort,
        exclude_run_id=performance_run_id,
    )
    # Dados legados não têm dimensões suficientes para uma comparação segura.
    # Só entram no fallback de execuções parciais fora dos runners operacionais.
    if cohort["run_kind"] == "partial":
        persisted_dates = {
            str(row.get("date", "")) for row in persisted_run_history if row.get("date")
        }
        comparison_history = [
            row for row in history if str(row.get("date", "")) not in persisted_dates
        ] + persisted_run_history
    else:
        comparison_history = comparable_runs
    previous_validation: dict[str, Any] = {}
    previous_days = [item for item in history if str(item.get("date", "")) != today]
    if previous_days:
        previous_validation = read_json_file(
            REPORTS_DIR / str(previous_days[-1]["date"]) / "validation.json", {}
        )
    previous_run: dict[str, Any] = next(
        (
            row
            for row in reversed(comparable_runs)
            if str(row.get("run_id", "")) != performance_run_id
        ),
        {},
    )
    previous_source_ranking = previous_run.get("source_ranking", [])
    if not isinstance(previous_source_ranking, list) or not previous_source_ranking:
        previous_source_ranking = (
            previous_validation.get("source_ranking", [])
            if isinstance(previous_validation, dict)
            else []
        )
    stats["source_health"] = _source_health_summary(
        fetch_rows=stats["fetch"] if isinstance(stats["fetch"], list) else [],
        ranking=stats["validation"].get("source_ranking", []),
        previous_ranking=previous_source_ranking,
    )
    stats["source_health"]["emptied_sources"] = _emptied_sources(
        stats["fetch"] if isinstance(stats["fetch"], list) else [], today
    )
    stats["performance"] = _performance_summary(
        today=today,
        metrics=stats["metrics"],
        history=comparison_history,
        source_health=stats["source_health"],
        current_run_id=performance_run_id,
        comparison_scope=comparison_scope,
        current_config_runs=_current_config_runs(
            persisted_run_history, cohort, exclude_run_id=performance_run_id
        ),
    )
    performance = stats["performance"]
    performance["cohort"] = cohort
    # ``_performance_summary`` sempre devolve o baseline como dicionário.
    performance["baseline"]["scope"] = (
        "legacy_partial" if cohort["run_kind"] == "partial" else comparison_scope
    )
    source_health = stats["source_health"]
    current_point = {
        "run_id": performance_run_id,
        "date": today,
        **cohort,
        "generated_at": now_iso(),
        "valid": _coerce_int(stats["metrics"].get("validated_entries")),
        "total": _coerce_int(stats["metrics"].get("checked_entries")),
        "success_rate": float(
            (performance.get("current") or {}).get("success_rate", 0)
        ),
        "merged": _coerce_int(stats["metrics"].get("merged_entries")),
        "normalized": _coerce_int(stats["metrics"].get("normalized_entries")),
        "sources_total": _coerce_int(source_health.get("fetch_total")),
        "sources_failed": _coerce_int(source_health.get("fetch_failed")),
        "logo_coverage_pct": float(
            (performance.get("logos") or {}).get("coverage_pct", 0) or 0
        ),
        "health_status": performance.get("status", "unknown"),
        "quality_score": performance.get("quality_score", 0),
        # Contexto de conexão coletado no início do run (VPN/egress/DNS/proxy):
        # permite comparar benchmarks entre egresses (VPN on/off, DNS, proxy).
        "connection": _load_run_connection(run_id=performance_run_id),
        "source_ranking": [
            {
                "source": str(row.get("source", "")),
                "total": _coerce_int(row.get("total")),
                "tested": _coerce_int(row.get("tested", row.get("total"))),
                "not_tested": _coerce_int(row.get("not_tested")),
                "valid": _coerce_int(row.get("valid")),
                "success_rate": float(row.get("success_rate", 0) or 0),
            }
            for row in stats["validation"].get("source_ranking", [])
            if isinstance(row, dict)
        ],
    }
    run_history = _record_performance_run(current_point)
    stats["run_history"] = [
        {key: value for key, value in row.items() if key != "source_ranking"}
        for row in run_history[-60:]
    ]
    return stats


def search_entries(
    query: str, input_file: Path | None = None, limit: int = 50
) -> list[dict[str, str]]:
    input_file = input_file or (CURRENT_DIR / "normalized.m3u")
    if not input_file.exists():
        input_file = CURRENT_DIR / "master.m3u"
    if not input_file.exists():
        return []
    q = query.strip().lower()
    matches: list[dict[str, str]] = []
    for entry in iter_playlist_file(
        input_file,
        SourceSpec(input_file.stem, str(input_file), "search", "search", "search"),
    ):
        hay = " \n".join(
            [
                entry.source,
                entry.source_group,
                entry.title,
                entry.url,
                entry.source_notes,
                entry.raw_extinf,
            ]
        ).lower()
        if q in hay:
            matches.append(
                {
                    "source_group": entry.source_group,
                    "source": entry.source,
                    "title": entry.title,
                    "url": entry.url,
                    "display": build_display_name(entry),
                }
            )
        if len(matches) >= limit:
            break
    return matches


def render_dashboard(stats: dict | None = None) -> Path:
    """Render the local dashboard/Streamworks page.

    The HTML, CSS and JS live in ``src/reporting/dashboard/`` so iteration on the UI
    does not require touching Python code. The template uses
    ``__PLACEHOLDER__`` tokens (not ``{{}}`` or ``str.format``) to keep the
    CSS/JS readable and free of escape noise.
    """
    stats = stats or build_stats()
    validation = stats.get("validation", {})
    ranking = validation.get("source_ranking", [])
    metrics = stats.get("metrics", {})
    fetch_rows = stats.get("fetch", [])
    profiles_manifest = stats.get("profiles", {}).get("profiles", [])
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DASHBOARD_DIR / "index.html"

    library_path = CURRENT_DIR / "functional.m3u"
    library_label = "functional.m3u"
    if not library_path.exists():
        library_path = CURRENT_DIR / "normalized.m3u"
        library_label = "normalized.m3u"
    if not library_path.exists():
        library_path = CURRENT_DIR / "master.m3u"
        library_label = "master.m3u"
    # A biblioteca completa vem de /api/channels quando a página é servida pela
    # control-room. Embutir os 42 mil canais levou o index.html a 59 MB (38 MB
    # só de canais); fica só uma amostra para abrir o arquivo fora do servidor.
    entries = (
        parse_playlist_file(
            library_path,
            SourceSpec(
                library_path.stem,
                str(library_path),
                "dashboard",
                "dashboard",
                "dashboard",
            ),
            max_entries=DASHBOARD_EMBED_ENTRIES,
        )
        if library_path.exists()
        else []
    )
    library_total = _count_playlist_entries(library_path)

    # Enrich manifest entries with filter fields from the raw profile config so
    # the JS client can apply profile filtering without a server round-trip.
    raw_profile_cfg: dict[str, dict] = {
        slugify(str(p.get("slug", ""))): p for p in load_profiles()
    }
    enriched_profiles: list[dict] = []
    for m in profiles_manifest:
        slug = m.get("slug", "")
        cfg = raw_profile_cfg.get(slug, {})
        enriched_profiles.append(
            {
                "slug": slug,
                "title": m.get("title", slug),
                "description": m.get("description", ""),
                "entries": m.get("entries", 0),
                "status": m.get("status", "ok"),
                "section": m.get("section") or cfg.get("section", ""),
                "sources": list(cfg.get("sources", [])),
                "groups": list(cfg.get("groups", [])),
                "hosts": list(cfg.get("hosts", [])),
                "include": list(cfg.get("include", [])),
                "exclude": list(cfg.get("exclude", [])),
                "languages": list(cfg.get("languages", [])),
                "regions": list(cfg.get("regions", [])),
            }
        )

    payload = {
        "generated_at": now_iso(),
        "run_id": stats.get("run_id", ""),
        "workspace": str(ROOT),
        "library": {
            "path": str(library_path),
            "label": library_label,
            "entries": library_total,
            "embedded": len(entries),
        },
        "metrics": metrics,
        "validation": _dashboard_validation(validation),
        "profiles": enriched_profiles,
        "ranking": [
            _dashboard_ranking_row(row)
            for row in ranking[:DASHBOARD_RANKING_ROWS]
            if isinstance(row, dict)
        ],
        "fetch": [
            _dashboard_fetch_row(row) for row in fetch_rows if isinstance(row, dict)
        ],
        "history": stats.get("run_history") or stats.get("history", []),
        "performance": stats.get("performance", {}),
        "source_health": stats.get("source_health", {}),
        "stage_durations_seconds": stats.get("stage_durations_seconds", {}),
        # O app.js nunca lê estes três de dentro do payload; eram ~54 MB de
        # JSON embutido em base64, o que levou o index.html a 136 MB. Cada um
        # continua íntegro no seu próprio relatório ao lado.
        "qos": compact_daily_report(stats.get("qos", {}), key="qos"),
        "predictions": compact_daily_report(
            stats.get("predictions", {}), key="predictions"
        ),
        "live_guide": compact_daily_report(
            stats.get("live_guide", {}), key="live_guide"
        ),
        "entries": entries_to_cards(entries, limit=len(entries)),
    }
    payload_json = json.dumps(payload, ensure_ascii=False)
    payload_b64 = base64.b64encode(payload_json.encode("utf-8")).decode("ascii")

    dashboard_src = ROOT / "src" / "reporting" / "dashboard"
    template = (dashboard_src / "index.html").read_text(encoding="utf-8")

    # Copy the CSS/JS alongside the generated page so the dashboard stays
    # portable (opening index.html directly in a browser still works) and
    # the Streamworks server can serve them as plain static files.
    for asset in ("styles.css", "app.js"):
        src = dashboard_src / asset
        if src.exists():
            (DASHBOARD_DIR / asset).write_text(
                src.read_text(encoding="utf-8"), encoding="utf-8"
            )

    # O resto da página é montado pelo app.js a partir do payload: assim o
    # HTML não repete números que o JS formata (milhar, %, datas locais).
    replacements = {
        "__STYLES_HREF__": "styles.css",
        "__APP_HREF__": "app.js",
        "__GENERATED_AT__": html.escape(payload["generated_at"]),
        "__PAYLOAD_B64__": payload_b64,
    }
    for token, value in replacements.items():
        template = template.replace(token, value)

    out_path.write_text(template, encoding="utf-8")
    (DASHBOARD_DIR / "latest.json").write_text(
        json.dumps(_slim_dashboard_stats(stats), ensure_ascii=False), encoding="utf-8"
    )
    return out_path


DASHBOARD_EMBED_ENTRIES = 300
DASHBOARD_RANKING_ROWS = 300
DASHBOARD_TOP_FAILURES = 15
_DASHBOARD_RANKING_KEYS = (
    "source",
    "total",
    "tested",
    "not_tested",
    "valid",
    "invalid",
    "success_rate",
    "fresh_success_rate",
    "score",
    "unique_valid_contribution",
    "fresh_uptime_30d",
)
_DASHBOARD_FETCH_KEYS = (
    "name",
    "group",
    "status",
    "lines",
    "bytes",
    "http_status",
    "mode",
)


def _count_playlist_entries(path: Path) -> int:
    """Conta ``#EXTINF`` em streaming, sem montar as entradas."""
    if not path.exists():
        return 0
    with path.open("rb") as handle:
        return sum(1 for line in handle if line.startswith(b"#EXTINF"))


def _dashboard_validation(validation: dict) -> dict:
    """Escalares da validação, principais falhas e motivos de não teste.

    Listas por host (``host_probe_ranking`` chegou a 5,5 MB) e os relatórios
    aninhados ficam nos JSON de ``data/reports/``; a página não os lê.
    """
    slim: dict[str, Any] = {
        key: value
        for key, value in validation.items()
        if isinstance(value, (int, float, str, bool)) or value is None
    }
    top = validation.get("top_failures")
    if isinstance(top, list):
        slim["top_failures"] = top[:DASHBOARD_TOP_FAILURES]
    reasons = validation.get("not_tested_reasons")
    if isinstance(reasons, dict):
        slim["not_tested_reasons"] = reasons
    return slim


def _dashboard_ranking_row(row: dict) -> dict:
    return {key: row[key] for key in _DASHBOARD_RANKING_KEYS if key in row}


def _dashboard_fetch_row(row: dict) -> dict:
    compact = {key: row[key] for key in _DASHBOARD_FETCH_KEYS if key in row}
    detail = str(row.get("detail") or "")
    if detail:
        compact["detail"] = detail[:120]
    return compact


def _slim_dashboard_stats(stats: dict) -> dict:
    """Poda do ``latest.json`` os relatórios que já existem íntegros ao lado.

    O arquivo chegou a 114 MB no droplet e é reescrito a cada run; ``qos``,
    ``predictions`` e ``live_guide`` respondem por quase tudo. Os campos que o
    Hub e o ``publish_status.py`` leem (``metrics``, ``validation``,
    ``source_health``, ``history``) ficam intactos de propósito.
    """
    slim = dict(stats)
    for key in ("qos", "predictions", "live_guide"):
        if key in slim:
            slim[key] = compact_daily_report(slim[key], key=key)
    return slim


def archive_outputs(today: str | None = None) -> dict:
    """Copia saídas correntes (streams, VOD e perfis) para o arquivo diário."""
    today = today or today_str()
    dest = ARCHIVE_DIR / today
    dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in [
        "master.m3u",
        "normalized.m3u",
        "vod-normalized.m3u",
        "functional.m3u",
        "vod.m3u",
    ]:
        src = CURRENT_DIR / name
        if src.exists():
            shutil.copy2(src, dest / name)
            copied.append(name)
    if PROFILE_CURRENT_DIR.exists():
        target_profiles = dest / "profiles"
        if target_profiles.exists():
            shutil.rmtree(target_profiles)
        shutil.copytree(PROFILE_CURRENT_DIR, target_profiles)
        copied.append("profiles/")
    return {"archived_to": str(dest), "files": copied}


def compress_old_data(min_age_days: int = 7, dry_run: bool = False) -> dict[str, Any]:
    """Comprime dirs antigos de reports e archive em tar.gz; remove dir original.

    Diretórios com menos de `min_age_days` dias são ignorados.
    Retorna dict com listas `compressed`, `skipped`, `errors` e `saved_bytes`.
    """
    import tarfile

    cutoff = time.time() - min_age_days * 86400
    result: dict[str, Any] = {
        "compressed": [],
        "skipped": [],
        "errors": [],
        "saved_bytes": 0,
    }

    targets: list[Path] = []
    for root in (REPORTS_DIR, ARCHIVE_DIR):
        if root.exists():
            targets.extend(p for p in root.iterdir() if p.is_dir())

    for target in sorted(targets):
        mtime = target.stat().st_mtime
        if mtime > cutoff:
            result["skipped"].append(str(target))
            continue
        archive_path = target.with_suffix(".tar.gz")
        if archive_path.exists():
            result["skipped"].append(str(target))
            continue
        try:
            original_size = sum(
                f.stat().st_size for f in target.rglob("*") if f.is_file()
            )
            if not dry_run:
                with tarfile.open(archive_path, "w:gz") as tar:
                    tar.add(target, arcname=target.name)
                compressed_size = archive_path.stat().st_size
                shutil.rmtree(target)
                saved = original_size - compressed_size
            else:
                compressed_size = 0
                saved = original_size
            result["compressed"].append(
                {
                    "path": str(target),
                    "archive": str(archive_path),
                    "original_bytes": original_size,
                    "compressed_bytes": compressed_size,
                    "saved_bytes": saved,
                    "dry_run": dry_run,
                }
            )
            result["saved_bytes"] += saved
            feedback(
                f"compress: {'[dry-run] ' if dry_run else ''}{target.name} "
                f"({original_size // 1024}KB → {compressed_size // 1024}KB)"
            )
        except Exception as exc:
            result["errors"].append({"path": str(target), "error": str(exc)})
            feedback(f"compress: erro em {target}: {exc}", level="warn")

    return result


def _pointer_run_ids() -> set[str]:
    """run_ids citados pelos ponteiros publicados, ativos e de rollback."""
    protected: set[str] = set()

    def collect(data: object, *, include_previous: bool = True) -> None:
        if not isinstance(data, dict):
            return
        for key in ("run_id", "previous_run_id", "previous_active_run_id"):
            value = str(data.get(key) or "")
            if value:
                protected.add(value)
        if include_previous:
            collect(data.get("previous_pointer"), include_previous=False)

    for pointer in (
        CURRENT_SNAPSHOT_POINTER,
        CATALOG_ACTIVE_POINTER,
        CATALOG_PROMOTION_POINTER,
    ):
        collect(read_json_file(pointer, {}))
    return protected


def prune_snapshots(keep: int = 10, apply: bool = False) -> dict[str, object]:
    """Remove snapshots antigos preservando os referenciados por ponteiros.

    Protege qualquer run_id citado em current.json, catalog-active.json e
    catalog-promotion.json, além do rollback imediatamente anterior. Cadeias
    legadas de ``previous_pointer`` não podem tornar a retenção ilimitada.
    """
    keep = max(1, keep)
    protected = _pointer_run_ids()
    snapshots = (
        sorted(
            (p for p in SNAPSHOTS_DIR.iterdir() if p.is_dir()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if SNAPSHOTS_DIR.is_dir()
        else []
    )
    removed: list[str] = []
    kept = 0
    for index, snap in enumerate(snapshots):
        if index < keep or snap.name in protected:
            kept += 1
            continue
        removed.append(snap.name)
        if apply:
            shutil.rmtree(snap, ignore_errors=True)
    result: dict[str, object] = {
        "keep": keep,
        "apply": apply,
        "protected": sorted(protected),
        "kept": kept,
        "removed": removed,
    }
    feedback(
        f"snapshots-prune: {kept} mantidos, {len(removed)} "
        f"{'removidos' if apply else 'removíveis (dry-run)'}"
    )
    return result


def snapshot_rollback(run_id: str = "", apply: bool = False) -> dict[str, object]:
    """Reaponta ``current.json`` para um snapshot publicado anterior.

    Rollback de release: troca a geração servida a Web, Electron e Android sem
    reexecutar o pipeline. O ponteiro só é escrito depois de reconferir cada
    hash do manifesto, então um snapshot truncado ou editado é recusado antes
    de virar a geração pública. Sem ``run_id`` escolhe o snapshot íntegro mais
    recente diferente do atual. Sem ``apply`` é dry-run.
    """
    pointer = read_json_file(CURRENT_SNAPSHOT_POINTER, {})
    current_run = str(pointer.get("run_id") or "") if isinstance(pointer, dict) else ""
    snapshots = (
        sorted(
            (p for p in SNAPSHOTS_DIR.iterdir() if p.is_dir()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if SNAPSHOTS_DIR.is_dir()
        else []
    )

    def _verify(target: Path) -> tuple[dict[str, object], list[str]]:
        manifest = read_json_file(target / "manifest.json", {})
        if not isinstance(manifest, dict) or not manifest.get("run_id"):
            return {}, ["manifest.json ausente ou inválido"]
        hashes = manifest.get("sha256")
        if not isinstance(hashes, dict) or not hashes:
            return {}, ["manifesto sem hashes"]
        problems: list[str] = []
        for relative, expected in sorted(hashes.items()):
            path = target / str(relative)
            if not path.is_file():
                problems.append(f"{relative}: ausente")
                continue
            digest = file_sha256(path)
            if digest != expected:
                problems.append(f"{relative}: hash divergente")
        return manifest, problems

    def _pick_previous() -> tuple[Path, dict[str, object]]:
        rejected: list[str] = []
        for candidate in snapshots:
            if candidate.name == current_run:
                continue
            found, problems = _verify(candidate)
            if problems:
                rejected.append(f"{candidate.name}: {problems[0]}")
                continue
            return candidate, found
        detail = f" ({'; '.join(rejected)})" if rejected else ""
        raise RuntimeError(f"nenhum snapshot anterior íntegro disponível{detail}")

    if run_id:
        target = SNAPSHOTS_DIR / run_id
        if not target.is_dir():
            raise FileNotFoundError(f"snapshot inexistente: {target}")
        manifest, problems = _verify(target)
        if problems:
            raise RuntimeError(f"snapshot {run_id} inválido: {'; '.join(problems)}")
    else:
        target, manifest = _pick_previous()

    hashes = manifest.get("sha256")
    result: dict[str, object] = {
        "apply": apply,
        "run_id": str(manifest.get("run_id", target.name)),
        "previous_run_id": current_run,
        "snapshot": str(target),
        "verified_files": len(hashes) if isinstance(hashes, dict) else 0,
    }
    if apply:
        atomic_write_json(
            CURRENT_SNAPSHOT_POINTER,
            {
                **manifest,
                "snapshot": str(target),
                "previous_run_id": current_run,
                "rolled_back_at": now_iso(),
            },
        )
        # current.json atende clientes modernos; a árvore legada ainda é lida
        # por integrações antigas. Reapontar apenas um lado publica duas
        # gerações distintas após rollback.
        sync_legacy_current(target, CURRENT_DIR)
        result["status"] = "rolled_back"
    else:
        result["status"] = "dry_run"
    feedback(
        f"snapshot-rollback: {current_run or '(sem ponteiro)'} -> {result['run_id']} "
        f"({result['verified_files']} arquivos verificados"
        f"{'' if apply else ', dry-run'})"
    )
    return result


def _read_log_tail(path: Path, max_bytes: int = 2 * 1024 * 1024) -> str:
    """Lê somente o fim de logs operacionais potencialmente grandes."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            data = handle.read(max_bytes)
    except OSError:
        return ""
    return data.decode("utf-8", errors="ignore")


def _full_run_quality(run_id: str) -> dict[str, object] | None:
    """Retorna o relatório de quality gate mais recente para um run."""
    if not REPORTS_DIR.is_dir():
        return None
    matches = sorted(REPORTS_DIR.glob(f"*/quality-{run_id}.json"), reverse=True)
    for path in matches:
        report = read_json_file(path, {})
        if isinstance(report, dict) and report:
            return report
    return None


_RUN_RESULT_KEYS = ("total", "valid", "published", "invalid", "cache_hits")


def _state_run_results(value: object) -> dict[str, int] | None:
    """``results`` gravado pelo ``run_state.py finish`` (AUD-42), se completo.

    O host de publicação não tem os logs dos runs; o resumo da validação chega
    a ele dentro do próprio run-state. Valor parcial ou de outro tipo é
    ignorado e o histórico volta ao log, como antes.
    """
    if not isinstance(value, dict):
        return None
    results: dict[str, int] = {}
    for key in _RUN_RESULT_KEYS:
        item = value.get(key)
        if not isinstance(item, int) or isinstance(item, bool):
            return None
        results[key] = item
    return results


def _run_stale_hours() -> float:
    """Prazo de ``IPTV_RUN_STALE_HOURS`` (padrão 24 h) para um run sem fim."""
    try:
        hours = float(os.environ.get("IPTV_RUN_STALE_HOURS", "24"))
    except ValueError:
        return 24.0
    return hours if hours > 0 else 24.0


def _stale_running_hours(started_at: str, now: datetime) -> int | None:
    """Horas desde o início de um run "running" além do prazo, ou ``None``.

    AUD-42: o daily interrompido na migração de 2026-12-05 nunca recebeu
    estado terminal e ficou "em execução" para sempre na aba Execuções.
    Início ausente ou ilegível não decide nada: o run fica como está.
    """
    if not started_at:
        return None
    try:
        started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    elapsed = (now - started).total_seconds() / 3600
    if elapsed < _run_stale_hours():
        return None
    return int(elapsed)


def full_run_history(limit: int = 30) -> list[dict[str, object]]:
    """Histórico de runs full/daily/VOD para a aba Operações do app.

    Junta `data/pipeline-queue/history/*.json` (fila), `data/run-state/run-*.json`
    (estado canônico), o `quality-<run_id>.json` do gate (`full_quality_gate`) e a
    linha final `validate: concluido ...` do log correspondente. Marca qual run
    está atualmente publicado em `playlists/current/` via o ponteiro
    `current.json`. Somente leitura — não altera nenhum arquivo.

    AUD-42: `results` gravado no run-state vale mais que o log (o host não tem
    os logs), e um run "running" há mais de `IPTV_RUN_STALE_HOURS` aparece como
    `interrupted`, com o motivo, sem tocar no arquivo do run.
    """
    queue_dir = DATA_DIR / "pipeline-queue" / "history"
    entries: dict[str, dict[str, object]] = {}
    if queue_dir.is_dir():
        for item in queue_dir.glob("*.json"):
            data = read_json_file(item, {})
            if isinstance(data, dict) and data.get("id"):
                entries[str(data["id"])] = dict(data)

    state_dir = DATA_DIR / "run-state"
    if state_dir.is_dir():
        for item in state_dir.glob("run-*.json"):
            data = read_json_file(item, {})
            run_id = str(data.get("run_id") or "") if isinstance(data, dict) else ""
            if not run_id:
                continue
            merged = entries.get(run_id, {"id": run_id})
            merged.update(data)
            merged["id"] = run_id
            entries[run_id] = merged

    quality_by_run: dict[str, dict[str, object]] = {}
    reports_dir = DATA_DIR / "reports"
    if reports_dir.is_dir():
        for item in reports_dir.glob("*/quality-*.json"):
            run_id = item.stem.removeprefix("quality-")
            quality_by_run[run_id] = read_json_file(item, {})

    pointer = read_json_file(CURRENT_SNAPSHOT_POINTER, {})
    active_run_id = (
        str(pointer.get("run_id") or "") if isinstance(pointer, dict) else ""
    )
    vod_pointer = read_json_file(ROOT / "playlists" / "vod-current.json", {})
    active_vod_run_id = (
        str(vod_pointer.get("run_id") or "") if isinstance(vod_pointer, dict) else ""
    )

    results_re = re.compile(
        r"validate: concluido total=(\d+) valid=(\d+) publicados=(\d+) "
        r"invalid=(\d+) cache_hits=(\d+)"
    )
    log_dir = ROOT / "logs"

    now = datetime.now(timezone.utc)
    rows: list[dict[str, object]] = []
    for run_id, data in entries.items():
        kind = str(data.get("kind", "full"))
        preset = str(data.get("preset", ""))
        status = str(data.get("status", "unknown"))
        exit_code = data.get("exit_code")
        started_at = str(data.get("started_at") or "")
        finished_at = str(data.get("finished_at") or "") or None
        duration = str(data.get("duration") or "") or None
        reason = str(data.get("reason") or "") or None
        stale_hours = (
            _stale_running_hours(started_at, now) if status == "running" else None
        )
        if stale_hours is not None:
            status = "interrupted"
            reason = f"sem conclusão há {stale_hours}h"
        log_name = str(data.get("log", "")).rsplit("/", 1)[-1]
        results = _state_run_results(data.get("results"))
        if results is None and log_name:
            log_path = log_dir / log_name
            text = _read_log_tail(log_path)
            match = None
            for match in results_re.finditer(text):
                pass
            if match:
                total, valid, published, invalid, cache_hits = match.groups()
                results = {
                    "total": int(total),
                    "valid": int(valid),
                    "published": int(published),
                    "invalid": int(invalid),
                    "cache_hits": int(cache_hits),
                }
        quality = quality_by_run.get(run_id)
        if kind == "vod":
            has_snapshot = (
                ROOT / "playlists" / "vod-snapshots" / run_id / "manifest.json"
            ).is_file()
            is_active = bool(run_id) and run_id == active_vod_run_id
        else:
            has_snapshot = (SNAPSHOTS_DIR / run_id / "manifest.json").is_file()
            is_active = bool(run_id) and run_id == active_run_id
        connection = (
            data.get("connection") if isinstance(data.get("connection"), dict) else None
        )
        # PIPE-04: run à espera do lock dos jobs pesados e o motivo do pulo.
        lock_wait = data.get("lock_wait") if status == "running" else None
        waited = data.get("lock_waited_s")
        rows.append(
            {
                "run_id": run_id,
                "kind": kind,
                "preset": preset,
                "status": status,
                "exit_code": exit_code,
                "started_at": started_at,
                "finished_at": finished_at,
                "duration": duration,
                "results": results,
                "quality": quality if isinstance(quality, dict) and quality else None,
                "connection": connection,
                "has_snapshot": has_snapshot,
                "is_active": is_active,
                "reason": reason,
                "lock_wait": lock_wait if isinstance(lock_wait, dict) else None,
                "lock_waited_s": waited if isinstance(waited, int) else None,
            }
        )

    rows.sort(key=lambda row: str(row.get("started_at") or ""), reverse=True)
    return rows[: max(1, limit)]


# AUD-42: texto único do bloqueio da ativação no host de publicação, usado no
# GET /api/run-history (dica do Hub) e no 409 do POST de ativação.
PUBLISH_ONLY_ACTIVATE_HINT = (
    "Este host só recebe a publicação da máquina de cálculo; a troca seria "
    "desfeita no próximo ciclo. Ative o run na máquina de cálculo, com "
    "snapshot-rollback --run-id <id> --apply no contêiner scheduler (comando "
    "completo em docs/operations/docker-local.md)."
)
PUBLISH_ONLY_JOB_HINT = (
    "Este servidor só publica o que a máquina de cálculo gera. Rode a etapa lá."
)


def publish_only_host() -> bool:
    """True quando este host só recebe a publicação de outra máquina.

    AUD-42: o `tools/ci/publish_to_host.sh` grava
    `data/run-state/publish-source.json` (`role: publish-target`) no host a
    cada ciclo. Lá, trocar o `current.json` à mão dura só até o publish
    seguinte, que volta ao run da máquina de cálculo.
    """
    marker = read_json_file(DATA_DIR / "run-state" / "publish-source.json", {})
    return isinstance(marker, dict) and marker.get("role") == "publish-target"


def activate_full_run(run_id: str) -> dict[str, object]:
    """Publica manualmente um snapshot já existente (troca a lista servida).

    Fina camada sobre `snapshot_rollback`, que já reconfere cada hash do
    manifesto antes de reapontar `current.json`; aqui só traduzimos falhas em
    uma resposta JSON estável para a aba Operações do app.
    """
    safe = "".join(ch for ch in run_id if ch.isalnum() or ch in {"-", "_"})
    if not safe or safe != run_id:
        return {"ok": False, "error": "run_id inválido"}
    quality = _full_run_quality(run_id)
    if quality is not None and quality.get("ok") is False:
        return {
            "ok": False,
            "error": "run reprovado pelo quality gate não pode ser publicado",
        }
    try:
        result = snapshot_rollback(run_id=run_id, apply=True)
    except (FileNotFoundError, RuntimeError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, **result}


# D1: cada estágio já grava o próprio relatório em ``data/reports/<dia>``.
# Reembutir essas listas em ``daily.json`` custava 182 MB por execução em
# produção sem acrescentar informação. O relatório em memória continua íntegro
# para quem chama ``daily_refresh``; só a cópia em disco é podada.
_DAILY_REPORT_MAX_INLINE_BYTES = int(
    os.environ.get("IPTV_DAILY_REPORT_MAX_INLINE_BYTES", "65536")
)
_DAILY_REPORT_MAX_KEYS = int(os.environ.get("IPTV_DAILY_REPORT_MAX_KEYS", "200"))
# Onde o conteúdo integral continua disponível, por nome de chave.
_DAILY_REPORT_SIDECARS = {
    "dedup": "dedup.json",
    "epgs": "epg_report.json",
    "fetch": "fetch.json",
    "live_guide": "live_guide.json",
    "logos": "logo_report.json",
    "merge": "merge.json",
    "normalize": "normalize.json",
    "predictions": "predictions.json",
    "profiles": "profiles.json",
    "qos": "qos.json",
    "snapshot": "run.json",
    "validate": "validation.json",
}


def _json_size(value: Any) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False, default=str))
    except (TypeError, ValueError, RecursionError):
        return 0


def compact_daily_report(
    value: Any,
    *,
    key: str = "",
    sidecar: str = "",
    max_bytes: int | None = None,
    max_keys: int | None = None,
) -> Any:
    """Substitui coleções volumosas por um resumo com ponteiro ao sub-relatório.

    Escalares e coleções pequenas passam intactos, de modo que campos lidos por
    consumidores (``run_id``, ``stage_durations_seconds``, contadores de cada
    estágio) continuam presentes com o mesmo nome e tipo.
    """
    limit = _DAILY_REPORT_MAX_INLINE_BYTES if max_bytes is None else max_bytes
    key_limit = _DAILY_REPORT_MAX_KEYS if max_keys is None else max_keys
    if limit <= 0 or not isinstance(value, (dict, list)):
        return value
    sidecar = _DAILY_REPORT_SIDECARS.get(key, sidecar)
    size = _json_size(value)
    if size <= limit:
        return value
    summary: dict[str, Any] = {
        "omitted": True,
        "items": len(value),
        "approx_bytes": size,
    }
    if sidecar:
        summary["see"] = sidecar
    if isinstance(value, list):
        summary["kind"] = "list"
        return summary
    if len(value) > key_limit:
        summary["kind"] = "dict"
        return summary
    return {
        name: compact_daily_report(
            item,
            key=name,
            sidecar=sidecar,
            max_bytes=limit,
            max_keys=key_limit,
        )
        for name, item in value.items()
    }


def _write_daily_report(report: dict) -> None:
    """Grava ``daily.json`` já podado, sem tocar no relatório em memória."""
    report_dir = REPORTS_DIR / str(report.get("report_date") or report_date_str())
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "daily.json").write_text(
        json.dumps(compact_daily_report(report), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _stage_work_items(stage: str, result: Any) -> int | None:
    """Extrai o denominador de throughput da saída conhecida de cada estágio."""
    if isinstance(result, list):
        return len(result)
    if not isinstance(result, dict):
        return None
    keys = {
        "discover": ("discovered", "total"),
        "fetch": ("total",),
        "epgs": ("tested", "total"),
        "merge": ("entries",),
        "normalize": ("entries_out",),
        "validate": ("total_checked",),
        "profiles": ("count",),
        "logos": ("streams_total",),
    }.get(stage, ())
    for key in keys:
        value = result.get(key)
        if isinstance(value, (int, float)) and value >= 0:
            return int(value)
    return None


def _stage_timing(
    stage: str,
    started_at: datetime,
    duration_seconds: float,
    result: Any,
    *,
    status: str,
) -> dict[str, Any]:
    """Cria telemetria serializável de um estágio, incluindo throughput quando há denominador."""
    duration = round(max(0.0, duration_seconds), 2)
    payload: dict[str, Any] = {
        "status": status,
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_seconds": duration,
    }
    items = _stage_work_items(stage, result)
    if items is not None:
        payload["items"] = items
        payload["items_per_second"] = round(items / duration, 3) if duration else None
    return payload


def _daily_refresh_in_run(
    run: PipelineRun,
    legacy_current: Path,
    *,
    validation_preset: str | None = None,
    include_discovery: bool = True,
) -> dict:
    """Executa o fluxo diário dentro de uma execução já identificada."""
    validation_kwargs: dict[str, Any] = {}
    if validation_preset:
        try:
            validation_kwargs = dict(VALIDATION_PRESETS[validation_preset])
        except KeyError as exc:
            raise ValueError(
                f"preset de validação inválido: {validation_preset}"
            ) from exc
        # Override operacional de concorrência sem criar preset novo. Uso
        # principal: full-validation com Mullvad ativo (o túnel absorve a
        # carga como fluxo único e o exit faz o trabalho), onde o link
        # doméstico deixou de ser o gargalo. Calibração VPN-off segue valendo
        # quando a variável não está definida.
        override_workers = (os.environ.get("IPTV_PRESET_WORKERS") or "").strip()
        if override_workers:
            try:
                validation_kwargs["workers"] = max(1, int(override_workers))
            except ValueError:
                feedback(
                    f"IPTV_PRESET_WORKERS inválido: {override_workers!r}; usando preset",
                    level="warn",
                )
    stage_durations: dict[str, float] = {}
    stage_timings: dict[str, dict[str, Any]] = {}
    # Data local capturada na entrada do run e congelada para todos os
    # estágios via ``report_date_str()``: um run que cruza a meia-noite
    # continua datando fetch/merge/validate/build_stats com o mesmo dia, e
    # ``run.started_at`` (UTC) nunca separa as leituras das escritas.
    report_date = report_date_str()
    network = None
    if _env_flag(
        "IPTV_DAILY_NETWORK_GUARD",
        os.environ.get("STREAMWORKS_RUN_KIND") in {"daily", "full"},
    ):
        network = DailyNetwork(REPORTS_DIR / report_date / f"network-{run.run_id}.json")
        network.check("start")
        validation_kwargs["network"] = network

    def timed(stage: str, operation: Callable[[], Any]) -> Any:
        if network:
            network.check(stage, force=stage == "validate")
        started_at = datetime.now(timezone.utc)
        started = time.monotonic()
        result: Any = None
        status = "completed"
        resources = StageResources()
        resources.start()
        try:
            result = operation()
            return result
        except BaseException:
            status = "failed"
            raise
        finally:
            duration = time.monotonic() - started
            stage_durations[stage] = round(duration, 2)
            stage_timings[stage] = _stage_timing(
                stage, started_at, duration, result, status=status
            )
            if metrics := resources.finish():
                stage_timings[stage]["cgroup"] = metrics
            record_run_timing(stage, stage_timings[stage])

    report: dict[str, Any] = {
        "discover": timed("discover", discover_sources)
        if include_discovery
        else {"status": "skipped"},
        "fetch": timed("fetch", fetch_sources),
        "epgs": timed("epgs", validate_epg_sources)
        if DEFAULT_EPG_VALIDATION
        else {"status": "skipped"},
        "merge": timed("merge", merge_playlists),
        "normalize": timed("normalize", normalize_playlist),
        "validate": timed("validate", lambda: validate_playlist(**validation_kwargs)),
    }
    if _env_flag("IPTV_FULL_QUALITY_GATE", False):
        prior = []
        for path in REPORTS_DIR.glob("*/run-*.json"):
            candidate = read_json_file(path, {})
            if (
                isinstance(candidate, dict)
                and candidate.get("run_type") == "full"
                and candidate.get("status") == "completed"
                and candidate.get("run_id") != run.run_id
            ):
                prior.append(candidate)
        previous = (
            max(prior, key=lambda item: item.get("started_at", "")) if prior else {}
        )
        gate_mode = resolve_full_gate_mode()
        gate_max_transient = resolve_full_max_transient_pct()
        quality = full_quality_gate(
            report["validate"],
            previous.get("stages", {}).get("validate"),
            max_transient_pct=gate_max_transient,
        )
        quality["gate_mode"] = gate_mode
        quality["gate_max_transient_pct"] = gate_max_transient
        atomic_write_json(
            REPORTS_DIR / report_date / f"quality-{run.run_id}.json", quality
        )
        if not quality["ok"]:
            message = "Full quality gate: " + "; ".join(quality["errors"])
            if gate_mode == "enforcing":
                raise RuntimeError(message)
            feedback(f"{message} [gate_mode=audit: publicação segue]", level="warn")
    report["profiles"] = timed("profiles", build_profiles)
    if DEFAULT_LOGO_SCAN:
        # Logos só têm valor nas URLs que serão publicadas. Escanear o
        # normalizado validava milhares de imagens de streams já rejeitados e
        # aumentava a cauda do daily sem melhorar nenhum cliente.
        report["logos"] = timed(
            "logos", lambda: scan_logos(CURRENT_DIR / "functional.m3u")
        )
    report["report_date"] = report_date
    stats = timed("stats", lambda: build_stats(report_date))
    stats["stage_durations_seconds"] = stage_durations
    report["stats"] = stats
    report["dashboard"] = str(timed("dashboard", lambda: render_dashboard(stats)))
    report["archive"] = timed("archive", archive_outputs)
    report["stage_durations_seconds"] = stage_durations
    report["stage_timings"] = stage_timings
    report_dir = REPORTS_DIR / report_date
    report_dir.mkdir(parents=True, exist_ok=True)
    if _env_flag("IPTV_FULL_QUALITY_GATE", False):
        candidate_audit = full_candidate_gate({**report, "run_id": run.run_id})
        atomic_write_json(
            report_dir / f"full-candidate-audit-{run.run_id}.json",
            candidate_audit,
        )
        if not candidate_audit["ok"]:
            message = "Full candidate gate: " + "; ".join(candidate_audit["failures"])
            if resolve_full_gate_mode() == "enforcing":
                raise RuntimeError(message)
            feedback(f"{message} [gate_mode=audit: publicação segue]", level="warn")
    include_vod = daily_includes_vod()
    snapshot_artifacts = [
        "master.m3u",
        "normalized.m3u",
        "functional.m3u",
        "qos_best.m3u",
        "at_risk.m3u",
        "live.m3u",
        "profiles",
    ]
    if include_vod:
        snapshot_artifacts.insert(2, "vod-normalized.m3u")
    if network:
        network.check("publish", force=True)
        report["network_health"] = network.summary()
    guard = _publication_guard(run)
    report["publication_guard"] = guard
    held = bool(guard.get("held"))
    report["snapshot"] = publish_snapshot(
        run,
        source_dir=CURRENT_DIR,
        snapshots_dir=SNAPSHOTS_DIR,
        pointer_path=CURRENT_SNAPSHOT_POINTER,
        report_path=report_dir / "run.json",
        # Daily só linear: o inventário VOD do staging é o da semana anterior,
        # e copiá-lo (1+ GB) em cada snapshot só enchia o disco.
        artifacts=snapshot_artifacts,
        swap_pointer=not held,
    )
    if held:
        # AUD-52: o snapshot fica gravado para a liberação, mas nem o ponteiro
        # nem a árvore legada mudam; o host e o guia seguem no run publicado.
        text = publish_guard.message(run.run_id, guard)
        if emptied := stats.get("source_health", {}).get("emptied_sources"):
            text += f"\nAtenção: {iptv_fetch_health.emptied_message(emptied)}"
        atomic_write_json(
            report_dir / f"held-{run.run_id}.json",
            {**guard, "run_id": run.run_id, "status": "held", "message": text},
        )
        feedback(f"publicação segurada pela trava de queda:\n{text}", level="warn")
        # O run retido não foi ao ar: a carência dele não pode gastar os runs
        # de quem continua publicado (``daily_workspace`` só copia se existir).
        FUNCTIONAL_GRACE_PATH.unlink(missing_ok=True)
        if not include_vod and (CURRENT_DIR / VOD_MERGED_NAME).is_file():
            # A trava julga os canais. O inventário de VOD do mesmo merge segue
            # para o job semanal, que tem trava própria: em 2026-12-23 ele leu
            # a lista da véspera porque o daily tinha sido retido.
            _atomic_copy_file(
                CURRENT_DIR / VOD_MERGED_NAME, legacy_current / VOD_MERGED_NAME
            )
        attach_run_metadata(report, status="held")
        return report
    sync_legacy_current(CURRENT_DIR, legacy_current, include_vod=include_vod)
    attach_run_metadata(report, status="published")
    return report


def _publication_guard(run: PipelineRun) -> dict[str, Any]:
    """Compara o staging do daily com o snapshot publicado (AUD-52)."""
    limit = publish_guard.max_drop_pct()
    pointer = read_json_file(CURRENT_SNAPSHOT_POINTER, {})
    previous_run = str(pointer.get("run_id") or "") if isinstance(pointer, dict) else ""
    previous_dir = (
        SNAPSHOTS_DIR / previous_run
        if previous_run and previous_run != run.run_id
        else None
    )
    guard = publish_guard.evaluate(
        previous_dir if previous_dir is not None and previous_dir.is_dir() else None,
        CURRENT_DIR,
        limit_pct=limit,
        previous_run_id=previous_run,
        exclusions_path=CONFIG_DIR / "variant_exclusions.txt",
        # Só com a migração ligada um filme pode sair da lista de canais.
        vod_pointer=(
            CURRENT_SNAPSHOT_POINTER.parent / "vod-current.json"
            if _env_flag("IPTV_TVG_TYPE_VOD", False)
            else None
        ),
    )
    if guard["held"] and publish_guard.drop_allowed():
        guard["held"] = False
        guard["reason"] = "liberada_por_IPTV_PUBLISH_ALLOW_DROP"
    return guard


def _find_held_report(run_id: str) -> tuple[Path, dict[str, Any]]:
    for path in sorted(REPORTS_DIR.glob(f"*/held-{run_id}.json"), reverse=True):
        payload = read_json_file(path, {})
        if isinstance(payload, dict) and payload.get("run_id") == run_id:
            return path, payload
    raise FileNotFoundError(f"run {run_id} não foi segurado pela trava de queda")


def publish_held(run_id: str, *, post_publish: bool = True) -> dict[str, object]:
    """Publica um run segurado pela trava de queda (AUD-52).

    Reaponta ``current.json`` e a árvore legada pelo caminho verificado do
    ``snapshot-rollback`` (cada hash do manifesto é reconferido), avança o
    ponteiro active do catálogo como o daily faria e roda os derivados do
    ``post_publish.sh``. O publish seguinte leva o run ao host.
    """
    run_id = run_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9-]+", run_id):
        raise ValueError(f"run_id inválido: {run_id!r}")
    held_path, held = _find_held_report(run_id)
    if held.get("status") != "held":
        raise RuntimeError(f"run {run_id} já foi liberado em {held.get('released_at')}")
    result: dict[str, object] = {
        "run_id": run_id,
        "rollback": snapshot_rollback(run_id, apply=True),
    }
    active_pointer = read_json_file(CATALOG_ACTIVE_POINTER, {})
    if isinstance(active_pointer, dict) and active_pointer.get("mode") == "active":
        try:
            result["catalog_cutover"] = catalog_cutover_advance(run_id)
        except Exception as exc:
            feedback(
                f"catalog: avanço do ponteiro active falhou "
                f"({type(exc).__name__}: {exc})",
                level="warn",
            )
            result["catalog_cutover"] = {"status": "failed", "error": str(exc)[:300]}
    held.update(status="released", released_at=now_iso())
    atomic_write_json(held_path, held)
    if post_publish:
        script = ROOT / "tools" / "ci" / "post_publish.sh"
        completed = subprocess.run(
            [str(script)],
            env={**os.environ, "STREAMWORKS_RUN_ID": run_id},
            check=False,
        )
        result["post_publish"] = "ok" if completed.returncode == 0 else "failed"
    result["status"] = "released"
    feedback(f"publish-held: run {run_id} liberado; o publish leva o run ao host")
    return result


def _run_daily_in_workspace(
    run: PipelineRun,
    *,
    validation_preset: str | None = None,
    include_discovery: bool = True,
) -> dict:
    with daily_workspace(run) as (_stage_current, legacy_current):
        report = _daily_refresh_in_run(
            run,
            legacy_current,
            validation_preset=validation_preset,
            include_discovery=include_discovery,
        )
    # O dashboard só é final depois que o diretório legado foi sincronizado e o
    # contexto deixou de apontar ao staging temporário.
    final_stats = build_stats(str(report.get("report_date") or run.started_at[:10]))
    # ``_daily_refresh_in_run`` sempre grava os dois dicionários de duração.
    durations = report["stage_durations_seconds"]
    final_stats["stage_durations_seconds"] = durations
    final_stats["stage_timings"] = report["stage_timings"]
    run_history = _record_stage_durations(run.run_id, durations)
    final_stats["run_history"] = [
        {key: value for key, value in row.items() if key != "source_ranking"}
        for row in run_history[-60:]
    ]
    report["stats"] = final_stats
    report["dashboard"] = str(render_dashboard(final_stats))
    _write_daily_report(report)
    return report


def daily_refresh(
    *, validation_preset: str | None = None, include_discovery: bool = True
) -> dict:
    """Executa e publica um snapshot imutável do pipeline diário completo."""
    active = current_pipeline_run()
    if active is not None:
        return _run_daily_in_workspace(
            active,
            validation_preset=validation_preset,
            include_discovery=include_discovery,
        )
    with pipeline_run() as run:
        try:
            report = _run_daily_in_workspace(
                run,
                validation_preset=validation_preset,
                include_discovery=include_discovery,
            )
        except Exception as exc:
            atomic_write_json(
                REPORTS_DIR / today_str() / "run.json",
                run_metadata(
                    run,
                    status="failed",
                    error=f"{type(exc).__name__}: {str(exc)[:300]}",
                ),
            )
            raise
    # Pós-7/7: instalações já ativadas avançam o ponteiro active para o run
    # recém-publicado. Precisa acontecer fora do ``pipeline_run`` porque o
    # exportador só aceita runs com status ``completed`` no catálogo. Uma
    # recusa mantém o ponteiro anterior e nunca desfaz a publicação legada.
    active_pointer = read_json_file(CATALOG_ACTIVE_POINTER, {})
    if (
        isinstance(active_pointer, dict)
        and active_pointer.get("mode") == "active"
        and report.get("status") != "held"
    ):
        try:
            report["catalog_cutover"] = catalog_cutover_advance(run.run_id)
        except Exception as exc:
            feedback(
                f"catalog: avanço do ponteiro active falhou "
                f"({type(exc).__name__}: {exc})",
                level="warn",
            )
            report["catalog_cutover"] = {
                "status": "failed",
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
            }
        _write_daily_report(report)
    return report


def daily_cli_summary(report: dict[str, object]) -> dict[str, object]:
    """Resumo seguro para a CLI diária, sem listas de fontes ou URLs.

    O relatório completo é um artefato local em ``data/reports`` e pode conter
    metadados de stream. Imprimi-lo no terminal/journal contrariaria a política
    de não propagar URLs privadas. A CLI expõe somente o necessário para
    acompanhar e auditar a publicação.
    """
    stats = report.get("stats")
    metrics = stats.get("metrics", {}) if isinstance(stats, dict) else {}
    snapshot = report.get("snapshot")
    snapshot_summary: dict[str, object] = {}
    if isinstance(snapshot, dict):
        for key in ("run_id", "snapshot", "pointer", "artifacts"):
            value = snapshot.get(key)
            if value is not None:
                snapshot_summary[key] = value
    summary: dict[str, object] = {
        "run_id": str(report.get("run_id", "")),
        "status": str(report.get("status", "")),
        "metrics": metrics if isinstance(metrics, dict) else {},
        "snapshot": snapshot_summary,
    }
    guard = report.get("publication_guard")
    if isinstance(guard, dict):
        summary["publication_guard"] = {
            key: guard[key]
            for key in ("held", "reason", "limit_pct", "published", "variants")
            if key in guard
        }
    return summary


def parse_cli_playlist(input_file: Path) -> None:
    writer = csv.writer(sys.stdout, delimiter="\t")
    writer.writerow(["group", "source", "title", "url"])
    for e in iter_playlist_file(
        input_file,
        SourceSpec(
            input_file.stem, str(input_file), input_file.parent.name, "", "parse"
        ),
    ):
        writer.writerow([e.source_group, e.source, e.title, e.url])


def catalog_stats() -> dict[str, object]:
    """Estatísticas JSON do catálogo local, sem expor URLs privadas."""
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return {"exists": False, "path": str(path), "tables": {}}
    with CatalogStore(path) as catalog:
        tables = (
            "pipeline_runs",
            "sources",
            "streams",
            "stream_variants",
            "stream_origins",
            "validation_results",
            "logo_assets",
            "logo_observations",
        )
        return {
            "exists": True,
            "path": str(path),
            "schema_version": CATALOG_SCHEMA_VERSION,
            "bytes": path.stat().st_size,
            "tables": {
                table: int(
                    catalog.connection.execute(
                        f"SELECT COUNT(*) FROM {table}"
                    ).fetchone()[0]
                )
                for table in tables
            },
        }


def _catalog_snapshot_resolver_keys(url: str) -> list[str]:
    identity = canonicalize_stream_url(url)
    keys = [f"variant:{catalog_variant_fingerprint(url)}"]
    if identity.authorization_fingerprint:
        keys.append(
            f"auth:{identity.authorization_fingerprint}:{sanitize_url(identity.canonical_url)}"
        )
    return keys


def _catalog_snapshot_url_index(snapshot: Path) -> dict[str, str]:
    """Indexa somente URLs efêmeras do snapshot por fingerprint opaco."""
    urls: dict[str, str] = {}
    source = SourceSpec(
        "catalog-url-resolver", str(snapshot), "catalog", "", "snapshot"
    )
    for entry in iter_playlist_file(snapshot, source):
        for fingerprint in _catalog_snapshot_resolver_keys(entry.url):
            previous = urls.get(fingerprint)
            if previous is not None and previous != entry.url:
                raise RuntimeError("fingerprint de variante ambíguo no snapshot")
            urls[fingerprint] = entry.url
    return urls


def _catalog_snapshot_attribute_url_index(snapshot: Path) -> dict[str, dict[str, str]]:
    """Retém em memória somente valores de atributo que são URLs locais."""
    resolved: dict[str, dict[str, str]] = {}
    source = SourceSpec(
        "catalog-url-resolver", str(snapshot), "catalog", "", "snapshot"
    )
    for entry in iter_playlist_file(snapshot, source):
        urls = {
            key: value
            for key, value in entry.attrs.items()
            if (parsed := urlparse(value)).scheme and parsed.netloc
        }
        if not urls:
            continue
        for fingerprint in _catalog_snapshot_resolver_keys(entry.url):
            previous = resolved.setdefault(fingerprint, {})
            if any(
                previous.get(key) not in (None, value) for key, value in urls.items()
            ):
                raise RuntimeError("referência de atributo ambígua no snapshot")
            previous.update(urls)
    return resolved


def _sanitize_m3u_extra_urls(value: str) -> str:
    return _M3U_INLINE_URL.sub(lambda match: sanitize_url(match.group(0)), value)


def _catalog_snapshot_extra_url_index(snapshot: Path) -> dict[str, list[str]]:
    """Mantém somente extras que carregam URL para reidratação efêmera."""
    resolved: dict[str, list[str]] = {}
    source = SourceSpec(
        "catalog-url-resolver", str(snapshot), "catalog", "", "snapshot"
    )
    for entry in iter_playlist_file(snapshot, source):
        extras = [
            value
            for value in entry.extra
            if value.startswith(("#EXTVLCOPT", "#KODIPROP", "#EXTGRP"))
            and _M3U_INLINE_URL.search(value)
        ]
        if not extras:
            continue
        for fingerprint in _catalog_snapshot_resolver_keys(entry.url):
            previous = resolved.setdefault(fingerprint, [])
            if previous and previous != extras:
                raise RuntimeError("referência de extra ambígua no snapshot")
            previous[:] = extras
    return resolved


def _catalog_resolver_key(
    secret_fingerprint: object,
    export_url_ref: object,
    authorization_fingerprint: object,
) -> str:
    """Seleciona a chave opaca que liga uma variante ao snapshot local."""
    auth = str(authorization_fingerprint or "")
    if auth:
        reference = str(export_url_ref).split("#catalog-ref=", 1)[0]
        reference = sanitize_url(canonicalize_stream_url(reference).canonical_url)
        return f"auth:{auth}:{reference}"
    return f"variant:{secret_fingerprint}"


def _catalog_json_list(value: object) -> list[str]:
    try:
        loaded = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    return [str(item) for item in loaded] if isinstance(loaded, list) else []


def _catalog_json_attrs(value: object) -> dict[str, str]:
    try:
        loaded = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return (
        {str(key): str(item) for key, item in loaded.items()}
        if isinstance(loaded, dict)
        else {}
    )


def _catalog_representative_entries(
    catalog: CatalogStore,
    run_id: str,
    urls: dict[str, str],
    attribute_urls: dict[str, dict[str, str]] | None = None,
    extra_urls: dict[str, list[str]] | None = None,
) -> tuple[list[Entry], set[str]]:
    """Reaplica em memória as regras determinísticas de merge e normalize.

    A consulta fornece somente estrutura persistida no catálogo. ``urls`` é o
    resolvedor efêmero do snapshot, usado exclusivamente para preencher o
    campo URL e para o desempate já existente no merge.
    """
    query = """SELECT o.variant_id,o.raw_title,o.raw_attrs_json,o.raw_extra_json,
                  o.raw_source_notes,o.source_group_raw,o.ordinal,
                  s.name AS source_name,s.url_ref AS source_url,
                  v.secret_fingerprint,v.export_url_ref,v.authorization_fingerprint
             FROM validation_results r
             JOIN stream_origins_full o ON o.run_id=r.run_id AND o.variant_id=r.variant_id
             JOIN sources s ON s.source_id=o.source_id
             JOIN stream_variants v ON v.variant_id=o.variant_id
             WHERE o.run_id=?"""

    def source_ids(*patterns: str) -> list[int]:
        where = " OR ".join("url_ref LIKE ?" for _pattern in patterns)
        return [
            int(row[0])
            for row in catalog.connection.execute(
                f"SELECT source_id FROM sources WHERE {where}", patterns
            )
        ]

    def load_rows(selected_sources: list[int] | None = None):
        if selected_sources == []:
            return []
        where = ""
        params: tuple[object, ...] = ()
        if selected_sources is not None:
            where = "AND o.source_id IN ({})".format(
                ",".join("?" for _source_id in selected_sources)
            )
            params = tuple(selected_sources)
        return catalog.connection.execute(
            f"{query} {where} ORDER BY o.origin_id", (run_id, *params)
        ).fetchall()

    # O mesmo run pode registrar observações posteriores (por exemplo, logo)
    # para uma variante já normalizada. Para reexecutar a regra do merge, a
    # proveniência do arquivo raw é a fonte autoritativa quando ela existe;
    # fixtures e catálogos mínimos sem caminho raw continuam suportados.
    # Uma origem materializada por ``normalize_playlist`` representa a decisão
    # já publicada. O marcador ``catalog-normalized:`` é explícito; o sufixo
    # master.m3u preserva compatibilidade com a primeira versão do registro.
    rows = load_rows(source_ids(f"catalog-normalized-rendered://{run_id}"))
    if not rows:
        rows = load_rows(
            source_ids(f"catalog-normalized://{run_id}", "%/current/master.m3u")
        )
    if not rows:
        rows = load_rows()
    expected = {
        _catalog_resolver_key(
            row["secret_fingerprint"],
            row["export_url_ref"],
            row["authorization_fingerprint"],
        )
        for row in catalog.connection.execute(
            """SELECT v.secret_fingerprint,v.export_url_ref,v.authorization_fingerprint FROM validation_results r
                 JOIN stream_variants v ON v.variant_id=r.variant_id
                 WHERE r.run_id=?""",
            (run_id,),
        ).fetchall()
    }
    missing_urls = expected - set(urls)
    if missing_urls:
        raise RuntimeError(
            f"reidratação de URL incompleta: missing_refs={len(missing_urls)}"
        )
    if not expected:
        raise ValueError("run_id sem validações de catálogo")

    origin_filters = load_filters()
    candidates: dict[str, tuple[tuple[object, ...], Entry, str]] = {}
    for row in rows:
        fingerprint = _catalog_resolver_key(
            row["secret_fingerprint"],
            row["export_url_ref"],
            row["authorization_fingerprint"],
        )
        # ``rows`` só traz variantes validadas neste run, e todas já passaram
        # pela checagem ``missing_urls`` acima: a URL local exata existe.
        url = urls[fingerprint]
        attrs = _catalog_json_attrs(row["raw_attrs_json"])
        stored_attrs = dict(attrs)
        resolved_attrs = (attribute_urls or {}).get(fingerprint, {})
        attrs.update(resolved_attrs)
        title_rendered = attrs.pop("_catalog_title_rendered", "") == "1"
        catalog_extinf = attrs.pop("_catalog_extinf", "")
        for key, value in resolved_attrs.items():
            stored_value = stored_attrs.get(key)
            if catalog_extinf and stored_value and stored_value != value:
                catalog_extinf = catalog_extinf.replace(
                    f'{key}="{escape_attr(stored_value)}"',
                    f'{key}="{escape_attr(value)}"',
                )
        extra = _catalog_json_list(row["raw_extra_json"])
        for original in (extra_urls or {}).get(fingerprint, []):
            sanitized = _sanitize_m3u_extra_urls(original)
            for index, stored in enumerate(extra):
                if stored == sanitized:
                    extra[index] = original
                    break
        entry = Entry(
            source=attrs.get("iptv-source") or str(row["source_name"]),
            source_url=str(row["source_url"]),
            source_group=attrs.get("iptv-group") or str(row["source_group_raw"]),
            source_notes=attrs.get("iptv-notes") or str(row["raw_source_notes"]),
            url=url,
            title=str(row["raw_title"]),
            attrs=attrs,
            extra=extra,
            title_rendered=title_rendered,
            catalog_extinf=catalog_extinf,
        )
        identity_key = canonicalize_stream_url(url).cache_key
        rank: tuple[object, ...] = (
            -(len(entry.attrs) + len(entry.extra)),
            entry.source.casefold(),
            entry.title.casefold(),
            entry.url,
            int(row["ordinal"]),
        )
        candidate_previous = candidates.get(identity_key)
        if candidate_previous is None or _prefer_origin(
            entry, candidate_previous[1], rank < candidate_previous[0], origin_filters
        ):
            candidates[identity_key] = (rank, entry, fingerprint)

    represented = {fingerprint for _rank, _entry, fingerprint in candidates.values()}
    absent = expected - represented
    if absent:
        raise RuntimeError(
            f"catálogo sem proveniência exportável: missing_refs={len(absent)}"
        )

    # Espelha normalize_playlist: defaults de atributos e extras aceitos. O
    # dedupe canônico já aconteceu acima: ``candidates`` usa a mesma chave
    # canônica e guarda só o representante estável de menor ``rank`` (o
    # antigo ``setdefault`` dependia da ordem das variantes no SQLite e podia
    # descartar uma origem estruturalmente mais completa).
    entries: list[Entry] = []
    for _rank, entry, _fingerprint in candidates.values():
        entry.attrs.setdefault("group-title", entry.source_group or "sem-grupo")
        entry.attrs.setdefault("tvg-name", entry.title)
        entry.extra = [
            value
            for value in entry.extra
            if value.startswith("#EXTVLCOPT") or value.startswith("#KODIPROP")
        ]
        entries.append(entry)
    entries.sort(
        key=lambda entry: (
            entry.source_group,
            entry.source,
            entry.title.lower(),
            entry.url,
        )
    )
    return entries, expected


def catalog_export_candidate(
    run_id: str, *, snapshot_dir: Path | None = None
) -> dict[str, object]:
    """Gera M3U diretamente do catálogo, reidratando apenas URLs locais."""
    run_id = run_id.strip()
    if not run_id:
        raise ValueError("run_id obrigatório")
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        raise FileNotFoundError("catalog.db inexistente")
    snapshot_dir = snapshot_dir or (SNAPSHOTS_DIR / run_id)
    source = snapshot_dir / "normalized.m3u"
    if not source.is_file():
        raise FileNotFoundError(
            f"snapshot normalizado inexistente para run_id: {run_id}"
        )
    url_index = _catalog_snapshot_url_index(source)
    attribute_urls = _catalog_snapshot_attribute_url_index(source)
    extra_urls = _catalog_snapshot_extra_url_index(source)
    with CatalogStore(path) as catalog:
        run = catalog.connection.execute(
            "SELECT run_id FROM pipeline_runs WHERE run_id=? AND status='completed'",
            (run_id,),
        ).fetchone()
        if run is None:
            raise ValueError("run_id não concluído no catálogo")
        entries, expected = _catalog_representative_entries(
            catalog, run_id, url_index, attribute_urls, extra_urls
        )
    output_dir = CANDIDATES_DIR / run_id
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / "normalized.m3u"
    write_playlist(
        output,
        entries,
        "IPTV Normalized",
        "Lista organizada com nomes ricos e filtros aplicados",
        rich_titles=True,
    )
    manifest = {
        "run_id": run_id,
        "status": "candidate",
        "source_snapshot": str(snapshot_dir),
        "output": str(output),
        "validated_variants": len(expected),
        "entries": len(entries),
        "exporter": "catalog-direct-v3",
        "sha256": file_sha256(output),
    }
    atomic_write_json(output_dir / "manifest.json", manifest)
    return manifest


def catalog_backfill_structure(run_id: str) -> dict[str, object]:
    """Preenche detalhes v3 a partir de raw local já associado ao ``run_id``.

    É uma recuperação explícita para dados criados antes de v3. O snapshot não
    participa: assim, a composição do candidato segue sendo inteiramente do
    catálogo e o snapshot permanece apenas como resolvedor efêmero de URLs.
    """
    run_id = run_id.strip()
    if not run_id:
        raise ValueError("run_id obrigatório")
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        raise FileNotFoundError("catalog.db inexistente")
    raw_root = RAW_DIR.resolve()
    scanned = updated = missing_files = rejected_paths = 0
    with CatalogStore(path) as catalog:
        run_row = catalog.connection.execute(
            "SELECT started_at,config_hash FROM pipeline_runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if run_row is None:
            raise ValueError("run_id inexistente no catálogo")
        run = PipelineRun(
            run_id, str(run_row["started_at"]), str(run_row["config_hash"])
        )
        rows = catalog.connection.execute(
            "SELECT DISTINCT raw_path FROM source_fetches WHERE run_id=? AND raw_path != ''",
            (run_id,),
        ).fetchall()
        with catalog.transaction():
            for row in rows:
                raw_path = Path(str(row["raw_path"]))
                try:
                    resolved = raw_path.resolve(strict=True)
                except OSError:
                    missing_files += 1
                    continue
                if not resolved.is_relative_to(raw_root):
                    rejected_paths += 1
                    continue
                source = SourceSpec(
                    resolved.stem,
                    str(resolved),
                    resolved.parent.name,
                    "raw download",
                    "fetch",
                )
                for ordinal, entry in enumerate(
                    iter_playlist_file(resolved, source), 1
                ):
                    scanned += 1
                    updated += int(
                        catalog.backfill_origin_structure(run, entry, ordinal)
                    )
    return {
        "run_id": run_id,
        "status": "backfilled",
        "raw_files": len(rows),
        "entries_scanned": scanned,
        "origins_updated": updated,
        "missing_files": missing_files,
        "rejected_paths": rejected_paths,
    }


def catalog_backfill_legacy_structure(
    run_id: str, *, snapshot_dir: Path | None = None
) -> dict[str, object]:
    """Migra metadados de snapshot de um run anterior ao schema v3.

    Esta recuperação é deliberada e única: só estrutura saneada (título,
    atributos e extras permitidos) passa ao catálogo. As URLs nunca são
    gravadas; o exportador direto continuará a reidratá-las por fingerprint.
    """
    run_id = run_id.strip()
    snapshot_dir = snapshot_dir or (SNAPSHOTS_DIR / run_id)
    snapshot = snapshot_dir / "normalized.m3u"
    if not snapshot.is_file():
        raise FileNotFoundError("snapshot normalizado inexistente para run_id")
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        raise FileNotFoundError("catalog.db inexistente")
    updated = entries = 0
    with CatalogStore(path) as catalog:
        run_row = catalog.connection.execute(
            "SELECT started_at,config_hash FROM pipeline_runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if run_row is None:
            raise ValueError("run_id inexistente no catálogo")
        run = PipelineRun(
            run_id, str(run_row["started_at"]), str(run_row["config_hash"])
        )
        source = SourceSpec(
            "catalog-legacy-backfill", str(snapshot), "catalog", "", "snapshot"
        )
        with catalog.transaction():
            for entry in iter_playlist_file(snapshot, source):
                entries += 1
                updated += catalog.backfill_variant_structure(run, entry)
    return {
        "run_id": run_id,
        "status": "legacy_structure_backfilled",
        "snapshot_entries": entries,
        "origins_updated": updated,
    }


def _playlist_semantic_counter(path: Path) -> collections.Counter[str]:
    """Impressões opacas dos contratos M3U, sem reter URLs no relatório."""
    rows: collections.Counter[str] = collections.Counter()
    source = SourceSpec("compare", str(path), "compare", "catalog-compare", "snapshot")
    for entry in iter_playlist_file(path, source):
        payload = {
            "variant": catalog_variant_fingerprint(entry.url),
            "title": entry.title,
            "attrs": dict(sorted(entry.attrs.items())),
            "extra": [
                value
                for value in entry.extra
                if value.startswith(("#EXTVLCOPT", "#KODIPROP", "#EXTGRP"))
            ],
        }
        digest = hashlib.sha256(
            json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        rows[digest] += 1
    return rows


def catalog_compare_candidate(
    run_id: str, *, snapshot_dir: Path | None = None
) -> dict[str, object]:
    """Compara o candidato ao snapshot sem expor URLs ou diferenças brutas."""
    run_id = run_id.strip()
    snapshot_dir = snapshot_dir or (SNAPSHOTS_DIR / run_id)
    source = snapshot_dir / "normalized.m3u"
    candidate = CANDIDATES_DIR / run_id / "normalized.m3u"
    if not source.is_file() or not candidate.is_file():
        raise FileNotFoundError("snapshot ou candidato normalizado inexistente")
    source_rows = _playlist_semantic_counter(source)
    candidate_rows = _playlist_semantic_counter(candidate)
    missing = source_rows - candidate_rows
    unexpected = candidate_rows - source_rows
    report: dict[str, object] = {
        "run_id": run_id,
        "status": "accepted" if not missing and not unexpected else "rejected",
        "source_entries": sum(source_rows.values()),
        "candidate_entries": sum(candidate_rows.values()),
        "missing_entries": sum(missing.values()),
        "unexpected_entries": sum(unexpected.values()),
        "source_contracts": len(source_rows),
        "candidate_contracts": len(candidate_rows),
        "policy": "exact_normalized_m3u_contract_v1",
    }
    atomic_write_json(CANDIDATES_DIR / run_id / "compare.json", report)
    return report


def catalog_promote(
    run_id: str,
    *,
    required_runs: int = 7,
    gate: dict[str, object] | None = None,
    verify: dict[str, object] | None = None,
) -> dict[str, object]:
    """Promove somente um candidato já aprovado, por ponteiro atômico."""
    gate = gate or catalog_cutover_status(required_runs)
    verify = verify or catalog_verify()
    candidate_dir = CANDIDATES_DIR / run_id
    try:
        compare = json.loads(
            (candidate_dir / "compare.json").read_text(encoding="utf-8")
        )
        manifest = json.loads(
            (candidate_dir / "manifest.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise FileNotFoundError("candidato ou comparação inexistente") from exc
    if not gate.get("ready") or not verify.get("snapshot_valid"):
        raise RuntimeError("gate de cutover ou snapshot não aprovado")
    if compare.get("status") != "accepted" or manifest.get("run_id") != run_id:
        raise RuntimeError("candidato não aprovado")
    previous = (
        read_json_file(CATALOG_PROMOTION_POINTER, {})
        if CATALOG_PROMOTION_POINTER.exists()
        else {}
    )
    payload = {
        "run_id": run_id,
        "status": "promoted",
        "mode": "candidate",
        "candidate": str(candidate_dir),
        "candidate_sha256": manifest.get("sha256", ""),
        "previous_run_id": previous.get("run_id", ""),
        "rollback": str(CATALOG_PROMOTION_POINTER),
    }
    atomic_write_json(CATALOG_PROMOTION_POINTER, payload)
    return payload


def _catalog_candidate_approved(
    run_id: str,
) -> tuple[dict[str, object], dict[str, object]]:
    """Lê a evidência local de candidato sem aceitar caminhos arbitrários."""
    candidate_dir = CANDIDATES_DIR / run_id
    try:
        compare = json.loads(
            (candidate_dir / "compare.json").read_text(encoding="utf-8")
        )
        manifest = json.loads(
            (candidate_dir / "manifest.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise FileNotFoundError("candidato ou comparação inexistente") from exc
    if (
        not isinstance(compare, dict)
        or not isinstance(manifest, dict)
        or compare.get("run_id") != run_id
        or manifest.get("run_id") != run_id
        or compare.get("status") != "accepted"
        or manifest.get("exporter") != "catalog-direct-v3"
        or not (candidate_dir / "normalized.m3u").is_file()
    ):
        raise RuntimeError("candidato não aprovado")
    return compare, manifest


def catalog_activate(
    run_id: str,
    *,
    required_runs: int = 7,
    gate: dict[str, object] | None = None,
    verify: dict[str, object] | None = None,
) -> dict[str, object]:
    """Ativa um candidato já promovido, mantendo a saída legada como rollback.

    A troca é somente do ponteiro explícito de consumidores opt-in; a árvore
    legada ``playlists/current`` continua intacta durante a release de
    compatibilidade. Qualquer pré-condição ausente recusa a ativação.
    """
    run_id = run_id.strip()
    gate = gate or catalog_cutover_status(required_runs)
    verify = verify or catalog_verify()
    _compare, manifest = _catalog_candidate_approved(run_id)
    try:
        promotion = json.loads(CATALOG_PROMOTION_POINTER.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise FileNotFoundError(
            "catalog-promotion.json inexistente ou inválido"
        ) from exc
    if (
        not gate.get("ready")
        or not verify.get("snapshot_valid")
        or not isinstance(promotion, dict)
        or promotion.get("run_id") != run_id
        or promotion.get("status") != "promoted"
        or promotion.get("candidate_sha256") != manifest.get("sha256")
    ):
        raise RuntimeError("pré-condições de active não aprovadas")
    previous = (
        read_json_file(CATALOG_ACTIVE_POINTER, {})
        if CATALOG_ACTIVE_POINTER.exists()
        else {}
    )
    # Um único rollback é suficiente para a operação atômica. Copiar o
    # previous_pointer anterior aqui criava uma lista ligada sem limite,
    # fazendo a poda de snapshots proteger todo o histórico para sempre.
    if isinstance(previous, dict):
        previous = {
            key: value for key, value in previous.items() if key != "previous_pointer"
        }
    payload = {
        "run_id": run_id,
        "status": "active",
        "mode": "active",
        "candidate": str(CANDIDATES_DIR / run_id),
        "candidate_sha256": manifest.get("sha256", ""),
        "legacy_snapshot_pointer": str(CURRENT_SNAPSHOT_POINTER),
        "previous_pointer": previous if isinstance(previous, dict) else {},
    }
    atomic_write_json(CATALOG_ACTIVE_POINTER, payload)
    return {key: value for key, value in payload.items() if key != "previous_pointer"}


def catalog_active_status() -> dict[str, object]:
    """Verifica se o ponteiro active ainda referencia uma promoção válida."""
    if not CATALOG_ACTIVE_POINTER.exists():
        return {"ready": False, "mode": "shadow", "reason": "active_pointer_missing"}
    try:
        active = json.loads(CATALOG_ACTIVE_POINTER.read_text(encoding="utf-8"))
        if not isinstance(active, dict) or active.get("mode") != "active":
            return {
                "ready": False,
                "mode": "shadow",
                "reason": "active_pointer_invalid",
            }
        run_id = str(active.get("run_id", ""))
        _compare, manifest = _catalog_candidate_approved(run_id)
        promotion = json.loads(CATALOG_PROMOTION_POINTER.read_text(encoding="utf-8"))
        verify = catalog_verify()
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError, FileNotFoundError):
        return {"ready": False, "mode": "shadow", "reason": "active_evidence_invalid"}
    ready = (
        isinstance(promotion, dict)
        and promotion.get("run_id") == run_id
        and promotion.get("status") == "promoted"
        and promotion.get("candidate_sha256") == manifest.get("sha256")
        and active.get("candidate_sha256") == manifest.get("sha256")
        and bool(verify.get("snapshot_valid"))
    )
    return {
        "ready": ready,
        "mode": "active" if ready else "shadow",
        "run_id": run_id,
        "reason": "active_ready" if ready else "active_evidence_invalid",
    }


def catalog_rollback() -> dict[str, object]:
    """Restaura atomicamente o ponteiro active anterior, sem apagar evidência."""
    if not CATALOG_ACTIVE_POINTER.exists():
        raise FileNotFoundError("ponteiro active inexistente")
    try:
        active = json.loads(CATALOG_ACTIVE_POINTER.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("ponteiro active inválido") from exc
    if not isinstance(active, dict):
        raise RuntimeError("ponteiro active inválido")
    previous = active.get("previous_pointer")
    if isinstance(previous, dict) and previous:
        restored = previous
    else:
        restored = {
            "status": "rolled_back",
            "mode": "shadow",
            "previous_active_run_id": active.get("run_id", ""),
            "legacy_snapshot_pointer": str(CURRENT_SNAPSHOT_POINTER),
        }
    atomic_write_json(CATALOG_ACTIVE_POINTER, restored)
    return {
        "status": "rolled_back",
        "mode": str(restored.get("mode", "shadow")),
        "run_id": str(restored.get("run_id", "")),
    }


def catalog_cutover_advance(
    run_id: str, *, required_runs: int = 7
) -> dict[str, object]:
    """Avança o ponteiro active para um run recém-publicado (operação pós-7/7).

    Reexecuta a cadeia completa de evidência — export direto do catálogo,
    comparação semântica, promoção e ativação — para o novo ``run_id``. Cada
    etapa mantém seus próprios gates; qualquer recusa deixa o ponteiro
    anterior intacto (o chamador decide se a falha é fatal).
    """
    run_id = run_id.strip()
    if not run_id:
        raise ValueError("run_id obrigatório")
    export = catalog_export_candidate(run_id)
    compare = catalog_compare_candidate(run_id)
    if compare.get("status") != "accepted":
        raise RuntimeError(
            f"comparação do candidato rejeitada para run {run_id}: "
            f"faltando={compare.get('missing_entries')} "
            f"inesperados={compare.get('unexpected_entries')}"
        )
    gate = catalog_cutover_status(required_runs)
    verify = catalog_verify()
    catalog_promote(run_id, required_runs=required_runs, gate=gate, verify=verify)
    active = catalog_activate(
        run_id, required_runs=required_runs, gate=gate, verify=verify
    )
    feedback(f"catalog: ponteiro active avançou para run {run_id}")
    return {
        "run_id": run_id,
        "status": "advanced",
        "entries": export.get("entries"),
        "candidate_sha256": active.get("candidate_sha256", ""),
    }


def catalog_stability_stats(runs: int = 6) -> dict[str, object]:
    """Resume estabilidade das variantes nos últimos ``runs`` runs completos.

    ``tracked`` são variantes presentes em todos os runs da janela;
    ``always_ok``/``persistent_dead`` nunca mudaram de estado; ``flapping`` é
    o resto (mudou ao menos uma vez). Números para o painel de operações —
    hoje só existem enterrados no catalog.db.
    """
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return {}
    with CatalogStore(path) as catalog:
        window = [
            str(row[0])
            for row in catalog.connection.execute(
                "SELECT run_id FROM pipeline_runs WHERE status='completed' "
                "AND EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=pipeline_runs.run_id) "
                "ORDER BY started_at DESC LIMIT ?",
                (max(1, runs),),
            ).fetchall()
        ]
        if not window:
            return {}
        placeholders = ",".join("?" for _ in window)
        row = catalog.connection.execute(
            f"""
            WITH per_variant AS (
              SELECT variant_id,
                     COUNT(*) AS runs_seen,
                     SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS ok_runs
              FROM validation_results
              WHERE run_id IN ({placeholders})
              GROUP BY variant_id
            )
            SELECT COUNT(*),
                   SUM(CASE WHEN ok_runs = runs_seen THEN 1 ELSE 0 END),
                   SUM(CASE WHEN ok_runs = 0 THEN 1 ELSE 0 END)
            FROM per_variant WHERE runs_seen = ?
            """,
            (*window, len(window)),
        ).fetchone()
    tracked = int(row[0] or 0)
    always_ok = int(row[1] or 0)
    persistent_dead = int(row[2] or 0)
    flapping = tracked - always_ok - persistent_dead
    return {
        "runs": len(window),
        "tracked": tracked,
        "always_ok": always_ok,
        "persistent_dead": persistent_dead,
        "flapping": flapping,
        "flip_rate_pct": round(flapping * 100.0 / tracked, 2) if tracked else 0.0,
    }


def catalog_verify(*, deep: bool = False) -> dict[str, object]:
    """Verifica o catálogo; a auditoria profunda é sempre opt-in."""
    path = DATA_DIR / "catalog.db"
    started = time.monotonic()
    if path.exists():
        # A verificação explícita vem antes das estatísticas para evitar dois
        # quick_check consecutivos em catálogos grandes.
        with CatalogStore(
            path,
            check_integrity=False,
            migrate_schema=False,
        ) as catalog:
            if deep:
                feedback("catalog-verify: iniciando integrity_check profundo")
                last_progress = [started]

                def report_integrity_progress() -> int:
                    now = time.monotonic()
                    if now - last_progress[0] >= 60:
                        elapsed = int(now - started)
                        feedback(
                            "catalog-verify: integrity_check em andamento "
                            f"elapsed={elapsed}s"
                        )
                        last_progress[0] = now
                    return 0

                catalog.verify_integrity(progress=report_integrity_progress)
            else:
                catalog.verify_quick_integrity()
    stats = catalog_stats()
    integrity_mode = "deep" if deep else "quick"
    pointer_ok = False
    if CURRENT_SNAPSHOT_POINTER.exists():
        try:
            pointer = json.loads(CURRENT_SNAPSHOT_POINTER.read_text(encoding="utf-8"))
            snapshot = Path(str(pointer.get("snapshot", "")))
            manifest = json.loads(
                (snapshot / "manifest.json").read_text(encoding="utf-8")
            )
            pointer_ok = snapshot.is_dir() and manifest.get("run_id") == pointer.get(
                "run_id"
            )
        except (AttributeError, OSError, TypeError, ValueError, json.JSONDecodeError):
            # AttributeError: ponteiro JSON válido mas não-objeto ("[]").
            pointer_ok = False
    return {
        "catalog": stats,
        "integrity_mode": integrity_mode,
        "integrity_duration_seconds": round(time.monotonic() - started, 3),
        "snapshot_pointer": str(CURRENT_SNAPSHOT_POINTER),
        "snapshot_valid": pointer_ok,
    }


def catalog_compact(*, dry_run: bool = True) -> dict[str, object]:
    """Compacta apenas por ação explícita; nunca no caminho diário."""
    path = DATA_DIR / "catalog.db"
    before = path.stat().st_size if path.exists() else 0
    if dry_run or not path.exists():
        return {
            "path": str(path),
            "dry_run": dry_run,
            "before_bytes": before,
            "after_bytes": before,
        }
    with CatalogStore(path) as catalog:
        catalog.connection.execute("VACUUM")
    after = path.stat().st_size
    return {
        "path": str(path),
        "dry_run": False,
        "before_bytes": before,
        "after_bytes": after,
    }


# D2: tabelas por run que crescem sem teto. ``validation_results`` fica de
_PRUNABLE_RUN_TABLES = ("stream_origins", "logo_observations")
# ``channel_resolutions`` só é lida para o run publicado (metadados de
# consumidor) e para a cópia incremental a partir do run anterior; a série do
# F6 não a usa. Com a janela de 10 runs ocupava 9,2 GB de 31 GB em 2026-10-17
# e deixava o catalog.db acima do orçamento mesmo depois da poda.
_RESOLUTION_RUN_TABLES = ("channel_resolutions",)


def _prune_orphan_streams(
    connection: sqlite3.Connection,
    windows: Sequence[tuple[str, Sequence[str]]],
    *,
    apply: bool,
) -> dict[str, int]:
    """AUD-24: variantes e streams sem nenhum fato por run na janela.

    A poda por run nunca tocava ``streams`` nem ``stream_variants``: em
    2026-12-11 eram 7,19 M variantes, 2,49 M delas sem origem, validação,
    resolução ou logo em run algum. O merge carrega as duas tabelas inteiras
    na memória (``catalog_identity``) a cada run. Uma URL que volta depois
    da janela ganha ids novos, como uma URL nunca vista.
    """
    connection.execute("DROP TABLE IF EXISTS temp.live_variants")
    connection.execute(
        "CREATE TEMP TABLE live_variants(variant_id INTEGER PRIMARY KEY)"
    )
    try:
        for table, run_ids in windows:
            placeholders = ",".join("?" for _ in run_ids) or "''"
            connection.execute(
                "INSERT OR IGNORE INTO temp.live_variants "  # noqa: S608 - nome fixo
                f"SELECT variant_id FROM {table} WHERE run_id IN ({placeholders})",
                list(run_ids),
            )
        if apply:
            variants = connection.execute(
                "DELETE FROM stream_variants WHERE variant_id NOT IN "
                "(SELECT variant_id FROM temp.live_variants)"
            ).rowcount
            streams = connection.execute(
                "DELETE FROM streams WHERE NOT EXISTS (SELECT 1 FROM stream_variants v "
                "WHERE v.stream_id=streams.stream_id)"
            ).rowcount
        else:
            variants = connection.execute(
                "SELECT COUNT(*) FROM stream_variants WHERE variant_id NOT IN "
                "(SELECT variant_id FROM temp.live_variants)"
            ).fetchone()[0]
            streams = connection.execute(
                "SELECT COUNT(*) FROM streams s WHERE NOT EXISTS ("
                "SELECT 1 FROM stream_variants v JOIN temp.live_variants l "
                "USING(variant_id) WHERE v.stream_id=s.stream_id)"
            ).fetchone()[0]
    finally:
        connection.execute("DROP TABLE IF EXISTS temp.live_variants")
    return {"stream_variants": max(0, int(variants)), "streams": max(0, int(streams))}


def catalog_prune(
    *,
    keep_runs: int = 10,
    history_runs: int = 60,
    resolution_runs: int = 3,
    dry_run: bool = True,
) -> dict[str, object]:
    """D2: remove fatos por run fora da janela e recupera espaço.

    ``stream_origins`` sozinho tinha 4,95 M linhas para 31 runs e nenhum
    comando removia linha alguma — ``catalog-compact`` só fazia ``VACUUM``.
    """
    keep_runs = max(1, keep_runs)
    # A série longa continua disponível para F6/cutover, mas deixa de crescer
    # indefinidamente. Sessenta runs cobrem trinta dias com as duas rodadas
    # diárias atuais.
    history_runs = max(keep_runs, history_runs)
    # source_reliability e catalog-cutover-status leem stream_origins; abaixo de
    # 7 runs a série de F6 e a evidência de promoção ficam curtas.
    warning = "janela abaixo de 7 runs encurta F6 e o cutover" if keep_runs < 7 else ""
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return {
            "path": str(path),
            "dry_run": dry_run,
            "keep_runs": keep_runs,
            "history_runs": history_runs,
            "resolution_runs": resolution_runs,
            "reason": "catalog_missing",
            "deleted": {},
            "warning": warning,
        }
    before = path.stat().st_size
    with CatalogStore(path) as catalog:
        # Apenas runs completos alimentam confiabilidade/cutover. Fatos de um
        # run interrompido podem ter centenas de milhares de origens parciais e
        # jamais devem roubar espaço da janela útil.
        substantive_sql = (
            "SELECT p.run_id FROM pipeline_runs p "
            "WHERE p.status='completed' AND ("
            "EXISTS (SELECT 1 FROM stream_origins o WHERE o.run_id=p.run_id) OR "
            "EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=p.run_id)) "
            "ORDER BY p.started_at DESC LIMIT ?"
        )
        keep = [
            str(row[0])
            for row in catalog.connection.execute(substantive_sql, (keep_runs,))
        ]
        keep_history = [
            str(row[0])
            for row in catalog.connection.execute(substantive_sql, (history_runs,))
        ]
        substantive_runs = int(
            catalog.connection.execute(
                "SELECT COUNT(*) FROM pipeline_runs p WHERE p.status='completed' "
                "AND (EXISTS (SELECT 1 FROM stream_origins o WHERE o.run_id=p.run_id) "
                "OR EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=p.run_id))"
            ).fetchone()[0]
        )
        incomplete_runs = int(
            catalog.connection.execute(
                "SELECT COUNT(*) FROM pipeline_runs WHERE status<>'completed'"
            ).fetchone()[0]
        )
        total_runs = int(
            catalog.connection.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[
                0
            ]
        )
        keep_resolutions = sorted(
            set(keep[: max(1, resolution_runs)]) | _pointer_run_ids()
        )
        # A série longa é de canais: quem a lê descarta os runs VOD (AUD-08).
        # Cinco deles somavam 6 de 13 milhões de validações em 2026-12-27 e
        # seguravam as variantes que o merge carrega inteiras na memória.
        old_vod = set(_vod_run_ids()) - set(keep)
        keep_validations = [run for run in keep_history if run not in old_vod]
        history_windows = {
            "validation_results": keep_validations,
            "source_fetches": keep_history,
        }
        placeholders = ",".join("?" for _ in keep) or "''"
        resolution_placeholders = ",".join("?" for _ in keep_resolutions) or "''"
        deleted: dict[str, int] = {}
        for table in _PRUNABLE_RUN_TABLES:
            count = int(
                catalog.connection.execute(
                    f"SELECT COUNT(*) FROM {table} "  # noqa: S608 - nome fixo
                    f"WHERE run_id NOT IN ({placeholders})",
                    keep,
                ).fetchone()[0]
            )
            deleted[table] = count
        for table in _RESOLUTION_RUN_TABLES:
            count = int(
                catalog.connection.execute(
                    f"SELECT COUNT(*) FROM {table} "  # noqa: S608 - nome fixo
                    f"WHERE run_id NOT IN ({resolution_placeholders})",
                    keep_resolutions,
                ).fetchone()[0]
            )
            deleted[table] = count
        for table, run_ids in history_windows.items():
            history_placeholders = ",".join("?" for _ in run_ids) or "''"
            count = int(
                catalog.connection.execute(
                    f"SELECT COUNT(*) FROM {table} "  # noqa: S608 - nome fixo
                    f"WHERE run_id NOT IN ({history_placeholders})",
                    run_ids,
                ).fetchone()[0]
            )
            deleted[table] = count
        variant_windows = [
            *((table, keep) for table in _PRUNABLE_RUN_TABLES),
            *((table, keep_resolutions) for table in _RESOLUTION_RUN_TABLES),
            ("validation_results", keep_validations),
        ]
        if dry_run:
            deleted.update(
                _prune_orphan_streams(catalog.connection, variant_windows, apply=False)
            )
            return {
                "path": str(path),
                "dry_run": True,
                "keep_runs": keep_runs,
                "history_runs": history_runs,
                "resolution_runs": resolution_runs,
                "total_runs": total_runs,
                "pruned_runs": max(0, total_runs - len(keep)),
                "incomplete_runs": incomplete_runs,
                "substantive_runs": substantive_runs,
                "deleted": deleted,
                "before_bytes": before,
                "after_bytes": before,
                "warning": warning,
            }
        # Apagar uma variante faz o SQLite procurar referências em tabelas sem
        # índice por ``variant_id``: 14 mil por dia passavam, milhões levariam
        # horas. A poda só apaga o que não tem fato na janela, então a
        # conferência é redundante; esta conexão termina aqui.
        catalog.connection.execute("PRAGMA foreign_keys=OFF")
        with catalog.transaction():
            for table in _PRUNABLE_RUN_TABLES:
                catalog.connection.execute(
                    f"DELETE FROM {table} "  # noqa: S608 - nome fixo
                    f"WHERE run_id NOT IN ({placeholders})",
                    keep,
                )
            for table in _RESOLUTION_RUN_TABLES:
                catalog.connection.execute(
                    f"DELETE FROM {table} "  # noqa: S608 - nome fixo
                    f"WHERE run_id NOT IN ({resolution_placeholders})",
                    keep_resolutions,
                )
            for table, run_ids in history_windows.items():
                history_placeholders = ",".join("?" for _ in run_ids) or "''"
                catalog.connection.execute(
                    f"DELETE FROM {table} "  # noqa: S608 - nome fixo
                    f"WHERE run_id NOT IN ({history_placeholders})",
                    run_ids,
                )
            orphan_payloads = catalog.connection.execute(
                """DELETE FROM origin_payloads
                    WHERE NOT EXISTS (
                      SELECT 1 FROM stream_origins o
                       WHERE o.payload_id=origin_payloads.payload_id
                    )"""
            )
            deleted["origin_payloads"] = max(0, orphan_payloads.rowcount)
            deleted.update(
                _prune_orphan_streams(catalog.connection, variant_windows, apply=True)
            )
        catalog.connection.execute("VACUUM")
    after = path.stat().st_size
    return {
        "path": str(path),
        "dry_run": False,
        "keep_runs": keep_runs,
        "history_runs": history_runs,
        "resolution_runs": resolution_runs,
        "total_runs": total_runs,
        "pruned_runs": max(0, total_runs - len(keep)),
        "incomplete_runs": incomplete_runs,
        "substantive_runs": substantive_runs,
        "deleted": deleted,
        "before_bytes": before,
        "after_bytes": after,
        "warning": warning,
    }


def runs_list(limit: int = 20) -> list[dict[str, object]]:
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return []
    with CatalogStore(path) as catalog:
        rows = catalog.connection.execute(
            "SELECT run_id,started_at,finished_at,status,config_hash FROM pipeline_runs ORDER BY started_at DESC LIMIT ?",
            (max(1, limit),),
        ).fetchall()
        return [dict(row) for row in rows]


def catalog_cutover_status(required_runs: int = 7) -> dict[str, object]:
    """Evidência para promoção futura; nunca altera o exportador neste estágio."""
    required_runs = max(1, required_runs)
    path = DATA_DIR / "catalog.db"
    if not path.exists():
        return {
            "ready": False,
            "required_runs": required_runs,
            "consistent_runs": 0,
            "reason": "catalog_missing",
        }
    with CatalogStore(path) as catalog:
        rows = catalog.connection.execute(
            """WITH recent AS (
                   SELECT r.run_id,r.started_at
                     FROM pipeline_runs r
                    WHERE r.status='completed'
                      AND EXISTS (SELECT 1 FROM stream_origins o WHERE o.run_id=r.run_id)
                      AND EXISTS (SELECT 1 FROM validation_results v WHERE v.run_id=r.run_id)
                    ORDER BY r.started_at DESC
                    LIMIT ?
                 )
                 SELECT r.run_id,
                        (SELECT COUNT(DISTINCT variant_id) FROM stream_origins o WHERE o.run_id=r.run_id) AS origins,
                        (SELECT COUNT(DISTINCT variant_id) FROM validation_results v WHERE v.run_id=r.run_id) AS validations
                   FROM recent r
                  ORDER BY r.started_at DESC""",
            (required_runs,),
        ).fetchall()
    consistent = [dict(row) for row in rows]
    return {
        "ready": len(consistent) >= required_runs,
        "required_runs": required_runs,
        "consistent_runs": len(consistent),
        "runs": consistent,
        "mode": str(
            read_json_file(CATALOG_ACTIVE_POINTER, {}).get("mode")
            or os.environ.get("IPTV_CATALOG_MODE", "shadow")
        ),
        "reason": "enough_consistent_shadow_runs"
        if len(consistent) >= required_runs
        else "shadow_evidence_incomplete",
    }


def classify_sources(*, as_json: bool) -> dict[str, Any] | str:
    """Lê o último merge disponível, sem reabrir playlists nem criar um run."""
    for day in reversed(available_report_days(REPORTS_DIR)):
        report = read_report_json(REPORTS_DIR, day, "merge.json")
        if report is None:
            # O daily arquiva o merge anterior antes de iniciar o próximo.
            previous = (REPORTS_DIR / day / "runs").glob("*/merge.json")
            latest = max(
                previous, key=lambda path: path.stat().st_mtime_ns, default=None
            )
            if latest is not None:
                report = read_json_file(latest, {})
        if isinstance(report, dict) and isinstance(report.get("source_files"), list):
            break
    else:
        raise ValueError("nenhum relatório de merge disponível")

    labels = {
        "vod": "VOD (≥ 90%)",
        "mixed": "Mistas",
        "linear": "Lineares",
        "unknown": "Sem dados",
    }
    groups: dict[str, list[dict[str, Any]]] = {key: [] for key in labels}
    for row in report["source_files"]:
        if not isinstance(row, dict) or not row.get("file"):
            continue
        item: dict[str, Any] = {"source": Path(row["file"]).stem}
        linear, vod = row.get("linear"), row.get("vod")
        if not (
            isinstance(linear, int)
            and isinstance(vod, int)
            and linear >= 0
            and vod >= 0
            and linear + vod
        ):
            groups["unknown"].append(item)
            continue
        item.update(linear=linear, vod=vod)
        kind = "vod" if vod >= 9 * linear else "mixed" if vod else "linear"
        groups[kind].append(item)
    if as_json:
        return {"date": day, **groups}
    lines = [f"Merge de {day}"]
    for key, label in labels.items():
        lines.append(f"{label} ({len(groups[key])})")
        for item in groups[key]:
            counts = (
                ""
                if key == "unknown"
                else f" — {item['linear']} linear, {item['vod']} VOD"
            )
            lines.append(f"  {item['source']}{counts}")
    return "\n".join(lines)


def configure_sources_parser(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    classify = sub.add_parser(
        "classify", help="classifica fontes pelo último merge local"
    )
    classify.add_argument(
        "--json", action="store_true", help="imprime o relatório em JSON"
    )
    mode = classify.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="ensaia a transferência")
    mode.add_argument("--apply", action="store_true", help="transfere fontes de VOD")
    classify.set_defaults(
        func=lambda args: (
            vod_sources.migrate(args.apply)
            if args.apply or args.dry_run
            else classify_sources(as_json=args.json)
        )
    )
    refresh = sub.add_parser(
        "fetch-vod", help="coleta e normaliza o inventário semanal"
    )
    refresh.set_defaults(func=lambda args: vod_sources.refresh(), json=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Streamworks pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)
    configure_sources_parser(sub.add_parser("sources", help="relatórios de fontes"))
    preset_names = "|".join(VALIDATION_PRESETS)
    preset_help = (
        f"aplica preset de workers/timeout ({preset_names}); "
        "sobrescreve --workers e --timeout se especificado"
    )

    p = sub.add_parser("discover", help="descobre novas fontes M3U a partir dos seeds")
    p.add_argument("--max-links", type=int, default=DEFAULT_DISCOVER_MAX_LINKS)
    p.add_argument("--workers", type=int, default=_DISCOVER_WORKERS)
    p.add_argument(
        "--profile",
        metavar="FILE",
        default="",
        help="salva dump cProfile em FILE (.prof)",
    )

    def _run_discover(args: argparse.Namespace) -> object:
        if args.profile:
            import cProfile

            pr = cProfile.Profile()
            pr.enable()
            result = discover_sources(args.max_links, args.workers)
            pr.disable()
            pr.dump_stats(args.profile)
            feedback(f"profile: dump cProfile salvo em {args.profile}")
            return result
        return discover_sources(args.max_links, args.workers)

    p.set_defaults(func=_run_discover)

    p = sub.add_parser(
        "discover-fast",
        help="gera M3U de canais FAST direto da API (Pluto TV) na árvore raw do dia",
    )
    p.add_argument(
        "--provider",
        default="pluto",
        choices=["pluto"],
        help="provedor FAST (padrão: pluto)",
    )
    p.add_argument("--limit", type=int, default=0, help="máximo de canais (0 = todos)")
    p.set_defaults(func=lambda args: fetch_fast_pluto(limit=args.limit))

    p = sub.add_parser("fetch", help="baixa fontes diretas e descobertas")
    p.add_argument("--timeout", type=int, default=DEFAULT_FETCH_TIMEOUT)
    p.add_argument("--workers", type=int, default=DEFAULT_FETCH_WORKERS)
    p.add_argument("--progress-every", type=int, default=25)
    p.add_argument("--limit", type=int, default=DEFAULT_FETCH_LIMIT)
    p.set_defaults(
        func=lambda args: fetch_sources(
            args.timeout, args.workers, args.progress_every, args.limit
        )
    )

    p = sub.add_parser("merge", help="une as listas brutas em um master")
    p.add_argument("--input-dir", default="")
    p.set_defaults(
        func=lambda args: (
            merge_playlists(Path(args.input_dir).expanduser())
            if args.input_dir
            else merge_playlists()
        )
    )

    p = sub.add_parser("normalize", help="filtra, deduplica e enriquece o master")
    p.add_argument("--input", default="")
    p.add_argument(
        "--vod-only",
        action="store_true",
        help="normaliza só o VOD separado no merge (vod-merged.m3u)",
    )
    p.set_defaults(
        func=lambda args: normalize_playlist(
            *([Path(args.input).expanduser()] if args.input else []),
            **({"scope": "vod"} if args.vod_only else {}),
        )
    )

    p = sub.add_parser("validate", help="valida streams e gera a playlist funcional")
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--limit", type=int, default=DEFAULT_VALIDATION_LIMIT)
    p.add_argument("--progress-every", type=int, default=50)
    p.add_argument(
        "--no-cache", action="store_true", help="ignora e descarta o cache de validacao"
    )
    p.add_argument(
        "--preset",
        choices=list(VALIDATION_PRESETS),
        default=None,
        help=preset_help,
    )

    def _run_validate(args: "argparse.Namespace") -> object:
        workers, timeout = args.workers, args.timeout
        if args.preset:
            p = VALIDATION_PRESETS[args.preset]
            workers, timeout = p["workers"], p["timeout"]
            feedback(f"preset={args.preset} workers={workers} timeout={timeout}s")
        if is_socks_proxy_configured():
            dica = "preset=tor em uso" if args.preset == "tor" else "use --preset tor"
            probe_txt = (
                "probe ffmpeg ATIVO (IPTV_ACTIVE_PROBE=1) — vaza IP real, ffmpeg ignora SOCKS"
                if DEFAULT_ACTIVE_PROBE
                else "probe ffmpeg desligado (evita vazamento de IP); validacao via preflight curl"
            )
            feedback(
                f"proxy SOCKS/Tor ativo: preflight={DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE}s, "
                f"latencia alta esperada ({dica}); {probe_txt}"
            )
        return validate_playlist(
            Path(args.input).expanduser() if args.input else None,
            timeout,
            workers,
            args.limit,
            args.progress_every,
            use_cache=not args.no_cache,
        )

    p.set_defaults(func=_run_validate)

    p = sub.add_parser(
        "vod", help="valida filmes e séries sem bloquear o pipeline de canais"
    )
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=12)
    p.add_argument("--workers", type=int, default=64)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--progress-every", type=int, default=1_000)
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--active-probe", action="store_true")
    p.set_defaults(
        func=lambda args: validate_vod_playlist(
            Path(args.input).expanduser() if args.input else None,
            timeout=args.timeout,
            workers=args.workers,
            limit=args.limit,
            progress_every=args.progress_every,
            use_cache=not args.no_cache,
            active_probe=args.active_probe,
        )
    )

    p = sub.add_parser("epgs", help="valida todas as fontes XMLTV/EPG")
    p.add_argument("--timeout", type=int, default=DEFAULT_EPG_TIMEOUT)
    p.add_argument("--workers", type=int, default=DEFAULT_EPG_WORKERS)
    p.add_argument("--max-bytes", type=int, default=DEFAULT_EPG_MAX_BYTES)
    p.set_defaults(
        func=lambda args: validate_epg_sources(
            timeout=args.timeout,
            workers=args.workers,
            max_bytes=args.max_bytes,
        )
    )

    p = sub.add_parser("stats", help="mostra estatísticas em JSON")
    p.set_defaults(func=lambda args: build_stats())

    p = sub.add_parser("catalog-stats", help="estatísticas seguras do catálogo SQLite")
    p.set_defaults(func=lambda args: catalog_stats())

    p = sub.add_parser("catalog-verify", help="verifica catálogo e snapshot atual")
    p.add_argument(
        "--deep",
        action="store_true",
        help="executa integrity_check completo (uso semanal, pode levar horas)",
    )
    p.set_defaults(func=lambda args: catalog_verify(deep=args.deep))

    p = sub.add_parser("catalog-compact", help="compacta catálogo; requer --apply")
    p.add_argument("--apply", action="store_true", help="executa VACUUM explicitamente")
    p.set_defaults(func=lambda args: catalog_compact(dry_run=not args.apply))

    p = sub.add_parser(
        "catalog-prune", help="remove fatos de runs antigos; requer --apply"
    )
    p.add_argument("--keep-runs", type=int, default=10)
    p.add_argument("--history-runs", type=int, default=60)
    p.add_argument("--apply", action="store_true", help="executa a remoção")
    p.set_defaults(
        func=lambda args: catalog_prune(
            keep_runs=args.keep_runs,
            history_runs=args.history_runs,
            dry_run=not args.apply,
        )
    )

    p = sub.add_parser("runs", help="lista execuções recentes do catálogo")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=lambda args: runs_list(args.limit))

    p = sub.add_parser(
        "catalog-cutover-status", help="mostra evidência de promoção do catálogo"
    )
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(func=lambda args: catalog_cutover_status(args.required_runs))

    p = sub.add_parser(
        "catalog-export", help="gera M3U candidato do catálogo sem promover"
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_export_candidate(args.run_id))

    p = sub.add_parser(
        "catalog-backfill-structure",
        help="completa detalhes v3 a partir de raw local do run",
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_backfill_structure(args.run_id))

    p = sub.add_parser(
        "catalog-backfill-legacy-structure",
        help="recupera metadados estruturais de snapshot pré-v3",
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_backfill_legacy_structure(args.run_id))

    p = sub.add_parser(
        "catalog-compare", help="compara candidato e snapshot sem promover"
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=lambda args: catalog_compare_candidate(args.run_id))

    p = sub.add_parser(
        "catalog-promote", help="promove candidato aprovado por ponteiro atômico"
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(
        func=lambda args: catalog_promote(args.run_id, required_runs=args.required_runs)
    )

    p = sub.add_parser(
        "catalog-activate", help="ativa candidato promovido mantendo rollback legado"
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(
        func=lambda args: catalog_activate(
            args.run_id, required_runs=args.required_runs
        )
    )

    p = sub.add_parser(
        "catalog-active-status", help="verifica ponteiro e evidências do modo active"
    )
    p.set_defaults(func=lambda args: catalog_active_status())

    p = sub.add_parser(
        "catalog-rollback", help="restaura atomicamente o ponteiro active anterior"
    )
    p.set_defaults(func=lambda args: catalog_rollback())

    p = sub.add_parser(
        "catalog-advance",
        help="avança o ponteiro active para um run publicado (export+compare+promote+activate)",
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--required-runs", type=int, default=7)
    p.set_defaults(
        func=lambda args: catalog_cutover_advance(
            args.run_id, required_runs=args.required_runs
        )
    )

    p = sub.add_parser("logos", help="escaneia logos declaradas e gera relatório")
    p.add_argument("--input", default="")
    p.set_defaults(
        func=lambda args: scan_logos(
            Path(args.input).expanduser() if args.input else None
        )
    )

    p = sub.add_parser("dashboard", help="gera o dashboard HTML local")
    p.set_defaults(func=lambda args: render_dashboard(build_stats()))

    p = sub.add_parser("compare", help="compara dois relatórios de validação")
    p.add_argument("--date-a", required=True, metavar="YYYY-MM-DD")
    p.add_argument("--date-b", required=True, metavar="YYYY-MM-DD")
    p.set_defaults(func=lambda args: compare_validations(args.date_a, args.date_b))

    p = sub.add_parser("daily", help="executa o fluxo completo diário")
    p.add_argument("--preset", choices=list(VALIDATION_PRESETS), default=None)
    p.add_argument("--no-discover", action="store_true")
    p.set_defaults(
        func=lambda args: daily_cli_summary(
            daily_refresh(
                validation_preset=args.preset,
                include_discovery=not args.no_discover,
            )
        )
    )

    p = sub.add_parser(
        "profiles", help="gera playlists personalizadas a partir do catalogo atual"
    )
    p.set_defaults(func=lambda args: build_profiles())

    p = sub.add_parser("archive", help="arquiva a saída atual")
    p.set_defaults(func=lambda args: archive_outputs())

    p = sub.add_parser("search", help="busca entradas nas playlists atuais")
    p.add_argument("--query", required=True)
    p.add_argument("--input", default="")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(
        func=lambda args: search_entries(
            args.query,
            Path(args.input).expanduser() if args.input else None,
            args.limit,
        )
    )

    p = sub.add_parser("parse", help="imprime TSV da playlist para uso com fzf")
    p.add_argument("--input", default=str(CURRENT_DIR / "normalized.m3u"))
    p.set_defaults(func=lambda args: parse_cli_playlist(Path(args.input).expanduser()))

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if getattr(args, "cmd", None) == "sources":
        try:
            report = args.func(args)
        except ValueError as exc:
            feedback(str(exc), level="error")
            return 1
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else report)
        return 0
    # Todo comando operacional recebe um run_id. Chamadas internas preservam o
    # contexto já ativo; comandos puramente de leitura também são inofensivos.
    with pipeline_run():
        result = args.func(args)
    if isinstance(result, Path):
        print(result)
        return 0
    if isinstance(result, dict):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if isinstance(result, list):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
