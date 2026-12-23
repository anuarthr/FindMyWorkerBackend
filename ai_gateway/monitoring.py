"""
What the gateway panel shows: how each model is now and how it did in the last days.

Everything comes from the ledger (ModelCall). The figures are worked out from
plain rows, so each one can be checked by hand without a database. What each
one means: «El panel» in docs/AI_GATEWAY.md.
"""
from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.metrics import day_bounds, percentile, ratio

from .ledger import DatabaseLedger
from .models import ModelCall
from .routes import ROUTES, api_key, configured_deployments, get_route
from .state import DAY, MINUTE, OK, State, state_of

NO_KEY = 'no_key'
ROW_FIELDS = (
    'request_id', 'attempt', 'started_at', 'route', 'deployment', 'outcome', 'latency_ms',
    'input_tokens', 'output_tokens', 'remaining_requests',
)


def requests_summary(rows):
    """How many requests got an answer, and from which attempt. A request is the rows with the same request_id."""
    requests = {}
    for row in rows:
        requests.setdefault(row['request_id'], []).append(row)
    answered = [max(row['attempt'] for row in tries) for tries in requests.values() if any(row['outcome'] == OK for row in tries)]
    turned_away = sum(1 for tries in requests.values() if all(row['attempt'] == 0 for row in tries))
    first = sum(1 for attempt in answered if attempt == 1)
    return {
        'total': len(requests),
        'answered': len(answered),
        'answered_share': ratio(len(answered), len(requests)),
        'first_try': first,
        'by_fallback': len(answered) - first,
        # Somebody was asked and nobody gave a usable answer.
        'failed': len(requests) - len(answered) - turned_away,
        # Nobody could be asked: without quota or on a pause.
        'turned_away': turned_away,
    }


def list_price(deployment, input_tokens, output_tokens):
    """US dollars the tokens would cost at the provider's list price: with the free quota, nothing was paid."""
    if deployment.list_price is None:
        return None
    price_in, price_out = deployment.list_price
    return round((input_tokens * price_in + output_tokens * price_out) / 1_000_000, 6)


def period_summary(deployment, rows):
    """What a deployment did in the days of the panel."""
    outcomes = Counter(row['outcome'] for row in rows)
    times = [row['latency_ms'] for row in rows if row['outcome'] == OK]
    input_tokens = sum(row['input_tokens'] for row in rows)
    output_tokens = sum(row['output_tokens'] for row in rows)
    return {
        'calls': len(rows),
        'outcomes': dict(sorted(outcomes.items(), key=lambda item: (-item[1], item[0]))),
        'success_rate': ratio(outcomes[OK], len(rows)),
        'latency_ms': {'p50': percentile(times, 50), 'p95': percentile(times, 95)} if times else None,
        'input_tokens': input_tokens,
        'output_tokens': output_tokens,
        'list_price_usd': list_price(deployment, input_tokens, output_tokens),
    }


def provider_count(rows):
    """The last thing the provider said about the requests left today. It also counts the calls made elsewhere."""
    said = [row for row in rows if row['remaining_requests'] is not None]
    if not said:
        return None
    last = max(said, key=lambda row: row['started_at'])
    return {'remaining_requests': last['remaining_requests'], 'at': timezone.localtime(last['started_at']).isoformat()}


def quota(deployment, calls, now):
    """Limits of the gateway for a deployment and how much of each is spent right now."""
    last_minute = [call for call in calls if call.started_at > now - MINUTE]
    limits = deployment.limits
    return {
        'requests_per_minute': {'used': len(last_minute), 'limit': limits.requests_per_minute},
        'requests_per_day': {'used': len(calls), 'limit': limits.requests_per_day},
        'tokens_per_minute': {'used': sum(call.tokens for call in last_minute), 'limit': limits.tokens_per_minute},
        'tokens_per_day': {'used': sum(call.tokens for call in calls), 'limit': limits.tokens_per_day},
    }


def daily(rows, first_day, last_day, deployments):
    """Per Colombian day, every day of the range: requests, answers by a fallback and calls of each deployment."""
    by_day = {}
    for row in rows:
        by_day.setdefault(timezone.localdate(row['started_at']), []).append(row)
    days, day = [], first_day
    while day <= last_day:
        today = by_day.get(day, [])
        summary = requests_summary(today)
        calls = Counter(row['deployment'] for row in today if row['deployment'])
        days.append({
            'date': day.isoformat(),
            **{key: summary[key] for key in ('total', 'answered', 'by_fallback', 'turned_away')},
            'tokens': sum(row['input_tokens'] + row['output_tokens'] for row in today),
            'calls': {deployment.id: calls[deployment.id] for deployment in deployments},
        })
        day += timedelta(days=1)
    return days


def deployment_panel(deployment, calls, rows, now):
    state = state_of(deployment, calls, now) if api_key(deployment) else State(NO_KEY)
    return {
        'id': deployment.id,
        'provider': deployment.provider,
        'model': deployment.model,
        'state': state.name,
        'available_at': timezone.localtime(state.until).isoformat() if state.until else None,
        'quota': quota(deployment, calls, now),
        'provider_count': provider_count(rows),
        **period_summary(deployment, rows),
    }


def build_panel(days, now=None):
    """The state now and the last `days` Colombian days, today included. Only reads; no model is called."""
    now = now or timezone.now()
    last_day = timezone.localdate(now)
    first_day = last_day - timedelta(days=days - 1)
    start, end = day_bounds(first_day, last_day)
    rows = list(ModelCall.objects.filter(started_at__gte=start, started_at__lt=end).values(*ROW_FIELDS))
    deployments = configured_deployments()
    calls = DatabaseLedger().recent(deployments, now - DAY)
    routes = [get_route(name) for name in ROUTES]
    return {
        'generated_at': timezone.localtime(now).isoformat(),
        'range': {
            'from': first_day.isoformat(), 'to': last_day.isoformat(), 'days': days, 'timezone': settings.TIME_ZONE,
        },
        'routes': [
            {
                'name': route.name,
                'strategy': route.strategy,
                'deployments': [deployment.id for deployment in route.deployments],
                'patience_seconds': route.patience,
                'attempt_timeout_seconds': route.attempt_timeout,
                'deadline_seconds': route.deadline,
                'requests': requests_summary([row for row in rows if row['route'] == route.name]),
            }
            for route in routes
        ],
        'deployments': [
            deployment_panel(
                deployment, calls[deployment.id], [row for row in rows if row['deployment'] == deployment.id], now,
            )
            for deployment in deployments
        ],
        'days': daily(rows, first_day, last_day, deployments),
    }
