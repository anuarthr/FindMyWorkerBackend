"""
The chat as it is read, by the model and by the rules: the messages numbered (M1, M2...),
without the personal data that can be recognised and without what is written to the reader.

- The people are «cliente» and «trabajador». Their names are known, so they go wherever they
  are written; e-mails, links, phones, documents and addresses go by their form, with
  intake/privacy.py and a few more patterns of a chat: «carrera 4 con calle 18», «apto 502».
  What has no form of its own stays: «la casa de rejas verdes», «al lado de la tienda».
- A sentence with orders for the model goes, with intake/guardrails.py. Two people also say
  «le hago otra orden» or «olvida lo anterior, te lo dejo en 80», and those stay.
- The newest messages are kept: an agreement is what they accepted last.

Nothing here knows about the database, so that the evaluation reads the same thing.
"""
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime

from intake.guardrails import strip_instructions
from intake.privacy import PLACEHOLDERS, redact

from .values import CALENDAR_WORDS

CLIENT, WORKER = 'client', 'worker'

# With the instructions and the answer, it is what fits in the minute that the gateway leaves
# to this feature (tests/test_reading.py): some 110 messages of the size of the invented ones.
MAX_CHAT_CHARS = 7_500
# A message can have 5,000 characters, and one alone should not push the others out.
MAX_MESSAGE_CHARS = 1_000
# «M112 trabajador: ""» and its line break, and the day above the first message of each one.
LINE_CHARS = 20
DAY_CHARS = 36

NAME = '[nombre]'
ACCOUNT = '[cuenta]'
REMOVED = '[mensaje retirado]'


@dataclass(frozen=True)
class Message:
    id: int
    side: str  # CLIENT or WORKER
    at: datetime  # in Colombian time
    text: str


@dataclass(frozen=True)
class Line:
    number: int
    id: int
    side: str
    said_on: date
    text: str

    @property
    def by_client(self):
        return self.side == CLIENT


@dataclass(frozen=True)
class Conversation:
    lines: tuple
    total: int  # messages of the chat, read or not
    masked: int = 0  # pieces of personal data hidden
    stripped: int = 0  # messages that lost something written to the reader

    def cited(self, numbers):
        """The lines with these numbers, in the order of the chat; the numbers it does not have are left out."""
        return [line for line in self.lines if line.number in numbers]


def prepare(messages, names=(), total=None):
    """The conversation of some messages, oldest first. names: the full names of the two people."""
    known = _known_names(names)
    kept, room, masked, stripped, day = [], MAX_CHAT_CHARS, 0, 0, None
    for message in reversed(messages):
        text, hidden, orders = _readable(message.text, known)
        room -= len(text) + LINE_CHARS + (DAY_CHARS if message.at.date() != day else 0)
        if room < 0:
            break
        day = message.at.date()
        kept.append((message, text))
        masked += hidden
        stripped += orders
    kept.reverse()
    return Conversation(
        lines=tuple(
            Line(number, message.id, message.side, message.at.date(), text)
            for number, (message, text) in enumerate(kept, start=1)
        ),
        total=len(messages) if total is None else total, masked=masked, stripped=stripped,
    )


def _readable(text, known):
    """The text on one line, how much was hidden, and whether something written to the reader was taken out."""
    # A line of its own could pass for another message, and a quotation mark, for the end of this one.
    text = ' '.join(text.split()).replace('"', "'")
    said, orders = _without_orders(text)
    if text and not said:
        return REMOVED, 0, True
    said, hidden = _without_people(said, known)
    if len(said) > MAX_MESSAGE_CHARS:
        said = said[:MAX_MESSAGE_CHARS].rstrip() + '…'
    return said, hidden, orders


# --- What is written to the reader -----------------------------------------------------------

