"""
A question in, a written answer with its citations out, or why there is none.

The passages come from retrieve(), the model from the gateway, and writing.py says
whether what it wrote can be shown. answer() never fails because of the model: without a
key, without quota or with an answer that does not pass the checks, the passages stand on
their own, as in /api/knowledge/.
"""
import hashlib
import json
import logging
from dataclasses import dataclass, field

from django.conf import settings
from django.core.cache import cache

from ai_gateway.client import ProviderError
from ai_gateway.gateway import ask
from ai_gateway.routes import get_route
from intake.privacy import redact

from .retrieval import retrieve
from .writing import PROMPT_VERSION, Written, read_answer, request_body

logger = logging.getLogger(__name__)

WRITTEN = 'written'
NOT_IN_SOURCES = 'not_in_sources'
UNAVAILABLE = 'unavailable'

# Same question and same passages, same answer: a repeated question spends no quota.
ANSWER_TTL = 7 * 24 * 3600
# Normal cases, not faults.
EXPECTED_REASONS = frozenset({'daily_limit', 'cooling_down'})


@dataclass(frozen=True)
class KnowledgeAnswer:
    status: str
    passages: list  # Passage: what the model read, or would have read
    sentences: tuple = field(default=())  # ({'text', 'passages': [keys]}, ...), only when written
    reason: str = ''  # why it is unavailable, for the logs and the tests


def available():
    """Whether answers are being written at all: switched on and with a key. The quota is not looked at."""
    return settings.KNOWLEDGE_ANSWERS and bool(get_route('knowledge').deployments)


def answer(question):
    found = retrieve(question)
    if not found.passages:
        return KnowledgeAnswer(NOT_IN_SOURCES, [])
    if not settings.KNOWLEDGE_ANSWERS:
        return KnowledgeAnswer(UNAVAILABLE, found.passages, reason='disabled')
    try:
        written = write(question, found.passages)
    except ProviderError as error:
        if error.reason not in EXPECTED_REASONS:
            logger.warning('Knowledge: no written answer (%s)', error.reason)
        return KnowledgeAnswer(UNAVAILABLE, found.passages, reason=error.reason)
    if not written.answerable:
        return KnowledgeAnswer(NOT_IN_SOURCES, found.passages)
    return KnowledgeAnswer(WRITTEN, found.passages, written.sentences)


def write(question, passages):
    """What the model writes with these passages, already checked, or ProviderError."""
    question, _ = redact(' '.join(question.split()))
    body = request_body(question, passages)
    # The hash covers the passages: a text that changes is written again.
    key = _cache_key(body)
    cached = cache.get(key)
    if cached is not None:
        return Written(**cached)
    route = get_route('knowledge')
    if not route.deployments:
        raise ProviderError('no_key')
    written = ask(route, body, lambda payload: read_answer(payload, passages)).value
    cache.set(key, {'answerable': written.answerable, 'sentences': written.sentences}, ANSWER_TTL)
    return written


def _cache_key(body):
    raw = PROMPT_VERSION + json.dumps(body, ensure_ascii=False, sort_keys=True)
    return f'knowledge:answer:{hashlib.sha256(raw.encode("utf-8")).hexdigest()}'
