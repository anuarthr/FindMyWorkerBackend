"""
How far the reviewer (knowledge/review.py) agrees with whoever reads the same sentences.

dev, to tune it: the recorded answers to the dev questions, read by Claude
(answers-dev-labels.json), and the made-up ones of review-cases.json, where each sentence was
written with its mark. test, the figure that counts: the answers to the questions nobody had
used, with the marks of marks-test.json. Claude read them once the reviewer was chosen, before
seeing what it says; the ones of the people who read them on the page are kept apart.

What the reviewer said is in reviews-<split>.json, as it came, so that the figures can be
worked out again without network.
"""
import json
import re
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from statistics import median

from ai_gateway.client import ProviderError
from ai_gateway.routes import knowledge_review_deployment
from ai_gateway.tokens import reserved_tokens
from core.metrics import mcnemar

from ..review import NO, PARTLY, SUPPORT, YES, check, request_body
from ..sources import load_passages
from ..text import searchable
from ..writing import heading
from .agreement import kappa, matrix, share
from .answers import LABELS_FILE, fingerprint, read_json, room, spent, write_json
from .dataset import DATA_DIR
from .sentences import written_answers

CASES_FILE = DATA_DIR / 'review-cases.json'
# {'claude': {'read_on': ..., 'marks': {sentence id: mark}}, 'people': {'person-1': the same, ...}}
MARKS_FILE = DATA_DIR / 'marks-test.json'
CLAUDE, PEOPLE = READERS = ('claude', 'people')
UNSURE = 'unsure'
# Without a model, a sentence would count as backed from this share of its words on: the best one in dev.
MIN_OVERLAP = 0.75


@dataclass(frozen=True)
class Case:
    """An answer to review."""
    id: str
    question: str
    sentences: tuple  # as in writing.Written
    passages: tuple
    marks: tuple  # for each sentence: yes, partly, no, or None if nobody could say
    changes: tuple = ()  # what is wrong with each sentence, if it was put there on purpose


def reviews_file(split):
    return DATA_DIR / f'reviews-{split}.json'


def cases(split, readers=CLAUDE):
    """The answers of a half, with the marks of who read them. People only read the ones of test."""
    if split == 'test':
        marks = read_json(MARKS_FILE).get(readers, {})
        return _written('test', marks.get('marks', {}) if readers == CLAUDE else reference(marks))
    if readers == PEOPLE:
        raise ValueError('people only read the sentences of test')
    read = read_json(LABELS_FILE)['questions']
    marks = {
        sentence.id: read[question_id]['support'][sentence.number - 1]
        for question_id, answer in written_answers('dev').items() for sentence in answer
    }
    return _written('dev', marks) + _made_up()


def _written(split, marks):
    return [
        Case(
            id=question_id, question=answer[0].question,
            sentences=tuple(
                {'text': sentence.text, 'passages': [passage.key for passage in sentence.passages]} for sentence in answer
            ),
            passages=tuple({passage.key: passage for sentence in answer for passage in sentence.passages}.values()),
            marks=tuple(marks.get(sentence.id) for sentence in answer),
        )
        for question_id, answer in written_answers(split).items()
    ]


def _made_up():
    sources = {passage.key: passage for passage in load_passages()}
    return [
        Case(
            id=answer['id'], question=answer['question'],
            sentences=tuple({'text': one['text'], 'passages': one['passages']} for one in answer['sentences']),
            passages=tuple(
                sources[key] for key in dict.fromkeys(key for one in answer['sentences'] for key in one['passages'])
            ),
            marks=tuple(one['support'] for one in answer['sentences']),
            changes=tuple(one.get('change', '') for one in answer['sentences']),
        )
        for answer in read_json(CASES_FILE)['answers']
    ]


def reference(people):
    """
    {sentence id: the mark that counts} from {person: {'marks': {sentence id: mark}}}: the one of the
    majority and, without a majority, the strictest. «No lo tengo claro» is not a mark: it does not vote.
    """
    votes = {}
    for person in people.values():
        for sentence_id, mark in person['marks'].items():
            votes.setdefault(sentence_id, []).append(mark)
    found = {}
    for sentence_id, marks in votes.items():
        counts = Counter(mark for mark in marks if mark != UNSURE)
        if counts:
            most = max(counts.values())
            alone = [mark for mark, times in counts.items() if times == most]
            found[sentence_id] = alone[0] if len(alone) == 1 else max(counts, key=SUPPORT.index)
    return found


def add_person(number, read_on, marks):
    """Keeps what a person marked, and nothing else of them; again with the same number, it replaces it."""
    read = read_json(MARKS_FILE)
    read[PEOPLE] = {**read.get(PEOPLE, {}), f'person-{number}': {'read_on': read_on, 'marks': marks}}
    write_json(MARKS_FILE, read)


def between_readers():
    """
    How far those who marked the same sentences agree, two by two, Claude included. It is what
    the figures of the reviewer compare with: it cannot be asked to agree more than people do.
    """
    read = read_json(MARKS_FILE)
    marked = {CLAUDE: read[CLAUDE]['marks'], **{person: one['marks'] for person, one in read.get(PEOPLE, {}).items()}}
    found = {}
    for first, second in combinations(marked, 2):
        pairs = [
            (mark, marked[second][sentence_id]) for sentence_id, mark in marked[first].items()
            if sentence_id in marked[second] and UNSURE not in (mark, marked[second][sentence_id])
        ]
        found[f'{first} and {second}'] = {
            'the same mark': share(sum(one == other for one, other in pairs), len(pairs)),
            'kappa': kappa((one == YES, other == YES) for one, other in pairs), 'kappa of the three levels': kappa(pairs),
        }
    return found


