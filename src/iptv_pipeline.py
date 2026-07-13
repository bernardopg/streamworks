#!/usr/bin/env python3
from __future__ import annotations

import argparse
import concurrent.futures as cf
import contextlib
import csv
import base64
import html
import json
import ipaddress
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Generator, Iterable, Iterator
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse
from urllib.request import OpenerDirector, ProxyHandler, Request, build_opener, urlopen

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
_ORIG_CREATE_CONNECTION = socket.create_connection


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


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


DEFAULT_TIMEOUT = int(os.environ.get("IPTV_TIMEOUT", "20"))
DEFAULT_WORKERS = int(os.environ.get("IPTV_WORKERS", "32"))
DEFAULT_VALIDATION_LIMIT = int(os.environ.get("VALIDATION_LIMIT", "0"))
DEFAULT_VALIDATION_INFLIGHT_FACTOR = int(
    os.environ.get("IPTV_VALIDATION_INFLIGHT_FACTOR", "4")
)

# Presets de validação nomeados
VALIDATION_PRESETS: dict[str, dict[str, int]] = {
    "fast": {"workers": 64, "timeout": 5},
    "turbo": {"workers": 96, "timeout": 4},
    "max": {"workers": 128, "timeout": 4},
    "moderate": {"workers": 32, "timeout": 15},
    "thorough": {"workers": 16, "timeout": 30},
    "overnight": {"workers": 8, "timeout": 60},
    # Otimizado para Tor/SOCKS: poucos workers (latência + cortesia aos exit-nodes)
    # e timeout alto pra acomodar o preflight elevado.
    "tor": {"workers": 8, "timeout": 30},
}
DEFAULT_FETCH_TIMEOUT = int(os.environ.get("IPTV_FETCH_TIMEOUT", "45"))
DEFAULT_FETCH_WORKERS = int(os.environ.get("IPTV_FETCH_WORKERS", "32"))
DEFAULT_FETCH_RETRIES = int(os.environ.get("IPTV_FETCH_RETRIES", "1"))
DEFAULT_FETCH_LIMIT = int(os.environ.get("IPTV_FETCH_LIMIT", "0"))
# Teto de bytes por fonte no download (0 = ilimitado). Fontes gigantes (dumps de
# centenas de MB) são truncadas via Range HTTP em vez de abortadas, permitindo
# ingerir a cabeça da lista sem estourar o merge/validate diário.
DEFAULT_FETCH_MAX_BYTES = int(os.environ.get("IPTV_FETCH_MAX_BYTES", "0"))
# Teto de entradas por fonte no parse (0 = ilimitado). Complementa o teto de
# bytes cortando no nível de #EXTINF, independente do tamanho em disco.
DEFAULT_SOURCE_MAX_ENTRIES = int(os.environ.get("IPTV_SOURCE_MAX_ENTRIES", "0"))

