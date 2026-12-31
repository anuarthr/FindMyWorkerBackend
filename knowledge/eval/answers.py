"""
How good the written answers are, from what a real model answered to the questions.

Files in data/, so that the figures can be worked out again without network:

retrieved-<split>.json    what the search by words gives for each question, the search
                          production has. A test checks it against PostgreSQL.
answers-<split>.json      what the model answered to each one, as it came.
answers-dev-labels.json   the reading of each sentence against the passages it cites.

Every question with a passage was put to the model, also the ones the search stays
silent on, so that two ways of deciding can be compared: asking it only when the search
says that there is an answer, or always.

report() is dev only: the instructions and the checks were written looking at these
questions. The answers to test are kept for the review of the answers (review.py).
"""
import hashlib
import json
from collections import Counter
from statistics import median

from ai_gateway.client import ProviderError
from ai_gateway.routes import knowledge_deployment
from ai_gateway.tokens import reserved_tokens
from intake.privacy import redact

from ..sources import load_passages
from ..writing import check, request_body
from .dataset import DATA_DIR, SPLITS, EvalQuestion, load_questions


def retrieved_file(split):
    return DATA_DIR / f'retrieved-{split}.json'


def answers_file(split):
    return DATA_DIR / f'answers-{split}.json'


RETRIEVED_FILE, ANSWERS_FILE = retrieved_file('dev'), answers_file('dev')
LABELS_FILE = DATA_DIR / 'answers-dev-labels.json'

# What a reader can say of a sentence: its passages say all of it, part of it, or not.
SUPPORT = ('yes', 'partly', 'no')

WRITTEN, SILENT, REJECTED = 'written', 'silent', 'rejected'


# The two halves and some more questions, which are only here to have more written answers to
# read: the search is not measured with them.
MORE = 'more'
ANSWER_SPLITS = (*SPLITS, MORE)
MORE_FILE = DATA_DIR / 'questions-more.json'


def questions_of(split):
    if split == MORE:
        return [EvalQuestion(**question) for question in read_json(MORE_FILE)['questions']]
    return [question for question in load_questions() if question.split == split]


def dev_questions():
    return questions_of('dev')


def questions_to_ask(split='dev'):
    """The questions with something to read: without passages nobody asks the model."""
    retrieved = read_json(retrieved_file(split))
    return [question for question in questions_of(split) if retrieved[question.id]['passages']]


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')


def passages_of(question_id, retrieved=None):
    """The passages the model reads for a question, from the sources and without a database."""
    sources = {passage.key: passage for passage in load_passages()}
    retrieved = retrieved or {key: found for split in ANSWER_SPLITS for key, found in read_json(retrieved_file(split)).items()}
    return [sources[key] for key in retrieved[question_id]['passages']]


def body_of(question, retrieved=None):
    """The request, as answers.write() makes it: without personal data."""
    return request_body(redact(' '.join(question.text.split()))[0], passages_of(question.id, retrieved))


def fingerprint(body):
    """Changes with anything the model reads: a recorded answer to another request does not count."""
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def replay(question, item, retrieved=None):
    """(what happens with a recorded answer, the sentences shown, why it was rejected)."""
    try:
        data = json.loads(item['content'])
    except ValueError:
        return REJECTED, (), 'bad_response'
    try:
        written = check(data, passages_of(question.id, retrieved))
    except ProviderError as error:
        return REJECTED, (), str(error)
    return (WRITTEN, written.sentences, '') if written.answerable else (SILENT, (), '')


