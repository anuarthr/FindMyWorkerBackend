"""
The engine's tfidf and hybrid lists without a database.

RecommendationEngine reads its workers from the database, so runner.py needs
PostGIS. OfflineEngine is the same engine with the synthetic workers held in
memory: it replaces the two places that ask the database for them, building the
index and _strategy_tfidf, and keeps everything else as it is (spelling,
preprocessing, trade detection, hybrid weights). It is what another way of
ranking is compared with, in seconds and in a test without a database.

It is a copy of those two places, so it can drift from the engine:
users/tests/test_search_vectors.py holds it to the figures of baseline.json,
which are measured with PostGIS.
"""
import numpy as np
from django.utils import translation
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from users.models import WorkerProfile
from users.services.recommendation_engine import RecommendationEngine
from users.services.spelling import SpellingCorrector


class OfflineEngine(RecommendationEngine):
    """Only for the strategies tfidf and hybrid, without filters."""

    def __init__(self, workers):
        # Not super().__init__(): it loads the model the app keeps in the cache.
        self.worker_ids = [worker.id for worker in workers]
        # Never saved: the pk is the position in worker_ids.
        self.profiles = [
            WorkerProfile(
                pk=position, profession=worker.profession, bio=worker.bio,
                years_experience=worker.years, average_rating=worker.rating,
            )
            for position, worker in enumerate(workers)
        ]
        self.professions = np.array([worker.profession for worker in workers])
        self.ratings = np.array([float(worker.rating) for worker in workers])
        with translation.override("es"):
            corpus = [
                self.preprocess_text(f"{profile.bio} {profile.get_profession_display()}")
                for profile in self.profiles
            ]
        self.vectorizer = TfidfVectorizer(**self.TFIDF_CONFIG)
        self.tfidf_matrix = self.vectorizer.fit_transform(corpus)
        self.spelling = SpellingCorrector(
            corpus, extra_words=self._spelling_vocabulary(), stopwords=self.DOMAIN_STOPWORDS,
        )

    def _strategy_tfidf(self, processed_query, top_n, filters):
        if filters:
            raise NotImplementedError("OfflineEngine has no filters")
        similarities = self._similarities(processed_query)
        candidates = similarities.argsort()[-top_n * 3:][::-1]
        return [
            {"worker": self.profiles[i], "score": float(similarities[i]), "explanation": {}}
            for i in candidates if similarities[i] > 0
        ][:top_n]

    def _similarities(self, processed_query):
        return cosine_similarity(self.vectorizer.transform([processed_query]), self.tfidf_matrix)[0]

    def rank(self, text, strategy, top_n):
        """[(worker id, engine score), ...], best first, like runner.rank_queries."""
        return [
            (self.worker_ids[result["worker"].pk], result["score"])
            for result in self.get_recommendations(text, strategy=strategy, top_n=top_n)
        ]

    def similarities(self, text):
        """TF-IDF similarity of the query with every worker, in the order of worker_ids."""
        return self._similarities(self.preprocess_query(text)[0])

    def trade(self, text):
        """The trade the hybrid reads in the query, or None."""
        return self._detect_profession(self.correct_spelling(text)[0])

    def hybrid_scores(self, text, similarities):
        """
        The hybrid's score of every worker, given a similarity for each. The
        engine only scores the workers TF-IDF finds; here anyone can take part.
        """
        trade = self.trade(text)
        weights = self.HYBRID_WEIGHTS if trade else self.HYBRID_WEIGHTS_NO_PROFESSION
        return (
            weights["tfidf_score"] * similarities
            + weights["profession_match"] * (self.professions == trade)
            + weights["rating_boost"] * self.ratings / 5
        )
