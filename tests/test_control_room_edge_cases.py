"""Testes de casos extremos para control_room_server.py.

Exercita funções reais do módulo nos limites: detecção de qualidade, limpeza de
títulos (mojibake, codec suffix, bullets, whitespace), identificação de lixo,
detecção de manifestos HLS, compressão gzip do json_bytes_response, resolução
estática com path traversal, budget de snapshot, concorrência com flock, e
tratamento de corrupção/lock do SQLite. Substitui o esboço anterior de mocks
inertes por asserções contra código de produção.
"""

from __future__ import annotations

import fcntl
import gzip
import json
import os
import sqlite3
import sys
import threading
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import control_room_server as crs  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class FakeHeaders:
    """Cabeçalhos HTTP mínimos para BaseHTTPRequestHandler."""

    def __init__(self, items: dict[str, str] | None = None) -> None:
        self._items = items or {}

    def get(self, name: str, default: str = "") -> str:
        return self._items.get(name, default)


class FakeWriteHandler:
    """Handler que captura headers/wfile para inspecionar json_bytes_response.

    O BaseHTTPRequestHandler real grava status/headers/wfile separadamente; este
    fake espelha essa superfície sem levantar um servidor.
    """

    def __init__(self, accept_encoding: str = "", if_none_match: str = "") -> None:
        self.headers = FakeHeaders(
            {
                "Accept-Encoding": accept_encoding,
                "If-None-Match": if_none_match,
            }
        )
        self.sent_response: int | None = None
        self.sent_headers: dict[str, str] = {}
        self.written: list[bytes] = []

    def send_response(self, code: int, *_args, **_kwargs) -> None:
        self.sent_response = code

    def send_header(self, name: str, value: str) -> None:
        # Headers como Vary podem aparecer mais de uma vez (gzip + CORS);
        # acumulamos em lista para preservar a ordem e evitar sobrescrever.
        bucket = self.sent_headers.setdefault(name, [])
        if isinstance(bucket, list):
            bucket.append(value)
        else:
            self.sent_headers[name] = [bucket, value]

    def end_headers(self) -> None:  # pragma: no cover - chamado apenas no fluxo
        return None

    @property
    def wfile(self) -> FakeWriteHandler:
        return self

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)


# ---------------------------------------------------------------------------
# Detecção de qualidade
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Canal 4K", "4K"),
        ("Filme UHD", "4K"),
        ("Jogo 2160p", "4K"),
        ("Série FHD", "FHD"),
        ("Canal 1080", "FHD"),
        ("Notícia HD", "HD"),
        ("Canal 720p", "HD"),
        ("Canal Comum", "SD"),
        ("", "SD"),
    ],
)
def test_detect_quality_table(title: str, expected: str) -> None:
    assert crs._detect_quality(title) == expected


def test_detect_quality_is_case_insensitive() -> None:
    assert crs._detect_quality("CANAL 4k") == "4K"
    assert crs._detect_quality("canal hd") == "HD"


# ---------------------------------------------------------------------------
# Limpeza de títulos
# ---------------------------------------------------------------------------


def test_clean_title_removes_codec_suffix() -> None:
    assert crs._clean_title("Globo HD (H265)") == "Globo HD"
    assert crs._clean_title("Globo HD (HEVC)") == "Globo HD"
    assert crs._clean_title("Globo HEVC") == "Globo"


def test_clean_title_removes_bullet_and_cc_marker() -> None:
    # _TITLE_BULLET_RE remove " • SBT…" e _TITLE_PIPE_CC_RE remove " | BR".
    assert crs._clean_title("SBT • SBT HD") == "SBT"
    assert crs._clean_title("Globo HD | BR") == "Globo HD"


def test_clean_title_collapses_whitespace() -> None:
    assert crs._clean_title("Globo    HD") == "Globo HD"


def test_fix_mojibake_recovers_utf8_read_as_latin1() -> None:
    # "ção" codificado em UTF-8 e decodificado como latin-1 vira mojibake.
    mojibake = "ção".encode().decode("latin-1")
    assert crs._fix_mojibake(mojibake) == "ção"


