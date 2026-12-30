"""A URL como pode aparecer em API, relatório e catálogo.

Uma fonte pode levar credencial em ``usuario:senha@`` ou em qualquer parâmetro
da consulta, com o nome que o painel escolheu. A forma pública troca as duas
partes e o fragmento por ``***`` sem depender do nome do parâmetro. O caminho
fica visível: credencial no caminho (``/usuario/senha/``) não dá para reconhecer.

A máscara apaga a diferença entre duas URLs que só mudam na consulta. Quem
precisa distingui-las usa o fingerprint da URL original, nunca este texto.
"""

from __future__ import annotations

import re
from collections import Counter

MASK = "***"
INVALID = "<url-invalida>"
#: O usuário vai até a última ``@`` antes do caminho, como o pipeline o lê.
_PARTS = re.compile(
    r"(\s*[a-z][a-z0-9+.-]*://)([^/]*@)?([^?#]*)(?:\?([^#]*))?(?:#(.*))?",
    re.IGNORECASE | re.DOTALL,
)
_STARTS_WITH_SCHEME = re.compile(r"\s*[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_URL_IN_TEXT = re.compile(r"[a-z][a-z0-9+.-]*://[^\s\"'<>|]+", re.IGNORECASE)


class MaskedUrlError(ValueError):
    """O texto traz ``***`` e não dá para saber que valor voltaria ali."""

    def __init__(self, place: str = "") -> None:
        super().__init__(
            f"{place}escreva o endereço completo no lugar de {MASK}; a credencial "
            "gravada só é mantida quando o endereço volta como foi mostrado"
        )


def _parameter(text: str) -> str:
    name, separator, value = text.partition("=")
    if separator:
        return f"{name}={MASK if value else ''}"
    # Sem ``=`` o texto inteiro é o valor (``?token``).
    return MASK if name else ""


def public_url(url: str) -> str:
    """``url`` sem credencial; :data:`INVALID` se o texto não é uma URL."""
    match = _PARTS.fullmatch(url)
    if match is None:
        return INVALID
    scheme, user, place, query, fragment = match.groups()
    shown = f"{scheme}{f'{MASK}@' if user else ''}{place}"
    if query is not None:
        shown += "?" + "&".join(map(_parameter, query.split("&")))
    if fragment:
        shown += f"#{MASK}"
    return shown


def public_text(text: str) -> str:
    """Texto livre (nota, mensagem de erro) com as URLs na forma pública."""
    return _URL_IN_TEXT.sub(lambda match: public_url(match[0]), text)


def public_field(value: str) -> str:
    """Um campo ou coluna: a URL inteira, com espaço e tudo, ou texto livre."""
    if _STARTS_WITH_SCHEME.match(value):
        return public_url(value)
    return public_text(value)


def masked(value: object) -> bool:
    return isinstance(value, str) and MASK in value and "://" in value


def restore_field(value: str, saved: object) -> str:
    """O valor gravado, se ``value`` é exatamente a forma pública dele."""
    if not masked(value):
        return value
    if isinstance(saved, str) and public_field(saved).strip() == value.strip():
        return saved
    raise MaskedUrlError()


# -- arquivo de texto, uma entrada por linha (``nome|url|grupo|notas``) -----------


def _columns(line: str) -> tuple[str, list[str], str]:
    """``(nome, colunas, fim de linha)``; o nome ignora o ``#`` de desligada."""
    body = line.rstrip("\r\n")
    columns = body.split("|")
    return columns[0].strip("# \t"), columns, line[len(body) :]


def public_lines(text: str) -> str:
    shown = []
    for line in text.splitlines(keepends=True):
        _name, columns, ending = _columns(line)
        shown.append("|".join(map(public_field, columns)) + ending)
    return "".join(shown)


def restore_lines(text: str, saved: str) -> str:
    """Repõe as credenciais de um arquivo editado a partir da forma pública.

    A linha pode mudar de lugar, de nome ou de nota. Duas entradas com a mesma
    forma pública são distinguidas pelo nome; sem certeza, a edição é recusada.
    """
    Key = tuple[str, int, str]
    by_entry: dict[Key, list[str]] = {}
    by_form: dict[str, set[str]] = {}
    for line in saved.splitlines():
        name, columns, _ending = _columns(line)
        for index, column in enumerate(columns):
            form = public_field(column).strip()
            if form != column.strip():
                by_entry.setdefault((name, index, form), []).append(column)
                by_form.setdefault(form, set()).add(column)
    lines = [_columns(line) for line in text.splitlines(keepends=True)]
    wanted: Counter[Key] = Counter(
        (name, index, column.strip())
        for name, columns, _ending in lines
        for index, column in enumerate(columns)
        if masked(column)
    )
    used: Counter[Key] = Counter()
    result = []
    for number, (name, columns, ending) in enumerate(lines, start=1):
        for index, column in enumerate(columns):
            if not masked(column):
                continue
            key = (name, index, column.strip())
            same_entry = by_entry.get(key, [])
            same_form = by_form.get(key[2], set())
            if len(set(same_entry)) == 1 or len(same_entry) == wanted[key]:
                columns[index] = same_entry[min(used[key], len(same_entry) - 1)]
                used[key] += 1
            elif not same_entry and len(same_form) == 1:
                (columns[index],) = same_form
            else:
                raise MaskedUrlError(f"linha {number}: ")
        result.append("|".join(columns) + ending)
    return "".join(result)
