#!/usr/bin/env python3
from __future__ import annotations

import argparse
import collections
import ctypes
import csv
import gzip
import errno
import gc
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import multiprocessing
import os
import re
import resource
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import zlib
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Iterator, Mapping, Sequence, Set
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager, nullcontext, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache, partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import (
    ParseResult,
    parse_qs,
    quote,
    unquote,
    urlencode,
    urljoin,
    urlparse,
    urlsplit,
)
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = ROOT / "assets"
DASHBOARD_FILE = ROOT / "data" / "dashboard" / "index.html"
LATEST_STATS_FILE = ROOT / "data" / "dashboard" / "latest.json"
REPORTS_DIR = ROOT / "data" / "reports"
CONFIG_DIR = ROOT / "config"
PROFILES_PATH = ROOT / "config" / "profiles.json"

# M3-SIZE-BUDGET: o cliente Android recusa snapshot acima de 64 MiB. O aviso
# entra bem antes do teto para dar tempo de reagir; acima do bloqueio o
# snapshot é publicado mesmo assim (recusar deixaria os clientes sem catálogo),
# porém o estado fica explícito no endpoint de orçamento e no watchdog.
SNAPSHOT_CLIENT_MAX_BYTES = 64 * 1024 * 1024
SNAPSHOT_BUDGET_WARN_BYTES = 48 * 1024 * 1024
SNAPSHOT_BUDGET_BLOCK_BYTES = 56 * 1024 * 1024
# Orçamento do catálogo móvel, garantido na montagem. Em 2026-12-05 o daily
# publicou 134 mil canais e o snapshot foi a 144 MiB, sendo 134 MiB na
# prateleira "todos" (canais sem categoria). O Android recusou o catálogo
# inteiro e a caixa de TV de 1 GB caía por OOM com 60 MB. As prateleiras
# nomeadas entram completas; "todos" recebe os melhores grupos até o
# orçamento. O catálogo integral continua em /api/channel-groups (Hub).
MOBILE_CATALOG_BUDGET_BYTES = (
    max(1, int(os.environ.get("IPTV_MOBILE_CATALOG_BUDGET_MIB", "40"))) * 1024 * 1024
)
CATCH_ALL_CATEGORY = "todos"
# Fontes por canal no catálogo móvel. Canais FAST chegam a 504 variantes
# (uma por feed regional) e cada uma pesa ~1 KB no JSON; o app só usa algumas
# como reserva quando a fonte falha. As variantes já vêm ordenadas por
# qualidade, então ficam as melhores.
MOBILE_CATALOG_MAX_VARIANTS = max(
    1, int(os.environ.get("IPTV_MOBILE_CATALOG_MAX_VARIANTS", "4"))
)
# Teto quando o card junta edições (país) e qualidades: o player escolhe por
# edição e por qualidade, então cada combinação precisa de uma fonte, e a
# edição que abre precisa de uma reserva na mesma qualidade.
MOBILE_CATALOG_MAX_EDITION_VARIANTS = 16

# Campos que o cliente móvel declara em ChannelGroup/ChannelVariant
# (apps/android/.../catalog/Models.kt). Tudo fora disso era serializado,
# trafegado e descartado no parse — o cliente usa ignoreUnknownKeys. Só
# `logo_candidates` e `catalog` somavam ~30 MiB de um snapshot de 62 MiB.
# Ao acrescentar campo no modelo Android, acrescente aqui também; o contrato
# de teste em tests/test_control_room_http_contracts.py prende os dois lados.
SNAPSHOT_GROUP_FIELDS = frozenset(
    {
        "key",
        "display_name",
        "brand",
        "logo",
        "group",
        "quality",
        "qualities",
        "country",
        "countries",
        "variant_count",
        "primary",
        "variants",
    }
)
SNAPSHOT_VARIANT_FIELDS = frozenset(
    {
        "id",
        "title",
        "url",
        "logo",
        "group",
        "source",
        "quality",
        "country",
        "tvg_id",
        "label",
        "headers",
    }
)


def _snapshot_variant(variant: object) -> object:
    if not isinstance(variant, dict):
        return variant
    return {k: v for k, v in variant.items() if k in SNAPSHOT_VARIANT_FIELDS}


def _mobile_variants(variants: list, max_variants: int) -> list:
    """Fontes que vão para o aparelho, na ordem do card.

    Uma por edição e qualidade (duas na que abre, para a queda na mesma
    qualidade), completadas pela ordem até ``max_variants``. Sem isso o
    seletor de qualidade só via as quatro primeiras, todas da mesma edição.
    """
    dicts = [v for v in variants if isinstance(v, dict)]
    first = (
        (str(dicts[0].get("country") or ""), str(dicts[0].get("quality") or ""))
        if dicts
        else None
    )
    chosen: set[int] = set()
    per_slot: collections.Counter[tuple[str, str]] = collections.Counter()
    for index, variant in enumerate(variants):
        if not isinstance(variant, dict):
            continue
        slot = (str(variant.get("country") or ""), str(variant.get("quality") or ""))
        if per_slot[slot] < (2 if slot == first else 1):
            per_slot[slot] += 1
            chosen.add(index)
    for index in range(len(variants)):
        if len(chosen) >= max_variants:
            break
        chosen.add(index)
    kept = [variants[index] for index in sorted(chosen)]
    return kept[: max(max_variants, MOBILE_CATALOG_MAX_EDITION_VARIANTS)]


def _snapshot_group(group: dict, max_variants: int | None = None) -> dict:
    """Reduz um grupo ao contrato que o cliente móvel realmente lê.

    Com ``max_variants``, ficam as primeiras variantes (as de melhor
    qualidade) e a principal, e ``variant_count``/``qualities`` passam a
    descrever o que o cliente recebe.
    """
    out = {k: v for k, v in group.items() if k in SNAPSHOT_GROUP_FIELDS}
    if "primary" in out:
        out["primary"] = _snapshot_variant(out["primary"])
    variants = out.get("variants")
    if isinstance(variants, list):
        kept = variants
        if max_variants is not None and len(variants) > max_variants:
            kept = _mobile_variants(variants, max_variants)
            primary = group.get("primary")
            primary_id = primary.get("id") if isinstance(primary, dict) else None
            if primary_id is not None and all(
                not isinstance(v, dict) or v.get("id") != primary_id for v in kept
            ):
                kept = [*kept[:-1], primary]
            out["variant_count"] = len(kept)
            out["qualities"] = sorted(
                {str(v.get("quality", "")) for v in kept if isinstance(v, dict)},
                key=lambda q: -_QUALITY_RANK.get(q, 0),
            )
        out["variants"] = [_snapshot_variant(v) for v in kept]
    return out


def _snapshot_json_bytes(value: object) -> int:
    """Bytes do valor na serialização dos chunks v2 (a que o cliente baixa)."""
    return len(
        json.dumps(
            value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        ).encode("utf-8")
    )


def _catch_all_rank(group: dict) -> tuple[int, int, int, str]:
    """Ordem de entrada na prateleira "todos": melhores primeiro, determinística.

    Ter uma fonte de reserva conta (o canal resiste à queda de uma), mas a
    partir de duas não: cada variante custa ~1 KB, e priorizar quem tem oito
    deixava a prateleira com 4 mil canais em vez de 15 mil no mesmo orçamento.
    Depois vêm qualidade e logo (o cartão sem logo é o mais pobre na TV). A
    chave desempata para o mesmo run gerar o mesmo catálogo.
    """
    variants = group.get("variant_count")
    count = min(variants, 2) if isinstance(variants, int) else 0
    quality = _QUALITY_RANK.get(str(group.get("quality", "")), 0)
    has_logo = 1 if group.get("logo") else 0
    return (-count, -quality, -has_logo, str(group.get("key", "")))


def _budget_mobile_catalog(
    groups_by_category: dict[str, list[dict]], budget_bytes: int
) -> tuple[dict[str, list[dict]], dict[str, int], list[dict]]:
    """Corta só a prateleira "todos" para o catálogo caber em ``budget_bytes``.

    Devolve as categorias (na ordem original, "todos" reordenada por
    qualidade quando cortada), um resumo e os grupos que ficaram de fora.
    """
    catch_all = groups_by_category.get(CATCH_ALL_CATEGORY)
    named_bytes = sum(
        _snapshot_json_bytes(groups)
        for category, groups in groups_by_category.items()
        if category != CATCH_ALL_CATEGORY
    )
    total = len(catch_all) if isinstance(catch_all, list) else 0
    stats = {"budget_bytes": budget_bytes, "catch_all_total": total}
    if not isinstance(catch_all, list) or (
        named_bytes + _snapshot_json_bytes(catch_all) <= budget_bytes
    ):
        stats["catch_all_published"] = total
        return groups_by_category, stats, []
    remaining = budget_bytes - named_bytes
    kept: list[dict] = []
    ranked = sorted(catch_all, key=_catch_all_rank)
    for group in ranked:
        size = _snapshot_json_bytes(group) + 1
        if size > remaining:
            break
        kept.append(group)
        remaining -= size
    stats["catch_all_published"] = len(kept)
    budgeted = dict(groups_by_category)
    budgeted[CATCH_ALL_CATEGORY] = kept
    return budgeted, stats, ranked[len(kept) :]


class _PackedChunks(Mapping[str, bytes]):
    """Chunks do v2 comprimidos na memória e abertos um a um."""

    def __init__(self) -> None:
        self._packed: dict[str, bytes] = {}

    def add(self, chunk_id: str, raw: bytes) -> None:
        self._packed[chunk_id] = zlib.compress(raw, 3)

    def __getitem__(self, chunk_id: str) -> bytes:
        return zlib.decompress(self._packed[chunk_id])

    def __iter__(self) -> Iterator[str]:
        return iter(self._packed)

    def __len__(self) -> int:
        return len(self._packed)


def _catalog_v2_chunks(
    run_id: str,
    groups_by_category: Mapping[str, object],
    brands: Mapping[str, object],
    id_prefix: str = "",
) -> tuple[_PackedChunks, list[dict[str, object]]]:
    """Pagina os grupos de cada categoria em chunks imutáveis de 250.

    ``id_prefix`` distingue os chunks de um recorte por país (``BR.``) dos do
    catálogo inteiro, que ficam sem prefixo.
    """
    chunks = _PackedChunks()
    descriptors: list[dict[str, object]] = []
    for category in sorted(groups_by_category):
        groups = groups_by_category.get(category)
        if not isinstance(groups, list):
            continue
        for page, offset in enumerate(range(0, len(groups), 250)):
            body = {
                "contract": "streamworks_catalog_chunk_v2",
                "run_id": run_id,
                "category": category,
                "page": page,
                "groups": groups[offset : offset + 250],
                "brands": brands.get(category, []) if page == 0 else [],
            }
            raw = json.dumps(
                body, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ).encode("utf-8")
            digest = hashlib.sha256(raw).hexdigest()
            chunk_id = f"{id_prefix}{digest[:24]}"
            chunks.add(chunk_id, raw)
            descriptors.append(
                {
                    "id": chunk_id,
                    "category": category,
                    "page": page,
                    "bytes": len(raw),
                    "sha256": digest,
                    "path": f"/api/catalog-v2/chunks/{quote(run_id)}/{chunk_id}",
                }
            )
    return chunks, descriptors


def _catalog_v2_generation(
    payload: dict[str, object], omitted: Sequence[dict] = ()
) -> dict[str, object]:
    """Divide o snapshot v1 em chunks determinísticos e verificáveis.

    Chunks são páginas imutáveis por categoria. O hash é do corpo JSON
    descomprimido; assim consumidores validam o mesmo conteúdo com ou sem gzip.

    ``omitted`` são os grupos de "todos" que o orçamento do catálogo inteiro
    cortou. Ficam comprimidos ao lado, só para o recorte por país (AUD-55).
    """
    run_id = str(payload.get("run_id", ""))
    snapshot = payload.get("snapshot")
    if not run_id or not isinstance(snapshot, dict):
        raise ValueError("snapshot publicado inválido para v2")
    groups_by_category = snapshot.get("groupsByCategory")
    brands_by_category = snapshot.get("brandsByCategory")
    if not isinstance(groups_by_category, dict):
        raise ValueError("grupos ausentes no snapshot publicado")
    brands = brands_by_category if isinstance(brands_by_category, dict) else {}
    chunks, descriptors = _catalog_v2_chunks(run_id, groups_by_category, brands)
    manifest = {
        "ok": True,
        "contract": "streamworks_catalog_manifest_v2",
        "run_id": run_id,
        "snapshot": {
            "builtAt": snapshot.get("builtAt", 0),
            "sourceCount": snapshot.get("sourceCount", 0),
            "channelCount": snapshot.get("channelCount", 0),
            "categories": snapshot.get("categories", []),
        },
        "chunks": descriptors,
    }
    return {
        "run_id": run_id,
        "manifest": manifest,
        "chunks": chunks,
        # ATV-14: países com pelo menos um card, para recusar o recorte de um
        # país sem canais antes de montar qualquer coisa. Não vai ao cliente.
        "countries": _catalog_v2_countries(
            {**groups_by_category, "omitted": list(omitted)}
        ),
        "omitted": [
            zlib.compress(json.dumps(omitted[offset : offset + 250]).encode("utf-8"))
            for offset in range(0, len(omitted), 250)
        ],
    }


#: Recorte por país do catálogo v2 (ATV-14): código ISO de duas letras.
_CATALOG_COUNTRY_RE = re.compile(r"[A-Za-z]{2}")
#: Recortes por país retidos em memória; o host de publicação tem pouca RAM.
CATALOG_V2_SCOPED_MAX = 2
# Intervalo da ronda que remonta o catálogo v2 depois de um run novo.
CATALOG_V2_WARM_INTERVAL = 30.0
#: Tempo sem uso até a loja antiga sair da memória, com o índice no ar.
STORE_IDLE_SECONDS = 600.0


class CatalogCountryNotAvailable(LookupError):
    """País bem formado, mas sem nenhum card no catálogo do run vigente."""


def _catalog_scope_country(values: list[str]) -> str | None:
    """País pedido em ``?country=``, em maiúsculas; ``None`` se for inválido."""
    if len(values) != 1 or not _CATALOG_COUNTRY_RE.fullmatch(values[0]):
        return None
    return values[0].upper()


def _card_scope_countries(group: Mapping[str, object]) -> set[str]:
    """Países pelos quais o card é achado: o da edição que abre e os listados."""
    listed = group.get("countries")
    codes = {str(code) for code in listed} if isinstance(listed, list) else set()
    codes.add(str(group.get("country") or ""))
    return codes


def _catalog_v2_countries(groups_by_category: Mapping[str, object]) -> frozenset[str]:
    """Países com pelo menos um card no catálogo, pela regra do recorte."""
    found: set[str] = set()
    for groups in groups_by_category.values():
        if isinstance(groups, list):
            for group in groups:
                if isinstance(group, dict):
                    found |= _card_scope_countries(group)
    found.discard("")
    return frozenset(found)


def _scope_group_to_country(group: object, country: str) -> dict | None:
    """Card no recorte de ``country``, ou ``None`` se ele não tem essa edição.

    Vale a regra do índice único: o card entra por qualquer edição do país
    (``country`` ou ``countries``). Dentro dele:

    - ficam as variantes de ``country``, na ordem original, e depois as sem
      país, também na ordem original;
    - se o card não tem variante nenhuma de ``country`` nem sem país (o corte
      de variantes do catálogo móvel tirou a edição), ele vai inteiro, na
      ordem em que estava;
    - ``primary`` é a primeira variante que ficou;
    - ``country`` do card é ``country`` quando ficou alguma variante dele; se
      só ficaram variantes sem país, o valor original é mantido;
    - ``countries`` são os países das variantes que ficaram, sem repetir, na
      ordem delas.

    Variante que não é objeto não é descartada em silêncio: o caminho sem
    recorte a repassa como veio, então o card com uma delas vai inteiro.
    """
    if not isinstance(group, dict):
        return None
    if country not in _card_scope_countries(group):
        return None
    variants = group.get("variants")
    if not isinstance(variants, list) or not all(
        isinstance(variant, dict) for variant in variants
    ):
        return group
    edition = [v for v in variants if str(v.get("country") or "") == country]
    kept = edition + [v for v in variants if not str(v.get("country") or "")]
    if not kept:
        return group
    scoped = dict(group)
    scoped["variants"] = kept
    scoped["variant_count"] = len(kept)
    qualities = sorted(
        {str(variant.get("quality", "")) for variant in kept},
        key=lambda quality: -_QUALITY_RANK.get(quality, 0),
    )
    scoped["qualities"] = qualities
    scoped["quality"] = qualities[0]
    if edition:
        scoped["country"] = country
    scoped["countries"] = list(
        dict.fromkeys(str(variant.get("country") or "") for variant in kept)
    )
    scoped["primary"] = kept[0]
    return scoped


def _catalog_v2_scoped_generation(
    generation: Mapping[str, object], country: str
) -> dict[str, object]:
    """Recorte por país montado a partir da geração completa já em memória.

    Os chunks do catálogo inteiro são relidos um a um; o snapshot v1 não é
    remontado (5–9 s no host de publicação) nem fica duplicado na memória. O
    ``run_id`` é o do catálogo inteiro e o manifesto diz qual é o recorte.

    O orçamento vale para o recorte, não para o catálogo de onde ele sai: o
    que o teto do mundo inteiro cortou volta a concorrer aqui. Antes, quanto
    mais canal estrangeiro o run publicava, menos canal do país chegava à TV
    (AUD-55: 502 de 2.204 cards do Brasil em 2026-12-24).
    """
    run_id = str(generation.get("run_id", ""))
    manifest = generation.get("manifest")
    source_chunks = generation.get("chunks")
    if not isinstance(manifest, dict) or not isinstance(source_chunks, Mapping):
        raise ValueError("geração v2 inválida para recorte por país")
    groups_by_category: dict[str, list[dict]] = {}
    for descriptor in manifest.get("chunks") or []:
        body = json.loads(source_chunks[descriptor["id"]])
        kept = groups_by_category.setdefault(str(body["category"]), [])
        for group in body["groups"]:
            scoped = _scope_group_to_country(group, country)
            if scoped is not None:
                kept.append(scoped)
    omitted = generation.get("omitted")
    for page in omitted if isinstance(omitted, list) else []:
        for group in json.loads(zlib.decompress(page)):
            scoped = _scope_group_to_country(group, country)
            if scoped is not None:
                groups_by_category.setdefault(CATCH_ALL_CATEGORY, []).append(scoped)
    groups_by_category, _stats, _left = _budget_mobile_catalog(
        {category: groups for category, groups in groups_by_category.items() if groups},
        MOBILE_CATALOG_BUDGET_BYTES,
    )
    brands = {
        category: _brand_facets(groups)
        for category, groups in groups_by_category.items()
    }
    chunks, descriptors = _catalog_v2_chunks(
        run_id, groups_by_category, brands, id_prefix=f"{country}."
    )
    variants = [
        variant
        for groups in groups_by_category.values()
        for group in groups
        for variant in (group.get("variants") or [])
        if isinstance(variant, dict)
    ]
    base = manifest.get("snapshot")
    snapshot = base if isinstance(base, dict) else {}
    scoped_manifest = {
        "ok": True,
        "contract": "streamworks_catalog_manifest_v2",
        "run_id": run_id,
        "country": country,
        "snapshot": {
            "builtAt": snapshot.get("builtAt", 0),
            "sourceCount": len({str(v["source"]) for v in variants if v.get("source")}),
            "channelCount": len({str(v.get("id")) for v in variants}),
            "categories": [
                {**category, "count": len(groups_by_category[category["slug"]])}
                for category in snapshot.get("categories") or []
                if isinstance(category, dict)
                and category.get("slug") in groups_by_category
            ],
        },
        "chunks": descriptors,
    }
    return {
        "run_id": run_id,
        "country": country,
        "manifest": scoped_manifest,
        "chunks": chunks,
    }


# Whitelist de arquivos de config editáveis pela UI. Cada entrada mapeia um
# nome lógico → (caminho, formato). Nada fora deste dict pode ser lido/escrito,
# evitando path traversal e escrita arbitrária no filesystem.
EDITABLE_CONFIGS: dict[str, tuple[Path, str]] = {
    "gui_settings": (CONFIG_DIR / "gui_settings.json", "json"),
    "sources": (CONFIG_DIR / "sources.txt", "text"),
    "filters": (CONFIG_DIR / "filters.txt", "text"),
    "blocked_hosts": (CONFIG_DIR / "blocked_hosts.txt", "text"),
    "epgs": (CONFIG_DIR / "epgs.txt", "text"),
}
MPV_SOCKET = Path(os.environ.get("IPTV_MPV_SOCKET", "/tmp/streamworks-mpv.sock"))
# Renderer React buildado (electron-vite) servido como PWA em /app/ — mesma UI
# do desktop, consumida por Safari/iPad na LAN.
WEB_APP_DIR = ROOT / "apps" / "hub" / "out" / "renderer"
FAVICON_FILES = (
    ASSETS_DIR / "favicon.ico",
    WEB_APP_DIR / "icons" / "favicon.ico",
)
TRANSCODE_TIMEOUT = int(os.environ.get("IPTV_TRANSCODE_TIMEOUT", "20"))
PROXY_TIMEOUT = int(os.environ.get("IPTV_HLS_PROXY_TIMEOUT", "20"))
PROXY_CHUNK_SIZE = int(os.environ.get("IPTV_HLS_PROXY_CHUNK_SIZE", "65536"))
PROXY_MANIFEST_LIMIT = int(os.environ.get("IPTV_HLS_PROXY_MANIFEST_LIMIT", "2097152"))
PROBE_CODEC_TIMEOUT = int(os.environ.get("IPTV_PROBE_CODEC_TIMEOUT", "10"))
LOGO_MAX_BYTES = int(os.environ.get("IPTV_LOGO_PROXY_MAX_BYTES", "2097152"))
LOGO_CACHE_DIR = Path(
    os.environ.get(
        "IPTV_LOGO_PROXY_CACHE_DIR", str(ROOT / "data" / "cache" / "logo_proxy")
    )
)
LOGO_CACHE_TTL = int(os.environ.get("IPTV_LOGO_PROXY_CACHE_TTL", "604800"))
# Transcode HLS: diretório onde os segments .ts de cada sessão são escritos.
TRANSCODE_HLS_DIR = Path(
    os.environ.get("IPTV_TRANSCODE_HLS_DIR", "/tmp/streamworks-transcode")
)
TRANSCODE_HLS_SEG_DURATION = int(os.environ.get("IPTV_TRANSCODE_HLS_SEG_DURATION", "3"))
# Janela do ao vivo: 10 × 3 s = 30 s. Com 6 (18 s) o player da Apple tocava a
# 2 a 9 s da borda; um soluço da rede o deixava para trás da janela e os
# segmentos que ele pedia já tinham sido apagados.
TRANSCODE_HLS_KEEP_SEGS = int(os.environ.get("IPTV_TRANSCODE_HLS_KEEP", "10"))
TRANSCODE_SESSION_TTL = int(os.environ.get("IPTV_TRANSCODE_TTL", "120"))
TRANSCODE_GC_INTERVAL = 30
# VOD: com ENDLIST o Safari para de pedir o manifest; pausa longa não pode
# apagar o filme já remuxado.
TRANSCODE_VOD_SESSION_TTL = int(os.environ.get("IPTV_TRANSCODE_VOD_TTL", "1800"))
TRANSCODE_VOD_SEG_DURATION = 6
CONTROL_TOKEN = os.environ.get("IPTV_CONTROL_TOKEN") or secrets.token_urlsafe(32)
CONTROL_TOKEN_COOKIE = "iptv_control_token"
CONTROL_TOKEN_HEADER = "X-IPTV-Control-Token"
CATALOG_TOKEN_HEADER = "Authorization"
# Modo local aberto é deliberado e preserva instalações LAN existentes. Para
# exposição remota use ``required`` e forneça um ou mais tokens (o segundo
# permite rotação sem downtime; removê-lo revoga o dispositivo no restart).
CATALOG_AUTH_MODE = os.environ.get("IPTV_CATALOG_AUTH_MODE", "local-open").strip()
CATALOG_READ_TOKENS = tuple(
    token.strip()
    for token in os.environ.get("IPTV_CATALOG_READ_TOKENS", "").split(",")
    if token.strip()
)
CONTROL_API_VERSION = 3
BACKEND_MODE = os.environ.get("STREAMWORKS_BACKEND_MODE", "").strip() or (
    "docker-local" if Path("/.dockerenv").exists() else "local-process"
)
CONTROL_API_CAPABILITIES = (
    "scoped_job_control",
    "operations_page",
    "published_catalog_snapshot",
    "catalog_snapshot_budget",
    "catalog_snapshot_v2",
    "catalog_snapshot_v3",
    "device_tokens",
    "catalog_read_auth",
    "run_history",
    "vod_catalog",
    "published_playlists",
)
URI_ATTR_RE = re.compile(r'URI="([^"]+)"')
mimetypes.add_type("application/manifest+json", ".webmanifest")

_update_state: dict = {
    "running": False,
    "started": None,
    "preset": None,
    "kind": None,
    "command": None,
    "job_id": None,
    "cancelled": False,
    "log": [],
    "exitcode": None,
}
_update_lock = threading.Lock()
_update_proc: subprocess.Popen | None = None
_server_shutting_down = threading.Event()
_VALIDATION_PRESET_LABELS = {
    "fast": "Rápido",
    "turbo": "Turbo",
    "max": "Máximo",
    "overpowered": "Overpowered",
    "moderate": "Moderado",
    "balanced": "Equilibrado",
    "thorough": "Completo",
    "overnight": "Overnight",
    "tor": "Tor",
    "sweet-full": "Sweet Full",
    "sweet-daily": "Sweet Daily",
}
_PIPELINE_ENDPOINTS: dict[str, str] = {
    "/api/update": "update",
    "/api/fetch": "fetch",
    "/api/merge": "merge",
    "/api/normalize": "normalize",
    "/api/profiles": "profiles",
    "/api/archive": "archive",
    "/api/dashboard": "dashboard",
    "/api/validate-vod": "vod",
}

if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

# Os módulos irmãos só podem ser importados depois da linha acima: o Hub sobe
# este servidor com `python3 -I`, que implica `-P` e não coloca o diretório do
# script em `sys.path`. Importar no topo funciona no terminal e quebra apenas
# no app empacotado.
import channel_families  # noqa: E402
import channel_index  # noqa: E402
import channel_reference  # noqa: E402
import freshness  # noqa: E402
import iptv_events  # noqa: E402
import route_latency  # noqa: E402
from iptv_ops import (
    install_kodi_inputstreams,
    install_kodi_iptv_simple,
    kodi_status,
    launch_kodi,
)  # noqa: E402
from iptv_pipeline import (
    CURRENT_DIR,
    CURRENT_SNAPSHOT_POINTER,
    DATA_DIR,
    PUBLISH_ONLY_ACTIVATE_HINT,
    PUBLISH_ONLY_JOB_HINT,
    SNAPSHOTS_DIR,
    USER_AGENT,
    VALIDATION_PRESETS,
    activate_full_run,
    brazilian_state,
    build_stats,
    catalog_variant_fingerprint,
    full_run_history,
    is_garbage_title,
    parse_playlist_file,
    publish_only_host,
    render_dashboard,
)  # noqa: E402
from iptv_catalog import (
    CANONICAL_GENRE_LABELS,
    COUNTRY_CURATION_PATH,
    COUNTRY_LABELS,
    CatalogStore,
    PipelineRun,
    atomic_write_json,
    channel_country,
    publish_snapshot,
    title_country,
)  # noqa: E402
from iptv_playback_headers import playback_headers
from iptv_logo import (  # noqa: E402
    ChannelLogoIndex,
    TvLogoIndex,
    _read_channel_logo_cache,
    load_tv_logo_index,
)
from iptv_vod_catalog import VodCatalog  # noqa: E402
import hub_guide  # noqa: E402
import addon_acestream  # noqa: E402
import addon_debrid  # noqa: E402
import addon_export  # noqa: E402
import addon_fetch  # noqa: E402
import addon_hub  # noqa: E402
import addon_list_artwork  # noqa: E402
import addon_lists  # noqa: E402
import addon_pairing  # noqa: E402
import addon_resolvers  # noqa: E402
import addon_torrent  # noqa: E402
import remote_servers  # noqa: E402
from addon_registry import AddonRegistry  # noqa: E402
import device_tokens  # noqa: E402
import playback_stats  # noqa: E402
import config_entities  # noqa: E402
import config_sync  # noqa: E402
import iptv_vod_sources  # noqa: E402
import hub_preferences  # noqa: E402
import library_transfer  # noqa: E402
import tracking  # noqa: E402
import runtime_settings  # noqa: E402
import runtime_config  # noqa: E402
from public_url import (  # noqa: E402
    MASK,
    MaskedUrlError,
    masked,
    public_field,
    public_lines,
    restore_lines,
)
import secret_store  # noqa: E402
from control_room_overview import (  # noqa: E402
    code_revision,
    operations_overview,
    preset_catalog,
    versions_overview,
)
from iptv_vod_metadata import DEFAULT_CACHE_PATH as VOD_METADATA_CACHE  # noqa: E402
from iptv_vod_metadata import metadata_coverage  # noqa: E402

# ---------------------------------------------------------------------------
# Channel catalog — organized by category for the Netflix-style UI
# ---------------------------------------------------------------------------

_CATEGORY_MAP: dict[str, str] = {
    # Brasil por categoria
    "brasil-esportes": "esportes",
    "brasil-esportes-nexus": "esportes",
    "brasil-noticias": "noticias",
    "brasil-filmes-series": "filmes-series",
    "brasil-infantil": "infantil",
    "brasil-musica": "musica",
    "brasil-religiosos": "religiosos",
    "brasil-todos": "todos",
    "brasil-oficiais": "oficiais",
    "brasil-comunidade": "todos",
    "brasil-ramys": "todos",
    # LATAM por país
    "mexico": "latam",
    "mexico-noticias": "noticias",
    "mexico-esportes": "esportes",
    "argentina": "latam",
    "chile": "latam",
    "colombia": "latam",
    "venezuela": "latam",
    "peru": "latam",
    "latam-sul": "latam",
    "latam-central-caribe": "latam",
    # LATAM agregados
    "latam-priority": "latam",
    "latam-esportes": "esportes",
    "latam-noticias": "noticias",
    # Língua / região
    "portugues": "portugues",
    "iberia-focus": "portugues",
    # Internacional
    "us-wide": "internacional",
    "north-america": "internacional",
    "europa": "internacional",
    "global-fast": "internacional",
    "global-alternatives": "internacional",
    "worldwide-ramys": "internacional",
    # Global por tema
    "news-and-docs": "noticias",
    # Canais abertos e prontos para Kodi
    "kodi-ready": "oficiais",
    "brasil-abertos": "oficiais",
}

_CATEGORY_LABELS: dict[str, str] = {
    "radio": "Rádio",
    "destaque": "Em Destaque",
    "esportes": "Esportes",
    "noticias": "Notícias",
    "filmes-series": "Filmes e Séries",
    "infantil": "Infantil",
    "musica": "Música",
    "religiosos": "Religiosos",
    "oficiais": "Canais Oficiais",
    "todos": "Todos os Canais",
    "latam": "América Latina",
    "portugues": "Em Português",
    "internacional": "Internacional",
}

_PREFERRED_ORDER = [
    "destaque",
    "esportes",
    "noticias",
    "filmes-series",
    "infantil",
    "musica",
    "religiosos",
    "oficiais",
    "latam",
    "portugues",
    "internacional",
    "todos",
]


_TITLE_BULLET_RE = re.compile(r"\s+[•·]\s+.+$")
_TITLE_PIPE_CC_RE = re.compile(r"\s+\|\s+[A-Z]{2,3}\s*$")
_CODEC_SUFFIX_RE = re.compile(
    r"\s*\(H\.?26[45]\)\s*$|\s*\(HEVC\)\s*$|\s*HEVC\s*$", re.IGNORECASE
)


def _channel_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:12]


def _is_garbage_title(title: str) -> bool:
    # Mesma regra do normalize (AUD-20): o que o índice recusa não é publicado.
    return is_garbage_title(title)


def _fix_mojibake(s: str) -> str:
    for enc in ("cp1252", "latin-1"):
        try:
            fixed = s.encode(enc).decode("utf-8")
            if fixed != s:
                return fixed
        except (UnicodeDecodeError, UnicodeEncodeError):
            continue
    return s


_SMALL_CAPS = str.maketrans("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡʏᴢ", "ABCDEFGHIJKLMNOPQRSTUVWYZ")
# Numeração FAST, apenas nos nomes confirmados para não apagar "360 TuneBox".
_FAST_CHANNEL_NUMBER_RE = re.compile(
    r"^\d{3,5}\s+(?=(?:DESIMPEDIDOS|CANAL\s*GOAT|GLORY\s+KICK\s*BOXING|TENNIS\s+TV\s+CLASSICS"
    r"|STINGRAY|FIFA)\b)",
    re.IGNORECASE,
)


def _clean_title(title: str) -> str:
    t = _TITLE_BULLET_RE.sub("", title).strip()
    t = _TITLE_PIPE_CC_RE.sub("", t).strip()
    t = _CODEC_SUFFIX_RE.sub("", t).strip()
    t = re.sub(r"\s{2,}", " ", t).strip()
    # Attempt to fix common mojibake (UTF-8 read as Latin-1)
    fixed = _fix_mojibake(t)
    if fixed != t and "�" not in fixed:
        t = fixed
        # Fontes com UTF-8 lido como Latin-1 só revelam o separador "•"
        # depois da correção; reaplica a limpeza ao título normalizado.
        t = _TITLE_BULLET_RE.sub("", t).strip()
        t = _TITLE_PIPE_CC_RE.sub("", t).strip()
        t = _CODEC_SUFFIX_RE.sub("", t).strip()
    # Versaletes ("Globo sᴘ", "Record sᴘ") são enfeite: sem a troca o canal
    # virava a chave BRGLOBOSᴘ, um card à parte do Globo SP.
    t = t.translate(_SMALL_CAPS)
    t = _FAST_CHANNEL_NUMBER_RE.sub("", t)
    return t or title.strip()


def _detect_quality(title: str) -> str:
    t = title.lower()
    if any(k in t for k in ("4k", "uhd", "2160")):
        return "4K"
    if any(k in t for k in ("fhd", "1080")):
        return "FHD"
    if any(k in t for k in ("hd", "720")):
        return "HD"
    return "SD"


# ---------------------------------------------------------------------------
# Channel grouping — collapse source/quality variants of the same channel into
# a single group so the UI shows "ESPN 2" once and offers the feeds in a popup.
# ---------------------------------------------------------------------------

# Ordem de qualidade para ranquear variantes (maior = melhor).
_QUALITY_RANK: dict[str, int] = {"4K": 4, "FHD": 3, "HD": 2, "SD": 1}

# Tokens de qualidade removidos ao derivar o nome-base.
_QUALITY_TOKEN_RE = re.compile(
    r"\b(?:4K|UHD|2160P?|FHD|FULL\s*HD|1080P?|HD|720P?|SD|480P?|HQ|HEVC|H\.?26[45])\b",
    re.IGNORECASE,
)
# Tags de variante/feed alternativo: [ALTER], (ALT), (BACKUP), (SAMSUNGTV) etc.
_VARIANT_TAG_RE = re.compile(r"\s*[\[\(][^\[\]\(\)]*[\]\)]")
# Marcador de feed alternativo solto: "Canal Goat (BR) alt H265". Só a palavra
# exata "alt" — "Alternative"/"Alternativa" são nome real de canal
# (Stingray Rock Alternative).
_ALT_FEED_RE = re.compile(r"\bALT\b", re.IGNORECASE)
# Sufixo de feed alternativo via dígito sobrescrito (¹²³⁴…) ou "²" colado.
# Letras modificadoras também: "Desimpedidos ᴴᴰ" usa ᴴᴰ como selo de qualidade,
# e o NFKD as transformava em "HD" colado ao nome depois da limpeza de qualidade.
_SUPERSCRIPT_RE = re.compile(r"[¹²³⁰-⁹\u02b0-\u02ff\u1d2c-\u1d6a]+")
# Ruído de pontuação/separadores nas pontas.
_EDGE_NOISE_RE = re.compile(r"^[\s\-\|•·:]+|[\s\-\|•·:]+$")
# Número de canal colado ao nome: "ESPN2" -> "ESPN 2" (só quando há letra antes).
_GLUED_NUM_RE = re.compile(r"([A-Za-z])(\d{1,2})$")
# Código interno do provedor colado no fim ("3 ESPN 2._a0u 2", "3 ESPN2_a08s"):
# minúsculas e dígitos depois de "_". Quem o usa também numera a posição na
# lista no começo do nome ("3 ESPN 2"), que só sai junto com o código: sozinho,
# um número inicial pode ser nome ("5 Kids").
_PROVIDER_CODE_RE = re.compile(r"[.\s]*_[a-z0-9]{2,4}(?:\s\d)?$")
_POSITION_PREFIX_RE = re.compile(r"^\d{1,2}\s+(?=\D)")
# Carimbo do provedor no fim do nome: "ESPN 3-IXP", e a plataforma FAST ou o
# número do link depois de uma barra ("XFC TV | Distro TV | link 2"), que
# abriam um card por plataforma.
_PROVIDER_TAG_RE = re.compile(
    r"[\s\-]+IXP$|\s*\|\s*(?:distro\s*tv|pluto\s*tv|samsung\s*tv\s*plus|xumo(?:\s*play)?"
    r"|plex|rakuten\s*tv|lg\s*channels|tcl\s*channel|link\s*\d+)\b.*$",
    re.IGNORECASE,
)
# Qualidade colada no número: "ESPN 5HD" é o ESPN 5 em HD.
_GLUED_QUALITY_RE = re.compile(r"(?<=\d)(UHD|FHD|HD|SD)\b", re.IGNORECASE)


def _strip_provider_noise(title: str) -> str:
    """Tira código, posição e carimbo que o provedor pendura no nome."""
    stripped = _PROVIDER_CODE_RE.sub("", title)
    if stripped != title:
        title = _POSITION_PREFIX_RE.sub("", stripped)
    title = _PROVIDER_TAG_RE.sub("", title)
    return _GLUED_QUALITY_RE.sub(r" \1", title)


# Número do canal com zero à esquerda. Algumas fontes numeram a família
# inteira ("Sportv 01", "Espn 01", "Cazé TV 01", "Premiere 01 Clubes") enquanto
# as outras escrevem o primeiro canal sem número. Sem normalizar, cada grafia
# virava um card paralelo: "Sportv 01" ao lado de "SporTV", "Sportv 02" ao lado
# de "SPORTV 2".
_PADDED_FIRST_CHANNEL_RE = re.compile(r"\s+0+1$")
_PADDED_NUM_RE = re.compile(r"(?<=\s)0+(\d+)\b")
# Prefixos de país fazem parte da identidade editorial, mas não da marca.
# "BR: ESPN" e "ESPN" seguem como grupos distintos (programação diferente),
# porém aparecem juntos sob o filtro ESPN.
_COUNTRY_PREFIX_RE = re.compile(
    r"^\s*(?P<country>BR|BRA|US|USA|AR|ARG|CL|CHI|CO|COL|MX|MEX|PT|ES|UK|GB)\s*:\s*",
    re.IGNORECASE,
)
# Sufixo de país: "Dazn 01 Br HD" → país BR + "Dazn 1". Só as siglas de duas
# letras, e nunca sozinhas no nome ("BR" seria um canal chamado BR).
_COUNTRY_SUFFIX_RE = re.compile(
    r"(?<=\S)\s+(?P<country>BR|PT|AR|CL|CO|MX|PE|VE|ES|US|UK|GB)$",
    re.IGNORECASE,
)
# Carimbo técnico antes do nome real: "EN | Play TV", "ENT | COLORS HD",
# "MIXER | ESPN". A barra separa idioma/gênero/provedor do canal; mantendo o
# carimbo, o ESPN dessa fonte virava um card órfão chamado "MIXER | ESPN".
# "Canais | PREMIERE 6 ALT" usa o nome do grupo da lista como carimbo; com seis
# letras ele escapava do limite de cinco e rendia o card "CANAISPREMIERE6".
_PIPE_PREFIX_RE = re.compile(
    r"^\s*(?:[A-Za-z0-9]{1,5}|(?i:canais|canal))\s*\|\s*(?=[^\s|]*[A-Za-z])"
)
_COUNTRY_CODES = {
    "BR": "BR",
    "BRA": "BR",
    "BRAZIL": "BR",
    "BRASIL": "BR",
    "US": "US",
    "USA": "US",
    "UNITED STATES": "US",
    "AR": "AR",
    "ARG": "AR",
    "ARGENTINA": "AR",
    "CL": "CL",
    "CHI": "CL",
    "CHILE": "CL",
    "CO": "CO",
    "COL": "CO",
    "COLOMBIA": "CO",
    "COLÔMBIA": "CO",
    "MX": "MX",
    "MEX": "MX",
    "MEXICO": "MX",
    "MÉXICO": "MX",
    "PT": "PT",
    "PORTUGAL": "PT",
    "ES": "ES",
    "SPAIN": "ES",
    "ESPANHA": "ES",
    "ESPAÑA": "ES",
    "ESPANA": "ES",
    "UK": "GB",
    "GB": "GB",
    "UNITED KINGDOM": "GB",
    "REINO UNIDO": "GB",
}


def _country_code(value: object) -> str:
    """Normaliza um país de metadados/título para ISO-3166 alpha-2."""
    raw = str(value or "").strip().upper()
    if not raw:
        return ""
    # tvg-country pode trazer uma lista; basta o primeiro país conhecido.
    for token in re.split(r"[;,|/]", raw):
        token = token.strip()
        if token in _COUNTRY_CODES:
            return _COUNTRY_CODES[token]
    return _COUNTRY_CODES.get(raw, "")


def _catalog_country(value: object) -> str:
    """País gravado no catálogo, em ISO-3166 alpha-2 maiúsculo.

    O catálogo grava qualquer país ("ru", "in", "ua"); `_country_code` só aceita
    a tabela curta porque também lê siglas soltas em títulos, onde "Dios Te Ve"
    não é Venezuela.
    """
    code = _country_code(value)
    if code:
        return code
    raw = str(value or "").strip()
    return raw.upper() if raw.casefold() in COUNTRY_LABELS else ""


def _strip_country_prefix(title: str) -> tuple[str, str]:
    match = _COUNTRY_PREFIX_RE.match(title)
    if not match:
        return "", title
    return _country_code(match.group("country")), title[match.end() :].strip()


def _strip_pipe_prefix(title: str) -> str:
    """Nome real depois da barra (ver `_split_pipe_prefix`)."""
    return _split_pipe_prefix(title)[1]


def _split_pipe_prefix(title: str) -> tuple[str, str]:
    """Separa o carimbo antes da barra, devolvendo ``(país, nome)``.

    "EN | Play TV", "ENT | COLORS HD" e "MIXER | ESPN" trazem o nome real
    depois da barra. Recusa quando sobra apenas uma sigla de país ("ADN | CL"
    é nome + país, no sentido oposto), senão o canal viraria o grupo "CL".

    Quando o carimbo é uma sigla de país ("AR | SEE TV"), ela sai como país em
    vez de ser descartada: senão a grafia com barra perdia a edição que a
    grafia com dois-pontos ("AR: SEE TV") preserva, e as duas colidiam no
    mesmo card.
    """
    match = _PIPE_PREFIX_RE.match(title)
    stripped = _PIPE_PREFIX_RE.sub("", title, count=1).strip()
    if not match or not stripped or stripped == title.strip():
        return "", title
    if _country_code(stripped):
        return "", title
    stamp = title[match.start() : match.end()].split("|")[0].strip()
    return _country_code(stamp), stripped


def _strip_country_suffix(title: str) -> tuple[str, str]:
    """Mesma ideia de `_strip_country_prefix`, mas para o país no fim do nome.

    "Dazn 01 Br" e "Dazn 01 Pt" são a edição brasileira e a portuguesa do mesmo
    canal. Sem reconhecer o sufixo, a sigla virava parte do nome-base e cada
    edição ganhava uma MARCA própria ("DAZN 1 BR", "DAZN 1 PT"), o que
    espatifava o filtro de emissora da sidebar em nove itens de um card cada.
    Só siglas de duas letras entram: "TV Brasil" e "RTP Portugal" são nome.
    """
    match = _COUNTRY_SUFFIX_RE.search(title)
    if not match:
        return "", title
    return _country_code(match.group("country")), title[: match.start()].strip()


def _infer_channel_country(
    title: str,
    tvg_country: object = "",
    tvg_id: object = "",
    group_raw: object = "",
    source: str = "",
) -> str:
    """Obtém país confiável, sem adivinhar a partir do nome da fonte."""
    # Curadoria humana primeiro: o registro gravado no SQLite pode ter sido
    # escrito antes da correção, então o overlay precisa vencer o valor antigo
    # e não apenas preencher lacunas.
    curated = channel_country(title, str(tvg_id or ""), source)
    if curated:
        return curated
    for value in (tvg_country, _base_name_parts(title)[0]):
        code = _country_code(value)
        if code:
            return code
    folded_id = str(tvg_id or "")
    tvg_match = re.search(r"\.([a-z]{2})$", folded_id, re.IGNORECASE)
    if tvg_match:
        code = _country_code(tvg_match.group(1))
        if code:
            return code
    # Grupo que é exatamente a sigla do mercado ("iptv-group-raw=\"US\"") e
    # último token do tvg-id no formato das fontes agregadoras
    # ("br-tenorioabs-fubo-sports-us"). Ambos descrevem o CANAL, então vencem a
    # convenção do nome da fonte — que descreve quem publicou a lista.
    if str(group_raw or "").strip().upper() in _COUNTRY_CODES:
        return str(_country_code(group_raw))
    trailing = re.search(r"(?:^|[-_. ])([a-z]{2})$", folded_id, re.IGNORECASE)
    if trailing:
        code = _country_code(trailing.group(1))
        if code:
            return code
    raw = str(group_raw or "").replace("_", " ").replace("-", " ")
    for label, code in _COUNTRY_CODES.items():
        if len(label) > 2 and label in raw.upper():
            return code
    return ""


def _strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    )


@lru_cache(maxsize=131072)
def _search_fold(text: str) -> str:
    """Texto comparável na busca: sem acento e sem caixa.

    Quem digita "noticias" ou "sao paulo" precisa achar "Notícias" e "São
    Paulo"; a busca do Cinema e a do índice já dobravam o acento (E2E da
    COV-12). Memorizado porque o mesmo título é comparado a cada tecla.
    """
    return _strip_accents(text).casefold()


# O catálogo tem ~20 mil títulos e cada canal passa por estas funções várias
# vezes (categoria, marca, chave de grupo, nome do card). São puras: memorizar
# corta segundos do refresh sem mudar resultado.
@lru_cache(maxsize=65536)
def _base_name_parts(clean_title: str) -> tuple[str, str]:
    """Devolve ``(país, nome-base)`` a partir do título limpo.

    Preserva o NÚMERO do canal (ESPN 2 ≠ ESPN), mas remove qualidade
    (HD/SD/FHD/4K), tags de feed alternativo ([ALTER], superscript, device),
    carimbo de idioma/provedor antes da barra e a sigla de país (em prefixo
    "BR: " ou sufixo " Br"), normalizando espaçamento/acentos para que
    "ESPN2 HD" e "ESPN 2 HD [ALTER]" caiam no mesmo grupo "ESPN 2".

    O país sai junto porque quem agrupa precisa dele: ele separa CARDS (a
    edição brasileira do DAZN não é a portuguesa) sem separar MARCAS.
    """
    country, t = _strip_country_prefix(clean_title)
    pipe_country, t = _split_pipe_prefix(t)  # "MIXER | ESPN" -> "ESPN"
    t = _strip_provider_noise(t)
    t = _FAST_CHANNEL_NUMBER_RE.sub("", t)
    country = country or pipe_country
    t = _SUPERSCRIPT_RE.sub("", t)  # COMBATE HD² -> COMBATE HD
    t = _VARIANT_TAG_RE.sub("", t)  # remove [ALTER], (TCL TV)…
    t = _QUALITY_TOKEN_RE.sub(" ", t)  # remove tokens de qualidade
    t = _ALT_FEED_RE.sub(" ", t)  # "Canal Goat (BR) alt H265" -> "Canal Goat"
    t = _EDGE_NOISE_RE.sub("", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    # O país sai antes da normalização do número: "Dazn 01 Br" é o "Dazn 01"
    # brasileiro, e ambos precisam terminar no mesmo nome-base "DAZN".
    suffix_country, t = _strip_country_suffix(t)
    t = _EDGE_NOISE_RE.sub("", t).strip()  # "ADN |" -> "ADN"
    # Remove padding numérico do primeiro canal: "Sportv 01" -> "Sportv".
    # Apenas o PRIMEIRO número é zerado; canais numerados como ESPN 2 mantêm.
    t = _PADDED_FIRST_CHANNEL_RE.sub("", t)  # "Sportv 01" -> "Sportv"
    t = _PADDED_NUM_RE.sub(r"\1", t)  # "Sportv 02" -> "Sportv 2"
    t = _strip_accents(t).upper()
    # "ESPN2" -> "ESPN 2" para casar com "ESPN 2"
    t = _GLUED_NUM_RE.sub(r"\1 \2", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    base = t or _strip_accents(clean_title).upper().strip()
    return country or suffix_country, base


def _channel_base_name(clean_title: str) -> str:
    """Nome-base do canal (ver `_base_name_parts`)."""
    return _base_name_parts(clean_title)[1]


# Emoji e símbolos decorativos que as fontes penduram no nome: bandeiras
# (🇧🇷), ☆, ✪, Ⓢ, variation selectors, ideográficos.
_NON_BMP_RE = re.compile(r"[\U00010000-\U0010FFFF]")
_DECOR_SYMBOL_RE = re.compile(r"[ -⯿　-〿︀-️‍]")
# Pontuação decorativa na chave de agrupamento. `+` e `&` ficam de fora porque
# distinguem canais de verdade: METV+ ≠ METV, &TV ≠ TV, LAW&CRIME.
_KEY_PUNCT_RE = re.compile(r"[^\w\s+&]", re.UNICODE)


@lru_cache(maxsize=65536)
def _channel_group_key(clean_title: str) -> str:
    """Chave do canal, sem o país: a mesma para "ESPN 2" do Brasil e dos EUA.

    Serve para família, referência e apelidos. O card do Hub ainda separa os
    países por cima dela (ver `_country_card_key`).
    """
    return _group_key_parts(clean_title)[1]


def _country_card_key(key: str, edition: str) -> str:
    """Chave do card de um canal num país: "ESPN" (Brasil), "ESPN@US" (EUA).

    De 2026-12-08 a 2026-12-22 o card juntava todos os países. O dono desfez a
    decisão: a ESPN do Brasil e a dos EUA são transmissões diferentes, e o
    fallback do player, que percorre as variantes do card, trocava uma pela
    outra. O Brasil fica na chave sem sufixo, a que os favoritos já gravaram.
    Sem país é "ESPN@ZZ"; ver `_release_unknown_keys`.
    """
    if edition == "BR":
        return key
    return f"{key}@{edition or channel_index.UNKNOWN_EDITION}"


def _release_unknown_keys(groups: list[dict], brazilian_keys: Set[str]) -> None:
    """Tira o "@ZZ" do card sem país quando não há card brasileiro homônimo.

    A maioria dos canais não declara país; manter a chave antiga neles preserva
    os favoritos. ``brazilian_keys`` é do catálogo inteiro, não da prateleira:
    senão o mesmo card teria uma chave em Esportes e outra em Todos.
    """
    suffix = f"@{channel_index.UNKNOWN_EDITION}"
    for group in groups:
        base = group["key"].removesuffix(suffix)
        if base != group["key"] and base not in brazilian_keys:
            group["key"] = base


def _title_group_country(clean_title: str) -> str:
    """País que o próprio título declara na chave do card (vazio se nenhum)."""
    return _group_key_parts(clean_title)[0]


@lru_cache(maxsize=65536)
def _group_key_parts(clean_title: str) -> tuple[str, str]:
    """Chave de agrupamento tolerante a grafia.

    Deriva do nome-base e ainda remove emoji, símbolos decorativos, pontuação
    e TODO espaço interno, para que as grafias que as fontes usam para o mesmo
    canal caiam no mesmo grupo: "CazeTV" / "Cazé TV" / "CAZÉ TV" / "Cazetv
    🇧🇷⚽️" → "CAZETV"; "Canal Goat!" / "Canal Goat (BR)" → "CANALGOAT".

    Colar os espaços é seguro porque o nome inteiro é comparado: "SPORT TV"
    vira "SPORTTV" e continua distinto de "SPORTV". `+` e `&` são preservados
    por serem parte do nome (METV+, &TV).

    Não substitui `_channel_base_name`: aquele mantém o espaço antes do número
    do canal, de que `_channel_brand` depende para agrupar famílias.
    """
    # Os símbolos saem ANTES do nome-base: o NFKD de `_strip_accents` decompõe
    # letras cercadas em letras normais (Ⓢ → S), e aí "XSport Ⓢ" (UA) viraria
    # "XSPORTS" e colidiria com o XSPORTS brasileiro.
    country, title_without_country = _strip_country_prefix(clean_title)
    stripped = _DECOR_SYMBOL_RE.sub(" ", _NON_BMP_RE.sub(" ", title_without_country))
    key = ""
    if stripped.strip():
        suffix_country, key = _base_name_parts(stripped)
        country = country or suffix_country
    key = _KEY_PUNCT_RE.sub("", key)
    key = re.sub(r"\s+", "", key).strip()
    # Grafias Band Sports/BandSports/Band Esporte apontam para a mesma grade.
    band_match = re.fullmatch(r"BAND(?:TV)?(?:SPORTS?|ESPORTES?)(\d{0,3})", key)
    if band_match:
        key = f"BANDSPORTS{band_match.group(1)}"
    # "Premiere Clubes" é o Premiere 1. As fontes o escrevem de três formas
    # ("Premiere Clubes", "Premiere 1", "Premiere 01 Clubes") e ainda usam o
    # nome antigo "Premiere FC"; os demais canais aparecem com e sem o sufixo
    # "Clubes" ("Premiere 02 Clubes" = "PREMIERE 2"). Sem o apelido, o mesmo
    # canal rendia até três cards. "Premiere" sozinho fica de fora: não dá para
    # afirmar que é o canal 1.
    # O número também aparece depois do sufixo ("Premiere Clubes 2" é o
    # Premiere 2), o nome antigo PFC vem numerado ("PFC 2") e há erros de
    # digitação recorrentes (PREMEIRE, PRIMIERE).
    premiere_match = _PREMIERE_KEY_RE.fullmatch(key)
    # O nome sozinho ("Premiere", "Premeire") não diz qual canal é.
    if premiere_match and (key == "PFC" or re.search(r"\d|CLUBE|FC$", key)):
        number = premiere_match.group("pre") or premiere_match.group("post") or ""
        number = number.lstrip("0") or ("1" if number else "")
        key = "PREMIERECLUBES" if number in ("", "1") else f"PREMIERE{number}"
    edition_country, key = _split_edition(key)
    country = country or edition_country
    key = _KEY_ALIASES.get(key, key)
    for pattern, replacement in _KEY_REWRITES:
        rewritten = pattern.fullmatch(key)
        if rewritten:
            key = rewritten.expand(replacement)
            break
    # "XSport" e "X Sports" são o mesmo canal; o 2 segue separado.
    xsports_match = re.fullmatch(r"XSPORTS?(\d{0,3})", key)
    if xsports_match:
        key = f"XSPORTS{xsports_match.group(1)}"
    dazn_match = re.fullmatch(r"DAZNSPORTS?(\d{0,3})", key)
    if dazn_match:
        key = f"DAZN{dazn_match.group(1)}"
    # "BR SPORT N" é como algumas listas brasileiras rebatizam o ESPN N.
    br_sport = re.fullmatch(r"BRSPORTS?(\d{0,3})", key)
    if br_sport:
        key = f"ESPN{br_sport.group(1)}"
        country = "BR"
    # Canais que só existem no Brasil: a edição vem do canal, não da fonte.
    # A grade portuguesa do DAZN chega com o mesmo nome, mas o usuário a quer
    # no card brasileiro.
    if re.fullmatch(r"(?:DAZN|CAZETV|NSPORTS)\d{0,3}", key):
        country = "BR"
    # Nessas famílias o canal 1 é o nome sem número: "ESPN 1" é o ESPN.
    first_channel = re.fullmatch(r"(ESPN|SPORTV|SPORTTV|DAZN|CAZETV)0*1", key)
    if first_channel:
        key = first_channel.group(1)
    key = key or _channel_base_name(title_without_country)
    return country, key


_PREMIERE_KEY_RE = re.compile(
    r"(?:PREMIERE|PREMEIRE|PRIMIERE|PFC)"
    r"(?P<pre>\d{0,3})(?:CLUBES?|FC)?(?P<post>\d{0,3})"
)


# Apelidos exatos de chave: grafias e nomes antigos do mesmo canal. PFC é o
# Premiere Futebol Clube, nome antigo do Premiere Clubes; "Desempedido" é o
# erro de digitação mais comum do Desimpedidos.
_KEY_ALIASES = {
    "PFC": "PREMIERECLUBES",
    "DESEMPEDIDO": "DESIMPEDIDOS",
    "DESEMPEDIDOS": "DESIMPEDIDOS",
    "DESIMPEDIDO": "DESIMPEDIDOS",
}
# Canais estrangeiros que listas brasileiras republicam e o catálogo herda como
# BR pelo prefixo da fonte. O SporTV brasileiro é "SporTV" (um T): "Sport TV N"
# é a grade portuguesa. Eurosport é pan-europeu e o Red Bull TV dessas listas é
# o feed britânico. SportOutdoor.tv é italiano (gto2000), TNA e FloGrappling
# são americanos e o Hard Knocks Fighting é uma promoção de Calgary. Só corrige país herdado (vazio ou BR), nunca um declarado.
_FOREIGN_EDITIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"SPORTTV\d{0,3}\+?"), "PT"),
    (re.compile(r"EUROSPORT\d{0,3}"), "EU"),
    (re.compile(r"REDBULLTV"), "GB"),
    (re.compile(r"SPORTOUTDOORTV"), "IT"),
    (re.compile(r"TNAWRESTLING"), "US"),
    (re.compile(r"HARDKNOCKSFIGHTING"), "CA"),
    (re.compile(r"FLOGRAPPLING"), "US"),
)


def _foreign_edition_country(clean_title: str, country: str) -> str:
    """País real de um canal estrangeiro herdado como brasileiro."""
    if country not in ("", "BR"):
        return country
    title_country, key = _group_key_parts(clean_title)
    if title_country:
        return country
    for pattern, edition in _FOREIGN_EDITIONS:
        if pattern.fullmatch(key):
            return edition
    return country


# Canais que as fontes penduram em grupos de esporte sem serem de esporte:
# "ESPORTES ESTADUAIS" leva a TV educativa que transmite o estadual, "All
# Sports" leva a Globo/Record SP e a palavra-chave "premiere" pegava o
# Universal Premiere. Chave de grupo (sem país) → (prateleira, rótulo do card).
_GENRE_OVERRIDES: dict[str, tuple[str, str]] = {
    "GLOBOSP": ("noticias", "Notícias"),
    "RECORDSP": ("noticias", "Notícias"),
    "TVPARANATURISMO": ("", "Entretenimento"),
    "TVEBAHIA": ("", "Entretenimento"),
    "UNIVERSALPREMIERE": ("filmes-series", "Filmes"),
}


# Logos que fontes penduram em canais de outra marca: uma lista usa a da
# CazéTV em todo feed de evento (Copinha, NBA Pass, UFC Fight Pass...) e outra
# a do Canal Gov. Fragmento da URL → chave que tem direito a ela.
_BORROWED_LOGOS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Caz%C3%A9TV_logo", re.compile(r"CAZETV\d*")),
    ("canal-gov-br", re.compile(r"CANALGOV\w*")),
)


def _borrowed_logo(clean_title: str, logo: str) -> bool:
    """A logo pertence a outra marca e não deve ilustrar este canal."""
    key = _group_key_parts(clean_title)[1]
    return any(
        fragment in logo and not owner.fullmatch(key)
        for fragment, owner in _BORROWED_LOGOS
    )


def _genre_override(clean_title: str) -> tuple[str, str] | None:
    return _GENRE_OVERRIDES.get(_group_key_parts(clean_title)[1])


# Grafias do mesmo canal de esporte que as fontes escrevem de outro jeito.
# Revisão da prateleira de esportes em 2026-09-30:
# - "Sportv N Sinal Extra" são os sinais extras numerados do próprio SporTV;
# - "NBA Pass N" é o NBA League Pass N;
# - jogos avulsos da MLS ("Mls 05 New York RB Vs Inter Miami 7 30 PM ET Sat")
#   são o feed N do MLS Season Pass, que muda de jogo toda rodada;
# - "Furacão TV" é a Rede Furacão do Athletico; Trace Sport(s) Stars e Hard
#   Knock(s) Fighting têm duas grafias; FloGrappling vem com typo.
_KEY_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"SPORTV(\d{1,2})SINALEXTRA"), r"SPORTV\1"),
    (re.compile(r"NBAPASS(\d{0,3})"), r"NBALEAGUEPASS\1"),
    (re.compile(r"MLS0*(\d{1,2})[A-Z].*VS.*"), r"MLSSEASONPASS\1"),
    (re.compile(r"FURACAOTV"), "REDEFURACAO"),
    (re.compile(r"TRACESPORTS?STARS"), "TRACESPORTSTARS"),
    # Os streams "Hard Knocks" dessas listas são a promoção canadense de MMA,
    # não a série da HBO.
    (re.compile(r"HARDKNOCKS?(?:FIGHT(?:ING|CHAMPIONSHIP))?"), "HARDKNOCKSFIGHTING"),
    (re.compile(r"TNAWRESTLING\w*"), "TNAWRESTLING"),
    (re.compile(r"PFL(?:MMA|PROFESSIONALFIGHTERSLEAGUE)"), "PFLMMA"),
    # Número de canal de lista FAST colado na frente ("801 NSports").
    (re.compile(r"\d{3,4}NSPORTS"), "NSPORTS"),
    # O mesmo número FAST na CazéTV ("119 Caze TV") e o Canal OFF grafado só
    # "OFF" nas listas brasileiras (revisão de 2026-12-09).
    (re.compile(r"\d{3,4}CAZETV(\d{0,2})"), r"CAZETV\1"),
    (re.compile(r"OFF"), "CANALOFF"),
    (re.compile(r"FLOGRAPP?LI+NG(?:EVENTOS)?"), "FLOGRAPPLING"),
    (re.compile(r"NFLNETWORK\w*"), "NFLNETWORK"),
    (re.compile(r"NHLNETWORK\w*"), "NHLNETWORK"),
    # "Fifa Plus" e "FIFA+" são o mesmo canal (com ou sem número FAST na frente).
    (re.compile(r"(?:\d{3,5})?FIFAPLUS"), "FIFA+"),
)


# Marcas internacionais com edição por país escrita no nome: "ESPN Brasil 4" é
# a edição brasileira do ESPN 4, não outro canal. A lista é fechada porque em
# nomes comuns o país faz parte da identidade ("TV Brasil", "Canal Brasil").
_EDITION_BRANDS = r"ESPN|DAZN|FOXSPORTS|TNTSPORTS|ELEVENSPORTS|DISNEY\+?|STAR\+"
_EDITION_NAMES = (
    r"BRASIL|BRAZIL|ARGENTINA|MEXICO|CHILE|COLOMBIA|PORTUGAL|ESPANA"
    r"|BRA|ARG|MEX|CHI|COL"
    r"|LATINAMERICA|LATAM|LATIN|LAM|SUR|CENTRO|NORTE"
)
_EDITION_RE = re.compile(
    rf"(?P<brand>{_EDITION_BRANDS})(?P<edition>{_EDITION_NAMES})(?P<number>\d{{0,3}})"
)
# "ESPN 2 Latin America": a edição vem depois do número.
_EDITION_AFTER_RE = re.compile(
    rf"(?P<brand>{_EDITION_BRANDS})(?P<number>\d{{0,3}})(?P<edition>{_EDITION_NAMES})"
)
#: Edição regional, sem país único: o feed latino-americano das marcas.
LATAM = "LATAM"
# Sur, Centro e Norte são os feeds regionais da mesma grade latino-americana.
_LATAM_EDITIONS = frozenset(
    {"LATINAMERICA", "LATAM", "LATIN", "LAM", "SUR", "CENTRO", "NORTE"}
)


def _split_edition(key: str) -> tuple[str, str]:
    """Separa o país escrito no nome de uma marca internacional."""
    match = _EDITION_RE.fullmatch(key) or _EDITION_AFTER_RE.fullmatch(key)
    if not match:
        return "", key
    edition = match.group("edition")
    return (
        LATAM if edition in _LATAM_EDITIONS else _country_code(edition),
        f"{match.group('brand')}{match.group('number')}",
    )


# Modalidades esportivas buscáveis na sidebar ao lado das emissoras. Ordem
# importa só para a exibição; um canal pode ter mais de uma ("ESPN NBA" é NBA).
_SPORT_TAG_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Futebol",
        re.compile(
            # Premiere e PFC saem do registro de famílias: "Premiere" sozinho é
            # também um canal russo de filmes (Viju), e ganhava a tag Futebol.
            r"futebol(?! americano)|f[uú]tbol(?! americano)|soccer"
            r"|brasileir[aã]o|libertadores|champions|premier league|la ?liga"
            r"|bundesliga|canal goat|caz[eé] ?tv|desimpedidos|футбол|paulist[aã]o"
            # Estadual só com contexto: "TV Aliança Catarinense" é canal aberto.
            r"|copinha|copa do (?:brasil|nordeste)"
            r"|(?:campeonato|camp\.?|estadual)\s+(?:catarinense|paranaense|paraibano)"
            r"|(?:catarinense|paranaense|paraibano)\s*(?:\d{4}|s[ée]rie|:)"
            r"|onefootball|\bmls\b|futsal|\blnf\b|furac[aã]o",
            re.I,
        ),
    ),
    ("NBA", re.compile(r"\bnba\b|basquete|basketball|baloncesto", re.I)),
    ("Vôlei", re.compile(r"v[oô]lei|volleyball|voleibol|superliga", re.I)),
    ("NFL", re.compile(r"\bnfl\b|redzone|futebol americano|f[uú]tbol americano", re.I)),
    ("MLB", re.compile(r"\bmlb\b|baseball|beisebol|b[eé]isbol", re.I)),
    ("NHL", re.compile(r"\bnhl\b|hockey|h[oó]quei", re.I)),
    (
        "Lutas",
        re.compile(
            r"\bufc\b|\bmma\b|\bboxe|boxing|boxeo|wrestling|\bwwe\b|\baew\b|\bpfl\b"
            r"|combate|combat\b|\blutas?\b|fight|ringside|bellator|glory|grappl"
            r"|\btna\b",
            re.I,
        ),
    ),
    (
        "Automobilismo",
        re.compile(
            r"\bf1\b|f[oó]rmula ?1|nascar|moto ?gp|indycar|motorsport|racer\b", re.I
        ),
    ),
    ("Tênis", re.compile(r"t[eê]nis|tennis|\batp\b|\bwta\b", re.I)),
    ("Golfe", re.compile(r"\bgolf", re.I)),
)


@lru_cache(maxsize=65536)
def _sport_tags(
    display_name: str, group_raw: str = "", key: str = ""
) -> tuple[str, ...]:
    """Modalidades do card: as da família do registro mais as do nome/grupo."""
    text = f"{display_name} {group_raw}"
    family = channel_families.family_for_key(key) if key else None
    declared = set(family.sports) if family else set()
    return tuple(
        label
        for label, pattern in _SPORT_TAG_RULES
        if label in declared or pattern.search(text)
    )


def _brand_facets(groups: list[dict]) -> list[dict[str, object]]:
    """Filtros da sidebar: modalidades esportivas primeiro, depois emissoras."""
    sports: collections.Counter[str] = collections.Counter()
    brands: collections.Counter[str] = collections.Counter()
    for group in groups:
        sports.update(group.get("sports") or ())
        brand = str(group.get("brand") or group.get("display_name") or "")
        if brand:
            brands[brand] += 1
    order = {label: index for index, (label, _) in enumerate(_SPORT_TAG_RULES)}
    # Só emissoras de verdade, com o mesmo critério do índice (CAT-05).
    networks = channel_index.network_brands(
        (
            str(group.get("brand") or group.get("display_name") or ""),
            (str(v.get("country") or "") for v in group.get("variants") or ()),
            bool(group.get("logo")),
        )
        for group in groups
    )
    return [
        {"brand": label, "count": sports[label], "kind": "sport"}
        for label in sorted(sports, key=lambda label: order[label])
    ] + [
        {"brand": brand, "count": count, "kind": "brand"}
        for brand, count in sorted(brands.items(), key=lambda item: (-item[1], item[0]))
        if brand in networks
    ]


# Pontuação que sobra na marca depois do nome-base: "ESPN 3 FHD*" e
# "3 ESPN. 4K" rendiam as marcas "ESPN 3 *" e "ESPN.".
_BRAND_PUNCT_RE = re.compile(r"[^\w\s+&'/.:!?-]", re.UNICODE)
_BRAND_EDGE_RE = re.compile(r"^[\s.:!?/'-]+|[\s.:!?/'-]+$")


@lru_cache(maxsize=65536)
def _channel_brand(clean_title: str) -> str:
    """Marca/emissora do canal: nome-base SEM país/número final.

    Agrupa famílias: ESPN/BR: ESPN/ESPN 2 -> 'ESPN'; SPORTV/SPORTV 2 ->
    'SPORTV'. País e número continuam disponíveis no grupo para não misturar
    programações distintas. Usado para filtros na sidebar.

    Desde 2026-12-09 a família do registro (``channel_families.json``) vence:
    ESPN Premium, ESPN Extra e ESPNU caem no filtro "ESPN". Fora do registro,
    emoji e símbolos saem antes do nome-base, como na chave do card: "SporTV 3
    🇧🇷 (Op. 3)" rendia a marca "SPORTV 3 🇧🇷", e a repescagem de Esportes não
    reconhecia o SporTV como marca já presente na prateleira.
    """
    family = channel_families.family_for_key(_channel_group_key(clean_title))
    if family is not None:
        return family.brand
    _, without_country = _strip_country_prefix(clean_title)
    stripped = _DECOR_SYMBOL_RE.sub(" ", _NON_BMP_RE.sub(" ", without_country))
    base = _channel_base_name(stripped) if stripped.strip() else ""
    base = re.sub(r"\s{2,}", " ", _BRAND_PUNCT_RE.sub(" ", base))
    base = _BRAND_EDGE_RE.sub("", base) or _channel_base_name(clean_title)
    # Remove um número de canal no final ("ESPN 2" -> "ESPN").
    brand = re.sub(r"\s+\d{1,3}$", "", base).strip()
    # "Premiere Clubes" é uma programação da mesma emissora Premiere.
    # Mantemos o nome completo no card/grupo, mas um único filtro de marca.
    if brand == "PREMIERE" or brand.startswith("PREMIERE "):
        return "PREMIERE"
    compact_brand = re.sub(r"\s+", "", brand)
    if re.fullmatch(r"BAND(?:TV)?(?:SPORTS?|ESPORTES?)", compact_brand):
        return "BAND SPORTS"
    edition = _EDITION_RE.fullmatch(compact_brand) or _EDITION_AFTER_RE.fullmatch(
        re.sub(r"\s+", "", base)
    )
    if edition:
        return re.sub(r"(SPORTS)$", r" \1", edition.group("brand"))
    if re.fullmatch(r"DAZNSPORTS?", compact_brand):
        return "DAZN"
    if _PREMIERE_KEY_RE.fullmatch(compact_brand):
        return "PREMIERE"
    if re.fullmatch(r"BRSPORTS?", compact_brand):
        return "ESPN"
    if compact_brand in _KEY_ALIASES:
        return "DESIMPEDIDOS"
    return brand or base


@lru_cache(maxsize=65536)
def _channel_display_name(clean_title: str) -> str:
    """Nome humano do card sem prefixo técnico de país/qualidade/feed."""
    _, title_without_country = _strip_country_prefix(clean_title)
    t = _strip_provider_noise(_strip_pipe_prefix(title_without_country))
    t = _FAST_CHANNEL_NUMBER_RE.sub("", t)
    t = _SUPERSCRIPT_RE.sub("", t)
    t = _VARIANT_TAG_RE.sub("", t)
    t = _QUALITY_TOKEN_RE.sub(" ", t)
    t = _ALT_FEED_RE.sub(" ", t)
    t = _EDGE_NOISE_RE.sub("", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    # O país também sai do fim: a edição é sinalizada pelo distintivo do card,
    # não pelo nome ("Dazn 1 Br" → "Dazn 1").
    t = _strip_country_suffix(t)[1]
    t = _EDGE_NOISE_RE.sub("", t).strip()
    # mesma normalização de número zero-preenchido do nome-base, para o card não
    # anunciar "Sportv 01" quando o grupo é o SporTV.
    t = _PADDED_FIRST_CHANNEL_RE.sub("", t)
    t = _PADDED_NUM_RE.sub(r"\1", t)
    # normaliza "ESPN2" -> "ESPN 2" mantendo o resto
    t = _GLUED_NUM_RE.sub(r"\1 \2", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t or clean_title.strip()


_TV_LOGO_RAW_BASE = "https://raw.githubusercontent.com/tv-logo/tv-logos/main/countries"
_TV_LOGO_COUNTRIES: tuple[tuple[str, str], ...] = (
    ("brazil", "br"),
    ("portugal", "pt"),
    ("argentina", "ar"),
    ("chile", "cl"),
    ("colombia", "co"),
    ("mexico", "mx"),
    ("spain", "es"),
    ("united-states", "us"),
    ("united-kingdom", "uk"),
)
_TV_LOGO_HINTS: dict[str, tuple[str, ...]] = {
    "A&E": ("brazil/a-and-e-br.png",),
    "ARTE 1": ("brazil/arte1-br.png",),
    "AXN": ("brazil/axn-br.png",),
    "BAND": ("brazil/band-br.png",),
    "BAND NEWS": ("brazil/band-news-br.png",),
    "BAND SPORTS": ("brazil/band-sports-br.png",),
    "BIS": ("brazil/bis-br.png",),
    "CANAL BRASIL": ("brazil/canal-brasil-br.png",),
    "CANAL OFF": ("brazil/canal-off-br.png",),
    "CANAL RURAL": ("brazil/canal-rural-br.png",),
    "CARTOON NETWORK": ("brazil/cartoon-network-br.png",),
    "CARTOONITO": ("brazil/cartoonito-br.png",),
    "CINE CANAL": ("brazil/cine-canal-br.png",),
    "CINEMAX": ("brazil/cinemax-br.png",),
    "CNN BRASIL": ("brazil/cnn-brasil-br.png",),
    "CNN BRASIL MONEY": ("brazil/cnn-brasil-money-br.png",),
    "DISCOVERY KIDS": ("brazil/discovery-kids-br.png",),
    "DISCOVERY TURBO": ("brazil/discovery-turbo-br.png",),
    "DREAMWORKS": ("brazil/dreamworks-channel-br.png",),
    "ESPN 4": ("brazil/espn-4-br.png",),
    "ESPN 5": ("brazil/espn-5-br.png",),
    "ESPN 6": ("brazil/espn-extra-br.png",),
    "FISH TV": ("brazil/fish-tv-br.png",),
    "FOX SPORTS 2": ("brazil/fox-sports-2-br.png",),
    "FUTURA": ("brazil/futura-br.png",),
    "GE TV": ("brazil/ge-tv-br.png",),
    "GLOBO": ("brazil/globo-br.png",),
    "GLOBO NEWS": ("brazil/globo-news-br.png",),
    "GLOOB": ("brazil/gloob-br.png",),
    "GLOOBINHO": ("brazil/gloobinho-br.png",),
    "GNT": ("brazil/gnt-br.png",),
    "HBO": ("brazil/hbo-br.png",),
    "HBO 2": ("brazil/hbo-2-br.png",),
    "HBO FAMILY": ("brazil/hbo-family-br.png",),
    "HBO MUNDI": ("brazil/hbo-mundi-br.png",),
    "HBO PLUS": ("brazil/hbo-plus-br.png",),
    "HBO POP": ("brazil/hbo-pop-br.png",),
    "HBO SIGNATURE": ("brazil/hbo-signature-br.png",),
    "HBO XTREME": ("brazil/hbo-xtreme-br.png",),
    "JOVEM PAN NEWS": ("brazil/jovem-pan-news-br.png",),
    "JOVEM PAN TV": ("brazil/jovem-pan-tv-br.png",),
    "MEGAPIX": ("brazil/megapix-br.png",),
    "MULTISHOW": ("brazil/multishow-br.png",),
    "NOVO TEMPO": ("brazil/novo-tempo-br.png",),
    "PARAMOUNT NETWORK": ("brazil/paramount-network-br.png",),
    "PLAY TV": ("brazil/play-tv-br.png",),
    "PREMIERE": ("brazil/premiere-br.png",),
    "RECORD": ("brazil/record-br.png", "brazil/rede-record-br.png"),
    "RECORD NEWS": ("brazil/record-news-br.png",),
    "REDE TV": ("brazil/rede-tv-br.png",),
    "REDE VIDA": ("brazil/rede-vida-br.png",),
    "RIT": ("brazil/rit-br.png",),
    "SABOR ARTE": ("brazil/sabor-and-arte-br.png",),
    "SABOR & ARTE": ("brazil/sabor-and-arte-br.png",),
    "SBT": ("brazil/sbt-br.png",),
    "SBT NEWS": ("brazil/sbt-news-br.png",),
    "SONY CHANNEL": ("brazil/sony-channel-br.png",),
    "SONY MOVIES": ("brazil/sony-movies-br.png",),
    "SPACE": ("brazil/space-br.png",),
    "SPORTV": ("brazil/sportv-br.png",),
    "SPORTV 2": ("brazil/sportv2-br.png",),
    "SPORTV 3": ("brazil/sportv3-br.png",),
    "STAR CHANNEL": ("brazil/star-channel-br.png",),
    "STUDIO UNIVERSAL": ("brazil/studio-universal-br.png",),
    "TCM": ("brazil/tcm-br.png",),
    "TELECINE ACTION": ("brazil/tele-cine-action-br.png",),
    "TELECINE CULT": ("brazil/tele-cine-cult-br.png",),
    "TELECINE FUN": ("brazil/tele-cine-fun-br.png",),
    "TELECINE PIPOCA": ("brazil/tele-cine-pipoca-br.png",),
    "TELECINE PREMIUM": ("brazil/tele-cine-premium-br.png",),
    "TELECINE TOUCH": ("brazil/tele-cine-touch-br.png",),
    "TERRAVIVA": ("brazil/terraviva-br.png",),
    "TIMES BRASIL CNBC": ("brazil/times-brasil-cnbc-br.png",),
    "TNT": ("brazil/tnt-br.png",),
    "TNT SERIES": ("brazil/tnt-series-br.png",),
}


def _logo_slug(text: str) -> str:
    slug = _strip_accents(text).lower()
    slug = slug.replace("&", " and ")
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    return slug


def _tv_logo_url(path: str) -> str:
    return f"{_TV_LOGO_RAW_BASE}/{quote(path, safe='/')}"


def _append_unique(values: list[str], value: str) -> None:
    normalized = normalize_logo_url(value)
    if normalized and normalized not in {normalize_logo_url(v) for v in values}:
        values.append(normalized)


#: O índice vem da árvore do repositório público; uma falha (sem rede, limite
#: da API) é lembrada por uma hora para a carga do catálogo não esperar de novo.
_TV_LOGO_INDEX_REFRESH_SECONDS = 86_400
_TV_LOGO_INDEX_RETRY_SECONDS = 3_600
_TV_LOGO_INDEX_TIMEOUT_SECONDS = 5
_TV_LOGO_INDEX_LOCK = threading.Lock()
_TV_LOGO_INDEX: tuple[float, TvLogoIndex | None] = (0.0, None)
_TV_LOGO_PATHS: tuple[TvLogoIndex | None, frozenset[str]] = (None, frozenset())


def _tv_logo_index() -> TvLogoIndex:
    """Arquivos que existem no ``tv-logos``, com cache em disco e em memória.

    Sem ele o servidor oferecia até sete nomes de arquivo adivinhados por
    canal sem logo, e a maioria não existe: cada cartão gerava uma fila de
    502 no proxy antes de cair na inicial.
    """
    global _TV_LOGO_INDEX
    now = time.monotonic()
    with _TV_LOGO_INDEX_LOCK:
        loaded_at, cached = _TV_LOGO_INDEX
        if cached is not None:
            ttl = (
                _TV_LOGO_INDEX_REFRESH_SECONDS
                if cached.entries
                else _TV_LOGO_INDEX_RETRY_SECONDS
            )
            if now - loaded_at < ttl:
                return cached
        index = load_tv_logo_index(
            DATA_DIR / "cache" / "tv_logos_index.json",
            timeout_seconds=_TV_LOGO_INDEX_TIMEOUT_SECONDS,
        )
        _TV_LOGO_INDEX = (now, index)
        return index


def _tv_logo_paths(index: TvLogoIndex) -> frozenset[str]:
    global _TV_LOGO_PATHS
    if _TV_LOGO_PATHS[0] is index:
        return _TV_LOGO_PATHS[1]
    paths = frozenset(
        path.removeprefix("countries/")
        for slugs in index.by_country_slug.values()
        for found in slugs.values()
        for path in found
    )
    _TV_LOGO_PATHS = (index, paths)
    return paths


def _logo_candidates_for_channel(
    channel: dict, *, limit: int = 8, index: TvLogoIndex | None = None
) -> list[str]:
    """Ordered logo fallbacks: playlist logo first, then curated public logo DBs.

    Só entra candidato que o índice do ``tv-logos`` confirma. Sem índice
    (primeira carga sem rede), ficam as dicas curadas e nenhum palpite.
    """
    if index is None:
        index = _tv_logo_index()
    known = _tv_logo_paths(index) if index.entries else None
    candidates: list[str] = []
    _append_unique(candidates, channel.get("logo", ""))

    names = [
        channel.get("title", ""),
        _channel_display_name(channel.get("title", "")),
        _channel_base_name(channel.get("title", "")),
    ]
    tvg_id = (channel.get("tvg_id") or "").strip()
    if tvg_id:
        names.append(re.sub(r"\.[a-z]{2,3}$", "", tvg_id, flags=re.IGNORECASE))

    normalized_names: list[str] = []
    for name in names:
        clean = _channel_base_name(name)
        if clean and clean not in normalized_names:
            normalized_names.append(clean)

    for name in normalized_names:
        for path in _TV_LOGO_HINTS.get(name, ()):
            if known is None or path in known:
                _append_unique(candidates, _tv_logo_url(path))

    if known is None:
        return candidates[:limit]
    for name in normalized_names[:2]:
        slug = _logo_slug(name)
        if not slug:
            continue
        compact = re.sub(r"-(\d+)$", r"\1", slug)
        for country, suffix in _TV_LOGO_COUNTRIES:
            for stem in dict.fromkeys((slug, compact)):
                path = f"{country}/{stem}-{suffix}.png"
                if path in known:
                    _append_unique(candidates, _tv_logo_url(path))
            if len(candidates) >= limit:
                return candidates[:limit]
    return candidates[:limit]


# HUB-09: nome legível da fonte no seletor, derivado do nome do registro
# ("rsrch40-alice-tv-m3u" vira "Alice TV"). As mesmas regras estão em
# `friendlySourceName` (Hub, lib/display.ts) e em `ChannelGrouping.kt`; a
# fixture tests/fixtures/source_names.json confere os três.
_SOURCE_PREFIX_RE = re.compile(r"^(?:rsrch|disc|tg|seed|crawl|gh|ext)\d*$")
_SOURCE_TRAILING = frozenset(
    {"m3u", "m3u8", "list", "lista", "playlist", "index", "raw", "main", "master"}
)
_SOURCE_TRAILING_RE = re.compile(r"^(?:m3u8?|lista|list)\d+$|^\d+$")
_SOURCE_ACRONYMS = frozenset(
    {"tv", "fm", "am", "hd", "tcl", "uk", "us", "iptv", "fast", "hls", "epg", "vod"}
)
_SOURCE_ACRONYM_RE = re.compile(r"^(?:tv|fm)\d+$")


def _friendly_source_name(slug: str) -> str:
    """Nome legível da fonte; ``Fonte`` quando nada sobra do nome técnico."""
    tokens = [t for t in re.split(r"[-_.\s]+", slug.strip().lower()) if t]
    start = 0
    country = False
    while start < len(tokens):
        token = tokens[start]
        if _SOURCE_PREFIX_RE.match(token) or token == "global":
            start += 1
        elif not country and re.fullmatch(r"[a-z]{2}", token):
            # Só um código de país: "br-rc" é a fonte "Rc".
            country = True
            start += 1
        else:
            break
    end = len(tokens)
    while end > start and (
        tokens[end - 1] in _SOURCE_TRAILING
        or _SOURCE_TRAILING_RE.match(tokens[end - 1])
    ):
        end -= 1
    words = [
        token.upper()
        if token in _SOURCE_ACRONYMS or _SOURCE_ACRONYM_RE.match(token)
        else token[0].upper() + token[1:]
        for token in tokens[start:end]
    ]
    return " ".join(words) or "Fonte"


def _variant_label(channel: dict) -> str:
    """Rótulo curto da variante para o popup: 'FHD · Alice TV [ALTER]'."""
    quality = channel.get("quality", "SD")
    source = _friendly_source_name(channel.get("source", "") or "")
    title = channel.get("title", "")
    tag_match = _VARIANT_TAG_RE.search(title)
    tag = tag_match.group(0).strip() if tag_match else ""
    sup = _SUPERSCRIPT_RE.search(title)
    extra = ""
    if tag:
        extra = f" {tag}"
    elif sup:
        extra = f" alt{sup.group(0)}"
    return f"{quality} · {source}{extra}"


def _decor_noise_score(name: str) -> int:
    """Quantidade de emoji/símbolo decorativo num nome de canal."""
    return len(_NON_BMP_RE.findall(name)) + len(_DECOR_SYMBOL_RE.findall(name))


_DRACO_LOGO = "https://img.nnl.pw/draco/{}.png"
_CAZETV_LOGO = "https://raw.githubusercontent.com/iprtl/p1/master/logo/cazetv.webp"
_SPORTYNET_LOGO = (
    "https://media.licdn.com/dms/image/v2/D4D0BAQHMo-XwSe9VaA/company-logo_200_200/"
    "B4DZfqS6OLHAAM-/0/1751982515588/sportynetbrasil_logo"
    "?e=2147483647&v=beta&t=MlJxly_3QTRXxzdgcf_cp6gr-sfEdtsOPRb1jDKiz20"
)


def _numbered(name: str, logo: str) -> Callable[[str], tuple[str, str]]:
    """Nome da família com o número do canal ("Copinha 3"); 1 fica sem número."""
    return lambda n: (f"{name} {int(n)}" if n and int(n) > 1 else name, logo)


_WIKI_PT = "https://upload.wikimedia.org/wikipedia/pt"
_WIKI_COMMONS_THUMB = "https://upload.wikimedia.org/wikipedia/commons/thumb"
# Famílias numeradas de esporte (revisão de 2026-09-30): canais de campeonato,
# feeds de streaming e ligas. Muitas chegavam com a logo da CazéTV, que uma
# fonte pendura em todo feed de evento. Chave sem país → (nome, logo); logo
# vazia deixa o card com a logo da própria variante ou as iniciais.
_SPORT_FAMILIES: tuple[tuple[str, str, str], ...] = (
    (
        "CANALGOAT",
        "Canal GOAT",
        "https://canalgoat.com.br/static/img/canal-goat-logo-yellow.png",
    ),
    ("COMBATE", "Combate", _DRACO_LOGO.format("combate")),
    # As listas grafam "Canal OFF" e só "OFF"; o card fica com o nome oficial.
    ("CANALOFF", "Canal OFF", ""),
    ("GETV", "ge TV", _DRACO_LOGO.format("ge-tv")),
    ("PAULISTAOPLAY", "Paulistão Play", f"{_WIKI_PT}/1/1c/Paulist%C3%A3o_2026.png"),
    ("PAULISTAOYT", "Paulistão YouTube", f"{_WIKI_PT}/1/1c/Paulist%C3%A3o_2026.png"),
    ("PARANAENSE", "Paranaense", f"{_WIKI_PT}/d/d0/ParanaenseFutebol.png"),
    (
        "CATARINENSE",
        "Catarinense",
        f"{_WIKI_COMMONS_THUMB}/8/86/Campeonatocatarinense2026.jpg/"
        "500px-Campeonatocatarinense2026.jpg",
    ),
    ("CAMPEONATOPARAIBANO", "Paraibano", ""),
    (
        "COPINHA",
        "Copinha",
        f"{_WIKI_COMMONS_THUMB}/e/ee/Logo_Copinha_2026.png/500px-Logo_Copinha_2026.png",
    ),
    ("COPADOBRASIL", "Copa do Brasil", f"{_WIKI_PT}/9/96/CopaDoBrasil.png"),
    (
        "COPADONORDESTE",
        "Copa do Nordeste",
        f"{_WIKI_PT}/4/46/Logo_da_Copa_do_Nordeste.jpg",
    ),
    ("CAMPALEMAO", "Bundesliga", f"{_WIKI_PT}/f/f9/Bundesliga_logo_%282017%29.png"),
    ("LNF", "LNF Futsal", f"{_WIKI_PT}/e/ee/LogoLNF.png"),
    (
        "SUPERLIGAVOLEI",
        "Superliga de Vôlei",
        f"{_WIKI_PT}/d/d0/Superligamasculinalogo.png",
    ),
    (
        "FURACAOPLAY",
        "Furacão Play",
        f"{_WIKI_COMMONS_THUMB}/4/43/Athletico_Paranaense_%28Logo_2019%29.svg/"
        "500px-Athletico_Paranaense_%28Logo_2019%29.svg.png",
    ),
    (
        "REDEFURACAO",
        "Rede Furacão",
        f"{_WIKI_COMMONS_THUMB}/4/43/Athletico_Paranaense_%28Logo_2019%29.svg/"
        "500px-Athletico_Paranaense_%28Logo_2019%29.svg.png",
    ),
    (
        "MLSSEASONPASS",
        "MLS Season Pass",
        f"{_WIKI_COMMONS_THUMB}/c/c7/Major_League_Soccer_logo.svg/"
        "500px-Major_League_Soccer_logo.svg.png",
    ),
    (
        "NBALEAGUEPASS",
        "NBA League Pass",
        f"{_TV_LOGO_RAW_BASE}/united-states/nba-league-pass-us.png",
    ),
    (
        "NBABRASIL",
        "NBA Brasil",
        f"{_TV_LOGO_RAW_BASE}/united-states/nba-league-pass-us.png",
    ),
    (
        "UFCFIGHTPASS",
        "UFC Fight Pass",
        f"{_TV_LOGO_RAW_BASE}/united-states/ufc-fight-pass-us.png",
    ),
    (
        "DISNEY\\+FUTEBOL",
        "Disney+ Futebol",
        f"{_TV_LOGO_RAW_BASE}/international/disney-plus-int.png",
    ),
    (
        "DISNEY\\+TENIS",
        "Disney+ Tênis",
        f"{_TV_LOGO_RAW_BASE}/international/disney-plus-int.png",
    ),
    (
        "NFLNETWORK",
        "NFL Network",
        f"{_TV_LOGO_RAW_BASE}/united-states/nfl-network-us.png",
    ),
    (
        "NHLNETWORK",
        "NHL Network",
        f"{_TV_LOGO_RAW_BASE}/united-states/nhl-network-us.png",
    ),
    (
        "TENNISCHANNEL",
        "Tennis Channel",
        f"{_TV_LOGO_RAW_BASE}/united-states/tennis-channel-us.png",
    ),
    (
        "TRACESPORTSTARS",
        "Trace Sport Stars",
        f"{_TV_LOGO_RAW_BASE}/france/trace-sport-stars-fr.png",
    ),
    ("ZAPPINGSPORTS", "Zapping Sports", ""),
    ("FSPORTS", "F Sports", ""),
)


# Marcas de esporte que valem em qualquer edição (o card pode ser BR, US,
# CA, IT...): mesmo nome e logo oficial seja qual for o país. Revisão de
# 2026-09-30 — várias chegavam sem logo ou com uma logo por fonte.
# Arte oficial do NSports. O site nsports.com.br devolve HTML para o
# User-Agent do proxy de logos, então vale a cópia usada pelas fontes.
_NSPORTS_LOGO = "https://i.imgur.com/7QnJojr.png"
_COUNTRY_PREFIX_ALTERNATION = "|".join(sorted(code.upper() for code in COUNTRY_LABELS))
_INTL_SPORT_FAMILIES: tuple[tuple[str, str, str], ...] = (
    (
        "NSPORTS",
        "NSports",
        _NSPORTS_LOGO,
    ),
    (
        "NSPORTS2SC",
        "NSports 2 SC",
        _NSPORTS_LOGO,
    ),
    ("ONEFOOTBALL", "OneFootball", "https://onefootball.com/next-assets/favicon.png"),
    (
        "SPORTOUTDOORTV",
        "SportOutdoor.tv",
        "https://tvpnlogopeu.samsungcloud.tv/platform/image/sourcelogo/vc/00/02/34/"
        "ITBA3300022EA_20260113T032817SQUARE.png",
    ),
    (
        "PFLMMA",
        "PFL MMA",
        f"{_WIKI_COMMONS_THUMB}/5/56/Professional_Fighters_League_Primary_Logo.jpg/"
        "500px-Professional_Fighters_League_Primary_Logo.jpg",
    ),
    (
        "TNAWRESTLING",
        "TNA Wrestling",
        "https://images.pluto.tv/channels/62ea4dadce395f0007086df2/colorLogoPNG.png",
    ),
    (
        "HARDKNOCKSFIGHTING",
        "Hard Knocks Fighting",
        "https://upload.wikimedia.org/wikipedia/commons/9/90/HK_Logo_Wiki.png",
    ),
    (
        "FLOGRAPPLING",
        "FloGrappling",
        "https://d6fm3yzmawlcs.cloudfront.net/favicons/new-favicon/apple-touch-icon.png",
    ),
)


# Famílias brasileiras com nome e logo padronizados. As fontes grafam o mesmo
# canal de dez jeitos ("sportv", "SPORTV 2 HD", "Sportv 02") e cada uma traz a
# própria logo; o card mudava de cara conforme a variante principal. Chave é a
# chave de grupo completa (país + nome); valor é (nome, logo).
_CANONICAL_FAMILIES: tuple[
    tuple[re.Pattern[str], Callable[[str], tuple[str, str]]], ...
] = (
    (
        re.compile(r"BRESPN(\d?|PREMIUM|EXTRA)"),
        lambda n: (
            f"ESPN {n.title() if n.isalpha() else n}".strip(),
            _DRACO_LOGO.format(f"espn-{n.lower()}" if n else "espn")
            if n in ("", "2", "3", "4", "5", "6", "PREMIUM", "EXTRA")
            else "",
        ),
    ),
    (
        re.compile(r"BRSPORTV(\d?)"),
        lambda n: (
            f"SporTV {n}".strip(),
            _DRACO_LOGO.format(f"sportv{n}" if n in ("2", "3") else "sportv"),
        ),
    ),
    (
        re.compile(r"BRPREMIERE(\d)"),
        lambda n: (f"Premiere {n}", _DRACO_LOGO.format("premiere")),
    ),
    (
        re.compile(r"BRPREMIERE(CLUBES\+?|B)"),
        lambda suffix: (
            {"CLUBES": "Premiere Clubes", "CLUBES+": "Premiere Clubes +"}.get(
                suffix, f"Premiere {suffix}"
            ),
            _DRACO_LOGO.format("premiere"),
        ),
    ),
    (
        # Praças de São Paulo com nome e logo da rede: a fonte do Globo SP
        # mandava a logo do Canal Gov.
        re.compile(r"BR(GLOBO|RECORD)SP()"),
        lambda network: (
            f"{network.title()} SP",
            _DRACO_LOGO.format("globo" if network == "GLOBO" else "rede-record"),
        ),
    ),
    (
        re.compile(r"BRBANDSPORTS(\d?)"),
        lambda n: (f"BandSports {n}".strip(), _DRACO_LOGO.format("band-sports")),
    ),
    (
        re.compile(r"BRXSPORTS(\d?)"),
        # O draco só tem a logo do canal principal; o número fica no nome.
        lambda n: (f"X Sports {n}".strip(), _DRACO_LOGO.format("x-sports")),
    ),
    (
        re.compile(r"BRSPORTYNET(\d?)"),
        # A logo da Wikipédia é traço preto em fundo transparente e some no
        # card escuro; esta é a da própria emissora.
        lambda n: (f"SportyNet {n}".strip(), _SPORTYNET_LOGO),
    ),
    *(
        (re.compile(rf"BR{key}(\d{{0,2}})"), _numbered(name, logo))
        for key, name, logo in _SPORT_FAMILIES
    ),
    *(
        (
            # Prefixo só de país real: sem a lista, "WINSPORTS" virava "WI" +
            # "NSPORTS" e o Win Sports ganhava a logo do NSports.
            re.compile(rf"(?:{_COUNTRY_PREFIX_ALTERNATION})?{key}(\d{{0,2}})"),
            _numbered(name, logo),
        )
        for key, name, logo in _INTL_SPORT_FAMILIES
    ),
    (
        re.compile(r"BRCAZETV(\d?)"),
        lambda n: (f"CazéTV {int(n or 1):02d}", _CAZETV_LOGO),
    ),
    (
        re.compile(r"BRDAZN(\d?)"),
        # Logos numeradas oficiais (tv-logos). As fontes mandavam logos do
        # Eleven e da versão portuguesa nos cards do DAZN.
        lambda n: (
            f"DAZN {n or 1}",
            f"{_TV_LOGO_RAW_BASE}/belgium/dazn-{n or 1}-be.png"
            if (n or "1") in "123456"
            else "",
        ),
    ),
)


@lru_cache(maxsize=1)
def _canonical_logo_urls() -> frozenset[str]:
    """Logos das famílias padronizadas, liberadas no proxy de logos.

    O proxy só serve logos que aparecem no catálogo; estas vêm do código, não
    da playlist, e sem a liberação o card ficava com a logo quebrada.
    """
    keys = [
        f"BR{family}{number}"
        for family in (
            "ESPN",
            "SPORTV",
            "PREMIERE",
            "CAZETV",
            "DAZN",
            "BANDSPORTS",
            "XSPORTS",
            "SPORTYNET",
            "GLOBOSP",
            "RECORDSP",
        )
        for number in ("", *map(str, range(1, 10)))
    ] + ["BRPREMIERECLUBES", "BRESPNPREMIUM", "BRESPNEXTRA"]
    keys += [f"BR{key.replace(chr(92), '')}" for key, _, _ in _SPORT_FAMILIES]
    keys += [key for key, _, _ in _INTL_SPORT_FAMILIES]
    urls = set()
    for key in keys:
        canonical = _canonical_presentation(key)
        if canonical and canonical[1]:
            urls.add(normalize_logo_url(canonical[1]))
    return frozenset(urls)


def _canonical_presentation(key: str) -> tuple[str, str] | None:
    """Nome e logo oficiais de uma família padronizada, se a chave for dela."""
    for pattern, build in _CANONICAL_FAMILIES:
        match = pattern.fullmatch(key)
        if match:
            return build(match.group(1))
    return None


def _pick_display_name(candidates: list[str]) -> str:
    """Nome do grupo: o mais limpo entre as variantes.

    Agrupar grafias diferentes faz o nome exibido virar loteria — a variante
    que chegar primeiro decide. "Cazetv 🇧🇷⚽️🎾🏐" e "CazeTV" nomeiam o mesmo
    canal, e só o segundo cabe num card. Vence quem tem menos enfeite; empate
    fica com o primeiro visto, para o nome não oscilar entre execuções.
    """
    if not candidates:
        return ""
    # Grafia que só existe como apelido ("Pfc", "DESEMPEDIDO") perde para o
    # nome oficial quando ele aparece em alguma variante.
    official = [
        name
        for name in candidates
        if re.sub(r"[^A-Z]", "", _strip_accents(name).upper()) not in _KEY_ALIASES
    ]
    best = min(
        official or candidates, key=lambda name: (_decor_noise_score(name), len(name))
    )
    return _tidy_display_name(best)


# Enfeite nas pontas do nome: estrela, bandeira, emoji ("☆ Drive Channel 🇧🇷").
# Só as pontas: "Canal+" e "Yes!" seguem como estão, e o "#0" do Movistar
# também, porque "#" não conta como enfeite.
_DISPLAY_EDGE_DECOR_RE = re.compile(
    r"^(?:[\s\U00010000-\U0010FFFF\u2190-\u2BFF\u2600-\u27BF\uFE0F]+)"
    r"|(?:[\s\U00010000-\U0010FFFF\u2190-\u2BFF\u2600-\u27BF\uFE0F]+)$"
)


def _tidy_display_name(name: str) -> str:
    """Nome do card sem enfeite nas pontas; vazio volta o original."""
    return _DISPLAY_EDGE_DECOR_RE.sub("", name).strip() or name


def _pick_group_label(votes: "collections.Counter[str]") -> str:
    """Escolhe o rótulo de categoria de um grupo a partir das suas variantes.

    O mesmo canal chega por fontes que o arquivam de formas diferentes: uma diz
    "Sports", outra "TCL Brasil". O pipeline canonizou cada entrada isolada, mas
    quem só tinha grupo genérico caiu para o país ("Brasil") ou "Geral".

    Gênero vence país/fallback porque diz mais sobre o canal — era o que fazia
    CazéTV e XSPORTS sumirem de "Esportes". Entre rótulos do mesmo tipo, vence o
    mais votado; empate resolve pela ordem alfabética, para o resultado não
    depender da ordem em que as fontes foram lidas.
    """
    if not votes:
        return ""
    genre_votes = {
        label: count
        for label, count in votes.items()
        if label in CANONICAL_GENRE_LABELS
    }
    pool = genre_votes or dict(votes)
    return min(pool.items(), key=lambda item: (-item[1], item[0]))[0]


# Grafia zero-preenchida do canal: "Dazn 01", "Sportv 03 UHD". O `\s|$` no fim
# evita casar o "04" de "Dazn Sports 04" como se fosse o stem "Dazn".
_PADDED_FAMILY_RE = re.compile(r"^(?P<stem>.+?)\s+0\d+(?:\s|$)")
#: Nome-base terminado em " 1" sem zero à esquerda ("DAZN 1", "ARTE 1").
_TRAILING_ONE_RE = re.compile(r"^(?P<stem>.+?)\s+1$")


def _first_channel_aliases(channels: list[dict]) -> dict[str, str]:
    """Funde o card "MARCA 1" no card "MARCA" quando as duas grafias existem.

    Fontes diferentes numeram a mesma família de dois jeitos: `br-galsfw-live`
    escreve "Dazn 01 HD"…"Dazn 05 HD" e `disc-zaman-topu` escreve "Dazn 1"…
    "Dazn 5". `_base_name_parts` apaga o "01" (é o canal-base) mas preserva o
    "1" — porque um número sem zero costuma ser nome de verdade ("Arte 1" e
    "arte" são canais diferentes, assim como RTP 1, RAI 1, TF1). O resultado é
    que só o canal 1 do DAZN rachava em dois cards, enquanto 2..5 casavam.

    A fusão só acontece com EVIDÊNCIA no catálogo: o mesmo stem precisa
    aparecer com zero à esquerda ("Dazn 0N") E o card-alvo ("DAZN") precisa
    existir. No catálogo atual isso separa o DAZN dos outros 109 candidatos a
    "MARCA 1", que seguem intactos.
    """
    padded_stems: set[str] = set()
    keys: set[str] = set()
    candidates: dict[str, str] = {}
    for ch in channels:
        clean = _clean_title(ch["title"])
        key = _channel_group_key(ch["title"])
        keys.add(key)
        # Grafia crua (sem a normalização do número) revela quem usa "0N".
        _, bare = _strip_country_suffix(_strip_pipe_prefix(clean))
        padded = _PADDED_FAMILY_RE.match(bare)
        if padded:
            padded_stems.add(_strip_accents(padded.group("stem")).upper().strip())
        one = _TRAILING_ONE_RE.match(_base_name_parts(clean)[1])
        if one and key.endswith("1"):
            candidates[key] = one.group("stem")
    aliases: dict[str, str] = {}
    for key, stem in candidates.items():
        target = key[:-1]
        if stem in padded_stems and target and target in keys:
            aliases[key] = target
    aliases.update(_fast_number_aliases(keys))
    return aliases


_FAST_NUMBER_KEY_RE = re.compile(r"(?P<number>\d{3,5})(?P<rest>[A-Z].*)")
_FAST_NUMBER_TITLE_RE = re.compile(r"^\d{3,5}\s+(?=\D)")


def _fast_number_aliases(keys: set[str]) -> dict[str, str]:
    """Funde "822 SFT Combat" e "2338 Racer Brasil" no card sem o número.

    Listas FAST põem a posição do canal na frente do nome, e cada lista usa um
    número: no run ``2057cb55`` havia "822 SFT Combat", "2330 SFT Combat" e
    "3060 SFT Combat" em cards separados, ordenados antes do "A". A fusão só
    acontece com evidência: o nome sem número existe como outro card, ou
    aparece com dois números diferentes. "360 TuneBox" e "1001 Noites" seguem
    intactos.
    """
    numbered: dict[str, set[str]] = {}
    for key in keys:
        match = _FAST_NUMBER_KEY_RE.fullmatch(key)
        if match:
            numbered.setdefault(match.group("rest"), set()).add(key)
    aliases: dict[str, str] = {}
    for rest, variants in numbered.items():
        if rest in keys or len(variants) >= 2:
            for key in variants:
                aliases[key] = rest
    return aliases


def _group_countries(group: dict) -> set[str]:
    """Edições de um card, em maiúsculas ("" = sem país declarado)."""
    codes = group.get("countries")
    if not isinstance(codes, list):
        codes = [group.get("country") or ""]
    return {str(code or "").upper() for code in codes}


def _edition_rank(country: str) -> int:
    """Ordem das edições num card: Brasil, sem país, América Latina, o resto."""
    return {"BR": 0, "": 1, LATAM: 2}.get(country, 3)


#: Prefixo da chave do card de rádio e marca que reúne as rádios no filtro.
_RADIO_KEY_PREFIX = "RADIO"
_RADIO_BRAND = "RADIO"


def _build_channel_groups(
    channels: list[dict],
    aliases: dict[str, str] | None = None,
    *,
    by_country: bool = False,
    brazilian_keys: Set[str] | None = None,
) -> list[dict]:
    """Agrupa canais por nome-base, preservando variantes (fonte/qualidade).

    Com ``by_country`` (Hub, catálogo móvel e índice) cada país tem o seu card.
    A playlist por país já recebe os canais recortados e não separa. Quem monta
    só uma parte do catálogo passa ``brazilian_keys`` do catálogo inteiro.

    Mantém a ordem de primeira aparição dos grupos (a lista de entrada já vem
    ordenada pelo profile). Variantes ordenadas por qualidade desc e fonte.
    Variantes com mesma URL são deduplicadas. `aliases` vem de
    `_first_channel_aliases` e reúne as duas grafias do canal 1.
    """
    aliases = aliases or {}
    groups: dict[str, dict] = {}
    order: list[str] = []
    for ch in channels:
        raw_key = _channel_group_key(ch["title"])
        key = aliases.get(raw_key, raw_key)
        display_name = _channel_display_name(ch["title"])
        if key != raw_key and raw_key.endswith(key):
            # Card fundido sem o número FAST: o nome também perde o número.
            display_name = _FAST_NUMBER_TITLE_RE.sub("", display_name) or display_name
        brand = _channel_brand(ch["title"])
        # Rádio tem card próprio: a rádio ESPN americana, a Latina francesa e a
        # KiKA alemã caíam dentro do card de TV homônimo, e escolher a variante
        # tocava só áudio. "Rádio ESPN" e a rádio "ESPN" viram o mesmo card.
        if _channel_is_radio(ch):
            if not key.startswith(_RADIO_KEY_PREFIX):
                key = f"{_RADIO_KEY_PREFIX}{key}"
            if not re.match(r"r[aá]dio\b", display_name, re.I):
                display_name = f"Rádio {display_name}"
            brand = _RADIO_BRAND
        # O país é da fonte (edição), não do card: o que o título declara vale
        # mais que o do catálogo, que costuma ser o da lista que a publicou.
        # BR ou US declarado na entrada vence também a regra por nome, que
        # punha todo DAZN no Brasil e lê "This Is Us" como edição dos EUA.
        edition = (
            ch.get("declared_edition")
            or _title_group_country(ch["title"])
            or _catalog_country((ch.get("catalog") or {}).get("country"))
        )
        if not edition and not key.startswith(_RADIO_KEY_PREFIX):
            # Família que só existe no Brasil: a variante sem país é a edição
            # brasileira. Sem isso Premiere 5 a 8 não tinham país nenhum e o
            # filtro Brasil não os achava.
            family = channel_families.family_for_key(key)
            if family is not None and family.country:
                edition = family.country
        logo_candidates = ch.get("logo_candidates") or []
        base_key = key
        if by_country:
            key = _country_card_key(key, edition)
        state = ch.get("br_state") if edition == "BR" else ""
        if state:
            # Algumas siglas já saíram como país e outras ficaram no nome.
            # A mesma UF no título ou nos metadados deve gerar a mesma chave.
            if key.endswith(state) and re.fullmatch(
                r"(?:REDE)?(?:GLOBO|BAND|SBT|RECORD(?:TV)?|REDETV|TVCULTURA)", key[:-2]
            ):
                key = base_key = key[:-2]
            key = f"{key}@BR-{state}"
        grp = groups.get(key)
        if grp is None:
            grp = {
                "key": key,
                "_base_key": base_key,
                "_state": state,
                "display_name": display_name,
                "_display_candidates": [],
                "brand": brand,
                "logo": ch.get("logo", ""),
                "logo_candidates": [],
                "_has_explicit_logo": bool(ch.get("logo", "")),
                "group": ch.get("group", ""),
                "group_raw": ch.get("group_raw", ""),
                "genre": ch.get("genre", ""),
                "_seen_urls": set(),
                "_group_votes": collections.Counter(),
                "variants": [],
            }
            groups[key] = grp
            order.append(key)
        if ch.get("group"):
            grp["_group_votes"][ch["group"]] += 1
        grp["_display_candidates"].append(display_name)
        for logo in logo_candidates:
            _append_unique(grp["logo_candidates"], logo)
        if ch.get("logo") and not grp["_has_explicit_logo"]:
            # Um candidato gerado não deve impedir uma logo explícita da playlist.
            grp["logo"] = ch["logo"]
            grp["_has_explicit_logo"] = True
        elif not grp["logo"] and grp["logo_candidates"]:
            grp["logo"] = grp["logo_candidates"][0]
        url = ch.get("url", "")
        if url in grp["_seen_urls"]:
            continue
        grp["_seen_urls"].add(url)
        grp["variants"].append(
            {
                "id": ch["id"],
                "title": ch["title"],
                "url": url,
                "headers": ch.get("headers", {}),
                "logo": ch.get("logo", ""),
                "logo_candidates": logo_candidates,
                "group": ch.get("group", ""),
                "group_raw": ch.get("group_raw", ""),
                "genre": ch.get("genre", ""),
                "source": ch.get("source", ""),
                "quality": ch.get("quality", "SD"),
                "country": edition,
                "tvg_id": ch.get("tvg_id", ""),
                "catalog": ch.get("catalog", {}),
                "categories": ch.get("categories", []),
                "label": _variant_label(ch),
            }
        )

    result: list[dict] = []
    for key in order:
        grp = groups[key]
        base_key = grp["_base_key"]
        # Edição brasileira primeiro (o app é em português), depois a sem país
        # declarado; dentro da edição, a melhor qualidade.
        variants = sorted(
            grp["variants"],
            key=lambda v: (
                _edition_rank(v["country"]),
                v["country"],
                -_QUALITY_RANK.get(v["quality"], 0),
                v["source"],
                v["title"],
            ),
        )
        qualities = sorted(
            {v["quality"] for v in variants},
            key=lambda q: -_QUALITY_RANK.get(q, 0),
        )
        grp["group"] = _pick_group_label(grp["_group_votes"]) or grp["group"]
        # O card mostra a edição que abre (a da variante principal) e lista
        # todas, para o filtro de país achar o canal por qualquer uma.
        grp["country"] = variants[0]["country"] if variants else ""
        countries = sorted(
            {v["country"] for v in variants},
            key=lambda code: (_edition_rank(code), code),
        )
        grp["display_name"] = (
            _pick_display_name(grp["_display_candidates"]) or grp["display_name"]
        )
        # As famílias padronizadas são brasileiras; o card que tem a edição
        # brasileira (ou sem país) usa a logo oficial em todas as edições.
        canonical = _canonical_presentation(base_key) or (
            _canonical_presentation(f"BR{base_key}")
            if countries and countries[0] in ("BR", "")
            else None
        )
        if canonical:
            grp["display_name"], canonical_logo = canonical
            if canonical_logo:
                # Logo oficial da família em todas as variantes: o card mostra
                # a logo da variante principal, que muda com a qualidade.
                grp["logo"] = canonical_logo
                grp["logo_candidates"] = [canonical_logo] + [
                    logo for logo in grp["logo_candidates"] if logo != canonical_logo
                ]
                for variant in variants:
                    variant["logo"] = canonical_logo
                    variant["logo_candidates"] = [canonical_logo] + [
                        logo
                        for logo in variant.get("logo_candidates") or []
                        if logo != canonical_logo
                    ]
        if (state := grp["_state"]) and not re.search(
            rf"\b{state}\b", grp["display_name"], re.I
        ):
            grp["display_name"] += f" {state}"
        result.append(
            {
                "key": key,
                "display_name": grp["display_name"],
                "brand": grp["brand"],
                "sports": list(
                    _sport_tags(grp["display_name"], grp["group_raw"], base_key)
                ),
                "logo": grp["logo"],
                "logo_candidates": grp["logo_candidates"],
                "group": grp["group"],
                "group_raw": grp["group_raw"],
                "genre": grp["genre"],
                "country": grp["country"],
                "countries": countries,
                "quality": qualities[0] if qualities else "SD",
                "qualities": qualities,
                "variant_count": len(variants),
                "catalog": variants[0].get("catalog", {}) if variants else {},
                "categories": sorted(
                    {
                        category
                        for variant in variants
                        for category in variant.get("categories", [])
                    }
                ),
                "primary": variants[0],
                "variants": variants,
                "_canonical_logo": bool(canonical and canonical[1]),
            }
        )
    _harmonize_family_logos(result)
    if by_country:
        if brazilian_keys is None:
            brazilian_keys = _brazilian_card_keys(result)
        _release_unknown_keys(result, brazilian_keys)
    for group in result:
        group.pop("_canonical_logo", None)
    return result


def _brazilian_card_keys(groups: list[dict]) -> frozenset[str]:
    return frozenset(group["key"] for group in groups if group["country"] == "BR")


def _logo_provider(url: str) -> str:
    """Quem desenhou a logo: host e pasta ("img.nnl.pw/draco")."""
    parts = urlsplit(url)
    return f"{parts.netloc.lower()}{parts.path.rsplit('/', 1)[0]}"


def _harmonize_family_logos(groups: list[dict]) -> None:
    """Mesmo desenho de logo em toda a família (ESPN, ESPN 2…ESPN 7).

    Cada card pegava a logo da fonte que chegou primeiro, e a prateleira
    mostrava cinco estilos para a mesma marca. Aqui vence o provedor de logo
    que cobre mais cards da família (a logo oficial, quando existe, já conta
    a favor); cada card troca para a logo DELE nesse provedor. Card sem logo
    daquele provedor mantém a sua: logo não se inventa.
    """
    by_brand: dict[str, list[dict]] = collections.defaultdict(list)
    for group in groups:
        by_brand[str(group.get("brand") or "")].append(group)
    for brand, members in by_brand.items():
        if not brand or len(members) < 2:
            continue
        options: list[dict[str, str]] = []
        for group in members:
            found: dict[str, str] = {}
            urls = [group.get("logo") or "", *(group.get("logo_candidates") or [])]
            urls += [v.get("logo") or "" for v in group.get("variants") or []]
            for url in urls:
                if url.startswith(("http://", "https://")):
                    found.setdefault(_logo_provider(url), url)
            options.append(found)
        votes: collections.Counter[str] = collections.Counter()
        for group, found in zip(members, options):
            for provider in found:
                # A logo oficial pesa mais: é o padrão que a família já usa.
                votes[provider] += (
                    3
                    if group.get("_canonical_logo")
                    and (provider == _logo_provider(group.get("logo") or ""))
                    else 1
                )
        if not votes:
            continue
        best, count = min(votes.items(), key=lambda item: (-item[1], item[0]))
        if count < 2:
            continue
        for group, found in zip(members, options):
            logo = found.get(best)
            if not logo or group.get("_canonical_logo") or logo == group.get("logo"):
                continue
            group["logo"] = logo
            group["logo_candidates"] = [logo] + [
                url for url in group.get("logo_candidates") or [] if url != logo
            ]
            for variant in group.get("variants") or []:
                variant["logo"] = logo


def _channel_family(channel: dict) -> channel_families.Family | None:
    """Família do registro, nunca para rádio (ESPN Radio não é o canal ESPN)."""
    if _channel_is_radio(channel):
        return None
    return channel_families.family_for_key(_channel_group_key(channel["title"]))


def _channel_is_radio(channel: dict) -> bool:
    return channel_families.is_radio(
        str(channel.get("raw_title") or channel["title"]),
        str(channel.get("group", "")),
        str(channel.get("group_raw", "")),
    )


def _profile_matches_channel(channel: dict, profile: dict) -> bool:
    # Conteúdo adulto (base de referência ou marcação local) não entra em
    # prateleira nenhuma: fica só em "Todos".
    if channel.get("nsfw"):
        return False
    shelf = _CATEGORY_MAP.get(str(profile.get("slug", "")))
    override = _genre_override(channel["title"])
    if override and shelf != override[0]:
        return False
    title_lower = channel["title"].lower()
    group_lower = channel["group"].lower()
    source = channel.get("source", "")

    sources = profile.get("sources", [])
    if sources and source not in sources:
        return False

    include = [kw.lower() for kw in profile.get("include", [])]
    if include:
        # Palavra inteira, e palavra de família só para a família: ver
        # `channel_families.keyword_matches`.
        family = _channel_family(channel)
        family_id = family.id if family else ""
        if not any(
            channel_families.keyword_matches(kw, title_lower, family_id)
            or channel_families.keyword_matches(kw, group_lower, family_id)
            for kw in include
        ):
            return False
        if (
            shelf
            and channel_families.radio_blocked(shelf)
            and _channel_is_radio(channel)
        ):
            return False

    # O exclude continua por substring: errar para fora é o lado seguro.
    exclude = [kw.lower() for kw in profile.get("exclude", [])]
    if exclude and any(kw in title_lower or kw in group_lower for kw in exclude):
        return False

    regions = {str(region).lower() for region in profile.get("regions", [])}
    if regions:
        country = _catalog_country(
            (channel.get("catalog") or {}).get("country")
        ).lower()
        if not country or country not in regions:
            return False

    return True


#: Prateleiras que descrevem TEMA (e não país, língua ou curadoria de fonte).
#: Só elas recebem a repescagem por palavra-chave.
_THEMATIC_CATEGORIES: tuple[str, ...] = (
    "esportes",
    "noticias",
    "filmes-series",
    "infantil",
    "musica",
    "religiosos",
)


def _thematic_keyword_profiles(profiles: list[dict]) -> list[tuple[str, dict]]:
    """Perfis temáticos sem a trava de ``sources``, para repescar as sobras.

    ``config/profiles.json`` cura cada prateleira por fonte, e o allowlist só
    cresce à mão. Toda fonte descoberta depois (br-xkzin-02, br-galsfw-live e
    outras 52, ~7,6 mil canais) não casava com profile nenhum e caía apenas em
    "Todos": era por isso que "Esportes" exibia UM SporTV enquanto a busca
    global achava 33, e nenhum Premiere.

    A repescagem reaproveita as MESMAS palavras-chave dos profiles temáticos e
    ignora somente o allowlist de fontes; ``include``/``exclude``/``regions``
    continuam valendo. A curadoria segue mandando na ordem porque as sobras são
    anexadas depois da passada normal.
    """
    keyword_profiles: list[tuple[str, dict]] = []
    for profile in profiles:
        category = _CATEGORY_MAP.get(str(profile.get("slug", "")))
        if category not in _THEMATIC_CATEGORIES or not profile.get("include"):
            continue
        relaxed = dict(profile)
        relaxed["sources"] = []
        keyword_profiles.append((category, relaxed))
    return keyword_profiles


def _fallback_category(channel: dict, keyword_profiles: list[tuple[str, dict]]) -> str:
    """Primeira prateleira temática cujas palavras-chave descrevem o canal."""
    override = _genre_override(channel["title"])
    if override:
        return override[0] if override[0] in _THEMATIC_CATEGORIES else ""
    for category, profile in keyword_profiles:
        if _profile_matches_channel(channel, profile):
            return category
    # Sem palavra-chave, vale a categoria da base de referência (Telecine é
    # filme, Gloob é infantil) quando a prateleira existe nos profiles.
    shelf = str(channel.get("ref_shelf", ""))
    if (
        shelf
        and not channel.get("nsfw")
        and any(category == shelf for category, _ in keyword_profiles)
        and not (channel_families.radio_blocked(shelf) and _channel_is_radio(channel))
    ):
        return shelf
    return ""


def _category_entry_caps(keyword_profiles: list[tuple[str, dict]]) -> dict[str, int]:
    """Teto de entradas por prateleira, herdado do ``max_entries`` dos profiles.

    A repescagem não pode ignorar o teto que a curadoria declarou — ele é o que
    segura o tamanho do snapshot publicado. Quando vários profiles alimentam a
    mesma prateleira vale o maior teto; ``0`` em qualquer um significa ilimitado.
    """
    caps: dict[str, int] = {}
    for category, profile in keyword_profiles:
        cap = int(profile.get("max_entries") or 0)
        current = caps.get(category)
        if current is None:
            caps[category] = cap
        elif current and cap:
            caps[category] = max(current, cap)
        else:
            caps[category] = 0
    return caps


def _pin_family_shelves(
    channels: list[dict],
    by_category: dict[str, list[dict]],
    by_category_raw: dict[str, list[dict]],
    seen_ids: dict[str, set[str]],
    seen_raw_ids: dict[str, set[str]],
    seen_titles: dict[str, set[str]],
) -> None:
    """Põe cada canal de família na prateleira da família, fora do teto.

    O registro (``channel_families.json``) é a palavra final: Premiere 4 vai
    para Esportes mesmo com a prateleira cheia e mesmo vindo de fonte que
    profile nenhum lista, e sai de outra prateleira temática em que a
    curadoria por fonte o tenha posto. Prateleiras de país, língua e curadoria
    ("oficiais", "latam", "todos") não são tocadas.
    """
    pinned: dict[str, list[dict]] = collections.defaultdict(list)
    for channel in channels:
        family = _channel_family(channel)
        if family is not None and family.shelf:
            pinned[family.shelf].append(channel)
    if not pinned:
        return
    misplaced = {
        channel["id"]: shelf for shelf, items in pinned.items() for channel in items
    }
    for cat in _THEMATIC_CATEGORIES:
        for lists in (by_category, by_category_raw):
            items = lists.get(cat)
            if items:
                lists[cat] = [ch for ch in items if misplaced.get(ch["id"], cat) == cat]
        for seen in (seen_ids, seen_raw_ids):
            if cat in seen:
                seen[cat] = {
                    channel_id
                    for channel_id in seen[cat]
                    if misplaced.get(channel_id, cat) == cat
                }
        if cat in seen_titles:
            seen_titles[cat] = {ch["title"].lower() for ch in by_category.get(cat, [])}
    for shelf, items in pinned.items():
        by_category.setdefault(shelf, [])
        by_category_raw.setdefault(shelf, [])
        ids = seen_ids.setdefault(shelf, set())
        raw_ids = seen_raw_ids.setdefault(shelf, set())
        titles = seen_titles.setdefault(shelf, set())
        for channel in items:
            if channel["id"] not in raw_ids:
                by_category_raw[shelf].append(channel)
                raw_ids.add(channel["id"])
            title_key = channel["title"].lower()
            if channel["id"] in ids or title_key in titles:
                continue
            by_category[shelf].append(channel)
            ids.add(channel["id"])
            titles.add(title_key)


def _snapshot_playlist_path(name: str) -> Path | None:
    """Resolve somente snapshot com manifesto consistente; legado é fallback."""
    try:
        pointer = json.loads(CURRENT_SNAPSHOT_POINTER.read_text(encoding="utf-8"))
        run_id = str(pointer.get("run_id", ""))
        snapshot = Path(str(pointer.get("snapshot", "")))
        # O campo `snapshot` guarda caminho absoluto da máquina que gerou o
        # ponteiro (/opt/streamworks/... no droplet). Ao sincronizar para
        # outra instalação ele não resolve, e a UI caía silenciosamente na
        # playlist legada. O run_id é portável: resolve pelo diretório local.
        if not snapshot.is_dir() and run_id:
            snapshot = SNAPSHOTS_DIR / run_id
        manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
        if not snapshot.is_dir() or manifest.get("run_id") != pointer.get("run_id"):
            return None
        if name not in set(manifest.get("artifacts", [])):
            return None
        path = snapshot / name
        expected = (manifest.get("sha256") or {}).get(name)
        if not path.is_file() or not isinstance(expected, str):
            return None
        stat = path.stat()
        if _file_sha256(path, stat.st_mtime_ns, stat.st_size) != expected:
            return None
        return path
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


@lru_cache(maxsize=8)
def _file_sha256(path: Path, _mtime_ns: int, _size: int) -> str:
    """Hash guardado até o arquivo mudar: são 29 MB lidos a cada pedido."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _active_playlist_path() -> Path:
    """Fonte única da playlist ativa, compartilhada pelo catálogo e pela allowlist.

    Antes cada consumidor resolvia por conta própria: o catálogo preferia o
    snapshot publicado e o proxy lia direto ``playlists/current``. Quando as duas
    gerações divergiam — o sync remoto reescreve só ``current/`` — a UI listava
    canais que o proxy recusava com 403. Resolver no mesmo lugar torna esse
    descompasso impossível por construção.
    """
    snapshot = _snapshot_playlist_path("functional.m3u")
    if snapshot is not None:
        return snapshot
    functional = CURRENT_DIR / "functional.m3u"
    if functional.exists():
        return functional
    return CURRENT_DIR / "normalized.m3u"


_REFERENCE_RECHECK_SECONDS = 60.0
_REFERENCE_LOCK = threading.Lock()
#: (relógio da última conferência, assinatura dos caches, índice, logos por id)
_REFERENCE_STATE: tuple[
    float, tuple[int, int], channel_reference.ReferenceIndex, ChannelLogoIndex
] = (0.0, (-1, -1), channel_reference.ReferenceIndex(), ChannelLogoIndex.empty())


def _reference_key(name: str) -> str:
    return _channel_group_key(_clean_title(name))


def _reference() -> tuple[channel_reference.ReferenceIndex, ChannelLogoIndex]:
    """Catálogo de referência e logos do iptv-org, lidos do cache do pipeline.

    O Hub nunca baixa a base: o job diário a renova (``refresh_cache``) e aqui
    só se relê o arquivo quando ele muda, conferido no máximo a cada minuto.
    """
    global _REFERENCE_STATE
    now = time.monotonic()
    with _REFERENCE_LOCK:
        checked, signature, index, logos = _REFERENCE_STATE
        if checked and now - checked < _REFERENCE_RECHECK_SECONDS:
            return index, logos
        paths = (
            DATA_DIR / "cache" / channel_reference.CACHE_NAME,
            DATA_DIR / "cache" / "iptv_org_logos.json",
        )
        current = (
            paths[0].stat().st_mtime_ns if paths[0].is_file() else 0,
            paths[1].stat().st_mtime_ns if paths[1].is_file() else 0,
        )
        if current != signature:
            index = channel_reference.load_index(paths[0], _reference_key)
            cached = _read_channel_logo_cache(paths[1])
            records = cached.get("records") if cached else None
            logos = (
                ChannelLogoIndex.from_records(records, source="cache")
                if isinstance(records, list)
                else ChannelLogoIndex.empty()
            )
        _REFERENCE_STATE = (now, current, index, logos)
        return index, logos


def _channel_from_entry(entry, metadata: Mapping[str, dict]) -> dict | None:
    """Canal do catálogo a partir de uma entrada da playlist, ou ``None``.

    Usado pelo ``ChannelStore`` e pela playlist brasileira
    (``country_playlist``): os dois precisam do mesmo título limpo, país e
    logos para que o card e a linha da playlist concordem.
    """
    url = (entry.url or "").strip()
    if not url or not url.startswith(("http://", "https://", "rtmp://", "rtsp://")):
        return None
    attrs = entry.attrs or {}
    raw_title = (entry.title or attrs.get("tvg-name") or "Canal").strip()
    if _is_garbage_title(raw_title):
        return None
    clean = _clean_title(raw_title)
    channel: dict = {
        "id": _channel_id(url),
        "title": clean,
        "raw_title": raw_title,
        "url": url,
        "headers": playback_headers(getattr(entry, "extra", ())),
        "logo": attrs.get("tvg-logo", ""),
        "group": attrs.get("group-title", ""),
        "group_raw": attrs.get("iptv-group-raw", ""),
        # Sempre vazio na prática: o pipeline decidiu não gravar
        # `iptv-genre` (o rótulo canônico de group-title já o
        # codifica, e o atributo custaria ~20 B × 35 mil entradas).
        # Mantido no payload só por compatibilidade de contrato.
        "genre": attrs.get("iptv-genre", ""),
        "source": entry.source or "",
        "quality": _detect_quality(raw_title),
        "tvg_id": attrs.get("tvg-id", ""),
    }
    catalog = dict(metadata.get(url, {}))
    inferred_country = _infer_channel_country(
        raw_title,
        attrs.get("tvg-country", ""),
        attrs.get("tvg-id", ""),
        attrs.get("iptv-group-raw", ""),
        entry.source or "",
    )
    # Ordem: curadoria humana (última palavra do mantenedor),
    # depois bandeira/sigla no título, depois o resto. O registro
    # em SQLite pode ter sido escrito antes da correção e ainda
    # dizer "br" para canal que a lista republica sob prefixo
    # brasileiro, então a curadoria precisa vencê-lo de fato.
    declared_country = _catalog_country(title_country(raw_title))
    curated_country = channel_country(
        raw_title, attrs.get("tvg-id", ""), entry.source or ""
    )
    # O pipeline grava ``tvg-country`` BR ou US depois de normalizar a edição.
    # Vale mais que a ``tvg-id``: listas brasileiras usam a id "ESPN.us".
    playlist_country = attrs.get("tvg-country", "").strip().upper()
    if playlist_country not in ("BR", "US"):
        playlist_country = ""
    stated_country = _catalog_country(
        curated_country or declared_country or playlist_country
    )
    if curated_country:
        catalog["country"] = curated_country
    elif declared_country:
        catalog["country"] = declared_country
    elif inferred_country:
        catalog["country"] = inferred_country
    # Catálogo de referência (``channel_reference``): o ``tvg-id`` da base
    # identifica o canal e vence o país inferido; o nome só preenche país
    # vazio, porque um nome único na base pode ser outro canal fora dela.
    reference_index, reference_logos = _reference()
    tvg_id = attrs.get("tvg-id", "")
    reference = reference_index.resolve(
        tvg_id,
        _channel_group_key(clean),
        (
            declared_country or playlist_country,
            _catalog_country(catalog.get("country")),
            channel_reference.language_country_hint(raw_title, channel["group_raw"]),
        ),
    )
    if reference.country and not stated_country:
        by_id = channel_reference._id_key(tvg_id) in reference_index.by_id
        if by_id or not _catalog_country(catalog.get("country")):
            catalog["country"] = reference.country.casefold()
            if not by_id:
                # Só o nome casou: pista fraca. A playlist por país deixa a
                # lista do país vencer (Conmebol TV de lista brasileira).
                channel["country_by_name"] = True
    if reference.shelf:
        channel["ref_shelf"] = reference.shelf
    if reference.nsfw or channel_families.is_adult(
        raw_title, channel["group"], channel["group_raw"]
    ):
        channel["nsfw"] = True
    edition = _foreign_edition_country(clean, _catalog_country(catalog.get("country")))
    if edition and edition != _catalog_country(catalog.get("country")):
        catalog["country"] = edition.casefold()
    if stated_country in ("BR", "US") and edition == stated_country:
        channel["declared_edition"] = stated_country
    if (playlist_country == "BR" and not curated_country) or curated_country == "br":
        if state := brazilian_state(clean, attrs):
            channel["br_state"] = state
            channel["declared_edition"] = "BR"
            catalog["country"] = "br"
    if _borrowed_logo(clean, channel["logo"]):
        channel["logo"] = ""
    override = _genre_override(clean)
    if override:
        channel["group"] = override[1]
    channel["catalog"] = catalog
    channel["logo_candidates"] = _logo_candidates_for_channel(channel)
    if reference.channel is not None:
        # Logo oficial do canal na base, logo depois da que a playlist trouxe.
        official = reference_logos.by_channel.get(reference.channel.id, "")
        if official and official not in channel["logo_candidates"]:
            position = 1 if channel["logo"] else 0
            channel["logo_candidates"].insert(position, official)
            if not channel["logo"]:
                channel["logo"] = official
    return channel


CATALOG_V2_STATE_PATH = DATA_DIR / "catalog_v2_state.json"
_V2_SCOPE_TTL = 7 * 86400
# App anterior ao v3 pode passar semanas desligado; depois disto a ronda para
# de montar um catálogo que nenhum aparelho lê (AUD-53).
_V2_DEMAND_TTL = 30 * 86400
_V2_SAVE_INTERVAL = 4 * 3600


def _read_v2_state(
    path: Path | None = None,
) -> tuple[float | None, collections.OrderedDict[str, float]]:
    """Hora do último pedido v2 e países recentes (v2 e v3).

    A hora é ``None`` sem estado legível e 0 quando só o v3 foi pedido.
    """
    recent: collections.OrderedDict[str, float] = collections.OrderedDict()
    source = path or CATALOG_V2_STATE_PATH
    try:
        state = json.loads(source.read_text(encoding="utf-8"))
        written = source.stat().st_mtime
    except (OSError, ValueError, RecursionError):
        return None, recent
    if not isinstance(state, dict) or state.get("requested") is not True:
        return None, recent
    countries = state.get("countries", {})
    if not isinstance(countries, dict):
        return None, recent
    now = time.time()
    # Estado anterior à hora do pedido: a gravação do arquivo é a melhor pista.
    asked = state.get("requested_at", written)
    if type(asked) not in (int, float) or not 0 <= asked <= now:
        asked = 0
    valid = [
        (country.upper(), stamp)
        for country, stamp in countries.items()
        if _CATALOG_COUNTRY_RE.fullmatch(country)
        and type(stamp) in (int, float)
        and now - _V2_SCOPE_TTL <= stamp <= now
    ]
    for country, stamp in sorted(valid, key=lambda item: item[1]):
        recent[country] = stamp
        recent.move_to_end(country)
        if len(recent) > CATALOG_V2_SCOPED_MAX:
            recent.popitem(last=False)
    return float(asked), recent


@dataclass
class _ManifestTiming:
    locks: float = 0
    snapshot: float = 0
    build: float = 0
    serialization: float = 0
    miss: bool = False


_manifest_timing: ContextVar[_ManifestTiming | None] = ContextVar(
    "manifest_timing", default=None
)


@contextmanager
def _measure_manifest() -> Iterator[None]:
    timing = _ManifestTiming()
    token = _manifest_timing.set(timing)
    try:
        yield
    finally:
        _manifest_timing.reset(token)
        if timing.miss:
            print(
                f"[catalog] manifesto v2: locks {round(timing.locks * 1000)} ms, "
                f"snapshot {round(timing.snapshot * 1000)} ms, "
                f"montagem {round(timing.build * 1000)} ms, "
                f"serialização {round(timing.serialization * 1000)} ms",
                file=sys.stderr,
                flush=True,
            )


@contextmanager
def _v2_lock(lock: threading.Lock) -> Iterator[None]:
    timing = _manifest_timing.get()
    started = time.perf_counter() if timing else 0
    with lock:
        if timing:
            timing.locks += time.perf_counter() - started
        yield


@contextmanager
def _v2_phase(phase: str) -> Iterator[None]:
    timing = _manifest_timing.get()
    if not timing:
        yield
        return
    # A montagem local também chama refresh → _sync. Desconte os tempos
    # internos para a espera não entrar de novo no snapshot ou na montagem.
    nested = timing.locks + timing.snapshot
    started = time.perf_counter()
    try:
        yield
    finally:
        elapsed = (
            time.perf_counter() - started - (timing.locks + timing.snapshot - nested)
        )
        if phase == "snapshot":
            timing.snapshot += elapsed
        elif phase == "build":
            timing.build += elapsed
        else:
            timing.serialization += elapsed


class ChannelStore:
    """Thread-safe in-memory channel catalog backed by functional.m3u / normalized.m3u."""

    _PROFILES_DIR = ROOT / "playlists" / "current" / "profiles"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._channels: list[dict] = []
        self._all_channel_groups: list[dict] = []
        self._by_category: dict[str, list[dict]] = {}
        self._by_category_groups: dict[str, list[dict]] = {}
        self._categories: list[dict] = []
        # Allowlist do proxy de logos: um scan linear por pedido custava ~260 ms
        # com 35 mil canais e, sob o lock, enfileirava a API inteira atrás dos logos.
        self._logo_urls: frozenset[str] = frozenset()
        self._mtime: float = 0.0
        self._profiles_mtime: float = 0.0
        self._country_curation_signature: tuple[int, int] = (0, 0)
        self._path: Path | None = None
        self._loaded = False
        self._used_at = 0.0
        #: Monta o catálogo v2 em outro processo (ligado por ``main``).
        self.isolated = False
        self._run_id: str | None = None
        self._v2_build_lock = threading.Lock()
        # ATV-14: recortes por país do run vigente, por (run, país).
        self._v2_scoped: collections.OrderedDict[tuple[str, str], dict[str, object]] = (
            collections.OrderedDict()
        )
        self._v2_generations: collections.OrderedDict[str, dict[str, object]] = (
            collections.OrderedDict()
        )
        # A gravação atômica pode esperar pelo disco. Nunca segure a trava
        # da loja nesse intervalo nem permita que uma gravação ultrapasse outra.
        self._v2_state_lock = threading.Lock()
        asked, self._v2_scope_recent = _read_v2_state()
        self._v2_asked_at = asked or 0.0
        self._v2_saved = None if asked is None else {"": asked, **self._v2_scope_recent}
        # Quem disparou a montagem em curso nesta thread: a ronda ou o pedido
        # de um aparelho. Vai para a linha de log de cada montagem, que é o
        # que permite conferir a ronda sem aparelho (2026-12-15).
        self._v2_build_origin = threading.local()

    def _playlist_path(self) -> Path:
        return _active_playlist_path()

    #: Alias histórico: a resolução é de módulo porque a allowlist do proxy e o
    #: publicador de snapshot precisam dela sem depender do catálogo.
    _snapshot_playlist_path = staticmethod(_snapshot_playlist_path)

    def _get_profiles_mtime(self) -> float:
        """Retorna o mtime mais recente entre os arquivos de perfil gerados."""
        try:
            mtimes = [
                p.stat().st_mtime
                for p in self._PROFILES_DIR.glob("*.m3u")
                if p.is_file()
            ]
            return max(mtimes) if mtimes else 0.0
        except OSError:
            return 0.0

    @staticmethod
    def _published_run_id() -> str | None:
        try:
            pointer = json.loads(CURRENT_SNAPSHOT_POINTER.read_text(encoding="utf-8"))
            run_id = pointer.get("run_id")
            return run_id if isinstance(run_id, str) and run_id else None
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    @staticmethod
    def _catalog_metadata(
        run_id: str | None, urls: list[str]
    ) -> dict[str, dict[str, object]]:
        if not run_id or not (DATA_DIR / "catalog.db").is_file():
            return {}
        try:
            with CatalogStore(DATA_DIR / "catalog.db") as catalog:
                by_fingerprint = catalog.consumer_metadata(
                    run_id, (catalog_variant_fingerprint(url) for url in urls)
                )
            return {
                url: by_fingerprint.get(catalog_variant_fingerprint(url), {})
                for url in urls
            }
        except Exception as exc:
            # Enriquecimento opcional: o catálogo não pode impedir o fallback M3U.
            # Mas o erro aparece no log: engolido em silêncio, o enriquecimento
            # ficou morto no host desde 2026-12-05 sem ninguém ver (AUD-33).
            print(
                f"[catalog] metadados do run {run_id[:8]} indisponíveis: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            return {}

    def _load_profiles(self) -> list[dict]:
        try:
            data = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _sync(self) -> None:
        """Confere se o que está guardado ainda é do run no ar, sem carregar nada."""
        path = self._playlist_path()
        profiles_mtime = self._get_profiles_mtime()
        try:
            country_stat = COUNTRY_CURATION_PATH.stat()
            country_signature = (country_stat.st_mtime_ns, country_stat.st_size)
        except OSError:
            country_signature = (0, 0)
        try:
            mtime = path.stat().st_mtime if path.exists() else 0.0
        except OSError:
            mtime = 0.0

        with _v2_lock(self._lock):
            if (
                self._path == path
                and self._mtime == mtime
                and self._profiles_mtime == profiles_mtime
                and self._country_curation_signature == country_signature
            ):
                return
            self._path = path
            self._mtime = mtime
            self._profiles_mtime = profiles_mtime
            self._country_curation_signature = country_signature
            self._v2_generations.clear()
            self._v2_scoped.clear()
            self._run_id = (
                self._published_run_id() if path.parent.name != "current" else None
            )
            self._drop_channels()

    def _drop_channels(self) -> None:
        self._loaded = False
        self._channels = []
        self._all_channel_groups = []
        self._by_category = {}
        self._by_category_groups = {}
        self._categories = []
        self._logo_urls = frozenset()

    def release_idle(self) -> bool:
        """Devolve a memória da loja que ninguém usa há ``STORE_IDLE_SECONDS``.

        Com o índice no ar, só rotas antigas ainda a carregam. Guardá-la custava
        509 MiB o dia inteiro no host de publicação (CAT-06).
        """
        with self._lock:
            idle = time.monotonic() - self._used_at >= STORE_IDLE_SECONDS
            if not self._loaded or not idle:
                return False
        if _active_channel_index() is None:
            return False
        with self._lock:
            self._drop_channels()
        _free_memory()
        return True

    def refresh(self) -> None:
        with _v2_phase("snapshot"):
            self._sync()
        with _v2_lock(self._lock):
            path = self._path
            self._used_at = time.monotonic()
            if self._loaded or path is None:
                return
            self._loaded = True
            if not path.exists():
                return

            entries = list(parse_playlist_file(path))
            profiles = self._load_profiles()
            metadata = self._catalog_metadata(
                self._run_id, [entry.url for entry in entries]
            )

            channels: list[dict] = []
            for entry in entries:
                channel = _channel_from_entry(entry, metadata)
                if channel is not None:
                    channels.append(channel)

            by_category: dict[str, list[dict]] = {}
            # Variante completa por categoria (só dedup por id, mantém fontes/qualidades).
            # Usado para agrupar canais e oferecer as variantes no popup da UI.
            by_category_raw: dict[str, list[dict]] = {}
            seen_ids_per_cat: dict[str, set[str]] = {}
            seen_raw_ids_per_cat: dict[str, set[str]] = {}
            seen_titles_per_cat: dict[str, set[str]] = {}

            for profile in profiles:
                slug = profile.get("slug", "")
                cat = _CATEGORY_MAP.get(slug)
                if not cat:
                    continue
                if cat not in by_category:
                    by_category[cat] = []
                    by_category_raw[cat] = []
                    seen_ids_per_cat[cat] = set()
                    seen_raw_ids_per_cat[cat] = set()
                    seen_titles_per_cat[cat] = set()

                max_entries = int(profile.get("max_entries") or 0)
                for ch in channels:
                    if max_entries and len(by_category[cat]) >= max_entries:
                        break
                    # Raw: mantém todas as variantes que casam o profile (id-dedup).
                    if ch["id"] not in seen_raw_ids_per_cat[
                        cat
                    ] and _profile_matches_channel(ch, profile):
                        by_category_raw[cat].append(ch)
                        seen_raw_ids_per_cat[cat].add(ch["id"])
                    if ch["id"] in seen_ids_per_cat[cat]:
                        continue
                    title_key = ch["title"].lower()
                    if title_key in seen_titles_per_cat[cat]:
                        # Duplicate title: replace only if this one has a logo and the existing doesn't
                        existing_idx = next(
                            (
                                i
                                for i, x in enumerate(by_category[cat])
                                if x["title"].lower() == title_key
                            ),
                            None,
                        )
                        if (
                            existing_idx is not None
                            and not by_category[cat][existing_idx]["logo"]
                            and ch["logo"]
                            # O mesmo título de uma fonte que o perfil não
                            # lista entrava na prateleira e no Destaque.
                            and _profile_matches_channel(ch, profile)
                        ):
                            seen_ids_per_cat[cat].discard(
                                by_category[cat][existing_idx]["id"]
                            )
                            by_category[cat][existing_idx] = ch
                            seen_ids_per_cat[cat].add(ch["id"])
                        continue
                    if _profile_matches_channel(ch, profile):
                        by_category[cat].append(ch)
                        seen_ids_per_cat[cat].add(ch["id"])
                        seen_titles_per_cat[cat].add(title_key)

            # Catch-all: garante que todo canal validado aparece em pelo menos "todos"
            categorized_ids: set[str] = {
                ch["id"] for cat_chs in by_category.values() for ch in cat_chs
            }
            uncategorized = [ch for ch in channels if ch["id"] not in categorized_ids]
            if uncategorized:
                if "todos" not in by_category:
                    by_category["todos"] = []
                    by_category_raw["todos"] = []
                    seen_ids_per_cat["todos"] = set()
                    seen_raw_ids_per_cat["todos"] = set()
                    seen_titles_per_cat["todos"] = set()
                for ch in uncategorized:
                    if ch["id"] not in seen_raw_ids_per_cat["todos"]:
                        by_category_raw["todos"].append(ch)
                        seen_raw_ids_per_cat["todos"].add(ch["id"])
                    if ch["id"] in seen_ids_per_cat["todos"]:
                        continue
                    title_key = ch["title"].lower()
                    if title_key not in seen_titles_per_cat["todos"]:
                        by_category["todos"].append(ch)
                        seen_ids_per_cat["todos"].add(ch["id"])
                        seen_titles_per_cat["todos"].add(title_key)

            # Repescagem temática: um canal que casa as palavras-chave de uma
            # prateleira precisa aparecer nela mesmo vindo de uma fonte que
            # profile nenhum lista (ver `_thematic_keyword_profiles`).
            keyword_profiles = _thematic_keyword_profiles(profiles)
            if keyword_profiles:
                caps = _category_entry_caps(keyword_profiles)
                already_thematic: set[str] = set()
                # Marcas já na prateleira: o teto não pode partir uma família ao
                # meio. Se o SporTV já está em Esportes, SporTV 4 e as demais
                # variantes entram mesmo com a prateleira cheia; só marca nova
                # respeita o orçamento.
                brands_per_cat: dict[str, set[str]] = {}
                keys_per_cat: dict[str, set[str]] = {}
                for cat in _THEMATIC_CATEGORIES:
                    brands_per_cat[cat] = set()
                    keys_per_cat[cat] = set()
                    for ch in by_category_raw.get(cat, []):
                        already_thematic.add(ch["id"])
                        brands_per_cat[cat].add(_channel_brand(ch["title"]))
                        keys_per_cat[cat].add(_channel_group_key(ch["title"]))

                def _absorb(cat: str, ch: dict) -> None:
                    if cat not in by_category:
                        by_category[cat] = []
                        by_category_raw[cat] = []
                        seen_ids_per_cat[cat] = set()
                        seen_raw_ids_per_cat[cat] = set()
                        seen_titles_per_cat[cat] = set()
                    if ch["id"] not in seen_raw_ids_per_cat[cat]:
                        by_category_raw[cat].append(ch)
                        seen_raw_ids_per_cat[cat].add(ch["id"])
                    if ch["id"] in seen_ids_per_cat[cat]:
                        return
                    title_key = ch["title"].lower()
                    if title_key in seen_titles_per_cat[cat]:
                        return
                    by_category[cat].append(ch)
                    seen_ids_per_cat[cat].add(ch["id"])
                    seen_titles_per_cat[cat].add(title_key)

                pending: list[tuple[str, dict, str, str]] = []
                for ch in channels:
                    if ch["id"] in already_thematic:
                        continue
                    cat = _fallback_category(ch, keyword_profiles)
                    if cat:
                        pending.append(
                            (
                                cat,
                                ch,
                                _channel_brand(ch["title"]),
                                _channel_group_key(ch["title"]),
                            )
                        )

                # 1ª passada: completa marcas que a prateleira já exibe.
                remaining: list[tuple[str, dict, str, str]] = []
                for cat, ch, brand, key in pending:
                    if brand in brands_per_cat.get(cat, ()):
                        keys_per_cat.setdefault(cat, set()).add(key)
                        _absorb(cat, ch)
                    else:
                        remaining.append((cat, ch, brand, key))

                # 2ª passada: marcas novas, até o teto herdado dos profiles. O
                # teto conta CARDS e não entradas: a prateleira mostra grupos, e
                # medir por entrada faria as variantes de um canal consumirem o
                # orçamento de outros canais.
                # Edição brasileira primeiro (o app é em português): na ordem da
                # playlist, 255 canais FAST do grupo "Sports" (Cornhole,
                # Strongman) chegavam antes e esgotavam o teto de 600 cards.
                remaining.sort(
                    key=lambda item: _edition_rank(
                        _catalog_country((item[1].get("catalog") or {}).get("country"))
                    )
                )
                for cat, ch, brand, key in remaining:
                    cap = caps.get(cat, 0)
                    known_keys = keys_per_cat.setdefault(cat, set())
                    if cap and key not in known_keys and len(known_keys) >= cap:
                        continue
                    known_keys.add(key)
                    brands_per_cat.setdefault(cat, set()).add(brand)
                    _absorb(cat, ch)

            _pin_family_shelves(
                channels,
                by_category,
                by_category_raw,
                seen_ids_per_cat,
                seen_raw_ids_per_cat,
                seen_titles_per_cat,
            )

            # Sem índice, a aba Rádio também precisa existir sem um perfil
            # publicado. Uma categoria ausente faria a consulta devolver toda
            # a grade. Preserve as fontes alternativas na versão sem dedup.
            stations = [ch for ch in channels if _channel_is_radio(ch)]
            by_category_raw["radio"] = stations
            first_station: dict[str, dict] = {}
            for station in stations:
                first_station.setdefault(station["title"].casefold(), station)
            by_category["radio"] = list(first_station.values())

            # Build featured "destaque" — prefer channels with logos
            featured: list[dict] = []
            featured_seen: set[str] = set()
            for cat in (
                "esportes",
                "noticias",
                "filmes-series",
                "infantil",
                "musica",
                "religiosos",
            ):
                cat_chs = by_category.get(cat) or []
                with_logo = [
                    c for c in cat_chs if c["logo"] or c.get("logo_candidates")
                ]
                pool_feat = with_logo[:4] if with_logo else cat_chs[:4]
                for ch in pool_feat:
                    if ch["id"] not in featured_seen:
                        featured.append(ch)
                        featured_seen.add(ch["id"])
            if featured:
                by_category["destaque"] = featured[:24]
                # Destaque raw: para cada canal em destaque, junta todas as
                # variantes (mesmo nome-base) vindas dos pools raw de origem.
                feat_base = {_channel_base_name(ch["title"]) for ch in featured[:24]}
                # ``featured`` já é deduplicado por id (``featured_seen``).
                dest_raw: list[dict] = list(featured[:24])
                dest_seen: set[str] = {ch["id"] for ch in dest_raw}
                for cat in (
                    "esportes",
                    "noticias",
                    "filmes-series",
                    "infantil",
                    "musica",
                    "religiosos",
                ):
                    for ch in by_category_raw.get(cat, []):
                        if (
                            ch["id"] not in dest_seen
                            and _channel_base_name(ch["title"]) in feat_base
                        ):
                            dest_raw.append(ch)
                            dest_seen.add(ch["id"])
                by_category_raw["destaque"] = dest_raw

            # O apelido do canal 1 sai do catálogo INTEIRO: a evidência da
            # grafia "0N" pode estar numa prateleira e a do "1" em outra.
            first_channel_aliases = _first_channel_aliases(channels)

            # Persiste a associação com categorias em cada favorito salvo pela UI.
            # Assim a primeira seção de uma categoria mostra só seus favoritos,
            # inclusive quando o card não pertence à primeira página paginada.
            category_memberships: dict[str, set[str]] = collections.defaultdict(set)
            for cat, category_channels in by_category_raw.items():
                for channel in category_channels:
                    category_memberships[channel["id"]].add(cat)
            for channel in channels:
                channel["categories"] = sorted(
                    category_memberships.get(channel["id"], set())
                )

            all_channel_groups = _build_channel_groups(
                channels, first_channel_aliases, by_country=True
            )
            brazilian_keys = _brazilian_card_keys(all_channel_groups)

            # Pré-computa grupos por categoria (nome-base + variantes).
            by_category_groups: dict[str, list[dict]] = {
                cat: _build_channel_groups(
                    by_category_raw.get(cat, []),
                    first_channel_aliases,
                    by_country=True,
                    brazilian_keys=brazilian_keys,
                )
                for cat in by_category
            }

            # Build ordered category list — count = nº de grupos (o que a UI mostra)
            ordered_cats = sorted(
                by_category.keys(),
                key=lambda s: (
                    _PREFERRED_ORDER.index(s) if s in _PREFERRED_ORDER else 99
                ),
            )
            categories = [
                {
                    "slug": cat,
                    "title": _CATEGORY_LABELS.get(cat, cat.replace("-", " ").title()),
                    "count": len(by_category_groups.get(cat) or by_category[cat]),
                }
                for cat in ordered_cats
                if by_category[cat]
            ]

            self._channels = channels
            self._all_channel_groups = all_channel_groups
            self._by_category = by_category
            self._by_category_groups = by_category_groups
            self._categories = categories
            self._logo_urls = self._logo_allowlist(channels)

    def get_categories(self, playlists: str = "") -> list[dict]:
        self.refresh()
        with self._lock:
            if not playlists:
                return list(self._categories)
            return [
                {**category, "count": len(selected)}
                for category in self._categories
                if (
                    selected := _selected_live_groups(
                        self._by_category_groups[category["slug"]], playlists
                    )
                )
            ]

    def published_run_id(self) -> str | None:
        """Run no ar. Lê só o ponteiro: a loja inteira custa 509 MiB (CAT-06)."""
        if self._playlist_path().parent.name == "current":
            return None
        return self._published_run_id()

    def published_catalog_snapshot(self) -> dict[str, object] | None:
        """Retorna o contrato completo para clientes móveis, se for atômico.

        A origem é sempre o snapshot apontado por ``current.json``. O fallback
        legado em ``playlists/current`` é propositalmente recusado aqui: um
        cliente remoto não pode misturar uma geração parcialmente publicada.
        URLs de reprodução já fazem parte de ``/api/channel-groups``; este
        contrato apenas as reúne numa única leitura consistente para Android.
        """
        built = self._mobile_catalog()
        return built[0] if built is not None else None

    def _mobile_catalog(self) -> tuple[dict[str, object], list[dict]] | None:
        """O contrato v1 e os grupos de "todos" que o orçamento cortou dele."""
        self.refresh()
        with _v2_lock(self._lock):
            if (
                not self._run_id
                or self._path is None
                or self._path.parent.name == "current"
            ):
                return None

            groups_by_category, budget, omitted_groups = _budget_mobile_catalog(
                {
                    category: [
                        _snapshot_group(group, MOBILE_CATALOG_MAX_VARIANTS)
                        for group in groups
                    ]
                    for category, groups in self._by_category_groups.items()
                },
                MOBILE_CATALOG_BUDGET_BYTES,
            )
            brands_by_category = {
                category: _brand_facets(groups)
                for category, groups in groups_by_category.items()
            }

            source_count = len(
                {
                    str(channel.get("source", ""))
                    for channel in self._channels
                    if channel.get("source")
                }
            )
            # Com "todos" cortada, o app mostra quantos canais ele de fato tem.
            published_ids = {
                str(variant.get("id"))
                for groups in groups_by_category.values()
                for group in groups
                for variant in (group.get("variants") or [])
                if isinstance(variant, dict)
            }
            omitted = budget["catch_all_total"] - budget["catch_all_published"]
            channel_count = len(published_ids) if omitted else len(self._channels)
            payload: dict[str, object] = {
                "contract": "streamworks_catalog_snapshot_v1",
                "run_id": self._run_id,
                "mobile_budget": budget,
                "snapshot": {
                    "builtAt": int(self._mtime * 1000),
                    "sourceCount": source_count,
                    "channelCount": channel_count,
                    "categories": list(self._categories),
                    "groupsByCategory": groups_by_category,
                    "brandsByCategory": brands_by_category,
                },
            }
            return payload, omitted_groups

    def catalog_snapshot_budget(self) -> dict[str, object]:
        """M3-SIZE-BUDGET: mede os bytes reais do snapshot contra o teto.

        O cliente Android recusa acima de 64 MiB
        (``PUBLISHED_SNAPSHOT_MAX_BYTES``). Sem medir do lado produtor, o
        catálogo cresce até o dia em que todos os dispositivos param de
        sincronizar de uma vez, e o run que estourou já foi publicado.
        """
        payload = self.published_catalog_snapshot()
        if payload is None:
            return {"available": False, "bytes": 0, "state": "unavailable"}
        # Use exatamente a mesma serialização de ``json_response``. Medir uma
        # forma compactada enquanto o endpoint envia os separadores padrão
        # subestima o payload real e pode deixar o cliente cruzar o teto.
        encoded = json.dumps({"ok": True, **payload}, ensure_ascii=False).encode(
            "utf-8"
        )
        size = len(encoded)
        if size >= SNAPSHOT_BUDGET_BLOCK_BYTES:
            state = "over_budget"
        elif size >= SNAPSHOT_BUDGET_WARN_BYTES:
            state = "warning"
        else:
            state = "ok"
        snapshot = payload.get("snapshot")
        counts = snapshot if isinstance(snapshot, dict) else {}
        groups = counts.get("groupsByCategory")
        return {
            "available": True,
            "run_id": payload.get("run_id", ""),
            "bytes": size,
            "warn_bytes": SNAPSHOT_BUDGET_WARN_BYTES,
            "block_bytes": SNAPSHOT_BUDGET_BLOCK_BYTES,
            "client_max_bytes": SNAPSHOT_CLIENT_MAX_BYTES,
            "state": state,
            "channels": counts.get("channelCount", 0),
            "sources": counts.get("sourceCount", 0),
            "categories": len(counts.get("categories") or []),
            "groups": sum(len(v) for v in groups.values())
            if isinstance(groups, dict)
            else 0,
        }

    def remember_catalog_country(self, country: str) -> None:
        """Pedido v3 de um país: mantém o recorte no próximo pacote (AUD-53).

        O pacote sai com os países recentes. Sem isto, o país de um aparelho
        que só usa o v3 vencia em 7 dias, e o app caía no v2 sem aquecimento.
        """
        self._remember_v2(country, legacy=False)

    def _remember_v2(self, country: str | None = None, *, legacy: bool = True) -> None:
        if getattr(self._v2_build_origin, "round", False):
            return
        with _v2_lock(self._v2_state_lock):
            if legacy:
                self._v2_asked_at = time.time()
            recent = self._v2_scope_recent
            if country is not None:
                recent[country] = time.time()
                recent.move_to_end(country)
                while len(recent) > CATALOG_V2_SCOPED_MAX:
                    recent.popitem(last=False)
            saved = self._v2_saved
            state = {"": self._v2_asked_at, **recent}
            if (
                saved is not None
                and saved.keys() == state.keys()
                and all(
                    stamp - saved[code] < _V2_SAVE_INTERVAL
                    for code, stamp in state.items()
                )
            ):
                return
            try:
                atomic_write_json(
                    CATALOG_V2_STATE_PATH,
                    {
                        "requested": True,
                        "requested_at": self._v2_asked_at,
                        "countries": dict(recent),
                    },
                )
            except OSError:
                # O próximo pedido tenta de novo sem perder a demanda em memória.
                return
            self._v2_saved = state

    def published_catalog_v2(self) -> dict[str, object] | None:
        # Geração já montada para o run vigente volta sem remontar o snapshot:
        # com 134 mil canais, só montar o payload v1 custava 5–9 s por pedido
        # do manifesto no host de publicação (2026-12-05).
        self._remember_v2()
        with _v2_phase("snapshot"):
            self._sync()
        with _v2_lock(self._lock):
            current = self._run_id
            cached = self._v2_generations.get(current) if current else None
            if current and cached is not None:
                self._v2_generations.move_to_end(current)
                return cached
        # Uma montagem por vez: aparelhos que pedem juntos esperam a primeira
        # em vez de montar o mesmo catálogo em paralelo (CPU e RAM dobrados).
        if timing := _manifest_timing.get():
            timing.miss = True
        with _v2_lock(self._v2_build_lock):
            with _v2_lock(self._lock):
                current = self._run_id
                cached = self._v2_generations.get(current) if current else None
                if cached is not None:
                    return cached
            started = time.perf_counter()
            with _v2_phase("build"):
                built = self._build_catalog_v2()
            if built is None:
                return None
            generation = built
            run_id = str(generation.get("run_id", ""))
            self._log_v2_build(run_id, "completo", started)
            with _v2_lock(self._lock):
                self._v2_generations[run_id] = generation
                self._v2_generations.move_to_end(run_id)
                while len(self._v2_generations) > 2:
                    self._v2_generations.popitem(last=False)
        return generation

    def _compose_catalog_v2(self) -> dict[str, object] | None:
        built = self._mobile_catalog()
        return None if built is None else _catalog_v2_generation(*built)

    def _build_catalog_v2(self) -> dict[str, object] | None:
        """Geração completa do v2, num processo à parte quando o índice responde.

        A montagem ocupa cerca de 700 MiB, e o Python não os devolve ao sistema
        nem depois de soltar tudo. O processo filho os devolve ao terminar.
        """
        if not self.isolated or self._loaded or _active_channel_index() is None:
            return self._compose_catalog_v2()
        try:
            with ProcessPoolExecutor(
                max_workers=1, mp_context=multiprocessing.get_context("spawn")
            ) as pool:
                return pool.submit(_isolated_catalog_v2).result()
        except (BrokenProcessPool, OSError) as exc:
            print(
                f"[catalog] v2 no próprio processo: {type(exc).__name__}",
                file=sys.stderr,
                flush=True,
            )
            return self._compose_catalog_v2()

    def published_catalog_v2_scoped(self, country: str) -> dict[str, object] | None:
        """Catálogo v2 só com os cards que têm edição de ``country`` (ATV-14).

        Sai da geração completa do run vigente e fica guardado por
        ``(run, país)``, no máximo ``CATALOG_V2_SCOPED_MAX`` recortes, só do
        run vigente; o terceiro país tira o menos usado. País sem card nenhum
        levanta ``CatalogCountryNotAvailable`` sem montar nem guardar nada.
        """
        base = self.published_catalog_v2()
        if base is None:
            return None
        present = base.get("countries")
        if not isinstance(present, frozenset) or country not in present:
            raise CatalogCountryNotAvailable(country)
        key = (str(base.get("run_id", "")), country)
        self._remember_v2(country)
        with _v2_lock(self._lock):
            cached = self._v2_scoped.get(key)
            if cached is not None:
                self._v2_scoped.move_to_end(key)
                return cached
        # Mesma trava da geração completa: uma montagem por vez no host.
        if timing := _manifest_timing.get():
            timing.miss = True
        with _v2_lock(self._v2_build_lock):
            with _v2_lock(self._lock):
                cached = self._v2_scoped.get(key)
            if cached is not None:
                return cached
            started = time.perf_counter()
            with _v2_phase("build"):
                generation = _catalog_v2_scoped_generation(base, country)
            self._log_v2_build(key[0], country, started)
            with _v2_lock(self._lock):
                # O run pode ter trocado durante a montagem: recorte de run
                # antigo não entra no cache nem tira o de um run mais novo.
                if self._run_id == key[0]:
                    for stale in [
                        item for item in self._v2_scoped if item[0] != key[0]
                    ]:
                        del self._v2_scoped[stale]
                    self._v2_scoped[key] = generation
                    self._v2_scoped.move_to_end(key)
                    while len(self._v2_scoped) > CATALOG_V2_SCOPED_MAX:
                        self._v2_scoped.popitem(last=False)
        return generation

    def _log_v2_build(self, run_id: str, scope: str, started: float) -> None:
        """Uma linha por montagem do v2, com quem a disparou e quanto levou.

        Depois de uma publicação, "pela ronda" antes de "pelo pedido" mostra
        que a ronda chegou primeiro; só "pelo pedido" mostra que o aparelho
        pagou a montagem (lista de países perdida num reinício, por exemplo).
        """
        by_round = getattr(self._v2_build_origin, "round", False)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        print(
            f"[catalog] v2 montado {'pela ronda' if by_round else 'pelo pedido'}: "
            f"run {run_id[:8]}, escopo {scope}, {elapsed_ms} ms",
            file=sys.stderr,
            flush=True,
        )

    def warm_catalog_v2(self) -> bool:
        """Remonta o catálogo v2 do run vigente antes do próximo pedido.

        A troca de run esvazia a geração completa e os recortes; quem pedia o
        manifesto logo depois esperava a carga da playlist, a geração e o
        recorte no mesmo pedido, e o app Android desistia aos 12 s de leitura
        (visto na caixa de TV em 2026-12-14). A ronda refaz só o que já foi
        pedido, mesmo antes de reiniciar: num backend que nunca serviu o v2 (o Hub de
        mesa) ela não monta nada, e país que ninguém pediu continua sob
        demanda. Volta ``True`` quando a geração completa ficou pronta.
        """
        self._v2_build_origin.round = True
        try:
            return self._warm_catalog_v2()
        finally:
            self._v2_build_origin.round = False

    def _warm_catalog_v2(self) -> bool:
        with self._v2_state_lock:
            if self._v2_asked_at < time.time() - _V2_DEMAND_TTL:
                return False
            cutoff = time.time() - _V2_SCOPE_TTL
            for code, stamp in list(self._v2_scope_recent.items()):
                if stamp < cutoff:
                    del self._v2_scope_recent[code]
            countries = tuple(self._v2_scope_recent)
        # Uma leitura da playlist por ronda: `_sync` confere o snapshot
        # publicado inteiro, e a ronda ociosa não pode repetir isso por país.
        self._sync()
        with self._lock:
            run = self._run_id
            base = self._v2_generations.get(run) if run else None
            if base is not None:
                present = base.get("countries")
                pending = [
                    country
                    for country in countries
                    if isinstance(present, frozenset)
                    and country in present
                    and (run, country) not in self._v2_scoped
                ]
                if not pending:
                    return True
        if self.published_catalog_v2() is None:
            return False
        for country in countries:
            try:
                self.published_catalog_v2_scoped(country)
            except CatalogCountryNotAvailable:
                # O run novo pode não ter card do país; ele segue na lista e
                # volta a ser montado quando reaparecer.
                continue
        return True

    def catalog_v2_chunk(self, run_id: str, chunk_id: str) -> bytes | None:
        country, dot, _digest = chunk_id.partition(".")
        if dot:
            # Chunk de recorte por país: `BR.<hash>`, só do run vigente e de
            # país que tem card. Fora disso é 404 sem montar nada; um recorte
            # que saiu do cache é remontado aqui.
            if not (_CATALOG_COUNTRY_RE.fullmatch(country) and country.isupper()):
                return None
            base = self.published_catalog_v2()
            if base is None or base.get("run_id") != run_id:
                return None
            try:
                scoped = self.published_catalog_v2_scoped(country)
            except CatalogCountryNotAvailable:
                return None
            if scoped is None or scoped.get("run_id") != run_id:
                return None
            scoped_chunks = scoped.get("chunks")
            found = (
                scoped_chunks.get(chunk_id)
                if isinstance(scoped_chunks, Mapping)
                else None
            )
            return found if isinstance(found, bytes) else None
        generation = self.published_catalog_v2()
        with self._lock:
            selected = self._v2_generations.get(run_id)
            if selected is None and generation is not None:
                selected = generation if generation.get("run_id") == run_id else None
            chunks = selected.get("chunks", {}) if selected else {}
            value = chunks.get(chunk_id) if isinstance(chunks, Mapping) else None
            return value if isinstance(value, bytes) else None

    def get_channels(
        self,
        category: str = "",
        query: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        self.refresh()
        with self._lock:
            if category and category in self._by_category:
                pool = self._by_category[category]
            else:
                pool = self._channels

            if query:
                q = _search_fold(query)
                pool = [
                    ch
                    for ch in pool
                    if q in _search_fold(ch["title"])
                    or q in _search_fold(ch["group"])
                    or q in _search_fold(ch.get("source", ""))
                ]

            total = len(pool)
            limit = min(max(1, limit), 200)
            offset = max(0, offset)
            # Strip internal fields before returning
            page = [
                {k: v for k, v in ch.items() if k != "raw_title"}
                for ch in pool[offset : offset + limit]
            ]
            return {"total": total, "offset": offset, "limit": limit, "channels": page}

    def get_channel_groups(
        self,
        category: str = "",
        query: str = "",
        limit: int = 40,
        offset: int = 0,
        brand: str = "",
        country: str = "",
        sort_by: str = "",
        sport: str = "",
        playlists: str = "",
    ) -> dict:
        """Retorna grupos paginados, com filtros e países disponíveis.

        ``brand`` casa emissora ou modalidade (a sidebar usa um parâmetro só);
        ``sport`` casa só modalidade, para combinar com uma emissora.
        """
        self.refresh()
        with self._lock:
            if category and category in self._by_category_groups:
                pool = self._by_category_groups[category]
            else:
                pool = self._all_channel_groups

            if playlists:
                pool = _selected_live_groups(pool, playlists)

            if brand:
                wanted = brand.strip().casefold()
                pool = [
                    group
                    for group in pool
                    if (group.get("brand") or group.get("display_name", "")).casefold()
                    == wanted
                    or wanted in (tag.casefold() for tag in group.get("sports") or ())
                ]
            if sport:
                wanted_sport = sport.strip().casefold()
                pool = [
                    group
                    for group in pool
                    if wanted_sport
                    in (tag.casefold() for tag in group.get("sports") or ())
                ]

            if query:
                wanted_query = _search_fold(query)
                pool = [
                    group
                    for group in pool
                    if wanted_query in _search_fold(group["display_name"])
                    or wanted_query in _search_fold(group.get("brand", ""))
                    or wanted_query in _search_fold(group.get("group", ""))
                    or any(
                        wanted_query in _search_fold(variant.get("title", ""))
                        or wanted_query in _search_fold(variant.get("source", ""))
                        for variant in group["variants"]
                    )
                ]

            country_counts = collections.Counter(
                code for group in pool for code in _group_countries(group)
            )
            countries = [
                {"country": code, "count": count}
                for code, count in sorted(country_counts.items())
            ]

            if country:
                wanted_country = country.strip().upper()
                if wanted_country == "__UNKNOWN__":
                    wanted_country = ""
                pool = [
                    group for group in pool if wanted_country in _group_countries(group)
                ]

            if sort_by == "country":
                pool = sorted(
                    pool,
                    key=lambda group: (
                        not bool(group.get("country")),
                        str(group.get("country") or ""),
                        str(group.get("display_name") or "").casefold(),
                        str(group.get("key") or ""),
                    ),
                )

            total = len(pool)
            limit = min(max(1, limit), 200)
            offset = max(0, offset)
            page = [
                {key: value for key, value in group.items() if not key.startswith("_")}
                for group in pool[offset : offset + limit]
            ]
            return {
                "total": total,
                "offset": offset,
                "limit": limit,
                "countries": countries,
                "groups": page,
            }

    def get_category_brands(self, category: str) -> dict:
        """Lista completa de marcas (emissoras) de uma categoria, com contagem
        de grupos. Usado pela sidebar para o dropdown de filtro."""
        self.refresh()
        with self._lock:
            groups = list(self._by_category_groups.get(category, []))
        return {"category": category, "brands": _brand_facets(groups)}

    def lookup_groups(self, keys: list[str]) -> dict[str, dict]:
        """Grupos atuais por `key` do grupo ou por `id` de uma de suas variantes.

        Favoritos guardam a chave do grupo (estável entre runs); os antigos
        guardavam o id da variante, que muda quando a URL muda. Os dois formatos
        resolvem para o grupo publicado agora.
        """
        self.refresh()
        wanted = {key for key in keys if key}
        found: dict[str, dict] = {}
        with self._lock:
            for group in self._all_channel_groups:
                if not wanted:
                    break
                key = group.get("key")
                if key in wanted:
                    found[key] = group
                    wanted.discard(key)
                for variant in group.get("variants") or []:
                    variant_id = variant.get("id")
                    if variant_id in wanted:
                        found[variant_id] = group
                        wanted.discard(variant_id)
            # "ESPN@ZZ" volta a ser "ESPN" quando a edição brasileira some.
            released = {channel_index.released_key(key): key for key in wanted}
            released.pop("", None)
            for group in self._all_channel_groups if released else ():
                if group["key"] in released and not group["country"]:
                    found[released[group["key"]]] = group
        return found

    def tvg_ids(self) -> frozenset[str]:
        """`tvg-id` do catálogo carregado; o guia só indexa esses canais."""
        self.refresh()
        with self._lock:
            return frozenset(
                str(ch.get("tvg_id") or "").strip().lower()
                for ch in self._channels
                if ch.get("tvg_id")
            )

    @staticmethod
    def _logo_allowlist(channels: list[dict]) -> frozenset[str]:
        return frozenset(
            normalized
            for ch in channels
            for url in (ch.get("logo", ""), *(ch.get("logo_candidates") or []))
            if (normalized := normalize_logo_url(url))
        )

    def logo_allowed(self, logo_url: str) -> bool:
        """Return True only for remote logos present in the loaded channel catalog."""
        normalized = normalize_logo_url(logo_url)
        if not normalized:
            return False
        if normalized in _canonical_logo_urls():
            return True
        if _active_channel_index() is not None:
            # Quem responde pelas telas é o índice; aqui basta a lista no ar, sem
            # montar a loja por causa de um logo.
            return normalized in _playlist_logos(_playlist_stamp(self._playlist_path()))
        self.refresh()
        with self._lock:
            return normalized in self._logo_urls


def _isolated_catalog_v2() -> dict[str, object] | None:
    """Corpo do processo filho de ``ChannelStore._build_catalog_v2``."""
    return ChannelStore()._compose_catalog_v2()


@dataclass(frozen=True)
class ControlRoomRuntime:  # pragma: no cover - fronteira de I/O; testes injetam FakeRuntime
    """Fronteira de processos, sockets e relógio do servidor local."""

    def unix_socket(self):
        return socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    def find_binary(self, binary: str) -> str | None:
        return shutil_which(binary)

    def popen(self, argv: list[str], **kwargs):
        return subprocess.Popen(argv, **kwargs)

    def run(self, argv: list[str], **kwargs):
        return subprocess.run(argv, **kwargs)

    def open_url(self, request: Request, *, timeout: int):
        return urlopen(request, timeout=timeout)

    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


DEFAULT_CONTROL_ROOM_RUNTIME = ControlRoomRuntime()

# Esquemas que o catálogo publica (veja `_load_catalog`). O mpv também abre
# arquivo local, `av://lavfi:` e outros protocolos; aceitar só estes impede que
# um POST em /api/play transforme o player em leitor de arquivos do host.
MPV_PLAYABLE_SCHEMES = frozenset({"http", "https", "rtmp", "rtmps", "rtsp"})


def validate_playable_url(url: str) -> str:
    """URL de stream aceita pelo mpv; levanta ValueError para o resto."""
    value = str(url or "").strip()
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        raise ValueError("url com caractere de controle")
    parsed = urlparse(value)
    if parsed.scheme.lower() not in MPV_PLAYABLE_SCHEMES or not parsed.netloc:
        allowed = ", ".join(sorted(MPV_PLAYABLE_SCHEMES))
        raise ValueError(f"url de stream invalida; esquemas aceitos: {allowed}")
    return value


class MpvController:
    def __init__(
        self, socket_path: Path, runtime: ControlRoomRuntime | None = None
    ) -> None:
        self.socket_path = socket_path
        self.runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME

    def exists(self) -> bool:
        return self.socket_path.exists()

    def socket_alive(self) -> bool:
        if not self.exists():
            return False
        try:
            with self.runtime.unix_socket() as client:
                client.settimeout(0.5)
                client.connect(str(self.socket_path))
            return True
        except OSError:
            self.socket_path.unlink(missing_ok=True)
            return False

    def _send(self, command: list[object]) -> dict[str, object]:
        with self.runtime.unix_socket() as client:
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
        url = validate_playable_url(url)
        if self.socket_alive():
            return
        self.socket_path.unlink(missing_ok=True)
        mpv = self.runtime.find_binary("mpv")
        if not mpv:
            raise RuntimeError("mpv nao encontrado")
        args = [
            mpv,
            "--idle=yes",
            f"--input-ipc-server={self.socket_path}",
            "--title=Streamworks",
            "--force-media-title=" + title,
        ]
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            args.append("--force-window=yes")
        else:
            # Keep mpv alive for server-side verification even without a GUI session.
            args.extend(["--vo=null", "--ao=null"])
        # `--` encerra as opções: nada vindo da URL vira flag do mpv.
        args.extend(["--", url])
        self.runtime.popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = self.runtime.now() + 6
        while self.runtime.now() < deadline:
            if self.exists():
                return
            self.runtime.sleep(0.1)
        raise RuntimeError("mpv nao abriu o socket IPC a tempo")

    def play(self, url: str, title: str, live: bool = False) -> dict[str, object]:
        url = validate_playable_url(url)
        self.ensure_started(url, title)
        # Canal ao vivo encerrado pela origem reabre; `force` repetiria sem pausa
        # contra uma origem que recusa.
        self.command(["set_property", "loop-playlist", "inf" if live else "no"])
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


_dashboard_build_lock = threading.Lock()


def ensure_dashboard() -> Path:
    """Return the materialized dashboard, rebuilding only when it is absent.

    Pipeline and operations jobs refresh the dashboard when their published state
    changes.  Rebuilding it on every HTTP request is both redundant and expensive;
    this fallback only exists for a fresh installation without an artifact yet.
    """
    if DASHBOARD_FILE.is_file():
        return DASHBOARD_FILE
    with _dashboard_build_lock:
        if DASHBOARD_FILE.is_file():
            return DASHBOARD_FILE
        return render_dashboard(build_stats())


# ---------------------------------------------------------------------------
# Índice único de canais (``channel_index``): todas as URLs com todos os
# classificadores. Quando existe para o run publicado, ele responde pelas rotas
# do catálogo da UI; sem ele, vale o ``ChannelStore`` (functional + perfis).
# ---------------------------------------------------------------------------


def _freeze_heap(_index: channel_index.ChannelIndex) -> None:
    """Tira o índice recém-carregado das coletas do GC (AUD-18).

    Os ~30 mil cards somam centenas de milhares de objetos que vivem o run
    inteiro. Cada coleta da geração mais velha os percorria: picos de ~1 s em
    1 de cada 6 pedidos das rotas que alocam muito, no host. ``gc.freeze`` os
    move para a geração permanente; ``unfreeze`` e ``collect`` antes liberam o
    índice anterior e o lixo cíclico, que congelado nunca mais seria coletado.
    """
    _free_memory()


def _free_memory() -> None:
    """Coleta o que ficou solto e devolve ao sistema as páginas vazias."""
    gc.unfreeze()
    gc.collect()
    gc.freeze()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError):  # musl, macOS e Windows não têm
        pass


def _channel_index_path() -> Path:
    run = ChannelStore._published_run_id()
    if run and re.fullmatch(r"[A-Za-z0-9-]+", run):
        path = SNAPSHOTS_DIR / run / "derived" / "channel_index.db"
        if path.is_file():
            return path
    return DATA_DIR / "channel_index.db"


_CHANNEL_INDEX = channel_index.IndexHolder(
    _channel_index_path, on_load=_freeze_heap, background=True
)
_DESTAQUE_GENRES = ("esportes", "noticias", "filmes", "infantil", "musica", "series")


def _playlist_stamp(path: Path) -> tuple[Path, int]:
    try:
        return path, path.stat().st_mtime_ns
    except OSError:
        return path, 0


_VOD_GROUP_RE = re.compile(
    r"""\b(?:iptv-group(?:-raw)?|group-title)\s*=\s*["'][^"']*\b(?:on[ -]?demand|sob demanda|vod)\b""",
    re.I,
)
_VOD_TYPE_RE = re.compile(
    r"""\b(?:tvg-type|iptv-vod-kind|vod-type|media-type|content-type)\s*=\s*["'](?:movies?|films?|filmes?|vod|series?|episodes?|recordings?|tvshows?)["']""",
    re.I,
)
_VOD_URL_RE = re.compile(
    r"/(?:movie|series)/|\.(?:mp4|mkv|avi|webm|m4v)(?:[?#]|$)", re.I
)


def _is_vod_extinf(line: str) -> bool:
    # As buscas literais descartam quase toda linha antes das regex, que custavam
    # mais de 1 s na lista inteira.
    folded = line.casefold()
    typed = "-type" in folded or "vod-kind" in folded
    if typed and _VOD_TYPE_RE.search(line):
        return True
    grouped = "demand" in folded or "vod" in folded
    return grouped and bool(_VOD_GROUP_RE.search(line))


@lru_cache(maxsize=48)
def _playlist_urls(stamp: tuple[Path, int], vod_only: bool = False) -> frozenset[str]:
    # O índice antigo perdeu o tvg-type. Usar o EXTINF preserva canais de
    # cinema (HBO, Telecine) e rádios sem confundir gênero com tipo de mídia.
    urls = set()
    vod = False
    try:
        with stamp[0].open(encoding="utf-8", errors="replace") as lines:
            for raw in lines:
                line = raw.strip()
                if line.startswith("#EXTINF"):
                    vod = vod_only and _is_vod_extinf(line)
                elif line and not line.startswith("#"):
                    if not vod_only or vod or _VOD_URL_RE.search(line):
                        urls.add(line)
                    vod = False
    except OSError:
        return frozenset()
    return frozenset(urls)


@lru_cache(maxsize=2)
def _playlist_logos(stamp: tuple[Path, int]) -> frozenset[str]:
    """Logos declarados na playlist, normalizados como o proxy os recebe."""
    try:
        with stamp[0].open(encoding="utf-8", errors="replace") as lines:
            found = {
                match[1]
                for line in lines
                if line.startswith("#EXTINF")
                and (match := re.search(r'\btvg-logo="([^"]+)"', line))
            }
    except OSError:
        return frozenset()
    return frozenset(url for raw in found if (url := normalize_logo_url(raw)))


def _selected_live_groups(pool: list[dict], playlists: str) -> list[dict]:
    """Sem índice, mantenha as contagens do menu iguais às variantes visíveis."""
    excluded, allowed, sports = _live_selection(playlists)
    selected = []
    for group in pool:
        variants = [
            v
            for v in group["variants"]
            if v["url"] not in excluded
            and (
                allowed is None
                or v["url"] in allowed
                or (
                    sports
                    and "esportes" in v.get("categories", ())
                    and (
                        v.get("country") == "US"
                        or re.search(
                            r"\b(?:NFL|NBA|NHL|MLB)\b", group["display_name"], re.I
                        )
                    )
                )
            )
        ]
        if variants:
            selected.append(
                {
                    **group,
                    "variants": variants,
                    "primary": variants[0],
                    "variant_count": len(variants),
                    "country": variants[0].get("country", ""),
                    "countries": sorted({v.get("country") or "" for v in variants}),
                }
            )
    return selected


def _live_selection(raw: str) -> tuple[frozenset[str], frozenset[str] | None, bool]:
    excluded = _playlist_urls(_playlist_stamp(CURRENT_DIR / "functional.m3u"), True)
    slugs = set(raw.split(","))
    if "functional" in slugs:
        return excluded, None, False
    paths = sorted(
        slug
        for slug in slugs
        if re.fullmatch("[a-z0-9-]{1,80}", slug) and slug != "us-sports"
    )
    urls = frozenset().union(
        *(
            _playlist_urls(_playlist_stamp(CURRENT_DIR / "profiles" / f"{slug}.m3u"))
            for slug in paths[:64]
        )
    )
    return excluded, urls, "us-sports" in slugs


def _live_view(
    index: channel_index.ChannelIndex,
    excluded: frozenset[str],
    urls: frozenset[str] | None,
    sports: bool,
) -> channel_index.ChannelIndex:
    """Recorte do índice para as listas escolhidas, guardado junto dele."""

    def keep(card: channel_index.Card, variant: Mapping[str, object]) -> bool:
        url = variant["url"]
        return url not in excluded and (
            urls is None
            or url in urls
            or (
                sports
                and card.genre == "esportes"
                and (
                    variant["country"] == "US"
                    or bool(re.search(r"\b(?:NFL|NBA|NHL|MLB)\b", card.name, re.I))
                )
            )
        )

    def build() -> channel_index.ChannelIndex:
        view = index.view(keep)
        view.generation = f"{index.generation}:{hash((excluded, urls, sports))}"
        return view

    return index.memo(("live_view", excluded, urls, sports), build)


def _warm_catalog(store: ChannelStore) -> None:
    """Carrega no boot o que responde às telas: o índice ou, sem ele, a loja."""
    index = _request_index("playlists=functional")
    if index is None:
        store.refresh()
        return
    index.facets(channel_index.Filters())


def _request_index(
    query: str, *, ended: bool = False
) -> channel_index.ChannelIndex | None:
    """Índice das listas pedidas, sem os jogos que já terminaram (CAT-10).

    ``ended`` mantém os encerrados: a busca por chave atende favoritos e
    histórico, que não somem quando o jogo acaba.
    """
    index = _active_channel_index()
    if index is None:
        return None
    if selection := parse_qs(query).get("playlists"):
        index = _live_view(index, *_live_selection(selection[0]))
    return index if ended else index.ongoing(time.time())


def _active_channel_index() -> channel_index.ChannelIndex | None:
    """Confira após a carga: o ponteiro pode mudar até durante a recarga."""
    index = _CHANNEL_INDEX.get()
    published = ChannelStore._published_run_id()
    if published and index is not None and index.run_id != published:
        # CAT-06: evite carregar a loja inteira durante os segundos de troca.
        # Um rollback pode ter mudado o destino enquanto a thread trabalhava.
        loading = _CHANNEL_INDEX.loading_path
        if (
            loading is not None
            and loading == SNAPSHOTS_DIR / published / "derived" / "channel_index.db"
            and loading.is_file()
        ):
            return index
        return None
    return index


#: OPS-05: latência das rotas ``/api/`` deste processo.
_ROUTE_LATENCY = route_latency.RouteLatency()

_QUEUE_WAITERS = threading.BoundedSemaphore(2)


def _queue_signal() -> tuple[int, str]:
    """O replace atômico publica um nome novo por pedido. Não leia o JSON.

    Mudança de configuração feita aqui também acorda a máquina de cálculo.
    """
    pending = DATA_DIR / "pipeline-queue" / "pending"
    names = sorted(path.name for path in pending.glob("*.json"))
    names += config_sync.pending_names(DATA_DIR)
    return len(names), hashlib.sha256(os.fsencode("\0".join(names))).hexdigest()


def _serve_queue_signal(handler: BaseHTTPRequestHandler, query: str) -> None:
    if not _authorized_control(handler):
        return
    wait = parse_qs(query).get("wait") == ["1"]
    if wait and not _QUEUE_WAITERS.acquire(blocking=False):
        json_response(handler, {"ok": False}, status=HTTPStatus.SERVICE_UNAVAILABLE)
        return
    try:
        deadline = time.monotonic() + 20
        count, revision = _queue_signal()
        while wait and not count and time.monotonic() < deadline:
            time.sleep(0.5)
            count, revision = _queue_signal()
    finally:
        if wait:
            _QUEUE_WAITERS.release()
    json_response(
        handler, {"count": count, "revision": revision}, cache_control="no-store"
    )


def _latency_payload() -> dict[str, object]:
    """p50/p95 por rota e alertas; ``STREAMWORKS_LATENCY_LIMITS`` troca os
    limites (``/api/logo-proxy=2000,/api/channel-groups=1500``)."""
    limits = dict(route_latency.DEFAULT_LIMITS)
    limits.update(
        route_latency.parse_limits(os.environ.get("STREAMWORKS_LATENCY_LIMITS", ""))
    )
    return _ROUTE_LATENCY.snapshot(limits)


def _versions_payload() -> dict[str, object]:
    """OPS-03: revisão do host e do cálculo, run do índice e dos derivados.

    Lê só os metadados do índice (sem carregar os cards) e o
    ``pipeline-status.json`` que o cálculo publica no dashboard.
    """
    meta = channel_index.read_meta(_channel_index_path())
    if meta is not None and meta.get("schema") != str(channel_index.SCHEMA_VERSION):
        meta = None
    try:
        status = json.loads(
            (DASHBOARD_FILE.parent / "pipeline-status.json").read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        status = {}
    return versions_overview(
        code_revision=code_revision(ROOT),
        index_meta=meta,
        published_run_id=ChannelStore._published_run_id(),
        pipeline_status=status if isinstance(status, dict) else {},
        metadata=_vod_metadata_summary(VOD_METADATA_CACHE),
    )


_METADATA_SUMMARY: tuple[tuple[str, int, int], dict[str, object]] | None = None
_METADATA_SUMMARY_LOCK = threading.Lock()


def _vod_metadata_summary(path: Path) -> dict[str, object]:
    """AUD-07: fichas do Cinema no host, por tipo, e quando o cache chegou.

    Contar as fichas custa ~400 ms no host e ``/api/state`` é consultado em
    polling: o resumo fica guardado até o arquivo mudar (AUD-18).
    """
    global _METADATA_SUMMARY
    try:
        stat = path.stat()
    except OSError:
        return {"available": False}
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _METADATA_SUMMARY_LOCK:
        if _METADATA_SUMMARY is not None and _METADATA_SUMMARY[0] == key:
            return _METADATA_SUMMARY[1]
    summary = _count_vod_metadata(path, stat.st_mtime)
    with _METADATA_SUMMARY_LOCK:
        _METADATA_SUMMARY = (key, summary)
    return summary


def _count_vod_metadata(path: Path, updated: float) -> dict[str, object]:
    coverage = metadata_coverage(path)
    return {
        "available": bool(coverage),
        "movies": coverage.get("movie", {}).get("found", 0),
        "series": coverage.get("series", {}).get("found", 0),
        "omdb_pending": sum(kind.get("omdb_pending", 0) for kind in coverage.values()),
        "updated_at": datetime.fromtimestamp(updated, timezone.utc).isoformat(
            timespec="seconds"
        ),
    }


_INDEX_LOGOS: tuple[int, frozenset[str]] = (0, frozenset())
_INDEX_LOGOS_LOCK = threading.Lock()


def _index_logo_allowed(url: str) -> bool:
    """Logo de algum card do índice ativo (inclui variantes fora da funcional).

    O ``ChannelStore`` só conhece os logos da playlist funcional; os cards do
    índice também mostram canais descansando ou com logo da base de
    referência, e o proxy respondia 403 para eles (Canal OFF, GE FAST).
    """
    global _INDEX_LOGOS
    index = _active_channel_index()
    if index is None:
        return False
    with _INDEX_LOGOS_LOCK:
        key, logos = _INDEX_LOGOS
        if key != id(index):
            logos = frozenset(
                normalized
                for card in index.cards
                for logo in (card.logo, *card.logo_candidates)
                if (normalized := normalize_logo_url(logo))
            )
            _INDEX_LOGOS = (id(index), logos)
    return url in logos


def _flat_query(query: Mapping[str, list[str]]) -> dict[str, str]:
    return {key: values[0].strip() for key, values in query.items() if values}


#: Rotas do índice: o navegador guarda e revalida; o 304 sai sem montar nada.
_INDEX_CACHE_CONTROL = "no-cache"


def _index_etag(
    index: channel_index.ChannelIndex, route: str, params: Mapping[str, str]
) -> str:
    """ETag das leituras do índice: geração do índice, rota e filtros (AUD-18)."""
    canonical = json.dumps(
        [index.run_id, index.generation, route, sorted(params.items())],
        ensure_ascii=False,
    ).encode("utf-8")
    return f'"{hashlib.sha256(canonical).hexdigest()[:32]}"'


def _index_route(
    handler: BaseHTTPRequestHandler,
    index: channel_index.ChannelIndex,
    route: str,
    params: Mapping[str, str],
    build: Callable[[], dict[str, object]],
) -> None:
    """304 sem calcular; senão a resposta guardada por geração do índice."""
    etag = _index_etag(index, route, params)
    if not_modified_response(handler, etag, _INDEX_CACHE_CONTROL):
        return
    payload = index.memo((route, tuple(sorted(params.items()))), build)
    json_response(handler, payload, etag=etag, cache_control=_INDEX_CACHE_CONTROL)


def _index_group(
    card: channel_index.Card, variants: Sequence[Mapping[str, Any]]
) -> dict:
    """Card do índice no formato de ``/api/channel-groups``."""
    label = channel_index.GENRE_LABELS.get(card.genre, card.genre)
    health_labels = dict(channel_index.HEALTH)
    rows = [
        {
            **variant,
            # O seletor de fonte do player mostra o rótulo: a fonte que não
            # passou no teste diz isso ali mesmo.
            "label": variant.get("label", "")
            if variant.get("health") in channel_index.WORKING
            else f"{variant.get('label', '')} · {health_labels.get(variant['health'], '')}",
            "group": label,
            "genre": card.genre,
            "logo_candidates": card.logo_candidates if i == 0 else [],
            "catalog": {"country": variant.get("country", "").lower()},
        }
        for i, variant in enumerate(variants)
    ]
    qualities = [
        quality
        for quality in channel_index.QUALITY_ORDER
        if any(v["quality"] == quality for v in rows)
    ]
    countries = sorted(
        {v.get("country", "") for v in rows},
        key=lambda code: (_edition_rank(code), code),
    )
    return {
        "key": card.key,
        "display_name": card.name,
        "brand": card.brand,
        "sports": list(card.sports),
        "logo": card.logo or rows[0].get("logo", ""),
        "logo_candidates": card.logo_candidates,
        "group": label,
        "genre": card.genre,
        "adult": card.adult,
        "country": rows[0].get("country", ""),
        "countries": countries,
        "quality": qualities[0] if qualities else "SD",
        "qualities": qualities or ["SD"],
        "formats": sorted({v["format"] for v in rows}),
        "health": min(
            (v["health"] for v in rows),
            key=lambda h: channel_index.HEALTH_RANK.get(h, 9),
        ),
        "variant_count": len(rows),
        "catalog": {},
        "categories": [card.genre],
        "primary": rows[0],
        "variants": rows,
    }


def _index_categories(
    index: channel_index.ChannelIndex, *, filtered: bool = False, country: str = ""
) -> list[dict]:
    """Abas = categorias com canais funcionando, mais destaque e "todos".

    ``country`` é o filtro de ``/api/channel-groups``: quem lista as categorias
    com um país recebe aqui o mesmo total da lista (CAT-10).
    """
    filters = _index_filters({"country": country})
    counts = {item["value"]: item["count"] for item in index.facets(filters)["genre"]}
    tabs = [
        {
            "slug": "destaque",
            "title": "Em Destaque",
            "count": len(
                _index_featured_groups(index, _index_filters({"country": country}))
            )
            if filtered or country
            else 24,
        }
    ]
    tabs += [
        {"slug": slug, "title": label, "count": counts[slug]}
        for slug, label in channel_index.GENRES
        if counts.get(slug)
    ]
    tabs.append(
        {
            "slug": "todos",
            "title": "Todos os Canais",
            "count": index.query(filters, limit=0).total,
        }
    )
    return tabs


def _index_featured_groups(
    index: channel_index.ChannelIndex, filters: channel_index.Filters
) -> list[dict]:
    """Vitrine "Em Destaque": até quatro canais com logo por gênero."""
    picked: list[channel_index.Match] = []
    for genre in _DESTAQUE_GENRES:
        filters.genre = frozenset({genre})
        found = index.query(filters, limit=200).cards
        picked += [item for item in found if item[0].logo][:4]
    return [_index_group(card, variants) for card, variants in picked[:24]]


def _index_filters(params: Mapping[str, str]) -> channel_index.Filters:
    """Filtros de uma rota do índice a partir da query.

    Ponto único da troca de ``country=__UNKNOWN__`` por "sem país". Até
    2026-12-14 só ``/api/channel-groups`` fazia a troca: as emissoras e a
    playlist do mesmo filtro vinham vazias.
    """
    filters = channel_index.Filters.from_query(params)
    if "__UNKNOWN__" in filters.country:
        # Mesmo marcador do filtro antigo ("sem país") na UI.
        filters.country = (filters.country - {"__UNKNOWN__"}) | {""}
    return filters


def _index_channel_groups(
    index: channel_index.ChannelIndex, params: dict[str, str]
) -> dict:
    try:
        limit = min(int(params.get("limit", "40") or 40), 500)
        offset = max(int(params.get("offset", "0") or 0), 0)
    except ValueError:
        limit, offset = 40, 0
    filters = _index_filters(params)
    if params.get("category") == "destaque":
        groups = _index_featured_groups(index, filters)
        # Países da vitrine inteira, sem o filtro de país: senão o seletor
        # ficava vazio e, com um país escolhido, não oferecia os outros.
        filters.country = frozenset()
        by_country = collections.Counter(
            group["country"] for group in _index_featured_groups(index, filters)
        )
        return {
            "total": len(groups),
            "offset": 0,
            "limit": 24,
            "groups": groups,
            # Mesmo campo das outras páginas do índice: é por ele que o app
            # Android distingue a vitrine do índice da do servidor sem índice.
            "source": "channel_index",
            "countries": [
                {"country": country, "count": count}
                for country, count in by_country.most_common()
            ],
        }
    result = index.query(
        filters,
        offset=offset,
        limit=limit,
        with_facets=offset == 0,
        sort=params.get("sort", "name"),
    )
    response: dict[str, object] = {
        "total": result.total,
        "offset": offset,
        "limit": limit,
        "groups": [_index_group(card, variants) for card, variants in result.cards],
        "source": "channel_index",
    }
    if result.facets:
        response["facets"] = result.facets
        response["countries"] = [
            {"country": item["value"], "count": item["count"]}
            for item in result.facets["country"]
        ]
    return response


#: Chaves por pedido em ``/api/channel-groups/lookup``; o resto é ignorado.
_LOOKUP_MAX_KEYS = 500


def _lookup_keys(raw: str) -> list[str]:
    """Chaves pedidas, sem vazias nem repetidas, até ``_LOOKUP_MAX_KEYS``."""
    keys = dict.fromkeys(key.strip() for key in raw.split(","))
    keys.pop("", None)
    return list(keys)[:_LOOKUP_MAX_KEYS]


def _index_lookup(
    index: channel_index.ChannelIndex, keys: list[str], country: str = ""
) -> dict:
    """Cards do índice por chave do card ou por id de fonte (CAT-02).

    ``country`` é o filtro de país de ``/api/channel-groups``, com a mesma
    regra (``channel_index.matching_variants``): o card com alguma edição
    pedida vem com essas edições na frente, e a primeira delas é a principal.
    Card sem edição pedida vem como sem o parâmetro, para o favorito e o
    histórico não sumirem.

    Mesmo formato de ``/api/channel-groups`` e o mesmo padrão dela: só as
    fontes funcionando, para o favorito mostrar a contagem e a qualidade da
    grade. Card sem nenhuma fonte funcionando vem com todas, na ordem do
    índice: o favorito continua resolvendo e o rótulo de cada fonte diz a
    saúde dela.
    """
    filters = _index_filters({"country": country}) if country else None
    groups: dict[str, dict] = {}
    for key in keys:
        card = index.lookup(key)
        if card is None or not card.variants:
            continue
        working = (
            channel_index.matching_variants(card, filters) if filters else []
        ) or [
            variant
            for variant in card.variants
            if variant["health"] in channel_index.WORKING
        ]
        groups[key] = _index_group(card, working or list(card.variants))
    return {"groups": groups, "source": "channel_index"}


def _index_category_brands(
    index: channel_index.ChannelIndex, params: dict[str, str]
) -> dict:
    filters = _index_filters({**params, "brand": "", "sport": ""})
    facets = index.facets(filters)
    brands = [
        {"brand": item["value"], "count": item["count"], "kind": "sport"}
        for item in facets["sport"]
    ] + [
        {"brand": item["value"], "count": item["count"], "kind": "brand"}
        for item in facets["brand"]
    ]
    return {"category": params.get("category", ""), "brands": brands, "facets": facets}


def _index_m3u(index: channel_index.ChannelIndex, params: dict[str, str]) -> str:
    """Playlist M3U de qualquer combinação de filtros (``/api/catalog.m3u``)."""
    filters = _index_filters(params)
    result = index.query(filters, limit=10**7)
    lines = ["#EXTM3U"]
    for card, variants in result.cards:
        label = channel_index.GENRE_LABELS.get(card.genre, card.genre)
        for variant in variants:
            name = f"{card.name} [{variant['quality']}]"
            attrs = (
                f'tvg-id="{variant.get("tvg_id", "")}" tvg-name="{card.name}" '
                f'tvg-logo="{card.logo}" tvg-country="{variant.get("country", "")}" '
                f'group-title="{label}"'
            )
            lines.append(f"#EXTINF:-1 {attrs},{name}")
            for header, value in (variant.get("headers") or {}).items():
                option = {
                    "User-Agent": "http-user-agent",
                    "Referer": "http-referrer",
                }.get(header)
                if option:
                    lines.append(f"#EXTVLCOPT:{option}={value}")
            lines.append(variant["url"])
    return "\n".join(lines) + "\n"


class ControlRoomHTTPServer(ThreadingHTTPServer):
    """Threaded local server sized for simultaneous renderer bootstrap requests."""

    request_queue_size = 64
    daemon_threads = True


class HlsRelay:
    def __init__(self, catalog_lookup: Callable[[str], bool] | None = None) -> None:
        self.library_mtime = 0.0
        self.library_path: Path | None = None
        self.allowed_urls: set[str] = set()
        self.dynamic_urls: set[str] = set()
        self.playback_aliases: dict[str, str] = {}
        # Filmes e episódios não estão na playlist live; o catálogo VOD responde
        # por eles. None = só a playlist live.
        self.catalog_lookup = catalog_lookup

    def _current_library(self) -> Path:
        """Mesma playlist que o catálogo serve — ver ``_active_playlist_path``.

        A allowlist existe para impedir que o proxy vire SSRF aberto, não para
        arbitrar geração de catálogo. Lendo outro arquivo que a UI, ela barrava
        canais legítimos que o próprio Hub tinha acabado de listar.
        """
        return _active_playlist_path()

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
        self.playback_aliases = {
            playback: original
            for playback, original in self.playback_aliases.items()
            if original in self.allowed_urls
            or (self.catalog_lookup is not None and self.catalog_lookup(original))
        }

    def _is_http_url(self, url: str) -> bool:
        # urlparse levanta ValueError com colchete de IPv6 malformado
        # ("http://[::1"); achado pelo fuzzing (Atheris hls) em 2026-12-11.
        try:
            parsed = urlparse(url)
        except ValueError:
            return False
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    def is_allowed(self, url: str) -> bool:
        url = url.strip()
        if not self._is_http_url(url):
            return False
        self.refresh()
        original = self.playback_aliases.get(url, url)
        if original in self.allowed_urls or url in self.dynamic_urls:
            return True
        if self.catalog_lookup is not None and self.catalog_lookup(original):
            self.remember(url)
            return True
        return False

    def remember(self, url: str) -> None:
        if self._is_http_url(url):
            self.dynamic_urls.add(url)

    def remember_playback(self, original: str, playback: str) -> None:
        self.playback_aliases[playback] = original
        self.remember(playback)

    def proxy_path(self, url: str) -> str:
        self.remember(url)
        return "/hls-proxy?url=" + quote(url, safe="")

    def rewrite_manifest(self, raw: bytes, base_url: str) -> bytes:
        text = raw.decode("utf-8-sig", errors="replace")
        output: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                output.append(line)
                continue
            if stripped.startswith("#"):
                output.append(self._rewrite_uri_attributes(line, base_url))
                continue
            target = _join_manifest_url(base_url, stripped)
            # URL inválida no manifesto de terceiro ("http://[x") vira linha em
            # branco: o player pula o segmento e o resto do manifesto segue.
            output.append(self.proxy_path(target) if target is not None else "")
        return ("\n".join(output) + "\n").encode("utf-8")

    def _rewrite_uri_attributes(self, line: str, base_url: str) -> str:
        def replace(match: re.Match[str]) -> str:
            uri = match.group(1)
            if uri.startswith("data:"):
                return match.group(0)
            target = _join_manifest_url(base_url, uri)
            return (
                f'URI="{self.proxy_path(target)}"' if target is not None else 'URI=""'
            )

        return URI_ATTR_RE.sub(replace, line)


def _join_manifest_url(base_url: str, reference: str) -> str | None:
    """``urljoin`` que devolve ``None`` em vez de levantar (COV-15).

    Um ``ValueError: Invalid IPv6 URL`` numa linha derrubava a reescrita do
    manifesto inteiro, e o canal parava por causa de um segmento.
    """
    try:
        return urljoin(base_url, reference)
    except ValueError:
        return None


STATIC_ALIASES = (
    ("app", WEB_APP_DIR),  # PWA (renderer React buildado) para Safari/iPad
    ("", DASHBOARD_FILE.parent),  # /styles.css, /app.js, snapshots, comparisons
    ("playlists/current", CURRENT_DIR),  # public generated playlists only
)


def resolve_static(path: str) -> Path | None:
    relative = path.lstrip("/")
    if not relative:
        return DASHBOARD_FILE
    # /app e /app/ servem o index da PWA (SPA sem rotas profundas)
    if relative in ("app", "app/"):
        index = WEB_APP_DIR / "index.html"
        return index if index.is_file() else None
    for prefix, base in STATIC_ALIASES:
        if prefix:
            if relative != prefix and not relative.startswith(prefix + "/"):
                continue
            mapped = relative.removeprefix(prefix).lstrip("/")
        else:
            if relative.startswith(
                ("config/", ".git/", "src/", "app/", "docs/", "tests/")
            ):
                continue
            mapped = relative
        candidate = (base / mapped).resolve()
        try:
            candidate.relative_to(base)
        except ValueError:
            continue
        if candidate.is_file():
            return candidate
    return None


_LOGO_ALLOWED_SCHEMES = {"http", "https"}
_LOGO_TIMEOUT = 8


def normalize_logo_url(url: str) -> str:
    value = str(url or "").strip()
    if value.startswith("//"):
        value = "https:" + value
    parsed = urlparse(value)
    if parsed.scheme not in _LOGO_ALLOWED_SCHEMES or not parsed.netloc:
        return ""
    return value


_GITHUB_BLOB_RE = re.compile(
    r"^https?://github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/(?:blob|raw)/(?P<rest>.+)$"
)


def logo_fetch_url(url: str) -> str:
    """URL que de fato devolve a imagem, para logos publicados como página.

    Várias fontes apontam ``tvg-logo`` para ``github.com/<dono>/<repo>/blob/...``,
    que é a página HTML do arquivo: o proxy recebia ``text/html`` e respondia
    502 para cada canal desses. O arquivo cru fica em
    ``raw.githubusercontent.com`` com o mesmo caminho. A checagem de catálogo
    continua usando a URL original.
    """
    match = _GITHUB_BLOB_RE.match(url.split("?", 1)[0].split("#", 1)[0])
    if not match:
        return url
    return (
        f"https://raw.githubusercontent.com/{match['owner']}/{match['repo']}/"
        f"{match['rest']}"
    )


def _is_private_network_host(hostname: str) -> bool:
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return True
    addresses = {info[4][0] for info in infos}
    if not addresses:
        return True
    for raw in addresses:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            return True
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return True
    return False


_LOGO_DEAD_HOST_TTL = 600.0
_LOGO_DEAD_HOST_LIMIT = 512
_LOGO_DEAD_HOSTS: dict[str, float] = {}
_LOGO_DEAD_HOSTS_LOCK = threading.Lock()


def _logo_host_unresolved(hostname: str) -> bool:
    """True quando o host do logo não existe mais no DNS.

    Fonte que saiu do ar deixa o ``tvg-logo`` apontando para um domínio morto.
    O proxy respondia 403 "host bloqueado" (a checagem de rede privada trata
    falha de DNS como bloqueio) e refazia a consulta a cada card. Aqui a falha
    vira 502 e o host fica guardado por dez minutos.
    """
    try:
        socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        with _LOGO_DEAD_HOSTS_LOCK:
            if len(_LOGO_DEAD_HOSTS) >= _LOGO_DEAD_HOST_LIMIT:
                _LOGO_DEAD_HOSTS.clear()
            _LOGO_DEAD_HOSTS[hostname] = time.monotonic() + _LOGO_DEAD_HOST_TTL
        return True
    return False


def _logo_host_known_dead(hostname: str) -> bool:
    with _LOGO_DEAD_HOSTS_LOCK:
        until = _LOGO_DEAD_HOSTS.get(hostname)
        if until is None:
            return False
        if until > time.monotonic():
            return True
        del _LOGO_DEAD_HOSTS[hostname]
        return False


def _read_limited_response(response, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(min(PROXY_CHUNK_SIZE, limit + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise ValueError("response too large")
    return b"".join(chunks)


#: Abaixo disso o cabeçalho gzip e a CPU custam mais do que economizam.
_GZIP_MIN_BYTES = 1024
_COMPRESSIBLE_STATIC_SUFFIXES = frozenset(
    {".js", ".mjs", ".css", ".html", ".json", ".svg", ".webmanifest", ".map", ".txt"}
)
#: Assets do Vite têm hash no nome: um rebuild gera outro arquivo, nunca muda este.
_IMMUTABLE_CACHE = "public, max-age=31536000, immutable"


def _accepts_gzip(handler: BaseHTTPRequestHandler) -> bool:
    """``gzip`` presente e sem ``q=0``. Sem regex: o texto vem do cliente."""
    headers = getattr(handler, "headers", None) or {}
    for item in str(headers.get("Accept-Encoding", "")).lower().split(","):
        name, _, params = item.partition(";")
        if name.strip() == "gzip":
            key, _, weight = params.partition("=")
            return key.strip() != "q" or bool(weight.strip().strip("0."))
    return False


@lru_cache(maxsize=64)
def _gzip_static(path: str, mtime_ns: int, size: int) -> bytes:
    """Comprime um arquivo estático uma vez por versão (mtime/tamanho)."""
    del mtime_ns, size  # só compõem a chave do cache
    return gzip.compress(Path(path).read_bytes(), compresslevel=9)


def _static_cache_control(target: Path) -> str | None:
    # HTML sem cache: assets do Vite têm hash no nome, mas o index da PWA
    # precisa refletir cada rebuild imediatamente no Safari.
    if target.suffix in (".html", ".webmanifest"):
        return "no-cache"
    try:
        target.relative_to(WEB_APP_DIR / "assets")
    except ValueError:
        return None
    return _IMMUTABLE_CACHE


#: Campos do catálogo que o Hub lê nos cards e no player; o resto é auditoria.
_COMPACT_CATALOG_FIELDS = ("country", "validation_status", "kind")


def _compact_catalog(catalog: object) -> dict[str, object] | None:
    if not isinstance(catalog, dict):
        return None
    return {key: catalog[key] for key in _COMPACT_CATALOG_FIELDS if key in catalog}


def _compact_channel_group(group: dict) -> dict:
    """Versão enxuta de um grupo para a grade do Hub (`compact=1`).

    O grupo completo repetia a variante primária em `primary` e em
    `variants[0]`, e cada variante trazia até 8 logos candidatos e a ficha de
    auditoria do catálogo: ~7,5 KB por grupo. O card só precisa dos logos da
    primária; as demais variantes mantêm URL, headers e rótulos para tocar.
    """
    variants = group.get("variants") or []
    compact_variants = []
    for index, variant in enumerate(variants):
        item = {key: value for key, value in variant.items() if key != "group_raw"}
        if index > 0:
            item.pop("logo_candidates", None)
        if "catalog" in item:
            item["catalog"] = _compact_catalog(item["catalog"])
        compact_variants.append(item)
    compact = {
        key: value
        for key, value in group.items()
        if key not in ("variants", "primary", "logo_candidates", "group_raw")
    }
    if "catalog" in compact:
        compact["catalog"] = _compact_catalog(compact["catalog"])
    compact["variants"] = compact_variants
    primary = group.get("primary")
    if primary is not None and (not variants or primary != variants[0]):
        # Só omite `primary` quando ela é a 1ª variante; o cliente reconstrói.
        compact["primary"] = {
            key: value for key, value in primary.items() if key != "group_raw"
        }
    return compact


def _write_binary_response(
    handler: BaseHTTPRequestHandler,
    data: bytes,
    *,
    content_type: str,
    status: int = HTTPStatus.OK,
    cache_control: str | None = None,
    content_encoding: str | None = None,
) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    if cache_control:
        handler.send_header("Cache-Control", cache_control)
    if content_encoding:
        handler.send_header("Content-Encoding", content_encoding)
        handler.send_header("Vary", "Accept-Encoding")
    _send_cors_headers(handler)
    _set_control_cookie(handler)
    try:
        handler.end_headers()
        handler.wfile.write(data)
    except (BrokenPipeError, ConnectionResetError):
        # Browsers/media players often close image/static requests when the UI
        # refreshes, a component unmounts, or a stream is retried. That should
        # not produce noisy tracebacks in the local Streamworks server.
        return


def _log_requests_enabled() -> bool:
    return runtime_settings.get(CONFIG_DIR, "IPTV_LOG_REQUESTS").lower() in {
        "1",
        "true",
        "yes",
    }


def _safe_log_value(value: object, limit: int = 220) -> str:
    text = str(value).replace("\n", "\\n").replace("\r", "\\r")
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def _client_ip(handler: BaseHTTPRequestHandler) -> str:
    peer = getattr(handler, "client_address", None)
    if isinstance(peer, tuple) and peer:
        return str(peer[0])
    return ""


def _user_agent_label(user_agent: str) -> str:
    ua = user_agent.lower()
    if "ipad" in ua and "safari" in ua:
        return "ipad-safari"
    if "iphone" in ua and "safari" in ua:
        return "iphone-safari"
    if "android" in ua:
        return "android"
    if "electron" in ua:
        return "electron"
    if "safari" in ua and "chrome" not in ua and "chromium" not in ua:
        return "safari"
    if "chrome" in ua or "chromium" in ua:
        return "chromium"
    return "unknown"


_PATH_TOKEN_RE = re.compile(r"/addon(?:s/remote)?/[^/\s?]+")
_ACE_TICKET_RE = re.compile(re.escape(addon_acestream.ROUTE) + r"[0-9a-f]+\.[^/\s?]+")
_QUERY_URL_RE = re.compile(r"([?&]url=)[^&\s\"]+")


def _redact_path_token(text: str) -> str:
    """Tira do log o que é credencial no pedido.

    O token que o addon exportado carrega no caminho e a ``url`` da consulta
    dos proxies: a do stream leva usuário e senha da conta Xtream, ou o MAC do
    portal Stalker.
    """
    text = _ACE_TICKET_RE.sub(addon_acestream.ROUTE + "[bilhete]", text)
    return _QUERY_URL_RE.sub(r"\1[url]", _PATH_TOKEN_RE.sub("/addon/[token]", text))


def _log_http_event(
    handler: BaseHTTPRequestHandler, event: str, **fields: object
) -> None:
    if not _log_requests_enabled():
        return
    headers = getattr(handler, "headers", {})
    user_agent = headers.get("User-Agent", "")
    parsed = urlparse(getattr(handler, "path", "") or "")
    payload: dict[str, object] = {
        "event": event,
        "client": _client_ip(handler),
        "host": headers.get("Host", ""),
        "origin": headers.get("Origin", ""),
        "path": _redact_path_token(parsed.path),
        "ua": _user_agent_label(user_agent),
    }
    if headers.get("X-Forwarded-For"):
        payload["xff"] = headers.get("X-Forwarded-For", "")
    if headers.get("X-Streamworks-Correlation-ID"):
        payload["correlation_id"] = headers.get("X-Streamworks-Correlation-ID", "")
    if user_agent:
        payload["user_agent"] = _safe_log_value(user_agent)
    for key, value in fields.items():
        payload[key] = _redact_path_token(str(_safe_log_value(value)))
    sys.stderr.write(
        "[http] " + json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
    )
    sys.stderr.flush()


_LOCAL_ORIGIN_HOSTS = {"127.0.0.1", "localhost", "::1", "10.0.2.2"}
# `tailscale serve` (tailnet-only, sem Funnel) preserva o Host/Origin com o
# hostname MagicDNS em vez do IP CGNAT, o que os checks acima nao cobrem por
# padrao. So alcancavel por quem esta na tailnet (o tailscaled so expoe alvos
# `serve` sem Funnel para peers da propria tailnet), entao confiar aqui nao
# amplia a superficie alem do que a rede Tailscale ja restringe. Configuravel
# via env para nao fixar no codigo o hostname MagicDNS deste host.
_TAILNET_HOSTNAME = os.environ.get("STREAMWORKS_TAILNET_HOSTNAME", "").strip().lower()
if _TAILNET_HOSTNAME:
    _LOCAL_ORIGIN_HOSTS.add(_TAILNET_HOSTNAME)
# Redes sobrepostas usadas por mesh VPN (Tailscale): o range CGNAT (RFC 6598)
# e o prefixo ULA fd7a:115c:a1e0::/48 não são "privados" segundo ipaddress,
# mas são seguros de confiar na LAN doméstica (iPad/iPhone via Tailscale).
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6_NETWORK = ipaddress.ip_network("fd7a:115c:a1e0::/48")
#: AUD-19: eventos de reprodução dos clientes (``playback_stats``).
PLAYBACK_EVENTS_PATH = "/api/playback-events"
#: Corpo máximo do lote de eventos; 200 eventos cabem com folga.
PLAYBACK_EVENTS_MAX_BYTES = 65_536
#: Escritas de addons: as do agregador e a criação de lista do usuário.
_ADDON_POST_PATHS = (
    *addon_hub.POST_PATHS,
    addon_lists.POST_PATH,
    *remote_servers.POST_PATHS,
)
_MUTATING_PATHS = {
    "/api/play",
    "/api/stop",
    "/api/kodi/setup",
    "/api/kodi/install-addon",
    "/api/kodi/install-inputstreams",
    "/api/validate",
    "/api/cancel",
    "/api/config/save",
    "/api/config-items",
    "/api/runtime-settings",
    "/api/secrets",
    "/api/run-history/activate",
    "/api/preferences",
    "/api/devices",
    "/api/devices/revoke",
    # AUD-19: o cliente relata se a reprodução abriu (sem URL nem título).
    PLAYBACK_EVENTS_PATH,
    # Instalar, alterar e remover addon: só com o token de controle.
    *_ADDON_POST_PATHS,
    # Instalar addon na TV por código (ADD-05).
    *addon_pairing.DEVICE_SCOPES,
    # ADD-10: posição do filme, para o servidor de origem.
    remote_servers.PROGRESS_PATH,
    # ADD-07 e ADD-21: link do debrid ou do motor AceStream, e os testes.
    *addon_resolvers.POST_PATHS,
    # Lista por arquivo: corpo grande, só pela LAN com o token do Hub.
    addon_lists.UPLOAD_PATH,
    # ADD-11: conta do Trakt e do SIMKL, scrobble e importação da biblioteca.
    *tracking.POST_PATHS,
    library_transfer.IMPORT_PATH,
    *_PIPELINE_ENDPOINTS,
}
#: Leituras com dados pessoais (favoritos guardam URLs com credenciais): exigem
#: o mesmo token de controle das mutações, que a PWA recebe por cookie.
_PRIVATE_READ_PATHS = {
    "/api/preferences",
    "/api/devices",
    *tracking.GET_PATHS,
    library_transfer.EXPORT_PATH,
}
#: Corpo máximo das rotas novas, conferido antes de ler.
_BODY_LIMITS = {
    **dict.fromkeys(addon_pairing.DEVICE_SCOPES, addon_pairing.MAX_BODY_BYTES),
    **dict.fromkeys(tracking.POST_PATHS, tracking.MAX_BODY_BYTES),
    library_transfer.IMPORT_PATH: library_transfer.MAX_BODY_BYTES,
    # Favoritos e navegação (1 MiB) mais o progresso (256 KiB), com folga.
    "/api/preferences": 2 * 1024 * 1024,
}
#: HUB-F5-ANDROID: rotas que também aceitam o bearer de um aparelho com o
#: escopo indicado. Gestão de aparelhos (/api/devices*) continua só com o
#: token de controle.
_DEVICE_SCOPED_PATHS = {
    "/api/preferences": "preferences",
    # AUD-19: todo aparelho pareado relata a reprodução com o escopo padrão,
    # sem pedir token novo.
    PLAYBACK_EVENTS_PATH: "catalog",
    remote_servers.PROGRESS_PATH: "catalog",
    # ADD-05: instalar, alterar e remover addon pelo aparelho, só com o
    # escopo "addons", que não vem no token padrão.
    **dict.fromkeys(_ADDON_POST_PATHS, "addons"),
    # A TV pede o código e recebe a URL com o escopo padrão; enviar é "addons".
    **addon_pairing.DEVICE_SCOPES,
    # ADD-07: quem lê os streams pede o link do que vai tocar. Testar a chave,
    # como trocá-la, continua só com o token de controle.
    addon_debrid.RESOLVE_PATH: "catalog",
    # ADD-21: e quem tocou pelo motor AceStream encerra a própria sessão.
    addon_acestream.STOP_PATH: "catalog",
}


def _split_host(value: str) -> str:
    parsed = urlparse("//" + value.strip())
    return (parsed.hostname or "").lower()


def _is_trusted_client_host(hostname: str) -> bool:
    """Hosts locais clássicos ou IP literal privado (acesso via LAN).

    Apenas IPs literais são aceitos além da lista fixa: nomes DNS ficam de
    fora de propósito, o que bloqueia ataques de DNS rebinding mesmo com o
    servidor escutando em 0.0.0.0 para o iPad/iPhone na mesma rede.

    O range CGNAT 100.64.0.0/10 (RFC 6598) é tratado como confiável porque é
    o endereçamento usado pela Tailscale/VPN mesh na LAN doméstica — sem isso,
    o iPad acessando via IP da Tailscale tomaria 403 em todo endpoint.
    """
    host = (hostname or "").lower()
    if host in _LOCAL_ORIGIN_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        # CGNAT usado por Tailscale (100.64.0.0/10) — veja docstring acima.
        or ip in _CGNAT_NETWORK
        # Endereçamento ULA da Tailscale (IPv6): fd7a:115c:a1e0::/48.
        or ip in _TAILSCALE_V6_NETWORK
    )


def _is_local_origin(origin: str) -> bool:
    if not origin:
        return True
    # O valor volta em Access-Control-Allow-Origin; caractere de controle ali
    # abriria a resposta para header injection.
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in origin):
        return False
    if origin in {"null", "file://"}:
        return True
    parsed = urlparse(origin)
    return parsed.scheme in {"http", "https"} and _is_trusted_client_host(
        parsed.hostname or ""
    )


def _request_host_allowed(handler: BaseHTTPRequestHandler) -> bool:
    host = handler.headers.get("Host", "")
    if not host:
        return True
    return _is_trusted_client_host(_split_host(host))


def _send_cors_headers(handler: BaseHTTPRequestHandler) -> None:
    headers = getattr(handler, "headers", {})
    origin = headers.get("Origin", "")
    if _is_local_origin(origin):
        handler.send_header(
            "Access-Control-Allow-Origin", origin or "http://127.0.0.1:8472"
        )
        handler.send_header("Vary", "Origin")
        handler.send_header("Access-Control-Allow-Credentials", "true")


_COOKIE_KEY = secrets.token_bytes(32)


def _control_token() -> str:
    return secret_store.overrides(CONFIG_DIR).get(secret_store.CONTROL, CONTROL_TOKEN)


def _session_token() -> str:
    # A sessão local muda na rotação sem expor o token de controle no cabeçalho.
    return hmac.digest(_COOKIE_KEY, _control_token().encode(), "sha256").hex()


def _set_control_cookie(handler: BaseHTTPRequestHandler) -> None:
    # O cookie é da PWA servida por este servidor. Pedido que veio pelo
    # gateway é de aparelho ou de cliente de fora: até 2026-12-08 o 401 do
    # catálogo saía pelo Funnel com o token de controle no ``Set-Cookie``.
    if getattr(handler, "headers", {}).get(GATEWAY_HEADER, ""):
        return
    handler.send_header(
        "Set-Cookie",
        f"{CONTROL_TOKEN_COOKIE}={_session_token()}; Path=/; SameSite=Lax; HttpOnly",
    )


def _cookie_token(handler: BaseHTTPRequestHandler) -> str:
    raw = getattr(handler, "headers", {}).get("Cookie", "")
    for part in raw.split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name == CONTROL_TOKEN_COOKIE:
            if value.isascii() and secrets.compare_digest(value, _session_token()):
                return _control_token()
            return value
    return ""


def _device_authorized(handler: BaseHTTPRequestHandler, scope: str) -> bool:
    """Bearer de aparelho válido e ativo com ``scope`` (sem resposta de erro)."""
    raw = getattr(handler, "headers", {}).get(CATALOG_TOKEN_HEADER, "")
    token = device_tokens.bearer_from_header(raw)
    if not token:
        return False
    try:
        return device_tokens.verify(DATA_DIR, token, scope) is not None
    except OSError:
        return False


def _authorized_mutation(handler: BaseHTTPRequestHandler, path: str) -> bool:
    if path not in _MUTATING_PATHS:
        return True
    scope = _DEVICE_SCOPED_PATHS.get(path)
    if scope and _device_authorized(handler, scope):
        return True
    return _authorized_control(handler)


def _authorized_private_read(handler: BaseHTTPRequestHandler, path: str) -> bool:
    """Autoriza uma leitura de ``_PRIVATE_READ_PATHS`` (únicas rotas que chamam)."""
    scope = _DEVICE_SCOPED_PATHS.get(path)
    if scope and _device_authorized(handler, scope):
        return True
    return _authorized_control(handler)


def _can_manage_addons(handler: BaseHTTPRequestHandler) -> bool:
    """Quem pede pode instalar e remover addons? (sem responder erro)

    A interface usa a resposta para mostrar ou esconder os controles; quem
    decide de fato é ``_authorized_mutation`` em cada escrita.
    """
    if _device_authorized(handler, "addons"):
        return True
    headers = getattr(handler, "headers", {})
    if not _is_local_origin(headers.get("Origin", "")):
        return False
    return any(
        token and token.isascii() and secrets.compare_digest(token, _control_token())
        for token in (headers.get(CONTROL_TOKEN_HEADER, ""), _cookie_token(handler))
    )


def _authorized_control(handler: BaseHTTPRequestHandler) -> bool:
    if not _is_local_origin(getattr(handler, "headers", {}).get("Origin", "")):
        json_response(
            handler,
            {"ok": False, "error": "origin nao autorizado"},
            status=HTTPStatus.FORBIDDEN,
        )
        return False
    headers = getattr(handler, "headers", {})
    presented_tokens = (
        headers.get(CONTROL_TOKEN_HEADER, ""),
        _cookie_token(handler),
    )
    if not any(
        token and token.isascii() and secrets.compare_digest(token, _control_token())
        for token in presented_tokens
    ):
        json_response(
            handler,
            {"ok": False, "error": "token de controle ausente ou invalido"},
            status=HTTPStatus.UNAUTHORIZED,
        )
        return False
    return True


#: Cabeçalho que o gateway (Caddy) grava em todo pedido que encaminha. O valor
#: do cliente é sobrescrito lá, então ele só chega aqui vindo do gateway.
GATEWAY_HEADER = "X-StreamWorks-Gateway"
#: Leituras do app que só exigem credencial quando chegam pelo gateway: na LAN
#: o Hub as usa sem token, mas pelo Funnel elas ficariam públicas, e os títulos
#: de VOD trazem URLs de stream com credencial da fonte. As três rotas do
#: índice de canais entram pelo mesmo motivo (CAT-02): o app Android as pede
#: pelo gateway, e os cards trazem as URLs das variantes.
GATEWAY_PROTECTED_PREFIXES = (
    "/api/vod/",
    "/api/stats",
    "/api/guide",
    "/api/addons",
    "/api/categories",
    "/api/channel-groups",
    "/api/category-brands",
)


def _catalog_read_protected(handler: BaseHTTPRequestHandler, path: str) -> bool:
    if path.startswith(
        ("/api/catalog-snapshot", "/api/catalog-v2/", "/api/catalog-v3/")
    ):
        return True
    if path.startswith(
        (addon_torrent.ROUTE, addon_acestream.ROUTE, remote_servers.ROUTE)
    ):
        # O player não manda o bearer; o bilhete assinado no caminho, que só
        # sai de rota autenticada, é a credencial.
        return False
    via_gateway = getattr(handler, "headers", {}).get(GATEWAY_HEADER, "") == "1"
    return via_gateway and path.startswith(GATEWAY_PROTECTED_PREFIXES)


def _authorized_catalog_read(handler: BaseHTTPRequestHandler, path: str) -> bool:
    if not _catalog_read_protected(handler, path):
        return True
    if CATALOG_AUTH_MODE == "local-open":
        return True
    if CATALOG_AUTH_MODE == "required" and _device_authorized(handler, "catalog"):
        return True
    saved = secret_store.overrides(CONFIG_DIR).get(secret_store.CATALOG)
    tokens = (
        tuple(t.strip() for t in saved.split(",")) if saved else CATALOG_READ_TOKENS
    )
    if CATALOG_AUTH_MODE != "required" or not (
        tokens or device_tokens.path_for(DATA_DIR).exists()
    ):
        json_response(
            handler,
            {"ok": False, "error": "autenticacao de catalogo mal configurada"},
            status=HTTPStatus.SERVICE_UNAVAILABLE,
        )
        return False
    raw = getattr(handler, "headers", {}).get(CATALOG_TOKEN_HEADER, "")
    scheme, _, token = raw.partition(" ")
    authorized = scheme.lower() == "bearer" and any(
        token and secrets.compare_digest(token, expected) for expected in tokens
    )
    if not authorized:
        json_response(
            handler,
            {"ok": False, "error": "credencial de catalogo ausente ou invalida"},
            status=HTTPStatus.UNAUTHORIZED,
        )
        return False
    return True


def _safe_send_error(
    handler: BaseHTTPRequestHandler, status: HTTPStatus, message: str
) -> None:
    """Send a small HTTP error without surfacing normal client disconnects."""
    try:
        handler.send_error(status, message)
    except (BrokenPipeError, ConnectionResetError):
        # Image elements cancel obsolete/failing candidates aggressively. The
        # upstream error was already logged; a disconnected renderer is not a
        # second server failure and must not produce a socketserver traceback.
        return


def _logo_cache_paths(url: str) -> tuple[Path, Path]:
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return LOGO_CACHE_DIR / f"{key}.bin", LOGO_CACHE_DIR / f"{key}.json"


def _image_payload_complete(data: bytes, content_type: str) -> bool:
    """Rejeita imagens truncadas antes que entrem no cache persistente."""
    media_type = content_type.partition(";")[0].strip().lower()
    if not data:
        return False
    if media_type == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
        # Alguns editores gravam metadados depois do IEND (o logo do Paulistão
        # na Wikipédia traz um bloco "SEFT" da Samsung). Truncado não tem IEND.
        return b"\x00\x00\x00\x00IEND\xaeB`\x82" in data
    if media_type in {"image/jpeg", "image/jpg"} and data.startswith(b"\xff\xd8"):
        return data.rstrip().endswith(b"\xff\xd9")
    if media_type == "image/gif" and data.startswith((b"GIF87a", b"GIF89a")):
        return data.rstrip().endswith(b";")
    if media_type == "image/webp" and len(data) >= 12 and data[:4] == b"RIFF":
        return data[8:12] == b"WEBP" and int.from_bytes(data[4:8], "little") + 8 == len(
            data
        )
    if media_type == "image/svg+xml":
        if not data.lstrip().startswith(b"<"):
            return False
        try:
            ElementTree.fromstring(data)
        except ElementTree.ParseError:
            return False
    return True


def _read_logo_proxy_cache(url: str) -> tuple[bytes, str] | None:
    body_path, meta_path = _logo_cache_paths(url)
    try:
        if (
            LOGO_CACHE_TTL >= 0
            and time.time() - body_path.stat().st_mtime > LOGO_CACHE_TTL
        ):
            return None
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        content_type = str(meta.get("content_type") or "")
        size = int(meta.get("bytes") or 0)
        if not content_type.startswith("image/") or size <= 0 or size > LOGO_MAX_BYTES:
            return None
        data = body_path.read_bytes()
        if len(data) != size or not _image_payload_complete(data, content_type):
            body_path.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
            return None
        # O scanner poda por LRU aproximado; logos realmente usadas ficam novas.
        os.utime(body_path, None)
        os.utime(meta_path, None)
        return data, content_type
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _write_logo_proxy_cache(url: str, data: bytes, content_type: str) -> None:
    try:
        LOGO_CACHE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        body_path, meta_path = _logo_cache_paths(url)
        suffix = f".{os.getpid()}.{threading.get_ident()}.tmp"
        body_tmp = body_path.with_name(body_path.name + suffix)
        meta_tmp = meta_path.with_name(meta_path.name + suffix)
        body_tmp.write_bytes(data)
        meta_tmp.write_text(
            json.dumps(
                {"content_type": content_type, "bytes": len(data)},
                sort_keys=True,
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        body_tmp.replace(body_path)
        meta_tmp.replace(meta_path)
    except OSError:
        return


#: CDN de imagens do TMDB: capas do Cinema. O "continuar assistindo" guarda a
#: capa como logo do item, e ela passava pelo proxy como logo de canal.
_TRUSTED_ARTWORK_HOSTS = frozenset({"image.tmdb.org"})
_PREFERENCE_LOGOS_LOCK = threading.Lock()
_PREFERENCE_LOGOS: tuple[float, frozenset[str]] = (-1.0, frozenset())


def _is_trusted_artwork_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname in _TRUSTED_ARTWORK_HOSTS
        and parsed.path.startswith("/t/p/")
    )


def _preference_logo_urls() -> frozenset[str]:
    """Logos dos favoritos, recentes e progresso de VOD salvos no Hub.

    Um favorito feito em outro aparelho, ou num catálogo anterior, pode ter um
    logo que o catálogo de hoje não tem mais; o proxy o recusava e o cartão
    ficava sem imagem. O documento só é gravado por cliente autorizado e o
    download continua barrando rede privada e o que não é imagem.
    """
    global _PREFERENCE_LOGOS
    path = hub_preferences.path_for(DATA_DIR)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return frozenset()
    with _PREFERENCE_LOGOS_LOCK:
        if _PREFERENCE_LOGOS[0] == mtime:
            return _PREFERENCE_LOGOS[1]
    document = hub_preferences.load(DATA_DIR)
    channels: list[object] = []
    favorites = document.get("favorites")
    for entry in favorites if isinstance(favorites, list) else []:
        if isinstance(entry, dict):
            channels.append(entry.get("channel"))
    history = document.get("history")
    channels.extend(history if isinstance(history, list) else [])
    progress = document.get("vod_progress")
    for entry in progress.values() if isinstance(progress, dict) else []:
        if isinstance(entry, dict):
            channels.append(entry.get("channel"))
    # ADD-11: o registro de progresso tem a própria capa.
    titles = document.get("progress")
    channels.extend(titles.values() if isinstance(titles, dict) else [])
    urls: set[str] = set()
    for channel in channels:
        if not isinstance(channel, dict):
            continue
        candidates = channel.get("logo_candidates")
        for raw in (
            channel.get("logo"),
            *(candidates if isinstance(candidates, list) else []),
        ):
            normalized = normalize_logo_url(raw) if isinstance(raw, str) else ""
            if normalized:
                urls.add(normalized)
    found = frozenset(urls)
    with _PREFERENCE_LOGOS_LOCK:
        _PREFERENCE_LOGOS = (mtime, found)
    return found


def _logo_proxy_response(
    handler: BaseHTTPRequestHandler, store: ChannelStore, url: str
) -> None:
    started = time.monotonic()
    url = normalize_logo_url(url)
    parsed = urlparse(url)
    if not url or not parsed.hostname:
        _log_http_event(handler, "logo_proxy", status=400, reason="invalid_url")
        _safe_send_error(handler, HTTPStatus.BAD_REQUEST, "invalid url")
        return
    # Checagens baratas primeiro: ``store.logo_allowed`` pode recarregar o
    # ChannelStore inteiro (133 mil entradas, minutos no primeiro acesso), e com
    # ele na frente o primeiro lote de logos do iPhone esperou 150 s, até os
    # que já estavam no cache.
    if not (
        _index_logo_allowed(url)
        or _is_trusted_artwork_url(url)
        or url in _preference_logo_urls()
        # ADD-17: capa ou logo ``http`` de uma lista do usuário.
        or _addon_lists().image_allowed(url)
        or store.logo_allowed(url)
    ):
        _log_http_event(
            handler,
            "logo_proxy",
            status=403,
            reason="outside_catalog",
            logo_host=parsed.hostname,
        )
        _safe_send_error(handler, HTTPStatus.FORBIDDEN, "logo fora do catalogo local")
        return
    # O cache só contém o que já passou pela checagem de rede privada no
    # download; consultá-lo antes evita um getaddrinfo por logo já servido.
    cached = _read_logo_proxy_cache(url)
    if cached is not None:
        data, ct = cached
        _log_http_event(
            handler,
            "logo_proxy",
            status=200,
            reason="cache_hit",
            logo_host=parsed.hostname,
            content_type=ct,
            bytes=len(data),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        _write_binary_response(
            handler,
            data,
            content_type=ct,
            cache_control="public, max-age=86400",
        )
        return
    fetch_url = logo_fetch_url(url)
    fetch_host = urlparse(fetch_url).hostname or parsed.hostname
    # A consulta ao DNS só se repete quando a checagem de rede privada
    # recusa o host; host morto já conhecido sai antes dela.
    if _logo_host_known_dead(fetch_host) or (
        _is_private_network_host(fetch_host) and _logo_host_unresolved(fetch_host)
    ):
        _log_http_event(
            handler,
            "logo_proxy",
            status=502,
            reason="upstream_dns_error",
            logo_host=fetch_host,
        )
        _safe_send_error(handler, HTTPStatus.BAD_GATEWAY, "logo host inexistente")
        return
    if _is_private_network_host(fetch_host):
        _log_http_event(
            handler,
            "logo_proxy",
            status=403,
            reason="blocked_private_host",
            logo_host=fetch_host,
        )
        _safe_send_error(handler, HTTPStatus.FORBIDDEN, "logo host bloqueado")
        return
    try:
        req = Request(
            fetch_url, headers={"User-Agent": USER_AGENT, "Accept": "image/*,*/*"}
        )
        with urlopen(req, timeout=_LOGO_TIMEOUT) as resp:
            ct = resp.headers.get_content_type() or "image/png"
            if not ct.startswith("image/"):
                _log_http_event(
                    handler,
                    "logo_proxy",
                    status=502,
                    reason="upstream_not_image",
                    logo_host=parsed.hostname,
                    content_type=ct,
                )
                _safe_send_error(
                    handler, HTTPStatus.BAD_GATEWAY, "logo upstream nao e imagem"
                )
                return
            expected_length = resp.headers.get("Content-Length")
            data = _read_limited_response(resp, LOGO_MAX_BYTES)
            if expected_length and int(expected_length) != len(data):
                raise ValueError("incomplete image response")
            if not _image_payload_complete(data, ct):
                raise ValueError("incomplete image payload")
    except ValueError as exc:
        incomplete = "incomplete image" in str(exc)
        _log_http_event(
            handler,
            "logo_proxy",
            status=502,
            reason="upstream_incomplete_image" if incomplete else "upstream_too_large",
            logo_host=parsed.hostname,
            limit=LOGO_MAX_BYTES,
        )
        message = (
            "logo upstream incompleta" if incomplete else "logo upstream excede limite"
        )
        _safe_send_error(handler, HTTPStatus.BAD_GATEWAY, message)
        return
    except HTTPError as exc:
        code = exc.code
        exc.close()
        _log_http_event(
            handler,
            "logo_proxy",
            status=502,
            reason="upstream_http_error",
            logo_host=parsed.hostname,
            upstream_status=code,
        )
        _safe_send_error(handler, HTTPStatus.BAD_GATEWAY, "logo upstream error")
        return
    except URLError as exc:
        _log_http_event(
            handler,
            "logo_proxy",
            status=502,
            reason="upstream_url_error",
            logo_host=parsed.hostname,
            error=exc.reason,
        )
        _safe_send_error(handler, HTTPStatus.BAD_GATEWAY, "logo upstream error")
        return
    except Exception as exc:
        _log_http_event(
            handler,
            "logo_proxy",
            status=502,
            reason="upstream_error",
            logo_host=parsed.hostname,
            error=f"{type(exc).__name__}: {exc}",
        )
        _safe_send_error(handler, HTTPStatus.BAD_GATEWAY, "logo upstream error")
        return
    _write_logo_proxy_cache(url, data, ct)
    _log_http_event(
        handler,
        "logo_proxy",
        status=200,
        reason="ok",
        logo_host=parsed.hostname,
        content_type=ct,
        bytes=len(data),
        duration_ms=int((time.monotonic() - started) * 1000),
    )
    _write_binary_response(
        handler,
        data,
        content_type=ct,
        cache_control="public, max-age=86400",
    )


def _json_etag(payload: dict[str, object]) -> str:
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return f'"{hashlib.sha256(canonical).hexdigest()}"'


def _if_none_match_matches(raw_header: str, etag: str) -> bool:
    def normalize(value: str) -> str:
        value = value.strip()
        return value[2:].strip() if value.startswith("W/") else value

    return any(
        normalize(candidate) in {"*", etag}
        for candidate in raw_header.split(",")
        if candidate.strip()
    )


_GUIDE_LOCK = threading.Lock()
_GUIDE_INDEX: hub_guide.GuideIndex | None = None


def _guide_channel_ids(store: ChannelStore) -> frozenset[str]:
    """Canais que o guia indexa: os que tocam, pelo índice ou pela loja."""
    index = _active_channel_index()
    if index is None:
        return store.tvg_ids()
    working = index.query(channel_index.Filters(adult="all"), limit=10**9).cards
    return frozenset(
        tvg_id
        for _card, variants in working
        for variant in variants
        if (tvg_id := str(variant.get("tvg_id") or "").strip().lower())
    )


def _guide_index(store: ChannelStore) -> hub_guide.GuideIndex:
    """Índice único do processo, criado no 1º pedido (o boot não baixa guias)."""
    global _GUIDE_INDEX
    with _GUIDE_LOCK:
        if _GUIDE_INDEX is None:
            from iptv_pipeline import load_epg_urls

            _GUIDE_INDEX = hub_guide.GuideIndex(
                load_epg_urls,
                lambda: _guide_channel_ids(store),
                fetch=lambda url: hub_guide.download_guide(url, USER_AGENT),
                # Índice pronto vindo da máquina de cálculo; ver hub_guide.
                snapshot_path=DATA_DIR / "guide" / "index.json.gz",
            )
        return _GUIDE_INDEX


def _guide_payload(store: ChannelStore, raw_ids: str) -> dict[str, object]:
    ids = [item for item in raw_ids.split(",") if item.strip()]
    index = _guide_index(store)
    index.ensure_fresh()
    guide = index.lookup(ids[: hub_guide.MAX_IDS_PER_REQUEST])
    # ADD-09: o que o guia do servidor não cobre vem do guia das listas do
    # usuário (canais de lista chegam como ``lista:<chave>:tv:<id>``).
    missing = [
        item for item in ids[: hub_guide.MAX_IDS_PER_REQUEST] if item not in guide
    ]
    if missing and _ADDON_HUB is not None:
        guide.update(_addon_lists().guide_lookup(missing))
    return {"ok": True, **index.status(), "guide": guide}


#: Página "Ao vivo" do Hub: o que passa agora, por categoria, e os próximos
#: programas de esporte. Limites pensados para o celular: a resposta inteira
#: fica na casa de dezenas de KB.
GUIDE_NOW_LIVE_LIMIT = 12
GUIDE_NOW_SPORTS_LIMIT = 24
GUIDE_NOW_UPCOMING_LIMIT = 16
#: Fontes por canal na resposta: o bastante para o player cair na próxima.
#: Com todas (um canal chega a 27), cada item passava de 6 KB.
GUIDE_NOW_VARIANTS = 4
GUIDE_NOW_UPCOMING_SECONDS = 12 * 3600
#: Título com cara de transmissão de evento: "Flamengo x Vasco", "ao vivo".
_GUIDE_EVENT_RE = re.compile(
    r"\s(?:x|vs\.?|v)\s|\bao vivo\b|\blive\b|\ben vivo\b|\ben directo\b",
    re.IGNORECASE,
)


def _guide_now_payload(
    index: channel_index.ChannelIndex | None,
    guide: hub_guide.GuideIndex,
    now: float,
) -> dict[str, object]:
    """O que está no ar agora, um item por canal, agrupado por categoria.

    Só entram canais funcionando e com programa no guia. Em esportes, as
    transmissões com cara de evento vêm antes, e a seção ganha os próximos
    programas das 12 h seguintes em ordem de horário.
    """
    guide.ensure_fresh()
    status = guide.status()
    if index is None:
        return {"ok": True, **status, "now": int(now), "sections": []}
    filters = channel_index.Filters.from_query({})
    by_genre: dict[str, list[channel_index.Match]] = {}
    for card, variants in index.query(filters, limit=10**9).cards:
        by_genre.setdefault(card.genre, []).append((card, variants))
    sections: list[dict[str, object]] = []
    for slug, label in channel_index.GENRES:
        live: list[tuple[tuple, dict]] = []
        upcoming: list[tuple[float, dict]] = []
        for card, variants in by_genre.get(slug, ()):
            ids = list(dict.fromkeys(v["tvg_id"] for v in variants if v.get("tvg_id")))[
                : hub_guide.MAX_IDS_PER_REQUEST
            ]
            found = guide.lookup(ids)
            # A primeira fonte com guia vale pelo card: as outras repetem.
            entry = next((found[item] for item in ids if item in found), None)
            if not entry:
                continue
            group = _compact_channel_group(
                _index_group(card, variants[:GUIDE_NOW_VARIANTS])
            )
            current = entry.get("now")
            following = entry.get("next")
            if isinstance(current, dict):
                item = {"group": group, "now": current}
                if isinstance(following, dict):
                    item["next"] = following
                home = variants[0].get("country") == channel_index.HOME_COUNTRY
                event = bool(_GUIDE_EVENT_RE.search(str(current["title"])))
                live.append(((not event, not home, card.order), item))
            if (
                slug == "esportes"
                and isinstance(following, dict)
                and following["start"] - now <= GUIDE_NOW_UPCOMING_SECONDS
            ):
                upcoming.append(
                    (float(following["start"]), {"group": group, "next": following})
                )
        if not live and not upcoming:
            continue
        live.sort(key=lambda pair: pair[0])
        upcoming.sort(key=lambda pair: pair[0])
        limit = GUIDE_NOW_SPORTS_LIMIT if slug == "esportes" else GUIDE_NOW_LIVE_LIMIT
        sections.append(
            {
                "slug": slug,
                "title": label,
                "total": len(live),
                "live": [item for _key, item in live[:limit]],
                "upcoming": [
                    item for _start, item in upcoming[:GUIDE_NOW_UPCOMING_LIMIT]
                ],
            }
        )
    # Esportes abre a página; as demais seguem a ordem das categorias.
    sections.sort(key=lambda section: section["slug"] != "esportes")
    return {"ok": True, **status, "now": int(now), "sections": sections}


def not_modified_response(
    handler: BaseHTTPRequestHandler, etag: str, cache_control: str | None = None
) -> bool:
    """Responde 304 se o cliente já tem ``etag``; ``True`` quando respondeu.

    Chamado antes de montar o payload, poupa o trabalho inteiro (AUD-18).
    """
    request_headers = getattr(handler, "headers", {})
    if not _if_none_match_matches(request_headers.get("If-None-Match", ""), etag):
        return False
    handler.send_response(HTTPStatus.NOT_MODIFIED)
    handler.send_header("ETag", etag)
    if cache_control:
        handler.send_header("Cache-Control", cache_control)
    _send_cors_headers(handler)
    _set_control_cookie(handler)
    try:
        handler.end_headers()
    except (BrokenPipeError, ConnectionResetError):
        pass
    return True


def _catalog_v3_files(run: str, country: str, name: str) -> Iterator[Path]:
    yield SNAPSHOTS_DIR / run / "derived/catalog-v3" / country / name
    if name != "manifest.json":
        # O ponteiro pode virar entre o manifesto e a última parte do cliente.
        for snap in SNAPSHOTS_DIR.glob("*"):
            if snap.name != run and re.fullmatch("[A-Za-z0-9-]+", snap.name):
                yield snap / "derived/catalog-v3" / country / name


def _serve_catalog_v3(
    handler: BaseHTTPRequestHandler,
    path: str,
    query: str,
    remember: Callable[[str], None] | None = None,
) -> None:
    params = parse_qs(query, keep_blank_values=True)
    country = _catalog_scope_country(params["country"]) if "country" in params else ""
    match = re.fullmatch(r"/api/catalog-v3/parts/([a-f0-9]{64})", path)
    if country is None or (not match and path != "/api/catalog-v3/manifest"):
        json_response(handler, {"ok": False, "error": "invalid_catalog_request"}, 400)
        return
    name = match[1] + ".json.gz" if match else "manifest.json"
    run = ChannelStore._published_run_id()
    if run and re.fullmatch("[A-Za-z0-9-]+", run):
        for candidate in _catalog_v3_files(run, country, name):
            try:
                body = candidate.read_bytes()
            except FileNotFoundError:
                continue
            except OSError:
                json_response(
                    handler, {"ok": False, "error": "catalog_read_failed"}, 503
                )
                return
            break
        else:
            body = None
    else:
        body = None
    if body is None:
        json_response(
            handler,
            {"ok": False, "error": "catalog_v3_unavailable"},
            404,
            cache_control="no-store",
        )
        return

    # Só país publicado conta: um código sem canais tiraria um país em uso.
    if remember and country and not match:
        remember(country)
    if match:
        # A parte já está comprimida. Não gaste CPU do host para adaptá-la.
        if not _accepts_gzip(handler):
            json_response(
                handler,
                {"ok": False, "error": "gzip_required"},
                406,
                cache_control="no-store",
            )
            return
        cache = "private, max-age=31536000, immutable"
    else:
        cache = "private, no-cache"
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        if not_modified_response(handler, etag, cache):
            return
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", cache)
    if match:
        handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Vary", "Accept-Encoding")
    else:
        handler.send_header("ETag", etag)
    _send_cors_headers(handler)
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(body)


def json_response(
    handler: BaseHTTPRequestHandler,
    payload: dict[str, object],
    status: int = 200,
    *,
    etag: str | None = None,
    cache_control: str | None = None,
) -> bool:
    """Responde em JSON; falso quando quem pediu já não recebia."""
    with _v2_phase("serialization"):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if (
        status == HTTPStatus.OK
        and etag
        and not_modified_response(handler, etag, cache_control)
    ):
        return True
    # Grupos de canais passam de 400 KB em JSON; na PWA pela LAN isso pesa.
    compressed = len(raw) >= _GZIP_MIN_BYTES and _accepts_gzip(handler)
    if compressed:
        raw = gzip.compress(raw, compresslevel=5)
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    if compressed:
        handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Vary", "Accept-Encoding")
    if etag:
        handler.send_header("ETag", etag)
    if cache_control:
        handler.send_header("Cache-Control", cache_control)
    _send_cors_headers(handler)
    _set_control_cookie(handler)
    try:
        handler.end_headers()
        if getattr(handler, "command", "GET") != "HEAD":
            handler.wfile.write(raw)
    except (BrokenPipeError, ConnectionResetError):
        # Client disconnected after headers were prepared (for example a short
        # health check that closes the socket early).
        return False
    return True


def json_bytes_response(
    handler: BaseHTTPRequestHandler,
    raw: bytes,
    *,
    etag: str,
    cache_control: str = "public, max-age=31536000, immutable",
) -> None:
    if _if_none_match_matches(handler.headers.get("If-None-Match", ""), etag):
        handler.send_response(HTTPStatus.NOT_MODIFIED)
        handler.send_header("ETag", etag)
        handler.send_header("Cache-Control", cache_control)
        _send_cors_headers(handler)
        handler.end_headers()
        return
    accepts_gzip = "gzip" in handler.headers.get("Accept-Encoding", "").lower()
    body = gzip.compress(raw, compresslevel=6) if accepts_gzip else raw
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("ETag", etag)
    handler.send_header("Cache-Control", cache_control)
    if accepts_gzip:
        handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Vary", "Accept-Encoding")
    _send_cors_headers(handler)
    try:
        handler.end_headers()
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
        return


def is_hls_manifest(url: str, content_type: str, raw: bytes) -> bool:
    path = urlparse(url).path.lower()
    return (
        path.endswith((".m3u8", ".m3u"))
        or content_type in {"application/vnd.apple.mpegurl", "audio/x-mpegurl"}
        or raw.lstrip().startswith(b"#EXTM3U")
    )


# Content-Types de mídia binária: têm prioridade sobre a extensão da URL.
# Alguns servidores entregam MPEG-TS cru numa URL .m3u8 (shorteners que
# redirecionam). Tratar como "manifest" trunca o stream live em
# PROXY_MANIFEST_LIMIT bytes → playback quebra. Nunca bufferizar esses.
_BINARY_MEDIA_CONTENT_TYPES = frozenset(
    {
        "video/mp2t",
        "video/mpeg",
        "audio/mp2t",
        "video/mp4",
        "application/mp4",
        "video/webm",
        "video/ogg",
    }
)


def _looks_like_hls_manifest(url: str, content_type: str) -> bool:
    ct = (content_type or "").lower().split(";")[0].strip()
    if ct in _BINARY_MEDIA_CONTENT_TYPES:
        return False
    path = urlparse(url).path.lower()
    return path.endswith((".m3u8", ".m3u")) or ct in {
        "application/vnd.apple.mpegurl",
        "audio/x-mpegurl",
    }


_CONTENT_RANGE_RE = re.compile(r"bytes (\d+)-(\d+)/(\d+|\*)")


def _consistent_content_range(
    content_range: str | None, length: str | None
) -> str | None:
    """Alinha o fim do ``Content-Range`` ao corpo que a origem realmente manda.

    Painéis Xtream respondem ``Range: bytes=0-1`` com ``Content-Length: 2`` e
    ``Content-Range: bytes 0-<fim do arquivo>/<total>``. Chrome e mpv ignoram a
    contradição; o AVFoundation do Safari/iOS aborta o vídeo progressivo.
    """
    match = _CONTENT_RANGE_RE.fullmatch((content_range or "").strip())
    if not match or not (length or "").isdigit() or int(length or 0) <= 0:
        return content_range
    start = int(match.group(1))
    return f"bytes {start}-{start + int(length or 0) - 1}/{match.group(3)}"


def _send_upstream_stream(
    handler: BaseHTTPRequestHandler,
    response,
    *,
    status: int,
    content_type: str,
    content_range: str | None,
    accept_ranges: str | None,
    reopen: Callable | None = None,
) -> None:
    current = response
    try:
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        length = response.headers.get("Content-Length")
        content_range = _consistent_content_range(content_range, length)
        if length:
            handler.send_header("Content-Length", length)
        handler.send_header("Cache-Control", "no-store")
        _send_cors_headers(handler)
        handler.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        if content_range:
            handler.send_header("Content-Range", content_range)
        if accept_ranges:
            handler.send_header("Accept-Ranges", accept_ranges)
        handler.end_headers()
        failures = 0
        pending = bytearray()
        packet_size = 0
        while True:
            if current is not None:
                try:
                    chunk = getattr(current, "read1", current.read)(PROXY_CHUNK_SIZE)
                except (TimeoutError, URLError, OSError):
                    if reopen is None:
                        raise
                    chunk = b""
                if chunk:
                    if reopen is not None and packet_size >= 0:
                        failures = 0
                        pending.extend(chunk)
                        if not packet_size:
                            sync = _find_ts_sync(pending)
                            if sync is None:
                                if len(pending) < _TS_SYNC_SEARCH_LIMIT:
                                    continue
                                # Não é TS: repassa como veio, sem alinhar.
                                print(
                                    "[playback] TS: sem sync, repasse cru",
                                    file=sys.stderr,
                                )
                                packet_size = -1
                                chunk = bytes(pending)
                                pending.clear()
                            else:
                                packet_size, start = sync
                                del pending[:start]
                        if packet_size > 0:
                            complete = len(pending) // packet_size * packet_size
                            chunk = bytes(pending[:complete])
                            del pending[:complete]
                        if not chunk:
                            continue
                    handler.wfile.write(chunk)
                    if reopen is not None:
                        handler.wfile.flush()
                    failures = 0
                    continue
            if reopen is None:
                break
            if current is not None:
                current.close()
                current = None
            # Uma conexão pode terminar no meio dos 188/192/204 bytes do pacote.
            pending.clear()
            packet_size = min(packet_size, 0)
            if failures >= 6:
                print("[playback] TS: limite de reconexoes sem dados", file=sys.stderr)
                break
            failures += 1
            print(f"[playback] TS: reconexao {failures}", file=sys.stderr)
            time.sleep(min(3, 0.25 * 2 ** (failures - 1)))
            try:
                current = reopen()
                if not _is_continuous_ts(current):
                    break
            except HTTPError as exc:
                exc.close()
            except (URLError, OSError):
                pass
    except (BrokenPipeError, ConnectionResetError):
        return
    finally:
        if current is not None and current is not response:
            current.close()


# (tamanho do pacote, deslocamento do 0x47): TS, M2TS com timestamp, TS+FEC.
_TS_LAYOUTS = ((188, 0), (192, 4), (204, 0))
_TS_SYNC_SEARCH_LIMIT = 64 * 1024


def _find_ts_sync(buf: bytes | bytearray) -> tuple[int, int] | None:
    """Tamanho e início do primeiro trecho com três pacotes TS seguidos.

    O sync pode não estar no byte zero (lixo antes do primeiro pacote); o
    demuxer do navegador só procura uma vez, então o alinhamento é feito aqui.
    """
    sync = buf.find(0x47)
    while sync >= 0:
        for size, offset in _TS_LAYOUTS:
            start = sync - offset
            last = sync + size * 2
            if start >= 0 and last < len(buf) and buf[sync + size] == buf[last] == 0x47:
                return size, start
        sync = buf.find(0x47, sync + 1)
    return None


def _is_continuous_ts(response) -> bool:
    return (
        response.status == HTTPStatus.OK
        and not response.headers.get("Content-Length")
        and not response.headers.get("Content-Range")
        and response.headers.get_content_type()
        in {"video/mp2t", "video/mpeg", "audio/mp2t", "application/octet-stream"}
    )


def _body_is_not_manifest(response: object) -> bool:
    """Corpo que se diz playlist, por MIME ou extensão, e não é.

    Há origem que entrega a chave AES-128 como ``application/vnd.apple.mpegurl``.
    Reescrita como texto, a chave perde os 16 bytes e o canal não toca.
    """
    peek = getattr(response, "peek", None)
    if not callable(peek):
        return False
    prefix = peek(512)[:512].removeprefix(b"\xef\xbb\xbf").lstrip()
    signature = b"#EXTM3U"
    return bool(prefix) and prefix[: len(signature)] != signature[: len(prefix)]


def _hls_body_hint(response: object, content_type: str) -> bool:
    """Detecta HLS textual sem consumir bytes de segmentos ou respostas parciais."""
    if (
        content_type not in {"text/plain", "application/octet-stream"}
        or getattr(response, "status", 200) != 200
    ):
        return False
    peek = getattr(response, "peek", None)
    if not callable(peek):
        return False
    prefix = peek(512)[:512].removeprefix(b"\xef\xbb\xbf").lstrip()
    return prefix.startswith((b"#EXTM3U\n", b"#EXTM3U\r\n")) and b"#EXT-X-" in prefix


def hls_proxy_response(
    handler: BaseHTTPRequestHandler, relay: HlsRelay, url: str, *, live: bool = False
) -> None:
    url = url.strip()
    if not relay.is_allowed(url):
        json_response(
            handler,
            {
                "ok": False,
                "error": "url fora da biblioteca local ou manifest HLS autorizado",
            },
            status=HTTPStatus.FORBIDDEN,
        )
        return

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
    }
    if range_header := handler.headers.get("Range"):
        headers["Range"] = range_header

    try:
        request = Request(url, headers=headers)
        timeout = min(PROXY_TIMEOUT, 8) if live else PROXY_TIMEOUT
        with urlopen(request, timeout=timeout) as response:
            final_url = response.geturl() or url
            content_type = (
                response.headers.get_content_type() or "application/octet-stream"
            )
            status = getattr(response, "status", HTTPStatus.OK)
            content_range = response.headers.get("Content-Range")
            accept_ranges = response.headers.get("Accept-Ranges")
            relay.remember(final_url)

            if (
                _looks_like_hls_manifest(final_url, content_type)
                and not _body_is_not_manifest(response)
            ) or _hls_body_hint(response, content_type):
                raw = _read_limited_response(response, PROXY_MANIFEST_LIMIT)
            else:
                _send_upstream_stream(
                    handler,
                    response,
                    status=status,
                    content_type=content_type,
                    content_range=content_range,
                    accept_ranges=accept_ranges,
                    reopen=(
                        (lambda: urlopen(request, timeout=timeout))
                        if live and not range_header and _is_continuous_ts(response)
                        else None
                    ),
                )
                return
    except HTTPError as exc:
        code = exc.code
        exc.close()
        json_response(
            handler,
            {"ok": False, "error": f"http upstream {code}"},
            status=HTTPStatus.BAD_GATEWAY,
        )
        return
    except (TimeoutError, URLError, OSError) as exc:
        print(f"[warn] hls_proxy: upstream error: {exc}", file=sys.stderr)
        json_response(
            handler,
            {"ok": False, "error": "upstream indisponivel"},
            status=HTTPStatus.BAD_GATEWAY,
        )
        return
    except ValueError:
        json_response(
            handler,
            {"ok": False, "error": "manifest upstream excede limite"},
            status=HTTPStatus.BAD_GATEWAY,
        )
        return

    # Só reescrever manifest reconhecido por URL, MIME ou assinatura HLS.
    raw = relay.rewrite_manifest(raw, final_url)
    try:
        handler.send_response(HTTPStatus.OK)
        handler.send_header("Content-Type", "application/vnd.apple.mpegurl")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        _send_cors_headers(handler)
        handler.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        handler.end_headers()
        handler.wfile.write(raw)
    except (BrokenPipeError, ConnectionResetError):
        # HLS/MPEG-TS players routinely abort in-flight segment requests when
        # switching rendition, retrying, closing the player, or falling back to
        # another loader. Treat that as normal client disconnect noise.
        return


def _probe_error_code(exc: Exception) -> str:
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, socket.gaierror):
        return "dns"
    if isinstance(reason, ConnectionRefusedError):
        return "refused"
    if isinstance(reason, ConnectionResetError):
        return "reset"
    if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError):
        return "timeout"
    if "ssl" in type(reason).__module__ or "certificate" in str(reason).lower():
        return "tls"
    return "network"


# host -> (painel serve HLS, expira em): só o primeiro canal de um painel
# sem HLS paga a tentativa; os demais vão direto ao probe do TS.
_origin_hls_hosts: dict[str, tuple[bool, float]] = {}
_ORIGIN_HLS_TTL = 30 * 60


def _probe_origin_hls(url: str, relay: HlsRelay, runtime, headers: dict) -> dict | None:
    """Painéis Xtream também oferecem HLS; não presuma que todo .ts é infinito.

    Medido em 2026-10-15: a conta com ``active_cons`` 8 para ``max_connections``
    3 derrubava cada conexão TS em 2–3 s, enquanto o ``.m3u8`` do mesmo canal
    rendeu 90 s seguidos sem falha de segmento.
    """
    parsed = urlparse(url)
    if not re.fullmatch(r"/(?:live/)?[^/]+/[^/]+/\d+\.ts", parsed.path, re.I):
        return None
    known = _origin_hls_hosts.get(parsed.netloc)
    if known and not known[0] and known[1] > runtime.now():
        return None
    candidate = parsed._replace(path=parsed.path[:-3] + ".m3u8").geturl()
    # Range de 1 KiB do probe TS truncaria o manifesto ou levaria a 416.
    headers = {k: v for k, v in headers.items() if k.lower() != "range"}
    _origin_hls_hosts[parsed.netloc] = (False, runtime.now() + _ORIGIN_HLS_TTL)
    try:
        with runtime.open_url(
            Request(candidate, headers=headers), timeout=min(PROXY_TIMEOUT, 3)
        ) as response:
            final = response.geturl() or candidate
            raw = response.read(min(PROXY_MANIFEST_LIMIT, 8192))
            manifest = raw.decode("utf-8-sig", errors="replace").lstrip()
            if not manifest.startswith("#EXTM3U") or not (
                "#EXT-X-STREAM-INF:" in manifest
                or ("#EXT-X-TARGETDURATION:" in manifest and "#EXTINF:" in manifest)
            ):
                return None
            _origin_hls_hosts[parsed.netloc] = (True, runtime.now() + _ORIGIN_HLS_TTL)
            relay.remember_playback(url, candidate)
            relay.remember(final)
            return {
                "ok": True,
                "status": int(response.status),
                "contentType": "application/x-mpegurl",
                "finalUrl": final,
                "playbackUrl": candidate,
            }
    except HTTPError as exc:
        exc.close()
    except (URLError, OSError, ValueError):
        pass
    return None


def stream_probe_response(
    handler: BaseHTTPRequestHandler,
    relay: HlsRelay,
    url: str,
    *,
    runtime: ControlRoomRuntime | None = None,
) -> None:
    """Probe HTTP para o player web: segue redirects e devolve status,
    Content-Type real e finalUrl — mesmo contrato do stream:probe do Electron.
    Restrito a URLs do catálogo local (mesma allowlist do /hls-proxy).

    Usa urllib primeiro; se falhar (alguns servidores bloqueiam o urllib por
    TLS fingerprint ou headers), faz fallback via curl que é mais aceito."""
    runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME
    url = url.strip()
    if not url or not relay.is_allowed(url):
        json_response(
            handler,
            {
                "ok": False,
                "error": "url fora do catalogo local",
                "errorCode": "not_in_catalog",
            },
            status=HTTPStatus.FORBIDDEN,
        )
        return
    req = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            # Range pequeno: origens live não devem entregar corpo infinito no probe
            "Range": "bytes=0-1023",
        },
    )
    if preferred := _probe_origin_hls(url, relay, runtime, dict(req.header_items())):
        json_response(handler, preferred)
        return
    try:
        with runtime.open_url(req, timeout=PROXY_TIMEOUT) as response:
            final_url = response.geturl() or url
            content_type = response.headers.get("Content-Type", "") or ""
            status = int(getattr(response, "status", 0) or 200)
        relay.remember(final_url)
        json_response(
            handler,
            {
                "ok": True,
                "status": status,
                "contentType": content_type,
                "finalUrl": final_url,
            },
        )
        return
    except HTTPError as exc:
        code = exc.code
        exc.close()
        json_response(
            handler,
            {"ok": False, "status": code, "error": f"HTTP {code}"},
        )
        return
    except (TimeoutError, URLError, OSError, UnicodeEncodeError, ValueError) as exc:
        # urllib falhou (timeout, rede, ou URL com caracteres não-ASCII que o
        # http.client interno não consegue enviar) — tenta curl como fallback.
        last_exc: Exception = exc

    curl = runtime.find_binary("curl")
    if curl:
        try:
            result = runtime.run(
                [
                    curl,
                    "-sS",
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}\n%{content_type}\n%{url_effective}",
                    "-A",
                    USER_AGENT,
                    "-H",
                    "Accept: */*",
                    "-r",
                    "0-1023",
                    "-L",
                    "--max-time",
                    str(PROXY_TIMEOUT),
                    url,
                ],
                capture_output=True,
                text=True,
                timeout=PROXY_TIMEOUT + 5,
            )
            lines = result.stdout.strip().split("\n")
            if lines and lines[0].isdigit():
                status = int(lines[0])
                content_type = lines[1] if len(lines) > 1 else ""
                final_url = lines[2] if len(lines) > 2 else url
                relay.remember(final_url)
                json_response(
                    handler,
                    {
                        "ok": True,
                        "status": status,
                        "contentType": content_type,
                        "finalUrl": final_url,
                    },
                )
                return
        except (subprocess.TimeoutExpired, OSError) as exc:
            last_exc = exc

    json_response(
        handler,
        {"ok": False, "error": str(last_exc), "errorCode": _probe_error_code(last_exc)},
    )


def _probe_codecs(
    ffmpeg: str,
    url: str,
    *,
    runtime: ControlRoomRuntime | None = None,
) -> tuple[str, str]:
    """Retorna (video_codec, audio_codec) em minúsculas via ffprobe.

    Best-effort: em qualquer falha (timeout, formato estranho) devolve strings
    vazias, sinalizando "desconhecido" — quem decide se recodifica.
    """
    runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME
    ffprobe = runtime.find_binary("ffprobe")
    if not ffprobe:
        return "", ""
    # Uma conexão entrega os dois primeiros streams, inclusive no MPEG-TS
    # (o CSV pode duplicar codecs entre programa e streams).
    timeout = min(PROBE_CODEC_TIMEOUT, 5)
    try:
        result = runtime.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name",
                "-of",
                "json",
                "-user_agent",
                USER_AGENT,
                "-rw_timeout",
                str(timeout * 1_000_000),
                url,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode:
            return "", ""
        codecs: dict[str, str] = {}
        for stream in json.loads(result.stdout)["streams"]:
            codecs.setdefault(
                stream["codec_type"], stream.get("codec_name", "").lower()
            )
        return codecs.get("video", ""), codecs.get("audio", "")
    except (
        subprocess.TimeoutExpired,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ):
        return "", ""


#: Marcas que o decodificador H.264 do ffmpeg emite quando o bitstream chega
#: quebrado (referências inválidas, NAL truncada, macrobloco corrompido).
DAMAGED_VIDEO_MARKERS = (
    "mmco: unref",
    "exceeds max",
    "corrupt",
    "no frame!",
    "non-existing pps",
    "decode_slice_header",
    "invalid nal",
    "error while decoding mb",
)

#: Uma queixa isolada é rotina em IPTV ao vivo e não justifica recodificar 1080p;
#: fonte realmente quebrada reclama continuamente. Medido: 6 ocorrências em 4 s
#: no canal defeituoso contra 0 nos saudáveis.
DAMAGED_VIDEO_THRESHOLD = 3

#: Janela de decodificação do diagnóstico. Só roda ao abrir sessão de transcode
#: (caminho de último recurso), e a sessão é reaproveitada depois.
DAMAGED_VIDEO_PROBE_SECONDS = 4


def _video_bitstream_is_damaged(
    ffmpeg: str,
    url: str,
    *,
    runtime: ControlRoomRuntime | None = None,
) -> bool:
    """Decodifica alguns segundos e diz se o vídeo chega corrompido na origem.

    ``-c:v copy`` no transcode existe para poupar CPU, mas copiar não conserta
    bitstream quebrado: o Chromium recusa o buffer (``bufferAppendError`` no MSE,
    ``MEDIA_ERR_DECODE`` no <video>) e o último fallback falhava igual ao
    primeiro. Quando a origem está danificada só recodificar resolve — medido
    com o Sport TV + FHD, que só toca após ``-c:v libx264``.

    Best-effort: em qualquer falha responde ``False`` e mantém o caminho barato.
    """
    runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME
    try:
        result = runtime.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "warning",
                "-nostdin",
                "-user_agent",
                USER_AGENT,
                "-fflags",
                "+discardcorrupt+genpts+igndts+ignidx",
                "-err_detect",
                "ignore_err",
                "-i",
                url,
                "-map",
                "0:v:0",
                "-t",
                str(DAMAGED_VIDEO_PROBE_SECONDS),
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=DAMAGED_VIDEO_PROBE_SECONDS + 3,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return _count_damage_markers(result.stderr or "") >= DAMAGED_VIDEO_THRESHOLD


def _count_damage_markers(stderr: str) -> int:
    """Conta queixas do decodificador, expandindo o resumo do ffmpeg.

    O ffmpeg colapsa repetições em "Last message repeated N times"; ignorar isso
    subcontaria justamente as fontes mais quebradas, que é quando o reparo importa.
    """
    total = 0
    previous_was_marker = False
    for line in stderr.splitlines():
        lowered = line.lower()
        repeated = re.search(r"last message repeated (\d+) times", lowered)
        if repeated:
            if previous_was_marker:
                total += int(repeated.group(1))
            continue
        previous_was_marker = any(m in lowered for m in DAMAGED_VIDEO_MARKERS)
        if previous_was_marker:
            total += 1
    return total


# ── Transcode HLS (segmentado) ──────────────────────────────────────────────
# O Safari iOS não aceita fMP4 contínuo via <video src> para streams ao vivo
# (NotSupportedError code=4). O único formato live que o Safari toca nativamente
# de forma confiável é HLS. Por isso o transcode segmenta o stream via
# `ffmpeg -f hls` em disco e serve um manifest .m3u8 + segments .ts que o
# Safari consome nativamente — sempre H.264+AAC, máxima compatibilidade.

_transcode_sessions: dict[str, dict] = {}
_transcode_lock = threading.Lock()
# Uma abertura lenta não deve bloquear todas as outras origens.
_transcode_start_locks = [threading.Lock() for _ in range(64)]
_transcode_client_locks = [threading.Lock() for _ in range(64)]
# Reinícios seguidos de um live que morre antes de 60 s; depois disso a
# playlist para de crescer e o player troca de caminho/fonte.
_TRANSCODE_MAX_RESTARTS = 6
# Resultado dos ffprobe por URL. Abrir o mesmo canal de novo (outro aparelho,
# zapping de volta) refazia dois probes contra a origem antes do 1º segmento:
# era o "cold start" que estourava o prazo do player no iPhone (IOS3).
_TRANSCODE_PROBE_TTL = 120
_TRANSCODE_PROBE_MAX = 256
_HEVC_CODECS = ("hevc", "h265")
_TRANSCODE_INIT_NAME = "init.mp4"
MAX_AUDIO_TRACKS = 32
_ProbeResult = tuple[str | None, str | None, bool]
_transcode_probe_cache: collections.OrderedDict[
    tuple[str, bool], tuple[float, _ProbeResult]
] = collections.OrderedDict()
_probe_pending: dict[tuple[str, bool], Future[_ProbeResult]] = {}
_probe_lock = threading.Lock()


def _forget_probe(url: str, vod: bool) -> None:
    with _probe_lock:
        _transcode_probe_cache.pop((url, vod), None)


def _gc_transcode_sessions(*, runtime: ControlRoomRuntime | None = None) -> None:
    """Remove sessões inativas/expiradas e mata o ffmpeg associado."""
    runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME
    now = runtime.now()
    with _transcode_lock:
        for sid, sess in list(_transcode_sessions.items()):
            last = sess.get("last_access", 0)
            if now - last > sess.get("ttl", TRANSCODE_SESSION_TTL):
                proc = sess.get("proc")
                if proc and proc.poll() is None:
                    proc.terminate()
                _transcode_sessions.pop(sid, None)
                # limpa arquivos
                d = TRANSCODE_HLS_DIR / sid
                if d.exists():
                    shutil.rmtree(d, ignore_errors=True)


def _stop_transcode_sessions() -> None:
    """Encerra as conversões com o servidor.

    Cada ffmpeg tem grupo próprio e não recebe o sinal do servidor: sem isto,
    um ao vivo seguia convertendo sozinho, um núcleo por canal, sem fim. É
    ``kill`` porque o app espera só 3 s e os segmentos são descartados.
    """
    with _transcode_lock:
        sessions = dict(_transcode_sessions)
        _transcode_sessions.clear()
    for sid, sess in sessions.items():
        proc = sess.get("proc")
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()
        shutil.rmtree(TRANSCODE_HLS_DIR / sid, ignore_errors=True)


def _transcode_gc_loop() -> None:
    """Coleta sessões de transcode abandonadas mesmo sem novo request.

    O GC só rodava ao abrir outro transcode; fechar o player sem abrir outro
    canal deixava o ffmpeg ao vivo segmentando (~2 núcleos) por dias.
    """
    while not _server_shutting_down.wait(TRANSCODE_GC_INTERVAL):
        _gc_transcode_sessions()


def _catalog_v2_warm_loop(store: ChannelStore) -> None:
    """Mantém o catálogo v2 montado depois de cada publicação.

    Sem a ronda, o primeiro aparelho a sincronizar depois de um run novo paga
    a montagem inteira dentro do tempo de leitura dele.
    """
    while not _server_shutting_down.is_set():
        try:
            store.warm_catalog_v2()
            store.release_idle()
        except Exception as exc:
            # A ronda é otimização: um erro aqui não pode matar a thread nem
            # o servidor; o pedido do aparelho monta sob demanda como antes.
            print(
                f"[catalog] ronda do v2 falhou: {type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
        if _server_shutting_down.wait(CATALOG_V2_WARM_INTERVAL):
            break


def _capture_transcode_errors(pipe, errors: collections.deque) -> None:
    """Drena stderr sem bloquear o FFmpeg nem guardar URLs/um log ilimitado."""
    try:
        for raw in pipe:
            line = re.sub(
                r"(?i)https?://\S+", "<URL>", raw.decode(errors="replace")
            ).strip()[:512]
            if line:
                errors.append(line)
                print(f"[playback] ffmpeg: {line}", file=sys.stderr)
    finally:
        pipe.close()


def _start_transcode_process(cmd: list[str], runtime, errors: collections.deque):
    proc = runtime.popen(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True
    )
    pipe = getattr(proc, "stderr", None)
    if pipe is not None:

        def drain(pipe, errors):
            _capture_transcode_errors(pipe, errors)
            # Somente a cauda sanitizada da sessão. Um live com erros recorrentes
            # não pode encher o disco e o GC pode ter removido o diretório.
            if Path(cmd[-1]).name == "stream.m3u8":
                code = proc.wait()
                try:
                    Path(cmd[-1]).with_name("ffmpeg.log").write_text(
                        "\n".join([*errors, f"returncode={code}", ""]), encoding="utf-8"
                    )
                except OSError:
                    pass

        threading.Thread(target=drain, args=(pipe, errors), daemon=True).start()
    return proc


def _probe_transcode_input(
    ffmpeg: str, url: str, *, vod: bool, runtime: ControlRoomRuntime
) -> tuple[str | None, str | None, bool]:
    """Codecs e defeito de bitstream da origem, com cache curto por URL."""
    key = (url, vod)
    with _probe_lock:
        cached = _transcode_probe_cache.get(key)
        if cached and 0 <= runtime.now() - cached[0] < _TRANSCODE_PROBE_TTL:
            _transcode_probe_cache.move_to_end(key)
            return cached[1]
        _transcode_probe_cache.pop(key, None)
        pending = _probe_pending.get(key)
        if pending is None:
            future: Future[_ProbeResult] = Future()
            _probe_pending[key] = future
    if pending is not None:
        return pending.result()
    try:
        video, audio = _probe_codecs(ffmpeg, url, runtime=runtime)
        # Copiar H.264 preserva corrupção. VOD não precisa dessa conexão extra.
        damaged = (
            not vod
            and video in ("h264", "avc", "", None)
            and _video_bitstream_is_damaged(ffmpeg, url, runtime=runtime)
        )
        result = (video, audio, damaged)
        if video or audio:
            with _probe_lock:
                _transcode_probe_cache[key] = (runtime.now(), result)
                while len(_transcode_probe_cache) > _TRANSCODE_PROBE_MAX:
                    _transcode_probe_cache.popitem(last=False)
        future.set_result(result)
        return result
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _probe_lock:
            del _probe_pending[key]


def _get_or_start_transcode_session(
    ffmpeg: str,
    url: str,
    *,
    vod: bool = False,
    hevc: bool = False,
    start_ms: int = 0,
    audio: int = 0,
    client_id: str = "",
    runtime: ControlRoomRuntime | None = None,
) -> str:
    # Serialize trocas do mesmo player e aberturas da mesma origem, sempre
    # nessa ordem. Nenhum desses locks impede a leitura de segmentos.
    client_lock = (
        _transcode_client_locks[hash(client_id) % len(_transcode_client_locks)]
        if client_id
        else nullcontext()
    )
    with client_lock, _transcode_start_locks[hash(url) % len(_transcode_start_locks)]:
        return _start_transcode_session(
            ffmpeg,
            url,
            vod=vod,
            hevc=hevc,
            start_ms=start_ms,
            audio=audio,
            runtime=runtime,
            client_id=client_id,
        )


def _switch_transcode_client(client_id: str, sid: str) -> None:
    """Com _transcode_lock tomado, solte só a participação deste player."""
    if not client_id:
        return
    for old_id, old in list(_transcode_sessions.items()):
        if old_id == sid or client_id not in old.get("clients", ()):
            continue
        old["clients"].remove(client_id)
        if not old["clients"]:
            proc = old["proc"]
            if proc.poll() is None:
                proc.terminate()
            del _transcode_sessions[old_id]
            shutil.rmtree(old["dir"], ignore_errors=True)


def _start_transcode_session(
    ffmpeg: str,
    url: str,
    *,
    vod: bool = False,
    hevc: bool = False,
    start_ms: int = 0,
    audio: int = 0,
    client_id: str = "",
    runtime: ControlRoomRuntime | None = None,
) -> str:
    """Retorna o ID de uma sessão de transcode HLS para a URL dada.

    Reusa sessão existente se ativa; senão inicia um novo ffmpeg que segmenta
    o stream em HLS no diretório temporário da sessão.

    ``vod=True`` é o caminho de filmes/episódios no Safari. O ``<video>`` do
    iOS abre 5–10 ``Range`` paralelos por arquivo; nas origens Xtream cada um
    refaz a cadeia de 302 e a rajada levou o Cloudflare da CDN a bloquear o
    IP do host. Aqui o ffmpeg lê a origem por uma conexão sequencial e grava
    uma playlist EVENT completa (sem apagar segmentos), que o Safari toca e
    permite buscar até onde o remux já chegou.

    ``hevc=True`` vem do cliente que decodifica HEVC (iPhone, iPad). Origem
    HEVC é então copiada para HLS em fMP4 com a tag ``hvc1``, o único formato
    de HEVC que o player da Apple aceita; HEVC em MPEG-TS toca só o áudio lá.
    Copiar custa quase nada, enquanto recodificar 1080p para H.264 roda abaixo
    do tempo real no host de publicação.
    """
    runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME
    _gc_transcode_sessions(runtime=runtime)
    # Dois segmentos zero em pontos distintos não pertencem à mesma timeline.
    key_url = f"{start_ms}:{url}" if start_ms else url
    if audio:
        key_url = f"a{audio}:{key_url}"
    plain_key = hashlib.sha256(f"{vod}:{key_url}".encode()).hexdigest()[:16]
    hevc_key = hashlib.sha256(f"{vod}:hevc:{key_url}".encode()).hexdigest()[:16]

    with _transcode_lock:
        for sid, sess in _transcode_sessions.items():
            # Quem decodifica HEVC usa a cópia; a sessão comum só serve a ele
            # quando a origem não é HEVC (senão seria a recodificação lenta).
            reusable = sess.get("url_key") == plain_key and not (
                not start_ms and hevc and sess.get("source_video") in _HEVC_CODECS
            )
            if reusable or (hevc and sess.get("url_key") == hevc_key):
                proc = sess.get("proc")
                # Reusa apenas se o ffmpeg ainda está rodando.
                if proc is not None and proc.poll() is None:
                    sess["last_access"] = runtime.now()
                    sess.setdefault("clients", set()).add(client_id)
                    _switch_transcode_client(client_id, sid)
                    return sid
                # VOD terminado continua servível até o TTL.
                if vod and proc is not None and proc.returncode == 0:
                    sess["last_access"] = runtime.now()
                    sess.setdefault("clients", set()).add(client_id)
                    _switch_transcode_client(client_id, sid)
                    return sid
                _forget_probe(url, vod)
                if not vod:
                    # append_list relê a playlist existente e marca a descontinuidade;
                    # outra sessão aqui faria MEDIA-SEQUENCE voltar a zero.
                    # Cada reload da playlist chega aqui: origem morta não pode
                    # virar um FFmpeg novo a cada poucos segundos.
                    now = runtime.now()
                    restarted = sess.get("restarted_at", sess.get("started", now))
                    restarts = 0 if now - restarted > 60 else sess.get("restarts", 0)
                    sess["last_access"] = now
                    if restarts < _TRANSCODE_MAX_RESTARTS and now - restarted >= min(
                        30, 2**restarts
                    ):
                        sess["proc"] = _start_transcode_process(
                            sess["cmd"], runtime, sess["errors"]
                        )
                        sess["restarts"] = restarts + 1
                        sess["restarted_at"] = now
                    sess.setdefault("clients", set()).add(client_id)
                    _switch_transcode_client(client_id, sid)
                    return sid
        # Libere a conexão anterior antes do probe. Algumas origens recusam
        # uma segunda conexão enquanto o canal anterior estiver aberto.
        _switch_transcode_client(client_id, "")
        if vod and not client_id:
            # Legado sem ID, um espectador de VOD por vez. Contas Xtream limitam
            # conexões; o filme anterior não pode seguir baixando. Com vários
            # espectadores simultâneos, trocar por limite por cliente.
            for sess in _transcode_sessions.values():
                proc = sess.get("proc")
                if (
                    sess.get("vod")
                    and not any(sess.get("clients", ()))
                    and proc is not None
                    and proc.poll() is None
                ):
                    proc.terminate()

    # Nova sessão
    sid = secrets.token_hex(8)
    sess_dir = TRANSCODE_HLS_DIR / sid
    sess_dir.mkdir(parents=True, exist_ok=True)

    probe_started = time.monotonic()
    video_codec, audio_codec, damaged = _probe_transcode_input(
        ffmpeg, url, vod=vod, runtime=runtime
    )
    probe_ms = round((time.monotonic() - probe_started) * 1000)
    print(f"[transcode] sid={sid} probe_ms={probe_ms}", file=sys.stderr)
    cmd, hevc_copy = _transcode_command(
        ffmpeg,
        url,
        sess_dir,
        (video_codec, audio_codec, damaged),
        vod=vod,
        hevc=hevc,
        start_ms=start_ms,
        audio=audio,
        runtime=runtime,
    )
    errors: collections.deque[str] = collections.deque(maxlen=8)
    try:
        proc = _start_transcode_process(cmd, runtime, errors)
    except OSError:
        _forget_probe(url, vod)
        shutil.rmtree(sess_dir, ignore_errors=True)
        raise
    with _transcode_lock:
        _transcode_sessions[sid] = {
            "url": url,
            "url_key": hevc_key if hevc_copy else plain_key,
            "hevc_key": hevc_key,
            "source_video": video_codec,
            # Só a cópia às cegas é conferida; o salto já recodifica tudo.
            "unknown_codecs": None
            if video_codec or start_ms
            else {"hevc": hevc, "start_ms": start_ms, "audio": audio},
            "proc": proc,
            "cmd": cmd,
            "errors": errors,
            "dir": sess_dir,
            "playlist": sess_dir / "stream.m3u8",
            "clients": {client_id},
            "probe_ms": probe_ms,
            "started": runtime.now(),
            "last_access": runtime.now(),
            "vod": vod,
            "ttl": TRANSCODE_VOD_SESSION_TTL if vod else TRANSCODE_SESSION_TTL,
        }
    return sid


_ffmpeg_has_readrate: dict[str, bool] = {}


def _live_rate_args(ffmpeg: str, runtime: ControlRoomRuntime) -> list[str]:
    """Limita a leitura do ao vivo a 4x, quando o FFmpeg sabe (5.0 ou mais novo).

    ``reconnect_at_eof`` reabre a origem sem pausa. Painel que responde com um
    clipe curto ("canal fora do ar") virava milhares de pedidos: 2.387 em 10 s
    com um clipe de 10 s, contra 5 com o limite. A folga sobre o tempo real
    deixa aproveitar o cache que o painel manda na abertura.
    """
    if ffmpeg not in _ffmpeg_has_readrate:
        try:
            options = runtime.run(
                [ffmpeg, "-hide_banner", "-h", "long"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout
        except (subprocess.TimeoutExpired, OSError):
            return []
        _ffmpeg_has_readrate[ffmpeg] = "-readrate" in options
    return ["-readrate", "4"] if _ffmpeg_has_readrate[ffmpeg] else []


def _transcode_command(
    ffmpeg: str,
    url: str,
    sess_dir: Path,
    probed: _ProbeResult,
    *,
    vod: bool,
    hevc: bool,
    start_ms: int,
    audio: int,
    runtime: ControlRoomRuntime,
) -> tuple[list[str], bool]:
    """Comando do FFmpeg para os codecs dados e se ele copia HEVC para fMP4."""
    video_codec, audio_codec, damaged = probed
    # Com cópia, -ss pode voltar ao quadro-chave anterior ao salto.
    # Decodifique a partir dele e descarte o trecho anterior ao destino.
    hevc_copy = not start_ms and hevc and video_codec in _HEVC_CODECS
    needs_video_transcode = not hevc_copy and (
        video_codec
        not in (
            "h264",
            "avc",
            "",
            None,
        )
        or damaged
        or start_ms > 0
    )
    # O probe só conhece o codec da primeira faixa.
    needs_audio_transcode = (
        start_ms > 0 or audio > 0 or audio_codec not in ("aac", "", None)
    )

    if hevc_copy:
        v_args = ["-c:v", "copy", "-tag:v", "hvc1"]
    elif needs_video_transcode:
        v_args = [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-b:v",
            "2M",
            "-maxrate",
            "2.5M",
            "-bufsize",
            "4M",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-g",
            str(TRANSCODE_HLS_SEG_DURATION * 30),
        ]
    else:
        v_args = ["-c:v", "copy"]
    a_args = (
        ["-c:a", "aac", "-b:a", "128k"] if needs_audio_transcode else ["-c:a", "copy"]
    )
    if hevc_copy and not needs_audio_transcode:
        # AAC de MPEG-TS vem em ADTS; o MP4 exige o cabeçalho fora do pacote.
        a_args += ["-bsf:a", "aac_adtstoasc"]

    playlist = sess_dir / "stream.m3u8"
    if hevc_copy:
        seg_pattern = str(sess_dir / "seg_%05d.m4s")
        container_args = [
            "-hls_segment_type",
            "fmp4",
            "-hls_fmp4_init_filename",
            _TRANSCODE_INIT_NAME,
            "-hls_segment_filename",
            seg_pattern,
        ]
    else:
        seg_pattern = str(sess_dir / "seg_%05d.ts")
        container_args = [
            "-hls_segment_type",
            "mpegts",
            "-hls_segment_filename",
            seg_pattern,
            "-mpegts_flags",
            "+resend_headers",
        ]
    if vod:
        input_args = ["-i", url]
        if start_ms:
            input_args[:0] = ["-ss", f"{start_ms / 1000:.3f}"]
        hls_args = [
            "-hls_time",
            str(TRANSCODE_VOD_SEG_DURATION),
            "-hls_list_size",
            "0",
            "-hls_playlist_type",
            "event",
        ]
    else:
        input_args = [
            "-reconnect",
            "1",
            "-reconnect_delay_max",
            "5",
            # EOF de TS contínuo exige reabertura; em HLS o fim de cada segmento
            # é normal e num arquivo (mp4/mkv) reabriria o conteúdo em loop.
            # `reconnect_streamed` também fica só no TS: com lista HLS sem
            # Content-Length o FFmpeg toma o fim da lista por queda e a pede de
            # novo sem pausa (~2 mil pedidos por segundo à origem).
            *(
                [
                    "-reconnect_streamed",
                    "1",
                    "-reconnect_at_eof",
                    "1",
                    *_live_rate_args(ffmpeg, runtime),
                ]
                if urlparse(url).path.lower().endswith((".ts", ".m2ts", ".mpegts"))
                else []
            ),
            # Input MPEG-TS cru: PTS faltante e frames corrompidos derrubariam o
            # segmentador; tolere e regenere timestamps antes do -i.
            "-fflags",
            "+discardcorrupt+genpts+igndts+ignidx",
            "-err_detect",
            "ignore_err",
            "-i",
            url,
        ]
        hls_args = [
            "-hls_time",
            str(TRANSCODE_HLS_SEG_DURATION),
            "-hls_list_size",
            str(TRANSCODE_HLS_KEEP_SEGS),
            "-hls_flags",
            "delete_segments+append_list+omit_endlist",
        ]
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-user_agent",
        USER_AGENT,
        "-rw_timeout",
        str(TRANSCODE_TIMEOUT * 1_000_000),
        *input_args,
        "-map",
        "0:v:0",
        "-map",
        f"0:a:{audio}?",
        *v_args,
        *a_args,
        "-f",
        "hls",
        *hls_args,
        *container_args,
        str(playlist),
    ], hevc_copy


def _settle_unknown_codecs(
    ffmpeg: str, sess: dict, segment: Path, runtime: ControlRoomRuntime
) -> None:
    """Confere, no primeiro segmento, a cópia feita sem saber o codec da origem.

    Origem lenta estoura o prazo da sondagem e o codec fica desconhecido. Copiar
    é a aposta certa quase sempre, porque recodificar 1080p não cabe no host de
    publicação, mas a cópia de MPEG-2 ou HEVC toca sem imagem e a de AC-3, sem
    som. O segmento já está em disco e responde sem outra conexão à origem.
    """
    url, vod = sess["url"], sess["vod"]
    with _transcode_start_locks[hash(url) % len(_transcode_start_locks)]:
        if not sess.get("unknown_codecs"):
            return
        video, audio = _probe_codecs(ffmpeg, str(segment), runtime=runtime)
        if video not in ("", "h264") or audio not in ("", "aac"):
            print("[transcode] cópia desfeita: codec sem suporte", file=sys.stderr)
            proc = sess["proc"]
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
            # Outro canal aberto neste player encerra a sessão e apaga a pasta.
            with suppress(FileNotFoundError):
                for old in sess["dir"].iterdir():
                    old.unlink(missing_ok=True)
            probed: _ProbeResult = (video, audio, False)
            cmd, hevc_copy = _transcode_command(
                ffmpeg,
                url,
                sess["dir"],
                probed,
                vod=vod,
                runtime=runtime,
                **sess["unknown_codecs"],
            )
            with _probe_lock:
                _transcode_probe_cache[(url, vod)] = (runtime.now(), probed)
            with _transcode_lock:
                if sess not in _transcode_sessions.values():
                    return
                sess["cmd"] = cmd
                sess["url_key"] = sess["hevc_key"] if hevc_copy else sess["url_key"]
                sess["proc"] = _start_transcode_process(cmd, runtime, sess["errors"])
        sess["source_video"] = video
        sess["unknown_codecs"] = None


def _vod_media_info(url: str, runtime: ControlRoomRuntime) -> dict[str, object]:
    """Duração e faixas de áudio do arquivo, para a timeline e o menu do player.

    O manifesto EVENT anuncia só a parte já convertida do filme, e a conversão
    leva uma faixa de áudio só; o player precisa saber das outras para pedi-las.
    """
    info: dict[str, object] = {"duration": None, "audio": []}
    ffprobe = runtime.find_binary("ffprobe")
    if not ffprobe:
        return info
    try:
        result = runtime.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type:stream_tags=language,title",
                "-of",
                "json",
                "-user_agent",
                USER_AGENT,
                url,
            ],
            capture_output=True,
            text=True,
            timeout=PROBE_CODEC_TIMEOUT,
        )
        probed = json.loads(result.stdout)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return info
    with suppress(KeyError, ValueError):
        seconds = float(probed["format"]["duration"])
        if 0 < seconds <= 86400:
            info["duration"] = seconds
    tracks = [
        stream.get("tags", {})
        for stream in probed.get("streams", [])
        if stream.get("codec_type") == "audio"
    ]
    info["audio"] = [
        {"lang": tags.get("language", "")[:16], "name": tags.get("title", "")[:80]}
        for tags in tracks[:MAX_AUDIO_TRACKS]
    ]
    return info


def _queue_vod_recheck(url: str) -> None:
    """Uma falha de transcode pede teste individual, sem exportar a URL."""
    try:
        directory = DATA_DIR / "vod-recheck"
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / f"{datetime.now(timezone.utc):%Y%m%d}.txt").open(
            "a", encoding="ascii"
        ) as out:
            out.write(hashlib.sha256(url.encode()).hexdigest() + "\n")
    except OSError:
        # A telemetria nunca deve impedir o fallback do player.
        pass


def transcode_proxy_response(
    handler: BaseHTTPRequestHandler,
    relay: HlsRelay,
    url: str,
    *,
    vod: bool = False,
    hevc: bool = False,
    start_ms: int = 0,
    audio: int = 0,
    metadata: bool = False,
    client_id: str = "",
    runtime: ControlRoomRuntime | None = None,
) -> None:
    """Fallback final do player web (Safari/iPad): devolve um manifest HLS
    (.m3u8) cujos segments são gerados sob demanda por ffmpeg.

    O Safari iOS só reproduz live de forma confiável via HLS nativo; fMP4
    contínuo via <video src> retorna NotSupportedError. Este endpoint inicia
    (ou reusa) uma sessão de transcode que segmenta o stream em .ts H.264+AAC
    e devolve o manifest apontando para /stream-seg?id=...&i=N.
    """
    runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME
    url = url.strip()
    if not url or not relay.is_allowed(url):
        json_response(
            handler,
            {
                "ok": False,
                "error": "url fora do catalogo local",
                "errorCode": "not_in_catalog",
            },
            status=HTTPStatus.FORBIDDEN,
        )
        return
    if (
        not 0 <= start_ms <= 86400000
        or not 0 <= audio < MAX_AUDIO_TRACKS
        or (not vod and (metadata or start_ms or audio))
    ):
        json_response(
            handler,
            {"ok": False, "error": "posição ou faixa VOD inválida"},
            status=HTTPStatus.BAD_REQUEST,
        )
        return
    if client_id and not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", client_id):
        json_response(handler, {"ok": False, "error": "clientId inválido"}, 400)
        return
    if metadata:
        json_response(handler, _vod_media_info(url, runtime))
        return
    ffmpeg = runtime.find_binary("ffmpeg")
    if not ffmpeg:
        json_response(
            handler,
            {"ok": False, "error": "ffmpeg nao encontrado"},
            status=HTTPStatus.NOT_IMPLEMENTED,
        )
        return

    try:
        sid = _get_or_start_transcode_session(
            ffmpeg,
            url,
            vod=vod,
            hevc=hevc,
            start_ms=start_ms,
            audio=audio,
            runtime=runtime,
            client_id=client_id,
        )
    except OSError:
        json_response(
            handler,
            {
                "ok": False,
                "error": "falha ao iniciar ffmpeg",
                "errorCode": "ffmpeg_start",
            },
            502,
        )
        return
    with _transcode_lock:
        sess = _transcode_sessions.get(sid)
        if sess:
            sess["last_access"] = runtime.now()
            playlist_path = sess["playlist"]
        else:
            playlist_path = None
    if not playlist_path:
        json_response(
            handler,
            {"ok": False, "error": "sessão encerrada", "errorCode": "session_closed"},
            status=HTTPStatus.BAD_GATEWAY,
        )
        return

    # Reserve margem no prazo de 25 s do player após os probes (5 + 7 s).
    deadline = runtime.now() + (20 if vod else 11)
    while runtime.now() < deadline:
        with _transcode_lock:
            s = _transcode_sessions.get(sid)
            proc = s.get("proc") if s else None
            exhausted = bool(s and s.get("restarts", 0) >= _TRANSCODE_MAX_RESTARTS)
        if not s or proc is None:
            json_response(
                handler,
                {
                    "ok": False,
                    "error": "sessão encerrada",
                    "errorCode": "session_closed",
                },
                502,
            )
            return
        dead = proc.poll() is not None and not (vod and proc.returncode == 0)
        if dead:
            _forget_probe(url, vod)
        # Durante o backoff ainda há segmentos úteis. Com os reinícios
        # esgotados, servir a lista congelada prenderia o player para sempre.
        if not (dead and (vod or exhausted)):
            try:
                raw = playlist_path.read_text()
                segment = re.search(r"^seg_\d+\.(ts|m4s)\s*$", raw, re.MULTILINE)
                if (
                    segment
                    and "#EXTINF" in raw
                    and (playlist_path.parent / segment[0].strip()).stat().st_size
                    and (
                        segment[1] == "ts"
                        or (playlist_path.parent / _TRANSCODE_INIT_NAME).stat().st_size
                    )
                ):
                    if s.get("unknown_codecs"):
                        first = playlist_path.parent / segment[0].strip()
                        _settle_unknown_codecs(ffmpeg, s, first, runtime)
                        continue
                    with _transcode_lock:
                        if "first_segment_ms" not in s:
                            now = runtime.now()
                            elapsed = round((now - s.get("started", now)) * 1000)
                            s["first_segment_ms"] = elapsed
                            print(
                                f"[transcode] sid={sid} first_segment_ms={elapsed}",
                                file=sys.stderr,
                            )
                    break
            except FileNotFoundError:
                pass
        if dead:
            if vod:
                _queue_vod_recheck(url)
            json_response(
                handler,
                {"ok": False, "error": "ffmpeg encerrou", "errorCode": "ffmpeg_exit"},
                502,
            )
            return
        runtime.sleep(0.05)
    else:
        _forget_probe(url, vod)
        if vod:
            _queue_vod_recheck(url)
        with _transcode_lock:
            current = _transcode_sessions.get(sid)
            alive = bool(current and current["proc"].poll() is None)
        if not alive:
            json_response(
                handler,
                {
                    "ok": False,
                    "error": "sessão encerrada",
                    "errorCode": "session_closed",
                },
                502,
            )
            return
        json_response(
            handler,
            {
                "ok": False,
                "error": "timeout aguardando transcode",
                "errorCode": "segment_timeout",
                "sessionId": sid,
            },
            504,
        )
        return

    # Reescreva exatamente o manifesto cuja primeira parte foi conferida.
    lines = raw.splitlines()
    out = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            # nome do segmento: seg_00001.ts → /stream-seg?id=sid&i=00001
            m = re.match(r"seg_(\d+)\.(?:ts|m4s)", stripped)
            if m:
                out.append(f"/stream-seg?id={sid}&i={m.group(1)}")
            else:
                out.append(stripped)
        elif stripped.startswith("#EXT-X-MAP:"):
            # fMP4 (cópia de HEVC): o cabeçalho de inicialização sai pela mesma rota.
            out.append(f'#EXT-X-MAP:URI="/stream-seg?id={sid}&i=init"')
        else:
            out.append(line)
        if vod and stripped.startswith("#EXT-X-PLAYLIST-TYPE"):
            # Sem ENDLIST o player começa perto da borda, como no ao vivo; o
            # filme tem de abrir no início mesmo com o remux adiantado.
            out.append("#EXT-X-START:TIME-OFFSET=0")
    manifest = "\n".join(out) + "\n"
    data = manifest.encode()

    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", "application/vnd.apple.mpegurl")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    _send_cors_headers(handler)
    handler.end_headers()
    try:
        handler.wfile.write(data)
    except (BrokenPipeError, ConnectionResetError):
        return


def transcode_segment_response(
    handler: BaseHTTPRequestHandler,
    sid: str,
    seg_index: str,
    *,
    runtime: ControlRoomRuntime | None = None,
) -> None:
    """Serve um segmento (.ts ou fMP4) de uma sessão de transcode HLS."""
    runtime = runtime or DEFAULT_CONTROL_ROOM_RUNTIME
    if not re.fullmatch(r"init|[0-9]+", seg_index):
        handler.send_error(HTTPStatus.NOT_FOUND, "segmento invalido")
        return
    with _transcode_lock:
        sess = _transcode_sessions.get(sid)
        if sess:
            sess["last_access"] = runtime.now()
            sess_dir = sess["dir"]
        else:
            sess_dir = None
    if not sess_dir:
        handler.send_error(HTTPStatus.NOT_FOUND, "sessao expirada")
        return
    content_type = "video/mp2t"
    seg_path = sess_dir / f"seg_{seg_index}.ts"
    if seg_index == "init":
        seg_path = sess_dir / _TRANSCODE_INIT_NAME
        content_type = "video/mp4"
    elif (sess_dir / _TRANSCODE_INIT_NAME).exists():
        seg_path = sess_dir / f"seg_{seg_index}.m4s"
        content_type = "video/mp4"
    # Segmento pode ainda estar sendo escrito; espera brevemente se necessário.
    for _ in range(20):
        if seg_path.exists() and seg_path.stat().st_size > 0:
            break
        runtime.sleep(0.2)
    else:
        handler.send_error(HTTPStatus.NOT_FOUND, "segmento indisponivel")
        return
    data = seg_path.read_bytes()
    _write_binary_response(
        handler, data, content_type=content_type, cache_control="no-store"
    )


def _playlist_status_data() -> dict:
    functional = CURRENT_DIR / "functional.m3u"
    normalized = CURRENT_DIR / "normalized.m3u"
    mtime = 0.0
    age = -1
    if functional.exists():
        mtime = functional.stat().st_mtime
        age = int(time.time() - mtime)
    return {
        "functional_exists": functional.exists(),
        "normalized_exists": normalized.exists(),
        "mtime": mtime,
        "age_seconds": age,
    }


_PLAYLIST_COUNT_CACHE: dict[Path, tuple[float, int]] = {}


def _playlist_entry_count(path: Path) -> int | None:
    """``#EXTINF`` do arquivo, com cache por mtime (a lista é lida a cada visita)."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    cached = _PLAYLIST_COUNT_CACHE.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    count = 0
    with path.open("rb") as handle:
        for line in handle:
            if line.startswith(b"#EXTINF"):
                count += 1
    _PLAYLIST_COUNT_CACHE[path] = (mtime, count)
    return count


def _playlists_payload(store: ChannelStore | None = None) -> dict:
    """Playlists publicadas (perfis + funcional) agrupadas por seção.

    O link usa a mesma rota protegida do gateway
    (``/p/<PLAYLIST_TOKEN>/playlists/...``). Este endpoint só existe na
    control-room, que no Docker escuta em 127.0.0.1: o token nunca sai pelo
    gateway. Sem token ou sem URL pública configurados, o link fica ``None``.

    É a única resposta que carrega um segredo, de propósito: "Copiar link"
    existe para colar em player externo, que não alcança o caminho local. O
    token vem só do ambiente, que é o que o gateway usa; o valor trocado pela
    interface ainda não vale lá, e um link com ele daria 404.
    """
    base = os.environ.get("STREAMWORKS_PUBLIC_BASE_URL", "").strip().rstrip("/")
    token = os.environ.get("PLAYLIST_TOKEN", "").strip()

    def link(relative: str) -> str | None:
        if not base or not token:
            return None
        return f"{base}/p/{quote(token, safe='')}/playlists/{relative}"

    items: list[dict] = [
        {
            "slug": "functional",
            "title": "Tudo · Todos os canais validados",
            "description": "A playlist completa publicada pelo último run.",
            "section": "Geral",
            "entries": _playlist_entry_count(CURRENT_DIR / "functional.m3u"),
            "url": link("functional.m3u"),
        }
    ]
    try:
        profiles = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        profiles = []
    for profile in profiles if isinstance(profiles, list) else []:
        if not isinstance(profile, dict) or not profile.get("slug"):
            continue
        slug = str(profile["slug"])
        items.append(
            {
                "slug": slug,
                "title": str(profile.get("title") or slug),
                "description": str(profile.get("description") or ""),
                "section": str(profile.get("section") or "Outras"),
                "entries": _playlist_entry_count(
                    CURRENT_DIR / "profiles" / f"{slug}.m3u"
                ),
                "url": link(f"profiles/{quote(slug, safe='')}.m3u"),
            }
        )
    index = _active_channel_index()
    if index is not None:
        live = _live_view(index, *_live_selection("functional")).ongoing(time.time())
        # Contar canais distintos depois da filtragem. O M3U também inclui
        # filmes e várias fontes da mesma emissora.
        working = live.query(channel_index.Filters(), limit=len(live.cards)).cards
        by_url = {v["url"]: card.key for card, variants in working for v in variants}
        for item in items:
            if item["entries"] is None:
                continue
            slug = item["slug"]
            if slug == "functional":
                item["live_entries"] = len(working)
            else:
                urls = _playlist_urls(
                    _playlist_stamp(CURRENT_DIR / "profiles" / f"{slug}.m3u")
                )
                item["live_entries"] = len(
                    {by_url[url] for url in urls if url in by_url}
                )
        us = _live_view(index, *_live_selection("us-sports")).ongoing(time.time())
        items.append(
            {
                "slug": "us-sports",
                "title": "Estados Unidos · Esportes",
                "description": "Edições dos EUA e canais das ligas NFL, NBA, MLB e NHL. Os jogos dependem da programação.",
                "section": "Países",
                "entries": us.query(channel_index.Filters(), limit=0).total,
                "url": None,
            }
        )
    elif isinstance(store, ChannelStore):
        for item in items:
            if item["entries"] is not None:
                item["live_entries"] = store.get_channel_groups(
                    playlists=item["slug"], limit=1
                )["total"]
    return {"ok": True, "playlists": items, "links": bool(base and token)}


def _validation_presets_payload() -> dict:
    presets = preset_catalog(
        VALIDATION_PRESETS,
        _VALIDATION_PRESET_LABELS,
        DATA_DIR / "performance_history.json",
    )
    return {"presets": presets, "default": "fast"}


def _streamworks_command(*args: str) -> list[str]:
    """Build a stable command for an operation started by the HTTP API.

    The old ``iptv`` wrapper was removed when every surface was consolidated
    under ``streamworks``. Calling the operational Python entry point with the
    interpreter that already runs this server is rename-proof and also works in
    the packaged Electron workspace, which intentionally has no pyproject or
    npm manifest for :mod:`streamworks_hub` to use as checkout markers.
    """
    entrypoint = ROOT / "src" / "iptv_ops.py"
    if not entrypoint.is_file():
        raise FileNotFoundError(f"StreamWorks entry point não encontrado: {entrypoint}")
    return [sys.executable, "-u", str(entrypoint), *args]


def _tor_proxy_environment() -> tuple[dict[str, str], str | None]:
    """Load the SOCKS proxy edited in Settings for the dedicated Tor preset."""
    proxy: Mapping[str, object] = {}
    settings_path = CONFIG_DIR / "gui_settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        configured = settings.get("proxy", {})
        if isinstance(configured, Mapping):
            proxy = configured
    except (OSError, json.JSONDecodeError):
        pass

    candidates = [
        str(proxy.get("all_proxy", "") or "").strip(),
        str(proxy.get("https_proxy", "") or "").strip(),
        str(proxy.get("http_proxy", "") or "").strip(),
        os.environ.get("ALL_PROXY", "").strip(),
        os.environ.get("all_proxy", "").strip(),
    ]
    proxy_url = next(
        (
            value
            for value in candidates
            if value.lower().startswith(
                ("socks5://", "socks5h://", "socks4://", "socks4a://")
            )
        ),
        "",
    )
    if not proxy_url:
        return {}, "Preset Tor requer um proxy SOCKS em Configurações → proxy.all_proxy"
    proxy_url = re.sub(r"^socks5://", "socks5h://", proxy_url, flags=re.I)
    proxy_url = re.sub(r"^socks4://", "socks4a://", proxy_url, flags=re.I)
    no_proxy = str(proxy.get("no_proxy", "") or "127.0.0.1,::1,localhost")
    return {
        "ALL_PROXY": proxy_url,
        "all_proxy": proxy_url,
        "HTTP_PROXY": proxy_url,
        "http_proxy": proxy_url,
        "HTTPS_PROXY": proxy_url,
        "https_proxy": proxy_url,
        "NO_PROXY": no_proxy,
        "no_proxy": no_proxy,
        "IPTV_ACTIVE_PROBE": "0",
    }, None


def _append_job_log(line: str, *, limit: int = 500) -> None:
    with _update_lock:
        _update_state["log"].append(line)
        if len(_update_state["log"]) > limit:
            _update_state["log"] = _update_state["log"][-limit:]


def _start_validate(preset: str = "fast") -> tuple[bool, str, str | None]:
    try:
        command = _streamworks_command("validate", "--preset", preset)
    except OSError as exc:
        return False, str(exc), None
    env_overrides: dict[str, str] | None = None
    if preset == "tor":
        env_overrides, error = _tor_proxy_environment()
        if error:
            return False, error, None
    return _start_pipeline_cmd(
        command,
        f"validate-{preset}",
        state_label=preset,
        kind="validate",
        env_overrides=env_overrides,
    )


def _start_pipeline_cmd(
    cmd: list[str],
    label: str,
    *,
    state_label: str | None = None,
    kind: str = "pipeline",
    env_overrides: Mapping[str, str] | None = None,
) -> tuple[bool, str, str | None]:
    """Launch an arbitrary `streamworks` sub-command in a background thread.

    Reuses _update_state/_update_lock so only one pipeline job runs at a time.
    ``cmd`` is always an argv list and is never executed through a shell.
    """
    global _update_proc
    # O publish seguinte desfaria o resultado, e a máquina que só publica não
    # tem memória para o pipeline: o daily já morreu por OOM nela.
    if publish_only_host():
        return False, PUBLISH_ONLY_JOB_HINT, None
    with _update_lock:
        if _server_shutting_down.is_set():
            return False, "Servidor está encerrando", None
        if _update_state["running"]:
            return False, "Outra operação já está em andamento", None
        job_id = secrets.token_hex(8)
        _update_state.update(
            {
                "running": True,
                "started": time.time(),
                "preset": state_label or label,
                "kind": kind,
                "command": label,
                "job_id": job_id,
                "cancelled": False,
                "log": [],
                "exitcode": None,
            }
        )

    env = os.environ.copy()
    env.update(runtime_settings.job_environment(CONFIG_DIR))
    env.update(
        {
            "PYTHONUNBUFFERED": "1",
            "STREAMWORKS_ROOT": str(ROOT),
        }
    )
    if env_overrides:
        env.update(env_overrides)
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=str(ROOT),
            env=env,
            start_new_session=os.name == "posix",
        )
    except Exception as exc:
        message = f"Não foi possível iniciar {label}: {exc}"
        with _update_lock:
            _update_state["log"].append(f"[error] {message}")
            _update_state["running"] = False
            _update_state["exitcode"] = -1
            _update_proc = None
        return False, message, None

    with _update_lock:
        _update_proc = proc

    def _run() -> None:
        global _update_proc
        try:
            for line in proc.stdout or []:
                stripped = line.rstrip()
                if stripped:
                    _append_job_log(stripped)
            proc.wait()
            with _update_lock:
                _update_state["exitcode"] = proc.returncode
                _update_state["running"] = False
                _update_proc = None
        except Exception as exc:
            with _update_lock:
                _update_state["log"].append(f"[error] {label}: {exc}")
                _update_state["running"] = False
                _update_proc = None
                _update_state["exitcode"] = -1

    threading.Thread(target=_run, daemon=True, name=f"streamworks-{label}").start()
    return True, f"{label} iniciado", job_id


def _signal_job_group(proc: subprocess.Popen, signum: int) -> None:
    """Signal only the process group created for ``proc`` by this server."""
    if proc.poll() is not None:
        return
    if os.name != "posix":
        proc.send_signal(signum)
        return

    process_group = os.getpgid(proc.pid)
    if process_group != proc.pid:
        raise RuntimeError(
            f"grupo inesperado para job pid={proc.pid}: pgid={process_group}"
        )
    os.killpg(process_group, signum)


def _cancel_current_job(expected_job_id: str) -> tuple[bool, str, HTTPStatus]:
    """Cancel only the job the caller is currently displaying.

    Comparing the identifier and signalling the process while holding the same
    lock prevents a stale renderer from cancelling a newer job between its
    last status poll and this request.
    """
    global _update_proc
    with _update_lock:
        if not expected_job_id:
            return False, "job_id obrigatório", HTTPStatus.BAD_REQUEST
        proc = _update_proc
        if not _update_state.get("running") or proc is None:
            return False, "Nenhuma operação em andamento", HTTPStatus.CONFLICT
        if _update_state.get("job_id") != expected_job_id:
            return (
                False,
                "A operação ativa mudou; atualize o status antes de cancelar",
                HTTPStatus.CONFLICT,
            )
        if proc.poll() is not None:
            return False, "A operação já foi finalizada", HTTPStatus.CONFLICT

        try:
            # Prefer SIGINT so the CLI can shutdown cleanly. Jobs get their own
            # process group, therefore helpers spawned by a pipeline stage are
            # also interrupted instead of being orphaned in the background.
            _update_state["cancelled"] = True
            _signal_job_group(proc, signal.SIGINT)
            _update_state["log"].append("[info] cancel solicitado (SIGINT)")
            return True, "cancel solicitado", HTTPStatus.OK
        except Exception as exc:
            _update_state["cancelled"] = False
            _update_state["log"].append(f"[warn] cancel falhou: {exc}")
            return False, "cancel falhou", HTTPStatus.INTERNAL_SERVER_ERROR


def _terminate_current_job() -> None:
    """Stop the active job during server shutdown, escalating if necessary."""
    with _update_lock:
        proc = _update_proc
        if proc is None or proc.poll() is not None:
            return
        _update_state["cancelled"] = True
        try:
            _signal_job_group(proc, signal.SIGINT)
            _update_state["log"].append("[info] servidor encerrando; SIGINT enviado")
        except (OSError, RuntimeError, ValueError) as exc:
            _update_state["log"].append(f"[warn] SIGINT no encerramento falhou: {exc}")

    try:
        proc.wait(timeout=5)
        return
    except subprocess.TimeoutExpired:
        pass

    with _update_lock:
        if proc.poll() is not None:
            return
        try:
            _signal_job_group(proc, signal.SIGTERM)
            _update_state["log"].append("[warn] job não encerrou; SIGTERM enviado")
        except (OSError, RuntimeError, ValueError) as exc:
            _update_state["log"].append(f"[warn] SIGTERM no encerramento falhou: {exc}")

    try:
        proc.wait(timeout=3)
        return
    except subprocess.TimeoutExpired:
        pass

    with _update_lock:
        if proc.poll() is not None:
            return
        try:
            if os.name == "posix":
                _signal_job_group(proc, signal.SIGKILL)
            else:
                proc.kill()
            _update_state["log"].append("[error] job forçado a encerrar")
        except (OSError, RuntimeError, ValueError) as exc:
            _update_state["log"].append(f"[error] kill no encerramento falhou: {exc}")

    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass


_ADDON_HUB_LOCK = threading.Lock()
_ADDON_HUB: tuple[Path, addon_hub.AddonHub] | None = None


_ADDON_LISTS: tuple[Path, addon_lists.ListStore] | None = None
_REMOTE_SERVERS: tuple[Path, remote_servers.RemoteServers] | None = None


def _addon_hub() -> addon_hub.AddonHub:
    """Agregador de addons do ``DATA_DIR`` atual (um por processo)."""
    global _ADDON_HUB, _ADDON_LISTS, _REMOTE_SERVERS
    with _ADDON_HUB_LOCK:
        if _ADDON_HUB is None or _ADDON_HUB[0] != DATA_DIR:
            # As listas do usuário são addons internos: a mesma busca atende
            # ``internal://lista/…`` do banco e o resto pela rede.
            lists = _new_list_store()
            servers = _new_remote_servers(lists)
            fetch = servers.wrap(lists.wrap(addon_fetch.fetch))
            registry = AddonRegistry(DATA_DIR, fetch=fetch)
            lists.on_reload = registry.clear_cache
            lists.enabled = lambda: [addon.key for addon in registry.active()]
            _ADDON_LISTS = (DATA_DIR, lists)
            _REMOTE_SERVERS = (DATA_DIR, servers)
            _ADDON_HUB = (
                DATA_DIR,
                addon_hub.AddonHub(
                    registry,
                    fetch=fetch,
                    # ADD-08: só existe com STREAMWORKS_TORRENT_URL definida.
                    torrent=addon_torrent.TorrentEngine.from_env(),
                    # ADD-07: a chave é lida a cada uso; trocar vale na hora.
                    debrid=addon_debrid.DebridDesk(
                        lambda key: secret_store.get(CONFIG_DIR, key)
                    ),
                    # ADD-21: idem para o endereço do motor AceStream.
                    acestream=addon_acestream.AceEngine(
                        lambda: secret_store.get(CONFIG_DIR, addon_acestream.SECRET)
                    ),
                ),
            )
        return _ADDON_HUB[1]


def _library_groups(store: ChannelStore, keys: list[str]) -> Mapping[str, Any]:
    """Cards de agora por chave, como em ``/api/channel-groups/lookup``."""
    index = _active_channel_index()
    if index is None:
        return store.lookup_groups(keys)
    groups: Mapping[str, Any] = _index_lookup(index, keys)["groups"]
    return groups


_RELEASED: tuple[object, ...] = ()


def _release_favorites(store: ChannelStore, vod_store: VodCatalog) -> None:
    """ADD-11: favorito importado entra na lista quando o canal reaparece.

    Confere uma vez por catálogo, ou a cada 10 min quando ele não tem run.
    """
    global _RELEASED
    try:
        waiting = hub_preferences.parked_path(DATA_DIR).stat().st_mtime_ns
    except OSError:
        return
    stamp = (
        DATA_DIR,
        waiting,
        store.published_run_id(),
        vod_store.run_id(),
        int(time.time() // 600),
    )
    if stamp == _RELEASED:
        return
    _RELEASED = stamp
    try:
        library_transfer.release(
            DATA_DIR, partial(_library_groups, store), vod_store.item
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        # A leitura das preferências não pode falhar por causa da espera.
        print(f"[warn] favoritos em espera: {type(exc).__name__}", file=sys.stderr)


_TRACKING_LOCK = threading.Lock()
_TRACKING: tuple[Path, tracking.Tracker] | None = None


def _tracker() -> tracking.Tracker:
    """Trakt e SIMKL do ``DATA_DIR`` atual (ADD-11)."""
    global _TRACKING
    with _TRACKING_LOCK:
        if _TRACKING is None or _TRACKING[0] != DATA_DIR:
            _TRACKING = (
                DATA_DIR,
                tracking.Tracker(
                    DATA_DIR, lambda key: secret_store.get(CONFIG_DIR, key).strip()
                ),
            )
        return _TRACKING[1]


#: Códigos abertos para instalar addon na TV: só na memória, de propósito.
_ADDON_PAIRING = addon_pairing.PairingDesk()


def _new_list_store() -> addon_lists.ListStore:
    """Listas do usuário com as fichas do TMDB ligadas (ADD-17)."""
    lists = addon_lists.ListStore(DATA_DIR)
    lists.artwork = addon_list_artwork.ListArtwork.from_env(
        DATA_DIR, VOD_METADATA_CACHE, lambda key: secret_store.get(CONFIG_DIR, key)
    )
    return lists


def _addon_lists() -> addon_lists.ListStore:
    """Listas do usuário do ``DATA_DIR`` atual, as mesmas do agregador."""
    global _ADDON_LISTS
    _addon_hub()
    with _ADDON_HUB_LOCK:
        if _ADDON_LISTS is None or _ADDON_LISTS[0] != DATA_DIR:
            _ADDON_LISTS = (DATA_DIR, _new_list_store())
        return _ADDON_LISTS[1]


def _new_remote_servers(lists: addon_lists.ListStore) -> remote_servers.RemoteServers:
    """Servidores remotos (ADD-10); a pasta WebDAV usa as fichas das listas."""
    servers = remote_servers.RemoteServers(DATA_DIR)
    servers.artwork = lists.artwork
    return servers


def _remote_servers() -> remote_servers.RemoteServers:
    """Servidores remotos do ``DATA_DIR`` atual, os mesmos do agregador."""
    global _REMOTE_SERVERS
    lists = _addon_lists()
    with _ADDON_HUB_LOCK:
        if _REMOTE_SERVERS is None or _REMOTE_SERVERS[0] != DATA_DIR:
            _REMOTE_SERVERS = (DATA_DIR, _new_remote_servers(lists))
        return _REMOTE_SERVERS[1]


def _vod_catalog(*, background: bool = False) -> VodCatalog:
    return VodCatalog(
        ROOT / "playlists" / "vod-current.json",
        CURRENT_DIR / "vod.db",
        VOD_METADATA_CACHE,
        background=background,
    )


def _addon_export_authorized(handler: BaseHTTPRequestHandler, token: str) -> bool:
    """O token do caminho libera o addon exportado? (sem responder erro)

    Mesma regra das leituras do VOD: na LAN, sem gateway, o Hub lê sem
    credencial e o segmento do token é só um marcador. Pelo gateway vale o
    token de um aparelho ativo com o escopo ``catalog``, porque as respostas
    trazem as mesmas URLs de stream de ``/api/vod/*``.
    """
    via_gateway = getattr(handler, "headers", {}).get(GATEWAY_HEADER, "") == "1"
    if not via_gateway or CATALOG_AUTH_MODE == "local-open":
        return True
    if CATALOG_AUTH_MODE != "required":
        return False
    try:
        return device_tokens.verify(DATA_DIR, token, "catalog") is not None
    except OSError:
        return False


def _serve_addon_export(
    handler: BaseHTTPRequestHandler,
    path: str,
    vod_store: VodCatalog,
    store: ChannelStore,
) -> None:
    """``/addon/<token>/…``: o catálogo publicado no protocolo de addons."""
    split = addon_export.split_path(path)
    status: int
    body: dict[str, object]
    if split is None:
        status, body = HTTPStatus.NOT_FOUND, {"err": "recurso desconhecido"}
    elif not _addon_export_authorized(handler, split[0]):
        status, body = HTTPStatus.UNAUTHORIZED, {"err": "token inválido"}
    else:
        status, body = addon_export.handle(
            addon_export.CatalogExport(
                vod_store, store, metadata_db=vod_store.metadata_db
            ),
            split[1],
        )
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    compressed = len(raw) >= _GZIP_MIN_BYTES and _accepts_gzip(handler)
    if compressed:
        raw = gzip.compress(raw, compresslevel=5)
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    if compressed:
        handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Vary", "Accept-Encoding")
    # O catálogo muda a cada run; cinco minutos poupam o cliente sem prender
    # uma geração antiga. ``private`` porque a URL carrega o token.
    handler.send_header(
        "Cache-Control",
        "private, max-age=300" if status == HTTPStatus.OK else "no-store",
    )
    # Clientes do protocolo rodam em navegador de outra origem; a credencial
    # é o caminho, não cookie, então ``*`` não abre nada além do que o token
    # já abre. O cookie de controle não é gravado aqui.
    handler.send_header("Access-Control-Allow-Origin", "*")
    try:
        handler.end_headers()
        handler.wfile.write(raw)
    except (BrokenPipeError, ConnectionResetError):
        return


def torrent_response(
    handler: BaseHTTPRequestHandler,
    engine: addon_torrent.TorrentEngine | None,
    path: str,
) -> None:
    """``GET /api/addons/torrent/<bilhete>``: o arquivo do torrent, com ``Range``.

    O corpo vem do motor (ADD-08) e passa por aqui: o aparelho não fala com o
    motor nem com o enxame.
    """
    headers = getattr(handler, "headers", {})
    ticket, _, name = path[len(addon_torrent.ROUTE) :].partition("/")
    if engine is None:
        json_response(
            handler,
            {"ok": False, "error": "motor de torrent desligado"},
            status=HTTPStatus.SERVICE_UNAVAILABLE,
        )
        return
    # Um torrent por aparelho: atrás do gateway o endereço é o do cabeçalho.
    device = headers.get("X-Forwarded-For", "").split(",")[0].strip() or str(
        handler.client_address[0]
    )
    try:
        stream = engine.open(
            ticket,
            range_header=headers.get("Range", ""),
            device=device,
            # O nome que o addon deu ao arquivo decide qual arquivo do torrent
            # toca: o índice do protocolo não é o do motor.
            filename=unquote(name),
        )
    except addon_torrent.TorrentError as exc:
        json_response(handler, {"ok": False, "error": str(exc)}, status=exc.status)
        return
    with stream:
        handler.send_response(stream.status)
        for name, value in stream.headers.items():
            handler.send_header(name, value)
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        stream.copy_to(handler.wfile)


def acestream_response(
    handler: BaseHTTPRequestHandler, engine: addon_acestream.AceEngine, path: str
) -> None:
    """``GET /api/addons/acestream/<bilhete>/<arquivo>``: lista ou segmento."""
    try:
        media = engine.read(path)
    except addon_acestream.EngineError as exc:
        body = addon_acestream.error_body(exc)
        json_response(handler, body, status=exc.status, cache_control="no-store")
        return
    _write_binary_response(
        handler, media.body, content_type=media.content_type, cache_control="no-store"
    )


#: Conexão ociosa entre pedidos fecha depois disto (cada uma prende uma thread).
_KEEPALIVE_IDLE_SECONDS = 15
_STREAMING_PATH_PREFIXES = (
    "/hls-proxy",
    "/stream",
    addon_torrent.ROUTE,
    remote_servers.ROUTE,
)


def make_handler(
    mpv: MpvController,
    relay: HlsRelay,
    store: ChannelStore,
    vod_catalog: VodCatalog | None = None,
):
    vod_store = vod_catalog or _vod_catalog()

    class Handler(BaseHTTPRequestHandler):
        server_version = "IPTVControlRoom/1.0"
        # Keep-alive: com HTTP/1.0 cada logo, chamada de API e asset abria uma
        # conexão TCP nova. Na PWA pela LAN/Tailscale isso somava um handshake
        # por pedido. Respostas sem tamanho conhecido fecham a conexão (abaixo).
        protocol_version = "HTTP/1.1"
        _status: int = 0
        _bytes: int = 0
        _has_length: bool = False
        _body_consumed: bool = False
        _parsed: bool = False

        def send_response(self, code, message=None):  # type: ignore[override]
            # Único ponto por onde todas as respostas passam, inclusive
            # send_error: guarda o status para a trilha de eventos.
            self._status = int(code)
            super().send_response(code, message)

        def send_header(self, keyword, value):  # type: ignore[override]
            # Content-Length é o único lugar em que o tamanho da resposta é
            # conhecido sem embrulhar wfile; é o que alimenta o orçamento de
            # bytes do snapshot publicado.
            if str(keyword).lower() == "content-length":
                self._has_length = True
                try:
                    self._bytes = int(value)
                except (TypeError, ValueError):
                    self._bytes = 0
            super().send_header(keyword, value)

        def end_headers(self) -> None:  # type: ignore[override]
            if self._must_close():
                if not self.close_connection:
                    super().send_header("Connection", "close")
                self.close_connection = True
            super().end_headers()

        def _must_close(self) -> bool:
            """Conexão não pode ser reaproveitada depois desta resposta."""
            if self.request_version != "HTTP/1.1":
                return False
            path = urlparse(getattr(self, "path", "") or "").path
            # Proxies de mídia repassam o Content-Length da origem e podem
            # entregar menos bytes; fechar mantém o fim do corpo inequívoco.
            if path.startswith(_STREAMING_PATH_PREFIXES):
                return True
            # Sem tamanho, o fim do corpo é o fim da conexão (204/304 não têm corpo).
            if not self._has_length and self._status not in (
                HTTPStatus.NO_CONTENT,
                HTTPStatus.NOT_MODIFIED,
            ):
                return True
            # Corpo de POST não lido ficaria no socket e viraria o "próximo pedido".
            pending = int(self.headers.get("Content-Length", "0") or 0)
            return pending > 0 and not self._body_consumed

        def parse_request(self) -> bool:  # type: ignore[override]
            # A espera ociosa entre pedidos tem prazo; o tratamento, não (um
            # proxy de mídia escreve por minutos).
            self.connection.settimeout(None)
            self._parsed = True
            return super().parse_request()

        def handle_one_request(self) -> None:
            """Mede cada request e registra no bucket `api` da trilha.

            Fica aqui, e não em do_GET/do_POST, para cobrir também respostas
            de erro emitidas antes do roteamento (host recusado, 404, 500).
            """
            self._status = 0
            self._bytes = 0
            self._has_length = False
            self._body_consumed = False
            self._parsed = False
            self.connection.settimeout(_KEEPALIVE_IDLE_SECONDS)
            started = time.monotonic()
            try:
                super().handle_one_request()
            finally:
                path = urlparse(getattr(self, "path", "") or "").path
                # Em keep-alive a última volta só lê o EOF do cliente; `path`
                # ainda é o do pedido anterior e não pode virar outro evento.
                if self._parsed and path.startswith("/api/"):
                    status = self._status or 0
                    elapsed_ms = (time.monotonic() - started) * 1000
                    _ROUTE_LATENCY.record(path, elapsed_ms, status)
                    iptv_events.emit(
                        "api",
                        "request",
                        correlation_id=self.headers.get(
                            "X-Streamworks-Correlation-ID", ""
                        )
                        if getattr(self, "headers", None)
                        else "",
                        duration_ms=elapsed_ms,
                        ok=bool(status) and status < 500,
                        path=_redact_path_token(path),
                        method=getattr(self, "command", ""),
                        status=status,
                        bytes=self._bytes,
                        client=_user_agent_label(
                            self.headers.get("User-Agent", "")
                            if getattr(self, "headers", None)
                            else ""
                        ),
                    )

        def log_message(self, format: str, *args) -> None:
            # Silencioso por padrão; IPTV_LOG_REQUESTS=1 ativa o access log
            # (essencial para depurar clientes iOS, que não têm Web Inspector
            # sem um macOS por perto).
            try:
                message = format % args
            except TypeError:
                message = format
            _log_http_event(self, "access", message=message)

        def send_cors_headers(self) -> None:
            _send_cors_headers(self)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                f"Content-Type, {CONTROL_TOKEN_HEADER}, {CATALOG_TOKEN_HEADER}",
            )

        def do_OPTIONS(self) -> None:
            if not _request_host_allowed(self) or not _is_local_origin(
                self.headers.get("Origin", "")
            ):
                _log_http_event(
                    self, "forbidden", method="OPTIONS", reason="host_or_origin"
                )
                self.send_error(HTTPStatus.FORBIDDEN, "forbidden")
                return
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_cors_headers()
            self.end_headers()

        def do_HEAD(self) -> None:
            if urlparse(self.path).path.startswith("/api/catalog-v3/"):
                self.do_GET()
            else:
                self.send_error(HTTPStatus.NOT_IMPLEMENTED)

        def do_GET(self) -> None:
            if not _request_host_allowed(self):
                _log_http_event(self, "forbidden", method="GET", reason="host")
                self.send_error(HTTPStatus.FORBIDDEN, "forbidden")
                return
            parsed = urlparse(self.path)
            if parsed.path.startswith("/addon/"):
                _serve_addon_export(self, parsed.path, vod_store, store)
                return
            if not _authorized_catalog_read(self, parsed.path):
                return
            # A espera intencional de 20 s distorceria o p95 de /api/**.
            if parsed.path == "/internal/pipeline-queue":
                _serve_queue_signal(self, parsed.query)
                return
            if parsed.path == "/api/state":
                payload = {
                    "ok": True,
                    "api_version": CONTROL_API_VERSION,
                    "capabilities": list(CONTROL_API_CAPABILITIES),
                    "mpv": mpv.state(),
                    "mpv_available": shutil_which("mpv") is not None,
                    "dashboard": str(DASHBOARD_FILE),
                    "hls_proxy": True,
                    "web_app": (WEB_APP_DIR / "index.html").is_file(),
                    "backend_mode": BACKEND_MODE,
                    "versions": _versions_payload(),
                }
                json_response(
                    self,
                    payload,
                    etag=_json_etag(payload),
                    cache_control="no-cache",
                )
                return

            if parsed.path == "/api/operations/overview":
                json_response(
                    self,
                    {
                        **operations_overview(
                            ROOT,
                            env={**os.environ, **secret_store.overrides(CONFIG_DIR)},
                        ),
                        "versions": _versions_payload(),
                        "latency": _latency_payload(),
                    },
                    cache_control="no-cache",
                )
                return

            if parsed.path == "/api/run-insights":
                json_response(self, latest_run_insights(), cache_control="no-cache")
                return

            if parsed.path == "/api/run-history":
                query = parse_qs(parsed.query)
                try:
                    limit = int(query.get("limit", ["30"])[0])
                except (TypeError, ValueError):
                    limit = 30
                limit = max(1, min(100, limit))
                # AUD-42: no host alimentado pelo publish, a ativação seria
                # desfeita no ciclo seguinte; o Hub esconde o botão e mostra
                # onde ativar.
                can_activate = not publish_only_host()
                json_response(
                    self,
                    {
                        "ok": True,
                        "runs": full_run_history(limit=limit),
                        "can_activate": can_activate,
                        "activate_hint": (
                            None if can_activate else PUBLISH_ONLY_ACTIVATE_HINT
                        ),
                    },
                    cache_control="no-cache",
                )
                return

            if parsed.path.startswith("/api/vod/") and not vod_store.available():
                # Sem catálogo VOD nesta máquina (Hub desktop), o Cinema vem do
                # servidor da playlist remota. Sem servidor, segue o fluxo
                # local, que responde "indisponível".
                remote_vod = _remote_api_json(parsed.path, parsed.query)
                if remote_vod is not None:
                    json_response(self, remote_vod, cache_control="no-cache")
                    return

            if parsed.path == "/api/vod/summary":
                view = parse_qs(parsed.query).get("view", [""])[0]
                json_response(
                    self,
                    {"ok": True, **vod_store.summary(view=view)},
                    cache_control="no-cache",
                )
                return

            if parsed.path == "/api/vod/sources":
                # Um título salvo guarda a URL do dia em que foi salvo. O
                # cliente troca essa URL pelas fontes atuais antes de tocar.
                item_id = parse_qs(parsed.query).get("id", [""])[0].strip()
                items = vod_store.copies(item_id) if item_id else []
                json_response(
                    self,
                    {"ok": bool(items), "items": items},
                    status=HTTPStatus.OK if items else HTTPStatus.NOT_FOUND,
                    cache_control="no-cache",
                )
                return

            if parsed.path in {"/api/vod/movies", "/api/vod/recordings"}:
                query = parse_qs(parsed.query)
                try:
                    limit = max(1, min(int(query.get("limit", ["60"])[0]), 200))
                    offset = max(0, int(query.get("offset", ["0"])[0]))
                except (TypeError, ValueError):
                    limit, offset = 60, 0
                text = query.get("q", [""])[0].strip()
                country = query.get("country", [""])[0].strip()
                genre = query.get("genre", [""])[0].strip()
                # CAT-09: ``title`` pede A–Z; sem ele, a ordem padrão.
                sort = query.get("sort", [""])[0].strip()
                if parsed.path.endswith("/recordings"):
                    result = vod_store.recordings(
                        query=text,
                        country=country,
                        genre=genre,
                        limit=limit,
                        offset=offset,
                        sort=sort,
                    )
                else:
                    result = vod_store.movies(
                        query=text,
                        country=country,
                        genre=genre,
                        # ADD-23: restringe aos gêneros de uma seção do Cinema.
                        section=query.get("section", [""])[0].strip(),
                        limit=limit,
                        offset=offset,
                        view=query.get("view", [""])[0],
                        sort=sort,
                    )
                json_response(self, {"ok": True, **result})
                return

            if parsed.path == "/api/vod/series":
                query = parse_qs(parsed.query)
                try:
                    limit = max(1, min(int(query.get("limit", ["60"])[0]), 200))
                    offset = max(0, int(query.get("offset", ["0"])[0]))
                except (TypeError, ValueError):
                    limit, offset = 60, 0
                result = vod_store.series(
                    query=query.get("q", [""])[0].strip(),
                    country=query.get("country", [""])[0].strip(),
                    genre=query.get("genre", [""])[0].strip(),
                    section=query.get("section", [""])[0].strip(),
                    limit=limit,
                    offset=offset,
                    view=query.get("view", [""])[0],
                    sort=query.get("sort", [""])[0].strip(),
                )
                json_response(self, {"ok": True, **result})
                return

            if parsed.path.startswith("/api/vod/series/") and parsed.path.endswith(
                "/episodes"
            ):
                parts = parsed.path.strip("/").split("/")
                if len(parts) != 5:
                    json_response(
                        self,
                        {"ok": False, "error": "série inválida"},
                        status=HTTPStatus.NOT_FOUND,
                    )
                    return
                query = parse_qs(parsed.query)
                try:
                    season = int(query["season"][0]) if "season" in query else None
                except (TypeError, ValueError):
                    season = None
                result = vod_store.episodes(
                    unquote(parts[3]),
                    season=season,
                    view=query.get("view", [""])[0],
                )
                missing = result.get("available", True) and result.get("series") is None
                json_response(
                    self,
                    {"ok": not missing, **result},
                    status=HTTPStatus.NOT_FOUND if missing else HTTPStatus.OK,
                )
                return

            if (
                parsed.path == "/api/categories"
                and (index := _request_index(parsed.query)) is not None
            ):
                categories_index = index
                categories_query = _flat_query(parse_qs(parsed.query))
                categories_country = categories_query.get("country", "")
                _index_route(
                    self,
                    index,
                    parsed.path,
                    {"country": categories_country} if categories_country else {},
                    lambda: {
                        "ok": True,
                        "run_id": categories_index.run_id,
                        "categories": _index_categories(
                            categories_index,
                            filtered="playlists" in categories_query,
                            country=categories_country,
                        ),
                        "source": "channel_index",
                    },
                )
                return

            if parsed.path == "/api/categories":
                selection = parse_qs(parsed.query).get("playlists")
                categories = (
                    store.get_categories(selection[0])
                    if selection
                    else store.get_categories()
                )
                json_response(
                    self,
                    {
                        "ok": True,
                        "run_id": store.published_run_id(),
                        "categories": categories,
                    },
                )
                return

            if parsed.path == "/api/channels":
                query = parse_qs(parsed.query)
                cat = query.get("category", [""])[0].strip()
                q = query.get("q", [""])[0].strip()
                try:
                    limit = min(int(query.get("limit", ["50"])[0]), 200)
                    offset = max(int(query.get("offset", ["0"])[0]), 0)
                except (ValueError, IndexError):
                    limit, offset = 50, 0
                result = store.get_channels(
                    category=cat, query=q, limit=limit, offset=offset
                )
                json_response(
                    self, {"ok": True, "run_id": store.published_run_id(), **result}
                )
                return

            if parsed.path == "/api/channel-groups/lookup":
                lookup_query = parse_qs(parsed.query)
                keys = _lookup_keys(lookup_query.get("keys", [""])[0])
                index = _request_index(parsed.query, ended=True)
                if index is not None:
                    # Sem ``memo``: cada pessoa pede as próprias chaves, e
                    # achar os cards custa um dicionário por chave.
                    country = lookup_query.get("country", [""])[0].strip()
                    etag_params = {"keys": ",".join(keys)}
                    if country:
                        # Só com o parâmetro: sem ele o ETag é o de sempre.
                        etag_params["country"] = country
                    etag = _index_etag(index, parsed.path, etag_params)
                    if not not_modified_response(self, etag, _INDEX_CACHE_CONTROL):
                        json_response(
                            self,
                            {
                                "ok": True,
                                "run_id": index.run_id,
                                **_index_lookup(index, keys, country),
                            },
                            etag=etag,
                            cache_control=_INDEX_CACHE_CONTROL,
                        )
                    return
                found = store.lookup_groups(keys)
                json_response(
                    self,
                    {
                        "ok": True,
                        "run_id": store.published_run_id(),
                        "groups": {
                            key: _compact_channel_group(group)
                            for key, group in found.items()
                        },
                    },
                )
                return

            if (
                parsed.path == "/api/channel-groups"
                and (index := _request_index(parsed.query)) is not None
            ):
                groups_index = index
                params = _flat_query(parse_qs(parsed.query))
                _index_route(
                    self,
                    index,
                    parsed.path,
                    params,
                    lambda: {
                        "ok": True,
                        "run_id": groups_index.run_id,
                        **_index_channel_groups(groups_index, params),
                    },
                )
                return

            if (
                parsed.path == "/api/catalog.m3u"
                and (index := _request_index(parsed.query)) is not None
            ):
                body = _index_m3u(index, _flat_query(parse_qs(parsed.query))).encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "audio/x-mpegurl; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path == "/api/channel-groups":
                query = parse_qs(parsed.query)
                cat = query.get("category", [""])[0].strip()
                q = query.get("q", [""])[0].strip()
                brand = query.get("brand", [""])[0].strip()
                sport = query.get("sport", [""])[0].strip()
                country = query.get("country", [""])[0].strip()
                sort_by = query.get("sort", [""])[0].strip()
                try:
                    limit = min(int(query.get("limit", ["40"])[0]), 200)
                    offset = max(int(query.get("offset", ["0"])[0]), 0)
                except (ValueError, IndexError):
                    limit, offset = 40, 0
                result = store.get_channel_groups(
                    **(
                        {"playlists": query["playlists"][0]}
                        if "playlists" in query
                        else {}
                    ),
                    category=cat,
                    query=q,
                    limit=limit,
                    offset=offset,
                    brand=brand,
                    country=country,
                    sort_by=sort_by,
                    sport=sport,
                )
                if query.get("compact", [""])[0] == "1":
                    result = {
                        **result,
                        "groups": [
                            _compact_channel_group(group)
                            for group in result.get("groups") or []
                        ],
                    }
                json_response(
                    self, {"ok": True, "run_id": store.published_run_id(), **result}
                )
                return

            if parsed.path == "/api/catalog-snapshot":
                snapshot = store.published_catalog_snapshot()
                if snapshot is None:
                    json_response(
                        self,
                        {
                            "ok": False,
                            "error": "snapshot publicado não está disponível",
                        },
                        status=HTTPStatus.SERVICE_UNAVAILABLE,
                    )
                else:
                    json_response(self, {"ok": True, **snapshot})
                return

            if parsed.path == "/api/catalog-snapshot-budget":
                # M3-SIZE-BUDGET: o consumidor do gate lê daqui em vez de
                # baixar o snapshot inteiro só para medi-lo.
                json_response(self, {"ok": True, **store.catalog_snapshot_budget()})
                return

            if parsed.path.startswith("/api/catalog-v3/"):
                _serve_catalog_v3(
                    self,
                    parsed.path,
                    parsed.query,
                    getattr(store, "remember_catalog_country", None),
                )
                return

            if parsed.path == "/api/catalog-v2/manifest":
                with _measure_manifest():
                    # ATV-14: `?country=XX` pede o recorte de um país; sem o
                    # parâmetro a resposta é a de sempre, byte a byte.
                    scope_query = parse_qs(parsed.query, keep_blank_values=True)
                    if "country" in scope_query:
                        scope_country = _catalog_scope_country(scope_query["country"])
                        if scope_country is None:
                            json_response(
                                self,
                                {
                                    "ok": False,
                                    "error": "country deve ser um código de duas letras",
                                },
                                status=HTTPStatus.BAD_REQUEST,
                            )
                            return
                        build_scoped = getattr(
                            store, "published_catalog_v2_scoped", None
                        )
                        try:
                            generation = (
                                build_scoped(scope_country)
                                if callable(build_scoped)
                                else None
                            )
                        except CatalogCountryNotAvailable:
                            # País bem formado sem nenhum card: o cliente pede o
                            # catálogo inteiro em vez de receber um recorte vazio.
                            json_response(
                                self,
                                {
                                    "ok": False,
                                    "error": "country_not_available",
                                    "country": scope_country,
                                },
                                status=HTTPStatus.NOT_FOUND,
                            )
                            return
                    else:
                        build = getattr(store, "published_catalog_v2", None)
                        generation = build() if callable(build) else None
                    if generation is None:
                        json_response(
                            self,
                            {"ok": False, "error": "catálogo v2 indisponível"},
                            status=HTTPStatus.SERVICE_UNAVAILABLE,
                        )
                    else:
                        manifest = generation.get("manifest")
                        if not isinstance(manifest, dict):
                            json_response(
                                self,
                                {"ok": False, "error": "manifesto v2 inválido"},
                                status=HTTPStatus.INTERNAL_SERVER_ERROR,
                            )
                        else:
                            with _v2_phase("serialization"):
                                etag = _json_etag(manifest)
                            json_response(
                                self,
                                manifest,
                                etag=etag,
                                cache_control="no-cache",
                            )
                    return

            if parsed.path.startswith("/api/catalog-v2/chunks/"):
                parts = parsed.path.split("/")
                if len(parts) != 6:
                    json_response(
                        self,
                        {"ok": False, "error": "chunk inválido"},
                        status=HTTPStatus.NOT_FOUND,
                    )
                    return
                read_chunk = getattr(store, "catalog_v2_chunk", None)
                raw = (
                    read_chunk(unquote(parts[4]), parts[5])
                    if callable(read_chunk)
                    else None
                )
                if raw is None:
                    json_response(
                        self,
                        {"ok": False, "error": "chunk não encontrado"},
                        status=HTTPStatus.NOT_FOUND,
                    )
                else:
                    digest = hashlib.sha256(raw).hexdigest()
                    json_bytes_response(self, raw, etag=f'"{digest}"')
                return

            if (
                parsed.path == "/api/category-brands"
                and (index := _request_index(parsed.query)) is not None
            ):
                brands_index = index
                params = _flat_query(parse_qs(parsed.query))
                _index_route(
                    self,
                    index,
                    parsed.path,
                    params,
                    lambda: {
                        "ok": True,
                        **_index_category_brands(brands_index, params),
                    },
                )
                return

            if parsed.path == "/api/category-brands":
                query = parse_qs(parsed.query)
                cat = query.get("category", [""])[0].strip()
                json_response(self, {"ok": True, **store.get_category_brands(cat)})
                return

            if parsed.path == "/api/kodi/status":
                json_response(self, {"ok": True, "kodi": kodi_status()})
                return

            if parsed.path == "/hls-proxy":
                query = parse_qs(parsed.query)
                hls_proxy_response(
                    self,
                    relay,
                    query.get("url", [""])[0],
                    live=query.get("live", [""])[0] == "1",
                )
                return

            if parsed.path == "/api/probe":
                query = parse_qs(parsed.query)
                stream_probe_response(self, relay, query.get("url", [""])[0])
                return

            if parsed.path == "/stream-transcode":
                query = parse_qs(parsed.query)
                start = query.get("startMs", ["0"])[0]
                audio = query.get("audio", ["0"])[0]
                transcode_proxy_response(
                    self,
                    relay,
                    query.get("url", [""])[0],
                    start_ms=int(start) if re.fullmatch(r"[0-9]{1,8}", start) else -1,
                    audio=int(audio) if re.fullmatch(r"[0-9]{1,2}", audio) else -1,
                    metadata=query.get("metadata", [""])[0] == "1",
                    client_id=query.get("clientId", [""])[0],
                    vod=query.get("vod", [""])[0] == "1",
                    hevc=query.get("hevc", [""])[0] == "1",
                )
                return

            if parsed.path == "/stream-seg":
                query = parse_qs(parsed.query)
                transcode_segment_response(
                    self, query.get("id", [""])[0], query.get("i", [""])[0]
                )
                return

            if parsed.path == "/favicon.ico":
                favicon = next((path for path in FAVICON_FILES if path.is_file()), None)
                if favicon is not None:
                    _write_binary_response(
                        self,
                        favicon.read_bytes(),
                        content_type="image/x-icon",
                        cache_control="public, max-age=86400",
                    )
                else:
                    self.send_error(HTTPStatus.NOT_FOUND, "favicon not found")
                return

            if parsed.path == "/api/logo-proxy":
                query = parse_qs(parsed.query)
                logo_url = query.get("url", [""])[0].strip()
                _logo_proxy_response(self, store, logo_url)
                return

            if parsed.path == "/api/playlists":
                json_response(self, _playlists_payload(store))
                return

            if parsed.path == "/api/playlist-status":
                json_response(self, {"ok": True, **_playlist_status_data()})
                return

            if parsed.path == "/api/remote-status":
                json_response(self, _remote_status_payload())
                return

            if parsed.path == "/api/presets":
                json_response(self, {"ok": True, **_validation_presets_payload()})
                return

            if parsed.path == "/api/validate/status":
                with _update_lock:
                    snap = dict(_update_state)
                    snap["log"] = list(snap["log"])
                json_response(self, {"ok": True, **snap})
                return

            if parsed.path == "/api/freshness":
                # AUD-10: idade do que o host serve; 503 deixa o uptime-kuma
                # do host alarmar sem ler o corpo.
                report = freshness.evaluate(ROOT)
                json_response(
                    self,
                    report,
                    HTTPStatus.OK if report["ok"] else HTTPStatus.SERVICE_UNAVAILABLE,
                )
                return

            if parsed.path == "/api/status":
                with _update_lock:
                    snap = dict(_update_state)
                    snap["log"] = list(snap["log"])
                json_response(self, {"ok": True, **snap})
                return

            if parsed.path == "/api/stats":
                stats_payload = _remote_stats_payload()
                if stats_payload is None:
                    stats_payload = _stats_payload()
                    stats_payload["latest_validation"] = _latest_validation_report()
                    stats_payload["source"] = "local"
                json_response(self, stats_payload)
                return

            if parsed.path == "/api/secrets":
                items = [
                    secret_store.describe(CONFIG_DIR, key)
                    for key in secret_store.SECRETS
                    if key != secret_store.CONTROL
                    or not secret_store.hub_owns_control()
                ]
                json_response(
                    self, {"ok": True, "secrets": items}, cache_control="no-store"
                )
                return

            if parsed.path == "/api/config-sync":
                json_response(
                    self, config_sync.status(DATA_DIR), cache_control="no-store"
                )
                return

            if parsed.path == "/api/runtime-settings":
                json_response(
                    self, runtime_settings.payload(CONFIG_DIR), cache_control="no-store"
                )
                return

            if parsed.path == "/api/addons/subtitle":
                track_status, track_text = addon_hub.subtitle_response(
                    _addon_hub(), parse_qs(parsed.query)
                )
                if track_status == HTTPStatus.OK:
                    _write_binary_response(
                        self,
                        track_text.encode("utf-8"),
                        content_type="text/vtt; charset=utf-8",
                        cache_control="private, max-age=3600",
                    )
                else:
                    json_response(
                        self, {"ok": False, "error": track_text}, status=track_status
                    )
                return

            if parsed.path.startswith(addon_torrent.ROUTE):
                torrent_response(self, _addon_hub().torrent, parsed.path)
                return

            if parsed.path.startswith(addon_acestream.ROUTE):
                acestream_response(self, _addon_hub().resolvers.engine, parsed.path)
                return

            if parsed.path.startswith(remote_servers.ROUTE):
                remote_servers.serve(
                    self, _remote_servers(), parsed.path, _send_cors_headers
                )
                return

            if parsed.path == "/api/addons" or parsed.path.startswith("/api/addons/"):
                own_catalog = addon_export.CatalogExport(
                    vod_store, store, metadata_db=vod_store.metadata_db
                )
                addon_status, addon_body = remote_servers.handle_get(
                    _addon_hub(),
                    parsed.path,
                    parse_qs(parsed.query),
                    # Título de addon com id do IMDb ganha as fontes do VOD.
                    local_streams=own_catalog.bridged_streams,
                    local_titles=own_catalog.owned_titles,
                )
                # O player sonda o stream pelo servidor, que só aceita URL
                # conhecida: as que o agregador liberou entram na lista.
                for stream_url in addon_hub.playable_urls(addon_body):
                    relay.remember(stream_url)
                if parsed.path == "/api/addons" and addon_status == HTTPStatus.OK:
                    addon_body["can_manage"] = _can_manage_addons(self)
                    # Quais addons são listas do usuário, com as contagens.
                    addon_body["lists"] = _addon_lists().public()
                    addon_body["servers"] = _remote_servers().public()
                json_response(
                    self, addon_body, status=addon_status, cache_control="no-store"
                )
                # AUD-32: quantos títulos os addons acrescentam ao VOD do run.
                # Depois da resposta: a conta não atrasa a fileira.
                with suppress(OSError):
                    playback_stats.record_addon_titles(
                        DATA_DIR,
                        vod_store.run_id(),
                        playback_stats.addon_states(
                            parsed.path, addon_body, addon_hub.LOCAL_KEY
                        ),
                    )
                return

            if parsed.path == "/api/guide/now":
                json_response(
                    self,
                    _guide_now_payload(
                        _request_index(parsed.query), _guide_index(store), time.time()
                    ),
                    cache_control="no-cache",
                )
                return

            if parsed.path == "/api/guide":
                ids = parse_qs(parsed.query).get("ids", [""])[0]
                # O servidor da playlist remota tem os guias completos e o
                # índice já montado; o guia local é o que sobra sem ele.
                remote_guide = _remote_guide_payload(ids)
                json_response(
                    self,
                    remote_guide
                    if remote_guide is not None
                    else _guide_payload(store, ids),
                    cache_control="no-cache",
                )
                return

            if parsed.path == "/api/devices":
                if not _authorized_private_read(self, parsed.path):
                    return
                json_response(
                    self,
                    {"ok": True, "devices": device_tokens.list_devices(DATA_DIR)},
                    cache_control="no-store",
                )
                return

            if parsed.path in tracking.GET_PATHS:
                if not _authorized_private_read(self, parsed.path):
                    return
                track_code, track_body = tracking.handle_get(
                    _tracker(), parsed.path, parse_qs(parsed.query)
                )
                json_response(
                    self, track_body, status=track_code, cache_control="no-store"
                )
                return

            if parsed.path == library_transfer.EXPORT_PATH:
                if not _authorized_private_read(self, parsed.path):
                    return
                json_response(
                    self,
                    library_transfer.export(DATA_DIR, _addon_hub().registry),
                    cache_control="no-store",
                )
                return

            if parsed.path == "/api/preferences":
                if not _authorized_private_read(self, parsed.path):
                    return
                _release_favorites(store, vod_store)
                saved_document = hub_preferences.load(DATA_DIR)
                json_response(
                    self,
                    {
                        "ok": True,
                        "preferences": saved_document,
                        "revision": hub_preferences.revision(saved_document),
                    },
                    cache_control="no-store",
                )
                return

            if parsed.path == "/api/config-items":
                query = parse_qs(parsed.query)
                kind = query.get("kind", [""])[0].strip()
                if query.get("audit", [""])[0] == "1":
                    json_response(
                        self,
                        {
                            "ok": True,
                            "kind": kind,
                            "changes": config_entities.public_audit(DATA_DIR, kind),
                        },
                        cache_control="no-store",
                    )
                    return
                result = _config_items_payload(kind)
                json_response(
                    self,
                    result,
                    status=200 if result["ok"] else 400,
                    cache_control="no-store",
                )
                return

            if parsed.path.startswith("/api/config/"):
                name = parsed.path[len("/api/config/") :].strip("/")
                json_response(self, _config_payload(name))
                return

            target: Path | None
            # /app sem barra final: os assets do Vite são referenciados como
            # caminhos relativos (./assets/...), então sem a barra o navegador
            # os resolve contra a raiz (→ /assets/... = 404). Redirecionar para
            # /app/ garante que a base relativa funcione no Safari/iPad.
            if parsed.path == "/app":
                self.send_response(HTTPStatus.MOVED_PERMANENTLY)
                self.send_header("Location", "/app/")
                self.send_header("Content-Length", "0")
                _send_cors_headers(self)
                _set_control_cookie(self)
                self.end_headers()
                return
            if parsed.path == "/":
                ensure_dashboard()
                target = DASHBOARD_FILE
            else:
                target = resolve_static(unquote(parsed.path))

            if not target:
                self.send_error(HTTPStatus.NOT_FOUND, "not found")
                return

            mime, _ = mimetypes.guess_type(target.name)
            content_type = (mime or "application/octet-stream") + (
                "; charset=utf-8" if mime and mime.startswith("text/") else ""
            )
            stat = target.stat()
            encoding = None
            if (
                target.suffix in _COMPRESSIBLE_STATIC_SUFFIXES
                and stat.st_size >= _GZIP_MIN_BYTES
                and _accepts_gzip(self)
            ):
                data = _gzip_static(str(target), stat.st_mtime_ns, stat.st_size)
                encoding = "gzip"
            else:
                data = target.read_bytes()
            _write_binary_response(
                self,
                data,
                content_type=content_type,
                cache_control=_static_cache_control(target),
                content_encoding=encoding,
            )

        def _addon_list_upload(self, parsed: ParseResult, size: int) -> None:
            """Lista M3U enviada como arquivo, gravada em disco aos poucos."""
            if size <= 0 or size > addon_lists.LIST_MAX_BYTES:
                self._body_consumed = size <= 0
                json_response(
                    self,
                    {"ok": False, "error": "envie um arquivo de até 256 MB"},
                    status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE
                    if size > 0
                    else HTTPStatus.BAD_REQUEST,
                )
                return
            query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
            with tempfile.TemporaryFile() as body:
                remaining = size
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    body.write(chunk)
                    remaining -= len(chunk)
                self._body_consumed = True
                if remaining > 0:
                    # O começo de um M3U já é um M3U válido: sem esta conferência
                    # o envio cortado virava uma lista com parte dos canais.
                    json_response(
                        self,
                        {"ok": False, "error": "envio interrompido: tente de novo"},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                body.seek(0)
                status, payload = addon_lists.handle_upload(
                    _addon_lists(), _addon_hub(), query, body
                )
            json_response(self, payload, status=status, cache_control="no-store")

        def do_POST(self) -> None:
            if not _request_host_allowed(self):
                _log_http_event(self, "forbidden", method="POST", reason="host")
                self.send_error(HTTPStatus.FORBIDDEN, "forbidden")
                return
            parsed = urlparse(self.path)
            if not _authorized_mutation(self, parsed.path):
                return
            size = int(self.headers.get("Content-Length", "0") or 0)
            if parsed.path == PLAYBACK_EVENTS_PATH and size > PLAYBACK_EVENTS_MAX_BYTES:
                json_response(
                    self,
                    {"ok": False, "error": "lote grande demais"},
                    status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                )
                return
            if size > _BODY_LIMITS.get(parsed.path, size):
                json_response(
                    self,
                    {"ok": False, "error": "corpo grande demais"},
                    status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                )
                return
            if parsed.path == addon_lists.UPLOAD_PATH:
                self._addon_list_upload(parsed, size)
                return
            raw = self.rfile.read(size) if size > 0 else b"{}"
            self._body_consumed = True
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                json_response(self, {"ok": False, "error": "json invalido"}, status=400)
                return

            try:
                if parsed.path == "/api/play":
                    url = str(payload.get("url", "")).strip()
                    title = (
                        str(payload.get("title", "Canal"))
                        .replace("\n", " ")
                        .replace("\r", " ")
                        .replace("\0", "")
                        .strip()
                        or "Canal"
                    )
                    if not url:
                        json_response(
                            self, {"ok": False, "error": "url obrigatoria"}, status=400
                        )
                        return
                    try:
                        url = validate_playable_url(url)
                    except ValueError as exc:
                        json_response(
                            self, {"ok": False, "error": str(exc)}, status=400
                        )
                        return
                    state = mpv.play(url, title, live=payload.get("live") is True)
                    json_response(self, {"ok": True, "mpv": state})
                    return

                if parsed.path == "/api/stop":
                    state = mpv.stop()
                    json_response(self, {"ok": True, "mpv": state})
                    return

                if parsed.path == "/api/run-history/activate":
                    if publish_only_host():
                        json_response(
                            self,
                            {"ok": False, "error": PUBLISH_ONLY_ACTIVATE_HINT},
                            status=409,
                        )
                        return
                    run_id = str(payload.get("run_id", "")).strip()
                    if not run_id:
                        json_response(
                            self,
                            {"ok": False, "error": "run_id obrigatorio"},
                            status=400,
                        )
                        return
                    activation = activate_full_run(run_id)
                    json_response(
                        self, activation, status=200 if activation.get("ok") else 409
                    )
                    return

                if parsed.path in _KODI_PATH_ENDPOINTS and (
                    rejected := _client_path_fields(payload)
                ):
                    json_response(
                        self,
                        {
                            "ok": False,
                            "error": (
                                "caminho local nao e aceito pela API: "
                                + ", ".join(rejected)
                            ),
                        },
                        status=400,
                    )
                    return

                if parsed.path == "/api/kodi/setup":
                    playlist_url = str(payload.get("playlist_url", "")).strip() or None
                    prefer_remote = bool(payload.get("remote", False))
                    control_room_url: str = (
                        str(payload.get("control_room_url", "")).strip()
                        or "http://127.0.0.1:8472/"
                    )
                    epg_url = str(payload.get("epg_url", "")).strip() or None
                    result: Mapping[str, object] = launch_kodi(
                        None,
                        epg_url,
                        playlist_url=playlist_url,
                        prefer_remote=prefer_remote,
                        control_room_url=control_room_url,
                    )
                    started = result.get("kodi") == "started"
                    message = (
                        "Kodi configurado e aberto"
                        if started
                        else "Configuração salva, mas o executável Kodi não foi encontrado"
                    )
                    json_response(
                        self,
                        {
                            "ok": started,
                            "message": message,
                            "kodi": kodi_status(),
                            "details": dict(result),
                        },
                    )
                    return

                if parsed.path == "/api/kodi/install-addon":
                    result = install_kodi_iptv_simple(
                        _kodi_build_root() / "pvr.iptvsimple"
                    )
                    json_response(
                        self,
                        {
                            "ok": True,
                            "message": "pvr.iptvsimple instalado",
                            "kodi": kodi_status(),
                            "details": result,
                        },
                    )
                    return

                if parsed.path == "/api/kodi/install-inputstreams":
                    result = install_kodi_inputstreams(_kodi_build_root())
                    json_response(
                        self,
                        {
                            "ok": True,
                            "message": "Inputstreams instalados",
                            "kodi": kodi_status(),
                            "details": result,
                        },
                    )
                    return

                if parsed.path == "/api/validate":
                    preset = str(payload.get("preset", "fast")).strip()
                    if preset not in VALIDATION_PRESETS:
                        preset = "fast"
                    ok, msg, job_id = _start_validate(preset)
                    json_response(
                        self,
                        {"ok": ok, "message": msg, "job_id": job_id},
                    )
                    return

                if parsed.path == "/api/cancel":
                    expected_job_id = str(payload.get("job_id", "")).strip()
                    ok, msg, cancel_status = _cancel_current_job(expected_job_id)
                    json_response(
                        self,
                        {"ok": ok, "message": msg},
                        status=int(cancel_status),
                    )
                    return

                if (
                    parsed.path in _ADDON_POST_PATHS
                    or parsed.path == remote_servers.PROGRESS_PATH
                ):
                    addon_status, addon_body = remote_servers.handle_post(
                        _remote_servers(),
                        _addon_lists(),
                        _addon_hub(),
                        parsed.path,
                        payload,
                    )
                    json_response(
                        self, addon_body, status=addon_status, cache_control="no-store"
                    )
                    return

                if parsed.path in addon_resolvers.POST_PATHS:
                    debrid_status, debrid_body = addon_resolvers.handle_post(
                        _addon_hub().resolvers,
                        parsed.path,
                        payload,
                        cancelled=lambda: addon_debrid.client_gone(self.connection),
                    )
                    if str(debrid_body.get("url", "")).startswith("http"):
                        # A sonda e o proxy só aceitam URL conhecida.
                        relay.remember(debrid_body["url"])
                    if not json_response(
                        self,
                        debrid_body,
                        status=debrid_status,
                        cache_control="no-store",
                    ):
                        # ADD-21: ninguém recebeu o endereço para encerrar.
                        _addon_hub().resolvers.undelivered(debrid_body)
                    return

                if parsed.path in addon_pairing.DEVICE_SCOPES:
                    pair_status, pair_body = addon_pairing.handle_post(
                        _ADDON_PAIRING,
                        _addon_hub().registry.inspect,
                        parsed.path,
                        payload,
                        page=lambda code: addon_pairing.page_url(
                            code,
                            configured=os.environ.get("STREAMWORKS_HUB_URL", ""),
                            host=self.headers.get("Host", ""),
                            proto=self.headers.get("X-Forwarded-Proto", ""),
                        ),
                    )
                    json_response(
                        self, pair_body, status=pair_status, cache_control="no-store"
                    )
                    return

                if parsed.path == "/api/devices":
                    raw_scopes = payload.get("scopes")
                    try:
                        device, token = device_tokens.create(
                            DATA_DIR,
                            str(payload.get("label", "")),
                            [str(item) for item in raw_scopes]
                            if isinstance(raw_scopes, list)
                            else device_tokens.DEFAULT_SCOPES,
                        )
                    except device_tokens.DeviceTokenError as exc:
                        json_response(
                            self, {"ok": False, "error": str(exc)}, status=400
                        )
                        return
                    # O token aparece só nesta resposta; nunca em log/listagem.
                    json_response(
                        self,
                        {"ok": True, "device": device, "token": token},
                        cache_control="no-store",
                    )
                    return

                if parsed.path == PLAYBACK_EVENTS_PATH:
                    events = (
                        payload.get("events") if isinstance(payload, dict) else None
                    )
                    if not isinstance(events, list) or len(events) > (
                        playback_stats.MAX_EVENTS
                    ):
                        json_response(
                            self,
                            {
                                "ok": False,
                                "error": "events deve ser uma lista de até "
                                f"{playback_stats.MAX_EVENTS} itens",
                            },
                            status=400,
                        )
                        return
                    counts = playback_stats.record(
                        DATA_DIR,
                        events,
                        {
                            "live": store.published_run_id() or "",
                            "vod": vod_store.run_id(),
                        },
                    )
                    json_response(self, {"ok": True, **counts})
                    return

                if parsed.path == "/api/devices/revoke":
                    try:
                        revoked = device_tokens.revoke(
                            DATA_DIR, str(payload.get("id", ""))
                        )
                    except device_tokens.DeviceTokenError as exc:
                        json_response(
                            self, {"ok": False, "error": str(exc)}, status=400
                        )
                        return
                    json_response(
                        self,
                        {"ok": revoked, "revoked": revoked},
                        status=200 if revoked else 404,
                    )
                    return

                if parsed.path in tracking.POST_PATHS:
                    track_code, track_body = tracking.handle_post(
                        _tracker(), parsed.path, payload
                    )
                    json_response(
                        self, track_body, status=track_code, cache_control="no-store"
                    )
                    return

                if parsed.path == library_transfer.IMPORT_PATH:
                    try:
                        summary = library_transfer.import_document(
                            DATA_DIR,
                            _addon_hub().registry,
                            payload.get("document"),
                            apply=payload.get("apply") is True,
                            groups=partial(_library_groups, store),
                            vod_item=vod_store.item,
                        )
                    except ValueError as exc:
                        json_response(
                            self, {"ok": False, "error": str(exc)}, status=400
                        )
                        return
                    json_response(
                        self, {"ok": True, **summary}, cache_control="no-store"
                    )
                    return

                if parsed.path == "/api/preferences":
                    try:
                        # ADD-11: durante a reprodução vai só o progresso.
                        if "progress" in payload and "preferences" not in payload:
                            merged = hub_preferences.merge_progress(
                                DATA_DIR, payload["progress"]
                            )
                            json_response(self, {"ok": True, "progress": merged})
                            return
                        saved, current = hub_preferences.save(
                            DATA_DIR,
                            payload.get("preferences"),
                            payload.get("revision"),
                        )
                    except hub_preferences.PreferencesError as exc:
                        json_response(
                            self, {"ok": False, "error": str(exc)}, status=400
                        )
                        return
                    json_response(
                        self,
                        {
                            "ok": True,
                            "saved": saved,
                            "preferences": current,
                            "revision": hub_preferences.revision(current),
                        },
                    )
                    return

                if parsed.path in ("/api/runtime-settings", "/api/secrets"):
                    try:
                        with runtime_config.write_lock:
                            result = _save_runtime(parsed.path, payload)
                    except (OSError, ValueError):
                        result = {
                            "ok": False,
                            "error": "Falha na gravação ou auditoria da configuração.",
                        }
                    json_response(
                        self,
                        result,
                        status=200 if result["ok"] else 400,
                        cache_control="no-store",
                    )
                    return

                if parsed.path == "/api/config-items":
                    try:
                        result, operation = config_entities.apply_public(
                            str(payload.get("kind", "")).strip(),
                            CONFIG_DIR,
                            payload,
                            data_dir=DATA_DIR,
                        )
                    except config_entities.ConfigItemError as exc:
                        json_response(
                            self, {"ok": False, "error": str(exc)}, status=400
                        )
                        return
                    config_sync.record_item(DATA_DIR, result["kind"], operation)
                    json_response(self, result)
                    return

                if parsed.path == "/api/config/save":
                    name = str(payload.get("name", "")).strip()
                    result = _save_config(
                        name, payload.get("content"), payload.get("format")
                    )
                    status = 200 if result.get("ok") else 400
                    json_response(self, result, status=status)
                    return

                if parsed.path in _PIPELINE_ENDPOINTS:
                    label = _PIPELINE_ENDPOINTS[parsed.path]
                    ok, msg, job_id = _start_pipeline_cmd(
                        _streamworks_command(label), label
                    )
                    json_response(
                        self,
                        {"ok": ok, "message": msg, "job_id": job_id},
                    )
                    return

            except Exception as exc:
                json_response(self, {"ok": False, "error": str(exc)}, status=500)
                return

            self.send_error(HTTPStatus.NOT_FOUND, "not found")

    return Handler


# Os endpoints Kodi copiam um addon nativo (.so) para ~/.kodi e gravam o
# caminho da playlist no settings.xml. Caminho vindo do cliente faria da API
# (exposta na LAN pelo `streamworks web`) um instalador de binário arbitrário;
# a origem é só a configuração do servidor (STREAMWORKS_KODI_BUILD_ROOT e a
# playlist padrão). A CLI continua aceitando caminhos explícitos.
_KODI_PATH_ENDPOINTS = frozenset(
    {"/api/kodi/setup", "/api/kodi/install-addon", "/api/kodi/install-inputstreams"}
)
_KODI_CLIENT_PATH_FIELDS = ("list_path", "source", "source_root")


def _client_path_fields(payload: Mapping[str, object]) -> list[str]:
    return [
        field
        for field in _KODI_CLIENT_PATH_FIELDS
        if str(payload.get(field) or "").strip()
    ]


def _kodi_build_root() -> Path:
    return Path(
        os.environ.get(
            "STREAMWORKS_KODI_BUILD_ROOT",
            str(Path.home() / "git-clones" / "xbmc" / "addons-omega"),
        )
    ).expanduser()


def _source_run_stats() -> dict[str, dict[str, object]]:
    """Resultado do último run por fonte: validação e download.

    Lido do ``latest.json`` a cada chamada (o arquivo muda a cada run). O
    ranking usa o nome da fonte como aparece no ``sources.txt``.
    """
    try:
        stats = json.loads(LATEST_STATS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    result: dict[str, dict[str, object]] = {}
    validation = stats.get("validation") if isinstance(stats, dict) else None
    ranking = validation.get("source_ranking") if isinstance(validation, dict) else []
    for row in ranking if isinstance(ranking, list) else []:
        if isinstance(row, dict) and row.get("source"):
            result[str(row["source"])] = {
                key: row.get(key)
                for key in ("valid", "invalid", "tested", "success_rate", "score")
            }
    fetch = stats.get("fetch") if isinstance(stats, dict) else []
    for row in fetch if isinstance(fetch, list) else []:
        if isinstance(row, dict) and row.get("name"):
            entry = result.setdefault(str(row["name"]), {})
            entry["fetch_status"] = row.get("status")
            entry["lines"] = row.get("lines")
    return result


def _save_runtime(path: str, data: dict) -> dict:
    if not isinstance(data, dict):
        return {"ok": False, "error": "Esperado objeto JSON."}
    kind = path.removeprefix("/api/")
    if kind == "secrets":
        key = data.get("key")
        if not isinstance(key, str) or key not in secret_store.SECRETS:
            return {"ok": False, "error": "Credencial desconhecida."}
        before = secret_store.describe(CONFIG_DIR, key)
        result = secret_store.change(CONFIG_DIR, data)
        if result["ok"]:
            config_entities._audit(
                DATA_DIR,
                dict(
                    kind=kind,
                    id=key,
                    actor="ui",
                    action=data["action"],
                    before={"value": "definido" if before["defined"] else "ausente"},
                    after={
                        "value": "definido"
                        if result["secret"]["defined"]
                        else "ausente"
                    },
                ),
            )
        return result
    old = runtime_settings.load(CONFIG_DIR)
    result = runtime_settings.save(CONFIG_DIR, data.get("env"))
    if result["ok"]:
        new = result["env"]
        config_sync.record_settings(DATA_DIR, old, new)
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                config_entities._audit(
                    DATA_DIR,
                    dict(
                        kind=kind,
                        id=key,
                        actor="ui",
                        action="set" if key in new else "revoke",
                        before={"value": old.get(key, "")},
                        after={"value": new.get(key, "")},
                    ),
                )
    return result


def _config_items_payload(kind: str) -> dict:
    fetched = kind in ("sources", "vod_sources")
    try:
        payload = config_entities.list_items(
            kind,
            CONFIG_DIR,
            data_dir=DATA_DIR,
            stats=_source_run_stats() if fetched else None,
        )
    except config_entities.ConfigItemError as exc:
        return {"ok": False, "error": str(exc)}
    if fetched:
        measured = iptv_vod_sources.measurements()
        for item in payload["items"]:
            row = measured.get(iptv_vod_sources.url_fingerprint(item["url"]), {})
            item.update(iptv_vod_sources.measured_type(row))
    # Depois da medição, que acha a fonte pela URL original.
    payload["items"] = [
        config_entities.public_item(kind, item) for item in payload["items"]
    ]
    return payload


#: Token da playlist do gateway, no caminho de ``remote_playlist.url``.
_GATEWAY_TOKEN_RE = re.compile(r"(?<=/p/)[^/?#]+")
#: ``usuário:senha@host:porta`` sem esquema, aceito nos campos de proxy.
_BARE_LOGIN_RE = re.compile(r"^[^\s/@:]+:[^\s/@]*@(?=[^\s/@]+$)")
#: Listas de texto com URL. Filtro e host bloqueado não são endereço.
_URL_CONFIGS = frozenset({"sources", "epgs"})


def _mask_settings(value: object) -> object:
    """``gui_settings.json`` sem credencial, em qualquer profundidade."""
    if isinstance(value, dict):
        return {key: _mask_settings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask_settings(item) for item in value]
    if isinstance(value, str):
        if "://" in value:
            return _GATEWAY_TOKEN_RE.sub(MASK, public_field(value))
        return _BARE_LOGIN_RE.sub(f"{MASK}@", value)
    return value


def _has_mask(value: object) -> bool:
    if isinstance(value, dict):
        return any(map(_has_mask, value.values()))
    if isinstance(value, list):
        return any(map(_has_mask, value))
    return isinstance(value, str) and (masked(value) or value.startswith(f"{MASK}@"))


def _unmask_settings(value: object, saved: object) -> object:
    """Recoloca a credencial que a tela recebeu mascarada e devolveu igual."""
    if not _has_mask(value):
        return value
    if isinstance(value, dict):
        old = saved if isinstance(saved, dict) else {}
        return {
            key: _unmask_settings(item, old.get(key)) for key, item in value.items()
        }
    if isinstance(value, list):
        return _unmask_list(value, saved if isinstance(saved, list) else [])
    if value != _mask_settings(saved):
        raise MaskedUrlError()
    return saved


def _unmask_list(value: list[object], saved: list[object]) -> list[object]:
    """Item de lista não tem nome: só a posição e a forma dizem qual ele era.

    Lista reordenada ou com item removido poderia dar a credencial de um item a
    outro, então a gravação é recusada. Acrescentar no fim continua valendo.
    """
    shown = [_mask_settings(item) for item in saved]
    if len(value) < len(shown):
        raise MaskedUrlError("lista com item removido: ")
    result: list[object] = []
    for index, item in enumerate(value):
        if not _has_mask(item):
            result.append(item)
        elif (
            index < len(shown)
            and item == shown[index]
            and value.count(item) == shown.count(item)
        ):
            result.append(saved[index])
        else:
            raise MaskedUrlError(f"item {index + 1} da lista: ")
    return result


def _config_payload(name: str) -> dict:
    """Lê um arquivo de config da whitelist. JSON é parseado; texto vai cru."""
    entry = EDITABLE_CONFIGS.get(name)
    if entry is None:
        return {"ok": False, "error": "config desconhecida"}
    path, fmt = entry
    if not path.exists():
        return {
            "ok": True,
            "name": name,
            "format": fmt,
            "content": "" if fmt == "text" else {},
        }
    raw = path.read_text(encoding="utf-8")
    if fmt == "json":
        try:
            return {
                "ok": True,
                "name": name,
                "format": "json",
                "content": _mask_settings(json.loads(raw)),
            }
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"json invalido no arquivo: {exc}"}
    if name in _URL_CONFIGS:
        raw = public_lines(raw)
    return {"ok": True, "name": name, "format": "text", "content": raw}


def _validate_sources_text(text: str) -> str | None:
    """Valida o formato `nome|url|grupo|notas` do sources.txt.

    Retorna mensagem de erro com o número da linha, ou None se tudo válido.
    Linhas em branco e comentários (#) são ignorados.
    """
    for i, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) < 2:
            return f"linha {i}: formato invalido, esperado nome|url|grupo|notas"
        name_field, url_field = parts[0].strip(), parts[1].strip()
        if not name_field:
            return f"linha {i}: nome vazio"
        if not re.match(r"^https?://", url_field, re.IGNORECASE):
            return f"linha {i}: url deve comecar com http:// ou https://"
    return None


def _save_config(name: str, content: object, fmt_hint: str | None = None) -> dict:
    """Grava um arquivo da whitelist com validação por formato. Faz backup .bak.

    Ler o valor gravado, repor a credencial e escrever é uma operação só: sem a
    trava, a gravação que leu antes devolvia a senha antiga por cima da nova.
    """
    with runtime_config.write_lock:
        return _save_config_locked(name, content)


def _save_config_locked(name: str, content: object) -> dict:
    entry = EDITABLE_CONFIGS.get(name)
    if entry is None:
        return {"ok": False, "error": "config desconhecida ou nao editavel"}
    path, fmt = entry
    if fmt == "json":
        # Valida que serializa e re-grava com indentação estável.
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"json invalido: {exc}"}
        try:
            content = _unmask_settings(content, runtime_config.read(path))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            text = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
        except (TypeError, ValueError) as exc:
            return {"ok": False, "error": f"nao serializa para json: {exc}"}
    else:
        if not isinstance(content, str):
            return {"ok": False, "error": "config de texto exige string"}
        if name in _URL_CONFIGS and path.exists():
            try:
                content = restore_lines(content, path.read_text(encoding="utf-8"))
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
        # sources.txt tem formato estruturado; valida antes de gravar lixo.
        if name == "sources":
            err = _validate_sources_text(content)
            if err:
                return {"ok": False, "error": err}
        text = content if content.endswith("\n") else content + "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    before = config_sync.digest(path)
    config_entities._write_lines(path, [text])
    config_sync.record_file(DATA_DIR, name, before, text)
    return {"ok": True, "name": name, "bytes": len(text.encode("utf-8"))}


def _stats_payload() -> dict:
    """Retorna o latest.json agregado pelo build_stats(). Vazio se ainda não gerado."""
    if not LATEST_STATS_FILE.exists():
        return {"ok": True, "stats": {}, "generated": False}
    try:
        data = json.loads(LATEST_STATS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"ok": False, "error": "latest.json corrompido"}
    return {"ok": True, "stats": data, "generated": True}


def _latest_validation_report() -> dict:
    """Return only the compact validation fields consumed by the Stats UI.

    Recent validation reports can exceed 50 MB because they include individual
    failures.  ``ranking.csv`` contains the same source aggregate in a few KB,
    so prefer it and keep the HTTP payload bounded.  JSON remains a fallback
    for older report directories.
    """
    if not REPORTS_DIR.exists():
        return {}
    dated = sorted(
        (p for p in REPORTS_DIR.iterdir() if p.is_dir()),
        key=lambda p: p.name,
        reverse=True,
    )
    for day in dated:
        ranking_path = day / "ranking.csv"
        if ranking_path.exists():
            try:
                rows: list[dict[str, object]] = []
                total = 0
                valid = 0
                with ranking_path.open(encoding="utf-8", newline="") as fh:
                    for raw in csv.DictReader(fh):
                        row_total = int(raw.get("total", 0) or 0)
                        row_valid = int(raw.get("valid", 0) or 0)
                        total += row_total
                        valid += row_valid
                        if len(rows) < 40:
                            rows.append(
                                {
                                    "source": raw.get("source", ""),
                                    "total": row_total,
                                    "valid": row_valid,
                                    "invalid": int(raw.get("invalid", 0) or 0),
                                    "success_rate": float(
                                        raw.get("success_rate", 0) or 0
                                    ),
                                }
                            )
                return {
                    "today": day.name,
                    "total_checked": total,
                    "valid": valid,
                    "invalid": total - valid,
                    "source_ranking": rows,
                }
            except (OSError, ValueError):
                pass
        report = day / "validation.json"
        if report.exists():
            try:
                data = json.loads(report.read_text(encoding="utf-8"))
                return {
                    key: data[key]
                    for key in (
                        "today",
                        "total_checked",
                        "valid",
                        "invalid",
                        "source_ranking",
                    )
                    if key in data
                } | {"source_ranking": list(data.get("source_ranking", []))[:40]}
            except json.JSONDecodeError:
                continue
    return {}


def latest_run_insights() -> dict[str, object]:
    """Compact view of the last pipeline run's enrichment stages.

    Reads ``normalize.json`` and ``logo_report.json`` from the most recent
    report directory and surfaces only the counters the Operations UI needs.
    Keeps the payload bounded: ``canonical_group_counts`` is capped to the top
    entries and everything else is a scalar.
    """
    insights: dict[str, object] = {"ok": False}
    if not REPORTS_DIR.exists():
        return insights
    dated = sorted(
        (p for p in REPORTS_DIR.iterdir() if p.is_dir()),
        key=lambda p: p.name,
        reverse=True,
    )
    for day in dated:
        date_seen = False
        logo_path = day / "logo_report.json"
        if logo_path.is_file():
            try:
                logo = json.loads(logo_path.read_text(encoding="utf-8"))
                insights["logos"] = {
                    "sibling_reuse_enabled": bool(
                        logo.get("sibling_reuse_enabled", False)
                    ),
                    "reused_from_sibling": int(logo.get("reused_from_sibling", 0)),
                    "streams_with_accessible_logo": int(
                        logo.get("streams_with_accessible_logo", 0)
                    ),
                    "streams_with_logo_after_reuse": int(
                        logo.get("streams_with_logo_after_reuse", 0)
                    ),
                    "adopted_logos": int(logo.get("adopted_logos", 0)),
                }
                date_seen = True
            except (OSError, ValueError):
                pass

        norm_path = day / "normalize.json"
        if norm_path.is_file():
            try:
                norm = json.loads(norm_path.read_text(encoding="utf-8"))
                counts = norm.get("canonical_group_counts") or {}
                if isinstance(counts, dict):
                    top_groups = sorted(
                        counts.items(), key=lambda kv: (-int(kv[1]), kv[0])
                    )[:12]
                else:
                    top_groups = []
                insights["categories"] = {
                    "canonical_groups": bool(norm.get("canonical_groups", False)),
                    "canonical_groups_applied": int(
                        norm.get("canonical_groups_applied", 0)
                    ),
                    "distinct_groups": len(counts) if isinstance(counts, dict) else 0,
                    "top_groups": [[name, int(value)] for name, value in top_groups],
                }
                date_seen = True
            except (OSError, ValueError):
                pass

        if date_seen:
            insights["ok"] = True
            insights["date"] = day.name
            return insights
    return insights


def maybe_open(url: str) -> None:  # pragma: no cover - abre navegador via xdg-open
    opener = shutil_which("xdg-open")
    if opener:
        subprocess.Popen(
            [opener, url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def _remote_playlist_settings() -> tuple[str, int]:
    """URL e intervalo da sincronização remota (Configurações → remote_playlist)."""
    try:
        settings = json.loads(
            (CONFIG_DIR / "gui_settings.json").read_text(encoding="utf-8")
        )
        section = settings.get("remote_playlist", {})
        if isinstance(section, Mapping):
            url = str(section.get("url", "") or "").strip()
            interval = int(section.get("interval_minutes", 15) or 15)
            return url, max(interval, 1)
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        pass
    return "", 15


#: A functional.m3u publicada passou de 64 MiB em 2026-12 (86 MB, 136 mil
#: entradas) e o Hub desktop recusava a sincronização em silêncio, ficando com
#: a playlist antiga. O teto existe só para barrar resposta absurda.
REMOTE_PLAYLIST_MAX_BYTES = 256 * 1024 * 1024
REMOTE_STATUS_MAX_BYTES = 1024 * 1024

#: Timeout de cada tentativa da sincronização da playlist remota. Uma tentativa
#: única de 60 s prendia a thread pelo ciclo inteiro quando o host estava lento;
#: escalonar detecta o host morto em 10 s e ainda tolera o que só responde
#: devagar, sem passar do tempo de bloqueio anterior (10+2+15+2+30 = 59 s).
REMOTE_PLAYLIST_TIMEOUTS = (10, 15, 30)
#: Espera entre tentativas, aguardada no evento de shutdown para não segurar o
#: encerramento do backend.
REMOTE_PLAYLIST_RETRY_DELAY = 2.0


def _remote_status_url() -> str:
    """Retorna a URL explícita ou deriva o status da URL da playlist privada."""
    try:
        settings = json.loads(
            (CONFIG_DIR / "gui_settings.json").read_text(encoding="utf-8")
        )
        section = settings.get("remote_playlist", {})
        if isinstance(section, Mapping):
            explicit = str(section.get("status_url", "") or "").strip()
            if explicit:
                return explicit
    except (OSError, json.JSONDecodeError, TypeError):
        pass

    playlist_url, _ = _remote_playlist_settings()
    if not playlist_url:
        return ""
    parsed = urlparse(playlist_url)
    suffix = "/playlists/functional.m3u"
    if not parsed.path.endswith(suffix):
        return ""
    status_path = parsed.path[: -len(suffix)] + "/dashboard/pipeline-status.json"
    return parsed._replace(path=status_path, query="", fragment="").geturl()


#: Respostas do Cinema e do guia são páginas de até 200 itens; 8 MiB sobra.
REMOTE_API_MAX_BYTES = 8 * 1024 * 1024
REMOTE_API_TIMEOUT = 20
#: O guia é consultado a cada troca de tela; a resposta do servidor vale 1 min.
REMOTE_GUIDE_TTL_SECONDS = 60.0
_REMOTE_GUIDE_CACHE: dict[str, tuple[float, dict[str, object]]] = {}
_REMOTE_GUIDE_LOCK = threading.Lock()


def _remote_api_url(path: str, query: str = "") -> str:
    """URL da API do servidor que publica a playlist remota, ou vazio.

    A playlist privada fica em ``.../p/<token>/playlists/functional.m3u``; o
    gateway serve o Cinema e o guia ao lado, em ``.../p/<token>/api/``. O Hub
    desktop não tem snapshot de VOD nem os guias do servidor, então lê os dois
    de lá com a credencial que já possui.
    """
    playlist_url, _ = _remote_playlist_settings()
    parsed = urlparse(playlist_url)
    suffix = "/playlists/functional.m3u"
    if parsed.scheme not in {"http", "https"} or not parsed.path.endswith(suffix):
        return ""
    if not path.startswith("/api/"):
        return ""
    base_path = parsed.path[: -len(suffix)]
    return parsed._replace(path=base_path + path, query=query, fragment="").geturl()


def _remote_api_json(path: str, query: str = "") -> dict[str, object] | None:
    """GET JSON na API remota; None quando não há servidor ou ele não respondeu.

    Qualquer falha devolve None para o chamador cair no que tem localmente: o
    Hub nunca fica pior por ter um servidor configurado.
    """
    url = _remote_api_url(path, query)
    if not url:
        return None
    request = Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    try:
        with urlopen(request, timeout=REMOTE_API_TIMEOUT) as resp:
            body = resp.read(REMOTE_API_MAX_BYTES + 1)
    except HTTPError as exc:
        exc.close()
        return None
    except (URLError, OSError, TimeoutError):
        return None
    if len(body) > REMOTE_API_MAX_BYTES:
        return None
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) and payload.get("ok") is True else None


def _remote_guide_payload(raw_ids: str) -> dict[str, object] | None:
    """Guia do servidor para estes ids, com cache curto por lista de ids."""
    if not _remote_api_url("/api/guide"):
        return None
    now = time.monotonic()
    with _REMOTE_GUIDE_LOCK:
        cached = _REMOTE_GUIDE_CACHE.get(raw_ids)
        if cached is not None and now - cached[0] < REMOTE_GUIDE_TTL_SECONDS:
            return cached[1]
    payload = _remote_api_json("/api/guide", urlencode({"ids": raw_ids}))
    if payload is None or not isinstance(payload.get("guide"), dict):
        return None
    with _REMOTE_GUIDE_LOCK:
        if len(_REMOTE_GUIDE_CACHE) >= 256:
            _REMOTE_GUIDE_CACHE.clear()
        _REMOTE_GUIDE_CACHE[raw_ids] = (now, payload)
    return payload


def _remote_status_payload() -> dict[str, object]:
    """Busca o snapshot remoto sem expor a URL/token privado ao renderer."""
    url = _remote_status_url()
    if not url:
        return {
            "ok": False,
            "configured": False,
            "error": "status remoto não configurado",
        }
    try:
        with urlopen(
            Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            ),
            timeout=10,
        ) as response:
            raw = response.read(REMOTE_STATUS_MAX_BYTES + 1)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        return {
            "ok": False,
            "configured": True,
            "error": f"status remoto respondeu HTTP {code}",
        }
    except (URLError, OSError, TimeoutError):
        return {
            "ok": False,
            "configured": True,
            "error": "não foi possível consultar o status remoto",
        }
    if len(raw) > REMOTE_STATUS_MAX_BYTES:
        return {
            "ok": False,
            "configured": True,
            "error": "status remoto excede 1 MiB",
        }
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {
            "ok": False,
            "configured": True,
            "error": "status remoto contém JSON inválido",
        }
    if not isinstance(payload, Mapping):
        return {
            "ok": False,
            "configured": True,
            "error": "status remoto possui formato inválido",
        }
    return {**payload, "ok": bool(payload.get("ok", True)), "configured": True}


def _remote_stats_url() -> str:
    """stats.json compacto publicado ao lado do pipeline-status.json remoto."""
    status_url = _remote_status_url()
    if not status_url:
        return ""
    base, _, _ = status_url.rpartition("/")
    return f"{base}/stats.json"


def _remote_stats_payload() -> dict[str, object] | None:
    """Snapshot de estatísticas do pipeline remoto; None cai para dados locais."""
    url = _remote_stats_url()
    if not url:
        return None
    try:
        with urlopen(
            Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            ),
            timeout=10,
        ) as response:
            raw = response.read(REMOTE_STATUS_MAX_BYTES + 1)
    except HTTPError as exc:
        exc.close()
        return None
    except (URLError, OSError, TimeoutError):
        return None
    if len(raw) > REMOTE_STATUS_MAX_BYTES:
        return None
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(payload, Mapping) or not payload.get("ok"):
        return None
    stats = payload.get("stats")
    if not isinstance(stats, Mapping):
        return None
    latest_validation = payload.get("latest_validation")
    return {
        "ok": True,
        "generated": True,
        "source": "remote",
        "stats": dict(stats),
        "latest_validation": (
            dict(latest_validation) if isinstance(latest_validation, Mapping) else {}
        ),
    }


def _sync_remote_playlist_once(state: dict[str, str]) -> str:
    """Baixa a functional.m3u remota se mudou (GET condicional via ETag).

    Escrita atômica (tmp + rename): o mtime novo dispara o refresh normal do
    catálogo. Qualquer falha mantém a playlist local intacta — mesmo espírito
    dos fallbacks de playback.
    """
    url, _ = _remote_playlist_settings()
    if not url:
        return "disabled"
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if state.get("etag"):
        headers["If-None-Match"] = state["etag"]
    if state.get("last_modified"):
        headers["If-Modified-Since"] = state["last_modified"]
    request = Request(url, headers=headers)
    body = b""
    etag = ""
    last_modified = ""
    last_error = ""
    for attempt, timeout in enumerate(REMOTE_PLAYLIST_TIMEOUTS):
        if attempt and _server_shutting_down.wait(REMOTE_PLAYLIST_RETRY_DELAY):
            return f"falha de rede: {last_error} (encerrando)"
        try:
            with urlopen(request, timeout=timeout) as resp:
                # Um byte extra permite distinguir uma playlist válida no limite
                # de uma resposta maior que seria truncada e corromperia o
                # catálogo.
                body = resp.read(REMOTE_PLAYLIST_MAX_BYTES + 1)
                etag = resp.headers.get("ETag", "")
                last_modified = resp.headers.get("Last-Modified", "")
            break
        except HTTPError as exc:
            # Resposta do servidor não melhora por insistir: 304 é o caminho
            # feliz do GET condicional e os demais códigos são definitivos.
            code = exc.code
            exc.close()
            if code == 304:
                return "not-modified"
            return f"HTTP {code}"
        except (URLError, OSError, TimeoutError) as exc:
            last_error = str(exc)
    else:
        tries = len(REMOTE_PLAYLIST_TIMEOUTS)
        return f"falha de rede: {last_error} ({tries} tentativas)"
    if len(body) > REMOTE_PLAYLIST_MAX_BYTES:
        limit_mib = REMOTE_PLAYLIST_MAX_BYTES // (1024 * 1024)
        return f"resposta excede {limit_mib} MiB — playlist local mantida"
    if not body.lstrip().startswith(b"#EXTM3U"):
        return "resposta não é M3U — playlist local mantida"
    target = CURRENT_DIR / "functional.m3u"
    tmp = target.with_name("functional.m3u.tmp")
    try:
        # O runtime empacotado começa com código e configuração, mas sem estado
        # operacional. Garanta o diretório antes da primeira sincronização;
        # atualizações posteriores continuam usando tmp + rename atômico.
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(body)
        tmp.replace(target)
    except OSError as exc:
        return f"falha ao gravar: {exc}"
    state["etag"] = etag
    state["last_modified"] = last_modified
    return f"atualizado ({len(body)} bytes); {_ensure_active_snapshot()}"


#: Snapshots adotados a partir de uma playlist já materializada em
#: `playlists/current` (sync remoto). O prefixo distingue do `run_id` UUID que o
#: pipeline gera, e o sufixo é o digest do conteúdo: republicar os mesmos bytes
#: é idempotente e qualquer mudança real invalida os caches versionados por run.
ADOPTED_SNAPSHOT_PREFIX = "current-"


def _publish_playlist_snapshot(playlist: Path) -> str:
    """Publica ``playlist`` como snapshot verificado e move o ponteiro para ele.

    Tudo que o Hub serve — `/api/channels`, catalog-v2, o contrato do Android e
    a allowlist do proxy — resolve pelo snapshot apontado por `current.json`. O
    sync remoto grava somente `playlists/current/functional.m3u`, então sem esta
    adoção a playlist nova ficava invisível: o catálogo continuava na geração
    anterior indefinidamente.

    O snapshot declara no manifesto apenas o artefato que ele de fato contém, e
    não herda `normalized.m3u`/`profiles` de uma geração local antiga — misturar
    gerações é justamente o que `publish_snapshot` existe para evitar.
    """
    digest = hashlib.sha256(playlist.read_bytes()).hexdigest()
    run_id = f"{ADOPTED_SNAPSHOT_PREFIX}{digest[:32]}"
    mtime = playlist.stat().st_mtime
    run = PipelineRun(
        run_id=run_id,
        started_at=time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(mtime)),
        config_hash=digest,
    )
    try:
        publish_snapshot(
            run,
            source_dir=playlist.parent,
            snapshots_dir=SNAPSHOTS_DIR,
            pointer_path=CURRENT_SNAPSHOT_POINTER,
            report_path=REPORTS_DIR / "snapshot-adoption.json",
            artifacts=(playlist.name,),
        )
    except FileExistsError:
        # Mesmo conteúdo já publicado: só o ponteiro pode estar atrasado (ex.:
        # o processo morreu entre gravar o snapshot e trocar o ponteiro).
        snapshot = SNAPSHOTS_DIR / run_id
        try:
            manifest = json.loads(
                (snapshot / "manifest.json").read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            return f"snapshot {run_id} ilegível: {exc}"
        atomic_write_json(
            CURRENT_SNAPSHOT_POINTER, {**manifest, "snapshot": str(snapshot)}
        )
    except (OSError, ValueError) as exc:
        # Publicar é melhor-esforço: falhar aqui não pode derrubar o servidor
        # nem apagar o catálogo que já está sendo servido.
        return f"falha ao publicar snapshot: {exc}"
    return f"snapshot publicado ({run_id})"


def _ensure_active_snapshot() -> str:
    """Garante que o ponteiro publicado descreve a playlist mais recente.

    Barato no caminho comum: só compara mtime. Roda no boot para consertar um
    ponteiro que ficou para trás e depois de cada sync remoto bem-sucedido.
    """
    functional = CURRENT_DIR / "functional.m3u"
    if not functional.is_file():
        return "sem functional.m3u em current/"
    published = _snapshot_playlist_path("functional.m3u")
    if published is not None:
        try:
            if published.stat().st_mtime >= functional.stat().st_mtime:
                return "snapshot atual"
        except OSError:
            pass
    return _publish_playlist_snapshot(functional)


def _remote_playlist_sync_loop() -> None:
    """Mantém functional.m3u local espelhando a playlist gerada no droplet."""
    state: dict[str, str] = {}
    while not _server_shutting_down.is_set():
        status = _sync_remote_playlist_once(state)
        if status not in ("disabled", "not-modified"):
            print(f"[remote-playlist] {status}", flush=True)
        _, interval = _remote_playlist_settings()
        # Desabilitado: repoll a cada 60s para pegar ativação via Configurações
        _server_shutting_down.wait(60 if status == "disabled" else interval * 60)


#: Código de saída dedicado para "porta ocupada"; o Hub distingue esse caso de
#: uma falha real do backend sem depender de casar texto de traceback.
EXIT_PORT_IN_USE = 98


def _process_rss_mib() -> float:
    """Pico de residente do backend em MiB, para o orçamento de memória.

    `ru_maxrss` é KiB no Linux e bytes no macOS; sem a distinção o orçamento
    ficaria mil vezes errado em uma das plataformas.
    """
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
    return round(peak / divisor, 3)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Serve local Streamworks server with mpv IPC integration"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8472)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    _server_shutting_down.clear()
    boot_started = time.monotonic()
    iptv_events.prune()

    ensure_dashboard()
    mpv = MpvController(MPV_SOCKET)
    # Antes de qualquer leitura: se o sync remoto (ou uma cópia manual) deixou uma
    # playlist mais nova em current/ sem publicar, o Hub inteiro serviria a
    # geração anterior até o próximo pipeline local.
    print(f"[snapshot] {_ensure_active_snapshot()}", flush=True)
    relay = HlsRelay()
    # Um catálogo só para o relay e as rotas: cada instância confere o hash do
    # snapshot por conta própria. A conferência começa já, fora dos pedidos.
    vod_store = _vod_catalog(background=True)
    vod_lookup = vod_store.has_url
    threading.Thread(target=vod_store.warm, daemon=True, name="vod-warm").start()

    def catalog_lookup(url: str) -> bool:
        # URLs do índice único também tocam, mesmo fora do functional: a tela
        # "mostrar todas" oferece fontes que a validação reprovou.
        index = _active_channel_index()
        return vod_lookup(url) or (index is not None and index.has_url(url))

    relay.catalog_lookup = catalog_lookup
    relay.refresh()
    store = ChannelStore()
    store.isolated = True
    threading.Thread(target=_warm_catalog, args=(store,), daemon=True).start()
    threading.Thread(
        target=_remote_playlist_sync_loop, daemon=True, name="remote-playlist-sync"
    ).start()
    threading.Thread(
        target=_transcode_gc_loop, daemon=True, name="transcode-gc"
    ).start()
    threading.Thread(
        target=_catalog_v2_warm_loop,
        args=(store,),
        daemon=True,
        name="catalog-v2-warm",
    ).start()
    # ADD-11: scrobble que ficou na fila quando o servidor parou.
    _tracker().resume()
    if BACKEND_MODE == "docker-local":
        freshness.start_alert_loop(
            ROOT,
            _server_shutting_down,
            # Conferido a cada ciclo: o token do bot pode entrar pela interface.
            enabled=lambda: freshness.alerts_enabled(
                {**os.environ, **secret_store.overrides(CONFIG_DIR)}
            ),
        )
    try:
        server = ControlRoomHTTPServer(
            (args.host, args.port), make_handler(mpv, relay, store, vod_store)
        )
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        # Porta ocupada é condição operacional esperada (outra instância já
        # subiu o backend), não defeito: o traceback só polui o log do Hub.
        print(
            f"[error] porta {args.port} já está em uso "
            f"(Address already in use); backend não iniciado",
            file=sys.stderr,
            flush=True,
        )
        iptv_events.emit(
            "process",
            "backend_bind",
            duration_ms=(time.monotonic() - boot_started) * 1000,
            ok=False,
            error="port_in_use",
            port=args.port,
        )
        return EXIT_PORT_IN_USE
    url = f"http://{args.host}:{args.port}/"
    iptv_events.emit(
        "process",
        "boot_ready",
        duration_ms=(time.monotonic() - boot_started) * 1000,
        ok=True,
        component="backend",
        port=args.port,
        api_version=CONTROL_API_VERSION,
        rss_mib=_process_rss_mib(),
    )
    print(url, flush=True)
    if args.open:
        maybe_open(url)

    def _request_shutdown(_signum: int, _frame: object) -> None:
        _server_shutting_down.set()
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, _request_shutdown)
    signal.signal(signal.SIGTERM, _request_shutdown)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        _server_shutting_down.set()
        _stop_transcode_sessions()
        _terminate_current_job()
        _tracker().close()
        server.server_close()
        iptv_events.emit(
            "process",
            "backend_exit",
            duration_ms=(time.monotonic() - boot_started) * 1000,
            ok=True,
            component="backend",
            rss_mib=_process_rss_mib(),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
