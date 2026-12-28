"""Quando termina o jogo cuja data está no nome do canal (CAT-10).

Listas de esporte trazem um canal por jogo ("Time A x Time B 27/12 às 21h30"),
que continua na lista depois do apito final. Aqui a data e a hora são lidas do
nome para o índice deixar de mostrar o que acabou.

A dúvida sempre favorece o canal: sem data confiável não há resposta, e entre
duas leituras possíveis (dia/mês ou mês/dia, fuso não escrito) vale a que
termina mais tarde. Hora sem data ("13:00 - A x B") não diz de que dia é.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone

#: Duração suposta. Cobre prorrogação e noite de lutas: tirar um evento em
#: andamento é pior que mostrar um encerrado por mais algumas horas.
EVENT_HOURS = 6

#: Horas em relação ao UTC. As siglas sem indicação de horário de verão ficam
#: no de inverno, que termina depois.
_ZONES = {
    "Z": 0.0,
    "UTC": 0.0,
    "GMT": 0.0,
    "UK": 0.0,
    "WET": 0.0,
    "BST": 1.0,
    "CET": 1.0,
    "CEST": 2.0,
    "EET": 2.0,
    "MSK": 3.0,
    "IST": 5.5,
    "BRT": -3.0,
    "BRASILIA": -3.0,
    "ART": -3.0,
    "EDT": -4.0,
    "EST": -5.0,
    "ET": -5.0,
    "CDT": -5.0,
    "CST": -6.0,
    "CT": -6.0,
    "MDT": -6.0,
    "MST": -7.0,
    "MT": -7.0,
    "PDT": -7.0,
    "PST": -8.0,
    "PT": -8.0,
}
#: Sem fuso no nome: Brasília no canal brasileiro. No resto, a costa leste dos
#: EUA, a mais tardia das duas convenções que as listas usam sem escrever.
_BRAZIL = -3.0
_UNSTATED = -5.0

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "jan january janeiro",
            "feb february fev fevereiro",
            "mar march março marco",
            "apr april abr abril",
            "may mai maio",
            "jun june junho",
            "jul july julho",
            "aug august ago agosto",
            "sep sept september set setembro",
            "oct october out outubro",
            "nov november novembro",
            "dec december dez dezembro",
        ),
        start=1,
    )
    for name in names.split()
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
#: Mês antes do dia é escrita inglesa. "Set 2" e "Out 1" não são data.
_ENGLISH_MONTH = (
    "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
    "|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)

#: "Canal 24/7" fica no ar o dia todo; não é 24 de julho.
_ALL_DAY_RE = re.compile(r"\b24\s*/\s*7\b(?!/)")
_ISO_RE = re.compile(r"(?<!\d)(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_NUMERIC_RE = re.compile(
    r"(?<![\d/.-])(\d{1,2})([/.-])(\d{1,2})\2(20\d{2}|\d{2})(?![\d/])"
)
_SHORT_RE = re.compile(r"(?<![\d/.:])(\d{1,2})([/.])(\d{1,2})(?![\d/:])")
_DAY_MONTH_RE = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th|º)?\s+(?:de\s+)?({_MONTH})\b\.?"
    r"(?:,?\s+(?:de\s+)?(20\d{2})\b)?",
    re.IGNORECASE,
)
_MONTH_DAY_RE = re.compile(
    rf"\b({_ENGLISH_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)(?:,?\s+(20\d{{2}})\b)?",
    re.IGNORECASE,
)
_TIME_RE = re.compile(
    r"(?<![\d:.,])(\d{1,2})"
    r"(?::(\d{2})(?::\d{2}(?:\.\d+)?)?(?:\s*([ap])\.?m\b\.?)?"
    r"|h(\d{2})?\b"
    r"|\s*([ap])m\b)"
    r"(?:\s*\(?(?:(?:UTC|GMT)\s*(?P<offset>[+-]\d{1,2})"
    rf"|(?P<zone>{'|'.join(sorted(_ZONES, key=len, reverse=True))})\b)"
    r"|(?P<iso>[+-]\d{2}):?\d{2}\b)?",
    re.IGNORECASE,
)
_STOP_RE = re.compile(
    r"\b(?:stop|end|fim)\s*[:=]?\s*(?=20\d{2}-\d{1,2}-\d{1,2}[T ]\d{1,2}:\d{2})",
    re.IGNORECASE,
)
#: Escrita brasileira: "A x B", "às 21h30". Aí 05/12 é cinco de dezembro.
_DAY_FIRST_RE = re.compile(r"\sx\s|\bàs\b|\d{1,2}h(?:\d{2})?\b", re.IGNORECASE)
_MONTH_FIRST_RE = re.compile(r"\d\s*[ap]m\b", re.IGNORECASE)


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _nearest(month: int, day: int, today: date) -> date | None:
    """A data sem ano é a mais próxima de hoje: 31/12 lido em 1º/1 foi ontem."""
    found = [
        candidate
        for year in (today.year - 1, today.year, today.year + 1)
        if (candidate := _date(year, month, day))
    ]
    return min(found, key=lambda d: abs((d - today).days), default=None)


def _numeric(
    first: int, second: int, year: int | None, order: str, today: date
) -> date | None:
    """Lê ``05/12`` na ordem dada; sem ordem conhecida, a leitura mais tardia."""

    def read(day: int, month: int) -> date | None:
        return (
            _date(year, month, day) if year is not None else _nearest(month, day, today)
        )

    day_first, month_first = read(first, second), read(second, first)
    if order == "day":
        return day_first or month_first
    if order == "month":
        return month_first or day_first
    return max((d for d in (day_first, month_first) if d), default=None)


def _dates(title: str, order: str, timed: bool, today: date) -> Iterator[date | None]:
    """Datas escritas no nome. Sem ano nem hora, só a forma ``27/12`` convence:
    "Canal 1/2" e "2 set" não são data."""

    def take(match: re.Match[str]) -> str:
        found.append(match)
        return " "

    found: list[re.Match[str]] = []
    rest = _ISO_RE.sub(take, title)
    yield from (_date(*(int(part) for part in m.groups())) for m in found)
    found.clear()
    rest = _NUMERIC_RE.sub(take, rest)
    for m in found:
        year = int(m[4]) + (2000 if len(m[4]) == 2 else 0)
        yield _numeric(int(m[1]), int(m[3]), year, order, today)
    for m in _SHORT_RE.finditer(rest):
        padded = len(m[1]) == len(m[3]) == 2
        if (timed and (m[2] == "/" or padded)) or (padded and m[2] == "/"):
            yield _numeric(int(m[1]), int(m[3]), None, order, today)
    named = [(m[1], m[2], m[3]) for m in _DAY_MONTH_RE.finditer(rest)]
    named += [
        (m[2], m[1], m[3]) for m in _MONTH_DAY_RE.finditer(_DAY_MONTH_RE.sub(" ", rest))
    ]
    for day, name, stated in named:
        month = _MONTHS[name.lower()]
        if stated:
            yield _date(int(stated), month, int(day))
        elif timed:
            yield _nearest(month, int(day), today)


def _times(title: str, unstated: float) -> list[tuple[float, float]]:
    """``(hora do dia, fuso)`` de cada horário válido do nome."""
    found = []
    for m in _TIME_RE.finditer(title):
        hour, minute = int(m[1]), int(m[2] or m[4] or 0)
        half = (m[3] or m[5] or "").lower()
        if hour > (12 if half else 23) or minute > 59:
            continue
        if half:
            hour = hour % 12 + (12 if half == "p" else 0)
        stated = m["offset"] or m["iso"]
        zone = m["zone"]
        if stated:
            offset = float(stated)
        else:
            offset = _ZONES[zone.upper()] if zone else unstated
        found.append((hour + minute / 60, offset))
    return found


def event_end(title: str, *, country: str = "", now: float) -> float | None:
    """Fim do evento (epoch), ou ``None`` quando o nome não traz data confiável.

    Com hora, são ``EVENT_HOURS`` depois dela; sem hora, depois do fim do dia.
    Vários horários ("20:00 ET / 17:00 PT") ou dias ("27/12 a 29/12"): o último.
    ``now`` só decide o ano que falta.
    """
    if not any(char.isdigit() for char in title):
        return None
    title = _ALL_DAY_RE.sub(" ", title).replace("Brasília", "BRASILIA")
    title = re.sub(r"(?<=\d)T(?=\d{2}:)", " ", title)
    hours = EVENT_HOURS
    if stop := _STOP_RE.search(title):
        # A lista diz quando acaba: não há duração a supor.
        title, hours = title[stop.end() :], 0
    unstated = _BRAZIL if country == "BR" else _UNSTATED
    if country == "US" or (not country and _MONTH_FIRST_RE.search(title)):
        order = "month"
    elif country or _DAY_FIRST_RE.search(title):
        order = "day"
    else:
        order = ""
    times = _times(title, unstated)
    today = datetime.fromtimestamp(now, timezone(timedelta(hours=unstated))).date()
    days = [d for d in _dates(title, order, bool(times), today) if d]
    if not days:
        return None
    midnight = datetime.combine(max(days), datetime.min.time(), timezone.utc)
    return max(
        (midnight + timedelta(hours=hour - offset + hours)).timestamp()
        for hour, offset in times or [(24.0, unstated)]
    )
