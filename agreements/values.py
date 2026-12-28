"""
The prices, days, hours and materials that a chat message can mean.

reading.py uses it to check that what the model says is written in the messages it cites,
and rules.py to read a chat without a model. People do not write an amount but «80 mil»,
«80k», «ochenta» or «80», nor a date but «mañana» or «el otro viernes». So each function
gives every reading that the words allow, and says which ones are clear: «80 mil» can only
be money, while «80» may be another thing.

A day is resolved from the date of its message, by code: a model that adds eight days to a
Friday can get it wrong, and here «en ocho días» is a week, as people say it in Colombia.

Everything but plain() takes a text as plain() leaves it.
"""
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from knowledge.figures import WORDS, in_words

# How a price is charged. Without a unit next to it, it is the price of the job.
JOB, HOUR, DAY, METER, UNIT = 'job', 'hour', 'day', 'meter', 'unit'
CHARGED = (JOB, HOUR, DAY, METER, UNIT)

AT, BETWEEN, AFTER, BEFORE = 'at', 'between', 'after', 'before'
MORNING, AFTERNOON, EVENING = 'morning', 'afternoon', 'evening'
# How many hours goes with each kind of time.
HOURS_OF = {AT: 1, BETWEEN: 2, AFTER: 1, BEFORE: 1, MORNING: 0, AFTERNOON: 0, EVENING: 0}

# Who puts the materials: in the price, bought by the worker and paid apart, or the client.
INCLUDED, APART, CLIENT = 'included', 'apart', 'client'
SUPPLIED = (INCLUDED, APART, CLIENT)

# What a chat can agree on.
PRICE, DATE, TIME, MATERIALS = 'price', 'date', 'time', 'materials'
TOPICS = (PRICE, DATE, TIME, MATERIALS)

NOON = 12 * 60
# «A las 4» is not four in the morning.
EARLIEST = 6 * 60


@dataclass(frozen=True)
class Amount:
    pesos: int
    per: str  # HOUR, DAY, METER, UNIT, or JOB when the words next to it do not say
    clear: bool
    start: int  # where it is in the text
    end: int
    until: int = 0  # the other end of «entre 60 y 80 mil»

    @property
    def pesos_said(self):
        return [self.pesos, self.until] if self.until else [self.pesos]


@dataclass(frozen=True)
class Day:
    date: date
    start: int
    end: int


@dataclass(frozen=True)
class Moment:
    kind: str
    hours: tuple  # one set for each hour, with the minutes of the day it can be
    clear: bool
    start: int
    end: int

    def is_at(self, kind, minutes):
        return (
            self.kind == kind and len(self.hours) == len(minutes)
            and all(minute in options for minute, options in zip(minutes, self.hours))
        )


def plain(text):
    """
    Lower case, without accents, and with digits for the numbers under a thousand:
    «Doscientos ochenta mil» is «280 mil» and «a la una y media», «a la 1 y media».
    """
    text = _ACCENTS.sub('', unicodedata.normalize('NFKD', text.lower())).replace('por ciento', '%')
    text = _ONE.sub('1', _NUMBER_WORDS.sub(_digits, text))
    return _HALF_OF_DAY.sub(r'\1m', text)


# What NFKD splits from the letters: from the grave accent to the last of the combining marks.
_ACCENTS = re.compile(f'[{chr(0x300)}-{chr(0x36F)}]')
_SMALL = '|'.join(sorted(WORDS, key=len, reverse=True))
_NUMBER_WORDS = re.compile(rf'\b(?:{_SMALL})(?:\s+(?:y\s+)?(?:{_SMALL}|un[oa]?))*\b')
# «Una» is an article unless it is an hour or something is counted.
_ONE = re.compile(
    r'(?<=\ba la )una\b|\buna\b(?=\s+y\s+(?:media|cuarto)\b)|\buno\b(?=\s+\d)'
    r'|\buna?\b(?=\s+(?:millon|palo|dia|hora|semana)\b)'
)
# «9 a. m.» is «9 am»: its full stops do not end a sentence.
_HALF_OF_DAY = re.compile(r'\b([ap])\.\s?m\b')


