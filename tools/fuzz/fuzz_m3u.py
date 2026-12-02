#!/usr/bin/env python3
"""Fuzzing dos parsers de M3U e de fontes (Atheris/libFuzzer).

Tudo o que o pipeline baixa é texto de terceiros: listas M3U, linhas
``#EXTINF``, headers de playback embutidos na URL e nomes de canal. Estes
parsers nunca podem levantar exceção nem deixar passar CR/LF para um header
HTTP, seja qual for a entrada.

Uso local (Python 3.12 ou mais novo, por causa das wheels do Atheris):

    python -m pip install --require-hashes -r .github/ci-tools/requirements-fuzz.txt
    python tools/fuzz/fuzz_m3u.py -max_total_time=60 tools/fuzz/corpus/m3u

Um crash grava ``crash-<hash>`` no diretório atual; reproduza com
``python tools/fuzz/fuzz_m3u.py crash-<hash>``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import atheris

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

with atheris.instrument_imports():
    import iptv_pipeline
    import iptv_playback_headers
    import iptv_slug

_SLUG_ALPHABET = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


def _check_headers(headers: dict[str, str]) -> None:
    for name, value in headers.items():
        assert name and value, (name, value)
        assert len(value) <= 2048, name
        for char in name + value:
            assert ord(char) >= 32 and ord(char) != 127, (name, value)


def fuzz_one(data: bytes) -> None:
    provider = atheris.FuzzedDataProvider(data)
    choice = provider.ConsumeIntInRange(0, 3)
    text = provider.ConsumeUnicodeNoSurrogates(4096)

    if choice == 0:
        attrs, title = iptv_pipeline.parse_extinf(text)
        assert isinstance(title, str)
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in attrs.items())
        # O formato real sempre começa por "#EXTINF:"; cobre também esse caminho.
        iptv_pipeline.parse_extinf("#EXTINF:" + text)
    elif choice == 1:
        spec = iptv_pipeline.parse_source_line(text)
        if spec is not None:
            assert spec.name and spec.url, spec
    elif choice == 2:
        clean, extra = iptv_playback_headers.split_playback_url(text)
        assert isinstance(clean, str)
        _check_headers(iptv_playback_headers.playback_headers(extra))
        _check_headers(iptv_playback_headers.playback_headers(text.split("\n")))
    else:
        slug = iptv_slug.logo_slug(text)
        assert set(slug) <= _SLUG_ALPHABET, slug
        assert not slug.startswith("-") and not slug.endswith("-"), slug
        iptv_pipeline.slugify(text)


def main() -> None:
    atheris.Setup(sys.argv, fuzz_one)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
