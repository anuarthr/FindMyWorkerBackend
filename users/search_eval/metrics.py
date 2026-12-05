"""
Ranking metrics for one query.

A ranking is a list of worker ids, best first. judged maps worker id to its
graded relevance (0, 1 or 2; a missing id means 0). A worker counts as
relevant from grade 1.
"""
from math import log2


def dcg(gains):
    """Discounted cumulative gain: the sum over positions i = 1, 2... of (2^gain - 1) / log2(i + 1)."""
    return sum((2 ** gain - 1) / log2(position + 1) for position, gain in enumerate(gains, start=1))


def ndcg_at_k(ranking, judged, k):
    """DCG of the top k divided by the DCG of the best possible top k."""
    ideal = dcg(sorted(judged.values(), reverse=True)[:k])
    if ideal == 0:
        return 0.0
    return dcg([judged.get(worker, 0) for worker in ranking[:k]]) / ideal


def reciprocal_rank(ranking, judged, k):
    """1 / position of the first relevant worker in the top k, or 0 if there is none."""
    for position, worker in enumerate(ranking[:k], start=1):
        if judged.get(worker, 0) >= 1:
            return 1 / position
    return 0.0


def precision_at_k(ranking, judged, k):
    """Share of the k slots that hold a relevant worker; an empty slot counts as a miss."""
    return sum(1 for worker in ranking[:k] if judged.get(worker, 0) >= 1) / k


def recall_at_k(ranking, judged, k):
    """Share of the relevant workers that appear in the top k."""
    relevant = {worker for worker, grade in judged.items() if grade >= 1}
    if not relevant:
        return 0.0
    return len(relevant & set(ranking[:k])) / len(relevant)
