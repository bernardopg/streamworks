"""A forma pública de uma URL e a volta do valor gravado (CFG-00)."""

from __future__ import annotations

import pytest
from public_url import (
    INVALID,
    MaskedUrlError,
    public_field,
    public_lines,
    public_text,
    public_url,
    restore_field,
    restore_lines,
)


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://a.test/x/lista.m3u", "https://a.test/x/lista.m3u"),
        ("http://u:p@a.test:8080/x", "http://***@a.test:8080/x"),
        ("http://u@a.test/x", "http://***@a.test/x"),
        # O pipeline aceita ``?`` e ``#`` na senha: tudo antes da ``@`` some.
        ("http://u:p?q#r@a.test/x", "http://***@a.test/x"),
        (
            "https://a.test/x?pass=1&qualquer=2",
            "https://a.test/x?pass=***&qualquer=***",
        ),
        (
            "https://a.test/x?a=1;b=2&vazio=&&k=v=w",
            "https://a.test/x?a=***&vazio=&&k=***",
        ),
        ("https://a.test/x?soovalor", "https://a.test/x?***"),
        ("https://a.test/x#mac=1", "https://a.test/x#***"),
        ("https://a.test/x?", "https://a.test/x?"),
        (" https://a.test/x?k=com espaço ", " https://a.test/x?k=***"),
        ("/caminho/local", INVALID),
        ("", INVALID),
    ],
)
def test_public_url(url: str, shown: str) -> None:
    assert public_url(url) == shown
    if shown != INVALID:
        assert public_url(shown) == shown


def test_text_and_fields() -> None:
    assert public_text("veja https://u:p@a.test/x?k=1, ou a=b") == (
        "veja https://***@a.test/x?k=*** ou a=b"
    )
    assert public_field("nota a=b") == "nota a=b"
    assert public_field("https://a.test/?k=um dois") == "https://a.test/?k=***"


def test_a_field_returns_only_when_untouched() -> None:
    saved = "https://u:p@a.test/x?pass=1"
    assert restore_field(" https://***@a.test/x?pass=*** ", saved) == saved
    assert restore_field("https://novo.test/x", saved) == "https://novo.test/x"
    assert restore_field("*** sem endereço", saved) == "*** sem endereço"
    for value, stored in (
        ("https://***@outro.test/x?pass=***", saved),
        ("https://***@a.test/x?pass=***&mais=1", saved),
        ("https://***@a.test/x?pass=***", None),
    ):
        with pytest.raises(MaskedUrlError, match="endereço completo"):
            restore_field(value, stored)


SAVED = """# Fontes
a|https://h.test/l.m3u?pass=da-a|g|nota
b|https://h.test/l.m3u?pass=da-b|g|
# c|http://u:p@c.test/l|g|desligada\r
aberta|https://livre.test/l|g|a=b
"""


def test_lines_round_trip_with_moves_renames_and_notes() -> None:
    shown = public_lines(SAVED)
    assert "da-a" not in shown and "u:p" not in shown
    assert "aberta|https://livre.test/l|g|a=b\n" in shown and "\r\n" in shown
    assert restore_lines(shown, SAVED) == SAVED
    # Ordem trocada, uma apagada, uma com nota nova e uma religada.
    first, a, b, c, free = shown.splitlines(keepends=True)
    edited = first + b + a.replace("nota", "outra") + c.lstrip("# ") + free
    restored = restore_lines(edited, SAVED)
    assert "b|https://h.test/l.m3u?pass=da-b|g|\n" in restored
    assert "a|https://h.test/l.m3u?pass=da-a|g|outra\n" in restored
    assert "\nc|http://u:p@c.test/l|g|desligada\r\n" in restored
    assert "da-a" not in restore_lines(first + b, SAVED)
    # Renomear vale quando só uma entrada tem aquela forma.
    assert "novo|http://u:p@c.test/l|" in restore_lines(c.replace("# c", "novo"), SAVED)


@pytest.mark.parametrize(
    "line",
    [
        # Duas entradas com a mesma forma e um nome que não é de nenhuma.
        "novo|https://h.test/l.m3u?pass=***|g|",
        "a|https://h.test/outra.m3u?pass=***|g|",
        "nova|https://***@desconhecido.test/l|g|",
    ],
)
def test_lines_refuse_what_they_cannot_prove(line: str) -> None:
    with pytest.raises(MaskedUrlError, match="linha 2: escreva o endereço completo"):
        restore_lines(f"# topo\n{line}\n", SAVED)


def test_repeated_name_needs_every_copy() -> None:
    saved = "x|https://h.test/?k=1|g\nx|https://h.test/?k=2|g\n"
    shown = public_lines(saved)
    assert restore_lines(shown, saved) == saved
    with pytest.raises(MaskedUrlError):
        restore_lines(shown.splitlines(keepends=True)[0], saved)
    same = "x|https://h.test/?k=1|g\nx|https://h.test/?k=1|g\n"
    one = public_lines(same).splitlines(keepends=True)[0]
    assert restore_lines(one * 3, same) == same.splitlines(keepends=True)[0] * 3


def test_source_reference_keeps_identity_and_is_stable() -> None:
    from iptv_catalog import source_url_ref

    one, two = (source_url_ref(f"https://a.test/l?pass={n}") for n in ("um", "dois"))
    assert one != two and one.startswith("https://a.test/l?pass=***#source-ref=")
    # O cache de ingestão devolve a referência que recebeu.
    assert source_url_ref(one) == one
    assert source_url_ref("https://A.test/l") == "https://a.test/l"
    assert source_url_ref("/raw/a.m3u") == INVALID
