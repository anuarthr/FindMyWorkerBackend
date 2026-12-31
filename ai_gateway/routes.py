"""
Which deployments each feature can use, in what order and with what strategy.

The first one of a route is the model of the LLM_* settings; behind it go the
ones of LLM_FALLBACKS. The order is the priority: the best measured first.

The hiring agent shares the first one with «Cuéntame qué pasa», and it is the only one
it has: the fallbacks were not measured with it. A turn spends two or three requests and
a description one, so the agent stops when HIRING_AGENT_DAILY_REQUEST_LIMIT requests of the
last 24 hours are gone, whoever made them. The others of the day are for the descriptions,
and the agent never asks the fallbacks.
"""
from dataclasses import dataclass, replace

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .catalog import CATALOG, Deployment, Limits, find
from .strategies import STRATEGIES

# The features that ask the gateway, in the order of the panel.
ROUTES = ('intake', 'agent', 'knowledge', 'knowledge_review', 'agreements')

# The only model whose written answers are measured (docs/KNOWLEDGE_RAG.md) and the only one
# that has read the evaluation chats (docs/CHAT_AGREEMENTS.md). It is also the fallback of the
# intake, which always has to find room: see _below_the_intake().
KNOWLEDGE_MODEL = AGREEMENTS_MODEL = 'groq:gpt-oss-120b'
# Who reads the written answers before they are shown (knowledge/review.py): not who writes them.
KNOWLEDGE_REVIEW_MODEL = 'groq:gpt-oss-20b'
# What a request of the intake can take from the minute: 1,700 of prompt and 1,024 of answer.
INTAKE_REQUEST_TOKENS = 2_800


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


def agent_deployment():
    """The main model with the agent's part of the day. The ledger counts the calls of every route."""
    main = main_deployment()
    whole = main.limits
    requests = min(settings.HIRING_AGENT_DAILY_REQUEST_LIMIT, whole.requests_per_day)
    # The tokens of the day, in the same proportion.
    tokens = whole.tokens_per_day * requests // max(1, whole.requests_per_day)
    return replace(main, limits=replace(whole, requests_per_day=requests, tokens_per_day=tokens))


def get_route(name):
    """The route of a feature, only with the deployments that have a key."""
    if name not in ROUTES:
        raise KeyError(name)
    if settings.LLM_ROUTING not in STRATEGIES:
        raise ImproperlyConfigured(f'LLM_ROUTING={settings.LLM_ROUTING!r}: use one of {", ".join(STRATEGIES)}.')
    return Route(
        name=name,
        deployments=tuple(deployment for deployment in _deployments(name) if api_key(deployment)),
        strategy=settings.LLM_ROUTING,
        attempt_timeout=settings.LLM_TIMEOUT_SECONDS,
        deadline=settings.LLM_DEADLINE_SECONDS,
    )


def _deployments(name):
    only = {
        'agent': agent_deployment, 'knowledge': knowledge_deployment, 'knowledge_review': knowledge_review_deployment,
        'agreements': agreements_deployment,
    }.get(name)
    return [only()] if only else configured_deployments()


def knowledge_deployment():
    """The model that writes the answers of the knowledge base."""
    return _below_the_intake(KNOWLEDGE_MODEL, settings.KNOWLEDGE_DAILY_REQUEST_LIMIT)


def knowledge_review_deployment():
    """The model that reads the written answers. One call for each, so the same level as writing them."""
    return _below_the_intake(KNOWLEDGE_REVIEW_MODEL, settings.KNOWLEDGE_DAILY_REQUEST_LIMIT)


def agreements_deployment():
    """The model that reads what was agreed in the chat of an order."""
    return _below_the_intake(AGREEMENTS_MODEL, settings.CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT)


def _below_the_intake(model, requests):
    """
    A model under lower limits than its own.

    The ledger counts the calls of every feature to a model together, so this is not a
    share of the quota but a level: once the model has that many calls, whoever made them,
    the feature stops and the rest of its day is for the intake. Two features at the same
    level do not add up: between both they leave it the same room.
    """
    deployment = find(model)
    limits = deployment.limits
    return replace(deployment, limits=replace(
        limits,
        requests_per_day=min(limits.requests_per_day, requests),
        tokens_per_minute=limits.tokens_per_minute - INTAKE_REQUEST_TOKENS,
    ))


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