def _digits(match):
    words, written, index = match[0].split(), [], 0
    while index < len(words):
        if words[index] in WORDS:
            number, index = in_words(words, index)
            written.append(str(number))
        else:
            written.append(words[index])
            index += 1
    return ' '.join(written)


# What a number counts when it is neither money nor an hour: «4 ventanas», «15 metros», «20 %».
_IS_A_THING = re.compile(
    r'\s*(?:%|°|(?:metros?|mts?|m2|mts2|cms?|mm|kg|horas?|dias?|semanas?|mes|meses|anos?|minutos?)\b'
    r'|(?!(?:pesos|pesitos|lucas|barras|palos|millones|las|los|es|nos|les|mas|menos|pues|entonces|gracias|antes'
    r'|despues|incluid[oa]s|lunes|martes|miercoles|jueves|viernes)\b)[a-z]+s\b)'
)


def _inside(spans, start, end):
    return any(first < end and start < last for first, last in spans)


# --- Money ---------------------------------------------------------------------------------

# «1.200.000», «1'200.000», «80,000»; or «80», «1.5», «2,5».
_NUMBER = r"\d{1,3}(?:[.,']\d{3})+(?!\d)|\d+(?:[.,]\d{1,2})?(?![\d.,]*\d)"
_MONEY = re.compile(
    rf"(?<![\d/#'-])(?<!\d[.,:x])(?<!\d x )(?P<sign>\$\s*)?(?P<number>{_NUMBER})(?!\s*[:x]\s*\d)"
    r'(?:\s*(?P<thousands>mil|k|lucas|barras)\b'
    r'|\s*(?P<millions>millon(?:es)?|palos?)\b'
    r'(?:\s+(?P<half>y\s+medio)\b|\s+(?P<rest>\d{1,3})(?![\d.,:])(?:\s*(?:mil|k)\b)?)?)?'
)
# Out of this it is another thing, or a joke.
LEAST, MOST = 1_000, 1_000_000_000
# «Medio millón», and «millón y medio» without its «un».
_LOOSE = re.compile(
    r'\b(?P<only>medio\s+)(?:millon|palo)\b'
    r'|(?<!\d )(?<!medio )\b(?:millon|palo)\b(?:\s+(?P<half>y\s+medio)\b)?'
)
# «Dos trescientos» is 2.300.000 and «uno ochenta», 180.000.
_SPOKEN = re.compile(
    r"(?<![\d/#'-])(?<!\d[.,:])([1-9]) ([1-9]\d{1,2})\b(?![\d.,:]|\s*(?:mil|k|lucas|barras|millon|palo)\b)"
)

# «Le doy 50», «son los 230», «me lo deja en 70»: the words before it say that it is money.
_SAYS_PRICE = re.compile(
    r'\b(?:(?:le|te)\s+(?:doy|ofrezco)|(?:deja|dejo|dejamos|dejelo|dejemelo|sale|queda|quedaria)\s+en|son\s+los|valen?|cuestan?'
    r'|cobr[oa])\s+(?:como\s+|unos\s+)?$'
)
# «Y 40 de materiales»: what the materials cost, and not the job.
_OF_GOODS = re.compile(r'\s*(?:de|en|para|los|por)\s+(?:los\s+)?(?:material(?:es)?|repuestos?|insumos|pintura)\b')
_FROM = re.compile(r'\b(?:entre|desde|de)\s+$')
_TO = re.compile(r'\s*(y|a|hasta|-)\s*')

