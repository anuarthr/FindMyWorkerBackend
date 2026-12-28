"""
What one message does in a conversation, as far as its words say: what it offers, what it
turns down, and whether it answers yes, no or «lo voy a pensar».

rules.py reads a whole chat with it. reading.py uses it to look for what contradicts the
model: an agreement cannot rest on a message that puts the answer off or brings another price.

They are lists of words, not a grammar. What they miss counts as nothing said: a «yes» in
other words is not seen, and an irony is taken for what it says.
"""
import re
from dataclasses import dataclass
from itertools import groupby

from .values import (
    AFTERNOON, DATE, EVENING, MATERIALS, MORNING, NOON, PRICE, TIME, TOPICS, Amount, Day, Moment, amounts, days, moments,
    plain, supplied_by,
)

# How much a yes takes. «Sí» answers what was asked; «listo» takes what the other has just
# proposed; «hagámosle» takes it even if the person had said that they would think about it.
NO_ANSWER, YES, FINE, DEAL = range(4)

_PARTS = {MORNING: range(0, NOON), AFTERNOON: range(NOON, 19 * 60), EVENING: range(18 * 60, 24 * 60)}


@dataclass(frozen=True)
class Offer:
    topic: str
    reading: object  # an Amount, a Day, a Moment or the set of who can put the materials
    asked: bool  # inside a question: «¿puede el sábado?»
    sentence: int
    clause: int  # which part of the message it is in: the places of a reading are counted inside it


@dataclass(frozen=True)
class Said:
    text: str  # as plain() leaves it
    turn: int  # it changes when the other person writes
    before: str  # what the other person wrote in the turn before
    asked: bool  # that turn ended with a question
    offers: tuple
    denied: tuple  # the readings with a «no» next to them: «hoy no», «a las 8 no puedo»
    mentions: tuple  # every reading of the text, whatever it does with it
    yes: int
    no: bool  # a plain «no», that can answer a question about another thing
    refuses: bool  # «muy caro», «no me sirve»: it turns down what the other proposed
    later: bool
    calls_off: tuple  # the topics whose agreement it takes back: «no voy a poder ir»
    either: bool  # «el sábado o el domingo»
    asks: bool  # it ends with a question

    def offered(self, topic):
        return [offer for offer in self.offers if offer.topic == topic]


def read(chat):
    """What each line of a conversation says, by its number."""
    said, before, asked = {}, '', False
    for turn, (_, lines) in enumerate(groupby(chat.lines, key=lambda line: line.side)):
        texts = []
        for line in lines:
            last = said[line.number] = _read(line, turn, before, asked)
            texts.append(last.text)
        before, asked = ' '.join(texts), last.asks
    return said


def _read(line, turn, before, answering):
    text = plain(line.text)
    offers, denied, yes, number = [], [], NO_ANSWER, 0
    mentions = [*amounts(text), *days(text, line.said_on), *moments(text)]
    no = refuses = later = either = asks = False
    for order, sentence in enumerate(_SENTENCES.split(text)):
        asked = '?' in sentence
        clauses = [clause for clause in _CLAUSES.split(sentence) if clause.strip()]
        for place, clause in enumerate(clauses):
            number += 1
            found = _readings(clause, line)
            mentions += [reading for _, reading in found]
            either = either or _alternatives(found, clause)
            if _BOUND.search(clause):
                # «Antes del viernes no puedo» says neither yes nor no to the Friday.
                found = [(topic, reading) for topic, reading in found if topic != DATE]
                if not found:
                    continue
            says_no = bool(_NO.search(_HARMLESS.sub(' ', clause))) and (not asked or clause.strip(' ?.!¿') == 'no')
            if says_no and found:
                denied += [reading for _, reading in found]
            else:
                offers += [
                    Offer(topic, reading, asked, order, number) for topic, reading in found
                    if _is_an_offer(reading, clause) and not _about_other(topic, clause)
                ]
            if asked and place == len(clauses) - 1:
                continue
            if not found:
                refuses = refuses or _refuses(clause, says_no)
                no = no or bool(says_no and _PLAIN_NO.match(_LEAD.sub('', clause)))
            later = later or bool(_LATER.search(clause))
            yes = max(yes, _yes(clause, says_no))
        # «80 mil. ¿Le parece?» asks about the 80 mil, and «80 mil. ¿Es en el centro?» does not.
        asks = asked and not _ASKS_APPROVAL.search(sentence)
    supplied = supplied_by(text, line.by_client, before)
    if supplied:
        offers.append(Offer(MATERIALS, frozenset(supplied), '?' in text, order, number))
        mentions.append(frozenset(supplied))
    return Said(
        text=text, turn=turn, before=before, asked=answering, offers=tuple(offers), denied=tuple(denied),
        mentions=tuple(mentions), yes=NO_ANSWER if later else yes, no=no, refuses=refuses, later=later,
        calls_off=_calls_off(text), either=either, asks=asks,
    )


