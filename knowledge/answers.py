"""
A question in, a written answer with its citations out, or why there is none.

The passages come from retrieve(), the model from the gateway, and writing.py says
whether what it wrote can be shown. Then another model reads each sentence against the
passages it cites (review.py): one that they do not back stops the whole answer, and so does
not being able to ask it. answer() never fails because of the models: without a key, without
quota or with an answer that does not pass, the passages stand on their own, as in
/api/knowledge/.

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
from .review import REVIEW_VERSION, passes, read_review
from .review import request_body as review_body
from .writing import PROMPT_VERSION, Written, read_answer, request_body

logger = logging.getLogger(__name__)

WRITTEN = 'written'
NOT_IN_SOURCES = 'not_in_sources'
UNAVAILABLE = 'unavailable'
# What another model said of the written answer (review.py), if it read it.
PASSED, FAILED = 'passed', 'failed'
NOT_BACKED = 'not_backed'  # and why it is unavailable then

# Same question and same passages, same answer: a repeated question spends no quota.
ANSWER_TTL = 7 * 24 * 3600
# The most a question waits for the minute's quota, before asking each model. With the 12
# seconds of each call, both together stay under the 60 that the web waits.
WAIT_SECONDS = 20
REVIEW_WAIT_SECONDS = 10
# Normal cases, not faults.
EXPECTED_REASONS = frozenset({'daily_limit', 'cooling_down'})


@dataclass(frozen=True)
class KnowledgeAnswer:
    status: str
    passages: list  # Passage: what the model read; if nobody read them, what the search alone shows
    sentences: tuple = field(default=())  # ({'text', 'passages': [keys]}, ...), only when written
    reason: str = ''  # why it is unavailable, for the trace and the tests
    review: str | None = None  # PASSED, FAILED or, if nobody else read it, None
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
        review = FAILED if error.code == NOT_BACKED else None
        return KnowledgeAnswer(UNAVAILABLE, unread, reason=error.code, review=review)
    if not written.answerable:
        return KnowledgeAnswer(NOT_IN_SOURCES, found.passages, source=source)
    review = PASSED if settings.KNOWLEDGE_REVIEW else None
    return KnowledgeAnswer(WRITTEN, found.passages, written.sentences, source=source, review=review)


def write(question, passages):
    """What the model writes with these passages, already checked, and whether it comes from the cache; or ProviderError."""
    question, _ = redact(' '.join(question.split()))
    body = request_body(question, passages)
    # The hash covers the passages: a text that changes is written again.
    key = _cache_key('answer', PROMPT_VERSION, body)
    cached = cache.get(key)
    if cached is not None:
        written, source = Written(**cached), 'cache'
    else:
        written = _asked('knowledge', body, lambda payload: read_answer(payload, passages), WAIT_SECONDS)
        source = 'model'
        cache.set(key, {'answerable': written.answerable, 'sentences': written.sentences}, ANSWER_TTL)
    if written.answerable and settings.KNOWLEDGE_REVIEW and not backed(question, written.sentences, passages):
        cache.delete(key)  # asked again, it is written again
        raise ProviderError('invalid_output', rule=NOT_BACKED)
    return written, source


def backed(question, sentences, passages):
    """Whether the reviewer finds each sentence in the passages it cites; or ProviderError."""
    with span('review', {names.PROMPT: 'knowledge_review', names.PROMPT_VERSION: REVIEW_VERSION}) as step:
        body = review_body(question, sentences, passages)
        key = _cache_key('review', REVIEW_VERSION, body)
        found = cache.get(key)
        step.set_attributes({names.SOURCE: 'model' if found is None else 'cache'})
        if found is None:
            verdicts = _asked(
                'knowledge_review', body, lambda payload: read_review(payload, sentences, passages), REVIEW_WAIT_SECONDS,
            )
            found = [verdict.support for verdict in verdicts]
            cache.set(key, found, ANSWER_TTL)
        step.set_attributes({names.VERDICTS: found})
    return passes(found)


def _asked(route_name, body, read, wait_seconds):
    """What read() makes of the answer of the model of a route, or ProviderError."""
    route = get_route(route_name)
    if not route.deployments:
        raise ProviderError('no_key')
    # There is no other model to ask, and two or three answers fill the minute of the whole app.
    until = timezone.now() + timedelta(seconds=wait_seconds + route.attempt_timeout)
    wait_for_room(route, reserved_tokens(body), until)
    return ask(route, body, read).value


def _cache_key(name, version, body):
    raw = version + json.dumps(body, ensure_ascii=False, sort_keys=True)
    return f'knowledge:{name}:{hashlib.sha256(raw.encode("utf-8")).hexdigest()}'
