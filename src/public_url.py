"""A URL como pode aparecer em API, relatório e catálogo.

Uma fonte pode levar credencial em ``usuario:senha@``, em qualquer parâmetro da
consulta, no fragmento ou nas opções ``|Cabeçalho=valor`` dos players. A forma
pública troca tudo isso por ``***`` sem depender de lista de nomes. Na dúvida,
mascara: esconder um valor inofensivo só atrapalha a leitura, e quem edita o
recebe de volta (``restore_field``). O caminho fica visível: credencial no
caminho (``/usuario/senha/``) não dá para reconhecer.

A máscara apaga a diferença entre duas URLs que só mudam na consulta. Quem
precisa distingui-las usa o fingerprint da URL original, nunca este texto.
"""

from __future__ import annotations

import re

MASK = "***"
INVALID = "<url-invalida>"
#: Com limite: sem ele, um texto longo sem URL custava segundos.
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]{0,20}://", re.IGNORECASE)
#: Fim da autoridade. ``\`` vale ``/`` para navegador e player.
_AUTHORITY_END = re.compile(r"[/\\?#|]")
_AT = re.compile(r"@|%(?:25)*40", re.IGNORECASE)
_HOST_PORT = re.compile(r"(\[[^\]]*\]|[^:]*)(?::(.*))?", re.DOTALL)
#: No caminho: ``?``, ``#``, ``|`` ou ``://`` codificados, uma ou mais vezes.
_ENCODED_BREAK = re.compile(
    r"%(?:25)*(?:3f|23|7c)|%(?:25)*3a%(?:25)*2f%(?:25)*2f", re.IGNORECASE
)
#: No caminho: ``usuario:senha@`` de outra URL, ou o que vier depois de ``//``.
_NESTED_LOGIN = re.compile(r"[^/\s]*:[^/\s]*@|(?<=//)[^/\s]*@")
#: Só um nome comum aparece. ``?token`` e ``?dG9rZW4=`` são o valor.
_PARAMETER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.\[\]-]{0,31}")
#: Coluna ``User-Agent=...`` que sobra de uma URL com opções de player.
_OPTION = re.compile(r"\s*[A-Za-z][A-Za-z0-9-]*=\S.*", re.DOTALL)
#: Cabeçalho cujo valor tem espaço (``Bearer x``, ``Mozilla/5.0 (...)``). Sem
#: letra antes: ``X-Api-Key`` e ``access_token`` valem, ``monkey`` não.
_HEADER = r"(?<![A-Za-z0-9])(?:user-?agent|(?:proxy-)?authorization)"
_SECRET = (
    r"(?<![A-Za-z0-9])(?:referr?er|cookie|token|pass(?:word)?|senha|secret"
    r"|api[-_]?key|key|auth)"
)
_IS = r"[\"']?\s*(?:[=:]|%(?:25)*3[ad])\s*"
_BLANK = r"(?:\s|\+|%(?:25)*20)+"
#: No caminho: ``;token=x``, parâmetro que não espera o ``?``.
_MATRIX = re.compile(rf"(;(?:[A-Za-z0-9]+[-_])?(?:{_HEADER}|{_SECRET}))=[^;/]+", re.I)
#: Nome e valor em texto livre. O cabeçalho leva o resto da linha.
_NAMED = re.compile(
    rf"(?P<header>{_HEADER}){_IS}\S.*"
    rf"|(?P<secret>{_SECRET}){_IS}(?:(?:bearer|basic|digest|token){_BLANK})?"
    r"(?=\S)(?:[^\s;]*;\s*)*[^\s;]*"
    rf"|(?P<scheme>(?<![A-Za-z0-9])bearer){_BLANK}\S+"
    rf"|(?P<basic>(?<![A-Za-z0-9])basic){_BLANK}[A-Za-z0-9+/_-]{{8,}}=*",
    re.IGNORECASE,
)
_WORD = re.compile(r"\S+")
_MASK_FORM = re.compile(r"(?<!\*)\*\*\*@|[=?#&;|:/](?<!\*)\*\*\*(?!\*)|^\s*\*\*\*\s*$")


