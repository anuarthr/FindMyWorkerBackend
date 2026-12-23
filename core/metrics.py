"""Small calculations shared by the admin panels (intake/monitoring.py and ai_gateway/monitoring.py)."""
from datetime import datetime, time, timedelta

from django.utils import timezone


def percentile(values, percent):
    """Nearest rank: the smallest value with at least `percent` % of the values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = -(-percent * len(ordered) // 100)  # the ceiling, without floating point
    return ordered[max(rank, 1) - 1]


def ratio(part, whole):
    return round(part / whole, 4) if whole else None


def day_bounds(first_day, last_day):
    """From the first moment of first_day to the first of the day after last_day, Colombian time."""
    zone = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(first_day, time.min), zone)
    end = timezone.make_aware(datetime.combine(last_day + timedelta(days=1), time.min), zone)
    return start, end