_UNIT_WORDS = {
    HOUR: r'horas?', DAY: r'dia', METER: r'(?:metros?|mts?|m2|mts2)',
    UNIT: r'(?:unidad|punto|puerta|ventana|pieza|silla|lampara|toma|habitacion)',
}
_PESOS = r'(?:\s*(?:pesos|pesitos|cop)\b)?'
_AFTER = {
    unit: re.compile(rf'{_PESOS}\s*(?:la|el|por|x|al|cada|/)\s*{words}\b') for unit, words in _UNIT_WORDS.items()
} | {
    UNIT: re.compile(rf'{_PESOS}\s*(?:cada\s+\w+|c/u|(?:por|x|el|la)\s+{_UNIT_WORDS[UNIT]})\b'),
}
# «La hora a 35 mil», «cada punto le sale en 45 mil»: up to three words in between.
_BEFORE = {
    HOUR: re.compile(r'\b(?:la|por|x|cada)\s+horas?\s+(?:\w+\s+){0,3}$'),
    DAY: re.compile(r'\b(?:(?:por|x|al|cada)\s+dia\s+(?:\w+\s+){0,3}|el\s+dia\s+(?:a|en|son|vale)\s+)$'),
    METER: re.compile(r'\b(?:el|por|x|cada)\s+(?:metro|m2)\s+(?:\w+\s+){0,3}$'),
    UNIT: re.compile(r'\b(?:cada\s+(?!vez\b)\w+|(?:por|x|el|la)\s+(?:unidad|punto))\s+(?:\w+\s+){0,3}$'),
}


def amounts(text):
    """Every amount in pesos that the text can mean."""
    found = []
    taken = [match.span() for match in _DAYS.finditer(text)]
    taken += [clock.span for clock in _clocks(text) if clock.clear]

    def add(pesos, clear, start, end):
        if not clear and (_inside(taken, start, end) or _IS_A_THING.match(text, end)):
            return
        if LEAST <= pesos <= MOST and not _OF_GOODS.match(text, end):
            clear = clear or bool(pesos >= 10_000 and _SAYS_PRICE.search(text[:start]))
            found.append(Amount(round(pesos), _charged(text, start, end), clear, start, end))

    for match in _MONEY.finditer(text):
        written, start, end = match['number'], match.start(), match.end()
        grouped = bool(re.fullmatch(r"\d{1,3}(?:[.,']\d{3})+", written))
        number = int(re.sub(r'\D', '', written)) if grouped else float(written.replace(',', '.'))
        if match['thousands']:
            add(number * 1_000, True, start, end)
        elif match['millions']:
            half = 500_000 if match['half'] else 0
            add(number * 1_000_000 + half + int(match['rest'] or 0) * 1_000, True, start, end)
        elif number >= 10_000:
            add(number, True, start, end)
        else:
            # Nobody haggles over 80 pesos: they are 80.000, and «2.300» or «1,5» can be millions.
            sign = bool(match['sign'])
            if number >= 1_000:
                add(number, sign, start, end)
            if number < 1_000 or grouped:
                add(number * 1_000, sign, start, end)
            if number < 10:
                add(number * 1_000_000, False, start, end)
    for match in _LOOSE.finditer(text):
        pesos = 500_000 if match['only'] else 1_500_000 if match['half'] else 1_000_000
        add(pesos, True, match.start(), match.end())
    for match in _SPOKEN.finditer(text):
        first, second = int(match[1]), int(match[2])
        pesos = first * 1_000_000 + second * 1_000 if second >= 100 else (first * 100 + second) * 1_000
        add(pesos, False, match.start(), match.end())
    return _ranges(text, sorted(found, key=lambda amount: amount.start))


def _ranges(text, found):
    """«Entre 60 y 80 mil» is one offer with two ends, and not two offers."""
    for high in found:
        for low in found:
            link = _TO.fullmatch(text[low.end:high.start]) if low.end <= high.start else None
            if (
                link and 1 < high.pesos / low.pesos <= 5
                and (_FROM.search(text[:low.start]) or link[1] != 'y') and (low.clear or high.clear)
            ):
                whole = Amount(low.pesos, high.per, True, low.start, high.end, until=high.pesos)
                return [amount for amount in found if not _inside([(low.start, high.end)], amount.start, amount.end)] + [whole]
    return found


def charged_by(text):
    """The units it talks about charging by, with or without an amount next to them: «¿cuánto la hora?»."""
    return {
        unit for unit, words in _UNIT_WORDS.items()
        if re.search(rf'(?:\b(?:la|el|por|x|al|cada)\s+|/\s*){words}\b', text)
        or (unit == UNIT and re.search(r'\bc/u\b|\bcada\s', text))
    }