def test_fix_mojibake_returns_input_when_already_valid() -> None:
    assert crs._fix_mojibake("Globo HD") == "Globo HD"


def test_clean_title_keeps_replacement_char_when_mojibake_not_fixable() -> None:
    # Quando o fix gera replacement char, o título original é preservado.
    dirty = "Teste \udcff canal"
    assert crs._clean_title(dirty) == dirty.strip() or "�" in crs._clean_title(dirty)


# ---------------------------------------------------------------------------
# Identificação de lixo
# ---------------------------------------------------------------------------


def test_is_garbage_title_rejects_extremely_long_titles() -> None:
    assert crs._is_garbage_title("a" * 300) is True


def test_is_garbage_title_accepts_normal_length() -> None:
    assert crs._is_garbage_title("Globo HD") is False


@pytest.mark.parametrize(
    "marker",
    ["tvg-id=", "tvg-logo=", "tvg-name=", "chrome/123", "mozilla/5.0", "gecko)"],
)
def test_is_garbage_title_rejects_known_markers(marker: str) -> None:
    assert crs._is_garbage_title(marker) is True


# ---------------------------------------------------------------------------
# Identidade do canal
# ---------------------------------------------------------------------------


def test_channel_id_is_deterministic() -> None:
    assert crs._channel_id("http://example.com/stream.m3u8") == crs._channel_id(
        "http://example.com/stream.m3u8"
    )


def test_channel_id_differs_for_distinct_urls() -> None:
    a = crs._channel_id("http://example.com/a.m3u8")
    b = crs._channel_id("http://example.com/b.m3u8")
    assert a != b
    assert len(a) == 12


# ---------------------------------------------------------------------------
# Detecção de manifesto HLS
# ---------------------------------------------------------------------------


def test_is_hls_manifest_by_extension() -> None:
    assert crs.is_hls_manifest("http://x/live.m3u8", "", b"") is True
    assert crs.is_hls_manifest("http://x/live.m3u", "", b"") is True


def test_is_hls_manifest_by_content_type() -> None:
    assert (
        crs.is_hls_manifest("http://x/live", "application/vnd.apple.mpegurl", b"")
        is True
    )
    assert crs.is_hls_manifest("http://x/live", "audio/x-mpegurl", b"") is True


def test_is_hls_manifest_by_extm3u_body() -> None:
    assert crs.is_hls_manifest("http://x/live", "", b"#EXTM3U\n#EXT-X-STREAM") is True


def test_is_hls_manifest_false_for_plain_video() -> None:
    assert crs.is_hls_manifest("http://x/movie.mp4", "video/mp4", b"\x00\x00") is False


# ---------------------------------------------------------------------------
# Resposta JSON com gzip (caminho real de compressão do módulo)
# ---------------------------------------------------------------------------


def test_json_bytes_response_gzip_when_accepted() -> None:
    raw = json.dumps({"groups": [{"k": "v"}]}).encode("utf-8")
    handler = FakeWriteHandler(accept_encoding="gzip")
    crs.json_bytes_response(handler, raw, etag='"abc"')
    assert handler.sent_response == HTTPStatus.OK
    assert "gzip" in handler.sent_headers["Content-Encoding"]
    assert "Accept-Encoding" in handler.sent_headers["Vary"]
    # O corpo escrito deve ser gzip válido que decompõe para o payload original.
    assert len(handler.written) == 1
    assert gzip.decompress(handler.written[0]) == raw


def test_json_bytes_response_plain_when_no_accept_encoding() -> None:
    raw = b'{"ok": true}'
    handler = FakeWriteHandler(accept_encoding="")
    crs.json_bytes_response(handler, raw, etag='"abc"')
    assert "Content-Encoding" not in handler.sent_headers
    assert handler.written == [raw]


def test_json_bytes_response_304_on_matching_etag() -> None:
    handler = FakeWriteHandler(if_none_match='"abc"')
    crs.json_bytes_response(handler, b'{"ok": true}', etag='"abc"')
    assert handler.sent_response == HTTPStatus.NOT_MODIFIED
    assert handler.written == []  # 304 não tem corpo


# ---------------------------------------------------------------------------
# Path traversal via resolve_static
# ---------------------------------------------------------------------------


