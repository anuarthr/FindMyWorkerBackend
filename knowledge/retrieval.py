"""
From a question to the passages that answer it, or to «it is not in the sources».

retrieve() is the entry point, for the endpoint and for whoever writes an answer
later with these passages. Two lists:

- by words: PostgreSQL's full-text search in Spanish. A passage does not need all
  the words of the question. ts_rank() does not know that «trabajador» is everywhere
  and «retracto» in three passages, so each word is weighed by how rare it is.
- by meaning: the cosine of the vectors (pgvector), if there is a provider.

They are joined by position with Reciprocal Rank Fusion, since their scores do not
compare. If the provider fails, the words answer alone.

There is an answer when the best passage reaches a minimum: of cosine, if the minimum
of that model has been measured, or else of the word score. Both were chosen with the
dev questions (docs/KNOWLEDGE_RAG.md, «Cuándo dice que no lo encuentra»).
"""
import logging
from dataclasses import dataclass, field

from django.core.cache import cache
from django.db import connection
from pgvector.django import CosineDistance

from intake.privacy import redact
from users.search_eval.vectors import reciprocal_rank_fusion

from .embeddings import EmbeddingError, get_embedder
from .models import Passage
from .text import searchable

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 5
CANDIDATES = 20  # what each list gives to the fusion

MIN_WORD_SCORE = 1.72
# Per model: the cosines of two models are on different scales. A model that is not here
# still helps to rank, and the word score decides whether there is an answer.
MIN_COSINE = {}

COOLDOWN_KEY = 'knowledge:embeddings:cooldown'
COOLDOWN_SECONDS = 60  # without asking a provider that just failed: each try makes someone wait

_FROM_SETTINGS = object()

# The words of a question as the index stores them, without the empty ones.
WORDS_SQL = "SELECT unnest(tsvector_to_array(to_tsvector('spanish', %s)))"

# A word in no passage gets no row. The weight is BM25's idf.
RANK_SQL = """
WITH term AS (
    SELECT asked.query, ln(1 + (total.n - found.n + 0.5) / (found.n + 0.5)) AS weight
    FROM (SELECT unnest(%s::text[])::tsquery AS query) asked
    CROSS JOIN (SELECT count(*) AS n FROM knowledge_passage) total
    CROSS JOIN LATERAL (SELECT count(*) AS n FROM knowledge_passage WHERE search @@ asked.query) found
)
SELECT passage.key, sum(term.weight * ts_rank(passage.search, term.query)) AS score
FROM knowledge_passage passage
JOIN term ON passage.search @@ term.query
GROUP BY passage.key
ORDER BY score DESC, passage.key
LIMIT %s
"""


@dataclass(frozen=True)
class Retrieval:
    answered: bool
    passages: list = field(default_factory=list)  # Passage, best first; empty without an answer
    mode: str = 'words'  # 'words' or 'hybrid'


@dataclass(frozen=True)
class Ranking:
    """Everything retrieve() decides with; the evaluation reads it before the decision."""

    words: list  # [(passage key, score)], best first
    vectors: list  # [(passage key, cosine)], best first; empty without vectors
    model: str = ''

    @property
    def mode(self):
        return 'hybrid' if self.vectors else 'words'

    @property
    def keys(self):
        if not self.vectors:
            return [key for key, _ in self.words]
        lists = [[key for key, _ in ranking] for ranking in (self.words, self.vectors)]
        return [key for key, _ in reciprocal_rank_fusion(lists)]

    @property
    def answered(self):
        if self.vectors and self.model in MIN_COSINE:
            return self.vectors[0][1] >= MIN_COSINE[self.model]
        return bool(self.words) and self.words[0][1] >= MIN_WORD_SCORE


def retrieve(question, limit=DEFAULT_LIMIT, embedder=_FROM_SETTINGS, any_score=False):
    """
    The best passages for a question, up to `limit`, or none if the sources do not answer it.

    any_score: the passages even below the minimum, with `answered` saying if they reach it,
    for whoever reads them before showing them (answers.py).
    """
    ranking = rank(question, get_embedder() if embedder is _FROM_SETTINGS else embedder)
    if not ranking.answered and not any_score:
        return Retrieval(answered=False, mode=ranking.mode)
    keys = ranking.keys[:limit]
    found = Passage.objects.defer('search', 'embedding').in_bulk(keys, field_name='key')
    return Retrieval(answered=ranking.answered, passages=[found[key] for key in keys if key in found], mode=ranking.mode)


def rank(question, embedder=None):
    """The two lists. What redact() recognises as personal data is covered before the database and the provider see it."""
    question, _ = redact(' '.join(question.split()))
    words = rank_by_words(question)
    if embedder is None or cache.get(COOLDOWN_KEY):
        return Ranking(words, [])
    try:
        vector = embedder.embed_question(question)
    except EmbeddingError as error:
        cache.set(COOLDOWN_KEY, True, COOLDOWN_SECONDS)
        logger.warning('Knowledge: %s gave no vector (%s); searching by words', embedder.model, error)
        return Ranking(words, [])
    return Ranking(words, rank_by_vector(vector, embedder.model), embedder.model)


def rank_by_words(question, limit=CANDIDATES):
    with connection.cursor() as cursor:
        cursor.execute(WORDS_SQL, [searchable(question)])
        terms = [_quoted(word) for (word,) in cursor.fetchall()]
        if not terms:
            return []
        cursor.execute(RANK_SQL, [terms, limit])
        return [(key, float(score)) for key, score in cursor.fetchall()]


def _quoted(word):
    """A word as a tsquery literal: what it holds is text and not an operator."""
    return "'" + word.replace('\\', '\\\\').replace("'", "''") + "'"


def rank_by_vector(vector, model, limit=CANDIDATES):
    """Exact search: the cosine with every passage that has a vector of that model."""
    rows = (
        Passage.objects.filter(embedding_model=model, embedding__isnull=False)
        .annotate(distance=CosineDistance('embedding', vector))
        .order_by('distance', 'key')
        .values_list('key', 'distance')[:limit]
    )
    return [(key, 1 - distance) for key, distance in rows]