def _charged(text, start, end):
    for unit in (HOUR, DAY, METER, UNIT):
        if _AFTER[unit].match(text, end) or _BEFORE[unit].search(text[:start]):
            return unit
    return JOB


# --- Days ----------------------------------------------------------------------------------

_WEEKDAYS = {'lunes': 0, 'martes': 1, 'miercoles': 2, 'jueves': 3, 'viernes': 4, 'sabado': 5, 'domingo': 6}
_MONTHS = {
    name: number for number, name in enumerate((
        'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre',
        'diciembre',
    ), start=1)
} | {'setiembre': 9}
CALENDAR_WORDS = frozenset(_WEEKDAYS) | frozenset(_MONTHS)
_WEEKDAY = '|'.join(_WEEKDAYS)
_MONTH = '|'.join(_MONTHS)
_NOT_A_DAY = (
    r'(?!\d|[.,]\d|\s*(?:%|:|mil\b|k\b|lucas\b|barras\b|millon|metros?\b|m2\b|pesos\b|piso\b|[ap]m\b'
    rf'|y\s+(?:media|cuarto)\b|de\s+(?:la\s|(?:{_MONTH})\b)))'
)
# A date further than this is not a plan: «el 5 de diciembre le pagué», said on the 20th.
FARTHEST = timedelta(days=300)
# «En ocho días» is in a week, and «en quince», in two.
_SAID_DAYS = {8: 7, 15: 14}

_DAYS = re.compile('|'.join((
    r'\b(?P<iso>20\d\d-\d\d-\d\d)\b',
    r'\b(?P<office>lunes\s+a\s+(?:viernes|sabado|domingo))\b',
    rf'(?:\b(?P<date_weekday>{_WEEKDAY})\s+)?\b(?P<date_day>\d{{1,2}}|primero|1ro)\s+de\s+(?P<month>{_MONTH})\b'
    r'(?:\s+del?\s+(?P<year>20\d\d)\b)?',
    # «1/2» and «3/4» are inches more often than dates.
    r'(?<![\d/.])(?P<slash_day>\d{1,2})/(?P<slash_month>\d{1,2})(?:/(?P<slash_year>20\d\d|\d\d))?(?![\d/])',
    rf'\b(?P<number_weekday>{_WEEKDAY})\s+(?P<number_day>\d{{1,2}})\b{_NOT_A_DAY}',
    rf'(?P<vague>\b(?:los|cada|ultimo|primer|segundo|tercer)\s+)?(?P<other>\botro\s+)?\b(?P<weekday>{_WEEKDAY})\b'
    r'(?P<next_week>\s+de\s+la\s+(?:otra|proxima|siguiente)(?:\s+semana)?|\s+de\s+la\s+semana\s+(?:que\s+viene|entrante))?'
    r'(?P<past>\s+pasad[oa]\b)?',
    r'\b(?P<after_tomorrow>pasado\s+manana)\b',
    r'(?<!\bla )(?<!\besta )(?<!\buna )(?<!\bhasta )\b(?P<tomorrow>manana)\b',
    r'\b(?P<today>hoy(?!\s+en\s+dia)|esta\s+(?:tarde|noche|manana))\b',
    rf'\b(?:el|al|del|este)\s+(?:dia\s+)?(?P<alone>\d{{1,2}}|primero|1ro)\b{_NOT_A_DAY}',
    r'\b(?:en|dentro\s+de)\s+(?P<count>\d{1,2})\s+(?P<what>dias?|semanas?)\b',
)))


def days(text, said_on):
    """Every day the text names, as a date counted from the day of the message. «La otra semana» is not a day."""
    found = []
    for match in _DAYS.finditer(text):
        day = _day(match, said_on)
        if day is not None and day - said_on <= FARTHEST:
            found.append(Day(day, match.start(), match.end()))
    return found