def report():
    """The figures of the recorded answers."""
    retrieved, reading, recorded = read_json(RETRIEVED_FILE), read_json(LABELS_FILE), read_json(ANSWERS_FILE)
    questions, labels = dev_questions(), reading['questions']
    outcomes = {}
    for question in questions:
        if not retrieved[question.id]['passages']:
            outcomes[question.id] = (SILENT, (), '')
            continue
        item = recorded['items'][question.id]
        if item['fingerprint'] != fingerprint(body_of(question, retrieved)):
            raise ValueError(f'{question.id}: the recorded answer is for another request')
        outcomes[question.id] = replay(question, item, retrieved)
    return {
        'model': recorded['model'],
        'prompt_version': recorded['prompt_version'],
        'asked_on': max(item['asked_on'] for item in recorded['items'].values()),
        # Who said which answers are right and which sentences are in their passages.
        'read_by': reading['read_by'],
        'read_on': reading['read_on'],
        'outcomes': dict(Counter(outcome for outcome, _, _ in outcomes.values())),
        'sentences': _support(outcomes, labels, (WRITTEN,)),
        # Each written answer counts once, by the worst of its sentences.
        'answers': _worst(outcomes, labels),
        'rejected': {key: why for key, (outcome, _, why) in outcomes.items() if outcome == REJECTED},
        'policies': {
            name: _policy(questions, outcomes, labels, asked)
            for name, asked in (
                ('search', None),
                ('search, then model', lambda key: retrieved[key]['answered']),
                ('model', lambda key: bool(retrieved[key]['passages'])),
            )
        } | {'search': _search_alone(questions, retrieved)},
        'capacity': capacity(recorded['items'], retrieved),
    }


def capacity(items, retrieved=None):
    """How many answers fit in the free quota, for the whole app, with the tokens of the recorded calls."""
    return room([
        (reserved_tokens(body_of(question, retrieved)), spent(items[question.id]))
        for question in dev_questions() if question.id in items
    ], knowledge_deployment().limits)


def spent(item):
    return item['prompt_tokens'] + item['completion_tokens']


def room(calls, limits):
    """
    How many calls like these fit under some limits. calls: [(tokens set aside, tokens spent), ...]

    The gateway lets a request in if what the last minute spent plus the most this one can
    spend stays under the limit. The recorded calls are put one after another, starting at
    each of them, and the ones that get in before the first that does not are counted.
    """
    bursts = []
    for start in range(len(calls)):
        spent = count = 0
        for reserved, used in calls[start:] + calls[:start]:
            if spent + reserved > limits.tokens_per_minute or count == limits.requests_per_minute:
                break
            spent, count = spent + used, count + 1
        bursts.append(count)
    used = [tokens for _, tokens in calls]
    return {
        'tokens': {'median': median(used), 'most': max(used), 'mean': round(sum(used) / len(used))},
        'reserved': {'median': median(reserved for reserved, _ in calls), 'most': max(calls)[0]},
        'in_a_minute': {str(count): times for count, times in sorted(Counter(bursts).items())},
        'in_a_day': {
            'by_requests': limits.requests_per_day,
            'by_tokens': limits.tokens_per_day * len(used) // sum(used),
        },
    }


def _support(outcomes, labels, shown):
    counts = Counter(
        support
        for key, (outcome, _, _) in outcomes.items() if outcome in shown
        for support in labels[key]['support']
    )
    return {support: counts[support] for support in SUPPORT}


def _worst(outcomes, labels):
    counts = Counter(
        max(labels[key]['support'], key=SUPPORT.index)
        for key, (outcome, _, _) in outcomes.items() if outcome == WRITTEN
    )
    return {support: counts[support] for support in SUPPORT}


def _search_alone(questions, retrieved):
    """What /api/knowledge/ does: it shows passages, or says that it does not find it."""
    answerable = [question for question in questions if question.answerable]
    others = [question for question in questions if not question.answerable]
    return {
        'answered': sum(retrieved[question.id]['answered'] for question in answerable),
        'silent': sum(not retrieved[question.id]['answered'] for question in others),
        'answerable': len(answerable), 'unanswerable': len(others),
    }


def _policy(questions, outcomes, labels, asked):
    if asked is None:
        return {}
    answerable = [question for question in questions if question.answerable]
    others = [question for question in questions if not question.answerable]

    def written(question):
        return asked(question.id) and outcomes[question.id][0] == WRITTEN

    return {
        'answered': sum(written(question) for question in answerable),
        # Written and, for whoever read it, what was asked.
        'right': sum(written(question) and labels[question.id]['answers'] for question in answerable),
        # Written, and every sentence is all in what it cites.
        'all_supported': sum(
            written(question) and set(labels[question.id]['support']) == {'yes'} for question in answerable
        ),
        'silent': sum(not written(question) for question in others),
        'answerable': len(answerable), 'unanswerable': len(others),
        'calls': sum(bool(asked(question.id)) for question in questions),
    }
