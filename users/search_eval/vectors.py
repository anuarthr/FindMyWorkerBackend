"""
Vectors of the evaluation texts, and what ranks and compares lists with them.

data/vectors.json holds the vector of every worker and every query, so the
measurement (compare.py) repeats without the model, its packages or a network.
embed.py writes it. Each vector goes with a hash of the text it came from: when
a biography or a query changes, stale() names it, instead of letting the
figures describe a text that no longer exists.

Only numpy and dataset.py: embed.py imports this module in an environment
without Django.
"""
import base64
import hashlib
import json

import numpy as np

from .dataset import DATA_DIR

VECTORS_FILE = DATA_DIR / "vectors.json"

# How the model was trained: what someone searches and the text that answers it.
QUERY_PREFIX = "query: "
WORKER_PREFIX = "passage: "
# What the engine adds to each biography before indexing it (get_profession_display).
TRADE_NAMES = {
    "PLUMBER": "Plomero", "ELECTRICIAN": "Electricista", "MASON": "Albañil",
    "PAINTER": "Pintor", "CARPENTER": "Carpintero", "OTHER": "Otro",
}

RRF_K = 60  # on dev, any value from 1 to 60 gives almost the same (README.md)
BOOTSTRAP_SAMPLES = 10_000


def texts_to_embed(workers, queries):
    """
    {id: text with its prefix}. A worker's is what the engine indexes, the
    biography and the trade; a query's is what the person wrote.
    """
    texts = {
        worker.id: f"{WORKER_PREFIX}{worker.bio} {TRADE_NAMES[worker.profession]}" for worker in workers
    }
    texts.update({query.id: QUERY_PREFIX + query.text for query in queries})
    return texts


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def encode(vector):
    """Two bytes per number, in base64."""
    return base64.b64encode(np.asarray(vector, dtype="<f2").tobytes()).decode("ascii")


def decode(text):
    vector = np.frombuffer(base64.b64decode(text), dtype="<f2").astype(float)
    return vector / np.linalg.norm(vector)


def load(path=VECTORS_FILE):
    """The file as it is, with "vectors" decoded: {id: unit vector}."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {**data, "vectors": {item: decode(text) for item, text in data["vectors"].items()}}


def stale(stored, texts):
    """The ids without a vector, with one from another text, or that are no longer in texts."""
    hashes = stored["text_hashes"]
    return sorted(
        item for item in texts.keys() | hashes.keys() | stored["vectors"].keys()
        if item not in texts or item not in stored["vectors"]
        or hashes.get(item) != text_hash(texts[item])
    )


def cosines(query_id, worker_ids, vectors):
    """Cosine of the query with each worker, in the order of worker_ids."""
    return np.stack([vectors[worker] for worker in worker_ids]) @ vectors[query_id]


def scaled(scores):
    """
    The scores from 0 (the lowest) to 1 (the highest). The cosines of this model
    fall between 0.7 and 1, so they need it before being mixed with others.
    """
    low, high = scores.min(), scores.max()
    return (scores - low) / (high - low) if high > low else np.zeros_like(scores)


def best_first(scores, worker_ids, allowed=None):
    """[(worker id, score), ...] from the highest score; allowed says who takes part."""
    order = np.argsort(-scores, kind="stable")
    return [(worker_ids[i], float(scores[i])) for i in order if allowed is None or allowed[i]]


def reciprocal_rank_fusion(rankings, k=RRF_K):
    """
    Joins ranked lists of ids: each id scores the sum of 1 / (k + position) over
    the lists that have it (Cormack, Clarke and Büttcher, SIGIR 2009). It looks
    at the positions and not at the scores, so it can join lists whose scores do
    not compare, such as a TF-IDF cosine and the cosine of two dense vectors.
    A tie keeps the order of the first list.
    """
    scores = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + position)
    return sorted(scores.items(), key=lambda pair: -pair[1])


def paired_bootstrap(first, second, samples=BOOTSTRAP_SAMPLES, seed=0):
    """
    Mean of first - second, query by query, and its 95 % interval when the
    queries are drawn again with replacement: (mean, low, high). If the interval
    contains 0, these queries cannot tell the two apart.
    """
    differences = np.asarray(first, dtype=float) - np.asarray(second, dtype=float)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(differences), (samples, len(differences)))
    low, high = np.percentile(differences[picks].mean(axis=1), [2.5, 97.5])
    return float(differences.mean()), float(low), float(high)