# Feature: validation cache (IPTV_CACHE_TTL=0 desativa)
VALIDATION_CACHE_PATH = DATA_DIR / "validation_cache.db"
DEFAULT_CACHE_TTL = int(os.environ.get("IPTV_CACHE_TTL", "604800"))
DEFAULT_CACHE_TTL_VALID = int(
    os.environ.get("IPTV_CACHE_TTL_VALID", str(DEFAULT_CACHE_TTL))
)
DEFAULT_CACHE_TTL_INVALID = int(
    os.environ.get("IPTV_CACHE_TTL_INVALID", str(min(DEFAULT_CACHE_TTL, 86400)))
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
DEFAULT_HOST_PREFILTER = _env_flag("IPTV_HOST_PREFILTER", True)
DEFAULT_HOST_PREFILTER_MIN_URLS = int(
    os.environ.get("IPTV_HOST_PREFILTER_MIN_URLS", "5000")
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
DEFAULT_HOST_PREFILTER_TIMEOUT = int(os.environ.get("IPTV_HOST_PREFILTER_TIMEOUT", "5"))

URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
DISCOVERY_RE = re.compile(
    r"https?://[^\s\"'<>]+?(?:\.m3u8?|\.m3u|\.pls)(?:\?[^\s\"'<>]*)?", re.I
)
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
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


# ─────────────────────────────────────────────── Feature: Validation Cache ──


class ValidationCache:
    """Cache SQLite thread-safe para resultados de validação de streams."""

    def __init__(
        self,
        path: Path | None = None,
        ttl: int | None = None,
    ) -> None:
        # Resolvidos em tempo de chamada para que patches de teste funcionem
        self._path = path if path is not None else VALIDATION_CACHE_PATH
        self._ttl_valid = ttl if ttl is not None else DEFAULT_CACHE_TTL_VALID
        self._ttl_invalid = ttl if ttl is not None else DEFAULT_CACHE_TTL_INVALID
        # TTL legado para entradas antigas sem expires_at
        self._ttl_legacy = ttl if ttl is not None else DEFAULT_CACHE_TTL
        self._lock = threading.Lock()
        if self._ttl_valid > 0 or self._ttl_invalid > 0 or self._ttl_legacy > 0:
            self._init_db()

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(str(self._path), check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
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
                    latency_ms REAL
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
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_checked_at ON stream_cache(checked_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_expires_at ON stream_cache(expires_at)"
            )

    def get(self, url: str) -> tuple[bool, str] | None:
        """Retorna `(ok, detalhe)` do cache se TTL não expirou; None se ausente ou expirado."""
        if self._ttl_valid <= 0 and self._ttl_invalid <= 0 and self._ttl_legacy <= 0:
            return None
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            row = conn.execute(
                "SELECT ok, detail, checked_at, expires_at FROM stream_cache WHERE url = ?",
                (url,),
            ).fetchone()
        if not row:
            return None
        ok, detail, checked_at, expires_at = row
        now = time.time()
        if expires_at is not None and now > float(expires_at):
            return None
        # Compatibilidade com entradas antigas sem expires_at
        if (
            expires_at is None
            and self._ttl_legacy > 0
            and now - checked_at > self._ttl_legacy
        ):
            return None
        return bool(ok), detail

    def set(
        self, url: str, ok: bool, detail: str, latency_ms: float | None = None
    ) -> None:
        """Grava ou substitui resultado no cache com timestamp atual.

        `latency_ms` (P4-FEAT-019) é a latência observada do teste ativo, usada
        posteriormente pela análise de QoS. Pode ser None quando não medida.
        """
        ttl = self._ttl_valid if ok else self._ttl_invalid
        if ttl <= 0:
            return
        now = time.time()
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            conn.execute(
                "INSERT OR REPLACE INTO stream_cache (url, ok, detail, checked_at, expires_at, latency_ms) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (url, int(ok), detail, now, now + ttl, latency_ms),
            )

    def get_latency(self, url: str) -> float | None:
        """Retorna a latência (ms) em cache para a URL, ou None se ausente."""
        if self._ttl_valid <= 0 and self._ttl_invalid <= 0 and self._ttl_legacy <= 0:
            return None
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            row = conn.execute(
                "SELECT latency_ms FROM stream_cache WHERE url = ?",
                (url,),
            ).fetchone()
        if not row or row[0] is None:
            return None
        return float(row[0])

    def purge_expired(self) -> int:
        """Remove entradas expiradas; retorna número de linhas apagadas."""
        if self._ttl_valid <= 0 and self._ttl_invalid <= 0 and self._ttl_legacy <= 0:
            return 0
        now = time.time()
        cutoff_legacy = now - self._ttl_legacy if self._ttl_legacy > 0 else 0
        with self._lock, self._connection() as conn:  # type: ignore[var-annotated]
            cur = conn.execute(
                "DELETE FROM stream_cache "
                "WHERE (expires_at IS NOT NULL AND expires_at < ?) "
                "   OR (expires_at IS NULL AND checked_at < ?)",
                (now, cutoff_legacy),
            )
            return cur.rowcount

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
            sample.decode(enc)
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


def load_blocked_hosts() -> set[str]:
    blocked_file = CONFIG_DIR / "blocked_hosts.txt"
    blocked: set[str] = set()
    for line in read_lines(blocked_file):
        raw = line.strip().lower().strip(".")
        if raw and not raw.startswith("#"):
            blocked.add(raw)
    return blocked


def load_epg_specs() -> list[SourceSpec]:
    return load_specs(CONFIG_DIR / "epgs.txt")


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


def load_epg_urls() -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for spec in load_epg_specs():
        url = spec.url
        if not url or url in seen:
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


@dataclass
class Entry:
    source: str
    source_url: str
    source_group: str
    source_notes: str
    url: str
    title: str
    attrs: dict[str, str] = field(default_factory=dict)
    extra: list[str] = field(default_factory=list)
    raw_extinf: str = ""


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
    return SourceSpec(name=name, url=url, group=group, notes=notes, mode=mode)


def load_specs(path: Path) -> list[SourceSpec]:
    return [spec for line in read_lines(path) if (spec := parse_source_line(line))]


def suggest_quarantine(
    date: str | None = None,
    min_success_pct: float = 5.0,
    min_total: int = 20,
) -> list[dict[str, object]]:
    """Le ranking.csv do dia e sugere fontes ativas com taxa de sucesso muito baixa.

    `min_total` evita marcar fontes com poucas URLs testadas (amostra pequena
    demais para julgar a saude real do host).
    """
    today = date or today_str()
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
                success_rate = float(row.get("success_rate", 0) or 0)
            except ValueError:
                continue
            if total >= min_total and success_rate < min_success_pct:
                low_health[row["source"]] = {
                    "source": row["source"],
                    "total": total,
                    "valid": int(row.get("valid", 0) or 0),
                    "success_rate": success_rate,
                }

    if not low_health:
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
        info = low_health.get(slugify(name))
        if info is None:
            continue
        suggestions.append({**info, "line": line, "config_name": name})
    return suggestions


def apply_quarantine(
    suggestions: list[dict[str, object]], date: str | None = None
) -> int:
    """Comenta em config/sources.txt as fontes de *suggestions*; retorna quantas foram comentadas."""
    if not suggestions:
        return 0
    today = date or today_str()
    sources_path = CONFIG_DIR / "sources.txt"
    lines = sources_path.read_text(encoding="utf-8").splitlines()
    by_line = {s["line"]: s for s in suggestions}
    applied = 0
    new_lines: list[str] = []
    for line in lines:
        info = by_line.get(line)
        if info is not None:
            new_lines.append(
                f"# {line} (quarentena: {info['success_rate']:.0f}% valido {today})"
            )
            applied += 1
        else:
            new_lines.append(line)
    if applied:
        sources_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return applied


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


def _iter_quarantined_lines(lines: list[str]):
    """Gera (índice, linha, spec) para cada linha comentada que é uma spec de fonte.

    Reconhece o padrão de quarentena: linha começando com `#` cujo conteúdo, após
    remover o `#` e uma eventual nota `(quarentena: ...)`/`(reativado ...)` no fim,
    parseia como SourceSpec válida com URL http.
    """
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        body = stripped.lstrip("#").strip()
        # ignora comentários puros (cabeçalhos, separadores)
        if "|" not in body or "http" not in body.lower():
            continue
        spec = parse_source_line(body)
        if spec is None or not spec.url.lower().startswith(("http://", "https://")):
            continue
        yield idx, line, spec


def suggest_revival(
    min_success_pct: float = 25.0,
    sample_size: int = 12,
    timeout: int = 8,
    max_viable_entries: int = 50000,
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
    for idx, line, spec in _iter_quarantined_lines(lines):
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


def apply_revival(candidates: list[dict[str, object]], date: str | None = None) -> int:
    """Descomenta em config/sources.txt as fontes de *candidates*; retorna quantas foram reativadas."""
    if not candidates:
        return 0
    today = date or today_str()
    sources_path = CONFIG_DIR / "sources.txt"
    lines = sources_path.read_text(encoding="utf-8").splitlines()
    by_line = {c["line"]: c for c in candidates}
    applied = 0
    new_lines: list[str] = []
    for line in lines:
        info = by_line.get(line)
        if info is not None:
            body = line.strip().lstrip("#").strip()
            # remove nota final de quarentena/reativação anterior
            body = re.sub(r"\s*\((?:quarentena|reativado)[^)]*\)\s*$", "", body)
            new_lines.append(
                f"{body} (reativado {today}: amostra "
                f"{info['sample_ok']}/{info['sample_total']} ok)"
            )
            applied += 1
        else:
            new_lines.append(line)
    if applied:
        sources_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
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


def load_discovered_specs() -> list[SourceSpec]:
    latest = latest_discovered_file()
    return load_specs(latest) if latest else []


def load_all_fetch_specs() -> list[SourceSpec]:
    specs = load_specs(CONFIG_DIR / "sources.txt") + load_discovered_specs()
    seen: set[str] = set()
    result: list[SourceSpec] = []
    allowlist = load_allowlist()
    dropped_hosts: dict[str, int] = {}
    for spec in specs:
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
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            http_code, size_download, content_type = (
                proc.stdout.strip().split("\t") + ["", "", ""]
            )[0:3]
            truncado = " (truncado)" if capped else ""
            return (
                True,
                f"http={http_code or '200'} type={content_type or 'unknown'}{truncado}",
                int(size_download or 0),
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


def parse_extinf(line: str) -> tuple[dict[str, str], str]:
    """Parseia linha `#EXTINF` → `(attrs_dict, title)`."""
    body = line[8:] if line.startswith("#EXTINF:") else line
    attrs = {k: v for k, v in ATTR_RE.findall(body)}
    title = body.split(",", 1)[1].strip() if "," in body else ""
    return attrs, title


def build_display_name(entry: Entry) -> str:
    """Compõe nome de exibição enriquecido: título • grupo • fonte (sem duplicatas)."""
    title = (
        entry.title.strip() or urlparse(entry.url).path.rsplit("/", 1)[-1] or entry.url
    )
    parts = [title]
    group = entry.attrs.get("group-title") or entry.source_group
    if group and group.lower() not in title.lower():
        parts.append(group)
    if entry.source and entry.source.lower() not in title.lower():
        parts.append(entry.source)
    seen: list[str] = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return " • ".join(seen)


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
    display = build_display_name(entry) if rich else base_title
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
        for raw in path.open(encoding="utf-8", errors="replace"):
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


def profile_matches(entry: Entry, profile: dict[str, Any]) -> bool:
    """Retorna True se a Entry satisfaz todos os critérios do perfil (sources/groups/hosts/include/exclude/languages/regions)."""
    text = entry_text_blob(entry)
    sources = {item.lower() for item in profile.get("sources", [])}
    groups = {item.lower() for item in profile.get("groups", [])}
    hosts = {item.lower() for item in profile.get("hosts", [])}
    include = [item.lower() for item in profile.get("include", [])]
    exclude = [item.lower() for item in profile.get("exclude", [])]
    languages = {item.lower() for item in profile.get("languages", [])}
    regions = {item.lower() for item in profile.get("regions", [])}

    if sources and entry.source.lower() not in sources:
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


def write_playlist(
    path: Path,
    entries: Iterable[Entry],
    title: str,
    subtitle: str,
    rich_titles: bool = False,
    extra_comments: list[str] | None = None,
) -> None:
    """Serializa lista de Entry para arquivo M3U com cabeçalho EPG, seções por fonte e títulos enriquecidos opcionais."""
    ensure_parent(path)
    epg_urls = load_epg_urls()
    with path.open("w", encoding="utf-8") as fh:
        if epg_urls:
            epg_attr = ",".join(epg_urls)
            fh.write(f'#EXTM3U url-tvg="{epg_attr}" x-tvg-url="{epg_attr}"\n')
        else:
            fh.write("#EXTM3U\n")
        fh.write(f"# GENERATED: {now_iso()}\n")
        fh.write(f"# TITLE: {title}\n")
        fh.write(f"# SUBTITLE: {subtitle}\n")
        for epg_url in epg_urls:
            fh.write(f"# EPG: {epg_url}\n")
        for comment in extra_comments or []:
            fh.write(f"# {comment}\n")
        fh.write("\n")
        current_section = None
        for entry in entries:
            section = f"{entry.source_group} / {entry.source}"
            if section != current_section:
                fh.write(f"# === {section} ===\n")
                current_section = section
            for meta in entry.extra:
                if not meta.startswith("#EXTINF:"):
                    fh.write(f"{meta}\n")
            fh.write(render_extinf(entry, rich=rich_titles) + "\n")
            fh.write(entry.url + "\n\n")


_DISCOVER_CACHE_TTL = int(os.environ.get("IPTV_DISCOVER_CACHE_TTL", "86400"))
_DISCOVER_WORKERS = int(os.environ.get("IPTV_DISCOVER_WORKERS", "8"))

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


def _discover_extract_links(
    seed: SourceSpec,
    page: str,
    max_links: int,
    allowlist: list[str],
) -> tuple[set[str], int]:
    """Extrai URLs de playlist de uma página HTML."""
    found: set[str] = set()
    for match in DISCOVERY_RE.finditer(page):
        candidate = match.group(0).rstrip(').,;]}">')
        if candidate:
            found.add(candidate)
    for href in HREF_RE.findall(page):
        absolute = urljoin(seed.url, href)
        if re.search(r"\.(?:m3u8?|pls)(?:\?|$)", absolute, re.I):
            found.add(absolute)
    if len(found) > max_links:
        found = set(sorted(found)[:max_links])

    valid: set[str] = set()
    for url in found:
        parsed = urlparse(url)
        if not parsed.scheme.startswith("http"):
            continue
        if not host_allowed(parsed.netloc, allowlist):
            continue
        lowered = url.lower()
        if "/xxx.m3u" in lowered or "nsfw" in lowered:
            continue
        valid.add(url)
    return valid, len(found)


def discover_sources(max_links: int = 500, workers: int = _DISCOVER_WORKERS) -> dict:
    """Crawla seeds em paralelo, extrai URLs M3U e salva em `data/discovered/<data>/`."""
    today = today_str()
    out_dir = DISCOVERY_DIR / today
    cache_dir = DISCOVERY_DIR / "_cache"
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    allowlist = load_allowlist()
    seeds = load_seed_specs()
    workers = max(1, workers)
    feedback(
        f"discover: iniciando com {len(seeds)} seeds "
        f"workers={workers} cache_ttl={_DISCOVER_CACHE_TTL}s"
    )

    discovered: dict[str, SourceSpec] = {}
    manifest: list[dict[str, object]] = []

    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_discover_fetch_seed, seed, allowlist, out_dir, cache_dir): seed
            for seed in seeds
        }
        done_count = 0
        for fut in cf.as_completed(futures):
            done_count += 1
            seed, page, error = fut.result()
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
                manifest.append(
                    {
                        "seed": seed.name,
                        "url": seed.url,
                        "status": "fail",
                        "detail": error,
                        "found": 0,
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

    latest = DISCOVERY_DIR / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    (latest / "discovered_sources.txt").write_text(
        discovered_file.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    feedback(
        f"discover: concluido seeds={len(seeds)} descobertos={len(discovered)} "
        f"output={discovered_file}"
    )
    return {
        "today": today,
        "seeds": len(seeds),
        "discovered": len(discovered),
        "output": str(discovered_file),
    }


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

    error_marker = _looks_like_error_page(target) if ok and target.exists() else None
    if error_marker:
        target.unlink(missing_ok=True)
        ok = False
        detail = f"{detail} | rejeitado: conteudo parece pagina de erro (marcador: {error_marker!r})"
        size = 0

    entry: dict[str, object] = {
        "name": spec.name,
        "group": spec.group,
        "url": spec.url,
        "file": str(target),
        "status": "ok" if ok and size > 0 else "fail",
        "bytes": size,
        "detail": detail,
        "mode": spec.mode,
    }
    if ok and target.exists():
        with target.open("r", encoding="utf-8", errors="ignore") as fh:
            entry["lines"] = sum(1 for _ in fh)
    else:
        entry["lines"] = 0
    return entry


def fetch_sources(
    timeout: int = DEFAULT_FETCH_TIMEOUT,
    workers: int = DEFAULT_FETCH_WORKERS,
    progress_every: int = 25,
    limit: int = DEFAULT_FETCH_LIMIT,
) -> dict:
    """Download paralelo de todas as fontes configuradas → `data/raw/<data>/`."""
    today = today_str()
    out_dir = RAW_DIR / today
    report_dir = REPORTS_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    specs = load_all_fetch_specs()
    if limit > 0:
        specs = specs[:limit]
    manifest: list[dict[str, object] | None] = [None] * len(specs)
    ok_seen = 0
    fail_seen = 0
    total = len(specs)

    limiter = HostRateLimiter()
    feedback(
        f"fetch: total={total} workers={workers} timeout={timeout} "
        f"host_concurrency={DEFAULT_HOST_CONCURRENCY}"
    )
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_map = {
            pool.submit(fetch_one_source, spec, out_dir, timeout, limiter): (idx, spec)
            for idx, spec in enumerate(specs)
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
            if entry["status"] == "ok":
                ok_seen += 1
            else:
                fail_seen += 1
            if progress_every > 0 and (
                checked == 1 or checked % progress_every == 0 or checked == total
            ):
                pct = round((checked / max(1, total)) * 100, 2)
                feedback(
                    f"fetch: {checked}/{total} ({pct}%) ok={ok_seen} fail={fail_seen} last={entry['name']}"
                )

    complete_manifest = [item for item in manifest if item is not None]

    report_stem = "fetch" if limit <= 0 else f"fetch-limit-{limit}"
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

    return {
        "today": today,
        "total": len(complete_manifest),
        "ok": sum(1 for m in complete_manifest if m["status"] == "ok"),
        "fail": sum(1 for m in complete_manifest if m["status"] != "ok"),
        "workers": workers,
        "timeout": timeout,
        "limit": limit,
        "output": str(out_dir),
    }


def merge_playlists(input_root: Path | None = None) -> dict:
    """Consolida todos os arquivos de `data/raw/<data>/` em `playlists/current/master.m3u` com dedup por URL."""
    today = today_str()
    input_root = input_root or (RAW_DIR / today)
    out_dir = MERGED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)

    files = list(iter_playlist_files(input_root)) if input_root.exists() else []
    entries: list[Entry] = []
    seen: set[str] = set()
    file_stats: list[dict[str, object]] = []

    feedback(f"merge: {len(files)} arquivos em {input_root}")
    for i, file in enumerate(files, 1):
        source = SourceSpec(
            file.stem, str(file), file.parent.name, "raw download", "fetch"
        )
        parsed_count = 0
        kept = 0
        capped = False
        for entry in iter_playlist_file(
            file,
            source,
        ):
            if (
                DEFAULT_SOURCE_MAX_ENTRIES
                and parsed_count >= DEFAULT_SOURCE_MAX_ENTRIES
            ):
                capped = True
                break
            parsed_count += 1
            if entry.url in seen:
                continue
            seen.add(entry.url)
            entries.append(entry)
            kept += 1
        stat: dict[str, object] = {
            "file": str(file),
            "parsed": parsed_count,
            "kept": kept,
        }
        if capped:
            stat["capped_at"] = DEFAULT_SOURCE_MAX_ENTRIES
        file_stats.append(stat)
        if i == 1 or i % 100 == 0 or i == len(files):
            feedback(
                f"merge: {i}/{len(files)} arquivos processados, {len(entries)} entradas únicas"
            )

    entries.sort(key=lambda e: (e.source_group, e.source, e.title.lower(), e.url))
    master_current = CURRENT_DIR / "master.m3u"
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

    report = {
        "today": today,
        "files": len(files),
        "entries": len(entries),
        "source_files": file_stats,
        "output": str(master_current),
    }
    (report_dir := REPORTS_DIR / today).mkdir(parents=True, exist_ok=True)
    (report_dir / "merge.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (report_dir / "merged.tsv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(["source_group", "source", "title", "url"])
        for e in entries:
            writer.writerow([e.source_group, e.source, e.title, e.url])
    return report


def normalize_playlist(input_file: Path | None = None) -> dict:
    """Aplica filtros/regex, rejeita esquemas não-media e dedup; gera `normalized.m3u`."""
    today = today_str()
    input_file = input_file or (CURRENT_DIR / "master.m3u")
    if not input_file.exists():
        raise FileNotFoundError(f"playlist nao encontrada: {input_file}")

    patterns = load_filters()
    blocked_hosts = load_blocked_hosts()
    feedback(f"normalize: lendo {input_file}")
    entry_iter = iter_playlist_file(
        input_file,
        SourceSpec(input_file.stem, str(input_file), "current", "master", "merge"),
    )
    feedback("normalize: aplicando filtros em streaming...")
    seen: set[str] = set()
    normalized: list[Entry] = []
    total_in = 0
    dropped = 0
    dropped_blocked_host = 0
    _norm_milestone = 250_000

    for i, entry in enumerate(entry_iter, 1):
        total_in = i
        if not entry.url.startswith(
            ("http://", "https://", "rtmp://", "rtmps://", "rtp://", "udp://")
        ):
            dropped += 1
            continue
        host = (urlparse(entry.url).hostname or "").lower().strip(".")
        if (
            host
            and blocked_hosts
            and any(
                host == blocked or host.endswith(f".{blocked}")
                for blocked in blocked_hosts
            )
        ):
            dropped += 1
            dropped_blocked_host += 1
            continue
        text = "\n".join(
            [entry.url, entry.title, entry.raw_extinf, entry.source, entry.source_group]
        )
        if any(p.search(text) for p in patterns) or any(
            p.search(text) for p in BLOCK_PATTERNS
        ):
            dropped += 1
            continue
        if entry.url in seen:
            dropped += 1
            continue
        seen.add(entry.url)
        entry.attrs.setdefault("group-title", entry.source_group or "sem-grupo")
        entry.attrs.setdefault("tvg-name", entry.title)
        entry.extra = [
            m
            for m in entry.extra
            if m.startswith("#EXTVLCOPT") or m.startswith("#KODIPROP")
        ]
        normalized.append(entry)
        if i == _norm_milestone:
            feedback(
                f"normalize: {i:,} entradas processadas, mantidas={len(normalized):,} descartadas={dropped:,}"
            )
            _norm_milestone += 250_000

    feedback(
        f"normalize: {len(normalized):,} entradas mantidas, {dropped:,} descartadas "
        f"(blocked_hosts={dropped_blocked_host:,})"
    )
    normalized.sort(key=lambda e: (e.source_group, e.source, e.title.lower(), e.url))
    normalized_current = CURRENT_DIR / "normalized.m3u"
    out_dir = NORMALIZED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    write_playlist(
        normalized_current,
        normalized,
        "IPTV Normalized",
        "Lista organizada com nomes ricos e filtros aplicados",
        rich_titles=True,
    )
    write_playlist(
        out_dir / "normalized.m3u",
        normalized,
        "IPTV Normalized",
        "Lista organizada com nomes ricos e filtros aplicados",
        rich_titles=True,
        extra_comments=[f"INPUT: {input_file}", f"DROPPED: {dropped}"],
    )

    report = {
        "today": today,
        "input": str(input_file),
        "output": str(normalized_current),
        "entries_in": total_in,
        "entries_out": len(normalized),
        "dropped": dropped,
        "dropped_blocked_host": dropped_blocked_host,
        "blocked_hosts_count": len(blocked_hosts),
        "unique_urls": len(seen),
    }
    report_dir = REPORTS_DIR / today
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "normalize.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def validate_stream(
    url: str,
    timeout: int,
    user_agent: str,
    *,
    auth: str | None = None,
    limiter: HostRateLimiter | None = None,
) -> tuple[bool, str]:
    """Testa um stream com preflight HTTP rápido e validação ativa; retorna `(ok, detalhe_falha)`."""
    clean_url, url_auth = extract_auth(url)
    effective_auth = auth or url_auth
    parsed = urlparse(clean_url)
    scheme = parsed.scheme.lower()

    ctx = limiter.borrow(clean_url) if limiter else contextlib.nullcontext()
    with ctx:
        curl = shutil.which("curl")
        preflight_code: str | None = None
        if curl and DEFAULT_HTTP_PREFLIGHT and scheme in {"http", "https"}:
            preflight_timeout = max(
                1, min(timeout, DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE)
            )
            pre_cmd = [
                curl,
                "-L",
                "-sS",
                "--max-time",
                str(preflight_timeout),
                "--connect-timeout",
                str(min(3, preflight_timeout)),
                "-A",
                user_agent,
            ]
            if effective_auth:
                pre_cmd += ["-H", f"Authorization: {effective_auth}"]
            pre_cmd += ["-o", "/dev/null", "-w", "%{http_code}", clean_url]
            try:
                pre = subprocess.run(
                    pre_cmd,
                    capture_output=True,
                    text=True,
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
            # ffmpeg não suporta Authorization header diretamente; usa -headers
            headers_opt = []
            if effective_auth:
                headers_opt = ["-headers", f"Authorization: {effective_auth}\r\n"]
            # sob SOCKS/Tor, envelopa em torsocks para tunelar sem vazar o IP real
            # (ffmpeg não fala SOCKS nativamente); --isolate-user isola o DNS também.
            prefix = (
                [_TORSOCKS_BIN, "--isolate"]
                if USE_TORSOCKS_FOR_FFMPEG and _TORSOCKS_BIN
                else []
            )
            try:
                proc = subprocess.run(
                    [
                        *prefix,
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-user_agent",
                        user_agent,
                        *headers_opt,
                        "-i",
                        clean_url,
                        "-t",
                        "2",
                        "-f",
                        "null",
                        "-",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                detail = (
                    (proc.stderr or proc.stdout or "ok").strip().replace("\n", " | ")
                )
                return proc.returncode == 0, detail[:500]
            except subprocess.TimeoutExpired:
                return False, "timeout"

        if curl:
            if preflight_code is not None:
                return True, f"http={preflight_code}"
            cmd = [
                curl,
                "-L",
                "-sS",
                "--max-time",
                str(timeout),
                "-A",
                user_agent,
            ]
            if effective_auth:
                cmd += ["-H", f"Authorization: {effective_auth}"]
            cmd += ["-o", "/dev/null", "-w", "%{http_code}", clean_url]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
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
            headers = {"User-Agent": user_agent}
            if effective_auth:
                headers["Authorization"] = effective_auth
            request = Request(clean_url, headers=headers)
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
) -> tuple[bool, str, float]:
    """Wrapper de `validate_stream` que mede latência de parede em ms (P4-FEAT-019).

    Mantém `validate_stream` com assinatura/retorno `(ok, detail)` intactos para
    não quebrar mocks e chamadas existentes; aqui apenas cronometramos a chamada.
    `time.monotonic()` é usado por ser imune a ajustes do relógio de parede.
    """
    start = time.monotonic()
    ok, detail = validate_stream(url, timeout, user_agent, auth=auth, limiter=limiter)
    latency_ms = round((time.monotonic() - start) * 1000.0, 2)
    return ok, detail, latency_ms


_ALERT_DROP_THRESHOLD = float(os.environ.get("IPTV_ALERT_DROP_PCT", "30"))
_ALERT_MIN_ENTRIES = int(os.environ.get("IPTV_ALERT_MIN_ENTRIES", "50"))
_ALERT_HISTORY_DAYS = 7


def _compute_validation_baseline(today: str, source_ranking: list[dict]) -> None:
    """Compara resultados de hoje com baseline histórico e emite alertas se necessário."""
    if not source_ranking:
        return

    # Taxa de sucesso global desta rodada
    total_checked = sum(r["total"] for r in source_ranking)
    if total_checked < _ALERT_MIN_ENTRIES:
        return
    total_valid = sum(r["valid"] for r in source_ranking)
    current_rate = (total_valid / total_checked) * 100

    # Coleta histórico dos últimos N dias (excluindo hoje)
    historical_rates: list[float] = []
    from datetime import date, timedelta

    base_date = date.fromisoformat(today)
    for delta in range(1, _ALERT_HISTORY_DAYS + 1):
        day = (base_date - timedelta(days=delta)).isoformat()
        path = REPORTS_DIR / day / "validation.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            checked = data.get("total_checked", 0)
            valid = data.get("valid", 0)
            if checked >= _ALERT_MIN_ENTRIES:
                historical_rates.append((valid / checked) * 100)
        except (OSError, json.JSONDecodeError, ZeroDivisionError):
            continue

    if len(historical_rates) < 2:
        return

    baseline = sum(historical_rates) / len(historical_rates)
    drop = baseline - current_rate
    if drop >= _ALERT_DROP_THRESHOLD:
        feedback(
            f"ALERTA: taxa de sucesso caiu {drop:.1f}pp em relacao ao baseline "
            f"(hoje={current_rate:.1f}% baseline={baseline:.1f}% "
            f"historico={len(historical_rates)} dias threshold={_ALERT_DROP_THRESHOLD}pp)",
            level="error",
        )
        # Alertas por fonte: queda acima do threshold com volume mínimo
        for row in source_ranking:
            if row["total"] < max(10, _ALERT_MIN_ENTRIES // 5):
                continue
            src_rate = row["success_rate"]
            src_drop = baseline - src_rate
            if src_drop >= _ALERT_DROP_THRESHOLD * 1.5:
                feedback(
                    f"ALERTA fonte={row['source']!r} success_rate={src_rate:.1f}% "
                    f"(queda estimada de {src_drop:.1f}pp vs baseline global)",
                    level="error",
                )
    elif drop >= _ALERT_DROP_THRESHOLD * 0.6:
        feedback(
            f"AVISO: taxa de sucesso {drop:.1f}pp abaixo do baseline "
            f"(hoje={current_rate:.1f}% baseline={baseline:.1f}%)",
            level="warn",
        )


def validate_playlist(
    input_file: Path | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    workers: int = DEFAULT_WORKERS,
    limit: int = DEFAULT_VALIDATION_LIMIT,
    progress_every: int = 50,
    use_cache: bool = True,
) -> dict:
    """Valida streams em paralelo com cache SQLite e rate limiter; gera `functional.m3u` e `report.html`."""
    today = today_str()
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
            feedback(
                f"validate: cache SQLite ativo path={VALIDATION_CACHE_PATH} "
                f"ttl_valid={DEFAULT_CACHE_TTL_VALID}s ttl_invalid={DEFAULT_CACHE_TTL_INVALID}s"
            )
        except RuntimeError as exc:
            feedback(f"validate: cache desativado; {exc}", level="error")
            cache = None
    else:
        cache = None
        feedback("validate: cache desativado por parametro")
    limiter = HostRateLimiter()

    # Separar entradas com resultado em cache das que precisam ser testadas
    results: list[tuple[Entry, bool, str]] = []
    to_test: list[Entry] = []
    source_richness: dict[str, float] = {}
    # P4-FEAT-019: latência observada por URL (ms), p/ análise de QoS.
    latency_map: dict[str, float] = {}
    cache_hits = 0
    cache_lookup_failed = False
    total_entries = 0
    for i, entry in enumerate(entries, 1):
        if limit > 0 and i > limit:
            break
        total_entries = i
        richness = min(10.0, len(entry.attrs) * 0.5 + len(entry.extra) * 0.2)
        source_richness[entry.source] = max(
            source_richness.get(entry.source, 0.0), richness
        )
        cached = None
        if cache is not None:
            try:
                cached = cache.get(entry.url)
            except RuntimeError as exc:
                if not cache_lookup_failed:
                    feedback(
                        f"validate: erro lendo cache; seguindo sem cache. {exc}",
                        level="error",
                    )
                    cache_lookup_failed = True
                cache = None
        if cached is not None:
            ok, detail = cached
            results.append((entry, ok, f"[cache] {detail}"))
            cache_hits += 1
            if cache is not None:
                try:
                    cached_latency = cache.get_latency(entry.url)
                except RuntimeError:
                    cached_latency = None
                if cached_latency is not None:
                    latency_map[entry.url] = cached_latency
        else:
            to_test.append(entry)
        if i % 2000 == 0:
            feedback(
                f"validate: cache lookup {i}/{total_entries} ({cache_hits} hits até agora)..."
            )

    feedback(
        f"validate: cache_hits={cache_hits}/{total_entries} pendentes_para_teste={len(to_test)}"
    )

    host_prefilter_skipped = 0
    host_prefilter_hosts: list[dict[str, Any]] = []
    if to_test and DEFAULT_HOST_PREFILTER:
        by_host: dict[str, list[Entry]] = {}
        for entry in to_test:
            host = urlparse(entry.url).hostname
            if not host:
                continue
            by_host.setdefault(host, []).append(entry)

        blocked_hosts: dict[str, float] = {}
        probe_timeout = max(1, min(timeout, DEFAULT_HOST_PREFILTER_TIMEOUT))
        sample_size_default = max(1, DEFAULT_HOST_PREFILTER_SAMPLE)
        sample_size_large = max(
            sample_size_default, DEFAULT_HOST_PREFILTER_SAMPLE_LARGE
        )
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
            sample_ok = 0
            for sample_entry in host_entries[:sample_size]:
                ok, _ = validate_stream(
                    sample_entry.url,
                    probe_timeout,
                    USER_AGENT,
                    limiter=limiter,
                )
                if ok:
                    sample_ok += 1
            success_pct = (sample_ok / sample_size) * 100
            host_prefilter_hosts.append(
                {
                    "host": host,
                    "sample_size": sample_size,
                    "sample_success": sample_ok,
                    "sample_success_pct": round(success_pct, 2),
                    "entries": len(host_entries),
                }
            )
            if success_pct < DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT:
                blocked_hosts[host] = success_pct
                feedback(
                    f"validate: host-prefilter host={host} "
                    f"sample_success={success_pct:.2f}% "
                    f"(sample={sample_size} total={len(host_entries)}) -> pulando host",
                    level="warn",
                )

        if blocked_hosts:
            remaining: list[Entry] = []
            for entry in to_test:
                host = urlparse(entry.url).hostname or ""
                if host in blocked_hosts:
                    host_prefilter_skipped += 1
                    results.append(
                        (
                            entry,
                            False,
                            f"[host-prefilter] host={host} sample_success={blocked_hosts[host]:.2f}%",
                        )
                    )
                else:
                    remaining.append(entry)
            to_test = remaining
            feedback(
                f"validate: host-prefilter removeu {host_prefilter_skipped} URLs "
                f"de {len(blocked_hosts)} host(s) com baixa saude",
                level="warn",
            )

    valid_seen = sum(1 for _, ok, _ in results if ok)
    checked_so_far = len(results)

    active_tests = len(to_test)
    active_done = 0
    max_inflight = max(1, max(1, workers) * max(1, DEFAULT_VALIDATION_INFLIGHT_FACTOR))
    max_inflight = min(max_inflight, active_tests) if active_tests else 0
    if active_tests > 0:
        feedback(
            f"validate: iniciando {active_tests} testes ativos "
            f"(workers={workers} timeout={timeout}s max_inflight={max_inflight})"
        )
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        pending_iter = iter(to_test)
        future_map: dict[cf.Future[tuple[bool, str, float]], Entry] = {}

        def submit_next() -> bool:
            try:
                next_entry = next(pending_iter)
            except StopIteration:
                return False
            future_map[
                pool.submit(
                    validate_stream_timed,
                    next_entry.url,
                    timeout,
                    USER_AGENT,
                    limiter=limiter,
                )
            ] = next_entry
            return True

        for _ in range(max_inflight):
            submit_next()

        while future_map:
            done, _pending = cf.wait(
                future_map,
                return_when=cf.FIRST_COMPLETED,
            )
            for fut in done:
                entry = future_map.pop(fut)
                submit_next()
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
                if cache is not None:
                    try:
                        cache.set(entry.url, ok, detail, latency_ms)
                    except RuntimeError as exc:
                        feedback(
                            f"validate: erro gravando cache; seguindo sem cache. {exc}",
                            level="error",
                        )
                        cache = None
                if ok:
                    valid_seen += 1
                results.append((entry, ok, detail))
                checked_so_far += 1
                active_done += 1
                if progress_every > 0 and (
                    active_done == 1
                    or active_done % progress_every == 0
                    or active_done == active_tests
                ):
                    pct = round((checked_so_far / max(1, total_entries)) * 100, 2)
                    feedback(
                        f"validate: {checked_so_far}/{total_entries} ({pct}%) "
                        f"valid={valid_seen} invalid={checked_so_far - valid_seen} "
                        f"[ativos {active_done}/{active_tests}]"
                    )
    to_test.clear()

    results.sort(
        key=lambda item: (
            item[0].source_group,
            item[0].source,
            item[0].title.lower(),
            item[0].url,
        )
    )
    valid = [entry for entry, ok, _ in results if ok]
    invalid_samples: list[str] = []
    invalid_count = 0
    failure_reasons: dict[str, int] = {}
    for entry, ok, detail in results:
        if ok:
            continue
        invalid_count += 1
        if len(invalid_samples) < 50:
            invalid_samples.append(entry.url)
        reason = detail.split("|", 1)[0].strip()[:120] or "sem detalhe"
        failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
    top_failures = sorted(
        failure_reasons.items(), key=lambda item: (-item[1], item[0])
    )[:10]
    # Taxa "efetiva": exclui URLs descartadas em bloco por host-prefilter (nunca
    # testadas individualmente) do denominador, para nao distorcer a taxa de
    # sucesso quando um unico host morto domina o volume total.
    tested_total = len(results) - host_prefilter_skipped
    tested_success_rate = (
        round((len(valid) / tested_total) * 100, 2) if tested_total > 0 else 0.0
    )
    raw_success_rate = round((len(valid) / max(1, len(results))) * 100, 2)

    feedback(
        f"validate: concluido total={len(results)} valid={len(valid)} "
        f"invalid={invalid_count} cache_hits={cache_hits}"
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

    source_total: dict[str, int] = {}
    source_ok: dict[str, int] = {}
    source_score: dict[str, float] = {}
    for entry, ok, _ in results:
        source_total[entry.source] = source_total.get(entry.source, 0) + 1
        if ok:
            source_ok[entry.source] = source_ok.get(entry.source, 0) + 1

    for source, total_count in source_total.items():
        ok_count = source_ok.get(source, 0)
        richness = source_richness.get(source, 0.0)
        source_score[source] = round(
            (ok_count / max(1, total_count)) * 100 + richness,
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
        key=lambda kv: (-source_ok.get(kv[0], 0) / max(1, kv[1]), -kv[1], kv[0]),
    ):
        valid_count = source_ok.get(source, 0)
        failure_count = total - valid_count
        success = round((valid_count / total) * 100, 2) if total else 0.0
        ranking_rows.append(
            {
                "source": source,
                "total": total,
                "valid": valid_count,
                "invalid": failure_count,
                "success_rate": success,
                "score": source_score.get(source, 0.0),
            }
        )

    report = {
        "today": today,
        "input": str(input_file),
        "output": str(validated_current),
        "total_checked": len(results),
        "valid": len(valid),
        "invalid": invalid_count,
        "cache_hits": cache_hits,
        "cache_ttl": DEFAULT_CACHE_TTL,
        "cache_ttl_valid": DEFAULT_CACHE_TTL_VALID,
        "cache_ttl_invalid": DEFAULT_CACHE_TTL_INVALID,
        "timeout": timeout,
        "workers": workers,
        "max_inflight": max_inflight,
        "validation_inflight_factor": DEFAULT_VALIDATION_INFLIGHT_FACTOR,
        "http_preflight_enabled": DEFAULT_HTTP_PREFLIGHT,
        "http_preflight_timeout": DEFAULT_HTTP_PREFLIGHT_TIMEOUT_EFFECTIVE,
        "http_preflight_timeout_base": DEFAULT_HTTP_PREFLIGHT_TIMEOUT,
        "socks_proxy": is_socks_proxy_configured(),
        "active_probe": DEFAULT_ACTIVE_PROBE,
        "ffmpeg_via_torsocks": USE_TORSOCKS_FOR_FFMPEG and DEFAULT_ACTIVE_PROBE,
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
        "invalid_samples": invalid_samples,
        "top_failures": [
            {"detail": detail, "count": count} for detail, count in top_failures
        ],
    }
    report_dir = REPORTS_DIR / today
    report_dir.mkdir(parents=True, exist_ok=True)
    with (report_dir / "ranking.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["source", "total", "valid", "invalid", "success_rate", "score"]
        )
        for row in ranking_rows:
            writer.writerow(
                [
                    row["source"],
                    row["total"],
                    row["valid"],
                    row["invalid"],
                    row["success_rate"],
                    row["score"],
                ]
            )

    _compute_validation_baseline(today, ranking_rows)

    # P4-FEAT-019: análise de QoS por stream (latência + histórico) e clustering
    # em tiers. Isolada em iptv_qos para manter validate_playlist focado.
    qos_summary: dict[str, Any] = {}
    try:
        import iptv_qos

        qos_summary = iptv_qos.build_qos_report(
            today=today,
            results=results,
            latency_map=latency_map,
            reports_dir=REPORTS_DIR,
        )
        iptv_qos.write_qos_report(qos_summary, today, REPORTS_DIR)
        qos_playlist = iptv_qos.write_qos_playlist(
            qos_summary,
            results,
            CURRENT_DIR / "qos_best.m3u",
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
        iptv_predictive.write_prediction_report(predictions_summary, today, REPORTS_DIR)
        at_risk_playlist = iptv_predictive.write_at_risk_playlist(
            predictions_summary,
            results,
            CURRENT_DIR / "at_risk.m3u",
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
        iptv_live.write_live_guide_report(live_guide_summary, today, REPORTS_DIR)
        live_playlist = iptv_live.write_live_playlist(
            live_guide_summary,
            results,
            CURRENT_DIR / "live.m3u",
        )
        report["live_playlist"] = str(live_playlist)
        feedback(
            f"validate: live_guide streams={live_guide_summary.get('live_count', 0)} "
            f"channels={live_guide_summary.get('channels', 0)}"
        )
    except Exception as exc:
        feedback(f"validate: guia live falhou (ignorando): {exc}", level="warn")
    report["live_guide"] = live_guide_summary

    report_html = render_validation_report_html(report, report_dir)
    report["report_html"] = str(report_html)
    (report_dir / "validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def render_validation_report_html(report: dict, report_dir: Path) -> Path:
    """Gera relatório HTML visual de validação em report_dir/report.html."""
    today = report.get("today", today_str())
    total = max(1, report.get("total_checked", 1))
    valid = report.get("valid", 0)
    invalid = report.get("invalid", 0)
    cache_hits = report.get("cache_hits", 0)
    success_pct = round((valid / total) * 100, 1)
    color_pct = (
        "#34d399"
        if success_pct >= 70
        else ("#fbbf24" if success_pct >= 40 else "#fb7185")
    )
    ranking = report.get("source_ranking", [])
    top_failures = report.get("top_failures", [])
    invalid_samples = report.get("invalid_samples", [])
    host_prefilter_skipped = report.get("host_prefilter_skipped", 0)
    tested_success_rate = report.get("tested_success_rate")

    effective_rate_card = ""
    if host_prefilter_skipped:
        eff_pct = (
            tested_success_rate if tested_success_rate is not None else success_pct
        )
        eff_color = (
            "#34d399" if eff_pct >= 70 else ("#fbbf24" if eff_pct >= 40 else "#fb7185")
        )
        effective_rate_card = (
            f'<div class="card"><div class="val" style="color:{eff_color}">{eff_pct}%</div>'
            f'<div class="lbl">taxa efetiva (excl. {host_prefilter_skipped:,} prefiltrados)</div></div>'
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
            f"<td class='num' style='color:#34d399'>{row.get('valid', 0)}</td>"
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

    cache_note = f" ({cache_hits} do cache)" if cache_hits else ""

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
  <div class="card"><div class="val">{total:,}</div><div class="lbl">verificados{esc(cache_note)}</div></div>
  <div class="card"><div class="val" style="color:#34d399">{valid:,}</div><div class="lbl">válidos</div></div>
  <div class="card"><div class="val" style="color:#fb7185">{invalid:,}</div><div class="lbl">inválidos</div></div>
  <div class="card"><div class="val" style="color:{color_pct}">{success_pct}%</div><div class="lbl">taxa de sucesso (bruta)</div></div>
  {effective_rate_card}
  <div class="card"><div class="val" style="color:#8b949e">{cache_hits:,}</div><div class="lbl">cache hits</div></div>
</div>

<h2>Ranking por fonte ({len(ranking)} fontes)</h2>
<table>
<thead><tr><th>Fonte</th><th class="num">Total</th><th class="num">Válidos</th><th class="num">Inválidos</th><th class="num">Taxa</th></tr></thead>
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
    path = REPORTS_DIR / date / "validation.json"
    if not path.exists():
        raise FileNotFoundError(f"validation.json nao encontrado para {date}: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def compare_validations(date_a: str, date_b: str) -> dict:
    """Compara dois relatórios de validação e retorna diff estruturado."""
    a = _load_validation(date_a)
    b = _load_validation(date_b)

    def pct(r: dict) -> float:
        total = max(1, r.get("total_checked", 1))
        return round((r.get("valid", 0) / total) * 100, 2)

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


def build_profiles() -> dict:
    """Gera recortes temáticos de `functional.m3u` conforme `config/profiles.json`."""
    today = today_str()
    profiles = load_profiles()
    PROFILE_CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    out_dir = ARCHIVE_DIR / today / "profiles"
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest: list[dict[str, Any]] = []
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

        entries = parse_playlist_file(
            input_file,
            SourceSpec(input_file.stem, str(input_file), "profile", slug, "profile"),
        )
        matched = []
        for entry in entries:
            if not profile_matches(entry, profile):
                continue
            entry.extra = [
                item
                for item in entry.extra
                if item.startswith("#EXTVLCOPT") or item.startswith("#KODIPROP")
            ]
            matched.append(entry)
        max_entries = int(profile.get("max_entries", 0) or 0)
        if max_entries > 0:
            matched = matched[:max_entries]

        title = str(profile.get("title", slug))
        description = str(
            profile.get("description", "Playlist personalizada gerada pelo workspace")
        )
        current_path = PROFILE_CURRENT_DIR / f"{slug}.m3u"
        archive_path = out_dir / f"{slug}.m3u"
        write_playlist(current_path, matched, title, description, rich_titles=True)
        write_playlist(
            archive_path,
            matched,
            title,
            description,
            rich_titles=True,
            extra_comments=[f"PROFILE: {slug}", f"INPUT: {input_file}"],
        )
        manifest.append(
            {
                "slug": slug,
                "title": title,
                "description": description,
                "input": str(input_file),
                "entries": len(matched),
                "output": str(current_path),
            }
        )

    report = {
        "today": today,
        "profiles": manifest,
        "output_dir": str(PROFILE_CURRENT_DIR),
        "count": len(manifest),
    }
    (REPORTS_DIR / today).mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / today / "profiles.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def build_stats() -> dict:
    """Agrega métricas de todos os relatórios do dia para o `latest.json` do dashboard."""
    today = today_str()
    fetch_path = REPORTS_DIR / today / "fetch.json"
    merge_path = REPORTS_DIR / today / "merge.json"
    normalize_path = REPORTS_DIR / today / "normalize.json"
    validation_path = REPORTS_DIR / today / "validation.json"
    profiles_path = REPORTS_DIR / today / "profiles.json"
    qos_path = REPORTS_DIR / today / "qos.json"
    predictions_path = REPORTS_DIR / today / "predictions.json"
    live_guide_path = REPORTS_DIR / today / "live_guide.json"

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
    }
    qos_tiers = stats["qos"].get("tiers", {}) if isinstance(stats["qos"], dict) else {}
    qos_recommendations = (
        stats["qos"].get("recommendations", [])
        if isinstance(stats["qos"], dict)
        else []
    )
    live_guide = stats["live_guide"] if isinstance(stats["live_guide"], dict) else {}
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
        "checked_entries": stats["validation"].get("total_checked", 0),
        "profiles_total": len(stats["profiles"].get("profiles", [])),
        "qos_recommendations": len(qos_recommendations),
        "qos_excellent": int(qos_tiers.get("excellent", 0) or 0),
        "predicted_high_risk": int(prediction_tiers.get("high", 0) or 0),
        "predicted_at_risk": len(prediction_at_risk),
        "live_streams": int(live_guide.get("live_count", 0) or 0),
        "live_channels": int(live_guide.get("channels", 0) or 0),
        "live_programs_now": live_programs_now,
    }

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
            if v:
                total = v.get("total_checked", 0)
                valid = v.get("valid", 0)
                history.append(
                    {
                        "date": d.name,
                        "success_rate": round(valid / total * 100, 1) if total else 0,
                        "valid": valid,
                        "total": total,
                        "merged": m.get("entries", 0),
                    }
                )
    stats["history"] = history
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
    # Limit parse for safety when library_path is a large file (normalized/master)
    _library_parse_limit = 0 if library_label == "functional.m3u" else 30_000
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
            max_entries=_library_parse_limit,
        )
        if library_path.exists()
        else []
    )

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
        "workspace": str(ROOT),
        "library": {
            "path": str(library_path),
            "label": library_label,
            "entries": len(entries),
        },
        "metrics": metrics,
        "validation": validation,
        "profiles": enriched_profiles,
        "ranking": ranking[:30],
        "fetch": fetch_rows[:50],
        "qos": stats.get("qos", {}),
        "predictions": stats.get("predictions", {}),
        "live_guide": stats.get("live_guide", {}),
        "entries": entries_to_cards(entries, limit=len(entries)),
    }
    payload_json = json.dumps(payload, ensure_ascii=False)
    payload_b64 = base64.b64encode(payload_json.encode("utf-8")).decode("ascii")

    checked = max(1, validation.get("total_checked", 1))
    success_pct = round((validation.get("valid", 0) / checked) * 100, 2)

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

    replacements = {
        "__STYLES_HREF__": "styles.css",
        "__APP_HREF__": "app.js",
        "__WORKSPACE__": html.escape(str(ROOT)),
        "__GENERATED_AT__": html.escape(now_iso()),
        "__LIBRARY_LABEL__": html.escape(library_label),
        "__LIBRARY_PATH__": html.escape(str(library_path)),
        "__LIBRARY_ENTRIES__": f"{len(entries):,}".replace(",", "."),
        "__PROFILES_TOTAL__": str(metrics.get("profiles_total", 0)),
        "__METRIC_SOURCES__": str(metrics.get("sources_total", 0)),
        "__METRIC_MERGED__": str(metrics.get("merged_entries", 0)),
        "__METRIC_VALIDATED__": str(metrics.get("validated_entries", 0)),
        "__METRIC_SUCCESS__": str(success_pct),
        "__PAYLOAD_B64__": payload_b64,
    }
    for token, value in replacements.items():
        template = template.replace(token, value)

    out_path.write_text(template, encoding="utf-8")
    (DASHBOARD_DIR / "latest.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out_path


def archive_outputs(today: str | None = None) -> dict:
    """Copia saídas correntes (master, normalized, functional, profiles) para `playlists/archive/<data>/`."""
    today = today or today_str()
    dest = ARCHIVE_DIR / today
    dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in ["master.m3u", "normalized.m3u", "functional.m3u"]:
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


def daily_refresh() -> dict:
    """Executa o pipeline completo em sequência: discover → fetch → merge → normalize → validate → profiles → dashboard → archive."""
    report: dict[str, Any] = {
        "discover": discover_sources(),
        "fetch": fetch_sources(),
        "merge": merge_playlists(),
        "normalize": normalize_playlist(),
        "validate": validate_playlist(),
        "profiles": build_profiles(),
    }
    stats = build_stats()
    report["stats"] = stats
    report["dashboard"] = str(render_dashboard(stats))
    report["archive"] = archive_outputs()
    (REPORTS_DIR / today_str()).mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / today_str() / "daily.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Streamworks pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)
    preset_names = "|".join(VALIDATION_PRESETS)
    preset_help = (
        f"aplica preset de workers/timeout ({preset_names}); "
        "sobrescreve --workers e --timeout se especificado"
    )

    p = sub.add_parser("discover", help="descobre novas fontes M3U a partir dos seeds")
    p.add_argument("--max-links", type=int, default=500)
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
    p.set_defaults(
        func=lambda args: (
            normalize_playlist(Path(args.input).expanduser())
            if args.input
            else normalize_playlist()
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

    p = sub.add_parser("stats", help="mostra estatísticas em JSON")
    p.set_defaults(func=lambda args: build_stats())

    p = sub.add_parser("dashboard", help="gera o dashboard HTML local")
    p.set_defaults(func=lambda args: render_dashboard(build_stats()))

    p = sub.add_parser("compare", help="compara dois relatórios de validação")
    p.add_argument("--date-a", required=True, metavar="YYYY-MM-DD")
    p.add_argument("--date-b", required=True, metavar="YYYY-MM-DD")
    p.set_defaults(func=lambda args: compare_validations(args.date_a, args.date_b))

    p = sub.add_parser("daily", help="executa o fluxo completo diário")
    p.set_defaults(func=lambda args: daily_refresh())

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
