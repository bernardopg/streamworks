"""A forma pública de uma URL e a volta do valor gravado (CFG-00)."""

from __future__ import annotations

import time

import pytest
from public_url import (
    INVALID,
    MaskedUrlError,
    holds_mask,
    public_field,
    public_lines,
    public_url,
    restore_field,
    restore_lines,
)


S = "SENTINELA"


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://a.test/x/lista.m3u", "https://a.test/x/lista.m3u"),
        ("http://a.test:8080", "http://a.test:8080"),
        ("https://[2001:db8::1]:8443/x", "https://[2001:db8::1]:8443/x"),
        ("https://a.test/@canal/x", "https://a.test/@canal/x"),
        ("https://a.test/x?", "https://a.test/x?"),
        ("https://a.test/x?&&", "https://a.test/x?&&"),
        # usuário e senha
        (f"http://u:{S}@a.test:8080/x", "http://***@a.test:8080/x"),
        (f"http://{S}@a.test/x", "http://***@a.test/x"),
        (f"http://u:{S}@[::1]:80/x?k={S}", "http://***@[::1]:80/x?k=***"),
        (f"http://u:p@{S}@a.test/x", "http://***@a.test/x"),
        (f"http://u%3A{S}%40a.test/x", "http://***@a.test/x"),
        (f"http://u%253A{S}%2540a.test/x", "http://***@a.test/x"),
        (f"http://u:{S}?q#r@a.test/x", "http://u:***?***#***"),
        ("http://u:123?q@a.test/x", "http://u:***?***"),
        (f"http://a.test:{S}/x", "http://a.test:***/x"),
        (f"http://%53{S}/x", "http://***/x"),
        # a autoridade acaba antes da consulta e do fragmento
        (f"https://a.test?pass=x@{S}", "https://a.test?pass=***"),
        (f"https://a.test#x@{S}", "https://a.test#***"),
        (f"https://u:{S}\\@a.test/x", "https://u:***\\@a.test/x"),
        # consulta
        (f"https://a.test/x?qualquer={S}&b={S}", "https://a.test/x?qualquer=***&b=***"),
        (f"https://a.test/x?k={S}&k={S}", "https://a.test/x?k=***&k=***"),
        (f"https://a.test/x?{S}", "https://a.test/x?***"),
        (f"https://a.test/x?{S};k=1", "https://a.test/x?***;k=***"),
        (f"https://a.test/x?a=1;{S}", "https://a.test/x?a=***;***"),
        (f"https://a.test/x?{S}=", "https://a.test/x?***"),
        (f"https://a.test/x?{S}==", "https://a.test/x?***"),
        (f"https://a.test/x?%2553{S}=1", "https://a.test/x?***"),
        (f"https://a.test/x?k=%2525{S}", "https://a.test/x?k=***"),
        (f" https://a.test/x?k=com {S} ", " https://a.test/x?k=***"),
        # fragmento e opções de player
        (f"https://a.test/x?k=1#{S}", "https://a.test/x?k=***#***"),
        (f"https://a.test/x|User-Agent={S}", "https://a.test/x|User-Agent=***"),
        (
            f"https://a.test/x|User-Agent=a b&Cookie=k={S}",
            "https://a.test/x|User-Agent=***&Cookie=***",
        ),
        (f"https://a.test/x|{S}", "https://a.test/x|***"),
        (f"https://a.test|Cookie={S}", "https://a.test|Cookie=***"),
        # no caminho: separador codificado e URL dentro de URL
        (f"https://a.test/x%3Fk%3D{S}", "https://a.test/x***"),
        (f"https://a.test/x%253Fk%253D{S}", "https://a.test/x***"),
        (
            f"https://a.test/p/https://u:{S}@b.test/x",
            "https://a.test/p/https://***@b.test/x",
        ),
        (
            f"https://a.test/p/https://{S}@b.test/x",
            "https://a.test/p/https://***@b.test/x",
        ),
        (f"https://a.test/https%3A%2F%2Fu%3A{S}%40b", "https://a.test/https***"),
        (f"https://a.test/l;token={S};v=1/x", "https://a.test/l;token=***;v=1/x"),
        (
            f"https://a.test/l;Authorization=Bearer {S}",
            "https://a.test/l;Authorization=***",
        ),
        ("/caminho/local", INVALID),
        ("", INVALID),
    ],
)
def test_public_url(url: str, shown: str) -> None:
    got = public_url(url)
    assert S not in got
    assert got == shown
    if got != INVALID:
        # Quem edita devolve este texto: a forma pública dele é ele mesmo.
        assert public_url(got) == got and public_field(got) == got


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (f"veja https://a.test/l?k=x'{S}", "veja https://a.test/l?k=***"),
        (f'a "https://u:{S}@a.test/l", b', 'a "https://***@a.test/l", b'),
        (f"url=https://a.test/?k=<{S}>", "url=***"),
        (f"u:{S}@a.test:8080/", "***@a.test:8080/"),
        (f"{S}@a.test:8080", "***@a.test:8080"),
        (f"proxy u:{S}@[::1]:1/x?k={S}", "proxy ***@[::1]:1/x?k=***"),
        (f"a.test/l?k={S}", "a.test/l?k=***"),
        (f"User-Agent={S}", "User-Agent=***"),
        (f"nota com Cookie:{S} no meio", "nota com Cookie=*** no meio"),
        (f"https://a.test/l nota u:{S}@b.test", "https://a.test/l nota ***@b.test"),
        (f"Authorization: Bearer {S}", "Authorization=***"),
        (f"Authorization=Bearer {S}", "Authorization=***"),
        (f"Proxy-Authorization: Custom a {S}", "Proxy-Authorization=***"),
        (f'curl -H "Authorization: Basic {S}"', 'curl -H "Authorization=***'),
        (f"Authorization%3A%20Bearer%20{S}", "Authorization=***"),
        (f"usa Bearer {S} aqui", "usa Bearer=*** aqui"),
        (f"usa Basic {S}== aqui", "usa Basic=*** aqui"),
        (f"Cookie: a=1; b={S} fim", "Cookie=*** fim"),
        (f"a senha: {S} vale", "a senha=*** vale"),
        (f"X-Api-Key: {S}", "X-Api-Key=***"),
        (f"access_token=Bearer {S} fim", "access_token=*** fim"),
        (
            f"veja https://a.test/l|Authorization=Bearer {S}",
            "veja https://a.test/l|Authorization=***",
        ),
        (f"veja https://key:{S}@a.test/l", "veja https://***@a.test/l"),
        (f"u:{S}@a.test/?token=x", "***@a.test/?token=***"),
        ("plano Basic mensal, monkey: sim", "plano Basic mensal, monkey: sim"),
        ("http=200 type=audio/x-mpegurl", "http=200 type=audio/x-mpegurl"),
        ("siga @canal, 10:30 às 12:00", "siga @canal, 10:30 às 12:00"),
    ],
)
def test_text_and_fields(text: str, shown: str) -> None:
    assert public_field(text) == shown
    assert public_field(shown) == shown