def matches(value, reading):
    """Whether a reading can mean a value as the API gives it: 80 mil and {'amounts': [80000], 'per': 'job'}."""
    if isinstance(reading, Amount):
        return reading.pesos_said == value['amounts']
    if isinstance(reading, Day):
        return reading.date.isoformat() == value['date']
    if isinstance(reading, Moment):
        return reading.is_at(value['kind'], [minutes(hour) for hour in value['hours']])
    return value['who'] in reading


def in_part(value, kind):
    """Whether the hours of a value are in that part of the day: who says «en la mañana» does not object to the 9."""
    return kind in _PARTS and bool(value['hours']) and all(minutes(hour) in _PARTS[kind] for hour in value['hours'])


def topic_of(reading):
    return {Amount: PRICE, Day: DATE, Moment: TIME}.get(type(reading), MATERIALS)


def minutes(hour):
    """«08:30» as minutes of the day."""
    return int(hour[:2]) * 60 + int(hour[3:])


def _readings(clause, line):
    return [(topic_of(reading), reading) for reading in (*amounts(clause), *days(clause, line.said_on), *moments(clause))]


def _is_an_offer(reading, clause):
    """A bare number is one if it opens the clause or follows «en», «por», «mejor»...: «en 90 se lo hago», «unas 4 o 5» is not."""
    if getattr(reading, 'clear', True):
        return True
    return bool(_BEFORE_A_NUMBER.fullmatch(clause[:reading.start])) or bool(_NEXT_TO.search(clause[:reading.start]))


def _alternatives(found, clause):
    """Whether it leaves two days or two hours to choose from."""
    when = [reading for topic, reading in found if topic in (DATE, TIME)]
    return any(
        type(one) is type(other) and _OR.fullmatch(clause[one.end:other.start]) for one, other in zip(when, when[1:])
    )


# A full stop inside «1.200.000» or «8:30» does not end anything.
_SENTENCES = re.compile(r'(?<=[.!?;])\s+')
_CLAUSES = re.compile(r'(?<!\d),|,(?!\d)|:(?!\d)|\b(?:pero|aunque|porque|sino)\b')
_NEXT_TO = re.compile(r'\b(?:en|por|a|son|serian?|sea|los|mejor|digamos|como|tipo|menos\s+de)\s+$')
_OR = re.compile(r'\s*\bo\s+(?:el\s+|la\s+|a\s+las?\s+)?')

