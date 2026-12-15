"""
How the AI behaves in production, from the logs it already keeps (IA-11).

«Cuéntame qué pasa» comes from IntakeLog; the search, from RecommendationLog
through the recommendation analytics (users/views/analytics_views.py), so each
search figure has one calculation for both endpoints. A day is a Colombian day,
like the daily limit on model calls. The intake figures are worked out from
plain rows: each one can be checked by hand without a database.

What each figure means: «Panel de calidad» in docs/PROBLEM_INTAKE.md.
"""
from collections import Counter
from datetime import datetime, time, timedelta

from django.conf import settings
from django.utils import timezone

from users.models import RecommendationLog
from users.views.analytics_views import (
    recommendation_basic_metrics,
    recommendation_engagement_metrics,
    recommendation_strategy_metrics,
)

from .models import IntakeLog
from .prompts import PROMPT_VERSION

SOURCES = ('model', 'cache', 'rules', 'guard')
# The provider was asked and gave no valid answer: the call still took one of the day's slots.
ASKED_REASONS = frozenset({'rate_limited', 'timeout', 'http_error', 'unreachable', 'bad_response', 'invalid_output'})
# It replays answers recorded earlier: it spends no quota (its tokens were spent when recording).
NO_QUOTA_PROVIDERS = frozenset({'simulated'})
ROW_FIELDS = (
    'created_at', 'source', 'fallback_reason', 'provider', 'prompt_version', 'latency_ms',
    'prompt_tokens', 'completion_tokens', 'redactions', 'blocked_sentences',
)
EMPTY_SEARCH = {
    'total_queries': 0, 'unique_users': 0, 'avg_response_time_ms': None, 'cache_hit_rate': None,
    'avg_results_per_query': None, 'avg_ctr': None, 'avg_conversion_rate': None, 'avg_mrr': None,
    'by_strategy': {},
}


def percentile(values, percent):
    """Nearest rank: the smallest value with at least `percent` % of the values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = -(-percent * len(ordered) // 100)  # the ceiling, without floating point
    return ordered[max(rank, 1) - 1]


def ratio(part, whole):
    return round(part / whole, 4) if whole else None


def latency(rows):
    """Mean and 95th percentile of latency_ms, in milliseconds; None without rows."""
    values = [row['latency_ms'] for row in rows]
    if not values:
        return None
    return {
        'calls': len(values),
        'mean': round(sum(values) / len(values), 1),
        'p95': round(percentile(values, 95), 1),
    }


def spends_quota(row):
    return row['provider'] not in NO_QUOTA_PROVIDERS


def is_model_call(row):
    """It took one of the day's slots (LLM_DAILY_REQUEST_LIMIT): the provider was asked."""
    return spends_quota(row) and (row['source'] == 'model' or row['fallback_reason'] in ASKED_REASONS)


def by_source(rows):
    counts = Counter(row['source'] for row in rows)
    sources = SOURCES + tuple(sorted(set(counts) - set(SOURCES)))
    return {source: {'count': counts[source], 'share': ratio(counts[source], len(rows))} for source in sources}


