"""
The reviews: what the model learns from and what both readers are measured on.

train   data/train.json: the model learns from it, and the word lists of
        rules.py were written looking at it.
dev     data/dev.json: choose the configuration of the model with it.
test    data/test.json: only report it. It was fixed before the first
        measurement, and baseline.json keeps its fingerprint.

Each review says what it is about with mentions: an aspect, whether it speaks
well or badly of it, and the words that say so, copied from the review. A
sentence says what the mentions inside it say. No review is a real customer's.
"""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .aspects import overall

DATA_DIR = Path(__file__).resolve().parent / 'data'
SPLITS = ('train', 'dev', 'test')

# What makes a review hard, or that it is not.
KINDS = {
    'directa': 'lo dice con las palabras de siempre: «llegó tarde»',
    'negacion': 'el sentido depende de una negación: «nunca llegó tarde»',
    'mixta': 'algo bueno y algo malo: «trabaja muy bien, pero llegó tarde»',
    'general': 'no toca ningún aspecto: «excelente trabajo»',
    'ajena': 'palabras del aspecto que no hablan del trabajador: «la tubería estaba sucia»',
    'implicita': 'lo cuenta sin las palabras del aspecto: «me tocó trapear después»',
}


@dataclass(frozen=True)
class Mention:
    aspect: str
    label: str  # GOOD or BAD
    quote: str


@dataclass(frozen=True)
class Example:
    id: str
    split: str
    kind: str
    text: str
    mentions: tuple

    def answer(self, aspect, sentence=None):
        """What the review says of an aspect or, given one of its sentences, what that sentence says."""
        return overall(
            mention.label for mention in self.mentions
            if mention.aspect == aspect and (sentence is None or mention.quote in sentence)
        )


def load(split):
    return [
        Example(
            id=item['id'],
            split=split,
            kind=item['kind'],
            text=item['text'],
            mentions=tuple(Mention(*mention) for mention in item['mentions']),
        )
        for item in _items(split)
    ]


def fingerprint(split):
    """The same for the same reviews and labels, whatever the line endings and spaces of the file."""
    content = json.dumps(_items(split), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def _items(split):
    return json.loads((DATA_DIR / f'{split}.json').read_text(encoding='utf-8'))['examples']
