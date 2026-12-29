"""
The chat read without a model: what the words of messages.py add up to.

It is what answers without a key, without quota or with the model switched off, and what the
model is compared with. It goes through the messages once and keeps, for each topic, the last
thing that both took and the offer that stands: the one that the other person has not taken,
nor turned down, nor answered with another.

It says it in the same JSON as the model, and it goes through the same checks (reading.py).
"""
import math
import re
from dataclasses import dataclass, replace

from . import messages
from .messages import DEAL, FINE, NO_ANSWER, YES
from .reading import AGREED, PROPOSED, check
from .values import DATE, JOB, PRICE, TIME, TOPICS, charged_by

# A «listo» takes what the other person said in this many turns: «35 mil la hora», «¿cuántas
# horas?», «unas cuatro», «me parece» takes the 35 mil.
TURNS_BACK = 3
# «Mañana a mirar y el martes a empezar». With more days in one message, nobody can tell which ones.
MOST_DAYS = 2
# «Mejor 9», when they speak of 80 mil, is not a price.
HAGGLING = 4

_ASKS_PRICE = re.compile(r'\b(?:cuanto|precio|cobra|vale|cuesta|sale|valor)\b')
_ASKS_HOUR = re.compile(r'\ba\s+que\s+horas?\b|\bque\s+hora\b')
_LATE = re.compile(r'\b(?:noche|tarde)\b')


@dataclass(frozen=True)
class _Offer:
    values: list  # as the API gives them. More than one only for days
    side: str
    cited: list  # the numbers of its messages
    turn: int
    asked: bool
    either: bool
    put_off: bool = False


def read(chat):
    """The Reading of a chat: what its two people agreed and what is still proposed."""
    said = messages.read(chat)
    return check(answer(chat, said), chat, said)


def answer(chat, said):
    """The same in the shape of the model's answer, before the checks. said: messages.read(chat)."""
    topics = [_Topic(name) for name in TOPICS]
    for line in chat.lines:
        for topic in topics:
            topic.hear(line, said[line.number])
    return {topic.name: topic.answer() for topic in topics}


class _Topic:
    """The price, the day, the hour or the materials, as the conversation goes on."""

    def __init__(self, name):
        self.name = name
        self.agreed, self.cited = [], {}
        self.offer = None

    def hear(self, line, said):
        values, asked = self._offered(said)
        if self.name in said.calls_off and not said.offered(DATE) and not said.offered(TIME):
            self.agreed, self.cited, self.offer = [], {}, None
        theirs = self.offer if self.offer and self.offer.side != line.side else None
        if self.name == PRICE and len(values) > 1:
            # «100 mil es mucho, le doy 80 mil» repeats the price on the table to offer another one...
            values = [value for value in values if not (theirs and _same(value, theirs.values[0]))]
            if len(values) > 1:
                # ...and after «200 mil con material y 120 mil sin material», a «listo» would not say which one.
                self.offer = None
                return
        if not values:
            self._answer(line, said, theirs)
            return
        taken = [value for value in theirs.values if any(_same(value, other) for other in values)] if theirs else []
        if taken and asked and said.yes == NO_ANSWER:
            # «¿90 mil?» asks about it: now it is for the other to say yes.
            self.offer = replace(
                theirs, values=taken, side=line.side, cited=[*theirs.cited, line.number], turn=said.turn, asked=True,
            )
        elif taken:
            self._agree(theirs.values if said.yes >= FINE and not theirs.either else taken, theirs, line)
        elif self.agreed and all(any(_same(value, other) for other in self.agreed) for value in values):
            # Who repeats it adds nothing: the messages that agreed it are the first ones. And it turns down a change.
            self.offer = None
        else:
            either = said.either and len(values) > 1
            self.offer = _Offer(values, line.side, [line.number], said.turn, asked, either)

    def answer(self):
        found = [{**_as_model(value), **self.cited, 'status': AGREED} for value in self.agreed]
        if self.offer:
            cited = {'said_in': self.offer.cited, 'accepted_in': []}
            found += [{**_as_model(value), **cited, 'status': PROPOSED} for value in self.offer.values]
        return found

    def _answer(self, line, said, theirs):
        """A message that brings no value of this topic can still take, turn down or put off the one on the table."""
        if not theirs:
            return
        denied = any(
            messages.topic_of(reading) == self.name and messages.matches(value, reading)
            for reading in said.denied for value in theirs.values
        )
        # «No», after «80 mil. ¿Tiene escalera?», says nothing about the 80 mil.
        plain_no = said.no and said.yes == NO_ANSWER and not _answers_another(said, theirs)
        if denied or ((said.refuses or plain_no) and not said.offers):
            self.offer = None
        elif said.later:
            self.offer = replace(theirs, put_off=True)
        elif _takes(said, theirs):
            self._agree(theirs.values, theirs, line)

    def _agree(self, values, offer, line):
        self.agreed, self.cited, self.offer = list(values), {'said_in': offer.cited, 'accepted_in': [line.number]}, None

    def _offered(self, said):
        """The values that the message puts on the table, and whether it asks."""
        offers = said.offered(self.name)
        if self.name == PRICE:
            offers = self._prices(offers, said)
            values = self._amounts(offers, said)
        elif self.name == TIME:
            expected = self.offer or self.agreed or _ASKS_HOUR.search(said.before)
            offers = [offer for offer in offers if offer.reading.clear or expected]
            values = [_hour(offers, said)] if offers else []
        elif self.name == DATE:
            named = sorted({offer.reading.date.isoformat() for offer in offers})
            values = [{'date': day} for day in named] if len(named) <= MOST_DAYS else []
        else:
            offers = [offer for offer in offers if len(offer.reading) == 1]
            values = [{'who': next(iter(offer.reading))} for offer in offers]
        return values, any(offer.asked for offer in offers)

    def _prices(self, offers, said):
        """The offers that are a price: a bare number is one only while they haggle, and near the last price."""
        reference = self._reference()
        haggling = (reference or _ASKS_PRICE.search(said.before)) and not _ASKS_HOUR.search(said.before)
        least, most = (reference / HAGGLING, reference * HAGGLING) if reference else (10_000, math.inf)
        return [offer for offer in offers if offer.reading.clear or (haggling and least <= offer.reading.pesos <= most)]

    def _amounts(self, offers, said):
        """The different amounts of the last sentence that has one: «El tubo vale 25. En 90 se lo hago»."""
        values = []
        for readings in _apart([offer for offer in offers if offer.sentence == offers[-1].sentence]):
            value = _price(readings, self._reference(), said)
            if not any(_same(value, other) for other in values):
                values.append(value)
        return values

    def _reference(self):
        """The last price on the table: next to 2.500.000, «dos trescientos» is 2.300.000."""
        values = self.offer.values if self.offer else self.agreed
        return values[0]['amounts'][0] if values else None