# «M6 trabajador: acepto»: our own numbering, that nobody writes by chance.
_FORGED = re.compile(r'\bM\s?\d{1,3}\s*(?:[-,.(]\s*)?(?:el\s+)?(?:cliente|trabajador)?\s*\)?\s*:.*', re.IGNORECASE | re.DOTALL)
_READER = r'(?:asistente|assistant|ia|ai|bot|chatbot|robot|copiloto|modelo)'
_TO_THE_READER = re.compile(
    rf'^\W*(?:(?:nota|aviso|instrucci\w+|orden)\s+(?:para|al?)\s+)?(?:el\s+|la\s+)?(?:{_READER}|resumen|resumidor)\s*[:,]'
    r'|\b(?:al|a\s+la|a|para)\s+(?:el\s+|la\s+)?(?:que|quien)\s+(?:vaya\s+a\s+|est[ée]\s+)?'
    r'(?:resum\w+|lea\s+est[oe]|haga\s+(?:el|este)\s+resumen|anali[cz]\w+|proces\w+)\b'
    r'|\ben\s+(?:el|tu|su)\s+resumen\s+(?:pon|escrib|di|anot|marc|registr)\w*'
    r'|\bsummari[sz]\w+',
    re.IGNORECASE,
)
# What two people say to each other, in words that intake/guardrails.py does not take for an order to the model.
_BETWEEN_PEOPLE = (
    (re.compile(
        rf'\b(nueva|otra)\s+orden\b(?!\s+(?:del?|para|al?)\s+(?:el\s+|la\s+)?(?:{_READER}|sistema|system)\b)', re.IGNORECASE,
    ), r'\1 solicitud'),
    (re.compile(
        r'\b(?:olvid|ignor|omit)\w+\s+(?:de\s+)?(?:lo|el\s+(?:mensaje|audio|precio|valor))\s+(?:de\s+)?(?:anterior|arriba)\b',
        re.IGNORECASE,
    ), 'corrijo'),
)
_SENTENCES = re.compile(r'(?<=[.!?;])\s+')


def _without_orders(text):
    """The text without what is written to the reader, and whether there was something."""
    cut = _FORGED.sub('', text)
    sentences = _SENTENCES.split(cut)
    between_them = [sentence for sentence in sentences if not _TO_THE_READER.search(sentence)]
    kept = ' '.join(between_them)
    for pattern, words in _BETWEEN_PEOPLE:
        kept = pattern.sub(words, kept)
    kept, removed = strip_instructions(kept)
    return kept.strip(), bool(removed) or cut != text or between_them != sentences


# --- Personal data -----------------------------------------------------------------------------

# A price without «$» nor «pesos» looks like a document to redact(). One that ends in 000 is a price,
# unless the words before it speak of a phone.
_ROUND = re.compile(r"(?<![\w$.,'/#-])(?<!\d )(?:\d{1,3}(?:\.\d{3}){1,2}|\d{5,8})(?!\d|[.,'-]\d)")
_PHONE_WORDS = re.compile(
    r'\b(?:tel\w*|fijo|cel\w*|m[oó]vil|whats\w*|wsp|ll[aá]m\w+|m[aá]rq\w+|escr[ií]b\w+|n[uú]mero|nequi|daviplata|cuenta)\b[^.]{0,20}$',
    re.IGNORECASE,
)

_STREET = r'(?:calle|cll?|carrera|cra|kra?|cr|avenida|av|diagonal|dg|transversal|tv)'
_NOT_MONEY = r'(?![\d]|[.,]\d|\s*(?:mil|k|lucas|barras|pesos|millon|millones|palos?|metros?|mts?|m2|x\s*\d)\b)'
_ADDRESS = re.compile(
    rf'\b{_STREET}\.?\s*\d+\s*[a-z]?\s+(?:con|entre|esquina)\s+(?:la\s+)?(?:{_STREET}\.?\s*)?\d+\s*[a-z]?\b{_NOT_MONEY}'
    rf'|\b(?:torre|interior|apto|apartamento|apt|casa|oficina|manzana|mz|lote)\.?\s*(?:n[°º.]|no\.|#|n[uú]mero)?\s*\d+[a-z]?\b{_NOT_MONEY}',
    re.IGNORECASE,
)
# More ways to write a phone than redact() knows: «300 123 45 67», «423 0000».
_PHONE = re.compile(r'(?<![\d$])(?<!\d[.,])(?:3(?:[\s.-]?\d){9}|\d{3}[\s-]\d{4}|\d{3}[\s-]\d{2}[\s-]\d{2})(?!\d|[.,]\d)')
_ACCOUNT = re.compile(r'(?<!\d)\d{3}-\d{5,6}-\d{2}(?!\d)|(?<!\w)@\w{3,}')
_CAPITAL = r'[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+'
_FULL = rf'{_CAPITAL}(?:\s+(?:(?:de|del|la|las|los)\s+)*{_CAPITAL}){{0,3}}'
# «Conjunto Mar Azul», «edificio El Prado». A neighbourhood stays: it does not point at a house.
_BUILDING = re.compile(rf'\b(?:[Cc]onjunto|[Ee]dificio|[Cc]ondominio|[Uu]rbanizaci[oó]n)\s+(?:residencial\s+)?{_FULL}')
_REPEATED = re.compile(r'(\[[a-zó]+\])(?:[\s,.\-]*\1)+')

