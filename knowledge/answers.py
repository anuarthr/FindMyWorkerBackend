"""
A question in, a written answer with its citations out, or why there is none.

The passages come from retrieve(), the model from the gateway, and writing.py says
whether what it wrote can be shown. answer() never fails because of the model: without a
key, without quota or with an answer that does not pass the checks, the passages stand on
their own, as in /api/knowledge/.

The model reads the best passages even when they are below the minimum of the search, and
it is the one that says that they do not answer. With the dev questions it stayed silent on
all the ones without an answer, and it wrote three answers that the minimum would have
lost (docs/KNOWLEDGE_RAG.md, «Quién decide callar»).
"""
import hashlib
import json
import logging
from dataclasses import dataclass, field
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
from ai_traces.spans import root, span
from intake.privacy import redact

from .retrieval import DEFAULT_LIMIT, retrieve
from .writing import PROMPT_VERSION, Written, read_answer, request_body

logger = logging.getLogger(__name__)

WRITTEN = 'written'
NOT_IN_SOURCES = 'not_in_sources'
UNAVAILABLE = 'unavailable'

# Same question and same passages, same answer: a repeated question spends no quota.
ANSWER_TTL = 7 * 24 * 3600
# The most a question waits for the minute's quota, before asking. With the 12 seconds of
# the call it stays far from the 60 that the web waits.
WAIT_SECONDS = 20
# Normal cases, not faults.
EXPECTED_REASONS = frozenset({'daily_limit', 'cooling_down'})


@dataclass(frozen=True)
class KnowledgeAnswer:
    status: str
    passages: list  # Passage: what the model read; if nobody read them, what the search alone shows
    sentences: tuple = field(default=())  # ({'text', 'passages': [keys]}, ...), only when written
    reason: str = ''  # why it is unavailable, for the logs and the tests
    source: str = 'search'  # who answered: 'model', 'cache' or, if nobody wrote, the 'search' with its passages


def available():
    """Whether answers are being written at all: switched on and with a key. The quota is not looked at."""
    return settings.KNOWLEDGE_ANSWERS and bool(get_route('knowledge').deployments)


def answer(question):
    """The answer to a question, with its trace (docs/AI_TRACES.md)."""
    with root('knowledge', 'invoke_workflow knowledge_answer', {
        names.OPERATION: 'invoke_workflow', names.AGENT: 'knowledge_answer',
        names.PROMPT: 'knowledge_answer', names.PROMPT_VERSION: PROMPT_VERSION,
    }) as trace:
        result = _answer(question)
        cited = dict.fromkeys(key for sentence in result.sentences for key in sentence['passages'])
        trace.set_attributes({
            names.SOURCE: result.source, names.OUTCOME: result.status, names.REASON: result.reason,
            names.CITED: list(cited),
        })
    return result


def _answer(question):
    with span('retrieval', {names.OPERATION: 'retrieval', names.TOP_K: DEFAULT_LIMIT}) as step:
        found = retrieve(question, any_score=True)
        step.set_attributes({
            names.PASSAGES: [passage.key for passage in found.passages], names.ENOUGH: found.answered,
            names.MODE: found.mode,
        })
    if not found.passages:
        return KnowledgeAnswer(NOT_IN_SOURCES, [])
    # What nobody has read is only worth showing if the search answers for it.
    unread = found.passages if found.answered else []
    if not settings.KNOWLEDGE_ANSWERS:
        return KnowledgeAnswer(UNAVAILABLE, unread, reason='disabled')
    try:
        written, source = write(question, found.passages)
    except ProviderError as error:
        if error.reason not in EXPECTED_REASONS:
            logger.warning('Knowledge: no written answer (%s)', error.reason)
        return KnowledgeAnswer(UNAVAILABLE, unread, reason=error.reason)
    if not written.answerable:
        return KnowledgeAnswer(NOT_IN_SOURCES, found.passages, source=source)
    return KnowledgeAnswer(WRITTEN, found.passages, written.sentences, source=source)


def write(question, passages):
    """What the model writes with these passages, already checked, and whether it comes from the cache; or ProviderError."""
    question, _ = redact(' '.join(question.split()))
    body = request_body(question, passages)
    # The hash covers the passages: a text that changes is written again.
    key = _cache_key(body)
    cached = cache.get(key)
    if cached is not None:
        return Written(**cached), 'cache'
    route = get_route('knowledge')
    if not route.deployments:
        raise ProviderError('no_key')
    # There is no other model to ask, and two or three answers fill the minute of the whole app.
    until = timezone.now() + timedelta(seconds=WAIT_SECONDS + route.attempt_timeout)
    wait_for_room(route, reserved_tokens(body), until)
    written = ask(route, body, lambda payload: read_answer(payload, passages)).value
    cache.set(key, {'answerable': written.answerable, 'sentences': written.sentences}, ANSWER_TTL)
    return written, 'model'


def _cache_key(body):
    raw = PROMPT_VERSION + json.dumps(body, ensure_ascii=False, sort_keys=True)
    return f'knowledge:answer:{hashlib.sha256(raw.encode("utf-8")).hexdigest()}'
