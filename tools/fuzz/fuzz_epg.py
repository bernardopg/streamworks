#!/usr/bin/env python3
"""Fuzzing do parser de guia XMLTV (Atheris/libFuzzer).

Os guias de ``config/epgs.txt`` são XML de terceiros, com dezenas de MB. O
parser roda em streaming no servidor do Hub e não pode levantar nada além de
``ParseError`` (XML malformado, que o chamador trata como guia ruim), nem
devolver programa fora da janela pedida, com fim antes do início ou com título
maior que o limite.

Uso local (Python 3.12 ou mais novo):

    python tools/fuzz/fuzz_epg.py -max_total_time=60 tools/fuzz/corpus/epg

Um crash grava ``crash-<hash>``; reproduza com
``python tools/fuzz/fuzz_epg.py crash-<hash>``.
"""

from __future__ import annotations

import io
import math
import sys
from pathlib import Path
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape, quoteattr

import atheris

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

with atheris.instrument_imports():
    import hub_guide


def _check_programmes(found: dict, start: float, end: float) -> None:
    for channel, programmes in found.items():
        assert isinstance(channel, str) and channel == channel.strip().lower()
        for item in programmes:
            assert item.stop > item.start, item
            assert item.stop >= start and item.start <= end, item
            assert item.title and len(item.title) <= hub_guide.TITLE_LIMIT
            assert len(item.description) <= hub_guide.DESCRIPTION_LIMIT


def _document(provider: atheris.FuzzedDataProvider) -> bytes:
    """Guia bem formado com campos do fuzzer: chega ao filtro e às datas."""
    parts = ["<tv>"]
    for _ in range(provider.ConsumeIntInRange(1, 4)):
        channel = provider.ConsumeUnicodeNoSurrogates(24)
        name = provider.ConsumeUnicodeNoSurrogates(24)
        parts.append(
            f"<channel id={quoteattr(channel)}>"
            f"<display-name>{escape(name)}</display-name></channel>"
        )
        parts.append(
            f"<programme channel={quoteattr(channel)}"
            f" start={quoteattr(provider.ConsumeUnicodeNoSurrogates(24))}"
            f" stop={quoteattr(provider.ConsumeUnicodeNoSurrogates(24))}>"
            f"<title>{escape(provider.ConsumeUnicodeNoSurrogates(300))}</title>"
            f"<desc>{escape(provider.ConsumeUnicodeNoSurrogates(64))}</desc>"
            "</programme>"
        )
    parts.append("</tv>")
    # Caractere de controle não é XML válido: o ParseError é o esperado.
    return "".join(parts).encode("utf-8", errors="surrogatepass")


def fuzz_one(data: bytes) -> None:
    provider = atheris.FuzzedDataProvider(data)
    choice = provider.ConsumeIntInRange(0, 2)
    if choice == 0:
        text = provider.ConsumeUnicodeNoSurrogates(64)
        moment = hub_guide.parse_xmltv_time(text)
        assert moment is None or math.isfinite(moment), moment
        key = hub_guide.guide_key(text)
        assert key == "" or (key.isascii() and key.isalnum()), key
        return
    start = float(provider.ConsumeIntInRange(0, 4_000_000_000))
    end = start + provider.ConsumeIntInRange(0, 10_000_000)
    wanted = None if provider.ConsumeBool() else {"canal.br"}
    body = _document(provider) if choice == 1 else provider.ConsumeBytes(8192)
    aliases: dict[str, str] = {}
    try:
        found = hub_guide.parse_xmltv(
            io.BytesIO(body),
            wanted,
            window_start=start,
            window_end=end,
            wanted_keys={"canalbr"},
            aliases=aliases,
        )
    except ParseError:
        return
    _check_programmes(found, start, end)
    assert set(aliases.values()) <= set(found), aliases


def main() -> None:
    atheris.Setup(sys.argv, fuzz_one)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
