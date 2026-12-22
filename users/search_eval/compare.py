"""
The engine's lists against the ones that use vectors, on the same queries.

tfidf                  what the web asked for without the client's location until
                       its PR 34 (offline.py).
hybrid                 what the web asks for; the proximity counts 0 here.
vectors                the cosine of each worker with the query (vectors.py).
tfidf+vectors          the two lists joined by reciprocal rank fusion.
hybrid+vectors         the same, with the hybrid list.
hybrid+trade           a control without vectors: the workers TF-IDF finds plus
                       everyone of the trade the query asks for. A vector gives
                       everyone a similarity: without this row, what comes from
                       having more candidates would look like it came from the
                       model. The engine's hybrid scores those same workers
                       now, so the two rows match.
hybrid+trade+vectors   that control with the mean of the two similarities.

Everything there is to choose (the text of each vector, how the lists are
joined) was chosen with the dev queries. test is only for reporting.
"""
import numpy as np

from .dataset import SPLITS, load_queries, load_workers
from .offline import OfflineEngine
from .report import markdown_table, summarize
from .vectors import (
    best_first, cosines, load, paired_bootstrap, reciprocal_rank_fusion, scaled, stale, texts_to_embed,
)

TOP_N = 10  # what the frontend asks for, like runner.TOP_N
# What each list gives to a fusion: twice what is shown, as the hybrid takes from TF-IDF.
CANDIDATES = 2 * TOP_N

SYSTEMS = (
    "tfidf", "hybrid", "vectors", "tfidf+vectors", "hybrid+vectors", "hybrid+trade", "hybrid+trade+vectors",
)
# The questions, fixed before looking at test: does the first rank better than the second?
# Only a yes if, on test, the mean difference is positive and its 95 % interval leaves 0 out.
COMPARISONS = (
    ("vectors", "tfidf"),
    ("vectors", "hybrid"),
    ("tfidf+vectors", "tfidf"),
    ("hybrid+vectors", "hybrid"),
    ("hybrid+trade", "hybrid"),
    ("hybrid+trade+vectors", "hybrid+trade"),
)


def rank_all(query, engine, vectors):
    """{system: [(worker id, score), ...]}, the first TOP_N of each."""
    ids = engine.worker_ids
    lexical = engine.similarities(query.text)
    dense = cosines(query.id, ids, vectors)
    by_vector = best_first(dense, ids)

    def fused(strategy):
        lists = (engine.rank(query.text, strategy, CANDIDATES), by_vector[:CANDIDATES])
        return reciprocal_rank_fusion([[worker for worker, _ in ranking] for ranking in lists])

    found = _highest(lexical, CANDIDATES) & (lexical > 0)
    of_the_trade = engine.professions == engine.trade(query.text)
    mean = (scaled(lexical) + scaled(dense)) / 2
    lists = {
        "tfidf": engine.rank(query.text, "tfidf", TOP_N),
        "hybrid": engine.rank(query.text, "hybrid", TOP_N),
        "vectors": by_vector,
        "tfidf+vectors": fused("tfidf"),
        "hybrid+vectors": fused("hybrid"),
        "hybrid+trade": best_first(
            engine.hybrid_scores(query.text, lexical), ids, found | of_the_trade,
        ),
        "hybrid+trade+vectors": best_first(
            engine.hybrid_scores(query.text, mean), ids,
            found | of_the_trade | _highest(dense, CANDIDATES),
        ),
    }
    return {system: lists[system][:TOP_N] for system in SYSTEMS}


def _highest(scores, count):
    chosen = np.zeros(len(scores), dtype=bool)
    chosen[np.argsort(-scores, kind="stable")[:count]] = True
    return chosen


def run():
    """
    {"reports": {system: report.summarize(...)},
     "differences": {split: {(first, second): how the NDCG@5 changes}}}
    """
    workers, queries, stored = load_workers(), load_queries(), load()
    outdated = stale(stored, texts_to_embed(workers, queries))
    if outdated:
        raise ValueError(f"data/vectors.json does not match the data (run embed.py again): {outdated}")
    engine = OfflineEngine(workers)
    results = {system: {} for system in SYSTEMS}
    for query in queries:
        for system, ranking in rank_all(query, engine, stored["vectors"]).items():
            results[system][query.id] = ranking
    reports = {system: summarize(queries, workers, results[system]) for system in SYSTEMS}
    return {
        "reports": reports,
        "differences": {
            split: {
                pair: difference(reports, *pair, [query.id for query in queries if query.split == split])
                for pair in COMPARISONS
            }
            for split in SPLITS
        },
    }


def difference(reports, first, second, ids):
    """NDCG@5 of first minus second over those queries: mean, 95 % interval and how many change."""
    ours, theirs = (
        [reports[system]["per_query"][i]["ndcg@5"] for i in ids] for system in (first, second)
    )
    mean, low, high = paired_bootstrap(ours, theirs)
    changes = np.round(np.subtract(ours, theirs), 6)
    return {
        "mean": mean, "low": low, "high": high,
        "better": int((changes > 0).sum()), "worse": int((changes < 0).sum()),
    }


def markdown(result, splits=SPLITS):
    """The tables of each split, in Spanish like the README."""
    lines = []
    for split in splits:
        count = result["reports"]["tfidf"]["summary"][split]["queries"]
        lines += [
            f"## {split} ({count} consultas)", "", markdown_table(result["reports"], split), "",
            "| Diferencia de NDCG@5 | Media | Intervalo del 95 % | Mejoran | Empeoran |",
            "|---|---|---|---|---|",
        ]
        for (first, second), change in result["differences"][split].items():
            lines.append(
                f"| {first} menos {second} | {change['mean']:+.3f} | "
                f"de {change['low']:+.3f} a {change['high']:+.3f} | {change['better']} | {change['worse']} |"
            )
        lines.append("")
    return "\n".join(lines)
