"""
How well a chat is read, by the rules and by the model, against what is marked in it:
agreements right, made up and missed, whether each one cites its messages, and how much
personal data is left in what the model reads.

The model's part comes from data/answers.json, what it answered to each chat as it came, so
that the figures can be worked out again without network. A recorded answer only counts for
the very request it was asked with: see fingerprint().
"""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from statistics import median

from ai_gateway.client import ProviderError
from ai_gateway.routes import agreements_deployment
from ai_gateway.tokens import reserved_tokens
from core.metrics import mcnemar

from .. import rules
from ..conversation import Message, prepare
from ..reading import AGREED, DROPPED, PROPOSED, Item, Reading, check, request_body, shape
from ..values import DATE, TOPICS, days, plain
from .dataset import DATA_DIR, load_chats

ANSWERS_FILE = DATA_DIR / 'answers.json'
# The published figures of each split. tests/test_quality.py works them out again.
BASELINES = Path(__file__).resolve().parent

RULES, MODEL, UNAIDED, UNCHECKED = 'rules', 'model', 'model without the rules', 'model without the checks'


def conversation_of(chat):
    """An EvalChat as the app would read it. The ids of its messages are the numbers that its marks use."""
    messages = [Message(number, one.side, one.at, one.text) for number, one in enumerate(chat.messages, start=1)]
    return prepare(messages, names=(chat.client, chat.worker))


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def baseline_file(split):
    return BASELINES / f'baseline-{split}.json'


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')


def fingerprint(body):
    """Changes with anything the model reads: a recorded answer to another request does not count."""
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


# --- Who reads ---------------------------------------------------------------------------------

def readings(split):
    """{who reads: {chat id: Reading}}. The model, only of the chats whose answer is recorded."""
    chats = {chat.id: conversation_of(chat) for chat in load_chats(split)}
    found = {RULES: {key: rules.read(chat) for key, chat in chats.items()}}
    recorded = read_json(ANSWERS_FILE).get('items', {})
    asked = {key: chat for key, chat in chats.items() if key in recorded}
    for key, chat in asked.items():
        if recorded[key]['fingerprint'] != fingerprint(request_body(chat)):
            raise ValueError(f'{key}: the recorded answer is for another request')
    if asked:
        found[MODEL] = {key: as_shown(recorded[key], chat) for key, chat in asked.items()}
        found[UNAIDED] = {key: as_shown(recorded[key], chat, aided=False) for key, chat in asked.items()}
        found[UNCHECKED] = {key: as_it_came(recorded[key], chat) for key, chat in asked.items()}
    return found


def as_shown(item, chat, aided=True):
    """
    What the app does with a recorded answer: the rules confirm what it left as proposed, and read
    the chat if it does not have the right shape. aided=False, the same checks without the rules,
    tells how much of the result is theirs.
    """
    known = rules.read(chat) if aided else None
    try:
        return check(json.loads(item['content']), chat, known=known)
    except (ValueError, ProviderError):
        return known or Reading(())


def as_it_came(item, chat):
    """The same answer without the checks, to tell what they change."""
    try:
        data = json.loads(item['content'])
        found = [(topic, *shape(topic, entry)) for topic in TOPICS for entry in data[topic]]
        items = [Item(topic, status, value, '', numbers) for topic, status, value, numbers in found if status != DROPPED]
    except (ValueError, KeyError, TypeError, ProviderError):
        return Reading(())
    return Reading(tuple(
        Item(DATE, item.status, {'date': _dated(item, chat)}, '', item.messages) if item.topic == DATE else item for item in items
    ))


def _dated(item, chat):
    """The day it says, counted from the last message it cites, or its words if they name none."""
    for line in reversed(chat.cited(item.messages)):
        for day in days(plain(item.value['date']), line.said_on):
            return day.date.isoformat()
    return item.value['date']


# --- How well ----------------------------------------------------------------------------------

def figures(split):
    """The table of a split: each reader against the marks, and what the model gets to see."""
    chats, found = load_chats(split), readings(split)
    return {
        'chats': len(chats),
        'messages': sum(len(chat.messages) for chat in chats),
        **(_asked(found[MODEL]) if MODEL in found else {}),
        'readers': {who: score(chats, read) for who, read in found.items()},
        **({'model_against_rules': against(chats, found[MODEL], found[RULES])} if MODEL in found else {}),
        'personal_data': personal_data(chats),
        'quota': quota(split),
    }


def _asked(read):
    """Which model gave the recorded answers of those chats, and when it gave the last one."""
    recorded = read_json(ANSWERS_FILE)
    return {'model': recorded['model'], 'asked_on': max(recorded['items'][key]['asked_on'] for key in read)}


def against(chats, first, second):
    """
    Two readers over the chats that both have read: how many of the marked agreements, and of the
    chats without any error, only the first gets right (better) or only the second (worse), and
    McNemar's p. Past 0.05, these chats cannot tell the two apart.
    """
    changes = {'agreed': Counter(), 'chats_all_right': Counter()}
    for chat in (chat for chat in chats if chat.id in first and chat.id in second):
        ours, theirs = (_against_the_marks(chat, read[chat.id]) for read in (first, second))
        for mark in chat.agreed:
            changes['agreed'][(mark not in ours[0]['missed']) - (mark not in theirs[0]['missed'])] += 1
        changes['chats_all_right'][_all_right(ours) - _all_right(theirs)] += 1
    return {
        what: {'better': counts[1], 'worse': counts[-1], 'p': round(mcnemar(counts[1], counts[-1]), 3)}
        for what, counts in changes.items()
    }


