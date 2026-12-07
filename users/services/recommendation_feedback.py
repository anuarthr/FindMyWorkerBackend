"""
Clicks and hires on the results of a search.

Each search is stored in `RecommendationLog` with the ids of the workers it
returned, in order (`top_worker_ids`). These helpers record what the client
did with that list, so that the CTR, the MRR and the conversion rate of the
analytics endpoint come from real use:

- `record_click`: the client opened a worker from the results.
- `record_hire`: the client created an order for a worker found in a search.
"""
import logging
import uuid

from django.db.models import Q

from ..models import RecommendationLog, WorkerProfile

logger = logging.getLogger(__name__)


class WorkerNotInResults(ValueError):
    """The worker was not among the results of that search."""


def result_position(log, worker_id):
    """0-based position of the worker in the results of the search, or None."""
    try:
        return log.top_worker_ids.index(str(worker_id))
    except ValueError:
        return None


def belongs_to(log, user):
    """
    Whether `user` may give feedback on the search `log`.

    A search made with a session belongs to that user. An anonymous search
    belongs to whoever holds its id, which only its response carries.
    """
    if log.user_id is None:
        return True
    return bool(user and user.is_authenticated and user.pk == log.user_id)


def _store_click(log_pk, worker_id, position):
    """
    Keep the best-ranked click of the search.

    The MRR counts the first relevant result of the list, so a click lower in
    the list than the one already stored changes nothing. The condition runs
    in the database, so two clicks at the same time cannot leave the worse one.
    """
    RecommendationLog.objects.filter(pk=log_pk).filter(
        Q(click_position__isnull=True) | Q(click_position__gt=position)
    ).update(worker_clicked_id=worker_id, click_position=position)


def record_click(log, worker_id):
    """
    Record that the client opened `worker_id` from the results of `log`.

    Raises WorkerNotInResults if the worker was not in the results or no
    longer exists. Returns the log with the click it keeps.
    """
    position = result_position(log, worker_id)
    if position is None or not WorkerProfile.objects.filter(pk=worker_id).exists():
        raise WorkerNotInResults(worker_id)

    _store_click(log.pk, worker_id, position)
    log.refresh_from_db(fields=['worker_clicked', 'click_position'])
    return log


def record_hire(log_id, order):
    """
    Record that `order` hired a worker found in the search `log_id`.

    The frontend sends the id of the search with the order when the client
    reached the worker from its results. Analytics must never block hiring,
    so a malformed id, a search of another client or a worker that was not
    in the results is ignored: the order exists anyway and nothing is stored.

    Only the first hire of each search counts. Reaching the worker from the
    results is also a click on it, so the hire stores that click too if the
    click request did not arrive.

    Returns True if the hire was stored.
    """
    try:
        log_uuid = uuid.UUID(str(log_id))
    except ValueError:
        logger.warning("Order %s: ignored a malformed recommendation_log_id", order.pk)
        return False

    log = RecommendationLog.objects.filter(pk=log_uuid).first()
    if log is None or not belongs_to(log, order.client):
        logger.warning("Order %s: ignored a search that is not the client's", order.pk)
        return False

    position = result_position(log, order.worker_id)
    if position is None:
        logger.warning(
            "Order %s: worker %s was not in the results of search %s",
            order.pk, order.worker_id, log.pk,
        )
        return False

    _store_click(log.pk, order.worker_id, position)
    hired = RecommendationLog.objects.filter(
        pk=log.pk, worker_hired__isnull=True
    ).update(worker_hired_id=order.worker_id)
    return hired == 1