def body_of(case):
    return request_body(case.question, case.sentences, case.passages)


def verdicts(case, item):
    """The recorded review read as today, or why it cannot be used."""
    try:
        return check(json.loads(item['content']), case.sentences, case.passages)
    except ValueError:
        return 'bad_response'
    except ProviderError as error:
        return error.code


def report(split, recorded=None, readers=CLAUDE):
    """The figures of the recorded reviews, against the marks of some readers."""
    recorded = recorded or read_json(reviews_file(split))
    asked, items = cases(split, readers), recorded['items']
    reviewed, unusable = [], {}
    for case in asked:
        item = items[case.id]
        if item['fingerprint'] != fingerprint(body_of(case)):
            raise ValueError(f'{case.id}: the recorded review is of another request')
        found = verdicts(case, item)
        if isinstance(found, str):
            unusable[case.id] = found
        else:
            reviewed.append((case, found))
    rows = [
        (mark, verdict, change)
        for case, found in reviewed
        for mark, verdict, change in zip(case.marks, found, case.changes or ('',) * len(found), strict=True)
        if mark
    ]
    # Without the made-up ones: a mistake put there on purpose is easier to see than the ones of a model.
    written = [(case, found) for case, found in reviewed if not case.changes]
    words = [
        (mark, YES if part >= MIN_OVERLAP else NO)
        for case, _ in reviewed for mark, part in shared_words(case) if mark
    ]
    return {
        **{key: value for key, value in recorded.items() if key != 'items'},
        'asked_on': max(item['asked_on'] for item in items.values()),
        'read_by': readers,
        'unusable': unusable,
        'sentences': _sentences([(mark, verdict.support) for mark, verdict, _ in rows]),
        'written by the model': _told_apart([
            (mark, verdict.support) for case, found in written for mark, verdict in zip(case.marks, found) if mark
        ]),
        'without a model': _told_apart(words),
        'against no model': _against([(mark, verdict.support) for mark, verdict, _ in rows], words),
        # What the check of the evidence changes: the marks it lowers, by what they should have been.
        'lowered': dict(Counter(mark for mark, verdict, _ in rows if verdict.support != verdict.said)),
        'changes': {
            change: share(sum(verdict.support != YES for _, verdict, other in rows if other == change),
                          sum(other == change for _, _, other in rows))
            for change in dict.fromkeys(change for _, _, change in rows if change)
        },
        'answers': {
            name: _answers(written, stop)
            for name, stop in (('nothing', ()), ('no', {NO}), ('partly or no', {PARTLY, NO}))
        },
        'capacity': room([
            (reserved_tokens(body_of(case)), spent(items[case.id])) for case in asked
        ], knowledge_review_deployment().limits),
        'most_written': max(item['completion_tokens'] for item in items.values()),
        'latency_ms': _latency(items.values()),
        **({'between readers': between_readers()} if readers == PEOPLE else {}),
    }


def _sentences(pairs):
    return {'matrix': matrix(pairs, SUPPORT), **_told_apart(pairs), 'kappa of the three levels': kappa(pairs)}


def _told_apart(pairs):
    good = [verdict for mark, verdict in pairs if mark == YES]
    bad = [verdict for mark, verdict in pairs if mark != YES]
    return {
        'found': share(sum(verdict != YES for verdict in bad), len(bad)),  # of the ones with something wrong
        'accused': share(sum(verdict != YES for verdict in good), len(good)),  # of the good ones
        'kappa': kappa((mark == YES, verdict == YES) for mark, verdict in pairs),
    }


def _against(first, second):
    """
    Two readers of the same sentences: the ones that only the first gets right (better) or only the
    second (worse), and McNemar's p. Past 0.05, these sentences cannot tell the two apart.
    """
    changes = {'found': Counter(), 'accused': Counter()}
    for (mark, ours), (_, theirs) in zip(first, second, strict=True):
        right = [(verdict == YES) == (mark == YES) for verdict in (ours, theirs)]
        changes['accused' if mark == YES else 'found'][right[0] - right[1]] += 1
    return {
        what: {'better': counts[1], 'worse': counts[-1], 'p': round(mcnemar(counts[1], counts[-1]), 3)}
        for what, counts in changes.items()
    }


def _answers(reviewed, stop):
    """What a person sees if a sentence with one of these verdicts stops the whole answer."""
    counts = Counter(
        ('stopped' if any(verdict.support in stop for verdict in found) else 'shown',
         'good' if all(mark == YES for mark in case.marks) else 'bad')
        for case, found in reviewed if all(case.marks)
    )
    return {seen: {kind: counts[seen, kind] for kind in ('good', 'bad')} for seen in ('shown', 'stopped')}


def _latency(items):
    waits = sorted(item['latency_ms'] for item in items)
    return {'median': median(waits), 'most': waits[-1]}


def shared_words(case):
    """(mark, overlap) of each sentence of an answer."""
    sources = {passage.key: passage for passage in case.passages}
    return [
        (mark, overlap(sentence['text'], [sources[key] for key in sentence['passages']]))
        for sentence, mark in zip(case.sentences, case.marks, strict=True)
    ]


def overlap(text, passages):
    """The share of the words of a sentence that are in the passages it cites: what a check without a model could do."""
    words = _roots(text)
    cited = _roots(' '.join(f'{heading(passage)} {passage.text}' for passage in passages))
    return len(words & cited) / len(words) if words else 0.0


def _roots(text):
    """The start of each word of more than three letters: close enough to a stem to compare."""
    return {word[:5] for word in re.findall(r'\w+', searchable(text)) if len(word) > 3}