_NO = re.compile(r'\b(?:no|tampoco)\b')
# A «no» that turns nothing down: «no hay problema», «55 y no se hable más», «si no llueve», «menos de 80 no puedo».
_HARMLESS = re.compile(
    r'\bno\s+(?:hay\s+(?:problema|lio|cuidado|de\s+que)|se\s+preocupe|te\s+preocupes|importa|pasa\s+nada|(?:me\s+)?falle'
    r'|se\s+(?:hable|diga)\s+mas|hablemos\s+mas|mas|da\s+espera|es\s+mas)\b'
    r'|\b(?:si|como|por\s+que)\s+no\b|\bmenos\s+de\s.{1,20}\bno\b|\bno\b(?=.{1,20}\bmenos\s+de\b)'
)
_BOUND = re.compile(r'\b(?:antes|despues)\b.*\bno\b|\bno\b.*\b(?:antes|despues)\b')
_REFUSAL = re.compile(
    r'\b(?:muy|tan|demasiado|bastante)\s+(?:car[oa]|alt[oa])\b|\bcarisim[oa]\b|\best[ae]\s+(?:car[oa]|alt[oa])\b'
    r'|\bni\s+loc[oa]\b|\bimposible\b|\bpor\s+ese\s+precio\b|\bdejemos(?:lo)?\s+asi\b|\bolvidel[oa]\b'
)
_ASKS_APPROVAL = re.compile(
    r'\b(?:le|te|les)\s+(?:parece|sirve|queda|cuadra|gusta|conviene|suena)\b'
    r'|\b(?:de\s+acuerdo|esta\s+bien|que\s+dice|que\s+opina|acepta|listo|ok|vale|si|no)\s*\?'
)
_PLAIN_NO = re.compile(r'no(?:\s*[.!]*$|\s+(?:senora?|gracias|maestro|jefe|don|dona|\[nombre\]|que\s+va)\b)')
_NOT_THIS = re.compile(
    r'\bno\s+(?:\w+\s+)?(?:puedo|podria|alcanzo|sirve|da|queda|parece|cuadra|conviene|alcanza|acepto|voy|creo|quiero)\b'
)

# «Qué pena, no voy a poder ir» takes back the day; «ya conseguí a otro», everything. «Cancelar»
# is also to pay here, so it only counts next to what is called off.
_NO_VISIT = re.compile(
    r'\bno\s+(?:(?:le|te)\s+)?(?:voy\s+a\s+poder|podre|puedo|alcanzo\s+a|voy\s+a)\s+(?:ir|pasar|llegar|asistir|cumplir(?:le)?)\b'
    r'|\bcancel\w+\s+(?:la\s+)?(?:visita|cita)\b'
)
_NO_JOB = re.compile(
    r'\bya\s+no\s+(?:lo\s+|la\s+)?(?:necesito|quiero)\b|\bya\s+(?:consegui|encontre|contrate)\s+(?:a\s+)?(?:otr[oa]|alguien|quien)\b'
    r'|\bcancel\w+\s+(?:el\s+)?(?:trabajo|servicio|arreglo|todo)\b'
)

# «Le pago el viernes», «trabajo hasta las 12», «le hago la orden esta noche»: a day or an hour, but not of the visit.
_NOT_THE_VISIT = re.compile(
    r'\b(?:trabajo|pago|pagan|consign\w+|transfier\w+|(?:le|te|me|lo|la)\s+(?:aviso|avisa|escribo|llamo|llama|confirmo|mando)'
    r'|orden(?:es)?|cumple\w*)\b'
)
# «Le adelanto 50 mil», «50 mil para empezar y 50 mil al terminar»: money, but not what the job costs.
_NOT_THE_PRICE = re.compile(
    r'\b(?:adelant\w+|anticip\w+|abon\w+|inicial|domicilio|transporte|multa|mitad|saldo|resto|de\s+entrada'
    r'|para\s+(?:empezar|comenzar|arrancar)|al\s+(?:terminar|final|acabar|entregar))\b'
)