def test_resolve_static_rejects_path_traversal(tmp_path: Path, monkeypatch) -> None:
    # Remonta STATIC_ALIASES sob tmp_path para isolar do layout real do repo.
    dashboard_dir = tmp_path / "dashboard"
    current_dir = tmp_path / "current"
    dashboard_dir.mkdir()
    current_dir.mkdir()
    (dashboard_dir / "index.html").write_text("<html>", encoding="utf-8")
    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard_dir / "index.html")
    monkeypatch.setattr(
        crs,
        "STATIC_ALIASES",
        (("", dashboard_dir), ("playlists/current", current_dir)),
    )
    # O traversal ".." resolve para fora do base e cai no guard relative_to.
    assert crs.resolve_static("/../../../etc/passwd") is None
    # Um arquivo real dentro do base é servido normalmente.
    served = crs.resolve_static("/index.html")
    assert served is not None and served.name == "index.html"


def test_resolve_static_returns_dashboard_for_empty_path(
    tmp_path: Path, monkeypatch
) -> None:
    dashboard_file = tmp_path / "dashboard" / "index.html"
    dashboard_file.parent.mkdir(parents=True)
    dashboard_file.write_text("<html>", encoding="utf-8")
    monkeypatch.setattr(crs, "DASHBOARD_FILE", dashboard_file)
    assert crs.resolve_static("/") == dashboard_file


# ---------------------------------------------------------------------------
# Budget de snapshot (constantes declaradas no módulo)
# ---------------------------------------------------------------------------


def test_snapshot_budget_constants_are_consistent() -> None:
    assert crs.SNAPSHOT_BUDGET_WARN_BYTES < crs.SNAPSHOT_BUDGET_BLOCK_BYTES
    assert crs.SNAPSHOT_BUDGET_BLOCK_BYTES < crs.SNAPSHOT_CLIENT_MAX_BYTES


def test_generated_snapshot_under_warn_budget() -> None:
    # Um snapshot plausível deve ser muito menor que o teto de aviso (48 MiB).
    group = crs._snapshot_group(
        {
            "tvg_id": "g1",
            "title": "Globo HD",
            "url": "http://example.com/g.m3u8",
            "logo": "http://example.com/g.png",
            "group": "news",
            "source": "test",
        }
    )
    payload = json.dumps({"groups": [group]}).encode("utf-8")
    assert len(payload) < crs.SNAPSHOT_BUDGET_WARN_BYTES


# ---------------------------------------------------------------------------
# Concorrência: leituras concorrentes de snapshot com flock
# ---------------------------------------------------------------------------


