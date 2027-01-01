"""How far two readings of the same sentences agree, with what chance alone would give and how sure the figure is."""
from collections import Counter
from math import sqrt


def matrix(pairs, levels):
    """{what the first says: {what the second says: times}}"""
    counts = Counter(pairs)
    return {first: {second: counts[first, second] for second in levels} for first in levels}


def share(hits, total):
    """A share with its 95 % Wilson interval, which does not go below 0 or above 1 with few cases; None without cases."""
    if not total:
        return None
    z = 1.96
    centre = (hits + z * z / 2) / (total + z * z)
    margin = z * sqrt(hits * (total - hits) / total + z * z / 4) / (total + z * z)
    return {
        'hits': hits, 'of': total, 'share': round(hits / total, 3),
        'low': round(max(0, centre - margin), 3), 'high': round(min(1, centre + margin), 3),
    }


def kappa(pairs):
    """
    Cohen's kappa: 1 is always agreeing and 0 is agreeing as often as chance would, given how
    many times each one says each thing. None when both always say the same single thing.
    """
    pairs = list(pairs)
    if not pairs:
        return None
    first, second = Counter(one for one, _ in pairs), Counter(other for _, other in pairs)
    seen = sum(one == other for one, other in pairs) / len(pairs)
    by_chance = sum(first[level] * second[level] for level in first) / len(pairs) ** 2
    return None if by_chance == 1 else round((seen - by_chance) / (1 - by_chance), 3)
