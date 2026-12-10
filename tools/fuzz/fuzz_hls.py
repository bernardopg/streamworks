#!/usr/bin/env python3
"""Fuzzing do relay HLS e da validação de URL do Control Room (Atheris).

O proxy ``/hls-proxy`` reescreve manifestos HLS de terceiros e só busca URL
que está na allowlist; ``/api/play`` só entrega ao mpv URL de stream. Os
invariantes:

- toda linha de mídia do manifesto reescrito aponta para ``/hls-proxy`` e todo
  ``URI="…"`` também (``data:`` fica como está); o número de linhas não muda;
- a allowlist dinâmica só guarda URL http(s) com host;
- ``validate_playable_url`` devolve só URL sem caractere de controle e com um
  dos esquemas do mpv; o resto é ``ValueError``.

Uso local (Python 3.12 ou mais novo):

    python tools/fuzz/fuzz_hls.py -max_total_time=60 tools/fuzz/corpus/hls
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import atheris

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

with atheris.instrument_imports():
    import control_room_server as crs

PROXY_PREFIX = "/hls-proxy?url="


def _relay() -> crs.HlsRelay:
    relay = crs.HlsRelay()
    # Sem playlist em disco: a allowlist estática fica vazia.
    relay.refresh = lambda: None  # type: ignore[method-assign]
    return relay


def _http(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _check_rewrite(relay: crs.HlsRelay, raw: bytes, base: str) -> None:
    text = raw.decode("utf-8", errors="replace")
    out = relay.rewrite_manifest(raw, base).decode("utf-8")
    lines = out.splitlines()
    # Manifesto vazio sai como uma linha em branco; o resto mantém a contagem.
    expected = len(text.splitlines()) or 1
    assert len(lines) == expected, (len(lines), expected)
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            assert stripped.startswith(PROXY_PREFIX), stripped
            # O alvo volta íntegro do parâmetro, sem nada além da URL.
            assert "&" not in stripped[len(PROXY_PREFIX) :], stripped
        for match in crs.URI_ATTR_RE.finditer(line):
            uri = match.group(1)
            assert uri.startswith((PROXY_PREFIX, "data:")), uri
            if uri.startswith(PROXY_PREFIX):
                assert '"' not in unquote(uri[len(PROXY_PREFIX) :]), uri
    assert all(_http(url) for url in relay.dynamic_urls), relay.dynamic_urls


def fuzz_one(data: bytes) -> None:
    provider = atheris.FuzzedDataProvider(data)
    choice = provider.ConsumeIntInRange(0, 2)
    if choice == 0:
        base = provider.ConsumeUnicodeNoSurrogates(128)
        if provider.ConsumeBool():
            base = "https://cdn.test/live/" + base
        relay = _relay()
        _check_rewrite(relay, provider.ConsumeBytes(8192), base)
    elif choice == 1:
        relay = _relay()
        url = provider.ConsumeUnicodeNoSurrogates(512)
        if provider.ConsumeBool():
            relay.remember(url)
        if relay.is_allowed(url):
            assert _http(url.strip()), url
    else:
        url = provider.ConsumeUnicodeNoSurrogates(512)
        try:
            value = crs.validate_playable_url(url)
        except ValueError:
            return
        assert value == url.strip()
        assert not any(ord(c) < 0x20 or ord(c) == 0x7F for c in value), value
        parsed = urlparse(value)
        assert parsed.scheme.lower() in crs.MPV_PLAYABLE_SCHEMES and parsed.netloc


def main() -> None:
    atheris.Setup(sys.argv, fuzz_one)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
