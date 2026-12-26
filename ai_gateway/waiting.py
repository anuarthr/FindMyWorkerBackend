"""
Waiting for the quota of the minute, for the features that have no other model to ask.

ask() never waits: when a model has no room it goes to the next one of the route. A route
with only one has no next one, and in the free plan a few requests fill its minute. That
room comes back in seconds, as the calls that filled it turn a minute old.
"""
import threading
import time

from django.utils import timezone

from ai_traces import attributes as names
from ai_traces.spans import span

from .ledger import DatabaseLedger
from .state import COOLING_DOWN, DAY, MINUTE_LIMIT, state_of

# One lock for each route: who waits for one model must not take the wait from a feature
# that asks another.
_locks = {}


def wait_for_room(route, needed, until, ledger=None, clock=timezone.now, sleep=None):
    """
    Returns when some model of the route has room for a request of `needed` tokens
    (tokens.reserved_tokens), so that ask() finds it.

    until: when the feature has to have its answer. It only waits if a whole one still fits
    after the wait (route.attempt_timeout). Otherwise it returns at once, and also when
    waiting a little does not help: the day's quota is gone, or the model is failing. Call
    ask() after it in any case: it says why nobody could be asked.

    Only one request of each route waits at a time, and for the others it returns at once:
    they would wait for the same room, each with a connection to the database taken.
    """
    ledger = ledger or DatabaseLedger()
    sleep = sleep or time.sleep
    pause = _pause(route, needed, ledger, clock())
    lock = _locks.setdefault(route.name, threading.Lock())
    if not pause or not lock.acquire(blocking=False):
        return
    try:
        # Again after each pause: meanwhile, another feature may have taken the room.
        while pause and (until - clock()).total_seconds() - pause >= route.attempt_timeout:
            with span('wait_for_room', {names.ROUTE: route.name}):
                sleep(pause)
            pause = _pause(route, needed, ledger, clock())
    finally:
        lock.release()


def _pause(route, needed, ledger, now):
    """Seconds until there is room. 0: there is, or what is missing does not come back by waiting a little."""
    calls = ledger.recent(route.deployments, now - DAY)
    states = [state_of(deployment, calls[deployment.id], now, needed) for deployment in route.deployments]
    if any(state.usable for state in states):
        return 0
    ends = [state.until for state in states if state.name in (MINUTE_LIMIT, COOLING_DOWN)]
    return (min(ends) - now).total_seconds() if ends else 0
