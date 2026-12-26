"""
The agent's tools over the data of the app: the hybrid search and the reviews of the clients.

Same contract as the invented world of the tests (eval/world.py), which is the one
run_turn() asks for. It only reads. What a worker or a client wrote goes without personal
data, because it is sent to the model's provider (intake/privacy.py).
"""
from functools import cached_property

from intake.privacy import redact
from mcp_server.zones import coordinates
from orders.models import Review as ClientReview
from users.models import User, WorkerProfile
from users.services import RecommendationEngine
from users.services.trade_detection import TRADE_WORDS, detect_profession

from .tools import Review, Worker

# What the search tool promises the model (tools.TOOLS).
RESULTS = 5
# Asked of the engine: some may not be for hire, because they have no rate or closed their account.
CANDIDATES = 10
# The newest ones. The model reads this number as the total (tools.reviews_for_model).
REVIEWS = 10


class DatabaseToolbox:
    def __init__(self, client):
        self.client = client

    def search(self, consulta, oficio=None, zona=None, calificacion_minima=None):
        filters = {}
        if oficio:
            filters['profession'] = oficio
        if calificacion_minima:
            filters['min_rating'] = calificacion_minima
        if zona:
            # Without a maximum, the distance counts in the order and leaves nobody out.
            filters['latitude'], filters['longitude'] = coordinates(zona)
        try:
            found = self._engine.get_recommendations(_query(consulta, oficio), 'hybrid', CANDIDATES, filters)
        except ValueError:  # there is nobody with a biography to search among
            return []
        workers = [
            _worker(item['worker'], item['explanation'].get('distance_km')) for item in found
            # Nobody can send an order to themself (ServiceOrderSerializer.validate_worker).
            if item['worker'].user_id != self.client.pk
        ]
        return [worker for worker in workers if worker.can_take_orders][:RESULTS]

    def reviews(self, worker_id):
        # The ones of their public profile (orders.views.worker_reviews).
        rows = ClientReview.objects.filter(service_order__worker_id=worker_id).order_by('-created_at')
        return [Review(rating, redact(comment)[0]) for rating, comment in rows.values_list('rating', 'comment')[:REVIEWS]]

    def workers(self, ids):
        """Those workers as they are now, by id. Who closed their account is not there."""
        profiles = WorkerProfile.objects.filter(pk__in=list(ids)).select_related('user')
        return {profile.pk: _worker(profile) for profile in profiles}

    @cached_property
    def _engine(self):
        # One for the turn: each one reads the whole search model from the cache.
        return RecommendationEngine()


def _query(consulta, oficio):
    """
    With the trade in front when the model chose one and the words do not say it («se cayó un
    pedazo del techo», MASON). The engine reads the trade in the words: with it, everybody
    of that trade takes part, and not only who shares a word with the problem.
    """
    # OTHER is not one trade but all the ones without a category: there the words decide.
    if oficio in (None, 'OTHER') or detect_profession(consulta) == oficio:
        return consulta
    return f'{TRADE_WORDS[oficio][0]} {consulta}'


def _worker(profile, distance_km=None):
    user = profile.user
    return Worker(
        id=profile.pk,
        first_name=user.first_name,
        last_name=user.last_name,
        profession=profile.profession,
        # A deactivated account cannot be hired, whatever its profile says.
        verified=profile.is_verified and user.is_active and user.role == User.Role.WORKER,
        # Zero is a profile without reviews, or one that did not say its years: not a figure to show.
        rating=float(profile.average_rating) or None,
        hourly_rate=float(profile.hourly_rate) if profile.hourly_rate else None,
        years=profile.years_experience or None,
        distance_km=None if distance_km is None else round(distance_km, 1),
        bio=redact(profile.bio)[0],
        is_demo=user.is_demo,
    )
