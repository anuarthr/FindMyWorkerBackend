"""
The sentences the model wrote, each with the passages it cites, for whoever reads them:
people, on the page of marking.html, or a model (review.py).

They come from the recorded answers that the code lets through, so they are the ones a
person would see. The ones of the dev questions are for tuning the reviewer. The others are
only for the final figure: nobody read them while tuning it.
"""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from ..writing import heading
from .answers import MORE, WRITTEN, answers_file, passages_of, questions_to_ask, read_json, replay

PAGE_TEMPLATE = Path(__file__).resolve().parent / 'marking.html'
# Which answers each half of the evaluation of the reviewer reads.
SENTENCES = {'dev': ('dev',), 'test': ('test', MORE)}


@dataclass(frozen=True)
class Sentence:
    question_id: str
    number: int  # its place in the answer, from 1
    question: str
    before: tuple  # the sentences of the same answer that come before it
    text: str
    passages: tuple  # the ones it cites

    @property
    def id(self):
        """Says nothing of where it comes from: whoever marks it should not guess."""
        return hashlib.sha256(f'{self.question_id}#{self.number}'.encode()).hexdigest()[:6]


def written_answers(split):
    """{question id: its sentences}, only of the answers that the app would show."""
    found = {}
    for part in SENTENCES[split]:
        items = read_json(answers_file(part)).get('items', {})
        for question in questions_to_ask(part):
            outcome, sentences, _ = replay(question, items[question.id])
            if outcome == WRITTEN:
                found[question.id] = _sentences(question, sentences)
    return found


def _sentences(question, written):
    sources = {passage.key: passage for passage in passages_of(question.id)}
    texts = [sentence['text'] for sentence in written]
    return tuple(
        Sentence(
            question_id=question.id, number=number, question=question.text, before=tuple(texts[:number - 1]),
            text=sentence['text'], passages=tuple(sources[key] for key in sentence['passages']),
        )
        for number, sentence in enumerate(written, start=1)
    )


def marking_page(split='test', parts=2):
    """
    The page where a person marks the sentences, whole in one file. It has no marks in it.

    The answers come shuffled, always in the same order, and the sentences of each one stay
    together. It splits them in parts of about the same length: marking them takes a while.
    """
    answers = written_answers(split)
    order = sorted(answers, key=lambda question_id: hashlib.sha256(question_id.encode()).hexdigest())
    total, groups = sum(map(len, answers.values())), [[] for _ in range(parts)]
    before = 0
    for question_id in order:
        groups[min(parts - 1, before * parts // total)] += [
            {
                'id': sentence.id, 'question': sentence.question, 'before': list(sentence.before), 'text': sentence.text,
                'passages': [{'heading': heading(passage), 'text': passage.text} for passage in sentence.passages],
            }
            for sentence in answers[question_id]
        ]
        before += len(answers[question_id])
    ids = [item['id'] for group in groups for item in group]
    if len(set(ids)) != len(ids):
        raise ValueError('two sentences have the same id: make it longer')
    data = json.dumps(groups, ensure_ascii=False).replace('<', '\\u003c')
    return PAGE_TEMPLATE.read_text(encoding='utf-8').replace('__DATA__', data)
