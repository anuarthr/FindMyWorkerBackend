"""
One request, several models: ask() tries the deployments of a route until one
gives an answer the feature can use.

Before each attempt it looks at the ledger: who has quota left, who asked to
wait, who keeps failing. Each deployment gets one try per request. Asking the
same one again would spend another of its 100 requests a day, while the person
waits, on a model that has just failed; the next one is a better bet.
"""
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from .catalog import Deployment
from .client import ProviderError, post_chat, usage
from .ledger import DatabaseLedger
from .routes import api_key
from .state import COOLING_DOWN, DAILY_LIMIT, DAY, DEFAULT_COOLDOWN, OK, TOO_LONG, state_of
from .strategies import STRATEGIES
from .tokens import reserved_tokens

logger = logging.getLogger(__name__)

# With less time than this left, another attempt would only make the person wait.
MIN_ATTEMPT_SECONDS = 3


@dataclass(frozen=True)
class Attempt:
    deployment: str
    outcome: str
    latency_ms: float


@dataclass(frozen=True)
class Answer:
    value: object  # what check() made of the model's answer
    deployment: Deployment
    model: str  # the one the provider says that answered
    input_tokens: int
    output_tokens: int
    attempts: tuple[Attempt, ...]  # the last one is the good one


class NoAnswer(ProviderError):
    """
    No deployment of the route gave a usable answer.

    reason: the last attempt's or, if nobody could be asked, daily_limit (all
    of them have spent their day), too_long (the request fits in none) or
    cooling_down (a pause that ends by itself: the minute's quota, a 429 or
    the circuit breaker). states says which one applies to each deployment.
    """

    def __init__(self, reason, attempts=(), states=None):
        super().__init__(reason)
        self.attempts = tuple(attempts)
        self.states = states or {}


def ask(route, body, check, ledger=None, send=None, clock=timezone.now):
    """
    Send a chat completions body (without the model, which the route decides)
    and return an Answer, or raise NoAnswer.

    check(payload) returns what the feature needs from the provider's JSON, or
    raises ProviderError('invalid_output' or 'bad_response') to try the next model.
    """
    ledger = ledger or DatabaseLedger()
    send = send or _send
    request_id, arrived = uuid.uuid4(), clock()
    needed = reserved_tokens(body)
    attempts = []
    while True:
        now = clock()
        calls = ledger.recent(route.deployments, now - DAY)
        states = {
            deployment.id: state_of(deployment, calls[deployment.id], now, needed) for deployment in route.deployments
        }
        tried = {attempt.deployment for attempt in attempts}
        usable = [
            deployment for deployment in route.deployments
            if deployment.id not in tried and states[deployment.id].usable
        ]
        seconds_left = route.deadline - (now - arrived).total_seconds()
        if not usable or seconds_left < MIN_ATTEMPT_SECONDS:
            reason = _why(attempts, states)
            if not attempts:
                ledger.turn_away(request_id, route.name, reason, now)
            raise NoAnswer(reason, attempts, states)

        deployment = STRATEGIES[route.strategy](usable, calls)[0]
        ticket = ledger.open(request_id, route.name, deployment, len(attempts) + 1, needed, now)
        timeout = min(route.attempt_timeout, seconds_left, route.patience if len(usable) > 1 else route.attempt_timeout)
        reply, value, error = None, None, None
        try:
            reply = send(deployment, body, timeout)
            value = check(reply.payload)
        except ProviderError as caught:
            error = caught
        ended = clock()
        latency_ms = round((ended - now).total_seconds() * 1000, 1)
        # An answer the feature cannot use spent its tokens all the same.
        input_tokens, output_tokens = usage(reply.payload) if reply else (0, 0)
        model = _model(reply, deployment)
        ledger.close(
            ticket,
            outcome=error.reason if error else OK,
            latency_ms=latency_ms,
            http_status=error.status if error else 200,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            response_model=model if reply else '',
            retry_at=_retry_at(error, ended),
            remaining_requests=reply.remaining_requests if reply else None,
        )
        attempts.append(Attempt(deployment.id, error.reason if error else OK, latency_ms))
        if error is None:
            return Answer(value, deployment, model, input_tokens, output_tokens, tuple(attempts))
        logger.warning('Gateway, route %s: %s did not answer (%s)', route.name, deployment.id, error)


def _send(deployment, body, timeout):
    body = {**body, 'model': deployment.model}
    if deployment.reasoning_effort:
        body['reasoning_effort'] = deployment.reasoning_effort
    return post_chat(deployment.base_url, api_key(deployment), body, timeout)


def _model(reply, deployment):
    named = reply.payload.get('model') if reply and isinstance(reply.payload, dict) else None
    # It comes from outside and goes into columns of 100 characters.
    return named[:100] if named and isinstance(named, str) else deployment.model


def _retry_at(error, now):
    if error is None or error.reason != 'rate_limited':
        return None
    if not error.retry_after:
        return now + DEFAULT_COOLDOWN
    # A day at most: the ledger does not look further back.
    return now + timedelta(seconds=min(error.retry_after, DAY.total_seconds()))


def _why(attempts, states):
    if attempts:
        return attempts[-1].outcome
    names = {state.name for state in states.values()}
    for name in (DAILY_LIMIT, TOO_LONG):
        if names == {name}:
            return name
    return COOLING_DOWN