# What people say before answering: «jaja va», «uff bueno», «ah ok».
_LEAD = re.compile(
    r'^(?:[\s¡!¿?.\-]|(?:(?:ja)+j?|(?:je)+|u+f+|u+y+|ay(?:\s+dios(?:\s+mio)?)?|a+h+|oh+|eh|ey|m{2,}|pues|entonces|hola'
    r'|buen[oa]s?\s+(?:dias?|tardes?|noches?)|buenas|muchas\s+gracias|gracias)\b)+'
)
_SAYS_YES = re.compile(
    r'(?:claro|aja|asi\s+es|correcto|exacto|eso\s+es|por\s+supuesto|obvio|efectivamente|tal\s+cual|cierto|sip)\b'
    r'|si+\b(?=\s*[.!]*$|\s+(?:senora?|don|dona|\[nombre\]|por\s+favor|claro|puedo|podemos|me\s|dale|ok|listo|perfecto|esta'
    r'|maestro|jefe|seguro|gracias|correcto|el|la|manana|hoy)\b)'
)
_SAYS_FINE = re.compile(
    r'(?:listo|ok(?:ey|ay|i)?|dale|vale(?!\s+(?:como|los|unos|la|el|\$|\d))|perfecto|bueno|sale(?!\s+(?:en|a|por|\$|\d))|hecho'
    r'|venga|excelente|super|genial|buenisimo|chevere|breve|copiado|anotado|agendado|queda\s+(?:anotado|agendado)|con\s+gusto'
    r'|va(?=\s*[.!]*$|\s+pues\b))\b|👍|👌|✅|🤝'
)
_SAYS_DEAL = re.compile(
    r'\b(?:de\s+acuerdo|de\s+una(?!\s+(?:vez|sola|forma|manera))|me\s+parece(?!\s+(?:que|car|much|alt))|me\s+sirve|me\s+gusta'
    r'|(?:me\s+)?queda\s+(?:bien|perfecto)|hagamos(?:le|lo)|haga(?:le|lo)|acepto|trato\s+hecho|(?:lo|la|los|las|te)\s+esper(?:o|amos)'
    r'|nos\s+vemos|quedamos\s+(?:asi|en\s+eso)|confirmad[oa]|(?<!le\s)(?<!te\s)confirmo|cerrado|esta\s+bien)\b'
)
_LATER = re.compile(
    r'\bvoy\s+a\s+(?:pensar\w*|mirar\w*|consultar\w*|ver|revisar\w*|hablar\w*|preguntar\w*)\b'
    r'|\blo\s+(?:pienso|consulto|reviso|miro|hablo|hablamos)\b'
    r'|\bdeje?me\s+(?:\w+\s+)?(?:pensar\w*|consultar\w*|ver|mirar\w*|revisar\w*|hablar\w*|preguntar\w*)\b'
    r'|\b(?:le|te)\s+(?:aviso|escribo|confirmo)\b(?!\s+(?:cuando|al|apenas|que|en\s+cuanto|antes|por|porque|para|de|desde))'
    r'|\bme\s+(?:avisa|escribe|confirma)\b(?!\s+(?:cuando|al|si))'
    r'|\btendria\s+que\s+(?:ver|mirar|revisar)\w*|\bdepende\b|\b(?:todavia|aun)\s+no\s+se\b|\bno\s+se\s+todavia\b'
    r'|\b(?:despues|luego|mas\s+tarde)\s+(?:le|te)\s+(?:digo|cuento)\b'
)


_BEFORE_A_NUMBER = re.compile(rf'(?:{_LEAD.pattern})?(?:(?:bueno|listo|ok|vale|dale|va|no)\s+)*')


def _about_other(topic, clause):
    return bool((_NOT_THE_PRICE if topic == PRICE else _NOT_THE_VISIT).search(clause))


def _refuses(clause, says_no):
    return bool(_REFUSAL.search(clause) or (says_no and _NOT_THIS.search(clause)))


def _calls_off(text):
    return TOPICS if _NO_JOB.search(text) else (DATE, TIME) if _NO_VISIT.search(text) else ()


def _yes(clause, says_no):
    if says_no:
        return NO_ANSWER
    if _SAYS_DEAL.search(clause):
        return DEAL
    start = _LEAD.sub('', clause)
    if _SAYS_FINE.match(start):
        return FINE
    return YES if _SAYS_YES.match(start) or re.search(r'\bsi[.!]*$', clause) else NO_ANSWER