class MaskedUrlError(ValueError):
    """O texto traz ``***`` e não dá para saber que valor voltaria ali."""

    def __init__(self, place: str = "") -> None:
        super().__init__(
            f"{place}escreva o endereço completo no lugar de {MASK}; a credencial "
            "gravada só é mantida quando o endereço volta como foi mostrado"
        )


def _parameter(text: str) -> str:
    name, _separator, value = text.partition("=")
    # ``abc==`` é um valor em base64, e não o parâmetro ``abc``.
    if value.strip("=") and _PARAMETER_NAME.fullmatch(name):
        return f"{name}={MASK}"
    return MASK if text else ""


def _parameters(text: str) -> str:
    return "".join(
        part if index % 2 else _parameter(part)
        for index, part in enumerate(re.split(r"([&;|])", text))
    )


def _authority(text: str, tail: str) -> str:
    user = ""
    for separator in _AT.finditer(text):
        user, text_after = f"{MASK}@", text[separator.end() :]
    if user:
        text = text_after
    match = _HOST_PORT.fullmatch(text)
    assert match is not None
    host, port = match.groups()
    if "%" in host and not host.startswith("["):
        host = MASK
    if port:
        # ``u:123?resto@host``: a senha tinha ``?``, e isto não era uma porta.
        first = re.match(r"[^/\\]*", tail)
        split_login = not user and first is not None and _AT.search(first[0])
        port = MASK if split_login or not port.isascii() or not port.isdigit() else port
    return user + host + ("" if port is None else f":{port}")


def _path(text: str) -> str:
    if broken := _ENCODED_BREAK.search(text):
        text = text[: broken.start()] + MASK
    text = _MATRIX.sub(rf"\1={MASK}", text)
    return _NESTED_LOGIN.sub(f"{MASK}@", text)


def public_url(url: str) -> str:
    """``url`` sem credencial; :data:`INVALID` se o texto não é uma URL."""
    start = _SCHEME.match(url.lstrip())
    if start is None:
        return INVALID
    begin = len(url) - len(url.lstrip()) + start.end()
    rest = url[begin:]
    end = _AUTHORITY_END.search(rest)
    authority, tail = (rest[: end.start()], rest[end.start() :]) if end else (rest, "")
    shown = url[:begin] + _authority(authority, tail)
    split = re.search(r"[?#|]", tail)
    if split is None:
        return shown + _path(tail)
    shown += _path(tail[: split.start()]) + split[0]
    values = tail[split.end() :]
    if split[0] == "?":
        query, mark, fragment = values.partition("#")
        return shown + _parameters(query) + mark + (MASK if fragment else "")
    if split[0] == "|":
        return shown + _parameters(values)
    return shown + (MASK if values else "")


def _token(text: str) -> str:
    if scheme := _SCHEME.search(text):
        before = text[: scheme.start()]
        return (_token(before) if before else "") + public_url(text[scheme.start() :])
    login = re.search(r"[^@]@[^@]|%(?:25)*40", text, re.IGNORECASE)
    if login or re.search(r"\?.*=", text):
        return public_url(f"x://{text}")[4:]
    return text


def _words(text: str) -> str:
    return _WORD.sub(lambda match: _token(match[0]), text)


