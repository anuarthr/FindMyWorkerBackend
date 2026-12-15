"""
A description in, a structured request out.

interpret() never fails because of the model. Without a provider, over the
daily limit, while cooling down after a 429, on a timeout or with an answer
outside the schema, the keyword rules answer and `fallback_reason` says why.
Before any of that, the sentences addressed to the assistant are removed
(guardrails.py); a text that only had those is out of scope and nobody is
asked (source 'guard'). It does not touch the database: the view logs each call.
"""
import hashlib
import logging
import time
from dataclasses import dataclass, field

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .guardrails import strip_instructions
from .privacy import redact
from .prompts import PROMPT_VERSION, SYSTEM_PROMPT, build_user_message
from .providers import ProviderError, get_provider
from .rules import interpret_with_rules
from .schema import InvalidOutput, validate

logger = logging.getLogger(__name__)

# Same description, same answer: a week in the cache, so the demo's examples
# and repeated descriptions do not spend the provider's free quota.
RESULT_TTL = 7 * 24 * 3600
COOLDOWN_KEY = 'intake:llm:cooldown'
DEFAULT_COOLDOWN = 60  # seconds, when a 429 does not say how long to wait
_FROM_SETTINGS = object()
OUT_OF_SCOPE = {
    'in_scope': False, 'profession': 'OTHER', 'urgency': 'FLEXIBLE',
    'summary': '', 'search_query': '', 'questions': [],
}


@dataclass
class Interpretation:
    request: dict
    source: str  # 'model', 'cache', 'rules' or 'guard'
    fallback_reason: str = ''  # why the rules answered
    provider: str = ''
    model: str = ''
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    redactions: dict = field(default_factory=dict)
    blocked: dict = field(default_factory=dict)  # sentences addressed to the assistant, removed
    sent: str = ''  # what the provider received: for the evaluation, never logged


def interpret(text, provider=_FROM_SETTINGS, use_cache=True, use_budget=True):
    """
    Turn a description into a request (fields in schema.validate).

    provider: the one in the settings by default; None for the rules alone.
    The evaluation turns off the result cache and the daily limit.
    """
    start = time.monotonic()
    cleaned, blocked = strip_instructions(text)
    if not cleaned:
        return Interpretation(
            request=validate(dict(OUT_OF_SCOPE)), source='guard', blocked=blocked, latency_ms=_ms(start),
        )
    result = _interpret(cleaned, provider, use_cache, use_budget, start)
    result.blocked = blocked
    return result


def _interpret(text, provider, use_cache, use_budget, start):
    redacted, redactions = redact(' '.join(text.split()))
    reason = 'disabled'
    if provider is _FROM_SETTINGS:
        provider, reason = get_provider()
    if provider is None:
        return _rules(redacted, redactions, reason, start)

    message = build_user_message(redacted)
    key = _cache_key(provider, message)
    if use_cache:
        cached = cache.get(key)
        if cached is not None:
            return Interpretation(
                request=cached, source='cache', provider=provider.name, model=provider.model,
                latency_ms=_ms(start), redactions=redactions, sent=message,
            )

    if provider.counts_against_budget:
        if cache.get(COOLDOWN_KEY):
            return _rules(redacted, redactions, 'cooling_down', start, provider)
        if use_budget and not _take_daily_slot():
            return _rules(redacted, redactions, 'daily_limit', start, provider)

    try:
        completion = provider.complete(SYSTEM_PROMPT, message)
    except ProviderError as error:
        if error.reason == 'rate_limited':
            cache.set(COOLDOWN_KEY, True, error.retry_after or DEFAULT_COOLDOWN)
        # A text without a recorded answer is the normal case of the simulated provider.
        if error.reason != 'not_recorded':
            logger.warning('Intake: %s did not answer (%s); the rules answer', provider.name, error)
        return _rules(redacted, redactions, error.reason, start, provider, sent=message)

    try:
        request = validate(completion.data)
    except InvalidOutput as error:
        logger.warning('Intake: %s answered outside the schema (%s); the rules answer', completion.model, error)
        return _rules(redacted, redactions, 'invalid_output', start, provider, sent=message, completion=completion)

    if use_cache:
        cache.set(key, request, RESULT_TTL)
    return Interpretation(
        request=request, source='model', provider=provider.name, model=completion.model,
        latency_ms=_ms(start), prompt_tokens=completion.prompt_tokens,
        completion_tokens=completion.completion_tokens, redactions=redactions, sent=message,
    )


def _rules(redacted, redactions, reason, start, provider=None, sent='', completion=None):
    return Interpretation(
        request=validate(interpret_with_rules(redacted)),
        source='rules',
        fallback_reason=reason,
        provider=provider.name if provider else '',
        model=provider.model if provider else '',
        latency_ms=_ms(start),
        # An answer outside the schema still spent its tokens.
        prompt_tokens=completion.prompt_tokens if completion else 0,
        completion_tokens=completion.completion_tokens if completion else 0,
        redactions=redactions,
        sent=sent,
    )


def _cache_key(provider, message):
    raw = f'{PROMPT_VERSION}\n{provider.name}\n{provider.model}\n{message}'
    return f'intake:result:{hashlib.sha256(raw.encode("utf-8")).hexdigest()}'


def _take_daily_slot():
    """Count one model call today (Colombian time); False once over the limit."""
    key = f'intake:llm:calls:{timezone.localdate().isoformat()}'
    cache.add(key, 0, 26 * 3600)
    try:
        used = cache.incr(key)
    except ValueError:  # the key expired between add() and incr()
        cache.set(key, 1, 26 * 3600)
        used = 1
    return used <= settings.LLM_DAILY_REQUEST_LIMIT


def _ms(start):
    return round((time.monotonic() - start) * 1000, 1)