def test_a_field_returns_only_when_untouched() -> None:
    saved = "https://u:p@a.test/x?pass=1"
    assert restore_field(" https://***@a.test/x?pass=*** ", saved) == saved
    assert restore_field("https://novo.test/x", saved) == "https://novo.test/x"
    for note in ("*** sem endereço", "#***** topo *****", "nota (***)"):
        assert not holds_mask(note) and restore_field(note, saved) == note
    assert restore_field("***@a.test:1", "u:p@a.test:1") == "u:p@a.test:1"
    for value, stored in (
        ("https://***@outro.test/x?pass=***", saved),
        ("https://***@a.test/x?pass=***&mais=1", saved),
        ("https://***@a.test/x?pass=***", None),
        ("***@outro.test:1", "u:p@a.test:1"),
    ):
        with pytest.raises(MaskedUrlError, match="endereço completo"):
            restore_field(value, stored)


SAVED = """# Fontes
a|https://h.test/l.m3u?pass=da-a|g|nota
b|https://h.test/l.m3u?pass=da-b|g|
# c|http://u:p@c.test/l|g|desligada\r
aberta|https://livre.test/l|g|texto livre
"""


def test_lines_round_trip_with_moves_renames_and_notes() -> None:
    shown = public_lines(SAVED)
    assert "da-a" not in shown and "u:p" not in shown
    assert "aberta|https://livre.test/l|g|texto livre\n" in shown and "\r\n" in shown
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


DOUBLE = (
    "x|https://h.test/?k=um|g1|primeira\n"
    "x|https://h.test/?k=dois|g2|segunda\n"
    "y|https://h.test/y|g|\n"
)


def test_repeated_entries_keep_their_own_credential() -> None:
    first, second, other = public_lines(DOUBLE).splitlines(keepends=True)
    assert restore_lines(first + second + other, DOUBLE) == DOUBLE
    # Mexer em outra linha, ou entre as duas, não muda a ordem delas.
    assert restore_lines(other + first + "# nota\n" + second, DOUBLE).count("k=um") == 1
    for edited in (
        second + first + other,
        first + other,
        second + other,
        first + first + other,
        first.replace("g1", "g2") + second.replace("g2", "g1") + other,
        first.replace("primeira", "outra") + second + other,
    ):
        with pytest.raises(MaskedUrlError, match="linha 1: há mais de uma entrada 'x'"):
            restore_lines(edited, DOUBLE)


def test_entries_equal_in_everything_may_pass() -> None:
    twins = "x|https://h.test/?k=um|g\nx|https://h.test/?k=dois|g\n"
    assert restore_lines(public_lines(twins), twins) == twins
    same = "x|https://h.test/?k=1|g\n"
    assert restore_lines(public_lines(same) * 3, same * 2) == same * 3


def test_source_reference_comes_only_from_the_whole_url() -> None:
    from iptv_catalog import source_url_ref

    one, two = (source_url_ref(f"https://a.test/l?pass={n}") for n in ("um", "dois"))
    assert one != two and one.startswith("https://a.test/l?pass=***#source-ref=")
    assert source_url_ref("https://A.test/l") == "https://a.test/l"
    assert source_url_ref("/raw/a.m3u") == INVALID
    # Um fragmento com cara de referência é só parte da URL recebida.
    fake = "#source-ref=" + "0" * 24
    forged = {
        source_url_ref(f"https://a.test/l?pass={n}{fake}") for n in ("um", "dois")
    }
    assert len(forged | {one, two}) == 4
    assert not any(ref.endswith("0" * 24) for ref in forged)


@pytest.mark.parametrize("piece", ["a", "a-", "://", "a:", "token=;", "bearer "])
def test_a_long_text_is_cheap(piece: str) -> None:
    started = time.process_time()
    public_field(piece * (40_000 // len(piece)))
    # Medido em 0,1 s. Antes do limite do esquema, passava de 7 s.
    assert time.process_time() - started < 3
