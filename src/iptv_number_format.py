#!/usr/bin/env python3
"""Números no formato pt-BR para as mensagens enviadas ao Telegram (AUD-47).

Até 2026-12 as mensagens misturavam três formatos: sem separador
(``33647 de 230884``), separador inglês (``73,475``) e ponto decimal
(``98.24%``). O padrão do canal é pt-BR: ``73.475`` e ``98,2%``.

Este módulo é o formatador único dos geradores de mensagem: o bot
(``tools/ci/telegram_bot.py``), os runners em shell (pelo Python do venv),
``check_performance.py`` e os resumos de fontes de ``src``. Fica em ``src``
porque a triagem e a política de custo das fontes, que também chegam ao
Telegram, vivem aqui e não importam ``tools/ci``.

Só o texto para pessoas usa este formato. Linhas de log do pipeline
(``validate: 10/20 (50.0%) valid=...``) continuam como estão, porque
``run_state.py``, o bot e ``publish_status.py`` fazem parse delas.

Uso no shell: ``python iptv_number_format.py int 73475 230884`` imprime um
valor por linha; ``pct`` e ``num`` aceitam ``--digits N`` e ``--signed``.
"""

from __future__ import annotations

import math
import sys

MISSING = "?"


def parse_number(value: object) -> int | float | None:
    """Número de ``value`` ou ``None``.

    Aceita string numérica com ou sem ``%`` (``"98.24%"``). String com
    vírgula vira ``None``: ``"1,234"`` é ambígua entre milhar inglês e
    decimal pt-BR, e nenhum gerador manda número já formatado.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        text = value.strip().removesuffix("%").strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            pass
        try:
            number = float(text)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _swap_separators(text: str) -> str:
    # ``format`` gera ``1,234.5``; pt-BR troca os dois separadores.
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def fmt_int(value: object, default: str = MISSING) -> str:
    """Inteiro com ponto de milhar: ``73475`` -> ``73.475``."""
    number = parse_number(value)
    if number is None:
        return default
    return _swap_separators(f"{round(number):,}")


def fmt_decimal(
    value: object, digits: int = 1, *, signed: bool = False, default: str = MISSING
) -> str:
    """Decimal com vírgula e ponto de milhar: ``22697.4`` -> ``22.697,4``."""
    number = parse_number(value)
    if number is None:
        return default
    rounded = round(float(number), digits)
    if rounded == 0:
        rounded = 0.0  # sem "-0,0"
    sign = "+" if signed else ""
    return _swap_separators(f"{rounded:{sign},.{digits}f}")


def fmt_pct(
    value: object, digits: int = 1, *, signed: bool = False, default: str = MISSING
) -> str:
    """Percentual com vírgula: ``98.24`` -> ``98,2%``; ausente vira ``default``."""
    if parse_number(value) is None:
        return default
    return fmt_decimal(value, digits, signed=signed) + "%"


def fmt_num(
    value: object, digits: int = 1, *, signed: bool = False, default: str = MISSING
) -> str:
    """Inteiro sem casas e fracionário com ``digits`` casas.

    Para valores que chegam ora inteiros, ora fracionários (score de
    qualidade, cobertura de logos): ``87`` -> ``87``, ``87.46`` -> ``87,5``.
    """
    number = parse_number(value)
    if number is None:
        return default
    if isinstance(number, int):
        text = fmt_int(number)
        return f"+{text}" if signed and number >= 0 else text
    return fmt_decimal(number, digits, signed=signed)


def fmt_duration(value: object, default: str = MISSING) -> str:
    """Duração legível: ``45`` -> ``45s``, ``2284`` -> ``38m04s``, ``4750`` -> ``1h19m``.

    Segundos com ponto de milhar ("2.284s") se leem como 2,3 s em pt-BR
    (AUD-50); acima de um minuto a duração sai em minutos ou horas.
    """
    number = parse_number(value)
    if number is None or number < 0:
        return default
    seconds = round(number)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def main(argv: list[str]) -> int:
    """``int|pct|num [--digits N] [--signed] VALOR...``: um valor por linha."""
    if not argv or argv[0] not in {"int", "pct", "num"}:
        print(
            "uso: iptv_number_format.py int|pct|num [--digits N] [--signed] VALOR...",
            file=sys.stderr,
        )
        return 2
    kind, rest = argv[0], argv[1:]
    digits, signed, values = 1, False, []
    index = 0
    while index < len(rest):
        item = rest[index]
        if item == "--signed":
            signed = True
        elif item == "--digits" and index + 1 < len(rest):
            index += 1
            digits = int(rest[index])
        else:
            values.append(item)
        index += 1
    for value in values:
        if kind == "int":
            print(fmt_int(value, default=value))
        elif kind == "pct":
            print(fmt_pct(value, digits, signed=signed, default=value))
        else:
            print(fmt_num(value, digits, signed=signed, default=value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