def score(chats, read):
    """
    An agreement is right with the topic and the value that are marked. One with another value
    counts twice: as made up, and the one that was marked as missed. Only the chats that the
    reader has read count, and the table says how many they are.
    """
    chats = [chat for chat in chats if chat.id in read]
    whole, topics, kinds = Counter(), {topic: Counter() for topic in TOPICS}, {}
    refused, status, cited, silent, clean = Counter(), Counter(), 0, Counter(), 0
    for chat in chats:
        agreed, proposed = compared = _against_the_marks(chat, read[chat.id])
        whole.update({f'agreed {name}': len(found) for name, found in agreed.items()})
        whole.update({f'proposed {name}': len(found) for name, found in proposed.items()})
        for name, found in agreed.items():
            for each in found:
                topics[(each[0] if name == 'right' else each).topic][name] += 1
            for kind in chat.kinds:
                kinds.setdefault(kind, Counter())[name] += len(found)
        cited += sum(_cites(mark, item, chat) for mark, item in agreed['right'])
        silent.update({'chats': not chat.agreed, 'right': not chat.agreed and not (agreed['made_up'])})
        clean += _all_right(compared)
        refused.update(each.rule for each in read[chat.id].refused)
        status.update(lowered=read[chat.id].lowered, raised=read[chat.id].raised)
    return {
        'chats': len(chats),
        'agreed': _three(whole, 'agreed '), 'cited_right': cited,
        'proposed': _three(whole, 'proposed '),
        'chats_all_right': clean,
        'nothing_agreed': {'chats': silent['chats'], 'said_so': silent['right']},
        'by_topic': {topic: _three(counts) for topic, counts in topics.items()},
        'by_kind': {kind: _three(counts) for kind, counts in sorted(kinds.items())},
        'left_out': dict(sorted(refused.items())), **status,
    }


def _against_the_marks(chat, reading):
    """What it says that was agreed and what it leaves as proposed, each as _compare() gives it."""
    return tuple(
        _compare(marks, [item for item in reading.items if item.status == status])
        for status, marks in ((AGREED, chat.agreed), (PROPOSED, chat.proposed))
    )


def _all_right(compared):
    return not any(found[name] for found in compared for name in ('made_up', 'missed'))


def _compare(marks, items):
    """{'right': [(mark, item)], 'made_up': [item], 'missed': [mark]}"""
    left, right = list(items), []
    for mark in marks:
        item = next((item for item in left if (item.topic, item.value) == (mark.topic, mark.value)), None)
        if item:
            left.remove(item)
            right.append((mark, item))
    found = [mark for mark, _ in right]
    return {'right': right, 'made_up': left, 'missed': [mark for mark in marks if mark not in found]}


def _cites(mark, item, chat):
    """Whether it cites only messages that hold the agreement, and one of each person."""
    return set(item.messages) <= set(mark.messages) and len({chat.messages[n - 1].side for n in item.messages}) == 2


def _three(counts, prefix=''):
    return {name: counts[prefix + name] for name in ('right', 'made_up', 'missed')}


def differences(split):
    """What each reader says that is not marked, and the other way round, one line for each."""
    chats = load_chats(split)
    for who, read in readings(split).items():
        for chat in (chat for chat in chats if chat.id in read):
            for status, compared in zip((AGREED, PROPOSED), _against_the_marks(chat, read[chat.id])):
                for name in ('made_up', 'missed'):
                    for each in compared[name]:
                        yield f'{who} | {chat.id} | {status} {name} | {each.topic} {json.dumps(each.value)} | {list(each.messages)}'
            for each in read[chat.id].refused:
                yield f'{who} | {chat.id} | left out: {each.rule} | {each.topic} | {list(each.messages)}'


# --- What leaves the server --------------------------------------------------------------------

_PART = re.compile(r'\d{3,}|\d+-\d+|(?<=\s)[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+')


def personal_data(chats):
    """How many of the personal data written in the chats are still in what the model reads, whole or in part."""
    left = []
    for chat in chats:
        text = '\n'.join(line.text for line in conversation_of(chat).lines)
        left += [
            data for data in chat.personal
            if data in text or any(re.search(rf'(?<!\w){re.escape(part)}(?!\w)', text) for part in _PART.findall(data))
        ]
    return {'written': sum(len(chat.personal) for chat in chats), 'left': left}


def quota(split):
    """
    What a split takes from the free quota: the tokens that the gateway sets aside for each request,
    the ones it spent if it is recorded, and how many chats like these fit in a minute for the whole app.
    """
    limits = agreements_deployment().limits
    reserved = {chat.id: reserved_tokens(request_body(conversation_of(chat))) for chat in load_chats(split)}
    recorded = read_json(ANSWERS_FILE).get('items', {})
    items = [recorded[key] for key in reserved if key in recorded]
    spent = [item['prompt_tokens'] + item['completion_tokens'] for item in items] or [*reserved.values()]
    return {
        'requests_a_day': limits.requests_per_day,
        # The next one enters if what the others spent and what it could spend are under the limit.
        'in_a_minute': int((limits.tokens_per_minute - median(reserved.values())) // median(spent)) + 1,
        'reserved': _tokens([*reserved.values()]),
        **({'spent': _tokens(spent), 'latency_ms': median(item['latency_ms'] for item in items)} if items else {}),
    }


def _tokens(counts):
    return {'median': median(counts), 'most': max(counts), 'all': sum(counts)}
