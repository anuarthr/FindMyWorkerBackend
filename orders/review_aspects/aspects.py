"""
The four aspects, how a review is split into sentences and how what the
sentences say becomes one answer for the review.

Both readers, the word lists and the trained model, go through here, so a
difference between their scores comes from how they read a sentence.
"""
import re
from dataclasses import dataclass

# The names the agent already uses for what a person asks for (hiring_agent/asked.py).
ASPECTS = ('puntualidad', 'limpieza', 'buen trato', 'honradez')
GOOD, BAD, NONE = 'bien', 'mal', 'no menciona'
LABELS = (GOOD, BAD, NONE)

# A period needs a space or a capital letter after it: «4.5» and «45.000» stay whole.
_ENDS = re.compile(r'(?<=[.!?…;])\s+|(?<=[.!?])(?=[A-ZÁÉÍÓÚÑ¡¿])|\n+')
# Where a sentence turns: «trabaja muy bien, | pero llegó tarde».
_TURNS = re.compile(
    r'[\s,(]+(?=(?:pero|aunque|sin embargo|no obstante|eso s[ií]|en cambio|solo que|lo [uú]nico|'
    r'lo malo|l[aá]stima que|a pesar de|pese a)\b)',
    re.IGNORECASE,
)
# «Aunque llegó tarde, | el trabajo quedó perfecto»: the turn is the comma.
_CONCESSION = re.compile(r'((?:aunque|a pesar de|pese a)\b[^,]*),', re.IGNORECASE)


@dataclass(frozen=True)
class Reading:
    """What a review says of one aspect, and the sentence that says it."""

    label: str
    sentence: str = ''


def split_sentences(text):
    """
    The pieces that are read one by one, each one copied from the review as it
    is. A sentence that turns («pero», «aunque») is two pieces, because it often
    says something good and something bad.
    """
    pieces = []
    for sentence in _ENDS.split(text):
        for piece in _TURNS.split(sentence.strip()):
            concession = _CONCESSION.match(piece)
            if concession:
                pieces += [concession.group(1), piece[concession.end():]]
            else:
                pieces.append(piece)
    pieces = [piece.strip(' ,\t\r\n') for piece in pieces]
    return [piece for piece in pieces if re.search(r'\w', piece)]


def overall(labels):
    """
    One answer out of what each sentence says: BAD wins over GOOD. Who wants a
    punctual worker needs to know of the day they were late, even if the review
    also says that they were on time the other two.
    """
    labels = set(labels)
    return BAD if BAD in labels else GOOD if GOOD in labels else NONE


def reading(sentences, answers):
    """
    The Reading of one aspect. answers has a (label, score) for each sentence;
    the one shown is the first with the best score among those with the answer.
    """
    label = overall(label for label, _ in answers)
    if label == NONE:
        return Reading(NONE)
    scores = [score if answer == label else -1 for answer, score in answers]
    return Reading(label, sentences[scores.index(max(scores))])


def together(first, second):
    """
    The Reading of two readers that check each other: badly if either of them
    says so, well only if both do. To say well of somebody a review complains
    about is the error that does the most harm.
    """
    if BAD in (first.label, second.label):
        return first if first.label == BAD else second
    return first if first.label == second.label else Reading(NONE)