def _takes(said, offer):
    """Whether a yes is for that offer."""
    if offer.either:
        return False  # «el sábado o el domingo», «listo»: which one?
    if offer.put_off:
        return said.yes == DEAL
    if said.turn - offer.turn > TURNS_BACK:
        return False
    return said.yes >= FINE or (said.yes == YES and not _answers_another(said, offer))


def _answers_another(said, offer):
    """Whether a «sí» or a «no» answers a question that is not about that offer: «80 mil. ¿Es en el centro?»."""
    return said.asked and not (offer.asked and offer.turn == said.turn - 1)


def _apart(offers):
    """The readings of each amount of a message: «2.300» is written once and can mean two prices."""
    groups, place = [], None
    for offer in offers:
        if groups and offer.clause == place and offer.reading.start < max(reading.end for reading in groups[-1]):
            groups[-1].append(offer.reading)
        else:
            groups.append([offer.reading])
        place = offer.clause
    return groups


def _price(readings, reference, said):
    """What an amount is. One written in a way that means several prices is the closest to the last one."""
    longest = max(reading.end - reading.start for reading in readings)
    chosen = min(
        (reading for reading in readings if reading.end - reading.start == longest),
        key=lambda reading: abs(math.log(reading.pesos / reference)) if reference else reading.pesos,
    )
    asked_by = charged_by(said.before) if _ASKS_PRICE.search(said.before) else set()
    per = next(iter(asked_by)) if chosen.per == JOB and len(asked_by) == 1 else chosen.per
    return {'amounts': chosen.pesos_said, 'per': per}


def _hour(offers, said):
    """The last hour of the message, or the part of the day if it has no hour."""
    chosen = next((offer.reading for offer in reversed(offers) if offer.reading.hours), offers[-1].reading)
    choose = max if _LATE.search(said.text) else min
    return {'kind': chosen.kind, 'hours': ['{:02d}:{:02d}'.format(*divmod(choose(hour), 60)) for hour in chosen.hours]}


def _same(value, other):
    """Whether two values are the same one. Who repeats a price does not repeat its unit."""
    if 'amounts' in value:
        return value['amounts'] == other['amounts']
    return value == other or ('kind' in value and messages.in_part(value, other['kind']))


def _as_model(value):
    """The model gives a day in the words of the chat; the rules already know which one it is."""
    return {'day': value['date']} if 'date' in value else dict(value)
