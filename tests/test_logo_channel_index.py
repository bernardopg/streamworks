"""Índice de logos por canal do iptv-org: cache, ETag, fallback e poda."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.error import HTTPError

import pytest

import iptv_logo


class SilentHTTPError(HTTPError):
    """HTTPError que não emite ResourceWarning no __del__ (Python 3.14+).

    HTTPError herda de tempfile._TemporaryFileWrapper, cujo __del__ fecha
    o fp implicitamente e emite ResourceWarning se não foi fechado explicitamente.
    Como o código de produção captura a exceção mas não chama close(), o warning
    ocorre na coleta de lixo. Esta subclasse silencia o warning.
    """

    def __del__(self) -> None:
        pass


SCHEMA = iptv_logo._CHANNEL_LOGO_CACHE_SCHEMA
RECORD = {
    "channel": "Globo.br",
    "url": "https://logo.example/globo.png",
    "width": 512,
    "height": 512,
    "in_use": True,
}


class Response:
    def __init__(self, body: object, etag: str = "") -> None:
        self.body = json.dumps(body).encode()
        self.headers = {"ETag": etag} if etag else {}

    def read(self) -> bytes:
        return self.body

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _write_cache(path: Path, *, fetched_at: int, etag: str = "") -> None:
    path.write_text(
        json.dumps(
            {
                "schema": SCHEMA,
                "fetched_at": fetched_at,
                "etag": etag,
                "records": [RECORD],
            }
        ),
        encoding="utf-8",
    )


def _http_error(code: int):
    def _raise(*_args: object, **_kwargs: object) -> Any:
        raise SilentHTTPError("https://iptv-org.test", code, "err", {}, None)  # type: ignore[arg-type]

    return _raise


@pytest.mark.parametrize(
    "content",
    [
        "{nao-json",
        "[]",
        json.dumps({"schema": "outro", "records": []}),
        json.dumps({"schema": SCHEMA, "records": "x"}),
        json.dumps({"schema": SCHEMA, "records": [1]}),
    ],
)
def test_read_channel_logo_cache_rejects_invalid_payloads(
    tmp_path: Path, content: str
) -> None:
    path = tmp_path / "cache.json"
    assert iptv_logo._read_channel_logo_cache(path) is None
    path.write_text(content, encoding="utf-8")
    assert iptv_logo._read_channel_logo_cache(path) is None


def test_fresh_cache_skips_network(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "cache.json"
    _write_cache(path, fetched_at=int(iptv_logo.time.time()), etag="e1")
    monkeypatch.setattr(iptv_logo, "urlopen", _http_error(500))

    index = iptv_logo.load_channel_logo_index(path)

    assert (index.source, index.etag) == ("cache", "e1")
    assert index.lookup("Globo.br@HD") == RECORD["url"]


def test_remote_fetch_sends_etag_and_rewrites_cache(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "cache.json"
    _write_cache(path, fetched_at=0, etag="velho")
    sent: dict[str, str] = {}

    def fetch(request, timeout):
        sent.update(dict(request.header_items()), timeout=timeout)
        body = [RECORD, {"channel": "", "url": "x"}, "lixo"]
        return Response(body, etag="novo")

    monkeypatch.setattr(iptv_logo, "urlopen", fetch)

    index = iptv_logo.load_channel_logo_index(path, timeout_seconds=0)

    assert sent["If-none-match"] == "velho"
    assert sent["timeout"] == 1
    assert (index.source, index.etag, index.entries) == ("remote", "novo", 1)
    cached = json.loads(path.read_text(encoding="utf-8"))
    assert cached["etag"] == "novo"
    assert cached["records"] == [RECORD]


def test_not_modified_revalidates_cache(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "cache.json"
    _write_cache(path, fetched_at=0, etag="e1")
    monkeypatch.setattr(iptv_logo, "urlopen", _http_error(304))

    index = iptv_logo.load_channel_logo_index(path)

    assert (index.source, index.entries) == ("revalidated", 1)
    assert json.loads(path.read_text(encoding="utf-8"))["fetched_at"] > 0


@pytest.mark.parametrize(
    ("fetch", "error"),
    [
        (lambda *_a, **_k: Response([]), "ValueError"),
        (lambda *_a, **_k: Response([{"channel": "x"}]), "ValueError"),
        (_http_error(503), "HTTPError:503"),
    ],
)
def test_failures_fall_back_to_stale_cache_or_empty(
    tmp_path: Path, monkeypatch, fetch, error: str
) -> None:
    path = tmp_path / "cache.json"
    monkeypatch.setattr(iptv_logo, "urlopen", fetch)

    empty = iptv_logo.load_channel_logo_index(path)
    assert (empty.entries, empty.error) == (0, error)

    _write_cache(path, fetched_at=0)
    stale = iptv_logo.load_channel_logo_index(path)
    assert (stale.source, stale.entries, stale.error) == ("stale", 1, error)


def test_not_modified_without_cache_is_an_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(iptv_logo, "urlopen", _http_error(304))
    index = iptv_logo.load_channel_logo_index(tmp_path / "cache.json")
    assert (index.entries, index.error) == (0, "HTTPError:304")


def _cache_pair(directory: Path, name: str, size: int, mtime: int) -> Path:
    body = directory / f"{name}.bin"
    body.write_bytes(b"x" * size)
    body.with_suffix(".json").write_text("{}", encoding="utf-8")
    os.utime(body, (mtime, mtime))
    return body


def test_prune_logo_cache_removes_oldest_pairs_until_budget(tmp_path: Path) -> None:
    old = _cache_pair(tmp_path, "old", 60, 1)
    mid = _cache_pair(tmp_path, "mid", 60, 2)
    new = _cache_pair(tmp_path, "new", 60, 3)

    assert iptv_logo._prune_logo_cache(tmp_path, 130) == 1

    assert not old.exists() and not old.with_suffix(".json").exists()
    assert mid.exists() and new.exists()


def test_prune_logo_cache_ignores_disabled_or_missing_cache(tmp_path: Path) -> None:
    assert iptv_logo._prune_logo_cache(None, 10) == 0
    assert iptv_logo._prune_logo_cache(tmp_path, 0) == 0
    assert iptv_logo._prune_logo_cache(tmp_path / "nada", 10) == 0


def test_prune_logo_cache_survives_filesystem_errors(
    tmp_path: Path, monkeypatch
) -> None:
    _cache_pair(tmp_path, "a", 60, 1)
    _cache_pair(tmp_path, "b", 60, 2)
    real_unlink = Path.unlink

    def flaky_unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == "a.bin":
            raise PermissionError("somente leitura")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)
    assert iptv_logo._prune_logo_cache(tmp_path, 10) == 1

    def broken_stat(self: Path, **_kwargs: object) -> os.stat_result:
        raise OSError("disco sumiu")

    monkeypatch.setattr(Path, "stat", broken_stat)
    monkeypatch.setattr(Path, "exists", lambda self: True)
    assert iptv_logo._prune_logo_cache(tmp_path, 10) == 0