def _day(match, said_on):
    said = match.groupdict()
    if said['iso']:
        return _dated(said_on, int(said['iso'][8:]), int(said['iso'][5:7]), said['iso'][:4])
    if said['office']:
        return None
    if said['month']:
        found = _dated(said_on, _number(said['date_day']), _MONTHS[said['month']], said['year'])
        return found if _is(found, said['date_weekday']) else None
    if said['slash_day']:
        day, month = int(said['slash_day']), int(said['slash_month'])
        if month > 12 or (day < month and month in (2, 4, 8) and not said['slash_year']):
            return None
        return _dated(said_on, day, month, said['slash_year'])
    if said['number_day']:
        # «El lunes 5», when the 5th is a Tuesday, is no day: nobody can tell which one it is.
        found = _next_number(said_on, int(said['number_day']))
        return found if _is(found, said['number_weekday']) else None
    if said['weekday']:
        return None if said['vague'] or said['past'] else _weekday(said, said_on)
    if said['after_tomorrow']:
        return said_on + timedelta(days=2)
    if said['tomorrow']:
        return said_on + timedelta(days=1)
    if said['today']:
        return said_on
    if said['alone']:
        return _next_number(said_on, _number(said['alone']))
    count = int(said['count'])
    if said['what'].startswith('semana'):
        return said_on + timedelta(weeks=count)
    return said_on + timedelta(days=_SAID_DAYS.get(count, count))


def _weekday(said, said_on):
    weekday = _WEEKDAYS[said['weekday']]
    if said['next_week']:
        return said_on + timedelta(days=7 - said_on.weekday() + weekday)
    # On a Friday, «el viernes» is the next one: today is «hoy».
    ahead = (weekday - said_on.weekday() - 1) % 7 + 1
    # And «el otro viernes» is the one after the next, except on a Friday.
    return said_on + timedelta(days=ahead + (7 if said['other'] and ahead < 7 else 0))


def _next_number(said_on, day):
    """The first day with that number from today on; None if no month has it."""
    if not 1 <= day <= 31:
        return None
    current = said_on
    while current.day != day:
        current += timedelta(days=1)
    return current


def _dated(said_on, day, month, year):
    try:
        if year:
            return date(int(year) + (2000 if len(year) == 2 else 0), month, day)
        found = date(said_on.year, month, day)
        return found if found >= said_on else date(said_on.year + 1, month, day)
    except ValueError:  # the 31st of November
        return None


def _is(day, weekday):
    return day is not None and (weekday is None or day.weekday() == _WEEKDAYS[weekday])


def _number(written):
    return 1 if written in ('primero', '1ro') else int(written)


# --- Hours ---------------------------------------------------------------------------------

_CLOCK = re.compile(
    r'(?<![\d/#$-])(?<!\d[.,:x])(?<!\d x )(?P<hour>\d{1,2})'
    r'(?::(?P<minutes>[0-5]\d)(?!\d)|\s+y\s+(?P<part>media|cuarto|[1-5][05]|5)\b)?(?!\d|[.,]\d|\s*x\s*\d)'
    r'(?:\s*(?:(?P<am>am\b|de\s+la\s+(?:manana|madrugada)\b)|(?P<pm>pm\b|de\s+la\s+tarde\b)'
    r'|(?P<night>de\s+la\s+noche\b)|(?P<noon>m\b(?!\s*\d)|del\s+(?:dia|mediodia)\b)))?'
)
_NOON = re.compile(r'\b(?:al\s+)?medio\s?dia\b')
_NOT_AN_HOUR = re.compile(
    r'\s*(?:%|(?:mil|k|lucas|barras|millon(?:es)?|palos?|pesos|metros?|mts?|m2|horas?|dias?|semanas?|mes|meses'
    rf'|minutos?|anos?|de\s+(?:{_MONTH}))\b)'
)
# What makes a number an hour, and what makes it «after» or «before».
_SAYS_HOUR = re.compile(r'\b(?:a|desde|hasta|de|sobre|hacia|tipo|para|pasadas)\s+las?\s+$|\btipo\s+$')
_SAYS_AFTER = re.compile(r'\b(?:despues\s+de|luego\s+de|a\s+partir\s+de|desde|pasadas)\s+(?:las?\s+)?$')
_SAYS_BEFORE = re.compile(r'\b(?:antes\s+de|hasta|a\s+mas\s+tardar(?:\s+a)?)\s+(?:las?\s+)?$')
_ONWARDS = re.compile(r'\s*(?:en|para)\s+adelante\b')
_OPENS = re.compile(r'\b(?:entre|de|desde)\s+(?:las?\s+)?$')
_LINKS = re.compile(r'\s*(?:y|a|o|hasta)\s+(?:las?\s+)?')
_PARTS = {
    MORNING: re.compile(r'\b(?:(?:en|por)\s+la\s+manana|esta\s+manana|(?:bien\s+)?tempran\w+|a\s+primera\s+hora)\b'),
    AFTERNOON: re.compile(r'\b(?:(?:en|por)\s+la\s+tarde(?:cita)?|esta\s+tarde|de\s+tarde)\b'),
    EVENING: re.compile(r'\b(?:(?:en|por)\s+la\s+noche(?:cita)?|esta\s+noche|de\s+noche)\b'),
}