def public_text(text: str) -> str:
    """Texto livre (nota, mensagem de erro) com o que parece credencial oculto."""
    shown, done = [], 0
    while named := _NAMED.search(text, done):
        start = named.start()
        while start > done and not text[start - 1].isspace():
            start -= 1
        shown.append(_words(text[done:start]))
        word = _WORD.match(text, start)
        assert word is not None
        before = text[start : named.start()]
        if "://" in before:
            # Opção de player numa URL. As outras, a máscara da URL já cobre.
            hide = named["header"] and before[-1] in "?&;|#,"
            hide = hide and not named[0].endswith(MASK)
        else:
            # ``key:senha@host`` numa URL é login, e ``u:senha@host/?token=x`` tem um.
            hide = "://" not in word[0] and not _AT.search(before)
        if hide:
            shown.append(f"{_words(before)}{named[named.lastgroup or 0]}={MASK}")
            done = named.end()
        else:
            shown.append(_token(word[0]))
            done = word.end()
    return "".join(shown) + _words(text[done:])


def public_field(value: str) -> str:
    """Um campo ou coluna inteira: endereço, opção de player ou texto livre."""
    if _SCHEME.match(value.lstrip()):
        # Uma URL com espaço vai até o fim do campo; o texto depois dela também.
        return public_text(public_url(value))
    if _OPTION.fullmatch(value) and " " not in value.strip():
        return value.partition("=")[0] + f"={MASK}"
    return public_text(value)


def holds_mask(value: object) -> bool:
    """O texto traz a máscara, e não só asteriscos de uma nota?"""
    if not isinstance(value, str) or MASK not in value:
        return False
    return "://" in value or _MASK_FORM.search(value) is not None


def restore_field(value: str, saved: object) -> str:
    """O valor gravado, se ``value`` é exatamente a forma pública dele."""
    if not holds_mask(value):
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


def _public_line(columns: list[str]) -> str:
    return "|".join(map(public_field, columns))


def public_lines(text: str) -> str:
    shown = []
    for line in text.splitlines(keepends=True):
        _name, columns, ending = _columns(line)
        shown.append(_public_line(columns) + ending)
    return "".join(shown)


def restore_lines(text: str, saved: str) -> str:
    """Repõe as credenciais de um arquivo editado a partir da forma pública.

    A linha pode mudar de lugar, de nome ou de nota. Duas entradas com a mesma
    forma pública são distinguidas pelo nome. Se o nome também é o mesmo, só a
    sequência intocada delas prova qual credencial é de quem.
    """
    Key = tuple[str, int, str]
    by_entry: dict[Key, list[tuple[str, str]]] = {}
    by_form: dict[str, set[str]] = {}
    for line in saved.splitlines():
        name, columns, _ending = _columns(line)
        shown = _public_line(columns).strip()
        for index, column in enumerate(columns):
            form = public_field(column).strip()
            if holds_mask(form):
                by_entry.setdefault((name, index, form), []).append((column, shown))
                by_form.setdefault(form, set()).add(column)
    lines = [_columns(line) for line in text.splitlines(keepends=True)]
    sent: dict[Key, list[str]] = {}
    for name, columns, _ending in lines:
        whole = "|".join(columns).strip()
        for index, column in enumerate(columns):
            if holds_mask(column):
                sent.setdefault((name, index, column.strip()), []).append(whole)
    used: dict[Key, int] = {}
    result = []
    for number, (name, columns, ending) in enumerate(lines, start=1):
        for index, column in enumerate(columns):
            if not holds_mask(column):
                continue
            key = (name, index, column.strip())
            entries = by_entry.get(key, [])
            same_form = by_form.get(key[2], set())
            if len({raw for raw, _shown in entries}) == 1:
                columns[index] = entries[0][0]
            elif entries and sent[key] == [shown for _raw, shown in entries]:
                position = used.get(key, 0)
                columns[index] = entries[position][0]
                used[key] = position + 1
            elif entries:
                raise MaskedUrlError(
                    f"linha {number}: há mais de uma entrada '{name}' com este "
                    "endereço, e a ordem, a quantidade ou o texto delas mudou; "
                )
            elif len(same_form) == 1:
                (columns[index],) = same_form
            else:
                raise MaskedUrlError(f"linha {number}: ")
        result.append("|".join(columns) + ending)
    return "".join(result)
