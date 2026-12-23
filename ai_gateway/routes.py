"""
Which deployments each feature can use, in what order and with what strategy.

The first one of a route is the model of the LLM_* settings; behind it go the
ones of LLM_FALLBACKS. The order is the priority: the best measured first.
"""
from dataclasses import dataclass, replace

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .catalog import CATALOG, Deployment, Limits, find
from .strategies import STRATEGIES

# The features that ask the gateway. The hiring agent joins when it has an endpoint.
ROUTES = ('intake',)


@dataclass(frozen=True)
class Route:
    name: str
    deployments: tuple[Deployment, ...]
    strategy: str = 'priority'
    attempt_timeout: float = 12.0  # seconds for the last deployment there is to ask
    # Seconds for a deployment when there is another one behind. The slowest of the evaluation
    # answers 95 % of the time in under 1.4 s; past this, the next one is a better bet.
    patience: float = 5.0
    deadline: float = 20.0  # seconds for all the attempts of a request


def main_deployment():
    """The model of the LLM_* settings, under the limits they give; known to the catalog or not."""
    known = next((
        deployment for deployment in CATALOG
        if (deployment.base_url, deployment.model) == (_base_url(), settings.LLM_MODEL)
    ), None)
    main = known or Deployment(
        id=f'custom:{settings.LLM_MODEL}', provider='custom', model=settings.LLM_MODEL, base_url=_base_url(),
        limits=Limits(),
    )
    return replace(main, reasoning_effort=settings.LLM_REASONING_EFFORT, limits=replace(
        main.limits,
        requests_per_day=settings.LLM_DAILY_REQUEST_LIMIT,
        tokens_per_day=settings.LLM_DAILY_TOKEN_QUOTA,
    ))


def configured_deployments():
    """The main model and its fallbacks, in order, whether they have a key or not."""
    deployments = [main_deployment()]
    for deployment_id in settings.LLM_FALLBACKS:
        fallback = find(deployment_id)
        if fallback is None:
            known = ', '.join(deployment.id for deployment in CATALOG)
            raise ImproperlyConfigured(f'LLM_FALLBACKS: {deployment_id!r} is not in the catalog ({known}).')
        if fallback.id not in {deployment.id for deployment in deployments}:
            deployments.append(fallback)
    return deployments


def get_route(name):
    """The route of a feature, only with the deployments that have a key."""
    if name not in ROUTES:
        raise KeyError(name)
    if settings.LLM_ROUTING not in STRATEGIES:
        raise ImproperlyConfigured(f'LLM_ROUTING={settings.LLM_ROUTING!r}: use one of {", ".join(STRATEGIES)}.')
    return Route(
        name=name,
        deployments=tuple(deployment for deployment in configured_deployments() if api_key(deployment)),
        strategy=settings.LLM_ROUTING,
        attempt_timeout=settings.LLM_TIMEOUT_SECONDS,
        deadline=settings.LLM_DEADLINE_SECONDS,
    )


def api_key(deployment):
    """
    The key of a deployment: LLM_API_KEY, and only at the address it belongs to.
    A fallback at another provider needs a key of its own; it never gets this one.
    """
    return settings.LLM_API_KEY if deployment.base_url == _base_url() else ''


def daily_capacity(name):
    """Requests and tokens a day the route can spend: what the quality panel compares the usage with."""
    deployments = get_route(name).deployments or (main_deployment(),)
    return (
        sum(deployment.limits.requests_per_day or 0 for deployment in deployments),
        sum(deployment.limits.tokens_per_day or 0 for deployment in deployments),
    )


def _base_url():
    return settings.LLM_BASE_URL.rstrip('/')