@dataclass(frozen=True)
class _Clock:
    options: frozenset
    clear: bool
    span: tuple


def moments(text):
    """Every hour or part of the day the text can mean."""
    clocks, found, skip = _clocks(text), [], False
    for place, clock in enumerate(clocks):
        if skip:
            skip = False
            continue
        start, end = clock.span
        after = clocks[place + 1] if place + 1 < len(clocks) else None
        if after and _OPENS.search(text[:start]) and _LINKS.fullmatch(text[end:after.span[0]]):
            found.append(Moment(BETWEEN, (clock.options, after.options), True, start, after.span[1]))
            skip = True
            continue
        kind = (
            AFTER if _SAYS_AFTER.search(text[:start]) or _ONWARDS.match(text, end)
            else BEFORE if _SAYS_BEFORE.search(text[:start]) else AT
        )
        found.append(Moment(kind, (clock.options,), clock.clear or kind != AT, start, end))
    for part, words in _PARTS.items():
        found += [Moment(part, (), True, match.start(), match.end()) for match in words.finditer(text)]
    return sorted(found, key=lambda moment: moment.start)


def _clocks(text):
    taken = [match.span() for match in _DAYS.finditer(text)]
    found = [_Clock(frozenset({NOON}), True, match.span()) for match in _NOON.finditer(text)]
    for match in _CLOCK.finditer(text):
        hour, end = int(match['hour']), match.end()
        if hour > 24 or _NOT_AN_HOUR.match(text, end):
            continue
        clear = bool(
            match['minutes'] or match['part'] or match['am'] or match['pm'] or match['night'] or match['noon']
            or _SAYS_HOUR.search(text[:match.start()])
        )
        # «Mejor 10» can be an hour; «4 ventanas» and the 18 of «el viernes 18» cannot.
        if clear or not (hour > 12 or _inside(taken, *match.span()) or _IS_A_THING.match(text, end)):
            found.append(_Clock(_minutes(match), clear, match.span()))
    return sorted(found, key=lambda clock: clock.span)


def _minutes(match):
    """The minutes of the day it can be: «a las 8» is 8:00 or 20:00 unless something says which."""
    hour = int(match['hour'])
    minutes = int(match['minutes'] or {'media': '30', 'cuarto': '15'}.get(match['part'], match['part']) or 0)
    if hour > 12 or hour == 0:
        return frozenset({hour % 24 * 60 + minutes})
    early, late = hour % 12 * 60 + minutes, hour % 12 * 60 + NOON + minutes
    if match['am'] or (match['night'] and hour == 12):
        return frozenset({early})
    if match['pm'] or match['night'] or match['noon'] or early < EARLIEST:
        return frozenset({late})
    return frozenset({early, late})


# --- Materials -----------------------------------------------------------------------------