def fallback_reasons(rows):
    """Why the rules answered, most frequent first; the share is of all the calls."""
    counts = Counter(row['fallback_reason'] for row in rows if row['fallback_reason'])
    return [
        {'reason': reason, 'count': count, 'share': ratio(count, len(rows))}
        for reason, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def privacy(rows):
    """Personal data hidden (privacy.py) and sentences to the assistant removed (guardrails.py)."""
    with_redactions = sum(1 for row in rows if row['redactions'])
    with_blocked = sum(1 for row in rows if row['blocked_sentences'])
    return {
        'redactions': sum(row['redactions'] for row in rows),
        'calls_with_redactions': with_redactions,
        'calls_with_redactions_share': ratio(with_redactions, len(rows)),
        'blocked_sentences': sum(row['blocked_sentences'] for row in rows),
        'calls_with_blocked_sentences': with_blocked,
        'calls_with_blocked_sentences_share': ratio(with_blocked, len(rows)),
    }


def tokens_per_answer(rows):
    """Average tokens of the model's answers that spent quota; None without any."""
    answers = [row for row in rows if row['source'] == 'model' and spends_quota(row)]
    if not answers:
        return None
    prompt = sum(row['prompt_tokens'] for row in answers)
    completion = sum(row['completion_tokens'] for row in answers)
    return {
        'answers': len(answers),
        'prompt': round(prompt / len(answers), 1),
        'completion': round(completion / len(answers), 1),
        'total': round((prompt + completion) / len(answers), 1),
    }


def usage(rows):
    """Model calls and the tokens they spent. An answer outside the schema spent its tokens too."""
    quota = [row for row in rows if spends_quota(row)]
    prompt = sum(row['prompt_tokens'] for row in quota)
    completion = sum(row['completion_tokens'] for row in quota)
    return {
        'model_calls': sum(1 for row in rows if is_model_call(row)),
        'turned_away': sum(1 for row in rows if row['fallback_reason'] == 'daily_limit'),
        'prompt_tokens': prompt,
        'completion_tokens': completion,
        'total_tokens': prompt + completion,
        'per_answer': tokens_per_answer(rows),
    }


def summarize(rows):
    """The intake figures of some IntakeLog rows (dicts with ROW_FIELDS)."""
    sources = by_source(rows)
    return {
        'calls': len(rows),
        'by_source': sources,
        'fallback_reasons': fallback_reasons(rows),
        'latency_ms': {
            'all': latency(rows),
            **{source: latency([row for row in rows if row['source'] == source]) for source in sources},
        },
        'privacy': privacy(rows),
        'usage': usage(rows),
    }


def daily(rows, first_day, last_day, call_limit, token_quota):
    """Model calls and tokens per Colombian day, every day of the range, against the limits."""
    days = {}
    day = first_day
    while day <= last_day:
        days[day] = {
            'date': day.isoformat(), 'model_calls': 0, 'turned_away': 0,
            'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0,
        }
        day += timedelta(days=1)
    for row in rows:
        entry = days.get(timezone.localdate(row['created_at']))
        if entry is None:
            continue
        entry['model_calls'] += is_model_call(row)
        entry['turned_away'] += row['fallback_reason'] == 'daily_limit'
        if spends_quota(row):
            entry['prompt_tokens'] += row['prompt_tokens']
            entry['completion_tokens'] += row['completion_tokens']
            entry['total_tokens'] += row['prompt_tokens'] + row['completion_tokens']
    series = list(days.values())
    # max() keeps the first of a tie: the earliest day.
    busiest = max(series, key=lambda entry: entry['model_calls'])
    heaviest = max(series, key=lambda entry: entry['total_tokens'])
    return {
        'limits': {'model_calls': call_limit, 'tokens': token_quota},
        'peak_model_calls': {'date': busiest['date'], 'value': busiest['model_calls']},
        'peak_tokens': {'date': heaviest['date'], 'value': heaviest['total_tokens']},
        # The counter of the limit lives in the cache: a restart empties it.
        'days_over_call_limit': sum(1 for entry in series if entry['model_calls'] > call_limit),
        'days_over_token_quota': sum(1 for entry in series if entry['total_tokens'] > token_quota),
        'days_with_turned_away': sum(1 for entry in series if entry['turned_away']),
        'days': series,
    }


def by_prompt_version(rows):
    """Each prompt version seen, in the order they started answering."""
    groups = {}
    for row in rows:
        groups.setdefault(row['prompt_version'], []).append(row)
    versions = []
    for version, group in groups.items():
        moments = [row['created_at'] for row in group]
        versions.append({
            'version': version,
            'calls': len(group),
            'first_at': min(moments),
            'last_at': max(moments),
            'by_source': by_source(group),
            'model_latency_ms': latency([row for row in group if row['source'] == 'model']),
            'tokens_per_answer': tokens_per_answer(group),
        })
    versions.sort(key=lambda item: item['first_at'])
    for item in versions:
        item['first_at'] = timezone.localtime(item['first_at']).isoformat()
        item['last_at'] = timezone.localtime(item['last_at']).isoformat()
    return versions


def day_bounds(first_day, last_day):
    """From the first moment of first_day to the first of the day after last_day, Colombian time."""
    zone = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(first_day, time.min), zone)
    end = timezone.make_aware(datetime.combine(last_day + timedelta(days=1), time.min), zone)
    return start, end


def search_metrics(start, end):
    logs = RecommendationLog.objects.filter(created_at__gte=start, created_at__lt=end)
    total = logs.count()
    if not total:
        return dict(EMPTY_SEARCH)
    return {
        **recommendation_basic_metrics(logs, total),
        **recommendation_engagement_metrics(logs, total),
        'by_strategy': recommendation_strategy_metrics(logs),
    }


def build_panel(first_day, last_day, prompt_version=''):
    """Everything the panel shows, for the days first_day to last_day (both included). Only reads."""
    start, end = day_bounds(first_day, last_day)
    rows = list(IntakeLog.objects.filter(created_at__gte=start, created_at__lt=end).values(*ROW_FIELDS))
    selected = [row for row in rows if row['prompt_version'] == prompt_version] if prompt_version else rows
    intake = summarize(selected)
    intake['daily'] = daily(
        selected, first_day, last_day, settings.LLM_DAILY_REQUEST_LIMIT, settings.LLM_DAILY_TOKEN_QUOTA,
    )
    return {
        'range': {
            'from': first_day.isoformat(),
            'to': last_day.isoformat(),
            'days': (last_day - first_day).days + 1,
            'timezone': settings.TIME_ZONE,
        },
        'prompt_version': prompt_version or None,
        'current_prompt_version': PROMPT_VERSION,
        'intake': intake,
        # Every version of the range, whatever the filter: to choose and compare.
        'prompt_versions': by_prompt_version(rows),
        # The prompt does not touch the search: only the dates apply.
        'search': search_metrics(start, end),
    }
