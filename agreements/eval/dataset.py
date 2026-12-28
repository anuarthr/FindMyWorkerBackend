"""
The evaluation chats: what the two sides write and what is marked as agreed.

Claude, a language model, wrote and marked all of them for this evaluation, and none comes
from a real user. How they were marked is in the README of this folder.
"""
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / 'data'
CONVERSATIONS_FILE = DATA_DIR / 'conversations.json'
SPLITS = ('dev', 'test')


@dataclass(frozen=True)
class EvalMessage:
    side: str  # client or worker
    at: datetime  # Colombian time, without a time zone
    text: str


@dataclass(frozen=True)
class Mark:
    topic: str  # price, date, time or materials
    value: dict
    messages: tuple  # the ones that support it, counted from 1


@dataclass(frozen=True)
class EvalChat:
    id: str
    split: str  # dev: look at it while tuning; test: only report it
    kinds: tuple
    client: str
    worker: str
    messages: tuple
    agreed: tuple
    proposed: tuple
    personal: tuple  # personal data written in the messages


def load_chats(split=None):
    data = json.loads(CONVERSATIONS_FILE.read_text(encoding='utf-8'))
    return [_chat(item) for item in data['conversations'] if split in (None, item['split'])]


def _chat(item):
    return EvalChat(
        id=item['id'], split=item['split'], kinds=tuple(item['kinds']),
        client=item['client'], worker=item['worker'],
        messages=tuple(
            EvalMessage(message['from'], datetime.fromisoformat(message['at']), message['text'])
            for message in item['messages']
        ),
        agreed=_marks(item['agreed']), proposed=_marks(item['proposed']), personal=tuple(item['personal']),
    )


def _marks(items):
    return tuple(Mark(item['topic'], item['value'], tuple(item['messages'])) for item in items)