_GOODS = (
    r'(?:material(?:es)?|repuestos?|insumos|pinturas?|cemento|arena|ladrillos?|bloques?|varillas?|baldosas?|ceramica'
    r'|pego|tub(?:o|eria)s?|cables?|tomas?|maderas?|triplex|chapas?|llaves?|lamparas?|bombillos?|masilla|estuco'
    r'|herrajes?|bisagras?|tornillos?|griferia|breakers?|laminas?|vidrios?)'
)
_NAMES_GOODS = re.compile(rf'\b(?:{_GOODS}|mano\s+de\s+obra|incluid[oa]s?|incluye|facturas?|a\s+todo\s+costo|todo\s+puesto)\b')
_THE = r'(?:los\s+|las\s+|el\s+|la\s+)?'
_NOT_INCLUDED = re.compile(
    rf'\bsin\s+{_THE}{_GOODS}\b|\bno\s+(?:incluye|esta\w*\s+incluid\w+)|\bmano\s+de\s+obra\b'
)
_PAID_APART = re.compile(
    rf'\b{_GOODS}\s+(?:\w+\s+){{0,3}}(?:a\s*parte|por\s+separado)\b|\b(?:mas|aparte\s+de)\s+{_THE}{_GOODS}\b'
    rf'|\b{_GOODS}\s+se\s+(?:los?|las?)\s+(?:pago|cobro)\b|\bfacturas?\b'
)
_APART = re.compile(r'\b(?:a\s*parte|por\s+separado)\b')
_IN_THE_PRICE = re.compile(
    rf'\bcon\s+(?:(?:todos\s+)?{_THE}(?:material(?:es)?|repuestos?|insumos|pintura)|{_GOODS})\b|\bcon\s+todo\b|\bincluid[oa]s?\b|\bincluye\b'
    r'|\ba\s+todo\s+costo\b|\btodo\s+puesto\b'
)
_THEM = r'(?:los?|las?)'
_YOU = r'(?:usted(?:es)?|ud|tu|vos)'
_YOU_DO = r'(?:pon(?:e|en|ga|es)|compr(?:a|an|e|as)|tra(?:e|en|iga|es)|llev(?:a|an|e|as)|consig(?:a|ue|ues)|da|das)'
_I_DO = r'(?:pongo|compro|traigo|llevo|consigo|doy)'
# «La pone usted», «usted compra la pintura»; «los compro yo», «ya los tengo», «yo pongo la pintura».
_YOU_BRING = re.compile(
    rf'\b{_THEM}\s+{_YOU_DO}\s+{_YOU}\b|\b{_YOU}\s+(?:me\s+)?(?:{_THEM}\s+)?{_YOU_DO}\b|\bpor\s+su\s+cuenta\b'
)
_I_BRING = re.compile(rf'\b{_THEM}\s+{_I_DO}\b|\byo\s+(?:le\s+)?{_I_DO}\s+{_THE}{_GOODS}\b|\bpor\s+mi\s+cuenta\b')
_I_HAVE = re.compile(rf'\bya\s+(?:{_THEM}\s+)?(?:tengo|compre|consegui)\b')


def names_materials(text):
    return bool(_NAMES_GOODS.search(text))


def supplied_by(text, by_client, before=''):
    """
    Who puts the materials, as far as the words say: a set, because «sin materiales» leaves
    two ways open. Empty if the text does not say it. by_client: the client wrote it.
    before: what it answers to. After «¿los materiales van incluidos?», «eso va aparte» is enough.
    """
    if not names_materials(text) and not names_materials(before):
        return set()
    if by_client:
        client_brings, worker_brings = _I_BRING.search(text) or _I_HAVE.search(text), _YOU_BRING.search(text)
    else:
        client_brings, worker_brings = _YOU_BRING.search(text), _I_BRING.search(text)
    if client_brings and worker_brings:  # «¿los compro yo o los trae usted?»
        return set(SUPPLIED)
    if client_brings:
        return {CLIENT}
    if _PAID_APART.search(text) or (names_materials(before) and _APART.search(text)):
        return {APART}
    if _NOT_INCLUDED.search(text):
        return {APART, CLIENT}
    if _IN_THE_PRICE.search(text):
        return {INCLUDED}
    return {INCLUDED, APART} if worker_brings else set()
