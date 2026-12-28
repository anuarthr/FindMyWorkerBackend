"""
What the chat of an order says that was agreed: its messages in, the checked items out.

The model reads it if the feature is switched on, has a key and has quota. If not, or if its
answer does not have the shape that was asked for, rules.py does, and both go through the
checks of reading.py. So there is always an answer, and it says who read the chat.
"""
import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from ai_gateway.client import ProviderError
from ai_gateway.gateway import ask
from ai_gateway.routes import get_route
from ai_gateway.tokens import reserved_tokens
from ai_gateway.waiting import wait_for_room
from ai_traces import attributes as names
from ai_traces.spans import root
from orders.models import Message

from . import conversation, rules
from .reading import AGREED, PROPOSED, VERSION, Item, Reading, Refused, read_answer, request_body

logger = logging.getLogger(__name__)

MODEL, CACHE, RULES = 'model', 'cache', 'rules'
NOTHING = 'nothing'

# The newest ones, and as many as the chat gives in one page (orders/views/message_views.py).
MAX_MESSAGES = 200
# Same messages, same answer: whoever asks twice, or the other person, spends no quota.
ANSWER_TTL = 7 * 24 * 3600
# The most it waits for the minute's quota, before asking. With the 12 seconds of the call it
# stays far from the 60 that the web waits.
WAIT_SECONDS = 20
# Normal cases, not faults.
EXPECTED_REASONS = frozenset({'no_key', 'daily_limit', 'cooling_down'})


@dataclass(frozen=True)
class Answer:
    chat: conversation.Conversation
    reading: Reading
    source: str  # who read the chat: MODEL, CACHE (the model, before) or RULES
    reason: str = ''  # why the model did not

    @property
    def outcome(self):
        found = {item.status for item in self.reading.items}
        return next((status for status in (AGREED, PROPOSED) if status in found), NOTHING)


def available():
    """Whether a model reads the chats. A spent quota does not count: it comes back."""
    return not _switched_off()


def answer(order):
    """What the two people of an order agreed in its chat, with its trace (docs/AI_TRACES.md)."""
    with root('agreements', 'invoke_workflow chat_agreements', {
        names.OPERATION: 'invoke_workflow', names.AGENT: 'chat_agreements',
        names.PROMPT: 'chat_agreements', names.PROMPT_VERSION: VERSION,
    }) as trace:
        chat = conversation_of(order)
        result = Answer(chat, *read(chat))
        trace.set_attributes({
            names.SOURCE: result.source, names.OUTCOME: result.outcome, names.REASON: result.reason,
            names.MESSAGES_READ: len(chat.lines), names.MESSAGES_TOTAL: chat.total,
            names.MASKED: chat.masked, names.STRIPPED: chat.stripped,
            names.AGREED: _topics(result.reading, AGREED), names.PROPOSED: _topics(result.reading, PROPOSED),
            names.LEFT_OUT: [refused.rule for refused in result.reading.refused], names.LOWERED: result.reading.lowered,
        })
    return result


def conversation_of(order):
    """The newest messages of an order as they are read: numbered, and without personal data nor names."""
    written = Message.objects.filter(service_order=order)
    newest = written.order_by('-id').values_list('id', 'sender_id', 'timestamp', 'content')[:MAX_MESSAGES]
    return conversation.prepare(
        [
            conversation.Message(
                pk, conversation.CLIENT if sender == order.client_id else conversation.WORKER,
                timezone.localtime(at), text,
            )
            for pk, sender, at, text in reversed(newest)
        ],
        names=[f'{person.first_name} {person.last_name}' for person in (order.client, order.worker.user)],
        total=written.count(),
    )


def read(chat):
    """(the Reading, who read the chat, why it was not the model)."""
    try:
        return *_ask_the_model(chat), ''
    except ProviderError as error:
        if error.reason not in EXPECTED_REASONS | {'disabled', 'no_messages'}:
            logger.warning('Agreements: the rules read the chat (%s)', error.code)
        return rules.read(chat), RULES, error.code


def _ask_the_model(chat):
    """(what the model says, already checked; MODEL or CACHE), or ProviderError."""
    switched_off = _switched_off()
    if switched_off:
        raise ProviderError(switched_off)
    if not chat.lines:
        raise ProviderError('no_messages')
    body = request_body(chat)
    # Without the text of the chat, and with the numbers of the messages and not their ids: another
    # order with the same words has the same key.
    key = f'agreements:{hashlib.sha256((VERSION + json.dumps(body, sort_keys=True)).encode("utf-8")).hexdigest()}'
    cached = cache.get(key)
    if cached is not None:
        return _from_the_cache(cached), CACHE
    route = get_route('agreements')
    # There is no other model to ask, and two or three chats fill the minute of the whole app.
    until = timezone.now() + timedelta(seconds=WAIT_SECONDS + route.attempt_timeout)
    wait_for_room(route, reserved_tokens(body), until)
    reading = ask(route, body, lambda payload: read_answer(payload, chat, rules.read(chat))).value
    cache.set(key, asdict(reading), ANSWER_TTL)
    return reading, MODEL


def _switched_off():
    """Why no model reads any chat, or ''."""
    # At a level of 0 the gateway would still ask once a day: it counts the calls already made.
    if not settings.CHAT_AGREEMENTS or settings.CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT <= 0:
        return 'disabled'
    return '' if get_route('agreements').deployments else 'no_key'


def _from_the_cache(kept):
    return Reading(**{
        **kept, 'items': tuple(Item(**item) for item in kept['items']),
        'refused': tuple(Refused(**item) for item in kept['refused']),
    })


def _topics(reading, status):
    return list(dict.fromkeys(item.topic for item in reading.items if item.status == status))
