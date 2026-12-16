"""
Sends the evaluation queries through the real RecommendationEngine.

It writes the synthetic workers to the database, so it refuses to run outside
a Django test database. It is meant for users/tests/test_search_quality.py.
"""
from django.contrib.auth import get_user_model
from django.db import connection

from users.models import WorkerProfile
from users.services import RecommendationEngine

STRATEGIES = ("tfidf", "hybrid", "fallback")
# What the frontend asks for: pageSize 10 in src/api/recommendations.js.
TOP_N = 10
EMAIL_DOMAIN = "search-eval.test"


def require_test_database():
    name = str(connection.settings_dict.get("NAME") or "")
    if not name.startswith("test_"):
        raise RuntimeError(
            "search_eval writes synthetic workers, so it only runs in a Django test "
            f"database (a name that starts with 'test_'), not in {name!r}."
        )


def create_workers(workers):
    """Creates the synthetic workers and returns {WorkerProfile pk: eval worker id}."""
    require_test_database()
    User = get_user_model()
    by_profile = {}
    for worker in workers:
        user = User.objects.create_user(
            email=f"{worker.id}@{EMAIL_DOMAIN}", password=None, role="WORKER",
        )
        # Creating a WORKER already makes an empty profile (users/signals.py).
        profile, _ = WorkerProfile.objects.update_or_create(
            user=user,
            defaults={
                "profession": worker.profession,
                "bio": worker.bio,
                "years_experience": worker.years,
                "average_rating": worker.rating,
                "is_verified": True,
            },
        )
        by_profile[profile.pk] = worker.id
    return by_profile


def rank_queries(queries, strategy, by_profile, top_n=TOP_N):
    """
    {query id: [(eval worker id, engine score), ...]}, in the order the engine
    returns them, which is the order the user sees.
    """
    return rank_searches({query.id: (query.text, {}) for query in queries}, strategy, by_profile, top_n)


def rank_searches(searches, strategy, by_profile, top_n=TOP_N):
    """
    Like rank_queries, for searches that carry their own filters, as the
    endpoint receives them: searches is {id: (text, filters)}. A search
    without text (None) is one the user never makes, and ranks nothing.
    """
    require_test_database()
    engine = RecommendationEngine()
    engine.train_model(force_retrain=True)
    try:
        return {
            search_id: [
                (by_profile.get(result["worker"].pk, f"other-{result['worker'].pk}"), result["score"])
                for result in engine.get_recommendations(text, strategy=strategy, top_n=top_n, filters=filters)
            ] if text is not None else []
            for search_id, (text, filters) in searches.items()
        }
    finally:
        # The model lives in the shared cache: do not leave one trained on
        # workers that the test transaction is about to roll back.
        engine.invalidate_cache()
