"""
The sentences the model wrote, each with the passages it cites, for whoever reads them:
people, on the page of marking.html, or a model (review.py).

They come from the recorded answers that the code lets through, so they are the ones a
person would see. The ones of the dev questions are for tuning the reviewer. The others are
only for the final figure: nobody read them while tuning it.
"""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..writing import heading
from .answers import MORE, WRITTEN, answers_file, passages_of, questions_to_ask, read_json, replay

PAGE_TEMPLATE = Path(__file__).resolve().parent / 'marking.html'
# Which answers each half of the evaluation of the reviewer reads.
SENTENCES = {'dev': ('dev',), 'test': ('test', MORE)}
# How marking.html writes each mark in the text that a person copies, and one line of it.
MARK_WORDS = {'sí': 'yes', 'en parte': 'partly', 'no': 'no', 'duda': 'unsure'}
COPIED_MARK = re.compile(rf'(?P<id>[0-9a-f]{{6}}) (?P<word>{"|".join(MARK_WORDS)})(?: \d+s)?(?:: (?P<comment>.+))?')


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


def read_marks(text, split='test'):
    """
    What a person marked, from the text that the page copies: {sentence id: mark}, {sentence id: comment}.
    The first line has their name, which is not given back, and how many come: a text cut in half is not read.
    """
    first, *lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    announced = re.fullmatch(r'Marcas de .*, (\d+) frases?', first)
    if not announced or int(announced[1]) != len(lines):
        raise ValueError('it is not the whole text of the page')
    known = {sentence.id for answer in written_answers(split).values() for sentence in answer}
    marks, comments = {}, {}
    for line in lines:
        found = COPIED_MARK.fullmatch(line)
        if not found or found['id'] not in known or found['id'] in marks:
            raise ValueError(f'not a mark of the page: {line}')
        marks[found['id']] = MARK_WORDS[found['word']]
        if found['comment']:
            comments[found['id']] = found['comment']
    return marks, comments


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