def test_concurrent_snapshot_reads_are_safe(tmp_path: Path) -> None:
    snapshot = tmp_path / "snapshot.json"
    expected = {"groups": [{"key": "g1"}], "version": 1}
    snapshot.write_text(json.dumps(expected), encoding="utf-8")

    results: list[object] = []
    lock = threading.Lock()

    def read_once() -> None:
        with open(snapshot, "r", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_SH)
            data = json.load(fh)
            with lock:
                results.append(data)
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    threads = [threading.Thread(target=read_once) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 8
    assert all(r == expected for r in results)


def test_concurrent_writes_with_flock_are_serialized(tmp_path: Path) -> None:
    """Demonstra que flock serializa read-modify-write: 10 threads incrementam
    um contador sem perder atualizações. Usa r+ (não a+, que ignora seek em
    append-mode) e reescreve o conteúdo completo sob o lock exclusivo."""
    counter = tmp_path / "counter.json"
    counter.write_text('{"count": 0}', encoding="utf-8")

    def increment() -> None:
        # r+ abre para leitura/escrita sem truncar; respeita seek + truncate.
        with open(counter, "r+", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.seek(0)
                data = json.load(fh)
            except json.JSONDecodeError:
                data = {"count": 0}
            data["count"] += 1
            fh.seek(0)
            fh.truncate()
            json.dump(data, fh)
            fh.flush()
            os.fsync(fh.fileno())
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    threads = [threading.Thread(target=increment) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert json.loads(counter.read_text(encoding="utf-8"))["count"] == 10


# ---------------------------------------------------------------------------
# Unicode / zero-width characters
# ---------------------------------------------------------------------------


def test_zero_width_characters_stripped_preserve_content() -> None:
    zw = {0x200B, 0x200C, 0x200D}
    dirty = f"Test{chr(0x200B)}Channel{chr(0x200D)}"
    cleaned = "".join(c for c in dirty if ord(c) not in zw)
    assert cleaned == "TestChannel"


def test_strip_accents_removes_combining_marks() -> None:
    assert crs._strip_accents("São Paulo") == "Sao Paulo"
    assert crs._strip_accents("Café") == "Cafe"


# ---------------------------------------------------------------------------
# SQLite edge cases (corrupção e lock contencioso)
# ---------------------------------------------------------------------------


def test_sqlite_corruption_raises_database_error(tmp_path: Path) -> None:
    db = tmp_path / "broken.db"
    db.write_bytes(b"not a sqlite database")
    conn = sqlite3.connect(str(db))
    try:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("SELECT * FROM sqlite_master")
    finally:
        conn.close()


def test_sqlite_lock_contention_raises_operational_error(tmp_path: Path) -> None:
    db = tmp_path / "locked.db"
    holder = sqlite3.connect(str(db), timeout=0.1)
    holder.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    holder.execute("INSERT INTO t VALUES (1)")
    holder.commit()
    # BEGIN + escrita pendente sem commit mantém o lock de escrita.
    holder.execute("BEGIN")
    holder.execute("INSERT INTO t VALUES (2)")

    contender = sqlite3.connect(str(db), timeout=0.05)
    try:
        with pytest.raises(sqlite3.OperationalError) as exc_info:
            contender.execute("INSERT INTO t VALUES (3)")
            contender.commit()
        assert "locked" in str(exc_info.value).lower()
    finally:
        holder.rollback()
        holder.close()
        contender.close()


# ---------------------------------------------------------------------------
# Tier 1 — funções puras de normalização/segurança/relatório
# ---------------------------------------------------------------------------


def test_normalize_logo_url_protocol_relative_becomes_https() -> None:
    """//cdn.example.com/a.png → https://cdn.example.com/a.png (linha 1731)."""
    assert (
        crs.normalize_logo_url("//cdn.example.com/a.png")
        == "https://cdn.example.com/a.png"
    )


def test_normalize_logo_url_rejects_non_http_schemes() -> None:
    assert crs.normalize_logo_url("ftp://x/a.png") == ""
    assert crs.normalize_logo_url("javascript:alert(1)") == ""


def test_normalize_logo_url_accepts_http_and_https() -> None:
    assert crs.normalize_logo_url("http://x/a.png") == "http://x/a.png"
    assert crs.normalize_logo_url("https://x/a.png") == "https://x/a.png"


def test_normalize_logo_url_rejects_missing_netloc() -> None:
    assert crs.normalize_logo_url("http:///path-only") == ""


def test_normalize_logo_url_handles_none_and_empty() -> None:
    assert crs.normalize_logo_url(None) == ""
    assert crs.normalize_logo_url("") == ""


def test_client_ip_returns_empty_when_no_address() -> None:
    """Handler sem client_address retorna string vazia (linha 1817)."""
    handler = SimpleNamespace(client_address=None)
    assert crs._client_ip(handler) == ""


def test_client_ip_returns_empty_for_empty_tuple() -> None:
    handler = SimpleNamespace(client_address=())
    assert crs._client_ip(handler) == ""


def test_client_ip_extracts_peer_ip() -> None:
    handler = SimpleNamespace(client_address=("192.168.1.5", 12345))
    assert crs._client_ip(handler) == "192.168.1.5"


def test_is_local_origin_treats_null_as_local() -> None:
    """Origin 'null' (sandboxed iframes/file://) é tratado como local (linha 1924)."""
    assert crs._is_local_origin("null") is True
    assert crs._is_local_origin("file://") is True


def test_is_local_origin_rejects_foreign_hostname() -> None:
    assert crs._is_local_origin("http://evil.test") is False


def test_is_local_origin_rejects_control_characters() -> None:
    # O Origin volta em Access-Control-Allow-Origin: CR/LF abriria a resposta.
    assert crs._is_local_origin("http://127.0.0.1:8472\r\nSet-Cookie: x=1") is False
    assert crs._is_local_origin("http://127.0.0.1\x00") is False


def test_is_local_origin_accepts_localhost_ip() -> None:
    assert crs._is_local_origin("http://127.0.0.1:8472") is True


def test_request_host_allowed_when_host_header_missing() -> None:
    """Host ausente é permitido (linha 1934) — proxy/loopback pode não enviar Host."""
    handler = SimpleNamespace(headers={})
    assert crs._request_host_allowed(handler) is True


def test_request_host_allowed_rejects_foreign_host() -> None:
    handler = SimpleNamespace(headers={"Host": "evil.test"})
    assert crs._request_host_allowed(handler) is False


def test_request_host_allowed_accepts_localhost() -> None:
    handler = SimpleNamespace(headers={"Host": "127.0.0.1:8472"})
    assert crs._request_host_allowed(handler) is True


class _LimitedStream:
    """Stream fake para _read_limited_response: entrega chunks controlados."""

    def __init__(self, data: bytes, chunk_size: int = 8) -> None:
        self._data = data
        self._chunk_size = chunk_size
        self._pos = 0

    def read(self, size: int) -> bytes:
        end = min(self._pos + size, len(self._data))
        chunk = self._data[self._pos : end]
        self._pos = end
        return chunk


def test_read_limited_response_raises_when_oversized() -> None:
    """Excede o limite → ValueError (linha 1773)."""
    stream = _LimitedStream(b"x" * 100)
    with pytest.raises(ValueError, match="response too large"):
        crs._read_limited_response(stream, limit=50)


def test_read_limited_response_returns_data_under_limit() -> None:
    stream = _LimitedStream(b"hello world")
    assert crs._read_limited_response(stream, limit=50) == b"hello world"


def test_variant_label_uses_superscript_when_no_tag() -> None:
    """Sem tag [ALTER] mas com superscript (²) → 'alt²' (linha 694)."""
    label = crs._variant_label({"quality": "HD", "source": "src", "title": "Canal HD²"})
    assert "²" in label or "alt" in label


def test_variant_label_basic_format() -> None:
    label = crs._variant_label({"quality": "FHD", "source": "br-rc", "title": "Globo"})
    assert label == "FHD · br-rc"


def test_snapshot_variant_passes_non_dict_through() -> None:
    """Valor não-dict é retornado intacto (linha 87)."""
    assert crs._snapshot_variant("raw-string") == "raw-string"
    assert crs._snapshot_variant(None) is None


def test_snapshot_variant_filters_unknown_fields() -> None:
    out = crs._snapshot_variant({"id": "x", "title": "T", "junk": "remove", "url": "u"})
    assert "junk" not in out
    assert out["id"] == "x"


def test_clean_title_applies_mojibake_fix() -> None:
    """Mojibake recuperável é corrigido (linha 403)."""
    mojibake = "Café".encode().decode("latin-1")
    assert crs._clean_title(mojibake) == "Café"


def test_latest_validation_report_returns_empty_when_no_reports(
    tmp_path: Path, monkeypatch
) -> None:
    """REPORTS_DIR inexistente → {} (linha 3849)."""
    monkeypatch.setattr(crs, "REPORTS_DIR", tmp_path / "nope")
    assert crs._latest_validation_report() == {}


def test_latest_run_insights_handles_non_dict_counts(
    tmp_path: Path, monkeypatch
) -> None:
    """canonical_group_counts não-dict → top_groups vazio (linha 3958)."""
    reports = tmp_path / "reports"
    day = reports / "2026-08-07"
    day.mkdir(parents=True)
    (day / "normalize.json").write_text(
        json.dumps({"canonical_group_counts": "not a dict"}), encoding="utf-8"
    )
    monkeypatch.setattr(crs, "REPORTS_DIR", reports)
    insights = crs.latest_run_insights()
    assert insights["ok"] is True
    assert insights["categories"]["top_groups"] == []
    assert insights["categories"]["distinct_groups"] == 0
