"""
Whether a deployment can take a request now, worked out from its last calls.

There are no counters and no switches kept in memory: everything comes from
the ledger, one row per call. A restart (Render's free service has several a
day) forgets nothing, two processes agree, and the answer to «why was this
model skipped?» can be checked by hand with the rows.

A day here is the last 24 hours, not a calendar day. Groq gives its requests
back one by one, every 864 seconds, and with a calendar day the app could spend
two quotas around midnight. At most N calls in any 24 hours stays under both
that kind of quota and one that starts again at a fixed hour.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

DAY = timedelta(hours=24)
MINUTE = timedelta(seconds=60)

# Outcomes of a call.
PENDING = 'pending'  # sent, not answered yet; or the process died waiting
OK = 'ok'
# Failures that say something about the deployment. A 429 has a pause of its own, and an
# answer that does not fit the feature, or a 400, says more about the request.
UNHEALTHY = frozenset({'timeout', 'unreachable', 'bad_response'})
UNHEALTHY_STATUS = frozenset({401, 403, 404, 408, 498})
# The provider may have worked on it, so it may have charged it.
MAYBE_CHARGED = frozenset({PENDING, 'timeout', 'bad_response'})

# A 429 without Retry-After.
DEFAULT_COOLDOWN = timedelta(seconds=60)
# Circuit breaker: after this many failures in a row nobody is sent there for a while; then
# one request tries it, and each new failure doubles the wait.
BREAKER_FAILURES = 3
BREAKER_WAIT = timedelta(seconds=60)
BREAKER_MAX_WAIT = timedelta(minutes=15)
# An unanswered call older than this is not on its way any more.
IN_FLIGHT = timedelta(seconds=60)

READY = 'ready'
HALF_OPEN = 'half_open'  # it was failing: the next request tries it
CIRCUIT_OPEN = 'circuit_open'
COOLING_DOWN = 'cooling_down'
MINUTE_LIMIT = 'minute_limit'
DAILY_LIMIT = 'daily_limit'
TOO_LONG = 'too_long'  # this request does not fit in it, however long it waits


@dataclass
class Call:
    """One attempt, as the ledger has it."""

    deployment: str
    started_at: datetime
    outcome: str = PENDING
    http_status: int | None = None
    latency_ms: float = 0.0
    reserved_tokens: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    retry_at: datetime | None = None

    @property
    def tokens(self):
        """What it takes from the quota: what it spent or, if nobody said, what it could have spent."""
        spent = self.input_tokens + self.output_tokens
        return spent or (self.reserved_tokens if self.outcome in MAYBE_CHARGED else 0)

    @property
    def unhealthy(self):
        return self.outcome in UNHEALTHY or (
            self.outcome == 'http_error'
            and (self.http_status is None or self.http_status >= 500 or self.http_status in UNHEALTHY_STATUS)
        )

    @property
    def ended_at(self):
        return self.started_at + timedelta(milliseconds=self.latency_ms)


@dataclass(frozen=True)
class State:
    name: str
    until: datetime | None = None  # when it can be asked again, if it is known

    @property
    def usable(self):
        return self.name in (READY, HALF_OPEN)


def state_of(deployment, calls, now, needed=0):
    """
    calls: the ones of this deployment in the last DAY, oldest first.
    needed: tokens the request can spend.
    """
    limits = deployment.limits
    longest = [limit for limit in (limits.tokens_per_minute, limits.tokens_per_day, deployment.context_window) if limit]
    if longest and needed > min(longest):
        return State(TOO_LONG)

    free_at = _free_at(calls, DAY, limits.requests_per_day, limits.tokens_per_day, needed)
    if free_at:
        return State(DAILY_LIMIT, free_at)

    asked_to_wait = max((call.retry_at for call in calls if call.retry_at), default=None)
    if asked_to_wait and asked_to_wait > now:
        return State(COOLING_DOWN, asked_to_wait)

    retry_at = _breaker(calls)
    if retry_at and retry_at > now:
        return State(CIRCUIT_OPEN, retry_at)
    if retry_at and any(
        call.outcome == PENDING and call.started_at >= retry_at and now - call.started_at < IN_FLIGHT for call in calls
    ):
        return State(CIRCUIT_OPEN)  # another request is already trying it

    last_minute = [call for call in calls if call.started_at > now - MINUTE]
    free_at = _free_at(last_minute, MINUTE, limits.requests_per_minute, limits.tokens_per_minute, needed)
    if free_at:
        return State(MINUTE_LIMIT, free_at)
    return State(HALF_OPEN if retry_at else READY)


def used_share(deployment, calls):
    """The part of the day's quota already spent, by requests or by tokens, whichever is closer to its end."""
    limits = deployment.limits
    shares = [0.0]
    if limits.requests_per_day:
        shares.append(len(calls) / limits.requests_per_day)
    if limits.tokens_per_day:
        shares.append(sum(call.tokens for call in calls) / limits.tokens_per_day)
    return max(shares)


def _breaker(calls):
    """When to try again a deployment that failed several times in a row; None if it is not failing."""
    failures, last = 0, None
    for call in reversed(calls):
        if call.outcome == OK:
            break
        if call.unhealthy:
            failures += 1
            last = last or call
    if failures < BREAKER_FAILURES:
        return None
    # The exponent is capped too: the wait stops growing long before it.
    wait = min(BREAKER_WAIT * 2 ** min(failures - BREAKER_FAILURES, 10), BREAKER_MAX_WAIT)
    return last.ended_at + wait


def _free_at(calls, window, max_requests, max_tokens, needed):
    """When enough calls have left the window for one more request; None if it fits already."""
    requests, tokens, free_at = len(calls), sum(call.tokens for call in calls), None
    for call in calls:
        if (max_requests is None or requests < max_requests) and (max_tokens is None or tokens + needed <= max_tokens):
            break
        requests -= 1
        tokens -= call.tokens
        free_at = call.started_at + window
    return free_at