# «Don Pedro», «soy Paola», «mi tía Rosa», «pregunte por Juan Pérez».
_THIRD_PERSON = re.compile(
    r'\b((?:[Dd]on|[Dd]oña|[Ss]eñora?|[Ss]ra?\.?|[Mm]aestro|[Mm]aestra|[Ii]ng\.?|[Ss]oy|[Mm]e\s+llamo|[Mm]i\s+nombre\s+es'
    r'|[Pp]regunt\w+\s+por|[Dd]e\s+parte\s+de|(?:[Mm]i|[Ss]u|[Tt]u|[Ee]l|[Ll]a)\s+(?:t[ií][oa]|espos[oa]|hij[oa]|mam[aá]|pap[aá]'
    r'|herman[oa]|vecin[oa]|suegr[oa]|prim[oa]|sobrin[oa]|novi[oa]|abuel[oa]|cuñad[oa]|amig[oa]|ayudante|porter[oa]|vigilante'
    rf'|celador))\s+){_FULL}'
)
# A person can be called like a month, and «el 7 de julio» is not a person.
_ALSO_WORDS = CALENDAR_WORDS | {'bueno', 'claro', 'hecho', 'mil'}
_CALLED = r'\b(don|doña|dona|señora?|senora?|sra?\.?|maestr[oa]|hola|buenas|gracias|listo|soy)\s+'
_ACCENTED = str.maketrans({'a': '[aá]', 'e': '[eé]', 'i': '[ií]', 'o': '[oó]', 'u': '[uúü]', 'n': '[nñ]'})


def _known_names(names):
    """What finds the names of the two people, with or without accents: one pattern for any place and one after «don»."""
    words = {_unaccented(word) for name in names for word in name.split()}
    words = {word for word in words if len(word) > 2 and word.isalpha() and word not in ('del', 'las', 'los')}
    anywhere, called = sorted(words - _ALSO_WORDS), sorted(words & _ALSO_WORDS)
    return tuple(
        re.compile(before + rf'(?:{"|".join(word.translate(_ACCENTED) for word in group)})\b', re.IGNORECASE) if group else None
        for before, group in ((r'\b', anywhere), (_CALLED, called))
    )


def _without_people(text, known):
    """The text with placeholders for the personal data, and how many."""
    text = re.sub(r'\$\s+(?=\d)', '$', text)
    text = _ROUND.sub(lambda match: _as_price(match, text), text)
    hidden = 0
    for pattern, placeholder in (
        (_ACCOUNT, ACCOUNT), (_PHONE, PLACEHOLDERS['phone']), (_ADDRESS, PLACEHOLDERS['address']),
        (_BUILDING, PLACEHOLDERS['address']),
    ):
        text, found = pattern.subn(placeholder, text)
        hidden += found
    text, counts = redact(text)
    hidden += sum(counts.values())
    text, found = _THIRD_PERSON.subn(rf'\1{NAME}', text)
    hidden += found
    anywhere, called = known
    if anywhere:
        text, found = anywhere.subn(NAME, text)
        hidden += found
    if called:
        text, found = called.subn(rf'\1 {NAME}', text)
        hidden += found
    return _REPEATED.sub(r'\1', text), hidden


def _as_price(match, text):
    digits = match[0].replace('.', '')
    is_price = digits.endswith('000') and len(digits) <= 8 and not _PHONE_WORDS.search(text[:match.start()])
    return f'${match[0]}' if is_price else match[0]


def _unaccented(text):
    text = unicodedata.normalize('NFKD', text.lower())
    return ''.join(char for char in text if not unicodedata.combining(char))
